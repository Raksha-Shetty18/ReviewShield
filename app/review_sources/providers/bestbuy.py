from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_bestbuy_extractor():
    from app.extractors.target_bestbuy import BestBuyReviewExtractor

    return BestBuyReviewExtractor()


class BestBuyConnector(LegacyExtractorConnector):
    platform_id = "bestbuy"
    platform_name = "Best Buy"
    platform_category = "shopping"
    extractor_factory = staticmethod(_make_bestbuy_extractor)
    supports_permitted_public = True
    supports_official_api = False
    official_api_implemented = False
    supports_third_party_provider = True
    supports_pagination = False
    limitations = (
        "Permitted public product page parser; access restrictions or dynamically loaded reviews may limit results."
    )
