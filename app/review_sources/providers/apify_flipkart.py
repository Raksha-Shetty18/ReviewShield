import ipaddress
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import httpx

from app.extractors.base import (
    DEFAULT_HTTP_HEADERS,
    InvalidIdentifierError,
    InvalidProductUrlError,
    PlatformAccessRestrictedError,
    PlatformExtractionError,
    PlatformRateLimitError,
    PlatformRequestError,
    PlatformReviewsUnavailableError,
    PlatformTimeoutError,
    UnsafeRedirectError,
    build_normalized_review,
    host_matches_domain,
    normalize_date_str,
    normalize_host,
    parse_helpful_votes,
    parse_rating_value,
    raise_if_access_restricted,
    strip_url_fragment,
)
from app.review_sources.base import sanitize_text
from app.review_sources.config import get_secret_value
from app.review_sources.normalizer import normalize_verified_purchase

logger = logging.getLogger("reviewshield.apify_flipkart")

APIFY_API_BASE_URL = "https://api.apify.com/v2"
DEFAULT_APIFY_FLIPKART_ACTOR_ID = "omkar-cloud/flipkart-reviews-scraper"
DEFAULT_APIFY_MAX_REVIEWS = 20
MAX_APIFY_REVIEWS_PER_SORT = 200
VALID_APIFY_SORT_BY = ("most_helpful", "most_recent", "positive_first", "negative_first")
_ACTOR_ID_RE = re.compile(r"^[A-Za-z0-9._-]+(?:[/~][A-Za-z0-9._-]+)?$")
_BLOCKED_HOSTNAMES = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}

OUTCOME_SUCCESS_WITH_REVIEWS = "SUCCESS_WITH_REVIEWS"
OUTCOME_SUCCESS_ZERO_REVIEWS = "SUCCESS_ZERO_REVIEWS"
OUTCOME_ACTOR_FAILED = "ACTOR_FAILED"
OUTCOME_EXTRACTION_BLOCKED = "EXTRACTION_BLOCKED"
OUTCOME_INVALID_PRODUCT_URL = "INVALID_PRODUCT_URL"
OUTCOME_DATASET_RETRIEVAL_FAILED = "DATASET_RETRIEVAL_FAILED"
OUTCOME_INVALID_ACTOR_RESPONSE = "INVALID_ACTOR_RESPONSE"


def _is_unsafe_hostname(hostname: Optional[str]) -> bool:
    host = (hostname or "").strip().lower().rstrip(".")
    if not host:
        return True
    if host in _BLOCKED_HOSTNAMES or host.endswith(".local") or host.endswith(".internal"):
        return True
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        )
    except ValueError:
        return False


def resolve_actor_path_id(actor_id: Optional[str] = None) -> str:
    """Validate and normalize an Apify Actor identifier to Apify API v2 tilde format."""
    raw = (actor_id or get_secret_value("APIFY_FLIPKART_ACTOR_ID") or DEFAULT_APIFY_FLIPKART_ACTOR_ID).strip()
    if not raw or not _ACTOR_ID_RE.match(raw):
        raise PlatformExtractionError(
            "Configured APIFY_FLIPKART_ACTOR_ID is invalid.",
            error_code="invalid_actor_id",
            status_code=500,
            platform="flipkart",
        )
    return raw.replace("/", "~")


class ApifyFlipkartProviderAdapter:
    """
    Dedicated third-party provider adapter for Apify official API v2
    targeting Actor `omkar-cloud/flipkart-reviews-scraper`.
    """

    platform_id = "flipkart"
    platform_name = "Flipkart"
    provider_name = "apify"
    default_timeout_seconds = 60.0

    def __init__(
        self,
        *,
        api_base_url: str = APIFY_API_BASE_URL,
        default_actor_id: str = DEFAULT_APIFY_FLIPKART_ACTOR_ID,
    ):
        self.api_base_url = api_base_url.rstrip("/")
        self.default_actor_id = default_actor_id

    @staticmethod
    def build_actor_input(
        products: List[str],
        *,
        sort_by: str = "most_helpful",
        max_reviews_per_product: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Build an input payload conforming to the verified live inputSchema of
        `omkar-cloud/flipkart-reviews-scraper`:
          - products: array of Flipkart URLs or PIDs
          - sortBy: one of most_helpful, most_recent, positive_first, negative_first
          - maxReviewsPerProduct: integer in [1, 200], defaulting to 20
        """
        clean_products = [str(p).strip() for p in (products or []) if str(p or "").strip()]
        if not clean_products:
            raise InvalidIdentifierError(
                "At least one Flipkart product URL or product ID is required.",
                platform="flipkart",
            )
        chosen_sort = (sort_by or "most_helpful").strip()
        if chosen_sort not in VALID_APIFY_SORT_BY:
            chosen_sort = "most_helpful"

        raw_limit = DEFAULT_APIFY_MAX_REVIEWS if max_reviews_per_product is None else int(max_reviews_per_product)
        bounded_limit = max(1, min(raw_limit, MAX_APIFY_REVIEWS_PER_SORT))
        return {
            "products": clean_products,
            "sortBy": chosen_sort,
            "maxReviewsPerProduct": bounded_limit,
        }

    @classmethod
    def resolve_flipkart_target(
        cls,
        product_url_or_id: str,
        *,
        client: Optional[httpx.Client] = None,
        timeout_seconds: float = 15.0,
    ) -> Dict[str, str]:
        """
        Accept either a Flipkart product URL (including short `dl.flipkart.com` URLs)
        or a validated Flipkart product ID (`MOB...`, `itm...`, `LST...`).
        Rejects SSRF targets, non-Flipkart domains, and arbitrary invalid IDs.
        """
        from app.extractors.flipkart import FlipkartReviewExtractor

        cleaned = (product_url_or_id or "").strip()
        if not cleaned:
            raise InvalidProductUrlError(
                "Please enter a Flipkart product URL or product ID.",
                platform=cls.platform_id,
            )

        looks_like_url = "://" in cleaned or cleaned.lower().startswith(("http:", "https:", "file:", "javascript:", "data:"))
        if looks_like_url:
            parsed = urlparse(cleaned)
            host = (parsed.hostname or "").strip().lower().rstrip(".")
            if parsed.scheme.lower() not in ("http", "https") or not host:
                raise InvalidProductUrlError(
                    "Invalid URL format. Flipkart URLs must use http:// or https://.",
                    platform=cls.platform_id,
                )
            if _is_unsafe_hostname(host):
                raise UnsafeRedirectError(
                    "Local, private, or internal network URLs are not permitted.",
                    platform=cls.platform_id,
                )
            if not FlipkartReviewExtractor.matches_url(host, parsed.path or ""):
                raise InvalidProductUrlError(
                    "URL does not point to a supported Flipkart product domain.",
                    platform=cls.platform_id,
                )

            resolved_url = cleaned
            product_id = FlipkartReviewExtractor.extract_product_id(cleaned)
            is_short = FlipkartReviewExtractor.is_short_or_share_url(cleaned)

            if not product_id and not is_short:
                raise InvalidIdentifierError(
                    "No valid Flipkart product identifier (valid pid/lid or /p/itm... item ID) was found in this URL.",
                    platform=cls.platform_id,
                )

            if not product_id and is_short:
                resolved_url = cls._resolve_short_link(cleaned, client=client, timeout_seconds=timeout_seconds)
                product_id = FlipkartReviewExtractor.extract_product_id(resolved_url)
                if not product_id:
                    raise InvalidIdentifierError(
                        "The Flipkart short URL did not resolve to a valid Flipkart product page with a product identifier.",
                        platform=cls.platform_id,
                    )

            final_host = normalize_host(urlparse(resolved_url).hostname) or "flipkart.com"
            return {
                "product_id": product_id,
                "apify_product_arg": resolved_url,
                "url": resolved_url,
                "domain": final_host,
            }

        # Direct product ID path (e.g., MOBHQV9YCUG4ZQZK or itm1234567890)
        if not FlipkartReviewExtractor.is_valid_product_id(cleaned):
            raise InvalidIdentifierError(
                "Invalid Flipkart product identifier. Provide a valid Flipkart URL or FSN/ITM product ID.",
                platform=cls.platform_id,
            )

        canonical_url = (
            f"https://www.flipkart.com/product/p/{cleaned}"
            if cleaned.lower().startswith("itm")
            else f"https://www.flipkart.com/product?pid={cleaned}"
        )
        return {
            "product_id": cleaned,
            "apify_product_arg": cleaned,
            "url": canonical_url,
            "domain": "flipkart.com",
        }

    @classmethod
    def _resolve_short_link(
        cls,
        short_url: str,
        *,
        client: Optional[httpx.Client] = None,
        timeout_seconds: float = 15.0,
    ) -> str:
        from app.extractors.flipkart import FlipkartReviewExtractor

        owns_client = client is None
        http_client = client or httpx.Client(
            timeout=timeout_seconds,
            follow_redirects=False,
            headers=DEFAULT_HTTP_HEADERS,
        )
        current_url = short_url
        try:
            for _ in range(5):
                req_url = strip_url_fragment(current_url)
                parsed_req = urlparse(req_url)
                if not host_matches_domain(parsed_req.hostname, FlipkartReviewExtractor.allowed_domains):
                    raise UnsafeRedirectError(
                        f"The URL redirected to an unrelated domain ('{parsed_req.hostname}') outside Flipkart's supported domains and was rejected for safety.",
                        platform=cls.platform_id,
                    )
                try:
                    resp = http_client.get(req_url, follow_redirects=False)
                except httpx.TimeoutException as exc:
                    raise PlatformTimeoutError(
                        "The request to Flipkart timed out while resolving short URL.",
                        platform=cls.platform_id,
                    ) from exc
                except httpx.RequestError as exc:
                    raise PlatformRequestError(
                        f"Unable to reach Flipkart ({exc.__class__.__name__}).",
                        platform=cls.platform_id,
                        status_code=502,
                    ) from exc

                final_host = normalize_host(resp.url.host)
                if not host_matches_domain(final_host, FlipkartReviewExtractor.allowed_domains):
                    raise UnsafeRedirectError(
                        f"The URL redirected to an unrelated domain ('{resp.url.host}') outside Flipkart's supported domains and was rejected for safety.",
                        platform=cls.platform_id,
                    )

                if resp.is_redirect and resp.headers.get("location"):
                    next_url = urljoin(str(resp.url), resp.headers["location"])
                    next_parsed = urlparse(next_url)
                    next_host = (next_parsed.hostname or "").strip().lower().rstrip(".")
                    if next_parsed.scheme.lower() not in ("http", "https") or _is_unsafe_hostname(next_host):
                        raise UnsafeRedirectError(
                            "The Flipkart short link attempted to redirect to an unsafe or non-HTTP target and was rejected.",
                            platform=cls.platform_id,
                        )
                    if not host_matches_domain(next_host, FlipkartReviewExtractor.allowed_domains):
                        raise UnsafeRedirectError(
                            f"The URL redirected to an unrelated domain ('{next_host}') outside Flipkart's supported domains and was rejected for safety.",
                            platform=cls.platform_id,
                        )
                    current_url = next_url
                    continue
                raise_if_access_restricted(
                    resp.status_code,
                    str(resp.url),
                    resp.text or "",
                    cls.platform_name,
                    cls.platform_id,
                )
                return str(resp.url)
            return current_url
        finally:
            if owns_client:
                http_client.close()

    @classmethod
    def normalize_dataset_items(
        cls,
        raw_items: Any,
        *,
        fallback_product_id: str,
    ) -> Tuple[List[Dict[str, object]], Dict[str, Any]]:
        """
        Normalize raw dataset items returned by `omkar-cloud/flipkart-reviews-scraper`
        into ReviewShield's unified review format without fabricating missing metadata.
        """
        from app.extractors.flipkart import FlipkartReviewExtractor

        if not isinstance(raw_items, list):
            raise PlatformExtractionError(
                "Apify dataset response had unexpected format (expected a JSON array of items).",
                error_code="extraction_error",
                status_code=502,
                platform=cls.platform_id,
            )

        normalized: List[Dict[str, object]] = []
        seen_explicit_ids = set()
        seen_fallback_keys = set()
        malformed_skipped = 0
        duplicates_removed = 0
        product_title = ""
        product_url = ""

        for idx, item in enumerate(raw_items, start=1):
            if not isinstance(item, dict):
                malformed_skipped += 1
                continue

            if item.get("is_aggregate_rating") or item.get("type") in ("aggregate_rating", "seller_rating"):
                malformed_skipped += 1
                continue

            if not product_title and isinstance(item.get("product_title"), str):
                product_title = " ".join(item["product_title"].split())
            if not product_url and isinstance(item.get("product_url"), str):
                product_url = item["product_url"].strip()

            title_raw = (
                item.get("title")
                if item.get("title") is not None
                else (
                    item.get("review_title")
                    or item.get("reviewTitle")
                    or item.get("headline")
                    or item.get("summary")
                )
            )
            title = " ".join(str(title_raw or "").split())

            body_raw = None
            for body_key in (
                "text",
                "review_text",
                "reviewText",
                "reviewBody",
                "body",
                "content",
                "comment",
                "review",
                "description",
                "feedback",
            ):
                if item.get(body_key) is not None and str(item.get(body_key)).strip():
                    body_raw = item.get(body_key)
                    break
            body = " ".join(str(body_raw or "").split())
            if not FlipkartReviewExtractor._is_meaningful_review_text(title, body):
                malformed_skipped += 1
                continue

            raw_rid = (
                item.get("review_id")
                if item.get("review_id") is not None
                else (item.get("id") if item.get("id") is not None else item.get("reviewId"))
            )
            explicit_rid = str(raw_rid).strip() if raw_rid is not None and not isinstance(raw_rid, bool) else ""

            raw_rating = (
                item.get("rating")
                if item.get("rating") is not None
                else (item.get("stars") if item.get("stars") is not None else item.get("score"))
            )
            rating = None if isinstance(raw_rating, bool) else parse_rating_value(raw_rating, default=None)
            author_raw = (
                item.get("author")
                if item.get("author") is not None
                else (
                    item.get("reviewer_name")
                    or item.get("authorName")
                    or item.get("reviewerName")
                    or item.get("userName")
                )
            )
            reviewer_name = (
                " ".join(str(author_raw).split())
                if author_raw is not None and not isinstance(author_raw, bool)
                else ""
            )
            raw_reviewer_id = item.get("reviewer_id") if item.get("reviewer_id") is not None else item.get("reviewerId")
            reviewer_id = (
                str(raw_reviewer_id).strip()
                if raw_reviewer_id is not None and not isinstance(raw_reviewer_id, bool)
                else ""
            )

            raw_date = (
                item.get("date")
                if item.get("date") is not None
                else (
                    item.get("review_date")
                    or item.get("created_at")
                    or item.get("createdAt")
                    or item.get("reviewDate")
                )
            )
            review_date = normalize_date_str(str(raw_date)) if raw_date is not None and not isinstance(raw_date, bool) else ""

            vp_raw = item.get("verified_purchase")
            if vp_raw is None:
                vp_raw = item.get("is_certified_buyer")
            if vp_raw is None:
                vp_raw = item.get("certified_buyer")
            if vp_raw is None:
                vp_raw = item.get("verifiedPurchase")
            verified_purchase = normalize_verified_purchase(vp_raw)

            raw_helpful = (
                item.get("helpful_votes")
                if item.get("helpful_votes") is not None
                else (item.get("helpfulCount") if item.get("helpfulCount") is not None else item.get("likes"))
            )
            helpful_votes = None if isinstance(raw_helpful, bool) else parse_helpful_votes(raw_helpful)

            item_pid_raw = item.get("product_id")
            item_pid = (
                str(item_pid_raw).strip()
                if item_pid_raw is not None and not isinstance(item_pid_raw, bool) and str(item_pid_raw).strip()
                else fallback_product_id
            )

            if explicit_rid:
                if explicit_rid in seen_explicit_ids:
                    duplicates_removed += 1
                    continue
                seen_explicit_ids.add(explicit_rid)
                rev_id = explicit_rid
            else:
                fallback_key = (title, body[:120], reviewer_name, review_date, rating)
                if fallback_key in seen_fallback_keys:
                    duplicates_removed += 1
                    continue
                seen_fallback_keys.add(fallback_key)
                rev_id = f"fk_apify_{item_pid}_{idx}"

            normalized.append(
                build_normalized_review(
                    review_id=rev_id,
                    review_title=title,
                    review_text=body,
                    rating=rating,
                    reviewer_name=reviewer_name,
                    reviewer_id=reviewer_id,
                    review_date=review_date,
                    verified_purchase=verified_purchase,
                    helpful_votes=helpful_votes,
                    source_platform=cls.platform_id,
                    product_id=item_pid,
                )
            )

        meta = {
            "product_title": product_title,
            "product_url": product_url,
            "raw_count": len(raw_items),
            "malformed_skipped": malformed_skipped,
            "duplicates_removed": duplicates_removed,
        }
        return normalized, meta

    def check_account_limits(
        self,
        *,
        api_token: Optional[str] = None,
        timeout_seconds: float = 15.0,
        client: Optional[httpx.Client] = None,
    ) -> Dict[str, Any]:
        """Read-only check of Apify monthly usage & available credits (`GET /v2/users/me/limits`)."""
        token = (api_token or get_secret_value("APIFY_API_TOKEN")).strip()
        if not token:
            raise PlatformAccessRestrictedError(
                "APIFY_API_TOKEN is not configured.",
                platform=self.platform_id,
                restriction_type="authentication_required",
            )
        owns_client = client is None
        http_client = client or httpx.Client(timeout=timeout_seconds, follow_redirects=False)
        try:
            resp = http_client.get(
                f"{self.api_base_url}/users/me/limits",
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )
            if resp.status_code == 401:
                raise PlatformAccessRestrictedError(
                    "Apify API authentication failed while checking account limits (HTTP 401).",
                    platform=self.platform_id,
                    restriction_type="authentication_required",
                )
            if resp.status_code >= 400:
                raise PlatformRequestError(
                    sanitize_text(f"Apify account limits check returned HTTP {resp.status_code}.", extra_secrets=(token,)),
                    platform=self.platform_id,
                    status_code=502,
                )
            payload = resp.json()
            data = payload.get("data") if isinstance(payload, dict) else {}
            limits = data.get("limits") if isinstance(data, dict) else {}
            current = data.get("current") if isinstance(data, dict) else {}
            max_usd = limits.get("maxMonthlyUsageUsd")
            used_usd = current.get("monthlyUsageUsd")
            remaining_usd = (
                round(float(max_usd) - float(used_usd), 4)
                if isinstance(max_usd, (int, float)) and isinstance(used_usd, (int, float))
                else None
            )
            return {
                "monthly_usage_cycle": data.get("monthlyUsageCycle"),
                "max_monthly_usage_usd": max_usd,
                "current_monthly_usage_usd": used_usd,
                "remaining_monthly_credits_usd": remaining_usd,
                "max_concurrent_actor_jobs": limits.get("maxConcurrentActorJobs"),
            }
        except httpx.TimeoutException as exc:
            raise PlatformTimeoutError(
                "Timed out checking Apify account credit limits.",
                platform=self.platform_id,
            ) from exc
        except httpx.RequestError as exc:
            raise PlatformRequestError(
                sanitize_text(
                    f"Unable to reach Apify account limits endpoint ({exc.__class__.__name__}).",
                    extra_secrets=(token,),
                ),
                platform=self.platform_id,
                status_code=502,
            ) from exc
        finally:
            if owns_client:
                http_client.close()

    @staticmethod
    def _build_diagnostics(
        *,
        outcome: str,
        actor_id: str,
        actor_run_status: str,
        dataset_retrieval_status: str,
        product_id: Optional[str],
        started_at: float,
        dataset_id: Optional[str] = None,
        dataset_item_count: Optional[int] = None,
        normalized_review_count: int = 0,
        malformed_skipped: int = 0,
        duplicates_removed: int = 0,
        review_limit_applied: Optional[int] = None,
        error_category: Optional[str] = None,
        secret_to_redact: str = "",
    ) -> Dict[str, Any]:
        duration_ms = round(max(0.0, (time.perf_counter() - started_at) * 1000.0), 1)
        extras = (secret_to_redact,) if secret_to_redact else ()
        return {
            "outcome": outcome,
            "actor_id": sanitize_text(actor_id, extra_secrets=extras),
            "actor_run_status": sanitize_text(actor_run_status, extra_secrets=extras),
            "dataset_id": sanitize_text(dataset_id, extra_secrets=extras) if dataset_id else None,
            "dataset_retrieval_status": dataset_retrieval_status,
            "dataset_item_count": dataset_item_count,
            "normalized_review_count": normalized_review_count,
            "malformed_skipped": malformed_skipped,
            "duplicates_removed": duplicates_removed,
            "review_limit_applied": review_limit_applied,
            "product_id": product_id,
            "extraction_duration_ms": duration_ms,
            "error_category": error_category,
        }

    def fetch_reviews(
        self,
        product_url_or_id: str,
        *,
        api_token: Optional[str] = None,
        actor_id: Optional[str] = None,
        sort_by: str = "most_helpful",
        max_reviews_per_product: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        client: Optional[httpx.Client] = None,
    ) -> Dict[str, object]:
        """
        Invoke `omkar-cloud/flipkart-reviews-scraper` via official Apify API v2
        (`POST /v2/acts/{actorId}/run-sync-get-dataset-items`), fetch dataset items,
        and normalize them into ReviewShield's unified review format with explicit
        zero-review and failure diagnostics.
        """
        started_at = time.perf_counter()
        token = (api_token or get_secret_value("APIFY_API_TOKEN")).strip()
        if not token:
            diag = self._build_diagnostics(
                outcome=OUTCOME_EXTRACTION_BLOCKED,
                actor_id=(actor_id or self.default_actor_id),
                actor_run_status="NOT_STARTED",
                dataset_retrieval_status="NOT_REACHED",
                product_id=None,
                started_at=started_at,
                error_category="api_credential_missing",
            )
            raise PlatformExtractionError(
                "APIFY_API_TOKEN is not configured for Apify Flipkart review retrieval.",
                error_code="api_credential_missing",
                status_code=503,
                platform=self.platform_id,
                required_env_var="APIFY_API_TOKEN",
                outcome=OUTCOME_EXTRACTION_BLOCKED,
                diagnostics=diag,
            )

        actor_path_id = resolve_actor_path_id(actor_id or self.default_actor_id)
        actor_display_id = actor_path_id.replace("~", "/")
        eff_timeout = float(timeout_seconds if timeout_seconds is not None else self.default_timeout_seconds)

        owns_client = client is None
        http_client = client or httpx.Client(
            timeout=eff_timeout,
            follow_redirects=False,
            headers=DEFAULT_HTTP_HEADERS,
        )
        try:
            try:
                target = self.resolve_flipkart_target(
                    product_url_or_id,
                    client=http_client,
                    timeout_seconds=min(eff_timeout, 15.0),
                )
            except (InvalidProductUrlError, InvalidIdentifierError, UnsafeRedirectError) as url_exc:
                url_exc.outcome = OUTCOME_INVALID_PRODUCT_URL
                url_exc.diagnostics = self._build_diagnostics(
                    outcome=OUTCOME_INVALID_PRODUCT_URL,
                    actor_id=actor_display_id,
                    actor_run_status="NOT_STARTED",
                    dataset_retrieval_status="NOT_REACHED",
                    product_id=None,
                    started_at=started_at,
                    error_category=url_exc.error_code,
                    secret_to_redact=token,
                )
                raise

            payload = self.build_actor_input(
                [target["apify_product_arg"]],
                sort_by=sort_by,
                max_reviews_per_product=max_reviews_per_product,
            )
            bounded_limit = payload["maxReviewsPerProduct"]
            endpoint = f"{self.api_base_url}/acts/{actor_path_id}/run-sync-get-dataset-items"

            logger.info(
                "Calling Apify Actor %s for Flipkart product %s (maxReviewsPerProduct=%d)",
                actor_display_id,
                target["product_id"],
                bounded_limit,
            )

            try:
                resp = http_client.post(
                    endpoint,
                    params={
                        "clean": "true",
                        "format": "json",
                        "limit": bounded_limit,
                    },
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/json",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
            except httpx.TimeoutException as exc:
                diag = self._build_diagnostics(
                    outcome=OUTCOME_ACTOR_FAILED,
                    actor_id=actor_display_id,
                    actor_run_status="TIMED-OUT",
                    dataset_retrieval_status="NOT_REACHED",
                    product_id=target["product_id"],
                    started_at=started_at,
                    review_limit_applied=bounded_limit,
                    error_category="actor_timeout",
                    secret_to_redact=token,
                )
                timeout_err = PlatformTimeoutError(
                    "The request to Apify Flipkart review Actor timed out.",
                    platform=self.platform_id,
                )
                timeout_err.outcome = OUTCOME_ACTOR_FAILED
                timeout_err.diagnostics = diag
                raise timeout_err from exc
            except httpx.RequestError as exc:
                diag = self._build_diagnostics(
                    outcome=OUTCOME_ACTOR_FAILED,
                    actor_id=actor_display_id,
                    actor_run_status="REQUEST_ERROR",
                    dataset_retrieval_status="NOT_REACHED",
                    product_id=target["product_id"],
                    started_at=started_at,
                    review_limit_applied=bounded_limit,
                    error_category="network_error",
                    secret_to_redact=token,
                )
                req_err = PlatformRequestError(
                    sanitize_text(
                        f"Unable to reach Apify API ({exc.__class__.__name__}).",
                        extra_secrets=(token,),
                    ),
                    platform=self.platform_id,
                    status_code=502,
                )
                req_err.outcome = OUTCOME_ACTOR_FAILED
                req_err.diagnostics = diag
                raise req_err from exc

            run_status_hdr = (resp.headers.get("x-apify-run-status") or "").strip().upper()
            dataset_id_hdr = (resp.headers.get("x-apify-dataset-id") or "").strip() or None

            if resp.status_code == 401:
                diag = self._build_diagnostics(
                    outcome=OUTCOME_EXTRACTION_BLOCKED,
                    actor_id=actor_display_id,
                    actor_run_status=run_status_hdr or "BLOCKED",
                    dataset_id=dataset_id_hdr,
                    dataset_retrieval_status="NOT_REACHED",
                    product_id=target["product_id"],
                    started_at=started_at,
                    review_limit_applied=bounded_limit,
                    error_category="authentication_required",
                    secret_to_redact=token,
                )
                err = PlatformAccessRestrictedError(
                    "Apify API rejected credentials (HTTP 401). Verify APIFY_API_TOKEN.",
                    platform=self.platform_id,
                    product={"product_id": target["product_id"]},
                    restriction_type="authentication_required",
                )
                err.outcome = OUTCOME_EXTRACTION_BLOCKED
                err.diagnostics = diag
                raise err
            if resp.status_code == 402:
                diag = self._build_diagnostics(
                    outcome=OUTCOME_EXTRACTION_BLOCKED,
                    actor_id=actor_display_id,
                    actor_run_status=run_status_hdr or "BLOCKED",
                    dataset_id=dataset_id_hdr,
                    dataset_retrieval_status="NOT_REACHED",
                    product_id=target["product_id"],
                    started_at=started_at,
                    review_limit_applied=bounded_limit,
                    error_category="credits_exhausted",
                    secret_to_redact=token,
                )
                err = PlatformAccessRestrictedError(
                    "Apify account usage limit or available credits exceeded (HTTP 402). Check Apify billing limits or use CSV/XLSX fallback.",
                    platform=self.platform_id,
                    product={"product_id": target["product_id"]},
                    restriction_type="access_restricted",
                )
                err.outcome = OUTCOME_EXTRACTION_BLOCKED
                err.diagnostics = diag
                raise err
            if resp.status_code == 403:
                diag = self._build_diagnostics(
                    outcome=OUTCOME_EXTRACTION_BLOCKED,
                    actor_id=actor_display_id,
                    actor_run_status=run_status_hdr or "BLOCKED",
                    dataset_id=dataset_id_hdr,
                    dataset_retrieval_status="NOT_REACHED",
                    product_id=target["product_id"],
                    started_at=started_at,
                    review_limit_applied=bounded_limit,
                    error_category="http_403",
                    secret_to_redact=token,
                )
                err = PlatformAccessRestrictedError(
                    "Apify API denied access to the requested Actor or resource (HTTP 403).",
                    platform=self.platform_id,
                    product={"product_id": target["product_id"]},
                    restriction_type="http_403",
                )
                err.outcome = OUTCOME_EXTRACTION_BLOCKED
                err.diagnostics = diag
                raise err
            if resp.status_code == 404:
                diag = self._build_diagnostics(
                    outcome=OUTCOME_ACTOR_FAILED,
                    actor_id=actor_display_id,
                    actor_run_status=run_status_hdr or "NOT_FOUND",
                    dataset_id=dataset_id_hdr,
                    dataset_retrieval_status="NOT_REACHED",
                    product_id=target["product_id"],
                    started_at=started_at,
                    review_limit_applied=bounded_limit,
                    error_category="actor_not_found",
                    secret_to_redact=token,
                )
                raise PlatformExtractionError(
                    f"Configured Apify Actor '{actor_display_id}' was not found (HTTP 404).",
                    error_code="extraction_error",
                    status_code=502,
                    platform=self.platform_id,
                    outcome=OUTCOME_ACTOR_FAILED,
                    diagnostics=diag,
                )
            if resp.status_code == 408:
                diag = self._build_diagnostics(
                    outcome=OUTCOME_ACTOR_FAILED,
                    actor_id=actor_display_id,
                    actor_run_status=run_status_hdr or "TIMED-OUT",
                    dataset_id=dataset_id_hdr,
                    dataset_retrieval_status="NOT_REACHED",
                    product_id=target["product_id"],
                    started_at=started_at,
                    review_limit_applied=bounded_limit,
                    error_category="actor_timeout",
                    secret_to_redact=token,
                )
                t_err = PlatformTimeoutError(
                    "Apify synchronous Actor execution timed out (HTTP 408).",
                    platform=self.platform_id,
                )
                t_err.outcome = OUTCOME_ACTOR_FAILED
                t_err.diagnostics = diag
                raise t_err
            if resp.status_code == 429:
                diag = self._build_diagnostics(
                    outcome=OUTCOME_EXTRACTION_BLOCKED,
                    actor_id=actor_display_id,
                    actor_run_status=run_status_hdr or "RATE_LIMITED",
                    dataset_id=dataset_id_hdr,
                    dataset_retrieval_status="NOT_REACHED",
                    product_id=target["product_id"],
                    started_at=started_at,
                    review_limit_applied=bounded_limit,
                    error_category="rate_limited",
                    secret_to_redact=token,
                )
                r_err = PlatformRateLimitError(
                    "Apify API rate limit exceeded (HTTP 429). Please wait before retrying.",
                    platform=self.platform_id,
                    product={"product_id": target["product_id"]},
                )
                r_err.outcome = OUTCOME_EXTRACTION_BLOCKED
                r_err.diagnostics = diag
                raise r_err
            if resp.status_code >= 400:
                if run_status_hdr == "SUCCEEDED":
                    diag = self._build_diagnostics(
                        outcome=OUTCOME_DATASET_RETRIEVAL_FAILED,
                        actor_id=actor_display_id,
                        actor_run_status="SUCCEEDED",
                        dataset_id=dataset_id_hdr,
                        dataset_retrieval_status="FAILED",
                        product_id=target["product_id"],
                        started_at=started_at,
                        review_limit_applied=bounded_limit,
                        error_category=f"dataset_http_{resp.status_code}",
                        secret_to_redact=token,
                    )
                    raise PlatformExtractionError(
                        sanitize_text(
                            f"Apify Actor succeeded, but dataset retrieval failed (HTTP {resp.status_code}).",
                            extra_secrets=(token,),
                        ),
                        error_code="dataset_retrieval_failed",
                        status_code=502,
                        platform=self.platform_id,
                        outcome=OUTCOME_DATASET_RETRIEVAL_FAILED,
                        diagnostics=diag,
                    )
                diag = self._build_diagnostics(
                    outcome=OUTCOME_ACTOR_FAILED,
                    actor_id=actor_display_id,
                    actor_run_status=run_status_hdr or f"HTTP_{resp.status_code}",
                    dataset_id=dataset_id_hdr,
                    dataset_retrieval_status="NOT_REACHED",
                    product_id=target["product_id"],
                    started_at=started_at,
                    review_limit_applied=bounded_limit,
                    error_category=f"actor_http_{resp.status_code}",
                    secret_to_redact=token,
                )
                err = PlatformRequestError(
                    sanitize_text(
                        f"Apify API returned HTTP {resp.status_code}.",
                        extra_secrets=(token,),
                    ),
                    platform=self.platform_id,
                    status_code=502,
                )
                err.outcome = OUTCOME_ACTOR_FAILED
                err.diagnostics = diag
                raise err

            try:
                raw_json = resp.json()
            except Exception as exc:
                failure_outcome = (
                    OUTCOME_DATASET_RETRIEVAL_FAILED if run_status_hdr == "SUCCEEDED" else OUTCOME_INVALID_ACTOR_RESPONSE
                )
                diag = self._build_diagnostics(
                    outcome=failure_outcome,
                    actor_id=actor_display_id,
                    actor_run_status=run_status_hdr or "INVALID_JSON",
                    dataset_id=dataset_id_hdr,
                    dataset_retrieval_status="FAILED" if run_status_hdr == "SUCCEEDED" else "INVALID_FORMAT",
                    product_id=target["product_id"],
                    started_at=started_at,
                    review_limit_applied=bounded_limit,
                    error_category="invalid_json",
                    secret_to_redact=token,
                )
                raise PlatformExtractionError(
                    "Apify API returned invalid JSON.",
                    error_code="dataset_retrieval_failed"
                    if failure_outcome == OUTCOME_DATASET_RETRIEVAL_FAILED
                    else "invalid_actor_response",
                    status_code=502,
                    platform=self.platform_id,
                    outcome=failure_outcome,
                    diagnostics=diag,
                ) from exc

            actor_run_status = run_status_hdr or "SUCCEEDED"
            dataset_id = dataset_id_hdr
            raw_items: Any = raw_json

            if isinstance(raw_json, dict):
                if isinstance(raw_json.get("error"), dict):
                    err_obj = raw_json["error"]
                    err_type = str(err_obj.get("type") or "").strip().lower()
                    err_msg = sanitize_text(
                        str(err_obj.get("message") or "Apify Actor returned an error payload."),
                        extra_secrets=(token,),
                    )
                    is_ds_err = "dataset" in err_type or "dataset" in err_msg.lower()
                    err_outcome = OUTCOME_DATASET_RETRIEVAL_FAILED if is_ds_err else OUTCOME_ACTOR_FAILED
                    diag = self._build_diagnostics(
                        outcome=err_outcome,
                        actor_id=actor_display_id,
                        actor_run_status=actor_run_status if is_ds_err else "FAILED",
                        dataset_id=dataset_id,
                        dataset_retrieval_status="FAILED" if is_ds_err else "NOT_REACHED",
                        product_id=target["product_id"],
                        started_at=started_at,
                        review_limit_applied=bounded_limit,
                        error_category="dataset_error" if is_ds_err else "actor_error",
                        secret_to_redact=token,
                    )
                    raise PlatformExtractionError(
                        err_msg,
                        error_code="dataset_retrieval_failed" if is_ds_err else "actor_failed",
                        status_code=502,
                        platform=self.platform_id,
                        outcome=err_outcome,
                        diagnostics=diag,
                    )

                run_data = raw_json.get("data")
                if isinstance(run_data, dict):
                    actor_run_status = str(run_data.get("status") or actor_run_status).strip().upper()
                    dataset_id = str(run_data.get("defaultDatasetId") or dataset_id or "").strip() or None
                    if actor_run_status in ("FAILED", "ABORTED", "TIMED-OUT", "TIMED_OUT"):
                        diag = self._build_diagnostics(
                            outcome=OUTCOME_ACTOR_FAILED,
                            actor_id=actor_display_id,
                            actor_run_status=actor_run_status,
                            dataset_id=dataset_id,
                            dataset_retrieval_status="NOT_REACHED",
                            product_id=target["product_id"],
                            started_at=started_at,
                            review_limit_applied=bounded_limit,
                            error_category=f"actor_{actor_run_status.lower()}",
                            secret_to_redact=token,
                        )
                        raise PlatformExtractionError(
                            f"Apify Actor run did not succeed (status: {actor_run_status}). Please retry manually or upload CSV/XLSX reviews.",
                            error_code="actor_failed",
                            status_code=502,
                            platform=self.platform_id,
                            outcome=OUTCOME_ACTOR_FAILED,
                            diagnostics=diag,
                        )
                    if actor_run_status == "SUCCEEDED":
                        if not dataset_id:
                            diag = self._build_diagnostics(
                                outcome=OUTCOME_DATASET_RETRIEVAL_FAILED,
                                actor_id=actor_display_id,
                                actor_run_status=actor_run_status,
                                dataset_id=None,
                                dataset_retrieval_status="FAILED",
                                product_id=target["product_id"],
                                started_at=started_at,
                                review_limit_applied=bounded_limit,
                                error_category="missing_dataset_id",
                                secret_to_redact=token,
                            )
                            raise PlatformExtractionError(
                                "Apify Actor succeeded, but no dataset ID was returned to retrieve reviews.",
                                error_code="dataset_retrieval_failed",
                                status_code=502,
                                platform=self.platform_id,
                                outcome=OUTCOME_DATASET_RETRIEVAL_FAILED,
                                diagnostics=diag,
                            )
                        ds_endpoint = f"{self.api_base_url}/datasets/{dataset_id}/items"
                        try:
                            ds_resp = http_client.get(
                                ds_endpoint,
                                params={"clean": "true", "format": "json", "limit": bounded_limit},
                                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                            )
                            if ds_resp.status_code >= 400:
                                raise RuntimeError(f"HTTP {ds_resp.status_code}")
                            raw_items = ds_resp.json()
                            if not isinstance(raw_items, list):
                                raise ValueError("Expected JSON array from dataset items endpoint")
                        except Exception as ds_exc:
                            diag = self._build_diagnostics(
                                outcome=OUTCOME_DATASET_RETRIEVAL_FAILED,
                                actor_id=actor_display_id,
                                actor_run_status=actor_run_status,
                                dataset_id=dataset_id,
                                dataset_retrieval_status="FAILED",
                                product_id=target["product_id"],
                                started_at=started_at,
                                review_limit_applied=bounded_limit,
                                error_category="dataset_fetch_failed",
                                secret_to_redact=token,
                            )
                            raise PlatformExtractionError(
                                sanitize_text(
                                    f"Apify Actor finished, but retrieving dataset items failed ({ds_exc.__class__.__name__}).",
                                    extra_secrets=(token,),
                                ),
                                error_code="dataset_retrieval_failed",
                                status_code=502,
                                platform=self.platform_id,
                                outcome=OUTCOME_DATASET_RETRIEVAL_FAILED,
                                diagnostics=diag,
                            ) from ds_exc
                    else:
                        diag = self._build_diagnostics(
                            outcome=OUTCOME_INVALID_ACTOR_RESPONSE,
                            actor_id=actor_display_id,
                            actor_run_status=actor_run_status,
                            dataset_id=dataset_id,
                            dataset_retrieval_status="INVALID_FORMAT",
                            product_id=target["product_id"],
                            started_at=started_at,
                            review_limit_applied=bounded_limit,
                            error_category="unexpected_run_payload",
                            secret_to_redact=token,
                        )
                        raise PlatformExtractionError(
                            f"Apify API returned unexpected run payload status '{actor_run_status}'.",
                            error_code="invalid_actor_response",
                            status_code=502,
                            platform=self.platform_id,
                            outcome=OUTCOME_INVALID_ACTOR_RESPONSE,
                            diagnostics=diag,
                        )
                else:
                    diag = self._build_diagnostics(
                        outcome=OUTCOME_INVALID_ACTOR_RESPONSE,
                        actor_id=actor_display_id,
                        actor_run_status=actor_run_status,
                        dataset_id=dataset_id,
                        dataset_retrieval_status="INVALID_FORMAT",
                        product_id=target["product_id"],
                        started_at=started_at,
                        review_limit_applied=bounded_limit,
                        error_category="unexpected_response_shape",
                        secret_to_redact=token,
                    )
                    raise PlatformExtractionError(
                        "Apify dataset response had unexpected format (expected a JSON array of items).",
                        error_code="invalid_actor_response",
                        status_code=502,
                        platform=self.platform_id,
                        outcome=OUTCOME_INVALID_ACTOR_RESPONSE,
                        diagnostics=diag,
                    )

            if not isinstance(raw_items, list):
                diag = self._build_diagnostics(
                    outcome=OUTCOME_INVALID_ACTOR_RESPONSE,
                    actor_id=actor_display_id,
                    actor_run_status=actor_run_status,
                    dataset_id=dataset_id,
                    dataset_retrieval_status="INVALID_FORMAT",
                    product_id=target["product_id"],
                    started_at=started_at,
                    review_limit_applied=bounded_limit,
                    error_category="non_list_dataset",
                    secret_to_redact=token,
                )
                raise PlatformExtractionError(
                    "Apify dataset response had unexpected format (expected a JSON array of items).",
                    error_code="invalid_actor_response",
                    status_code=502,
                    platform=self.platform_id,
                    outcome=OUTCOME_INVALID_ACTOR_RESPONSE,
                    diagnostics=diag,
                )

            reviews, norm_meta = self.normalize_dataset_items(
                raw_items,
                fallback_product_id=target["product_id"],
            )
            if len(reviews) > bounded_limit:
                reviews = reviews[:bounded_limit]

            product_meta = {
                "product_id": target["product_id"],
                "domain": target["domain"],
                "url": norm_meta.get("product_url") or target["url"],
                "title": norm_meta.get("product_title") or f"Flipkart Product ({target['product_id']})",
            }

            raw_count = int(norm_meta.get("raw_count", 0))
            if not reviews and raw_count > 0:
                diag = self._build_diagnostics(
                    outcome=OUTCOME_INVALID_ACTOR_RESPONSE,
                    actor_id=actor_display_id,
                    actor_run_status=actor_run_status,
                    dataset_id=dataset_id,
                    dataset_retrieval_status="RETRIEVED",
                    dataset_item_count=raw_count,
                    normalized_review_count=0,
                    malformed_skipped=int(norm_meta.get("malformed_skipped", 0)),
                    duplicates_removed=int(norm_meta.get("duplicates_removed", 0)),
                    product_id=target["product_id"],
                    started_at=started_at,
                    review_limit_applied=bounded_limit,
                    error_category="unrecognized_or_malformed_items",
                    secret_to_redact=token,
                )
                logger.warning(
                    "Flipkart Apify response unusable: product=%s actor=%s raw_count=%d malformed_skipped=%d",
                    target["product_id"],
                    actor_display_id,
                    raw_count,
                    norm_meta.get("malformed_skipped", 0),
                )
                raise PlatformExtractionError(
                    f"Extraction service returned {raw_count} dataset item(s) for Flipkart product {target['product_id']}, "
                    "but none contained recognizable customer review fields. Please upload CSV/XLSX reviews instead.",
                    error_code="invalid_actor_response",
                    status_code=502,
                    platform=self.platform_id,
                    product=product_meta,
                    outcome=OUTCOME_INVALID_ACTOR_RESPONSE,
                    diagnostics=diag,
                )

            if not reviews:
                diag = self._build_diagnostics(
                    outcome=OUTCOME_SUCCESS_ZERO_REVIEWS,
                    actor_id=actor_display_id,
                    actor_run_status=actor_run_status,
                    dataset_id=dataset_id,
                    dataset_retrieval_status="EMPTY",
                    dataset_item_count=0,
                    normalized_review_count=0,
                    malformed_skipped=0,
                    duplicates_removed=0,
                    product_id=target["product_id"],
                    started_at=started_at,
                    review_limit_applied=bounded_limit,
                    error_category="zero_reviews_returned",
                    secret_to_redact=token,
                )
                logger.info(
                    "Flipkart Apify zero-review dataset: product=%s actor=%s run_status=%s duration_ms=%s",
                    target["product_id"],
                    actor_display_id,
                    actor_run_status,
                    diag["extraction_duration_ms"],
                )
                raise PlatformReviewsUnavailableError(
                    "No reviews were returned by the review extraction service for this product. "
                    "This does not necessarily mean the product has no customer reviews. "
                    "You can upload a CSV or XLSX file of reviews as a fallback.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                    outcome=OUTCOME_SUCCESS_ZERO_REVIEWS,
                    diagnostics=diag,
                )

            diag = self._build_diagnostics(
                outcome=OUTCOME_SUCCESS_WITH_REVIEWS,
                actor_id=actor_display_id,
                actor_run_status=actor_run_status,
                dataset_id=dataset_id,
                dataset_retrieval_status="RETRIEVED",
                dataset_item_count=raw_count,
                normalized_review_count=len(reviews),
                malformed_skipped=int(norm_meta.get("malformed_skipped", 0)),
                duplicates_removed=int(norm_meta.get("duplicates_removed", 0)),
                product_id=target["product_id"],
                started_at=started_at,
                review_limit_applied=bounded_limit,
                error_category=None,
                secret_to_redact=token,
            )

            return {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
                "access_mode": "third_party_provider",
                "provider": self.provider_name,
                "actor_id": actor_display_id,
                "outcome": OUTCOME_SUCCESS_WITH_REVIEWS,
                "diagnostics": diag,
                "limitations": (
                    f"Retrieved via Apify Actor '{actor_display_id}' (initial max {bounded_limit} reviews/product); "
                    "reviewer_id is preserved as null unless explicitly returned."
                ),
                "stats": norm_meta,
            }
        finally:
            if owns_client:
                http_client.close()
