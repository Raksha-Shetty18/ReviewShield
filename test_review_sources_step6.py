"""
Step 6 Verification & Security Audit Suite:
- Single review prediction + SHAP / Explainable AI + Reviewer history
- Bulk XLSX analysis + accurate per-row has_reviewer_history
- Dashboard statistics, Prediction history, PDF report generation
- Security & reliability audit (.env gitignore, .env.example placeholders,
  no hardcoded secrets in frontend, backups intact)

Runs against isolated temporary SQLite databases; never modifies existing user data.
"""

import io
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

import app.database as db_module
from app.main import app

BASE_DIR = Path(__file__).resolve().parent


class TestStep6ExistingFeaturesAndSecurityAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_01_single_review_shap_reviewer_history_history_stats_and_pdf(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "step6_single_pdf.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                # Known reviewer ID from historical dataset + non-empty SHAP signals
                r_known = self.client.post(
                    "/api/predict/single",
                    json={
                        "review_title": "AMAZING PRODUCT MUST BUY NOW!!!",
                        "review_text": "This is hands down the greatest product on the planet!! Buy it immediately, five stars!!",
                        "rating": 5.0,
                        "review_date": "2026-11-15",
                        "reviewer_id": "AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ",
                        "product_id": "B01XYZ1234",
                    },
                )
                self.assertEqual(r_known.status_code, 200)
                body = r_known.json()
                self.assertTrue(body["has_reviewer_history"])
                self.assertIn("prediction_id", body)
                xai = body.get("explainable_ai", {})
                self.assertGreater(len(xai.get("textual_factors", [])), 0)
                self.assertGreater(len(xai.get("behavioural_factors", [])), 0)
                self.assertGreater(len(xai.get("temporal_factors", [])), 0)
                self.assertTrue(bool(xai.get("natural_language_summary")))

                pred_id = body["prediction_id"]

                # Dashboard stats reflect 1 prediction
                stats = self.client.get("/api/dashboard/stats")
                self.assertEqual(stats.status_code, 200)
                self.assertEqual(stats.json()["total_analyzed"], 1)

                # History & single prediction detail retrieval
                hist = self.client.get("/api/history")
                self.assertEqual(hist.status_code, 200)
                self.assertEqual(hist.json()["total"], 1)
                self.assertEqual(hist.json()["records"][0]["prediction_id"], pred_id)

                detail = self.client.get(f"/api/prediction/{pred_id}")
                self.assertEqual(detail.status_code, 200)
                detail_body = detail.json()
                self.assertEqual(detail_body["prediction_id"], pred_id)

                # Saved SQLite explanation_json / explanation_data must contain populated explainable_ai fields
                saved_expl = detail_body.get("explanation_data") or {}
                self.assertEqual(saved_expl.get("textual_factors"), xai.get("textual_factors"))
                self.assertEqual(saved_expl.get("behavioural_factors"), xai.get("behavioural_factors"))
                self.assertEqual(saved_expl.get("temporal_factors"), xai.get("temporal_factors"))
                self.assertEqual(saved_expl.get("tfidf_signals"), xai.get("top_tfidf_signals"))
                self.assertEqual(saved_expl.get("natural_language_explanation"), xai.get("natural_language_summary"))
                self.assertGreater(len(saved_expl.get("textual_factors", [])), 0)
                self.assertTrue(bool(saved_expl.get("natural_language_explanation")))

                # PDF audit report generation
                pdf = self.client.get(f"/api/prediction/{pred_id}/pdf")
                self.assertEqual(pdf.status_code, 200)
                self.assertEqual(pdf.headers.get("content-type"), "application/pdf")
                self.assertTrue(pdf.content.startswith(b"%PDF-"))
                self.assertGreater(len(pdf.content), 1500)
            finally:
                db_module.DB_PATH = orig_db

    def test_05_single_review_handles_missing_or_none_explainable_ai_safely(self):
        class _DummyEngine:
            def predict_single(self, **kwargs):
                return {
                    "prediction": "Potentially Genuine",
                    "ensemble_fake_prob": 0.12,
                    "ensemble_genuine_prob": 0.88,
                    "has_reviewer_history": False,
                    "models_breakdown": {
                        "xgboost": {"fake_prob": 0.10},
                        "roberta": {"fake_prob": 0.14},
                        "bert": {},
                        "deberta": {},
                    },
                    "explainable_ai": None,
                }

        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "step6_missing_xai.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                with patch("app.main.get_engine", return_value=_DummyEngine()):
                    resp = self.client.post(
                        "/api/predict/single",
                        json={"review_title": "Good", "review_text": "Works well.", "rating": 5.0},
                    )
                self.assertEqual(resp.status_code, 200)
                pred_id = resp.json()["prediction_id"]
                saved = self.client.get(f"/api/prediction/{pred_id}").json()
                self.assertEqual(
                    saved["explanation_data"],
                    {
                        "textual_factors": [],
                        "behavioural_factors": [],
                        "temporal_factors": [],
                        "tfidf_signals": [],
                        "natural_language_explanation": "",
                    },
                )
                pdf = self.client.get(f"/api/prediction/{pred_id}/pdf")
                self.assertEqual(pdf.status_code, 200)
                self.assertTrue(pdf.content.startswith(b"%PDF-"))
            finally:
                db_module.DB_PATH = orig_db

    def test_02_bulk_xlsx_analysis_and_accurate_reviewer_history(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "step6_xlsx.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                df_in = pd.DataFrame(
                    [
                        {
                            "review_title": "Great desk organizer",
                            "review_text": "Sturdy metal compartments hold notebooks and chargers neatly.",
                            "rating": 5,
                            "review_date": "2026-11-01",
                            "reviewer_id": "AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ",
                            "product_id": "XLSX_P1",
                        },
                        {
                            "review_title": "Missing reviewer history",
                            "review_text": "Works adequately for travel storage though zipper is stiff.",
                            "rating": 4,
                            "review_date": "2026-11-02",
                            "reviewer_id": "UNSEEN_REVIEWER_XYZ_999",
                            "product_id": "XLSX_P2",
                        },
                    ]
                )
                buf = io.BytesIO()
                df_in.to_excel(buf, index=False, engine="openpyxl")
                buf.seek(0)

                resp = self.client.post(
                    "/api/predict/bulk",
                    files={
                        "file": (
                            "reviews.xlsx",
                            buf,
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        )
                    },
                )
                self.assertEqual(resp.status_code, 200)
                body = resp.json()
                self.assertEqual(body["analyzed_count"], 2)
                self.assertEqual([r["product_id"] for r in body["results"]], ["XLSX_P1", "XLSX_P2"])
                self.assertTrue(body["results"][0]["has_reviewer_history"])
                self.assertFalse(body["results"][1]["has_reviewer_history"])
            finally:
                db_module.DB_PATH = orig_db

    def test_04_bulk_per_row_has_reviewer_history_permutations_csv_and_single_row(self):
        known_1 = "AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ"
        known_2 = "AE224FTQKEHGCNQA66HNIDEAZEQQ"
        unknown = "UNSEEN_REVIEWER_XYZ_999"

        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "step6_bulk_perms.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                # 1. Known followed by unknown (CSV)
                csv_ku = (
                    "review_title,review_text,rating,review_date,reviewer_id,product_id\n"
                    f"R1,Solid quality product used daily.,5,2026-11-01,{known_1},ORD_1\n"
                    f"R2,Adequate budget option for home.,4,2026-11-02,{unknown},ORD_2\n"
                ).encode("utf-8")
                r_ku = self.client.post(
                    "/api/predict/bulk",
                    files={"file": ("ku.csv", io.BytesIO(csv_ku), "text/csv")},
                )
                self.assertEqual(r_ku.status_code, 200)
                b_ku = r_ku.json()
                self.assertEqual([r["has_reviewer_history"] for r in b_ku["results"]], [True, False])
                self.assertEqual([r["product_id"] for r in b_ku["results"]], ["ORD_1", "ORD_2"])

                # 2. Unknown followed by known (CSV)
                csv_uk = (
                    "review_title,review_text,rating,review_date,reviewer_id,product_id\n"
                    f"R1,Fits nicely in travel backpack.,4,2026-11-01,{unknown},UK_1\n"
                    f"R2,Battery lasts several full days.,5,2026-11-02,{known_1},UK_2\n"
                ).encode("utf-8")
                r_uk = self.client.post(
                    "/api/predict/bulk",
                    files={"file": ("uk.csv", io.BytesIO(csv_uk), "text/csv")},
                )
                self.assertEqual(r_uk.status_code, 200)
                b_uk = r_uk.json()
                self.assertEqual([r["has_reviewer_history"] for r in b_uk["results"]], [False, True])
                self.assertEqual([r["product_id"] for r in b_uk["results"]], ["UK_1", "UK_2"])

                # 3. Mixed known, unknown, and missing/null reviewer IDs (CSV)
                csv_mix = (
                    "review_title,review_text,rating,review_date,reviewer_id,product_id\n"
                    f"M1,First known reviewer entry.,5,2026-11-01,{known_1},MIX_1\n"
                    f"M2,Unknown reviewer entry.,3,2026-11-02,{unknown},MIX_2\n"
                    "M3,Missing null reviewer ID entry.,4,2026-11-03,,MIX_3\n"
                    f"M4,Second known reviewer entry.,4,2026-11-04,{known_2},MIX_4\n"
                    "M5,Final blank reviewer ID entry.,2,2026-11-05,,MIX_5\n"
                ).encode("utf-8")
                r_mix = self.client.post(
                    "/api/predict/bulk",
                    files={"file": ("mix.csv", io.BytesIO(csv_mix), "text/csv")},
                )
                self.assertEqual(r_mix.status_code, 200)
                b_mix = r_mix.json()
                self.assertEqual([r["product_id"] for r in b_mix["results"]], ["MIX_1", "MIX_2", "MIX_3", "MIX_4", "MIX_5"])
                self.assertEqual([r["has_reviewer_history"] for r in b_mix["results"]], [True, False, False, True, False])
                # Verify SQLite persisted exact per-row flags matching prediction IDs
                for row in b_mix["results"]:
                    db_rec = db_module.get_prediction_by_id(row["prediction_id"])
                    self.assertEqual(bool(db_rec["has_reviewer_history"]), row["has_reviewer_history"])

                # 4. Single-row bulk prediction (known + missing)
                csv_single = (
                    "review_title,review_text,rating,review_date,reviewer_id,product_id\n"
                    f"S1,Single row known reviewer.,5,2026-11-06,{known_1},SGL_1\n"
                ).encode("utf-8")
                r_single = self.client.post(
                    "/api/predict/bulk",
                    files={"file": ("single.csv", io.BytesIO(csv_single), "text/csv")},
                )
                self.assertEqual(r_single.status_code, 200)
                self.assertEqual([r["has_reviewer_history"] for r in r_single.json()["results"]], [True])

                # 5. XLSX with Reverse mixed ordering [False, True, False]
                df_rev = pd.DataFrame(
                    [
                        {"review_title": "X1", "review_text": "Unknown first.", "rating": 4, "reviewer_id": unknown, "product_id": "XR_1"},
                        {"review_title": "X2", "review_text": "Known second.", "rating": 5, "reviewer_id": known_2, "product_id": "XR_2"},
                        {"review_title": "X3", "review_text": "Null last.", "rating": 3, "reviewer_id": None, "product_id": "XR_3"},
                    ]
                )
                buf_rev = io.BytesIO()
                df_rev.to_excel(buf_rev, index=False, engine="openpyxl")
                buf_rev.seek(0)
                r_xrev = self.client.post(
                    "/api/predict/bulk",
                    files={"file": ("rev.xlsx", buf_rev, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                )
                self.assertEqual(r_xrev.status_code, 200)
                bx = r_xrev.json()
                self.assertEqual([r["product_id"] for r in bx["results"]], ["XR_1", "XR_2", "XR_3"])
                self.assertEqual([r["has_reviewer_history"] for r in bx["results"]], [False, True, False])
            finally:
                db_module.DB_PATH = orig_db

    def test_03_security_audit_gitignore_placeholders_backups_and_no_frontend_secrets(self):
        # 1. .env ignored by git + security exclusions in .gitignore
        gitignore_text = (BASE_DIR / ".gitignore").read_text(encoding="utf-8")
        for rule in (".env", "*.pem", "*.key", "*service_account*.json"):
            self.assertIn(rule, gitignore_text)

        gi_check = subprocess.run(
            ["git", "check-ignore", ".env"],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
        )
        self.assertEqual(gi_check.returncode, 0, msg=".env must be ignored by Git")

        # 2. .env.example contains placeholders only (no non-empty secrets)
        env_example = (BASE_DIR / ".env.example").read_text(encoding="utf-8")
        for line in env_example.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            self.assertIn("=", stripped)
            _, val = stripped.split("=", 1)
            self.assertEqual(val.strip(), "", msg=f"Non-empty value in .env.example: {stripped}")

        # 3. No hardcoded API secrets in static frontend files
        for asset in (BASE_DIR / "static" / "index.html", BASE_DIR / "static" / "js" / "app.js"):
            txt = asset.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"AIza[0-9A-Za-z\-_]{20,}", txt))
            self.assertIsNone(re.search(r"sk-[0-9A-Za-z]{20,}", txt))
            self.assertIsNone(re.search(r"(YELP_API_KEY|GEMINI_API_KEY|ETSY_API_KEY)\s*=\s*['\"][^'\"]+['\"]", txt))

        # 4. Backups and trained models directory remain intact
        self.assertTrue((BASE_DIR / "app" / "inference.py.backup").is_file())
        self.assertTrue((BASE_DIR / "app" / "main.py.backup").is_file())
        self.assertTrue((BASE_DIR / "ReviewShield_Models").is_dir())


if __name__ == "__main__":
    unittest.main()
