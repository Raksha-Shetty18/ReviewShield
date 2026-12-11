import re
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import httpx
from bs4 import BeautifulSoup

from app.extractors.base import (
    BaseReviewExtractor,
    DEFAULT_HTTP_HEADERS,
    InvalidIdentifierError,
    PlatformAccessRestrictedError,
    PlatformExtractionError,
    PlatformRateLimitError,
    PlatformReviewsUnavailableError,
    ApiQuotaExceededError,
    build_normalized_review,
    extract_clean_html_title,
    extract_jsonld_product_and_reviews,
    get_env_credential,
    normalize_date_str,
    normalize_host,
    parse_helpful_votes,
    parse_rating_value,
    raise_if_access_restricted,
    safe_http_get,
    unix_timestamp_to_date,
)


class EtsyReviewExtractor(BaseReviewExtractor):
    platform_id = "etsy"
    platform_name = "Etsy"
    platform_category = "shopping"
    allowed_domains = ("etsy.com", "openapi.etsy.com")
    required_env_var = "ETSY_API_KEY"  # Optional: enables Official Etsy Open API v3

    _LISTING_RE = re.compile(r"/listing/(\d{5,15})(?:[/?#]|$)", re.IGNORECASE)
    _SHOP_RE = re.compile(r"/shop/([A-Za-z0-9_-]+)(?:[/?#]|$)", re.IGNORECASE)

    @classmethod
    def extract_identifier(cls, url: str) -> Tuple[Optional[str], Optional[str]]:
        path = urlparse(url).path or ""
        m_list = cls._LISTING_RE.search(path)
        if m_list:
            return "listing", m_list.group(1)
        m_shop = cls._SHOP_RE.search(path)
        if m_shop:
            return "shop", m_shop.group(1)
        return None, None

    def _resolve_api_key_header(self, api_key: str) -> str:
        key = (api_key or "").strip()
        if ":" not in key:
            shared_secret = get_env_credential("ETSY_SHARED_SECRET")
            if shared_secret:
                return f"{key}:{shared_secret}"
        return key

    def _fetch_via_official_api(
        self,
        http_client: httpx.Client,
        id_type: str,
        target_id: str,
        api_key: str,
        product_meta: Dict[str, object],
        max_pages: int = 2,
        review_limit: Optional[int] = None,
    ) -> Dict[str, object]:
        # Etsy Open API v3: /v3/application/listings/{listing_id}/reviews or /shops/{shop_id}/reviews
        x_api_key = self._resolve_api_key_header(api_key)
        api_headers = {"x-api-key": x_api_key, "Accept": "application/json"}
        shop_title = ""

        if id_type == "listing":
            endpoint = f"https://openapi.etsy.com/v3/application/listings/{target_id}/reviews"
        elif id_type == "shop" and target_id.isdigit():
            endpoint = f"https://openapi.etsy.com/v3/application/shops/{target_id}/reviews"
        else:
            # Resolve shop_name -> shop_id via documented Etsy Open API v3 findShops endpoint
            shop_resp = safe_http_get(
                http_client,
                "https://openapi.etsy.com/v3/application/shops",
                self.allowed_domains,
                self.platform_name,
                self.platform_id,
                headers=api_headers,
                params={"shop_name": target_id},
            )
            if shop_resp.status_code == 401:
                raise PlatformAccessRestrictedError(
                    "Etsy Open API v3 rejected ETSY_API_KEY (HTTP 401). Please verify your Etsy API credentials.",
                    platform=self.platform_id,
                    product=product_meta,
                    restriction_type="authentication_required",
                )
            if shop_resp.status_code == 403:
                body_lower = (shop_resp.text or "").lower()
                r_type = (
                    "authentication_required"
                    if any(tok in body_lower for tok in ("api key", "keystring", "shared secret", "invalid", "auth"))
                    else "http_403_access_restriction"
                )
                raise PlatformAccessRestrictedError(
                    "Etsy Open API v3 denied access while resolving the shop (HTTP 403).",
                    platform=self.platform_id,
                    product=product_meta,
                    restriction_type=r_type,
                )
            if shop_resp.status_code == 429:
                raise ApiQuotaExceededError(
                    "Etsy Open API v3 rate limit or quota exceeded (HTTP 429). Please retry later or use CSV upload.",
                    platform=self.platform_id,
                )
            if shop_resp.status_code == 404:
                raise PlatformReviewsUnavailableError(
                    f"Etsy shop '{target_id}' was not found via Open API v3 (HTTP 404).",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )
            if shop_resp.status_code >= 400:
                raise PlatformExtractionError(
                    f"Etsy Open API v3 returned HTTP {shop_resp.status_code} while resolving shop '{target_id}'.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )
            try:
                shop_payload = shop_resp.json()
            except ValueError as exc:
                raise PlatformExtractionError(
                    "Etsy Open API v3 findShops returned invalid JSON.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                ) from exc
            if (
                not isinstance(shop_payload, dict)
                or "results" not in shop_payload
                or not isinstance(shop_payload.get("results"), list)
            ):
                raise PlatformExtractionError(
                    "Etsy Open API v3 findShops returned a malformed response (expected object with 'results' list).",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )

            shop_results = shop_payload["results"]
            if not shop_results:
                raise PlatformReviewsUnavailableError(
                    f"Etsy shop '{target_id}' was not found by Etsy Open API v3 findShops (0 matches).",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            dict_entries = [entry for entry in shop_results if isinstance(entry, dict)]
            if not dict_entries:
                raise PlatformExtractionError(
                    "Etsy Open API v3 findShops returned malformed shop entries.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )

            target_lower = target_id.strip().lower()
            exact_matches = [
                entry
                for entry in dict_entries
                if str(entry.get("shop_name") or "").strip().lower() == target_lower
            ]
            if exact_matches:
                if len(exact_matches) > 1:
                    raise PlatformExtractionError(
                        f"Etsy Open API v3 findShops returned multiple exact matches for '{target_id}'.",
                        error_code="request_error",
                        status_code=502,
                        platform=self.platform_id,
                    )
                chosen_shop = exact_matches[0]
            elif len(dict_entries) > 1:
                raise PlatformExtractionError(
                    f"Etsy Open API v3 findShops returned multiple ambiguous matches without an exact match for '{target_id}'.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )
            else:
                only_shop = dict_entries[0]
                only_name = str(only_shop.get("shop_name") or "").strip()
                if only_name and only_name.lower() != target_lower:
                    raise PlatformReviewsUnavailableError(
                        f"Etsy Open API v3 findShops returned '{only_name}', which does not match shop '{target_id}'.",
                        platform=self.platform_id,
                        status_code=404,
                        product=product_meta,
                    )
                chosen_shop = only_shop

            raw_shop_id = chosen_shop.get("shop_id")
            if isinstance(raw_shop_id, int) and not isinstance(raw_shop_id, bool) and raw_shop_id > 0:
                shop_id_str = str(raw_shop_id)
            elif isinstance(raw_shop_id, str) and raw_shop_id.strip().isdigit() and int(raw_shop_id.strip()) > 0:
                shop_id_str = str(int(raw_shop_id.strip()))
            else:
                raise PlatformExtractionError(
                    f"Etsy Open API v3 findShops did not return a valid numeric shop_id for '{target_id}'.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )

            shop_title = " ".join(str(chosen_shop.get("title") or chosen_shop.get("shop_name") or "").split())
            endpoint = f"https://openapi.etsy.com/v3/application/shops/{shop_id_str}/reviews"

        eff_max_pages = max(1, min(int(max_pages or 2), 10))
        eff_limit = max(1, int(review_limit)) if review_limit is not None else None
        reviews: List[Dict[str, object]] = []
        seen_ids = set()
        offset = 0
        pages_fetched = 0
        partial = False
        limitations = ""

        for page_idx in range(eff_max_pages):
            if eff_limit is not None:
                remaining = eff_limit - len(reviews)
                if remaining <= 0:
                    break
                per_page = min(100, remaining)
            else:
                per_page = 25

            try:
                resp = safe_http_get(
                    http_client,
                    endpoint,
                    self.allowed_domains,
                    self.platform_name,
                    self.platform_id,
                    headers=api_headers,
                    params={"limit": per_page, "offset": offset},
                )
                if resp.status_code == 401:
                    raise PlatformAccessRestrictedError(
                        "Etsy Open API v3 rejected ETSY_API_KEY (HTTP 401). Please verify your Etsy API key.",
                        platform=self.platform_id,
                        product=product_meta,
                        restriction_type="authentication_required",
                    )
                if resp.status_code == 403:
                    body_lower = (resp.text or "").lower()
                    r_type = (
                        "authentication_required"
                        if any(tok in body_lower for tok in ("api key", "keystring", "shared secret", "invalid", "auth"))
                        else "http_403_access_restriction"
                    )
                    raise PlatformAccessRestrictedError(
                        "Etsy Open API v3 returned HTTP 403 access denied.",
                        platform=self.platform_id,
                        product=product_meta,
                        restriction_type=r_type,
                    )
                if resp.status_code == 429:
                    raise ApiQuotaExceededError(
                        "Etsy Open API v3 rate limit or quota exceeded (HTTP 429). Please retry later or use CSV upload.",
                        platform=self.platform_id,
                    )
                if resp.status_code == 404:
                    if page_idx == 0:
                        break
                    partial = True
                    limitations = f"Etsy Open API v3 pagination stopped at page {page_idx + 1} (HTTP 404)."
                    break
                if resp.status_code >= 400:
                    raise PlatformExtractionError(
                        f"Etsy Open API v3 returned HTTP {resp.status_code}.",
                        error_code="request_error",
                        status_code=502,
                        platform=self.platform_id,
                    )
                try:
                    payload = resp.json()
                except ValueError as exc:
                    raise PlatformExtractionError(
                        "Etsy Open API v3 returned invalid JSON in review response.",
                        error_code="request_error",
                        status_code=502,
                        platform=self.platform_id,
                    ) from exc

                if not isinstance(payload, dict) or "results" not in payload or not isinstance(payload.get("results"), list):
                    raise PlatformExtractionError(
                        "Etsy Open API v3 returned a malformed review payload (expected object with 'results' list).",
                        error_code="request_error",
                        status_code=502,
                        platform=self.platform_id,
                    )
            except PlatformAccessRestrictedError as exc:
                if page_idx > 0 and reviews and exc.restriction_type != "authentication_required":
                    partial = True
                    limitations = f"Partial Etsy Open API v3 extraction after {pages_fetched} page(s): {exc.message}"
                    break
                raise
            except PlatformExtractionError as exc:
                if page_idx > 0 and reviews:
                    partial = True
                    limitations = f"Partial Etsy Open API v3 extraction after {pages_fetched} page(s): {exc.message}"
                    break
                raise

            pages_fetched += 1
            results = payload["results"]
            if not results:
                break

            for idx, item in enumerate(results, start=1):
                if not isinstance(item, dict):
                    continue
                body = " ".join(str(item.get("review") or "").split())
                if not body:
                    continue

                tx_id = item.get("transaction_id")
                tx_str = (
                    str(tx_id).strip()
                    if tx_id is not None and not isinstance(tx_id, bool) and str(tx_id).strip()
                    else ""
                )
                if tx_str:
                    rid = f"etsy_{tx_str}"
                else:
                    rid = f"etsy_{item.get('listing_id') or target_id}_{offset + idx}"

                if rid in seen_ids:
                    continue
                seen_ids.add(rid)

                buyer_id = item.get("buyer_user_id")
                reviewer_id = (
                    str(buyer_id).strip()
                    if buyer_id is not None and not isinstance(buyer_id, bool) and str(buyer_id).strip()
                    else ""
                )
                raw_verified = item.get("verified_purchase")
                verified_purchase = raw_verified if isinstance(raw_verified, bool) else None
                created_ts = (
                    item.get("create_timestamp")
                    or item.get("created_timestamp")
                    or item.get("update_timestamp")
                    or item.get("updated_timestamp")
                )

                reviews.append(
                    build_normalized_review(
                        review_id=rid,
                        review_title="",
                        review_text=body,
                        rating=parse_rating_value(item.get("rating"), default=None),
                        reviewer_name="",
                        reviewer_id=reviewer_id,
                        review_date=unix_timestamp_to_date(created_ts),
                        verified_purchase=verified_purchase,
                        helpful_votes=None,
                        source_platform=self.platform_id,
                        product_id=str(item.get("listing_id") or target_id),
                    )
                )
                if eff_limit is not None and len(reviews) >= eff_limit:
                    break

            if eff_limit is not None and len(reviews) >= eff_limit:
                break

            offset += len(results)
            total_count = payload.get("count")
            if isinstance(total_count, int):
                if offset >= total_count:
                    break
            elif len(results) < per_page:
                break

        return {
            "reviews": reviews,
            "pages_fetched": pages_fetched,
            "partial": partial,
            "limitations": limitations,
            "shop_title": shop_title,
        }

    @classmethod
    def parse_html(cls, html: str, product_id: str) -> Dict[str, object]:
        soup = BeautifulSoup(html, "lxml")
        product_title = ""
        for sel in ('h1[data-buy-box-listing-title="true"]', "h1.wt-text-body-01", "h1"):
            el = soup.select_one(sel)
            if el:
                txt = " ".join(el.get_text(" ", strip=True).split())
                if txt:
                    product_title = txt
                    break

        jsonld_title, jsonld_reviews = extract_jsonld_product_and_reviews(
            soup, product_id=product_id, source_platform=cls.platform_id
        )
        if not product_title:
            product_title = jsonld_title or extract_clean_html_title(soup, suffixes=(r"\s*[-|]\s*Etsy.*$",))

        reviews: List[Dict[str, object]] = []
        seen = set()
        cards = soup.select('[data-review-region], div.review-card, [itemprop="review"]')
        for idx, card in enumerate(cards, start=1):
            body_el = card.select_one('[data-review-text], p.wt-text-body-01, [itemprop="reviewBody"]')
            rating_el = card.select_one('input[name="rating"], span[aria-label*="out of 5"], [itemprop="ratingValue"]')
            author_el = card.select_one('a[data-review-username], [itemprop="author"]')
            date_el = card.select_one('p.wt-text-caption, [itemprop="datePublished"]')

            body = " ".join(body_el.get_text(" ", strip=True).split()) if body_el else ""
            if not body:
                continue
            if body[:80] in seen:
                continue
            seen.add(body[:80])

            raw_r = None
            if rating_el:
                raw_r = rating_el.get("value") or rating_el.get("content") or rating_el.get("aria-label") or rating_el.get_text(" ", strip=True)

            reviews.append(
                build_normalized_review(
                    review_id=f"etsy_dom_{idx}",
                    review_title="",
                    review_text=body,
                    rating=parse_rating_value(raw_r, default=None),
                    reviewer_name=author_el.get_text(" ", strip=True) if author_el else "",
                    review_date=normalize_date_str(date_el.get_text(" ", strip=True) if date_el else ""),
                    verified_purchase=None,
                    helpful_votes=None,
                    source_platform=cls.platform_id,
                    product_id=product_id,
                )
            )

        if not reviews and jsonld_reviews:
            reviews = jsonld_reviews

        return {"product_title": product_title, "reviews": reviews}

    def extract(
        self,
        url: str,
        client: Optional[httpx.Client] = None,
        max_pages: int = 2,
        review_limit: Optional[int] = None,
        mode: str = "auto",
    ) -> Dict[str, object]:
        cleaned_url = url.strip()
        id_type, target_id = self.extract_identifier(cleaned_url)
        if not id_type or not target_id:
            raise InvalidIdentifierError(
                "No Etsy listing or shop identifier was found in this URL (expected /listing/<id> or /shop/<name>).",
                platform=self.platform_id,
            )

        selected_mode = (mode or "auto").strip().lower()
        if selected_mode not in ("auto", "official_api", "permitted_public"):
            selected_mode = "auto"

        product_meta = {
            "product_id": target_id,
            "domain": normalize_host(urlparse(cleaned_url).hostname),
            "url": cleaned_url,
            "source_page": cleaned_url,
        }

        owns_client = client is None
        http_client = client or httpx.Client(timeout=12.0, follow_redirects=True, headers=DEFAULT_HTTP_HEADERS)

        try:
            api_key = get_env_credential("ETSY_API_KEY")
            if selected_mode == "official_api" and not api_key:
                raise PlatformExtractionError(
                    "ETSY_API_KEY is not configured for Official Etsy Open API v3 access.",
                    error_code="api_credential_missing",
                    status_code=503,
                    platform=self.platform_id,
                    required_env_var="ETSY_API_KEY",
                )

            if selected_mode == "official_api" or (selected_mode == "auto" and api_key):
                api_result = self._fetch_via_official_api(
                    http_client,
                    id_type,
                    target_id,
                    api_key,
                    product_meta,
                    max_pages=max_pages,
                    review_limit=review_limit,
                )
                api_reviews = list(api_result.get("reviews") or [])
                if api_reviews:
                    product_meta["title"] = (
                        str(api_result.get("shop_title") or "").strip()
                        or f"Etsy {id_type.title()} ({target_id})"
                    )
                    out: Dict[str, object] = {
                        "platform": self.platform_id,
                        "platform_name": self.platform_name,
                        "product": product_meta,
                        "reviews": api_reviews,
                        "access_mode": "official_api",
                        "pages_fetched": api_result.get("pages_fetched", 1),
                    }
                    if api_result.get("partial"):
                        out["partial"] = True
                    if api_result.get("limitations"):
                        out["limitations"] = api_result["limitations"]
                    return out
                raise PlatformReviewsUnavailableError(
                    f"No reviews were returned by Etsy Open API v3 for {id_type} '{target_id}'.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            resp = safe_http_get(http_client, cleaned_url, self.allowed_domains, self.platform_name, self.platform_id)
            if resp.status_code == 404:
                raise PlatformReviewsUnavailableError(
                    f"Etsy page not found (HTTP 404) for {id_type} '{target_id}'.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            raise_if_access_restricted(
                resp.status_code,
                str(resp.url),
                resp.text,
                self.platform_name,
                self.platform_id,
                product=product_meta,
            )

            if resp.status_code >= 400:
                raise PlatformExtractionError(
                    f"Etsy returned HTTP {resp.status_code}.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )

            parsed = self.parse_html(resp.text, product_id=target_id)
            reviews = list(parsed["reviews"])
            if review_limit is not None and review_limit > 0:
                reviews = reviews[: int(review_limit)]
            if not reviews:
                raise PlatformReviewsUnavailableError(
                    f"No publicly accessible reviews were found on Etsy for {id_type} '{target_id}'. "
                    "Configure ETSY_API_KEY for Official Etsy Open API v3 access or upload a CSV of reviews below.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            product_meta["title"] = parsed["product_title"] or f"Etsy {id_type.title()} ({target_id})"
            return {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
                "access_mode": "permitted_public",
                "pages_fetched": 1,
            }
        finally:
            if owns_client:
                http_client.close()


class NeweggReviewExtractor(BaseReviewExtractor):
    platform_id = "newegg"
    platform_name = "Newegg"
    platform_category = "shopping"
    allowed_domains = ("newegg.com", "newegg.ca")

    _PATH_RE = re.compile(r"/p/([A-Za-z0-9-]+)(?:[/?#]|$)", re.IGNORECASE)

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        parsed = urlparse(url)
        m = cls._PATH_RE.search(parsed.path or "")
        if m:
            return m.group(1)
        qs = parse_qs(parsed.query)
        for key in ("Item", "item"):
            vals = qs.get(key) or []
            for v in vals:
                if v.strip():
                    return v.strip()
        return None

    @classmethod
    def parse_html(cls, html: str, product_id: str) -> Dict[str, object]:
        soup = BeautifulSoup(html, "lxml")
        product_title = ""
        for sel in ("h1.product-title", "h1"):
            el = soup.select_one(sel)
            if el:
                txt = " ".join(el.get_text(" ", strip=True).split())
                if txt:
                    product_title = txt
                    break

        jsonld_title, jsonld_reviews = extract_jsonld_product_and_reviews(
            soup, product_id=product_id, source_platform=cls.platform_id
        )
        if not product_title:
            product_title = jsonld_title or extract_clean_html_title(soup, suffixes=(r"\s*[-|]\s*Newegg.*$",))

        reviews: List[Dict[str, object]] = []
        seen = set()
        cards = soup.select("div.comments-cell, [itemprop='review']")
        for idx, card in enumerate(cards, start=1):
            title_el = card.select_one(".comments-title, [itemprop='name'], h3, h4")
            body_el = card.select_one(".comments-content, [itemprop='reviewBody'], p")
            rating_el = card.select_one(".rating, [itemprop='ratingValue']")
            date_el = card.select_one(".comments-time, [itemprop='datePublished']")
            author_el = card.select_one(".comments-name, [itemprop='author']")
            helpful_el = card.select_one(".comments-helpful-count")

            title = " ".join(title_el.get_text(" ", strip=True).split()) if title_el else ""
            body = " ".join(body_el.get_text(" ", strip=True).split()) if body_el else ""
            if not title and not body:
                continue
            key = (title, body[:80])
            if key in seen:
                continue
            seen.add(key)

            raw_r = None
            if rating_el:
                raw_r = rating_el.get("content") or rating_el.get("aria-label") or rating_el.get_text(" ", strip=True)

            reviews.append(
                build_normalized_review(
                    review_id=f"ne_{idx}",
                    review_title=title,
                    review_text=body,
                    rating=parse_rating_value(raw_r, default=None),
                    reviewer_name=author_el.get_text(" ", strip=True) if author_el else "",
                    review_date=normalize_date_str(date_el.get_text(" ", strip=True) if date_el else ""),
                    verified_purchase="verified owner" in card.get_text(" ", strip=True).lower(),
                    helpful_votes=parse_helpful_votes(helpful_el.get_text(" ", strip=True)) if helpful_el else None,
                    source_platform=cls.platform_id,
                    product_id=product_id,
                )
            )

        if not reviews and jsonld_reviews:
            reviews = jsonld_reviews

        return {"product_title": product_title, "reviews": reviews}

    def extract(self, url: str, client: Optional[httpx.Client] = None) -> Dict[str, object]:
        cleaned_url = url.strip()
        product_id = self.extract_product_id(cleaned_url)
        if not product_id:
            raise InvalidIdentifierError(
                "No Newegg item identifier was found in this URL (expected /p/<item_id> or ?Item=<item_id>).",
                platform=self.platform_id,
            )

        product_meta = {
            "product_id": product_id,
            "domain": normalize_host(urlparse(cleaned_url).hostname),
            "url": cleaned_url,
        }

        owns_client = client is None
        http_client = client or httpx.Client(timeout=12.0, follow_redirects=True, headers=DEFAULT_HTTP_HEADERS)

        try:
            resp = safe_http_get(http_client, cleaned_url, self.allowed_domains, self.platform_name, self.platform_id)
            product_meta["source_page"] = str(resp.url)

            if resp.status_code == 404:
                raise PlatformReviewsUnavailableError(
                    f"Newegg product page not found (HTTP 404) for item {product_id}.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            raise_if_access_restricted(
                resp.status_code,
                str(resp.url),
                resp.text,
                self.platform_name,
                self.platform_id,
                product=product_meta,
            )

            if resp.status_code >= 400:
                raise PlatformExtractionError(
                    f"Newegg returned HTTP {resp.status_code}.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )

            parsed = self.parse_html(resp.text, product_id=product_id)
            reviews = list(parsed["reviews"])
            if not reviews:
                raise PlatformReviewsUnavailableError(
                    f"No publicly accessible customer reviews were found on Newegg for item {product_id}. "
                    "Newegg does not provide a public review API; please use the CSV review upload fallback below.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            product_meta["title"] = parsed["product_title"] or f"Newegg Item ({product_id})"
            return {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
            }
        finally:
            if owns_client:
                http_client.close()


class AliExpressReviewExtractor(BaseReviewExtractor):
    platform_id = "aliexpress"
    platform_name = "AliExpress"
    platform_category = "shopping"
    allowed_domains = ("aliexpress.com", "aliexpress.us", "aliexpress.ru")

    _ITEM_RE = re.compile(r"/(?:item|i)/(\d{6,18})(?:\.html|[/?#]|$)", re.IGNORECASE)

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        m = cls._ITEM_RE.search(urlparse(url).path or "")
        return m.group(1) if m else None

    @classmethod
    def parse_html(cls, html: str, product_id: str) -> Dict[str, object]:
        soup = BeautifulSoup(html, "lxml")
        product_title = ""
        for sel in ('h1[data-pl="product-title"]', "h1.product-title-text", "h1"):
            el = soup.select_one(sel)
            if el:
                txt = " ".join(el.get_text(" ", strip=True).split())
                if txt:
                    product_title = txt
                    break

        jsonld_title, jsonld_reviews = extract_jsonld_product_and_reviews(
            soup, product_id=product_id, source_platform=cls.platform_id
        )
        if not product_title:
            product_title = jsonld_title or extract_clean_html_title(soup, suffixes=(r"\s*[-|]\s*AliExpress.*$",))

        reviews: List[Dict[str, object]] = []
        seen = set()
        cards = soup.select("div.feedback-item, [itemprop='review']")
        for idx, card in enumerate(cards, start=1):
            body_el = card.select_one(".buyer-feedback, [itemprop='reviewBody'], p")
            author_el = card.select_one(".user-name, [itemprop='author']")
            date_el = card.select_one(".feedback-time, [itemprop='datePublished']")
            rating_el = card.select_one("[itemprop='ratingValue'], .star-view")

            body = " ".join(body_el.get_text(" ", strip=True).split()) if body_el else ""
            if not body:
                continue
            if body[:80] in seen:
                continue
            seen.add(body[:80])

            raw_r = None
            if rating_el:
                raw_r = rating_el.get("content") or rating_el.get("aria-label") or rating_el.get_text(" ", strip=True)

            reviews.append(
                build_normalized_review(
                    review_id=f"ae_{idx}",
                    review_title="",
                    review_text=body,
                    rating=parse_rating_value(raw_r, default=None),
                    reviewer_name=author_el.get_text(" ", strip=True) if author_el else "",
                    review_date=normalize_date_str(date_el.get_text(" ", strip=True) if date_el else ""),
                    verified_purchase=None,
                    helpful_votes=None,
                    source_platform=cls.platform_id,
                    product_id=product_id,
                )
            )

        if not reviews and jsonld_reviews:
            reviews = jsonld_reviews

        return {"product_title": product_title, "reviews": reviews}

    def extract(self, url: str, client: Optional[httpx.Client] = None) -> Dict[str, object]:
        cleaned_url = url.strip()
        product_id = self.extract_product_id(cleaned_url)
        if not product_id:
            raise InvalidIdentifierError(
                "No AliExpress item identifier was found in this URL (expected /item/<id>.html).",
                platform=self.platform_id,
            )

        product_meta = {
            "product_id": product_id,
            "domain": normalize_host(urlparse(cleaned_url).hostname),
            "url": cleaned_url,
        }

        owns_client = client is None
        http_client = client or httpx.Client(timeout=12.0, follow_redirects=True, headers=DEFAULT_HTTP_HEADERS)

        try:
            resp = safe_http_get(http_client, cleaned_url, self.allowed_domains, self.platform_name, self.platform_id)
            product_meta["source_page"] = str(resp.url)

            if resp.status_code == 404:
                raise PlatformReviewsUnavailableError(
                    f"AliExpress product page not found (HTTP 404) for item {product_id}.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            raise_if_access_restricted(
                resp.status_code,
                str(resp.url),
                resp.text,
                self.platform_name,
                self.platform_id,
                product=product_meta,
            )

            if resp.status_code >= 400:
                raise PlatformExtractionError(
                    f"AliExpress returned HTTP {resp.status_code}.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )

            parsed = self.parse_html(resp.text, product_id=product_id)
            reviews = list(parsed["reviews"])
            if not reviews:
                raise PlatformReviewsUnavailableError(
                    f"No publicly accessible customer reviews were found on AliExpress for item {product_id}. "
                    "AliExpress restricts automated review access; please use the CSV review upload fallback below.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            product_meta["title"] = parsed["product_title"] or f"AliExpress Item ({product_id})"
            return {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
            }
        finally:
            if owns_client:
                http_client.close()
