"""
Mocked unit & integration tests for Phase A1, Step 2:
Steam Official API (IUserReviewsService/GetAppReviews/v1) integration hardening.

All HTTP requests are mocked with httpx.MockTransport; no live Steam API calls are made.
"""

import json
import os
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.extractors.app_stores import SteamReviewExtractor
from app.main import app
from app.review_sources import ConnectorStatus, ReviewSourceManager, ReviewSourceRegistry

_REAL_HTTPX_CLIENT = httpx.Client


def _mock_client(handler):
    return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler), follow_redirects=True)


def _get_cursor_from_req(req: httpx.Request) -> str:
    ij = req.url.params.get("input_json")
    if ij:
        return str(json.loads(ij).get("cursor") or "*")
    return str(req.url.params.get("cursor") or "*")


class TestSteamOfficialApiHardening(unittest.TestCase):
    def setUp(self):
        self.registry = ReviewSourceRegistry()
        self.manager = ReviewSourceManager(self.registry)

    def test_01_public_retrieval_without_steam_api_key_and_no_fabricated_reviewer(self):
        seen_params = []

        def handler(req: httpx.Request) -> httpx.Response:
            u = str(req.url)
            if "appdetails" in u:
                return httpx.Response(200, json={"730": {"success": True, "data": {"name": "Counter-Strike 2"}}})
            seen_params.append(dict(req.url.params))
            return httpx.Response(
                200,
                json={
                    "response": {
                        "success": 1,
                        "cursor": "*",
                        "reviews": [
                            {
                                "recommendationid": "rec_1",
                                "review": "Tight gunplay and clean tick updates.",
                                "voted_up": True,
                                "votes_up": 12,
                                "timestamp_created": 1731000000,
                                "steam_purchase": True,
                                "author": {"steamid": "76561198000000001"},
                            },
                            {
                                "recommendationid": "rec_2",
                                "review": "Occasional packet loss on busy servers.",
                                "voted_up": False,
                                "votes_up": 2,
                                "timestamp_created": 1731100000,
                                "steam_purchase": False,
                                "author": {},
                            },
                        ],
                    }
                },
            )

        with patch.dict(os.environ, {"STEAM_API_KEY": ""}, clear=False):
            res = self.manager.fetch_and_normalize(
                "https://store.steampowered.com/app/730/CounterStrike_2/",
                max_pages=2,
                client=_mock_client(handler),
            )

        self.assertTrue(res["success"])
        self.assertEqual(res["status"], ConnectorStatus.SUCCESS.value)
        self.assertEqual(res["platform_id"], "steam")
        self.assertEqual(res["access_mode"], "official_api")
        self.assertNotIn("key", seen_params[0])
        self.assertEqual(len(res["reviews"]), 2)

        r0, r1 = res["reviews"]
        # Missing persona_name stays None (never fabricated as "Steam User ...")
        self.assertIsNone(r0["reviewer_name"])
        self.assertEqual(r0["reviewer_id"], "76561198000000001")
        self.assertIsNone(r1["reviewer_name"])
        self.assertIsNone(r1["reviewer_id"])

    def test_02_cursor_pagination_and_deduplication_via_manager_max_pages(self):
        cursors_seen = []

        def handler(req: httpx.Request) -> httpx.Response:
            u = str(req.url)
            if "appdetails" in u:
                return httpx.Response(200, json={"570": {"success": True, "data": {"name": "Dota 2"}}})
            cur = _get_cursor_from_req(req)
            cursors_seen.append(cur)
            if cur == "*":
                return httpx.Response(
                    200,
                    json={
                        "response": {
                            "success": 1,
                            "cursor": "CUR+PAGE2/=",
                            "reviews": [
                                {"recommendationid": "r1", "review": "Deep strategy.", "voted_up": True},
                            ],
                        }
                    },
                )
            if cur == "CUR+PAGE2/=":
                return httpx.Response(
                    200,
                    json={
                        "response": {
                            "success": 1,
                            "cursor": "CUR_PAGE3",
                            "reviews": [
                                {"recommendationid": "r1", "review": "Deep strategy.", "voted_up": True},  # duplicate
                                {"recommendationid": "r2", "review": "Balanced patch.", "voted_up": True},
                            ],
                        }
                    },
                )
            return httpx.Response(
                200,
                json={
                    "response": {
                        "success": 1,
                        "cursor": "CUR_PAGE3",
                        "reviews": [
                            {"recommendationid": "r3", "review": "Great hero pool.", "voted_up": True},
                        ],
                    }
                },
            )

        res = self.manager.fetch_and_normalize(
            "https://store.steampowered.com/app/570/Dota_2/",
            max_pages=3,
            client=_mock_client(handler),
        )
        self.assertTrue(res["success"])
        self.assertEqual(cursors_seen, ["*", "CUR+PAGE2/=", "CUR_PAGE3"])
        self.assertEqual([r["review_id"] for r in res["reviews"]], ["r1", "r2", "r3"])

    def test_03_review_limit_prevents_excessive_page_requests(self):
        review_api_calls = 0

        def handler(req: httpx.Request) -> httpx.Response:
            nonlocal review_api_calls
            u = str(req.url)
            if "appdetails" in u:
                return httpx.Response(200, json={"440": {"success": True, "data": {"name": "Team Fortress 2"}}})
            review_api_calls += 1
            cur = _get_cursor_from_req(req)
            return httpx.Response(
                200,
                json={
                    "response": {
                        "success": 1,
                        "cursor": f"NEXT_{review_api_calls}" if cur == "*" else "END",
                        "reviews": [
                            {"recommendationid": f"tf_{review_api_calls}_1", "review": "Classic arena shooter.", "voted_up": True},
                            {"recommendationid": f"tf_{review_api_calls}_2", "review": "Fun class mechanics.", "voted_up": True},
                            {"recommendationid": f"tf_{review_api_calls}_3", "review": "Still active community.", "voted_up": True},
                        ],
                    }
                },
            )

        # Page 1 already supplies 3 >= review_limit=2 -> must stop after 1 review API call even with max_pages=5
        res = self.manager.fetch_and_normalize(
            "https://store.steampowered.com/app/440/",
            max_pages=5,
            review_limit=2,
            client=_mock_client(handler),
        )
        self.assertTrue(res["success"])
        self.assertEqual(review_api_calls, 1)
        self.assertEqual(len(res["reviews"]), 2)

    def test_04_empty_pages_and_partial_page_error_handling(self):
        # Empty page on page 1 -> PARTIAL_SUCCESS with 0 reviews & CSV fallback recommended
        empty_handler = lambda req: httpx.Response(200, json={"response": {"success": 1, "cursor": "*", "reviews": []}})
        res_empty = self.manager.fetch_and_normalize(
            "https://store.steampowered.com/app/99999/",
            max_pages=2,
            client=_mock_client(empty_handler),
        )
        self.assertTrue(res_empty["success"])
        self.assertEqual(res_empty["status"], ConnectorStatus.PARTIAL_SUCCESS.value)
        self.assertEqual(res_empty["reviews"], [])
        self.assertTrue(res_empty["csv_fallback_recommended"])

        # Page 1 succeeds, page 2 hits 429 -> returns PARTIAL_SUCCESS with page 1 reviews preserved (and never retries 429)
        call_count = 0

        def partial_rate_handler(req: httpx.Request) -> httpx.Response:
            nonlocal call_count
            if "appdetails" in str(req.url):
                return httpx.Response(200, json={"730": {"success": True, "data": {"name": "CS2"}}})
            call_count += 1
            if call_count == 1:
                return httpx.Response(
                    200,
                    json={
                        "response": {
                            "success": 1,
                            "cursor": "CUR_2",
                            "reviews": [{"recommendationid": "p1", "review": "Solid matchmaking update.", "voted_up": True}],
                        }
                    },
                )
            return httpx.Response(429, text="Rate limited")

        res_part = self.manager.fetch_and_normalize(
            "https://store.steampowered.com/app/730/",
            max_pages=2,
            client=_mock_client(partial_rate_handler),
        )
        self.assertTrue(res_part["success"])
        self.assertEqual(res_part["status"], ConnectorStatus.PARTIAL_SUCCESS.value)
        self.assertEqual(call_count, 2)
        self.assertEqual(len(res_part["reviews"]), 1)

    def test_05_rate_limit_timeout_access_restricted_and_malformed_responses(self):
        # 1. HTTP 429 on page 1 -> RATE_LIMITED (1 call, no retry)
        calls_429 = 0

        def h429(req: httpx.Request) -> httpx.Response:
            nonlocal calls_429
            calls_429 += 1
            return httpx.Response(429, text="Too Many Requests")

        r429 = self.manager.fetch_and_normalize("https://store.steampowered.com/app/730/", client=_mock_client(h429))
        self.assertFalse(r429["success"])
        self.assertEqual(r429["status"], ConnectorStatus.RATE_LIMITED.value)
        self.assertEqual(calls_429, 1)

        # 2. Timeout -> NETWORK_TIMEOUT (initial + 1 retry)
        calls_to = 0

        def hto(req: httpx.Request) -> httpx.Response:
            nonlocal calls_to
            calls_to += 1
            raise httpx.ReadTimeout("timeout", request=req)

        rto = self.manager.fetch_and_normalize("https://store.steampowered.com/app/730/", client=_mock_client(hto))
        self.assertFalse(rto["success"])
        self.assertEqual(rto["status"], ConnectorStatus.NETWORK_TIMEOUT.value)
        self.assertEqual(calls_to, 2)

        # 3. HTTP 403 -> ACCESS_RESTRICTED (1 call, no retry)
        r403 = self.manager.fetch_and_normalize(
            "https://store.steampowered.com/app/730/",
            client=_mock_client(lambda req: httpx.Response(403, text="Forbidden")),
        )
        self.assertFalse(r403["success"])
        self.assertEqual(r403["status"], ConnectorStatus.ACCESS_RESTRICTED.value)

        # 4. Malformed responses: non-JSON text, non-dict JSON list, success != 1
        for bad_resp in (
            httpx.Response(200, text="{invalid json"),
            httpx.Response(200, json=["unexpected", "list"]),
            httpx.Response(200, json={"response": {"success": 2}}),
        ):
            r_bad = self.manager.fetch_and_normalize(
                "https://store.steampowered.com/app/730/",
                client=_mock_client(lambda req, resp=bad_resp: resp),
            )
            self.assertFalse(r_bad["success"])
            self.assertEqual(r_bad["status"], ConnectorStatus.CONNECTION_FAILED.value)

    def test_06_fastapi_fetch_endpoint_forwards_limit_and_max_pages_for_steam(self):
        client = TestClient(app)
        seen_calls = 0

        def handler(req: httpx.Request) -> httpx.Response:
            nonlocal seen_calls
            if "appdetails" in str(req.url):
                return httpx.Response(200, json={"730": {"success": True, "data": {"name": "CS2"}}})
            seen_calls += 1
            return httpx.Response(
                200,
                json={
                    "response": {
                        "success": 1,
                        "cursor": "NEXT",
                        "reviews": [
                            {"recommendationid": "s1", "review": "Smooth frame times.", "voted_up": True},
                            {"recommendationid": "s2", "review": "Responsive servers.", "voted_up": True},
                            {"recommendationid": "s3", "review": "Good weapon balance.", "voted_up": True},
                        ],
                    }
                },
            )

        with patch("httpx.Client", side_effect=lambda **kwargs: _mock_client(handler)):
            resp = client.post(
                "/api/review-sources/fetch",
                json={"url": "https://store.steampowered.com/app/730/", "max_pages": 4, "limit": 2},
            )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "SUCCESS")
        self.assertEqual(seen_calls, 1)
        self.assertEqual(body["review_count"], 2)
        self.assertTrue(body["csv_fallback_available"])
        self.assertIsNone(body["reviews"][0]["reviewer_name"])


if __name__ == "__main__":
    unittest.main()
