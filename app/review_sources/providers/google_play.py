from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_google_play_extractor():
    from app.extractors.app_stores import GooglePlayReviewExtractor

    return GooglePlayReviewExtractor()


class GooglePlayConnector(LegacyExtractorConnector):
    platform_id = "google_play"
    platform_name = "Google Play Store"
    platform_category = "app_store"
    extractor_factory = staticmethod(_make_google_play_extractor)
    supports_permitted_public = True
    supports_official_api = True
    official_api_implemented = False
    official_api_requires_key = True
    supports_third_party_provider = True
    supports_pagination = False
    limitations = (
        "Official Google Play Android Publisher API only supports app-owner OAuth/service account access via "
        "GOOGLE_PLAY_SERVICE_ACCOUNT_FILE and is not implemented for arbitrary public apps; permitted public listing extraction is limited."
    )
