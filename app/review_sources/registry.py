from typing import Any, Dict, Iterable, List, Optional, Type

from app.review_sources.base import BaseReviewConnector, sanitize_dict
from app.review_sources.providers import ALL_CONNECTOR_CLASSES


class ReviewSourceRegistry:
    """Central registry for all supported ReviewShield platform connectors."""

    def __init__(
        self,
        connector_classes: Optional[Iterable[Type[BaseReviewConnector]]] = None,
        *,
        timeout_seconds: Optional[float] = None,
    ):
        self._connectors: Dict[str, BaseReviewConnector] = {}
        self._aliases: Dict[str, str] = {}
        classes = ALL_CONNECTOR_CLASSES if connector_classes is None else connector_classes
        for cls in classes:
            instance = cls(timeout_seconds=timeout_seconds)
            self.register(instance)

    def register(self, connector: BaseReviewConnector) -> None:
        platform_id = (connector.platform_id or "").strip().lower()
        if not platform_id:
            raise ValueError("Connector must define a non-empty platform_id.")
        self._connectors[platform_id] = connector
        self._aliases[platform_id] = platform_id
        for legacy_id in getattr(connector, "legacy_platform_ids", ()) or ():
            clean_alias = (legacy_id or "").strip().lower()
            if clean_alias:
                self._aliases[clean_alias] = platform_id

    def resolve_platform_id(self, platform_id: str) -> str:
        key = (platform_id or "").strip().lower()
        return self._aliases.get(key, key)

    def get_connector(self, platform_id: str) -> Optional[BaseReviewConnector]:
        canonical = self.resolve_platform_id(platform_id)
        return self._connectors.get(canonical)

    def list_platform_ids(self) -> List[str]:
        return list(self._connectors.keys())

    def list_connectors(self) -> List[BaseReviewConnector]:
        return list(self._connectors.values())

    def detect_connector(self, url: str) -> Optional[BaseReviewConnector]:
        clean_url = (url or "").strip()
        if not clean_url:
            return None
        for connector in self._connectors.values():
            if connector.matches_url(clean_url):
                return connector
        return None

    def get_all_statuses(self) -> List[Dict[str, Any]]:
        return [sanitize_dict(connector.get_status()) for connector in self._connectors.values()]


_DEFAULT_REGISTRY: Optional[ReviewSourceRegistry] = None


def get_default_registry() -> ReviewSourceRegistry:
    global _DEFAULT_REGISTRY
    if _DEFAULT_REGISTRY is None:
        _DEFAULT_REGISTRY = ReviewSourceRegistry()
    return _DEFAULT_REGISTRY
