"""Evidence on the reviewed JKMSCL critical-care and equipment bid covers."""

from datetime import datetime
import re


ISSUER = "JAMMU AND KASHMIR MEDICAL SUPPLIES CORPORATION LTD."
CRITICAL = r"JKMSCL/Criticalcare/20[0-9]{2}-[0-9]{2}/New/[0-9]{2}"
MACHINERY = r"NIT/JKMSCL/M&E/20[0-9]{2}/\s*[0-9]{1,5}"
PURCHASES = (
    (r"Adult and Pediatric Ventilator", "VENTILATORS"),
    (r"Multichannel Monitor", "PATIENT_MONITORS"),
    (r"HL-7 Compatible Infusion Pumps", "INFUSION_PUMPS"),
)


def cover_evidence(first_page):
    value = " ".join(first_page.split())
    if ISSUER not in value:
        return {}, []
    critical = re.findall(rf"\bBID REFERENCE\s*:\s*({CRITICAL})(?![0-9])", value, re.I)
    machinery = re.findall(rf"\bREFERENCE NO\s*:\s*({MACHINERY})\s+DATED\s*:", value, re.I)
    if len(critical) + len(machinery) != 1:
        return {}, []
    fields = {"bid_reference": re.sub(r"\s+", "", (critical or machinery)[0]), "buyer": ISSUER}
    items = []
    if critical:
        closings = re.findall(r"LAST DATE AND TIME FOR SUBMISSION OF BIDS\s*:\s*(\d{2}\.\d{2}\.\d{4})"
                              r"\s+upto\s+(\d{1,2})\.(\d{2})\s+([AP])\.?M\.?", value, re.I)
        if len(closings) == 1:
            day, hour, minute, half_day = closings[0]
            stamp = clock(f"{day} {hour}:{minute} {half_day.upper()}M", "%d.%m.%Y %I:%M %p")
            if stamp:
                fields["submission_deadline"] = stamp
        for label, category in PURCHASES:
            lines = re.findall(rf"Supply and Installation of ({label})\s*\(([1-9][0-9]{{0,6}})\s+(?:Nos|Numbers)\)", value, re.I)
            if len(lines) == 1:
                description, total = lines[0]
                items.append({"description": description, "category": category, "location": "Page 1", "quantity": int(total), "unit": "Number"})
    else:
        closings = re.findall(r"LAST DATE OF SUBMISSION OF ONLINE BIDS\s*:\s*(\d{2}-\d{2}-\d{4})\s+upto\s+(\d{4})\s+hrs", value, re.I)
        if len(closings) == 1:
            stamp = clock(" ".join(closings[0]), "%d-%m-%Y %H%M")
            if stamp:
                fields["submission_deadline"] = stamp
        heading = re.search(r"E-BID FOR THE PROCUREMENT OF .{0,130}\bDEFIBRILLATOR AND INVASIVE PATIENT MONITOR\b", value, re.I)
        if heading:
            items.extend({"description": name, "category": category, "location": "Page 1", "quantity": None}
                         for name, category in (("Defibrillator", "DEFIBRILLATORS"), ("Invasive patient monitor", "PATIENT_MONITORS")))
    return {k: {"value": v, "location": "Page 1"} for k, v in fields.items()}, items


def clock(value, format_string):
    try:
        return datetime.strptime(value, format_string).strftime("%d-%m-%Y %H:%M:%S")
    except ValueError:
        return None
