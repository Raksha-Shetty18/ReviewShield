# ReviewShield — Flipkart Zero-Review Diagnostic & Remediation Report

**Date:** 2026-12-11  
**Project Root:** `C:\Users\Raksha\OneDrive\Desktop\Projects\ReviewShield`  
**Backup Location:** `backups/flipkart_zero_review_20261211_110500/`

---

## 1. Root Cause Analysis (`WATH6KC78HK5PMZS`)

Inspection of the complete URL-to-Apify-to-UI pipeline showed why submitting Flipkart product `WATH6KC78HK5PMZS` displayed:

> *"No Publicly Accessible Reviews. Apify Actor returned 0 customer reviews for Flipkart product WATH6KC78HK5PMZS."*

1. **URL Validation & Product ID Extraction:** `WATH6KC78HK5PMZS` matches `_PID_RE` (`^(?=.*[A-Z])(?=.*\d)[A-Z0-9]{10,24}$`) and resolved cleanly to `target["product_id"] = "WATH6KC78HK5PMZS"` and `build_actor_input()` payload `{"products": [...], "sortBy": "most_helpful", "maxReviewsPerProduct": 20}`.
2. **Conflation of Empty Datasets, Run Failures, and Malformed Items (`app/review_sources/providers/apify_flipkart.py`):**
   - Previously, `fetch_reviews()` treated almost every zero-normalized-review condition (whether an empty JSON array `[]` returned by `omkar-cloud/flipkart-reviews-scraper` OR a non-empty dataset where all items lacked matching field names / were malformed) as `PlatformReviewsUnavailableError` (`error_code="reviews_unavailable"`, `status=404`).
   - Synchronous Actor error envelopes with `data.status` (`FAILED`, `ABORTED`, `TIMED-OUT`) or dataset retrieval failures after run completion were not distinguished cleanly via explicit outcome categories or diagnostic metadata.
   - `normalize_dataset_items()` only checked a narrow set of body/title keys (`text`, `review_text`, `body`, `content`), risking accidental skips if an Actor item used alternative field names (`reviewText`, `reviewBody`, `comment`, `review`, `description`, `feedback`, `reviewTitle`, `headline`, `summary`, `stars`, `score`, `authorName`, `userName`).
3. **Misleading Frontend UI Mapping (`static/js/app.js`):**
   - `titleMap["reviews_unavailable"]` and `statusFallbackMap[404]` mapped `404` / `reviews_unavailable` unconditionally to the title **`"No Publicly Accessible Reviews"`**, which combined with the backend message to claim the product had no publicly accessible reviews even when the extraction service simply returned `0` items.

*(Note: Zero live Apify API calls were executed during this diagnosis or remediation; no live Actor run was triggered for `WATH6KC78HK5PMZS`.)*

---

## 2. Changes Implemented

### Explicit Outcome Categories & Safe Diagnostics
- **`app/extractors/base.py`**: Extended `PlatformExtractionError` and `PlatformReviewsUnavailableError` with optional `outcome` and `diagnostics` fields.
- **`app/review_sources/providers/apify_flipkart.py`**:
  - Added explicit outcome constants:
    - `SUCCESS_WITH_REVIEWS`
    - `SUCCESS_ZERO_REVIEWS`
    - `ACTOR_FAILED`
    - `EXTRACTION_BLOCKED`
    - `INVALID_PRODUCT_URL`
    - `DATASET_RETRIEVAL_FAILED`
    - `INVALID_ACTOR_RESPONSE`
  - Added `_build_diagnostics()` recording `outcome`, `actor_id`, `actor_run_status`, `dataset_id`, `dataset_retrieval_status`, `dataset_item_count`, `normalized_review_count`, `malformed_skipped`, `duplicates_removed`, `review_limit_applied`, `product_id`, `extraction_duration_ms`, and `error_category` — strictly sanitized via `sanitize_text()` with API tokens stripped and never exposing credentials or headers.
  - Hardened `normalize_dataset_items()` with broader common review/rating/author/date/verified/helpful field aliases while preserving aggregate/seller rating rejection.
  - Distinguished genuine empty datasets (`raw_count == 0` -> `SUCCESS_ZERO_REVIEWS`, HTTP 404, non-assertive message: *"No reviews were returned by the review extraction service for this product. This does not necessarily mean the product has no customer reviews."*) from non-empty unrecognizable item payloads (`raw_count > 0` and `normalized == 0` -> `INVALID_ACTOR_RESPONSE`, HTTP 502), Actor run failures (`ACTOR_FAILED`), dataset fetch failures after `SUCCEEDED` (`DATASET_RETRIEVAL_FAILED`), URL errors (`INVALID_PRODUCT_URL`), and HTTP 401/402/403/429 blocks (`EXTRACTION_BLOCKED`).
  - Preserved zero automatic retries (`max_retries=0` on Apify calls).
- **`app/review_sources/providers/flipkart.py` & `app/review_sources/manager.py`**: Propagated `outcome` and sanitized `diagnostics` across `FlipkartConnector.fetch_via_provider()`, `ReviewSourceManager.fetch_and_normalize()`, and `ReviewSourceManager._error_response()`.
- **`app/main.py`**: Imported `sanitize_dict` in `/api/predict/product-url` and exposed sanitized `outcome` and `diagnostics` in `/api/review-sources/fetch`, `/api/predict/product-url`, and `_analyze_extracted_product_reviews()`.
- **`static/js/app.js`**:
  - Replaced misleading `"No Publicly Accessible Reviews"` titles on `reviews_unavailable` / `404` / `SUCCESS_ZERO_REVIEWS` with **`"No Reviews Returned by Extraction Service"`**, ensured the clear caveat appears alongside safe diagnostic metadata (`Product ID`, `Run Status`, `Dataset`, `Items`, `Duration`), and automatically opened the CSV/XLSX fallback panel on zero-review / failure outcomes.

---

## 3. Tests & Exact Verification Results

Added `test_09_zero_review_outcomes_diagnostics_no_retry_and_variant_fields` in **`test_apify_flipkart_integration.py`** covering mocked valid variant-field reviews, genuine empty dataset (`[]`), Actor failure with zero retries, post-run dataset retrieval failure, non-empty malformed dataset items, invalid URL & blocked responses, secret redaction in diagnostics, and frontend error mapping.

All checks ran **after all final code and test edits**, with zero live Apify calls and zero Apify credits consumed:

- `python -m compileall -q app run_app.py`: **Passed** (`exit code 0`)
- `node --check static/js/app.js`: **Passed** (`exit code 0`)
- Protected ML SHA-256 verification (`19` files vs baseline `protected_hashes.txt`): **`19/19` matched, `0` mismatches**
- SQLite `PRAGMA table_info(analyzed_reviews)`: **`21` columns intact (unchanged)**
- `python -m unittest test_apify_flipkart_integration test_flipkart_url_analysis -v`: **`13` passed, `0` failed, `0` skipped** (`24.226s`)
- `python -m unittest discover -p "test_*.py" -v`: **`102` passed, `0` failed, `0` skipped** (`67.499s`)
- `python -m pytest --ignore=backups -v`: **`117` passed, `0` failed, `0` skipped** (`132.74s`)

---

## 4. Protected Components & Unresolved Items

- **Preserved:** `app/inference.py`, `ReviewShield_Models/`, `55% XGBoost + 45% RoBERTa` weights, `0.54` threshold, SQLite schema, AJIO/Myntra/Mamaearth upload-only connectors, CSV/XLSX fallback, and all non-Flipkart connectors remain untouched/functional.
- **Unresolved / Live Limitation:** Determining why Apify Actor `omkar-cloud/flipkart-reviews-scraper` specifically returned `0` items on live product `WATH6KC78HK5PMZS` (e.g., whether Flipkart served an empty/dynamic review state or Actor-side extraction issue on that URL) requires running an approved live Actor check outside offline tests; zero live Apify calls were executed here per strict cost/safety rules.
