from pathlib import Path

import pymupdf
import pytest

from critical_app.delivery_geography import classify_delivery
from critical_app.document_extract import GeMDeliveryContext, bind_gem_delivery_items, equipment_category, extract_document


@pytest.mark.parametrize(("address", "office", "status", "region"), [
    ("AIIMS Vijaypur, Samba 184120", "Ministry of Health, New Delhi", "verified", "jammu-and-kashmir"),
    ("Central Store, Government Hospital, Punjab", "New Delhi", "verified", "punjab"),
    ("Delivery Store, UT of Jammu & Kashmir", "", "verified", "jammu-and-kashmir"),
    ("Warehouse, H.P.", "Bilaspur Himachal Pradesh", "unknown", None),
    ("Warehouse, J&K", "Jammu", "unknown", None),
    ("Receiving Store, District Kangra, HP", "", "verified", "himachal-pradesh"),
    ("Local Branch, Bilaspur", "", "unknown", None),
    ("Hospital, Chandigarh, Haryana", "", "unknown", None),
    ("Hospital, Chandigarh / Haryana", "", "unknown", None),
    ("Hospital Stores, Uttaranchal", "", "verified", "uttarakhand"),
    ("Ambala Road, Beedpur, Uttar Pradesh 247232", "Haryana", "outside", None),
    ("Delhi", "Punjab", "outside", None),
    ("249203 Rishikesh Road, local branch", "AIIMS Rishikesh", "unknown", None),
    ("263148, AIIMS Kichcha", "Rishikesh", "verified", "uttarakhand"),
    ("140124, Bhakra Beas Management Board, Nangal Township", "Chandigarh", "verified", "punjab"),
    ("***********JALANDHAR CITY", "", "verified", "punjab"),
    ("***********", "AIIMS Rishikesh", "unknown", None),
    ("190018, Near Haj House Bye Pass Bemina", "", "verified", "jammu-and-kashmir"),
    ("Government Medical College, Srinagar", "Jammu & Kashmir", "unknown", None),
    ("Government Medical College, Srinagar, Jammu and Kashmir", "", "verified", "jammu-and-kashmir"),
    ("190010, Government Medical College, Srinagar", "", "verified", "jammu-and-kashmir"),
    ("246178, Government Medical College, Srinagar", "", "verified", "uttarakhand"),
    ("Government Medical College, Srinagar, Garhwal", "", "verified", "uttarakhand"),
    ("Government Medical College, Srinagar, Uttarakhand", "", "verified", "uttarakhand"),
    ("190010, Government Medical College, Srinagar, Garhwal", "", "unknown", None),
    ("226003, Room No. 714, Vikas Bhawan, Janpath, Lucknow - 226001", "", "outside", None),
    ("190018, Store 226003", "", "unknown", None),
    ("Receiving Store, ज़िला शिमला, हिमाचल प्रदेश", "", "verified", "himachal-pradesh"),
    ("अस्पताल, हरियाणा", "", "verified", "haryana"),
    ("अस्पताल उत्तराखण्ड", "", "verified", "uttarakhand"),
    ("Store, उत्तर प्रदेश, Haryana", "", "unknown", None),
    ("160030, GMCH Sector 32", "", "verified", "chandigarh"),
    ("151203, GGSMCH Faridkot", "", "verified", "punjab"),
    ("175008, SLBSGMCH Nerchowk", "", "verified", "himachal-pradesh"),
    ("176001, RPGMC Tanda", "", "verified", "himachal-pradesh"),
    ("176310, GMC Chamba", "", "verified", "himachal-pradesh"),
    ("248001, GDMC Dehradun", "", "verified", "uttarakhand"),
    ("263139, GMC Haldwani", "", "verified", "uttarakhand"),
    ("Medical Store, Mohali", "", "verified", "punjab"),
    ("Civil Hospital, Rewari", "", "verified", "haryana"),
])
def test_delivery_geography_requires_address_evidence(address, office, status, region):
    result = classify_delivery(address, office)
    assert (result.status, result.region_key) == (status, region)
    assert result.reason
    if status != "unknown":
        assert result.reference_url.startswith("https://")


def insert_cell(page, left, baseline, content):
    page.insert_text((left, baseline), content, fontsize=10)


@pytest.mark.parametrize(("description", "category"), [
    ("C ARM with Flat Panel Detector", "C_ARM"),
    ("Flat Panel Detector for C Arm", None),
    ("C Arm compatible flat panel detector", None),
    ("Neonatal transport ventilator", "VENTILATORS"),
    ("Neonatal ventilator with NIPPV AS PER THE ATTACHED SPECIFICATION", "VENTILATORS"),
    ("Neonatal multiparameter monitor AS PER THE ATTACHED SPECIFICATION", "PATIENT_MONITORS"),
    ("Syringe Pumps AS PER THE ATTACHED SPECIFICATION", "INFUSION_PUMPS"),
    ("Non-invasive ventilator mask reusable for Neonatal", None),
    ("Cardiac Monitoring With Biphasic Defibrillator", "DEFIBRILLATORS"),
    ("Cardiac Monitoring With Biphasic Defibrillator cables", None),
])
def test_observed_equipment_variants_require_the_whole_purchase(description, category):
    assert equipment_category(description) == category


def test_gem_boq_uses_the_item_title_and_item_quantity_columns():
    csv = (
        b"Item Number,Item Title,Item Description,Item Quantity,Unit of Measure,Consignee ID,Delivery Period\n"
        b"1,C ARM with Flat Panel Detector,as per specifications,1,Number,Central Stores,90\n"
        b"2,Flat Panel Detector for C Arm,as per specifications,2,Number,Central Stores,90\n"
    )
    assert extract_document(csv, "csv")["items"] == [
        {"description": "C ARM with Flat Panel Detector", "category": "C_ARM", "quantity": 1, "location": "CSV, row 2"}
    ]


def test_gem_item_scope_survives_adjacent_table_pages_and_stops_at_new_schedule():
    def line(value, y):
        return (45, y - 10, 320, y), value

    def row(position, y):
        return {"row": position, "table_bounds": [44, y, 550, y + 20], "excerpt": f"Row {position}"}

    context = GeMDeliveryContext()
    items = {"defibrillator": "Defibrillator (Q2)", "pulse oximeter": "Pulse Oximeter (Q2)"}
    bind_gem_delivery_items([line("Defibrillator ( 3 pieces )", 795)], [], items, 2, 842, context)
    bind_gem_delivery_items([line("Technical Specifications", 70)], [], items, 3, 842, context)
    bind_gem_delivery_items([line("Consignees/Reporting Officer and Quantity", 750)], [], items, 4, 842, context)
    first, second, third = row(1, 25), row(2, 25), row(3, 60)
    bind_gem_delivery_items([], [first, second], items, 5, 842, context)
    unrelated = row(1, 445)
    bind_gem_delivery_items([line("Consignees/Reporting Officer and Quantity", 430)], [third, unrelated], items, 6, 842, context)
    for matched in (first, second, third):
        assert matched["item_description"] == "Defibrillator (Q2)"
        assert matched["item_location"] == "Page 2"
        assert matched["item_declared_quantity"] == 3
    assert "item_description" not in unrelated


@pytest.mark.parametrize("ruled", [True, False])
def test_pdf_recovers_buyer_columns_and_multiple_consignees(ruled):
    with pymupdf.open() as document:
        cover = document.new_page()
        rows = [
            ("Ministry/State Name", "Ministry of Health and Family Welfare"),
            ("Department Name", "Health Procurement"),
            ("Organisation Name", "Central Procurement Office"),
            ("Office Name", "New Delhi"),
        ]
        # Values are drawn first so flat text order cannot pair them to their labels.
        for column in (1, 0):
            for index, row in enumerate(rows):
                insert_cell(cover, (50, 270)[column], 55 + 24 * index, row[column])
        insert_cell(cover, 50, 180, "Item Category: Syringe Pump\nTotal Quantity\n5")
        insert_cell(cover, 50, 248, "Consignees/Reporting Officer and Quantity")
        schedule = document.new_page()
        x = (50, 95, 205, 440, 495, 580)
        rows = [
            ("S.No.", "Consignee", "Delivery Address", "Quantity", "Delivery Days"),
            ("1", "Store Officer", "AIIMS Vijaypur, Samba 184120", "3", "30"),
            ("2", "Receiving Clerk", "District Hospital, Patiala, Punjab", "2", "45"),
        ]
        for index, row in enumerate(rows):
            for cell, left in zip(row, x):
                insert_cell(schedule, left + 5, 66 + index * 34, cell)
        if ruled:
            for left in x:
                schedule.draw_line((left, 48), (left, 150))
            for top in (48, 82, 116, 150):
                schedule.draw_line((x[0], top), (x[-1], top))
        findings = extract_document(document.tobytes(), "pdf")
    assert findings["fields"]["buyer"]["value"] == "Central Procurement Office"
    assert findings["fields"]["office"]["value"] == "New Delhi"
    assert [(d["row"], d["consignee_name"], d["quantity"], d["geography"]["region_key"]) for d in findings["destinations"]] == [
        (1, "Store Officer", 3, "jammu-and-kashmir"), (2, "Receiving Clerk", 2, "punjab"),
    ]
    assert findings["destinations"][0]["location"] == "Page 2"
    assert "AIIMS Vijaypur, Samba" in findings["destinations"][0]["excerpt"]
    assert findings["destinations"][0]["institution"] == "AIIMS Jammu"
    assert findings["destinations"][0]["pin_code"] == "184120"
    assert findings["items"][0]["quantity"] == 5


def test_real_gem_page_break_and_saved_source_excerpt():
    retained = Path(__file__).resolve().parents[2] / ".runtime" / "documents" / "98"
    source = next(retained.glob("9807a3a60920*"), None)
    if source is None:
        pytest.skip("The retained official GeM notice is unavailable.")
    findings = extract_document(source.read_bytes(), "pdf", allow_ocr=False)
    assert findings["fields"]["bid_reference"]["value"] == "GEM/2026/B/8280209"
    destination = findings["destinations"][0]
    assert (destination["location"], destination["quantity"]) == ("Page 12", 8)
    assert destination["geography"]["region_key"] == "chandigarh"
    assert "Government Medical College & Hospital Sector 32" in destination["excerpt"]


def test_real_gem_c_arm_package_binds_only_the_full_system_to_its_delivery():
    retained = Path(__file__).resolve().parents[2] / ".runtime" / "documents" / "2d"
    source = next(retained.glob("2de41aeb9ada*"), None)
    if source is None:
        pytest.skip("The retained official GeM notice is unavailable.")
    findings = extract_document(source.read_bytes(), "pdf", allow_ocr=False)
    assert findings["fields"]["bid_reference"]["value"] == "GEM/2026/B/8270154"
    assert [(item["description"], item["category"]) for item in findings["items"]] == [
        ("C ARM with Flat Panel Detector", "C_ARM"),
    ]
    matching = [row for row in findings["destinations"] if row.get("item_description") == findings["items"][0]["description"]]
    assert [(row["location"], row["geography"]["region_key"], row["quantity"]) for row in matching] == [
        ("Page 5", "chandigarh", 1),
    ]


def test_real_gem_multi_page_quantities_retain_item_scope():
    retained = Path(__file__).resolve().parents[2] / ".runtime" / "documents" / "db"
    source = next(retained.glob("db76e28a45e0*"), None)
    if source is None:
        pytest.skip("The retained official GeM notice is unavailable.")
    findings = extract_document(source.read_bytes(), "pdf", allow_ocr=False)
    assert findings["fields"]["bid_reference"]["value"] == "GEM/2026/B/8090611"
    by_item = {item["description"]: item["quantity"] for item in findings["items"]}
    assert by_item == {"Multipara Monitor - Low End (V2) (Q2)": 547, "High End Multipara Monitor (V3) (Q2)": 401}
    assert len(findings["destinations"]) == 82
    assert all(row.get("item_description") in by_item for row in findings["destinations"])
    assert sum(row["quantity"] for row in findings["destinations"]) == 914
    assert all(row["geography"]["status"] == "outside" and row["geography"]["state"] == "Gujarat"
               for row in findings["destinations"])


def test_contractual_scc_delivery_clause_resolves_single_item_cover():
    with pymupdf.open() as document:
        cover = document.new_page()
        cover.insert_text((40, 50), "JAMMU AND KASHMIR MEDICAL SUPPLIES CORPORATION LTD.")
        cover.insert_text((40, 75), "BID REFERENCE : JKMSCL/Criticalcare/2025-26/New/02")
        cover.insert_text((40, 100), "Supply and Installation of Multichannel Monitor (200 Nos)")
        cover.insert_text((40, 125), "LAST DATE AND TIME FOR SUBMISSION OF BIDS : 27.05.2026 upto 11.00 A.M.")
        scc = document.new_page()
        scc.insert_text((40, 60), "GCC 25.1 The delivery shall be made at Jammu and Kashmir Medical")
        scc.insert_text((40, 80), "Supplies Corporation Limited, Regional Drug Ware House, Bemina")
        scc.insert_text((40, 100), "Srinagar. Jammu and Kashmir 190018.")
        findings = extract_document(document.tobytes(), "pdf", allow_ocr=False)
    assert len(findings["destinations"]) == 1
    destination = findings["destinations"][0]
    assert destination["geography"]["status"] == "verified"
    assert destination["geography"]["region_key"] == "jammu-and-kashmir"
    assert destination["pin_code"] == "190018"
    assert destination["item_description"] == "Multichannel Monitor"
    assert destination["quantity"] == 200


def test_real_jkmscl_original_extracts_contractual_warehouse_without_truncation():
    retained = Path(__file__).resolve().parents[2] / ".runtime" / "documents" / "60"
    source = next(retained.glob("6085025f1c41*"), None)
    if source is None:
        pytest.skip("The retained official JKMSCL notice is unavailable.")
    findings = extract_document(source.read_bytes(), "pdf", allow_ocr=False)
    assert findings["fields"]["bid_reference"]["value"] == "JKMSCL/Criticalcare/2025-26/New/02"
    assert not any("was capped" in note for note in findings["notes"])
    assert len(findings["destinations"]) == 1
    destination = findings["destinations"][0]
    assert destination["geography"]["region_key"] == "jammu-and-kashmir"
    assert destination["pin_code"] == "190018"
    assert destination["item_description"] == "Multichannel Monitor"
    assert destination["quantity"] == 200


def test_split_quantity_header_does_not_emit_stray_q_destination():
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((40, 50), "Bid Number: GEM/2026/B/8107271")
        page.insert_text((40, 80), "Consignee Address")
        page.insert_text((40, 96), "Q")
        page.insert_text((40, 110), "Consignee Address")
        page.insert_text((40, 126), "Qua")
        page.insert_text((40, 150), "Consignee Address: 400012, Parel, Mumbai, Maharashtra")
        findings = extract_document(document.tobytes(), "pdf", allow_ocr=False)
    assert [row["address"] for row in findings["destinations"]] == ["400012, Parel, Mumbai, Maharashtra"]
    assert findings["destinations"][0]["geography"]["status"] == "outside"


def test_contractual_ut_supply_clause_and_blank_delivery_line_rejection():
    with pymupdf.open() as document:
        page1 = document.new_page()
        page1.insert_text((40, 50), "Delivery location: ___________________________________.")
        page2 = document.new_page()
        page2.insert_text((40, 60), "The Supplier shall make supplies specifying the quantity required")
        page2.insert_text((40, 80), "to be supplied at a specific location/ locations within the UT of")
        page2.insert_text((40, 100), "Jammu and Kashmir.")
        findings = extract_document(document.tobytes(), "pdf", allow_ocr=False)
    assert len(findings["destinations"]) == 1
    dest = findings["destinations"][0]
    assert dest["address"] == "UT of Jammu and Kashmir"
    assert dest["geography"]["status"] == "verified"
    assert dest["geography"]["region_key"] == "jammu-and-kashmir"


def test_real_jkmscl_689_and_hll_hp_mgps_and_8270646_originals():
    docs = Path(__file__).resolve().parents[2] / ".runtime" / "documents"
    jkmscl = next((docs / "eb").glob("ebbe1db57239*"), None)
    if jkmscl is not None:
        findings = extract_document(jkmscl.read_bytes(), "pdf", allow_ocr=False)
        assert findings["fields"]["bid_reference"]["value"] == "NIT/JKMSCL/M&E/2026/689"
        assert len(findings["destinations"]) == 1
        assert findings["destinations"][0]["geography"]["region_key"] == "jammu-and-kashmir"
    hll = next((docs / "7a").glob("7a6e7a1efd6c*"), None)
    if hll is not None:
        findings = extract_document(hll.read_bytes(), "pdf", allow_ocr=False)
        assert findings["items"] == []
        assert len(findings["destinations"]) == 30
        assert all(d["geography"]["region_key"] == "himachal-pradesh" for d in findings["destinations"])
    bemina = next((docs / "d8").glob("d803e7b80db5*"), None)
    if bemina is not None:
        findings = extract_document(bemina.read_bytes(), "pdf", allow_ocr=False)
        assert len(findings["destinations"]) == 29
        assert all(d["geography"]["region_key"] == "jammu-and-kashmir" for d in findings["destinations"])


def test_multiline_consignee_block_and_toc_filtering():
    with pymupdf.open() as document:
        toc = document.new_page()
        toc.insert_text((40, 50), "Consignee Address")
        toc.insert_text((40, 68), "58")
        toc.insert_text((40, 90), "CONSIGNEE ADDRESS")
        toc.insert_text((40, 108), "S.no")
        atc = document.new_page()
        atc.insert_text((40, 50), "DELIVERY LOCATION")
        atc.insert_text((40, 68), "GMERS GENERAL HOSPITAL,VADNAGAR")
        atc.insert_text((40, 86), "SIPOR ROAD,KHARVAD MEDAN,")
        atc.insert_text((40, 104), "VADNAGAR-384355")
        atc.insert_text((40, 122), ".")
        atc.insert_text((40, 144), "3. Buyer Added Bid Specific ATC")
        findings = extract_document(document.tobytes(), "pdf", allow_ocr=False)
    assert len(findings["destinations"]) == 1
    dest = findings["destinations"][0]
    assert dest["location"] == "Page 2"
    assert dest["pin_code"] == "384355"
    assert dest["geography"]["status"] == "outside"
    assert dest["geography"]["state"] == "Gujarat"
    assert dest["geography"]["district"] == "Mahesana"


def test_real_phase11_recoverable_delivery_originals():
    docs = Path(__file__).resolve().parents[2] / ".runtime" / "documents"
    kanpur = next((docs / "3c").glob("3c2a7e7678cd*"), None)
    if kanpur is not None:
        findings = extract_document(kanpur.read_bytes(), "pdf", allow_ocr=False)
        assert findings["fields"]["bid_reference"]["value"] == "GEM/2026/B/8313379"
        assert len(findings["destinations"]) == 1
        assert findings["destinations"][0]["pin_code"] == "208002"
        assert findings["destinations"][0]["geography"]["status"] == "outside"
        assert findings["destinations"][0]["geography"]["state"] == "Uttar Pradesh"
    vadnagar = next((docs / "b7").glob("b72252552fa1*"), None)
    if vadnagar is not None:
        findings = extract_document(vadnagar.read_bytes(), "pdf", allow_ocr=False)
        assert findings["fields"]["bid_reference"]["value"] == "GEM/2026/B/8289153"
        assert len(findings["destinations"]) == 2
        assert all(d["geography"]["status"] == "outside" and d["geography"]["state"] == "Gujarat"
                   for d in findings["destinations"])
        assert {d["pin_code"] for d in findings["destinations"]} == {"384001", "384355"}


def test_consignee_table_heading_guard_and_phase12_esic_joka_original():
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((40, 50), "Delivery Period")
        page.insert_text((40, 68), "Consignee Address")
        page.insert_text((40, 86), "Qualification Criteria")
        findings = extract_document(document.tobytes(), "pdf", allow_ocr=False)
    assert findings["destinations"] == []

    docs = Path(__file__).resolve().parents[2] / ".runtime" / "documents"
    joka = next((docs / "6c").glob("6c6189a379*"), None)
    if joka is not None:
        findings = extract_document(joka.read_bytes(), "pdf", allow_ocr=False)
        assert findings["fields"]["bid_reference"]["value"] == "GEM/2026/B/8313497"
        assert len(findings["destinations"]) == 1
        dest = findings["destinations"][0]
        assert dest["pin_code"] == "700104"
        assert dest["geography"]["status"] == "outside"
        assert dest["geography"]["state"] == "West Bengal"
        assert dest["geography"]["district"] == "South 24 Parganas"
        assert dest["geography"]["institution"] == "ESIC Medical College and Hospital Joka"
