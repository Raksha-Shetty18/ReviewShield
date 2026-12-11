"""
Mocked unit & integration tests for Phase A1, Step 5:
Etsy Official Open API v3 integration hardening.

All HTTP requests are mocked with httpx.MockTransport; no live Etsy API calls are made
and no real Etsy developer credentials are required or consumed.
"""

import json
import os
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.extractors.shopping_more import EtsyReviewExtractor
from app.main import app
from app.review_sources import ConnectorError, ConnectorStatus, ReviewSourceManager, ReviewSourceRegistry

_REAL_HTTPX_CLIENT = httpx.Client


def _mock_client(handler):
    return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler), follow_redirects=True)


class TestEtsyOfficialApiHardening(unittest.TestCase):
    def setUp(self):
        self.registry = ReviewSourceRegistry()
        self.manager = ReviewSourceManager(self.registry)

    def test_01_official_api_listing_reviews_and_combined_secret_header(self):
        captured_headers = []
        captured_params = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured_headers.append(dict(req.headers))
            captured_params.append(dict(req.url.params))
            self.assertEqual(req.url.host, "openapi.etsy.com")
            self.assertEqual(req.url.path, "/v3/application/listings/987654321/reviews")
            return httpx.Response(
                200,
                json={
                    "count": 3,
                    "results": [
                        {
                            "shop_id": 555001,
                            "listing_id": 987654321,
                            "transaction_id": 70001,
                            "buyer_user_id": 88001,
                            "rating": 5,
                            "review": "Beautiful hand-thrown mug, fast shipping.",
                            "language": "en",
                            "create_timestamp": 1731000000,
                        },
                        {
                            "shop_id": 555001,
                            "listing_id": 987654321,
                            "transaction_id": 70002,
                            # Intentionally omit buyer_user_id and timestamps to verify null preservation
                            "rating": 4,
                            "review": "Nice glaze, slightly smaller than expected.",
                        },
                        {
                            # Strictly minimal documented ListingReview payload without transaction_id or buyer_user_id
                            "shop_id": 555001,
                            "listing_id": 987654321,
                            "rating": 3,
                            "review": "Color is slightly darker than the studio photo.",
                            "language": "en",
                            "image_url_fullxfull": None,
                            "created_timestamp": 1731050000,
                        },
                    ],
                },
            )

        with patch.dict(
            os.environ,
            {"ETSY_API_KEY": "my_etsy_keystring", "ETSY_SHARED_SECRET": "my_etsy_secret"},
            clear=False,
        ):
            res = self.manager.fetch_and_normalize(
                "https://www.etsy.com/listing/987654321/handmade-ceramic-mug",
                max_pages=2,
                client=_mock_client(handler),
            )

        self.assertTrue(res["success"])
        self.assertEqual(res["status"], ConnectorStatus.SUCCESS.value)
        self.assertEqual(res["platform_id"], "etsy")
        self.assertEqual(res["access_mode"], "official_api")
        self.assertEqual(captured_headers[0].get("x-api-key"), "my_etsy_keystring:my_etsy_secret")
        self.assertEqual(len(captured_params), 1)  # Stopped cleanly after count=3 satisfied in page 1
        self.assertEqual(len(res["reviews"]), 3)
        self.assertEqual(res["extraction_stats"]["raw_retrieved_count"], 3)

        r0, r1, r2 = res["reviews"]
        self.assertEqual(r0["review_id"], "etsy_70001")
        self.assertEqual(r0["reviewer_id"], "88001")
        # Never infer verified_purchase when Etsy does not return a boolean verified_purchase field
        self.assertIsNone(r0["verified_purchase"])
        self.assertEqual(r0["rating"], 5.0)
        self.assertIsNotNone(r0["review_date"])
        # Etsy Open API v3 does not return review_title, reviewer_name, or helpful_votes
        self.assertIsNone(r0["review_title"])
        self.assertIsNone(r0["reviewer_name"])
        self.assertIsNone(r0["helpful_votes"])

        # Omitted metadata must stay None rather than being fabricated
        self.assertEqual(r1["review_id"], "etsy_70002")
        self.assertIsNone(r1["reviewer_id"])
        self.assertIsNone(r1["verified_purchase"])
        self.assertIsNone(r1["reviewer_name"])
        self.assertIsNone(r1["review_date"])

        # Payload without buyer_user_id or transaction_id falls back cleanly and keeps nulls
        self.assertEqual(r2["review_id"], "etsy_987654321_3")
        self.assertIsNone(r2["reviewer_id"])
        self.assertIsNone(r2["verified_purchase"])
        self.assertEqual(r2["rating"], 3.0)
        self.assertIsNotNone(r2["review_date"])

        # Secrets must never appear anywhere in serialized output
        serialized = json.dumps(res)
        self.assertNotIn("my_etsy_keystring", serialized)
        self.assertNotIn("my_etsy_secret", serialized)

    def test_02_shop_name_resolution_and_numeric_shop_id(self):
        requested_endpoints = []

        def handler(req: httpx.Request) -> httpx.Response:
            requested_endpoints.append((req.url.path, dict(req.url.params)))
            # Documented findShops endpoint: GET /v3/application/shops?shop_name=<shop_name>
            if req.url.path == "/v3/application/shops":
                self.assertEqual(req.url.params.get("shop_name"), "CozyPotteryStudio")
                return httpx.Response(
                    200,
                    json={
                        "count": 1,
                        "results": [
                            {
                                "shop_id": 445566,
                                "shop_name": "CozyPotteryStudio",
                                "title": "Cozy Pottery",
                            }
                        ],
                    },
                )
            if req.url.path == "/v3/application/shops/445566/reviews":
                return httpx.Response(
                    200,
                    json={
                        "count": 1,
                        "results": [
                            {
                                "shop_id": 445566,
                                "listing_id": 112233,
                                "transaction_id": 9101,
                                "buyer_user_id": 2201,
                                "rating": 5,
                                "review": "Craftsmanship exceeded expectations.",
                                "updated_timestamp": 1732000000,
                            }
                        ],
                    },
                )
            return httpx.Response(404, json={"error": "unexpected path"})

        with patch.dict(os.environ, {"ETSY_API_KEY": "keystring_only:shared_part", "ETSY_SHARED_SECRET": ""}, clear=False):
            res_name = self.manager.fetch_and_normalize(
                "https://www.etsy.com/shop/CozyPotteryStudio",
                client=_mock_client(handler),
            )
            self.assertTrue(res_name["success"])
            self.assertEqual(res_name["product"]["title"], "Cozy Pottery")
            self.assertEqual(res_name["reviews"][0]["product_id"], "112233")
            self.assertEqual(res_name["reviews"][0]["review_date"], "2024-11-19")
            self.assertIsNone(res_name["reviews"][0]["verified_purchase"])
            self.assertEqual(
                [p for p, _ in requested_endpoints],
                ["/v3/application/shops", "/v3/application/shops/445566/reviews"],
            )
            self.assertEqual(requested_endpoints[0][1].get("shop_name"), "CozyPotteryStudio")

            requested_endpoints.clear()
            res_num = self.manager.fetch_and_normalize(
                "https://www.etsy.com/shop/445566",
                client=_mock_client(handler),
            )
            self.assertTrue(res_num["success"])
            self.assertEqual([p for p, _ in requested_endpoints], ["/v3/application/shops/445566/reviews"])

    def test_03_pagination_review_limit_and_deduplication(self):
        offsets_seen = []

        def handler(req: httpx.Request) -> httpx.Response:
            offset = int(req.url.params.get("offset", "0"))
            limit = int(req.url.params.get("limit", "25"))
            offsets_seen.append((offset, limit))
            if offset == 0:
                return httpx.Response(
                    200,
                    json={
                        "count": 50,
                        "results": [
                            {"transaction_id": 1001, "listing_id": 987654321, "rating": 5, "review": "First unique review."},
                            {"transaction_id": 1002, "listing_id": 987654321, "rating": 4, "review": "Second unique review."},
                        ],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "count": 50,
                    "results": [
                        # Duplicate of 1002 across page boundary
                        {"transaction_id": 1002, "listing_id": 987654321, "rating": 4, "review": "Second unique review."},
                        {"transaction_id": 1003, "listing_id": 987654321, "rating": 5, "review": "Third unique review."},
                        {"transaction_id": 1004, "listing_id": 987654321, "rating": 5, "review": "Fourth unique review."},
                    ],
                },
            )

        with patch.dict(os.environ, {"ETSY_API_KEY": "k:s"}, clear=False):
            # Page 1 has 2 items (with limit=3, page 1 asks limit=3, returns 2 -> next page asks remaining=1 or we get 3 total)
            res = self.manager.fetch_and_normalize(
                "https://www.etsy.com/listing/987654321/mug",
                max_pages=4,
                review_limit=3,
                client=_mock_client(handler),
            )

        self.assertTrue(res["success"])
        self.assertEqual(len(res["reviews"]), 3)
        self.assertEqual([r["review_id"] for r in res["reviews"]], ["etsy_1001", "etsy_1002", "etsy_1003"])
        self.assertEqual(offsets_seen, [(0, 3), (2, 1)])

    def test_04_separation_between_official_api_and_permitted_public(self):
        connector = self.registry.get_connector("etsy")
        with patch.dict(os.environ, {"ETSY_API_KEY": "", "ETSY_SHARED_SECRET": ""}, clear=False):
            self.assertEqual(connector.select_access_method(), "permitted_public")
            with self.assertRaises(ConnectorError) as ctx:
                connector.fetch_via_official_api(
                    "https://www.etsy.com/listing/987654321/mug",
                    "987654321",
                )
            self.assertEqual(ctx.exception.status, ConnectorStatus.NOT_CONFIGURED)

            # Permitted public HTML mode extracts JSON-LD without attempting openapi.etsy.com
            requested_hosts = []

            def html_handler(req: httpx.Request) -> httpx.Response:
                requested_hosts.append(req.url.host)
                return httpx.Response(
                    200,
                    text="""
                    <html><head><title>Mug | Etsy</title>
                    <script type="application/ld+json">
                    {"@type":"Product","name":"Stoneware Mug","review":[{"@id":"pub1","reviewBody":"Warm ceramic handle.","reviewRating":{"ratingValue":"5"},"author":{"name":"Claire"}}]}
                    </script></head><body></body></html>
                    """,
                )

            pub_res = self.manager.fetch_and_normalize(
                "https://www.etsy.com/listing/987654321/mug",
                client=_mock_client(html_handler),
            )
            self.assertTrue(pub_res["success"])
            self.assertEqual(pub_res["access_mode"], "permitted_public")
            self.assertEqual(requested_hosts, ["www.etsy.com"])

        # When ETSY_API_KEY is set and API returns 401/empty, it must NOT fall back silently to HTML scraping
        extractor = EtsyReviewExtractor()
        seen_urls = []

        def api_only_handler(req: httpx.Request) -> httpx.Response:
            seen_urls.append(str(req.url))
            return httpx.Response(401, json={"error": "invalid_api_key"})

        with patch.dict(os.environ, {"ETSY_API_KEY": "bad_key:bad_secret"}, clear=False):
            res_auth_fail = self.manager.fetch_and_normalize(
                "https://www.etsy.com/listing/987654321/mug",
                client=_mock_client(api_only_handler),
            )
        self.assertFalse(res_auth_fail["success"])
        self.assertEqual(res_auth_fail["status"], ConnectorStatus.AUTHENTICATION_FAILED.value)
        self.assertTrue(all("openapi.etsy.com" in u for u in seen_urls))
        self.assertEqual(extractor.extract_identifier("https://www.etsy.com/listing/987654321/mug"), ("listing", "987654321"))

    def test_05_error_handling_auth_rate_limit_timeout_malformed_empty_and_partial(self):
        with patch.dict(os.environ, {"ETSY_API_KEY": "key:secret_do_not_leak"}, clear=False):
            # 1. HTTP 403 API key rejected -> AUTHENTICATION_FAILED (no retry)
            c403_auth = 0

            def h403_auth(req: httpx.Request) -> httpx.Response:
                nonlocal c403_auth
                c403_auth += 1
                return httpx.Response(403, json={"error": "Invalid API key or shared secret"})

            r403a = self.manager.fetch_and_normalize(
                "https://www.etsy.com/listing/987654321/mug",
                client=_mock_client(h403_auth),
            )
            self.assertEqual(r403a["status"], ConnectorStatus.AUTHENTICATION_FAILED.value)
            self.assertEqual(c403_auth, 1)
            self.assertNotIn("secret_do_not_leak", json.dumps(r403a))

            # 2. HTTP 403 access restriction -> ACCESS_RESTRICTED (no retry)
            r403b = self.manager.fetch_and_normalize(
                "https://www.etsy.com/listing/987654321/mug",
                client=_mock_client(lambda req: httpx.Response(403, text="Forbidden")),
            )
            self.assertEqual(r403b["status"], ConnectorStatus.ACCESS_RESTRICTED.value)

            # 3. HTTP 429 rate limit -> RATE_LIMITED (no retry)
            c429 = 0

            def h429(req: httpx.Request) -> httpx.Response:
                nonlocal c429
                c429 += 1
                return httpx.Response(429, json={"error": "rate limit exceeded"})

            r429 = self.manager.fetch_and_normalize(
                "https://www.etsy.com/listing/987654321/mug",
                client=_mock_client(h429),
            )
            self.assertEqual(r429["status"], ConnectorStatus.RATE_LIMITED.value)
            self.assertEqual(c429, 1)

            # 4. Network timeout -> NETWORK_TIMEOUT
            def hto(req: httpx.Request) -> httpx.Response:
                raise httpx.ReadTimeout("timed out", request=req)

            rto = self.manager.fetch_and_normalize(
                "https://www.etsy.com/listing/987654321/mug",
                client=_mock_client(hto),
            )
            self.assertEqual(rto["status"], ConnectorStatus.NETWORK_TIMEOUT.value)

            # 5. Malformed payloads -> CONNECTION_FAILED
            for bad_resp in (
                httpx.Response(200, text="not json"),
                httpx.Response(200, json=["unexpected"]),
                httpx.Response(200, json={"count": 1, "results": "not-a-list"}),
                httpx.Response(200, json={"unexpected": True}),
            ):
                rbad = self.manager.fetch_and_normalize(
                    "https://www.etsy.com/listing/987654321/mug",
                    client=_mock_client(lambda req, r=bad_resp: r),
                )
                self.assertEqual(rbad["status"], ConnectorStatus.CONNECTION_FAILED.value)

            # 6. Empty results -> PARTIAL_SUCCESS + CSV fallback
            rempty = self.manager.fetch_and_normalize(
                "https://www.etsy.com/listing/987654321/mug",
                client=_mock_client(lambda req: httpx.Response(200, json={"count": 0, "results": []})),
            )
            self.assertTrue(rempty["success"])
            self.assertEqual(rempty["status"], ConnectorStatus.PARTIAL_SUCCESS.value)
            self.assertEqual(len(rempty["reviews"]), 0)
            self.assertTrue(rempty["csv_fallback_recommended"])

            # 7. Partial multi-page failure (page 1 succeeds, page 2 hits 429)
            calls_partial = 0

            def hpartial(req: httpx.Request) -> httpx.Response:
                nonlocal calls_partial
                calls_partial += 1
                if calls_partial == 1:
                    return httpx.Response(
                        200,
                        json={
                            "count": 100,
                            "results": [
                                {"transaction_id": 501, "listing_id": 987654321, "rating": 5, "review": "Page 1 review preserved."}
                            ],
                        },
                    )
                return httpx.Response(429, json={"error": "quota limit"})

            rpart = self.manager.fetch_and_normalize(
                "https://www.etsy.com/listing/987654321/mug",
                max_pages=2,
                review_limit=10,
                client=_mock_client(hpartial),
            )
            self.assertTrue(rpart["success"])
            self.assertEqual(rpart["status"], ConnectorStatus.PARTIAL_SUCCESS.value)
            self.assertEqual(len(rpart["reviews"]), 1)
            self.assertEqual(rpart["reviews"][0]["review_text"], "Page 1 review preserved.")

    def test_06_fastapi_fetch_status_and_csv_fallback_for_etsy(self):
        client = TestClient(app)

        with patch.dict(os.environ, {"ETSY_API_KEY": "k:very_secret_value"}, clear=False):
            sources_resp = client.get("/api/review-sources")
            self.assertEqual(sources_resp.status_code, 200)
            self.assertNotIn("very_secret_value", sources_resp.text)
            etsy_entry = next(p for p in sources_resp.json()["platforms"] if p["platform_id"] == "etsy")
            self.assertEqual(etsy_entry["status"], ConnectorStatus.CONFIGURED.value)
            self.assertIn("official_api", etsy_entry["supported_access_methods"])

            check_resp = client.post("/api/review-sources/check", json={"platform_id": "etsy"})
            self.assertEqual(check_resp.status_code, 200)
            self.assertEqual(check_resp.json()["status"], ConnectorStatus.CONFIGURED.value)
            self.assertNotIn("very_secret_value", check_resp.text)

            def handler(req: httpx.Request) -> httpx.Response:
                return httpx.Response(
                    200,
                    json={
                        "count": 10,
                        "results": [
                            {"transaction_id": 801, "listing_id": 987654321, "rating": 5, "review": "Sturdy walnut tray."},
                            {"transaction_id": 802, "listing_id": 987654321, "rating": 4, "review": "Lovely grain pattern."},
                            {"transaction_id": 803, "listing_id": 987654321, "rating": 5, "review": "Packaged safely."},
                        ],
                    },
                )

            with patch("httpx.Client", side_effect=lambda **kwargs: _mock_client(handler)):
                fetch_resp = client.post(
                    "/api/review-sources/fetch",
                    json={"url": "https://www.etsy.com/listing/987654321/tray", "max_pages": 3, "limit": 2},
                )
            self.assertEqual(fetch_resp.status_code, 200)
            body = fetch_resp.json()
            self.assertEqual(body["status"], ConnectorStatus.SUCCESS.value)
            self.assertEqual(body["access_mode"], "official_api")
            self.assertEqual(body["review_count"], 2)
            self.assertTrue(body["csv_fallback_available"])
            self.assertNotIn("very_secret_value", fetch_resp.text)

            # On 401/429 API failure, /api/review-sources/fetch surfaces clear status + CSV fallback
            with patch(
                "httpx.Client",
                side_effect=lambda **kwargs: _mock_client(lambda req: httpx.Response(429, json={"error": "limit"})),
            ):
                err_resp = client.post(
                    "/api/review-sources/fetch",
                    json={"url": "https://www.etsy.com/listing/987654321/tray"},
                )
            self.assertEqual(err_resp.status_code, 429)
            err_body = err_resp.json()
            self.assertEqual(err_body["status"], ConnectorStatus.RATE_LIMITED.value)
            self.assertTrue(err_body["csv_fallback_available"])

    def test_07_find_shops_zero_multiple_malformed_and_http_errors(self):
        with patch.dict(os.environ, {"ETSY_API_KEY": "k:s", "ETSY_SHARED_SECRET": ""}, clear=False):
            # 1. Multiple matches where one matches shop_name case-insensitively
            def multi_with_exact(req: httpx.Request) -> httpx.Response:
                if req.url.path == "/v3/application/shops":
                    return httpx.Response(
                        200,
                        json={
                            "count": 2,
                            "results": [
                                {"shop_id": 111, "shop_name": "CozyPotteryStudioTwo", "title": "Cozy Two"},
                                {"shop_id": 222, "shop_name": "cozypotterystudio", "title": "Cozy Exact"},
                            ],
                        },
                    )
                if req.url.path == "/v3/application/shops/222/reviews":
                    return httpx.Response(
                        200,
                        json={
                            "count": 1,
                            "results": [
                                {
                                    "shop_id": 222,
                                    "listing_id": 9001,
                                    "rating": 5,
                                    "review": "Matched exact shop via findShops.",
                                    "create_timestamp": 1731500000,
                                }
                            ],
                        },
                    )
                return httpx.Response(404)

            res_exact = self.manager.fetch_and_normalize(
                "https://www.etsy.com/shop/CozyPotteryStudio",
                client=_mock_client(multi_with_exact),
            )
            self.assertTrue(res_exact["success"])
            self.assertEqual(res_exact["product"]["title"], "Cozy Exact")
            self.assertEqual(len(res_exact["reviews"]), 1)
            self.assertIsNone(res_exact["reviews"][0]["reviewer_id"])
            self.assertIsNone(res_exact["reviews"][0]["verified_purchase"])

            # 2. Zero results -> PARTIAL_SUCCESS with 0 reviews and CSV fallback
            res_zero = self.manager.fetch_and_normalize(
                "https://www.etsy.com/shop/MissingShopName",
                client=_mock_client(lambda req: httpx.Response(200, json={"count": 0, "results": []})),
            )
            self.assertTrue(res_zero["success"])
            self.assertEqual(res_zero["status"], ConnectorStatus.PARTIAL_SUCCESS.value)
            self.assertEqual(len(res_zero["reviews"]), 0)
            self.assertTrue(res_zero["csv_fallback_recommended"])

            # 3. Ambiguous multiple non-exact matches -> CONNECTION_FAILED
            res_ambig = self.manager.fetch_and_normalize(
                "https://www.etsy.com/shop/CozyPotteryStudio",
                client=_mock_client(
                    lambda req: httpx.Response(
                        200,
                        json={
                            "count": 2,
                            "results": [
                                {"shop_id": 111, "shop_name": "CozyPotteryOne"},
                                {"shop_id": 222, "shop_name": "CozyPotteryTwo"},
                            ],
                        },
                    )
                ),
            )
            self.assertFalse(res_ambig["success"])
            self.assertEqual(res_ambig["status"], ConnectorStatus.CONNECTION_FAILED.value)

            # 4. Malformed findShops payloads / invalid shop_id -> CONNECTION_FAILED
            for bad_shop_resp in (
                httpx.Response(200, text="invalid json"),
                httpx.Response(200, json=["not-a-dict"]),
                httpx.Response(200, json={"count": 1}),
                httpx.Response(200, json={"count": 1, "results": "bad"}),
                httpx.Response(200, json={"count": 1, "results": [{"shop_name": "CozyPotteryStudio", "shop_id": "abc"}]}),
                httpx.Response(200, json={"count": 1, "results": [{"shop_name": "CozyPotteryStudio", "shop_id": True}]}),
            ):
                r_bad = self.manager.fetch_and_normalize(
                    "https://www.etsy.com/shop/CozyPotteryStudio",
                    client=_mock_client(lambda req, resp=bad_shop_resp: resp),
                )
                self.assertFalse(r_bad["success"])
                self.assertEqual(r_bad["status"], ConnectorStatus.CONNECTION_FAILED.value)

            # 5. findShops HTTP errors (401, 403, 429)
            for code, expected_status in (
                (401, ConnectorStatus.AUTHENTICATION_FAILED),
                (403, ConnectorStatus.ACCESS_RESTRICTED),
                (429, ConnectorStatus.RATE_LIMITED),
            ):
                r_http = self.manager.fetch_and_normalize(
                    "https://www.etsy.com/shop/CozyPotteryStudio",
                    client=_mock_client(lambda req, c=code: httpx.Response(c, text="error")),
                )
                self.assertFalse(r_http["success"])
                self.assertEqual(r_http["status"], expected_status.value)


if __name__ == "__main__":
    unittest.main()
