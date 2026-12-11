"""
Mocked unit & integration tests for Phase A0, Step 3:
- 17 modular platform connectors (app/review_sources/providers/)
- ReviewSourceRegistry (app/review_sources/registry.py)
- ReviewSourceManager (app/review_sources/manager.py)

NOTE: All HTTP/API calls in this suite use httpx.MockTransport mocks.
No live network requests or live platform API calls are performed here.
"""

import json
import os
import unittest
from unittest.mock import patch

import httpx

from app.review_sources import (
    ConnectorError,
    ConnectorStatus,
    ReviewSourceManager,
    ReviewSourceRegistry,
    UNIFIED_REVIEW_FIELDS,
)


def _mock_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


class TestStep3UniversalReviewSourcesMocked(unittest.TestCase):
    def setUp(self):
        self.registry = ReviewSourceRegistry()
        self.manager = ReviewSourceManager(self.registry)

    def test_01_registry_registers_all_17_connectors_and_aliases(self):
        expected_ids = {
            "amazon",
            "flipkart",
            "ebay",
            "walmart",
            "target",
            "bestbuy",
            "newegg",
            "aliexpress",
            "etsy",
            "ajio",
            "myntra",
            "mamaearth",
            "google_play",
            "apple_app_store",
            "steam",
            "g2",
            "wordpress",
            "trustpilot",
            "yelp",
            "google_maps",
        }
        registered = set(self.registry.list_platform_ids())
        self.assertEqual(registered, expected_ids)
        self.assertEqual(len(self.registry.list_connectors()), 20)

        # Legacy aliases resolve cleanly
        self.assertIs(self.registry.get_connector("google_places"), self.registry.get_connector("google_maps"))
        self.assertIs(self.registry.get_connector("wordpress_plugins"), self.registry.get_connector("wordpress"))

        # Status inspection never exposes secrets
        statuses = self.manager.list_connector_statuses()
        self.assertEqual(len(statuses), 20)
        for st in statuses:
            self.assertIn("platform_id", st)
            self.assertIn("status", st)
            self.assertIn("capabilities", st)

    def test_02_url_validation_and_ssrf_protection(self):
        # Empty / malformed / unsupported / private IPs
        for bad_url in [
            "",
            "not-a-url",
            "ftp://www.amazon.com/dp/B0BTEST123",
            "https://unsupported-shop-xyz.example.com/item/1",
        ]:
            res = self.manager.validate_url(bad_url)
            self.assertFalse(res["valid"], msg=f"Should reject {bad_url}")

        for ssrf_url in [
            "http://127.0.0.1/dp/B0BTEST123",
            "http://localhost:8000/dp/B0BTEST123",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.5/internal",
        ]:
            res = self.manager.validate_url(ssrf_url)
            self.assertFalse(res["valid"])
            self.assertEqual(res["status"], ConnectorStatus.ACCESS_RESTRICTED.value)

        # Short URLs requiring redirect resolution are allowed by validate_url
        fl = self.manager.validate_url("https://dl.flipkart.com/s/tOg9!GNNNN")
        self.assertTrue(fl["valid"])
        self.assertEqual(fl["platform_id"], "flipkart")
        self.assertTrue(fl["requires_redirect_resolution"])

        # Target fragment & query preserved cleanly
        tg = self.manager.validate_url(
            "https://www.target.com/p/harry-potter-adult-cardigan/-/A-1014232652?preselect=1012119097#lnk=sametab"
        )
        self.assertTrue(tg["valid"])
        self.assertEqual(tg["platform_id"], "target")
        self.assertEqual(tg["identifier"], "1014232652")

    def test_03_unimplemented_apis_never_simulate_success(self):
        # Calling fetch_via_official_api on unimplemented partner APIs raises NOT_CONFIGURED or UNSUPPORTED
        for pid in ("amazon", "flipkart", "walmart", "ebay", "google_play"):
            conn = self.registry.get_connector(pid)
            with self.assertRaises(ConnectorError) as ctx:
                conn.fetch_via_official_api("https://example.com", "ID123")
            self.assertIn(ctx.exception.status, {ConnectorStatus.NOT_CONFIGURED, ConnectorStatus.UNSUPPORTED})

        # Even if partner credentials are set, unimplemented API explicitly rejects with UNSUPPORTED
        with patch.dict(os.environ, {"AMAZON_CLIENT_ID": "cid", "AMAZON_CLIENT_SECRET": "csec"}):
            amz = self.registry.get_connector("amazon")
            with self.assertRaises(ConnectorError) as ctx:
                amz.fetch_via_official_api("https://www.amazon.com/dp/B0TEST1234", "B0TEST1234")
            self.assertEqual(ctx.exception.status, ConnectorStatus.UNSUPPORTED)

        # Third-party provider without REVIEW_PROVIDER_API_KEY -> NOT_CONFIGURED; with key -> UNSUPPORTED
        with patch.dict(os.environ, {"REVIEW_PROVIDER_API_KEY": ""}, clear=False):
            with self.assertRaises(ConnectorError) as ctx:
                self.registry.get_connector("amazon").fetch_via_provider("https://www.amazon.com/dp/B0TEST1234", "B0TEST1234")
            self.assertEqual(ctx.exception.status, ConnectorStatus.NOT_CONFIGURED)

        with patch.dict(os.environ, {"REVIEW_PROVIDER_API_KEY": "prov_secret_123"}):
            with self.assertRaises(ConnectorError) as ctx:
                self.registry.get_connector("amazon").fetch_via_provider("https://www.amazon.com/dp/B0TEST1234", "B0TEST1234")
            self.assertEqual(ctx.exception.status, ConnectorStatus.UNSUPPORTED)

        # Optional-API connectors return NOT_CONFIGURED if fetch_via_official_api called without key
        with patch.dict(os.environ, {"ETSY_API_KEY": ""}, clear=False):
            with self.assertRaises(ConnectorError) as ctx:
                self.registry.get_connector("etsy").fetch_via_official_api("https://www.etsy.com/listing/1/a", "1")
            self.assertEqual(ctx.exception.status, ConnectorStatus.NOT_CONFIGURED)

    def test_04_missing_credentials_api_required_connectors(self):
        with patch.dict(os.environ, {"YELP_API_KEY": "", "GOOGLE_PLACES_API_KEY": ""}, clear=False):
            yelp_status = self.manager.check_connector_status("yelp")
            self.assertEqual(yelp_status["status"], ConnectorStatus.NOT_CONFIGURED.value)

            yelp_res = self.manager.fetch_and_normalize("https://www.yelp.com/biz/north-india-restaurant")
            self.assertFalse(yelp_res["success"])
            self.assertEqual(yelp_res["status"], ConnectorStatus.NOT_CONFIGURED.value)
            self.assertTrue(yelp_res["csv_fallback_recommended"])
            self.assertEqual(yelp_res["reviews"], [])

            gm_res = self.manager.fetch_and_normalize("https://www.google.com/maps/place/Test+Cafe")
            self.assertFalse(gm_res["success"])
            self.assertEqual(gm_res["status"], ConnectorStatus.NOT_CONFIGURED.value)
            self.assertEqual(gm_res["reviews"], [])

    def test_05_mocked_shopping_connectors_1_through_9(self):
        # 1. Amazon (mocked JSON-LD / HTML + duplicate review ID deduplication + null reviewer_id preserved)
        amazon_html = """
        <html><head><title>Amazon Test Keyboard</title></head><body>
          <span id="productTitle">Mechanical Keyboard Pro</span>
          <div data-hook="review" id="AMZ_R1">
            <span class="a-profile-name">Alice</span>
            <i data-hook="review-star-rating"><span class="a-icon-alt">5.0 out of 5 stars</span></i>
            <a data-hook="review-title"><span>Solid aluminum build</span></a>
            <span data-hook="review-date">Reviewed in the United States on November 1, 2025</span>
            <span data-hook="avp-badge">Verified Purchase</span>
            <span data-hook="review-body"><span>Keys are crisp and stabilizers have zero rattle.</span></span>
            <span data-hook="helpful-vote-statement">4 people found this helpful</span>
          </div>
          <div data-hook="review" id="AMZ_R1">
            <span class="a-profile-name">Alice</span>
            <i data-hook="review-star-rating"><span class="a-icon-alt">5.0 out of 5 stars</span></i>
            <a data-hook="review-title"><span>Solid aluminum build</span></a>
            <span data-hook="review-date">Reviewed in the United States on November 1, 2025</span>
            <span data-hook="review-body"><span>Keys are crisp and stabilizers have zero rattle.</span></span>
          </div>
        </body></html>
        """
        res_amz = self.manager.fetch_and_normalize(
            "https://www.amazon.com/dp/B0BTEST123",
            client=_mock_client(lambda req: httpx.Response(200, text=amazon_html)),
        )
        self.assertTrue(res_amz["success"])
        self.assertEqual(res_amz["platform_id"], "amazon")
        # Amazon extractor deduplicates same HTML review_id internally before manager normalization
        self.assertEqual(res_amz["extraction_stats"]["raw_retrieved_count"], 1)
        self.assertEqual(res_amz["extraction_stats"]["normalized_count"], 1)
        self.assertEqual(res_amz["extraction_stats"]["duplicates_removed"], 0)
        r0 = res_amz["reviews"][0]
        for field in UNIFIED_REVIEW_FIELDS:
            self.assertIn(field, r0)
        self.assertEqual(r0["review_id"], "AMZ_R1")
        self.assertIsNone(r0["reviewer_id"])  # never fabricated
        self.assertIn("review_text", res_amz["ml_records"][0])
        self.assertIsNone(res_amz["ml_records"][0]["reviewer_id"])

        # 2. Flipkart (short link redirect + evil redirect blocked)
        flipkart_html = """
        <html><head><title>Phone - Flipkart</title></head><body>
          <span class="VU-ZEz">Pixel Test Phone</span>
          <div class="cPHDOP"><div class="col EPCmJX">
            <div class="XQDdHH">4</div>
            <p class="z9E0IG">Great camera</p>
            <div class="ZmyHeo"><div>Sharp daylight photos and reliable battery.</div></div>
            <p class="_2sc7ZR _2V5EHH">Ananya</p>
            <p class="_2sc7ZR">10 Nov, 2025</p>
          </div></div>
        </body></html>
        """

        def fk_handler(req: httpx.Request) -> httpx.Response:
            if "dl.flipkart.com" in str(req.url):
                return httpx.Response(
                    302,
                    headers={"Location": "https://www.flipkart.com/pixel-test-phone/p/itm1234567890?pid=MOBTEST123"},
                )
            return httpx.Response(200, text=flipkart_html)

        with patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False):
            res_fk = self.manager.fetch_and_normalize(
                "https://dl.flipkart.com/s/tOg9!GNNNN",
                client=_mock_client(fk_handler),
            )
        self.assertTrue(res_fk["success"])
        self.assertEqual(res_fk["platform_id"], "flipkart")
        self.assertEqual(res_fk["identifier"], "MOBTEST123")
        self.assertEqual(len(res_fk["reviews"]), 1)

        # Flipkart unrelated domain redirect blocked cleanly
        res_fk_bad = self.manager.fetch_and_normalize(
            "https://dl.flipkart.com/s/tOg9!GNNNN",
            client=_mock_client(
                lambda req: httpx.Response(302, headers={"Location": "https://evil.example.com/phish"})
                if "dl.flipkart.com" in str(req.url)
                else httpx.Response(200, text="<html></html>")
            ),
        )
        self.assertFalse(res_fk_bad["success"])

        # 3. eBay (HTTP 403 access restriction -> ACCESS_RESTRICTED, zero predictions, CSV fallback)
        res_ebay = self.manager.fetch_and_normalize(
            "https://www.ebay.com/itm/176070349595",
            client=_mock_client(lambda req: httpx.Response(403, text="Forbidden")),
        )
        self.assertFalse(res_ebay["success"])
        self.assertEqual(res_ebay["status"], ConnectorStatus.ACCESS_RESTRICTED.value)
        self.assertTrue(res_ebay["csv_fallback_recommended"])
        self.assertEqual(res_ebay["reviews"], [])
        self.assertEqual(res_ebay["ml_records"], [])

        # 4. Walmart (embedded Next.js __NEXT_DATA__)
        walmart_nd = {
            "props": {
                "pageProps": {
                    "initialData": {
                        "data": {
                            "product": {"name": "Walmart Test Coffee Maker"},
                            "reviews": {
                                "customerReviews": [
                                    {
                                        "reviewId": "WM_1",
                                        "reviewTitle": "Brews fast",
                                        "reviewText": "Heats water quickly and carafe does not drip.",
                                        "rating": 5,
                                        "userNickname": "Chris",
                                        "reviewSubmissionTime": "2025-10-12",
                                        "badges": [{"id": "VerifiedPurchaser"}],
                                    }
                                ]
                            },
                        }
                    }
                }
            }
        }
        walmart_html = f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(walmart_nd)}</script></html>'
        res_wm = self.manager.fetch_and_normalize(
            "https://www.walmart.com/ip/test-coffee-maker/123456789",
            client=_mock_client(lambda req: httpx.Response(200, text=walmart_html)),
        )
        self.assertTrue(res_wm["success"])
        self.assertEqual(res_wm["platform_id"], "walmart")
        self.assertEqual(res_wm["reviews"][0]["review_id"], "WM_1")
        self.assertTrue(res_wm["reviews"][0]["verified_purchase"])

        # 5. Target (#lnk=sametab URL + review card)
        target_html = """
        <html><body>
          <h1 data-test="product-title">Harry Potter Adult Cardigan</h1>
          <div data-test="review-card">
            <div data-test="review-card--title">Warm knit</div>
            <div data-test="review-card--text">Embroidery held up cleanly after gentle wash.</div>
            <span data-test="ratings" content="5">5</span>
            <span data-test="review-card--date">November 12, 2025</span>
            <span data-test="review-card--username">Morgan</span>
          </div>
        </body></html>
        """
        res_tg = self.manager.fetch_and_normalize(
            "https://www.target.com/p/harry-potter-adult-cardigan/-/A-1014232652?preselect=1012119097#lnk=sametab",
            client=_mock_client(lambda req: httpx.Response(200, text=target_html)),
        )
        self.assertTrue(res_tg["success"])
        self.assertEqual(res_tg["platform_id"], "target")
        self.assertEqual(res_tg["identifier"], "1014232652")
        self.assertEqual(len(res_tg["reviews"]), 1)

        # 6. Best Buy
        bestbuy_html = """
        <html><body>
          <div class="sku-title"><h1>Best Buy Headphones</h1></div>
          <li class="review-item">
            <h4 class="review-title">Clear ANC</h4>
            <p class="pre-white-space">Active noise canceling works well on commuter flights.</p>
            <div class="c-ratings-reviews"><p class="visually-hidden">Rated 4 out of 5 stars</p></div>
            <span class="submission-date">Nov 5, 2025</span>
            <div class="ugc-author">Dana</div>
          </li>
        </body></html>
        """
        res_bb = self.manager.fetch_and_normalize(
            "https://www.bestbuy.com/site/test-headphones/6543210.p",
            client=_mock_client(lambda req: httpx.Response(200, text=bestbuy_html)),
        )
        self.assertTrue(res_bb["success"])
        self.assertEqual(res_bb["platform_id"], "bestbuy")
        self.assertEqual(len(res_bb["reviews"]), 1)

        # 7. Newegg
        newegg_html = """<html><body><h1 class="product-title">NVMe SSD 1TB</h1>
          <div class="comments-cell"><h4 class="comments-title">Fast read speeds</h4>
          <div class="comments-content">Boot times dropped noticeably after cloning OS.</div></div></body></html>"""
        res_ne = self.manager.fetch_and_normalize(
            "https://www.newegg.com/p/N82E16820147790",
            client=_mock_client(lambda req: httpx.Response(200, text=newegg_html)),
        )
        self.assertTrue(res_ne["success"])
        self.assertEqual(res_ne["platform_id"], "newegg")
        self.assertIsNone(res_ne["reviews"][0]["rating"])  # missing rating stays None

        # 8. AliExpress
        ae_html = """<html><body><h1 data-pl="product-title">USB-C Hub</h1>
          <div class="feedback-item"><p class="buyer-feedback">HDMI 4K output works with MacBook Air.</p></div></body></html>"""
        res_ae = self.manager.fetch_and_normalize(
            "https://www.aliexpress.com/item/1005001234567890.html",
            client=_mock_client(lambda req: httpx.Response(200, text=ae_html)),
        )
        self.assertTrue(res_ae["success"])
        self.assertEqual(res_ae["platform_id"], "aliexpress")
        self.assertEqual(len(res_ae["reviews"]), 1)

        # 9. Etsy (Official API mode with ETSY_API_KEY + permitted public fallback without key)
        with patch.dict(os.environ, {"ETSY_API_KEY": "test_etsy_key"}):
            res_etsy_api = self.manager.fetch_and_normalize(
                "https://www.etsy.com/listing/987654321/handmade-mug",
                client=_mock_client(
                    lambda req: httpx.Response(
                        200,
                        json={
                            "results": [
                                {
                                    "transaction_id": 11,
                                    "listing_id": 987654321,
                                    "rating": 5,
                                    "review": "Beautiful glaze and sturdy handle.",
                                    "create_timestamp": 1730500000,
                                }
                            ]
                        },
                    )
                ),
            )
            self.assertTrue(res_etsy_api["success"])
            self.assertEqual(res_etsy_api["access_mode"], "official_api")
            self.assertEqual(len(res_etsy_api["reviews"]), 1)

        etsy_public_html = """<html><body><h1>Handmade Mug</h1>
          <div data-region="review-card"><p>Packed carefully and arrived intact.</p></div></body></html>"""
        with patch.dict(os.environ, {"ETSY_API_KEY": ""}, clear=False):
            res_etsy_pub = self.manager.fetch_and_normalize(
                "https://www.etsy.com/listing/987654321/handmade-mug",
                client=_mock_client(lambda req: httpx.Response(200, text=etsy_public_html)),
            )
            self.assertTrue(res_etsy_pub["success"])
            self.assertEqual(res_etsy_pub["access_mode"], "permitted_public")

    def test_06_mocked_app_store_and_business_connectors_10_through_17(self):
        # 10. Google Play Store
        gp_html = """
        <html><body>
          <h1 itemprop="name">Focus Timer</h1>
          <div data-review-id="gp_r1">
            <div class="X5PpBb">Alex</div>
            <div aria-label="Rated 4 stars out of five stars"></div>
            <span class="bp9Aid">November 2, 2025</span>
            <div class="h3YV2d">Simple pomodoro timer without intrusive ads.</div>
            <div class="AJTPZc">7 people found this helpful</div>
          </div>
        </body></html>
        """
        res_gp = self.manager.fetch_and_normalize(
            "https://play.google.com/store/apps/details?id=com.example.focustimer",
            client=_mock_client(lambda req: httpx.Response(200, text=gp_html)),
        )
        self.assertTrue(res_gp["success"])
        self.assertEqual(res_gp["platform_id"], "google_play")
        self.assertEqual(res_gp["reviews"][0]["helpful_votes"], 7)

        # 11. Apple App Store (public iTunes RSS JSON official endpoint)
        def apple_handler(req: httpx.Request) -> httpx.Response:
            if "page=1" in str(req.url):
                return httpx.Response(
                    200,
                    json={
                        "feed": {
                            "entry": [
                                {"im:name": {"label": "Example Notes App"}},
                                {
                                    "id": {"label": "ios_1"},
                                    "title": {"label": "Clean UI"},
                                    "content": {"label": "Syncs notes reliably between iPad and iPhone."},
                                    "im:rating": {"label": "5"},
                                    "author": {"name": {"label": "Sam"}},
                                    "updated": {"label": "2025-11-01T10:00:00-07:00"},
                                    "im:voteSum": {"label": "4"},
                                },
                            ]
                        }
                    },
                )
            return httpx.Response(200, json={"feed": {"entry": []}})

        res_ios = self.manager.fetch_and_normalize(
            "https://apps.apple.com/us/app/example-notes/id123456789",
            max_pages=2,
            client=_mock_client(apple_handler),
        )
        self.assertTrue(res_ios["success"])
        self.assertEqual(res_ios["platform_id"], "apple_app_store")
        self.assertEqual(res_ios["access_mode"], "official_api")
        self.assertEqual(res_ios["reviews"][0]["review_date"], "2025-11-01")

        # 12. Steam (official public Steamworks IUserReviewsService with input_json + cursor)
        def steam_handler(req: httpx.Request) -> httpx.Response:
            u = str(req.url)
            if "appdetails" in u:
                return httpx.Response(200, json={"730": {"success": True, "data": {"name": "Counter-Strike 2"}}})
            raw_ij = req.url.params.get("input_json")
            cursor = req.url.params.get("cursor")
            if raw_ij:
                cursor = json.loads(raw_ij).get("cursor", "*")
            if cursor == "*":
                return httpx.Response(
                    200,
                    json={
                        "response": {
                            "success": 1,
                            "cursor": "NEXT_CUR",
                            "reviews": [
                                {
                                    "recommendationid": "s1",
                                    "review": "Tactical gunplay feels tight and responsive.",
                                    "voted_up": True,
                                    "votes_up": 15,
                                    "timestamp_created": 1731000000,
                                    "steam_purchase": True,
                                    "author": {"steamid": "76561198000000001"},
                                }
                            ],
                        }
                    },
                )
            return httpx.Response(
                200,
                json={
                    "response": {
                        "success": 1,
                        "cursor": "NEXT_CUR",
                        "reviews": [
                            {
                                "recommendationid": "s2",
                                "review": "Matchmaking servers lagged tonight.",
                                "voted_up": False,
                                "votes_up": 3,
                                "timestamp_created": 1731100000,
                                "steam_purchase": False,
                                "author": {"steamid": "76561198000000002"},
                            }
                        ],
                    }
                },
            )

        res_steam = self.manager.fetch_and_normalize(
            "https://store.steampowered.com/app/730/CounterStrike_2/",
            max_pages=2,
            client=_mock_client(steam_handler),
        )
        self.assertTrue(res_steam["success"])
        self.assertEqual(res_steam["platform_id"], "steam")
        self.assertEqual(res_steam["access_mode"], "official_api")
        self.assertEqual(len(res_steam["reviews"]), 2)
        self.assertEqual(res_steam["reviews"][0]["reviewer_id"], "76561198000000001")

        # 13. G2 Safe-Mode (missing token -> NOT_CONFIGURED; unverified token -> ACCESS_RESTRICTED, no network scraping)
        g2_calls = 0

        def g2_handler(req: httpx.Request) -> httpx.Response:
            nonlocal g2_calls
            g2_calls += 1
            return httpx.Response(200, json={})

        with patch.dict(os.environ, {"G2_API_TOKEN": ""}, clear=False):
            res_g2_missing = self.manager.fetch_and_normalize(
                "https://www.g2.com/products/slack/reviews",
                client=_mock_client(g2_handler),
            )
            self.assertFalse(res_g2_missing["success"])
            self.assertEqual(res_g2_missing["platform_id"], "g2")
            self.assertEqual(res_g2_missing["status"], ConnectorStatus.NOT_CONFIGURED.value)
            self.assertTrue(res_g2_missing["csv_fallback_recommended"])
            self.assertEqual(g2_calls, 0)

        with patch.dict(os.environ, {"G2_API_TOKEN": "g2_secret"}, clear=False):
            res_g2 = self.manager.fetch_and_normalize(
                "https://www.g2.com/products/slack/reviews",
                client=_mock_client(g2_handler),
            )
            self.assertFalse(res_g2["success"])
            self.assertEqual(res_g2["platform_id"], "g2")
            self.assertEqual(res_g2["status"], ConnectorStatus.ACCESS_RESTRICTED.value)
            self.assertTrue(res_g2["csv_fallback_recommended"])
            self.assertEqual(g2_calls, 0)

        # 14. WordPress.org Plugins (official unauthenticated API)
        wp_payload = {
            "name": "Akismet Anti-spam",
            "sections": {
                "reviews": "<div class='review'><h4 class='review-title'>Stops spam</h4><div class='review-body'>Catches comment spam reliably on my blog.</div></div>"
            },
        }
        res_wp = self.manager.fetch_and_normalize(
            "https://wordpress.org/plugins/akismet/",
            client=_mock_client(lambda req: httpx.Response(200, json=wp_payload)),
        )
        self.assertTrue(res_wp["success"])
        self.assertEqual(res_wp["platform_id"], "wordpress")
        self.assertEqual(res_wp["access_mode"], "official_api")
        self.assertIsNone(res_wp["reviews"][0]["rating"])

        # 15. Trustpilot Safe-Mode (public HTML disabled; missing key -> NOT_CONFIGURED + CSV fallback)
        tp_calls = 0

        def tp_handler(req: httpx.Request) -> httpx.Response:
            nonlocal tp_calls
            tp_calls += 1
            return httpx.Response(200, text="<html></html>")

        with patch.dict(os.environ, {"TRUSTPILOT_API_KEY": ""}, clear=False):
            res_tp = self.manager.fetch_and_normalize(
                "https://www.trustpilot.com/review/example.com",
                max_pages=2,
                client=_mock_client(tp_handler),
            )
            self.assertFalse(res_tp["success"])
            self.assertEqual(res_tp["platform_id"], "trustpilot")
            self.assertEqual(res_tp["status"], ConnectorStatus.NOT_CONFIGURED.value)
            self.assertTrue(res_tp["csv_fallback_recommended"])
            self.assertEqual(tp_calls, 0)
            self.assertEqual(res_tp["reviews"], [])

        # 16. Yelp (with YELP_API_KEY set)
        with patch.dict(os.environ, {"YELP_API_KEY": "yelp_super_secret_token_999"}):
            res_yelp = self.manager.fetch_and_normalize(
                "https://www.yelp.com/biz/north-india-restaurant-san-francisco",
                client=_mock_client(
                    lambda req: httpx.Response(
                        200,
                        json={
                            "reviews": [
                                {
                                    "id": "y1",
                                    "rating": 5,
                                    "text": "Great garlic naan and attentive service.",
                                    "time_created": "2025-11-01 18:00:00",
                                    "user": {"id": "u1", "name": "Lee"},
                                }
                            ]
                        },
                    )
                ),
            )
            self.assertTrue(res_yelp["success"])
            self.assertEqual(res_yelp["platform_id"], "yelp")
            self.assertEqual(res_yelp["access_mode"], "official_api")
            self.assertEqual(res_yelp["reviews"][0]["reviewer_id"], "u1")

        # 17. Google Maps / Places (with GOOGLE_PLACES_API_KEY set)
        with patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": "gplaces_secret_key_777"}):
            def gm_handler(req: httpx.Request) -> httpx.Response:
                if "searchText" in str(req.url):
                    return httpx.Response(
                        200,
                        json={"places": [{"id": "ChIJ_TEST_1", "displayName": {"text": "Test Cafe"}}]},
                    )
                return httpx.Response(
                    200,
                    json={
                        "id": "ChIJ_TEST_1",
                        "displayName": {"text": "Test Cafe"},
                        "reviews": [
                            {
                                "name": "places/ChIJ_TEST_1/reviews/rev1",
                                "rating": 5,
                                "text": {"text": "Quiet seating and strong espresso."},
                                "publishTime": "2025-11-03T09:30:00Z",
                                "authorAttribution": {"displayName": "Maya"},
                            }
                        ],
                    },
                )

            res_gm = self.manager.fetch_and_normalize(
                "https://www.google.com/maps/place/Test+Cafe",
                client=_mock_client(gm_handler),
            )
            self.assertTrue(res_gm["success"])
            self.assertEqual(res_gm["platform_id"], "google_maps")
            self.assertEqual(res_gm["access_mode"], "official_api")
            self.assertEqual(len(res_gm["reviews"]), 1)

    def test_07_error_statuses_partial_empty_captcha_rate_limit_timeout_and_retry(self):
        # Empty / unavailable reviews -> PARTIAL_SUCCESS, 0 reviews, CSV fallback recommended
        empty_target_html = '<html><body><h1 data-test="product-title">No Reviews Cardigan</h1></body></html>'
        res_empty = self.manager.fetch_and_normalize(
            "https://www.target.com/p/test-item/-/A-1014232652",
            client=_mock_client(lambda req: httpx.Response(200, text=empty_target_html)),
        )
        self.assertTrue(res_empty["success"])
        self.assertEqual(res_empty["status"], ConnectorStatus.PARTIAL_SUCCESS.value)
        self.assertEqual(res_empty["reviews"], [])
        self.assertEqual(res_empty["ml_records"], [])
        self.assertTrue(res_empty["csv_fallback_recommended"])

        # CAPTCHA page -> CAPTCHA_REQUIRED (never retried)
        captcha_calls = 0

        def captcha_handler(req: httpx.Request) -> httpx.Response:
            nonlocal captcha_calls
            captcha_calls += 1
            return httpx.Response(200, text="<html><title>Robot Check</title><form action='/errors/validateCaptcha'></form></html>")

        res_cap = self.manager.fetch_and_normalize(
            "https://www.amazon.com/dp/B0BTEST123",
            client=_mock_client(captcha_handler),
        )
        self.assertFalse(res_cap["success"])
        self.assertEqual(res_cap["status"], ConnectorStatus.CAPTCHA_REQUIRED.value)
        self.assertEqual(captcha_calls, 1)

        # HTTP 429 rate limit -> RATE_LIMITED (never retried)
        rate_calls = 0

        def rate_handler(req: httpx.Request) -> httpx.Response:
            nonlocal rate_calls
            rate_calls += 1
            return httpx.Response(429, text="Too Many Requests")

        with patch.dict(os.environ, {"YELP_API_KEY": "secret_yelp_do_not_leak_999"}):
            res_rate = self.manager.fetch_and_normalize(
                "https://www.yelp.com/biz/north-india-restaurant",
                client=_mock_client(rate_handler),
            )
            self.assertFalse(res_rate["success"])
            self.assertEqual(res_rate["status"], ConnectorStatus.RATE_LIMITED.value)
            self.assertEqual(rate_calls, 1)
            self.assertNotIn("secret_yelp_do_not_leak_999", json.dumps(res_rate))

        # HTTP 401 auth failure -> AUTHENTICATION_FAILED (never retried)
        with patch.dict(os.environ, {"YELP_API_KEY": "secret_yelp_auth_bad"}):
            res_auth = self.manager.fetch_and_normalize(
                "https://www.yelp.com/biz/north-india-restaurant",
                client=_mock_client(lambda req: httpx.Response(401, text="Unauthorized")),
            )
            self.assertFalse(res_auth["success"])
            self.assertEqual(res_auth["status"], ConnectorStatus.AUTHENTICATION_FAILED.value)
            self.assertNotIn("secret_yelp_auth_bad", json.dumps(res_auth))

        # Network timeout retries once and maps to NETWORK_TIMEOUT
        timeout_calls = 0

        def timeout_handler(req: httpx.Request) -> httpx.Response:
            nonlocal timeout_calls
            timeout_calls += 1
            raise httpx.ReadTimeout("timed out", request=req)

        res_to = self.manager.fetch_and_normalize(
            "https://www.target.com/p/test-item/-/A-1014232652",
            client=_mock_client(timeout_handler),
        )
        self.assertFalse(res_to["success"])
        self.assertEqual(res_to["status"], ConnectorStatus.NETWORK_TIMEOUT.value)
        self.assertEqual(timeout_calls, 2)  # initial attempt + 1 transient retry

        # Transient ConnectError recovers on retry
        flaky_calls = 0
        target_ok_html = """
        <html><body>
          <h1 data-test="product-title">Flaky Recovery Sweater</h1>
          <div data-test="review-card">
            <div data-test="review-card--text">Recovered nicely on retry attempt.</div>
            <span data-test="ratings" content="4">4</span>
          </div>
        </body></html>
        """

        def flaky_handler(req: httpx.Request) -> httpx.Response:
            nonlocal flaky_calls
            flaky_calls += 1
            if flaky_calls == 1:
                raise httpx.ConnectError("temporary glitch", request=req)
            return httpx.Response(200, text=target_ok_html)

        res_rec = self.manager.fetch_and_normalize(
            "https://www.target.com/p/test-item/-/A-1014232652",
            client=_mock_client(flaky_handler),
        )
        self.assertTrue(res_rec["success"])
        self.assertEqual(flaky_calls, 2)
        self.assertEqual(len(res_rec["reviews"]), 1)

    def test_08_manager_deduplication_partial_results_and_ml_fields(self):
        # Simulate Apple RSS page 1 & page 2 returning one duplicate review ID plus partial marker
        ios_conn = self.registry.get_connector("apple_app_store")
        with patch.object(
            ios_conn,
            "fetch_via_official_api",
            return_value={
                "platform": "apple_app_store",
                "partial": True,
                "limitations": "Page 3 timed out after collecting pages 1-2.",
                "product": {"product_id": "123456789", "title": "Example App", "url": "https://apps.apple.com/us/app/x/id123456789"},
                "reviews": [
                    {
                        "review_id": "ios_dup_1",
                        "review_title": "Fast sync",
                        "review_text": "Works seamlessly across phone and tablet.",
                        "rating": 5,
                        "reviewer_name": "Alex",
                        "reviewer_id": None,
                        "review_date": "2025-11-01",
                    },
                    {
                        "review_id": "ios_dup_1",
                        "review_title": "Fast sync",
                        "review_text": "Works seamlessly across phone and tablet.",
                        "rating": 5,
                        "reviewer_name": "Alex",
                        "reviewer_id": None,
                        "review_date": "2025-11-01",
                    },
                ],
            },
        ):
            res = self.manager.fetch_and_normalize(
                "https://apps.apple.com/us/app/x/id123456789",
                max_pages=3,
            )
            self.assertTrue(res["success"])
            self.assertEqual(res["status"], ConnectorStatus.PARTIAL_SUCCESS.value)
            self.assertTrue(res["csv_fallback_recommended"])
            self.assertEqual(res["extraction_stats"]["raw_retrieved_count"], 2)
            self.assertEqual(res["extraction_stats"]["normalized_count"], 1)
            self.assertEqual(res["extraction_stats"]["duplicates_removed"], 1)
            self.assertEqual(res["reviews"][0]["review_id"], "ios_dup_1")
            self.assertIsNone(res["reviews"][0]["reviewer_id"])
            self.assertEqual(res["ml_records"][0]["product_id"], "123456789")
            self.assertIn("Page 3 timed out", " | ".join(res["extraction_stats"]["limitations"]))


if __name__ == "__main__":
    unittest.main()
