# ReviewShield — AI-Powered Fake Review Intelligence System

ReviewShield is a FastAPI + vanilla HTML/JS web application for detecting potentially deceptive product, app, and business reviews using a dual-stream **55% Tuned XGBoost + 45% Fine-Tuned RoBERTa** ensemble (`0.54` classification threshold), TreeSHAP feature attribution, SQLite audit persistence, and 8-section PDF reporting.

---

## 1. Key Capabilities

- **Single Review Analysis (`/api/predict/single`):** Real-time ensemble scoring, optional BERT/DeBERTa comparisons, TreeSHAP feature contributions, and actual historical reviewer lookup (never fabricated).
- **Bulk Review Analysis (`/api/predict/bulk`):** CSV, `.xlsx`, and `.xls` upload (up to `1,000` rows / `10 MB`) with automatic and manual column mapping, CSV export, and PDF reports.
- **Unified Multi-Platform Product URL Analysis (`/api/predict/product-url`), Capability Registry (`/api/platforms/capabilities`) & Review Sources (`/api/review-sources/*`):** Supports **20 platforms** grouped honestly by verified access tier: **5** `API_AVAILABLE` (`steam`, `apple_app_store`, `wordpress`, `etsy`, `google_maps`), **9** `AUTHORIZED_URL_EXTRACTION` (`flipkart`, `amazon`, `ebay`, `walmart`, `target`, `bestbuy`, `newegg`, `aliexpress`, `google_play`), and **6** `UPLOAD_ONLY` (`ajio`, `myntra`, `mamaearth`, `trustpilot`, `g2`, `yelp`).
- **Minimal Homepage & Separated Analytics Dashboard:** Minimal landing view featuring ReviewShield branding, core description, and three action buttons (**Analyze Single Review**, **Upload Reviews**, **Analyze Product URL**), while **Dashboard** houses all live KPI counters, Chart.js platform/verdict visualizations, the 20-platform capability catalog, recent analysis history, and Light/Dark theme toggle inside one unified dashboard.
- **AJIO, Myntra & Mamaearth (Zero-Cost Upload-Only):** Verified that no free public official review API exists and automated scraping is restricted; integrated strictly as honest `UPLOAD_ONLY` sources with zero paid services and full CSV/XLSX column-mapping support.
- **Flipkart Apify Integration (`omkar-cloud/flipkart-reviews-scraper`):** Direct Apify API v2 adapter retrieving individual Flipkart customer reviews into the existing ML, dashboard, history, and PDF pipeline, with automatic CSV/XLSX fallback.
- **Dashboard, History & Official PDF Reports:** Live SQLite counters, searchable history, and downloadable 8-section PDF audit reports (`/api/prediction/{prediction_id}/pdf`).

---

## 2. Installation & Startup

### Prerequisites
- Python `3.13+`
- Core dependencies: `fastapi`, `uvicorn`, `httpx`, `pandas`, `openpyxl`, `reportlab`, `python-dotenv`, `beautifulsoup4`, `lxml`, `scikit-learn`, `xgboost`, `torch`, `transformers`, `joblib`, `pytest`
- Trained model artifacts in `ReviewShield_Models/`

### Install Dependencies
```powershell
pip install fastapi uvicorn httpx pandas openpyxl reportlab python-dotenv beautifulsoup4 lxml scikit-learn xgboost torch transformers joblib pytest
```

### Environment Configuration
1. Copy `.env.example` to `.env` (`.env` is gitignored and never exposed to frontend JS or API responses):
   ```powershell
   Copy-Item .env.example .env
   ```
2. Core offline features (Single Review, Bulk CSV/XLSX, Dashboard, History, PDF) require **no** API credentials.
3. To enable Flipkart review retrieval via Apify, set your token in `.env`:
   ```env
   APIFY_API_TOKEN=your_apify_token_here
   APIFY_FLIPKART_ACTOR_ID=omkar-cloud/flipkart-reviews-scraper
   ```
   *(Keep `.env.example` strictly as empty placeholders; never commit real tokens.)*

### Start ReviewShield
From the repository root:
```powershell
python run_app.py
```
Or directly via Uvicorn:
```powershell
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```
Open:
- **Web Dashboard:** `http://localhost:8000/`
- **OpenAPI / Swagger Docs:** `http://localhost:8000/docs`
- **Health Check:** `http://localhost:8000/api/health`

---

## 3. Flipkart Apify Integration Guide

### Architecture
- **Adapter:** `app/review_sources/providers/apify_flipkart.py` (`ApifyFlipkartProviderAdapter`)
- **Connector:** `app/review_sources/providers/flipkart.py` (`FlipkartConnector`)
- **Extractor:** `app/extractors/flipkart.py` (`FlipkartReviewExtractor`)
- **API Call:** `POST https://api.apify.com/v2/acts/omkar-cloud~flipkart-reviews-scraper/run-sync-get-dataset-items` authenticated with `Authorization: Bearer <APIFY_API_TOKEN>`.

### Supported Flipkart Inputs
- Direct product URLs: `https://www.flipkart.com/<slug>/p/itm...?pid=<PID>`
- Dedicated review URLs: `https://www.flipkart.com/<slug>/product-reviews/itm...?pid=<PID>`
- Short/share URLs: `https://dl.flipkart.com/s/<code...>` and `https://dl.flipkart.com/dl/...` (resolved strictly within `flipkart.com` domains with SSRF checks)
- Direct validated Flipkart product IDs (`MOB...`, `itm...`, `LST...`) at adapter/extractor level

Non-product Flipkart routes (`/search`, `/account`, `/login`, `/cart`, `/wishlist`, `/checkout`) and arbitrary invalid IDs are rejected before calling Apify.

### Review Limits & Cost Protection
- **Initial Default Limit:** `maxReviewsPerProduct = 20` when no explicit limit is specified (cost-control default).
- **Actor Schema Maximum:** Clamped to `1..200` per sort order (`most_helpful`, `most_recent`, `positive_first`, `negative_first`), matching `omkar-cloud/flipkart-reviews-scraper`.
- **No Auto-Retries on Apify:** Apify calls use `max_retries = 0` to prevent accidental duplicate billing on slow synchronous runs.
- **Account Credit Inspection:** `ApifyFlipkartProviderAdapter().check_account_limits()` queries read-only `GET /v2/users/me/limits` without launching an Actor run.
- **Apify Billing Note:** Apify Free tier provides `$5/month` in non-rollover usage credits (`omkar-cloud/flipkart-reviews-scraper` Pay-Per-Event pricing is ~$0.50 per 1,000 reviews; monitor `/v2/users/me/limits`).

### Analyzing a Flipkart Product & Generating PDFs
1. Open the **Product URL Analysis** tab, paste a Flipkart product URL, and click **Fetch Reviews** (or use **Review Sources** → `POST /api/review-sources/fetch` with `limit` up to `200`).
2. ReviewShield extracts available reviews, runs the untouched **55% XGBoost + 45% RoBERTa (`0.54` threshold)** ensemble, updates Dashboard stats and SQLite History (`POST /api/predict/product-url`), and renders per-review fake/genuine probabilities.
3. Click **PDF** on any analyzed row (in Product URL results or Prediction History) to download the 8-section PDF report (`/api/prediction/{prediction_id}/pdf`).

### CSV / XLSX Fallback & Upload-Only Platforms (AJIO, Myntra, Mamaearth)
If Apify credentials are missing, credits are exhausted, a product returns 0 reviews, or a platform is `UPLOAD_ONLY` (`ajio`, `myntra`, `mamaearth`, `trustpilot`, `g2`, `yelp`), use **Bulk Review Analysis** (or click **Upload Review File (CSV/XLSX)** from the platform card) to upload `.csv`, `.xlsx`, or `.xls` review exports through `/api/predict/bulk` with flexible auto/manual column mapping (`review_text`, `review_title`, `rating`, `reviewer_name`, `reviewer_id`, `review_date`, `verified_purchase`, `helpful_votes`), optional platform attribution (`source = "csv_<platform>"`), and missing metadata preserved as `NULL` / `N/A`.

---

## 4. Known Extraction Limitations & Error Troubleshooting

### Known Flipkart / Apify Limitations
- `omkar-cloud/flipkart-reviews-scraper` extracts **at most 200 reviews per sort order** (default **20** per product in ReviewShield for cost control) — ReviewShield does **not** claim to extract all historical reviews for high-volume products.
- Live dataset items from this Actor **may omit `review_date`, `verified_purchase`, and `helpful_votes`, and do not provide `reviewer_id`**. Missing fields remain `None`/`""` (`N/A` in UI and `NULL` in SQLite) and are never fabricated.
- Title-only reviews (meaningful `review_title` with empty `review_text`) are preserved cleanly and labeled `Title-only review (no body text)` in UI tables and PDFs.
- Extraction depends on third-party Apify Actor availability and Flipkart public availability; ReviewShield never bypasses CAPTCHAs, login walls, or anti-bot restrictions.

### Common Errors & Resolutions
| HTTP / Status | Meaning | Recommended Action |
| :--- | :--- | :--- |
| `400` / `invalid_url` / `invalid_identifier` | Malformed URL, unsupported Flipkart route (`/search`, `/cart`), or invalid product ID | Paste a direct Flipkart `/p/` or `pid=` product URL or valid `dl.flipkart.com/s/...` link |
| `401` / `AUTHENTICATION_FAILED` | Invalid or rejected `APIFY_API_TOKEN` | Verify `APIFY_API_TOKEN` in `.env` (never put real keys in `.env.example`) |
| `402` / `403` `ACCESS_RESTRICTED` | Apify credits exhausted (`402`) or access restricted / CAPTCHA (`403`) | Check Apify `/users/me/limits` billing balance or use CSV/XLSX Upload Fallback |
| `404` / `reviews_unavailable` | Product returned 0 reviews (or short link non-product page) | Confirm the product has customer reviews or upload a CSV/XLSX export |
| `408` / `504` `NETWORK_TIMEOUT` | Apify synchronous run or short-link lookup timed out | Lower requested `limit` (`<= 20`) or retry manually once |
| `429` `RATE_LIMITED` | Upstream rate limit exceeded | Wait before retrying (ReviewShield does not auto-retry `429`) |
| `502` / `extraction_error` | Missing Actor ID (`404` on Actor), malformed JSON, or upstream error | Verify `APIFY_FLIPKART_ACTOR_ID=omkar-cloud/flipkart-reviews-scraper` |
