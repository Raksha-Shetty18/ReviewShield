import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app.database as db_module
from app.main import app

BASE_DIR = Path(__file__).resolve().parent


class TestDirectEndpointsHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_end_to_end_http_endpoints_and_history_pagination(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "direct_endpoints_test.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                # 1. Health check via HTTP
                r_health = self.client.get("/api/health")
                self.assertEqual(r_health.status_code, 200)
                h = r_health.json()
                self.assertEqual(h["status"], "ok")
                self.assertEqual(h["app"], "ReviewShield")

                # 2. Initial Dashboard Stats via HTTP
                r_init_stats = self.client.get("/api/dashboard/stats")
                self.assertEqual(r_init_stats.status_code, 200)
                init_stats = r_init_stats.json()
                total_start = init_stats["total_analyzed"]

                # 3. Single Review Prediction via HTTP
                payload = {
                    "review_title": "AMAZING MIRACLE PRODUCT FIVE STARS!!",
                    "review_text": (
                        "This is by far the greatest product in the entire universe!! "
                        "Must buy right now, 1000% perfection!!"
                    ),
                    "rating": 5.0,
                    "review_date": "2026-11-20",
                    "reviewer_id": "AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ",
                    "product_id": "B01XYZ1234",
                }
                r_pred = self.client.post("/api/predict/single", json=payload)
                self.assertEqual(r_pred.status_code, 200)
                pred_res = r_pred.json()
                pred_id = pred_res.get("prediction_id")
                self.assertIsNotNone(pred_id)
                self.assertTrue(pred_id.startswith("PRED_"))
                self.assertIn(pred_res["prediction"], ["Potentially Fake", "Potentially Genuine"])
                self.assertIn("models_breakdown", pred_res)

                # 4. Confirm Database Storage via prediction details HTTP route & SQLite
                r_detail = self.client.get(f"/api/prediction/{pred_id}")
                self.assertEqual(r_detail.status_code, 200)
                stored = r_detail.json()
                self.assertEqual(stored["prediction_id"], pred_id)
                self.assertEqual(stored["review_title"], payload["review_title"])
                self.assertEqual(stored["model_version"], "v2.0-ensemble-55-45")
                self.assertIsNotNone(stored["explanation_data"])

                # 5. Dashboard Counters Update via HTTP
                r_after_stats = self.client.get("/api/dashboard/stats")
                self.assertEqual(r_after_stats.status_code, 200)
                after_stats = r_after_stats.json()
                self.assertEqual(after_stats["total_analyzed"], total_start + 1)

                # 6. PDF Report Generation via HTTP
                r_pdf = self.client.get(f"/api/prediction/{pred_id}/pdf")
                self.assertEqual(r_pdf.status_code, 200)
                self.assertIn("ReviewShield_Report_", r_pdf.headers.get("content-disposition", ""))
                self.assertEqual(r_pdf.headers.get("content-type"), "application/pdf")
                pdf_bytes = r_pdf.content
                self.assertGreater(len(pdf_bytes), 2000)
                self.assertTrue(pdf_bytes.startswith(b"%PDF"))

                # 7. Prediction History Retrieval via actual HTTP route (fixes Query default error)
                r_hist = self.client.get("/api/history", params={"limit": 10, "search": pred_id})
                self.assertEqual(r_hist.status_code, 200)
                hist = r_hist.json()
                self.assertGreaterEqual(hist["total"], 1)
                self.assertEqual(hist["limit"], 10)
                self.assertEqual(hist["offset"], 0)
                self.assertTrue(any(r["prediction_id"] == pred_id for r in hist["records"]))

                # Preserve pagination & category filtering verification
                r_pred2 = self.client.post(
                    "/api/predict/single",
                    json={
                        "review_title": "Balanced commuter review",
                        "review_text": (
                            "Used daily for three weeks. Build quality is steady though the cable "
                            "is short and cushioning runs slightly warm."
                        ),
                        "rating": 4.0,
                        "reviewer_id": "",
                        "product_id": "B02XYZ5678",
                    },
                )
                self.assertEqual(r_pred2.status_code, 200)
                pred_id2 = r_pred2.json()["prediction_id"]

                r_page0 = self.client.get("/api/history", params={"limit": 1, "offset": 0})
                r_page1 = self.client.get("/api/history", params={"limit": 1, "offset": 1})
                self.assertEqual(r_page0.status_code, 200)
                self.assertEqual(r_page1.status_code, 200)
                self.assertEqual(r_page0.json()["total"], 2)
                self.assertEqual(r_page0.json()["records"][0]["prediction_id"], pred_id2)
                self.assertEqual(r_page1.json()["records"][0]["prediction_id"], pred_id)

                r_cat = self.client.get("/api/history", params={"category": pred_res["prediction"]})
                self.assertEqual(r_cat.status_code, 200)
                self.assertTrue(any(r["prediction_id"] == pred_id for r in r_cat.json()["records"]))

                # 8. Bulk CSV Export via HTTP
                bulk_sample_results = [
                    {
                        "row_id": 1,
                        "prediction_id": pred_id,
                        "prediction": pred_res["prediction"],
                        "fake_pct": pred_res["ensemble_fake_pct"],
                        "genuine_pct": pred_res["ensemble_genuine_pct"],
                        "rating": 5.0,
                        "review_title": payload["review_title"],
                        "review_text": payload["review_text"],
                        "reviewer_id": payload["reviewer_id"],
                        "product_id": payload["product_id"],
                        "review_date": "2026-11-20",
                        "fake_prob": pred_res["ensemble_fake_prob"],
                        "genuine_prob": pred_res["ensemble_genuine_prob"],
                        "xgb_fake_prob": pred_res["models_breakdown"]["xgboost"]["fake_prob"],
                        "roberta_fake_prob": pred_res["models_breakdown"]["roberta"]["fake_prob"],
                    }
                ]
                r_export = self.client.post("/api/export/bulk", json={"results": bulk_sample_results})
                self.assertEqual(r_export.status_code, 200)
                csv_output = r_export.text
                self.assertIn("prediction_id", csv_output)
                self.assertIn(pred_id, csv_output)

                # 9. Verify Frontend Assets
                index_html = (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")
                app_js = (BASE_DIR / "static" / "js" / "app.js").read_text(encoding="utf-8")
                self.assertIn("ReviewShield", index_html)
                self.assertIn("Trust What You Buy.", index_html)
                self.assertIn("Detect Fake Reviews.", index_html)
                self.assertIn("Platform Integrations", index_html)
                self.assertIn("pane-history", index_html)
                self.assertIn('data-tab="history"', index_html)
                self.assertIn("kpiTotalBatches", index_html)
                self.assertIn("homeRecentHistoryTable", index_html)
                self.assertIn("downloadSinglePdf", app_js)
                self.assertIn("loadHistoryPage", app_js)
                self.assertIn("renderHistoryTable", app_js)
                self.assertIn("inspectHistoryRecord", app_js)
            finally:
                db_module.DB_PATH = orig_db


if __name__ == "__main__":
    unittest.main()
