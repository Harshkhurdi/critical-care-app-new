"""Headless Playwright Chromium fetcher for JavaScript-rendered official portals.

Strictly enforces the project access policy:
- Checks robots.txt (via public_http.check_robots or inside the same Playwright context when configured)
  before navigating to target pages or downloading official documents.
- Supports self-identifying User-Agent by default, or Chromium's native desktop UA for portals that
  require a standard browser client while still honouring robots.txt and polite pacing.
- Keeps TLS certificate verification enabled (ignore_https_errors=False).
- Blocks image, font, and media resource types for bounded bandwidth/latency during HTML rendering.
- Degrades cleanly with FetchError("BROWSER_UNAVAILABLE", ...) when Playwright or Chromium is absent.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import logging
import mimetypes
import os
from pathlib import Path
import re
import tempfile
from typing import Any, Callable
from urllib.parse import urlsplit, urlunsplit

from critical_app.processing_metrics import measure

from .public_http import (
    ROBOTS_LIMIT,
    _is_same_host_robots_missing_redirect,
    _normalize_host,
    _record_host_request,
    _wait_for_host_pacing,
    check_robots,
    detect_waf_or_captcha,
    enforce_robots_text,
    has_captcha,
)
from .types import FetchError

log = logging.getLogger(__name__)

BROWSER_USER_AGENT = "Mozilla/5.0 (compatible; CriticalCareTenderIntelligence/1.0; +local-personal-index)"
DEFAULT_TIMEOUT_MS = 30_000
BROWSER_HTML_LIMIT = 5_000_000
BROWSER_BINARY_LIMIT = 16 * 1024 * 1024
DEFAULT_VIEWPORT = {"width": 1366, "height": 768}
BLOCKED_RESOURCE_TYPES = frozenset({"image", "media", "font"})
DEFAULT_ALLOWED_BINARY_CONTENT_TYPES = frozenset({
    "application/pdf",
    "application/msword",
    "application/vnd.ms-word",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel",
    "application/msexcel",
    "application/x-msexcel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.oasis.opendocument.text",
    "application/zip",
    "application/x-zip-compressed",
    "multipart/x-zip",
    "text/csv",
    "application/csv",
    "text/plain",
    "text/html",
    "application/xhtml+xml",
    "application/rtf",
    "text/rtf",
    "image/jpeg",
    "image/pjpeg",
    "image/png",
    "application/octet-stream",
})

_REPO_ROOT = Path(__file__).resolve().parents[3]


def playwright_browsers_dir() -> Path:
    """Resolve the project-local Playwright browsers directory."""
    env_browsers = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if env_browsers:
        return Path(env_browsers).expanduser()
    runtime_dir = os.environ.get("CRITICALCARE_RUNTIME_DIR")
    if runtime_dir:
        return Path(runtime_dir).expanduser() / "playwright"
    return _REPO_ROOT / ".runtime" / "playwright"


def ensure_playwright_env() -> Path:
    """Ensure PLAYWRIGHT_BROWSERS_PATH points to the project-local runtime directory."""
    browsers_dir = playwright_browsers_dir()
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(browsers_dir))
    return browsers_dir


def _has_chromium_binary(browsers_dir: Path, *, headed: bool) -> bool:
    """Check on-disk Chromium installation without spawning a browser process."""
    if not browsers_dir.is_dir():
        return False
    # Full chromium-* supports both headed and headless modes.
    for entry in browsers_dir.iterdir():
        if not entry.is_dir():
            continue
        name = entry.name
        if name.startswith("chromium-"):
            # macOS app bundle or linux binary
            if any(entry.rglob("Chromium")) or any(entry.rglob("chrome")) or any(entry.rglob("Google Chrome for Testing")):
                return True
        if not headed and name.startswith("chromium_headless_shell-"):
            if any(entry.rglob("chrome-headless-shell")) or any(entry.rglob("headless_shell")):
                return True
    return False


def chromium_availability(*, headed: bool = False) -> tuple[bool, str | None]:
    """Return (available, reason_if_unavailable) for Playwright Chromium."""
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return False, "Python package 'playwright' is not installed in backend/.venv."
    browsers_dir = ensure_playwright_env()
    if not _has_chromium_binary(browsers_dir, headed=headed):
        mode = "headed Chromium" if headed else "Chromium"
        return (
            False,
            f"Playwright {mode} binary is not installed under {browsers_dir}. "
            "Run setup_mac.sh or `PLAYWRIGHT_BROWSERS_PATH=.runtime/playwright backend/.venv/bin/playwright install chromium`.",
        )
    return True, None


def is_chromium_available(*, headed: bool = False) -> bool:
    available, _ = chromium_availability(headed=headed)
    return available


@dataclass(frozen=True)
class BrowserFetchResult:
    url: str
    final_url: str
    status: int
    html: str
    byte_length: int
    content_fingerprint: str
    frames_html: tuple[tuple[str, str], ...] = ()


def _classify_playwright_error(exc: Exception) -> FetchError:
    text = str(exc)
    lower = text.lower()
    if "executable doesn't exist" in lower or "please run the following command" in lower:
        return FetchError("BROWSER_UNAVAILABLE", "Playwright Chromium binary is missing.")
    if "err_cert_" in lower or "ssl" in lower and "cert" in lower:
        return FetchError("TLS_VERIFICATION_FAILED", "The browser did not trust the source TLS certificate.")
    if "timeout" in lower or "timed out" in lower:
        return FetchError("TIMEOUT", "The JavaScript portal exceeded the browser render time limit.")
    if any(
        marker in lower
        for marker in (
            "err_name_not_resolved",
            "err_connection_",
            "err_internet_disconnected",
            "err_socket_",
            "err_empty_response",
            "err_failed",
            "net::err_",
        )
    ):
        return FetchError("NETWORK_ERROR", "The browser connection to the official portal failed.")
    return FetchError("BROWSER_ERROR", "The headless browser failed to render the official portal.")


def _abort_heavy_routes(route: Any) -> None:
    try:
        if route.request.resource_type in BLOCKED_RESOURCE_TYPES:
            route.abort()
        else:
            route.continue_()
    except Exception:
        pass


def _header_value(headers: Any, name: str) -> str:
    if not headers:
        return ""
    target = name.lower()
    if isinstance(headers, dict):
        for key, value in headers.items():
            if str(key).lower() == target:
                return str(value or "")
    getter = getattr(headers, "get", None)
    if callable(getter):
        val = getter(name) or getter(target)
        if val is not None:
            return str(val)
    return ""


def _build_context_kwargs(*, use_chromium_default_ua: bool, accept_downloads: bool = False) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "ignore_https_errors": False,
        "java_script_enabled": True,
        "locale": "en-IN",
        "viewport": dict(DEFAULT_VIEWPORT),
        "extra_http_headers": {
            "Accept-Language": "en-IN,en;q=0.9",
        },
    }
    if not use_chromium_default_ua:
        kwargs["user_agent"] = BROWSER_USER_AGENT
    if accept_downloads:
        kwargs["accept_downloads"] = True
    return kwargs


def _validate_browser_final_url(
    origin_url: str,
    final_url: str,
    *,
    allowed_hosts: frozenset[str],
    status: int | None = None,
) -> None:
    origin = urlsplit(origin_url)
    final = urlsplit(final_url)
    if final.scheme.lower() not in {"http", "https"}:
        raise FetchError("REDIRECT_DISALLOWED", "The browser navigated to an unsupported URL scheme.", http_status=status)
    if origin.scheme.lower() == "https" and final.scheme.lower() != "https":
        raise FetchError(
            "REDIRECT_DISALLOWED",
            "The source attempted an insecure HTTPS-to-HTTP redirect.",
            http_status=status,
        )
    final_host = _normalize_host(final.hostname)
    if not final_host or final_host not in allowed_hosts:
        raise FetchError(
            "REDIRECT_DISALLOWED",
            f"The source redirected to a non-allowlisted host ({final_host or 'unknown'}).",
            http_status=status,
        )


def _infer_content_type(body: bytes, filename: str | None = None) -> str:
    if body.startswith(b"%PDF-"):
        return "application/pdf"
    if body.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        if filename:
            guessed, _ = mimetypes.guess_type(filename)
            if guessed:
                return guessed
        return "application/zip"
    if body.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        if filename:
            guessed, _ = mimetypes.guess_type(filename)
            if guessed:
                return guessed
        return "application/msword"
    if body.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if body.lstrip().startswith(b"{\\rtf"):
        return "application/rtf"
    if filename:
        guessed, _ = mimetypes.guess_type(filename)
        if guessed:
            return guessed
    if body.lstrip().startswith(b"<"):
        return "text/html"
    return "application/octet-stream"


def _read_playwright_response_text(response: Any, page: Any | None = None, limit: int = ROBOTS_LIMIT) -> str:
    body_fn = getattr(response, "body", None)
    if callable(body_fn):
        try:
            raw = body_fn()
            if isinstance(raw, (bytes, bytearray)):
                if len(raw) > limit:
                    raise FetchError("RESPONSE_TOO_LARGE", "The source robots.txt exceeded the byte limit.")
                return bytes(raw).decode("utf-8-sig", errors="replace")
        except FetchError:
            raise
        except Exception:
            pass
    text_fn = getattr(response, "text", None)
    if callable(text_fn):
        try:
            text = text_fn()
            if isinstance(text, str):
                if len(text.encode("utf-8", errors="replace")) > limit:
                    raise FetchError("RESPONSE_TOO_LARGE", "The source robots.txt exceeded the byte limit.")
                return text
        except FetchError:
            raise
        except Exception:
            pass
    if page is not None:
        try:
            return page.content()
        except Exception:
            return ""
    return ""


def _check_robots_in_browser_context(
    context: Any,
    page: Any,
    url: str,
    robots_url: str,
    *,
    allowed_hosts: frozenset[str],
    timeout_ms: int,
    user_agent: str,
) -> None:
    """Fetch and enforce /robots.txt inside an active Playwright context before target navigation."""
    target_host = _normalize_host(urlsplit(url).hostname or urlsplit(robots_url).hostname)
    _wait_for_host_pacing(target_host)

    robots_timeout = min(timeout_ms, 15_000)
    response = None
    used_page = True
    try:
        response = page.goto(robots_url, wait_until="domcontentloaded", timeout=robots_timeout)
    except Exception as nav_exc:
        api_request = getattr(context, "request", None)
        if api_request is not None and "download" in str(nav_exc).lower():
            response = api_request.get(robots_url, timeout=robots_timeout)
            used_page = False
        else:
            raise _classify_playwright_error(nav_exc) from None
    finally:
        _record_host_request(target_host)

    if response is None:
        raise FetchError("ROBOTS_UNVERIFIED", "The browser received no response for /robots.txt.")

    status = getattr(response, "status", 0) or 0
    final_robots_url = getattr(response, "url", None) or (getattr(page, "url", "") if used_page else robots_url) or robots_url
    robots_origin = urlsplit(robots_url)
    robots_final = urlsplit(final_robots_url)

    if robots_origin.scheme.lower() == "https" and robots_final.scheme.lower() != "https":
        missing_target = _is_same_host_robots_missing_redirect(
            robots_url,
            final_robots_url,
            allowed_hosts=allowed_hosts,
        )
        if missing_target is not None:
            log.info(
                "RFC 9309 (browser): %s redirected to same-host non-robots error/home path %s; treating as unrestricted.",
                robots_url,
                final_robots_url,
            )
            return
        raise FetchError("ROBOTS_UNVERIFIED", "The source robots.txt redirected insecurely.", http_status=status or None)

    final_host = _normalize_host(robots_final.hostname)
    if final_host and final_host not in allowed_hosts:
        raise FetchError(
            "ROBOTS_UNVERIFIED",
            f"The source robots.txt redirected to a non-allowlisted host ({final_host}).",
            http_status=status or None,
        )

    if status in {404, 410}:
        return
    if status == 429:
        raise FetchError("RATE_LIMITED", "The source requested a pause on /robots.txt.", http_status=status)
    if status in {401, 403, 407, 451}:
        body_text = _read_playwright_response_text(response, page if used_page else None)
        if has_captcha(body_text):
            raise FetchError("CAPTCHA_REQUIRED", "The source explicitly requested a CAPTCHA.", http_status=status)
        raise FetchError("ACCESS_DENIED", "The source denied browser access to /robots.txt.", http_status=status)
    if status == 408 or status >= 500:
        raise FetchError("HTTP_ERROR", "The source returned a server error for /robots.txt.", http_status=status)
    if status != 200:
        raise FetchError("ROBOTS_UNVERIFIED", "The source robots.txt could not be verified.", http_status=status or None)

    content_type = _header_value(getattr(response, "headers", None), "content-type")
    robots_text = _read_playwright_response_text(response, page if used_page else None)
    enforce_robots_text(
        url,
        robots_text,
        robots_url=robots_url,
        content_type=content_type,
        user_agent=user_agent,
        http_status=status,
        apply_pacing=True,
    )


def fetch_rendered_page(
    url: str,
    *,
    robots_url: str | None = None,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    wait_selector: str | None = None,
    post_load_wait_ms: int = 800,
    include_frames: bool = False,
    on_page: Callable[[Any], None] | None = None,
    html_limit: int = BROWSER_HTML_LIMIT,
    use_chromium_default_ua: bool = False,
    check_robots_in_browser: bool = False,
    allowed_redirect_hosts: frozenset[str] | set[str] | tuple[str, ...] | None = None,
) -> BrowserFetchResult:
    """Fetch a JS-rendered public URL with headless Chromium after verifying robots.txt."""
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise FetchError("UNSUPPORTED_PAGE", "The requested URL is not a valid HTTP(S) page.")
    origin_host = _normalize_host(parsed.hostname)
    effective_robots = robots_url or urlunsplit((parsed.scheme, parsed.netloc, "/robots.txt", "", ""))
    effective_allowed_hosts = frozenset(
        {origin_host, _normalize_host(urlsplit(effective_robots).hostname)}
        | {_normalize_host(h) for h in (allowed_redirect_hosts or ()) if h}
    )

    defer_robots_to_browser = bool(check_robots_in_browser)
    if not defer_robots_to_browser:
        try:
            if allowed_redirect_hosts:
                check_robots(url, effective_robots, allowed_redirect_hosts=effective_allowed_hosts)
            else:
                check_robots(url, effective_robots)
        except FetchError as robots_err:
            if use_chromium_default_ua and robots_err.error_code == "ACCESS_DENIED":
                log.info(
                    "Falling back to in-browser robots.txt verification for %s after HTTP %s on /robots.txt.",
                    origin_host,
                    robots_err.http_status or "ACCESS_DENIED",
                )
                defer_robots_to_browser = True
            else:
                raise

    available, reason = chromium_availability(headed=False)
    if not available:
        raise FetchError("BROWSER_UNAVAILABLE", reason or "Playwright Chromium is unavailable.")

    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
    from playwright.sync_api import sync_playwright

    ensure_playwright_env()
    effective_robots_ua = "Mozilla/5.0" if use_chromium_default_ua else BROWSER_USER_AGENT

    with measure("browser_render") as measurement:
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--disable-dev-shm-usage", "--no-first-run"],
                )
                context = None
                try:
                    context = browser.new_context(
                        **_build_context_kwargs(use_chromium_default_ua=use_chromium_default_ua),
                    )
                    context.set_default_timeout(timeout_ms)
                    context.set_default_navigation_timeout(timeout_ms)
                    page = context.new_page()
                    page.route("**/*", _abort_heavy_routes)

                    if defer_robots_to_browser:
                        _check_robots_in_browser_context(
                            context,
                            page,
                            url,
                            effective_robots,
                            allowed_hosts=effective_allowed_hosts,
                            timeout_ms=timeout_ms,
                            user_agent=effective_robots_ua,
                        )

                    _wait_for_host_pacing(origin_host)
                    response = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                    _record_host_request(origin_host)
                    status = response.status if response is not None else 0

                    # Attempt networkidle without failing if long-polling keeps connections open.
                    try:
                        page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 10_000))
                    except PlaywrightTimeoutError:
                        pass

                    if wait_selector:
                        try:
                            page.wait_for_selector(wait_selector, timeout=min(timeout_ms, 8_000))
                        except PlaywrightTimeoutError:
                            pass

                    if post_load_wait_ms > 0:
                        page.wait_for_timeout(post_load_wait_ms)

                    if on_page is not None:
                        on_page(page)

                    final_url = page.url
                    html = page.content()

                    frames_html: list[tuple[str, str]] = []
                    if include_frames:
                        for frame in page.frames:
                            if frame == page.main_frame:
                                continue
                            try:
                                f_url = frame.url or ""
                                if not f_url or f_url == "about:blank":
                                    continue
                                f_html = frame.content()
                                if f_html:
                                    frames_html.append((f_url, f_html))
                            except Exception:
                                continue
                finally:
                    close_ctx = getattr(context, "close", None)
                    if callable(close_ctx):
                        try:
                            close_ctx()
                        except Exception:
                            pass
                    browser.close()
        except FetchError:
            raise
        except Exception as exc:
            log.warning("Headless Playwright fetch failed for %s: %s", url, type(exc).__name__)
            raise _classify_playwright_error(exc) from None

        encoded = html.encode("utf-8", errors="replace")
        measurement["byte_length"] = len(encoded)
        if len(encoded) > html_limit:
            raise FetchError("RESPONSE_TOO_LARGE", "The rendered page exceeded the configured byte limit.")

        if status == 429:
            raise FetchError("RATE_LIMITED", "The source requested a pause.", http_status=status)
        if status in {401, 403, 407, 451}:
            if has_captcha(html):
                raise FetchError("CAPTCHA_REQUIRED", "The source explicitly requested a CAPTCHA.", http_status=status)
            raise FetchError("ACCESS_DENIED", "The source denied automated access.", http_status=status)
        if status >= 400:
            raise FetchError("HTTP_ERROR", "The source returned an HTTP error.", http_status=status)
        block_code = detect_waf_or_captcha(html)
        if block_code == "CAPTCHA_REQUIRED":
            raise FetchError("CAPTCHA_REQUIRED", "The source explicitly requested a CAPTCHA.", http_status=status or None)
        if block_code == "ACCESS_DENIED":
            raise FetchError("ACCESS_DENIED", "The source returned a WAF or access-denied block page.", http_status=status or None)

        return BrowserFetchResult(
            url=url,
            final_url=final_url,
            status=status or 200,
            html=html,
            byte_length=len(encoded),
            content_fingerprint=sha256(encoded).hexdigest(),
            frames_html=tuple(frames_html),
        )


def _read_playwright_download(download: Any, *, limit: int) -> tuple[bytes, str, str]:
    dl_url = getattr(download, "url", "") or ""
    suggested_name = getattr(download, "suggested_filename", None)
    with tempfile.TemporaryDirectory(prefix="cc_pw_dl_") as tmp_dir:
        dest = Path(tmp_dir) / "download.bin"
        save_as = getattr(download, "save_as", None)
        if callable(save_as):
            save_as(str(dest))
            if not dest.is_file():
                raise FetchError("NETWORK_ERROR", "The browser download did not produce a file.")
            size = dest.stat().st_size
            if size > limit:
                raise FetchError("RESPONSE_TOO_LARGE", "The downloaded document exceeded the byte limit.")
            body = dest.read_bytes()
        else:
            path_fn = getattr(download, "path", None)
            dl_path = Path(path_fn()) if callable(path_fn) else None
            if dl_path is None or not dl_path.is_file():
                raise FetchError("NETWORK_ERROR", "The browser download could not be read.")
            if dl_path.stat().st_size > limit:
                raise FetchError("RESPONSE_TOO_LARGE", "The downloaded document exceeded the byte limit.")
            body = dl_path.read_bytes()
    content_type = _infer_content_type(body, suggested_name)
    return body, content_type, dl_url


def fetch_binary_via_browser(
    url: str,
    *,
    robots_url: str | None = None,
    referer: str | None = None,
    allowed_hosts: frozenset[str] | set[str] | tuple[str, ...] | None = None,
    limit: int = BROWSER_BINARY_LIMIT,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    use_chromium_default_ua: bool = True,
    check_robots_in_browser: bool = True,
    allowed_content_types: frozenset[str] | set[str] | tuple[str, ...] | None = None,
) -> tuple[bytes, str, str]:
    """Download an official binary/document via Playwright Chromium with strict TLS, robots, and size limits."""
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise FetchError("UNSUPPORTED_PAGE", "The requested URL is not a valid HTTP(S) document URL.")

    origin_host = _normalize_host(parsed.hostname)
    effective_robots = robots_url or urlunsplit((parsed.scheme, parsed.netloc, "/robots.txt", "", ""))
    effective_allowed_hosts = frozenset(
        {origin_host, _normalize_host(urlsplit(effective_robots).hostname)}
        | {_normalize_host(h) for h in (allowed_hosts or ()) if h}
    )

    if referer is not None:
        ref_parsed = urlsplit(referer)
        ref_host = _normalize_host(ref_parsed.hostname)
        if ref_parsed.scheme not in {"http", "https"} or not ref_host or ref_host not in effective_allowed_hosts:
            raise FetchError("REDIRECT_DISALLOWED", "The document referer host is not allowlisted.")

    defer_robots_to_browser = bool(check_robots_in_browser)
    if not defer_robots_to_browser:
        try:
            check_robots(url, effective_robots, allowed_redirect_hosts=effective_allowed_hosts)
        except FetchError as robots_err:
            if use_chromium_default_ua and robots_err.error_code == "ACCESS_DENIED":
                defer_robots_to_browser = True
            else:
                raise

    available, reason = chromium_availability(headed=False)
    if not available:
        raise FetchError("BROWSER_UNAVAILABLE", reason or "Playwright Chromium is unavailable.")

    from playwright.sync_api import sync_playwright

    ensure_playwright_env()
    effective_robots_ua = "Mozilla/5.0" if use_chromium_default_ua else BROWSER_USER_AGENT
    allowed_ct_set = (
        frozenset(ct.strip().lower() for ct in allowed_content_types if ct and ct.strip())
        if allowed_content_types is not None
        else DEFAULT_ALLOWED_BINARY_CONTENT_TYPES
    )
    wants_html = bool(allowed_ct_set & {"text/html", "application/xhtml+xml"})

    with measure("browser_binary_fetch") as measurement:
        body: bytes | None = None
        content_type = ""
        final_url = url
        last_status: int | None = None
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--disable-dev-shm-usage", "--no-first-run"],
                )
                context = None
                try:
                    context = browser.new_context(
                        **_build_context_kwargs(
                            use_chromium_default_ua=use_chromium_default_ua,
                            accept_downloads=True,
                        ),
                    )
                    context.set_default_timeout(timeout_ms)
                    context.set_default_navigation_timeout(timeout_ms)
                    page = context.new_page()

                    if defer_robots_to_browser:
                        _check_robots_in_browser_context(
                            context,
                            page,
                            url,
                            effective_robots,
                            allowed_hosts=effective_allowed_hosts,
                            timeout_ms=timeout_ms,
                            user_agent=effective_robots_ua,
                        )

                    if referer is not None:
                        ref_host = _normalize_host(urlsplit(referer).hostname)
                        _wait_for_host_pacing(ref_host)
                        page.route("**/*", _abort_heavy_routes)
                        try:
                            page.goto(referer, wait_until="domcontentloaded", timeout=min(timeout_ms, 20_000))
                        finally:
                            _record_host_request(ref_host)
                            unroute = getattr(page, "unroute", None)
                            if callable(unroute):
                                try:
                                    unroute("**/*", _abort_heavy_routes)
                                except Exception:
                                    pass

                    _wait_for_host_pacing(origin_host)

                    # Strategy 1: context.request.get using session cookies from the browser context.
                    api_request = getattr(context, "request", None)
                    should_try_navigation = api_request is None
                    if api_request is not None:
                        req_headers = {"Referer": referer} if referer else None
                        api_kwargs: dict[str, Any] = {"timeout": timeout_ms, "max_redirects": 5}
                        if req_headers:
                            api_kwargs["headers"] = req_headers
                        api_resp = api_request.get(url, **api_kwargs)
                        _record_host_request(origin_host)
                        api_status = getattr(api_resp, "status", 0) or 0
                        last_status = api_status
                        api_final_url = getattr(api_resp, "url", None) or url
                        _validate_browser_final_url(
                            url,
                            api_final_url,
                            allowed_hosts=effective_allowed_hosts,
                            status=api_status or None,
                        )
                        if api_status == 429:
                            raise FetchError("RATE_LIMITED", "The source requested a pause.", http_status=api_status)
                        if api_status in {401, 403, 407, 451}:
                            err_text = _read_playwright_response_text(api_resp, limit=min(limit, ROBOTS_LIMIT))
                            if has_captcha(err_text):
                                raise FetchError(
                                    "CAPTCHA_REQUIRED",
                                    "The source explicitly requested a CAPTCHA.",
                                    http_status=api_status,
                                )
                            should_try_navigation = True
                        elif api_status >= 400:
                            raise FetchError("HTTP_ERROR", "The source returned an HTTP error.", http_status=api_status)
                        elif api_status == 200:
                            cl_raw = _header_value(getattr(api_resp, "headers", None), "content-length").strip()
                            if cl_raw and re.fullmatch(r"[0-9]{1,10}", cl_raw) and int(cl_raw) > limit:
                                raise FetchError("RESPONSE_TOO_LARGE", "The source document exceeded the byte limit.")
                            raw_body = api_resp.body()
                            if len(raw_body) > limit:
                                raise FetchError("RESPONSE_TOO_LARGE", "The source document exceeded the byte limit.")
                            raw_ct = _header_value(getattr(api_resp, "headers", None), "content-type").split(";", 1)[0].strip().lower()
                            if not raw_ct:
                                raw_ct = _infer_content_type(raw_body, urlsplit(api_final_url).path)
                            # If APIRequestContext received an HTML WAF page for a non-HTML doc, retry via navigation.
                            if not wants_html and (raw_ct in {"text/html", "application/xhtml+xml"} or raw_body.lstrip().startswith(b"<")):
                                sample = raw_body[:2_000_000].decode("utf-8", errors="replace")
                                block = detect_waf_or_captcha(sample)
                                if block == "CAPTCHA_REQUIRED":
                                    raise FetchError("CAPTCHA_REQUIRED", "The source explicitly requested a CAPTCHA.", http_status=api_status)
                                if block == "ACCESS_DENIED":
                                    should_try_navigation = True
                                else:
                                    body, content_type, final_url = raw_body, raw_ct, api_final_url
                            else:
                                body, content_type, final_url = raw_body, raw_ct, api_final_url
                        else:
                            should_try_navigation = True

                    # Strategy 2: Full browser page navigation / Playwright download event.
                    if should_try_navigation and body is None:
                        dl_page = context.new_page()
                        downloads: list[Any] = []
                        on_fn = getattr(dl_page, "on", None)
                        if callable(on_fn):
                            on_fn("download", downloads.append)
                        nav_resp = None
                        try:
                            nav_kwargs: dict[str, Any] = {"wait_until": "domcontentloaded", "timeout": timeout_ms}
                            if referer:
                                nav_kwargs["referer"] = referer
                            nav_resp = dl_page.goto(url, **nav_kwargs)
                        except Exception as nav_exc:
                            if not downloads and "download" not in str(nav_exc).lower():
                                raise
                        finally:
                            _record_host_request(origin_host)

                        if downloads:
                            dl = downloads[0]
                            dl_body, dl_ct, dl_url = _read_playwright_download(dl, limit=limit)
                            resolved_url = dl_url or url
                            _validate_browser_final_url(url, resolved_url, allowed_hosts=effective_allowed_hosts)
                            body, content_type, final_url = dl_body, dl_ct, resolved_url
                        elif nav_resp is not None:
                            nav_status = getattr(nav_resp, "status", 0) or 0
                            last_status = nav_status
                            nav_url = getattr(nav_resp, "url", None) or getattr(dl_page, "url", "") or url
                            _validate_browser_final_url(
                                url,
                                nav_url,
                                allowed_hosts=effective_allowed_hosts,
                                status=nav_status or None,
                            )
                            if nav_status == 429:
                                raise FetchError("RATE_LIMITED", "The source requested a pause.", http_status=nav_status)
                            if nav_status in {401, 403, 407, 451}:
                                err_text = _read_playwright_response_text(nav_resp, dl_page, limit=min(limit, ROBOTS_LIMIT))
                                if has_captcha(err_text):
                                    raise FetchError(
                                        "CAPTCHA_REQUIRED",
                                        "The source explicitly requested a CAPTCHA.",
                                        http_status=nav_status,
                                    )
                                raise FetchError("ACCESS_DENIED", "The source denied automated access.", http_status=nav_status)
                            if nav_status >= 400:
                                raise FetchError("HTTP_ERROR", "The source returned an HTTP error.", http_status=nav_status)
                            cl_raw = _header_value(getattr(nav_resp, "headers", None), "content-length").strip()
                            if cl_raw and re.fullmatch(r"[0-9]{1,10}", cl_raw) and int(cl_raw) > limit:
                                raise FetchError("RESPONSE_TOO_LARGE", "The source document exceeded the byte limit.")
                            raw_body = nav_resp.body()
                            if len(raw_body) > limit:
                                raise FetchError("RESPONSE_TOO_LARGE", "The source document exceeded the byte limit.")
                            raw_ct = _header_value(getattr(nav_resp, "headers", None), "content-type").split(";", 1)[0].strip().lower()
                            if not raw_ct:
                                raw_ct = _infer_content_type(raw_body, urlsplit(nav_url).path)
                            body, content_type, final_url = raw_body, raw_ct, nav_url
                        elif last_status in {401, 403, 407, 451}:
                            raise FetchError("ACCESS_DENIED", "The source denied automated access.", http_status=last_status)
                        else:
                            raise FetchError("NETWORK_ERROR", "The browser did not receive a document response.")
                finally:
                    close_ctx = getattr(context, "close", None)
                    if callable(close_ctx):
                        try:
                            close_ctx()
                        except Exception:
                            pass
                    browser.close()
        except FetchError:
            raise
        except Exception as exc:
            log.warning("Headless Playwright binary fetch failed for %s: %s", url, type(exc).__name__)
            raise _classify_playwright_error(exc) from None

        if body is None:
            raise FetchError("NETWORK_ERROR", "The browser did not receive a document response.")
        measurement["byte_length"] = len(body)
        if len(body) > limit:
            raise FetchError("RESPONSE_TOO_LARGE", "The source document exceeded the byte limit.")

        if content_type in {"text/html", "application/xhtml+xml"} or body.lstrip().startswith(b"<"):
            sample = body[:2_000_000].decode("utf-8", errors="replace")
            block_code = detect_waf_or_captcha(sample)
            if block_code == "CAPTCHA_REQUIRED":
                raise FetchError("CAPTCHA_REQUIRED", "The source explicitly requested a CAPTCHA.", http_status=last_status)
            if block_code == "ACCESS_DENIED":
                raise FetchError(
                    "ACCESS_DENIED",
                    "The source returned a WAF or access-denied block page.",
                    http_status=last_status,
                )

        if not content_type:
            content_type = _infer_content_type(body, urlsplit(final_url).path)
        if content_type not in allowed_ct_set:
            raise FetchError(
                "UNEXPECTED_RESPONSE",
                f"The source returned an unexpected document content type ({content_type or 'unknown'}).",
                http_status=last_status,
            )

        return body, content_type, final_url
