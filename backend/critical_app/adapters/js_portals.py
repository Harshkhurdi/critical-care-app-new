"""Playwright-backed listing adapters for JavaScript-rendered official institutional portals.

Targets:
- gmc-baramulla: Next.js client-rendered notifications register with Tenders filter + direct PDFs.
- bps-gmc: ASP.NET WebForms GridView with __doPostBack pagination + direct first-party PDFs.
- gmc-amritsar: Wix-rendered notices table with direct /_files/ugd/*.pdf documents.
- pgimer-chandigarh: JSP frame/redirect tender register (Tender_Catg_View.jsp -> View_Catg.jsp iframe).
"""

from __future__ import annotations

from datetime import datetime
from html.parser import HTMLParser
import re
from urllib.parse import parse_qsl, quote, unquote, urljoin, urlsplit, urlunsplit

from .browser_fetch import BrowserFetchResult, fetch_rendered_page
from .hll import gem_reference
from .institutional_candidates import NON_ACQUISITION, SUPPLEMENTAL, equipment_signals
from .listings import (
    ListingAdapter,
    NON_QUALIFYING_PACKAGE,
    excluded_institution,
    is_generic_medical_package,
    stable_hash,
)
from .punjab_institutions import ACCESSORY_ONLY, SERVICE_ONLY, SUPPLEMENT, extract_official_reference
from .types import FetchedPage, FetchError, PageSpec

# --- Source URLs and Constants ---

GMC_BARAMULLA_SOURCE = "gmc-baramulla"
GMC_BARAMULLA_URL = "https://www.gmcbaramulla.ac.in/notifications"
GMC_BARAMULLA_HOSTS = ("www.gmcbaramulla.ac.in", "gmcbaramulla.ac.in")

BPS_GMC_SOURCE = "bps-gmc"
BPS_GMC_URL = "https://bpsgmckhanpur.ac.in/news-details.aspx"
BPS_GMC_HOSTS = ("bpsgmckhanpur.ac.in", "www.bpsgmckhanpur.ac.in")
BPS_GMC_DEEP_PAGES = 3

GMC_AMRITSAR_SOURCE = "gmc-amritsar"
GMC_AMRITSAR_URL = "https://www.gmc.edu.in/notices"
GMC_AMRITSAR_HOSTS = ("www.gmc.edu.in", "gmc.edu.in")

PGIMER_SOURCE = "pgimer-chandigarh"
PGIMER_TENDERS_URL = "https://pgimer.edu.in/PGIMER_PORTAL/PGIMERPORTAL/Tender/JSP/Tender_Catg_View.jsp?countt=0"
PGIMER_FRAME_BASE = "https://pgimer.edu.in/PGIMER_PORTAL/PGIMERPORTAL/Tender/JSP/"
PGIMER_HOSTS = ("pgimer.edu.in", "www.pgimer.edu.in")

# --- Shared Parsing Helpers ---

DATE_DMY_PATTERN = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](20\d{2})\b")
DATE_DMONY_PATTERN = re.compile(
    r"\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*[,\s]+(20\d{2})\b",
    re.I,
)
MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}
NON_PROCUREMENT_NOTICE = re.compile(
    r"\b(?:senior resident|junior resident|tutor|demonstrator|faculty|walk[- ]in[- ]interview|"
    r"interview|counselling|counseling|admission|paramedical courses?|date sheet|pg bond|"
    r"aiq|screening test|selected candidates|waiting list|empanelment of|recruitment|"
    r"auction of parking|car parking|canteen|cafeteria|shopping complex|shop no\.?|"
    r"rate of interest|fix deposit|fixed deposit|lpg cylinders?|pension adalat|"
    r"hostel allotment|result for the post|cbt result|document verification|"
    r"civil work|road work|whitewashing|painting|toilet|balcony railing|play area|"
    r"pota cabin|wrapping the dead bodies|insurance of vehicles|housekeeping|laundry services|"
    r"security services)\b",
    re.I,
)
PROCUREMENT_CUE = re.compile(
    r"\b(?:tender|e-?tender|niq|nit|quotation|e-?quotation|gem\b|bid|bidding|procurement|"
    r"purchase|supply|equipment|ventilator|defibrillator|monitor|infusion|syringe|c-?arm|"
    r"corrigendum|addendum)\b",
    re.I,
)
PGIMER_REF_PATTERN = re.compile(
    r"\b(?:Notice\s+No\.?\s*|Tender\s+Notice\s+No\.?\s*)([A-Z0-9][A-Z0-9()/._-]{4,40})",
    re.I,
)
GEM_FILENAME_ID = re.compile(r"GeM[-_]Bidding[-_](\d{5,12})", re.I)


def _clean_text(value: str) -> str:
    return " ".join(value.replace("\xa0", " ").split())


def parse_dmy_date(text: str) -> str | None:
    """Parse DD/MM/YYYY, D/M/YYYY, DD.MM.YYYY, DD-MM-YYYY, or DD Mon YYYY into ISO YYYY-MM-DD."""
    if not text:
        return None
    cleaned = _clean_text(text)
    if cleaned.lower() in {"null", "none", "na", "n/a", "-"}:
        return None
    if m := DATE_DMY_PATTERN.search(cleaned):
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return datetime(year, month, day).date().isoformat()
        except ValueError:
            return None
    if m := DATE_DMONY_PATTERN.search(cleaned):
        day = int(m.group(1))
        month = MONTH_MAP.get(m.group(2).lower()[:4] if m.group(2).lower().startswith("sept") else m.group(2).lower()[:3])
        year = int(m.group(3))
        if month:
            try:
                return datetime(year, month, day).date().isoformat()
            except ValueError:
                return None
    return None


def _normalize_first_party_pdf(base_url: str, href: str, allowed_hosts: tuple[str, ...]) -> str | None:
    if not href or href.strip().lower().startswith(("javascript:", "mailto:", "tel:", "#")):
        return None
    try:
        resolved = urlsplit(urljoin(base_url, href.strip()))
    except ValueError:
        return None
    if resolved.scheme not in {"http", "https"} or resolved.netloc.lower() not in allowed_hosts:
        return None
    path = unquote(resolved.path, errors="replace")
    if not path.lower().endswith(".pdf"):
        return None
    if not all(ch == "\xa0" or ch.isprintable() for ch in path):
        return None
    if any(bad in path for bad in ("\\", "\x00", "\ufffd")) or any(part in {".", ".."} for part in path.split("/")):
        return None
    normalized_path = quote(path, safe="/-._~()+")
    return urlunsplit(("https", resolved.netloc.lower(), normalized_path, "", ""))


def _classify_notice_equipment(title: str, *, has_document: bool, category_hint: str = "") -> dict:
    """Compute equipment signals while suppressing recruitment, civil works, and service-only rows."""
    if not has_document:
        return {"categories": []}
    if category_hint.strip().lower() in {"civil work", "tenders for commercial sites", "admission"}:
        return {"categories": []}
    if NON_PROCUREMENT_NOTICE.search(title) or SUPPLEMENTAL.search(title) or SUPPLEMENT.search(title):
        return {"categories": []}
    if SERVICE_ONLY.search(title) or ACCESSORY_ONLY.search(title) or NON_ACQUISITION.search(title):
        return {"categories": []}
    if NON_QUALIFYING_PACKAGE.search(title):
        return {"categories": []}
    signals = equipment_signals(title, True)
    if not signals["categories"] and not signals.get("potential_medical") and is_generic_medical_package(title):
        return {"categories": [], "potential_medical": True}
    return signals


def _is_supplemental(title: str) -> bool:
    return bool(SUPPLEMENTAL.search(title) or SUPPLEMENT.search(title))


def _extract_reference(title: str, pdf_url: str | None = None) -> str | None:
    ref = extract_official_reference(title)
    if ref:
        return ref
    if pdf_url:
        if m := GEM_FILENAME_ID.search(unquote(pdf_url)):
            return f"GeM-Bidding-{m.group(1)}"
    if m := PGIMER_REF_PATTERN.search(title):
        return m.group(1).rstrip(".,;:")
    return None


# --- 1. GMC Baramulla (Next.js) ---


class _BaramullaCardParser(HTMLParser):
    """Extract notification cards from the rendered GMC Baramulla Next.js DOM."""

    def __init__(self) -> None:
        super().__init__()
        self.cards: list[dict] = []
        self._in_card = False
        self._card_depth = 0
        self._capture_tag: str | None = None
        self._buf: list[str] = []
        self._current: dict | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = set((attr_map.get("class") or "").split())
        if not self._in_card and tag == "div" and {"border", "rounded-md"} <= classes:
            self._in_card = True
            self._card_depth = 1
            self._current = {"spans": [], "paragraphs": [], "links": []}
            return
        if not self._in_card:
            return
        if tag == "div":
            self._card_depth += 1
        elif tag in {"span", "p"}:
            self._capture_tag = tag
            self._buf = []
        elif tag == "a":
            href = attr_map.get("href") or ""
            if href and self._current is not None:
                self._current["links"].append(href)

    def handle_data(self, data: str) -> None:
        if self._in_card and self._capture_tag is not None:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if not self._in_card:
            return
        if tag == self._capture_tag and self._current is not None:
            text = _clean_text("".join(self._buf))
            if text:
                if tag == "span":
                    self._current["spans"].append(text)
                elif tag == "p":
                    self._current["paragraphs"].append(text)
            self._capture_tag = None
            self._buf = []
        if tag == "div":
            self._card_depth -= 1
            if self._card_depth <= 0:
                if self._current and (self._current["paragraphs"] or self._current["links"]):
                    self.cards.append(self._current)
                self._in_card = False
                self._current = None


def parse_gmc_baramulla(html: str, page: PageSpec) -> list[dict]:
    parser = _BaramullaCardParser()
    parser.feed(html)
    parser.close()
    if not parser.cards:
        raise ValueError("GMC Baramulla rendered page contained no notification cards.")

    notices: list[dict] = []
    seen_keys: set[str] = set()
    for card in parser.cards:
        title = _clean_text(" ".join(card["paragraphs"]))
        if not title or excluded_institution(title):
            continue
        date_iso = None
        date_text = None
        category = ""
        for span in card["spans"]:
            parsed = parse_dmy_date(span)
            if parsed and date_iso is None:
                date_iso = parsed
                date_text = span.replace("📅", "").strip()
            elif not parsed and len(span) <= 40:
                category = span
        pdf_urls = [
            url
            for href in card["links"]
            if (url := _normalize_first_party_pdf(page.url, href, GMC_BARAMULLA_HOSTS))
        ]
        primary_pdf = pdf_urls[0] if pdf_urls else None
        key = stable_hash(GMC_BARAMULLA_SOURCE, primary_pdf or f"{date_iso or ''}:{title}")
        if key in seen_keys:
            continue
        seen_keys.add(key)
        supplemental = _is_supplemental(title)
        reference = _extract_reference(title, primary_pdf)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": reference,
            "listing_title": title,
            "listing_category": category or "Tenders",
            "url": primary_pdf or page.url,
            "linked_notices": [{"label": "Additional notice PDF", "url": u} for u in pdf_urls[1:]],
            "listed_published_date": date_iso,
            "listed_published_date_text": date_text,
            **_classify_notice_equipment(title, has_document=bool(primary_pdf), category_hint=category),
        })
    return notices


# --- 2. BPS GMC Khanpur Kalan (ASP.NET WebForms GridView + JS Postbacks) ---


class _SimpleTableExtractor(HTMLParser):
    """Extract rows (text + links per cell) from a specific HTML table by id or class."""

    def __init__(self, *, table_id: str | None = None, table_class: str | None = None, first_table: bool = False) -> None:
        super().__init__()
        self.table_id = table_id
        self.table_class = table_class
        self.first_table = first_table
        self.rows: list[tuple[list[tuple[str, list[str]]], str]] = []
        self._depth = 0
        self._in_tr = False
        self._tr_class = ""
        self._in_cell = False
        self._cell_text: list[str] = []
        self._cell_links: list[str] = []
        self._current_row: list[tuple[str, list[str]]] = []
        self._nested_table_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "table":
            if self._depth == 0:
                matched = False
                if self.table_id and attr_map.get("id") == self.table_id:
                    matched = True
                elif self.table_class and self.table_class in (attr_map.get("class") or "").split():
                    matched = True
                elif self.first_table and not self.rows:
                    matched = True
                if matched:
                    self._depth = 1
                return
            self._nested_table_depth += 1
            return
        if self._depth == 0 or self._nested_table_depth > 0:
            return
        if tag == "tr":
            self._in_tr = True
            self._tr_class = attr_map.get("class") or ""
            self._current_row = []
        elif tag in {"td", "th"} and self._in_tr:
            self._in_cell = True
            self._cell_text = []
            self._cell_links = []
        elif tag == "a" and self._in_cell:
            href = attr_map.get("href") or ""
            if href:
                self._cell_links.append(href)

    def handle_data(self, data: str) -> None:
        if self._depth > 0 and self._nested_table_depth == 0 and self._in_cell:
            self._cell_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._depth == 0:
            return
        if tag == "table":
            if self._nested_table_depth > 0:
                self._nested_table_depth -= 1
            else:
                self._depth = 0
            return
        if self._nested_table_depth > 0:
            return
        if tag in {"td", "th"} and self._in_cell:
            self._current_row.append((_clean_text("".join(self._cell_text)), list(self._cell_links)))
            self._in_cell = False
        elif tag == "tr" and self._in_tr:
            if self._current_row:
                self.rows.append((self._current_row, self._tr_class))
            self._in_tr = False


def parse_bps_gmc(html: str, page: PageSpec) -> list[dict]:
    extractor = _SimpleTableExtractor(table_id="ContentPlaceHolder1_gvData")
    extractor.feed(html)
    extractor.close()
    if not extractor.rows:
        raise ValueError("BPS GMC news-details GridView table (ContentPlaceHolder1_gvData) was not found.")

    header = tuple(cell[0].lower() for cell in extractor.rows[0][0])
    if len(header) < 3 or "title" not in header[1]:
        raise ValueError("BPS GMC GridView table headers changed.")

    notices: list[dict] = []
    seen_keys: set[str] = set()
    for row_cells, tr_class in extractor.rows[1:]:
        if "pgr" in tr_class.split():
            continue
        if len(row_cells) < 3:
            continue
        serial_text = row_cells[0][0]
        if not serial_text.isdigit():
            continue
        title = row_cells[1][0]
        if not title or excluded_institution(title):
            continue
        all_links = row_cells[1][1] + row_cells[2][1]
        pdf_urls = [
            url
            for href in all_links
            if (url := _normalize_first_party_pdf(page.url, href, BPS_GMC_HOSTS))
        ]
        primary_pdf = pdf_urls[0] if pdf_urls else None
        key = stable_hash(BPS_GMC_SOURCE, primary_pdf or title)
        if key in seen_keys:
            continue
        seen_keys.add(key)

        date_iso = parse_dmy_date(title)
        supplemental = _is_supplemental(title)
        is_proc = bool(PROCUREMENT_CUE.search(title)) and not bool(NON_PROCUREMENT_NOTICE.search(title))
        signals = (
            _classify_notice_equipment(title, has_document=bool(primary_pdf))
            if is_proc
            else {"categories": []}
        )
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else ("tender" if is_proc else "notice"),
            "reference": _extract_reference(title, primary_pdf),
            "listing_title": title,
            "url": primary_pdf or page.url,
            "linked_notices": [{"label": "Additional notice PDF", "url": u} for u in pdf_urls[1:]],
            "listed_published_date": date_iso,
            **signals,
        })
    return notices


# --- 3. GMC Amritsar (Wix Notices Table) ---


def parse_gmc_amritsar(html: str, page: PageSpec) -> list[dict]:
    extractor = _SimpleTableExtractor(table_class="wixui-table")
    extractor.feed(html)
    extractor.close()
    if not extractor.rows:
        # Fallback to first table if Wix changed table wrapper class
        extractor = _SimpleTableExtractor(first_table=True)
        extractor.feed(html)
        extractor.close()
    if not extractor.rows:
        raise ValueError("GMC Amritsar Wix notices table was not found in rendered DOM.")

    data_rows = extractor.rows
    first_cells = [c[0].lower() for c in data_rows[0][0]]
    if first_cells and "title" in first_cells[0]:
        data_rows = data_rows[1:]

    notices: list[dict] = []
    seen_keys: set[str] = set()
    for row_cells, _ in data_rows:
        if len(row_cells) < 2:
            continue
        title = row_cells[0][0]
        if not title or title.lower().startswith("wix:document://") or excluded_institution(title):
            continue
        category = row_cells[2][0] if len(row_cells) >= 3 else ""
        date_text = row_cells[3][0] if len(row_cells) >= 4 else ""
        date_iso = parse_dmy_date(date_text) or parse_dmy_date(title)

        all_links = [href for cell in row_cells for href in cell[1]]
        pdf_urls = list(dict.fromkeys(
            url
            for href in all_links
            if (url := _normalize_first_party_pdf(page.url, href, GMC_AMRITSAR_HOSTS))
        ))
        primary_pdf = pdf_urls[0] if pdf_urls else None
        key = stable_hash(GMC_AMRITSAR_SOURCE, primary_pdf or f"{date_iso or ''}:{title}")
        if key in seen_keys:
            continue
        seen_keys.add(key)

        supplemental = _is_supplemental(title)
        cat_lower = category.lower()
        is_proc = (
            cat_lower in {"niq", "nit", "tender", "tenders", "quotation", "quotations", "procurement"}
            or (bool(PROCUREMENT_CUE.search(title)) and cat_lower not in {"admission", "admissions", "examination", "recruitment"})
        )
        signals = (
            _classify_notice_equipment(title, has_document=bool(primary_pdf), category_hint=category)
            if is_proc
            else {"categories": []}
        )
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else ("tender" if is_proc else "notice"),
            "reference": _extract_reference(title, primary_pdf),
            "listing_title": title,
            "listing_category": category or None,
            "url": primary_pdf or page.url,
            "linked_notices": [{"label": "Additional notice PDF", "url": u} for u in pdf_urls[1:]],
            "listed_published_date": date_iso,
            "listed_published_date_text": date_text or None,
            **signals,
        })
    return notices


# --- 4. PGIMER Chandigarh (Frame / Redirect JSP Tender Register) ---


def _pgimer_detail_url(base_url: str, href: str) -> tuple[str | None, str | None]:
    if not href or href.strip().lower().startswith(("javascript:", "#")):
        return None, None
    try:
        resolved = urlsplit(urljoin(base_url, href.strip()))
    except ValueError:
        return None, None
    if resolved.scheme not in {"http", "https"} or resolved.netloc.lower() not in PGIMER_HOSTS:
        return None, None
    query_pairs = parse_qsl(resolved.query, keep_blank_values=True)
    params = dict(query_pairs)
    tender_id = params.get("tenderId")
    if tender_id and not re.fullmatch(r"[0-9]{1,12}", tender_id):
        tender_id = None
    clean_url = urlunsplit(("https", resolved.netloc.lower(), resolved.path, resolved.query, ""))
    return clean_url, tender_id


from .unlocked_institutions import PGIMER_SATELLITE_SCOPE, pgimer_document_route


def parse_pgimer(html: str, page: PageSpec, *, frame_url: str | None = None) -> list[dict]:
    base_url = frame_url or PGIMER_FRAME_BASE
    extractor = _SimpleTableExtractor(first_table=True)
    extractor.feed(html)
    extractor.close()
    if not extractor.rows:
        raise ValueError("PGIMER tender table was not found in rendered page or iframe.")

    header_row_idx = None
    for idx, (cells, _) in enumerate(extractor.rows[:5]):
        labels = [c[0].lower() for c in cells]
        if len(labels) >= 4 and "tender" in labels[1] and "date" in labels[2]:
            header_row_idx = idx
            break
    if header_row_idx is None:
        raise ValueError("PGIMER tender table headers changed.")

    notices: list[dict] = []
    seen_keys: set[str] = set()
    for cells, _ in extractor.rows[header_row_idx + 1 :]:
        if len(cells) < 4:
            continue
        serial = cells[0][0].strip()
        if not re.fullmatch(r"[0-9]{1,5}\.?", serial):
            continue
        title = cells[1][0]
        date_text = cells[2][0]
        category = cells[3][0]
        if not title or excluded_institution(title) or PGIMER_SATELLITE_SCOPE.search(title):
            continue

        detail_url = None
        tender_id = None
        for href in cells[1][1]:
            cand_url, cand_id = _pgimer_detail_url(base_url, href)
            if cand_url:
                detail_url = cand_url
                tender_id = cand_id
                break

        end_date = parse_dmy_date(date_text)
        key = stable_hash(PGIMER_SOURCE, tender_id or detail_url or f"{category}:{title}")
        if key in seen_keys:
            continue
        seen_keys.add(key)

        supplemental = bool(re.match(r"^\s*corrigendum\b", title, re.I)) or _is_supplemental(
            re.sub(r"^\(\s*corrigendum\s+attached\s*\)\s*", "", title, flags=re.I)
        )
        has_corrigendum = "corrigendum attached" in title.lower()
        signals = _classify_notice_equipment(title, has_document=bool(detail_url), category_hint=category)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": _extract_reference(title),
            "listing_notice_id": tender_id,
            "listing_title": title,
            "listing_category": category or None,
            "has_corrigendum_attached": has_corrigendum,
            "url": detail_url or page.url,
            "listed_end_date": None if supplemental else end_date,
            "listed_end_date_text": None if date_text.lower() == "null" else (date_text or None),
            **signals,
        })
    return notices


# --- Playwright-Backed ListingAdapter Subclasses ---


class BrowserListingAdapter(ListingAdapter):
    """ListingAdapter that fetches rendered HTML via headless Playwright Chromium."""

    auto_documents: bool = True
    document_hosts: tuple[str, ...] = ()

    def __init__(
        self,
        source: str,
        pages: tuple[PageSpec, ...],
        parser,
        parser_version: str,
        scope: str,
        *,
        document_hosts: tuple[str, ...] = (),
        auto_documents: bool = True,
        timeout_ms: int = 30_000,
        include_frames: bool = False,
        wait_selector: str | None = None,
        post_load_wait_ms: int = 1200,
    ) -> None:
        super().__init__(source, pages, parser, parser_version, scope)
        self.document_hosts = document_hosts
        self.auto_documents = auto_documents
        self.timeout_ms = timeout_ms
        self.include_frames = include_frames
        self.wait_selector = wait_selector
        self.post_load_wait_ms = post_load_wait_ms

    def _on_page(self, page_spec: PageSpec, pw_page) -> None:
        return None

    def _parse_result(self, result: BrowserFetchResult, page: PageSpec) -> list[dict]:
        return self.parser(result.html, page)

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified listing.")
        result = fetch_rendered_page(
            page.url,
            timeout_ms=self.timeout_ms,
            wait_selector=self.wait_selector,
            post_load_wait_ms=self.post_load_wait_ms,
            include_frames=self.include_frames,
            on_page=lambda pw_page: self._on_page(page, pw_page),
        )
        try:
            notices = self._parse_result(result, page)
        except ValueError as error:
            raise FetchError("PARSE_ERROR", str(error)) from None
        return FetchedPage(
            notices,
            result.byte_length,
            result.content_fingerprint,
            page,
            scope_limit=self.scope,
        )


class GMCBaramullaAdapter(BrowserListingAdapter):
    auto_documents = True
    document_hosts = GMC_BARAMULLA_HOSTS

    def __init__(self) -> None:
        super().__init__(
            GMC_BARAMULLA_SOURCE,
            (PageSpec("notifications-tenders", 1, GMC_BARAMULLA_URL),),
            parse_gmc_baramulla,
            "gmc-baramulla-nextjs-v1",
            "Public GMC Baramulla Next.js notifications register (Tenders tab) with first-party PDF links.",
            document_hosts=GMC_BARAMULLA_HOSTS,
            auto_documents=True,
            post_load_wait_ms=1500,
        )

    def _on_page(self, page_spec: PageSpec, pw_page) -> None:
        try:
            btn = pw_page.get_by_role("button", name=re.compile(r"^\s*tenders\s*$", re.I))
            if btn.count() > 0:
                btn.first.click(timeout=5_000)
                pw_page.wait_for_timeout(1500)
        except Exception:
            pass


class BPSGMCAdapter(BrowserListingAdapter):
    auto_documents = True
    document_hosts = BPS_GMC_HOSTS

    def __init__(self) -> None:
        super().__init__(
            BPS_GMC_SOURCE,
            (PageSpec("news-details", 1, BPS_GMC_URL),),
            parse_bps_gmc,
            "bps-gmc-webforms-v1",
            "Public BPS GMC Khanpur Kalan ASP.NET news/tenders GridView with first-party PDF documents.",
            document_hosts=BPS_GMC_HOSTS,
            auto_documents=True,
            wait_selector="#ContentPlaceHolder1_gvData",
            post_load_wait_ms=1000,
        )
        self._deep_pages = tuple(
            PageSpec(f"news-details:{n}", n, BPS_GMC_URL)
            for n in range(2, BPS_GMC_DEEP_PAGES + 1)
        )

    def plan_deep(self) -> list[PageSpec]:
        return list(self._deep_pages)

    def accepts_page(self, page: PageSpec | None) -> bool:
        return super().accepts_page(page) or (page in self._deep_pages)

    @staticmethod
    def _first_row_serial(pw_page) -> str:
        try:
            rows = pw_page.locator("#ContentPlaceHolder1_gvData tr")
            if rows.count() > 1:
                return (rows.nth(1).locator("td").first.inner_text(timeout=2_000) or "").strip()
        except Exception:
            pass
        return ""

    def _click_pager_and_wait(self, pw_page, pager_locator, target_page: int) -> None:
        before_serial = self._first_row_serial(pw_page)
        try:
            with pw_page.expect_navigation(wait_until="domcontentloaded", timeout=15_000):
                pager_locator.first.click(timeout=8_000)
        except Exception:
            # Fallback if postback completed asynchronously or without full document navigation.
            pass
        try:
            pw_page.wait_for_selector("#ContentPlaceHolder1_gvData", timeout=12_000)
        except Exception:
            pass
        # Wait briefly for GridView rows to reflect the new page (avoid reading stale/mid-postback DOM).
        for _ in range(10):
            cur_serial = self._first_row_serial(pw_page)
            if cur_serial and cur_serial != before_serial:
                break
            pw_page.wait_for_timeout(300)
        try:
            pw_page.wait_for_load_state("networkidle", timeout=5_000)
        except Exception:
            pass

    def _navigate_to_page(self, page_spec: PageSpec, pw_page, nav_state: dict) -> None:
        if page_spec.number <= 1:
            return
        # ASP.NET GridView renders pager links for pages 2..10 directly on page 1.
        # Jumping directly to Page$N avoids chaining multiple 1MB ViewState postbacks.
        direct = pw_page.locator(
            f"#ContentPlaceHolder1_gvData tr.pgr a[href*='Page${page_spec.number}']"
        )
        if direct.count() > 0:
            self._click_pager_and_wait(pw_page, direct, page_spec.number)
            return

        # Fallback: step sequentially if the requested page is beyond the first pager window.
        for target in range(2, page_spec.number + 1):
            pager_link = pw_page.locator(
                f"#ContentPlaceHolder1_gvData tr.pgr a[href*='Page${target}']"
            )
            if pager_link.count() == 0:
                nav_state["exhausted"] = True
                return
            self._click_pager_and_wait(pw_page, pager_link, target)

    def _on_page(self, page_spec: PageSpec, pw_page) -> None:
        self._navigate_to_page(page_spec, pw_page, {})

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified listing.")
        nav_state: dict = {"exhausted": False}
        result = fetch_rendered_page(
            page.url,
            timeout_ms=self.timeout_ms,
            wait_selector=self.wait_selector,
            post_load_wait_ms=self.post_load_wait_ms,
            include_frames=self.include_frames,
            on_page=lambda pw_page: self._navigate_to_page(page, pw_page, nav_state),
        )
        if page.number > 1 and nav_state["exhausted"]:
            return FetchedPage(
                [],
                result.byte_length,
                result.content_fingerprint,
                page,
                scope_limit=f"{self.scope} End of pagination reached before page {page.number}.",
            )
        try:
            notices = self._parse_result(result, page)
        except ValueError as error:
            raise FetchError("PARSE_ERROR", str(error)) from None
        return FetchedPage(
            notices,
            result.byte_length,
            result.content_fingerprint,
            page,
            scope_limit=self.scope,
        )


class GMCAmritsarAdapter(BrowserListingAdapter):
    auto_documents = True
    document_hosts = GMC_AMRITSAR_HOSTS

    def __init__(self) -> None:
        super().__init__(
            GMC_AMRITSAR_SOURCE,
            (PageSpec("notices", 1, GMC_AMRITSAR_URL),),
            parse_gmc_amritsar,
            "gmc-amritsar-wix-v1",
            "Public GMC Amritsar Wix notices and NIQ register with first-party PDF documents.",
            document_hosts=GMC_AMRITSAR_HOSTS,
            auto_documents=True,
            wait_selector="tr.wixui-table__row",
            post_load_wait_ms=1500,
        )


class PGIMERChandigarhAdapter(BrowserListingAdapter):
    auto_documents = True
    document_hosts = PGIMER_HOSTS

    def __init__(self) -> None:
        super().__init__(
            PGIMER_SOURCE,
            (PageSpec("tenders", 1, PGIMER_TENDERS_URL),),
            parse_pgimer,
            "pgimer-chandigarh-frame-v1",
            "Public PGIMER Chandigarh JSP tender register (iframe View_Catg.jsp). "
            "Listing rows link to PGIMER tender detail pages; CPPP organisation search remains separate.",
            document_hosts=PGIMER_HOSTS,
            auto_documents=True,
            include_frames=True,
            post_load_wait_ms=1800,
        )

    def document_route(self, value: str) -> tuple[str, str] | None:
        return pgimer_document_route(value)

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified listing.")
        from hashlib import sha256

        result = fetch_rendered_page(
            page.url,
            timeout_ms=self.timeout_ms,
            wait_selector=self.wait_selector,
            post_load_wait_ms=self.post_load_wait_ms,
            include_frames=True,
            on_page=lambda pw_page: self._on_page(page, pw_page),
        )
        chosen_html = result.html
        chosen_url = result.final_url
        for frame_url, frame_html in result.frames_html:
            if "view_catg" in frame_url.lower() or "date of submission" in frame_html.lower():
                chosen_html = frame_html
                chosen_url = frame_url
                break
        try:
            notices = parse_pgimer(chosen_html, page, frame_url=chosen_url)
        except ValueError as error:
            raise FetchError("PARSE_ERROR", str(error)) from None
        encoded = chosen_html.encode("utf-8", errors="replace")
        return FetchedPage(
            notices,
            len(encoded),
            sha256(encoded).hexdigest(),
            page,
            scope_limit=self.scope,
        )


GMC_BARAMULLA_ADAPTER = GMCBaramullaAdapter()
BPS_GMC_ADAPTER = BPSGMCAdapter()
GMC_AMRITSAR_ADAPTER = GMCAmritsarAdapter()
PGIMER_CHANDIGARH_ADAPTER = PGIMERChandigarhAdapter()

JS_PORTAL_ADAPTERS: dict[str, ListingAdapter] = {
    GMC_BARAMULLA_ADAPTER.source: GMC_BARAMULLA_ADAPTER,
    BPS_GMC_ADAPTER.source: BPS_GMC_ADAPTER,
    GMC_AMRITSAR_ADAPTER.source: GMC_AMRITSAR_ADAPTER,
    PGIMER_CHANDIGARH_ADAPTER.source: PGIMER_CHANDIGARH_ADAPTER,
}
