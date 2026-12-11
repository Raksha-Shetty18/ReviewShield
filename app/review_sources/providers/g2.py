from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_g2_extractor():
    from app.extractors.business_software import G2ReviewExtractor

    return G2ReviewExtractor()


class G2Connector(LegacyExtractorConnector):
    platform_id = "g2"
    platform_name = "G2"
    platform_category = "app_store"
    extractor_factory = staticmethod(_make_g2_extractor)
    supports_permitted_public = False
    supports_official_api = True
    official_api_implemented = True
    official_api_requires_key = True
    supports_third_party_provider = True
    supports_pagination = False
    limitations = (
        "Safe-Mode active: public G2 HTML/JSON-LD extraction, automated ML classification, and SQLite "
        "persistence are disabled until approved G2 eligibility and written data-use permission are established. "
        "A G2_API_TOKEN alone does not authorize third-party review ingestion or ML analysis under G2 Terms of Use. "
        "Manual CSV/XLSX upload fallback is available if you hold appropriate rights to analyze that dataset."
    )
