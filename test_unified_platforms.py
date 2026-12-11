import io
import json
import os
import tempfile
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import app.database as db_module
from app.extractors import (
    ApiCredentialMissingError,
    ApiQuotaExceededError,
    InvalidIdentifierError,
    InvalidProductUrlError,
    PlatformAccessRestrictedError,
    PlatformRateLimitError,
    PlatformReviewsUnavailableError,
    PlatformTimeoutError,
    SUPPORTED_PLATFORMS,
    UnsafeRedirectError,
    UnsupportedPlatformError,
    detect_platform_extractor,
    extract_product_reviews_from_url,
)
from app.extractors.app_stores import (
    AppleAppStoreReviewExtractor,
    GooglePlayReviewExtractor,
    SteamReviewExtractor,
    WordPressPluginReviewExtractor,
)
from app.extractors.business_software import (
    G2ReviewExtractor,
    GooglePlacesReviewExtractor,
    TrustpilotReviewExtractor,
    YelpReviewExtractor,
)
from app.extractors.shopping_more import (
    AliExpressReviewExtractor,
    EtsyReviewExtractor,
    NeweggReviewExtractor,
)
from app.extractors.target_bestbuy import TargetReviewExtractor
from app.main import app


def _mock_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def test_flipkart_short_url_redirect_and_unrelated_domain_rejection():
    flipkart_target_html = """
    <html><head><title>Phone - Flipkart</title></head><body>
      <span class="VU-ZEz">Pixel Test Phone</span>
      <div class="cPHDOP"><div class="col EPCmJX">
        <div class="XQDdHH">4</div>
        <p class="z9E0IG">Great camera and display</p>
        <div class="ZmyHeo"><div>Used it for a month, battery easily lasts a full day.</div></div>
        <p class="_2sc7ZR _2V5EHH">Ananya</p>
        <p class="_2sc7ZR">10 Nov, 2025</p>
      </div></div>
    </body></html>
    """
    call_urls = []

    def handler(req: httpx.Request) -> httpx.Response:
        call_urls.append(str(req.url))
        if "dl.flipkart.com/s/" in str(req.url):
            return httpx.Response(
                302,
                headers={"Location": "https://www.flipkart.com/pixel-test-phone/p/itm1234567890?pid=MOBTEST123"},
            )
        return httpx.Response(200, text=flipkart_target_html)

    with patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False):
        res = extract_product_reviews_from_url(
            "https://dl.flipkart.com/s/tOg9!GNNNN",
            client=_mock_client(handler),
        )
        assert res["platform"] == "flipkart"
        assert res["product"]["product_id"] == "MOBTEST123"
        assert len(res["reviews"]) == 1
        assert res["reviews"][0]["source_platform"] == "flipkart"
        # Reused resolved response without issuing a duplicate request to the resolved product page
        assert len(call_urls) == 2

        # Redirect to unrelated domain must be rejected
        def evil_redirect(req: httpx.Request) -> httpx.Response:
            if "dl.flipkart.com" in str(req.url):
                return httpx.Response(302, headers={"Location": "https://evil-phish.example.com/login"})
            return httpx.Response(200, text="<html></html>")

        try:
            extract_product_reviews_from_url(
                "https://dl.flipkart.com/s/tOg9!GNNNN",
                client=_mock_client(evil_redirect),
            )
            assert False, "Expected UnsafeRedirectError for unrelated redirect domain"
        except UnsafeRedirectError:
            pass


def test_target_url_with_query_and_fragment():
    target_url = "https://www.target.com/p/harry-potter-adult-cardigan/-/A-1014232652?preselect=1012119097#lnk=sametab"
    ext = detect_platform_extractor(target_url)
    assert isinstance(ext, TargetReviewExtractor)
    assert ext.extract_product_id(target_url) == "1014232652"

    seen_request_urls = []
    target_html = """
    <html><body>
      <h1 data-test="product-title">Harry Potter Adult Cardigan</h1>
      <div data-test="review-card">
        <div data-test="review-card--title">Soft knit and accurate sizing</div>
        <div data-test="review-card--text">Purchased the medium size and the embroidery looks great after washing.</div>
        <span data-test="ratings" content="5">5</span>
        <span data-test="review-card--date">November 12, 2025</span>
        <span data-test="review-card--username">Morgan</span>
      </div>
    </body></html>
    """

    def handler(req: httpx.Request) -> httpx.Response:
        seen_request_urls.append(str(req.url))
        return httpx.Response(200, text=target_html)

    res = extract_product_reviews_from_url(target_url, client=_mock_client(handler))
    assert res["platform"] == "target"
    assert res["product"]["product_id"] == "1014232652"
    assert "#" not in seen_request_urls[0]
    assert len(res["reviews"]) == 1
    assert res["reviews"][0]["source_platform"] == "target"


def test_ebay_http_403_preserves_metadata_and_no_predictions():
    ebay_url = "https://www.ebay.com/itm/176070349595"
    with tempfile.TemporaryDirectory() as tmpdir:
        temp_db = os.path.join(tmpdir, "test_ebay.db")
        orig_db = db_module.DB_PATH
        db_module.DB_PATH = temp_db
        db_module.init_db()
        try:
            client = TestClient(app)
            with patch(
                "app.extractors.ebay.httpx.Client",
                return_value=_mock_client(lambda req: httpx.Response(403, text="Forbidden")),
            ):
                resp = client.post("/api/predict/product-url", json={"url": ebay_url})
            assert resp.status_code == 403
            body = resp.json()
            assert body["error_code"] == "access_restricted"
            assert body["csv_fallback_available"] is True
            assert body["product"]["product_id"] == "176070349595"
            assert "results" not in body
        finally:
            db_module.DB_PATH = orig_db


def test_steam_apple_gplay_wordpress_extractors():
    # 1. Steam with cursor pagination + appdetails
    def steam_handler(req: httpx.Request) -> httpx.Response:
        u = str(req.url)
        if "appdetails" in u:
            return httpx.Response(200, json={"730": {"success": True, "data": {"name": "Counter-Strike 2"}}})
        cursor = req.url.params.get("cursor")
        if cursor == "*":
            return httpx.Response(
                200,
                json={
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
                },
            )
        return httpx.Response(
            200,
            json={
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
            },
        )

    steam_res = extract_product_reviews_from_url(
        "https://store.steampowered.com/app/730/CounterStrike_2/",
        client=_mock_client(steam_handler),
    )
    assert isinstance(detect_platform_extractor("https://store.steampowered.com/app/730/"), SteamReviewExtractor)
    assert steam_res["product"]["title"] == "Counter-Strike 2"
    assert len(steam_res["reviews"]) == 2
    assert steam_res["reviews"][0]["helpful_votes"] == 15
    assert steam_res["reviews"][0]["source_platform"] == "steam"

    # 2. Apple App Store RSS pagination + missing optional fields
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

    ios_res = extract_product_reviews_from_url(
        "https://apps.apple.com/us/app/example-notes/id123456789",
        client=_mock_client(apple_handler),
    )
    assert isinstance(detect_platform_extractor("https://apps.apple.com/us/app/x/id123456789"), AppleAppStoreReviewExtractor)
    assert ios_res["product"]["title"] == "Example Notes App"
    assert len(ios_res["reviews"]) == 1
    assert ios_res["reviews"][0]["helpful_votes"] == 4
    assert ios_res["reviews"][0]["review_date"] == "2025-11-01"

    # 3. Google Play Store public HTML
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
    gp_res = extract_product_reviews_from_url(
        "https://play.google.com/store/apps/details?id=com.example.focustimer",
        client=_mock_client(lambda req: httpx.Response(200, text=gp_html)),
    )
    assert isinstance(detect_platform_extractor("https://play.google.com/store/apps/details?id=com.example.focustimer"), GooglePlayReviewExtractor)
    assert gp_res["reviews"][0]["rating"] == 4.0
    assert gp_res["reviews"][0]["helpful_votes"] == 7

    # 4. WordPress.org Plugins official JSON API (with missing rating & date handled cleanly)
    wp_payload = {
        "name": "Akismet Anti-spam",
        "sections": {
            "reviews": "<div class='review'><h4 class='review-title'>Stops spam</h4><div class='review-body'>Catches comment spam reliably on my blog.</div></div>"
        },
    }
    wp_res = extract_product_reviews_from_url(
        "https://wordpress.org/plugins/akismet/",
        client=_mock_client(lambda req: httpx.Response(200, json=wp_payload)),
    )
    assert isinstance(detect_platform_extractor("https://wordpress.org/plugins/akismet/"), WordPressPluginReviewExtractor)
    assert wp_res["reviews"][0]["rating"] is None
    assert wp_res["reviews"][0]["review_date"] == ""


def test_etsy_newegg_aliexpress_trustpilot_g2_yelp_google_places():
    # Etsy via Official Open API v3 with ETSY_API_KEY
    with patch.dict(os.environ, {"ETSY_API_KEY": "test_key:secret"}):
        etsy_res = extract_product_reviews_from_url(
            "https://www.etsy.com/listing/987654321/handmade-mug",
            client=_mock_client(
                lambda req: httpx.Response(
                    200,
                    json={
                        "results": [
                            {"transaction_id": 11, "listing_id": 987654321, "rating": 5, "review": "Beautiful glaze and sturdy handle.", "create_timestamp": 1730500000}
                        ]
                    },
                )
            ),
        )
        assert isinstance(detect_platform_extractor("https://www.etsy.com/listing/987654321/mug"), EtsyReviewExtractor)
        assert len(etsy_res["reviews"]) == 1
        assert etsy_res["reviews"][0]["source_platform"] == "etsy"

    # Newegg & AliExpress public JSON-LD
    newegg_html = """<html><body><h1 class="product-title">NVMe SSD 1TB</h1>
      <div class="comments-cell"><h4 class="comments-title">Fast read speeds</h4>
      <div class="comments-content">Boot times dropped noticeably after cloning OS.</div></div></body></html>"""
    ne_res = extract_product_reviews_from_url(
        "https://www.newegg.com/p/N82E16820147790",
        client=_mock_client(lambda req: httpx.Response(200, text=newegg_html)),
    )
    assert isinstance(detect_platform_extractor("https://www.newegg.com/p/N82E16820147790"), NeweggReviewExtractor)
    assert ne_res["reviews"][0]["rating"] is None  # missing rating not fabricated

    ae_html = """<html><body><h1 data-pl="product-title">USB-C Hub</h1>
      <div class="feedback-item"><p class="buyer-feedback">HDMI 4K output works with MacBook Air.</p></div></body></html>"""
    ae_res = extract_product_reviews_from_url(
        "https://www.aliexpress.com/item/1005001234567890.html",
        client=_mock_client(lambda req: httpx.Response(200, text=ae_html)),
    )
    assert isinstance(detect_platform_extractor("https://www.aliexpress.com/item/1005001234567890.html"), AliExpressReviewExtractor)
    assert len(ae_res["reviews"]) == 1

    # Trustpilot Safe-Mode: public HTML disabled, unverified TRUSTPILOT_API_KEY gated
    assert isinstance(detect_platform_extractor("https://www.trustpilot.com/review/example.com"), TrustpilotReviewExtractor)
    tp_html_calls = 0

    def tp_handler(req: httpx.Request) -> httpx.Response:
        nonlocal tp_html_calls
        tp_html_calls += 1
        return httpx.Response(200, text="<html></html>")

    with patch.dict(os.environ, {"TRUSTPILOT_API_KEY": ""}, clear=False):
        try:
            extract_product_reviews_from_url(
                "https://www.trustpilot.com/review/example.com",
                client=_mock_client(tp_handler),
            )
            assert False, "Expected ApiCredentialMissingError in Trustpilot Safe-Mode"
        except ApiCredentialMissingError as exc:
            assert exc.required_env_var == "TRUSTPILOT_API_KEY"
            assert tp_html_calls == 0

    with patch.dict(os.environ, {"TRUSTPILOT_API_KEY": "unverified_tp_key"}, clear=False):
        try:
            extract_product_reviews_from_url(
                "https://www.trustpilot.com/review/example.com",
                client=_mock_client(tp_handler),
            )
            assert False, "Expected PlatformAccessRestrictedError for unverified Trustpilot ingestion"
        except PlatformAccessRestrictedError as exc:
            assert exc.status_code == 403
            assert tp_html_calls == 0

    # G2 Safe-Mode: public HTML disabled, unverified G2_API_TOKEN gated
    assert isinstance(detect_platform_extractor("https://www.g2.com/products/slack/reviews"), G2ReviewExtractor)
    g2_calls = 0

    def g2_handler(req: httpx.Request) -> httpx.Response:
        nonlocal g2_calls
        g2_calls += 1
        return httpx.Response(200, json={})

    with patch.dict(os.environ, {"G2_API_TOKEN": ""}, clear=False):
        try:
            extract_product_reviews_from_url(
                "https://www.g2.com/products/slack/reviews",
                client=_mock_client(g2_handler),
            )
            assert False, "Expected ApiCredentialMissingError in G2 Safe-Mode"
        except ApiCredentialMissingError as exc:
            assert exc.required_env_var == "G2_API_TOKEN"
            assert g2_calls == 0

    with patch.dict(os.environ, {"G2_API_TOKEN": "g2_secret"}, clear=False):
        try:
            extract_product_reviews_from_url(
                "https://www.g2.com/products/slack/reviews",
                client=_mock_client(g2_handler),
            )
            assert False, "Expected PlatformAccessRestrictedError for unverified G2 ingestion"
        except PlatformAccessRestrictedError as exc:
            assert exc.status_code == 403
            assert g2_calls == 0

    # Yelp missing API credential -> ApiCredentialMissingError; with key -> success; 429 -> ApiQuotaExceededError
    with patch.dict(os.environ, {"YELP_API_KEY": ""}, clear=False):
        try:
            extract_product_reviews_from_url("https://www.yelp.com/biz/north-india-restaurant-san-francisco")
            assert False, "Expected ApiCredentialMissingError"
        except ApiCredentialMissingError as exc:
            assert exc.required_env_var == "YELP_API_KEY"

    with patch.dict(os.environ, {"YELP_API_KEY": "yelp_secret"}):
        yelp_res = extract_product_reviews_from_url(
            "https://www.yelp.com/biz/north-india-restaurant-san-francisco",
            client=_mock_client(
                lambda req: httpx.Response(
                    200,
                    json={"reviews": [{"id": "y1", "rating": 5, "text": "Great garlic naan and attentive service.", "time_created": "2025-11-01 18:00:00", "user": {"id": "u1", "name": "Lee"}}]},
                )
            ),
        )
        assert isinstance(detect_platform_extractor("https://www.yelp.com/biz/test-biz"), YelpReviewExtractor)
        assert len(yelp_res["reviews"]) == 1

        try:
            extract_product_reviews_from_url(
                "https://www.yelp.com/biz/north-india-restaurant-san-francisco",
                client=_mock_client(lambda req: httpx.Response(429, json={"error": {"code": "ACCESS_LIMIT_REACHED"}})),
            )
            assert False, "Expected ApiQuotaExceededError"
        except ApiQuotaExceededError:
            pass

    # Google Places missing key -> ApiCredentialMissingError; with key -> success
    with patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": ""}, clear=False):
        try:
            extract_product_reviews_from_url("https://www.google.com/maps/place/Test+Cafe/?query_place_id=ChIJTestPlace12345")
            assert False, "Expected ApiCredentialMissingError"
        except ApiCredentialMissingError as exc:
            assert exc.required_env_var == "GOOGLE_PLACES_API_KEY"

    with patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": "gplaces_secret"}):
        gp_api_res = extract_product_reviews_from_url(
            "https://www.google.com/maps/place/Test+Cafe/?query_place_id=ChIJTestPlace12345",
            client=_mock_client(
                lambda req: httpx.Response(
                    200,
                    json={
                        "id": "ChIJTestPlace12345",
                        "displayName": {"text": "Test Cafe"},
                        "reviews": [
                            {
                                "name": "places/1/reviews/1",
                                "rating": 4,
                                "text": {"text": "Quiet seating and decent espresso."},
                                "authorAttribution": {"displayName": "Nina"},
                                "publishTime": "2025-11-03T09:00:00Z",
                            }
                        ],
                    },
                )
            ),
        )
        assert isinstance(detect_platform_extractor("https://www.google.com/maps/place/Test+Cafe"), GooglePlacesReviewExtractor)
        assert gp_api_res["product"]["title"] == "Test Cafe"
        assert len(gp_api_res["reviews"]) == 1


def test_error_conditions_and_end_to_end_pipeline():
    # Invalid URL & Unsupported Website & Invalid Identifier
    for bad in ("", "not-a-url", "ftp://amazon.com/dp/B08N5WRWNW"):
        try:
            detect_platform_extractor(bad)
            assert False
        except InvalidProductUrlError:
            pass

    try:
        detect_platform_extractor("https://unknownsite.example/product/123")
        assert False
    except UnsupportedPlatformError:
        pass

    # Google search URL (non-/maps) must NOT match Google Places
    try:
        detect_platform_extractor("https://www.google.com/search?q=headphones")
        assert False
    except UnsupportedPlatformError:
        pass

    try:
        extract_product_reviews_from_url("https://store.steampowered.com/genre/Action/")
        assert False
    except InvalidIdentifierError:
        pass

    # Rate limit 429 & Timeout 504
    try:
        extract_product_reviews_from_url(
            "https://www.newegg.com/p/N82E16820147790",
            client=_mock_client(lambda req: httpx.Response(429, text="Too Many Requests")),
        )
        assert False
    except PlatformRateLimitError as exc:
        assert exc.status_code == 429

    def raise_timeout(req):
        raise httpx.ReadTimeout("timeout", request=req)

    try:
        extract_product_reviews_from_url(
            "https://www.newegg.com/p/N82E16820147790",
            client=_mock_client(raise_timeout),
        )
        assert False
    except PlatformTimeoutError as exc:
        assert exc.status_code == 504

    # Full FastAPI TestClient check with Steam + missing rating review through XGBoost + RoBERTa
    with tempfile.TemporaryDirectory() as tmpdir:
        temp_db = os.path.join(tmpdir, "test_unified.db")
        orig_db = db_module.DB_PATH
        db_module.DB_PATH = temp_db
        db_module.init_db()
        try:
            client = TestClient(app)

            r_plat = client.get("/api/supported-platforms")
            assert r_plat.status_code == 200
            assert len(r_plat.json()["platforms"]) == len(SUPPORTED_PLATFORMS) == 20

            def steam_api(req: httpx.Request) -> httpx.Response:
                if "appdetails" in str(req.url):
                    return httpx.Response(200, json={"730": {"success": True, "data": {"name": "Counter-Strike 2"}}})
                if req.url.params.get("cursor") == "*":
                    return httpx.Response(
                        200,
                        json={
                            "success": 1,
                            "cursor": "*",
                            "reviews": [
                                {"recommendationid": "1", "review": "BEST GAME EVER MUST BUY 1000% AMAZING!!", "voted_up": None, "votes_up": 0, "timestamp_created": 1731000000, "steam_purchase": True, "author": {"steamid": "111"}},
                                {"recommendationid": "2", "review": "Balanced maps and steady frame pacing on 144Hz monitor after recent patch.", "voted_up": True, "votes_up": 12, "timestamp_created": 1731000100, "steam_purchase": True, "author": {"steamid": "222"}},
                            ],
                        },
                    )
                return httpx.Response(200, json={"success": 1, "reviews": []})

            with patch("app.extractors.app_stores.httpx.Client", return_value=_mock_client(steam_api)):
                r_steam = client.post("/api/predict/product-url", json={"url": "https://store.steampowered.com/app/730/CounterStrike_2/"})

            assert r_steam.status_code == 200, r_steam.text
            data = r_steam.json()
            assert data["platform"] == "steam"
            assert data["platform_name"] == "Steam"
            assert data["total_extracted"] == 2
            assert data["analyzed_count"] == 2
            assert data["fake_count"] + data["genuine_count"] == 2
            assert data["results"][0]["source_platform"] == "steam"

            # Verify CSV fallback works on /api/predict/bulk
            csv_data = "review_title,review_text,rating\n\"Great\",\"Works cleanly out of the box.\",5\n"
            r_csv = client.post("/api/predict/bulk", files={"file": ("fb.csv", io.BytesIO(csv_data.encode("utf-8")), "text/csv")})
            assert r_csv.status_code == 200
            assert r_csv.json()["analyzed_count"] == 1
        finally:
            db_module.DB_PATH = orig_db


if __name__ == "__main__":
    test_flipkart_short_url_redirect_and_unrelated_domain_rejection()
    print("✓ Flipkart short URL resolution & unrelated redirect rejection passed.")
    test_target_url_with_query_and_fragment()
    print("✓ Target URL with query & #lnk=sametab fragment passed.")
    test_ebay_http_403_preserves_metadata_and_no_predictions()
    print("✓ eBay HTTP 403 restriction handling passed.")
    test_steam_apple_gplay_wordpress_extractors()
    print("✓ Steam, Apple App Store, Google Play Store, and WordPress.org extractors passed.")
    test_etsy_newegg_aliexpress_trustpilot_g2_yelp_google_places()
    print("✓ Etsy, Newegg, AliExpress, Trustpilot, G2, Yelp, and Google Places extractors passed.")
    test_error_conditions_and_end_to_end_pipeline()
    print("✓ Error conditions, missing optional fields, pagination, and unified pipeline tests passed.")
    print("\nALL 17-PLATFORM UNIFIED REVIEWSHIELD TESTS PASSED!")
