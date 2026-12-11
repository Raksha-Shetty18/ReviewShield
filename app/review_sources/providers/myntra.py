from app.review_sources.providers._adapter import UploadOnlyConnector


def _make_myntra_extractor():
    from app.extractors.indian_ecommerce_upload import MyntraReviewExtractor

    return MyntraReviewExtractor()


class MyntraConnector(UploadOnlyConnector):
    platform_id = "myntra"
    platform_name = "Myntra"
    platform_category = "shopping"
    extractor_factory = staticmethod(_make_myntra_extractor)
    limitations = (
        "Upload Only: Myntra does not offer a free public customer-review API and Terms of Use restrict "
        "automated page scraping. Use CSV/XLSX review upload to analyze Myntra reviews."
    )
