"""Bounded HTTP fetches with safe redirects, robots pacing, compression, and scoped TLS CAs."""

from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from http.client import HTTPException, RemoteDisconnected
import logging
from math import ceil, isfinite
from pathlib import Path
import re
import ssl
from threading import Lock
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener
import zlib

import certifi
import truststore

from critical_app.processing_metrics import measure

from .types import FetchError

log = logging.getLogger(__name__)

USER_AGENT = "Mozilla/5.0 (compatible; CriticalCareTenderIntelligence/1.0; +local-personal-index)"
ROBOTS_USER_AGENT = "criticalcaretenderintelligence"
DEFAULT_ACCEPT_LANGUAGE = "en-IN,en-US;q=0.9,en;q=0.8"
DEFAULT_HTML_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
SOCKET_TIMEOUT = 8
RESPONSE_TIMEOUT = 15
ROBOTS_LIMIT = 512_000
HTML_LIMIT = 2_000_000
MAX_REDIRECTS = 5
MAX_CRAWL_DELAY_SECONDS = 30.0
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
DISCONNECT_BACKOFF = (0.3, 0.6, 1.0, 1.5)
TLS_CONTEXT = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
CA_BUNDLE_DIR = Path(__file__).resolve().parent / "ca"

TRANSIENT_DISCONNECTS = (RemoteDisconnected, ConnectionResetError)

_RATE_LIMIT_LOCK = Lock()
_HOST_LAST_REQUEST: dict[str, float] = {}
_HOST_CRAWL_DELAYS: dict[str, float] = {}
_SSL_CONTEXT_LOCK = Lock()
_SCOPED_SSL_CONTEXTS: dict[tuple[str, tuple[str, ...], bool], ssl.SSLContext] = {}


@dataclass(frozen=True)
class HttpProfile:
    """Per-source or per-host HTTP configuration (never weakens TLS verification)."""

    user_agent: str = USER_AGENT
    accept: str | None = None
    accept_language: str = DEFAULT_ACCEPT_LANGUAGE
    extra_headers: tuple[tuple[str, str], ...] = ()
    allowed_redirect_hosts: frozenset[str] = frozenset()
    max_redirects: int = MAX_REDIRECTS
    ca_bundle_files: tuple[str, ...] = ()
    allow_legacy_renegotiation: bool = False
    max_crawl_delay: float = MAX_CRAWL_DELAY_SECONDS
    socket_timeout: float | None = None
    response_timeout: float | None = None


@dataclass(frozen=True)
class PublicResponse:
    """Resolved public HTTP response body plus redirect/metadata tracking."""

    body: bytes
    final_url: str
    status: int = 200
    content_type: str = ""
    redirect_chain: tuple[str, ...] = ()
    content_encoding: str = "identity"


DEFAULT_HTTP_PROFILE = HttpProfile()
SOURCE_HTTP_PROFILES: dict[str, HttpProfile] = {}
HOST_HTTP_PROFILES: dict[str, HttpProfile] = {}
SCOPED_CA_BUNDLES: dict[str, tuple[str, ...]] = {}
LEGACY_RENEGOTIATION_HOSTS: set[str] = {
    "phsc.punjab.gov.in",
    "www.phsc.punjab.gov.in",
}


def _normalize_host(host: str | None) -> str:
    return (host or "").strip().lower()


def register_source_profile(source_key: str, profile: HttpProfile) -> HttpProfile:
    SOURCE_HTTP_PROFILES[source_key] = profile
    return profile


def register_host_profile(host: str, profile: HttpProfile) -> HttpProfile:
    HOST_HTTP_PROFILES[_normalize_host(host)] = profile
    return profile


def register_scoped_ca_bundle(host: str, *pem_files: str) -> None:
    normalized = _normalize_host(host)
    if not normalized:
        raise ValueError("Host is required for a scoped CA bundle.")
    SCOPED_CA_BUNDLES[normalized] = tuple(pem_files)


def register_legacy_renegotiation_host(host: str) -> None:
    """Allow OpenSSL OP_LEGACY_SERVER_CONNECT for a specific host while keeping strict TLS verification."""
    normalized = _normalize_host(host)
    if not normalized:
        raise ValueError("Host is required for legacy TLS renegotiation registration.")
    LEGACY_RENEGOTIATION_HOSTS.add(normalized)


def _merge_profiles(base: HttpProfile, override: HttpProfile) -> HttpProfile:
    return HttpProfile(
        user_agent=override.user_agent if override.user_agent != USER_AGENT else base.user_agent,
        accept=override.accept if override.accept is not None else base.accept,
        accept_language=(
            override.accept_language if override.accept_language != DEFAULT_ACCEPT_LANGUAGE else base.accept_language
        ),
        extra_headers=tuple(dict((*base.extra_headers, *override.extra_headers)).items()),
        allowed_redirect_hosts=base.allowed_redirect_hosts | override.allowed_redirect_hosts,
        max_redirects=override.max_redirects if override.max_redirects != MAX_REDIRECTS else base.max_redirects,
        ca_bundle_files=tuple(dict.fromkeys((*base.ca_bundle_files, *override.ca_bundle_files))),
        allow_legacy_renegotiation=base.allow_legacy_renegotiation or override.allow_legacy_renegotiation,
        max_crawl_delay=(
            override.max_crawl_delay if override.max_crawl_delay != MAX_CRAWL_DELAY_SECONDS else base.max_crawl_delay
        ),
        socket_timeout=override.socket_timeout if override.socket_timeout is not None else base.socket_timeout,
        response_timeout=override.response_timeout if override.response_timeout is not None else base.response_timeout,
    )


def resolve_http_profile(
    url: str,
    *,
    source_key: str | None = None,
    profile: HttpProfile | None = None,
) -> HttpProfile:
    host = _normalize_host(urlsplit(url).hostname)
    resolved = DEFAULT_HTTP_PROFILE
    host_profile = HOST_HTTP_PROFILES.get(host)
    if host_profile is not None:
        resolved = _merge_profiles(resolved, host_profile)
    if source_key and source_key in SOURCE_HTTP_PROFILES:
        resolved = _merge_profiles(resolved, SOURCE_HTTP_PROFILES[source_key])
    if profile is not None:
        resolved = _merge_profiles(resolved, profile)
    scoped_pems = SCOPED_CA_BUNDLES.get(host, ())
    legacy_reneg = resolved.allow_legacy_renegotiation or (host in LEGACY_RENEGOTIATION_HOSTS)
    if scoped_pems or legacy_reneg != resolved.allow_legacy_renegotiation:
        merged_pems = tuple(dict.fromkeys((*resolved.ca_bundle_files, *scoped_pems)))
        resolved = HttpProfile(
            user_agent=resolved.user_agent,
            accept=resolved.accept,
            accept_language=resolved.accept_language,
            extra_headers=resolved.extra_headers,
            allowed_redirect_hosts=resolved.allowed_redirect_hosts,
            max_redirects=resolved.max_redirects,
            ca_bundle_files=merged_pems,
            allow_legacy_renegotiation=legacy_reneg,
            max_crawl_delay=resolved.max_crawl_delay,
            socket_timeout=resolved.socket_timeout,
            response_timeout=resolved.response_timeout,
        )
    return resolved


def _resolve_ca_pem_path(entry: str | Path) -> Path:
    candidate = Path(entry)
    if not candidate.is_absolute():
        resolved = (CA_BUNDLE_DIR / candidate).resolve()
        ca_root = CA_BUNDLE_DIR.resolve()
        if ca_root not in resolved.parents:
            raise ValueError(f"Scoped CA bundle path escapes CA directory: {entry}")
    else:
        resolved = candidate.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Scoped CA bundle file not found: {resolved}")
    return resolved


def build_ssl_context(
    host: str | None = None,
    *,
    ca_bundle_files: tuple[str | Path, ...] = (),
    allow_legacy_renegotiation: bool = False,
) -> ssl.SSLContext:
    """Return default system TLS context, or a strictly verified scoped context with extra CAs / legacy renegotiation."""
    normalized_host = _normalize_host(host)
    entries = tuple(dict.fromkeys((*SCOPED_CA_BUNDLES.get(normalized_host, ()), *ca_bundle_files)))
    legacy = bool(allow_legacy_renegotiation or (normalized_host in LEGACY_RENEGOTIATION_HOSTS))
    if not entries and not legacy:
        return TLS_CONTEXT

    pem_paths = tuple(_resolve_ca_pem_path(entry) for entry in entries)
    cache_key = (normalized_host, tuple(str(path) for path in pem_paths), legacy)
    with _SSL_CONTEXT_LOCK:
        cached = _SCOPED_SSL_CONTEXTS.get(cache_key)
        if cached is not None:
            return cached
        ctx = ssl.create_default_context(cafile=certifi.where())
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        for pem_path in pem_paths:
            ctx.load_verify_locations(cafile=str(pem_path))
        if pem_paths:
            log.info(
                "Using scoped TLS intermediate CA bundle for host %s: %s",
                normalized_host or "<unspecified>",
                ", ".join(path.name for path in pem_paths),
            )
        if legacy:
            ctx.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0)
            log.info(
                "Using scoped legacy TLS renegotiation (OP_LEGACY_SERVER_CONNECT) with strict certificate verification for host %s.",
                normalized_host or "<unspecified>",
            )
        _SCOPED_SSL_CONTEXTS[cache_key] = ctx
        return ctx


def reset_rate_limiter() -> None:
    """Clear per-host crawl-delay pacing state (intended for tests)."""
    with _RATE_LIMIT_LOCK:
        _HOST_LAST_REQUEST.clear()
        _HOST_CRAWL_DELAYS.clear()


def host_crawl_delay(host: str) -> float | None:
    with _RATE_LIMIT_LOCK:
        return _HOST_CRAWL_DELAYS.get(_normalize_host(host))


def _record_host_request(host: str) -> None:
    normalized = _normalize_host(host)
    if not normalized:
        return
    with _RATE_LIMIT_LOCK:
        _HOST_LAST_REQUEST[normalized] = monotonic()


def _wait_for_host_pacing(host: str, delay_override: float | None = None, *, require_initial_wait: bool = False) -> float:
    normalized = _normalize_host(host)
    if not normalized:
        return 0.0
    with _RATE_LIMIT_LOCK:
        delay = delay_override if delay_override is not None else _HOST_CRAWL_DELAYS.get(normalized, 0.0)
        if delay <= 0:
            return 0.0
        now = monotonic()
        last = _HOST_LAST_REQUEST.get(normalized)
        if last is None:
            wait = delay if require_initial_wait else 0.0
        else:
            wait = max(0.0, delay - (now - last))
    if wait > 0:
        log.info("Honouring robots crawl delay for %s: waiting %.2fs.", normalized, wait)
        sleep(wait)
        with _RATE_LIMIT_LOCK:
            # Mark pacing satisfied for the immediately following request without double-sleeping.
            _HOST_LAST_REQUEST[normalized] = monotonic() - delay
    return wait


def is_remote_disconnect(error) -> bool:
    return isinstance(error, TRANSIENT_DISCONNECTS) or isinstance(getattr(error, "reason", None), TRANSIENT_DISCONNECTS)


def error_type_name(error) -> str:
    reason = getattr(error, "reason", None)
    return type(reason if isinstance(reason, BaseException) else error).__name__


def safe_target(url: str) -> str:
    parsed = urlsplit(url)
    return f"{parsed.netloc}{parsed.path or '/'}"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_redirect_target(
    current_url: str,
    location: str,
    *,
    status: int,
    allowed_hosts: frozenset[str] | set[str],
) -> str:
    """Validate a single redirect hop against scheme, maintenance, and host allowlist rules."""
    location = (location or "").strip()
    if not location:
        raise FetchError("REDIRECT_DISALLOWED", "The source moved the verified endpoint.", http_status=status)

    current = urlsplit(current_url)
    target_url = urljoin(current_url, location)
    target = urlsplit(target_url)

    if target.path.lower().endswith("/announcement.html") or location.lower().endswith("/announcement.html"):
        raise FetchError(
            "REDIRECT_DISALLOWED",
            "The source redirected to a portal maintenance announcement (Announcement.html).",
            http_status=status,
        )

    current_scheme = current.scheme.lower()
    target_scheme = target.scheme.lower()
    if target_scheme not in {"http", "https"}:
        raise FetchError("REDIRECT_DISALLOWED", "The source redirected to an unsupported URL scheme.", http_status=status)
    if current_scheme == "https" and target_scheme != "https":
        raise FetchError(
            "REDIRECT_DISALLOWED",
            "The source attempted an insecure HTTPS-to-HTTP redirect.",
            http_status=status,
        )

    current_host = _normalize_host(current.hostname)
    target_host = _normalize_host(target.hostname)
    normalized_allowed = {_normalize_host(h) for h in allowed_hosts if h}
    if not target_host or (target_host != current_host and target_host not in normalized_allowed):
        raise FetchError(
            "REDIRECT_DISALLOWED",
            f"The source redirected to a non-allowlisted host ({target_host or 'unknown'}).",
            http_status=status,
        )
    return target_url


class BoundedRedirectHandler(HTTPRedirectHandler):
    """Safe, bounded redirect handler for callers constructing custom urllib openers."""

    def __init__(self, *, allowed_hosts: frozenset[str] | set[str] = frozenset(), max_redirects: int = MAX_REDIRECTS):
        super().__init__()
        self.allowed_hosts = frozenset(_normalize_host(h) for h in allowed_hosts if h)
        self.max_redirects = max_redirects

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if code not in REDIRECT_STATUSES:
            return None
        hops = getattr(req, "_bounded_redirect_hops", 0)
        if hops >= self.max_redirects:
            return None
        origin_host = _normalize_host(urlsplit(req.full_url).hostname)
        try:
            target_url = validate_redirect_target(
                req.full_url,
                newurl,
                status=code,
                allowed_hosts=self.allowed_hosts | {origin_host},
            )
        except FetchError:
            return None
        next_req = super().redirect_request(req, fp, code, msg, headers, target_url)
        if next_req is not None:
            next_req._bounded_redirect_hops = hops + 1
        return next_req


def retry_after(value):
    if value is None:
        return None
    value = value.strip()
    if re.fullmatch(r"[0-9]{1,10}", value):
        return int(value)
    try:
        retry_time = parsedate_to_datetime(value)
        if retry_time.tzinfo is None:
            retry_time = retry_time.replace(tzinfo=timezone.utc)
        return max(0, ceil((retry_time - datetime.now(timezone.utc)).total_seconds()))
    except (TypeError, ValueError, OverflowError):
        return None


class CaptchaControls(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"input", "textarea"} and (attrs.get("type") or "").lower() != "hidden" and any(
            re.search(r"captcha", attrs.get(name) or "", re.IGNORECASE)
            for name in ("name", "id")
        ):
            self.found = True
        if tag in {"input", "textarea", "img"} and any(
            re.search(r"\bcaptcha\b", attrs.get(name) or "", re.IGNORECASE)
            for name in ("placeholder", "aria-label", "alt")
        ):
            self.found = True


def has_captcha(html):
    controls = CaptchaControls()
    controls.feed(html)
    return controls.found


_WAF_ALWAYS_PATTERNS = (
    re.compile(r"the requested url was rejected", re.I),
    re.compile(r"please consult with your administrator", re.I),
    re.compile(r"your support id is\s*[:#]?\s*[0-9a-z-]+", re.I),
    re.compile(r"you don'?t have permission to access\b", re.I),
    re.compile(r"incapsula incident id|_incapsula_resource|request unsuccessful\.\s*incapsula", re.I),
    re.compile(r"cloudflare ray id|cf-error-details|cf-browser-verification|attention required!\s*\|\s*cloudflare", re.I),
    re.compile(r"<title[^>]*>[^<]*(?:request rejected|access denied|attention required|403 forbidden|just a moment)[^<]*</title>", re.I),
    re.compile(r"<h[12][^>]*>[^<]*(?:request rejected|access denied|attention required|403 forbidden)[^<]*</h[12]>", re.I),
)
_WAF_SHORT_PAGE_PATTERNS = (
    re.compile(r"\brequest rejected\b", re.I),
    re.compile(r"\baccess denied\b", re.I),
    re.compile(r"\battention required\b", re.I),
)
_HTML_DOCUMENT_RE = re.compile(
    r"(?:^\s*<(?:!doctype\s+html|html|head|body|title|meta|div|p|h[1-6]|script|!--)|<(?:!doctype\s+html|html|head|body)\b|</(?:html|head|body|title|div|p)>)",
    re.I,
)
_HTML_TAIL_START_RE = re.compile(r"(?im)^[ \t]*<(?:!doctype\s+html\b|html\b)")
_HTML_SCRIPT_OR_STYLE_RE = re.compile(r"(?is)<(script|style)\b[^>]*>.*?</\1>")
_ROBOTS_DIRECTIVE_RE = re.compile(r"(?im)(?:^|>)\s*user-agent\s*:")
_ROBOTS_RULE_DIRECTIVE_RE = re.compile(
    r"(?im)(?:^|>)\s*(?:allow|disallow|crawl-delay|request-rate|sitemap)\s*:"
)
_ROBOTS_MISSING_REDIRECT_PATHS = frozenset({
    "/",
    "/404",
    "/404.htm",
    "/404.html",
    "/404.php",
    "/404.aspx",
    "/not-found",
    "/notfound",
    "/page-not-found",
    "/error",
    "/error.htm",
    "/error.html",
    "/error.php",
    "/error.aspx",
    "/errorpage",
    "/errorpage.aspx",
    "/error_page",
    "/error_page.htm",
    "/error_page.html",
    "/index.php",
    "/index.html",
    "/index.htm",
    "/index.aspx",
    "/default.aspx",
    "/default.htm",
    "/default.html",
    "/home",
    "/home.php",
    "/home.html",
    "/home.htm",
})
_ROBOTS_MISSING_PATH_RE = re.compile(
    r"^/(?:error|404|not[-_]?found|page[-_]?not[-_]?found)(?:/404)?(?:\.[a-z0-9]{1,5})?$",
    re.I,
)


def detect_waf_or_captcha(text: str) -> str | None:
    """Inspect response text/HTML for CAPTCHA controls or WAF access-denial pages."""
    if not text:
        return None
    if has_captcha(text):
        return "CAPTCHA_REQUIRED"
    sample = text[:65_536]
    for pattern in _WAF_ALWAYS_PATTERNS:
        if pattern.search(sample):
            return "ACCESS_DENIED"
    if len(text) <= 20_000:
        for pattern in _WAF_SHORT_PAGE_PATTERNS:
            if pattern.search(sample):
                return "ACCESS_DENIED"
    return None


def is_waf_block_html(text: str) -> bool:
    """Return True when text/HTML matches a known WAF / Access Denied block page."""
    return detect_waf_or_captcha(text) == "ACCESS_DENIED"


def _looks_like_html(text: str) -> bool:
    stripped = text.lstrip()
    if not stripped:
        return False
    return bool(_HTML_DOCUMENT_RE.search(stripped[:4096]))


def _has_robots_directives(text: str) -> bool:
    return bool(_ROBOTS_DIRECTIVE_RE.search(text))


def _has_html_robots_rule_block(html: str) -> bool:
    """Return True only when an HTML page visibly embeds plain-text robots.txt rules (User-agent + rule directive)."""
    visible = _HTML_SCRIPT_OR_STYLE_RE.sub("", html)
    return bool(_ROBOTS_DIRECTIVE_RE.search(visible) and _ROBOTS_RULE_DIRECTIVE_RE.search(visible))


def _split_leading_robots_and_html_tail(text: str) -> tuple[str, str] | None:
    """Split a plain-text robots.txt prefix from an appended HTML soft-404 tail (e.g. Cloudflare Managed robots.txt)."""
    if text.lstrip().startswith("<"):
        return None
    match = _HTML_TAIL_START_RE.search(text)
    if match is None:
        return None
    prefix = text[: match.start()]
    tail = text[match.start() :]
    if _has_robots_directives(prefix) and not _looks_like_html(prefix):
        return prefix, tail
    return None


def _is_same_host_robots_missing_redirect(
    robots_url: str,
    location: str | None,
    *,
    allowed_hosts: frozenset[str] | set[str] = frozenset(),
) -> str | None:
    """Return resolved target URL if a /robots.txt 3xx redirect points to a same-host non-robots error/home page."""
    raw_loc = (location or "").strip()
    if not raw_loc:
        return None
    origin = urlsplit(robots_url)
    target_url = urljoin(robots_url, raw_loc)
    target = urlsplit(target_url)
    if target.scheme.lower() not in {"http", "https"}:
        return None
    origin_host = _normalize_host(origin.hostname)
    target_host = _normalize_host(target.hostname)
    normalized_allowed = {_normalize_host(h) for h in allowed_hosts if h}
    if not target_host or (target_host != origin_host and target_host not in normalized_allowed):
        return None
    target_path = (target.path or "/").lower()
    if target_path.endswith("/robots.txt") or target_path == "/robots.txt":
        return None
    if target_path in _ROBOTS_MISSING_REDIRECT_PATHS or _ROBOTS_MISSING_PATH_RE.fullmatch(target_path):
        return target_url
    return None


def _content_encoding(response) -> str:
    raw = (response.headers.get("Content-Encoding") or "").strip().lower()
    return raw or "identity"


def read_body(response, limit, deadline):
    encoding = _content_encoding(response)
    if encoding not in {"identity", "gzip", "x-gzip", "deflate"}:
        raise FetchError("UNEXPECTED_RESPONSE", "The source returned an unsupported encoding.")

    length = response.headers.get("Content-Length")
    if length is not None:
        length_str = length.strip()
        if not re.fullmatch(r"[0-9]{1,10}", length_str):
            raise FetchError("UNEXPECTED_RESPONSE", "The source sent an invalid content length.")
        length = int(length_str)
        wire_limit = limit if encoding == "identity" else limit + max(4_096, limit // 20)
        if length > wire_limit:
            raise FetchError("RESPONSE_TOO_LARGE", "The source response exceeded the byte limit.")
    else:
        wire_limit = limit if encoding == "identity" else limit + max(4_096, limit // 20)

    read_chunk = getattr(response, "read1", None) or response.read

    if encoding == "identity":
        body = bytearray()
        while monotonic() < deadline:
            chunk = read_chunk(min(65_536, limit + 1 - len(body)))
            if monotonic() >= deadline:
                break
            if not chunk:
                if length is not None and len(body) != length:
                    raise FetchError("NETWORK_ERROR", "The source response ended before its declared length.")
                return bytes(body)
            body.extend(chunk)
            if len(body) > limit:
                raise FetchError("RESPONSE_TOO_LARGE", "The source response exceeded the byte limit.")
        raise FetchError("TIMEOUT", "The source response exceeded the time limit.")

    # Safe streaming decompression with strict output cap (decompression-bomb guard).
    is_gzip = encoding in {"gzip", "x-gzip"}
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS if is_gzip else zlib.MAX_WBITS)
    raw_deflate_retried = False
    body = bytearray()
    wire_bytes = 0

    while monotonic() < deadline:
        chunk = read_chunk(min(65_536, wire_limit + 1 - wire_bytes))
        if monotonic() >= deadline:
            break
        if not chunk:
            if length is not None and wire_bytes != length:
                raise FetchError("NETWORK_ERROR", "The source response ended before its declared length.")
            try:
                remaining = limit + 1 - len(body)
                tail = decompressor.flush(max(1, remaining))
            except zlib.error:
                raise FetchError("UNEXPECTED_RESPONSE", "The source returned a corrupt compressed response.") from None
            body.extend(tail)
            if len(body) > limit or decompressor.unconsumed_tail:
                raise FetchError("RESPONSE_TOO_LARGE", "The source response exceeded the byte limit.")
            if is_gzip and wire_bytes > 0 and not decompressor.eof:
                raise FetchError("NETWORK_ERROR", "The source compressed response ended unexpectedly.")
            return bytes(body)

        wire_bytes += len(chunk)
        if wire_bytes > wire_limit:
            raise FetchError("RESPONSE_TOO_LARGE", "The source response exceeded the byte limit.")

        remaining = limit + 1 - len(body)
        try:
            out = decompressor.decompress(chunk, max(1, remaining))
        except zlib.error:
            if not is_gzip and not raw_deflate_retried and not body:
                # Some servers send raw RFC 1951 deflate without zlib headers.
                raw_deflate_retried = True
                decompressor = zlib.decompressobj(-zlib.MAX_WBITS)
                try:
                    out = decompressor.decompress(chunk, max(1, remaining))
                except zlib.error:
                    raise FetchError("UNEXPECTED_RESPONSE", "The source returned a corrupt compressed response.") from None
            else:
                raise FetchError("UNEXPECTED_RESPONSE", "The source returned a corrupt compressed response.") from None

        body.extend(out)
        if len(body) > limit or decompressor.unconsumed_tail:
            raise FetchError("RESPONSE_TOO_LARGE", "The source response exceeded the byte limit.")

    raise FetchError("TIMEOUT", "The source response exceeded the time limit.")


def access_error(response, limit, deadline, status):
    if response.headers.get_content_type() == "text/html":
        try:
            body = read_body(response, limit, deadline).decode("utf-8", errors="replace")
        except (FetchError, OSError, HTTPException):
            body = ""
        if has_captcha(body):
            return FetchError("CAPTCHA_REQUIRED", "The source explicitly requested a CAPTCHA.", http_status=status)
    return FetchError("ACCESS_DENIED", "The source denied automated access.", http_status=status)


def _default_accept_header(allowed: set[str], profile: HttpProfile) -> str:
    if profile.accept is not None:
        return profile.accept
    if "text/html" in allowed and len(allowed) == 1:
        return DEFAULT_HTML_ACCEPT
    if "text/plain" in allowed and "text/html" in allowed:
        return "text/plain, text/html;q=0.8, */*;q=0.5"
    return ", ".join(sorted(allowed))


def public_get_response(
    url,
    *,
    content_type,
    limit,
    opener=None,
    referer=None,
    source_key=None,
    profile: HttpProfile | None = None,
    allowed_redirect_hosts=None,
    max_redirects: int | None = None,
) -> PublicResponse:
    """Perform a bounded public GET and return both body and resolved final URL metadata."""
    with measure("robots_request" if urlsplit(url).path == "/robots.txt" else "source_request") as measurement:
        response = request_public_response(
            url,
            content_type=content_type,
            limit=limit,
            opener=opener,
            referer=referer,
            source_key=source_key,
            profile=profile,
            allowed_redirect_hosts=allowed_redirect_hosts,
            max_redirects=max_redirects,
        )
        measurement["byte_length"] = len(response.body)
        return response


def public_get(
    url,
    *,
    content_type,
    limit,
    opener=None,
    referer=None,
    source_key=None,
    profile: HttpProfile | None = None,
    allowed_redirect_hosts=None,
    max_redirects: int | None = None,
) -> bytes:
    return public_get_response(
        url,
        content_type=content_type,
        limit=limit,
        opener=opener,
        referer=referer,
        source_key=source_key,
        profile=profile,
        allowed_redirect_hosts=allowed_redirect_hosts,
        max_redirects=max_redirects,
    ).body


def public_form_post(
    url,
    fields,
    *,
    limit,
    opener,
    referer,
    source_key=None,
    profile: HttpProfile | None = None,
    allowed_redirect_hosts=None,
    max_redirects: int | None = 0,
):
    with measure("source_request") as measurement:
        body = request_public_page(
            url,
            content_type="text/html",
            limit=limit,
            opener=opener,
            referer=referer,
            data=urlencode(fields).encode(),
            source_key=source_key,
            profile=profile,
            allowed_redirect_hosts=allowed_redirect_hosts,
            max_redirects=max_redirects,
        )
        measurement["byte_length"] = len(body)
        return body


def request_public_response(
    url,
    *,
    content_type,
    limit,
    opener,
    referer,
    data=None,
    source_key=None,
    profile: HttpProfile | None = None,
    allowed_redirect_hosts=None,
    max_redirects: int | None = None,
) -> PublicResponse:
    allowed = {content_type} if isinstance(content_type, str) else set(content_type)
    initial_profile = resolve_http_profile(url, source_key=source_key, profile=profile)
    origin_host = _normalize_host(urlsplit(url).hostname)
    explicit_allowed = {_normalize_host(h) for h in (allowed_redirect_hosts or ()) if h}
    effective_max_redirects = (
        max_redirects
        if max_redirects is not None
        else (0 if data is not None else initial_profile.max_redirects)
    )

    current_url = url
    redirect_chain: list[str] = []

    while True:
        current_profile = resolve_http_profile(current_url, source_key=source_key, profile=profile)
        current_host = _normalize_host(urlsplit(current_url).hostname)
        allowed_hosts = frozenset(
            {origin_host, current_host}
            | initial_profile.allowed_redirect_hosts
            | current_profile.allowed_redirect_hosts
            | explicit_allowed
        )
        socket_timeout = current_profile.socket_timeout if current_profile.socket_timeout is not None else SOCKET_TIMEOUT
        response_timeout = (
            current_profile.response_timeout if current_profile.response_timeout is not None else RESPONSE_TIMEOUT
        )

        headers = {
            "User-Agent": current_profile.user_agent,
            "Accept": _default_accept_header(allowed, current_profile),
            "Accept-Language": current_profile.accept_language,
            "Accept-Encoding": "gzip, deflate",
        }
        for header_name, header_value in current_profile.extra_headers:
            headers[header_name] = header_value
        if referer is not None and current_host == origin_host:
            headers["Referer"] = referer
        if data is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            parsed = urlsplit(current_url)
            headers["Origin"] = f"{parsed.scheme}://{parsed.netloc}"

        request = Request(current_url, headers=headers, data=data)
        if opener is None:
            ssl_context = build_ssl_context(
                current_host,
                ca_bundle_files=current_profile.ca_bundle_files,
                allow_legacy_renegotiation=current_profile.allow_legacy_renegotiation,
            )
            active_opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl_context), NoRedirect())
        else:
            active_opener = opener

        _wait_for_host_pacing(current_host)
        delays = DISCONNECT_BACKOFF if data is None else ()
        next_redirect_url: str | None = None

        for attempt in range(len(delays) + 1):
            deadline = monotonic() + response_timeout
            try:
                with active_opener.open(request, timeout=socket_timeout) as response:
                    _record_host_request(current_host)
                    if response.headers.get("CF-Mitigated", "").lower() == "challenge":
                        raise access_error(response, limit, deadline, response.status)
                    if response.status != 200 or response.headers.get_content_type() not in allowed:
                        if response.headers.get_content_type() == "text/html":
                            body = read_body(response, min(limit, HTML_LIMIT), deadline)
                            if has_captcha(body.decode("utf-8", errors="replace")):
                                raise FetchError("CAPTCHA_REQUIRED", "The source explicitly requested a CAPTCHA.")
                        raise FetchError("UNEXPECTED_RESPONSE", "The source returned an unexpected response type.")
                    body = read_body(response, limit, deadline)
                    return PublicResponse(
                        body=body,
                        final_url=current_url,
                        status=response.status,
                        content_type=response.headers.get_content_type(),
                        redirect_chain=tuple(redirect_chain),
                        content_encoding=_content_encoding(response),
                    )
            except HTTPError as response:
                with response:
                    _record_host_request(current_host)
                    status = response.code
                    delay = retry_after(response.headers.get("Retry-After"))
                    if status == 429 or (status == 503 and delay is not None):
                        raise FetchError(
                            "RATE_LIMITED",
                            "The source requested a pause.",
                            http_status=status,
                            retry_after_seconds=delay,
                        ) from None
                    if status in {401, 403, 407, 451} or response.headers.get("CF-Mitigated", "").lower() == "challenge":
                        # A forbidden response alone is not evidence of a CAPTCHA.
                        raise access_error(response, limit, deadline, status) from None
                    if 300 <= status < 400:
                        location = (response.headers.get("Location") or "").strip()
                        if location.lower().endswith("/announcement.html"):
                            raise FetchError(
                                "REDIRECT_DISALLOWED",
                                "The source redirected to a portal maintenance announcement (Announcement.html).",
                                http_status=status,
                            ) from None
                        if status not in REDIRECT_STATUSES or not location or effective_max_redirects <= 0:
                            raise FetchError(
                                "REDIRECT_DISALLOWED",
                                "The source moved the verified endpoint.",
                                http_status=status,
                            ) from None
                        try:
                            target_url = validate_redirect_target(
                                current_url,
                                location,
                                status=status,
                                allowed_hosts=allowed_hosts,
                            )
                        except FetchError as redirect_err:
                            redirect_err.redirect_location = location
                            raise redirect_err from None
                        if len(redirect_chain) >= effective_max_redirects:
                            raise FetchError(
                                "REDIRECT_DISALLOWED",
                                f"The source exceeded the maximum redirect limit ({effective_max_redirects}).",
                                http_status=status,
                            ) from None
                        next_redirect_url = target_url
                        break
                    raise FetchError(
                        "HTTP_ERROR",
                        "The source returned an HTTP error.",
                        http_status=status,
                        retry_after_seconds=delay,
                    ) from None
            except (URLError, OSError, HTTPException) as error:
                if is_remote_disconnect(error) and attempt < len(delays):
                    sleep(delays[attempt])
                    continue
                if isinstance(error, ssl.SSLCertVerificationError) or isinstance(
                    getattr(error, "reason", None), ssl.SSLCertVerificationError
                ):
                    raise FetchError(
                        "TLS_VERIFICATION_FAILED",
                        "The system did not trust the source TLS certificate.",
                    ) from None
                if isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError):
                    raise FetchError("TIMEOUT", "The source response exceeded the time limit.") from None
                log.warning("Public source connection failed for %s (%s).", safe_target(current_url), error_type_name(error))
                raise FetchError("NETWORK_ERROR", "The source connection failed.") from None

        if next_redirect_url is not None:
            redirect_chain.append(current_url)
            current_url = next_redirect_url
            continue
        raise FetchError("NETWORK_ERROR", "The source connection failed.")


def request_public_page(
    url,
    *,
    content_type,
    limit,
    opener,
    referer,
    data=None,
    source_key=None,
    profile: HttpProfile | None = None,
    allowed_redirect_hosts=None,
    max_redirects: int | None = None,
) -> bytes:
    return request_public_response(
        url,
        content_type=content_type,
        limit=limit,
        opener=opener,
        referer=referer,
        data=data,
        source_key=source_key,
        profile=profile,
        allowed_redirect_hosts=allowed_redirect_hosts,
        max_redirects=max_redirects,
    ).body


def _robots_agent_token(user_agent: str) -> str:
    lowered = user_agent.lower()
    if ROBOTS_USER_AGENT in lowered:
        return ROBOTS_USER_AGENT
    return lowered.split("/")[0].strip()


def _parse_crawl_delay(value: str) -> float:
    try:
        parsed = float(value.strip())
    except ValueError:
        raise FetchError("ROBOTS_UNVERIFIED", "The source specified an invalid Crawl-delay directive.") from None
    if not isfinite(parsed) or parsed < 0:
        raise FetchError("ROBOTS_UNVERIFIED", "The source specified an invalid Crawl-delay directive.")
    return parsed


def _parse_request_rate(value: str) -> float:
    # Standard Request-rate format: "<requests>/<seconds>[s|m|h] [HHMM-HHMM]"
    token = value.strip().split()[0] if value.strip() else ""
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*/\s*([0-9]+(?:\.[0-9]+)?)([smh]?)", token, re.IGNORECASE)
    if not match:
        raise FetchError("ROBOTS_UNVERIFIED", "The source specified an invalid Request-rate directive.")
    requests_count = float(match.group(1))
    window_value = float(match.group(2))
    unit = (match.group(3) or "s").lower()
    multiplier = {"s": 1.0, "m": 60.0, "h": 3600.0}[unit]
    if not (isfinite(requests_count) and isfinite(window_value)) or requests_count <= 0 or window_value <= 0:
        raise FetchError("ROBOTS_UNVERIFIED", "The source specified an invalid Request-rate directive.")
    return (window_value * multiplier) / requests_count


def enforce_robots_text(
    url: str,
    robots_text: str,
    *,
    robots_url: str = "",
    content_type: str = "",
    user_agent: str = USER_AGENT,
    max_crawl_delay: float = MAX_CRAWL_DELAY_SECONDS,
    http_status: int | None = None,
    before_ts: float | None = None,
    apply_pacing: bool = True,
) -> None:
    """Evaluate fetched /robots.txt text per RFC 9309, WAF/CAPTCHA policy, Disallow rules, and Crawl-delay."""
    ct_base = (content_type or "").split(";", 1)[0].strip().lower()
    is_html_ct = ct_base in {"text/html", "application/xhtml+xml"}

    # Handle CDNs (such as Cloudflare Managed robots.txt) that prepend valid plain-text
    # robots.txt directives ahead of an origin server's HTML soft-404 / homepage body.
    split_tail = None if is_html_ct else _split_leading_robots_and_html_tail(robots_text)
    if split_tail is not None:
        prefix, html_tail = split_tail
        tail_block = detect_waf_or_captcha(html_tail)
        if tail_block == "CAPTCHA_REQUIRED":
            raise FetchError(
                "CAPTCHA_REQUIRED",
                "The source explicitly requested a CAPTCHA on /robots.txt.",
                http_status=http_status,
            )
        if tail_block == "ACCESS_DENIED":
            raise FetchError(
                "ACCESS_DENIED",
                "The source denied automated access on /robots.txt (WAF/access block page).",
                http_status=http_status,
            )
        log.info(
            "RFC 9309: %s returned plain-text robots.txt directives followed by a benign HTML tail; "
            "enforcing the leading robots.txt rules.",
            safe_target(robots_url or url),
        )
        robots_text = prefix

    is_html_body = _looks_like_html(robots_text)
    has_directives = _has_robots_directives(robots_text)

    # Always reject WAF blocks or CAPTCHA challenges even if served with HTTP 200 or HTML.
    if is_html_ct or is_html_body or not has_directives:
        block_code = detect_waf_or_captcha(robots_text)
        if block_code == "CAPTCHA_REQUIRED":
            raise FetchError(
                "CAPTCHA_REQUIRED",
                "The source explicitly requested a CAPTCHA on /robots.txt.",
                http_status=http_status,
            )
        if block_code == "ACCESS_DENIED":
            raise FetchError(
                "ACCESS_DENIED",
                "The source denied automated access on /robots.txt (WAF/access block page).",
                http_status=http_status,
            )

    # RFC 9309: a soft-404 / homepage HTML response without an embedded robots.txt rule block
    # or WAF/CAPTCHA markers indicates no robots.txt restrictions exist for the host.
    if is_html_ct or is_html_body:
        if not _has_html_robots_rule_block(robots_text):
            log.info(
                "RFC 9309: %s returned non-robots HTML (%s) without User-agent directives or WAF/CAPTCHA markers; "
                "treating as no robots restrictions.",
                safe_target(robots_url or url),
                ct_base or "sniffed-html",
            )
            return
        raise FetchError(
            "ROBOTS_UNVERIFIED",
            "The source robots.txt returned HTML containing robots directives and could not be verified.",
            http_status=http_status,
        )

    if robots_text.lstrip().startswith("<"):
        raise FetchError("ROBOTS_UNVERIFIED", "The source robots.txt could not be verified.", http_status=http_status)

    # Merge groups with the same agent, then apply the longest matching rule.
    groups = []
    for raw_line in robots_text.splitlines():
        name, sep, value = raw_line.split("#", 1)[0].partition(":")
        if not sep:
            continue
        name, value = name.strip().lower(), value.strip()
        if name == "user-agent":
            if not groups or groups[-1][1]:
                groups.append(([], []))
            groups[-1][0].append(value.lower())
        elif groups and name in {"allow", "disallow", "crawl-delay", "request-rate"}:
            groups[-1][1].append((name, value))

    agent_token = _robots_agent_token(user_agent)
    rules = [rule for agents, group_rules in groups if agent_token in agents for rule in group_rules]
    if not any(agent_token in agents for agents, _ in groups):
        rules = [rule for agents, group_rules in groups if "*" in agents for rule in group_rules]

    parsed_url = urlsplit(url)
    path = parsed_url.path or "/"
    if parsed_url.query:
        path += f"?{parsed_url.query}"

    matches = []
    delays: list[float] = []
    for directive, pattern in rules:
        if directive == "crawl-delay":
            delays.append(_parse_crawl_delay(pattern))
            continue
        if directive == "request-rate":
            delays.append(_parse_request_rate(pattern))
            continue
        if not pattern:
            continue
        if len(pattern) > 1024 or pattern.count("*") > 4:
            raise FetchError("ROBOTS_UNVERIFIED", "The source added a robots rule that requires review.")
        anchored = pattern.endswith("$")
        if anchored:
            pattern = pattern[:-1]
        expression = ".*".join(re.escape(quote(unquote(part), safe="/?:=&%;")) for part in pattern.split("*"))
        if re.match(expression + (r"\Z" if anchored else ""), path):
            matches.append((len(pattern), directive == "allow"))

    # Enforce explicit Disallow before applying any crawl-delay sleep.
    if matches and not max(matches)[1]:
        raise FetchError("ROBOTS_DISALLOWED", "The source robots.txt excludes this listing.")

    required_delay = max(delays) if delays else 0.0
    if required_delay > 0:
        if required_delay > max_crawl_delay:
            raise FetchError(
                "RATE_LIMITED",
                f"The source robots.txt requests a crawl delay of {required_delay:.1f}s, exceeding the {max_crawl_delay:.0f}s cap.",
                retry_after_seconds=ceil(required_delay),
            )
        target_host = _normalize_host(parsed_url.hostname or urlsplit(robots_url).hostname)
        with _RATE_LIMIT_LOCK:
            _HOST_CRAWL_DELAYS[target_host] = required_delay
            after_ts = _HOST_LAST_REQUEST.get(target_host)
        if apply_pacing:
            # Wait before returning so the upcoming target fetch respects the host's crawl delay
            # (including when public_get was mocked in tests and didn't update _HOST_LAST_REQUEST).
            _wait_for_host_pacing(target_host, required_delay, require_initial_wait=(after_ts == before_ts))


def check_robots(
    url,
    robots_url,
    *,
    source_key=None,
    profile: HttpProfile | None = None,
    allowed_redirect_hosts=None,
    max_redirects: int | None = None,
    max_crawl_delay: float | None = None,
):
    resolved_profile = resolve_http_profile(robots_url, source_key=source_key, profile=profile)
    get_kwargs = {
        "content_type": ("text/plain", "text/html", "application/xhtml+xml"),
        "limit": ROBOTS_LIMIT,
    }
    if source_key is not None:
        get_kwargs["source_key"] = source_key
    if profile is not None:
        get_kwargs["profile"] = profile
    if allowed_redirect_hosts is not None:
        get_kwargs["allowed_redirect_hosts"] = allowed_redirect_hosts
    if max_redirects is not None:
        get_kwargs["max_redirects"] = max_redirects

    target_host = _normalize_host(urlsplit(url).hostname or urlsplit(robots_url).hostname)
    effective_allowed_hosts = frozenset(
        resolved_profile.allowed_redirect_hosts
        | {_normalize_host(h) for h in (allowed_redirect_hosts or ()) if h}
    )
    with _RATE_LIMIT_LOCK:
        before_ts = _HOST_LAST_REQUEST.get(target_host)

    try:
        robots = public_get(robots_url, **get_kwargs).decode("utf-8-sig")
    except UnicodeError:
        raise FetchError("ROBOTS_UNVERIFIED", "The source robots.txt could not be decoded.") from None
    except FetchError as error:
        if error.error_code == "HTTP_ERROR" and error.http_status in {404, 410}:
            # RFC 9309 permits access when the robots resource is unavailable.
            return
        if error.error_code == "REDIRECT_DISALLOWED" and error.http_status in REDIRECT_STATUSES:
            missing_target = _is_same_host_robots_missing_redirect(
                robots_url,
                getattr(error, "redirect_location", None),
                allowed_hosts=effective_allowed_hosts,
            )
            if missing_target is not None:
                log.info(
                    "RFC 9309: %s redirected (%s) to same-host non-robots error/home path %s; "
                    "treating as no robots restrictions without following insecure downgrade.",
                    safe_target(robots_url),
                    error.http_status,
                    safe_target(missing_target),
                )
                return
        if error.error_code in {
            "TIMEOUT", "NETWORK_ERROR", "RATE_LIMITED", "ACCESS_DENIED", "CAPTCHA_REQUIRED",
            "AUTH_REQUIRED", "TLS_VERIFICATION_FAILED",
        } or (error.error_code == "HTTP_ERROR" and (error.http_status == 408 or (error.http_status or 0) >= 500)):
            raise
        raise FetchError(
            "ROBOTS_UNVERIFIED",
            "The source robots.txt could not be verified.",
            http_status=error.http_status,
        ) from None

    cap = max_crawl_delay if max_crawl_delay is not None else resolved_profile.max_crawl_delay
    enforce_robots_text(
        url,
        robots,
        robots_url=robots_url,
        user_agent=resolved_profile.user_agent,
        max_crawl_delay=cap,
        before_ts=before_ts,
        apply_pacing=True,
    )
