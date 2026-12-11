"""Universal review-source configuration, connectors, registry, and manager package."""

from app.review_sources.base import (
    BaseReviewConnector,
    ConnectorError,
    ConnectorStatus,
    NON_RETRYABLE_STATUSES,
    RETRYABLE_STATUSES,
    STATUS_EXPLANATIONS,
    execute_with_retry,
    is_retryable_status,
    map_exception_to_status,
    map_http_status_to_connector_status,
    sanitize_dict,
    sanitize_text,
)
from app.review_sources.capabilities import (
    INTEGRATION_STATUS_LABELS,
    IntegrationStatus,
    build_capability_registry,
    get_platform_capability,
)
from app.review_sources.config import (
    PLATFORM_CREDENTIAL_SPECS,
    check_credential_presence,
    check_platform_credentials,
    get_all_credential_statuses,
    is_env_var_set,
    load_environment,
)
from app.review_sources.manager import ReviewSourceManager
from app.review_sources.normalizer import (
    UNIFIED_REVIEW_FIELDS,
    normalize_helpful_votes,
    normalize_rating,
    normalize_review_date,
    normalize_review_record,
    normalize_reviews,
    normalize_verified_purchase,
)
from app.review_sources.registry import ReviewSourceRegistry, get_default_registry

__all__ = [
    "BaseReviewConnector",
    "ConnectorError",
    "ConnectorStatus",
    "NON_RETRYABLE_STATUSES",
    "RETRYABLE_STATUSES",
    "STATUS_EXPLANATIONS",
    "execute_with_retry",
    "is_retryable_status",
    "map_exception_to_status",
    "map_http_status_to_connector_status",
    "sanitize_dict",
    "sanitize_text",
    "PLATFORM_CREDENTIAL_SPECS",
    "check_credential_presence",
    "check_platform_credentials",
    "get_all_credential_statuses",
    "is_env_var_set",
    "load_environment",
    "UNIFIED_REVIEW_FIELDS",
    "normalize_helpful_votes",
    "normalize_rating",
    "normalize_review_date",
    "normalize_review_record",
    "normalize_reviews",
    "normalize_verified_purchase",
    "ReviewSourceRegistry",
    "ReviewSourceManager",
    "get_default_registry",
]
