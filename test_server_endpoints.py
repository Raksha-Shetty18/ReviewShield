import io
import os
import socket
import tempfile
import threading
import time
import unittest

import httpx
import uvicorn

import app.database as db_module
from app.main import app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestServerEndpointsTCP(unittest.TestCase):
    def test_ephemeral_uvicorn_server_endpoints(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "server_endpoints.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()

            port = _find_free_port()
            config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
            server = uvicorn.Server(config)
            server_thread = threading.Thread(target=server.run, daemon=True)
            server_thread.start()

            base_url = f"http://127.0.0.1:{port}"
            try:
                with httpx.Client(trust_env=False, timeout=5.0) as client:
                    ready = False
                    for _ in range(40):
                        try:
                            resp = client.get(f"{base_url}/api/health")
                            if resp.status_code == 200:
                                ready = True
                                break
                        except Exception:
                            pass
                        time.sleep(0.25)
                    self.assertTrue(ready, "Ephemeral uvicorn server did not become ready.")

                    self.assertEqual(client.get(f"{base_url}/api/health").status_code, 200)
                    self.assertEqual(client.get(f"{base_url}/api/dashboard/stats").status_code, 200)
                    self.assertEqual(len(client.get(f"{base_url}/api/sample-reviews").json().get("samples", [])), 4)
                    self.assertEqual(client.get(f"{base_url}/api/patterns").status_code, 200)
                    self.assertEqual(client.get(f"{base_url}/api/model-insights").status_code, 200)

                    payload_fake = {
                        "review_title": "BEST PRODUCT EVER AMAZING!!!",
                        "review_text": "I absolutely love this miracle product!! Five stars, everybody must buy right now!!",
                        "rating": 5.0,
                        "reviewer_id": "AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ",
                    }
                    r_fake = client.post(f"{base_url}/api/predict/single", json=payload_fake, timeout=30.0)
                    self.assertEqual(r_fake.status_code, 200)
                    res_fake = r_fake.json()
                    self.assertEqual(res_fake.get("prediction"), "Potentially Fake")
                    self.assertLess(abs(res_fake.get("ensemble_fake_pct") + res_fake.get("ensemble_genuine_pct") - 100.0), 0.1)

                    payload_gen = {
                        "review_title": "Detailed feedback after 3 weeks",
                        "review_text": (
                            "I purchased this item three weeks ago. The battery lasts around 8 hours, plastic feels "
                            "somewhat cheap but sound quality is decent for commuting. A bit overpriced at $60."
                        ),
                        "rating": 3.0,
                        "reviewer_id": "",
                    }
                    r_gen = client.post(f"{base_url}/api/predict/single", json=payload_gen, timeout=30.0)
                    self.assertEqual(r_gen.status_code, 200)
                    res_gen = r_gen.json()
                    self.assertFalse(res_gen.get("has_reviewer_history"))
                    self.assertLess(abs(res_gen.get("ensemble_fake_pct") + res_gen.get("ensemble_genuine_pct") - 100.0), 0.1)

                    csv_data = (
                        "review_title,review_text,rating,reviewer_id\n"
                        '"Awesome purchase","Works exactly as advertised, very pleased.",5,"AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ"\n'
                        '"Total scam fake","Broke after one hour, refund refused!",1,""\n'
                    )
                    r_bulk = client.post(
                        f"{base_url}/api/predict/bulk",
                        files={"file": ("test.csv", io.BytesIO(csv_data.encode("utf-8")), "text/csv")},
                        timeout=30.0,
                    )
                    self.assertEqual(r_bulk.status_code, 200)
                    self.assertEqual(r_bulk.json().get("total_uploaded"), 2)
            finally:
                server.should_exit = True
                server_thread.join(timeout=5)
                db_module.DB_PATH = orig_db


if __name__ == "__main__":
    unittest.main()
