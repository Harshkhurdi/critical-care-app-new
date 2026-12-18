"""Phase 11 regression tests for the 5 partial institutional adapters and 82-requirement coverage audit."""

from critical_app.adapters import (
    ADAPTERS,
    PageSpec,
    hll,
    punjab_institutions,
    skims,
)
from critical_app.database import database_engine
from critical_app.source_requirements import (
    CLASSIFICATIONS,
    REQUIRED,
    discovery_methods,
    read_source_requirements,
    source_audits,
)
from tests.test_foundation import migrate, test_schema  # noqa: F401
from tests.test_hll_adapter import FILE, HOST, TOKEN, URL, listing as hll_listing, table as hll_table
from tests.test_punjab_institutions import ICMR_HEAD, PATIALA_HEAD
from tests.test_skims_adapter import CANDIDATE, DOCUMENT, listing as skims_listing


def test_hll_phase11_expanded_aliases_plural_equipments_opening_date_and_live_page_count(monkeypatch):
    # Expanded target-region districts/institutions + plural "Equipments" package matching
    sonipat_html = hll_listing(
        title="Supply and Installation of Critical Care Block Equipments at Sonipat District Hospital",
        url=URL,
        serial=1,
        reference="HLL/PSD/2026-27/TENDER/120",
    )
    sonipat_notice, = hll.parse_listing(sonipat_html, hll.PAGES[0])
    assert sonipat_notice["potential_medical"] is True
    assert sonipat_notice["categories"] == []

    pgimer_html = hll_listing(
        title="Supply of Hospital Equipments for PGIMER Satellite Centre Mullanpur",
        url=URL,
        serial=1,
        reference="HLL/PSD/2026-27/TENDER/121",
    )
    pgimer_notice, = hll.parse_listing(pgimer_html, hll.PAGES[0])
    assert pgimer_notice["potential_medical"] is True

    # Non-equipment HVAC/AHU tender for Critical Care Blocks must remain excluded
    ahu_html = hll_listing(
        title="Supply and Installation of Air Handling Units (AHU) to Six Critical Care Blocks in Himachal Pradesh",
        url=URL,
        serial=1,
        reference="HLL/CMO/HCD/SPLY-AHU/HP/26-27",
    )
    ahu_notice, = hll.parse_listing(ahu_html, hll.PAGES[0])
    assert not ahu_notice["categories"]
    assert not ahu_notice.get("potential_medical")

    # Detail enrichment now parses Bid Opening Date into listed_opening alongside listed_closing
    detail_html = (
        hll_table(("Basic Details",), (
            ("Tender ID:", "12610"),
            ("Tender Title:", sonipat_notice["listing_title"]),
            ("Tender Reference Number:", "HLL/PSD/2026-27/TENDER/120"),
        ))
        + hll_table(("Dates:",), (
            ("ePublished Date", "01-12-2026 11:00 AM"),
            ("Bid Submission Closing Date", "18-12-2026 05:00 PM"),
            ("Bid Opening Date", "19-12-2026 03:00 PM"),
        ))
        + hll_table(("Documents",), (("Tender details", "42 Kb", f'<a href="{FILE}">Download</a>'),))
    )
    page1_html = sonipat_html + '<div class="pagination"><a href="/tender/index/p/2">2</a><a href="/tender/index/p/9">9</a></div>'
    monkeypatch.setattr(hll, "check_robots", lambda *_: None)
    monkeypatch.setattr(
        hll,
        "public_get",
        lambda url, **_: page1_html.encode() if url == hll.PAGES[0].url else detail_html.encode(),
    )
    fetched = hll.ADAPTER.fetch(hll.PAGES[0])
    assert "Observed 9 live listing pages." in (fetched.scope_limit or "")
    enriched, = fetched.data
    assert enriched["listed_start_date"] == "2026-12-01"
    assert enriched["listed_end_date"] == "2026-12-18"
    assert enriched["listed_closing"] == "2026-12-18T17:00:00+05:30"
    assert enriched["listed_opening"] == "2026-12-19T15:00:00+05:30"


def test_icmr_phase11_date_aware_bounded_followups_and_nic_references(monkeypatch):
    # Quick and Deep plans stay strictly unchanged while dynamic pages 7-10 are accepted
    assert [p.key for p in punjab_institutions.ICMR_ADAPTER.plan()] == ["tenders-1"]
    assert [p.key for p in punjab_institutions.ICMR_ADAPTER.plan_deep()] == [f"tenders-{i}" for i in range(1, 7)]
    assert punjab_institutions.ICMR_ADAPTER.accepts_page(punjab_institutions.icmr_page_spec(7))
    assert punjab_institutions.ICMR_ADAPTER.accepts_page(punjab_institutions.icmr_page_spec(10))
    assert not punjab_institutions.ICMR_ADAPTER.accepts_page(punjab_institutions.icmr_page_spec(11))

    # NIC/CPPP reference extraction alongside GeM + expanded supplemental detection
    assert punjab_institutions.extract_official_reference("Supply of monitors 2026_ICMR_312450_1") == "2026_ICMR_312450_1"
    assert punjab_institutions.extract_official_reference("Both 2026_ICMR_111_1 and 2026_ICMR_222_1") is None

    page6 = punjab_institutions.icmr_page_spec(6)
    open_p6_html = (
        ICMR_HEAD
        + """
        <tr><td>251</td><td>Procurement of ICU Ventilators (2026_ICMR_312450_1)</td><td>
        <a href="/icmrobject/uploads/Tender/1791199711_vent.pdf">Bid Document (50 KB) View</a>
        </td><td>Dec. 20, 2026</td></tr>
        <tr><td>252</td><td>Notice for price bid opening of 2026_ICMR_312450_1</td><td>
        <a href="/icmrobject/uploads/Tender/1791199712_open.pdf">Notice (20 KB) View</a>
        </td><td>Dec. 21, 2026</td></tr></table>
        <ul class="pagination"><a href="?page=7">7</a><a href="?page=77">77</a></ul>
        """
    )
    closed_p6_html = open_p6_html.replace("Dec. 20, 2026", "Oct. 07, 2026").replace("Dec. 21, 2026", "Oct. 08, 2026")

    open_notices = punjab_institutions.parse_icmr(open_p6_html, page6)
    assert open_notices[0]["reference"] == "2026_ICMR_312450_1"
    assert open_notices[0]["categories"] == ["VENTILATORS"]
    assert open_notices[1]["kind"] == "supplemental"
    assert open_notices[1]["reference"] == "2026_ICMR_312450_1"
    assert open_notices[1]["categories"] == []

    # Open deadline on page 6 emits page 7; historical deadlines on page 6 stop cleanly; page 10 caps followups
    assert punjab_institutions.icmr_followup_pages(open_p6_html, page6, open_notices, today_iso="2026-12-02") == (
        punjab_institutions.icmr_page_spec(7),
    )
    closed_notices = punjab_institutions.parse_icmr(closed_p6_html, page6)
    assert punjab_institutions.icmr_followup_pages(closed_p6_html, page6, closed_notices, today_iso="2026-12-02") == ()
    page10 = punjab_institutions.icmr_page_spec(10)
    assert punjab_institutions.icmr_followup_pages(open_p6_html, page10, open_notices, today_iso="2026-12-02") == ()

    monkeypatch.setattr(punjab_institutions, "check_robots", lambda *_: None)
    monkeypatch.setattr(punjab_institutions, "public_get", lambda *_, **__: closed_p6_html.encode())
    fetched = punjab_institutions.ICMR_ADAPTER.fetch(page6)
    assert fetched.followups == ()
    assert "Observed 77 live listing pages." in (fetched.scope_limit or "")


def test_patiala_and_nhm_phase11_official_refs_document_date_and_corrigendum_count():
    pat_html = PATIALA_HEAD + """
    <tr><td>2026-11-15</td><td>Procurement of Defibrillators (2026_DMER_175099_1)</td><td>2026-12-12</td>
    <td><a href="/uploads/defib_175099.pdf">Click</a></td><td>Active</td></tr>
    </table>"""
    pat_notice, = punjab_institutions.parse_patiala(pat_html, punjab_institutions.PATIALA_ADAPTER.plan()[0])
    assert pat_notice["reference"] == "2026_DMER_175099_1"
    assert pat_notice["categories"] == ["DEFIBRILLATORS"]
    assert pat_notice["listed_start_date"] == "2026-11-15"
    assert pat_notice["listed_end_date"] == "2026-12-12"
    assert "listed_status" not in pat_notice

    nhm_html = """
    <div id="active" class="tab-pane active">
      <article><h4>Tender for Syringe Pumps GEM/2026/B/8399001</h4><div>
        <a href="../advertisements/tenders/Corrigendum Dated 18-11-2026.pdf">Corrigendum</a>
        <a href="../advertisements/tenders/Syringe Pump NIT Dated 10-11-2026.pdf">NIT</a>
        <a href="../advertisements/tenders/PreBid Minutes Dated 15-11-2026.pdf">Pre-Bid Meeting Proceedings</a>
      </div></article>
    </div>
    <div id="inactive" class="tab-pane"></div>
    """
    nhm_notice, = punjab_institutions.parse_nhm(nhm_html, punjab_institutions.NHM_ADAPTER.plan()[0])
    assert nhm_notice["reference"] == "GEM/2026/B/8399001"
    assert nhm_notice["categories"] == ["INFUSION_PUMPS"]
    assert nhm_notice["listed_document_date"] == "2026-11-10"
    assert "listed_end_date" not in nhm_notice
    assert nhm_notice["corrigendum_link_count"] == 2


def test_skims_phase11_bid_opening_supplemental_joomla_dates_and_live_page_count(monkeypatch):
    listing_html = skims_listing(
        "Notice for price bid opening of eNIT NO.: SIMS 325 (PI) Tender 12 of 2025, dated: 13.12.2025",
        "Notice for technical bid opening. Ref: e-NIT No.: SIMS 325 (P 1st) Drugs Tender 02 of 2026 Dated: 27/01/2026.",
        CANDIDATE,
    )
    notices = skims.parse_listing(listing_html, skims.QUICK_PAGES[0])
    price_open, tech_open, candidate = notices[:3]
    assert price_open["kind"] == "supplemental" and price_open["categories"] == []
    assert tech_open["kind"] == "supplemental" and tech_open["categories"] == []
    assert candidate["kind"] == "tender" and candidate["categories"] == ["INFUSION_PUMPS"]

    detail_html = (
        f'<meta name="title" content="{CANDIDATE}">'
        '<table><tr><td valign="top" class="createdate"> Friday, 27 November 2026 13:00 </td></tr>'
        '<tr><td class="modifydate"> Last Updated on Friday, 27 November 2026 13:07 </td></tr></table>'
        f'<a class="edocs_link" href="{DOCUMENT}">Download</a>'
    )
    monkeypatch.setattr(skims, "check_robots", lambda *_: None)
    monkeypatch.setattr(
        skims,
        "public_get",
        lambda url, **_: listing_html.encode() if url == skims.QUICK_PAGES[0].url else detail_html.encode(),
    )
    fetched = skims.ADAPTER.fetch(skims.QUICK_PAGES[0])
    assert "Observed 43 live pages in imports register." in (fetched.scope_limit or "")
    enriched = fetched.data[2]
    assert enriched["listed_start_date"] == "2026-11-27"
    assert enriched["listed_publication_text"] == "Friday, 27 November 2026 13:00"
    assert enriched["listed_updated_text"] == "Last Updated on Friday, 27 November 2026 13:07"
    assert "listed_end_date" not in enriched


def test_phase11_82_requirement_matrix_and_source_invariants(test_schema):
    migrate()
    assert sum(len(entries) for entries in REQUIRED.values()) == 93
    assert len(ADAPTERS) == 55
    assert "aiims-jammu" in ADAPTERS

    # All 5 partial institutional adapters expose specific discovery methods
    for key in ("hll", "icmr", "gmc-patiala", "nhm-punjab", "skims"):
        methods = discovery_methods(key)
        assert methods and methods != ["Reviewed institutional listing"]

    audits = source_audits()
    for key in ("hll", "icmr", "gmc-patiala", "nhm-punjab", "skims"):
        assert audits[key]["classification"] == "automated_partial"
        assert audits[key]["checked_date"] >= "2026-12-02"

    # IREPS stays strictly manual_only (robots.txt disallowed); defence-eproc is interactive_handoff;
    # J&K shared authorities (GMC Kathua, GMC Doda, J&K District Hospitals) and HMSCL/HNBUMU are shared_publication
    assert audits["ireps"]["classification"] == "manual_only"
    assert audits["ireps"]["checked_date"] >= "2026-12-02"
    assert audits["defence-eproc"]["classification"] == "blocked_by_portal"
    assert audits["defence-eproc"]["coverage_mode"] == "interactive_handoff"
    assert audits["defence-eproc"]["shared_with"] == "cppp"
    for key in ("gmc-kathua", "gmc-doda", "jk-district-hospitals"):
        assert audits[key]["classification"] == "shared_publication"
        assert audits[key]["coverage_mode"] == "covered_via_shared_portal"
        assert audits[key]["shared_with"] == "jk-etenders"
        assert audits[key]["checked_date"] == "2026-12-14"
    for key in ("hmscl", "hnbumu"):
        assert audits[key]["classification"] == "shared_publication"
        assert audits[key]["checked_date"] == "2026-12-14"

    # Playwright-unlocked JS portals and Wave 2 HTTP/Playwright portals are automated_partial
    for key in ("gmc-amritsar", "bps-gmc", "gmc-baramulla", "pgimer-chandigarh"):
        assert audits[key]["classification"] == "automated_partial"
        assert audits[key]["checked_date"] == "2026-12-13"
    for key in ("phsc", "mamc-agroha"):
        assert audits[key]["classification"] == "automated_partial"
        assert audits[key]["checked_date"] == "2026-12-14"

    # Live-blocked WAF hosts are recorded honestly as blocked_by_portal (interactive handoff);
    # HP TLS/anti-bot hosts covered via HP eTenders + GeM are shared_publication
    for key in ("nhm-himachal", "himachal-district-hospitals", "tmc"):
        assert audits[key]["classification"] == "blocked_by_portal"
        assert audits[key]["checked_date"] == "2026-12-14"
    for key in ("slbsgmch-nerchowk", "gmc-hamirpur"):
        assert audits[key]["classification"] == "shared_publication"
        assert audits[key]["shared_with"] == "hp-etenders"
        assert audits[key]["checked_date"] == "2026-12-14"

    assert audits["gmsh-sector16"]["classification"] == "temporarily_unavailable"

    with database_engine().begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO sources(key,name,url,region,status) VALUES
              ('aiims-jammu','AIIMS Jammu','https://www.aiimsjammu.edu.in/tenders-new/','jammu-and-kashmir','partial'),
              ('hmscl','HMSCL','https://hmscl.org.in/Page.aspx?slug=equipment-tenders','haryana','manual_only'),
              ('bps-gmc','BPS GMC','https://bpsgmckhanpur.ac.in/','haryana','manual_only'),
              ('tmc','Tata Memorial Centre','https://eprocure.gov.in/eprocure/app',NULL,'manual_only')
            ON CONFLICT (key) DO UPDATE SET status = EXCLUDED.status;
        """)
        matrix = read_source_requirements(conn)
    rows = {row["key"]: row for row in matrix["rows"]}
    assert len(rows) == 93
    assert all(row["classification"] in CLASSIFICATIONS for row in rows.values())
    assert rows["aiims-jammu"]["classification"] in {"automated_partial", "automated_validated"}
    assert rows["tmc"]["classification"] == "blocked_by_portal"
    assert rows["hmscl"]["classification"] == "shared_publication"
    assert rows["bps-gmc"]["classification"] in {"automated_partial", "automated_validated"}
    assert rows["gmsh-sector16"]["classification"] == "temporarily_unavailable"
