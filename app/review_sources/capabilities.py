from enum import Enum
from typing import Any, Dict, List


class IntegrationStatus(str, Enum):
    API_AVAILABLE = "API_AVAILABLE"
    AUTHORIZED_URL_EXTRACTION = "AUTHORIZED_URL_EXTRACTION"
    UPLOAD_ONLY = "UPLOAD_ONLY"
    NOT_AVAILABLE = "NOT_AVAILABLE"


INTEGRATION_STATUS_LABELS: Dict[str, str] = {
    IntegrationStatus.API_AVAILABLE.value: "API Available",
    IntegrationStatus.AUTHORIZED_URL_EXTRACTION.value: "URL Analysis Available",
    IntegrationStatus.UPLOAD_ONLY.value: "Upload Only",
    IntegrationStatus.NOT_AVAILABLE.value: "Coming Soon",
}


PLATFORM_CAPABILITY_OVERRIDES: Dict[str, Dict[str, Any]] = {
    "steam": {
        "integration_status": IntegrationStatus.API_AVAILABLE.value,
        "supports_url_extraction": True,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Official Public Steamworks Review API (free, no key required).",
        "short_description": "Official public game review stream with cursor pagination.",
    },
    "apple_app_store": {
        "integration_status": IntegrationStatus.API_AVAILABLE.value,
        "supports_url_extraction": True,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Official Public iTunes RSS Review Feed (free, up to 10 pages per storefront).",
        "short_description": "Public iOS/macOS app review JSON feed by storefront.",
    },
    "wordpress": {
        "integration_status": IntegrationStatus.API_AVAILABLE.value,
        "supports_url_extraction": True,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Official Public WordPress.org Plugin Info v1.2 API + public review pages.",
        "short_description": "Unauthenticated WordPress.org plugin review retrieval.",
    },
    "etsy": {
        "integration_status": IntegrationStatus.API_AVAILABLE.value,
        "supports_url_extraction": True,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Official Etsy Open API v3 (x-api-key) with permitted public fallback.",
        "short_description": "Marketplace handmade/craft listing & shop review retrieval.",
    },
    "google_maps": {
        "integration_status": IntegrationStatus.API_AVAILABLE.value,
        "supports_url_extraction": True,
        "supports_csv_upload": True,
        "policy_gated": True,
        "access_summary": "Official Places API (New) transient attributed display only (max 5 reviews; ML & DB storage policy-gated).",
        "short_description": "Attributed Place Details display (ML scoring disabled by policy).",
    },
    "flipkart": {
        "integration_status": IntegrationStatus.AUTHORIZED_URL_EXTRACTION.value,
        "supports_url_extraction": True,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Direct Apify Actor / authorized provider or permitted Flipkart URL & dl.flipkart.com short-link resolver + CSV/XLSX.",
        "short_description": "Supports product URLs, short links, and CSV/XLSX exports.",
    },
    "amazon": {
        "integration_status": IntegrationStatus.AUTHORIZED_URL_EXTRACTION.value,
        "supports_url_extraction": True,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Permitted public product parser (CAPTCHA/login dependent) + CSV/XLSX fallback.",
        "short_description": "Global marketplace ASIN extraction or CSV/XLSX upload.",
    },
    "ebay": {
        "integration_status": IntegrationStatus.AUTHORIZED_URL_EXTRACTION.value,
        "supports_url_extraction": True,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Permitted public listing parser (often HTTP 403 restricted) + CSV/XLSX fallback.",
        "short_description": "Item ID extraction or CSV/XLSX fallback upload.",
    },
    "walmart": {
        "integration_status": IntegrationStatus.AUTHORIZED_URL_EXTRACTION.value,
        "supports_url_extraction": True,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Permitted public page parser (anti-bot/CAPTCHA dependent) + CSV/XLSX fallback.",
        "short_description": "Product URL parsing or CSV/XLSX review upload.",
    },
    "target": {
        "integration_status": IntegrationStatus.AUTHORIZED_URL_EXTRACTION.value,
        "supports_url_extraction": True,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Permitted public parser (client hydration may limit review count) + CSV/XLSX fallback.",
        "short_description": "TCIN product identifier validation & public review lookup.",
    },
    "bestbuy": {
        "integration_status": IntegrationStatus.AUTHORIZED_URL_EXTRACTION.value,
        "supports_url_extraction": True,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Permitted public JSON-LD/HTML parser + CSV/XLSX fallback.",
        "short_description": "SKU page parsing and CSV/XLSX review analysis.",
    },
    "newegg": {
        "integration_status": IntegrationStatus.AUTHORIZED_URL_EXTRACTION.value,
        "supports_url_extraction": True,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Permitted public JSON-LD/HTML parser + CSV/XLSX fallback.",
        "short_description": "Electronics catalog page extraction & CSV upload.",
    },
    "aliexpress": {
        "integration_status": IntegrationStatus.AUTHORIZED_URL_EXTRACTION.value,
        "supports_url_extraction": True,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Permitted public parser (login/anti-bot dependent) + CSV/XLSX fallback.",
        "short_description": "Cross-border item parsing & CSV/XLSX review upload.",
    },
    "google_play": {
        "integration_status": IntegrationStatus.AUTHORIZED_URL_EXTRACTION.value,
        "supports_url_extraction": True,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Permitted public Play Store page parser + CSV/XLSX fallback.",
        "short_description": "Android package review analysis via URL or CSV.",
    },
    "ajio": {
        "integration_status": IntegrationStatus.UPLOAD_ONLY.value,
        "supports_url_extraction": False,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Upload Only — AJIO provides no free public review API and prohibits automated scraping.",
        "short_description": "Analyze authorized AJIO review CSV/XLSX files with full ML & PDF reports.",
    },
    "myntra": {
        "integration_status": IntegrationStatus.UPLOAD_ONLY.value,
        "supports_url_extraction": False,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Upload Only — Myntra provides no free public review API and restricts automated scraping.",
        "short_description": "Analyze authorized Myntra review CSV/XLSX files with missing metadata safety.",
    },
    "mamaearth": {
        "integration_status": IntegrationStatus.UPLOAD_ONLY.value,
        "supports_url_extraction": False,
        "supports_csv_upload": True,
        "policy_gated": False,
        "access_summary": "Upload Only — Mamaearth provides no free public review API and restricts extraction tools.",
        "short_description": "Analyze Mamaearth product CSV/XLSX exports with product metadata.",
    },
    "trustpilot": {
        "integration_status": IntegrationStatus.UPLOAD_ONLY.value,
        "supports_url_extraction": False,
        "supports_csv_upload": True,
        "policy_gated": True,
        "access_summary": "Safe-Mode Active (Upload Only) — public HTML & unverified ML ingestion disabled; authorized CSV/XLSX supported.",
        "short_description": "Policy-gated Safe-Mode; supports authorized CSV/XLSX uploads.",
    },
    "g2": {
        "integration_status": IntegrationStatus.UPLOAD_ONLY.value,
        "supports_url_extraction": False,
        "supports_csv_upload": True,
        "policy_gated": True,
        "access_summary": "Safe-Mode Active (Upload Only) — public G2 extraction & unverified ML gated; authorized CSV/XLSX supported.",
        "short_description": "Policy-gated Safe-Mode; supports authorized CSV/XLSX exports.",
    },
    "yelp": {
        "integration_status": IntegrationStatus.UPLOAD_ONLY.value,
        "supports_url_extraction": False,
        "supports_csv_upload": True,
        "policy_gated": True,
        "access_summary": "ML & Storage Gated (Upload Only for ML) — API returns <=3 transient excerpts; authorized CSV/XLSX supported.",
        "short_description": "Excerpt-only API / gated ML; supports authorized CSV/XLSX.",
    },
}


def get_platform_capability(platform_id: str, connector: Any = None) -> Dict[str, Any]:
    key = (platform_id or "").strip().lower()
    aliases = {
        "google_places": "google_maps",
        "wordpress_plugins": "wordpress",
    }
    key = aliases.get(key, key)
    override = PLATFORM_CAPABILITY_OVERRIDES.get(key, {})

    int_status = override.get("integration_status")
    if not int_status and connector is not None:
        int_status = getattr(connector, "integration_status", None)
    if not int_status:
        int_status = IntegrationStatus.NOT_AVAILABLE.value

    status_label = INTEGRATION_STATUS_LABELS.get(int_status, "Coming Soon")
    supports_url = bool(
        override.get(
            "supports_url_extraction",
            int_status in (IntegrationStatus.API_AVAILABLE.value, IntegrationStatus.AUTHORIZED_URL_EXTRACTION.value),
        )
    )
    supports_csv = bool(override.get("supports_csv_upload", True))

    return {
        "platform_id": key,
        "platform_name": getattr(connector, "platform_name", "") or key.title(),
        "platform_category": getattr(connector, "platform_category", "") or "shopping",
        "integration_status": int_status,
        "status_label": status_label,
        "supports_url_extraction": supports_url,
        "supports_csv_upload": supports_csv,
        "policy_gated": bool(override.get("policy_gated", False)),
        "access_summary": override.get("access_summary") or getattr(connector, "limitations", "") or "",
        "short_description": override.get("short_description") or "",
    }


def build_capability_registry(registry: Any) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for connector in registry.list_connectors():
        cap = get_platform_capability(connector.platform_id, connector)
        status_info = connector.get_status()
        items.append(
            {
                **cap,
                "connector_status": status_info.get("status", "UNSUPPORTED"),
                "configured": bool(status_info.get("configured", False)),
                "limitations": (status_info.get("capabilities") or {}).get("limitations", ""),
                "explanation": status_info.get("explanation", ""),
            }
        )
    return items
