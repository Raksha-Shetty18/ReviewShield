import inspect
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

from app.review_sources.base import (
    BaseReviewConnector,
    ConnectorError,
    ConnectorStatus,
    execute_with_retry,
    map_exception_to_status,
    sanitize_dict,
)
from app.review_sources.capabilities import get_platform_capability
from app.review_sources.config import is_env_var_set


class LegacyExtractorConnector(BaseReviewConnector):
    """
    Thin adapter bridging existing app/extractors/* implementations into the
    universal BaseReviewConnector interface without duplicating extraction logic.
    """

    extractor_factory: Optional[Callable[[], Any]] = None
    supports_permitted_public: bool = True
    supports_official_api: bool = False
    official_api_implemented: bool = False
    official_api_requires_key: bool = True
    supports_third_party_provider: bool = False
    supports_pagination: bool = False
    supports_csv_upload: bool = True
    integration_status: Optional[str] = None
    limitations: str = ""
    legacy_platform_ids: tuple = ()

    def __init__(self, timeout_seconds: Optional[float] = None):
        super().__init__(timeout_seconds=timeout_seconds)
        self._extractor_instance = None

    def _get_extractor(self) -> Any:
        if self._extractor_instance is None:
            if self.extractor_factory is None:
                raise ConnectorError(
                    ConnectorStatus.UNSUPPORTED,
                    f"No extractor factory configured for '{self.platform_id}'.",
                    platform=self.platform_id,
                )
            self._extractor_instance = self.extractor_factory()
        return self._extractor_instance

    def matches_url(self, url: str) -> bool:
        try:
            parsed = urlparse((url or "").strip())
        except Exception:
            return False
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return False
        extractor = self._get_extractor()
        return bool(extractor.matches_url(parsed.hostname, parsed.path or ""))

    def extract_identifier(self, url: str) -> Optional[str]:
        extractor = self._get_extractor()
        if hasattr(extractor, "extract_product_id"):
            return extractor.extract_product_id(url)
        return None

    def is_short_or_redirect_url(self, url: str) -> bool:
        extractor = self._get_extractor()
        if hasattr(extractor, "is_short_or_share_url"):
            return bool(extractor.is_short_or_share_url(url))
        return False

    def validate_url(self, url: str) -> Dict[str, Any]:
        clean_url = (url or "").strip()
        if not clean_url:
            return {
                "valid": False,
                "platform_id": self.platform_id,
                "identifier": None,
                "requires_redirect_resolution": False,
                "reason": "URL is empty.",
            }
        if not self.matches_url(clean_url):
            return {
                "valid": False,
                "platform_id": self.platform_id,
                "identifier": None,
                "requires_redirect_resolution": False,
                "reason": f"URL does not match {self.platform_name} domains or routes.",
            }
        identifier = self.extract_identifier(clean_url)
        is_short = self.is_short_or_redirect_url(clean_url)
        if not identifier and not is_short:
            return {
                "valid": False,
                "platform_id": self.platform_id,
                "identifier": None,
                "requires_redirect_resolution": False,
                "reason": f"Could not extract a valid {self.platform_name} identifier from URL.",
            }
        return {
            "valid": True,
            "platform_id": self.platform_id,
            "identifier": identifier,
            "requires_redirect_resolution": bool(is_short and not identifier),
            "reason": None,
        }

    def validate_product_url(self, url: str) -> Dict[str, Any]:
        return self.validate_url(url)

    def get_capabilities(self) -> Dict[str, Any]:
        cap = get_platform_capability(self.platform_id, self)
        return {
            "supports_permitted_public": self.supports_permitted_public,
            "supports_official_api": self.supports_official_api,
            "official_api_implemented": self.official_api_implemented,
            "official_api_requires_key": self.official_api_requires_key,
            "supports_third_party_provider": self.supports_third_party_provider,
            "supports_pagination": self.supports_pagination,
            "supports_csv_upload": self.supports_csv_upload,
            "supports_url_extraction": cap["supports_url_extraction"],
            "integration_status": cap["integration_status"],
            "status_label": cap["status_label"],
            "policy_gated": cap["policy_gated"],
            "limitations": self.limitations,
        }

    def get_status(self) -> Dict[str, Any]:
        base_status = super().get_status()
        caps = self.get_capabilities()
        base_status["capabilities"] = caps
        base_status["integration_status"] = caps["integration_status"]
        base_status["status_label"] = caps["status_label"]
        base_status["supports_url_extraction"] = caps["supports_url_extraction"]
        base_status["supports_csv_upload"] = caps["supports_csv_upload"]
        base_status["policy_gated"] = caps["policy_gated"]
        base_status["selected_access_method"] = self.select_access_method()
        return sanitize_dict(base_status)

    def analyze_reviews(
        self,
        reviews: Any,
        *,
        engine: Optional[Any] = None,
    ) -> Dict[str, Any]:
        if (self.platform_id or "").lower() in {"google_maps", "google_places", "trustpilot", "g2", "yelp"}:
            raise ConnectorError(
                ConnectorStatus.ACCESS_RESTRICTED,
                f"Automated ML scoring of fetched {self.platform_name} reviews is disabled under platform policy gating.",
                platform=self.platform_id,
                http_status=403,
            )
        return super().analyze_reviews(list(reviews or []), engine=engine)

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
        cred = self.check_credentials()
        if not self.supports_official_api or not self.official_api_implemented:
            raise ConnectorError(
                ConnectorStatus.NOT_CONFIGURED
                if not cred.get("has_official_api_credentials")
                else ConnectorStatus.UNSUPPORTED,
                f"Official API integration is not implemented for {self.platform_name}.",
                platform=self.platform_id,
                http_status=503,
            )
        if self.official_api_requires_key and not cred.get("has_official_api_credentials"):
            missing = ", ".join(cred.get("missing_env_vars") or ())
            raise ConnectorError(
                ConnectorStatus.NOT_CONFIGURED,
                f"Official {self.platform_name} API credentials are not configured"
                + (f" (missing: {missing})." if missing else "."),
                platform=self.platform_id,
                http_status=503,
            )
        return self._call_extractor(
            url,
            max_pages=max_pages,
            review_limit=review_limit,
            timeout_seconds=timeout_seconds,
            client=client,
        )

    def fetch_via_provider(
        self,
        url: str,
        identifier: str,
        *,
        max_pages: int = 1,
        review_limit: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        client: Optional[Any] = None,
    ) -> Optional[Dict[str, Any]]:
        if not is_env_var_set("REVIEW_PROVIDER_API_KEY"):
            raise ConnectorError(
                ConnectorStatus.NOT_CONFIGURED,
                "Authorized third-party review provider is not configured (missing REVIEW_PROVIDER_API_KEY).",
                platform=self.platform_id,
                http_status=503,
            )
        raise ConnectorError(
            ConnectorStatus.UNSUPPORTED,
            f"Third-party review provider mapping is not yet implemented for {self.platform_name}.",
            platform=self.platform_id,
            http_status=501,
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
        if not self.supports_permitted_public:
            raise ConnectorError(
                ConnectorStatus.NOT_CONFIGURED,
                f"{self.platform_name} requires authorized API credentials and does not allow unauthenticated public extraction.",
                platform=self.platform_id,
                http_status=503,
            )
        return self._call_extractor(
            url,
            max_pages=max_pages,
            review_limit=review_limit,
            timeout_seconds=timeout_seconds,
            client=client,
        )

    def _call_extractor(
        self,
        url: str,
        *,
        max_pages: Optional[int] = None,
        review_limit: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        client: Optional[Any] = None,
        extractor_kwargs: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        extractor = self._get_extractor()
        eff_timeout = self._validate_timeout(
            timeout_seconds if timeout_seconds is not None else self.timeout_seconds
        )
        sig_params = inspect.signature(extractor.extract).parameters
        extra_kwargs: Dict[str, Any] = {}
        if max_pages is not None and "max_pages" in sig_params:
            extra_kwargs["max_pages"] = max_pages
        if review_limit is not None and "review_limit" in sig_params:
            extra_kwargs["review_limit"] = review_limit
        if extractor_kwargs:
            for k, v in extractor_kwargs.items():
                if k in sig_params and v is not None:
                    extra_kwargs[k] = v

        def _run() -> Dict[str, Any]:
            try:
                if client is not None:
                    return extractor.extract(url, client=client, **extra_kwargs)
                import httpx
                from app.extractors.base import DEFAULT_HTTP_HEADERS

                with httpx.Client(
                    timeout=eff_timeout,
                    follow_redirects=True,
                    headers=DEFAULT_HTTP_HEADERS,
                ) as http_client:
                    return extractor.extract(url, client=http_client, **extra_kwargs)
            except Exception as inner_exc:
                if getattr(inner_exc, "error_code", None) == "reviews_unavailable":
                    return {
                        "platform": self.platform_id,
                        "product": getattr(inner_exc, "product", None) or {},
                        "reviews": [],
                        "partial": True,
                        "limitations": str(inner_exc),
                    }
                raise

        try:
            return execute_with_retry(
                _run,
                platform=self.platform_id,
                max_retries=self.max_transient_retries,
                backoff_seconds=self.retry_backoff_seconds,
            )
        except ConnectorError:
            raise
        except Exception as exc:
            status, safe_msg, http_status = map_exception_to_status(exc, platform=self.platform_id)
            raise ConnectorError(
                status,
                safe_msg,
                platform=self.platform_id,
                http_status=http_status,
                details={"product": getattr(exc, "product", None)} if getattr(exc, "product", None) else None,
            ) from exc

    def select_access_method(self) -> str:
        """Select the highest-priority authorized access method available."""
        cred = self.check_credentials()
        if not cred.get("configured", False):
            return "none_not_configured"
        if self.official_api_implemented and (
            not self.official_api_requires_key or cred.get("has_official_api_credentials")
        ):
            return "official_api"
        if self.supports_permitted_public:
            return "permitted_public"
        if cred.get("has_provider_api_key") and self.supports_third_party_provider:
            return "third_party_provider"
        return "none_not_configured"

    def fetch_reviews(
        self,
        url: str,
        *,
        max_pages: int = 1,
        review_limit: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        client: Optional[Any] = None,
    ) -> Dict[str, Any]:
        if max_pages < 1:
            raise ValueError("max_pages must be at least 1.")
        if review_limit is not None and review_limit < 1:
            raise ValueError("review_limit must be at least 1.")

        cred = self.check_credentials()
        if not cred.get("configured", False):
            missing = ", ".join(cred.get("missing_env_vars") or ())
            raise ConnectorError(
                ConnectorStatus.NOT_CONFIGURED,
                f"{self.platform_name} connector is NOT_CONFIGURED"
                + (f" (missing: {missing})." if missing else "."),
                platform=self.platform_id,
                http_status=503,
            )

        identifier = self.extract_identifier(url)
        method = self.select_access_method()

        if method == "official_api":
            data = self.fetch_via_official_api(
                url,
                identifier or "",
                max_pages=max_pages,
                review_limit=review_limit,
                timeout_seconds=timeout_seconds,
                client=client,
            )
            access_mode = "official_api"
        elif method == "permitted_public":
            data = self.extract_via_permitted_public(
                url,
                max_pages=max_pages,
                review_limit=review_limit,
                timeout_seconds=timeout_seconds,
                client=client,
            )
            access_mode = "permitted_public"
        elif method == "third_party_provider":
            data = self.fetch_via_provider(
                url,
                identifier or "",
                max_pages=max_pages,
                review_limit=review_limit,
                timeout_seconds=timeout_seconds,
                client=client,
            )
            access_mode = "third_party_provider"
        else:
            raise ConnectorError(
                ConnectorStatus.NOT_CONFIGURED,
                f"No authorized access method is configured for {self.platform_name}.",
                platform=self.platform_id,
                http_status=503,
            )

        result = dict(data or {})
        is_partial = bool(result.get("partial", False))
        result["access_mode"] = access_mode
        result["connector_status"] = (
            ConnectorStatus.PARTIAL_SUCCESS.value if is_partial else ConnectorStatus.SUCCESS.value
        )
        result["max_pages_requested"] = max_pages
        if self.limitations and not result.get("limitations"):
            result["limitations"] = self.limitations
        return result


class UploadOnlyConnector(LegacyExtractorConnector):
    """
    Base connector for platforms with no free, authorized review API or
    permitted URL extraction. Validates product URLs/identifiers locally and
    routes review analysis strictly through CSV/XLSX upload.
    """

    supports_permitted_public = False
    supports_official_api = False
    official_api_implemented = False
    official_api_requires_key = False
    supports_third_party_provider = False
    supports_pagination = False
    supports_csv_upload = True
    integration_status = "UPLOAD_ONLY"

    def get_status(self) -> Dict[str, Any]:
        status = super().get_status()
        status["status"] = ConnectorStatus.UNSUPPORTED.value
        status["configured"] = False
        status["selected_access_method"] = "csv_upload_only"
        status["explanation"] = self.limitations or (
            f"{self.platform_name} is Upload Only: automated URL extraction is disabled; upload CSV/XLSX exports."
        )
        return sanitize_dict(status)

    def fetch_reviews(
        self,
        url: str,
        *,
        max_pages: int = 1,
        review_limit: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        client: Optional[Any] = None,
    ) -> Dict[str, Any]:
        validation = self.validate_url(url)
        product_id = validation.get("identifier")
        product_meta = {"product_id": product_id, "url": url} if product_id else None
        raise ConnectorError(
            ConnectorStatus.ACCESS_RESTRICTED,
            self.limitations
            or f"Automated {self.platform_name} review extraction is unavailable. Upload an authorized CSV/XLSX file instead.",
            platform=self.platform_id,
            http_status=403,
            details={"product": product_meta} if product_meta else None,
        )
