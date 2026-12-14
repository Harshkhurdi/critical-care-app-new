"""Phase 10 regression tests for source capability upgrades and 82-requirement vs 23-adapter taxonomy."""

from datetime import date

import pytest
from sqlalchemy import text

from critical_app.adapters import (
    ADAPTERS,
    FetchError,
    PageSpec,
    bilaspur,
    gem,
    hll,
    listings,
    punjab_institutions,
    rishikesh,
    skims,
)
from critical_app.adapters.types import FetchedPage
from critical_app.database import database_engine
from critical_app.source_requirements import CLASSIFICATIONS, REQUIRED, read_source_requirements, source_audits
from tests.test_foundation import migrate, test_schema  # noqa: F401
from tests.test_hll_adapter import FILE, HOST, TOKEN, URL, detail as hll_detail, listing as hll_listing, table as hll_table
from tests.test_punjab_institutions import ICMR_HEAD, PATIALA_HEAD
from tests.test_rishikesh import tender_row as rish_row, tender_table as rish_table
from tests.test_skims_adapter import CANDIDATE, CATEGORY, DOCUMENT, listing as skims_listing


def test_hll_phase10_dynamic_pagination_and_regional_amendment_enrichment(monkeypatch):
    assert hll.ADAPTER.plan() == [hll.PAGES[0]]
    assert hll.ADAPTER.plan_deep() == list(hll.PAGES)
    assert hll.ADAPTER.accepts_page(hll.page_spec(7))
    assert hll.ADAPTER.accepts_page(hll.page_spec(12))
    assert not hll.ADAPTER.accepts_page(hll.page_spec(13))

    page6 = hll.PAGES[5]
    page7 = hll.page_spec(7)
    amend_title = "Amendment No. 1: Supply and Installation of ICU & Operation Theatre Equipment to 4 MCH Facilities in Himachal Pradesh"
    other_amend = "Amendment No. 1: Supply of ICU Equipment in Arunachal Pradesh"
    p6_html = (
        hll_listing(title=amend_title, url=URL, serial=76, reference="HLL/PSD/2026-27/TENDER/97 & GEM/2026/B/8315522")
        + '<div class="pagination"><a href="/tender/index/p/7">7</a><a href="/tender/index/p/8">8</a></div>'
    )
    p7_html = hll_listing(title=other_amend, url=URL, serial=91, reference="HLL/PSD/2026-27/TENDER/109")
    amend_detail = (
        hll_table(("Basic Details",), (
            ("Tender ID:", "12597"),
            ("Tender Title:", amend_title),
            ("Tender Reference Number:", "HLL/PSD/2026-27/TENDER/97 & GEM/2026/B/8315522"),
        ))
        + hll_table(("Dates:",), (("Bid Submission Closing Date", "15-12-2026 05:00 PM"),))
        + hll_table(("Documents",), (("Tender details", "42 Kb", f'<a href="{FILE}">Download</a>'),))
    )

    fetched_urls = []
    monkeypatch.setattr(hll, "check_robots", lambda *_: None)

    def fake_get(url, **_):
        fetched_urls.append(url)
        if url == page6.url:
            return p6_html.encode()
        if url == page7.url:
            return p7_html.encode()
        if url == URL:
            return amend_detail.encode()
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(hll, "public_get", fake_get)

    res6 = hll.ADAPTER.fetch(page6)
    assert res6.followups == (page7,)
    notice6, = res6.data
    assert notice6["kind"] == "supplemental"
    assert notice6["categories"] == []
    assert not notice6.get("potential_medical")
    # Regional equipment amendment receives first-party detail enrichment!
    assert notice6["url"] == FILE
    assert notice6["listed_end_date"] == "2026-12-15"
    assert notice6["listed_closing"] == "2026-12-15T17:00:00+05:30"

    res7 = hll.ADAPTER.fetch(page7)
    assert res7.followups == ()
    notice7, = res7.data
    # Non-target-region amendment is NOT enriched.
    assert notice7["url"] == URL
    assert "listed_end_date" not in notice7
    assert fetched_urls == [page6.url, URL, page7.url]


def test_skims_phase10_space_nic_id_unreviewed_count_and_bemina_comprehensive():
    # Space-separated NIC ID and GeM Reverse Auction ID normalization
    refs = skims.published_references(
        "Technical & Financial/BOQ Corrigendum (Tender Id: 2026 SKIMS 301482 1) and GeM/2026/R/775309"
    )
    assert refs == ["GEM/2026/R/775309", "2026_SKIMS_301482_1"]

    # Detail enrichment now tracks unreviewed_related_count
    notice = skims.parse_listing(skims_listing(CANDIDATE), skims.QUICK_PAGES[0])[0]
    detail_html = (
        f'<meta name="title" content="{CANDIDATE}">'
        f'<a class="edocs_link" href="{DOCUMENT}">Download</a>'
        '<a class="edocs_link" href="https://external.example/other.pdf">External</a>'
        '<a class="edocs_link" href="/images/Tenders_Purchase/2025/a%2fb.pdf">Traversal</a>'
    )
    skims.enrich_documents(notice, detail_html)
    assert notice["linked_notices"] == [{"label": "Listed official document", "url": DOCUMENT}]
    assert notice["unreviewed_related_count"] == 2

    # Quick and Deep plans unchanged; Comprehensive adds SKIMS MC&H Bemina pages 1-2
    assert len(skims.ADAPTER.plan()) == 3
    assert len(skims.ADAPTER.plan_deep()) == 9
    comp = skims.ADAPTER.plan_comprehensive()
    assert [p.key for p in comp[-2:]] == ["bemina:1", "bemina:2"]
    assert all(skims.ADAPTER.accepts_page(p) for p in comp)

    bemina_html = skims_listing(CANDIDATE).replace(CATEGORY, "100-skims-mcah-bemina")
    bemina_notices = skims.parse_listing(bemina_html, skims.BEMINA_PAGES[0])
    assert len(bemina_notices) == 20
    assert bemina_notices[0]["categories"] == ["INFUSION_PUMPS"]
    assert "100-skims-mcah-bemina" in bemina_notices[0]["notice_url"]


def test_punjab_institutions_phase10_patiala_start_date_and_icmr_supplemental_ref():
    pat_html = PATIALA_HEAD + """
    <tr><td>2024-09-17</td><td>Purchase of medical equipment</td><td>2024-09-25</td>
    <td><a href="/uploads/med_eq.pdf">Click</a></td><td>Active</td></tr>
    <tr><td>2024-10-10</td><td>Inverted date notice</td><td>2024-10-01</td>
    <td><a href="/uploads/inv.pdf">Click</a></td><td>Active</td></tr>
    </table>"""
    ordered, inverted = punjab_institutions.parse_patiala(pat_html, punjab_institutions.PATIALA_ADAPTER.plan()[0])
    assert ordered["listed_start_date"] == "2024-09-17"
    assert ordered["listed_end_date"] == "2024-09-25"
    assert inverted["listed_start_date"] is None
    assert inverted["listed_end_date"] == "2024-10-01"

    icmr_html = ICMR_HEAD + """
    <tr><td>1</td><td>Corrigendum / Date Extended for GEM/2026/B/8107271 medical equipment</td><td>
    <a href="/icmrobject/uploads/Tender/1791199710_ext.pdf">Date Extended (57 KB) View</a>
    </td><td>Dec. 15, 2026</td></tr></table>"""
    corr, = punjab_institutions.parse_icmr(icmr_html, punjab_institutions.ICMR_ADAPTER.plan()[0])
    assert corr["kind"] == "supplemental"
    assert corr["reference"] == "GEM/2026/B/8107271"
    assert corr["categories"] == []
    assert not corr.get("potential_medical")


def test_bilaspur_and_rishikesh_phase10_reference_normalization(test_schema):
    # Bilaspur handles spaces around slashes in GeM bid numbers
    bil_page = ADAPTERS["aiims-bilaspur"].plan()[0]
    bil_html = (
        '<table id="procurementTable"><tr><th>S.No.</th><th>Reference No.</th><th>Title</th>'
        '<th>Pre Bid Date</th><th>Start Date</th><th>End Date</th><th>Extend Date</th>'
        '<th>Related Document</th><th>Remarks</th></tr>'
        '<tr><td>1</td><td>AIIMBL/83/2026-HOD(ANES)</td>'
        '<td>Procurement of ICU Ventilators, GeM Bid No. GEM/2026/B/ 8270018</td><td>-</td>'
        '<td>17-11-2026</td><td>04-12-2026</td><td>-</td>'
        '<td><a href="/sites/default/files/vent.pdf">PDF</a></td><td></td></tr></table>'
    )
    bil_notice, = bilaspur.parse_bilaspur(bil_html, bil_page)
    assert bil_notice["reference"] == "GEM/2026/B/8270018"
    assert bil_notice["categories"] == ["VENTILATORS"]

    # Rishikesh strips trailing periods on GeM references and deduplicates cleanly against canonical GeM
    rish_page = ADAPTERS["aiims-rishikesh"].plan()[0]
    rish_html = rish_table(rish_row(
        "GEM/2026/B/8061547.",
        '<a href="/images/upload_documents/8061547.pdf">Procurement of Syringe Infusion Pump</a>',
        "17-11-2026", "08-12-2026",
    ))
    rish_notice, = rishikesh.parse_rishikesh(rish_html, rish_page)
    assert rish_notice["reference"] == "GEM/2026/B/8061547"

    migrate()
    with database_engine().begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO sources(key,name,url,region) VALUES
              ('gem','GeM','https://bidplus.gem.gov.in/all-bids',NULL),
              ('aiims-rishikesh','AIIMS Rishikesh','https://aiimsrishikesh.edu.in/a1_1/?page_id=2525','uttarakhand');
        """)
        raw = conn.connection.driver_connection
        g = ADAPTERS["gem"].persist(raw, FetchedPage([{
            "key": listings.stable_hash("gem-bid", "GEM/2026/B/8061547"),
            "reference": "GEM/2026/B/8061547",
            "url": "https://bidplus.gem.gov.in/showbidDocument/9911001",
            "categories": ["INFUSION_PUMPS"],
        }], 100, "g-fp", ADAPTERS["gem"].plan()[0]))
        r = ADAPTERS["aiims-rishikesh"].persist(raw, FetchedPage([rish_notice], 100, "r-fp", rish_page))
        assert g.tender_ids == r.tender_ids
        assert conn.execute(text("SELECT count(*) FROM tenders WHERE official_id='GEM/2026/B/8061547'")).scalar_one() == 1


def test_gem_phase10_appended_categories_preserve_existing_checkpoints():
    adapter = gem.GeMAdapter()
    plans = adapter.plan_comprehensive(date(2026, 12, 2))
    assert plans[0].key == "deep:regional-icu-ventilators-v2:w0:2026-12-02:2026-12-31:1"
    assert plans[0].number == gem.encode_regional_page_number(1, 0, 1)
    assert adapter.accepts_page(gem.PageSpec(plans[0].key, 1001, plans[0].url))
    assert len({p.key for p in plans}) == len(plans)
    assert len({p.number for p in plans}) == len(plans)
    category_values = {q.value for q in gem.REGIONAL_QUERIES if q.form == "category"}
    for required_cat in (
        "home_medi_resp_posi_ne40558627",  # Neonatal Ventilators
        "home_medi_resp_posi_tr17277278",  # Transport Ventilators
        "home_medi_resp_posi_po37227350",  # Portable Ventilators (V2)
        "home_medi_resp_posi_nivv",        # NIV Ventilators
        "home_medi_intr_in70778182_intr",  # Infusion Pump Volumetric/Syringe Based
        "home_medi_pa46613086_acut_mu72134163",  # Multipara Monitor - High End
    ):
        assert required_cat in category_values


def test_source_requirements_distinguishes_82_requirements_from_23_adapters_and_strict_audit(test_schema):
    migrate()
    total_requirements = sum(len(entries) for entries in REQUIRED.values())
    assert total_requirements == 87
    assert len(ADAPTERS) == 46
    assert "aiims-jammu" in ADAPTERS

    audits = source_audits()
    for baseline_partial in ("hll", "icmr", "gmc-patiala", "nhm-punjab", "skims"):
        assert audits[baseline_partial]["classification"] == "automated_partial"
        assert audits[baseline_partial]["checked_date"] >= "2026-12-02"
    assert audits["gmsh-sector16"]["classification"] == "temporarily_unavailable"
    assert audits["tmc"]["classification"] == "blocked_by_portal"

    with database_engine().begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO sources(key,name,url,region,status) VALUES
              ('gem','GeM','https://bidplus.gem.gov.in/all-bids',NULL,'partial'),
              ('hll','HLL','https://www.lifecarehll.com/tender',NULL,'partial'),
              ('aiims-bilaspur','AIIMS Bilaspur','https://aiimsbilaspur.edu.in/index.php/procurement/tender/gem','himachal-pradesh','partial'),
              ('aiims-jammu','AIIMS Jammu','https://www.aiimsjammu.edu.in/tenders-new/','jammu-and-kashmir','partial')
            ON CONFLICT (key) DO UPDATE SET status = EXCLUDED.status;
            INSERT INTO scans(id,mode,status,started_at) VALUES
              ('11111111-1111-1111-1111-111111111111','comprehensive','partial',now());
            INSERT INTO scan_sources(scan_id,source_key,supported) VALUES
              ('11111111-1111-1111-1111-111111111111','gem',true),
              ('11111111-1111-1111-1111-111111111111','hll',true),
              ('11111111-1111-1111-1111-111111111111','aiims-bilaspur',true);
            INSERT INTO scan_hosts(host) VALUES
              ('bidplus.gem.gov.in'),('www.lifecarehll.com'),('aiimsbilaspur.edu.in');
            INSERT INTO scan_pages(scan_id,source_key,page_key,page_number,url,host,status,observation_count,completed_at,error_code,detail) VALUES
              ('11111111-1111-1111-1111-111111111111','gem','gem-1',1,'https://bidplus.gem.gov.in/all-bids','bidplus.gem.gov.in','completed',10,now(),NULL,NULL),
              ('11111111-1111-1111-1111-111111111111','gem','gem-2',2,'https://bidplus.gem.gov.in/all-bids','bidplus.gem.gov.in','failed',0,NULL,'TIMEOUT','Timed out'),
              ('11111111-1111-1111-1111-111111111111','hll','tenders-1',1,'https://www.lifecarehll.com/tender','www.lifecarehll.com','completed',15,now(),NULL,NULL),
              ('11111111-1111-1111-1111-111111111111','aiims-bilaspur','gem-page-1',1,'https://aiimsbilaspur.edu.in/index.php/procurement/tender/gem','aiimsbilaspur.edu.in','completed',100,now(),NULL,NULL);
        """)
        matrix = read_source_requirements(conn)

    rows = {row["key"]: row for row in matrix["rows"]}
    assert len(rows) == 87
    assert all(row["classification"] in CLASSIFICATIONS for row in rows.values())
    assert rows["gem"]["classification"] == "automated_partial"
    assert rows["hll"]["classification"] == "automated_partial"
    assert rows["aiims-bilaspur"]["classification"] == "automated_validated"
    assert rows["aiims-jammu"]["classification"] in {"automated_partial", "automated_validated"}
