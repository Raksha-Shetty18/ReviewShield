"""
Mocked unit & integration tests for Phase A1 Step 7A:
Trustpilot Safe-Mode Remediation.

Covers:
- Missing Trustpilot credentials (NOT_CONFIGURED + CSV fallback)
- Unverified access restrictions when TRUSTPILOT_API_KEY is set alone (ACCESS_RESTRICTED)
- AUTHENTICATION_REQUIRED handling on HTTP 401
- Public HTML fallback disabled (no trustpilot.com HTML scraping)
- ML inference gated & SQLite persistence gated (zero rows written to analyzed_reviews)
- Manual CSV/XLSX fallback availability & usage-rights notice
- Non-Trustpilot provider regression behavior & unchanged review schema
"""

import io
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app import database as db_module
from app.extractors.base import ApiCredentialMissingError, PlatformAccessRestrictedError
from app.extractors.business_software import TrustpilotReviewExtractor
from app.main import app
from app.review_sources import ConnectorError, ConnectorStatus, ReviewSourceManager, ReviewSourceRegistry
from app.review_sources.config import PLATFORM_CREDENTIAL_SPECS
from app.review_sources.normalizer import UNIFIED_REVIEW_FIELDS

_REAL_HTTPX_CLIENT = httpx.Client


def _mock_client(handler):
    return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler), follow_redirects=True)


class TestTrustpilotSafeMode(unittest.TestCase):
    def setUp(self):
        self.registry = ReviewSourceRegistry()
        self.manager = ReviewSourceManager(self.registry)

    def test_01_missing_credentials_and_html_fallback_disabled(self):
        connector = self.registry.get_connector("trustpilot")
        ext = TrustpilotReviewExtractor()
        http_calls = 0

        def html_handler(req: httpx.Request) -> httpx.Response:
            nonlocal http_calls
            http_calls += 1
            return httpx.Response(200, text="<html><body>fake dom</body></html>")

        self.assertFalse(connector.supports_permitted_public)
        self.assertIn("Safe-Mode", connector.limitations)
        self.assertIn("usage rights", PLATFORM_CREDENTIAL_SPECS["trustpilot"]["notes"].lower())

        with patch.dict(os.environ, {"TRUSTPILOT_API_KEY": "", "REVIEW_PROVIDER_API_KEY": ""}, clear=False):
            mode_info = ext.assess_access_mode()
            self.assertEqual(mode_info["trustpilot_access_mode"], "NOT_CONFIGURED")
            self.assertFalse(mode_info["html_extraction_enabled"])
            self.assertFalse(mode_info["ml_analysis_allowed"])
            self.assertFalse(mode_info["db_persistence_allowed"])
            self.assertTrue(mode_info["csv_fallback_available"])

            with self.assertRaises(ConnectorError) as ctx_pub:
                connector.extract_via_permitted_public("https://www.trustpilot.com/review/example.com")
            self.assertEqual(ctx_pub.exception.status, ConnectorStatus.NOT_CONFIGURED)

            with self.assertRaises(ApiCredentialMissingError) as ctx_ext:
                ext.extract("https://www.trustpilot.com/review/example.com", client=_mock_client(html_handler))
            self.assertEqual(ctx_ext.exception.required_env_var, "TRUSTPILOT_API_KEY")
            self.assertEqual(http_calls, 0)

            mgr_res = self.manager.fetch_and_normalize(
                "https://www.trustpilot.com/review/example.com",
                client=_mock_client(html_handler),
            )
            self.assertFalse(mgr_res["success"])
            self.assertEqual(mgr_res["status"], ConnectorStatus.NOT_CONFIGURED.value)
            self.assertTrue(mgr_res["csv_fallback_recommended"])
            self.assertEqual(mgr_res["reviews"], [])
            self.assertEqual(http_calls, 0)

    def test_02_unverified_api_key_is_restricted_and_auth_errors_mapped(self):
        ext = TrustpilotReviewExtractor()
        http_calls = 0

        def unexpected_handler(req: httpx.Request) -> httpx.Response:
            nonlocal http_calls
            http_calls += 1
            return httpx.Response(200, json={})

        with patch.dict(os.environ, {"TRUSTPILOT_API_KEY": "single_tp_key_only"}, clear=False):
            mode_info = ext.assess_access_mode()
            self.assertEqual(mode_info["trustpilot_access_mode"], "ACCESS_RESTRICTED")
            self.assertTrue(mode_info["csv_fallback_available"])

            # TRUSTPILOT_API_KEY alone does not authorize third-party review ingestion
            with self.assertRaises(PlatformAccessRestrictedError) as ctx_ext:
                ext.extract("https://www.trustpilot.com/review/example.com", client=_mock_client(unexpected_handler))
            self.assertEqual(ctx_ext.exception.status_code, 403)
            self.assertEqual(ctx_ext.exception.restriction_type, "access_restricted")
            self.assertEqual(http_calls, 0)

            mgr_res = self.manager.fetch_and_normalize(
                "https://www.trustpilot.com/review/example.com",
                client=_mock_client(unexpected_handler),
            )
            self.assertFalse(mgr_res["success"])
            self.assertEqual(mgr_res["status"], ConnectorStatus.ACCESS_RESTRICTED.value)
            self.assertTrue(mgr_res["csv_fallback_recommended"])
            self.assertEqual(mgr_res["reviews"], [])
            self.assertEqual(http_calls, 0)

            # Explicit HTTP 401 on official API client method raises AUTHENTICATION_REQUIRED restriction_type
            with self.assertRaises(PlatformAccessRestrictedError) as ctx_401:
                ext._fetch_via_official_api(
                    _mock_client(lambda req: httpx.Response(401, json={"fault": "unauthorized"})),
                    "example.com",
                    "bad_key",
                    {"product_id": "example.com"},
                )
            self.assertEqual(ctx_401.exception.restriction_type, "authentication_required")

    def test_03_endpoints_enforce_safe_mode_gate_ml_and_block_sqlite_persistence(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "tp_safe_mode.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                client = TestClient(app)

                # 1. Missing key -> /api/review-sources/fetch returns NOT_CONFIGURED + csv_fallback_available
                with patch.dict(os.environ, {"TRUSTPILOT_API_KEY": ""}, clear=False):
                    r_fetch_missing = client.post(
                        "/api/review-sources/fetch",
                        json={"url": "https://www.trustpilot.com/review/example.com", "analyze": True},
                    )
                self.assertEqual(r_fetch_missing.status_code, 503)
                b_missing = r_fetch_missing.json()
                self.assertEqual(b_missing["status"], ConnectorStatus.NOT_CONFIGURED.value)
                self.assertEqual(b_missing["trustpilot_access_mode"], "NOT_CONFIGURED")
                self.assertTrue(b_missing["csv_fallback_available"])
                self.assertTrue(b_missing["ml_analysis_gated"])
                self.assertFalse(b_missing["persisted_to_db"])
                self.assertIsNone(b_missing["analysis"])

                # 2. Unverified key -> /api/predict/product-url & /api/review-sources/fetch return ACCESS_RESTRICTED
                with (
                    patch.dict(os.environ, {"TRUSTPILOT_API_KEY": "unverified_tp_key"}, clear=False),
                    patch("app.main.get_engine") as mock_engine_1,
                ):
                    r_url_restricted = client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.trustpilot.com/review/example.com"},
                    )
                    r_fetch_restricted = client.post(
                        "/api/review-sources/fetch",
                        json={"url": "https://www.trustpilot.com/review/example.com", "analyze": True},
                    )
                mock_engine_1.assert_not_called()

                self.assertEqual(r_url_restricted.status_code, 403)
                bu = r_url_restricted.json()
                self.assertEqual(bu["error_code"], "access_restricted")
                self.assertEqual(bu["trustpilot_access_mode"], "ACCESS_RESTRICTED")
                self.assertTrue(bu["csv_fallback_available"])
                self.assertTrue(bu["ml_analysis_gated"])
                self.assertFalse(bu["persisted_to_db"])

                self.assertEqual(r_fetch_restricted.status_code, 403)
                bf = r_fetch_restricted.json()
                self.assertEqual(bf["status"], ConnectorStatus.ACCESS_RESTRICTED.value)
                self.assertEqual(bf["trustpilot_access_mode"], "ACCESS_RESTRICTED")
                self.assertTrue(bf["csv_fallback_available"])
                self.assertTrue(bf["ml_analysis_gated"])
                self.assertIsNone(bf["analysis"])

                # 3. Defense-in-depth: even if extractor/manager mocks return reviews, ML & SQLite stay gated
                mocked_extracted = {
                    "platform": "trustpilot",
                    "platform_name": "Trustpilot",
                    "product": {"product_id": "example.com", "title": "Example Co"},
                    "reviews": [
                        {
                            "review_id": "tp_1",
                            "review_title": "Good",
                            "review_text": "Fast shipping and clear communication.",
                            "rating": 5.0,
                            "reviewer_name": "Alex",
                            "reviewer_id": "",
                            "review_date": "2025-11-01",
                            "verified_purchase": True,
                            "helpful_votes": 1,
                            "source_platform": "trustpilot",
                            "product_id": "example.com",
                        }
                    ],
                }
                with (
                    patch("app.main.extract_product_reviews_from_url", return_value=mocked_extracted),
                    patch("app.main.get_engine") as mock_engine_2,
                ):
                    r_gated_url = client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.trustpilot.com/review/example.com"},
                    )
                mock_engine_2.assert_not_called()
                self.assertEqual(r_gated_url.status_code, 200)
                bg = r_gated_url.json()
                self.assertTrue(bg["ml_analysis_gated"])
                self.assertFalse(bg["persisted_to_db"])
                self.assertEqual(bg["analyzed_count"], 0)
                self.assertEqual(bg["results"], [])
                self.assertTrue(bg["csv_fallback_available"])

                # Verify SQLite analyzed_reviews has zero Trustpilot rows
                conn = sqlite3.connect(temp_db)
                try:
                    tp_rows = conn.execute("SELECT COUNT(*) FROM analyzed_reviews").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(tp_rows, 0)

                # 4. CSV fallback endpoint still works for authorized user uploads
                csv_bytes = b'review_title,review_text,rating\n"Solid","Sturdy product arrived intact.",5\n'
                r_csv = client.post(
                    "/api/predict/bulk",
                    files={"file": ("user_authorized.csv", io.BytesIO(csv_bytes), "text/csv")},
                )
                self.assertEqual(r_csv.status_code, 200)
                self.assertEqual(r_csv.json()["analyzed_count"], 1)

                # 5. Non-Trustpilot provider (Steam) still extracts, runs ML, and persists normally
                def steam_ok(req: httpx.Request) -> httpx.Response:
                    if "appdetails" in str(req.url):
                        return httpx.Response(200, json={"730": {"success": True, "data": {"name": "CS2"}}})
                    return httpx.Response(
                        200,
                        json={
                            "response": {
                                "success": 1,
                                "cursor": "*",
                                "reviews": [
                                    {"recommendationid": "st_tp_reg", "review": "Consistent server tick rates.", "voted_up": True}
                                ],
                            }
                        },
                    )

                with patch("httpx.Client", side_effect=lambda **kwargs: _mock_client(steam_ok)):
                    r_steam = client.post(
                        "/api/predict/product-url",
                        json={"url": "https://store.steampowered.com/app/730/CounterStrike_2/"},
                    )
                self.assertEqual(r_steam.status_code, 200)
                bs = r_steam.json()
                self.assertEqual(bs["platform"], "steam")
                self.assertEqual(bs["analyzed_count"], 1)

                conn = sqlite3.connect(temp_db)
                try:
                    steam_rows = conn.execute("SELECT COUNT(*) FROM analyzed_reviews WHERE source = 'url_steam'").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(steam_rows, 1)
                self.assertEqual(len(UNIFIED_REVIEW_FIELDS), 15)
            finally:
                db_module.DB_PATH = orig_db


if __name__ == "__main__":
    unittest.main()
