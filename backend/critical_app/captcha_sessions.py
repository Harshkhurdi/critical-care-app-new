"""Interactive headed-Chromium CAPTCHA session bootstrap and click-to-retry handoff.

Non-negotiable policy invariants:
1. Human-only CAPTCHA solving: this module NEVER reads, OCRs, solves, or auto-fills CAPTCHA fields.
2. Fresh root bootstrap: ALWAYS opens the portal's clean root/home `entry_url` FIRST to obtain a
   fresh session cookie (JSESSIONID / CSRF / GePNIC 2X), THEN navigates in-session via portal links
   to the live CAPTCHA form. NEVER calls page.goto() on a stale session-bound deep URL.
3. Ephemeral memory-only cookies: session cookies stay strictly inside the live browser context
   or an ephemeral in-memory CookieJar during retry. Cookies are NEVER written to disk, DB, git,
   or log output.
4. Graceful degradation: reports `browser_unavailable` cleanly if Playwright/Chromium is absent.
"""

from __future__ import annotations

import atexit
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
from http.cookiejar import Cookie, CookieJar
import logging
import queue
import re
import threading
from time import monotonic
from typing import Any, Callable, Protocol
from urllib.parse import urljoin, urlsplit, urlunsplit
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from critical_app.adapters.browser_fetch import (
    BROWSER_USER_AGENT,
    chromium_availability,
    ensure_playwright_env,
    is_chromium_available,
)
from critical_app.adapters.institutional_candidates import equipment_signals
from critical_app.adapters.listings import ListingAdapter, stable_hash
from critical_app.adapters.nic_organisations import (
    ORGANISATION_ALIASES,
    ORGANISATIONS,
    SESSION_EXPIRED_MARKERS,
    parse_organisation_notices,
)
from critical_app.adapters.nic_portal import (
    CLOSING_KEY,
    GEPNIC2X_PORTALS,
    PORTALS,
    WEEK_KEY,
    build_captcha_target_context,
    clean_portal_entry_url,
    parse_closing,
    parse_nic_home,
)
from critical_app.adapters.nic_tender_fields import TENDER_LABEL, listed_datetime
from critical_app.adapters.public_http import has_captcha, is_waf_block_html
from critical_app.adapters.punjab_institutions import extract_official_reference
from critical_app.adapters.tables import Cell
from critical_app.adapters.types import FetchedPage, FetchError, PageSpec, PersistedPage
from critical_app.scans import ScanConflict, ScanMissing, adapters, assistance_tasks, event, transaction
from critical_app.scans_worker import _has_captcha_session_columns, commit_assisted_page

log = logging.getLogger(__name__)

router = APIRouter()

MAX_CONCURRENT_SESSIONS = 2
IDLE_TIMEOUT_SECONDS = 600.0
POLL_INTERVAL_SECONDS = 1.5
BOOTSTRAP_WAIT_SECONDS = 25.0
RETRY_WAIT_SECONDS = 25.0

SESSION_STATES = frozenset({
    "open",
    "bootstrapping",
    "awaiting_captcha",
    "retrying",
    "resolved",
    "retry_failed",
    "captcha_rejected",
    "browser_unavailable",
})

INVALID_CAPTCHA_MARKERS = re.compile(
    r"\binvalid\s+captcha\b|\bincorrect\s+captcha\b|\bwrong\s+captcha\b"
    r"|\bcaptcha\s+(?:does\s+not\s+match|mismatch|expired|invalid|incorrect)\b"
    r"|\benter\s+(?:a\s+)?valid\s+captcha\b|\bplease\s+enter\s+correct\s+captcha\b",
    re.I,
)
RESULTS_HEADER_MARKERS = (
    "e-published date",
    "closing date",
    "bid submission closing date",
    "title and ref.no",
    "organisation chain",
    "tender title",
)
GEPNIC2X_SPA_MARKERS = ("nggepnic_home_service", "v-application", "floaty-links-text", "tendersbyclosingdate")
SESSION_BOUND_QUERY_KEYS = frozenset({"session", "sp", "component", "jsessionid"})

# Clean session-safe institutional entry URLs & metadata for WAF/robots-gated Group B portals
# where compliant headless Chromium receives HTTP 403 or F5 BIG-IP ASM rejection on /robots.txt.
# Operators can open these in a visible headed browser window, complete any verification in person,
# and inspect or capture notices cleanly with strictly memory-only cookies.
ASSISTED_INSTITUTIONAL_PORTALS: dict[str, dict[str, Any]] = {
    "gmch-sector32": {
        "entry_url": "https://gmch.gov.in/",
        "display_name": "GMCH Sector 32, Chandigarh",
        "block_reason": "gmch.gov.in/robots.txt returns HTTP 403 ACCESS_DENIED to compliant headless requests.",
        "tenders_nav_hints": ("Public Notices", "Tenders", "Tender", "Procurement"),
        "indirect_sources": ("chandigarh-etenders", "gem"),
        "use_chromium_default_ua": True,
    },
    "tmc": {
        "entry_url": "https://tmc.gov.in/m_events/Events/Tenders",
        "display_name": "Tata Memorial Centre (TMC)",
        "block_reason": "tmc.gov.in/robots.txt returns an F5 BIG-IP ASM WAF block ('Request Rejected').",
        "tenders_nav_hints": ("Tenders", "Tender"),
        "indirect_sources": ("cppp", "gem"),
        "use_chromium_default_ua": True,
    },
    "hbch-punjab": {
        "entry_url": "https://tmc.gov.in/m_events/Events/Tenders",
        "portal_home_url": "https://hbchs.tmc.gov.in/",
        "display_name": "Homi Bhabha Cancer Hospital & Research Centre (Sangrur / New Chandigarh)",
        "block_reason": (
            "hbchs.tmc.gov.in routes its Tenders link to tmc.gov.in/m_events/Events/Tenders, where "
            "tmc.gov.in/robots.txt returns an F5 BIG-IP ASM WAF block; hbchrcm.tmc.gov.in has no tender pages."
        ),
        "tenders_nav_hints": ("Tenders", "Tender"),
        "scope_filter_hint": "HBCH&RC New Chandigarh (Mullanpur) / Sangrur, Punjab",
        "indirect_sources": ("cppp", "gem"),
        "use_chromium_default_ua": True,
    },
    "nhm-himachal": {
        "entry_url": "https://nhm.hp.gov.in/",
        "display_name": "National Health Mission, Himachal Pradesh",
        "block_reason": "nhm.hp.gov.in/robots.txt returns HTTP 403 ACCESS_DENIED to compliant headless requests.",
        "tenders_nav_hints": ("Tenders", "Tender"),
        "indirect_sources": ("hp-etenders", "gem"),
        "use_chromium_default_ua": True,
    },
    "himachal-district-hospitals": {
        "entry_url": "https://dduzhshimla.hp.gov.in/",
        "display_name": "Himachal Pradesh District Hospitals (DDU Zonal Hospital Shimla)",
        "block_reason": "dduzhshimla.hp.gov.in/robots.txt returns HTTP 403 ACCESS_DENIED to compliant headless requests.",
        "tenders_nav_hints": ("Tenders", "Notices & Tenders", "Notices"),
        "indirect_sources": ("hp-etenders", "hll", "gem"),
        "use_chromium_default_ua": True,
    },
    "defence-eproc": {
        "entry_url": "https://defproc.gov.in/nicgep/app",
        "display_name": "Defence eProcurement",
        "block_reason": (
            "defproc.gov.in requires interactive CAPTCHA and a live human browser session "
            "for tender search and notice retrieval."
        ),
        "tenders_nav_hints": (
            "Tenders by Closing Date",
            "Active Tenders",
            "Latest Active Tenders",
            "Tenders",
        ),
        "indirect_sources": ("cppp", "gem"),
        "use_chromium_default_ua": True,
        "portal_kind": "nic_gepnic",
        "error_code": "CAPTCHA_REQUIRED",
    },
}

ASSISTED_INSTITUTIONAL_ENTRY_URLS: dict[str, str] = {
    source_key: meta["entry_url"] for source_key, meta in ASSISTED_INSTITUTIONAL_PORTALS.items()
}


def list_assisted_institutional_portals() -> list[dict[str, Any]]:
    """Return metadata for WAF/robots-gated institutional portals supporting on-demand interactive handoff."""
    return [
        {
            "source_key": source_key,
            "name": meta["display_name"],
            "entry_url": meta["entry_url"],
            "portal_home_url": meta.get("portal_home_url"),
            "indirect_sources": list(meta["indirect_sources"]),
            "reason": meta["block_reason"],
        }
        for source_key, meta in ASSISTED_INSTITUTIONAL_PORTALS.items()
    ]

# Disjoint partitioning scope between hbch-punjab (Sangrur / New Chandigarh Mullanpur) and central tmc.
HBCH_PUNJAB_SCOPE = re.compile(
    r"(?<![a-z0-9])(?:hbch[\s_-]*&?[\s_-]*rc[\s/_,-]*(?:nc|new[\s_-]+chandigarh|mullanpur|sangrur|mohali|punjab)|"
    r"tmc[/,_ -]+hbch&?rc[/,_ -]+nc|"
    r"homi[\s_-]+bhabha[\s_-]+cancer[\s_-]+hospital.{0,60}(?:sangrur|mullanpur|new[\s_-]+chandigarh|mohali|punjab)|"
    r"sangrur|mullanpur|new[\s_-]+chandigarh)(?![a-z0-9])",
    re.I,
)
_INSTITUTIONAL_DOC_EXT = re.compile(r"\.(?:pdf|docx?|xlsx?|jpe?g|png)$", re.I)
_INSTITUTIONAL_TENDER_CUE = re.compile(
    r"\b(?:tender|e-?tender|nit|niq|rfp|eoi|quotation|corrigendum|addendum|bid|procurement|supply|equipment)\b",
    re.I,
)


def is_hbch_punjab_notice(text: str) -> bool:
    """Return True when a TMC tender title/reference belongs to HBCH&RC Sangrur or New Chandigarh (Mullanpur)."""
    return bool(text and HBCH_PUNJAB_SCOPE.search(text))


def resolve_assisted_entry_url(source_key: str, fallback_url: str | None = None) -> str:
    """Return the clean session-safe entry URL for either a WAF-gated institutional portal or an NIC portal."""
    if source_key in ASSISTED_INSTITUTIONAL_ENTRY_URLS:
        return ASSISTED_INSTITUTIONAL_ENTRY_URLS[source_key]
    return clean_portal_entry_url(source_key, fallback_url)


def build_assisted_target_context(
    source_key: str,
    page_key: str,
    page_number: int | None = None,
    *,
    url: str | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    """Build structured interactive handoff metadata for institutional WAF portals or NIC CAPTCHA tasks."""
    meta = ASSISTED_INSTITUTIONAL_PORTALS.get(source_key)
    if meta is not None:
        context: dict[str, Any] = {
            "source_key": source_key,
            "page_key": page_key,
            "page_number": page_number,
            "target_kind": "institutional_waf_handoff",
            "entry_url": meta["entry_url"],
            "display_name": meta["display_name"],
            "block_reason": meta["block_reason"],
            "tenders_nav_hints": list(meta["tenders_nav_hints"]),
            "indirect_sources": list(meta["indirect_sources"]),
            "description": (
                f"Interactive headed-browser handoff for {meta['display_name']}. "
                "Complete any portal verification in person, navigate to the official tenders listing, "
                "then click Retry to capture verified entries or import evidence manually."
            ),
            "reason": reason or meta["block_reason"],
        }
        if meta.get("portal_home_url"):
            context["portal_home_url"] = meta["portal_home_url"]
        if meta.get("scope_filter_hint"):
            context["scope_filter_hint"] = meta["scope_filter_hint"]
        return context
    return build_captcha_target_context(
        source_key,
        page_key,
        page_number,
        url=url,
        reason=reason,
    )


class SessionConflict(Exception):
    """Raised when session limits or state rules prevent launching/retrying."""


class SessionMissing(Exception):
    """Raised when the requested assistance task does not exist."""


class EmptyBody(BaseModel):
    pass


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_or_none(value: datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return value.isoformat()


def is_stale_session_bound_url(url: str) -> bool:
    """Return True if a URL carries Tapestry/NIC session-bound query parameters."""
    if not url:
        return False
    lower = url.lower()
    if "jsessionid=" in lower or "session=t" in lower:
        return True
    parsed = urlsplit(url)
    if not parsed.query:
        return False
    for pair in parsed.query.split("&"):
        key = pair.split("=", 1)[0].strip().lower()
        if key in SESSION_BOUND_QUERY_KEYS or key == "page" and "frontend" in pair.lower():
            return True
    return False


def build_ephemeral_cookie_jar(playwright_cookies: list[dict[str, Any]]) -> CookieJar:
    """Copy browser cookies strictly into an ephemeral in-memory CookieJar (never persisted)."""
    jar = CookieJar()
    for raw in playwright_cookies:
        name = str(raw.get("name") or "")
        value = str(raw.get("value") or "")
        domain = str(raw.get("domain") or "")
        if not name or not domain:
            continue
        path = str(raw.get("path") or "/")
        secure = bool(raw.get("secure", False))
        expires_raw = raw.get("expires")
        expires = int(expires_raw) if isinstance(expires_raw, (int, float)) and expires_raw > 0 else None
        cookie = Cookie(
            version=0,
            name=name,
            value=value,
            port=None,
            port_specified=False,
            domain=domain,
            domain_specified=bool(domain),
            domain_initial_dot=domain.startswith("."),
            path=path,
            path_specified=True,
            secure=secure,
            expires=expires,
            discard=expires is None,
            comment=None,
            comment_url=None,
            rest={},
            rfc2109=False,
        )
        jar.set_cookie(cookie)
    return jar


# --- DOM State Detection & Post-CAPTCHA Table Extraction ---


def detect_captcha_page_state(
    html: str,
    *,
    baseline_fingerprint: str | None = None,
    target_kind: str | None = None,
    source_key: str = "",
) -> str:
    """Classify a live browser page into session_expired | captcha_rejected | results_ready | awaiting_captcha."""
    if SESSION_EXPIRED_MARKERS.search(html):
        return "session_expired"
    if INVALID_CAPTCHA_MARKERS.search(html):
        return "captcha_rejected"
    if is_waf_block_html(html):
        return "awaiting_captcha"

    lower = html.lower()
    captcha_present = has_captcha(html) or bool(
        re.search(r'<input\b[^>]*(?:id|name|placeholder)=["\'][^"\']*captcha[^"\']*["\']', html, re.I)
    )
    has_results_headers = sum(1 for marker in RESULTS_HEADER_MARKERS if marker in lower) >= 2
    has_no_tenders = bool(re.search(r"no\s+tenders?\s+found|no\s+records?\s+found|no\s+data\s+available", html, re.I))
    current_fp = sha256(html.encode("utf-8", errors="replace")).hexdigest()
    changed_from_baseline = baseline_fingerprint is not None and current_fp != baseline_fingerprint

    if has_results_headers and _extract_generic_nic_table_rows(html):
        if not captcha_present or changed_from_baseline:
            return "results_ready"

    if (
        not captcha_present
        and (ASSISTED_INSTITUTIONAL_PORTALS.get(source_key) or {}).get("portal_kind") == "nic_gepnic"
    ):
        try:
            if parse_nic_home(html, PageSpec("latest-home", 1, resolve_assisted_entry_url(source_key))):
                return "results_ready"
        except ValueError:
            pass

    if target_kind == "institutional_waf_handoff" and not captcha_present:
        if _extract_institutional_handoff_notices(html, source_key=source_key, base_url=""):
            return "results_ready"

    if has_no_tenders and not captcha_present:
        return "results_ready"

    if captcha_present:
        return "awaiting_captcha"
    return "awaiting_captcha"


class _AnyTableParser(HTMLParser):
    """Collect rows from every <table> on the page (including nested layout tables)."""

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[Cell]]] = []
        self._stack: list[dict[str, Any]] = []

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._stack.append({"rows": [], "row": None, "cell": None})
            return
        if not self._stack:
            return
        frame = self._stack[-1]
        if tag == "tr":
            frame["row"] = []
            frame["cell"] = None
        elif tag in {"td", "th"} and frame["row"] is not None:
            frame["cell"] = Cell()
        elif tag == "a" and frame["cell"] is not None:
            href = dict(attrs).get("href")
            if href:
                frame["cell"].links.append(href)
        elif tag == "br" and frame["cell"] is not None:
            frame["cell"].parts.append(" ")

    def handle_data(self, data):
        if self._stack and self._stack[-1]["cell"] is not None:
            self._stack[-1]["cell"].parts.append(data)

    def handle_endtag(self, tag):
        if not self._stack:
            return
        if tag == "table":
            frame = self._stack.pop()
            if frame["cell"] is not None and frame["row"] is not None:
                frame["row"].append(frame["cell"])
            if frame["row"]:
                frame["rows"].append(frame["row"])
            if frame["rows"]:
                self.tables.append(frame["rows"])
            return
        frame = self._stack[-1]
        if tag in {"td", "th"} and frame["row"] is not None and frame["cell"] is not None:
            frame["row"].append(frame["cell"])
            frame["cell"] = None
        elif tag == "tr" and frame["row"] is not None:
            if frame["cell"] is not None:
                frame["row"].append(frame["cell"])
                frame["cell"] = None
            frame["rows"].append(frame["row"])
            frame["row"] = None


def _extract_generic_nic_table_rows(html: str) -> list[dict]:
    """Parse tender listing rows from either legacy NIC or GePNIC 2X post-CAPTCHA result tables."""
    parser = _AnyTableParser()
    parser.feed(html)
    parser.close()

    extracted: list[dict] = []
    for table in parser.tables:
        if len(table) < 2:
            continue
        header_row_idx = None
        header_cells: list[str] = []
        title_idx = None
        closing_idx = None
        for idx in range(min(3, len(table) - 1)):
            candidate_headers = [cell.text.strip().lower() for cell in table[idx]]
            if not candidate_headers:
                continue
            cand_title = next(
                (i for i, h in enumerate(candidate_headers) if "title" in h or "ref.no" in h or "tender id" in h),
                None,
            )
            cand_closing = next(
                (i for i, h in enumerate(candidate_headers) if "closing" in h),
                None,
            )
            if cand_title is not None and cand_closing is not None:
                header_row_idx = idx
                header_cells = candidate_headers
                title_idx = cand_title
                closing_idx = cand_closing
                break
        if header_row_idx is None or title_idx is None or closing_idx is None:
            continue
        pub_idx = next((i for i, h in enumerate(header_cells) if "published" in h), None)
        open_idx = next((i for i, h in enumerate(header_cells) if "opening" in h), None)
        org_idx = next((i for i, h in enumerate(header_cells) if "organisation" in h or "organization" in h), None)
        ref_idx = next((i for i, h in enumerate(header_cells) if "reference" in h and i != title_idx), None)

        for row in table[header_row_idx + 1:]:
            if len(row) <= max(title_idx, closing_idx):
                continue
            raw_title_cell = row[title_idx].text.strip()
            if not raw_title_cell:
                continue
            closing_dt = listed_datetime(row[closing_idx].text.strip())
            published_dt = listed_datetime(row[pub_idx].text.strip()) if pub_idx is not None and pub_idx < len(row) else None
            opening_dt = listed_datetime(row[open_idx].text.strip()) if open_idx is not None and open_idx < len(row) else None
            if closing_dt is None and opening_dt is None:
                continue

            title = raw_title_cell
            reference = None
            issuer_id = None
            if match := TENDER_LABEL.fullmatch(raw_title_cell):
                title, listed_ref, issuer_id = (part.strip() for part in match.groups())
                reference = issuer_id or listed_ref or None
            else:
                title = re.sub(r"^[0-9]+\.\s*", "", raw_title_cell)
                listed_ref = row[ref_idx].text.strip() if ref_idx is not None and ref_idx < len(row) else None
                reference = listed_ref or None

            org_chain = row[org_idx].text.strip() if org_idx is not None and org_idx < len(row) else None
            extracted.append({
                "title": title,
                "reference": reference,
                "listed_reference": listed_ref if match else reference,
                "issuer_id": issuer_id,
                "organisation": org_chain,
                "published": published_dt,
                "closing": closing_dt,
                "opening": opening_dt,
            })
        if extracted:
            break
    return extracted


def _extract_institutional_handoff_notices(
    html: str,
    *,
    source_key: str,
    base_url: str,
) -> list[dict]:
    """Extract factual tender notices from a human-verified institutional portal page.

    Applies strict disjoint partitioning when source_key is 'hbch-punjab' vs 'tmc' so the shared
    tmc.gov.in tenders register never double-counts Punjab HBCH&RC tenders under central TMC.
    """
    if not html or is_waf_block_html(html) or has_captcha(html):
        return []

    parser = _AnyTableParser()
    parser.feed(html)
    parser.close()

    base_host = (urlsplit(base_url).hostname or "").strip().lower() if base_url else ""
    notices: list[dict] = []
    seen_keys: set[str] = set()

    def _same_origin_url(href: str) -> str | None:
        raw = (href or "").strip()
        if not raw or raw.lower().startswith(("javascript:", "mailto:", "tel:", "#")):
            return None
        resolved = urljoin(base_url, raw) if base_url else raw
        parsed = urlsplit(resolved)
        if parsed.scheme.lower() not in {"http", "https"}:
            return None
        host = (parsed.hostname or "").strip().lower()
        if base_host and host and host != base_host:
            return None
        return urlunsplit(("https", parsed.netloc.lower(), parsed.path, parsed.query, ""))

    def _passes_tmc_partition(text: str) -> bool:
        if source_key == "hbch-punjab":
            return is_hbch_punjab_notice(text)
        if source_key == "tmc":
            return not is_hbch_punjab_notice(text)
        return True

    # 1. Extract structured tender rows from HTML tables on the verified page.
    for table in parser.tables:
        if len(table) < 2:
            continue
        header_cells = [cell.text.strip().lower() for cell in table[0]]
        if not any(
            any(tok in h for tok in ("tender", "description", "title", "subject", "notice", "nit", "rfp"))
            for h in header_cells
        ):
            continue
        title_idx = next(
            (i for i, h in enumerate(header_cells) if any(tok in h for tok in ("title", "description", "subject", "tender", "notice"))),
            0,
        )
        for row in table[1:]:
            if len(row) <= title_idx:
                continue
            row_text = " ".join(c.text.strip() for c in row if c.text.strip())
            title = " ".join(row[title_idx].text.split())
            if not title or len(title) < 6:
                continue
            doc_url = None
            for cell in row:
                for link_item in getattr(cell, "links", ()):
                    href = link_item[1] if isinstance(link_item, tuple) and len(link_item) >= 2 else str(link_item)
                    cand = _same_origin_url(href)
                    if cand and _INSTITUTIONAL_DOC_EXT.search(urlsplit(cand).path):
                        doc_url = cand
                        break
                if doc_url:
                    break
            if not _passes_tmc_partition(f"{row_text} {doc_url or ''}"):
                continue
            target_url = doc_url or base_url
            ref = extract_official_reference(row_text)
            key = stable_hash(source_key or "institutional", target_url or "", title.casefold())
            if key in seen_keys:
                continue
            seen_keys.add(key)
            notices.append({
                "key": key,
                "kind": "supplemental" if re.search(r"\bcorrigendum|addendum\b", title, re.I) else "tender",
                "reference": ref,
                "listing_title": title,
                "url": target_url,
                **equipment_signals(title, bool(doc_url)),
            })
        if notices:
            return notices

    # 2. Fallback: extract first-party tender document links (PDF/DOCX/XLSX) when the portal uses list/card markup.
    for match in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.I | re.S):
        href, raw_label = match.group(1), match.group(2)
        cand = _same_origin_url(href)
        if not cand or not _INSTITUTIONAL_DOC_EXT.search(urlsplit(cand).path):
            continue
        title = " ".join(re.sub(r"<[^>]+>", " ", raw_label).split())
        if len(title) < 6 or not _INSTITUTIONAL_TENDER_CUE.search(f"{title} {urlsplit(cand).path}"):
            continue
        if not _passes_tmc_partition(f"{title} {cand}"):
            continue
        key = stable_hash(source_key or "institutional", cand, title.casefold())
        if key in seen_keys:
            continue
        seen_keys.add(key)
        notices.append({
            "key": key,
            "kind": "supplemental" if re.search(r"\bcorrigendum|addendum\b", title, re.I) else "tender",
            "reference": extract_official_reference(title),
            "listing_title": title,
            "url": cand,
            **equipment_signals(title, True),
        })
    return notices


def _build_generic_nic_notices(
    rows: list[dict],
    *,
    source_key: str,
    url: str,
    organisation: str | None = None,
) -> list[dict]:
    """Convert extracted NIC / GePNIC table rows into standard ListingAdapter notice dicts."""
    notices: list[dict] = []
    seen: set[str] = set()
    for item in rows:
        identity = item["issuer_id"] or item["reference"] or f"{item['title']}:{item['closing']}"
        key = stable_hash(source_key, identity)
        if key in seen:
            continue
        seen.add(key)
        notices.append({
            "key": key,
            "kind": "tender",
            "reference": item["reference"],
            "listed_reference": item["listed_reference"],
            "listed_organisation": item["organisation"] or organisation,
            "listing_title": item["title"],
            "url": url,
            **equipment_signals(item["title"], True),
            "listed_published": item["published"],
            "listed_closing": item["closing"],
            "listed_opening": item["opening"],
        })
    return notices


def parse_post_captcha_page(
    html: str,
    *,
    source_key: str,
    page_spec: PageSpec,
    target_context: dict[str, Any],
) -> FetchedPage:
    """Parse post-CAPTCHA HTML into a FetchedPage compatible with the source's adapter.persist()."""
    encoded = html.encode("utf-8", errors="replace")
    fingerprint = sha256(encoded).hexdigest()

    # 0. Handle WAF/robots-gated institutional and NIC-backed interactive handoff sessions cleanly.
    assisted_meta = ASSISTED_INSTITUTIONAL_PORTALS.get(source_key)
    if assisted_meta is not None or target_context.get("target_kind") == "institutional_waf_handoff":
        if is_waf_block_html(html):
            raise FetchError("ACCESS_DENIED", "The institutional portal is still showing a WAF block page.")
        clean_entry = resolve_assisted_entry_url(source_key, page_spec.url)
        portal_url = clean_entry or page_spec.url
        display_name = target_context.get("display_name") or (assisted_meta or {}).get("display_name") or source_key

        # NIC GePNIC assisted portals (e.g. defence-eproc on defproc.gov.in) expose standard NIC
        # results tables after CAPTCHA submission; prefer NIC extraction and fall back to institutional notices.
        if (assisted_meta or {}).get("portal_kind") == "nic_gepnic":
            nic_rows = _extract_generic_nic_table_rows(html)
            if nic_rows:
                notices = _build_generic_nic_notices(
                    nic_rows,
                    source_key=source_key,
                    url=portal_url,
                    organisation=target_context.get("organisation"),
                )
                return FetchedPage(
                    notices,
                    len(encoded),
                    fingerprint,
                    page_spec,
                    reported_results=len(notices),
                    scope_limit=f"Human-assisted NIC CAPTCHA capture for {display_name}.",
                )
            try:
                home_notices = parse_nic_home(
                    html, PageSpec(page_spec.key, page_spec.number, portal_url)
                )
            except ValueError:
                home_notices = []
            if home_notices:
                return FetchedPage(
                    home_notices,
                    len(encoded),
                    fingerprint,
                    page_spec,
                    reported_results=len(home_notices),
                    scope_limit=f"Human-assisted NIC homepage capture for {display_name}.",
                )
            if has_captcha(html):
                raise FetchError("CAPTCHA_REQUIRED", "The portal is still requesting human verification.")
            notices = _extract_institutional_handoff_notices(
                html,
                source_key=source_key,
                base_url=portal_url,
            )
            if notices:
                return FetchedPage(
                    notices,
                    len(encoded),
                    fingerprint,
                    page_spec,
                    reported_results=len(notices),
                    scope_limit=f"Human-assisted headed-browser capture for {display_name}.",
                )
            if re.search(r"no\s+tenders?\s+found|no\s+records?\s+found|no\s+data\s+available", html, re.I):
                return FetchedPage(
                    [],
                    len(encoded),
                    fingerprint,
                    page_spec,
                    reported_results=0,
                    scope_limit=f"Human-assisted check confirmed zero tenders for {display_name}.",
                )
            raise FetchError(
                "PARSE_ERROR",
                "No NIC tender results table or official tender notices were detected on the live page yet.",
            )

        if has_captcha(html):
            raise FetchError("CAPTCHA_REQUIRED", "The institutional portal is still requesting human verification.")
        notices = _extract_institutional_handoff_notices(
            html,
            source_key=source_key,
            base_url=portal_url,
        )
        if notices:
            return FetchedPage(
                notices,
                len(encoded),
                fingerprint,
                page_spec,
                reported_results=len(notices),
                scope_limit=f"Human-assisted headed-browser capture for {display_name}.",
            )
        if re.search(r"no\s+tenders?\s+found|no\s+records?\s+found|no\s+data\s+available", html, re.I):
            return FetchedPage(
                [],
                len(encoded),
                fingerprint,
                page_spec,
                reported_results=0,
                scope_limit=f"Human-assisted check confirmed zero tenders for {display_name}.",
            )
        raise FetchError(
            "PARSE_ERROR",
            "No institutional tender table or first-party tender documents were detected on the live page yet.",
        )

    # 1. Try exact legacy NIC closing / week parsers when applicable.
    if source_key in PORTALS and (match := CLOSING_KEY.fullmatch(page_spec.key)):
        try:
            notices, _ = parse_closing(html, source_key, match[1], int(match[2]), weekly=False)
            return FetchedPage(
                notices,
                len(encoded),
                fingerprint,
                page_spec,
                scope_limit=f"Human-assisted Closing Today capture ({match[1]}, page {match[2]}).",
            )
        except ValueError:
            pass
    elif source_key in PORTALS and (match := WEEK_KEY.fullmatch(page_spec.key)):
        try:
            notices, _ = parse_closing(html, source_key, match[1], int(match[2]), weekly=True)
            return FetchedPage(
                notices,
                len(encoded),
                fingerprint,
                page_spec,
                scope_limit=f"Human-assisted 7-day closing capture ({match[1]}, page {match[2]}).",
            )
        except ValueError:
            pass
    elif page_spec.key.startswith("organisation:"):
        org_key = page_spec.key.removeprefix("organisation:")
        org_map = dict(ORGANISATIONS.get(source_key, ()))
        canonical = org_map.get(org_key) or target_context.get("organisation")
        aliases = ORGANISATION_ALIASES.get((source_key, org_key), ())
        for org_name in (canonical, *aliases):
            if not org_name:
                continue
            try:
                rows_generic = _extract_generic_nic_table_rows(html)
                if rows_generic:
                    notices = parse_organisation_notices(html, page_spec, source_key, org_name, len(rows_generic))
                    return FetchedPage(
                        notices,
                        len(encoded),
                        fingerprint,
                        page_spec,
                        reported_results=len(notices),
                        scope_limit=f"Human-assisted organisation capture for {org_name}.",
                    )
            except ValueError:
                continue

    # 2. Generic NIC / GePNIC 2X results table parser (works for Vue/Vuetify GePNIC 2X tables & legacy NIC).
    rows = _extract_generic_nic_table_rows(html)
    clean_entry = resolve_assisted_entry_url(source_key, page_spec.url)
    if rows:
        notices = _build_generic_nic_notices(
            rows,
            source_key=source_key,
            url=clean_entry or page_spec.url,
            organisation=target_context.get("organisation"),
        )
        return FetchedPage(
            notices,
            len(encoded),
            fingerprint,
            page_spec,
            reported_results=len(notices),
            scope_limit=f"Human-assisted CAPTCHA capture for {target_context.get('description') or page_spec.key}.",
        )

    if re.search(r"no\s+tenders?\s+found|no\s+records?\s+found|no\s+data\s+available", html, re.I):
        return FetchedPage(
            [],
            len(encoded),
            fingerprint,
            page_spec,
            reported_results=0,
            scope_limit=f"Human-assisted CAPTCHA check confirmed zero tenders for {target_context.get('description') or page_spec.key}.",
        )

    raise FetchError("PARSE_ERROR", "No tender results table was detected in the live browser page yet.")


# --- Pluggable Headed Browser Driver Protocol (for Clean Unit Testing) ---


class CaptchaBrowserDriver(Protocol):
    def start(self) -> None: ...
    def goto(self, url: str) -> None: ...
    def navigate_in_session(self, source_key: str, target_context: dict[str, Any]) -> None: ...
    def refresh_captcha(self) -> None: ...
    def content(self) -> str: ...
    def current_url(self) -> str: ...
    def cookies(self) -> list[dict[str, Any]]: ...
    def is_closed(self) -> bool: ...
    def close(self) -> None: ...


class PlaywrightCaptchaDriver:
    """Real headed Chromium driver backed by Playwright sync_api (runs on one dedicated thread)."""

    def __init__(
        self,
        *,
        timeout_ms: int = 30_000,
        headless: bool = False,
        use_chromium_default_ua: bool = False,
    ) -> None:
        self.timeout_ms = timeout_ms
        self.headless = headless
        self.use_chromium_default_ua = use_chromium_default_ua
        self._pw_cm: Any = None
        self._pw: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._closed = False

    def start(self) -> None:
        from playwright.sync_api import sync_playwright

        ensure_playwright_env()
        try:
            self._pw_cm = sync_playwright()
            self._pw = self._pw_cm.__enter__()
            self._browser = self._pw.chromium.launch(
                headless=self.headless,
                args=["--no-first-run", "--disable-dev-shm-usage"],
            )
            context_kwargs: dict[str, Any] = {
                "ignore_https_errors": False,
                "locale": "en-IN",
                "viewport": {"width": 1280, "height": 900},
                "extra_http_headers": {"Accept-Language": "en-IN,en;q=0.9"},
            }
            if not self.use_chromium_default_ua:
                context_kwargs["user_agent"] = BROWSER_USER_AGENT
            self._context = self._browser.new_context(**context_kwargs)
            self._context.set_default_timeout(self.timeout_ms)
            self._context.set_default_navigation_timeout(self.timeout_ms)
            self._page = self._context.new_page()
            self._page.on("close", self._mark_closed)
        except Exception:
            self.close()
            raise

    def _mark_closed(self, *_args: Any) -> None:
        self._closed = True

    def is_closed(self) -> bool:
        if self._closed or self._page is None:
            return True
        try:
            return bool(self._page.is_closed())
        except Exception:
            return True

    def goto(self, url: str) -> None:
        if is_stale_session_bound_url(url):
            raise ValueError("Refusing to call page.goto() on a session-bound deep URL.")
        self._page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
        try:
            self._page.wait_for_load_state("networkidle", timeout=min(self.timeout_ms, 8_000))
        except Exception:
            pass
        self._page.wait_for_timeout(1_200)

    def _dismiss_gepnic2x_overlays(self) -> None:
        for _ in range(6):
            overlays = self._page.locator(".v-overlay--active")
            if overlays.count() == 0:
                break
            top = overlays.last
            skip = top.locator('button:has-text("SKIP"), button:has-text("Close"), button:has-text("OK")')
            if skip.count() > 0 and skip.first.is_visible():
                try:
                    skip.first.click(timeout=3_000)
                except Exception:
                    self._page.keyboard.press("Escape")
            else:
                btns = top.locator("button")
                if btns.count() > 0 and btns.last.is_visible():
                    try:
                        btns.last.click(timeout=3_000)
                    except Exception:
                        self._page.keyboard.press("Escape")
                else:
                    self._page.keyboard.press("Escape")
            self._page.wait_for_timeout(450)

    def navigate_in_session(self, source_key: str, target_context: dict[str, Any]) -> None:
        """Navigate from the freshly loaded clean homepage via in-page links/menus to the live CAPTCHA form."""
        target_kind = str(target_context.get("target_kind") or "search")
        html = self._page.content()
        if target_kind == "institutional_waf_handoff" or source_key in ASSISTED_INSTITUTIONAL_PORTALS:
            self._navigate_institutional_portal(source_key, target_context, html)
            return

        is_gepnic2x = source_key in GEPNIC2X_PORTALS or any(m in html.lower() for m in GEPNIC2X_SPA_MARKERS)

        if is_gepnic2x:
            self._navigate_gepnic2x(target_kind, target_context)
        else:
            self._navigate_legacy_nic(target_kind, target_context)

        try:
            self._page.wait_for_load_state("networkidle", timeout=min(self.timeout_ms, 8_000))
        except Exception:
            pass
        self._page.wait_for_timeout(1_500)

    def _navigate_institutional_portal(
        self,
        source_key: str,
        target_context: dict[str, Any],
        html: str,
    ) -> None:
        """Politely follow an obvious Tenders/Notices menu link when on a clean homepage; never bypass WAF/CAPTCHA."""
        if is_waf_block_html(html) or has_captcha(html):
            return
        current = (self._page.url or "").lower()
        if any(seg in current for seg in ("/tender", "events/tenders", "public-notice")):
            return
        hints = target_context.get("tenders_nav_hints") or (
            ASSISTED_INSTITUTIONAL_PORTALS.get(source_key, {}).get("tenders_nav_hints") or ("Tenders", "Tender")
        )
        for label in hints:
            loc = self._page.locator(f'a:has-text("{label}")')
            if loc.count() > 0 and loc.first.is_visible():
                try:
                    loc.first.click(timeout=6_000)
                    try:
                        self._page.wait_for_load_state("networkidle", timeout=min(self.timeout_ms, 8_000))
                    except Exception:
                        pass
                    self._page.wait_for_timeout(1_000)
                    return
                except Exception:
                    continue

    def _navigate_gepnic2x(self, target_kind: str, target_context: dict[str, Any]) -> None:
        self._dismiss_gepnic2x_overlays()
        # Map target_kind to GePNIC 2X Quick Access / home UI controls.
        # Note: On GePNIC 2X, Active Tenders / Tenders by Closing Date / Search all live under Quick Access
        # and expose the live CAPTCHA input (#captcha) directly in-session.
        quick_access_item = {
            "closing_today": "Tenders by Closing Date",
            "closing_week": "Tenders by Closing Date",
            "organisation": "Active Tenders",
            "tender_detail": "Search",
            "nit_download": "Search",
            "search": "Search",
            "latest_home": "Active Tenders",
        }.get(target_kind, "Active Tenders")

        # If target_kind is organisation, try the floating 'Tenders by Organisation' first;
        # if the SPA stays on #/, fall back cleanly to Quick Access -> Active Tenders / Search.
        if target_kind == "organisation":
            org_ctrl = self._page.locator('[aria-label="Tenders by Organisation"]')
            if org_ctrl.count() > 0:
                try:
                    org_ctrl.first.evaluate("el => { el.click(); if (el.parentElement) el.parentElement.click(); }")
                    self._page.wait_for_timeout(1_500)
                    if self._page.locator('input#captcha, input[name*="captcha" i], input[placeholder*="captcha" i]').count() > 0:
                        return
                except Exception:
                    pass

        qa = self._page.get_by_role("button", name=re.compile(r"quick access", re.I))
        if qa.count() > 0:
            qa.first.click(timeout=6_000)
            self._page.wait_for_timeout(700)
            item = self._page.locator(f'.v-overlay--active :text-is("{quick_access_item}")')
            if item.count() == 0:
                item = self._page.locator(f'.v-overlay--active .v-list-item:has-text("{quick_access_item}")')
            if item.count() > 0:
                item.first.click(timeout=6_000)
                self._page.wait_for_timeout(1_200)
                # Pre-fill non-CAPTCHA search hint (tender_ref only — NEVER touch CAPTCHA!).
                tender_ref = target_context.get("tender_ref")
                if tender_ref:
                    ref_input = self._page.locator("input#txt_tenderId, input#txt_tenderRefNo")
                    if ref_input.count() > 0 and ref_input.first.is_visible():
                        try:
                            ref_input.first.fill(str(tender_ref))
                        except Exception:
                            pass

    def _navigate_legacy_nic(self, target_kind: str, target_context: dict[str, Any]) -> None:
        candidates: list[str] = []
        if target_kind == "organisation":
            candidates = [
                'a[href*="FrontEndTendersByOrganisation"]',
                'a:has-text("Tenders by Organisation")',
                'a:has-text("Active Tenders")',
            ]
        elif target_kind in {"closing_today", "closing_week"}:
            candidates = [
                'a[href*="FrontEndListTendersbyDate"]',
                'a:has-text("Tenders by Closing Date")',
                'a:has-text("Closing Date")',
            ]
        else:
            candidates = [
                'a[href*="FrontEndAdvancedSearch"]',
                'a[href*="FrontEndLatestActiveTenders"]',
                'a:has-text("Active Tenders")',
                'a:has-text("Search")',
            ]

        for selector in candidates:
            loc = self._page.locator(selector)
            if loc.count() > 0:
                try:
                    loc.first.click(timeout=8_000)
                    return
                except Exception:
                    continue

    def refresh_captcha(self) -> None:
        """Click the portal's CAPTCHA refresh control if present (never auto-fills)."""
        if self.is_closed():
            return
        for selector in (
            'button[aria-label*="refresh" i]',
            'button[title*="refresh" i]',
            'img[alt*="refresh" i]',
            'a[title*="refresh" i]',
            'button:has-text("Refresh")',
            '#captchaRefresh',
        ):
            loc = self._page.locator(selector)
            if loc.count() > 0 and loc.first.is_visible():
                try:
                    loc.first.click(timeout=3_000)
                    self._page.wait_for_timeout(500)
                    return
                except Exception:
                    continue

    def content(self) -> str:
        if self.is_closed():
            return ""
        return self._page.content()

    def current_url(self) -> str:
        if self.is_closed():
            return ""
        return self._page.url

    def cookies(self) -> list[dict[str, Any]]:
        if self.is_closed() or self._context is None:
            return []
        try:
            return list(self._context.cookies())
        except Exception:
            return []

    def close(self) -> None:
        self._closed = True
        for obj, method in (
            (self._page, "close"),
            (self._context, "close"),
            (self._browser, "close"),
        ):
            if obj is not None:
                try:
                    getattr(obj, method)()
                except Exception:
                    pass
        if self._pw_cm is not None:
            try:
                self._pw_cm.__exit__(None, None, None)
            except Exception:
                pass
        self._page = None
        self._context = None
        self._browser = None
        self._pw = None
        self._pw_cm = None


# --- Session Task Record & Thread-Safe Manager ---


@dataclass
class TaskSnapshot:
    task_id: str
    scan_id: UUID
    source_key: str
    page_key: str
    page_number: int
    page_url: str
    host: str
    entry_url: str
    target_context: dict[str, Any]
    reason: str
    status: str


@dataclass
class SessionStatus:
    task_id: str
    session_state: str
    session_message: str | None
    session_updated_at: datetime = field(default_factory=_utc_now)


class _SessionWorker:
    """Owns one headed browser session on a dedicated daemon thread."""

    def __init__(
        self,
        manager: "CaptchaSessionManager",
        task: TaskSnapshot,
        driver_factory: Callable[[], CaptchaBrowserDriver],
    ) -> None:
        self.manager = manager
        self.task = task
        self.driver_factory = driver_factory
        self.commands: queue.Queue[tuple[str, threading.Event | None]] = queue.Queue()
        self.ready_event = threading.Event()
        self.stop_event = threading.Event()
        self.thread = threading.Thread(
            target=self._run,
            name=f"captcha-session-{task.task_id[:8]}",
            daemon=True,
        )
        self._last_activity = monotonic()

    def start(self) -> None:
        self.thread.start()

    def request_retry(self, *, wait_seconds: float = RETRY_WAIT_SECONDS) -> None:
        done = threading.Event()
        self.commands.put(("retry", done))
        done.wait(timeout=wait_seconds)

    def request_close(self) -> None:
        self.stop_event.set()
        self.commands.put(("close", None))

    def _bootstrap_driver(self, driver: CaptchaBrowserDriver) -> str:
        """Load clean root entry_url FIRST, then navigate in-session to live CAPTCHA or tenders view."""
        clean_url = resolve_assisted_entry_url(self.task.source_key, self.task.entry_url or self.task.page_url)
        if not clean_url or is_stale_session_bound_url(clean_url):
            raise FetchError("UNSUPPORTED_PAGE", "No clean portal root entry URL is available for bootstrap.")
        # Step 1: Always bootstrap fresh session cookies at clean root/home URL.
        driver.goto(clean_url)
        # Step 2: Navigate in-session via portal links/controls (never stale deep URL).
        driver.navigate_in_session(self.task.source_key, self.task.target_context)
        html = driver.content()
        if SESSION_EXPIRED_MARKERS.search(html):
            # Single clean re-bootstrap from root if the portal reset the session on first hop.
            driver.goto(clean_url)
            driver.navigate_in_session(self.task.source_key, self.task.target_context)
            html = driver.content()
        return html

    def _attempt_ingest(self, driver: CaptchaBrowserDriver, *, explicit_retry: bool) -> bool:
        """Inspect live browser context, parse results, and persist via scans_worker."""
        html = driver.content()
        target_kind = str(self.task.target_context.get("target_kind") or "") or None
        state = detect_captcha_page_state(
            html,
            baseline_fingerprint=self._baseline_fp,
            target_kind=target_kind,
            source_key=self.task.source_key,
        )
        if state == "session_expired":
            self.manager._set_state(
                self.task.task_id,
                "bootstrapping",
                "Portal session timed out; reloading a fresh session from the homepage...",
            )
            html = self._bootstrap_driver(driver)
            self._baseline_fp = sha256(html.encode("utf-8", errors="replace")).hexdigest()
            self.manager._set_state(
                self.task.task_id,
                "awaiting_captcha",
                "Session refreshed cleanly from the portal homepage. Please solve the new CAPTCHA.",
            )
            return False

        if state == "captcha_rejected":
            driver.refresh_captcha()
            self.manager._set_state(
                self.task.task_id,
                "captcha_rejected",
                "The portal rejected the CAPTCHA entry. A fresh CAPTCHA is ready in the browser window—please try again.",
            )
            return False

        if state != "results_ready":
            if explicit_retry:
                self.manager._set_state(
                    self.task.task_id,
                    "awaiting_captcha",
                    "CAPTCHA is still pending submission in the browser window. Solve and submit it, then click Retry.",
                )
            return False

        self.manager._set_state(
            self.task.task_id,
            "retrying",
            "CAPTCHA accepted; extracting and committing official listing results...",
        )
        # Ephemeral cookies remain strictly in local memory if needed for follow-up reads.
        _ephemeral_jar = build_ephemeral_cookie_jar(driver.cookies())
        try:
            page_spec = PageSpec(self.task.page_key, self.task.page_number, self.task.page_url)
            fetched = parse_post_captcha_page(
                html,
                source_key=self.task.source_key,
                page_spec=page_spec,
                target_context=self.task.target_context,
            )
            persisted = self.manager._persist_resolution(self.task, fetched)
            self.manager._set_state(
                self.task.task_id,
                "resolved",
                f"Resolved via live CAPTCHA session: committed {persisted.observation_count} observation(s) "
                f"and {persisted.candidates} candidate(s).",
                mark_task_resolved=True,
            )
            return True
        except FetchError as exc:
            self.manager._set_state(
                self.task.task_id,
                "retry_failed",
                f"Retry could not parse the live portal response ({exc.error_code}): {exc}",
            )
            return False
        except Exception:
            log.exception("Unexpected error committing human-assisted CAPTCHA retry for task %s", self.task.task_id)
            self.manager._set_state(
                self.task.task_id,
                "retry_failed",
                "An unexpected error occurred while saving the retried listing. You may retry again.",
            )
            return False
        finally:
            _ephemeral_jar.clear()

    def _run(self) -> None:
        driver = self.driver_factory()
        self._baseline_fp: str | None = None
        try:
            driver.start()
            html = self._bootstrap_driver(driver)
            self._baseline_fp = sha256(html.encode("utf-8", errors="replace")).hexdigest()
            target_kind = str(self.task.target_context.get("target_kind") or "") or None
            initial_state = detect_captcha_page_state(
                html,
                target_kind=target_kind,
                source_key=self.task.source_key,
            )
            if initial_state == "session_expired":
                self.manager._set_state(
                    self.task.task_id,
                    "retry_failed",
                    "The portal reported Session Expired even after a fresh homepage bootstrap. Try launching again.",
                )
            elif initial_state == "results_ready":
                # Some pages may immediately expose results after clean homepage bootstrap.
                self.manager._set_state(
                    self.task.task_id,
                    "awaiting_captcha",
                    "Portal session is ready. Click Retry to ingest the visible listing or complete any prompt.",
                )
            elif target_kind == "institutional_waf_handoff":
                self.manager._set_state(
                    self.task.task_id,
                    "awaiting_captcha",
                    "Institutional portal opened in headed Chromium. Complete any human verification, open the tenders list, and click Retry.",
                )
            else:
                self.manager._set_state(
                    self.task.task_id,
                    "awaiting_captcha",
                    "Fresh portal session is ready in Chromium. Solve and submit the CAPTCHA in the browser window.",
                )
        except Exception as exc:
            log.warning("CAPTCHA session bootstrap failed for task %s: %s", self.task.task_id, type(exc).__name__)
            self.manager._set_state(
                self.task.task_id,
                "retry_failed",
                f"Failed to launch portal CAPTCHA session: {str(exc)[:240]}",
            )
            self.ready_event.set()
            driver.close()
            self.manager._unregister(self.task.task_id, self)
            return

        self.ready_event.set()
        self._last_activity = monotonic()

        try:
            while not self.stop_event.is_set():
                if driver.is_closed():
                    current = self.manager.get_status(self.task.task_id)
                    if current is None or current.session_state != "resolved":
                        self.manager._set_state(
                            self.task.task_id,
                            "open",
                            "Browser window was closed before CAPTCHA resolution completed.",
                        )
                    break

                if monotonic() - self._last_activity > self.manager.idle_timeout_seconds:
                    self.manager._set_state(
                        self.task.task_id,
                        "open",
                        "CAPTCHA browser session timed out after 10 minutes of inactivity. Launch again to retry.",
                    )
                    break

                cmd = None
                done_evt = None
                try:
                    cmd, done_evt = self.commands.get(timeout=self.manager.poll_interval_seconds)
                except queue.Empty:
                    pass

                if cmd == "close":
                    if done_evt is not None:
                        done_evt.set()
                    break

                if cmd == "retry":
                    self._last_activity = monotonic()
                    try:
                        resolved = self._attempt_ingest(driver, explicit_retry=True)
                    finally:
                        if done_evt is not None:
                            done_evt.set()
                    if resolved:
                        break
                    continue

                # Passive auto-detection poll while human solves CAPTCHA in the visible window.
                try:
                    html = driver.content()
                    if not html:
                        continue
                    target_kind = str(self.task.target_context.get("target_kind") or "") or None
                    state = detect_captcha_page_state(
                        html,
                        baseline_fingerprint=self._baseline_fp,
                        target_kind=target_kind,
                        source_key=self.task.source_key,
                    )
                    if state == "results_ready":
                        self._last_activity = monotonic()
                        if self._attempt_ingest(driver, explicit_retry=False):
                            break
                    elif state == "captcha_rejected":
                        self._last_activity = monotonic()
                        driver.refresh_captcha()
                        self.manager._set_state(
                            self.task.task_id,
                            "captcha_rejected",
                            "The portal rejected the CAPTCHA entry. A fresh CAPTCHA is ready in the browser window—please try again.",
                        )
                    elif state == "session_expired":
                        self._last_activity = monotonic()
                        self.manager._set_state(
                            self.task.task_id,
                            "bootstrapping",
                            "Portal session timed out; reloading a fresh homepage session...",
                        )
                        html = self._bootstrap_driver(driver)
                        self._baseline_fp = sha256(html.encode("utf-8", errors="replace")).hexdigest()
                        self.manager._set_state(
                            self.task.task_id,
                            "awaiting_captcha",
                            "Reloaded a fresh portal session. Please solve and submit the new CAPTCHA.",
                        )
                except Exception:
                    continue
        finally:
            driver.close()
            self.manager._unregister(self.task.task_id, self)


class CaptchaSessionManager:
    """Thread-safe in-process manager for interactive headed-Chromium CAPTCHA sessions."""

    def __init__(
        self,
        *,
        max_concurrent: int = MAX_CONCURRENT_SESSIONS,
        idle_timeout_seconds: float = IDLE_TIMEOUT_SECONDS,
        poll_interval_seconds: float = POLL_INTERVAL_SECONDS,
        driver_factory: Callable[[], CaptchaBrowserDriver] | None = None,
        availability_check: Callable[[], tuple[bool, str | None]] | None = None,
        state_persister: Callable[[str, str, str | None, bool], None] | None = None,
        resolution_persister: Callable[[TaskSnapshot, FetchedPage], Any] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._workers: dict[str, _SessionWorker] = {}
        self._statuses: dict[str, SessionStatus] = {}
        self.max_concurrent = max_concurrent
        self.idle_timeout_seconds = idle_timeout_seconds
        self.poll_interval_seconds = poll_interval_seconds
        self._driver_factory = driver_factory
        self._availability_check = availability_check or (lambda: chromium_availability(headed=True))
        self._state_persister = state_persister or _default_persist_session_state
        self._resolution_persister = resolution_persister or _default_persist_resolution

    def _build_driver_factory_for_task(self, task: TaskSnapshot) -> Callable[[], CaptchaBrowserDriver]:
        if self._driver_factory is not None:
            return self._driver_factory
        use_default_ua = bool(
            ASSISTED_INSTITUTIONAL_PORTALS.get(task.source_key, {}).get("use_chromium_default_ua", False)
        )
        return lambda: PlaywrightCaptchaDriver(headless=False, use_chromium_default_ua=use_default_ua)

    def active_count(self) -> int:
        with self._lock:
            self._prune_locked()
            return len(self._workers)

    def _prune_locked(self) -> None:
        dead = [tid for tid, w in self._workers.items() if not w.thread.is_alive()]
        for tid in dead:
            self._workers.pop(tid, None)

    def _unregister(self, task_id: str, worker: _SessionWorker) -> None:
        with self._lock:
            if self._workers.get(task_id) is worker:
                self._workers.pop(task_id, None)

    def get_status(self, task_id: str) -> SessionStatus | None:
        with self._lock:
            return self._statuses.get(task_id)

    def _set_state(
        self,
        task_id: str,
        session_state: str,
        session_message: str | None,
        *,
        mark_task_resolved: bool = False,
    ) -> SessionStatus:
        if session_state not in SESSION_STATES:
            raise ValueError(f"Unsupported session state: {session_state}")
        status = SessionStatus(task_id, session_state, session_message, _utc_now())
        with self._lock:
            self._statuses[task_id] = status
        try:
            self._state_persister(task_id, session_state, session_message, mark_task_resolved)
        except Exception:
            log.warning("Could not persist session state %s for task %s.", session_state, task_id)
        return status

    def _persist_resolution(self, task: TaskSnapshot, fetched: FetchedPage):
        return self._resolution_persister(task, fetched)

    def launch(self, task: TaskSnapshot, *, wait_seconds: float = BOOTSTRAP_WAIT_SECONDS) -> SessionStatus:
        if task.status == "resolved":
            raise SessionConflict("This assistance task is already resolved.")

        available, reason = self._availability_check()
        if not available:
            return self._set_state(
                task.task_id,
                "browser_unavailable",
                reason or "Headed Playwright Chromium is unavailable on this machine.",
            )

        with self._lock:
            self._prune_locked()
            existing = self._workers.get(task.task_id)
            if existing is not None and existing.thread.is_alive():
                return self._statuses.get(
                    task.task_id,
                    SessionStatus(task.task_id, "awaiting_captcha", "CAPTCHA browser session is already active."),
                )
            if len(self._workers) >= self.max_concurrent:
                raise SessionConflict(
                    f"At most {self.max_concurrent} interactive CAPTCHA browser sessions can run concurrently. "
                    "Finish or close an existing session first."
                )
            worker = _SessionWorker(self, task, self._build_driver_factory_for_task(task))
            self._workers[task.task_id] = worker
            self._set_state(
                task.task_id,
                "bootstrapping",
                f"Launching Chromium and opening fresh portal session at {task.entry_url}...",
            )
            worker.start()

        if wait_seconds > 0:
            worker.ready_event.wait(timeout=wait_seconds)
        return self.get_status(task.task_id) or SessionStatus(task.task_id, "bootstrapping", None)

    def retry(self, task: TaskSnapshot, *, wait_seconds: float = RETRY_WAIT_SECONDS) -> SessionStatus:
        if task.status == "resolved":
            return self.get_status(task.task_id) or SessionStatus(
                task.task_id, "resolved", "This assistance task is already resolved."
            )
        with self._lock:
            self._prune_locked()
            worker = self._workers.get(task.task_id)
        if worker is None or not worker.thread.is_alive():
            available, reason = self._availability_check()
            if not available:
                return self._set_state(
                    task.task_id,
                    "browser_unavailable",
                    reason or "Headed Playwright Chromium is unavailable.",
                )
            raise SessionConflict(
                "No live CAPTCHA browser session is active for this task. Click Launch CAPTCHA first."
            )
        worker.request_retry(wait_seconds=wait_seconds)
        return self.get_status(task.task_id) or SessionStatus(task.task_id, "retrying", None)

    def close_session(self, task_id: str) -> None:
        with self._lock:
            worker = self._workers.pop(task_id, None)
        if worker is not None:
            worker.request_close()
            worker.thread.join(timeout=5.0)

    def shutdown_all(self) -> None:
        with self._lock:
            workers = list(self._workers.values())
            self._workers.clear()
        for worker in workers:
            worker.request_close()
        for worker in workers:
            worker.thread.join(timeout=5.0)


# --- DB Persistence & Enrichment Helpers ---


def _default_persist_session_state(
    task_id: str,
    session_state: str,
    session_message: str | None,
    mark_task_resolved: bool,
) -> None:
    with transaction() as conn:
        has_cols = _has_captcha_session_columns(conn)
        if mark_task_resolved:
            if has_cols:
                conn.execute(
                    """UPDATE scan_assistance
                       SET status='resolved', session_state=%s, session_message=%s,
                           session_updated_at=clock_timestamp(), updated_at=clock_timestamp()
                       WHERE id=%s""",
                    (session_state, session_message, task_id),
                )
            else:
                conn.execute(
                    "UPDATE scan_assistance SET status='resolved', updated_at=clock_timestamp() WHERE id=%s",
                    (task_id,),
                )
            row = conn.execute(
                """SELECT a.scan_id, a.source_key, p.page_number
                   FROM scan_assistance a
                   JOIN scan_pages p USING (scan_id, source_key, page_key)
                   WHERE a.id=%s""",
                (task_id,),
            ).fetchone()
            if row:
                event(
                    conn,
                    row[0],
                    "assistance_resolved",
                    session_message or "CAPTCHA assistance task resolved via live browser session.",
                    source=row[1],
                    number=row[2],
                )
        elif has_cols:
            conn.execute(
                """UPDATE scan_assistance
                   SET session_state=%s, session_message=%s, session_updated_at=clock_timestamp()
                   WHERE id=%s""",
                (session_state, session_message, task_id),
            )


def _ensure_assisted_source_row(conn, source_key: str) -> None:
    """Ensure the sources catalog row exists for an assisted portal before writing observations/tenders."""
    meta = ASSISTED_INSTITUTIONAL_PORTALS.get(source_key)
    if meta is None:
        return
    conn.execute(
        """INSERT INTO sources(key, name, url, status, detail)
           VALUES (%s, %s, %s, 'unscanned', %s)
           ON CONFLICT (key) DO NOTHING""",
        (source_key, meta["display_name"], meta["entry_url"], meta["block_reason"]),
    )


class _AssistedPortalPersistenceAdapter(ListingAdapter):
    """Persistence adapter for human-assisted interactive portals outside automated ADAPTERS."""

    def __init__(self, source_key: str) -> None:
        meta = ASSISTED_INSTITUTIONAL_PORTALS[source_key]
        scope = (
            f"Human-assisted interactive browser capture for {meta['display_name']}. "
            "Individual tender documents and wider portal searches remain unverified until reviewed."
        )
        super().__init__(
            source_key,
            (),
            lambda _html, _page: [],
            "assisted-portal-handoff-v1",
            scope,
        )
        self._meta = meta

    def accepts_page(self, page: PageSpec | None) -> bool:
        return page is not None and bool(page.key) and bool(page.url)

    def fetch(self, page: PageSpec) -> FetchedPage:
        raise FetchError(
            "UNSUPPORTED_SOURCE",
            f"Source '{self.source}' requires interactive browser handoff rather than automated fetch.",
        )

    def persist(self, connection, result: FetchedPage) -> PersistedPage:
        _ensure_assisted_source_row(connection, self.source)
        entry_url = self._meta["entry_url"]
        page = result.page
        if page is None or not re.match(r"^https?://", page.url or "", re.I):
            page = PageSpec(
                key=page.key if page is not None and page.key else "interactive-check",
                number=page.number if page is not None and page.number > 0 else 1,
                url=entry_url,
            )
        sanitized_notices: list[dict] = []
        for notice in result.data:
            row = dict(notice)
            if not re.match(r"^https?://", str(row.get("url") or ""), re.I):
                row["url"] = page.url
            if not isinstance(row.get("categories"), list):
                row["categories"] = []
            ref = row.get("reference")
            if isinstance(ref, str) and not ref.strip():
                row["reference"] = None
            sanitized_notices.append(row)
        normalized = FetchedPage(
            sanitized_notices,
            result.byte_length,
            result.content_fingerprint,
            page,
            result.followups,
            result.reported_results,
            result.scope_limit,
        )
        return super().persist(connection, normalized)


def _persistence_adapter_for_source(source_key: str):
    """Return the registered ListingAdapter or an assisted-portal persistence adapter."""
    adapter = adapters().get(source_key)
    if adapter is not None:
        return adapter
    if source_key in ASSISTED_INSTITUTIONAL_PORTALS:
        return _AssistedPortalPersistenceAdapter(source_key)
    return None


def _default_persist_resolution(task: TaskSnapshot, fetched: FetchedPage) -> PersistedPage:
    adapter = _persistence_adapter_for_source(task.source_key)
    if adapter is None:
        raise FetchError("UNSUPPORTED_SOURCE", f"No adapter registered for {task.source_key}.")
    with transaction() as conn:
        if task.source_key in ASSISTED_INSTITUTIONAL_PORTALS:
            _ensure_assisted_source_row(conn, task.source_key)
        task_uuid = UUID(task.task_id)
        result = commit_assisted_page(
            conn,
            scan_id=task.scan_id,
            source_key=task.source_key,
            page_key=task.page_key,
            page_number=task.page_number,
            url=task.page_url,
            host=task.host,
            adapter=adapter,
            fetched=fetched,
            task_id=task_uuid,
        )
        resolved_msg = (
            f"Resolved via live CAPTCHA session: committed {result.observation_count} observation(s) "
            f"and {result.candidates} candidate(s)."
        )
        if _has_captcha_session_columns(conn):
            conn.execute(
                """UPDATE scan_assistance
                   SET status='resolved', session_state='resolved', session_message=%s,
                       session_updated_at=clock_timestamp(), updated_at=clock_timestamp()
                   WHERE id=%s""",
                (resolved_msg, task_uuid),
            )
        else:
            conn.execute(
                "UPDATE scan_assistance SET status='resolved', updated_at=clock_timestamp() WHERE id=%s",
                (task_uuid,),
            )
        return result


def _load_task_snapshot(conn, task_id: UUID) -> TaskSnapshot:
    has_cols = _has_captcha_session_columns(conn)
    extra = "a.entry_url, a.target_context," if has_cols else "NULL::text AS entry_url, '{}'::jsonb AS target_context,"
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(
            f"""SELECT a.id, a.scan_id, a.source_key, a.page_key, a.reason, a.status,
                       {extra}
                       p.page_number, p.url AS page_url, p.host, s.url AS source_url
                FROM scan_assistance a
                JOIN scan_pages p USING (scan_id, source_key, page_key)
                JOIN sources s ON s.key = a.source_key
                WHERE a.id = %s""",
            (task_id,),
        ).fetchone()
    if not row:
        raise SessionMissing("Manual assistance task not found.")
    entry_url = row["entry_url"] or resolve_assisted_entry_url(row["source_key"], row["source_url"] or row["page_url"])
    if is_stale_session_bound_url(entry_url):
        entry_url = resolve_assisted_entry_url(row["source_key"], row["source_url"] or row["page_url"])
    target_context = row["target_context"] if isinstance(row["target_context"], dict) and row["target_context"] else None
    if not target_context:
        target_context = build_assisted_target_context(
            row["source_key"],
            row["page_key"],
            row["page_number"],
            url=row["page_url"],
            reason=row["reason"],
        )
    return TaskSnapshot(
        task_id=str(row["id"]),
        scan_id=row["scan_id"],
        source_key=row["source_key"],
        page_key=row["page_key"],
        page_number=row["page_number"],
        page_url=row["page_url"],
        host=row["host"],
        entry_url=entry_url,
        target_context=target_context,
        reason=row["reason"],
        status=row["status"],
    )


SESSION_MANAGER = CaptchaSessionManager()
atexit.register(SESSION_MANAGER.shutdown_all)


def shutdown_captcha_sessions() -> None:
    """Cleanly terminate all active headed CAPTCHA browser sessions."""
    SESSION_MANAGER.shutdown_all()


def enrich_assistance_tasks(
    conn,
    tasks: list[dict],
    *,
    manager: CaptchaSessionManager | None = None,
) -> list[dict]:
    """Enrich scans.assistance_tasks() rows with CAPTCHA session state, clean entry_url, and target_context."""
    mgr = manager or SESSION_MANAGER
    continuation_supported = is_chromium_available(headed=True)
    has_cols = _has_captcha_session_columns(conn) if tasks else False

    db_meta: dict[str, dict[str, Any]] = {}
    if tasks and has_cols:
        ids = [task["id"] for task in tasks]
        with conn.cursor(row_factory=dict_row) as cur:
            rows = cur.execute(
                """SELECT id, session_state, session_message, session_updated_at, entry_url, target_context
                   FROM scan_assistance
                   WHERE id = ANY(%s)""",
                (ids,),
            ).fetchall()
            db_meta = {str(r["id"]): r for r in rows}

    enriched: list[dict] = []
    for task in tasks:
        tid = str(task["id"])
        meta = db_meta.get(tid, {})
        live = mgr.get_status(tid)

        db_state = meta.get("session_state")
        if not db_state or db_state == "manual_only":
            db_state = "resolved" if task.get("status") == "resolved" else "open"

        session_state = live.session_state if live is not None else db_state
        session_message = live.session_message if live is not None else meta.get("session_message")
        session_updated_at = (
            live.session_updated_at
            if live is not None
            else (meta.get("session_updated_at") or task.get("updated_at"))
        )

        raw_entry = meta.get("entry_url")
        entry_url = (
            raw_entry
            if raw_entry and not is_stale_session_bound_url(raw_entry)
            else resolve_assisted_entry_url(task["source_key"], task.get("url"))
        )
        raw_ctx = meta.get("target_context")
        target_context = (
            raw_ctx
            if isinstance(raw_ctx, dict) and raw_ctx.get("page_key")
            else build_assisted_target_context(
                task["source_key"],
                task["page_key"],
                task.get("page_number"),
                url=task.get("url"),
                reason=task.get("reason"),
            )
        )
        enriched.append({
            **task,
            "source_name": task.get("source_name") or task.get("name"),
            "session_state": session_state,
            "session_message": session_message,
            "session_updated_at": _iso_or_none(session_updated_at),
            "session_continuation_supported": continuation_supported,
            "entry_url": entry_url,
            "target_context": target_context,
        })
    return enriched


def captcha_workflow_diagnostics(
    conn,
    tasks: list[dict],
    *,
    manager: CaptchaSessionManager | None = None,
) -> dict:
    """Compute workflow_diagnostics for GET /assistance with live Playwright Chromium readiness."""
    mgr = manager or SESSION_MANAGER
    browser_ok, browser_reason = chromium_availability(headed=True)

    with conn.cursor(row_factory=dict_row) as cur:
        blocked_hosts = [
            row["host"]
            for row in cur.execute(
                "SELECT host FROM scan_hosts WHERE block_code='CAPTCHA_REQUIRED' ORDER BY host"
            ).fetchall()
        ]
        healthy_sources_row = cur.execute("""
            WITH latest AS (
                SELECT id, status FROM scans ORDER BY started_at DESC, id DESC LIMIT 1
            )
            SELECT
                (SELECT status FROM latest) AS latest_scan_status,
                count(DISTINCT p.source_key) FILTER (
                    WHERE p.status='completed' AND h.block_code IS NULL
                ) AS completed_healthy_sources,
                count(DISTINCT p.source_key) FILTER (
                    WHERE p.status IN ('pending','running') AND h.block_code IS NULL
                ) AS continuing_healthy_sources
            FROM scan_pages p
            JOIN latest l ON l.id=p.scan_id
            JOIN scan_hosts h ON h.host=p.host
        """).fetchone()

    total_tasks = len(tasks)
    open_tasks = sum(1 for task in tasks if task.get("status") == "open")
    deferred_tasks = sum(1 for task in tasks if task.get("status") == "deferred")
    resolved_tasks = sum(1 for task in tasks if task.get("status") == "resolved")

    if not browser_ok:
        live_status = "browser_unavailable"
        summary = (
            "Interactive CAPTCHA browser continuation is unavailable because headed Chromium is not installed. "
            f"{browser_reason or ''} When one host hits CAPTCHA_REQUIRED, independent healthy sources continue automatically."
        ).strip()
    elif total_tasks > 0 or blocked_hosts:
        live_status = "live_captcha_observed_interactive"
        summary = (
            "Interactive human-assisted CAPTCHA sessions are ready. Launch Chromium from any open task to open "
            "a fresh portal homepage session (preventing Session Expired), solve the CAPTCHA yourself, and ingest "
            "results automatically or via Retry. Cookies remain strictly in memory."
        )
    else:
        live_status = "no_live_captcha_observed"
        summary = (
            "Interactive human-assisted CAPTCHA sessions are ready (headed Chromium detected). "
            "When a portal requests CAPTCHA, only that host is held while independent healthy sources continue."
        )

    return {
        "workflow_validation_status": "interactive_session_ready" if browser_ok else "browser_unavailable",
        "live_session_validation_status": live_status,
        "session_continuation_supported": browser_ok,
        "browser_available": browser_ok,
        "browser_unavailable_reason": browser_reason,
        "active_sessions": mgr.active_count(),
        "max_concurrent_sessions": mgr.max_concurrent,
        "independent_source_isolation": True,
        "healthy_sources_continue": True,
        "live_captcha_events_recorded": total_tasks,
        "open_tasks": open_tasks,
        "deferred_tasks": deferred_tasks,
        "resolved_tasks": resolved_tasks,
        "blocked_captcha_hosts": blocked_hosts,
        "assisted_institutional_sources": sorted(ASSISTED_INSTITUTIONAL_ENTRY_URLS.keys()),
        "latest_scan_status": healthy_sources_row["latest_scan_status"] if healthy_sources_row else None,
        "completed_healthy_sources": int((healthy_sources_row or {}).get("completed_healthy_sources") or 0),
        "continuing_healthy_sources": int((healthy_sources_row or {}).get("continuing_healthy_sources") or 0),
        "summary": summary,
    }


# --- FastAPI Routes ---


def _require_json(request: Request) -> None:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Assistance controls require a JSON request.")


def _fetch_enriched_task(task_id: UUID) -> dict:
    with transaction(snapshot=True) as conn:
        all_tasks = enrich_assistance_tasks(conn, assistance_tasks(conn)["tasks"])
    for task in all_tasks:
        if str(task["id"]) == str(task_id):
            return task
    raise HTTPException(404, "Manual assistance task not found.")


def _ensure_assisted_portal_task(conn, source_key: str) -> UUID:
    """Create or reuse an open scan_assistance task for a WAF-blocked institutional portal."""
    meta = ASSISTED_INSTITUTIONAL_PORTALS.get(source_key)
    if meta is None:
        raise SessionMissing(f"Source '{source_key}' does not support on-demand interactive handoff.")

    entry_url = meta["entry_url"]
    reason = meta["block_reason"]
    error_code = str(meta.get("error_code") or "ACCESS_DENIED")
    host = (urlsplit(entry_url).hostname or "").strip().lower()
    page_key = "interactive-check"

    conn.execute("SELECT pg_advisory_xact_lock(712054309)")
    _ensure_assisted_source_row(conn, source_key)

    existing = conn.execute(
        """SELECT a.id
           FROM scan_assistance a
           JOIN scan_pages p USING (scan_id, source_key, page_key)
           WHERE a.source_key = %s AND a.status = 'open'
           ORDER BY a.detected_at DESC
           LIMIT 1""",
        (source_key,),
    ).fetchone()
    if existing:
        return existing[0]

    scan_row = conn.execute(
        "SELECT id FROM scans ORDER BY started_at DESC, id DESC LIMIT 1"
    ).fetchone()
    if scan_row:
        scan_id = scan_row[0]
    else:
        scan_id = conn.execute(
            "INSERT INTO scans(mode, status, finished_at) VALUES ('quick', 'completed', clock_timestamp()) RETURNING id"
        ).fetchone()[0]

    conn.execute(
        """INSERT INTO scan_sources(scan_id, source_key, supported)
           VALUES (%s, %s, false)
           ON CONFLICT (scan_id, source_key) DO NOTHING""",
        (scan_id, source_key),
    )
    conn.execute(
        "INSERT INTO scan_hosts(host) VALUES (%s) ON CONFLICT (host) DO NOTHING",
        (host,),
    )

    existing_page = conn.execute(
        """SELECT page_number FROM scan_pages
           WHERE scan_id = %s AND source_key = %s AND page_key = %s""",
        (scan_id, source_key, page_key),
    ).fetchone()
    if existing_page:
        page_number = int(existing_page[0])
        conn.execute(
            """UPDATE scan_pages
               SET url = %s, host = %s, status = 'failed', error_code = %s,
                   detail = %s, completed_at = NULL, lease_token = NULL, lease_until = NULL, worker_id = NULL
               WHERE scan_id = %s AND source_key = %s AND page_key = %s""",
            (entry_url, host, error_code, reason, scan_id, source_key, page_key),
        )
    else:
        page_number = int(
            conn.execute(
                """SELECT coalesce(max(page_number), 0) + 1
                   FROM scan_pages WHERE scan_id = %s AND source_key = %s""",
                (scan_id, source_key),
            ).fetchone()[0]
        )
        conn.execute(
            """INSERT INTO scan_pages(
                   scan_id, source_key, page_key, page_number, url, host, status, error_code, detail
               ) VALUES (%s, %s, %s, %s, %s, %s, 'failed', %s, %s)""",
            (scan_id, source_key, page_key, page_number, entry_url, host, error_code, reason),
        )

    target_context = build_assisted_target_context(
        source_key,
        page_key,
        page_number,
        url=entry_url,
        reason=reason,
    )
    if _has_captcha_session_columns(conn):
        task_id = conn.execute(
            """INSERT INTO scan_assistance(
                   scan_id, source_key, page_key, reason, status,
                   session_state, entry_url, target_context, session_updated_at, updated_at
               ) VALUES (%s, %s, %s, %s, 'open', 'open', %s, %s, clock_timestamp(), clock_timestamp())
               ON CONFLICT (scan_id, source_key, page_key) DO UPDATE
               SET status = 'open',
                   reason = EXCLUDED.reason,
                   session_state = 'open',
                   session_message = NULL,
                   entry_url = EXCLUDED.entry_url,
                   target_context = EXCLUDED.target_context,
                   session_updated_at = clock_timestamp(),
                   updated_at = clock_timestamp()
               RETURNING id""",
            (scan_id, source_key, page_key, reason, entry_url, Jsonb(target_context)),
        ).fetchone()[0]
    else:
        task_id = conn.execute(
            """INSERT INTO scan_assistance(scan_id, source_key, page_key, reason, status, updated_at)
               VALUES (%s, %s, %s, %s, 'open', clock_timestamp())
               ON CONFLICT (scan_id, source_key, page_key) DO UPDATE
               SET status = 'open', reason = EXCLUDED.reason, updated_at = clock_timestamp()
               RETURNING id""",
            (scan_id, source_key, page_key, reason),
        ).fetchone()[0]
    return task_id


@router.post("/assistance/sources/{source_key}/launch", dependencies=[Depends(_require_json)])
def launch_assisted_portal_session(source_key: str, _body: EmptyBody | None = None):
    if source_key not in ASSISTED_INSTITUTIONAL_PORTALS:
        raise HTTPException(
            404,
            f"Source '{source_key}' does not support on-demand interactive handoff.",
        )
    try:
        with transaction() as conn:
            task_id = _ensure_assisted_portal_task(conn, source_key)
            snapshot = _load_task_snapshot(conn, task_id)
    except (SessionMissing, ScanMissing) as exc:
        raise HTTPException(404, str(exc)) from None
    except (psycopg.Error, SQLAlchemyError, ValueError):
        raise HTTPException(503, "Assistance storage unavailable. Check /health for diagnostics.") from None
    try:
        SESSION_MANAGER.launch(snapshot)
    except (SessionConflict, ScanConflict) as exc:
        raise HTTPException(409, str(exc)) from None
    try:
        return _fetch_enriched_task(task_id)
    except (psycopg.Error, SQLAlchemyError, ValueError):
        raise HTTPException(503, "Assistance storage unavailable. Check /health for diagnostics.") from None


@router.post("/assistance/{task_id}/launch-captcha", dependencies=[Depends(_require_json)])
def launch_captcha_session(task_id: UUID, _body: EmptyBody | None = None):
    try:
        with transaction(snapshot=True) as conn:
            snapshot = _load_task_snapshot(conn, task_id)
    except (SessionMissing, ScanMissing) as exc:
        raise HTTPException(404, str(exc)) from None
    except (psycopg.Error, SQLAlchemyError, ValueError):
        raise HTTPException(503, "Assistance storage unavailable. Check /health for diagnostics.") from None
    try:
        SESSION_MANAGER.launch(snapshot)
    except (SessionConflict, ScanConflict) as exc:
        raise HTTPException(409, str(exc)) from None
    try:
        return _fetch_enriched_task(task_id)
    except (psycopg.Error, SQLAlchemyError, ValueError):
        raise HTTPException(503, "Assistance storage unavailable. Check /health for diagnostics.") from None


@router.post("/assistance/{task_id}/retry", dependencies=[Depends(_require_json)])
def retry_captcha_session(task_id: UUID, _body: EmptyBody | None = None):
    try:
        with transaction(snapshot=True) as conn:
            snapshot = _load_task_snapshot(conn, task_id)
    except (SessionMissing, ScanMissing) as exc:
        raise HTTPException(404, str(exc)) from None
    except (psycopg.Error, SQLAlchemyError, ValueError):
        raise HTTPException(503, "Assistance storage unavailable. Check /health for diagnostics.") from None
    try:
        SESSION_MANAGER.retry(snapshot)
    except (SessionConflict, ScanConflict) as exc:
        raise HTTPException(409, str(exc)) from None
    try:
        return _fetch_enriched_task(task_id)
    except (psycopg.Error, SQLAlchemyError, ValueError):
        raise HTTPException(503, "Assistance storage unavailable. Check /health for diagnostics.") from None


@router.get("/assistance/{task_id}/session")
def get_captcha_session_status(task_id: UUID):
    tid = str(task_id)
    live = SESSION_MANAGER.get_status(tid)
    if live is not None:
        return {
            "task_id": tid,
            "session_state": live.session_state,
            "session_message": live.session_message,
            "session_updated_at": _iso_or_none(live.session_updated_at),
        }
    try:
        with transaction(snapshot=True) as conn:
            has_cols = _has_captcha_session_columns(conn)
            if has_cols:
                row = conn.execute(
                    """SELECT id, status, session_state, session_message, session_updated_at, updated_at
                       FROM scan_assistance WHERE id = %s""",
                    (task_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT id, status, updated_at FROM scan_assistance WHERE id = %s",
                    (task_id,),
                ).fetchone()
    except (psycopg.Error, SQLAlchemyError, ValueError):
        raise HTTPException(503, "Assistance storage unavailable. Check /health for diagnostics.") from None
    if not row:
        raise HTTPException(404, "Manual assistance task not found.")
    if has_cols:
        state = row[2] or ("resolved" if row[1] == "resolved" else "open")
        msg = row[3]
        updated = row[4] or row[5]
    else:
        state = "resolved" if row[1] == "resolved" else "open"
        msg = None
        updated = row[2]
    return {
        "task_id": tid,
        "session_state": state,
        "session_message": msg,
        "session_updated_at": _iso_or_none(updated),
    }
