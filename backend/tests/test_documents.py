from hashlib import sha256
from datetime import datetime, timedelta
from io import BytesIO
import re
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from openpyxl import Workbook, load_workbook
import pymupdf
import pytest
from sqlalchemy import text

from critical_app.database import database_engine
from critical_app.document_extract import MAX_ROWS, PARSER_VERSION, doc_findings, equipment_category, extract_document
from tests.test_foundation import client, migrate, test_schema


@pytest.mark.parametrize(("description", "expected"), [
    ("ICU Ventilator (V2)", "VENTILATORS"),
    ("Biphasic Defibrillator", "DEFIBRILLATORS"),
    ("Multiparameter Patient Monitor", "PATIENT_MONITORS"),
    ("Mobile C-Arm Machine", "C_ARM"),
    ("Volumetric Infusion Pump", "INFUSION_PUMPS"),
    ("Volumetric Infusion Pump with Fluid Warmer", "INFUSION_PUMPS"),
    ("AED Automated External Defibrillator Machine with LCD Display", "DEFIBRILLATORS"),
    ("Syringe Pump", "INFUSION_PUMPS"),
    ("Central Monitoring System", None),
    ("Central Monitoring Station", None),
    ("Defibrillator Trainer with LCD Display", None),
    ("Implantable Cardioverter Defibrillator", None),
    ("Fluid Warmer for Infusion", None),
    ("C-arm compatible OT table", None),
    ("C-arm detector", None),
    ("CMC for Ventilator", None),
    ("ICU charting and centralized monitoring", None),
    ("Disposable syringe", None),
    ("Industrial infusion pump", None),
])
def test_complete_device_match(description, expected):
    assert equipment_category(description) == expected


def make_pdf():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 50), "Bid Number: GEM/2026/B/7000000")
        page.insert_text((40, 80), "Bid End Date/Time: 29-11-2026 18:30")
        page.insert_text((40, 110), "Item Category: ICU Ventilator (V2)")
        page.insert_text((40, 140), "Suggested Item Category: Mobile C-Arm Machine")
        page.insert_text((40, 170), "Item Category: Syringe Pump")
        return pdf.tobytes()


def test_pdf_and_csv_use_explicit_purchase_fields():
    pdf = extract_document(make_pdf(), "pdf")
    assert [item["category"] for item in pdf["items"]] == ["VENTILATORS", "INFUSION_PUMPS"]
    assert pdf["fields"]["submission_deadline"] == {"value": "29-11-2026 18:30", "location": "Page 1"}
    csv = extract_document(
        b"Item Description,Quantity\nMultiparameter Patient Monitor,3\nSyringe Pump,2\nC-arm compatible OT table,1\n",
        "csv",
    )
    assert [(item["category"], item["quantity"]) for item in csv["items"]] == [
        ("PATIENT_MONITORS", 3), ("INFUSION_PUMPS", 2),
    ]


def test_spreadsheet_reports_which_content_was_capped():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Item Description", "Quantity"])
    for row in range(2, 103):
        sheet.append(["Syringe Pump", row])
    sheet.cell(row=2, column=25, value="Beyond the reviewed columns")
    for _ in range(12):
        workbook.create_sheet()
    content = BytesIO()
    workbook.save(content)

    findings = extract_document(content.getvalue(), "xlsx")

    assert len(findings["items"]) == 100
    assert findings["notes"] == [
        "Results were capped at 100 matched items.",
        "Review was capped at 12 worksheets.",
        "Review was capped at 24 columns.",
    ]
    csv_header = b"Item Description,Quantity\n"
    complete = extract_document(csv_header + b"Excluded,1\n" * 1_999, "csv")
    capped = extract_document(csv_header + b"Excluded,1\n" * 2_000, "csv")
    assert complete["notes"] == []
    assert complete["sheet_coverage"]["complete"] is True
    assert complete["sheet_coverage"]["resumable"] is False
    assert capped["notes"] == ["Review was capped at 2,000 rows."]
    assert capped["sheet_coverage"]["resumable"] is True
    assert capped["sheet_coverage"]["limits_reached"]["rows"] is True
    assert capped["sheet_coverage"]["next_cursor"] == {"sheet_index": 1, "sheet_name": "CSV", "row": 2001}


def test_spreadsheet_13th_worksheet_coverage_and_resumable_continuation():
    workbook = Workbook()
    first = workbook.active
    first.title = "Sheet1"
    first.append(["Item Description", "Quantity"])
    first.append(["Syringe Pump", 2])
    for index in range(2, 13):
        ws = workbook.create_sheet(title=f"Sheet{index}")
        ws.append(["Item Description", "Quantity"])
        ws.append(["Office Chair", 5])
    thirteenth = workbook.create_sheet(title="Sheet13")
    thirteenth.append(["Item Description", "Quantity"])
    thirteenth.append(["ICU Ventilator (V2)", 4])
    content = BytesIO()
    workbook.save(content)
    blob = content.getvalue()

    saved = {}

    def save_cp(record):
        saved[record["sheet_index"]] = record

    first_pass = extract_document(blob, "xlsx", checkpoints={}, save_checkpoint=save_cp)
    assert len(saved) == 12
    assert [(i["category"], i["quantity"], i["location"]) for i in first_pass["items"]] == [
        ("INFUSION_PUMPS", 2, "Sheet1, row 2"),
    ]
    assert first_pass["notes"] == ["Review was capped at 12 worksheets."]
    cov1 = first_pass["sheet_coverage"]
    assert cov1["total_sheets"] == 13
    assert cov1["completed_sheet_count"] == 12
    assert cov1["omitted_sheets"] == [{"sheet_index": 13, "sheet_name": "Sheet13"}]
    assert cov1["limits_reached"]["worksheets"] is True
    assert cov1["resumable"] is True
    assert cov1["complete"] is False
    assert cov1["next_cursor"] == {"sheet_index": 13, "sheet_name": "Sheet13", "row": 1}

    second_pass = extract_document(blob, "xlsx", checkpoints=saved, save_checkpoint=save_cp)
    assert len(saved) == 13
    assert [(i["category"], i["quantity"], i["location"]) for i in second_pass["items"]] == [
        ("INFUSION_PUMPS", 2, "Sheet1, row 2"),
        ("VENTILATORS", 4, "Sheet13, row 2"),
    ]
    assert second_pass["notes"] == []
    cov2 = second_pass["sheet_coverage"]
    assert cov2["total_sheets"] == 13
    assert cov2["completed_sheet_count"] == 13
    assert cov2["omitted_sheets"] == []
    assert cov2["limits_reached"]["worksheets"] is False
    assert cov2["resumable"] is False
    assert cov2["complete"] is True
    assert cov2["next_cursor"] is None


def test_spreadsheet_row_budget_continuation_without_duplicates():
    lines = ["Item Description,Quantity", "Syringe Pump,2"]
    lines.extend(["Excluded Item,1"] * 2_047)
    lines.append("Biphasic Defibrillator,3")
    blob = ("\n".join(lines) + "\n").encode("utf-8")

    saved = {}

    def save_cp(record):
        saved[record["sheet_index"]] = record

    first_pass = extract_document(blob, "csv", checkpoints={}, save_checkpoint=save_cp)
    assert saved[1]["status"] == "partial"
    assert saved[1]["last_row"] == 2000
    assert [(i["category"], i["quantity"]) for i in first_pass["items"]] == [("INFUSION_PUMPS", 2)]
    assert first_pass["sheet_coverage"]["resumable"] is True
    assert first_pass["sheet_coverage"]["next_cursor"] == {"sheet_index": 1, "sheet_name": "CSV", "row": 2001}

    second_pass = extract_document(blob, "csv", checkpoints=saved, save_checkpoint=save_cp)
    assert saved[1]["status"] == "complete"
    assert saved[1]["last_row"] == 2050
    assert [(i["category"], i["quantity"], i["location"]) for i in second_pass["items"]] == [
        ("INFUSION_PUMPS", 2, "CSV, row 2"),
        ("DEFIBRILLATORS", 3, "CSV, row 2050"),
    ]
    assert second_pass["notes"] == []
    assert second_pass["sheet_coverage"]["complete"] is True
    assert second_pass["sheet_coverage"]["resumable"] is False
    assert second_pass["sheet_coverage"]["next_cursor"] is None


def test_spreadsheet_exact_row_boundary_omits_next_sheet_with_row_limit():
    workbook = Workbook()
    first = workbook.active
    first.title = "Sheet1"
    first.append(["Item Description", "Quantity"])
    first.append(["Syringe Pump", 2])
    for _ in range(MAX_ROWS - 2):
        first.append(["Excluded Item", 1])
    second = workbook.create_sheet(title="Sheet2")
    second.append(["Item Description", "Quantity"])
    second.append(["ICU Ventilator (V2)", 3])
    content = BytesIO()
    workbook.save(content)
    blob = content.getvalue()

    saved = {}

    def save_cp(record):
        saved[record["sheet_index"]] = record

    first_pass = extract_document(blob, "xlsx", checkpoints={}, save_checkpoint=save_cp)
    assert first_pass["parser_version"] == PARSER_VERSION
    assert f"Review was capped at {MAX_ROWS:,} rows." in first_pass["notes"]
    cov1 = first_pass["sheet_coverage"]
    assert cov1["limits_reached"]["rows"] is True
    assert cov1["complete"] is False
    assert cov1["resumable"] is True
    assert cov1["omitted_sheets"] == [{"sheet_index": 2, "sheet_name": "Sheet2"}]
    assert cov1["next_cursor"] == {"sheet_index": 2, "sheet_name": "Sheet2", "row": 1}

    second_pass = extract_document(blob, "xlsx", checkpoints=saved, save_checkpoint=save_cp)
    assert [(i["category"], i["quantity"], i["location"]) for i in second_pass["items"]] == [
        ("INFUSION_PUMPS", 2, "Sheet1, row 2"),
        ("VENTILATORS", 3, "Sheet2, row 2"),
    ]
    assert second_pass["notes"] == []
    cov2 = second_pass["sheet_coverage"]
    assert cov2["limits_reached"]["rows"] is False
    assert cov2["complete"] is True
    assert cov2["resumable"] is False
    assert cov2["omitted_sheets"] == []
    assert cov2["next_cursor"] is None


def test_xlsx_without_declared_column_count_marks_coverage_incomplete():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(["Item Description", "Quantity"])
    sheet.append(["Syringe Pump", 2])
    raw = BytesIO()
    workbook.save(raw)

    stripped = BytesIO()
    with ZipFile(BytesIO(raw.getvalue()), "r") as zin, ZipFile(stripped, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                xml = re.sub(rb"<dimension\b[^>]*/>", b"", data)
                data = xml
            zout.writestr(item, data)

    findings = extract_document(stripped.getvalue(), "xlsx")
    assert "A worksheet has no declared column count. Later columns may be unread." in findings["notes"]
    cov = findings["sheet_coverage"]
    assert cov["columns_unverified"] is True
    assert cov["complete"] is False
    assert cov["resumable"] is False
    assert cov["sheets_inspected"][0]["columns_unverified"] is True


def test_manual_import_is_idempotent_and_preserves_deadline_uncertainty(test_schema, client, monkeypatch, tmp_path):
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    migrate()
    with database_engine().begin() as connection:
        connection.execute(text("INSERT INTO sources(key,name,url) VALUES ('manual','Manual','https://example.invalid')"))
        tender_id = connection.scalar(text("""
            INSERT INTO tenders(identity_namespace,official_id,title,source_key,url)
            VALUES ('manual','new-bid','An equipment notice','manual','https://example.invalid/item') RETURNING id
        """))
    base = f"/tenders/{tender_id}"
    assert client.post(base + "/review", json={"decision": "confirm", "note": "Reviewed"}).status_code == 409
    pdf = make_pdf()
    headers = {"content-type": "application/octet-stream", "x-document-name": "notice.pdf"}
    assert client.post(base + "/documents", headers={**headers, "Origin": "https://external.invalid"},
                       content=pdf).status_code == 403
    first = client.post(base + "/documents", headers=headers, content=pdf)
    second = client.post(base + "/documents", headers=headers, content=pdf)
    assert first.status_code == second.status_code == 200
    record = first.json()
    assert record["id"] == second.json()["id"]
    assert record["provenance"] == "manual_upload"
    digest = sha256(pdf).hexdigest()
    assert (tmp_path / "documents" / digest[:2] / digest).read_bytes() == pdf
    assert client.get(f'/documents/{record["id"]}/download').content == pdf
    original = tmp_path / "documents" / digest[:2] / digest
    original.write_bytes(b"Damaged original")
    assert client.get(f'/documents/{record["id"]}/download').status_code == 404
    original.write_bytes(pdf)
    other_folder = tmp_path / "relocated"
    original.parent.rename(other_folder)
    original.parent.symlink_to(other_folder, target_is_directory=True)
    assert client.get(f'/documents/{record["id"]}/download').status_code == 404
    original.parent.unlink()
    other_folder.rename(original.parent)
    selected = client.get(base + "/evidence").json()["items"][0]["id"]
    assert client.post(base + "/review", json={"decision": "confirm", "note": "Review",
                       "item_ids": [selected, "9223372036854775808"]}).status_code == 409
    assert client.post(base + "/review", json={"decision": "confirm", "note": "Item label checked",
                       "item_ids": [selected]}).status_code == 200
    evidence = client.get(base + "/evidence").json()
    assert evidence["review_decisions"][0]["decision"] == "confirm"
    assert len(evidence["documents"]) == 1
    assert evidence["items"][0]["classification"] == "confirmed"
    assert evidence["items"][1]["classification"] == "review"
    assert client.get("/overview").json()["counts"]["active"] == 0

    deadline = (datetime.now(ZoneInfo("Asia/Kolkata")) + timedelta(days=5)).date().isoformat()
    verification = {"status": "open", "source_url": "https://example.invalid/item",
                    "notes": "Official submission and consignee checked.", "region_key": "punjab",
                    "buyer": "Government buyer", "consignee": "Example hospital",
                    "official_reference": "gem/2026/b/7000000", "deadline_date": deadline}
    assert client.post(base + "/verification", json={**verification,
                       "source_url": "https://unknown.invalid/item"}).status_code == 422
    assert client.post(base + "/verification", json=verification).status_code == 200
    data = client.get("/overview").json()
    assert data["counts"]["active"] == 0 and data["tenders"][0]["deadline"] is None
    assert data["tenders"][0]["deadline_date"] == deadline
    assert client.post(base + "/verification", json={**verification, "deadline_time": "17:30"}).status_code == 200
    data = client.get("/overview").json()
    assert data["counts"]["active"] == 1
    assert data["tenders"][0]["id"] == "GEM/2026/B/7000000"
    assert data["tenders"][0]["category"] == "Ventilators"
    assert len(client.get(base + "/evidence").json()["verifications"]) == 2
    assert client.get("/tenders/search", params={"q": "gem/2026/b/7000000"}).json()["ids"] == [str(tender_id)]
    report = client.post("/tenders/export", json={"ids": [str(tender_id)]})
    assert report.status_code == 200
    with BytesIO(report.content) as stream:
        book = load_workbook(stream, read_only=True)
        try:
            row = list(book.active.values)[1]
            assert row[1] == "GEM/2026/B/7000000"
            assert row[6] == "Ventilators"
        finally:
            book.close()
    preserved = {key: value for key, value in verification.items() if key not in {"region_key", "consignee"}}
    assert client.post(base + "/verification", json={**preserved, "deadline_time": "17:30"}).status_code == 200
    assert client.get("/overview").json()["counts"]["active"] == 1
    correction = {**preserved, "region_key": None, "consignee": "Hospital outside these six regions",
                  "deadline_time": "17:30", "notes": "Corrected delivery destination from the official notice."}
    assert client.post(base + "/verification", json=correction).status_code == 200
    current = client.get("/overview").json()
    assert current["counts"]["active"] == 0 and current["tenders"][0]["region"] is None


def test_standalone_offline_import_creates_one_review_candidate(test_schema, client, monkeypatch, tmp_path):
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    migrate()
    headers = {"content-type": "application/octet-stream", "x-document-name": "Local%20notice.pdf"}
    first = client.post("/tenders/import", headers=headers, content=make_pdf())
    assert first.status_code == 200, first.text
    assert first.json()["created"]
    same = client.post("/tenders/import", headers=headers, content=make_pdf())
    # Creation timestamps can affect PDF bytes; its explicit issuer reference still deduplicates.
    assert same.status_code == 200, same.text
    assert same.json()["tender_id"] == first.json()["tender_id"]
    assert not same.json()["created"]
    overview = client.get("/overview").json()
    assert overview["buckets"]["discovered"] == 1
    assert overview["counts"]["active"] == 0
    assert overview["coverage"]["observed_sources"] == 0


def test_pdf_text_and_page_budget_reads_105_pages_without_truncation():
    with pymupdf.open() as pdf:
        for index in range(1, 106):
            page = pdf.new_page()
            if index == 105:
                page.insert_text((40, 50), "Bid Number: GEM/2026/B/7000105")
                page.insert_text((40, 80), "Item Category: Syringe Pump")
            else:
                page.insert_text((40, 50), f"Tender clause page {index} " + ("standard terms " * 5))
        blob = pdf.tobytes()
    findings = extract_document(blob, "pdf", allow_ocr=False)
    assert findings["parser_version"] == PARSER_VERSION
    assert not any("was capped" in note for note in findings["notes"])
    assert findings["fields"]["bid_reference"] == {"value": "GEM/2026/B/7000105", "location": "Page 105"}
    assert [item["category"] for item in findings["items"]] == ["INFUSION_PUMPS"]


def test_legacy_doc_safe_extraction_and_macro_or_encryption_rejection(monkeypatch):
    import subprocess
    from types import SimpleNamespace
    from critical_app import document_extract

    created = subprocess.run(
        ["/usr/bin/textutil", "-convert", "doc", "-format", "txt", "-stdin", "-stdout"],
        input=b"Bid Number: GEM/2026/B/7000999\nItem Category: Syringe Pump\n",
        capture_output=True, timeout=15, check=True,
    )
    ole_doc = created.stdout
    findings = doc_findings(ole_doc)
    assert findings["parser_version"] == PARSER_VERSION
    assert findings["fields"]["bid_reference"]["value"] == "GEM/2026/B/7000999"
    assert [item["category"] for item in findings["items"]] == ["INFUSION_PUMPS"]

    rtf_doc = rb"{\rtf1\ansi Bid Number: GEM/2026/B/7000998\par Item Category: Biphasic Defibrillator\par}"
    rtf_findings = doc_findings(rtf_doc)
    assert rtf_findings["fields"]["bid_reference"]["value"] == "GEM/2026/B/7000998"
    assert [item["category"] for item in rtf_findings["items"]] == ["DEFIBRILLATORS"]

    with pytest.raises(ValueError, match="header does not match"):
        doc_findings(b"<html>not a word document</html>")

    class MacroContainer:
        dirlist = [
            SimpleNamespace(name="Root Entry", etype=5),
            SimpleNamespace(name="WordDocument", etype=2),
            SimpleNamespace(name="Macros", etype=1),
        ]

    monkeypatch.setattr(document_extract.compdoc, "CompDoc", lambda _b: MacroContainer())
    with pytest.raises(ValueError, match="macro project"):
        doc_findings(ole_doc)

    class EncryptedContainer:
        dirlist = [
            SimpleNamespace(name="Root Entry", etype=5),
            SimpleNamespace(name="WordDocument", etype=2),
        ]

        def get_named_stream(self, _name):
            return b"\x00" * 10 + (0x0100).to_bytes(2, "little") + b"\x00" * 20

    monkeypatch.setattr(document_extract.compdoc, "CompDoc", lambda _b: EncryptedContainer())
    with pytest.raises(ValueError, match="encrypted"):
        doc_findings(ole_doc)


def _make_docx_bytes(paragraph_text: str, *, macro: bool = False) -> bytes:
    from html import escape
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{escape(paragraph_text)}</w:t></w:r></w:p></w:body></w:document>",
        )
        if macro:
            z.writestr("word/vbaProject.bin", b"macro-payload")
    return buf.getvalue()


def test_safe_zip_archive_extracts_supported_members_with_provenance():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 50), "Bid Number: GEM/2026/B/9001001")
        page.insert_text((40, 80), "Item Category: Portable Neonatal Ventilator")
        page.insert_text((40, 110), "Consignee Address: 151203, GGSMCH Faridkot, Punjab")
        pdf_bytes = pdf.tobytes()

    csv_bytes = (
        b"Item Description,Quantity\n"
        b"Dual Channel Syringe Infusion Pump with Docking Station,12\n"
        b"Volumetric Infusion Pump with Fluid Warmer,8\n"
        b"Disposable Syringe 50 ml for Syringe Infusion Pump,500\n"
    )
    docx_bytes = _make_docx_bytes("Supply and Installation of ICU & Operating Theatre Equipment on Turnkey basis")
    html_bytes = b"<html><body><p>Item Category: Bi-Phasic Defibrillator</p></body></html>"

    archive_buf = BytesIO()
    with ZipFile(archive_buf, "w") as z:
        z.writestr("notice/bid.pdf", pdf_bytes)
        z.writestr("boq/items.csv", csv_bytes)
        z.writestr("terms/atc.docx", docx_bytes)
        z.writestr("notice/extra.html", html_bytes)
        z.writestr("__MACOSX/._bid.pdf", b"mac-resource-fork")
    zip_bytes = archive_buf.getvalue()
    expected_archive_sha = sha256(zip_bytes).hexdigest()

    findings = extract_document(zip_bytes, "zip", allow_ocr=False)
    assert findings["parser_version"] == PARSER_VERSION
    assert findings["archive"]["archive_sha256"] == expected_archive_sha
    assert findings["archive"]["complete"] is True
    assert findings["document_coverage"]["complete"] is True
    assert findings["fields"]["bid_reference"]["value"] == "GEM/2026/B/9001001"
    assert findings["fields"]["bid_reference"]["location"] == "notice/bid.pdf · Page 1"

    by_desc = {item["description"]: item for item in findings["items"]}
    assert set(by_desc) == {
        "Portable Neonatal Ventilator",
        "Dual Channel Syringe Infusion Pump with Docking Station",
        "Volumetric Infusion Pump with Fluid Warmer",
        "Bi-Phasic Defibrillator",
    }
    assert by_desc["Dual Channel Syringe Infusion Pump with Docking Station"]["pump_subtype"] == "syringe"
    assert by_desc["Volumetric Infusion Pump with Fluid Warmer"]["pump_subtype"] == "volumetric"
    assert by_desc["Portable Neonatal Ventilator"]["archive_sha256"] == expected_archive_sha
    assert by_desc["Portable Neonatal Ventilator"]["member_sha256"] == sha256(pdf_bytes).hexdigest()
    assert by_desc["Portable Neonatal Ventilator"]["member_path"] == "notice/bid.pdf"
    assert len(findings["destinations"]) == 1
    assert findings["destinations"][0]["geography"]["region_key"] == "punjab"
    assert findings["destinations"][0]["archive_sha256"] == expected_archive_sha
    pkg_types = {sig["package_type"] for sig in findings["package_signals"]}
    assert {"icu_package", "ot_package", "turnkey_critical_care"} <= pkg_types
    assert all(sig["requires_document_verification"] is True for sig in findings["package_signals"])
    assert any(m["reason"] == "os_metadata_skipped" for m in findings["archive"]["skipped_members"])


def test_zip_archive_guards_reject_zip_bombs_path_traversal_symlinks_and_macros():
    import stat
    from zipfile import ZIP_DEFLATED, ZipInfo
    from critical_app.document_extract import extract_zip_archive

    # 1. Member count zip-bomb guard
    many_buf = BytesIO()
    with ZipFile(many_buf, "w") as z:
        for i in range(65):
            z.writestr(f"f{i}.csv", b"Item Description,Quantity\nChair,1\n")
    with pytest.raises(ValueError, match="member safety limit"):
        extract_zip_archive(many_buf.getvalue())

    # 2. Uncompressed size / compression ratio zip-bomb guard
    bomb_buf = BytesIO()
    with ZipFile(bomb_buf, "w", compression=ZIP_DEFLATED) as z:
        z.writestr("zeros.csv", b"0" * (2 * 1024 * 1024))
    with pytest.raises(ValueError, match="compression ratio|uncompressed byte"):
        extract_zip_archive(bomb_buf.getvalue())

    # 3. Runtime total uncompressed byte cap guard
    big_buf = BytesIO()
    with ZipFile(big_buf, "w") as z:
        z.writestr("a.csv", b"Item Description,Quantity\n" + (b"Desk,1\n" * 5000))
    with pytest.raises(ValueError, match="uncompressed byte|safety budget"):
        extract_zip_archive(big_buf.getvalue(), max_uncompressed_bytes=1024)

    # 4. Path traversal, absolute path, backslash, duplicate paths, symlink
    for bad_name in ("../escape.pdf", "/etc/passwd", "sub\\win.pdf"):
        bad_buf = BytesIO()
        with ZipFile(bad_buf, "w") as z:
            z.writestr(bad_name, b"Item Description,Quantity\nSyringe Pump,1\n")
        with pytest.raises(ValueError, match="path-traversal"):
            extract_zip_archive(bad_buf.getvalue())

    dup_buf = BytesIO()
    with ZipFile(dup_buf, "w") as z:
        z.writestr("BOQ.csv", b"Item Description,Quantity\nSyringe Pump,1\n")
        z.writestr("boq.csv", b"Item Description,Quantity\nSyringe Pump,2\n")
    with pytest.raises(ValueError, match="duplicate member"):
        extract_zip_archive(dup_buf.getvalue())

    link_buf = BytesIO()
    with ZipFile(link_buf, "w") as z:
        info = ZipInfo("link.pdf")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(info, b"/etc/passwd")
    with pytest.raises(ValueError, match="symbolic link"):
        extract_zip_archive(link_buf.getvalue())

    # 5. Macro/script/nested ZIP members are strictly blocked (zero execution) while safe siblings extract
    nested_zip = BytesIO()
    with ZipFile(nested_zip, "w") as nz:
        nz.writestr("inner.csv", b"Item Description,Quantity\nSyringe Pump,5\n")
    mixed_buf = BytesIO()
    with ZipFile(mixed_buf, "w") as z:
        z.writestr("safe.csv", b"Item Description,Quantity\nSyringe Pump,3\n")
        z.writestr("evil.docm", b"PK\x03\x04macro")
        z.writestr("script.ps1", b"Write-Host hacked")
        z.writestr("macro.docx", _make_docx_bytes("Bid Number: GEM/2026/B/9999999", macro=True))
        z.writestr("nested.zip", nested_zip.getvalue())
    mixed = extract_zip_archive(mixed_buf.getvalue(), allow_ocr=False)
    assert [(i["description"], i["quantity"]) for i in mixed["items"]] == [("Syringe Pump", 3)]
    assert mixed["archive"]["complete"] is False
    assert mixed["document_coverage"]["complete"] is False
    reasons = {m["path"]: m["reason"] for m in mixed["archive"]["skipped_members"]}
    assert reasons == {
        "evil.docm": "macro_or_script_blocked",
        "script.ps1": "macro_or_script_blocked",
        "macro.docx": "macro_or_script_blocked",
        "nested.zip": "nested_archive_skipped",
    }


def test_pdf_and_html_completeness_diagnostics_and_incremental_continuation():
    with pymupdf.open() as pdf:
        for index in range(1, 6):
            page = pdf.new_page()
            if index == 1:
                page.insert_text((40, 50), "Bid Number: GEM/2026/B/9001555")
                page.insert_text((40, 80), "Item Category: Syringe Pump")
            elif index == 5:
                page.insert_text((40, 50), "Item Category: Biphasic Defibrillator cum Monitor")
                page.insert_text((40, 80), "Consignee Address: 160030, GMCH Sector 32, Chandigarh")
            else:
                page.insert_text((40, 50), f"General clause page {index} " + ("standard terms " * 6))
        pdf_blob = pdf.tobytes()

    saved = {}

    def save_cp(rec):
        saved[rec["window_index"]] = rec

    p1 = extract_document(pdf_blob, "pdf", allow_ocr=False, checkpoints=saved, save_checkpoint=save_cp, max_pages=2)
    assert p1["document_coverage"]["complete"] is False
    assert p1["document_coverage"]["resumable"] is True
    assert p1["document_coverage"]["omitted_pages"] == 3
    assert p1["document_coverage"]["next_cursor"] == {"page": 3}
    assert any("Review was capped at 2 pages." in n for n in p1["notes"])
    assert [i["category"] for i in p1["items"]] == ["INFUSION_PUMPS"]

    p2 = extract_document(pdf_blob, "pdf", allow_ocr=False, checkpoints=saved, save_checkpoint=save_cp, max_pages=2)
    assert p2["document_coverage"]["complete"] is False
    assert p2["document_coverage"]["resumable"] is True
    assert p2["document_coverage"]["next_cursor"] == {"page": 5}

    p3 = extract_document(pdf_blob, "pdf", allow_ocr=False, checkpoints=saved, save_checkpoint=save_cp, max_pages=2)
    assert p3["document_coverage"]["complete"] is True
    assert p3["document_coverage"]["resumable"] is False
    assert p3["document_coverage"]["omitted_pages"] == 0
    assert p3["document_coverage"]["next_cursor"] is None
    assert not any("was capped" in n for n in p3["notes"])
    assert [(i["category"], i["location"]) for i in p3["items"]] == [
        ("INFUSION_PUMPS", "Page 1"),
        ("DEFIBRILLATORS", "Page 5"),
    ]
    assert len(p3["destinations"]) == 1
    assert p3["destinations"][0]["geography"]["region_key"] == "chandigarh"

    # HTML exceeding max_text must NEVER silently truncate and must resume cleanly.
    html_blob = (
        "<html><body><p>Bid Number: GEM/2026/B/9001666</p><p>Item Category: Syringe Pump</p>"
        + ("<p>Standard procurement terms clause text.</p>" * 40)
        + "<p>Item Category: Mobile C-Arm Image Intensifier System</p></body></html>"
    ).encode("utf-8")
    html_saved = {}
    h1 = extract_document(html_blob, "html", checkpoints=html_saved, save_checkpoint=lambda r: html_saved.update({1: r}), max_text=400)
    assert h1["document_coverage"]["complete"] is False
    assert h1["document_coverage"]["resumable"] is True
    assert any("Text review was capped" in n for n in h1["notes"])
    cur = h1
    for _ in range(10):
        if not cur["document_coverage"]["resumable"]:
            break
        cur = extract_document(html_blob, "html", checkpoints=html_saved, save_checkpoint=lambda r: html_saved.update({1: r}), max_text=400)
    assert cur["document_coverage"]["complete"] is True
    assert cur["document_coverage"]["resumable"] is False
    assert not any("was capped" in n for n in cur["notes"])
    assert {i["category"] for i in cur["items"]} == {"INFUSION_PUMPS", "C_ARM"}


def test_equipment_synonyms_pump_subtypes_and_non_confirming_packages():
    from critical_app.document_extract import detect_equipment_package, infusion_pump_subtype

    synonyms = [
        ("Bi-Phasic Defibrillator", "DEFIBRILLATORS"),
        ("Biphasic Defibrillator cum Monitor", "DEFIBRILLATORS"),
        ("Semi-Automated External Defibrillator", "DEFIBRILLATORS"),
        ("High Frequency Oscillatory Ventilator (HFOV)", "VENTILATORS"),
        ("Portable Neonatal Ventilator", "VENTILATORS"),
        ("Critical Care Ventilator with Humidifier", "VENTILATORS"),
        ("Multichannel Monitor", "PATIENT_MONITORS"),
        ("Vital Signs Monitor", "PATIENT_MONITORS"),
        ("Patient Monitor With NIBP, EtCO2", "PATIENT_MONITORS"),
        ("Mobile C-Arm Image Intensifier System", "C_ARM"),
        ("Syringe Driver", "INFUSION_PUMPS"),
        ("Large Volume Infusion Pump", "INFUSION_PUMPS"),
        ("Dual Channel Volumetric Infusion Pump with Drug Library and LCD Display", "INFUSION_PUMPS"),
    ]
    for desc, expected in synonyms:
        assert equipment_category(desc) == expected, desc

    # Standalone image intensifier tube or anesthesia machine must remain excluded
    for negative in ("C-Arm Image Intensifier", "Anesthesia Ventilator", "Ventilator Drive"):
        assert equipment_category(negative) is None, negative

    # Syringe vs Volumetric distinction
    assert infusion_pump_subtype("Syringe Pump") == "syringe"
    assert infusion_pump_subtype("Dual Channel Syringe Infusion Pump with Docking Station") == "syringe"
    assert infusion_pump_subtype("Syringe Driver") == "syringe"
    assert infusion_pump_subtype("Volumetric Infusion Pump with Fluid Warmer") == "volumetric"
    assert infusion_pump_subtype("Large Volume Infusion Pump") == "volumetric"
    assert infusion_pump_subtype("Syringe and Volumetric Infusion Pump") == "combined"
    assert infusion_pump_subtype("Infusion Pump") == "generic"
    assert infusion_pump_subtype("Syringe holder of Syringe Infusion Pump") is None
    assert infusion_pump_subtype("Disposable Syringe 50 ml for Syringe Infusion Pump") is None
    assert infusion_pump_subtype("Fluid Warmer for Infusion") is None

    # Package detection: detects clinical packages WITHOUT ever confirming via equipment_category
    pkg_cases = [
        ("Supply and Installation of ICU & Operating Theatre Equipment on Turnkey basis",
         {"icu_package", "ot_package", "turnkey_critical_care"}),
        ("Setting up of NICU and PICU Equipment Package for District Hospital",
         {"nicu_picu_package"}),
        ("Establishment of Emergency and Trauma Centre Medical Equipment",
         {"emergency_trauma_package"}),
    ]
    for text_val, expected_tags in pkg_cases:
        assert expected_tags <= set(detect_equipment_package(text_val))
        assert equipment_category(text_val) is None

    # Non-qualifying traps must produce zero package signals AND zero equipment confirmations
    for trap in (
        "Supply and Installation of DIPHL Equipment at various Hospitals in Himachal Pradesh on Turnkey basis",
        "ICU Bed motorized with mattress and table, Patient Transport and Recovery Trolley",
        "Ceiling suspended OT light, Consumables, Accessories, 1st year of CMC",
        "OT Instruments for CTVS",
        "Kitchen Ventilation work at Student mess, Guest house and dietary services",
        "Procurement of spare parts for ventilators installed in pulmonary ICU Skims.",
        "Supply and Installation of Nephrology and MGPS Equipment on Turnkey basis",
    ):
        assert detect_equipment_package(trap) == [], trap
        assert equipment_category(trap) is None, trap
