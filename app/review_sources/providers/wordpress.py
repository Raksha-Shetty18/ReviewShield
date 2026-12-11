from typing import Any, Dict, Optional

from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_wordpress_extractor():
    from app.extractors.app_stores import WordPressPluginReviewExtractor

    return WordPressPluginReviewExtractor()


class WordPressConnector(LegacyExtractorConnector):
    platform_id = "wordpress"
    platform_name = "WordPress.org Plugins"
    platform_category = "app_store"
    legacy_platform_ids = ("wordpress_plugins",)
    extractor_factory = staticmethod(_make_wordpress_extractor)
    supports_permitted_public = True
    supports_official_api = True
    official_api_implemented = True
    official_api_requires_key = False
    supports_third_party_provider = False
    supports_pagination = True
    max_allowed_pages = 10
    limitations = (
        "Uses Official WordPress.org Plugin Info API v1.2 (typically latest <=10 reviews) as primary source, "
        "with optional paginated permitted public HTML fallback (/support/plugin/<slug>/reviews/) when deeper pages are needed."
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
