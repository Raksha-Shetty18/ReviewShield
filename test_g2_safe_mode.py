"""
Mocked unit & integration tests for Phase A1 Step 8A:
G2 Safe-Mode Remediation.

Covers:
1. Missing credentials -> NOT_CONFIGURED
2. Configured token without verified authorization -> ACCESS_RESTRICTED
3. No G2 public HTML or JSON-LD requests
4. Connector public extraction disabled (supports_permitted_public = False)
5. G2 review rows never reach engine.predict_bulk()
6. Zero G2 review-text or prediction writes to SQLite analyzed_reviews
7. CSV fallback metadata and usage-rights notice
8. Non-G2 regression (Steam still runs permitted ML inference & SQLite persistence)
9. Existing G2 authentication failure handling (401 -> AUTHENTICATION_REQUIRED) without unrestricted access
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
from app.extractors.business_software import G2ReviewExtractor
from app.main import app
from app.review_sources import ConnectorError, ConnectorStatus, ReviewSourceManager, ReviewSourceRegistry
from app.review_sources.config import PLATFORM_CREDENTIAL_SPECS
from app.review_sources.normalizer import UNIFIED_REVIEW_FIELDS

_REAL_HTTPX_CLIENT = httpx.Client


def _mock_client(handler):
    return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler), follow_redirects=True)


class TestG2SafeMode(unittest.TestCase):
    def setUp(self):
        self.registry = ReviewSourceRegistry()
        self.manager = ReviewSourceManager(self.registry)

    def test_01_missing_credentials_not_configured_and_no_html_or_jsonld_requests(self):
        connector = self.registry.get_connector("g2")
        ext = G2ReviewExtractor()
        http_calls = 0

        def forbidden_html_handler(req: httpx.Request) -> httpx.Response:
            nonlocal http_calls
            http_calls += 1
            return httpx.Response(
                200,
                text='<html><script type="application/ld+json">{"@type":"Product","review":[{"reviewBody":"x"}]}</script></html>',
            )

        self.assertFalse(connector.supports_permitted_public)
        self.assertIn("Safe-Mode", connector.limitations)
        self.assertIn("rights", PLATFORM_CREDENTIAL_SPECS["g2"]["notes"].lower())

        with patch.dict(os.environ, {"G2_API_TOKEN": "", "REVIEW_PROVIDER_API_KEY": ""}, clear=False):
            mode_info = ext.assess_access_mode()
            self.assertEqual(mode_info["g2_access_mode"], "NOT_CONFIGURED")
            self.assertFalse(mode_info["html_extraction_enabled"])
            self.assertFalse(mode_info["ml_analysis_allowed"])
            self.assertFalse(mode_info["db_persistence_allowed"])
            self.assertTrue(mode_info["csv_fallback_available"])

            with self.assertRaises(ConnectorError) as ctx_pub:
                connector.extract_via_permitted_public("https://www.g2.com/products/slack/reviews")
            self.assertEqual(ctx_pub.exception.status, ConnectorStatus.NOT_CONFIGURED)

            with self.assertRaises(ApiCredentialMissingError) as ctx_ext:
                ext.extract("https://www.g2.com/products/slack/reviews", client=_mock_client(forbidden_html_handler))
            self.assertEqual(ctx_ext.exception.required_env_var, "G2_API_TOKEN")
            self.assertEqual(http_calls, 0)

            mgr_res = self.manager.fetch_and_normalize(
                "https://www.g2.com/products/slack/reviews",
                client=_mock_client(forbidden_html_handler),
            )
            self.assertFalse(mgr_res["success"])
            self.assertEqual(mgr_res["status"], ConnectorStatus.NOT_CONFIGURED.value)
            self.assertTrue(mgr_res["csv_fallback_recommended"])
            self.assertEqual(mgr_res["reviews"], [])
            self.assertEqual(http_calls, 0)

    def test_02_configured_token_without_approval_is_restricted_and_auth_failure_preserved(self):
        ext = G2ReviewExtractor()
        http_calls = 0

        def unexpected_handler(req: httpx.Request) -> httpx.Response:
            nonlocal http_calls
            http_calls += 1
            return httpx.Response(200, json={})

        with patch.dict(os.environ, {"G2_API_TOKEN": "single_g2_token_only"}, clear=False):
            mode_info = ext.assess_access_mode()
            self.assertEqual(mode_info["g2_access_mode"], "ACCESS_RESTRICTED")
            self.assertTrue(mode_info["csv_fallback_available"])

            with self.assertRaises(PlatformAccessRestrictedError) as ctx_ext:
                ext.extract("https://www.g2.com/products/slack/reviews", client=_mock_client(unexpected_handler))
            self.assertEqual(ctx_ext.exception.status_code, 403)
            self.assertEqual(ctx_ext.exception.restriction_type, "access_restricted")
            self.assertEqual(http_calls, 0)

            mgr_res = self.manager.fetch_and_normalize(
                "https://www.g2.com/products/slack/reviews",
                client=_mock_client(unexpected_handler),
            )
            self.assertFalse(mgr_res["success"])
            self.assertEqual(mgr_res["status"], ConnectorStatus.ACCESS_RESTRICTED.value)
            self.assertTrue(mgr_res["csv_fallback_recommended"])
            self.assertEqual(mgr_res["reviews"], [])
            self.assertEqual(http_calls, 0)

            # Preserved 401 AUTHENTICATION_REQUIRED handling if direct official method receives 401
            with self.assertRaises(PlatformAccessRestrictedError) as ctx_401:
                ext._fetch_via_official_api(
                    _mock_client(lambda req: httpx.Response(401, json={"error": "invalid token"})),
                    "slack",
                    "bad_token",
                    {"product_id": "slack"},
                )
            self.assertEqual(ctx_401.exception.restriction_type, "authentication_required")

    def test_03_endpoints_gate_ml_and_sqlite_persistence_preserve_csv_and_non_g2(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "g2_safe_mode.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                client = TestClient(app)

                # 1. Missing token -> NOT_CONFIGURED (503) + g2_access_mode + csv_fallback_available
                with patch.dict(os.environ, {"G2_API_TOKEN": ""}, clear=False):
                    r_fetch_missing = client.post(
                        "/api/review-sources/fetch",
                        json={"url": "https://www.g2.com/products/slack/reviews", "analyze": True},
                    )
                    r_url_missing = client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.g2.com/products/slack/reviews"},
                    )
                self.assertEqual(r_fetch_missing.status_code, 503)
                bf_m = r_fetch_missing.json()
                self.assertEqual(bf_m["status"], ConnectorStatus.NOT_CONFIGURED.value)
                self.assertEqual(bf_m["g2_access_mode"], "NOT_CONFIGURED")
                self.assertTrue(bf_m["csv_fallback_available"])
                self.assertTrue(bf_m["ml_analysis_gated"])
                self.assertFalse(bf_m["persisted_to_db"])
                self.assertIsNone(bf_m["analysis"])

                self.assertEqual(r_url_missing.status_code, 503)
                bu_m = r_url_missing.json()
                self.assertEqual(bu_m["error_code"], "api_credential_missing")
                self.assertEqual(bu_m["g2_access_mode"], "NOT_CONFIGURED")
                self.assertTrue(bu_m["csv_fallback_available"])
                self.assertTrue(bu_m["ml_analysis_gated"])
                self.assertFalse(bu_m["persisted_to_db"])

                # 2. Configured token without verified authorization -> ACCESS_RESTRICTED (403)
                with (
                    patch.dict(os.environ, {"G2_API_TOKEN": "g2_unverified_token"}, clear=False),
                    patch("app.main.get_engine") as mock_engine_1,
                ):
                    r_fetch_res = client.post(
                        "/api/review-sources/fetch",
                        json={"url": "https://www.g2.com/products/slack/reviews", "analyze": True},
                    )
                    r_url_res = client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.g2.com/products/slack/reviews"},
                    )
                mock_engine_1.assert_not_called()

                self.assertEqual(r_fetch_res.status_code, 403)
                bf_r = r_fetch_res.json()
                self.assertEqual(bf_r["status"], ConnectorStatus.ACCESS_RESTRICTED.value)
                self.assertEqual(bf_r["g2_access_mode"], "ACCESS_RESTRICTED")
                self.assertTrue(bf_r["csv_fallback_available"])
                self.assertTrue(bf_r["ml_analysis_gated"])
                self.assertIsNone(bf_r["analysis"])
                self.assertIn("rights", " ".join(bf_r["limitations"]).lower())

                self.assertEqual(r_url_res.status_code, 403)
                bu_r = r_url_res.json()
                self.assertEqual(bu_r["error_code"], "access_restricted")
                self.assertEqual(bu_r["g2_access_mode"], "ACCESS_RESTRICTED")
                self.assertTrue(bu_r["csv_fallback_available"])
                self.assertTrue(bu_r["ml_analysis_gated"])
                self.assertFalse(bu_r["persisted_to_db"])
                self.assertIn("rights", " ".join(bu_r["limitations"]).lower())

                # 3. Defense-in-depth: even if mocked extraction returns G2 rows, ML & SQLite stay gated
                mocked_g2 = {
                    "platform": "g2",
                    "platform_name": "G2",
                    "product": {"product_id": "slack", "title": "Slack"},
                    "reviews": [
                        {
                            "review_id": "g2_1",
                            "review_title": "Great messaging",
                            "review_text": "Fast channels for daily engineering collaboration.",
                            "rating": 5.0,
                            "reviewer_name": "Jordan",
                            "reviewer_id": "",
                            "review_date": "2025-10-15",
                            "verified_purchase": True,
                            "helpful_votes": 2,
                            "source_platform": "g2",
                            "product_id": "slack",
                        }
                    ],
                }
                with (
                    patch("app.main.extract_product_reviews_from_url", return_value=mocked_g2),
                    patch("app.main.get_engine") as mock_engine_2,
                ):
                    r_gated = client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.g2.com/products/slack/reviews"},
                    )
                mock_engine_2.assert_not_called()
                self.assertEqual(r_gated.status_code, 200)
                bg = r_gated.json()
                self.assertTrue(bg["ml_analysis_gated"])
                self.assertFalse(bg["persisted_to_db"])
                self.assertEqual(bg["g2_access_mode"], "ACCESS_RESTRICTED")
                self.assertEqual(bg["analyzed_count"], 0)
                self.assertEqual(bg["results"], [])
                self.assertTrue(bg["csv_fallback_available"])

                conn = sqlite3.connect(temp_db)
                try:
                    g2_db_count = conn.execute("SELECT COUNT(*) FROM analyzed_reviews").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(g2_db_count, 0)

                # 4. CSV fallback remains operational
                csv_bytes = b'review_title,review_text,rating\n"Solid","Reliable desktop collaboration workflow.",5\n'
                r_csv = client.post(
                    "/api/predict/bulk",
                    files={"file": ("authorized_g2_export.csv", io.BytesIO(csv_bytes), "text/csv")},
                )
                self.assertEqual(r_csv.status_code, 200)
                self.assertEqual(r_csv.json()["analyzed_count"], 1)

                # 5. Non-G2 regression: Steam continues normal ML inference and SQLite persistence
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
                                    {"recommendationid": "st_g2_reg", "review": "Smooth matchmaking experience.", "voted_up": True}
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
                self.assertEqual(r_steam.json()["analyzed_count"], 1)

                conn = sqlite3.connect(temp_db)
                try:
                    steam_db_count = conn.execute("SELECT COUNT(*) FROM analyzed_reviews WHERE source = 'url_steam'").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(steam_db_count, 1)
                self.assertEqual(len(UNIFIED_REVIEW_FIELDS), 15)
            finally:
                db_module.DB_PATH = orig_db


if __name__ == "__main__":
    unittest.main()
