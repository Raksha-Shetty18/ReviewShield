import json
import re
from typing import Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from bs4 import BeautifulSoup

from app.extractors.base import (
    ApiCredentialMissingError,
    ApiQuotaExceededError,
    BaseReviewExtractor,
    DEFAULT_HTTP_HEADERS,
    InvalidIdentifierError,
    PlatformAccessRestrictedError,
    PlatformExtractionError,
    PlatformReviewsUnavailableError,
    PlatformTimeoutError,
    PlatformRequestError,
    build_normalized_review,
    extract_clean_html_title,
    extract_jsonld_product_and_reviews,
    get_env_credential,
    host_matches_domain,
    normalize_date_str,
    normalize_host,
    parse_helpful_votes,
    parse_rating_value,
    raise_if_access_restricted,
    safe_http_get,
)


class TrustpilotReviewExtractor(BaseReviewExtractor):
    platform_id = "trustpilot"
    platform_name = "Trustpilot"
    platform_category = "business"
    allowed_domains = ("trustpilot.com", "api.trustpilot.com")
    requires_api_key = True
    required_env_var = "TRUSTPILOT_API_KEY"
    SAFE_MODE_HTML_DISABLED = True
    SAFE_MODE_THIRD_PARTY_INGESTION_GATED = True

    _BIZ_RE = re.compile(r"/review/([A-Za-z0-9.-]+\.[A-Za-z]{2,})(?:[/?#]|$)", re.IGNORECASE)

    @classmethod
    def extract_business_domain(cls, url: str) -> Optional[str]:
        m = cls._BIZ_RE.search(urlparse(url).path or "")
        return m.group(1).lower() if m else None

    @classmethod
    def assess_access_mode(cls, api_key: Optional[str] = None) -> Dict[str, object]:
        has_key = bool((api_key if api_key is not None else get_env_credential("TRUSTPILOT_API_KEY")).strip())
        if not has_key:
            mode = "NOT_CONFIGURED"
        elif cls.SAFE_MODE_THIRD_PARTY_INGESTION_GATED:
            mode = "ACCESS_RESTRICTED"
        else:
            mode = "AUTHENTICATION_REQUIRED"
        return {
            "trustpilot_access_mode": mode,
            "csv_fallback_available": True,
            "html_extraction_enabled": not cls.SAFE_MODE_HTML_DISABLED,
            "ml_analysis_allowed": False,
            "db_persistence_allowed": False,
        }

    def _fetch_via_official_api(
        self,
        http_client: httpx.Client,
        business_domain: str,
        api_key: str,
        product_meta: Dict[str, object],
    ) -> Dict[str, object]:
        find_resp = safe_http_get(
            http_client,
            "https://api.trustpilot.com/v1/business-units/find",
            self.allowed_domains,
            self.platform_name,
            self.platform_id,
            headers={"apikey": api_key, "Accept": "application/json"},
            params={"name": business_domain},
        )
        if find_resp.status_code == 401:
            raise PlatformAccessRestrictedError(
                "Trustpilot API rejected TRUSTPILOT_API_KEY (HTTP 401). Authentication is required.",
                platform=self.platform_id,
                product=product_meta,
                restriction_type="authentication_required",
            )
        if find_resp.status_code == 403:
            raise PlatformAccessRestrictedError(
                "Trustpilot API denied access (HTTP 403). Verified Business/Data Solutions/Partner eligibility is required.",
                platform=self.platform_id,
                product=product_meta,
                restriction_type="access_restricted",
            )
        if find_resp.status_code == 429:
            raise ApiQuotaExceededError(
                "Trustpilot API quota or rate limit exceeded (HTTP 429).",
                platform=self.platform_id,
            )
        if find_resp.status_code == 404:
            raise PlatformReviewsUnavailableError(
                f"Trustpilot business unit '{business_domain}' was not found (HTTP 404).",
                platform=self.platform_id,
                status_code=404,
                product=product_meta,
            )
        if find_resp.status_code >= 400:
            raise PlatformExtractionError(
                f"Trustpilot API returned HTTP {find_resp.status_code}.",
                error_code="request_error",
                status_code=502,
                platform=self.platform_id,
            )

        unit = find_resp.json()
        unit_id = unit.get("id")
        biz_name = str(unit.get("displayName") or business_domain)
        if not unit_id:
            raise PlatformReviewsUnavailableError(
                f"Could not resolve Trustpilot business unit ID for '{business_domain}'.",
                platform=self.platform_id,
                status_code=404,
                product=product_meta,
            )

        reviews: List[Dict[str, object]] = []
        for page in (1, 2):
            rev_resp = safe_http_get(
                http_client,
                f"https://api.trustpilot.com/v1/business-units/{unit_id}/reviews",
                self.allowed_domains,
                self.platform_name,
                self.platform_id,
                headers={"apikey": api_key, "Accept": "application/json"},
                params={"perPage": 20, "page": page},
            )
            if rev_resp.status_code == 429:
                raise ApiQuotaExceededError(
                    "Trustpilot API quota or rate limit exceeded (HTTP 429).",
                    platform=self.platform_id,
                )
            if rev_resp.status_code >= 400:
                break
            items = rev_resp.json().get("reviews") or []
            if not items:
                break
            for idx, item in enumerate(items, start=1):
                title = " ".join(str(item.get("title") or "").split())
                body = " ".join(str(item.get("text") or "").split())
                if not title and not body:
                    continue
                consumer = item.get("consumer") or {}
                reviews.append(
                    build_normalized_review(
                        review_id=str(item.get("id") or f"tp_{page}_{idx}"),
                        review_title=title,
                        review_text=body,
                        rating=parse_rating_value(item.get("stars"), default=None),
                        reviewer_name=str(consumer.get("displayName") or ""),
                        review_date=normalize_date_str(item.get("createdAt")),
                        verified_purchase=bool(item.get("isVerified")) if "isVerified" in item else None,
                        helpful_votes=parse_helpful_votes(item.get("numberOfLikes")),
                        source_platform=self.platform_id,
                        product_id=business_domain,
                    )
                )
            if len(items) < 20:
                break

        return {"business_name": biz_name, "reviews": reviews}

    @classmethod
    def parse_html(cls, html: str, business_domain: str) -> Dict[str, object]:
        soup = BeautifulSoup(html, "lxml")
        biz_name = ""
        for sel in ('span[class*="typography_display-s"]', "h1 span", "h1"):
            el = soup.select_one(sel)
            if el:
                txt = " ".join(el.get_text(" ", strip=True).split())
                if txt:
                    biz_name = txt
                    break

        reviews: List[Dict[str, object]] = []
        next_script = soup.select_one("script#__NEXT_DATA__")
        if next_script and next_script.string:
            try:
                nd = json.loads(next_script.string)
                page_props = ((nd.get("props") or {}).get("pageProps") or {})
                if not biz_name:
                    biz_unit = page_props.get("businessUnit") or {}
                    biz_name = str(biz_unit.get("displayName") or "")
                raw_revs = page_props.get("reviews") or []
                for idx, r in enumerate(raw_revs, start=1):
                    if not isinstance(r, dict):
                        continue
                    title = " ".join(str(r.get("title") or "").split())
                    body = " ".join(str(r.get("text") or "").split())
                    if not title and not body:
                        continue
                    consumer = r.get("consumer") or {}
                    dates = r.get("dates") or {}
                    labels = r.get("labels") or {}
                    verification = labels.get("verification") or {}
                    reviews.append(
                        build_normalized_review(
                            review_id=str(r.get("id") or f"tp_next_{idx}"),
                            review_title=title,
                            review_text=body,
                            rating=parse_rating_value(r.get("rating"), default=None),
                            reviewer_name=str(consumer.get("displayName") or ""),
                            review_date=normalize_date_str(dates.get("publishedDate") or dates.get("experiencedDate")),
                            verified_purchase=bool(verification.get("isVerified")) if "isVerified" in verification else None,
                            helpful_votes=parse_helpful_votes(r.get("likes")),
                            source_platform=cls.platform_id,
                            product_id=business_domain,
                        )
                    )
            except Exception:
                pass

        if not reviews:
            seen = set()
            cards = soup.select('article[data-service-review-card-paper], article.paper_paper__1PY90, [itemprop="review"]')
            for idx, card in enumerate(cards, start=1):
                title_el = card.select_one('[data-service-review-title-typography], h2, [itemprop="name"]')
                body_el = card.select_one('[data-service-review-text-typography], [itemprop="reviewBody"], p')
                rating_el = card.select_one('[data-service-review-rating], img[alt*="Rated"], [itemprop="ratingValue"]')
                date_el = card.select_one("time, [itemprop='datePublished']")
                author_el = card.select_one('[data-consumer-name-typography], [itemprop="author"]')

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
                    raw_r = (
                        rating_el.get("data-service-review-rating")
                        or rating_el.get("alt")
                        or rating_el.get("content")
                        or rating_el.get_text(" ", strip=True)
                    )

                reviews.append(
                    build_normalized_review(
                        review_id=f"tp_dom_{idx}",
                        review_title=title,
                        review_text=body,
                        rating=parse_rating_value(raw_r, default=None),
                        reviewer_name=author_el.get_text(" ", strip=True) if author_el else "",
                        review_date=normalize_date_str(
                            (date_el.get("datetime") or date_el.get_text(" ", strip=True)) if date_el else ""
                        ),
                        verified_purchase="verified" in card.get_text(" ", strip=True).lower() or None,
                        helpful_votes=None,
                        source_platform=cls.platform_id,
                        product_id=business_domain,
                    )
                )

        if not reviews:
            jsonld_title, jsonld_reviews = extract_jsonld_product_and_reviews(
                soup, product_id=business_domain, source_platform=cls.platform_id
            )
            if not biz_name:
                biz_name = jsonld_title
            reviews = jsonld_reviews

        if not biz_name:
            biz_name = extract_clean_html_title(soup, suffixes=(r"\s*Reviews.*Trustpilot.*$",))

        return {"business_name": biz_name, "reviews": reviews}

    def extract(self, url: str, client: Optional[httpx.Client] = None) -> Dict[str, object]:
        cleaned_url = url.strip()
        business_domain = self.extract_business_domain(cleaned_url)
        if not business_domain:
            raise InvalidIdentifierError(
                "No business domain was found in this Trustpilot URL (expected https://www.trustpilot.com/review/<domain>).",
                platform=self.platform_id,
            )

        product_meta = {
            "product_id": business_domain,
            "domain": normalize_host(urlparse(cleaned_url).hostname),
            "url": cleaned_url,
            "source_page": cleaned_url,
        }

        owns_client = client is None
        http_client = client or httpx.Client(timeout=12.0, follow_redirects=True, headers=DEFAULT_HTTP_HEADERS)

        try:
            api_key = get_env_credential("TRUSTPILOT_API_KEY")
            if not api_key:
                raise ApiCredentialMissingError(
                    "Trustpilot public HTML extraction is disabled in Safe-Mode and TRUSTPILOT_API_KEY is not configured. "
                    "ReviewShield requires verified Trustpilot API authorization and Deletions API compliance before "
                    "automated Trustpilot ingestion. You may use manual CSV/XLSX upload if you have usage rights for the dataset.",
                    platform=self.platform_id,
                    required_env_var="TRUSTPILOT_API_KEY",
                )

            if self.SAFE_MODE_THIRD_PARTY_INGESTION_GATED:
                raise PlatformAccessRestrictedError(
                    "Trustpilot automated third-party review ingestion is disabled in Safe-Mode: providing "
                    "TRUSTPILOT_API_KEY alone does not verify Trustpilot Business/Data Solutions/Trusted Integration "
                    "Program eligibility or Deletions API compliance. Manual CSV/XLSX upload remains available as a "
                    "fallback for datasets you have permission to analyze.",
                    platform=self.platform_id,
                    product=product_meta,
                    restriction_type="access_restricted",
                )

            api_res = self._fetch_via_official_api(http_client, business_domain, api_key, product_meta)
            if not api_res["reviews"]:
                raise PlatformReviewsUnavailableError(
                    f"No reviews were returned by Trustpilot API for '{business_domain}'.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )
            product_meta["title"] = api_res["business_name"] or business_domain
            return {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": api_res["reviews"],
            }
        finally:
            if owns_client:
                http_client.close()


class G2ReviewExtractor(BaseReviewExtractor):
    platform_id = "g2"
    platform_name = "G2"
    platform_category = "app_store"
    allowed_domains = ("g2.com", "data.g2.com")
    requires_api_key = True
    required_env_var = "G2_API_TOKEN"
    SAFE_MODE_HTML_DISABLED = True
    SAFE_MODE_THIRD_PARTY_INGESTION_GATED = True

    _SLUG_RE = re.compile(r"/products/([a-z0-9-]+)(?:/reviews)?(?:[/?#]|$)", re.IGNORECASE)

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        m = cls._SLUG_RE.search(urlparse(url).path or "")
        return m.group(1).lower() if m else None

    @classmethod
    def assess_access_mode(cls, api_token: Optional[str] = None) -> Dict[str, object]:
        has_token = bool((api_token if api_token is not None else get_env_credential("G2_API_TOKEN")).strip())
        if not has_token:
            mode = "NOT_CONFIGURED"
        elif cls.SAFE_MODE_THIRD_PARTY_INGESTION_GATED:
            mode = "ACCESS_RESTRICTED"
        else:
            mode = "AUTHENTICATION_REQUIRED"
        return {
            "g2_access_mode": mode,
            "csv_fallback_available": True,
            "html_extraction_enabled": not cls.SAFE_MODE_HTML_DISABLED,
            "ml_analysis_allowed": False,
            "db_persistence_allowed": False,
        }

    def _fetch_via_official_api(
        self,
        http_client: httpx.Client,
        slug: str,
        api_token: str,
        product_meta: Dict[str, object],
    ) -> Dict[str, object]:
        headers = {
            "Authorization": f"Token token={api_token}",
            "Content-Type": "application/vnd.api+json",
            "Accept": "application/vnd.api+json",
        }
        prod_resp = safe_http_get(
            http_client,
            "https://data.g2.com/api/v2/products",
            self.allowed_domains,
            self.platform_name,
            self.platform_id,
            headers=headers,
            params={"filter[slug]": slug},
        )
        if prod_resp.status_code == 401:
            raise PlatformAccessRestrictedError(
                "G2 API rejected G2_API_TOKEN (HTTP 401). Authentication is required.",
                platform=self.platform_id,
                product=product_meta,
                restriction_type="authentication_required",
            )
        if prod_resp.status_code == 403:
            raise PlatformAccessRestrictedError(
                "G2 API denied access (HTTP 403). Approved G2 eligibility and data-use authorization are required.",
                platform=self.platform_id,
                product=product_meta,
                restriction_type="access_restricted",
            )
        if prod_resp.status_code == 429:
            raise ApiQuotaExceededError(
                "G2 API quota or rate limit exceeded (HTTP 429).",
                platform=self.platform_id,
            )
        if prod_resp.status_code >= 400:
            raise PlatformExtractionError(
                f"G2 API returned HTTP {prod_resp.status_code}.",
                error_code="request_error",
                status_code=502,
                platform=self.platform_id,
            )

        prod_data = prod_resp.json().get("data") or []
        if not prod_data:
            raise PlatformReviewsUnavailableError(
                f"G2 product '{slug}' was not found via G2 API.",
                platform=self.platform_id,
                status_code=404,
                product=product_meta,
            )
        g2_prod_id = prod_data[0].get("id")
        prod_name = str(((prod_data[0].get("attributes") or {}).get("name")) or slug)

        resp_reviews = safe_http_get(
            http_client,
            "https://data.g2.com/api/v2/survey-responses",
            self.allowed_domains,
            self.platform_name,
            self.platform_id,
            headers=headers,
            params={"filter[product_id]": g2_prod_id, "page[size]": 25},
        )
        if resp_reviews.status_code == 401:
            raise PlatformAccessRestrictedError(
                "G2 Survey Responses API rejected G2_API_TOKEN (HTTP 401). Authentication is required.",
                platform=self.platform_id,
                product=product_meta,
                restriction_type="authentication_required",
            )
        if resp_reviews.status_code == 403:
            raise PlatformAccessRestrictedError(
                "G2 Survey Responses API denied access (HTTP 403). Approved G2 eligibility is required.",
                platform=self.platform_id,
                product=product_meta,
                restriction_type="access_restricted",
            )
        if resp_reviews.status_code == 429:
            raise ApiQuotaExceededError("G2 API quota or rate limit exceeded (HTTP 429).", platform=self.platform_id)
        if resp_reviews.status_code >= 400:
            raise PlatformExtractionError(
                f"G2 Survey Responses API returned HTTP {resp_reviews.status_code}.",
                error_code="request_error",
                status_code=502,
                platform=self.platform_id,
            )

        reviews: List[Dict[str, object]] = []
        for idx, item in enumerate(resp_reviews.json().get("data") or [], start=1):
            attrs = item.get("attributes") or {}
            comment_answers = attrs.get("comment_answers") or {}
            parts = []
            for k in ("love", "hate", "benefits", "recommendations"):
                val = (comment_answers.get(k) or {}).get("value") if isinstance(comment_answers.get(k), dict) else None
                if val:
                    parts.append(str(val).strip())
            body = " ".join(parts)
            title = str(attrs.get("title") or "")
            if not title and not body:
                continue
            reviews.append(
                build_normalized_review(
                    review_id=str(item.get("id") or f"g2_{idx}"),
                    review_title=title,
                    review_text=body,
                    rating=parse_rating_value(attrs.get("star_rating"), default=None),
                    reviewer_name=str(attrs.get("user_name") or ""),
                    review_date=normalize_date_str(attrs.get("submitted_at")),
                    verified_purchase=bool(attrs.get("is_verified")) if "is_verified" in attrs else None,
                    helpful_votes=parse_helpful_votes(attrs.get("votes_up")),
                    source_platform=self.platform_id,
                    product_id=slug,
                )
            )
        return {"product_title": prod_name, "reviews": reviews}

    def extract(self, url: str, client: Optional[httpx.Client] = None) -> Dict[str, object]:
        cleaned_url = url.strip()
        slug = self.extract_product_id(cleaned_url)
        if not slug:
            raise InvalidIdentifierError(
                "No G2 product slug was found in this URL (expected https://www.g2.com/products/<slug>/reviews).",
                platform=self.platform_id,
            )

        product_meta = {
            "product_id": slug,
            "domain": "g2.com",
            "url": cleaned_url,
            "source_page": cleaned_url,
        }

        owns_client = client is None
        http_client = client or httpx.Client(timeout=12.0, follow_redirects=True, headers=DEFAULT_HTTP_HEADERS)

        try:
            api_token = get_env_credential("G2_API_TOKEN")
            if not api_token:
                raise ApiCredentialMissingError(
                    "G2 public HTML/JSON-LD extraction is disabled in Safe-Mode and G2_API_TOKEN is not configured. "
                    "ReviewShield requires verified G2 API eligibility and written data-use authorization before "
                    "automated G2 review ingestion. Manual CSV/XLSX upload remains available provided you hold "
                    "appropriate rights to analyze the uploaded dataset.",
                    platform=self.platform_id,
                    required_env_var="G2_API_TOKEN",
                )

            if self.SAFE_MODE_THIRD_PARTY_INGESTION_GATED:
                raise PlatformAccessRestrictedError(
                    "G2 automated third-party review ingestion is disabled in Safe-Mode: G2_API_TOKEN alone does "
                    "not verify approved G2 API eligibility or written permission for automated ML analysis and "
                    "storage under G2 Terms of Use. Manual CSV/XLSX upload remains available as a fallback, provided "
                    "you hold appropriate rights to upload and analyze those G2 review exports.",
                    platform=self.platform_id,
                    product=product_meta,
                    restriction_type="access_restricted",
                )

            api_res = self._fetch_via_official_api(http_client, slug, api_token, product_meta)
            if not api_res["reviews"]:
                raise PlatformReviewsUnavailableError(
                    f"No reviews were returned by G2 API for '{slug}'.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )
            product_meta["title"] = api_res["product_title"] or slug
            return {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": api_res["reviews"],
            }
        finally:
            if owns_client:
                http_client.close()


class YelpReviewExtractor(BaseReviewExtractor):
    platform_id = "yelp"
    platform_name = "Yelp"
    platform_category = "business"
    allowed_domains = ("yelp.com", "yelp.co.uk", "yelp.ca", "api.yelp.com")
    requires_api_key = True
    required_env_var = "YELP_API_KEY"
    MAX_EXCERPTS_PER_BUSINESS = 3
    SAFE_MODE_HTML_DISABLED = True

    _BIZ_RE = re.compile(r"/biz/([A-Za-z0-9_-]+)(?:[/?#]|$)", re.IGNORECASE)

    @classmethod
    def extract_business_alias(cls, url: str) -> Optional[str]:
        m = cls._BIZ_RE.search(urlparse(url).path or "")
        return m.group(1) if m else None

    @classmethod
    def assess_access_mode(cls, api_key: Optional[str] = None) -> Dict[str, object]:
        has_key = bool((api_key if api_key is not None else get_env_credential("YELP_API_KEY")).strip())
        return {
            "yelp_access_mode": "OFFICIAL_API_GATED" if has_key else "NOT_CONFIGURED",
            "csv_fallback_available": True,
            "html_extraction_enabled": not cls.SAFE_MODE_HTML_DISABLED,
            "ml_analysis_allowed": False,
            "db_persistence_allowed": False,
            "max_excerpts_per_business": cls.MAX_EXCERPTS_PER_BUSINESS,
        }

    def extract(
        self,
        url: str,
        client: Optional[httpx.Client] = None,
        review_limit: Optional[int] = None,
    ) -> Dict[str, object]:
        cleaned_url = url.strip()
        alias = self.extract_business_alias(cleaned_url)
        if not alias:
            raise InvalidIdentifierError(
                "No Yelp business alias was found in this URL (expected https://www.yelp.com/biz/<business-alias>).",
                platform=self.platform_id,
            )

        api_key = get_env_credential("YELP_API_KEY")
        if not api_key:
            raise ApiCredentialMissingError(
                "Yelp Fusion/Places API requires YELP_API_KEY (public HTML extraction is disabled), and "
                "automated ML scoring of Yelp reviews is gated. Configure YELP_API_KEY for excerpt-only access "
                "or use manual CSV/XLSX upload provided you hold appropriate rights for the dataset.",
                platform=self.platform_id,
                required_env_var="YELP_API_KEY",
            )

        eff_limit = (
            max(1, min(int(review_limit), self.MAX_EXCERPTS_PER_BUSINESS))
            if review_limit is not None
            else self.MAX_EXCERPTS_PER_BUSINESS
        )

        product_meta = {
            "product_id": alias,
            "domain": normalize_host(urlparse(cleaned_url).hostname),
            "url": cleaned_url,
            "source_page": f"https://api.yelp.com/v3/businesses/{alias}/reviews",
        }

        owns_client = client is None
        http_client = client or httpx.Client(timeout=12.0, follow_redirects=True, headers=DEFAULT_HTTP_HEADERS)

        try:
            headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
            resp = safe_http_get(
                http_client,
                f"https://api.yelp.com/v3/businesses/{alias}/reviews",
                self.allowed_domains,
                self.platform_name,
                self.platform_id,
                headers=headers,
            )
            if resp.status_code == 401:
                raise PlatformAccessRestrictedError(
                    "Yelp Fusion API rejected YELP_API_KEY (HTTP 401 authentication required). Verify your YELP_API_KEY.",
                    platform=self.platform_id,
                    product=product_meta,
                    restriction_type="authentication_required",
                )
            if resp.status_code == 403:
                body_lower = (resp.text or "").lower()
                r_type = (
                    "authentication_required"
                    if any(tok in body_lower for tok in ("invalid", "unauthorized", "api key", "token"))
                    else "access_restricted"
                )
                raise PlatformAccessRestrictedError(
                    "Yelp Fusion/Places API denied access (HTTP 403). Verify plan tier and permissions; paid API access does not grant ML permissions.",
                    platform=self.platform_id,
                    product=product_meta,
                    restriction_type=r_type,
                )
            if resp.status_code == 429:
                raise ApiQuotaExceededError(
                    "Yelp Fusion API daily quota or rate limit exceeded (HTTP 429).",
                    platform=self.platform_id,
                )
            if resp.status_code == 404:
                raise PlatformReviewsUnavailableError(
                    f"Yelp business '{alias}' was not found (HTTP 404).",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )
            if resp.status_code >= 400:
                raise PlatformExtractionError(
                    f"Yelp Fusion API returned HTTP {resp.status_code}.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )

            try:
                payload = resp.json()
            except ValueError as exc:
                raise PlatformExtractionError(
                    "Yelp Fusion API returned invalid JSON.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                    product=product_meta,
                ) from exc

            if not isinstance(payload, dict):
                raise PlatformExtractionError(
                    "Yelp Fusion API returned a malformed response payload.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                    product=product_meta,
                )

            raw_reviews = payload.get("reviews")
            if raw_reviews is not None and not isinstance(raw_reviews, list):
                raise PlatformExtractionError(
                    "Yelp Fusion API returned malformed 'reviews' list.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                    product=product_meta,
                )

            reviews: List[Dict[str, object]] = []
            seen_ids = set()
            for idx, r in enumerate(raw_reviews or [], start=1):
                if not isinstance(r, dict):
                    continue
                body = " ".join(str(r.get("text") or "").split())
                if not body:
                    continue
                rid = str(r.get("id") or f"yelp_{idx}")
                if rid in seen_ids:
                    continue
                seen_ids.add(rid)
                user = r.get("user") if isinstance(r.get("user"), dict) else {}
                reviews.append(
                    build_normalized_review(
                        review_id=rid,
                        review_title="",
                        review_text=body,
                        rating=parse_rating_value(r.get("rating"), default=None),
                        reviewer_name=str(user.get("name") or ""),
                        reviewer_id=str(user.get("id") or ""),
                        review_date=normalize_date_str(r.get("time_created")),
                        verified_purchase=None,
                        helpful_votes=None,
                        source_platform=self.platform_id,
                        product_id=alias,
                    )
                )
                if len(reviews) >= eff_limit:
                    break

            if not reviews:
                raise PlatformReviewsUnavailableError(
                    f"Yelp Fusion API returned zero reviews for '{alias}'.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            product_meta["title"] = alias.replace("-", " ").title()
            return {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
                "access_mode": "official_api",
                "limitations": (
                    f"Yelp Fusion/Places API returns at most {self.MAX_EXCERPTS_PER_BUSINESS} truncated review excerpts "
                    "per business with no pagination. YELP_API_KEY and paid API tiers do not grant ML classification or "
                    "permanent storage permissions under Yelp Terms of Use."
                ),
            }
        finally:
            if owns_client:
                http_client.close()


GOOGLE_PLACES_BILLING_DISCLOSURE = (
    "Requesting the reviews field triggers the Places API (New) Place Details Enterprise + Atmosphere SKU. "
    "Google Cloud Billing must be enabled. Charges depend on current Google Maps Platform pricing."
)


def _safe_http_url(raw_url: object) -> Optional[str]:
    text = str(raw_url or "").strip()
    if not text:
        return None
    try:
        parsed = urlparse(text)
    except Exception:
        return None
    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return text
    return None


class GooglePlacesReviewExtractor(BaseReviewExtractor):
    platform_id = "google_places"
    platform_name = "Google Maps / Places"
    platform_category = "business"
    allowed_domains = ("google.com", "maps.google.com", "places.googleapis.com")
    requires_api_key = True
    required_env_var = "GOOGLE_PLACES_API_KEY"
    MAX_REVIEWS_PER_PLACE = 5

    _PLACE_ID_RE = re.compile(r"(ChIJ[A-Za-z0-9_-]{10,})")
    _API_PLACE_PATH_RE = re.compile(r"/v1/places/([A-Za-z0-9_-]+)(?:[/?#]|$)", re.IGNORECASE)
    _SAFE_PLACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,256}$")
    _MAPS_NAME_RE = re.compile(r"/maps/place/([^/@?#]+)", re.IGNORECASE)

    @classmethod
    def matches_url(cls, hostname: Optional[str], path: str = "") -> bool:
        if not hostname:
            return False
        h = hostname.strip().lower()
        if h == "places.googleapis.com" or h.startswith("maps.google."):
            return True
        if host_matches_domain(h, ("google.com",)) and (path or "").lower().startswith("/maps"):
            return True
        return False

    @classmethod
    def _clean_place_id(cls, raw_id: str) -> str:
        candidate = (raw_id or "").strip()
        if candidate.lower().startswith("places/"):
            candidate = candidate[len("places/") :].strip()
        return candidate

    @classmethod
    def extract_place_id_or_query(cls, url: str) -> Dict[str, str]:
        parsed = urlparse(url)
        qs = parse_qs(parsed.query)
        for key in ("query_place_id", "place_id", "placeid"):
            for v in qs.get(key) or []:
                cleaned = cls._clean_place_id(v)
                if cleaned:
                    return {"place_id": cleaned, "query": ""}

        m_api_path = cls._API_PLACE_PATH_RE.search(parsed.path or "")
        if m_api_path:
            cleaned = cls._clean_place_id(m_api_path.group(1))
            if cleaned and not cleaned.startswith("places:"):
                return {"place_id": cleaned, "query": ""}

        m_pid = cls._PLACE_ID_RE.search(url)
        if m_pid:
            return {"place_id": m_pid.group(1), "query": ""}

        m_name = cls._MAPS_NAME_RE.search(parsed.path or "")
        if m_name:
            name = unquote(m_name.group(1)).replace("+", " ").strip()
            if name:
                return {"place_id": "", "query": name}

        for v in qs.get("q") or []:
            if v.strip():
                return {"place_id": "", "query": v.strip()}

        return {"place_id": "", "query": ""}

    def _raise_for_google_places_error(
        self,
        resp: httpx.Response,
        *,
        context_label: str,
        target_label: str,
        product_meta: Optional[Dict[str, object]] = None,
    ) -> None:
        err_obj: Dict[str, object] = {}
        try:
            body_json = resp.json()
            if isinstance(body_json, dict) and isinstance(body_json.get("error"), dict):
                err_obj = body_json["error"]
        except ValueError:
            err_obj = {}

        status_str = str(err_obj.get("status") or "").upper()
        msg_str = str(err_obj.get("message") or "")
        details = err_obj.get("details")
        reasons = {
            str(d.get("reason") or "").upper()
            for d in (details if isinstance(details, list) else [])
            if isinstance(d, dict)
        }
        err_lower = f"{status_str} {msg_str} {' '.join(reasons)} {resp.text or ''}".lower()

        if (
            resp.status_code == 429
            or status_str == "RESOURCE_EXHAUSTED"
            or "quota" in err_lower
            or "rate limit" in err_lower
        ):
            raise ApiQuotaExceededError(
                "Google Places API (New) rate limit or quota exceeded (HTTP 429). Please retry later or use CSV upload.",
                platform=self.platform_id,
            )

        if (
            resp.status_code == 401
            or status_str == "UNAUTHENTICATED"
            or "API_KEY_INVALID" in reasons
            or "api key not valid" in err_lower
            or "invalid api key" in err_lower
        ):
            raise PlatformAccessRestrictedError(
                "Google Places API (New) rejected GOOGLE_PLACES_API_KEY (authentication failed). Verify your API key.",
                platform=self.platform_id,
                product=product_meta,
                restriction_type="authentication_required",
            )

        if resp.status_code == 403 or status_str == "PERMISSION_DENIED":
            if (
                "BILLING_DISABLED" in reasons
                or "SERVICE_DISABLED" in reasons
                or "billing" in err_lower
                or "has not been used" in err_lower
                or "places.googleapis.com" in err_lower
            ):
                raise PlatformAccessRestrictedError(
                    "Google Places API (New) access denied (HTTP 403): ensure Cloud Billing and Places API (New) are enabled for this project.",
                    platform=self.platform_id,
                    product=product_meta,
                    restriction_type="http_403_access_restriction",
                )
            raise PlatformAccessRestrictedError(
                "Google Places API (New) denied access (HTTP 403): check key restrictions and permissions.",
                platform=self.platform_id,
                product=product_meta,
                restriction_type="http_403_access_restriction",
            )

        if resp.status_code == 404 or status_str == "NOT_FOUND":
            raise PlatformReviewsUnavailableError(
                f"Google Place '{target_label}' was not found via Google Places API (New) (HTTP 404).",
                platform=self.platform_id,
                status_code=404,
                product=product_meta,
            )

        if resp.status_code >= 400:
            raise PlatformExtractionError(
                f"Google Places API (New) returned HTTP {resp.status_code} during {context_label}.",
                error_code="request_error",
                status_code=502,
                platform=self.platform_id,
                product=product_meta,
            )

    def extract(
        self,
        url: str,
        client: Optional[httpx.Client] = None,
        review_limit: Optional[int] = None,
    ) -> Dict[str, object]:
        cleaned_url = url.strip()
        ident = self.extract_place_id_or_query(cleaned_url)
        place_id = ident["place_id"]
        place_query = ident["query"]

        if place_id and not self._SAFE_PLACE_ID_RE.match(place_id):
            raise InvalidIdentifierError(
                "The Google Place ID in this URL contains invalid characters.",
                platform=self.platform_id,
            )

        if not place_id and not place_query:
            raise InvalidIdentifierError(
                "No Google Place ID or place name was found in this Google Maps URL.",
                platform=self.platform_id,
            )

        api_key = get_env_credential("GOOGLE_PLACES_API_KEY")
        if not api_key:
            raise ApiCredentialMissingError(
                "Google Places API requires the GOOGLE_PLACES_API_KEY environment variable to fetch place reviews. "
                "Configure GOOGLE_PLACES_API_KEY or use the CSV review upload fallback below.",
                platform=self.platform_id,
                required_env_var="GOOGLE_PLACES_API_KEY",
            )

        eff_limit = (
            max(1, min(int(review_limit), self.MAX_REVIEWS_PER_PLACE))
            if review_limit is not None
            else self.MAX_REVIEWS_PER_PLACE
        )

        owns_client = client is None
        http_client = client or httpx.Client(timeout=12.0, follow_redirects=True, headers=DEFAULT_HTTP_HEADERS)

        try:
            # Resolve place_id via documented Places API (New) searchText when URL only has place name/query
            if not place_id:
                try:
                    search_resp = http_client.post(
                        "https://places.googleapis.com/v1/places:searchText",
                        headers={
                            "Content-Type": "application/json",
                            "X-Goog-Api-Key": api_key,
                            "X-Goog-FieldMask": "places.id,places.displayName",
                        },
                        json={"textQuery": place_query},
                    )
                except httpx.TimeoutException as exc:
                    raise PlatformTimeoutError(
                        "The request to Google Places API (New) timed out.",
                        platform=self.platform_id,
                    ) from exc
                except httpx.RequestError as exc:
                    raise PlatformRequestError(
                        f"Unable to reach Google Places API (New) ({exc.__class__.__name__}).",
                        platform=self.platform_id,
                    ) from exc

                self._raise_for_google_places_error(
                    search_resp,
                    context_label="place lookup (searchText)",
                    target_label=place_query,
                )
                try:
                    search_data = search_resp.json()
                except ValueError as exc:
                    raise PlatformExtractionError(
                        "Google Places API (New) searchText returned invalid JSON.",
                        error_code="request_error",
                        status_code=502,
                        platform=self.platform_id,
                    ) from exc
                if not isinstance(search_data, dict):
                    raise PlatformExtractionError(
                        "Google Places API (New) searchText returned a malformed response.",
                        error_code="request_error",
                        status_code=502,
                        platform=self.platform_id,
                    )
                places = search_data.get("places")
                if places is not None and not isinstance(places, list):
                    raise PlatformExtractionError(
                        "Google Places API (New) searchText returned malformed 'places' data.",
                        error_code="request_error",
                        status_code=502,
                        platform=self.platform_id,
                    )
                if not places:
                    raise PlatformReviewsUnavailableError(
                        f"No Google Place matched '{place_query}'.",
                        platform=self.platform_id,
                        status_code=404,
                    )
                first_place = places[0] if isinstance(places[0], dict) else {}
                place_id = self._clean_place_id(str(first_place.get("id") or ""))
                if not place_id or not self._SAFE_PLACE_ID_RE.match(place_id):
                    raise PlatformExtractionError(
                        f"Google Places API (New) searchText did not return a valid place ID for '{place_query}'.",
                        error_code="request_error",
                        status_code=502,
                        platform=self.platform_id,
                    )

            details_url = f"https://places.googleapis.com/v1/places/{place_id}"
            product_meta: Dict[str, object] = {
                "product_id": place_id,
                "domain": "google.com/maps",
                "url": cleaned_url,
                "source_page": details_url,
                "attribution": "Powered by Google / Google Maps",
            }

            resp = safe_http_get(
                http_client,
                details_url,
                self.allowed_domains,
                self.platform_name,
                self.platform_id,
                headers={
                    "Content-Type": "application/json",
                    "X-Goog-Api-Key": api_key,
                    "X-Goog-FieldMask": "id,displayName,rating,userRatingCount,googleMapsUri,reviews",
                },
            )
            self._raise_for_google_places_error(
                resp,
                context_label="place details",
                target_label=place_id,
                product_meta=product_meta,
            )

            try:
                data = resp.json()
            except ValueError as exc:
                raise PlatformExtractionError(
                    "Google Places API (New) returned invalid JSON in place details response.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                    product=product_meta,
                ) from exc

            if not isinstance(data, dict):
                raise PlatformExtractionError(
                    "Google Places API (New) returned a malformed place details payload.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                    product=product_meta,
                )

            canonical_id = self._clean_place_id(str(data.get("id") or "")) or place_id
            product_meta["product_id"] = canonical_id
            display_name_obj = data.get("displayName")
            display_name = (
                " ".join(str(display_name_obj.get("text") or "").split())
                if isinstance(display_name_obj, dict)
                else ""
            ) or place_query or canonical_id
            place_maps_uri = _safe_http_url(data.get("googleMapsUri"))
            if place_maps_uri:
                product_meta["google_maps_uri"] = place_maps_uri

            raw_reviews = data.get("reviews")
            if raw_reviews is not None and not isinstance(raw_reviews, list):
                raise PlatformExtractionError(
                    "Google Places API (New) returned malformed 'reviews' data.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                    product=product_meta,
                )

            reviews: List[Dict[str, object]] = []
            review_attributions: List[Dict[str, Optional[str]]] = []
            seen_ids = set()
            for idx, r in enumerate(raw_reviews or [], start=1):
                if not isinstance(r, dict):
                    continue
                text_obj = r.get("text")
                orig_obj = r.get("originalText")
                body = ""
                if isinstance(text_obj, dict) and text_obj.get("text"):
                    body = " ".join(str(text_obj.get("text") or "").split())
                if not body and isinstance(orig_obj, dict) and orig_obj.get("text"):
                    body = " ".join(str(orig_obj.get("text") or "").split())
                if not body:
                    continue

                rid = str(r.get("name") or f"gplace_{canonical_id}_{idx}")
                if rid in seen_ids:
                    continue
                seen_ids.add(rid)

                author_obj = r.get("authorAttribution") if isinstance(r.get("authorAttribution"), dict) else {}
                author_display_name = " ".join(str(author_obj.get("displayName") or "").split())
                rel_time = " ".join(str(r.get("relativePublishTimeDescription") or "").split())

                reviews.append(
                    build_normalized_review(
                        review_id=rid,
                        review_title="",
                        review_text=body,
                        rating=parse_rating_value(r.get("rating"), default=None),
                        reviewer_name=author_display_name,
                        reviewer_id="",
                        review_date=normalize_date_str(r.get("publishTime")),
                        verified_purchase=None,
                        helpful_votes=None,
                        source_platform=self.platform_id,
                        product_id=canonical_id,
                    )
                )
                review_attributions.append(
                    {
                        "review_id": rid,
                        "author_display_name": author_display_name or None,
                        "author_uri": _safe_http_url(author_obj.get("uri")),
                        "author_photo_uri": _safe_http_url(author_obj.get("photoUri")),
                        "review_google_maps_uri": _safe_http_url(r.get("googleMapsUri")),
                        "flag_content_uri": _safe_http_url(r.get("flagContentUri")),
                        "relative_publish_time_description": rel_time or None,
                    }
                )
                if len(reviews) >= eff_limit:
                    break

            if not reviews:
                raise PlatformReviewsUnavailableError(
                    f"No reviews were returned by Google Places API (New) for '{display_name}'.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            total_rating_count = data.get("userRatingCount")
            if isinstance(total_rating_count, int) and total_rating_count > len(reviews):
                coverage_note = (
                    f"Partial review coverage: Google Places API (New) returned {len(reviews)} of "
                    f"{total_rating_count} total ratings (API limit: max {self.MAX_REVIEWS_PER_PLACE} "
                    "relevance-sorted reviews per place, no review pagination)."
                )
            else:
                coverage_note = (
                    f"Google Places API (New) Place Details returns at most {self.MAX_REVIEWS_PER_PLACE} "
                    "relevance-sorted reviews per place with no review pagination (partial review coverage)."
                )
            limitation_note = f"{coverage_note} {GOOGLE_PLACES_BILLING_DISCLOSURE}"

            product_meta["title"] = display_name
            google_places_attribution: Dict[str, object] = {
                "branding": "Google Maps",
                "attribution_text": "Powered by Google / Google Maps",
                "place_id": canonical_id,
                "place_google_maps_uri": place_maps_uri,
                "billing_tier": "Places API (New) Place Details Enterprise + Atmosphere SKU",
                "billing_disclosure": GOOGLE_PLACES_BILLING_DISCLOSURE,
                "ml_analysis_gated": True,
                "persistence_prohibited": True,
                "review_attributions": review_attributions,
            }
            return {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
                "google_places_attribution": google_places_attribution,
                "access_mode": "official_api",
                "pages_fetched": 1,
                "limitations": limitation_note,
            }
        finally:
            if owns_client:
                http_client.close()
