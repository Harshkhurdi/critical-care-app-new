"""Deterministic unit tests for the upgraded public_http engine."""

from email.message import Message
import gzip
from io import BytesIO
import logging
import ssl
from urllib.error import HTTPError
from urllib.request import Request
import zlib

import certifi
import pytest

from critical_app.adapters import public_http
from critical_app.adapters.types import FetchError


class FakeResponse(BytesIO):
    def __init__(self, body: bytes, *, status: int = 200, content_type: str = "text/html", extra_headers: dict | None = None):
        super().__init__(body)
        self.status = status
        self.headers = Message()
        self.headers["Content-Type"] = content_type
        for key, value in (extra_headers or {}).items():
            self.headers[key] = value

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def _redirect_error(url: str, status: int, location: str | None) -> HTTPError:
    headers = Message()
    headers["Content-Type"] = "text/html"
    if location is not None:
        headers["Location"] = location
    return HTTPError(url, status, "Redirect", headers, BytesIO(b""))


@pytest.fixture(autouse=True)
def _clean_public_http_state():
    public_http.reset_rate_limiter()
    saved_source = dict(public_http.SOURCE_HTTP_PROFILES)
    saved_host = dict(public_http.HOST_HTTP_PROFILES)
    saved_ca = dict(public_http.SCOPED_CA_BUNDLES)
    saved_legacy = set(public_http.LEGACY_RENEGOTIATION_HOSTS)
    saved_ssl_cache = dict(public_http._SCOPED_SSL_CONTEXTS)
    try:
        yield
    finally:
        public_http.reset_rate_limiter()
        public_http.SOURCE_HTTP_PROFILES.clear()
        public_http.SOURCE_HTTP_PROFILES.update(saved_source)
        public_http.HOST_HTTP_PROFILES.clear()
        public_http.HOST_HTTP_PROFILES.update(saved_host)
        public_http.SCOPED_CA_BUNDLES.clear()
        public_http.SCOPED_CA_BUNDLES.update(saved_ca)
        public_http.LEGACY_RENEGOTIATION_HOSTS.clear()
        public_http.LEGACY_RENEGOTIATION_HOSTS.update(saved_legacy)
        public_http._SCOPED_SSL_CONTEXTS.clear()
        public_http._SCOPED_SSL_CONTEXTS.update(saved_ssl_cache)


def test_honest_user_agent_and_standard_headers_sent():
    assert "CriticalCareTenderIntelligence/" in public_http.USER_AGENT
    assert "Chrome/" not in public_http.USER_AGENT
    assert "Safari/" not in public_http.USER_AGENT

    seen_headers = []

    class CaptureOpener:
        def open(self, request, *, timeout):
            seen_headers.append(dict(request.header_items()))
            return FakeResponse(b"<html>ok</html>")

    body = public_http.public_get(
        "https://example.gov.in/tenders",
        content_type="text/html",
        limit=1024,
        opener=CaptureOpener(),
    )
    assert body == b"<html>ok</html>"
    hdrs = {k.lower(): v for k, v in seen_headers[0].items()}
    assert hdrs["user-agent"] == public_http.USER_AGENT
    assert "text/html" in hdrs["accept"]
    assert "en-IN" in hdrs["accept-language"]
    assert hdrs["accept-encoding"] == "gzip, deflate"


def test_bounded_redirects_same_host_tracks_final_url():
    visited = []

    class RedirectOpener:
        def open(self, request, *, timeout):
            visited.append(request.full_url)
            if request.full_url == "https://portal.gov.in/tenders":
                raise _redirect_error(request.full_url, 301, "/en/tenders/")
            if request.full_url == "https://portal.gov.in/en/tenders/":
                raise _redirect_error(request.full_url, 302, "https://portal.gov.in/en/tenders/current")
            return FakeResponse(b"<html>tenders</html>")

    resp = public_http.public_get_response(
        "https://portal.gov.in/tenders",
        content_type="text/html",
        limit=1024,
        opener=RedirectOpener(),
    )
    assert resp.body == b"<html>tenders</html>"
    assert resp.final_url == "https://portal.gov.in/en/tenders/current"
    assert resp.redirect_chain == (
        "https://portal.gov.in/tenders",
        "https://portal.gov.in/en/tenders/",
    )
    assert visited == [
        "https://portal.gov.in/tenders",
        "https://portal.gov.in/en/tenders/",
        "https://portal.gov.in/en/tenders/current",
    ]


def test_bounded_redirects_allowlisted_host_via_kwarg_and_profile():
    class CrossHostOpener:
        def open(self, request, *, timeout):
            if request.full_url == "https://portal.gov.in/tenders":
                raise _redirect_error(request.full_url, 301, "https://www.portal.gov.in/tenders")
            return FakeResponse(b"<html>www ok</html>")

    # Rejected by default when www host is not allowlisted.
    with pytest.raises(FetchError) as blocked:
        public_http.public_get(
            "https://portal.gov.in/tenders",
            content_type="text/html",
            limit=1024,
            opener=CrossHostOpener(),
        )
    assert blocked.value.error_code == "REDIRECT_DISALLOWED"
    assert blocked.value.http_status == 301

    # Allowed via kwarg.
    resp = public_http.public_get_response(
        "https://portal.gov.in/tenders",
        content_type="text/html",
        limit=1024,
        opener=CrossHostOpener(),
        allowed_redirect_hosts=("www.portal.gov.in",),
    )
    assert resp.final_url == "https://www.portal.gov.in/tenders"
    assert resp.body == b"<html>www ok</html>"

    # Allowed via registered source profile.
    public_http.register_source_profile(
        "test-portal",
        public_http.HttpProfile(allowed_redirect_hosts=frozenset({"www.portal.gov.in"})),
    )
    resp2 = public_http.public_get_response(
        "https://portal.gov.in/tenders",
        content_type="text/html",
        limit=1024,
        opener=CrossHostOpener(),
        source_key="test-portal",
    )
    assert resp2.final_url == "https://www.portal.gov.in/tenders"


def test_redirects_reject_https_to_http_downgrade_even_on_same_host():
    class DowngradeOpener:
        def open(self, request, *, timeout):
            raise _redirect_error(request.full_url, 302, "http://portal.gov.in/tenders")

    with pytest.raises(FetchError) as err:
        public_http.public_get(
            "https://portal.gov.in/tenders",
            content_type="text/html",
            limit=1024,
            opener=DowngradeOpener(),
        )
    assert err.value.error_code == "REDIRECT_DISALLOWED"
    assert "HTTPS-to-HTTP" in str(err.value)


def test_redirects_enforce_max_5_hops():
    class LoopOpener:
        def __init__(self, final_hop: int):
            self.final_hop = final_hop

        def open(self, request, *, timeout):
            hop = int(request.full_url.rsplit("/", 1)[-1])
            if hop < self.final_hop:
                raise _redirect_error(request.full_url, 302, f"https://portal.gov.in/{hop + 1}")
            return FakeResponse(f"hop {hop}".encode())

    # 5 hops succeeds (0 -> 1 -> 2 -> 3 -> 4 -> 5).
    resp = public_http.public_get_response(
        "https://portal.gov.in/0",
        content_type="text/html",
        limit=1024,
        opener=LoopOpener(5),
    )
    assert resp.final_url == "https://portal.gov.in/5"
    assert len(resp.redirect_chain) == 5

    # 6th hop is rejected.
    with pytest.raises(FetchError) as err:
        public_http.public_get(
            "https://portal.gov.in/0",
            content_type="text/html",
            limit=1024,
            opener=LoopOpener(6),
        )
    assert err.value.error_code == "REDIRECT_DISALLOWED"
    assert "maximum redirect limit" in str(err.value)


def test_robots_txt_follows_bounded_redirects_and_rejects_downgrade(monkeypatch):
    class RobotsRedirectOpener:
        def open(self, request, *, timeout):
            if request.full_url == "https://portal.gov.in/robots.txt":
                raise _redirect_error(request.full_url, 301, "https://www.portal.gov.in/robots.txt")
            return FakeResponse(b"User-agent: *\nAllow: /\n", content_type="text/plain")

    monkeypatch.setattr(public_http, "build_opener", lambda *handlers: RobotsRedirectOpener())

    # Cross-host robots redirect disallowed without allowlist -> ROBOTS_UNVERIFIED.
    with pytest.raises(FetchError) as err:
        public_http.check_robots("https://portal.gov.in/tenders", "https://portal.gov.in/robots.txt")
    assert err.value.error_code == "ROBOTS_UNVERIFIED"

    # Allowlisted host robots redirect succeeds.
    public_http.check_robots(
        "https://portal.gov.in/tenders",
        "https://portal.gov.in/robots.txt",
        allowed_redirect_hosts=("www.portal.gov.in",),
    )


def test_bounded_redirect_handler_blocks_downgrade_and_cross_host():
    handler = public_http.BoundedRedirectHandler(allowed_hosts={"www.portal.gov.in"}, max_redirects=2)
    req = Request("https://portal.gov.in/start")
    headers = Message()

    ok = handler.redirect_request(req, BytesIO(), 302, "Found", headers, "https://www.portal.gov.in/next")
    assert ok is not None and ok.full_url == "https://www.portal.gov.in/next"

    downgrade = handler.redirect_request(req, BytesIO(), 302, "Found", headers, "http://portal.gov.in/next")
    assert downgrade is None

    evil = handler.redirect_request(req, BytesIO(), 302, "Found", headers, "https://evil.example/next")
    assert evil is None


def test_check_robots_honours_crawl_delay_and_paces_subsequent_requests(monkeypatch):
    sleeps = []
    monkeypatch.setattr(public_http, "sleep", sleeps.append)

    class RobotsAndPageOpener:
        def open(self, request, *, timeout):
            if request.full_url.endswith("/robots.txt"):
                return FakeResponse(b"User-agent: *\nCrawl-delay: 2.5\nAllow: /\n", content_type="text/plain")
            return FakeResponse(b"<html>page</html>", content_type="text/html")

    monkeypatch.setattr(public_http, "build_opener", lambda *handlers: RobotsAndPageOpener())

    public_http.check_robots("https://slow.gov.in/tenders", "https://slow.gov.in/robots.txt")
    assert len(sleeps) == 1
    assert sleeps[0] == pytest.approx(2.5, abs=0.2)
    assert public_http.host_crawl_delay("slow.gov.in") == 2.5

    # Immediate target page GET does not double-sleep.
    body = public_http.public_get("https://slow.gov.in/tenders", content_type="text/html", limit=1024)
    assert body == b"<html>page</html>"
    assert len(sleeps) == 1

    # A second immediate GET on the same host sleeps again to respect Crawl-delay.
    body2 = public_http.public_get("https://slow.gov.in/tenders?p=2", content_type="text/html", limit=1024)
    assert body2 == b"<html>page</html>"
    assert len(sleeps) == 2
    assert sleeps[1] == pytest.approx(2.5, abs=0.2)


def test_check_robots_honours_request_rate_and_defers_above_cap(monkeypatch):
    sleeps = []
    monkeypatch.setattr(public_http, "sleep", sleeps.append)
    monkeypatch.setattr(
        public_http,
        "public_get",
        lambda *args, **kwargs: b"User-agent: *\nRequest-rate: 2/5\nAllow: /\n",
    )

    public_http.check_robots("https://rated.gov.in/tenders", "https://rated.gov.in/robots.txt")
    assert sleeps == [pytest.approx(2.5, abs=0.05)]
    assert public_http.host_crawl_delay("rated.gov.in") == pytest.approx(2.5)

    # Excessive delay above 30s cap returns RATE_LIMITED deferral without sleeping.
    sleeps.clear()
    monkeypatch.setattr(
        public_http,
        "public_get",
        lambda *args, **kwargs: b"User-agent: *\nCrawl-delay: 120\nAllow: /\n",
    )
    with pytest.raises(FetchError) as err:
        public_http.check_robots("https://excessive.gov.in/tenders", "https://excessive.gov.in/robots.txt")
    assert err.value.error_code == "RATE_LIMITED"
    assert err.value.retry_after_seconds == 120
    assert sleeps == []


def test_check_robots_strictly_blocks_ireps_disallow_without_sleeping(monkeypatch):
    sleeps = []
    monkeypatch.setattr(public_http, "sleep", sleeps.append)
    ireps_robots = b"User-agent: *\nCrawl-delay: 5\nDisallow: /\n"
    monkeypatch.setattr(public_http, "public_get", lambda *args, **kwargs: ireps_robots)

    with pytest.raises(FetchError) as err:
        public_http.check_robots(
            "https://www.ireps.gov.in/epsn/home/showTenderDetails.do",
            "https://www.ireps.gov.in/robots.txt",
        )
    assert err.value.error_code == "ROBOTS_DISALLOWED"
    assert sleeps == []


def test_check_robots_matches_honest_bot_token_over_wildcard(monkeypatch):
    robots = (
        b"User-agent: *\nDisallow: /tenders\n\n"
        b"User-agent: CriticalCareTenderIntelligence\nAllow: /tenders\n"
    )
    monkeypatch.setattr(public_http, "public_get", lambda *args, **kwargs: robots)
    public_http.check_robots("https://friendly.gov.in/tenders", "https://friendly.gov.in/robots.txt")


def test_gzip_and_deflate_decompression_and_bomb_guard():
    payload = b"<html>" + b"ventilator tender " * 200 + b"</html>"

    # gzip
    gz_resp = FakeResponse(gzip.compress(payload), extra_headers={"Content-Encoding": "gzip"})
    assert public_http.read_body(gz_resp, 10_000, public_http.monotonic() + 5) == payload

    # x-gzip
    xgz_resp = FakeResponse(gzip.compress(payload), extra_headers={"Content-Encoding": "x-gzip"})
    assert public_http.read_body(xgz_resp, 10_000, public_http.monotonic() + 5) == payload

    # standard zlib deflate
    deflate_resp = FakeResponse(zlib.compress(payload), extra_headers={"Content-Encoding": "deflate"})
    assert public_http.read_body(deflate_resp, 10_000, public_http.monotonic() + 5) == payload

    # raw RFC 1951 deflate (no zlib wrapper)
    compressor = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    raw_deflate = compressor.compress(payload) + compressor.flush()
    raw_resp = FakeResponse(raw_deflate, extra_headers={"Content-Encoding": "deflate"})
    assert public_http.read_body(raw_resp, 10_000, public_http.monotonic() + 5) == payload

    # Gzip decompression bomb: tiny compressed size (~2 KB) expands to 2 MB, limit is 4 KB.
    bomb = gzip.compress(b"\x00" * (2 * 1024 * 1024))
    assert len(bomb) < 4_096
    bomb_resp = FakeResponse(
        bomb,
        extra_headers={"Content-Encoding": "gzip", "Content-Length": str(len(bomb))},
    )
    with pytest.raises(FetchError) as bomb_err:
        public_http.read_body(bomb_resp, 4_096, public_http.monotonic() + 5)
    assert bomb_err.value.error_code == "RESPONSE_TOO_LARGE"

    # Corrupt gzip stream -> UNEXPECTED_RESPONSE.
    corrupt_resp = FakeResponse(b"not-valid-gzip-data", extra_headers={"Content-Encoding": "gzip"})
    with pytest.raises(FetchError) as corrupt_err:
        public_http.read_body(corrupt_resp, 4_096, public_http.monotonic() + 5)
    assert corrupt_err.value.error_code == "UNEXPECTED_RESPONSE"

    # Unsupported Content-Encoding -> UNEXPECTED_RESPONSE.
    br_resp = FakeResponse(b"compressed", extra_headers={"Content-Encoding": "br"})
    with pytest.raises(FetchError) as br_err:
        public_http.read_body(br_resp, 4_096, public_http.monotonic() + 5)
    assert br_err.value.error_code == "UNEXPECTED_RESPONSE"


def test_scoped_ca_bundle_builds_strict_verified_context_and_audits(tmp_path, caplog):
    # Extract a real public PEM certificate from certifi as a valid fixture intermediate.
    bundle_text = open(certifi.where(), "r", encoding="utf-8").read()
    begin = bundle_text.index("-----BEGIN CERTIFICATE-----")
    end = bundle_text.index("-----END CERTIFICATE-----", begin) + len("-----END CERTIFICATE-----")
    pem_file = tmp_path / "fixture-intermediate.pem"
    pem_file.write_text(bundle_text[begin:end] + "\n", encoding="utf-8")

    # Unscoped host uses default TLS_CONTEXT.
    assert public_http.build_ssl_context("regular.gov.in") is public_http.TLS_CONTEXT

    # Scoped host loads strict verified context (never CERT_NONE / check_hostname=False) and emits audit log.
    public_http.register_scoped_ca_bundle("scoped-ca.gov.in", str(pem_file))
    with caplog.at_level(logging.INFO, logger=public_http.log.name):
        ctx = public_http.build_ssl_context("scoped-ca.gov.in")

    assert ctx is not public_http.TLS_CONTEXT
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True
    assert any("scoped-ca.gov.in" in rec.message and "fixture-intermediate.pem" in rec.message for rec in caplog.records)

    # Path traversal outside adapters/ca/ is rejected for relative paths.
    with pytest.raises(ValueError, match="escapes CA directory"):
        public_http.build_ssl_context("escape.gov.in", ca_bundle_files=("../../public_http.py",))


def test_check_robots_rfc9309_allows_soft_404_html_and_logs_info(monkeypatch, caplog):
    class Soft404Opener:
        def open(self, request, *, timeout):
            if request.full_url == "https://esic.gov.in/robots.txt":
                raise _redirect_error(request.full_url, 302, "https://esic.gov.in/404")
            return FakeResponse(
                b"<!DOCTYPE html><html><head><title>404 Not Found</title></head><body>Page not found</body></html>",
                content_type="text/html; charset=UTF-8",
            )

    monkeypatch.setattr(public_http, "build_opener", lambda *handlers: Soft404Opener())
    with caplog.at_level(logging.INFO, logger=public_http.log.name):
        public_http.check_robots("https://esic.gov.in/tenders", "https://esic.gov.in/robots.txt")
    assert any("RFC 9309" in rec.message and "esic.gov.in/robots.txt" in rec.message for rec in caplog.records)


@pytest.mark.parametrize(
    ("host", "redirect_target"),
    [
        ("bbmb.gov.in", "http://bbmb.gov.in/error.htm"),
        ("rgmchamirpur.org", "http://rgmchamirpur.org/index.php"),
    ],
)
def test_check_robots_rfc9309_allows_same_host_error_or_home_redirect_without_downgrading(
    monkeypatch, caplog, host, redirect_target
):
    visited = []

    class LegacyRobotsRedirectOpener:
        def open(self, request, *, timeout):
            visited.append(request.full_url)
            raise _redirect_error(request.full_url, 302, redirect_target)

    monkeypatch.setattr(public_http, "build_opener", lambda *handlers: LegacyRobotsRedirectOpener())
    with caplog.at_level(logging.INFO, logger=public_http.log.name):
        public_http.check_robots(f"https://{host}/tenders", f"https://{host}/robots.txt")

    # Never followed the insecure http:// hop; only fetched the https://.../robots.txt URL.
    assert visited == [f"https://{host}/robots.txt"]
    assert any("RFC 9309" in rec.message and host in rec.message for rec in caplog.records)

    # Actual content fetches MUST STILL strictly reject HTTPS-to-HTTP redirects to error/home paths!
    with pytest.raises(FetchError) as content_err:
        public_http.public_get(f"https://{host}/tenders", content_type="text/html", limit=1024)
    assert content_err.value.error_code == "REDIRECT_DISALLOWED"
    assert "HTTPS-to-HTTP" in str(content_err.value)


def test_check_robots_still_rejects_https_to_http_downgrade_to_robots_txt(monkeypatch):
    class DowngradeRobotsOpener:
        def open(self, request, *, timeout):
            raise _redirect_error(request.full_url, 302, "http://portal.gov.in/robots.txt")

    monkeypatch.setattr(public_http, "build_opener", lambda *handlers: DowngradeRobotsOpener())
    with pytest.raises(FetchError) as err:
        public_http.check_robots("https://portal.gov.in/tenders", "https://portal.gov.in/robots.txt")
    assert err.value.error_code == "ROBOTS_UNVERIFIED"


@pytest.mark.parametrize(
    ("html", "expected_code"),
    [
        (
            b"<html><head><title>Request Rejected</title></head><body>The requested URL was rejected. "
            b"Please consult with your administrator.<br>Your support ID is: 850865994022104695</body></html>",
            "ACCESS_DENIED",
        ),
        (
            b"<html><head><title>Access Denied</title></head><body>You don't have permission to access /robots.txt.</body></html>",
            "ACCESS_DENIED",
        ),
        (
            b"<html><head><title>Attention Required! | Cloudflare</title></head><body>Cloudflare Ray ID: abc123</body></html>",
            "ACCESS_DENIED",
        ),
        (
            b'<html><body><form><input name="captchaText" placeholder="Enter Captcha"></form></body></html>',
            "CAPTCHA_REQUIRED",
        ),
        (
            b"<html><body><pre>User-agent: *\nDisallow: /tenders</pre></body></html>",
            "ROBOTS_UNVERIFIED",
        ),
    ],
)
def test_check_robots_strictly_rejects_waf_captcha_and_directive_html(monkeypatch, html, expected_code):
    class HtmlRobotsOpener:
        def open(self, request, *, timeout):
            return FakeResponse(html, status=200, content_type="text/html; charset=utf-8")

    monkeypatch.setattr(public_http, "build_opener", lambda *handlers: HtmlRobotsOpener())
    with pytest.raises(FetchError) as err:
        public_http.check_robots("https://waf.gov.in/tenders", "https://waf.gov.in/robots.txt")
    assert err.value.error_code == expected_code


def test_legacy_renegotiation_scoped_with_strict_tls_verification_and_audit(caplog):
    legacy_flag = getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0)

    # Pre-registered phsc.punjab.gov.in and www.phsc.punjab.gov.in use legacy renegotiation with strict cert checks.
    assert "phsc.punjab.gov.in" in public_http.LEGACY_RENEGOTIATION_HOSTS
    assert "www.phsc.punjab.gov.in" in public_http.LEGACY_RENEGOTIATION_HOSTS
    assert public_http.resolve_http_profile("https://phsc.punjab.gov.in/en").allow_legacy_renegotiation is True
    assert public_http.resolve_http_profile("https://regular.gov.in/en").allow_legacy_renegotiation is False

    # Regular hosts remain on default TLS_CONTEXT without legacy renegotiation.
    regular_ctx = public_http.build_ssl_context("regular.gov.in")
    assert regular_ctx is public_http.TLS_CONTEXT

    # Pre-registered host builds a strictly verified context with OP_LEGACY_SERVER_CONNECT and audit log.
    with caplog.at_level(logging.INFO, logger=public_http.log.name):
        phsc_ctx = public_http.build_ssl_context("phsc.punjab.gov.in")
    assert phsc_ctx is not public_http.TLS_CONTEXT
    assert phsc_ctx.verify_mode == ssl.CERT_REQUIRED
    assert phsc_ctx.check_hostname is True
    if legacy_flag:
        assert (phsc_ctx.options & legacy_flag) == legacy_flag
    assert any(
        "OP_LEGACY_SERVER_CONNECT" in rec.message and "phsc.punjab.gov.in" in rec.message
        for rec in caplog.records
    )

    # Explicit HttpProfile(allow_legacy_renegotiation=True) and register_legacy_renegotiation_host() work identically.
    public_http.register_legacy_renegotiation_host("legacy-hospital.gov.in")
    assert public_http.resolve_http_profile("https://legacy-hospital.gov.in/tenders").allow_legacy_renegotiation is True
    profile_ctx = public_http.build_ssl_context("profile-only.gov.in", allow_legacy_renegotiation=True)
    assert profile_ctx.verify_mode == ssl.CERT_REQUIRED
    assert profile_ctx.check_hostname is True
    if legacy_flag:
        assert (profile_ctx.options & legacy_flag) == legacy_flag
