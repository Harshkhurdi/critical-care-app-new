"""Phase 12 regression tests for newly automatable regional/national adapters, upgrades, and 87-authority coverage."""

import json
import pytest

from critical_app.adapters import bilaspur, hll, listings, regional_institutions, rishikesh
from critical_app.adapters.types import FetchError, PageSpec
from critical_app.database import database_engine
from critical_app.source_requirements import (
    CLASSIFICATIONS,
    REQUIRED,
    discovery_methods,
    read_source_requirements,
    source_audits,
)
from tests.test_foundation import migrate, test_schema  # noqa: F401
from tests.test_hll_adapter import URL as HLL_URL, listing as hll_listing
from tests.test_rishikesh import tender_row as rish_row, tender_table as rish_table


def test_hites_parses_live_schema_enriches_pdfs_and_respects_geo_and_robots(monkeypatch):
    adapter = regional_institutions.HITES_ADAPTER
    page, = adapter.plan()
    assert page.url == regional_institutions.HITES_LISTING_URL

    listing_payload = {
        "status": True,
        "message": "Successfully Fetched",
        "object": [
            {
                "id": "T_ID_VENT_CCHB",
                "tenderNo": "GEM/2026/B/8304209 dated 21-11-2026",
                "name": "Procurement of required ICU Ventilator with Integrated Metabolic Monitoring Under CCHB",
                "tenderDate": 1795219200000,   # 2026-11-21 IST
                "closingDate": 1797811200000,  # 2026-12-21 IST
                "corrigendumDate": 1796083200000,
                "masterDivisionDTO": {"name": "Procurement and Consultancy Division"},
            },
            {
                "id": "T_ID_REWARI",
                "tenderNo": "GEM/2026/B/8358375",
                "name": "Procurement of Defibrillator for AIIMS, Rewari",
                "tenderDate": 1795219200000,
                "closingDate": 1797465600000,
                "corrigendumDate": 0,
                "masterDivisionDTO": {"name": "Biomedical Engineering Division"},
            },
            {
                "id": "T_ID_BHOPAL",
                "tenderNo": "GEM/2026/B/8303644",
                "name": "Procurement of ICU Ventilator for AIIMS Bhopal",
                "tenderDate": 1795219200000,
                "closingDate": 1797206400000,
                "corrigendumDate": 0,
            },
            {
                "id": "T_ID_JAMMU",
                "tenderNo": "GEM/2026/B/8999999",
                "name": "Procurement of Patient Monitor for AIIMS Jammu",
                "tenderDate": 1795219200000,
                "closingDate": 1797206400000,
                "corrigendumDate": 0,
            },
            {
                "id": "T_ID_CORR",
                "tenderNo": "GEM/2026/B/8302151",
                "name": "Corrigendum for Syringe Infusion Pump Under CCHB",
                "tenderDate": 1795219200000,
                "closingDate": 1797811200000,
                "corrigendumDate": 0,
            },
        ],
    }
    file_payload = {
        "status": True,
        "message": "Successfully Fetched",
        "object": [
            {
                "fileName": "Corrigendum 1",
                "fileUrl": "data/HITES/2026/November/ContentDocs/TF_1/corr_1.pdf",
            },
            {
                "fileName": "Tender",
                "fileUrl": "data/HITES/2026/November/ContentDocs/TF_2/8304209_ICU Ventilator.pdf",
            },
            {
                "fileName": "Bad Traversal",
                "fileUrl": "data/HITES/../../etc/passwd.pdf",
            },
        ],
    }

    robots_calls = []
    file_calls = []
    monkeypatch.setattr(regional_institutions, "check_robots", lambda url, rob: robots_calls.append(rob))

    def fake_json_get(url, headers):
        if url == regional_institutions.HITES_LISTING_URL:
            assert headers["type"] == "Tender" and headers["isArchive"] == "0"
            return json.dumps(listing_payload).encode()
        file_calls.append(headers["tenderId"])
        return json.dumps(file_payload).encode()

    monkeypatch.setattr(regional_institutions, "_hites_json_get", fake_json_get)

    with pytest.raises(FetchError) as err:
        adapter.fetch(PageSpec("archive", 2, "https://api.hllhites.com/hites/archive"))
    assert err.value.error_code == "UNSUPPORTED_PAGE"

    fetched = adapter.fetch(page)
    assert robots_calls == [
        "https://hllhites.com/robots.txt",
        "https://api.hllhites.com/robots.txt",
    ]
    # AIIMS Jammu is excluded; Bhopal & Corrigendum are not enriched; CCHB Ventilator & Rewari Defibrillator are enriched.
    assert len(fetched.data) == 4
    assert file_calls == ["T_ID_VENT_CCHB", "T_ID_REWARI"]
    assert "Observed 4 live active tenders (2 enriched with files)." in (fetched.scope_limit or "")

    by_id = {n["listing_notice_id"]: n for n in fetched.data}
    vent = by_id["T_ID_VENT_CCHB"]
    assert vent["reference"] == "GEM/2026/B/8304209"
    assert vent["categories"] == ["VENTILATORS"]
    assert vent["listed_start_date"] == "2026-11-21"
    assert vent["listed_end_date"] == "2026-12-21"
    assert vent["listed_corrigendum_date"] is not None
    assert vent["url"] == "https://api.hllhites.com/data/HITES/2026/November/ContentDocs/TF_2/8304209_ICU%20Ventilator.pdf"
    assert len(vent["linked_notices"]) == 1
    assert vent["linked_notices"][0]["label"] == "Corrigendum 1"
    assert vent["unreviewed_related_count"] == 1  # traversal link rejected safely

    rewari = by_id["T_ID_REWARI"]
    assert rewari["categories"] == ["DEFIBRILLATORS"]
    assert by_id["T_ID_BHOPAL"]["categories"] == []
    assert by_id["T_ID_CORR"]["kind"] == "supplemental"
    assert by_id["T_ID_CORR"]["categories"] == []


def test_aims_mohali_parses_django_dates_first_party_pdfs_and_rejects_bad_headers():
    adapter = regional_institutions.AIMS_MOHALI_ADAPTER
    page, = adapter.plan()
    assert regional_institutions.parse_django_date("Dec. 2, 2026") == "2026-12-02"
    assert regional_institutions.parse_django_date("Sept. 17, 2024") == "2024-09-17"
    assert regional_institutions.parse_django_date("June 12, 2026") == "2026-06-12"
    assert regional_institutions.parse_django_date("invalid") is None

    html = """
    <table class="table table-hover table-bordered table-striped">
      <tr><th>SNo</th><th>Titles</th><th>Date</th><th>Documents</th></tr>
      <tr><td>1</td><td>Procurement of ICU Ventilators GEM/2026/B/8399111</td><td>Dec. 2, 2026</td>
          <td><a href="/media/documents/vent_bid.pdf">PDF</a></td></tr>
      <tr><td>2</td><td>Corrigendum</td><td>Nov. 25, 2026</td>
          <td><a href="/media/documents/Corrigendum_.pdf">PDF</a></td></tr>
      <tr><td>3</td><td>Auction of condemned scrap</td><td>Oct. 8, 2024</td>
          <td><a href="/media/documents/Auction.pdf">PDF</a></td></tr>
      <tr><td>4</td><td>E-tenders</td><td>Aug. 2, 2021</td><td></td></tr>
      <tr><td>5</td><td>Supply of Multipara Patient Monitors</td><td>Sept. 9, 2026</td>
          <td><a href="https://evil.invalid/bad.pdf">Ext</a></td></tr>
    </table>
    """
    notices = regional_institutions.parse_aims_mohali(html, page)
    assert len(notices) == 5
    assert notices[0]["reference"] == "GEM/2026/B/8399111"
    assert notices[0]["categories"] == ["VENTILATORS"]
    assert notices[0]["listed_start_date"] == "2026-12-02"
    assert "listed_end_date" not in notices[0]
    assert notices[0]["url"] == "https://aimsmohali.punjab.gov.in/media/documents/vent_bid.pdf"
    assert notices[1]["kind"] == "supplemental"
    assert notices[2]["categories"] == []
    assert notices[3]["url"] == page.url
    assert notices[4]["unreviewed_related_count"] == 1
    assert notices[4]["categories"] == []  # no verified first-party PDF

    with pytest.raises(ValueError, match="headers changed"):
        regional_institutions.parse_aims_mohali(html.replace("Documents", "Files"), page)


def test_aimss_chamiana_parses_cards_deduplicates_links_and_flags_cancellations():
    adapter = regional_institutions.AIMSS_ADAPTER
    page, = adapter.plan()
    html = """
    <div class="tender-container">
      <div class="tender-card">
        <h2 class="tender-card-title">Procurement of Biphasic Defibrillator for Cardiology Deptt. AIMSS Shimla</h2>
        <p>Ref 2026_AIMS_151001_1</p>
        <div class="tender-actions">
          <a href="tender/tender_abc123.pdf" class="btn download">Download</a>
          <a href="tender/tender_abc123.pdf" class="btn view">View Online</a>
        </div>
      </div>
      <div class="tender-card">
        <h2 class="tender-card-title">Tender cancellation intimation of Spy Glass Digital Controller</h2>
        <p>Cancellation</p>
        <div class="tender-actions">
          <a href="tender/tender_cancel.pdf" class="btn download">Download</a>
        </div>
      </div>
      <div class="tender-card">
        <h2 class="tender-card-title">E-tenders are invited for carriage/transportation of goods and labour services</h2>
        <div class="tender-actions">
          <a href="tender/tender_trans.pdf" class="btn download">Download</a>
        </div>
      </div>
    </div>
    """
    notices = regional_institutions.parse_aimss(html, page)
    assert len(notices) == 3
    assert notices[0]["categories"] == ["DEFIBRILLATORS"]
    assert notices[0]["reference"] == "2026_AIMS_151001_1"
    assert notices[0]["url"] == "https://aimsschamiana.edu.in/tender/tender_abc123.pdf"
    assert notices[0]["linked_notices"] == []  # duplicate Download/View Online collapsed
    assert notices[1]["kind"] == "supplemental"
    assert notices[2]["categories"] == []

    with pytest.raises(ValueError, match="No tender cards"):
        regional_institutions.parse_aimss("<html><body>No cards</body></html>", page)


def test_rpgmc_tanda_parses_table_upgrades_http_handles_double_dot_filename_and_blocks_traversal():
    adapter = regional_institutions.RPGMC_TANDA_ADAPTER
    page, = adapter.plan()
    html = """
    <table>
      <tr><th>Date</th><th>Details</th></tr>
      <tr><td>20.06.2026</td><td><a href="https://rpgmc.ac.in/wp-content/uploads/2026/06/carm-notice.pdf">Proposal for the purchase of C-Arm Imaging System</a></td></tr>
      <tr><td>16.03.2023</td><td><a href="http://rpgmc.ac.in/wp-content/uploads/2023/03/Invitation-for-limited-tender-of-electrical-items..pdf">Invitation for limited tender of electrical items.</a></td></tr>
      <tr><td>21.08.2026</td><td><a href="https://rpgmc.ac.in/wp-content/uploads/2026/08/Tender.pdf">Tender for sale of various type of condemned store articles.</a></td></tr>
      <tr><td>04.08.2022</td><td><a href="http://rpgmc.ac.in/wp-content/uploads/2022/08/ventilator.docx">Procurement of Ventilator (DOCX only)</a></td></tr>
      <tr><td>01.01.2026</td><td><a href="https://rpgmc.ac.in/wp-content/uploads/2026/01/../../bad.pdf">Traversal attempt</a></td></tr>
    </table>
    """
    notices = regional_institutions.parse_rpgmc_tanda(html, page)
    assert len(notices) == 5
    assert notices[0]["categories"] == ["C_ARM"]
    assert notices[0]["listed_start_date"] == "2026-06-20"
    assert notices[0]["url"] == "https://rpgmc.ac.in/wp-content/uploads/2026/06/carm-notice.pdf"
    # Legacy http:// link upgraded to https:// and harmless '..pdf' filename allowed
    assert notices[1]["url"] == "https://rpgmc.ac.in/wp-content/uploads/2023/03/Invitation-for-limited-tender-of-electrical-items..pdf"
    assert notices[2]["categories"] == []  # condemned scrap excluded
    assert notices[3]["categories"] == []  # non-PDF docx not treated as usable primary PDF
    assert notices[4]["url"] == page.url and notices[4]["unreviewed_related_count"] == 1  # traversal blocked


def test_hll_rishikesh_and_bilaspur_phase12_upgrades(monkeypatch):
    # HLL expanded regional institution aliases
    for title in (
        "Supply of Medical Equipments for AIMSS Chamiana",
        "Procurement of Hospital Equipments for PILBS Mohali",
        "Supply of ICU Equipments for BBMB Hospital Nangal",
        "Supply of Critical Care Equipments for MAMC Agroha",
    ):
        html = hll_listing(title=title, url=HLL_URL, serial=1, reference="HLL/TEST/2026/01")
        notice, = hll.parse_listing(html, hll.PAGES[0])
        assert notice.get("potential_medical") is True, f"Missed alias in: {title}"

    # AIIMS Rishikesh Kichha satellite tagging, comma-stripped GeM ref, and scope_limit
    rish_adapter = rishikesh.RishikeshAdapter()
    rish_page, = rish_adapter.plan()
    html = rish_table(rish_row(
        "GEM/2026/B/8005002,",
        '<a href="/images/upload_documents/pump.pdf">Procurement of Syringe Infusion Pump for Kichha Satellite Centre</a>',
        "26-10-2026", "10-11-2026",
    ))
    monkeypatch.setattr(listings, "check_robots", lambda *_: None)
    monkeypatch.setattr(listings, "public_get", lambda *_, **__: html.encode())
    fetched_rish = rish_adapter.fetch(rish_page)
    assert "Kichha Satellite Centre" in (fetched_rish.scope_limit or "")
    n, = fetched_rish.data
    assert n["reference"] == "GEM/2026/B/8005002"
    assert n["listing_satellite"] == "aiims-kichha"
    assert n["categories"] == ["INFUSION_PUMPS"]

    # AIIMS Bilaspur fetch attaches scope_limit
    bil_adapter = bilaspur.BilaspurAdapter()
    bil_page, = bil_adapter.plan()[:1]
    bil_html = (
        '<table id="procurementTable">'
        "<tr><th>S.No.</th><th>Reference No.</th><th>Title</th><th>Pre Bid Date</th><th>Start Date</th>"
        "<th>End Date</th><th>Extend Date</th><th>Related Document</th><th>Remarks</th></tr>"
        '<tr><td>1</td><td>GEM/2026/B/8311111</td><td>Supply of Defibrillators</td><td>-</td>'
        '<td>01-12-2026</td><td>15-12-2026</td><td>-</td>'
        '<td><a href="/sites/default/files/defib.pdf">PDF</a></td><td></td></tr></table>'
    )
    monkeypatch.setattr(listings, "public_get", lambda *_, **__: bil_html.encode())
    fetched_bil = bil_adapter.fetch(bil_page)
    assert fetched_bil.scope_limit == bil_adapter.scope


def test_phase12_87_requirement_matrix_and_dec6_audit_integrity(test_schema):
    migrate()
    assert set(regional_institutions.REGIONAL_ADAPTERS) == {"hites", "aims-mohali", "aimss", "rpgmc-tanda"}
    assert sum(len(entries) for entries in REQUIRED.values()) == 93

    for key in ("hites", "aims-mohali", "aimss", "rpgmc-tanda", "aiims-rishikesh"):
        methods = discovery_methods(key)
        assert methods and methods != ["Reviewed institutional listing"]

    audits = source_audits()
    for key in ("hites", "aims-mohali", "aimss", "rpgmc-tanda", "hll", "icmr", "gmc-patiala", "nhm-punjab", "skims"):
        assert audits[key]["classification"] == "automated_partial"
        assert audits[key]["checked_date"] == "2026-12-06"

    for key in ("pilbs-mohali", "aiims-bathinda", "bps-gmc"):
        assert audits[key]["classification"] == "automated_partial"
        assert audits[key]["checked_date"] == "2026-12-13"

    for key in ("tmc", "hbch-punjab"):
        assert audits[key]["classification"] == "blocked_by_portal"
        assert audits[key]["checked_date"] == "2026-12-14"

    assert audits["bbmb-nangal"]["classification"] == "temporarily_unavailable"
    assert audits["bbmb-nangal"]["checked_date"] == "2026-12-14"

    for key in ("esic", "esic-baddi", "esic-rudrapur", "mamc-agroha", "phsc"):
        assert audits[key]["classification"] == "automated_partial"
        assert audits[key]["checked_date"] == "2026-12-14"

    assert audits["ireps"]["classification"] == "manual_only"
    assert audits["ireps"]["checked_date"] == "2026-12-06"
    assert audits["defence-eproc"]["classification"] == "blocked_by_portal"
    assert audits["defence-eproc"]["coverage_mode"] == "interactive_handoff"
    assert audits["defence-eproc"]["checked_date"] == "2026-12-14"
    assert audits["hmscl"]["classification"] == "shared_publication"
    assert audits["hmscl"]["shared_with"] == "haryana-etenders"

    assert audits["gmsh-sector16"]["classification"] == "temporarily_unavailable"
    assert audits["gmsh-sector16"]["checked_date"] == "2026-12-13"

    with database_engine().begin() as conn:
        matrix = read_source_requirements(conn)
    rows = {row["key"]: row for row in matrix["rows"]}
    assert len(rows) == 93
    assert all(row["classification"] in CLASSIFICATIONS for row in rows.values())
    assert rows["pilbs-mohali"]["classification"] == "automated_partial"
    assert rows["bbmb-nangal"]["classification"] == "temporarily_unavailable"
    assert rows["mamc-agroha"]["classification"] == "automated_partial"
    assert rows["esic-baddi"]["classification"] == "automated_partial"
    assert rows["esic-rudrapur"]["classification"] == "automated_partial"
    assert rows["hites"]["classification"] == "automated_partial"
    assert rows["aims-mohali"]["classification"] == "automated_partial"
    assert rows["aimss"]["classification"] == "automated_partial"
    assert rows["rpgmc-tanda"]["classification"] == "automated_partial"
