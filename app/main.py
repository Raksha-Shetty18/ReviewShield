import os
import json
import io
import pandas as pd
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, Dict, Any, List

from app.database import (
    init_db, log_analysis, log_bulk_analyses, get_dashboard_stats,
    get_prediction_by_id, get_prediction_history, generate_prediction_id, generate_batch_id
)
from app.report_generator import build_pdf_report
from app.inference import InferenceEngine
from app.amazon_reviews import fetch_and_extract_amazon_reviews, AmazonReviewExtractionError
from app.extractors import (
    SUPPORTED_PLATFORM_NAMES,
    SUPPORTED_PLATFORMS,
    PlatformExtractionError,
    PlatformReviewsUnavailableError,
    extract_product_reviews_from_url,
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
STATIC_DIR = os.path.join(BASE_DIR, "static")

app = FastAPI(title="ReviewShield", description="AI-Powered Fake Review Intelligence System", version="2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize database
init_db()

# Lazy inference engine loading
inference_engine = None

def get_engine():
    global inference_engine
    if inference_engine is None:
        inference_engine = InferenceEngine.get_instance()
    return inference_engine


# Safe universal review-source registry and manager initialization
review_source_registry = None
review_source_manager = None
review_source_init_error: Optional[str] = None


def _init_review_sources_safely() -> None:
    global review_source_registry, review_source_manager, review_source_init_error
    try:
        from app.review_sources.manager import ReviewSourceManager
        from app.review_sources.registry import ReviewSourceRegistry

        review_source_registry = ReviewSourceRegistry()
        review_source_manager = ReviewSourceManager(review_source_registry)
        review_source_init_error = None
    except Exception as exc:
        review_source_registry = None
        review_source_manager = None
        review_source_init_error = str(exc)


_init_review_sources_safely()


def get_review_source_manager():
    if review_source_manager is None and review_source_init_error is None:
        _init_review_sources_safely()
    if review_source_manager is None:
        raise HTTPException(
            status_code=503,
            detail="Review source manager failed to initialize safely. Existing analysis endpoints remain available.",
        )
    return review_source_manager

# Request schema for single review
class SingleReviewRequest(BaseModel):
    review_title: Optional[str] = ""
    review_text: str
    rating: Optional[float] = 5.0
    review_date: Optional[str] = None
    reviewer_id: Optional[str] = None
    product_id: Optional[str] = None
    include_all_models: Optional[bool] = False
    include_bert: Optional[bool] = False
    include_deberta: Optional[bool] = False


class AmazonUrlRequest(BaseModel):
    url: str


class ProductUrlRequest(BaseModel):
    url: str


class ReviewSourceCheckRequest(BaseModel):
    platform_id: str


class ReviewSourceValidateUrlRequest(BaseModel):
    url: str


class ReviewSourceFetchRequest(BaseModel):
    url: str
    limit: Optional[int] = None
    max_pages: Optional[int] = 1
    analyze: Optional[bool] = False


def _supported_access_methods_for_status(status_info: Dict[str, Any]) -> List[str]:
    caps = status_info.get("capabilities") or {}
    methods: List[str] = []
    if caps.get("supports_official_api") or caps.get("official_api_implemented"):
        methods.append("official_api")
    if caps.get("supports_permitted_public"):
        methods.append("permitted_public")
    if caps.get("supports_third_party_provider"):
        methods.append("third_party_provider")
    return methods


def _format_review_source_entry(status_info: Dict[str, Any]) -> Dict[str, Any]:
    from app.review_sources.base import sanitize_dict
    from app.review_sources.capabilities import get_platform_capability

    caps = dict(status_info.get("capabilities") or {})
    connector_status = status_info.get("status", "UNSUPPORTED")
    display_name = status_info.get("platform_name") or status_info.get("platform_id") or ""
    cap_meta = get_platform_capability(str(status_info.get("platform_id") or ""))
    integration_status = caps.get("integration_status") or status_info.get("integration_status") or cap_meta["integration_status"]
    status_label = caps.get("status_label") or status_info.get("status_label") or cap_meta["status_label"]
    supports_url_extraction = bool(
        caps.get("supports_url_extraction", status_info.get("supports_url_extraction", cap_meta["supports_url_extraction"]))
    )
    supports_csv_upload = bool(
        caps.get("supports_csv_upload", status_info.get("supports_csv_upload", cap_meta["supports_csv_upload"]))
    )
    return sanitize_dict(
        {
            "platform_id": status_info.get("platform_id"),
            "display_name": display_name,
            "platform_name": display_name,
            "platform_category": status_info.get("platform_category", ""),
            "connector_status": connector_status,
            "status": connector_status,
            "configured": bool(status_info.get("configured", False)),
            "mode": status_info.get("mode", "unknown"),
            "integration_status": integration_status,
            "status_label": status_label,
            "supports_url_extraction": supports_url_extraction,
            "supports_csv_upload": supports_csv_upload,
            "policy_gated": bool(caps.get("policy_gated", cap_meta["policy_gated"])),
            "access_summary": cap_meta.get("access_summary") or "",
            "short_description": cap_meta.get("short_description") or "",
            "supported_access_methods": _supported_access_methods_for_status(status_info),
            "selected_access_method": status_info.get("selected_access_method"),
            "official_api_implemented": bool(caps.get("official_api_implemented", False)),
            "supports_pagination": bool(caps.get("supports_pagination", False)),
            "capabilities": caps,
            "limitations": caps.get("limitations", ""),
            "explanation": status_info.get("explanation", ""),
            "required_env_vars": status_info.get("required_env_vars", []),
            "optional_env_vars": status_info.get("optional_env_vars", []),
            "configured_env_vars": status_info.get("configured_env_vars", []),
            "missing_env_vars": status_info.get("missing_env_vars", []),
        }
    )


def _http_status_for_connector_status(status_value: str, fallback: Optional[int] = None) -> int:
    mapping = {
        "SUCCESS": 200,
        "PARTIAL_SUCCESS": 200,
        "CONFIGURED": 200,
        "NOT_CONFIGURED": 503,
        "AUTHENTICATION_FAILED": 401,
        "ACCESS_RESTRICTED": 403,
        "CAPTCHA_REQUIRED": 403,
        "RATE_LIMITED": 429,
        "NETWORK_TIMEOUT": 504,
        "UNSUPPORTED": 400,
    }
    if status_value in mapping:
        return mapping[status_value]
    if fallback in (400, 401, 403, 404, 429, 500, 502, 503, 504):
        return fallback
    return 400

@app.get("/api/health")
def health_check():
    return {"status": "ok", "app": "ReviewShield", "version": "2.0"}

@app.get("/api/supported-platforms")
def get_supported_platforms():
    return {"platforms": SUPPORTED_PLATFORMS}


@app.get("/api/platforms/capabilities")
def get_platform_capabilities_registry():
    from app.review_sources.capabilities import IntegrationStatus, build_capability_registry

    if review_source_registry is not None:
        platforms = build_capability_registry(review_source_registry)
    else:
        platforms = list(SUPPORTED_PLATFORMS)

    counts = {st.value: 0 for st in IntegrationStatus}
    for item in platforms:
        key = item.get("integration_status") or IntegrationStatus.NOT_AVAILABLE.value
        counts[key] = counts.get(key, 0) + 1

    return {
        "total_platforms": len(platforms),
        "status_counts": counts,
        "platforms": platforms,
        "csv_fallback_available": True,
    }


@app.get("/api/review-sources")
def list_review_sources():
    manager = get_review_source_manager()
    statuses = manager.list_connector_statuses()
    formatted = [_format_review_source_entry(s) for s in statuses]
    return {
        "total_platforms": len(formatted),
        "platforms": formatted,
        "csv_fallback_available": True,
    }


@app.post("/api/review-sources/check")
def check_review_source_status(req: ReviewSourceCheckRequest):
    from app.review_sources.base import sanitize_dict

    platform_id = (req.platform_id or "").strip()
    if not platform_id:
        raise HTTPException(status_code=400, detail="platform_id is required.")

    manager = get_review_source_manager()
    status_info = manager.test_connector_connection(platform_id)
    connector_status = status_info.get("status", "UNSUPPORTED")

    if connector_status == "UNSUPPORTED":
        payload = sanitize_dict(
            {
                "platform_id": platform_id,
                "display_name": platform_id,
                "connector_status": "UNSUPPORTED",
                "status": "UNSUPPORTED",
                "configured": False,
                "live_connection_verified": False,
                "connection_tested": False,
                "explanation": status_info.get("explanation", "Platform is not supported."),
                "supported_access_methods": [],
                "limitations": "",
                "csv_fallback_available": True,
            }
        )
        return JSONResponse(status_code=404, content=payload)

    entry = _format_review_source_entry(status_info)
    entry["live_connection_verified"] = False
    entry["connection_tested"] = False
    entry["status_note"] = (
        "Configuration readiness check only; live external platform connectivity was not probed."
    )
    entry["csv_fallback_available"] = True
    return sanitize_dict(entry)


@app.post("/api/review-sources/validate-url")
def validate_review_source_url(req: ReviewSourceValidateUrlRequest):
    from app.review_sources.base import sanitize_dict

    manager = get_review_source_manager()
    validation = manager.validate_url(req.url)
    valid = bool(validation.get("valid", False))
    status_val = validation.get("status") or ("CONFIGURED" if valid else "UNSUPPORTED")
    reason = validation.get("reason")
    platform_id = validation.get("platform_id")
    display_name = validation.get("platform_name") or platform_id

    return sanitize_dict(
        {
            "valid": valid,
            "status": status_val,
            "platform_id": platform_id,
            "display_name": display_name,
            "platform_name": display_name,
            "platform_category": validation.get("platform_category"),
            "identifier": validation.get("identifier"),
            "identifier_valid": bool(
                valid and (validation.get("identifier") or validation.get("requires_redirect_resolution"))
            ),
            "requires_redirect_resolution": bool(validation.get("requires_redirect_resolution", False)),
            "error": reason,
            "validation_errors": [reason] if reason else [],
            "csv_fallback_available": True,
        }
    )


_GOOGLE_PLACES_POLICY_LIMITATION = (
    "Automated ML review classification and database persistence of Google Maps reviews are disabled to "
    "comply with Google Maps Platform Terms of Service restrictions against storing/caching review content "
    "and creating derived analyses/datasets without explicit Google permission. Reviews are displayed "
    "transiently with Google Maps attribution only; only exempt Place IDs may be retained."
)


def _is_google_places_platform(platform_id: Optional[str]) -> bool:
    return (platform_id or "").strip().lower() in ("google_places", "google_maps")


_TRUSTPILOT_POLICY_LIMITATION = (
    "Trustpilot Safe-Mode is active: public HTML extraction, automated ML classification, and persistent SQLite "
    "storage of Trustpilot reviews are disabled until Trustpilot Business/Data Solutions/Partner eligibility and "
    "Deletions API synchronization are verified. Providing TRUSTPILOT_API_KEY alone does not authorize third-party "
    "review ingestion. Manual CSV/XLSX upload remains available as a fallback, provided you hold usage rights for "
    "the uploaded dataset."
)


_G2_POLICY_LIMITATION = (
    "G2 Safe-Mode is active: public G2 HTML/JSON-LD extraction, automated ML classification, and persistent "
    "SQLite storage of G2 reviews are disabled until approved G2 API eligibility and written data-use permission "
    "under G2 Terms of Use are verified. Providing G2_API_TOKEN alone does not authorize third-party review "
    "ingestion or ML analysis. Manual CSV/XLSX upload remains available provided you hold appropriate rights to "
    "upload and analyze those G2 review exports."
)


_YELP_POLICY_LIMITATION = (
    "Yelp ML analysis & SQLite persistence are gated: public HTML extraction is disabled, Yelp Fusion/Places API "
    "returns at most 3 truncated review excerpts with no pagination, and neither YELP_API_KEY nor paid API access "
    "grants permission for automated ML fraud classification or permanent storage (Yelp 24-hour caching & Display "
    "Requirements apply). Manual CSV/XLSX upload remains available provided you hold appropriate rights for the dataset."
)


def _is_trustpilot_platform(platform_id: Optional[str]) -> bool:
    return (platform_id or "").strip().lower() == "trustpilot"


def _is_g2_platform(platform_id: Optional[str]) -> bool:
    return (platform_id or "").strip().lower() == "g2"


def _is_yelp_platform(platform_id: Optional[str]) -> bool:
    return (platform_id or "").strip().lower() == "yelp"


def _safe_mode_access_mode_for_error(error_code: Optional[str], restriction_type: Optional[str], has_key: bool) -> str:
    ec = (error_code or "").lower()
    rt = (restriction_type or "").lower()
    if ec == "api_credential_missing" or not has_key:
        return "NOT_CONFIGURED"
    if rt == "authentication_required":
        return "AUTHENTICATION_REQUIRED"
    return "ACCESS_RESTRICTED"


@app.post("/api/review-sources/fetch")
def fetch_reviews_via_universal_manager(req: ReviewSourceFetchRequest):
    from app.review_sources.base import sanitize_dict

    if req.limit is not None and req.limit <= 0:
        raise HTTPException(status_code=400, detail="limit must be a positive integer.")

    max_pages = req.max_pages if (req.max_pages is not None and req.max_pages >= 1) else 1
    effective_limit = min(req.limit, 1000) if req.limit is not None else None
    manager = get_review_source_manager()
    result = manager.fetch_and_normalize(req.url, max_pages=max_pages, review_limit=effective_limit)

    stats = dict(result.get("extraction_stats") or {})
    reviews = list(result.get("reviews") or [])
    ml_records = list(result.get("ml_records") or [])
    limitations = list(stats.get("limitations") or [])
    is_google_places = _is_google_places_platform(result.get("platform_id"))
    is_trustpilot = _is_trustpilot_platform(result.get("platform_id"))
    is_g2 = _is_g2_platform(result.get("platform_id"))
    is_yelp = _is_yelp_platform(result.get("platform_id"))

    if req.limit is not None:
        if req.limit > 1000:
            limitations.append("Requested review limit capped at 1000 reviews.")
        if len(reviews) > effective_limit:
            reviews = reviews[:effective_limit]
            ml_records = ml_records[:effective_limit]
            limitations.append(f"Returned reviews limited to {effective_limit} via request limit.")

    status_value = result.get("status") or "CONNECTION_FAILED"
    success = bool(result.get("success", False))

    ml_analysis_gated = False
    ml_gating_reason: Optional[str] = None
    analysis_payload = None
    if is_google_places:
        ml_analysis_gated = True
        ml_gating_reason = _GOOGLE_PLACES_POLICY_LIMITATION
        if _GOOGLE_PLACES_POLICY_LIMITATION not in limitations:
            limitations.append(_GOOGLE_PLACES_POLICY_LIMITATION)
    elif is_trustpilot:
        ml_analysis_gated = True
        ml_gating_reason = _TRUSTPILOT_POLICY_LIMITATION
        if _TRUSTPILOT_POLICY_LIMITATION not in limitations:
            limitations.append(_TRUSTPILOT_POLICY_LIMITATION)
    elif is_g2:
        ml_analysis_gated = True
        ml_gating_reason = _G2_POLICY_LIMITATION
        if _G2_POLICY_LIMITATION not in limitations:
            limitations.append(_G2_POLICY_LIMITATION)
    elif is_yelp:
        ml_analysis_gated = True
        ml_gating_reason = _YELP_POLICY_LIMITATION
        if _YELP_POLICY_LIMITATION not in limitations:
            limitations.append(_YELP_POLICY_LIMITATION)
    elif req.analyze and success and len(ml_records) > 0:
        df = pd.DataFrame(ml_records)
        resolved_mapping = {
            "review_title": "review_title",
            "review_text": "review_text",
            "rating": "rating",
            "review_date": "review_date",
            "reviewer_id": "reviewer_id",
            "product_id": "product_id",
        }
        engine = get_engine()
        analysis_payload = engine.predict_bulk(df, resolved_mapping)

    response_dict: Dict[str, Any] = {
        "success": success,
        "status": status_value,
        "explanation": result.get("explanation", ""),
        "error": result.get("error"),
        "outcome": result.get("outcome"),
        "diagnostics": result.get("diagnostics"),
        "platform_id": result.get("platform_id"),
        "platform_name": result.get("platform_name"),
        "display_name": result.get("platform_name") or result.get("platform_id"),
        "platform_category": result.get("platform_category"),
        "identifier": result.get("identifier"),
        "source_url": result.get("source_url") or req.url,
        "access_mode": result.get("access_mode"),
        "product": result.get("product"),
        "google_places_attribution": result.get("google_places_attribution"),
        "ml_analysis_gated": ml_analysis_gated,
        "ml_gating_reason": ml_gating_reason,
        "persisted_to_db": False,
        "stored_identifiers": [result.get("identifier")] if (is_google_places and result.get("identifier")) else [],
        "reviews": reviews,
        "review_count": len(reviews),
        "raw_retrieved_count": stats.get("raw_retrieved_count", 0),
        "normalized_count": stats.get("normalized_count", 0),
        "duplicate_count": stats.get("duplicates_removed", 0),
        "malformed_skipped": stats.get("malformed_skipped", 0),
        "missing_fields": stats.get("missing_metadata", {}),
        "limitations": limitations,
        "extraction_stats": {**stats, "limitations": limitations},
        "csv_fallback_available": True,
        "csv_fallback_recommended": bool(result.get("csv_fallback_recommended", not success or len(reviews) == 0)),
        "analysis": analysis_payload,
    }
    if is_trustpilot:
        response_dict["trustpilot_access_mode"] = (
            "NOT_CONFIGURED"
            if status_value == "NOT_CONFIGURED"
            else ("AUTHENTICATION_REQUIRED" if status_value == "AUTHENTICATION_FAILED" else "ACCESS_RESTRICTED")
        )
    if is_g2:
        response_dict["g2_access_mode"] = (
            "NOT_CONFIGURED"
            if status_value == "NOT_CONFIGURED"
            else ("AUTHENTICATION_REQUIRED" if status_value == "AUTHENTICATION_FAILED" else "ACCESS_RESTRICTED")
        )
    if is_yelp:
        response_dict["yelp_access_mode"] = (
            "NOT_CONFIGURED"
            if status_value == "NOT_CONFIGURED"
            else (
                "AUTHENTICATION_REQUIRED"
                if status_value == "AUTHENTICATION_FAILED"
                else ("ACCESS_RESTRICTED" if status_value == "ACCESS_RESTRICTED" else "OFFICIAL_API_GATED")
            )
        )
    response_payload = sanitize_dict(response_dict)

    if not success:
        http_code = _http_status_for_connector_status(status_value, result.get("http_status"))
        return JSONResponse(status_code=http_code, content=response_payload)

    return response_payload


@app.get("/api/dashboard/stats")
def dashboard_stats():
    stats = get_dashboard_stats()
    return stats

@app.get("/api/history")
def prediction_history(
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
    category: Optional[str] = None,
    search: Optional[str] = None
):
    """Retrieves paginated audit history from the persistent SQLite database."""
    history_data = get_prediction_history(limit=limit, offset=offset, category=category, search=search)
    return history_data

@app.get("/api/prediction/{pred_id}")
def get_prediction_details(pred_id: str):
    """Retrieves full prediction details and explainability payload for a single review."""
    record = get_prediction_by_id(pred_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Prediction record '{pred_id}' not found.")
    return record

@app.get("/api/prediction/{pred_id}/pdf")
def download_prediction_pdf(pred_id: str):
    """Generates and downloads a formal 8-section audit report PDF for the given prediction ID."""
    record = get_prediction_by_id(pred_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Prediction record '{pred_id}' not found.")
        
    try:
        pdf_buffer = build_pdf_report(record)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate PDF report: {str(e)}")

    clean_filename = f"ReviewShield_Report_{record.get('prediction_id') or pred_id}.pdf"
    
    response = Response(
        content=pdf_buffer.getvalue(),
        media_type="application/pdf"
    )
    response.headers["Content-Disposition"] = f'attachment; filename="{clean_filename}"'
    return response

@app.get("/api/sample-reviews")
def get_sample_reviews():
    samples = [
        {
            "id": "sample-1",
            "tag": "Suspicious Promotional Burst",
            "type": "fake",
            "title": "AMAZING PRODUCT MUST BUY NOW!!!",
            "text": "This is hands down the greatest product on the planet!! I cannot live without it! The quality is 1000% better than anything else. Buy it immediately, five stars all the way!!",
            "rating": 5.0,
            "date": "2026-11-15",
            "reviewer_id": "AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ",
            "product_id": "B01XYZ1234"
        },
        {
            "id": "sample-2",
            "tag": "Authentic In-Depth Analysis",
            "type": "genuine",
            "title": "Solid performance with a few ergonomic caveats",
            "text": "I tested this unit for three weeks before writing this review. Build quality is predominantly matte plastic, which prevents fingerprints. Battery life averages roughly 7.5 hours under moderate continuous load. However, the hinge feels slightly stiff, and the included USB-C cable is barely three feet long. Decent value for eighty dollars.",
            "rating": 4.0,
            "date": "2026-11-10",
            "reviewer_id": "AE224FTQKEHGCNQA66HNIDEAZEQQ",
            "product_id": "B02ABC5678"
        },
        {
            "id": "sample-3",
            "tag": "Short Vague Praise",
            "type": "fake",
            "title": "Good",
            "text": "Very good product love it works well very nice five star quality highly recommend to all.",
            "rating": 5.0,
            "date": "2026-11-12",
            "reviewer_id": "AE224DEP6EXXCREHJKBTAWE26R2Q",
            "product_id": "B03DEF9012"
        },
        {
            "id": "sample-4",
            "tag": "Critical Negative Feedback",
            "type": "genuine",
            "title": "Did not meet expectations for noise cancellation",
            "text": "Purchased primarily for daily subway commute. The passive seal is acceptable, but the active cancellation struggles significantly with low-frequency rumble. Mic clarity for phone calls is surprisingly clear, but overall sound profile is heavy on bloated bass.",
            "rating": 2.0,
            "date": "2026-11-05",
            "reviewer_id": "AE223AXDVIGECK3QS3QEFY5DAPGQ",
            "product_id": "B04GHI3456"
        }
    ]
    return {"samples": samples}

@app.post("/api/predict/single")
def predict_single_review(req: SingleReviewRequest):
    if not req.review_text.strip() and not req.review_title.strip():
        raise HTTPException(status_code=400, detail="Review text or title is required.")

    engine = get_engine()
    result = engine.predict_single(
        review_title=req.review_title,
        review_text=req.review_text,
        rating=req.rating or 5.0,
        review_date=req.review_date,
        reviewer_id=req.reviewer_id,
        product_id=req.product_id,
        include_all_models=req.include_all_models or False,
        include_bert=req.include_bert or False,
        include_deberta=req.include_deberta or False
    )

    pred_id = generate_prediction_id()
    
    explainable_ai = result.get("explainable_ai")
    if not isinstance(explainable_ai, dict):
        explainable_ai = {}

    explanation_payload = {
        "textual_factors": explainable_ai.get("textual_factors") or result.get("textual_factors") or [],
        "behavioural_factors": explainable_ai.get("behavioural_factors") or result.get("behavioural_factors") or [],
        "temporal_factors": explainable_ai.get("temporal_factors") or result.get("temporal_factors") or [],
        "tfidf_signals": (
            explainable_ai.get("top_tfidf_signals")
            or explainable_ai.get("tfidf_signals")
            or result.get("tfidf_signals")
            or []
        ),
        "natural_language_explanation": (
            explainable_ai.get("natural_language_summary")
            or explainable_ai.get("natural_language_explanation")
            or result.get("natural_language_explanation")
            or ""
        ),
    }

    # Log to persistent SQLite DB
    log_record = {
        "prediction_id": pred_id,
        "source": "single",
        "review_title": req.review_title,
        "review_text": req.review_text,
        "rating": req.rating or 5.0,
        "review_date": req.review_date,
        "reviewer_id": req.reviewer_id,
        "product_id": req.product_id,
        "ensemble_prediction": result["prediction"],
        "ensemble_fake_prob": result["ensemble_fake_prob"],
        "ensemble_genuine_prob": result["ensemble_genuine_prob"],
        "xgb_fake_prob": result["models_breakdown"]["xgboost"].get("fake_prob"),
        "roberta_fake_prob": result["models_breakdown"]["roberta"].get("fake_prob"),
        "bert_fake_prob": result["models_breakdown"]["bert"].get("fake_prob"),
        "deberta_fake_prob": result["models_breakdown"]["deberta"].get("fake_prob"),
        "model_version": "v2.0-ensemble-55-45",
        "explanation_json": explanation_payload,
        "has_reviewer_history": result["has_reviewer_history"]
    }
    
    db_res = log_analysis(log_record)
    result["review_id"] = db_res["db_id"]
    result["prediction_id"] = pred_id

    return result

MAX_BULK_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB safety limit


@app.post("/api/predict/bulk")
async def predict_bulk_reviews(
    file: UploadFile = File(...),
    mapping_json: Optional[str] = Form(None),
    platform_id: Optional[str] = Form(None),
    product_url: Optional[str] = Form(None),
    product_name: Optional[str] = Form(None),
    deduplicate: Optional[bool] = Form(None),
):
    from app.upload_processor import prepare_bulk_upload

    content = await file.read()
    try:
        prepared = prepare_bulk_upload(
            filename=file.filename or "",
            content=content,
            mapping_json=mapping_json,
            platform_id=platform_id,
            product_url=product_url,
            product_name=product_name,
            deduplicate=deduplicate,
        )
    except OverflowError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to read file: {str(exc)}")

    df = prepared["df"]
    resolved_mapping = {
        "review_title": "review_title",
        "review_text": "review_text",
        "rating": "rating",
        "review_date": "review_date",
        "reviewer_id": "reviewer_id",
        "product_id": "product_id",
    }

    engine = get_engine()
    bulk_result = engine.predict_bulk(df, resolved_mapping)

    batch_id = generate_batch_id()
    records_meta = prepared["records"]
    resolved_plat = prepared.get("platform_id")
    source_tag = f"csv_{resolved_plat}" if resolved_plat else "bulk"

    # Log bulk reviews to DB with unique prediction IDs and shared batch_id
    db_records = []
    for idx, r in enumerate(bulk_result["results"]):
        meta = records_meta[idx] if idx < len(records_meta) else {}
        if meta:
            r["rating"] = meta.get("rating")
            r["review_date"] = meta.get("review_date")
            r["reviewer_name"] = meta.get("reviewer_name")
            r["verified_purchase"] = meta.get("verified_purchase")
            r["helpful_votes"] = meta.get("helpful_votes")
            r["product_name"] = meta.get("product_name")
            r["source_platform"] = meta.get("source_platform") or resolved_plat
            r["source_review_id"] = meta.get("review_id")
            if meta.get("product_id"):
                r["product_id"] = meta.get("product_id")

        p_id = generate_prediction_id()
        r["prediction_id"] = p_id
        r["batch_id"] = batch_id
        db_records.append({
            "prediction_id": p_id,
            "batch_id": batch_id,
            "source": f"csv_{meta.get('source_platform')}" if meta.get("source_platform") else source_tag,
            "review_title": r.get("review_title", ""),
            "review_text": r.get("review_text", ""),
            "rating": meta.get("rating") if meta else r.get("rating"),
            "review_date": meta.get("review_date") if meta else r.get("review_date"),
            "reviewer_id": r.get("reviewer_id", ""),
            "product_id": r.get("product_id", ""),
            "ensemble_prediction": r.get("prediction", "Potentially Fake"),
            "ensemble_fake_prob": r.get("fake_prob", 0.5),
            "ensemble_genuine_prob": r.get("genuine_prob", 0.5),
            "xgb_fake_prob": r.get("xgb_fake_prob", 0.5),
            "roberta_fake_prob": r.get("roberta_fake_prob", 0.5),
            "bert_fake_prob": r.get("bert_fake_prob", 0.5),
            "deberta_fake_prob": r.get("deberta_fake_prob", 0.5),
            "model_version": "v2.0-ensemble-55-45",
            "has_reviewer_history": bool(r.get("has_reviewer_history", False))
        })

    log_bulk_analyses(db_records, batch_id=batch_id)

    bulk_result["batch_id"] = batch_id
    bulk_result["column_mapping_used"] = prepared["column_mapping_used"]
    bulk_result["detected_columns"] = prepared["detected_columns"]
    bulk_result["total_rows_read"] = prepared["total_rows_read"]
    bulk_result["valid_count"] = prepared["valid_count"]
    bulk_result["rejected_count"] = prepared["rejected_count"]
    bulk_result["rejected_rows"] = prepared["rejected_rows"]
    bulk_result["duplicates_removed"] = prepared["duplicates_removed"]
    bulk_result["duplicate_text_count"] = prepared["duplicate_text_count"]
    bulk_result["truncated_to_limit"] = prepared["truncated_to_limit"]
    bulk_result["platform_id"] = resolved_plat
    bulk_result["product_name"] = prepared.get("product_name")
    bulk_result["product_url"] = prepared.get("product_url")
    bulk_result["csv_fallback_available"] = True
    return bulk_result


def _analyze_extracted_product_reviews(extracted: Dict[str, Any], source: str) -> Dict[str, Any]:
    reviews = extracted.get("reviews") or []
    if not reviews:
        raise PlatformReviewsUnavailableError(
            "No reviews were extracted, so predictions were not run.",
            platform=extracted.get("platform"),
        )

    platform_id = str(extracted.get("platform") or "")
    if _is_trustpilot_platform(platform_id) or _is_g2_platform(platform_id) or _is_yelp_platform(platform_id):
        is_g2_plat = _is_g2_platform(platform_id)
        is_yelp_plat = _is_yelp_platform(platform_id)
        policy_lim = (
            _G2_POLICY_LIMITATION
            if is_g2_plat
            else (_YELP_POLICY_LIMITATION if is_yelp_plat else _TRUSTPILOT_POLICY_LIMITATION)
        )
        product_info = dict(extracted.get("product") or {})
        gated_limitations = []
        if extracted.get("limitations"):
            gated_limitations.append(str(extracted["limitations"]))
        gated_limitations.append(policy_lim)
        gated_payload: Dict[str, Any] = {
            "platform": "g2" if is_g2_plat else ("yelp" if is_yelp_plat else "trustpilot"),
            "platform_name": extracted.get("platform_name", "G2" if is_g2_plat else ("Yelp" if is_yelp_plat else "Trustpilot")),
            "product": product_info,
            "batch_id": None,
            "persisted_to_db": False,
            "ml_analysis_gated": True,
            "ml_gating_reason": policy_lim,
            "limitations": gated_limitations,
            "total_extracted": 0,
            "analyzed_count": 0,
            "fake_count": 0,
            "genuine_count": 0,
            "fake_pct": 0.0,
            "genuine_pct": 0.0,
            "average_fake_prob": None,
            "average_fake_pct": None,
            "results": [],
            "csv_fallback_available": True,
        }
        if is_g2_plat:
            gated_payload["g2_access_mode"] = "ACCESS_RESTRICTED"
        elif is_yelp_plat:
            gated_payload["yelp_access_mode"] = "OFFICIAL_API_GATED"
        else:
            gated_payload["trustpilot_access_mode"] = "ACCESS_RESTRICTED"
        return gated_payload

    if _is_google_places_platform(platform_id):
        product_info = dict(extracted.get("product") or {})
        place_id = str(product_info.get("product_id") or "")
        gp_attr = dict(extracted.get("google_places_attribution") or {})
        attr_rows = gp_attr.get("review_attributions") if isinstance(gp_attr.get("review_attributions"), list) else []
        attr_by_id = {
            str(item.get("review_id")): item
            for item in attr_rows
            if isinstance(item, dict) and item.get("review_id")
        }

        display_rows = []
        for idx, src_meta in enumerate(reviews, start=1):
            rid = str(src_meta.get("review_id") or "")
            attr_item = attr_by_id.get(rid) or (attr_rows[idx - 1] if idx - 1 < len(attr_rows) else None)
            display_rows.append(
                {
                    "row_id": idx,
                    "review_id": rid,
                    "review_title": src_meta.get("review_title") or "",
                    "review_text": src_meta.get("review_text") or "",
                    "preview": src_meta.get("review_text") or "",
                    "rating": src_meta.get("rating"),
                    "review_date": src_meta.get("review_date") or "",
                    "reviewer_name": src_meta.get("reviewer_name") or "",
                    "source_platform": src_meta.get("source_platform") or platform_id,
                    "source_review_id": rid,
                    "ml_gated": True,
                    "prediction": "Not Analyzed (Policy Gated)",
                    "fake_prob": None,
                    "genuine_prob": None,
                    "fake_pct": None,
                    "genuine_pct": None,
                    "attribution": attr_item,
                }
            )

        limitations = []
        if extracted.get("limitations"):
            limitations.append(str(extracted["limitations"]))
        limitations.append(_GOOGLE_PLACES_POLICY_LIMITATION)

        return {
            "platform": platform_id or "google_places",
            "platform_name": extracted.get("platform_name", "Google Maps / Places"),
            "product": product_info,
            "batch_id": None,
            "persisted_to_db": False,
            "stored_identifiers": [place_id] if place_id else [],
            "ml_analysis_gated": True,
            "ml_gating_reason": _GOOGLE_PLACES_POLICY_LIMITATION,
            "google_places_attribution": gp_attr or None,
            "limitations": limitations,
            "total_extracted": len(reviews),
            "analyzed_count": 0,
            "fake_count": 0,
            "genuine_count": 0,
            "fake_pct": 0.0,
            "genuine_pct": 0.0,
            "average_fake_prob": None,
            "average_fake_pct": None,
            "results": display_rows,
            "csv_fallback_available": True,
        }

    df = pd.DataFrame(reviews)

    resolved_mapping = {
        "review_title": "review_title",
        "review_text": "review_text",
        "rating": "rating",
        "review_date": "review_date",
        "reviewer_id": "reviewer_id",
        "product_id": "product_id",
    }

    engine = get_engine()
    analysis_result = engine.predict_bulk(df, resolved_mapping)
    batch_id = generate_batch_id()

    db_records = []
    for idx, r in enumerate(analysis_result["results"]):
        src_meta = reviews[idx] if idx < len(reviews) else {}
        if "rating" in src_meta:
            r["rating"] = src_meta.get("rating")
        if "review_date" in src_meta:
            r["review_date"] = src_meta.get("review_date")
        r["reviewer_name"] = src_meta.get("reviewer_name", "")
        r["verified_purchase"] = src_meta.get("verified_purchase")
        r["helpful_votes"] = src_meta.get("helpful_votes")
        r["source_platform"] = src_meta.get("source_platform") or extracted.get("platform", "")
        r["source_review_id"] = src_meta.get("review_id", "")

        p_id = generate_prediction_id()
        r["prediction_id"] = p_id
        r["batch_id"] = batch_id
        db_records.append({
            "prediction_id": p_id,
            "batch_id": batch_id,
            "source": source,
            "review_title": r.get("review_title", ""),
            "review_text": r.get("review_text", ""),
            "rating": src_meta.get("rating") if "rating" in src_meta else r.get("rating"),
            "review_date": src_meta.get("review_date") if "review_date" in src_meta else r.get("review_date"),
            "reviewer_id": r.get("reviewer_id", ""),
            "product_id": r.get("product_id", ""),
            "ensemble_prediction": r.get("prediction", "Potentially Fake"),
            "ensemble_fake_prob": r.get("fake_prob", 0.5),
            "ensemble_genuine_prob": r.get("genuine_prob", 0.5),
            "xgb_fake_prob": r.get("xgb_fake_prob", 0.5),
            "roberta_fake_prob": r.get("roberta_fake_prob", 0.5),
            "bert_fake_prob": r.get("bert_fake_prob"),
            "deberta_fake_prob": r.get("deberta_fake_prob"),
            "model_version": "v2.0-ensemble-55-45",
            "has_reviewer_history": bool(r.get("has_reviewer_history", False)),
        })

    log_bulk_analyses(db_records, batch_id=batch_id)

    avg_fake_prob = (
        round(sum(r["fake_prob"] for r in analysis_result["results"]) / len(analysis_result["results"]), 4)
        if analysis_result["results"]
        else 0.0
    )

    return {
        "platform": extracted.get("platform", "amazon"),
        "platform_name": extracted.get("platform_name", "Amazon"),
        "product": extracted["product"],
        "outcome": extracted.get("outcome", "SUCCESS_WITH_REVIEWS"),
        "diagnostics": extracted.get("diagnostics"),
        "batch_id": batch_id,
        "total_extracted": len(reviews),
        "analyzed_count": analysis_result["analyzed_count"],
        "fake_count": analysis_result["fake_count"],
        "genuine_count": analysis_result["genuine_count"],
        "fake_pct": analysis_result["fake_pct"],
        "genuine_pct": analysis_result["genuine_pct"],
        "average_fake_prob": avg_fake_prob,
        "average_fake_pct": round(avg_fake_prob * 100, 1),
        "results": analysis_result["results"],
    }


@app.post("/api/predict/amazon-url")
def predict_amazon_product_url(req: AmazonUrlRequest):
    try:
        extracted = fetch_and_extract_amazon_reviews(req.url)
    except AmazonReviewExtractionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Unexpected error while fetching Amazon reviews: {str(exc)}")

    return _analyze_extracted_product_reviews(extracted, source="amazon_url")


@app.post("/api/predict/product-url")
def predict_multi_platform_product_url(req: ProductUrlRequest):
    from app.review_sources.base import sanitize_dict, sanitize_text

    try:
        extracted = extract_product_reviews_from_url(req.url)
    except PlatformExtractionError as exc:
        error_content: Dict[str, Any] = {
            "detail": sanitize_text(exc.message),
            "error_code": exc.error_code,
            "platform": exc.platform,
            "outcome": getattr(exc, "outcome", None),
            "diagnostics": sanitize_dict(exc.diagnostics) if isinstance(getattr(exc, "diagnostics", None), dict) else None,
            "supported_platforms": SUPPORTED_PLATFORM_NAMES,
            "csv_fallback_available": True,
        }

        if exc.restriction_type:
            error_content["restriction_type"] = exc.restriction_type
        if exc.restriction_type == "upload_only_platform":
            error_content["integration_status"] = "UPLOAD_ONLY"
            error_content["supports_url_extraction"] = False
        if exc.required_env_var:
            error_content["required_env_var"] = exc.required_env_var
        if exc.product:
            error_content["product"] = exc.product
        if _is_trustpilot_platform(exc.platform):
            from app.extractors.base import get_env_credential

            error_content["trustpilot_access_mode"] = _safe_mode_access_mode_for_error(
                exc.error_code,
                exc.restriction_type,
                bool(get_env_credential("TRUSTPILOT_API_KEY")),
            )
            error_content["ml_analysis_gated"] = True
            error_content["persisted_to_db"] = False
            error_content["limitations"] = [_TRUSTPILOT_POLICY_LIMITATION]
        if _is_g2_platform(exc.platform):
            from app.extractors.base import get_env_credential

            error_content["g2_access_mode"] = _safe_mode_access_mode_for_error(
                exc.error_code,
                exc.restriction_type,
                bool(get_env_credential("G2_API_TOKEN")),
            )
            error_content["ml_analysis_gated"] = True
            error_content["persisted_to_db"] = False
            error_content["limitations"] = [_G2_POLICY_LIMITATION]
        if _is_yelp_platform(exc.platform):
            from app.extractors.base import get_env_credential

            error_content["yelp_access_mode"] = _safe_mode_access_mode_for_error(
                exc.error_code,
                exc.restriction_type,
                bool(get_env_credential("YELP_API_KEY")),
            )
            error_content["ml_analysis_gated"] = True
            error_content["persisted_to_db"] = False
            error_content["limitations"] = [_YELP_POLICY_LIMITATION]

        return JSONResponse(
            status_code=exc.status_code,
            content=error_content,
        )
    except Exception as exc:
        return JSONResponse(
            status_code=500,
            content={
                "detail": sanitize_text(f"Unexpected error while fetching product reviews: {str(exc)}"),
                "error_code": "unexpected_error",
                "platform": None,
                "supported_platforms": SUPPORTED_PLATFORM_NAMES,
                "csv_fallback_available": True,
            },
        )

    platform_id = str(extracted.get("platform") or "url")
    source_tag = "amazon_url" if platform_id == "amazon" else f"url_{platform_id}"
    return _analyze_extracted_product_reviews(extracted, source=source_tag)

@app.post("/api/export/bulk")
def export_bulk_results(payload: dict):
    results = payload.get("results", [])
    if not isinstance(results, list) or not results or not all(isinstance(item, dict) for item in results):
        raise HTTPException(status_code=400, detail="Invalid or empty analysis results payload for CSV export.")

    export_df = pd.DataFrame(results)
    # Reorder columns logically
    cols = [
        "row_id", "prediction_id", "prediction", "fake_pct", "genuine_pct", "rating",
        "review_title", "review_text", "reviewer_id", "product_id", "review_date",
        "fake_prob", "genuine_prob", "xgb_fake_prob", "roberta_fake_prob", "batch_id"
    ]
    available_cols = [c for c in cols if c in export_df.columns]
    export_df = export_df[available_cols]

    stream = io.StringIO()
    export_df.to_csv(stream, index=False)
    stream.seek(0)

    response = Response(content=stream.getvalue(), media_type="text/csv")
    response.headers["Content-Disposition"] = "attachment; filename=reviewshield_bulk_analysis.csv"
    return response

@app.get("/api/model-insights")
def get_model_insights():
    file_path = os.path.join(DATA_DIR, "model_insights_data.json")
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Model insights data file not found.")
    with open(file_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data

@app.get("/api/patterns")
def get_patterns():
    file_path = os.path.join(DATA_DIR, "pattern_analysis_data.json")
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Pattern analysis data file not found.")
    with open(file_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data

# Mount static files
os.makedirs(STATIC_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

@app.get("/", response_class=HTMLResponse)
def index():
    html_file = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(html_file):
        with open(html_file, "r", encoding="utf-8") as f:
            return f.read()
    return "<h1>ReviewShield Backend Online</h1><p>Static UI not yet found.</p>"
