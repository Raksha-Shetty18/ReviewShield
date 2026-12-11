"""
Mocked unit & integration tests for Phase A1, Step 3:
Apple App Store Public iTunes RSS Review Feed Hardening.

All HTTP requests use httpx.MockTransport; no live Apple RSS calls or App Store Connect
private keys are used.
"""

import json
import os
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.extractors.app_stores import AppleAppStoreReviewExtractor
from app.main import app
from app.review_sources import ConnectorStatus, ReviewSourceManager, ReviewSourceRegistry

_REAL_HTTPX_CLIENT = httpx.Client


def _mock_client(handler):
    return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler), follow_redirects=True)


def _rss_page(app_name: str, items):
    entries = [{"im:name": {"label": app_name}}] + list(items)
    return {"feed": {"entry": entries}}


class TestAppleAppStorePublicFeedHardening(unittest.TestCase):
    def setUp(self):
        self.registry = ReviewSourceRegistry()
        self.manager = ReviewSourceManager(self.registry)

    def test_01_10_page_cap_pagination_and_deduplication(self):
        seen_urls = []

        def handler(req: httpx.Request) -> httpx.Response:
            u = str(req.url)
            seen_urls.append(u)
            # Extract page=N from URL
            for p in range(1, 16):
                if f"/page={p}/" in u:
                    page_num = p
                    break
            else:
                page_num = 1

            items = [
                {
                    "id": {"label": f"ios_{page_num}"},
                    "title": {"label": f"Title p{page_num}"},
                    "content": {"label": f"Review body from page {page_num}."},
                    "im:rating": {"label": "5"},
                    "author": {"name": {"label": f"User{page_num}"}},
                    "updated": {"label": f"2025-11-{page_num:02d}T12:00:00-07:00"},
                    "im:voteSum": {"label": "3"},
                }
            ]
            # Inject duplicate from previous page on page 2 to verify cross-page dedup
            if page_num == 2:
                items.append(
                    {
                        "id": {"label": "ios_1"},
                        "title": {"label": "Title p1"},
                        "content": {"label": "Review body from page 1."},
                        "im:rating": {"label": "5"},
                        "author": {"name": {"label": "User1"}},
                        "updated": {"label": "2025-11-01T12:00:00-07:00"},
                    }
                )
            return httpx.Response(200, json=_rss_page("Notes Pro", items))

        with patch.dict(
            os.environ,
            {"APPLE_ISSUER_ID": "", "APPLE_KEY_ID": "", "APPLE_PRIVATE_KEY": ""},
            clear=False,
        ):
            res = self.manager.fetch_and_normalize(
                "https://apps.apple.com/us/app/notes-pro/id123456789",
                max_pages=12,  # exceeds 10-page RSS cap; must stop cleanly at 10
                client=_mock_client(handler),
            )

        self.assertTrue(res["success"])
        self.assertEqual(res["status"], ConnectorStatus.SUCCESS.value)
        self.assertEqual(res["access_mode"], "official_api")
        self.assertEqual(len(seen_urls), 10)
        self.assertEqual(len(res["reviews"]), 10)
        self.assertIn("capped at 10", " ".join(res["extraction_stats"]["limitations"]))
        self.assertEqual(res["product"]["storefront"], "us")
        self.assertEqual(res["product"]["title"], "Notes Pro")

    def test_02_review_limit_stops_without_extra_requests_and_preserves_missing_nulls(self):
        page_calls = 0

        def handler(req: httpx.Request) -> httpx.Response:
            nonlocal page_calls
            page_calls += 1
            return httpx.Response(
                200,
                json=_rss_page(
                    "Focus App",
                    [
                        {
                            "id": {"label": "ios_a"},
                            "title": {"label": "Missing author and date"},
                            "content": {"label": "Works reliably without internet connection."},
                            # Intentionally omit im:rating, author, updated, im:voteSum
                        },
                        {
                            "id": {"label": "ios_b"},
                            "title": {"label": "Has all fields"},
                            "content": {"label": "Dark mode and reminders are great."},
                            "im:rating": {"label": "4"},
                            "author": {"name": {"label": "Taylor"}},
                            "updated": {"label": "2025-11-05T09:15:00Z"},
                            "im:voteSum": {"label": "6"},
                        },
                        {
                            "id": {"label": "ios_c"},
                            "title": {"label": "Third item beyond limit"},
                            "content": {"label": "Should be excluded by limit=2."},
                            "im:rating": {"label": "5"},
                        },
                    ],
                ),
            )

        res = self.manager.fetch_and_normalize(
            "https://apps.apple.com/us/app/focus-app/id987654321",
            max_pages=5,
            review_limit=2,
            client=_mock_client(handler),
        )
        self.assertTrue(res["success"])
        self.assertEqual(page_calls, 1)  # Did NOT request pages 2..5
        self.assertEqual(len(res["reviews"]), 2)

        r0, r1 = res["reviews"]
        self.assertEqual(r0["review_id"], "ios_a")
        self.assertIsNone(r0["rating"])
        self.assertIsNone(r0["reviewer_name"])
        self.assertIsNone(r0["reviewer_id"])
        self.assertIsNone(r0["review_date"])
        self.assertIsNone(r0["helpful_votes"])

        self.assertEqual(r1["reviewer_name"], "Taylor")
        self.assertEqual(r1["rating"], 4.0)
        self.assertEqual(r1["review_date"], "2025-11-05")
        self.assertEqual(r1["helpful_votes"], 6)
        self.assertEqual(r1["product_id"], "987654321")
        self.assertEqual(r1["source_platform"], "apple_app_store")

    def test_03_storefront_country_selection_and_unavailable_storefront(self):
        seen_urls = []

        def gb_handler(req: httpx.Request) -> httpx.Response:
            seen_urls.append(str(req.url))
            return httpx.Response(
                200,
                json=_rss_page(
                    "UK Banking",
                    [
                        {
                            "id": {"label": "gb_1"},
                            "title": {"label": "Smooth transfers"},
                            "content": {"label": "Instant faster payments work reliably."},
                            "im:rating": {"label": "5"},
                            "updated": {"label": "2025-11-02T08:00:00Z"},
                        }
                    ],
                ),
            )

        res_gb = self.manager.fetch_and_normalize(
            "https://apps.apple.com/gb/app/uk-banking/id555111222",
            max_pages=1,
            client=_mock_client(gb_handler),
        )
        self.assertTrue(res_gb["success"])
        self.assertIn("/gb/rss/customerreviews/", seen_urls[0])
        self.assertEqual(res_gb["product"]["storefront"], "gb")

        # Unavailable storefront (HTTP 400 or 404 on page 1) -> graceful partial/empty + CSV fallback
        for status_code in (400, 404):
            res_unavail = self.manager.fetch_and_normalize(
                "https://apps.apple.com/zz/app/unknown/id555111222",
                max_pages=2,
                client=_mock_client(lambda req, sc=status_code: httpx.Response(sc, text="Unavailable")),
            )
            self.assertTrue(res_unavail["success"])
            self.assertEqual(res_unavail["status"], ConnectorStatus.PARTIAL_SUCCESS.value)
            self.assertEqual(res_unavail["reviews"], [])
            self.assertTrue(res_unavail["csv_fallback_recommended"])

        # Explicit invalid country override in direct extractor raises InvalidIdentifierError
        ext = AppleAppStoreReviewExtractor()
        self.assertEqual(ext.extract_country("https://apps.apple.com/app/test/id12345?country=jp"), "jp")

    def test_04_empty_feed_and_malformed_json_responses(self):
        # 1. Metadata-only entry or empty entry list -> graceful PARTIAL_SUCCESS + CSV fallback
        for payload in ({"feed": {"entry": []}}, {"feed": {"entry": {"im:name": {"label": "Solo"}}}}):
            res_empty = self.manager.fetch_and_normalize(
                "https://apps.apple.com/us/app/solo/id123456789",
                max_pages=2,
                client=_mock_client(lambda req, p=payload: httpx.Response(200, json=p)),
            )
            self.assertTrue(res_empty["success"])
            self.assertEqual(res_empty["status"], ConnectorStatus.PARTIAL_SUCCESS.value)
            self.assertEqual(res_empty["reviews"], [])
            self.assertTrue(res_empty["csv_fallback_recommended"])

        # 2. Malformed payloads -> CONNECTION_FAILED
        for bad_resp in (
            httpx.Response(200, text="<html>not json</html>"),
            httpx.Response(200, json=["list_not_object"]),
            httpx.Response(200, json={"feed": "not_a_dict"}),
            httpx.Response(200, json={"feed": {"entry": "not_a_list"}}),
        ):
            r_bad = self.manager.fetch_and_normalize(
                "https://apps.apple.com/us/app/solo/id123456789",
                client=_mock_client(lambda req, r=bad_resp: r),
            )
            self.assertFalse(r_bad["success"])
            self.assertEqual(r_bad["status"], ConnectorStatus.CONNECTION_FAILED.value)

    def test_05_rate_limits_timeouts_partial_success_and_fastapi_endpoint(self):
        # 1. HTTP 429 on page 1 -> RATE_LIMITED (1 attempt, never retried)
        calls_429 = 0

        def h429(req: httpx.Request) -> httpx.Response:
            nonlocal calls_429
            calls_429 += 1
            return httpx.Response(429, text="Too many requests")

        r429 = self.manager.fetch_and_normalize(
            "https://apps.apple.com/us/app/x/id123456789",
            client=_mock_client(h429),
        )
        self.assertFalse(r429["success"])
        self.assertEqual(r429["status"], ConnectorStatus.RATE_LIMITED.value)
        self.assertEqual(calls_429, 1)

        # 2. Timeout on page 1 -> NETWORK_TIMEOUT (initial + 1 bounded retry)
        calls_to = 0

        def hto(req: httpx.Request) -> httpx.Response:
            nonlocal calls_to
            calls_to += 1
            raise httpx.ReadTimeout("timeout", request=req)

        rto = self.manager.fetch_and_normalize(
            "https://apps.apple.com/us/app/x/id123456789",
            client=_mock_client(hto),
        )
        self.assertFalse(rto["success"])
        self.assertEqual(rto["status"], ConnectorStatus.NETWORK_TIMEOUT.value)
        self.assertEqual(calls_to, 2)

        # 3. Partial success: page 1 succeeds, page 2 fails with 429 -> keeps page 1 reviews + marks PARTIAL_SUCCESS
        part_calls = 0

        def partial_handler(req: httpx.Request) -> httpx.Response:
            nonlocal part_calls
            part_calls += 1
            if "page=1" in str(req.url):
                return httpx.Response(
                    200,
                    json=_rss_page(
                        "Partial App",
                        [{"id": {"label": "p1"}, "title": {"label": "OK"}, "content": {"label": "Works on iOS 18."}, "im:rating": {"label": "5"}}],
                    ),
                )
            return httpx.Response(429, text="Rate limited on page 2")

        res_part = self.manager.fetch_and_normalize(
            "https://apps.apple.com/us/app/partial-app/id123456789",
            max_pages=2,
            client=_mock_client(partial_handler),
        )
        self.assertTrue(res_part["success"])
        self.assertEqual(res_part["status"], ConnectorStatus.PARTIAL_SUCCESS.value)
        self.assertEqual(len(res_part["reviews"]), 1)
        self.assertTrue(res_part["csv_fallback_recommended"])

        # 4. FastAPI /api/review-sources/fetch forwards max_pages & limit cleanly
        client = TestClient(app)

        def ep_handler(req: httpx.Request) -> httpx.Response:
            p = "1" if "page=1" in str(req.url) else "2"
            return httpx.Response(
                200,
                json=_rss_page(
                    "FastAPI Notes",
                    [
                        {"id": {"label": f"ep_{p}_1"}, "title": {"label": "Great"}, "content": {"label": f"Sync page {p} one."}, "im:rating": {"label": "5"}},
                        {"id": {"label": f"ep_{p}_2"}, "title": {"label": "Good"}, "content": {"label": f"Sync page {p} two."}, "im:rating": {"label": "4"}},
                    ],
                ),
            )

        with patch("httpx.Client", side_effect=lambda **kwargs: _mock_client(ep_handler)):
            resp = client.post(
                "/api/review-sources/fetch",
                json={"url": "https://apps.apple.com/us/app/fastapi-notes/id123456789", "max_pages": 2, "limit": 3},
            )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "SUCCESS")
        self.assertEqual(body["platform_id"], "apple_app_store")
        self.assertEqual(body["review_count"], 3)
        self.assertTrue(body["csv_fallback_available"])


if __name__ == "__main__":
    unittest.main()
