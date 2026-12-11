"""Independent Phase 9 Discovery Benchmark across all 6 target regions and 5 equipment families.

Evaluates recall, classification precision, false-positive rate, deadline parsing accuracy,
consignee delivery-geography accuracy, and cross-source deduplication accuracy using an
independently curated set of 24 real official tenders, 16 false-positive/exclusion traps,
and 5 cross-source deduplication pairs.
"""

from dataclasses import dataclass
from datetime import datetime
import json
from zoneinfo import ZoneInfo

from sqlalchemy import text

from critical_app.adapters import ADAPTERS, bilaspur, gem, hll, listings, nic_organisations, rishikesh, skims
from critical_app.adapters.types import FetchedPage
from critical_app.database import database_engine
from critical_app.delivery_geography import classify_delivery
from critical_app.document_extract import equipment_category
from critical_app.hll_hp_delivery import PURCHASE_LINES, SITES
from tests.test_foundation import migrate, test_schema  # noqa: F401
from tests.test_gem import results as gem_results, row as gem_row
from tests.test_hll_adapter import TOKEN as HLL_TOKEN, URL as HLL_URL, table as hll_table
from tests.test_nic_organisation_listings import notice as nic_notice
from tests.test_rishikesh import tender_row as rish_row, tender_table as rish_table

IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class PositiveCase:
    reference: str
    source: str
    region: str
    expected_categories: tuple[str, ...]
    listing_text: str
    item_descriptions: tuple[str, ...]
    consignee_address: str
    expected_deadline_date: str
    raw_deadline: str
    pump_subtype: str | None = None
    extra_regions: tuple[str, ...] = ()


# 24 real official tenders spanning all 6 target regions and all 5 equipment families.
POSITIVE_CASES: tuple[PositiveCase, ...] = (
    # --- Jammu and Kashmir (all 5 families) ---
    PositiveCase(
        "GEM/2026/B/8275287", "gem", "jammu-and-kashmir", ("VENTILATORS",),
        "ICU Ventilators (V2) (Q2)", ("ICU Ventilators (V2) (Q2)",),
        "181134, All India Institute Of Medical Science, Vijaypur, Jammu",
        "2026-12-17", "2026-12-17T18:00:00Z",
    ),
    PositiveCase(
        "GEM/2026/B/8064986", "gem", "jammu-and-kashmir", ("DEFIBRILLATORS",),
        "Defibrillator (Q2)", ("Defibrillator (Q2)",),
        "181134, All India Institute Of Medical Science, Vijaypur, Jammu",
        "2026-12-09", "2026-12-09T18:00:00Z",
    ),
    PositiveCase(
        "GEM/2026/B/8249367", "gem", "jammu-and-kashmir", ("PATIENT_MONITORS",),
        "Automated Integrated ICU Monitoring And Charting System", ("Bedside Patient Monitor",),
        "181134, All India Institute Of Medical Science, Vijaypur, Jammu",
        "2026-12-11", "2026-12-11T18:00:00Z",
    ),
    PositiveCase(
        "GEM/2026/B/8244284", "gem", "jammu-and-kashmir", ("C_ARM",),
        "C Arm Fluoroscope X - Ray Machine (V2) (Q2)", ("C Arm Fluoroscope X - Ray Machine (V2) (Q2)",),
        "181141, BMO Office, Community Health Centre Ramgarh",
        "2026-11-25", "2026-11-25T13:00:00Z",
    ),
    PositiveCase(
        "GEM/2026/B/8289539", "gem", "jammu-and-kashmir", ("INFUSION_PUMPS",),
        "Volumetric Infusion Pump (Q2)", ("Volumetric Infusion Pump (Q2)",),
        "181134, All India Institute Of Medical Science, Vijaypur, Jammu",
        "2026-12-14", "2026-12-14T18:00:00Z", pump_subtype="volumetric",
    ),
    PositiveCase(
        "GEM/2026/B/7610104", "gem", "jammu-and-kashmir", ("VENTILATORS",),
        "ICU Ventilators (V2) (Q2)", ("ICU Ventilators (V2) (Q2)",),
        "190011, SKIMS Soura, Srinagar",
        "2026-07-14", "2026-07-14T15:00:00Z",
    ),
    # --- Himachal Pradesh (all 5 families) ---
    PositiveCase(
        "GEM/2026/B/8315522", "hll", "himachal-pradesh",
        ("DEFIBRILLATORS", "INFUSION_PUMPS", "PATIENT_MONITORS"),
        "Supply and Installation of ICU & Operation Theatre Equipment to 4 MCH Facilities in Himachal Pradesh",
        ("Infusion Pump", "Defibrillator", "Patient Monitor", "High End Patient Monitor", "Syringe Pump"),
        "KNH Shimla, Himachal Pradesh",
        "2026-12-09", "09-12-2026 05:00 PM", pump_subtype="combined",
    ),
    PositiveCase(
        "GEM/2026/B/7060078", "aiims-bilaspur", "himachal-pradesh", ("VENTILATORS",),
        "Supply of Transport Ventilators", ("Transport Ventilators (Q2)",),
        "174001, AIIMS Kothipura, Changar Palasia, Bilaspur",
        "2026-03-03", "03-03-2026",
    ),
    PositiveCase(
        "2026_GMCC_148679_1", "hp-etenders", "himachal-pradesh", ("C_ARM",),
        "Procurement of C-Arm for the Orthopaedics department", ("Mobile C-Arm",),
        "Pt Jawahar Lal Nehru Government Medical College, Chamba, Himachal Pradesh",
        "2026-12-17", "17-Dec-2026 12:00 PM",
    ),
    PositiveCase(
        "GEM/2026/B/8096375", "gem", "himachal-pradesh", ("DEFIBRILLATORS",),
        "Defibrillator (Q2)", ("Defibrillator (Q2)",),
        "173030, ESIC Hospital Kala Amb, Himachal Pradesh",
        "2026-10-30", "2026-10-30T16:00:00Z",
    ),
    # --- Chandigarh (all 5 families) ---
    PositiveCase(
        "GEM/2026/B/8280209", "gem", "chandigarh", ("VENTILATORS",),
        "Neonatal Ventilators (Q2)", ("Neonatal Ventilators (Q2)",),
        "160031, Government Medical College & Hospital Sector 32, Chandigarh",
        "2026-12-07", "2026-12-07T17:00:00Z",
    ),
    PositiveCase(
        "GEM/2026/B/8267858", "gem", "chandigarh", ("DEFIBRILLATORS",),
        "Defibrillator with Pacing Mode", ("Defibrillator with Pacing Mode",),
        "160012, Store Officer Central Stores Nehru Hospital PGIMER Sector 12 Chandigarh",
        "2026-12-11", "2026-12-11T11:00:00Z",
    ),
    PositiveCase(
        "GEM/2026/B/8285478", "gem", "chandigarh", ("PATIENT_MONITORS",),
        "Multipara Monitor - Low End (V2) (Q2)", ("Multipara Monitor - Low End (V2) (Q2)",),
        "160031, Government Medical College & Hospital Sector 32, Chandigarh",
        "2026-12-08", "2026-12-08T17:00:00Z",
    ),
    PositiveCase(
        "GEM/2026/B/8270154", "gem", "chandigarh", ("C_ARM",),
        "C ARM with Flat Panel Detector", ("C ARM with Flat Panel Detector",),
        "160012, Store Officer Central Stores Nehru Hospital PGIMER Sector 12 Chandigarh",
        "2026-12-09", "2026-12-09T16:00:00Z",
    ),
    PositiveCase(
        "GEM/2026/B/8287946", "gem", "chandigarh", ("C_ARM",),
        "C Arm Fluoroscope X - Ray Machine (V2) (Q2)", ("C Arm Fluoroscope X - Ray Machine (V2) (Q2)",),
        "160031, Government Medical College & Hospital Sector 32, Chandigarh",
        "2026-12-09", "2026-12-09T15:00:00Z",
    ),
    PositiveCase(
        "GEM/2026/B/8245828", "gem", "chandigarh", ("INFUSION_PUMPS",),
        "Syringe Infusion Pump (Q2)", ("Syringe Infusion Pump (Q2)",),
        "160031, Government Medical College & Hospital Sector 32, Chandigarh",
        "2026-11-26", "2026-11-26T16:00:00Z", pump_subtype="syringe",
    ),
    # --- Uttarakhand (4 families observed) ---
    PositiveCase(
        "GEM/2026/B/8005002", "gem", "uttarakhand", ("INFUSION_PUMPS",),
        "Syringe Infusion Pump (Q2)", ("Syringe Infusion Pump (Q2)",),
        "263148, AIIMS Kichcha, Uttarakhand",
        "2026-12-07", "2026-12-07T11:00:00Z", pump_subtype="syringe",
    ),
    PositiveCase(
        "GEM/2026/B/7461682", "aiims-rishikesh", "uttarakhand", ("C_ARM",),
        "C Arm Fluoroscope X - Ray Machine", ("C Arm Fluoroscope X - Ray Machine (V2) (Q2)",),
        "249203, Central Store, AIIMS Rishikesh, Virbhadra Road",
        "2026-06-26", "26-06-2026",
    ),
    PositiveCase(
        "GEM/2026/B/7674064", "aiims-rishikesh", "uttarakhand", ("DEFIBRILLATORS",),
        "Procurement of Defibrillator", ("Defibrillator (Q2)",),
        "263148, AIIMS Kichcha",
        "2026-07-27", "27-07-2026",
    ),
    PositiveCase(
        "GEM/2026/B/7925826", "aiims-rishikesh", "uttarakhand", ("PATIENT_MONITORS",),
        "High End Multipara Monitor", ("High End Multipara Monitor (V3) (Q2)",),
        "249203, Central Store, AIIMS Rishikesh, Virbhadra Road",
        "2026-09-23", "23-09-2026",
    ),
    # --- Haryana (2 families observed) ---
    PositiveCase(
        "GEM/2026/B/8319460", "gem", "haryana", ("INFUSION_PUMPS",),
        "Volumetric Infusion Pump (Q2)", ("Volumetric Infusion Pump (Q2)",),
        "124001, PGIMS Rohtak, University of Health Sciences, Rohtak",
        "2026-12-26", "2026-12-26T16:00:00Z", pump_subtype="volumetric",
    ),
    PositiveCase(
        "GEM/2026/B/8033864", "gem", "haryana", ("PATIENT_MONITORS",),
        "Multipara Monitor - Low End (V2) (Q2)", ("Multipara Monitor - Low End (V2) (Q2)",),
        "124001, PGIMS Rohtak, University of Health Sciences, Rohtak",
        "2026-09-24", "2026-09-24T13:00:00Z",
    ),
    # --- Punjab (verified + multi-region) ---
    PositiveCase(
        "GEM/2026/B/8129042", "gem", "punjab", ("VENTILATORS",),
        "Transport Ventilators (Q2)", ("Transport Ventilators (Q2)",),
        "***********Gurdaspur",
        "2026-12-16", "2026-12-16T15:00:00Z", extra_regions=("jammu-and-kashmir",),
    ),
    PositiveCase(
        "GEM/2026/B/8216457", "gem", "punjab", ("VENTILATORS",),
        "ICU Ventilators (V2) (Q2)", ("ICU Ventilators (V2) (Q2)",),
        "140124, Bhakra Beas Management Board, Irrigation Wing, Nangal Township",
        "2026-11-09", "2026-11-09T09:00:00Z",
    ),
)

# 16 realistic negative/false-positive traps that MUST NOT be classified into any of the 5 families.
NEGATIVE_TRAPS: tuple[str, ...] = (
    "Central Monitoring Station",
    "Central Patient Monitoring System",
    "AED Pads",
    "Philips Heart Start HS1 AED Replacement Pads",
    "Defibrillator Battery",
    "Ventilator Circuit",
    "Ventilator Tubing and Breathing Filters",
    "Ventilator Calibrator and Analyzer",
    "Patient Monitor Simulator Machine",
    "Multipara Monitor Display 12.1 with Connector",
    "C-Arm Compatible OT Table",
    "Syringe Pump Extension Tubing",
    "Industrial Roof Ventilator",
    "Vet Multipara Monitor",
    "Cardiac Implantable Defibrillator",
    "Disposable Syringe 5ml",
)


def _discover_case(case: PositiveCase) -> dict:
    if case.source == "gem":
        notice, = gem.parse_listing(gem_results([gem_row(
            b_bid_number=[case.reference],
            b_category_name=[case.listing_text],
            final_end_date_sort=[case.raw_deadline],
        )]))
        return notice
    if case.source == "hll":
        page = hll.PAGES[0]
        html = hll_table(
            ("Sl. No", "Title", "Ref. No.", "Department/ Category"),
            [(1, f'<a href="{HLL_URL}">{case.listing_text}</a>', f"HLL/PSD/2026-27/TENDER/97 & {case.reference}", "Purchase")],
        )
        notice, = hll.parse_listing(html, page)
        detail_html = (
            hll_table(("Basic Details",), (
                ("Tender ID:", "12597"),
                ("Tender Title:", case.listing_text),
                ("Tender Reference Number:", f"HLL/PSD/2026-27/TENDER/97 & {case.reference}"),
            ))
            + hll_table(("Dates:",), (("Bid Submission Closing Date", case.raw_deadline),))
            + hll_table(("Documents",), (("Tender details", "140 Kb", f'<a href="{hll.HOST}/file/download/reference/{HLL_TOKEN}">Download</a>'),))
        )
        hll.enrich_notice(notice, detail_html)
        return notice
    if case.source == "hp-etenders":
        page = ADAPTERS["hp-etenders"].plan_deep()[0]
        org = "Directorate of Medical Education and Research"
        notice, = nic_organisations.parse_organisation_notices(
            nic_notice(case.listing_text), page, "hp-etenders", org, 1,
        )
        return notice
    if case.source == "aiims-bilaspur":
        page = ADAPTERS["aiims-bilaspur"].plan()[0]
        html = (
            '<table id="procurementTable"><tr><th>S.No.</th><th>Reference No.</th><th>Title</th>'
            '<th>Pre Bid Date</th><th>Start Date</th><th>End Date</th><th>Extend Date</th>'
            '<th>Related Document</th><th>Remarks</th></tr>'
            f'<tr><td>1</td><td>{case.reference}</td><td>{case.listing_text}</td><td>-</td>'
            f'<td>01-02-2026</td><td>{case.raw_deadline}</td><td>-</td>'
            '<td><a href="/sites/default/files/tender.pdf">PDF</a></td><td></td></tr></table>'
        )
        notice, = bilaspur.parse_bilaspur(html, page)
        return notice
    if case.source == "aiims-rishikesh":
        page = ADAPTERS["aiims-rishikesh"].plan()[0]
        html = rish_table(rish_row(
            case.reference,
            f'<a href="/images/upload_documents/notice.pdf">{case.listing_text}</a>',
            "01-01-2026", case.raw_deadline,
        ))
        notice, = rishikesh.parse_rishikesh(html, page)
        return notice
    raise AssertionError(f"Unsupported benchmark source: {case.source}")


def test_benchmark_recall_precision_deadlines_and_false_positives():
    discovered = 0
    classification_correct = 0
    deadline_correct = 0
    geography_correct = 0

    for case in POSITIVE_CASES:
        notice = _discover_case(case)
        # 1. Discovery recall: either direct equipment family match or flagged generic medical package
        if notice.get("categories") or notice.get("potential_medical"):
            discovered += 1

        # 2. Strict 5-family classification on official purchase-item descriptions
        doc_categories = tuple(sorted({
            cat for desc in case.item_descriptions if (cat := equipment_category(desc))
        }))
        if doc_categories == tuple(sorted(case.expected_categories)):
            classification_correct += 1

        # 3. Syringe vs volumetric pump subtype check where applicable
        if case.pump_subtype is not None:
            combined_text = " ".join(case.item_descriptions)
            assert listings.infusion_pump_subtype(combined_text) == case.pump_subtype

        # 4. Deadline date parsing accuracy
        parsed_date = notice.get("listed_end_date") or (
            notice.get("listed_closing")[:10] if notice.get("listed_closing") else None
        )
        if parsed_date == case.expected_deadline_date:
            deadline_correct += 1

        # 5. Consignee delivery geography accuracy (never from buyer HQ alone)
        geo = classify_delivery(case.consignee_address)
        if geo.status == "verified" and geo.region_key == case.region:
            geography_correct += 1

    # Also verify outside-region consignee rejection (e.g., HLL Thiruvananthapuram HQ vs HP consignees)
    outside_hq = classify_delivery("695012, HLL LIFECARE LTD, HLL BHAVAN, POOJAPURA, THIRUVANANTHAPURAM")
    assert outside_hq.status == "outside" and outside_hq.region_key is None

    # 6. False-positive rate across 16 curated traps (both listing and strict document stages)
    listing_fps = [t for t in NEGATIVE_TRAPS if listings.matches_for(t)]
    document_fps = [t for t in NEGATIVE_TRAPS if equipment_category(t) is not None]

    total = len(POSITIVE_CASES)
    assert total == 24
    assert len({c.region for c in POSITIVE_CASES}) == 6
    assert {cat for c in POSITIVE_CASES for cat in c.expected_categories} == {
        "VENTILATORS", "DEFIBRILLATORS", "PATIENT_MONITORS", "C_ARM", "INFUSION_PUMPS",
    }
    assert discovered == total
    assert classification_correct == total
    assert deadline_correct == total
    assert geography_correct == total
    assert listing_fps == []
    assert document_fps == []


def test_benchmark_hll_8315522_exact_164_devices_excluding_6_central_stations():
    """Verify GEM/2026/B/8315522 yields 164 qualifying devices across 4 HP sites and excludes 6 central stations."""
    by_family = {}
    by_pump_subtype = {"infusion": 0, "syringe": 0}
    total_devices = 0
    for _row, description, category, qty, allocations in PURCHASE_LINES:
        assert sum(allocations) == qty
        assert len(allocations) == len(SITES) == 4
        by_family[category] = by_family.get(category, 0) + qty
        total_devices += qty
        if category == "INFUSION_PUMPS":
            subtype = listings.infusion_pump_subtype(description)
            if subtype == "syringe":
                by_pump_subtype["syringe"] += qty
            else:
                by_pump_subtype["infusion"] += qty
    for site in SITES:
        geo = classify_delivery(f"{site}, Himachal Pradesh")
        assert geo.status == "verified" and geo.region_key == "himachal-pradesh"

    assert total_devices == 164
    assert by_family == {
        "DEFIBRILLATORS": 10,
        "INFUSION_PUMPS": 55,
        "PATIENT_MONITORS": 99,
    }
    assert by_pump_subtype == {"infusion": 25, "syringe": 30}
    # Standalone Central Monitoring System (6 units in HLL ATC) must be excluded.
    assert equipment_category("Central Monitoring System") is None
    assert listings.matches_for("Central Monitoring System") == []


def test_benchmark_cross_source_deduplication_accuracy(test_schema):
    """Measure cross-source deduplication across 5 multi-source official tender pairs."""
    migrate()
    with database_engine().begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO sources(key,name,url,region) VALUES
              ('gem','GeM','https://bidplus.gem.gov.in/all-bids',NULL),
              ('gem-global','GeM Global','https://bidplus-global.gem.gov.in/',NULL),
              ('hll','HLL','https://www.lifecarehll.com/tender',NULL),
              ('aiims-bilaspur','AIIMS Bilaspur','https://aiimsbilaspur.edu.in/index.php/procurement/tender/gem','himachal-pradesh'),
              ('aiims-rishikesh','AIIMS Rishikesh','https://aiimsrishikesh.edu.in/a1_1/?page_id=2525','uttarakhand'),
              ('skims','SKIMS Soura','https://skims.ac.in/index.php/tenders.html','jammu-and-kashmir');
        """)
        raw = conn.connection.driver_connection

        def persist_one(source_key, notice):
            adapter = ADAPTERS[source_key]
            page = adapter.plan()[0]
            return adapter.persist(raw, FetchedPage([notice], 100, f"fp-{source_key}-{notice['key'][:8]}", page))

        # Pair 1: GEM/2026/B/8315522 on hll + gem
        p1_hll = persist_one("hll", {
            "key": listings.stable_hash("hll", HLL_URL), "kind": "tender", "reference": "GEM/2026/B/8315522",
            "url": HLL_URL, "categories": [], "potential_medical": True,
        })
        p1_gem = persist_one("gem", {
            "key": listings.stable_hash("gem-bid", "GEM/2026/B/8315522"), "reference": "GEM/2026/B/8315522",
            "url": "https://bidplus.gem.gov.in/showbidDocument/10213965",
            "categories": ["DEFIBRILLATORS", "INFUSION_PUMPS", "PATIENT_MONITORS"],
        })

        # Pair 2: GEM/2026/B/8005002 on gem + aiims-rishikesh
        p2_gem = persist_one("gem", {
            "key": listings.stable_hash("gem-bid", "GEM/2026/B/8005002"), "reference": "GEM/2026/B/8005002",
            "url": "https://bidplus.gem.gov.in/showbidDocument/9900001", "categories": ["INFUSION_PUMPS"],
        })
        p2_rish = persist_one("aiims-rishikesh", {
            "key": listings.stable_hash("rishikesh-notice", "GEM/2026/B/8005002", "doc-a"),
            "reference": "GEM/2026/B/8005002",
            "url": "https://aiimsrishikesh.edu.in/images/upload_documents/8005002.pdf",
            "categories": ["INFUSION_PUMPS"],
        })

        # Pair 3: GEM/2026/B/7060078 on aiims-bilaspur + gem
        p3_bil = persist_one("aiims-bilaspur", {
            "key": listings.stable_hash("gem-bid", "GEM/2026/B/7060078"), "reference": "GEM/2026/B/7060078",
            "url": "https://aiimsbilaspur.edu.in/sites/default/files/7060078.pdf", "categories": ["VENTILATORS"],
        })
        p3_gem = persist_one("gem", {
            "key": listings.stable_hash("gem-bid", "GEM/2026/B/7060078"), "reference": "GEM/2026/B/7060078",
            "url": "https://bidplus.gem.gov.in/showbidDocument/9900002", "categories": ["VENTILATORS"],
        })

        # Pair 4: GEM/2026/B/8275287 on gem + gem-global
        p4_gem = persist_one("gem", {
            "key": listings.stable_hash("gem-bid", "GEM/2026/B/8275287"), "reference": "GEM/2026/B/8275287",
            "url": "https://bidplus.gem.gov.in/showbidDocument/10142001", "categories": ["VENTILATORS"],
        })
        p4_gte = persist_one("gem-global", {
            "key": listings.stable_hash("gem-bid", "GEM/2026/B/8275287"), "reference": "GEM/2026/B/8275287",
            "url": "https://bidplus-global.gem.gov.in/showbidDocument/10142001/NovQ426/3", "categories": ["VENTILATORS"],
        })

        # Pair 5: GEM/2026/B/7610104 on gem + SKIMS supplemental cancellation (must NOT create duplicate tender)
        p5_gem = persist_one("gem", {
            "key": listings.stable_hash("gem-bid", "GEM/2026/B/7610104"), "reference": "GEM/2026/B/7610104",
            "url": "https://bidplus.gem.gov.in/showbidDocument/9100001", "categories": ["VENTILATORS"],
        })
        p5_skims = persist_one("skims", {
            "key": listings.stable_hash("skims", "10719"), "kind": "supplemental",
            "reference": "GEM/2026/B/7610104",
            "url": "https://skims.ac.in/index.php/tenders/51-materials-management-imports/10719-cancel.html",
            "categories": [],
        })

        dedup_passed = sum([
            p1_hll.tender_ids == p1_gem.tender_ids and len(p1_hll.tender_ids) == 1,
            p2_gem.tender_ids == p2_rish.tender_ids and len(p2_gem.tender_ids) == 1,
            p3_bil.tender_ids == p3_gem.tender_ids and len(p3_bil.tender_ids) == 1,
            p4_gem.tender_ids == p4_gte.tender_ids and len(p4_gem.tender_ids) == 1,
            len(p5_gem.tender_ids) == 1 and p5_skims.tender_ids == [],
        ])
        assert dedup_passed == 5
        assert conn.execute(text("SELECT count(*) FROM tenders")).scalar_one() == 5
