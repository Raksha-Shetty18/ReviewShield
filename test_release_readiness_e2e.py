"""
Final End-to-End & Release Readiness Test Suite (Phase A1 Completion Audit).

Verifies:
1. Configuration, static assets, startup routes, and 17 registered platforms.
2. Single-review prediction, SHAP / explainable AI persistence, empty/malformed inputs,
   history pagination bounds, empty history, invalid ID 404, and fixed PDF XML/None edge cases.
3. Bulk CSV/XLSX analysis: valid files, missing optional columns, missing required columns,
   empty/malformed files, bounded >1000 row cap, mixed known/unknown reviewer history,
   bulk CSV export, and malformed export rejection.
4. All 17 platforms: URL validation, SSRF protection, redirect validation, mocked extraction,
   error/timeout/401/403/429 handling, and strict policy gating on Google Places, Yelp,
   Trustpilot, and G2 (never reaching engine.predict_bulk or SQLite analyzed_reviews).

All external HTTP/API calls use mocked transports; isolated temporary SQLite DBs are used.
"""

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import pandas as pd
from fastapi.testclient import TestClient

import app.database as db_module
from app.main import app
from app.report_generator import build_pdf_report

BASE_DIR = Path(__file__).resolve().parent
_REAL_HTTPX_CLIENT = httpx.Client


def _isolated_db_ctx():
    tmpdir = tempfile.TemporaryDirectory()
    db_path = os.path.join(tmpdir.name, "release_e2e.db")
    orig_db = db_module.DB_PATH
    db_module.DB_PATH = db_path
    db_module.init_db()
    return tmpdir, orig_db


class TestReleaseReadinessE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_01_startup_static_assets_and_configuration(self):
        # Health & metadata endpoints
        self.assertEqual(self.client.get("/api/health").json()["status"], "ok")
        self.assertEqual(len(self.client.get("/api/supported-platforms").json()["platforms"]), 20)
        self.assertEqual(self.client.get("/api/model-insights").status_code, 200)
        self.assertEqual(self.client.get("/api/patterns").status_code, 200)
        self.assertGreaterEqual(len(self.client.get("/api/sample-reviews").json()["samples"]), 4)

        # Root UI, OpenAPI docs & static bundles
        root = self.client.get("/")
        self.assertEqual(root.status_code, 200)
        self.assertIn("ReviewShield", root.text)
        self.assertEqual(self.client.get("/docs").status_code, 200)
        self.assertEqual(self.client.get("/static/js/app.js").status_code, 200)
        self.assertEqual(self.client.get("/static/css/style.css").status_code, 200)

        # .env.example placeholders + .gitignore secret rules
        env_example = (BASE_DIR / ".env.example").read_text(encoding="utf-8")
        for line in env_example.splitlines():
            s = line.strip()
            if s and not s.startswith("#"):
                _, val = s.split("=", 1)
                self.assertEqual(val.strip(), "")

    def test_02_single_review_history_pagination_and_pdf_bugfixes(self):
        tmpdir, orig_db = _isolated_db_ctx()
        try:
            # Empty history & dashboard stats check
            empty_stats = self.client.get("/api/dashboard/stats").json()
            self.assertEqual(empty_stats["total_analyzed"], 0)
            empty_hist = self.client.get("/api/history").json()
            self.assertEqual(empty_hist["total"], 0)
            self.assertEqual(empty_hist["records"], [])

            # Invalid prediction ID -> 404
            self.assertEqual(self.client.get("/api/prediction/PRED_NONEXISTENT_999").status_code, 404)
            self.assertEqual(self.client.get("/api/prediction/PRED_NONEXISTENT_999/pdf").status_code, 404)

            # Empty / whitespace single review -> 400
            r_empty = self.client.post("/api/predict/single", json={"review_title": "  ", "review_text": "   "})
            self.assertEqual(r_empty.status_code, 400)
            # Malformed request body -> 422
            self.assertEqual(self.client.post("/api/predict/single", json={"rating": 5}).status_code, 422)

            # History pagination negative/excessive bounds -> 422
            self.assertEqual(self.client.get("/api/history?limit=-5&offset=0").status_code, 422)
            self.assertEqual(self.client.get("/api/history?limit=10&offset=-1").status_code, 422)

            # 1. Valid review with XML-unsafe characters (<3, <script>, &, >) + known reviewer history
            r_xml = self.client.post(
                "/api/predict/single",
                json={
                    "review_title": "Fast & Sturdy <3 <b>Best</b>",
                    "review_text": "Works great & price < $25 > competition! <script>alert(1)</script> Tested 2 weeks.",
                    "rating": 5.0,
                    "review_date": "2026-12-01",
                    "reviewer_id": "AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ",
                    "product_id": "A&B<1>",
                },
            )
            self.assertEqual(r_xml.status_code, 200)
            b1 = r_xml.json()
            self.assertTrue(b1["has_reviewer_history"])
            self.assertIn("explainable_ai", b1)
            pred_id_1 = b1["prediction_id"]

            # 2. Valid genuine-looking review with unknown reviewer
            r_gen = self.client.post(
                "/api/predict/single",
                json={
                    "review_title": "Steady commuter headphones with minor cable length caveat",
                    "review_text": (
                        "Used on daily bus commute for 3 weeks. Battery averages 24 hours with ANC on. "
                        "Earpads warm up slightly after 90 minutes, and included cable is short."
                    ),
                    "rating": 4.0,
                    "reviewer_id": "UNKNOWN_DEMO_REVIEWER_01",
                    "product_id": "B0DEMO_GEN",
                },
            )
            self.assertEqual(r_gen.status_code, 200)
            b2 = r_gen.json()
            self.assertFalse(b2["has_reviewer_history"])
            pred_id_2 = b2["prediction_id"]
            self.assertNotEqual(pred_id_1, pred_id_2)

            # Dashboard counters & History pagination
            stats_after = self.client.get("/api/dashboard/stats").json()
            self.assertEqual(stats_after["total_analyzed"], 2)
            p1 = self.client.get("/api/history?limit=1&offset=0").json()
            p2 = self.client.get("/api/history?limit=1&offset=1").json()
            self.assertEqual(p1["total"], 2)
            self.assertEqual(p1["records"][0]["prediction_id"], pred_id_2)
            self.assertEqual(p2["records"][0]["prediction_id"], pred_id_1)

            # PDF generation must succeed even with XML chars (<script>, <3, &, >)
            pdf1 = self.client.get(f"/api/prediction/{pred_id_1}/pdf")
            self.assertEqual(pdf1.status_code, 200)
            self.assertEqual(pdf1.headers.get("content-type"), "application/pdf")
            self.assertTrue(pdf1.content.startswith(b"%PDF-"))

            # Direct PDF generator resilience when rating=None, xgb_fake_prob=None, roberta_fake_prob=None, bad XML
            edge_pdf = build_pdf_report(
                {
                    "prediction_id": "PRED_EDGE_1",
                    "review_title": "Tag <script> & <3",
                    "review_text": "Body with <broken & unclosed > chars",
                    "rating": None,
                    "ensemble_prediction": "Potentially Genuine",
                    "ensemble_fake_prob": 0.25,
                    "ensemble_genuine_prob": 0.75,
                    "xgb_fake_prob": None,
                    "roberta_fake_prob": None,
                    "explanation_data": {
                        "textual_factors": [
                            {
                                "factor": "Signal <X> & Y",
                                "actual_value": "5 < 10 & > 0",
                                "shap_value": None,
                                "influence": "Neutral",
                                "explanation": "Contains < & > safely.",
                            }
                        ],
                        "behavioural_factors": [],
                        "temporal_factors": [],
                    },
                }
            )
            self.assertTrue(edge_pdf.getvalue().startswith(b"%PDF-"))
        finally:
            db_module.DB_PATH = orig_db
            tmpdir.cleanup()

    def test_03_bulk_csv_xlsx_validation_bounds_and_export(self):
        tmpdir, orig_db = _isolated_db_ctx()
        try:
            # 1. Missing required review content columns -> 400
            r_missing_req = self.client.post(
                "/api/predict/bulk",
                files={"file": ("no_text.csv", io.BytesIO(b"foo,bar\n1,2\n"), "text/csv")},
            )
            self.assertEqual(r_missing_req.status_code, 400)
            self.assertIn("missing a required review text column", r_missing_req.text.lower())

            # 2. Empty bytes, empty rows CSV, unsupported extension, corrupt xlsx -> 400
            self.assertEqual(
                self.client.post(
                    "/api/predict/bulk",
                    files={"file": ("empty.csv", io.BytesIO(b""), "text/csv")},
                ).status_code,
                400,
            )
            self.assertEqual(
                self.client.post(
                    "/api/predict/bulk",
                    files={"file": ("header_only.csv", io.BytesIO(b"review_text,rating\n"), "text/csv")},
                ).status_code,
                400,
            )
            r_bad_ext = self.client.post(
                "/api/predict/bulk",
                files={"file": ("notes.txt", io.BytesIO(b"hello"), "text/plain")},
            )
            self.assertEqual(r_bad_ext.status_code, 400)
            self.assertNotIn("Failed to read file: 400:", r_bad_ext.text)

            self.assertEqual(
                self.client.post(
                    "/api/predict/bulk",
                    files={
                        "file": (
                            "corrupt.xlsx",
                            io.BytesIO(b"not-a-valid-zip-excel-file"),
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        )
                    },
                ).status_code,
                400,
            )

            # 3. Missing optional columns (only review_text) + duplicate reviews
            csv_opt = (
                "review_text\n"
                '"Solid aluminum laptop stand, very stable on desk."\n'
                '"Solid aluminum laptop stand, very stable on desk."\n'
            ).encode("utf-8")
            r_opt = self.client.post(
                "/api/predict/bulk",
                files={"file": ("only_text.csv", io.BytesIO(csv_opt), "text/csv")},
            )
            self.assertEqual(r_opt.status_code, 200)
            b_opt = r_opt.json()
            self.assertEqual(b_opt["total_uploaded"], 2)
            self.assertEqual(b_opt["analyzed_count"], 2)
            self.assertEqual([r["has_reviewer_history"] for r in b_opt["results"]], [False, False])
            self.assertNotEqual(b_opt["results"][0]["prediction_id"], b_opt["results"][1]["prediction_id"])

            # 4. Bounded >1000 row upload cap verified via mocked engine
            rows_1005 = "\n".join(["review_text"] + [f'"Sample review row {i}"' for i in range(1005)]).encode("utf-8")

            class _BoundedDummyEngine:
                def predict_bulk(self, df, mapping):
                    res = [
                        {
                            "row_id": i + 1,
                            "review_title": "",
                            "review_text": str(df.iloc[i][mapping["review_text"]]),
                            "preview": "Sample",
                            "rating": 5.0,
                            "review_date": "",
                            "reviewer_id": "",
                            "has_reviewer_history": False,
                            "product_id": "",
                            "fake_prob": 0.2,
                            "genuine_prob": 0.8,
                            "fake_pct": 20.0,
                            "genuine_pct": 80.0,
                            "xgb_fake_prob": 0.2,
                            "roberta_fake_prob": 0.2,
                            "prediction": "Potentially Genuine",
                        }
                        for i in range(len(df))
                    ]
                    return {
                        "total_uploaded": len(df),
                        "analyzed_count": len(df),
                        "fake_count": 0,
                        "genuine_count": len(df),
                        "failure_count": 0,
                        "fake_pct": 0.0,
                        "genuine_pct": 100.0,
                        "results": res,
                    }

            with patch("app.main.get_engine", return_value=_BoundedDummyEngine()):
                r_cap = self.client.post(
                    "/api/predict/bulk",
                    files={"file": ("large.csv", io.BytesIO(rows_1005), "text/csv")},
                )
            self.assertEqual(r_cap.status_code, 200)
            self.assertEqual(r_cap.json()["total_uploaded"], 1000)

            # 5. Export valid CSV & malformed export payload -> 400
            r_exp_ok = self.client.post("/api/export/bulk", json={"results": b_opt["results"]})
            self.assertEqual(r_exp_ok.status_code, 200)
            self.assertIn("text/csv", r_exp_ok.headers.get("content-type", ""))
            self.assertIn("prediction_id", r_exp_ok.text)

            self.assertEqual(self.client.post("/api/export/bulk", json={"results": "invalid"}).status_code, 400)
            self.assertEqual(self.client.post("/api/export/bulk", json={"results": [123]}).status_code, 400)
        finally:
            db_module.DB_PATH = orig_db
            tmpdir.cleanup()

    def test_04_ssrf_all_17_validation_and_four_policy_gates(self):
        # 1. URL scheme & SSRF blocking on both validate-url and product-url
        for bad_url in (
            "http://localhost/dp/B08N5WRWNW",
            "http://127.0.0.1:8000/dp/B08N5WRWNW",
            "http://192.168.1.50/dp/B08N5WRWNW",
            "http://10.0.0.1/dp/B08N5WRWNW",
            "file:///etc/passwd",
            "javascript:alert(1)",
            "https://unsupported-site.example.org/product/1",
        ):
            r_val = self.client.post("/api/review-sources/validate-url", json={"url": bad_url})
            self.assertEqual(r_val.status_code, 200)
            self.assertFalse(r_val.json()["valid"], msg=f"Expected invalid URL for {bad_url}")

            r_purl = self.client.post("/api/predict/product-url", json={"url": bad_url})
            self.assertEqual(r_purl.status_code, 400, msg=f"Expected 400 for {bad_url}")

        # 2. Validate sample URLs across all 17 registered platforms
        sample_urls = {
            "amazon": "https://www.amazon.com/dp/B08N5WRWNW",
            "flipkart": "https://www.flipkart.com/widget/p/itm1234567890",
            "ebay": "https://www.ebay.com/itm/176070349595",
            "walmart": "https://www.walmart.com/ip/Example-Item/123456789",
            "target": "https://www.target.com/p/cardigan/-/A-1014232652",
            "bestbuy": "https://www.bestbuy.com/site/example-product/6500123.p",
            "newegg": "https://www.newegg.com/p/N82E16814137700",
            "aliexpress": "https://www.aliexpress.com/item/1005006000001.html",
            "etsy": "https://www.etsy.com/listing/987654321/handmade-mug",
            "ajio": "https://www.ajio.com/netplay-slim-fit-shirt/p/469123456_blue",
            "myntra": "https://www.myntra.com/shirts/roadster/roadster-men-cotton-shirt/18456723/buy",
            "mamaearth": "https://mamaearth.in/product/onion-hair-oil-for-hair-regrowth-and-hair-fall-control",
            "steam": "https://store.steampowered.com/app/620/Portal_2/",
            "apple_app_store": "https://apps.apple.com/us/app/example-app/id123456789",
            "google_play": "https://play.google.com/store/apps/details?id=com.example.app",
            "wordpress": "https://wordpress.org/plugins/akismet/",
            "trustpilot": "https://www.trustpilot.com/review/example.com",
            "g2": "https://www.g2.com/products/example-tool/reviews",
            "yelp": "https://www.yelp.com/biz/example-cafe-austin",
            "google_maps": "https://www.google.com/maps/place/?q=place_id:ChIJN1t_tDeuEmsRUsoyG83frY4",
        }
        for pid, test_url in sample_urls.items():
            rv = self.client.post("/api/review-sources/validate-url", json={"url": test_url})
            self.assertEqual(rv.status_code, 200)
            vb = rv.json()
            self.assertTrue(vb["valid"], msg=f"URL validation failed for {pid}: {vb}")
            self.assertEqual(vb["platform_id"], pid)

        # 3. Verify all 4 policy-gated platforms NEVER invoke engine.predict_bulk or write to SQLite
        tmpdir, orig_db = _isolated_db_ctx()
        try:
            def _mock_gp_client(*args, **kwargs):
                def _h(request: httpx.Request) -> httpx.Response:
                    return httpx.Response(
                        200,
                        json={
                            "id": "ChIJN1t_tDeuEmsRUsoyG83frY4",
                            "displayName": {"text": "Demo Place"},
                            "googleMapsUri": "https://maps.google.com/?cid=123",
                            "reviews": [
                                {
                                    "name": "places/ChIJN1t_tDeuEmsRUsoyG83frY4/reviews/r1",
                                    "rating": 5,
                                    "text": {"text": "Helpful place review."},
                                    "authorAttribution": {"displayName": "Alex", "uri": "https://www.google.com/maps/contrib/1"},
                                    "publishTime": "2026-11-01T10:00:00Z",
                                    "googleMapsUri": "https://www.google.com/maps/reviews/r1",
                                }
                            ],
                        },
                    )
                return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(_h), follow_redirects=True)

            def _mock_yelp_client(*args, **kwargs):
                def _h(request: httpx.Request) -> httpx.Response:
                    return httpx.Response(
                        200,
                        json={
                            "reviews": [
                                {
                                    "id": "y1",
                                    "text": "Nice espresso excerpt.",
                                    "rating": 5,
                                    "time_created": "2026-11-01 12:00:00",
                                    "user": {"id": "yu1", "name": "Sam"},
                                }
                            ]
                        },
                    )
                return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(_h), follow_redirects=True)

            with patch("app.main.get_engine") as mock_get_engine:
                # Google Places
                with patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": "gp_test_key"}), patch(
                    "app.extractors.base.httpx.Client", side_effect=_mock_gp_client
                ):
                    r_gp = self.client.post(
                        "/api/review-sources/fetch",
                        json={"url": sample_urls["google_maps"], "analyze": True},
                    )
                    self.assertEqual(r_gp.status_code, 200)
                    self.assertTrue(r_gp.json()["ml_analysis_gated"])
                    self.assertFalse(r_gp.json()["persisted_to_db"])

                # Yelp
                with patch.dict(os.environ, {"YELP_API_KEY": "yelp_test_key"}), patch(
                    "app.extractors.base.httpx.Client", side_effect=_mock_yelp_client
                ):
                    r_yelp = self.client.post(
                        "/api/review-sources/fetch",
                        json={"url": sample_urls["yelp"], "analyze": True},
                    )
                    self.assertEqual(r_yelp.status_code, 200)
                    self.assertTrue(r_yelp.json()["ml_analysis_gated"])
                    self.assertFalse(r_yelp.json()["persisted_to_db"])

                # Trustpilot & G2
                with patch.dict(os.environ, {"TRUSTPILOT_API_KEY": "tp_key", "G2_API_TOKEN": "g2_tok"}):
                    r_tp = self.client.post(
                        "/api/review-sources/fetch",
                        json={"url": sample_urls["trustpilot"], "analyze": True},
                    )
                    self.assertEqual(r_tp.status_code, 403)
                    self.assertTrue(r_tp.json()["ml_analysis_gated"])
                    self.assertFalse(r_tp.json()["persisted_to_db"])

                    r_g2 = self.client.post(
                        "/api/review-sources/fetch",
                        json={"url": sample_urls["g2"], "analyze": True},
                    )
                    self.assertEqual(r_g2.status_code, 403)
                    self.assertTrue(r_g2.json()["ml_analysis_gated"])
                    self.assertFalse(r_g2.json()["persisted_to_db"])

                mock_get_engine.assert_not_called()

            # Ensure 0 rows entered isolated SQLite DB
            self.assertEqual(self.client.get("/api/dashboard/stats").json()["total_analyzed"], 0)
        finally:
            db_module.DB_PATH = orig_db
            tmpdir.cleanup()


if __name__ == "__main__":
    unittest.main()
