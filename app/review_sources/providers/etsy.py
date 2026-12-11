from typing import Any, Dict, Optional

from app.review_sources.base import ConnectorError, ConnectorStatus
from app.review_sources.config import is_env_var_set
from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_etsy_extractor():
    from app.extractors.shopping_more import EtsyReviewExtractor

    return EtsyReviewExtractor()


class EtsyConnector(LegacyExtractorConnector):
    platform_id = "etsy"
    platform_name = "Etsy"
    platform_category = "shopping"
    extractor_factory = staticmethod(_make_etsy_extractor)
    supports_permitted_public = True
    supports_official_api = True
    official_api_implemented = True
    official_api_requires_key = True
    supports_third_party_provider = True
    supports_pagination = True
    max_allowed_pages = 10
    limitations = (
        "Uses Official Etsy Open API v3 (x-api-key header: ETSY_API_KEY formatted as keystring:shared_secret) "
        "when configured; omits buyer names and review titles (preserved as null/empty). "
        "Falls back to permitted public HTML parsing only when official API credentials are absent."
    )

    def extract_identifier(self, url: str) -> Optional[str]:
        extractor = self._get_extractor()
        id_type, target_id = extractor.extract_identifier(url)
        if target_id:
            return f"{id_type}:{target_id}" if id_type else str(target_id)
        return None

    def select_access_method(self) -> str:
        if is_env_var_set("ETSY_API_KEY"):
            return "official_api"
        if self.supports_permitted_public:
            return "permitted_public"
        if is_env_var_set("REVIEW_PROVIDER_API_KEY") and self.supports_third_party_provider:
            return "third_party_provider"
        return "none_not_configured"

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
        if not is_env_var_set("ETSY_API_KEY"):
            raise ConnectorError(
                ConnectorStatus.NOT_CONFIGURED,
                "Official Etsy Open API v3 requires ETSY_API_KEY (formatted as keystring:shared_secret).",
                platform=self.platform_id,
                http_status=503,
            )
        bounded_pages = max(1, min(int(max_pages), self.max_allowed_pages))
        return self._call_extractor(
            url,
            max_pages=bounded_pages,
            review_limit=review_limit,
            timeout_seconds=timeout_seconds,
            client=client,
            extractor_kwargs={"mode": "official_api"},
        )

    def extract_via_permitted_public(
        self,
        url: str,
        *,
        max_pages: int = 1,
        review_limit: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        client: Optional[Any] = None,
    ) -> Dict[str, Any]:
        return self._call_extractor(
            url,
            max_pages=max_pages,
            review_limit=review_limit,
            timeout_seconds=timeout_seconds,
            client=client,
            extractor_kwargs={"mode": "permitted_public"},
        )
