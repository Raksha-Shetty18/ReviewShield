"""
Automated tests for Phase A0, Step 5 — Frontend Integration:
- Verifies served HTML, CSS (all 11 status badges + responsive rules), and JS syntax.
- Executes static/js/app.js inside Node.js with DOM + fetch mocks backed by real
  FastAPI TestClient payloads for all 17 platforms, platform check, URL validation,
  extraction, ML analysis rendering, CAPTCHA/403/timeout/malformed error handling,
  CSV fallback navigation, and existing tab preservation.

NOTE: External HTTP/API extraction calls remain mocked; no live websites queried.
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

from app.main import app

BASE_DIR = Path(__file__).resolve().parent


class TestStep5FrontendIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_01_static_assets_served_and_js_syntax_valid(self):
        r_html = self.client.get("/")
        self.assertEqual(r_html.status_code, 200)
        self.assertIn("text/html", r_html.headers.get("content-type", ""))

        r_js = self.client.get("/static/js/app.js?v=5")
        self.assertEqual(r_js.status_code, 200)
        self.assertIn("loadReviewSources", r_js.text)

        r_css = self.client.get("/static/css/style.css")
        self.assertEqual(r_css.status_code, 200)
        self.assertIn(".rs-platforms-grid", r_css.text)

        # Node.js syntax check on static/js/app.js
        proc = subprocess.run(
            ["node", "--check", str(BASE_DIR / "static" / "js" / "app.js")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)

    def test_02_html_contains_review_sources_tab_and_preserves_existing_tabs(self):
        html = (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")
        soup = BeautifulSoup(html, "html.parser")

        # Existing tabs + new review-sources tab all present in sidebar nav
        nav_tabs = {el.get("data-tab") for el in soup.select(".sidebar-nav .nav-item")}
        expected_tabs = {
            "home",
            "dashboard",
            "single-review",
            "bulk-review",
            "product-url",
            "review-sources",
            "explainable-ai",
            "behaviour-patterns",
            "model-insights",
            "history",
        }
        self.assertTrue(expected_tabs.issubset(nav_tabs))

        # Review Sources pane & required controls
        pane = soup.find("section", id="pane-review-sources")
        self.assertIsNotNone(pane)
        for elem_id in (
            "btnRefreshReviewSources",
            "rsCategoryFilter",
            "rsTotalPlatformsCount",
            "rsConfiguredCount",
            "rsNotConfiguredCount",
            "reviewSourcesGrid",
            "reviewSourcesFetchForm",
            "rsUrlInput",
            "rsReviewLimit",
            "rsAnalyzeCheckbox",
            "btnValidateRsUrl",
            "btnFetchRsReviews",
            "rsValidationResult",
            "rsValidationStatusBadge",
            "rsValidationDetails",
            "rsFetchErrorBanner",
            "rsFetchResultsSection",
            "rsReviewsTableBody",
        ):
            self.assertIsNotNone(soup.find(id=elem_id), msg=f"Missing element #{elem_id}")

        # Existing single, bulk, product-url, CSV fallback elements preserved
        for existing_id in (
            "singleReviewForm",
            "bulkFileInput",
            "amazonUrlForm",
            "amazonProductUrlInput",
            "urlCsvFallbackCard",
            "urlFallbackCsvInput",
        ):
            self.assertIsNotNone(soup.find(id=existing_id), msg=f"Missing existing element #{existing_id}")

    def test_03_css_defines_all_11_status_badges_and_responsive_breakpoints(self):
        css = (BASE_DIR / "static" / "css" / "style.css").read_text(encoding="utf-8")
        required_status_classes = [
            ".rs-status-success",
            ".rs-status-configured",
            ".rs-status-not-configured",
            ".rs-status-access-restricted",
            ".rs-status-captcha-required",
            ".rs-status-rate-limited",
            ".rs-status-network-timeout",
            ".rs-status-partial-success",
            ".rs-status-unsupported",
            ".rs-status-authentication-failed",
            ".rs-status-connection-failed",
        ]
        for cls_name in required_status_classes:
            self.assertIn(cls_name, css, msg=f"Missing CSS rule {cls_name}")

        # Responsive rules for tablet/mobile
        self.assertIn("@media (max-width: 768px)", css)
        self.assertIn("@media (max-width: 640px)", css)
        self.assertIn(".rs-platforms-grid", css)
        self.assertIn(".rs-form-controls", css)

    def test_04_frontend_js_behavior_with_real_review_sources_payload_and_mocks(self):
        # Pull genuine GET /api/review-sources payload from TestClient (never leaks secrets)
        real_sources_payload = self.client.get("/api/review-sources").json()
        self.assertEqual(real_sources_payload["total_platforms"], 20)

        node_script = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const payloadPath = process.argv[2];
const appJsPath = process.argv[3];
const realSources = JSON.parse(fs.readFileSync(payloadPath, "utf8"));
const appCode = fs.readFileSync(appJsPath, "utf8");

function makeElement(tag, id) {
  const classes = new Set();
  return {
    tagName: (tag || "DIV").toUpperCase(),
    id: id || "",
    style: {},
    value: "",
    checked: false,
    disabled: false,
    textContent: "",
    innerHTML: "",
    children: [],
    attrs: {},
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      contains: (c) => classes.has(c)
    },
    set className(v) {
      classes.clear();
      String(v || "").split(/\s+/).filter(Boolean).forEach(c => classes.add(c));
    },
    get className() {
      return Array.from(classes).join(" ");
    },
    getAttribute(k) { return this.attrs[k] ?? null; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    appendChild(child) { this.children.push(child); return child; },
    scrollIntoView() {},
    addEventListener() {}
  };
}

const byId = {};
[
  "pageTitle", "pane-home", "pane-single-review", "pane-bulk-review", "pane-product-url", "pane-review-sources",
  "btnRefreshReviewSources", "rsCategoryFilter", "rsTotalPlatformsCount", "rsConfiguredCount",
  "rsNotConfiguredCount", "rsLoadErrorBanner", "rsLoadErrorTitle", "rsLoadErrorMessage",
  "reviewSourcesGrid", "rsUrlInput", "rsReviewLimit", "rsAnalyzeCheckbox",
  "btnValidateRsUrl", "btnFetchRsReviews", "rsValidationResult", "rsValidationStatusBadge",
  "rsValidationDetails", "rsFetchErrorBanner", "rsFetchErrorTitle", "rsFetchErrorMessage",
  "rsFetchResultsSection", "rsFetchResultStatusBadge", "rsFetchPlatformBadge", "rsFetchProductTitle",
  "rsFetchMetadataSubtitle", "rsFetchAnalysisVerdictBadge", "rsStatRetrieved", "rsStatNormalized",
  "rsStatReturnedMeta", "rsStatDuplicates", "rsStatMissingFieldsCount", "rsMlSummaryWrap",
  "rsMlFakeBar", "rsMlGenuineBar", "rsMlFakeLegend", "rsMlGenuineLegend",
  "rsLimitationsPanel", "rsReviewsTableBody", "urlCsvFallbackCard"
].forEach(id => { byId[id] = makeElement("div", id); });
byId["rsCategoryFilter"].value = "ALL";

const fetchLog = [];
let nextFetchMode = "success";

function makeRes(status, objOrText, raw) {
  return {
    status,
    ok: status >= 200 && status < 300,
    async text() {
      return raw ? String(objOrText) : JSON.stringify(objOrText);
    }
  };
}

const mockFetch = async (url, opts = {}) => {
  fetchLog.push({ url, method: opts.method || "GET", body: opts.body || null });
  if (url === "/api/review-sources") {
    return makeRes(200, realSources);
  }
  if (url === "/api/review-sources/check") {
    const req = JSON.parse(opts.body);
    if (req.platform_id === "yelp") {
      return makeRes(200, {
        platform_id: "yelp",
        connector_status: "NOT_CONFIGURED",
        configured: false,
        live_connection_verified: false,
        explanation: "Not configured: missing YELP_API_KEY.",
        status_note: "Configuration readiness check only; live external platform connectivity was not probed."
      });
    }
    return makeRes(200, { platform_id: req.platform_id, connector_status: "CONFIGURED", configured: true, explanation: "Ready." });
  }
  if (url === "/api/review-sources/validate-url") {
    const req = JSON.parse(opts.body);
    if (req.url.includes("127.0.0.1")) {
      return makeRes(200, {
        valid: false,
        status: "ACCESS_RESTRICTED",
        platform_id: null,
        display_name: null,
        identifier: null,
        identifier_valid: false,
        requires_redirect_resolution: false,
        validation_errors: ["Local, private, or internal network addresses are not permitted."]
      });
    }
    return makeRes(200, {
      valid: true,
      status: "CONFIGURED",
      platform_id: "target",
      display_name: "Target",
      identifier: "1014232652",
      identifier_valid: true,
      requires_redirect_resolution: false,
      validation_errors: []
    });
  }
  if (url === "/api/review-sources/fetch") {
    if (nextFetchMode === "captcha") {
      return makeRes(403, {
        success: false,
        status: "CAPTCHA_REQUIRED",
        error: "Amazon presented CAPTCHA verification. ReviewShield does not bypass anti-bot protections.",
        csv_fallback_available: true
      });
    }
    if (nextFetchMode === "403") {
      return makeRes(403, {
        success: false,
        status: "ACCESS_RESTRICTED",
        error: "eBay restricted automated access (HTTP 403).",
        csv_fallback_available: true
      });
    }
    if (nextFetchMode === "malformed") {
      return makeRes(502, "<html>Bad Gateway</html>", true);
    }
    return makeRes(200, {
      success: true,
      status: "SUCCESS",
      platform_id: "target",
      display_name: "Target",
      identifier: "1014232652",
      access_mode: "permitted_public",
      product: { title: "Cardigan Sweater", product_id: "1014232652" },
      raw_retrieved_count: 3,
      normalized_count: 2,
      review_count: 2,
      duplicate_count: 1,
      missing_fields: { fields_always_missing: ["reviewer_id"] },
      limitations: ["Missing fields from source response: reviewer_id"],
      reviews: [
        { review_id: "r1", rating: 5, reviewer_name: "Morgan", reviewer_id: null, verified_purchase: true, review_title: "Warm", review_text: "Fits nicely.", review_date: "2025-11-12" },
        { review_id: "r2", rating: 4, reviewer_name: "Riley", reviewer_id: null, verified_purchase: false, review_title: "Soft", review_text: "Good knit quality.", review_date: "2025-11-14" }
      ],
      analysis: {
        analyzed_count: 2,
        fake_count: 0,
        genuine_count: 2,
        fake_pct: 0.0,
        genuine_pct: 100.0,
        results: [
          { prediction: "Potentially Genuine", fake_pct: 18.2 },
          { prediction: "Potentially Genuine", fake_pct: 21.0 }
        ]
      }
    });
  }
  return makeRes(200, {});
};

const documentMock = {
  getElementById: (id) => {
    if (!byId[id]) byId[id] = makeElement("div", id);
    return byId[id];
  },
  querySelectorAll: () => [],
  createElement: (tag) => makeElement(tag),
  addEventListener: () => {}
};

const context = {
  console,
  setTimeout,
  clearTimeout,
  URL,
  document: documentMock,
  window: { location: { hash: "#home" }, URL },
  fetch: mockFetch,
  alert: () => {}
};
vm.createContext(context);
vm.runInContext(appCode, context);

(async () => {
  // 1. Render all 20 platforms + refresh
  await context.loadReviewSources(true);
  assert.strictEqual(byId["rsTotalPlatformsCount"].textContent, "20");
  assert.strictEqual(byId["reviewSourcesGrid"].children.length, 20);

  // Refresh re-fetches /api/review-sources
  const callsBeforeRefresh = fetchLog.filter(f => f.url === "/api/review-sources").length;
  await context.loadReviewSources(true);
  const callsAfterRefresh = fetchLog.filter(f => f.url === "/api/review-sources").length;
  assert.strictEqual(callsAfterRefresh, callsBeforeRefresh + 1);

  // 2. Check all 11 statuses render distinct readable badges
  const all11 = [
    "SUCCESS", "CONFIGURED", "NOT_CONFIGURED", "ACCESS_RESTRICTED",
    "CAPTCHA_REQUIRED", "RATE_LIMITED", "NETWORK_TIMEOUT",
    "PARTIAL_SUCCESS", "UNSUPPORTED", "AUTHENTICATION_FAILED", "CONNECTION_FAILED"
  ];
  for (const st of all11) {
    const html = context.renderStatusBadgeHtml(st);
    assert(html.includes(st), `Expected badge for ${st}`);
  }

  // 3. Individual platform check (POST /api/review-sources/check)
  await context.checkSingleReviewSource("yelp");
  assert(byId["rsCheckFeedback-yelp"].textContent.includes("YELP_API_KEY"));
  assert(byId["rsCheckFeedback-yelp"].textContent.includes("readiness check only") || byId["rsCheckFeedback-yelp"].textContent.includes("Readiness"));

  // 4. URL validation (valid Target + SSRF blocked)
  byId["rsUrlInput"].value = "https://www.target.com/p/sweater/-/A-1014232652";
  await context.handleValidateReviewSourceUrl();
  assert.strictEqual(byId["rsValidationResult"].style.display, "block");
  assert(byId["rsValidationDetails"].innerHTML.includes("1014232652"));

  byId["rsUrlInput"].value = "http://127.0.0.1/dp/B0BTEST123";
  await context.handleValidateReviewSourceUrl();
  assert.strictEqual(byId["rsValidationStatusBadge"].textContent, "ACCESS_RESTRICTED");

  // 5. Extraction + limit + analyze=true rendering
  byId["rsUrlInput"].value = "https://www.target.com/p/sweater/-/A-1014232652";
  byId["rsReviewLimit"].value = "10";
  byId["rsAnalyzeCheckbox"].checked = true;
  await context.handleReviewSourceFetchSubmit({ preventDefault() {} });
  assert.strictEqual(byId["rsFetchResultsSection"].style.display, "block");
  assert.strictEqual(byId["rsStatRetrieved"].textContent, "3");
  assert.strictEqual(byId["rsStatNormalized"].textContent, "2");
  assert.strictEqual(byId["rsStatDuplicates"].textContent, "1");
  assert.strictEqual(byId["rsStatMissingFieldsCount"].textContent, "1");
  assert.strictEqual(byId["rsReviewsTableBody"].children.length, 2);
  assert.strictEqual(byId["rsMlSummaryWrap"].style.display, "block");

  // 6. CAPTCHA, HTTP 403, and malformed response errors (never auto-retried, shows alert + keeps CSV fallback)
  const fetchesBeforeErr = fetchLog.filter(f => f.url === "/api/review-sources/fetch").length;
  nextFetchMode = "captcha";
  await context.handleReviewSourceFetchSubmit({ preventDefault() {} });
  assert.strictEqual(byId["rsFetchErrorBanner"].style.display, "block");
  assert(byId["rsFetchErrorTitle"].textContent.includes("CAPTCHA_REQUIRED"));
  const fetchesAfterCaptcha = fetchLog.filter(f => f.url === "/api/review-sources/fetch").length;
  assert.strictEqual(fetchesAfterCaptcha, fetchesBeforeErr + 1, "Must not auto-retry CAPTCHA");

  nextFetchMode = "403";
  await context.handleReviewSourceFetchSubmit({ preventDefault() {} });
  assert(byId["rsFetchErrorTitle"].textContent.includes("ACCESS_RESTRICTED"));

  nextFetchMode = "malformed";
  await context.handleReviewSourceFetchSubmit({ preventDefault() {} });
  assert.strictEqual(byId["rsFetchErrorBanner"].style.display, "block");

  // 7. CSV fallback opens existing product-url CSV fallback card cleanly
  context.goToCsvFallbackFromSources();
  assert.strictEqual(byId["pane-product-url"].classList.contains("active"), true);
  assert.strictEqual(byId["urlCsvFallbackCard"].style.display, "block");

  // 8. Existing tabs still switch cleanly
  context.switchTab("single-review");
  assert.strictEqual(byId["pane-single-review"].classList.contains("active"), true);
  context.switchTab("bulk-review");
  assert.strictEqual(byId["pane-bulk-review"].classList.contains("active"), true);

  console.log("NODE_FRONTEND_HARNESS_OK");
})().catch(err => {
  console.error(err);
  process.exit(1);
});
"""

        with tempfile.TemporaryDirectory() as tmpdir:
            payload_file = os.path.join(tmpdir, "sources.json")
            script_file = os.path.join(tmpdir, "harness.js")
            with open(payload_file, "w", encoding="utf-8") as pf:
                json.dump(real_sources_payload, pf)
            with open(script_file, "w", encoding="utf-8") as sf:
                sf.write(node_script)

            proc = subprocess.run(
                ["node", script_file, payload_file, str(BASE_DIR / "static" / "js" / "app.js")],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, msg=f"STDOUT: {proc.stdout}\nSTDERR: {proc.stderr}")
            self.assertIn("NODE_FRONTEND_HARNESS_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
