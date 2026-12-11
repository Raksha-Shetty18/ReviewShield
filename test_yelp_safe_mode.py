"""
Mocked unit & integration tests for Phase A1 Step 9A & Part 8 Verification:
Yelp Safe-Mode Remediation & Full FastAPI Application Endpoint Checks.

All external HTTP calls use httpx.MockTransport; no live Yelp API calls are made
and no real Yelp credentials or billing quota are consumed.
"""

import io
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app import database as db_module
from app.extractors.base import ApiCredentialMissingError, PlatformAccessRestrictedError
from app.extractors.business_software import YelpReviewExtractor
from app.main import _analyze_extracted_product_reviews, app
from app.review_sources import ConnectorError, ConnectorStatus, ReviewSourceManager, ReviewSourceRegistry
from app.review_sources.config import PLATFORM_CREDENTIAL_SPECS
from app.review_sources.normalizer import UNIFIED_REVIEW_FIELDS

_REAL_HTTPX_CLIENT = httpx.Client


def _mock_client(handler):
    return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler), follow_redirects=True)


class TestYelpSafeModeAndEndpoints(unittest.TestCase):
    def setUp(self):
        self.registry = ReviewSourceRegistry()
        self.manager = ReviewSourceManager(self.registry)

    def test_01_missing_credentials_html_disabled_and_usage_rights_notice(self):
        connector = self.registry.get_connector("yelp")
        ext = YelpReviewExtractor()
        http_calls = 0

        def html_handler(req: httpx.Request) -> httpx.Response:
            nonlocal http_calls
            http_calls += 1
            return httpx.Response(200, text="<html><body>fake yelp html</body></html>")

        self.assertFalse(connector.supports_permitted_public)
        self.assertIn("rights", connector.limitations.lower())
        self.assertIn("rights", PLATFORM_CREDENTIAL_SPECS["yelp"]["notes"].lower())
        self.assertIn("paid", PLATFORM_CREDENTIAL_SPECS["yelp"]["notes"].lower())

        with patch.dict(os.environ, {"YELP_API_KEY": "", "REVIEW_PROVIDER_API_KEY": ""}, clear=False):
            mode_info = ext.assess_access_mode()
            self.assertEqual(mode_info["yelp_access_mode"], "NOT_CONFIGURED")
            self.assertFalse(mode_info["html_extraction_enabled"])
            self.assertFalse(mode_info["ml_analysis_allowed"])
            self.assertFalse(mode_info["db_persistence_allowed"])
            self.assertTrue(mode_info["csv_fallback_available"])

            with self.assertRaises(ConnectorError) as ctx_pub:
                connector.extract_via_permitted_public("https://www.yelp.com/biz/north-india-restaurant")
            self.assertEqual(ctx_pub.exception.status, ConnectorStatus.NOT_CONFIGURED)

            with self.assertRaises(ApiCredentialMissingError) as ctx_ext:
                ext.extract("https://www.yelp.com/biz/north-india-restaurant", client=_mock_client(html_handler))
            self.assertEqual(ctx_ext.exception.required_env_var, "YELP_API_KEY")
            self.assertEqual(http_calls, 0)

            mgr_res = self.manager.fetch_and_normalize(
                "https://www.yelp.com/biz/north-india-restaurant",
                client=_mock_client(html_handler),
            )
            self.assertFalse(mgr_res["success"])
            self.assertEqual(mgr_res["status"], ConnectorStatus.NOT_CONFIGURED.value)
            self.assertTrue(mgr_res["csv_fallback_recommended"])
            self.assertEqual(http_calls, 0)

    def test_02_excerpt_cap_error_handling_and_no_unbacked_branding(self):
        ext = YelpReviewExtractor()
        with patch.dict(os.environ, {"YELP_API_KEY": "yelp_secret_do_not_leak"}, clear=False):
            mode_info = ext.assess_access_mode()
            self.assertEqual(mode_info["yelp_access_mode"], "OFFICIAL_API_GATED")

            # Returns at most 3 excerpts cleanly, keeps normalized schema, adds no Yelp branding claim
            def ok_handler(req: httpx.Request) -> httpx.Response:
                return httpx.Response(
                    200,
                    json={
                        "reviews": [
                            {"id": f"yr_{i}", "rating": 5, "text": f"Excerpt {i} text", "time_created": "2025-11-01 12:00:00", "user": {"id": f"yu_{i}", "name": f"User {i}"}}
                            for i in range(1, 5)
                        ]
                    },
                )

            res = self.manager.fetch_and_normalize(
                "https://www.yelp.com/biz/north-india-restaurant",
                client=_mock_client(ok_handler),
            )
            self.assertTrue(res["success"])
            self.assertEqual(len(res["reviews"]), 3)
            self.assertNotIn("attribution", res["product"])
            self.assertNotIn("yelp_secret_do_not_leak", json.dumps(res))
            for f in UNIFIED_REVIEW_FIELDS:
                self.assertIn(f, res["reviews"][0])

            # 401 -> authentication_required; 403 non-auth -> access_restricted; malformed JSON -> CONNECTION_FAILED
            with self.assertRaises(PlatformAccessRestrictedError) as ctx_401:
                ext.extract(
                    "https://www.yelp.com/biz/north-india-restaurant",
                    client=_mock_client(lambda req: httpx.Response(401, json={"error": {"code": "UNAUTHORIZED_ACCESS_TOKEN"}})),
                )
            self.assertEqual(ctx_401.exception.restriction_type, "authentication_required")

            with self.assertRaises(PlatformAccessRestrictedError) as ctx_403:
                ext.extract(
                    "https://www.yelp.com/biz/north-india-restaurant",
                    client=_mock_client(lambda req: httpx.Response(403, json={"error": {"description": "Plan tier forbidden"}})),
                )
            self.assertEqual(ctx_403.exception.restriction_type, "access_restricted")

            r_bad = self.manager.fetch_and_normalize(
                "https://www.yelp.com/biz/north-india-restaurant",
                client=_mock_client(lambda req: httpx.Response(200, text="not-json")),
            )
            self.assertEqual(r_bad["status"], ConnectorStatus.CONNECTION_FAILED.value)

    def test_03_yelp_ml_and_sqlite_gating_across_all_routes_and_non_yelp_regression(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "yelp_safe_mode.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                client = TestClient(app)

                def yelp_ok(req: httpx.Request) -> httpx.Response:
                    return httpx.Response(
                        200,
                        json={
                            "reviews": [
                                {"id": "y1", "rating": 5, "text": "Warm hospitality.", "time_created": "2025-11-01 18:00:00", "user": {"id": "u1", "name": "Lee"}}
                            ]
                        },
                    )

                # 1. /api/review-sources/fetch with analyze=True gates ML & persists zero rows
                with (
                    patch.dict(os.environ, {"YELP_API_KEY": "yelp_key_123"}, clear=False),
                    patch("httpx.Client", side_effect=lambda **kwargs: _mock_client(yelp_ok)),
                    patch("app.main.get_engine") as mock_engine_fetch,
                ):
                    r_fetch = client.post(
                        "/api/review-sources/fetch",
                        json={"url": "https://www.yelp.com/biz/north-india-restaurant", "analyze": True},
                    )
                mock_engine_fetch.assert_not_called()
                self.assertEqual(r_fetch.status_code, 200)
                bf = r_fetch.json()
                self.assertTrue(bf["ml_analysis_gated"])
                self.assertFalse(bf["persisted_to_db"])
                self.assertEqual(bf["yelp_access_mode"], "OFFICIAL_API_GATED")
                self.assertTrue(bf["csv_fallback_available"])
                self.assertIsNone(bf["analysis"])
                self.assertIn("rights", " ".join(bf["limitations"]).lower())

                # 2. /api/predict/product-url gates ML & returns zero un-branded Yelp rows & writes 0 DB rows
                with (
                    patch.dict(os.environ, {"YELP_API_KEY": "yelp_key_123"}, clear=False),
                    patch("httpx.Client", side_effect=lambda **kwargs: _mock_client(yelp_ok)),
                    patch("app.main.get_engine") as mock_engine_url,
                ):
                    r_url = client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.yelp.com/biz/north-india-restaurant"},
                    )
                mock_engine_url.assert_not_called()
                self.assertEqual(r_url.status_code, 200)
                bu = r_url.json()
                self.assertTrue(bu["ml_analysis_gated"])
                self.assertFalse(bu["persisted_to_db"])
                self.assertEqual(bu["yelp_access_mode"], "OFFICIAL_API_GATED")
                self.assertEqual(bu["analyzed_count"], 0)
                self.assertEqual(bu["results"], [])
                self.assertTrue(bu["csv_fallback_available"])

                # 3. Direct call to _analyze_extracted_product_reviews also enforces Yelp gating
                with patch("app.main.get_engine") as mock_engine_direct:
                    direct_res = _analyze_extracted_product_reviews(
                        {
                            "platform": "yelp",
                            "platform_name": "Yelp",
                            "product": {"product_id": "test-biz"},
                            "reviews": [{"review_id": "y1", "review_text": "Snippet", "rating": 5}],
                        },
                        source="url_yelp",
                    )
                mock_engine_direct.assert_not_called()
                self.assertTrue(direct_res["ml_analysis_gated"])
                self.assertFalse(direct_res["persisted_to_db"])
                self.assertEqual(direct_res["yelp_access_mode"], "OFFICIAL_API_GATED")
                self.assertEqual(direct_res["analyzed_count"], 0)

                # Missing YELP_API_KEY error payload includes explicit access mode + CSV fallback
                with patch.dict(os.environ, {"YELP_API_KEY": ""}, clear=False):
                    r_missing = client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.yelp.com/biz/north-india-restaurant"},
                    )
                self.assertEqual(r_missing.status_code, 503)
                bm = r_missing.json()
                self.assertEqual(bm["yelp_access_mode"], "NOT_CONFIGURED")
                self.assertTrue(bm["ml_analysis_gated"])
                self.assertFalse(bm["persisted_to_db"])
                self.assertTrue(bm["csv_fallback_available"])

                conn = sqlite3.connect(temp_db)
                try:
                    yelp_rows = conn.execute("SELECT COUNT(*) FROM analyzed_reviews").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(yelp_rows, 0)

                # 4. Non-Yelp provider regression: Steam still runs ML and persists to SQLite
                def steam_ok(req: httpx.Request) -> httpx.Response:
                    if "appdetails" in str(req.url):
                        return httpx.Response(200, json={"730": {"success": True, "data": {"name": "CS2"}}})
                    return httpx.Response(
                        200,
                        json={"response": {"success": 1, "cursor": "*", "reviews": [{"recommendationid": "st_y_reg", "review": "Solid servers.", "voted_up": True}]}},
                    )

                with patch("httpx.Client", side_effect=lambda **kwargs: _mock_client(steam_ok)):
                    r_steam = client.post(
                        "/api/predict/product-url",
                        json={"url": "https://store.steampowered.com/app/730/CounterStrike_2/"},
                    )
                self.assertEqual(r_steam.status_code, 200)
                self.assertEqual(r_steam.json()["analyzed_count"], 1)

                conn = sqlite3.connect(temp_db)
                try:
                    steam_rows = conn.execute("SELECT COUNT(*) FROM analyzed_reviews WHERE source = 'url_steam'").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(steam_rows, 1)
            finally:
                db_module.DB_PATH = orig_db

    def test_04_part8_fastapi_endpoints_and_core_workflows_verification(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "part8_endpoints.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                client = TestClient(app)

                # Core GET endpoints
                for path in (
                    "/",
                    "/docs",
                    "/api/health",
                    "/api/supported-platforms",
                    "/api/review-sources",
                    "/api/dashboard/stats",
                    "/api/history",
                    "/api/model-insights",
                    "/api/patterns",
                ):
                    resp = client.get(path)
                    self.assertEqual(resp.status_code, 200, f"{path} failed: {resp.status_code}")

                # Supported platforms count == 20
                self.assertEqual(len(client.get("/api/supported-platforms").json()["platforms"]), 20)
                self.assertEqual(client.get("/api/review-sources").json()["total_platforms"], 20)

                # Review source check & validate-url
                chk = client.post("/api/review-sources/check", json={"platform_id": "steam"})
                self.assertEqual(chk.status_code, 200)
                val = client.post("/api/review-sources/validate-url", json={"url": "https://www.etsy.com/listing/987654321/mug"})
                self.assertEqual(val.status_code, 200)
                self.assertTrue(val.json()["valid"])

                # Single review prediction -> SQLite -> History -> PDF generation
                r_single = client.post(
                    "/api/predict/single",
                    json={
                        "review_title": "Solid build",
                        "review_text": "Works reliably after two months of daily desk use.",
                        "rating": 5.0,
                        "review_date": "2025-11-10",
                    },
                )
                self.assertEqual(r_single.status_code, 200)
                pred_id = r_single.json()["prediction_id"]
                self.assertTrue(pred_id.startswith("PRED_"))

                r_hist_item = client.get(f"/api/prediction/{pred_id}")
                self.assertEqual(r_hist_item.status_code, 200)
                self.assertEqual(r_hist_item.json()["prediction_id"], pred_id)

                r_pdf = client.get(f"/api/prediction/{pred_id}/pdf")
                self.assertEqual(r_pdf.status_code, 200)
                self.assertEqual(r_pdf.headers.get("content-type"), "application/pdf")

                # Bulk CSV upload fallback
                csv_bytes = b'review_title,review_text,rating\n"Good","Comfortable ergonomics.",4\n'
                r_bulk = client.post(
                    "/api/predict/bulk",
                    files={"file": ("authorized_sample.csv", io.BytesIO(csv_bytes), "text/csv")},
                )
                self.assertEqual(r_bulk.status_code, 200)
                self.assertEqual(r_bulk.json()["analyzed_count"], 1)
            finally:
                db_module.DB_PATH = orig_db


if __name__ == "__main__":
    unittest.main()
