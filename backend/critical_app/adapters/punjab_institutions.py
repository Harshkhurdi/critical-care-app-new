"""Read dated institutional tender registers from ICMR, GMC Patiala and NHM Punjab."""

from datetime import datetime
from hashlib import sha256
from html.parser import HTMLParser
from collections import Counter
import re
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from .hll import gem_reference
from .institutional import InstitutionalListingAdapter, listed_date
from .institutional_candidates import NON_ACQUISITION, SUPPLEMENTAL, equipment_signals
from .listings import excluded_institution, stable_hash
from .public_http import HTML_LIMIT, check_robots, has_captcha, public_get
from .tables import PublicTable, table_rows
from .types import FetchedPage, FetchError, PageSpec

ICMR = "icmr"
ICMR_URL = "https://www.icmr.gov.in/tenders"
ICMR_DEEP_PAGE_COUNT = 6
ICMR_MAX_DEEP_PAGES = 10
IST = ZoneInfo("Asia/Kolkata")
PATIALA = "gmc-patiala"
PATIALA_URL = "https://tenders.gmcpatiala.edu.in/"
NHM = "nhm-punjab"
NHM_URL = "https://nhm.punjab.gov.in/nhmwebsite/tender.php"

ICMR_HEADERS = ("Serial Number", "Title", "Link", "Last Date")
PATIALA_HEADERS = ("Date of Submission", "Tender", "Last Date of Submission", "File", "Status")
SUPPLEMENT = re.compile(
    r"\b(?:amendment|amended tender|revised tender|date extended|extension of (?:last )?date|time extension|"
    r"minutes|pre[ -]?bid|reply|objections? received|technical evaluation|shortlisted|"
    r"(?:price|technical|financial)\s+bids?\s+opening|opening\s+of\s+(?:price|technical|financial)\s+bids?)\b",
    re.I,
)
NIC_REFERENCE = re.compile(r"\b(20\d{2}_[A-Z0-9]{2,12}_\d{3,12}_\d{1,4})\b")
ICMR_PAGE_LINK = re.compile(r"[?&]page=([1-9][0-9]*)\b")
FILENAME_DATED = re.compile(r"\bdated[\s._-]+(\d{1,2})[./-](\d{1,2})[./-](20\d{2})\b", re.I)
SERVICE_ONLY = re.compile(r"\b(?:amc|cmc|spare parts|annual maintenance)\b", re.I)
ACCESSORY_ONLY = re.compile(
    r"\b(?:c[ -]arm (?:compatibility|monitors?|covers?)|ventilator (?:circuits?|tubing|filters?)|"
    r"defibrillator (?:pads?|batteries)|(?:syringe|infusion) pump (?:sets?|tubing)|"
    r"pulse oximeter.{0,60}patient monitor)\b", re.I,
)

DOCUMENT_PATHS = {
    "www.icmr.gov.in": r"/icmrobject/(?:uploads/Tender|custom_data)/[0-9]{10}_[^/]{1,240}\.pdf",
    "tenders.gmcpatiala.edu.in": r"/uploads/[^/]{1,240}\.(?:pdf|jpe?g)",
    "nhm.punjab.gov.in": r"/advertisements/tenders/[^/]{1,240}\.(?:pdf|xlsx?)",
}


def _safe_path_text(text: str) -> bool:
    return all(ch == "\xa0" or ch.isprintable() for ch in text)


def document_route(value: str) -> tuple[str, str] | None:
    """Only document families reviewed in these three public registers."""
    try:
        url = urlsplit(value)
    except ValueError:
        return None
    path = unquote(url.path, errors="replace")
    pattern = DOCUMENT_PATHS.get(url.netloc)
    if (
        url.scheme != "https" or url.query or url.fragment or not pattern
        or not _safe_path_text(value) or not _safe_path_text(path)
        or any(character in path for character in ("\\", "%", "#", "?", "\ufffd"))
        or not re.fullmatch(pattern, path, re.I)
    ):
        return None
    return urlunsplit(("https", url.netloc, quote(path, safe="/"), "", "")), path.rsplit(".", 1)[1].lower()


def linked_documents(listing_url, links):
    documents = {}
    unknown = 0
    for label, href in dict.fromkeys(links):
        try:
            route = document_route(urljoin(listing_url, href))
        except ValueError:
            route = None
        if route and urlsplit(route[0]).netloc == urlsplit(listing_url).netloc:
            documents.setdefault(route[0], (label, route[1]))
        else:
            unknown += 1
    return documents, unknown


def extract_official_reference(title: str) -> str | None:
    gem_ref = gem_reference(title)
    if gem_ref:
        return gem_ref
    nic_refs = set(NIC_REFERENCE.findall(title))
    if len(nic_refs) == 1:
        return nic_refs.pop()
    return None


def filename_dated_iso(url: str) -> str | None:
    try:
        path = unquote(urlsplit(url).path)
    except ValueError:
        return None
    matches = FILENAME_DATED.findall(path)
    if len(matches) != 1:
        return None
    day, month, year = matches[0]
    return listed_date(f"{int(day):02d}-{int(month):02d}-{year}", "%d-%m-%Y")


def icmr_total_pages(html: str) -> int | None:
    linked = [int(num) for num in ICMR_PAGE_LINK.findall(html)]
    return max(linked) if linked else None


def icmr_page_spec(number: int) -> PageSpec:
    return PageSpec(f"tenders-{number}", number, ICMR_URL if number == 1 else f"{ICMR_URL}?page={number}")


def icmr_followup_pages(
    html: str, page: PageSpec, notices: list[dict], today_iso: str | None = None,
) -> tuple[PageSpec, ...]:
    if not ICMR_DEEP_PAGE_COUNT <= page.number < ICMR_MAX_DEEP_PAGES:
        return ()
    total_pages = icmr_total_pages(html)
    next_number = page.number + 1
    if not total_pages or next_number > total_pages:
        return ()
    cutoff = today_iso or datetime.now(IST).date().isoformat()
    has_open = any((notice.get("listed_end_date") or "") >= cutoff for notice in notices)
    return (icmr_page_spec(next_number),) if has_open else ()


def build_notice(source, title, documents, unknown, page, **metadata):
    supplemental = bool(SUPPLEMENTAL.search(title) or SUPPLEMENT.search(title))
    usable = not supplemental and not (NON_ACQUISITION.search(title) or SERVICE_ONLY.search(title))
    primary = next((
        url for url, (label, kind) in documents.items()
        if kind == "pdf" and not (SUPPLEMENTAL.search(label) or SUPPLEMENT.search(label))
    ), None)
    classification_title = ACCESSORY_ONLY.sub("", title)
    identity = [source, primary or next(iter(documents), title)]
    if source == PATIALA:
        # The college reuses filenames across unrelated table entries.
        identity.extend((title, metadata.get("listed_first_date_text") or ""))
    return {
        "key": stable_hash(*identity),
        "kind": "supplemental" if supplemental else "tender",
        "reference": extract_official_reference(title),
        "listing_title": title,
        "url": primary or page.url,
        "linked_notices": [{"label": label, "url": url} for url, (label, _) in documents.items() if url != primary],
        "unreviewed_related_count": unknown,
        **metadata,
        **equipment_signals(classification_title, bool(usable and primary)),
    }


class ICMRTable(PublicTable):
    def __init__(self):
        super().__init__("icmr-tenders")
        self.link_text = None
        self.labels = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table" and {"table", "table-bordered"} <= set(attrs.get("class", "").split()):
            attrs["id"] = self.table_id
        super().handle_starttag(tag, attrs.items())
        if tag == "a" and self.depth == 1 and self.cell is not None and attrs.get("href"):
            self.link_text = ((id(self.cell), attrs["href"]), [])

    def handle_data(self, data):
        super().handle_data(data)
        if self.link_text is not None:
            self.link_text[1].append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.link_text is not None:
            link, parts = self.link_text
            label = " ".join("".join(parts).split())
            label = re.split(r"\s*\(\s*[\d.]+\s*(?:KB|MB|GB)\s*\)", label, maxsplit=1, flags=re.I)[0]
            if label and label != "Download":
                self.labels[link] = label
            self.link_text = None
        super().handle_endtag(tag)


def parse_icmr(html, page):
    table = ICMRTable()
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(cell.text for cell in table.rows[0]) != ICMR_HEADERS:
        raise ValueError("The ICMR tender table is missing or its headings have changed.")
    if not 2 <= len(table.rows) <= 51:
        raise ValueError("The ICMR tender table returned an unexpected row count.")

    notices = []
    for number, row in enumerate(table.rows[1:], start=(page.number - 1) * 50 + 1):
        if len(row) != 4 or row[0].text != str(number) or not row[1].text:
            raise ValueError("The ICMR tender table returned an unexpected row or page.")
        title = row[1].text
        if excluded_institution(title):
            continue
        documents, unknown = linked_documents(page.url, [
            (table.labels.get((id(row[2]), href), "Listed document"), href) for href in row[2].links
        ])
        last_date = row[3].text
        notices.append(build_notice(
            ICMR, title, documents, unknown, page,
            listed_end_date=listed_date(last_date.replace(".", "").replace("Sept ", "Sep "), "%b %d, %Y"),
            listed_end_date_text=last_date or None,
        ))
    return notices


def parse_patiala(html, page):
    rows = table_rows(html, "example")
    if not rows or tuple(cell.text for cell in rows[0]) != PATIALA_HEADERS:
        raise ValueError("The GMC Patiala tender headings have changed.")
    notices = []
    for row in rows[1:]:
        if len(row) != 5 or not row[1].text:
            raise ValueError("The GMC Patiala tender register has an unexpected row.")
        title = row[1].text
        documents, unknown = linked_documents(page.url, [("Listed document", url) for url in row[3].links])
        start_date = listed_date(row[0].text, "%Y-%m-%d")
        end_date = listed_date(row[2].text, "%Y-%m-%d")
        notices.append(build_notice(
            PATIALA, title, documents, unknown, page,
            listed_start_date=start_date if start_date and (not end_date or start_date <= end_date) else None,
            listed_first_date_text=row[0].text or None,
            listed_end_date=end_date,
            listed_end_date_text=row[2].text or None,
            listed_status_text=row[4].text or None,
        ))
    unique = list({notice["key"]: notice for notice in notices}.values())
    url_counts = Counter(notice["url"] for notice in unique)
    for notice in unique:
        if notice["url"] != page.url and url_counts[notice["url"]] > 1:
            notice["unreviewed_related_count"] += 1
            notice["ambiguous_document_match"] = True
            notice["categories"] = []
            notice.pop("potential_medical", None)
    return unique


class NHMTenders(HTMLParser):
    def __init__(self):
        super().__init__()
        self.section = None
        self.sections = set()
        self.div_depth = 0
        self.current = None
        self.in_title = False
        self.link = None
        self.articles = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "div":
            if self.section is not None:
                self.div_depth += 1
            elif attrs.get("id") in {"active", "inactive"} and "tab-pane" in attrs.get("class", "").split():
                self.section = attrs["id"]
                if self.section in self.sections:
                    raise ValueError("NHM Punjab duplicated a tender section.")
                self.sections.add(self.section)
                self.div_depth = 1
        if self.section is None:
            return
        if tag == "article":
            if self.current is not None:
                raise ValueError("NHM Punjab returned a nested tender article.")
            self.current = ([], [])
        elif tag == "h4" and self.current is not None:
            self.in_title = True
        elif tag == "a" and self.current is not None and attrs.get("href"):
            self.link = (attrs["href"], [])

    def handle_data(self, data):
        if self.current is not None and self.in_title:
            self.current[0].append(data)
        if self.link is not None:
            self.link[1].append(data)

    def handle_endtag(self, tag):
        if tag == "div" and self.section is not None:
            self.div_depth -= 1
            if not self.div_depth:
                self.section = None
        if tag == "h4":
            self.in_title = False
        if tag == "a" and self.link is not None and self.current is not None:
            href, parts = self.link
            self.current[1].append((" ".join("".join(parts).split()), href))
            self.link = None
        if tag == "article" and self.current is not None:
            title, documents = self.current
            self.articles.append((self.section, " ".join("".join(title).split()), documents))
            self.current = None


def parse_nhm(html, page):
    panel = NHMTenders()
    panel.feed(html)
    panel.close()
    if panel.sections != {"active", "inactive"} or panel.section is not None or panel.current is not None:
        raise ValueError("NHM Punjab did not return both complete tender sections.")
    notices = []
    for section, title, links in panel.articles:
        if not title or section not in {"active", "inactive"}:
            raise ValueError("NHM Punjab returned an unexpected tender article.")
        documents, unknown = linked_documents(page.url, links)
        notice = build_notice(
            NHM, title, documents, unknown, page, listed_section="active" if section == "active" else "closed",
        )
        doc_date = filename_dated_iso(notice["url"]) if notice["url"] != page.url else None
        if doc_date:
            notice["listed_document_date"] = doc_date
        corrigenda = sum(
            1 for item in notice["linked_notices"]
            if SUPPLEMENTAL.search(item["label"]) or SUPPLEMENT.search(item["label"])
        )
        if corrigenda:
            notice["corrigendum_link_count"] = corrigenda
        notices.append(notice)
    return notices


class ICMRAdapter(InstitutionalListingAdapter):
    def plan(self):
        return [self.pages[0]]

    def plan_deep(self):
        return list(self.pages[:ICMR_DEEP_PAGE_COUNT])

    def fetch(self, page):
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified listing.")
        check_robots(page.url, "https://www.icmr.gov.in/robots.txt")
        body = public_get(page.url, content_type="text/html", limit=HTML_LIMIT)
        try:
            html = body.decode("utf-8-sig")
            notices = parse_icmr(html, page)
        except (ValueError, UnicodeError):
            if has_captcha(body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "The source explicitly requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "The source no longer matches the expected listing.") from None
        followups = icmr_followup_pages(html, page, notices)
        total_pages = icmr_total_pages(html)
        scope = f"{self.scope} Observed {total_pages} live listing pages." if total_pages else self.scope
        return FetchedPage(notices, len(body), sha256(body).hexdigest(), page, followups, scope_limit=scope)


ICMR_ADAPTER = ICMRAdapter(
    ICMR, tuple(icmr_page_spec(number) for number in range(1, ICMR_MAX_DEEP_PAGES + 1)),
    parse_icmr, "icmr-tenders-v1",
    "ICMR's public tender register and linked notices. Quick reads page one and Deep reads pages one to six "
    "plus date-aware dynamic follow-ups up to page ten when open deadlines continue past page six. "
    "Older pages, separate CPPP and GeM notices, exact submission windows and delivery need additional checks.",
)
PATIALA_ADAPTER = InstitutionalListingAdapter(
    PATIALA, (PageSpec("tenders", 1, PATIALA_URL),), parse_patiala, "gmc-patiala-tenders-v1",
    "GMC Patiala's public institute tender table and listed PDFs. Many historical rows carry the same Active label. "
    "The label supplies no verified legal status. Punjab eProcurement separately publishes college bids.",
)
NHM_ADAPTER = InstitutionalListingAdapter(
    NHM, (PageSpec("tenders", 1, NHM_URL),), parse_nhm, "nhm-punjab-tenders-v1",
    "NHM Punjab's public Active and Closed tender sections with published documents. "
    "The section label supplies no verified legal status. Punjab eProcurement separately publishes some NHM bids.",
)
