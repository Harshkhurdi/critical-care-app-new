"""Public institutional tender adapters for HITES, AIMS Mohali, AIMSS Chamiana, and RPGMC Tanda."""

from datetime import datetime
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener
from zoneinfo import ZoneInfo

from .hll import PACKAGE, REGION, gem_reference
from .institutional import InstitutionalListingAdapter, listed_date
from .institutional_candidates import NON_ACQUISITION, SUPPLEMENTAL, equipment_signals
from .listings import ListingAdapter, excluded_institution, matches_for, stable_hash
from .public_http import (
    HTML_LIMIT,
    NoRedirect,
    RESPONSE_TIMEOUT,
    SOCKET_TIMEOUT,
    TLS_CONTEXT,
    USER_AGENT,
    check_robots,
    has_captcha,
    public_get,
    read_body,
)
from .punjab_institutions import ACCESSORY_ONLY, SERVICE_ONLY, SUPPLEMENT, extract_official_reference
from .tables import PublicTable
from .types import FetchedPage, FetchError, PageSpec

IST = ZoneInfo("Asia/Kolkata")

# --- Source Constants ---

HITES_SOURCE = "hites"
HITES_SITE_ORIGIN = "https://hllhites.com"
HITES_API_ORIGIN = "https://api.hllhites.com"
HITES_LISTING_URL = f"{HITES_API_ORIGIN}/hites/service/website/tender"
HITES_FILE_URL = f"{HITES_API_ORIGIN}/hites/service/website/tenderFile"
HITES_MAX_FILE_ENRICHMENTS = 12
HITES_MAX_CURRENT_PAGES = 5
HITES_ARCHIVE_SEARCHES = (
    ("jhajjar", "Jhajjar"),
    ("haryana", "Haryana"),
    ("rewari", "Rewari"),
    ("punjab", "Punjab"),
    ("himachal", "Himachal"),
    ("chandigarh", "Chandigarh"),
    ("rishikesh", "Rishikesh"),
    ("uttarakhand", "Uttarakhand"),
)


def hites_current_page(number: int) -> PageSpec:
    if not 1 <= number <= HITES_MAX_CURRENT_PAGES:
        raise ValueError(f"HITES current-tenders page must be between 1 and {HITES_MAX_CURRENT_PAGES}.")
    key = "current-tenders" if number == 1 else f"current-tenders:{number}"
    return PageSpec(key, number, HITES_LISTING_URL)


HITES_CURRENT_PAGES = tuple(hites_current_page(n) for n in range(1, HITES_MAX_CURRENT_PAGES + 1))
HITES_ARCHIVE_PAGES = tuple(
    PageSpec(f"archive:{slug}", 100 + idx, HITES_LISTING_URL)
    for idx, (slug, _) in enumerate(HITES_ARCHIVE_SEARCHES, 1)
)
HITES_ARCHIVE_TERMS = {f"archive:{slug}": term for slug, term in HITES_ARCHIVE_SEARCHES}

AIMS_MOHALI_SOURCE = "aims-mohali"
AIMS_MOHALI_ORIGIN = "https://aimsmohali.punjab.gov.in"
AIMS_MOHALI_URL = f"{AIMS_MOHALI_ORIGIN}/en/tenders/"
AIMS_MOHALI_HEADERS = ("SNo", "Titles", "Date", "Documents")

AIMSS_SOURCE = "aimss"
AIMSS_ORIGIN = "https://aimsschamiana.edu.in"
AIMSS_URL = f"{AIMSS_ORIGIN}/tender.php"

RPGMC_TANDA_SOURCE = "rpgmc-tanda"
RPGMC_TANDA_ORIGIN = "https://rpgmc.ac.in"
RPGMC_TANDA_URL = f"{RPGMC_TANDA_ORIGIN}/tenders/"
RPGMC_TANDA_HEADERS = ("Date", "Details")

# --- Shared Helpers ---

HITES_NATIONAL_MULTI_SITE = re.compile(
    r"\b(?:pmssy[ -]?aiims|cchb|critical care hospital blocks?|various aiims(?:/gmcs?)?|aiims/gmc'?s)\b",
    re.I,
)
HITES_OUTSIDE_SITE = re.compile(
    r"\b(?:ripans|mizoram|aiims\s+(?:bhopal|raipur|patna|bhubaneswar|jodhpur|mangalagiri|kalyani|"
    r"bibinagar|nagpur|deoghar|guwahati|madurai|rajkot|gorakhpur|raebareli|darbhanga)|"
    r"jipmer|nimhans|neigrihms|rims\s+imphal|esic\s+(?:bihta|hyderabad|chennai|kolkata|bangalore|bengaluru)|"
    r"kerala|tamil nadu|karnataka|maharashtra|gujarat|rajasthan|odisha|west bengal|assam|bihar|jharkhand|"
    r"madhya pradesh|chhattisgarh|telangana|andhra pradesh|goa|tripura|manipur|meghalaya|nagaland|sikkim)\b",
    re.I,
)
EXTRA_NON_ACQUISITION = re.compile(
    r"\b(?:condemned|unserviceable|scrap|auction|hiring of vehicles?|contractual positions?|"
    r"cultural nights?|barber|saloon|canteen|parking|tuck[ -]?shop|stationary|stationery|"
    r"housekeeping|carriage/transportation|labour services|shifting labs|anti[ -]?plagiarism|"
    r"attendance system|annual procurement plan)\b",
    re.I,
)
DJANGO_MONTHS = {
    "jan": "Jan", "january": "Jan",
    "feb": "Feb", "february": "Feb",
    "mar": "Mar", "march": "Mar",
    "apr": "Apr", "april": "Apr",
    "may": "May",
    "jun": "Jun", "june": "Jun",
    "jul": "Jul", "july": "Jul",
    "aug": "Aug", "august": "Aug",
    "sep": "Sep", "sept": "Sep", "september": "Sep",
    "oct": "Oct", "october": "Oct",
    "nov": "Nov", "november": "Nov",
    "dec": "Dec", "december": "Dec",
}


def _safe_path_text(text: str) -> bool:
    return all(ch == "\xa0" or ch.isprintable() for ch in text)


def parse_django_date(value: str | None) -> str | None:
    """Parse Django AP-style dates such as 'Dec. 2, 2026', 'Sept. 17, 2024', 'June 12, 2026'."""
    if not value:
        return None
    cleaned = " ".join(value.replace(".", "").split())
    match = re.fullmatch(r"([A-Za-z]+)\s+(\d{1,2}),\s*(20\d{2})", cleaned)
    if not match:
        return None
    month = DJANGO_MONTHS.get(match.group(1).lower())
    if not month:
        return None
    return listed_date(f"{month} {int(match.group(2)):02d}, {match.group(3)}", "%b %d, %Y")


def parse_epoch_ms_ist(value) -> str | None:
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    try:
        dt = datetime.fromtimestamp(value / 1000.0, tz=IST)
    except (OverflowError, OSError, ValueError):
        return None
    if not 2010 <= dt.year <= 2100:
        return None
    return dt.date().isoformat()


def _hites_file_url(file_path: str | None) -> tuple[str, str] | None:
    if not file_path or not isinstance(file_path, str):
        return None
    raw = file_path.strip().lstrip("/")
    if not raw or not _safe_path_text(raw):
        return None
    if any(bad in raw for bad in ("\\", "\x00", "?", "#")) or ".." in raw.split("/"):
        return None
    if not re.fullmatch(r"data/HITES/[^\\?#]{1,300}\.(?:pdf|xlsx?|docx?)", raw, re.I):
        return None
    encoded = quote(unquote(raw), safe="/+&()_-.")
    ext = raw.rsplit(".", 1)[1].lower()
    return f"{HITES_API_ORIGIN}/{encoded}", ext


def _hites_json_get(url: str, extra_headers: dict[str, str]) -> bytes:
    """Bounded GET for HITES public JSON API endpoints (no redirects, TLS verified)."""
    from time import monotonic
    from urllib.error import HTTPError, URLError
    from http.client import HTTPException
    import ssl

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Accept-Encoding": "identity",
        **extra_headers,
    }
    request = Request(url, headers=headers)
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=TLS_CONTEXT), NoRedirect())
    deadline = monotonic() + RESPONSE_TIMEOUT
    try:
        with opener.open(request, timeout=SOCKET_TIMEOUT) as response:
            if response.status != 200 or response.headers.get_content_type() != "application/json":
                raise FetchError("UNEXPECTED_RESPONSE", "HITES returned an unexpected response type.")
            return read_body(response, HTML_LIMIT, deadline)
    except HTTPError as response:
        with response:
            status = response.code
            if status in {401, 403, 407, 451}:
                raise FetchError("ACCESS_DENIED", "HITES denied automated access.", http_status=status) from None
            if 300 <= status < 400:
                raise FetchError("REDIRECT_DISALLOWED", "HITES moved the verified API endpoint.", http_status=status) from None
            raise FetchError("HTTP_ERROR", "HITES returned an HTTP error.", http_status=status) from None
    except (URLError, OSError, HTTPException) as error:
        if isinstance(error, ssl.SSLCertVerificationError) or isinstance(
            getattr(error, "reason", None), ssl.SSLCertVerificationError
        ):
            raise FetchError("TLS_VERIFICATION_FAILED", "HITES TLS certificate could not be verified.") from None
        if isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError):
            raise FetchError("TIMEOUT", "HITES response exceeded the time limit.") from None
        raise FetchError("NETWORK_ERROR", "HITES connection failed.") from None


# ==============================================================================
# 1. HITES (HLL Infra Tech Services Ltd.) — Public JSON Tender API
# ==============================================================================

def _hites_target_relevant(title: str, reference: str) -> bool:
    combined = f"{title} {reference}"
    if REGION.search(combined):
        return True
    if HITES_OUTSIDE_SITE.search(combined):
        return False
    return bool(HITES_NATIONAL_MULTI_SITE.search(combined))


def classify_hites_attachment(label: str, file_path: str | None = None) -> str:
    """Classify a HITES tenderFile attachment into its non-tender supporting document role."""
    text = " ".join((label or "").split())
    lower_path = (file_path or "").strip().lower()
    is_zip = lower_path.endswith(".zip")
    if re.search(r"\bpre[- ]?bid\b", text, re.I):
        return "pre_bid_zip_package" if is_zip else "pre_bid_response"
    if re.search(r"\bcorrigendum\b", text, re.I):
        return "corrigendum_zip_package" if is_zip else "corrigendum"
    if re.search(r"\bamendment\b", text, re.I):
        return "amendment_zip_package" if is_zip else "amendment"
    if re.search(r"\btender\s+list\b", text, re.I):
        return "master_lot_index"
    if is_zip:
        return "multi_bid_zip_package"
    if re.search(r"\b(?:bid\s+document|tender|nib|nit)\b", text, re.I):
        return "bid_document"
    return "supporting_document"


def hites_pagination_followups(payload: dict, page: PageSpec) -> tuple[PageSpec, ...]:
    """Return bounded next-page follow-up only when HITES explicitly reports further pages.

    Observed live API behavior ignores ``currentPage`` and returns all active tenders on page 1
    without pagination counters. If HITES later introduces ``totalPages`` / ``totalCount``
    pagination metadata, follow-ups stay capped at ``HITES_MAX_CURRENT_PAGES``.
    """
    if page.key in HITES_ARCHIVE_TERMS or not 1 <= page.number < HITES_MAX_CURRENT_PAGES:
        return ()
    total_pages = payload.get("totalPages") or payload.get("totalPage")
    if isinstance(total_pages, int) and total_pages > page.number:
        return (hites_current_page(page.number + 1),)
    total_count = payload.get("totalCount") or payload.get("totalRecords")
    objects = payload.get("object")
    if isinstance(total_count, int) and isinstance(objects, list) and objects:
        if total_count > page.number * len(objects):
            return (hites_current_page(page.number + 1),)
    return ()


def hites_is_repeated_page(previous_ids: set[str], notices: list[dict]) -> bool:
    """Detect repeated-page responses when HITES ignores ``currentPage`` server-side."""
    current_ids = {str(n.get("listing_notice_id") or "") for n in notices if n.get("listing_notice_id")}
    return bool(current_ids) and current_ids.issubset(previous_ids)


def parse_hites_tenders(
    payload: dict,
    page: PageSpec,
    *,
    allow_empty: bool = False,
    is_archive: bool = False,
) -> list[dict]:
    if not isinstance(payload, dict) or payload.get("status") is not True or not isinstance(payload.get("object"), list):
        raise ValueError("HITES tender API returned an unexpected payload.")
    notices = []
    seen_ids = set()
    for item in payload["object"]:
        if not isinstance(item, dict):
            raise ValueError("HITES tender API returned a malformed row.")
        tender_id = str(item.get("id") or "").strip()
        title = " ".join(str(item.get("name") or "").split())
        raw_ref = " ".join(str(item.get("tenderNo") or "").split())
        if not tender_id or not title or tender_id in seen_ids:
            continue
        seen_ids.add(tender_id)
        if excluded_institution(f"{raw_ref} {title}"):
            continue
        supplemental = bool(SUPPLEMENTAL.search(title) or SUPPLEMENT.search(title))
        non_acq = bool(NON_ACQUISITION.search(title) or SERVICE_ONLY.search(title) or EXTRA_NON_ACQUISITION.search(title))
        relevant_geo = _hites_target_relevant(title, raw_ref)
        canonical_ref = extract_official_reference(f"{raw_ref} {title}") or gem_reference(raw_ref)
        classification_title = ACCESSORY_ONLY.sub("", title)
        usable = not supplemental and not non_acq and relevant_geo
        signals = equipment_signals(classification_title, usable)
        if usable and PACKAGE.search(title) and re.search(r"\bequipments?\b", title, re.I) and not signals["categories"]:
            signals["potential_medical"] = True
        division = None
        if isinstance(item.get("masterDivisionDTO"), dict):
            division = " ".join(str(item["masterDivisionDTO"].get("name") or "").split()) or None
        start_date = parse_epoch_ms_ist(item.get("tenderDate"))
        end_date = parse_epoch_ms_ist(item.get("closingDate"))
        if start_date and end_date and end_date < start_date:
            end_date = None
        corrigendum_date = parse_epoch_ms_ist(item.get("corrigendumDate"))
        default_url = f"{HITES_SITE_ORIGIN}/tenders/archieveTender" if is_archive else f"{HITES_SITE_ORIGIN}/tenders/tender"
        notice = {
            "key": stable_hash(HITES_SOURCE, tender_id),
            "kind": "supplemental" if supplemental else "tender",
            "reference": canonical_ref or raw_ref or None,
            "institution_reference": raw_ref or None,
            "listing_notice_id": tender_id,
            "listing_title": title,
            "listing_division": division,
            "url": default_url,
            "linked_notices": [],
            "unreviewed_related_count": 0,
            "listed_start_date": start_date,
            "listed_end_date": end_date,
            "listed_end_date_text": end_date,
            **signals,
        }
        if is_archive:
            notice["listing_archive"] = True
            notice["archive_wrapper_closing_unverified"] = True
        if corrigendum_date:
            notice["listed_corrigendum_date"] = corrigendum_date
        notices.append(notice)
    if not notices and not allow_empty:
        raise ValueError("HITES tender API returned zero tender entries.")
    return notices


def enrich_hites_files(notice: dict, payload: dict) -> None:
    if not isinstance(payload, dict) or payload.get("status") is not True or not isinstance(payload.get("object"), list):
        raise ValueError("HITES tenderFile API returned an unexpected payload.")
    docs: list[dict[str, str]] = []
    seen: set[str] = set()
    unknown = 0
    for entry in payload["object"]:
        if not isinstance(entry, dict):
            continue
        label = " ".join(str(entry.get("fileName") or "Listed document").split())
        raw_url = entry.get("fileUrl")
        route = _hites_file_url(raw_url)
        if route is None:
            unknown += 1
            continue
        url, ext = route
        if url in seen:
            continue
        seen.add(url)
        docs.append({"label": label, "url": url, "ext": ext, "role": classify_hites_attachment(label, raw_url)})
    primary = next(
        (d for d in docs if d["ext"] == "pdf" and not (SUPPLEMENTAL.search(d["label"]) or SUPPLEMENT.search(d["label"]))),
        None,
    ) or next((d for d in docs if d["ext"] == "pdf"), None)
    if primary:
        notice["url"] = primary["url"]
        notice["primary_document_role"] = primary["role"]
    notice["linked_notices"] = [
        {"label": d["label"], "url": d["url"], "role": d["role"]}
        for d in docs
        if d is not primary
    ]
    notice["unreviewed_related_count"] = unknown


class HITESAdapter(ListingAdapter):
    def __init__(self):
        super().__init__(
            HITES_SOURCE,
            HITES_CURRENT_PAGES + HITES_ARCHIVE_PAGES,
            lambda *_: [],
            "hites-public-api-v1",
            "HITES public tender API (api.hllhites.com/hites/service/website/tender + tenderFile). "
            "Covers current active HITES tenders (with bounded pagination follow-ups up to 5 pages if enabled) "
            "plus bounded target-region archive searches via plan_archive(), enriching up to 12 target-region or "
            "national multi-site equipment notices with official PDF links. Archive wrapper dates, NOA award lists, "
            "and consignee-level delivery verification in GeM/CPPP require separate checks.",
        )

    def plan(self) -> list[PageSpec]:
        return [HITES_CURRENT_PAGES[0]]

    def plan_archive(self) -> list[PageSpec]:
        return list(HITES_ARCHIVE_PAGES)

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified HITES listing.")
        is_archive = page.key in HITES_ARCHIVE_TERMS
        search_term = HITES_ARCHIVE_TERMS.get(page.key, "")
        site_path = "/tenders/archieveTender" if is_archive else "/tenders/tender"
        check_robots(f"{HITES_SITE_ORIGIN}{site_path}", f"{HITES_SITE_ORIGIN}/robots.txt")
        check_robots(HITES_LISTING_URL, f"{HITES_API_ORIGIN}/robots.txt")
        raw = _hites_json_get(
            HITES_LISTING_URL,
            {
                "type": "Tender",
                "isArchive": "1" if is_archive else "0",
                "currentPage": "1" if is_archive else str(page.number),
                "search": search_term,
            },
        )
        try:
            payload = json.loads(raw.decode("utf-8-sig"))
            notices = parse_hites_tenders(payload, page, allow_empty=is_archive, is_archive=is_archive)
        except (ValueError, UnicodeError):
            raise FetchError("PARSE_ERROR", "HITES public tender API no longer matches the expected schema.") from None

        followups = () if is_archive else hites_pagination_followups(payload, page)
        fingerprints = [sha256(raw).hexdigest()]
        total_bytes = len(raw)
        enriched = 0
        enrich_candidates = (
            sorted(
                notices,
                key=lambda n: (n.get("listed_end_date") or "", n.get("listed_start_date") or ""),
                reverse=True,
            )
            if is_archive
            else notices
        )
        for notice in enrich_candidates:
            if not (notice["categories"] or notice.get("potential_medical")):
                continue
            if enriched >= HITES_MAX_FILE_ENRICHMENTS:
                break
            enriched += 1
            file_raw = _hites_json_get(HITES_FILE_URL, {"tenderId": notice["listing_notice_id"]})
            try:
                enrich_hites_files(notice, json.loads(file_raw.decode("utf-8-sig")))
            except (ValueError, UnicodeError):
                raise FetchError("PARSE_ERROR", "HITES tenderFile API no longer matches the expected schema.") from None
            fingerprints.append(sha256(file_raw).hexdigest())
            total_bytes += len(file_raw)

        if is_archive:
            scope = f"{self.scope} Observed {len(notices)} archived tenders for search '{search_term}' ({enriched} enriched with files)."
        else:
            scope = f"{self.scope} Observed {len(notices)} live active tenders ({enriched} enriched with files)."
        return FetchedPage(notices, total_bytes, stable_hash(*fingerprints), page, followups, scope_limit=scope)


# ==============================================================================
# 2. AIMS Mohali (Dr. B.R. Ambedkar State Institute of Medical Sciences)
# ==============================================================================

class AIMSMohaliTable(PublicTable):
    def __init__(self):
        super().__init__("aims-mohali-tenders")

    def handle_starttag(self, tag, attrs):
        if tag == "table" and not self.depth:
            classes = set((dict(attrs).get("class") or "").split())
            if {"table", "table-bordered"} <= classes:
                attrs = [*attrs, ("id", self.table_id)]
        super().handle_starttag(tag, attrs)


def aims_mohali_document(page_url: str, href: str) -> str | None:
    try:
        parsed = urlsplit(urljoin(page_url, href))
    except ValueError:
        return None
    path = unquote(parsed.path, errors="replace")
    if (
        parsed.scheme != "https"
        or parsed.netloc != "aimsmohali.punjab.gov.in"
        or parsed.query
        or parsed.fragment
        or not _safe_path_text(path)
        or any(bad in path for bad in ("\\", "%", "#", "?", "\ufffd"))
        or ".." in path.split("/")
        or not re.fullmatch(r"/media/documents/[^/]{1,240}\.pdf", path, re.I)
    ):
        return None
    return urlunsplit(("https", parsed.netloc, quote(path, safe="/"), "", ""))


def parse_aims_mohali(html: str, page: PageSpec) -> list[dict]:
    table = AIMSMohaliTable()
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(cell.text for cell in table.rows[0]) != AIMS_MOHALI_HEADERS:
        raise ValueError("The AIMS Mohali tender table is missing or its headers changed.")
    if len(table.rows) == 1:
        raise ValueError("No tender rows were found on the AIMS Mohali listing.")

    notices = []
    seen = set()
    for row in table.rows[1:]:
        if len(row) != len(AIMS_MOHALI_HEADERS) or not row[0].text.isdecimal() or not row[1].text:
            raise ValueError("An AIMS Mohali tender row has an unexpected layout.")
        title = row[1].text
        if excluded_institution(title):
            continue
        docs = []
        unknown = 0
        for href in dict.fromkeys(row[3].links):
            url = aims_mohali_document(page.url, href)
            if url:
                docs.append(url)
            else:
                unknown += 1
        primary = docs[0] if docs else None
        pub_date = parse_django_date(row[2].text)
        key = stable_hash(AIMS_MOHALI_SOURCE, primary or f"{row[0].text}:{row[2].text}:{title}")
        if key in seen:
            continue
        seen.add(key)
        supplemental = bool(SUPPLEMENTAL.search(title) or SUPPLEMENT.search(title))
        usable = bool(primary) and not supplemental and not (
            NON_ACQUISITION.search(title) or SERVICE_ONLY.search(title) or EXTRA_NON_ACQUISITION.search(title)
        )
        classification_title = ACCESSORY_ONLY.sub("", title)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": extract_official_reference(title),
            "listing_title": title,
            "url": primary or page.url,
            "linked_notices": [{"label": "Additional listed document", "url": u} for u in docs[1:]],
            "unreviewed_related_count": unknown,
            "listed_start_date": pub_date,
            "listed_publication_text": row[2].text or None,
            **equipment_signals(classification_title, usable),
        })
    return notices


# ==============================================================================
# 3. AIMSS Chamiana (Atal Institute of Medical Super Specialities, Shimla)
# ==============================================================================

class AIMSSCards(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_container = False
        self.container_depth = 0
        self.in_card = False
        self.card_depth = 0
        self.in_title = False
        self.in_desc = False
        self.title_parts: list[str] = []
        self.desc_parts: list[str] = []
        self.links: list[str] = []
        self.cards: list[tuple[str, str, list[str]]] = []

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        classes = set((d.get("class") or "").split())
        if tag == "div":
            if not self.in_container and "tender-container" in classes:
                self.in_container = True
                self.container_depth = 1
                return
            if self.in_container:
                self.container_depth += 1
                if not self.in_card and "tender-card" in classes:
                    self.in_card = True
                    self.card_depth = 1
                    self.title_parts = []
                    self.desc_parts = []
                    self.links = []
                    return
                if self.in_card:
                    self.card_depth += 1
        if not self.in_card:
            return
        if tag == "h2" and "tender-card-title" in classes:
            self.in_title = True
        elif tag == "p":
            self.in_desc = True
        elif tag == "a" and d.get("href"):
            self.links.append(d["href"])

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)
        elif self.in_desc:
            self.desc_parts.append(data)

    def handle_endtag(self, tag):
        if tag == "h2":
            self.in_title = False
        elif tag == "p":
            self.in_desc = False
        elif tag == "div" and self.in_container:
            if self.in_card:
                self.card_depth -= 1
                if self.card_depth == 0:
                    title = " ".join("".join(self.title_parts).split())
                    desc = " ".join("".join(self.desc_parts).split())
                    self.cards.append((title, desc, list(dict.fromkeys(self.links))))
                    self.in_card = False
            self.container_depth -= 1
            if self.container_depth == 0:
                self.in_container = False


def aimss_document(page_url: str, href: str) -> str | None:
    try:
        parsed = urlsplit(urljoin(page_url, href))
    except ValueError:
        return None
    path = unquote(parsed.path, errors="replace")
    if (
        parsed.scheme != "https"
        or parsed.netloc != "aimsschamiana.edu.in"
        or parsed.query
        or parsed.fragment
        or not _safe_path_text(path)
        or any(bad in path for bad in ("\\", "%", "#", "?", "\ufffd"))
        or ".." in path.split("/")
        or not re.fullmatch(r"/(?:tender|order)/[^/]{1,240}\.pdf", path, re.I)
    ):
        return None
    return urlunsplit(("https", parsed.netloc, quote(path, safe="/"), "", ""))


def parse_aimss(html: str, page: PageSpec) -> list[dict]:
    parser = AIMSSCards()
    parser.feed(html)
    parser.close()
    if not parser.cards:
        raise ValueError("No tender cards were found on the AIMSS Chamiana tender page.")
    notices = []
    seen = set()
    for title, desc, links in parser.cards:
        if not title:
            raise ValueError("An AIMSS Chamiana tender card is missing its title.")
        if excluded_institution(f"{title} {desc}"):
            continue
        docs = []
        unknown = 0
        for href in links:
            url = aimss_document(page.url, href)
            if url:
                docs.append(url)
            else:
                unknown += 1
        primary = docs[0] if docs else None
        key = stable_hash(AIMSS_SOURCE, primary or title)
        if key in seen:
            continue
        seen.add(key)
        supplemental = bool(SUPPLEMENTAL.search(title) or SUPPLEMENT.search(title))
        usable = bool(primary) and not supplemental and not (
            NON_ACQUISITION.search(title) or SERVICE_ONLY.search(title) or EXTRA_NON_ACQUISITION.search(title)
        )
        classification_title = ACCESSORY_ONLY.sub("", title)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": extract_official_reference(f"{title} {desc}"),
            "listing_title": title,
            "url": primary or page.url,
            "linked_notices": [{"label": "Additional listed document", "url": u} for u in docs[1:]],
            "unreviewed_related_count": unknown,
            **equipment_signals(classification_title, usable),
        })
    return notices


# ==============================================================================
# 4. Dr. RPGMC Tanda (Kangra, Himachal Pradesh)
# ==============================================================================

class RPGMCTandaTable(PublicTable):
    def __init__(self):
        super().__init__("rpgmc-tanda-tenders")

    def handle_starttag(self, tag, attrs):
        if tag == "table" and not self.depth and not self.closed:
            attrs = [*attrs, ("id", self.table_id)]
        super().handle_starttag(tag, attrs)


def rpgmc_tanda_document(page_url: str, href: str) -> tuple[str, str] | None:
    try:
        parsed = urlsplit(urljoin(page_url, href))
    except ValueError:
        return None
    path = unquote(parsed.path, errors="replace")
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.netloc not in {"rpgmc.ac.in", "www.rpgmc.ac.in"}
        or parsed.query
        or parsed.fragment
        or not _safe_path_text(path)
        or any(bad in path for bad in ("\\", "%", "#", "?", "\ufffd"))
        or ".." in path.split("/")
    ):
        return None
    match = re.fullmatch(r"/wp-content/uploads/20\d{2}/(?:0[1-9]|1[0-2])/[^/]{1,240}\.(pdf|docx?|jpe?g)", path, re.I)
    if not match:
        return None
    return urlunsplit(("https", "rpgmc.ac.in", quote(path, safe="/"), "", "")), match.group(1).lower()


def parse_rpgmc_tanda(html: str, page: PageSpec) -> list[dict]:
    table = RPGMCTandaTable()
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(cell.text for cell in table.rows[0]) != RPGMC_TANDA_HEADERS:
        raise ValueError("The RPGMC Tanda tender table is missing or its headers changed.")
    if len(table.rows) == 1:
        raise ValueError("No tender rows were found on the RPGMC Tanda listing.")

    notices = []
    seen = set()
    for row in table.rows[1:]:
        if len(row) != len(RPGMC_TANDA_HEADERS) or not row[1].text:
            raise ValueError("An RPGMC Tanda tender row has an unexpected layout.")
        date_text, title = row[0].text, row[1].text
        if excluded_institution(title):
            continue
        docs: list[tuple[str, str]] = []
        unknown = 0
        for href in dict.fromkeys(row[1].links):
            route = rpgmc_tanda_document(page.url, href)
            if route:
                docs.append(route)
            else:
                unknown += 1
        primary = next((u for u, ext in docs if ext == "pdf"), docs[0][0] if docs else None)
        primary_is_pdf = any(u == primary and ext == "pdf" for u, ext in docs)
        pub_date = listed_date(date_text, "%d.%m.%Y") or listed_date(date_text, "%d-%m-%Y")
        key = stable_hash(RPGMC_TANDA_SOURCE, primary or f"{date_text}:{title}")
        if key in seen:
            continue
        seen.add(key)
        supplemental = bool(SUPPLEMENTAL.search(title) or SUPPLEMENT.search(title))
        usable = primary_is_pdf and not supplemental and not (
            NON_ACQUISITION.search(title) or SERVICE_ONLY.search(title) or EXTRA_NON_ACQUISITION.search(title)
        )
        classification_title = ACCESSORY_ONLY.sub("", title)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": extract_official_reference(title),
            "listing_title": title,
            "url": primary or page.url,
            "linked_notices": [{"label": "Additional listed document", "url": u} for u, _ in docs if u != primary],
            "unreviewed_related_count": unknown,
            "listed_start_date": pub_date,
            "listed_publication_text": date_text or None,
            **equipment_signals(classification_title, usable),
        })
    return notices


# ==============================================================================
# Exported Adapter Instances
# ==============================================================================

HITES_ADAPTER = HITESAdapter()
AIMS_MOHALI_ADAPTER = InstitutionalListingAdapter(
    AIMS_MOHALI_SOURCE,
    (PageSpec("tenders", 1, AIMS_MOHALI_URL),),
    parse_aims_mohali,
    "aims-mohali-tenders-v1",
    "AIMS Mohali's public institutional tenders table (/en/tenders/) and first-party PDF notices. "
    "Listed dates are publication dates, not verified closing deadlines. Punjab eProcurement (DMER -> AIMS Mohali) "
    "and GeM separately publish institute bids.",
)
AIMSS_ADAPTER = InstitutionalListingAdapter(
    AIMSS_SOURCE,
    (PageSpec("tenders", 1, AIMSS_URL),),
    parse_aimss,
    "aimss-chamiana-tenders-v1",
    "AIMSS Chamiana's public institutional tender cards (tender.php) and first-party PDF notices. "
    "Cards omit visible closing deadlines; Himachal Pradesh eTenders (DMER -> AIMSS) and GeM separately publish bids.",
)
RPGMC_TANDA_ADAPTER = InstitutionalListingAdapter(
    RPGMC_TANDA_SOURCE,
    (PageSpec("tenders", 1, RPGMC_TANDA_URL),),
    parse_rpgmc_tanda,
    "rpgmc-tanda-tenders-v1",
    "Dr. RPGMC Tanda's public institutional tenders table (/tenders/) and first-party PDF attachments. "
    "Listed dates are publication dates; Himachal Pradesh eTenders (DMER -> DRPGMC Tanda) and GeM separately publish bids.",
)

REGIONAL_ADAPTERS = {
    HITES_ADAPTER.source: HITES_ADAPTER,
    AIMS_MOHALI_ADAPTER.source: AIMS_MOHALI_ADAPTER,
    AIMSS_ADAPTER.source: AIMSS_ADAPTER,
    RPGMC_TANDA_ADAPTER.source: RPGMC_TANDA_ADAPTER,
}
