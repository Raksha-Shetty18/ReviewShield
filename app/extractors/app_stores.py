import json
import re
from typing import Dict, List, Optional
from urllib.parse import parse_qs, urlparse

import httpx
from bs4 import BeautifulSoup

from app.extractors.base import (
    BaseReviewExtractor,
    DEFAULT_HTTP_HEADERS,
    InvalidIdentifierError,
    PlatformExtractionError,
    PlatformReviewsUnavailableError,
    build_normalized_review,
    extract_clean_html_title,
    extract_jsonld_product_and_reviews,
    get_env_credential,
    normalize_date_str,
    normalize_host,
    parse_helpful_votes,
    parse_rating_value,
    raise_if_access_restricted,
    safe_http_get,
    unix_timestamp_to_date,
)


class SteamReviewExtractor(BaseReviewExtractor):
    platform_id = "steam"
    platform_name = "Steam"
    platform_category = "app_store"
    allowed_domains = ("steampowered.com", "steamcommunity.com")
    required_env_var = "STEAM_API_KEY"  # Optional for higher rate limits

    _APPID_RE = re.compile(r"/app/(\d{2,10})(?:[/?#]|$)", re.IGNORECASE)

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        m = cls._APPID_RE.search(urlparse(url).path or "")
        return m.group(1) if m else None

    def extract(
        self,
        url: str,
        client: Optional[httpx.Client] = None,
        max_pages: int = 2,
        review_limit: Optional[int] = None,
    ) -> Dict[str, object]:
        cleaned_url = url.strip()
        appid = self.extract_product_id(cleaned_url)
        if not appid:
            raise InvalidIdentifierError(
                "No Steam App ID was found in this URL (expected /app/<appid>).",
                platform=self.platform_id,
            )

        try:
            eff_max_pages = max(1, min(int(max_pages if max_pages is not None else 2), 20))
        except (TypeError, ValueError):
            eff_max_pages = 2

        eff_limit: Optional[int] = None
        if review_limit is not None:
            try:
                parsed_limit = int(review_limit)
                if parsed_limit > 0:
                    eff_limit = parsed_limit
            except (TypeError, ValueError):
                eff_limit = None

        product_meta = {
            "product_id": appid,
            "domain": normalize_host(urlparse(cleaned_url).hostname),
            "url": cleaned_url,
            "source_page": f"https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/?appid={appid}",
        }

        owns_client = client is None
        http_client = client or httpx.Client(timeout=12.0, follow_redirects=True, headers=DEFAULT_HTTP_HEADERS)

        try:
            api_key = get_env_credential("STEAM_API_KEY")
            reviews: List[Dict[str, object]] = []
            seen_ids = set()
            cursor = "*"
            partial_notice: Optional[str] = None
            pages_fetched = 0

            for page_idx in range(eff_max_pages):
                if eff_limit is not None and len(reviews) >= eff_limit:
                    break

                remaining = (eff_limit - len(reviews)) if eff_limit is not None else 20
                per_page = min(100, max(1, remaining)) if eff_limit is not None else 20

                params = {
                    "input_json": json.dumps(
                        {
                            "appid": int(appid),
                            "filter": 1,
                            "languages": ["english"],
                            "review_type": 0,
                            "purchase_type": 1,
                            "num_per_page": per_page,
                            "cursor": cursor,
                        }
                    ),
                    "cursor": cursor,
                }
                if api_key:
                    params["key"] = api_key

                try:
                    resp = safe_http_get(
                        http_client,
                        "https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/",
                        self.allowed_domains,
                        self.platform_name,
                        self.platform_id,
                        params=params,
                    )
                    raise_if_access_restricted(
                        resp.status_code,
                        str(resp.url),
                        resp.text,
                        self.platform_name,
                        self.platform_id,
                        product=product_meta,
                    )
                    if resp.status_code >= 400:
                        raise PlatformExtractionError(
                            f"Steam API returned HTTP {resp.status_code}.",
                            error_code="request_error",
                            status_code=502,
                            platform=self.platform_id,
                        )

                    try:
                        payload = resp.json()
                    except Exception as exc:
                        raise PlatformExtractionError(
                            "Failed to parse Steam API JSON response.",
                            error_code="extraction_error",
                            status_code=422,
                            platform=self.platform_id,
                        ) from exc

                    if not isinstance(payload, dict):
                        raise PlatformExtractionError(
                            "Steam API returned a malformed non-object JSON payload.",
                            error_code="extraction_error",
                            status_code=422,
                            platform=self.platform_id,
                        )

                    response_data = payload.get("response") if "response" in payload else payload
                    if not isinstance(response_data, dict):
                        raise PlatformExtractionError(
                            "Steam API returned a malformed response structure.",
                            error_code="extraction_error",
                            status_code=422,
                            platform=self.platform_id,
                        )

                    if "success" in response_data and response_data.get("success") not in (1, True):
                        raise PlatformExtractionError(
                            "Steam API reported an unsuccessful response (success != 1).",
                            error_code="extraction_error",
                            status_code=422,
                            platform=self.platform_id,
                        )

                    raw_reviews = response_data.get("reviews")
                    if raw_reviews is not None and not isinstance(raw_reviews, list):
                        raise PlatformExtractionError(
                            "Steam API returned a malformed 'reviews' field.",
                            error_code="extraction_error",
                            status_code=422,
                            platform=self.platform_id,
                        )
                except PlatformExtractionError as exc:
                    if page_idx > 0 and len(reviews) > 0:
                        partial_notice = (
                            f"Stopped after {pages_fetched} page(s) with {len(reviews)} review(s) due to error on page "
                            f"{page_idx + 1}: {exc.message}"
                        )
                        break
                    raise

                pages_fetched += 1
                raw_reviews = raw_reviews or []
                if not raw_reviews:
                    break

                for idx, rev in enumerate(raw_reviews, start=1):
                    if not isinstance(rev, dict):
                        continue
                    rec_id = str(rev.get("recommendationid") or f"steam_{page_idx + 1}_{idx}")
                    if rec_id in seen_ids:
                        continue
                    seen_ids.add(rec_id)

                    body = " ".join(str(rev.get("review") or "").split())
                    if not body:
                        continue

                    voted_up = rev.get("voted_up")
                    rating = 5.0 if voted_up is True else (1.0 if voted_up is False else None)
                    author_obj = rev.get("author") if isinstance(rev.get("author"), dict) else {}
                    steamid = str(author_obj.get("steamid") or "").strip()
                    actual_name = str(author_obj.get("persona_name") or author_obj.get("name") or "").strip()

                    reviews.append(
                        build_normalized_review(
                            review_id=rec_id,
                            review_title="Recommended" if voted_up is True else ("Not Recommended" if voted_up is False else ""),
                            review_text=body,
                            rating=rating,
                            reviewer_name=actual_name,
                            reviewer_id=steamid,
                            review_date=unix_timestamp_to_date(rev.get("timestamp_created")),
                            verified_purchase=bool(rev.get("steam_purchase")) if "steam_purchase" in rev else None,
                            helpful_votes=parse_helpful_votes(rev.get("votes_up")),
                            source_platform=self.platform_id,
                            product_id=appid,
                        )
                    )
                    if eff_limit is not None and len(reviews) >= eff_limit:
                        break

                if eff_limit is not None and len(reviews) >= eff_limit:
                    break

                next_cursor = response_data.get("cursor")
                if not next_cursor or str(next_cursor) == cursor:
                    break
                cursor = str(next_cursor)

            if not reviews:
                raise PlatformReviewsUnavailableError(
                    f"No publicly accessible Steam reviews were found for App ID {appid}.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            # Best-effort app name lookup via official Store appdetails endpoint
            app_title = ""
            try:
                details_resp = safe_http_get(
                    http_client,
                    "https://store.steampowered.com/api/appdetails",
                    self.allowed_domains,
                    self.platform_name,
                    self.platform_id,
                    params={"appids": appid},
                )
                if details_resp.status_code == 200:
                    d_json = details_resp.json()
                    entry = (d_json.get(str(appid)) or {}) if isinstance(d_json, dict) else {}
                    if entry.get("success") and isinstance(entry.get("data"), dict):
                        app_title = str(entry["data"].get("name") or "")
            except Exception:
                app_title = ""

            product_meta["title"] = app_title or f"Steam App ({appid})"
            result: Dict[str, object] = {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
                "pages_fetched": pages_fetched,
            }
            if partial_notice:
                result["partial"] = True
                result["limitations"] = partial_notice
            return result
        finally:
            if owns_client:
                http_client.close()


class AppleAppStoreReviewExtractor(BaseReviewExtractor):
    platform_id = "apple_app_store"
    platform_name = "Apple App Store"
    platform_category = "app_store"
    allowed_domains = ("apps.apple.com", "itunes.apple.com")

    _APP_ID_RE = re.compile(r"/id(\d{5,15})(?:[/?#]|$)", re.IGNORECASE)
    _COUNTRY_RE = re.compile(r"^/([a-z]{2})/app/", re.IGNORECASE)

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        parsed = urlparse(url)
        m = cls._APP_ID_RE.search(parsed.path or "")
        if m:
            return m.group(1)
        qs = parse_qs(parsed.query)
        for v in qs.get("id") or []:
            if v.strip().isdigit():
                return v.strip()
        return None

    @classmethod
    def extract_country(cls, url: str) -> str:
        parsed = urlparse(url)
        m = cls._COUNTRY_RE.search(parsed.path or "")
        if m:
            return m.group(1).lower()
        qs = parse_qs(parsed.query)
        for key in ("cc", "country"):
            for val in qs.get(key) or []:
                clean = val.strip().lower()
                if re.fullmatch(r"[a-z]{2}", clean):
                    return clean
        return "us"

    def extract(
        self,
        url: str,
        client: Optional[httpx.Client] = None,
        max_pages: int = 2,
        review_limit: Optional[int] = None,
        country: Optional[str] = None,
    ) -> Dict[str, object]:
        cleaned_url = url.strip()
        app_id = self.extract_product_id(cleaned_url)
        if not app_id:
            raise InvalidIdentifierError(
                "No Apple App Store numeric App ID was found in this URL (expected /id<digits>).",
                platform=self.platform_id,
            )

        if country is not None:
            resolved_country = str(country).strip().lower()
            if not re.fullmatch(r"[a-z]{2}", resolved_country):
                raise InvalidIdentifierError(
                    f"Invalid Apple App Store country/storefront code '{country}' (expected 2-letter ISO code).",
                    platform=self.platform_id,
                )
        else:
            resolved_country = self.extract_country(cleaned_url)

        try:
            requested_pages = int(max_pages if max_pages is not None else 2)
        except (TypeError, ValueError):
            requested_pages = 2
        eff_max_pages = max(1, min(requested_pages, 10))

        eff_limit: Optional[int] = None
        if review_limit is not None:
            try:
                parsed_limit = int(review_limit)
                if parsed_limit > 0:
                    eff_limit = parsed_limit
            except (TypeError, ValueError):
                eff_limit = None

        first_endpoint = (
            f"https://itunes.apple.com/{resolved_country}/rss/customerreviews/"
            f"page=1/id={app_id}/sortBy=mostRecent/json"
        )
        product_meta = {
            "product_id": app_id,
            "storefront": resolved_country,
            "domain": normalize_host(urlparse(cleaned_url).hostname),
            "url": cleaned_url,
            "source_page": first_endpoint,
        }

        owns_client = client is None
        http_client = client or httpx.Client(timeout=12.0, follow_redirects=True, headers=DEFAULT_HTTP_HEADERS)

        try:
            reviews: List[Dict[str, object]] = []
            seen_ids = set()
            app_title = ""
            pages_fetched = 0
            partial_notice: Optional[str] = None

            for page in range(1, eff_max_pages + 1):
                if eff_limit is not None and len(reviews) >= eff_limit:
                    break

                endpoint = (
                    f"https://itunes.apple.com/{resolved_country}/rss/customerreviews/"
                    f"page={page}/id={app_id}/sortBy=mostRecent/json"
                )
                try:
                    resp = safe_http_get(
                        http_client,
                        endpoint,
                        self.allowed_domains,
                        self.platform_name,
                        self.platform_id,
                    )
                    if resp.status_code in (400, 404):
                        if page == 1:
                            raise PlatformReviewsUnavailableError(
                                f"Apple App Store reviews feed is unavailable for storefront '{resolved_country}' "
                                f"and App ID {app_id} (HTTP {resp.status_code}).",
                                platform=self.platform_id,
                                status_code=404,
                                product=product_meta,
                            )
                        break

                    raise_if_access_restricted(
                        resp.status_code,
                        str(resp.url),
                        resp.text,
                        self.platform_name,
                        self.platform_id,
                        product=product_meta,
                    )
                    if resp.status_code >= 400:
                        raise PlatformExtractionError(
                            f"Apple App Store RSS API returned HTTP {resp.status_code}.",
                            error_code="request_error",
                            status_code=502,
                            platform=self.platform_id,
                        )

                    try:
                        data = resp.json()
                    except Exception as exc:
                        raise PlatformExtractionError(
                            "Failed to parse Apple App Store JSON review feed.",
                            error_code="extraction_error",
                            status_code=422,
                            platform=self.platform_id,
                        ) from exc

                    if not isinstance(data, dict):
                        raise PlatformExtractionError(
                            "Apple App Store RSS API returned a malformed non-object JSON payload.",
                            error_code="extraction_error",
                            status_code=422,
                            platform=self.platform_id,
                        )

                    feed = data.get("feed")
                    if not isinstance(feed, dict):
                        raise PlatformExtractionError(
                            "Apple App Store RSS API returned a malformed 'feed' object.",
                            error_code="extraction_error",
                            status_code=422,
                            platform=self.platform_id,
                        )

                    raw_entries = feed.get("entry")
                    if raw_entries is None:
                        entries = []
                    elif isinstance(raw_entries, dict):
                        entries = [raw_entries]
                    elif isinstance(raw_entries, list):
                        entries = raw_entries
                    else:
                        raise PlatformExtractionError(
                            "Apple App Store RSS API returned a malformed 'entry' list.",
                            error_code="extraction_error",
                            status_code=422,
                            platform=self.platform_id,
                        )
                except PlatformExtractionError as exc:
                    if page > 1 and len(reviews) > 0:
                        partial_notice = (
                            f"Stopped after {pages_fetched} page(s) with {len(reviews)} review(s) due to error on page "
                            f"{page}: {exc.message}"
                        )
                        break
                    raise

                pages_fetched += 1
                if not entries:
                    break

                page_added = 0
                for idx, entry in enumerate(entries, start=1):
                    if not isinstance(entry, dict):
                        continue
                    # First entry in iTunes RSS feed may be app metadata (contains im:name, no im:rating/content)
                    if "im:rating" not in entry and "content" not in entry:
                        if not app_title:
                            app_name_obj = entry.get("im:name") if isinstance(entry.get("im:name"), dict) else {}
                            app_title = str(app_name_obj.get("label") or "")
                        continue

                    id_obj = entry.get("id") if isinstance(entry.get("id"), dict) else {}
                    rev_id = str(id_obj.get("label") or "").strip() or f"ios_p{page}_{idx}"
                    if rev_id in seen_ids:
                        continue
                    seen_ids.add(rev_id)

                    title_obj = entry.get("title") if isinstance(entry.get("title"), dict) else {}
                    content_obj = entry.get("content") if isinstance(entry.get("content"), dict) else {}
                    title = str(title_obj.get("label") or "")
                    body = str(content_obj.get("label") or "")
                    if not title.strip() and not body.strip():
                        continue

                    rating_obj = entry.get("im:rating") if isinstance(entry.get("im:rating"), dict) else {}
                    rating = parse_rating_value(rating_obj.get("label"), default=None)

                    author_obj = entry.get("author") if isinstance(entry.get("author"), dict) else {}
                    author_name_obj = author_obj.get("name") if isinstance(author_obj.get("name"), dict) else {}
                    author = str(author_name_obj.get("label") or "").strip()

                    updated_obj = entry.get("updated") if isinstance(entry.get("updated"), dict) else {}
                    date_str = normalize_date_str(updated_obj.get("label"))

                    vote_obj = entry.get("im:voteSum") if isinstance(entry.get("im:voteSum"), dict) else {}
                    helpful = parse_helpful_votes(vote_obj.get("label"))

                    reviews.append(
                        build_normalized_review(
                            review_id=rev_id,
                            review_title=title,
                            review_text=body,
                            rating=rating,
                            reviewer_name=author,
                            review_date=date_str,
                            verified_purchase=None,
                            helpful_votes=helpful,
                            source_platform=self.platform_id,
                            product_id=app_id,
                        )
                    )
                    page_added += 1
                    if eff_limit is not None and len(reviews) >= eff_limit:
                        break

                if eff_limit is not None and len(reviews) >= eff_limit:
                    break
                if page_added == 0:
                    break

            if not reviews:
                raise PlatformReviewsUnavailableError(
                    f"No publicly accessible Apple App Store reviews were found for App ID {app_id} "
                    f"(storefront '{resolved_country}').",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            product_meta["title"] = app_title or f"App Store App ({app_id})"
            result: Dict[str, object] = {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
                "pages_fetched": pages_fetched,
            }
            if partial_notice:
                result["partial"] = True
                result["limitations"] = partial_notice
            elif requested_pages > 10:
                result["limitations"] = (
                    "Apple public iTunes RSS feed supports at most 10 pages (~500 reviews) per storefront; "
                    "requested max_pages was capped at 10."
                )
            return result
        finally:
            if owns_client:
                http_client.close()


class GooglePlayReviewExtractor(BaseReviewExtractor):
    platform_id = "google_play"
    platform_name = "Google Play Store"
    platform_category = "app_store"
    allowed_domains = ("play.google.com",)

    _PKG_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+$")

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        qs = parse_qs(urlparse(url).query)
        for v in qs.get("id") or []:
            pkg = v.strip()
            if cls._PKG_RE.match(pkg):
                return pkg
        return None

    @classmethod
    def parse_html(cls, html: str, product_id: str) -> Dict[str, object]:
        if not html or not html.strip():
            raise PlatformExtractionError(
                "Received an empty response from Google Play Store.",
                error_code="extraction_error",
                status_code=422,
                platform=cls.platform_id,
            )

        soup = BeautifulSoup(html, "lxml")
        app_title = ""
        for sel in ('h1[itemprop="name"]', "h1 span", "h1"):
            el = soup.select_one(sel)
            if el:
                txt = " ".join(el.get_text(" ", strip=True).split())
                if txt:
                    app_title = txt
                    break

        jsonld_title, jsonld_reviews = extract_jsonld_product_and_reviews(
            soup, product_id=product_id, source_platform=cls.platform_id
        )
        if not app_title:
            app_title = jsonld_title or extract_clean_html_title(soup, suffixes=(r"\s*[-|]\s*Apps on Google Play.*$",))

        reviews: List[Dict[str, object]] = []
        seen = set()
        cards = soup.select('div[data-review-id], div.RHo1pe, [itemprop="review"]')
        for idx, card in enumerate(cards, start=1):
            body_el = card.select_one("div.h3YV2d, [itemprop='reviewBody'], span[jsname='bN97Pc']")
            author_el = card.select_one("div.X5PpBb, [itemprop='author']")
            date_el = card.select_one("span.bp9Aid, [itemprop='datePublished']")
            rating_el = card.select_one("div[aria-label*='stars'], [itemprop='ratingValue']")
            helpful_el = card.select_one("div.AJTPZc")

            body = " ".join(body_el.get_text(" ", strip=True).split()) if body_el else ""
            if not body:
                continue

            rev_id = str(card.get("data-review-id") or f"gp_{idx}")
            key = (rev_id, body[:80])
            if key in seen:
                continue
            seen.add(key)

            rating = None
            if rating_el:
                raw_rating = rating_el.get("content") or rating_el.get("aria-label") or rating_el.get_text(" ", strip=True)
                rating = parse_rating_value(raw_rating, default=None)

            reviews.append(
                build_normalized_review(
                    review_id=rev_id,
                    review_title="",
                    review_text=body,
                    rating=rating,
                    reviewer_name=author_el.get_text(" ", strip=True) if author_el else "",
                    review_date=normalize_date_str(
                        (date_el.get("content") or date_el.get_text(" ", strip=True)) if date_el else ""
                    ),
                    verified_purchase=None,
                    helpful_votes=parse_helpful_votes(helpful_el.get_text(" ", strip=True)) if helpful_el else None,
                    source_platform=cls.platform_id,
                    product_id=product_id,
                )
            )

        if not reviews and jsonld_reviews:
            reviews = jsonld_reviews

        return {"product_title": app_title, "reviews": reviews}

    def extract(self, url: str, client: Optional[httpx.Client] = None) -> Dict[str, object]:
        cleaned_url = url.strip()
        package_id = self.extract_product_id(cleaned_url)
        if not package_id:
            raise InvalidIdentifierError(
                "No valid Google Play package ID was found in this URL (expected ?id=com.example.app).",
                platform=self.platform_id,
            )

        public_url = f"https://play.google.com/store/apps/details?id={package_id}&hl=en&gl=us"
        product_meta = {
            "product_id": package_id,
            "domain": "play.google.com",
            "url": cleaned_url,
            "source_page": public_url,
        }

        owns_client = client is None
        http_client = client or httpx.Client(timeout=12.0, follow_redirects=True, headers=DEFAULT_HTTP_HEADERS)

        try:
            resp = safe_http_get(http_client, public_url, self.allowed_domains, self.platform_name, self.platform_id)
            if resp.status_code == 404:
                raise PlatformReviewsUnavailableError(
                    f"Google Play app listing not found (HTTP 404) for package '{package_id}'.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            raise_if_access_restricted(
                resp.status_code,
                str(resp.url),
                resp.text,
                self.platform_name,
                self.platform_id,
                product=product_meta,
            )

            if resp.status_code >= 400:
                raise PlatformExtractionError(
                    f"Google Play Store returned HTTP {resp.status_code}.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )

            parsed = self.parse_html(resp.text, product_id=package_id)
            reviews = list(parsed["reviews"])

            if not reviews:
                raise PlatformReviewsUnavailableError(
                    f"No publicly accessible review snippets were exposed on Google Play for '{package_id}'. "
                    "Google's official Android Publisher API is restricted to app owners; please use the CSV review upload fallback below.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            product_meta["title"] = parsed["product_title"] or f"Google Play App ({package_id})"
            return {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
            }
        finally:
            if owns_client:
                http_client.close()


class WordPressPluginReviewExtractor(BaseReviewExtractor):
    platform_id = "wordpress_plugins"
    platform_name = "WordPress.org Plugins"
    platform_category = "app_store"
    allowed_domains = ("wordpress.org",)

    _SLUG_RE = re.compile(r"/(?:plugins|support/plugin)/([a-z0-9-]+)(?:[/?#]|$)", re.IGNORECASE)
    _TOPIC_SLUG_RE = re.compile(r"/support/topic/([^/?#]+)", re.IGNORECASE)

    @classmethod
    def extract_product_id(cls, url: str) -> Optional[str]:
        m = cls._SLUG_RE.search(urlparse(url).path or "")
        return m.group(1).lower() if m else None

    @classmethod
    def _extract_card_id(cls, card, title_el, id_prefix: str, idx: int) -> str:
        dom_id = str(card.get("id") or "").strip()
        if dom_id:
            return dom_id
        if title_el is not None and title_el.name == "a":
            href = str(title_el.get("href") or "")
            m = cls._TOPIC_SLUG_RE.search(href)
            if m:
                return f"wp_topic_{m.group(1)}"
        return f"{id_prefix}_{idx}"

    @classmethod
    def parse_reviews_html(cls, html: str, slug: str, id_prefix: str = "wp") -> List[Dict[str, object]]:
        soup = BeautifulSoup(html, "lxml")
        reviews: List[Dict[str, object]] = []
        seen = set()

        # Supports both WordPress.org Plugin API sections.reviews HTML and support/plugin/<slug>/reviews/
        cards = soup.select("div.review, ul.bbp-topics li.topic, article.review")
        for idx, card in enumerate(cards, start=1):
            title_el = card.select_one("h4.review-title, a.bbp-topic-permalink, h3")
            body_el = card.select_one("div.review-body, div.bbp-topic-content, p")
            rating_el = card.select_one("div.wporg-ratings, span.rating-stars")
            author_el = card.select_one("span.reviewer-name, a.bbp-author-link, span.bbp-author-name")
            date_el = card.select_one("span.review-date, a[title], time")

            title = " ".join(title_el.get_text(" ", strip=True).split()) if title_el else ""
            body = " ".join(body_el.get_text(" ", strip=True).split()) if body_el else ""
            if not title and not body:
                continue
            key = (title.lower(), body[:120].lower())
            if key in seen:
                continue
            seen.add(key)

            rating = None
            if rating_el:
                raw_r = rating_el.get("data-rating") or rating_el.get("aria-label") or rating_el.get("title") or rating_el.get_text(" ", strip=True)
                rating = parse_rating_value(raw_r, default=None)

            date_raw = ""
            if date_el:
                date_raw = str(date_el.get("datetime") or date_el.get("title") or date_el.get_text(" ", strip=True) or "").strip()
                date_raw = re.sub(r"\s+at\s+\d{1,2}:\d{2}(?:\s*[ap]m)?$", "", date_raw, flags=re.IGNORECASE)

            author_text = " ".join(author_el.get_text(" ", strip=True).split()) if author_el else ""
            review_id = cls._extract_card_id(card, title_el, id_prefix=id_prefix, idx=idx)

            reviews.append(
                build_normalized_review(
                    review_id=review_id,
                    review_title=title,
                    review_text=body,
                    rating=rating,
                    reviewer_name=author_text,
                    review_date=normalize_date_str(date_raw),
                    verified_purchase=None,
                    helpful_votes=None,
                    source_platform=cls.platform_id,
                    product_id=slug,
                )
            )
        return reviews

    def extract(
        self,
        url: str,
        client: Optional[httpx.Client] = None,
        max_pages: int = 1,
        review_limit: Optional[int] = None,
    ) -> Dict[str, object]:
        cleaned_url = url.strip()
        slug = self.extract_product_id(cleaned_url)
        if not slug:
            raise InvalidIdentifierError(
                "No WordPress.org plugin slug was found in this URL (expected /plugins/<slug>/).",
                platform=self.platform_id,
            )

        try:
            requested_pages = int(max_pages if max_pages is not None else 1)
        except (TypeError, ValueError):
            requested_pages = 1
        eff_max_pages = max(1, min(requested_pages, 10))

        eff_limit: Optional[int] = None
        if review_limit is not None:
            try:
                parsed_limit = int(review_limit)
                if parsed_limit > 0:
                    eff_limit = parsed_limit
            except (TypeError, ValueError):
                eff_limit = None

        api_url = (
            f"https://api.wordpress.org/plugins/info/1.2/"
            f"?action=plugin_information&request[slug]={slug}&request[fields][reviews]=1"
        )
        product_meta = {
            "product_id": slug,
            "domain": "wordpress.org",
            "url": cleaned_url,
            "source_page": api_url,
        }

        owns_client = client is None
        http_client = client or httpx.Client(timeout=12.0, follow_redirects=True, headers=DEFAULT_HTTP_HEADERS)

        try:
            resp = safe_http_get(http_client, api_url, self.allowed_domains, self.platform_name, self.platform_id)
            if resp.status_code == 404:
                raise PlatformReviewsUnavailableError(
                    f"WordPress.org plugin '{slug}' not found (HTTP 404).",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            raise_if_access_restricted(
                resp.status_code,
                str(resp.url),
                resp.text,
                self.platform_name,
                self.platform_id,
                product=product_meta,
            )
            if resp.status_code >= 400:
                raise PlatformExtractionError(
                    f"WordPress.org Plugin Info API v1.2 returned HTTP {resp.status_code}.",
                    error_code="request_error",
                    status_code=502,
                    platform=self.platform_id,
                )

            try:
                data = resp.json()
            except Exception as exc:
                raise PlatformExtractionError(
                    "Failed to parse WordPress.org Plugin Info API v1.2 JSON response.",
                    error_code="extraction_error",
                    status_code=422,
                    platform=self.platform_id,
                ) from exc

            if not isinstance(data, dict):
                raise PlatformExtractionError(
                    "WordPress.org Plugin Info API v1.2 returned a malformed non-object JSON payload.",
                    error_code="extraction_error",
                    status_code=422,
                    platform=self.platform_id,
                )

            if data.get("error"):
                raise PlatformReviewsUnavailableError(
                    f"WordPress.org plugin '{slug}' returned API error: {data.get('error')}.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            plugin_title = str(data.get("name") or "")
            sections = data.get("sections")
            if sections is not None and not isinstance(sections, dict):
                raise PlatformExtractionError(
                    "WordPress.org Plugin Info API v1.2 returned malformed 'sections' data.",
                    error_code="extraction_error",
                    status_code=422,
                    platform=self.platform_id,
                )

            reviews: List[Dict[str, object]] = []
            seen_ids = set()
            seen_content = set()
            api_review_count = 0
            public_fallback_count = 0
            sources_used: List[str] = []
            partial_notice: Optional[str] = None
            pages_fetched = 0

            def _append_unique(candidates: List[Dict[str, object]]) -> int:
                added = 0
                for item in candidates:
                    rid = str(item.get("review_id") or "").strip()
                    ckey = (
                        str(item.get("review_title") or "").strip().lower(),
                        str(item.get("review_text") or "").strip()[:120].lower(),
                    )
                    if (rid and rid in seen_ids) or ckey in seen_content:
                        continue
                    if rid:
                        seen_ids.add(rid)
                    seen_content.add(ckey)
                    reviews.append(item)
                    added += 1
                    if eff_limit is not None and len(reviews) >= eff_limit:
                        break
                return added

            reviews_html = (sections or {}).get("reviews") or ""
            if isinstance(reviews_html, str) and reviews_html.strip():
                api_candidates = self.parse_reviews_html(reviews_html, slug=slug, id_prefix="wp_api")
                added_api = _append_unique(api_candidates)
                if added_api > 0:
                    api_review_count += added_api
                    sources_used.append("official_api")

            need_more_for_limit = eff_limit is None or len(reviews) < eff_limit
            should_fetch_public_pages = (
                (len(reviews) == 0) or (eff_max_pages > 1 and need_more_for_limit)
            )

            if should_fetch_public_pages:
                for page in range(1, eff_max_pages + 1):
                    if eff_limit is not None and len(reviews) >= eff_limit:
                        break
                    rev_page = (
                        f"https://wordpress.org/support/plugin/{slug}/reviews/"
                        if page == 1
                        else f"https://wordpress.org/support/plugin/{slug}/reviews/page/{page}/"
                    )
                    try:
                        rev_resp = safe_http_get(
                            http_client,
                            rev_page,
                            self.allowed_domains,
                            self.platform_name,
                            self.platform_id,
                        )
                        if rev_resp.status_code == 404:
                            break
                        raise_if_access_restricted(
                            rev_resp.status_code,
                            str(rev_resp.url),
                            rev_resp.text,
                            self.platform_name,
                            self.platform_id,
                            product=product_meta,
                        )
                        if rev_resp.status_code >= 400:
                            raise PlatformExtractionError(
                                f"WordPress.org support reviews page returned HTTP {rev_resp.status_code}.",
                                error_code="request_error",
                                status_code=502,
                                platform=self.platform_id,
                            )
                    except PlatformExtractionError as exc:
                        if len(reviews) > 0:
                            partial_notice = (
                                f"Retrieved {len(reviews)} review(s) before encountering an error on support page "
                                f"{page}: {exc.message}"
                            )
                            break
                        raise

                    pages_fetched += 1
                    page_candidates = self.parse_reviews_html(
                        rev_resp.text, slug=slug, id_prefix=f"wp_p{page}"
                    )
                    if not page_candidates:
                        break
                    added_html = _append_unique(page_candidates)
                    if added_html > 0:
                        public_fallback_count += added_html
                        if "permitted_public_html" not in sources_used:
                            sources_used.append("permitted_public_html")

            if not reviews:
                raise PlatformReviewsUnavailableError(
                    f"No publicly accessible reviews were found on WordPress.org for plugin '{slug}'.",
                    platform=self.platform_id,
                    status_code=404,
                    product=product_meta,
                )

            product_meta["title"] = plugin_title or f"WordPress Plugin ({slug})"
            if not sources_used:
                sources_used.append("official_api")

            limitations_parts: List[str] = []
            if api_review_count > 0 and public_fallback_count == 0:
                limitations_parts.append(
                    f"Retrieved {api_review_count} review(s) from Official WordPress.org Plugin Info API v1.2 (which surfaces the latest review slice, typically up to 10)."
                )
            elif api_review_count > 0 and public_fallback_count > 0:
                limitations_parts.append(
                    f"Retrieved {api_review_count} review(s) from Official WordPress.org Plugin Info API v1.2 and "
                    f"{public_fallback_count} additional historical review(s) via paginated permitted public HTML fallback."
                )
            elif public_fallback_count > 0:
                limitations_parts.append(
                    f"Official WordPress.org API v1.2 returned no embedded reviews; retrieved {public_fallback_count} review(s) via permitted public HTML fallback."
                )
            if partial_notice:
                limitations_parts.append(partial_notice)
            if requested_pages > 10:
                limitations_parts.append(
                    "WordPress.org support review pagination is capped at 10 pages per request."
                )

            result: Dict[str, object] = {
                "platform": self.platform_id,
                "platform_name": self.platform_name,
                "product": product_meta,
                "reviews": reviews,
                "sources_used": sources_used,
                "api_review_count": api_review_count,
                "public_fallback_review_count": public_fallback_count,
                "pages_fetched": pages_fetched,
            }
            if partial_notice:
                result["partial"] = True
            if limitations_parts:
                result["limitations"] = " ".join(limitations_parts)
            return result
        finally:
            if owns_client:
                http_client.close()
