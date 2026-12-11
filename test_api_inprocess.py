import io
import os
import tempfile
import unittest

from fastapi.testclient import TestClient

import app.database as db_module
from app.main import app


class TestApiInProcess(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_inprocess_core_endpoints(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "api_inprocess.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                r = self.client.get("/api/health")
                self.assertEqual(r.status_code, 200)

                r = self.client.get("/api/dashboard/stats")
                self.assertEqual(r.status_code, 200)

                r = self.client.get("/api/sample-reviews")
                self.assertEqual(r.status_code, 200)

                r = self.client.get("/api/patterns")
                self.assertEqual(r.status_code, 200)

                r = self.client.get("/api/model-insights")
                self.assertEqual(r.status_code, 200)

                payload_fake = {
                    "review_title": "BEST PRODUCT EVER AMAZING!!!",
                    "review_text": "I absolutely love this miracle product!! Five stars, everybody must buy right now!!",
                    "rating": 5.0,
                    "reviewer_id": "AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ",
                }
                r = self.client.post("/api/predict/single", json=payload_fake)
                self.assertEqual(r.status_code, 200)
                res = r.json()
                self.assertEqual(res.get("prediction"), "Potentially Fake")
                self.assertLess(abs(res.get("ensemble_fake_pct") + res.get("ensemble_genuine_pct") - 100.0), 0.1)

                payload_gen = {
                    "review_title": "Detailed feedback after 3 weeks",
                    "review_text": (
                        "I purchased this item three weeks ago. The battery lasts around 8 hours, plastic feels "
                        "somewhat cheap but sound quality is decent for commuting. A bit overpriced at $60."
                    ),
                    "rating": 3.0,
                    "reviewer_id": "",
                }
                r = self.client.post("/api/predict/single", json=payload_gen)
                self.assertEqual(r.status_code, 200)
                res_gen = r.json()
                self.assertFalse(res_gen.get("has_reviewer_history"))
                self.assertLess(abs(res_gen.get("ensemble_fake_pct") + res_gen.get("ensemble_genuine_pct") - 100.0), 0.1)

                csv_data = (
                    "review_title,review_text,rating,reviewer_id\n"
                    '"Awesome purchase","Works exactly as advertised, very pleased.",5,"AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ"\n'
                    '"Total scam fake","Broke after one hour, refund refused!",1,""\n'
                )
                files = {"file": ("test.csv", io.BytesIO(csv_data.encode("utf-8")), "text/csv")}
                r = self.client.post("/api/predict/bulk", files=files)
                self.assertEqual(r.status_code, 200)
                bulk_res = r.json()
                self.assertEqual(bulk_res.get("total_uploaded"), 2)

                r = self.client.post("/api/export/bulk", json={"results": bulk_res.get("results")})
                self.assertEqual(r.status_code, 200)
                self.assertIn("text/csv", r.headers.get("content-type", ""))

                r = self.client.get("/")
                self.assertEqual(r.status_code, 200)
                self.assertIn("ReviewShield", r.text)
                self.assertIn("Single Review Analysis", r.text)
                self.assertIn("Explainable AI", r.text)
            finally:
                db_module.DB_PATH = orig_db


if __name__ == "__main__":
    unittest.main()
