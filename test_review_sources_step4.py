"""
Mocked FastAPI integration & regression tests for Phase A0, Step 4:
- GET  /api/review-sources
- POST /api/review-sources/check
- POST /api/review-sources/validate-url
- POST /api/review-sources/fetch
- Existing ReviewShield endpoints regression (/api/health, /api/supported-platforms,
  /api/predict/single, /api/predict/bulk CSV fallback, /api/predict/product-url)

NOTE: All external platform HTTP/API calls are mocked with httpx.MockTransport.
No live external requests or model retraining are performed.
"""

import io
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import app.database as db_module
import app.main as main_module
from app.main import app


_REAL_HTTPX_CLIENT = httpx.Client


def _mock_httpx_client(handler):
    return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler), follow_redirects=True)


class TestStep4FastAPIIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_01_safe_startup_initialization_and_degradation(self):
        self.assertIsNotNone(main_module.review_source_registry)
        self.assertIsNotNone(main_module.review_source_manager)
        self.assertIsNone(main_module.review_source_init_error)

        # Simulate initialization failure: health endpoint stays up, review-sources degrades to 503
        with patch.object(main_module, "review_source_manager", None), patch.object(
            main_module, "review_source_init_error", "Simulated init error"
        ):
            h = self.client.get("/api/health")
            self.assertEqual(h.status_code, 200)
            r = self.client.get("/api/review-sources")
            self.assertEqual(r.status_code, 503)

    def test_02_get_review_sources_lists_all_17_and_hides_secrets(self):
        with patch.dict(
            os.environ,
            {
                "YELP_API_KEY": "super_secret_yelp_value_should_never_leak",
                "GEMINI_API_KEY": "super_secret_gemini_value_should_never_leak",
            },
        ):
            resp = self.client.get("/api/review-sources")
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertEqual(body["total_platforms"], 20)
            self.assertEqual(len(body["platforms"]), 20)
            self.assertTrue(body["csv_fallback_available"])

            by_id = {p["platform_id"]: p for p in body["platforms"]}
            for required_id in ("amazon", "flipkart", "ajio", "myntra", "mamaearth", "ebay", "walmart", "target", "bestbuy", "steam", "yelp", "google_maps"):
                self.assertIn(required_id, by_id)

            for p in body["platforms"]:
                self.assertIn("display_name", p)
                self.assertIn("connector_status", p)
                self.assertIn("supported_access_methods", p)
                self.assertIn("limitations", p)

            raw_text = json.dumps(body)
            self.assertNotIn("super_secret_yelp_value_should_never_leak", raw_text)
            self.assertNotIn("super_secret_gemini_value_should_never_leak", raw_text)

    def test_03_post_review_sources_check(self):
        # Missing required credentials -> NOT_CONFIGURED
        with patch.dict(os.environ, {"YELP_API_KEY": ""}, clear=False):
            r_missing = self.client.post("/api/review-sources/check", json={"platform_id": "yelp"})
            self.assertEqual(r_missing.status_code, 200)
            b_missing = r_missing.json()
            self.assertEqual(b_missing["connector_status"], "NOT_CONFIGURED")
            self.assertFalse(b_missing["configured"])
            self.assertFalse(b_missing["live_connection_verified"])

        # Configured credentials -> CONFIGURED, but never claims live_connection_verified
        with patch.dict(os.environ, {"YELP_API_KEY": "configured_yelp_secret_999"}):
            r_cfg = self.client.post("/api/review-sources/check", json={"platform_id": "yelp"})
            self.assertEqual(r_cfg.status_code, 200)
            b_cfg = r_cfg.json()
            self.assertEqual(b_cfg["connector_status"], "CONFIGURED")
            self.assertTrue(b_cfg["configured"])
            self.assertFalse(b_cfg["live_connection_verified"])
            self.assertFalse(b_cfg["connection_tested"])
            self.assertNotIn("configured_yelp_secret_999", json.dumps(b_cfg))

        # Unsupported platform -> 404 + UNSUPPORTED
        r_unsup = self.client.post("/api/review-sources/check", json={"platform_id": "unknown_shop"})
        self.assertEqual(r_unsup.status_code, 404)
        self.assertEqual(r_unsup.json()["connector_status"], "UNSUPPORTED")

        # Empty platform_id -> 400
        r_empty = self.client.post("/api/review-sources/check", json={"platform_id": "   "})
        self.assertEqual(r_empty.status_code, 400)

    def test_04_post_validate_url_and_ssrf_protection(self):
        # Valid Target URL with query + fragment
        r_tg = self.client.post(
            "/api/review-sources/validate-url",
            json={"url": "https://www.target.com/p/harry-potter-adult-cardigan/-/A-1014232652?preselect=1012119097#lnk=sametab"},
        )
        self.assertEqual(r_tg.status_code, 200)
        b_tg = r_tg.json()
        self.assertTrue(b_tg["valid"])
        self.assertTrue(b_tg["identifier_valid"])
        self.assertEqual(b_tg["platform_id"], "target")
        self.assertEqual(b_tg["identifier"], "1014232652")

        # Valid Flipkart short link (redirect resolved during fetch)
        r_fk = self.client.post(
            "/api/review-sources/validate-url",
            json={"url": "https://dl.flipkart.com/s/tOg9!GNNNN"},
        )
        self.assertEqual(r_fk.status_code, 200)
        self.assertTrue(r_fk.json()["valid"])
        self.assertTrue(r_fk.json()["requires_redirect_resolution"])

        # Invalid identifier on supported domain
        r_bad_id = self.client.post(
            "/api/review-sources/validate-url",
            json={"url": "https://www.amazon.com/gp/help/customer/display.html"},
        )
        self.assertEqual(r_bad_id.status_code, 200)
        self.assertFalse(r_bad_id.json()["valid"])
        self.assertFalse(r_bad_id.json()["identifier_valid"])
        self.assertTrue(len(r_bad_id.json()["validation_errors"]) >= 1)

        # Unsupported site
        r_unsup = self.client.post(
            "/api/review-sources/validate-url",
            json={"url": "https://unsupported-store.example.org/product/1"},
        )
        self.assertEqual(r_unsup.status_code, 200)
        self.assertFalse(r_unsup.json()["valid"])
        self.assertEqual(r_unsup.json()["status"], "UNSUPPORTED")

        # SSRF targets blocked cleanly
        for ssrf_url in (
            "http://127.0.0.1:8000/dp/B0BTEST123",
            "http://localhost/admin",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.1/dp/B0BTEST123",
        ):
            r_ssrf = self.client.post("/api/review-sources/validate-url", json={"url": ssrf_url})
            self.assertEqual(r_ssrf.status_code, 200)
            self.assertFalse(r_ssrf.json()["valid"])
            self.assertEqual(r_ssrf.json()["status"], "ACCESS_RESTRICTED")

    def test_05_post_fetch_success_dedup_limit_missing_fields_and_analyze_no_db_dup(self):
        target_html = """
        <html><body>
          <h1 data-test="product-title">Step 4 Test Sweater</h1>
          <div data-test="review-card">
            <div data-test="review-card--title">Cozy and durable</div>
            <div data-test="review-card--text">Wore this sweater twice a week for two months and seams stayed neat.</div>
            <span data-test="ratings" content="5">5</span>
            <span data-test="review-card--date">November 12, 2025</span>
            <span data-test="review-card--username">Morgan</span>
          </div>
          <div data-test="review-card">
            <div data-test="review-card--title">Runs slightly large</div>
            <div data-test="review-card--text">Material feels soft though sizing is looser than the chart suggests.</div>
            <span data-test="ratings" content="4">4</span>
            <span data-test="review-card--date">November 15, 2025</span>
            <span data-test="review-card--username">Riley</span>
          </div>
        </body></html>
        """

        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "step4_fetch.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                before_stats = db_module.get_dashboard_stats()
                with patch(
                    "httpx.Client",
                    side_effect=lambda **kwargs: _mock_httpx_client(lambda req: httpx.Response(200, text=target_html)),
                ):
                    r_ok = self.client.post(
                        "/api/review-sources/fetch",
                        json={
                            "url": "https://www.target.com/p/sweater/-/A-1014232652#lnk=sametab",
                            "limit": 1,
                            "analyze": True,
                        },
                    )
                self.assertEqual(r_ok.status_code, 200)
                b_ok = r_ok.json()
                self.assertTrue(b_ok["success"])
                self.assertEqual(b_ok["status"], "SUCCESS")
                self.assertEqual(b_ok["platform_id"], "target")
                self.assertEqual(b_ok["raw_retrieved_count"], 2)
                self.assertEqual(b_ok["normalized_count"], 2)
                self.assertEqual(b_ok["duplicate_count"], 0)
                self.assertEqual(b_ok["review_count"], 1)  # limit=1 applied
                self.assertIn("missing_fields", b_ok)
                self.assertIn("reviewer_id", b_ok["missing_fields"].get("fields_always_missing", []))
                self.assertTrue(len(b_ok["limitations"]) >= 1)
                self.assertIsNotNone(b_ok["analysis"])
                self.assertEqual(b_ok["analysis"]["analyzed_count"], 1)
                self.assertFalse(b_ok["analysis"]["results"][0]["has_reviewer_history"])

                # Fetch endpoint must not automatically insert rows/duplicates into SQLite DB
                after_stats = db_module.get_dashboard_stats()
                self.assertEqual(before_stats["total_analyzed"], after_stats["total_analyzed"])
            finally:
                db_module.DB_PATH = orig_db

        # Invalid non-positive limit -> 400
        r_bad_lim = self.client.post(
            "/api/review-sources/fetch",
            json={"url": "https://www.target.com/p/sweater/-/A-1014232652", "limit": 0},
        )
        self.assertEqual(r_bad_lim.status_code, 400)

    def test_06_post_fetch_all_error_statuses_and_partial_success(self):
        # 1. NOT_CONFIGURED (missing YELP_API_KEY)
        with patch.dict(os.environ, {"YELP_API_KEY": ""}, clear=False):
            r_nc = self.client.post(
                "/api/review-sources/fetch",
                json={"url": "https://www.yelp.com/biz/north-india-restaurant"},
            )
            self.assertEqual(r_nc.status_code, 503)
            self.assertEqual(r_nc.json()["status"], "NOT_CONFIGURED")
            self.assertTrue(r_nc.json()["csv_fallback_available"])

        # 2. UNSUPPORTED
        r_un = self.client.post(
            "/api/review-sources/fetch",
            json={"url": "https://unsupported-shop.example.com/item/42"},
        )
        self.assertEqual(r_un.status_code, 400)
        self.assertEqual(r_un.json()["status"], "UNSUPPORTED")

        # 3. SSRF -> ACCESS_RESTRICTED
        r_ssrf = self.client.post(
            "/api/review-sources/fetch",
            json={"url": "http://127.0.0.1/dp/B0BTEST123"},
        )
        self.assertEqual(r_ssrf.status_code, 403)
        self.assertEqual(r_ssrf.json()["status"], "ACCESS_RESTRICTED")

        # 4. CAPTCHA_REQUIRED
        with patch(
            "httpx.Client",
            side_effect=lambda **kwargs: _mock_httpx_client(
                lambda req: httpx.Response(200, text="<html><title>Robot Check</title><form action='/errors/validateCaptcha'></form></html>")
            ),
        ):
            r_cap = self.client.post(
                "/api/review-sources/fetch",
                json={"url": "https://www.amazon.com/dp/B0BTEST123"},
            )
            self.assertEqual(r_cap.status_code, 403)
            self.assertEqual(r_cap.json()["status"], "CAPTCHA_REQUIRED")
            self.assertEqual(r_cap.json()["reviews"], [])

        # 5. HTTP 403 -> ACCESS_RESTRICTED (eBay)
        with patch(
            "httpx.Client",
            side_effect=lambda **kwargs: _mock_httpx_client(lambda req: httpx.Response(403, text="Forbidden")),
        ):
            r_403 = self.client.post(
                "/api/review-sources/fetch",
                json={"url": "https://www.ebay.com/itm/176070349595"},
            )
            self.assertEqual(r_403.status_code, 403)
            self.assertEqual(r_403.json()["status"], "ACCESS_RESTRICTED")
            self.assertTrue(r_403.json()["csv_fallback_recommended"])

        # 6. AUTHENTICATION_FAILED (HTTP 401)
        with patch.dict(os.environ, {"YELP_API_KEY": "secret_bad_yelp_key"}):
            with patch(
                "httpx.Client",
                side_effect=lambda **kwargs: _mock_httpx_client(lambda req: httpx.Response(401, text="Unauthorized")),
            ):
                r_auth = self.client.post(
                    "/api/review-sources/fetch",
                    json={"url": "https://www.yelp.com/biz/north-india-restaurant"},
                )
                self.assertEqual(r_auth.status_code, 401)
                self.assertEqual(r_auth.json()["status"], "AUTHENTICATION_FAILED")
                self.assertNotIn("secret_bad_yelp_key", json.dumps(r_auth.json()))

        # 7. RATE_LIMITED (HTTP 429)
        with patch.dict(os.environ, {"YELP_API_KEY": "secret_rate_yelp_key"}):
            with patch(
                "httpx.Client",
                side_effect=lambda **kwargs: _mock_httpx_client(lambda req: httpx.Response(429, text="Too Many Requests")),
            ):
                r_rl = self.client.post(
                    "/api/review-sources/fetch",
                    json={"url": "https://www.yelp.com/biz/north-india-restaurant"},
                )
                self.assertEqual(r_rl.status_code, 429)
                self.assertEqual(r_rl.json()["status"], "RATE_LIMITED")

        # 8. NETWORK_TIMEOUT
        def timeout_handler(req: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timed out", request=req)

        with patch(
            "httpx.Client",
            side_effect=lambda **kwargs: _mock_httpx_client(timeout_handler),
        ):
            r_to = self.client.post(
                "/api/review-sources/fetch",
                json={"url": "https://www.target.com/p/item/-/A-1014232652"},
            )
            self.assertEqual(r_to.status_code, 504)
            self.assertEqual(r_to.json()["status"], "NETWORK_TIMEOUT")

        # 9. PARTIAL_SUCCESS (empty/client-rendered reviews)
        empty_target = '<html><body><h1 data-test="product-title">No Reviews Item</h1></body></html>'
        with patch(
            "httpx.Client",
            side_effect=lambda **kwargs: _mock_httpx_client(lambda req: httpx.Response(200, text=empty_target)),
        ):
            r_part = self.client.post(
                "/api/review-sources/fetch",
                json={"url": "https://www.target.com/p/item/-/A-1014232652"},
            )
            self.assertEqual(r_part.status_code, 200)
            self.assertEqual(r_part.json()["status"], "PARTIAL_SUCCESS")
            self.assertEqual(r_part.json()["review_count"], 0)
            self.assertTrue(r_part.json()["csv_fallback_recommended"])

    def test_07_existing_endpoints_regression(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "step4_reg.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                self.assertEqual(self.client.get("/api/health").status_code, 200)
                sp = self.client.get("/api/supported-platforms")
                self.assertEqual(sp.status_code, 200)
                self.assertTrue(len(sp.json()["platforms"]) >= 1)
                self.assertEqual(self.client.get("/api/sample-reviews").status_code, 200)

                # Existing single review prediction
                single = self.client.post(
                    "/api/predict/single",
                    json={
                        "review_title": "Decent desk lamp",
                        "review_text": "Warm LED tone works well for late reading and the clamp holds tightly to a 1-inch desk.",
                        "rating": 4.0,
                        "product_id": "TEST_PROD_1",
                    },
                )
                self.assertEqual(single.status_code, 200)
                s_body = single.json()
                self.assertIn("prediction", s_body)
                self.assertFalse(s_body["has_reviewer_history"])

                # Existing CSV bulk fallback prediction
                csv_content = (
                    "review_title,review_text,rating,review_date,reviewer_id,product_id\n"
                    "Great mouse,Tracks smoothly on cloth pad and battery lasted four weeks.,5,2025-11-10,,M1\n"
                ).encode("utf-8")
                bulk = self.client.post(
                    "/api/predict/bulk",
                    files={"file": ("fallback.csv", io.BytesIO(csv_content), "text/csv")},
                )
                self.assertEqual(bulk.status_code, 200)
                b_body = bulk.json()
                self.assertEqual(b_body["analyzed_count"], 1)
                self.assertFalse(b_body["results"][0]["has_reviewer_history"])

                # Existing /api/predict/product-url preserved (eBay HTTP 403 behavior)
                with patch(
                    "app.extractors.ebay.httpx.Client",
                    return_value=_mock_httpx_client(lambda req: httpx.Response(403, text="Forbidden")),
                ):
                    r_old = self.client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.ebay.com/itm/176070349595"},
                    )
                    self.assertEqual(r_old.status_code, 403)
                    self.assertEqual(r_old.json()["error_code"], "access_restricted")
                    self.assertTrue(r_old.json()["csv_fallback_available"])
            finally:
                db_module.DB_PATH = orig_db


if __name__ == "__main__":
    unittest.main()
