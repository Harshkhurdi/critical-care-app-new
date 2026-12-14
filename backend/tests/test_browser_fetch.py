"""Unit tests for headless Playwright browser_fetch helper."""

from __future__ import annotations

import builtins
from types import SimpleNamespace
import pytest

from critical_app.adapters import browser_fetch
from critical_app.adapters.types import FetchError


def test_playwright_browsers_dir_prefers_env_then_runtime(monkeypatch, tmp_path):
    custom = tmp_path / "pw-custom"
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(custom))
    assert browser_fetch.playwright_browsers_dir() == custom

    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH")
    runtime = tmp_path / "rt"
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(runtime))
    assert browser_fetch.playwright_browsers_dir() == runtime / "playwright"


def test_chromium_availability_checks_headed_vs_headless_shell(monkeypatch, tmp_path):
    pw_dir = tmp_path / "playwright"
    shell_dir = pw_dir / "chromium_headless_shell-1255" / "chrome-headless-shell-mac-arm64"
    shell_dir.mkdir(parents=True)
    (shell_dir / "chrome-headless-shell").write_bytes(b"fake")

    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(pw_dir))

    # Headless is satisfied by headless_shell, headed requires full chromium-*
    ok_headless, reason_headless = browser_fetch.chromium_availability(headed=False)
    ok_headed, reason_headed = browser_fetch.chromium_availability(headed=True)
    assert ok_headless is True
    assert reason_headless is None
    assert ok_headed is False
    assert reason_headed and "headed Chromium" in reason_headed

    # Adding full chromium-* satisfies both
    full_dir = pw_dir / "chromium-1255" / "chrome-mac"
    full_dir.mkdir(parents=True)
    (full_dir / "Chromium").write_bytes(b"fake")
    assert browser_fetch.chromium_availability(headed=True) == (True, None)


def test_chromium_availability_missing_playwright_package(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("playwright"):
            raise ImportError("no playwright")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    ok, reason = browser_fetch.chromium_availability(headed=True)
    assert ok is False
    assert reason and "playwright" in reason.lower()


def test_fetch_rendered_page_honours_robots_before_browser(monkeypatch):
    called_robots = []

    def fake_robots(url, robots_url):
        called_robots.append((url, robots_url))
        raise FetchError("ROBOTS_DISALLOWED", "Disallowed by robots.txt")

    monkeypatch.setattr(browser_fetch, "check_robots", fake_robots)
    monkeypatch.setattr(
        browser_fetch,
        "chromium_availability",
        lambda **_: (_ for _ in ()).throw(AssertionError("should not check chromium when robots disallows")),
    )
    with pytest.raises(FetchError) as exc:
        browser_fetch.fetch_rendered_page("https://example.gov.in/tenders")
    assert exc.value.error_code == "ROBOTS_DISALLOWED"
    assert called_robots == [("https://example.gov.in/tenders", "https://example.gov.in/robots.txt")]


def test_fetch_rendered_page_degrades_when_browser_unavailable(monkeypatch):
    monkeypatch.setattr(browser_fetch, "check_robots", lambda *_: None)
    monkeypatch.setattr(browser_fetch, "chromium_availability", lambda **_: (False, "missing binary"))
    with pytest.raises(FetchError) as exc:
        browser_fetch.fetch_rendered_page("https://example.gov.in/tenders")
    assert exc.value.error_code == "BROWSER_UNAVAILABLE"


def test_fetch_rendered_page_policy_routes_frames_and_errors(monkeypatch):
    import playwright.sync_api as pw_sync

    monkeypatch.setattr(browser_fetch, "check_robots", lambda *_: None)
    monkeypatch.setattr(browser_fetch, "chromium_availability", lambda **_: (True, None))

    captured = {}

    class FakeFrame:
        def __init__(self, url, html):
            self.url = url
            self._html = html

        def content(self):
            return self._html

    class FakePage:
        def __init__(self, html, status=200):
            self.url = "https://example.gov.in/tenders"
            self._html = html
            self._status = status
            self.main_frame = FakeFrame(self.url, html)
            self.frames = [self.main_frame, FakeFrame("https://example.gov.in/inner", "<div>Inner Notice</div>")]
            self.route_handler = None

        def route(self, pattern, handler):
            self.route_handler = handler

        def goto(self, url, wait_until=None, timeout=None):
            captured["goto"] = (url, wait_until, timeout)
            return SimpleNamespace(status=self._status)

        def wait_for_load_state(self, state, timeout=None):
            captured["load_state"] = state

        def wait_for_selector(self, selector, timeout=None):
            captured["selector"] = selector

        def wait_for_timeout(self, ms):
            captured["wait_ms"] = ms

        def content(self):
            return self._html

    def install_fake_pw(html, status=200):
        fake_page = FakePage(html, status=status)

        class FakeContext:
            def set_default_timeout(self, ms):
                captured["default_timeout"] = ms

            def set_default_navigation_timeout(self, ms):
                captured["nav_timeout"] = ms

            def new_page(self):
                return fake_page

        class FakeBrowser:
            def new_context(self, **kwargs):
                captured["context_kwargs"] = kwargs
                return FakeContext()

            def close(self):
                captured["closed"] = True

        class FakePW:
            def __enter__(self):
                return SimpleNamespace(chromium=SimpleNamespace(launch=lambda **kw: (captured.update(launch=kw) or FakeBrowser())))

            def __exit__(self, *args):
                return False

        monkeypatch.setattr(pw_sync, "sync_playwright", lambda: FakePW())
        return fake_page

    # 1. Happy path with frames, self-identifying UA, strict TLS, route blocking, on_page hook
    fake_page = install_fake_pw("<html><body><h1>Tenders</h1></body></html>", status=200)
    hook_ran = []
    res = browser_fetch.fetch_rendered_page(
        "https://example.gov.in/tenders",
        include_frames=True,
        wait_selector="h1",
        on_page=lambda p: hook_ran.append(p.url),
    )
    assert res.status == 200
    assert "Tenders" in res.html
    assert len(res.frames_html) == 1
    assert res.frames_html[0][0] == "https://example.gov.in/inner"
    assert hook_ran == ["https://example.gov.in/tenders"]
    assert captured["launch"]["headless"] is True
    assert captured["context_kwargs"]["ignore_https_errors"] is False
    assert "CriticalCareTenderIntelligence" in captured["context_kwargs"]["user_agent"]
    assert "Chrome/" not in captured["context_kwargs"]["user_agent"]
    assert captured["closed"] is True

    # Verify route handler blocks image/media/font and continues document/script/xhr
    actions = []
    for rtype in ("image", "media", "font", "document", "xhr", "script"):
        fake_route = SimpleNamespace(
            request=SimpleNamespace(resource_type=rtype),
            abort=lambda r=rtype: actions.append(("abort", r)),
            continue_=lambda r=rtype: actions.append(("continue", r)),
        )
        fake_page.route_handler(fake_route)
    assert ("abort", "image") in actions
    assert ("abort", "media") in actions
    assert ("abort", "font") in actions
    assert ("continue", "document") in actions
    assert ("continue", "xhr") in actions
    assert ("continue", "script") in actions

    # 2. CAPTCHA HTML raises CAPTCHA_REQUIRED
    install_fake_pw('<html><body><input name="captchaText" placeholder="Enter Captcha"></body></html>', status=200)
    with pytest.raises(FetchError) as exc:
        browser_fetch.fetch_rendered_page("https://example.gov.in/tenders")
    assert exc.value.error_code == "CAPTCHA_REQUIRED"

    # 3. HTTP 403 without CAPTCHA raises ACCESS_DENIED
    install_fake_pw("<html><body>Forbidden</body></html>", status=403)
    with pytest.raises(FetchError) as exc:
        browser_fetch.fetch_rendered_page("https://example.gov.in/tenders")
    assert exc.value.error_code == "ACCESS_DENIED"
    assert exc.value.http_status == 403

    # 4. HTTP 429 raises RATE_LIMITED
    install_fake_pw("<html><body>Slow down</body></html>", status=429)
    with pytest.raises(FetchError) as exc:
        browser_fetch.fetch_rendered_page("https://example.gov.in/tenders")
    assert exc.value.error_code == "RATE_LIMITED"


def test_fetch_rendered_page_chromium_default_ua_and_in_browser_robots(monkeypatch):
    import playwright.sync_api as pw_sync
    from critical_app.adapters import public_http

    public_http.reset_rate_limiter()
    monkeypatch.setattr(browser_fetch, "chromium_availability", lambda **_: (True, None))
    monkeypatch.setattr(
        browser_fetch,
        "check_robots",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("check_robots_in_browser should not call urllib check_robots")),
    )

    def make_pw(robots_resp, page_resp=None, *, page_html="<html><body><h1>Active Tenders</h1></body></html>"):
        captured = {"goto": [], "context_kwargs": None}

        class FakeResp:
            def __init__(self, url, status, body, headers=None):
                self.url = url
                self.status = status
                self._body = body if isinstance(body, bytes) else body.encode("utf-8")
                self.headers = headers or {}

            def body(self):
                return self._body

            def text(self):
                return self._body.decode("utf-8", errors="replace")

        class FakePage:
            def __init__(self):
                self.url = ""
                self.main_frame = SimpleNamespace(url="", content=lambda: page_html)
                self.frames = [self.main_frame]

            def route(self, pattern, handler):
                pass

            def goto(self, url, wait_until=None, timeout=None):
                captured["goto"].append(url)
                self.url = url
                if url.endswith("/robots.txt"):
                    return FakeResp(url, *robots_resp)
                if page_resp is not None:
                    return FakeResp(url, *page_resp)
                return FakeResp(url, 200, page_html, {"content-type": "text/html"})

            def wait_for_load_state(self, state, timeout=None):
                pass

            def wait_for_timeout(self, ms):
                pass

            def content(self):
                return page_html

        class FakeContext:
            def set_default_timeout(self, ms):
                pass

            def set_default_navigation_timeout(self, ms):
                pass

            def new_page(self):
                return FakePage()

        class FakeBrowser:
            def new_context(self, **kwargs):
                captured["context_kwargs"] = kwargs
                return FakeContext()

            def close(self):
                captured["closed"] = True

        class FakePW:
            def __enter__(self):
                return SimpleNamespace(chromium=SimpleNamespace(launch=lambda **kw: FakeBrowser()))

            def __exit__(self, *args):
                return False

        monkeypatch.setattr(pw_sync, "sync_playwright", lambda: FakePW())
        return captured

    # 1. use_chromium_default_ua=True omits user_agent override and sets desktop viewport & strict TLS;
    #    RFC 9309 soft-404 HTML /robots.txt allows target navigation.
    cap = make_pw((200, "<html><title>404 Not Found</title><body>Not found</body></html>", {"content-type": "text/html"}))
    res = browser_fetch.fetch_rendered_page(
        "https://portal.gov.in/tenders",
        use_chromium_default_ua=True,
        check_robots_in_browser=True,
    )
    assert res.status == 200
    assert "Active Tenders" in res.html
    assert "user_agent" not in cap["context_kwargs"]
    assert cap["context_kwargs"]["ignore_https_errors"] is False
    assert cap["context_kwargs"]["viewport"] == {"width": 1366, "height": 768}
    assert cap["goto"] == ["https://portal.gov.in/robots.txt", "https://portal.gov.in/tenders"]

    # 2. Real text/plain Disallow: / strictly blocks target navigation inside browser context.
    cap_dis = make_pw((200, "User-agent: *\nDisallow: /\n", {"content-type": "text/plain"}))
    with pytest.raises(FetchError) as err:
        browser_fetch.fetch_rendered_page(
            "https://www.ireps.gov.in/tenders",
            use_chromium_default_ua=True,
            check_robots_in_browser=True,
        )
    assert err.value.error_code == "ROBOTS_DISALLOWED"
    assert cap_dis["goto"] == ["https://www.ireps.gov.in/robots.txt"]

    # 3. F5 BIG-IP WAF block HTML on /robots.txt (even HTTP 200) raises ACCESS_DENIED.
    cap_waf = make_pw(
        (
            200,
            "<html><head><title>Request Rejected</title></head><body>The requested URL was rejected. "
            "Your support ID is: 123456</body></html>",
            {"content-type": "text/html"},
        )
    )
    with pytest.raises(FetchError) as err_waf:
        browser_fetch.fetch_rendered_page(
            "https://tmc.gov.in/tenders",
            use_chromium_default_ua=True,
            check_robots_in_browser=True,
        )
    assert err_waf.value.error_code == "ACCESS_DENIED"
    assert cap_waf["goto"] == ["https://tmc.gov.in/robots.txt"]

    # 4. HTTP 403 on /robots.txt inside Chromium raises ACCESS_DENIED.
    make_pw((403, "<html><title>403 Forbidden</title></html>", {"content-type": "text/html"}))
    with pytest.raises(FetchError) as err_403:
        browser_fetch.fetch_rendered_page(
            "https://gmch.gov.in/tenders",
            use_chromium_default_ua=True,
            check_robots_in_browser=True,
        )
    assert err_403.value.error_code == "ACCESS_DENIED"
    assert err_403.value.http_status == 403

    # 5. WAF block HTML returned on target page (HTTP 200) raises ACCESS_DENIED.
    make_pw(
        (404, "Not found", {"content-type": "text/html"}),
        page_html="<html><head><title>Request Rejected</title></head><body>The requested URL was rejected.</body></html>",
    )
    with pytest.raises(FetchError) as err_page_waf:
        browser_fetch.fetch_rendered_page(
            "https://portal.gov.in/tenders",
            use_chromium_default_ua=True,
            check_robots_in_browser=True,
        )
    assert err_page_waf.value.error_code == "ACCESS_DENIED"


def test_fetch_binary_via_browser_direct_request_download_event_and_guards(monkeypatch, tmp_path):
    import playwright.sync_api as pw_sync
    from critical_app.adapters import public_http

    public_http.reset_rate_limiter()
    monkeypatch.setattr(browser_fetch, "chromium_availability", lambda **_: (True, None))

    pdf_bytes = b"%PDF-1.4\n%browser downloaded ventilator tender\n%%EOF\n"

    def install_binary_pw(*, robots_resp, api_resp=None, download_bytes=None, nav_resp=None):
        captured = {"context_kwargs": None, "goto": [], "api_get": []}

        class FakeResp:
            def __init__(self, url, status, body, headers=None):
                self.url = url
                self.status = status
                self._body = body if isinstance(body, bytes) else body.encode("utf-8")
                self.headers = headers or {}

            def body(self):
                return self._body

            def text(self):
                return self._body.decode("utf-8", errors="replace")

        class FakeDownload:
            def __init__(self, url, payload, filename="tender.pdf"):
                self.url = url
                self._payload = payload
                self.suggested_filename = filename

            def save_as(self, path):
                with open(path, "wb") as f:
                    f.write(self._payload)

        class FakePage:
            def __init__(self):
                self.url = ""
                self._listeners = {}

            def route(self, pattern, handler):
                pass

            def unroute(self, pattern, handler):
                pass

            def on(self, event, cb):
                self._listeners.setdefault(event, []).append(cb)

            def goto(self, url, **kwargs):
                captured["goto"].append((url, kwargs))
                self.url = url
                if url.endswith("/robots.txt"):
                    return FakeResp(url, *robots_resp)
                if download_bytes is not None and url.endswith(".pdf"):
                    dl = FakeDownload(url, download_bytes)
                    for cb in self._listeners.get("download", ()):
                        cb(dl)
                    raise RuntimeError("Page.goto: Download is starting")
                if nav_resp is not None and url.endswith(".pdf"):
                    return FakeResp(*nav_resp)
                return FakeResp(url, 200, b"<html><body>Referer Listing</body></html>", {"content-type": "text/html"})

            def content(self):
                return "<html></html>"

        class FakeAPIRequest:
            def get(self, url, **kwargs):
                captured["api_get"].append((url, kwargs))
                return FakeResp(*api_resp)

        class FakeContext:
            def __init__(self):
                self.request = FakeAPIRequest() if api_resp is not None else None

            def set_default_timeout(self, ms):
                pass

            def set_default_navigation_timeout(self, ms):
                pass

            def new_page(self):
                return FakePage()

        class FakeBrowser:
            def new_context(self, **kwargs):
                captured["context_kwargs"] = kwargs
                return FakeContext()

            def close(self):
                captured["closed"] = True

        class FakePW:
            def __enter__(self):
                return SimpleNamespace(chromium=SimpleNamespace(launch=lambda **kw: FakeBrowser()))

            def __exit__(self, *args):
                return False

        monkeypatch.setattr(pw_sync, "sync_playwright", lambda: FakePW())
        return captured

    # 1. Direct context.request.get with referer session warmup returns (bytes, content_type, final_url).
    cap = install_binary_pw(
        robots_resp=(200, "User-agent: *\nAllow: /\n", {"content-type": "text/plain"}),
        api_resp=(
            "https://portal.gov.in/files/ventilator.pdf",
            200,
            pdf_bytes,
            {"content-type": "application/pdf; charset=binary"},
        ),
    )
    body, ct, final_url = browser_fetch.fetch_binary_via_browser(
        "https://portal.gov.in/files/ventilator.pdf",
        referer="https://portal.gov.in/tenders",
        allowed_hosts=("portal.gov.in", "www.portal.gov.in"),
        limit=1024,
        use_chromium_default_ua=True,
    )
    assert body == pdf_bytes
    assert ct == "application/pdf"
    assert final_url == "https://portal.gov.in/files/ventilator.pdf"
    assert cap["context_kwargs"]["ignore_https_errors"] is False
    assert cap["context_kwargs"]["accept_downloads"] is True
    assert "user_agent" not in cap["context_kwargs"]
    assert cap["goto"][0][0] == "https://portal.gov.in/robots.txt"
    assert cap["goto"][1][0] == "https://portal.gov.in/tenders"
    assert cap["api_get"][0][1]["headers"] == {"Referer": "https://portal.gov.in/tenders"}

    # 2. Fallback to Playwright download event when context.request.get receives HTTP 403.
    install_binary_pw(
        robots_resp=(404, "Not found", {"content-type": "text/html"}),
        api_resp=("https://portal.gov.in/files/icu.pdf", 403, b"Forbidden", {"content-type": "text/html"}),
        download_bytes=pdf_bytes,
    )
    dl_body, dl_ct, dl_url = browser_fetch.fetch_binary_via_browser(
        "https://portal.gov.in/files/icu.pdf",
        allowed_hosts=("portal.gov.in",),
        limit=1024,
    )
    assert dl_body == pdf_bytes
    assert dl_ct == "application/pdf"
    assert dl_url == "https://portal.gov.in/files/icu.pdf"

    # 3. Enforces byte limit strictly.
    install_binary_pw(
        robots_resp=(404, "Not found", {"content-type": "text/html"}),
        api_resp=("https://portal.gov.in/files/huge.pdf", 200, b"%PDF-1.4\n" + b"x" * 2000, {"content-type": "application/pdf"}),
    )
    with pytest.raises(FetchError) as size_err:
        browser_fetch.fetch_binary_via_browser("https://portal.gov.in/files/huge.pdf", limit=512)
    assert size_err.value.error_code == "RESPONSE_TOO_LARGE"

    # 4. Rejects redirects to non-allowlisted hosts and HTTPS-to-HTTP downgrades.
    install_binary_pw(
        robots_resp=(404, "Not found", {"content-type": "text/html"}),
        api_resp=("https://evil.example/files/steal.pdf", 200, pdf_bytes, {"content-type": "application/pdf"}),
    )
    with pytest.raises(FetchError) as host_err:
        browser_fetch.fetch_binary_via_browser("https://portal.gov.in/files/a.pdf", allowed_hosts=("portal.gov.in",))
    assert host_err.value.error_code == "REDIRECT_DISALLOWED"

    # 5. Rejects unexpected content type (e.g. text/html when only application/pdf is allowed).
    install_binary_pw(
        robots_resp=(404, "Not found", {"content-type": "text/html"}),
        api_resp=("https://portal.gov.in/files/a.pdf", 200, b"<html><body>Not a PDF</body></html>", {"content-type": "text/html"}),
    )
    with pytest.raises(FetchError) as ct_err:
        browser_fetch.fetch_binary_via_browser(
            "https://portal.gov.in/files/a.pdf",
            allowed_content_types=("application/pdf",),
        )
    assert ct_err.value.error_code == "UNEXPECTED_RESPONSE"
