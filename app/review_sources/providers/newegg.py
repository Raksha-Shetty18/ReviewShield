from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_newegg_extractor():
    from app.extractors.shopping_more import NeweggReviewExtractor

    return NeweggReviewExtractor()


class NeweggConnector(LegacyExtractorConnector):
    platform_id = "newegg"
    platform_name = "Newegg"
    platform_category = "shopping"
    extractor_factory = staticmethod(_make_newegg_extractor)
    supports_permitted_public = True
    supports_official_api = False
    official_api_implemented = False
    supports_third_party_provider = True
    supports_pagination = False
    limitations = (
        "No public consumer review API is offered; permitted public page parsing may be limited by dynamic loading or anti-bot checks."
    )
