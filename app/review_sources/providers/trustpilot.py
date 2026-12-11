from typing import Optional

from app.review_sources.providers._adapter import LegacyExtractorConnector


def _make_trustpilot_extractor():
    from app.extractors.business_software import TrustpilotReviewExtractor

    return TrustpilotReviewExtractor()


class TrustpilotConnector(LegacyExtractorConnector):
    platform_id = "trustpilot"
    platform_name = "Trustpilot"
    platform_category = "business"
    extractor_factory = staticmethod(_make_trustpilot_extractor)
    supports_permitted_public = False
    supports_official_api = True
    official_api_implemented = True
    official_api_requires_key = True
    supports_third_party_provider = True
    supports_pagination = False
    limitations = (
        "Safe-Mode active: Trustpilot public HTML extraction, automated ML classification, and SQLite "
        "persistence are disabled until Business/Data Solutions/Partner eligibility and Deletions API compliance "
        "are verified. TRUSTPILOT_API_KEY alone does not authorize third-party review ingestion. "
        "Manual CSV/XLSX upload fallback is available for datasets you are authorized to analyze."
    )

    def extract_identifier(self, url: str) -> Optional[str]:
        extractor = self._get_extractor()
        return extractor.extract_business_domain(url)
