import io
import json
import os
import tempfile
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import app.database as db_module
from app.extractors import (
    InvalidProductUrlError,
    PlatformAccessRestrictedError,
    PlatformRequestError,
    PlatformReviewsUnavailableError,
    UnsupportedPlatformError,
    detect_platform_extractor,
    extract_product_reviews_from_url,
)
from app.extractors.amazon import AmazonReviewExtractor
from app.extractors.ebay import EbayReviewExtractor
from app.extractors.flipkart import FlipkartReviewExtractor
from app.extractors.target_bestbuy import BestBuyReviewExtractor, TargetReviewExtractor
from app.extractors.walmart import WalmartReviewExtractor
from app.main import app


FLIPKART_HTML = """
<!doctype html>
<html>
<head><title>SuperSound Wireless Earbuds - Flipkart.com</title></head>
<body>
  <span class="VU-ZEz">SuperSound Wireless Earbuds ANC</span>
  <div class="cPHDOP">
    <div class="col EPCmJX">
      <div class="XQDdHH">5</div>
      <p class="z9E0IG">BEST EARBUDS EVER MUST BUY NOW!!!</p>
      <div class="ZmyHeo"><div>Amazing 1000% best product ever!! Buy immediately five stars!!</div></div>
      <p class="_2sc7ZR _2V5EHH">PromoUser</p>
      <p class="_2sc7ZR">12 Nov, 2025</p>
      <span>Certified Buyer</span>
    </div>
    <div class="col EPCmJX">
      <div class="XQDdHH">4</div>
      <p class="z9E0IG">Decent battery, average mic outdoors</p>
      <div class="ZmyHeo"><div>Used for two weeks during metro commute. Battery lasts around 6 hours per charge, case feels lightweight plastic, call clarity is okay indoors but picks up wind noise outside.</div></div>
      <p class="_2sc7ZR _2V5EHH">Priya S.</p>
      <p class="_2sc7ZR">03 Oct, 2025</p>
      <span>Certified Buyer</span>
    </div>
  </div>
</body>
</html>
"""

EBAY_HTML = """
<!doctype html>
<html>
<head><title>Mechanical Gaming Keyboard | eBay</title></head>
<body>
  <h1 class="x-item-title__mainTitle">Mechanical Tactile Keyboard 75%</h1>
  <div class="ebay-review-section">
    <span class="ebay-star-rating"><span class="clipped">5.0 out of 5 stars</span></span>
    <h3 class="review-item-title">PERFECT MIRACLE KEYBOARD!!</h3>
    <p class="review-item-content">Unbelievable quality buy right now 5 stars perfection!!</p>
    <span class="review-item-author">fastbuyer99</span>
    <span class="review-item-date">November 14, 2025</span>
  </div>
  <div class="ebay-review-section">
    <span class="ebay-star-rating"><span class="clipped">3.0 out of 5 stars</span></span>
    <h3 class="review-item-title">Good switches, hollow spacebar</h3>
    <p class="review-item-content">The tactile switches feel consistent for coding, though the spacebar stabilizer rattles slightly out of the box and needed lube.</p>
    <span class="review-item-author">dev_reviewer</span>
    <span class="review-item-date">October 22, 2025</span>
  </div>
</body>
</html>
"""

WALMART_NEXT_DATA = {
    "props": {
        "pageProps": {
            "initialData": {
                "data": {
                    "reviews": {
                        "customerReviews": [
                            {
                                "reviewId": "wm1",
                                "reviewTitle": "BEST COFFEE MAKER EVER!!!",
                                "reviewText": "Greatest machine in the world!! Buy now five stars!!",
                                "rating": 5,
                                "reviewSubmissionTime": "2025-11-01T10:00:00Z",
                                "userNickname": "CoffeeFan",
                                "badges": [{"id": "VerifiedPurchaser"}],
                            },
                            {
                                "reviewId": "wm2",
                                "reviewTitle": "Brews hot, carafe drips slightly",
                                "reviewText": "Makes a 10-cup pot in roughly eight minutes. Temperature holds steady on the warming plate, though pouring quickly causes a small drip from the spout.",
                                "rating": 4,
                                "reviewSubmissionTime": "2025-10-12T08:30:00Z",
                                "userNickname": "MorningBrew",
                                "badges": [],
                            },
                        ]
                    }
                }
            }
        }
    }
}

WALMART_HTML = f"""
<!doctype html>
<html>
<head><title>Drip Coffee Maker - Walmart.com</title></head>
<body>
  <h1 itemprop="name">Programmable 12-Cup Drip Coffee Maker</h1>
  <script id="__NEXT_DATA__" type="application/json">{json.dumps(WALMART_NEXT_DATA)}</script>
</body>
</html>
"""

TARGET_JSONLD = {
    "@context": "https://schema.org",
    "@type": "Product",
    "name": "Ceramic Table Lamp",
    "review": [
        {
            "@type": "Review",
            "name": "Warm glow and sturdy base",
            "reviewBody": "The ceramic base is heavier than expected and the linen shade diffuses light nicely on a bedside table.",
            "reviewRating": {"@type": "Rating", "ratingValue": 5},
            "author": {"@type": "Person", "name": "Claire"},
            "datePublished": "2025-09-19",
        }
    ],
}

TARGET_HTML = f"""
<!doctype html>
<html>
<head><title>Ceramic Table Lamp : Target</title></head>
<body>
  <h1 data-test="product-title">Ceramic Table Lamp</h1>
  <script type="application/ld+json">{json.dumps(TARGET_JSONLD)}</script>
</body>
</html>
"""

BESTBUY_HTML = """
<!doctype html>
<html>
<head><title>4K Monitor 27-inch - Best Buy</title></head>
<body>
  <div class="sku-title"><h1>UltraSharp 27-inch 4K IPS Monitor</h1></div>
  <ul>
    <li class="review-item">
      <h4 class="review-title">Sharp text for programming</h4>
      <p class="ugc-review-body">Color accuracy out of the box is very good for photo work and USB-C power delivery charges my laptop cleanly.</p>
      <div class="c-ratings-reviews"><span class="visually-hidden">Rated 5 out of 5 stars</span></div>
      <time class="submission-date" datetime="2025-11-05">Nov 5, 2025</time>
      <span class="ugc-author">Marcus T.</span>
    </li>
  </ul>
</body>
</html>
"""


def _mock_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def test_platform_detection_and_routing():
    assert isinstance(detect_platform_extractor("https://www.amazon.com/dp/B08N5WRWNW"), AmazonReviewExtractor)
    assert isinstance(detect_platform_extractor("https://www.amazon.in/gp/product/B09XS7JWHH"), AmazonReviewExtractor)
    assert isinstance(detect_platform_extractor("https://www.flipkart.com/item/p/itm1234567890"), FlipkartReviewExtractor)
    assert isinstance(detect_platform_extractor("https://www.ebay.co.uk/itm/123456789012"), EbayReviewExtractor)
    assert isinstance(detect_platform_extractor("https://www.walmart.com/ip/coffee-maker/987654321"), WalmartReviewExtractor)
    assert isinstance(detect_platform_extractor("https://www.target.com/p/lamp/-/A-87654321"), TargetReviewExtractor)
    assert isinstance(detect_platform_extractor("https://www.bestbuy.com/site/monitor/6543210.p"), BestBuyReviewExtractor)

    try:
        detect_platform_extractor("https://unsupported-shop.example/product/123456789")
        assert False, "Expected UnsupportedPlatformError"
    except UnsupportedPlatformError as exc:
        assert "unsupported-shop.example" in exc.message
        assert "Amazon" in exc.message and "Flipkart" in exc.message

    try:
        detect_platform_extractor("not-a-valid-url")
        assert False, "Expected InvalidProductUrlError"
    except InvalidProductUrlError:
        pass


def test_platform_specific_extractors():
    with patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False):
        fk_data = extract_product_reviews_from_url(
            "https://www.flipkart.com/supersound-earbuds/p/itm9988776655",
            client=_mock_client(lambda req: httpx.Response(200, text=FLIPKART_HTML)),
        )
    assert fk_data["platform"] == "flipkart"
    assert fk_data["platform_name"] == "Flipkart"
    assert len(fk_data["reviews"]) == 2
    assert fk_data["reviews"][0]["verified_purchase"] is True
    assert fk_data["reviews"][1]["review_date"] == "2025-10-03"

    ebay_data = extract_product_reviews_from_url(
        "https://www.ebay.com/itm/123456789012",
        client=_mock_client(lambda req: httpx.Response(200, text=EBAY_HTML)),
    )
    assert ebay_data["platform"] == "ebay"
    assert len(ebay_data["reviews"]) == 2
    assert ebay_data["reviews"][1]["rating"] == 3.0

    wm_data = extract_product_reviews_from_url(
        "https://www.walmart.com/ip/coffee-maker/987654321",
        client=_mock_client(lambda req: httpx.Response(200, text=WALMART_HTML)),
    )
    assert wm_data["platform"] == "walmart"
    assert len(wm_data["reviews"]) == 2
    assert wm_data["reviews"][0]["verified_purchase"] is True

    tgt_data = extract_product_reviews_from_url(
        "https://www.target.com/p/ceramic-lamp/-/A-87654321",
        client=_mock_client(lambda req: httpx.Response(200, text=TARGET_HTML)),
    )
    assert tgt_data["platform"] == "target"
    assert len(tgt_data["reviews"]) == 1

    bb_data = extract_product_reviews_from_url(
        "https://www.bestbuy.com/site/monitor/6543210.p",
        client=_mock_client(lambda req: httpx.Response(200, text=BESTBUY_HTML)),
    )
    assert bb_data["platform"] == "bestbuy"
    assert len(bb_data["reviews"]) == 1


def test_access_and_error_guards():
    # Bot block on Walmart ("Robot or human?")
    try:
        extract_product_reviews_from_url(
            "https://www.walmart.com/ip/coffee-maker/987654321",
            client=_mock_client(lambda req: httpx.Response(200, text="<html><body>Robot or human?</body></html>")),
        )
        assert False, "Expected PlatformAccessRestrictedError"
    except PlatformAccessRestrictedError:
        pass

    # HTTP 403 on Flipkart
    try:
        extract_product_reviews_from_url(
            "https://www.flipkart.com/item/p/itm9988776655",
            client=_mock_client(lambda req: httpx.Response(403, text="Forbidden")),
        )
        assert False, "Expected PlatformAccessRestrictedError"
    except PlatformAccessRestrictedError:
        pass

    # Unavailable / 0 reviews on eBay
    try:
        extract_product_reviews_from_url(
            "https://www.ebay.com/itm/123456789012",
            client=_mock_client(lambda req: httpx.Response(200, text="<html><body><h1>Item</h1></body></html>")),
        )
        assert False, "Expected PlatformReviewsUnavailableError"
    except PlatformReviewsUnavailableError:
        pass

    # Timeout on Best Buy
    def _timeout(req):
        raise httpx.ReadTimeout("timeout", request=req)

    try:
        extract_product_reviews_from_url(
            "https://www.bestbuy.com/site/monitor/6543210.p",
            client=_mock_client(_timeout),
        )
        assert False, "Expected PlatformRequestError"
    except PlatformRequestError as exc:
        assert exc.status_code == 504


def test_multi_platform_api_and_csv_fallback():
    with tempfile.TemporaryDirectory() as tmpdir:
        temp_db = os.path.join(tmpdir, "test_multi.db")
        orig_db = db_module.DB_PATH
        db_module.DB_PATH = temp_db
        db_module.init_db()

        try:
            client = TestClient(app)

            # 1. Unsupported platform returns 400 with csv_fallback_available
            r_unsup = client.post("/api/predict/product-url", json={"url": "https://unsupported-shop.example/product/12345"})
            assert r_unsup.status_code == 400
            unsup_body = r_unsup.json()
            assert unsup_body["error_code"] == "unsupported_platform"
            assert unsup_body["csv_fallback_available"] is True
            assert "Flipkart" in unsup_body["detail"]

            # 2. Flipkart URL end-to-end through XGBoost + RoBERTa
            with patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False):
                with patch("app.extractors.flipkart.httpx.Client", return_value=_mock_client(lambda req: httpx.Response(200, text=FLIPKART_HTML))):
                    r_fk = client.post(
                        "/api/predict/product-url",
                        json={"url": "https://www.flipkart.com/supersound-earbuds/p/itm9988776655"},
                    )
            assert r_fk.status_code == 200, r_fk.text
            fk_res = r_fk.json()
            assert fk_res["platform"] == "flipkart"
            assert fk_res["platform_name"] == "Flipkart"
            assert fk_res["analyzed_count"] == 2
            assert fk_res["fake_count"] + fk_res["genuine_count"] == 2
            assert len(fk_res["results"]) == 2
            assert all(row["prediction"] in ("Potentially Fake", "Potentially Genuine") for row in fk_res["results"])

            # 3. Walmart URL end-to-end through XGBoost + RoBERTa
            with patch("app.extractors.walmart.httpx.Client", return_value=_mock_client(lambda req: httpx.Response(200, text=WALMART_HTML))):
                r_wm = client.post(
                    "/api/predict/product-url",
                    json={"url": "https://www.walmart.com/ip/coffee-maker/987654321"},
                )
            assert r_wm.status_code == 200, r_wm.text
            wm_res = r_wm.json()
            assert wm_res["platform"] == "walmart"
            assert wm_res["analyzed_count"] == 2

            # 4. Access-restricted eBay page surfaces 403 with csv_fallback_available
            with patch(
                "app.extractors.ebay.httpx.Client",
                return_value=_mock_client(lambda req: httpx.Response(200, text="<html><body>Pardon Our Interruption</body></html>")),
            ):
                r_blocked = client.post("/api/predict/product-url", json={"url": "https://www.ebay.com/itm/123456789012"})
            assert r_blocked.status_code == 403
            assert r_blocked.json()["error_code"] == "access_restricted"
            assert r_blocked.json()["csv_fallback_available"] is True

            # 5. CSV Fallback via /api/predict/bulk works seamlessly
            csv_data = (
                "review_title,review_text,rating,product_id\n"
                '"AMAZING MUST BUY!!","Best product ever 1000% buy now!!",5,"WALMART_987"\n'
                '"Solid build quality","Used it for two weeks on my desk. Sturdy hinge and matte finish.",4,"WALMART_987"\n'
            )
            r_csv = client.post(
                "/api/predict/bulk",
                files={"file": ("fallback_reviews.csv", io.BytesIO(csv_data.encode("utf-8")), "text/csv")},
            )
            assert r_csv.status_code == 200
            csv_res = r_csv.json()
            assert csv_res["analyzed_count"] == 2
            assert csv_res["fake_count"] + csv_res["genuine_count"] == 2

            # 6. UI contains multi-platform dashboard & CSV fallback elements
            r_ui = client.get("/")
            assert r_ui.status_code == 200
            html = r_ui.text
            for expected in (
                "Multi-Platform Product Review Analysis",
                "amazonProductUrlInput",
                "Fetch Reviews",
                "urlCsvFallbackCard",
                "urlFallbackCsvInput",
                "Flipkart",
                "eBay",
                "Walmart",
                "Target",
                "Best Buy",
                "pane-single-review",
                "pane-bulk-review",
            ):
                assert expected in html, f"Missing expected UI element/text: {expected}"
        finally:
            db_module.DB_PATH = orig_db


if __name__ == "__main__":
    test_platform_detection_and_routing()
    print("✓ Platform detection & routing passed.")
    test_platform_specific_extractors()
    print("✓ Platform-specific extractors (Flipkart, eBay, Walmart, Target, Best Buy) passed.")
    test_access_and_error_guards()
    print("✓ Access restriction, unavailable, and timeout guards passed.")
    test_multi_platform_api_and_csv_fallback()
    print("✓ End-to-end /api/predict/product-url, CSV fallback, and UI checks passed.")
    print("\nALL MULTI-PLATFORM PRODUCT REVIEW ANALYSIS TESTS PASSED!")
