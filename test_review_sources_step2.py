import io
import logging
import os
import unittest
from unittest.mock import patch

from app.review_sources import (
    BaseReviewConnector,
    ConnectorError,
    ConnectorStatus,
    NON_RETRYABLE_STATUSES,
    RETRYABLE_STATUSES,
    STATUS_EXPLANATIONS,
    UNIFIED_REVIEW_FIELDS,
    execute_with_retry,
    map_exception_to_status,
    map_http_status_to_connector_status,
    normalize_rating,
    normalize_review_record,
    normalize_reviews,
    sanitize_dict,
    sanitize_text,
)


class _DummyConnector(BaseReviewConnector):
    platform_id = "yelp"
    platform_name = "Yelp"
    platform_category = "business"

    def matches_url(self, url: str) -> bool:
        return "yelp.com" in url

    def extract_identifier(self, url: str):
        return "test-biz"


class _DummyPublicConnector(BaseReviewConnector):
    platform_id = "steam"
    platform_name = "Steam"
    platform_category = "app_store"

    def matches_url(self, url: str) -> bool:
        return "steampowered.com" in url

    def extract_identifier(self, url: str):
        return "730"


class _FakeCustomError(Exception):
    def __init__(self, message, *, error_code="", status_code=None, restriction_type=""):
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.status_code = status_code
        self.restriction_type = restriction_type


class TestBaseConnectorAndStatuses(unittest.TestCase):
    def test_all_11_connector_statuses_exist_with_explanations(self):
        expected = {
            "NOT_CONFIGURED",
            "CONFIGURED",
            "CONNECTION_FAILED",
            "AUTHENTICATION_FAILED",
            "ACCESS_RESTRICTED",
            "RATE_LIMITED",
            "CAPTCHA_REQUIRED",
            "NETWORK_TIMEOUT",
            "PARTIAL_SUCCESS",
            "SUCCESS",
            "UNSUPPORTED",
        }
        actual = {s.value for s in ConnectorStatus}
        self.assertEqual(actual, expected)
        for status in ConnectorStatus:
            self.assertIn(status, STATUS_EXPLANATIONS)
            self.assertTrue(STATUS_EXPLANATIONS[status])

    def test_http_and_exception_to_status_mapping(self):
        self.assertEqual(map_http_status_to_connector_status(200, "<html>ok</html>"), ConnectorStatus.SUCCESS)
        self.assertEqual(map_http_status_to_connector_status(401, "Unauthorized"), ConnectorStatus.AUTHENTICATION_FAILED)
        self.assertEqual(map_http_status_to_connector_status(403, "Forbidden"), ConnectorStatus.ACCESS_RESTRICTED)
        self.assertEqual(map_http_status_to_connector_status(429, "Too Many Requests"), ConnectorStatus.RATE_LIMITED)
        self.assertEqual(map_http_status_to_connector_status(504, "Gateway Timeout"), ConnectorStatus.NETWORK_TIMEOUT)
        self.assertEqual(map_http_status_to_connector_status(502, "Bad Gateway"), ConnectorStatus.CONNECTION_FAILED)
        self.assertEqual(
            map_http_status_to_connector_status(200, "<html><form action='/errors/validateCaptcha'></html>"),
            ConnectorStatus.CAPTCHA_REQUIRED,
        )
        self.assertEqual(
            map_http_status_to_connector_status(200, "", "https://www.amazon.com/ap/signin"),
            ConnectorStatus.AUTHENTICATION_FAILED,
        )

        # Exception mappings
        st, _, code = map_exception_to_status(TimeoutError("read timed out"))
        self.assertEqual(st, ConnectorStatus.NETWORK_TIMEOUT)
        self.assertEqual(code, 504)

        st_cap, _, _ = map_exception_to_status(
            _FakeCustomError("CAPTCHA check", error_code="access_restricted", status_code=403, restriction_type="captcha_or_bot_protection")
        )
        self.assertEqual(st_cap, ConnectorStatus.CAPTCHA_REQUIRED)

        st_auth, _, _ = map_exception_to_status(
            _FakeCustomError("Auth failed", error_code="access_restricted", status_code=401, restriction_type="authentication_required")
        )
        self.assertEqual(st_auth, ConnectorStatus.AUTHENTICATION_FAILED)

        st_unsup, _, _ = map_exception_to_status(_FakeCustomError("Unsupported", error_code="unsupported_platform", status_code=400))
        self.assertEqual(st_unsup, ConnectorStatus.UNSUPPORTED)

        st_nc, _, _ = map_exception_to_status(_FakeCustomError("Missing key", error_code="api_credential_missing", status_code=503))
        self.assertEqual(st_nc, ConnectorStatus.NOT_CONFIGURED)

        st_part, _, _ = map_exception_to_status(_FakeCustomError("Partial page retrieval", error_code="reviews_unavailable", status_code=404))
        self.assertEqual(st_part, ConnectorStatus.PARTIAL_SUCCESS)

    def test_retry_policy_only_retries_transient_errors(self):
        # Transient timeout IS retried once and succeeds on attempt 2
        attempts = {"count": 0}

        def flaky_timeout():
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise TimeoutError("temporary timeout")
            return "ok"

        res = execute_with_retry(flaky_timeout, platform="steam", max_retries=1, backoff_seconds=0.0)
        self.assertEqual(res, "ok")
        self.assertEqual(attempts["count"], 2)

        # Non-retryable statuses MUST NEVER be retried
        for status in (
            ConnectorStatus.CAPTCHA_REQUIRED,
            ConnectorStatus.AUTHENTICATION_FAILED,
            ConnectorStatus.ACCESS_RESTRICTED,
            ConnectorStatus.RATE_LIMITED,
            ConnectorStatus.NOT_CONFIGURED,
        ):
            self.assertIn(status, NON_RETRYABLE_STATUSES)
            self.assertNotIn(status, RETRYABLE_STATUSES)
            calls = {"n": 0}

            def fail_non_retryable(st=status, c=calls):
                c["n"] += 1
                raise ConnectorError(st, f"Simulated {st.value}", platform="amazon")

            with self.assertRaises(ConnectorError) as ctx:
                execute_with_retry(fail_non_retryable, platform="amazon", max_retries=3, backoff_seconds=0.0)
            self.assertEqual(ctx.exception.status, status)
            self.assertEqual(calls["n"], 1, f"{status.value} should never be retried")

    def test_configurable_timeout_validation(self):
        c1 = _DummyPublicConnector(timeout_seconds=18.5)
        self.assertEqual(c1.timeout_seconds, 18.5)
        c2 = _DummyPublicConnector(timeout_seconds=120.0)
        self.assertEqual(c2.timeout_seconds, 60.0)
        with self.assertRaises(ValueError):
            _DummyPublicConnector(timeout_seconds=0)

    def test_credentials_never_appear_in_logs_or_status_objects(self):
        secret_val = "SUPER_SECRET_YELP_TOKEN_987654321"
        with patch.dict(os.environ, {"YELP_API_KEY": secret_val}, clear=False):
            connector = _DummyConnector()
            status_obj = connector.get_status()
            self.assertEqual(status_obj["status"], ConnectorStatus.CONFIGURED.value)
            self.assertNotIn(secret_val, str(status_obj))
            self.assertIn("YELP_API_KEY", status_obj["configured_env_vars"])

            # Sanitize error message & logs
            log_stream = io.StringIO()
            handler = logging.StreamHandler(log_stream)
            rs_logger = logging.getLogger("reviewshield.review_sources")
            rs_logger.addHandler(handler)
            rs_logger.setLevel(logging.DEBUG)
            try:
                def raise_leaky():
                    raise RuntimeError(
                        f"HTTP error with Authorization: Bearer {secret_val} and ?apikey={secret_val}"
                    )

                with self.assertRaises(ConnectorError) as ctx:
                    execute_with_retry(raise_leaky, platform="yelp", max_retries=0)
                self.assertNotIn(secret_val, ctx.exception.message)
                self.assertIn("[REDACTED]", ctx.exception.message)
            finally:
                rs_logger.removeHandler(handler)

            logged = log_stream.getvalue()
            self.assertNotIn(secret_val, logged)
            self.assertNotIn(secret_val, sanitize_text(f"token={secret_val}"))
            self.assertNotIn(secret_val, str(sanitize_dict({"api_key": secret_val, "nested": {"msg": secret_val}})))

        # When credential missing -> NOT_CONFIGURED
        with patch.dict(os.environ, {"YELP_API_KEY": ""}, clear=False):
            status_missing = _DummyConnector().get_status()
            self.assertEqual(status_missing["status"], ConnectorStatus.NOT_CONFIGURED.value)
            self.assertIn("YELP_API_KEY", status_missing["missing_env_vars"])


class TestReviewNormalizer(unittest.TestCase):
    def test_15_agreed_fields_missing_metadata_and_null_values(self):
        raw_reviews = [
            {
                "review_id": "R100",
                "review_text": "Works nicely after two weeks of daily use.",
                # Missing: reviewer_id, reviewer_name, review_title, rating, review_date, verified_purchase, helpful_votes
                "extra_vendor_tag": "preserve-me",
            }
        ]
        result = normalize_reviews(
            raw_reviews,
            source_platform="walmart",
            product_id="WM999",
            product_name="Desk Lamp",
            source_url="https://www.walmart.com/ip/desk-lamp/999",
            extraction_timestamp="2026-12-09T10:00:00Z",
        )
        self.assertEqual(result["normalized_count"], 1)
        self.assertEqual(result["duplicates_removed"], 0)
        rec = result["reviews"][0]

        for field in UNIFIED_REVIEW_FIELDS:
            self.assertIn(field, rec)

        # Unavailable metadata remains None — never fabricated
        self.assertIsNone(rec["reviewer_id"])
        self.assertIsNone(rec["reviewer_name"])
        self.assertIsNone(rec["review_title"])
        self.assertIsNone(rec["rating"])
        self.assertIsNone(rec["review_date"])
        self.assertIsNone(rec["verified_purchase"])
        self.assertIsNone(rec["helpful_votes"])
        self.assertEqual(rec["raw_metadata"]["extra_vendor_tag"], "preserve-me")

        avail = rec["metadata_availability"]
        self.assertFalse(avail["has_rating"])
        self.assertFalse(avail["has_reviewer_id"])
        self.assertFalse(avail["has_review_date"])
        self.assertFalse(avail["has_verified_purchase"])
        self.assertTrue(avail["has_review_text"])
        self.assertIn("rating", avail["missing_fields"])

    def test_ratings_preserved_without_silent_alteration(self):
        self.assertEqual(normalize_rating(4), 4.0)
        self.assertEqual(normalize_rating(4.25), 4.25)
        self.assertEqual(normalize_rating("4.5 out of 5 stars"), 4.5)
        self.assertEqual(normalize_rating("3,5 von 5"), 3.5)
        self.assertIsNone(normalize_rating(None))
        self.assertIsNone(normalize_rating(""))
        self.assertIsNone(normalize_rating(True))
        self.assertIsNone(normalize_rating(float("nan")))
        self.assertIsNone(normalize_rating(9.0))

    def test_malformed_review_records_handled_safely(self):
        raw_reviews = [
            None,
            "not-a-dict",
            123,
            {},
            {"review_id": "EMPTY", "review_title": "   ", "review_text": ""},
            {
                "review_id": "VALID_1",
                "review_text": "Solid steel frame.",
                "rating": "invalid-rating",
                "helpful_votes": -5,
                "verified_purchase": "maybe",
            },
        ]
        res = normalize_reviews(raw_reviews, source_platform="ebay", product_id="176070349595")
        self.assertEqual(res["total_input"], 6)
        self.assertEqual(res["malformed_skipped"], 5)
        self.assertEqual(res["normalized_count"], 1)
        rec = res["reviews"][0]
        self.assertIsNone(rec["rating"])
        self.assertIsNone(rec["helpful_votes"])
        self.assertIsNone(rec["verified_purchase"])

    def test_duplicate_review_ids_and_identical_text_different_reviewers(self):
        raw_reviews = [
            {"review_id": "REV_1", "review_text": "Great product", "reviewer_name": "Alice", "rating": 5},
            {"review_id": "REV_1", "review_text": "Great product", "reviewer_name": "Alice", "rating": 5},  # exact dup ID
            {"review_id": "REV_2", "review_text": "Great product", "reviewer_name": "Bob", "rating": 5},    # diff ID, same text
            # Without review_id: different reviewers with identical text MUST BOTH BE KEPT
            {"review_text": "Works well", "reviewer_name": "Carol", "review_date": "2025-11-01", "rating": 4},
            {"review_text": "Works well", "reviewer_name": "Dave", "review_date": "2025-11-01", "rating": 4},
            # Without review_id: identical reviewer+date+text IS a duplicate
            {"review_text": "Works well", "reviewer_name": "Carol", "review_date": "2025-11-01", "rating": 4},
            # Without review_id AND without reviewer/date context: cautious fallback keeps both
            {"review_text": "Good"},
            {"review_text": "Good"},
        ]
        res = normalize_reviews(raw_reviews, source_platform="amazon", product_id="B08N5WRWNW")
        self.assertEqual(res["duplicates_removed"], 2)
        self.assertEqual(res["normalized_count"], 6)

        # Same review_id across DIFFERENT platforms must NOT conflict
        rec_a = normalize_review_record({"review_id": "100", "review_text": "Nice"}, source_platform="amazon")
        rec_b = normalize_review_record({"review_id": "100", "review_text": "Nice"}, source_platform="flipkart")
        self.assertEqual(rec_a["source_platform"], "amazon")
        self.assertEqual(rec_b["source_platform"], "flipkart")


if __name__ == "__main__":
    unittest.main(verbosity=2)
