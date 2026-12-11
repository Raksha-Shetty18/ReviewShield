from typing import Optional

from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_yelp_extractor():
    from app.extractors.business_software import YelpReviewExtractor

    return YelpReviewExtractor()


class YelpConnector(LegacyExtractorConnector):
    platform_id = "yelp"
    platform_name = "Yelp"
    platform_category = "business"
    extractor_factory = staticmethod(_make_yelp_extractor)
    supports_permitted_public = False
    supports_official_api = True
    official_api_implemented = True
    official_api_requires_key = True
    supports_third_party_provider = True
    supports_pagination = False
    limitations = (
        "Requires YELP_API_KEY for Official Yelp Fusion/Places API v3 (returns at most 3 review excerpts per "
        "business with no pagination; public HTML scraping is disabled). Neither YELP_API_KEY nor paid API plans "
        "authorize automated ML analysis or permanent SQLite storage; ML inference and database persistence are "
        "gated. Manual CSV/XLSX upload fallback is available provided you hold rights to analyze that dataset."
    )

    def extract_identifier(self, url: str) -> Optional[str]:
        extractor = self._get_extractor()
        return extractor.extract_business_alias(url)
