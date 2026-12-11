import tempfile
import os
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient

import app.database as db_module
from app.amazon_reviews import (
    AmazonAccessRestrictedError,
    AmazonRequestError,
    AmazonUnavailableError,
    AmazonUrlError,
    fetch_and_extract_amazon_reviews,
    parse_amazon_product_url,
    parse_amazon_reviews_html,
)
from app.main import app


SAMPLE_AMAZON_HTML = """
<!doctype html>
<html>
<head><title>Amazon.com: Wireless Noise Cancelling Headphones</title></head>
<body>
  <span id="productTitle">Wireless Noise Cancelling Headphones Pro</span>
  <div id="cm-cr-dp-review-list">
    <div id="customer_review-R1FAKE0001" data-hook="review" class="a-section review">
      <a class="a-profile" href="/gp/profile/amzn1.account.AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ/ref=cm_cr_dp_d_gw_tr">
        <span class="a-profile-name">Alex Promo</span>
      </a>
      <i data-hook="review-star-rating" class="a-icon a-icon-star a-star-5">
        <span class="a-icon-alt">5.0 out of 5 stars</span>
      </i>
      <a data-hook="review-title" class="review-title">
        <i class="a-icon a-icon-star"><span class="a-icon-alt">5.0 out of 5 stars</span></i>
        <span class="a-letter-space"></span>
        <span>AMAZING PRODUCT MUST BUY NOW!!!</span>
      </a>
      <span data-hook="review-date">Reviewed in the United States on November 10, 2025</span>
      <span data-hook="avp-badge">Verified Purchase</span>
      <span data-hook="review-body">
        <span>This is hands down the greatest product on the planet!! 1000% better than anything else. Buy it immediately five stars!!</span>
      </span>
    </div>
    <div id="customer_review-R2GENUINE02" data-hook="review" class="a-section review">
      <a class="a-profile" href="/gp/profile/amzn1.account.AGTESTGENUINE9999999999999">
        <span class="a-profile-name">Jordan M.</span>
      </a>
      <i data-hook="review-star-rating" class="a-icon a-icon-star a-star-4">
        <span class="a-icon-alt">4.0 out of 5 stars</span>
      </i>
      <a data-hook="review-title" class="review-title">
        <span>Solid battery life, slightly stiff headband</span>
      </a>
      <span data-hook="review-date">Reviewed in the United States on October 18, 2025</span>
      <span data-hook="review-body">
        <span>I tested these headphones on my daily train commute for three weeks. Battery averages 26 hours with ANC enabled. The clamping force feels tight at first, and the included carrying pouch is thin, though audio clarity is balanced.</span>
      </span>
    </div>
  </div>
</body>
</html>
"""

EMPTY_PRODUCT_HTML = """
<!doctype html>
<html>
<head><title>Amazon.com: New Widget</title></head>
<body>
  <span id="productTitle">Brand New Unreviewed Widget</span>
  <span data-hook="total-review-count">0 global ratings</span>
  <p>There are 0 reviews for this product.</p>
</body>
</html>
"""

CAPTCHA_HTML = """
<!doctype html>
<html>
<head><title>Robot Check</title></head>
<body>
  <h4>Type the characters you see in this image:</h4>
  <form action="/errors/validateCaptcha"></form>
</body>
</html>
"""


def _mock_client(handler):
    transport = httpx.MockTransport(handler)
    return httpx.Client(transport=transport, follow_redirects=True)


def test_url_parsing_and_validation():
    info = parse_amazon_product_url("https://www.amazon.com/Wireless-Headphones/dp/B08N5WRWNW/ref=sr_1_1")
    assert info["asin"] == "B08N5WRWNW"
    assert info["domain"] == "amazon.com"

    info_in = parse_amazon_product_url("https://www.amazon.in/gp/product/B09XS7JWHH?th=1")
    assert info_in["asin"] == "B09XS7JWHH"
    assert info_in["domain"] == "amazon.in"

    info_rev = parse_amazon_product_url("https://www.amazon.co.uk/product-reviews/B07FZ8S74R")
    assert info_rev["asin"] == "B07FZ8S74R"
    assert info_rev["is_reviews_page"] == "true"

    for bad_url in [
        "",
        "not a url",
        "ftp://www.amazon.com/dp/B08N5WRWNW",
        "https://example.com/dp/B08N5WRWNW",
        "https://www.amazon.com/s?k=headphones",
        "http://127.0.0.1:8000/dp/B08N5WRWNW",
    ]:
        try:
            parse_amazon_product_url(bad_url)
            assert False, f"Expected AmazonUrlError for {bad_url!r}"
        except AmazonUrlError:
            pass


def test_html_extraction():
    parsed = parse_amazon_reviews_html(SAMPLE_AMAZON_HTML, asin="B08N5WRWNW")
    assert parsed["product_title"] == "Wireless Noise Cancelling Headphones Pro"
    reviews = parsed["reviews"]
    assert len(reviews) == 2

    r1, r2 = reviews
    assert r1["review_id"] == "R1FAKE0001"
    assert r1["review_title"] == "AMAZING PRODUCT MUST BUY NOW!!!"
    assert r1["rating"] == 5.0
    assert r1["review_date"] == "2025-11-10"
    assert r1["reviewer_id"] == "AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ" or r1["reviewer_id"].startswith("amzn1.account.")
    assert r1["verified_purchase"] is True
    assert r1["product_id"] == "B08N5WRWNW"

    assert r2["review_title"] == "Solid battery life, slightly stiff headband"
    assert r2["rating"] == 4.0
    assert r2["review_date"] == "2025-10-18"
    assert r2["verified_purchase"] is False


def test_fetch_error_conditions():
    # 1. CAPTCHA / Robot Check
    captcha_client = _mock_client(lambda req: httpx.Response(200, text=CAPTCHA_HTML))
    try:
        fetch_and_extract_amazon_reviews("https://www.amazon.com/dp/B08N5WRWNW", client=captcha_client)
        assert False, "Expected AmazonAccessRestrictedError on CAPTCHA"
    except AmazonAccessRestrictedError as exc:
        assert "CAPTCHA" in exc.message or "anti-bot" in exc.message

    # 2. Sign-in redirect
    signin_client = _mock_client(
        lambda req: httpx.Response(
            200,
            text="<form name='signIn'><input id='ap_email'></form>",
            request=httpx.Request("GET", "https://www.amazon.com/ap/signin"),
        )
    )
    try:
        fetch_and_extract_amazon_reviews("https://www.amazon.com/dp/B08N5WRWNW", client=signin_client)
        assert False, "Expected AmazonAccessRestrictedError on sign-in wall"
    except AmazonAccessRestrictedError as exc:
        assert "sign-in" in exc.message.lower()

    # 3. HTTP 503 blocked
    blocked_client = _mock_client(lambda req: httpx.Response(503, text="Service Unavailable"))
    try:
        fetch_and_extract_amazon_reviews("https://www.amazon.com/dp/B08N5WRWNW", client=blocked_client)
        assert False, "Expected AmazonAccessRestrictedError on 503"
    except AmazonAccessRestrictedError:
        pass

    # 4. HTTP 404 product not found
    notfound_client = _mock_client(lambda req: httpx.Response(404, text="Not Found"))
    try:
        fetch_and_extract_amazon_reviews("https://www.amazon.com/dp/B08N5WRWNW", client=notfound_client)
        assert False, "Expected AmazonUnavailableError on 404"
    except AmazonUnavailableError:
        pass

    # 5. Zero reviews on product page
    empty_client = _mock_client(lambda req: httpx.Response(200, text=EMPTY_PRODUCT_HTML))
    try:
        fetch_and_extract_amazon_reviews("https://www.amazon.com/dp/B08N5WRWNW", client=empty_client)
        assert False, "Expected AmazonUnavailableError on 0 reviews"
    except AmazonUnavailableError:
        pass

    # 6. Network timeout
    def raise_timeout(req):
        raise httpx.ReadTimeout("timed out", request=req)

    timeout_client = _mock_client(raise_timeout)
    try:
        fetch_and_extract_amazon_reviews("https://www.amazon.com/dp/B08N5WRWNW", client=timeout_client)
        assert False, "Expected AmazonRequestError on timeout"
    except AmazonRequestError as exc:
        assert exc.status_code == 504


def test_api_endpoint_and_ui_integration():
    with tempfile.TemporaryDirectory() as tmpdir:
        temp_db = os.path.join(tmpdir, "test_reviewshield.db")
        orig_db_path = db_module.DB_PATH
        db_module.DB_PATH = temp_db
        db_module.init_db()

        try:
            client = TestClient(app)

            # Invalid URL -> 400
            r_bad = client.post("/api/predict/amazon-url", json={"url": "https://notamazon.example/item"})
            assert r_bad.status_code == 400
            assert "Amazon" in r_bad.json()["detail"]

            # Mock httpx.Client used inside fetch_and_extract_amazon_reviews for end-to-end API + ML inference test
            mock_http = _mock_client(lambda req: httpx.Response(200, text=SAMPLE_AMAZON_HTML))
            with patch("app.amazon_reviews.httpx.Client", return_value=mock_http):
                r_ok = client.post(
                    "/api/predict/amazon-url",
                    json={"url": "https://www.amazon.com/dp/B08N5WRWNW"},
                )

            assert r_ok.status_code == 200, r_ok.text
            payload = r_ok.json()
            assert payload["product"]["asin"] == "B08N5WRWNW"
            assert payload["product"]["title"] == "Wireless Noise Cancelling Headphones Pro"
            assert payload["total_extracted"] == 2
            assert payload["analyzed_count"] == 2
            assert payload["fake_count"] + payload["genuine_count"] == 2
            assert len(payload["results"]) == 2
            for row in payload["results"]:
                assert row["prediction"] in ("Potentially Fake", "Potentially Genuine")
                assert row["prediction_id"].startswith("PRED_")
                assert abs(row["fake_prob"] + row["genuine_prob"] - 1.0) < 1e-3

            # Verify CAPTCHA surfaces as 403 via API
            mock_captcha = _mock_client(lambda req: httpx.Response(200, text=CAPTCHA_HTML))
            with patch("app.amazon_reviews.httpx.Client", return_value=mock_captcha):
                r_cap = client.post(
                    "/api/predict/amazon-url",
                    json={"url": "https://www.amazon.com/dp/B08N5WRWNW"},
                )
            assert r_cap.status_code == 403
            assert "anti-bot" in r_cap.json()["detail"] or "CAPTCHA" in r_cap.json()["detail"]

            # Verify UI elements & existing routes untouched
            r_home = client.get("/")
            assert r_home.status_code == 200
            html = r_home.text
            assert "amazonProductUrlInput" in html
            assert "Fetch Reviews" in html
            assert "pane-product-url" in html
            assert "pane-single-review" in html
            assert "pane-bulk-review" in html
            assert "pane-history" in html

            r_health = client.get("/api/health")
            assert r_health.status_code == 200
            assert r_health.json()["status"] == "ok"
        finally:
            db_module.DB_PATH = orig_db_path


if __name__ == "__main__":
    test_url_parsing_and_validation()
    print("✓ URL parsing & validation passed.")
    test_html_extraction()
    print("✓ Amazon HTML review extraction passed.")
    test_fetch_error_conditions()
    print("✓ Access restriction, unavailable, and network error handling passed.")
    test_api_endpoint_and_ui_integration()
    print("✓ End-to-end /api/predict/amazon-url + ML inference + UI checks passed.")
    print("\nALL AMAZON PRODUCT URL ANALYSIS TESTS PASSED!")

def test_amazon_restricted_reviews_preserve_product_metadata():
    with tempfile.TemporaryDirectory() as tmpdir:
        temp_db = os.path.join(tmpdir, "test_amazon_metadata.db")
        orig_db_path = db_module.DB_PATH
        db_module.DB_PATH = temp_db
        db_module.init_db()

        requested_paths = []

        def amazon_handler(request):
            requested_paths.append(request.url.path)

            if "/dp/B08N5WRWNW" in request.url.path:
                product_html = """
                <!doctype html>
                <html>
                <head><title>Amazon.com: Test Widget</title></head>
                <body>
                    <span id="productTitle">Metadata Preservation Test Widget</span>
                </body>
                </html>
                """
                return httpx.Response(
                    200, text=product_html, request=request
                )

            if "/product-reviews/" in request.url.path:
                return httpx.Response(
                    302,
                    headers={
                        "Location": "https://www.amazon.com/ap/signin"
                    },
                    request=request,
                )

            if "/ap/signin" in request.url.path:
                return httpx.Response(
                    200,
                    text="<html><title>Amazon Sign In</title></html>",
                    request=request,
                )

            return httpx.Response(404, request=request)

        try:
            client = TestClient(app)
            mock_http = _mock_client(amazon_handler)

            with (
                patch(
                    "app.amazon_reviews.httpx.Client",
                    return_value=mock_http,
                ),
                patch(
                    "app.main._analyze_extracted_product_reviews"
                ) as mock_analyzer,
            ):
                response = client.post(
                    "/api/predict/product-url",
                    json={
                        "url": "https://www.amazon.com/dp/B08N5WRWNW"
                    },
                )

            assert response.status_code == 403, response.text

            body = response.json()

            assert body["error_code"] == "access_restricted"
            assert body["platform"] == "amazon"
            assert body["csv_fallback_available"] is True

            assert body["product"]["asin"] == "B08N5WRWNW"
            assert (
                body["product"]["title"]
                == "Metadata Preservation Test Widget"
            )
            assert body["product"]["domain"] == "amazon.com"

            assert any(
                "/dp/B08N5WRWNW" in path for path in requested_paths
            )
            assert any(
                "/product-reviews/" in path for path in requested_paths
            )
            assert any(
                "/ap/signin" in path for path in requested_paths
            )

            mock_analyzer.assert_not_called()

        finally:
            db_module.DB_PATH = orig_db_path
