"""Read public NIC rolling notices (legacy GePNIC and GePNIC 2X) and bounded Closing listings."""

from datetime import date, datetime, timedelta
from hashlib import sha256
from http.client import HTTPException
from http.cookiejar import CookieJar
import json
import re
import ssl
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urljoin, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPSHandler, ProxyHandler, Request, build_opener

from .institutional_candidates import equipment_signals
from .listings import ListingAdapter, stable_hash
from .nic_closing_form import close_within_week_fields, has_closing_scope, has_week_scope
from .nic_organisations import (
    ORGANISATIONS,
    classify_nic_html_block,
    fetch_organisation,
    organisation_pages,
)
from .nic_tender_fields import IST, TENDER_LABEL, listed_datetime
from .public_http import (
    HTML_LIMIT,
    RESPONSE_TIMEOUT,
    SOCKET_TIMEOUT,
    TLS_CONTEXT,
    USER_AGENT,
    NoRedirect,
    access_error,
    check_robots,
    public_form_post,
    public_get,
    read_body,
    retry_after,
)
from .tables import table_rows
from .types import FetchedPage, FetchError, PageSpec

PORTALS = {
    "cppp": "https://eprocure.gov.in/eprocure/app",
    "cppp-epublish": "https://eprocure.gov.in/epublish/app",
    "punjab-eproc": "https://eproc.punjab.gov.in/nicgep/app",
    "chandigarh-etenders": "https://etenders.chd.nic.in/nicgep/app",
    "hp-etenders": "https://hptenders.gov.in/nicgep/app",
    "jk-etenders": "https://jktenders.gov.in/nicgep/app",
    "haryana-etenders": "https://etenders.hry.nic.in/nicgep/app",
    "uttarakhand-etenders": "https://uktenders.gov.in/nicgep/app",
}
# Clean session-safe portal home/root URLs for human CAPTCHA bootstrap.
# Never store or open session-bound deep URLs (?session=T, ?sp=..., ?page=FrontEnd*).
CLEAN_PORTAL_ENTRY_URLS = {
    "cppp": "https://eprocure.gov.in/eprocure/app",
    "cppp-epublish": "https://eprocure.gov.in/epublish/app",
    "defence-eproc": "https://defproc.gov.in/nicgep/app",
    "punjab-eproc": "https://eproc.punjab.gov.in/",
    "chandigarh-etenders": "https://etenders.chd.nic.in/nicgep/app",
    "hp-etenders": "https://hptenders.gov.in/nicgep/app",
    "jk-etenders": "https://jktenders.gov.in/nicgep/app",
    "haryana-etenders": "https://etenders.hry.nic.in/nicgep/app",
    "uttarakhand-etenders": "https://uktenders.gov.in/",
}
TENDER_REF_PATTERN = re.compile(r"\b(20\d{2}_[A-Z0-9]{2,16}_\d{3,12}_\d{1,4})\b")
LATEST_SCOPE = (
    "Observed the rolling latest notices and corrigenda on the public landing page. "
    "The wider tender search and individual notice documents remain unverified."
)
GEPNIC2X_LATEST_SCOPE = (
    "Observed the public GePNIC 2X rolling latest tenders and corrigenda feed. "
    "Closing-date, organisation, and advanced searches require interactive CAPTCHA on GePNIC 2X; "
    "individual notice documents remain unverified."
)
GEPNIC2X_TOKEN_PATH = "/nggepnic_home_service/home/getToken"
GEPNIC2X_ACTIVE_PATH = "/nggepnic_home_service/home/get-home-page-active-tenders"
CLOSING_START = "page=FrontEndListTendersbyDate&service=page"
CLOSING_PAGE_SIZE = 10
CLOSING_PAGE_LIMIT = 2
WEEK_PAGE_LIMIT = 5
WEEK_SOURCES = {"hp-etenders", "haryana-etenders", "uttarakhand-etenders"}
GEPNIC2X_PORTALS = frozenset({"punjab-eproc", "uttarakhand-etenders"})
CLOSING_HEADERS = (
    "S.No", "e-Published Date", "Bid Submission Closing Date", "Tender Opening Date",
    "Title and Ref.No./Tender ID", "Organisation Chain",
)
CLOSING_KEY = re.compile(r"closing-today:([0-9]{4}-[0-9]{2}-[0-9]{2}):([12])")
WEEK_KEY = re.compile(r"closing-week:([0-9]{4}-[0-9]{2}-[0-9]{2}):([1-5])")


def is_gepnic2x_login_shell(html: str) -> bool:
    """Detect legacy /nicgep/app login shell served after a NIC portal migrates to GePNIC 2X."""
    return "nggepnic_home_service" in html and "WebRightMenuLogin" in html


def gepnic2x_post_json(url: str, payload: dict, *, opener, referer: str) -> bytes:
    """Bounded POST to a public GePNIC 2X JSON endpoint with strict CAPTCHA/rate-limit/auth classification."""
    parsed = urlsplit(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain",
            "Accept-Encoding": "identity",
            "Content-Type": "application/json",
            "Origin": origin,
            "Referer": referer,
        },
    )
    deadline = monotonic() + RESPONSE_TIMEOUT
    try:
        with opener.open(request, timeout=SOCKET_TIMEOUT) as response:
            if response.headers.get("CF-Mitigated", "").lower() == "challenge":
                raise access_error(response, HTML_LIMIT, deadline, response.status)
            if response.status != 200 or response.headers.get_content_type() != "application/json":
                raise FetchError("UNEXPECTED_RESPONSE", "The GePNIC 2X endpoint returned an unexpected response type.")
            return read_body(response, HTML_LIMIT, deadline)
    except HTTPError as response:
        with response:
            status = response.code
            delay = retry_after(response.headers.get("Retry-After"))
            if status == 429 or (status == 503 and delay is not None):
                raise FetchError(
                    "RATE_LIMITED", "The source requested a pause.",
                    http_status=status, retry_after_seconds=delay,
                ) from None
            if status == 400 and response.headers.get_content_type() == "application/json":
                try:
                    err_body = read_body(response, min(HTML_LIMIT, 65_536), deadline).decode("utf-8", errors="replace")
                    err_json = json.loads(err_body)
                except (FetchError, ValueError, OSError, HTTPException):
                    err_json = {}
                details = err_json.get("error-details") if isinstance(err_json, dict) else None
                if isinstance(details, dict) and any("captcha" in str(k).lower() or "captcha" in str(v).lower()
                                                     for k, v in details.items()):
                    raise FetchError(
                        "CAPTCHA_REQUIRED",
                        "The GePNIC 2X portal explicitly requested a CAPTCHA for this listing.",
                        http_status=status,
                    ) from None
                if isinstance(details, str) and "captcha" in details.lower():
                    raise FetchError(
                        "CAPTCHA_REQUIRED",
                        "The GePNIC 2X portal explicitly requested a CAPTCHA for this listing.",
                        http_status=status,
                    ) from None
            if status == 401:
                raise FetchError(
                    "AUTH_REQUIRED", "The GePNIC 2X portal required authentication or an active session.",
                    http_status=status,
                ) from None
            if status in {403, 407, 451} or response.headers.get("CF-Mitigated", "").lower() == "challenge":
                raise access_error(response, HTML_LIMIT, deadline, status) from None
            if 300 <= status < 400:
                location = (response.headers.get("Location") or "").strip()
                detail = (
                    "The source redirected to a portal maintenance announcement (Announcement.html)."
                    if location.lower().endswith("/announcement.html")
                    else "The source moved the verified endpoint."
                )
                raise FetchError("REDIRECT_DISALLOWED", detail, http_status=status) from None
            raise FetchError(
                "HTTP_ERROR", "The GePNIC 2X endpoint returned an HTTP error.",
                http_status=status, retry_after_seconds=delay,
            ) from None
    except (URLError, OSError, HTTPException) as error:
        if isinstance(error, ssl.SSLCertVerificationError) or isinstance(
            getattr(error, "reason", None), ssl.SSLCertVerificationError
        ):
            raise FetchError("TLS_VERIFICATION_FAILED", "The system did not trust the source TLS certificate.") from None
        if isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError):
            raise FetchError("TIMEOUT", "The source response exceeded the time limit.") from None
        raise FetchError("NETWORK_ERROR", "The source connection failed.") from None


def parse_gepnic2x_home(body: bytes, page: PageSpec) -> list[dict]:
    """Parse GePNIC 2X /home/get-home-page-active-tenders JSON into standard rolling notices."""
    try:
        payload = json.loads(body.decode("utf-8-sig"))
    except (UnicodeError, ValueError) as error:
        raise ValueError(f"GePNIC 2X homepage payload is not valid JSON: {error}") from None
    if not isinstance(payload, dict):
        raise ValueError("GePNIC 2X homepage payload is not a JSON object.")

    tenders_block = payload.get("latestTenders")
    corrigenda_block = payload.get("latestCorregendum")
    if corrigenda_block is None:
        corrigenda_block = payload.get("latestCorrigendum")
    if not isinstance(tenders_block, dict) or not isinstance(corrigenda_block, dict):
        raise ValueError("GePNIC 2X homepage JSON is missing latestTenders or latestCorregendum sections.")

    tenders_list = tenders_block.get("latestTendersList")
    corrigenda_list = corrigenda_block.get("latestCorregendumList")
    if corrigenda_list is None:
        corrigenda_list = corrigenda_block.get("latestCorrigendumList")
    if not isinstance(tenders_list, list) or not isinstance(corrigenda_list, list):
        raise ValueError("GePNIC 2X homepage JSON lists have an unexpected structure.")

    parsed_url = urlsplit(page.url)
    public_home_url = f"{parsed_url.scheme}://{parsed_url.netloc}/"
    notices: list[dict] = []

    for kind, items, title_field in (
        ("tender", tenders_list, "tenderTitle"),
        ("corrigendum", corrigenda_list, "corrigendumTitle"),
    ):
        if len(items) > 50:
            raise ValueError("GePNIC 2X rolling notice sample has an unexpected row count.")
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("A GePNIC 2X notice entry is not an object.")
            raw_title = " ".join(str(item.get(title_field) or "").split())
            title = re.sub(r"^[0-9]+\.\s*", "", raw_title)
            reference = " ".join(str(item.get("referenceNo") or "").split())
            raw_closing = " ".join(str(item.get("closingDate") or "").split())
            raw_opening = " ".join(str(item.get("BidOpeningDate") or item.get("bidOpeningDate") or "").split())
            closing = listed_datetime(raw_closing)
            opening = listed_datetime(raw_opening)
            if not title or (closing is None and opening is None):
                raise ValueError("A GePNIC 2X latest-notice entry has missing or invalid fields.")
            # Session-bound item["id"] tokens are intentionally excluded from the stable key.
            key = stable_hash(kind, reference, title, raw_closing if kind == "corrigendum" or not reference else "")
            entry = {
                "key": key,
                "kind": kind,
                "reference": reference or None,
                "url": public_home_url,
                **equipment_signals(title, kind == "tender"),
                "listed_closing": closing,
                "listed_opening": opening,
            }
            notices.append(entry)
    return notices


def closing_page(source: str, day: str, ordinal: int) -> PageSpec:
    return PageSpec(f"closing-today:{day}:{ordinal}", ordinal + 1, f"{PORTALS[source]}?{CLOSING_START}")


def week_page(source: str, day: str, ordinal: int) -> PageSpec:
    return PageSpec(f"closing-week:{day}:{ordinal}", 100 + ordinal, f"{PORTALS[source]}?{CLOSING_START}")


def closing_page_link(entry_url: str, links: list[str], ordinal: int) -> str | None:
    expected = [
        ("component", "$TablePages.linkPage"), ("page", "FrontEndListTendersbyDate"),
        ("service", "direct"), ("session", "T"), ("sp", "AFrontEndListTendersbyDate,table"), ("sp", str(ordinal)),
    ]
    for link in links:
        try:
            url = urljoin(entry_url, link)
            parsed = urlsplit(url)
            fields = parse_qsl(parsed.query, keep_blank_values=True, max_num_fields=6)
        except ValueError:
            continue
        entry = urlsplit(entry_url)
        if (parsed.scheme, parsed.netloc, parsed.path, parsed.fragment) != (
            entry.scheme, entry.netloc, entry.path, "",
        ):
            continue
        if sorted(fields) == sorted(expected):
            return url
    return None


def parse_closing(html: str, source: str, day: str, ordinal: int, *, weekly=False, next_ordinal=None) -> tuple[list[dict], str | None]:
    entry_url = closing_page(source, day, 1).url
    if weekly and not has_week_scope(html):
        raise ValueError("The portal did not return the public seven-day closing list.")
    last_day = (date.fromisoformat(day) + timedelta(days=7)).isoformat() if weekly else day
    try:
        rows = table_rows(html, "table")
    except ValueError:
        empty_notice = re.search(r'<span\s+class="error"\s*>\s*No Tenders found\.\s*</span>', html)
        if (ordinal == 1 and empty_notice and (weekly or has_closing_scope(html))
                and not re.search(r'<table\b[^>]*\bid=["\']table["\']', html, re.I)):
            return [], None
        raise
    if not rows or tuple(cell.text for cell in rows[0]) != CLOSING_HEADERS:
        raise ValueError("The Closing Today table headers changed.")
    rows = rows[1:]
    pagination = rows.pop()[0].links if rows and len(rows[-1]) == 1 else []
    if not 1 <= len(rows) <= CLOSING_PAGE_SIZE:
        raise ValueError("The Closing Today table has an unexpected row count.")

    notices = []
    issuer_ids = set()
    first_number = (ordinal - 1) * CLOSING_PAGE_SIZE + 1
    for number, row in enumerate(rows, first_number):
        if len(row) != len(CLOSING_HEADERS) or row[0].text != f"{number}." or len(row[4].links) != 1:
            raise ValueError("The Closing Today result page has an unexpected row layout or page number.")
        label = TENDER_LABEL.fullmatch(row[4].text)
        published, closing, opening = (listed_datetime(cell.text) for cell in row[1:4])
        if not label or not published or not closing or not opening or not row[5].text:
            raise ValueError("A Closing Today row is missing its issuer ID, organisation or dates.")
        if not day <= closing[:10] <= last_day:
            raise ValueError("The portal returned a closing date outside the planned IST window." if weekly else
                             "The portal returned a closing date outside the planned IST day.")
        title, reference, issuer_id = (part.strip() for part in label.groups())
        if issuer_id in issuer_ids:
            raise ValueError("A Closing Today page repeats a tender ID.")
        issuer_ids.add(issuer_id)
        notices.append({
            "key": stable_hash(source, issuer_id),
            "kind": "tender",
            "reference": issuer_id,
            "listed_reference": reference or None,
            "listed_organisation": row[5].text,
            "url": entry_url,
            **equipment_signals(title, True),
            "listed_published": published,
            "listed_closing": closing,
            "listed_opening": opening,
        })
    limit = WEEK_PAGE_LIMIT if weekly else CLOSING_PAGE_LIMIT
    destination = next_ordinal or ordinal + 1
    return notices, closing_page_link(entry_url, pagination, destination) if destination <= limit else None


class NICTenderAdapter(ListingAdapter):
    def __init__(self, source):
        super().__init__(
            source, (PageSpec("latest-home", 1, PORTALS[source]),), parse_nic_home,
            "nic-public-listings-v4", LATEST_SCOPE,
        )
        self.robots_url = f"https://{urlsplit(PORTALS[source]).netloc}/robots.txt"

    def plan_comprehensive(self) -> list[PageSpec]:
        day = datetime.now(IST).date().isoformat()
        result = [closing_page(self.source, day, 1)]
        if self.source in WEEK_SOURCES:
            result.append(week_page(self.source, day, 1))
        return result

    def accepts_page(self, page: PageSpec | None) -> bool:
        if super().accepts_page(page):
            return True
        if page is None:
            return False
        if match := CLOSING_KEY.fullmatch(page.key):
            return page == closing_page(self.source, match[1], int(match[2]))
        if self.source in WEEK_SOURCES and (match := WEEK_KEY.fullmatch(page.key)):
            return page == week_page(self.source, match[1], int(match[2]))
        return False

    def fetch_gepnic2x_home(self, page: PageSpec) -> FetchedPage:
        parsed = urlsplit(page.url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        token_url = f"{origin}{GEPNIC2X_TOKEN_PATH}"
        active_url = f"{origin}{GEPNIC2X_ACTIVE_PATH}"
        check_robots(token_url, self.robots_url)
        check_robots(active_url, self.robots_url)
        opener = build_opener(
            ProxyHandler({}), HTTPSHandler(context=TLS_CONTEXT), NoRedirect(), HTTPCookieProcessor(CookieJar()),
        )
        token_body = public_get(
            token_url,
            content_type=("text/plain", "application/json", "text/html"),
            limit=HTML_LIMIT,
            opener=opener,
            referer=f"{origin}/",
        )
        active_body = gepnic2x_post_json(active_url, {}, opener=opener, referer=f"{origin}/")
        try:
            notices = parse_gepnic2x_home(active_body, page)
        except ValueError as error:
            raise FetchError("PARSE_ERROR", str(error)) from None
        return FetchedPage(
            notices,
            len(token_body) + len(active_body),
            sha256(active_body).hexdigest(),
            page,
            scope_limit=GEPNIC2X_LATEST_SCOPE,
        )

    def fetch(self, page: PageSpec) -> FetchedPage:
        if page in self.pages:
            check_robots(page.url, self.robots_url)
            body = public_get(page.url, content_type="text/html", limit=HTML_LIMIT)
            html = body.decode("utf-8-sig", errors="replace")
            if is_gepnic2x_login_shell(html):
                return self.fetch_gepnic2x_home(page)
            block = classify_nic_html_block(html)
            if block is not None:
                raise block
            try:
                notices = parse_nic_home(body.decode("utf-8-sig"), page)
            except (ValueError, UnicodeError) as error:
                raise FetchError("PARSE_ERROR", str(error)) from None
            return FetchedPage(notices, len(body), sha256(body).hexdigest(), page, scope_limit=LATEST_SCOPE)
        if not self.accepts_page(page):
            return super().fetch(page)

        week = WEEK_KEY.fullmatch(page.key)
        if week:
            return self.fetch_week(page, week[1], int(week[2]))
        day, ordinal_text = CLOSING_KEY.fullmatch(page.key).groups()
        if day != datetime.now(IST).date().isoformat():
            raise FetchError("LISTING_WINDOW_EXPIRED", "The planned Closing Today date has elapsed.")
        ordinal = int(ordinal_text)
        opener = build_opener(
            ProxyHandler({}), HTTPSHandler(context=TLS_CONTEXT), NoRedirect(), HTTPCookieProcessor(CookieJar()),
        )
        entry_url = page.url
        body, notices, second_url = self.fetch_closing(entry_url, opener, day, 1)
        if ordinal == 2:
            if second_url is None:
                raise FetchError("PARSE_ERROR", "The portal no longer exposes the planned second page.")
            body, notices, _ = self.fetch_closing(second_url, opener, day, 2, referer=entry_url)
        followups = (closing_page(self.source, day, 2),) if ordinal == 1 and second_url else ()
        scope = (
            f"Public Closing Today on {day} IST, at most {CLOSING_PAGE_LIMIT} pages. "
            "Tenders can repeat across pages. Wider search, documents and amendments require separate review."
        )
        return FetchedPage(notices, len(body), sha256(body).hexdigest(), page, followups, scope_limit=scope)

    def _classify_secondary_block(self, html: str) -> FetchError | None:
        block = classify_nic_html_block(html)
        if block is None:
            return None
        if block.error_code == "AUTH_REQUIRED" and (
            self.source in GEPNIC2X_PORTALS or is_gepnic2x_login_shell(html)
        ):
            return FetchError(
                "CAPTCHA_REQUIRED",
                "This migrated GePNIC 2X portal requires interactive CAPTCHA on closing-date and organisation search routes.",
                http_status=block.http_status,
            )
        return block

    def fetch_week(self, page, day, ordinal):
        if day != datetime.now(IST).date().isoformat():
            raise FetchError("LISTING_WINDOW_EXPIRED", "The planned public seven-day closing window has elapsed.")
        opener = build_opener(ProxyHandler({}), HTTPSHandler(context=TLS_CONTEXT), NoRedirect(), HTTPCookieProcessor(CookieJar()))
        endpoint = PORTALS[self.source]
        check_robots(page.url, self.robots_url)
        check_robots(endpoint, self.robots_url)
        landing = public_get(page.url, content_type="text/html", limit=HTML_LIMIT, opener=opener)
        try:
            front = landing.decode("utf-8-sig")
            block = self._classify_secondary_block(front)
            if block is not None:
                raise block
            fields = close_within_week_fields(front, endpoint)
            body = public_form_post(endpoint, fields, limit=HTML_LIMIT, opener=opener, referer=page.url)
            requests_bytes = len(body)
            html = body.decode("utf-8-sig")
            block = self._classify_secondary_block(html)
            if block is not None:
                raise block
            notices, follow = parse_closing(html, self.source, day, 1, weekly=True, next_ordinal=max(ordinal, 2))
            if ordinal > 1:
                if not follow:
                    raise FetchError("RESULT_SET_CHANGED", "The portal no longer exposes the planned seven-day page.")
                check_robots(follow, self.robots_url)
                body = public_get(follow, content_type="text/html", limit=HTML_LIMIT, opener=opener, referer=endpoint)
                requests_bytes += len(body)
                html = body.decode("utf-8-sig")
                block = self._classify_secondary_block(html)
                if block is not None:
                    raise block
                notices, follow = parse_closing(html, self.source, day, ordinal, weekly=True)
        except (ValueError, UnicodeError) as error:
            raise FetchError("PARSE_ERROR", str(error)) from None
        followups = (week_page(self.source, day, ordinal + 1),) if follow else ()
        scope = f"Public bids closing within seven days from {day} IST, up to {WEEK_PAGE_LIMIT} displayed pages."
        return FetchedPage(notices, len(landing) + requests_bytes, sha256(body).hexdigest(), page, followups, scope_limit=scope)

    def fetch_closing(self, url, opener, day, ordinal, *, referer=None):
        check_robots(url, self.robots_url)
        body = public_get(url, content_type="text/html", limit=HTML_LIMIT, opener=opener, referer=referer)
        html = body.decode("utf-8", errors="replace")
        block = self._classify_secondary_block(html)
        if block is not None:
            raise block
        try:
            notices, second_url = parse_closing(body.decode("utf-8-sig"), self.source, day, ordinal)
        except (ValueError, UnicodeError) as error:
            raise FetchError("PARSE_ERROR", str(error)) from None
        return body, notices, second_url


class PriorityNICTenderAdapter(NICTenderAdapter):
    def plan_deep(self) -> list[PageSpec]:
        return organisation_pages(self.source, PORTALS[self.source])

    def plan_comprehensive(self) -> list[PageSpec]:
        return super().plan_comprehensive() + self.plan_deep()

    def accepts_page(self, page: PageSpec | None) -> bool:
        return page in self.plan_deep() or super().accepts_page(page)

    def fetch(self, page: PageSpec) -> FetchedPage:
        if page in self.plan_deep():
            try:
                return fetch_organisation(page, self.source, PORTALS[self.source], self.robots_url)
            except FetchError as error:
                if self.source in GEPNIC2X_PORTALS and error.error_code == "AUTH_REQUIRED":
                    raise FetchError(
                        "CAPTCHA_REQUIRED",
                        "This migrated GePNIC 2X portal requires interactive CAPTCHA on organisation search routes.",
                        http_status=error.http_status,
                    ) from None
                raise
        return super().fetch(page)


def parse_nic_home(html: str, page: PageSpec) -> list[dict]:
    notices = []
    for kind, table_id in (("tender", "activeTenders"), ("corrigendum", "activeCorrigendums")):
        rows = table_rows(html, table_id)
        if not 1 <= len(rows) <= 10:
            raise ValueError("A latest-notice sample has an unexpected row count.")
        for row in rows:
            if len(row) != 4 or len(row[0].links) != 1:
                raise ValueError("A latest-notice row has an unexpected layout.")
            title = re.sub(r"^[0-9]+\.\s*", "", row[0].text)
            reference = row[1].text
            closing = listed_datetime(row[2].text)
            opening = listed_datetime(row[3].text)
            if not title or (closing is None and opening is None):
                raise ValueError("A latest-notice row has missing or invalid fields.")
            # Session links can expire and may include request-specific keys.
            # A corrigendum can share the reference and text of other amendments.
            key = stable_hash(kind, reference, title, row[2].text if kind == "corrigendum" or not reference else "")
            notices.append({
                "key": key,
                "kind": kind,
                "reference": reference or None,
                "url": page.url,
                **equipment_signals(title, kind == "tender"),
                "listed_closing": closing,
                "listed_opening": opening,
            })
    return notices


def clean_portal_entry_url(source_key: str, fallback_url: str | None = None) -> str:
    """Return a clean, session-safe portal home/root URL for interactive CAPTCHA bootstrap."""
    if source_key in CLEAN_PORTAL_ENTRY_URLS:
        return CLEAN_PORTAL_ENTRY_URLS[source_key]
    if fallback_url:
        parsed = urlsplit(fallback_url)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            # Strip query and fragment so stale session/component/sp parameters are never reused.
            path = parsed.path or "/"
            return f"{parsed.scheme}://{parsed.netloc}{path}"
    return ""


def build_captcha_target_context(
    source_key: str,
    page_key: str,
    page_number: int | None = None,
    *,
    url: str | None = None,
    reason: str | None = None,
    tender_ref: str | None = None,
) -> dict:
    """Build structured, session-free target context describing a CAPTCHA-blocked fetch."""
    context: dict = {"page_key": page_key}
    if page_number is not None:
        context["page_number"] = int(page_number)

    detected_ref = tender_ref
    if not detected_ref:
        for candidate in (page_key, url or "", reason or ""):
            if m := TENDER_REF_PATTERN.search(candidate):
                detected_ref = m.group(1)
                break
    if detected_ref:
        context["tender_ref"] = detected_ref

    if page_key.startswith("organisation:"):
        org_key = page_key.removeprefix("organisation:")
        org_map = dict(ORGANISATIONS.get(source_key, ()))
        org_name = org_map.get(org_key, org_key.replace("-", " ").title())
        context["target_kind"] = "organisation"
        context["organisation"] = org_name
        context["organisation_key"] = org_key
        context["description"] = f"Tenders by Organisation: {org_name}"
    elif match := CLOSING_KEY.fullmatch(page_key):
        day, ordinal = match.groups()
        context["target_kind"] = "closing_today"
        context["day"] = day
        context["ordinal"] = int(ordinal)
        context["description"] = f"Tenders Closing Today ({day}, page {ordinal})"
    elif match := WEEK_KEY.fullmatch(page_key):
        day, ordinal = match.groups()
        context["target_kind"] = "closing_week"
        context["day"] = day
        context["ordinal"] = int(ordinal)
        context["description"] = f"Tenders Closing Within 7 Days ({day}, page {ordinal})"
    elif page_key == "latest-home":
        context["target_kind"] = "latest_home"
        context["description"] = "Portal Active Tenders / Latest Notices"
    elif "nit" in page_key.lower() or "document" in page_key.lower():
        context["target_kind"] = "nit_download"
        context["description"] = (
            f"NIT document download for {detected_ref}" if detected_ref else f"NIT document download ({page_key})"
        )
    elif detected_ref:
        context["target_kind"] = "tender_detail"
        context["description"] = f"Tender detail for {detected_ref}"
    else:
        context["target_kind"] = "search"
        context["description"] = (reason or f"Portal listing ({page_key})")[:240]

    return context


def nic_adapters() -> dict[str, ListingAdapter]:
    return {
        source: PriorityNICTenderAdapter(source) if source in ORGANISATIONS else NICTenderAdapter(source)
        for source in PORTALS
    }
