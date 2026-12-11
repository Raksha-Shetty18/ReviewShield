from typing import Optional
from urllib.parse import urlparse

from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_amazon_extractor():
    from app.extractors.amazon import AmazonReviewExtractor

    return AmazonReviewExtractor()


class AmazonConnector(LegacyExtractorConnector):
    platform_id = "amazon"
    platform_name = "Amazon"
    platform_category = "shopping"
    extractor_factory = staticmethod(_make_amazon_extractor)
    supports_permitted_public = True
    supports_official_api = True
    official_api_implemented = False
    supports_third_party_provider = True
    supports_pagination = False
    limitations = (
        "Permitted public page extraction may be restricted by Amazon anti-bot/CAPTCHA checks "
        "or return only top embedded reviews. Official Partner API requires approved partner access."
    )

    def extract_identifier(self, url: str) -> Optional[str]:
        from app.amazon_reviews import extract_asin_from_url

        return extract_asin_from_url(url)

    def is_short_or_redirect_url(self, url: str) -> bool:
        from app.amazon_reviews import ALLOWED_AMAZON_SHORT_DOMAINS

        host = (urlparse((url or "").strip()).hostname or "").lower()
        return host in ALLOWED_AMAZON_SHORT_DOMAINS
