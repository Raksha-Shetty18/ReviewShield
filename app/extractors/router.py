from typing import Dict, List, Optional
from urllib.parse import urlparse

import httpx

from app.extractors.amazon import AmazonReviewExtractor
from app.extractors.app_stores import (
    AppleAppStoreReviewExtractor,
    GooglePlayReviewExtractor,
    SteamReviewExtractor,
    WordPressPluginReviewExtractor,
)
from app.extractors.base import (
    BaseReviewExtractor,
    InvalidProductUrlError,
    UnsupportedPlatformError,
)
from app.extractors.business_software import (
    G2ReviewExtractor,
    GooglePlacesReviewExtractor,
    TrustpilotReviewExtractor,
    YelpReviewExtractor,
)
from app.extractors.ebay import EbayReviewExtractor
from app.extractors.flipkart import FlipkartReviewExtractor
from app.extractors.indian_ecommerce_upload import (
    AjioReviewExtractor,
    MamaearthReviewExtractor,
    MyntraReviewExtractor,
)
from app.extractors.shopping_more import (
    AliExpressReviewExtractor,
    EtsyReviewExtractor,
    NeweggReviewExtractor,
)
from app.extractors.target_bestbuy import BestBuyReviewExtractor, TargetReviewExtractor
from app.extractors.walmart import WalmartReviewExtractor
from app.review_sources.capabilities import get_platform_capability


PLATFORM_EXTRACTORS: List[BaseReviewExtractor] = [
    AmazonReviewExtractor(),
    FlipkartReviewExtractor(),
    EbayReviewExtractor(),
    WalmartReviewExtractor(),
    TargetReviewExtractor(),
    BestBuyReviewExtractor(),
    NeweggReviewExtractor(),
    AliExpressReviewExtractor(),
    EtsyReviewExtractor(),
    AjioReviewExtractor(),
    MyntraReviewExtractor(),
    MamaearthReviewExtractor(),
    SteamReviewExtractor(),
    AppleAppStoreReviewExtractor(),
    GooglePlayReviewExtractor(),
    WordPressPluginReviewExtractor(),
    TrustpilotReviewExtractor(),
    G2ReviewExtractor(),
    YelpReviewExtractor(),
    GooglePlacesReviewExtractor(),
]

SUPPORTED_PLATFORMS = [
    {
        "id": ext.platform_id,
        "name": ext.platform_name,
        "category": ext.platform_category,
        "requires_api_key": ext.requires_api_key,
        "required_env_var": ext.required_env_var,
        **{
            k: v
            for k, v in get_platform_capability(ext.platform_id, ext).items()
            if k in ("integration_status", "status_label", "supports_url_extraction", "supports_csv_upload", "policy_gated", "access_summary", "short_description")
        },
    }
    for ext in PLATFORM_EXTRACTORS
]

SUPPORTED_PLATFORM_NAMES = [ext.platform_name for ext in PLATFORM_EXTRACTORS]


def detect_platform_extractor(raw_url: str) -> BaseReviewExtractor:
    """Validate a product/app/business URL and route it to the matching platform-specific extractor."""
    if not raw_url or not isinstance(raw_url, str) or not raw_url.strip():
        raise InvalidProductUrlError("Please enter a product, app, or business URL before fetching reviews.")

    cleaned = raw_url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc or not parsed.hostname:
        raise InvalidProductUrlError(
            "Invalid URL format. Please enter a complete URL starting with https://."
        )

    hostname = parsed.hostname
    path = parsed.path or ""
    for extractor in PLATFORM_EXTRACTORS:
        if extractor.matches_url(hostname, path):
            return extractor

    supported_str = ", ".join(SUPPORTED_PLATFORM_NAMES)
    raise UnsupportedPlatformError(
        f"Unsupported website '{hostname}'. Currently supported platforms: {supported_str}. "
        "For unsupported websites or restricted pages, please use the CSV review upload fallback."
    )


def extract_product_reviews_from_url(
    raw_url: str,
    client: Optional[httpx.Client] = None,
) -> Dict[str, object]:
    """Detect the platform from the URL, route to its extractor, and return extracted reviews."""
    extractor = detect_platform_extractor(raw_url)
    return extractor.extract(raw_url, client=client)
