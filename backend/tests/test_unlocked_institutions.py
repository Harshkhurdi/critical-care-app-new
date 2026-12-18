"""Deterministic unit tests for the 7 unlocked Wave A/B institutional adapters and live diagnostics."""

from pathlib import Path
import pytest

from critical_app import auto_verify_sources as avs
from critical_app.adapters import ADAPTERS, FetchError, PageSpec
from critical_app.adapters import unlocked_institutions as ui
from critical_app.source_requirements import (
    CLASSIFICATIONS,
    LIVE_SOURCE_AUDITS_2026_12_13,
    discovery_methods,
    recovery_action,
    source_audits,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


UNLOCKED_KEYS = (
    "pilbs-mohali",
    "aiims-central",
    "aiims-nci-jhajjar",
    "aiims-bathinda",
    "pgimer-satellites",
    "haryana-health",
    "haryana-medical-education",
)


def test_all_seven_unlocked_adapters_registered_with_auto_documents():
    for key in UNLOCKED_KEYS:
        assert key in ADAPTERS, f"{key} must be registered in ADAPTERS"
        adapter = ADAPTERS[key]
        assert getattr(adapter, "auto_documents", False) is True
        assert getattr(adapter, "document_hosts", ())
        assert key in avs.AUTOMATIC_SOURCES
        assert avs.AUTOMATIC_SOURCES.count(key) == 1
        methods = discovery_methods(key)
        assert methods and methods != ["Reviewed institutional listing"]


# ---------------------------------------------------------------------------
# 1. PILBS Mohali
# ---------------------------------------------------------------------------

def test_pilbs_mohali_listing_extraction_filtering_and_document_route():
    page = ui.PILBS_MOHALI_ADAPTER.plan()[0]
    notices = ui.parse_pilbs_mohali(_fixture("unlocked_pilbs_mohali.html"), page)
    assert len(notices) == 5

    vent, corr, laundry, amc, pkg = notices
    assert vent["kind"] == "tender"
    assert vent["reference"] == "GEM/2026/B/8411002"
    assert vent["institution_reference"] == "PILBS/2026/Tender/0042"
    assert set(vent["categories"]) == {"VENTILATORS", "PATIENT_MONITORS"}
    assert vent["listed_document_date"] == "2026-12-10"
    assert vent["url"] == "https://pilbs.punjab.gov.in/media/documents/icu_ventilators_dated_10-12-2026.pdf"
    assert avs.document_route(vent["url"]) == (vent["url"], "pdf")

    assert corr["kind"] == "supplemental"
    assert corr["categories"] == []
    assert laundry["categories"] == []
    assert amc["categories"] == []
    assert pkg["potential_medical"] is True
    assert pkg["unreviewed_related_count"] == 1

    # Invalid routes rejected
    assert avs.document_route("http://pilbs.punjab.gov.in/media/documents/a.pdf") is None
    assert avs.document_route("https://pilbs.punjab.gov.in/other/a.pdf") is None
    assert avs.document_route("https://pilbs.punjab.gov.in/media/documents/../secret.pdf") is None
    assert avs.document_route("https://pilbs.punjab.gov.in/media/documents/a.pdf?v=1") is None

    with pytest.raises(ValueError):
        ui.parse_pilbs_mohali(_fixture("unlocked_pilbs_mohali.html").replace("Download File", "Files"), page)


# ---------------------------------------------------------------------------
# 2 & 3. AIIMS Central + AIIMS NCI Jhajjar (Disjoint Deduplication + Detail)
# ---------------------------------------------------------------------------

def test_aiims_central_and_nci_jhajjar_disjoint_deduplication_and_detail_enrichment(monkeypatch):
    listing_html = _fixture("unlocked_aiims_listing.html")
    vent_detail_html = _fixture("unlocked_aiims_detail_vent.html")
    nci_detail_html = _fixture("unlocked_aiims_detail_nci.html")

    central_page = ui.AIIMS_CENTRAL_ADAPTER.plan()[0]
    nci_page = ui.AIIMS_NCI_JHAJJAR_ADAPTER.plan()[0]

    central_notices = ui.parse_aiims_listing(listing_html, central_page, source=ui.AIIMS_CENTRAL_SOURCE, nci_only=False)
    nci_notices = ui.parse_aiims_listing(listing_html, nci_page, source=ui.AIIMS_NCI_SOURCE, nci_only=True)

    # Disjoint partition: 3 central rows + 2 NCI Jhajjar rows = 5 total, zero overlap
    assert len(central_notices) == 3
    assert len(nci_notices) == 2
    central_ids = {n["listing_notice_id"] for n in central_notices}
    nci_ids = {n["listing_notice_id"] for n in nci_notices}
    assert central_ids == {"25125", "25336", "25400"}
    assert nci_ids == {"25210", "25311"}
    assert central_ids.isdisjoint(nci_ids)

    # Equipment & supplemental filtering
    vent_row = next(n for n in central_notices if n["listing_notice_id"] == "25125")
    amc_row = next(n for n in central_notices if n["listing_notice_id"] == "25400")
    assert vent_row["categories"] == ["VENTILATORS"]
    assert vent_row["listed_start_date"] == "2026-11-13"
    assert vent_row["listed_end_date"] == "2026-12-28"
    assert amc_row["categories"] == []

    nci_defib = next(n for n in nci_notices if n["listing_notice_id"] == "25210")
    nci_ext = next(n for n in nci_notices if n["listing_notice_id"] == "25311")
    assert set(nci_defib["categories"]) == {"DEFIBRILLATORS", "INFUSION_PUMPS"}
    assert nci_ext["kind"] == "supplemental"
    assert nci_ext["categories"] == []

    # Mocked fetch() verifies robots checks + bounded detail PDF enrichment
    robots_calls = []
    monkeypatch.setattr(ui, "check_robots", lambda u, r, **kw: robots_calls.append((u, r)))

    def fake_get(url, **kw):
        if url == ui.AIIMS_LISTING_URL:
            return listing_html.encode("utf-8")
        if url.endswith("?id=25125"):
            return vent_detail_html.encode("utf-8")
        if url.endswith("?id=25210") or url.endswith("?id=25311"):
            return nci_detail_html.encode("utf-8")
        raise AssertionError(f"Unexpected URL fetched: {url}")

    monkeypatch.setattr(ui, "public_get", fake_get)

    central_fetched = ui.AIIMS_CENTRAL_ADAPTER.fetch(central_page)
    enriched_vent = next(n for n in central_fetched.data if n["listing_notice_id"] == "25125")
    assert enriched_vent["reference"] == "2026_AIMSD_934249_1"
    assert enriched_vent["listed_opening_date"] == "2026-12-29"
    assert enriched_vent["url"] == "https://www.aiims.edu/images/pdf/tender/2026_AIMSD_934249_1.pdf"
    assert len(enriched_vent["linked_notices"]) == 1
    assert avs.document_route(enriched_vent["url"]) == (enriched_vent["url"], "pdf")

    nci_fetched = ui.AIIMS_NCI_JHAJJAR_ADAPTER.fetch(nci_page)
    enriched_nci = next(n for n in nci_fetched.data if n["listing_notice_id"] == "25210")
    assert enriched_nci["reference"] == "GEM/2026/B/8310044"
    assert enriched_nci["url"] == "https://www.aiims.edu/images/pdf/tender/nci_defib_2026.pdf"
    assert avs.document_route(enriched_nci["url"]) == (enriched_nci["url"], "pdf")
    assert avs.document_route("https://aiims.edu/images/pdf/tender/nci_defib_2026.pdf") == (
        "https://www.aiims.edu/images/pdf/tender/nci_defib_2026.pdf",
        "pdf",
    )
    assert avs.document_route("https://www.aiims.edu/images/pdf/other/bad.pdf") is None
    assert robots_calls


# ---------------------------------------------------------------------------
# 4. AIIMS Bathinda (ASP.NET ViewState Postback + Multi-Link PDFs)
# ---------------------------------------------------------------------------

def test_aiims_bathinda_postback_parsing_and_document_route(monkeypatch):
    assert [p.key for p in ui.AIIMS_BATHINDA_ADAPTER.plan()] == ["open-tenders", "limited-tenders"]
    assert [p.key for p in ui.AIIMS_BATHINDA_ADAPTER.plan_deep()] == ["open-tenders", "limited-tenders", "quotations"]

    types_html = _fixture("unlocked_aiims_bathinda_types.html")
    open_html = _fixture("unlocked_aiims_bathinda_open.html")
    posted = []

    monkeypatch.setattr(ui, "check_robots", lambda *a, **kw: None)
    monkeypatch.setattr(ui, "public_get", lambda *a, **kw: types_html.encode("utf-8"))

    def fake_post(url, fields, **kw):
        posted.append((url, dict(fields)))
        return open_html.encode("utf-8")

    monkeypatch.setattr(ui, "public_form_post", fake_post)

    fetched = ui.AIIMS_BATHINDA_ADAPTER.fetch(ui.AIIMS_BATHINDA_PAGES[0])
    assert len(posted) == 1
    assert posted[0][0] == ui.AIIMS_BATHINDA_URL
    assert posted[0][1]["__VIEWSTATE"] == "MOCK_VIEWSTATE_TOKEN"
    assert posted[0][1]["__EVENTTARGET"] == "rptProcurementsCategory$ctl02$lnkDetail"

    assert len(fetched.data) == 3
    vehicles, carm_mon, defib = fetched.data
    assert vehicles["categories"] == []
    assert vehicles["unreviewed_related_count"] == 1  # empty ../images/procurements/
    assert vehicles["url"] == ui.AIIMS_BATHINDA_URL

    assert carm_mon["reference"] == "GEM/2026/B/8209901"
    assert set(carm_mon["categories"]) == {"C_ARM", "PATIENT_MONITORS"}
    assert carm_mon["listed_start_date"] == "2026-11-10"
    assert carm_mon["listed_end_date"] == "2026-12-28"
    assert carm_mon["url"] == "https://aiimsbathinda.edu.in/images/procurements/20261110093027.pdf"
    assert carm_mon["linked_notices"] == [
        {"label": "Corrigendum I", "url": "https://aiimsbathinda.edu.in/images/procurements/20261125101500.pdf"}
    ]
    assert avs.document_route(carm_mon["url"]) == (carm_mon["url"], "pdf")

    assert defib["reference"] == "AIIMS/BTI/Tender/107"
    assert defib["categories"] == ["DEFIBRILLATORS"]
    assert avs.document_route(defib["url"]) == (defib["url"], "pdf")
    assert avs.document_route("https://aiimsbathinda.edu.in/PDFs/RTI-Format.pdf") is None


# ---------------------------------------------------------------------------
# 5. PGIMER Satellite Centres (Disjoint Satellite Scoping + AbstractFilePath)
# ---------------------------------------------------------------------------

def test_pgimer_satellites_scoping_detail_enrichment_and_abstractfilepath_route(monkeypatch):
    listing_html = _fixture("unlocked_pgimer_view_catg.html")
    detail_html = _fixture("unlocked_pgimer_detail.html")
    page = ui.PGIMER_SATELLITES_ADAPTER.plan()[0]

    notices = ui.parse_pgimer_satellites_listing(listing_html, page)
    # Row 1 (Nehru Hospital Chandigarh) MUST be excluded; rows 2 (Sangrur) and 3 (Una) kept
    assert len(notices) == 2
    assert [n["listing_notice_id"] for n in notices] == ["15314", "15399"]

    sangrur, una = notices
    assert sangrur["kind"] == "tender"
    assert set(sangrur["categories"]) == {"PATIENT_MONITORS", "INFUSION_PUMPS"}
    assert sangrur["listed_end_date"] == "2026-12-28"
    assert "%20" in sangrur["notice_url"]
    assert una["categories"] == []  # AMC excluded
    assert una["listed_end_date"] is None  # 'null' handled cleanly

    # End-to-end fetch() with mocked detail enrichment
    monkeypatch.setattr(ui, "check_robots", lambda *a, **kw: None)
    monkeypatch.setattr(
        ui,
        "public_get",
        lambda u, **kw: listing_html.encode("utf-8") if "View_Catg.jsp" in u else detail_html.encode("utf-8"),
    )
    fetched = ui.PGIMER_SATELLITES_ADAPTER.fetch(page)
    enriched = fetched.data[0]
    assert enriched["listed_status_text"] == "Active"
    assert enriched["listed_end_date"] == "2026-12-28"
    assert enriched["listed_closing"] == "2026-12-28T15:00:00+05:30"
    assert enriched["url"] == (
        "https://pgimer.edu.in/PGIMER_PORTAL/AbstractFilePath"
        "?FileType=E&FileName=pb03Nov2026104815.pdf&PathKey=TENDER_PATH"
    )
    assert len(enriched["linked_notices"]) == 1
    assert "Corrigendum%20Date%20Ext%202026.pdf" in enriched["linked_notices"][0]["url"]

    # auto_verify_sources.document_route supports query-based AbstractFilePath strictly for TENDER_PATH
    assert avs.document_route(enriched["url"]) == (enriched["url"], "pdf")
    assert avs.document_route(enriched["linked_notices"][0]["url"]) == (enriched["linked_notices"][0]["url"], "pdf")
    assert avs.document_route(
        "https://pgimer.edu.in/PGIMER_PORTAL/AbstractFilePath?FileType=E&FileName=a.pdf&PathKey=MENUFILES_PATH"
    ) is None
    assert avs.document_route(
        "https://pgimer.edu.in/PGIMER_PORTAL/AbstractFilePath?FileType=E&FileName=../secret.pdf&PathKey=TENDER_PATH"
    ) is None


# ---------------------------------------------------------------------------
# 6. Haryana Health Department (S3WaaS Active + Past Tenders + Bucket Pinning)
# ---------------------------------------------------------------------------

def test_haryana_health_active_and_archive_with_s3waas_bucket_pinning():
    active_page = ui.HARYANA_HEALTH_ADAPTER.plan()[0]
    deep_pages = ui.HARYANA_HEALTH_ADAPTER.plan_deep()
    assert [p.key for p in deep_pages] == ["tenders", "past-tenders"]

    active = ui.parse_haryana_health(_fixture("unlocked_haryana_health_active.html"), active_page)
    assert len(active) == 2
    pumps, aids = active
    assert pumps["reference"] == "2026_HRY_512345_1"
    assert set(pumps["categories"]) == {"INFUSION_PUMPS", "DEFIBRILLATORS"}
    assert pumps["listed_start_date"] == "2026-12-10"
    assert pumps["listed_end_date"] == "2026-12-30"
    assert pumps["listing_section"] == "active"
    assert avs.document_route(pumps["url"]) == (pumps["url"], "pdf")
    assert aids["categories"] == []

    archive = ui.parse_haryana_health(_fixture("unlocked_haryana_health_archive.html"), deep_pages[1])
    # Distinct archive rows sharing a placeholder PDF must NOT collide
    assert len(archive) == 3
    assert len({n["key"] for n in archive}) == 3
    assert archive[2]["reference"] == "2024_HRY_419581_3"
    assert archive[2]["listing_section"] == "archive"

    # Rejects other S3WaaS tenants on the shared CDN host!
    assert avs.document_route(
        "https://cdnbbsr.s3waas.gov.in/s300000000000000000000000000000000/uploads/2026/12/other.pdf"
    ) is None


# ---------------------------------------------------------------------------
# 7. Haryana DMER
# ---------------------------------------------------------------------------

def test_haryana_dmer_table_corrigendum_and_document_route():
    page = ui.HARYANA_DMER_ADAPTER.plan()[0]
    notices = ui.parse_haryana_dmer(_fixture("unlocked_haryana_dmer.html"), page)
    assert len(notices) == 3

    equip, tpqa, si = notices
    assert equip["reference"] == "2026_HRY_601234_1"
    assert set(equip["categories"]) == {"VENTILATORS", "C_ARM"}
    assert equip["listed_end_date"] == "2026-12-29"
    assert equip["url"] == "https://dmer.haryana.gov.in/uploads/cand_images/20261201_RFP_ICU_Ventilators.pdf"
    assert equip["linked_notices"] == [
        {
            "label": "Corrigendum",
            "url": "https://dmer.haryana.gov.in/uploads/cand_images/20261210_Corrigendum_1.pdf",
        }
    ]
    assert avs.document_route(equip["url"]) == (equip["url"], "pdf")
    assert avs.document_route(equip["linked_notices"][0]["url"]) == (equip["linked_notices"][0]["url"], "pdf")

    assert tpqa["categories"] == []
    assert si["url"] == page.url
    assert si["unreviewed_related_count"] == 1  # external etenders.hry.nic.in link
    assert avs.document_route("https://dmer.haryana.gov.in/site/Dmer/tender") is None


# ---------------------------------------------------------------------------
# 8. Source Requirements & Honest Live Diagnostics (All 23 Targets + Non-Automatable)
# ---------------------------------------------------------------------------

def test_source_requirements_live_diagnostics_and_no_yspgmc_references():
    assert "blocked_by_portal" in CLASSIFICATIONS
    assert recovery_action("blocked_by_portal", {}) is not None

    audits = source_audits()

    # 7 unlocked Wave B connectors -> automated_partial
    for key in UNLOCKED_KEYS:
        assert audits[key]["classification"] == "automated_partial"
        assert audits[key]["checked_date"] == "2026-12-13"

    # Wave A reachable-but-empty Punjab Health -> shared_publication (punjab-eproc)
    assert audits["punjab-health"]["classification"] == "shared_publication"
    assert audits["punjab-health"]["shared_with"] == "punjab-eproc"
    assert audits["punjab-health"]["checked_date"] == "2026-12-13"

    # Wave 2 unlocked adapters (5x ESIC + PHSC + MAMC Agroha) -> automated_partial and wired in ADAPTERS
    for key in (
        "esic",
        "esic-punjab-chandigarh",
        "esic-haryana",
        "esic-baddi",
        "esic-rudrapur",
        "phsc",
        "mamc-agroha",
    ):
        assert audits[key]["classification"] == "automated_partial", f"{key} should be automated_partial"
        assert audits[key]["checked_date"] == "2026-12-14"
        assert key in ADAPTERS

    # BBMB Nangal -> temporarily_unavailable (/tenderslist.htm HTTP 500)
    assert audits["bbmb-nangal"]["classification"] == "temporarily_unavailable"
    assert audits["bbmb-nangal"]["shared_with"] == "cppp"
    assert audits["bbmb-nangal"]["checked_date"] == "2026-12-14"
    assert "bbmb-nangal" not in ADAPTERS

    # Remaining 5 WAF-blocked portals -> blocked_by_portal with indirect shared_with & interactive handoff
    blocked_expected = {
        "nhm-himachal": "hp-etenders",
        "himachal-district-hospitals": "hp-etenders",
        "gmch-sector32": "chandigarh-etenders",
        "tmc": "cppp",
        "hbch-punjab": "cppp",
    }
    for key, indirect in blocked_expected.items():
        assert audits[key]["classification"] == "blocked_by_portal", f"{key} should be blocked_by_portal"
        assert audits[key]["shared_with"] == indirect
        assert audits[key]["checked_date"] == "2026-12-14"
        assert key not in ADAPTERS

    # Wave 3 remediated shared_publication portals (covered via GeM + State eTenders)
    for key, indirect in (
        ("gmc-hamirpur", "hp-etenders"),
        ("slbsgmch-nerchowk", "hp-etenders"),
        ("hmscl", "haryana-etenders"),
        ("hnbumu", "uttarakhand-etenders"),
    ):
        assert audits[key]["classification"] == "shared_publication", f"{key} should be shared_publication"
        assert audits[key]["shared_with"] == indirect
        assert key not in ADAPTERS

    # Non-automatable / dead / robots-disallowed sources remain honest
    assert audits["ireps"]["classification"] == "manual_only"
    assert "ireps" not in ADAPTERS
    assert audits["gmsh-sector16"]["classification"] == "temporarily_unavailable"
    for jk_shared_key in ("gmc-doda", "gmc-kathua"):
        assert audits[jk_shared_key]["classification"] == "shared_publication"
        assert audits[jk_shared_key]["coverage_mode"] == "covered_via_shared_portal"
        assert jk_shared_key not in ADAPTERS

    # Zero stale yspgmc.org references in source_requirements.py
    sr_text = Path(__file__).resolve().parents[1].joinpath("critical_app/source_requirements.py").read_text(encoding="utf-8")
    assert "yspgmc.org" not in sr_text.lower()
    assert len(LIVE_SOURCE_AUDITS_2026_12_13) == 28
