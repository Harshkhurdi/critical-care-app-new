"""Bounded local extraction. Equipment suggestions come from purchase-item fields."""

import csv
from dataclasses import asdict, dataclass
from hashlib import sha256
import io
import os
from pathlib import PurePosixPath
import re
import stat
import subprocess
from threading import Lock
from html.parser import HTMLParser
from itertools import islice
from zipfile import BadZipFile, ZipFile

from defusedxml.ElementTree import fromstring as parse_xml_safely
import openpyxl
import pymupdf
import xlrd
from xlrd import compdoc

from critical_app.amendment_documents import pdf_amendment, pdf_buyer_finalization
from critical_app.delivery_geography import classify_delivery
from critical_app.jkmscl_covers import cover_evidence
from critical_app.processing_metrics import measure
from critical_app.reverse_auction import extract_reverse_auction

MAX_DOCUMENT_BYTES = 16 * 1024 * 1024
DOCUMENT_TYPES = {"pdf", "html", "htm", "csv", "xlsx", "xls", "zip", "doc", "docx"}
PARSER_VERSION = "official-layout-18"
OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
OLE2_MACRO_STORAGES = {"macros", "vba", "_vba_project", "_vba_project_cur", "vba_project", "project", "projectwm"}
ZIP_MAGIC = b"PK\x03\x04"
ZIP_EMPTY_MAGIC = b"PK\x05\x06"
ZIP_MAX_MEMBERS = 64
ZIP_MAX_UNCOMPRESSED_BYTES = 48 * 1024 * 1024
ZIP_MAX_MEMBER_BYTES = MAX_DOCUMENT_BYTES
ZIP_MAX_COMPRESSION_RATIO = 100
ZIP_SUPPORTED_INNER_TYPES = {"pdf", "html", "htm", "csv", "xlsx", "xls", "docx", "doc"}
ZIP_BLOCKED_EXTENSIONS = {
    "docm", "xlsm", "pptm", "dotm", "xltm", "potm", "ppam", "xlam", "vba", "vbs", "vbe",
    "js", "jse", "wsf", "wsh", "ps1", "psm1", "bat", "cmd", "sh", "bash", "zsh",
    "exe", "dll", "com", "scr", "msi", "msp", "jar", "app", "dmg", "pkg", "py", "rb", "pl", "hta",
}
ZIP_NESTED_ARCHIVE_EXTENSIONS = {"zip", "tar", "gz", "tgz", "bz2", "xz", "7z", "rar"}
DOCX_WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DOCX_XML_LIMIT = 4 * 1024 * 1024
TEXTUTIL_PATH = "/usr/bin/textutil"
TEXTUTIL_TIMEOUT_SECONDS = 20
MAX_TEXT = 250_000
MAX_ROWS = 2_000
MAX_WORKSHEETS = 12
MAX_COLUMNS = 24
MAX_SHEET_ITEMS = 100
MAX_PAGES = 120
PDF_EXTRACTION_LOCK = Lock()
CATEGORIES = {
    "VENTILATORS": (
        r"(?:(?:icu|critical care|life support|neonatal(?: transport)?|portable|transport|adult|paediatric|pediatric|high[ -]end|emergency|non[ -]?invasive|niv|invasive|mechanical|microprocessor(?: controlled)?|adult (?:and|&) p(?:a)?ediatric) ){0,2}ventilators?"
        r"(?: (?:machines?|units?))?"
        r"(?: for (?:icu|nicu|picu|hdu|ccu|critical care|intensive care(?: unit)?|emergency|transport|neonatal|adult|paediatric|pediatric|adult (?:and|&) p(?:a)?ediatric))?"
        r"(?:\s*\(\s*(?:icu|neonatal|transport|portable|adult|paediatric|pediatric|adult/p(?:a)?ediatric|invasive|non[ -]?invasive|niv|hfov|high[ -]end)\s*\))?"
        r"(?: with (?:nippv|humidifier|(?:integrated |inbuilt |built[ -]?in )?(?:air )?compressor|nebuli[sz]er|(?:(?:lcd|led|tft|color|colour|digital|touch ?screen) )?display|automatic closed loop weaning with proportional assist ventilation pav))?"
        r"|(?:neonatal |paediatric |pediatric )?high frequency oscillatory(?: neonatal| paediatric| pediatric)? ventilators?(?: \(hfov\))?(?: (?:machines?|units?))?"
        r"|hfov(?: neonatal)? ventilators?(?: (?:machines?|units?))?"
        r"|(?:icu|critical care|neonatal(?: transport)?|portable|transport|adult|paediatric|pediatric|high[ -]end|emergency|non[ -]?invasive|invasive|mechanical) ventilator systems?"
    ),
    "DEFIBRILLATORS": (
        r"(?:aed )?(?:semi[- ]?)?(?:automated|automatic) external defibrillators?(?: \(aeds?\))?(?: (?:machines?|units?))?"
        r"(?: with (?:(?:a |integrated |inbuilt |built[ -]?in )?(?:(?:ecg|cardiac|patient) )?monitors?"
        r"|(?:(?:lcd|led|tft|color|colour|digital|touch ?screen|ecg) )?display"
        r"|(?:tc |transcutaneous )?pacing(?: mode)?|cpr monitoring and tc pacing|cpr feedback"
        r"|(?:ecg|spo2|nibp|etco2|recorder|printer|external paddles|paddles|aed mode|cpr feedback)(?:(?:,| and| &) (?:ecg|spo2|nibp|etco2|recorder|printer|external paddles|paddles|aed mode|cpr feedback|(?:tc |transcutaneous )?pacing(?: mode)?|(?:(?:lcd|led|tft|color|colour|digital|touch ?screen|ecg) )?display))*))?"
        r"|aeds?(?: (?:machines?|units?))?(?: with (?:(?:lcd|led|tft|color|colour|digital|touch ?screen|ecg) )?display)?"
        r"|(?:(?:cardiac|bi[- ]?phasic|manual|external|automated|automatic|portable|emergency) ){0,2}defibrillators?(?:[ -]cum[ -](?:cardiac |ecg )?monitors?)?(?: (?:machines?|units?))?"
        r"(?: with (?:(?:a |integrated |inbuilt |built[ -]?in )?(?:(?:ecg|cardiac|patient) )?monitors?"
        r"|(?:(?:lcd|led|tft|color|colour|digital|touch ?screen|ecg) )?display"
        r"|(?:tc |transcutaneous )?pacing(?: mode)?|cpr monitoring and tc pacing|cpr feedback"
        r"|(?:(?:external |internal )?paddles|ecg|spo2|nibp|etco2|recorder|printer|aed mode|cpr feedback|(?:(?:ecg|cardiac|patient) )?monitors?|(?:tc |transcutaneous )?pacing(?: mode)?|(?:(?:lcd|led|tft|color|colour|digital|touch ?screen|ecg) )?display)"
        r"(?:(?:,| and| &) (?:(?:external |internal )?paddles|ecg|spo2|nibp|etco2|recorder|printer|aed mode|cpr feedback|(?:(?:ecg|cardiac|patient) )?monitors?|(?:tc |transcutaneous )?pacing(?: mode)?|(?:(?:lcd|led|tft|color|colour|digital|touch ?screen|ecg) )?display))*))?"
        r"|cardiac monitors? with (?:bi[- ]?phasic )?defibrillators?|cardiac monitoring with bi[- ]?phasic defibrillators?"
        r"|philips heart ?start hs1 aed|defibrilator"
    ),
    "PATIENT_MONITORS": (
        r"(?:(?:(?:high|low)[ -]end|advanced|neonatal|modular|portable|transport|critical care) ){0,2}"
        r"(?:multi[ -]?(?:parameter|para|channel) (?:patient |bedside |vital signs? )?"
        r"|(?:3|5|6|7|8)[ -]?(?:para|parameter) (?:patient |bedside |vital signs? )?"
        r"|(?:transport|invasive|non[ -]?invasive|bedside|icu|critical care|vital signs?) (?:patient )?"
        r"|(?:patient|bedside|icu) )monitors?"
        r"(?:\s*-\s*(?:high|low)[ -]end)?"
        r"(?:\s*\(\s*(?:invasive|non[ -]?invasive|(?:high|low)[ -]end|modular|(?:3|5|6|7|8)[ -]?(?:para|parameter))\s*\))?"
        r"(?: with (?:central monitoring (?:station|system)"
        r"|(?:invasive|non[ -]?invasive) (?:blood pressure|monitoring)"
        r"|continuous cardiac output(?: monitoring)?"
        r"|stand"
        r"|(?:nibp|ibp|dual ibp|ecg|spo2|etco2|capnography|temp(?:erature)?|neonal probe|neonatal probe|printer|recorder|stand|touch ?screen|(?:(?:lcd|led|tft|color|colour) )?display)"
        r"(?:(?:,| and| &) (?:nibp|ibp|dual ibp|ecg|spo2|etco2|capnography|temp(?:erature)?|neonal probe|neonatal probe|printer|recorder|stand|touch ?screen|(?:(?:lcd|led|tft|color|colour) )?display))*))?"
        r"|dr diaz multi parameters pm12 12 point 1 inch patient monitor"
        r"|multipara monitor(?: with stand)?|mulitpara monitor with stand|multipara patient monitor le1"
    ),
    "C_ARM": (
        r"(?:(?:mobile|digital|compact|surgical|high[ -]frequency|mini|orthop(?:a)?edic|full[ -]size|vascular|cardiac|3d) ){0,2}c[ -]?arms?"
        r"(?:(?: (?:imaging|x[ -]?ray|surgical x[ -]?ray|fluoroscopy|fluoroscope x\s*-?\s*ray))?(?: (?:machines?|systems?|units?))?| image intensifier (?:machines?|systems?|units?))"
        r"(?: with (?:(?:9|12)[- ]?inch )?(?:flat panel detectors?|image intensifiers?|dual monitors?)(?: (?:and|&) (?:flat panel detectors?|image intensifiers?|dual monitors?))?)?"
    ),
    "INFUSION_PUMPS": (
        r"(?:(?:(?:single|dual|double|multi)[ -]?channel|pca|tci|target controlled|programmable|smart|ambulatory|portable|icu|neonatal|large volume|peristaltic) ){0,2}"
        r"(?:(?:syringe|volumetric|syringe infusion|volumetric infusion|iv infusion|syringe and volumetric infusion|infusion) pumps?"
        r"|syringe(?: infusion)? drivers?|infusion pump workstations?|infusion workstations?)"
        r"(?: (?:machines?|units?|systems?))?"
        r"(?: with (?:(?:integrated |inbuilt |built[ -]?in )?(?:(?:iv |blood(?: and)? )?fluid warmers?|drop sensors?|drug librar(?:y|ies)|(?:(?:lcd|led|tft|color|colour|digital|touch ?screen) )?display|docking stations?|iv stands?|pole clamps?|wifi|wi-fi)"
        r"(?:(?:,| and| &) (?:(?:iv |blood(?: and)? )?fluid warmers?|drop sensors?|drug librar(?:y|ies)|(?:(?:lcd|led|tft|color|colour|digital|touch ?screen) )?display|docking stations?|iv stands?|pole clamps?|wifi|wi-fi))*))?"
    ),
}
QUALIFIERS = re.compile(
    r"\b(compatible|maintenance|amc|cmc|disposable|industrial|circuits?|spares?|resuscitators?|"
    r"testers?|calibrators?|simulators?|rental|repair|consumables?|replacement|batter(?:y|ies)|cables?|"
    r"implantable|cardioverter|trainers?|training|manikins?|mannequins?)\b", re.I,
)
PACKAGE_EXCLUDED = re.compile(
    r"\b(diphl|kitchen|laundry|civil works?|electrical works?|plumbing|hvac|furniture|mattress|beds?|"
    r"trolleys?|reagents?|chemicals?|consumables?|spare parts?|spares?|amc|cmc|annual maintenance|"
    r"repair|servicing|ot lights?|ot tables?|operating tables?|ot instruments?|surgical instruments?|"
    r"nephrology|dialysis|mgps|medical gas pipeline)\b",
    re.I,
)
PACKAGE_CONTEXT = re.compile(
    r"\b(equipments?|package|turn[- ]?key|setting up|establishment|commissioning|various medical|"
    r"critical care block|modular ot|hospital equipment|medical equipment)\b",
    re.I,
)
PACKAGE_PATTERNS = (
    ("icu_package", re.compile(r"\b(?:icu|intensive care(?: unit)?|critical care(?: block| unit)?|ccb|ccu|hdu)\b", re.I)),
    ("nicu_picu_package", re.compile(r"\b(?:nicu|picu|sncu|neonatal (?:icu|intensive care)|p(?:a)?ediatric (?:icu|intensive care))\b", re.I)),
    ("ot_package", re.compile(r"\b(?:modular ot|operating theat(?:re|er)|operation theat(?:re|er)|\bot\b)\b", re.I)),
    ("emergency_trauma_package", re.compile(r"\b(?:emergency(?: department| ward| care)?|trauma(?: care)?(?: centre| center)?|casualty|accident (?:and|&) emergency)\b", re.I)),
)
TURNKEY_SIGNAL = re.compile(r"\bturn[- ]?key\b", re.I)
ITEM_FIELD = re.compile(
    r"^(?:[^\x00-\x7f][^/]{0,100}/\s*)?(?:item category|description of (?:goods|item)|item description)"
    r"(?:\s*[:：]\s*(.*)|\s*\t+(.+)|\s*)$",
    re.I,
)
GEM_PURCHASE_LABEL = re.compile(r"Item Category", re.I)
GEM_REFERENCE = re.compile(r"\bGEM/\d{4}/[BR]/\d{1,18}\b")
GEM_ITEM_SEPARATOR = re.compile(r"\s+,\s+")
GEM_HEADING_QUANTITY = re.compile(r"\s*\(\s*([1-9]\d{0,7})\s+(?:pieces?|sets?|numbers?)\s*\)\s*$", re.I)
BOQ_HEADERS = {"item description", "description of item", "description of goods", "item category", "item name", "product name"}


def equipment_category(description):
    # Parenthetical versions and attached standard accessories qualify only the main item.
    description = re.sub(r"\s*\(\s*[vq]\d+\s*\)", "", description.casefold())
    description = re.sub(r"[‐‑–—]", "-", description)
    description = re.split(r"\s+with\s+(?:standard |all )?accessories\b", description, maxsplit=1)[0]
    description = " ".join(description.split()).strip(" .:;")
    description = re.sub(r"^0*[1-9]\d{0,4}\s*[x×]\s+", "", description)
    description = re.sub(r" as per the attached specifications?$", "", description)
    if QUALIFIERS.search(description):
        return None
    for category, pattern in CATEGORIES.items():
        if re.fullmatch(pattern, description):
            return category
    return None


def infusion_pump_subtype(description):
    """Distinguish syringe vs volumetric vs combined vs generic infusion pumps for qualifying items only."""
    if equipment_category(description) != "INFUSION_PUMPS":
        return None
    normalized = re.sub(r"[‐‑–—]", "-", description.casefold())
    has_syringe = bool(re.search(r"\bsyringe\b", normalized))
    has_volumetric = bool(re.search(r"\b(?:volumetric|large volume|peristaltic)\b", normalized))
    if has_syringe and has_volumetric:
        return "combined"
    if has_syringe:
        return "syringe"
    if has_volumetric:
        return "volumetric"
    return "generic"


def detect_equipment_package(value):
    """Detect non-confirming critical-care/OT/NICU/PICU/Emergency/Turnkey package signals requiring BOQ verification."""
    text = " ".join((value or "").split())
    if not text or len(text) > 500 or PACKAGE_EXCLUDED.search(text) or not PACKAGE_CONTEXT.search(text):
        return []
    matched = [key for key, pattern in PACKAGE_PATTERNS if pattern.search(text)]
    if TURNKEY_SIGNAL.search(text) and (matched or re.search(r"\b(?:medical|hospital) equipments?\b", text, re.I)):
        matched.append("turnkey_critical_care")
    return matched


class VisibleHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template"}:
            self.hidden += 1
        elif tag in {"tr", "p", "br", "div", "li", "h1", "h2"}:
            self.parts.append("\n")
        elif tag in {"td", "th"}:
            self.parts.append("\t")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "template"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _pdf_sections_window(blob, allow_ocr=True, *, start_page=1, max_pages=MAX_PAGES, max_text=MAX_TEXT):
    if not blob.startswith(b"%PDF-"):
        raise ValueError("The file header does not match PDF.")
    if start_page < 1 or max_pages < 1 or max_text < 1:
        raise ValueError("PDF extraction bounds must be positive integers.")
    notes = []
    sections = []
    layout_fields = {}
    destinations = []
    gem_items = {}
    gem_bid = False
    gem_delivery_context = GeMDeliveryContext()
    runtime_tessdata = os.path.join(
        os.environ.get("CRITICALCARE_RUNTIME_DIR")
        or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), ".runtime"),
        "tessdata",
    )
    tessdata = os.environ.get("TESSDATA_PREFIX") or next(
        (path for path in (runtime_tessdata, "/opt/homebrew/share/tessdata", "/usr/local/share/tessdata")
         if os.path.isfile(os.path.join(path, "eng.traineddata"))), None,
    )
    text_limit_reached = False
    page_limit_reached = False
    single_page_truncated = False
    characters_extracted = 0
    end_page = start_page - 1
    with PDF_EXTRACTION_LOCK, pymupdf.open(stream=blob, filetype="pdf") as pdf:
        if pdf.needs_pass:
            raise ValueError("The PDF is encrypted.")
        total_pages = len(pdf)
        remaining = max_text
        zero_based_start = start_page - 1
        window_end = min(total_pages, zero_based_start + max_pages)
        for index in range(start_page, window_end + 1):
            page = pdf[index - 1]
            text_page = page.get_textpage()
            text = page.get_text(textpage=text_page)
            used_ocr = False
            if len(text.strip()) < 20:
                if not allow_ocr and tessdata and index <= 4:
                    notes.append(f"OCR was paused for low disk space on page {index}.")
                if allow_ocr and tessdata and index <= 4 and max(page.rect.width, page.rect.height) <= 2000:
                    try:
                        with measure("ocr"):
                            text_page = page.get_textpage_ocr(tessdata=tessdata, language="eng", dpi=144, full=True)
                            text = page.get_text(textpage=text_page)
                        used_ocr = True
                    except RuntimeError:
                        notes.append(f"OCR failed on page {index}.")
                if len(text.strip()) < 20:
                    notes.append(f"Page {index} has very little extractable text.")
            # Stop cleanly on a page boundary when another page would overflow the text budget,
            # so incremental continuation resumes at this page without losing its table geometry.
            if index > start_page and len(text) > remaining:
                text_limit_reached = True
                notes.append(f"Text review was capped at {max_text:,} characters.")
                break
            location = f"Page {index}"
            page_chunk = text[:remaining]
            if len(text) > remaining:
                single_page_truncated = True
                text_limit_reached = True
            sections.append((location, page_chunk))
            end_page = index
            characters_extracted += len(page_chunk)
            if index == 1:
                gem_bid = bool(GEM_REFERENCE.search(text) and re.search(r"\bBid Number\b", text, re.I))
            gem_cover = gem_bid and index <= 2 and not gem_items and GEM_PURCHASE_LABEL.search(text)
            page_destinations, layout_lines = [], []
            if len(text) <= remaining and (gem_cover or LAYOUT_SIGNAL.search(text) or
                    (gem_items and "Technical Specifications" in text) or
                    ("address" in text.casefold() and "quantity" in text.casefold() and "consignee" in text.casefold())):
                try:
                    page_fields, page_destinations, layout_lines = pdf_layout(
                        page, text_page, location, used_ocr, gem_cover=gem_cover,
                        site_details=bool(SITE_DETAILS_SIGNAL.search(text)),
                    )
                    layout_fields[location] = page_fields
                    if gem_cover:
                        for field, _, value in page_fields:
                            if field == "gem_purchase_items":
                                gem_items.update((gem_item_name(item), item) for item in GEM_ITEM_SEPARATOR.split(value))
                except (RuntimeError, ValueError) as exc:
                    notes.append(f"Table geometry could not be read on {location.lower()} ({type(exc).__name__}).")
            if len(text) <= remaining and len(gem_items) > 1 and index > 1:
                bind_gem_delivery_items(
                    layout_lines or pdf_text_lines(page, text_page), page_destinations, gem_items,
                    index, page.rect.height, gem_delivery_context,
                )
            destinations.extend(page_destinations)
            remaining -= len(page_chunk)
            if remaining == 0:
                text_limit_reached = True
                notes.append(f"Text review was capped at {max_text:,} characters.")
                break
        if end_page < total_pages and not text_limit_reached:
            page_limit_reached = True
            notes.append(f"Review was capped at {max_pages} pages.")
    omitted_pages = max(0, total_pages - max(end_page, 0))
    resumable = omitted_pages > 0
    coverage = {
        "parser_version": PARSER_VERSION,
        "kind": "pdf",
        "total_pages": total_pages,
        "start_page": start_page,
        "end_page": max(end_page, 0),
        "pages_inspected": max(0, end_page - start_page + 1),
        "omitted_pages": omitted_pages,
        "characters_extracted": characters_extracted,
        "complete": (not resumable) and (not single_page_truncated) and (not text_limit_reached),
        "resumable": resumable,
        "made_progress": end_page >= start_page,
        "limits": {"max_pages": max_pages, "max_text": max_text},
        "limits_reached": {
            "pages": page_limit_reached,
            "text": text_limit_reached,
            "single_page_truncated": single_page_truncated,
        },
        "next_cursor": {"page": end_page + 1} if resumable else None,
    }
    return sections, notes, layout_fields, destinations, coverage


def pdf_sections(blob, allow_ocr=True):
    sections, notes, layout_fields, destinations, _ = _pdf_sections_window(blob, allow_ocr)
    return sections, notes, layout_fields, destinations


def _validate_ooxml_entries(entries, *, max_entries, container_label):
    names = [entry.filename for entry in entries]
    if len(names) > max_entries or len({name.casefold() for name in names}) != len(names) or any(
        stat.S_ISLNK((entry.external_attr >> 16) & 0o170000)
        or "\x00" in entry.filename
        or "\\" in entry.filename
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in entry.filename)
        or PurePosixPath(entry.filename).is_absolute()
        or ".." in PurePosixPath(entry.filename).parts
        or (PurePosixPath(entry.filename).parts and ":" in PurePosixPath(entry.filename).parts[0])
        for entry in entries
    ):
        raise ValueError(f"The {container_label} archive has an unexpected layout.")
    if any(
        name.rstrip(" .").casefold().endswith(("vbaproject.bin", "vbadata.xml"))
        or any(
            part.rstrip(" .").casefold() in {"macros", "vba", "_vba_project", "_vba_project_cur", "vba_project"}
            for part in PurePosixPath(name).parts
        )
        for name in names
    ):
        raise ValueError(f"The {container_label} document contains a macro project.")


def _iter_workbook_sheets(blob, kind, max_columns=MAX_COLUMNS):
    if kind == "csv":
        yield 1, "CSV", None, csv.reader(io.StringIO(blob.decode("utf-8-sig")))
    elif kind == "xlsx":
        with ZipFile(io.BytesIO(blob)) as archive:
            members = archive.infolist()
            _validate_ooxml_entries(members, max_entries=300, container_label="Workbook")
            total_size = sum(member.file_size for member in members)
            total_compressed = sum(max(0, member.compress_size) for member in members)
            if total_size > 40 * 1024 * 1024:
                raise ValueError("Expanded workbook exceeds the local processing budget.")
            if (total_size >= 1024 * 1024 and (total_compressed <= 0 or (total_size / total_compressed) > ZIP_MAX_COMPRESSION_RATIO)) or any(
                member.file_size >= 1024 * 1024 and (member.compress_size <= 0 or (member.file_size / member.compress_size) > ZIP_MAX_COMPRESSION_RATIO)
                for member in members
            ):
                raise ValueError("Expanded workbook exceeds the safe compression ratio budget.")
        book = openpyxl.load_workbook(io.BytesIO(blob), read_only=True, data_only=True, keep_links=False)
        try:
            for index, sheet in enumerate(book.worksheets, 1):
                yield (
                    index,
                    sheet.title,
                    sheet.max_column,
                    sheet.iter_rows(values_only=True, max_col=max_columns + 1),
                )
        finally:
            book.close()
    else:
        book = xlrd.open_workbook(file_contents=blob, on_demand=True)
        try:
            for index in range(book.nsheets):
                sheet = book.sheet_by_index(index)
                end_colx = min(sheet.ncols, max_columns + 1)
                yield (
                    index + 1,
                    sheet.name,
                    sheet.ncols,
                    (sheet.row_values(row, end_colx=end_colx) for row in range(sheet.nrows)),
                )
        finally:
            book.release_resources()


def sheet_rows(blob, kind, notes):
    for sheet_index, name, declared_columns, rows in _iter_workbook_sheets(blob, kind, MAX_COLUMNS):
        if sheet_index > MAX_WORKSHEETS:
            notes.add(f"Review was capped at {MAX_WORKSHEETS} worksheets.")
            break
        if declared_columns and declared_columns > MAX_COLUMNS:
            notes.add(f"Review was capped at {MAX_COLUMNS} columns.")
        if kind == "xlsx" and declared_columns is None:
            notes.add("A worksheet has no declared column count. Later columns may be unread.")
        yield name, rows


@measure("item_classification")
def item_suggestion(description, locator, quantity=None):
    category = equipment_category(description)
    if category is None:
        return None
    item = {"description": description[:300], "category": category,
            "location": locator[:160], "quantity": quantity}
    if category == "INFUSION_PUMPS":
        subtype = infusion_pump_subtype(description)
        if subtype:
            item["pump_subtype"] = subtype
    return item


def _sheet_summary(checkpoint):
    return {
        "sheet_index": checkpoint["sheet_index"],
        "sheet_name": checkpoint["sheet_name"],
        "status": checkpoint["status"],
        "rows_inspected": checkpoint["rows_inspected"],
        "last_row": checkpoint["last_row"],
        "columns_inspected": checkpoint["columns_inspected"],
        "declared_columns": checkpoint["declared_columns"],
        "columns_truncated": checkpoint["columns_truncated"],
        "columns_unverified": bool(checkpoint.get("columns_unverified")),
        "items_found": checkpoint["items_found"],
    }


def extract_sheet(
    blob,
    kind,
    *,
    checkpoints=None,
    save_checkpoint=None,
    max_worksheets=MAX_WORKSHEETS,
    max_rows=MAX_ROWS,
    max_columns=MAX_COLUMNS,
    max_items=MAX_SHEET_ITEMS,
):
    saved_checkpoints = {int(k): v for k, v in (checkpoints or {}).items()}
    all_items = []
    seen_items = set()
    notes = set()
    sheets_inspected = []
    omitted_sheets = []
    total_sheets = 0
    completed_sheet_count = 0
    worksheets_this_pass = 0
    remaining = max_rows
    row_limit_note = f"Review was capped at {max_rows:,} rows."
    row_limit_reached = False
    worksheet_limit_reached = False
    column_limit_reached = False
    columns_unverified = False
    next_cursor = None
    made_progress = False

    def add_items(candidates):
        for candidate in candidates:
            key = (candidate["location"], candidate["description"], candidate["category"])
            if key not in seen_items:
                seen_items.add(key)
                all_items.append(candidate)

    for sheet_index, name, declared_columns, rows in _iter_workbook_sheets(blob, kind, max_columns):
        total_sheets += 1
        existing = saved_checkpoints.get(sheet_index)
        if (
            existing
            and existing.get("status") == "complete"
            and existing.get("sheet_name", name) == name
        ):
            completed_sheet_count += 1
            if existing.get("columns_truncated"):
                column_limit_reached = True
            if existing.get("columns_unverified") or (
                kind == "xlsx" and existing.get("declared_columns") is None
            ):
                columns_unverified = True
            add_items(existing.get("items", []))
            notes.update(existing.get("notes", []))
            sheets_inspected.append(_sheet_summary(existing))
            continue

        if row_limit_reached or remaining == 0 or worksheets_this_pass >= max_worksheets:
            if row_limit_reached or remaining == 0:
                row_limit_reached = True
                notes.add(row_limit_note)
            elif worksheets_this_pass >= max_worksheets:
                worksheet_limit_reached = True
                notes.add(f"Review was capped at {max_worksheets} worksheets.")
            omitted_sheets.append({"sheet_index": sheet_index, "sheet_name": name})
            if next_cursor is None:
                start_row = (
                    int(existing.get("last_row", 0)) + 1
                    if existing and existing.get("status") == "partial" and existing.get("sheet_name", name) == name
                    else 1
                )
                next_cursor = {"sheet_index": sheet_index, "sheet_name": name, "row": start_row}
            continue

        resuming_partial = bool(
            existing and existing.get("status") == "partial" and existing.get("sheet_name", name) == name
        )
        prior_last_row = int(existing.get("last_row", 0)) if resuming_partial else 0
        description_index = existing.get("description_index") if resuming_partial else None
        quantity_index = existing.get("quantity_index") if resuming_partial else None
        sheet_items = list(existing.get("items", [])) if resuming_partial else []
        sheet_seen = {(item["location"], item["description"], item["category"]) for item in sheet_items}
        sheet_notes = set(existing.get("notes", [])) if resuming_partial else set()
        columns_truncated = bool(existing.get("columns_truncated")) if resuming_partial else False
        sheet_columns_unverified = bool(existing.get("columns_unverified")) if resuming_partial else False
        max_seen_cols = int(existing.get("columns_inspected", 0)) if resuming_partial else 0

        if declared_columns and declared_columns > max_columns:
            columns_truncated = True
            sheet_notes.add(f"Review was capped at {max_columns} columns.")
        if kind == "xlsx" and declared_columns is None:
            sheet_columns_unverified = True
            sheet_notes.add("A worksheet has no declared column count. Later columns may be unread.")

        last_row = prior_last_row
        sheet_partial = False
        for index, row in enumerate(islice(rows, prior_last_row, None), prior_last_row + 1):
            if remaining == 0:
                row_limit_reached = True
                sheet_partial = True
                notes.add(row_limit_note)
                break
            remaining -= 1
            last_row = index
            made_progress = True
            if len(row) > max_columns and (
                kind != "xlsx" or any(cell is not None and str(cell).strip() for cell in row[max_columns:])
            ):
                columns_truncated = True
                sheet_notes.add(f"Review was capped at {max_columns} columns.")
            cells = [str(cell).strip() if cell is not None else "" for cell in row[:max_columns]]
            nonempty_col = max((col_idx + 1 for col_idx, val in enumerate(cells) if val), default=0)
            if nonempty_col > max_seen_cols:
                max_seen_cols = nonempty_col
            lowered = [cell.casefold() for cell in cells]
            if "item title" in lowered or any(cell in BOQ_HEADERS for cell in lowered):
                if "item title" in lowered:
                    description_index = lowered.index("item title")
                else:
                    description_index = next(i for i, cell in enumerate(lowered) if cell in BOQ_HEADERS)
                quantity_index = next((i for i, cell in enumerate(lowered) if cell in {"item quantity", "quantity", "qty"}), None)
                continue
            if description_index is None or description_index >= len(cells):
                continue
            quantity = cells[quantity_index] if quantity_index is not None and quantity_index < len(cells) else ""
            suggestion = item_suggestion(
                cells[description_index],
                f"{name}, row {index}",
                int(quantity) if quantity.isdecimal() and len(quantity) <= 8 else None,
            )
            if suggestion:
                key = (suggestion["location"], suggestion["description"], suggestion["category"])
                if key not in sheet_seen:
                    sheet_seen.add(key)
                    sheet_items.append(suggestion)

        status = "partial" if sheet_partial else "complete"
        if status == "complete":
            completed_sheet_count += 1
            worksheets_this_pass += 1
            made_progress = True
        else:
            omitted_sheets.append({"sheet_index": sheet_index, "sheet_name": name})
            if next_cursor is None:
                next_cursor = {"sheet_index": sheet_index, "sheet_name": name, "row": last_row + 1}
        if columns_truncated:
            column_limit_reached = True
        if sheet_columns_unverified:
            columns_unverified = True

        checkpoint_record = {
            "sheet_index": sheet_index,
            "sheet_name": name,
            "status": status,
            "rows_inspected": last_row,
            "last_row": last_row,
            "columns_inspected": max_seen_cols,
            "declared_columns": declared_columns,
            "columns_truncated": columns_truncated,
            "columns_unverified": sheet_columns_unverified,
            "description_index": description_index,
            "quantity_index": quantity_index,
            "items": sheet_items[: max_items + 1],
            "items_found": len(sheet_items),
            "notes": sorted(sheet_notes),
        }
        if save_checkpoint is not None:
            save_checkpoint(checkpoint_record)
        add_items(sheet_items)
        notes.update(sheet_notes)
        sheets_inspected.append(_sheet_summary(checkpoint_record))

    items_capped = len(all_items) > max_items
    if items_capped:
        notes.add(f"Results were capped at {max_items} matched items.")
    resumable = next_cursor is not None
    complete = (not resumable) and (not column_limit_reached) and (not columns_unverified) and (not items_capped)
    return {
        "items": all_items[:max_items],
        "fields": {},
        "field_excerpts": {},
        "destinations": [],
        "notes": sorted(notes),
        "sheet_coverage": {
            "parser_version": PARSER_VERSION,
            "total_sheets": total_sheets,
            "inspected_sheet_count": len(sheets_inspected),
            "completed_sheet_count": completed_sheet_count,
            "sheets_inspected": sheets_inspected,
            "omitted_sheets": omitted_sheets,
            "complete": complete,
            "resumable": resumable,
            "made_progress": made_progress,
            "columns_unverified": columns_unverified,
            "limits": {
                "max_worksheets": max_worksheets,
                "max_rows": max_rows,
                "max_columns": max_columns,
                "max_items": max_items,
            },
            "limits_reached": {
                "worksheets": worksheet_limit_reached,
                "rows": row_limit_reached,
                "columns": column_limit_reached,
                "items": items_capped,
            },
            "next_cursor": next_cursor,
        },
    }


def _is_cap_note(note):
    low = (note or "").casefold()
    return low.startswith(("text review was capped", "review was capped at "))


def _merge_findings_pass(base, incoming, *, conflict_scope="the same document"):
    """Merge findings from incremental continuation passes or archive members without duplicates."""
    items = list(base.get("items", []))
    seen_items = {(i.get("location"), i.get("description"), i.get("category")) for i in items}
    for item in incoming.get("items", []):
        key = (item.get("location"), item.get("description"), item.get("category"))
        if key not in seen_items:
            seen_items.add(key)
            items.append(item)

    fields = dict(base.get("fields", {}))
    excerpts = dict(base.get("field_excerpts", {}))
    notes = [n for n in base.get("notes", []) if not _is_cap_note(n)]
    for key, val in incoming.get("fields", {}).items():
        if key in fields:
            old_v = str(fields[key].get("value", "")).casefold()
            new_v = str(val.get("value", "")).casefold()
            if old_v != new_v and key not in {"consignee", "consignee_name", "buyer"}:
                notes.append(f"Conflicting values for {key} in {conflict_scope}.")
            continue
        fields[key] = val
        if key in incoming.get("field_excerpts", {}):
            excerpts[key] = incoming["field_excerpts"][key]

    destinations = list(base.get("destinations", []))
    seen_dests = {(d.get("location"), d.get("row"), (d.get("address") or "").casefold()) for d in destinations}
    for dest in incoming.get("destinations", []):
        key = (dest.get("location"), dest.get("row"), (dest.get("address") or "").casefold())
        if key not in seen_dests:
            seen_dests.add(key)
            destinations.append(dest)

    package_signals = list(base.get("package_signals", []))
    seen_pkgs = {p.get("package_type") for p in package_signals}
    for sig in incoming.get("package_signals", []):
        if sig.get("package_type") not in seen_pkgs:
            seen_pkgs.add(sig.get("package_type"))
            package_signals.append(sig)

    notes.extend(incoming.get("notes", []))
    return {
        "items": items,
        "fields": fields,
        "field_excerpts": excerpts,
        "destinations": destinations,
        "package_signals": package_signals,
        "notes": list(dict.fromkeys(notes)),
    }


def extract_pdf_document(
    blob,
    *,
    allow_ocr=True,
    checkpoints=None,
    save_checkpoint=None,
    max_pages=MAX_PAGES,
    max_text=MAX_TEXT,
):
    saved = checkpoints or {}
    prior_state = None
    prior_end_page = 0
    prior_chars = 0
    prior_single_page_truncated = False
    for cp in saved.values():
        if not isinstance(cp, dict):
            continue
        end_p = int(cp.get("end_page", 0) or 0)
        if end_p >= prior_end_page:
            prior_end_page = end_p
            prior_state = cp
            prior_chars = int(cp.get("characters_extracted", 0) or 0)
            prior_single_page_truncated = bool(cp.get("single_page_truncated"))

    start_page = prior_end_page + 1 if prior_state and prior_end_page > 0 else 1
    sections, notes, layout_fields, destinations, window_cov = _pdf_sections_window(
        blob, allow_ocr, start_page=start_page, max_pages=max_pages, max_text=max_text,
    )
    if start_page == 1:
        auction = extract_reverse_auction(sections)
        if auction is not None:
            fields, excerpts, auction_notes = auction
            return {
                "items": [], "fields": fields, "field_excerpts": excerpts, "destinations": [],
                "notes": list(dict.fromkeys(auction_notes + notes))[:12],
                "parser_version": PARSER_VERSION, "reverse_auction": True,
                "document_coverage": window_cov,
            }
        with PDF_EXTRACTION_LOCK:
            finalization = pdf_buyer_finalization(blob, sections)
            amendment = None if finalization else pdf_amendment(blob, sections)
        if finalization:
            return {
                "items": [], "fields": {}, "field_excerpts": {}, "destinations": [],
                "notes": notes, "parser_version": PARSER_VERSION,
                "buyer_finalization": finalization, "document_coverage": window_cov,
            }
    else:
        amendment = None

    window_findings = extract_sections(sections, notes, layout_fields=layout_fields, layout_destinations=destinations)
    if start_page == 1 and sections:
        fields, items = cover_evidence(sections[0][1])
        if fields:
            window_findings["fields"].update(fields)
            window_findings["items"] = items or window_findings["items"]
            if (len(window_findings["items"]) == 1 and len(window_findings["destinations"]) == 1
                    and window_findings["items"][0].get("quantity") is not None
                    and not window_findings["destinations"][0].get("item_description")
                    and window_findings["destinations"][0].get("quantity_kind") != "service_equipment"):
                item = window_findings["items"][0]
                destination = window_findings["destinations"][0]
                destination["item_description"] = item["description"]
                destination["item_location"] = item["location"]
                destination["item_declared_quantity"] = item["quantity"]
                if destination.get("quantity") is None:
                    destination["quantity"] = item["quantity"]

    if prior_state is not None:
        merged = _merge_findings_pass(prior_state, window_findings, conflict_scope="the same document")
    else:
        merged = window_findings

    total_pages = window_cov["total_pages"]
    end_page = max(prior_end_page, window_cov["end_page"])
    omitted_pages = max(0, total_pages - end_page)
    total_chars = prior_chars + window_cov["characters_extracted"]
    single_page_truncated = prior_single_page_truncated or window_cov["limits_reached"]["single_page_truncated"]
    resumable = omitted_pages > 0
    items_capped = len(merged["items"]) > 100
    dests_capped = len(merged["destinations"]) > 100
    merged_notes = list(merged["notes"])
    if not resumable and not single_page_truncated:
        merged_notes = [n for n in merged_notes if not _is_cap_note(n)]
    if items_capped and "Results were capped at 100 matched items." not in merged_notes:
        merged_notes.append("Results were capped at 100 matched items.")
    if dests_capped and "Delivery evidence review was capped at 100 rows." not in merged_notes:
        merged_notes.append("Delivery evidence review was capped at 100 rows.")
    complete = (not resumable) and (not single_page_truncated) and (not items_capped) and (not dests_capped)
    coverage = {
        "parser_version": PARSER_VERSION,
        "kind": "pdf",
        "total_pages": total_pages,
        "start_page": start_page,
        "end_page": end_page,
        "pages_inspected": end_page,
        "omitted_pages": omitted_pages,
        "characters_extracted": total_chars,
        "complete": complete,
        "resumable": resumable,
        "made_progress": window_cov["made_progress"],
        "limits": {"max_pages": max_pages, "max_text": max_text},
        "limits_reached": {
            "pages": window_cov["limits_reached"]["pages"],
            "text": window_cov["limits_reached"]["text"] or single_page_truncated,
            "single_page_truncated": single_page_truncated,
            "items": items_capped,
            "destinations": dests_capped,
        },
        "next_cursor": {"page": end_page + 1} if resumable else None,
    }
    if save_checkpoint is not None:
        save_checkpoint({
            "window_index": end_page,
            "start_page": 1,
            "end_page": end_page,
            "total_pages": total_pages,
            "status": "complete" if not resumable else "partial",
            "characters_extracted": total_chars,
            "single_page_truncated": single_page_truncated,
            "items": merged["items"][:101],
            "fields": merged["fields"],
            "field_excerpts": merged["field_excerpts"],
            "destinations": merged["destinations"][:101],
            "package_signals": merged.get("package_signals", []),
            "notes": merged_notes[:12],
        })
    result = {
        "items": merged["items"][:100],
        "fields": merged["fields"],
        "field_excerpts": merged["field_excerpts"],
        "destinations": merged["destinations"][:100],
        "notes": list(dict.fromkeys(merged_notes))[:12],
        "parser_version": PARSER_VERSION,
        "package_signals": merged.get("package_signals", []),
        "document_coverage": coverage,
    }
    if amendment:
        result["amendment"] = amendment
    return result


def extract_html_document(blob, *, checkpoints=None, save_checkpoint=None, max_text=MAX_TEXT):
    if max_text < 1:
        raise ValueError("HTML extraction text bound must be positive.")
    parser = VisibleHTML()
    parser.feed(blob.decode("utf-8-sig"))
    full_text = "".join(parser.parts)
    total_chars = len(full_text)

    saved = checkpoints or {}
    prior_state = None
    char_offset = 0
    for cp in saved.values():
        if isinstance(cp, dict) and int(cp.get("end_offset", 0) or 0) >= char_offset:
            char_offset = int(cp.get("end_offset", 0) or 0)
            prior_state = cp

    chunk = full_text[char_offset:char_offset + max_text]
    end_offset = char_offset + len(chunk)
    omitted_chars = max(0, total_chars - end_offset)
    notes = []
    if omitted_chars > 0:
        notes.append(f"Text review was capped at {max_text:,} characters.")
    window_findings = extract_sections([(f"HTML notice (chars {char_offset + 1}-{end_offset})" if char_offset else "HTML notice", chunk)], notes)
    merged = _merge_findings_pass(prior_state, window_findings) if prior_state is not None else window_findings
    resumable = omitted_chars > 0
    items_capped = len(merged["items"]) > 100
    dests_capped = len(merged["destinations"]) > 100
    merged_notes = list(merged["notes"])
    if not resumable:
        merged_notes = [n for n in merged_notes if not _is_cap_note(n)]
    complete = (not resumable) and (not items_capped) and (not dests_capped)
    coverage = {
        "parser_version": PARSER_VERSION,
        "kind": "html",
        "total_characters": total_chars,
        "start_offset": char_offset,
        "end_offset": end_offset,
        "characters_extracted": end_offset,
        "omitted_characters": omitted_chars,
        "complete": complete,
        "resumable": resumable,
        "made_progress": end_offset > char_offset or total_chars == 0,
        "limits": {"max_text": max_text},
        "limits_reached": {"text": resumable, "items": items_capped, "destinations": dests_capped},
        "next_cursor": {"char_offset": end_offset} if resumable else None,
    }
    if save_checkpoint is not None:
        save_checkpoint({
            "end_offset": end_offset,
            "total_characters": total_chars,
            "status": "complete" if not resumable else "partial",
            "items": merged["items"][:101],
            "fields": merged["fields"],
            "field_excerpts": merged["field_excerpts"],
            "destinations": merged["destinations"][:101],
            "package_signals": merged.get("package_signals", []),
            "notes": merged_notes[:12],
        })
    return {
        "items": merged["items"][:100],
        "fields": merged["fields"],
        "field_excerpts": merged["field_excerpts"],
        "destinations": merged["destinations"][:100],
        "notes": list(dict.fromkeys(merged_notes))[:12],
        "parser_version": PARSER_VERSION,
        "package_signals": merged.get("package_signals", []),
        "document_coverage": coverage,
    }


def extract_docx_passive(blob, *, max_text=MAX_TEXT):
    """Passively extract text from a .docx archive with zero macro execution and strict XML limits."""
    if not blob or len(blob) > MAX_DOCUMENT_BYTES or not blob.startswith(ZIP_MAGIC):
        raise ValueError("The file header does not match a Word (.docx) document.")
    try:
        with ZipFile(io.BytesIO(blob), "r") as archive:
            entries = archive.infolist()
            _validate_ooxml_entries(entries, max_entries=500, container_label="Word")
            try:
                main = archive.getinfo("word/document.xml")
            except KeyError as exc:
                raise ValueError("The Word archive does not contain word/document.xml.") from exc
            if main.file_size > DOCX_XML_LIMIT or main.flag_bits & 1:
                raise ValueError("The Word document body is encrypted or exceeds the extraction limit.")
            if main.file_size >= 1024 * 1024 and (
                main.compress_size <= 0 or (main.file_size / main.compress_size) > ZIP_MAX_COMPRESSION_RATIO
            ):
                raise ValueError("The Word document exceeds the safe compression ratio limit.")
            with archive.open(main, "r") as entry:
                contents = entry.read(DOCX_XML_LIMIT + 1)
            if len(contents) > DOCX_XML_LIMIT:
                raise ValueError("The Word document text exceeds the extraction limit.")
    except BadZipFile as exc:
        raise ValueError("The Word archive could not be parsed.") from exc
    root = parse_xml_safely(contents)
    if root.tag != DOCX_WORD_NS + "document":
        raise ValueError("The file does not have a recognized Word document body.")
    paragraphs = ["".join(part.text or "" for part in paragraph.iter(DOCX_WORD_NS + "t"))
                  for paragraph in root.iter(DOCX_WORD_NS + "p")]
    value = "\n".join(paragraphs)
    truncated = len(value) > max_text
    notes = [f"Text review was capped at {max_text:,} characters."] if truncated else []
    if not value.strip():
        notes.append("No readable notice text in the Word document body.")
    findings = extract_sections([("Word document body", value[:max_text])], notes)
    findings["document_coverage"] = {
        "parser_version": PARSER_VERSION,
        "kind": "docx",
        "total_characters": len(value),
        "characters_extracted": min(len(value), max_text),
        "omitted_characters": max(0, len(value) - max_text),
        "complete": not truncated,
        "resumable": False,
        "limits": {"max_text": max_text},
        "limits_reached": {"text": truncated},
        "next_cursor": None,
    }
    return findings


def _validate_zip_member_path(name):
    if not name or "\\" in name or any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise ValueError("ZIP archive contains an unsafe or path-traversal entry.")
    if name.startswith("/") or PurePosixPath(name).is_absolute():
        raise ValueError("ZIP archive contains an unsafe or path-traversal entry.")
    raw_segments = name.split("/")
    if any(seg in {"..", ""} for seg in raw_segments) or raw_segments[-1] == ".":
        raise ValueError("ZIP archive contains an unsafe or path-traversal entry.")
    parts = PurePosixPath(name).parts
    if not parts or any(part in {"..", ""} for part in parts) or ":" in parts[0]:
        raise ValueError("ZIP archive contains an unsafe or path-traversal entry.")
    return "/".join(parts)


def extract_zip_archive(
    blob,
    *,
    allow_ocr=True,
    max_members=ZIP_MAX_MEMBERS,
    max_uncompressed_bytes=ZIP_MAX_UNCOMPRESSED_BYTES,
    max_member_bytes=ZIP_MAX_MEMBER_BYTES,
    max_compression_ratio=ZIP_MAX_COMPRESSION_RATIO,
):
    """Safely inspect a read-only ZIP archive in memory with zip-bomb, path-traversal, and zero-macro guards."""
    if not blob or len(blob) > MAX_DOCUMENT_BYTES:
        raise ValueError("Choose a supported nonempty ZIP archive up to 16 MiB.")
    if not (blob.startswith(ZIP_MAGIC) or blob.startswith(ZIP_EMPTY_MAGIC)):
        raise ValueError("The file header does not match a ZIP archive.")
    archive_sha256 = sha256(blob).hexdigest()
    with measure("zip_archive_extraction", len(blob)):
        try:
            archive = ZipFile(io.BytesIO(blob), mode="r")
        except BadZipFile as exc:
            raise ValueError("The ZIP archive could not be parsed.") from exc
        with archive:
            infos = archive.infolist()
            if len(infos) > max_members:
                raise ValueError(f"ZIP archive exceeds the {max_members}-member safety limit.")
            seen_paths = set()
            declared_total = 0
            declared_compress_total = 0
            validated_entries = []
            for info in infos:
                mode = (info.external_attr >> 16) & 0o170000
                if stat.S_ISLNK(mode):
                    raise ValueError("ZIP archive contains a symbolic link entry.")
                if info.is_dir():
                    if info.file_size > 0:
                        raise ValueError("ZIP archive contains an unexpected directory payload.")
                    _validate_zip_member_path(info.filename.rstrip("/") or ".")
                    continue
                clean_path = _validate_zip_member_path(info.filename)
                norm_key = clean_path.casefold()
                if norm_key in seen_paths:
                    raise ValueError("ZIP archive contains duplicate member paths.")
                seen_paths.add(norm_key)
                if info.file_size > max_member_bytes:
                    raise ValueError("ZIP member exceeds the per-file uncompressed size limit.")
                declared_total += info.file_size
                declared_compress_total += max(0, info.compress_size)
                if declared_total > max_uncompressed_bytes:
                    raise ValueError("ZIP archive exceeds the total uncompressed byte limit.")
                if info.file_size >= 1024 * 1024:
                    if info.compress_size <= 0 or (info.file_size / info.compress_size) > max_compression_ratio:
                        raise ValueError("ZIP archive exceeds the safe compression ratio limit.")
                validated_entries.append((clean_path, info))
            if declared_total >= 1024 * 1024 and (
                declared_compress_total <= 0 or (declared_total / declared_compress_total) > max_compression_ratio
            ):
                raise ValueError("ZIP archive exceeds the safe compression ratio limit.")

            extracted_members = []
            skipped_members = []
            merged = {"items": [], "fields": {}, "field_excerpts": {}, "destinations": [], "package_signals": [], "notes": []}
            actual_total_bytes = 0
            actual_compress_total = 0
            all_members_complete = True

            for clean_path, info in validated_entries:
                posix = PurePosixPath(clean_path)
                if posix.parts[0] == "__MACOSX" or posix.name.startswith("._"):
                    skipped_members.append({"path": clean_path, "reason": "os_metadata_skipped"})
                    continue
                if info.flag_bits & 0x1:
                    skipped_members.append({"path": clean_path, "reason": "encrypted_member"})
                    merged["notes"].append("Encrypted ZIP member skipped for manual inspection.")
                    all_members_complete = False
                    continue
                ext = posix.suffix.casefold().lstrip(".")
                lower_name = posix.name.casefold()
                stripped_name = posix.name.rstrip(" .").casefold()
                stripped_ext = stripped_name.rsplit(".", 1)[-1] if "." in stripped_name else ""
                if (
                    ext in ZIP_BLOCKED_EXTENSIONS
                    or stripped_ext in ZIP_BLOCKED_EXTENSIONS
                    or lower_name in (OLE2_MACRO_STORAGES | {"vbaproject.bin", "vbadata.xml"})
                    or stripped_name in (OLE2_MACRO_STORAGES | {"vbaproject.bin", "vbadata.xml"})
                    or any(part.rstrip(" .").casefold() in OLE2_MACRO_STORAGES for part in posix.parts[:-1])
                ):
                    skipped_members.append({"path": clean_path, "reason": "macro_or_script_blocked"})
                    merged["notes"].append("Macro-enabled or script ZIP member was blocked.")
                    all_members_complete = False
                    continue
                if ext in ZIP_NESTED_ARCHIVE_EXTENSIONS or stripped_ext in ZIP_NESTED_ARCHIVE_EXTENSIONS:
                    skipped_members.append({"path": clean_path, "reason": "nested_archive_skipped"})
                    merged["notes"].append("Nested archive member was skipped.")
                    all_members_complete = False
                    continue
                if ext not in ZIP_SUPPORTED_INNER_TYPES:
                    skipped_members.append({"path": clean_path, "reason": "unsupported_format"})
                    all_members_complete = False
                    continue

                # Stream decompression with hard actual-byte cap so spoofed central-directory sizes cannot bypass guards.
                remaining_budget = min(max_member_bytes, max_uncompressed_bytes - actual_total_bytes)
                buf = bytearray()
                with archive.open(info, "r") as stream:
                    while True:
                        chunk = stream.read(65536)
                        if not chunk:
                            break
                        buf.extend(chunk)
                        if len(buf) > remaining_budget:
                            raise ValueError("ZIP archive decompressed data exceeds the local safety budget.")
                member_bytes = bytes(buf)
                actual_total_bytes += len(member_bytes)
                actual_compress_total += max(0, info.compress_size)
                if len(member_bytes) >= 1024 * 1024 and (
                    info.compress_size <= 0 or (len(member_bytes) / info.compress_size) > max_compression_ratio
                ):
                    raise ValueError("ZIP archive exceeds the safe compression ratio limit.")
                if actual_total_bytes >= 1024 * 1024 and (
                    actual_compress_total <= 0 or (actual_total_bytes / actual_compress_total) > max_compression_ratio
                ):
                    raise ValueError("ZIP archive exceeds the safe compression ratio limit.")
                if not member_bytes:
                    skipped_members.append({"path": clean_path, "reason": "empty_member"})
                    continue

                member_sha256 = sha256(member_bytes).hexdigest()
                try:
                    if ext == "docx":
                        inner = extract_docx_passive(member_bytes)
                    elif ext == "doc":
                        inner = doc_findings(member_bytes)
                    else:
                        inner = extract_document(member_bytes, ext, allow_ocr=allow_ocr)
                except Exception as exc:
                    reason = "macro_or_script_blocked" if "macro" in str(exc).casefold() else "member_extraction_failed"
                    skipped_members.append({
                        "path": clean_path, "kind": ext, "sha256": member_sha256,
                        "bytes": len(member_bytes), "reason": reason, "detail": str(exc)[:200],
                    })
                    merged["notes"].append(f"ZIP member {clean_path} could not be safely extracted ({reason}).")
                    all_members_complete = False
                    continue

                prefixed_items = []
                for item in inner.get("items", []):
                    prefixed_items.append({
                        **item,
                        "location": f"{clean_path} · {item.get('location', '')}"[:160],
                        "member_path": clean_path,
                        "member_sha256": member_sha256,
                        "archive_sha256": archive_sha256,
                    })
                prefixed_dests = []
                for dest in inner.get("destinations", []):
                    prefixed_dests.append({
                        **dest,
                        "location": f"{clean_path} · {dest.get('location', '')}"[:160],
                        "member_path": clean_path,
                        "member_sha256": member_sha256,
                        "archive_sha256": archive_sha256,
                    })
                prefixed_fields = {
                    k: {**v, "location": f"{clean_path} · {v.get('location', '')}"[:160]}
                    for k, v in inner.get("fields", {}).items()
                }
                prefixed_pkgs = [
                    {**sig, "location": f"{clean_path} · {sig.get('location', '')}"[:160], "member_path": clean_path}
                    for sig in inner.get("package_signals", [])
                ]
                inner_cov = inner.get("sheet_coverage") or inner.get("document_coverage") or {}
                member_complete = bool(inner_cov.get("complete", True))
                if not member_complete:
                    all_members_complete = False
                extracted_members.append({
                    "path": clean_path,
                    "kind": ext,
                    "sha256": member_sha256,
                    "bytes": len(member_bytes),
                    "status": "extracted" if member_complete else "partial",
                    "items_found": len(prefixed_items),
                    "destinations_found": len(prefixed_dests),
                    "notes": inner.get("notes", []),
                })
                merged = _merge_findings_pass(
                    merged,
                    {
                        "items": prefixed_items,
                        "fields": prefixed_fields,
                        "field_excerpts": inner.get("field_excerpts", {}),
                        "destinations": prefixed_dests,
                        "package_signals": prefixed_pkgs,
                        "notes": inner.get("notes", []),
                    },
                    conflict_scope="the same ZIP archive",
                )

    if not extracted_members and not skipped_members:
        merged["notes"].append("ZIP archive contains no extractable files.")
        all_members_complete = False
    items_capped = len(merged["items"]) > 100
    dests_capped = len(merged["destinations"]) > 100
    archive_complete = all_members_complete and (not items_capped) and (not dests_capped)
    return {
        "items": merged["items"][:100],
        "fields": merged["fields"],
        "field_excerpts": merged["field_excerpts"],
        "destinations": merged["destinations"][:100],
        "notes": list(dict.fromkeys(merged["notes"]))[:20],
        "parser_version": PARSER_VERSION,
        "package_signals": merged["package_signals"],
        "archive": {
            "archive_sha256": archive_sha256,
            "member_count": len(validated_entries),
            "total_uncompressed_bytes": actual_total_bytes,
            "extracted_members": extracted_members,
            "skipped_members": skipped_members,
            "complete": archive_complete,
        },
        "document_coverage": {
            "parser_version": PARSER_VERSION,
            "kind": "zip",
            "total_members": len(validated_entries),
            "extracted_member_count": len(extracted_members),
            "skipped_member_count": len(skipped_members),
            "total_uncompressed_bytes": actual_total_bytes,
            "complete": archive_complete,
            "resumable": False,
            "limits": {
                "max_members": max_members,
                "max_uncompressed_bytes": max_uncompressed_bytes,
                "max_member_bytes": max_member_bytes,
                "max_compression_ratio": max_compression_ratio,
            },
            "limits_reached": {
                "members": False,
                "uncompressed_bytes": False,
                "items": items_capped,
                "destinations": dests_capped,
            },
            "next_cursor": None,
        },
    }


def extract_document(
    blob,
    kind,
    *,
    allow_ocr=True,
    checkpoints=None,
    save_checkpoint=None,
    max_pages=MAX_PAGES,
    max_text=MAX_TEXT,
):
    if kind not in DOCUMENT_TYPES or not blob or len(blob) > MAX_DOCUMENT_BYTES:
        raise ValueError("Choose a supported nonempty file up to 16 MiB.")
    if kind in {"csv", "xls", "xlsx"}:
        with measure("spreadsheet_extraction", len(blob)):
            return {
                **extract_sheet(blob, kind, checkpoints=checkpoints, save_checkpoint=save_checkpoint),
                "parser_version": PARSER_VERSION,
            }
    if kind == "zip":
        return extract_zip_archive(blob, allow_ocr=allow_ocr)
    if kind == "doc":
        return doc_findings(blob)
    if kind == "docx":
        return extract_docx_passive(blob, max_text=max_text)
    if kind == "pdf":
        with measure("pdf_extraction", len(blob)):
            return extract_pdf_document(
                blob,
                allow_ocr=allow_ocr,
                checkpoints=checkpoints,
                save_checkpoint=save_checkpoint,
                max_pages=max_pages,
                max_text=max_text,
            )
    return extract_html_document(
        blob,
        checkpoints=checkpoints,
        save_checkpoint=save_checkpoint,
        max_text=max_text,
    )


def clean_line(value):
    return "".join(ch for ch in value if ch == "\t" or ch.isprintable()).strip()


def label_text(line):
    # Bilingual GeM fields appear as Hindi/English (2025+) or English/Hindi (2024/early 2025),
    # and the local font can emit stray ASCII glyphs adjacent to Devanagari text.
    if "/" in line and re.search(r"[\u0900-\u097f]", line):
        dev_matches = list(re.finditer(r"[\u0900-\u097f]", line))
        first_dev, last_dev = dev_matches[0].start(), dev_matches[-1].start()
        after_hindi = line[last_dev + 1:]
        hindi_first = re.match(r"^[^:：/\t]*?/\s*([A-Za-z][ -~\t]*)$", after_hindi)
        if hindi_first:
            return hindi_first[1].strip()
        before_hindi = line[:first_dev]
        if "/" in before_hindi:
            english_head = before_hindi.rsplit("/", 1)[0].strip()
            if english_head and re.fullmatch(r"[A-Za-z][ -~]*", english_head):
                inline = re.match(r"^[^A-Za-z0-9\t:：]*([:：\t])\s*(.+)$", after_hindi)
                if inline and inline[2].strip():
                    sep = "\t" if inline[1] == "\t" else ": "
                    return f"{english_head}{sep}{inline[2].strip()}"
                return english_head
        return re.split(r"/(?=\s*[A-Za-z])", line, maxsplit=1)[-1].strip()
    return line


LABELS = {
    "organization": r"Organi[sz]ation(?: Name)?|Name of Organi[sz]ation|Buyer Organi[sz]ation(?: Name)?",
    "buyer_name": r"Buyer Name|Name of (?:the )?Buyer",
    "office": r"Office Name|Buyer Office(?: Name)?|Name of (?:the )?Office",
    "ministry": r"Ministry(?:/State)? Name|Name of (?:the )?Ministry",
    "department": r"Department Name|Name of (?:the )?Department",
    "bid_reference": r"Bid Number|Tender ID|Bid No\.?",
    "publication_date": r"Dated|Date of Publication|Publication Date",
    "consignee": r"Consignee Address|Delivery Location|Delivery Address",
    "consignee_name": r"Consignee Name|Name of (?:the )?Consignee",
    "bid_opening": r"Bid Opening Date/Time|Bid Opening Date",
    "submission_start": r"Bid Start Date\s*/\s*Time|Bid Submission Start Date(?:\s*/\s*Time)?|Submission Start Date(?:\s*/\s*Time)?",
    "submission_deadline": r"Bid End Date/Time|Bid Submission End Date|Last Date for (?:Bid )?Submission|Closing Date",
    "revised_deadline": r"Revised Bid End Date/Time|Extended Bid End Date/Time|Revised Submission Deadline|Bid extended to",
    "revised_opening": r"Revised Bid Opening Date/Time|Revised Opening Date",
    "amendment_date": r"Corrigendum Date|Amendment Date",
    "declared_status": r"Tender Status|Bid Status|Procurement Status",
}

FIELD_LABELS = {
    key: re.compile(r"(?:" + pattern + r")\s*(?:[:：\t]\s*(.*))?", re.I)
    for key, pattern in LABELS.items()
}
DATE_FIELDS = {
    "publication_date", "submission_start", "submission_deadline", "bid_opening", "amendment_date",
    "revised_deadline", "revised_opening",
}
DATE_VALUE = re.compile(
    r"(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4})(?:\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?)?",
    re.I,
)
LAYOUT_FIELD_KEYS = ("organization", "buyer_name", "office", "ministry", "department", "bid_opening")
SITE_DETAILS_SIGNAL = re.compile(r"\bsite details\b", re.I)
LAYOUT_SIGNAL = re.compile(
    r"Consignees\s*/\s*Reporting|Reporting/Officer|Consignee (?:Name|Address)|Delivery (?:Address|Location|Schedule)|"
    r"Site Details|"
    + "|".join(LABELS[key] for key in LAYOUT_FIELD_KEYS),
    re.I,
)
GEM_DELIVERY_TERMS = re.compile(
    r"\bAllowed Terms of delivery Delivery: Within ([1-9][0-9]{0,3}) days from the date of receipt of the Purchase Order\. "
    r"The supplier is responsible for delivering the goods directly to the consignee['’]s specified location "
    r"\(([^()]{10,200})\)\.", re.I,
)
SCC_DELIVERY_DESTINATION = re.compile(
    r"\bThe delivery shall be made at\s+([A-Z][^.\n]{10,200}(?:\.\s*[A-Za-z][^.\n]{3,80}\b[1-9]\d{5})?)\.",
    re.I,
)
CONTRACTUAL_SUPPLY_DESTINATION = re.compile(
    r"\b(?:quantity required )?to be supplied at a specific location/\s*locations? within (?:the )?"
    r"((?:UT|Union Territory|State) of [A-Z][A-Za-z &]{3,60})\.",
    re.I,
)
CONSIGNEE_SITE_TABLE_HEADER = re.compile(
    r"(?:Free\s+Delivery\s+at\s+Consignee.{0,12}Site|Consignee\s+details\s+under\s+PMSSY|"
    r"Name\s+of\s+Hospital\s+and\s+Address)",
    re.I,
)
CONSIGNEE_SITE_STOP = re.compile(
    r"^(?:SECTION\s*[-–]\s*[IVX]+|QUALIFICATION\s+CRITERIA|All\s+other\s+new\s+AIIMS|GENERAL\s+CONDITIONS)",
    re.I,
)


def extract_consignee_site_table(text):
    """Extract paired (Hospital/Site, State) rows from multi-site PMSSY/centralized consignee tables."""
    if not text or not CONSIGNEE_SITE_TABLE_HEADER.search(text):
        return []
    raw_lines = [clean_line(line) for line in text.splitlines() if clean_line(line)]
    start = None
    for idx, line in enumerate(raw_lines):
        if re.search(r"Name\s+of\s+Hospital\s+and\s+Address", line, re.I):
            start = idx + 1
            break
    if start is None:
        return []
    # Skip optional "State" column header line
    if start < len(raw_lines) and re.fullmatch(r"State(?:\s*/\s*UT)?", raw_lines[start], re.I):
        start += 1
    results, seen = [], set()
    i = start
    while i < len(raw_lines) and len(results) < 50:
        line = raw_lines[i]
        if CONSIGNEE_SITE_STOP.search(line):
            break
        if re.fullmatch(r"\d+\.?", line):
            i += 1
            continue
        # Paired two-line format: "AIIMS Bilaspur" / "Himachal Pradesh"
        if i + 1 < len(raw_lines) and not CONSIGNEE_SITE_STOP.search(raw_lines[i + 1]):
            candidate = f"{line}, {raw_lines[i + 1]}"
            geo = classify_delivery(candidate)
            if geo.status in {"verified", "outside_target"}:
                key = candidate.casefold()
                if key not in seen:
                    seen.add(key)
                    results.append((candidate, f"Consignee site schedule: {candidate}"))
                i += 2
                continue
        # Single-line format: "AIIMS Bilaspur, Himachal Pradesh"
        geo = classify_delivery(line)
        if geo.status in {"verified", "outside_target"}:
            key = line.casefold()
            if key not in seen:
                seen.add(key)
                results.append((line, f"Consignee site schedule: {line}"))
        i += 1
    return results


def doc_findings(blob):
    """Passively extract text from legacy .doc/.rtf files with zero macro execution."""
    if not blob or len(blob) > MAX_DOCUMENT_BYTES:
        raise ValueError("Choose a supported nonempty file up to 16 MiB.")
    if blob.startswith(OLE2_MAGIC):
        try:
            container = compdoc.CompDoc(blob)
        except Exception as exc:
            raise ValueError("The legacy Word container could not be parsed.") from exc
        entries = [entry for entry in container.dirlist if entry.etype in (1, 2, 5)]
        if len(entries) > 500:
            raise ValueError("The legacy Word container has an unexpected layout.")
        names = {entry.name.strip().casefold() for entry in entries}
        if names & OLE2_MACRO_STORAGES:
            raise ValueError("The legacy Word document contains a macro project.")
        if "encryptedpackage" in names:
            raise ValueError("The legacy Word document is encrypted.")
        if "worddocument" not in names:
            raise ValueError("The OLE2 container does not contain a WordDocument stream.")
        word_stream = container.get_named_stream("WordDocument")
        if not word_stream or len(word_stream) < 12:
            raise ValueError("The legacy WordDocument stream is empty or truncated.")
        fib_flags = int.from_bytes(word_stream[10:12], "little")
        if fib_flags & 0x0100:
            raise ValueError("The legacy Word document is encrypted.")
        input_format = "doc"
    elif blob.lstrip().startswith(b"{\\rtf"):
        input_format = "rtf"
    else:
        raise ValueError("The file header does not match a legacy Word document.")

    if not os.path.isfile(TEXTUTIL_PATH):
        raise ValueError("Local legacy Word text extraction is unavailable on this host.")
    with measure("legacy_doc_extraction", len(blob)):
        try:
            completed = subprocess.run(
                [TEXTUTIL_PATH, "-convert", "txt", "-format", input_format, "-stdin", "-stdout", "-encoding", "UTF-8"],
                input=blob,
                capture_output=True,
                timeout=TEXTUTIL_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Legacy Word text extraction timed out.") from exc
    if completed.returncode != 0:
        raise ValueError("Legacy Word text extraction failed.")
    value = completed.stdout.decode("utf-8", errors="replace")
    truncated = len(value) > MAX_TEXT
    notes = ["Text review was capped at the extraction limit."] if truncated else []
    if not value.strip():
        notes.append("No readable notice text in the legacy Word document body.")
    findings = extract_sections([("Legacy Word document body", value[:MAX_TEXT])], notes)
    findings["document_coverage"] = {
        "parser_version": PARSER_VERSION,
        "kind": input_format,
        "total_characters": len(value),
        "characters_extracted": min(len(value), MAX_TEXT),
        "omitted_characters": max(0, len(value) - MAX_TEXT),
        "complete": not truncated,
        "resumable": False,
        "limits": {"max_text": MAX_TEXT},
        "limits_reached": {"text": truncated},
        "next_cursor": None,
    }
    return findings


def normalized_cell(value):
    return " ".join(clean_line(" ".join((value or "").splitlines())).split())


def official_value(value):
    return (value and len(value) <= 250 and
            not re.fullmatch(r"(?:n\s*/?\s*a|not applicable|nil|[-–—*_.…\s]+)", value, re.I))


def positive_integer(value):
    return int(value) if re.fullmatch(r"[1-9][0-9]{0,7}", value) else None


def delivery_record(address, location, quantity=None, **details):
    postal_code = "PIN " + details["reported_pin"] if details.get("reported_pin") else ""
    address_fields = (address, details.get("reported_district"), details.get("reported_state"), postal_code)
    with measure("geographic_verification"):
        geography = classify_delivery(", ".join(value for value in address_fields if value))
    values = {
        "address": address[:600], "location": location, "quantity": quantity,
        "geography": asdict(geography),
        "district": geography.district, "state": geography.state, "pin_code": geography.pin_code,
        "institution": geography.institution, "excerpt": address[:750],
        **details,
    }
    return values


def delivery_header(row):
    labels = [label_text(cell).casefold() for cell in row]
    columns = {}
    for index, label in enumerate(labels):
        if re.fullmatch(r"s[ .]*(?:n[ .]*o|r)\.?|serial(?: no\.?)?", label):
            columns["row"] = index
        if re.match(r"(?:consignee|reporting officer)\b", label) and not re.search(r"address|location", label):
            columns["consignee_name"] = index
        if re.fullmatch(r"(?:(?:consignee|delivery) )?address|delivery location", label):
            columns["address"] = index
        if re.match(r"(?:quantity|qty\b)", label):
            columns["quantity"] = index
            if re.search(r"equipment|product", label):
                columns["service_quantity"] = True
        if re.match(r"delivery days\b", label):
            columns["delivery_days"] = index
        if re.match(r"delivery schedule\b", label):
            columns["installments"] = index
        if re.fullmatch(r"(?:delivery )?district(?: name)?", label):
            columns["reported_district"] = index
        if re.fullmatch(r"(?:delivery )?state(?: name)?", label):
            columns["reported_state"] = index
        if re.fullmatch(r"pin(?: ?code)?|postal code", label):
            columns["reported_pin"] = index
        if re.fullmatch(r"(?:delivery )?institution(?: name)?", label):
            columns["reported_institution"] = index
        if re.fullmatch(r"(?:item|equipment) (?:name|description)|description of (?:item|equipment)", label):
            columns["reported_item"] = index
    if "address" in columns and ({"row", "consignee_name"} & columns.keys()) and (
        {"quantity", "installments"} & columns.keys()
    ):
        return columns
    return {}


def geometry_delivery(rows, location, table_bounds=None):
    header_index, columns = next(((i, columns) for i, row in enumerate(rows)
                                  if (columns := delivery_header(row))), (-1, {}))
    if not columns:
        return []
    results = []
    for index, row in enumerate(rows[header_index + 1:], header_index + 1):
        address = row[columns["address"]]
        serial = positive_integer(row[columns["row"]]) if "row" in columns else None
        if "row" in columns and serial is None:
            continue
        if not address or split_quantity_header(address) or not any(char.isalpha() for char in address[0:600]):
            continue
        quantity = positive_integer(row[columns["quantity"]]) if "quantity" in columns else None
        name = row[columns["consignee_name"]] if "consignee_name" in columns else None
        days = positive_integer(row[columns["delivery_days"]]) if "delivery_days" in columns else None
        excerpt = " | ".join(cell for cell in row if cell)[:750]
        details = {
            "row": serial, "consignee_name": name if official_value(name) else None,
            "delivery_days": days, "excerpt": excerpt,
            "table_bounds": table_bounds,
        }
        details.update({key: row[column] for key, column in columns.items() if key.startswith("reported_") and row[column]})
        if "reported_item" in details:
            details["item_description"] = details["reported_item"]
        if "installments" in columns and index + 1 < len(rows):
            schedule = rows[index + 1][columns["installments"]]
            match = re.search(r"/\s*quanti\s*ty\s+((?:[1-9][0-9]{0,7}\s*)+)$", schedule, re.I)
            if match:
                installments = [int(part) for part in match[1].split()]
                details["installment_quantities"] = installments
                quantity = sum(installments)
                details["excerpt"] = (excerpt + " | " + schedule)[:750]
        if "service_quantity" in columns:
            details["quantity_kind"] = "service_equipment"
        results.append(delivery_record(address, location, quantity, **details))
    return results


def pdf_text_lines(page, text_page):
    return [
        (line["bbox"], normalized_cell("".join(span["text"] for span in line["spans"])))
        for block in page.get_text("dict", textpage=text_page, flags=0)["blocks"]
        for line in block.get("lines", [])
    ]


def coordinate_fields(lines, found_keys):
    """Find same-baseline buyer cells in unruled forms and scanned pages."""
    by_left_edge = sorted(lines, key=lambda line: line[0][0])
    for box, label in lines:
        label = label_text(label)
        for key in LAYOUT_FIELD_KEYS:
            match = FIELD_LABELS[key].fullmatch(label)
            if key in found_keys or not match or match[1]:
                continue
            value = next((text for other, text in by_left_edge
                          if other[0] - box[2] >= 7 and abs(other[3] - box[3]) <= 4), "")
            if (official_value(value) and not (key == "consignee" and split_quantity_header(value))
                    and not any(pattern.fullmatch(value) for pattern in FIELD_LABELS.values())):
                yield key, label, value


def coordinate_delivery(lines, location):
    """Recover left-aligned address tables with explicit serial and quantity columns."""
    for address_box, label in lines:
        if not re.fullmatch(r"(?:(?:consignee|delivery) )?address|delivery location", label_text(label), re.I):
            continue
        header = sorted(((box, text) for box, text in lines if abs(box[3] - address_box[3]) <= 5),
                        key=lambda cell: cell[0][0])
        columns = delivery_header([label for _, label in header])
        if "row" not in columns or "quantity" not in columns:
            continue
        edges = [box[0] - 6 for box, _ in header]
        edges.append(float("inf"))
        top = max(box[3] for box, _ in header)
        serial_x1, serial_x2 = edges[columns["row"]:columns["row"] + 2]
        anchors = sorted(
            box[3] for box, value in lines
            if serial_x1 <= box[0] < serial_x2 and box[3] > top and positive_integer(value)
        )
        rows = [[label for _, label in header]]
        for index, anchor in enumerate(anchors):
            next_anchor = anchors[index + 1] if index + 1 < len(anchors) else anchor + 50
            cells = []
            for column, left in enumerate(edges[:-1]):
                right = edges[column + 1]
                matches = [(box, value) for box, value in lines
                           if left <= box[0] < right and anchor - 5 <= box[3] < min(anchor + 50, next_anchor - 5)]
                if column in (columns["row"], columns["quantity"], columns.get("delivery_days")):
                    matches = [(box, value) for box, value in matches if abs(box[3] - anchor) <= 5]
                cells.append(" ".join(value for _, value in sorted(matches, key=lambda entry: entry[0][3])))
            rows.append(cells)
        results = geometry_delivery(rows, location)
        if results:
            return results
    return []


def site_details_delivery(rows, location, table_bounds=None):
    """Recover multi-hospital allocation matrices from explicit Site Details tables."""
    if len(rows) < 2:
        return []
    header = rows[0]
    labels = [label_text(cell).casefold() for cell in header]
    if not labels or not re.fullmatch(r"s[ .]*(?:n[ .]*o|r|n)\.?", labels[0]):
        return []
    desc_col = next((i for i, lbl in enumerate(labels)
                     if re.fullmatch(r"(?:brief )?description of (?:goods|item)|item description", lbl)), None)
    total_col = next((i for i in range(len(labels) - 1, 0, -1) if labels[i] == "total"), None)
    if desc_col is None or total_col is None or total_col <= desc_col + 2:
        return []
    site_cols = [(i, header[i]) for i in range(desc_col + 1, total_col) if official_value(header[i])]
    if len(site_cols) < 2:
        return []
    first_site_col = site_cols[0][0]
    results = []
    for row in rows[1:]:
        if len(row) <= total_col:
            continue
        serial = positive_integer(row[0])
        total = positive_integer(row[total_col])
        if serial is None or total is None:
            continue
        quantities = []
        valid = True
        for col_idx, _ in site_cols:
            cell = row[col_idx]
            if re.fullmatch(r"[0-9]{1,7}", cell):
                quantities.append(int(cell))
            else:
                valid = False
                break
        if not valid or sum(quantities) != total:
            continue
        desc_parts = [cell for cell in row[desc_col:first_site_col] if cell]
        item_desc = " ".join(desc_parts) or None
        for (_, site_name), qty in zip(site_cols, quantities):
            if qty <= 0:
                continue
            excerpt = f"{item_desc or 'Site allocation'} | {site_name}: {qty} | Total: {total}"
            results.append(delivery_record(
                site_name, location, qty,
                row=serial, consignee_name=site_name,
                item_description=item_desc, item_declared_quantity=total,
                excerpt=excerpt, table_bounds=table_bounds,
            ))
    return results


@measure("pdf_layout_and_consignee_extraction")
def pdf_layout(page, text_page, location, used_ocr, *, gem_cover=False, site_details=False):
    values, destinations = [], []
    if not used_ocr and (paths := page.get_drawings()):
        for table in page.find_tables(paths=paths).tables:
            rows = [[normalized_cell(cell) for cell in row] for row in table.extract()]
            if table.col_count == 2:
                for label, value in rows:
                    label = label_text(label)
                    # GeM uses the whole bordered cell for its line-item list, which can span several text lines.
                    if gem_cover and GEM_PURCHASE_LABEL.fullmatch(label) and value:
                        values.append(("gem_purchase_items", label, value))
                        continue
                    if not official_value(value):
                        continue
                    for key in LAYOUT_FIELD_KEYS:
                        match = FIELD_LABELS[key].fullmatch(label)
                        if match and not match[1]:
                            values.append((key, label, value))
            bounds = [round(position, 1) for position in table.bbox]
            found = geometry_delivery(rows, location, bounds)
            if not found and site_details:
                found = site_details_delivery(rows, location, bounds)
            destinations.extend(found)
    lines = pdf_text_lines(page, text_page)
    values.extend(coordinate_fields(lines, {key for key, _, _ in values}))
    if not destinations:
        destinations = coordinate_delivery(lines, location)
    return values, destinations, lines


def gem_item_name(value):
    value = GEM_HEADING_QUANTITY.sub("", value.casefold())
    return " ".join(re.sub(r"\s*\(\s*q\d+\s*\)\s*$", "", value).split())


def split_quantity_header(value):
    return value.strip().casefold() in {"q", "qu", "qua", "quan", "quant", "quanti", "tity", "ntity", "ty", "quantity", "qty"}


SERIAL_HEADER = re.compile(r"s[ .]*(?:n[ .]*o|r|l)?\.?", re.I)
NON_ADDRESS_HEADING = re.compile(
    r"^(?:qualification criteria|eligibility criteria|technical specifications?|delivery period|delivery days|"
    r"delivery schedule|warranty(?: period)?|cmc(?: period)?|remarks?|unit|rate|amount|total|quantity|qty)$",
    re.I,
)
NON_ADDRESS_CONTINUATION = re.compile(
    r"^(?:\d+[.)]\s+|section\s+[a-z0-9]+\b|chapter\b|part\b|annexure\b|note\s*:|disclaimer\b|buyer\s+added\b)",
    re.I,
)
ADDRESS_CONTINUATION_SIGNAL = re.compile(
    r"\b(?:[1-9]\d{5}|road|rd|street|st|lane|marg|nagar|colony|sector|phase|block|ward|campus|hospital|medical|"
    r"college|institute|clinic|centre|center|health|store|warehouse|dist(?:rict|t)?|tehsil|taluka|village|city|town|"
    r"pin|p\.?o\.?|ut|state|pradesh|kashmir|punjab|haryana|uttarakhand|chandigarh|gujarat|maharashtra|rajasthan|"
    r"karnataka|kerala|assam|bihar|odisha|bengal|nadu|telangana|chhattisgarh|jharkhand|delhi|doda|mahesana|mehsana|kanpur)\b",
    re.I,
)


def consignee_block_value(lines, index):
    """Collect a standalone multi-line consignee/delivery address block while skipping TOC numbers and headers."""
    first = lines[index + 1].strip() if index + 1 < len(lines) else ""
    if (not official_value(first) or split_quantity_header(first)
            or SERIAL_HEADER.fullmatch(first) or NON_ADDRESS_HEADING.fullmatch(first)
            or not any(ch.isalpha() for ch in first)):
        return ""
    parts = [first]
    for offset in range(2, 5):
        if index + offset >= len(lines):
            break
        nxt = lines[index + offset].strip()
        if (not official_value(nxt) or split_quantity_header(nxt) or SERIAL_HEADER.fullmatch(nxt)
                or NON_ADDRESS_HEADING.fullmatch(nxt)
                or NON_ADDRESS_CONTINUATION.match(nxt) or ITEM_FIELD.fullmatch(label_text(nxt))
                or any(p.fullmatch(label_text(nxt)) for p in FIELD_LABELS.values())):
            break
        if not (parts[-1].endswith(",") or ADDRESS_CONTINUATION_SIGNAL.search(nxt)):
            break
        joined = "".join((p + " ") if p.endswith(",") else (p + ", ") for p in parts) + nxt
        if len(joined) > 250:
            break
        parts.append(nxt)
    return "".join((p + " ") if p.endswith(",") else (p + ", ") for p in parts[:-1]) + parts[-1]


@dataclass
class GeMDeliveryContext:
    title: tuple[int, float, float, str, int | None] | None = None
    section: tuple[int, str, int | None] | None = None
    schedule: tuple[int, float, tuple[int, str, int | None]] | None = None
    table_page: int = 0
    last_row: int = 0


def bind_gem_delivery_items(lines, destinations, items, index, page_height, context):
    """Link an explicit item section to its consignee schedule, including adjacent table pages."""
    events = []
    previous = None
    for box, label in sorted(lines, key=lambda line: (line[0][3], line[0][0])):
        if box[0] > 65:
            continue
        english = label_text(label)
        name = gem_item_name(english)
        if name not in items and previous:
            previous_box, previous_text = previous
            if abs(previous_box[0] - box[0]) <= 5 and 5 <= box[3] - previous_box[3] <= 18:
                combined = f"{previous_text} {english}"
                if gem_item_name(combined) in items:
                    english, name = combined, gem_item_name(combined)
        if name in items:
            quantity = GEM_HEADING_QUANTITY.search(english)
            events.append((box[3], "item", (items[name], int(quantity[1]) if quantity else None)))
        elif english.casefold() == "technical specifications":
            events.append((box[3], "specification", None))
        elif english.casefold() == "consignees/reporting officer and quantity":
            events.append((box[3], "consignees", None))
        previous = (box, label_text(label))
    for destination in destinations:
        if bounds := destination.get("table_bounds"):
            events.append((bounds[1], "table", destination))

    for y, event, value in sorted(events, key=lambda item: item[0]):
        if event == "item":
            context.title = (index, y, page_height, *value)
            context.section = None
            context.schedule = None
        elif event == "specification":
            context.section = None
            context.schedule = None
            if context.title:
                title_page, title_y, title_height, description, quantity = context.title
                if (title_page == index and y - title_y <= 90) or (
                        title_page == index - 1 and title_height - title_y <= 100 and y <= 140):
                    context.section = (title_page, description, quantity)
            context.title = None
        elif event == "consignees":
            context.schedule = (index, y, context.section) if context.section else None
            context.section = None
            context.table_page = index
            context.last_row = 0
        elif context.schedule and value.get("quantity_kind") != "service_equipment":
            heading_page, heading_y, (item_page, description, declared_quantity) = context.schedule
            same_table = heading_page == index and y - heading_y <= 45
            adjacent_table = heading_page < index and index - context.table_page <= 1 and y <= 100
            if not (same_table or adjacent_table) or value.get("row") != context.last_row + 1:
                context.schedule = None
                continue
            if value.get("item_description") and gem_item_name(value["item_description"]) != gem_item_name(description):
                context.schedule = None
                continue
            value["item_description"] = description
            value["item_location"] = f"Page {item_page}"
            value["item_declared_quantity"] = declared_quantity
            value["excerpt"] = (description + " | " + value["excerpt"])[:750]
            context.table_page = index
            context.last_row = value["row"]


@measure("consignee_extraction")
def consignee_rows(lines):
    # GeM renders its delivery schedule as serial, recipient, PIN/address, quantity, days.
    for index, line in enumerate(lines):
        if not re.search(r"Consignees/Reporting Officer and Quantity\s*$", line, re.I):
            continue
        head = lines[index + 1:index + 22]
        if not any("Address" in part for part in head) or not any("Quantity" in part for part in head):
            continue
        row_start = next((i for i, part in enumerate(head) if part == "1"), None)
        if row_start is None:
            continue
        row = lines[index + 1 + row_start:]
        serial = 1
        while row and row[0] == str(serial):
            pin = next((i for i, part in enumerate(row[1:9], 1) if re.match(r"^[1-9]\d{5}\b", part)), None)
            if pin is None:
                break
            end = next((i for i in range(pin + 1, min(len(row)-1, pin + 12))
                        if re.fullmatch(r"[1-9]\d{0,7}", row[i]) and re.fullmatch(r"\d{1,4}", row[i+1])), None)
            if end is None:
                break
            yield " ".join(row[pin:end]), int(row[end])
            row, serial = row[end+2:], serial+1


def extract_sections(sections, notes, *, layout_fields=None, layout_destinations=None):
    items, fields, excerpts, purchase_lines = [], {}, {}, []
    package_signals = []
    seen_packages = set()
    notes = list(notes)
    layout_fields = layout_fields or {}
    destinations = list(layout_destinations or ())
    geometry_pages = {destination["location"] for destination in destinations}

    def record_purchase(description, location):
        purchase_lines.append(description)
        suggestion = item_suggestion(description, location)
        if suggestion and suggestion not in items:
            items.append(suggestion)

    def record_field(key, value, location, label):
        if (not official_value(value) or (key == "consignee" and split_quantity_header(value))
                or (key in DATE_FIELDS and not DATE_VALUE.fullmatch(value))):
            if key == "revised_deadline" and official_value(value):
                notes.append("The published revised submission deadline could not be read as a date.")
            return
        if key in fields and fields[key]["value"].casefold() != value.casefold():
            if key not in {"consignee", "consignee_name"}:
                notes.append(f"Conflicting values for {key} in the same document.")
            return
        fields.setdefault(key, {"value": value, "location": location})
        excerpts.setdefault(key, f"{label.split(':')[0]}: {value}")

    for location, text in sections:
        lines = [clean_line(line) for line in text.splitlines() if clean_line(line)]
        page_fields = layout_fields.get(location, [])
        geometry_keys = {key for key, _, _ in page_fields}
        for key, label, value in page_fields:
            if key == "gem_purchase_items":
                for description in GEM_ITEM_SEPARATOR.split(value):
                    record_purchase(description, location)
            else:
                record_field(key, value, location, label)
        skip_suggestions = False
        page_labels = {}
        for index, line in enumerate(lines):
            label = label_text(line)
            if re.search(r"(?:searched strings|search results).*GeMARPTS|GeMARPTS.*(?:search result|suggest)", label, re.I):
                skip_suggestions = True
            if re.match(r"(?:Item Details|Bid Details|Technical Specifications)\s*$", label, re.I):
                skip_suggestions = False
            if skip_suggestions:
                continue
            if index < 120:
                for package_type in detect_equipment_package(label):
                    if package_type not in seen_packages:
                        seen_packages.add(package_type)
                        package_signals.append({
                            "package_type": package_type,
                            "location": location,
                            "excerpt": label[:200],
                            "requires_document_verification": True,
                        })
            following = lines[index + 1] if index + 1 < len(lines) else ""
            field = ITEM_FIELD.fullmatch(label)
            if field and not ("gem_purchase_items" in geometry_keys and GEM_PURCHASE_LABEL.fullmatch(label)):
                record_purchase((field[1] or field[2] or following).strip(), location)
            if re.fullmatch("Total Quantity", label, re.I) and re.fullmatch(r"[1-9]\d{0,7}", following):
                fields.setdefault("total_quantity", {"value": following, "location": location})
            for key, pattern in FIELD_LABELS.items():
                if key in geometry_keys:
                    continue
                match = pattern.fullmatch(label)
                if match is None:
                    continue
                if key in {"consignee", "consignee_name"} and location in geometry_pages and not match[1]:
                    continue
                value = match[1].strip() if match[1] else (
                    consignee_block_value(lines, index) if key == "consignee" else following.strip()
                )
                if key == "consignee" and (
                    split_quantity_header(value) or SERIAL_HEADER.fullmatch(value) or not any(ch.isalpha() for ch in value)
                ):
                    continue
                if key == "bid_reference" and not re.fullmatch(r"(?:GEM/\d{4}/[BR]/\d{1,18}|[A-Za-z0-9_-]{4,70})", value, re.I):
                    continue
                if not official_value(value) or any(p.fullmatch(label_text(value)) for p in FIELD_LABELS.values()):
                    continue
                record_field(key, value, location, label)
                page_labels.setdefault(key, []).append((index, value, f"{label.split(':')[0]}: {value}"))
        named = page_labels.get("consignee_name", [])
        last_address = -1
        for index, address, excerpt in page_labels.get("consignee", []):
            adjacent_names = [value for line, value, _ in named if last_address < line < index and index - line <= 3]
            if len(named) == len(page_labels["consignee"]) == 1:
                adjacent_names = [named[0][1]]
            name = adjacent_names[0] if len(adjacent_names) == 1 else None
            if not any(destination["address"].casefold() == address.casefold() for destination in destinations):
                destinations.append(delivery_record(address, location, consignee_name=name, excerpt=excerpt))
            last_address = index
        if location not in geometry_pages:
            for address, quantity in consignee_rows(lines):
                if not any(d["location"] == location and d["address"] == address for d in destinations):
                    destinations.append(delivery_record(address, location, quantity))
    for buyer_key in ("buyer_name", "organization"):
        if buyer_key in fields:
            fields["buyer"] = fields[buyer_key]
            excerpts["buyer"] = excerpts[buyer_key]
            break
    bid_reference = fields.get("bid_reference", {}).get("value", "")
    if not destinations and GEM_REFERENCE.fullmatch(bid_reference) and "/B/" in bid_reference:
        terms = [(location, match) for location, value in sections[:12]
                 for match in GEM_DELIVERY_TERMS.finditer(normalized_cell(value))]
        if len(terms) == 1:
            location, match = terms[0]
            address = match[2].strip()
            if official_value(address):
                destinations.append(delivery_record(address, location, delivery_days=int(match[1]), excerpt=match[0]))
    if not destinations:
        clauses = [(location, match) for location, value in sections
                   for match in SCC_DELIVERY_DESTINATION.finditer(normalized_cell(value))]
        if len(clauses) == 1:
            location, match = clauses[0]
            address = match[1].strip()
            if official_value(address):
                destinations.append(delivery_record(address, location, excerpt=match[0]))
    if not destinations:
        supply_clauses = [(location, match) for location, value in sections
                          for match in CONTRACTUAL_SUPPLY_DESTINATION.finditer(normalized_cell(value))]
        unique_jurisdictions = {}
        for location, match in supply_clauses:
            address = match[1].strip()
            if official_value(address):
                unique_jurisdictions.setdefault(address.casefold(), (location, address, match[0]))
        if len(unique_jurisdictions) == 1:
            location, address, excerpt = next(iter(unique_jurisdictions.values()))
            destinations.append(delivery_record(address, location, excerpt=excerpt))
    if not destinations:
        for location, value in sections:
            for address, excerpt in extract_consignee_site_table(value):
                destinations.append(delivery_record(address, location, excerpt=excerpt))
    if len(purchase_lines) == len(items) == len(destinations) == 1 and (consignee := fields.get("consignee")):
        destination = destinations[0]
        if (not destination.get("item_description") and destination.get("quantity_kind") != "service_equipment"
                and consignee["value"] == destination["address"]
                and consignee["location"] == destination["location"] == items[0]["location"]
                and not re.search(r"[,;+\n]|\b(?:package|accessories|along with|and|with)\b", purchase_lines[0], re.I)):
            destination["item_description"] = items[0]["description"]
    # A delivery schedule independently confirms the quantity of the only purchase category.
    if (len(purchase_lines) == 1 and len(items) == 1 and "total_quantity" in fields
            and destinations and len(destinations) <= 100):
        total = int(fields["total_quantity"]["value"])
        if (all(d["quantity"] is not None and d.get("quantity_kind") != "service_equipment"
                and (not d.get("reported_item") or equipment_category(d["reported_item"]) == items[0]["category"])
                for d in destinations)
                and sum(d["quantity"] for d in destinations) == total):
            items[0]["quantity"] = total
            for destination in destinations:
                destination["item_description"] = destination.get("reported_item") or items[0]["description"]
    for item in items:
        if item["quantity"] is not None:
            continue
        linked = [destination for destination in destinations if destination.get("item_description") == item["description"]]
        declared = {destination["item_declared_quantity"] for destination in linked if destination.get("item_declared_quantity")}
        if len(declared) == 1 and all(destination["quantity"] is not None for destination in linked):
            quantity = declared.pop()
            if sum(destination["quantity"] for destination in linked) <= quantity:
                item["quantity"] = quantity
        elif len(declared) > 1 and all(destination["quantity"] is not None and destination.get("item_declared_quantity")
                                     for destination in linked):
            allocations = {}
            for destination in linked:
                scope = destination["item_location"], destination["item_declared_quantity"]
                allocations[scope] = allocations.get(scope, 0) + destination["quantity"]
            if all(allocated == declared_quantity for (_, declared_quantity), allocated in allocations.items()):
                item["quantity"] = sum(allocations.values())
    if len(destinations) > 100:
        notes.append("Delivery evidence review was capped at 100 rows.")
    if not any(len(text.strip()) >= 20 for _, text in sections):
        notes.append("No readable notice text was found. Check the original and OCR configuration.")
    return {"items": items[:100], "fields": fields, "field_excerpts": excerpts, "destinations": destinations[:100],
            "notes": list(dict.fromkeys(notes))[:12], "parser_version": PARSER_VERSION,
            "package_signals": package_signals}
