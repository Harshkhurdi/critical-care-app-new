"""Phase 12 regression tests for Expandable Buyer Watchlist and GeM Category/BOQ/Buyer Discovery."""

from datetime import date, timedelta
from email.message import Message
from http.client import RemoteDisconnected
from io import BytesIO
import json
from urllib.error import HTTPError
from urllib.request import Request

import pytest
from sqlalchemy import text

from critical_app import buyer_watchlist as bw
from critical_app import overview
from critical_app.adapters import gem, listings, public_http
from critical_app.adapters.types import FetchError, FetchedPage, PageSpec
from critical_app.database import database_engine
from tests.test_foundation import migrate, test_schema  # noqa: F401
from tests.test_gem import results, row


# =============================================================================
# 1. Expandable Institutional Buyer Watchlist
# =============================================================================


def test_watchlist_covers_all_six_target_regions_and_national_agencies():
    summary = bw.watchlist_summary()
    assert set(summary["region_groups"]) == {
        "punjab",
        "haryana",
        "jammu-and-kashmir",
        "chandigarh",
        "himachal-pradesh",
        "uttarakhand",
        "national",
    }
    assert summary["total_buyers"] >= 58

    required_samples = [
        # Punjab (priority 1)
        ("Punjab Health Systems Corporation Mohali", "phsc", "punjab"),
        ("All India Institute of Medical Sciences, Bathinda", "aiims-bathinda", "punjab"),
        ("Dr. B.R. Ambedkar State Institute of Medical Sciences Mohali", "aims-mohali", "punjab"),
        ("Punjab Institute of Liver and Biliary Sciences (PILBS)", "pilbs-mohali", "punjab"),
        ("Government Medical College, Patiala", "gmc-patiala", "punjab"),
        ("Rajindra Hospital Patiala", "rajindra-hospital", "punjab"),
        ("GMC Amritsar", "gmc-amritsar", "punjab"),
        ("Guru Nanak Dev Hospital Amritsar (GNDH)", "gndh-amritsar", "punjab"),
        ("BFUHS / GGSMCH Faridkot", "bfuhs-ggsmch-faridkot", "punjab"),
        ("Homi Bhabha Cancer Hospital Mullanpur", "hbch-punjab", "punjab"),
        ("PGIMER Satellite Centre Sangrur", "pgimer-sangrur", "punjab"),
        ("ESIC Model Hospital Ludhiana", "esic-ludhiana", "punjab"),
        ("Bhakra Beas Managemet Board Nangal", "bbmb-nangal", "punjab"),
        # Haryana
        ("Haryana Medical Services Corporation Limited (HMSCL)", "hmscl", "haryana"),
        ("Directorate of Medical Education & Research Haryana", "dmer-haryana", "haryana"),
        ("Pt. B.D. Sharma PGIMS Rohtak / UHSR", "pgims-rohtak", "haryana"),
        ("Maharaja Agrasen Medical College Agroha", "mamc-agroha", "haryana"),
        ("Kalpana Chawla Government Medical College Karnal", "kcgmc-karnal", "haryana"),
        ("BPS GMC Khanpur Kalan", "bps-gmc-khanpur", "haryana"),
        ("National Cancer Institute AIIMS Jhajjar", "nci-aiims-jhajjar", "haryana"),
        ("ESIC Medical College Faridabad", "esic-haryana", "haryana"),
        ("ESIC Hospital IMT Manesar", "esic-haryana", "haryana"),
        ("Command Hospital (Western Command) Chandimandir", "command-hospital-chandimandir", "haryana"),
        ("Divisional Railway Hospital Ambala", "ambala-railway", "haryana"),
        # Jammu & Kashmir
        ("Jammu and Kashmir Medical Supplies Corporation Ltd (JKMSCL)", "jkmscl", "jammu-and-kashmir"),
        ("Health and Medical Education Department Jammu and Kashmir", "hme-jk", "jammu-and-kashmir"),
        ("National Health Mission J&K", "nhm-jk", "jammu-and-kashmir"),
        ("Sher-i-Kashmir Institute of Medical Sciences Soura", "skims-soura", "jammu-and-kashmir"),
        ("Government Medical College Jammu", "gmc-jammu", "jammu-and-kashmir"),
        ("Government Medical College Srinagar", "gmc-srinagar", "jammu-and-kashmir"),
        ("AIIMS Vijaypur Jammu", "aiims-vijaypur-jammu", "jammu-and-kashmir"),
        ("166 Military Hospital Jammu", "mh-jammu-udhampur", "jammu-and-kashmir"),
        ("Command Hospital Northern Command Udhampur", "mh-jammu-udhampur", "jammu-and-kashmir"),
        # Chandigarh
        ("Post Graduate Institute of Medical Education and Research Chandigarh", "pgimer-chandigarh", "chandigarh"),
        ("Government Medical College and Hospital Sector 32 Chandigarh", "gmch-32", "chandigarh"),
        ("GMSH-16 Chandigarh", "gmsh-16", "chandigarh"),
        ("Directorate of Health Services Chandigarh", "chandigarh-health", "chandigarh"),
        # Himachal Pradesh
        ("Himachal Pradesh Medical Services Corporation Limited (HPMSCL)", "hpmscl", "himachal-pradesh"),
        ("AIIMS Bilaspur", "aiims-bilaspur", "himachal-pradesh"),
        ("IGMC Shimla", "igmc-shimla", "himachal-pradesh"),
        ("Atal Institute of Medical Super Specialities Chamiana", "aimss-chamiana", "himachal-pradesh"),
        ("Dr. Rajendra Prasad Government Medical College Tanda", "rpgmc-tanda", "himachal-pradesh"),
        ("SLBSGMCH Nerchowk", "slbsgmch-nerchowk", "himachal-pradesh"),
        ("Dr. Radhakrishnan Government Medical College Hamirpur", "gmc-hamirpur", "himachal-pradesh"),
        ("Dr Yashwant Singh Parmar Medical College Nahan", "gmc-nahan", "himachal-pradesh"),
        ("Pt. Jawahar Lal Nehru Government Medical College Chamba", "gmc-chamba", "himachal-pradesh"),
        ("ESIC Model Hospital Baddi", "esic-baddi", "himachal-pradesh"),
        # Uttarakhand
        ("AIIMS Rishikesh", "aiims-rishikesh", "uttarakhand"),
        ("AIIMS Satellite Centre Kichcha", "aiims-rishikesh", "uttarakhand"),
        ("Government Doon Medical College Dehradun", "gdmc-dehradun", "uttarakhand"),
        ("GMC Haldwani", "gmc-haldwani", "uttarakhand"),
        ("VCSGGMC Srinagar Garhwal", "gmc-srinagar-garhwal", "uttarakhand"),
        ("Uttarakhand Health and Family Welfare Society Dehradun", "nhm-uttarakhand", "uttarakhand"),
        ("Medical Health and Family Welfare Department Uttarakhand", "dme-dghfw-uttarakhand", "uttarakhand"),
        ("ESIC Hospital Rudrapur", "esic-rudrapur", "uttarakhand"),
        ("Military Hospital Dehradun", "mh-dehradun", "uttarakhand"),
        # National
        ("HLL Lifecare Limited", "hll", "national"),
        ("HLL Infra Tech Services Limited (HITES)", "hites", "national"),
        ("Tata Memorial Centre Mumbai", "tmc", "national"),
        ("Employees State Insuarnce Corporation", "esic", "national"),
        ("DG Armed Forces Medical Service", "afms", "national"),
        ("Indian Railways / IREPS", "indian-railways-ireps", "national"),
    ]

    for sample_text, expected_key, expected_group in required_samples:
        match = bw.match_watchlist_buyer(sample_text)
        assert match is not None, f"Expected watchlist match for {sample_text!r}"
        assert match["buyer_key"] == expected_key, f"{sample_text!r} matched {match['buyer_key']!r} != {expected_key!r}"
        assert match["region_group"] == expected_group
        assert match["department_hierarchy"]
        assert match["known_delivery_regions"]
        assert match["verifies_delivery"] is False
        assert "explanation" in match and match["explanation"]


def test_watchlist_specificity_disambiguation_and_zero_false_positives():
    # Regional campus/unit ALWAYS wins over pan-India or parent umbrella.
    assert bw.match_watchlist_buyer("ESIC Model Hospital Ludhiana")["buyer_key"] == "esic-ludhiana"
    assert bw.match_watchlist_buyer("ESIC Hospital Kolkata")["buyer_key"] == "esic"
    assert bw.match_watchlist_buyer("ESIC Hospital Kolkata")["delivery_scope"] == "pan_india"

    assert bw.match_watchlist_buyer("PGIMER Satellite Centre Sangrur")["buyer_key"] == "pgimer-sangrur"
    assert bw.match_watchlist_buyer("Homi Bhabha Cancer Hospital Mullanpur, Tata Memorial Centre")["buyer_key"] == "hbch-punjab"
    assert bw.match_watchlist_buyer("Command Hospital Chandimandir (AFMS)")["buyer_key"] == "command-hospital-chandimandir"
    assert bw.match_watchlist_buyer("Divisional Railway Hospital Ambala, Northern Railway")["buyer_key"] == "ambala-railway"

    # Srinagar J&K vs Srinagar Garhwal (Uttarakhand) disambiguation.
    uk_srinagar = bw.match_watchlist_buyer("Government Medical College Srinagar Garhwal Uttarakhand")
    assert uk_srinagar["buyer_key"] == "gmc-srinagar-garhwal"
    assert uk_srinagar["region_group"] == "uttarakhand"

    jk_srinagar = bw.match_watchlist_buyer("Government Medical College Srinagar, Jammu and Kashmir")
    assert jk_srinagar["buyer_key"] == "gmc-srinagar"
    assert jk_srinagar["region_group"] == "jammu-and-kashmir"

    # Non-target institutions and unrelated acronyms must never falsely match.
    for unrelated in (
        "",
        None,
        "All India Institute of Medical Sciences Raipur",
        "AIIMS Patna",
        "AIIMS Guwahati",
        "Government Medical College Nagpur",
        "Thane Municipal Corporation (TMC)",
        "Civil Hospital Amdavad",
        "Oil and Natural Gas Corporation Limited",
        "Office chairs and stationery",
    ):
        assert bw.match_watchlist_buyer(unrelated) is None, f"Unexpected false match for {unrelated!r}"

    # Overview integration delegates cleanly to buyer_watchlist.match_watchlist_buyer.
    assert overview.match_watchlist_institution("PHSC Punjab", None, "GeM", "ICU Ventilator") == "PHSC Punjab"
    assert overview.match_watchlist_institution("AIIMS Raipur", "492099, Chhattisgarh", "GeM", "Ventilator") is None


def test_watchlist_expandability_validation_without_mutating_canonical_registry():
    original_count = len(bw.WATCHLIST_BUYERS)
    custom = bw.WatchlistBuyer(
        key="aiims-rewari-majra",
        canonical_name="AIIMS Rewari",
        official_name="All India Institute of Medical Sciences, Majra, Rewari",
        short_name="AIIMS Rewari",
        region_group="haryana",
        known_delivery_regions=("haryana",),
        department_hierarchy=("Ministry of Health and Family Welfare", "AIIMS", "AIIMS Rewari"),
        aliases=("AIIMS Rewari", "AIIMS Majra Rewari"),
    )
    expanded = bw.expand_watchlist([custom])
    assert len(bw.WATCHLIST_BUYERS) == original_count
    assert len(expanded) == original_count + 1
    assert bw.match_watchlist_buyer("AIIMS Majra Rewari") is None
    matched = bw.match_watchlist_buyer("Procurement for AIIMS Majra Rewari", buyers=expanded)
    assert matched is not None and matched["buyer_key"] == "aiims-rewari-majra"

    with pytest.raises(ValueError, match="Duplicate"):
        bw.expand_watchlist([bw.WATCHLIST_BY_KEY["phsc"]])
    with pytest.raises(ValueError, match="region_group"):
        bw.expand_watchlist([bw.WatchlistBuyer(
            key="bad-region", canonical_name="Bad", official_name="Bad", short_name="Bad",
            region_group="mars", known_delivery_regions=("punjab",),
            department_hierarchy=("Gov",), aliases=("Bad",),
        )])


# =============================================================================
# 2. GeM Checkpoint Preservation & Comprehensive Category / BOQ / Buyer Queries
# =============================================================================


def test_gem_preserves_all_existing_checkpoints_and_adds_categories_boq_and_buyers():
    adapter = gem.GeMAdapter()
    start = date(2026, 12, 6)

    # Quick scan stays strictly 5 equipment terms.
    assert len(adapter.plan()) == 5
    assert [p.key for p in adapter.plan()] == [
        "gem-ventilators",
        "gem-defibrillators",
        "gem-patient-monitors",
        "gem-c-arm",
        "gem-infusion-pumps",
    ]

    # Existing 19 DEEP_SEARCH_TERMS keep exact ordinals 1..19 and total < 100.
    original_deep_keys = [
        "gem-ventilators", "gem-defibrillators", "gem-patient-monitors", "gem-c-arm",
        "gem-infusion-pumps", "gem-icu-ventilators", "gem-biphasic-defibrillators",
        "gem-multipara-monitors", "gem-mobile-c-arm", "gem-volumetric-pumps",
        "gem-syringe-pumps", "gem-hospital-equipment", "gem-medical-equipment-boq",
        "gem-aed", "gem-multiparameter-monitor", "gem-bedside-monitor",
        "gem-icu-monitor", "gem-vital-signs-monitor", "gem-icu-equipment",
    ]
    assert list(gem.DEEP_SEARCH_TERMS)[:19] == original_deep_keys
    assert [gem.GeMAdapter.query_numbers[k] for k in original_deep_keys] == list(range(1, 20))
    assert len(gem.DEEP_SEARCH_TERMS) < 100

    # Existing 39 REGIONAL_QUERIES keep exact checkpoint indices 1..39 and total < REGIONAL_QUERY_STRIDE.
    assert len(gem.REGIONAL_QUERIES) < gem.REGIONAL_QUERY_STRIDE
    assert gem.REGIONAL_BY_KEY["icu-ventilators-v2"][0] == 1
    assert gem.REGIONAL_BY_KEY["pgimer-chandigarh"][0] == 2
    assert gem.REGIONAL_BY_KEY["boq-medical-equipment"][0] == 27
    assert gem.REGIONAL_BY_KEY["neonatal-ventilators"][0] == 34
    assert gem.REGIONAL_BY_KEY["multipara-high-end-alt"][0] == 39

    # New clinical categories appended cleanly from index 40+.
    category_values = {q.value for q in gem.REGIONAL_QUERIES if q.form == "category"}
    for live_category in (
        "home_medi_resp_posi_icuv",
        "home_medi_resp_posi_neon",
        "home_medi_resp_posi_port",
        "home_medi_resp_posi_tran",
        "home_medi_resp_posi_vent",
        "home_medi_resp_posi_ve77388422",
        "home_medi_resp_posi_noni",
        "home_me11112750_me34755705_me07567488_carm",
        "home_medi_emer_mobi_noni",
    ):
        assert live_category in category_values

    # All 14 generic/custom BOQ terms covered in both Deep and Comprehensive plans.
    expected_generic_terms = {
        "Medical Equipment", "Hospital Equipment", "ICU Equipment", "NICU", "PICU",
        "Critical Care", "Emergency Equipment", "Trauma Centre", "OT Equipment",
        "Cardiac Equipment", "Anaesthesia", "Biomedical Equipment",
        "Custom Bid for Goods", "BOQ",
    }
    deep_generic_values = {
        gem.DEEP_SEARCH_TERMS[k].lower()
        for k in gem.DEEP_SEARCH_TERMS
        if gem.deep_query_discovery_layer(k) == "generic_boq"
    }
    comp_generic_values = {
        q.value.lower()
        for q in gem.REGIONAL_QUERIES
        if q.form == "generic-boq" and gem.regional_query_discovery_layer(q) == "generic_boq"
    }
    for term in expected_generic_terms:
        assert term.lower() in comp_generic_values
        assert term.lower() in deep_generic_values or any(term.lower() in v for v in deep_generic_values)

    # All 15 buyer-anchored GeM queries covered in both Deep and Comprehensive plans,
    # including exact server-side ministry/buyer-state org anchors for SKIMS, HLL, HITES, AFMS, and Punjab priority buyers.
    expected_deep_buyers = {
        "AIIMS Bathinda", "AIIMS Vijaypur", "AIIMS Bilaspur", "AIIMS Rishikesh",
        "PGIMER", "GMCH Chandigarh", "PGIMS Rohtak", "SKIMS", "JKMSCL",
        "PHSC", "HMSCL", "HPMSCL", "HLL", "HITES", "AFMS",
    }
    expected_buyer_watchlist_keys = {
        "aiims-bathinda", "aiims-vijaypur-jammu", "aiims-bilaspur", "aiims-rishikesh",
        "pgimer-chandigarh", "gmch-32", "pgims-rohtak", "skims-soura", "jkmscl",
        "phsc", "hmscl", "hpmscl", "hll", "hites", "afms",
        "bfuhs-ggsmch-faridkot", "aims-mohali", "gmc-amritsar",
    }
    deep_buyer_values = {
        gem.DEEP_SEARCH_TERMS[k]
        for k in gem.BUYER_ANCHORED_DEEP_KEYS
    }
    comp_buyer_queries = [q for q in gem.REGIONAL_QUERIES if q.watchlist_buyer_key]
    assert expected_deep_buyers <= deep_buyer_values
    assert expected_buyer_watchlist_keys <= {q.watchlist_buyer_key for q in comp_buyer_queries}
    by_key = {q.key: q for q in gem.REGIONAL_QUERIES}
    assert by_key["buyer-hll"].form == "ministry" and by_key["buyer-hll"].value == "HLL Lifecare Limited"
    assert by_key["buyer-hites"].form == "ministry" and by_key["buyer-hites"].value == "HLL INFRA TECH SERVICES Limited"
    assert by_key["buyer-afms"].form == "ministry" and by_key["buyer-afms"].value == "DG Armed Forces Medical Service"
    assert by_key["buyer-skims"].form == "buyer-state" and by_key["buyer-skims"].parent == "JAMMU & KASHMIR"
    for key, buyer_key in gem.BUYER_ANCHORED_DEEP_KEYS.items():
        assert buyer_key in bw.WATCHLIST_BY_KEY
        assert gem.deep_query_discovery_layer(key) == "buyer_watchlist"
    for query in comp_buyer_queries:
        assert query.watchlist_buyer_key in bw.WATCHLIST_BY_KEY
        assert gem.regional_query_discovery_layer(query) == "buyer_watchlist"

    # Comprehensive plan: unique keys, unique numbers, valid round-trip regional_position.
    plans = adapter.plan_comprehensive(start)
    assert len({p.key for p in plans}) == len(plans)
    assert len({p.number for p in plans}) == len(plans)
    assert plans[0].key == f"deep:regional-icu-ventilators-v2:w0:{start.isoformat()}:{(start + timedelta(days=29)).isoformat()}:1"
    assert plans[0].number == gem.encode_regional_page_number(1, 0, 1)
    assert adapter.accepts_page(PageSpec(plans[0].key, 1001, plans[0].url))
    for page in plans:
        assert adapter.accepts_page(page)
        pos = adapter.regional_position(page)
        assert pos is not None
        query = pos[0]
        expected_url = gem.LISTING if query.form in gem.KEYWORD_REGIONAL_FORMS else gem.ADVANCED
        assert page.url == expected_url
        wrong_url = gem.ADVANCED if expected_url == gem.LISTING else gem.LISTING
        assert not adapter.accepts_page(PageSpec(page.key, page.number, wrong_url))


# =============================================================================
# 3. Generic/Custom BOQ Routing, Buyer Metadata & Non-Confirmation Guarantees
# =============================================================================


@pytest.mark.parametrize("text", [
    "Medical Equipment",
    "Hospital Equipment",
    "ICU Equipment",
    "Supply of NICU Equipment",
    "PICU Medical Equipment BOQ",
    "Critical Care Equipment Package",
    "Emergency Equipment",
    "Trauma Centre Equipment",
    "OT Equipment",
    "Cardiac Equipment",
    "Anaesthesia Equipment",
    "Biomedical Equipment",
    "Custom Bid for Goods - ICU and Trauma Centre",
    "Supply and Installation of ICU & Operation Theatre Equipment",
])
def test_generic_medical_boq_titles_route_as_unconfirmed_candidates_only(text):
    assert listings.is_generic_medical_package(text) is True
    notices, _ = gem.parse_result_page(
        results([row(b_category_name=["Custom Bid for Goods"], bbt_title=[text])]),
        1,
        discovery_layer="generic_boq",
        query_key="generic-medical-equipment",
    )
    notice, = notices
    assert notice["categories"] == []
    assert notice["potential_medical"] is True
    assert notice["discovery_layer"] == "generic_boq"
    assert notice["candidate_reason"] == "generic_medical_bundle"


@pytest.mark.parametrize("cat,title", [
    ("Custom Bid for Goods", "Office chairs"),
    ("Custom Bid for Services", "ICU Equipment"),
    ("Procurement of Medical Furniture for AIIMS, Rewari", ""),
    ("ICU Bed motorized with mattress and table", "Medical furniture"),
    ("Ceiling suspended OT light,Consumables,Accessories,1st year of CMC", "Ceiling Suspended OT Light"),
    ("Customized AMC/CMC for Pre-owned Products - AMC FOR VENTILATOR", ""),
    ("Customized AMC/CMC for Pre-owned Products - ANESTHESIA MACHINE- DRAGER, FABIUS GS, ICU VENTILATOR -", ""),
    ("Supply and Installation of Air Handling Units (AHU) to Critical Care Blocks", ""),
    ("Anaesthesia Workstation (V3)", ""),
    ("Ventilator Drive,Cock,Seal Ring NBR 90-S-16", "BOQ 26"),
    ("Disposable Ventilator Tubing Dual Heated", "Disposable"),
])
def test_non_qualifying_and_service_traps_never_flag_as_generic_medical_candidates(cat, title):
    notices, _ = gem.parse_result_page(
        results([row(b_category_name=[cat], bbt_title=[title] if title else None)]),
        1,
        discovery_layer="generic_boq",
        query_key="generic-custom-bid-goods",
    )
    notice, = notices
    assert notice["categories"] == []
    assert not notice.get("potential_medical")


def test_truncated_multi_item_boq_recovers_device_from_bd_category_name():
    truncated = row(
        b_bid_number=["GEM/2026/B/8400001"],
        b_category_name=["Deep Freezer ILR 300 Ltr,Trolley Stretcher,Wheelchairs,Centrifuge,Microscope,Autoclave,Hot Air Ove"],
        bd_category_name=[
            "Deep Freezer ILR 300 Ltr,Trolley Stretcher,Wheelchairs,Centrifuge,Microscope,Autoclave,"
            "Hot Air Oven,Biphasic Defibrillator,Disposable Ventilator Tubing Dual Heated"
        ],
        bbt_title=["BOQ114"],
        ba_official_details_deptName=["Health and Family Welfare Department Jammu and Kashmir"],
    )
    notices, _ = gem.parse_result_page(results([truncated]), 1, discovery_layer="generic_boq")
    notice, = notices
    assert notice["categories"] == ["DEFIBRILLATORS"]
    assert notice["watchlist_match"]["buyer_key"] == "hme-jk"
    assert notice["watchlist_match"]["verifies_delivery"] is False


def test_buyer_anchored_discovery_surfaces_opaque_boq_and_never_auto_confirms_in_db(test_schema, monkeypatch):
    migrate()
    adapter = gem.GeMAdapter()
    page = next(
        p for p in adapter.plan_comprehensive(date(2026, 12, 6))
        if p.key.startswith("deep:regional-buyer-aiims-bathinda:")
    )
    monkeypatch.setattr(gem, "check_robots", lambda *_: None)
    payload = results([
        # 1. Opaque Custom Bid for Goods from AIIMS Bathinda -> unconfirmed candidate for doc check
        row(
            b_id=[9100001],
            b_bid_number=["GEM/2026/B/9100001"],
            b_category_name=["Custom Bid for Goods"],
            bbt_title=["BOQ-04"],
            b_cat_id=["home_boq_boql_boql_boq"],
            bd_details_is_boq=[True],
            ba_official_details_minName=["Ministry of Health and Family Welfare"],
            ba_official_details_deptName=["All India Institute of Medical Sciences (AIIMS)"],
        ),
        # 2. Misfiled clinical item under Custom Bid from AIIMS Bathinda -> review-only category
        row(
            b_id=[9100002],
            b_bid_number=["GEM/2026/B/9100002"],
            b_category_name=["Custom Bid for Goods"],
            bbt_title=["Multipara Monitor for AIIMS Bathinda"],
            ba_official_details_deptName=["All India Institute of Medical Sciences Bathinda"],
        ),
        # 3. Non-qualifying OT light CMC -> excluded from candidate creation
        row(
            b_id=[9100003],
            b_bid_number=["GEM/2026/B/9100003"],
            b_category_name=["Ceiling suspended OT light, 1st year of CMC"],
            bbt_title=["Ceiling Suspended OT Light"],
            ba_official_details_deptName=["All India Institute of Medical Sciences Bathinda"],
        ),
        # 4. Unrelated ministry token hit on full-text search -> must NOT be attributed to AIIMS Bathinda or flagged!
        row(
            b_id=[9100004],
            b_bid_number=["GEM/2026/B/9100004"],
            b_category_name=["Custom Bid for Goods"],
            bbt_title=["BOQ-99"],
            bd_details_is_boq=[True],
            ba_official_details_minName=["Ministry of Electronics and Information Technology"],
            ba_official_details_deptName=["Department of Electronics and Information Technology"],
        ),
    ]).encode()
    monkeypatch.setattr(gem, "submit_search", lambda term, ordinal=None: payload)

    fetched = adapter.fetch(page)
    assert len(fetched.data) == 4
    opaque, misfiled, excluded, unrelated_dept = fetched.data
    assert opaque["discovery_layer"] == "buyer_watchlist"
    assert opaque["categories"] == []
    assert opaque["potential_medical"] is True
    assert opaque["candidate_reason"] == "buyer_watchlist_generic_boq"
    assert opaque["watchlist_match"]["buyer_key"] == "aiims-bathinda"
    assert opaque["watchlist_match"]["match_kind"] == "query_anchor"
    assert opaque["watchlist_match"]["verifies_delivery"] is False

    assert misfiled["categories"] == ["PATIENT_MONITORS"]
    assert misfiled["watchlist_match"]["buyer_key"] == "aiims-bathinda"
    assert misfiled["watchlist_match"]["match_kind"] in {"canonical_name", "alias", "pattern"}
    assert misfiled["watchlist_match"]["verifies_delivery"] is False

    assert excluded["categories"] == []
    assert not excluded.get("potential_medical")

    assert unrelated_dept["categories"] == []
    assert not unrelated_dept.get("potential_medical")
    assert "watchlist_match" not in unrelated_dept

    with database_engine().begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO sources(key,name,url) VALUES ('gem','GeM','https://bidplus.gem.gov.in/all-bids')"
        )
        persisted = adapter.persist(conn.connection.driver_connection, fetched)
        assert persisted.candidates == 2
        assert persisted.observation_count == 4

        rows = conn.execute(text("""
            SELECT official_id, title, review_state, procurement_status, deadline_verified
            FROM tenders ORDER BY official_id
        """)).mappings().all()
        assert len(rows) == 2
        for tender_row in rows:
            assert tender_row["review_state"] == "review"
            assert tender_row["procurement_status"] == "unknown"
            assert tender_row["deadline_verified"] is False

        # Strictly ZERO auto-confirmed equipment items and ZERO auto-verified regions.
        assert conn.execute(text("SELECT count(*) FROM tender_items WHERE classification='confirmed'")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM tender_regions")).scalar_one() == 0
        obs_payload = conn.execute(text("""
            SELECT payload FROM source_observations WHERE payload->>'reference'='GEM/2026/B/9100001'
        """)).scalar_one()
        assert obs_payload["discovery_layer"] == "buyer_watchlist"
        assert obs_payload["watchlist_match"]["buyer_key"] == "aiims-bathinda"
        assert obs_payload["watchlist_match"]["verifies_delivery"] is False


# =============================================================================
# 4. Pagination Integrity, Empty-404 Handling & Bounded DISCONNECT_BACKOFF
# =============================================================================


def _distinct_page(start_id: int, count: int, *, total: int, start: int) -> bytes:
    rows = [
        row(
            b_id=[start_id + idx],
            b_bid_number=[f"GEM/2026/B/{start_id + idx}"],
            b_category_name=["ICU Ventilators (V2)"],
            final_end_date_sort=["2026-12-15T12:00:00Z"],
        )
        for idx in range(count)
    ]
    return results(rows, total=total, start=start).encode()


def test_pagination_detects_repeated_pages_and_allows_single_row_boundary_overlap(monkeypatch):
    monkeypatch.setenv("CRITICALCARE_GEM_DEEP_PAGE_CAP", "3")
    adapter = gem.GeMAdapter()
    monkeypatch.setattr(gem, "check_robots", lambda *_: None)

    page1 = next(
        p for p in adapter.plan_comprehensive(date(2026, 12, 6))
        if p.key.startswith("deep:regional-generic-icu-equipment:")
    )

    # Page 1 returns 10 distinct bids; page 2 repeats the exact same 10 bids -> RESULT_SET_CHANGED.
    responses = {
        1: _distinct_page(8500001, 10, total=25, start=0),
        2: _distinct_page(8500001, 10, total=25, start=10),
    }
    monkeypatch.setattr(gem, "submit_search", lambda term, ordinal=None: responses[ordinal or 1])

    first = adapter.fetch(page1)
    assert len(first.data) == 10
    assert len(first.followups) == 1
    with pytest.raises(FetchError) as repeated:
        adapter.fetch(first.followups[0])
    assert repeated.value.error_code == "RESULT_SET_CHANGED"
    assert "repeated" in str(repeated.value).lower()

    # Normal boundary drift (1 overlapping bid + 9 new bids) is accepted cleanly.
    responses[2] = _distinct_page(8500010, 10, total=25, start=10)
    second = adapter.fetch(first.followups[0])
    assert len(second.data) == 10
    assert len(second.followups) == 1

    # Unexpected empty page after page 1 raises RESULT_SET_CHANGED.
    responses[3] = results([], total=20, start=20).encode()
    with pytest.raises(FetchError) as unexpected_empty:
        adapter.fetch(second.followups[0])
    assert unexpected_empty.value.error_code == "RESULT_SET_CHANGED"


def test_search_endpoint_handles_empty_404_on_page1_rejects_page2_and_preserves_disconnect_backoff(monkeypatch):
    empty_404 = json.dumps({"status": 0, "code": 404, "message": "No data found"}).encode()
    headers = Message()
    headers["Content-Type"] = "application/json"

    class Empty404Opener:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, 404, "Not Found", headers, BytesIO(empty_404))

    assert gem.request_body(Empty404Opener(), Request(gem.SEARCH, data=b"payload=ok"), {"application/json"}) == empty_404

    class Html404Opener:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, 404, "Not Found", headers, BytesIO(b"<p>Missing</p>"))

    with pytest.raises(FetchError) as html_err:
        gem.request_body(Html404Opener(), Request(gem.SEARCH, data=b"payload=ok"), {"application/json"})
    assert html_err.value.error_code == "HTTP_ERROR"

    # Adapter handles clean 0-result 404 envelope on page 1, rejects it on page 2.
    adapter = gem.GeMAdapter()
    monkeypatch.setattr(gem, "check_robots", lambda *_: None)
    monkeypatch.setattr(gem, "submit_search", lambda term, ordinal=None: empty_404)
    page1 = next(
        p for p in adapter.plan_comprehensive(date(2026, 12, 6))
        if p.key.startswith("deep:regional-buyer-hpmscl:")
    )
    fetched = adapter.fetch(page1)
    assert fetched.data == [] and fetched.reported_results == 0 and fetched.followups == ()

    query, window, start, end, _ = adapter.regional_position(page1)
    page2 = adapter.regional_page(query, window, start, end, 2)
    with pytest.raises(FetchError) as page2_empty:
        adapter.fetch(page2)
    assert page2_empty.value.error_code == "RESULT_SET_CHANGED"

    # Bounded DISCONNECT_BACKOFF retries remain intact on SEARCH POST requests.
    sleeps = []
    monkeypatch.setattr(public_http, "sleep", sleeps.append)
    monkeypatch.setattr(public_http, "DISCONNECT_BACKOFF", (0.1, 0.2))
    attempts = []

    class FlakySearchOpener:
        def open(self, request, timeout):
            attempts.append(request.full_url)
            if len(attempts) <= 2:
                raise RemoteDisconnected("closed")
            raise HTTPError(request.full_url, 404, "Not Found", headers, BytesIO(empty_404))

    assert gem.request_body(FlakySearchOpener(), Request(gem.SEARCH, data=b"payload=ok"), {"application/json"}) == empty_404
    assert len(attempts) == 3
    assert sleeps == [0.1, 0.2]
