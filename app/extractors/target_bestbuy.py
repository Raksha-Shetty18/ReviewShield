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


class TargetReviewExtractor(BaseReviewExtractor):
    platform_id = "target"
    platform_name = "Target"
    platform_category = "shopping"
    allowed_domains = ("target.com",)

    _TCIN_RE = re.compile(r"/A-(\d{6,12})(?:[/?#]|$)", re.IGNORECASE)

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        m = cls._TCIN_RE.search(urlparse(url).path or "")
        return m.group(1) if m else None

    @classmethod
    def parse_html(cls, html: str, product_id: str) -> Dict[str, object]:
        if not html or not html.strip():
            raise PlatformExtractionError(
                "Received an empty response from Target.",
                error_code="extraction_error",
                status_code=422,
                platform=cls.platform_id,
            )
        soup = BeautifulSoup(html, "lxml")
        product_title = ""
        for sel in ('h1[data-test="product-title"]', "h1"):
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
            product_title = jsonld_title or extract_clean_html_title(soup, suffixes=(r"\s*:\s*Target.*$",))

        reviews: List[Dict[str, object]] = []
        seen = set()
        cards = soup.select('[data-test="review-card"], [itemprop="review"]')
        for idx, card in enumerate(cards, start=1):
            title_el = card.select_one('[data-test="review-card--title"], [itemprop="name"], h3, h4')
            body_el = card.select_one('[data-test="review-card--text"], [itemprop="reviewBody"], p')
            rating_el = card.select_one('[data-test="ratings"], [itemprop="ratingValue"]')
            date_el = card.select_one('[data-test="review-card--date"], [itemprop="datePublished"]')
            author_el = card.select_one('[data-test="review-card--username"], [itemprop="author"]')
            helpful_el = card.select_one('[data-test="helpful-count"]')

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
                    review_id=f"tgt_{idx}",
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

        return {"product_title": product_title, "reviews": reviews}

    def extract(self, url: str, client: Optional[httpx.Client] = None) -> Dict[str, object]:
        cleaned_url = url.strip()
        product_id = self.extract_product_id(cleaned_url)
        if not product_id:
            raise InvalidIdentifierError(
                "No Target product identifier (TCIN like /-/A-12345678) was found in this URL.",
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
                    f"Target product page not found (HTTP 404) for TCIN {product_id}.",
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
                    f"Target returned HTTP {resp.status_code} while loading the product page.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )

            parsed = self.parse_html(resp.text, product_id=product_id)
            reviews = list(parsed["reviews"])

            if not reviews:
                raise PlatformReviewsUnavailableError(
                    f"No publicly accessible customer reviews were found on Target for TCIN {product_id}. "
                    "Target loads reviews via dynamic client APIs; you can upload a CSV of reviews below as a fallback.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            product_meta["title"] = parsed["product_title"] or f"Target Product ({product_id})"
            return {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
            }
        finally:
            if owns_client:
                http_client.close()


class BestBuyReviewExtractor(BaseReviewExtractor):
    platform_id = "bestbuy"
    platform_name = "Best Buy"
    platform_category = "shopping"
    allowed_domains = ("bestbuy.com", "bestbuy.ca")

    _PATH_PATTERNS = (
        re.compile(r"/(\d{6,10})\.p(?:[/?#]|$)", re.IGNORECASE),
        re.compile(r"/product/[^/]+/(\d{6,12})(?:[/?#]|$)", re.IGNORECASE),
    )

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        parsed = urlparse(url)
        for pat in cls._PATH_PATTERNS:
            m = pat.search(parsed.path or "")
            if m:
                return m.group(1)
        qs = parse_qs(parsed.query)
        for key in ("skuId", "sku"):
            vals = qs.get(key) or []
            for v in vals:
                if v.strip().isdigit():
                    return v.strip()
        return None

    @classmethod
    def parse_html(cls, html: str, product_id: str) -> Dict[str, object]:
        if not html or not html.strip():
            raise PlatformExtractionError(
                "Received an empty response from Best Buy.",
                error_code="extraction_error",
                status_code=422,
                platform=cls.platform_id,
            )
        soup = BeautifulSoup(html, "lxml")
        product_title = ""
        for sel in (".sku-title h1", "h1.heading-5", "h1"):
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
            product_title = jsonld_title or extract_clean_html_title(soup, suffixes=(r"\s*[-|]\s*Best Buy.*$",))

        reviews: List[Dict[str, object]] = []
        seen = set()
        cards = soup.select("li.review-item, [itemprop='review']")
        for idx, card in enumerate(cards, start=1):
            title_el = card.select_one(".review-title, [itemprop='name'], h4, h3")
            body_el = card.select_one(".ugc-review-body, [itemprop='reviewBody'], p.pre-white-space")
            rating_el = card.select_one(".c-ratings-reviews .visually-hidden, [itemprop='ratingValue']")
            date_el = card.select_one("time.submission-date, [itemprop='datePublished']")
            author_el = card.select_one(".ugc-author, [itemprop='author']")
            helpful_el = card.select_one(".helpful-button-count")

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
                    review_id=f"bb_{idx}",
                    review_title=title,
                    review_text=body,
                    rating=parse_rating_value(
                        (rating_el.get("content") or rating_el.get_text(" ", strip=True)) if rating_el else None,
                        default=None,
                    ),
                    reviewer_name=author_el.get_text(" ", strip=True) if author_el else "",
                    review_date=normalize_date_str(
                        (date_el.get("datetime") or date_el.get("content") or date_el.get_text(" ", strip=True))
                        if date_el
                        else ""
                    ),
                    verified_purchase="verified purchase" in card.get_text(" ", strip=True).lower(),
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
                "No Best Buy SKU identifier was found in this URL (expected /<sku>.p or ?skuId=<sku>).",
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
                    f"Best Buy product page not found (HTTP 404) for SKU {product_id}.",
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
                    f"Best Buy returned HTTP {resp.status_code} while loading the product page.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )

            parsed = self.parse_html(resp.text, product_id=product_id)
            reviews = list(parsed["reviews"])

            if not reviews:
                raise PlatformReviewsUnavailableError(
                    f"No publicly accessible customer reviews were found on Best Buy for SKU {product_id}. "
                    "You can upload a CSV of reviews below as a fallback.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            product_meta["title"] = parsed["product_title"] or f"Best Buy Product ({product_id})"
            return {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
            }
        finally:
            if owns_client:
                http_client.close()
