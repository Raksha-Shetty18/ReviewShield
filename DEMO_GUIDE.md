# ReviewShield — Project Demonstration & Operations Guide

> **Disclaimer:** Any synthetic reviews or mocked platform extraction responses shown in this guide are strictly **demonstration examples** and must not be represented as genuine external customer reviews. Classification verdicts represent probabilistic ML screening indicators (threshold `0.54` on the `55% XGBoost + 45% RoBERTa` primary ensemble), not definitive legal determinations.

---

## 1. Environment & Startup Instructions

### Prerequisites
- Python `3.13.x` with required libraries installed (`fastapi`, `uvicorn`, `pandas`, `openpyxl`, `reportlab`, `httpx`, `xgboost`, `torch`, `transformers`, `python-dotenv`, `pytest`).
- Pre-trained artifacts present in `ReviewShield_Models/` and local database folder `data/`.

### Environment Variable Setup (Optional Integrations)
1. Copy `.env.example` to `.env` (`.env` is excluded by `.gitignore` and never exposed to the browser or API responses):
   ```powershell
   Copy-Item .env.example .env
   ```
2. Leave credentials empty for core ML workflows (Single Review Analysis, Bulk CSV/XLSX Upload, Dashboard, History, SHAP Explainability, and PDF Audit Reports all run offline using local trained models).
3. Populate provider variables (`APIFY_API_TOKEN`, `STEAM_API_KEY`, `ETSY_API_KEY`, `GOOGLE_PLACES_API_KEY`, `YELP_API_KEY`, `TRUSTPILOT_API_KEY`, `G2_API_TOKEN`, etc.) only in your gitignored `.env` when you hold valid access and usage rights. For Flipkart via Apify, set `APIFY_API_TOKEN` (default actor: `omkar-cloud/flipkart-reviews-scraper`, initial limit `20` reviews/product).

### Exact Commands to Start ReviewShield
From the project root (`C:\Users\Raksha\OneDrive\Desktop\Projects\ReviewShield`):

```powershell
# Recommended launcher (port 8000, configurable via PORT env var)
python run_app.py
```

Or invoke Uvicorn directly:

```powershell
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Then open in your browser:
- **Web Dashboard:** `http://localhost:8000/`
- **Interactive OpenAPI Docs:** `http://localhost:8000/docs`
- **Health Check:** `http://localhost:8000/api/health`

*(Note: Cold startup loads FastAPI, Pandas, and XGBoost initialization before binding — allow ~30 seconds on first launch; RoBERTa lazy-loads on the first ML prediction.)*

---

## 2. Architecture & Active API Routes

- **Frontend (`static/index.html`, `static/js/app.js`, `static/css/style.css`):** Unified SaaS dashboard with a minimal Home landing page (ReviewShield branding, short description, and three action buttons: **Analyze Single Review**, **Upload Reviews**, **Analyze Product URL**), a full **Dashboard** (KPI counters, 4 Chart.js analytics graphs, Platform Workspace & 20-platform filterable catalog, Recent Analysis History, Demo Samples), Single Review Analysis, Bulk Review Analysis, Product URL Analysis, Review Sources, Explainable AI, Behaviour & Patterns, Model Insights, History, and Settings (Light/Dark theme toggle).
- **Core ML Engine (`app/inference.py` — Preserved):** Dual-stream `55% XGBoost + 45% RoBERTa` ensemble (`0.54` threshold), optional BERT/DeBERTa evaluation, real SQLite reviewer history lookup (never fabricated), and TreeSHAP factor explanations.
- **Review Sources Manager & Capabilities (`app/review_sources/`):** `20` modular connectors (`5` `API_AVAILABLE`, `9` `AUTHORIZED_URL_EXTRACTION`, `6` `UPLOAD_ONLY` including AJIO, Myntra, Mamaearth, Trustpilot, G2, Yelp) with SSRF blocking (`localhost`, private IPs), safe redirect resolution, retry limits, secret redaction, 15-field normalization, and deduplication.

| Route | Method | Purpose |
| :--- | :--- | :--- |
| `/` | `GET` | Main ReviewShield web UI |
| `/docs` | `GET` | FastAPI Swagger / OpenAPI specification |
| `/api/health` | `GET` | Health probe (`status`, `app`, `version`) |
| `/api/sample-reviews` | `GET` | Built-in demo review samples |
| `/api/predict/single` | `POST` | Single-review ensemble prediction + SHAP + SQLite log |
| `/api/predict/bulk` | `POST` | CSV/XLSX batch upload (up to `1,000` rows, `10 MB` cap) + SQLite log |
| `/api/export/bulk` | `POST` | Export batch predictions to downloadable CSV |
| `/api/predict/product-url` | `POST` | Auto-detect URL platform, extract accessible reviews, run ML (policy-gated platforms excluded) |
| `/api/predict/amazon-url` | `POST` | Legacy Amazon URL endpoint (shared analysis pipeline) |
| `/api/supported-platforms` | `GET` | Metadata list of the 20 registered platforms |
| `/api/platforms/capabilities` | `GET` | Full 20-platform capability catalog & summary counts |
| `/api/platforms/{platform_id}/capabilities` | `GET` | Capability details for a specific platform |
| `/api/review-sources` | `GET` | Connector configuration statuses (secrets redacted) |
| `/api/review-sources/check` | `POST` | Individual platform readiness check |
| `/api/review-sources/validate-url` | `POST` | URL syntax, platform match, ID extraction & SSRF check |
| `/api/review-sources/fetch` | `POST` | Extract & normalize reviews (optional ML for eligible platforms) |
| `/api/dashboard/stats` | `GET` | Live SQLite dashboard counters & recent activity |
| `/api/history` | `GET` | Paginated (`limit` `1..200`, `offset >= 0`) & searchable prediction history |
| `/api/prediction/{pred_id}` | `GET` | Single prediction details & persisted explanation JSON |
| `/api/prediction/{pred_id}/pdf` | `GET` | Downloadable 8-section official PDF audit report |
| `/api/model-insights` | `GET` | Validation benchmark & held-out test metrics |
| `/api/patterns` | `GET` | Empirical dataset behavioral/temporal pattern metrics |

---

## 3. Step-by-Step Demonstration Workflow

1. **Start & Open Application:** Launch `python run_app.py` and navigate to `http://localhost:8000/`. Confirm the Home hero screen loads cleanly.
2. **Analyze a Genuine-Looking Sample Review (Demo):**
   - Open **Single Review Analysis** -> click **Load Sample** (or select a balanced, detailed sample from Dashboard demo cards, e.g., `"Solid performance with a few ergonomic caveats"`, 4 stars, detailed battery/cable tradeoffs).
   - Click **Run Multi-Model Prediction**. Observe the gauge verdict, complementary probability bar, XGBoost vs RoBERTa breakdown, and reviewer history status.
3. **Analyze a Synthetic Fake Review (Demo):**
   - Enter a synthetic promotional burst sample (for demonstration only), e.g., Title: `"AMAZING PRODUCT MUST BUY NOW!!!"`, Text: `"This is hands down the greatest product on the planet!! 1000% better than anything else. Buy it immediately five stars!!"`, Rating: `5`, Reviewer ID: `"AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ"`.
   - Submit and show that both textual markers and known historical reviewer context contribute without inventing missing data.
4. **Inspect SHAP Explanations:**
   - Click **Inspect TreeSHAP Signals ->** (switches to **Explainable AI** tab).
   - Review the Dynamic Natural-Language Summary, XGBoost Feature Contribution bar chart, Key TF-IDF Terms, and Textual / Behavioural / Temporal tables (note TreeSHAP explains XGBoost features only, not transformer attention weights).
5. **Upload Sample CSV / Analyze AJIO, Myntra & Mamaearth (Upload-Only):**
   - Open **Dashboard** and click **AJIO**, **Myntra**, or **Mamaearth** in the **Platform Integrations & Availability** catalog (or Platform Workspace) to observe `Upload Only` status directing users to **Upload CSV / XLSX Reviews**.
   - Open **Bulk Review Analysis** -> click **Download CSV Template** (or upload an AJIO/Myntra/Mamaearth CSV/XLSX export), select optional `platform_id`, confirm auto/manual columns in **Map Dataset Columns** (including optional `Reviewer Name`, `Verified Purchase`, `Helpful Votes`), and click **Start Batch Analysis**.
   - Review batch counts, fake/genuine percentages, filter/search/rating sort controls, and click **Download CSV** or **PDF** to export predictions.
6. **Demonstrate a Permitted / Official Public URL Workflow:**
   - Open **Review Sources** (or filter `API Available` on **Dashboard**) to inspect all 20 platform connector cards, configuration badges, and limitations.
   - To run offline with mocked responses (recommended for deterministic demos), run `pytest test_unified_platforms.py` or `python -m unittest test_steam_official_api.py` — or, when online and permitted, enter a public **Steam** (`https://store.steampowered.com/app/620/Portal_2/`), **Apple App Store** (`https://apps.apple.com/us/app/slack/id618783545`), or **WordPress.org** (`https://wordpress.org/plugins/akismet/`) URL in **Product URL Analysis** / **Review Sources** and click **Fetch Reviews**.
7. **Demonstrate a Restricted / Policy-Gated Provider (Safe-Mode):**
   - Enter a **Trustpilot** (`https://www.trustpilot.com/review/example.com`), **G2** (`https://www.g2.com/products/example/reviews`), **Yelp** (`https://www.yelp.com/biz/example`), or **Google Maps / Places** URL.
   - Point out the explicit Safe-Mode / policy-gating explanation (`ml_analysis_gated=True`, `persisted_to_db=False`) and the **CSV Fallback** workflow notice requiring proper usage rights for uploaded datasets.
8. **Open Dashboard, Prediction History & Generate PDF Report:**
   - Open **Dashboard** to confirm total analyzed counts, verdict doughnut chart, and recent SQLite activity updated live.
   - Open **Prediction History**, filter or inspect any prediction (`Inspect` modal shows scores and natural-language summary), and click **PDF** to download the formal 8-section PDF audit report.
