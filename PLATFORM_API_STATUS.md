# ReviewShield — Platform API & Eligibility Status (All 20 Connectors)

**Audit Date:** 2026-12-10  
**Classifications:** `SUPPORTED` · `SUPPORTED_WITH_APPROVAL` · `RESTRICTED` · `NOT_VERIFIED` · `UNSUPPORTED` · `UPLOAD_ONLY`  
**Unified Registry Tiers (`/api/platforms/capabilities`):** `API_AVAILABLE` (5) · `AUTHORIZED_URL_EXTRACTION` (9) · `UPLOAD_ONLY` (6) · `NOT_AVAILABLE` (0)

---

## 1. Shopping & E-Commerce Platforms

### Amazon (`amazon`)
- **Classification:** Permitted Public HTML/JSON-LD (`RESTRICTED` / anti-bot dependent) | Official API (`UNSUPPORTED` for individual third-party reviews)
- **Official Docs:** Amazon PA-API 5.0 (`https://webservices.amazon.com/paapi5/documentation/`) & SP-API (`https://developer-docs.amazon.com/sp-api/`)
- **Auth & Eligibility:** PA-API 5.0 requires Associate approval; SP-API requires registered Selling Partner credentials. Neither API exposes raw individual customer review lists/text for arbitrary third-party ASINs (PA-API provides aggregate rating/count; SP-API Customer Feedback provides aggregated topic insights for brand/seller accounts).
- **Pagination & Limits:** Permitted public parser reads product/review page HTML when accessible without CAPTCHA/sign-in.
- **Data-Use & CSV Fallback:** Respects `robots`/CAPTCHA/login walls (never bypassed). CSV/XLSX upload fallback enabled.
- **Implementation Status:** `supports_permitted_public=True`, `official_api_implemented=False`.

### Flipkart (`flipkart`)
- **Classification:** Third-Party Apify Provider (`SUPPORTED` when `APIFY_API_TOKEN` is configured; subject to Apify credits and third-party site terms) | Permitted Public HTML (`SUPPORTED` when public page accessible; anti-bot dependent) | Official API (`UNSUPPORTED` for review text)
- **Official Docs & Provider Endpoint:** Flipkart Affiliate API (`https://affiliate.flipkart.com/api-docs`); Direct Apify API v2 (`https://api.apify.com/v2/acts/omkar-cloud~flipkart-reviews-scraper/run-sync-get-dataset-items`)
- **Auth & Eligibility:** `APIFY_API_TOKEN` (`Authorization: Bearer` header, read from `.env`), optional `APIFY_FLIPKART_ACTOR_ID` (defaults to `omkar-cloud/flipkart-reviews-scraper`), optional `REVIEW_PROVIDER_API_KEY` + `FLIPKART_REVIEW_PROVIDER_URL`, and optional `FLIPKART_AFFILIATE_ID`/`FLIPKART_AFFILIATE_TOKEN` (catalog/aggregate ratings only, never customer review text).
- **Pagination & Limits:** Actor `omkar-cloud/flipkart-reviews-scraper` supports up to **200 reviews per sort order** (`maxReviewsPerProduct` in `1..200`); ReviewShield defaults initial calls to **20 reviews per product** for cost protection and disables automatic Apify retries (`max_retries=0`). Resolves `dl.flipkart.com` short links strictly within `flipkart.com` domains with SSRF checks. Live validation retrieved 50 real reviews across 4 products/categories (`review_date`, `verified_purchase`, `helpful_votes`, and `reviewer_id` may be unavailable/omitted by the Actor and are preserved as `None`/`""`, never fabricated).
- **Data-Use & CSV Fallback:** Never bypasses CAPTCHA, login walls, or anti-bot protections. CSV/XLSX upload fallback enabled.
- **Implementation Status:** Direct Apify adapter ([app/review_sources/providers/apify_flipkart.py](app/review_sources/providers/apify_flipkart.py)) + mocked & live-validated (`test_apify_flipkart_integration.py`, `test_flipkart_url_analysis.py`).

### eBay (`ebay`)
- **Classification:** Permitted Public (`RESTRICTED` — live pages commonly return HTTP 403) | Official API (`UNSUPPORTED` for third-party product review text)
- **Official Docs:** eBay Developers Program (`https://developer.ebay.com/develop/apis`)
- **Auth & Eligibility:** `EBAY_CLIENT_ID`, `EBAY_CLIENT_SECRET` (optional placeholders). Trading `GetFeedback` targets seller feedback profiles rather than full product review feeds on arbitrary `/itm/` listings.
- **Pagination & Limits:** Single-request public page parser; returns clear `ACCESS_RESTRICTED` on HTTP 403 with zero ML predictions.
- **Data-Use & CSV Fallback:** CSV/XLSX upload fallback enabled.
- **Implementation Status:** `supports_permitted_public=True`, `official_api_implemented=False`.

### Walmart (`walmart`)
- **Classification:** Permitted Public (`RESTRICTED` — bot/CAPTCHA dependent) | Official API (`SUPPORTED_WITH_APPROVAL` / Partner-only — `NOT_VERIFIED` locally)
- **Official Docs:** Walmart Developer Portal (`https://developer.walmart.com/`)
- **Auth & Eligibility:** `WALMART_CLIENT_ID`, `WALMART_CLIENT_SECRET` (optional placeholders). Affiliate/Marketplace Review APIs require Walmart partner/seller approval.
- **Pagination & Limits:** Permitted public JSON-LD/HTML parser when not blocked by PerimeterX/CAPTCHA.
- **Data-Use & CSV Fallback:** CSV/XLSX upload fallback enabled.
- **Implementation Status:** `supports_permitted_public=True`, `official_api_implemented=False`.

### Target (`target`)
- **Classification:** Permitted Public (`SUPPORTED` / `RESTRICTED` when client-rendered) | Official API (`UNSUPPORTED`)
- **Official Docs:** No public official consumer review API verified (`NOT_VERIFIED`).
- **Auth & Eligibility:** None required for permitted public page parsing; target product pages frequently hydrate reviews dynamically in browser JS.
- **Pagination & Limits:** Single-page JSON-LD/HTML parser; returns `PARTIAL_SUCCESS` when 0 static reviews appear.
- **Data-Use & CSV Fallback:** CSV/XLSX upload fallback enabled.
- **Implementation Status:** `supports_permitted_public=True`, `supports_official_api=False`.

### Best Buy (`bestbuy`)
- **Classification:** Permitted Public (`SUPPORTED` when static/JSON-LD present) | Official API (`UNSUPPORTED` — Best Buy Developer API `UNSUPPORTED`/`NOT_VERIFIED` for full customer review feeds)
- **Official Docs:** Best Buy API Docs (`https://bestbuyapis.github.io/api-documentation/`)
- **Auth & Eligibility:** No public consumer API implemented in ReviewShield.
- **Data-Use & CSV Fallback:** Permitted public JSON-LD/HTML parser + CSV/XLSX upload fallback.
- **Implementation Status:** `supports_permitted_public=True`, `supports_official_api=False`.

### Newegg (`newegg`)
- **Classification:** Permitted Public (`SUPPORTED` when static/JSON-LD present) | Official API (`UNSUPPORTED`)
- **Official Docs:** No public consumer review API verified.
- **Auth & Eligibility:** None; public page parser.
- **Data-Use & CSV Fallback:** CSV/XLSX upload fallback enabled.
- **Implementation Status:** `supports_permitted_public=True`, `supports_official_api=False`.

### AliExpress (`aliexpress`)
- **Classification:** Permitted Public (`RESTRICTED` — anti-bot/login dependent) | Official API (`UNSUPPORTED`)
- **Official Docs:** Dropshipping/Affiliate APIs target commerce/orders rather than open third-party review analysis (`NOT_VERIFIED`).
- **Auth & Eligibility:** None configured; public parser only.
- **Data-Use & CSV Fallback:** CSV/XLSX upload fallback enabled.
- **Implementation Status:** `supports_permitted_public=True`, `supports_official_api=False`.

### Etsy (`etsy`)
- **Classification:** Official Open API v3 (`SUPPORTED_WITH_APPROVAL` — requires approved Etsy Developer Portal app credentials) | Permitted Public (`RESTRICTED` fallback)
- **Official Docs:** Etsy Open API v3 (`https://developers.etsy.com/documentation/reference/`) — `getReviewsByListing`, `getReviewsByShop`, `findShops`.
- **Auth & Eligibility:** `ETSY_API_KEY` (`keystring:shared_secret`, or paired with `ETSY_SHARED_SECRET`) sent via `x-api-key` header. Requires approved Etsy Developer Portal application; public review reads do not require OAuth user tokens.
- **Pagination & Limits:** Documented `limit` (default 25, max `100`) and `offset`; ReviewShield bounds `max_pages` (`1..10`) and respects `review_limit`. Documented public `ListingReview` schema omits `review_title`, `reviewer_name`, `helpful_votes`, and may omit `buyer_user_id` / `transaction_id` (kept null; `verified_purchase` never inferred from missing fields).
- **Data-Use & CSV Fallback:** Separated from public HTML extraction (`mode="official_api"` vs `"permitted_public"`). CSV/XLSX fallback enabled.
- **Implementation Status:** Hardened Official API v3 + unit/integration mocked tests (`test_etsy_official_api.py`).

### AJIO (`ajio`)
- **Classification:** **Unified Capability Tier:** `UPLOAD_ONLY` | Official Public Review API (`UNSUPPORTED` — private B2B/Seller Central only) | Automated Scraping (`RESTRICTED` / Disabled under zero-cost policy) | Manual CSV/XLSX Upload (`SUPPORTED`)
- **Official Portal:** AJIO Business / Reliance Retail Seller Central (no free public consumer review API documented)
- **Auth & Eligibility:** Partner/seller onboarding required for internal merchant portals; no free public API key mechanism exists for arbitrary `ajio.com` product URLs.
- **Zero-Cost Decision & Data Handling:** Strictly `UPLOAD_ONLY` connector (`app/extractors/indian_ecommerce_upload.py`, `app/review_sources/providers/ajio.py`). Validates `ajio.com` product URLs cleanly without making live HTTP requests or invoking paid scrapers/proxies, and directs users to CSV/XLSX review upload (`source="csv_ajio"`).
- **Implementation Status:** `UploadOnlyConnector` (`UPLOAD_ONLY`, `supports_permitted_public=False`, zero paid services).

### Myntra (`myntra`)
- **Classification:** **Unified Capability Tier:** `UPLOAD_ONLY` | Official Public Review API (`UNSUPPORTED` — Myntra Partner Portal / Presto API partner-restricted) | Automated Scraping (`RESTRICTED` / Disabled under zero-cost policy) | Manual CSV/XLSX Upload (`SUPPORTED`)
- **Official Portal:** Myntra Partner Portal / Developer Portal (`mmt-partner` / Presto OMS — no free public customer-review API documented)
- **Auth & Eligibility:** Partner-only operational APIs; customer review listings for arbitrary `myntra.com` URLs have no free public official endpoint and automated scraping conflicts with site protections/terms.
- **Zero-Cost Decision & Data Handling:** Strictly `UPLOAD_ONLY` connector (`app/extractors/indian_ecommerce_upload.py`, `app/review_sources/providers/myntra.py`). Validates `myntra.com` product URLs offline and directs users to CSV/XLSX review upload (`source="csv_myntra"`).
- **Implementation Status:** `UploadOnlyConnector` (`UPLOAD_ONLY`, `supports_permitted_public=False`, zero paid services).

### Mamaearth (`mamaearth`)
- **Classification:** **Unified Capability Tier:** `UPLOAD_ONLY` | Official Public Review API (`UNSUPPORTED` — none documented) | Automated Scraping (`RESTRICTED` / Disabled under zero-cost policy) | Manual CSV/XLSX Upload (`SUPPORTED`)
- **Official Docs / Platform:** `mamaearth.in` (Honasa Consumer D2C storefront; no official public third-party review API documented)
- **Auth & Eligibility:** No public official API for third-party customer review extraction exists; storefront pages use private/anti-bot controls.
- **Zero-Cost Decision & Data Handling:** Strictly `UPLOAD_ONLY` connector (`app/extractors/indian_ecommerce_upload.py`, `app/review_sources/providers/mamaearth.py`). Validates `mamaearth.in` product URLs offline without live network requests and directs users to CSV/XLSX review upload (`source="csv_mamaearth"`).
- **Implementation Status:** `UploadOnlyConnector` (`UPLOAD_ONLY`, `supports_permitted_public=False`, zero paid services).

---

## 2. App Stores & Software Platforms

### Steam (`steam`)
- **Classification:** `SUPPORTED` (Official Public Steamworks API)
- **Official Docs:** Steamworks Web API / User Reviews (`https://partner.steamgames.com/doc/store/getreviews`)
- **Auth & Eligibility:** Public endpoint `https://store.steampowered.com/appreviews/{appid}?json=1` works without `STEAM_API_KEY` (optional key supported).
- **Pagination & Limits:** Cursor-based (`cursor` param); bounded `max_pages` (`1..20`) and `review_limit` early stop; handles `appdetails` title lookup. Missing `persona_name` remains null.
- **Data-Use & CSV Fallback:** Eligible for normal ML inference + SQLite logging; CSV/XLSX fallback enabled.
- **Implementation Status:** Hardened Official API + mocked suite (`test_steam_official_api.py`).

### Apple App Store (`apple_app_store`)
- **Classification:** Official Public RSS API (`SUPPORTED`) | App Store Connect API (`SUPPORTED_WITH_APPROVAL` / not implemented for third-party public URLs)
- **Official Docs:** iTunes RSS Feed (`https://rss.marketingtools.apple.com/`) & App Store Connect API (`https://developer.apple.com/documentation/appstoreconnectapi`)
- **Auth & Eligibility:** Public iTunes customer reviews JSON feed (`itunes.apple.com/{country}/rss/customerreviews/.../json`) needs no credentials. App Store Connect (`APPLE_ISSUER_ID`, `APPLE_KEY_ID`, `APPLE_PRIVATE_KEY`) applies only to developer-owned apps.
- **Pagination & Limits:** Hard Apple RSS cap of **10 pages** per storefront (`max_pages` `1..10`); supports storefront selection (`us`, `gb`, etc.) and `review_limit` early stop.
- **Data-Use & CSV Fallback:** Eligible for normal ML inference + SQLite logging; CSV/XLSX fallback enabled.
- **Implementation Status:** Hardened Official Public RSS API + mocked suite (`test_apple_app_store_official_api.py`).

### WordPress.org Plugins (`wordpress` / `wordpress_plugins`)
- **Classification:** `SUPPORTED` (Official Public Plugin Info v1.2 API + Permitted Public Support Forum Review Pages)
- **Official Docs:** WordPress.org Plugin Info API (`https://codex.wordpress.org/WordPress.org_API`)
- **Auth & Eligibility:** Unauthenticated (`api.wordpress.org/plugins/info/1.2/?action=plugin_information&request[slug]=...`).
- **Pagination & Limits:** API returns plugin metadata + featured reviews HTML; paginated historical reviews fetched from `wordpress.org/support/plugin/{slug}/reviews/page/{page}/` bounded `max_pages` (`1..10`) and `review_limit`. Preserves missing fields (`reviewer_id=None`, missing rating/date=None).
- **Data-Use & CSV Fallback:** Eligible for normal ML inference + SQLite logging; CSV/XLSX fallback enabled.
- **Implementation Status:** Hardened Official API + mocked suite (`test_wordpress_official_api.py`).

### Google Play Store (`google_play`)
- **Classification:** Permitted Public HTML (`SUPPORTED` / layout dependent) | Official Android Publisher API (`SUPPORTED_WITH_APPROVAL` — app owner only, not implemented)
- **Official Docs:** Google Play Developer API `reviews.list` (`https://developers.google.com/android-publisher/api-ref/rest/v3/reviews`)
- **Auth & Eligibility:** Official API requires `GOOGLE_PLAY_SERVICE_ACCOUNT_FILE` for the **app owner's** Google Play Console account (`androidpublisher` OAuth scope); cannot fetch reviews for arbitrary third-party apps.
- **Data-Use & CSV Fallback:** Permitted public page parser + CSV/XLSX upload fallback.
- **Implementation Status:** `supports_permitted_public=True`, `official_api_implemented=False`.

---

## 3. Business & Policy-Gated Review Platforms

### Google Maps / Places (`google_maps` / `google_places`)
- **Classification:** Official API Transient Display (`SUPPORTED_WITH_APPROVAL` — billing + Enterprise + Atmosphere SKU required) | ML Inference & SQLite Persistence (`UNSUPPORTED` / Policy Gated)
- **Official Docs:** Places API (New) (`https://developers.google.com/maps/documentation/places/web-service/place-details`), Maps Platform Terms (`https://cloud.google.com/maps-platform/terms`) Section 3.2.3
- **Auth & Eligibility:** `GOOGLE_PLACES_API_KEY` (`X-Goog-Api-Key`, mandatory `X-Goog-FieldMask`). Requesting `reviews` triggers the **Places API (New) Place Details Enterprise + Atmosphere SKU** (Cloud Billing must be enabled; charges depend on current Google Maps Platform pricing).
- **Review Limits:** Maximum **5 relevance-sorted reviews** per place, **no pagination**.
- **Data-Use Restrictions & Remediation:** Prohibits caching/storing review content, creating derived datasets/ML analyses without explicit permission. ReviewShield keeps `authorAttribution` (`displayName`, `uri`, `photoUri`) and `googleMapsUri` in transient `google_places_attribution` metadata, renders Google Maps attribution/branding in Product URL Analysis & Review Sources UIs, **gates `engine.predict_bulk()`**, and **blocks SQLite `analyzed_reviews` writes** (retaining only exempt `place_id`).
- **Implementation Status:** Hardened Official API + policy gating + frontend attribution (`test_google_places_official_api.py`).

### Trustpilot (`trustpilot`)
- **Classification:** Public HTML (`RESTRICTED` — disabled) | Third-Party Key-Only Ingestion, ML & SQLite Storage (`RESTRICTED` / `UNSUPPORTED` without Partner/Data Solutions + Deletions API) | Manual Authorized CSV/XLSX (`SUPPORTED`)
- **Official Docs:** Trustpilot Developers (`https://developers.trustpilot.com/introduction`, `https://developers.trustpilot.com/data-solutions-get-started`, `https://developers.trustpilot.com/become-an-integration-partner`, `https://developers.trustpilot.com/deletions-api/`)
- **Auth & Eligibility:** Business API requires Trustpilot for Business + API Module (Tier 1: 200k, Tier 2: 1M, Tier 3: unlimited calls/year; recommended `≤ 833 calls / 5 min`). Private endpoints use OAuth 2.0. Data Solutions uses `datasolutions.trustpilot.com` (`Display` max 5 latest vs commercial `Insights`). Trusted Integration Program requires partner application, 5 beta users, Master Partner Agreement, 24h refresh, and 28-day Deletions API sync.
- **Implementation Status:** **Safe-Mode Active** (`test_trustpilot_safe_mode.py`) — public HTML disabled, key-only third-party ingestion blocked (`ACCESS_RESTRICTED`), ML & SQLite gated (`ml_analysis_gated=True`, `persisted_to_db=False`), CSV/XLSX fallback preserved with usage-rights notice.

### G2 (`g2`)
- **Classification:** Public HTML/JSON-LD (`RESTRICTED` — disabled) | Third-Party Token-Only Ingestion, ML & SQLite Storage (`RESTRICTED` / `UNSUPPORTED` without Enterprise + written G2 license) | Manual Authorized CSV/XLSX (`SUPPORTED`)
- **Official Docs:** G2 API Docs (`https://documentation.g2.com/`, `https://data.g2.com/`) & G2 Terms of Use (`https://www.g2.com/`)
- **Auth & Eligibility:** v2 Market Intelligence API (`/api/v2/products/{product_id}/market_intelligence/reviews`) uses G2 Developer Portal OAuth 2.0 (PKCE, `products.reviews.read`) and requires Enterprise vendor entitlements; Cloudflare enforces 100 req/s per IP (`page[size]` up to 250). G2 Terms prohibit automated scraping/caching and explicitly prohibit using G2 content to train, test, validate, evaluate, or build ML/algorithmic products without written G2 consent.
- **Implementation Status:** **Safe-Mode Active** (`test_g2_safe_mode.py`) — public HTML/JSON-LD disabled, token-only ingestion blocked (`ACCESS_RESTRICTED`), ML & SQLite gated, CSV/XLSX fallback preserved with usage-rights notice.

### Yelp (`yelp`)
- **Classification:** Official Yelp Fusion/Places API Excerpt Fetch (`SUPPORTED_WITH_APPROVAL` — requires paid Enhanced+ tier or 30-day trial `YELP_API_KEY`) | ML Inference & Permanent SQLite Storage (`RESTRICTED` / `UNSUPPORTED` — gated) | Public HTML (`UNSUPPORTED` — disabled) | Manual Authorized CSV/XLSX (`SUPPORTED`)
- **Official Docs:** Yelp Developer Docs (`https://docs.developer.yelp.com/`, `https://docs.developer.yelp.com/reference/`)
- **Auth & Eligibility:** `YELP_API_KEY` (`Authorization: Bearer`). Yelp Places API paid tiers (trial: 30-day / 5,000 calls; paid Base omits review excerpts; Enhanced/Premium include ~30k calls/mo, 150k self-serve ceiling). Exact USD list rates & commercial ML terms depend on Yelp's current pricing/Enterprise contracts (**Unverified** for third-party fraud scoring).
- **Review Limits & Restrictions:** `/v3/businesses/{alias}/reviews` returns **at most 3 truncated review excerpts** with **no pagination**. Yelp enforces a **24-hour maximum cache** (no permanent review database; only Business IDs exempt), immediate deletion on key revocation, and mandatory Yelp Display Requirements (logo, stars, `"read more"` links).
- **Implementation Status:** **Safe-Mode / ML & Persistence Gated** (`test_yelp_safe_mode.py`) — HTML scraping disabled, ML & SQLite gated across all routes (`ml_analysis_gated=True`, `persisted_to_db=False`, `yelp_access_mode`), CSV/XLSX fallback preserved with usage-rights notice, no unbacked Yelp branding claims injected.
