from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_aliexpress_extractor():
    from app.extractors.shopping_more import AliExpressReviewExtractor

    return AliExpressReviewExtractor()


class AliExpressConnector(LegacyExtractorConnector):
    platform_id = "aliexpress"
    platform_name = "AliExpress"
    platform_category = "shopping"
    extractor_factory = staticmethod(_make_aliexpress_extractor)
    supports_permitted_public = True
    supports_official_api = False
    official_api_implemented = False
    supports_third_party_provider = True
    supports_pagination = False
    limitations = (
        "No public consumer review API is offered; public product pages may require login or dynamic client rendering."
    )
