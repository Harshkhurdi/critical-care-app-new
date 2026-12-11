"""AIIMS Bilaspur's public GeM, CPPP, and quotation listings."""

from dataclasses import replace
from datetime import datetime
import json
import re
from urllib.parse import urljoin, urlsplit

from .institutional_candidates import is_medical_package
from .listings import ListingAdapter, excluded_institution, matches_for, stable_hash
from .tables import table_rows
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb

from .types import PageSpec, PersistedPage

BASE = "https://aiimsbilaspur.edu.in"
GEM = f"{BASE}/index.php/procurement/tender/gem"
CPPP = f"{BASE}/procurement/tender/cppp"
NIQ = f"{BASE}/procurement/niq"
HEADERS = (
    "S.No.", "Reference No.", "Title", "Pre Bid Date", "Start Date", "End Date",
    "Extend Date", "Related Document", "Remarks",
)
BID_NUMBER = re.compile(r"\bGEM\s*/\s*(\d{4})\s*/\s*([BR])\s*/\s*(\d+)\b", re.IGNORECASE)


def civil_date(value: str) -> str | None:
    try:
        return datetime.strptime(value, "%d-%m-%Y").date().isoformat()
    except ValueError:
        return None


def official_documents(page_url: str, links: list[str]) -> list[str]:
    documents = []
    for href in links:
        try:
            parsed = urlsplit(urljoin(page_url, href))
        except ValueError:
            continue
        if (
            parsed.scheme == "https"
            and parsed.netloc in {"aiimsbilaspur.edu.in", "www.aiimsbilaspur.edu.in"}
            and parsed.path.startswith("/sites/default/files/")
        ):
            documents.append(parsed.geturl())
    return list(dict.fromkeys(documents))


def parse_bilaspur(html: str, page: PageSpec) -> list[dict]:
    rows = table_rows(html, "procurementTable")
    if not rows or tuple(cell.text for cell in rows[0]) != HEADERS:
        raise ValueError("The Bilaspur listing headers changed.")
    if len(rows) == 1:
        raise ValueError("No notice rows were found in the Bilaspur listing.")
    notices = []
    for row in rows[1:]:
        if len(row) != len(HEADERS) or not row[0].text.isascii() or not row[0].text.isdecimal():
            raise ValueError("A Bilaspur listing row has an unexpected layout.")
        reference, title = row[1].text, row[2].text
        if not title:
            raise ValueError("A Bilaspur listing row is missing its title.")
        if excluded_institution(f"{reference} {title}"):
            continue
        documents = official_documents(page.url, row[7].links)
        bid = BID_NUMBER.search(f"{reference} {title}")
        if bid:
            bid_number = f"GEM/{bid[1]}/{bid[2].upper()}/{bid[3]}"
            key = stable_hash("gem-bid", bid_number)
        else:
            bid_number = None
            key = stable_hash("notice", reference, title, documents[0] if not reference and documents else "")
        categories = matches_for(title)
        notice = {
            "key": key,
            "reference": bid_number or reference or None,
            "institution_reference": reference or None,
            "url": documents[0] if documents else page.url,
            "linked_notices": [{"label": "Related document", "url": document} for document in documents[1:]],
            "categories": categories,
            "listed_pre_bid_date": civil_date(row[3].text),
            "listed_start_date": civil_date(row[4].text),
            "listed_end_date": civil_date(row[5].text),
            "listed_extension_date": civil_date(row[6].text),
        }
        if not categories and documents and is_medical_package(title):
            notice["potential_medical"] = True
        notices.append(notice)
    return notices


class BilaspurAdapter(ListingAdapter):
    def __init__(self):
        super().__init__(
            "aiims-bilaspur",
            (
                PageSpec("gem-page-1", 1, GEM), PageSpec("cppp-page-1", 2, CPPP),
                PageSpec("niq-page-1", 3, NIQ), PageSpec("gem-page-2", 4, f"{GEM}?page=1"),
                PageSpec("niq-page-2", 5, f"{NIQ}?page=1"),
            ),
            parse_bilaspur,
            "bilaspur-procurement-v2",
            "Institution GeM, CPPP and NIQ listing observations. See scan checkpoints for pages retrieved.",
        )

    def plan(self) -> list[PageSpec]:
        return list(self.pages[:3])

    def plan_deep(self) -> list[PageSpec]:
        return list(self.pages)

    def fetch(self, page: PageSpec):
        return replace(super().fetch(page), scope_limit=self.scope)

    def plan_verify(self, connection) -> list[PageSpec]:
        # The only work is revisiting known public pages where saved candidates appeared.
        with connection.cursor(row_factory=tuple_row) as cursor:
            urls = {url for url, in cursor.execute("""
                SELECT DISTINCT o.listing_url FROM source_observations o
                JOIN tenders t ON t.id=o.tender_id
                WHERE o.source_key=%s AND t.review_state <> 'excluded'
            """, (self.source,))}
        return [page for page in self.pages if page.url in urls]

    def persist_verify(self, connection, result) -> PersistedPage:
        if result.page not in self.pages:
            raise ValueError("The verification result is outside the supported listing.")
        current = {notice["key"]: notice for notice in result.data}
        tender_ids = set()
        events = 0
        with connection.cursor(row_factory=tuple_row) as cursor:
            prior = cursor.execute("""
                SELECT DISTINCT ON (o.observation_key) o.observation_key,o.tender_id,
                    coalesce(checked.observed,o.payload)
                FROM source_observations o JOIN tenders t ON t.id=o.tender_id
                LEFT JOIN LATERAL (
                    SELECT v.observed FROM listing_verification_checks v
                    WHERE v.tender_id=o.tender_id AND v.listing_url=o.listing_url
                        AND v.observed ->> 'key'=o.observation_key AND v.checked_at > o.observed_at
                    ORDER BY v.id DESC LIMIT 1
                ) checked ON true
                WHERE o.source_key=%s AND o.listing_url=%s AND t.review_state <> 'excluded'
                ORDER BY o.observation_key,o.observed_at DESC,o.id DESC
            """, (self.source, result.page.url)).fetchall()
            for key, tender_id, previous in prior:
                observed = current.get(key)
                status = "not_on_page" if observed is None else "unchanged" if observed == previous else "changed"
                cursor.execute("""
                    INSERT INTO listing_verification_checks(tender_id, listing_url, status,previous,observed)
                    VALUES (%s,%s,%s,%s,%s)
                """, (tender_id, result.page.url, status, Jsonb(previous), Jsonb(observed) if observed else None))
                if status == "changed":
                    digest = stable_hash(result.page.url, json.dumps(observed, sort_keys=True))
                    cursor.execute("""
                        INSERT INTO source_observations
                            (source_key,listing_url,observation_key,payload,content_hash,tender_id)
                        VALUES (%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (source_key,observation_key,content_hash) DO NOTHING
                    """, (self.source, result.page.url, key, Jsonb(observed), digest, tender_id))
                events += 1
                tender_ids.add(str(tender_id))
        return PersistedPage(len(tender_ids), events, sorted(tender_ids))
