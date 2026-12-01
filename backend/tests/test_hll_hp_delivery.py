from collections import Counter

import pytest

from critical_app.hll_hp_delivery import (
    HLL_HP_ATC,
    HLL_HP_ATC_URL,
    HLL_HP_BOQ,
    HLL_HP_ORIGINAL,
    HLL_HP_PORTAL_CONSIGNEE,
    HLL_HP_REFERENCE,
    HLL_HP_SPECIFICATIONS,
    hll_hp_purchase,
)


def original():
    return {
        "fields": {"bid_reference": {"value": HLL_HP_REFERENCE, "location": "Page 1"}},
        "items": [{"description": "Infusion Pump", "category": "INFUSION_PUMPS", "quantity": None}],
        "destinations": [{"address": HLL_HP_PORTAL_CONSIGNEE, "quantity": 25, "location": "Page 8"}],
    }


def test_issued_hll_schedule_allocation_and_intermediate_consignee():
    findings = original()
    resolved = hll_hp_purchase(
        findings, reference=HLL_HP_REFERENCE, original_digest=HLL_HP_ORIGINAL,
        specifications=HLL_HP_SPECIFICATIONS,
    )
    assert findings == original()
    assert resolved["fields"]["gem_administrative_consignee"]["value"] == HLL_HP_PORTAL_CONSIGNEE
    assert resolved["package_base"] == {"items": findings["items"], "destinations": findings["destinations"]}
    assert resolved["matched_purchase_specifications"] == HLL_HP_SPECIFICATIONS

    purchased = {line["description"]: line for line in resolved["items"]}
    assert len(purchased) == 9
    assert "Central Monitoring System" not in purchased
    assert all(line["unit"] == "pieces" for line in purchased.values())

    allocation = Counter()
    totals = Counter()
    for destination in resolved["destinations"]:
        name = destination["item_description"]
        assert destination["geography"]["region_key"] == "himachal-pradesh"
        assert destination["state"] == "Himachal Pradesh"
        assert destination["quantity"] > 0
        assert destination["evidence_url"] == HLL_HP_ATC_URL and destination["evidence_digest"] == HLL_HP_ATC
        assert "Page 64" in destination["location"] and "Page 22" in destination["item_location"]
        assert destination["item_declared_quantity"] == purchased[name]["quantity"]
        allocation[purchased[name]["category"], destination["consignee_name"]] += destination["quantity"]
        totals[name] += destination["quantity"]

    assert dict(totals) == {name: item["quantity"] for name, item in purchased.items()}
    assert dict(allocation) == {
        ("INFUSION_PUMPS", "KNH Shimla"): 10, ("INFUSION_PUMPS", "CH Sunder Nagar"): 30,
        ("INFUSION_PUMPS", "CH Nurpur"): 15,
        ("DEFIBRILLATORS", "KNH Shimla"): 3, ("DEFIBRILLATORS", "CH Sunder Nagar"): 3,
        ("DEFIBRILLATORS", "RH Una"): 1, ("DEFIBRILLATORS", "CH Nurpur"): 3,
        ("PATIENT_MONITORS", "KNH Shimla"): 22, ("PATIENT_MONITORS", "CH Sunder Nagar"): 26,
        ("PATIENT_MONITORS", "RH Una"): 6, ("PATIENT_MONITORS", "CH Nurpur"): 45,
    }


@pytest.mark.parametrize("overrides", (
    {"reference": "GEM/2026/B/8315523"},
    {"original_digest": "0" * 64},
    {"specifications": {HLL_HP_ATC_URL: HLL_HP_ATC}},
    {"specifications": {**HLL_HP_SPECIFICATIONS, HLL_HP_ATC_URL: HLL_HP_BOQ}},
    {"specifications": {**HLL_HP_SPECIFICATIONS, "https://example.invalid/file.csv": HLL_HP_BOQ}},
))
def test_both_exact_parent_links_and_original_are_required(overrides):
    context = {"reference": HLL_HP_REFERENCE, "original_digest": HLL_HP_ORIGINAL,
               "specifications": HLL_HP_SPECIFICATIONS, **overrides}
    assert hll_hp_purchase(original(), **context) is None


def test_independent_original_extract_must_have_the_exact_bid_identity():
    findings = original()
    findings["fields"]["bid_reference"]["value"] = "GEM/2026/B/8315523"
    assert hll_hp_purchase(findings, reference=HLL_HP_REFERENCE, original_digest=HLL_HP_ORIGINAL,
                           specifications=HLL_HP_SPECIFICATIONS) is None
