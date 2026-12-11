from app.review_sources.providers._adapter import UploadOnlyConnector


def _make_ajio_extractor():
    from app.extractors.indian_ecommerce_upload import AjioReviewExtractor

    return AjioReviewExtractor()


class AjioConnector(UploadOnlyConnector):
    platform_id = "ajio"
    platform_name = "AJIO"
    platform_category = "shopping"
    extractor_factory = staticmethod(_make_ajio_extractor)
    limitations = (
        "Upload Only: AJIO does not offer a free public customer-review API and consumer Terms of Use "
        "prohibit automated scraping without authorization. Use CSV/XLSX review upload to analyze AJIO reviews."
    )
