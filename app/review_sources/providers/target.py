from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_target_extractor():
    from app.extractors.target_bestbuy import TargetReviewExtractor

    return TargetReviewExtractor()


class TargetConnector(LegacyExtractorConnector):
    platform_id = "target"
    platform_name = "Target"
    platform_category = "shopping"
    extractor_factory = staticmethod(_make_target_extractor)
    supports_permitted_public = True
    supports_official_api = False
    official_api_implemented = False
    supports_third_party_provider = True
    supports_pagination = False
    limitations = (
        "Target often renders customer reviews dynamically on the client side; "
        "public page parsing is limited to server-rendered/JSON-LD review data."
    )
