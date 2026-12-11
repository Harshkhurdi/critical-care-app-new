"""Read public AIIMS Jammu (Vijaypur) tender, quotation, and archive listings."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from hashlib import sha256
import json
import re
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

import pymupdf
from psycopg import Connection
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb

from .institutional_candidates import SUPPLEMENTAL, equipment_signals
from .listings import CATEGORIES, GEM_ISSUER_REFERENCE, ListingAdapter, matches_for, stable_hash
from .public_http import HTML_LIMIT, check_robots, has_captcha, public_get
from .tables import Cell, PublicTable, table_rows
from .types import FetchedPage, FetchError, PageSpec, PersistedPage

SOURCE = "aiims-jammu"
HOST = "www.aiimsjammu.edu.in"
TENDERS_URL = "https://www.aiimsjammu.edu.in/tenders-new/"
QUOTATIONS_URL = "https://www.aiimsjammu.edu.in/all-quotations/"
ARCHIVE_URL = "https://www.aiimsjammu.edu.in/open-tenders/"
ROBOTS_URL = f"https://{HOST}/robots.txt"

TENDERS_HEADERS = ("Upload Date", "Title of Tender", "Download")
QUOTATIONS_HEADERS = ("Upload Date", "Title", "Download")
ALLOWED_EXTENSIONS = ("pdf", "doc", "docx", "xls", "xlsx", "odt", "zip", "png", "jpg", "jpeg")

PAGES = (
    PageSpec("tenders-new", 1, TENDERS_URL),
    PageSpec("all-quotations", 2, QUOTATIONS_URL),
)
DEEP_PAGES = PAGES + (
    PageSpec("open-tenders-archive", 3, ARCHIVE_URL),
)

SCOPE = (
    "Public AIIMS Jammu (Vijaypur) institutional registers: current Tenders (/tenders-new/), "
    "All Quotations (/all-quotations/), and Open Tenders archive (/open-tenders/). "
    "Upload dates reflect institutional publication only; bid deadlines, consignee schedules, "
    "and current legal status require document and GeM/CPPP verification."
)

GEM_REF_FLEX = re.compile(r"\bGEM\s*/\s*([0-9]{4})\s*/\s*([BR])\s*/\s*([0-9]{4,18})\b", re.I)
GEM_BID_REFERENCE = re.compile(r"^GEM/(?:20[0-9]{2})/B/[1-9][0-9]{3,17}$")
NIC_REF_RE = re.compile(r"\b([0-9]{4}_[A-Za-z0-9]{2,12}_[0-9]{4,12}_[0-9]{1,3})\b")
GEM_FILENAME_ID = re.compile(
    r"(?:^|[-_])GeM[-_]?Bidding[-_]?([0-9]{5,12})(?:[-_][0-9]+)*\.pdf$",
    re.I,
)
_AIIMS_ORG_RE = re.compile(r"\b(?:aiims|all india institute of medical sciences?)\b", re.I)
_JAMMU_VIJAYPUR_RE = re.compile(r"\b(?:jammu|vijaypur|viijaypur|samba|181134|184120)\b", re.I)
_OTHER_AIIMS_LOCATION_RE = re.compile(
    r"\b(?:rishikesh|bilaspur|bathinda|raipur|patna|bhopal|jodhpur|nagpur|jhajjar|"
    r"new delhi|delhi|kalyani|deoghar|gorakhpur|mangalagiri|bibinagar|guwahati|"
    r"madurai|rajkot|bhubaneswar|kichha|rewari|awantipora|srinagar)\b",
    re.I,
)
_ITEM_CATEGORY_LABEL_RE = re.compile(r"(?:^|/|\s)Item Category(?:\s*[:\-]\s*(.*))?$", re.I)
_ITEM_CATEGORY_STOP_RE = re.compile(
    r"GeMARPTS|Searched Strings|Relevant Categories|Minimum Average|OEM Average|"
    r"Years of Past|Turnover|MSE\s+(?:Exemption|Relaxation)|Startup\s+(?:Exemption|Relaxation)|"
    r"Bid Number|Dated\s*:|Consignee|Closing Date|Bid End Date|Total Quantity|[\u0900-\u097f]",
    re.I,
)
STANDALONE_SUPPLEMENTAL = re.compile(
    r"^(?:corrigend\w*|addend\w*|cancellation|withdrawal|extension|revised\b|pre[\s-]*bid\b|call\s+for\s+objection\b|cfo\b)"
    r"|\b(?:cancellation\s+of\b|call\s+for\s+object(?:ion|on)\b|pre[\s-]*bid\s+meetin[gq]\b)",
    re.I,
)
CORRIGENDUM_LINK_RE = re.compile(
    r"corrigend|addend|exten|pre[\s-]*bid|cfo|objection|boq|mom|minutes|cppp",
    re.I,
)
TRAILING_INLINE_CORR = re.compile(
    r"(?:\s+(?:corrigend\w*|addend\w*)(?:[\s\-_]*[0-9]+)?)+$",
    re.I,
)


class ArchiveTable(PublicTable):
    """Parse AIIMS Jammu /open-tenders/ table (<table class="tafe-table">)."""

    def handle_starttag(self, tag, attrs):
        if tag == "table" and not self.depth and not self.closed:
            classes = set((dict(attrs).get("class") or "").split())
            if "tafe-table" in classes:
                attrs = [*attrs, ("id", self.table_id)]
        super().handle_starttag(tag, attrs)


def document_route(href: str, listing: str = TENDERS_URL) -> tuple[str, str] | None:
    """Validate and normalize a first-party AIIMS Jammu /wp-content/uploads/ document URL."""
    cleaned = href.strip()
    if not cleaned or any(ord(ch) < 32 for ch in cleaned):
        return None
    try:
        parsed = urlsplit(urljoin(listing, cleaned))
    except ValueError:
        return None
    if (parsed.scheme, parsed.netloc.lower()) != ("https", HOST) or parsed.query or parsed.fragment:
        return None
    path = unquote(parsed.path)
    if not path.isprintable() or ".." in path.split("/") or "\\" in path:
        return None
    if not path.startswith("/wp-content/uploads/"):
        return None
    ext_match = re.search(r"\.([A-Za-z0-9]{2,5})$", path)
    if not ext_match:
        return None
    ext = ext_match.group(1).lower()
    if ext not in ALLOWED_EXTENSIONS:
        return None
    normalized_path = quote(path, safe="/()-_.,")
    return urlunsplit(("https", HOST, normalized_path, "", "")), ext


def extract_official_reference(title: str) -> str | None:
    """Extract a unique canonical GeM or NIC reference from a notice title when present."""
    gem_refs = list(dict.fromkeys(
        f"GEM/{year}/{kind.upper()}/{num}" for year, kind, num in GEM_REF_FLEX.findall(title)
    ))
    if len(gem_refs) == 1:
        return gem_refs[0]
    if len(gem_refs) > 1:
        return None
    nic_refs = list(dict.fromkeys(NIC_REF_RE.findall(title)))
    return nic_refs[0] if len(nic_refs) == 1 else None


def extract_gem_document_id(url: str) -> str | None:
    """Extract the GeM bid document ID from AIIMS Jammu filenames like GeM-Bidding-10167158-3.pdf."""
    filename = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    match = GEM_FILENAME_ID.search(filename)
    return match.group(1) if match else None


@dataclass(frozen=True)
class LegacyFilenameReconciliation:
    """Result of strictly evidence-backed AIIMS Jammu GeM-Bidding-*.pdf reconciliation."""

    matched: bool
    reconciled_reference: str | None = None
    gem_document_id: str | None = None
    declared_item_category: str | None = None
    blocker_detail: str | None = None


def extract_gem_pdf_item_category(blob: bytes | None) -> str | None:
    """Extract the primary Page-1 GeM Bid Details Item Category without touching GeMARPTS suggestions."""
    if not blob:
        return None
    try:
        with pymupdf.open(stream=blob, filetype="pdf") as doc:
            if not len(doc):
                return None
            page_text = doc[0].get_text("text") or ""
    except Exception:
        return None
    lines = [line.strip() for line in page_text.splitlines()]
    for index, line in enumerate(lines):
        match = _ITEM_CATEGORY_LABEL_RE.search(line)
        if not match:
            continue
        inline = (match.group(1) or "").strip()
        if inline:
            return " ".join(inline.split())[:300]
        collected: list[str] = []
        for follow in lines[index + 1 : index + 7]:
            if not follow:
                if collected:
                    break
                continue
            if _ITEM_CATEGORY_STOP_RE.search(follow):
                break
            collected.append(follow)
        if collected:
            return " ".join(" ".join(collected).split())[:300]
    return None


def pdf_confirms_aiims_jammu(fields: dict, destinations: list[dict]) -> bool:
    """Verify the official PDF identifies AIIMS Jammu / Vijaypur and never another institution/city."""
    buyer = (fields.get("buyer") or {}).get("value") or ""
    organization = (fields.get("organization") or {}).get("value") or ""
    office = (fields.get("office") or {}).get("value") or ""
    issuer_text = " ".join(part for part in (buyer, organization, office) if part)
    dest_text = " ".join(
        str(dest.get("address") or "")
        for dest in (destinations or ())
        if isinstance(dest, dict) and dest.get("address")
    )
    if office and _OTHER_AIIMS_LOCATION_RE.search(office) and not _JAMMU_VIJAYPUR_RE.search(office):
        return False
    if issuer_text and _OTHER_AIIMS_LOCATION_RE.search(issuer_text) and not _JAMMU_VIJAYPUR_RE.search(issuer_text):
        return False
    has_aiims = bool(_AIIMS_ORG_RE.search(issuer_text) or _AIIMS_ORG_RE.search(dest_text))
    has_jammu = bool(_JAMMU_VIJAYPUR_RE.search(office) or _JAMMU_VIJAYPUR_RE.search(issuer_text) or _JAMMU_VIJAYPUR_RE.search(dest_text))
    return has_aiims and has_jammu


def reconcile_legacy_gem_filename(
    tender: dict,
    step: dict,
    findings: dict,
    *,
    blob: bytes | None = None,
    kind: str | None = None,
    listing_categories: Iterable[str] = (),
    canonical_doc_id_reference: str | None = None,
) -> LegacyFilenameReconciliation:
    """Strictly reconcile legacy AIIMS Jammu GeM-Bidding-*.pdf filename IDs to their PDF's GEM/YYYY/B/<digits>.

    Never disables identity validation and never reconciles contradictory documents:
    - Applies ONLY to unverified primary `document` steps on `aiims-jammu` whose exact official
      `/wp-content/uploads/...GeM-Bidding-<digits>*.pdf` filename equals `tender['official_id']`.
    - Requires an explicit, conflict-free `GEM/YYYY/B/<digits>` inside the primary PDF itself.
    - Rejects cross-source `showbidDocument/<doc_id>` contradictions, non-AIIMS-Jammu issuers,
      and listing-title vs PDF Item Category equipment contradictions (e.g. Ventilator vs CRRT).
    """
    if (
        tender.get("source_key") != SOURCE
        or tender.get("verified_reference")
        or step.get("kind") != "document"
        or step.get("url") != tender.get("url")
    ):
        return LegacyFilenameReconciliation(matched=False)

    route = document_route(step.get("url") or "")
    if route is None or route[1] != "pdf":
        return LegacyFilenameReconciliation(matched=False)

    official_id = (tender.get("official_id") or "").strip()
    url_filename = unquote(urlsplit(route[0]).path.rsplit("/", 1)[-1])
    gem_doc_id = extract_gem_document_id(official_id)
    url_doc_id = extract_gem_document_id(route[0])
    if (
        not gem_doc_id
        or gem_doc_id != url_doc_id
        or official_id.casefold() != url_filename.casefold()
    ):
        return LegacyFilenameReconciliation(matched=False)

    if findings.get("amendment") or findings.get("buyer_finalization") or findings.get("reverse_auction"):
        return LegacyFilenameReconciliation(matched=False)

    notes = findings.get("notes") or ()
    if any(isinstance(note, str) and note.startswith("Conflicting values") for note in notes):
        return LegacyFilenameReconciliation(matched=False)

    fields = findings.get("fields") or {}
    reference = ((fields.get("bid_reference") or {}).get("value") or "").strip().upper()
    if not GEM_BID_REFERENCE.fullmatch(reference):
        return LegacyFilenameReconciliation(matched=False)

    if canonical_doc_id_reference:
        canonical_upper = canonical_doc_id_reference.strip().upper()
        if GEM_ISSUER_REFERENCE.fullmatch(canonical_upper) and canonical_upper != reference:
            return LegacyFilenameReconciliation(
                matched=False,
                gem_document_id=gem_doc_id,
                blocker_detail=(
                    f"Legacy AIIMS Jammu filename {official_id} (GeM doc ID {gem_doc_id}) maps to canonical "
                    f"GeM bid {canonical_upper}, contradicting PDF bid number {reference}. Manual review required."
                ),
            )

    destinations = findings.get("destinations") or []
    if not pdf_confirms_aiims_jammu(fields, destinations):
        return LegacyFilenameReconciliation(
            matched=False,
            gem_document_id=gem_doc_id,
            blocker_detail=(
                f"Official PDF {reference} linked from {official_id} does not confirm AIIMS Jammu / Vijaypur "
                "as buyer, office, or consignee. Preserved in human review."
            ),
        )

    declared_category = extract_gem_pdf_item_category(blob) if kind == "pdf" else None
    expected_categories = set(matches_for(tender.get("title") or "")) | {
        cat for cat in listing_categories if cat
    }
    if expected_categories:
        doc_categories = {
            item["category"]
            for item in (findings.get("items") or ())
            if isinstance(item, dict) and item.get("category")
        }
        subject_parts = [
            *(
                str(item.get("description") or "")
                for item in (findings.get("items") or ())
                if isinstance(item, dict)
            ),
            *(
                str(dest.get("item_description") or "")
                for dest in destinations
                if isinstance(dest, dict)
            ),
            declared_category or "",
        ]
        doc_categories.update(matches_for(" ".join(part for part in subject_parts if part)))
        if not (expected_categories & doc_categories):
            actual_desc = declared_category or "no matching tracked equipment category"
            return LegacyFilenameReconciliation(
                matched=False,
                gem_document_id=gem_doc_id,
                declared_item_category=declared_category,
                blocker_detail=(
                    f"AIIMS Jammu listing ({official_id}) expects {', '.join(sorted(expected_categories))}, "
                    f"but linked GeM PDF {reference} declares conflicting equipment ({actual_desc}). "
                    "Preserved in human review."
                ),
            )

    return LegacyFilenameReconciliation(
        matched=True,
        reconciled_reference=reference,
        gem_document_id=gem_doc_id,
        declared_item_category=declared_category,
    )


def parse_upload_date(value: str) -> str | None:
    text = value.strip()
    if not text:
        return None
    for fmt in ("%d.%m.%Y", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%y", "%d-%m-%y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _is_navigation_row(row: list[Cell]) -> bool:
    date_text = row[0].text.strip().casefold()
    title_text = row[1].text.strip().casefold()
    dl_text = row[2].text.strip().casefold()
    if date_text in {"previous tenders", "previous quotations"}:
        return True
    if not date_text and not title_text and dl_text in {"previous tenders", "previous quotations"}:
        return True
    all_links = row[1].links + row[2].links
    if all_links and all(
        urlsplit(urljoin(TENDERS_URL, href)).path.rstrip("/") in {"/open-tenders", "/quotations"}
        for href in all_links
    ):
        return True
    return False


def _parse_rows(rows: list[list[Cell]], expected_headers: tuple[str, ...], page: PageSpec) -> list[dict]:
    if not rows or tuple(cell.text for cell in rows[0]) != expected_headers:
        raise ValueError(f"AIIMS Jammu {page.key} table headers changed.")

    notices: list[dict] = []
    seen_keys: set[str] = set()

    for row in rows[1:]:
        if len(row) != 3:
            raise ValueError(f"An AIIMS Jammu {page.key} row has an unexpected column count.")
        if _is_navigation_row(row):
            continue

        raw_date = row[0].text.strip()
        title = " ".join(row[1].text.split())
        if not title:
            continue

        upload_date = parse_upload_date(raw_date)
        download_docs: list[str] = []
        related_docs: list[str] = []
        unreviewed_count = 0

        for href in row[2].links:
            route = document_route(href, page.url)
            if route is not None:
                if route[0] not in download_docs:
                    download_docs.append(route[0])
            else:
                unreviewed_count += 1

        for href in row[1].links:
            route = document_route(href, page.url)
            if route is not None:
                if route[0] not in download_docs and route[0] not in related_docs:
                    related_docs.append(route[0])
            else:
                unreviewed_count += 1

        primary_url = download_docs[0] if download_docs else (related_docs[0] if related_docs else None)
        extra_links = download_docs[1:] + (related_docs if download_docs else related_docs[1:])
        linked_notices = [
            {
                "label": (
                    "Corrigendum / related notice"
                    if CORRIGENDUM_LINK_RE.search(url.rsplit("/", 1)[-1])
                    else "Additional listed document"
                ),
                "url": url,
            }
            for url in extra_links
        ]
        corrigendum_link_count = sum(
            1 for url in extra_links if CORRIGENDUM_LINK_RE.search(url.rsplit("/", 1)[-1])
        )

        # Distinguish genuine standalone supplemental notices (cancellations, CFOs, pre-bid notices,
        # standalone corrigenda) from original tender notices that merely have inline corrigendum
        # links appended inside the title cell.
        is_standalone_supplemental = bool(STANDALONE_SUPPLEMENTAL.search(title))
        eval_title = title
        if not is_standalone_supplemental and related_docs:
            eval_title = TRAILING_INLINE_CORR.sub("", title).strip() or title
        if not is_standalone_supplemental and SUPPLEMENTAL.search(eval_title):
            is_standalone_supplemental = True

        signals = (
            {"categories": []}
            if is_standalone_supplemental
            else equipment_signals(eval_title, primary_url is not None)
        )
        key = primary_url or stable_hash(SOURCE, page.key, upload_date or raw_date, title)
        if key in seen_keys:
            key = stable_hash(SOURCE, page.key, key, upload_date or raw_date, title)
        seen_keys.add(key)

        reference = extract_official_reference(title)
        gem_document_id = extract_gem_document_id(primary_url) if primary_url else None

        notice = {
            "key": key,
            "kind": "supplemental" if is_standalone_supplemental else "tender",
            "section": page.key,
            "listing_title": title,
            "reference": reference,
            "gem_document_id": gem_document_id,
            "url": primary_url or page.url,
            "linked_notices": linked_notices,
            "corrigendum_link_count": corrigendum_link_count,
            "unreviewed_related_count": unreviewed_count,
            "listed_start_date": upload_date,
            "listed_upload_date_text": raw_date or None,
            **signals,
        }
        notices.append(notice)
    return notices


def parse_tenders_new(html: str, page: PageSpec = PAGES[0]) -> list[dict]:
    rows = table_rows(html, "tablepress-2")
    return _parse_rows(rows, TENDERS_HEADERS, page)


def parse_all_quotations(html: str, page: PageSpec = PAGES[1]) -> list[dict]:
    rows = table_rows(html, "tablepress-7")
    return _parse_rows(rows, QUOTATIONS_HEADERS, page)


def parse_open_tenders(html: str, page: PageSpec = DEEP_PAGES[2]) -> list[dict]:
    table = ArchiveTable("aiims-jammu-archive")
    table.feed(html)
    table.close()
    if not table.closed or not table.rows:
        raise ValueError("AIIMS Jammu open-tenders archive table is missing or truncated.")
    return _parse_rows(table.rows, TENDERS_HEADERS, page)


def parse_aiims_jammu(html: str, page: PageSpec) -> list[dict]:
    if page.key == "tenders-new":
        return parse_tenders_new(html, page)
    if page.key == "all-quotations":
        return parse_all_quotations(html, page)
    if page.key == "open-tenders-archive":
        return parse_open_tenders(html, page)
    raise ValueError(f"Unknown AIIMS Jammu page key: {page.key}")


class AIIMSJammuAdapter(ListingAdapter):
    """Dedicated polite institutional adapter for AIIMS Jammu (Vijaypur)."""

    def __init__(self):
        super().__init__(SOURCE, PAGES, parse_aiims_jammu, "aiims-jammu-v1", SCOPE)

    def plan_deep(self) -> list[PageSpec]:
        return list(DEEP_PAGES)

    def plan_comprehensive(self) -> list[PageSpec]:
        return list(DEEP_PAGES)

    def accepts_page(self, page: PageSpec | None) -> bool:
        return page in DEEP_PAGES

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested AIIMS Jammu page is outside the verified listing.")
        check_robots(page.url, ROBOTS_URL)
        body = public_get(page.url, content_type="text/html", limit=HTML_LIMIT)
        html = body.decode("utf-8-sig", errors="replace")
        if has_captcha(html):
            raise FetchError("CAPTCHA_REQUIRED", "AIIMS Jammu explicitly requested a CAPTCHA.")
        try:
            notices = parse_aiims_jammu(body.decode("utf-8-sig"), page)
        except (ValueError, UnicodeError) as error:
            raise FetchError("PARSE_ERROR", str(error)) from None
        scope = (
            f"AIIMS Jammu {page.key} register ({len(notices)} notices observed). "
            "Upload dates are institutional publication dates; confirm bid deadlines, consignee, "
            "and current status from official GeM/CPPP documents."
        )
        return replace(
            FetchedPage(notices, len(body), sha256(body).hexdigest(), page),
            reported_results=len(notices),
            scope_limit=scope,
        )

    def persist(self, connection: Connection, result: FetchedPage) -> PersistedPage:
        """Append-only persistence that strictly preserves all 88 historical aiims-jammu observations."""
        if not self.accepts_page(result.page):
            raise ValueError("The observation does not belong to this adapter.")
        candidate_ids: set[str] = set()
        observed_snapshots: set[tuple[str, str]] = set()
        with connection.cursor(row_factory=tuple_row) as cursor:
            for notice in result.data:
                tender_id = None
                if notice["categories"] or notice.get("potential_medical") is True:
                    tender_id = self.record_candidate(cursor, notice, result.page.url)
                    candidate_ids.add(str(tender_id))
                content = Jsonb(notice)
                digest = stable_hash(result.page.url, json.dumps(notice, sort_keys=True))
                cursor.execute(
                    """
                    INSERT INTO source_observations
                        (source_key, listing_url, observation_key, payload, content_hash, tender_id)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (source_key, observation_key, content_hash) DO NOTHING
                    """,
                    (self.source, result.page.url, notice["key"], content, digest, tender_id),
                )
                observed_snapshots.add((notice["key"], digest))
            cursor.execute(
                "UPDATE sources SET status = 'partial', detail = %s WHERE key = %s",
                (self.scope, self.source),
            )
        return PersistedPage(len(candidate_ids), len(observed_snapshots), sorted(candidate_ids))

    def record_candidate(self, cursor, notice: dict, listing_url: str):
        """Deduplicate against canonical GeM/CPPP tenders (by issuer ID or GeM doc ID) without duplicates."""
        description = " / ".join(CATEGORIES[key][0] for key in notice["categories"]) or "Medical equipment package"
        filename = unquote(urlsplit(notice["url"]).path.rsplit("/", 1)[-1]) if notice.get("url") else ""
        official_id = notice.get("reference") or filename or notice["key"][:16]
        title = notice.get("listing_title") or f"{description} · {official_id}"
        namespace = SOURCE
        row = None

        # 1. Exact canonical GeM issuer reference match (e.g. GEM/2026/B/8275287)
        if notice.get("reference") and GEM_ISSUER_REFERENCE.fullmatch(notice["reference"]):
            upper_id = notice["reference"].upper()
            namespace = f"gem:issuer-id:{upper_id}"
            official_id = upper_id
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 101))", (namespace,))
            cursor.execute(
                """
                SELECT id FROM tenders
                WHERE review_state <> 'excluded'
                  AND ((source_key IN ('gem','gem-global','aiims-bilaspur','aiims-rishikesh','aiims-jammu','hll','icmr','skims')
                        AND upper(official_id) = %s)
                       OR upper(verified_reference) = %s)
                ORDER BY (source_key = 'gem') DESC, (upper(verified_reference) = %s) DESC NULLS LAST, first_seen, id
                LIMIT 1
                """,
                (upper_id, upper_id, upper_id),
            )
            row = cursor.fetchone()

        # 2. Cross-source GeM bid-document ID match (e.g. GeM-Bidding-10167158-3.pdf -> showbidDocument/10167158)
        gem_doc_id = notice.get("gem_document_id")
        if row is None and gem_doc_id:
            lock_key = f"gem:doc-id:{gem_doc_id}"
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 102))", (lock_key,))
            gem_doc_url = f"https://bidplus.gem.gov.in/showbidDocument/{gem_doc_id}"
            gem_doc_prefix = f"{gem_doc_url}/%"
            cursor.execute(
                """
                SELECT id FROM tenders
                WHERE source_key IN ('gem', 'gem-global')
                  AND review_state <> 'excluded'
                  AND (url = %s OR url LIKE %s)
                ORDER BY (source_key = 'gem') DESC, (verified_reference IS NOT NULL) DESC, first_seen, id
                LIMIT 1
                """,
                (gem_doc_url, gem_doc_prefix),
            )
            row = cursor.fetchone()

        # 3. Existing historical AIIMS Jammu tender match (preserves the 8 historical tenders' UUIDs)
        if row is None and filename:
            cursor.execute(
                """
                SELECT id FROM tenders
                WHERE source_key = %s AND identity_namespace = %s AND official_id = %s
                LIMIT 1
                """,
                (SOURCE, SOURCE, filename),
            )
            row = cursor.fetchone()

        if row is None:
            cursor.execute(
                """
                INSERT INTO tenders (identity_namespace, official_id, title, source_key, url)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (identity_namespace, official_id) DO NOTHING
                RETURNING id
                """,
                (namespace, official_id, title, SOURCE, notice["url"]),
            )
            row = cursor.fetchone()
            if row is None:
                cursor.execute(
                    "SELECT id FROM tenders WHERE identity_namespace = %s AND official_id = %s",
                    (namespace, official_id),
                )
                row = cursor.fetchone()

        tender_id = row[0]
        for category in notice["categories"]:
            cursor.execute(
                """
                INSERT INTO tender_items
                    (tender_id, item_key, description, category_key, classification, evidence, evidence_url)
                VALUES (%s, %s, %s, %s, 'review', %s, %s)
                ON CONFLICT (tender_id, item_key) DO NOTHING
                """,
                (
                    tender_id,
                    f"listing:{category}",
                    CATEGORIES[category][0],
                    category,
                    "Equipment category suggested by the official AIIMS Jammu listing title. Verify it in the notice.",
                    listing_url,
                ),
            )
        return tender_id


ADAPTER = AIIMSJammuAdapter()
