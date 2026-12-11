"""Phase 13 regression tests for HITES pagination/archive/lots, HMSCL underlying tenders, and regional scopes."""

from __future__ import annotations

import json
import pytest

from critical_app.adapters import ADAPTERS, hmscl_catalogue, regional_institutions
from critical_app.adapters.types import FetchError, PageSpec
from critical_app.buyer_watchlist import match_watchlist_buyer
from critical_app.delivery_geography import classify_delivery
from critical_app.document_extract import equipment_category
from critical_app.adapters.listings import matches_for


# ==============================================================================
# 1. HITES Pagination, Archive Discovery, Attachment Roles & Lot Isolation
# ==============================================================================

def test_hites_pagination_followups_and_repeated_page_detection():
    p1 = regional_institutions.hites_current_page(1)
    p5 = regional_institutions.hites_current_page(5)
    assert p1 == PageSpec("current-tenders", 1, regional_institutions.HITES_LISTING_URL)
    assert p5 == PageSpec("current-tenders:5", 5, regional_institutions.HITES_LISTING_URL)

    with pytest.raises(ValueError):
        regional_institutions.hites_current_page(0)
    with pytest.raises(ValueError):
        regional_institutions.hites_current_page(regional_institutions.HITES_MAX_CURRENT_PAGES + 1)

    # Current live API omits totalPages/totalCount -> no follow-ups emitted
    live_style_payload = {"status": True, "message": "Successfully Fetched", "object": [{"id": "1"}]}
    assert regional_institutions.hites_pagination_followups(live_style_payload, p1) == ()

    # If HITES adds totalPages metadata -> emit bounded next page up to HITES_MAX_CURRENT_PAGES
    paged_payload = {"status": True, "totalPages": 3, "object": [{"id": "1"}]}
    assert regional_institutions.hites_pagination_followups(paged_payload, p1) == (
        regional_institutions.hites_current_page(2),
    )
    assert regional_institutions.hites_pagination_followups({"status": True, "totalPages": 9, "object": [{"id": "1"}]}, p5) == ()

    # If HITES adds totalCount metadata -> emit bounded next page when remaining records exist
    counted_payload = {"status": True, "totalCount": 120, "object": [{"id": str(i)} for i in range(55)]}
    assert regional_institutions.hites_pagination_followups(counted_payload, p1) == (
        regional_institutions.hites_current_page(2),
    )

    # Archive search pages never emit current-tender pagination follow-ups
    arch_page = regional_institutions.HITES_ARCHIVE_PAGES[0]
    assert regional_institutions.hites_pagination_followups(paged_payload, arch_page) == ()

    # Repeated-page guard catches server-side ignored currentPage
    seen = {"T_ID_1", "T_ID_2"}
    assert regional_institutions.hites_is_repeated_page(seen, [{"listing_notice_id": "T_ID_1"}, {"listing_notice_id": "T_ID_2"}]) is True
    assert regional_institutions.hites_is_repeated_page(seen, [{"listing_notice_id": "T_ID_2"}, {"listing_notice_id": "T_ID_3"}]) is False
    assert regional_institutions.hites_is_repeated_page(seen, []) is False


def test_hites_archive_discovery_flags_wrapper_dates_and_handles_empty_search(monkeypatch):
    adapter = regional_institutions.HITES_ADAPTER
    # Quick plan stays 1 page for backward compatibility
    quick_pages = adapter.plan()
    assert quick_pages == [PageSpec("current-tenders", 1, regional_institutions.HITES_LISTING_URL)]

    # Archive plan exposes bounded target-region search pages on the verified HITES_LISTING_URL
    archive_pages = {p.key: p for p in adapter.plan_archive()}
    assert {"archive:jhajjar", "archive:haryana", "archive:punjab", "archive:himachal", "archive:chandigarh", "archive:uttarakhand"} <= set(archive_pages)
    assert all(p.url == regional_institutions.HITES_LISTING_URL for p in archive_pages.values())
    assert all(adapter.accepts_page(p) for p in archive_pages.values())

    # Unverified / forged archive endpoint URL still rejected
    with pytest.raises(FetchError) as err:
        adapter.fetch(PageSpec("archive", 2, "https://api.hllhites.com/hites/archive"))
    assert err.value.error_code == "UNSUPPORTED_PAGE"

    robots_calls = []
    api_headers = []
    monkeypatch.setattr(regional_institutions, "check_robots", lambda url, rob: robots_calls.append((url, rob)))

    archive_jhajjar_payload = {
        "status": True,
        "message": "Successfully Fetched",
        "object": [
            {
                "id": "1061",
                "tenderNo": "Bid Document",
                "name": "Procurement of Various Medical Equipment for Department of Onco-Anaesthesia, Pain and Palliative Medicine and on behalf of NCI-AIIMS, Jhajjar-Campus",
                "tenderDate": 1674498600000,
                "closingDate": 1693420200000,
                "corrigendumDate": 1689705000000,
                "masterDivisionDTO": {"name": "Procurement"},
            },
            {
                "id": "T_ID_1789714011388GAQ04zmBc7jVBC4",
                "tenderNo": "HITES/PCD/NCI AIIMS/Equip-III/26-27",
                "name": "Procurement of M & E Items for Dept. of BMT, NCI, Jhajjar",
                "tenderDate": 1789344000000,
                "closingDate": 1792022400000,
                "corrigendumDate": 0,
            },
        ],
    }
    group_1061_files = {
        "status": True,
        "object": [
            {"id": "4468", "fileName": "Tender List", "fileUrl": "data/HITES/tenders/_1456904961.pdf"},
            {"id": "4469", "fileName": "Bid Document", "fileUrl": "data/HITES/tenders/_36078429.zip"},
            {"id": "4552", "fileName": "Amendment 1", "fileUrl": "data/HITES/tenders/_1148140025.pdf"},
            {"id": "4906", "fileName": "Amendment ", "fileUrl": "data/HITES/tenders/_2128828933.zip"},
            {"id": "4907", "fileName": "Response to pre bid", "fileUrl": "data/HITES/tenders/_805321173.zip"},
            {"id": "4910", "fileName": "amendment 6", "fileUrl": "data/HITES/tenders/_259817478.pdf"},
            {"id": "5231", "fileName": "Amendment no 9", "fileUrl": "data/HITES/tenders/_2132425427.pdf"},
        ],
    }

    def fake_json_get(url, headers):
        api_headers.append((url, dict(headers)))
        if url == regional_institutions.HITES_FILE_URL:
            return json.dumps(group_1061_files).encode()
        if headers.get("search") == "Uttarakhand":
            return json.dumps({"status": True, "message": "Successfully Fetched", "object": []}).encode()
        return json.dumps(archive_jhajjar_payload).encode()

    monkeypatch.setattr(regional_institutions, "_hites_json_get", fake_json_get)

    fetched_jhajjar = adapter.fetch(archive_pages["archive:jhajjar"])
    assert fetched_jhajjar.followups == ()
    assert len(fetched_jhajjar.data) == 2
    assert "Observed 2 archived tenders for search 'Jhajjar'" in (fetched_jhajjar.scope_limit or "")
    by_id = {n["listing_notice_id"]: n for n in fetched_jhajjar.data}
    g1061 = by_id["1061"]
    assert g1061["listing_archive"] is True
    assert g1061["archive_wrapper_closing_unverified"] is True
    assert g1061["primary_document_role"] == "master_lot_index"
    assert g1061["url"].endswith("/data/HITES/tenders/_1456904961.pdf")
    assert [d["role"] for d in g1061["linked_notices"]] == ["amendment", "amendment", "amendment"]
    assert g1061["unreviewed_related_count"] == 3  # 3 ZIP packages quarantined, never spawned as tenders

    # Empty archive search returns 0 notices cleanly (no PARSE_ERROR)
    fetched_uk = adapter.fetch(archive_pages["archive:uttarakhand"])
    assert fetched_uk.data == []
    assert "Observed 0 archived tenders for search 'Uttarakhand'" in (fetched_uk.scope_limit or "")


def test_hites_attachment_role_classifier_and_nci_jhajjar_delivery_guard():
    assert regional_institutions.classify_hites_attachment("Tender List", "data/HITES/tenders/_1456904961.pdf") == "master_lot_index"
    assert regional_institutions.classify_hites_attachment("Bid Document", "data/HITES/tenders/_36078429.zip") == "multi_bid_zip_package"
    assert regional_institutions.classify_hites_attachment("Amendment ", "data/HITES/tenders/_2128828933.zip") == "amendment_zip_package"
    assert regional_institutions.classify_hites_attachment("Response to pre bid", "data/HITES/tenders/_805321173.zip") == "pre_bid_zip_package"
    assert regional_institutions.classify_hites_attachment("Amendment no 9", "data/HITES/tenders/_2132425427.pdf") == "amendment"
    assert regional_institutions.classify_hites_attachment("Corrigendum 1", "data/HITES/2026/corr.pdf") == "corrigendum"
    assert regional_institutions.classify_hites_attachment("Bid Document", "data/HITES/2026/BMTEQUIP3.pdf") == "bid_document"

    # Group 1061 GeM PDFs print 110029 Ansari Nagar New Delhi (parent HQ), NOT Jhajjar -> geography must NOT misclassify 110029 as Haryana
    hq_geo = classify_delivery("110029,Ansari Nagar, New Delhi")
    assert hq_geo.region_key != "haryana"
    assert hq_geo.status == "outside"

    # Actual NCI-AIIMS Jhajjar delivery (Equip-III Section VI p.45 & GEM/2026/B/8051265 PIN 124105) resolves to Haryana
    nci_equip3 = classify_delivery("The Director, National Cancer Institute - AIIMS (Jhajjar Campus), Badsha Village, Jhajjar, Haryana")
    assert (nci_equip3.status, nci_equip3.region_key, nci_equip3.district) == ("verified", "haryana", "Jhajjar")
    nci_pin = classify_delivery("124105,National Cancer Institute (NCI)-AIIMS Badsa, Jhajjar, Haryana")
    assert (nci_pin.status, nci_pin.region_key, nci_pin.district, nci_pin.pin_code) == ("verified", "haryana", "Jhajjar", "124105")

    # NCI-AIIMS Jhajjar Equip-III qualifying lots stay isolated by CPPP lot ID and equipment family
    assert matches_for("High end Multipara Monitor with Electronic Data Management System") == ["PATIENT_MONITORS"]
    assert matches_for("ICU Ventilator with Automatic Closed-loop Weaning with PAV") == ["VENTILATORS"]
    assert equipment_category("High end Multipara Monitor") == "PATIENT_MONITORS"
    assert equipment_category("ICU Ventilator") == "VENTILATORS"
    assert matches_for("HFNC") == []
    assert matches_for("Dialysis / CRRT Unit") == []
    assert equipment_category("HFNC") is None
    assert equipment_category("Dialysis / CRRT Unit") is None


# ==============================================================================
# 2. HMSCL Underlying-Tender Parsing, Grouping & Strict Non-Tender Invariants
# ==============================================================================

def test_hmscl_underlying_tender_ref_parsing_across_all_observed_formats():
    # All 7 tracked-equipment RC numbers observed live on hmscl.org.in
    tracked_cases = [
        ("3/3-RC-HMSCL-380-H/TEND./2026-27/9905-9906", "3/3-HMSCL-380-H/Tend./2026-27", "HMSCL-380-H", "2026-27", "9905-9906", "initial"),
        ("3/3-RC-HMSCL-380-H/Tend./2025-26/1411-1412", "3/3-HMSCL-380-H/Tend./2025-26", "HMSCL-380-H", "2025-26", "1411-1412", "initial"),
        ("3/3-RC-HMSCL-472-H/Tend./2025-26/10699-10700", "3/3-HMSCL-472-H/Tend./2025-26", "HMSCL-472-H", "2025-26", "10699-10700", "initial"),
        ("3/3-RC-HMSCL-494-H/Tend./2025-26/10686-10687", "3/3-HMSCL-494-H/Tend./2025-26", "HMSCL-494-H", "2025-26", "10686-10687", "initial"),
        ("3/3-RC-HMSCL-440-H/Tend./2025-26/7240", "3/3-HMSCL-440-H/Tend./2025-26", "HMSCL-440-H", "2025-26", "7240", "initial"),
        ("3/3-RC-HMSCL-440-H/Tend./2025-26/7236-37", "3/3-HMSCL-440-H/Tend./2025-26", "HMSCL-440-H", "2025-26", "7236-37", "initial"),
        ("3/3-RC-HMSCL-406-H/Tend./2025-26/4247", "3/3-HMSCL-406-H/Tend./2025-26", "HMSCL-406-H", "2025-26", "4247", "initial"),
    ]
    for rc, exp_ref, exp_code, exp_fy, exp_memo, exp_rev in tracked_cases:
        parsed = hmscl_catalogue.parse_underlying_tender_ref(rc)
        assert parsed is not None, f"Failed to parse {rc}"
        assert (parsed.tender_ref, parsed.tender_code, parsed.fiscal_year, parsed.dispatch_memo, parsed.revision_kind) == (
            exp_ref, exp_code, exp_fy, exp_memo, exp_rev
        )

    # Edge-case variants observed live across the 58-entry HMSCL catalogue
    swapped = hmscl_catalogue.parse_underlying_tender_ref("3/3-HMSCL-RC-480-H/Tend./2025-26/10703")
    assert swapped is not None and swapped.tender_code == "HMSCL-480-H" and swapped.tender_ref == "3/3-HMSCL-480-H/Tend./2025-26"

    revised = hmscl_catalogue.parse_underlying_tender_ref("3/3-RV-RC-HMSCL-329-H/Tend./2026-27/9772")
    assert revised is not None and revised.revision_kind == "revised" and revised.tender_code == "HMSCL-329-H"

    amended = hmscl_catalogue.parse_underlying_tender_ref("3/3-AM-RC-HMSCL-299-H/Tend./2025-26/5055-56")
    assert amended is not None and amended.revision_kind == "amended" and amended.tender_code == "HMSCL-299-H"

    typo_mscl = hmscl_catalogue.parse_underlying_tender_ref("3/3-RC-MSCL-454-H/Tend./2025-26/5803-5804")
    assert typo_mscl is not None and typo_mscl.tender_code == "HMSCL-454-H"

    double_dot = hmscl_catalogue.parse_underlying_tender_ref("3/3-RC-HMSCL-493-H/Tend../2026-27/10706")
    assert double_dot is not None and double_dot.tender_code == "HMSCL-493-H"

    nhm_branch = hmscl_catalogue.parse_underlying_tender_ref("3/3-RC-HMSCL-422-N/Tend./2025-26/6752")
    assert nhm_branch is not None and nhm_branch.branch == "N" and nhm_branch.tender_code == "HMSCL-422-N"

    trailing = hmscl_catalogue.parse_underlying_tender_ref("3/3-RC-HMSCL-299-H/Tend./2024-25/5051-52/Lab Reage")
    assert trailing is not None and trailing.trailing_note == "Lab Reage" and trailing.tender_code == "HMSCL-299-H"

    assert hmscl_catalogue.parse_underlying_tender_ref("UNSTRUCTURED-RC-01") is None


def test_hmscl_entry_validity_window_grouping_and_non_tender_invariant():
    assert hmscl_catalogue.SOURCE not in ADAPTERS

    entries = (
        hmscl_catalogue.RateContractEntry(
            sr_no=2, equipment_name="NEONATAL VENTILATOR",
            rc_number="3/3-RC-HMSCL-380-H/TEND./2026-27/9905-9906",
            rate_inr_excl_gst="3464601", rate_inr_numeric=3464601.0,
            vendor="SRI SRI ENTERPRISES", valid_from="2026-07-24", valid_till="2027-05-26",
            valid_from_text="24 Jul 2026", valid_till_text="26 May 2027",
            tracked_categories=("VENTILATORS",), entry_key="k2",
        ),
        hmscl_catalogue.RateContractEntry(
            sr_no=51, equipment_name="NEONATAL VENTILATOR",
            rc_number="3/3-RC-HMSCL-380-H/Tend./2025-26/1411-1412",
            rate_inr_excl_gst="3464601.77", rate_inr_numeric=3464601.77,
            vendor="SRI SRI ENTERPRISES", valid_from="2025-05-27", valid_till="2027-05-26",
            valid_from_text="27 May 2025", valid_till_text="26 May 2027",
            tracked_categories=("VENTILATORS",), entry_key="k51",
        ),
        hmscl_catalogue.RateContractEntry(
            sr_no=22, equipment_name="HIGH FREQUENCY MOBILE C-ARM WITH FLAT PANEL DETECTOR SYSTEM",
            rc_number="3/3-RC-HMSCL-440-H/Tend./2025-26/7240",
            rate_inr_excl_gst="2300000", rate_inr_numeric=2300000.0,
            vendor="Prognosys Medical Systems Private Limited", valid_from="2026-03-25", valid_till="2028-03-24",
            valid_from_text="25 Mar 2026", valid_till_text="24 Mar 2028",
            tracked_categories=("C_ARM",), entry_key="k22",
        ),
        hmscl_catalogue.RateContractEntry(
            sr_no=28, equipment_name="HIGH FREQUENCY MOBILE C-ARM WITH FLAT PANEL DETECTOR SYSTEM",
            rc_number="3/3-RC-HMSCL-440-H/Tend./2025-26/7236-37",
            rate_inr_excl_gst="2300000", rate_inr_numeric=2300000.0,
            vendor="Allengers Medical Systems Limited", valid_from="2026-03-25", valid_till="2028-03-24",
            valid_from_text="25 Mar 2026", valid_till_text="24 Mar 2028",
            tracked_categories=("C_ARM",), entry_key="k28",
        ),
        hmscl_catalogue.RateContractEntry(
            sr_no=7, equipment_name="BI-PHASIC DEFIBRILLATOR",
            rc_number="3/3-RC-HMSCL-472-H/Tend./2025-26/10699-10700",
            rate_inr_excl_gst="508000", rate_inr_numeric=508000.0,
            vendor="Adiaarj Technologies Pvt. Ltd.", valid_from="2026-09-22", valid_till="2028-09-21",
            valid_from_text="22 Sep 2026", valid_till_text="21 Sep 2028",
            tracked_categories=("DEFIBRILLATORS",), entry_key="k7",
        ),
        hmscl_catalogue.RateContractEntry(
            sr_no=8, equipment_name="SYRINGE INFUSION PUMP",
            rc_number="3/3-RC-HMSCL-494-H/Tend./2025-26/10686-10687",
            rate_inr_excl_gst="43000", rate_inr_numeric=43000.0,
            vendor="Falcon Biotech Pvt. Ltd.", valid_from="2026-09-22", valid_till="2028-09-20",
            valid_from_text="22 Sep 2026", valid_till_text="20 Sep 2028",
            tracked_categories=("INFUSION_PUMPS",), entry_key="k8",
        ),
        hmscl_catalogue.RateContractEntry(
            sr_no=43, equipment_name="AUTOMATED EXTERNAL DEFIBRILLATOR",
            rc_number="3/3-RC-HMSCL-406-H/Tend./2025-26/4247",
            rate_inr_excl_gst="86000", rate_inr_numeric=86000.0,
            vendor="Adiaarj Technologies Pvt. Ltd.", valid_from="2025-11-10", valid_till="2027-11-09",
            valid_from_text="10 Nov 2025", valid_till_text="09 Nov 2027",
            tracked_categories=("DEFIBRILLATORS",), entry_key="k43",
        ),
    )

    # Check structured fields and strict non-tender invariants on every serialized record
    for entry in entries:
        rec = entry.to_record()
        assert rec["is_open_tender"] is False
        assert rec["is_purchase_tender"] is False
        assert rec["procurement_type"] == "rate_contract"
        assert rec["deadline"] is None
        assert rec["deadline_verified"] is False
        assert rec["underlying_tender_ref"] is not None
        assert rec["validity_window"]["is_bid_deadline"] is False
        assert rec["validity_window"]["valid_from"] == entry.valid_from
        assert rec["validity_window"]["valid_till"] == entry.valid_till

    assert entries[0].validity_window["duration_days"] == 306   # coterminous addendum ending 2027-05-26
    assert entries[1].validity_window["duration_days"] == 729   # 2-year original RC
    assert entries[2].validity_window["duration_days"] == 730   # 2-year C-Arm RC

    # 7 tracked entries collapse cleanly into 5 distinct underlying HMSCL tenders
    grouped = hmscl_catalogue.group_by_underlying_tender(entries)
    assert set(grouped) == {"HMSCL-380-H", "HMSCL-440-H", "HMSCL-472-H", "HMSCL-494-H", "HMSCL-406-H"}
    assert len(grouped["HMSCL-380-H"]) == 2  # original + coterminous FY26-27 update
    assert {e.vendor for e in grouped["HMSCL-440-H"]} == {
        "Prognosys Medical Systems Private Limited",
        "Allengers Medical Systems Limited",
    }


# ==============================================================================
# 3. Regional Institutional Adapter Edge Cases & 9 Dedicated Scopes
# ==============================================================================

def test_regional_adapter_edge_cases_aims_mohali_aimss_and_rpgmc_tanda():
    # AIMS Mohali: multi-PDF row preserves primary + linked_notices; non-numeric SNo fails
    aims_page, = regional_institutions.AIMS_MOHALI_ADAPTER.plan()
    aims_html = """
    <table class="table table-bordered">
      <tr><th>SNo</th><th>Titles</th><th>Date</th><th>Documents</th></tr>
      <tr>
        <td>1</td>
        <td>Supply of Multipara Patient Monitors for ICU</td>
        <td>May 5, 2026</td>
        <td>
          <a href="/media/documents/monitor_nit.pdf">NIT</a>
          <a href="/media/documents/monitor_boq.pdf">BOQ</a>
        </td>
      </tr>
    </table>
    """
    aims_notices = regional_institutions.parse_aims_mohali(aims_html, aims_page)
    assert len(aims_notices) == 1
    assert aims_notices[0]["categories"] == ["PATIENT_MONITORS"]
    assert aims_notices[0]["listed_start_date"] == "2026-05-05"
    assert "listed_end_date" not in aims_notices[0]
    assert aims_notices[0]["url"] == "https://aimsmohali.punjab.gov.in/media/documents/monitor_nit.pdf"
    assert len(aims_notices[0]["linked_notices"]) == 1

    with pytest.raises(ValueError, match="unexpected layout"):
        regional_institutions.parse_aims_mohali(aims_html.replace("<td>1</td>", "<td>ABC</td>"), aims_page)

    # AIMSS Chamiana: /order/*.pdf allowed alongside /tender/*.pdf; external link isolated
    aimss_page, = regional_institutions.AIMSS_ADAPTER.plan()
    aimss_html = """
    <div class="tender-container">
      <div class="tender-card">
        <h2 class="tender-card-title">Supply of ICU Ventilator for Emergency Deptt.</h2>
        <p>Ref AIMSS/2026/12</p>
        <a href="order/vent_order.pdf">Order PDF</a>
        <a href="https://untrusted.example/other.pdf">External</a>
      </div>
    </div>
    """
    aimss_notices = regional_institutions.parse_aimss(aimss_html, aimss_page)
    assert len(aimss_notices) == 1
    assert aimss_notices[0]["categories"] == ["VENTILATORS"]
    assert aimss_notices[0]["url"] == "https://aimsschamiana.edu.in/order/vent_order.pdf"
    assert aimss_notices[0]["unreviewed_related_count"] == 1

    # RPGMC Tanda: hyphenated DD-MM-YYYY date + PDF preferred over DOCX when both listed
    rpgmc_page, = regional_institutions.RPGMC_TANDA_ADAPTER.plan()
    rpgmc_html = """
    <table>
      <tr><th>Date</th><th>Details</th></tr>
      <tr>
        <td>14-07-2026</td>
        <td>
          <a href="http://rpgmc.ac.in/wp-content/uploads/2026/07/pump_spec.docx">Spec</a>
          <a href="https://rpgmc.ac.in/wp-content/uploads/2026/07/pump_nit.pdf">Procurement of Syringe Infusion Pumps</a>
        </td>
      </tr>
    </table>
    """
    rpgmc_notices = regional_institutions.parse_rpgmc_tanda(rpgmc_html, rpgmc_page)
    assert len(rpgmc_notices) == 1
    assert rpgmc_notices[0]["listed_start_date"] == "2026-07-14"
    assert rpgmc_notices[0]["categories"] == ["INFUSION_PUMPS"]
    assert rpgmc_notices[0]["url"] == "https://rpgmc.ac.in/wp-content/uploads/2026/07/pump_nit.pdf"
    assert len(rpgmc_notices[0]["linked_notices"]) == 1


def test_nine_dedicated_scopes_watchlist_and_delivery_geography_reconciliation():
    # Scope A: PILBS Mohali
    pilbs = match_watchlist_buyer("Punjab Institute of Liver and Biliary Sciences, Mohali")
    assert pilbs is not None and pilbs["buyer_key"] == "pilbs-mohali" and pilbs["region_group"] == "punjab"

    # Scope B: BBMB Nangal
    bbmb = match_watchlist_buyer("Bhakra Beas Management Board, Nangal Township")
    assert bbmb is not None and bbmb["buyer_key"] == "bbmb-nangal"
    bbmb_geo = classify_delivery("140124,Bhakra Beas Management Board, Irrigation Wing, NANGAL TOWNSHIP")
    assert (bbmb_geo.status, bbmb_geo.region_key, bbmb_geo.district) == ("verified", "punjab", "Rupnagar")

    # Scope C: Northern Railway Firozpur (dedicated Phase 15 buyer scope + Ferozepur geography)
    nr = match_watchlist_buyer("Divisional Railway Hospital Northern Railway Ferozepur")
    assert nr is not None and nr["buyer_key"] == "northern-railway-firozpur"
    ferozepur_geo = classify_delivery("Divisional Railway Hospital, Ferozepur, Punjab")
    assert (ferozepur_geo.status, ferozepur_geo.region_key, ferozepur_geo.district) == ("verified", "punjab", "Ferozepur")

    # Scope D: Jalandhar Defence Medical Facilities (masked GeM consignee resolves to Punjab)
    jal_geo = classify_delivery("***********JALANDHAR CITY")
    assert (jal_geo.status, jal_geo.region_key, jal_geo.district) == ("verified", "punjab", "Jalandhar")

    # Scope E: Punjab District Hospitals / PHSC
    phsc = match_watchlist_buyer("Punjab Health Systems Corporation")
    assert phsc is not None and phsc["buyer_key"] == "phsc" and phsc["region_group"] == "punjab"

    # Scope F: Chandigarh Health Department
    chd_health = match_watchlist_buyer("Directorate of Health Services Chandigarh")
    assert chd_health is not None and chd_health["buyer_key"] == "chandigarh-health" and chd_health["region_group"] == "chandigarh"

    # Scope G: MAMC Agroha
    mamc = match_watchlist_buyer("Maharaja Agrasen Medical College, Agroha")
    assert mamc is not None and mamc["buyer_key"] == "mamc-agroha" and mamc["region_group"] == "haryana"
    agroha_geo = classify_delivery("Maharaja Agrasen Medical College, Agroha, Hisar, Haryana")
    assert (agroha_geo.status, agroha_geo.region_key, agroha_geo.district) == ("verified", "haryana", "Hisar")

    # Scope H: AIIMS Kichha
    kichha_match = match_watchlist_buyer("AIIMS Satellite Centre Kichha")
    assert kichha_match is not None and kichha_match["buyer_key"] == "aiims-rishikesh" and kichha_match["region_group"] == "uttarakhand"
    kichha_geo = classify_delivery("263148,AIIMS Kichha")
    assert (kichha_geo.status, kichha_geo.region_key, kichha_geo.district) == ("verified", "uttarakhand", "Udham Singh Nagar")

    # Scope I: HNB Base Hospital Srinagar Garhwal
    hnb_match = match_watchlist_buyer("HNB Base Hospital Srinagar Garhwal")
    assert hnb_match is not None and hnb_match["buyer_key"] == "gmc-srinagar-garhwal" and hnb_match["region_group"] == "uttarakhand"
    hnb_geo = classify_delivery("HNB Base Teaching Hospital, Srinagar Garhwal, Uttarakhand 246174")
    assert (hnb_geo.status, hnb_geo.region_key, hnb_geo.district) == ("verified", "uttarakhand", "Pauri Garhwal")
    assert matches_for("Procurement of Ventilator and Multipara Patient Monitor") == ["VENTILATORS", "PATIENT_MONITORS"]
