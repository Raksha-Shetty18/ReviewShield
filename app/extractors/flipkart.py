import ipaddress
import re
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import httpx
from bs4 import BeautifulSoup

from app.extractors.base import (
    BaseReviewExtractor,
    DEFAULT_HTTP_HEADERS,
    InvalidIdentifierError,
    InvalidProductUrlError,
    PlatformAccessRestrictedError,
    PlatformExtractionError,
    PlatformRateLimitError,
    PlatformRequestError,
    PlatformReviewsUnavailableError,
    PlatformTimeoutError,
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
)

_NON_PRODUCT_PATH_PREFIXES = (
    "/search",
    "/account",
    "/login",
    "/signup",
    "/checkout",
    "/viewcart",
    "/cart",
    "/wishlist",
    "/helpcentre",
)

_FLIPKART_SOFT_BLOCK_MARKERS = (
    "please verify you are human",
    "unusual traffic",
    "recaptcha",
    "access denied",
    "enter otp",
)


class FlipkartReviewExtractor(BaseReviewExtractor):
    platform_id = "flipkart"
    platform_name = "Flipkart"
    platform_category = "shopping"
    allowed_domains = ("flipkart.com",)

    # Real Flipkart product/item identifiers:
    # - Query `pid`: uppercase FSN containing both letters and digits (e.g. MOBG6VF5Q82T3X9M, MOBTEST123)
    # - Path `/p/` or `/product-reviews/`: `itm` prefix + alphanumeric containing at least one digit,
    #   or uppercase FSN containing both letters and digits
    # - Query `lid` fallback: `LST` prefix + uppercase letters and digits
    _PID_RE = re.compile(r"^(?=.*[A-Z])(?=.*\d)[A-Z0-9]{10,24}$")
    _ITM_RE = re.compile(r"^itm(?=.*\d)[A-Za-z0-9]{8,22}$", re.IGNORECASE)
    _LID_RE = re.compile(r"^LST(?=.*[A-Z])(?=.*\d)[A-Z0-9]{12,32}$")
    _PATH_SEG_RE = re.compile(r"/(?:p|product-reviews)/([A-Za-z0-9]{8,24})(?:[/?#]|$)", re.IGNORECASE)

    @classmethod
    def is_valid_product_id(cls, candidate: Optional[str]) -> bool:
        if not candidate or not isinstance(candidate, str):
            return False
        cleaned = candidate.strip()
        return bool(
            cls._PID_RE.match(cleaned)
            or cls._ITM_RE.match(cleaned)
            or cls._LID_RE.match(cleaned)
        )

    @classmethod
    def _is_non_product_path(cls, path: str) -> bool:
        low = (path or "").strip().lower()
        return any(low == prefix or low.startswith(prefix + "/") for prefix in _NON_PRODUCT_PATH_PREFIXES)

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        if not url or not isinstance(url, str):
            return None
        parsed = urlparse(url.strip())
        path = parsed.path or ""
        if cls._is_non_product_path(path):
            return None

        qs = parse_qs(parsed.query)
        has_pid_param = "pid" in qs
        for v in qs.get("pid") or []:
            cleaned = v.strip()
            if cls._PID_RE.match(cleaned):
                return cleaned

        # Check path `/p/<id>` or `/product-reviews/<id>`
        match = cls._PATH_SEG_RE.search(path)
        if match:
            seg = match.group(1).strip()
            if cls._ITM_RE.match(seg) or cls._PID_RE.match(seg):
                # Do not accept URL with an explicitly invalid pid query param unless path has valid item ID
                return seg

        # Only accept `lid` as fallback when not a broken pid query
        if not has_pid_param:
            for v in qs.get("lid") or []:
                cleaned = v.strip()
                if cls._LID_RE.match(cleaned):
                    return cleaned
        return None

    @classmethod
    def is_short_or_share_url(cls, url: str) -> bool:
        if not url or not isinstance(url, str):
            return False
        parsed = urlparse(url.strip())
        host = (parsed.hostname or "").lower()
        path = (parsed.path or "").strip()
        low_path = path.lower()
        if re.match(r"^/(?:s|dl)/.+$", low_path):
            return True
        if host == "dl.flipkart.com" and len(low_path.strip("/")) >= 3 and re.match(r"^/[A-Za-z0-9!_-]+", path):
            return low_path not in ("/", "/s", "/s/", "/dl", "/dl/")
        return False

    @staticmethod
    def _is_meaningful_review_text(title: str, body: str) -> bool:
        """
        Reject bare product/seller ratings (e.g. '4.5', '4.3 ★', '5 out of 5 stars',
        'Seller Rating: 4.8') so ratings are never treated as customer review text.
        """
        combined = " ".join(f"{title} {body}".split()).strip()
        if not combined:
            return False
        # Strip pure rating phrases to ensure real alphabetic customer commentary remains
        stripped = re.sub(
            r"^\s*(?:seller\s+rating|product\s+rating|overall\s+rating)?\s*[:\-]?\s*"
            r"\d+(?:\.\d+)?\s*(?:/\s*5|out\s+of\s+5\s+stars?|stars?|★)?\s*$",
            "",
            combined,
            flags=re.IGNORECASE,
        ).strip()
        if not stripped:
            return False
        if re.match(
            r"^\s*[\d,]+\s+ratings?(?:\s*(?:&|and)\s*[\d,]+\s+reviews?)?\s*$",
            stripped,
            flags=re.IGNORECASE,
        ):
            return False
        alpha_chars = re.findall(r"[A-Za-z]", stripped)
        return len(alpha_chars) >= 2

    @classmethod
    def parse_html(
        cls,
        html: str,
        product_id: str,
        *,
        page_num: int = 1,
    ) -> Dict[str, object]:
        if not html or not html.strip():
            raise PlatformExtractionError(
                "Received an empty response from Flipkart.",
                error_code="extraction_error",
                status_code=422,
                platform=cls.platform_id,
            )

        soup = BeautifulSoup(html, "lxml")
        product_title = ""
        for sel in ("span.VU-ZEz", "span.B_NuCI", "h1._6EBuvT", "h1"):
            el = soup.select_one(sel)
            if el:
                txt = " ".join(el.get_text(" ", strip=True).split())
                if txt:
                    product_title = txt
                    break

        jsonld_title, raw_jsonld_reviews = extract_jsonld_product_and_reviews(
            soup, product_id=product_id, source_platform=cls.platform_id
        )
        jsonld_reviews = [
            r
            for r in raw_jsonld_reviews
            if cls._is_meaningful_review_text(
                str(r.get("review_title") or ""), str(r.get("review_text") or "")
            )
        ]
        if not product_title:
            product_title = jsonld_title or extract_clean_html_title(
                soup, suffixes=(r"\s*[-|:]\s*Flipkart.*$", r"\s*Buy\s+")
            )

        reviews: List[Dict[str, object]] = []
        seen = set()

        card_selectors = [
            "div.cPHDOP div.col.EPCmJX",
            "div._27M-vq",
            '[data-testid="review-card"]',
            'div[itemprop="review"]',
        ]
        cards = []
        for sel in card_selectors:
            found = soup.select(sel)
            if found:
                cards = found
                break

        for idx, card in enumerate(cards, start=1):
            # Ignore aggregate/seller rating blocks if nested inside matched containers
            if card.select_one("[itemprop='aggregateRating'], .seller-rating, .product-rating-summary") and not card.select_one(
                "div.ZmyHeo, div.t-ZTKy, [itemprop='reviewBody'], p.z9E0IG, p._2-N8zT"
            ):
                continue

            title_el = card.select_one("p.z9E0IG, p._2-N8zT, [itemprop='name']")
            body_el = card.select_one("div.ZmyHeo, div.t-ZTKy, [itemprop='reviewBody']")
            rating_el = card.select_one("div.XQDdHH, div._3LWZlK, [itemprop='ratingValue']")
            author_el = card.select_one("p._2sc7ZR._2V5EHH, p._2NsDsF, [itemprop='author']")
            helpful_el = card.select_one("span._1LmwT9, span.tl9VpF, [data-testid='helpful-count']")

            date_str = ""
            meta_ps = card.select("p._2sc7ZR, p._2NsDsF, span.review-date")
            if len(meta_ps) >= 2:
                date_str = normalize_date_str(meta_ps[-1].get_text(" ", strip=True))
            elif card.select_one("[itemprop='datePublished']"):
                date_str = normalize_date_str(
                    card.select_one("[itemprop='datePublished']").get_text(" ", strip=True)
                )

            title = " ".join(title_el.get_text(" ", strip=True).split()) if title_el else ""
            body = " ".join(body_el.get_text(" ", strip=True).split()) if body_el else ""
            body = re.sub(r"\s*READ MORE\s*$", "", body, flags=re.IGNORECASE).strip()

            # Do not treat product/seller ratings alone as customer review text
            if not cls._is_meaningful_review_text(title, body):
                continue

            dedup_key = (title, body[:120])
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            card_rid = str(card.get("id") or card.get("data-review-id") or "").strip()
            rev_id = card_rid if card_rid else f"fk_{product_id}_p{page_num}_{idx}"

            rating = parse_rating_value(rating_el.get_text(" ", strip=True) if rating_el else None, default=None)
            author = " ".join(author_el.get_text(" ", strip=True).split()) if author_el else ""
            verified = "certified buyer" in card.get_text(" ", strip=True).lower()
            helpful_votes = parse_helpful_votes(helpful_el.get_text(" ", strip=True)) if helpful_el else None

            reviews.append(
                build_normalized_review(
                    review_id=rev_id,
                    review_title=title,
                    review_text=body,
                    rating=rating,
                    reviewer_name=author,
                    review_date=date_str,
                    verified_purchase=verified,
                    helpful_votes=helpful_votes,
                    source_platform=cls.platform_id,
                    product_id=product_id,
                )
            )

        if not reviews and jsonld_reviews:
            reviews = jsonld_reviews

        return {
            "product_title": product_title,
            "reviews": reviews,
        }

    @staticmethod
    def _with_page_param(url: str, page: int) -> str:
        parsed = urlparse(url)
        qs = parse_qs(parsed.query, keep_blank_values=True)
        qs["page"] = [str(page)]
        return urlunparse(
            (parsed.scheme, parsed.netloc, parsed.path, parsed.params, urlencode(qs, doseq=True), "")
        )

    @classmethod
    def normalize_provider_reviews(
        cls,
        raw_reviews: Any,
        *,
        product_id: str,
        page_num: int = 1,
    ) -> List[Dict[str, object]]:
        """Normalize structured review objects returned by an authorized Flipkart review provider."""
        if not isinstance(raw_reviews, list):
            return []
        normalized: List[Dict[str, object]] = []
        seen_ids = set()
        for idx, item in enumerate(raw_reviews, start=1):
            if not isinstance(item, dict):
                continue
            if item.get("is_aggregate_rating") or item.get("type") in ("aggregate_rating", "seller_rating"):
                continue
            title = " ".join(str(item.get("review_title") or item.get("title") or "").split())
            body = " ".join(
                str(item.get("review_text") or item.get("text") or item.get("body") or item.get("content") or "").split()
            )
            if not cls._is_meaningful_review_text(title, body):
                continue
            rev_id = str(item.get("review_id") or item.get("id") or f"fk_api_{product_id}_p{page_num}_{idx}").strip()
            if rev_id in seen_ids:
                continue
            seen_ids.add(rev_id)

            rating = parse_rating_value(item.get("rating"), default=None)
            reviewer_name = " ".join(str(item.get("reviewer_name") or item.get("author") or "").split())
            reviewer_id = str(item.get("reviewer_id") or "").strip()
            review_date = normalize_date_str(item.get("review_date") or item.get("date") or item.get("created_at"))
            vp_raw = item.get("verified_purchase")
            verified = bool(vp_raw) if isinstance(vp_raw, bool) else None
            helpful = parse_helpful_votes(item.get("helpful_votes"))

            normalized.append(
                build_normalized_review(
                    review_id=rev_id,
                    review_title=title,
                    review_text=body,
                    rating=rating,
                    reviewer_name=reviewer_name,
                    reviewer_id=reviewer_id,
                    review_date=review_date,
                    verified_purchase=verified,
                    helpful_votes=helpful,
                    source_platform=cls.platform_id,
                    product_id=product_id,
                )
            )
        return normalized

    @classmethod
    def _validate_provider_endpoint_url(cls, provider_url: str) -> str:
        clean = (provider_url or "").strip()
        parsed = urlparse(clean)
        host = (parsed.hostname or "").strip().lower().rstrip(".")
        if parsed.scheme.lower() != "https" or not host:
            raise PlatformExtractionError(
                "Authorized Flipkart review provider URL must use https:// and specify a valid hostname.",
                error_code="invalid_url",
                status_code=400,
                platform=cls.platform_id,
            )
        if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or host.endswith((".local", ".internal")):
            raise PlatformExtractionError(
                "Authorized review provider URL cannot target local or internal network addresses.",
                error_code="unsafe_redirect",
                status_code=400,
                platform=cls.platform_id,
            )
        try:
            ip = ipaddress.ip_address(host.strip("[]"))
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise PlatformExtractionError(
                    "Authorized review provider URL cannot target private IP addresses.",
                    error_code="unsafe_redirect",
                    status_code=400,
                    platform=cls.platform_id,
                )
        except ValueError:
            pass
        return clean

    def fetch_via_authorized_provider(
        self,
        url: str,
        *,
        product_id: Optional[str] = None,
        api_key: str,
        provider_url: str,
        max_pages: int = 1,
        review_limit: Optional[int] = None,
        client: Optional[httpx.Client] = None,
    ) -> Dict[str, object]:
        """Fetch Flipkart product reviews from a configured, authorized third-party review-data provider."""
        cleaned_url = (url or "").strip()
        endpoint = self._validate_provider_endpoint_url(provider_url)
        resolved_pid = product_id or self.extract_product_id(cleaned_url)
        bounded_pages = max(1, min(int(max_pages or 1), 5))
        owns_client = client is None
        http_client = client or httpx.Client(timeout=12.0, follow_redirects=False, headers=DEFAULT_HTTP_HEADERS)

        collected: List[Dict[str, object]] = []
        seen_ids = set()
        product_title = ""

        try:
            if not resolved_pid and self.is_short_or_share_url(cleaned_url):
                # Follow short-link redirect strictly within verified Flipkart domains before querying provider
                redirect_client = client or httpx.Client(timeout=12.0, follow_redirects=True, headers=DEFAULT_HTTP_HEADERS)
                try:
                    red_resp = safe_http_get(
                        redirect_client, cleaned_url, self.allowed_domains, self.platform_name, self.platform_id
                    )
                    resolved_pid = self.extract_product_id(str(red_resp.url))
                finally:
                    if client is None and redirect_client is not http_client:
                        redirect_client.close()

            if not resolved_pid:
                raise InvalidIdentifierError(
                    "No valid Flipkart product identifier found in URL for provider lookup.",
                    platform=self.platform_id,
                )

            for page in range(1, bounded_pages + 1):
                try:
                    resp = http_client.get(
                        endpoint,
                        params={
                            "platform": self.platform_id,
                            "product_id": resolved_pid,
                            "url": cleaned_url,
                            "page": page,
                        },
                        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
                    )
                except httpx.TimeoutException as exc:
                    raise PlatformTimeoutError(
                        "The request to the authorized Flipkart review provider timed out.",
                        platform=self.platform_id,
                    ) from exc
                except httpx.RequestError as exc:
                    raise PlatformRequestError(
                        f"Unable to reach authorized Flipkart review provider ({exc.__class__.__name__}).",
                        platform=self.platform_id,
                        status_code=502,
                    ) from exc

                if resp.status_code == 401:
                    raise PlatformAccessRestrictedError(
                        "Authorized Flipkart review provider rejected credentials (HTTP 401).",
                        platform=self.platform_id,
                        restriction_type="authentication_required",
                    )
                if resp.status_code == 403:
                    raise PlatformAccessRestrictedError(
                        "Authorized Flipkart review provider denied access (HTTP 403).",
                        platform=self.platform_id,
                        restriction_type="http_403",
                    )
                if resp.status_code == 429:
                    raise PlatformRateLimitError(
                        "Authorized Flipkart review provider rate limit exceeded (HTTP 429).",
                        platform=self.platform_id,
                    )
                if resp.status_code >= 400:
                    raise PlatformRequestError(
                        f"Authorized Flipkart review provider returned HTTP {resp.status_code}.",
                        platform=self.platform_id,
                        status_code=502,
                    )

                try:
                    payload = resp.json()
                except Exception as exc:
                    raise PlatformExtractionError(
                        "Authorized Flipkart review provider returned invalid JSON.",
                        error_code="extraction_error",
                        status_code=502,
                        platform=self.platform_id,
                    ) from exc

                if not isinstance(payload, dict) or not isinstance(payload.get("reviews"), list):
                    raise PlatformExtractionError(
                        "Authorized Flipkart review provider returned a malformed payload (expected object with 'reviews' list).",
                        error_code="extraction_error",
                        status_code=502,
                        platform=self.platform_id,
                    )

                if not product_title and isinstance(payload.get("product_title"), str):
                    product_title = payload["product_title"].strip()

                page_reviews = self.normalize_provider_reviews(
                    payload["reviews"], product_id=resolved_pid, page_num=page
                )
                added = 0
                for rev in page_reviews:
                    rid = str(rev.get("review_id") or "")
                    content_key = (
                        str(rev.get("review_title") or ""),
                        str(rev.get("review_text") or "")[:120],
                        str(rev.get("reviewer_name") or ""),
                    )
                    if (rid and rid in seen_ids) or content_key in seen_ids:
                        continue
                    if rid:
                        seen_ids.add(rid)
                    seen_ids.add(content_key)
                    collected.append(rev)
                    added += 1
                    if review_limit is not None and len(collected) >= review_limit:
                        break

                if review_limit is not None and len(collected) >= review_limit:
                    break
                if added == 0 or payload.get("has_next_page") is False:
                    break
        finally:
            if owns_client:
                http_client.close()

        product_meta = {
            "product_id": resolved_pid,
            "domain": normalize_host(urlparse(cleaned_url).hostname) or "flipkart.com",
            "url": cleaned_url,
            "title": product_title or f"Flipkart Product ({resolved_pid})",
        }
        if not collected:
            raise PlatformReviewsUnavailableError(
                f"Authorized review provider returned 0 customer reviews for Flipkart product {resolved_pid}. "
                "Please upload a CSV/XLSX export as a fallback.",
                platform=self.platform_id,
                status_code=404,
                product=product_meta,
            )

        return {
            "platform": self.platform_id,
            "platform_name": self.platform_name,
            "product": product_meta,
            "reviews": collected,
        }

    def extract(
        self,
        url: str,
        client: Optional[httpx.Client] = None,
        *,
        max_pages: int = 1,
        review_limit: Optional[int] = None,
    ) -> Dict[str, object]:
        cleaned_url = (url or "").strip()
        if not cleaned_url:
            raise InvalidProductUrlError("Please enter a Flipkart product URL.", platform=self.platform_id)

        apify_token = get_env_credential("APIFY_API_TOKEN")
        is_direct_pid = "://" not in cleaned_url and self.is_valid_product_id(cleaned_url)
        product_id = cleaned_url if is_direct_pid else self.extract_product_id(cleaned_url)
        is_short = False if is_direct_pid else self.is_short_or_share_url(cleaned_url)

        if not product_id and not is_short:
            raise InvalidIdentifierError(
                "No valid Flipkart product identifier (valid pid/lid or /p/itm... item ID) was found in this URL. "
                "Please paste a direct Flipkart product URL or supported Flipkart short share URL.",
                platform=self.platform_id,
            )

        if apify_token:
            from app.review_sources.providers.apify_flipkart import ApifyFlipkartProviderAdapter

            return ApifyFlipkartProviderAdapter().fetch_reviews(
                cleaned_url,
                api_token=apify_token,
                actor_id=get_env_credential("APIFY_FLIPKART_ACTOR_ID") or None,
                max_reviews_per_product=review_limit,
                client=client,
            )

        provider_key = get_env_credential("REVIEW_PROVIDER_API_KEY")
        provider_url = get_env_credential("FLIPKART_REVIEW_PROVIDER_URL")
        if provider_key and provider_url:
            return self.fetch_via_authorized_provider(
                cleaned_url,
                product_id=product_id,
                api_key=provider_key,
                provider_url=provider_url,
                max_pages=max_pages,
                review_limit=review_limit,
                client=client,
            )

        bounded_pages = max(1, min(int(max_pages or 1), 5))
        owns_client = client is None
        http_client = client or httpx.Client(timeout=12.0, follow_redirects=True, headers=DEFAULT_HTTP_HEADERS)

        try:
            resp = safe_http_get(http_client, cleaned_url, self.allowed_domains, self.platform_name, self.platform_id)
            resolved_url = str(resp.url)

            # Resolve product_id from final Flipkart URL after short-link redirect
            if not product_id:
                product_id = self.extract_product_id(resolved_url)
                if not product_id:
                    raise InvalidIdentifierError(
                        "The Flipkart short URL did not resolve to a valid Flipkart product page with a product identifier.",
                        platform=self.platform_id,
                    )

            product_meta = {
                "product_id": product_id,
                "domain": normalize_host(urlparse(resolved_url).hostname or urlparse(cleaned_url).hostname),
                "url": cleaned_url,
                "source_page": resolved_url,
            }

            if resp.status_code == 404:
                raise PlatformReviewsUnavailableError(
                    f"Flipkart product page not found (HTTP 404) for ID {product_id}.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            raise_if_access_restricted(
                resp.status_code,
                resolved_url,
                resp.text,
                self.platform_name,
                self.platform_id,
                product=product_meta,
            )

            if resp.status_code >= 400:
                raise PlatformExtractionError(
                    f"Flipkart returned HTTP {resp.status_code} while loading the product page.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                    product=product_meta,
                )

            # Reuse resolved response directly to parse reviews
            parsed = self.parse_html(resp.text, product_id=product_id, page_num=1)
            reviews = list(parsed["reviews"])

            # Detect soft-block / login interstitial HTML returning HTTP 200 without product info
            html_lower = (resp.text or "").lower()
            if not reviews and not parsed["product_title"] and any(m in html_lower for m in _FLIPKART_SOFT_BLOCK_MARKERS):
                raise PlatformAccessRestrictedError(
                    "Flipkart presented a verification or login gate on HTTP 200. ReviewShield does not bypass anti-bot protections; please use CSV/XLSX upload fallback.",
                    platform=self.platform_id,
                    product=product_meta,
                    restriction_type="captcha_or_bot_protection",
                )

            # Determine dedicated reviews base URL when on a /p/ page
            base_reviews_url = resolved_url
            if "/product-reviews/" not in resolved_url.lower() and "/p/" in urlparse(resolved_url).path.lower():
                base_reviews_url = re.sub(r"/p/", "/product-reviews/", resolved_url, count=1)

            # If main product page had no embedded reviews, check /product-reviews/ page 1 once
            if not reviews and base_reviews_url != resolved_url:
                rev_resp = safe_http_get(
                    http_client, base_reviews_url, self.allowed_domains, self.platform_name, self.platform_id
                )
                raise_if_access_restricted(
                    rev_resp.status_code,
                    str(rev_resp.url),
                    rev_resp.text,
                    self.platform_name,
                    self.platform_id,
                    product=product_meta,
                )
                if rev_resp.status_code == 200:
                    parsed_rev = self.parse_html(rev_resp.text, product_id=product_id, page_num=1)
                    reviews = list(parsed_rev["reviews"])
                    if not parsed["product_title"]:
                        parsed["product_title"] = parsed_rev["product_title"]

            # Deduplicate across pages cleanly and follow bounded pagination if requested
            seen_content = {
                (str(r.get("review_title") or ""), str(r.get("review_text") or "")[:120]) for r in reviews
            }
            if bounded_pages > 1 and base_reviews_url and (review_limit is None or len(reviews) < review_limit):
                start_page = 2
                for page_num in range(start_page, bounded_pages + 1):
                    page_url = self._with_page_param(base_reviews_url, page_num)
                    p_resp = safe_http_get(
                        http_client, page_url, self.allowed_domains, self.platform_name, self.platform_id
                    )
                    raise_if_access_restricted(
                        p_resp.status_code,
                        str(p_resp.url),
                        p_resp.text,
                        self.platform_name,
                        self.platform_id,
                        product=product_meta,
                    )
                    if p_resp.status_code != 200 or not p_resp.text.strip():
                        break
                    p_parsed = self.parse_html(p_resp.text, product_id=product_id, page_num=page_num)
                    added = 0
                    for r in p_parsed["reviews"]:
                        key = (str(r.get("review_title") or ""), str(r.get("review_text") or "")[:120])
                        if key in seen_content:
                            continue
                        seen_content.add(key)
                        reviews.append(r)
                        added += 1
                        if review_limit is not None and len(reviews) >= review_limit:
                            break
                    if added == 0 or (review_limit is not None and len(reviews) >= review_limit):
                        break

            if review_limit is not None and len(reviews) > review_limit:
                reviews = reviews[:review_limit]

            if not reviews:
                raise PlatformReviewsUnavailableError(
                    f"No publicly accessible customer reviews were found on Flipkart for product {product_id}. "
                    "Flipkart Affiliate API does not expose customer review text and public pages may load reviews dynamically or restrict automated requests; please upload a CSV/XLSX of reviews instead.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            product_meta["title"] = parsed["product_title"] or f"Flipkart Product ({product_id})"
            return {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
            }
        finally:
            if owns_client:
                http_client.close()
