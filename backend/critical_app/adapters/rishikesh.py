"""Read factual notice metadata from AIIMS Rishikesh's public listing."""

from dataclasses import replace
from datetime import date, datetime
import re
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

from .institutional_candidates import is_medical_package
from .listings import ListingAdapter, excluded_institution, matches_for, stable_hash
from .tables import Cell, PublicTable
from .types import PageSpec

ORIGIN = "https://aiimsrishikesh.edu.in"
LISTING = f"{ORIGIN}/a1_1/?page_id=2525"
HEADERS = ("Tender Reference", "Download Tender Document", "Start Date", "Last Date", "Related Links")
UPLOAD_PATH = "/images/upload_documents/"
TABLE_ATTRIBUTES = {"border": "1", "cellspacing": "0", "cellpadding": "0"}
KICHHA_SITE = re.compile(r"\bkichha\b", re.I)


class RishikeshTable(PublicTable):
    def __init__(self):
        super().__init__("rishikesh-tenders")
        self.labels: dict[tuple[int, str], str] = {}
        self.current_link: tuple[int, str] | None = None
        self.link_parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "table" and not self.depth and TABLE_ATTRIBUTES.items() <= attributes.items():
            attrs = [*attrs, ("id", self.table_id)]
        super().handle_starttag(tag, attrs)
        if tag == "a" and self.depth == 1 and self.cell is not None and attributes.get("href"):
            self.current_link = (id(self.cell), attributes["href"])
            self.link_parts = []
        elif tag == "br" and self.current_link is not None:
            self.link_parts.append(" ")

    def handle_data(self, data):
        super().handle_data(data)
        if self.current_link is not None:
            self.link_parts.append(data)

    def handle_endtag(self, tag):
        if tag in {"a", "td", "th"} and self.current_link is not None:
            self.labels[self.current_link] = " ".join("".join(self.link_parts).split())
            self.current_link = None
        super().handle_endtag(tag)

    def document_links(self, page_url: str, cell: Cell) -> list[dict[str, str]]:
        links = []
        seen = set()
        for href in cell.links:
            url = document_url(page_url, href)
            if url is None or url in seen:
                continue
            seen.add(url)
            label = self.labels.get((id(cell), href)) or "Related document"
            links.append({"label": label, "url": url})
        return links


def document_url(page_url: str, href: str) -> str | None:
    try:
        parsed = urlsplit(urljoin(page_url, href))
    except ValueError:
        return None
    if parsed.scheme != "https" or parsed.netloc != "aiimsrishikesh.edu.in":
        return None
    if not parsed.path.startswith(UPLOAD_PATH) or parsed.query:
        return None
    filename = unquote(parsed.path.removeprefix(UPLOAD_PATH))
    if not filename.lower().endswith(".pdf") or re.search(r"[/\\\x00-\x1f\x7f]", filename):
        return None
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))


def listed_date(text: str) -> date | None:
    if text == "01-01-1970":
        return None
    try:
        return datetime.strptime(text, "%d-%m-%Y").date()
    except ValueError:
        return None


def parse_rishikesh(html: str, page: PageSpec) -> list[dict]:
    table = RishikeshTable()
    table.feed(html)
    table.close()
    if not table.closed or not table.rows or tuple(cell.text for cell in table.rows[0]) != HEADERS:
        raise ValueError("The Rishikesh listing headers changed.")
    if len(table.rows) == 1:
        raise ValueError("No notices were found in the Rishikesh listing.")
    notices = []
    for row in table.rows[1:]:
        if len(row) != len(HEADERS) or not row[0].text or not row[1].text:
            raise ValueError("A Rishikesh listing row has an unexpected layout.")
        reference, title = row[0].text, row[1].text
        if re.fullmatch(r"GEM/[0-9]{4}/[BR]/[0-9]{1,18}[.,]+", reference, re.I):
            reference = reference.rstrip(".,").upper()
        if excluded_institution(f"{reference} {title}"):
            continue
        primary = table.document_links(page.url, row[1])
        related = table.document_links(page.url, row[4])
        start_date, end_date = listed_date(row[2].text), listed_date(row[3].text)
        if start_date and end_date and end_date < start_date:
            end_date = None
        notice_url = primary[0]["url"] if primary else page.url
        linked_notices = {link["url"]: link for link in primary[1:] + related if link["url"] != notice_url}
        # The publisher sometimes repeats a reference across distinct notices.
        publication = notice_url if primary else f"{row[2].text} {title}"
        categories = matches_for(title)
        notice = {
            "key": stable_hash("rishikesh-notice", reference, publication),
            "reference": reference,
            "url": notice_url,
            "linked_notices": list(linked_notices.values()),
            "unreviewed_related_count": len({href for href in row[4].links if document_url(page.url, href) is None}),
            "categories": categories,
            "listed_start_date": start_date.isoformat() if start_date else None,
            "listed_end_date": end_date.isoformat() if end_date else None,
            "listed_end_date_text": row[3].text,
        }
        if not categories and primary and is_medical_package(title):
            notice["potential_medical"] = True
        if KICHHA_SITE.search(title):
            notice["listing_satellite"] = "aiims-kichha"
        notices.append(notice)
    return notices


class RishikeshAdapter(ListingAdapter):
    def __init__(self):
        super().__init__(
            "aiims-rishikesh",
            (PageSpec("new-tenders", 1, LISTING),),
            parse_rishikesh,
            "rishikesh-new-tenders-v2",
            "Public New Tenders listing from AIIMS Rishikesh (including AIIMS Kichha Satellite Centre bids). "
            "Coverage is limited to this page.",
        )

    def fetch(self, page: PageSpec):
        return replace(super().fetch(page), scope_limit=self.scope)
