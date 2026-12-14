"""Public institutional tender adapters unlocked from Wave A/B live verification.

Covers seven robots-permitted, TLS-verified official institutional registers:
  1. pilbs-mohali              — PILBS Mohali (/en/downloads/tenders/)
  2. aiims-central             — AIIMS New Delhi central register (excludes NCI Jhajjar rows)
  3. aiims-nci-jhajjar         — AIIMS NCI Jhajjar (disjoint slice of the AIIMS central feed)
  4. aiims-bathinda            — AIIMS Bathinda (ProcurementTypes.aspx ASP.NET categories)
  5. pgimer-satellites         — PGIMER Satellite Centres (Sangrur/Una/Ferozepur/Mullanpur slice)
  6. haryana-health            — Haryana Health Department (S3WaaS active + archived tenders)
  7. haryana-medical-education — DMER Haryana (/site/Dmer/tender)

Every adapter declares ``auto_documents = True``, ``document_hosts``, and a strict
``document_route(value)`` method so ``auto_verify_sources`` automatically handles PDF/DOC
retrieval, hashing, storage, and OCR without modifying ``auto_verify_sources.py``.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from hashlib import sha256
from html.parser import HTMLParser
from http.cookiejar import CookieJar
import re
from urllib.parse import parse_qsl, quote, unquote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPCookieProcessor, HTTPSHandler, ProxyHandler, build_opener
from zoneinfo import ZoneInfo

from .institutional import InstitutionalListingAdapter, listed_date
from .institutional_candidates import NON_ACQUISITION, SUPPLEMENTAL, equipment_signals
from .listings import ListingAdapter, excluded_institution, stable_hash
from .public_http import (
    BoundedRedirectHandler,
    HTML_LIMIT,
    TLS_CONTEXT,
    check_robots,
    has_captcha,
    public_form_post,
    public_get,
)
from .punjab_institutions import (
    ACCESSORY_ONLY,
    SERVICE_ONLY,
    SUPPLEMENT,
    extract_official_reference,
    filename_dated_iso,
)
from .regional_institutions import EXTRA_NON_ACQUISITION
from .tables import PublicTable, table_rows
from .types import FetchedPage, FetchError, PageSpec

IST = ZoneInfo("Asia/Kolkata")
ALLOWED_DOC_EXTENSIONS = frozenset({"pdf", "doc", "docx", "xls", "xlsx"})

# --- Source Constants ---

PILBS_SOURCE = "pilbs-mohali"
PILBS_ORIGIN = "https://pilbs.punjab.gov.in"
PILBS_URL = f"{PILBS_ORIGIN}/en/downloads/tenders/"
PILBS_HEADERS = ("S.No", "Title", "Download File")

AIIMS_CENTRAL_SOURCE = "aiims-central"
AIIMS_NCI_SOURCE = "aiims-nci-jhajjar"
AIIMS_ORIGIN = "https://www.aiims.edu"
AIIMS_LISTING_URL = f"{AIIMS_ORIGIN}/index.php/en/tenders/aiims-tender"
AIIMS_HEADERS = ("S. No.", "Tender Category", "Tender Title", "Date of Publishing", "Date of Closing")
AIIMS_MAX_DETAIL_ENRICHMENTS = 12
AIIMS_HOSTS = frozenset({"www.aiims.edu", "aiims.edu"})

# Disjoint institutional boundary between aiims-nci-jhajjar and aiims-central.
NCI_JHAJJAR_SCOPE = re.compile(
    r"\b(?:nci[- ]?aiims|aiims[- ]?nci|national\s+cancer\s+institute(?:\s+jhajjar)?|"
    r"nci\b.{0,30}\bjhajjar|\bjhajjar\b|\bbadsa\b)\b",
    re.I,
)

AIIMS_BATHINDA_SOURCE = "aiims-bathinda"
AIIMS_BATHINDA_ORIGIN = "https://aiimsbathinda.edu.in"
AIIMS_BATHINDA_URL = f"{AIIMS_BATHINDA_ORIGIN}/ProcurementTypes.aspx"
AIIMS_BATHINDA_HEADERS = ("#", "Tender Ref.", "Title", "Start Date", "End Date", "Related Links")
AIIMS_BATHINDA_HOSTS = frozenset({"aiimsbathinda.edu.in", "www.aiimsbathinda.edu.in"})
AIIMS_BATHINDA_PAGES = (
    PageSpec("open-tenders", 1, f"{AIIMS_BATHINDA_URL}#open-tenders"),
    PageSpec("limited-tenders", 2, f"{AIIMS_BATHINDA_URL}#limited-tenders"),
    PageSpec("quotations", 3, f"{AIIMS_BATHINDA_URL}#quotations"),
)
AIIMS_BATHINDA_TARGETS = {
    "open-tenders": "rptProcurementsCategory$ctl02$lnkDetail",
    "limited-tenders": "rptProcurementsCategory$ctl00$lnkDetail",
    "quotations": "rptProcurementsCategory$ctl01$lnkDetail",
}

PGIMER_SATELLITES_SOURCE = "pgimer-satellites"
PGIMER_ORIGIN = "https://pgimer.edu.in"
PGIMER_LISTING_URL = f"{PGIMER_ORIGIN}/PGIMER_PORTAL/PGIMERPORTAL/Tender/JSP/View_Catg.jsp"
PGIMER_DETAIL_BASE = f"{PGIMER_ORIGIN}/PGIMER_PORTAL/PGIMERPORTAL/Tender/JSP/"
PGIMER_HEADERS = ("S.No.", "Tender", "Date of Submission", "Category")
PGIMER_HOSTS = frozenset({"pgimer.edu.in", "www.pgimer.edu.in"})
PGIMER_MAX_DETAIL_ENRICHMENTS = 12

# Strictly scope pgimer-satellites to PGIMER satellite units so main Chandigarh bids are not duplicated.
PGIMER_SATELLITE_SCOPE = re.compile(
    r"\b(?:satellite\s+cent(?:re|er)|sangrur|ferozepur|firozpur|mullanpur|"
    r"una\b(?=.{0,40}\b(?:satellite|pgi|pgimer|cent(?:re|er)|h\.?p\.?)))\b",
    re.I,
)

HARYANA_HEALTH_SOURCE = "haryana-health"
HARYANA_HEALTH_ORIGIN = "https://haryanahealth.gov.in"
HARYANA_HEALTH_ACTIVE_URL = f"{HARYANA_HEALTH_ORIGIN}/notice-category/tenders/"
HARYANA_HEALTH_ARCHIVE_URL = f"{HARYANA_HEALTH_ORIGIN}/past-notices/tenders/"
HARYANA_HEALTH_HEADERS = ("Sr. No.", "Title", "Description", "Start Date", "End Date", "File")
HARYANA_HEALTH_CDN_HOST = "cdnbbsr.s3waas.gov.in"
HARYANA_HEALTH_BUCKET_PREFIX = "/s31177967c7957072da3dc1db4ceb30e7a/uploads/"

HARYANA_DMER_SOURCE = "haryana-medical-education"
HARYANA_DMER_ORIGIN = "https://dmer.haryana.gov.in"
HARYANA_DMER_URL = f"{HARYANA_DMER_ORIGIN}/site/Dmer/tender"
HARYANA_DMER_HEADERS = ("Sr. No.", "Tender Title", "Link Of Tender", "Closing Date", "Corrigendum")
HARYANA_DMER_HOSTS = frozenset({"dmer.haryana.gov.in", "www.dmer.haryana.gov.in"})

PILBS_INLINE_REF = re.compile(r"\b(PILBS/[0-9]{4}/[A-Za-z]+/[0-9]{1,8})\b", re.I)
PILBS_FILENAME_DATED = re.compile(r"(?:^|[\s._-])dated[\s._-]+(\d{1,2})[./-](\d{1,2})[./-](20\d{2})\b", re.I)
AIIMS_DETAIL_ID = re.compile(r"(?:^|&)id=([1-9][0-9]{0,10})(?:&|$)")
PGIMER_CORR_PREFIX = re.compile(r"^\(\s*corrigendum\s+attached\s*\)\s*", re.I)


# --- Shared Helpers ---

def _safe_path_text(text: str) -> bool:
    return bool(text) and all(ch == "\xa0" or ch.isprintable() for ch in text)


def _validate_clean_path(path: str) -> bool:
    if (
        not _safe_path_text(path)
        or any(bad in path for bad in ("\\", "\x00", "?", "#", "%", "\ufffd"))
        or "//" in path
        or any(part in {".", ".."} for part in path.split("/"))
    ):
        return False
    return True


def _extract_extension(path: str, allowed: frozenset[str] = ALLOWED_DOC_EXTENSIONS) -> str | None:
    if "." not in path.rsplit("/", 1)[-1]:
        return None
    ext = path.rsplit(".", 1)[1].lower()
    return ext if ext in allowed else None


def _is_non_acquisition(title: str) -> bool:
    return bool(
        NON_ACQUISITION.search(title)
        or SERVICE_ONLY.search(title)
        or EXTRA_NON_ACQUISITION.search(title)
    )


def _is_supplemental(title: str) -> bool:
    return bool(SUPPLEMENTAL.search(title) or SUPPLEMENT.search(title))


def _parse_date_multi(value: str | None, formats: tuple[str, ...]) -> str | None:
    cleaned = " ".join((value or "").split())
    if not cleaned or cleaned.lower() in {"null", "-", "--", "na", "n/a"}:
        return None
    for fmt in formats:
        parsed = listed_date(cleaned, fmt)
        if parsed:
            return parsed
    return None


class LabeledTable(PublicTable):
    """PublicTable subclass that also records per-cell anchor text labels."""

    def __init__(self, table_id: str, *, match_classes: set[str] | None = None):
        super().__init__(table_id)
        self.match_classes = match_classes
        self._active_link: tuple[tuple[int, str], list[str]] | None = None
        self.labels: dict[tuple[int, str], str] = {}

    def handle_starttag(self, tag, attrs):
        attr_map = dict(attrs)
        if tag == "table" and not self.depth and not self.closed and self.match_classes is not None:
            classes = set((attr_map.get("class") or "").split())
            if self.match_classes <= classes:
                attrs = [*attrs, ("id", self.table_id)]
        super().handle_starttag(tag, attrs)
        if tag == "a" and self.depth == 1 and self.cell is not None and attr_map.get("href"):
            self._active_link = ((id(self.cell), attr_map["href"]), [])

    def handle_data(self, data):
        super().handle_data(data)
        if self._active_link is not None:
            self._active_link[1].append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._active_link is not None:
            key, parts = self._active_link
            label = " ".join("".join(parts).split())
            if label:
                self.labels[key] = label
            self._active_link = None
        super().handle_endtag(tag)


# ==============================================================================
# 1. PILBS Mohali (Punjab Institute of Liver and Biliary Sciences)
# ==============================================================================

def pilbs_document_route(value: str) -> tuple[str, str] | None:
    if not isinstance(value, str) or len(value) > 1600:
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme != "https" or parsed.netloc.lower() != "pilbs.punjab.gov.in" or parsed.query or parsed.fragment:
        return None
    path = unquote(parsed.path, errors="replace")
    if not _validate_clean_path(path):
        return None
    if not re.fullmatch(r"/media/documents/[^/]{1,240}\.(?:pdf|docx?|xlsx?)", path, re.I):
        return None
    ext = _extract_extension(path)
    if not ext:
        return None
    return urlunsplit(("https", "pilbs.punjab.gov.in", quote(path, safe="/+&()_-.~"), "", "")), ext


def parse_pilbs_mohali(html: str, page: PageSpec) -> list[dict]:
    table = LabeledTable("pilbs-tenders", match_classes={"table", "table-hover"})
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(c.text for c in table.rows[0]) != PILBS_HEADERS:
        raise ValueError("The PILBS Mohali tender table is missing or its headers changed.")
    if len(table.rows) == 1:
        raise ValueError("No tender rows were found on the PILBS Mohali listing.")

    notices = []
    seen = set()
    for row in table.rows[1:]:
        if len(row) != len(PILBS_HEADERS) or not row[0].text.isdecimal() or not row[1].text:
            raise ValueError("A PILBS Mohali tender row has an unexpected layout.")
        title = row[1].text
        if excluded_institution(title):
            continue
        docs: list[tuple[str, str]] = []
        unknown = 0
        for href in dict.fromkeys(row[2].links):
            route = pilbs_document_route(urljoin(page.url, href))
            if route:
                docs.append(route)
            else:
                unknown += 1
        primary = next((u for u, ext in docs if ext == "pdf"), docs[0][0] if docs else None)
        key = stable_hash(PILBS_SOURCE, primary or f"{row[0].text}:{title}")
        if key in seen:
            continue
        seen.add(key)
        supplemental = _is_supplemental(title)
        usable = bool(primary) and not supplemental and not _is_non_acquisition(title)
        classification_title = ACCESSORY_ONLY.sub("", title)
        inline_ref = PILBS_INLINE_REF.search(title)
        canonical_ref = extract_official_reference(title)
        doc_date = filename_dated_iso(primary) if primary else None
        if not doc_date and primary:
            path_text = unquote(urlsplit(primary).path, errors="replace")
            matches = PILBS_FILENAME_DATED.findall(path_text)
            if len(matches) == 1:
                day, month, year = matches[0]
                doc_date = listed_date(f"{int(day):02d}-{int(month):02d}-{year}", "%d-%m-%Y")
        notice = {
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": canonical_ref or (inline_ref.group(1) if inline_ref else None),
            "institution_reference": inline_ref.group(1) if inline_ref else None,
            "listing_title": title,
            "url": primary or page.url,
            "linked_notices": [{"label": "Additional listed document", "url": u} for u, _ in docs if u != primary],
            "unreviewed_related_count": unknown,
            **equipment_signals(classification_title, usable),
        }
        if doc_date:
            notice["listed_document_date"] = doc_date
        notices.append(notice)
    return notices


class PILBSMohaliAdapter(InstitutionalListingAdapter):
    auto_documents = True
    document_hosts = ("pilbs.punjab.gov.in",)
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")

    def document_route(self, value: str) -> tuple[str, str] | None:
        return pilbs_document_route(value)


# ==============================================================================
# 2 & 3. AIIMS Central & AIIMS NCI Jhajjar (Disjoint Partition of Shared Feed)
# ==============================================================================

def aiims_document_route(value: str) -> tuple[str, str] | None:
    if not isinstance(value, str) or len(value) > 1600:
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    host = parsed.netloc.lower()
    if parsed.scheme not in {"http", "https"} or host not in AIIMS_HOSTS or parsed.query or parsed.fragment:
        return None
    path = unquote(parsed.path, errors="replace")
    if not _validate_clean_path(path):
        return None
    if not re.fullmatch(r"/images/pdf/tender/.{1,240}\.(?:pdf|docx?|xlsx?)", path, re.I):
        return None
    ext = _extract_extension(path)
    if not ext:
        return None
    return urlunsplit(("https", "www.aiims.edu", quote(path, safe="/+&()_-.~"), "", "")), ext


def _aiims_detail_url(page_url: str, href: str) -> tuple[str, str] | None:
    try:
        parsed = urlsplit(urljoin(page_url, href))
    except ValueError:
        return None
    if parsed.netloc.lower() not in AIIMS_HOSTS:
        return None
    if not parsed.path.rstrip("/").endswith("/tenders/aiims-tender"):
        return None
    match = AIIMS_DETAIL_ID.search(parsed.query)
    if not match:
        return None
    notice_id = match.group(1)
    return notice_id, f"{AIIMS_LISTING_URL}?id={notice_id}"


class AIIMSDetailParser(HTMLParser):
    """Parse <div class="detail"><div class="left">...</div><div class="right">...</div></div>."""

    def __init__(self):
        super().__init__()
        self.in_detail = False
        self.detail_depth = 0
        self.side: str | None = None
        self.side_depth = 0
        self.current_parts: list[str] = []
        self.current_links: list[str] = []
        self.pending_left: str | None = None
        self.pairs: list[tuple[str, str, list[str]]] = []

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        classes = set((d.get("class") or "").split())
        if tag == "div":
            if not self.in_detail and "detail" in classes:
                self.in_detail = True
                self.detail_depth = 1
                return
            if self.in_detail:
                self.detail_depth += 1
                if self.side is None and ("left" in classes or "right" in classes):
                    self.side = "left" if "left" in classes else "right"
                    self.side_depth = 1
                    self.current_parts = []
                    self.current_links = []
                    return
                if self.side is not None:
                    self.side_depth += 1
        if self.side is not None and tag == "a" and d.get("href"):
            self.current_links.append(d["href"])

    def handle_data(self, data):
        if self.side is not None:
            self.current_parts.append(data)

    def handle_endtag(self, tag):
        if tag == "div" and self.in_detail:
            if self.side is not None:
                self.side_depth -= 1
                if self.side_depth == 0:
                    text = " ".join("".join(self.current_parts).split())
                    if self.side == "left":
                        self.pending_left = text
                    else:
                        self.pairs.append((self.pending_left or "", text, list(dict.fromkeys(self.current_links))))
                        self.pending_left = None
                    self.side = None
            self.detail_depth -= 1
            if self.detail_depth == 0:
                self.in_detail = False


def parse_aiims_detail(html: str, detail_url: str) -> dict:
    parser = AIIMSDetailParser()
    parser.feed(html)
    parser.close()
    if not parser.pairs:
        raise ValueError("AIIMS tender detail block is missing.")

    docs: list[tuple[str, str]] = []
    seen_docs: set[str] = set()
    unknown = 0
    ref_candidates: list[str] = []
    inst_ref: str | None = None
    upload_date: str | None = None
    closing_date: str | None = None
    opening_date: str | None = None

    for left, right, links in parser.pairs:
        left_low = left.lower()
        if any(k in left_low for k in ("tender no", "proposal no", "bid no", "ref")):
            ref_candidates.extend((left, right))
            if not inst_ref:
                inst_ref = right or left
        elif "uploading" in left_low or "publishing" in left_low:
            upload_date = _parse_date_multi(right, ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"))
        elif "closing" in left_low:
            closing_date = _parse_date_multi(right, ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"))
        elif "opening" in left_low:
            opening_date = _parse_date_multi(right, ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"))
        for href in links:
            route = aiims_document_route(urljoin(detail_url, href))
            if route:
                if route[0] not in seen_docs:
                    seen_docs.add(route[0])
                    docs.append(route)
            else:
                unknown += 1

    canonical_ref = extract_official_reference(" ".join(ref_candidates))
    return {
        "docs": docs,
        "unknown": unknown,
        "canonical_ref": canonical_ref,
        "institution_reference": inst_ref,
        "upload_date": upload_date,
        "closing_date": closing_date,
        "opening_date": opening_date,
    }


def is_nci_jhajjar_notice(title: str) -> bool:
    """Return True if an AIIMS central listing row belongs to NCI-AIIMS Badsa/Jhajjar."""
    return bool(NCI_JHAJJAR_SCOPE.search(title or ""))


def parse_aiims_listing(html: str, page: PageSpec, *, source: str, nci_only: bool) -> list[dict]:
    table = LabeledTable("aiims-tenders", match_classes={"aiimstender"})
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(c.text for c in table.rows[0]) != AIIMS_HEADERS:
        raise ValueError("The AIIMS tender table is missing or its headers changed.")
    if len(table.rows) == 1:
        raise ValueError("No tender rows were found on the AIIMS listing.")

    notices = []
    seen = set()
    for row in table.rows[1:]:
        if len(row) != len(AIIMS_HEADERS) or not row[0].text.isdecimal() or not row[2].text:
            raise ValueError("An AIIMS tender row has an unexpected layout.")
        category = row[1].text
        title = row[2].text
        if excluded_institution(title):
            continue
        is_nci = is_nci_jhajjar_notice(title)
        if nci_only != is_nci:
            continue

        detail_info = None
        for href in row[2].links:
            detail_info = _aiims_detail_url(page.url, href)
            if detail_info:
                break
        notice_id = detail_info[0] if detail_info else None
        detail_url = detail_info[1] if detail_info else page.url
        key = stable_hash(source, notice_id or f"{row[3].text}:{row[4].text}:{title}")
        if key in seen:
            continue
        seen.add(key)

        pub_date = _parse_date_multi(row[3].text, ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"))
        end_date = _parse_date_multi(row[4].text, ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"))
        if pub_date and end_date and end_date < pub_date:
            end_date = None
        supplemental = _is_supplemental(title)
        usable = not supplemental and not _is_non_acquisition(title)
        classification_title = ACCESSORY_ONLY.sub("", title)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": extract_official_reference(title),
            "listing_notice_id": notice_id,
            "listing_category": category or None,
            "listing_title": title,
            "notice_url": detail_url,
            "url": detail_url,
            "linked_notices": [],
            "unreviewed_related_count": 0,
            "listed_start_date": pub_date,
            "listed_end_date": end_date,
            "listed_end_date_text": row[4].text or None,
            **equipment_signals(classification_title, usable),
        })
    return notices


def enrich_aiims_notice(notice: dict, detail_html: str, detail_url: str) -> None:
    parsed = parse_aiims_detail(detail_html, detail_url)
    docs = parsed["docs"]
    primary = next((u for u, ext in docs if ext == "pdf"), docs[0][0] if docs else None)
    if primary:
        notice["url"] = primary
    notice["linked_notices"] = [{"label": "Additional listed document", "url": u} for u, _ in docs if u != primary]
    notice["unreviewed_related_count"] = parsed["unknown"]
    if parsed["canonical_ref"] and not notice.get("reference"):
        notice["reference"] = parsed["canonical_ref"]
    if parsed["institution_reference"]:
        notice["institution_reference"] = parsed["institution_reference"]
    if parsed["upload_date"] and not notice.get("listed_start_date"):
        notice["listed_start_date"] = parsed["upload_date"]
    if parsed["closing_date"] and not notice.get("listed_end_date"):
        notice["listed_end_date"] = parsed["closing_date"]
    if parsed["opening_date"]:
        notice["listed_opening_date"] = parsed["opening_date"]


class AIIMSSharedFeedAdapter(ListingAdapter):
    """Shared base adapter for AIIMS New Delhi and NCI-AIIMS Jhajjar with disjoint row scoping."""

    auto_documents = True
    document_hosts = ("www.aiims.edu", "aiims.edu")
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")
    allowed_redirect_hosts = ("www.aiims.edu", "aiims.edu")

    def __init__(self, source: str, *, nci_only: bool, parser_version: str, scope: str):
        self.nci_only = nci_only
        super().__init__(
            source,
            (PageSpec("tenders", 1, AIIMS_LISTING_URL),),
            lambda html, page: parse_aiims_listing(html, page, source=source, nci_only=nci_only),
            parser_version,
            scope,
        )

    def document_route(self, value: str) -> tuple[str, str] | None:
        return aiims_document_route(value)

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified AIIMS listing.")
        robots_url = f"{AIIMS_ORIGIN}/robots.txt"
        check_robots(page.url, robots_url, allowed_redirect_hosts=self.allowed_redirect_hosts)
        body = public_get(
            page.url,
            content_type="text/html",
            limit=HTML_LIMIT,
            allowed_redirect_hosts=self.allowed_redirect_hosts,
        )
        try:
            notices = self.parser(body.decode("utf-8-sig"), page)
        except (ValueError, UnicodeError):
            if has_captcha(body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "AIIMS requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "AIIMS tender listing no longer matches the expected table.") from None

        fingerprints = [sha256(body).hexdigest()]
        total_bytes = len(body)
        enriched = 0
        for notice in notices:
            if enriched >= AIIMS_MAX_DETAIL_ENRICHMENTS:
                break
            detail_url = notice.get("notice_url")
            if not detail_url or detail_url == page.url:
                continue
            if not (notice["categories"] or notice.get("potential_medical") or self.nci_only):
                continue
            check_robots(detail_url, robots_url, allowed_redirect_hosts=self.allowed_redirect_hosts)
            detail_body = public_get(
                detail_url,
                content_type="text/html",
                limit=HTML_LIMIT,
                allowed_redirect_hosts=self.allowed_redirect_hosts,
            )
            try:
                enrich_aiims_notice(notice, detail_body.decode("utf-8-sig"), detail_url)
            except (ValueError, UnicodeError):
                if has_captcha(detail_body.decode("utf-8", errors="replace")):
                    raise FetchError("CAPTCHA_REQUIRED", "AIIMS requested a CAPTCHA on a detail page.") from None
                raise FetchError("PARSE_ERROR", "AIIMS tender detail page no longer matches the expected schema.") from None
            fingerprints.append(sha256(detail_body).hexdigest())
            total_bytes += len(detail_body)
            enriched += 1

        scope = f"{self.scope} Observed {len(notices)} scoped tenders ({enriched} enriched with detail PDFs)."
        return FetchedPage(notices, total_bytes, stable_hash(*fingerprints), page, scope_limit=scope)


# ==============================================================================
# 4. AIIMS Bathinda (ASP.NET ProcurementTypes.aspx Category Postbacks)
# ==============================================================================

def aiims_bathinda_document_route(value: str) -> tuple[str, str] | None:
    if not isinstance(value, str) or len(value) > 1600:
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    host = parsed.netloc.lower()
    if parsed.scheme != "https" or host not in AIIMS_BATHINDA_HOSTS or parsed.query or parsed.fragment:
        return None
    path = unquote(parsed.path, errors="replace")
    if not _validate_clean_path(path):
        return None
    if not re.fullmatch(r"/images/procurements/[^/]{1,240}\.(?:pdf|docx?|xlsx?)", path, re.I):
        return None
    ext = _extract_extension(path)
    if not ext:
        return None
    return urlunsplit(("https", "aiimsbathinda.edu.in", quote(path, safe="/+&()_-.~"), "", "")), ext


class HiddenInputsParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        if tag != "input":
            return
        d = dict(attrs)
        if (d.get("type") or "").lower() == "hidden" and d.get("name"):
            self.fields[d["name"]] = d.get("value") or ""


def extract_aspnet_hidden_fields(html: str) -> dict[str, str]:
    parser = HiddenInputsParser()
    parser.feed(html)
    parser.close()
    if "__VIEWSTATE" not in parser.fields:
        raise ValueError("AIIMS Bathinda ProcurementTypes page did not contain ASP.NET __VIEWSTATE.")
    return parser.fields


def parse_aiims_bathinda(html: str, page: PageSpec) -> list[dict]:
    table = LabeledTable("aiims-bathinda-tenders", match_classes={"datatable"})
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(c.text for c in table.rows[0]) != AIIMS_BATHINDA_HEADERS:
        raise ValueError("The AIIMS Bathinda procurement table is missing or its headers changed.")
    if len(table.rows) == 1:
        raise ValueError("No tender rows were found on the AIIMS Bathinda listing.")

    notices = []
    seen = set()
    for row in table.rows[1:]:
        if len(row) != len(AIIMS_BATHINDA_HEADERS) or not row[0].text.isdecimal() or not row[2].text:
            raise ValueError("An AIIMS Bathinda tender row has an unexpected layout.")
        raw_ref = row[1].text
        title = row[2].text
        if excluded_institution(f"{raw_ref} {title}"):
            continue

        docs: list[tuple[str, str, str]] = []
        seen_urls: set[str] = set()
        unknown = 0
        for href in dict.fromkeys(row[5].links):
            resolved = urljoin(AIIMS_BATHINDA_URL, href)
            route = aiims_bathinda_document_route(resolved)
            if route:
                url, ext = route
                if url not in seen_urls:
                    seen_urls.add(url)
                    label = table.labels.get((id(row[5]), href), "Listed document")
                    docs.append((url, ext, label))
            else:
                unknown += 1

        primary = next(
            (u for u, ext, label in docs if ext == "pdf" and not _is_supplemental(label)),
            next((u for u, ext, _ in docs if ext == "pdf"), docs[0][0] if docs else None),
        )
        start_date = _parse_date_multi(row[3].text, ("%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y"))
        end_date = _parse_date_multi(row[4].text, ("%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y"))
        if start_date and end_date and end_date < start_date:
            end_date = None

        key = stable_hash(AIIMS_BATHINDA_SOURCE, page.key, primary or f"{raw_ref}:{title}:{row[3].text}")
        if key in seen:
            continue
        seen.add(key)

        supplemental = _is_supplemental(title)
        usable = bool(primary) and not supplemental and not _is_non_acquisition(title)
        classification_title = ACCESSORY_ONLY.sub("", title)
        canonical_ref = extract_official_reference(f"{raw_ref} {title}")
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": canonical_ref or raw_ref or None,
            "institution_reference": raw_ref or None,
            "listing_category": page.key,
            "listing_title": title,
            "url": primary or AIIMS_BATHINDA_URL,
            "linked_notices": [
                {"label": label, "url": u} for u, _, label in docs if u != primary
            ],
            "unreviewed_related_count": unknown,
            "listed_start_date": start_date,
            "listed_end_date": end_date,
            "listed_end_date_text": row[4].text or None,
            **equipment_signals(classification_title, usable),
        })
    return notices


class AIIMSBathindaAdapter(ListingAdapter):
    auto_documents = True
    document_hosts = ("aiimsbathinda.edu.in", "www.aiimsbathinda.edu.in")
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")
    allowed_redirect_hosts = ("aiimsbathinda.edu.in", "www.aiimsbathinda.edu.in")

    def __init__(self):
        super().__init__(
            AIIMS_BATHINDA_SOURCE,
            AIIMS_BATHINDA_PAGES,
            parse_aiims_bathinda,
            "aiims-bathinda-procurements-v1",
            "AIIMS Bathinda public procurement categories (ProcurementTypes.aspx -> Open Tenders, "
            "Limited Tenders, and Quotations in Deep scans) with first-party /images/procurements/ PDFs. "
            "Quick covers Open Tenders and Limited Tenders; Deep adds Quotations. Verify live deadlines "
            "and amendments in the attached bid documents and GeM.",
        )

    def document_route(self, value: str) -> tuple[str, str] | None:
        return aiims_bathinda_document_route(value)

    def plan(self) -> list[PageSpec]:
        return list(AIIMS_BATHINDA_PAGES[:2])

    def plan_deep(self) -> list[PageSpec]:
        return list(AIIMS_BATHINDA_PAGES)

    def _build_session_opener(self):
        return build_opener(
            ProxyHandler({}),
            HTTPSHandler(context=TLS_CONTEXT),
            HTTPCookieProcessor(CookieJar()),
            BoundedRedirectHandler(allowed_hosts=self.allowed_redirect_hosts, max_redirects=5),
        )

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page) or page.key not in AIIMS_BATHINDA_TARGETS:
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified AIIMS Bathinda listing.")
        robots_url = f"{AIIMS_BATHINDA_ORIGIN}/robots.txt"
        check_robots(AIIMS_BATHINDA_URL, robots_url, allowed_redirect_hosts=self.allowed_redirect_hosts)

        opener = self._build_session_opener()
        entry_body = public_get(
            AIIMS_BATHINDA_URL,
            content_type="text/html",
            limit=HTML_LIMIT,
            opener=opener,
            allowed_redirect_hosts=self.allowed_redirect_hosts,
        )
        try:
            fields = extract_aspnet_hidden_fields(entry_body.decode("utf-8-sig"))
        except (ValueError, UnicodeError):
            if has_captcha(entry_body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "AIIMS Bathinda requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "AIIMS Bathinda ProcurementTypes page no longer exposes form state.") from None

        fields["__EVENTTARGET"] = AIIMS_BATHINDA_TARGETS[page.key]
        fields["__EVENTARGUMENT"] = ""
        body = public_form_post(
            AIIMS_BATHINDA_URL,
            fields,
            limit=HTML_LIMIT,
            opener=opener,
            referer=AIIMS_BATHINDA_URL,
            allowed_redirect_hosts=self.allowed_redirect_hosts,
            max_redirects=5,
        )
        try:
            notices = self.parser(body.decode("utf-8-sig"), page)
        except (ValueError, UnicodeError):
            if has_captcha(body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "AIIMS Bathinda requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "AIIMS Bathinda procurement table no longer matches the expected schema.") from None

        scope = f"{self.scope} Observed {len(notices)} rows in {page.key}."
        return FetchedPage(notices, len(body), sha256(body).hexdigest(), page, scope_limit=scope)


# ==============================================================================
# 5. PGIMER Satellite Centres (Sangrur / Una / Ferozepur / Mullanpur Slice)
# ==============================================================================

def pgimer_document_route(value: str) -> tuple[str, str] | None:
    if not isinstance(value, str) or len(value) > 1600:
        return None
    try:
        parsed = urlsplit(value)
        fields = parse_qsl(parsed.query, max_num_fields=6, keep_blank_values=False)
    except ValueError:
        return None
    host = parsed.netloc.lower()
    if (
        parsed.scheme != "https"
        or host not in PGIMER_HOSTS
        or parsed.path != "/PGIMER_PORTAL/AbstractFilePath"
        or parsed.fragment
    ):
        return None
    params = dict(fields)
    file_type = params.get("FileType")
    path_key = params.get("PathKey")
    file_name = unquote(params.get("FileName") or "", errors="replace").strip()
    if file_type != "E" or path_key != "TENDER_PATH" or not file_name:
        return None
    if (
        not _safe_path_text(file_name)
        or any(bad in file_name for bad in ("/", "\\", "\x00", "?", "#", "%", "\ufffd"))
        or len(file_name) > 240
    ):
        return None
    ext = _extract_extension(file_name)
    if not ext:
        return None
    canonical_query = urlencode(
        (("FileType", "E"), ("FileName", file_name), ("PathKey", "TENDER_PATH")),
        quote_via=quote,
    )
    return urlunsplit(("https", "pgimer.edu.in", "/PGIMER_PORTAL/AbstractFilePath", canonical_query, "")), ext


def _pgimer_detail_url(href: str) -> tuple[str, str] | None:
    try:
        parsed = urlsplit(urljoin(PGIMER_DETAIL_BASE, href))
        fields = parse_qsl(parsed.query, max_num_fields=8, keep_blank_values=True)
    except ValueError:
        return None
    if parsed.netloc.lower() not in PGIMER_HOSTS or not parsed.path.endswith("/tenderViewNew.jsp"):
        return None
    params = dict(fields)
    tender_id = (params.get("tenderId") or "").strip()
    record = (params.get("record") or "").strip()
    cname = (params.get("cname") or "").strip()
    if not re.fullmatch(r"[0-9]{1,12}", tender_id) or not re.fullmatch(r"[0-9]{1,6}", record):
        return None
    query = urlencode((("record", record), ("tenderId", tender_id), ("cname", cname)), quote_via=quote)
    return tender_id, urlunsplit(("https", "pgimer.edu.in", parsed.path, query, ""))


def is_pgimer_satellite_notice(title: str) -> bool:
    """Return True if a PGIMER listing row targets a PGIMER satellite centre."""
    return bool(PGIMER_SATELLITE_SCOPE.search(title or ""))


class PGIMERListTable(PublicTable):
    def __init__(self):
        super().__init__("pgimer-tenders")

    def handle_starttag(self, tag, attrs):
        if tag == "table" and not self.depth and not self.closed:
            attrs = [*attrs, ("id", self.table_id)]
        super().handle_starttag(tag, attrs)


def parse_pgimer_satellites_listing(html: str, page: PageSpec) -> list[dict]:
    table = PGIMERListTable()
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(c.text for c in table.rows[0]) != PGIMER_HEADERS:
        raise ValueError("The PGIMER View_Catg tender table is missing or its headers changed.")
    if len(table.rows) == 1:
        raise ValueError("No tender rows were found on the PGIMER listing.")

    notices = []
    seen = set()
    for row in table.rows[1:]:
        if len(row) != len(PGIMER_HEADERS) or not row[1].text:
            raise ValueError("A PGIMER tender row has an unexpected layout.")
        title = row[1].text
        if excluded_institution(title) or not is_pgimer_satellite_notice(title):
            continue

        detail_info = None
        for href in row[1].links:
            detail_info = _pgimer_detail_url(href)
            if detail_info:
                break
        tender_id = detail_info[0] if detail_info else None
        detail_url = detail_info[1] if detail_info else page.url
        key = stable_hash(PGIMER_SATELLITES_SOURCE, tender_id or title)
        if key in seen:
            continue
        seen.add(key)

        end_date = _parse_date_multi(row[2].text, ("%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d-%m-%Y"))
        has_corr_prefix = bool(PGIMER_CORR_PREFIX.match(title))
        stripped_title = PGIMER_CORR_PREFIX.sub("", title)
        supplemental = _is_supplemental(stripped_title)
        usable = not supplemental and not _is_non_acquisition(stripped_title)
        classification_title = ACCESSORY_ONLY.sub("", stripped_title)
        notice = {
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": extract_official_reference(title),
            "listing_notice_id": tender_id,
            "listing_category": row[3].text or None,
            "listing_title": title,
            "notice_url": detail_url,
            "url": detail_url,
            "linked_notices": [],
            "unreviewed_related_count": 0,
            "listed_end_date": end_date,
            "listed_end_date_text": None if row[2].text.lower() == "null" else (row[2].text or None),
            **equipment_signals(classification_title, usable),
        }
        if has_corr_prefix:
            notice["has_corrigendum_attached"] = True
        notices.append(notice)
    return notices


class PGIMERDetailParser(HTMLParser):
    """Extract label/value rows and PDF links from PGIMER tenderViewNew.jsp."""

    def __init__(self):
        super().__init__()
        self.rows: list[list[tuple[str, list[tuple[str, str]]]]] = []
        self._row: list[tuple[str, list[tuple[str, str]]]] | None = None
        self._cell_parts: list[str] | None = None
        self._cell_links: list[tuple[str, str]] | None = None
        self._link: tuple[str, list[str]] | None = None

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell_parts = []
            self._cell_links = []
        elif tag == "a" and self._cell_links is not None and d.get("href"):
            self._link = (d["href"], [])

    def handle_data(self, data):
        if self._cell_parts is not None:
            self._cell_parts.append(data)
        if self._link is not None:
            self._link[1].append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._link is not None and self._cell_links is not None:
            href, parts = self._link
            self._cell_links.append((href, " ".join("".join(parts).split())))
            self._link = None
        elif tag in ("td", "th") and self._row is not None and self._cell_parts is not None:
            self._row.append((" ".join("".join(self._cell_parts).split()), self._cell_links or []))
            self._cell_parts = None
            self._cell_links = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None


def parse_pgimer_detail(html: str, detail_url: str) -> dict:
    parser = PGIMERDetailParser()
    parser.feed(html)
    parser.close()

    docs: list[tuple[str, str, str]] = []
    seen_docs: set[str] = set()
    unknown = 0
    status_text: str | None = None
    closing_iso: str | None = None
    closing_date: str | None = None
    found_title = False

    for row in parser.rows:
        if len(row) < 2:
            continue
        label = row[0][0].lower()
        val_text, val_links = row[1]
        if "tender title" in label:
            found_title = True
        elif "status" in label and not status_text:
            status_text = val_text or None
        elif "last date of submission" in label:
            cleaned = " ".join(val_text.split())
            if cleaned and cleaned not in {"--", "-", "null"}:
                for fmt in ("%d %B %Y %H:%M:%S", "%d %b %Y %H:%M:%S", "%d %B %Y %H:%M", "%d %b %Y"):
                    try:
                        dt = datetime.strptime(cleaned, fmt)
                        closing_date = dt.date().isoformat()
                        if "%H" in fmt:
                            closing_iso = dt.replace(tzinfo=IST).isoformat()
                        break
                    except ValueError:
                        continue
        elif "title file" in label or "files:" in label or "files" in label:
            for href, link_label in val_links:
                route = pgimer_document_route(urljoin(detail_url, href))
                if route:
                    url, ext = route
                    if url not in seen_docs:
                        seen_docs.add(url)
                        docs.append((url, ext, link_label or "Listed document"))
                else:
                    unknown += 1

    if not found_title:
        raise ValueError("PGIMER tenderViewNew detail page did not contain Tender Title.")
    return {
        "docs": docs,
        "unknown": unknown,
        "status_text": status_text,
        "closing_date": closing_date,
        "closing_iso": closing_iso,
    }


def enrich_pgimer_notice(notice: dict, detail_html: str, detail_url: str) -> None:
    parsed = parse_pgimer_detail(detail_html, detail_url)
    docs = parsed["docs"]
    primary = next((u for u, ext, _ in docs if ext == "pdf"), docs[0][0] if docs else None)
    if primary:
        notice["url"] = primary
    notice["linked_notices"] = [{"label": lbl, "url": u} for u, _, lbl in docs if u != primary]
    notice["unreviewed_related_count"] = parsed["unknown"]
    if parsed["status_text"]:
        notice["listed_status_text"] = parsed["status_text"]
    if parsed["closing_date"]:
        notice["listed_end_date"] = parsed["closing_date"]
    if parsed["closing_iso"]:
        notice["listed_closing"] = parsed["closing_iso"]


class PGIMERSatellitesAdapter(ListingAdapter):
    auto_documents = True
    document_hosts = ("pgimer.edu.in", "www.pgimer.edu.in")
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")
    allowed_redirect_hosts = ("pgimer.edu.in", "www.pgimer.edu.in")

    def __init__(self):
        super().__init__(
            PGIMER_SATELLITES_SOURCE,
            (PageSpec("satellites", 1, PGIMER_LISTING_URL),),
            parse_pgimer_satellites_listing,
            "pgimer-satellites-tenders-v1",
            "PGIMER public tender register (View_Catg.jsp + tenderViewNew.jsp) strictly scoped to "
            "PGIMER satellite centres (Sangrur, Una, Ferozepur/Firozpur, Mullanpur) to prevent "
            "double-counting with PGIMER Chandigarh, with first-party AbstractFilePath PDF links. "
            "CPPP and GeM separately publish PGIMER satellite bids.",
        )

    def document_route(self, value: str) -> tuple[str, str] | None:
        return pgimer_document_route(value)

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified PGIMER listing.")
        robots_url = f"{PGIMER_ORIGIN}/robots.txt"
        check_robots(page.url, robots_url, allowed_redirect_hosts=self.allowed_redirect_hosts)
        body = public_get(
            page.url,
            content_type="text/html",
            limit=HTML_LIMIT,
            allowed_redirect_hosts=self.allowed_redirect_hosts,
        )
        try:
            notices = self.parser(body.decode("utf-8-sig"), page)
        except (ValueError, UnicodeError):
            if has_captcha(body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "PGIMER requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "PGIMER View_Catg tender table no longer matches the expected schema.") from None

        fingerprints = [sha256(body).hexdigest()]
        total_bytes = len(body)
        enriched = 0
        for notice in notices[:PGIMER_MAX_DETAIL_ENRICHMENTS]:
            detail_url = notice.get("notice_url")
            if not detail_url or detail_url == page.url:
                continue
            check_robots(detail_url, robots_url, allowed_redirect_hosts=self.allowed_redirect_hosts)
            detail_body = public_get(
                detail_url,
                content_type="text/html",
                limit=HTML_LIMIT,
                allowed_redirect_hosts=self.allowed_redirect_hosts,
            )
            try:
                enrich_pgimer_notice(notice, detail_body.decode("utf-8-sig"), detail_url)
            except (ValueError, UnicodeError):
                if has_captcha(detail_body.decode("utf-8", errors="replace")):
                    raise FetchError("CAPTCHA_REQUIRED", "PGIMER requested a CAPTCHA on a detail page.") from None
                raise FetchError("PARSE_ERROR", "PGIMER tender detail page no longer matches the expected schema.") from None
            fingerprints.append(sha256(detail_body).hexdigest())
            total_bytes += len(detail_body)
            enriched += 1

        scope = f"{self.scope} Observed {len(notices)} satellite-centre notices ({enriched} enriched with detail PDFs)."
        return FetchedPage(notices, total_bytes, stable_hash(*fingerprints), page, scope_limit=scope)


# ==============================================================================
# 6. Haryana Health Department (S3WaaS Active + Past Tenders)
# ==============================================================================

def haryana_health_document_route(value: str) -> tuple[str, str] | None:
    if not isinstance(value, str) or len(value) > 1600:
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.netloc.lower() != HARYANA_HEALTH_CDN_HOST
        or parsed.query
        or parsed.fragment
    ):
        return None
    path = unquote(parsed.path, errors="replace")
    if not _validate_clean_path(path):
        return None
    if not path.startswith(HARYANA_HEALTH_BUCKET_PREFIX):
        return None
    suffix = path.removeprefix(HARYANA_HEALTH_BUCKET_PREFIX)
    if not re.fullmatch(r"20\d{2}/(?:0[1-9]|1[0-2])/[^/]{1,240}\.(?:pdf|docx?|xlsx?)", suffix, re.I):
        return None
    ext = _extract_extension(path)
    if not ext:
        return None
    return urlunsplit(("https", HARYANA_HEALTH_CDN_HOST, quote(path, safe="/+&()_-.~"), "", "")), ext


def parse_haryana_health(html: str, page: PageSpec) -> list[dict]:
    table = LabeledTable("haryana-health-tenders", match_classes={"data-table-1"})
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(c.text for c in table.rows[0]) != HARYANA_HEALTH_HEADERS:
        raise ValueError("The Haryana Health tender table is missing or its headers changed.")

    notices = []
    seen = set()
    for row in table.rows[1:]:
        if len(row) != len(HARYANA_HEALTH_HEADERS) or not row[0].text.isdecimal() or not row[1].text:
            raise ValueError("A Haryana Health tender row has an unexpected layout.")
        title = row[1].text
        desc = row[2].text
        combined = f"{title} — {desc}" if desc and desc.lower() not in title.lower() and desc.lower() != "tender" else title
        if excluded_institution(combined):
            continue

        docs: list[tuple[str, str]] = []
        unknown = 0
        for href in dict.fromkeys(row[5].links):
            route = haryana_health_document_route(urljoin(page.url, href))
            if route:
                docs.append(route)
            else:
                unknown += 1
        primary = next((u for u, ext in docs if ext == "pdf"), docs[0][0] if docs else None)
        start_date = _parse_date_multi(row[3].text, ("%d/%m/%Y", "%d-%m-%Y"))
        end_date = _parse_date_multi(row[4].text, ("%d/%m/%Y", "%d-%m-%Y"))
        if start_date and end_date and end_date < start_date:
            end_date = None

        key = stable_hash(HARYANA_HEALTH_SOURCE, primary or "", title, row[3].text)
        if key in seen:
            continue
        seen.add(key)
        supplemental = _is_supplemental(combined)
        usable = bool(primary) and not supplemental and not _is_non_acquisition(combined)
        classification_title = ACCESSORY_ONLY.sub("", combined)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": extract_official_reference(combined),
            "listing_title": combined,
            "listing_section": "archive" if page.key == "past-tenders" else "active",
            "url": primary or page.url,
            "linked_notices": [{"label": "Additional listed document", "url": u} for u, _ in docs if u != primary],
            "unreviewed_related_count": unknown,
            "listed_start_date": start_date,
            "listed_end_date": end_date,
            "listed_end_date_text": row[4].text or None,
            **equipment_signals(classification_title, usable),
        })
    return notices


class HaryanaHealthAdapter(InstitutionalListingAdapter):
    auto_documents = True
    document_hosts = (HARYANA_HEALTH_CDN_HOST,)
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")

    def plan(self) -> list[PageSpec]:
        return [self.pages[0]]

    def plan_deep(self) -> list[PageSpec]:
        return list(self.pages)

    def document_route(self, value: str) -> tuple[str, str] | None:
        return haryana_health_document_route(value)


# ==============================================================================
# 7. Haryana DMER (Directorate of Medical Education and Research)
# ==============================================================================

def haryana_dmer_document_route(value: str) -> tuple[str, str] | None:
    if not isinstance(value, str) or len(value) > 1600:
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    host = parsed.netloc.lower()
    if parsed.scheme != "https" or host not in HARYANA_DMER_HOSTS or parsed.query or parsed.fragment:
        return None
    path = unquote(parsed.path, errors="replace")
    if not _validate_clean_path(path):
        return None
    if not re.fullmatch(r"/uploads/[^?#]{1,240}\.(?:pdf|docx?|xlsx?)", path, re.I):
        return None
    ext = _extract_extension(path)
    if not ext:
        return None
    return urlunsplit(("https", "dmer.haryana.gov.in", quote(path, safe="/+&()_-.~"), "", "")), ext


def parse_haryana_dmer(html: str, page: PageSpec) -> list[dict]:
    rows = table_rows(html, "example2")
    if not rows or tuple(c.text for c in rows[0]) != HARYANA_DMER_HEADERS:
        raise ValueError("The DMER Haryana tender table is missing or its headers changed.")
    if len(rows) == 1:
        raise ValueError("No tender rows were found on the DMER Haryana listing.")

    notices = []
    seen = set()
    for row in rows[1:]:
        if len(row) != len(HARYANA_DMER_HEADERS) or not row[0].text.isdecimal() or not row[1].text:
            raise ValueError("A DMER Haryana tender row has an unexpected layout.")
        title = row[1].text
        if excluded_institution(title):
            continue

        docs: list[tuple[str, str, str]] = []
        seen_urls: set[str] = set()
        unknown = 0
        for col_idx, default_label in ((2, "Tender document"), (4, "Corrigendum")):
            for href in dict.fromkeys(row[col_idx].links):
                route = haryana_dmer_document_route(urljoin(page.url, href))
                if route:
                    url, ext = route
                    if url not in seen_urls:
                        seen_urls.add(url)
                        docs.append((url, ext, default_label))
                else:
                    unknown += 1

        primary = next(
            (u for u, ext, lbl in docs if ext == "pdf" and lbl != "Corrigendum"),
            next((u for u, ext, _ in docs if ext == "pdf"), docs[0][0] if docs else None),
        )
        end_date = _parse_date_multi(row[3].text, ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"))
        key = stable_hash(HARYANA_DMER_SOURCE, primary or f"{row[0].text}:{row[3].text}:{title}")
        if key in seen:
            continue
        seen.add(key)

        supplemental = _is_supplemental(title)
        usable = bool(primary) and not supplemental and not _is_non_acquisition(title)
        classification_title = ACCESSORY_ONLY.sub("", title)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": extract_official_reference(title),
            "listing_title": title,
            "url": primary or page.url,
            "linked_notices": [{"label": lbl, "url": u} for u, _, lbl in docs if u != primary],
            "unreviewed_related_count": unknown,
            "listed_end_date": end_date,
            "listed_end_date_text": row[3].text or None,
            **equipment_signals(classification_title, usable),
        })
    return notices


class HaryanaDMERAdapter(InstitutionalListingAdapter):
    auto_documents = True
    document_hosts = ("dmer.haryana.gov.in", "www.dmer.haryana.gov.in")
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")

    def document_route(self, value: str) -> tuple[str, str] | None:
        return haryana_dmer_document_route(value)


# ==============================================================================
# Exported Adapter Instances
# ==============================================================================

PILBS_MOHALI_ADAPTER = PILBSMohaliAdapter(
    PILBS_SOURCE,
    (PageSpec("tenders", 1, PILBS_URL),),
    parse_pilbs_mohali,
    "pilbs-mohali-tenders-v1",
    "PILBS Mohali public institutional tenders table (/en/downloads/tenders/) and first-party "
    "/media/documents/ PDF notices. Table rows omit structured closing deadlines; Punjab eProcurement "
    "(DMER -> PILBS) and GeM separately publish institute bids.",
)

AIIMS_CENTRAL_ADAPTER = AIIMSSharedFeedAdapter(
    AIIMS_CENTRAL_SOURCE,
    nci_only=False,
    parser_version="aiims-central-tenders-v1",
    scope=(
        "AIIMS New Delhi public active tenders table (/index.php/en/tenders/aiims-tender) and "
        "bounded detail-page PDF enrichment (/images/pdf/tender/). Excludes NCI-AIIMS Badsa/Jhajjar "
        "rows to avoid double-counting with aiims-nci-jhajjar. CPPP and GeM separately publish bids."
    ),
)

AIIMS_NCI_JHAJJAR_ADAPTER = AIIMSSharedFeedAdapter(
    AIIMS_NCI_SOURCE,
    nci_only=True,
    parser_version="aiims-nci-jhajjar-tenders-v1",
    scope=(
        "NCI-AIIMS Badsa/Jhajjar slice of the public AIIMS tender register (/index.php/en/tenders/aiims-tender) "
        "with bounded detail-page PDF enrichment (/images/pdf/tender/). Disjoint from aiims-central "
        "so rows are never double-counted. CPPP and GeM separately publish NCI Jhajjar bids."
    ),
)

AIIMS_BATHINDA_ADAPTER = AIIMSBathindaAdapter()

PGIMER_SATELLITES_ADAPTER = PGIMERSatellitesAdapter()

HARYANA_HEALTH_ADAPTER = HaryanaHealthAdapter(
    HARYANA_HEALTH_SOURCE,
    (
        PageSpec("tenders", 1, HARYANA_HEALTH_ACTIVE_URL),
        PageSpec("past-tenders", 2, HARYANA_HEALTH_ARCHIVE_URL),
    ),
    parse_haryana_health,
    "haryana-health-tenders-v1",
    "Haryana Health Department S3WaaS public tenders table (/notice-category/tenders/ in Quick, plus "
    "/past-notices/tenders/ in Deep) with first-party S3WaaS PDF attachments. Haryana eTenders and GeM "
    "separately publish state health bids.",
)

HARYANA_DMER_ADAPTER = HaryanaDMERAdapter(
    HARYANA_DMER_SOURCE,
    (PageSpec("tenders", 1, HARYANA_DMER_URL),),
    parse_haryana_dmer,
    "haryana-dmer-tenders-v1",
    "Directorate of Medical Education and Research (DMER), Haryana public tender register "
    "(/site/Dmer/tender) and first-party /uploads/ PDF notices. Some rows link out to Haryana eTenders; "
    "verify active medical-college equipment bids on Haryana eTenders and GeM.",
)

UNLOCKED_ADAPTERS = {
    PILBS_MOHALI_ADAPTER.source: PILBS_MOHALI_ADAPTER,
    AIIMS_CENTRAL_ADAPTER.source: AIIMS_CENTRAL_ADAPTER,
    AIIMS_NCI_JHAJJAR_ADAPTER.source: AIIMS_NCI_JHAJJAR_ADAPTER,
    AIIMS_BATHINDA_ADAPTER.source: AIIMS_BATHINDA_ADAPTER,
    PGIMER_SATELLITES_ADAPTER.source: PGIMER_SATELLITES_ADAPTER,
    HARYANA_HEALTH_ADAPTER.source: HARYANA_HEALTH_ADAPTER,
    HARYANA_DMER_ADAPTER.source: HARYANA_DMER_ADAPTER,
}
