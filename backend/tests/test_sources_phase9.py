"""Phase 9 regression tests for upgraded adapters, source audit taxonomy, and discovery fixes."""

from email.message import Message
from io import BytesIO
from urllib.error import HTTPError

import pytest
from sqlalchemy import text

from critical_app.adapters import ADAPTERS, FetchError, PageSpec, hll, listings, nic_organisations, public_http, punjab_institutions, skims
from critical_app.adapters.types import FetchedPage
from critical_app.database import database_engine
from critical_app.source_requirements import CLASSIFICATIONS, read_source_requirements, source_audits
from tests.test_foundation import migrate, test_schema  # noqa: F401
from tests.test_hll_adapter import FILE, HOST, REFERENCE, TITLE, TOKEN, URL, detail, listing, table
from tests.test_skims_adapter import CANDIDATE, CATEGORY, listing as skims_listing


def test_hll_phase9_six_pages_relative_urls_and_parsed_ist_dates():
    assert len(hll.PAGES) == 6
    assert hll.ADAPTER.plan() == [hll.PAGES[0]]
    assert hll.ADAPTER.plan_deep() == list(hll.PAGES)
    assert hll.PAGES[4].key == "tenders-5" and hll.PAGES[5].key == "tenders-6"

    rel_detail = "/tender/view/reference/" + TOKEN
    rel_file = "/file/download/reference/" + TOKEN
    rel_title = "Supply and Installation of ICU & Operating Theatre Equipment for Doda District"
    html = listing(title=rel_title, url=rel_detail, serial=61, reference="GEM/2026/B/8315522")
    notice, = hll.parse_listing(html, hll.PAGES[4])
    assert notice["notice_url"] == URL
    assert notice["potential_medical"] is True and notice["categories"] == []
    assert notice["reference"] == "GEM/2026/B/8315522"

    detail_html = (
        table(("Basic Details",), (("Tender ID:", "12593"), ("Tender Title:", rel_title), ("Tender Reference Number:", "GEM/2026/B/8315522")))
        + table(("Dates:",), (("ePublished Date", "25-11-2026 06:00 PM"),
                              ("Bid Submission Closing Date", "09-12-2026 05:00 PM"),
                              ("Bid Opening Date", "09-12-2026 05:30 PM")))
        + table(("Documents",), (("Tender details", "140 Kb", f'<a href="{rel_file}">Download</a>'),))
    )
    hll.enrich_notice(notice, detail_html)
    assert notice["url"] == FILE
    assert notice["listed_start_date"] == "2026-11-25"
    assert notice["listed_end_date"] == "2026-12-09"
    assert notice["listed_closing"] == "2026-12-09T17:00:00+05:30"


def test_punjab_institutions_handles_nbsp_and_patiala_jpeg():
    nbsp_url = "https://nhm.punjab.gov.in/advertisements/tenders/Reply to queries for eligible\xa0bidders.pdf"
    route = punjab_institutions.document_route(nbsp_url)
    assert route is not None
    assert route[1] == "pdf"
    assert "%C2%A0" in route[0]

    jpeg_url = "https://tenders.gmcpatiala.edu.in/uploads/AMC of machine.jpeg"
    route_jpeg = punjab_institutions.document_route(jpeg_url)
    assert route_jpeg == ("https://tenders.gmcpatiala.edu.in/uploads/AMC%20of%20machine.jpeg", "jpeg")

    # Control characters remain strictly rejected.
    assert punjab_institutions.document_route("https://nhm.punjab.gov.in/advertisements/tenders/bad\nname.pdf") is None


def test_skims_accepts_partial_final_page_and_rejects_truncated_middle_page():
    rows = "".join(
        f'<tr class="sectiontableentry1"><td>{i}</td><td>'
        f'<a href="{CATEGORY}/{10000 + i}-notice.html">Supply of ventilators {i}</a></td><td>12</td></tr>'
        for i in range(41, 46)
    )
    final_html = (
        '<form name="adminForm"><table><tr><td><table><tr><td>Filter</td></tr></table></td></tr>'
        "<tr><td>#</td><td>Article Title</td><td>Hits</td></tr>"
        f"{rows}<tr><td> </td></tr><tr><td>Pages</td></tr><tr><td>Page 3 of 3</td></tr>"
        "</table></form>"
    )
    third = skims.ARCHIVE_PAGES[3]
    notices = skims.parse_listing(final_html, third)
    assert len(notices) == 5
    with pytest.raises(ValueError, match="twenty rows"):
        skims.parse_listing(final_html.replace("Page 3 of 3", "Page 3 of 43"), third)


def test_public_http_identifies_nic_announcement_maintenance_redirect():
    headers = Message()
    headers["Location"] = "https://hptenders.gov.in/Announcement.html"

    class MaintenanceOpener:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, 302, "Found", headers, BytesIO())

    with pytest.raises(FetchError) as exc:
        public_http.public_get("https://hptenders.gov.in/nicgep/app", content_type="text/html", limit=1024, opener=MaintenanceOpener())
    assert exc.value.error_code == "REDIRECT_DISALLOWED"
    assert exc.value.http_status == 302
    assert "Announcement.html" in str(exc.value)


def test_nic_organisations_includes_gmc_doon_preserving_existing_ordinals():
    uk_pages = nic_organisations.organisation_pages("uttarakhand-etenders", "https://uktenders.gov.in/nicgep/app")
    assert [(p.key, p.number) for p in uk_pages[:5]] == [
        ("organisation:base-hospital-kotdwar", 200),
        ("organisation:nhm", 201),
        ("organisation:medical-health", 202),
        ("organisation:gmc-haldwani", 203),
        ("organisation:gmc-rudrapur", 204),
    ]
    assert uk_pages[5].key == "organisation:gmc-doon"
    assert uk_pages[5].number == 205
    assert ADAPTERS["uttarakhand-etenders"].accepts_page(uk_pages[5])


def test_listings_volumetric_subtype_and_strict_exclusions():
    assert listings.matches_for("Volumetric Pump") == ["INFUSION_PUMPS"]
    assert listings.matches_for("Volumetric Infusion Pump (Q2)") == ["INFUSION_PUMPS"]
    assert listings.matches_for("Syringe Infusion Pump (Q2)") == ["INFUSION_PUMPS"]
    assert listings.infusion_pump_subtype("Syringe Pump") == "syringe"
    assert listings.infusion_pump_subtype("Volumetric Infusion Pump") == "volumetric"
    assert listings.infusion_pump_subtype("Syringe Pump and Volumetric Infusion Pump") == "combined"
    assert listings.infusion_pump_subtype("Infusion Pump") == "generic"
    assert listings.infusion_pump_subtype("Syringe Pump Tubing") is None

    # Central monitoring stations & non-device accessories are excluded from matches_for().
    for excluded in (
        "Central Monitoring Station",
        "Central Patient Monitoring System",
        "AED Replacement Pads",
        "Defibrillator Battery",
        "Ventilator Circuit and Breathing Filters",
        "C-Arm Compatible OT Table",
        "Patient Monitor Simulator Machine",
        "Multipara Monitor Display 12.1 with Connector",
        "Industrial Roof Ventilator",
        "Vet Multipara Monitor",
        "Cardiac Implantable Defibrillator",
        "Syringe Pump Extension Tubing",
    ):
        assert listings.matches_for(excluded) == [], f"Unexpectedly matched: {excluded}"

    # Valid devices bundled with standard accessories remain matched.
    assert listings.matches_for("AED with pads") == ["DEFIBRILLATORS"]
    assert listings.matches_for("Patient Monitor with Central Monitoring Station") == ["PATIENT_MONITORS"]
    assert listings.matches_for("ICU Ventilator with standard circuits") == ["VENTILATORS"]


def test_rishikesh_deduplicates_against_canonical_gem_without_merging_conflicting_mirrors(test_schema):
    migrate()
    gem_adapter = ADAPTERS["gem"]
    rishikesh_adapter = ADAPTERS["aiims-rishikesh"]
    gem_page = gem_adapter.plan()[0]
    rish_page = rishikesh_adapter.plan()[0]

    gem_fetched = FetchedPage([{
        "key": listings.stable_hash("gem-bid", "GEM/2026/B/8005002"),
        "reference": "GEM/2026/B/8005002",
        "url": "https://bidplus.gem.gov.in/showbidDocument/9912345",
        "categories": ["INFUSION_PUMPS"],
        "listed_start_date": "2026-10-01",
        "listed_end_date": "2026-12-07",
    }], 100, "gem-fp", gem_page)
    rish_fetched = FetchedPage([{
        "key": listings.stable_hash("rishikesh-notice", "GEM/2026/B/8005002", "https://aiimsrishikesh.edu.in/images/upload_documents/8005002.pdf"),
        "reference": "GEM/2026/B/8005002",
        "url": "https://aiimsrishikesh.edu.in/images/upload_documents/8005002.pdf",
        "categories": ["INFUSION_PUMPS"],
        "listed_end_date": "2026-12-07",
    }], 100, "rish-fp", rish_page)

    with database_engine().begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO sources(key,name,url,region) VALUES
              ('gem','GeM','https://bidplus.gem.gov.in/all-bids',NULL),
              ('aiims-rishikesh','AIIMS Rishikesh','https://aiimsrishikesh.edu.in/a1_1/?page_id=2525','uttarakhand');
        """)
        raw = conn.connection.driver_connection
        g = gem_adapter.persist(raw, gem_fetched)
        r = rishikesh_adapter.persist(raw, rish_fetched)
        assert g.tender_ids == r.tender_ids
        assert conn.execute(text("SELECT count(*) FROM tenders WHERE official_id='GEM/2026/B/8005002'")).scalar_one() == 1


def test_phase9_source_audit_promotes_evidenced_hp_uk_shared_routes(test_schema):
    migrate()
    audits = source_audits()
    for key, expected_shared in (
        ("hpmscl", "hp-etenders"),
        ("gmc-nahan", "hp-etenders"),
        ("nhm-uttarakhand", "uttarakhand-etenders"),
        ("uttarakhand-health", "uttarakhand-etenders"),
        ("gmc-doon", "uttarakhand-etenders"),
        ("gmc-haldwani", "uttarakhand-etenders"),
    ):
        assert audits[key]["classification"] == "shared_publication"
        assert audits[key]["shared_with"] == expected_shared

    # Wave 3 unlocked Uttarakhand direct adapters
    for key in ("uttarakhand-medical-education", "gmc-srinagar-garhwal", "gmc-almora"):
        assert audits[key]["classification"] == "automated_partial"
        assert "uttarakhand-etenders" in (audits[key].get("indirect_sources") or [])

    with database_engine().begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO sources(key,name,url,region,status) VALUES
              ('aiims-jammu','AIIMS Jammu','https://www.aiimsjammu.edu.in/tenders-new/','jammu-and-kashmir','partial'),
              ('hpmscl','HPMSCL','https://hptenders.gov.in/nicgep/app','himachal-pradesh','manual_only'),
              ('gmc-doon','GMC Doon','https://gdmcuk.com/tenders/','uttarakhand','manual_only')
            ON CONFLICT (key) DO UPDATE SET status = EXCLUDED.status;
        """)
        matrix = read_source_requirements(conn)
    rows = {r["key"]: r for r in matrix["rows"]}
    assert len(rows) == 93
    assert all(r["classification"] in CLASSIFICATIONS for r in rows.values())
    assert rows["aiims-jammu"]["classification"] in {"automated_partial", "automated_validated"}
    assert rows["gmsh-sector16"]["classification"] == "temporarily_unavailable"
    assert rows["hpmscl"]["classification"] == "shared_publication" and rows["hpmscl"]["shared_with"] == "hp-etenders"
    assert rows["gmc-doon"]["classification"] == "shared_publication" and rows["gmc-doon"]["shared_with"] == "uttarakhand-etenders"
