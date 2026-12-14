"""Deterministic unit tests for AIMSS robots.txt RFC 9309 handling, AIIMS Rishikesh, and BPS GMC pagination."""

from __future__ import annotations

import logging
from pathlib import Path
import pytest

from critical_app.adapters import ADAPTERS, js_portals, listings, public_http, rishikesh
from critical_app.adapters.browser_fetch import BrowserFetchResult
from critical_app.adapters.types import FetchError, PageSpec

FIXTURES = Path(__file__).parent / "fixtures"


# ---------------------------------------------------------------------------
# 1. public_http.py RFC 9309 robots.txt handling (AIMSS + HTML meta + IREPS)
# ---------------------------------------------------------------------------


def test_robots_cloudflare_managed_prefix_with_benign_html_tail_enforces_rules(caplog):
    """AIMSS Chamiana live pattern: Cloudflare Managed robots.txt prepended before origin HTML soft-404."""
    aimss_robots = (
        "# BEGIN Cloudflare Managed content\n\n"
        "User-agent: *\n"
        "Content-Signal: search=yes,ai-train=no,use=reference\n"
        "Allow: /\n\n"
        "User-agent: GPTBot\n"
        "Disallow: /\n\n"
        "# END Cloudflare Managed Content\n\n"
        '<!DOCTYPE html>\n<html lang="en"><head><meta name="robots" content="index,follow">'
        "<title>AIMSS, Shimla</title></head><body><h1>Atal Institute</h1></body></html>\n"
    )
    with caplog.at_level(logging.INFO, logger=public_http.log.name):
        public_http.enforce_robots_text(
            "https://aimsschamiana.edu.in/tender.php",
            aimss_robots,
            robots_url="https://aimsschamiana.edu.in/robots.txt",
            content_type="text/plain; charset=utf-8",
            apply_pacing=False,
        )
    assert any("benign HTML tail" in rec.message for rec in caplog.records)

    # Leading Disallow rules in the plain-text prefix MUST STILL be strictly enforced!
    disallowed_prefix = (
        "# BEGIN Cloudflare Managed content\n"
        "User-agent: *\n"
        "Disallow: /tender.php\n"
        "# END Cloudflare Managed Content\n\n"
        "<!DOCTYPE html><html><head><title>Home</title></head><body>Hi</body></html>"
    )
    with pytest.raises(FetchError) as err:
        public_http.enforce_robots_text(
            "https://aimsschamiana.edu.in/tender.php",
            disallowed_prefix,
            robots_url="https://aimsschamiana.edu.in/robots.txt",
            content_type="text/plain",
            apply_pacing=False,
        )
    assert err.value.error_code == "ROBOTS_DISALLOWED"

    # Appended WAF/CAPTCHA block in HTML tail MUST STILL be rejected!
    waf_tail = (
        "User-agent: *\nAllow: /\n\n"
        "<!DOCTYPE html><html><head><title>Attention Required! | Cloudflare</title></head>"
        "<body>Cloudflare Ray ID: deadbeef</body></html>"
    )
    with pytest.raises(FetchError) as waf_err:
        public_http.enforce_robots_text(
            "https://aimsschamiana.edu.in/tender.php",
            waf_tail,
            robots_url="https://aimsschamiana.edu.in/robots.txt",
            content_type="text/plain",
            apply_pacing=False,
        )
    assert waf_err.value.error_code == "ACCESS_DENIED"


def test_robots_html_soft404_with_meta_robots_and_script_allowed_while_ireps_and_real_blocks_rejected(caplog):
    # Pure HTML soft-404 with <meta name="robots"> and script mentioning User-agent -> benign soft-404
    soft404_html = (
        '<!DOCTYPE html><html><head>'
        '<meta name="robots" content="noindex,nofollow">'
        '<script>const hdr = "User-agent: custom";</script>'
        "<title>404 Not Found</title></head><body><p>Page not found</p></body></html>"
    )
    with caplog.at_level(logging.INFO, logger=public_http.log.name):
        public_http.enforce_robots_text(
            "https://aimsschamiana.edu.in/tender.php",
            soft404_html,
            robots_url="https://aimsschamiana.edu.in/robots.txt",
            content_type="text/html; charset=utf-8",
            apply_pacing=False,
        )
    assert any("RFC 9309" in rec.message for rec in caplog.records)

    # Real plain-text IREPS Disallow remains strictly blocked!
    with pytest.raises(FetchError) as ireps_err:
        public_http.enforce_robots_text(
            "https://www.ireps.gov.in/epsn/home/showTenderDetails.do",
            "User-agent: *\nDisallow: /\n",
            robots_url="https://www.ireps.gov.in/robots.txt",
            content_type="text/plain",
            apply_pacing=False,
        )
    assert ireps_err.value.error_code == "ROBOTS_DISALLOWED"

    # HTML embedding actual User-agent + Disallow rule block remains rejected with ROBOTS_UNVERIFIED!
    embedded_rules_html = "<html><body><pre>User-agent: *\nDisallow: /private</pre></body></html>"
    with pytest.raises(FetchError) as emb_err:
        public_http.enforce_robots_text(
            "https://portal.gov.in/private",
            embedded_rules_html,
            robots_url="https://portal.gov.in/robots.txt",
            content_type="text/html",
            apply_pacing=False,
        )
    assert emb_err.value.error_code == "ROBOTS_UNVERIFIED"


# ---------------------------------------------------------------------------
# 2. AIIMS Rishikesh updated parser, auto_documents, and upstream outage handling
# ---------------------------------------------------------------------------


def test_aiims_rishikesh_fixture_modern_table_and_auto_documents():
    adapter = ADAPTERS["aiims-rishikesh"]
    assert getattr(adapter, "auto_documents", False) is True
    assert adapter.document_route(
        "https://www.aiimsrishikesh.edu.in/images/upload_documents/icu_ventilator_2026.pdf"
    ) == ("https://aiimsrishikesh.edu.in/images/upload_documents/icu_ventilator_2026.pdf", "pdf")
    assert adapter.document_route("https://evil.invalid/images/upload_documents/a.pdf") is None

    html = (FIXTURES / "fix_aiims_rishikesh.html").read_text(encoding="utf-8")
    page = adapter.plan()[0]
    notices = rishikesh.parse_rishikesh(html, page)
    assert len(notices) == 3

    vent, defib, pkg = notices
    assert vent["reference"] == "GEM/2026/B/7812345"
    assert vent["categories"] == ["VENTILATORS"]
    assert vent["url"] == "https://aiimsrishikesh.edu.in/images/upload_documents/icu_ventilator_2026.pdf"
    assert vent["linked_notices"] == [
        {"label": "Corrigendum I", "url": "https://aiimsrishikesh.edu.in/images/upload_documents/corr_vent_01.pdf"}
    ]
    assert defib["categories"] == ["DEFIBRILLATORS"]
    assert defib["listing_satellite"] == "aiims-kichha"
    assert pkg["categories"] == []
    assert pkg.get("potential_medical") is True
    assert pkg["listed_end_date"] is None


@pytest.mark.parametrize(
    "empty_or_outage_body",
    [
        b"",
        b"   \n  ",
        b"<html><head></head><body></body></html>",
        b"<b>Warning</b>: mysqli_real_connect(): (HY000/1045): Access denied for user 'aiimsigz_aiims2'@'localhost'",
    ],
)
def test_aiims_rishikesh_classifies_empty_200_or_db_error_as_source_unavailable(
    monkeypatch, empty_or_outage_body
):
    adapter = ADAPTERS["aiims-rishikesh"]
    page = adapter.plan()[0]
    monkeypatch.setattr(listings, "check_robots", lambda *a, **kw: None)
    monkeypatch.setattr(listings, "public_get", lambda *a, **kw: empty_or_outage_body)

    with pytest.raises(FetchError) as err:
        adapter.fetch(page)
    assert err.value.error_code == "SOURCE_UNAVAILABLE"


# ---------------------------------------------------------------------------
# 3. BPS GMC page 3 direct postback jump & graceful end-of-pagination
# ---------------------------------------------------------------------------


def test_bps_gmc_page3_direct_jump_and_graceful_end_of_pagination(monkeypatch):
    adapter = js_portals.BPS_GMC_ADAPTER
    page3 = next(p for p in adapter.plan_deep() if p.number == 3)
    page3_html = """
    <table id="ContentPlaceHolder1_gvData">
      <tr><th>S No.</th><th>News Title</th><th>Download</th></tr>
      <tr><td>51</td><td>Tender for ICU Multiparameter Patient Monitor dated 02/12/2026</td>
          <td><a href="rwe/documents/Doc_mon51.pdf">View</a></td></tr>
      <tr class="pgr"><td colspan="3"><table><tr><td><span>3</span></td></tr></table></td></tr>
    </table>
    """

    class _FakeLocator:
        def __init__(self, count_val: int, clicks: list[str], selector: str):
            self._count = count_val
            self._clicks = clicks
            self._selector = selector

        @property
        def first(self):
            return self

        def count(self) -> int:
            return self._count

        def click(self, **kw) -> None:
            self._clicks.append(self._selector)

    class _FakePage:
        def __init__(self, available_pages: set[int]):
            self.available_pages = available_pages
            self.clicks: list[str] = []

        def locator(self, selector: str):
            for n in (2, 3, 4):
                if f"Page${n}" in selector:
                    return _FakeLocator(1 if n in self.available_pages else 0, self.clicks, selector)
            return _FakeLocator(0, self.clicks, selector)

        def expect_navigation(self, **kw):
            class _Ctx:
                def __enter__(self_inner): return None
                def __exit__(self_inner, *a): return False
            return _Ctx()

        def wait_for_selector(self, *a, **kw): return None
        def wait_for_load_state(self, *a, **kw): return None
        def wait_for_timeout(self, *a, **kw): return None

    # Case A: Page$3 link exists on Page 1 -> jumps directly to Page$3 in ONE click and parses rows!
    fake_page_ok = _FakePage({2, 3})

    def fake_fetch_ok(url, *, on_page=None, **kw):
        if on_page:
            on_page(fake_page_ok)
        return BrowserFetchResult(
            url=url,
            final_url=url,
            status=200,
            html=page3_html,
            byte_length=len(page3_html),
            content_fingerprint="bps_p3_ok",
        )

    monkeypatch.setattr(js_portals, "fetch_rendered_page", fake_fetch_ok)
    res_ok = adapter.fetch(page3)
    assert len(res_ok.data) == 1
    assert res_ok.data[0]["categories"] == ["PATIENT_MONITORS"]
    assert len(fake_page_ok.clicks) == 1
    assert "Page$3" in fake_page_ok.clicks[0]

    # Case B: Fewer than 3 pages exist (no Page$3 link) -> returns [] cleanly instead of PARSE_ERROR!
    fake_page_short = _FakePage({2})

    def fake_fetch_short(url, *, on_page=None, **kw):
        if on_page:
            on_page(fake_page_short)
        return BrowserFetchResult(
            url=url,
            final_url=url,
            status=200,
            html="<html><body>No table on exhausted page</body></html>",
            byte_length=48,
            content_fingerprint="bps_p3_end",
        )

    monkeypatch.setattr(js_portals, "fetch_rendered_page", fake_fetch_short)
    res_empty = adapter.fetch(page3)
    assert res_empty.data == []
    assert "End of pagination" in (res_empty.scope_limit or "")
