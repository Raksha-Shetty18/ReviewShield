from typing import Any, Dict, Optional

from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_apple_extractor():
    from app.extractors.app_stores import AppleAppStoreReviewExtractor

    return AppleAppStoreReviewExtractor()


class AppleAppStoreConnector(LegacyExtractorConnector):
    platform_id = "apple_app_store"
    platform_name = "Apple App Store"
    platform_category = "app_store"
    extractor_factory = staticmethod(_make_apple_extractor)
    supports_permitted_public = True
    supports_official_api = True
    official_api_implemented = True
    official_api_requires_key = False
    supports_third_party_provider = True
    supports_pagination = True
    max_allowed_pages = 10
    limitations = (
        "Uses Apple's public unauthenticated iTunes RSS customer-reviews JSON feed (paginated up to 10 pages per storefront). "
        "Official App Store Connect private API (APPLE_ISSUER_ID/APPLE_KEY_ID/APPLE_PRIVATE_KEY) is app-owner-only and not implemented."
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
        result = self._call_extractor(
            url,
            max_pages=bounded_pages,
            review_limit=review_limit,
            timeout_seconds=timeout_seconds,
            client=client,
        )
        if int(max_pages) > self.max_allowed_pages and not result.get("limitations"):
            result["limitations"] = (
                "Apple public iTunes RSS feed supports at most 10 pages (~500 reviews) per storefront; "
                "requested max_pages was capped at 10."
            )
        return result
