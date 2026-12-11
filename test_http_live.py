import io
import unittest

import httpx


class TestHttpLiveServer(unittest.TestCase):
    BASE_URL = "http://localhost:8000"

    def test_optional_live_server_http_endpoints(self):
        with httpx.Client(trust_env=False, timeout=3.0) as client:
            try:
                resp = client.get(f"{self.BASE_URL}/api/health")
            except Exception as exc:
                self.skipTest(f"Optional live server not running at {self.BASE_URL}: {exc}")

            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["status"], "ok")

            insights_resp = client.get(f"{self.BASE_URL}/api/model-insights")
            self.assertEqual(insights_resp.status_code, 200)
            ens = insights_resp.json()["held_out_test"]["ensemble_metrics"]
            self.assertEqual(ens["confusion_matrix"], [[1584, 534], [247, 4300]])

            payload = {
                "review_title": "AMAZING PRODUCT MUST BUY NOW!!!",
                "review_text": (
                    "This is hands down the greatest product on the planet!! I cannot live without it! "
                    "The quality is 1000% better than anything else. Buy it immediately, five stars all the way!!"
                ),
                "rating": 5.0,
                "review_date": "2026-11-19",
                "reviewer_id": "AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ",
                "product_id": "B01XYZ1234",
                "include_all_models": False,
            }
            single_resp = client.post(f"{self.BASE_URL}/api/predict/single", json=payload, timeout=15.0)
            self.assertEqual(single_resp.status_code, 200)
            self.assertIn("prediction", single_resp.json())

            csv_content = (
                "review_title,review_text,rating,review_date,reviewer_id,product_id\n"
                "Super fantastic buy!,Totally loved it best purchase ever made in my entire life!!,5.0,2026-01-01,REV_01,P01\n"
                "Broke immediately,Stopped working after two days. Very cheap material do not recommend.,1.0,2026-01-02,REV_02,P01\n"
                "Decent for price,The item is reasonable for the money. Not amazing but gets the job done adequately.,3.0,2026-01-03,REV_03,P02\n"
                "Five stars best ever,Five stars!! Highly recommended to all friends and family members!!,5.0,2026-01-04,REV_04,P02\n"
                "Average quality,It was delivered on time and works as described in the manual.,4.0,2026-01-05,REV_05,P03\n"
            )
            bulk_resp = client.post(
                f"{self.BASE_URL}/api/predict/bulk",
                files={"file": ("sample_5.csv", io.BytesIO(csv_content.encode("utf-8")), "text/csv")},
                data={"mapping_json": "{}"},
                timeout=30.0,
            )
            self.assertEqual(bulk_resp.status_code, 200)
            bdata = bulk_resp.json()
            self.assertEqual(bdata["total_uploaded"], 5)
            self.assertEqual(len(bdata["results"]), 5)


if __name__ == "__main__":
    unittest.main()
