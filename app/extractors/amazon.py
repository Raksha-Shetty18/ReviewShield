from typing import Dict, Optional
import httpx

from app.amazon_reviews import (
    ALLOWED_AMAZON_MARKETPLACE_DOMAINS,
    ALLOWED_AMAZON_SHORT_DOMAINS,
    AmazonAccessRestrictedError,
    AmazonRequestError,
    AmazonReviewExtractionError,
    AmazonUnavailableError,
    AmazonUrlError,
    extract_asin_from_url,
    fetch_and_extract_amazon_reviews,
)
from app.extractors.base import (
    BaseReviewExtractor,
    InvalidProductUrlError,
    PlatformAccessRestrictedError,
    PlatformExtractionError,
    PlatformRateLimitError,
    PlatformRequestError,
    PlatformReviewsUnavailableError,
    PlatformTimeoutError,
    build_normalized_review,
    normalize_host,
)
from urllib.parse import urlparse


class AmazonReviewExtractor(BaseReviewExtractor):
    platform_id = "amazon"
    platform_name = "Amazon"
    platform_category = "shopping"
    allowed_domains = tuple(sorted(ALLOWED_AMAZON_MARKETPLACE_DOMAINS | ALLOWED_AMAZON_SHORT_DOMAINS))

    def extract(self, url: str, client: Optional[httpx.Client] = None) -> Dict[str, object]:
        asin_hint = extract_asin_from_url(url) or ""
        product_hint = (
            {
                "product_id": asin_hint,
                "asin": asin_hint,
                "domain": normalize_host(urlparse(url).hostname),
                "url": url.strip(),
            }
            if asin_hint
            else None
        )

        try:
            data = fetch_and_extract_amazon_reviews(url, client=client)
        except AmazonUrlError as exc:
            raise InvalidProductUrlError(exc.message, platform=self.platform_id) from exc
        except AmazonAccessRestrictedError as exc:
            msg_lower = exc.message.lower()
            if "429" in msg_lower or "rate-limit" in msg_lower:
                raise PlatformRateLimitError(exc.message, platform=self.platform_id, product=exc.product or product_hint) from exc
            restriction_type = (
                "authentication_required"
                if "sign-in" in msg_lower or "sign in" in msg_lower
                else ("captcha_or_bot_protection" if "captcha" in msg_lower or "robot" in msg_lower else "http_403")
            )
            raise PlatformAccessRestrictedError(
                exc.message,
                platform=self.platform_id,
                product=exc.product or product_hint,
                restriction_type=restriction_type,
            ) from exc
        except AmazonUnavailableError as exc:
            raise PlatformReviewsUnavailableError(
                exc.message, platform=self.platform_id, status_code=exc.status_code, product=product_hint
            ) from exc
        except AmazonRequestError as exc:
            if exc.status_code == 504:
                raise PlatformTimeoutError(exc.message, platform=self.platform_id) from exc
            raise PlatformRequestError(exc.message, platform=self.platform_id, status_code=exc.status_code) from exc
        except AmazonReviewExtractionError as exc:
            raise PlatformExtractionError(
                exc.message, error_code=exc.error_code, status_code=exc.status_code, platform=self.platform_id
            ) from exc

        product = dict(data["product"])
        product.setdefault("product_id", product.get("asin", ""))
        normalized_reviews = [
            build_normalized_review(
                review_id=str(r.get("review_id") or ""),
                review_title=str(r.get("review_title") or ""),
                review_text=str(r.get("review_text") or ""),
                rating=r.get("rating"),
                reviewer_name=str(r.get("reviewer_name") or ""),
                reviewer_id=str(r.get("reviewer_id") or ""),
                review_date=str(r.get("review_date") or ""),
                verified_purchase=r.get("verified_purchase"),
                helpful_votes=r.get("helpful_votes"),
                source_platform=self.platform_id,
                product_id=str(r.get("product_id") or product.get("product_id") or ""),
            )
            for r in data["reviews"]
        ]
        return {
            "platform": self.platform_id,
            "platform_name": self.platform_name,
            "product": product,
            "reviews": normalized_reviews,
        }
