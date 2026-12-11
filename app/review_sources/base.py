import logging
import re
import time
from enum import Enum
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple, TypeVar

from app.review_sources.config import (
    PLATFORM_CREDENTIAL_SPECS,
    check_platform_credentials,
    get_secret_value,
)

logger = logging.getLogger("reviewshield.review_sources")

T = TypeVar("T")


class ConnectorStatus(str, Enum):
    NOT_CONFIGURED = "NOT_CONFIGURED"
    CONFIGURED = "CONFIGURED"
    CONNECTION_FAILED = "CONNECTION_FAILED"
    AUTHENTICATION_FAILED = "AUTHENTICATION_FAILED"
    ACCESS_RESTRICTED = "ACCESS_RESTRICTED"
    RATE_LIMITED = "RATE_LIMITED"
    CAPTCHA_REQUIRED = "CAPTCHA_REQUIRED"
    NETWORK_TIMEOUT = "NETWORK_TIMEOUT"
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"
    SUCCESS = "SUCCESS"
    UNSUPPORTED = "UNSUPPORTED"


STATUS_EXPLANATIONS: Dict[ConnectorStatus, str] = {
    ConnectorStatus.NOT_CONFIGURED: "Required API credentials are not configured for this connector.",
    ConnectorStatus.CONFIGURED: "Connector is configured and ready for permitted review retrieval.",
    ConnectorStatus.CONNECTION_FAILED: "Unable to establish a network connection or received an upstream server error.",
    ConnectorStatus.AUTHENTICATION_FAILED: "Authentication failed; verify configured API credentials or token permissions.",
    ConnectorStatus.ACCESS_RESTRICTED: "The target website restricted automated access (e.g., HTTP 403 or login wall).",
    ConnectorStatus.RATE_LIMITED: "Request rate limit or API quota exceeded; wait before retrying.",
    ConnectorStatus.CAPTCHA_REQUIRED: "CAPTCHA or anti-bot verification was presented; automated bypass is not performed.",
    ConnectorStatus.NETWORK_TIMEOUT: "The request to the review source timed out.",
    ConnectorStatus.PARTIAL_SUCCESS: "Some reviews were retrieved, but complete retrieval or pagination did not finish.",
    ConnectorStatus.SUCCESS: "Reviews were retrieved and normalized successfully.",
    ConnectorStatus.UNSUPPORTED: "The submitted URL or platform is not supported.",
}

NON_RETRYABLE_STATUSES = frozenset(
    {
        ConnectorStatus.NOT_CONFIGURED,
        ConnectorStatus.AUTHENTICATION_FAILED,
        ConnectorStatus.ACCESS_RESTRICTED,
        ConnectorStatus.RATE_LIMITED,
        ConnectorStatus.CAPTCHA_REQUIRED,
        ConnectorStatus.UNSUPPORTED,
        ConnectorStatus.SUCCESS,
        ConnectorStatus.PARTIAL_SUCCESS,
    }
)

RETRYABLE_STATUSES = frozenset(
    {
        ConnectorStatus.NETWORK_TIMEOUT,
        ConnectorStatus.CONNECTION_FAILED,
    }
)

CAPTCHA_MARKERS = (
    "validatecaptcha",
    "opfcaptcha",
    "px-captcha",
    "perimeterx",
    "pardon our interruption",
    "verify you are human",
    "robot or human",
    "are you a human",
    "sorry, we just need to make sure you're not a robot",
    "enter the characters you see below",
    "type the characters you see in this image",
    "attention required! | cloudflare",
    "cf-browser-verification",
    "datadome",
    "geo.captcha-delivery.com",
    "<title>robot check</title>",
)

AUTH_MARKERS = (
    "/ap/signin",
    "/account/login",
    "/accounts/login",
    "/signin",
    "/login",
    "/uas/login",
    "invalid api key",
    "unauthorized",
)


def _collect_loaded_secrets() -> List[str]:
    """Collect active secret strings internally solely for redaction (never returned)."""
    secrets: List[str] = []
    seen = set()
    for spec in PLATFORM_CREDENTIAL_SPECS.values():
        for var_name in tuple(spec.get("required_env_vars", ())) + tuple(
            spec.get("optional_env_vars", ())
        ):
            val = get_secret_value(var_name)
            if val and len(val) >= 4 and val not in seen:
                seen.add(val)
                secrets.append(val)
    return secrets


def sanitize_text(text: Optional[str], extra_secrets: Iterable[str] = ()) -> str:
    """Redact any configured API keys, bearer tokens, or query secrets from messages/logs."""
    if not text:
        return ""
    cleaned = str(text)

    for secret in list(_collect_loaded_secrets()) + [s for s in extra_secrets if s]:
        if secret and secret in cleaned:
            cleaned = cleaned.replace(secret, "[REDACTED]")

    # Redact common HTTP auth/token patterns
    cleaned = re.sub(
        r"(?i)(authorization\s*:\s*(?:bearer|basic|token)\s+)[^\s,;\"']+",
        r"\1[REDACTED]",
        cleaned,
    )
    cleaned = re.sub(
        r"(?i)\b(bearer|token)\s+[A-Za-z0-9._~+/=-]{8,}",
        r"\1 [REDACTED]",
        cleaned,
    )
    cleaned = re.sub(
        r"(?i)([?&](?:api_?key|apikey|key|token|access_token|secret|client_secret)=)[^&\s\"']+",
        r"\1[REDACTED]",
        cleaned,
    )
    return cleaned


class ConnectorError(Exception):
    """Structured connector error carrying an explicit ConnectorStatus."""

    def __init__(
        self,
        status: ConnectorStatus,
        message: Optional[str] = None,
        *,
        platform: Optional[str] = None,
        http_status: Optional[int] = None,
        details: Optional[Dict[str, Any]] = None,
    ):
        safe_msg = sanitize_text(message or STATUS_EXPLANATIONS.get(status, "Connector error."))
        super().__init__(safe_msg)
        self.status = status
        self.message = safe_msg
        self.platform = platform
        self.http_status = http_status
        self.retryable = status in RETRYABLE_STATUSES
        self.details = sanitize_dict(details) if details else {}


def sanitize_dict(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Recursively sanitize string values in a metadata/status dict so secrets never leak."""
    if not isinstance(data, dict):
        return {}
    sensitive_key_tokens = ("secret", "token", "password", "private_key", "api_key", "apikey", "authorization")
    out: Dict[str, Any] = {}
    for k, v in data.items():
        kl = str(k).lower()
        if any(tok in kl for tok in sensitive_key_tokens) and isinstance(v, str) and v.strip():
            # Preserve env var names or boolean-like labels only when safe; redact literal credential values
            if not re.fullmatch(r"[A-Z0-9_]+", v.strip()):
                out[k] = "[REDACTED]"
                continue
        if isinstance(v, dict):
            out[k] = sanitize_dict(v)
        elif isinstance(v, list):
            out[k] = [
                sanitize_dict(item)
                if isinstance(item, dict)
                else (sanitize_text(item) if isinstance(item, str) else item)
                for item in v
            ]
        elif isinstance(v, str):
            out[k] = sanitize_text(v)
        else:
            out[k] = v
    return out


def map_http_status_to_connector_status(
    status_code: int,
    body_text: str = "",
    final_url: str = "",
) -> ConnectorStatus:
    """Safely map an HTTP status code and response markers to ConnectorStatus."""
    body_lower = (body_text or "").lower()
    url_lower = (final_url or "").lower()

    if status_code == 429:
        return ConnectorStatus.RATE_LIMITED

    if any(marker in body_lower for marker in CAPTCHA_MARKERS):
        return ConnectorStatus.CAPTCHA_REQUIRED

    if status_code == 401 or any(seg in url_lower for seg in AUTH_MARKERS[:6]):
        return ConnectorStatus.AUTHENTICATION_FAILED

    if status_code in (403, 503):
        if any(m in body_lower for m in ("invalid api key", "invalid token", "authentication failed")):
            return ConnectorStatus.AUTHENTICATION_FAILED
        return ConnectorStatus.ACCESS_RESTRICTED

    if status_code == 504:
        return ConnectorStatus.NETWORK_TIMEOUT

    if status_code in (500, 502):
        return ConnectorStatus.CONNECTION_FAILED

    if status_code == 404:
        return ConnectorStatus.ACCESS_RESTRICTED

    if 200 <= status_code < 300:
        return ConnectorStatus.SUCCESS

    return ConnectorStatus.CONNECTION_FAILED


def map_exception_to_status(
    exc: Exception,
    platform: Optional[str] = None,
) -> Tuple[ConnectorStatus, str, Optional[int]]:
    """Map an arbitrary exception to (ConnectorStatus, sanitized_message, http_status)."""
    if isinstance(exc, ConnectorError):
        return exc.status, exc.message, exc.http_status

    exc_type = type(exc).__name__.lower()
    error_code = str(getattr(exc, "error_code", "") or "").lower()
    restriction_type = str(getattr(exc, "restriction_type", "") or "").lower()
    http_status = getattr(exc, "status_code", None)
    raw_msg = str(getattr(exc, "message", "") or str(exc) or "")
    msg_lower = raw_msg.lower()
    safe_msg = sanitize_text(raw_msg) or STATUS_EXPLANATIONS[ConnectorStatus.CONNECTION_FAILED]

    # Explicit custom error codes from existing extractors or API wrappers
    if error_code == "api_credential_missing":
        return ConnectorStatus.NOT_CONFIGURED, safe_msg, http_status or 503
    if error_code == "unsupported_platform":
        return ConnectorStatus.UNSUPPORTED, safe_msg, http_status or 400
    if error_code in ("rate_limited", "api_quota_exceeded") or http_status == 429:
        return ConnectorStatus.RATE_LIMITED, safe_msg, 429
    if error_code == "network_timeout" or "timeout" in exc_type or isinstance(exc, TimeoutError):
        return ConnectorStatus.NETWORK_TIMEOUT, safe_msg, http_status or 504
    if error_code == "unsafe_redirect":
        return ConnectorStatus.ACCESS_RESTRICTED, safe_msg, http_status or 403
    if restriction_type == "captcha_or_bot_protection":
        return ConnectorStatus.CAPTCHA_REQUIRED, safe_msg, http_status or 403
    if restriction_type == "authentication_required" or http_status == 401:
        return ConnectorStatus.AUTHENTICATION_FAILED, safe_msg, http_status or 401
    if restriction_type in ("http_403_access_restriction", "access_restricted"):
        return ConnectorStatus.ACCESS_RESTRICTED, safe_msg, http_status or 403
    if any(m in msg_lower for m in ("captcha", "robot check")):
        return ConnectorStatus.CAPTCHA_REQUIRED, safe_msg, http_status or 403
    if "authentication" in msg_lower or "sign-in" in msg_lower or "sign in" in msg_lower:
        return ConnectorStatus.AUTHENTICATION_FAILED, safe_msg, http_status or 401
    if error_code == "access_restricted" or http_status in (403, 503):
        return ConnectorStatus.ACCESS_RESTRICTED, safe_msg, http_status or 403
    if error_code in ("invalid_url", "invalid_identifier"):
        return ConnectorStatus.CONNECTION_FAILED, safe_msg, http_status or 400
    if error_code == "reviews_unavailable":
        return ConnectorStatus.PARTIAL_SUCCESS if "partial" in msg_lower else ConnectorStatus.SUCCESS, safe_msg, http_status or 404
    if isinstance(exc, (ConnectionError, OSError)) or any(
        tok in exc_type for tok in ("connecterror", "requesterror", "networkerror", "remoteprotocolerror")
    ):
        return ConnectorStatus.CONNECTION_FAILED, safe_msg, http_status or 502

    return ConnectorStatus.CONNECTION_FAILED, safe_msg, http_status


def is_retryable_status(status: ConnectorStatus) -> bool:
    return status in RETRYABLE_STATUSES and status not in NON_RETRYABLE_STATUSES


def execute_with_retry(
    operation: Callable[[], T],
    *,
    platform: Optional[str] = None,
    max_retries: int = 1,
    backoff_seconds: float = 0.25,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> T:
    """
    Execute a connector network call, retrying ONLY transient network/server errors
    (NETWORK_TIMEOUT, CONNECTION_FAILED). Never retries CAPTCHA, authentication failures,
    access restrictions, rate limits, or missing credentials.
    """
    attempts = max(1, 1 + max(0, max_retries))
    last_error: Optional[ConnectorError] = None

    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except Exception as exc:
            status, safe_msg, http_status = map_exception_to_status(exc, platform=platform)
            conn_err = exc if isinstance(exc, ConnectorError) else ConnectorError(
                status, safe_msg, platform=platform, http_status=http_status
            )
            last_error = conn_err

            if not is_retryable_status(status) or attempt >= attempts:
                logger.warning(
                    "Connector call failed (platform=%s, status=%s, attempt=%d/%d, retryable=%s): %s",
                    platform or "unknown",
                    status.value,
                    attempt,
                    attempts,
                    is_retryable_status(status),
                    conn_err.message,
                )
                raise conn_err from exc

            delay = max(0.0, backoff_seconds) * attempt
            logger.info(
                "Transient connector failure (platform=%s, status=%s); retrying %d/%d in %.2fs",
                platform or "unknown",
                status.value,
                attempt + 1,
                attempts,
                delay,
            )
            if delay > 0:
                sleep_fn(delay)

    assert last_error is not None
    raise last_error


class BaseReviewConnector:
    """Common interface for all ReviewShield platform connectors."""

    platform_id: str = ""
    platform_name: str = ""
    platform_category: str = "shopping"  # shopping | app_store | business
    default_timeout_seconds: float = 12.0
    max_transient_retries: int = 1
    retry_backoff_seconds: float = 0.25

    def __init__(self, timeout_seconds: Optional[float] = None):
        self.timeout_seconds = self._validate_timeout(
            timeout_seconds if timeout_seconds is not None else self.default_timeout_seconds
        )

    @staticmethod
    def _validate_timeout(timeout_seconds: float) -> float:
        val = float(timeout_seconds)
        if val <= 0:
            raise ValueError("timeout_seconds must be positive.")
        return min(val, 60.0)

    def matches_url(self, url: str) -> bool:
        raise NotImplementedError

    def extract_identifier(self, url: str) -> Optional[str]:
        raise NotImplementedError

    def validate_product_url(self, url: str) -> Dict[str, Any]:
        """Validate a product/app/business URL and extract its identifier."""
        clean_url = (url or "").strip()
        if not clean_url or not self.matches_url(clean_url):
            return {
                "valid": False,
                "platform_id": self.platform_id,
                "identifier": None,
                "requires_redirect_resolution": False,
                "reason": f"URL does not match {self.platform_name or self.platform_id} domains.",
            }
        identifier = self.extract_identifier(clean_url)
        return {
            "valid": bool(identifier),
            "platform_id": self.platform_id,
            "identifier": identifier,
            "requires_redirect_resolution": False,
            "reason": None if identifier else f"Could not extract a valid {self.platform_name} identifier from URL.",
        }

    def normalize_reviews(
        self,
        raw_reviews: List[Dict[str, Any]],
        *,
        product_id: Optional[str] = None,
        product_name: Optional[str] = None,
        source_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Normalize raw reviews using the shared unified 15-field normalizer."""
        from app.review_sources.normalizer import normalize_reviews as shared_normalize

        return shared_normalize(
            raw_reviews,
            source_platform=self.platform_id,
            product_id=product_id,
            product_name=product_name,
            source_url=source_url,
        )

    def validate_review(self, raw_review: Any) -> Dict[str, Any]:
        """Validate a single raw or normalized review record without fabricating missing fields."""
        from app.review_sources.normalizer import normalize_rating

        if not isinstance(raw_review, dict):
            return {"valid": False, "reason": "Review record must be a JSON object/dict."}
        title = str(raw_review.get("review_title") or raw_review.get("title") or "").strip()
        text = str(
            raw_review.get("review_text")
            or raw_review.get("text")
            or raw_review.get("body")
            or raw_review.get("content")
            or raw_review.get("comment")
            or ""
        ).strip()
        if not title and not text:
            return {"valid": False, "reason": "Review record contains neither review text nor review title."}
        raw_rating = raw_review.get("rating")
        if raw_rating is not None and str(raw_rating).strip() != "":
            if normalize_rating(raw_rating) is None:
                return {"valid": False, "reason": "Rating must be numeric between 0 and 5."}
        return {"valid": True, "reason": None}

    def analyze_reviews(
        self,
        reviews: List[Dict[str, Any]],
        *,
        engine: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Score normalized reviews through the existing ReviewShield ML inference engine."""
        if not reviews:
            return {
                "total_uploaded": 0,
                "analyzed_count": 0,
                "fake_count": 0,
                "genuine_count": 0,
                "failure_count": 0,
                "fake_pct": 0.0,
                "genuine_pct": 0.0,
                "results": [],
            }
        import pandas as pd

        if engine is None:
            from app.inference import InferenceEngine

            engine = InferenceEngine.get_instance()

        rows = []
        for item in reviews:
            rows.append(
                {
                    "review_title": item.get("review_title") or "",
                    "review_text": item.get("review_text") or "",
                    "rating": item.get("rating"),
                    "review_date": item.get("review_date"),
                    "reviewer_id": item.get("reviewer_id"),
                    "product_id": item.get("product_id"),
                }
            )
        df = pd.DataFrame(rows)
        mapping = {
            "review_title": "review_title",
            "review_text": "review_text",
            "rating": "rating",
            "review_date": "review_date",
            "reviewer_id": "reviewer_id",
            "product_id": "product_id",
        }
        return engine.predict_bulk(df, mapping)

    def check_credentials(self) -> Dict[str, Any]:
        return sanitize_dict(check_platform_credentials(self.platform_id))

    def get_status(self) -> Dict[str, Any]:
        cred = self.check_credentials()
        configured = bool(cred.get("configured", False))
        status = ConnectorStatus.CONFIGURED if configured else ConnectorStatus.NOT_CONFIGURED
        return sanitize_dict(
            {
                "platform_id": self.platform_id,
                "platform_name": self.platform_name,
                "platform_category": self.platform_category,
                "status": status.value,
                "explanation": cred.get("summary") or STATUS_EXPLANATIONS[status],
                "configured": configured,
                "mode": cred.get("mode", "unknown"),
                "has_official_api_credentials": cred.get("has_official_api_credentials", False),
                "has_provider_api_key": cred.get("has_provider_api_key", False),
                "required_env_vars": cred.get("required_env_vars", []),
                "optional_env_vars": cred.get("optional_env_vars", []),
                "configured_env_vars": cred.get("configured_env_vars", []),
                "missing_env_vars": cred.get("missing_env_vars", []),
                "timeout_seconds": self.timeout_seconds,
            }
        )

    def test_connection(self, client: Optional[Any] = None) -> Dict[str, Any]:
        """Validate connector readiness safely without bypassing restrictions or exposing secrets."""
        status_info = self.get_status()
        if status_info["status"] == ConnectorStatus.NOT_CONFIGURED.value:
            return status_info
        return status_info

    def fetch_via_official_api(
        self,
        url: str,
        identifier: str,
        *,
        max_pages: int = 1,
        timeout_seconds: Optional[float] = None,
        client: Optional[Any] = None,
    ) -> Optional[Dict[str, Any]]:
        """Extension hook for official platform API integrations."""
        return None

    def fetch_via_provider(
        self,
        url: str,
        identifier: str,
        *,
        max_pages: int = 1,
        timeout_seconds: Optional[float] = None,
        client: Optional[Any] = None,
    ) -> Optional[Dict[str, Any]]:
        """Extension hook for authorized third-party review-data providers."""
        return None

    def fetch_reviews(
        self,
        url: str,
        *,
        max_pages: int = 1,
        timeout_seconds: Optional[float] = None,
        client: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Retrieve raw reviews for a validated URL using configured API or permitted public access."""
        raise NotImplementedError
