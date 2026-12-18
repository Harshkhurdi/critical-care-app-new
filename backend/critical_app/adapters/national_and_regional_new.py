"""Net-new compliant HTTP tender adapters for national and regional healthcare/research institutions.

Covers six live-verified, robots-permitted public tender registers discovered in Wave 3:
  1. becil          — Broadcast Engineering Consultants India Limited (https://www.becil.com/offering-/tenders)
  2. hscc           — HSCC (India) Limited (http://hsccltd.co.in/tender.html; official HTTP-only portal
                      whose port 443 rejects TLS 1.2+, opted into narrowly scoped plain-HTTP document
                      retrieval with strict host allowlisting and magic-byte validation)
  3. csir-csio      — CSIR-Central Scientific Instruments Organisation, Chandigarh
                      (https://www.csio.res.in/PurchaseTenders.php)
  4. iiser-mohali   — Indian Institute of Science Education and Research, Mohali
                      (https://web.iisermohali.ac.in/noticeportal/tender-invitation)
  5. gmc-handwara   — Government Medical College, Handwara (https://www.gmchandwara.co.in/tender.php)
  6. gmc-rudrapur   — Pt. Ram Sumer Shukla Government Medical College, Rudrapur
                      (https://www.gmcrudrapur.com/tender.php)

Policy invariants:
- Strictly honours /robots.txt (RFC 9309) before every listing and detail request.
- Never weakens TLS certificate or hostname verification.
- Every HTTPS adapter declares ``auto_documents = True``, ``document_hosts``, and a strict
  ``document_route(value)`` method so ``auto_verify_sources`` retrieves official first-party
  documents automatically with magic-byte verification.
"""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from html.parser import HTMLParser
import re
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

from .institutional import listed_date
from .institutional_candidates import NON_ACQUISITION, SUPPLEMENTAL, equipment_signals
from .listings import (
    ListingAdapter,
    NON_QUALIFYING_PACKAGE,
    excluded_institution,
    is_generic_medical_package,
    stable_hash,
)
from .public_http import HTML_LIMIT, HttpProfile, check_robots, has_captcha, public_get
from .punjab_institutions import ACCESSORY_ONLY, SERVICE_ONLY, SUPPLEMENT, extract_official_reference
from .regional_institutions import EXTRA_NON_ACQUISITION
from .types import FetchedPage, FetchError, PageSpec, SourceAdapter
from .unlocked_institutions import LabeledTable

ALLOWED_DOC_EXTENSIONS = frozenset({"pdf", "doc", "docx", "xls", "xlsx"})
STANDARD_PROFILE = HttpProfile(socket_timeout=10.0, response_timeout=25.0)

# --- Source Constants ---

BECIL_SOURCE = "becil"
BECIL_ORIGIN = "https://www.becil.com"
BECIL_LISTING_URL = f"{BECIL_ORIGIN}/offering-/tenders"
BECIL_HOSTS: tuple[str, ...] = ("www.becil.com", "becil.com")
BECIL_HEADERS = (
    "S. No",
    "Reference Number",
    "Title",
    "Published Date",
    "Bid Submission Date",
    "Type/Size",
    "Downloads/Details",
)
BECIL_PAGES = (
    PageSpec("tenders:1", 1, BECIL_LISTING_URL),
    PageSpec("tenders:2", 2, f"{BECIL_LISTING_URL}?page=1"),
    PageSpec("tenders:3", 3, f"{BECIL_LISTING_URL}?page=2"),
)
BECIL_MAX_DETAIL_ENRICHMENTS = 8
BECIL_NODE_PATH = re.compile(r"^/node/([1-9][0-9]{0,10})$")
BECIL_DOC_PATH = re.compile(
    r"^/sites/default/files/[0-9]{4}-(?:0[1-9]|1[0-2])/[^/]{1,240}\.(?:pdf|docx?|xlsx?)$",
    re.I,
)
BECIL_BOILERPLATE_FILES = re.compile(
    r"(?:^|/)(?:iso[-_]|in59940|banner9april|305025070296q)",
    re.I,
)
BECIL_NEW_BADGE = re.compile(r"^\s*new\b\s*", re.I)
BECIL_INLINE_REF_TAIL = re.compile(r"\s*Reference\s+Number\s*:\s*.*$", re.I)

HSCC_SOURCE = "hscc"
HSCC_ORIGIN = "http://hsccltd.co.in"
HSCC_LISTING_URL = f"{HSCC_ORIGIN}/tender.html"
HSCC_HOSTS: tuple[str, ...] = ("hsccltd.co.in", "www.hsccltd.co.in")
HSCC_HEADERS = (
    "Sr. No.",
    "Date of Issue",
    "Item",
    "Last Date Time of receipt of Bids",
    "Date Time of Bid opening",
)
HSCC_DOC_PATH = re.compile(r"^/images/tender/[^/]{1,240}\.(?:pdf|docx?|xlsx?)$", re.I)
HSCC_INLINE_REF = re.compile(r"((?:HSCC|HCCC)/[A-Z0-9._/-]{4,60})")

CSIO_SOURCE = "csir-csio"
CSIO_ORIGIN = "https://www.csio.res.in"
CSIO_LISTING_URL = f"{CSIO_ORIGIN}/PurchaseTenders.php"
CSIO_HOSTS: tuple[str, ...] = ("www.csio.res.in", "csio.res.in")
CSIO_DOC_PATH = re.compile(r"^/upload/PurchaseTender/[^/]{1,240}\.(?:pdf|docx?|xlsx?)$", re.I)
CSIO_UPDATED_DATE = re.compile(
    r"Last\s+Updated\s+on\s*:\s*(20\d{2}-\d{2}-\d{2})(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?",
    re.I,
)
CSIO_REF_PREFIX = re.compile(
    r"^(?:निविदा\s*संख्या\s*/?\s*|निववदा\s*संख्या\s*/?\s*)?"
    r"(?:Bid\s+Number|Tender\s+No\.?|LPC\s+NIT\s+No\.?|NIT\s+No\.?|Ref\.?\s*No\.?|UTN\s+No\.?)\s*:?\s*",
    re.I,
)

IISER_SOURCE = "iiser-mohali"
IISER_ORIGIN = "https://web.iisermohali.ac.in"
IISER_TENDERS_URL = f"{IISER_ORIGIN}/noticeportal/tender-invitation"
IISER_QUOTATIONS_URL = f"{IISER_ORIGIN}/noticeportal/quotation-invitation"
IISER_HOSTS: tuple[str, ...] = ("web.iisermohali.ac.in",)
IISER_HEADERS = ("Title", "Author")
IISER_PAGES = (
    PageSpec("tenders:1", 1, IISER_TENDERS_URL),
    PageSpec("tenders:2", 2, f"{IISER_TENDERS_URL}?start=10"),
    PageSpec("tenders:3", 3, f"{IISER_TENDERS_URL}?start=20"),
    PageSpec("quotations:1", 4, IISER_QUOTATIONS_URL),
)
IISER_MAX_DETAIL_ENRICHMENTS = 10
IISER_DOC_PATH = re.compile(
    r"^/noticeportal/attachments/article/[1-9][0-9]{0,10}/[^/]{1,240}\.(?:pdf|docx?|xlsx?)$",
    re.I,
)
IISER_DETAIL_PREFIXES = ("/noticeportal/tender-invitation/", "/noticeportal/quotation-invitation/")

GMC_HANDWARA_SOURCE = "gmc-handwara"
GMC_HANDWARA_ORIGIN = "https://www.gmchandwara.co.in"
GMC_HANDWARA_URL = f"{GMC_HANDWARA_ORIGIN}/tender.php"
GMC_HANDWARA_HOSTS: tuple[str, ...] = ("www.gmchandwara.co.in", "gmchandwara.co.in")
GMC_HANDWARA_HEADERS = ("S No.", "Title", "Download")
GMC_HANDWARA_DOC_PATH = re.compile(r"^/pdf/[^/]{1,240}\.(?:pdf|docx?|xlsx?)$", re.I)

GMC_RUDRAPUR_SOURCE = "gmc-rudrapur"
GMC_RUDRAPUR_ORIGIN = "https://www.gmcrudrapur.com"
GMC_RUDRAPUR_URL = f"{GMC_RUDRAPUR_ORIGIN}/tender.php"
GMC_RUDRAPUR_HOSTS: tuple[str, ...] = ("www.gmcrudrapur.com", "gmcrudrapur.com")
GMC_RUDRAPUR_DOC_PATH = re.compile(r"^/admin/tender/[^/]{1,240}\.(?:pdf|docx?|xlsx?)$", re.I)

# --- Shared Date / Classification / Validation Helpers ---

DATE_DMY = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](20\d{2})\b")
DATE_DMY_SHORT = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2})\b")
DATE_DMONY = re.compile(
    r"\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*[,\s]+(20\d{2})\b",
    re.I,
)
DATE_ISO = re.compile(r"(?<!\d)(20\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])(?!\d)")
MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}
GEM_FILENAME_ID = re.compile(r"GeM[-_]Bidding[-_](\d{5,12})", re.I)
CIVIL_OR_NON_MEDICAL = re.compile(
    r"\b(?:construction\s+of|civil\s+works?|renovation\s+of|replacement\s+of\s+(?:existing\s+carpet|polycarbonate)|"
    r"aluminium\s+partition|roller\s+blinds|catering\s+services|hostel\s+mess|diet\s+for\s+indoor|"
    r"original\s+medical\s+books|supply\s+of\s+(?:books|medical\s+books|journals)|"
    r"manpower|housekeeping|security\s+services|perimeter\s+intrusion|cctv\s+surveillance|"
    r"porta\s+cabin|community\s+radio\s+station|integrated\s+security\s+system|"
    r"hiring\s+online\s+app|mental\s+health\s+counselling|two\s+lifts|furniture\s+work)\b",
    re.I,
)


def _clean_text(value: str | None) -> str:
    return " ".join((value or "").replace("\xa0", " ").split())


def _safe_path(path: str) -> bool:
    if (
        not path
        or not all(ch == "\xa0" or ch.isprintable() for ch in path)
        or any(bad in path for bad in ("\\", "\x00", "?", "#", "%", "\ufffd"))
        or "//" in path
        or any(part in {".", ".."} for part in path.split("/"))
    ):
        return False
    return True


def _extract_extension(path: str, allowed: frozenset[str] = ALLOWED_DOC_EXTENSIONS) -> str | None:
    leaf = path.rsplit("/", 1)[-1]
    if "." not in leaf:
        return None
    ext = leaf.rsplit(".", 1)[1].lower()
    return ext if ext in allowed else None


def _validate_doc_route(
    value: str,
    *,
    allowed_hosts: tuple[str, ...],
    canonical_host: str,
    path_pattern: re.Pattern[str],
    allowed_schemes: tuple[str, ...] = ("https",),
    canonical_scheme: str = "https",
    exclude_pattern: re.Pattern[str] | None = None,
) -> tuple[str, str] | None:
    if not isinstance(value, str) or len(value) > 1600 or not value.isprintable():
        return None
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        return None
    host = (parsed.netloc or "").strip().lower()
    if parsed.scheme.lower() not in allowed_schemes or host not in allowed_hosts or parsed.query or parsed.fragment:
        return None
    path = unquote(parsed.path, errors="replace")
    if not _safe_path(path) or not path_pattern.fullmatch(path):
        return None
    if exclude_pattern is not None and exclude_pattern.search(path):
        return None
    ext = _extract_extension(path)
    if not ext:
        return None
    return urlunsplit((canonical_scheme, canonical_host, quote(path, safe="/+&()_-.~"), "", "")), ext


def parse_flexible_date(text: str | None) -> str | None:
    """Parse DD-MM-YYYY, DD.MM.YYYY, DD/MM/YYYY, DD-MM-YY, YYYY-MM-DD, or DD Mon YYYY into ISO date."""
    cleaned = _clean_text(text)
    if not cleaned or cleaned.lower() in {"null", "-", "--", "na", "n/a"}:
        return None
    if m := DATE_ISO.search(cleaned):
        return listed_date(m.group(0), "%Y-%m-%d")
    if m := DATE_DMY.search(cleaned):
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return datetime(year, month, day).date().isoformat()
        except ValueError:
            return None
    if m := DATE_DMONY.search(cleaned):
        day = int(m.group(1))
        mon_raw = m.group(2).lower()
        month = MONTH_MAP.get(mon_raw[:4] if mon_raw.startswith("sept") else mon_raw[:3])
        year = int(m.group(3))
        if month:
            try:
                return datetime(year, month, day).date().isoformat()
            except ValueError:
                return None
    if m := DATE_DMY_SHORT.search(cleaned):
        day, month, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
        year = 2000 + yy
        if 2018 <= year <= 2035:
            try:
                return datetime(year, month, day).date().isoformat()
            except ValueError:
                return None
    return None


def _is_supplemental(title: str) -> bool:
    return bool(SUPPLEMENTAL.search(title) or SUPPLEMENT.search(title) or re.match(r"^\s*corrigendum\d*\b", title, re.I))


def _is_non_acquisition(title: str) -> bool:
    return bool(
        NON_ACQUISITION.search(title)
        or SERVICE_ONLY.search(title)
        or EXTRA_NON_ACQUISITION.search(title)
        or CIVIL_OR_NON_MEDICAL.search(title)
        or NON_QUALIFYING_PACKAGE.search(title)
    )


def _classify_equipment(title: str, *, has_document: bool, supplemental: bool) -> dict:
    if not has_document or supplemental or _is_non_acquisition(title):
        return {"categories": []}
    cleaned_title = ACCESSORY_ONLY.sub("", title)
    signals = equipment_signals(cleaned_title, True)
    if not signals["categories"] and not signals.get("potential_medical") and is_generic_medical_package(cleaned_title):
        return {"categories": [], "potential_medical": True}
    return signals


def _extract_reference(text: str, doc_url: str | None = None, *, fallback: str | None = None) -> str | None:
    canonical = extract_official_reference(text)
    if canonical:
        return canonical
    if doc_url:
        if m := GEM_FILENAME_ID.search(unquote(doc_url)):
            return f"GeM-Bidding-{m.group(1)}"
    return fallback


# ==============================================================================
# 1. BECIL — Broadcast Engineering Consultants India Limited
# ==============================================================================


def becil_document_route(value: str) -> tuple[str, str] | None:
    """Strictly validate an official BECIL first-party tender PDF/DOC/XLS URL."""
    return _validate_doc_route(
        value,
        allowed_hosts=BECIL_HOSTS,
        canonical_host="www.becil.com",
        path_pattern=BECIL_DOC_PATH,
        exclude_pattern=BECIL_BOILERPLATE_FILES,
    )


def _becil_detail_url(base_url: str, href: str) -> tuple[str, str] | None:
    try:
        parsed = urlsplit(urljoin(base_url, href.strip()))
    except ValueError:
        return None
    host = (parsed.netloc or "").strip().lower()
    if parsed.scheme not in {"http", "https"} or host not in BECIL_HOSTS or parsed.query or parsed.fragment:
        return None
    m = BECIL_NODE_PATH.fullmatch(parsed.path)
    if not m:
        return None
    node_id = m.group(1)
    return node_id, f"{BECIL_ORIGIN}/node/{node_id}"


class _BECILDetailParser(HTMLParser):
    """Extract primary RFP + corrigendum PDF links from a BECIL /node/<id> detail page."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, bool]] = []
        self._in_corrigendum = False
        self._in_caption = False
        self._caption_buf: list[str] = []
        self._table_depth = 0
        self._corrig_dates: list[str] = []
        self._capture_span = False
        self._saw_bid_sub_label = False
        self._strong_buf: list[str] = []
        self._in_strong = False

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag == "table":
            self._table_depth += 1
            if "cols-4" in (d.get("class") or "").split():
                self._in_corrigendum = True
        elif tag == "caption" and self._table_depth > 0:
            self._in_caption = True
            self._caption_buf = []
        elif tag == "strong":
            self._in_strong = True
            self._strong_buf = []
        elif tag == "span" and self._saw_bid_sub_label:
            self._capture_span = True
        elif tag == "a" and self._table_depth > 0 and d.get("href"):
            self.links.append((d["href"], self._in_corrigendum))

    def handle_data(self, data):
        if self._in_caption:
            self._caption_buf.append(data)
        if self._in_strong:
            self._strong_buf.append(data)
        if self._capture_span:
            parsed = parse_flexible_date(data)
            if parsed:
                self._corrig_dates.append(parsed)

    def handle_endtag(self, tag):
        if tag == "caption" and self._in_caption:
            if "corrigendum" in "".join(self._caption_buf).lower():
                self._in_corrigendum = True
            self._in_caption = False
        elif tag == "strong" and self._in_strong:
            if "bid submission date" in "".join(self._strong_buf).lower():
                self._saw_bid_sub_label = True
            self._in_strong = False
        elif tag == "span" and self._capture_span:
            self._capture_span = False
            self._saw_bid_sub_label = False
        elif tag == "table" and self._table_depth > 0:
            self._table_depth -= 1
            if self._table_depth == 0:
                self._in_corrigendum = False


def parse_becil_detail(html: str, detail_url: str) -> dict:
    parser = _BECILDetailParser()
    parser.feed(html)
    parser.close()
    primary_docs: list[tuple[str, str]] = []
    corrig_docs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for href, is_corrig in parser.links:
        route = becil_document_route(urljoin(detail_url, href))
        if not route or route[0] in seen:
            continue
        seen.add(route[0])
        if is_corrig:
            corrig_docs.append(route)
        else:
            primary_docs.append(route)
    latest_closing = max(parser._corrig_dates) if parser._corrig_dates else None
    return {
        "primary_docs": primary_docs,
        "corrig_docs": corrig_docs,
        "latest_closing": latest_closing,
    }


def enrich_becil_notice(notice: dict, detail_html: str, detail_url: str) -> None:
    parsed = parse_becil_detail(detail_html, detail_url)
    primary_docs = parsed["primary_docs"]
    corrig_docs = parsed["corrig_docs"]
    primary_url = (
        next((u for u, ext in primary_docs if ext == "pdf"), None)
        or (primary_docs[0][0] if primary_docs else None)
        or (corrig_docs[0][0] if corrig_docs else None)
    )
    if primary_url:
        notice["url"] = primary_url
        if not notice.get("reference"):
            notice["reference"] = _extract_reference(notice["listing_title"], primary_url)
        signals = _classify_equipment(
            notice["listing_title"],
            has_document=True,
            supplemental=notice["kind"] == "supplemental",
        )
        notice.update(signals)
    linked = list(notice.get("linked_notices") or [])
    seen = {item["url"] for item in linked if isinstance(item, dict) and item.get("url")}
    if primary_url:
        seen.add(primary_url)
    for u, _ in primary_docs:
        if u not in seen:
            seen.add(u)
            linked.append({"label": "Listed tender document", "url": u})
    for u, _ in corrig_docs:
        if u not in seen:
            seen.add(u)
            linked.append({"label": "Corrigendum document", "url": u})
    notice["linked_notices"] = linked
    if parsed["latest_closing"]:
        current_end = notice.get("listed_end_date")
        if not current_end or parsed["latest_closing"] > current_end:
            notice["listed_end_date"] = parsed["latest_closing"]


def parse_becil_listing(html: str, page: PageSpec) -> list[dict]:
    table = LabeledTable("becil-tenders", match_classes={"cols-7"})
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(c.text for c in table.rows[0]) != BECIL_HEADERS:
        raise ValueError("The BECIL tender table is missing or its headers changed.")
    if len(table.rows) == 1:
        raise ValueError("No tender rows were found on the BECIL listing.")

    notices: list[dict] = []
    seen: set[str] = set()
    for row in table.rows[1:]:
        if len(row) != len(BECIL_HEADERS) or not row[0].text.isdecimal() or not row[2].text:
            raise ValueError("A BECIL tender row has an unexpected layout.")
        raw_ref = _clean_text(row[1].text)
        raw_title = _clean_text(row[2].text)
        title = BECIL_INLINE_REF_TAIL.sub("", BECIL_NEW_BADGE.sub("", raw_title)).strip() or raw_title
        if excluded_institution(f"{raw_ref} {title}"):
            continue

        direct_docs: list[tuple[str, str]] = []
        detail_info: tuple[str, str] | None = None
        unknown = 0
        for href in dict.fromkeys(row[6].links):
            resolved = urljoin(page.url, href)
            route = becil_document_route(resolved)
            if route:
                direct_docs.append(route)
            else:
                node = _becil_detail_url(page.url, href)
                if node:
                    detail_info = node
                else:
                    unknown += 1

        primary_doc = next((u for u, ext in direct_docs if ext == "pdf"), direct_docs[0][0] if direct_docs else None)
        notice_id = detail_info[0] if detail_info else None
        detail_url = detail_info[1] if detail_info else None

        identity = primary_doc or (f"node:{notice_id}" if notice_id else f"{raw_ref}:{title}")
        key = stable_hash(BECIL_SOURCE, identity)
        if key in seen:
            continue
        seen.add(key)

        pub_date = parse_flexible_date(row[3].text)
        end_date = parse_flexible_date(row[4].text)
        if pub_date and end_date and end_date < pub_date:
            end_date = None

        supplemental = _is_supplemental(title)
        reference = _extract_reference(f"{raw_ref} {title}", primary_doc, fallback=raw_ref or None)
        has_doc_or_detail = bool(primary_doc or detail_url)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": reference,
            "institution_reference": raw_ref or None,
            "listing_notice_id": notice_id,
            "listing_title": title,
            "notice_url": detail_url,
            "url": primary_doc or detail_url or page.url,
            "linked_notices": [{"label": "Additional listed document", "url": u} for u, _ in direct_docs if u != primary_doc],
            "unreviewed_related_count": unknown,
            "listed_start_date": pub_date,
            "listed_end_date": None if supplemental else end_date,
            "listed_end_date_text": _clean_text(row[4].text) or None,
            **_classify_equipment(title, has_document=has_doc_or_detail, supplemental=supplemental),
        })
    return notices


class BECILAdapter(ListingAdapter):
    auto_documents = True
    document_hosts = BECIL_HOSTS
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")
    allowed_redirect_hosts = BECIL_HOSTS

    def __init__(self) -> None:
        super().__init__(
            BECIL_SOURCE,
            BECIL_PAGES,
            parse_becil_listing,
            "becil-tenders-v1",
            "Public BECIL Drupal tender table (/offering-/tenders: page 1 in Quick, pages 1-3 in Deep) "
            "with direct /sites/default/files/YYYY-MM/*.pdf documents and bounded /node/<id> detail enrichment "
            "for multi-file/corrigendum rows. GeM bid references are extracted when listed.",
        )

    def document_route(self, value: str) -> tuple[str, str] | None:
        return becil_document_route(value)

    def plan(self) -> list[PageSpec]:
        return [BECIL_PAGES[0]]

    def plan_deep(self) -> list[PageSpec]:
        return list(BECIL_PAGES)

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified BECIL listing.")
        robots_url = f"{BECIL_ORIGIN}/robots.txt"
        check_robots(page.url, robots_url, allowed_redirect_hosts=self.allowed_redirect_hosts, profile=STANDARD_PROFILE)
        body = public_get(
            page.url,
            content_type="text/html",
            limit=HTML_LIMIT,
            allowed_redirect_hosts=self.allowed_redirect_hosts,
            profile=STANDARD_PROFILE,
        )
        try:
            notices = self.parser(body.decode("utf-8-sig"), page)
        except (ValueError, UnicodeError):
            if has_captcha(body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "BECIL requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "BECIL tender listing no longer matches the expected table.") from None

        fingerprints = [sha256(body).hexdigest()]
        total_bytes = len(body)
        enriched = 0
        for notice in notices:
            if enriched >= BECIL_MAX_DETAIL_ENRICHMENTS:
                break
            detail_url = notice.get("notice_url")
            if not detail_url or notice["url"] != detail_url:
                continue
            check_robots(detail_url, robots_url, allowed_redirect_hosts=self.allowed_redirect_hosts, profile=STANDARD_PROFILE)
            detail_body = public_get(
                detail_url,
                content_type="text/html",
                limit=HTML_LIMIT,
                allowed_redirect_hosts=self.allowed_redirect_hosts,
                profile=STANDARD_PROFILE,
            )
            try:
                enrich_becil_notice(notice, detail_body.decode("utf-8-sig"), detail_url)
            except (ValueError, UnicodeError):
                if has_captcha(detail_body.decode("utf-8", errors="replace")):
                    raise FetchError("CAPTCHA_REQUIRED", "BECIL requested a CAPTCHA on a detail page.") from None
                raise FetchError("PARSE_ERROR", "BECIL tender detail page no longer matches the expected layout.") from None
            fingerprints.append(sha256(detail_body).hexdigest())
            total_bytes += len(detail_body)
            enriched += 1

        scope = f"{self.scope} Observed {len(notices)} notices on {page.key} ({enriched} enriched via /node/ detail)."
        return FetchedPage(notices, total_bytes, stable_hash(*fingerprints), page, scope_limit=scope)


# ==============================================================================
# 2. HSCC (India) Limited — Hospital Services Consultancy Corporation
# ==============================================================================


def hscc_document_route(value: str) -> tuple[str, str] | None:
    """Strictly validate an official HSCC tender PDF/DOC/XLS URL (HTTP-only host; port 443 rejects TLS 1.2+)."""
    return _validate_doc_route(
        value,
        allowed_hosts=HSCC_HOSTS,
        canonical_host="hsccltd.co.in",
        path_pattern=HSCC_DOC_PATH,
        allowed_schemes=("http", "https"),
        canonical_scheme="http",
    )


def parse_hscc_listing(html: str, page: PageSpec) -> list[dict]:
    table = LabeledTable("hscc-tenders", match_classes={"table", "table-striped", "table-bordered"})
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(c.text for c in table.rows[0]) != HSCC_HEADERS:
        raise ValueError("The HSCC tender table is missing or its headers changed.")

    notices: list[dict] = []
    seen: set[str] = set()
    for row in table.rows[1:]:
        # HSCC inserts empty <td colspan="5"> spacer rows between entries.
        if len(row) < len(HSCC_HEADERS):
            continue
        serial = row[0].text.rstrip(".").strip()
        if not serial.isdecimal():
            continue
        raw_item = _clean_text(row[2].text)
        if not raw_item or excluded_institution(raw_item):
            continue

        docs: list[tuple[str, str]] = []
        unknown = 0
        for href in dict.fromkeys(row[2].links):
            route = hscc_document_route(urljoin(page.url, href))
            if route:
                docs.append(route)
            else:
                unknown += 1
        primary = next((u for u, ext in docs if ext == "pdf"), docs[0][0] if docs else None)

        inst_ref_match = HSCC_INLINE_REF.search(raw_item)
        inst_ref = inst_ref_match.group(1) if inst_ref_match else None
        title = HSCC_INLINE_REF.sub("", raw_item).strip().strip('"').strip() or raw_item

        key = stable_hash(HSCC_SOURCE, primary or f"{serial}:{row[1].text}:{title}")
        if key in seen:
            continue
        seen.add(key)

        issue_date = parse_flexible_date(row[1].text)
        closing_date = parse_flexible_date(row[3].text)
        opening_date = parse_flexible_date(row[4].text)
        if issue_date and closing_date and closing_date < issue_date:
            closing_date = None

        supplemental = _is_supplemental(title)
        reference = _extract_reference(raw_item, primary, fallback=inst_ref)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": reference,
            "institution_reference": inst_ref,
            "listing_title": title,
            "url": primary or page.url,
            "linked_notices": [{"label": "Additional listed document", "url": u} for u, _ in docs if u != primary],
            "unreviewed_related_count": unknown,
            "listed_start_date": issue_date,
            "listed_end_date": None if supplemental else closing_date,
            "listed_end_date_text": _clean_text(row[3].text) or None,
            "listed_opening_date": opening_date,
            **_classify_equipment(title, has_document=bool(primary), supplemental=supplemental),
        })
    if not notices:
        raise ValueError("No tender rows were parsed from the HSCC listing.")
    return notices


class HSCCAdapter(ListingAdapter):
    # HSCC's official host hsccltd.co.in rejects TLS 1.2+ on port 443 and serves tender.html + PDFs
    # over plain HTTP (as linked from https://hsccindia.com/). Automatic document verification is
    # enabled via the narrowly scoped PLAIN_HTTP_DOCUMENT_ALLOWLIST in auto_verify_sources with
    # strict host/redirect allowlisting and %PDF-/magic-byte validation.
    auto_documents = True
    document_hosts = HSCC_HOSTS
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")
    allowed_redirect_hosts = HSCC_HOSTS

    def __init__(self) -> None:
        super().__init__(
            HSCC_SOURCE,
            (PageSpec("tenders", 1, HSCC_LISTING_URL),),
            parse_hscc_listing,
            "hscc-tenders-v1",
            "Public HSCC (India) Ltd. tender register (http://hsccltd.co.in/tender.html, officially linked "
            "from https://hsccindia.com/; port 443 rejects TLS 1.2+, so listing ingestion and official "
            "document verification use the narrowly scoped plain-HTTP allowlist for hsccltd.co.in with "
            "strict host/redirect pinning and file magic-byte validation). Verify GeM/CPPP/TenderWizard "
            "schedules separately.",
        )

    def document_route(self, value: str) -> tuple[str, str] | None:
        return hscc_document_route(value)

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified HSCC listing.")
        robots_url = f"{HSCC_ORIGIN}/robots.txt"
        check_robots(page.url, robots_url, allowed_redirect_hosts=self.allowed_redirect_hosts, profile=STANDARD_PROFILE)
        body = public_get(
            page.url,
            content_type="text/html",
            limit=HTML_LIMIT,
            allowed_redirect_hosts=self.allowed_redirect_hosts,
            profile=STANDARD_PROFILE,
        )
        try:
            notices = self.parser(body.decode("utf-8-sig"), page)
        except (ValueError, UnicodeError):
            if has_captcha(body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "HSCC requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "HSCC tender listing no longer matches the expected table.") from None
        scope = f"{self.scope} Observed {len(notices)} tender notices."
        return FetchedPage(notices, len(body), sha256(body).hexdigest(), page, scope_limit=scope)


# ==============================================================================
# 3. CSIR-CSIO Chandigarh — Central Scientific Instruments Organisation
# ==============================================================================


def csio_document_route(value: str) -> tuple[str, str] | None:
    """Strictly validate an official CSIR-CSIO first-party PurchaseTender document URL."""
    return _validate_doc_route(
        value,
        allowed_hosts=CSIO_HOSTS,
        canonical_host="www.csio.res.in",
        path_pattern=CSIO_DOC_PATH,
    )


class _CSIOPurchaseTable(LabeledTable):
    """Match CSIR-CSIO's bordered PurchaseTenders table."""

    def handle_starttag(self, tag, attrs):
        attr_map = dict(attrs)
        if tag == "table" and not self.depth and not self.closed and attr_map.get("border") == "1":
            attrs = [*attrs, ("id", self.table_id)]
        super().handle_starttag(tag, attrs)


def parse_csio_listing(html: str, page: PageSpec) -> list[dict]:
    table = _CSIOPurchaseTable("csio-purchase-tenders")
    table.feed(html)
    table.close()
    if not table.closed or len(table.rows) < 2:
        raise ValueError("The CSIR-CSIO PurchaseTenders table is missing or empty.")
    header = tuple(c.text.lower() for c in table.rows[0])
    if len(header) != 4 or "s.no" not in header[0] or "title" not in header[1] or "description" not in header[2]:
        raise ValueError("The CSIR-CSIO PurchaseTenders table headers changed.")

    notices: list[dict] = []
    seen: set[str] = set()
    for row in table.rows[1:]:
        if len(row) != 4:
            continue
        serial = row[0].text.strip()
        if not serial.isdecimal():
            continue
        ref_cell = _clean_text(row[1].text)
        desc = _clean_text(row[2].text)
        if not desc or excluded_institution(f"{ref_cell} {desc}"):
            continue

        updated_match = CSIO_UPDATED_DATE.search(ref_cell)
        updated_date = updated_match.group(1) if updated_match else None
        raw_ref_part = CSIO_UPDATED_DATE.sub("", ref_cell)
        raw_ref_part = re.sub(r"Last\s+Updated\s+on\s*:.*$", "", raw_ref_part, flags=re.I).strip()
        inst_ref = CSIO_REF_PREFIX.sub("", raw_ref_part).strip() or None

        docs: list[tuple[str, str]] = []
        unknown = 0
        for href in dict.fromkeys(row[3].links):
            route = csio_document_route(urljoin(page.url, href))
            if route:
                docs.append(route)
            else:
                unknown += 1
        primary = next((u for u, ext in docs if ext == "pdf"), docs[0][0] if docs else None)

        key = stable_hash(CSIO_SOURCE, primary or f"{inst_ref or serial}:{desc}")
        if key in seen:
            continue
        seen.add(key)

        supplemental = _is_supplemental(desc)
        reference = _extract_reference(f"{ref_cell} {desc}", primary, fallback=inst_ref)
        pub_date = updated_date or parse_flexible_date(raw_ref_part)
        combined_for_classify = f"{desc} ({inst_ref})" if inst_ref and "biomedical" in inst_ref.lower() else desc
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": reference,
            "institution_reference": inst_ref,
            "listing_title": desc,
            "url": primary or page.url,
            "linked_notices": [{"label": "Additional listed document", "url": u} for u, _ in docs if u != primary],
            "unreviewed_related_count": unknown,
            "listed_start_date": pub_date,
            **_classify_equipment(combined_for_classify, has_document=bool(primary), supplemental=supplemental),
        })
    if not notices:
        raise ValueError("No tender rows were parsed from the CSIR-CSIO listing.")
    return notices


class CSIOAdapter(ListingAdapter):
    auto_documents = True
    document_hosts = CSIO_HOSTS
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")
    allowed_redirect_hosts = CSIO_HOSTS

    def __init__(self) -> None:
        super().__init__(
            CSIO_SOURCE,
            (PageSpec("purchase-tenders", 1, CSIO_LISTING_URL),),
            parse_csio_listing,
            "csir-csio-purchase-v1",
            "Public CSIR-CSIO Chandigarh PurchaseTenders.php register with GeM/CSIO bid references, "
            "last-updated timestamps, and direct /upload/PurchaseTender/*.pdf documents. Verify live "
            "closing deadlines and specifications in the attached PDFs and GeM.",
        )

    def document_route(self, value: str) -> tuple[str, str] | None:
        return csio_document_route(value)

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified CSIR-CSIO listing.")
        robots_url = f"{CSIO_ORIGIN}/robots.txt"
        check_robots(page.url, robots_url, allowed_redirect_hosts=self.allowed_redirect_hosts, profile=STANDARD_PROFILE)
        body = public_get(
            page.url,
            content_type="text/html",
            limit=HTML_LIMIT,
            allowed_redirect_hosts=self.allowed_redirect_hosts,
            profile=STANDARD_PROFILE,
        )
        try:
            notices = self.parser(body.decode("utf-8-sig"), page)
        except (ValueError, UnicodeError):
            if has_captcha(body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "CSIR-CSIO requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "CSIR-CSIO purchase tenders table no longer matches the expected layout.") from None
        scope = f"{self.scope} Observed {len(notices)} purchase tenders."
        return FetchedPage(notices, len(body), sha256(body).hexdigest(), page, scope_limit=scope)


# ==============================================================================
# 4. IISER Mohali — Notice Portal Tender & Quotation Invitations
# ==============================================================================


def iiser_mohali_document_route(value: str) -> tuple[str, str] | None:
    """Strictly validate an official IISER Mohali noticeportal attachment URL."""
    return _validate_doc_route(
        value,
        allowed_hosts=IISER_HOSTS,
        canonical_host="web.iisermohali.ac.in",
        path_pattern=IISER_DOC_PATH,
    )


def _iiser_detail_url(base_url: str, href: str) -> str | None:
    try:
        parsed = urlsplit(urljoin(base_url, href.strip()))
    except ValueError:
        return None
    if parsed.scheme != "https" or parsed.netloc.lower() != "web.iisermohali.ac.in" or parsed.query or parsed.fragment:
        return None
    if not any(parsed.path.startswith(prefix) and len(parsed.path) > len(prefix) for prefix in IISER_DETAIL_PREFIXES):
        return None
    return urlunsplit(("https", "web.iisermohali.ac.in", parsed.path, "", ""))


class _IISERDetailParser(HTMLParser):
    """Extract datePublished and attachment URLs from an IISER Mohali Joomla article."""

    def __init__(self) -> None:
        super().__init__()
        self.published_date: str | None = None
        self.attachments: list[tuple[str, str]] = []
        self._active_href: str | None = None
        self._label_buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag == "time" and d.get("itemprop") == "datePublished" and d.get("datetime"):
            self.published_date = parse_flexible_date(d["datetime"])
        elif tag == "a" and d.get("href"):
            classes = set((d.get("class") or "").split())
            if "at_url" in classes or "/noticeportal/attachments/article/" in d["href"]:
                self._active_href = d["href"]
                self._label_buf = []

    def handle_data(self, data):
        if self._active_href is not None:
            self._label_buf.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._active_href is not None:
            label = _clean_text("".join(self._label_buf)) or "Listed tender attachment"
            self.attachments.append((self._active_href, label))
            self._active_href = None


def parse_iiser_detail(html: str, detail_url: str) -> dict:
    parser = _IISERDetailParser()
    parser.feed(html)
    parser.close()
    docs: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    unknown = 0
    for href, label in parser.attachments:
        route = iiser_mohali_document_route(urljoin(detail_url, href))
        if route:
            url, ext = route
            if url not in seen:
                seen.add(url)
                docs.append((url, ext, label))
        else:
            unknown += 1
    return {
        "published_date": parser.published_date,
        "docs": docs,
        "unknown": unknown,
    }


def enrich_iiser_notice(notice: dict, detail_html: str, detail_url: str) -> None:
    parsed = parse_iiser_detail(detail_html, detail_url)
    docs = parsed["docs"]
    primary = next((u for u, ext, _ in docs if ext == "pdf"), docs[0][0] if docs else None)
    if primary:
        notice["url"] = primary
        if not notice.get("reference"):
            notice["reference"] = _extract_reference(notice["listing_title"], primary)
        signals = _classify_equipment(
            notice["listing_title"],
            has_document=True,
            supplemental=notice["kind"] == "supplemental",
        )
        notice.update(signals)
    notice["linked_notices"] = [
        {"label": label, "url": u} for u, _, label in docs if u != primary
    ]
    notice["unreviewed_related_count"] = parsed["unknown"]
    if parsed["published_date"] and not notice.get("listed_start_date"):
        notice["listed_start_date"] = parsed["published_date"]


def parse_iiser_listing(html: str, page: PageSpec) -> list[dict]:
    table = LabeledTable("iiser-tenders", match_classes={"com-content-category__table"})
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(c.text for c in table.rows[0]) != IISER_HEADERS:
        raise ValueError("The IISER Mohali noticeportal table is missing or its headers changed.")
    if len(table.rows) == 1:
        raise ValueError("No tender rows were found on the IISER Mohali listing.")

    notices: list[dict] = []
    seen: set[str] = set()
    for row in table.rows[1:]:
        if len(row) != len(IISER_HEADERS) or not row[0].text:
            raise ValueError("An IISER Mohali tender row has an unexpected layout.")
        title = _clean_text(row[0].text)
        author = _clean_text(row[1].text)
        if not title or excluded_institution(title):
            continue

        detail_url = None
        for href in row[0].links:
            detail_url = _iiser_detail_url(page.url, href)
            if detail_url:
                break

        key = stable_hash(IISER_SOURCE, detail_url or f"{author}:{title}")
        if key in seen:
            continue
        seen.add(key)

        supplemental = _is_supplemental(title)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": _extract_reference(title),
            "listing_category": author or None,
            "listing_title": title,
            "notice_url": detail_url,
            "url": detail_url or page.url,
            "linked_notices": [],
            "unreviewed_related_count": 0,
            **_classify_equipment(title, has_document=bool(detail_url), supplemental=supplemental),
        })
    return notices


class IISERMohaliAdapter(ListingAdapter):
    auto_documents = True
    document_hosts = IISER_HOSTS
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")
    allowed_redirect_hosts = ("web.iisermohali.ac.in", "www.iisermohali.ac.in")

    def __init__(self) -> None:
        super().__init__(
            IISER_SOURCE,
            IISER_PAGES,
            parse_iiser_listing,
            "iiser-mohali-noticeportal-v1",
            "Public IISER Mohali Joomla noticeportal (Tender Invitation p1 in Quick; pages 1-3 + Quotation "
            "Invitation in Deep) with bounded article detail enrichment for /noticeportal/attachments/article/ "
            "PDFs/XLS and publication dates. GeM bid files are linked when attached.",
        )

    def document_route(self, value: str) -> tuple[str, str] | None:
        return iiser_mohali_document_route(value)

    def plan(self) -> list[PageSpec]:
        return [IISER_PAGES[0]]

    def plan_deep(self) -> list[PageSpec]:
        return list(IISER_PAGES)

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified IISER Mohali listing.")
        robots_url = f"{IISER_ORIGIN}/robots.txt"
        check_robots(page.url, robots_url, allowed_redirect_hosts=self.allowed_redirect_hosts, profile=STANDARD_PROFILE)
        body = public_get(
            page.url,
            content_type="text/html",
            limit=HTML_LIMIT,
            allowed_redirect_hosts=self.allowed_redirect_hosts,
            profile=STANDARD_PROFILE,
        )
        try:
            notices = self.parser(body.decode("utf-8-sig"), page)
        except (ValueError, UnicodeError):
            if has_captcha(body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "IISER Mohali requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "IISER Mohali tender listing no longer matches the expected table.") from None

        fingerprints = [sha256(body).hexdigest()]
        total_bytes = len(body)
        enriched = 0
        for notice in notices:
            if enriched >= IISER_MAX_DETAIL_ENRICHMENTS:
                break
            detail_url = notice.get("notice_url")
            if not detail_url:
                continue
            # Prioritize medical/equipment candidates and Purchase & Stores rows; enrich up to cap.
            is_purchase = (notice.get("listing_category") or "").lower() != "iwd"
            if not (notice["categories"] or notice.get("potential_medical") or is_purchase):
                continue
            check_robots(detail_url, robots_url, allowed_redirect_hosts=self.allowed_redirect_hosts, profile=STANDARD_PROFILE)
            detail_body = public_get(
                detail_url,
                content_type="text/html",
                limit=HTML_LIMIT,
                allowed_redirect_hosts=self.allowed_redirect_hosts,
                profile=STANDARD_PROFILE,
            )
            try:
                enrich_iiser_notice(notice, detail_body.decode("utf-8-sig"), detail_url)
            except (ValueError, UnicodeError):
                if has_captcha(detail_body.decode("utf-8", errors="replace")):
                    raise FetchError("CAPTCHA_REQUIRED", "IISER Mohali requested a CAPTCHA on a detail page.") from None
                raise FetchError("PARSE_ERROR", "IISER Mohali detail page no longer matches the expected schema.") from None
            fingerprints.append(sha256(detail_body).hexdigest())
            total_bytes += len(detail_body)
            enriched += 1

        scope = f"{self.scope} Observed {len(notices)} rows on {page.key} ({enriched} enriched with attachments)."
        return FetchedPage(notices, total_bytes, stable_hash(*fingerprints), page, scope_limit=scope)


# ==============================================================================
# 5. GMC Handwara — Government Medical College, Handwara (J&K)
# ==============================================================================


def gmc_handwara_document_route(value: str) -> tuple[str, str] | None:
    """Strictly validate an official GMC Handwara first-party /pdf/ document URL."""
    return _validate_doc_route(
        value,
        allowed_hosts=GMC_HANDWARA_HOSTS,
        canonical_host="www.gmchandwara.co.in",
        path_pattern=GMC_HANDWARA_DOC_PATH,
    )


def parse_gmc_handwara_listing(html: str, page: PageSpec) -> list[dict]:
    table = LabeledTable("gmc-handwara-tenders", match_classes={"table", "table-bordered"})
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(c.text for c in table.rows[0]) != GMC_HANDWARA_HEADERS:
        raise ValueError("The GMC Handwara tender table is missing or its headers changed.")
    if len(table.rows) == 1:
        raise ValueError("No tender rows were found on the GMC Handwara listing.")

    notices: list[dict] = []
    seen: set[str] = set()
    for row in table.rows[1:]:
        if len(row) != len(GMC_HANDWARA_HEADERS):
            raise ValueError("A GMC Handwara tender row has an unexpected layout.")
        serial = row[0].text.rstrip(".").strip()
        title = _clean_text(row[1].text)
        if not serial.isdecimal() or not title:
            raise ValueError("A GMC Handwara tender row has invalid serial or title.")
        if excluded_institution(title):
            continue

        docs: list[tuple[str, str]] = []
        unknown = 0
        for href in dict.fromkeys(row[2].links):
            route = gmc_handwara_document_route(urljoin(page.url, href))
            if route:
                docs.append(route)
            else:
                unknown += 1
        primary = next((u for u, ext in docs if ext == "pdf"), docs[0][0] if docs else None)

        key = stable_hash(GMC_HANDWARA_SOURCE, primary or f"{serial}:{title}")
        if key in seen:
            continue
        seen.add(key)

        supplemental = _is_supplemental(title)
        doc_date = parse_flexible_date(title)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": _extract_reference(title, primary),
            "listing_title": title,
            "url": primary or page.url,
            "linked_notices": [{"label": "Additional listed document", "url": u} for u, _ in docs if u != primary],
            "unreviewed_related_count": unknown,
            "listed_document_date": doc_date,
            **_classify_equipment(title, has_document=bool(primary), supplemental=supplemental),
        })
    return notices


class GMCHandwaraAdapter(ListingAdapter):
    auto_documents = True
    document_hosts = GMC_HANDWARA_HOSTS
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")
    allowed_redirect_hosts = GMC_HANDWARA_HOSTS

    def __init__(self) -> None:
        super().__init__(
            GMC_HANDWARA_SOURCE,
            (PageSpec("tenders", 1, GMC_HANDWARA_URL),),
            parse_gmc_handwara_listing,
            "gmc-handwara-tenders-v1",
            "Public GMC Handwara tender table (/tender.php) with direct first-party /pdf/*.pdf downloads. "
            "Listing rows omit structured closing dates; verify deadlines and BOQs inside the attached PDFs "
            "and Jammu & Kashmir eTenders / GeM.",
        )

    def document_route(self, value: str) -> tuple[str, str] | None:
        return gmc_handwara_document_route(value)

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified GMC Handwara listing.")
        robots_url = f"{GMC_HANDWARA_ORIGIN}/robots.txt"
        check_robots(page.url, robots_url, allowed_redirect_hosts=self.allowed_redirect_hosts, profile=STANDARD_PROFILE)
        body = public_get(
            page.url,
            content_type="text/html",
            limit=HTML_LIMIT,
            allowed_redirect_hosts=self.allowed_redirect_hosts,
            profile=STANDARD_PROFILE,
        )
        try:
            notices = self.parser(body.decode("utf-8-sig"), page)
        except (ValueError, UnicodeError):
            if has_captcha(body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "GMC Handwara requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "GMC Handwara tender listing no longer matches the expected table.") from None
        scope = f"{self.scope} Observed {len(notices)} tender rows."
        return FetchedPage(notices, len(body), sha256(body).hexdigest(), page, scope_limit=scope)


# ==============================================================================
# 6. GMC Rudrapur — Pt. Ram Sumer Shukla Government Medical College (Uttarakhand)
# ==============================================================================


def gmc_rudrapur_document_route(value: str) -> tuple[str, str] | None:
    """Strictly validate an official GMC Rudrapur first-party /admin/tender/ document URL."""
    return _validate_doc_route(
        value,
        allowed_hosts=GMC_RUDRAPUR_HOSTS,
        canonical_host="www.gmcrudrapur.com",
        path_pattern=GMC_RUDRAPUR_DOC_PATH,
    )


def parse_gmc_rudrapur_listing(html: str, page: PageSpec) -> list[dict]:
    table = LabeledTable("gmc-rudrapur-tenders", match_classes={"table", "table-bordered"})
    table.feed(html)
    table.close()
    if not table.closed or len(table.rows) < 2:
        raise ValueError("The GMC Rudrapur tender table is missing or empty.")
    header = tuple(c.text.lower() for c in table.rows[0])
    if len(header) != 3 or "s.no" not in header[0] or "information" not in header[1]:
        raise ValueError("The GMC Rudrapur tender table headers changed.")

    notices: list[dict] = []
    seen: set[str] = set()
    for row in table.rows[1:]:
        if len(row) != 3:
            raise ValueError("A GMC Rudrapur tender row has an unexpected layout.")
        serial = row[0].text.rstrip(".").strip()
        raw_info = _clean_text(row[1].text)
        if not serial.isdecimal() or not raw_info:
            raise ValueError("A GMC Rudrapur tender row has invalid serial or information cell.")
        if excluded_institution(raw_info):
            continue

        docs: list[tuple[str, str]] = []
        unknown = 0
        for href in dict.fromkeys(row[2].links + row[1].links):
            route = gmc_rudrapur_document_route(urljoin(page.url, href))
            if route:
                docs.append(route)
            else:
                unknown += 1
        primary = next((u for u, ext in docs if ext == "pdf"), docs[0][0] if docs else None)

        key = stable_hash(GMC_RUDRAPUR_SOURCE, primary or f"{serial}:{raw_info[:160]}")
        if key in seen:
            continue
        seen.add(key)

        supplemental = _is_supplemental(raw_info)
        end_date = None
        if m := re.search(r"last\s+date\s+([0-9]{1,2}\s+[A-Za-z]+\s+20\d{2}|[0-9]{1,2}[./-][0-9]{1,2}[./-]20\d{2})", raw_info, re.I):
            end_date = parse_flexible_date(m.group(1))
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": _extract_reference(raw_info, primary),
            "listing_title": raw_info[:260],
            "url": primary or page.url,
            "linked_notices": [{"label": "Additional listed document", "url": u} for u, _ in docs if u != primary],
            "unreviewed_related_count": unknown,
            "listed_end_date": None if supplemental else end_date,
            **_classify_equipment(raw_info, has_document=bool(primary), supplemental=supplemental),
        })
    return notices


class GMCRudrapurAdapter(ListingAdapter):
    auto_documents = True
    document_hosts = GMC_RUDRAPUR_HOSTS
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")
    allowed_redirect_hosts = GMC_RUDRAPUR_HOSTS

    def __init__(self) -> None:
        super().__init__(
            GMC_RUDRAPUR_SOURCE,
            (PageSpec("tenders", 1, GMC_RUDRAPUR_URL),),
            parse_gmc_rudrapur_listing,
            "gmc-rudrapur-tenders-v1",
            "Public Pt. Ram Sumer Shukla GMC Rudrapur tender table (/tender.php) with direct first-party "
            "/admin/tender/*.pdf downloads. Uttarakhand eTenders (Principal Government Medical College Rudrapur) "
            "and GeM separately publish formal e-tenders.",
        )

    def document_route(self, value: str) -> tuple[str, str] | None:
        return gmc_rudrapur_document_route(value)

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified GMC Rudrapur listing.")
        robots_url = f"{GMC_RUDRAPUR_ORIGIN}/robots.txt"
        check_robots(page.url, robots_url, allowed_redirect_hosts=self.allowed_redirect_hosts, profile=STANDARD_PROFILE)
        body = public_get(
            page.url,
            content_type="text/html",
            limit=HTML_LIMIT,
            allowed_redirect_hosts=self.allowed_redirect_hosts,
            profile=STANDARD_PROFILE,
        )
        try:
            notices = self.parser(body.decode("utf-8-sig"), page)
        except (ValueError, UnicodeError):
            if has_captcha(body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "GMC Rudrapur requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "GMC Rudrapur tender listing no longer matches the expected table.") from None
        scope = f"{self.scope} Observed {len(notices)} tender rows."
        return FetchedPage(notices, len(body), sha256(body).hexdigest(), page, scope_limit=scope)


NEW_HEALTHCARE_ADAPTERS: dict[str, SourceAdapter] = {
    BECIL_SOURCE: BECILAdapter(),
    HSCC_SOURCE: HSCCAdapter(),
    CSIO_SOURCE: CSIOAdapter(),
    IISER_SOURCE: IISERMohaliAdapter(),
    GMC_HANDWARA_SOURCE: GMCHandwaraAdapter(),
    GMC_RUDRAPUR_SOURCE: GMCRudrapurAdapter(),
}

__all__ = [
    "BECILAdapter",
    "CSIOAdapter",
    "GMCHandwaraAdapter",
    "GMCRudrapurAdapter",
    "HSCCAdapter",
    "IISERMohaliAdapter",
    "NEW_HEALTHCARE_ADAPTERS",
    "becil_document_route",
    "csio_document_route",
    "gmc_handwara_document_route",
    "gmc_rudrapur_document_route",
    "hscc_document_route",
    "iiser_mohali_document_route",
]
