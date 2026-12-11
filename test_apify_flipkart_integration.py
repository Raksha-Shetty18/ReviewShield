"""
Mocked unit & integration tests for direct Apify API integration for Flipkart reviews
(`omkar-cloud/flipkart-reviews-scraper` via `APIFY_API_TOKEN`).

All HTTP calls use httpx.MockTransport and isolated temporary SQLite databases.
Zero live Apify Actor runs are executed; zero credits are consumed.
"""

import io
import json
import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import pandas as pd
from fastapi.testclient import TestClient

import app.database as db_module
from app.extractors.base import (
    InvalidIdentifierError,
    PlatformAccessRestrictedError,
    PlatformExtractionError,
    PlatformRateLimitError,
    PlatformReviewsUnavailableError,
    PlatformTimeoutError,
    UnsafeRedirectError,
)
from app.extractors.flipkart import FlipkartReviewExtractor
from app.main import app
from app.review_sources.base import ConnectorError, ConnectorStatus
from app.review_sources.config import check_platform_credentials
from app.review_sources.providers.apify_flipkart import (
    DEFAULT_APIFY_MAX_REVIEWS,
    ApifyFlipkartProviderAdapter,
    resolve_actor_path_id,
)
from app.review_sources.providers.flipkart import FlipkartConnector

BASE_DIR = Path(__file__).resolve().parent
_REAL_HTTPX_CLIENT = httpx.Client


def _mock_httpx_client(handler):
    return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler), follow_redirects=True)


class TestApifyFlipkartIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_01_actor_id_and_verified_input_schema_and_limits(self):
        self.assertEqual(
            resolve_actor_path_id("omkar-cloud/flipkart-reviews-scraper"),
            "omkar-cloud~flipkart-reviews-scraper",
        )
        with self.assertRaises(PlatformExtractionError):
            resolve_actor_path_id("../../bad/actor")

        # Default initial limit is 20 reviews per product
        default_payload = ApifyFlipkartProviderAdapter.build_actor_input(["MOBHQV9YCUG4ZQZK"])
        self.assertEqual(
            default_payload,
            {
                "products": ["MOBHQV9YCUG4ZQZK"],
                "sortBy": "most_helpful",
                "maxReviewsPerProduct": DEFAULT_APIFY_MAX_REVIEWS,
            },
        )
        self.assertEqual(default_payload["maxReviewsPerProduct"], 20)

        # Clamping bounds [1, 200] & sort fallback
        clamped_high = ApifyFlipkartProviderAdapter.build_actor_input(
            ["https://www.flipkart.com/item/p/itm1234567890"],
            sort_by="invalid_sort",
            max_reviews_per_product=500,
        )
        self.assertEqual(clamped_high["sortBy"], "most_helpful")
        self.assertEqual(clamped_high["maxReviewsPerProduct"], 200)

        clamped_low = ApifyFlipkartProviderAdapter.build_actor_input(
            ["MOBHQV9YCUG4ZQZK"],
            sort_by="most_recent",
            max_reviews_per_product=0,
        )
        self.assertEqual(clamped_low["sortBy"], "most_recent")
        self.assertEqual(clamped_low["maxReviewsPerProduct"], 1)

    def test_02_accepts_urls_short_links_and_product_ids_with_ssrf_checks(self):
        adapter = ApifyFlipkartProviderAdapter()

        # Direct Flipkart product IDs accepted
        for pid in ("MOBHQV9YCUG4ZQZK", "itm1234567890", "LSTMOBG6VF5Q82T3X9MABCDEF"):
            resolved = adapter.resolve_flipkart_target(pid)
            self.assertEqual(resolved["product_id"], pid)
            self.assertEqual(resolved["apify_product_arg"], pid)

        # Arbitrary / SSRF / unsupported inputs rejected cleanly
        for bad in (
            "arbitraryid",
            "1234567890",
            "http://127.0.0.1/p/itm1234567890",
            "https://evil.example.com/p/itm1234567890",
            "https://www.flipkart.com/search?q=earbuds&pid=MOBHQV9YCUG4ZQZK",
        ):
            with self.assertRaises((InvalidIdentifierError, UnsafeRedirectError, Exception)):
                adapter.resolve_flipkart_target(bad)

        # Short link resolved cleanly strictly within flipkart.com before calling Apify
        def _short_handler(req: httpx.Request) -> httpx.Response:
            if req.url.host == "dl.flipkart.com":
                return httpx.Response(
                    302,
                    headers={"Location": "https://www.flipkart.com/phone/p/itm9988776655?pid=MOBHQV9YCUG4ZQZK"},
                )
            return httpx.Response(200, text="<html></html>")

        resolved_short = adapter.resolve_flipkart_target(
            "https://dl.flipkart.com/s/tOg9!GNNNN",
            client=_mock_httpx_client(_short_handler),
        )
        self.assertEqual(resolved_short["product_id"], "MOBHQV9YCUG4ZQZK")
        self.assertIn("flipkart.com", resolved_short["apify_product_arg"])

        # Short link redirecting outside Flipkart rejected
        with self.assertRaises(UnsafeRedirectError):
            adapter.resolve_flipkart_target(
                "https://dl.flipkart.com/s/tOg9!GNNNN",
                client=_mock_httpx_client(
                    lambda req: httpx.Response(302, headers={"Location": "https://evil.example.org/phish"})
                ),
            )

    def test_03_normalization_missing_fields_and_deduplication(self):
        raw_items = [
            {
                "review_id": "apify_rev_1",
                "product_id": "NKCHG828UGZNG9XV",
                "product_title": "Crystal Necklace Set",
                "product_url": "https://www.flipkart.com/necklace/p/itm3d33c65122cc0?pid=NKCHG828UGZNG9XV",
                "rating": 5,
                "title": "Very elegant finish",
                "text": "Gifted this to my sister and the clasp feels durable for daily wear.",
                "author": "Aarav Sharma",
                "is_certified_buyer": True,
                "date": "2026-11-18",
                "helpful_votes": 14,
            },
            # Duplicate by review_id
            {
                "review_id": "apify_rev_1",
                "rating": 5,
                "title": "Very elegant finish",
                "text": "Gifted this to my sister and the clasp feels durable for daily wear.",
            },
            # Missing author, rating, verified_purchase, helpful_votes, review_id, date
            {
                "title": "Decent budget option",
                "text": "Average packaging but the clasp locks nicely without tarnishing.",
            },
            # Same short text but different reviewer & date (must NOT be deduplicated)
            {
                "title": "Decent budget option",
                "text": "Average packaging but the clasp locks nicely without tarnishing.",
                "author": "Meera K.",
                "date": "2026-11-19",
                "rating": 4,
            },
            # Aggregate rating only (must be ignored)
            {
                "is_aggregate_rating": True,
                "title": "4.5 ★",
                "text": "4.5",
                "rating": 4.5,
            },
            # Malformed non-dict entry
            "bad_item",
        ]

        normalized, meta = ApifyFlipkartProviderAdapter.normalize_dataset_items(
            raw_items,
            fallback_product_id="NKCHG828UGZNG9XV",
        )
        self.assertEqual(len(normalized), 3)
        self.assertEqual(meta["duplicates_removed"], 1)
        self.assertEqual(meta["malformed_skipped"], 2)
        self.assertEqual(meta["product_title"], "Crystal Necklace Set")

        r0 = normalized[0]
        self.assertEqual(r0["review_id"], "apify_rev_1")
        self.assertEqual(r0["reviewer_name"], "Aarav Sharma")
        self.assertEqual(r0["reviewer_id"], "")  # never fabricated from author
        self.assertTrue(r0["verified_purchase"])
        self.assertEqual(r0["helpful_votes"], 14)
        self.assertEqual(r0["review_date"], "2026-11-18")
        self.assertEqual(r0["source_platform"], "flipkart")

        r1 = normalized[1]
        self.assertEqual(r1["reviewer_name"], "")
        self.assertEqual(r1["reviewer_id"], "")
        self.assertIsNone(r1["rating"])
        self.assertIsNone(r1["verified_purchase"])
        self.assertIsNone(r1["helpful_votes"])
        self.assertEqual(r1["review_date"], "")

    def test_04_secret_redaction_and_error_handling_and_limits(self):
        fake_token = "apify_api_SECRET_NEVER_EXPOSE_987654321"
        adapter = ApifyFlipkartProviderAdapter()

        # Missing token
        with patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False):
            with self.assertRaises(PlatformExtractionError) as ctx_missing:
                adapter.fetch_reviews("MOBHQV9YCUG4ZQZK")
            self.assertEqual(ctx_missing.exception.error_code, "api_credential_missing")

            cred = check_platform_credentials("flipkart")
            self.assertFalse(cred["has_official_api_credentials"])

        # Token set: has_official_api_credentials MUST stay False (third-party provider)
        with patch.dict(os.environ, {"APIFY_API_TOKEN": fake_token}, clear=False):
            cred = check_platform_credentials("flipkart")
            self.assertFalse(cred["has_official_api_credentials"])
            self.assertTrue(cred["has_provider_api_key"])
            self.assertNotIn(fake_token, json.dumps(cred))

            conn = FlipkartConnector()
            self.assertEqual(conn.select_access_method(), "third_party_provider")
            self.assertNotIn(fake_token, json.dumps(conn.get_status()))

            fk_url = "https://www.flipkart.com/item/p/itm1234567890?pid=MOBHQV9YCUG4ZQZK"

            # Verify Bearer header used and token NEVER in query string
            captured_headers = {}
            captured_query = ""

            def _capture_401(req: httpx.Request) -> httpx.Response:
                nonlocal captured_headers, captured_query
                captured_headers = dict(req.headers)
                captured_query = str(req.url.query)
                return httpx.Response(401, json={"error": {"message": f"Invalid token {fake_token}"}})

            with self.assertRaises(ConnectorError) as ctx_401:
                conn.fetch_reviews(fk_url, client=_mock_httpx_client(_capture_401))
            self.assertEqual(ctx_401.exception.status, ConnectorStatus.AUTHENTICATION_FAILED)
            self.assertEqual(captured_headers.get("authorization"), f"Bearer {fake_token}")
            self.assertNotIn(fake_token, captured_query)
            self.assertNotIn(fake_token, ctx_401.exception.message)

            # Error codes: 402 credits exhausted, 403 forbidden, 429 rate limited, 408 timeout
            for code, expected in (
                (402, ConnectorStatus.ACCESS_RESTRICTED),
                (403, ConnectorStatus.ACCESS_RESTRICTED),
                (429, ConnectorStatus.RATE_LIMITED),
                (408, ConnectorStatus.NETWORK_TIMEOUT),
            ):
                with self.assertRaises(ConnectorError) as ctx_err:
                    conn.fetch_reviews(
                        fk_url,
                        client=_mock_httpx_client(lambda r, c=code: httpx.Response(c, json={"error": {"message": "err"}})),
                    )
                self.assertEqual(ctx_err.exception.status, expected)

            # HTTP 404 Actor not found
            with self.assertRaises(PlatformExtractionError) as ctx_404:
                adapter.fetch_reviews(
                    "MOBHQV9YCUG4ZQZK",
                    api_token=fake_token,
                    client=_mock_httpx_client(lambda r: httpx.Response(404, json={"error": {"message": "Actor not found"}})),
                )
            self.assertEqual(ctx_404.exception.status_code, 502)

            # ReadTimeout & malformed JSON
            def _timeout_handler(req: httpx.Request):
                raise httpx.ReadTimeout("timed out", request=req)

            with self.assertRaises(PlatformTimeoutError):
                adapter.fetch_reviews("MOBHQV9YCUG4ZQZK", api_token=fake_token, client=_mock_httpx_client(_timeout_handler))

            with self.assertRaises(PlatformExtractionError):
                adapter.fetch_reviews(
                    "MOBHQV9YCUG4ZQZK",
                    api_token=fake_token,
                    client=_mock_httpx_client(lambda r: httpx.Response(200, text="<html>not json</html>")),
                )

            # Empty dataset items -> PlatformReviewsUnavailableError on extractor / PARTIAL_SUCCESS on connector
            with self.assertRaises(PlatformReviewsUnavailableError):
                adapter.fetch_reviews(
                    "MOBHQV9YCUG4ZQZK",
                    api_token=fake_token,
                    client=_mock_httpx_client(lambda r: httpx.Response(201, json=[])),
                )
            conn_empty = conn.fetch_reviews(
                fk_url,
                client=_mock_httpx_client(lambda r: httpx.Response(201, json=[])),
            )
            self.assertEqual(conn_empty["connector_status"], ConnectorStatus.PARTIAL_SUCCESS.value)
            self.assertEqual(conn_empty["reviews"], [])

            # Read-only account limits check
            limits = adapter.check_account_limits(
                api_token=fake_token,
                client=_mock_httpx_client(
                    lambda r: httpx.Response(
                        200,
                        json={
                            "data": {
                                "monthlyUsageCycle": {"startAt": "2026-12-10T00:00:00Z"},
                                "limits": {"maxMonthlyUsageUsd": 5, "maxConcurrentActorJobs": 5},
                                "current": {"monthlyUsageUsd": 0.25},
                            }
                        },
                    )
                ),
            )
            self.assertEqual(limits["remaining_monthly_credits_usd"], 4.75)

    def test_05_end_to_end_ml_sqlite_dashboard_pdf_and_csv_fallback(self):
        fake_token = "apify_api_TEST_E2E_TOKEN_12345"
        captured_posts = []

        apify_dataset = [
            {
                "review_id": "fk_apify_r1",
                "product_id": "ACCG6VF5Q82T3X9M",
                "product_title": "SoundMax Wireless Earbuds",
                "product_url": "https://www.flipkart.com/soundmax/p/itm9988776655?pid=ACCG6VF5Q82T3X9M",
                "rating": 5,
                "title": "BEST EARBUDS EVER BUY IMMEDIATELY!!!",
                "text": "Amazing miracle product!! Five stars guaranteed, buy now!!",
                "author": "PromoUser",
                "is_certified_buyer": False,
                "date": "2026-12-01",
                "helpful_votes": 0,
            },
            {
                "review_id": "fk_apify_r2",
                "product_id": "ACCG6VF5Q82T3X9M",
                "product_title": "SoundMax Wireless Earbuds",
                "rating": 4,
                "title": "Good battery for office calls",
                "text": "Mic clarity is steady indoors and battery gives around five hours per charge. Ear tips fit well.",
                "author": "Rohan D.",
                "is_certified_buyer": True,
                "date": "2026-11-28",
                "helpful_votes": 6,
            },
        ]

        def _apify_handler(req: httpx.Request) -> httpx.Response:
            if req.url.host == "dl.flipkart.com":
                return httpx.Response(
                    302,
                    headers={"Location": "https://www.flipkart.com/soundmax/p/itm9988776655?pid=ACCG6VF5Q82T3X9M"},
                )
            if req.url.host == "api.apify.com":
                body = json.loads(req.content.decode("utf-8"))
                captured_posts.append({"url": str(req.url), "body": body})
                return httpx.Response(201, json=apify_dataset)
            return httpx.Response(404, text="Unexpected")

        tmpdir = tempfile.TemporaryDirectory()
        orig_db = db_module.DB_PATH
        db_module.DB_PATH = os.path.join(tmpdir.name, "apify_flipkart_e2e.db")
        db_module.init_db()
        try:
            with patch.dict(
                os.environ,
                {
                    "APIFY_API_TOKEN": fake_token,
                    "APIFY_FLIPKART_ACTOR_ID": "omkar-cloud/flipkart-reviews-scraper",
                },
                clear=False,
            ):
                # 1. /api/review-sources reports Flipkart configured cleanly without exposing token
                r_sources = self.client.get("/api/review-sources")
                self.assertEqual(r_sources.status_code, 200)
                self.assertNotIn(fake_token, r_sources.text)

                # 2. /api/review-sources/fetch uses Apify Actor -> normalizes -> runs ML without DB insert
                with patch(
                    "app.review_sources.providers.flipkart.httpx.Client",
                    side_effect=lambda *a, **kw: _mock_httpx_client(_apify_handler),
                ):
                    r_fetch = self.client.post(
                        "/api/review-sources/fetch",
                        json={"url": "https://dl.flipkart.com/s/tOg9!GNNNN", "analyze": True},
                    )
                self.assertEqual(r_fetch.status_code, 200, r_fetch.text)
                fb = r_fetch.json()
                self.assertTrue(fb["success"])
                self.assertEqual(fb["access_mode"], "third_party_provider")
                self.assertEqual(fb["review_count"], 2)
                self.assertEqual(fb["analysis"]["analyzed_count"], 2)
                self.assertFalse(fb["persisted_to_db"])
                self.assertNotIn(fake_token, r_fetch.text)
                self.assertEqual(captured_posts[-1]["body"]["maxReviewsPerProduct"], 20)
                self.assertEqual(captured_posts[-1]["body"]["sortBy"], "most_helpful")
                self.assertIn("omkar-cloud~flipkart-reviews-scraper/run-sync-get-dataset-items", captured_posts[-1]["url"])

                # 3. /api/predict/product-url -> Apify -> XGBoost+RoBERTa -> SQLite -> Dashboard -> History -> PDF
                with patch(
                    "app.review_sources.providers.apify_flipkart.httpx.Client",
                    side_effect=lambda *a, **kw: _mock_httpx_client(_apify_handler),
                ):
                    r_purl = self.client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.flipkart.com/soundmax/p/itm9988776655?pid=ACCG6VF5Q82T3X9M"},
                    )
                self.assertEqual(r_purl.status_code, 200, r_purl.text)
                pb = r_purl.json()
                self.assertEqual(pb["platform"], "flipkart")
                self.assertEqual(pb["analyzed_count"], 2)
                self.assertEqual(pb["fake_count"] + pb["genuine_count"], 2)
                self.assertNotIn(fake_token, r_purl.text)

                pred_id = pb["results"][0]["prediction_id"]
                self.assertEqual(self.client.get("/api/dashboard/stats").json()["total_analyzed"], 2)
                self.assertEqual(self.client.get(f"/api/history?search={pred_id}").json()["total"], 1)
                pdf_resp = self.client.get(f"/api/prediction/{pred_id}/pdf")
                self.assertEqual(pdf_resp.status_code, 200)
                self.assertTrue(pdf_resp.content.startswith(b"%PDF-"))

                # 4. CSV/XLSX fallback continues to work cleanly when Apify fails or is unavailable
                buf = io.BytesIO()
                pd.DataFrame(
                    [
                        {
                            "review_title": "Good strap",
                            "review_text": "Solid stitching and comfortable clasp for daily use.",
                            "rating": 4,
                            "product_id": "ACCG6VF5Q82T3X9M",
                        }
                    ]
                ).to_csv(buf, index=False)
                buf.seek(0)
                r_csv = self.client.post("/api/predict/bulk", files={"file": ("fallback.csv", buf, "text/csv")})
                self.assertEqual(r_csv.status_code, 200)
                self.assertEqual(r_csv.json()["analyzed_count"], 1)
        finally:
            db_module.DB_PATH = orig_db
            tmpdir.cleanup()

    def test_06_post_audit_no_date_fabrication_title_only_and_error_responses(self):
        fake_token = "apify_api_AUDIT_SECRET_554433"
        # Dataset mirroring real live test quirks:
        # 1) missing review_date (must remain null/empty in DB, never fabricated as today)
        # 2) title-only review with empty review_text body
        audit_dataset = [
            {
                "review_id": "fk_audit_r1",
                "product_id": "SWSGHQBYGSVDJJU2",
                "product_title": "KOTTY Women Sweatshirt",
                "rating": 5,
                "title": "Super comfy cotton sweatshirt",
                "text": "",
                "author": "Priya S.",
                "is_certified_buyer": True,
                "date": None,
                "helpful_votes": 2,
            },
            {
                "review_id": "fk_audit_r2",
                "product_id": "SWSGHQBYGSVDJJU2",
                "product_title": "KOTTY Women Sweatshirt",
                "rating": 4,
                "title": "Warm winter layer",
                "text": "Fleece lining feels soft and stitching held up cleanly after one wash.",
                "author": "Neha K.",
                "is_certified_buyer": True,
                "date": "",
                "helpful_votes": 0,
            },
        ]

        tmpdir = tempfile.TemporaryDirectory()
        orig_db = db_module.DB_PATH
        db_module.DB_PATH = os.path.join(tmpdir.name, "apify_post_audit.db")
        db_module.init_db()
        try:
            with patch.dict(os.environ, {"APIFY_API_TOKEN": fake_token}, clear=False):
                # 1. /api/predict/product-url preserves missing review_date as None in SQLite & handles title-only body
                with patch(
                    "app.review_sources.providers.apify_flipkart.httpx.Client",
                    side_effect=lambda *a, **kw: _mock_httpx_client(
                        lambda req: httpx.Response(201, json=audit_dataset)
                    ),
                ):
                    r_purl = self.client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.flipkart.com/sweatshirt/p/itm3229454d8e39b?pid=SWSGHQBYGSVDJJU2"},
                    )
                self.assertEqual(r_purl.status_code, 200, r_purl.text)
                pb = r_purl.json()
                self.assertEqual(pb["total_extracted"], 2)
                self.assertEqual(pb["analyzed_count"], 2)
                self.assertEqual(pb["results"][0]["review_title"], "Super comfy cotton sweatshirt")
                self.assertEqual(pb["results"][0]["review_text"], "")
                self.assertEqual(pb["results"][0]["review_date"], "")

                pred_id_title_only = pb["results"][0]["prediction_id"]
                saved_record = db_module.get_prediction_by_id(pred_id_title_only)
                self.assertIsNotNone(saved_record)
                self.assertIsNone(saved_record["review_date"])

                hist = self.client.get(f"/api/history?search={pred_id_title_only}").json()
                self.assertEqual(hist["total"], 1)
                self.assertIsNone(hist["records"][0]["review_date"])

                pdf_resp = self.client.get(f"/api/prediction/{pred_id_title_only}/pdf")
                self.assertEqual(pdf_resp.status_code, 200)
                self.assertTrue(pdf_resp.content.startswith(b"%PDF-"))

                # 2. Single-review submission with missing date also keeps review_date None in SQLite
                r_single = self.client.post(
                    "/api/predict/single",
                    json={
                        "review_title": "Good fabric",
                        "review_text": "",
                        "rating": 5.0,
                        "review_date": None,
                        "product_id": "SWSGHQBYGSVDJJU2",
                    },
                )
                self.assertEqual(r_single.status_code, 200, r_single.text)
                single_saved = db_module.get_prediction_by_id(r_single.json()["prediction_id"])
                self.assertIsNone(single_saved["review_date"])

                # 3. Exhausted credits (HTTP 402) & empty dataset ([]) on /api/predict/product-url -> sanitized + CSV fallback
                with patch(
                    "app.review_sources.providers.apify_flipkart.httpx.Client",
                    side_effect=lambda *a, **kw: _mock_httpx_client(
                        lambda req: httpx.Response(402, json={"error": {"message": f"Usage limit exceeded for {fake_token}"}})
                    ),
                ):
                    r_402 = self.client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.flipkart.com/sweatshirt/p/itm3229454d8e39b?pid=SWSGHQBYGSVDJJU2"},
                    )
                self.assertEqual(r_402.status_code, 403)
                self.assertTrue(r_402.json()["csv_fallback_available"])
                self.assertNotIn(fake_token, r_402.text)

                with patch(
                    "app.review_sources.providers.apify_flipkart.httpx.Client",
                    side_effect=lambda *a, **kw: _mock_httpx_client(
                        lambda req: httpx.Response(201, json=[])
                    ),
                ):
                    r_empty = self.client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.flipkart.com/sweatshirt/p/itm3229454d8e39b?pid=SWSGHQBYGSVDJJU2"},
                    )
                self.assertEqual(r_empty.status_code, 404)
                self.assertEqual(r_empty.json()["error_code"], "reviews_unavailable")
                self.assertTrue(r_empty.json()["csv_fallback_available"])

            # 4. Frontend JS audit check: no fabricated today date on Inspect or blank singleDate, and title-only display present
            app_js = (BASE_DIR / "static" / "js" / "app.js").read_text(encoding="utf-8")
            self.assertNotIn('document.getElementById("singleDate").value = item.review_date || new Date().toISOString().split("T")[0]', app_js)
            self.assertNotIn('review_date: document.getElementById("singleDate").value || new Date().toISOString().split("T")[0]', app_js)
            self.assertIn("Title-only review (no body text)", app_js)
        finally:
            db_module.DB_PATH = orig_db
            tmpdir.cleanup()

    def test_07_phase3_extraction_reliability_edge_cases_limits_and_log_redaction(self):
        fake_token = "apify_api_PHASE3_SECRET_TOKEN_XYZ"
        adapter = ApifyFlipkartProviderAdapter()

        # 1. Malformed URLs & unsupported routes on Flipkart
        for bad_url in (
            "",
            "   ",
            "not-a-valid-url",
            "ftp://www.flipkart.com/item/p/itm1234567890",
            "https://www.flipkart.com",
            "https://www.flipkart.com/search?q=laptop&pid=MOBHQV9YCUG4ZQZK",
            "https://www.flipkart.com/account/orders?pid=MOBHQV9YCUG4ZQZK",
            "https://www.flipkart.com/cart",
            "https://www.flipkart.com/login?ret=/p/itm1234567890",
            "https://www.flipkart.com/p/arbitraryword",
        ):
            r_val = self.client.post("/api/review-sources/validate-url", json={"url": bad_url})
            self.assertEqual(r_val.status_code, 200)
            self.assertFalse(r_val.json()["valid"], msg=f"Unexpectedly validated {bad_url}")

            r_purl = self.client.post("/api/predict/product-url", json={"url": bad_url})
            self.assertIn(r_purl.status_code, (400, 422), msg=f"Expected 400/422 for {bad_url}")

        # 2. SSRF URLs blocked cleanly
        for ssrf_url in (
            "http://127.0.0.1/p/itm1234567890",
            "http://localhost:8000/p/itm1234567890",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.1/p/itm1234567890",
        ):
            with self.assertRaises(UnsafeRedirectError):
                adapter.resolve_flipkart_target(ssrf_url)

        # 3. Short link presenting 403 or CAPTCHA must fail transparently without bypass
        with self.assertRaises(PlatformAccessRestrictedError):
            adapter.resolve_flipkart_target(
                "https://dl.flipkart.com/s/N_aIzFuuuN",
                client=_mock_httpx_client(lambda req: httpx.Response(403, text="Forbidden")),
            )
        with self.assertRaises(PlatformAccessRestrictedError):
            adapter.resolve_flipkart_target(
                "https://dl.flipkart.com/s/N_aIzFuuuN",
                client=_mock_httpx_client(lambda req: httpx.Response(200, text="<html>Please verify you are human</html>")),
            )

        # 4. Malformed records (bool rating/helpful_votes/verified, rating-only, missing all fields)
        malformed_items = [
            None,
            123,
            {"rating": 5, "title": "", "text": ""},  # empty text & title -> skipped
            {"rating": "4.2 ★", "title": "4.2 ★", "text": ""},  # bare rating -> skipped
            {
                "id": "rev_bool_test",
                "title": "Solid material",
                "text": "",
                "rating": True,  # bool must NEVER become 1.0
                "helpful_votes": True,  # bool must NEVER become 1
                "is_certified_buyer": "maybe",  # ambiguous must stay None
                "author": None,
                "date": None,
            },
        ]
        norm_mal, meta_mal = adapter.normalize_dataset_items(malformed_items, fallback_product_id="SWSGHQBYGSVDJJU2")
        self.assertEqual(len(norm_mal), 1)
        self.assertEqual(meta_mal["malformed_skipped"], 4)
        self.assertIsNone(norm_mal[0]["rating"])
        self.assertIsNone(norm_mal[0]["helpful_votes"])
        self.assertIsNone(norm_mal[0]["verified_purchase"])
        self.assertEqual(norm_mal[0]["reviewer_name"], "")
        self.assertEqual(norm_mal[0]["reviewer_id"], "")
        self.assertEqual(norm_mal[0]["review_date"], "")

        # 5. Pagination/limit forwarding (maxReviewsPerProduct + trimming) & log redaction
        captured_requests = []
        many_items = [
            {
                "review_id": f"fk_lim_{i}",
                "title": f"Title {i}",
                "text": f"Detailed review number {i} covering battery and build quality.",
                "rating": 4,
            }
            for i in range(1, 15)
        ]

        class _ListHandler(logging.Handler):
            def __init__(self):
                super().__init__()
                self.records = []

            def emit(self, record):
                self.records.append(self.format(record))

        log_handler = _ListHandler()
        rs_logger = logging.getLogger("reviewshield")
        rs_logger.addHandler(log_handler)
        try:
            with patch.dict(os.environ, {"APIFY_API_TOKEN": fake_token}, clear=False):
                def _lim_handler(req: httpx.Request) -> httpx.Response:
                    if req.url.host == "api.apify.com":
                        captured_requests.append(json.loads(req.content.decode("utf-8")))
                        return httpx.Response(201, json=many_items)
                    return httpx.Response(404, text="Unexpected")

                with patch(
                    "app.review_sources.providers.flipkart.httpx.Client",
                    side_effect=lambda *a, **kw: _mock_httpx_client(_lim_handler),
                ):
                    r_lim = self.client.post(
                        "/api/review-sources/fetch",
                        json={
                            "url": "https://www.flipkart.com/boat-airdopes/p/itmadef9567d9591?pid=ACCHEYBV7QZDRZ2Y",
                            "limit": 5,
                            "max_pages": 3,
                            "analyze": False,
                        },
                    )
                self.assertEqual(r_lim.status_code, 200, r_lim.text)
                lim_body = r_lim.json()
                self.assertEqual(lim_body["review_count"], 5)
                self.assertEqual(captured_requests[-1]["maxReviewsPerProduct"], 5)
                self.assertNotIn(fake_token, r_lim.text)

                # All missing fields in ReviewSourceManager normalized output stay None
                r0 = lim_body["reviews"][0]
                self.assertIsNone(r0["reviewer_id"])
                self.assertIsNone(r0["reviewer_name"])
                self.assertIsNone(r0["review_date"])
                self.assertIsNone(r0["verified_purchase"])
                self.assertIsNone(r0["helpful_votes"])

                # Trigger sanitized 401/request-error log and confirm token NEVER appears in logs
                with patch(
                    "app.review_sources.providers.flipkart.httpx.Client",
                    side_effect=lambda *a, **kw: _mock_httpx_client(
                        lambda req: httpx.Response(401, json={"error": {"message": f"bad {fake_token}"}})
                    ),
                ):
                    r_401 = self.client.post(
                        "/api/review-sources/fetch",
                        json={"url": "https://www.flipkart.com/boat-airdopes/p/itmadef9567d9591?pid=ACCHEYBV7QZDRZ2Y"},
                    )
                self.assertEqual(r_401.status_code, 401)
                self.assertNotIn(fake_token, r_401.text)
                for rec_msg in log_handler.records:
                    self.assertNotIn(fake_token, rec_msg)

                # Non-JSON error response & timeout on /api/predict/product-url -> clean 502 / 504 + csv fallback
                with patch(
                    "app.review_sources.providers.apify_flipkart.httpx.Client",
                    side_effect=lambda *a, **kw: _mock_httpx_client(
                        lambda req: httpx.Response(500, text=f"Server Error {fake_token}")
                    ),
                ):
                    r_502 = self.client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.flipkart.com/boat-airdopes/p/itmadef9567d9591?pid=ACCHEYBV7QZDRZ2Y"},
                    )
                self.assertEqual(r_502.status_code, 502)
                self.assertNotIn(fake_token, r_502.text)
                self.assertTrue(r_502.json()["csv_fallback_available"])
        finally:
            rs_logger.removeHandler(log_handler)

    def test_08_phase4_and_5_pdf_large_text_ui_metadata_and_history_persistence(self):
        from app.report_generator import build_pdf_report

        # 1. PDF handles Flipkart title-only review, missing metadata, and very long review body safely
        pdf_title_only = build_pdf_report(
            {
                "prediction_id": "PRED_FK_TITLE_ONLY",
                "batch_id": "BATCH_FK_1",
                "source": "url_flipkart",
                "review_title": "Great fit for winter",
                "review_text": "",
                "rating": 5.0,
                "review_date": None,
                "reviewer_id": "",
                "product_id": "SWSGHQBYGSVDJJU2",
                "ensemble_prediction": "Potentially Genuine",
                "ensemble_fake_prob": 0.22,
                "ensemble_genuine_prob": 0.78,
                "xgb_fake_prob": 0.20,
                "roberta_fake_prob": 0.24,
                "has_reviewer_history": False,
            }
        )
        self.assertTrue(pdf_title_only.getvalue().startswith(b"%PDF-"))

        long_body = ("Very durable mixer grinder motor and stainless jars. " * 250).strip()
        pdf_long = build_pdf_report(
            {
                "prediction_id": "PRED_FK_LONG",
                "batch_id": "BATCH_FK_1",
                "source": "url_flipkart",
                "review_title": "Detailed 6-month usage report",
                "review_text": long_body,
                "rating": 4.0,
                "review_date": None,
                "reviewer_id": "",
                "product_id": "MIXGRDJVGGR5SXHM",
                "ensemble_prediction": "Potentially Genuine",
                "ensemble_fake_prob": 0.18,
                "ensemble_genuine_prob": 0.82,
                "xgb_fake_prob": 0.15,
                "roberta_fake_prob": 0.22,
                "has_reviewer_history": False,
            }
        )
        self.assertTrue(pdf_long.getvalue().startswith(b"%PDF-"))

        # 2. Failed extractions NEVER write history rows; successful batch persists cleanly across init_db restart
        fake_token = "apify_api_PHASE4_5_TEST_TOKEN"
        dataset_25 = [
            {
                "review_id": f"fk_p4_{i}",
                "product_id": "MIXGRDJVGGR5SXHM",
                "product_title": "V-Guard Citius 750 W Mixer",
                "rating": 5 if i % 2 == 0 else 4,
                "title": f"Mixer review {i}",
                "text": f"Grinding blades work cleanly for spices and batter prep on run {i}.",
                "author": f"Buyer {i}" if i % 3 != 0 else "",
                "date": None,
            }
            for i in range(1, 21)
        ]

        tmpdir = tempfile.TemporaryDirectory()
        orig_db = db_module.DB_PATH
        db_module.DB_PATH = os.path.join(tmpdir.name, "apify_phase4_5.db")
        db_module.init_db()
        try:
            with patch.dict(os.environ, {"APIFY_API_TOKEN": fake_token}, clear=False):
                with patch(
                    "app.review_sources.providers.apify_flipkart.httpx.Client",
                    side_effect=lambda *a, **kw: _mock_httpx_client(lambda req: httpx.Response(403, json={"error": {"message": "denied"}})),
                ):
                    r_fail = self.client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.flipkart.com/v-guard/p/itm70ee0ce284a8c?pid=MIXGRDJVGGR5SXHM"},
                    )
                self.assertEqual(r_fail.status_code, 403)
                self.assertEqual(self.client.get("/api/dashboard/stats").json()["total_analyzed"], 0)
                self.assertEqual(self.client.get("/api/history").json()["total"], 0)

                with patch(
                    "app.review_sources.providers.apify_flipkart.httpx.Client",
                    side_effect=lambda *a, **kw: _mock_httpx_client(lambda req: httpx.Response(201, json=dataset_25)),
                ):
                    r_ok = self.client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.flipkart.com/v-guard/p/itm70ee0ce284a8c?pid=MIXGRDJVGGR5SXHM"},
                    )
                self.assertEqual(r_ok.status_code, 200, r_ok.text)
                body_ok = r_ok.json()
                self.assertEqual(body_ok["analyzed_count"], 20)
                self.assertEqual(body_ok["fake_count"] + body_ok["genuine_count"], 20)

                # Simulate app restart re-running init_db() against persistent SQLite file
                db_module.init_db()
                self.assertEqual(self.client.get("/api/dashboard/stats").json()["total_analyzed"], 20)
                hist = self.client.get("/api/history?limit=50").json()
                self.assertEqual(hist["total"], 20)
                pred_ids = [rec["prediction_id"] for rec in hist["records"]]
                self.assertEqual(len(pred_ids), len(set(pred_ids)))
        finally:
            db_module.DB_PATH = orig_db
            tmpdir.cleanup()

        # 3. Frontend Phase 4 metadata, double-submit guard, and zero token checks
        app_js = (BASE_DIR / "static" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("let amazonUrlInFlight = false;", app_js)
        self.assertIn("Reviewer:", app_js)
        self.assertIn("Helpful votes:", app_js)
        self.assertIn("overflow-wrap:anywhere", app_js)
        self.assertNotIn("apify_api_", app_js)

    def test_09_zero_review_outcomes_diagnostics_no_retry_and_variant_fields(self):
        fake_token = "apify_api_ZERO_DIAG_SECRET_999"
        wat_url = "https://www.flipkart.com/demo-watch/p/itm0011223344?pid=WATH6KC78HK5PMZS"
        adapter = ApifyFlipkartProviderAdapter()

        # 1. Actor returns valid reviews with variant field names (no accidental filtering)
        variant_items = [
            {
                "reviewId": "VAR_1",
                "reviewTitle": "Sleek watch design",
                "comment": "Looks stylish on the wrist and keeps accurate time daily.",
                "stars": 5,
                "authorName": "Ankit",
                "verifiedPurchase": True,
                "helpfulCount": 2,
                "createdAt": "2026-12-02",
            },
            {
                "id": "VAR_2",
                "summary": "Decent",
                "review": "Good strap quality.",
                "score": 4,
            },
        ]
        res_valid = adapter.fetch_reviews(
            wat_url,
            api_token=fake_token,
            client=_mock_httpx_client(
                lambda req: httpx.Response(
                    201,
                    headers={"X-Apify-Run-Status": "SUCCEEDED", "X-Apify-Dataset-Id": "ds_ok_1"},
                    json=variant_items,
                )
            ),
        )
        self.assertEqual(res_valid["outcome"], "SUCCESS_WITH_REVIEWS")
        self.assertEqual(len(res_valid["reviews"]), 2)
        diag_ok = res_valid["diagnostics"]
        self.assertEqual(diag_ok["outcome"], "SUCCESS_WITH_REVIEWS")
        self.assertEqual(diag_ok["actor_run_status"], "SUCCEEDED")
        self.assertEqual(diag_ok["dataset_id"], "ds_ok_1")
        self.assertEqual(diag_ok["dataset_retrieval_status"], "RETRIEVED")
        self.assertEqual(diag_ok["dataset_item_count"], 2)
        self.assertEqual(diag_ok["normalized_review_count"], 2)
        self.assertEqual(diag_ok["product_id"], "WATH6KC78HK5PMZS")
        self.assertIsNotNone(diag_ok["extraction_duration_ms"])
        self.assertNotIn(fake_token, json.dumps(res_valid))

        # 2. Actor returns genuine empty dataset ([]) -> SUCCESS_ZERO_REVIEWS (not claiming product has no public reviews)
        call_counts_empty = {"n": 0}

        def _empty_handler(req: httpx.Request) -> httpx.Response:
            call_counts_empty["n"] += 1
            return httpx.Response(
                201,
                headers={"X-Apify-Run-Status": "SUCCEEDED", "X-Apify-Dataset-Id": "ds_empty_1"},
                json=[],
            )

        with patch.dict(os.environ, {"APIFY_API_TOKEN": fake_token}, clear=False), patch(
            "app.review_sources.providers.apify_flipkart.httpx.Client",
            side_effect=lambda *a, **kw: _mock_httpx_client(_empty_handler),
        ):
            r_zero = self.client.post("/api/predict/product-url", json={"url": wat_url})
            self.assertEqual(call_counts_empty["n"], 1)  # Zero automatic retries
            self.assertEqual(r_zero.status_code, 404)
            z_body = r_zero.json()
            self.assertEqual(z_body["outcome"], "SUCCESS_ZERO_REVIEWS")
            self.assertEqual(z_body["error_code"], "reviews_unavailable")
            self.assertTrue(z_body["csv_fallback_available"])
            self.assertIn(
                "No reviews were returned by the review extraction service for this product. "
                "This does not necessarily mean the product has no customer reviews.",
                z_body["detail"],
            )
            self.assertNotIn("No Publicly Accessible Reviews", z_body["detail"])
            self.assertEqual(z_body["diagnostics"]["outcome"], "SUCCESS_ZERO_REVIEWS")
            self.assertEqual(z_body["diagnostics"]["actor_run_status"], "SUCCEEDED")
            self.assertEqual(z_body["diagnostics"]["dataset_retrieval_status"], "EMPTY")
            self.assertEqual(z_body["diagnostics"]["dataset_item_count"], 0)
            self.assertEqual(z_body["diagnostics"]["product_id"], "WATH6KC78HK5PMZS")
            self.assertNotIn(fake_token, json.dumps(z_body))

            # /api/review-sources/fetch also surfaces SUCCESS_ZERO_REVIEWS & safe diagnostics
            call_counts_empty["n"] = 0
            r_rs_zero = self.client.post("/api/review-sources/fetch", json={"url": wat_url, "analyze": False})
            self.assertEqual(call_counts_empty["n"], 1)
            self.assertEqual(r_rs_zero.status_code, 200)
            rs_z_body = r_rs_zero.json()
            self.assertEqual(rs_z_body["outcome"], "SUCCESS_ZERO_REVIEWS")
            self.assertTrue(rs_z_body["csv_fallback_recommended"])
            self.assertEqual(rs_z_body["diagnostics"]["dataset_item_count"], 0)

        # 3. Actor run fails (run status FAILED envelope, single attempt only)
        fail_calls = {"n": 0}

        def _actor_failed(req: httpx.Request) -> httpx.Response:
            fail_calls["n"] += 1
            return httpx.Response(201, json={"data": {"status": "FAILED", "defaultDatasetId": "ds_fail_1"}})

        with patch.dict(os.environ, {"APIFY_API_TOKEN": fake_token}, clear=False), patch(
            "app.review_sources.providers.apify_flipkart.httpx.Client",
            side_effect=lambda *a, **kw: _mock_httpx_client(_actor_failed),
        ):
            r_af = self.client.post("/api/predict/product-url", json={"url": wat_url})
        self.assertEqual(fail_calls["n"], 1)  # Zero automatic retries on failure
        self.assertEqual(r_af.status_code, 502)
        af_body = r_af.json()
        self.assertEqual(af_body["outcome"], "ACTOR_FAILED")
        self.assertEqual(af_body["error_code"], "actor_failed")
        self.assertEqual(af_body["diagnostics"]["actor_run_status"], "FAILED")
        self.assertTrue(af_body["csv_fallback_available"])

        # 4. Dataset retrieval fails after Actor SUCCEEDED
        def _ds_fail_handler(req: httpx.Request) -> httpx.Response:
            if "/datasets/ds_broken_99/items" in str(req.url):
                return httpx.Response(500, json={"error": {"message": f"Dataset storage error {fake_token}"}})
            return httpx.Response(201, json={"data": {"status": "SUCCEEDED", "defaultDatasetId": "ds_broken_99"}})

        with patch.dict(os.environ, {"APIFY_API_TOKEN": fake_token}, clear=False), patch(
            "app.review_sources.providers.apify_flipkart.httpx.Client",
            side_effect=lambda *a, **kw: _mock_httpx_client(_ds_fail_handler),
        ):
            r_ds_fail = self.client.post("/api/predict/product-url", json={"url": wat_url})
        self.assertEqual(r_ds_fail.status_code, 502)
        ds_body = r_ds_fail.json()
        self.assertEqual(ds_body["outcome"], "DATASET_RETRIEVAL_FAILED")
        self.assertEqual(ds_body["error_code"], "dataset_retrieval_failed")
        self.assertEqual(ds_body["diagnostics"]["actor_run_status"], "SUCCEEDED")
        self.assertEqual(ds_body["diagnostics"]["dataset_retrieval_status"], "FAILED")
        self.assertEqual(ds_body["diagnostics"]["dataset_id"], "ds_broken_99")
        self.assertNotIn(fake_token, json.dumps(ds_body))

        # 5. Actor returns non-empty dataset of malformed/unrecognized objects -> INVALID_ACTOR_RESPONSE (NOT zero reviews)
        malformed_dataset = [{"foo": "bar"}, {"is_aggregate_rating": True, "rating": 4.4}]
        with patch.dict(os.environ, {"APIFY_API_TOKEN": fake_token}, clear=False), patch(
            "app.review_sources.providers.apify_flipkart.httpx.Client",
            side_effect=lambda *a, **kw: _mock_httpx_client(lambda req: httpx.Response(201, json=malformed_dataset)),
        ):
            r_bad_items = self.client.post("/api/predict/product-url", json={"url": wat_url})
        self.assertEqual(r_bad_items.status_code, 502)
        bi_body = r_bad_items.json()
        self.assertEqual(bi_body["outcome"], "INVALID_ACTOR_RESPONSE")
        self.assertEqual(bi_body["error_code"], "invalid_actor_response")
        self.assertEqual(bi_body["diagnostics"]["dataset_item_count"], 2)
        self.assertEqual(bi_body["diagnostics"]["normalized_review_count"], 0)
        self.assertTrue(bi_body["csv_fallback_available"])

        # 6. Invalid product URL -> INVALID_PRODUCT_URL; Blocked response -> EXTRACTION_BLOCKED
        r_bad_url = self.client.post(
            "/api/predict/product-url",
            json={"url": "https://www.flipkart.com/search?q=watch"},
        )
        self.assertEqual(r_bad_url.status_code, 400)
        self.assertIn(r_bad_url.json()["error_code"], ("invalid_identifier", "invalid_url"))

        with patch.dict(os.environ, {"APIFY_API_TOKEN": fake_token}, clear=False), patch(
            "app.review_sources.providers.apify_flipkart.httpx.Client",
            side_effect=lambda *a, **kw: _mock_httpx_client(lambda req: httpx.Response(403, json={"error": {"message": "blocked"}})),
        ):
            r_blk = self.client.post("/api/predict/product-url", json={"url": wat_url})
        self.assertEqual(r_blk.status_code, 403)
        self.assertEqual(r_blk.json()["outcome"], "EXTRACTION_BLOCKED")
        self.assertTrue(r_blk.json()["csv_fallback_available"])

        # 7. Frontend JS does not show misleading "No Publicly Accessible Reviews" for reviews_unavailable/404
        app_js = (BASE_DIR / "static" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("No Reviews Returned by Extraction Service", app_js)
        self.assertNotIn('reviews_unavailable: "No Publicly Accessible Reviews"', app_js)
        self.assertIn("SUCCESS_ZERO_REVIEWS", app_js)


if __name__ == "__main__":
    unittest.main()
