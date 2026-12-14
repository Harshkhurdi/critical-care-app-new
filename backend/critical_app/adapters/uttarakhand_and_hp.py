"""Public institutional tender adapters for Uttarakhand & Himachal Pradesh (Wave 3).

Covers three newly unlocked, robots-permitted, strictly TLS-verified official institutional
registers remediated from the legacy ``MANUAL_SOURCES`` list:
  1. uttarakhand-medical-education — Directorate of Medical Education, Uttarakhand
     (S3WaaS active ``/notice-category/tenders/`` + archived ``/past-notices/tenders/``)
  2. gmc-almora                    — Soban Singh Jeena Government Institute of Medical
     Science & Research, Almora (``/tenders.html``)
  3. gmc-srinagar-garhwal          — Veer Chandra Singh Garhwali Government Institute of
     Medical Science & Research, Srinagar Garhwal (Recent Updates board on ``vcsgsrinagar.org/``)

Every adapter declares ``auto_documents = True``, ``document_hosts``, and a strict
``document_route(value)`` method so ``auto_verify_sources`` automatically handles PDF/DOC
retrieval, hashing, storage, and OCR without modifying ``auto_verify_sources.py``.
"""

from __future__ import annotations

from html.parser import HTMLParser
import re
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

from .institutional import InstitutionalListingAdapter, listed_date
from .institutional_candidates import NON_ACQUISITION, SUPPLEMENTAL, equipment_signals
from .listings import excluded_institution, stable_hash
from .punjab_institutions import (
    ACCESSORY_ONLY,
    SERVICE_ONLY,
    SUPPLEMENT,
    extract_official_reference,
)
from .regional_institutions import EXTRA_NON_ACQUISITION
from .types import PageSpec, SourceAdapter
from .unlocked_institutions import LabeledTable

ALLOWED_DOC_EXTENSIONS = frozenset({"pdf", "doc", "docx", "xls", "xlsx"})
ALLOWED_MEDIA_DOC_EXTENSIONS = frozenset({"pdf", "doc", "docx", "xls", "xlsx", "jpg", "jpeg", "png"})

# --- Source Constants ---

UK_DME_SOURCE = "uttarakhand-medical-education"
UK_DME_ORIGIN = "https://medicaleducation.uk.gov.in"
UK_DME_ACTIVE_URL = f"{UK_DME_ORIGIN}/notice-category/tenders/"
UK_DME_ARCHIVE_URL = f"{UK_DME_ORIGIN}/past-notices/tenders/"
UK_DME_HEADERS = ("Sr. No.", "Title", "Description", "Start Date", "End Date", "File")
UK_DME_CDN_HOST = "cdnbbsr.s3waas.gov.in"
UK_DME_BUCKET_PREFIX = "/s37e05d6f828574fbc975a896b25bb011e/uploads/"
UK_DME_EMPTY_MARKER = re.compile(r"sorry,\s+no\s+notice\s+matched\s+this\s+category", re.I)

GMC_ALMORA_SOURCE = "gmc-almora"
GMC_ALMORA_ORIGIN = "https://ssjgimsralmora.org"
GMC_ALMORA_URL = f"{GMC_ALMORA_ORIGIN}/tenders.html"
GMC_ALMORA_HOSTS = frozenset({"ssjgimsralmora.org", "www.ssjgimsralmora.org"})
GMC_ALMORA_UPLOAD_PREFIX = "/assets/admin/uploads/"

VCSG_SRINAGAR_SOURCE = "gmc-srinagar-garhwal"
VCSG_SRINAGAR_ORIGIN = "https://vcsgsrinagar.org"
VCSG_SRINAGAR_URL = f"{VCSG_SRINAGAR_ORIGIN}/"
VCSG_SRINAGAR_HOSTS = frozenset({"vcsgsrinagar.org", "www.vcsgsrinagar.org"})
VCSG_SRINAGAR_UPLOAD_PREFIX = "/p-contents/uploads/"

INLINE_DEADLINE_RE = re.compile(
    r"\b(?:till|upto|up\s+to|last\s+date(?:\s+of\s+submission)?|closing\s+date|due\s+date|by)"
    r"[\s:,-]+(\d{1,2})[./-](\d{1,2})[./-](20\d{2})\b",
    re.I,
)
INLINE_DATED_RE = re.compile(
    r"\b(?:dated|date|on|held\s+on)[\s:,-]+(\d{1,2})[./-](\d{1,2})[./-](20\d{2})\b",
    re.I,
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
    if not cleaned or cleaned.lower() in {"null", "-", "--", "na", "n/a"}:
        return None
    for fmt in formats:
        parsed = listed_date(cleaned, fmt)
        if parsed:
            return parsed
    return None


def _extract_inline_date(text: str, pattern: re.Pattern[str]) -> tuple[str | None, str | None]:
    match = pattern.search(text or "")
    if not match:
        return None, None
    day, month, year = match.groups()
    raw = f"{int(day):02d}-{int(month):02d}-{year}"
    parsed = listed_date(raw, "%d-%m-%Y")
    return parsed, raw if parsed else None


# ==============================================================================
# 1. Department of Medical Education, Uttarakhand (S3WaaS Active + Past Tenders)
# ==============================================================================

def uk_dme_document_route(value: str) -> tuple[str, str] | None:
    """Strictly validate Uttarakhand DME first-party S3WaaS document URLs (bucket-pinned)."""
    if not isinstance(value, str) or len(value) > 1600:
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.netloc.lower() != UK_DME_CDN_HOST
        or parsed.query
        or parsed.fragment
    ):
        return None
    path = unquote(parsed.path, errors="replace")
    if not _validate_clean_path(path):
        return None
    if not path.startswith(UK_DME_BUCKET_PREFIX):
        return None
    suffix = path.removeprefix(UK_DME_BUCKET_PREFIX)
    if not re.fullmatch(r"20\d{2}/(?:0[1-9]|1[0-2])/[^/]{1,240}\.(?:pdf|docx?|xlsx?)", suffix, re.I):
        return None
    ext = _extract_extension(path)
    if not ext:
        return None
    return urlunsplit(("https", UK_DME_CDN_HOST, quote(path, safe="/+&()_-.~"), "", "")), ext


def parse_uk_dme(html: str, page: PageSpec) -> list[dict]:
    table = LabeledTable("uk-dme-tenders", match_classes={"data-table-1"})
    table.feed(html)
    table.close()
    if not table.closed or not table.rows:
        if UK_DME_EMPTY_MARKER.search(html):
            return []
        raise ValueError("The Uttarakhand Medical Education tender table is missing or its structure changed.")
    if tuple(c.text for c in table.rows[0]) != UK_DME_HEADERS:
        raise ValueError("The Uttarakhand Medical Education tender table headers changed.")

    notices = []
    seen: set[str] = set()
    for row in table.rows[1:]:
        if len(row) != len(UK_DME_HEADERS) or not row[0].text.isdecimal() or not row[1].text:
            raise ValueError("A Uttarakhand Medical Education tender row has an unexpected layout.")
        title = row[1].text
        desc = row[2].text
        combined = (
            f"{title} — {desc}"
            if desc and desc.lower() not in title.lower() and desc.lower() != "tender"
            else title
        )
        if excluded_institution(combined):
            continue

        docs: list[tuple[str, str, str]] = []
        unknown = 0
        for href in dict.fromkeys(row[5].links):
            route = uk_dme_document_route(urljoin(page.url, href))
            if route:
                label = table.labels.get((id(row[5]), href)) or "Additional listed document"
                docs.append((route[0], route[1], label))
            else:
                unknown += 1
        primary = next((u for u, ext, _ in docs if ext == "pdf"), docs[0][0] if docs else None)
        start_date = _parse_date_multi(row[3].text, ("%d/%m/%Y", "%d-%m-%Y"))
        end_date = _parse_date_multi(row[4].text, ("%d/%m/%Y", "%d-%m-%Y"))
        if start_date and end_date and end_date < start_date:
            end_date = None

        key = stable_hash(UK_DME_SOURCE, primary or "", title, row[3].text)
        if key in seen:
            continue
        seen.add(key)
        supplemental = _is_supplemental(combined)
        usable = bool(primary) and not supplemental and not _is_non_acquisition(combined)
        classification_title = ACCESSORY_ONLY.sub("", combined)
        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": extract_official_reference(combined),
            "listing_title": combined,
            "listing_section": "archive" if page.key == "past-tenders" else "active",
            "url": primary or page.url,
            "linked_notices": [
                {"label": label if label.lower() != "view" else "Additional listed document", "url": u}
                for u, _, label in docs
                if u != primary
            ],
            "unreviewed_related_count": unknown,
            "listed_start_date": start_date,
            "listed_end_date": end_date,
            "listed_end_date_text": row[4].text or None,
            **equipment_signals(classification_title, usable),
        })
    return notices


class UttarakhandMedicalEducationAdapter(InstitutionalListingAdapter):
    auto_documents = True
    document_hosts = (UK_DME_CDN_HOST,)
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")

    def plan(self) -> list[PageSpec]:
        return [self.pages[0]]

    def plan_deep(self) -> list[PageSpec]:
        return list(self.pages)

    def document_route(self, value: str) -> tuple[str, str] | None:
        return uk_dme_document_route(value)


# ==============================================================================
# 2. GMC Almora (SSJGIMSR Almora /tenders.html)
# ==============================================================================

def gmc_almora_document_route(value: str) -> tuple[str, str] | None:
    """Strictly validate first-party SSJGIMSR Almora upload links (HTTPS enforced)."""
    if not isinstance(value, str) or len(value) > 1600:
        return None
    cleaned = value.strip()
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return None
    host = parsed.netloc.lower()
    if parsed.scheme not in {"https", "http"} or host not in GMC_ALMORA_HOSTS or parsed.query or parsed.fragment:
        return None
    path = unquote(parsed.path, errors="replace")
    if not _validate_clean_path(path):
        return None
    if not path.startswith(GMC_ALMORA_UPLOAD_PREFIX):
        return None
    suffix = path.removeprefix(GMC_ALMORA_UPLOAD_PREFIX)
    if not re.fullmatch(r"[^/]{1,240}\.(?:pdf|docx?|xlsx?)", suffix, re.I):
        return None
    ext = _extract_extension(path)
    if not ext:
        return None
    return urlunsplit(("https", "ssjgimsralmora.org", quote(path, safe="/+&()_-.~"), "", "")), ext


class _AlmoraBodyLinksParser(HTMLParser):
    """Extract anchor entries strictly inside ``div.cms-content-body``."""

    def __init__(self):
        super().__init__()
        self.found_container = False
        self._container_depth = 0
        self._active_href: str | None = None
        self._active_text: list[str] = []
        self.items: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        attr_map = dict(attrs)
        if tag == "div":
            if self._container_depth > 0:
                self._container_depth += 1
            else:
                classes = set((attr_map.get("class") or "").split())
                if "cms-content-body" in classes:
                    self.found_container = True
                    self._container_depth = 1
        elif tag == "a" and self._container_depth > 0 and attr_map.get("href"):
            self._active_href = attr_map["href"].strip()
            self._active_text = []

    def handle_data(self, data):
        if self._active_href is not None:
            self._active_text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._active_href is not None:
            text = " ".join("".join(self._active_text).split())
            if text:
                self.items.append((self._active_href, text))
            self._active_href = None
            self._active_text = []
        elif tag == "div" and self._container_depth > 0:
            self._container_depth -= 1


def parse_gmc_almora(html: str, page: PageSpec) -> list[dict]:
    parser = _AlmoraBodyLinksParser()
    parser.feed(html)
    parser.close()
    if not parser.found_container:
        raise ValueError("The SSJGIMSR Almora tenders content container is missing or changed.")

    notices = []
    seen: set[str] = set()
    for href, title in parser.items:
        if excluded_institution(title):
            continue
        resolved = urljoin(page.url, href)
        route = gmc_almora_document_route(resolved)
        primary = route[0] if route else None
        unknown = 0 if route else 1
        key = stable_hash(GMC_ALMORA_SOURCE, primary or title)
        if key in seen:
            continue
        seen.add(key)

        end_date, end_text = _extract_inline_date(title, INLINE_DEADLINE_RE)
        supplemental = _is_supplemental(title)
        usable = bool(primary) and not supplemental and not _is_non_acquisition(title)
        classification_title = ACCESSORY_ONLY.sub("", title)
        notice = {
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": extract_official_reference(title),
            "listing_title": title,
            "url": primary or page.url,
            "linked_notices": [],
            "unreviewed_related_count": unknown,
            **equipment_signals(classification_title, usable),
        }
        if end_date:
            notice["listed_end_date"] = end_date
            notice["listed_end_date_text"] = end_text
        notices.append(notice)
    return notices


class GMCAlmoraAdapter(InstitutionalListingAdapter):
    auto_documents = True
    document_hosts = ("ssjgimsralmora.org", "www.ssjgimsralmora.org")
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx")

    def document_route(self, value: str) -> tuple[str, str] | None:
        return gmc_almora_document_route(value)


# ==============================================================================
# 3. GMC Srinagar Garhwal (VCSG Institute Recent Updates Board)
# ==============================================================================

def vcsg_srinagar_document_route(value: str) -> tuple[str, str] | None:
    """Strictly validate first-party VCSG Srinagar Garhwal upload URLs."""
    if not isinstance(value, str) or len(value) > 1600:
        return None
    cleaned = value.strip()
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return None
    host = parsed.netloc.lower()
    if parsed.scheme != "https" or host not in VCSG_SRINAGAR_HOSTS or parsed.query or parsed.fragment:
        return None
    path = unquote(parsed.path, errors="replace")
    if not _validate_clean_path(path):
        return None
    if not path.startswith(VCSG_SRINAGAR_UPLOAD_PREFIX):
        return None
    suffix = path.removeprefix(VCSG_SRINAGAR_UPLOAD_PREFIX)
    if not re.fullmatch(r"[^/]{1,240}\.(?:pdf|docx?|xlsx?|jpe?g|png)", suffix, re.I):
        return None
    ext = _extract_extension(path, ALLOWED_MEDIA_DOC_EXTENSIONS)
    if not ext:
        return None
    return urlunsplit(("https", "vcsgsrinagar.org", quote(path, safe="/+&()_-.~"), "", "")), ext


class _VCSGUpdatesParser(HTMLParser):
    """Extract ``li.list-group-item > a`` entries from VCSG Srinagar's Recent Updates board."""

    def __init__(self):
        super().__init__()
        self.found_board = False
        self._ul_depth = 0
        self._in_li = False
        self._active_href: str | None = None
        self._active_text: list[str] = []
        self.items: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        attr_map = dict(attrs)
        classes = set((attr_map.get("class") or "").split())
        if tag == "ul":
            if self._ul_depth > 0:
                self._ul_depth += 1
            elif {"list-group", "list-group-flush"} <= classes:
                self.found_board = True
                self._ul_depth = 1
        elif tag == "li" and self._ul_depth == 1 and "list-group-item" in classes:
            self._in_li = True
        elif tag == "a" and self._in_li and attr_map.get("href"):
            self._active_href = attr_map["href"].strip()
            self._active_text = []

    def handle_data(self, data):
        if self._active_href is not None:
            self._active_text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._active_href is not None:
            text = " ".join("".join(self._active_text).split())
            if text:
                self.items.append((self._active_href, text))
            self._active_href = None
            self._active_text = []
        elif tag == "li" and self._in_li:
            self._in_li = False
        elif tag == "ul" and self._ul_depth > 0:
            self._ul_depth -= 1


def parse_vcsg_srinagar(html: str, page: PageSpec) -> list[dict]:
    parser = _VCSGUpdatesParser()
    parser.feed(html)
    parser.close()
    if not parser.found_board or not parser.items:
        raise ValueError("The VCSG Srinagar Garhwal Recent Updates notice board is missing or empty.")

    notices = []
    seen: set[str] = set()
    for href, title in parser.items:
        if excluded_institution(title):
            continue
        route = vcsg_srinagar_document_route(urljoin(page.url, href))
        primary = route[0] if route else None
        unknown = 0 if route else 1
        key = stable_hash(VCSG_SRINAGAR_SOURCE, primary or title)
        if key in seen:
            continue
        seen.add(key)

        end_date, end_text = _extract_inline_date(title, INLINE_DEADLINE_RE)
        doc_date, _ = _extract_inline_date(title, INLINE_DATED_RE)
        supplemental = _is_supplemental(title)
        usable = bool(primary) and not supplemental and not _is_non_acquisition(title)
        classification_title = ACCESSORY_ONLY.sub("", title)
        notice = {
            "key": key,
            "kind": "supplemental" if supplemental else "tender",
            "reference": extract_official_reference(title),
            "listing_title": title,
            "url": primary or page.url,
            "linked_notices": [],
            "unreviewed_related_count": unknown,
            **equipment_signals(classification_title, usable),
        }
        if end_date:
            notice["listed_end_date"] = end_date
            notice["listed_end_date_text"] = end_text
        if doc_date:
            notice["listed_document_date"] = doc_date
        notices.append(notice)
    return notices


class GMCSrinagarGarhwalAdapter(InstitutionalListingAdapter):
    auto_documents = True
    document_hosts = ("vcsgsrinagar.org", "www.vcsgsrinagar.org")
    document_extensions = ("pdf", "doc", "docx", "xls", "xlsx", "jpg", "jpeg", "png")

    def document_route(self, value: str) -> tuple[str, str] | None:
        return vcsg_srinagar_document_route(value)


# ==============================================================================
# Exported Adapter Instances
# ==============================================================================

UK_DME_ADAPTER = UttarakhandMedicalEducationAdapter(
    UK_DME_SOURCE,
    (
        PageSpec("tenders", 1, UK_DME_ACTIVE_URL),
        PageSpec("past-tenders", 2, UK_DME_ARCHIVE_URL),
    ),
    parse_uk_dme,
    "uk-dme-tenders-v1",
    "Department of Medical Education, Uttarakhand S3WaaS public tenders table "
    "(/notice-category/tenders/ in Quick, plus /past-notices/tenders/ in Deep) with "
    "bucket-pinned first-party S3WaaS PDF attachments. Uttarakhand eTenders and GeM "
    "separately publish state medical-education bids.",
)

GMC_ALMORA_ADAPTER = GMCAlmoraAdapter(
    GMC_ALMORA_SOURCE,
    (PageSpec("tenders", 1, GMC_ALMORA_URL),),
    parse_gmc_almora,
    "gmc-almora-tenders-v1",
    "SSJGIMSR (Government Medical College), Almora public tenders page (/tenders.html) "
    "and first-party /assets/admin/uploads/ PDF notices. Uttarakhand eTenders and GeM "
    "separately publish college equipment bids.",
)

GMC_SRINAGAR_GARHWAL_ADAPTER = GMCSrinagarGarhwalAdapter(
    VCSG_SRINAGAR_SOURCE,
    (PageSpec("recent-updates", 1, VCSG_SRINAGAR_URL),),
    parse_vcsg_srinagar,
    "vcsg-srinagar-updates-v1",
    "VCSG Government Institute of Medical Science and Research, Srinagar Garhwal public "
    "Recent Updates notice board (vcsgsrinagar.org/) and first-party /p-contents/uploads/ "
    "documents. Uttarakhand eTenders and GeM separately publish major equipment bids.",
)

UTTARAKHAND_HP_ADAPTERS: dict[str, SourceAdapter] = {
    UK_DME_ADAPTER.source: UK_DME_ADAPTER,
    GMC_ALMORA_ADAPTER.source: GMC_ALMORA_ADAPTER,
    GMC_SRINAGAR_GARHWAL_ADAPTER.source: GMC_SRINAGAR_GARHWAL_ADAPTER,
}

__all__ = [
    "GMCAlmoraAdapter",
    "GMCSrinagarGarhwalAdapter",
    "GMC_ALMORA_ADAPTER",
    "GMC_SRINAGAR_GARHWAL_ADAPTER",
    "UK_DME_ADAPTER",
    "UTTARAKHAND_HP_ADAPTERS",
    "UttarakhandMedicalEducationAdapter",
    "gmc_almora_document_route",
    "parse_gmc_almora",
    "parse_uk_dme",
    "parse_vcsg_srinagar",
    "uk_dme_document_route",
    "vcsg_srinagar_document_route",
]
