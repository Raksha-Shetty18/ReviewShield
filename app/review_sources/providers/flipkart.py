from typing import Any, Dict, Optional

import httpx

from app.review_sources.base import (
    ConnectorError,
    ConnectorStatus,
    execute_with_retry,
    map_exception_to_status,
)
from app.review_sources.config import get_secret_value, is_env_var_set
from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_flipkart_extractor():
    from app.extractors.flipkart import FlipkartReviewExtractor

    return FlipkartReviewExtractor()


class FlipkartConnector(LegacyExtractorConnector):
    platform_id = "flipkart"
    platform_name = "Flipkart"
    platform_category = "shopping"
    extractor_factory = staticmethod(_make_flipkart_extractor)
    supports_permitted_public = True
    supports_official_api = True
    official_api_implemented = False
    supports_third_party_provider = True
    supports_pagination = True
    limitations = (
        "Flipkart Affiliate API only provides catalog metadata and aggregate ratings, never customer review text. "
        "Short links (dl.flipkart.com) require safe redirect resolution to verified Flipkart domains. "
        "Supports direct Apify integration via APIFY_API_TOKEN (Actor omkar-cloud/flipkart-reviews-scraper, "
        "initial limit 20 reviews/product) or custom provider (REVIEW_PROVIDER_API_KEY + FLIPKART_REVIEW_PROVIDER_URL); "
        "otherwise CSV/XLSX upload fallback is available when public pages restrict or omit review text."
    )

    def select_access_method(self) -> str:
        cred = self.check_credentials()
        if not cred.get("configured", False):
            return "none_not_configured"
        if is_env_var_set("APIFY_API_TOKEN"):
            return "third_party_provider"
        if is_env_var_set("REVIEW_PROVIDER_API_KEY") and is_env_var_set("FLIPKART_REVIEW_PROVIDER_URL"):
            return "third_party_provider"
        if self.supports_permitted_public:
            return "permitted_public"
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
        has_affiliate = is_env_var_set("FLIPKART_AFFILIATE_ID") or is_env_var_set("FLIPKART_AFFILIATE_TOKEN")
        if has_affiliate:
            raise ConnectorError(
                ConnectorStatus.UNSUPPORTED,
                "Flipkart Affiliate API only exposes catalog metadata and aggregate product/seller ratings, "
                "never individual customer review text. Use an authorized review provider or CSV/XLSX upload fallback.",
                platform=self.platform_id,
                http_status=501,
            )
        raise ConnectorError(
            ConnectorStatus.NOT_CONFIGURED,
            "No official Flipkart customer review API is configured or available.",
            platform=self.platform_id,
            http_status=503,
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
        if is_env_var_set("APIFY_API_TOKEN"):
            from app.extractors.base import DEFAULT_HTTP_HEADERS
            from app.review_sources.providers.apify_flipkart import ApifyFlipkartProviderAdapter

            apify_token = get_secret_value("APIFY_API_TOKEN")
            apify_actor_id = get_secret_value("APIFY_FLIPKART_ACTOR_ID") or None
            eff_timeout = self._validate_timeout(
                timeout_seconds if timeout_seconds is not None else 60.0
            )
            adapter = ApifyFlipkartProviderAdapter()

            def _run_apify() -> Dict[str, Any]:
                try:
                    if client is not None:
                        return adapter.fetch_reviews(
                            url,
                            api_token=apify_token,
                            actor_id=apify_actor_id,
                            max_reviews_per_product=review_limit,
                            timeout_seconds=eff_timeout,
                            client=client,
                        )
                    with httpx.Client(
                        timeout=eff_timeout,
                        follow_redirects=False,
                        headers=DEFAULT_HTTP_HEADERS,
                    ) as http_client:
                        return adapter.fetch_reviews(
                            url,
                            api_token=apify_token,
                            actor_id=apify_actor_id,
                            max_reviews_per_product=review_limit,
                            timeout_seconds=eff_timeout,
                            client=http_client,
                        )
                except Exception as inner_exc:
                    if getattr(inner_exc, "error_code", None) == "reviews_unavailable":
                        return {
                            "platform": self.platform_id,
                            "product": getattr(inner_exc, "product", None) or {},
                            "reviews": [],
                            "partial": True,
                            "outcome": getattr(inner_exc, "outcome", None) or "SUCCESS_ZERO_REVIEWS",
                            "diagnostics": getattr(inner_exc, "diagnostics", None),
                            "limitations": str(inner_exc),
                        }
                    if getattr(inner_exc, "diagnostics", None) or getattr(inner_exc, "outcome", None):
                        status, safe_msg, http_status = map_exception_to_status(inner_exc, platform=self.platform_id)
                        details: Dict[str, Any] = {}
                        if getattr(inner_exc, "product", None):
                            details["product"] = getattr(inner_exc, "product")
                        if getattr(inner_exc, "outcome", None):
                            details["outcome"] = getattr(inner_exc, "outcome")
                        if getattr(inner_exc, "diagnostics", None):
                            details["diagnostics"] = getattr(inner_exc, "diagnostics")
                        raise ConnectorError(
                            status,
                            safe_msg,
                            platform=self.platform_id,
                            http_status=http_status,
                            details=details or None,
                        ) from inner_exc
                    raise

            try:
                # Never auto-retry live Apify Actor runs to avoid duplicate billing on slow timeouts
                return execute_with_retry(
                    _run_apify,
                    platform=self.platform_id,
                    max_retries=0,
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

        if not is_env_var_set("REVIEW_PROVIDER_API_KEY"):
            raise ConnectorError(
                ConnectorStatus.NOT_CONFIGURED,
                "Authorized third-party Flipkart review provider is not configured (missing APIFY_API_TOKEN or REVIEW_PROVIDER_API_KEY).",
                platform=self.platform_id,
                http_status=503,
            )
        if not is_env_var_set("FLIPKART_REVIEW_PROVIDER_URL"):
            raise ConnectorError(
                ConnectorStatus.UNSUPPORTED,
                "FLIPKART_REVIEW_PROVIDER_URL is not configured for licensed Flipkart review retrieval. "
                "Configure a documented HTTPS provider endpoint or use CSV/XLSX upload fallback.",
                platform=self.platform_id,
                http_status=501,
            )

        extractor = self._get_extractor()
        eff_timeout = self._validate_timeout(
            timeout_seconds if timeout_seconds is not None else self.timeout_seconds
        )
        api_key = get_secret_value("REVIEW_PROVIDER_API_KEY")
        provider_url = get_secret_value("FLIPKART_REVIEW_PROVIDER_URL")

        def _run() -> Dict[str, Any]:
            try:
                if client is not None:
                    return extractor.fetch_via_authorized_provider(
                        url,
                        product_id=identifier or None,
                        api_key=api_key,
                        provider_url=provider_url,
                        max_pages=max_pages,
                        review_limit=review_limit,
                        client=client,
                    )
                from app.extractors.base import DEFAULT_HTTP_HEADERS

                with httpx.Client(
                    timeout=eff_timeout,
                    follow_redirects=False,
                    headers=DEFAULT_HTTP_HEADERS,
                ) as http_client:
                    return extractor.fetch_via_authorized_provider(
                        url,
                        product_id=identifier or None,
                        api_key=api_key,
                        provider_url=provider_url,
                        max_pages=max_pages,
                        review_limit=review_limit,
                        client=http_client,
                    )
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
