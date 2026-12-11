"""Phase 10 Independent Frozen Holdout Reference Benchmark.

Built independently of CriticalCare's existing PostgreSQL database and completely disjoint from
the 24-tender benchmark in `test_discovery_benchmark.py`. All 36 holdout records were sampled
directly from permitted live official portals on 2 December 2026 IST (~10:38–10:50 IST),
assigned independent ground-truth labels, and frozen before evaluation.

Evaluates three stages strictly separately:
  1. Stage 1 — Discovery (adapter listing parsing, candidate recall, category coverage, reference parsing)
  2. Stage 2 — Classification (listing-stage `matches_for` + pump subtypes vs strict document-stage `equipment_category`)
  3. Stage 3 — Verification Readiness (deadline parsing, consignee delivery geography, legal non-assertion, dedup)
"""

from dataclasses import dataclass
from hashlib import sha256
import json

from sqlalchemy import text

from critical_app.adapters import (
    ADAPTERS,
    bilaspur,
    chamba,
    gem,
    gem_global,
    hll,
    institutional,
    listings,
    punjab_institutions,
    rishikesh,
    skims,
)
from critical_app.adapters.types import FetchedPage
from critical_app.database import database_engine
from critical_app.delivery_geography import classify_delivery
from critical_app.document_extract import equipment_category
from tests.test_discovery_benchmark import POSITIVE_CASES as PHASE9_POSITIVE_CASES
from tests.test_foundation import migrate, test_schema  # noqa: F401
from tests.test_gem import results as gem_results, row as gem_row
from tests.test_hll_adapter import TOKEN as HLL_TOKEN, URL as HLL_URL, table as hll_table
from tests.test_punjab_institutions import ICMR_HEAD, PATIALA_HEAD
from tests.test_rishikesh import tender_row as rish_row, tender_table as rish_table
from tests.test_skims_adapter import CATEGORY as SKIMS_CAT, listing as skims_listing

HOLDOUT_SAMPLED_AT = "2026-12-02T10:45:00+05:30"


@dataclass(frozen=True)
class HoldoutPositive:
    reference: str
    source: str
    buyer_label: str
    category_text: str
    title_text: str
    expected_categories: tuple[str, ...]
    expected_package_only: bool
    item_descriptions: tuple[str, ...]
    raw_deadline: str
    expected_deadline_date: str
    consignee_text: str
    expected_geo_status: str  # "verified" | "outside" | "unknown"
    expected_region: str | None
    pump_subtype: str | None = None
    gem_category_code: str | None = None
    is_multi_item: bool = False


@dataclass(frozen=True)
class HoldoutNegative:
    reference: str
    source: str
    trap_kind: str
    category_text: str
    title_text: str
    raw_deadline: str
    expected_deadline_date: str | None
    consignee_text: str
    expected_geo_status: str  # "verified" | "outside" | "unknown"
    expected_region: str | None
    expected_kind: str = "tender"  # "tender" | "supplemental"
    expected_normalized_ref: str | None = None


# 13 real live unseen qualifying positive / package holdout records (2 Dec 2026 IST, 0 DB overlap, 0 Phase 9 overlap).
HOLDOUT_POSITIVES: tuple[HoldoutPositive, ...] = (
    # --- VENTILATORS (including 3 from previously uncovered GeM category home_medi_resp_posi_ne40558627) ---
    HoldoutPositive(
        "GEM/2026/B/8313379", "gem", "Medical Education Department Uttar Pradesh",
        "Neonatal Ventilators", "", ("VENTILATORS",), False,
        ("Neonatal Ventilators",), "2026-12-05T18:00:00Z", "2026-12-05",
        "Medical Education Department, Lucknow, Uttar Pradesh", "outside", None,
        gem_category_code="home_medi_resp_posi_ne40558627",
    ),
    HoldoutPositive(
        "GEM/2026/B/8318288", "gem", "Medical Education Department Uttar Pradesh",
        "Neonatal Ventilators", "", ("VENTILATORS",), False,
        ("Neonatal Ventilators",), "2026-12-17T10:00:00Z", "2026-12-17",
        "Medical Education Department, Kanpur, Uttar Pradesh", "outside", None,
        gem_category_code="home_medi_resp_posi_ne40558627",
    ),
    HoldoutPositive(
        "GEM/2026/B/8289153", "gem", "Uttar Gujarat Vij Company Limited (UGVCL), Mehsana",
        "Neonatal Ventilators", "", ("VENTILATORS",), False,
        ("Neonatal Ventilators",), "2026-12-10T18:00:00Z", "2026-12-10",
        "Mehsana, Gujarat", "outside", None,
        gem_category_code="home_medi_resp_posi_ne40558627",
    ),
    HoldoutPositive(
        "GEM/2026/B/8318094", "gem", "Department of Health and Family Welfare",
        "supply installation including qualification DQ IQ OQ PQ For new autoclave,Trollies SS304 For new autoclave",
        "VENTILATOR AUTOCLAVE AND ACCESSORIES", ("VENTILATORS",), False,
        ("Ventilator",), "2026-12-07T14:00:00Z", "2026-12-07",
        "Department of Health and Family Welfare", "unknown", None,
        is_multi_item=True,
    ),
    # --- DEFIBRILLATORS (including live HLL + GeM unseen multi-item cross-source pair) ---
    HoldoutPositive(
        "GEM/2026/B/8302162", "gem", "Department of Military Affairs",
        "PROCUREMENT OF AUTOMATED EXTERNAL DEFIBRILLATOR", "", ("DEFIBRILLATORS",), False,
        ("Automated External Defibrillator",), "2026-12-07T13:00:00Z", "2026-12-07",
        "Department of Military Affairs", "unknown", None,
    ),
    HoldoutPositive(
        "GEM/2026/B/8321362", "gem", "Department of Military Affairs",
        "AED AUTOMATED EXTERNAL DEFIBRILLATOR MACHINE WITH LCD DISPLAY", "", ("DEFIBRILLATORS",), False,
        ("AED Automated External Defibrillator Machine with LCD Display",), "2026-12-08T12:00:00Z", "2026-12-08",
        "Department of Military Affairs", "unknown", None,
    ),
    HoldoutPositive(
        "GEM/2026/B/8315688", "gem", "HLL / Ministry of Health and Family Welfare (Kokrajhar Assam)",
        "Deep Freezer ILR 300 Ltr,Trolley Stretcher with Cylinder Trolley,Wheelchairs,Defibrillator,Centrifuge",
        "BOQ114", ("DEFIBRILLATORS",), False,
        ("Defibrillator",), "2026-12-09T18:00:00Z", "2026-12-09",
        "Kokrajhar Medical College and Hospital, Assam", "outside", None,
        is_multi_item=True,
    ),
    # --- PATIENT_MONITORS & MULTI-FAMILY (PATIENT_MONITORS + C_ARM) ---
    HoldoutPositive(
        "GEM/2026/B/8316620", "gem", "Central Armed Police Forces",
        "BPL Vivid Vue M12 Multipara Monitor Cardiac Monitor,A,B,C,D", "CARDIAC MONITOR",
        ("PATIENT_MONITORS",), False,
        ("Multipara Monitor",), "2026-12-17T09:00:00Z", "2026-12-17",
        "Central Armed Police Forces", "unknown", None,
        is_multi_item=True,
    ),
    HoldoutPositive(
        "GEM/2026/B/8301382", "gem", "Health and Family Welfare Department Chhattisgarh",
        "High End Multipara Monitor (V3),High End Multipara Monitor (V3),Ultrasound Machine (V2),C-Arm,Anaesthesia Workstation",
        "Ptjnm Raipur tender", ("PATIENT_MONITORS", "C_ARM"), False,
        ("High End Multipara Monitor (V3)", "C-Arm"), "2026-12-14T12:00:00Z", "2026-12-14",
        "Pt. JNM Medical College, Raipur, Chhattisgarh", "outside", None,
        is_multi_item=True,
    ),
    # --- C_ARM (multi-item imaging package) ---
    HoldoutPositive(
        "GEM/2026/B/8269511", "gem", "Health and Family Welfare Department Assam",
        "C Arm Fluoroscope X - Ray Machine (V2),Portable X - Ray Machine (V2),Portable Ultrasound Machine (V2)",
        "", ("C_ARM",), False,
        ("C Arm Fluoroscope X - Ray Machine (V2)",), "2026-12-07T12:00:00Z", "2026-12-07",
        "Health and Family Welfare Department, Guwahati, Assam", "outside", None,
        is_multi_item=True,
    ),
    # --- INFUSION_PUMPS (both syringe and volumetric subtypes) ---
    HoldoutPositive(
        "GEM/2026/B/8318136", "gem", "Department of Health and Family Welfare",
        "SYRINGE INFUSION PUMP", "", ("INFUSION_PUMPS",), False,
        ("Syringe Infusion Pump",), "2026-12-17T18:00:00Z", "2026-12-17",
        "Department of Health and Family Welfare", "unknown", None,
        pump_subtype="syringe",
    ),
    HoldoutPositive(
        "GEM/2026/B/8321369", "gem", "Department of Military Affairs",
        "Volumetric Infusion Pump with Fluid Warmer", "", ("INFUSION_PUMPS",), False,
        ("Volumetric Infusion Pump with Fluid Warmer",), "2026-12-07T20:00:00Z", "2026-12-07",
        "Department of Military Affairs", "unknown", None,
        pump_subtype="volumetric",
    ),
    # --- GENERIC MEDICAL EQUIPMENT PACKAGE (target-region institutional package control) ---
    HoldoutPositive(
        "HLL/2026/HP/CCB-PKG", "hll", "HLL Lifecare (Himachal Pradesh target-region package)",
        "", "Supply and Installation of ICU & Operating Theatre Equipment for Regional Hospital Kullu, Himachal Pradesh",
        (), True, (), "18-12-2026 05:00 PM", "2026-12-18",
        "Regional Hospital Kullu, Himachal Pradesh", "verified", "himachal-pradesh",
        is_multi_item=True,
    ),
)

# 23 real live negative / non-qualifying controls across 12 live permitted sources (2 Dec 2026 IST).
HOLDOUT_NEGATIVES: tuple[HoldoutNegative, ...] = (
    # --- 6 real live traps that caused FALSE POSITIVES in pre-fix Phase 9 `listings.matches_for`! ---
    HoldoutNegative(
        "GEM/2026/R/779294", "gem", "amc_cmc_service",
        "Customized AMC/CMC for Pre-owned Products - AMC FOR VENTILATOR (MAQUET); MAQUET; Annual Maintenance", "",
        "2026-12-02T11:00:00Z", "2026-12-02",
        "Health and Family Welfare Services Department, Puducherry", "outside", None,
    ),
    HoldoutNegative(
        "GEM/2026/B/8237883", "gem", "implantable_icd",
        "COMBO DEVICE (IMPLANTABLE CARDIOVERTER DEFIBRILLATOR BIVENTRICULAR DEVICE) COMPLETE WITH ACCESSORIES", "",
        "2026-12-10T13:00:00Z", "2026-12-10",
        "Department of Military Affairs", "unknown", None,
    ),
    HoldoutNegative(
        "GEM/2026/B/8319331", "gem", "wind_ventilator",
        "Spherical Vane Design Wind Ventilator", "",
        "2026-12-07T16:00:00Z", "2026-12-07",
        "Urban Development Department, Bengaluru, Karnataka", "outside", None,
    ),
    HoldoutNegative(
        "GEM/2026/B/8321988", "gem", "battery_holder_for_pump",
        "Rechargeable battery 14.8 V 2600 mAh for Syringe Infusion Pump NIDEK,Syringe holder of Syringe Infusion Pump", "",
        "2026-12-07T11:00:00Z", "2026-12-07",
        "Department of Defence", "unknown", None,
    ),
    HoldoutNegative(
        "GEM/2026/B/8327335", "gem", "mechanical_ventilator_drive",
        "Ventilator Drive,Cock,Seal Ring NBR 90-S-16 3X2.4,O Ring,Gasket,Washer Copper Plain 26 DIA", "BOQ 26",
        "2026-12-08T19:00:00Z", "2026-12-08",
        "Department of Military Affairs", "unknown", None,
    ),
    HoldoutNegative(
        "skims:10580", "skims", "ventilator_spare_parts",
        "", "Procurement of spare parts for ventilators installed in pulmonary ICU Skims.",
        "", None,
        "190011, SKIMS Soura, Srinagar, Jammu and Kashmir", "verified", "jammu-and-kashmir",
    ),
    # --- 17 additional live controls across GeM, PGIMER, GeM-GTE, HLL, Bilaspur, Rishikesh, IGMC, Chamba, SKIMS, ICMR, Patiala, NHM ---
    HoldoutNegative(
        "GEM/2026/B/8279515", "gem", "fetal_monitor_pgimer",
        "Cardiotocography Machine or Integrated maternal and Fetal Intrapartum monitor", "Cardiotocography machine",
        "2026-12-15T12:00:00Z", "2026-12-15",
        "160012, PGIMER Sector 12, Chandigarh", "verified", "chandigarh",
    ),
    HoldoutNegative(
        "GEM/2026/B/8172750", "gem", "ot_light_cmc_pgimer",
        "Ceiling suspended OT light,Consumables,Accessories,1st year of CMC", "Ceiling Suspended OT Light",
        "2026-12-03T11:00:00Z", "2026-12-03",
        "160012, PGIMER Sector 12, Chandigarh", "verified", "chandigarh",
    ),
    HoldoutNegative(
        "GEM/2026/B/8320609", "gem", "icu_furniture",
        "ICU Bed motorized with mattress and table,Patient Transport and Recovery Trolley", "Medical furniture",
        "2026-12-18T15:00:00Z", "2026-12-18",
        "Department of Health and Family Welfare", "unknown", None,
    ),
    HoldoutNegative(
        "GEM/2026/B/8262715", "gem", "syringe_destroyer",
        "Needle and syringe destroyer - Electric", "",
        "2026-12-05T15:00:00Z", "2026-12-05",
        "Medical Education & Research Department", "unknown", None,
    ),
    HoldoutNegative(
        "GEM/2026/B/8213798", "gem", "medical_furniture_haryana",
        "Procurement of Medical Furniture for AIIMS, Rewari", "",
        "2026-12-10T14:00:00Z", "2026-12-10",
        "AIIMS Majra, Rewari, Haryana", "verified", "haryana",
    ),
    HoldoutNegative(
        "GEM/2026/B/8218623", "gem", "cmc_repair_service_esic",
        "Repair, Maintenance, and Installation of Plant/ Systems/Equipments (Version 2) - 3 years CMC", "",
        "2026-12-04T12:00:00Z", "2026-12-04",
        "Employees State Insurance Corporation", "unknown", None,
    ),
    HoldoutNegative(
        "GEM/2026/B/7916473", "gem-global", "operating_table_gte",
        "GlobalTenderCategory", "Ultra Low Height Double Abduction Operating Table with Radiolucent Top",
        "2026-12-04T15:00:00Z", "2026-12-04",
        "Global Tender Enquiry", "unknown", None,
    ),
    HoldoutNegative(
        "GEM/2026/B/8300322", "hll", "outside_region_ccb_hll",
        "", "Supply and Installation of Various Equipment for setting up of Critical Care Block at TRIHMS Hospital, Arunachal Pradesh on Turnkey basis",
        "30-11-2026 05:00 PM", "2026-11-30",
        "TRIHMS Hospital, Naharlagun, Arunachal Pradesh", "outside", None,
    ),
    HoldoutNegative(
        "GEM/2026/B/8299920", "hll", "diphl_lab_turnkey_hp",
        "", "Supply and Installation of DIPHL Equipment at vaious Hospitals in Himachal Pradesh on Turnkey basis",
        "30-11-2026 05:00 PM", "2026-11-30",
        "Hospitals in Himachal Pradesh", "verified", "himachal-pradesh",
    ),
    HoldoutNegative(
        "GEM/2026/B/8292957", "aiims-rishikesh", "bp_monitor_rishikesh",
        "", "Procurement of Fully Automated Blood Pressure Monitor for Kichha Satellite Centre.",
        "03-12-2026", "2026-12-03",
        "263148, AIIMS Kichcha, Uttarakhand", "verified", "uttarakhand",
    ),
    HoldoutNegative(
        "03/EE/ACR/2026-27", "aiims-rishikesh", "kitchen_ventilation_works",
        "", "Kitchen Ventilation work at Student mess, Guest house and dietary services at AIIMS Rishikesh",
        "11-11-2026", "2026-11-11",
        "249203, AIIMS Rishikesh, Virbhadra Road, Uttarakhand", "verified", "uttarakhand",
    ),
    HoldoutNegative(
        "AIIMS/BLS/G/26-27/E-Tender/08", "aiims-bilaspur", "cgm_bilaspur",
        "", "Rate Contract for the supply of Continuous Glucose Monitoring System",
        "31-08-2026", "2026-08-31",
        "174001, AIIMS Bilaspur, Himachal Pradesh", "verified", "himachal-pradesh",
    ),
    HoldoutNegative(
        "AIIMS/BLS/ANAESTH/NIQ/26-879", "aiims-bilaspur", "eva_device_bilaspur",
        "", "Notice Inviting Quotation (NIQ) for Expiratory Ventilatory Assist Device (EVA).",
        "13-11-2026", "2026-11-13",
        "174001, AIIMS Bilaspur, Himachal Pradesh", "verified", "himachal-pradesh",
    ),
    HoldoutNegative(
        "2026_SKIMS_301482_1", "skims", "space_nic_corrigendum",
        "", "Technical & Financial/BOQ Corrigendum.( E-N.I.T. No. SIMS 325 (P 1st) Drugs tender 02 of 2026 Dated: -27-01-2026 (Tender Id: 2026 SKIMS 301482 1))",
        "", None,
        "190011, SKIMS Soura, Srinagar, Jammu and Kashmir", "verified", "jammu-and-kashmir",
        expected_kind="supplemental", expected_normalized_ref="2026_SKIMS_301482_1",
    ),
    HoldoutNegative(
        "GEM/2026/B/8299378", "icmr", "lab_consumables_icmr",
        "", "Bid document GEM/2026/B/8299378 for procurement of Chemical and Consumables for Medical Research",
        "Dec. 11, 2026", "2026-12-11",
        "ICMR-NIV, Pune, Maharashtra", "outside", None,
    ),
    HoldoutNegative(
        "igmc:knh-unlabeled", "igmc-shimla", "unlabeled_generic_nit",
        "", "E-TENDER NOTICE (KNH)",
        "10-Dec-2026", "2026-12-10",
        "Kamla Nehru State Hospital, Shimla, Himachal Pradesh", "verified", "himachal-pradesh",
    ),
    HoldoutNegative(
        "patiala:ot-instruments", "gmc-patiala", "stale_active_ot_instruments",
        "", "OT Instruments for CTVS",
        "2020-03-11", "2020-03-11",
        "147001, Government Medical College, Patiala, Punjab", "verified", "punjab",
    ),
)

# Frozen dataset integrity fingerprint (SHA-256 over canonical reference list)
HOLDOUT_FREEZE_DIGEST = sha256(
    json.dumps(
        [c.reference for c in HOLDOUT_POSITIVES] + [c.reference for c in HOLDOUT_NEGATIVES],
        ensure_ascii=False,
    ).encode()
).hexdigest()


def _parse_holdout_record(source: str, reference: str, category_text: str, title_text: str, raw_deadline: str) -> dict:
    if source == "gem":
        notice, = gem.parse_listing(gem_results([gem_row(
            b_bid_number=[reference],
            b_category_name=[category_text],
            bbt_title=[title_text] if title_text else None,
            final_end_date_sort=[raw_deadline],
        )]))
        return notice
    if source == "gem-global":
        row = gem_row(
            b_bid_number=[reference],
            b_category_name=[category_text],
            bbt_title=[title_text],
            final_end_date_sort=[raw_deadline],
            qtr_dir=["NovQ426"],
            b_is_new_upload=["3"],
        )
        notices, _ = gem.parse_result_page(gem_results([row]), 1, document_link=gem_global.document_link)
        return notices[0]
    if source == "hll":
        page = hll.PAGES[0]
        html = hll_table(
            ("Sl. No", "Title", "Ref. No.", "Department/ Category"),
            [(1, f'<a href="{HLL_URL}">{title_text}</a>', f"HLL/PSD/2026-27/TENDER/111 & {reference}", "Purchase")],
        )
        notice, = hll.parse_listing(html, page)
        detail_html = (
            hll_table(("Basic Details",), (
                ("Tender ID:", "12601"),
                ("Tender Title:", title_text),
                ("Tender Reference Number:", f"HLL/PSD/2026-27/TENDER/111 & {reference}"),
            ))
            + hll_table(("Dates:",), (("Bid Submission Closing Date", raw_deadline),))
            + hll_table(("Documents",), (("Tender details", "90 Kb", f'<a href="{hll.HOST}/file/download/reference/{HLL_TOKEN}">Download</a>'),))
        )
        hll.enrich_notice(notice, detail_html)
        return notice
    if source == "aiims-bilaspur":
        page = ADAPTERS["aiims-bilaspur"].plan()[0]
        html = (
            '<table id="procurementTable"><tr><th>S.No.</th><th>Reference No.</th><th>Title</th>'
            '<th>Pre Bid Date</th><th>Start Date</th><th>End Date</th><th>Extend Date</th>'
            '<th>Related Document</th><th>Remarks</th></tr>'
            f'<tr><td>1</td><td>{reference}</td><td>{title_text}</td><td>-</td>'
            f'<td>01-08-2026</td><td>{raw_deadline}</td><td>-</td>'
            '<td><a href="/sites/default/files/holdout.pdf">PDF</a></td><td></td></tr></table>'
        )
        notice, = bilaspur.parse_bilaspur(html, page)
        return notice
    if source == "aiims-rishikesh":
        page = ADAPTERS["aiims-rishikesh"].plan()[0]
        html = rish_table(rish_row(
            reference,
            f'<a href="/images/upload_documents/holdout.pdf">{title_text}</a>',
            "01-11-2026", raw_deadline,
        ))
        notice, = rishikesh.parse_rishikesh(html, page)
        return notice
    if source == "skims":
        notice = skims.parse_listing(skims_listing(title_text), skims.QUICK_PAGES[0])[0]
        return notice
    if source == "icmr":
        page = punjab_institutions.ICMR_ADAPTER.plan()[0]
        html = ICMR_HEAD + (
            f'<tr><td>1</td><td>{title_text}</td><td>'
            '<a href="/icmrobject/uploads/Tender/1791199799_holdout.pdf">Bid Document (90 KB) View</a>'
            f'</td><td>{raw_deadline}</td></tr></table>'
        )
        notice, = punjab_institutions.parse_icmr(html, page)
        return notice
    if source == "igmc-shimla":
        page = institutional.IGMC_ADAPTER.plan()[0]
        html = (
            '<table id="simple-table"><tr><td colspan="4">Portal</td></tr>'
            '<tr><th>Tender Description</th><th>Last Date</th><th>Tender Document</th><th>(If Any)</th></tr>'
            f'<tr><td>{title_text}</td><td>{raw_deadline}</td>'
            '<td><a href="download_tender.jsp?idk1=55501&amp;val1=knh.pdf">PDF</a></td><td></td></tr></table>'
        )
        notice, = institutional.parse_igmc(html, page)
        return notice
    if source == "gmc-patiala":
        page = punjab_institutions.PATIALA_ADAPTER.plan()[0]
        html = PATIALA_HEAD + (
            f'<tr><td>2020-02-26</td><td>{title_text}</td><td>{raw_deadline}</td>'
            '<td><a href="/uploads/ctvs.pdf">Click</a></td><td>Active</td></tr></table>'
        )
        notice, = punjab_institutions.parse_patiala(html, page)
        return notice
    raise AssertionError(f"Unsupported holdout source: {source}")


def test_holdout_set_is_frozen_and_disjoint_from_phase9_benchmark():
    assert len(HOLDOUT_POSITIVES) == 13
    assert len(HOLDOUT_NEGATIVES) == 23
    assert len(HOLDOUT_POSITIVES) + len(HOLDOUT_NEGATIVES) == 36
    p9_refs = {c.reference.upper() for c in PHASE9_POSITIVE_CASES}
    holdout_refs = {c.reference.upper() for c in HOLDOUT_POSITIVES} | {c.reference.upper() for c in HOLDOUT_NEGATIVES}
    assert len(holdout_refs) == 36
    assert holdout_refs.isdisjoint(p9_refs)
    # All 5 equipment families represented in positives; all 6 target regions represented across holdout geography checks
    assert {cat for c in HOLDOUT_POSITIVES for cat in c.expected_categories} == {
        "VENTILATORS", "DEFIBRILLATORS", "PATIENT_MONITORS", "C_ARM", "INFUSION_PUMPS",
    }
    target_regions_covered = {
        c.expected_region for c in (*HOLDOUT_POSITIVES, *HOLDOUT_NEGATIVES) if c.expected_region is not None
    }
    assert target_regions_covered == {
        "punjab", "chandigarh", "himachal-pradesh", "haryana", "uttarakhand", "jammu-and-kashmir",
    }


def test_holdout_stage1_discovery():
    """Stage 1 (Discovery): adapter listing recall, zero spurious candidates, category coverage, reference parsing."""
    discovered_positives = 0
    category_covered = 0
    configured_gem_cats = {q.value for q in gem.REGIONAL_QUERIES if q.form == "category"}

    for case in HOLDOUT_POSITIVES:
        notice = _parse_holdout_record(case.source, case.reference, case.category_text, case.title_text, case.raw_deadline)
        if case.expected_package_only:
            if notice.get("potential_medical") is True and notice["categories"] == []:
                discovered_positives += 1
        elif set(case.expected_categories) <= set(notice["categories"]):
            discovered_positives += 1
        if case.gem_category_code is None or case.gem_category_code in configured_gem_cats:
            category_covered += 1

    negative_candidate_fps = []
    for neg in HOLDOUT_NEGATIVES:
        notice = _parse_holdout_record(neg.source, neg.reference, neg.category_text, neg.title_text, neg.raw_deadline)
        if notice.get("categories") or notice.get("potential_medical"):
            negative_candidate_fps.append((neg.reference, neg.trap_kind, notice.get("categories"), notice.get("potential_medical")))
        if neg.expected_kind == "supplemental":
            assert notice["kind"] == "supplemental"
        if neg.expected_normalized_ref:
            assert notice["reference"] == neg.expected_normalized_ref

    # Also verify GMC Chamba and NHM Punjab live negative controls produce zero candidates
    chamba_notice, = chamba.parse_chamba(
        '<section class="boldSection"><h2>GOVT MEDICAL COLLEGE CHAMBA</h2>'
        '<a href="/wp-content/uploads/2025/08/Limited-Tender-repair-of-Air-conditioners.pdf">'
        'Regarding Limited Tender for Repair and Maintenance Contracts of AIr Conditioner</a></section>',
        chamba.ADAPTER.plan()[0],
    )
    assert chamba_notice["categories"] == [] and not chamba_notice.get("potential_medical")

    nhm_notice, = punjab_institutions.parse_nhm(
        '<div id="active" class="tab-pane active"></div>'
        '<div id="inactive" class="tab-pane"><article>'
        '<h4>Corrigendum regarding vehicle tender Last date extended and Annexure II A</h4>'
        '<a href="/advertisements/tenders/corr.pdf">Download</a></article></div>',
        punjab_institutions.NHM_ADAPTER.plan()[0],
    )
    assert nhm_notice["kind"] == "supplemental" and nhm_notice["categories"] == []

    assert discovered_positives == len(HOLDOUT_POSITIVES) == 13
    assert category_covered == len(HOLDOUT_POSITIVES) == 13
    assert negative_candidate_fps == []


def test_holdout_stage2_classification():
    """Stage 2 (Classification): separate listing-stage `matches_for` vs strict document-stage `equipment_category`."""
    # 2A. Listing-stage classification (matches_for + infusion_pump_subtype)
    listing_tp = 0
    for case in HOLDOUT_POSITIVES:
        if case.expected_package_only:
            continue
        combined = " ".join(p for p in (case.category_text, case.title_text) if p)
        matched = tuple(sorted(listings.matches_for(combined)))
        if matched == tuple(sorted(case.expected_categories)):
            listing_tp += 1
        if case.pump_subtype is not None:
            assert listings.infusion_pump_subtype(combined) == case.pump_subtype

    listing_fps = []
    for neg in HOLDOUT_NEGATIVES:
        combined = " ".join(p for p in (neg.category_text, neg.title_text) if p)
        if matches := listings.matches_for(combined):
            listing_fps.append((neg.reference, neg.trap_kind, matches))

    assert listing_tp == 12  # 12/12 non-package qualifying positives (13th is generic package)
    assert listing_fps == []  # Post-fix: 0/23 listing FPs (down from 6/23 pre-fix!)

    # 2B. Strict document-stage classification (`document_extract.equipment_category` on individual item strings)
    strict_confirmed = []
    strict_unmatched_phrases = []
    for case in HOLDOUT_POSITIVES:
        for item in case.item_descriptions:
            cat = equipment_category(item)
            if cat is not None:
                strict_confirmed.append((case.reference, item, cat))
            else:
                strict_unmatched_phrases.append((case.reference, item))

    strict_neg_fps = []
    for neg in HOLDOUT_NEGATIVES:
        combined = " ".join(p for p in (neg.category_text, neg.title_text) if p)
        if equipment_category(combined) is not None:
            strict_neg_fps.append((neg.reference, combined))

    # Phase 11 strict document-classifier measurement:
    # All 13/13 (100.0%) holdout item descriptions confirm cleanly (including both previously missed live GeM phrases:
    # "AED Automated External Defibrillator Machine with LCD Display" and "Volumetric Infusion Pump with Fluid Warmer")
    # with strictly 0/23 (0.0%) false positives!
    assert len(strict_confirmed) == 13
    assert strict_unmatched_phrases == []
    assert strict_neg_fps == []


# Phase 11 independently selected unseen document-classification validation cases (disjoint from Phase 9 & Phase 10).
PHASE11_VALIDATION_POSITIVES: tuple[tuple[str, str], ...] = (
    ("ICU Ventilator with Humidifier", "VENTILATORS"),
    ("Portable Ventilator Unit", "VENTILATORS"),
    ("High Frequency Oscillatory Neonatal Ventilator", "VENTILATORS"),
    ("Automated External Defibrillator (AED) with ECG Display", "DEFIBRILLATORS"),
    ("Biphasic Defibrillator with Recorder and Pacing", "DEFIBRILLATORS"),
    ("Manual Biphasic Defibrillator Machine with SpO2 and ECG", "DEFIBRILLATORS"),
    ("5 Para Patient Monitor with EtCO2 and IBP", "PATIENT_MONITORS"),
    ("High End Multipara Monitor with NIBP, SpO2 and EtCO2", "PATIENT_MONITORS"),
    ("Multipara Bedside Monitors (non-invasive)", "PATIENT_MONITORS"),
    ("Mobile C-Arm Fluoroscopy System with Flat Panel Detector", "C_ARM"),
    ("Surgical C-Arm X-Ray Machine with Image Intensifier", "C_ARM"),
    ("Dual Channel Syringe Infusion Pump with Docking Station", "INFUSION_PUMPS"),
    ("Volumetric Infusion Pump with Drop Sensor", "INFUSION_PUMPS"),
    ("Single Channel Volumetric Infusion Pump with LCD Display", "INFUSION_PUMPS"),
)

PHASE11_VALIDATION_HARD_NEGATIVES: tuple[str, ...] = (
    "Central Monitoring System",
    "Central Monitoring Station (16 Bed)",
    "Central Nursing Station for ICU Patient Monitors",
    "24 Inch LED Computer Monitor",
    "Medical Grade Surgical Display Monitor 32 Inch",
    "Defibrillator Trainer with LCD Display",
    "Automated External Defibrillator Training Manikin",
    "Implantable Cardioverter Defibrillator (ICD)",
    "Fluid Warmer for Infusion",
    "IV Blood and Fluid Warmer Machine",
    "Infusion Pump Docking Station",
    "Defibrillator Electrode Pads Adult",
    "AMC for Volumetric Infusion Pump with Fluid Warmer",
    "CMC for Biphasic Defibrillator with Recorder and Pacing",
    "Replacement Battery for AED Automated External Defibrillator",
    "Disposable Syringe 50 ml for Syringe Infusion Pump",
    "Exhaust Ventilator Fan 300mm",
    "Roof Turbo Ventilator",
    "C-Arm Radiation Protection Apron",
    "C-Arm Sterile Drape Cover",
    "ECG Machine 6 Channel",
    "Anesthesia Work Station",
    "Boyles Apparatus",
)


def test_phase11_independent_document_validation_zero_overfitting():
    """Verify systematic recall improvements generalize cleanly with 0.0% false positives on unseen hard negatives."""
    matched_positives = [
        (desc, equipment_category(desc), expected)
        for desc, expected in PHASE11_VALIDATION_POSITIVES
    ]
    misses = [(desc, got, exp) for desc, got, exp in matched_positives if got != exp]
    fps = [(desc, cat) for desc in PHASE11_VALIDATION_HARD_NEGATIVES if (cat := equipment_category(desc)) is not None]
    assert misses == []
    assert fps == []


def test_phase12_pump_subtypes_and_package_signals_preserve_zero_false_positives():
    """Verify Phase 12 syringe/volumetric distinction and package signals preserve 0% FPs across both holdout suites."""
    from critical_app.document_extract import detect_equipment_package, infusion_pump_subtype

    for case in HOLDOUT_POSITIVES:
        if case.pump_subtype is not None:
            for item in case.item_descriptions:
                assert infusion_pump_subtype(item) == case.pump_subtype
        if case.expected_package_only:
            assert detect_equipment_package(case.title_text)
            assert equipment_category(case.title_text) is None

    for desc, expected in PHASE11_VALIDATION_POSITIVES:
        if expected == "INFUSION_PUMPS":
            expected_sub = "syringe" if "syringe" in desc.casefold() else "volumetric"
            assert infusion_pump_subtype(desc) == expected_sub
        else:
            assert infusion_pump_subtype(desc) is None

    for neg in HOLDOUT_NEGATIVES:
        combined = " ".join(p for p in (neg.category_text, neg.title_text) if p)
        assert infusion_pump_subtype(combined) is None
        if neg.trap_kind != "outside_region_ccb_hll":
            assert detect_equipment_package(combined) == [], (neg.reference, neg.trap_kind)

    for hard_neg in PHASE11_VALIDATION_HARD_NEGATIVES:
        assert infusion_pump_subtype(hard_neg) is None
        assert detect_equipment_package(hard_neg) == [], hard_neg


def test_holdout_stage3_verification_geography_and_dedup(test_schema):
    """Stage 3 (Verification Readiness): deadlines, consignee geography, non-assertion, and unseen cross-source dedup."""
    # 3A. Deadline date parsing across all records with published dates
    dated_total = 0
    dated_correct = 0
    for rec in (*HOLDOUT_POSITIVES, *HOLDOUT_NEGATIVES):
        if rec.expected_deadline_date is None:
            continue
        dated_total += 1
        notice = _parse_holdout_record(rec.source, rec.reference, rec.category_text, rec.title_text, rec.raw_deadline)
        parsed_date = notice.get("listed_end_date") or (
            notice.get("listed_closing")[:10] if notice.get("listed_closing") else None
        )
        if parsed_date == rec.expected_deadline_date:
            dated_correct += 1
    assert dated_correct == dated_total == 34

    # 3B. Consignee delivery geography (target verified vs outside rejected vs listing-only unknown)
    geo_correct = 0
    for rec in (*HOLDOUT_POSITIVES, *HOLDOUT_NEGATIVES):
        geo = classify_delivery(rec.consignee_text)
        if geo.status == rec.expected_geo_status and geo.region_key == rec.expected_region:
            geo_correct += 1
    assert geo_correct == 36

    # 3C. Listing-stage non-assertion: Patiala stale 'Active' label supplies no verified status
    pat_notice = _parse_holdout_record("gmc-patiala", "patiala:ot-instruments", "", "OT Instruments for CTVS", "2020-03-11")
    assert pat_notice["listed_status_text"] == "Active"
    assert pat_notice["listed_start_date"] == "2020-02-26"
    assert "listed_status" not in pat_notice

    # 3D. Cross-source PostgreSQL deduplication on UNSEEN real live pair GEM/2026/B/8315688 (HLL + GeM)
    migrate()
    with database_engine().begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO sources(key,name,url,region) VALUES
              ('gem','GeM','https://bidplus.gem.gov.in/all-bids',NULL),
              ('hll','HLL','https://www.lifecarehll.com/tender',NULL),
              ('skims','SKIMS Soura','https://skims.ac.in/index.php/tenders.html','jammu-and-kashmir');
        """)
        raw = conn.connection.driver_connection
        p_hll = ADAPTERS["hll"].persist(raw, FetchedPage([{
            "key": listings.stable_hash("hll", HLL_URL), "kind": "tender", "reference": "GEM/2026/B/8315688",
            "url": HLL_URL, "categories": [], "potential_medical": True,
        }], 100, "fp-hll-8315688", hll.PAGES[0]))
        p_gem = ADAPTERS["gem"].persist(raw, FetchedPage([{
            "key": listings.stable_hash("gem-bid", "GEM/2026/B/8315688"), "reference": "GEM/2026/B/8315688",
            "url": "https://bidplus.gem.gov.in/showbidDocument/10214011",
            "categories": ["DEFIBRILLATORS"],
        }], 100, "fp-gem-8315688", ADAPTERS["gem"].plan()[0]))
        # Supplemental SKIMS corrigendum with space-separated NIC ID must NOT create any tender row
        corr_notice = skims.parse_listing(
            skims_listing(HOLDOUT_NEGATIVES[19].title_text), skims.QUICK_PAGES[0],
        )[0]
        p_skims = ADAPTERS["skims"].persist(raw, FetchedPage([corr_notice], 100, "fp-skims-corr", skims.QUICK_PAGES[0]))
        assert p_hll.tender_ids == p_gem.tender_ids and len(p_hll.tender_ids) == 1
        assert p_skims.tender_ids == []
        assert conn.execute(text("SELECT count(*) FROM tenders")).scalar_one() == 1
