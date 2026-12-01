"""HLL's public tender register and first-party bid documents for regional equipment packages."""

from dataclasses import replace
from hashlib import sha256
import re

from .institutional import InstitutionalListingAdapter
from .institutional_candidates import NON_ACQUISITION, SUPPLEMENTAL, equipment_signals
from .listings import excluded_institution, stable_hash
from .public_http import HTML_LIMIT, check_robots, has_captcha, public_get
from .tables import PublicTable
from .types import FetchError, PageSpec

HOST = "https://www.lifecarehll.com"
LISTING = HOST + "/tender"
PAGES = (PageSpec("tenders-1", 1, LISTING),) + tuple(
    PageSpec(f"tenders-{n}", n, f"{LISTING}/index/p/{n}") for n in range(2, 5)
)
HEADERS = ("Sl. No", "Title", "Ref. No.", "Department/ Category")
REFERENCE = re.compile(r"\bGEM[ /]+(20\d\d)\s*/\s*([BR])\s*/[ /]*(\d{4,18})\b", re.I)
REGION = re.compile(
    r"\b(?:himachal(?:l)? pradesh|uttarakhand|punjab|chandigarh|haryana|jammu|kashmir|"
    r"shimla|bilaspur|dehradun|haldwani|srinagar|rohtak|patiala|amritsar|faridkot|jhajjar|sangrur)\b", re.I,
)
PACKAGE = re.compile(
    r"\b(?:critical care blocks?|lifesupport equipment|(?:ot|operation theatre) equipment)\b", re.I,
)
AMENDMENT = re.compile(r"\bamendment(?:s)?\b", re.I)
TOKEN = r"[0-9a-f]{32}[A-Za-z0-9_-]{1,32}"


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
        url = row[1].links[0]
        if not title or not first_party_url(url, "/tender/view/reference/") or url in used:
            raise ValueError("HLL returned an unexpected or duplicate detail link.")
        used.add(url)
        if excluded_institution(title):
            continue
        supplemental = bool(SUPPLEMENTAL.search(title) or AMENDMENT.search(title))
        candidate = bool(REGION.search(title) and not NON_ACQUISITION.search(title) and not supplemental)
        signals = equipment_signals(title, candidate)
        if candidate and PACKAGE.search(title) and re.search(r"\bequipment\b", title, re.I) and not signals["categories"]:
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
        for url in row[2].links:
            if first_party_url(url, "/file/download/reference/"):
                links.append({"label": row[0].text, "url": url})
            else:
                unknown += 1
    primary = next((doc for doc in links if doc["label"].casefold() == "tender details"), None)
    if primary:
        notice["url"] = primary["url"]
    notice.update(listing_notice_id=basic["Tender ID"], listing_location=basic.get("Location"),
                  listed_publication_text=dates.get("ePublished Date"),
                  listed_end_date_text=dates.get("Bid Submission Closing Date"),
                  listed_opening_date_text=dates.get("Bid Opening Date"),
                  linked_notices=[doc for doc in links if doc != primary], unreviewed_related_count=unknown)


class HLLAdapter(InstitutionalListingAdapter):
    def __init__(self):
        super().__init__("hll", PAGES, parse_listing, "hll-tenders-v1",
                         "HLL current register. Quick checks page one and Deep checks pages one to four. "
                         "Regional equipment titles receive a first-party detail check. "
                         "Archives, independent GeM amendments and unlabelled destinations need separate checks.")

    def plan(self):
        return [PAGES[0]]

    def plan_deep(self):
        return list(PAGES)

    def fetch(self, page):
        result = super().fetch(page)
        fingerprints = [result.content_fingerprint]
        total = result.byte_length
        for notice in result.data:
            if not (notice["categories"] or notice.get("potential_medical")):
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
        return replace(result, byte_length=total, content_fingerprint=stable_hash(*fingerprints))


ADAPTER = HLLAdapter()
