"""Playwright-backed listing adapters for WAF-protected official medical portals.

Policy invariants:
- Strictly enforces robots.txt inside the Playwright Chromium context (check_robots_in_browser=True)
  using Chromium's standard desktop UA (use_chromium_default_ua=True) — never stealth or WAF bypass.
- Keeps TLS verification enabled (ignore_https_errors=False).
- Declares auto_documents = True and browser_documents = True so auto_verify_sources retrieves
  official first-party PDF/DOCX/JPEG tender notices via fetch_binary_via_browser().

Unlocked portals:
- mamc-agroha: Maharaja Agrasen Medical College, Agroha (Haryana) — https://mamc.edu.in/tenders/
  (WordPress register with direct /wp-content/uploads/YYYY/MM/*.pdf|docx|jpg tender notices and
  scanned tender images; robots.txt HTTP 200 permitted; PDFs require browser context).

WAF/robots-blocked Group B portals (gmch-sector32, tmc, hbch-punjab, nhm-himachal,
himachal-district-hospitals) are NOT bypassed here; they are registered in
`critical_app.captcha_sessions.ASSISTED_INSTITUTIONAL_PORTALS` for compliant human-assisted
headed-browser handoff while retaining indirect GeM/NIC coverage.
"""

from __future__ import annotations

from datetime import datetime
from html.parser import HTMLParser
import re
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

from .browser_fetch import BrowserFetchResult, fetch_rendered_page
from .js_portals import (
    BrowserListingAdapter,
    PROCUREMENT_CUE,
    _classify_notice_equipment,
    _clean_text,
    _extract_reference,
    _is_supplemental,
    parse_dmy_date,
)
from .listings import excluded_institution, stable_hash
from .types import FetchedPage, FetchError, PageSpec, SourceAdapter

# --- Source Constants ---

MAMC_AGROHA_SOURCE = "mamc-agroha"
MAMC_AGROHA_URL = "https://mamc.edu.in/tenders/"
MAMC_AGROHA_HOSTS: tuple[str, ...] = ("mamc.edu.in", "www.mamc.edu.in")
MAMC_AGROHA_DOC_EXTENSIONS: tuple[str, ...] = ("pdf", "doc", "docx", "xls", "xlsx", "jpg", "jpeg", "png")

_MAMC_UPLOAD_PERIOD = re.compile(r"/wp-content/uploads/(20\d{2})/(0[1-9]|1[0-2])/", re.I)
_MAMC_THUMBNAIL_SUFFIX = re.compile(r"-\d{2,4}x\d{2,4}(?=\.(?:jpe?g|png)$)", re.I)
_MAMC_RAW_URL = re.compile(r"https?://\S+", re.I)
_MAMC_SHORT_DATE = re.compile(r"(?:^|[^0-9])(\d{1,2})[./-](\d{1,2})[./-](\d{2})(?!\d)")
_MAMC_ISO_DATE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")
_MAMC_EXTRA_SUPPLEMENTAL = re.compile(
    r"\b(?:corrigendum|coorigendum|corigendum|date\s*ext(?:ended|ension)?|"
    r"cancel(?:lation|ation)|addendum)\b",
    re.I,
)
_MAMC_CIVIL_OR_REPAIR = re.compile(
    r"\b(?:special\s+repair|civil\s+work|renovation\s+of|construction\s+of|"
    r"repair(?:/|\s+and\s+)maintenance)\b",
    re.I,
)
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_MAMC_DISALLOWED_PREFIX = "/wp-content/uploads/wpo/"


# --- Document Route Validation ---


def mamc_agroha_document_route(value: str) -> tuple[str, str] | None:
    """Strictly validate and normalize an official MAMC Agroha WordPress upload document URL."""
    if not isinstance(value, str) or len(value) > 1600 or not value.isprintable():
        return None
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        return None
    host = (parsed.netloc or "").strip().lower()
    if parsed.scheme != "https" or host not in MAMC_AGROHA_HOSTS or parsed.query or parsed.fragment:
        return None
    path = unquote(parsed.path, errors="replace")
    if (
        not path
        or not all(ch == "\xa0" or ch.isprintable() for ch in path)
        or any(bad in path for bad in ("\\", "\x00", "?", "#", "%", "\ufffd"))
        or "//" in path
        or any(part in {".", ".."} for part in path.split("/"))
    ):
        return None
    path_lower = path.lower()
    if not path_lower.startswith("/wp-content/uploads/"):
        return None
    # Honour robots.txt Disallow: /wp-content/uploads/wpo/wpo-plugins-tables-list.json
    if path_lower.startswith(_MAMC_DISALLOWED_PREFIX):
        return None
    if "." not in path.rsplit("/", 1)[-1]:
        return None
    ext = path.rsplit(".", 1)[-1].lower()
    if ext not in MAMC_AGROHA_DOC_EXTENSIONS:
        return None
    normalized_path = quote(path, safe="/-._~()+")
    return urlunsplit(("https", host, normalized_path, "", "")), ext


# --- Parsing Helpers ---


def _resolve_mamc_doc(base_url: str, href: str) -> tuple[str, str] | None:
    if not href or href.strip().lower().startswith(("javascript:", "mailto:", "tel:", "#")):
        return None
    try:
        joined = urljoin(base_url, href.strip())
        parsed = urlsplit(joined)
        if parsed.scheme == "http" and parsed.netloc.lower() in MAMC_AGROHA_HOSTS:
            joined = urlunsplit(("https", parsed.netloc.lower(), parsed.path, parsed.query, parsed.fragment))
    except ValueError:
        return None
    return mamc_agroha_document_route(joined)


def _best_srcset_url(base_url: str, src: str | None, srcset: str | None) -> tuple[str, str] | None:
    """Prefer the unresized original upload URL from WordPress srcset when available."""
    candidates: list[str] = []
    if srcset:
        for entry in srcset.split(","):
            parts = entry.strip().split()
            if parts:
                candidates.append(parts[0])
    if src:
        candidates.append(src)

    # Prefer full-size original without -WxH thumbnail suffix
    for cand in reversed(candidates):
        if not _MAMC_THUMBNAIL_SUFFIX.search(cand):
            route = _resolve_mamc_doc(base_url, cand)
            if route:
                return route
    for cand in candidates:
        route = _resolve_mamc_doc(base_url, cand)
        if route:
            return route
    return None


def _humanize_filename(url: str) -> str:
    stem = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    stem = re.sub(r"\.[a-z0-9]{2,5}$", "", stem, flags=re.I)
    stem = re.sub(r"(?:_page-\d+|-\d+x\d+|-scaled)+$", "", stem, flags=re.I)
    stem = re.sub(r"[_-]+", " ", stem)
    stem = _CAMEL_BOUNDARY.sub(" ", stem)
    cleaned = _clean_text(stem)
    if not cleaned or cleaned.isdigit():
        return f"Scanned Tender Notice ({cleaned})" if cleaned else "Scanned Tender Notice"
    return cleaned


def _parse_mamc_date(title: str, doc_url: str) -> str | None:
    """Extract an exact calendar date from the title or document filename (never fabricate day from YYYY/MM)."""
    if parsed := parse_dmy_date(title):
        return parsed
    filename = unquote(urlsplit(doc_url).path.rsplit("/", 1)[-1])
    if parsed := parse_dmy_date(filename):
        return parsed
    if m := _MAMC_ISO_DATE.search(filename):
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date().isoformat()
        except ValueError:
            pass
    for source_text in (title, filename):
        if m := _MAMC_SHORT_DATE.search(source_text):
            day, month, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
            year = 2000 + yy
            if 2018 <= year <= 2035:
                try:
                    return datetime(year, month, day).date().isoformat()
                except ValueError:
                    pass
    return None


def _upload_period(doc_url: str) -> str | None:
    if m := _MAMC_UPLOAD_PERIOD.search(doc_url):
        return f"{m.group(1)}-{m.group(2)}"
    return None


def _is_mamc_supplemental(title: str) -> bool:
    return bool(_is_supplemental(title) or _MAMC_EXTRA_SUPPLEMENTAL.search(title))


def _classify_mamc_equipment(title: str, *, has_document: bool, supplemental: bool) -> dict:
    if not has_document or supplemental:
        return {"categories": []}
    if _MAMC_CIVIL_OR_REPAIR.search(title):
        return {"categories": []}
    return _classify_notice_equipment(title, has_document=True)


class _MAMCContentParser(HTMLParser):
    """Extract tender blocks (<p>, <li>, <figure>, and standalone <a>) inside MAMC's page wrapper."""

    def __init__(self, *, mode: str = "page_wrapper") -> None:
        super().__init__()
        self.mode = mode
        self.blocks: list[dict] = []
        self._in_container = False
        self._container_tag: str | None = None
        self._container_depth = 0
        self._skip_depth = 0

        self._block_tag: str | None = None
        self._block_depth = 0
        self._block_text: list[str] = []
        self._block_links: list[str] = []
        self._block_imgs: list[tuple[str | None, str | None, str | None]] = []

        self._standalone_a_href: str | None = None
        self._standalone_a_text: list[str] = []

    def _matches_container(self, tag: str, attr_map: dict[str, str | None], classes: set[str]) -> bool:
        if self.mode == "page_wrapper":
            return tag == "div" and (
                attr_map.get("id") == "kingster-page-wrapper" or "kingster-page-wrapper" in classes
            )
        if self.mode == "content_area":
            return tag == "div" and "kingster-content-area" in classes
        return tag in {"main", "article"}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = set((attr_map.get("class") or "").split())

        if not self._in_container:
            if self._matches_container(tag, attr_map, classes):
                self._in_container = True
                self._container_tag = tag
                self._container_depth = 1
            return

        if tag == self._container_tag:
            self._container_depth += 1

        if self._skip_depth > 0:
            if tag in {"nav", "header", "footer", "script", "style"}:
                self._skip_depth += 1
            return
        if tag in {"nav", "header", "footer", "script", "style"}:
            self._skip_depth = 1
            return

        if self._block_tag is None and tag in {"li", "p", "figure"}:
            self._block_tag = tag
            self._block_depth = 1
            self._block_text = []
            self._block_links = []
            self._block_imgs = []
            return

        if self._block_tag is not None:
            if tag == self._block_tag:
                self._block_depth += 1
            elif tag == "a":
                href = attr_map.get("href") or ""
                if href:
                    self._block_links.append(href)
            elif tag == "img":
                self._block_imgs.append((
                    attr_map.get("src"),
                    attr_map.get("srcset"),
                    attr_map.get("alt"),
                ))
        elif tag == "a":
            href = attr_map.get("href") or ""
            if href:
                self._standalone_a_href = href
                self._standalone_a_text = []

    def handle_data(self, data: str) -> None:
        if not self._in_container or self._skip_depth > 0:
            return
        if self._block_tag is not None:
            self._block_text.append(data)
        elif self._standalone_a_href is not None:
            self._standalone_a_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if not self._in_container:
            return

        if self._skip_depth > 0:
            if tag in {"nav", "header", "footer", "script", "style"}:
                self._skip_depth -= 1
            if tag == self._container_tag:
                self._container_depth -= 1
                if self._container_depth <= 0:
                    self._in_container = False
            return

        if self._block_tag is not None and tag == self._block_tag:
            self._block_depth -= 1
            if self._block_depth <= 0:
                self.blocks.append({
                    "tag": self._block_tag,
                    "text": _clean_text("".join(self._block_text)),
                    "links": list(self._block_links),
                    "imgs": list(self._block_imgs),
                })
                self._block_tag = None
        elif self._block_tag is None and tag == "a" and self._standalone_a_href is not None:
            self.blocks.append({
                "tag": "a",
                "text": _clean_text("".join(self._standalone_a_text)),
                "links": [self._standalone_a_href],
                "imgs": [],
            })
            self._standalone_a_href = None
            self._standalone_a_text = []

        if tag == self._container_tag:
            self._container_depth -= 1
            if self._container_depth <= 0:
                self._in_container = False


def parse_mamc_agroha(html: str, page: PageSpec) -> list[dict]:
    """Parse MAMC Agroha's rendered WordPress tenders page into factual notice dicts."""
    parser = _MAMCContentParser(mode="page_wrapper")
    parser.feed(html)
    parser.close()
    if not parser.blocks:
        for fallback_mode in ("content_area", "fallback"):
            parser = _MAMCContentParser(mode=fallback_mode)
            parser.feed(html)
            parser.close()
            if parser.blocks:
                break
    if not parser.blocks:
        raise ValueError("MAMC Agroha tenders page content container was not found.")

    notices: list[dict] = []
    seen_keys: set[str] = set()

    for block in parser.blocks:
        tag = block["tag"]
        raw_text = block["text"]
        doc_routes: list[tuple[str, str]] = []

        for href in block["links"]:
            route = _resolve_mamc_doc(page.url, href)
            if route and route not in doc_routes:
                doc_routes.append(route)

        is_scanned_figure = False
        if not doc_routes and tag == "figure" and block["imgs"]:
            for src, srcset, _alt in block["imgs"]:
                route = _best_srcset_url(page.url, src, srcset)
                if route and route not in doc_routes:
                    doc_routes.append(route)
                    is_scanned_figure = True

        if not doc_routes:
            continue

        primary_url, primary_ext = doc_routes[0]
        # Strip raw pasted URLs from block text (WordPress authors occasionally paste the URL as anchor text).
        title = _clean_text(_MAMC_RAW_URL.sub(" ", raw_text))
        if not title and tag == "figure" and block["imgs"]:
            alt_text = _clean_text(" ".join((alt or "") for _, _, alt in block["imgs"]))
            title = alt_text
        if not title:
            title = _humanize_filename(primary_url)

        if not title or excluded_institution(title):
            continue

        key = stable_hash(MAMC_AGROHA_SOURCE, primary_url, title.casefold())
        if key in seen_keys:
            continue
        seen_keys.add(key)

        supplemental = _is_mamc_supplemental(title)
        # Note: if title lacks "corrigendum" but filename explicitly starts with Corrigendum/Corigendum,
        # keep factual title while recording supplemental kind when clearly a corrigendum PDF.
        fname_lower = unquote(urlsplit(primary_url).path.rsplit("/", 1)[-1]).lower()
        if not supplemental and re.match(r"^(?:co+r+igendum|datecorigendum|corigendum)", fname_lower):
            supplemental = True

        date_iso = _parse_mamc_date(title, primary_url)
        period = _upload_period(primary_url)
        reference = _extract_reference(title, primary_url)
        is_proc = bool(PROCUREMENT_CUE.search(title)) or not is_scanned_figure or bool(
            re.search(r"\b(?:tender|corrigendum|nit|niq|quotation|equipment)\b", title, re.I)
        )
        signals = _classify_mamc_equipment(title, has_document=True, supplemental=supplemental)

        notices.append({
            "key": key,
            "kind": "supplemental" if supplemental else ("tender" if is_proc else "notice"),
            "reference": reference,
            "listing_title": title,
            "listing_category": "Scanned Tender Notice" if is_scanned_figure else "Tenders",
            "document_format": primary_ext,
            "upload_period": period,
            "url": primary_url,
            "linked_notices": [{"label": "Additional notice document", "url": u} for u, _ in doc_routes[1:]],
            "listed_published_date": date_iso,
            **signals,
        })

    if not notices:
        raise ValueError("MAMC Agroha tenders page contained no verifiable first-party tender documents.")
    return notices


# --- Playwright WAF-Compliant Listing Adapter ---


class WafBrowserListingAdapter(BrowserListingAdapter):
    """BrowserListingAdapter that uses standard Chromium UA + in-browser robots.txt verification."""

    auto_documents: bool = True
    browser_documents: bool = True
    use_chromium_default_ua: bool = True
    check_robots_in_browser: bool = True
    document_referer: str | None = None

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified listing.")
        result = fetch_rendered_page(
            page.url,
            timeout_ms=self.timeout_ms,
            wait_selector=self.wait_selector,
            post_load_wait_ms=self.post_load_wait_ms,
            include_frames=self.include_frames,
            on_page=lambda pw_page: self._on_page(page, pw_page),
            use_chromium_default_ua=self.use_chromium_default_ua,
            check_robots_in_browser=self.check_robots_in_browser,
        )
        try:
            notices = self._parse_result(result, page)
        except ValueError as error:
            raise FetchError("PARSE_ERROR", str(error)) from None
        return FetchedPage(
            notices,
            result.byte_length,
            result.content_fingerprint,
            page,
            scope_limit=self.scope,
        )


class MAMCAgrohaAdapter(WafBrowserListingAdapter):
    """Maharaja Agrasen Medical College, Agroha (Haryana) official WordPress tenders adapter."""

    auto_documents = True
    browser_documents = True
    use_chromium_default_ua = True
    check_robots_in_browser = True
    document_hosts = MAMC_AGROHA_HOSTS
    document_extensions = MAMC_AGROHA_DOC_EXTENSIONS
    document_referer = MAMC_AGROHA_URL

    def __init__(self) -> None:
        super().__init__(
            MAMC_AGROHA_SOURCE,
            (PageSpec("tenders", 1, MAMC_AGROHA_URL),),
            parse_mamc_agroha,
            "mamc-agroha-playwright-v1",
            "Public Maharaja Agrasen Medical College, Agroha tenders register (/tenders/) rendered via "
            "compliant Playwright Chromium (robots.txt HTTP 200 permitted) with browser-backed first-party "
            "PDF/DOCX/JPEG retrieval. Haryana eTenders and GeM separately publish MAMC Agroha bids.",
            document_hosts=MAMC_AGROHA_HOSTS,
            auto_documents=True,
            wait_selector="#kingster-page-wrapper",
            post_load_wait_ms=1000,
        )

    def document_route(self, value: str) -> tuple[str, str] | None:
        return mamc_agroha_document_route(value)


MAMC_AGROHA_ADAPTER = MAMCAgrohaAdapter()

WAF_PORTAL_ADAPTERS: dict[str, SourceAdapter] = {
    MAMC_AGROHA_ADAPTER.source: MAMC_AGROHA_ADAPTER,
}
