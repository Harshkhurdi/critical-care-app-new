"""Read factual notice metadata from AIIMS Rishikesh's public listing."""

from dataclasses import replace
from datetime import date, datetime
from hashlib import sha256
from html.parser import HTMLParser
import re
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

from critical_app.processing_metrics import measure

from . import listings
from .browser_fetch import fetch_rendered_page
from .institutional_candidates import is_medical_package
from .listings import ListingAdapter, excluded_institution, matches_for, stable_hash
from .public_http import HTML_LIMIT, detect_waf_or_captcha, has_captcha
from .tables import Cell, PublicTable
from .types import FetchedPage, FetchError, PageSpec

ORIGIN = "https://aiimsrishikesh.edu.in"
HOSTS = ("aiimsrishikesh.edu.in", "www.aiimsrishikesh.edu.in")
LISTING = f"{ORIGIN}/a1_1/?page_id=2525"
HEADERS = ("Tender Reference", "Download Tender Document", "Start Date", "Last Date", "Related Links")
NORMALIZED_HEADERS = tuple(h.casefold() for h in HEADERS)
UPLOAD_PATH = "/images/upload_documents/"
TABLE_ATTRIBUTES = {"border": "1", "cellspacing": "0", "cellpadding": "0"}
KICHHA_SITE = re.compile(r"\bkichha\b", re.I)
UPSTREAM_OUTAGE_RE = re.compile(
    r"mysqli_real_connect|error establishing a database connection|"
    r"<b>\s*fatal error\s*</b>|access denied for user\s+'[^']+'@'localhost'",
    re.I,
)
EMPTY_HTML_SHELL_RE = re.compile(
    r"^\s*(?:<!doctype\s+html[^>]*>\s*)?(?:<html[^>]*>\s*)?(?:<head[^>]*>\s*</head>\s*)?(?:<body[^>]*>\s*</body>\s*)?(?:</html>\s*)?$",
    re.I,
)


class _AnyRishikeshTableScanner(HTMLParser):
    """Fallback scanner that finds any HTML table matching AIIMS Rishikesh's 5-column header."""

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[tuple[list[list[Cell]], dict[tuple[int, str], str]]] = []
        self._depth = 0
        self._rows: list[list[Cell]] = []
        self._labels: dict[tuple[int, str], str] = {}
        self._row: list[Cell] | None = None
        self._cell: Cell | None = None
        self._parts: list[str] = []
        self._links: list[str] = []
        self._current_link: tuple[int, str] | None = None
        self._link_parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "table":
            self._depth += 1
            if self._depth == 1:
                self._rows = []
                self._labels = {}
            return
        if self._depth != 1:
            return
        if tag == "tr":
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            self._cell = Cell("", ())
            self._parts = []
            self._links = []
        elif tag == "a" and self._cell is not None and attributes.get("href"):
            href = attributes["href"]
            self._links.append(href)
            self._current_link = (id(self._cell), href)
            self._link_parts = []
        elif tag == "br":
            if self._cell is not None:
                self._parts.append(" ")
            if self._current_link is not None:
                self._link_parts.append(" ")

    def handle_data(self, data):
        if self._depth == 1 and self._cell is not None:
            self._parts.append(data)
            if self._current_link is not None:
                self._link_parts.append(data)

    def handle_endtag(self, tag):
        if tag == "table" and self._depth > 0:
            if self._depth == 1 and self._rows:
                self.tables.append((self._rows, self._labels))
            self._depth -= 1
            return
        if self._depth != 1:
            return
        if tag in {"a", "td", "th"} and self._current_link is not None:
            self._labels[self._current_link] = " ".join("".join(self._link_parts).split())
            self._current_link = None
        if tag in {"td", "th"} and self._cell is not None and self._row is not None:
            finished = Cell(" ".join("".join(self._parts).split()), tuple(self._links))
            # Re-key any captured link labels from temporary placeholder cell id to finished cell id.
            old_id = id(self._cell)
            new_id = id(finished)
            for href in self._links:
                if (old_id, href) in self._labels:
                    self._labels[(new_id, href)] = self._labels.pop((old_id, href))
            self._row.append(finished)
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self._rows.append(self._row)
            self._row = None


class RishikeshTable(PublicTable):
    def __init__(self):
        super().__init__("rishikesh-tenders")
        self.labels: dict[tuple[int, str], str] = {}
        self.current_link: tuple[int, str] | None = None
        self.link_parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "table" and not self.depth and TABLE_ATTRIBUTES.items() <= attributes.items():
            attrs = [*attrs, ("id", self.table_id)]
        super().handle_starttag(tag, attrs)
        if tag == "a" and self.depth == 1 and self.cell is not None and attributes.get("href"):
            self.current_link = (id(self.cell), attributes["href"])
            self.link_parts = []
        elif tag == "br" and self.current_link is not None:
            self.link_parts.append(" ")

    def handle_data(self, data):
        super().handle_data(data)
        if self.current_link is not None:
            self.link_parts.append(data)

    def handle_endtag(self, tag):
        if tag in {"a", "td", "th"} and self.current_link is not None:
            self.labels[self.current_link] = " ".join("".join(self.link_parts).split())
            self.current_link = None
        super().handle_endtag(tag)

    def document_links(self, page_url: str, cell: Cell) -> list[dict[str, str]]:
        links = []
        seen = set()
        for href in cell.links:
            url = document_url(page_url, href)
            if url is None or url in seen:
                continue
            seen.add(url)
            label = self.labels.get((id(cell), href)) or "Related document"
            links.append({"label": label, "url": url})
        return links


def document_url(page_url: str, href: str) -> str | None:
    try:
        parsed = urlsplit(urljoin(page_url, href))
    except ValueError:
        return None
    if parsed.scheme != "https" or parsed.netloc.lower() not in HOSTS:
        return None
    if not parsed.path.startswith(UPLOAD_PATH) or parsed.query:
        return None
    filename = unquote(parsed.path.removeprefix(UPLOAD_PATH))
    if not filename.lower().endswith(".pdf") or re.search(r"[/\\\x00-\x1f\x7f]", filename):
        return None
    return urlunsplit((parsed.scheme, "aiimsrishikesh.edu.in", parsed.path, "", ""))


def document_route(value: str) -> tuple[str, str] | None:
    url = document_url(LISTING, value)
    return (url, "pdf") if url else None


def is_rishikesh_upstream_outage(body: bytes | str) -> bool:
    """Detect empty HTTP 200 responses or PHP/WordPress DB failures from aiimsrishikesh.edu.in."""
    text = body.decode("utf-8", errors="replace") if isinstance(body, (bytes, bytearray)) else body
    if not text or not text.strip():
        return True
    if EMPTY_HTML_SHELL_RE.fullmatch(text):
        return True
    return bool(UPSTREAM_OUTAGE_RE.search(text[:32_768]))


def _extract_rishikesh_rows(html: str) -> tuple[list[list[Cell]], dict[tuple[int, str], str]]:
    table = RishikeshTable()
    table.feed(html)
    table.close()
    if table.closed and table.rows and tuple(cell.text.casefold() for cell in table.rows[0]) == NORMALIZED_HEADERS:
        return table.rows, table.labels

    scanner = _AnyRishikeshTableScanner()
    scanner.feed(html)
    scanner.close()
    for rows, labels in scanner.tables:
        if rows and tuple(cell.text.casefold() for cell in rows[0]) == NORMALIZED_HEADERS:
            return rows, labels
    raise ValueError("The Rishikesh listing headers changed.")


def listed_date(text: str) -> date | None:
    if text == "01-01-1970":
        return None
    try:
        return datetime.strptime(text, "%d-%m-%Y").date()
    except ValueError:
        return None


def _cell_document_links(
    page_url: str,
    cell: Cell,
    labels: dict[tuple[int, str], str],
) -> list[dict[str, str]]:
    links = []
    seen = set()
    for href in cell.links:
        url = document_url(page_url, href)
        if url is None or url in seen:
            continue
        seen.add(url)
        label = labels.get((id(cell), href)) or "Related document"
        links.append({"label": label, "url": url})
    return links


def parse_rishikesh(html: str, page: PageSpec) -> list[dict]:
    rows, labels = _extract_rishikesh_rows(html)
    if len(rows) == 1:
        raise ValueError("No notices were found in the Rishikesh listing.")
    notices = []
    for row in rows[1:]:
        if len(row) != len(HEADERS) or not row[0].text or not row[1].text:
            raise ValueError("A Rishikesh listing row has an unexpected layout.")
        reference, title = row[0].text, row[1].text
        if re.fullmatch(r"GEM/[0-9]{4}/[BR]/[0-9]{1,18}[.,]+", reference, re.I):
            reference = reference.rstrip(".,").upper()
        if excluded_institution(f"{reference} {title}"):
            continue
        primary = _cell_document_links(page.url, row[1], labels)
        related = _cell_document_links(page.url, row[4], labels)
        start_date, end_date = listed_date(row[2].text), listed_date(row[3].text)
        if start_date and end_date and end_date < start_date:
            end_date = None
        notice_url = primary[0]["url"] if primary else page.url
        linked_notices = {link["url"]: link for link in primary[1:] + related if link["url"] != notice_url}
        # The publisher sometimes repeats a reference across distinct notices.
        publication = notice_url if primary else f"{row[2].text} {title}"
        categories = matches_for(title)
        notice = {
            "key": stable_hash("rishikesh-notice", reference, publication),
            "reference": reference,
            "url": notice_url,
            "linked_notices": list(linked_notices.values()),
            "unreviewed_related_count": len({href for href in row[4].links if document_url(page.url, href) is None}),
            "categories": categories,
            "listed_start_date": start_date.isoformat() if start_date else None,
            "listed_end_date": end_date.isoformat() if end_date else None,
            "listed_end_date_text": row[3].text,
        }
        if not categories and primary and is_medical_package(title):
            notice["potential_medical"] = True
        if KICHHA_SITE.search(title):
            notice["listing_satellite"] = "aiims-kichha"
        notices.append(notice)
    return notices


class RishikeshAdapter(ListingAdapter):
    auto_documents: bool = True
    document_hosts: tuple[str, ...] = HOSTS

    def __init__(self):
        super().__init__(
            "aiims-rishikesh",
            (PageSpec("new-tenders", 1, LISTING),),
            parse_rishikesh,
            "rishikesh-new-tenders-v3",
            "Public New Tenders listing from AIIMS Rishikesh (including AIIMS Kichha Satellite Centre bids). "
            "Coverage is limited to this page.",
        )

    def document_route(self, value: str) -> tuple[str, str] | None:
        return document_route(value)

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified listing.")
        parsed_url = urlsplit(page.url)
        robots_url = urlunsplit((parsed_url.scheme, parsed_url.netloc, "/robots.txt", "", ""))
        listings.check_robots(page.url, robots_url)
        body = listings.public_get(page.url, content_type="text/html", limit=HTML_LIMIT)
        if is_rishikesh_upstream_outage(body):
            raise FetchError(
                "SOURCE_UNAVAILABLE",
                "AIIMS Rishikesh portal (aiimsrishikesh.edu.in/a1_1/?page_id=2525) returned an empty HTTP 200 "
                "or upstream WordPress/database error. AIIMS Rishikesh tenders remain monitored via CPPP and GeM.",
                http_status=200,
            )
        html = body.decode("utf-8-sig", errors="replace")
        block = detect_waf_or_captcha(html)
        if block == "CAPTCHA_REQUIRED":
            raise FetchError("CAPTCHA_REQUIRED", "The source explicitly requested a CAPTCHA.")
        if block == "ACCESS_DENIED":
            raise FetchError("ACCESS_DENIED", "The source returned a WAF or access-denied block page.")
        try:
            with measure("listing_parsing", len(body)):
                notices = self.parser(body.decode("utf-8-sig"), page)
        except ValueError:
            # If the page rendered a JS shell without a <table>, attempt a single Playwright render fallback.
            if "<table" not in html.lower() and "<script" in html.lower():
                rendered = fetch_rendered_page(
                    page.url,
                    robots_url=robots_url,
                    use_chromium_default_ua=True,
                    check_robots_in_browser=True,
                    allowed_redirect_hosts=HOSTS,
                )
                if is_rishikesh_upstream_outage(rendered.html):
                    raise FetchError(
                        "SOURCE_UNAVAILABLE",
                        "AIIMS Rishikesh portal returned an empty rendered page; upstream WordPress server is unavailable.",
                        http_status=rendered.status,
                    ) from None
                try:
                    notices = self.parser(rendered.html, page)
                except ValueError:
                    raise FetchError("PARSE_ERROR", "The source no longer matches the expected listing.") from None
                return FetchedPage(
                    notices,
                    rendered.byte_length,
                    rendered.content_fingerprint,
                    page,
                    scope_limit=self.scope,
                )
            if has_captcha(html):
                raise FetchError("CAPTCHA_REQUIRED", "The source explicitly requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "The source no longer matches the expected listing.") from None
        return replace(FetchedPage(notices, len(body), sha256(body).hexdigest(), page), scope_limit=self.scope)
