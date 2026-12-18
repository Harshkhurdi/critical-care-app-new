"""Deterministic unit tests for GeM session/CSRF reuse, compression, backoff/reset,
shared bidplus.gem.gov.in concurrency coordination, and HSCC plain-HTTP document opt-in.
"""

from __future__ import annotations

from datetime import date
from email.message import Message
import gzip
from http.client import RemoteDisconnected
from io import BytesIO
import json
from pathlib import Path
import re
import threading
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs
from urllib.request import Request
from uuid import uuid4
import zlib

import pytest

from critical_app import auto_verify_sources as avs
from critical_app import scans_worker
from critical_app.adapters import ADAPTERS, gem, public_http
from critical_app.adapters.national_and_regional_new import HSCCAdapter
from critical_app.adapters.types import FetchError, FetchedPage, PageSpec
from tests.test_gem import results, row


def _listing_html(token: str) -> bytes:
    return f"""
    <input type="search" id="searchBid">
    <button id="searchBidRA">Search</button>
    <input type="checkbox" id="ongoing_bids">
    <input type="hidden" id="cname" value="{gem.CSRF_FIELD}">
    <input type="hidden" id="chash" value="{token}">
    <script>
    window.filter['bidStatusType'] = "ongoing_bids";
    const endpoint = "{gem.SEARCH}";
    const parameters = {{"{gem.CSRF_FIELD}": "{token}"}};
    if (page) {{ postdata['page'] = page; }}
    const pager = {{ onPageClick: function (pageNumber) {{ loadBids(pageNumber); }} }};
    searchType('exact');
    window.param['searchType'] = type;
    window.param['searchBid'] = searchparam;
    bidStatusTypeFilter('ongoing_bids');
    postdata['param'] = window.param;
    postdata['filter'] = window.filter;
    end_date_js = new Date(bidData.final_end_date_sort);
    end_date_js.getUTCDate(); end_date_js.getUTCMonth(); end_date_js.getUTCFullYear();
    end_date_js.toLocaleTimeString('en-IN', {{timeZone: 'UTC'}});
    bidData.b_bid_type==1; getOtherDetails; /public-bid-other-details/; /bidding/bid/viewCorrigendum/;
    view_corrigendum_modal; details.corrigendum;
    </script>
    """.encode()


def _advanced_html(token: str, category_value: str) -> bytes:
    return f"""
    <select id="categorybid"><option value="{category_value}">ICU Ventilators (V2)</option></select>
    <a onclick="searchBid('bidNumber')">Search</a>
    <script>
    var form = {{dateFormat: 'yy-mm-dd'}};
    payload['category'] = document.getElementById("categorybid").value;
    payload['bidNumber'] = document.getElementById("bno").value;
    payload['bidEndFrom'] = document.getElementById("from_date_bid").value;
    payload['bidEndTo'] = document.getElementById("to_date_bid").value;
    payload['page'] = window.currentPage;
    var pager = {{onPageClick: function(pageNumber) {{window.currentPage = pageNumber; loadBids(payload)}}}};
    $.ajax({{url: '{gem.ADVANCED_SEARCH}', data: {{'{gem.CSRF_FIELD}': '{token}'}}}});
    </script>
    """.encode()


class _FakeResponse:
    def __init__(
        self,
        body: bytes,
        *,
        content_type: str = "application/json",
        status: int = 200,
        content_encoding: str | None = None,
    ) -> None:
        self.status = status
        self.headers = Message()
        self.headers["Content-Type"] = content_type
        if content_encoding:
            self.headers["Content-Encoding"] = content_encoding
        self._buf = BytesIO(body)

    def read1(self, size: int = -1) -> bytes:
        return self._buf.read1(size)

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.fixture(autouse=True)
def _reset_gem_state():
    gem.clear_gem_session_cache()
    gem.reset_gem_host_gate()
    old_conc = gem.GEM_HOST_MAX_CONCURRENCY
    old_interval = gem.GEM_HOST_MIN_INTERVAL_SECONDS
    yield
    gem.clear_gem_session_cache()
    gem.configure_gem_host_gate(max_concurrency=old_conc, min_interval=old_interval)
    gem.reset_gem_host_gate()


# =============================================================================
# 1. GeM Session & CSRF Reuse Across Pagination + Refresh Triggers
# =============================================================================


def test_submit_search_reuses_csrf_and_session_across_pagination_pages(monkeypatch):
    gem.configure_gem_host_gate(max_concurrency=1, min_interval=0.0)
    token = "a" * 32
    form_calls: list[str] = []
    post_calls: list[tuple[object, dict, str]] = []

    def fake_anonymous_form(url: str):
        form_calls.append(url)
        opener = object()
        headers = {"User-Agent": gem.USER_AGENT, "Accept-Encoding": "gzip, deflate"}
        return opener, headers, _listing_html(token).decode()

    def fake_request_body(opener, request, allowed_types):
        assert request.get_method() == "POST"
        fields = parse_qs(request.data.decode())
        post_calls.append((opener, json.loads(fields["payload"][0]), fields[gem.CSRF_FIELD][0]))
        return b'{"ok":true}'

    monkeypatch.setattr(gem, "anonymous_form", fake_anonymous_form)
    monkeypatch.setattr(gem, "request_body", fake_request_body)

    for page in (1, 2, 3):
        assert gem.submit_search("ventilator", page) == b'{"ok":true}'

    assert form_calls == [gem.LISTING]
    assert len(post_calls) == 3
    assert len({id(op) for op, _, _ in post_calls}) == 1
    assert [csrf for _, _, csrf in post_calls] == [token, token, token]
    assert post_calls[0][1].get("page") is None
    assert post_calls[1][1]["page"] == 2
    assert post_calls[2][1]["page"] == 3

    # clear_gem_session_cache forces a fresh session acquisition on the next query.
    gem.clear_gem_session_cache()
    assert gem.submit_search("defibrillator", 1) == b'{"ok":true}'
    assert form_calls == [gem.LISTING, gem.LISTING]


def test_submit_advanced_reuses_csrf_and_session_across_pagination_pages(monkeypatch):
    gem.configure_gem_host_gate(max_concurrency=1, min_interval=0.0)
    token = "b" * 32
    query = gem.REGIONAL_QUERIES[0]
    start, end = date(2026, 12, 1), date(2026, 12, 30)
    form_calls: list[str] = []
    post_openers: list[object] = []
    post_pages: list[int] = []

    monkeypatch.setattr(gem, "check_robots", lambda *_: None)

    def fake_anonymous_form(url: str):
        form_calls.append(url)
        return object(), {"User-Agent": gem.USER_AGENT, "Accept-Encoding": "gzip, deflate"}, _advanced_html(
            token, query.value
        ).decode()

    def fake_request_body(opener, request, allowed_types):
        fields = parse_qs(request.data.decode())
        payload = json.loads(fields["payload"][0])
        assert fields[gem.CSRF_FIELD] == [token]
        post_openers.append(opener)
        post_pages.append(payload["page"])
        return b'{"ok":true}'

    monkeypatch.setattr(gem, "anonymous_form", fake_anonymous_form)
    monkeypatch.setattr(gem, "request_body", fake_request_body)

    for ordinal in (1, 2, 3):
        assert gem.submit_advanced(query, start, end, ordinal) == b'{"ok":true}'

    assert form_calls == [gem.ADVANCED]
    assert len({id(op) for op in post_openers}) == 1
    assert post_pages == [1, 2, 3]


def test_cached_session_refreshes_on_ttl_expiry(monkeypatch):
    gem.configure_gem_host_gate(max_concurrency=1, min_interval=0.0)
    now = [1000.0]
    monkeypatch.setattr(gem, "monotonic", lambda: now[0])

    tokens = ["1" * 32, "2" * 32]
    form_calls: list[str] = []
    seen_tokens: list[str] = []

    def fake_anonymous_form(url: str):
        form_calls.append(url)
        tok = tokens[len(form_calls) - 1]
        return object(), {"User-Agent": gem.USER_AGENT, "Accept-Encoding": "gzip, deflate"}, _listing_html(tok).decode()

    def fake_request_body(opener, request, allowed_types):
        fields = parse_qs(request.data.decode())
        seen_tokens.append(fields[gem.CSRF_FIELD][0])
        return b"ok"

    monkeypatch.setattr(gem, "anonymous_form", fake_anonymous_form)
    monkeypatch.setattr(gem, "request_body", fake_request_body)

    assert gem.submit_search("ventilator", 1) == b"ok"
    now[0] += gem.SESSION_TTL_SECONDS - 10.0
    assert gem.submit_search("ventilator", 2) == b"ok"
    assert len(form_calls) == 1

    # Advance past TTL -> must refresh session and pick up new CSRF token.
    now[0] += 20.0
    assert gem.submit_search("ventilator", 3) == b"ok"
    assert len(form_calls) == 2
    assert seen_tokens == ["1" * 32, "1" * 32, "2" * 32]


@pytest.mark.parametrize(
    "failure",
    [
        FetchError("ACCESS_DENIED", "Forbidden", http_status=403),
        FetchError("HTTP_ERROR", "Session expired", http_status=419),
        b"The action you have requested is not allowed.",
        json.dumps({"status": 0, "code": 403, "message": "Invalid CSRF token"}).encode(),
        RemoteDisconnected("stale keep-alive"),
    ],
)
def test_cached_session_invalidates_and_retries_once_on_csrf_403_419_or_disconnect(monkeypatch, failure):
    gem.configure_gem_host_gate(max_concurrency=1, min_interval=0.0)
    tokens = ["a" * 32, "b" * 32]
    form_calls: list[str] = []
    post_tokens: list[str] = []
    should_fail = {"page2": True}

    def fake_anonymous_form(url: str):
        form_calls.append(url)
        tok = tokens[len(form_calls) - 1]
        return object(), {"User-Agent": gem.USER_AGENT, "Accept-Encoding": "gzip, deflate"}, _listing_html(tok).decode()

    def fake_request_body(opener, request, allowed_types):
        fields = parse_qs(request.data.decode())
        payload = json.loads(fields["payload"][0])
        tok = fields[gem.CSRF_FIELD][0]
        post_tokens.append(tok)
        if payload.get("page") == 2 and should_fail["page2"]:
            should_fail["page2"] = False
            if isinstance(failure, BaseException):
                raise failure
            return failure
        return b"ok-page"

    monkeypatch.setattr(gem, "anonymous_form", fake_anonymous_form)
    monkeypatch.setattr(gem, "request_body", fake_request_body)

    assert gem.submit_search("ventilator", 1) == b"ok-page"
    assert gem.submit_search("ventilator", 2) == b"ok-page"
    assert len(form_calls) == 2
    assert post_tokens == ["a" * 32, "a" * 32, "b" * 32]


def test_cached_session_never_retries_captcha_or_rate_limit(monkeypatch):
    gem.configure_gem_host_gate(max_concurrency=1, min_interval=0.0)
    for err in (
        FetchError("CAPTCHA_REQUIRED", "CAPTCHA requested", http_status=403),
        FetchError("RATE_LIMITED", "Rate limited", http_status=429, retry_after_seconds=60),
    ):
        gem.clear_gem_session_cache()
        form_calls: list[str] = []

        def fake_anonymous_form(url: str):
            form_calls.append(url)
            return object(), {"User-Agent": gem.USER_AGENT, "Accept-Encoding": "gzip, deflate"}, _listing_html(
                "c" * 32
            ).decode()

        calls = [0]

        def fake_request_body(opener, request, allowed_types):
            calls[0] += 1
            if calls[0] == 2:
                raise err
            return b"ok"

        monkeypatch.setattr(gem, "anonymous_form", fake_anonymous_form)
        monkeypatch.setattr(gem, "request_body", fake_request_body)

        assert gem.submit_search("ventilator", 1) == b"ok"
        with pytest.raises(FetchError) as exc:
            gem.submit_search("ventilator", 2)
        assert exc.value.error_code == err.error_code
        assert len(form_calls) == 1


# =============================================================================
# 2. Accept-Encoding: gzip, deflate & Response Decompression
# =============================================================================


def test_gem_requests_gzip_deflate_and_decompresses_responses(monkeypatch):
    gem.configure_gem_host_gate(max_concurrency=1, min_interval=0.0)
    token = "d" * 32
    raw_html = _listing_html(token)
    raw_json = results([row()]).encode()
    captured_headers: list[tuple[str, str | None]] = []

    class CompressedOpener:
        def open(self, request, timeout):
            captured_headers.append((request.get_method(), request.get_header("Accept-encoding")))
            if request.get_method() == "GET":
                return _FakeResponse(
                    gzip.compress(raw_html),
                    content_type="text/html",
                    content_encoding="gzip",
                )
            return _FakeResponse(
                zlib.compress(raw_json),
                content_type="application/json",
                content_encoding="deflate",
            )

    monkeypatch.setattr(gem, "_build_gem_opener", lambda cookie_jar=None: CompressedOpener())

    body = gem.submit_search("ventilator", 1)
    assert body == raw_json
    assert captured_headers == [
        ("GET", "gzip, deflate"),
        ("POST", "gzip, deflate"),
    ]

    # Also verify raw RFC 1951 deflate (no zlib wrapper) and gzipped empty 404 JSON.
    raw_deflate_compressor = zlib.compressobj(level=6, method=zlib.DEFLATED, wbits=-zlib.MAX_WBITS)
    raw_deflate_payload = raw_deflate_compressor.compress(raw_json) + raw_deflate_compressor.flush()

    class RawDeflateOpener:
        def open(self, request, timeout):
            return _FakeResponse(
                raw_deflate_payload,
                content_type="application/json",
                content_encoding="deflate",
            )

    assert gem.request_body(RawDeflateOpener(), Request(gem.SEARCH, data=b"x=1"), {"application/json"}) == raw_json

    empty_404 = json.dumps({"status": 0, "code": 404, "message": "No data found"}).encode()
    gz_headers = Message()
    gz_headers["Content-Type"] = "application/json"
    gz_headers["Content-Encoding"] = "gzip"

    class GzippedEmpty404Opener:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, 404, "Not Found", gz_headers, BytesIO(gzip.compress(empty_404)))

    assert gem.request_body(GzippedEmpty404Opener(), Request(gem.SEARCH, data=b"x=1"), {"application/json"}) == empty_404


# =============================================================================
# 3. Exponential Backoff + Jitter & Clean Opener Reset on RemoteDisconnected
# =============================================================================


def test_gem_disconnect_backoff_is_exponential_with_jitter_and_resets_opener(monkeypatch):
    gem.configure_gem_host_gate(max_concurrency=1, min_interval=0.0)
    assert gem.DISCONNECT_BACKOFF == (1.0, 2.0, 4.0, 8.0)

    sleeps: list[float] = []
    monkeypatch.setattr(public_http, "sleep", sleeps.append)
    # Deterministic upper-half jitter (10% of delay -> 1.1, 2.2, 4.4, 8.8)
    monkeypatch.setattr(gem.random, "uniform", lambda lo, hi: hi * 0.4)

    created_openers: list[object] = []
    closed_openers: list[object] = []
    attempts_by_opener: list[int] = []

    class TrackedOpener:
        def __init__(self, idx: int, cookie_jar):
            self.idx = idx
            self._gem_cookie_jar = cookie_jar
            self.closed = False

        def open(self, request, timeout):
            assert not self.closed, "Closed/dead opener must never be reused after RemoteDisconnected"
            attempts_by_opener.append(self.idx)
            if len(attempts_by_opener) <= 4:
                raise RemoteDisconnected(f"drop-{self.idx}")
            return _FakeResponse(b'{"status":1,"code":200}')

        def close(self):
            self.closed = True
            closed_openers.append(self.idx)

    def fake_build_opener(cookie_jar=None):
        jar = cookie_jar if cookie_jar is not None else gem.CookieJar()
        op = TrackedOpener(len(created_openers) + 1, jar)
        created_openers.append(op)
        return op

    monkeypatch.setattr(gem, "_build_gem_opener", fake_build_opener)

    initial_opener = gem._build_gem_opener()
    body = gem.request_body(initial_opener, Request(gem.SEARCH, data=b"payload=ok"), {"application/json"})
    assert body == b'{"status":1,"code":200}'
    # 1.0 + 0.1, 2.0 + 0.2, 4.0 + 0.4, 8.0 + 0.8
    assert [round(s, 4) for s in sleeps] == [1.1, 2.2, 4.4, 8.8]
    # Every retry created a brand-new opener and closed the previous one (never reusing dead sockets).
    assert attempts_by_opener == [1, 2, 3, 4, 5]
    assert closed_openers == [1, 2, 3, 4]
    assert all(op._gem_cookie_jar is initial_opener._gem_cookie_jar for op in created_openers)


# =============================================================================
# 4. Shared Host Concurrency Semaphore & Pacing Between Scan & Verification
# =============================================================================


def test_shared_gem_host_gate_serializes_scan_and_verification_threads_with_pacing(monkeypatch):
    # Use a short real interval (60ms) so the test proves genuine multi-thread serialization quickly.
    interval = 0.06
    gem.configure_gem_host_gate(max_concurrency=1, min_interval=interval)

    active = 0
    peak_active = 0
    state_lock = threading.Lock()
    events: list[tuple[str, float, float]] = []
    errors: list[BaseException] = []

    def record_in_flight(label: str, hold_seconds: float = 0.04):
        nonlocal active, peak_active
        start = time.monotonic()
        with state_lock:
            active += 1
            peak_active = max(peak_active, active)
        time.sleep(hold_seconds)
        end = time.monotonic()
        with state_lock:
            active -= 1
            events.append((label, start, end))

    # Fake scan adapter invoked through scans_worker.process_claim (uses host_request_slot + nested re-entry)
    class FakeGemScanAdapter:
        parser_version = "test-v1"

        def fetch(self, page: PageSpec) -> FetchedPage:
            # Verify same-thread re-entrancy inside scans_worker -> adapter -> request_body never deadlocks.
            with gem.host_request_slot(gem.SEARCH):
                record_in_flight("scan")
            return FetchedPage([], 0, "fp", page)

    monkeypatch.setattr(scans_worker, "finish_page", lambda *a, **kw: True)
    monkeypatch.setattr(avs, "check_robots", lambda *a, **kw: None)

    def fake_public_get(url: str, **kwargs) -> bytes:
        record_in_flight("verify-pdf")
        return b"%PDF-1.4\n%verified\n"

    monkeypatch.setattr(avs, "public_get", fake_public_get)

    claim = scans_worker.Claim(
        scan_id=uuid4(),
        source_key="gem",
        page_key="gem-ventilators",
        number=1,
        url=gem.LISTING,
        host="bidplus.gem.gov.in",
        token=uuid4(),
        attempts=1,
    )

    def run_scan():
        try:
            scans_worker.process_claim(claim, FakeGemScanAdapter())
        except BaseException as exc:
            errors.append(exc)

    def run_verify():
        try:
            body, kind = avs.retrieve_document("https://bidplus.gem.gov.in/showbidDocument/10213965")
            assert kind == "pdf" and body.startswith(b"%PDF-")
        except BaseException as exc:
            errors.append(exc)

    t1 = threading.Thread(target=run_scan, name="scan-worker-test")
    t2 = threading.Thread(target=run_verify, name="official-verification-test")
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert not t1.is_alive() and not t2.is_alive(), "Deadlock detected in shared GeM host gate!"
    assert not errors, f"Unexpected thread errors: {errors}"
    assert len(events) == 2
    assert peak_active == 1, f"Expected serialized GeM host access (peak=1), got peak={peak_active}"

    events.sort(key=lambda item: item[1])
    first_end = events[0][2]
    second_start = events[1][1]
    assert second_start - first_end >= interval * 0.8, (
        f"Expected >= {interval}s pacing gap between turns, got {second_start - first_end:.4f}s"
    )


def test_gem_host_gate_does_not_block_non_gem_hosts_and_coordinates_gem_status(monkeypatch):
    gem.configure_gem_host_gate(max_concurrency=1, min_interval=0.0)
    entered_gem = threading.Event()
    release_gem = threading.Event()
    non_gem_finished = threading.Event()

    def hold_gem_slot():
        with gem.host_request_slot("bidplus.gem.gov.in"):
            entered_gem.set()
            release_gem.wait(timeout=3)

    def run_non_gem():
        with gem.host_request_slot("aiimsbilaspur.edu.in"):
            non_gem_finished.set()

    holder = threading.Thread(target=hold_gem_slot)
    holder.start()
    assert entered_gem.wait(timeout=2)

    other = threading.Thread(target=run_non_gem)
    other.start()
    assert non_gem_finished.wait(timeout=1), "Non-GeM hosts must never be blocked by bidplus.gem.gov.in slot"
    other.join(timeout=1)

    release_gem.set()
    holder.join(timeout=2)

    # Also verify auto_verify_sources.fetch_listing('gem_status', ...) runs re-entrantly without deadlock.
    from critical_app.adapters import gem_corrigenda

    token = "e" * 32
    monkeypatch.setattr(avs, "check_robots", lambda *a, **kw: None)
    monkeypatch.setattr(gem_corrigenda, "check_robots", lambda *a, **kw: None)
    monkeypatch.setattr(
        gem,
        "anonymous_form",
        lambda url: (object(), {"User-Agent": gem.USER_AGENT, "Accept-Encoding": "gzip, deflate"}, _listing_html(token).decode()),
    )
    bid_ref = "GEM/2026/B/9876543"
    monkeypatch.setattr(
        gem,
        "request_body",
        lambda op, req, allowed: (
            json.dumps({"status": 1, "code": 200, "response": {"corrigendum": False, "representation": False}}).encode()
            if "public-bid-other-details" in req.full_url
            else results([row(b_bid_number=[bid_ref])]).encode()
        ),
    )
    notices, digest = avs.fetch_listing("gem_status", gem.LISTING, bid_ref)
    assert len(notices) == 1 and notices[0]["reference"] == bid_ref and len(digest) == 64


# =============================================================================
# 5. HSCC Plain-HTTP Document Opt-In, Strict Host/Redirect Pinning & %PDF- Validation
# =============================================================================


def test_hscc_plain_http_opt_in_config_and_automatic_sources():
    assert avs.PLAIN_HTTP_DOCUMENT_ALLOWLIST == {
        "hscc": frozenset({"hsccltd.co.in", "www.hsccltd.co.in"}),
    }
    assert HSCCAdapter.auto_documents is True
    assert "hscc" in ADAPTERS
    assert "hscc" in avs.automatic_sources()
    assert "hscc" in avs.AUTOMATIC_SOURCES


def test_hscc_plain_http_document_retrieval_allows_valid_pdf_and_pins_redirects(monkeypatch):
    pdf_bytes = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\n"
    hscc_url = "http://hsccltd.co.in/images/tender/Vol01_Section01_NIT_13-11-2026.pdf"
    www_hscc_url = "http://www.hsccltd.co.in/images/tender/Ventilator_NIT.pdf"

    assert avs.document_route(hscc_url) == (hscc_url, "pdf")
    assert avs.document_route(hscc_url, source_key="hscc") == (hscc_url, "pdf")
    assert avs.document_route(www_hscc_url) == ("http://hsccltd.co.in/images/tender/Ventilator_NIT.pdf", "pdf")

    robots_calls: list[tuple[str, str, dict]] = []
    get_calls: list[tuple[str, dict]] = []

    monkeypatch.setattr(avs, "check_robots", lambda u, r, **kw: robots_calls.append((u, r, kw)))
    monkeypatch.setattr(avs, "public_get", lambda u, **kw: (get_calls.append((u, kw)), pdf_bytes)[1])

    body, kind = avs.retrieve_document(hscc_url, source_key="hscc")
    assert (body, kind) == (pdf_bytes, "pdf")
    assert robots_calls == [
        (
            hscc_url,
            "http://hsccltd.co.in/robots.txt",
            {"allowed_redirect_hosts": frozenset({"hsccltd.co.in", "www.hsccltd.co.in"})},
        ),
    ]
    assert len(get_calls) == 1
    assert get_calls[0][0] == hscc_url
    assert get_calls[0][1]["allowed_redirect_hosts"] == frozenset({"hsccltd.co.in", "www.hsccltd.co.in"})


def test_plain_http_strictly_rejects_non_allowlisted_hosts_and_non_hscc_sources():
    hscc_url = "http://hsccltd.co.in/images/tender/Ventilator_NIT.pdf"

    # Non-HSCC source_key MUST be rejected even for an HSCC URL.
    assert avs.document_route(hscc_url, source_key="gem") is None
    assert avs.document_route(hscc_url, source_key="becil") is None
    with pytest.raises(FetchError) as wrong_src:
        avs.retrieve_document(hscc_url, source_key="gem")
    assert wrong_src.value.error_code == "UNSUPPORTED_ROUTE"

    # Non-allowlisted hosts over plain HTTP MUST always be rejected.
    rejected_urls = (
        "http://evil.example/images/tender/Ventilator_NIT.pdf",
        "http://hsccltd.co.in.evil.example/images/tender/Ventilator_NIT.pdf",
        "http://sub.hsccltd.co.in/images/tender/Ventilator_NIT.pdf",
        "http://bidplus.gem.gov.in/showbidDocument/10213965",
        "http://aiimsbilaspur.edu.in/sites/default/files/nit.pdf",
        "http://www.becil.com/sites/default/files/2026-12/nit.pdf",
        "http://hsccltd.co.in/other/secret.pdf",
        "http://hsccltd.co.in/images/tender/../secret.pdf",
        "http://hsccltd.co.in/images/tender/nit.pdf?download=1",
    )
    for bad_url in rejected_urls:
        assert avs.document_route(bad_url) is None, f"Expected rejection for {bad_url}"
        with pytest.raises(FetchError) as err:
            avs.retrieve_document(bad_url)
        assert err.value.error_code == "UNSUPPORTED_ROUTE"


def test_hscc_pdf_download_rejects_non_pdf_html_and_corrupt_payloads(monkeypatch):
    hscc_url = "http://hsccltd.co.in/images/tender/Ventilator_NIT.pdf"
    monkeypatch.setattr(avs, "check_robots", lambda *a, **kw: None)

    # 1. HTML error page without %PDF- magic bytes -> UNEXPECTED_RESPONSE
    monkeypatch.setattr(avs, "public_get", lambda *a, **kw: b"<html><body>404 Not Found</body></html>")
    with pytest.raises(FetchError) as html_err:
        avs.retrieve_document(hscc_url)
    assert html_err.value.error_code == "UNEXPECTED_RESPONSE"

    # 2. Corrupt binary / text payload without %PDF- magic bytes -> UNEXPECTED_RESPONSE
    monkeypatch.setattr(avs, "public_get", lambda *a, **kw: b"NOT_A_VALID_PDF_PAYLOAD_12345")
    with pytest.raises(FetchError) as magic_err:
        avs.retrieve_document(hscc_url)
    assert magic_err.value.error_code == "UNEXPECTED_RESPONSE"

    # 3. Redirect escape to arbitrary host is strictly blocked by pinned allowed_redirect_hosts.
    with pytest.raises(FetchError) as redir_err:
        public_http.validate_redirect_target(
            hscc_url,
            "http://evil.example/malware.pdf",
            status=302,
            allowed_hosts=avs.PLAIN_HTTP_DOCUMENT_ALLOWLIST["hscc"],
        )
    assert redir_err.value.error_code == "REDIRECT_DISALLOWED"


def test_strict_tls_preserved_across_modified_modules():
    root = Path(__file__).resolve().parents[1] / "critical_app"
    files = (
        root / "adapters" / "gem.py",
        root / "auto_verify_sources.py",
        root / "scans_worker.py",
        root / "adapters" / "national_and_regional_new.py",
    )
    forbidden = (
        r"\bCERT_NONE\b",
        r"check_hostname\s*=\s*False",
        r"ignore_https_errors\s*=\s*True",
        r"verify\s*=\s*False",
        r"_create_unverified_context",
    )
    for path in files:
        content = path.read_text("utf-8")
        for pattern in forbidden:
            assert not re.search(pattern, content), f"Forbidden TLS-weakening pattern {pattern} in {path}"
