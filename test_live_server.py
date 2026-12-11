import io
import unittest

import httpx


class TestLiveServerMetrics(unittest.TestCase):
    BASE_URL = "http://localhost:8000"

    def test_optional_live_server_workflows_and_metrics(self):
        with httpx.Client(trust_env=False, timeout=3.0) as client:
            try:
                health_resp = client.get(f"{self.BASE_URL}/api/health")
            except Exception as exc:
                self.skipTest(f"Optional live server not running at {self.BASE_URL}: {exc}")

            self.assertEqual(health_resp.status_code, 200)
            self.assertEqual(health_resp.json()["status"], "ok")

            dash_resp = client.get(f"{self.BASE_URL}/api/dashboard/stats")
            self.assertEqual(dash_resp.status_code, 200)
            self.assertIn("total_analyzed", dash_resp.json())

            single_payload = {
                "review_title": "Great headphones",
                "review_text": (
                    "I bought these headphones last week and they work really well. "
                    "Battery lasts about 7 hours and sound quality is clear for the price."
                ),
                "rating": 4.0,
                "reviewer_id": "",
            }
            single_resp = client.post(f"{self.BASE_URL}/api/predict/single", json=single_payload, timeout=15.0)
            self.assertEqual(single_resp.status_code, 200)
            single_res = single_resp.json()
            self.assertIn("prediction", single_res)
            self.assertGreater(len(single_res["explainable_ai"]["textual_factors"]), 0)

            sample_csv = (
                "review_title,review_text,rating,reviewer_id\n"
                'AMAZING MUST BUY!!,"Best purchase of my entire life, incredible quality!!",5.0,AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ\n'
                'Disappointed with battery,"The battery dies after only 2 hours. Not recommended.",1.0,\n'
                'Solid daily driver,"Good value for $30. Fits nicely in ear with decent bass.",4.0,AE224FTQKEHGCNQA66HNIDEAZEQQ\n'
                'Scam seller beware,"Never received package and seller blocked me. Terrible!",1.0,\n'
                'Average product,"It does the job, nothing fancy. A bit plasticky.",3.0,\n'
            )
            bulk_resp = client.post(
                f"{self.BASE_URL}/api/predict/bulk",
                files={"file": ("sample_5_reviews.csv", io.BytesIO(sample_csv.encode("utf-8")), "text/csv")},
                timeout=30.0,
            )
            self.assertEqual(bulk_resp.status_code, 200)
            bulk_res = bulk_resp.json()
            self.assertEqual(bulk_res["total_uploaded"], 5)

            pat_resp = client.get(f"{self.BASE_URL}/api/patterns")
            self.assertEqual(pat_resp.status_code, 200)

            ins_resp = client.get(f"{self.BASE_URL}/api/model-insights")
            self.assertEqual(ins_resp.status_code, 200)
            insights = ins_resp.json()
            ens_test = insights["held_out_test"]["ensemble_metrics"]
            xgb_test = insights["held_out_test"]["xgboost_full_test_metrics"]
            self.assertEqual(ens_test["accuracy"], 0.88282)
            self.assertEqual(ens_test["precision"], 0.88953)
            self.assertEqual(ens_test["recall"], 0.94568)
            self.assertEqual(ens_test["f1"], 0.91675)
            self.assertEqual(ens_test["roc_auc"], 0.93715)
            self.assertEqual(ens_test["pr_auc"], 0.96935)
            self.assertEqual(ens_test["confusion_matrix"], [[1584, 534], [247, 4300]])
            self.assertEqual(xgb_test["accuracy"], 0.84306)
            self.assertEqual(xgb_test["confusion_matrix"], [[1523, 595], [451, 4096]])


if __name__ == "__main__":
    unittest.main()
