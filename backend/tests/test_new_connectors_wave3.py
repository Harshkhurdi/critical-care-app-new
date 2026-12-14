"""Deterministic unit tests for Wave 3 net-new national & regional healthcare connectors."""

from __future__ import annotations

from pathlib import Path
import re

import pytest

from critical_app import auto_verify_sources
from critical_app.adapters import ADAPTERS
from critical_app.adapters import national_and_regional_new as mod
from critical_app.adapters.national_and_regional_new import (
    BECIL_PAGES,
    CSIO_LISTING_URL,
    GMC_HANDWARA_URL,
    GMC_RUDRAPUR_URL,
    HSCC_LISTING_URL,
    IISER_PAGES,
    NEW_HEALTHCARE_ADAPTERS,
    becil_document_route,
    csio_document_route,
    enrich_becil_notice,
    enrich_iiser_notice,
    gmc_handwara_document_route,
    gmc_rudrapur_document_route,
    hscc_document_route,
    iiser_mohali_document_route,
    parse_becil_listing,
    parse_csio_listing,
    parse_flexible_date,
    parse_gmc_handwara_listing,
    parse_gmc_rudrapur_listing,
    parse_hscc_listing,
    parse_iiser_listing,
)
from critical_app.adapters.types import FetchError, PageSpec

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ADAPTER_MODULE_PATH = Path(mod.__file__).resolve()


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text("utf-8")


# ---------------------------------------------------------------------------
# Registry & Security Invariants
# ---------------------------------------------------------------------------


def test_registry_exports_all_six_net_new_adapters():
    expected = {"becil", "hscc", "csir-csio", "iiser-mohali", "gmc-handwara", "gmc-rudrapur"}
    assert set(NEW_HEALTHCARE_ADAPTERS) == expected
    for key, adapter in NEW_HEALTHCARE_ADAPTERS.items():
        assert adapter.source == key
        assert len(adapter.plan()) >= 1
        assert adapter.accepts_page(adapter.plan()[0])
        assert not adapter.accepts_page(PageSpec("bogus", 999, "https://example.invalid/"))
        assert adapter.document_hosts
        assert callable(adapter.document_route)
        if key == "hscc":
            assert adapter.auto_documents is False
        else:
            assert adapter.auto_documents is True


def test_zero_tls_weakening_invariants():
    source = ADAPTER_MODULE_PATH.read_text("utf-8")
    forbidden_patterns = (
        r"\bCERT_NONE\b",
        r"check_hostname\s*=\s*False",
        r"ignore_https_errors\s*=\s*True",
        r"verify\s*=\s*False",
        r"_create_unverified_context",
    )
    for pattern in forbidden_patterns:
        assert not re.search(pattern, source), f"Forbidden TLS-weakening pattern found: {pattern}"


def test_flexible_date_parsing():
    assert parse_flexible_date("10-12-26") == "2026-12-10"
    assert parse_flexible_date("14-12-2026") == "2026-12-14"
    assert parse_flexible_date("21.12.2026 Upto 11:00 hrs IST") == "2026-12-21"
    assert parse_flexible_date("2026-12-07T15:14:21+05:30") == "2026-12-07"
    assert parse_flexible_date("09 September 2026") == "2026-09-09"
    assert parse_flexible_date("31-02-2026") is None
    assert parse_flexible_date("-") is None


# ---------------------------------------------------------------------------
# 1. BECIL
# ---------------------------------------------------------------------------


def test_becil_fixture_listing_and_detail_enrichment():
    notices = parse_becil_listing(_fixture("new_becil_listing.html"), BECIL_PAGES[0])
    # Live page has 10 rows with 1 duplicate (/node/1628 repeated on rows 7 & 9) -> 9 unique notices.
    assert len(notices) == 9
    first = notices[0]
    assert first["reference"] == "BECIL/PROJ/SS & IT/ ISS/CPWD-MANESAR/2026"
    assert first["listed_start_date"] == "2026-12-10"
    assert first["listed_end_date"] == "2026-12-14"
    assert first["url"] == "https://www.becil.com/sites/default/files/2026-12/eoi_nsg-manesar10dec26.pdf"
    assert not first["listing_title"].lower().startswith("new ")

    gem_row = next(n for n in notices if n["reference"] == "GEM/2026/B/8337388")
    assert gem_row["url"] == "https://www.becil.com/sites/default/files/2026-12/gem-bidding-10239531.pdf"
    assert gem_row["listed_end_date"] == "2026-12-22"

    icmr_row = next(n for n in notices if n["listing_notice_id"] == "1625")
    assert icmr_row["notice_url"] == "https://www.becil.com/node/1625"
    enrich_becil_notice(icmr_row, _fixture("new_becil_detail.html"), icmr_row["notice_url"])
    assert icmr_row["url"] == "https://www.becil.com/sites/default/files/2026-11/rfp-for-selection-of-executing-agency-for-porta-cabin.pdf"
    corrig_urls = [item["url"] for item in icmr_row["linked_notices"]]
    assert "https://www.becil.com/sites/default/files/2026-12/corrig2portacabin7dec26.pdf" in corrig_urls
    assert "https://www.becil.com/sites/default/files/2026-12/corrigendum-1.pdf" in corrig_urls
    # Porta cabin construction must NOT trigger equipment categories.
    assert icmr_row["categories"] == []


def test_becil_equipment_classification_and_exclusions():
    html = """
    <table class="cols-7">
      <thead><tr><th>S. No</th><th>Reference Number</th><th>Title</th><th>Published Date</th>
      <th>Bid Submission Date</th><th>Type/Size</th><th>Downloads/Details</th></tr></thead>
      <tbody>
        <tr><td>1</td><td>GEM/2026/B/9001122</td><td>Supply and Installation of ICU Ventilators and Multiparameter Patient Monitors for AIIMS Hospital</td>
            <td>10-12-26</td><td>25-12-2026</td><td>1 MB</td>
            <td><a href="/sites/default/files/2026-12/icu-vent-monitor.pdf">View</a></td></tr>
        <tr><td>2</td><td>BECIL/MED/2026/02</td><td>Turnkey Supply of Critical Care Equipment Package for 50-Bed ICU</td>
            <td>11-12-26</td><td>26-12-2026</td><td>2 MB</td>
            <td><a href="/sites/default/files/2026-12/icu-package.pdf">View</a></td></tr>
        <tr><td>3</td><td>BECIL/AMC/2026/03</td><td>Annual Maintenance Contract (AMC) of ICU Ventilators</td>
            <td>11-12-26</td><td>26-12-2026</td><td>500 KB</td>
            <td><a href="/sites/default/files/2026-12/amc-vent.pdf">View</a></td></tr>
      </tbody>
    </table>
    """
    notices = parse_becil_listing(html, BECIL_PAGES[0])
    assert len(notices) == 3
    assert set(notices[0]["categories"]) == {"VENTILATORS", "PATIENT_MONITORS"}
    assert notices[0]["reference"] == "GEM/2026/B/9001122"
    assert notices[1]["categories"] == [] and notices[1].get("potential_medical") is True
    assert notices[2]["categories"] == [] and not notices[2].get("potential_medical")


# ---------------------------------------------------------------------------
# 2. HSCC (India) Ltd.
# ---------------------------------------------------------------------------


def test_hscc_fixture_listing():
    page = PageSpec("tenders", 1, HSCC_LISTING_URL)
    notices = parse_hscc_listing(_fixture("new_hscc_listing.html"), page)
    assert len(notices) >= 6
    first = notices[0]
    assert first["kind"] == "supplemental"
    assert first["reference"] == "HCCC/AIIMS-DARBHANGA/EPC/2026/138"
    assert first["listed_start_date"] == "2026-12-09"
    assert first["url"] == "http://hsccltd.co.in/images/tender/Corrigendum04_Darbhanga_09-12-2026.pdf"
    assert first["categories"] == []

    ccb = next(n for n in notices if "Attic Floor" in n["listing_title"])
    assert ccb["kind"] == "tender"
    assert ccb["listed_start_date"] == "2026-11-13"
    assert ccb["listed_end_date"] == "2026-11-30"
    assert ccb["categories"] == []  # civil construction of attic floor is excluded

    gem_row = next(n for n in notices if "GeM-Bidding-9866860" in n["url"])
    assert gem_row["reference"] == "GEM/2026/B/8013869"


def test_hscc_medical_equipment_detection():
    html = """
    <table class="table table-striped table-bordered">
      <thead><tr><th>Sr. No.</th><th>Date of Issue</th><th>Item</th>
      <th>Last Date Time of receipt of Bids</th><th>Date Time of Bid opening</th></tr></thead>
      <tbody>
        <tr><td>102.</td><td>12-12-2026</td>
            <td><a href="/images/tender/HSCC_CARM_Defib_2026.pdf">Supply, Installation and Commissioning of Mobile C-Arm and Biphasic Defibrillator for AIIMS Hospital</a><div>HSCC/MED/2026/201</div></td>
            <td>28.12.2026 Upto 15:00 hrs IST</td><td>28.12.2026 at 15:30 hrs IST</td></tr>
      </tbody>
    </table>
    """
    notices = parse_hscc_listing(html, PageSpec("tenders", 1, HSCC_LISTING_URL))
    assert len(notices) == 1
    assert set(notices[0]["categories"]) == {"C_ARM", "DEFIBRILLATORS"}
    assert notices[0]["reference"] == "HSCC/MED/2026/201"
    assert notices[0]["listed_end_date"] == "2026-12-28"


# ---------------------------------------------------------------------------
# 3. CSIR-CSIO Chandigarh
# ---------------------------------------------------------------------------


def test_csir_csio_fixture_listing():
    page = PageSpec("purchase-tenders", 1, CSIO_LISTING_URL)
    notices = parse_csio_listing(_fixture("new_csir_csio_listing.html"), page)
    assert len(notices) == 10
    first = notices[0]
    assert first["reference"] == "CSIO/LPC/2026/76267"
    assert first["listed_start_date"] == "2026-12-11"
    assert first["url"] == "https://www.csio.res.in/upload/PurchaseTender/GeophoneStringArray_LPC_NIT-76267_Documents_CSIO.pdf"

    gem_row = notices[1]
    assert gem_row["reference"] == "GEM/2026/B/8364796"
    assert gem_row["listed_start_date"] == "2026-12-09"
    assert gem_row["categories"] == []


def test_csir_csio_equipment_classification():
    html = """
    <table border="1" align="center">
      <tr><th>क्रम संख्या / S.No.</th><th>शीर्षक / Title</th><th>विवरण/ Description</th><th>डाउनलोड / Download</th></tr>
      <tr><td>1</td><td><h6>Bid Number: GEM/2026/B/8399001</h6><i><font size="1">Last Updated on: 2026-12-12 10:15:00</font></i></td>
          <td><h6><b>Syringe Infusion Pump and Volumetric Infusion Pump for Biomedical Lab</b></h6></td>
          <td><a href=/upload/PurchaseTender/GeM-Bidding-SyringePump.pdf>Click here</a></td></tr>
    </table>
    """
    notices = parse_csio_listing(html, PageSpec("purchase-tenders", 1, CSIO_LISTING_URL))
    assert len(notices) == 1
    assert notices[0]["reference"] == "GEM/2026/B/8399001"
    assert notices[0]["categories"] == ["INFUSION_PUMPS"]
    assert notices[0]["listed_start_date"] == "2026-12-12"


# ---------------------------------------------------------------------------
# 4. IISER Mohali
# ---------------------------------------------------------------------------


def test_iiser_mohali_fixture_listing_and_detail_enrichment():
    notices = parse_iiser_listing(_fixture("new_iiser_mohali_listing.html"), IISER_PAGES[0])
    assert len(notices) == 10
    gem_elec = next(n for n in notices if "electrical material" in n["listing_title"].lower())
    assert gem_elec["listing_category"] == "IWD"
    assert gem_elec["notice_url"].startswith("https://web.iisermohali.ac.in/noticeportal/tender-invitation/")

    enrich_iiser_notice(gem_elec, _fixture("new_iiser_mohali_detail.html"), gem_elec["notice_url"])
    assert gem_elec["listed_start_date"] == "2026-12-07"
    assert gem_elec["url"] == "https://web.iisermohali.ac.in/noticeportal/attachments/article/3230/GeM-Bidding-10267632.pdf"
    assert gem_elec["reference"] == "GeM-Bidding-10267632"
    assert gem_elec["categories"] == []


# ---------------------------------------------------------------------------
# 5. GMC Handwara & 6. GMC Rudrapur
# ---------------------------------------------------------------------------


def test_gmc_handwara_fixture_listing():
    page = PageSpec("tenders", 1, GMC_HANDWARA_URL)
    notices = parse_gmc_handwara_listing(_fixture("new_gmc_handwara_listing.html"), page)
    assert len(notices) == 7
    physio = next(n for n in notices if "Physiology Tender" in n["listing_title"])
    assert physio["url"] == "https://www.gmchandwara.co.in/pdf/Physiology%20Tender.pdf"
    books = next(n for n in notices if "SUPPLY OF BOOKS" in n["listing_title"])
    assert books["categories"] == []


def test_gmc_rudrapur_fixture_listing():
    page = PageSpec("tenders", 1, GMC_RUDRAPUR_URL)
    notices = parse_gmc_rudrapur_listing(_fixture("new_gmc_rudrapur_listing.html"), page)
    assert len(notices) == 1
    assert notices[0]["url"] == "https://www.gmcrudrapur.com/admin/tender/tender_6a8d9f9e3e147.pdf"
    assert notices[0]["listed_end_date"] == "2026-09-09"
    assert notices[0]["categories"] == []  # medical books EOI must not trigger equipment


# ---------------------------------------------------------------------------
# Document Routing via auto_verify_sources
# ---------------------------------------------------------------------------


def test_auto_verify_sources_document_route_and_rejections(monkeypatch):
    monkeypatch.setattr(
        auto_verify_sources,
        "_registered_adapters",
        lambda: {**ADAPTERS, **NEW_HEALTHCARE_ADAPTERS},
    )
    auto_sources = auto_verify_sources.automatic_sources()
    for key in ("becil", "csir-csio", "iiser-mohali", "gmc-handwara", "gmc-rudrapur"):
        assert key in auto_sources
    assert "hscc" not in auto_sources

    # Valid routes for all 5 HTTPS auto-doc adapters
    assert auto_verify_sources.document_route(
        "https://www.becil.com/sites/default/files/2026-12/gem-bidding-10239531.pdf"
    ) == ("https://www.becil.com/sites/default/files/2026-12/gem-bidding-10239531.pdf", "pdf")
    assert auto_verify_sources.document_route(
        "https://www.csio.res.in/upload/PurchaseTender/GeM-Bidding-OxygenPlasmaCleaner.pdf"
    ) == ("https://www.csio.res.in/upload/PurchaseTender/GeM-Bidding-OxygenPlasmaCleaner.pdf", "pdf")
    assert auto_verify_sources.document_route(
        "https://web.iisermohali.ac.in/noticeportal/attachments/article/3230/GeM-Bidding-10267632.pdf"
    ) == ("https://web.iisermohali.ac.in/noticeportal/attachments/article/3230/GeM-Bidding-10267632.pdf", "pdf")
    assert auto_verify_sources.document_route(
        "https://www.gmchandwara.co.in/pdf/Physiology%20Tender.pdf"
    ) == ("https://www.gmchandwara.co.in/pdf/Physiology%20Tender.pdf", "pdf")
    assert auto_verify_sources.document_route(
        "https://www.gmcrudrapur.com/admin/tender/tender_6a8d9f9e3e147.pdf"
    ) == ("https://www.gmcrudrapur.com/admin/tender/tender_6a8d9f9e3e147.pdf", "pdf")

    # HSCC plain HTTP is rejected by HTTPS-only auto_verify_sources, validated by hscc_document_route
    hscc_pdf = "http://hsccltd.co.in/images/tender/Vol01_Section01_NIT_13-11-2026.pdf"
    assert auto_verify_sources.document_route(hscc_pdf) is None
    assert hscc_document_route(hscc_pdf) == (hscc_pdf, "pdf")

    # Strict rejections across all validators
    assert becil_document_route("https://www.becil.com/sites/default/files/2026-10/iso-iec-27001-2022.pdf") is None
    assert becil_document_route("https://www.becil.com/sites/default/files/2026-12/../secret.pdf") is None
    assert becil_document_route("https://evil.example/sites/default/files/2026-12/a.pdf") is None
    assert csio_document_route("https://www.csio.res.in/upload/PurchaseTender/a.pdf?x=1") is None
    assert csio_document_route("https://www.csio.res.in/upload/PDF/other.pdf") is None
    assert iiser_mohali_document_route("https://web.iisermohali.ac.in/noticeportal/attachments/article/abc/a.pdf") is None
    assert gmc_handwara_document_route("https://www.gmchandwara.co.in/pdf/script.php") is None
    assert gmc_rudrapur_document_route("https://www.gmcrudrapur.com/admin/tender/../../etc.pdf") is None


# ---------------------------------------------------------------------------
# Mocked Fetch Flow (Robots Enforcement & Error Handling)
# ---------------------------------------------------------------------------


def test_adapters_check_robots_before_fetch(monkeypatch):
    robots_calls: list[tuple[str, str]] = []

    def fake_check_robots(url, robots_url, **kwargs):
        robots_calls.append((url, robots_url))

    payloads = {
        BECIL_PAGES[0].url: _fixture("new_becil_listing.html").encode(),
        "https://www.becil.com/node/1637": _fixture("new_becil_detail.html").encode(),
        "https://www.becil.com/node/1638": _fixture("new_becil_detail.html").encode(),
        "https://www.becil.com/node/1628": _fixture("new_becil_detail.html").encode(),
        "https://www.becil.com/node/1625": _fixture("new_becil_detail.html").encode(),
        HSCC_LISTING_URL: _fixture("new_hscc_listing.html").encode(),
        CSIO_LISTING_URL: _fixture("new_csir_csio_listing.html").encode(),
        IISER_PAGES[0].url: _fixture("new_iiser_mohali_listing.html").encode(),
        GMC_HANDWARA_URL: _fixture("new_gmc_handwara_listing.html").encode(),
        GMC_RUDRAPUR_URL: _fixture("new_gmc_rudrapur_listing.html").encode(),
    }

    def fake_public_get(url, **kwargs):
        if url in payloads:
            return payloads[url]
        if url.startswith("https://web.iisermohali.ac.in/noticeportal/tender-invitation/"):
            return _fixture("new_iiser_mohali_detail.html").encode()
        raise AssertionError(f"Unexpected URL requested: {url}")

    monkeypatch.setattr(mod, "check_robots", fake_check_robots)
    monkeypatch.setattr(mod, "public_get", fake_public_get)

    for key, adapter in NEW_HEALTHCARE_ADAPTERS.items():
        robots_calls.clear()
        fetched = adapter.fetch(adapter.plan()[0])
        assert len(fetched.data) >= 1, f"Expected >=1 notice for {key}"
        assert len(robots_calls) >= 1, f"Expected check_robots call for {key}"
        assert robots_calls[0][0] == adapter.plan()[0].url

    # Malformed HTML raises PARSE_ERROR (never silent empty list)
    monkeypatch.setattr(mod, "public_get", lambda url, **kw: b"<html><body>No table here</body></html>")
    with pytest.raises(FetchError) as exc:
        NEW_HEALTHCARE_ADAPTERS["csir-csio"].fetch(NEW_HEALTHCARE_ADAPTERS["csir-csio"].plan()[0])
    assert exc.value.error_code == "PARSE_ERROR"
