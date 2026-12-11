import io
import json
import re
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from app.review_sources.normalizer import (
    normalize_helpful_votes,
    normalize_rating,
    normalize_review_date,
    normalize_verified_purchase,
)

MAX_BULK_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_BULK_ROWS = 1000
ALLOWED_UPLOAD_EXTENSIONS = (".csv", ".xlsx", ".xls")

COLUMN_CANDIDATES: Dict[str, Tuple[str, ...]] = {
    "review_title": ("review_title", "title", "summary", "subject", "heading", "headline"),
    "review_text": (
        "review_text",
        "review",
        "content",
        "comment",
        "comments",
        "body",
        "text",
        "review_body",
        "feedback",
    ),
    "rating": ("review_rating", "rating", "score", "stars", "star_rating", "overall"),
    "review_date": ("review_date", "date", "timestamp", "time", "created_at", "submitted_at"),
    "reviewer_id": ("reviewer_id", "user_id", "author_id"),
    "reviewer_name": ("reviewer_name", "reviewer", "author", "user_name", "customer_name", "name"),
    "product_id": ("asin", "product_id", "item_id", "product_code", "sku"),
    "product_name": ("product_name", "product_title", "product", "item_name"),
    "verified_purchase": ("verified_purchase", "verified", "is_verified", "certified_buyer"),
    "helpful_votes": ("helpful_votes", "helpful", "upvotes", "likes", "votes"),
    "review_id": ("review_id", "id", "source_review_id"),
    "source_platform": ("source_platform", "platform"),
}


def validate_upload_file_meta(filename: str, content: bytes) -> str:
    clean_name = (filename or "").strip().lower()
    if not content:
        raise ValueError("Uploaded file is empty.")
    if len(content) > MAX_BULK_UPLOAD_BYTES:
        raise OverflowError("Uploaded file exceeds the 10 MB maximum size limit.")
    for ext in ALLOWED_UPLOAD_EXTENSIONS:
        if clean_name.endswith(ext):
            return ext
    raise ValueError(
        "Unsupported file format. Please upload a CSV or Excel (.xlsx/.xls) file."
    )


def read_upload_dataframe(ext: str, content: bytes) -> pd.DataFrame:
    if ext == ".csv":
        last_err: Optional[Exception] = None
        for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                return pd.read_csv(io.BytesIO(content), encoding=encoding, low_memory=False)
            except UnicodeDecodeError as exc:
                last_err = exc
                continue
        if last_err is not None:
            raise ValueError(f"Unable to decode CSV file as UTF-8: {last_err}") from last_err
        return pd.read_csv(io.BytesIO(content), low_memory=False)
    if ext in (".xlsx", ".xls"):
        return pd.read_excel(io.BytesIO(content))
    raise ValueError("Unsupported file format.")


def _cell_is_empty(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False if isinstance(val, bool) else True
    try:
        if pd.isna(val):
            return True
    except Exception:
        pass
    return str(val).strip() == ""


def _clean_cell_text(val: Any) -> str:
    if val is None or isinstance(val, bool):
        return ""
    try:
        if pd.isna(val):
            return ""
    except Exception:
        pass
    return str(val).strip()


def resolve_upload_column_mapping(
    columns: List[Any],
    user_mapping: Optional[Dict[str, Any]] = None,
) -> Dict[str, Optional[str]]:
    mapping = user_mapping if isinstance(user_mapping, dict) else {}
    col_names = [str(c) for c in columns]
    cols_lower = {c.strip().lower(): c for c in col_names}
    cols_norm = {re.sub(r"[^a-z0-9]+", "_", c.strip().lower()).strip("_"): c for c in col_names}

    def auto_map(field_key: str) -> Optional[str]:
        explicit = mapping.get(field_key)
        if explicit and str(explicit) in col_names:
            return str(explicit)
        candidates = COLUMN_CANDIDATES.get(field_key, ())
        for cand in candidates:
            if cand in cols_lower:
                return cols_lower[cand]
            cand_norm = re.sub(r"[^a-z0-9]+", "_", cand.lower()).strip("_")
            if cand_norm in cols_norm:
                return cols_norm[cand_norm]
        return None

    return {field: auto_map(field) for field in COLUMN_CANDIDATES}


def prepare_bulk_upload(
    *,
    filename: str,
    content: bytes,
    mapping_json: Optional[str] = None,
    platform_id: Optional[str] = None,
    product_url: Optional[str] = None,
    product_name: Optional[str] = None,
    deduplicate: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Parse, validate, map, deduplicate, and normalize a CSV/XLSX/XLS review upload
    without fabricating missing fields and while preserving exact original review text.
    """
    ext = validate_upload_file_meta(filename, content)
    df_raw = read_upload_dataframe(ext, content)
    if len(df_raw) == 0:
        raise ValueError("Uploaded file contains no rows.")

    truncated = False
    if len(df_raw) > MAX_BULK_ROWS:
        df_raw = df_raw.iloc[:MAX_BULK_ROWS].copy()
        truncated = True

    user_mapping: Dict[str, Any] = {}
    if mapping_json:
        try:
            parsed = json.loads(mapping_json)
            if isinstance(parsed, dict):
                user_mapping = parsed
        except Exception:
            user_mapping = {}

    resolved_mapping = resolve_upload_column_mapping(list(df_raw.columns), user_mapping)
    if resolved_mapping.get("review_text") is None and resolved_mapping.get("review_title") is None:
        raise ValueError(
            "Uploaded file is missing a required review text column "
            "(expected e.g. 'review_text', 'review', 'content', 'comment', 'body', 'text', or 'review_title')."
        )

    clean_platform = (platform_id or "").strip().lower() or None
    fallback_prod_name = (product_name or "").strip() or None
    fallback_prod_url = (product_url or "").strip() or None

    # Derive fallback product ID from product_url if provided cleanly
    fallback_prod_id: Optional[str] = None
    if fallback_prod_url:
        try:
            from app.review_sources.registry import get_default_registry

            conn = get_default_registry().detect_connector(fallback_prod_url)
            if conn is not None:
                fallback_prod_id = conn.extract_identifier(fallback_prod_url)
                if not clean_platform:
                    clean_platform = conn.platform_id
        except Exception:
            fallback_prod_id = None

    title_col = resolved_mapping.get("review_title")
    text_col = resolved_mapping.get("review_text")
    rating_col = resolved_mapping.get("rating")
    date_col = resolved_mapping.get("review_date")
    rev_id_col = resolved_mapping.get("reviewer_id")
    rev_name_col = resolved_mapping.get("reviewer_name")
    prod_id_col = resolved_mapping.get("product_id")
    prod_name_col = resolved_mapping.get("product_name")
    verif_col = resolved_mapping.get("verified_purchase")
    votes_col = resolved_mapping.get("helpful_votes")
    review_id_col = resolved_mapping.get("review_id")
    plat_col = resolved_mapping.get("source_platform")

    valid_records: List[Dict[str, Any]] = []
    rejected_rows: List[Dict[str, Any]] = []
    seen_review_ids = set()
    seen_strong_keys = set()
    seen_text_keys = set()
    duplicates_removed = 0
    duplicate_text_count = 0

    for row_idx, (_, row) in enumerate(df_raw.iterrows(), start=1):
        title_val = _clean_cell_text(row[title_col]) if title_col else ""
        text_val = _clean_cell_text(row[text_col]) if text_col else ""
        if not title_val and not text_val:
            rejected_rows.append({"row": row_idx, "reason": "Missing both review text and review title."})
            continue

        raw_rating = row[rating_col] if rating_col else None
        norm_rating = normalize_rating(raw_rating) if (rating_col and not _cell_is_empty(raw_rating)) else None
        if rating_col and not _cell_is_empty(raw_rating) and norm_rating is None:
            # Keep record valid without failing batch, preserve missing/invalid rating as None rather than fabricating
            norm_rating = None

        raw_date = row[date_col] if date_col else None
        norm_date = normalize_date_safe(raw_date) if (date_col and not _cell_is_empty(raw_date)) else None

        rev_id_val = _clean_cell_text(row[rev_id_col]) if rev_id_col else ""
        rev_name_val = _clean_cell_text(row[rev_name_col]) if rev_name_col else ""
        prod_id_val = _clean_cell_text(row[prod_id_col]) if prod_id_col else (fallback_prod_id or "")
        prod_name_val = _clean_cell_text(row[prod_name_col]) if prod_name_col else (fallback_prod_name or "")
        review_id_val = _clean_cell_text(row[review_id_col]) if review_id_col else ""
        verif_val = normalize_verified_purchase(row[verif_col]) if verif_col else None
        votes_val = normalize_helpful_votes(row[votes_col]) if votes_col else None
        row_plat = (_clean_cell_text(row[plat_col]).lower() if plat_col else "") or clean_platform

        text_sig = " ".join(f"{title_val} {text_val}".lower().split())
        if text_sig in seen_text_keys:
            duplicate_text_count += 1
        seen_text_keys.add(text_sig)

        is_dup = False
        if review_id_val:
            rkey = (row_plat or "upload", review_id_val)
            if rkey in seen_review_ids:
                is_dup = True
            seen_review_ids.add(rkey)
        elif (rev_id_val or rev_name_val) and norm_date:
            skey = (rev_id_val or rev_name_val.lower(), norm_date, text_sig)
            if skey in seen_strong_keys:
                is_dup = True
            seen_strong_keys.add(skey)
        elif deduplicate is True:
            # Strict exact-row deduplication explicitly requested by caller
            skey = (title_val.lower(), text_val.lower(), norm_rating, norm_date, rev_name_val.lower(), prod_id_val)
            if skey in seen_strong_keys:
                is_dup = True
            seen_strong_keys.add(skey)

        if is_dup:
            duplicates_removed += 1
            if deduplicate is not False:
                continue

        valid_records.append(
            {
                "review_id": review_id_val or None,
                "review_title": title_val,
                "review_text": text_val,
                "rating": norm_rating,
                "review_date": norm_date,
                "reviewer_id": rev_id_val or None,
                "reviewer_name": rev_name_val or None,
                "product_id": prod_id_val or None,
                "product_name": prod_name_val or None,
                "verified_purchase": verif_val,
                "helpful_votes": votes_val,
                "source_platform": row_plat,
            }
        )

    if not valid_records:
        raise ValueError("Uploaded file contained no valid reviews with text or title.")

    model_df = pd.DataFrame(
        [
            {
                "review_title": r["review_title"],
                "review_text": r["review_text"],
                "rating": r["rating"],
                "review_date": r["review_date"] or "",
                "reviewer_id": r["reviewer_id"] or "",
                "product_id": r["product_id"] or "",
            }
            for r in valid_records
        ]
    )

    return {
        "df": model_df,
        "records": valid_records,
        "total_rows_read": len(df_raw),
        "valid_count": len(valid_records),
        "rejected_count": len(rejected_rows),
        "rejected_rows": rejected_rows[:25],
        "duplicates_removed": duplicates_removed if deduplicate is not False else 0,
        "duplicate_text_count": duplicate_text_count,
        "truncated_to_limit": truncated,
        "column_mapping_used": resolved_mapping,
        "detected_columns": [str(c) for c in df_raw.columns],
        "platform_id": clean_platform,
        "product_name": fallback_prod_name,
        "product_url": fallback_prod_url,
    }


def normalize_date_safe(raw_date: Any) -> Optional[str]:
    if _cell_is_empty(raw_date):
        return None
    if hasattr(raw_date, "strftime"):
        try:
            return raw_date.strftime("%Y-%m-%d")
        except Exception:
            pass
    return normalize_review_date(raw_date)
