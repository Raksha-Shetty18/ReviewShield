from app.review_sources.providers._adapter import UploadOnlyConnector


def _make_mamaearth_extractor():
    from app.extractors.indian_ecommerce_upload import MamaearthReviewExtractor

    return MamaearthReviewExtractor()


class MamaearthConnector(UploadOnlyConnector):
    platform_id = "mamaearth"
    platform_name = "Mamaearth"
    platform_category = "shopping"
    extractor_factory = staticmethod(_make_mamaearth_extractor)
    limitations = (
        "Upload Only: Mamaearth does not offer a free public customer-review API and Terms & Conditions "
        "restrict automated data extraction tools. Use CSV/XLSX review upload to analyze Mamaearth reviews."
    )
