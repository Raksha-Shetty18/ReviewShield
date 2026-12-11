import os
import tempfile
import unittest

import app.database as db_module


class TestBulkBatchDirect(unittest.TestCase):
    def test_bulk_batch_logging(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "bulk_batch_direct.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                batch_id = db_module.generate_batch_id()
                records = [
                    {
                        "source": "bulk",
                        "review_title": "Great wireless mouse",
                        "review_text": "Good battery life, ergonomic shape, works seamlessly.",
                        "rating": 5.0,
                        "reviewer_id": "REV_BATCH_01",
                        "product_id": "B00MOUSE",
                        "ensemble_prediction": "Potentially Genuine",
                        "ensemble_fake_prob": 0.15,
                        "ensemble_genuine_prob": 0.85,
                        "xgb_fake_prob": 0.18,
                        "roberta_fake_prob": 0.11,
                        "has_reviewer_history": True,
                    },
                    {
                        "source": "bulk",
                        "review_title": "SCAM FAKE BROKE IMMEDIATELY",
                        "review_text": "Arrived broken in half, customer support never replied, refund refused!!",
                        "rating": 1.0,
                        "reviewer_id": "REV_BATCH_02",
                        "product_id": "B00BROKEN",
                        "ensemble_prediction": "Potentially Fake",
                        "ensemble_fake_prob": 0.88,
                        "ensemble_genuine_prob": 0.12,
                        "xgb_fake_prob": 0.90,
                        "roberta_fake_prob": 0.85,
                        "has_reviewer_history": False,
                    },
                ]
                res_batch_id = db_module.log_bulk_analyses(records, batch_id=batch_id)
                self.assertEqual(res_batch_id, batch_id)

                conn = db_module.get_db()
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT prediction_id, batch_id, review_title, ensemble_prediction FROM analyzed_reviews WHERE batch_id = ?",
                    (res_batch_id,),
                )
                rows = cursor.fetchall()
                conn.close()
                self.assertEqual(len(rows), 2)
            finally:
                db_module.DB_PATH = orig_db


if __name__ == "__main__":
    unittest.main()
