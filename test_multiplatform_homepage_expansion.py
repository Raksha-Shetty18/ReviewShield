"""
Mocked & offline regression test suite for:
- AJIO, Myntra, and Mamaearth upload-only platform integrations (Phases B, C, D)
- Unified platform capability registry & adapter interface (Phase E)
- Universal CSV / XLSX review import, mapping, validation & deduplication (Phase F)
- Complete SaaS Homepage redesign, responsive CSS & theme/accessibility JS (Phases G, H)
- Database, PDF reporting, Dashboard analytics & Security checks (Phases I, J, K)
- Preservation of Flipkart & existing 17 platforms (zero live APIs, zero paid services)
"""

import io
import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import pandas as pd
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

import app.database as db_module
import app.main as main_module
from app.main import app
from app.review_sources import (
    ConnectorStatus,
    IntegrationStatus,
    ReviewSourceManager,
    ReviewSourceRegistry,
)

BASE_DIR = Path(__file__).resolve().parent


def _isolated_db():
    tmpdir = tempfile.TemporaryDirectory()
    db_path = os.path.join(tmpdir.name, "multiplatform_test.db")
    orig_db = db_module.DB_PATH
    db_module.DB_PATH = db_path
    db_module.init_db()
    return tmpdir, orig_db, db_path


class TestMultiplatformHomepageExpansion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_01_ajio_myntra_mamaearth_upload_only_providers_and_no_live_http(self):
        registry = ReviewSourceRegistry()
        manager = ReviewSourceManager(registry)

        samples = [
            (
                "ajio",
                "https://www.ajio.com/netplay-slim-fit-cotton-shirt/p/469123456_blue",
                "469123456_blue",
                "https://www.ajio.com/cart",
            ),
            (
                "myntra",
                "https://www.myntra.com/shirts/roadster/roadster-cotton-shirt/18456723/buy",
                "18456723",
                "https://www.myntra.com/checkout",
            ),
            (
                "mamaearth",
                "https://mamaearth.in/product/onion-hair-oil-for-hair-regrowth-and-hair-fall-control",
                "onion-hair-oil-for-hair-regrowth-and-hair-fall-control",
                "https://mamaearth.in/terms-and-conditions",
            ),
        ]

        # Ensure httpx.Client is never called for upload-only platforms
        with patch("httpx.Client", side_effect=AssertionError("Live HTTP must never run for upload-only platforms")):
            for pid, valid_url, expected_id, invalid_url in samples:
                conn = registry.get_connector(pid)
                self.assertIsNotNone(conn)
                self.assertEqual(conn.integration_status, IntegrationStatus.UPLOAD_ONLY.value)
                self.assertFalse(conn.supports_permitted_public)
                self.assertTrue(conn.supports_csv_upload)

                val_ok = conn.validate_product_url(valid_url)
                self.assertTrue(val_ok["valid"], msg=f"Failed valid URL for {pid}: {val_ok}")
                self.assertEqual(val_ok["identifier"], expected_id)

                val_bad = conn.validate_product_url(invalid_url)
                self.assertFalse(val_bad["valid"], msg=f"Should reject non-product route for {pid}")

                # review validation helper
                self.assertTrue(conn.validate_review({"review_text": "Nice fabric", "rating": 4.0})["valid"])
                self.assertFalse(conn.validate_review({"review_text": "", "review_title": ""})["valid"])
                self.assertFalse(conn.validate_review({"review_text": "Ok", "rating": 9.0})["valid"])

                # fetch_and_normalize returns explicit restriction + CSV fallback without hitting network
                res_fetch = manager.fetch_and_normalize(valid_url)
                self.assertFalse(res_fetch["success"])
                self.assertEqual(res_fetch["status"], ConnectorStatus.ACCESS_RESTRICTED.value)
                self.assertEqual(res_fetch["platform_id"], pid)
                self.assertTrue(res_fetch["csv_fallback_recommended"])

                # /api/predict/product-url reports upload-only accurately
                r_purl = self.client.post("/api/predict/product-url", json={"url": valid_url})
                self.assertEqual(r_purl.status_code, 403)
                body = r_purl.json()
                self.assertEqual(body["platform"], pid)
                self.assertEqual(body["integration_status"], "UPLOAD_ONLY")
                self.assertFalse(body["supports_url_extraction"])
                self.assertTrue(body["csv_fallback_available"])

    def test_02_platform_capability_registry_endpoint_and_honest_labels(self):
        resp = self.client.get("/api/platforms/capabilities")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["total_platforms"], 20)
        self.assertTrue(data["csv_fallback_available"])
        by_id = {p["platform_id"]: p for p in data["platforms"]}

        for pid in ("steam", "apple_app_store", "wordpress", "etsy", "google_maps"):
            self.assertEqual(by_id[pid]["integration_status"], "API_AVAILABLE")
            self.assertEqual(by_id[pid]["status_label"], "API Available")
            self.assertTrue(by_id[pid]["supports_url_extraction"])

        for pid in ("flipkart", "amazon", "ebay", "walmart", "target", "bestbuy", "newegg", "aliexpress", "google_play"):
            self.assertEqual(by_id[pid]["integration_status"], "AUTHORIZED_URL_EXTRACTION")
            self.assertEqual(by_id[pid]["status_label"], "URL Analysis Available")
            self.assertTrue(by_id[pid]["supports_url_extraction"])

        for pid in ("ajio", "myntra", "mamaearth", "trustpilot", "g2", "yelp"):
            self.assertEqual(by_id[pid]["integration_status"], "UPLOAD_ONLY")
            self.assertEqual(by_id[pid]["status_label"], "Upload Only")
            self.assertFalse(by_id[pid]["supports_url_extraction"])
            self.assertTrue(by_id[pid]["supports_csv_upload"])

    def test_03_universal_csv_xlsx_upload_mapping_dedup_missing_meta_db_and_pdf(self):
        tmpdir, orig_db, db_path = _isolated_db()
        try:
            # 1. AJIO UTF-8 CSV with flexible column aliases, missing rating/date, empty rejected row, & exact dup
            ajio_csv = (
                "\ufefftitle,content,stars,reviewer,date,verified_purchase,helpful_votes,review_id\n"
                '"Great kurta","Soft cotton fabric and comfortable summer fit.",4,"Ananya",,"true",3,"AJ1"\n'
                '"Great kurta","Soft cotton fabric and comfortable summer fit.",4,"Ananya",,"true",3,"AJ1"\n'
                '"","",5,"EmptyRow","2026-10-01","false",0,"AJ_EMPTY"\n'
                '"Too tight!","AMAZING BEST SHIRT BUY NOW!!",,,2026-11-10,"yes",1,"AJ2"\n'
            ).encode("utf-8")

            r_csv = self.client.post(
                "/api/predict/bulk",
                files={"file": ("ajio_reviews.csv", io.BytesIO(ajio_csv), "text/csv")},
                data={
                    "platform_id": "ajio",
                    "product_name": "Netplay Slim Kurta",
                    "product_url": "https://www.ajio.com/netplay-slim-fit-kurta/p/469123456_blue",
                    "deduplicate": "true",
                },
            )
            self.assertEqual(r_csv.status_code, 200, msg=r_csv.text)
            b_csv = r_csv.json()
            self.assertEqual(b_csv["valid_count"], 2)
            self.assertEqual(b_csv["rejected_count"], 1)
            self.assertEqual(b_csv["duplicates_removed"], 1)
            self.assertEqual(b_csv["analyzed_count"], 2)
            self.assertEqual(b_csv["platform_id"], "ajio")
            self.assertEqual(b_csv["product_name"], "Netplay Slim Kurta")
            self.assertEqual(b_csv["column_mapping_used"]["review_text"], "content")
            self.assertEqual(b_csv["column_mapping_used"]["reviewer_name"], "reviewer")
            self.assertEqual(b_csv["column_mapping_used"]["rating"], "stars")

            # Missing rating on row 2 must remain None (not fabricated as 5.0), missing date on row 1 stays None
            row1, row2 = b_csv["results"][0], b_csv["results"][1]
            self.assertEqual(row1["rating"], 4.0)
            self.assertIsNone(row1["review_date"])
            self.assertTrue(row1["verified_purchase"])
            self.assertEqual(row1["helpful_votes"], 3)
            self.assertEqual(row1["product_id"], "469123456_blue")
            self.assertIsNone(row2["rating"])
            self.assertEqual(row2["review_date"], "2026-11-10")

            # Verify SQLite persistence stored NULL for missing date & missing rating, and source="csv_ajio"
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM analyzed_reviews WHERE batch_id = ? ORDER BY id ASC",
                (b_csv["batch_id"],),
            ).fetchall()
            conn.close()
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["source"], "csv_ajio")
            self.assertIsNone(rows[0]["review_date"])
            self.assertEqual(rows[0]["rating"], 4.0)
            self.assertIsNone(rows[1]["rating"])
            self.assertEqual(rows[1]["review_date"], "2026-11-10")

            # Verify PDF report generates cleanly for row with missing rating (None)
            r_pdf = self.client.get(f"/api/prediction/{row2['prediction_id']}/pdf")
            self.assertEqual(r_pdf.status_code, 200)
            self.assertEqual(r_pdf.headers.get("content-type"), "application/pdf")
            self.assertTrue(r_pdf.content.startswith(b"%PDF-"))

            # 2. Myntra & Mamaearth XLSX uploads with custom column mapping
            df_myntra = pd.DataFrame(
                [
                    {
                        "headline": "Color faded slightly",
                        "comment": "Fabric is breathable but shade lightened after two washes.",
                        "score": 3.0,
                        "reviewer_name": "Karan",
                        "created_at": "2026-11-12",
                    }
                ]
            )
            xlsx_buf = io.BytesIO()
            df_myntra.to_excel(xlsx_buf, index=False, engine="openpyxl")
            xlsx_buf.seek(0)
            r_myntra = self.client.post(
                "/api/predict/bulk",
                files={
                    "file": (
                        "myntra_export.xlsx",
                        xlsx_buf,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
                data={
                    "platform_id": "myntra",
                    "mapping_json": json.dumps({"review_title": "headline", "review_text": "comment"}),
                },
            )
            self.assertEqual(r_myntra.status_code, 200)
            self.assertEqual(r_myntra.json()["platform_id"], "myntra")
            self.assertEqual(r_myntra.json()["analyzed_count"], 1)

            df_mama = pd.DataFrame(
                [
                    {
                        "review": "Pleasant onion oil fragrance without sticky residue.",
                        "rating": 5.0,
                        "reviewer": "Sneha",
                    }
                ]
            )
            mama_buf = io.BytesIO()
            df_mama.to_excel(mama_buf, index=False, engine="openpyxl")
            mama_buf.seek(0)
            r_mama = self.client.post(
                "/api/predict/bulk",
                files={
                    "file": (
                        "mamaearth.xlsx",
                        mama_buf,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
                data={"platform_id": "mamaearth", "product_name": "Mamaearth Onion Hair Oil"},
            )
            self.assertEqual(r_mama.status_code, 200)
            self.assertEqual(r_mama.json()["platform_id"], "mamaearth")

            # 3. Dashboard stats & History reflect real platform breakdown & activity_by_day
            stats = self.client.get("/api/dashboard/stats").json()
            self.assertEqual(stats["total_analyzed"], 4)
            source_keys = {b["source_key"] for b in stats["platform_breakdown"]}
            self.assertTrue({"csv_ajio", "csv_myntra", "csv_mamaearth"}.issubset(source_keys))
            self.assertTrue(len(stats["activity_by_day"]) >= 1)

            hist = self.client.get("/api/history?limit=10").json()
            self.assertEqual(hist["total"], 4)
        finally:
            db_module.DB_PATH = orig_db
            tmpdir.cleanup()

    def test_04_redesigned_homepage_html_css_and_node_dom_interactions(self):
        html = (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")
        css = (BASE_DIR / "static" / "css" / "style.css").read_text(encoding="utf-8")
        soup = BeautifulSoup(html, "html.parser")

        # 1. Verify minimal Homepage contains ONLY brand header/hero copy, 3 action cards, and trust line
        pane_home = soup.find("section", id="pane-home")
        self.assertIsNotNone(pane_home)
        home_text = pane_home.get_text(" ", strip=True)
        for expected in (
            "AI-POWERED REVIEW ANALYSIS",
            "Trust What You Buy.",
            "Detect Fake Reviews.",
            "Analyze individual reviews, bulk files, or product URLs with ReviewShield's AI-powered detection system.",
            "Single Review",
            "Check an individual review.",
            "Analyze Single Review",
            "Bulk Reviews",
            "Analyze multiple reviews using CSV or Excel files.",
            "Upload Reviews",
            "Product URL Analysis",
            "Paste a supported product URL to extract and analyze available reviews.",
            "Analyze Product URL",
            "AI-powered detection | Multiple review sources | Detailed analysis reports",
        ):
            self.assertIn(expected, home_text)

        # Compact topbar has shield brand + Home/Dashboard/History/Theme toggle (and no duplicated long heading)
        topbar = soup.find("header", class_="topbar")
        self.assertIsNotNone(topbar)
        self.assertIn("ReviewShield", topbar.get_text(" ", strip=True))
        self.assertNotIn("ReviewShield – AI-Powered Fake Review Detection", topbar.get_text(" ", strip=True))
        topbar_tabs = {el.get("data-tab") for el in topbar.select(".topbar-nav-link")}
        self.assertEqual(topbar_tabs, {"home", "dashboard", "history"})

        self.assertIsNotNone(pane_home.find(id="btnHomeSingleReview"))
        self.assertIsNotNone(pane_home.find(id="btnHomeBulkReviews"))
        self.assertIsNotNone(pane_home.find(id="btnHomeProductUrl"))
        # Home must not contain charts, stats grids, platform catalog, or history tables
        self.assertEqual(len(pane_home.find_all("canvas")), 0)
        self.assertEqual(len(pane_home.find_all("table")), 0)
        self.assertIsNone(pane_home.find(class_="stats-grid"))
        self.assertIsNone(pane_home.find(id="homePlatformsGrid"))
        self.assertIsNone(pane_home.find(id="homeQuickAnalysisCard"))
        self.assertIsNone(pane_home.find(id="homeRecentHistoryBody"))

        # 2. Verify Analytics, Charts, Platform Integrations, and Recent History live in Dashboard
        pane_dash = soup.find("section", id="pane-dashboard")
        self.assertIsNotNone(pane_dash)
        for elem_id in (
            "dashboardStatsGrid",
            "kpiTotalPredictions",
            "kpiFakeDetected",
            "kpiGenuineDetected",
            "homeStatPlatforms",
            "chartDashboardPie",
            "chartDashboardHistory",
            "chartHomePlatforms",
            "chartHomeActivity",
            "homeQuickAnalysisCard",
            "homePlatformSelect",
            "homeUrlActionPanel",
            "homeUploadOnlyPanel",
            "homePlatformsGrid",
            "homePlatformSearch",
            "homeRecentHistoryTable",
            "homeRecentHistoryBody",
            "sampleReviewsContainer",
        ):
            self.assertIsNotNone(pane_dash.find(id=elem_id), msg=f"Missing Dashboard element #{elem_id}")

        # 3. Clear sidebar navigation + preserved upload/URL/settings/theme elements
        nav_labels = {
            el.get("data-tab"): el.find(class_="nav-text").get_text(strip=True)
            for el in soup.select(".sidebar-nav .nav-item")
            if el.find(class_="nav-text")
        }
        self.assertEqual(nav_labels.get("home"), "Home")
        self.assertEqual(nav_labels.get("dashboard"), "Dashboard")
        self.assertEqual(nav_labels.get("history"), "History")
        self.assertEqual(nav_labels.get("settings"), "Settings")

        for elem_id in (
            "bulkPlatformSelect",
            "bulkProductName",
            "bulkProductUrl",
            "productUrlPlatformSelect",
            "urlUploadOnlyNotice",
            "pane-settings",
            "btnThemeToggle",
            "btnMobileSidebar",
        ):
            self.assertIsNotNone(soup.find(id=elem_id), msg=f"Missing element #{elem_id}")

        # Responsive & accessibility CSS rules (no legacy 36px grid lines)
        self.assertNotIn("36px 36px", css)
        for token in (
            ".minimal-home-wrapper",
            ".minimal-home-grid",
            ".minimal-action-card",
            ".minimal-home-trust",
            ".home-header-brand",
            ".topbar-nav-links",
            ".dash-charts-grid",
            ".platform-catalog-grid",
            ":focus-visible",
            "[data-theme=\"dark\"]",
            "@media (max-width: 960px)",
            "@media (max-width: 768px)",
            "@media (max-width: 640px)",
        ):
            self.assertIn(token, css)

        # Node DOM verification against live FastAPI capabilities + tab switching + theme + mobile drawer
        caps_payload = self.client.get("/api/platforms/capabilities").json()
        node_code = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const caps = JSON.parse(process.argv[1]);
const appCode = fs.readFileSync(process.argv[2], "utf8");

function makeEl(id) {
  const classes = new Set();
  return {
    id: id || "",
    style: {},
    value: "",
    checked: true,
    textContent: "",
    _html: "",
    set innerHTML(v) {
      this._html = String(v || "");
      if (this._html === "") this.children = [];
    },
    get innerHTML() { return this._html; },
    children: [],
    attrs: {},
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      toggle: (c) => classes.has(c) ? classes.delete(c) : classes.add(c),
      contains: (c) => classes.has(c)
    },
    set className(v) { classes.clear(); String(v||"").split(/\s+/).filter(Boolean).forEach(c => classes.add(c)); },
    get className() { return Array.from(classes).join(" "); },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k] || null; },
    appendChild(child) { this.children.push(child); return child; },
    querySelectorAll() { return []; },
    addEventListener() {},
    scrollIntoView() {}
  };
}

const byId = {};
[
  "pageTitle", "appSidebar", "pane-home", "pane-dashboard", "pane-single-review",
  "pane-bulk-review", "pane-product-url", "pane-history", "pane-settings",
  "homePlatformSelect", "homeSelectedCapBadge", "homeSelectedPlatformSummary",
  "homeUrlActionPanel", "homeUploadOnlyPanel", "homeUploadOnlyTitle", "homeUploadOnlyNotice",
  "homePlatformsGrid", "homePlatformSearch", "homePlatformFilterChips",
  "kpiTotalPredictions", "kpiFakeDetected", "kpiFakePercent", "kpiGenuineDetected", "kpiGenuinePercent",
  "kpiTotalBatches", "homeStatPlatforms", "homeRecentHistoryBody",
  "themeToggleIcon", "themeToggleLabel", "bulkPlatformSelect"
].forEach(id => { byId[id] = makeEl(id); });
byId["pane-home"].classList.add("active");

const bodyEl = makeEl("body");
bodyEl.classList.add("is-home-view");

const context = {
  console,
  document: {
    documentElement: makeEl("html"),
    body: bodyEl,
    getElementById: (id) => byId[id] || null,
    querySelectorAll: (sel) => sel === ".tab-pane" ? [
      byId["pane-home"], byId["pane-dashboard"], byId["pane-single-review"],
      byId["pane-bulk-review"], byId["pane-product-url"], byId["pane-history"], byId["pane-settings"]
    ] : [],
    createElement: (tag) => makeEl(tag),
    addEventListener: () => {}
  },
  window: { location: { hash: "#home" }, addEventListener: () => {} },
  fetch: async (url) => ({
    ok: true,
    status: 200,
    async json() {
      if (url === "/api/platforms/capabilities") return caps;
      return { total_analyzed: 0, fake_count: 0, genuine_count: 0, fake_percentage: 0, genuine_percentage: 0, batch_count: 0, recent_activity: [], platform_breakdown: [], activity_by_day: [] };
    }
  }),
  alert: () => {}
};
vm.createContext(context);
vm.runInContext(appCode, context);

(async () => {
  await context.loadPlatformCapabilities();
  assert.strictEqual(byId["homeStatPlatforms"].textContent, "20");
  assert.strictEqual(byId["homePlatformsGrid"].children.length, 20);

  // Homepage 3 action routes open the exact target interfaces & toggle is-home-view
  context.switchTab("single-review");
  assert(byId["pane-single-review"].classList.contains("active"));
  assert(!bodyEl.classList.contains("is-home-view"));
  context.switchTab("bulk-review");
  assert(byId["pane-bulk-review"].classList.contains("active"));
  context.switchTab("product-url");
  assert(byId["pane-product-url"].classList.contains("active"));
  context.switchTab("dashboard");
  assert(byId["pane-dashboard"].classList.contains("active"));
  assert(!bodyEl.classList.contains("is-home-view"));
  context.switchTab("home");
  assert(byId["pane-home"].classList.contains("active"));
  assert(bodyEl.classList.contains("is-home-view"));

  // Dashboard Upload-Only selection (AJIO) hides active URL input panel and shows Upload Only guidance
  context.selectPlatformOnHome("ajio", false);
  assert.strictEqual(byId["homeSelectedCapBadge"].textContent, "Upload Only");
  assert.strictEqual(byId["homeUrlActionPanel"].style.display, "none");
  assert.strictEqual(byId["homeUploadOnlyPanel"].style.display, "block");
  assert(byId["homeUploadOnlyTitle"].textContent.includes("AJIO"));

  // Selecting Steam (API Available) shows URL input panel and hides Upload Only guidance
  context.selectPlatformOnHome("steam", false);
  assert.strictEqual(byId["homeSelectedCapBadge"].textContent, "API Available");
  assert.strictEqual(byId["homeUrlActionPanel"].style.display, "block");
  assert.strictEqual(byId["homeUploadOnlyPanel"].style.display, "none");

  // Filter chips isolate Upload Only platforms (6)
  context.setHomePlatformFilter("UPLOAD_ONLY", null);
  assert.strictEqual(byId["homePlatformsGrid"].children.length, 6);

  // Mobile sidebar & Theme toggles
  context.toggleMobileSidebar();
  assert(byId["appSidebar"].classList.contains("mobile-open"));
  context.toggleTheme();
  assert.strictEqual(context.document.documentElement.attrs["data-theme"], "dark");
  context.toggleTheme();
  assert.strictEqual(context.document.documentElement.attrs["data-theme"], "light");
})();
"""
        proc = subprocess.run(
            ["node", "-e", node_code, json.dumps(caps_payload), str(BASE_DIR / "static" / "js" / "app.js")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, msg=f"Node UI test failed:\n{proc.stderr}\n{proc.stdout}")

    def test_05_flipkart_apify_preservation_mocked(self):
        mock_items = [
            {
                "reviewId": "FK_REG_1",
                "title": "Crisp display",
                "text": "Good battery backup and bright screen outdoors.",
                "rating": 5,
                "author": "Rohan",
            }
        ]
        real_client_cls = httpx.Client
        with patch.dict(os.environ, {"APIFY_API_TOKEN": "mock_apify_token_not_live"}), patch(
            "httpx.Client",
            side_effect=lambda **kwargs: real_client_cls(
                transport=httpx.MockTransport(lambda req: httpx.Response(200, json=mock_items)),
                follow_redirects=True,
            ),
        ):
            r_fk = self.client.post(
                "/api/review-sources/fetch",
                json={"url": "https://www.flipkart.com/demo-phone/p/itm1234567890?pid=MOBREG1234567890", "analyze": False},
            )
            self.assertEqual(r_fk.status_code, 200)
            body = r_fk.json()
            self.assertTrue(body["success"])
            self.assertEqual(body["platform_id"], "flipkart")
            self.assertEqual(body["review_count"], 1)
            self.assertNotIn("mock_apify_token_not_live", json.dumps(body))


if __name__ == "__main__":
    unittest.main()
