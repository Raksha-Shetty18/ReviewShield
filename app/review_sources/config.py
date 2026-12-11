import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from dotenv import load_dotenv as _dotenv_load_dotenv
    DOTENV_AVAILABLE = True
except ImportError:
    _dotenv_load_dotenv = None
    DOTENV_AVAILABLE = False


BASE_DIR = Path(__file__).resolve().parent.parent.parent
ENV_FILE_PATH = BASE_DIR / ".env"
ENV_EXAMPLE_PATH = BASE_DIR / ".env.example"

# Credential specifications per platform/service.
# Variable names only — never store or expose secret values here.
PLATFORM_CREDENTIAL_SPECS: Dict[str, Dict[str, Any]] = {
    "gemini": {
        "name": "Google Gemini AI",
        "mode": "api_required",
        "required_env_vars": ("GEMINI_API_KEY",),
        "optional_env_vars": (),
        "file_env_vars": (),
        "notes": "Optional AI explanation and intelligence layer; ML models work without it.",
    },
    "google_play": {
        "name": "Google Play Store",
        "mode": "public_or_optional_api",
        "required_env_vars": (),
        "optional_env_vars": ("GOOGLE_PLAY_SERVICE_ACCOUNT_FILE", "REVIEW_PROVIDER_API_KEY"),
        "file_env_vars": ("GOOGLE_PLAY_SERVICE_ACCOUNT_FILE",),
        "notes": "Official Android Publisher API requires app-owner service account JSON; public listing fallback is limited.",
    },
    "apple_app_store": {
        "name": "Apple App Store",
        "mode": "public_api",
        "required_env_vars": (),
        "optional_env_vars": ("APPLE_ISSUER_ID", "APPLE_KEY_ID", "APPLE_PRIVATE_KEY", "REVIEW_PROVIDER_API_KEY"),
        "file_env_vars": (),
        "notes": "Public iTunes RSS customer reviews JSON feed needs no key; App Store Connect API uses Issuer/Key/Private Key.",
    },
    "amazon": {
        "name": "Amazon",
        "mode": "public_or_optional_api",
        "required_env_vars": (),
        "optional_env_vars": ("AMAZON_CLIENT_ID", "AMAZON_CLIENT_SECRET", "REVIEW_PROVIDER_API_KEY"),
        "file_env_vars": (),
        "notes": "Permitted public product page parser; Amazon API credentials require authorized partner access.",
    },
    "flipkart": {
        "name": "Flipkart",
        "mode": "public_or_optional_api",
        "required_env_vars": (),
        "optional_env_vars": (
            "APIFY_API_TOKEN",
            "APIFY_FLIPKART_ACTOR_ID",
            "FLIPKART_AFFILIATE_ID",
            "FLIPKART_AFFILIATE_TOKEN",
            "REVIEW_PROVIDER_API_KEY",
            "FLIPKART_REVIEW_PROVIDER_URL",
        ),
        "file_env_vars": (),
        "notes": (
            "Flipkart Affiliate API exposes catalog metadata and aggregate ratings only, never customer review text. "
            "Supports direct Apify API integration (APIFY_API_TOKEN + Actor omkar-cloud/flipkart-reviews-scraper), "
            "custom authorized provider (REVIEW_PROVIDER_API_KEY + FLIPKART_REVIEW_PROVIDER_URL), "
            "permitted public product/short-link parser when accessible, or CSV/XLSX upload fallback."
        ),
    },
    "ebay": {
        "name": "eBay",
        "mode": "public_or_optional_api",
        "required_env_vars": (),
        "optional_env_vars": ("EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET", "REVIEW_PROVIDER_API_KEY"),
        "file_env_vars": (),
        "notes": "Permitted public page parser; eBay often enforces HTTP 403/anti-bot protection.",
    },
    "walmart": {
        "name": "Walmart",
        "mode": "public_or_optional_api",
        "required_env_vars": (),
        "optional_env_vars": ("WALMART_CLIENT_ID", "WALMART_CLIENT_SECRET", "REVIEW_PROVIDER_API_KEY"),
        "file_env_vars": (),
        "notes": "Permitted public page parser; Walmart API access requires partner approval.",
    },
    "target": {
        "name": "Target",
        "mode": "public_or_optional_api",
        "required_env_vars": (),
        "optional_env_vars": ("REVIEW_PROVIDER_API_KEY",),
        "file_env_vars": (),
        "notes": "Permitted public page parser; Target often loads reviews client-side.",
    },
    "bestbuy": {
        "name": "Best Buy",
        "mode": "public_or_optional_api",
        "required_env_vars": (),
        "optional_env_vars": ("REVIEW_PROVIDER_API_KEY",),
        "file_env_vars": (),
        "notes": "Permitted public page parser.",
    },
    "newegg": {
        "name": "Newegg",
        "mode": "public_or_optional_api",
        "required_env_vars": (),
        "optional_env_vars": ("REVIEW_PROVIDER_API_KEY",),
        "file_env_vars": (),
        "notes": "Permitted public page parser; no public consumer review API is offered.",
    },
    "aliexpress": {
        "name": "AliExpress",
        "mode": "public_or_optional_api",
        "required_env_vars": (),
        "optional_env_vars": ("REVIEW_PROVIDER_API_KEY",),
        "file_env_vars": (),
        "notes": "Permitted public page parser; no public consumer review API is offered.",
    },
    "etsy": {
        "name": "Etsy",
        "mode": "public_or_optional_api",
        "required_env_vars": (),
        "optional_env_vars": ("ETSY_API_KEY", "ETSY_SHARED_SECRET", "REVIEW_PROVIDER_API_KEY"),
        "file_env_vars": (),
        "notes": "Supports Official Etsy Open API v3 with x-api-key (ETSY_API_KEY as keystring:shared_secret, or paired with ETSY_SHARED_SECRET) or permitted public page fallback.",
    },
    "ajio": {
        "name": "AJIO",
        "mode": "upload_only",
        "required_env_vars": (),
        "optional_env_vars": (),
        "file_env_vars": (),
        "notes": (
            "Upload Only: AJIO offers no free public customer-review API and consumer Terms of Use prohibit "
            "automated scraping. Analyze authorized AJIO CSV/XLSX exports via the Upload workflow."
        ),
    },
    "myntra": {
        "name": "Myntra",
        "mode": "upload_only",
        "required_env_vars": (),
        "optional_env_vars": (),
        "file_env_vars": (),
        "notes": (
            "Upload Only: Myntra offers no free public customer-review API and Terms of Use restrict automated "
            "page scraping. Analyze authorized Myntra CSV/XLSX exports via the Upload workflow."
        ),
    },
    "mamaearth": {
        "name": "Mamaearth",
        "mode": "upload_only",
        "required_env_vars": (),
        "optional_env_vars": (),
        "file_env_vars": (),
        "notes": (
            "Upload Only: Mamaearth offers no free public customer-review API and Terms & Conditions restrict "
            "automated extraction tools. Analyze authorized Mamaearth CSV/XLSX exports via the Upload workflow."
        ),
    },
    "steam": {
        "name": "Steam",
        "mode": "public_api",
        "required_env_vars": (),
        "optional_env_vars": ("STEAM_API_KEY",),
        "file_env_vars": (),
        "notes": "Official Steamworks IUserReviewsService/GetAppReviews/v1 works publicly; STEAM_API_KEY is optional.",
    },
    "trustpilot": {
        "name": "Trustpilot",
        "mode": "api_required",
        "required_env_vars": ("TRUSTPILOT_API_KEY",),
        "optional_env_vars": ("REVIEW_PROVIDER_API_KEY",),
        "file_env_vars": (),
        "notes": (
            "Safe-Mode active: public HTML extraction, unverified automated ML scoring, and persistent SQLite "
            "storage are disabled. A single TRUSTPILOT_API_KEY alone does not authorize third-party review "
            "ingestion without verified Business/Data Solutions/Partner eligibility and Deletions API compliance. "
            "Manual CSV/XLSX upload fallback is available if you hold usage rights for the uploaded dataset."
        ),
    },
    "g2": {
        "name": "G2",
        "mode": "api_required",
        "required_env_vars": ("G2_API_TOKEN",),
        "optional_env_vars": ("REVIEW_PROVIDER_API_KEY",),
        "file_env_vars": (),
        "notes": (
            "Safe-Mode active: public G2 HTML/JSON-LD extraction, unverified automated ML classification, and "
            "SQLite storage are disabled. G2_API_TOKEN alone does not verify G2 Enterprise/partner eligibility or "
            "written permission for third-party ingestion or ML analysis under G2 Terms of Use. Manual CSV/XLSX "
            "upload fallback is available provided you hold appropriate rights for the uploaded dataset."
        ),
    },
    "yelp": {
        "name": "Yelp",
        "mode": "api_required",
        "required_env_vars": ("YELP_API_KEY",),
        "optional_env_vars": ("REVIEW_PROVIDER_API_KEY",),
        "file_env_vars": (),
        "notes": (
            "Requires YELP_API_KEY for Official Yelp Fusion/Places API v3 (returns at most 3 review excerpts per "
            "business with no pagination; public Yelp HTML scraping is disabled). Paid API access or YELP_API_KEY "
            "does NOT authorize automated ML fraud scoring or SQLite storage beyond transient excerpt access "
            "(24h cache rule & Display Requirements apply); ML inference and SQLite persistence are gated. "
            "Manual CSV/XLSX upload fallback is available if you hold usage rights for the uploaded dataset."
        ),
    },
    "google_maps": {
        "name": "Google Maps / Places",
        "mode": "api_required",
        "required_env_vars": ("GOOGLE_PLACES_API_KEY",),
        "optional_env_vars": ("REVIEW_PROVIDER_API_KEY",),
        "file_env_vars": (),
        "notes": (
            "Requesting the reviews field triggers the Places API (New) Place Details Enterprise + Atmosphere SKU. "
            "Google Cloud Billing must be enabled. Charges depend on current Google Maps Platform pricing. "
            "Returns at most 5 reviews with no pagination; ML scoring and persistent DB storage of Google reviews are policy-gated."
        ),
    },
    "wordpress": {
        "name": "WordPress.org Plugins",
        "mode": "public_api",
        "required_env_vars": (),
        "optional_env_vars": (),
        "file_env_vars": (),
        "notes": "Official WordPress.org Plugin Info v1.2 JSON API requires no credentials.",
    },
    "review_provider": {
        "name": "Authorized Review Provider",
        "mode": "api_required",
        "required_env_vars": ("REVIEW_PROVIDER_API_KEY",),
        "optional_env_vars": (),
        "file_env_vars": (),
        "notes": "Placeholder for an authorized third-party review-data provider.",
    },
}


def _parse_env_line(line: str) -> Optional[Tuple[str, str]]:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    if stripped.startswith("export "):
        stripped = stripped[len("export "):].strip()
    if "=" not in stripped:
        return None
    key, value = stripped.split("=", 1)
    key = key.strip()
    value = value.strip()
    if not key:
        return None
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1]
    return key, value


def load_environment(env_file: Optional[Path] = None, override: bool = False) -> Dict[str, Any]:
    """Safely load environment variables from .env without printing or returning secrets."""
    target = Path(env_file) if env_file is not None else ENV_FILE_PATH
    if not target.exists() or not target.is_file():
        return {
            "loaded": False,
            "dotenv_available": DOTENV_AVAILABLE,
            "env_file_exists": False,
            "variables_loaded_count": 0,
        }

    if DOTENV_AVAILABLE and _dotenv_load_dotenv is not None:
        loaded = bool(_dotenv_load_dotenv(dotenv_path=str(target), override=override))
        return {
            "loaded": loaded,
            "dotenv_available": True,
            "env_file_exists": True,
            "loader": "python-dotenv",
        }

    count = 0
    with open(target, "r", encoding="utf-8") as fh:
        for raw_line in fh:
            parsed = _parse_env_line(raw_line)
            if parsed is None:
                continue
            key, val = parsed
            if override or not (os.environ.get(key) or "").strip():
                os.environ[key] = val
                count += 1

    return {
        "loaded": True,
        "dotenv_available": False,
        "env_file_exists": True,
        "loader": "stdlib-fallback",
        "variables_loaded_count": count,
    }


def is_env_var_set(var_name: str) -> bool:
    """Return True iff the given environment variable is non-empty (never returns the value)."""
    return bool((os.environ.get(var_name) or "").strip())


def get_secret_value(var_name: str) -> str:
    """Internal backend helper to retrieve a secret value; never pass return value to UI/logs."""
    return (os.environ.get(var_name) or "").strip()


def _check_file_credential(var_name: str) -> Dict[str, Any]:
    raw_path = (os.environ.get(var_name) or "").strip()
    if not raw_path:
        return {"env_var": var_name, "is_set": False, "file_exists": False}
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = BASE_DIR / candidate
    return {
        "env_var": var_name,
        "is_set": True,
        "file_exists": candidate.exists() and candidate.is_file(),
    }


def check_credential_presence(
    required_vars: Sequence[str] = (),
    optional_vars: Sequence[str] = (),
    file_vars: Sequence[str] = (),
) -> Dict[str, Any]:
    """Safely check which credentials are present without exposing any secret values."""
    req_present = [v for v in required_vars if is_env_var_set(v)]
    req_missing = [v for v in required_vars if not is_env_var_set(v)]
    opt_present = [v for v in optional_vars if is_env_var_set(v)]
    opt_missing = [v for v in optional_vars if not is_env_var_set(v)]

    file_checks = [_check_file_credential(fv) for fv in file_vars]
    file_missing_on_disk = [
        fc["env_var"] for fc in file_checks if fc["is_set"] and not fc["file_exists"]
    ]

    all_required_set = len(req_missing) == 0 and all(
        fc["file_exists"] for fc in file_checks if fc["env_var"] in required_vars
    )

    return {
        "all_required_present": all_required_set,
        "required_present": req_present,
        "required_missing": req_missing,
        "optional_present": opt_present,
        "optional_missing": opt_missing,
        "file_checks": file_checks,
        "file_missing_on_disk": file_missing_on_disk,
    }


def check_platform_credentials(platform_id: str) -> Dict[str, Any]:
    """Return a safe, secret-free credential readiness summary for a platform or service."""
    key = (platform_id or "").strip().lower()
    aliases = {
        "google_places": "google_maps",
        "wordpress_plugins": "wordpress",
    }
    key = aliases.get(key, key)

    spec = PLATFORM_CREDENTIAL_SPECS.get(key)
    if not spec:
        return {
            "platform_id": platform_id,
            "known": False,
            "mode": "unknown",
            "configured": False,
            "has_official_api_credentials": False,
            "has_provider_api_key": is_env_var_set("REVIEW_PROVIDER_API_KEY"),
            "required_env_vars": [],
            "optional_env_vars": [],
            "configured_env_vars": [],
            "missing_env_vars": [],
            "file_checks": [],
            "summary": f"No credential specification registered for '{platform_id}'.",
        }

    req_vars = tuple(spec["required_env_vars"])
    opt_vars = tuple(spec["optional_env_vars"])
    file_vars = tuple(spec["file_env_vars"])

    presence = check_credential_presence(
        required_vars=req_vars,
        optional_vars=opt_vars,
        file_vars=file_vars,
    )

    mode = spec["mode"]
    third_party_provider_vars = {
        "REVIEW_PROVIDER_API_KEY",
        "FLIPKART_REVIEW_PROVIDER_URL",
        "APIFY_API_TOKEN",
        "APIFY_FLIPKART_ACTOR_ID",
    }
    non_provider_opt_present = [
        v for v in presence["optional_present"] if v not in third_party_provider_vars
    ]
    has_provider_key = is_env_var_set("REVIEW_PROVIDER_API_KEY") or (
        key == "flipkart" and is_env_var_set("APIFY_API_TOKEN")
    )

    if mode == "upload_only":
        configured = False
        has_official = False
    elif mode == "api_required":
        configured = presence["all_required_present"]
        has_official = configured
    elif mode == "public_api":
        configured = True
        has_official = True
    else:
        configured = True
        has_official = len(non_provider_opt_present) > 0 and not any(
            v in presence["file_missing_on_disk"] for v in non_provider_opt_present
        )

    if mode == "upload_only":
        summary = spec["notes"]
    elif mode == "api_required" and not configured:
        summary = (
            f"Not configured: missing {', '.join(presence['required_missing'])}."
            if presence["required_missing"]
            else "Not configured: credential file not found on disk."
        )
    elif mode == "api_required" and configured:
        summary = f"Configured via {', '.join(presence['required_present'])}."
    elif has_official:
        summary = f"Configured with API credentials ({', '.join(non_provider_opt_present)})."
    elif key == "flipkart" and is_env_var_set("APIFY_API_TOKEN"):
        summary = "Configured with Apify API provider token (APIFY_API_TOKEN)."
    elif mode == "public_api":
        summary = "Ready (public unauthenticated official endpoint)."
    else:
        summary = "Permitted public-page mode active (no API credentials configured)."

    return {
        "platform_id": key,
        "name": spec["name"],
        "known": True,
        "mode": mode,
        "configured": configured,
        "has_official_api_credentials": has_official,
        "has_provider_api_key": has_provider_key,
        "required_env_vars": list(req_vars),
        "optional_env_vars": list(opt_vars),
        "configured_env_vars": presence["required_present"] + presence["optional_present"],
        "missing_env_vars": presence["required_missing"] + presence["optional_missing"],
        "file_checks": presence["file_checks"],
        "file_missing_on_disk": presence["file_missing_on_disk"],
        "notes": spec["notes"],
        "summary": summary,
    }


def get_all_credential_statuses() -> Dict[str, Dict[str, Any]]:
    """Return safe credential status summaries for all registered platforms/services."""
    return {pid: check_platform_credentials(pid) for pid in PLATFORM_CREDENTIAL_SPECS}


# Load .env safely on module import without overriding already-set process environment variables.
load_environment(override=False)
