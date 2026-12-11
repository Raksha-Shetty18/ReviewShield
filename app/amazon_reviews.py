import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import httpx
from bs4 import BeautifulSoup

ALLOWED_AMAZON_MARKETPLACE_DOMAINS = {
    "amazon.com",
    "amazon.in",
    "amazon.co.uk",
    "amazon.de",
    "amazon.fr",
    "amazon.es",
    "amazon.it",
    "amazon.ca",
    "amazon.co.jp",
    "amazon.com.au",
    "amazon.com.br",
    "amazon.com.mx",
    "amazon.nl",
    "amazon.se",
    "amazon.pl",
    "amazon.sg",
    "amazon.ae",
    "amazon.sa",
    "amazon.eg",
    "amazon.com.tr",
    "amazon.com.be",
    "amazon.cn",
}

ALLOWED_AMAZON_SHORT_DOMAINS = {
    "amzn.to",
    "a.co",
    "amzn.in",
    "amzn.eu",
    "amzn.asia",
}

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

ASIN_PATH_PATTERNS = [
    re.compile(
        r"/(?:dp|gp/product|gp/aw/d|product-reviews|gp/customer-reviews)/([A-Z0-9]{10})(?:[/?#]|$)",
        re.IGNORECASE,
    ),
    re.compile(r"/d/[^/]+/([A-Z0-9]{10})(?:[/?#]|$)", re.IGNORECASE),
]
ASIN_TOKEN_RE = re.compile(r"^[A-Z0-9]{10}$")

BOT_BLOCK_MARKERS = (
    "validatecaptcha",
    "opfcaptcha",
    "sorry, we just need to make sure you're not a robot",
    "enter the characters you see below",
    "type the characters you see in this image",
    "<title>robot check</title>",
    "api-services-support@amazon.com",
)


class AmazonReviewExtractionError(Exception):
    """Base error for Amazon URL validation, fetch, and extraction failures."""

    def __init__(
        self, message: str, error_code: str = "extraction_error", status_code: int = 422
    ):
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.status_code = status_code


class AmazonUrlError(AmazonReviewExtractionError):
    def __init__(self, message: str):
        super().__init__(message, error_code="invalid_url", status_code=400)


class AmazonAccessRestrictedError(AmazonReviewExtractionError):
    def __init__(
        self,
        message: str,
        product: Optional[Dict[str, object]] = None,
    ):
        super().__init__(message, error_code="access_restricted", status_code=403)
        self.product = product


class AmazonUnavailableError(AmazonReviewExtractionError):
    def __init__(self, message: str, status_code: int = 404):
        super().__init__(
            message, error_code="reviews_unavailable", status_code=status_code
        )


class AmazonRequestError(AmazonReviewExtractionError):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message, error_code="request_error", status_code=status_code)


def _normalize_host(hostname: Optional[str]) -> str:
    if not hostname:
        return ""
    host = hostname.strip().lower().rstrip(".")
    for prefix in ("www.", "smile.", "m."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
    return host


def is_amazon_marketplace_host(hostname: Optional[str]) -> bool:
    host = _normalize_host(hostname)
    return host in ALLOWED_AMAZON_MARKETPLACE_DOMAINS


def is_amazon_short_host(hostname: Optional[str]) -> bool:
    host = _normalize_host(hostname)
    return host in ALLOWED_AMAZON_SHORT_DOMAINS


def extract_asin_from_url(url: str) -> Optional[str]:
    parsed = urlparse(url)
    path = parsed.path or ""
    for pattern in ASIN_PATH_PATTERNS:
        match = pattern.search(path)
        if match:
            candidate = match.group(1).upper()
            if ASIN_TOKEN_RE.match(candidate):
                return candidate

    query_params = parse_qs(parsed.query)
    for key in ("asin", "ASIN", "pd_rd_i"):
        values = query_params.get(key) or []
        for val in values:
            candidate = val.strip().upper()
            if ASIN_TOKEN_RE.match(candidate):
                return candidate

    return None


def parse_amazon_product_url(raw_url: str) -> Dict[str, str]:
    """Validate an Amazon URL and extract its marketplace domain, ASIN, and canonical URLs."""
    if not raw_url or not isinstance(raw_url, str) or not raw_url.strip():
        raise AmazonUrlError("Please enter an Amazon product URL.")

    cleaned_url = raw_url.strip()
    parsed = urlparse(cleaned_url)

    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise AmazonUrlError(
            "Invalid URL format. Please enter a full Amazon product URL starting with https:// (for example, https://www.amazon.com/dp/B08N5WRWNW)."
        )

    host = _normalize_host(parsed.hostname)
    if not (is_amazon_marketplace_host(host) or is_amazon_short_host(host)):
        raise AmazonUrlError(
            "Unsupported domain. Please provide a valid Amazon product URL (e.g., amazon.com, amazon.in, amazon.co.uk)."
        )

    if is_amazon_short_host(host):
        return {
            "original_url": cleaned_url,
            "domain": host,
            "asin": "",
            "is_short_url": "true",
            "product_url": cleaned_url,
            "reviews_url": "",
            "is_reviews_page": "false",
        }

    asin = extract_asin_from_url(cleaned_url)
    if not asin:
        raise AmazonUrlError(
            "No Amazon product identifier (ASIN) was found in this URL. Please paste a direct Amazon product or customer reviews URL (e.g., https://www.amazon.com/dp/B08N5WRWNW)."
        )

    is_reviews_page = "/product-reviews/" in (parsed.path or "").lower()
    canonical_product_url = f"https://www.{host}/dp/{asin}"
    canonical_reviews_url = f"https://www.{host}/product-reviews/{asin}/ref=cm_cr_dp_d_show_all_btm?ie=UTF8&reviewerType=all_reviews"

    return {
        "original_url": cleaned_url,
        "domain": host,
        "asin": asin,
        "is_short_url": "false",
        "product_url": cleaned_url if not is_reviews_page else canonical_product_url,
        "reviews_url": cleaned_url if is_reviews_page else canonical_reviews_url,
        "is_reviews_page": "true" if is_reviews_page else "false",
    }


def _detect_access_restriction(
    status_code: int, final_url: str, html: str
) -> Optional[str]:
    if status_code in (403, 429, 503):
        return (
            f"Amazon restricted or rate-limited automated access (HTTP {status_code}). "
            "ReviewShield does not bypass Amazon access restrictions or anti-bot protections."
        )

    final_parsed = urlparse(final_url or "")
    final_path = (final_parsed.path or "").lower()
    html_lower = (html or "").lower()

    if "/ap/signin" in final_path or (
        "ap_email" in html_lower and "signin" in html_lower
    ):
        return (
            "Amazon requires sign-in to access reviews for this page. "
            "ReviewShield only reads publicly accessible pages and does not bypass authentication."
        )

    if any(marker in html_lower for marker in BOT_BLOCK_MARKERS):
        return (
            "Amazon presented an automated-access verification check (CAPTCHA / Robot Check). "
            "ReviewShield does not bypass anti-bot protections. Please try again later or analyze reviews via text/CSV upload."
        )

    return None


def _parse_rating(review_el) -> float:
    selectors = [
        '[data-hook="review-star-rating"] .a-icon-alt',
        '[data-hook="cmps-review-star-rating"] .a-icon-alt',
        'i[data-hook*="star-rating"] .a-icon-alt',
        ".review-rating .a-icon-alt",
    ]
    for sel in selectors:
        el = review_el.select_one(sel)
        if el:
            txt = el.get_text(" ", strip=True)
            match = re.search(r"(\d+(?:[.,]\d+)?)", txt)
            if match:
                try:
                    val = float(match.group(1).replace(",", "."))
                    if 1.0 <= val <= 5.0:
                        return round(val, 1)
                except ValueError:
                    pass
    return 5.0


def _parse_review_title(review_el) -> str:
    title_el = review_el.select_one(
        '[data-hook="review-title"]'
    ) or review_el.select_one(".review-title")
    if not title_el:
        return ""

    # Clone-free extraction: ignore hidden rating span (.a-icon-alt) inside review-title
    parts: List[str] = []
    for child in title_el.find_all(["span", "a"], recursive=True):
        classes = child.get("class") or []
        if "a-icon-alt" in classes or "a-letter-space" in classes:
            continue
        if child.name == "span" and not child.find("span"):
            txt = " ".join(child.get_text(" ", strip=True).split())
            if txt and not re.match(
                r"^\d+(?:[.,]\d+)?\s+out of\s+5\s+stars?$", txt, re.IGNORECASE
            ):
                parts.append(txt)

    if parts:
        return parts[-1]

    raw = " ".join(title_el.get_text(" ", strip=True).split())
    raw = re.sub(
        r"^\d+(?:[.,]\d+)?\s+out of\s+5\s+stars?\s*", "", raw, flags=re.IGNORECASE
    )
    return raw.strip()


def _parse_review_date(review_el) -> str:
    date_el = review_el.select_one('[data-hook="review-date"]') or review_el.select_one(
        ".review-date"
    )
    if not date_el:
        return ""
    raw = " ".join(date_el.get_text(" ", strip=True).split())
    # Typical Amazon format: "Reviewed in the United States on November 10, 2024"
    date_candidate = raw
    on_match = re.search(r"\bon\s+(.+)$", raw, re.IGNORECASE)
    if on_match:
        date_candidate = on_match.group(1).strip()

    for fmt in ("%B %d, %Y", "%d %B %Y", "%b %d, %Y", "%d %b %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(date_candidate, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return date_candidate


def _parse_review_body(review_el) -> str:
    body_el = review_el.select_one('[data-hook="review-body"]') or review_el.select_one(
        ".review-text-content"
    )
    if not body_el:
        return ""
    text = " ".join(body_el.get_text(" ", strip=True).split())
    text = re.sub(r"\s*Read more\s*$", "", text, flags=re.IGNORECASE)
    return text.strip()


def _parse_reviewer_info(review_el) -> Tuple[str, str]:
    name_el = review_el.select_one(".a-profile-name")
    reviewer_name = (
        " ".join(name_el.get_text(" ", strip=True).split()) if name_el else ""
    )

    profile_link = review_el.select_one("a.a-profile[href]")
    reviewer_id = ""
    if profile_link:
        href = profile_link.get("href", "")
        match = re.search(r"/gp/profile/(amzn1\.account\.[A-Za-z0-9]+)", href)
        if match:
            reviewer_id = match.group(1)

    return reviewer_id, reviewer_name


def _extract_product_title(soup: BeautifulSoup) -> str:
    for sel in (
        "#productTitle",
        '[data-hook="product-link"]',
        "h1#title",
        "h1.a-size-large",
    ):
        el = soup.select_one(sel)
        if el:
            txt = " ".join(el.get_text(" ", strip=True).split())
            if txt:
                return txt

    if soup.title and soup.title.string:
        title_txt = " ".join(soup.title.string.split())
        title_txt = re.sub(r"^Amazon\.[^:]+:\s*", "", title_txt, flags=re.IGNORECASE)
        title_txt = re.sub(
            r":\s*Customer reviews\s*$", "", title_txt, flags=re.IGNORECASE
        )
        return title_txt.strip()

    return ""


def parse_amazon_reviews_html(html: str, asin: str) -> Dict[str, object]:
    """Parse product title and available customer reviews from Amazon HTML."""
    if not html or not html.strip():
        raise AmazonReviewExtractionError(
            "Received an empty response while reading the Amazon product page.",
            error_code="extraction_error",
            status_code=422,
        )

    soup = BeautifulSoup(html, "lxml")
    product_title = _extract_product_title(soup)

    review_elements = soup.select('div[data-hook="review"]')
    if not review_elements:
        review_elements = soup.select('div[id^="customer_review-"]')

    reviews: List[Dict[str, object]] = []
    seen_keys = set()

    for idx, rev_el in enumerate(review_elements, start=1):
        raw_id = rev_el.get("id", "") or f"review_{idx}"
        review_id = raw_id.replace("customer_review-", "")
        review_title = _parse_review_title(rev_el)
        review_text = _parse_review_body(rev_el)

        if not review_title and not review_text:
            continue

        dedup_key = (review_id, review_title, review_text[:80])
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        rating = _parse_rating(rev_el)
        review_date = _parse_review_date(rev_el)
        reviewer_id, reviewer_name = _parse_reviewer_info(rev_el)
        verified = bool(
            rev_el.select_one(
                '[data-hook="avp-badge"], [data-hook="avp-badge-linkless"]'
            )
        )

        reviews.append(
            {
                "review_id": review_id,
                "review_title": review_title,
                "review_text": review_text,
                "rating": rating,
                "review_date": review_date,
                "reviewer_id": reviewer_id,
                "reviewer_name": reviewer_name,
                "verified_purchase": verified,
                "product_id": asin,
            }
        )

    zero_reviews_indicated = False
    html_lower = html.lower()
    if "there are 0 reviews" in html_lower or "no customer reviews" in html_lower:
        zero_reviews_indicated = True
    total_el = soup.select_one('[data-hook="total-review-count"]')
    if total_el:
        total_txt = total_el.get_text(" ", strip=True)
        if re.match(r"^0\b", total_txt):
            zero_reviews_indicated = True

    return {
        "product_title": product_title,
        "reviews": reviews,
        "zero_reviews_indicated": zero_reviews_indicated,
    }


def _safe_http_get(client: httpx.Client, url: str) -> httpx.Response:
    try:
        response = client.get(url)
    except httpx.TimeoutException as exc:
        raise AmazonRequestError(
            "The request to Amazon timed out. Please check your connection and try again.",
            status_code=504,
        ) from exc
    except httpx.RequestError as exc:
        raise AmazonRequestError(
            f"Unable to reach Amazon ({exc.__class__.__name__}). Please verify network connectivity and try again.",
            status_code=502,
        ) from exc

    final_host = _normalize_host(response.url.host)
    if not (is_amazon_marketplace_host(final_host) or is_amazon_short_host(final_host)):
        raise AmazonUrlError(
            "The URL redirected outside Amazon's supported domains and was rejected for safety."
        )

    return response


def fetch_and_extract_amazon_reviews(
    raw_url: str,
    client: Optional[httpx.Client] = None,
) -> Dict[str, object]:
    """
    Validate an Amazon product URL, fetch publicly accessible product/review pages
    without bypassing access controls, and extract available reviews.
    """
    parsed_info = parse_amazon_product_url(raw_url)
    owns_client = client is None
    http_client = client or httpx.Client(
        timeout=12.0,
        follow_redirects=True,
        headers=DEFAULT_HEADERS,
    )

    try:
        # Resolve short URLs (amzn.to, a.co, etc.) first
        if parsed_info["is_short_url"] == "true":
            short_resp = _safe_http_get(http_client, parsed_info["original_url"])
            restriction = _detect_access_restriction(
                short_resp.status_code, str(short_resp.url), short_resp.text
            )
            if restriction:
                raise AmazonAccessRestrictedError(restriction)
            parsed_info = parse_amazon_product_url(str(short_resp.url))

        asin = parsed_info["asin"]
        domain = parsed_info["domain"]
        is_reviews_page = parsed_info["is_reviews_page"] == "true"

        primary_url = (
            parsed_info["reviews_url"]
            if is_reviews_page
            else parsed_info["product_url"]
        )
        primary_resp = _safe_http_get(http_client, primary_url)

        if primary_resp.status_code == 404:
            raise AmazonUnavailableError(
                f"No Amazon product was found for ASIN {asin} (HTTP 404). Please verify the URL.",
                status_code=404,
            )

        restriction = _detect_access_restriction(
            primary_resp.status_code, str(primary_resp.url), primary_resp.text
        )
        if restriction:
            raise AmazonAccessRestrictedError(restriction)

        if primary_resp.status_code >= 400:
            raise AmazonRequestError(
                f"Amazon returned HTTP {primary_resp.status_code} while fetching the product page."
            )

        parsed_primary = parse_amazon_reviews_html(primary_resp.text, asin=asin)
        product_title = str(parsed_primary["product_title"] or "")
        reviews = list(parsed_primary["reviews"])

        # If the product page loaded cleanly without embedded reviews, check the public reviews URL once
        if (
            not reviews
            and not is_reviews_page
            and not parsed_primary["zero_reviews_indicated"]
        ):
            reviews_resp = _safe_http_get(http_client, parsed_info["reviews_url"])
            rev_restriction = _detect_access_restriction(
                reviews_resp.status_code, str(reviews_resp.url), reviews_resp.text
            )
            if rev_restriction:
                product_info = {
                    "asin": asin,
                    "title": product_title or f"Amazon Product ({asin})",
                    "domain": domain,
                    "url": parsed_info["original_url"],
                    "source_page": primary_url,
                }
                raise AmazonAccessRestrictedError(
                    rev_restriction,
                    product=product_info,
                )
            if reviews_resp.status_code == 200:
                parsed_rev_page = parse_amazon_reviews_html(
                    reviews_resp.text, asin=asin
                )
                if not product_title:
                    product_title = str(parsed_rev_page["product_title"] or "")
                reviews = list(parsed_rev_page["reviews"])

        if not reviews:
            raise AmazonUnavailableError(
                f"No accessible customer reviews were found for ASIN {asin}. "
                "The product may have zero reviews, or reviews may not be publicly exposed on this page.",
                status_code=404,
            )

        return {
            "product": {
                "asin": asin,
                "title": product_title or f"Amazon Product ({asin})",
                "domain": domain,
                "url": parsed_info["original_url"],
                "source_page": primary_url,
            },
            "reviews": reviews,
        }
    finally:
        if owns_client:
            http_client.close()

