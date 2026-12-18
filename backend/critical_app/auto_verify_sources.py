"""Exact official routes and bounded document or source lookups for verification."""
from collections.abc import Sequence
from datetime import datetime
from hashlib import sha256
import inspect
from pathlib import PurePosixPath
import re
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from critical_app.adapters import gem
from critical_app.adapters.aiims_jammu import SOURCE as AIIMS_JAMMU_SOURCE, document_route as aiims_jammu_document_route
from critical_app.adapters.bilaspur import BilaspurAdapter
from critical_app.adapters.browser_fetch import fetch_binary_via_browser
from critical_app.adapters.chamba import SOURCE as CHAMBA_SOURCE, chamba_attachment
from critical_app.adapters.gem_corrigenda import check_corrigendum
from critical_app.adapters.gem_global import GEM_GLOBAL_ORIGINAL
from critical_app.adapters.gem_public_status import ongoing_response
from critical_app.adapters.hll import (
    HOST as HLL_HOST,
    LISTING as HLL_LISTING,
    HLLAdapter,
    enrich_notice as enrich_hll_notice,
    first_party_url as hll_file_url,
)
from critical_app.adapters.jkmscl import LISTING as JKMSCL_LISTING, SOURCE_KEY as JKMSCL_SOURCE, document_url as jkmscl_document_url
from critical_app.adapters.kcgmc import NOTICE_PATH as KCGMC_NOTICE_PATH, SOURCE_KEY as KCGMC_SOURCE
from critical_app.adapters.institutional import (
    IGMC_SOURCE, IGMC_URL, UHSR_SOURCE, UHSR_URL, igmc_document, uhsr_document_url,
)
from critical_app.adapters.listings import stable_hash
from critical_app.adapters.public_http import (
    HTML_LIMIT,
    HttpProfile,
    check_robots,
    has_captcha,
    public_get,
)
from critical_app.adapters.punjab_institutions import ICMR, NHM, PATIALA, document_route as punjab_document_route
from critical_app.adapters.regional_institutions import (
    REGIONAL_ADAPTERS,
    aims_mohali_document,
    aimss_document,
    rpgmc_tanda_document,
)
from critical_app.adapters.rishikesh import LISTING as RISHIKESH_LISTING, RishikeshAdapter, document_url as rishikesh_document
from critical_app.adapters.shkm import SOURCE as SHKM_SOURCE, shkm_document
from critical_app.adapters.skims import SOURCE as SKIMS_SOURCE, document_url as skims_document_url
from critical_app.adapters.types import FetchError
from critical_app.amendment_documents import UPLOAD_HOST, upload_reference
from critical_app.delivery_geography import classify_delivery
from critical_app.document_extract import MAX_DOCUMENT_BYTES, OLE2_MAGIC

IST = ZoneInfo("Asia/Kolkata")
BILASPUR_LISTINGS = {page.url: page for page in BilaspurAdapter().pages}
HLL_LISTINGS = {page.url: page for page in HLLAdapter().pages}
BILASPUR = {"aiimsbilaspur.edu.in", "www.aiimsbilaspur.edu.in"}
HITES_HOSTS = frozenset({"api.hllhites.com", "hllhites.com"})
HITES_DOCUMENT_PATH = re.compile(r"/data/HITES/[^\\?#]{1,300}\.(pdf|xlsx?|docx?|zip)", re.I)
INSTITUTION_LISTINGS = {
    "bilaspur_listing": "aiims-bilaspur",
    "rishikesh_listing": "aiims-rishikesh",
    "hll_listing": "hll",
}
STATIC_AUTOMATIC_SOURCES: tuple[str, ...] = (
    "gem", "gem-global", *INSTITUTION_LISTINGS.values(), AIIMS_JAMMU_SOURCE, UHSR_SOURCE, IGMC_SOURCE,
    CHAMBA_SOURCE, SHKM_SOURCE, JKMSCL_SOURCE, ICMR, PATIALA, NHM, SKIMS_SOURCE, KCGMC_SOURCE,
    *REGIONAL_ADAPTERS.keys(),
)
DEFAULT_AUTO_DOCUMENT_EXTENSIONS: frozenset[str] = frozenset({
    "pdf", "doc", "docx", "xls", "xlsx", "csv", "odt", "zip",
})
GEM_DOCUMENT_HOSTS: frozenset[str] = frozenset({
    "bidplus.gem.gov.in",
    "bidplus-global.gem.gov.in",
})
# Narrowly scoped plain-HTTP opt-in ONLY for official portals whose port 443 rejects TLS 1.2+.
# Strict host allowlisting, pinned redirect hosts, and file magic-byte validation still apply.
PLAIN_HTTP_DOCUMENT_ALLOWLIST: dict[str, frozenset[str]] = {
    "hscc": frozenset({"hsccltd.co.in", "www.hsccltd.co.in"}),
}
# Generous per-request timeout profiles for official verification PDF downloads and
# slow government portals (TLS verification remains strictly enforced).
VERIFICATION_DOCUMENT_PROFILE = HttpProfile(socket_timeout=12.0, response_timeout=35.0)
GEM_VERIFICATION_PROFILE = HttpProfile(socket_timeout=12.0, response_timeout=45.0)
VERIFICATION_ROBOTS_PROFILE = HttpProfile(socket_timeout=12.0, response_timeout=20.0)
_DEFAULT_CHECK_ROBOTS = check_robots


def verification_http_profile(url: str) -> HttpProfile:
    """Select the verification HTTP timeout profile for a given official document/status URL."""
    host = (urlsplit(url).hostname or "").strip().lower()
    if host in GEM_DOCUMENT_HOSTS:
        return GEM_VERIFICATION_PROFILE
    return VERIFICATION_DOCUMENT_PROFILE


def _accepts_kwarg(fn, name: str) -> bool:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


def _verification_check_robots(url: str, robots_url: str, *, allowed_redirect_hosts=None) -> None:
    kwargs = {}
    if allowed_redirect_hosts:
        kwargs["allowed_redirect_hosts"] = allowed_redirect_hosts
    if check_robots is _DEFAULT_CHECK_ROBOTS:
        kwargs["profile"] = VERIFICATION_ROBOTS_PROFILE
    check_robots(url, robots_url, **kwargs)


def _verification_public_get(
    url: str,
    *,
    content_type,
    limit: int,
    allowed_redirect_hosts=None,
    profile: HttpProfile | None = None,
) -> bytes:
    kwargs = {"content_type": content_type, "limit": limit}
    if allowed_redirect_hosts:
        kwargs["allowed_redirect_hosts"] = allowed_redirect_hosts
    if profile is not None and _accepts_kwarg(public_get, "profile"):
        kwargs["profile"] = profile
    return public_get(url, **kwargs)


def _registered_adapters() -> dict:
    from critical_app.adapters import ADAPTERS
    return ADAPTERS


def _auto_document_adapters() -> list[tuple[str, object]]:
    return [
        (source_key, adapter)
        for source_key, adapter in _registered_adapters().items()
        if getattr(adapter, "auto_documents", False) or getattr(adapter, "browser_documents", False)
    ]


def automatic_sources() -> tuple[str, ...]:
    """Return static automatic sources plus any registered adapter declaring auto_documents = True."""
    dynamic = (source_key for source_key, _ in _auto_document_adapters())
    return tuple(dict.fromkeys((*STATIC_AUTOMATIC_SOURCES, *dynamic)))


class _DynamicAutomaticSources(Sequence):
    """Backward-compatible sequence view over automatic_sources()."""

    def _snapshot(self) -> tuple[str, ...]:
        return automatic_sources()

    def __getitem__(self, index):
        return self._snapshot()[index]

    def __len__(self) -> int:
        return len(self._snapshot())

    def __iter__(self):
        return iter(self._snapshot())

    def __contains__(self, item) -> bool:
        return item in self._snapshot()

    def count(self, value) -> int:
        return self._snapshot().count(value)

    def __repr__(self) -> str:
        return repr(self._snapshot())

    def __eq__(self, other) -> bool:
        if isinstance(other, _DynamicAutomaticSources):
            return self._snapshot() == other._snapshot()
        if isinstance(other, tuple):
            return self._snapshot() == other
        if isinstance(other, list):
            return list(self._snapshot()) == other
        return NotImplemented


AUTOMATIC_SOURCES = _DynamicAutomaticSources()
MIME = {
    "pdf": "application/pdf",
    "html": "text/html",
    "htm": "text/html",
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    "odt": "application/vnd.oasis.opendocument.text",
    "zip": "application/zip",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
}
ALLOWED_CONTENT_TYPES: dict[str, frozenset[str]] = {
    "pdf": frozenset({"application/pdf"}),
    "html": frozenset({"text/html"}),
    "htm": frozenset({"text/html"}),
    "csv": frozenset({"text/csv", "application/csv", "text/plain", "application/vnd.ms-excel"}),
    "xlsx": frozenset({"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/zip"}),
    "xls": frozenset({"application/vnd.ms-excel", "application/msexcel", "application/x-msexcel"}),
    "docx": frozenset({"application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/zip"}),
    "doc": frozenset({"application/msword", "application/vnd.ms-word", "application/rtf", "text/rtf"}),
    "odt": frozenset({"application/vnd.oasis.opendocument.text", "application/zip"}),
    "zip": frozenset({"application/zip", "application/x-zip-compressed", "multipart/x-zip"}),
    "jpg": frozenset({"image/jpeg", "image/pjpeg"}),
    "jpeg": frozenset({"image/jpeg", "image/pjpeg"}),
    "png": frozenset({"image/png"}),
}


def hites_document_route(value: str) -> tuple[str, str] | None:
    """Strictly validate and normalize an official HITES first-party document URL."""
    if not isinstance(value, str) or len(value) > 1600 or not value.isprintable():
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme != "https" or parsed.netloc not in HITES_HOSTS or parsed.query or parsed.fragment:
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
    match = HITES_DOCUMENT_PATH.fullmatch(path)
    if not match:
        return None
    kind = match.group(1).lower()
    if kind not in ALLOWED_CONTENT_TYPES:
        return None
    return urlunsplit(("https", parsed.netloc, quote(path, safe="/+&()_-."), "", "")), kind


def validate_document_magic(kind: str, body: bytes) -> bool:
    """Verify file magic bytes match the declared document format without silently treating non-PDFs as PDFs."""
    if not body or not isinstance(kind, str):
        return False
    ext = kind.lower()
    if ext == "pdf":
        return body.startswith(b"%PDF-")
    if ext in {"html", "htm"}:
        return b"\x00" not in body and not body.startswith(b"%PDF-")
    if ext == "csv":
        return b"\x00" not in body and not body.startswith(b"%PDF-")
    if ext in {"docx", "xlsx", "odt"}:
        return body.startswith(b"PK\x03\x04")
    if ext == "zip":
        return body.startswith((b"PK\x03\x04", b"PK\x05\x06"))
    if ext == "doc":
        return body.startswith(OLE2_MAGIC) or body.lstrip().startswith(b"{\\rtf")
    if ext == "xls":
        return body.startswith(OLE2_MAGIC)
    if ext in {"jpg", "jpeg"}:
        return body.startswith(b"\xff\xd8\xff")
    if ext == "png":
        return body.startswith(b"\x89PNG\r\n\x1a\n")
    return False


def _adapter_hosts(adapter) -> frozenset[str]:
    hosts = getattr(adapter, "document_hosts", ()) or ()
    return frozenset(h.strip().lower() for h in hosts if isinstance(h, str) and h.strip())


def _adapter_extensions(adapter) -> frozenset[str]:
    declared = getattr(adapter, "document_extensions", None)
    if declared is None:
        return DEFAULT_AUTO_DOCUMENT_EXTENSIONS
    normalized = {ext.strip().lower().lstrip(".") for ext in declared if isinstance(ext, str) and ext.strip()}
    return frozenset(normalized & set(ALLOWED_CONTENT_TYPES))


def _adapter_allowed_redirect_hosts(url: str) -> frozenset[str]:
    host = (urlsplit(url).hostname or "").strip().lower()
    if not host:
        return frozenset()
    redirect_hosts: set[str] = set()
    for _, adapter in _auto_document_adapters():
        if host in _adapter_hosts(adapter):
            declared = getattr(adapter, "allowed_redirect_hosts", ()) or ()
            redirect_hosts.update(h.strip().lower() for h in declared if isinstance(h, str) and h.strip())
    return frozenset(redirect_hosts)


def _browser_document_adapter_for_url(url: str) -> object | None:
    host = (urlsplit(url).hostname or "").strip().lower()
    if not host:
        return None
    for _, adapter in _registered_adapters().items():
        if not getattr(adapter, "browser_documents", False):
            continue
        declared_redirects = {
            h.strip().lower()
            for h in (getattr(adapter, "allowed_redirect_hosts", ()) or ())
            if isinstance(h, str) and h.strip()
        }
        if host in (_adapter_hosts(adapter) | declared_redirects):
            return adapter
    return None


def _plain_http_allowed_hosts(url: str, *, source_key: str | None = None) -> frozenset[str]:
    """Return the pinned plain-HTTP host allowlist if `url` is explicitly opted in, else empty."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return frozenset()
    if (parsed.scheme or "").lower() != "http":
        return frozenset()
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return frozenset()
    if source_key is not None:
        allowed = PLAIN_HTTP_DOCUMENT_ALLOWLIST.get(source_key)
        if not allowed or host not in allowed:
            return frozenset()
        adapter = _registered_adapters().get(source_key)
        if adapter is None or not (
            getattr(adapter, "auto_documents", False) or getattr(adapter, "browser_documents", False)
        ):
            return frozenset()
        return allowed if host in _adapter_hosts(adapter) else frozenset()
    for adapter_key, adapter in _auto_document_adapters():
        allowed = PLAIN_HTTP_DOCUMENT_ALLOWLIST.get(adapter_key)
        if allowed and host in allowed and host in _adapter_hosts(adapter):
            return allowed
    return frozenset()


def is_plain_http_document_allowed(url: str, *, source_key: str | None = None) -> bool:
    """Return True only for explicitly allowlisted plain-HTTP official document sources/hosts."""
    return bool(_plain_http_allowed_hosts(url, source_key=source_key))


def _dynamic_adapter_document_route(value: str, parsed, *, source_key: str | None = None) -> tuple[str, str] | None:
    host = (parsed.netloc or "").strip().lower()
    if not host:
        return None
    input_scheme = (parsed.scheme or "").lower()
    for adapter_key, adapter in _auto_document_adapters():
        if source_key is not None and adapter_key != source_key:
            continue
        if host not in _adapter_hosts(adapter):
            continue
        if input_scheme == "http" and not _plain_http_allowed_hosts(value, source_key=adapter_key):
            continue
        custom_router = getattr(adapter, "document_route", None)
        if callable(custom_router):
            route = custom_router(value)
            if route is not None:
                route_url, route_kind = route
                route_kind = (route_kind or "").lower()
                if isinstance(route_url, str) and route_kind in ALLOWED_CONTENT_TYPES:
                    route_scheme = (urlsplit(route_url).scheme or "").lower()
                    if route_scheme == "http" and not _plain_http_allowed_hosts(route_url, source_key=adapter_key):
                        continue
                    if route_scheme not in {"https", "http"}:
                        continue
                    return route_url, route_kind
            continue
        if input_scheme != "https":
            continue
        if parsed.query or parsed.fragment:
            continue
        path = unquote(parsed.path, errors="replace")
        if (
            not path
            or not all(ch == "\xa0" or ch.isprintable() for ch in path)
            or any(bad in path for bad in ("\\", "\x00", "?", "#", "%", "\ufffd"))
            or "//" in path
            or any(part in {".", ".."} for part in path.split("/"))
        ):
            continue
        kind = PurePosixPath(path).suffix.lower().lstrip(".")
        if kind in _adapter_extensions(adapter):
            return urlunsplit(("https", parsed.netloc, quote(path, safe="/+&()_-.~"), "", "")), kind
    return None


def document_route(value, *, source_key: str | None = None):
    if not isinstance(value, str) or len(value) > 1600 or not value.isprintable():
        return None
    try:
        url = urlsplit(value)
        if url.scheme == "http":
            if not _plain_http_allowed_hosts(value, source_key=source_key):
                return None
            return _dynamic_adapter_document_route(value, url, source_key=source_key)
        if url.scheme != "https":
            return None
        if url.netloc == UPLOAD_HOST:
            return (value, "pdf") if upload_reference(value) else None
        if url.netloc in HITES_HOSTS:
            return hites_document_route(value)
        if url.netloc in {"www.aiimsjammu.edu.in", "aiimsjammu.edu.in"}:
            return aiims_jammu_document_route(value)
        if url.netloc == "aimsmohali.punjab.gov.in":
            link = aims_mohali_document("https://aimsmohali.punjab.gov.in/en/tenders/", value)
            return (link, "pdf") if link else None
        if url.netloc == "aimsschamiana.edu.in":
            link = aimss_document("https://aimsschamiana.edu.in/tender.php", value)
            return (link, "pdf") if link else None
        if url.netloc in {"rpgmc.ac.in", "www.rpgmc.ac.in"}:
            return rpgmc_tanda_document("https://rpgmc.ac.in/tenders/", value)
        if url.netloc in {"www.icmr.gov.in", "tenders.gmcpatiala.edu.in", "nhm.punjab.gov.in"}:
            return punjab_document_route(value)
        if url.netloc == "igmcshimla.edu.in":
            link = igmc_document(IGMC_URL, value)
            return (link[1], "pdf") if link else None
        if url.netloc == "uhsr.ac.in":
            link = uhsr_document_url(UHSR_URL, value)
            return (link, "pdf") if link else None
        if url.netloc == "gmcmewat.ac.in":
            link = shkm_document(value)
            return (link[1], "pdf") if link else None
        if url.netloc == "gmcchamba.edu.in":
            link = chamba_attachment(value)
            return link if link and link[1] == "pdf" else None
        if url.netloc == "skims.ac.in":
            link = skims_document_url(value)
            return (link, "pdf") if link else None
        if url.netloc == "kcgmc.edu.in":
            if not url.query and not url.fragment and KCGMC_NOTICE_PATH.fullmatch(url.path):
                return f"https://kcgmc.edu.in{url.path}", "pdf"
            return None
        if url.netloc == urlsplit(HLL_HOST).netloc:
            return (value, "pdf") if hll_file_url(value, "/file/download/reference/") else None
        if url.netloc == urlsplit(JKMSCL_LISTING).netloc and url.path.startswith("/pdf/"):
            link = jkmscl_document_url(JKMSCL_LISTING, [value])
            return (link, "pdf") if link and link.casefold().endswith(".pdf") else None
        path = unquote(url.path)
        if (url.query or url.fragment or not path.isprintable()
                or any(c in path for c in ("\\", "?", "#", "%")) or "//" in path
                or any(part in {".", ".."} for part in path.split("/"))):
            return _dynamic_adapter_document_route(value, url)
        if url.netloc == "bidplus.gem.gov.in" and re.fullmatch(
            r"/(?:showbidDocument|showradocumentPdf|showdirectradocumentPdf)/[1-9][0-9]{0,17}", path,
        ):
            return value, "pdf"
        if url.netloc == "bidplus-global.gem.gov.in" and GEM_GLOBAL_ORIGINAL.fullmatch(path):
            return urlunsplit(("https", url.netloc, path, "", "")), "pdf"
        kind = PurePosixPath(path).suffix.lower()[1:]
        if url.netloc in BILASPUR and path.startswith("/sites/default/files/") and kind in MIME:
            return urlunsplit(("https", url.netloc, quote(path,safe="/-._~"), "", "")), kind
        if url.netloc == "aiimsrishikesh.edu.in" and rishikesh_document(RISHIKESH_LISTING, value):
            return urlunsplit(("https", url.netloc, quote(path,safe="/-._~"), "", "")), "pdf"
        dynamic = _dynamic_adapter_document_route(value, url)
        if dynamic is not None:
            return dynamic
    except (UnicodeError, ValueError):
        pass
    return None


def retrieve_document(url, *, source_key: str | None = None):
    route = document_route(url) if source_key is None else document_route(url, source_key=source_key)
    if not route:
        raise FetchError("UNSUPPORTED_ROUTE", "No reviewed public attachment route is available.")
    url, kind = route
    kind = (kind or "").lower()
    allowed = ALLOWED_CONTENT_TYPES.get(kind)
    if not allowed:
        raise FetchError(
            "UNSUPPORTED_FORMAT",
            f"The official attachment format '{kind or 'unknown'}' is not supported for automated retrieval.",
        )
    parsed = urlsplit(url)
    scheme = (parsed.scheme or "").lower()
    plain_http_hosts = frozenset()
    if scheme == "http":
        plain_http_hosts = _plain_http_allowed_hosts(url, source_key=source_key)
        if not plain_http_hosts:
            raise FetchError("UNSUPPORTED_ROUTE", "Plain HTTP document retrieval is not permitted for this source or host.")
        redirect_hosts = plain_http_hosts
    elif scheme == "https":
        redirect_hosts = _adapter_allowed_redirect_hosts(url)
    else:
        raise FetchError("UNSUPPORTED_ROUTE", "No reviewed public attachment route is available.")
    robots_url = f"{scheme}://{parsed.netloc}/robots.txt"
    browser_adapter = _browser_document_adapter_for_url(url)
    with gem.host_request_slot(parsed.hostname or ""):
        if browser_adapter is not None:
            doc_hosts = _adapter_hosts(browser_adapter) | redirect_hosts
            referer = getattr(browser_adapter, "document_referer", None)
            if callable(referer):
                referer = referer(url)
            body, _content_type, _final_url = fetch_binary_via_browser(
                url,
                robots_url=robots_url,
                referer=referer,
                allowed_hosts=doc_hosts,
                limit=MAX_DOCUMENT_BYTES,
                use_chromium_default_ua=getattr(browser_adapter, "use_chromium_default_ua", True),
                check_robots_in_browser=getattr(browser_adapter, "check_robots_in_browser", True),
                allowed_content_types=allowed | {"application/octet-stream"},
            )
        elif redirect_hosts:
            _verification_check_robots(url, robots_url, allowed_redirect_hosts=redirect_hosts)
            body = _verification_public_get(
                url,
                content_type=allowed | {"application/octet-stream"},
                limit=MAX_DOCUMENT_BYTES,
                allowed_redirect_hosts=redirect_hosts,
                profile=verification_http_profile(url),
            )
        else:
            _verification_check_robots(url, robots_url)
            body = _verification_public_get(
                url,
                content_type=allowed | {"application/octet-stream"},
                limit=MAX_DOCUMENT_BYTES,
                profile=verification_http_profile(url),
            )
    if kind not in {"html", "htm"} and body.lstrip().startswith(b"<"):
        if has_captcha(body[:2_000_000].decode("utf-8", errors="replace")):
            raise FetchError("CAPTCHA_REQUIRED", "The portal requested human verification.")
        raise FetchError("UNEXPECTED_RESPONSE", "The official attachment returned HTML instead of a document.")
    if not validate_document_magic(kind, body):
        raise FetchError("UNEXPECTED_RESPONSE", "The official attachment had an unexpected file header.")
    if kind in {"html", "htm"} and has_captcha(body.decode("utf-8", errors="replace")):
        raise FetchError("CAPTCHA_REQUIRED", "The portal requested human verification.")
    return body, kind


def _hll_reference_matches(notice, expected):
    if not expected:
        return False
    ref = (notice.get("reference") or "").upper()
    inst = (notice.get("institution_reference") or "").upper()
    if ref == expected or inst == expected:
        return True
    short = re.fullmatch(r"HLL/.+ & GEM/([0-9]{4})/([1-9][0-9]{3,17})", inst)
    if short:
        year, number = short.groups()
        return expected in {f"GEM/{year}/B/{number}", f"GEM/{year}/R/{number}"}
    return False


def _enrich_hll_notice(notice):
    if "listing_notice_id" in notice:
        return None
    detail_url = notice.get("notice_url")
    if not detail_url or not hll_file_url(detail_url, "/tender/view/reference/"):
        return None
    _verification_check_robots(detail_url, HLL_HOST + "/robots.txt")
    body = _verification_public_get(
        detail_url,
        content_type="text/html",
        limit=HTML_LIMIT,
        profile=VERIFICATION_DOCUMENT_PROFILE,
    )
    try:
        enrich_hll_notice(notice, body.decode("utf-8-sig"))
    except (ValueError, UnicodeError):
        if has_captcha(body.decode("utf-8", errors="replace")):
            raise FetchError("CAPTCHA_REQUIRED", "HLL requested a CAPTCHA for a tender detail.") from None
        raise FetchError("PARSE_ERROR", "An HLL tender detail no longer matches its listing.") from None
    return sha256(body).hexdigest()


def _normalize_hll_notice(notice):
    if not notice.get("listed_end_date") and notice.get("listed_end_date_text"):
        day, _ = indian_deadline(" ".join(str(notice["listed_end_date_text"]).split()))
        if day:
            notice["listed_end_date"] = day.isoformat()
    return notice


def _merge_hll_supplementals(primary, supplementals):
    linked = list(primary.get("linked_notices") or [])
    seen = {link["url"] for link in linked if isinstance(link, dict) and link.get("url")}
    if primary.get("url"):
        seen.add(primary["url"])
    unreviewed = primary.get("unreviewed_related_count", 0)
    for supp in supplementals:
        added = 0
        candidates = []
        supp_url = supp.get("url")
        if isinstance(supp_url, str) and hll_file_url(supp_url, "/file/download/reference/"):
            candidates.append({"label": supp.get("listing_title") or "Amendment", "url": supp_url})
        for item in supp.get("linked_notices") or ():
            if isinstance(item, dict) and item.get("url"):
                candidates.append(item)
        for item in candidates:
            if item["url"] not in seen:
                seen.add(item["url"])
                linked.append(item)
                added += 1
        supp_unreviewed = supp.get("unreviewed_related_count", 0)
        unreviewed += supp_unreviewed
        if added == 0 and supp_unreviewed == 0:
            unreviewed += 1
    primary["linked_notices"] = linked
    primary["unreviewed_related_count"] = unreviewed


def fetch_listing(kind, url, reference):
    if kind == "bilaspur_listing" and url in BILASPUR_LISTINGS:
        page = BilaspurAdapter().fetch(BILASPUR_LISTINGS[url])
        return page.data, page.content_fingerprint
    if kind == "rishikesh_listing" and url == RISHIKESH_LISTING:
        adapter = RishikeshAdapter()
        page = adapter.fetch(adapter.plan()[0])
        return page.data, page.content_fingerprint
    if kind == "hll_listing" and url in HLL_LISTINGS:
        adapter = HLLAdapter()
        expected = (reference or "").upper()
        notices = []
        fingerprints = []
        for page in adapter.plan_deep():
            fetched = adapter.fetch(page)
            fingerprints.append(fetched.content_fingerprint)
            notices.extend(fetched.data)
            if expected and any(
                n.get("kind") != "supplemental" and _hll_reference_matches(n, expected)
                for n in fetched.data
            ):
                break
        matched = [n for n in notices if _hll_reference_matches(n, expected)] if expected else []
        for notice in matched:
            extra = _enrich_hll_notice(notice)
            if extra:
                fingerprints.append(extra)
        for notice in notices:
            _normalize_hll_notice(notice)
        primaries = [n for n in matched if n.get("kind") != "supplemental"]
        supplementals = [n for n in matched if n.get("kind") == "supplemental"]
        if len(primaries) == 1 and supplementals:
            _merge_hll_supplementals(primaries[0], supplementals)
        digest = fingerprints[0] if len(fingerprints) == 1 else stable_hash(*fingerprints)
        return [n for n in notices if n.get("kind") != "supplemental"], digest
    if kind == "gem_status" and gem.BID_NUMBER.fullmatch(reference) and url == gem.LISTING:
        with gem.host_request_slot(gem.LISTING):
            _verification_check_robots(gem.LISTING, gem.ROBOTS)
            _verification_check_robots(gem.SEARCH, gem.ROBOTS)
            session = gem.public_search_session()
            body = ongoing_response(reference, session)
            try:
                notices, _ = gem.parse_result_page(body.decode("utf-8-sig"), 1, include_portal_identity=True)
                matching = [notice for notice in notices if notice["reference"] == reference]
                if len(matching) == 1:
                    matching[0]["gem_amendment"] = check_corrigendum(session, matching[0])
                return notices, sha256(body).hexdigest()
            except (UnicodeError, TypeError, ValueError, OverflowError):
                if has_captcha(body.decode("utf-8", errors="replace")):
                    raise FetchError("CAPTCHA_REQUIRED", "The portal requested human verification.") from None
                raise FetchError("PARSE_ERROR", "The official bid status response could not be interpreted.") from None
    raise FetchError("UNSUPPORTED_ROUTE", "This source has no reviewed status or amendment lookup.")


def indian_deadline(value):
    if not value:
        return None, None
    for day_format in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d"):
        for suffix in (" %H:%M:%S", " %H:%M", " %I:%M %p", ""):
            try:
                parsed = datetime.strptime(value.strip(), day_format+suffix)
                return parsed.date(), parsed.replace(tzinfo=IST) if suffix else None
            except ValueError:
                continue
    return None, None


def delivery_region(address, office=""):
    return classify_delivery(address, office).region_key


