"""Deterministic fixture & unit tests for the 4 Playwright JS-portal adapters."""

from __future__ import annotations

from pathlib import Path
import pytest

from critical_app.adapters import js_portals
from critical_app.adapters.browser_fetch import BrowserFetchResult
from critical_app.adapters.types import FetchError, PageSpec

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# --- 1. GMC Baramulla (Next.js) ---


def test_parse_gmc_baramulla_live_fixture():
    html = _fixture("gmc_baramulla_tenders.html")
    page = js_portals.GMC_BARAMULLA_ADAPTER.plan()[0]
    notices = js_portals.parse_gmc_baramulla(html, page)

    assert len(notices) == 5
    dates = {n["listed_published_date"] for n in notices}
    assert "2026-11-10" in dates
    assert "2026-11-04" in dates

    # Direct first-party PDFs with URL-encoded spaces
    assert all(n["url"].startswith("https://www.gmcbaramulla.ac.in/storage/notifications/") for n in notices)
    assert all(n["url"].endswith(".pdf") for n in notices)
    assert all(" " not in n["url"] for n in notices)

    # GeM filename reference extracted
    refs = {n["reference"] for n in notices if n["reference"]}
    assert "GeM-Bidding-10137834" in refs
    assert "GeM-Bidding-9959973" in refs

    # Canteen / cafeteria / LPG / parking auctions must NOT be flagged as medical equipment
    assert all(n["categories"] == [] for n in notices)
    assert all(not n.get("potential_medical") for n in notices)


def test_parse_gmc_baramulla_medical_equipment_classification():
    html = """
    <div class="border rounded-md p-3 bg-white shadow-sm">
      <div class="text-xs text-gray-500 flex gap-4"><span>📅 12/12/2026</span><span>Tenders</span></div>
      <p class="font-medium mt-1">e-Tender for supply of ICU Ventilators and Multiparameter Patient Monitors (GEM/2026/B/9001234)</p>
      <a href="https://www.gmcbaramulla.ac.in/storage/notifications/icu-vent-2026.pdf">View PDF</a>
    </div>
    <div class="border rounded-md p-3 bg-white shadow-sm">
      <div class="text-xs text-gray-500 flex gap-4"><span>📅 12/12/2026</span><span>Tenders</span></div>
      <p class="font-medium mt-1">AMC of Ventilators and Syringe Pumps at GMC Baramulla</p>
      <a href="https://www.gmcbaramulla.ac.in/storage/notifications/amc-vent.pdf">View PDF</a>
    </div>
    <div class="border rounded-md p-3 bg-white shadow-sm">
      <div class="text-xs text-gray-500 flex gap-4"><span>📅 12/12/2026</span><span>Tenders</span></div>
      <p class="font-medium mt-1">Corrigendum for ICU Ventilator tender</p>
      <a href="https://www.gmcbaramulla.ac.in/storage/notifications/corr.pdf">View PDF</a>
    </div>
    """
    page = js_portals.GMC_BARAMULLA_ADAPTER.plan()[0]
    notices = js_portals.parse_gmc_baramulla(html, page)
    assert len(notices) == 3

    equip = notices[0]
    assert equip["reference"] == "GEM/2026/B/9001234"
    assert set(equip["categories"]) == {"VENTILATORS", "PATIENT_MONITORS"}
    assert equip["listed_published_date"] == "2026-12-12"

    # AMC / maintenance excluded
    assert notices[1]["categories"] == []
    assert not notices[1].get("potential_medical")

    # Corrigendum classified as supplemental, not a fresh device candidate
    assert notices[2]["kind"] == "supplemental"
    assert notices[2]["categories"] == []


# --- 2. BPS GMC Khanpur Kalan (ASP.NET WebForms GridView) ---


def test_parse_bps_gmc_live_fixture():
    html = _fixture("bps_gmc_news_details.html")
    page = js_portals.BPS_GMC_ADAPTER.plan()[0]
    notices = js_portals.parse_bps_gmc(html, page)

    assert len(notices) == 8
    assert all(n["url"].startswith("https://bpsgmckhanpur.ac.in/rwe/documents/") for n in notices)
    assert all(n["url"].endswith(".pdf") for n in notices)
    # Recruitment / residency rows should not produce equipment candidates
    assert all(n["categories"] == [] for n in notices)
    # Inline date extracted from row 5 (06/11/2026) and row 6 (03.11.2026)
    dates = [n["listed_published_date"] for n in notices if n["listed_published_date"]]
    assert "2026-11-06" in dates
    assert "2026-11-03" in dates


def test_parse_bps_gmc_medical_equipment_and_deep_plan():
    html = """
    <table id="ContentPlaceHolder1_gvData">
      <tr><th>S No.</th><th>News Title</th><th>Download</th></tr>
      <tr><td>1</td><td>Sealed E-Quotation for Biphasic Defibrillator and Syringe Infusion Pump dated 10/12/2026</td>
          <td><a href="rwe/documents/Doc_defib01.pdf">View</a></td></tr>
      <tr><td>2</td><td>Procurement of ICU Medical Equipment for Emergency Block</td>
          <td><a href="rwe/documents/Doc_icu02.pdf">View</a></td></tr>
      <tr><td>3</td><td>E-Quotation for C-Arm covers and ventilator circuits</td>
          <td><a href="rwe/documents/Doc_cons03.pdf">View</a></td></tr>
      <tr class="pgr"><td colspan="3"><table><tr><td><span>1</span></td><td><a href="javascript:__doPostBack('ctl00$ContentPlaceHolder1$gvData','Page$2')">2</a></td></tr></table></td></tr>
    </table>
    """
    page = js_portals.BPS_GMC_ADAPTER.plan()[0]
    notices = js_portals.parse_bps_gmc(html, page)
    assert len(notices) == 3
    assert set(notices[0]["categories"]) == {"DEFIBRILLATORS", "INFUSION_PUMPS"}
    assert notices[0]["listed_published_date"] == "2026-12-10"
    assert notices[0]["url"] == "https://bpsgmckhanpur.ac.in/rwe/documents/Doc_defib01.pdf"

    assert notices[1]["categories"] == []
    assert notices[1].get("potential_medical") is True

    # Accessories/consumables excluded
    assert notices[2]["categories"] == []
    assert not notices[2].get("potential_medical")

    deep = js_portals.BPS_GMC_ADAPTER.plan_deep()
    assert [p.key for p in deep] == ["news-details:2", "news-details:3"]
    assert all(js_portals.BPS_GMC_ADAPTER.accepts_page(p) for p in deep)


# --- 3. GMC Amritsar (Wix Notices Table) ---


def test_parse_gmc_amritsar_live_fixture():
    html = _fixture("gmc_amritsar_notices.html")
    page = js_portals.GMC_AMRITSAR_ADAPTER.plan()[0]
    notices = js_portals.parse_gmc_amritsar(html, page)

    assert len(notices) == 10
    assert all(n["url"].startswith("https://www.gmc.edu.in/_files/ugd/") for n in notices)
    assert all(n["url"].endswith(".pdf") for n in notices)
    assert all(not n["listing_title"].startswith("wix:document://") for n in notices)

    niq_rows = [n for n in notices if n.get("listing_category") == "NIQ"]
    assert len(niq_rows) == 1
    assert niq_rows[0]["kind"] == "tender"
    assert niq_rows[0]["listed_published_date"] == "2026-10-16"
    # Consumables NIQ must NOT be classified as target capital equipment
    assert niq_rows[0]["categories"] == []


def test_parse_gmc_amritsar_equipment_row():
    html = """
    <table class="wixui-table">
      <thead><tr><th>Title</th><th>Link</th><th>Category</th><th>Date</th></tr></thead>
      <tbody>
        <tr class="wixui-table__row">
          <td><a href="https://www.gmc.edu.in/_files/ugd/9090ab_carm123.pdf">NIQ for Mobile C-Arm Imaging System for Orthopaedics</a></td>
          <td><a href="https://www.gmc.edu.in/_files/ugd/9090ab_carm123.pdf">wix:document://v1/ugd/9090ab_carm123.pdf/carm.pdf</a></td>
          <td>NIQ</td>
          <td>11/12/2026</td>
        </tr>
        <tr class="wixui-table__row">
          <td><a href="https://evil.invalid/bad.pdf">NIQ for Ventilator</a></td>
          <td></td>
          <td>NIQ</td>
          <td>11/12/2026</td>
        </tr>
      </tbody>
    </table>
    """
    page = js_portals.GMC_AMRITSAR_ADAPTER.plan()[0]
    notices = js_portals.parse_gmc_amritsar(html, page)
    assert len(notices) == 2
    assert notices[0]["categories"] == ["C_ARM"]
    assert notices[0]["listed_published_date"] == "2026-12-11"
    # External host PDF rejected -> falls back to listing page and no equipment candidate
    assert notices[1]["url"] == page.url
    assert notices[1]["categories"] == []


# --- 4. PGIMER Chandigarh (Frame / Redirect JSP) ---


def test_parse_pgimer_live_fixture():
    html = _fixture("pgimer_view_catg.html")
    page = js_portals.PGIMER_CHANDIGARH_ADAPTER.plan()[0]
    notices = js_portals.parse_pgimer(html, page)

    assert len(notices) >= 10
    assert all(n["url"].startswith("https://pgimer.edu.in/PGIMER_PORTAL/PGIMERPORTAL/Tender/JSP/") for n in notices)
    assert all(n["listing_notice_id"] and n["listing_notice_id"].isdigit() for n in notices)

    # Dates parsed cleanly; literal "null" becomes None
    dated = [n for n in notices if n["listed_end_date"]]
    assert any(n["listed_end_date"] == "2026-12-23" for n in dated)
    null_date_rows = [n for n in notices if n["listing_notice_id"] == "15405"]
    assert len(null_date_rows) == 1
    assert null_date_rows[0]["listed_end_date"] is None
    assert null_date_rows[0]["has_corrigendum_attached"] is True

    # Civil works rows must never match target equipment
    civil = [n for n in notices if n["listing_category"] == "Civil Work"]
    assert civil and all(n["categories"] == [] for n in civil)


def test_pgimer_adapter_prefers_iframe_html(monkeypatch):
    frame_html = """
    <table>
      <tr><td>S.No.</td><td>Tender</td><td>Date of Submission</td><td>Category</td></tr>
      <tr>
        <td>1</td>
        <td><a href="tenderViewNew.jsp?record=8&tenderId=15999&cname=Purchase/Procurement">NIT for Purchase of Neonatal ICU Ventilator (05 Nos.) by Procurement Branch</a></td>
        <td>28 Dec 2026</td>
        <td>Purchase/Procurement</td>
      </tr>
    </table>
    """
    fake_result = BrowserFetchResult(
        url=js_portals.PGIMER_TENDERS_URL,
        final_url=js_portals.PGIMER_TENDERS_URL,
        status=200,
        html="<html><body><iframe src='View_Catg.jsp'></iframe></body></html>",
        byte_length=64,
        content_fingerprint="abc123",
        frames_html=(("https://pgimer.edu.in/PGIMER_PORTAL/PGIMERPORTAL/Tender/JSP/View_Catg.jsp", frame_html),),
    )
    monkeypatch.setattr(js_portals, "fetch_rendered_page", lambda *a, **kw: fake_result)
    adapter = js_portals.PGIMER_CHANDIGARH_ADAPTER
    fetched = adapter.fetch(adapter.plan()[0])
    assert len(fetched.data) == 1
    assert fetched.data[0]["categories"] == ["VENTILATORS"]
    assert fetched.data[0]["listed_end_date"] == "2026-12-28"
    assert fetched.data[0]["listing_notice_id"] == "15999"


# --- Shared Adapter Metadata & Error Handling ---


def test_js_portal_adapters_declare_auto_documents_and_hosts():
    assert set(js_portals.JS_PORTAL_ADAPTERS) == {
        "gmc-baramulla",
        "bps-gmc",
        "gmc-amritsar",
        "pgimer-chandigarh",
    }
    for key, adapter in js_portals.JS_PORTAL_ADAPTERS.items():
        assert getattr(adapter, "auto_documents", False) is True, key
        hosts = getattr(adapter, "document_hosts", ())
        assert isinstance(hosts, tuple) and len(hosts) >= 1, key


def test_js_portal_adapter_propagates_browser_unavailable_and_parse_error(monkeypatch):
    def raise_unavail(*a, **kw):
        raise FetchError("BROWSER_UNAVAILABLE", "missing chromium")

    monkeypatch.setattr(js_portals, "fetch_rendered_page", raise_unavail)
    adapter = js_portals.GMC_BARAMULLA_ADAPTER
    with pytest.raises(FetchError) as exc:
        adapter.fetch(adapter.plan()[0])
    assert exc.value.error_code == "BROWSER_UNAVAILABLE"

    monkeypatch.setattr(
        js_portals,
        "fetch_rendered_page",
        lambda *a, **kw: BrowserFetchResult(
            url=js_portals.GMC_BARAMULLA_URL,
            final_url=js_portals.GMC_BARAMULLA_URL,
            status=200,
            html="<html><body>Empty shell</body></html>",
            byte_length=35,
            content_fingerprint="deadbeef",
        ),
    )
    with pytest.raises(FetchError) as exc2:
        adapter.fetch(adapter.plan()[0])
    assert exc2.value.error_code == "PARSE_ERROR"
