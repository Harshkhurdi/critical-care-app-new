"""HLL's public tender register and first-party bid documents for regional equipment packages."""

from dataclasses import replace
from datetime import datetime
from hashlib import sha256
import re
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from .institutional import InstitutionalListingAdapter
from .institutional_candidates import NON_ACQUISITION, SUPPLEMENTAL, equipment_signals
from .listings import excluded_institution, matches_for, stable_hash
from .public_http import HTML_LIMIT, check_robots, has_captcha, public_get
from .tables import PublicTable
from .types import FetchedPage, FetchError, PageSpec

HOST = "https://www.lifecarehll.com"
LISTING = HOST + "/tender"
MAX_DEEP_PAGES = 12


def page_spec(number: int) -> PageSpec:
    return PageSpec(f"tenders-{number}", number, LISTING if number == 1 else f"{LISTING}/index/p/{number}")


PAGES = tuple(page_spec(n) for n in range(1, 7))
EXTRA_PAGES = tuple(page_spec(n) for n in range(7, MAX_DEEP_PAGES + 1))
NEXT_PAGE_LINK = re.compile(r"/tender/index/p/([1-9][0-9]*)\b")
IST = ZoneInfo("Asia/Kolkata")
HEADERS = ("Sl. No", "Title", "Ref. No.", "Department/ Category")
REFERENCE = re.compile(r"\bGEM[ /]+(20\d\d)\s*/\s*([BR])\s*/[ /]*(\d{4,18})\b", re.I)
REGION = re.compile(
    r"\b(?:himachal(?:l)? pradesh|uttarakhand|punjab|chandigarh|haryana|jammu|kashmir|"
    r"shimla|bilaspur|mandi|nerchowk|tanda|chamba|hamirpur|nahan|kullu|una|nurpur|sunder nagar|solan|kangra|sirmaur|kinnaur|lahaul|spiti|"
    r"dehradun|haldwani|rishikesh|kichha|almora|kotdwar|rudrapur|nainital|haridwar|pithoragarh|pauri|tehri|chamoli|rudraprayag|uttarkashi|bageshwar|champawat|udham singh nagar|"
    r"srinagar|kathua|rajouri|anantnag|baramulla|doda|udhampur|samba|vijaypur|kupwara|pulwama|shopian|budgam|ganderbal|bandipora|kulgam|kishtwar|ramban|reasi|poonch|"
    r"rohtak|jhajjar|karnal|hisar|nuh|mewat|narnaul|sonepat|sonipat|ambala|panipat|gurugram|faridabad|panchkula|kurukshetra|yamunanagar|kaithal|bhiwani|sirsa|rewari|palwal|fatehabad|jind|"
    r"patiala|amritsar|faridkot|sangrur|bathinda|mohali|sas nagar|mullanpur|ludhiana|jalandhar|pathankot|hoshiarpur|gurdaspur|rupnagar|ropar|ferozepur|fazilka|muktsar|moga|mansa|barnala|kapurthala|tarn taran|nangal|baddi|chamiana|agroha|"
    r"pgimer|igmc|gmch|gmsh|skims|jkmscl|hpmscl|hmscl|phsc|bfuhs|hnbumu|slbsgmch|rpgmc|kcgmc|shkm|pgims|uhsr|aimss|pilbs|bbmb|mamc|gdmc|vcsg|gmchld)\b",
    re.I,
)
PACKAGE = re.compile(
    r"\b(?:critical care blocks?|life[ -]?support equipments?|(?:ot|operat(?:ion|ing) theat(?:re|er)) equipments?|"
    r"(?:icu|intensive care|critical care|medical|hospital|emergency|radiology) equipments?)\b", re.I,
)
AMENDMENT = re.compile(r"\bamendment(?:s)?\b", re.I)
TOKEN = r"[0-9a-f]{32}[A-Za-z0-9_-]{1,32}"


def parse_hll_datetime(value: str | None) -> tuple[str | None, str | None]:
    if not value:
        return None, None
    text = " ".join(value.split())
    for fmt in ("%d-%m-%Y %I:%M %p", "%d-%m-%Y %H:%M"):
        try:
            dt = datetime.strptime(text, fmt).replace(tzinfo=IST)
            return dt.date().isoformat(), dt.isoformat()
        except ValueError:
            continue
    for fmt in ("%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat(), None
        except ValueError:
            continue
    return None, None


def first_party_url(url, path):
    return bool(re.fullmatch(re.escape(HOST + path) + TOKEN, url))


def gem_reference(value):
    found = {(year, letter.upper(), number) for year, letter, number in REFERENCE.findall(value)}
    if len(found) == 1:
        return "GEM/{}/{}/{}".format(*found.pop())
    return None


class HLLTables(PublicTable):
    def __init__(self, html):
        super().__init__("hll-table")
        self.tables = []
        self.feed(html)
        self.close()
        if self.depth:
            raise ValueError("HLL returned a truncated table.")

    def handle_starttag(self, tag, attrs):
        if tag == "table" and not self.depth and "table_general" in (dict(attrs).get("class") or "").split():
            attrs = [*attrs, ("id", self.table_id)]
        super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        was_table = tag == "table" and self.depth == 1
        super().handle_endtag(tag)
        if was_table:
            self.tables.append(self.rows)
            self.rows = []
            self.closed = False


def parse_listing(html, page):
    tables = HLLTables(html).tables
    if (len(tables) != 1 or not 2 <= len(tables[0]) <= 16
            or tuple(cell.text for cell in tables[0][0]) != HEADERS):
        raise ValueError("The HLL public tender listing changed.")
    notices = []
    used = set()
    for number, row in enumerate(tables[0][1:], start=(page.number - 1) * 15 + 1):
        if len(row) != 4 or row[0].text != str(number) or len(row[1].links) != 1:
            raise ValueError("HLL returned an unexpected tender row or a different page.")
        title, reference, category = (cell.text for cell in row[1:])
        url = urljoin(page.url, row[1].links[0])
        if not title or not first_party_url(url, "/tender/view/reference/") or url in used:
            raise ValueError("HLL returned an unexpected or duplicate detail link.")
        used.add(url)
        if excluded_institution(title):
            continue
        supplemental = bool(SUPPLEMENTAL.search(title) or AMENDMENT.search(title))
        candidate = bool(REGION.search(title) and not NON_ACQUISITION.search(title) and not supplemental)
        signals = equipment_signals(title, candidate)
        if candidate and PACKAGE.search(title) and re.search(r"\bequipments?\b", title, re.I) and not signals["categories"]:
            signals["potential_medical"] = True
        notices.append({
            "key": stable_hash("hll", url), "kind": "supplemental" if supplemental else "tender",
            "reference": gem_reference(reference) or reference or None, "institution_reference": reference,
            "listing_category": category, "listing_title": title, "notice_url": url, "url": url,
            **signals,
        })
    return notices


def enrich_notice(notice, html):
    sections = {}
    for rows in HLLTables(html).tables:
        if not rows or len(rows[0]) != 1:
            raise ValueError("HLL changed its notice detail tables.")
        label = rows[0][0].text.rstrip(":")
        if label in sections:
            raise ValueError("HLL duplicated a detail section.")
        sections[label] = rows[1:]
    if not {"Basic Details", "Dates", "Documents"} <= sections.keys():
        raise ValueError("HLL omitted an expected detail section.")
    basic = {r[0].text.rstrip(":"): r[1].text for r in sections["Basic Details"] if len(r) == 2}
    if (basic.get("Tender Title") != notice["listing_title"]
            or basic.get("Tender Reference Number") != notice["institution_reference"]
            or not re.fullmatch(r"[0-9]{1,12}", basic.get("Tender ID", ""))):
        raise ValueError("HLL's listing and detail identities disagree.")
    dates = {r[0].text: r[1].text for r in sections["Dates"] if len(r) == 2}
    links = []
    unknown = 0
    for row in sections["Documents"]:
        if len(row) != 3 or not row[2].links:
            raise ValueError("An HLL document row changed.")
        for raw_url in row[2].links:
            url = urljoin(notice["notice_url"], raw_url)
            if first_party_url(url, "/file/download/reference/"):
                links.append({"label": row[0].text, "url": url})
            else:
                unknown += 1
    primary = next((doc for doc in links if doc["label"].casefold() == "tender details"), None)
    if primary:
        notice["url"] = primary["url"]
    end_date, closing_iso = parse_hll_datetime(dates.get("Bid Submission Closing Date"))
    start_date, _ = parse_hll_datetime(dates.get("ePublished Date"))
    _, opening_iso = parse_hll_datetime(dates.get("Bid Opening Date"))
    notice.update(listing_notice_id=basic["Tender ID"], listing_location=basic.get("Location"),
                  listed_start_date=start_date,
                  listed_end_date=end_date,
                  listed_closing=closing_iso,
                  listed_opening=opening_iso,
                  listed_publication_text=dates.get("ePublished Date"),
                  listed_end_date_text=dates.get("Bid Submission Closing Date"),
                  listed_opening_date_text=dates.get("Bid Opening Date"),
                  linked_notices=[doc for doc in links if doc != primary], unreviewed_related_count=unknown)


def should_enrich(notice: dict) -> bool:
    if notice["categories"] or notice.get("potential_medical"):
        return True
    if notice.get("kind") != "supplemental":
        return False
    title = notice.get("listing_title") or ""
    if not REGION.search(title) or NON_ACQUISITION.search(title):
        return False
    return bool(matches_for(title) or (PACKAGE.search(title) and re.search(r"\bequipments?\b", title, re.I)))


def observed_total_pages(html: str, page: PageSpec) -> int | None:
    linked = [int(num) for num in NEXT_PAGE_LINK.findall(html)]
    return max([page.number, *linked]) if linked else None


def followup_pages(html: str, page: PageSpec) -> tuple[PageSpec, ...]:
    if not len(PAGES) <= page.number < MAX_DEEP_PAGES:
        return ()
    next_number = page.number + 1
    if str(next_number) in set(NEXT_PAGE_LINK.findall(html)):
        return (page_spec(next_number),)
    return ()


class HLLAdapter(InstitutionalListingAdapter):
    def __init__(self):
        super().__init__("hll", PAGES + EXTRA_PAGES, parse_listing, "hll-tenders-v1",
                         "HLL current register. Quick checks page one and Deep checks pages one to six plus "
                         "dynamic pagination follow-ups up to page twelve. Regional equipment notices and amendments "
                         "receive a first-party detail check with parsed dates. Archives, independent GeM amendments "
                         "and unlabelled destinations need separate checks.")

    def plan(self):
        return [PAGES[0]]

    def plan_deep(self):
        return list(PAGES)

    def fetch(self, page):
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified listing.")
        check_robots(page.url, HOST + "/robots.txt")
        listing_body = public_get(page.url, content_type="text/html", limit=HTML_LIMIT)
        try:
            listing_html = listing_body.decode("utf-8-sig")
            notices = parse_listing(listing_html, page)
        except (ValueError, UnicodeError):
            if has_captcha(listing_body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "The source explicitly requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "The source no longer matches the expected listing.") from None
        followups = followup_pages(listing_html, page)
        fingerprints = [sha256(listing_body).hexdigest()]
        total = len(listing_body)
        for notice in notices:
            if not should_enrich(notice):
                continue
            url = notice["notice_url"]
            check_robots(url, HOST + "/robots.txt")
            body = public_get(url, content_type="text/html", limit=HTML_LIMIT)
            try:
                enrich_notice(notice, body.decode("utf-8-sig"))
            except ValueError:
                if has_captcha(body.decode("utf-8", errors="replace")):
                    raise FetchError("CAPTCHA_REQUIRED", "HLL requested a CAPTCHA for a tender detail.") from None
                raise FetchError("PARSE_ERROR", "An HLL tender detail no longer matches its listing.") from None
            fingerprints.append(sha256(body).hexdigest())
            total += len(body)
        total_pages = observed_total_pages(listing_html, page)
        scope = f"{self.scope} Observed {total_pages} live listing pages." if total_pages else self.scope
        return FetchedPage(notices, total, stable_hash(*fingerprints), page, followups, scope_limit=scope)


ADAPTER = HLLAdapter()
