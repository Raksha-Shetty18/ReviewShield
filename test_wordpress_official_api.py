"""
Mocked unit & integration tests for Phase A1, Step 4:
WordPress.org Plugin Info API v1.2 + Paginated Public HTML Fallback Hardening.

All HTTP requests use httpx.MockTransport; no live WordPress.org requests are made.
"""

import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.extractors.app_stores import WordPressPluginReviewExtractor
from app.main import app
from app.review_sources import ConnectorStatus, ReviewSourceManager, ReviewSourceRegistry

_REAL_HTTPX_CLIENT = httpx.Client


def _mock_client(handler):
    return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler), follow_redirects=True)


class TestWordPressOfficialApiHardening(unittest.TestCase):
    def setUp(self):
        self.registry = ReviewSourceRegistry()
        self.manager = ReviewSourceManager(self.registry)

    def test_01_official_api_v1_2_primary_preserves_metadata_and_missing_nulls(self):
        seen_urls = []

        def handler(req: httpx.Request) -> httpx.Response:
            seen_urls.append(str(req.url))
            return httpx.Response(
                200,
                json={
                    "name": "Akismet Anti-spam",
                    "slug": "akismet",
                    "sections": {
                        "reviews": """
                        <div class="review">
                          <h4 class="review-title">Reliable spam filter</h4>
                          <div class="wporg-ratings" data-rating="5"></div>
                          <span class="reviewer-name">Jordan</span>
                          <span class="review-date">2025-11-10</span>
                          <div class="review-body">Blocks automated comment spam without false positives.</div>
                        </div>
                        <div class="review">
                          <h4 class="review-title">Missing optional fields</h4>
                          <div class="review-body">Works cleanly with standard WordPress themes.</div>
                        </div>
                        """
                    },
                },
            )

        res = self.manager.fetch_and_normalize(
            "https://wordpress.org/plugins/akismet/",
            max_pages=1,
            client=_mock_client(handler),
        )
        self.assertTrue(res["success"])
        self.assertEqual(res["status"], ConnectorStatus.SUCCESS.value)
        self.assertEqual(res["platform_id"], "wordpress")
        self.assertEqual(res["access_mode"], "official_api")
        self.assertEqual(len(seen_urls), 1)
        self.assertIn("api.wordpress.org/plugins/info/1.2/", seen_urls[0])
        self.assertEqual(res["product"]["title"], "Akismet Anti-spam")
        self.assertEqual(res["product"]["product_id"], "akismet")
        self.assertEqual(len(res["reviews"]), 2)

        r0, r1 = res["reviews"]
        self.assertEqual(r0["rating"], 5.0)
        self.assertEqual(r0["reviewer_name"], "Jordan")
        self.assertEqual(r0["review_date"], "2025-11-10")
        self.assertIsNone(r0["reviewer_id"])

        # Missing fields remain None, never fabricated
        self.assertIsNone(r1["rating"])
        self.assertIsNone(r1["reviewer_name"])
        self.assertIsNone(r1["review_date"])
        self.assertIsNone(r1["reviewer_id"])
        self.assertIn("Official WordPress.org Plugin Info API v1.2", " ".join(res["extraction_stats"]["limitations"]))

    def test_02_distinguishes_public_html_fallback_when_api_sections_empty(self):
        seen_urls = []

        def handler(req: httpx.Request) -> httpx.Response:
            u = str(req.url)
            seen_urls.append(u)
            if "api.wordpress.org" in u:
                return httpx.Response(200, json={"name": "WooCommerce", "sections": {"reviews": ""}})
            return httpx.Response(
                200,
                text="""
                <html><body>
                  <ul class="bbp-topics">
                    <li class="topic" id="post-101">
                      <a class="bbp-topic-permalink" href="https://wordpress.org/support/topic/solid-store/">Solid e-commerce plugin</a>
                      <span class="rating-stars" title="4 out of 5 stars">4</span>
                      <a class="bbp-author-link">Alex</a>
                      <a title="November 14, 2025 at 10:00 am">1 week ago</a>
                      <div class="bbp-topic-content"><p>Checkout extensions integrate smoothly.</p></div>
                    </li>
                  </ul>
                </body></html>
                """,
            )

        res = self.manager.fetch_and_normalize(
            "https://wordpress.org/plugins/woocommerce/",
            max_pages=1,
            client=_mock_client(handler),
        )
        self.assertTrue(res["success"])
        self.assertEqual(len(seen_urls), 2)
        self.assertEqual(len(res["reviews"]), 1)
        self.assertEqual(res["reviews"][0]["review_id"], "post-101")
        self.assertEqual(res["reviews"][0]["rating"], 4.0)
        self.assertEqual(res["reviews"][0]["review_date"], "2025-11-14")
        self.assertIn("permitted public HTML fallback", " ".join(res["extraction_stats"]["limitations"]))

    def test_03_paginated_historical_reviews_deduplication_and_review_limit(self):
        seen_urls = []

        def handler(req: httpx.Request) -> httpx.Response:
            u = str(req.url)
            seen_urls.append(u)
            if "api.wordpress.org" in u:
                return httpx.Response(
                    200,
                    json={
                        "name": "Yoast SEO",
                        "sections": {
                            "reviews": """
                            <div class="review">
                              <h4 class="review-title">Helpful SEO checklists</h4>
                              <div class="review-body">Clear readability and schema guidance.</div>
                            </div>
                            """
                        },
                    },
                )
            if "/page/2/" in u:
                return httpx.Response(
                    200,
                    text="""
                    <html><body><ul class="bbp-topics">
                      <li class="topic">
                        <a class="bbp-topic-permalink" href="/support/topic/page2-review/">Fast sitemap builder</a>
                        <div class="bbp-topic-content"><p>XML sitemaps indexed quickly.</p></div>
                      </li>
                    </ul></body></html>
                    """,
                )
            if "/page/3/" in u:
                return httpx.Response(
                    200,
                    text="""
                    <html><body><ul class="bbp-topics">
                      <li class="topic">
                        <a class="bbp-topic-permalink" href="/support/topic/page3-review/">Easy breadcrumbs</a>
                        <div class="bbp-topic-content"><p>Clean configuration panel.</p></div>
                      </li>
                    </ul></body></html>
                    """,
                )
            # Support page 1 intentionally duplicates the API review + adds a new topic
            return httpx.Response(
                200,
                text="""
                <html><body><ul class="bbp-topics">
                  <li class="topic">
                    <a class="bbp-topic-permalink" href="/support/topic/dup-seo/">Helpful SEO checklists</a>
                    <div class="bbp-topic-content"><p>Clear readability and schema guidance.</p></div>
                  </li>
                  <li class="topic">
                    <a class="bbp-topic-permalink" href="/support/topic/page1-extra/">Lightweight metadata editor</a>
                    <div class="bbp-topic-content"><p>Meta tags save without slowing admin.</p></div>
                  </li>
                </ul></body></html>
                """,
            )

        res = self.manager.fetch_and_normalize(
            "https://wordpress.org/plugins/wordpress-seo/",
            max_pages=3,
            client=_mock_client(handler),
        )
        self.assertTrue(res["success"])
        self.assertEqual(len(seen_urls), 4)  # 1 API v1.2 + pages 1, 2, 3
        self.assertEqual(len(res["reviews"]), 4)  # Duplicate from page 1 removed cleanly
        lim_text = " ".join(res["extraction_stats"]["limitations"])
        self.assertIn("1 review(s) from Official WordPress.org Plugin Info API v1.2", lim_text)
        self.assertIn("3 additional historical review(s)", lim_text)

        # review_limit=1 satisfied by API v1.2 stops immediately without touching HTML fallback
        seen_urls.clear()
        res_limited = self.manager.fetch_and_normalize(
            "https://wordpress.org/plugins/wordpress-seo/",
            max_pages=5,
            review_limit=1,
            client=_mock_client(handler),
        )
        self.assertTrue(res_limited["success"])
        self.assertEqual(len(seen_urls), 1)
        self.assertEqual(len(res_limited["reviews"]), 1)

    def test_04_empty_responses_malformed_payloads_rate_limit_timeout_and_partial(self):
        # 1. API error / not found -> PARTIAL_SUCCESS empty + CSV fallback
        r_err = self.manager.fetch_and_normalize(
            "https://wordpress.org/plugins/missing-plugin/",
            client=_mock_client(lambda req: httpx.Response(200, json={"error": "Plugin not found."})),
        )
        self.assertTrue(r_err["success"])
        self.assertEqual(r_err["status"], ConnectorStatus.PARTIAL_SUCCESS.value)
        self.assertEqual(r_err["reviews"], [])
        self.assertTrue(r_err["csv_fallback_recommended"])

        # 2. Malformed JSON & non-object JSON -> CONNECTION_FAILED
        for bad_resp in (
            httpx.Response(200, text="{bad json"),
            httpx.Response(200, json=["not", "an", "object"]),
            httpx.Response(200, json={"name": "Broken", "sections": "invalid"}),
        ):
            r_bad = self.manager.fetch_and_normalize(
                "https://wordpress.org/plugins/akismet/",
                client=_mock_client(lambda req, r=bad_resp: r),
            )
            self.assertFalse(r_bad["success"])
            self.assertEqual(r_bad["status"], ConnectorStatus.CONNECTION_FAILED.value)

        # 3. HTTP 429 on API v1.2 -> RATE_LIMITED (1 call, never retried)
        calls_429 = 0

        def h429(req: httpx.Request) -> httpx.Response:
            nonlocal calls_429
            calls_429 += 1
            return httpx.Response(429, text="Too many requests")

        r429 = self.manager.fetch_and_normalize("https://wordpress.org/plugins/akismet/", client=_mock_client(h429))
        self.assertFalse(r429["success"])
        self.assertEqual(r429["status"], ConnectorStatus.RATE_LIMITED.value)
        self.assertEqual(calls_429, 1)

        # 4. Timeout on API v1.2 -> NETWORK_TIMEOUT (bounded transient retry)
        calls_to = 0

        def hto(req: httpx.Request) -> httpx.Response:
            nonlocal calls_to
            calls_to += 1
            raise httpx.ReadTimeout("timed out", request=req)

        rto = self.manager.fetch_and_normalize("https://wordpress.org/plugins/akismet/", client=_mock_client(hto))
        self.assertFalse(rto["success"])
        self.assertEqual(rto["status"], ConnectorStatus.NETWORK_TIMEOUT.value)
        self.assertEqual(calls_to, 2)

        # 5. Partial success: API v1.2 succeeds, support page 1 hits 429 during max_pages=2
        def partial_handler(req: httpx.Request) -> httpx.Response:
            if "api.wordpress.org" in str(req.url):
                return httpx.Response(
                    200,
                    json={
                        "name": "Contact Form 7",
                        "sections": {
                            "reviews": "<div class='review'><h4 class='review-title'>Simple forms</h4><div class='review-body'>Works smoothly across themes.</div></div>"
                        },
                    },
                )
            return httpx.Response(429, text="Support rate limit")

        r_part = self.manager.fetch_and_normalize(
            "https://wordpress.org/plugins/contact-form-7/",
            max_pages=2,
            client=_mock_client(partial_handler),
        )
        self.assertTrue(r_part["success"])
        self.assertEqual(r_part["status"], ConnectorStatus.PARTIAL_SUCCESS.value)
        self.assertEqual(len(r_part["reviews"]), 1)
        self.assertTrue(r_part["csv_fallback_recommended"])

    def test_05_fastapi_fetch_endpoint_wordpress_limit_and_csv_fallback(self):
        client = TestClient(app)

        def ep_handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "name": "Jetpack",
                    "sections": {
                        "reviews": """
                        <div class="review"><h4 class="review-title">Backups work</h4><div class="review-body">Daily backups restore fast.</div></div>
                        <div class="review"><h4 class="review-title">Good stats</h4><div class="review-body">Clean visitor summary widget.</div></div>
                        """
                    },
                },
            )

        with patch("httpx.Client", side_effect=lambda **kwargs: _mock_client(ep_handler)):
            resp = client.post(
                "/api/review-sources/fetch",
                json={"url": "https://wordpress.org/plugins/jetpack/", "max_pages": 2, "limit": 1},
            )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "SUCCESS")
        self.assertEqual(body["platform_id"], "wordpress")
        self.assertEqual(body["review_count"], 1)
        self.assertTrue(body["csv_fallback_available"])


if __name__ == "__main__":
    unittest.main()
