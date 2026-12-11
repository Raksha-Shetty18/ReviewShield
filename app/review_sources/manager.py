import inspect
import ipaddress
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from app.review_sources.base import (
    BaseReviewConnector,
    ConnectorError,
    ConnectorStatus,
    STATUS_EXPLANATIONS,
    sanitize_dict,
    sanitize_text,
)
from app.review_sources.normalizer import normalize_reviews
from app.review_sources.registry import ReviewSourceRegistry


_BLOCKED_HOSTNAMES = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}


def _is_unsafe_host(hostname: str) -> bool:
    host = (hostname or "").strip().lower().rstrip(".")
    if not host:
        return True
    if host in _BLOCKED_HOSTNAMES or host.endswith(".local") or host.endswith(".internal"):
        return True
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        )
    except ValueError:
        return False


class ReviewSourceManager:
    """
    Unified manager coordinating platform detection, URL/identifier validation,
    credential & connector readiness checks, authorized review retrieval,
    unified schema normalization, deduplication, and ML-ready formatting.
    """

    def __init__(self, registry: Optional[ReviewSourceRegistry] = None):
        self.registry = registry if registry is not None else ReviewSourceRegistry()

    def detect_platform(self, url: str) -> Optional[BaseReviewConnector]:
        return self.registry.detect_connector(url)

    def check_connector_status(self, platform_id: str) -> Dict[str, Any]:
        connector = self.registry.get_connector(platform_id)
        if connector is None:
            return sanitize_dict(
                {
                    "platform_id": platform_id,
                    "platform_name": platform_id,
                    "status": ConnectorStatus.UNSUPPORTED.value,
                    "explanation": STATUS_EXPLANATIONS[ConnectorStatus.UNSUPPORTED],
                    "configured": False,
                }
            )
        return connector.get_status()

    def list_connector_statuses(self) -> List[Dict[str, Any]]:
        return self.registry.get_all_statuses()

    def test_connector_connection(
        self, platform_id: str, client: Optional[Any] = None
    ) -> Dict[str, Any]:
        connector = self.registry.get_connector(platform_id)
        if connector is None:
            return self.check_connector_status(platform_id)
        return sanitize_dict(connector.test_connection(client=client))

    def validate_url(self, url: str) -> Dict[str, Any]:
        clean_url = (url or "").strip()
        if not clean_url:
            return {
                "valid": False,
                "status": ConnectorStatus.UNSUPPORTED.value,
                "platform_id": None,
                "platform_name": None,
                "identifier": None,
                "reason": "Please enter a valid product, app, or business URL.",
            }

        try:
            parsed = urlparse(clean_url)
        except Exception:
            return {
                "valid": False,
                "status": ConnectorStatus.UNSUPPORTED.value,
                "platform_id": None,
                "platform_name": None,
                "identifier": None,
                "reason": "Malformed URL.",
            }

        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return {
                "valid": False,
                "status": ConnectorStatus.UNSUPPORTED.value,
                "platform_id": None,
                "platform_name": None,
                "identifier": None,
                "reason": "URL must start with http:// or https:// and include a valid domain.",
            }

        if _is_unsafe_host(parsed.hostname):
            return {
                "valid": False,
                "status": ConnectorStatus.ACCESS_RESTRICTED.value,
                "platform_id": None,
                "platform_name": None,
                "identifier": None,
                "reason": "Local, private, or internal network addresses are not permitted.",
            }

        connector = self.detect_platform(clean_url)
        if connector is None:
            return {
                "valid": False,
                "status": ConnectorStatus.UNSUPPORTED.value,
                "platform_id": None,
                "platform_name": None,
                "identifier": None,
                "reason": (
                    f"Unsupported platform '{parsed.hostname}'. "
                    "Use a supported platform URL or upload a CSV/XLSX review file instead."
                ),
            }

        if hasattr(connector, "validate_url"):
            val = connector.validate_url(clean_url)
        else:
            identifier = connector.extract_identifier(clean_url)
            val = {
                "valid": bool(identifier),
                "platform_id": connector.platform_id,
                "identifier": identifier,
                "requires_redirect_resolution": False,
                "reason": None if identifier else f"Missing valid identifier for {connector.platform_name}.",
            }

        return {
            "valid": bool(val.get("valid", False)),
            "status": (
                ConnectorStatus.CONFIGURED.value
                if val.get("valid")
                else ConnectorStatus.CONNECTION_FAILED.value
            ),
            "platform_id": connector.platform_id,
            "platform_name": connector.platform_name,
            "platform_category": connector.platform_category,
            "identifier": val.get("identifier"),
            "requires_redirect_resolution": bool(val.get("requires_redirect_resolution", False)),
            "reason": val.get("reason"),
        }

    @staticmethod
    def build_inference_rows(
        normalized_reviews: List[Dict[str, Any]],
        *,
        fallback_product_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Convert unified normalized reviews into dicts strictly compatible with
        InferenceEngine.predict_bulk without fabricating missing reviewer IDs.
        """
        rows: List[Dict[str, Any]] = []
        for item in normalized_reviews:
            rows.append(
                {
                    "review_id": item.get("review_id"),
                    "reviewer_id": item.get("reviewer_id"),
                    "reviewer_name": item.get("reviewer_name"),
                    "review_title": item.get("review_title") or "",
                    "review_text": item.get("review_text") or "",
                    "rating": item.get("rating"),
                    "review_date": item.get("review_date"),
                    "verified_purchase": item.get("verified_purchase"),
                    "helpful_votes": item.get("helpful_votes"),
                    "product_id": item.get("product_id") or fallback_product_id,
                    "source_platform": item.get("source_platform"),
                }
            )
        return rows

    def _error_response(
        self,
        *,
        status: ConnectorStatus,
        message: str,
        url: str,
        platform_id: Optional[str] = None,
        platform_name: Optional[str] = None,
        identifier: Optional[str] = None,
        product: Optional[Dict[str, Any]] = None,
        limitations: Optional[List[str]] = None,
        access_mode: Optional[str] = None,
        http_status: Optional[int] = None,
        outcome: Optional[str] = None,
        diagnostics: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        clean_msg = sanitize_text(message) or STATUS_EXPLANATIONS[status]
        return sanitize_dict(
            {
                "success": False,
                "status": status.value,
                "explanation": STATUS_EXPLANATIONS[status],
                "error": clean_msg,
                "http_status": http_status,
                "platform_id": platform_id,
                "platform_name": platform_name,
                "identifier": identifier,
                "source_url": url,
                "access_mode": access_mode,
                "outcome": outcome,
                "diagnostics": diagnostics,
                "csv_fallback_recommended": True,
                "product": product,
                "reviews": [],
                "ml_records": [],
                "extraction_stats": {
                    "raw_retrieved_count": 0,
                    "normalized_count": 0,
                    "duplicates_removed": 0,
                    "malformed_skipped": 0,
                    "missing_metadata": {},
                    "limitations": limitations or [],
                    "access_mode": access_mode,
                    "connector_status": status.value,
                    "extraction_timestamp": None,
                },
            }
        )

    def fetch_and_normalize(
        self,
        url: str,
        *,
        max_pages: int = 1,
        review_limit: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        client: Optional[Any] = None,
        raise_on_error: bool = False,
    ) -> Dict[str, Any]:
        if max_pages < 1:
            if raise_on_error:
                raise ConnectorError(ConnectorStatus.CONNECTION_FAILED, "max_pages must be at least 1.")
            return self._error_response(
                status=ConnectorStatus.CONNECTION_FAILED,
                message="max_pages must be at least 1.",
                url=url,
                http_status=400,
            )
        if review_limit is not None and review_limit < 1:
            if raise_on_error:
                raise ConnectorError(ConnectorStatus.CONNECTION_FAILED, "review_limit must be at least 1.")
            return self._error_response(
                status=ConnectorStatus.CONNECTION_FAILED,
                message="review_limit must be at least 1.",
                url=url,
                http_status=400,
            )

        validation = self.validate_url(url)
        if not validation["valid"]:
            status = ConnectorStatus(validation["status"])
            if status == ConnectorStatus.CONFIGURED:
                status = ConnectorStatus.CONNECTION_FAILED
            if raise_on_error:
                raise ConnectorError(
                    status,
                    validation["reason"] or "Invalid URL.",
                    platform=validation.get("platform_id"),
                )
            return self._error_response(
                status=status,
                message=validation["reason"] or "Invalid URL.",
                url=url,
                platform_id=validation.get("platform_id"),
                platform_name=validation.get("platform_name"),
                identifier=validation.get("identifier"),
                http_status=400 if status != ConnectorStatus.ACCESS_RESTRICTED else 403,
            )

        connector = self.registry.get_connector(validation["platform_id"])
        assert connector is not None
        status_info = connector.get_status()
        if status_info.get("integration_status") == "UPLOAD_ONLY" and status_info.get("status") == ConnectorStatus.UNSUPPORTED.value:
            msg = status_info.get("explanation") or (
                f"{connector.platform_name} is Upload Only: automated URL extraction is unavailable; upload CSV/XLSX files instead."
            )
            if raise_on_error:
                raise ConnectorError(
                    ConnectorStatus.ACCESS_RESTRICTED,
                    msg,
                    platform=connector.platform_id,
                    http_status=403,
                )
            return self._error_response(
                status=ConnectorStatus.ACCESS_RESTRICTED,
                message=msg,
                url=url,
                platform_id=connector.platform_id,
                platform_name=connector.platform_name,
                identifier=validation.get("identifier"),
                limitations=[connector.get_capabilities().get("limitations", "")]
                if connector.get_capabilities().get("limitations")
                else [],
                access_mode="csv_upload_only",
                http_status=403,
            )
        if not status_info.get("configured", False):
            msg = status_info.get("explanation") or STATUS_EXPLANATIONS[ConnectorStatus.NOT_CONFIGURED]
            if raise_on_error:
                raise ConnectorError(
                    ConnectorStatus.NOT_CONFIGURED,
                    msg,
                    platform=connector.platform_id,
                    http_status=503,
                )
            return self._error_response(
                status=ConnectorStatus.NOT_CONFIGURED,
                message=msg,
                url=url,
                platform_id=connector.platform_id,
                platform_name=connector.platform_name,
                identifier=validation.get("identifier"),
                limitations=[connector.get_capabilities().get("limitations", "")]
                if connector.get_capabilities().get("limitations")
                else [],
                http_status=503,
            )

        try:
            fetch_kwargs: Dict[str, Any] = {
                "max_pages": max_pages,
                "timeout_seconds": timeout_seconds,
                "client": client,
            }
            if review_limit is not None and "review_limit" in inspect.signature(connector.fetch_reviews).parameters:
                fetch_kwargs["review_limit"] = review_limit
            raw_result = connector.fetch_reviews(url, **fetch_kwargs)
        except ConnectorError as exc:
            if raise_on_error:
                raise
            details = exc.details if isinstance(exc.details, dict) else {}
            product = details.get("product")
            limitations = []
            cap_lim = connector.get_capabilities().get("limitations")
            if cap_lim:
                limitations.append(cap_lim)
            return self._error_response(
                status=exc.status,
                message=exc.message,
                url=url,
                platform_id=connector.platform_id,
                platform_name=connector.platform_name,
                identifier=validation.get("identifier"),
                product=product,
                limitations=limitations,
                access_mode=status_info.get("selected_access_method"),
                http_status=exc.http_status,
                outcome=details.get("outcome"),
                diagnostics=details.get("diagnostics"),
            )

        product = dict(raw_result.get("product") or {})
        raw_reviews = list(raw_result.get("reviews") or [])
        resolved_product_id = (
            product.get("product_id")
            or product.get("asin")
            or product.get("app_id")
            or product.get("domain")
            or product.get("business_id")
            or validation.get("identifier")
        )
        resolved_product_name = product.get("title") or product.get("name")
        resolved_url = (
            product.get("url")
            or raw_result.get("resolved_url")
            or url
        )

        normalized_bundle = normalize_reviews(
            raw_reviews,
            source_platform=connector.platform_id,
            product_id=str(resolved_product_id) if resolved_product_id is not None else None,
            product_name=str(resolved_product_name) if resolved_product_name is not None else None,
            source_url=str(resolved_url),
        )

        limitations: List[str] = []
        cap_lim = connector.get_capabilities().get("limitations")
        if cap_lim:
            limitations.append(cap_lim)
        raw_lim = raw_result.get("limitations")
        if raw_lim and raw_lim not in limitations:
            limitations.append(str(raw_lim))
        if max_pages > 1 and not connector.get_capabilities().get("supports_pagination", False):
            limitations.append(
                f"Requested max_pages={max_pages}, but {connector.platform_name} permitted extraction supports single-page retrieval only."
            )

        missing_summary = normalized_bundle["metadata_summary"]
        if missing_summary.get("fields_always_missing"):
            limitations.append(
                "Missing fields from source response: "
                + ", ".join(missing_summary["fields_always_missing"])
            )

        is_partial = bool(raw_result.get("partial", False)) or bool(raw_result.get("partial_errors"))
        if raw_result.get("connector_status") == ConnectorStatus.PARTIAL_SUCCESS.value:
            is_partial = True
        if normalized_bundle["malformed_skipped"] > 0 and normalized_bundle["normalized_count"] > 0:
            is_partial = True

        final_status = ConnectorStatus.PARTIAL_SUCCESS if is_partial else ConnectorStatus.SUCCESS
        normalized_reviews = normalized_bundle["reviews"]
        if review_limit is not None and len(normalized_reviews) > review_limit:
            normalized_reviews = normalized_reviews[:review_limit]
            limitations.append(f"Normalized reviews trimmed to requested limit ({review_limit}).")
        ml_records = self.build_inference_rows(
            normalized_reviews,
            fallback_product_id=str(resolved_product_id) if resolved_product_id is not None else None,
        )

        no_reviews_note = None
        if len(normalized_reviews) == 0:
            no_reviews_note = raw_result.get("limitations") or (
                f"No reviews were returned by the review extraction service for this {connector.platform_name} item. "
                "This does not necessarily mean the product has no customer reviews. Upload a CSV/XLSX file as fallback."
            )
            if no_reviews_note not in limitations:
                limitations.append(no_reviews_note)

        outcome_val = raw_result.get("outcome")
        if not outcome_val:
            outcome_val = "SUCCESS_ZERO_REVIEWS" if len(normalized_reviews) == 0 else "SUCCESS_WITH_REVIEWS"

        return sanitize_dict(
            {
                "success": True,
                "status": final_status.value,
                "explanation": STATUS_EXPLANATIONS[final_status],
                "error": no_reviews_note,
                "outcome": outcome_val,
                "diagnostics": raw_result.get("diagnostics"),
                "platform_id": connector.platform_id,
                "platform_name": connector.platform_name,
                "platform_category": connector.platform_category,
                "identifier": resolved_product_id,
                "source_url": resolved_url,
                "access_mode": raw_result.get("access_mode"),
                "csv_fallback_recommended": len(normalized_reviews) == 0 or is_partial,
                "product": product or None,
                "google_places_attribution": raw_result.get("google_places_attribution"),
                "reviews": normalized_reviews,
                "ml_records": ml_records,
                "extraction_stats": {
                    "raw_retrieved_count": normalized_bundle["total_input"],
                    "normalized_count": normalized_bundle["normalized_count"],
                    "duplicates_removed": normalized_bundle["duplicates_removed"],
                    "malformed_skipped": normalized_bundle["malformed_skipped"],
                    "missing_metadata": missing_summary,
                    "limitations": limitations,
                    "access_mode": raw_result.get("access_mode"),
                    "connector_status": final_status.value,
                    "extraction_timestamp": normalized_bundle["extraction_timestamp"],
                    "max_pages_requested": max_pages,
                    "review_limit_requested": review_limit,
                },
            }
        )
