"""Deterministic fixture & unit tests for Group B WAF-protected medical portals.

Covers:
1. Unlocked Playwright adapter: mamc-agroha (Maharaja Agrasen Medical College, Agroha)
   - Live-derived HTML fixture parsing, date/reference extraction, equipment classification
   - Strict document_route() validation and robots.txt Disallow enforcement
   - auto_verify_sources browser-backed PDF retrieval wiring
   - WafBrowserListingAdapter.fetch() policy flags (use_chromium_default_ua, check_robots_in_browser)
2. Interactive headed-browser handoff in captcha_sessions.py for genuinely WAF/robots-blocked portals:
   - gmch-sector32, tmc, hbch-punjab, nhm-himachal, himachal-district-hospitals
   - Clean session-safe entry URLs & indirect GeM/NIC source metadata
   - Strict 0-overlap partitioning between hbch-punjab and tmc
   - WAF block stays awaiting_captcha until human clears verification; zero cookie persistence
"""

from __future__ import annotations

import logging
from pathlib import Path
import threading
from uuid import uuid4

import pytest

from critical_app import auto_verify_sources
from critical_app import captcha_sessions as cs
from critical_app.adapters import waf_portals
from critical_app.adapters.browser_fetch import BrowserFetchResult
from critical_app.adapters.types import FetchError, PageSpec, PersistedPage

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# --- 1. MAMC Agroha (Unlocked Playwright Adapter) ---


def test_waf_portal_adapters_export():
    assert "mamc-agroha" in waf_portals.WAF_PORTAL_ADAPTERS
    adapter = waf_portals.WAF_PORTAL_ADAPTERS["mamc-agroha"]
    assert adapter.auto_documents is True
    assert adapter.browser_documents is True
    assert adapter.use_chromium_default_ua is True
    assert adapter.check_robots_in_browser is True
    assert "mamc.edu.in" in adapter.document_hosts
    assert adapter.document_referer == "https://mamc.edu.in/tenders/"


def test_parse_mamc_agroha_live_fixture():
    html = _fixture("waf_mamc_agroha_tenders.html")
    page = waf_portals.MAMC_AGROHA_ADAPTER.plan()[0]
    notices = waf_portals.parse_mamc_agroha(html, page)

    # Header navigation PDFs (E-Journals, CME) and Footer Brochure must be strictly excluded.
    urls = [n["url"] for n in notices]
    assert not any("list-of-e-journals" in u for u in urls)
    assert not any("Revised-List-of-CME" in u for u in urls)
    assert not any("footer-brochure" in u for u in urls)

    # 3 figures + 1 pasted-URL corrigendum + 2 div links + 2 shared-PDF <p> rows + 8 <ol><li> rows = 16
    assert len(notices) == 16

    by_title = {n["listing_title"]: n for n in notices}

    # 1. Scanned figure uses unresized original from srcset (not -725x1024) and humanizes filename
    blood_bank_fig = next(n for n in notices if "Blood Bank and Ophthalmology" in n["listing_title"])
    assert blood_bank_fig["url"] == (
        "https://mamc.edu.in/wp-content/uploads/2026/12/"
        "Tender-Notice-Equipment-Blood-Bank-and-Ophthalmology_page-0001.jpg"
    )
    assert blood_bank_fig["document_format"] == "jpg"
    assert blood_bank_fig["upload_period"] == "2026-12"
    assert blood_bank_fig["listed_published_date"] is None  # never fabricate day from YYYY/MM

    # 2. CamelCase scanned corrigendum filename humanized and marked supplemental
    rad_corr = next(n for n in notices if "Corrigendum Radiology Tender" in n["listing_title"])
    assert rad_corr["kind"] == "supplemental"
    assert rad_corr["categories"] == []
    assert rad_corr["url"].endswith("/CorrigendumRadiologyTender.jpg")

    # 3. Scanned figure with explicit DD.MM.YYYY date parses exact date
    dated_fig = next(n for n in notices if "30.10.2026" in n["listing_title"])
    assert dated_fig["listed_published_date"] == "2026-10-30"

    # 4. Pasted-URL paragraph strips raw URL from title
    anaes_corr = by_title["Corrigendum Specification Anaesthesia1"]
    assert anaes_corr["kind"] == "supplemental"
    assert anaes_corr["url"].endswith("/SpecificationCorrigendumAnesthesiaONE.pdf")

    # 5. Standalone <div><a> links captured cleanly
    assert "Tender Notice for SITC of DG Set" in by_title
    assert by_title["Tender Notice for SITC of DG Set"]["url"].endswith("/ja-2.pdf")

    # 6. Shared-PDF entries both survive with distinct keys and distinct Haryana NIC references
    gloves = next(n for n in notices if "Surgical Gloves" in n["listing_title"])
    microscope = next(n for n in notices if "Microscope" in n["listing_title"])
    assert gloves["url"] == microscope["url"]
    assert gloves["key"] != microscope["key"]
    assert gloves["reference"] == "2026_HRY_520446_1"
    assert microscope["reference"] == "2026_HRY_520464_1"

    # 7. Blood Bank equipment NIC ref extracted
    bb = next(n for n in notices if "2025_HRY_470679_3" in n["listing_title"])
    assert bb["reference"] == "2025_HRY_470679_3"

    # 8. Equipment classification: active ventilator tender vs ventilator corrigenda vs ICU package vs civil repair
    vent_tender = by_title["Tender notice for ventilator & muscular monitor"]
    assert vent_tender["kind"] == "tender"
    assert vent_tender["categories"] == ["VENTILATORS"]

    icu_pkg = by_title["Supply & Installation of ICU equipment and Supply of Desert Cooler"]
    assert icu_pkg["kind"] == "tender"
    assert icu_pkg["categories"] == []
    assert icu_pkg.get("potential_medical") is True

    vent_corr_title = next(n for n in notices if n["url"].endswith("/vent.pdf"))
    assert vent_corr_title["kind"] == "supplemental"
    assert vent_corr_title["categories"] == []

    vent_corr_file = next(n for n in notices if n["url"].endswith("/CorigendumVentilatorSpecification2.pdf"))
    assert vent_corr_file["kind"] == "supplemental"
    assert vent_corr_file["categories"] == []

    icu_civil_repair = next(n for n in notices if "Special Repair of ICU" in n["listing_title"])
    assert icu_civil_repair["categories"] == []
    assert not icu_civil_repair.get("potential_medical")
    assert icu_civil_repair["reference"] == "2023_HRY_305319_2"
    assert icu_civil_repair["listed_published_date"] == "2023-09-16"

    # 9. DOCX tender & short-year filename date (14.12.23 -> 2023-12-14)
    usg = by_title["E-Tender Notice For Ultra Sound Machine"]
    assert usg["document_format"] == "docx"
    statue_corr = next(n for n in notices if "Maharaja Agrasen statue" in n["listing_title"])
    assert statue_corr["listed_published_date"] == "2023-12-14"
    assert statue_corr["kind"] == "supplemental"


def test_parse_mamc_agroha_equipment_and_gem_reference():
    html = """
    <div id="kingster-page-wrapper">
      <ol>
        <li><a href="https://mamc.edu.in/wp-content/uploads/2026/12/defib-pump.pdf">
          E-Tender for Biphasic Defibrillator, Multiparameter Patient Monitor and Syringe Infusion Pump GEM/2026/B/7788990 dated 12/12/2026
        </a></li>
        <li><a href="https://mamc.edu.in/wp-content/uploads/2026/12/c-arm.pdf">
          Procurement of Mobile C-Arm Imaging System at MAMC Agroha
        </a></li>
        <li><a href="https://mamc.edu.in/wp-content/uploads/2026/12/amc-vent.pdf">
          Annual Maintenance Contract (AMC) of ICU Ventilators and Patient Monitors
        </a></li>
      </ol>
    </div>
    """
    page = waf_portals.MAMC_AGROHA_ADAPTER.plan()[0]
    notices = waf_portals.parse_mamc_agroha(html, page)
    assert len(notices) == 3

    assert notices[0]["reference"] == "GEM/2026/B/7788990"
    assert notices[0]["listed_published_date"] == "2026-12-12"
    assert set(notices[0]["categories"]) == {"DEFIBRILLATORS", "PATIENT_MONITORS", "INFUSION_PUMPS"}

    assert notices[1]["categories"] == ["C_ARM"]

    # AMC excluded
    assert notices[2]["categories"] == []
    assert not notices[2].get("potential_medical")


def test_mamc_agroha_document_route_validation_and_robots_disallow():
    assert waf_portals.mamc_agroha_document_route(
        "https://mamc.edu.in/wp-content/uploads/2026/09/SpecificationCorrigendumAnesthesiaONE.pdf"
    ) == (
        "https://mamc.edu.in/wp-content/uploads/2026/09/SpecificationCorrigendumAnesthesiaONE.pdf",
        "pdf",
    )
    assert waf_portals.mamc_agroha_document_route(
        "https://www.mamc.edu.in/wp-content/uploads/2024/03/Tender-Notice-for-Ultra-Sound-Machine.docx"
    ) == (
        "https://www.mamc.edu.in/wp-content/uploads/2024/03/Tender-Notice-for-Ultra-Sound-Machine.docx",
        "docx",
    )
    assert waf_portals.mamc_agroha_document_route(
        "https://mamc.edu.in/wp-content/uploads/2026/12/Tender-Notice-02-Tender_page-0001.jpg"
    ) == (
        "https://mamc.edu.in/wp-content/uploads/2026/12/Tender-Notice-02-Tender_page-0001.jpg",
        "jpg",
    )

    # Disallowed / invalid routes must return None
    assert waf_portals.mamc_agroha_document_route(
        "https://mamc.edu.in/wp-content/uploads/wpo/wpo-plugins-tables-list.json"
    ) is None
    assert waf_portals.mamc_agroha_document_route(
        "https://mamc.edu.in/wp-content/uploads/wpo/secret.pdf"
    ) is None
    assert waf_portals.mamc_agroha_document_route(
        "http://mamc.edu.in/wp-content/uploads/2026/09/test.pdf"
    ) is None
    assert waf_portals.mamc_agroha_document_route(
        "https://evil.example/wp-content/uploads/2026/09/test.pdf"
    ) is None
    assert waf_portals.mamc_agroha_document_route(
        "https://mamc.edu.in/wp-content/uploads/2026/09/../../wp-config.pdf"
    ) is None
    assert waf_portals.mamc_agroha_document_route(
        "https://mamc.edu.in/wp-content/uploads/2026/09/test.pdf?download=1"
    ) is None
    assert waf_portals.mamc_agroha_document_route(
        "https://mamc.edu.in/wp-admin/admin-ajax.php"
    ) is None


def test_mamc_agroha_adapter_fetch_and_auto_verify_browser_document_route(monkeypatch):
    html = _fixture("waf_mamc_agroha_tenders.html")
    captured_fetch_kwargs: list[dict] = []

    def fake_fetch_rendered(url: str, **kwargs):
        captured_fetch_kwargs.append({"url": url, **kwargs})
        return BrowserFetchResult(
            url=url,
            final_url=url,
            status=200,
            html=html,
            byte_length=len(html.encode("utf-8")),
            content_fingerprint="abc123",
        )

    monkeypatch.setattr(waf_portals, "fetch_rendered_page", fake_fetch_rendered)
    adapter = waf_portals.MAMC_AGROHA_ADAPTER
    page = adapter.plan()[0]
    fetched = adapter.fetch(page)

    assert len(fetched.data) == 16
    assert captured_fetch_kwargs[0]["use_chromium_default_ua"] is True
    assert captured_fetch_kwargs[0]["check_robots_in_browser"] is True

    # Unsupported page rejected
    with pytest.raises(FetchError) as exc_info:
        adapter.fetch(PageSpec("wrong", 99, "https://mamc.edu.in/other/"))
    assert exc_info.value.error_code == "UNSUPPORTED_PAGE"

    # Verify auto_verify_sources integration when WAF_PORTAL_ADAPTERS is wired into ADAPTERS
    monkeypatch.setattr(auto_verify_sources, "_registered_adapters", lambda: dict(waf_portals.WAF_PORTAL_ADAPTERS))
    assert "mamc-agroha" in auto_verify_sources.AUTOMATIC_SOURCES

    pdf_url = "https://mamc.edu.in/wp-content/uploads/2026/09/SpecificationCorrigendumAnesthesiaONE.pdf"
    assert auto_verify_sources.document_route(pdf_url) == (pdf_url, "pdf")

    binary_calls: list[dict] = []

    def fake_fetch_binary(url: str, **kwargs):
        binary_calls.append({"url": url, **kwargs})
        return b"%PDF-1.7\nfake-mamc-pdf", "application/pdf", url

    monkeypatch.setattr(auto_verify_sources, "fetch_binary_via_browser", fake_fetch_binary)
    body, kind = auto_verify_sources.retrieve_document(pdf_url)
    assert kind == "pdf"
    assert body.startswith(b"%PDF-1.7")
    assert len(binary_calls) == 1
    assert binary_calls[0]["referer"] == "https://mamc.edu.in/tenders/"
    assert binary_calls[0]["use_chromium_default_ua"] is True
    assert binary_calls[0]["check_robots_in_browser"] is True


# --- 2. Interactive Headed-Browser Handoff for WAF-Blocked Group B Portals ---


@pytest.mark.parametrize(
    "source_key,expected_entry,expected_indirect",
    [
        ("gmch-sector32", "https://gmch.gov.in/", "chandigarh-etenders"),
        ("tmc", "https://tmc.gov.in/m_events/Events/Tenders", "cppp"),
        ("hbch-punjab", "https://tmc.gov.in/m_events/Events/Tenders", "cppp"),
        ("nhm-himachal", "https://nhm.hp.gov.in/", "hp-etenders"),
        ("himachal-district-hospitals", "https://dduzhshimla.hp.gov.in/", "hp-etenders"),
        ("defence-eproc", "https://defproc.gov.in/nicgep/app", "cppp"),
    ],
)
def test_assisted_institutional_portals_registration(source_key, expected_entry, expected_indirect):
    assert source_key in cs.ASSISTED_INSTITUTIONAL_ENTRY_URLS
    assert source_key in cs.ASSISTED_INSTITUTIONAL_PORTALS
    assert cs.ASSISTED_INSTITUTIONAL_PORTALS[source_key]["use_chromium_default_ua"] is True

    entry = cs.resolve_assisted_entry_url(
        source_key,
        "https://stale.example/app?session=T&sp=S123",
    )
    assert entry == expected_entry
    assert entry.startswith("https://")
    assert not cs.is_stale_session_bound_url(entry)

    ctx = cs.build_assisted_target_context(source_key, "tenders", 1)
    assert ctx["target_kind"] == "institutional_waf_handoff"
    assert ctx["entry_url"] == expected_entry
    assert expected_indirect in ctx["indirect_sources"]
    assert "gem" in ctx["indirect_sources"]
    assert ctx["tenders_nav_hints"]

    listed = {p["source_key"]: p for p in cs.list_assisted_institutional_portals()}
    assert source_key in listed
    assert listed[source_key]["entry_url"] == expected_entry
    assert expected_indirect in listed[source_key]["indirect_sources"]
    assert listed[source_key]["name"]
    assert listed[source_key]["reason"]


def test_list_assisted_institutional_portals_includes_defence_eproc():
    portals = cs.list_assisted_institutional_portals()
    by_key = {p["source_key"]: p for p in portals}
    assert {
        "gmch-sector32",
        "tmc",
        "hbch-punjab",
        "nhm-himachal",
        "himachal-district-hospitals",
        "defence-eproc",
    } <= set(by_key.keys())

    defence = by_key["defence-eproc"]
    assert defence["name"] == "Defence eProcurement"
    assert defence["entry_url"] == "https://defproc.gov.in/nicgep/app"
    assert defence["indirect_sources"] == ["cppp", "gem"]
    assert "defproc.gov.in" in defence["reason"].lower()
    assert "Tenders by Closing Date" in cs.ASSISTED_INSTITUTIONAL_PORTALS["defence-eproc"]["tenders_nav_hints"]


def test_defence_eproc_parse_nic_gepnic_results_table_and_fallbacks():
    nested_nic_results_html = """
    <html><body>
      <table class="layout_shell">
        <tr><td>
          <form>
            <input id="captchaText" name="captchaText" placeholder="Enter Captcha" type="text">
          </form>
          <table id="table" class="list_table">
            <tr class="list_header"><td colspan="6">Tenders by Closing Date</td></tr>
            <tr>
              <th>S.No</th>
              <th>e-Published Date</th>
              <th>Bid Submission Closing Date</th>
              <th>Tender Opening Date</th>
              <th>Title and Ref.No./Tender ID</th>
              <th>Organisation Chain</th>
            </tr>
            <tr>
              <td>1.</td>
              <td>12-Dec-2026 09:00 AM</td>
              <td>24-Dec-2026 05:00 PM</td>
              <td>25-Dec-2026 11:00 AM</td>
              <td><a href="/nicgep/app?page=FrontEndViewTender">[Supply of Portable ICU Ventilator and Biphasic Defibrillator][MOD/AFMS/2026/VENT/11][2026_IHQ_778899_1]</a></td>
              <td>IHQ of MoD (Army)||Command Hospital Western Command Chandimandir</td>
            </tr>
            <tr>
              <td>2.</td>
              <td>12-Dec-2026 10:00 AM</td>
              <td>26-Dec-2026 04:00 PM</td>
              <td>27-Dec-2026 10:00 AM</td>
              <td><a href="/nicgep/app?page=FrontEndViewTender">[Construction of Perimeter Wall][MES/2026/CW/08][2026_MES_778900_1]</a></td>
              <td>Military Engineer Services||Chief Engineer Chandigarh Zone</td>
            </tr>
          </table>
        </td></tr>
      </table>
    </body></html>
    """
    ctx = cs.build_assisted_target_context("defence-eproc", "interactive-check", 1)
    page_spec = PageSpec("interactive-check", 1, "https://defproc.gov.in/nicgep/app")

    # Even with the search form's CAPTCHA input still in the DOM above the results,
    # a changed page containing a NIC results table is recognized as results_ready and parsed cleanly.
    assert (
        cs.detect_captcha_page_state(
            nested_nic_results_html,
            baseline_fingerprint="prior-baseline-fp",
            target_kind=ctx["target_kind"],
            source_key="defence-eproc",
        )
        == "results_ready"
    )

    fetched = cs.parse_post_captcha_page(
        nested_nic_results_html,
        source_key="defence-eproc",
        page_spec=page_spec,
        target_context=ctx,
    )
    assert fetched.reported_results == 2
    assert len(fetched.data) == 2

    med = fetched.data[0]
    assert med["reference"] == "2026_IHQ_778899_1"
    assert med["listed_reference"] == "MOD/AFMS/2026/VENT/11"
    assert med["listing_title"] == "Supply of Portable ICU Ventilator and Biphasic Defibrillator"
    assert med["listed_organisation"] == "IHQ of MoD (Army)||Command Hospital Western Command Chandimandir"
    assert med["url"] == "https://defproc.gov.in/nicgep/app"
    assert set(med["categories"]) == {"VENTILATORS", "DEFIBRILLATORS"}
    assert med["listed_closing"] == "2026-12-24T17:00:00+05:30"

    civil = fetched.data[1]
    assert civil["reference"] == "2026_MES_778900_1"
    assert civil["categories"] == []

    # Fallback 1: legacy NIC activeTenders + activeCorrigendums homepage tables
    nic_home_html = """
    <html><body>
      <table id="activeTenders">
        <tr>
          <td><a href="/nicgep/app?sp=1">1. Procurement of Multiparameter Patient Monitor for Military Hospital</a></td>
          <td>MH/2026/MON/07</td>
          <td>28-Dec-2026 05:00 PM</td>
          <td>29-Dec-2026 11:00 AM</td>
        </tr>
      </table>
      <table id="activeCorrigendums">
        <tr>
          <td><a href="/nicgep/app?sp=2">1. Corrigendum for Syringe Infusion Pump Tender</a></td>
          <td>MH/2026/PUMP/02</td>
          <td>28-Dec-2026 05:00 PM</td>
          <td>29-Dec-2026 11:00 AM</td>
        </tr>
      </table>
    </body></html>
    """
    assert (
        cs.detect_captcha_page_state(
            nic_home_html,
            target_kind=ctx["target_kind"],
            source_key="defence-eproc",
        )
        == "results_ready"
    )
    home_fetched = cs.parse_post_captcha_page(
        nic_home_html,
        source_key="defence-eproc",
        page_spec=page_spec,
        target_context=ctx,
    )
    assert len(home_fetched.data) == 2
    assert home_fetched.data[0]["categories"] == ["PATIENT_MONITORS"]
    assert home_fetched.data[0]["reference"] == "MH/2026/MON/07"

    # Fallback 2: zero-results confirmation
    empty_html = '<html><body><span class="error">No Tenders found.</span></body></html>'
    empty_fetched = cs.parse_post_captcha_page(
        empty_html,
        source_key="defence-eproc",
        page_spec=page_spec,
        target_context=ctx,
    )
    assert empty_fetched.data == []
    assert empty_fetched.reported_results == 0

    # Pending CAPTCHA with no results raises CAPTCHA_REQUIRED
    captcha_only = '<html><body><form><input name="captchaText" placeholder="Enter Captcha"></form></body></html>'
    with pytest.raises(FetchError) as exc_info:
        cs.parse_post_captcha_page(
            captcha_only,
            source_key="defence-eproc",
            page_spec=page_spec,
            target_context=ctx,
        )
    assert exc_info.value.error_code == "CAPTCHA_REQUIRED"


@pytest.mark.parametrize(
    "source_key",
    [
        "gmch-sector32",
        "tmc",
        "hbch-punjab",
        "nhm-himachal",
        "himachal-district-hospitals",
        "defence-eproc",
    ],
)
def test_assisted_portal_persistence_adapter_contract(source_key):
    adapter = cs._persistence_adapter_for_source(source_key)
    assert isinstance(adapter, cs._AssistedPortalPersistenceAdapter)
    assert adapter.source == source_key
    assert adapter.parser_version == "assisted-portal-handoff-v1"
    entry_url = cs.ASSISTED_INSTITUTIONAL_ENTRY_URLS[source_key]
    assert adapter.accepts_page(PageSpec("interactive-check", 1, entry_url)) is True
    assert adapter.accepts_page(None) is False
    with pytest.raises(FetchError) as exc_info:
        adapter.fetch(PageSpec("interactive-check", 1, entry_url))
    assert exc_info.value.error_code == "UNSUPPORTED_SOURCE"


def test_unknown_source_still_raises_unsupported_source():
    assert cs._persistence_adapter_for_source("nonexistent-portal") is None
    task = cs.TaskSnapshot(
        task_id=str(uuid4()),
        scan_id=uuid4(),
        source_key="nonexistent-portal",
        page_key="interactive-check",
        page_number=1,
        page_url="https://example.invalid/",
        host="example.invalid",
        entry_url="https://example.invalid/",
        target_context={"page_key": "interactive-check"},
        reason="Unknown source",
        status="open",
    )
    with pytest.raises(FetchError) as exc_info:
        cs._default_persist_resolution(
            task,
            cs.FetchedPage([], 0, "abc", PageSpec("interactive-check", 1, "https://example.invalid/")),
        )
    assert exc_info.value.error_code == "UNSUPPORTED_SOURCE"


def test_tmc_and_hbch_punjab_strict_disjoint_partitioning():
    tmc_html = """
    <html><body>
      <table>
        <tr><th>Ref No</th><th>Tender Title</th><th>Closing Date</th></tr>
        <tr>
          <td>TMC/HBCH&amp;RC/NC/ENG/ICU/2026-27/12</td>
          <td><a href="/tenders/hbch_nc_vent.pdf">Supply of ICU Ventilator at HBCH&amp;RC New Chandigarh Mullanpur</a></td>
          <td>29/12/2026</td>
        </tr>
        <tr>
          <td>TMC/HBCH/SGR/2026/09</td>
          <td><a href="/tenders/hbch_sgr_defib.pdf">Procurement of Biphasic Defibrillator for HBCH Sangrur</a></td>
          <td>28/12/2026</td>
        </tr>
        <tr>
          <td>TMH/MUM/MED/2026/44</td>
          <td><a href="/tenders/tmh_mumbai_monitor.pdf">Supply of Multiparameter Patient Monitors at Tata Memorial Hospital Parel Mumbai</a></td>
          <td>30/12/2026</td>
        </tr>
        <tr>
          <td>MPMMCC/VAR/2026/18</td>
          <td><a href="/tenders/varanasi_pump.pdf">Procurement of Syringe Infusion Pump for HBCH Varanasi</a></td>
          <td>30/12/2026</td>
        </tr>
      </table>
    </body></html>
    """
    hbch_ctx = cs.build_assisted_target_context("hbch-punjab", "tenders", 1)
    tmc_ctx = cs.build_assisted_target_context("tmc", "tenders", 1)
    page_spec = PageSpec("tenders", 1, "https://tmc.gov.in/m_events/Events/Tenders")

    hbch_page = cs.parse_post_captcha_page(
        tmc_html, source_key="hbch-punjab", page_spec=page_spec, target_context=hbch_ctx
    )
    tmc_page = cs.parse_post_captcha_page(
        tmc_html, source_key="tmc", page_spec=page_spec, target_context=tmc_ctx
    )

    hbch_titles = {n["listing_title"] for n in hbch_page.data}
    tmc_titles = {n["listing_title"] for n in tmc_page.data}

    assert len(hbch_titles) == 2
    assert len(tmc_titles) == 2
    # Strictly disjoint: zero overlap
    assert hbch_titles.isdisjoint(tmc_titles)
    assert any("New Chandigarh" in t for t in hbch_titles)
    assert any("Sangrur" in t for t in hbch_titles)
    assert any("Mumbai" in t for t in tmc_titles)
    assert any("Varanasi" in t for t in tmc_titles)


def test_institutional_waf_handoff_session_lifecycle_and_zero_cookie_leakage(caplog):
    caplog.set_level(logging.DEBUG)
    waf_block_html = """
    <html><head><title>Request Rejected</title></head>
    <body>The requested URL was rejected. Please consult with your administrator.
    Your support ID is: 1234567890123456789</body></html>
    """
    verified_gmch_html = """
    <html><body>
      <h2>GMCH Sector 32 Public Notices &amp; Tenders</h2>
      <table>
        <tr><th>S.No</th><th>Tender Description</th><th>Download</th></tr>
        <tr>
          <td>1</td>
          <td>e-Tender for Procurement of ICU Ventilator and C-Arm System at GMCH Sector 32</td>
          <td><a href="/sites/default/files/gmch-icu-vent-2026.pdf">Download PDF</a></td>
        </tr>
      </table>
    </body></html>
    """
    secret_cookie = "SECRET_WAF_SESSION_COOKIE_DO_NOT_LOG_445566"

    class FakeWafDriver:
        def __init__(self) -> None:
            self.events: list[tuple] = []
            self._html = waf_block_html
            self._url = ""
            self._closed = False
            self._lock = threading.Lock()

        def set_html(self, html: str) -> None:
            with self._lock:
                self._html = html

        def start(self) -> None:
            self.events.append(("start",))

        def goto(self, url: str) -> None:
            self.events.append(("goto", url))
            self._url = url

        def navigate_in_session(self, source_key: str, target_context: dict) -> None:
            self.events.append(("navigate_in_session", source_key, target_context["target_kind"]))

        def refresh_captcha(self) -> None:
            pass

        def content(self) -> str:
            with self._lock:
                return self._html

        def current_url(self) -> str:
            return self._url

        def cookies(self) -> list[dict]:
            return [{"name": "BIGipServerPool", "value": secret_cookie, "domain": "gmch.gov.in", "path": "/", "secure": True}]

        def is_closed(self) -> bool:
            return self._closed

        def close(self) -> None:
            self._closed = True

    driver = FakeWafDriver()
    persisted_pages: list = []
    recorded_states: list[tuple] = []

    mgr = cs.CaptchaSessionManager(
        poll_interval_seconds=5.0,
        driver_factory=lambda: driver,
        availability_check=lambda: (True, None),
        state_persister=lambda tid, state, msg, resolved: recorded_states.append((state, msg, resolved)),
        resolution_persister=lambda task, fetched: (
            persisted_pages.append(fetched) or PersistedPage(candidates=1, observation_count=len(fetched.data), tender_ids=["t-gmch"])
        ),
    )

    task = cs.TaskSnapshot(
        task_id=str(uuid4()),
        scan_id=uuid4(),
        source_key="gmch-sector32",
        page_key="tenders",
        page_number=1,
        page_url="https://gmch.gov.in/",
        host="gmch.gov.in",
        entry_url=cs.resolve_assisted_entry_url("gmch-sector32"),
        target_context=cs.build_assisted_target_context("gmch-sector32", "tenders", 1),
        reason="WAF returned HTTP 403 on /robots.txt.",
        status="open",
    )

    try:
        # 1. Launches cleanly at https://gmch.gov.in/ and waits while WAF block page is displayed
        status = mgr.launch(task, wait_seconds=5.0)
        assert status.session_state == "awaiting_captcha"
        assert driver.events[:3] == [
            ("start",),
            ("goto", "https://gmch.gov.in/"),
            ("navigate_in_session", "gmch-sector32", "institutional_waf_handoff"),
        ]
        assert cs.detect_captcha_page_state(waf_block_html, target_kind="institutional_waf_handoff") == "awaiting_captcha"

        # 2. Retry while still WAF-blocked stays awaiting_captcha (does NOT falsely ingest WAF page)
        assert mgr.retry(task, wait_seconds=5.0).session_state == "awaiting_captcha"
        assert len(persisted_pages) == 0

        # 3. Human completes verification & opens GMCH tenders page -> explicit Retry captures notices cleanly
        driver.set_html(verified_gmch_html)
        assert cs.detect_captcha_page_state(verified_gmch_html, target_kind="institutional_waf_handoff") == "results_ready"
        resolved = mgr.retry(task, wait_seconds=5.0)
        assert resolved.session_state == "resolved"
        assert len(persisted_pages) == 1
        assert len(persisted_pages[0].data) == 1
        assert set(persisted_pages[0].data[0]["categories"]) == {"VENTILATORS", "C_ARM"}
        assert persisted_pages[0].data[0]["url"] == "https://gmch.gov.in/sites/default/files/gmch-icu-vent-2026.pdf"

        # 4. Zero cookie persistence in logs or state
        logs_text = "\n".join(r.getMessage() for r in caplog.records)
        assert secret_cookie not in logs_text
        assert secret_cookie not in repr(recorded_states)
        assert secret_cookie not in repr(persisted_pages)
    finally:
        mgr.shutdown_all()


def test_security_policy_invariants_no_tls_weakening():
    for path in (
        Path(waf_portals.__file__),
        Path(cs.__file__),
    ):
        source = path.read_text(encoding="utf-8")
        assert "CERT_NONE" not in source
        assert "ignore_https_errors=True" not in source
        assert "verify=False" not in source
        assert "check_hostname = False" not in source
        assert "check_hostname=False" not in source
