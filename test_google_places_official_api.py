"""
Mocked unit & integration tests for Phase A1, Step 6:
Google Places API (New) official review integration.

All HTTP requests are mocked with httpx.MockTransport; no live Google Places API calls
are made and no real Google Cloud credentials or billing are consumed.
"""

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app import database as db_module
from app.extractors.base import ApiCredentialMissingError, InvalidIdentifierError
from app.extractors.business_software import GOOGLE_PLACES_BILLING_DISCLOSURE, GooglePlacesReviewExtractor
from app.main import app
from app.review_sources import ConnectorError, ConnectorStatus, ReviewSourceManager, ReviewSourceRegistry
from app.review_sources.config import PLATFORM_CREDENTIAL_SPECS
from app.review_sources.normalizer import UNIFIED_REVIEW_FIELDS

_REAL_HTTPX_CLIENT = httpx.Client


def _mock_client(handler):
    return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler), follow_redirects=True)


class TestGooglePlacesOfficialApi(unittest.TestCase):
    def setUp(self):
        self.registry = ReviewSourceRegistry()
        self.manager = ReviewSourceManager(self.registry)

    def test_01_place_id_extraction_variants_and_validation(self):
        ext = GooglePlacesReviewExtractor()

        self.assertEqual(
            ext.extract_place_id_or_query("https://www.google.com/maps/place/Test+Cafe/?query_place_id=ChIJTestPlace12345"),
            {"place_id": "ChIJTestPlace12345", "query": ""},
        )
        self.assertEqual(
            ext.extract_place_id_or_query("https://maps.google.com/?place_id=places/ChIJPrefixed987654"),
            {"place_id": "ChIJPrefixed987654", "query": ""},
        )
        self.assertEqual(
            ext.extract_place_id_or_query("https://places.googleapis.com/v1/places/GhIJDirectApiId_99"),
            {"place_id": "GhIJDirectApiId_99", "query": ""},
        )
        self.assertEqual(
            ext.extract_place_id_or_query("https://www.google.com/maps/place/Blue+Bottle+Coffee/@37.7,-122.4,15z/ChIJEmbeddedAbcd123"),
            {"place_id": "ChIJEmbeddedAbcd123", "query": ""},
        )
        self.assertEqual(
            ext.extract_place_id_or_query("https://www.google.com/maps/place/Blue+Bottle+Coffee/@37.7,-122.4,15z"),
            {"place_id": "", "query": "Blue Bottle Coffee"},
        )
        self.assertEqual(
            ext.extract_place_id_or_query("https://maps.google.com/?q=Tartine+Bakery"),
            {"place_id": "", "query": "Tartine Bakery"},
        )

        # Malformed Place ID characters or coordinate-only URLs fail safely before network requests
        with patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": "gp_secret"}, clear=False):
            with self.assertRaises(InvalidIdentifierError):
                ext.extract("https://maps.google.com/?place_id=../evil_path")
            with self.assertRaises(InvalidIdentifierError):
                ext.extract("https://www.google.com/maps/@37.7749,-122.4194,14z")

    def test_02_place_details_field_mask_auth_and_metadata_normalization(self):
        seen_requests = []

        def handler(req: httpx.Request) -> httpx.Response:
            seen_requests.append((req.method, str(req.url), dict(req.headers)))
            return httpx.Response(
                200,
                json={
                    "id": "ChIJN1t_tDeuEmsRUsoyG83frY4",
                    "displayName": {"text": "Sydney Harbor Roasters", "languageCode": "en"},
                    "rating": 4.6,
                    "userRatingCount": 148,
                    "googleMapsUri": "https://maps.google.com/?cid=10281119596374313554",
                    "reviews": [
                        {
                            "name": "places/ChIJN1t_tDeuEmsRUsoyG83frY4/reviews/rev_1",
                            "rating": 5,
                            "text": {"text": "Velvety flat white and helpful baristas.", "languageCode": "en"},
                            "authorAttribution": {
                                "displayName": "Liam",
                                "uri": "https://www.google.com/maps/contrib/1",
                                "photoUri": "https://lh3.googleusercontent.com/a/avatar1",
                            },
                            "googleMapsUri": "https://www.google.com/maps/reviews/data=!4m6!rev_1",
                            "flagContentUri": "https://www.google.com/local/review/rap/report?postId=rev_1",
                            "publishTime": "2025-11-05T14:22:10Z",
                            "relativePublishTimeDescription": "a week ago",
                        },
                        {
                            "name": "places/ChIJN1t_tDeuEmsRUsoyG83frY4/reviews/rev_2",
                            # Fallback to originalText + omit authorAttribution, googleMapsUri, rating, and publishTime
                            "originalText": {"text": "Espresso roast was bright and balanced.", "languageCode": "en"},
                            "relativePublishTimeDescription": "2 months ago",
                        },
                        {
                            # Duplicate review name must be deduplicated
                            "name": "places/ChIJN1t_tDeuEmsRUsoyG83frY4/reviews/rev_1",
                            "rating": 5,
                            "text": {"text": "Velvety flat white and helpful baristas.", "languageCode": "en"},
                        },
                    ],
                },
            )

        with patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": "gp_real_secret_key_123"}, clear=False):
            res = self.manager.fetch_and_normalize(
                "https://www.google.com/maps/place/Sydney+Harbor+Roasters/?query_place_id=ChIJN1t_tDeuEmsRUsoyG83frY4",
                max_pages=3,
                client=_mock_client(handler),
            )

        self.assertTrue(res["success"])
        self.assertEqual(res["status"], ConnectorStatus.SUCCESS.value)
        self.assertEqual(res["platform_id"], "google_maps")
        self.assertEqual(res["access_mode"], "official_api")
        self.assertEqual(len(seen_requests), 1)
        method, req_url, req_headers = seen_requests[0]
        self.assertEqual(method, "GET")
        self.assertEqual(req_url, "https://places.googleapis.com/v1/places/ChIJN1t_tDeuEmsRUsoyG83frY4")
        self.assertEqual(req_headers.get("x-goog-api-key"), "gp_real_secret_key_123")
        field_mask = req_headers.get("x-goog-fieldmask") or ""
        for required_field in ("id", "displayName", "googleMapsUri", "reviews"):
            self.assertIn(required_field, field_mask)

        # Attribution & partial-coverage metadata preserved in separate transient object
        self.assertEqual(res["product"]["title"], "Sydney Harbor Roasters")
        self.assertEqual(res["product"]["google_maps_uri"], "https://maps.google.com/?cid=10281119596374313554")
        self.assertIn("Google", res["product"]["attribution"])
        lim_text = " ".join(res["extraction_stats"]["limitations"])
        self.assertIn("2 of 148 total ratings", lim_text)
        self.assertIn("max 5", lim_text)
        self.assertIn(GOOGLE_PLACES_BILLING_DISCLOSURE, lim_text)

        gp_attr = res["google_places_attribution"]
        self.assertIsNotNone(gp_attr)
        self.assertEqual(gp_attr["attribution_text"], "Powered by Google / Google Maps")
        self.assertEqual(gp_attr["place_google_maps_uri"], "https://maps.google.com/?cid=10281119596374313554")
        self.assertEqual(gp_attr["billing_disclosure"], GOOGLE_PLACES_BILLING_DISCLOSURE)
        self.assertEqual(len(gp_attr["review_attributions"]), 2)
        a0, a1 = gp_attr["review_attributions"]
        self.assertEqual(a0["author_display_name"], "Liam")
        self.assertEqual(a0["author_uri"], "https://www.google.com/maps/contrib/1")
        self.assertEqual(a0["author_photo_uri"], "https://lh3.googleusercontent.com/a/avatar1")
        self.assertEqual(a0["review_google_maps_uri"], "https://www.google.com/maps/reviews/data=!4m6!rev_1")
        self.assertEqual(a0["flag_content_uri"], "https://www.google.com/local/review/rap/report?postId=rev_1")
        # Missing attribution fields remain None (never fabricated)
        self.assertIsNone(a1["author_display_name"])
        self.assertIsNone(a1["author_uri"])
        self.assertIsNone(a1["author_photo_uri"])
        self.assertIsNone(a1["review_google_maps_uri"])

        # Normalized 15-field unified schema and 11-field ML record stay unchanged (no extra fields injected)
        self.assertEqual(len(res["reviews"]), 2)
        r0, r1 = res["reviews"]
        for field in UNIFIED_REVIEW_FIELDS:
            self.assertIn(field, r0)
        self.assertNotIn("author_uri", res["ml_records"][0])
        self.assertNotIn("author_photo_uri", res["ml_records"][0])
        self.assertNotIn("review_google_maps_uri", res["ml_records"][0])
        self.assertEqual(r0["review_id"], "places/ChIJN1t_tDeuEmsRUsoyG83frY4/reviews/rev_1")
        self.assertEqual(r0["reviewer_name"], "Liam")
        self.assertIsNone(r0["reviewer_id"])  # never fabricated
        self.assertEqual(r0["review_date"], "2025-11-05")
        self.assertEqual(r0["rating"], 5.0)
        self.assertIsNone(r0["verified_purchase"])
        self.assertIsNone(r0["helpful_votes"])

        # Missing fields must remain None (relativePublishTimeDescription is NOT converted into a fake date)
        self.assertEqual(r1["review_text"], "Espresso roast was bright and balanced.")
        self.assertIsNone(r1["reviewer_name"])
        self.assertIsNone(r1["rating"])
        self.assertIsNone(r1["review_date"])

        self.assertNotIn("gp_real_secret_key_123", json.dumps(res))

    def test_03_text_search_resolution_and_5_review_hard_limit(self):
        requests_made = []

        def handler(req: httpx.Request) -> httpx.Response:
            requests_made.append((req.method, req.url.path, dict(req.headers)))
            if req.url.path == "/v1/places:searchText":
                body = json.loads(req.content.decode("utf-8"))
                self.assertEqual(body.get("textQuery"), "Blue Bottle Coffee")
                return httpx.Response(
                    200,
                    json={"places": [{"id": "ChIJ_BB_123456", "displayName": {"text": "Blue Bottle Coffee"}}]},
                )
            if req.url.path == "/v1/places/ChIJ_BB_123456":
                return httpx.Response(
                    200,
                    json={
                        "id": "ChIJ_BB_123456",
                        "displayName": {"text": "Blue Bottle Coffee"},
                        "userRatingCount": 310,
                        "reviews": [
                            {
                                "name": f"places/ChIJ_BB_123456/reviews/{i}",
                                "rating": 5,
                                "text": {"text": f"Review number {i} for pour-over coffee."},
                                "publishTime": "2025-11-01T08:00:00Z",
                            }
                            for i in range(1, 8)  # Mock returns 7 items; API cap enforces max 5
                        ],
                    },
                )
            return httpx.Response(404)

        with patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": "gp_key_search"}, clear=False):
            # Requesting review_limit=10 must still enforce Google Places max of 5
            res_capped = self.manager.fetch_and_normalize(
                "https://www.google.com/maps/place/Blue+Bottle+Coffee/@37.7,-122.4,15z",
                review_limit=10,
                client=_mock_client(handler),
            )
            self.assertTrue(res_capped["success"])
            self.assertEqual(len(res_capped["reviews"]), 5)
            self.assertEqual(requests_made[0][1], "/v1/places:searchText")
            self.assertEqual(requests_made[1][1], "/v1/places/ChIJ_BB_123456")

            # Respects smaller review_limit=2 cleanly
            res_limited = self.manager.fetch_and_normalize(
                "https://www.google.com/maps/place/Blue+Bottle+Coffee/?query_place_id=ChIJ_BB_123456",
                review_limit=2,
                client=_mock_client(handler),
            )
            self.assertEqual(len(res_limited["reviews"]), 2)

    def test_04_missing_credentials_and_no_permitted_public_bypass(self):
        connector = self.registry.get_connector("google_maps")
        ext = GooglePlacesReviewExtractor()

        with patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": "", "REVIEW_PROVIDER_API_KEY": ""}, clear=False):
            self.assertEqual(connector.select_access_method(), "none_not_configured")
            status_obj = connector.get_status()
            self.assertEqual(status_obj["status"], ConnectorStatus.NOT_CONFIGURED.value)

            with self.assertRaises(ConnectorError) as ctx_pub:
                connector.extract_via_permitted_public("https://www.google.com/maps/place/Test+Cafe")
            self.assertEqual(ctx_pub.exception.status, ConnectorStatus.NOT_CONFIGURED)

            res = self.manager.fetch_and_normalize("https://www.google.com/maps/place/Test+Cafe")
            self.assertFalse(res["success"])
            self.assertEqual(res["status"], ConnectorStatus.NOT_CONFIGURED.value)
            self.assertTrue(res["csv_fallback_recommended"])

            with self.assertRaises(ApiCredentialMissingError) as ctx_ext:
                ext.extract("https://www.google.com/maps/place/Test+Cafe/?query_place_id=ChIJTestPlace12345")
            self.assertEqual(ctx_ext.exception.required_env_var, "GOOGLE_PLACES_API_KEY")

    def test_05_error_handling_auth_billing_rate_limit_timeout_malformed_and_empty(self):
        with patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": "gp_secret_never_leak"}, clear=False):
            # 1. Invalid API key (400 API_KEY_INVALID & 401 UNAUTHENTICATED) -> AUTHENTICATION_FAILED, no retry
            calls_inv = 0

            def h_invalid_key(req: httpx.Request) -> httpx.Response:
                nonlocal calls_inv
                calls_inv += 1
                return httpx.Response(
                    400,
                    json={
                        "error": {
                            "code": 400,
                            "message": "API key not valid. Please pass a valid API key.",
                            "status": "INVALID_ARGUMENT",
                            "details": [{"reason": "API_KEY_INVALID"}],
                        }
                    },
                )

            r_inv = self.manager.fetch_and_normalize(
                "https://www.google.com/maps/place/Test+Cafe/?query_place_id=ChIJTestPlace12345",
                client=_mock_client(h_invalid_key),
            )
            self.assertFalse(r_inv["success"])
            self.assertEqual(r_inv["status"], ConnectorStatus.AUTHENTICATION_FAILED.value)
            self.assertEqual(calls_inv, 1)
            self.assertNotIn("gp_secret_never_leak", json.dumps(r_inv))

            # 2. Billing / Places API (New) disabled (403 PERMISSION_DENIED) -> ACCESS_RESTRICTED, no retry
            calls_bill = 0

            def h_billing(req: httpx.Request) -> httpx.Response:
                nonlocal calls_bill
                calls_bill += 1
                return httpx.Response(
                    403,
                    json={
                        "error": {
                            "code": 403,
                            "message": "Places API (New) requires an active billing account.",
                            "status": "PERMISSION_DENIED",
                            "details": [{"reason": "BILLING_DISABLED"}],
                        }
                    },
                )

            r_bill = self.manager.fetch_and_normalize(
                "https://www.google.com/maps/place/Test+Cafe/?query_place_id=ChIJTestPlace12345",
                client=_mock_client(h_billing),
            )
            self.assertFalse(r_bill["success"])
            self.assertEqual(r_bill["status"], ConnectorStatus.ACCESS_RESTRICTED.value)
            self.assertEqual(calls_bill, 1)
            self.assertIn("billing", r_bill["error"].lower())

            # 3. Rate limit (429 RESOURCE_EXHAUSTED) -> RATE_LIMITED, no retry
            calls_429 = 0

            def h_429(req: httpx.Request) -> httpx.Response:
                nonlocal calls_429
                calls_429 += 1
                return httpx.Response(429, json={"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}})

            r_429 = self.manager.fetch_and_normalize(
                "https://www.google.com/maps/place/Test+Cafe/?query_place_id=ChIJTestPlace12345",
                client=_mock_client(h_429),
            )
            self.assertEqual(r_429["status"], ConnectorStatus.RATE_LIMITED.value)
            self.assertEqual(calls_429, 1)

            # 4. Network timeout -> NETWORK_TIMEOUT
            def h_timeout(req: httpx.Request) -> httpx.Response:
                raise httpx.ReadTimeout("timed out", request=req)

            r_to = self.manager.fetch_and_normalize(
                "https://www.google.com/maps/place/Test+Cafe/?query_place_id=ChIJTestPlace12345",
                client=_mock_client(h_timeout),
            )
            self.assertEqual(r_to["status"], ConnectorStatus.NETWORK_TIMEOUT.value)

            # 5. Malformed payloads (details & searchText) -> CONNECTION_FAILED
            for bad_url, bad_resp in (
                ("https://www.google.com/maps/place/Test/?query_place_id=ChIJTestPlace12345", httpx.Response(200, text="{bad json")),
                ("https://www.google.com/maps/place/Test/?query_place_id=ChIJTestPlace12345", httpx.Response(200, json=["unexpected"])),
                ("https://www.google.com/maps/place/Test/?query_place_id=ChIJTestPlace12345", httpx.Response(200, json={"id": "ChIJ1", "reviews": "bad"})),
                ("https://www.google.com/maps/place/Test+Cafe", httpx.Response(200, text="not json")),
                ("https://www.google.com/maps/place/Test+Cafe", httpx.Response(200, json={"places": "not-a-list"})),
            ):
                r_bad = self.manager.fetch_and_normalize(
                    bad_url,
                    client=_mock_client(lambda req, resp=bad_resp: resp),
                )
                self.assertFalse(r_bad["success"])
                self.assertEqual(r_bad["status"], ConnectorStatus.CONNECTION_FAILED.value)

            # 6. Empty reviews / 404 -> PARTIAL_SUCCESS with CSV fallback
            for empty_resp in (
                httpx.Response(200, json={"id": "ChIJTestPlace12345", "displayName": {"text": "Empty Cafe"}, "reviews": []}),
                httpx.Response(404, json={"error": {"code": 404, "status": "NOT_FOUND"}}),
            ):
                r_empty = self.manager.fetch_and_normalize(
                    "https://www.google.com/maps/place/Empty+Cafe/?query_place_id=ChIJTestPlace12345",
                    client=_mock_client(lambda req, resp=empty_resp: resp),
                )
                self.assertTrue(r_empty["success"])
                self.assertEqual(r_empty["status"], ConnectorStatus.PARTIAL_SUCCESS.value)
                self.assertEqual(len(r_empty["reviews"]), 0)
                self.assertTrue(r_empty["csv_fallback_recommended"])

    def test_06_fastapi_review_sources_endpoints_and_csv_fallback(self):
        client = TestClient(app)

        with patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": ""}, clear=False):
            unconf_resp = client.post(
                "/api/review-sources/fetch",
                json={"url": "https://www.google.com/maps/place/Test+Cafe/?query_place_id=ChIJTestPlace12345"},
            )
            self.assertEqual(unconf_resp.status_code, 503)
            self.assertEqual(unconf_resp.json()["status"], ConnectorStatus.NOT_CONFIGURED.value)
            self.assertTrue(unconf_resp.json()["csv_fallback_available"])

        with patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": "gp_very_secret_api_key"}, clear=False):
            sources_resp = client.get("/api/review-sources")
            self.assertEqual(sources_resp.status_code, 200)
            self.assertNotIn("gp_very_secret_api_key", sources_resp.text)
            gm_entry = next(p for p in sources_resp.json()["platforms"] if p["platform_id"] == "google_maps")
            self.assertEqual(gm_entry["status"], ConnectorStatus.CONFIGURED.value)
            self.assertIn("official_api", gm_entry["supported_access_methods"])

            check_resp = client.post("/api/review-sources/check", json={"platform_id": "google_places"})
            self.assertEqual(check_resp.status_code, 200)
            self.assertEqual(check_resp.json()["platform_id"], "google_maps")
            self.assertEqual(check_resp.json()["status"], ConnectorStatus.CONFIGURED.value)
            self.assertNotIn("gp_very_secret_api_key", check_resp.text)

            val_resp = client.post(
                "/api/review-sources/validate-url",
                json={"url": "https://www.google.com/maps/place/Test+Cafe/?query_place_id=ChIJTestPlace12345"},
            )
            self.assertEqual(val_resp.status_code, 200)
            self.assertTrue(val_resp.json()["valid"])
            self.assertEqual(val_resp.json()["platform_id"], "google_maps")
            self.assertEqual(val_resp.json()["identifier"], "ChIJTestPlace12345")

            def api_handler(req: httpx.Request) -> httpx.Response:
                return httpx.Response(
                    200,
                    json={
                        "id": "ChIJTestPlace12345",
                        "displayName": {"text": "Test Cafe"},
                        "userRatingCount": 84,
                        "reviews": [
                            {
                                "name": "places/ChIJTestPlace12345/reviews/1",
                                "rating": 5,
                                "text": {"text": "Cozy interior and friendly staff."},
                                "authorAttribution": {"displayName": "Noah"},
                                "publishTime": "2025-11-02T10:00:00Z",
                            },
                            {
                                "name": "places/ChIJTestPlace12345/reviews/2",
                                "rating": 4,
                                "text": {"text": "Good pastries, small patio."},
                                "authorAttribution": {"displayName": "Zoe"},
                                "publishTime": "2025-11-03T11:00:00Z",
                            },
                            {
                                "name": "places/ChIJTestPlace12345/reviews/3",
                                "rating": 5,
                                "text": {"text": "Matcha latte was excellent."},
                                "authorAttribution": {"displayName": "Kai"},
                                "publishTime": "2025-11-04T12:00:00Z",
                            },
                        ],
                    },
                )

            with patch("httpx.Client", side_effect=lambda **kwargs: _mock_client(api_handler)):
                fetch_resp = client.post(
                    "/api/review-sources/fetch",
                    json={"url": "https://www.google.com/maps/place/Test+Cafe/?query_place_id=ChIJTestPlace12345", "limit": 2},
                )
            self.assertEqual(fetch_resp.status_code, 200)
            body = fetch_resp.json()
            self.assertEqual(body["status"], ConnectorStatus.SUCCESS.value)
            self.assertEqual(body["access_mode"], "official_api")
            self.assertEqual(body["review_count"], 2)
            self.assertTrue(body["csv_fallback_available"])
            self.assertNotIn("gp_very_secret_api_key", fetch_resp.text)

            with patch(
                "httpx.Client",
                side_effect=lambda **kwargs: _mock_client(
                    lambda req: httpx.Response(403, json={"error": {"code": 403, "status": "PERMISSION_DENIED", "message": "Billing disabled"}})
                ),
            ):
                err_resp = client.post(
                    "/api/review-sources/fetch",
                    json={"url": "https://www.google.com/maps/place/Test+Cafe/?query_place_id=ChIJTestPlace12345"},
                )
            self.assertEqual(err_resp.status_code, 403)
            err_body = err_resp.json()
            self.assertEqual(err_body["status"], ConnectorStatus.ACCESS_RESTRICTED.value)
            self.assertTrue(err_body["csv_fallback_available"])
            self.assertNotIn("gp_very_secret_api_key", err_resp.text)

    def test_07_policy_gating_no_sqlite_persistence_billing_disclosure_and_frontend_display(self):
        expected_billing_text = (
            "Requesting the reviews field triggers the Places API (New) Place Details Enterprise + Atmosphere SKU. "
            "Google Cloud Billing must be enabled. Charges depend on current Google Maps Platform pricing."
        )
        self.assertIn(expected_billing_text, PLATFORM_CREDENTIAL_SPECS["google_maps"]["notes"])
        self.assertIn(expected_billing_text, self.registry.get_connector("google_maps").limitations)

        def gm_handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "id": "ChIJ_POLICY_TEST_1",
                    "displayName": {"text": "Policy Test Bakery"},
                    "userRatingCount": 25,
                    "googleMapsUri": "https://maps.google.com/?cid=999111",
                    "reviews": [
                        {
                            "name": "places/ChIJ_POLICY_TEST_1/reviews/gp1",
                            "rating": 5,
                            "text": {"text": "Fresh sourdough loaves every morning."},
                            "authorAttribution": {
                                "displayName": "Amina",
                                "uri": "https://www.google.com/maps/contrib/77",
                                "photoUri": "https://lh3.googleusercontent.com/a/photo77",
                            },
                            "googleMapsUri": "https://www.google.com/maps/reviews/gp1",
                            "publishTime": "2025-11-06T09:00:00Z",
                            "relativePublishTimeDescription": "3 days ago",
                        },
                        {
                            # Review with omitted attribution fields & unsafe URI rejected cleanly
                            "name": "places/ChIJ_POLICY_TEST_1/reviews/gp2",
                            "rating": 4,
                            "originalText": {"text": "Good croissants, warm staff."},
                            "authorAttribution": {"uri": "javascript:alert(1)"},
                        },
                    ],
                },
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            temp_db = os.path.join(tmpdir, "policy_gate_test.db")
            orig_db = db_module.DB_PATH
            db_module.DB_PATH = temp_db
            db_module.init_db()
            try:
                client = TestClient(app)

                with patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": "gp_policy_key"}, clear=False):
                    # 1. /api/review-sources exposes exact billing disclosure
                    sources_resp = client.get("/api/review-sources")
                    self.assertEqual(sources_resp.status_code, 200)
                    gm_src = next(p for p in sources_resp.json()["platforms"] if p["platform_id"] == "google_maps")
                    self.assertIn(expected_billing_text, gm_src["limitations"])

                    # 2. /api/predict/product-url gates ML inference & writes ZERO rows to SQLite
                    with (
                        patch("httpx.Client", side_effect=lambda **kwargs: _mock_client(gm_handler)),
                        patch("app.main.get_engine") as mock_get_engine,
                    ):
                        url_resp = client.post(
                            "/api/predict/product-url",
                            json={"url": "https://www.google.com/maps/place/Policy+Test+Bakery/?query_place_id=ChIJ_POLICY_TEST_1"},
                        )
                    self.assertEqual(url_resp.status_code, 200)
                    mock_get_engine.assert_not_called()
                    ubody = url_resp.json()
                    self.assertTrue(ubody["ml_analysis_gated"])
                    self.assertFalse(ubody["persisted_to_db"])
                    self.assertIsNone(ubody["batch_id"])
                    self.assertEqual(ubody["stored_identifiers"], ["ChIJ_POLICY_TEST_1"])
                    self.assertEqual(ubody["analyzed_count"], 0)
                    self.assertIsNone(ubody["average_fake_prob"])
                    self.assertEqual(ubody["results"][0]["prediction"], "Not Analyzed (Policy Gated)")
                    self.assertIsNone(ubody["results"][0]["fake_prob"])
                    self.assertEqual(ubody["results"][0]["attribution"]["author_uri"], "https://www.google.com/maps/contrib/77")
                    self.assertEqual(ubody["results"][0]["attribution"]["author_photo_uri"], "https://lh3.googleusercontent.com/a/photo77")
                    self.assertEqual(ubody["results"][0]["attribution"]["review_google_maps_uri"], "https://www.google.com/maps/reviews/gp1")
                    # Unsafe javascript: URI sanitized to None; missing author stays None
                    self.assertIsNone(ubody["results"][1]["attribution"]["author_display_name"])
                    self.assertIsNone(ubody["results"][1]["attribution"]["author_uri"])
                    self.assertIsNone(ubody["results"][1]["attribution"]["author_photo_uri"])
                    self.assertIsNone(ubody["results"][1]["attribution"]["review_google_maps_uri"])
                    self.assertEqual(ubody["google_places_attribution"]["billing_disclosure"], expected_billing_text)

                    # 3. /api/review-sources/fetch with analyze=True also gates ML for Google Places
                    with (
                        patch("httpx.Client", side_effect=lambda **kwargs: _mock_client(gm_handler)),
                        patch("app.main.get_engine") as mock_get_engine_fetch,
                    ):
                        rs_resp = client.post(
                            "/api/review-sources/fetch",
                            json={
                                "url": "https://www.google.com/maps/place/Policy+Test+Bakery/?query_place_id=ChIJ_POLICY_TEST_1",
                                "analyze": True,
                            },
                        )
                    self.assertEqual(rs_resp.status_code, 200)
                    mock_get_engine_fetch.assert_not_called()
                    rbody = rs_resp.json()
                    self.assertTrue(rbody["ml_analysis_gated"])
                    self.assertIsNone(rbody["analysis"])
                    self.assertFalse(rbody["persisted_to_db"])
                    self.assertEqual(rbody["stored_identifiers"], ["ChIJ_POLICY_TEST_1"])
                    self.assertIsNotNone(rbody["google_places_attribution"])

                # 4. Verify SQLite analyzed_reviews contains ZERO Google review rows
                conn = sqlite3.connect(temp_db)
                try:
                    row_count = conn.execute("SELECT COUNT(*) FROM analyzed_reviews").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(row_count, 0)

                # 5. Non-Google providers still run ML inference when requested
                class _DummyEngine:
                    def predict_bulk(self, df, mapping):
                        return {
                            "analyzed_count": len(df),
                            "fake_count": 0,
                            "genuine_count": len(df),
                            "fake_pct": 0.0,
                            "genuine_pct": 100.0,
                            "results": [
                                {
                                    "row_id": 1,
                                    "prediction": "Potentially Genuine",
                                    "fake_prob": 0.1,
                                    "genuine_prob": 0.9,
                                    "fake_pct": 10.0,
                                    "genuine_pct": 90.0,
                                }
                            ],
                        }

                def steam_ok(req: httpx.Request) -> httpx.Response:
                    if "appdetails" in str(req.url):
                        return httpx.Response(200, json={"730": {"success": True, "data": {"name": "CS2"}}})
                    return httpx.Response(
                        200,
                        json={"response": {"success": 1, "cursor": "*", "reviews": [{"recommendationid": "st1", "review": "Responsive servers.", "voted_up": True}]}},
                    )

                with (
                    patch("httpx.Client", side_effect=lambda **kwargs: _mock_client(steam_ok)),
                    patch("app.main.get_engine", return_value=_DummyEngine()),
                ):
                    non_google_resp = client.post(
                        "/api/review-sources/fetch",
                        json={"url": "https://store.steampowered.com/app/730/", "analyze": True},
                    )
                self.assertEqual(non_google_resp.status_code, 200)
                ng_body = non_google_resp.json()
                self.assertFalse(ng_body["ml_analysis_gated"])
                self.assertIsNotNone(ng_body["analysis"])
                self.assertEqual(ng_body["analysis"]["analyzed_count"], 1)
            finally:
                db_module.DB_PATH = orig_db

        # 6. Verify frontend attribution containers and rendering helpers exist cleanly
        html_src = Path("static/index.html").read_text(encoding="utf-8")
        js_src = Path("static/js/app.js").read_text(encoding="utf-8")
        self.assertIn('id="amazonGoogleAttributionBanner"', html_src)
        self.assertIn('id="rsGoogleAttributionBanner"', html_src)
        self.assertIn("renderGoogleAttributionBannerHtml", js_src)
        self.assertIn("renderGoogleReviewAuthorAndSourceHtml", js_src)
        self.assertIn("Powered by Google / Google Maps", js_src)
        self.assertIn('referrerpolicy="no-referrer"', js_src)
        self.assertIn("ml_analysis_gated", js_src)


if __name__ == "__main__":
    unittest.main()
