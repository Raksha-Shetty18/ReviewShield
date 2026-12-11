from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_ebay_extractor():
    from app.extractors.ebay import EbayReviewExtractor

    return EbayReviewExtractor()


class EbayConnector(LegacyExtractorConnector):
    platform_id = "ebay"
    platform_name = "eBay"
    platform_category = "shopping"
    extractor_factory = staticmethod(_make_ebay_extractor)
    supports_permitted_public = True
    supports_official_api = True
    official_api_implemented = False
    supports_third_party_provider = True
    supports_pagination = False
    limitations = (
        "eBay frequently enforces HTTP 403/anti-bot restrictions on automated public page requests. "
        "Official eBay OAuth APIs do not provide arbitrary listing buyer-review feeds; CSV upload fallback is available."
    )
