import json
import os
import re
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse

import httpx
from bs4 import BeautifulSoup

DEFAULT_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

COMMON_BOT_MARKERS = (
    "validatecaptcha",
    "opfcaptcha",
    "px-captcha",
    "perimeterx",
    "pardon our interruption",
    "verify you are human",
    "robot or human",
    "are you a human",
    "sorry, we just need to make sure you're not a robot",
    "enter the characters you see below",
    "type the characters you see in this image",
    "attention required! | cloudflare",
    "cf-browser-verification",
    "datadome",
    "geo.captcha-delivery.com",
    "<title>robot check</title>",
    "<title>access denied</title>",
)

AUTH_PATH_SEGMENTS = (
    "/ap/signin",
    "/account/login",
    "/accounts/login",
    "/signin",
    "/login",
    "/uas/login",
)


class PlatformExtractionError(Exception):
    """Base exception for multi-platform product URL validation, fetch, and extraction."""

    def __init__(
        self,
        message: str,
        error_code: str = "extraction_error",
        status_code: int = 422,
        platform: Optional[str] = None,
        product: Optional[Dict[str, object]] = None,
        restriction_type: Optional[str] = None,
        required_env_var: Optional[str] = None,
        outcome: Optional[str] = None,
        diagnostics: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.status_code = status_code
        self.platform = platform
        self.product = product
        self.restriction_type = restriction_type
        self.required_env_var = required_env_var
        self.outcome = outcome
        self.diagnostics = diagnostics


class InvalidProductUrlError(PlatformExtractionError):
    def __init__(self, message: str, platform: Optional[str] = None):
        super().__init__(
            message, error_code="invalid_url", status_code=400, platform=platform
        )


class InvalidIdentifierError(InvalidProductUrlError):
    def __init__(self, message: str, platform: Optional[str] = None):
        PlatformExtractionError.__init__(
            self,
            message,
            error_code="invalid_identifier",
            status_code=400,
            platform=platform,
        )


class UnsafeRedirectError(InvalidProductUrlError):
    def __init__(self, message: str, platform: Optional[str] = None):
        PlatformExtractionError.__init__(
            self,
            message,
            error_code="unsafe_redirect",
            status_code=400,
            platform=platform,
        )


class UnsupportedPlatformError(PlatformExtractionError):
    def __init__(self, message: str):
        super().__init__(
            message, error_code="unsupported_platform", status_code=400, platform=None
        )


class PlatformAccessRestrictedError(PlatformExtractionError):
    def __init__(
        self,
        message: str,
        platform: Optional[str] = None,
        product: Optional[Dict[str, object]] = None,
        restriction_type: str = "http_403",
    ):
        super().__init__(
            message,
            error_code="access_restricted",
            status_code=403,
            platform=platform,
            product=product,
            restriction_type=restriction_type,
        )


class PlatformRateLimitError(PlatformExtractionError):
    def __init__(
        self,
        message: str,
        platform: Optional[str] = None,
        product: Optional[Dict[str, object]] = None,
    ):
        super().__init__(
            message,
            error_code="rate_limited",
            status_code=429,
            platform=platform,
            product=product,
            restriction_type="rate_limited",
        )


class ApiCredentialMissingError(PlatformExtractionError):
    def __init__(
        self,
        message: str,
        platform: Optional[str] = None,
        required_env_var: Optional[str] = None,
    ):
        super().__init__(
            message,
            error_code="api_credential_missing",
            status_code=503,
            platform=platform,
            required_env_var=required_env_var,
        )


class ApiQuotaExceededError(PlatformExtractionError):
    def __init__(
        self,
        message: str,
        platform: Optional[str] = None,
    ):
        super().__init__(
            message,
            error_code="api_quota_exceeded",
            status_code=429,
            platform=platform,
            restriction_type="api_quota_exceeded",
        )


class PlatformReviewsUnavailableError(PlatformExtractionError):
    def __init__(
        self,
        message: str,
        platform: Optional[str] = None,
        status_code: int = 404,
        product: Optional[Dict[str, object]] = None,
        outcome: Optional[str] = None,
        diagnostics: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            message,
            error_code="reviews_unavailable",
            status_code=status_code,
            platform=platform,
            product=product,
            outcome=outcome,
            diagnostics=diagnostics,
        )


class PlatformRequestError(PlatformExtractionError):
    def __init__(
        self, message: str, platform: Optional[str] = None, status_code: int = 502
    ):
        super().__init__(
            message,
            error_code="request_error",
            status_code=status_code,
            platform=platform,
        )


class PlatformTimeoutError(PlatformRequestError):
    def __init__(self, message: str, platform: Optional[str] = None):
        PlatformExtractionError.__init__(
            self,
            message,
            error_code="network_timeout",
            status_code=504,
            platform=platform,
        )


def normalize_host(hostname: Optional[str]) -> str:
    if not hostname:
        return ""
    host = hostname.strip().lower().rstrip(".")
    for prefix in ("www.", "m.", "smile.", "dl."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
    return host


def host_matches_domain(
    hostname: Optional[str], allowed_domains: Iterable[str]
) -> bool:
    host = normalize_host(hostname)
    if not host:
        return False
    for domain in allowed_domains:
        d = domain.lower()
        if host == d or host.endswith(f".{d}"):
            return True
    return False


def strip_url_fragment(url: str) -> str:
    parsed = urlparse(url.strip())
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, parsed.query, ""))


def get_env_credential(var_name: str) -> str:
    return (os.environ.get(var_name) or "").strip()


def safe_http_get(
    client: httpx.Client,
    url: str,
    allowed_domains: Iterable[str],
    platform_name: str,
    platform_id: str,
    headers: Optional[Dict[str, str]] = None,
    params: Optional[Dict[str, Any]] = None,
) -> httpx.Response:
    request_url = strip_url_fragment(url)
    try:
        kwargs: Dict[str, Any] = {}
        if headers:
            kwargs["headers"] = headers
        if params:
            kwargs["params"] = params
        response = client.get(request_url, **kwargs)
    except httpx.TimeoutException as exc:
        raise PlatformTimeoutError(
            f"The request to {platform_name} timed out. Please try again or upload a CSV of reviews as a fallback.",
            platform=platform_id,
        ) from exc
    except httpx.RequestError as exc:
        raise PlatformRequestError(
            f"Unable to reach {platform_name} ({exc.__class__.__name__}). Please verify network connectivity or use CSV review upload.",
            platform=platform_id,
            status_code=502,
        ) from exc

    final_host = normalize_host(response.url.host)
    if not host_matches_domain(final_host, allowed_domains):
        raise UnsafeRedirectError(
            f"The URL redirected to an unrelated domain ('{response.url.host}') outside {platform_name}'s supported domains and was rejected for safety.",
            platform=platform_id,
        )

    return response


def detect_common_block_or_login(
    status_code: int,
    final_url: str,
    html: str,
    platform_name: str,
    platform_id: str,
) -> Optional[str]:
    if status_code == 429:
        return (
            f"{platform_name} rate-limited automated requests (HTTP 429). "
            "Please wait before retrying or use the CSV review upload fallback below."
        )

    if status_code in (401, 403, 503):
        return (
            f"{platform_name} restricted automated access (HTTP {status_code}). "
            "ReviewShield does not bypass login walls, CAPTCHAs, or anti-bot protections. "
            "You can use the CSV review upload fallback below."
        )

    final_path = (urlparse(final_url or "").path or "").lower()
    html_lower = (html or "").lower()

    if any(seg in final_path for seg in AUTH_PATH_SEGMENTS):
        return (
            f"{platform_name} requires signing in to view reviews for this page. "
            "ReviewShield accesses only publicly available pages and does not bypass authentication. "
            "You can upload a CSV of reviews below instead."
        )

    if any(marker in html_lower for marker in COMMON_BOT_MARKERS):
        return (
            f"{platform_name} presented an automated-access check (CAPTCHA or bot protection). "
            "ReviewShield does not bypass anti-bot protections. Please use the CSV review upload fallback below."
        )

    return None


def raise_if_access_restricted(
    status_code: int,
    final_url: str,
    html: str,
    platform_name: str,
    platform_id: str,
    product: Optional[Dict[str, object]] = None,
) -> None:
    if status_code == 429:
        raise PlatformRateLimitError(
            f"{platform_name} rate-limited automated requests (HTTP 429). "
            "Please wait before retrying or use the CSV review upload fallback below.",
            platform=platform_id,
            product=product,
        )

    final_path = (urlparse(final_url or "").path or "").lower()
    html_lower = (html or "").lower()

    if status_code == 401 or any(seg in final_path for seg in AUTH_PATH_SEGMENTS):
        raise PlatformAccessRestrictedError(
            f"{platform_name} requires authentication/sign-in to access reviews. "
            "ReviewShield does not bypass login walls. Please use the CSV review upload fallback below.",
            platform=platform_id,
            product=product,
            restriction_type="authentication_required",
        )

    if any(marker in html_lower for marker in COMMON_BOT_MARKERS):
        raise PlatformAccessRestrictedError(
            f"{platform_name} presented an automated-access check (CAPTCHA or anti-bot protection). "
            "ReviewShield does not bypass anti-bot protections. Please use the CSV review upload fallback below.",
            platform=platform_id,
            product=product,
            restriction_type="captcha_or_bot_protection",
        )

    if status_code in (403, 503):
        raise PlatformAccessRestrictedError(
            f"{platform_name} restricted automated access (HTTP {status_code}). "
            "ReviewShield does not bypass access restrictions or anti-bot protections. "
            "You can use the CSV review upload fallback below.",
            platform=platform_id,
            product=product,
            restriction_type="http_403",
        )


def parse_rating_value(raw_val: object, default: Optional[float] = None) -> Optional[float]:
    if raw_val is None:
        return default
    if isinstance(raw_val, (int, float)):
        val = float(raw_val)
        return round(val, 1) if 1.0 <= val <= 5.0 else default
    match = re.search(r"(\d+(?:[.,]\d+)?)", str(raw_val))
    if match:
        try:
            val = float(match.group(1).replace(",", "."))
            if 1.0 <= val <= 5.0:
                return round(val, 1)
        except ValueError:
            pass
    return default


def parse_helpful_votes(raw_val: object) -> Optional[int]:
    if raw_val is None:
        return None
    if isinstance(raw_val, int):
        return max(0, raw_val)
    match = re.search(r"(\d+)", str(raw_val).replace(",", ""))
    if match:
        try:
            return int(match.group(1))
        except ValueError:
            return None
    return None


def normalize_date_str(raw_date: Optional[str]) -> str:
    if not raw_date:
        return ""
    cleaned = " ".join(str(raw_date).strip().split())
    if not cleaned:
        return ""

    # Handle ISO 8601 prefix e.g. 2025-11-10T12:34:56Z
    iso_match = re.match(r"^(\d{4}-\d{2}-\d{2})(?:[T\s].*)?$", cleaned)
    if iso_match:
        return iso_match.group(1)

    on_match = re.search(r"\bon\s+(.+)$", cleaned, re.IGNORECASE)
    candidate = on_match.group(1).strip() if on_match else cleaned

    for fmt in (
        "%B %d, %Y",
        "%d %B %Y",
        "%d %B, %Y",
        "%b %d, %Y",
        "%d %b %Y",
        "%d %b, %Y",
        "%b, %Y",
        "%B, %Y",
        "%m/%d/%Y",
        "%d/%m/%Y",
    ):
        try:
            return datetime.strptime(candidate, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return candidate


def unix_timestamp_to_date(ts: object) -> str:
    if ts is None:
        return ""
    try:
        val = int(ts)
        if val <= 0:
            return ""
        if val > 10_000_000_000:  # milliseconds
            val = val // 1000
        return datetime.utcfromtimestamp(val).strftime("%Y-%m-%d")
    except (ValueError, TypeError, OSError):
        return ""


def build_normalized_review(
    *,
    review_id: str,
    review_title: str = "",
    review_text: str = "",
    rating: Optional[float] = None,
    reviewer_name: str = "",
    reviewer_id: str = "",
    review_date: str = "",
    verified_purchase: Optional[bool] = None,
    helpful_votes: Optional[int] = None,
    source_platform: str = "",
    product_id: str = "",
) -> Dict[str, object]:
    """Normalize any platform review into the unified ReviewShield review schema."""
    return {
        "review_id": str(review_id or ""),
        "review_title": " ".join(str(review_title or "").split()),
        "review_text": " ".join(str(review_text or "").split()),
        "rating": rating,
        "reviewer_name": " ".join(str(reviewer_name or "").split()),
        "reviewer_id": str(reviewer_id or "").strip(),
        "review_date": str(review_date or "").strip(),
        "verified_purchase": verified_purchase,
        "helpful_votes": helpful_votes,
        "source_platform": str(source_platform or ""),
        "product_id": str(product_id or ""),
    }


def _iter_jsonld_objects(obj: object) -> Iterable[dict]:
    if isinstance(obj, dict):
        yield obj
        if "@graph" in obj:
            yield from _iter_jsonld_objects(obj["@graph"])
    elif isinstance(obj, list):
        for item in obj:
            yield from _iter_jsonld_objects(item)


def extract_jsonld_product_and_reviews(
    soup: BeautifulSoup, product_id: str, source_platform: str = ""
) -> Tuple[str, List[Dict[str, object]]]:
    """Extract schema.org Product title and Review entries from JSON-LD script tags."""
    product_title = ""
    reviews: List[Dict[str, object]] = []

    for script in soup.select('script[type="application/ld+json"]'):
        raw_text = script.string or script.get_text()
        if not raw_text or not raw_text.strip():
            continue
        try:
            data = json.loads(raw_text)
        except Exception:
            continue

        for node in _iter_jsonld_objects(data):
            node_type = node.get("@type")
            types = (
                [node_type]
                if isinstance(node_type, str)
                else (node_type if isinstance(node_type, list) else [])
            )
            types_lower = [str(t).lower() for t in types]

            if any(t in types_lower for t in ("product", "softwareapplication", "mobileapplication", "localbusiness", "organization")):
                if not product_title and isinstance(node.get("name"), str):
                    product_title = " ".join(node["name"].split())
                raw_reviews = node.get("review") or node.get("reviews") or []
                if isinstance(raw_reviews, dict):
                    raw_reviews = [raw_reviews]
                if isinstance(raw_reviews, list):
                    for idx, rev in enumerate(raw_reviews, start=1):
                        parsed = _normalize_jsonld_review(rev, product_id, idx, source_platform)
                        if parsed:
                            reviews.append(parsed)
            elif "review" in types_lower:
                parsed = _normalize_jsonld_review(node, product_id, len(reviews) + 1, source_platform)
                if parsed:
                    reviews.append(parsed)

    return product_title, reviews


def _normalize_jsonld_review(
    rev: object, product_id: str, idx: int, source_platform: str = ""
) -> Optional[Dict[str, object]]:
    if not isinstance(rev, dict):
        return None
    title = " ".join(str(rev.get("name") or rev.get("headline") or "").split())
    body = " ".join(str(rev.get("reviewBody") or rev.get("description") or "").split())
    if not title and not body:
        return None

    rating_val: Optional[float] = None
    rating_obj = rev.get("reviewRating")
    if isinstance(rating_obj, dict):
        rating_val = parse_rating_value(rating_obj.get("ratingValue"), default=None)
    elif rating_obj is not None:
        rating_val = parse_rating_value(rating_obj, default=None)

    author_name = ""
    author_obj = rev.get("author")
    if isinstance(author_obj, dict):
        author_name = " ".join(str(author_obj.get("name") or "").split())
    elif isinstance(author_obj, str):
        author_name = " ".join(author_obj.split())

    date_str = normalize_date_str(rev.get("datePublished"))

    return build_normalized_review(
        review_id=str(rev.get("@id") or f"jsonld_{idx}"),
        review_title=title,
        review_text=body,
        rating=rating_val,
        reviewer_name=author_name,
        review_date=date_str,
        verified_purchase=None,
        helpful_votes=None,
        source_platform=source_platform,
        product_id=product_id,
    )


def extract_clean_html_title(
    soup: BeautifulSoup, suffixes: Tuple[str, ...] = ()
) -> str:
    if soup.title and soup.title.string:
        txt = " ".join(soup.title.string.split())
        for s in suffixes:
            txt = re.sub(s, "", txt, flags=re.IGNORECASE)
        return txt.strip(" :-|")
    return ""


class BaseReviewExtractor:
    platform_id: str = ""
    platform_name: str = ""
    platform_category: str = "shopping"  # shopping | app_store | business
    allowed_domains: Tuple[str, ...] = ()
    requires_api_key: bool = False
    required_env_var: Optional[str] = None

    @classmethod
    def matches_url(cls, hostname: Optional[str], path: str = "") -> bool:
        return host_matches_domain(hostname, cls.allowed_domains)

    def extract(
        self, url: str, client: Optional[httpx.Client] = None
    ) -> Dict[str, object]:
        raise NotImplementedError
