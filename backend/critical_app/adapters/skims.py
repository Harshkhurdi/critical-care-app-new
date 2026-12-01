"""Discover factual notices in SKIMS Soura's materials-management registers."""

from dataclasses import replace
from hashlib import sha256
from html.parser import HTMLParser
import re
from urllib.parse import quote, unquote, urljoin, urlsplit

from .institutional import InstitutionalListingAdapter
from .institutional_candidates import ACQUISITION, NON_ACQUISITION, SUPPLEMENTAL, equipment_signals
from .listings import excluded_institution, matches_for, stable_hash
from .public_http import HTML_LIMIT, check_robots, has_captcha, public_get
from .tables import PublicTable
from .types import FetchError, PageSpec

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
QUICK_PAGES = tuple(
    PageSpec(f"{register}:1", index, first or f"{TENDERS}{category}.html")
    for index, (register, category, _, first) in enumerate(REGISTERS, 1)
)
ARCHIVE_PAGES = tuple(
    PageSpec(f"{register}:{ordinal}", index, f"{TENDERS}{archive}.html?start={(ordinal - 1) * 20}")
    for ordinal in (2, 3)
    for index, (register, _, archive, _) in enumerate(REGISTERS, (ordinal - 1) * len(REGISTERS) + 1)
)
PAGES = QUICK_PAGES + ARCHIVE_PAGES
OTHER_SUPPLEMENTAL = re.compile(
    r"^(?:(?:notice(?:\s+(?:regarding|for|of)|\s*:)\s*)?opening\b|pre[ -]bid\b|clarification\b)"
    r"|\b(?:amendment|clarifications|technical evaluation|financial evaluation|date extension)\b",
    re.I,
)
ACCESSORY = re.compile(r"\b(?:consumables?|accessories|spares?|spare parts|kits?|probes?|cables?|circuits?)\b", re.I)
ORIGINAL_BID = re.compile(r"\b(?:GeM bid|bid invitation|notice inviting bids)\b", re.I)
GEM_ID = re.compile(r"\bGeM/(20\d{2})/B/(\d{4,18})\b|\bGeM/B/(20\d{2})/(\d{4,18})\b", re.I)
NIC_ID = re.compile(r"\b20\d{2}_SKIMS_\d{3,12}_\d{1,4}\b", re.I)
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


class ArticleDocuments(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = None
        self.documents: list[str] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and attrs.get("name") == "title":
            self.title = " ".join((attrs.get("content") or "").split())
        if tag == "a" and "edocs_link" in (attrs.get("class") or "").split():
            if href := attrs.get("href"):
                self.documents.append(href)


def published_references(title: str) -> list[str]:
    references = [f"GEM/{year or reversed_year}/B/{number or reversed_number}"
                  for year, number, reversed_year, reversed_number in GEM_ID.findall(title)]
    references.extend(match.upper() for match in NIC_ID.findall(title))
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
    category = next(category for register, category, _, _ in REGISTERS if register == register_key)
    parser = RegisterTable()
    parser.feed(html)
    parser.close()
    rows = parser.rows
    if (
        not parser.closed or len(rows) < 5 or tuple(cell.text for cell in rows[1]) != ("#", "Article Title", "Hits")
        or not rows[-1] or not re.fullmatch(rf"Page {ordinal} of \d+", rows[-1][0].text)
    ):
        raise ValueError("SKIMS returned an unexpected category register or archive page.")
    notices = []
    seen = set()
    item_rows = rows[2:-3]
    if len(item_rows) != 20:
        raise ValueError("A SKIMS category register no longer uses twenty rows per page.")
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
    links = dict.fromkeys(url for href in parser.documents if (url := document_url(href)))
    notice["linked_notices"] = [{"label": "Listed official document", "url": url} for url in links]


class SKIMSAdapter(InstitutionalListingAdapter):
    def __init__(self):
        super().__init__(
            SOURCE, PAGES, parse_listing, "skims-materials-management-v1",
            "SKIMS Soura Imports and Purchase I and II registers, first page in Quick and first three pages in Deep. "
            "Up to three equipment-related notice pages per listing page supply related-document metadata. "
            "Bid files, amendments and schedules require separate evidence checks through the issuing portal.",
        )

    def plan(self):
        return list(QUICK_PAGES)

    def plan_deep(self):
        return list(PAGES)

    def fetch(self, page):
        result = super().fetch(page)
        fingerprints = [result.content_fingerprint]
        total = result.byte_length
        detail_count = 0
        for notice in result.data:
            named_equipment_update = notice["kind"] == "supplemental" and (
                notice["reference"] and matches_for(notice["listing_title"])
            )
            if not (named_equipment_update or notice["categories"] or notice.get("potential_medical")):
                continue
            if detail_count == 3:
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
        return replace(result, byte_length=total, content_fingerprint=stable_hash(*fingerprints))


ADAPTER = SKIMSAdapter()
