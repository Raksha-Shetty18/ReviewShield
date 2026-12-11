import json
import re
from typing import Dict, List, Optional
from urllib.parse import urlparse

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


class WalmartReviewExtractor(BaseReviewExtractor):
    platform_id = "walmart"
    platform_name = "Walmart"
    platform_category = "shopping"
    allowed_domains = ("walmart.com", "walmart.ca")

    _PATH_PATTERNS = (
        re.compile(r"/ip/(?:[^/]+/)?(\d{5,15})(?:[/?#]|$)", re.IGNORECASE),
        re.compile(r"/reviews/product/(\d{5,15})(?:[/?#]|$)", re.IGNORECASE),
    )

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        path = urlparse(url).path or ""
        for pat in cls._PATH_PATTERNS:
            m = pat.search(path)
            if m:
                return m.group(1)
        return None

    @classmethod
    def _extract_next_data_reviews(cls, soup: BeautifulSoup, product_id: str) -> List[Dict[str, object]]:
        script = soup.select_one("script#__NEXT_DATA__")
        if not script or not script.string:
            return []
        try:
            data = json.loads(script.string)
        except Exception:
            return []

        reviews_out: List[Dict[str, object]] = []
        page_props = ((data.get("props") or {}).get("pageProps") or {})
        initial = page_props.get("initialData") or {}
        inner_data = initial.get("data") or {}
        reviews_block = inner_data.get("reviews") or {}
        raw_list = reviews_block.get("customerReviews") or []

        if isinstance(raw_list, list):
            for idx, rev in enumerate(raw_list, start=1):
                if not isinstance(rev, dict):
                    continue
                title = " ".join(str(rev.get("reviewTitle") or "").split())
                body = " ".join(str(rev.get("reviewText") or "").split())
                if not title and not body:
                    continue
                badges = rev.get("badges") or []
                verified = any(
                    isinstance(b, dict) and "verified" in str(b.get("id") or b.get("badgeType") or "").lower()
                    for b in badges
                )
                helpful = parse_helpful_votes(rev.get("positiveFeedback") or rev.get("helpfulVotes"))
                reviews_out.append(
                    build_normalized_review(
                        review_id=str(rev.get("reviewId") or f"wm_{idx}"),
                        review_title=title,
                        review_text=body,
                        rating=parse_rating_value(rev.get("rating"), default=None),
                        reviewer_name=str(rev.get("userNickname") or ""),
                        review_date=normalize_date_str(rev.get("reviewSubmissionTime")),
                        verified_purchase=verified,
                        helpful_votes=helpful,
                        source_platform=cls.platform_id,
                        product_id=product_id,
                    )
                )
        return reviews_out

    @classmethod
    def parse_html(cls, html: str, product_id: str) -> Dict[str, object]:
        if not html or not html.strip():
            raise PlatformExtractionError(
                "Received an empty response from Walmart.",
                error_code="extraction_error",
                status_code=422,
                platform=cls.platform_id,
            )

        soup = BeautifulSoup(html, "lxml")
        product_title = ""
        for sel in ('h1[itemprop="name"]', "#main-title", "h1"):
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
            product_title = jsonld_title or extract_clean_html_title(soup, suffixes=(r"\s*[-|]\s*Walmart.*$",))

        reviews = cls._extract_next_data_reviews(soup, product_id=product_id)

        if not reviews:
            seen = set()
            cards = soup.select('[data-testid="review-card"], [itemprop="review"], div.customer-review-body')
            for idx, card in enumerate(cards, start=1):
                title_el = card.select_one('[data-testid="review-title"], [itemprop="name"], h3, h4')
                body_el = card.select_one('[data-testid="review-text"], [itemprop="reviewBody"], span.tl-m, p')
                rating_el = card.select_one('[itemprop="ratingValue"], [data-testid="review-rating"]')
                date_el = card.select_one('[data-testid="review-date"], [itemprop="datePublished"]')
                author_el = card.select_one('[data-testid="review-author"], [itemprop="author"]')
                helpful_el = card.select_one('[data-testid="helpful-count"]')

                title = " ".join(title_el.get_text(" ", strip=True).split()) if title_el else ""
                body = " ".join(body_el.get_text(" ", strip=True).split()) if body_el else ""
                if not title and not body:
                    continue
                key = (title, body[:80])
                if key in seen:
                    continue
                seen.add(key)

                reviews.append(
                    build_normalized_review(
                        review_id=f"wm_dom_{idx}",
                        review_title=title,
                        review_text=body,
                        rating=parse_rating_value(
                            (rating_el.get("content") or rating_el.get_text(" ", strip=True)) if rating_el else None,
                            default=None,
                        ),
                        reviewer_name=author_el.get_text(" ", strip=True) if author_el else "",
                        review_date=normalize_date_str(
                            (date_el.get("content") or date_el.get_text(" ", strip=True)) if date_el else ""
                        ),
                        verified_purchase="verified purchaser" in card.get_text(" ", strip=True).lower(),
                        helpful_votes=parse_helpful_votes(helpful_el.get_text(" ", strip=True)) if helpful_el else None,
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
                "No Walmart product identifier was found in this URL (expected /ip/<product>/<id> or /reviews/product/<id>).",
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
                    f"Walmart product page not found (HTTP 404) for ID {product_id}.",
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
                    f"Walmart returned HTTP {resp.status_code} while loading the product page.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )

            parsed = self.parse_html(resp.text, product_id=product_id)
            reviews = list(parsed["reviews"])

            if not reviews:
                raise PlatformReviewsUnavailableError(
                    f"No publicly accessible customer reviews were found on Walmart for product {product_id}. "
                    "You can upload a CSV of reviews below as a fallback.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            product_meta["title"] = parsed["product_title"] or f"Walmart Product ({product_id})"
            return {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
            }
        finally:
            if owns_client:
                http_client.close()
