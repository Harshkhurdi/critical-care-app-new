"""Public tender adapters for the ESIC 5-source suite and PHSC (Unlock Group A).

Covers six robots-permitted, TLS-verified official public procurement feeds:
  1. esic                   — National / Central ESIC HQ / Delhi / all non-regional rows
  2. esic-punjab-chandigarh — ESIC Punjab & Chandigarh units (Baddi/HP strictly excluded)
  3. esic-haryana           — ESIC Haryana units (Faridabad, Gurugram, Manesar, Bahadurgarh, etc.)
  4. esic-baddi             — ESIC Himachal Pradesh / Baddi units
  5. esic-rudrapur          — ESIC Uttarakhand / Rudrapur units
  6. phsc                   — Punjab Health Systems Corporation (Procurement Wing, Others, Engg. Wing)

All five ESIC adapters share ``classify_esic_region(office, subject)``, a total
deterministic function that partitions every ESIC tender row into exactly one of
the five sources (zero overlap, 100% partition coverage).

Every adapter declares ``auto_documents = True``, ``document_hosts``, and a strict
``document_route(value)`` method so ``auto_verify_sources`` automatically handles
first-party document retrieval, hashing, storage, and OCR.

Other Group A targets verified live and intentionally NOT adapted (honest diagnostics):
  - bbmb-nangal       — bbmb.gov.in /tenderslist.htm and /tenderslist-hi.htm return HTTP 500
                        (temporarily_unavailable; monitor via CPPP and GeM).
  - gmc-hamirpur      — rgmchamirpur.org serves an InfinityFree slowAES JS anti-bot challenge
                        gate (blocked_by_portal; policy forbids bypassing anti-bot gates;
                        no alternate official .gov.in/.ac.in register exists).
  - slbsgmch-nerchowk — slbsgmchmandi.com presents a self-signed expired TLS cert
                        (notAfter=May 22 2022; blocked_by_portal; no alternate official
                        .gov.in/.ac.in register exists).
"""

from __future__ import annotations

from hashlib import sha256
from http.cookiejar import CookieJar
import re
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPCookieProcessor, HTTPSHandler, ProxyHandler, build_opener

from .institutional import listed_date
from .institutional_candidates import NON_ACQUISITION, SUPPLEMENTAL, equipment_signals
from .listings import ListingAdapter, excluded_institution, stable_hash
from .public_http import (
    BoundedRedirectHandler,
    HTML_LIMIT,
    HttpProfile,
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
)
from .regional_institutions import EXTRA_NON_ACQUISITION
from .types import FetchedPage, FetchError, PageSpec, SourceAdapter
from .unlocked_institutions import LabeledTable

ALLOWED_DOC_EXTENSIONS = frozenset({"pdf", "doc", "docx", "xls", "xlsx"})

# --- ESIC Constants ---

ESIC_CENTRAL_SOURCE = "esic"
ESIC_PUNJAB_SOURCE = "esic-punjab-chandigarh"
ESIC_HARYANA_SOURCE = "esic-haryana"
ESIC_BADDI_SOURCE = "esic-baddi"
ESIC_RUDRAPUR_SOURCE = "esic-rudrapur"

ESIC_SOURCES: tuple[str, ...] = (
    ESIC_CENTRAL_SOURCE,
    ESIC_PUNJAB_SOURCE,
    ESIC_HARYANA_SOURCE,
    ESIC_BADDI_SOURCE,
    ESIC_RUDRAPUR_SOURCE,
)

ESIC_ORIGIN = "https://esic.gov.in"
ESIC_URL = f"{ESIC_ORIGIN}/tenders"
ESIC_HOSTS = frozenset({"esic.gov.in", "www.esic.gov.in"})
ESIC_HEADERS = ("S.No.", "Name of Office", "Subject", "Publish Date", "Last Date", "Console Sl. No.")

# Verified state dropdown IDs from <select name="data[Tender][state]"> on https://esic.gov.in/tenders
ESIC_STATE_IDS: dict[str, str] = {
    ESIC_PUNJAB_SOURCE: "18",    # Punjab (also includes Regional Office, Chandigarh)
    ESIC_HARYANA_SOURCE: "8",    # Haryana
    ESIC_BADDI_SOURCE: "9",      # Himachal Pradesh (RO Baddi, ESIC Model Hospital Baddi)
    ESIC_RUDRAPUR_SOURCE: "22",  # Uttarakhand (ESIC Hospital Rudrapur, RO Dehradun)
}

# Strictly disjoint regional classifiers (evaluated in order: Baddi/HP -> Punjab/Chd -> Haryana -> Uttarakhand -> Central).
# Baddi / Himachal Pradesh is evaluated BEFORE Punjab/Chandigarh so Baddi rows are never routed to Punjab/Chandigarh.
ESIC_BADDI_RE = re.compile(
    r"\b(?:baddi|parwanoo|kala\s*amb|nalagarh|paonta\s*sahib|himachal(?:\s+pradesh)?|"
    r"shimla|solan|kangra|dharamshala|chamba|kullu)\b",
    re.I,
)
ESIC_PUNJAB_CHANDIGARH_RE = re.compile(
    r"\b(?:punjab|chandigarh|ludhiana|mohali|s\.?a\.?s\.?\s*nagar|jalandhar|"
    r"amritsar|patiala|bathinda|pathankot|phagwara|hoshiarpur|mandi\s+gobindgarh|"
    r"gobindgarh|dera\s*bassi|rajpura|sangrur|ferozepur|firozpur|barnala|khanna|batala|kapurthala|moga)\b",
    re.I,
)
ESIC_HARYANA_RE = re.compile(
    r"\b(?:haryana|faridabad|gurugram|gurgaon|manesar|panipat|rohtak|"
    r"sonipat|sonepat|ambala|bahadurgarh|bhiwani|hisar|hissar|karnal|"
    r"jind|jhajjar|rewari|panchkula|yamuna\s*nagar|kurukshetra|sirsa|"
    r"palwal|ballabgarh|charkhi\s+dadri|farukhnagar|gohana|kundli|dharuhera|bawal)\b",
    re.I,
)
ESIC_RUDRAPUR_RE = re.compile(
    r"\b(?:uttarakhand|rudrapur|dehradun|haridwar|hardwar|kashipur|"
    r"haldwani|roorkee|selaqui|sitarganj|pantnagar|nainital|udham\s+singh\s+nagar|rishikesh)\b",
    re.I,
)

ESIC_REGION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (ESIC_BADDI_SOURCE, ESIC_BADDI_RE),
    (ESIC_PUNJAB_SOURCE, ESIC_PUNJAB_CHANDIGARH_RE),
    (ESIC_HARYANA_SOURCE, ESIC_HARYANA_RE),
    (ESIC_RUDRAPUR_SOURCE, ESIC_RUDRAPUR_RE),
)

ESIC_SIZE_META_RE = re.compile(
    r"\s*(?:-\s*PDF)?\s*size\s*:\s*\([^)]*\)",
    re.I,
)
ESIC_EMPTY_ROW_RE = re.compile(r"^(?:no\s+(?:records?|tenders?|data)\s+found\.?)$", re.I)

# --- PHSC Constants ---

PHSC_SOURCE = "phsc"
PHSC_ORIGIN = "https://phsc.punjab.gov.in"
PHSC_PROCUREMENT_URL = f"{PHSC_ORIGIN}/en/tendersProcurement"
PHSC_OTHERS_URL = f"{PHSC_ORIGIN}/en/otherstenders"
PHSC_ENGG_URL = f"{PHSC_ORIGIN}/en/tenders-Engg-Wing"
PHSC_HOSTS = frozenset({"phsc.punjab.gov.in", "www.phsc.punjab.gov.in"})
PHSC_HTTP_PROFILE = HttpProfile(socket_timeout=15.0, response_timeout=30.0)

PHSC_PROCUREMENT_HEADERS = ("Start Date", "S. No.", "BID No", "End Date", "Subject of Tender")
PHSC_ENGG_HEADERS = ("S. No.", "Start Date", "End Date", "BID No", "Subject of Tender")
PHSC_OTHERS_HEADERS = ("S. No.", "Subject of Tender")

PHSC_FORMAT_META_RE = re.compile(
    r"\s*\(\s*Format\s*:[^)]*\)\s*$",
    re.I,
)

PHSC_PAGES: tuple[PageSpec, ...] = (
    PageSpec("procurement-1", 1, PHSC_PROCUREMENT_URL),
    PageSpec("procurement-2", 2, f"{PHSC_PROCUREMENT_URL}?page=1"),
    PageSpec("procurement-3", 3, f"{PHSC_PROCUREMENT_URL}?page=2"),
    PageSpec("others-1", 4, PHSC_OTHERS_URL),
    PageSpec("procurement-4", 5, f"{PHSC_PROCUREMENT_URL}?page=3"),
    PageSpec("procurement-5", 6, f"{PHSC_PROCUREMENT_URL}?page=4"),
    PageSpec("procurement-6", 7, f"{PHSC_PROCUREMENT_URL}?page=5"),
    PageSpec("others-2", 8, f"{PHSC_OTHERS_URL}?page=1"),
    PageSpec("engg-1", 9, PHSC_ENGG_URL),
)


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
    leaf = path.rsplit("/", 1)[-1]
    if "." not in leaf:
        return None
    ext = leaf.rsplit(".", 1)[1].lower()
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
    if not cleaned or cleaned.lower() in {"null", "-", "--", "na", "n/a", "others", "other"}:
        return None
    for fmt in formats:
        parsed = listed_date(cleaned, fmt)
        if parsed:
            return parsed
    return None


# ==============================================================================
# 1-5. ESIC Suite (5 Strictly Disjoint Sources on https://esic.gov.in/tenders)
# ==============================================================================

def classify_esic_region(office: str, subject: str = "") -> str:
    """Assign an ESIC tender row to exactly one of the 5 ESIC source keys.

    Checks the publishing office first (highest precision), then falls back to
    the tender subject for HQ/unlabeled notices targeting a regional unit.
    Himachal Pradesh / Baddi is checked before Punjab & Chandigarh so Baddi
    notices are never misclassified into ``esic-punjab-chandigarh``.
    All unmatched rows go to ``esic`` (national / central / Delhi / other states),
    guaranteeing zero overlap and 100% partition coverage across all 5 sources.
    """
    for text in (office or "", subject or ""):
        if not text:
            continue
        for source_key, pattern in ESIC_REGION_RULES:
            if pattern.search(text):
                return source_key
    return ESIC_CENTRAL_SOURCE


def esic_document_route(value: str) -> tuple[str, str] | None:
    """Strictly validate and normalize a first-party ESIC tender attachment URL."""
    if not isinstance(value, str) or len(value) > 1600:
        return None
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        return None
    host = parsed.netloc.lower()
    if parsed.scheme != "https" or host not in ESIC_HOSTS or parsed.query or parsed.fragment:
        return None
    path = unquote(parsed.path, errors="replace")
    if not _validate_clean_path(path):
        return None
    if not re.fullmatch(r"/attachments/tenderfile/(?:[^/]+/)?[^/]{1,320}\.(?:pdf|docx?|xlsx?)", path, re.I):
        return None
    ext = _extract_extension(path)
    if not ext:
        return None
    return urlunsplit(("https", "esic.gov.in", quote(path, safe="/+&()_-.~"), "", "")), ext


def _clean_esic_text(text: str) -> str:
    cleaned = ESIC_SIZE_META_RE.sub("", text or "")
    cleaned = re.sub(r"\s*-\s*PDF\s*$", "", cleaned, flags=re.I)
    return " ".join(cleaned.split()).strip(" -–—")


def parse_esic_listing(html: str, page: PageSpec, *, source: str) -> list[dict]:
    """Parse an ESIC tender table page and keep only rows belonging to ``source``."""
    if source not in ESIC_SOURCES:
        raise ValueError(f"Unsupported ESIC source key: {source}")

    table = LabeledTable("esic-tenders", match_classes={"_tbl-grid"})
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(c.text for c in table.rows[0]) != ESIC_HEADERS:
        raise ValueError("The ESIC tender table is missing or its headers changed.")

    is_state_filtered = page.key.startswith("state-")
    if len(table.rows) == 1:
        if is_state_filtered:
            return []
        raise ValueError("No tender rows were found on the ESIC listing.")

    notices: list[dict] = []
    seen: set[str] = set()
    for row in table.rows[1:]:
        if len(row) == 1 and ESIC_EMPTY_ROW_RE.match(row[0].text):
            if is_state_filtered:
                return []
            raise ValueError("The ESIC national listing returned an empty-results row.")
        if len(row) != len(ESIC_HEADERS) or not row[0].text.isdecimal() or not row[2].text:
            raise ValueError("An ESIC tender row has an unexpected layout.")

        office = row[1].text
        raw_subject = row[2].text
        if excluded_institution(f"{office} {raw_subject}"):
            continue

        assigned_source = classify_esic_region(office, raw_subject)
        if assigned_source != source:
            continue

        docs: list[tuple[str, str, str]] = []
        seen_urls: set[str] = set()
        unknown = 0
        clean_labels: list[str] = []
        for href in dict.fromkeys(row[2].links):
            resolved = urljoin(ESIC_URL, href.strip())
            route = esic_document_route(resolved)
            raw_label = table.labels.get((id(row[2]), href), "")
            clean_label = _clean_esic_text(raw_label) or "Listed document"
            if route:
                url, ext = route
                if url not in seen_urls:
                    seen_urls.add(url)
                    docs.append((url, ext, clean_label))
                    if clean_label != "Listed document":
                        clean_labels.append(clean_label)
            else:
                unknown += 1

        title = "; ".join(dict.fromkeys(clean_labels)) if clean_labels else _clean_esic_text(raw_subject)
        if not title:
            title = raw_subject

        primary = next((u for u, ext, _ in docs if ext == "pdf"), docs[0][0] if docs else None)
        pub_date = _parse_date_multi(row[3].text, ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"))
        end_date = _parse_date_multi(row[4].text, ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"))
        if pub_date and end_date and end_date < pub_date:
            end_date = None

        console_ref = row[5].text.strip() or None
        canonical_ref = extract_official_reference(title)
        key = stable_hash(source, console_ref or primary or f"{office}:{row[3].text}:{title}")
        if key in seen:
            continue
        seen.add(key)

        supplemental = _is_supplemental(title)
        usable = bool(primary) and not supplemental and not _is_non_acquisition(title)
        classification_title = ACCESSORY_ONLY.sub("", title)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": canonical_ref or console_ref,
            "institution_reference": console_ref,
            "listing_office": office or None,
            "listing_title": title,
            "url": primary or ESIC_URL,
            "linked_notices": [
                {"label": label, "url": u} for u, _, label in docs if u != primary
            ],
            "unreviewed_related_count": unknown,
            "listed_start_date": pub_date,
            "listed_end_date": end_date,
            "listed_end_date_text": None if row[4].text.strip().lower() in {"", "others", "-"} else row[4].text.strip(),
            **equipment_signals(classification_title, usable),
        })
    return notices


def _esic_pages_for(source: str) -> tuple[PageSpec, ...]:
    if source == ESIC_CENTRAL_SOURCE:
        return (
            PageSpec("page-1", 1, ESIC_URL),
            PageSpec("page-2", 2, f"{ESIC_URL}/index/page:2"),
            PageSpec("page-3", 3, f"{ESIC_URL}/index/page:3"),
            PageSpec("page-4", 4, f"{ESIC_URL}/index/page:4"),
            PageSpec("page-5", 5, f"{ESIC_URL}/index/page:5"),
            PageSpec("page-6", 6, f"{ESIC_URL}/index/page:6"),
        )
    state_id = ESIC_STATE_IDS[source]
    return (
        PageSpec(f"state-{state_id}", 1, f"{ESIC_URL}#state-{state_id}"),
        PageSpec("national-1", 2, ESIC_URL),
        PageSpec("national-2", 3, f"{ESIC_URL}/index/page:2"),
        PageSpec("national-3", 4, f"{ESIC_URL}/index/page:3"),
        PageSpec("national-4", 5, f"{ESIC_URL}/index/page:4"),
        PageSpec("national-5", 6, f"{ESIC_URL}/index/page:5"),
    )


class ESICAdapter(ListingAdapter):
    """Disjoint-partition adapter for ESIC national and regional tender feeds."""

    auto_documents = True
    document_hosts = ("esic.gov.in", "www.esic.gov.in")
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")
    allowed_redirect_hosts = ("esic.gov.in", "www.esic.gov.in")

    def __init__(self, source: str, *, parser_version: str, scope: str):
        if source not in ESIC_SOURCES:
            raise ValueError(f"Unsupported ESIC source: {source}")
        self.state_id: str | None = ESIC_STATE_IDS.get(source)
        super().__init__(
            source,
            _esic_pages_for(source),
            lambda html, page: parse_esic_listing(html, page, source=source),
            parser_version,
            scope,
        )

    def document_route(self, value: str) -> tuple[str, str] | None:
        return esic_document_route(value)

    def plan(self) -> list[PageSpec]:
        if self.source == ESIC_CENTRAL_SOURCE:
            return list(self.pages[:3])
        return list(self.pages[:2])

    def plan_deep(self) -> list[PageSpec]:
        return list(self.pages)

    def _build_session_opener(self):
        return build_opener(
            ProxyHandler({}),
            HTTPSHandler(context=TLS_CONTEXT),
            HTTPCookieProcessor(CookieJar()),
            BoundedRedirectHandler(allowed_hosts=self.allowed_redirect_hosts, max_redirects=5),
        )

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified ESIC listing.")
        robots_url = f"{ESIC_ORIGIN}/robots.txt"
        is_state_post = page.key.startswith("state-") and self.state_id is not None
        target_url = ESIC_URL if is_state_post else page.url
        check_robots(target_url, robots_url, allowed_redirect_hosts=self.allowed_redirect_hosts)

        if is_state_post:
            opener = self._build_session_opener()
            public_get(
                ESIC_URL,
                content_type="text/html",
                limit=HTML_LIMIT,
                opener=opener,
                allowed_redirect_hosts=self.allowed_redirect_hosts,
            )
            body = public_form_post(
                ESIC_URL,
                {
                    "data[Tender][state]": self.state_id,
                    "data[Tender][office]": "",
                    "data[Tender][from]": "",
                    "data[Tender][to]": "",
                    "data[Tender][key]": "",
                    "data[Tender][subject]": "",
                },
                limit=HTML_LIMIT,
                opener=opener,
                referer=ESIC_URL,
                allowed_redirect_hosts=self.allowed_redirect_hosts,
                max_redirects=5,
            )
        else:
            body = public_get(
                target_url,
                content_type="text/html",
                limit=HTML_LIMIT,
                allowed_redirect_hosts=self.allowed_redirect_hosts,
            )

        try:
            notices = self.parser(body.decode("utf-8-sig"), page)
        except (ValueError, UnicodeError):
            if has_captcha(body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "ESIC requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "ESIC tender listing no longer matches the expected table.") from None

        scope = f"{self.scope} Observed {len(notices)} scoped ESIC rows on {page.key}."
        return FetchedPage(notices, len(body), sha256(body).hexdigest(), page, scope_limit=scope)


# ==============================================================================
# 6. PHSC (Punjab Health Systems Corporation)
# ==============================================================================

def phsc_document_route(value: str) -> tuple[str, str] | None:
    """Strictly validate and normalize a first-party PHSC document URL."""
    if not isinstance(value, str) or len(value) > 1600:
        return None
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        return None
    host = parsed.netloc.lower()
    if parsed.scheme != "https" or host not in PHSC_HOSTS or parsed.query or parsed.fragment:
        return None
    path = unquote(parsed.path, errors="replace")
    if not _validate_clean_path(path):
        return None
    if not re.fullmatch(
        r"/sites/default/files/(?:[0-9]{4}-(?:0[1-9]|1[0-2])/)?[^/]{1,260}\.(?:pdf|docx?|xlsx?)",
        path,
        re.I,
    ):
        return None
    ext = _extract_extension(path)
    if not ext:
        return None
    return urlunsplit(("https", "phsc.punjab.gov.in", quote(path, safe="/+&()_-.~"), "", "")), ext


def _clean_phsc_subject(text: str) -> str:
    cleaned = PHSC_FORMAT_META_RE.sub("", text or "")
    # Also handle truncated/nested format metadata when anchor label is absent
    cleaned = re.sub(r"\(\s*Format\s*:\s*[A-Za-z0-9]+\s*,\s*Size\s*:[^)]*\)\s*$", "", cleaned, flags=re.I)
    return " ".join(cleaned.split()).strip()


def _expected_phsc_headers(page_key: str) -> tuple[str, ...]:
    if page_key.startswith("procurement-"):
        return PHSC_PROCUREMENT_HEADERS
    if page_key.startswith("engg-"):
        return PHSC_ENGG_HEADERS
    if page_key.startswith("others-"):
        return PHSC_OTHERS_HEADERS
    raise ValueError(f"Unsupported PHSC page key: {page_key}")


def parse_phsc_listing(html: str, page: PageSpec) -> list[dict]:
    """Parse PHSC Procurement Wing, Others, or Engg. Wing Drupal views tables."""
    expected_headers = _expected_phsc_headers(page.key)
    table = LabeledTable("phsc-tenders", match_classes={"views-table", "views-view-table"})
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(c.text for c in table.rows[0]) != expected_headers:
        raise ValueError("The PHSC tender table is missing or its headers changed.")
    if len(table.rows) == 1:
        raise ValueError("No tender rows were found on the PHSC listing.")

    section = page.key.split("-", 1)[0]
    notices: list[dict] = []
    seen: set[str] = set()
    for row in table.rows[1:]:
        if len(row) != len(expected_headers):
            raise ValueError("A PHSC tender row has an unexpected column count.")

        if expected_headers == PHSC_PROCUREMENT_HEADERS:
            start_text, serial_text, bid_no_text, end_text, subject_cell = (
                row[0].text, row[1].text, row[2].text, row[3].text, row[4],
            )
        elif expected_headers == PHSC_ENGG_HEADERS:
            serial_text, start_text, end_text, bid_no_text, subject_cell = (
                row[0].text, row[1].text, row[2].text, row[3].text, row[4],
            )
        else:
            serial_text, start_text, end_text, bid_no_text, subject_cell = (
                row[0].text, "", "", "", row[1],
            )

        if not serial_text.isdecimal() or not subject_cell.text:
            raise ValueError("A PHSC tender row has an unexpected layout.")

        docs: list[tuple[str, str, str]] = []
        seen_urls: set[str] = set()
        unknown = 0
        anchor_labels: list[str] = []
        for href in dict.fromkeys(subject_cell.links):
            cleaned_href = href.strip()
            resolved = urljoin(page.url, cleaned_href)
            route = phsc_document_route(resolved)
            raw_label = table.labels.get((id(subject_cell), href), "")
            clean_label = _clean_phsc_subject(raw_label) or "Listed document"
            if route:
                url, ext = route
                if url not in seen_urls:
                    seen_urls.add(url)
                    docs.append((url, ext, clean_label))
                    if clean_label != "Listed document":
                        anchor_labels.append(clean_label)
            else:
                unknown += 1

        title = "; ".join(dict.fromkeys(anchor_labels)) if anchor_labels else _clean_phsc_subject(subject_cell.text)
        if not title:
            title = subject_cell.text
        if excluded_institution(f"{bid_no_text} {title}"):
            continue

        primary = next((u for u, ext, _ in docs if ext == "pdf"), docs[0][0] if docs else None)
        start_date = _parse_date_multi(start_text, ("%d-%b-%Y", "%d-%B-%Y", "%d-%m-%Y", "%d/%m/%Y"))
        end_date = _parse_date_multi(end_text, ("%d-%b-%Y", "%d-%B-%Y", "%d-%m-%Y", "%d/%m/%Y"))
        if start_date and end_date and end_date < start_date:
            end_date = None

        raw_ref = " ".join(bid_no_text.split()) or None
        canonical_ref = extract_official_reference(f"{raw_ref or ''} {title}")
        key = stable_hash(PHSC_SOURCE, primary or "", raw_ref or "", title)
        if key in seen:
            continue
        seen.add(key)

        combined_text = f"{raw_ref} — {title}" if raw_ref and raw_ref.lower() not in title.lower() else title
        supplemental = _is_supplemental(combined_text)
        usable = bool(primary) and not supplemental and not _is_non_acquisition(combined_text)
        classification_title = ACCESSORY_ONLY.sub("", combined_text)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": canonical_ref or raw_ref,
            "institution_reference": raw_ref,
            "listing_section": section,
            "listing_title": title,
            "url": primary or page.url,
            "linked_notices": [
                {"label": label, "url": u} for u, _, label in docs if u != primary
            ],
            "unreviewed_related_count": unknown,
            "listed_start_date": start_date,
            "listed_end_date": end_date,
            "listed_end_date_text": end_text.strip() or None,
            **equipment_signals(classification_title, usable),
        })
    return notices


class PHSCAdapter(ListingAdapter):
    """Punjab Health Systems Corporation (PHSC) official tender registers."""

    auto_documents = True
    document_hosts = ("phsc.punjab.gov.in", "www.phsc.punjab.gov.in")
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")
    allowed_redirect_hosts = ("phsc.punjab.gov.in", "www.phsc.punjab.gov.in")

    def __init__(self):
        super().__init__(
            PHSC_SOURCE,
            PHSC_PAGES,
            parse_phsc_listing,
            "phsc-tenders-v1",
            "Punjab Health Systems Corporation (PHSC) public Drupal tender registers "
            "(/en/tendersProcurement, /en/otherstenders, and /en/tenders-Engg-Wing in Deep) "
            "with first-party /sites/default/files/ PDF/DOC/DOCX attachments fetched over "
            "strictly verified TLS (OP_LEGACY_SERVER_CONNECT with DigiCert verification). "
            "Punjab eProcurement and GeM separately publish major PHSC equipment bids.",
        )

    def document_route(self, value: str) -> tuple[str, str] | None:
        return phsc_document_route(value)

    def plan(self) -> list[PageSpec]:
        return list(self.pages[:4])

    def plan_deep(self) -> list[PageSpec]:
        return list(self.pages)

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified PHSC listing.")
        robots_url = f"{PHSC_ORIGIN}/robots.txt"
        check_robots(
            page.url,
            robots_url,
            profile=PHSC_HTTP_PROFILE,
            allowed_redirect_hosts=self.allowed_redirect_hosts,
        )
        body = public_get(
            page.url,
            content_type="text/html",
            limit=HTML_LIMIT,
            profile=PHSC_HTTP_PROFILE,
            allowed_redirect_hosts=self.allowed_redirect_hosts,
        )
        try:
            notices = self.parser(body.decode("utf-8-sig"), page)
        except (ValueError, UnicodeError):
            if has_captcha(body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "PHSC requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "PHSC tender table no longer matches the expected schema.") from None
        scope = f"{self.scope} Observed {len(notices)} rows on {page.key}."
        return FetchedPage(notices, len(body), sha256(body).hexdigest(), page, scope_limit=scope)


# ==============================================================================
# Exported Adapter Instances
# ==============================================================================

ESIC_CENTRAL_ADAPTER = ESICAdapter(
    ESIC_CENTRAL_SOURCE,
    parser_version="esic-central-tenders-v1",
    scope=(
        "ESIC public tender register (https://esic.gov.in/tenders, pages 1-3 Quick / 1-6 Deep) "
        "covering national HQ, Delhi, and all non-regional ESIC units, strictly excluding Punjab/Chandigarh, "
        "Haryana, Baddi/HP, and Rudrapur/Uttarakhand slices (zero overlap). Direct /attachments/tenderfile/ PDFs; "
        "CPPP and GeM separately publish ESIC bids."
    ),
)

ESIC_PUNJAB_ADAPTER = ESICAdapter(
    ESIC_PUNJAB_SOURCE,
    parser_version="esic-punjab-chandigarh-tenders-v1",
    scope=(
        "ESIC public tender register (https://esic.gov.in/tenders) strictly scoped to Punjab and Chandigarh "
        "units (Ludhiana, Chandigarh, Mohali, Jalandhar, Amritsar; Baddi/HP excluded) via state=18 filter "
        "plus national feed sweep, with direct /attachments/tenderfile/ PDFs. Zero overlap with other ESIC slices."
    ),
)

ESIC_HARYANA_ADAPTER = ESICAdapter(
    ESIC_HARYANA_SOURCE,
    parser_version="esic-haryana-tenders-v1",
    scope=(
        "ESIC public tender register (https://esic.gov.in/tenders) strictly scoped to Haryana units "
        "(Faridabad, Gurugram/Gurgaon, Manesar, Bahadurgarh, Panipat, Rohtak, Sonipat, Ambala) via state=8 "
        "filter plus national feed sweep, with direct /attachments/tenderfile/ PDFs. Zero overlap with other ESIC slices."
    ),
)

ESIC_BADDI_ADAPTER = ESICAdapter(
    ESIC_BADDI_SOURCE,
    parser_version="esic-baddi-tenders-v1",
    scope=(
        "ESIC public tender register (https://esic.gov.in/tenders) strictly scoped to Himachal Pradesh / Baddi "
        "units (ESIC Model Hospital Baddi, RO Baddi, Parwanoo, Kala Amb, Shimla) via state=9 filter plus "
        "national feed sweep, with direct /attachments/tenderfile/ PDFs. Zero overlap with other ESIC slices."
    ),
)

ESIC_RUDRAPUR_ADAPTER = ESICAdapter(
    ESIC_RUDRAPUR_SOURCE,
    parser_version="esic-rudrapur-tenders-v1",
    scope=(
        "ESIC public tender register (https://esic.gov.in/tenders) strictly scoped to Uttarakhand / Rudrapur "
        "units (ESIC Hospital Rudrapur, RO Dehradun, Haridwar, Kashipur) via state=22 filter plus national "
        "feed sweep, with direct /attachments/tenderfile/ PDFs. Zero overlap with other ESIC slices."
    ),
)

PHSC_ADAPTER = PHSCAdapter()

ESIC_AND_STATE_ADAPTERS: dict[str, SourceAdapter] = {
    ESIC_CENTRAL_ADAPTER.source: ESIC_CENTRAL_ADAPTER,
    ESIC_PUNJAB_ADAPTER.source: ESIC_PUNJAB_ADAPTER,
    ESIC_HARYANA_ADAPTER.source: ESIC_HARYANA_ADAPTER,
    ESIC_BADDI_ADAPTER.source: ESIC_BADDI_ADAPTER,
    ESIC_RUDRAPUR_ADAPTER.source: ESIC_RUDRAPUR_ADAPTER,
    PHSC_ADAPTER.source: PHSC_ADAPTER,
}
