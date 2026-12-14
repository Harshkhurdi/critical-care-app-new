"""Deterministic unit tests for NIC GePNIC 2X recovery, session bootstrap, Playwright fallback, and GeM-CPPP SPA."""

from __future__ import annotations

from datetime import datetime
from http.cookiejar import Cookie
from pathlib import Path
import json
import pytest

from critical_app.adapters import ADAPTERS, nic_organisations, nic_portal
from critical_app.adapters.browser_fetch import BrowserFetchResult
from critical_app.adapters.types import FetchError, PageSpec
from tests.test_nic_organisation_listings import HREF, index as nic_index, notice as nic_notice

FIXTURES = Path(__file__).parent / "fixtures"

GEPNIC2X_LOGIN_SHELL = (
    '<script>var warName = "nggepnic_home_service/";</script>'
    '<form method="post" action="/nicgep/app" id="WebRightMenuLogin">'
    '<input type="text" name="UserName"><input type="password" name="Password">'
    "</form>"
)
SESSION_EXPIRED_HTML = (
    "<html><body><p>Your session in the client area has expired. Click here to Re-Login</p></body></html>"
)
LEGACY_HOME_HTML = (
    '<html><body>'
    '<table id="activeTenders">'
    '<tr><td><a href="/nicgep/app?sp=1">1. Supply of ICU Ventilator</a></td><td>REF-01</td>'
    '<td>22-Dec-2026 05:00 PM</td><td>23-Dec-2026 11:00 AM</td></tr>'
    '</table>'
    '<table id="activeCorrigendums">'
    '<tr><td><a href="/nicgep/app?sp=2">1. Date Extended</a></td><td>REF-01</td>'
    '<td>24-Dec-2026 05:00 PM</td><td>25-Dec-2026 11:00 AM</td></tr>'
    '</table>'
    '</body></html>'
)
GEPNIC2X_HOME_JSON = {
    "latestTenders": {
        "latestTendersList": [
            {
                "tenderTitle": "1. Procurement of Biphasic Defibrillator for ICU",
                "referenceNo": "HP/MED/2026/001",
                "id": "tok1",
                "closingDate": "22-Dec-2026 05:00 PM",
                "BidOpeningDate": "23-Dec-2026 11:00 AM",
            }
        ]
    },
    "latestCorregendum": {
        "latestCorregendumList": [
            {
                "corrigendumTitle": "Corrigendum Date Extended",
                "referenceNo": "HP/MED/2026/001",
                "id": "tok2",
                "closingDate": "24-Dec-2026 05:00 PM",
                "BidOpeningDate": "25-Dec-2026 11:00 AM",
            }
        ]
    },
}


def _add_session_cookie(jar, domain: str) -> None:
    jar.set_cookie(
        Cookie(
            version=0,
            name="JSESSIONID",
            value="IN_MEMORY_SESSION_TOKEN",
            port=None,
            port_specified=False,
            domain=domain,
            domain_specified=True,
            domain_initial_dot=False,
            path="/",
            path_specified=True,
            secure=True,
            expires=None,
            discard=True,
            comment=None,
            comment_url=None,
            rest={},
            rfc2109=False,
        )
    )


def _closing_table_html(day: str) -> str:
    d_label = datetime.strptime(day, "%Y-%m-%d").strftime("%d-%b-%Y")
    return (
        '<table id="table">'
        "<tr><td>S.No</td><td>e-Published Date</td><td>Bid Submission Closing Date</td>"
        "<td>Tender Opening Date</td><td>Title and Ref.No./Tender ID</td><td>Organisation Chain</td></tr>"
        f"<tr><td>1.</td><td>{d_label} 09:00 AM</td><td>{d_label} 05:00 PM</td>"
        f"<td>{d_label} 06:00 PM</td>"
        '<td><a href="/nicgep/app?sp=1">[Supply of Syringe Pump] [REF-99] [2026_HP_112233_1]</a></td>'
        "<td>Department of Health and Family Welfare</td></tr>"
        "</table>"
    )


@pytest.mark.parametrize(
    "source_key",
    ["cppp", "chandigarh-etenders", "haryana-etenders", "hp-etenders", "jk-etenders"],
)
def test_migrated_gepnic2x_portals_recover_latest_home_and_classify_secondary_as_captcha(
    monkeypatch, source_key
):
    adapter = ADAPTERS[source_key]
    home = adapter.plan()[0]
    day = datetime.now(nic_portal.IST).date().isoformat()
    closing = nic_portal.closing_page(source_key, day, 1)
    org_page = adapter.plan_deep()[0]

    monkeypatch.setattr(nic_portal, "check_robots", lambda *a, **kw: None)
    monkeypatch.setattr(nic_organisations, "check_robots", lambda *a, **kw: None)

    def fake_get(url, **kw):
        if url.endswith("/getToken"):
            return b"Server is up"
        if url == nic_portal.PORTALS[source_key]:
            return GEPNIC2X_LOGIN_SHELL.encode()
        return SESSION_EXPIRED_HTML.encode()

    monkeypatch.setattr(nic_portal, "public_get", fake_get)
    monkeypatch.setattr(nic_organisations, "public_get", fake_get)
    monkeypatch.setattr(
        nic_portal,
        "gepnic2x_post_json",
        lambda *a, **kw: json.dumps(GEPNIC2X_HOME_JSON).encode(),
    )

    # 1. latest-home recovers cleanly via GePNIC 2X JSON API
    fetched = adapter.fetch(home)
    assert len(fetched.data) == 2
    assert fetched.data[0]["categories"] == ["DEFIBRILLATORS"]
    assert "GePNIC 2X" in (fetched.scope_limit or "")

    # 2. closing-today detects GePNIC 2X shell on root -> CAPTCHA_REQUIRED (never AUTH_REQUIRED / ACCESS_DENIED)
    with pytest.raises(FetchError) as closing_err:
        adapter.fetch(closing)
    assert closing_err.value.error_code == "CAPTCHA_REQUIRED"

    # 3. organisation:* detects GePNIC 2X shell on root -> CAPTCHA_REQUIRED
    with pytest.raises(FetchError) as org_err:
        adapter.fetch(org_page)
    assert org_err.value.error_code == "CAPTCHA_REQUIRED"


def test_legacy_nic_session_bootstrap_retries_closing_and_organisation_in_memory(monkeypatch):
    adapter = ADAPTERS["hp-etenders"]
    day = datetime.now(nic_portal.IST).date().isoformat()
    closing = nic_portal.closing_page("hp-etenders", day, 1)
    org_page = adapter.plan_deep()[0]
    portal_url = nic_portal.PORTALS["hp-etenders"]
    valid_closing = _closing_table_html(day)

    monkeypatch.setattr(nic_portal, "check_robots", lambda *a, **kw: None)
    monkeypatch.setattr(nic_organisations, "check_robots", lambda *a, **kw: None)

    # Closing: first hit without cookie gets session-expired; root bootstrap sets in-memory JSESSIONID; retry succeeds!
    def fake_closing_get(url, **kw):
        opener = kw.get("opener")
        jar = None
        if opener is not None:
            for handler in getattr(opener, "handlers", ()):
                if hasattr(handler, "cookiejar"):
                    jar = handler.cookiejar
                    break
        if url == portal_url:
            assert jar is not None
            _add_session_cookie(jar, "hptenders.gov.in")
            return LEGACY_HOME_HTML.encode()
        if jar is not None and len(jar) > 0:
            return valid_closing.encode()
        return SESSION_EXPIRED_HTML.encode()

    monkeypatch.setattr(nic_portal, "public_get", fake_closing_get)
    fetched_closing = adapter.fetch(closing)
    assert len(fetched_closing.data) == 1
    assert fetched_closing.data[0]["categories"] == ["INFUSION_PUMPS"]

    # Organisation: first hit without cookie gets session-expired; root bootstrap sets cookie; retry succeeds!
    org_name = dict(nic_organisations.ORGANISATIONS["hp-etenders"])["medical-education"]
    chain = f"{org_name}||Procurement Cell"

    def fake_org_get(url, **kw):
        opener = kw.get("opener")
        jar = None
        if opener is not None:
            for handler in getattr(opener, "handlers", ()):
                if hasattr(handler, "cookiejar"):
                    jar = handler.cookiejar
                    break
        if url == portal_url:
            assert jar is not None
            _add_session_cookie(jar, "hptenders.gov.in")
            return LEGACY_HOME_HTML.encode()
        if jar is not None and len(jar) > 0:
            if url == org_page.url:
                return nic_index(href=HREF, count=1, organisation=org_name).encode()
            return nic_notice(title="Procurement of ICU Ventilators", org=chain).encode()
        return SESSION_EXPIRED_HTML.encode()

    monkeypatch.setattr(nic_organisations, "public_get", fake_org_get)
    fetched_org = adapter.fetch(org_page)
    assert fetched_org.reported_results == 1
    assert len(fetched_org.data) == 1
    assert fetched_org.data[0]["categories"] == ["VENTILATORS"]


def test_nic_403_access_denied_falls_back_to_playwright_chromium(monkeypatch):
    adapter = ADAPTERS["chandigarh-etenders"]
    home = adapter.plan()[0]
    day = datetime.now(nic_portal.IST).date().isoformat()
    closing = nic_portal.closing_page("chandigarh-etenders", day, 1)

    monkeypatch.setattr(nic_portal, "check_robots", lambda *a, **kw: None)
    monkeypatch.setattr(
        nic_portal,
        "public_get",
        lambda *a, **kw: (_ for _ in ()).throw(FetchError("ACCESS_DENIED", "HTTP 403 WAF", http_status=403)),
    )

    browser_calls = []

    def fake_browser(portal_url, target_url, robots_url, **kw):
        browser_calls.append((portal_url, target_url))
        html = LEGACY_HOME_HTML if target_url == portal_url else _closing_table_html(day)
        return BrowserFetchResult(
            url=target_url,
            final_url=target_url,
            status=200,
            html=html,
            byte_length=len(html),
            content_fingerprint="fp123",
        )

    monkeypatch.setattr(nic_portal, "_fetch_nic_html_via_browser", fake_browser)

    res_home = adapter.fetch(home)
    assert len(res_home.data) == 2
    assert res_home.data[0]["categories"] == ["VENTILATORS"]

    res_closing = adapter.fetch(closing)
    assert len(res_closing.data) == 1
    assert res_closing.data[0]["categories"] == ["INFUSION_PUMPS"]
    assert len(browser_calls) == 2
    assert browser_calls[1][0] == nic_portal.PORTALS["chandigarh-etenders"]
    assert browser_calls[1][1] == closing.url


def test_cppp_epublish_falls_back_to_gepnic2x_and_cppp_spa_closing_today(monkeypatch):
    adapter = ADAPTERS["cppp-epublish"]
    home = adapter.plan()[0]
    day = datetime.now(nic_portal.IST).date().isoformat()
    closing = nic_portal.closing_page("cppp-epublish", day, 1)
    spa_html = (FIXTURES / "fix_cppp_spa_closing.html").read_text(encoding="utf-8")

    monkeypatch.setattr(nic_portal, "check_robots", lambda *a, **kw: None)

    def fake_get(url, **kw):
        if "/epublish/app" in url:
            raise FetchError("HTTP_ERROR", "HTTP 500 Internal Server Error", http_status=500)
        if url.endswith("/getToken"):
            return b"Server is up"
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(nic_portal, "public_get", fake_get)
    monkeypatch.setattr(
        nic_portal,
        "gepnic2x_post_json",
        lambda *a, **kw: json.dumps(GEPNIC2X_HOME_JSON).encode(),
    )
    monkeypatch.setattr(
        nic_portal,
        "fetch_rendered_page",
        lambda url, **kw: BrowserFetchResult(
            url=url,
            final_url=url,
            status=200,
            html=spa_html,
            byte_length=len(spa_html),
            content_fingerprint="spa_fp",
        ),
    )

    home_res = adapter.fetch(home)
    assert len(home_res.data) == 2
    assert "GePNIC 2X" in (home_res.scope_limit or "")

    closing_res = adapter.fetch(closing)
    assert len(closing_res.data) == 2
    assert set(closing_res.data[0]["categories"]) == {"VENTILATORS", "PATIENT_MONITORS"}
    assert closing_res.data[0]["reference"] == "2026_AIIMS_88001_1"
    assert closing_res.data[0]["listed_closing"] == "2026-12-14T21:00:00+05:30"
    assert closing_res.data[0]["listed_organisation"] == "All India Institute of Medical Sciences Rishikesh"
    assert closing_res.data[1]["categories"] == []
