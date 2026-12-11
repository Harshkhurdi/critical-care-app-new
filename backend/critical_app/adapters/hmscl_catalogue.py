"""Read-only parser for the public HMSCL Approved Equipment Rate-Contract Catalogue.

HMSCL publishes approved medical equipment rate contracts at:
    https://hmscl.org.in/Page.aspx?slug=equipment-instruments

Contractual invariant (Sections 13 & 28):
- Entries in this catalogue are ALREADY-AWARDED / APPROVED RATE CONTRACTS with fixed
  unit prices, named vendors, and validity windows (`Valid From` / `Valid Till`).
- They MUST ALWAYS be classified as ``rate_contract`` (``is_open_tender=False``) and
  MUST NEVER be inserted or promoted as open purchase tenders, nor may ``Valid Till``
  ever be treated as a bid submission deadline.
- Open HMSCL tenders continue to be published on Haryana eProcurement
  (``https://etenders.hry.nic.in/``) and GeM.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
import re
from urllib.parse import urlencode, urljoin

from .listings import matches_for, stable_hash
from .public_http import HTML_LIMIT, check_robots, has_captcha, public_get
from .tables import PublicTable
from .types import FetchError, PageSpec

SOURCE = "hmscl-rate-contracts"
HOST = "https://hmscl.org.in"
ROBOTS_URL = f"{HOST}/robots.txt"
CATALOGUE_SLUG = "equipment-instruments"
CATALOGUE_URL = f"{HOST}/Page.aspx?slug={CATALOGUE_SLUG}"
DISCLAIMER_URL = f"{HOST}/Page.aspx?slug=disclaimer"
DEFAULT_PAGE_SIZE = 25
MAX_CATALOGUE_PAGES = 10
PROCUREMENT_TYPE = "rate_contract"

HEADERS = (
    "Sr No",
    "Equipment / Instrument",
    "RC Number",
    "RC Rate in INR (excl. GST)",
    "Vendor",
    "Valid From",
    "Valid Till",
)

COUNT_RE = re.compile(r"<strong>\s*(\d+)\s*</strong>\s*active\s+contract\(s\)\s+found\.", re.I)
PAGE_OF_RE = re.compile(r"Page\s+(\d+)\s+of\s+(\d+)", re.I)
NEXT_PAGE_RE = re.compile(
    r'href=["\']([^"\']*slug=equipment-instruments[^"\']*page=(\d+)[^"\']*)["\'][^>]*>\s*Next',
    re.I,
)
RATE_NUMBER_RE = re.compile(r"^\d+(?:\.\d+)?$")
RC_REFERENCE_RE = re.compile(
    r"^(?P<series>\d+/\d+)-"
    r"(?:(?:(?P<rev>RV|AM)-)?RC-(?P<agency>H?MSCL)|(?P<agency_alt>H?MSCL)-RC)-"
    r"(?P<number>\d+)-(?P<branch>[A-Z]{1,4})"
    r"/\s*Tend\.+\s*/\s*(?P<fy>20\d{2}-\d{2})"
    r"(?:/\s*(?P<memo>[0-9]+(?:-[0-9]+)?))?"
    r"(?:/\s*(?P<trailing>.+))?$",
    re.I,
)
RC_REVISION_LABELS = {
    "RV": "revised",
    "AM": "amended",
}


@dataclass(frozen=True)
class UnderlyingTenderRef:
    """Structured original HMSCL tender reference extracted from an approved RC number."""

    tender_ref: str
    tender_code: str
    series: str
    tender_number: str
    branch: str
    fiscal_year: str
    dispatch_memo: str | None = None
    revision_kind: str = "initial"
    trailing_note: str | None = None

    def to_dict(self) -> dict[str, str | None]:
        return {
            "tender_ref": self.tender_ref,
            "tender_code": self.tender_code,
            "series": self.series,
            "tender_number": self.tender_number,
            "branch": self.branch,
            "fiscal_year": self.fiscal_year,
            "dispatch_memo": self.dispatch_memo,
            "revision_kind": self.revision_kind,
            "trailing_note": self.trailing_note,
        }


def parse_underlying_tender_ref(rc_number: str | None) -> UnderlyingTenderRef | None:
    """Extract the underlying HMSCL tender reference from a rate-contract number.

    Handles observed HMSCL catalogue variants:
    - ``3/3-RC-HMSCL-472-H/Tend./2025-26/10699-10700`` -> ``3/3-HMSCL-472-H/Tend./2025-26``
    - ``3/3-HMSCL-RC-480-H/Tend./2025-26/10703`` (swapped HMSCL-RC order)
    - ``3/3-RV-RC-HMSCL-329-H/Tend./2026-27/9772`` (revised RC)
    - ``3/3-AM-RC-HMSCL-299-H/Tend./2025-26/5055-56`` (amended RC)
    - ``3/3-RC-MSCL-454-H/Tend./2025-26/5803-5804`` (typo MSCL normalized to HMSCL)
    - ``3/3-RC-HMSCL-493-H/Tend../2026-27/10706`` (double-dot Tend..)
    """
    if not rc_number:
        return None
    cleaned = " ".join(rc_number.split())
    match = RC_REFERENCE_RE.fullmatch(cleaned)
    if not match:
        return None
    series = match.group("series")
    number = match.group("number")
    branch = match.group("branch").upper()
    fy = match.group("fy")
    rev_raw = (match.group("rev") or "").upper()
    revision_kind = RC_REVISION_LABELS.get(rev_raw, "initial")
    memo = match.group("memo")
    trailing = (match.group("trailing") or "").strip() or None
    tender_code = f"HMSCL-{number}-{branch}"
    tender_ref = f"{series}-{tender_code}/Tend./{fy}"
    return UnderlyingTenderRef(
        tender_ref=tender_ref,
        tender_code=tender_code,
        series=series,
        tender_number=number,
        branch=branch,
        fiscal_year=fy,
        dispatch_memo=memo,
        revision_kind=revision_kind,
        trailing_note=trailing,
    )


def build_validity_window(
    valid_from: str | None,
    valid_till: str | None,
    *,
    valid_from_text: str = "",
    valid_till_text: str = "",
) -> dict[str, str | int | bool | None]:
    """Build a structured rate-contract validity window (strictly never a bid deadline)."""
    duration_days: int | None = None
    if valid_from and valid_till:
        try:
            delta = (date.fromisoformat(valid_till) - date.fromisoformat(valid_from)).days
            if delta >= 0:
                duration_days = delta
        except ValueError:
            duration_days = None
    return {
        "valid_from": valid_from,
        "valid_till": valid_till,
        "valid_from_text": valid_from_text,
        "valid_till_text": valid_till_text,
        "duration_days": duration_days,
        "is_bid_deadline": False,
    }


def catalogue_page_url(page_number: int = 1, page_size: int = DEFAULT_PAGE_SIZE) -> str:
    if page_number < 1:
        raise ValueError("Catalogue page number must be >= 1.")
    if page_size not in {10, 25, 50}:
        raise ValueError("HMSCL catalogue page size must be one of 10, 25, or 50.")
    if page_number == 1 and page_size == DEFAULT_PAGE_SIZE:
        return CATALOGUE_URL
    query = urlencode({"slug": CATALOGUE_SLUG, "q": "", "pageSize": str(page_size), "page": str(page_number)})
    return f"{HOST}/Page.aspx?{query}"


def parse_hmscl_date(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = " ".join(value.split())
    for fmt in ("%d %b %Y", "%d-%b-%Y", "%d.%m.%Y", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def parse_rate_inr(value: str | None) -> float | None:
    if not value:
        return None
    cleaned = value.replace(",", "").strip()
    if not RATE_NUMBER_RE.fullmatch(cleaned):
        return None
    return float(cleaned)


class HMSCLCatalogueTable(PublicTable):
    """Parse HMSCL `<table class="catalogue-table ...">` without regex-fragile table slicing."""

    def __init__(self, html: str):
        super().__init__("hmscl-catalogue-table")
        self.tables: list[list] = []
        self.feed(html)
        self.close()
        if self.depth:
            raise ValueError("HMSCL returned a truncated rate-contract table.")

    def handle_starttag(self, tag, attrs):
        if tag == "table" and not self.depth:
            classes = set((dict(attrs).get("class") or "").split())
            if "catalogue-table" in classes:
                attrs = [*attrs, ("id", self.table_id)]
        super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        was_table = tag == "table" and self.depth == 1
        super().handle_endtag(tag)
        if was_table:
            self.tables.append(self.rows)
            self.rows = []
            self.closed = False


@dataclass(frozen=True)
class RateContractEntry:
    sr_no: int
    equipment_name: str
    rc_number: str
    rate_inr_excl_gst: str
    rate_inr_numeric: float | None
    vendor: str
    valid_from: str | None
    valid_till: str | None
    valid_from_text: str
    valid_till_text: str
    tracked_categories: tuple[str, ...]
    entry_key: str
    source_url: str = CATALOGUE_URL
    region_key: str = "haryana"
    procurement_type: str = PROCUREMENT_TYPE
    is_open_tender: bool = False
    underlying_tender_ref: str | None = None
    underlying_tender_code: str | None = None
    rc_fiscal_year: str | None = None
    rc_dispatch_memo: str | None = None
    rc_revision_kind: str | None = None

    def __post_init__(self) -> None:
        if self.procurement_type != PROCUREMENT_TYPE:
            raise ValueError("HMSCL approved rate contracts must always have procurement_type='rate_contract'.")
        if self.is_open_tender:
            raise ValueError("HMSCL approved rate contracts must NEVER be marked as open purchase tenders.")
        parsed = parse_underlying_tender_ref(self.rc_number)
        if parsed is not None:
            if self.underlying_tender_ref is None:
                object.__setattr__(self, "underlying_tender_ref", parsed.tender_ref)
            if self.underlying_tender_code is None:
                object.__setattr__(self, "underlying_tender_code", parsed.tender_code)
            if self.rc_fiscal_year is None:
                object.__setattr__(self, "rc_fiscal_year", parsed.fiscal_year)
            if self.rc_dispatch_memo is None:
                object.__setattr__(self, "rc_dispatch_memo", parsed.dispatch_memo)
            if self.rc_revision_kind is None:
                object.__setattr__(self, "rc_revision_kind", parsed.revision_kind)

    @property
    def is_tracked_equipment(self) -> bool:
        return bool(self.tracked_categories)

    @property
    def validity_window(self) -> dict[str, str | int | bool | None]:
        return build_validity_window(
            self.valid_from,
            self.valid_till,
            valid_from_text=self.valid_from_text,
            valid_till_text=self.valid_till_text,
        )

    def to_record(self) -> dict:
        """Serialize strictly as a non-tender rate_contract reference record."""
        return {
            "key": self.entry_key,
            "kind": PROCUREMENT_TYPE,
            "procurement_type": PROCUREMENT_TYPE,
            "is_open_tender": False,
            "is_purchase_tender": False,
            "source_key": SOURCE,
            "region_key": self.region_key,
            "sr_no": self.sr_no,
            "equipment_name": self.equipment_name,
            "rc_number": self.rc_number,
            "underlying_tender_ref": self.underlying_tender_ref,
            "underlying_tender_code": self.underlying_tender_code,
            "rc_fiscal_year": self.rc_fiscal_year,
            "rc_dispatch_memo": self.rc_dispatch_memo,
            "rc_revision_kind": self.rc_revision_kind,
            "rate_inr_excl_gst": self.rate_inr_excl_gst,
            "rate_inr_numeric": self.rate_inr_numeric,
            "vendor": self.vendor,
            "valid_from": self.valid_from,
            "valid_till": self.valid_till,
            "valid_from_text": self.valid_from_text,
            "valid_till_text": self.valid_till_text,
            "validity_window": self.validity_window,
            "tracked_categories": list(self.tracked_categories),
            "is_tracked_equipment": self.is_tracked_equipment,
            # Rate-contract validity is NOT a bid submission deadline.
            "deadline": None,
            "deadline_verified": False,
            "url": self.source_url,
        }


@dataclass(frozen=True)
class HMSCLCataloguePage:
    page_number: int
    total_pages: int | None
    reported_total: int | None
    next_page_number: int | None
    entries: tuple[RateContractEntry, ...]
    url: str
    byte_length: int
    content_hash: str
    procurement_type: str = PROCUREMENT_TYPE
    is_open_tender: bool = False


@dataclass(frozen=True)
class HMSCLCatalogueSnapshot:
    entries: tuple[RateContractEntry, ...]
    reported_total: int | None
    pages_fetched: int
    total_pages: int | None
    total_bytes: int
    content_hash: str
    procurement_type: str = PROCUREMENT_TYPE
    is_open_tender: bool = False
    scope_limit: str = (
        "HMSCL approved equipment rate-contract catalogue (hmscl.org.in/Page.aspx?slug=equipment-instruments). "
        "Read-only reference records strictly classified as rate_contract (never open purchase tenders). "
        "Open HMSCL tenders must be verified separately on Haryana eProcurement and GeM."
    )

    @property
    def tracked_matches(self) -> tuple[RateContractEntry, ...]:
        return tuple(entry for entry in self.entries if entry.is_tracked_equipment)

    def grouped_by_underlying_tender(self, *, tracked_only: bool = False) -> dict[str, tuple[RateContractEntry, ...]]:
        """Group rate-contract entries by their underlying HMSCL tender code (e.g. ``HMSCL-440-H``)."""
        entries = self.tracked_matches if tracked_only else self.entries
        return group_by_underlying_tender(entries)


def group_by_underlying_tender(
    entries: tuple[RateContractEntry, ...] | list[RateContractEntry],
) -> dict[str, tuple[RateContractEntry, ...]]:
    """Group rate-contract rows sharing the same underlying HMSCL tender code."""
    grouped: dict[str, list[RateContractEntry]] = {}
    for entry in entries:
        key = entry.underlying_tender_code or entry.rc_number
        grouped.setdefault(key, []).append(entry)
    return {key: tuple(items) for key, items in grouped.items()}


def parse_catalogue_page(
    html: str,
    *,
    page_number: int = 1,
    page_url: str | None = None,
    byte_length: int | None = None,
    content_hash: str | None = None,
) -> HMSCLCataloguePage:
    """Parse one HMSCL approved rate-contract catalogue HTML page."""
    if has_captcha(html):
        raise FetchError("CAPTCHA_REQUIRED", "HMSCL explicitly requested a CAPTCHA.")
    tables = HMSCLCatalogueTable(html).tables
    if len(tables) != 1 or not tables[0]:
        raise ValueError("HMSCL rate-contract catalogue table is missing or changed.")
    header = tuple(cell.text for cell in tables[0][0])
    if header != HEADERS:
        raise ValueError(f"HMSCL rate-contract table headers changed: {header!r}")

    count_match = COUNT_RE.search(html)
    reported_total = int(count_match.group(1)) if count_match else None

    page_match = PAGE_OF_RE.search(html)
    observed_page = int(page_match.group(1)) if page_match else page_number
    total_pages = int(page_match.group(2)) if page_match else None
    if observed_page != page_number:
        raise ValueError(f"HMSCL returned page {observed_page}, expected page {page_number}.")

    next_match = NEXT_PAGE_RE.search(html)
    next_page_number = int(next_match.group(2)) if next_match else None

    resolved_url = page_url or catalogue_page_url(page_number)
    entries: list[RateContractEntry] = []
    seen_keys: set[str] = set()
    for row in tables[0][1:]:
        if len(row) != 7:
            raise ValueError("HMSCL returned a rate-contract row with an unexpected column count.")
        sr_text, equipment, rc_number, rate_text, vendor, valid_from_text, valid_till_text = (
            " ".join(cell.text.split()) for cell in row
        )
        if not sr_text.isdigit():
            raise ValueError(f"HMSCL returned a non-numeric Sr No: {sr_text!r}")
        if not equipment or not rc_number:
            raise ValueError("HMSCL returned a rate-contract row missing equipment name or RC number.")
        sr_no = int(sr_text)
        categories = tuple(matches_for(equipment))
        entry_key = stable_hash(SOURCE, rc_number, equipment, vendor, str(sr_no))
        if entry_key in seen_keys:
            continue
        seen_keys.add(entry_key)
        entries.append(
            RateContractEntry(
                sr_no=sr_no,
                equipment_name=equipment,
                rc_number=rc_number,
                rate_inr_excl_gst=rate_text,
                rate_inr_numeric=parse_rate_inr(rate_text),
                vendor=vendor,
                valid_from=parse_hmscl_date(valid_from_text),
                valid_till=parse_hmscl_date(valid_till_text),
                valid_from_text=valid_from_text,
                valid_till_text=valid_till_text,
                tracked_categories=categories,
                entry_key=entry_key,
                source_url=resolved_url,
                region_key="haryana",
                procurement_type=PROCUREMENT_TYPE,
                is_open_tender=False,
            )
        )

    raw_bytes = html.encode("utf-8")
    return HMSCLCataloguePage(
        page_number=page_number,
        total_pages=total_pages,
        reported_total=reported_total,
        next_page_number=next_page_number,
        entries=tuple(entries),
        url=resolved_url,
        byte_length=byte_length if byte_length is not None else len(raw_bytes),
        content_hash=content_hash or sha256(raw_bytes).hexdigest(),
        procurement_type=PROCUREMENT_TYPE,
        is_open_tender=False,
    )


def fetch_hmscl_catalogue_page(
    page_number: int = 1,
    *,
    page_size: int = DEFAULT_PAGE_SIZE,
    verify_robots: bool = True,
) -> HMSCLCataloguePage:
    """Politely fetch and parse one page of the HMSCL approved rate-contract catalogue."""
    url = catalogue_page_url(page_number, page_size)
    if verify_robots:
        check_robots(url, ROBOTS_URL)
    body = public_get(url, content_type="text/html", limit=HTML_LIMIT)
    try:
        html = body.decode("utf-8-sig")
        return parse_catalogue_page(
            html,
            page_number=page_number,
            page_url=url,
            byte_length=len(body),
            content_hash=sha256(body).hexdigest(),
        )
    except FetchError:
        raise
    except (ValueError, UnicodeError) as error:
        if has_captcha(body.decode("utf-8", errors="replace")):
            raise FetchError("CAPTCHA_REQUIRED", "HMSCL explicitly requested a CAPTCHA.") from None
        raise FetchError("PARSE_ERROR", str(error)) from None


def fetch_hmscl_catalogue(
    *,
    page_size: int = DEFAULT_PAGE_SIZE,
    max_pages: int = MAX_CATALOGUE_PAGES,
) -> HMSCLCatalogueSnapshot:
    """Politely retrieve all pages (up to max_pages) of the HMSCL approved rate-contract catalogue."""
    if max_pages < 1:
        raise ValueError("max_pages must be >= 1.")
    check_robots(catalogue_page_url(1, page_size), ROBOTS_URL)

    entries: list[RateContractEntry] = []
    seen_keys: set[str] = set()
    fingerprints: list[str] = []
    total_bytes = 0
    reported_total: int | None = None
    total_pages: int | None = None
    pages_fetched = 0

    current_page = 1
    while current_page <= max_pages:
        page = fetch_hmscl_catalogue_page(current_page, page_size=page_size, verify_robots=False)
        pages_fetched += 1
        total_bytes += page.byte_length
        fingerprints.append(page.content_hash)
        if reported_total is None:
            reported_total = page.reported_total
        if total_pages is None:
            total_pages = page.total_pages
        for entry in page.entries:
            if entry.entry_key not in seen_keys:
                seen_keys.add(entry.entry_key)
                entries.append(entry)
        if page.next_page_number is None or page.next_page_number <= current_page:
            break
        current_page = page.next_page_number

    return HMSCLCatalogueSnapshot(
        entries=tuple(entries),
        reported_total=reported_total,
        pages_fetched=pages_fetched,
        total_pages=total_pages,
        total_bytes=total_bytes,
        content_hash=stable_hash(*fingerprints),
        procurement_type=PROCUREMENT_TYPE,
        is_open_tender=False,
    )


def plan_catalogue_pages(total_pages: int = 3, page_size: int = DEFAULT_PAGE_SIZE) -> tuple[PageSpec, ...]:
    """Bounded page specifications for read-only inspection of the HMSCL rate-contract catalogue."""
    return tuple(
        PageSpec(f"hmscl-rc-page-{num}", num, catalogue_page_url(num, page_size))
        for num in range(1, min(total_pages, MAX_CATALOGUE_PAGES) + 1)
    )
