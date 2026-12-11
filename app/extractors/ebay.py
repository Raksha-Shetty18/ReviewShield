import re
from typing import Dict, List, Optional
from urllib.parse import parse_qs, urlparse

import httpx
from bs4 import BeautifulSoup

from app.extractors.base import (
    BaseReviewExtractor,
    DEFAULT_HTTP_HEADERS,
    InvalidIdentifierError,
    PlatformExtractionError,
    PlatformReviewsUnavailableError,
    build_normalized_review,
    extract_clean_html_title,
    extract_jsonld_product_and_reviews,
    normalize_date_str,
    normalize_host,
    parse_helpful_votes,
    parse_rating_value,
    raise_if_access_restricted,
    safe_http_get,
)


class EbayReviewExtractor(BaseReviewExtractor):
    platform_id = "ebay"
    platform_name = "eBay"
    platform_category = "shopping"
    allowed_domains = (
        "ebay.com",
        "ebay.co.uk",
        "ebay.in",
        "ebay.de",
        "ebay.ca",
        "ebay.com.au",
        "ebay.fr",
        "ebay.it",
        "ebay.es",
    )

    _PATH_PATTERNS = (
        re.compile(r"/itm/(?:[^/]+/)?(\d{9,14})(?:[/?#]|$)", re.IGNORECASE),
        re.compile(r"/p/(\d{6,14})(?:[/?#]|$)", re.IGNORECASE),
        re.compile(r"/urw/(?:[^/]+/)?(?:product-reviews/)?(\d{6,14})(?:[/?#]|$)", re.IGNORECASE),
    )

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        parsed = urlparse(url)
        path = parsed.path or ""
        for pat in cls._PATH_PATTERNS:
            m = pat.search(path)
            if m:
                return m.group(1)

        qs = parse_qs(parsed.query)
        for key in ("item", "epid"):
            vals = qs.get(key) or []
            for v in vals:
                if v.strip().isdigit():
                    return v.strip()
        return None

    @classmethod
    def parse_html(cls, html: str, product_id: str) -> Dict[str, object]:
        if not html or not html.strip():
            raise PlatformExtractionError(
                "Received an empty response from eBay.",
                error_code="extraction_error",
                status_code=422,
                platform=cls.platform_id,
            )

        soup = BeautifulSoup(html, "lxml")
        product_title = ""
        for sel in ("h1.x-item-title__mainTitle", "h1#itemTitle", "h1.product-title", "h1"):
            el = soup.select_one(sel)
            if el:
                txt = " ".join(el.get_text(" ", strip=True).split())
                txt = re.sub(r"^Details about\s+", "", txt, flags=re.IGNORECASE)
                if txt:
                    product_title = txt
                    break

        jsonld_title, jsonld_reviews = extract_jsonld_product_and_reviews(
            soup, product_id=product_id, source_platform=cls.platform_id
        )
        if not product_title:
            product_title = jsonld_title or extract_clean_html_title(soup, suffixes=(r"\s*\|\s*eBay.*$",))

        reviews: List[Dict[str, object]] = []
        seen = set()

        card_selectors = (
            "div.ebay-review-section",
            'div[itemprop="review"]',
            "li.fdbk-container__details__card",
            "div.review-item",
        )
        cards = []
        for sel in card_selectors:
            found = soup.select(sel)
            if found:
                cards = found
                break

        for idx, card in enumerate(cards, start=1):
            title_el = card.select_one('[itemprop="name"], .review-item-title, h3, h4')
            body_el = card.select_one('[itemprop="reviewBody"], .review-item-content, .fdbk-container__details__comment, p.review-body')
            rating_el = card.select_one('[itemprop="ratingValue"], .ebay-star-rating .clipped, .star-rating .clipped')
            date_el = card.select_one('[itemprop="datePublished"], .review-item-date, .fdbk-container__details__info__time')
            author_el = card.select_one('[itemprop="author"], .review-item-author, .fdbk-container__details__info__username')
            helpful_el = card.select_one(".vote-count, .helpful-count")

            title = " ".join(title_el.get_text(" ", strip=True).split()) if title_el else ""
            body = " ".join(body_el.get_text(" ", strip=True).split()) if body_el else ""
            if not title and not body:
                continue

            key = (title, body[:80])
            if key in seen:
                continue
            seen.add(key)

            rating = None
            if rating_el:
                raw_rating = rating_el.get("content") or rating_el.get_text(" ", strip=True)
                rating = parse_rating_value(raw_rating, default=None)

            date_str = normalize_date_str(
                (date_el.get("content") or date_el.get_text(" ", strip=True)) if date_el else ""
            )
            author = " ".join(author_el.get_text(" ", strip=True).split()) if author_el else ""
            verified = "verified purchase" in card.get_text(" ", strip=True).lower()
            helpful_votes = parse_helpful_votes(helpful_el.get_text(" ", strip=True)) if helpful_el else None

            reviews.append(
                build_normalized_review(
                    review_id=f"ebay_{idx}",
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

    def extract(self, url: str, client: Optional[httpx.Client] = None) -> Dict[str, object]:
        cleaned_url = url.strip()
        product_id = self.extract_product_id(cleaned_url)
        if not product_id:
            raise InvalidIdentifierError(
                "No eBay item or product identifier was found in this URL (expected /itm/<id> or /p/<id>).",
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
                    f"eBay listing or product page not found (HTTP 404) for ID {product_id}.",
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
                    f"eBay returned HTTP {resp.status_code} while loading the product page.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )

            parsed = self.parse_html(resp.text, product_id=product_id)
            reviews = list(parsed["reviews"])

            if not reviews:
                raise PlatformReviewsUnavailableError(
                    f"No publicly accessible product reviews were found on this eBay page for ID {product_id}. "
                    "You can upload a CSV of reviews below as a fallback.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            product_meta["title"] = parsed["product_title"] or f"eBay Item ({product_id})"
            return {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
            }
        finally:
            if owns_client:
                http_client.close()
