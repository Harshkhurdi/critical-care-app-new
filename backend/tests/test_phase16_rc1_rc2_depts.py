"""Phase 16 regression tests: RC-1 generalized HLL schedules, RC-2 standalone DOC/DOCX, RC-3/RC-4, and GeM state dept discovery."""

from pathlib import Path
import hashlib
import pytest

from critical_app.adapters.gem import (
    REGIONAL_BY_KEY,
    REGIONAL_QUERIES,
    REGIONAL_QUERY_STRIDE,
    advanced_payload,
)
from critical_app.adapters.regional_institutions import HITES_OUTSIDE_SITE
from critical_app.delivery_geography import classify_delivery
from critical_app.document_extract import (
    DOCUMENT_TYPES,
    PARSER_VERSION,
    extract_consignee_site_table,
    extract_document,
    item_suggestion,
)
from critical_app.hll_hp_delivery import (
    apply_generalized_hll_schedule,
    extract_hll_consignee_schedule,
)


def test_parser_version_and_standalone_doc_docx_supported():
    assert PARSER_VERSION == "official-layout-18"
    assert "doc" in DOCUMENT_TYPES
    assert "docx" in DOCUMENT_TYPES


def test_campus_geography_awantipora_rewari_and_hp_hospitals():
    awantipora = classify_delivery("AIIMS Awantipora, Jammu & Kashmir")
    assert (awantipora.status, awantipora.region_key, awantipora.district) == ("verified", "jammu-and-kashmir", "Pulwama")

    rewari = classify_delivery("AIIMS Rewari, Haryana")
    assert (rewari.status, rewari.region_key, rewari.district) == ("verified", "haryana", "Rewari")

    for site, expected_district in (
        ("Dr. RKGMC Tanda", "Kangra"),
        ("SLBSGMC Mandi", "Mandi"),
        ("RH Una", "Una"),
        ("CH Ghawandal", "Bilaspur"),
        ("AIMSS Chamiyana", "Shimla"),
    ):
        geo = classify_delivery(site)
        assert (geo.status, geo.region_key, geo.district) == ("verified", "himachal-pradesh", expected_district)


def test_hites_outside_site_does_not_exclude_aiims_awantipora():
    assert HITES_OUTSIDE_SITE.search("AIIMS Awantipora") is None
    assert HITES_OUTSIDE_SITE.search("AIIMS Bhopal") is not None


def test_rc3_advanced_multipara_monitor_with_continuous_cardiac_output():
    item = item_suggestion("High End Advanced Multipara Monitor with continuous cardiac output Monitoring", "Page 1")
    assert item is not None
    assert item["category"] == "PATIENT_MONITORS"


def test_extract_consignee_site_table_pmssy_multiline():
    sample = """
    Free Delivery at Consignee’s Site(s)
    Sl. No.
    Name of Hospital and Address
    State
    AIIMS Kalyani
    West Bengal
    AIIMS Bilaspur
    Himachal Pradesh
    AIIMS Rewari
    Haryana
    AIIMS Awantipora
    Jammu & Kashmir
    AIIMS Bathinda
    Punjab
    All other new AIIMS / GMCs getting established under various phases of PMSSY
    """
    rows = extract_consignee_site_table(sample)
    addresses = [addr for addr, _ in rows]
    assert "AIIMS Bilaspur, Himachal Pradesh" in addresses
    assert "AIIMS Rewari, Haryana" in addresses
    assert "AIIMS Awantipora, Jammu & Kashmir" in addresses
    assert "AIIMS Bathinda, Punjab" in addresses


def test_standalone_doc_extraction_on_stored_hites_pmssy_files():
    docs = Path("/Users/harshkhurdi/Documents/critical-app/.runtime/documents")
    f1 = docs / "9b/9b091de14438b7f7b7280088c36de3b16d9671e5e2a6aa8997f3115f3fdd25c1"
    f2 = docs / "57/577d02e7c17a02759b188de7a8e97ce13e58045a2152c2725068b2bbabe7c99a"
    if not (f1.is_file() and f2.is_file()):
        pytest.skip("Stored HITES PMSSY .doc originals not present in this environment")
    r1 = extract_document(f1.read_bytes(), "doc")
    r1_regions = {d["geography"]["region_key"] for d in r1["destinations"] if d["geography"]["status"] == "verified"}
    assert {"himachal-pradesh", "haryana", "jammu-and-kashmir", "punjab"} <= r1_regions

    r2 = extract_document(f2.read_bytes(), "doc")
    r2_regions = {d["geography"]["region_key"] for d in r2["destinations"] if d["geography"]["status"] == "verified"}
    assert {"haryana", "jammu-and-kashmir"} <= r2_regions


def test_apply_generalized_hll_schedule_preserves_administrative_consignee():
    base = {
        "items": [{"description": "ICU VENTILATOR", "category": "VENTILATORS", "quantity": None}],
        "fields": {"consignee": {"value": "695012, HLL LIFECARE LTD, THIRUVANANTHAPURAM", "location": "Page 2"}},
        "destinations": [],
    }
    schedule = {
        "atc_url": "https://fulfilment.gem.gov.in/contract/slafds?fileDownloadPath=SLA_UPLOAD_PATH/2026/Dec/GEM_2026_B_8351612/CLM0010/ATC118.pdf",
        "atc_digest": "a" * 64,
        "pages": [66],
        "items": [
            {"description": "ICU VENTILATOR", "category": "VENTILATORS", "quantity": 55, "unit": "pieces", "location": "Page 66 · Section P · row 1"},
            {"description": "PORTABLE VENTILATOR", "category": "VENTILATORS", "quantity": 5, "unit": "pieces", "location": "Page 66 · Section P · row 2"},
            {"description": "INFUSION PUMP", "category": "INFUSION_PUMPS", "quantity": 5, "unit": "pieces", "location": "Page 66 · Section P · row 5"},
        ],
        "destinations": [
            {"address": "Dr. RKGMC Tanda, Himachal Pradesh", "consignee_name": "Dr. RKGMC Tanda", "geography": {"status": "verified", "region_key": "himachal-pradesh", "district": "Kangra", "state": "Himachal Pradesh"}, "quantity": 11},
        ],
    }
    merged = apply_generalized_hll_schedule(base, schedule)
    assert merged is not None
    assert sum(i["quantity"] for i in merged["items"]) == 65
    assert merged["fields"]["gem_administrative_consignee"]["value"].startswith("695012")
    assert merged["destinations"][0]["geography"]["region_key"] == "himachal-pradesh"


def test_gem_state_department_queries_all_six_regions_and_payload():
    expected_keys = (
        "dept-punjab-health",
        "dept-haryana-health",
        "dept-jk-health",
        "dept-chandigarh-health",
        "dept-hp-health",
        "dept-uk-health",
    )
    assert len(REGIONAL_QUERIES) < REGIONAL_QUERY_STRIDE
    for key in expected_keys:
        ordinal, query = REGIONAL_BY_KEY[key]
        assert ordinal > 85
        assert query.form == "buyer-state"
        assert query.value == "N/A"
        assert query.department
        payload = advanced_payload(query, "2026-12-07", "2027-01-06", 1)
        assert payload["searchType"] == "ministry-search"
        assert payload["buyerState"] == query.parent
        assert payload["organization"] == "N/A"
        assert payload["department"] == query.department
