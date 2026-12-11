import math
import re
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple


UNIFIED_REVIEW_FIELDS: Tuple[str, ...] = (
    "review_id",
    "reviewer_id",
    "reviewer_name",
    "review_title",
    "review_text",
    "rating",
    "review_date",
    "verified_purchase",
    "helpful_votes",
    "product_id",
    "product_name",
    "source_platform",
    "source_url",
    "extraction_timestamp",
    "metadata_availability",
)


def _clean_optional_str(value: Any) -> Optional[str]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    cleaned = " ".join(str(value).split())
    return cleaned if cleaned else None


def normalize_rating(raw_rating: Any) -> Optional[float]:
    """
    Normalize rating to float without fabricating missing values or silently
    altering the numeric rating value (e.g., '4.5 out of 5 stars' -> 4.5, 4 -> 4.0).
    """
    if raw_rating is None or isinstance(raw_rating, bool):
        return None
    if isinstance(raw_rating, (int, float)):
        val = float(raw_rating)
        if math.isnan(val) or math.isinf(val):
            return None
        return val if 0.0 <= val <= 5.0 else None

    text = str(raw_rating).strip()
    if not text:
        return None
    match = re.search(r"(-?\d+(?:[.,]\d+)?)", text)
    if not match:
        return None
    try:
        val = float(match.group(1).replace(",", "."))
    except ValueError:
        return None
    if math.isnan(val) or math.isinf(val) or not (0.0 <= val <= 5.0):
        return None
    return val


def normalize_review_date(raw_date: Any) -> Optional[str]:
    """Normalize dates to YYYY-MM-DD when parseable; return None if missing."""
    if raw_date is None or isinstance(raw_date, bool):
        return None
    if isinstance(raw_date, (int, float)) and not (isinstance(raw_date, float) and math.isnan(raw_date)):
        try:
            ts = int(raw_date)
            if ts <= 0:
                return None
            if ts > 10_000_000_000:
                ts = ts // 1000
            return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        except (ValueError, OSError, OverflowError):
            return None

    cleaned = _clean_optional_str(raw_date)
    if not cleaned:
        return None

    iso_match = re.match(r"^(\d{4}-\d{2}-\d{2})(?:[T\s].*)?$", cleaned)
    if iso_match:
        return iso_match.group(1)

    on_match = re.search(r"\bon\s+(.+)$", cleaned, re.IGNORECASE)
    candidate = on_match.group(1).strip() if on_match else cleaned

    for fmt in (
        "%B %d, %Y",
        "%d %B %Y",
        "%d %B, %Y",
        "%b %d, %Y",
        "%d %b %Y",
        "%d %b, %Y",
        "%b, %Y",
        "%B, %Y",
        "%m/%d/%Y",
        "%d/%m/%Y",
    ):
        try:
            return datetime.strptime(candidate, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue

    return cleaned


def normalize_verified_purchase(raw_val: Any) -> Optional[bool]:
    """Normalize explicit verified-purchase flags; return None when unavailable."""
    if raw_val is None:
        return None
    if isinstance(raw_val, bool):
        return raw_val
    if isinstance(raw_val, (int, float)):
        if isinstance(raw_val, float) and math.isnan(raw_val):
            return None
        if raw_val == 1:
            return True
        if raw_val == 0:
            return False
        return None
    text = str(raw_val).strip().lower()
    if text in ("true", "yes", "1", "verified", "verified purchase", "verified purchaser", "certified buyer"):
        return True
    if text in ("false", "no", "0", "unverified", "not verified"):
        return False
    return None


def normalize_helpful_votes(raw_val: Any) -> Optional[int]:
    """Normalize helpful vote counts to non-negative int; return None when unavailable."""
    if raw_val is None or isinstance(raw_val, bool):
        return None
    if isinstance(raw_val, (int, float)):
        if isinstance(raw_val, float) and (math.isnan(raw_val) or math.isinf(raw_val)):
            return None
        val = int(raw_val)
        return val if val >= 0 else None
    text = str(raw_val).strip()
    if not text:
        return None
    match = re.search(r"(-?\d+)", text.replace(",", ""))
    if not match:
        return None
    try:
        val = int(match.group(1))
        return val if val >= 0 else None
    except ValueError:
        return None


def _build_metadata_availability(record: Dict[str, Any]) -> Dict[str, Any]:
    flags = {
        "has_review_id": record.get("review_id") is not None,
        "has_reviewer_id": record.get("reviewer_id") is not None,
        "has_reviewer_name": record.get("reviewer_name") is not None,
        "has_review_title": record.get("review_title") is not None,
        "has_review_text": record.get("review_text") is not None,
        "has_rating": record.get("rating") is not None,
        "has_review_date": record.get("review_date") is not None,
        "has_verified_purchase": record.get("verified_purchase") is not None,
        "has_helpful_votes": record.get("helpful_votes") is not None,
        "has_product_id": record.get("product_id") is not None,
        "has_product_name": record.get("product_name") is not None,
    }
    missing = [name[4:] for name, present in flags.items() if not present]
    return {
        **flags,
        "missing_fields": missing,
    }


def normalize_review_record(
    raw: Any,
    *,
    source_platform: str,
    product_id: Optional[str] = None,
    product_name: Optional[str] = None,
    source_url: Optional[str] = None,
    extraction_timestamp: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Normalize a single raw review dict into the 15-field unified ReviewShield format
    while preserving original source metadata and keeping unavailable fields as None.
    Returns None if the record is malformed or contains neither title nor text.
    """
    if not isinstance(raw, dict):
        return None

    review_title = _clean_optional_str(
        raw.get("review_title") if "review_title" in raw else raw.get("title")
    )
    review_text = _clean_optional_str(
        raw.get("review_text")
        if "review_text" in raw
        else (raw.get("text") if "text" in raw else raw.get("body"))
    )

    if not review_title and not review_text:
        return None

    review_id = _clean_optional_str(
        raw.get("review_id") if "review_id" in raw else (raw.get("id") if "id" in raw else raw.get("source_review_id"))
    )
    reviewer_id = _clean_optional_str(raw.get("reviewer_id"))
    reviewer_name = _clean_optional_str(
        raw.get("reviewer_name") if "reviewer_name" in raw else raw.get("author")
    )
    rating = normalize_rating(raw.get("rating"))
    review_date = normalize_review_date(
        raw.get("review_date") if "review_date" in raw else raw.get("date")
    )
    verified_purchase = normalize_verified_purchase(raw.get("verified_purchase"))
    helpful_votes = normalize_helpful_votes(raw.get("helpful_votes"))

    resolved_product_id = _clean_optional_str(raw.get("product_id")) or _clean_optional_str(product_id)
    resolved_product_name = _clean_optional_str(raw.get("product_name")) or _clean_optional_str(product_name)
    resolved_platform = _clean_optional_str(raw.get("source_platform")) or _clean_optional_str(source_platform) or "unknown"
    resolved_url = _clean_optional_str(raw.get("source_url")) or _clean_optional_str(source_url)
    resolved_ts = (
        _clean_optional_str(raw.get("extraction_timestamp"))
        or _clean_optional_str(extraction_timestamp)
        or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    normalized: Dict[str, Any] = {
        "review_id": review_id,
        "reviewer_id": reviewer_id,
        "reviewer_name": reviewer_name,
        "review_title": review_title,
        "review_text": review_text,
        "rating": rating,
        "review_date": review_date,
        "verified_purchase": verified_purchase,
        "helpful_votes": helpful_votes,
        "product_id": resolved_product_id,
        "product_name": resolved_product_name,
        "source_platform": resolved_platform,
        "source_url": resolved_url,
        "extraction_timestamp": resolved_ts,
        "raw_metadata": dict(raw),
    }
    normalized["metadata_availability"] = _build_metadata_availability(normalized)
    return normalized


def _dedup_key(record: Dict[str, Any]) -> Optional[Tuple[Any, ...]]:
    """
    Build a deduplication key:
    1. Prefer (source_platform, review_id) whenever review_id is available.
    2. When review_id is unavailable, use cautious fallback ONLY if at least one
       secondary identity/context field (reviewer_id, reviewer_name, or review_date)
       is present, and match across all identity + content fields so legitimate
       reviews with identical text from different reviewers are never dropped.
    """
    platform = record.get("source_platform") or ""
    rev_id = record.get("review_id")
    if rev_id:
        return ("id", platform, rev_id)

    reviewer_id = record.get("reviewer_id")
    reviewer_name = record.get("reviewer_name")
    review_date = record.get("review_date")
    if not (reviewer_id or reviewer_name or review_date):
        return None

    return (
        "fallback",
        platform,
        record.get("product_id"),
        reviewer_id,
        (reviewer_name or "").lower() if reviewer_name else None,
        review_date,
        record.get("rating"),
        (record.get("review_title") or "").lower() if record.get("review_title") else None,
        (record.get("review_text") or "").lower() if record.get("review_text") else None,
    )


def normalize_reviews(
    raw_reviews: Iterable[Any],
    *,
    source_platform: str,
    product_id: Optional[str] = None,
    product_name: Optional[str] = None,
    source_url: Optional[str] = None,
    extraction_timestamp: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Normalize a batch of raw reviews, preserve original metadata, track missing
    metadata, skip malformed items, and deduplicate cautiously.
    """
    ts = extraction_timestamp or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    normalized_list: List[Dict[str, Any]] = []
    seen_keys = set()
    total_input = 0
    duplicates_removed = 0
    malformed_skipped = 0

    for item in raw_reviews:
        total_input += 1
        norm = normalize_review_record(
            item,
            source_platform=source_platform,
            product_id=product_id,
            product_name=product_name,
            source_url=source_url,
            extraction_timestamp=ts,
        )
        if norm is None:
            malformed_skipped += 1
            continue

        key = _dedup_key(norm)
        if key is not None:
            if key in seen_keys:
                duplicates_removed += 1
                continue
            seen_keys.add(key)

        normalized_list.append(norm)

    count = len(normalized_list)
    missing_counts: Dict[str, int] = {}
    for rec in normalized_list:
        for field in rec["metadata_availability"]["missing_fields"]:
            missing_counts[field] = missing_counts.get(field, 0) + 1

    return {
        "reviews": normalized_list,
        "total_input": total_input,
        "normalized_count": count,
        "duplicates_removed": duplicates_removed,
        "malformed_skipped": malformed_skipped,
        "extraction_timestamp": ts,
        "metadata_summary": {
            "total_records": count,
            "missing_field_counts": missing_counts,
            "fields_always_missing": sorted(
                f for f, c in missing_counts.items() if count > 0 and c == count
            ),
        },
    }
