from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_walmart_extractor():
    from app.extractors.walmart import WalmartReviewExtractor

    return WalmartReviewExtractor()


class WalmartConnector(LegacyExtractorConnector):
    platform_id = "walmart"
    platform_name = "Walmart"
    platform_category = "shopping"
    extractor_factory = staticmethod(_make_walmart_extractor)
    supports_permitted_public = True
    supports_official_api = True
    official_api_implemented = False
    supports_third_party_provider = True
    supports_pagination = False
    limitations = (
        "Permitted public page parsing extracts embedded Next.js/HTML reviews when accessible; "
        "anti-bot protection or partner-only API restrictions may apply."
    )
