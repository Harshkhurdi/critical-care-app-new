"""Deterministic fixture and coverage tests for Wave 3 Uttarakhand & HP remediation."""

from pathlib import Path
import pytest

from critical_app.adapters import nic_organisations as orgs
from critical_app.adapters.types import PageSpec
from critical_app.adapters.uttarakhand_and_hp import (
    GMC_ALMORA_ADAPTER,
    GMC_SRINAGAR_GARHWAL_ADAPTER,
    UK_DME_ADAPTER,
    UTTARAKHAND_HP_ADAPTERS,
    gmc_almora_document_route,
    parse_gmc_almora,
    parse_uk_dme,
    parse_vcsg_srinagar,
    uk_dme_document_route,
    vcsg_srinagar_document_route,
)

FIXTURES = Path(__file__).parent / "fixtures"


# =============================================================================
# 1. Registry & Auto-Document Contract
# =============================================================================


def test_uttarakhand_hp_adapters_export_and_auto_document_contract():
    assert set(UTTARAKHAND_HP_ADAPTERS) == {
        "uttarakhand-medical-education",
        "gmc-almora",
        "gmc-srinagar-garhwal",
    }
    for key, adapter in UTTARAKHAND_HP_ADAPTERS.items():
        assert adapter.source == key
        assert adapter.auto_documents is True
        assert adapter.document_hosts
        assert callable(getattr(adapter, "document_route", None))
        assert adapter.plan()
        assert all(adapter.accepts_page(p) for p in adapter.plan())


# =============================================================================
# 2. Uttarakhand Medical Education (S3WaaS Active + Archive)
# =============================================================================


def test_uk_dme_parses_live_active_and_archive_fixtures():
    active_page = UK_DME_ADAPTER.plan()[0]
    archive_page = UK_DME_ADAPTER.plan_deep()[1]
    assert len(UK_DME_ADAPTER.plan()) == 1
    assert len(UK_DME_ADAPTER.plan_deep()) == 2

    active_html = (FIXTURES / "wave3_uk_dme_active.html").read_text(encoding="utf-8")
    active = parse_uk_dme(active_html, active_page)
    assert len(active) == 1
    row = active[0]
    assert row["listing_section"] == "active"
    assert row["listed_start_date"] == "2026-12-07"
    assert row["listed_end_date"] == "2027-01-07"
    assert row["url"] == "https://cdnbbsr.s3waas.gov.in/s37e05d6f828574fbc975a896b25bb011e/uploads/2026/12/202612071310082751.pdf"
    assert row["categories"] == []
    assert not row.get("potential_medical")

    archive_html = (FIXTURES / "wave3_uk_dme_archive.html").read_text(encoding="utf-8")
    archived = parse_uk_dme(archive_html, archive_page)
    assert len(archived) == 6
    assert all(item["listing_section"] == "archive" for item in archived)
    assert all(item["url"].startswith("https://cdnbbsr.s3waas.gov.in/s37e05d6f828574fbc975a896b25bb011e/uploads/") for item in archived)
    # Row 4 (Legal Consultant empanelment at GMC Haldwani) has a secondary amendment PDF link.
    haldwani_legal = next(item for item in archived if "Legal Consultant" in item["listing_title"])
    assert len(haldwani_legal["linked_notices"]) == 1
    assert "Amendment notice" in haldwani_legal["linked_notices"][0]["label"]


def test_uk_dme_equipment_classification_empty_category_and_tamper_guards():
    page = UK_DME_ADAPTER.plan()[0]
    synthetic = """
    <html><body><main>
    <table class="data-table-1">
      <thead><tr><th>Sr. No.</th><th>Title</th><th>Description</th><th>Start Date</th><th>End Date</th><th>File</th></tr></thead>
      <tbody>
        <tr>
          <td>1</td>
          <td>Supply of ICU Ventilators and Biphasic Defibrillators (GEM/2026/B/9876543)</td>
          <td>Critical care procurement for state medical colleges</td>
          <td>10/12/2026</td><td>30/12/2026</td>
          <td><a href="https://cdnbbsr.s3waas.gov.in/s37e05d6f828574fbc975a896b25bb011e/uploads/2026/12/icu_vent.pdf">View</a></td>
        </tr>
        <tr>
          <td>2</td>
          <td>Corrigendum for ICU Ventilators Tender</td>
          <td>Extension of closing date</td>
          <td>12/12/2026</td><td>05/01/2027</td>
          <td><a href="https://cdnbbsr.s3waas.gov.in/s37e05d6f828574fbc975a896b25bb011e/uploads/2026/12/corr.pdf">View</a></td>
        </tr>
        <tr>
          <td>3</td>
          <td>AMC of existing ICU Ventilators</td>
          <td>Annual maintenance service only</td>
          <td>12/12/2026</td><td>28/12/2026</td>
          <td><a href="https://cdnbbsr.s3waas.gov.in/s37e05d6f828574fbc975a896b25bb011e/uploads/2026/12/amc.pdf">View</a></td>
        </tr>
      </tbody>
    </table></main></body></html>
    """
    notices = parse_uk_dme(synthetic, page)
    assert len(notices) == 3
    assert notices[0]["categories"] == ["VENTILATORS", "DEFIBRILLATORS"]
    assert notices[0]["reference"] == "GEM/2026/B/9876543"
    assert notices[0]["listed_start_date"] == "2026-12-10"
    assert notices[0]["listed_end_date"] == "2026-12-30"
    assert notices[1]["kind"] == "supplemental"
    assert notices[1]["categories"] == []
    assert notices[2]["categories"] == []

    # Graceful empty S3WaaS category state
    assert parse_uk_dme("<main><p>Sorry, no notice matched this category.</p></main>", page) == []

    # Missing table without empty-category notice must fail loudly
    with pytest.raises(ValueError, match="missing"):
        parse_uk_dme("<main><p>Unexpected layout</p></main>", page)


def test_uk_dme_document_route_enforces_bucket_pinning_and_https():
    valid = "https://cdnbbsr.s3waas.gov.in/s37e05d6f828574fbc975a896b25bb011e/uploads/2026/12/202612071310082751.pdf"
    assert uk_dme_document_route(valid) == (valid, "pdf")
    assert UK_DME_ADAPTER.document_route(valid) == (valid, "pdf")

    rejected = (
        # Haryana Health S3WaaS bucket must never match UK DME's router
        "https://cdnbbsr.s3waas.gov.in/s31177967c7957072da3dc1db4ceb30e7a/uploads/2026/12/file.pdf",
        "http://cdnbbsr.s3waas.gov.in/s37e05d6f828574fbc975a896b25bb011e/uploads/2026/12/file.pdf",
        "https://cdnbbsr.s3waas.gov.in/s37e05d6f828574fbc975a896b25bb011e/uploads/2026/12/../secret.pdf",
        "https://cdnbbsr.s3waas.gov.in/s37e05d6f828574fbc975a896b25bb011e/uploads/2026/12/file.pdf?token=1",
        "https://cdnbbsr.s3waas.gov.in/s37e05d6f828574fbc975a896b25bb011e/uploads/2026/12/file.exe",
        "https://evil.example/s37e05d6f828574fbc975a896b25bb011e/uploads/2026/12/file.pdf",
    )
    for bad in rejected:
        assert uk_dme_document_route(bad) is None


# =============================================================================
# 3. GMC Almora (SSJGIMSR Almora)
# =============================================================================


def test_gmc_almora_parses_live_fixture_and_classifies_equipment():
    page = GMC_ALMORA_ADAPTER.plan()[0]
    html = (FIXTURES / "wave3_gmc_almora_tenders.html").read_text(encoding="utf-8")
    notices = parse_gmc_almora(html, page)
    assert len(notices) == 1
    row = notices[0]
    assert "Central Library" in row["listing_title"]
    assert row["listed_end_date"] == "2026-12-10"
    assert row["url"] == "https://ssjgimsralmora.org/assets/admin/uploads/Experession_of_Interest_Medical_Books.pdf"
    assert row["categories"] == []

    synthetic = """
    <div class="cms-content-body clearfix">
      <p><a href="http://www.ssjgimsralmora.org/assets/admin/uploads/NIT_Multipara_Monitor.pdf">
         Tender for Multipara Patient Monitor and Syringe Infusion Pump till 28.12.2026</a></p>
      <p><a href="https://ssjgimsralmora.org/assets/admin/uploads/Corrigendum_Monitor.pdf">
         Corrigendum for Multipara Patient Monitor Tender</a></p>
    </div>
    """
    parsed = parse_gmc_almora(synthetic, page)
    assert len(parsed) == 2
    assert parsed[0]["url"] == "https://ssjgimsralmora.org/assets/admin/uploads/NIT_Multipara_Monitor.pdf"
    assert parsed[0]["categories"] == ["PATIENT_MONITORS", "INFUSION_PUMPS"]
    assert parsed[0]["listed_end_date"] == "2026-12-28"
    assert parsed[1]["kind"] == "supplemental"
    assert parsed[1]["categories"] == []

    with pytest.raises(ValueError, match="missing"):
        parse_gmc_almora("<div>No tenders block</div>", page)


def test_gmc_almora_document_route_validation():
    assert gmc_almora_document_route(
        "https://ssjgimsralmora.org/assets/admin/uploads/NIT_2026.pdf"
    ) == ("https://ssjgimsralmora.org/assets/admin/uploads/NIT_2026.pdf", "pdf")
    # Normalizes same-host http links from legacy CMS hrefs to canonical https
    assert GMC_ALMORA_ADAPTER.document_route(
        "http://www.ssjgimsralmora.org/assets/admin/uploads/NIT_2026.docx"
    ) == ("https://ssjgimsralmora.org/assets/admin/uploads/NIT_2026.docx", "docx")
    for bad in (
        "https://ssjgimsralmora.org/other/NIT_2026.pdf",
        "https://ssjgimsralmora.org/assets/admin/uploads/sub/NIT.pdf",
        "https://ssjgimsralmora.org/assets/admin/uploads/NIT.pdf?x=1",
        "https://evil.example/assets/admin/uploads/NIT.pdf",
    ):
        assert gmc_almora_document_route(bad) is None


# =============================================================================
# 4. GMC Srinagar Garhwal (VCSG Recent Updates Board)
# =============================================================================


def test_vcsg_srinagar_parses_live_fixture_and_classifies_equipment():
    page = GMC_SRINAGAR_GARHWAL_ADAPTER.plan()[0]
    html = (FIXTURES / "wave3_vcsg_srinagar_updates.html").read_text(encoding="utf-8")
    notices = parse_vcsg_srinagar(html, page)
    assert len(notices) == 16
    assert any("Quotation for temporary construction of Canteen" in n["listing_title"] for n in notices)
    assert any("Medicine Rate Contract List" in n["listing_title"] for n in notices)
    # Non-equipment academic, canteen, and furniture repair notices must not produce equipment candidates
    assert all(n["categories"] == [] for n in notices)
    assert all(not n.get("potential_medical") for n in notices)
    assert all(n["url"].startswith("https://vcsgsrinagar.org/p-contents/uploads/") for n in notices)

    synthetic = """
    <ul class="list-group list-group-flush">
      <li class="list-group-item">
        <a href="https://vcsgsrinagar.org/p-contents/uploads/TenderCArm2026.pdf">
          e-Tender for Mobile C-Arm Imaging System (2026_VCSG_112233_1) last date 31-12-2026
        </a>
      </li>
      <li class="list-group-item">
        <a href="https://vcsgsrinagar.org/p-contents/uploads/FurnitureRepair.pdf">
          Quotation for Repair of Hospital Furniture Items
        </a>
      </li>
    </ul>
    """
    parsed = parse_vcsg_srinagar(synthetic, page)
    assert len(parsed) == 2
    assert parsed[0]["categories"] == ["C_ARM"]
    assert parsed[0]["reference"] == "2026_VCSG_112233_1"
    assert parsed[0]["listed_end_date"] == "2026-12-31"
    assert parsed[1]["categories"] == []

    with pytest.raises(ValueError, match="missing or empty"):
        parse_vcsg_srinagar("<div>No board</div>", page)


def test_vcsg_srinagar_document_route_validation():
    valid = "https://vcsgsrinagar.org/p-contents/uploads/xBOY9ruSL354IPKsq7EynCglv.pdf"
    assert vcsg_srinagar_document_route(valid) == (valid, "pdf")
    assert GMC_SRINAGAR_GARHWAL_ADAPTER.document_route(valid) == (valid, "pdf")
    for bad in (
        "http://vcsgsrinagar.org/p-contents/uploads/x.pdf",
        "https://vcsgsrinagar.org/other/x.pdf",
        "https://vcsgsrinagar.org/p-contents/uploads/../secret.pdf",
        "https://vcsgsrinagar.org/p-contents/uploads/x.pdf#page=1",
        "https://evil.example/p-contents/uploads/x.pdf",
    ):
        assert vcsg_srinagar_document_route(bad) is None


# =============================================================================
# 5. NIC Organisation Coverage for All 14 Remediated Authorities + BBMB
# =============================================================================


def test_nic_organisations_cover_all_remediated_uttarakhand_hp_haryana_and_bbmb_authorities():
    uk_orgs = dict(orgs.ORGANISATIONS["uttarakhand-etenders"])
    for key in (
        "medical-education",
        "medical-health",
        "nhm",
        "gmc-doon",
        "gmc-haldwani",
        "gmc-almora",
        "gmc-srinagar-garhwal",
        "hnbumu",
    ):
        assert key in uk_orgs, f"Missing uttarakhand-etenders org key: {key}"

    hp_orgs = dict(orgs.ORGANISATIONS["hp-etenders"])
    for key in (
        "medical-education",
        "medical-services",
        "nhm-himachal",
        "gmc-nahan",
        "gmc-hamirpur",
        "slbsgmch-nerchowk",
    ):
        assert key in hp_orgs, f"Missing hp-etenders org key: {key}"

    hry_orgs = dict(orgs.ORGANISATIONS["haryana-etenders"])
    assert "hmscl" in hry_orgs
    assert "medical-education" in hry_orgs

    cppp_orgs = dict(orgs.ORGANISATIONS["cppp"])
    assert cppp_orgs["bbmb"] == "Bhakra Beas Management Board"

    # Preserve historical HP & UK ordinals (200..202 for HP, 200..205 for UK)
    hp_pages = orgs.organisation_pages("hp-etenders", "https://hptenders.gov.in/nicgep/app")
    assert [p.key for p in hp_pages[:3]] == [
        "organisation:medical-education",
        "organisation:medical-services",
        "organisation:health-department",
    ]
    assert [p.number for p in hp_pages[:3]] == [200, 201, 202]

    uk_pages = orgs.organisation_pages("uttarakhand-etenders", "https://uktenders.gov.in/nicgep/app")
    assert [p.key for p in uk_pages[:6]] == [
        "organisation:base-hospital-kotdwar",
        "organisation:nhm",
        "organisation:medical-health",
        "organisation:gmc-haldwani",
        "organisation:gmc-rudrapur",
        "organisation:gmc-doon",
    ]
    assert [p.number for p in uk_pages[:6]] == [200, 201, 202, 203, 204, 205]

    # Verify alias matching works cleanly on variant NIC organisation labels
    href = (
        "/nicgep/app?component=%24DirectLink_1&page=FrontEndTendersByOrganisation"
        "&service=direct&session=T&sp=STestToken%3D"
    )
    alias_html = (
        '<table id="table">'
        '<tr><td>S.No</td><td>Organisation Name</td><td>Tender Count</td></tr>'
        f'<tr><td>1</td><td>Himachal Pradesh Medical Services Corporation Ltd.</td><td><a href="{href}">4</a></td></tr>'
        '</table>'
    )
    matched = orgs.organisation_link_with_label(
        alias_html,
        "https://hptenders.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=page",
        hp_orgs["medical-services"],
        aliases=orgs.ORGANISATION_ALIASES[("hp-etenders", "medical-services")],
    )
    assert matched is not None
    assert matched[1] == 4
    assert matched[2] == "Himachal Pradesh Medical Services Corporation Ltd."
