from typing import Optional

from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_google_maps_extractor():
    from app.extractors.business_software import GooglePlacesReviewExtractor

    return GooglePlacesReviewExtractor()


class GoogleMapsConnector(LegacyExtractorConnector):
    platform_id = "google_maps"
    platform_name = "Google Maps / Places"
    platform_category = "business"
    legacy_platform_ids = ("google_places",)
    extractor_factory = staticmethod(_make_google_maps_extractor)
    supports_permitted_public = False
    supports_official_api = True
    official_api_implemented = True
    official_api_requires_key = True
    supports_third_party_provider = True
    supports_pagination = False
    max_allowed_pages = 1
    limitations = (
        "Requesting the reviews field triggers the Places API (New) Place Details Enterprise + Atmosphere SKU. "
        "Google Cloud Billing must be enabled. Charges depend on current Google Maps Platform pricing. "
        "Place Details returns at most 5 reviews sorted by relevance with no review pagination (partial review coverage only); "
        "Google Maps attribution applies, and ML analysis / SQLite persistence of Google reviews are disabled under Google Maps Platform Terms."
    )

    def extract_identifier(self, url: str) -> Optional[str]:
        extractor = self._get_extractor()
        parsed = extractor.extract_place_id_or_query(url) or {}
        return parsed.get("place_id") or parsed.get("query") or None
