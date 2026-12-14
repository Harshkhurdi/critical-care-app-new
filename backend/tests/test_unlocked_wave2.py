"""Deterministic unit tests for Wave 2 Group A adapters (ESIC 5-source suite + PHSC)."""

from pathlib import Path
import ssl
import pytest

from critical_app import auto_verify_sources as avs
from critical_app.adapters import ADAPTERS, FetchError, PageSpec
from critical_app.adapters import esic_and_state as es
from critical_app.adapters import public_http

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture
def merged_adapters(monkeypatch):
    combined = {**ADAPTERS, **es.ESIC_AND_STATE_ADAPTERS}
    monkeypatch.setattr(avs, "_registered_adapters", lambda: combined)
    return combined


def test_all_six_wave2_adapters_export_auto_documents_and_dynamic_routes(merged_adapters):
    expected_keys = (
        "esic",
        "esic-punjab-chandigarh",
        "esic-haryana",
        "esic-baddi",
        "esic-rudrapur",
        "phsc",
    )
    assert tuple(es.ESIC_AND_STATE_ADAPTERS.keys()) == expected_keys
    for key in expected_keys:
        adapter = es.ESIC_AND_STATE_ADAPTERS[key]
        assert getattr(adapter, "auto_documents", False) is True
        assert getattr(adapter, "document_hosts", ())
        assert callable(getattr(adapter, "document_route", None))
        assert key in avs.AUTOMATIC_SOURCES
        assert avs.AUTOMATIC_SOURCES.count(key) == 1


# ---------------------------------------------------------------------------
# 1-5. ESIC Suite: Strictly Disjoint 5-Way Partition, Parsing & Document Routes
# ---------------------------------------------------------------------------

def test_esic_five_way_partition_is_strictly_disjoint_and_exhaustive(merged_adapters):
    html = _fixture("wave2_esic_listing.html")
    page = PageSpec("page-1", 1, es.ESIC_URL)

    by_source: dict[str, list[dict]] = {}
    ref_sets: dict[str, set[str]] = {}
    for source_key in es.ESIC_SOURCES:
        notices = es.parse_esic_listing(html, page, source=source_key)
        by_source[source_key] = notices
        ref_sets[source_key] = {n["institution_reference"] for n in notices}

    # Exact row assignment across all 16 fixture rows
    assert ref_sets["esic"] == {"17914/2026", "17856/2026", "17912/2026", "17905/2026"}
    assert ref_sets["esic-punjab-chandigarh"] == {"17902/2026", "17881/2026", "17865/2026"}
    assert ref_sets["esic-haryana"] == {"17891/2026", "17871/2026", "17895/2026"}
    assert ref_sets["esic-baddi"] == {"17899/2026", "17831/2026", "17898/2026", "17901/2026"}
    assert ref_sets["esic-rudrapur"] == {"15355/2026", "15400/2026"}

    # Zero pairwise overlap across all 10 source pairs
    for idx, src_a in enumerate(es.ESIC_SOURCES):
        for src_b in es.ESIC_SOURCES[idx + 1 :]:
            assert ref_sets[src_a].isdisjoint(ref_sets[src_b]), f"Overlap between {src_a} and {src_b}"

    # 100% partition coverage (4 + 3 + 3 + 4 + 2 = 16)
    total_partitioned = sum(len(rows) for rows in by_source.values())
    assert total_partitioned == 16

    # Verify Baddi is strictly excluded from Punjab/Chandigarh, and Mandi Gobindgarh stays in Punjab
    assert es.classify_esic_region("ESIC Model Hospital, Baddi", "Chandigarh regional review") == "esic-baddi"
    assert es.classify_esic_region("ESIC Dispensary, Mandi Gobindgarh", "Copier paper") == "esic-punjab-chandigarh"
    assert es.classify_esic_region("ESIC Headquarters", "Supply for ESIC Model Hospital, Baddi") == "esic-baddi"
    assert es.classify_esic_region("ESIC Hospital, Okhla", "Multipara Monitor") == "esic"


def test_esic_extraction_dates_classification_and_document_route(merged_adapters):
    html = _fixture("wave2_esic_listing.html")
    page = PageSpec("page-1", 1, es.ESIC_URL)

    # Central ESIC checks
    central = {n["institution_reference"]: n for n in es.parse_esic_listing(html, page, source="esic")}
    rohini_cancel = central["17914/2026"]
    assert rohini_cancel["kind"] == "supplemental"
    assert rohini_cancel["reference"] == "GEM/2026/B/7825677"
    assert rohini_cancel["listed_start_date"] == "2026-12-11"
    assert rohini_cancel["listed_end_date"] is None  # 'Others'
    assert rohini_cancel["categories"] == []

    kota = central["17856/2026"]
    assert kota["kind"] == "tender"
    assert kota["reference"] == "17856/2026"
    assert kota["categories"] == ["PATIENT_MONITORS"]
    assert kota["listed_start_date"] == "2026-12-04"
    assert kota["listed_end_date"] == "2026-12-24"
    assert kota["url"] == "https://esic.gov.in/attachments/tenderfile/GeM_bid_for_Delivery_Bed_1796370051.pdf"
    assert len(kota["linked_notices"]) == 2
    assert "Multipara Monitor" in kota["linked_notices"][0]["label"]
    assert avs.document_route(kota["url"]) == (kota["url"], "pdf")
    assert avs.document_route(kota["linked_notices"][0]["url"]) == (kota["linked_notices"][0]["url"], "pdf")

    hq_pkg = central["17905/2026"]
    assert hq_pkg["potential_medical"] is True
    assert central["17912/2026"]["categories"] == []

    # Punjab & Chandigarh checks
    punjab = {n["institution_reference"]: n for n in es.parse_esic_listing(html, page, source="esic-punjab-chandigarh")}
    ludhiana = punjab["17881/2026"]
    assert ludhiana["reference"] == "GEM/2026/B/8511001"
    assert set(ludhiana["categories"]) == {"VENTILATORS", "INFUSION_PUMPS"}
    assert punjab["17902/2026"]["kind"] == "supplemental"
    assert punjab["17902/2026"]["categories"] == []

    # Haryana checks
    haryana = {n["institution_reference"]: n for n in es.parse_esic_listing(html, page, source="esic-haryana")}
    faridabad = haryana["17891/2026"]
    assert faridabad["reference"] == "GEM/2026/B/8522002"
    assert set(faridabad["categories"]) == {"DEFIBRILLATORS", "C_ARM"}
    assert haryana["17871/2026"]["categories"] == []

    # Baddi / HP checks
    baddi = {n["institution_reference"]: n for n in es.parse_esic_listing(html, page, source="esic-baddi")}
    assert baddi["17899/2026"]["reference"] == "GEM/2026/B/8533003"
    assert baddi["17899/2026"]["categories"] == ["VENTILATORS"]
    assert baddi["17831/2026"]["categories"] == []  # AMC/CMC maintenance excluded
    assert baddi["17901/2026"]["categories"] == ["PATIENT_MONITORS"]

    # Rudrapur / Uttarakhand checks
    rudrapur = {n["institution_reference"]: n for n in es.parse_esic_listing(html, page, source="esic-rudrapur")}
    assert rudrapur["15355/2026"]["categories"] == ["PATIENT_MONITORS"]
    assert rudrapur["15400/2026"]["categories"] == ["INFUSION_PUMPS"]
    assert rudrapur["15400/2026"]["unreviewed_related_count"] == 1  # external mirror ignored

    # Strict ESIC document_route validation via auto_verify_sources
    assert avs.document_route("https://www.esic.gov.in/attachments/tenderfile/sample_123.pdf") == (
        "https://esic.gov.in/attachments/tenderfile/sample_123.pdf",
        "pdf",
    )
    assert avs.document_route("http://esic.gov.in/attachments/tenderfile/sample_123.pdf") is None
    assert avs.document_route("https://esic.gov.in/attachments/citizen_charter/ccc.pdf") is None
    assert avs.document_route("https://esic.gov.in/attachments/tenderfile/../secret.pdf") is None
    assert avs.document_route("https://esic.gov.in/attachments/tenderfile/sample_123.pdf?v=1") is None
    assert avs.document_route("https://esic.gov.in/attachments/tenderfile/sample_123.exe") is None


def test_esic_adapter_state_post_pagination_key_stability_and_empty_state(monkeypatch):
    listing_html = _fixture("wave2_esic_listing.html")
    empty_html = _fixture("wave2_esic_state_empty.html")

    assert [p.key for p in es.ESIC_CENTRAL_ADAPTER.plan()] == ["page-1", "page-2", "page-3"]
    assert len(es.ESIC_CENTRAL_ADAPTER.plan_deep()) == 6
    assert [p.key for p in es.ESIC_HARYANA_ADAPTER.plan()] == ["state-8", "national-1"]
    assert len(es.ESIC_HARYANA_ADAPTER.plan_deep()) == 6

    robots_calls = []
    posts = []
    monkeypatch.setattr(es, "check_robots", lambda u, r, **kw: robots_calls.append((u, r)))
    monkeypatch.setattr(es, "public_get", lambda u, **kw: listing_html.encode("utf-8"))

    def fake_post(url, fields, **kw):
        posts.append((url, dict(fields)))
        return listing_html.encode("utf-8")

    monkeypatch.setattr(es, "public_form_post", fake_post)

    state_fetched = es.ESIC_HARYANA_ADAPTER.fetch(es.ESIC_HARYANA_ADAPTER.plan()[0])
    nat_fetched = es.ESIC_HARYANA_ADAPTER.fetch(es.ESIC_HARYANA_ADAPTER.plan()[1])
    assert len(posts) == 1
    assert posts[0][0] == es.ESIC_URL
    assert posts[0][1]["data[Tender][state]"] == "8"
    assert robots_calls

    # Identical deterministic keys across state-filtered POST and national GET
    assert {n["key"] for n in state_fetched.data} == {n["key"] for n in nat_fetched.data}

    # Empty state-filter page returns [] cleanly, whereas empty national page fails strictly
    monkeypatch.setattr(es, "public_form_post", lambda *a, **kw: empty_html.encode("utf-8"))
    empty_state = es.ESIC_BADDI_ADAPTER.fetch(es.ESIC_BADDI_ADAPTER.plan()[0])
    assert empty_state.data == []

    monkeypatch.setattr(es, "public_get", lambda *a, **kw: empty_html.encode("utf-8"))
    with pytest.raises(FetchError) as exc_info:
        es.ESIC_CENTRAL_ADAPTER.fetch(es.ESIC_CENTRAL_ADAPTER.plan()[0])
    assert exc_info.value.error_code == "PARSE_ERROR"

    # Changed table headers raise ValueError
    with pytest.raises(ValueError):
        es.parse_esic_listing(listing_html.replace("Console Sl. No.", "Ref ID"), es.ESIC_CENTRAL_ADAPTER.plan()[0], source="esic")


# ---------------------------------------------------------------------------
# 6. PHSC (Punjab Health Systems Corporation)
# ---------------------------------------------------------------------------

def test_phsc_parsing_all_three_sections_and_document_route(merged_adapters):
    assert [p.key for p in es.PHSC_ADAPTER.plan()] == [
        "procurement-1",
        "procurement-2",
        "procurement-3",
        "others-1",
    ]
    assert len(es.PHSC_ADAPTER.plan_deep()) == 9

    # 1. Procurement Wing (5-col: Start Date, S. No., BID No, End Date, Subject)
    proc_page = es.PHSC_ADAPTER.plan()[0]
    proc_notices = es.parse_phsc_listing(_fixture("wave2_phsc_procurement.html"), proc_page)
    assert len(proc_notices) == 5

    vent_defib, corr, pkg, amc, pumps = proc_notices
    assert vent_defib["kind"] == "tender"
    assert vent_defib["reference"] == "GEM/2026/B/8610011"
    assert vent_defib["institution_reference"] == "PHSC/ Proc/ 2026/ 81"
    assert set(vent_defib["categories"]) == {"VENTILATORS", "DEFIBRILLATORS"}
    assert vent_defib["listed_start_date"] == "2026-12-01"
    assert vent_defib["listed_end_date"] == "2026-12-28"
    assert vent_defib["listing_section"] == "procurement"
    assert vent_defib["url"] == "https://phsc.punjab.gov.in/sites/default/files/2026-12/ICU%20Ventilators%20Notice%2081.pdf"
    assert avs.document_route(vent_defib["url"]) == (vent_defib["url"], "pdf")

    assert corr["kind"] == "supplemental"
    assert corr["categories"] == []

    assert pkg["potential_medical"] is True
    assert avs.document_route(pkg["url"]) == (pkg["url"], "docx")

    assert amc["categories"] == []
    assert avs.document_route(amc["url"]) == (amc["url"], "doc")

    assert pumps["categories"] == ["INFUSION_PUMPS"]
    assert len(pumps["linked_notices"]) == 1
    assert pumps["linked_notices"][0]["label"] == "Technical Specifications"
    assert pumps["unreviewed_related_count"] == 1  # external eproc.punjab.gov.in link

    # 2. Others Wing (2-col: S. No., Subject)
    others_page = es.PHSC_ADAPTER.plan()[3]
    others_notices = es.parse_phsc_listing(_fixture("wave2_phsc_others.html"), others_page)
    assert len(others_notices) == 2
    assert others_notices[0]["categories"] == ["C_ARM"]
    assert others_notices[0]["listing_section"] == "others"
    assert avs.document_route(others_notices[0]["url"]) == (
        "https://phsc.punjab.gov.in/sites/default/files/2026-11/Tender%20Mobile%20C-Arm%20(Digital).pdf",
        "pdf",
    )
    assert others_notices[1]["categories"] == []

    # 3. Engg. Wing (5-col swapped order: S. No., Start Date, End Date, BID No, Subject)
    engg_page = es.PHSC_ADAPTER.plan_deep()[-1]
    engg_notices = es.parse_phsc_listing(_fixture("wave2_phsc_engg.html"), engg_page)
    assert len(engg_notices) == 1
    assert engg_notices[0]["reference"] == "etender/PHSC/EE(W)/2026-27"
    assert engg_notices[0]["listed_start_date"] == "2026-12-07"
    assert engg_notices[0]["listed_end_date"] == "2026-12-30"
    assert engg_notices[0]["listing_section"] == "engg"
    assert avs.document_route(engg_notices[0]["url"]) == (engg_notices[0]["url"], "doc")

    # Strict PHSC document_route rejections
    assert avs.document_route("https://www.phsc.punjab.gov.in/sites/default/files/Notice.pdf") == (
        "https://phsc.punjab.gov.in/sites/default/files/Notice.pdf",
        "pdf",
    )
    assert avs.document_route("http://phsc.punjab.gov.in/sites/default/files/2026-12/a.pdf") is None
    assert avs.document_route("https://phsc.punjab.gov.in/other/a.pdf") is None
    assert avs.document_route("https://phsc.punjab.gov.in/sites/default/files/../secret.pdf") is None
    assert avs.document_route("https://phsc.punjab.gov.in/sites/default/files/2026-12/a.pdf?v=1") is None


def test_phsc_fetch_uses_robots_and_strict_tls_legacy_renegotiation(monkeypatch):
    proc_html = _fixture("wave2_phsc_procurement.html")
    calls = []
    monkeypatch.setattr(es, "check_robots", lambda u, r, **kw: calls.append(("robots", u, r)))
    monkeypatch.setattr(es, "public_get", lambda u, **kw: proc_html.encode("utf-8"))

    fetched = es.PHSC_ADAPTER.fetch(es.PHSC_ADAPTER.plan()[0])
    assert len(fetched.data) == 5
    assert calls == [("robots", es.PHSC_PROCUREMENT_URL, f"{es.PHSC_ORIGIN}/robots.txt")]

    # Verify strict TLS verification remains intact for phsc.punjab.gov.in
    assert "phsc.punjab.gov.in" in public_http.LEGACY_RENEGOTIATION_HOSTS
    ctx = public_http.build_ssl_context("phsc.punjab.gov.in")
    assert ctx.check_hostname is True
    assert ctx.verify_mode == ssl.CERT_REQUIRED

    # Verify header drift raises PARSE_ERROR
    monkeypatch.setattr(es, "public_get", lambda u, **kw: proc_html.replace("BID No", "Ref").encode("utf-8"))
    with pytest.raises(FetchError) as exc_info:
        es.PHSC_ADAPTER.fetch(es.PHSC_ADAPTER.plan()[0])
    assert exc_info.value.error_code == "PARSE_ERROR"


def test_wave2_module_has_no_tls_weakening_or_antibot_bypass():
    source = Path(es.__file__).read_text(encoding="utf-8")
    for forbidden in ("CERT_NONE", "check_hostname=False", "check_hostname = False", "ignore_https_errors=True", "verify=False"):
        assert forbidden not in source
