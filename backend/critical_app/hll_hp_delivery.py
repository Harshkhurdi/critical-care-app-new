"""Exact HLL purchase-line and consignee evidence crosschecked against the issued BOQ."""

from copy import deepcopy
from dataclasses import asdict

from critical_app.delivery_geography import classify_delivery


HLL_HP_REFERENCE = "GEM/2026/B/8315522"
HLL_HP_ORIGINAL_URL = "https://bidplus.gem.gov.in/showbidDocument/10213965"
HLL_HP_ISSUER_MIRROR = (
    "https://www.lifecarehll.com/file/download/reference/637489250d6a28176d466c0aa567e65bhYWCeXk"
)
HLL_HP_ORIGINAL = "c95576ac64e0501bf7ef513a9b8242d9f34ed19f887e7a1baf20e86bd30430b9"
HLL_HP_ATC_URL = (
    "https://fulfilment.gem.gov.in/contract/slafds?fileDownloadPath=SLA_UPLOAD_PATH/2026/Nov/"
    "GEM_2026_B_8315522/CLM0010/ATC97_dfe2d5c8-960a-4b0c-8efa1795605482761_sourcing3.pdf"
)
HLL_HP_ATC = "76ec6932eccc5be9018d5ac07cf63bf4eb4bd2048d1cf114e20a7183b0a7015a"
HLL_HP_BOQ_URL = (
    "https://mkp.gem.gov.in/uploaded_documents/51/16/877/OrderItem/BoqLineItemsDocument/2026/11/25/"
    "boq_item_sample_file_2026-11-25-16-40-50_ad5282ebb7a9bb8b38d3c3b8fdaa902a.csv"
)
HLL_HP_BOQ = "d44f38631720ffd6f28e52bf65f8506bea078b957f228cd2d6d4cce3ee7e51b8"
HLL_HP_SPECIFICATIONS = {HLL_HP_ATC_URL: HLL_HP_ATC, HLL_HP_BOQ_URL: HLL_HP_BOQ}
HLL_HP_PURCHASE_LOCATION = "Page 22 · Section E"
HLL_HP_DELIVERY_LOCATION = "Page 64 · Section P"
HLL_HP_PORTAL_CONSIGNEE = "695012,HLL LIFECARE LTD, HLL BHAVAN, POOJAPURA, THIRUVANANTHAPURAM"
HLL_HP_PORTAL_CONSIGNEE_LOCATION = "Pages 8–14 · GeM consignee rows"

SITES = ("KNH Shimla", "CH Sunder Nagar", "RH Una", "CH Nurpur")
# ATC pages 22 and 64 use the same numbered rows as the CSV. Each quantity is
# the documented BOQ total, followed by the four allocations in ATC column order.
PURCHASE_LINES = (
    (1, "Infusion Pump", "INFUSION_PUMPS", 25, (10, 10, 0, 5)),
    (2, "Defibrillator", "DEFIBRILLATORS", 10, (3, 3, 1, 3)),
    (4, "Patient Monitor With Neonal Probe", "PATIENT_MONITORS", 21, (3, 6, 0, 12)),
    (5, "Patient Monitor With NIBP, EtCO2", "PATIENT_MONITORS", 12, (6, 4, 0, 2)),
    (6, "Multipara Bedside Monitors (invasive)", "PATIENT_MONITORS", 17, (3, 5, 5, 4)),
    (8, "Multipara Bedside Monitors (non-invasive)", "PATIENT_MONITORS", 35, (10, 5, 0, 20)),
    (9, "Patient Monitor", "PATIENT_MONITORS", 9, (0, 4, 0, 5)),
    (10, "High End Patient Monitor", "PATIENT_MONITORS", 5, (0, 2, 1, 2)),
    (11, "Syringe Pump", "INFUSION_PUMPS", 30, (0, 20, 0, 10)),
)


def hll_hp_purchase(findings, *, reference, original_digest, specifications):
    """Apply the reviewed allocations only to the exact original and both linked sources."""
    fields = findings.get("fields", {})
    if (
        reference != HLL_HP_REFERENCE or original_digest != HLL_HP_ORIGINAL
        or fields.get("bid_reference", {}).get("value") != HLL_HP_REFERENCE
        or specifications != HLL_HP_SPECIFICATIONS
    ):
        return None

    result = deepcopy(findings)
    result["package_base"] = deepcopy(findings.get("package_base", {
        "items": findings.get("items", []), "destinations": findings.get("destinations", []),
    }))
    result["matched_hll_delivery_schedule"] = dict(specifications)
    result["matched_purchase_specifications"] = dict(specifications)
    result["fields"]["gem_administrative_consignee"] = {
        "value": HLL_HP_PORTAL_CONSIGNEE, "location": HLL_HP_PORTAL_CONSIGNEE_LOCATION,
    }
    items, destinations = [], []
    evidence = {"evidence_url": HLL_HP_ATC_URL, "evidence_digest": HLL_HP_ATC}
    for row, description, category, total, allocations in PURCHASE_LINES:
        item_location = f"{HLL_HP_PURCHASE_LOCATION} · row {row}"
        items.append({"description": description, "category": category, "quantity": total, "unit": "pieces",
                      "location": item_location, **evidence})
        for site, quantity in zip(SITES, allocations, strict=True):
            if not quantity:
                continue
            # The project’s state is explicit on the same buyer-issued ATC.
            address = f"{site}, Himachal Pradesh"
            geography = classify_delivery(address)
            destinations.append({
                "address": address, "consignee_name": site, "location": f"{HLL_HP_DELIVERY_LOCATION} · row {row}",
                "geography": asdict(geography), "district": geography.district, "state": geography.state,
                "quantity": quantity, "delivery_days": 45, "row": row,
                "item_description": description, "item_location": item_location, "item_declared_quantity": total,
                "excerpt": f"{description} | {site}: {quantity} | Total Qty: {total}", **evidence,
            })
    result["items"] = items
    result["destinations"] = destinations
    return result


def extract_hll_consignee_schedule(blob, *, atc_url, atc_digest):
    """Generalized HLL/centralized Section-P multi-hospital consignee matrix parser.

    Extracts per-hospital quantities from Section P / Consignee Address PDF tables without
    hardcoding tender IDs or digests, summing only qualifying target-region site quantities
    for each tracked equipment line so national totals are never inflated as regional.
    """
    import re
    import pymupdf
    from critical_app.document_extract import PDF_EXTRACTION_LOCK, item_suggestion

    if not blob:
        return None
    with PDF_EXTRACTION_LOCK, pymupdf.open(stream=blob, filetype="pdf") as pdf:
        project_state = None
        for page_index in range(min(6, len(pdf))):
            head = pdf[page_index].get_text()
            m_state = re.search(
                r"(?:Location of Delivery|various hospitals of|hospitals in)\s*[:\-]?\s*"
                r"(Himachal Pradesh|Punjab|Haryana|Jammu\s*(?:and|&)\s*Kashmir|Chandigarh|Uttarakhand)",
                head,
                re.I,
            )
            if m_state:
                project_state = m_state.group(1)
                break

        items, destinations = [], []
        schedule_pages = []
        for page_num, page in enumerate(pdf, 1):
            text = page.get_text()
            if not re.search(r"SECTION\s*[-–]?\s*P\b", text, re.I) or not re.search(r"CONSIGNEE", text, re.I):
                continue
            tables = page.find_tables().tables if hasattr(page, "find_tables") else []
            for table in tables:
                rows = table.extract()
                if not rows or len(rows) < 2:
                    continue
                header = [" ".join((cell or "").split()) for cell in rows[0]]
                desc_col = next((i for i, h in enumerate(header) if re.search(r"description|item|equipment|goods", h, re.I)), None)
                if desc_col is None:
                    continue
                total_col = next((i for i, h in enumerate(header) if re.fullmatch(r"total(?:\s+qty\.?)?", h, re.I)), len(header))
                site_cols = [
                    (i, header[i])
                    for i in range(desc_col + 1, total_col)
                    if header[i] and not re.fullmatch(r"s\.?\s*no\.?|unit|uom", header[i], re.I)
                ]
                if not site_cols:
                    continue
                site_geos = {}
                for col_idx, site_name in site_cols:
                    geo = classify_delivery(site_name)
                    if geo.status == "unverified" and project_state:
                        geo = classify_delivery(f"{site_name}, {project_state}")
                    site_geos[col_idx] = (site_name, geo)

                page_loc = f"Page {page_num} · Section P"
                evidence = {"evidence_url": atc_url, "evidence_digest": atc_digest}
                for row_cells in rows[1:]:
                    cleaned = [" ".join((c or "").split()) for c in row_cells]
                    if desc_col >= len(cleaned) or not cleaned[desc_col]:
                        continue
                    description = cleaned[desc_col]
                    suggestion = item_suggestion(description, page_loc)
                    if not suggestion:
                        continue
                    row_num_txt = cleaned[0] if desc_col > 0 and cleaned[0].isdigit() else None
                    row_num = int(row_num_txt) if row_num_txt else len(items) + 1
                    declared_total = None
                    if total_col < len(cleaned) and cleaned[total_col].isdigit():
                        declared_total = int(cleaned[total_col])
                    target_qty = 0
                    row_dests = []
                    for col_idx, (site_name, geo) in site_geos.items():
                        if col_idx >= len(cleaned) or not cleaned[col_idx].isdigit():
                            continue
                        qty = int(cleaned[col_idx])
                        if qty <= 0:
                            continue
                        if geo.status == "verified":
                            target_qty += qty
                        address = f"{site_name}, {geo.state}" if geo.state and geo.state.casefold() not in site_name.casefold() else site_name
                        row_dests.append({
                            "address": address,
                            "consignee_name": site_name,
                            "location": f"{page_loc} · row {row_num}",
                            "geography": asdict(geo),
                            "district": geo.district,
                            "state": geo.state,
                            "quantity": qty,
                            "delivery_days": 45,
                            "row": row_num,
                            "item_description": suggestion["description"],
                            "item_location": f"{page_loc} · row {row_num}",
                            "item_declared_quantity": declared_total or qty,
                            "excerpt": f"{description} | {site_name}: {qty} | Total Qty: {declared_total or qty}",
                            **evidence,
                        })
                    if row_dests:
                        # Only record target-region sum when mixed national+regional; full declared total if all sites verified
                        all_verified = all(d["geography"]["status"] == "verified" for d in row_dests)
                        effective_qty = (declared_total if all_verified and declared_total else target_qty) or None
                        items.append({
                            **suggestion,
                            "quantity": effective_qty,
                            "unit": "pieces",
                            "location": f"{page_loc} · row {row_num}",
                            **evidence,
                        })
                        destinations.extend(row_dests)
                        if page_num not in schedule_pages:
                            schedule_pages.append(page_num)
    if not items or not any(d["geography"]["status"] == "verified" for d in destinations):
        return None
    return {
        "atc_url": atc_url,
        "atc_digest": atc_digest,
        "pages": schedule_pages,
        "items": items,
        "destinations": destinations,
    }


def apply_generalized_hll_schedule(findings, schedule):
    """Apply a generalized Section-P hospital schedule onto primary GeM bid findings."""
    if not schedule or not schedule.get("items") or not schedule.get("destinations"):
        return None
    result = deepcopy(findings)
    result["package_base"] = deepcopy(findings.get("package_base", {
        "items": findings.get("items", []), "destinations": findings.get("destinations", []),
    }))
    result["matched_hll_delivery_schedule"] = {schedule["atc_url"]: schedule["atc_digest"]}
    orig_consignee = findings.get("fields", {}).get("consignee")
    if orig_consignee and "gem_administrative_consignee" not in result.get("fields", {}):
        result.setdefault("fields", {})["gem_administrative_consignee"] = dict(orig_consignee)
    result["items"] = deepcopy(schedule["items"])
    result["destinations"] = deepcopy(schedule["destinations"])
    return result
