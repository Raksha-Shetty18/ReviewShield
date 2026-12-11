import io
import os
import sqlite3
import tempfile
import unittest

from fastapi.testclient import TestClient

import app.database as db_module
from app.main import app


class TestE2EVerification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_end_to_end_verification_workflow(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "e2e_verify.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                r = self.client.get("/")
                self.assertEqual(r.status_code, 200)
                html_text = r.text
                self.assertIn("ReviewShield", html_text)
                self.assertIn("Trust What You Buy.", html_text)
                self.assertIn("Detect Fake Reviews.", html_text)
                self.assertIn("Platform Integrations", html_text)
                self.assertIn("pane-history", html_text)
                self.assertIn("Prediction History", html_text)

                stats_before = self.client.get("/api/dashboard/stats").json()
                total_before = stats_before["total_analyzed"]
                batches_before = stats_before["batch_count"]

                single_payload = {
                    "review_title": "Unbelievable Miracle Headphones - Absolute Perfection!!",
                    "review_text": (
                        "These are the absolute best headphones ever made on earth!! 1000% perfect sound, "
                        "everybody must purchase these immediately!! Five stars without question!"
                    ),
                    "rating": 5.0,
                    "review_date": "2026-11-20",
                    "reviewer_id": "REV_PROMO_VERIFY_99",
                    "product_id": "B00AUDIT_TEST",
                }
                r_single = self.client.post("/api/predict/single", json=single_payload)
                self.assertEqual(r_single.status_code, 200)
                single_res = r_single.json()
                pred_id = single_res.get("prediction_id")
                self.assertIsNotNone(pred_id)
                self.assertTrue(pred_id.startswith("PRED_"))
                self.assertIn(single_res["prediction"], ["Potentially Fake", "Potentially Genuine"])
                self.assertLess(abs(single_res["ensemble_fake_prob"] + single_res["ensemble_genuine_prob"] - 1.0), 1e-4)

                conn = sqlite3.connect(temp_db)
                conn.row_factory = sqlite3.Row
                row = conn.execute("SELECT * FROM analyzed_reviews WHERE prediction_id = ?", (pred_id,)).fetchone()
                conn.close()
                self.assertIsNotNone(row)
                self.assertEqual(row["review_title"], single_payload["review_title"])
                self.assertEqual(row["model_version"], "v2.0-ensemble-55-45")
                self.assertIsNotNone(row["explanation_json"])

                stats_after = self.client.get("/api/dashboard/stats").json()
                self.assertEqual(stats_after["total_analyzed"], total_before + 1)
                self.assertEqual(stats_after["recent_activity"][0]["prediction_id"], pred_id)

                r_pdf = self.client.get(f"/api/prediction/{pred_id}/pdf")
                self.assertEqual(r_pdf.status_code, 200)
                self.assertIn("application/pdf", r_pdf.headers.get("content-type", ""))
                self.assertIn(f'filename="ReviewShield_Report_{pred_id}.pdf"', r_pdf.headers.get("content-disposition", ""))
                self.assertGreater(len(r_pdf.content), 2000)
                self.assertTrue(r_pdf.content.startswith(b"%PDF"))

                r_hist = self.client.get("/api/history", params={"search": pred_id})
                self.assertEqual(r_hist.status_code, 200)
                hist_data = r_hist.json()
                self.assertGreaterEqual(hist_data["total"], 1)
                self.assertTrue(any(rec["prediction_id"] == pred_id for rec in hist_data["records"]))

                csv_content = (
                    "review_title,review_text,rating,reviewer_id,product_id\n"
                    '"Excellent keyboard for daily coding","Mechanical switches are crisp and comfortable for typing all day. Keycaps have good texture.",5,"REV_DEV_01","B00KEYB01"\n'
                    '"Total fraud fake item broken","Arrived damaged, seller refused refund. Avoid at all costs!",1,"REV_ANON_99","B00FRAUD02"\n'
                    '"Okay for thirty dollars","Sound quality is average, plastic construction is somewhat light.",3,"REV_NORM_33","B00BUD03"\n'
                )
                r_bulk = self.client.post(
                    "/api/predict/bulk",
                    files={"file": ("bulk_test.csv", io.BytesIO(csv_content.encode("utf-8")), "text/csv")},
                )
                self.assertEqual(r_bulk.status_code, 200)
                bulk_res = r_bulk.json()
                batch_id = bulk_res.get("batch_id")
                self.assertIsNotNone(batch_id)
                self.assertTrue(batch_id.startswith("BATCH_"))
                self.assertEqual(bulk_res["total_uploaded"], 3)
                self.assertEqual(len(bulk_res["results"]), 3)
                for rec in bulk_res["results"]:
                    self.assertTrue(rec["prediction_id"].startswith("PRED_"))
                    self.assertEqual(rec["batch_id"], batch_id)

                conn = sqlite3.connect(temp_db)
                count_batch = conn.execute(
                    "SELECT COUNT(*) FROM analyzed_reviews WHERE batch_id = ?", (batch_id,)
                ).fetchone()[0]
                conn.close()
                self.assertEqual(count_batch, 3)

                r_export = self.client.post("/api/export/bulk", json={"results": bulk_res["results"]})
                self.assertEqual(r_export.status_code, 200)
                self.assertIn("text/csv", r_export.headers.get("content-type", ""))
                self.assertIn("prediction_id", r_export.text)
                self.assertIn("batch_id", r_export.text)
                self.assertIn(batch_id, r_export.text)

                stats_final = self.client.get("/api/dashboard/stats").json()
                self.assertGreaterEqual(stats_final["batch_count"], batches_before + 1)
            finally:
                db_module.DB_PATH = orig_db


if __name__ == "__main__":
    unittest.main()
