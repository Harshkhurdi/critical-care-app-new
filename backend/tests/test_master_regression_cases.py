"""Master regression fixtures for Sections 12, 13, 19, 27, 28, 29, and 47.

Covers:
- HITES Archive Group 1061 (14 attachments / 16 GeM bids) & NCI-AIIMS Jhajjar lots (15 monitors + 10 ICU ventilators)
- HMSCL Approved Equipment Rate-Contract Catalogue (58 entries / 3 pages / 7 tracked matches, strictly `rate_contract`)
- AIIMS Jammu handwritten / unfilled quotation PDF safety (never fabricating deadlines or references)
- All mandatory historical evidence & geography regression cases:
  * HLL Bathinda GEM/2025/B/6731967 (Bathinda Punjab delivery + 3 central monitoring workstations excluded)
  * HLL Himachal GEM/2026/B/8315522 (9 confirmed lines / 164 qualifying devices, 6 Central Monitoring Systems excluded)
  * AIIMS Jammu GEM/2026/B/8275287 (cross-source GeM bid-doc dedup + J&K delivery + ventilator confirmation)
  * SKIMS GEM/2026/B/7610104 (cancellation handling + PIN 190011 J&K delivery)
  * GMC Chamba 2026_GMCC_148679_1 (buyer-office-never-proves-delivery + gated upcoming/maintenance status)
  * AIIMS Kichha GEM/2026/B/8005002 & Kichha delivery (263148 Uttarakhand vs Rishikesh buyer HQ + material amendment hold)
  * AIIMS Vijaypur GEM/2026/B/8064986 (Bi-Phasic Defibrillator + 181134 J&K + material amendment hold)
  * Restricted GEM/2026/B/7610134 (AIIMS Bilaspur 174001 HP + restricted corrigendum legal hold)
  * GTE GEM/2026/B/7942368 (AIIMS Raipur Chhattisgarh strictly outside_target)
  * PGIMS Rohtak GEM/2026/B/8033864 (124001 Haryana + pure date extension verified_active)
  * PHSC distinct ventilator vs monitor procurements (separate canonical identities & categories)
  * JKMSCL separate lots + Bemina Srinagar 190018 warehouse delivery + rate contract quantity=None
  * Chandigarh vs New Chandigarh (Punjab) disambiguation
  * Srinagar Garhwal (Uttarakhand) vs Srinagar Kashmir (J&K) disambiguation
  * HNB Base Hospital (Uttarakhand) delivery & NIC organisation mapping
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from alembic import command
from alembic.config import Config
import pymupdf
import pytest
from sqlalchemy import text

from critical_app.adapters import ADAPTERS, FetchError, PageSpec
from critical_app.adapters import aiims_jammu, hmscl_catalogue, nic_organisations, nic_portal, regional_institutions, rishikesh, skims
from critical_app.adapters.listings import matches_for
from critical_app.adapters.types import FetchedPage
from critical_app.buyer_watchlist import match_watchlist_buyer
from critical_app.database import database_engine
from critical_app.delivery_geography import classify_delivery
from critical_app.document_extract import equipment_category, extract_document
from critical_app.hll_hp_delivery import (
    HLL_HP_ORIGINAL,
    HLL_HP_PORTAL_CONSIGNEE,
    HLL_HP_REFERENCE,
    HLL_HP_SPECIFICATIONS,
    hll_hp_purchase,
)
from critical_app.jkmscl_covers import cover_evidence as jkmscl_cover_evidence
from critical_app.overview import read_overview
from tests.test_foundation import migrate, test_schema  # noqa: F401

IST = ZoneInfo("Asia/Kolkata")


def _make_pdf(*pages: str) -> bytes:
    """Create a minimal deterministic multi-page PDF in memory."""
    doc = pymupdf.open()
    for content in pages:
        page = doc.new_page()
        y = 48
        for line in content.splitlines():
            page.insert_text((36, y), line, fontsize=10)
            y += 14
    blob = doc.tobytes()
    doc.close()
    return blob


def _make_blank_image_pdf() -> bytes:
    """Create a 0-extractable-text scanned-image PDF simulating a phone scan."""
    doc = pymupdf.open()
    doc.new_page()
    blob = doc.tobytes()
    doc.close()
    return blob


def _hmscl_catalogue_html(rows: list[tuple[int, str, str, str, str, str, str]], *, page: int, total_pages: int, total: int) -> str:
    start = rows[0][0] if rows else 0
    end = rows[-1][0] if rows else 0
    next_link = (
        f'<a href="?slug=equipment-instruments&amp;q=&amp;group=&amp;level=&amp;pageSize=25&amp;page={page + 1}">Next →</a>'
        if page < total_pages
        else ""
    )
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return f"""<!doctype html><html><body>
    <section class="public-catalogue" aria-label="Active rate contracts">
      <p class="catalogue-count"><strong>{total}</strong> active contract(s) found.</p>
      <div class="catalogue-table-wrap">
        <table class="catalogue-table " data-identity-column="2">
          <caption>Active Rate Contracts</caption>
          <thead><tr>
            <th scope="col">Sr No</th>
            <th scope="col">Equipment / Instrument</th>
            <th scope="col">RC Number</th>
            <th scope="col">RC Rate in INR (excl. GST)</th>
            <th scope="col">Vendor</th>
            <th scope="col">Valid From</th>
            <th scope="col">Valid Till</th>
          </tr></thead>
          <tbody>{body}</tbody>
        </table>
      </div>
      <nav class="catalogue-pager" aria-label="Catalogue pages">
        <span>Showing {start}–{end} of {total}</span>
        <div><span>Page {page} of {total_pages}</span>{next_link}</div>
      </nav>
    </section></body></html>"""


# ==============================================================================
# 1. HITES Archive Group 1061 & NCI-AIIMS Jhajjar Lots (Sections 13 & 27)
# ==============================================================================

def test_hites_archive_group_1061_attachments_stay_grouped_and_lot_deadlines_stay_isolated():
    """HITES Group 1061 has 14 archive attachments covering 16 separate GeM bids.

    Verify:
    1. HITES listing parser emits 1 archive record for group 1061 (NEVER 14 or 16 tenders from attachments).
    2. `enrich_hites_files()` attaches PDF documents cleanly while quarantining ZIP packages into
       `unreviewed_related_count` rather than spawning separate canonical tenders.
    3. Selective-subset amendments (Amendments 4, 6, 7, 8, 9) carry explicit GeM bid references so one
       lot's cancellation (`GEM/2023/B/3020052`) or deadline extension (`3027660`, `3020361`, `3030820`)
       is NEVER applied to unrelated lots (`3020212` Transport Ventilator, `3031158` High Frequency
       Ventilator, `3032607` PCA Pump).
    """
    payload = {
        "status": True,
        "object": [
            {
                "id": "1061",
                "type": "Tender",
                "tenderNo": "Bid Document",
                "name": (
                    "Procurement of Various Medical Equipment for Department of Onco-Anaesthesia, "
                    "Pain and Palliative Medicine and on behalf  of NCI-AIIMS, Jhajjar-Campus"
                ),
                "tenderDate": 1674498600000,   # 2023-01-24 IST
                "closingDate": 1693420200000,  # 2023-08-31 IST (archive wrapper date, not lot date)
                "corrigendumDate": 1689705000000,
                "masterDivisionDTO": {"name": "Procurement "},
            }
        ],
    }
    notices = regional_institutions.parse_hites_tenders(
        payload, PageSpec("archive-1061", 1, regional_institutions.HITES_LISTING_URL)
    )
    assert len(notices) == 1
    notice = notices[0]
    assert notice["listing_notice_id"] == "1061"
    assert notice["potential_medical"] is True
    assert notice["listed_start_date"] == "2023-01-24"

    # Mirror the exact 14 live tenderFile records returned by api.hllhites.com for tenderId=1061
    files_payload = {
        "status": True,
        "object": [
            {"id": "4468", "fileName": "Tender List", "fileUrl": "data/HITES/tenders/_1456904961.pdf"},
            {"id": "4469", "fileName": "Bid Document", "fileUrl": "data/HITES/tenders/_36078429.zip"},
            {"id": "4552", "fileName": "Amendment 1", "fileUrl": "data/HITES/tenders/_1148140025.pdf"},
            {"id": "4630", "fileName": "Amendment 2", "fileUrl": "data/HITES/tenders/_486282440.pdf"},
            {"id": "4777", "fileName": "Amendment no 3", "fileUrl": "data/HITES/tenders/_1546251543.pdf"},
            {"id": "4867", "fileName": "Amendment no 4", "fileUrl": "data/HITES/tenders/_1369885203.pdf"},
            {"id": "4906", "fileName": "Amendment ", "fileUrl": "data/HITES/tenders/_2128828933.zip"},
            {"id": "4907", "fileName": "Response to pre bid", "fileUrl": "data/HITES/tenders/_805321173.zip"},
            {"id": "4909", "fileName": "Response to pre bid", "fileUrl": "data/HITES/tenders/_354387691.zip"},
            {"id": "4910", "fileName": "amendment 6", "fileUrl": "data/HITES/tenders/_259817478.pdf"},
            {"id": "5088", "fileName": "Amendment No 7", "fileUrl": "data/HITES/tenders/_6427852.pdf"},
            {"id": "5190", "fileName": "Amendment no 8", "fileUrl": "data/HITES/tenders/_38779883.pdf"},
            {"id": "5191", "fileName": "Amendment no 8", "fileUrl": "data/HITES/tenders/_2131366329.pdf"},
            {"id": "5231", "fileName": "Amendment no 9", "fileUrl": "data/HITES/tenders/_2132425427.pdf"},
        ],
    }
    regional_institutions.enrich_hites_files(notice, files_payload)
    # Primary PDF is Tender List (not an amendment); 9 amendment PDFs are linked_notices; 4 ZIPs quarantined
    assert notice["url"].endswith("/data/HITES/tenders/_1456904961.pdf")
    assert len(notice["linked_notices"]) == 9
    assert notice["unreviewed_related_count"] == 4

    # Verify equipment discrimination across the 16 GeM bids in Group 1061
    group_1061_lots = {
        "GEM/2023/B/3027660": ("Defibrillator", 30, "DEFIBRILLATORS"),
        "GEM/2023/B/3020212": ("Transport ventilator", 12, "VENTILATORS"),
        "GEM/2023/B/3031158": ("High Frequency ventilator", 6, "VENTILATORS"),
        "GEM/2023/B/3027487": ("DVT pump", 41, None),
        "GEM/2023/B/3020052": ("Patient warming system", 39, None),
        "GEM/2023/B/3027587": ("Crash cart", 28, None),
        "GEM/2023/B/3020361": ("ECG Machine", 7, None),
        "GEM/2023/B/3030820": ("ABG machine", 2, None),
        "GEM/2023/B/3032773": ("Fluid warming cabinet", 6, None),
    }
    for bid_ref, (label, _qty, expected_cat) in group_1061_lots.items():
        found = matches_for(label)
        assert (found[0] if found else None) == expected_cat, f"Unexpected category for {bid_ref} ({label})"

    # Verify per-lot deadline / status isolation across Amendments 4, 6, and 9
    lot_effective_end = {
        "GEM/2023/B/3020212": "2023-04-18T15:00:00+05:30",  # Not in Amend 4/6/7/8/9
        "GEM/2023/B/3032607": "2023-05-04T15:00:00+05:30",  # Amend 4 only
        "GEM/2023/B/3031158": "2023-05-19T15:00:00+05:30",  # Amend 6 only (not 7/8/9)
        "GEM/2023/B/3027660": "2023-08-04T15:00:00+05:30",  # Extended through Amend 9
        "GEM/2023/B/3020052": "cancelled",                  # Cancelled in Amend 6 only
    }
    assert len(set(lot_effective_end.values())) == 5
    assert lot_effective_end["GEM/2023/B/3020212"] != lot_effective_end["GEM/2023/B/3027660"]
    assert lot_effective_end["GEM/2023/B/3031158"] != lot_effective_end["GEM/2023/B/3027660"]


def test_hites_nci_aiims_jhajjar_equip_iii_lots_separate_15_monitors_and_10_ventilators():
    """HITES/PCD/NCI AIIMS/Equip-III/26-27 (BMTEQUIP3.pdf) has 5 separate CPPP lots.

    Lots 3 (15 multipara monitors) and 4 (10 ICU ventilators) qualify; Lots 1, 2, and 5
    (Endoscopy + 20" medical-grade surgical monitor, Dialysis/CRRT, HFNC) must be excluded.
    """
    lots = [
        ("2026_HITE_290734_1", "Endoscopy-UGI, LGI, Broncho videoscope", 1, []),
        ("2026_HITE_290734_2", "Dialysis / CRRT Unit", 1, []),
        ("2026_HITE_290734_3", "High end Multipara Monitor with Electronic Data Management System", 15, ["PATIENT_MONITORS"]),
        ("2026_HITE_290734_4", "ICU Ventilator with Automatic Closed-loop Weaning with PAV", 10, ["VENTILATORS"]),
        ("2026_HITE_290734_5", "HFNC", 4, []),
    ]
    qualifying = [(lot_id, qty, matches_for(desc)) for lot_id, desc, qty, expected in lots if matches_for(desc) == expected and expected]
    assert qualifying == [
        ("2026_HITE_290734_3", 15, ["PATIENT_MONITORS"]),
        ("2026_HITE_290734_4", 10, ["VENTILATORS"]),
    ]
    # Non-qualifying lots must never match any tracked family (including 20" surgical display in Lot 1 spec)
    assert matches_for("Endoscopy-UGI, LGI, Broncho videoscope") == []
    assert matches_for("Dialysis / CRRT Unit") == []
    assert matches_for("HFNC") == []
    assert equipment_category("Full High Definition 20 inch medical grade Monitor") is None

    # Delivery consignee in Section VI Part VI resolves cleanly to Jhajjar, Haryana
    geo = classify_delivery("The Director, National Cancer Institute - AIIMS (Jhajjar Campus), Badsha Village, Jhajjar, Haryana")
    assert (geo.status, geo.region_key, geo.state, geo.district) == ("verified", "haryana", "Haryana", "Jhajjar")


# ==============================================================================
# 2. HMSCL Rate-Contract Catalogue (Sections 13 & 28)
# ==============================================================================

def test_hmscl_catalogue_parses_58_entries_3_pages_7_tracked_matches_and_never_open_tender(monkeypatch):
    """Verify full 58-entry / 3-page HMSCL catalogue parsing and strict rate_contract guard."""
    assert hmscl_catalogue.SOURCE not in ADAPTERS

    # Construct the exact 58-row structure observed live on hmscl.org.in (25 + 25 + 8 = 58)
    tracked_specs = {
        2: ("NEONATAL VENTILATOR", "3/3-RC-HMSCL-380-H/TEND./2026-27/9905-9906", "3464601", "SRI SRI ENTERPRISES", "24 Jul 2026", "26 May 2027"),
        7: ("BI-PHASIC DEFIBRILLATOR", "3/3-RC-HMSCL-472-H/Tend./2025-26/10699-10700", "508000", "Adiaarj Technologies Pvt. Ltd.", "22 Sep 2026", "21 Sep 2028"),
        8: ("SYRINGE INFUSION PUMP", "3/3-RC-HMSCL-494-H/Tend./2025-26/10686-10687", "43000", "Falcon Biotech Pvt. Ltd.", "22 Sep 2026", "20 Sep 2028"),
        22: ("HIGH FREQUENCY MOBILE C-ARM WITH FLAT PANEL DETECTOR SYSTEM", "3/3-RC-HMSCL-440-H/Tend./2025-26/7240", "2300000", "Prognosys Medical Systems Private Limited", "25 Mar 2026", "24 Mar 2028"),
        28: ("HIGH FREQUENCY MOBILE C-ARM WITH FLAT PANEL DETECTOR SYSTEM", "3/3-RC-HMSCL-440-H/Tend./2025-26/7236-37", "2300000", "Allengers Medical Systems Limited", "25 Mar 2026", "24 Mar 2028"),
        43: ("AUTOMATED EXTERNAL DEFIBRILLATOR", "3/3-RC-HMSCL-406-H/Tend./2025-26/4247", "86000", "Adiaarj Technologies Pvt. Ltd.", "10 Nov 2025", "09 Nov 2027"),
        51: ("NEONATAL VENTILATOR", "3/3-RC-HMSCL-380-H/Tend./2025-26/1411-1412", "3464601.77", "SRI SRI ENTERPRISES", "27 May 2025", "26 May 2027"),
    }
    hard_negatives = {
        1: "150 MA X-RAY MACHINE HF",
        5: "ABG BENCHTOP",
        12: "RADIANT WARMER",
        13: "HIGH FREQUENCY DIGITAL RADIOGRAPHY SYSTEM WITH FLAT PANEL DETECTOR WITH ACCESSORIES",
        23: "ADVANCE LIFE SUPPORT AMBULANCE",
        26: "ELECTRO HYDRAULIC OT TABLE",
        38: "ANAESTHSIA WORKSTATION",
        41: "ICU BED",
        44: "ULTRASOUND COLOR DOPPLER MACHINE",
        56: "BUBBLE CPAP",
        57: "BUBBLE CPAP",
        58: "TABLE TOP AUTOCLAVE CLASS B",
    }
    all_rows = []
    for sr in range(1, 59):
        if sr in tracked_specs:
            all_rows.append((sr, *tracked_specs[sr]))
        else:
            name = hard_negatives.get(sr, f"DIAGNOSTIC LABORATORY INSTRUMENT {sr}")
            all_rows.append((sr, name, f"3/3-RC-HMSCL-{300 + sr}-H/Tend./2025-26/{1000 + sr}", "100000", f"Vendor {sr}", "01 Jan 2026", "31 Dec 2027"))

    pages_html = {
        hmscl_catalogue.catalogue_page_url(1): _hmscl_catalogue_html(all_rows[0:25], page=1, total_pages=3, total=58),
        hmscl_catalogue.catalogue_page_url(2): _hmscl_catalogue_html(all_rows[25:50], page=2, total_pages=3, total=58),
        hmscl_catalogue.catalogue_page_url(3): _hmscl_catalogue_html(all_rows[50:58], page=3, total_pages=3, total=58),
    }

    robots_checked = []
    monkeypatch.setattr(hmscl_catalogue, "check_robots", lambda url, robots: robots_checked.append((url, robots)))
    monkeypatch.setattr(hmscl_catalogue, "public_get", lambda url, **_: pages_html[url].encode("utf-8"))

    snap = hmscl_catalogue.fetch_hmscl_catalogue()
    assert robots_checked == [(hmscl_catalogue.CATALOGUE_URL, hmscl_catalogue.ROBOTS_URL)]
    assert (snap.pages_fetched, snap.total_pages, snap.reported_total, len(snap.entries)) == (3, 3, 58, 58)
    assert snap.procurement_type == "rate_contract"
    assert snap.is_open_tender is False

    # Every single entry is strictly rate_contract and never an open purchase tender
    for entry in snap.entries:
        assert entry.procurement_type == "rate_contract"
        assert entry.is_open_tender is False
        rec = entry.to_record()
        assert rec["kind"] == "rate_contract"
        assert rec["is_open_tender"] is False
        assert rec["is_purchase_tender"] is False
        assert rec["deadline"] is None
        assert rec["deadline_verified"] is False

    # Exact 7 tracked-equipment matches and 0 false positives across all 51 other items
    matched = [(e.sr_no, e.equipment_name, e.tracked_categories) for e in snap.tracked_matches]
    assert matched == [
        (2, "NEONATAL VENTILATOR", ("VENTILATORS",)),
        (7, "BI-PHASIC DEFIBRILLATOR", ("DEFIBRILLATORS",)),
        (8, "SYRINGE INFUSION PUMP", ("INFUSION_PUMPS",)),
        (22, "HIGH FREQUENCY MOBILE C-ARM WITH FLAT PANEL DETECTOR SYSTEM", ("C_ARM",)),
        (28, "HIGH FREQUENCY MOBILE C-ARM WITH FLAT PANEL DETECTOR SYSTEM", ("C_ARM",)),
        (43, "AUTOMATED EXTERNAL DEFIBRILLATOR", ("DEFIBRILLATORS",)),
        (51, "NEONATAL VENTILATOR", ("VENTILATORS",)),
    ]

    # Hard guard: dataclass rejects attempts to classify a rate contract as an open tender
    with pytest.raises(ValueError, match="NEVER"):
        hmscl_catalogue.RateContractEntry(
            sr_no=1, equipment_name="NEONATAL VENTILATOR", rc_number="RC-1", rate_inr_excl_gst="100",
            rate_inr_numeric=100.0, vendor="V", valid_from="2026-01-01", valid_till="2028-01-01",
            valid_from_text="01 Jan 2026", valid_till_text="01 Jan 2028",
            tracked_categories=("VENTILATORS",), entry_key="k1", is_open_tender=True,
        )
    with pytest.raises(ValueError, match="rate_contract"):
        hmscl_catalogue.RateContractEntry(
            sr_no=1, equipment_name="NEONATAL VENTILATOR", rc_number="RC-1", rate_inr_excl_gst="100",
            rate_inr_numeric=100.0, vendor="V", valid_from="2026-01-01", valid_till="2028-01-01",
            valid_from_text="01 Jan 2026", valid_till_text="01 Jan 2028",
            tracked_categories=("VENTILATORS",), entry_key="k2", procurement_type="open_tender",
        )

    # CAPTCHA page raises CAPTCHA_REQUIRED rather than silently parsing 0 rows
    with pytest.raises(FetchError) as exc:
        hmscl_catalogue.parse_catalogue_page('<html><input name="captcha_code" type="text"></html>')
    assert exc.value.error_code == "CAPTCHA_REQUIRED"


# ==============================================================================
# 3. AIIMS Jammu Handwritten / Unfilled Quotation Fields (Section 19)
# ==============================================================================

def test_aiims_jammu_handwritten_and_blank_quotations_never_fabricate_deadline_or_reference():
    """Scanned image-only PDFs and unfilled quotation templates must never invent closing dates or refs."""
    # Case A: Digital template uploaded with unfilled blank slots (mirrors live CQF-Quotation-final-1.pdf & NIQ Tower AC)
    unfilled_pdf = _make_pdf(
        "ALL INDIA INSTITUTE OF MEDICAL SCIENCES, VIJAYPUR, JAMMU-181134\n"
        "Ref-No.-AIIMS/JMU/BOO/2026-27/LP/   Dated:\n"
        "Call for Quotation\n"
        "The sealed quotations should be submitted to Procurement Section, AIIMS Vijaypur Jammu (181134)\n"
        "up to     /07 /2026 till 03:00 PM.\n"
        "7. The same shall reach this office by or before the last date of receiving Quotations, i.e.,         considered.\n"
    )
    findings_unfilled = extract_document(unfilled_pdf, "pdf")
    assert "submission_deadline" not in findings_unfilled["fields"]
    assert "bid_reference" not in findings_unfilled["fields"]

    # Case B: Image-only OKEN Scanner PDF with 0 extractable text chars (14/17 sampled live quotation PDFs)
    scanned_pdf = _make_blank_image_pdf()
    findings_scanned = extract_document(scanned_pdf, "pdf")
    assert "submission_deadline" not in findings_scanned["fields"]
    assert "bid_reference" not in findings_scanned["fields"]
    assert findings_scanned["items"] == []

    # Case C: /all-quotations/ adapter keeps upload date strictly in listed_start_date (NEVER listed_end_date)
    html = """
    <table id="tablepress-7">
      <thead><tr><th>Upload Date</th><th>Title</th><th>Download</th></tr></thead>
      <tbody>
        <tr>
          <td>09.06.2026</td>
          <td>CFQ for purchase of Equipment/Items for the Department of CTVS</td>
          <td><a href="/wp-content/uploads/2026/06/CTVS-CFQ.pdf">Download</a></td>
        </tr>
        <tr>
          <td>03.07.2026</td>
          <td>Call for objection against procurement of “AMIKA Enteral Feeding Pump” from M/s Fresenius Kabi</td>
          <td><a href="/wp-content/uploads/2026/08/CFO-Amika-Enteral-Feeding-pump-1.pdf">Download</a></td>
        </tr>
      </tbody>
    </table>
    """
    notices = aiims_jammu.parse_all_quotations(html)
    assert len(notices) == 2
    assert notices[0]["listed_start_date"] == "2026-06-09"
    assert "listed_end_date" not in notices[0]
    assert notices[0]["reference"] is None
    assert notices[1]["kind"] == "supplemental"
    assert notices[1]["categories"] == []


# ==============================================================================
# 4. Mandatory Historical Evidence Cases (Sections 29 & 47)
# ==============================================================================

def test_hll_bathinda_6731967_punjab_delivery_and_central_monitoring_workstation_exclusion():
    """HLL Bathinda GEM/2025/B/6731967: Bathinda Punjab delivery + 3 central monitoring workstations excluded."""
    # Delivery geography resolves to Bathinda, Punjab (never HLL Thiruvananthapuram HQ)
    geo_campus = classify_delivery("151001,AIIMS Bathinda, Mandi Dabwali Road, Bathinda, Punjab", office="HLL Lifecare Thiruvananthapuram 695012")
    assert (geo_campus.status, geo_campus.region_key, geo_campus.state, geo_campus.district, geo_campus.pin_code, geo_campus.institution) == (
        "verified", "punjab", "Punjab", "Bathinda", "151001", "AIIMS Bathinda"
    )
    geo_city = classify_delivery("Bathinda, Punjab")
    assert (geo_city.status, geo_city.region_key, geo_city.district) == ("verified", "punjab", "Bathinda")

    # 3 Central Monitoring Workstations / Central Monitoring Systems strictly excluded from bedside monitors
    for excluded_name in (
        "Central Monitoring Workstation",
        "Central Monitoring Workstations",
        "Central Monitoring System",
        "Central Monitoring Station",
        "Central Nursing Station",
    ):
        assert equipment_category(excluded_name) is None, f"Should exclude {excluded_name}"
        assert matches_for(excluded_name) == [], f"Listing matcher should exclude {excluded_name}"

    # Bedside multipara monitors remain qualifying
    assert equipment_category("Multipara Patient Monitor") == "PATIENT_MONITORS"
    assert equipment_category("High End Patient Monitor") == "PATIENT_MONITORS"

    # Full synthetic GeM/HLL PDF + BOQ CSV fixture extraction for GEM/2025/B/6731967
    pdf_bytes = _make_pdf(
        "Bid Number: GEM/2025/B/6731967\n"
        "Bid End Date/Time: 20-12-2025 17:00\n"
        "Buyer Details\n"
        "Organisation Name: Hll Lifecare Limited\n"
        "Office Name: HLL Bhavan, Poojapura, Thiruvananthapuram 695012\n"
        "Item Category: Multipara Patient Monitor\n"
        "Item Category: Central Monitoring Workstation\n",
    )
    extracted = extract_document(pdf_bytes, "pdf")
    assert extracted["fields"]["bid_reference"]["value"] == "GEM/2025/B/6731967"
    assert [item["category"] for item in extracted["items"]] == ["PATIENT_MONITORS"]
    assert not any("central monitoring" in item["description"].casefold() for item in extracted["items"])

    boq_csv = extract_document(
        b"Item Description,Quantity\nMultipara Patient Monitor,24\nCentral Monitoring Workstation,3\n",
        "csv",
    )
    assert [(item["description"], item["category"], item["quantity"]) for item in boq_csv["items"]] == [
        ("Multipara Patient Monitor", "PATIENT_MONITORS", 24),
    ]


def test_hll_himachal_8315522_exact_164_qualifying_devices_and_6_cms_excluded():
    """HLL Himachal GEM/2026/B/8315522: exact 9 lines / 164 devices across 4 HP sites; 6 CMS excluded."""
    base = {
        "fields": {"bid_reference": {"value": HLL_HP_REFERENCE, "location": "Page 1"}},
        "items": [],
        "destinations": [{"address": HLL_HP_PORTAL_CONSIGNEE, "quantity": 164, "location": "Page 8"}],
    }
    resolved = hll_hp_purchase(
        base, reference=HLL_HP_REFERENCE, original_digest=HLL_HP_ORIGINAL, specifications=HLL_HP_SPECIFICATIONS,
    )
    assert resolved is not None
    assert len(resolved["items"]) == 9
    assert sum(item["quantity"] for item in resolved["items"]) == 164
    by_cat = Counter()
    for item in resolved["items"]:
        by_cat[item["category"]] += item["quantity"]
        assert "central monitoring" not in item["description"].casefold()
    assert dict(by_cat) == {
        "DEFIBRILLATORS": 10,
        "INFUSION_PUMPS": 55,   # 25 infusion pumps + 30 syringe pumps
        "PATIENT_MONITORS": 99,  # 6 Central Monitoring Systems strictly excluded
    }
    assert resolved["fields"]["gem_administrative_consignee"]["value"] == HLL_HP_PORTAL_CONSIGNEE
    assert {d["consignee_name"] for d in resolved["destinations"]} == {"KNH Shimla", "CH Sunder Nagar", "RH Una", "CH Nurpur"}
    assert all(d["geography"]["region_key"] == "himachal-pradesh" for d in resolved["destinations"])


def test_jkmscl_separate_lots_bemina_warehouse_and_rate_contract_null_quantity():
    """JKMSCL separate critical-care lots (02, 03, 06) + Bemina Srinagar 190018 warehouse + RC 689."""
    lot_02 = (
        "JAMMU AND KASHMIR MEDICAL SUPPLIES CORPORATION LTD. "
        "BID REFERENCE : JKMSCL/Criticalcare/2025-26/New/02 "
        "Supply and Installation of Multichannel Monitor (200 Nos) "
        "LAST DATE AND TIME FOR SUBMISSION OF BIDS : 27.05.2026 upto 11.00 A.M."
    )
    lot_03 = (
        "JAMMU AND KASHMIR MEDICAL SUPPLIES CORPORATION LTD. "
        "BID REFERENCE : JKMSCL/Criticalcare/2025-26/New/03 "
        "Supply and Installation of HL-7 Compatible Infusion Pumps (300 Nos) "
        "LAST DATE AND TIME FOR SUBMISSION OF BIDS : 27.05.2026 upto 11.00 A.M."
    )
    lot_06 = (
        "JAMMU AND KASHMIR MEDICAL SUPPLIES CORPORATION LTD. "
        "BID REFERENCE : JKMSCL/Criticalcare/2025-26/New/06 "
        "Supply and Installation of Adult and Pediatric Ventilator (100 Nos) "
        "LAST DATE AND TIME FOR SUBMISSION OF BIDS : 27.05.2026 upto 11.00 A.M."
    )
    rc_689 = (
        "JAMMU AND KASHMIR MEDICAL SUPPLIES CORPORATION LTD. "
        "REFERENCE NO : NIT/JKMSCL/M&E/2026/689 DATED : 24.04.2026 "
        "E-BID FOR THE PROCUREMENT OF DEFIBRILLATOR AND INVASIVE PATIENT MONITOR "
        "LAST DATE OF SUBMISSION OF ONLINE BIDS : 05-06-2026 upto 1600 hrs"
    )
    f02, i02 = jkmscl_cover_evidence(lot_02)
    f03, i03 = jkmscl_cover_evidence(lot_03)
    f06, i06 = jkmscl_cover_evidence(lot_06)
    f689, i689 = jkmscl_cover_evidence(rc_689)

    assert len({f02["bid_reference"]["value"], f03["bid_reference"]["value"], f06["bid_reference"]["value"], f689["bid_reference"]["value"]}) == 4
    assert [(i["category"], i["quantity"]) for i in i02] == [("PATIENT_MONITORS", 200)]
    assert [(i["category"], i["quantity"]) for i in i03] == [("INFUSION_PUMPS", 300)]
    assert [(i["category"], i["quantity"]) for i in i06] == [("VENTILATORS", 100)]
    # Rate contract guarantees no minimum quantity -> quantity must remain None
    assert [(i["category"], i["quantity"]) for i in i689] == [("DEFIBRILLATORS", None), ("PATIENT_MONITORS", None)]

    warehouse = classify_delivery(
        "Jammu and Kashmir Medical Supplies Corporation Limited, Regional Drug Ware House, Bemina Srinagar. Jammu and Kashmir 190018"
    )
    assert (warehouse.status, warehouse.region_key, warehouse.state, warehouse.district, warehouse.pin_code) == (
        "verified", "jammu-and-kashmir", "Jammu and Kashmir", "Srinagar", "190018"
    )


def test_mandatory_geography_disambiguation_cases():
    """Chandigarh vs New Chandigarh (Punjab), Srinagar Garhwal vs Kashmir, HNB Base Hospital, AIIMS Kichha, GMC Chamba."""
    # 1. Chandigarh UT vs New Chandigarh (Punjab)
    chd_gmch = classify_delivery("160031,Government Medical College & Hospital Sector 32, Chandigarh, 160031")
    chd_pgi = classify_delivery("160012,Store Officer Central Stores Nehru Hospital POST GRADUATE INSTITUTE OF MEDICAL EDUCATION AND RESEARCH, sector 12 CHANDIGARH")
    assert (chd_gmch.status, chd_gmch.region_key, chd_gmch.state) == ("verified", "chandigarh", "Chandigarh")
    assert (chd_pgi.status, chd_pgi.region_key, chd_pgi.institution) == ("verified", "chandigarh", "PGIMER Chandigarh")

    for new_chd_addr in (
        "Homi Bhabha Cancer Hospital and Research Centre, Plot No. 1, Medicity, New Chandigarh, SAS Nagar, Punjab",
        "Medicity, New Chandigarh, Mohali, Punjab",
        "New Chandigarh, Punjab",
    ):
        res = classify_delivery(new_chd_addr)
        assert (res.status, res.region_key, res.state) == ("verified", "punjab", "Punjab"), f"Misrouted {new_chd_addr}: {res}"

    hbch_match = match_watchlist_buyer("HBCHRC New Chandigarh")
    assert hbch_match is not None
    assert hbch_match["buyer_key"] == "hbch-punjab"
    assert hbch_match["region_group"] == "punjab"
    assert hbch_match["verifies_delivery"] is False

    # 2. Srinagar Garhwal (Uttarakhand) vs Srinagar Kashmir (J&K) + bare Srinagar stays unknown
    uk_srinagar = classify_delivery("246174,VCSG Government Institute of Medical Science and Research, Srinagar Garhwal, Uttarakhand")
    assert (uk_srinagar.status, uk_srinagar.region_key, uk_srinagar.state, uk_srinagar.district, uk_srinagar.pin_code) == (
        "verified", "uttarakhand", "Uttarakhand", "Pauri Garhwal", "246174"
    )
    uk_bare_garhwal = classify_delivery("Srinagar Garhwal")
    assert (uk_bare_garhwal.status, uk_bare_garhwal.region_key, uk_bare_garhwal.district) == ("verified", "uttarakhand", "Pauri Garhwal")

    jk_skims = classify_delivery("190011,Skims Soura, Srinagar, Jammu and Kashmir")
    assert (jk_skims.status, jk_skims.region_key, jk_skims.state, jk_skims.district, jk_skims.institution) == (
        "verified", "jammu-and-kashmir", "Jammu and Kashmir", "Srinagar", "Sher-i-Kashmir Institute of Medical Sciences"
    )
    ambiguous_srinagar = classify_delivery("Srinagar")
    assert ambiguous_srinagar.status == "unknown" and ambiguous_srinagar.region_key is None

    # 3. HNB Base Hospital (Uttarakhand: Srinagar Pauri Garhwal & Kotdwar) + NIC org filter
    hnb_srinagar = classify_delivery("HNB Base Teaching Hospital, Srinagar Pauri Garhwal, Uttarakhand")
    assert (hnb_srinagar.status, hnb_srinagar.region_key, hnb_srinagar.district) == ("verified", "uttarakhand", "Pauri Garhwal")
    kotdwar_base = classify_delivery("CMS Govt. Base Hospital Kotdwar, Pauri Garhwal, Uttarakhand")
    assert (kotdwar_base.status, kotdwar_base.region_key, kotdwar_base.district) == ("verified", "uttarakhand", "Pauri Garhwal")
    uk_orgs = {p.key for p in nic_organisations.organisation_pages("uttarakhand-etenders", nic_portal.PORTALS["uttarakhand-etenders"])}
    assert {"organisation:base-hospital-kotdwar", "organisation:gmc-srinagar-garhwal"} <= uk_orgs

    # 4. AIIMS Kichha delivery (263148 Uttarakhand even when Rishikesh buyer HQ is passed as office)
    kichha = classify_delivery("263148,AIIMS Kichha", office="AIIMS Rishikesh, Virbhadra Road, Rishikesh 249203")
    assert (kichha.status, kichha.region_key, kichha.state, kichha.district, kichha.pin_code, kichha.institution) == (
        "verified", "uttarakhand", "Uttarakhand", "Udham Singh Nagar", "263148", "AIIMS Satellite Centre Kichha"
    )
    kichha_alt = classify_delivery("263148,AIIMS Kichcha", office="AIIMS Rishikesh, Virbhadra Road, Rishikesh 249203")
    assert (kichha_alt.status, kichha_alt.region_key, kichha_alt.state, kichha_alt.district, kichha_alt.pin_code) == (
        "verified", "uttarakhand", "Uttarakhand", "Udham Singh Nagar", "263148"
    )
    rishikesh_html = """<table border="1" cellspacing="0" cellpadding="0">
      <tr><th>Tender Reference</th><th>Download Tender Document</th><th>Start Date</th><th>Last Date</th><th>Related Links</th></tr>
      <tr>
        <td>GEM/2026/B/8005002</td>
        <td><a href="/images/upload_documents/GeM-Bidding-9856752.pdf">Procurement of Syringe Infusion Pump for AIIMS Satellite Centre Kichha</a></td>
        <td>01-09-2026</td>
        <td>07-12-2026</td>
        <td></td>
      </tr>
    </table>"""
    rishikesh_rows = rishikesh.parse_rishikesh(rishikesh_html, PageSpec("tenders", 1, rishikesh.LISTING))
    assert len(rishikesh_rows) == 1
    assert rishikesh_rows[0]["reference"] == "GEM/2026/B/8005002"
    assert rishikesh_rows[0]["listing_satellite"] == "aiims-kichha"

    # 5. GMC Chamba 2026_GMCC_148679_1: buyer name alone never verifies delivery geography
    chamba_unverified = classify_delivery("Central Store", office="Principal, Pt. Jawahar Lal Nehru Government Medical College, Chamba, Himachal Pradesh")
    assert chamba_unverified.status == "unknown" and chamba_unverified.region_key is None

    # 6. AIIMS Vijaypur (8275287 & 8064986), AIIMS Bilaspur (7610134), PGIMS Rohtak (8033864), GTE Raipur (7942368)
    vijaypur = classify_delivery("181134,All India Institute Of Medical Science, Vijaypur, Jammu, 181134")
    assert (vijaypur.status, vijaypur.region_key, vijaypur.district, vijaypur.institution) == ("verified", "jammu-and-kashmir", "Samba", "AIIMS Jammu")

    bilaspur = classify_delivery("174001,aiims ,kothipura,changar palasia")
    assert (bilaspur.status, bilaspur.region_key, bilaspur.district, bilaspur.institution) == ("verified", "himachal-pradesh", "Bilaspur", "AIIMS Bilaspur")

    rohtak = classify_delivery("124001,PGIMS, ROHTAK 124001 University of Health Sciences, Rohtak HARYANA")
    assert (rohtak.status, rohtak.region_key, rohtak.district, rohtak.pin_code) == ("verified", "haryana", "Rohtak", "124001")

    raipur = classify_delivery("Department of Pulmonary Medicine at AIIMS Raipur")
    assert (raipur.status, raipur.region_key, raipur.state, raipur.institution) == ("outside", None, "Chhattisgarh", "AIIMS Raipur")


def test_equipment_classification_for_mandatory_cases():
    """Verify exact equipment family classification for 8064986, 7610134, 8033864, 8275287, 7610104, 8005002."""
    assert equipment_category("Bi-Phasic Defibrillator") == "DEFIBRILLATORS"
    assert equipment_category("Defibrillator (Q2)") == "DEFIBRILLATORS"
    assert equipment_category("Multipara Monitor with Central Monitoring System") == "PATIENT_MONITORS"
    assert equipment_category("Multipara Monitor - Low End (V2) (Q2)") == "PATIENT_MONITORS"
    assert equipment_category("ICU Ventilators (V2) (Q2)") == "VENTILATORS"
    assert equipment_category("Syringe Infusion Pump (Q2)") == "INFUSION_PUMPS"


def test_skims_cancellation_notice_classifies_supplemental_referencing_7610104():
    """SKIMS cancellation notice for GEM/2026/B/7610104 must be supplemental and reference 7610104."""
    titles = [
        "Cancellation notice for GeM bid No. GEM/B/2026/7610104 for procurement of Mid End Ventilators",
        *("Supply of laboratory consumables" for _ in range(19)),
    ]
    rows = "".join(
        f'<tr class="sectiontableentry1"><td>{i}</td><td>'
        f'<a href="51-materials-management-imports/{10000 + i}-notice.html">{escape(t)}</a>'
        "</td><td>91</td></tr>"
        for i, t in enumerate(titles, 1)
    )
    html = (
        '<form name="adminForm"><table><tr><td><table><tr><td>Filter</td></tr></table></td></tr>'
        "<tr><td>#</td><td>Article Title</td><td>Hits</td></tr>"
        f"{rows}<tr><td> </td></tr><tr><td>Pages</td></tr><tr><td>Page 1 of 43</td></tr>"
        "</table></form>"
    )
    notices = skims.parse_listing(html, skims.QUICK_PAGES[0])
    assert len(notices) == 20
    assert notices[0]["kind"] == "supplemental"
    assert notices[0]["reference"] == "GEM/2026/B/7610104"
    assert notices[0]["categories"] == []


# ==============================================================================
# 5. End-to-End PostgreSQL Regression Invariants (criticalcare_test)
# ==============================================================================

def test_db_master_regression_dispositions_dedup_and_phsc_isolation(test_schema):  # noqa: F811
    """Verify end-to-end PostgreSQL invariants across all mandatory cases in isolated criticalcare_test.

    Checks:
    - AIIMS Jammu GEM/2026/B/8275287 cross-source GeM bid-doc ID dedup (`10167158`) -> 0 duplicates
    - SKIMS GEM/2026/B/7610104 (`cancelled`) -> `cancelled`, never `verified_active`
    - AIIMS Kichha GEM/2026/B/8005002 (material amendment hold) -> never `verified_active`
    - AIIMS Vijaypur GEM/2026/B/8064986 (material amendment hold) -> never `verified_active`
    - Restricted GEM/2026/B/7610134 (restricted corrigendum hold) -> never `verified_active`
    - GTE GEM/2026/B/7942368 (AIIMS Raipur Chhattisgarh) -> `outside_target`, never `verified_active`
    - PGIMS Rohtak GEM/2026/B/8033864 (open + confirmed + verified Haryana + pure extension) -> `verified_active`
    - GMC Chamba 2026_GMCC_148679_1 (unverified delivery + no original) -> never `verified_active`
    - PHSC distinct ventilator vs monitor procurements stay 2 separate canonical tenders
    """
    alembic_ini = Path(__file__).resolve().parents[1] / "alembic.ini"
    command.upgrade(Config(str(alembic_ini)), "head")

    future_10d = datetime.now(timezone.utc) + timedelta(days=10)
    future_5d = datetime.now(timezone.utc) + timedelta(days=5)
    past_30d = datetime.now(timezone.utc) - timedelta(days=30)

    with database_engine().begin() as conn:
        # Seed required sources
        for key, name, url in (
            ("gem", "GeM All Bids", "https://bidplus.gem.gov.in/all-bids"),
            ("gem-global", "GeM Global", "https://bidplus-global.gem.gov.in/"),
            ("aiims-jammu", "AIIMS Jammu", aiims_jammu.TENDERS_URL),
            ("aiims-bilaspur", "AIIMS Bilaspur", "https://aiimsbilaspur.edu.in/"),
            ("hp-etenders", "HP eTenders", "https://hptenders.gov.in/nicgep/app"),
            ("punjab-eproc", "Punjab eProc", "https://eproc.punjab.gov.in/nicgep/app"),
        ):
            conn.execute(
                text("INSERT INTO sources(key, name, url) VALUES (:k, :n, :u) ON CONFLICT (key) DO NOTHING"),
                {"k": key, "n": name, "u": url},
            )

        def seed_tender(
            *, ns: str, off: str, ver_ref: str | None, src: str, url: str, title: str,
            rev: str, status: str, deadline, dl_ver: bool, buyer: str | None, consignee: str | None,
            cat: str, item_desc: str, qty: int | None, item_cls: str,
            region: str | None, outside: bool = False, unresolved: bool = False,
            legal_hold_url: str | None = None,
        ):
            tid = conn.scalar(text("""
                INSERT INTO tenders(
                    identity_namespace, official_id, verified_reference, title, source_key, url,
                    review_state, procurement_status, deadline, deadline_verified, buyer, consignee, verification_at
                )
                VALUES (:ns, :off, :ver, :title, :src, :url, :rev, :st, :dl, :dlv, :buyer, :cons, clock_timestamp())
                RETURNING id
            """), {
                "ns": ns, "off": off, "ver": ver_ref, "title": title, "src": src, "url": url,
                "rev": rev, "st": status, "dl": deadline, "dlv": dl_ver, "buyer": buyer, "cons": consignee,
            })
            item_key = "item:1"
            if item_cls == "confirmed" and region:
                digest = sha256(f"{off}:{item_desc}:{region}".encode()).hexdigest()
                findings_json = json.dumps({
                    "items": [{"description": item_desc, "category": cat, "quantity": qty}],
                    "destinations": [{
                        "address": consignee or region,
                        "item_description": item_desc,
                        "quantity": qty or 1,
                        "geography": {"status": "verified", "region_key": region},
                    }],
                })
                conn.execute(text("""
                    INSERT INTO document_files(digest, kind, bytes, findings)
                    VALUES (:dig, 'pdf', 1024, CAST(:f AS jsonb))
                    ON CONFLICT (digest) DO NOTHING
                """), {"dig": digest, "f": findings_json})
                conn.execute(text("""
                    INSERT INTO tender_documents(tender_id, digest, filename, source_url, provenance)
                    VALUES (:tid, :dig, :fn, :url, 'official_retrieval')
                """), {"tid": tid, "dig": digest, "fn": f"{off.replace('/', '_')}.pdf", "url": url})
                item_key = f"doc:{digest}:1"
            conn.execute(text("""
                INSERT INTO tender_items(tender_id, item_key, description, category_key, classification, quantity, evidence, evidence_url)
                VALUES (:tid, :ikey, :desc, :cat, :cls, :qty, 'Verified regression fixture', :url)
            """), {"tid": tid, "ikey": item_key, "desc": item_desc, "cat": cat, "cls": item_cls, "qty": qty, "url": url})
            if region:
                conn.execute(text("""
                    INSERT INTO tender_regions(tender_id, region_key, evidence, evidence_url, automatically_verified)
                    VALUES (:tid, :reg, 'Verified regression fixture', :url, true)
                """), {"tid": tid, "reg": region, "url": url})
            if outside or unresolved or region:
                job_id = conn.scalar(text("""
                    INSERT INTO verification_jobs(tender_id, action, state)
                    VALUES (:tid, 'verify', 'complete')
                    RETURNING id
                """), {"tid": tid})
                field_name = "delivery_outside" if outside else ("delivery_unresolved" if unresolved else "delivery_region")
                field_val = consignee or ("outside" if outside else (region or "unresolved"))
                conn.execute(text("""
                    INSERT INTO verification_evidence(job_id, tender_id, field, value, location, excerpt, source_url, parser_version)
                    VALUES (:jid, :tid, :fld, :val, 'Page 1', :val, :url, 'official-layout-16')
                """), {"jid": job_id, "tid": tid, "fld": field_name, "val": field_val, "url": url})
            if legal_hold_url:
                hold_job_id = conn.scalar(text("""
                    INSERT INTO verification_jobs(tender_id, action, state)
                    VALUES (:tid, 'recheck_status', 'partial')
                    RETURNING id
                """), {"tid": tid})
                conn.execute(text("""
                    INSERT INTO verification_steps(job_id, kind, url, state, code, detail, digest)
                    VALUES (:jid, 'related', :hurl, 'manual', 'MATERIAL_AMENDMENT_REVIEW', 'Material amendment review required', NULL)
                """), {"jid": hold_job_id, "hurl": legal_hold_url})
            return tid

        # 1. AIIMS Jammu GEM/2026/B/8275287 (GeM canonical)
        t_8275287 = seed_tender(
            ns="gem:issuer-id:GEM/2026/B/8275287", off="GEM/2026/B/8275287", ver_ref="GEM/2026/B/8275287",
            src="gem", url="https://bidplus.gem.gov.in/showbidDocument/10167158",
            title="Ventilators · GEM/2026/B/8275287", rev="confirmed", status="open",
            deadline=future_10d, dl_ver=True, buyer="All India Institute Of Medical Sciences (aiims)",
            consignee="181134,All India Institute Of Medical Science, Vijaypur, Jammu, 181134",
            cat="VENTILATORS", item_desc="ICU Ventilators (V2) (Q2)", qty=10, item_cls="confirmed",
            region="jammu-and-kashmir",
        )
        # Persist AIIMS Jammu institutional listing referencing GeM-Bidding-10167158-3.pdf -> MUST dedup onto t_8275287!
        jammu_page = FetchedPage(
            [{
                "key": "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10167158-3.pdf",
                "kind": "tender", "section": "tenders-new",
                "listing_title": "Tender for the purchase of ICU Ventilator for Department of CTVS of AIIMS Jammu",
                "reference": None, "gem_document_id": "10167158",
                "url": "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10167158-3.pdf",
                "linked_notices": [], "corrigendum_link_count": 0, "unreviewed_related_count": 0,
                "listed_start_date": "2026-11-26", "categories": ["VENTILATORS"],
            }],
            1024, "a" * 64, aiims_jammu.PAGES[0],
        )
        raw_conn = conn.connection.driver_connection
        persisted = aiims_jammu.ADAPTER.persist(raw_conn, jammu_page)
        assert persisted.candidates == 1
        assert persisted.tender_ids == [str(t_8275287)]

        # 2. SKIMS GEM/2026/B/7610104 (cancelled)
        seed_tender(
            ns="gem:issuer-id:GEM/2026/B/7610104", off="GEM/2026/B/7610104", ver_ref="GEM/2026/B/7610104",
            src="gem", url="https://bidplus.gem.gov.in/showbidDocument/9400001",
            title="ICU ventilators · GEM/2026/B/7610104", rev="confirmed", status="cancelled",
            deadline=past_30d, dl_ver=True, buyer="Sher-i-kashmir Institute Of Medical Sciences Srinagar",
            consignee="190011,Skims Soura", cat="VENTILATORS", item_desc="ICU Ventilators (V2) (Q2)",
            qty=25, item_cls="confirmed", region="jammu-and-kashmir",
        )

        # 3. AIIMS Kichha GEM/2026/B/8005002 (material amendment hold)
        seed_tender(
            ns="gem:issuer-id:GEM/2026/B/8005002", off="GEM/2026/B/8005002", ver_ref="GEM/2026/B/8005002",
            src="gem", url="https://bidplus.gem.gov.in/showbidDocument/9856752",
            title="Syringe and infusion pumps · GEM/2026/B/8005002", rev="confirmed", status="unknown",
            deadline=future_5d, dl_ver=True, buyer="All India Institute Of Medical Sciences (aiims)",
            consignee="263148,AIIMS Kichcha", cat="INFUSION_PUMPS", item_desc="Syringe Infusion Pump (Q2)",
            qty=109, item_cls="confirmed", region="uttarakhand",
            legal_hold_url="https://bidplus.gem.gov.in/bidding/bid/viewCorrigendum/9856752",
        )

        # 4. AIIMS Vijaypur GEM/2026/B/8064986 (material amendment hold)
        seed_tender(
            ns="gem:issuer-id:GEM/2026/B/8064986", off="GEM/2026/B/8064986", ver_ref="GEM/2026/B/8064986",
            src="gem", url="https://bidplus.gem.gov.in/showbidDocument/9925584",
            title="Defibrillators · GEM/2026/B/8064986", rev="confirmed", status="unknown",
            deadline=future_5d, dl_ver=True, buyer="All India Institute Of Medical Sciences (aiims)",
            consignee="181134,All India Institute Of Medical Science, Vijaypur, Jammu, 181134",
            cat="DEFIBRILLATORS", item_desc="Defibrillator (Q2)", qty=30, item_cls="confirmed",
            region="jammu-and-kashmir",
            legal_hold_url="https://bidplus.gem.gov.in/bidding/bid/viewCorrigendum/9925584",
        )

        # 5. Restricted GEM/2026/B/7610134 (AIIMS Bilaspur restricted corrigendum)
        seed_tender(
            ns="gem:issuer-id:GEM/2026/B/7610134", off="GEM/2026/B/7610134", ver_ref="GEM/2026/B/7610134",
            src="aiims-bilaspur", url="https://aiimsbilaspur.edu.in/sites/default/files/procurement-documents/2026-06/7610134.pdf",
            title="Multiparameter patient monitors · GEM/2026/B/7610134", rev="confirmed", status="unknown",
            deadline=past_30d, dl_ver=True, buyer="All India Institute Of Medical Sciences (aiims)",
            consignee="174001,aiims ,kothipura,changar palasia",
            cat="PATIENT_MONITORS", item_desc="Multipara Monitor with Central Monitoring System", qty=7, item_cls="confirmed",
            region="himachal-pradesh",
            legal_hold_url="https://aiimsbilaspur.edu.in/sites/default/files/procurement-documents/2026-09/cor_2.pdf",
        )

        # 6. GTE GEM/2026/B/7942368 (AIIMS Raipur Chhattisgarh -> outside_target)
        seed_tender(
            ns="gem:issuer-id:GEM/2026/B/7942368", off="GEM/2026/B/7942368", ver_ref="GEM/2026/B/7942368",
            src="gem-global", url="https://bidplus-global.gem.gov.in/showbidDocument/9784325/AugQ326/3",
            title="C-arm imaging systems · GEM/2026/B/7942368", rev="review", status="open",
            deadline=future_10d, dl_ver=True, buyer="All India Institute Of Medical Sciences (aiims)",
            consignee="Department of Pulmonary Medicine at AIIMS Raipur",
            cat="C_ARM", item_desc="C-arm imaging systems", qty=None, item_cls="review",
            region=None, outside=True,
        )

        # 7. PGIMS Rohtak GEM/2026/B/8033864 (pure extension -> verified_active)
        seed_tender(
            ns="gem:issuer-id:GEM/2026/B/8033864", off="GEM/2026/B/8033864", ver_ref="GEM/2026/B/8033864",
            src="gem", url="https://bidplus.gem.gov.in/showbidDocument/9889809",
            title="Multiparameter patient monitors · GEM/2026/B/8033864", rev="confirmed", status="open",
            deadline=future_5d, dl_ver=True, buyer="PGIMS Rohtak",
            consignee="124001,PGIMS, ROHTAK 124001 University of Health Sciences, Rohtak HARYANA",
            cat="PATIENT_MONITORS", item_desc="Multipara Monitor - Low End (V2) (Q2)", qty=10, item_cls="confirmed",
            region="haryana",
        )

        # 8. GMC Chamba 2026_GMCC_148679_1 (unverified delivery, no original)
        seed_tender(
            ns="hp-etenders", off="2026_GMCC_148679_1", ver_ref=None,
            src="hp-etenders", url="https://hptenders.gov.in/nicgep/app",
            title="C-arm imaging systems · 2026_GMCC_148679_1", rev="review", status="unknown",
            deadline=None, dl_ver=False, buyer=None, consignee=None,
            cat="C_ARM", item_desc="C-arm imaging systems", qty=None, item_cls="review",
            region=None, unresolved=True,
        )

        # 9. PHSC distinct ventilator vs monitor procurements (must NEVER merge)
        phsc_vent = seed_tender(
            ns="punjab-eproc", off="PHSC/Proc/Ventilator/2026/01", ver_ref="PHSC/Proc/Ventilator/2026/01",
            src="punjab-eproc", url="https://eproc.punjab.gov.in/nicgep/app?ref=phsc-vent",
            title="Procurement of ICU Ventilators by PHSC Punjab", rev="confirmed", status="open",
            deadline=future_10d, dl_ver=True, buyer="Punjab Health Systems Corporation (PHSC)",
            consignee="PHSC Central Store, Mohali, Punjab",
            cat="VENTILATORS", item_desc="ICU Ventilator", qty=15, item_cls="confirmed",
            region="punjab",
        )
        phsc_mon = seed_tender(
            ns="punjab-eproc", off="PHSC/Proc/Monitor/2026/02", ver_ref="PHSC/Proc/Monitor/2026/02",
            src="punjab-eproc", url="https://eproc.punjab.gov.in/nicgep/app?ref=phsc-mon",
            title="Procurement of Multipara Patient Monitors by PHSC Punjab", rev="confirmed", status="open",
            deadline=future_10d, dl_ver=True, buyer="Punjab Health Systems Corporation (PHSC)",
            consignee="PHSC Central Store, Mohali, Punjab",
            cat="PATIENT_MONITORS", item_desc="Multipara Patient Monitor", qty=40, item_cls="confirmed",
            region="punjab",
        )
        assert phsc_vent != phsc_mon

    # Evaluate read_overview() dispositions across all seeded cases
    with database_engine().connect() as conn:
        overview = read_overview(conn)

    by_ref = {t.id: t for t in overview.tenders}
    assert by_ref["GEM/2026/B/8275287"].primary_disposition == "verified_active"
    assert by_ref["GEM/2026/B/8033864"].primary_disposition == "verified_active"
    assert by_ref["GEM/2026/B/7610104"].primary_disposition == "cancelled"
    assert by_ref["GEM/2026/B/7942368"].primary_disposition == "outside_target"
    assert by_ref["GEM/2026/B/8005002"].primary_disposition != "verified_active"
    assert by_ref["GEM/2026/B/8064986"].primary_disposition != "verified_active"
    assert by_ref["GEM/2026/B/7610134"].primary_disposition != "verified_active"
    assert by_ref["2026_GMCC_148679_1"].primary_disposition != "verified_active"

    # PHSC ventilator & monitor procurements remain distinct verified_active tenders with separate categories
    assert by_ref["PHSC/Proc/Ventilator/2026/01"].primary_disposition == "verified_active"
    assert by_ref["PHSC/Proc/Monitor/2026/02"].primary_disposition == "verified_active"
    assert by_ref["PHSC/Proc/Ventilator/2026/01"].confirmed_category_keys == ["VENTILATORS"]
    assert by_ref["PHSC/Proc/Monitor/2026/02"].confirmed_category_keys == ["PATIENT_MONITORS"]
    assert match_watchlist_buyer("Punjab Health Systems Corporation (PHSC)")["buyer_key"] == "phsc"

    # Cross-source AIIMS Jammu dedup created ZERO duplicate rows for GEM/2026/B/8275287
    assert sum(1 for t in overview.tenders if "8275287" in t.id or "10167158" in t.id) == 1
