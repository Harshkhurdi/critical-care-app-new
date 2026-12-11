"""Discover factual notices in SKIMS Soura's materials-management registers."""

from dataclasses import replace
from datetime import datetime
from hashlib import sha256
from html.parser import HTMLParser
import re
from urllib.parse import quote, unquote, urljoin, urlsplit

from .institutional import InstitutionalListingAdapter
from .institutional_candidates import ACQUISITION, NON_ACQUISITION, SUPPLEMENTAL, equipment_signals
from .listings import excluded_institution, matches_for, stable_hash
from .public_http import HTML_LIMIT, check_robots, has_captcha, public_get
from .tables import PublicTable
from .types import FetchedPage, FetchError, PageSpec

SOURCE = "skims"
ORIGIN = "https://skims.ac.in"
TENDERS = ORIGIN + "/index.php/tenders/"
ROBOTS = ORIGIN + "/robots.txt"
IMPORTS_URL = ORIGIN + "/index.php?Itemid=59&id=51%3Achief-of-materials&option=com_content&view=category"
REGISTERS = (
    ("imports", "51-materials-management-imports", "51-chief-of-materials", IMPORTS_URL),
    ("purchase-i", "52-materials-management-purchase-i", "52-materials-management-purchase-i", None),
    ("purchase-ii", "56-materials-management-purchase-ii", "56-materials-management-purchase-ii", None),
)
COMPREHENSIVE_REGISTERS = (
    ("bemina", "100-skims-mcah-bemina", "100-skims-mcah-bemina", None),
)
ALL_REGISTERS = REGISTERS + COMPREHENSIVE_REGISTERS
QUICK_PAGES = tuple(
    PageSpec(f"{register}:1", index, first or f"{TENDERS}{category}.html")
    for index, (register, category, _, first) in enumerate(REGISTERS, 1)
)
ARCHIVE_PAGES = tuple(
    PageSpec(f"{register}:{ordinal}", index, f"{TENDERS}{archive}.html?start={(ordinal - 1) * 20}")
    for ordinal in (2, 3)
    for index, (register, _, archive, _) in enumerate(REGISTERS, (ordinal - 1) * len(REGISTERS) + 1)
)
BEMINA_PAGES = (
    PageSpec("bemina:1", 10, f"{TENDERS}100-skims-mcah-bemina.html"),
    PageSpec("bemina:2", 11, f"{TENDERS}100-skims-mcah-bemina.html?start=20"),
)
PAGES = QUICK_PAGES + ARCHIVE_PAGES
OTHER_SUPPLEMENTAL = re.compile(
    r"^(?:(?:notice(?:\s+(?:regarding|for|of)|\s*:)\s*)?opening\b|pre[ -]bid\b|clarification\b)"
    r"|\b(?:amendment|clarifications|technical evaluation|financial evaluation|date extension|"
    r"(?:price|technical|financial)\s+bids?\s+opening|opening\s+of\s+(?:price|technical|financial)\s+bids?)\b",
    re.I,
)
ACCESSORY = re.compile(r"\b(?:consumables?|accessories|spares?|spare parts|kits?|probes?|cables?|circuits?)\b", re.I)
ORIGINAL_BID = re.compile(r"\b(?:GeM bid|bid invitation|notice inviting bids)\b", re.I)
GEM_ID = re.compile(r"\bGeM/(20\d{2})/([BR])/(\d{4,18})\b|\bGeM/([BR])/(20\d{2})/(\d{4,18})\b", re.I)
NIC_ID = re.compile(r"\b(20\d{2})[_\s]+SKIMS[_\s]+(\d{3,12})[_\s]+(\d{1,4})\b", re.I)
ARTICLE_ID = re.compile(r"(?P<id>[1-9]\d{0,9})-[a-zA-Z0-9_-]{1,350}\.html")


class RegisterTable(PublicTable):
    def __init__(self):
        super().__init__("skims-register")
        self.in_form = False

    def handle_starttag(self, tag, attrs):
        if tag == "form" and dict(attrs).get("name") == "adminForm":
            self.in_form = True
        elif tag == "table" and self.in_form and not self.depth:
            attrs = [*attrs, ("id", self.table_id)]
        super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        if tag == "form":
            self.in_form = False


JOOMLA_DATE = re.compile(r"\b(\d{1,2}\s+[A-Za-z]+\s+20\d{2})\b")


def parse_joomla_date(value: str | None) -> str | None:
    if not value:
        return None
    match = JOOMLA_DATE.search(" ".join(value.split()))
    if not match:
        return None
    for fmt in ("%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(match.group(1), fmt).date().isoformat()
        except ValueError:
            continue
    return None


class ArticleDocuments(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = None
        self.documents: list[str] = []
        self._date_field: str | None = None
        self._date_parts: dict[str, list[str]] = {"createdate": [], "modifydate": []}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and attrs.get("name") == "title":
            self.title = " ".join((attrs.get("content") or "").split())
        if tag == "a" and "edocs_link" in (attrs.get("class") or "").split():
            if href := attrs.get("href"):
                self.documents.append(href)
        if tag == "td":
            classes = set((attrs.get("class") or "").split())
            if "createdate" in classes:
                self._date_field = "createdate"
            elif "modifydate" in classes:
                self._date_field = "modifydate"

    def handle_data(self, data):
        if self._date_field is not None:
            self._date_parts[self._date_field].append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self._date_field is not None:
            self._date_field = None

    @property
    def created_text(self) -> str | None:
        text = " ".join("".join(self._date_parts["createdate"]).split())
        return text or None

    @property
    def modified_text(self) -> str | None:
        text = " ".join("".join(self._date_parts["modifydate"]).split())
        return text or None


def published_references(title: str) -> list[str]:
    references = [
        f"GEM/{year or reversed_year}/{(letter or reversed_letter).upper()}/{number or reversed_number}"
        for year, letter, number, reversed_letter, reversed_year, reversed_number in GEM_ID.findall(title)
    ]
    references.extend(f"{year}_SKIMS_{number}_{seq}" for year, number, seq in NIC_ID.findall(title))
    return list(dict.fromkeys(references))


def article_url(href: str, category: str) -> tuple[str, str] | None:
    if href.startswith(category + "/"):
        href = "index.php/tenders/" + href
    try:
        parts = urlsplit(urljoin(ORIGIN + "/", href))
    except ValueError:
        return None
    if parts.scheme != "https" or parts.netloc != "skims.ac.in" or parts.query or parts.fragment:
        return None
    prefix = f"/index.php/tenders/{category}/"
    if not parts.path.startswith(prefix) or not (match := ARTICLE_ID.fullmatch(parts.path[len(prefix):])):
        return None
    return match["id"], ORIGIN + parts.path


def document_url(href: str) -> str | None:
    try:
        parts = urlsplit(urljoin(ORIGIN + "/", href))
    except ValueError:
        return None
    path = unquote(parts.path)
    if parts.scheme != "https" or parts.netloc != "skims.ac.in" or parts.query or parts.fragment:
        return None
    if not re.fullmatch(r"/images/Tenders_Purchase/(?:20\d{2}/)?[^/\\?#%\x00-\x1f]{1,240}\.pdf", path, re.I):
        return None
    return ORIGIN + quote(path, safe="/")


def parse_listing(html: str, page: PageSpec) -> list[dict]:
    ordinal = int(page.key.rsplit(":", 1)[1])
    register_key = page.key.split(":", 1)[0]
    category = next(category for register, category, _, _ in ALL_REGISTERS if register == register_key)
    parser = RegisterTable()
    parser.feed(html)
    parser.close()
    rows = parser.rows
    footer = re.fullmatch(rf"Page {ordinal} of (\d+)", rows[-1][0].text) if rows and rows[-1] else None
    if (
        not parser.closed or len(rows) < 5 or tuple(cell.text for cell in rows[1]) != ("#", "Article Title", "Hits")
        or not footer
    ):
        raise ValueError("SKIMS returned an unexpected category register or archive page.")
    total_pages = int(footer.group(1))
    notices = []
    seen = set()
    item_rows = rows[2:-3]
    if ordinal < total_pages:
        if len(item_rows) != 20:
            raise ValueError("A SKIMS category register no longer uses twenty rows per page.")
    elif not 1 <= len(item_rows) <= 20:
        raise ValueError("A SKIMS category register final page has an unexpected row count.")
    for position, row in enumerate(item_rows, start=(ordinal - 1) * 20 + 1):
        if len(row) != 3 or row[0].text != str(position) or not row[1].text or len(row[1].links) != 1:
            raise ValueError("A SKIMS category register row changed.")
        title = row[1].text
        article = article_url(row[1].links[0], category)
        if article is None or article[0] in seen:
            raise ValueError("A SKIMS category register returned an invalid or duplicate publication.")
        notice_id, url = article
        seen.add(notice_id)
        if excluded_institution(title):
            continue
        supplemental = bool(SUPPLEMENTAL.search(title) or OTHER_SUPPLEMENTAL.search(title))
        can_discover = not (supplemental or NON_ACQUISITION.search(title) or ACCESSORY.search(title))
        references = published_references(title)
        signals = equipment_signals(title, can_discover and bool(ACQUISITION.search(title) or ORIGINAL_BID.search(title)))
        notices.append({
            "key": stable_hash(SOURCE, notice_id), "kind": "supplemental" if supplemental else "tender",
            "reference": references[0] if len(references) == 1 else None, "listed_references": references,
            "listing_notice_id": notice_id, "listing_title": title, "notice_url": url, "url": url,
            **signals,
        })
    return notices


def enrich_documents(notice: dict, html: str) -> None:
    parser = ArticleDocuments()
    parser.feed(html)
    parser.close()
    if parser.title != notice["listing_title"]:
        raise ValueError("The SKIMS article identity does not match its listing.")
    links = {}
    unknown = 0
    for href in dict.fromkeys(parser.documents):
        url = document_url(href)
        if url:
            links[url] = None
        else:
            unknown += 1
    notice["linked_notices"] = [{"label": "Listed official document", "url": url} for url in links]
    notice["unreviewed_related_count"] = unknown
    if parser.created_text:
        notice["listed_publication_text"] = parser.created_text
        start_date = parse_joomla_date(parser.created_text)
        if start_date:
            notice["listed_start_date"] = start_date
    if parser.modified_text:
        notice["listed_updated_text"] = parser.modified_text


def observed_total_pages(html: str) -> int | None:
    match = re.search(r"\bPage\s+\d+\s+of\s+(\d+)\b", html)
    return int(match.group(1)) if match else None


class SKIMSAdapter(InstitutionalListingAdapter):
    def __init__(self):
        super().__init__(
            SOURCE, PAGES + BEMINA_PAGES, parse_listing, "skims-materials-management-v1",
            "SKIMS Soura Imports and Purchase I and II registers (page 1 in Quick, pages 1-3 in Deep), "
            "plus SKIMS MC&H Bemina pages 1-2 in Comprehensive. Up to five equipment-related notice pages "
            "per listing page supply related-document metadata. Bid files, amendments and schedules require "
            "separate evidence checks through the issuing portal.",
        )

    def plan(self):
        return list(QUICK_PAGES)

    def plan_deep(self):
        return list(PAGES)

    def plan_comprehensive(self):
        return list(PAGES) + list(BEMINA_PAGES)

    def fetch(self, page):
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified listing.")
        check_robots(page.url, ROBOTS)
        listing_body = public_get(page.url, content_type="text/html", limit=HTML_LIMIT)
        try:
            listing_html = listing_body.decode("utf-8-sig")
            notices = parse_listing(listing_html, page)
        except (ValueError, UnicodeError):
            if has_captcha(listing_body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "SKIMS requested a CAPTCHA for a listing.") from None
            raise FetchError("PARSE_ERROR", "The source no longer matches the expected listing.") from None
        fingerprints = [sha256(listing_body).hexdigest()]
        total = len(listing_body)
        detail_count = 0
        for notice in notices:
            named_equipment_update = notice["kind"] == "supplemental" and (
                notice["reference"] and matches_for(notice["listing_title"])
            )
            if not (named_equipment_update or notice["categories"] or notice.get("potential_medical")):
                continue
            if detail_count == 5:
                break
            detail_count += 1
            check_robots(notice["notice_url"], ROBOTS)
            body = public_get(notice["notice_url"], content_type="text/html", limit=HTML_LIMIT)
            try:
                enrich_documents(notice, body.decode("utf-8-sig"))
            except ValueError:
                if has_captcha(body.decode("utf-8", errors="replace")):
                    raise FetchError("CAPTCHA_REQUIRED", "SKIMS requested a CAPTCHA for a notice.") from None
                raise FetchError("PARSE_ERROR", "The SKIMS notice no longer matches its listing.") from None
            fingerprints.append(sha256(body).hexdigest())
            total += len(body)
        total_pages = observed_total_pages(listing_html)
        register_key = page.key.split(":", 1)[0]
        scope = (
            f"{self.scope} Observed {total_pages} live pages in {register_key} register."
            if total_pages else self.scope
        )
        return FetchedPage(notices, total, stable_hash(*fingerprints), page, scope_limit=scope)


ADAPTER = SKIMSAdapter()
