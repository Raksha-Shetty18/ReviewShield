"""
Mocked unit & integration tests for improved Flipkart URL analysis workflow.

Covers:
1. Valid Flipkart URLs (direct product, product-reviews, pid/lid, short dl.flipkart.com links).
2. Rejection of invalid URLs, non-product paths, SSRF/unsafe redirects, and arbitrary/invalid IDs.
3. Strict rejection of product/seller aggregate ratings as customer review text.
4. Authorized licensed provider workflow (pagination, deduplication, limits, ML scoring,
   PDF report generation) and explicit rejection of Affiliate-only official API claims.
5. Error handling: empty reviews (404), HTTP 401/403/429, soft-block HTTP 200 CAPTCHA,
   timeouts, malformed JSON payloads, and CSV/XLSX fallback through /api/predict/bulk.

All HTTP calls use httpx.MockTransport; isolated temporary SQLite databases are used.
No live Flipkart or external API requests are made.
"""

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import pandas as pd
from fastapi.testclient import TestClient

import app.database as db_module
from app.extractors.base import (
    InvalidIdentifierError,
    PlatformAccessRestrictedError,
    PlatformReviewsUnavailableError,
    UnsafeRedirectError,
)
from app.extractors.flipkart import FlipkartReviewExtractor
from app.main import app
from app.review_sources.base import ConnectorError, ConnectorStatus
from app.review_sources.providers.flipkart import FlipkartConnector

BASE_DIR = Path(__file__).resolve().parent
_REAL_HTTPX_CLIENT = httpx.Client


def _mock_httpx_client(handler):
    return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler), follow_redirects=True)


class TestFlipkartUrlAnalysis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_01_valid_and_invalid_urls_and_product_id_validation(self):
        # Valid direct, review, and FSN/ITM product URLs
        self.assertEqual(
            FlipkartReviewExtractor.extract_product_id("https://www.flipkart.com/item/p/itm1234567890"),
            "itm1234567890",
        )
        self.assertEqual(
            FlipkartReviewExtractor.extract_product_id(
                "https://www.flipkart.com/pixel-phone/product-reviews/itm9988776655?pid=MOBG6VF5Q82T3X9M"
            ),
            "MOBG6VF5Q82T3X9M",
        )
        self.assertEqual(
            FlipkartReviewExtractor.extract_product_id(
                "https://www.flipkart.com/product-item/p/itm123?lid=LSTMOBG6VF5Q82T3X9MABCDEF"
            ),
            "LSTMOBG6VF5Q82T3X9MABCDEF",
        )

        # Short share URLs require non-empty share code path
        self.assertTrue(FlipkartReviewExtractor.is_short_or_share_url("https://dl.flipkart.com/s/tOg9!GNNNN"))
        self.assertFalse(FlipkartReviewExtractor.is_short_or_share_url("https://dl.flipkart.com/"))
        self.assertFalse(FlipkartReviewExtractor.is_short_or_share_url("https://dl.flipkart.com/s/"))

        # Arbitrary, numeric-only, dictionary-word, or non-product URLs MUST NOT validate as products
        invalid_urls = [
            "https://www.flipkart.com/p/arbitraryid",
            "https://www.flipkart.com/p/products",
            "https://www.flipkart.com/p/itmarketing",
            "https://www.flipkart.com/p/1234567890",
            "https://www.flipkart.com/item?pid=abc123",
            "https://www.flipkart.com/item?pid=123456789012",
            "https://www.flipkart.com/item?pid=ARBITRARYWORD",
            "https://www.flipkart.com/search?q=earbuds&pid=MOBG6VF5Q82T3X9M",
            "https://www.flipkart.com/account/orders?pid=MOBG6VF5Q82T3X9M",
            "https://dl.flipkart.com/",
        ]
        for bad_url in invalid_urls:
            self.assertIsNone(
                FlipkartReviewExtractor.extract_product_id(bad_url),
                msg=f"Arbitrary/invalid product ID should not extract for {bad_url}",
            )
            r_val = self.client.post("/api/review-sources/validate-url", json={"url": bad_url})
            self.assertEqual(r_val.status_code, 200)
            self.assertFalse(r_val.json()["valid"], msg=f"validate-url unexpectedly accepted {bad_url}")

            r_purl = self.client.post("/api/predict/product-url", json={"url": bad_url})
            self.assertEqual(r_purl.status_code, 400, msg=f"product-url should return 400 for {bad_url}")

        # Short URL resolving to unrelated domain or invalid target product page must fail safely
        def _evil_short_handler(req: httpx.Request) -> httpx.Response:
            if "dl.flipkart.com" in str(req.url):
                return httpx.Response(302, headers={"Location": "https://evil.example.org/phish"})
            return httpx.Response(200, text="<html></html>")

        with self.assertRaises(UnsafeRedirectError):
            FlipkartReviewExtractor().extract(
                "https://dl.flipkart.com/s/tOg9!GNNNN",
                client=_mock_httpx_client(_evil_short_handler),
            )

        def _non_product_short_target(req: httpx.Request) -> httpx.Response:
            if "dl.flipkart.com" in str(req.url):
                return httpx.Response(
                    302, headers={"Location": "https://www.flipkart.com/search?q=laptop"}
                )
            return httpx.Response(200, text="<html><body>Search results</body></html>")

        with self.assertRaises(InvalidIdentifierError):
            FlipkartReviewExtractor().extract(
                "https://dl.flipkart.com/s/tOg9!GNNNN",
                client=_mock_httpx_client(_non_product_short_target),
            )

    def test_02_rejects_aggregate_and_seller_ratings_as_customer_review_text(self):
        # Page with JSON-LD AggregateRating + HTML rating cards containing only ratings/counters, NO review text
        ratings_only_html = """
        <html>
          <head>
            <title>Widget Pro - Flipkart</title>
            <script type="application/ld+json">
              {
                "@type": "Product",
                "name": "Widget Pro",
                "aggregateRating": {"@type": "AggregateRating", "ratingValue": "4.4", "reviewCount": "980"},
                "review": [
                  {"@type": "Review", "name": "4.5 ★", "reviewBody": "", "reviewRating": {"ratingValue": 5}},
                  {"@type": "Review", "name": "Seller Rating: 4.8", "reviewBody": "", "reviewRating": {"ratingValue": 5}}
                ]
              }
            </script>
          </head>
          <body>
            <span class="VU-ZEz">Widget Pro</span>
            <div class="cPHDOP">
              <div class="col EPCmJX">
                <div class="XQDdHH">4.5</div>
                <p class="z9E0IG">4.5 out of 5 stars</p>
              </div>
              <div class="col EPCmJX">
                <div class="XQDdHH">4.8</div>
                <p class="z9E0IG">1,234 Ratings &amp; 56 Reviews</p>
              </div>
            </div>
          </body>
        </html>
        """
        parsed = FlipkartReviewExtractor.parse_html(ratings_only_html, product_id="MOBG6VF5Q82T3X9M")
        self.assertEqual(parsed["reviews"], [])

        # Extracting via extractor must raise unavailable (not invent reviews or report success)
        with patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False):
            with self.assertRaises(PlatformReviewsUnavailableError):
                FlipkartReviewExtractor().extract(
                    "https://www.flipkart.com/widget-pro/p/itm9988776655?pid=MOBG6VF5Q82T3X9M",
                    client=_mock_httpx_client(lambda req: httpx.Response(200, text=ratings_only_html)),
                )

    def test_03_authorized_provider_end_to_end_ml_and_pdf_report(self):
        # Affiliate credentials alone do not expose customer review text
        connector = FlipkartConnector()
        with patch.dict(
            os.environ,
            {"FLIPKART_AFFILIATE_ID": "aff1", "FLIPKART_AFFILIATE_TOKEN": "tok1"},
            clear=False,
        ):
            with self.assertRaises(ConnectorError) as ctx:
                connector.fetch_via_official_api(
                    "https://www.flipkart.com/widget/p/itm1234567890",
                    "itm1234567890",
                )
            self.assertEqual(ctx.exception.status, ConnectorStatus.UNSUPPORTED)
            self.assertIn("aggregate", ctx.exception.message.lower())

        # Authorized provider with paginated JSON responses + aggregate record filtered + ML scoring + PDF
        seen_provider_pages = []

        def _provider_handler(req: httpx.Request) -> httpx.Response:
            if req.url.host == "dl.flipkart.com":
                return httpx.Response(
                    302,
                    headers={
                        "Location": "https://www.flipkart.com/audio-buds/p/itm9988776655?pid=ACCG6VF5Q82T3X9M"
                    },
                )
            if req.url.host == "www.flipkart.com":
                return httpx.Response(200, text="<html><head><title>Flipkart</title></head></html>")
            page = int(req.url.params.get("page", "1"))
            seen_provider_pages.append(page)
            if page == 1:
                return httpx.Response(
                    200,
                    json={
                        "product_title": "Flipkart Audio Buds ANC",
                        "has_next_page": True,
                        "reviews": [
                            {
                                "review_id": "fk_prov_1",
                                "review_title": "AMAZING MIRACLE BUDS!!",
                                "review_text": "Best product on earth!! 1000% buy now five stars!!",
                                "rating": 5,
                                "reviewer_name": "PromoRater",
                                "review_date": "2026-11-10",
                                "verified_purchase": False,
                            },
                            {
                                "review_id": "agg_ignore",
                                "is_aggregate_rating": True,
                                "rating": 4.4,
                                "review_text": "4.4",
                            },
                        ],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "product_title": "Flipkart Audio Buds ANC",
                    "has_next_page": False,
                    "reviews": [
                        {
                            "review_id": "fk_prov_1",  # duplicate across pages
                            "review_title": "AMAZING MIRACLE BUDS!!",
                            "review_text": "Best product on earth!! 1000% buy now five stars!!",
                            "rating": 5,
                        },
                        {
                            "review_id": "fk_prov_2",
                            "review_title": "Balanced sound for daily metro rides",
                            "review_text": (
                                "Used these earbuds for three weeks. Battery lasts about six hours with ANC on, "
                                "and the charging case fits cleanly in a jeans pocket."
                            ),
                            "rating": 4,
                            "reviewer_name": "Kiran R.",
                            "review_date": "2026-11-08",
                            "verified_purchase": True,
                            "helpful_votes": 9,
                        },
                    ],
                },
            )

        tmpdir = tempfile.TemporaryDirectory()
        orig_db = db_module.DB_PATH
        db_module.DB_PATH = os.path.join(tmpdir.name, "flipkart_provider_e2e.db")
        db_module.init_db()
        try:
            env_vars = {
                "APIFY_API_TOKEN": "",
                "REVIEW_PROVIDER_API_KEY": "licensed_fk_provider_secret",
                "FLIPKART_REVIEW_PROVIDER_URL": "https://reviews-provider.example.com/v1/flipkart/reviews",
            }
            with patch.dict(os.environ, env_vars, clear=False):
                self.assertEqual(connector.select_access_method(), "third_party_provider")

                # Direct /api/review-sources/fetch with analyze=True
                with patch(
                    "httpx.Client",
                    side_effect=lambda *a, **kw: _mock_httpx_client(_provider_handler),
                ):
                    r_fetch = self.client.post(
                        "/api/review-sources/fetch",
                        json={
                            "url": "https://dl.flipkart.com/s/tOg9!GNNNN",
                            "max_pages": 2,
                            "analyze": True,
                        },
                    )
                self.assertEqual(r_fetch.status_code, 200, r_fetch.text)
                fbody = r_fetch.json()
                self.assertTrue(fbody["success"])
                self.assertEqual(fbody["platform_id"], "flipkart")
                self.assertEqual(fbody["access_mode"], "third_party_provider")
                self.assertEqual(fbody["review_count"], 2)
                self.assertEqual(fbody["analysis"]["analyzed_count"], 2)
                self.assertEqual(
                    fbody["analysis"]["fake_count"] + fbody["analysis"]["genuine_count"],
                    2,
                )
                # /api/review-sources/fetch does not auto-persist into dashboard DB
                self.assertFalse(fbody["persisted_to_db"])
                self.assertEqual(self.client.get("/api/dashboard/stats").json()["total_analyzed"], 0)

                # /api/predict/product-url ALSO uses configured authorized provider -> ML -> SQLite -> Dashboard -> PDF
                with patch(
                    "app.extractors.flipkart.httpx.Client",
                    side_effect=lambda *a, **kw: _mock_httpx_client(_provider_handler),
                ):
                    r_prov_purl = self.client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.flipkart.com/audio-buds/p/itm9988776655?pid=ACCG6VF5Q82T3X9M"},
                    )
                self.assertEqual(r_prov_purl.status_code, 200, r_prov_purl.text)
                p_prov_body = r_prov_purl.json()
                self.assertEqual(p_prov_body["platform"], "flipkart")
                self.assertEqual(p_prov_body["analyzed_count"], 1)
                prov_pred_id = p_prov_body["results"][0]["prediction_id"]
                self.assertEqual(self.client.get("/api/dashboard/stats").json()["total_analyzed"], 1)
                self.assertEqual(self.client.get(f"/api/history?search={prov_pred_id}").json()["total"], 1)
                r_prov_pdf = self.client.get(f"/api/prediction/{prov_pred_id}/pdf")
                self.assertEqual(r_prov_pdf.status_code, 200)
                self.assertTrue(r_prov_pdf.content.startswith(b"%PDF-"))

                # Authorized provider omitting review_id across 2 pages keeps distinct reviews
                def _no_id_handler(req: httpx.Request) -> httpx.Response:
                    pg = int(req.url.params.get("page", "1"))
                    if pg == 1:
                        return httpx.Response(200, json={"has_next_page": True, "reviews": [{"review_title": "First no-id", "review_text": "Solid speaker audio.", "rating": 5}]})
                    return httpx.Response(200, json={"has_next_page": False, "reviews": [{"review_title": "Second no-id", "review_text": "Compact size for travel.", "rating": 4}]})

                no_id_res = FlipkartReviewExtractor().extract(
                    "https://www.flipkart.com/audio-buds/p/itm9988776655?pid=ACCG6VF5Q82T3X9M",
                    client=_mock_httpx_client(_no_id_handler),
                    max_pages=2,
                )
                self.assertEqual(len(no_id_res["reviews"]), 2)
                self.assertNotEqual(no_id_res["reviews"][0]["review_id"], no_id_res["reviews"][1]["review_id"])

            # Without provider credentials configured -> /api/predict/product-url uses permitted HTML -> SQLite & PDF
            html_page = """
            <html><head><title>Flipkart Audio Buds ANC - Flipkart</title></head><body>
              <span class="VU-ZEz">Flipkart Audio Buds ANC</span>
              <div class="cPHDOP">
                <div class="col EPCmJX">
                  <div class="XQDdHH">5</div>
                  <p class="z9E0IG">AMAZING MIRACLE BUDS!!</p>
                  <div class="ZmyHeo"><div>Best product on earth!! 1000% buy now five stars!!</div></div>
                  <p class="_2sc7ZR _2V5EHH">Promo</p><p class="_2sc7ZR">10 Nov, 2026</p>
                </div>
              </div>
            </body></html>
            """
            with patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False):
                with patch(
                    "app.extractors.flipkart.httpx.Client",
                    side_effect=lambda *a, **kw: _mock_httpx_client(lambda req: httpx.Response(200, text=html_page)),
                ):
                    r_purl = self.client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.flipkart.com/audio-buds/p/itm9988776655?pid=ACCG6VF5Q82T3X9M"},
                    )
            self.assertEqual(r_purl.status_code, 200, r_purl.text)
            pbody = r_purl.json()
            self.assertEqual(pbody["platform"], "flipkart")
            self.assertEqual(pbody["analyzed_count"], 1)
            pred_id = pbody["results"][0]["prediction_id"]
            self.assertTrue(pred_id.startswith("PRED_"))
            self.assertEqual(self.client.get("/api/dashboard/stats").json()["total_analyzed"], 2)

            r_pdf = self.client.get(f"/api/prediction/{pred_id}/pdf")
            self.assertEqual(r_pdf.status_code, 200)
            self.assertEqual(r_pdf.headers.get("content-type"), "application/pdf")
            self.assertTrue(r_pdf.content.startswith(b"%PDF-"))
        finally:
            db_module.DB_PATH = orig_db
            tmpdir.cleanup()

    def test_04_public_pagination_error_statuses_and_csv_xlsx_fallback(self):
        # 1. Public multi-page HTML keeps distinct page review IDs (not dropped as false fk_1 dup)
        page1_html = """
        <html><body><span class="VU-ZEz">Laptop Stand</span>
          <div class="cPHDOP"><div class="col EPCmJX">
            <div class="XQDdHH">5</div><p class="z9E0IG">Page One Title</p>
            <div class="ZmyHeo"><div>Sturdy hinge holds laptop well on desk.</div></div>
            <p class="_2sc7ZR _2V5EHH">UserA</p><p class="_2sc7ZR">01 Nov, 2026</p>
          </div></div>
        </body></html>
        """
        page2_html = """
        <html><body><span class="VU-ZEz">Laptop Stand</span>
          <div class="cPHDOP"><div class="col EPCmJX">
            <div class="XQDdHH">4</div><p class="z9E0IG">Page Two Title</p>
            <div class="ZmyHeo"><div>Lightweight aluminum alloy, easy to fold into backpack.</div></div>
            <p class="_2sc7ZR _2V5EHH">UserB</p><p class="_2sc7ZR">02 Nov, 2026</p>
          </div></div>
        </body></html>
        """

        def _paginated_handler(req: httpx.Request) -> httpx.Response:
            if "page=2" in str(req.url):
                return httpx.Response(200, text=page2_html)
            return httpx.Response(200, text=page1_html)

        with patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False):
            fk_res = FlipkartReviewExtractor().extract(
                "https://www.flipkart.com/laptop-stand/p/itm1234567890",
                client=_mock_httpx_client(_paginated_handler),
                max_pages=2,
            )
            self.assertEqual(len(fk_res["reviews"]), 2)
            self.assertNotEqual(fk_res["reviews"][0]["review_id"], fk_res["reviews"][1]["review_id"])

            # 2. HTTP 200 CAPTCHA soft-block must trigger access restriction
            captcha_200 = "<html><head><title>Verification</title></head><body>Please verify you are human</body></html>"
            with self.assertRaises(PlatformAccessRestrictedError):
                FlipkartReviewExtractor().extract(
                    "https://www.flipkart.com/laptop-stand/p/itm1234567890",
                    client=_mock_httpx_client(lambda req: httpx.Response(200, text=captcha_200)),
                )

        # 3. Provider errors: 401, 403, 429, timeout, malformed JSON, empty reviews -> clean status mapping
        conn = FlipkartConnector()
        env_prov = {
            "APIFY_API_TOKEN": "",
            "REVIEW_PROVIDER_API_KEY": "prov_key_123",
            "FLIPKART_REVIEW_PROVIDER_URL": "https://reviews-provider.example.com/v1/flipkart",
        }
        fk_url = "https://www.flipkart.com/laptop-stand/p/itm1234567890"
        with patch.dict(os.environ, env_prov, clear=False):
            for status_code, expected_status in (
                (401, ConnectorStatus.AUTHENTICATION_FAILED),
                (403, ConnectorStatus.ACCESS_RESTRICTED),
                (429, ConnectorStatus.RATE_LIMITED),
            ):
                with self.assertRaises(ConnectorError) as ctx:
                    conn.fetch_reviews(
                        fk_url,
                        client=_mock_httpx_client(lambda req, sc=status_code: httpx.Response(sc, json={"error": "err"})),
                    )
                self.assertEqual(ctx.exception.status, expected_status)

            def _timeout_handler(req: httpx.Request):
                raise httpx.ReadTimeout("timed out", request=req)

            with self.assertRaises(ConnectorError) as ctx_to:
                conn.fetch_reviews(fk_url, client=_mock_httpx_client(_timeout_handler))
            self.assertEqual(ctx_to.exception.status, ConnectorStatus.NETWORK_TIMEOUT)

            with self.assertRaises(ConnectorError) as ctx_bad_json:
                conn.fetch_reviews(
                    fk_url,
                    client=_mock_httpx_client(lambda req: httpx.Response(200, text="<html>not json</html>")),
                )
            self.assertEqual(ctx_bad_json.exception.status, ConnectorStatus.CONNECTION_FAILED)

            empty_res = conn.fetch_reviews(
                fk_url,
                client=_mock_httpx_client(lambda req: httpx.Response(200, json={"reviews": []})),
            )
            self.assertEqual(empty_res["connector_status"], ConnectorStatus.PARTIAL_SUCCESS.value)
            self.assertEqual(empty_res["reviews"], [])

        # 4. CSV & XLSX fallback routes through the same inference pipeline & supports PDF report
        tmpdir = tempfile.TemporaryDirectory()
        orig_db = db_module.DB_PATH
        db_module.DB_PATH = os.path.join(tmpdir.name, "flipkart_fallback.db")
        db_module.init_db()
        try:
            # First simulate restricted /api/review-sources/fetch returning csv_fallback_available=True
            with patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False):
                with patch(
                    "app.extractors.flipkart.httpx.Client",
                    side_effect=lambda *a, **kw: _mock_httpx_client(lambda req: httpx.Response(403, text="Forbidden")),
                ):
                    r_403 = self.client.post("/api/predict/product-url", json={"url": fk_url})
            self.assertEqual(r_403.status_code, 403)
            self.assertTrue(r_403.json()["csv_fallback_available"])

            # Upload XLSX fallback via /api/predict/bulk -> ML predictions + PDF
            df = pd.DataFrame(
                [
                    {
                        "review_title": "Good phone case",
                        "review_text": "Fits tightly with decent raised bezel around camera module.",
                        "rating": 4,
                        "product_id": "MOBG6VF5Q82T3X9M",
                    }
                ]
            )
            buf = io.BytesIO()
            df.to_excel(buf, index=False, engine="openpyxl")
            buf.seek(0)
            r_xlsx = self.client.post(
                "/api/predict/bulk",
                files={
                    "file": (
                        "flipkart_fallback.xlsx",
                        buf,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )
            self.assertEqual(r_xlsx.status_code, 200)
            b_xlsx = r_xlsx.json()
            self.assertEqual(b_xlsx["analyzed_count"], 1)
            pred_id = b_xlsx["results"][0]["prediction_id"]
            self.assertTrue(self.client.get(f"/api/prediction/{pred_id}/pdf").content.startswith(b"%PDF-"))

            # Frontend fallback input explicitly allows CSV & XLSX/XLS
            html = (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")
            self.assertIn('id="urlFallbackCsvInput" accept=".csv, .xlsx, .xls"', html)
        finally:
            db_module.DB_PATH = orig_db
            tmpdir.cleanup()


if __name__ == "__main__":
    unittest.main()
