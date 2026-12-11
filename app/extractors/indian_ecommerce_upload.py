import re
from typing import Dict, Optional, Tuple
from urllib.parse import urlparse

import httpx

from app.extractors.base import (
    BaseReviewExtractor,
    InvalidIdentifierError,
    InvalidProductUrlError,
    PlatformAccessRestrictedError,
    strip_url_fragment,
)


class UploadOnlyPlatformExtractor(BaseReviewExtractor):
    """
    Shared extractor for platforms where no free, authorized review API exists
    and automated page extraction is disallowed by platform terms.
    Performs URL/product-ID validation cleanly without making any HTTP scraping requests.
    """

    platform_id: str = ""
    platform_name: str = ""
    platform_category: str = "shopping"
    allowed_domains: tuple = ()
    requires_api_key: bool = False
    required_env_var: Optional[str] = None
    integration_status: str = "UPLOAD_ONLY"
    upload_only_reason: str = ""

    _DISALLOWED_ROUTES = (
        "/cart",
        "/checkout",
        "/login",
        "/signin",
        "/account",
        "/wishlist",
        "/orders",
        "/search",
        "/terms",
        "/privacy",
    )

    @classmethod
    def _is_disallowed_route(cls, path: str) -> bool:
        path_lower = (path or "").lower()
        return any(
            path_lower == route or path_lower.startswith(f"{route}/")
            for route in cls._DISALLOWED_ROUTES
        )

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        return None

    def extract(
        self,
        raw_url: str,
        client: Optional[httpx.Client] = None,
    ) -> Dict[str, object]:
        clean = (raw_url or "").strip()
        if not clean:
            raise InvalidProductUrlError(
                f"Please enter a valid {self.platform_name} product URL.",
                platform=self.platform_id,
            )
        parsed_raw = urlparse(clean)
        if parsed_raw.scheme.lower() not in {"http", "https"} or not parsed_raw.hostname:
            raise InvalidProductUrlError(
                f"Invalid {self.platform_name} URL format.",
                platform=self.platform_id,
            )
        if not self.matches_url(parsed_raw.hostname, parsed_raw.path or ""):
            raise InvalidProductUrlError(
                f"URL does not belong to {self.platform_name}.",
                platform=self.platform_id,
            )
        validated_url = strip_url_fragment(clean)
        product_id = self.extract_product_id(validated_url)
        if not product_id:
            raise InvalidIdentifierError(
                f"Invalid {self.platform_name} product URL. Please provide a valid {self.platform_name} product link.",
                platform=self.platform_id,
            )

        parsed = urlparse(validated_url)
        product_meta: Dict[str, object] = {
            "product_id": product_id,
            "title": f"{self.platform_name} Product ({product_id})",
            "url": validated_url,
            "domain": parsed.hostname or (self.allowed_domains[0] if self.allowed_domains else ""),
        }
        raise PlatformAccessRestrictedError(
            self.upload_only_reason
            or (
                f"Automated {self.platform_name} review extraction is unavailable: no free, authorized "
                f"public review API is provided and automated scraping is restricted. "
                f"Please upload a CSV or XLSX review export instead."
            ),
            platform=self.platform_id,
            product=product_meta,
            restriction_type="upload_only_platform",
        )


class AjioReviewExtractor(UploadOnlyPlatformExtractor):
    platform_id = "ajio"
    platform_name = "AJIO"
    platform_category = "shopping"
    allowed_domains = ("ajio.com",)
    upload_only_reason = (
        "Automated AJIO review extraction is unavailable: AJIO offers no free public customer-review API "
        "and Reliance Retail's consumer Terms of Use prohibit automated scraping or data mining without authorization. "
        "Please upload an authorized AJIO CSV or XLSX review export instead."
    )

    _PRODUCT_RE = re.compile(r"/p/([A-Za-z0-9_-]{5,32})(?:[/?#]|$)", re.IGNORECASE)

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        path = urlparse((url or "").strip()).path or ""
        if not path or cls._is_disallowed_route(path):
            return None
        match = cls._PRODUCT_RE.search(path)
        return match.group(1) if match else None


class MyntraReviewExtractor(UploadOnlyPlatformExtractor):
    platform_id = "myntra"
    platform_name = "Myntra"
    platform_category = "shopping"
    allowed_domains = ("myntra.com",)
    upload_only_reason = (
        "Automated Myntra review extraction is unavailable: Myntra offers no free public customer-review API "
        "and Myntra's published Terms of Use restrict automated page scraping. "
        "Please upload an authorized Myntra CSV or XLSX review export instead."
    )

    _PRODUCT_RE = re.compile(r"/(\d{5,15})(?:/buy)?(?:[/?#]|$)", re.IGNORECASE)

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        path = urlparse((url or "").strip()).path or ""
        if not path or cls._is_disallowed_route(path):
            return None
        match = cls._PRODUCT_RE.search(path)
        return match.group(1) if match else None


class MamaearthReviewExtractor(UploadOnlyPlatformExtractor):
    platform_id = "mamaearth"
    platform_name = "Mamaearth"
    platform_category = "shopping"
    allowed_domains = ("mamaearth.in",)
    upload_only_reason = (
        "Automated Mamaearth review extraction is unavailable: Mamaearth offers no free public customer-review API "
        "and Mamaearth's Terms & Conditions restrict automated data extraction tools. "
        "Please upload an authorized Mamaearth CSV or XLSX review export instead."
    )

    _PRODUCT_RE = re.compile(r"/product/([A-Za-z0-9][A-Za-z0-9._-]{2,120})(?:[/?#]|$)", re.IGNORECASE)

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        path = urlparse((url or "").strip()).path or ""
        if not path or cls._is_disallowed_route(path):
            return None
        match = cls._PRODUCT_RE.search(path)
        return match.group(1) if match else None
