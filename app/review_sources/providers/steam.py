from typing import Any, Dict, Optional

from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_steam_extractor():
    from app.extractors.app_stores import SteamReviewExtractor

    return SteamReviewExtractor()


class SteamConnector(LegacyExtractorConnector):
    platform_id = "steam"
    platform_name = "Steam"
    platform_category = "app_store"
    extractor_factory = staticmethod(_make_steam_extractor)
    supports_permitted_public = False
    supports_official_api = True
    official_api_implemented = True
    official_api_requires_key = False
    supports_third_party_provider = False
    supports_pagination = True
    max_allowed_pages = 20
    limitations = (
        "Uses official public Steamworks IUserReviewsService/GetAppReviews/v1 JSON API with cursor pagination "
        "(STEAM_API_KEY optional); Steam API responses omit reviewer display names (preserved as null)."
    )

    def fetch_via_official_api(
        self,
        url: str,
        identifier: str,
        *,
        max_pages: int = 1,
        review_limit: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        client: Optional[Any] = None,
    ) -> Optional[Dict[str, Any]]:
        bounded_pages = max(1, min(int(max_pages), self.max_allowed_pages))
        return self._call_extractor(
            url,
            max_pages=bounded_pages,
            review_limit=review_limit,
            timeout_seconds=timeout_seconds,
            client=client,
        )
