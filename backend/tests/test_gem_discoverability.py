"""Deterministic tests for Wave 3 GeM discoverability, buyer coverage, and collision-free pagination."""

from datetime import date

from critical_app import buyer_watchlist as bw
from critical_app.adapters import gem
from critical_app.adapters.types import PageSpec
from tests.test_gem import results, row


def test_gem_timeouts_bumped_for_load_resilience():
    assert gem.SOCKET_TIMEOUT == 12
    assert gem.RESPONSE_TIMEOUT == 30


def test_all_14_remediated_authorities_plus_bbmb_and_gmsh16_have_gem_buyer_coverage():
    by_key = {q.key: q for q in gem.REGIONAL_QUERIES}
    assert len(by_key) == len(gem.REGIONAL_QUERIES), "Duplicate query keys in REGIONAL_QUERIES"

    # Every one of the 14 remediated authorities + bbmb-nangal + gmsh-sector16 must have an explicit
    # buyer/consignee query in REGIONAL_QUERIES mapped to a canonical watchlist buyer.
    expected_authority_queries = {
        "uttarakhand-medical-education": ("buyer-uk-medical-education", "dme-dghfw-uttarakhand"),
        "uttarakhand-health": ("buyer-uk-health-directorate", "dme-dghfw-uttarakhand"),
        "nhm-uttarakhand": ("buyer-nhm-uttarakhand", "nhm-uttarakhand"),
        "gmc-doon": ("buyer-gmc-doon", "gdmc-dehradun"),
        "gmc-haldwani": ("buyer-gmc-haldwani", "gmc-haldwani"),
        "gmc-almora": ("buyer-gmc-almora", "gmc-almora"),
        "gmc-srinagar-garhwal": ("buyer-gmc-srinagar-garhwal", "gmc-srinagar-garhwal"),
        "hnbumu": ("buyer-hnbumu", "hnbumu"),
        "gmc-nahan": ("gmc-nahan", "gmc-nahan"),
        "gmc-nahan-keyword": ("buyer-gmc-nahan", "gmc-nahan"),
        "hpmscl": ("buyer-hpmscl", "hpmscl"),
        "hmscl": ("buyer-hmscl", "hmscl"),
        "nhm-himachal": ("buyer-nhm-himachal", "nhm-himachal"),
        "gmc-hamirpur": ("buyer-gmc-hamirpur", "gmc-hamirpur"),
        "slbsgmch-nerchowk": ("buyer-slbsgmch-nerchowk", "slbsgmch-nerchowk"),
        "bbmb-nangal": ("buyer-bbmb-nangal", "bbmb-nangal"),
        "gmsh-sector16": ("buyer-gmsh-sector16", "gmsh-16"),
    }

    for authority, (query_key, expected_buyer_key) in expected_authority_queries.items():
        assert query_key in by_key, f"Missing GeM REGIONAL_QUERIES entry for {authority}: {query_key}"
        query = by_key[query_key]
        assert expected_buyer_key in bw.WATCHLIST_BY_KEY
        assert gem.REGIONAL_WATCHLIST_KEYS[query_key] == expected_buyer_key
        assert gem.regional_query_discovery_layer(query) == "buyer_watchlist"

    # Verify zero duplicate (form, value, parent, department) queries in REGIONAL_QUERIES
    signatures = [
        (q.form, q.value.strip().casefold(), q.parent.strip().casefold(), q.department.strip().casefold())
        for q in gem.REGIONAL_QUERIES
    ]
    assert len(signatures) == len(set(signatures)), "Duplicate query signature detected in REGIONAL_QUERIES"


def test_expanded_critical_care_keywords_covered_and_deduplicated():
    # All 28 requested clinical equipment keywords (C-arm uses GeM-verified "C Arm" without hyphen).
    expected_keywords = (
        "HFNC",
        "BiPAP",
        "CPAP",
        "ventilator",
        "multipara patient monitor",
        "central monitoring system",
        "defibrillator",
        "syringe infusion pump",
        "volumetric infusion pump",
        "ICU bed",
        "anaesthesia workstation",
        "C Arm",
        "ABG analyzer",
        "neonatal incubator",
        "radiant warmer",
        "phototherapy unit",
        "ECG machine",
        "ultrasound",
        "portable X-ray",
        "suction apparatus",
        "video laryngoscope",
        "oxygen concentrator",
        "medical gas pipeline",
        "autoclave",
        "OT table",
        "OT light",
        "dialysis machine",
        "crash cart",
    )

    deep_values = [v.strip().casefold() for v in gem.DEEP_SEARCH_TERMS.values()]
    assert len(deep_values) == len(set(deep_values)), "Duplicate search terms in DEEP_SEARCH_TERMS"
    assert len(gem.DEEP_SEARCH_TERMS) < 100

    for kw in expected_keywords:
        assert kw.casefold() in deep_values, f"Missing expanded keyword in DEEP_SEARCH_TERMS: {kw!r}"

    # Verify the 23 new Wave 3 equipment keywords also exist in REGIONAL_QUERIES as equipment-keyword
    eq_queries = [q for q in gem.REGIONAL_QUERIES if q.form == "equipment-keyword"]
    eq_values = [q.value.strip().casefold() for q in eq_queries]
    assert len(eq_values) == len(set(eq_values))
    assert len(eq_queries) == 23
    for q in eq_queries:
        assert gem.regional_query_discovery_layer(q) == "category"


def test_expanded_regional_queries_exceed_100_with_zero_pagination_collisions_and_stable_checkpoints():
    assert len(gem.REGIONAL_QUERIES) >= 100
    assert len(gem.REGIONAL_QUERIES) < gem.REGIONAL_QUERY_STRIDE

    # Preserve all historical Quick, Deep (1..51), and Regional (1..91) checkpoint ordinals
    assert list(gem.SEARCH_TERMS) == [
        "gem-ventilators",
        "gem-defibrillators",
        "gem-patient-monitors",
        "gem-c-arm",
        "gem-infusion-pumps",
    ]
    assert gem.GeMAdapter.query_numbers["gem-ventilators"] == 1
    assert gem.GeMAdapter.query_numbers["gem-icu-equipment"] == 19
    assert gem.GeMAdapter.query_numbers["gem-buyer-northern-railway-firozpur"] == 51
    assert gem.REGIONAL_BY_KEY["icu-ventilators-v2"][0] == 1
    assert gem.REGIONAL_BY_KEY["multipara-high-end-alt"][0] == 39
    assert gem.REGIONAL_BY_KEY["buyer-northern-railway-firozpur"][0] == 85
    assert gem.REGIONAL_BY_KEY["dept-uk-health"][0] == 91
    assert gem.REGIONAL_BY_KEY["buyer-uk-medical-education"][0] == 92

    adapter = gem.GeMAdapter()
    start = date(2026, 12, 14)

    # Zero collisions across ALL 126+ regional queries x all windows x ordinals 1..20
    seen_numbers: set[int] = set()
    seen_keys: set[str] = set()
    for query in gem.REGIONAL_QUERIES:
        index, _ = gem.REGIONAL_BY_KEY[query.key]
        for window in range(len(query.windows)):
            for ordinal in (1, 2, 10, 20):
                num = gem.encode_regional_page_number(ordinal, window, index)
                assert num not in seen_numbers, f"Collision at {query.key} w={window} ord={ordinal} -> {num}"
                seen_numbers.add(num)
                assert gem.decode_regional_page_number(num) == (ordinal, window, index)

    plans = adapter.plan_comprehensive(start)
    for page in plans:
        assert page.key not in seen_keys
        seen_keys.add(page.key)
        assert adapter.accepts_page(page)
        assert adapter.regional_position(page) is not None

    # Queries at index >= 100 work cleanly and reject forged legacy numbers
    high_idx_query = gem.REGIONAL_QUERIES[103]  # index 104 (first kw-*)
    high_page = next(p for p in plans if p.key.startswith(f"deep:regional-{high_idx_query.key}:"))
    assert high_page.url == gem.LISTING
    assert adapter.accepts_page(high_page)
    forged_legacy = PageSpec(high_page.key, 1000 * 1 + 104, high_page.url)
    assert not adapter.accepts_page(forged_legacy)


def test_equipment_keyword_regional_query_fetches_and_parses_cleanly(monkeypatch):
    adapter = gem.GeMAdapter()
    page = next(
        p for p in adapter.plan_comprehensive(date(2026, 12, 14))
        if p.key.startswith("deep:regional-kw-hfnc:")
    )
    monkeypatch.setattr(gem, "check_robots", lambda *_: None)
    payload = results([
        row(
            b_id=[9500001],
            b_bid_number=["GEM/2026/B/9500001"],
            b_category_name=["ICU Ventilators (V2) with HFNC Mode"],
            bbt_title=["High Flow Nasal Cannula and ICU Ventilator"],
        ),
    ]).encode()
    monkeypatch.setattr(gem, "submit_search", lambda term, ordinal=None: payload)

    fetched = adapter.fetch(page)
    assert len(fetched.data) == 1
    assert fetched.data[0]["discovery_layer"] == "category"
    assert fetched.data[0]["discovery_query"] == "kw-hfnc"
    assert "VENTILATORS" in fetched.data[0]["categories"]
