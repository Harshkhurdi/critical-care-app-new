from hashlib import sha256
from io import BytesIO
import json
import re
from uuid import uuid4
from zipfile import ZipFile

from openpyxl import Workbook
import pymupdf
import pytest
from sqlalchemy import text

from critical_app import attachments as linked
from critical_app.adapters.types import FetchError
from critical_app.database import database_engine
from critical_app.document_extract import PARSER_VERSION
from critical_app.documents import document_path, keep_original
from tests.test_foundation import client, migrate, test_schema

BOQ = "https://mkp.gem.gov.in/uploaded_documents/51/16/877/OrderItem/BoqLineItemsDocument/2026/11/13/items.csv"
BOQ2 = BOQ.replace("items.csv", "repeat.csv")
PARENT = "https://bidplus.gem.gov.in/showbidDocument/8270154"
REFERENCE = "GEM/2026/B/8270154"
CONTENTS = (b"Item Title,Item Quantity,Unit of Measure,Delivery Period (In number of days)\n"
            b"C-Arm with flat panel detector,1,Number,90\n")


def make_pdf(urls):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for offset, url in enumerate(urls, 1):
            page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(10, offset * 20, 100, offset * 20 + 12), "uri": url})
        return pdf.tobytes()


def test_reviewed_routes_fail_closed(monkeypatch):
    assert linked.attachment_route(BOQ).kind == "csv"
    assert linked.audited_url(BOQ) == BOQ
    assert linked.audited_url(BOQ.replace("mkp.", "mkp.gem.gov.in@")) is None
    assert linked.audited_url(BOQ.replace("https:", "http:")) is None
    for suspect in (BOQ + "#fragment", BOQ + "?session=ticket", BOQ.replace("items", "%2e%2e%2fitems")):
        monkeypatch.setattr(linked, "public_get", lambda *_a, **_k: pytest.fail("Unreviewed URL reached the network"))
        with pytest.raises(FetchError, match="manual access review"):
            linked.retrieve_attachment(suspect)
    assert linked.attachment_route("https://bidplus.gem.gov.in/bidding/buyer/showcorrigendumpdf/4735888/9856752").role == "corrigendum"
    buyer_file = ("https://fulfilment.gem.gov.in/contract/slafds?fileDownloadPath="
                  "SLA_UPLOAD_PATH/2026/Nov/GEM_2026_B_8270154/CLM0010/spec.pdf")
    assert linked.attachment_route(buyer_file).access == "public_robots_required"
    assert linked.attachment_route(buyer_file.replace(".pdf", ".docx")).access == "public_robots_required"
    assert linked.attachment_route(buyer_file.replace(".pdf", ".doc")).access == "public_robots_required"
    assert linked.attachment_route(buyer_file.replace(".pdf", ".docm")).access == "manual"
    assert linked.attachment_route(buyer_file + "&other=1").access == "manual"


def test_boq_rejects_non_purchase_columns():
    with pytest.raises(ValueError, match="item and quantity"):
        linked.extract_linked_document(b"Spec,Features\nVentilator,Example\n", {"role": "boq_line_items"})


def test_attachment_obeys_robots_and_expected_type(monkeypatch):
    monkeypatch.setattr(linked, "document_space_available", lambda *_: True)
    seen = []

    def robots(url, policy):
        seen.append((url, policy))
        raise FetchError("ROBOTS_DISALLOWED", "Restricted")

    monkeypatch.setattr(linked, "check_robots", robots)
    monkeypatch.setattr(linked, "public_get", lambda *_a, **_k: pytest.fail("Denied URL reached the network"))
    with pytest.raises(FetchError) as failure:
        linked.retrieve_attachment(BOQ)
    assert failure.value.error_code == "ROBOTS_DISALLOWED"
    assert seen == [(BOQ, "https://mkp.gem.gov.in/robots.txt")]
    monkeypatch.setattr(linked, "check_robots", lambda *_: None)
    monkeypatch.setattr(linked, "public_get", lambda *_a, **_k: b"<input name='captcha'>")
    with pytest.raises(FetchError) as failure:
        linked.retrieve_attachment(BOQ)
    assert failure.value.error_code == "CAPTCHA_REQUIRED"


@pytest.fixture
def attachment_seed(test_schema, monkeypatch, tmp_path):
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(linked, "document_space_available", lambda *_: True)
    urls = sorted((BOQ, BOQ2))
    parent = make_pdf([*urls, BOQ])
    digest = sha256(parent).hexdigest()
    keep_original(document_path(digest), parent)
    manifest = tmp_path / "audit.json"
    manifest.write_text(json.dumps({"expected": 2, "parent_sha256": [digest], "excluded_link_sha256": [],
                                   "url_set_sha256": sha256("\n".join(urls).encode()).hexdigest()}))
    monkeypatch.setattr(linked, "MANIFEST", manifest)
    tender_id = uuid4()
    with database_engine().begin() as conn:
        conn.execute(text("""
            INSERT INTO sources(key,name,url) VALUES('gem','GeM',:url) ON CONFLICT DO NOTHING
        """), {"url": PARENT})
        conn.execute(text("""
            INSERT INTO tenders(id,identity_namespace,official_id,title,source_key,url,deadline,published)
            VALUES(:id,'gem',:ref,'Hospital equipment','gem',:url,now()+interval '5 days',now())
        """), {"id": tender_id, "ref": REFERENCE, "url": PARENT})
        conn.execute(text("""
            INSERT INTO document_files(digest,kind,bytes,findings) VALUES(:digest,'pdf',:size,'{}')
        """), {"digest": digest, "size": len(parent)})
        conn.execute(text("""
            INSERT INTO tender_documents(tender_id,digest,filename,source_url,provenance)
            VALUES(:id,:digest,'original.pdf',:url,'official_retrieval')
        """), {"id": tender_id, "digest": digest, "url": PARENT})
    return tender_id


def test_audit_inventory_provenance_and_durable_fenced_recovery(attachment_seed, client, monkeypatch):
    assert client.post("/attachments/actions", json={"action": "inventory"}).json() == {"added": 2, "queued": 0}
    assert client.post("/attachments/actions", json={"action": "inventory"}).json() == {"added": 0, "queued": 0}
    row = client.get("/attachments?limit=1").json()["items"][0]
    detail = client.get(f"/attachments/{row['id']}").json()
    assert detail["reference"] == REFERENCE
    assert len(detail["parents"]) == 1
    assert client.post("/attachments/actions", json={"action": "process"}).json()["queued"] == 2
    old_claim = linked.claim_attachment()
    assert old_claim is not None
    with database_engine().begin() as conn:
        conn.execute(text("UPDATE attachment_inspections SET lease_until=now()-interval '1 second' WHERE id=:id"), old_claim)
        conn.execute(text("UPDATE scan_hosts SET lease_until=now()-interval '1 second' WHERE host=:host"), old_claim)
    assert linked.checkpoint_download(old_claim, CONTENTS, linked.monotonic()) is None
    with database_engine().begin() as conn:
        conn.execute(text("UPDATE scan_hosts SET next_allowed=NULL"))
    assert client.post("/attachments/actions", json={"action": "resume"}).json()["queued"] == 1
    current = linked.claim_attachment()
    assert current["id"] == old_claim["id"] and current["lease_token"] != old_claim["lease_token"]
    assert linked.checkpoint_download(current, CONTENTS, linked.monotonic()) == sha256(CONTENTS).hexdigest()
    with database_engine().begin() as conn:
        conn.execute(text("UPDATE attachment_inspections SET lease_until=now()-interval '1 second' WHERE id=:id"), current)
    calls = []
    monkeypatch.setattr(linked, "retrieve_attachment", lambda url: calls.append(url) or CONTENTS)
    assert linked.process_one_attachment()
    assert calls == []
    report = client.get(f"/attachments/{row['id']}").json()
    assert report["outcome"] == "tender_updated"
    assert report["findings"]["items"][0]["quantity"] == 1
    assert report["findings"]["items"][0]["unit"] == "Number"
    assert report["findings"]["items"][0]["delivery_days"] == "90"
    assert client.get(f"/attachments/{row['id']}/original").content == CONTENTS
    with database_engine().begin() as conn:
        conn.execute(text("UPDATE scan_hosts SET next_allowed=NULL"))
    assert linked.process_one_attachment()
    assert calls == [BOQ2]
    summary = client.get("/attachments").json()["summary"]
    assert summary["legacy"] == 2 and summary["duplicate"] == 1 and summary["extracted"] == 2
    assert summary["tender_updated"] == 1
    assert client.get("/attachments").json()["items"][1]["outcome"] == "previously_processed_duplicate"
    with database_engine().connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM document_files")) == 2
        assert conn.scalar(text("SELECT count(*) FROM tender_items WHERE classification='review'")) == 1
        assert conn.scalar(text("SELECT count(*) FROM attachment_measurements WHERE stage='extract_spreadsheet'")) == 1
        assert conn.scalar(text("SELECT count(*) FROM active_tenders")) == 0


def test_attachment_backoff_and_captcha_disposition(attachment_seed, client, monkeypatch):
    assert client.post("/attachments/actions", json={"action": "inventory"}).status_code == 200
    assert client.post("/attachments/actions", json={"action": "process"}).status_code == 200

    def rate_limit(_):
        raise FetchError("RATE_LIMITED", "Pause requested.", http_status=429, retry_after_seconds=120)

    monkeypatch.setattr(linked, "retrieve_attachment", rate_limit)
    assert linked.process_one_attachment()
    assert client.post("/attachments/actions", json={"action": "retry_failed"}).json()["queued"] == 0

    with database_engine().begin() as conn:
        conn.execute(text("UPDATE attachment_inspections SET retry_at=now()-interval '1 second' WHERE state='failed'"))
        conn.execute(text("UPDATE scan_hosts SET next_allowed=NULL"))
    assert client.post("/attachments/actions", json={"action": "retry_failed"}).json()["queued"] == 1

    def captcha(_):
        raise FetchError("CAPTCHA_REQUIRED", "Explicit CAPTCHA controls.", http_status=403)

    monkeypatch.setattr(linked, "retrieve_attachment", captcha)
    assert linked.process_one_attachment()
    assert linked.process_one_attachment() is False
    summary = client.get("/attachments").json()["summary"]
    assert summary["captcha"] == 2 and summary["blocked"] == 2
    assert client.post("/attachments/actions", json={"action": "retry_failed"}).json()["queued"] == 0


def test_additional_inventory_checkpoints_official_parents_without_retrieval(attachment_seed, client, monkeypatch):
    assert client.post("/attachments/actions", json={"action": "inventory"}).json()["added"] == 2
    new_url = BOQ.replace("items.csv", "new-items.csv")
    untrusted_url = BOQ.replace("items.csv", "untrusted-items.csv")
    with database_engine().begin() as conn:
        for url, provenance in ((new_url, "official_retrieval"), (untrusted_url, "manual_upload")):
            parent = make_pdf([url])
            digest = sha256(parent).hexdigest()
            keep_original(document_path(digest), parent)
            conn.execute(text("INSERT INTO document_files(digest,kind,bytes,findings) VALUES(:digest,'pdf',:length,'{}')"),
                         {"digest": digest, "length": len(parent)})
            conn.execute(text("""
                INSERT INTO tender_documents(tender_id,digest,filename,source_url,provenance)
                VALUES(:tender,:digest,'another-original.pdf',:url,:provenance)
            """), {"tender": attachment_seed, "digest": digest, "url": PARENT, "provenance": provenance})
    monkeypatch.setattr(linked, "retrieve_attachment", lambda *_: pytest.fail("Inventory fetched a linked file"))
    added = client.post("/attachments/actions", json={"action": "inventory_additional"}).json()
    assert added == {"added": 1, "queued": 0, "inspected": 2}
    assert client.post("/attachments/actions", json={"action": "inventory_additional"}).json()["inspected"] == 0
    snapshot = client.get("/attachments").json()
    assert snapshot["summary"]["legacy"] == 2
    assert untrusted_url not in {row["url"] for row in snapshot["items"]}
    assert next(row for row in snapshot["items"] if row["url"] == new_url)["state"] == "pending"


def test_attachment_review_keeps_legal_gate_and_requires_a_matching_original(attachment_seed, client, monkeypatch):
    client.post("/attachments/actions", json={"action": "inventory"}).raise_for_status()
    client.post("/attachments/actions", json={"action": "process"}).raise_for_status()
    unrelated = b"Item Title,Item Quantity\nIndustrial dust filter,1\n"
    monkeypatch.setattr(linked, "retrieve_attachment", lambda _: unrelated)
    assert linked.process_one_attachment()
    reviewed = next(row for row in client.get("/attachments").json()["items"] if row["digest"])
    path = f"/attachments/{reviewed['id']}"
    details = client.get(path).json()
    body = {"action": "confirm_match", "note": "The original notice names this attachment."}
    assert client.post(path + "/review", json={**body, "parent_document_id": str(uuid4())}).status_code == 409
    parent = details["parents"][0]["document_id"]
    assert client.post(path + "/review", json={**body, "parent_document_id": parent}).json()["state"] == "manual"
    assert client.post(path + "/review", json={"action": "mark_duplicate", "note": "Potential duplicate."}).status_code == 409
    assert client.post(path + "/review", json={"action": "mark_irrelevant", "note": "The only purchased line is an industrial dust filter."}).json()["state"] == "processed"
    details = client.get(path).json()
    assert details["outcome"] == "confirmed_unrelated"
    assert [row["action"] for row in details["review_decisions"]] == ["mark_irrelevant", "confirm_match"]
    assert client.get(path + "/original").content == unrelated
    with database_engine().connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM active_tenders")) == 0


def test_consolidate_duplicate_keeps_official_links_and_one_review(attachment_seed, client):
    payload = make_pdf([])
    digest = sha256(payload).hexdigest()
    keep_original(document_path(digest), payload)
    urls = [f"https://mkp.gem.gov.in/official-specification-{index}.pdf" for index in range(2)]
    with database_engine().begin() as conn:
        parent = conn.scalar(text("SELECT id FROM tender_documents WHERE tender_id=:id"), {"id": attachment_seed})
        conn.execute(text("INSERT INTO document_files(digest,kind,bytes,findings) VALUES(:digest,'pdf',:size,'{}')"),
                     {"digest": digest, "size": len(payload)})
        conn.execute(text("INSERT INTO scan_hosts(host) VALUES('mkp.gem.gov.in')"))
        for index, url in enumerate(urls):
            params = {"id": attachment_seed, "url": url, "digest": digest, "priority": index}
            conn.execute(text("""
                INSERT INTO tender_documents(tender_id,digest,source_url,filename,provenance)
                VALUES(:id,:digest,:url,'spec.pdf','official_retrieval')
            """), params)
            inspection = conn.scalar(text("""
                INSERT INTO attachment_inspections(url,host,kind,role,priority,state,access_requirement,digest,extraction_state)
                VALUES(:url,'mkp.gem.gov.in','pdf','product_specification',:priority,'manual','public_robots_required',:digest,'extracted')
                RETURNING id
            """), params)
            conn.execute(text("""
                INSERT INTO attachment_parents(attachment_id,parent_document_id,page_number,priority)
                VALUES(:attachment,:parent,1,:priority)
            """), {"attachment": inspection, "parent": parent, "priority": index})
    assert client.post("/attachments/actions", json={"action": "deduplicate"}).json()["resolved"] == 1
    assert client.post("/attachments/actions", json={"action": "deduplicate"}).json()["resolved"] == 0
    rows = {row["url"]: row for row in client.get("/attachments").json()["items"]}
    assert rows[urls[0]]["duplicate_of"] == rows[urls[1]]["id"]
    assert rows[urls[1]]["state"] == "manual"
    with database_engine().connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM attachment_parents")) == 2
        assert conn.scalar(text("SELECT count(*) FROM tender_documents WHERE digest=:digest"), {"digest": digest}) == 2


def test_spreadsheet_attachment_durable_checkpoints_resume_13th_worksheet_and_boq_rows(attachment_seed, client):
    workbook = Workbook()
    first = workbook.active
    first.title = "Sheet1"
    first.append(["Item Description", "Quantity"])
    first.append(["Syringe Pump", 2])
    for index in range(2, 13):
        ws = workbook.create_sheet(title=f"Sheet{index}")
        ws.append(["Item Description", "Quantity"])
        ws.append(["Office Desk", 1])
    thirteenth = workbook.create_sheet(title="Sheet13")
    thirteenth.append(["Item Description", "Quantity"])
    thirteenth.append(["ICU Ventilator (V2)", 4])
    buf = BytesIO()
    workbook.save(buf)
    xlsx_bytes = buf.getvalue()
    xlsx_digest = sha256(xlsx_bytes).hexdigest()
    keep_original(document_path(xlsx_digest), xlsx_bytes)
    xlsx_url = "https://mkp.gem.gov.in/uploaded_documents/51/16/877/OrderItem/BoqDocument/2026/11/13/multi.xlsx"

    csv_lines = ["Item Title,Item Quantity,Unit of Measure,Delivery Period (In number of days)",
                 "Biphasic Defibrillator,1,Number,30"]
    csv_lines.extend(["Excluded Accessory,1,Number,30"] * 2_037)
    csv_lines.append("Mobile C-Arm Machine,2,Number,60")
    csv_bytes = ("\n".join(csv_lines) + "\n").encode("utf-8")
    csv_digest = sha256(csv_bytes).hexdigest()
    keep_original(document_path(csv_digest), csv_bytes)
    csv_url = BOQ.replace("items.csv", "large-boq.csv")

    with database_engine().begin() as conn:
        parent = conn.scalar(text("SELECT id FROM tender_documents WHERE tender_id=:id"), {"id": attachment_seed})
        conn.execute(text("INSERT INTO scan_hosts(host) VALUES('mkp.gem.gov.in') ON CONFLICT DO NOTHING"))
        ids = {}
        for label, url, kind, role, digest, size, priority in (
            ("xlsx", xlsx_url, "xlsx", "boq_document", xlsx_digest, len(xlsx_bytes), 90),
            ("csv", csv_url, "csv", "boq_line_items", csv_digest, len(csv_bytes), 80),
        ):
            conn.execute(text("""
                INSERT INTO document_files(digest,kind,bytes,findings) VALUES(:digest,:kind,:size,'{"items":[],"fields":{},"notes":[]}')
            """), {"digest": digest, "kind": kind, "size": size})
            inspection = conn.scalar(text("""
                INSERT INTO attachment_inspections(url,host,kind,role,priority,state,retrieval_state,access_requirement,digest)
                VALUES(:url,'mkp.gem.gov.in',:kind,:role,:priority,'queued','downloaded','public_robots_required',:digest)
                RETURNING id
            """), {"url": url, "kind": kind, "role": role, "priority": priority, "digest": digest})
            conn.execute(text("""
                INSERT INTO attachment_parents(attachment_id,parent_document_id,page_number,priority)
                VALUES(:attachment,:parent,1,:priority)
            """), {"attachment": inspection, "parent": parent, "priority": priority})
            ids[label] = inspection

    # Pass 1 on the 13-sheet workbook: checkpoints sheets 1..12 and re-queues for sheet 13.
    assert linked.process_one_attachment()
    mid = client.get(f"/attachments/{ids['xlsx']}").json()
    assert mid["state"] == "queued"
    assert mid["findings"]["sheet_coverage"]["completed_sheet_count"] == 12
    assert mid["findings"]["sheet_coverage"]["resumable"] is True
    assert mid["findings"]["sheet_coverage"]["next_cursor"] == {"sheet_index": 13, "sheet_name": "Sheet13", "row": 1}
    assert len(mid["sheet_recovery"]) == 12

    # Pass 2 on the 13-sheet workbook: resumes at sheet 13 without duplicating sheet 1's Syringe Pump.
    assert linked.process_one_attachment()
    done_xlsx = client.get(f"/attachments/{ids['xlsx']}").json()
    assert done_xlsx["state"] == "processed"
    assert done_xlsx["outcome"] == "tender_updated"
    assert [(i["category"], i["quantity"], i["location"]) for i in done_xlsx["findings"]["items"]] == [
        ("INFUSION_PUMPS", 2, "Sheet1, row 2"),
        ("VENTILATORS", 4, "Sheet13, row 2"),
    ]
    assert done_xlsx["findings"]["sheet_coverage"]["complete"] is True
    assert done_xlsx["findings"]["sheet_coverage"]["resumable"] is False
    assert done_xlsx["findings"]["notes"] == []
    assert len(done_xlsx["sheet_recovery"]) == 13

    # Pass 1 on the >2,000-row BOQ CSV: checkpoints partial row 2,001 and re-queues.
    assert linked.process_one_attachment()
    mid_csv = client.get(f"/attachments/{ids['csv']}").json()
    assert mid_csv["state"] == "queued"
    assert mid_csv["findings"]["sheet_coverage"]["resumable"] is True
    assert mid_csv["findings"]["sheet_coverage"]["next_cursor"] == {"sheet_index": 1, "sheet_name": "CSV", "row": 2002}
    assert len(mid_csv["sheet_recovery"]) == 1
    assert mid_csv["sheet_recovery"][0]["status"] == "partial"

    # Pass 2 on the >2,000-row BOQ CSV: resumes and finds the Mobile C-Arm Machine on row 2,040 without duplicating row 2.
    assert linked.process_one_attachment()
    done_csv = client.get(f"/attachments/{ids['csv']}").json()
    assert done_csv["state"] == "processed"
    assert done_csv["outcome"] == "tender_updated"
    assert [(i["category"], i["quantity"], i["location"]) for i in done_csv["findings"]["items"]] == [
        ("DEFIBRILLATORS", 1, "CSV, row 2"),
        ("C_ARM", 2, "CSV, row 2040"),
    ]
    assert done_csv["findings"]["sheet_coverage"]["complete"] is True
    assert done_csv["findings"]["sheet_coverage"]["resumable"] is False
    assert done_csv["sheet_recovery"][0]["status"] == "complete"
    with database_engine().connect() as conn:
        categories = conn.scalars(text("SELECT category_key FROM tender_items ORDER BY category_key")).all()
        assert categories == ["C_ARM", "DEFIBRILLATORS", "INFUSION_PUMPS", "VENTILATORS"]


def test_undeclared_xlsx_columns_requires_manual_review(attachment_seed, client):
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
                data = re.sub(rb"<dimension\b[^>]*/>", b"", data)
            zout.writestr(item, data)

    xlsx_bytes = stripped.getvalue()
    xlsx_digest = sha256(xlsx_bytes).hexdigest()
    keep_original(document_path(xlsx_digest), xlsx_bytes)
    xlsx_url = "https://mkp.gem.gov.in/uploaded_documents/51/16/877/OrderItem/BoqDocument/2026/11/13/no-dim.xlsx"

    with database_engine().begin() as conn:
        parent = conn.scalar(text("SELECT id FROM tender_documents WHERE tender_id=:id"), {"id": attachment_seed})
        conn.execute(text("INSERT INTO scan_hosts(host) VALUES('mkp.gem.gov.in') ON CONFLICT DO NOTHING"))
        conn.execute(text("""
            INSERT INTO document_files(digest,kind,bytes,findings)
            VALUES(:digest,'xlsx',:size,'{"items":[],"fields":{},"notes":[]}')
        """), {"digest": xlsx_digest, "size": len(xlsx_bytes)})
        inspection = conn.scalar(text("""
            INSERT INTO attachment_inspections(url,host,kind,role,priority,state,retrieval_state,access_requirement,digest)
            VALUES(:url,'mkp.gem.gov.in','xlsx','boq_document',90,'queued','downloaded','public_robots_required',:digest)
            RETURNING id
        """), {"url": xlsx_url, "digest": xlsx_digest})
        conn.execute(text("""
            INSERT INTO attachment_parents(attachment_id,parent_document_id,page_number,priority)
            VALUES(:attachment,:parent,1,90)
        """), {"attachment": inspection, "parent": parent})

    assert linked.process_one_attachment()
    detail = client.get(f"/attachments/{inspection}").json()
    assert detail["state"] == "manual"
    assert detail["outcome"] == "requires_manual_review"
    assert detail["detail"] == "Extraction reported incomplete or conflicting information."
    assert detail["findings"]["sheet_coverage"]["columns_unverified"] is True
    assert detail["findings"]["sheet_coverage"]["complete"] is False
    assert "A worksheet has no declared column count. Later columns may be unread." in detail["findings"]["notes"]
    with database_engine().connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM tender_items")) == 0


def test_queue_supported_recovery_requeues_legacy_capped_spreadsheets(attachment_seed, client):
    workbook = Workbook()
    first = workbook.active
    first.title = "Sheet1"
    first.append(["Item Description", "Quantity"])
    first.append(["Office Desk", 1])
    for index in range(2, 13):
        ws = workbook.create_sheet(title=f"Sheet{index}")
        ws.append(["Item Description", "Quantity"])
        ws.append(["Office Chair", 1])
    thirteenth = workbook.create_sheet(title="Sheet13")
    thirteenth.append(["Item Description", "Quantity"])
    thirteenth.append(["ICU Ventilator (V2)", 4])
    buf = BytesIO()
    workbook.save(buf)
    capped_bytes = buf.getvalue()
    capped_digest = sha256(capped_bytes).hexdigest()
    keep_original(document_path(capped_digest), capped_bytes)
    capped_url = "https://mkp.gem.gov.in/uploaded_documents/51/16/877/OrderItem/BoqDocument/2026/11/13/legacy-13.xlsx"

    wide_book = Workbook()
    wide_sheet = wide_book.active
    wide_sheet.append(["Item Description", "Quantity"])
    wide_sheet.cell(row=2, column=25, value="Extra column")
    wide_buf = BytesIO()
    wide_book.save(wide_buf)
    wide_bytes = wide_buf.getvalue()
    wide_digest = sha256(wide_bytes).hexdigest()
    keep_original(document_path(wide_digest), wide_bytes)
    wide_url = "https://mkp.gem.gov.in/uploaded_documents/51/16/877/OrderItem/BoqDocument/2026/11/13/legacy-wide.xlsx"

    with database_engine().begin() as conn:
        parent = conn.scalar(text("SELECT id FROM tender_documents WHERE tender_id=:id"), {"id": attachment_seed})
        conn.execute(text("INSERT INTO scan_hosts(host) VALUES('mkp.gem.gov.in') ON CONFLICT DO NOTHING"))
        legacy_capped = json.dumps({
            "items": [], "fields": {}, "notes": ["Review was capped at 12 worksheets."],
            "parser_version": "official-layout-11",
        })
        legacy_wide = json.dumps({
            "items": [], "fields": {}, "notes": ["Review was capped at 24 columns."],
            "parser_version": "official-layout-11",
        })
        conn.execute(text("""
            INSERT INTO document_files(digest,kind,bytes,findings)
            VALUES(:digest,'xlsx',:size,CAST(:findings AS jsonb))
        """), {"digest": capped_digest, "size": len(capped_bytes), "findings": legacy_capped})
        conn.execute(text("""
            INSERT INTO document_files(digest,kind,bytes,findings)
            VALUES(:digest,'xlsx',:size,CAST(:findings AS jsonb))
        """), {"digest": wide_digest, "size": len(wide_bytes), "findings": legacy_wide})
        capped_id = conn.scalar(text("""
            INSERT INTO attachment_inspections(url,host,kind,role,priority,state,retrieval_state,access_requirement,digest)
            VALUES(:url,'mkp.gem.gov.in','xlsx','boq_document',90,'manual','downloaded','public_robots_required',:digest)
            RETURNING id
        """), {"url": capped_url, "digest": capped_digest})
        wide_id = conn.scalar(text("""
            INSERT INTO attachment_inspections(url,host,kind,role,priority,state,retrieval_state,access_requirement,digest)
            VALUES(:url,'mkp.gem.gov.in','xlsx','boq_document',80,'manual','downloaded','public_robots_required',:digest)
            RETURNING id
        """), {"url": wide_url, "digest": wide_digest})
        for attachment_id, priority in ((capped_id, 90), (wide_id, 80)):
            conn.execute(text("""
                INSERT INTO attachment_parents(attachment_id,parent_document_id,page_number,priority)
                VALUES(:attachment,:parent,1,:priority)
            """), {"attachment": attachment_id, "parent": parent, "priority": priority})

    response = client.post("/attachments/actions", json={"action": "recover_supported"})
    assert response.status_code == 200
    assert response.json()["queued"] == 1
    assert client.get(f"/attachments/{capped_id}").json()["state"] == "queued"
    assert client.get(f"/attachments/{wide_id}").json()["state"] == "manual"

    # Pass 1 checkpoints sheets 1..12 and re-queues; Pass 2 completes sheet 13 and updates the tender.
    assert linked.process_one_attachment()
    assert linked.process_one_attachment()
    done = client.get(f"/attachments/{capped_id}").json()
    assert done["state"] == "processed"
    assert done["outcome"] == "tender_updated"
    assert done["findings"]["parser_version"] == PARSER_VERSION
    assert done["findings"]["sheet_coverage"]["complete"] is True
    assert [(i["category"], i["quantity"], i["location"]) for i in done["findings"]["items"]] == [
        ("VENTILATORS", 4, "Sheet13, row 2"),
    ]


def test_deduplicate_folds_cross_role_same_tender_pdfs_but_preserves_corrigenda_and_other_tenders(attachment_seed, client):
    payload = make_pdf([])
    digest = sha256(payload).hexdigest()
    keep_original(document_path(digest), payload)
    spec_url = "https://mkp.gem.gov.in/official-spec-cross-role.pdf"
    terms_url = "https://fulfilment.gem.gov.in/contract/slafds?fileDownloadPath=SLA_UPLOAD_PATH/2026/Nov/GEM_2026_B_7000001/CLM0010/atc.pdf"
    corr_url = "https://bidplus.gem.gov.in/bidding/bid/showcorrigendumpdf/1/1"
    other_url = "https://fulfilment.gem.gov.in/contract/slafds?fileDownloadPath=SLA_UPLOAD_PATH/2026/Nov/GEM_2026_B_7000002/CLM0010/atc.pdf"
    with database_engine().begin() as conn:
        parent1 = conn.scalar(text("SELECT id FROM tender_documents WHERE tender_id=:id"), {"id": attachment_seed})
        tender2 = conn.scalar(text("""
            INSERT INTO tenders(identity_namespace,official_id,verified_reference,title,source_key,url)
            VALUES ('gem:issuer-id','GEM/2026/B/7000002','GEM/2026/B/7000002','Other bid','gem','https://bidplus.gem.gov.in/showbidDocument/2')
            RETURNING id
        """))
        parent2 = conn.scalar(text("""
            INSERT INTO tender_documents(tender_id,digest,source_url,filename,provenance)
            SELECT :t2, digest, 'https://bidplus.gem.gov.in/showbidDocument/2', 'other.pdf', 'official_retrieval'
            FROM tender_documents WHERE id=:p1 RETURNING id
        """), {"t2": tender2, "p1": parent1})
        conn.execute(text("INSERT INTO document_files(digest,kind,bytes,findings) VALUES(:digest,'pdf',:size,'{}')"),
                     {"digest": digest, "size": len(payload)})
        for host in ("mkp.gem.gov.in", "fulfilment.gem.gov.in", "bidplus.gem.gov.in"):
            conn.execute(text("INSERT INTO scan_hosts(host) VALUES(:h) ON CONFLICT DO NOTHING"), {"h": host})
        specs = (
            (attachment_seed, parent1, spec_url, "mkp.gem.gov.in", "product_specification", 50),
            (attachment_seed, parent1, terms_url, "fulfilment.gem.gov.in", "buyer_terms", 60),
            (attachment_seed, parent1, corr_url, "bidplus.gem.gov.in", "corrigendum", 70),
            (tender2, parent2, other_url, "fulfilment.gem.gov.in", "buyer_terms", 60),
        )
        for tid, pid, url, host, role, prio in specs:
            conn.execute(text("""
                INSERT INTO tender_documents(tender_id,digest,source_url,filename,provenance)
                VALUES(:tid,:digest,:url,'doc.pdf','official_retrieval')
            """), {"tid": tid, "digest": digest, "url": url})
            aid = conn.scalar(text("""
                INSERT INTO attachment_inspections(url,host,kind,role,priority,state,access_requirement,digest,extraction_state)
                VALUES(:url,:host,'pdf',:role,:prio,'manual','public_robots_required',:digest,'extracted')
                RETURNING id
            """), {"url": url, "host": host, "role": role, "prio": prio, "digest": digest})
            conn.execute(text("""
                INSERT INTO attachment_parents(attachment_id,parent_document_id,page_number,priority)
                VALUES(:aid,:pid,1,:prio)
            """), {"aid": aid, "pid": pid, "prio": prio})

    assert client.post("/attachments/actions", json={"action": "deduplicate"}).json()["resolved"] == 1
    rows = {row["url"]: row for row in client.get("/attachments").json()["items"]}
    assert rows[spec_url]["state"] == "manual"
    assert rows[terms_url]["state"] == "processed"
    assert rows[terms_url]["duplicate_of"] == rows[spec_url]["id"]
    assert rows[corr_url]["state"] == "manual" and rows[corr_url]["duplicate_of"] is None
    assert rows[other_url]["state"] == "manual" and rows[other_url]["duplicate_of"] is None


def test_recover_supported_requeues_legacy_text_capped_pdf(attachment_seed, client):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 50), "General Terms and Conditions for Hospital Equipment Procurement")
        payload = pdf.tobytes()
    digest = sha256(payload).hexdigest()
    keep_original(document_path(digest), payload)
    url = f"https://fulfilment.gem.gov.in/contract/slafds?fileDownloadPath=SLA_UPLOAD_PATH/2026/Nov/{REFERENCE.replace('/', '_')}/CLM0010/capped.pdf"
    with database_engine().begin() as conn:
        parent = conn.scalar(text("SELECT id FROM tender_documents WHERE tender_id=:id"), {"id": attachment_seed})
        conn.execute(text("INSERT INTO scan_hosts(host) VALUES('fulfilment.gem.gov.in') ON CONFLICT DO NOTHING"))
        legacy = json.dumps({
            "items": [], "fields": {}, "destinations": [],
            "notes": ["Text review was capped at 160,000 characters."],
            "parser_version": "official-layout-12",
        })
        conn.execute(text("""
            INSERT INTO document_files(digest,kind,bytes,findings)
            VALUES(:digest,'pdf',:size,CAST(:findings AS jsonb))
        """), {"digest": digest, "size": len(payload), "findings": legacy})
        aid = conn.scalar(text("""
            INSERT INTO attachment_inspections(url,host,kind,role,priority,state,retrieval_state,access_requirement,digest,detail)
            VALUES(:url,'fulfilment.gem.gov.in','pdf','buyer_terms',60,'manual','downloaded','public_robots_required',:digest,
                   'Extraction reported incomplete or conflicting information.')
            RETURNING id
        """), {"url": url, "digest": digest})
        conn.execute(text("""
            INSERT INTO attachment_parents(attachment_id,parent_document_id,page_number,priority)
            VALUES(:aid,:pid,1,60)
        """), {"aid": aid, "pid": parent})

    assert client.post("/attachments/actions", json={"action": "recover_supported"}).json()["queued"] == 1
    assert linked.process_one_attachment()
    detail = client.get(f"/attachments/{aid}").json()
    assert detail["findings"]["parser_version"] == PARSER_VERSION
    assert detail["findings"]["notes"] == []
    assert detail["review_reason"] == "supporting_terms_need_context"
    assert detail["review_disposition"] == "informational"


def test_summary_separates_actionable_review_from_informational_dispositions(attachment_seed, client):
    payload = make_pdf([])
    digest = sha256(payload).hexdigest()
    keep_original(document_path(digest), payload)
    with database_engine().begin() as conn:
        parent = conn.scalar(text("SELECT id FROM tender_documents WHERE tender_id=:id"), {"id": attachment_seed})
        conn.execute(text("INSERT INTO document_files(digest,kind,bytes,findings) VALUES(:digest,'pdf',:size,'{}')"),
                     {"digest": digest, "size": len(payload)})
        for host in ("fulfilment.gem.gov.in", "bidplus.gem.gov.in", "mkp.gem.gov.in"):
            conn.execute(text("INSERT INTO scan_hosts(host) VALUES(:h) ON CONFLICT DO NOTHING"), {"h": host})
        rows = [
            # Informational: supporting buyer terms
            ("https://fulfilment.gem.gov.in/contract/slafds?a=1", "fulfilment.gem.gov.in", "pdf", "buyer_terms",
             "manual", "downloaded", "extracted", digest,
             "The extraction did not establish a qualifying purchase line. Review the document in context."),
            # Informational: non-qualifying BOQ
            ("https://mkp.gem.gov.in/uploaded_documents/1/1/1/OrderItem/BoqDocument/2026/11/1/boq.pdf", "mkp.gem.gov.in", "pdf", "boq_document",
             "manual", "downloaded", "extracted", digest,
             "The extraction did not establish a qualifying purchase line. Review the document in context."),
            # Actionable: unread OCR page
            ("https://fulfilment.gem.gov.in/contract/slafds?a=2", "fulfilment.gem.gov.in", "pdf", "buyer_terms",
             "manual", "downloaded", "ocr_required", digest,
             "At least one page remains unread after bounded text and OCR processing."),
            # Actionable: material corrigendum confirmation
            ("https://bidplus.gem.gov.in/bidding/buyer/showcorrigendumpdf/1/1", "bidplus.gem.gov.in", "pdf", "corrigendum",
             "manual", "official_alternative", "extracted", digest,
             "An institutional copy matches the issuer’s published SHA-256. The material terms still need review."),
            # Actionable: restricted corrigendum (no local copy)
            ("https://bidplus.gem.gov.in/bidding/buyer/showcorrigendumpdf/1/2", "bidplus.gem.gov.in", "pdf", "corrigendum",
             "manual", "pending", "pending", None,
             "This buyer-view corrigendum needs review in the official portal."),
            # Actionable: failed
            ("https://mkp.gem.gov.in/uploaded_documents/1/1/1/OrderItem/BoqDocument/2026/11/1/fail.pdf", "mkp.gem.gov.in", "pdf", "boq_document",
             "failed", "failed", "pending", None,
             "Temporary retrieval error."),
        ]
        for idx, (url, host, kind, role, state, ret, ext, dig, detail) in enumerate(rows, 1):
            aid = conn.scalar(text("""
                INSERT INTO attachment_inspections(url,host,kind,role,priority,state,outcome,retrieval_state,
                    extraction_state,access_requirement,digest,detail)
                VALUES(:url,:host,:kind,:role,:prio,:state,'requires_manual_review',:ret,:ext,'manual',:dig,:detail)
                RETURNING id
            """), {"url": url, "host": host, "kind": kind, "role": role, "prio": 100 - idx, "state": state,
                   "ret": ret, "ext": ext, "dig": dig, "detail": detail})
            conn.execute(text("""
                INSERT INTO attachment_parents(attachment_id,parent_document_id,page_number,priority)
                VALUES(:aid,:pid,1,:prio)
            """), {"aid": aid, "pid": parent, "prio": 100 - idx})

    snapshot = client.get("/attachments").json()
    summary = snapshot["summary"]
    assert summary["manual"] == 5
    assert summary["failed"] == 1
    assert summary["informational_dispositions"] == 2
    assert summary["actionable_review"] == 4
    by_url = {item["url"]: item for item in snapshot["items"]}
    assert by_url["https://fulfilment.gem.gov.in/contract/slafds?a=1"]["review_disposition"] == "informational"
    assert by_url["https://mkp.gem.gov.in/uploaded_documents/1/1/1/OrderItem/BoqDocument/2026/11/1/boq.pdf"]["review_disposition"] == "informational"
    assert by_url["https://fulfilment.gem.gov.in/contract/slafds?a=2"]["review_disposition"] == "actionable"
    assert by_url["https://bidplus.gem.gov.in/bidding/buyer/showcorrigendumpdf/1/1"]["review_disposition"] == "actionable"
    assert by_url["https://bidplus.gem.gov.in/bidding/buyer/showcorrigendumpdf/1/2"]["review_disposition"] == "actionable"
    assert by_url["https://mkp.gem.gov.in/uploaded_documents/1/1/1/OrderItem/BoqDocument/2026/11/1/fail.pdf"]["review_disposition"] == "actionable"


def test_recover_supported_safely_extracts_legacy_doc_attachment(attachment_seed, client, monkeypatch):
    import subprocess
    created = subprocess.run(
        ["/usr/bin/textutil", "-convert", "doc", "-format", "txt", "-stdin", "-stdout"],
        input=f"Bid Number: {REFERENCE}\nAdditional Buyer Terms and Warranty Conditions\n".encode("utf-8"),
        capture_output=True, timeout=15, check=True,
    )
    doc_bytes = created.stdout
    doc_url = (
        f"https://fulfilment.gem.gov.in/contract/slafds?fileDownloadPath="
        f"SLA_UPLOAD_PATH/2026/Nov/{REFERENCE.replace('/', '_')}/CLM0010/terms.doc"
    )
    with database_engine().begin() as conn:
        parent = conn.scalar(text("SELECT id FROM tender_documents WHERE tender_id=:id"), {"id": attachment_seed})
        conn.execute(text("INSERT INTO scan_hosts(host) VALUES('fulfilment.gem.gov.in') ON CONFLICT DO NOTHING"))
        aid = conn.scalar(text("""
            INSERT INTO attachment_inspections(url,host,kind,role,priority,state,outcome,access_requirement,detail)
            VALUES(:url,'fulfilment.gem.gov.in','doc','buyer_terms',60,'manual','requires_manual_review','manual',
                   'This buyer-terms format and endpoint require manual review.')
            RETURNING id
        """), {"url": doc_url})
        conn.execute(text("""
            INSERT INTO attachment_parents(attachment_id,parent_document_id,page_number,priority)
            VALUES(:aid,:pid,1,60)
        """), {"aid": aid, "pid": parent})

    assert client.post("/attachments/actions", json={"action": "recover_supported"}).json()["queued"] == 1
    monkeypatch.setattr(linked, "check_robots", lambda *_: None)
    monkeypatch.setattr(linked, "public_get", lambda *_a, **_k: doc_bytes)
    assert linked.process_one_attachment()
    detail = client.get(f"/attachments/{aid}").json()
    assert detail["digest"] == sha256(doc_bytes).hexdigest()
    assert detail["extraction_state"] == "extracted"
    assert detail["findings"]["fields"]["bid_reference"]["value"] == REFERENCE
    assert detail["review_reason"] == "supporting_terms_need_context"
    assert detail["review_disposition"] == "informational"
    assert client.get(f"/attachments/{aid}/original").content == doc_bytes


def test_confirmed_blank_scan_page_moves_to_informational_disposition_preserving_original_and_history(
    attachment_seed, client, monkeypatch
):
    from critical_app.attachment_ocr import OCR_RECOVERY_VERSION, PREVIOUS_OCR_RECOVERY_VERSION, UNREAD_PAGE_NOTE

    # Build a 2-page PDF: page 1 has readable text, page 2 is a near-blank white raster scan (duplex reverse side).
    white = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 32, 48), False)
    white.clear_with(255)
    with pymupdf.open() as pdf:
        p1 = pdf.new_page()
        p1.insert_text((40, 50), "General Terms and Conditions for Medical Equipment Tender")
        p2 = pdf.new_page()
        p2.insert_image(p2.rect, pixmap=white)
        blank_duplex_bytes = pdf.tobytes()
    blank_digest = sha256(blank_duplex_bytes).hexdigest()
    keep_original(document_path(blank_digest), blank_duplex_bytes)

    corr_bytes = make_pdf([])
    corr_digest = sha256(corr_bytes).hexdigest()
    keep_original(document_path(corr_digest), corr_bytes)

    blank_url = (
        f"https://fulfilment.gem.gov.in/contract/slafds?fileDownloadPath="
        f"SLA_UPLOAD_PATH/2026/Sep/{REFERENCE.replace('/', '_')}/CLM0010/duplex.pdf"
    )
    material_corr_url = "https://bidplus.gem.gov.in/bidding/buyer/showcorrigendumpdf/4735888/9856752"
    restricted_corr_url = "https://bidplus.gem.gov.in/bidding/buyer/showcorrigendumpdf/4567890/9407874"

    with database_engine().begin() as conn:
        parent = conn.scalar(text("SELECT id FROM tender_documents WHERE tender_id=:id"), {"id": attachment_seed})
        for host in ("fulfilment.gem.gov.in", "bidplus.gem.gov.in"):
            conn.execute(text("INSERT INTO scan_hosts(host) VALUES(:h) ON CONFLICT DO NOTHING"), {"h": host})
        conn.execute(text("""
            INSERT INTO document_files(digest,kind,bytes,findings)
            VALUES(:digest,'pdf',:size,CAST(:findings AS jsonb))
        """), {
            "digest": blank_digest, "size": len(blank_duplex_bytes),
            "findings": json.dumps({
                "items": [], "fields": {}, "destinations": [],
                "notes": [UNREAD_PAGE_NOTE],
                "parser_version": "official-layout-10",
                "ocr_recovery_version": OCR_RECOVERY_VERSION,
            }),
        })
        conn.execute(text("""
            INSERT INTO document_files(digest,kind,bytes,findings)
            VALUES(:digest,'pdf',:size,'{}')
        """), {"digest": corr_digest, "size": len(corr_bytes)})
        # Seed historical OCR checkpoints (ocr-1 and ocr-2 confirming near-blank reverse side on page 2).
        conn.execute(text("""
            INSERT INTO attachment_page_checkpoints(digest,parser_version,page_number,checkpoint)
            VALUES
              (:d,:v1,1,CAST(:cp1 AS jsonb)),
              (:d,:v1,2,CAST(:cp2 AS jsonb)),
              (:d,:v2,2,CAST(:cp3 AS jsonb))
        """), {
            "d": blank_digest,
            "v1": PREVIOUS_OCR_RECOVERY_VERSION,
            "v2": OCR_RECOVERY_VERSION,
            "cp1": json.dumps({"page_number": 1, "status": "native_text", "reason": "readable_text_layer", "native_characters": 57, "extracted_characters": 57}),
            "cp2": json.dumps({"page_number": 2, "status": "unread", "reason": "ocr_text_below_threshold", "native_characters": 0, "extracted_characters": 0}),
            "cp3": json.dumps({"page_number": 2, "status": "unread", "reason": "near_blank_scan_no_readable_text", "native_characters": 0, "extracted_characters": 0, "interior_dark_fraction": 0.0000527, "image_count": 1, "raster_fraction_estimate": 1}),
        })
        blank_id = conn.scalar(text("""
            INSERT INTO attachment_inspections(url,host,kind,role,priority,state,outcome,retrieval_state,
                extraction_state,verification_state,access_requirement,digest,recovery_method,detail)
            VALUES(:url,'fulfilment.gem.gov.in','pdf','buyer_terms',80,'manual','requires_manual_review','downloaded',
                'ocr_required','unresolved','public_robots_required',:digest,:ocr,
                'At least one page remains unread after bounded text and OCR processing.')
            RETURNING id
        """), {"url": blank_url, "digest": blank_digest, "ocr": OCR_RECOVERY_VERSION})
        mat_id = conn.scalar(text("""
            INSERT INTO attachment_inspections(url,host,kind,role,priority,state,outcome,retrieval_state,
                extraction_state,verification_state,access_requirement,digest,detail)
            VALUES(:url,'bidplus.gem.gov.in','pdf','corrigendum',70,'manual','requires_manual_review','official_alternative',
                'extracted','unresolved','manual',:digest,
                'An institutional copy matches the issuer’s published SHA-256. The material terms still need review.')
            RETURNING id
        """), {"url": material_corr_url, "digest": corr_digest})
        rest_id = conn.scalar(text("""
            INSERT INTO attachment_inspections(url,host,kind,role,priority,state,outcome,retrieval_state,
                extraction_state,verification_state,access_requirement,digest,detail)
            VALUES(:url,'bidplus.gem.gov.in','pdf','corrigendum',60,'manual','requires_manual_review','pending',
                'pending','pending','manual',NULL,
                'This buyer-view corrigendum needs review in the official portal.')
            RETURNING id
        """), {"url": restricted_corr_url})
        for aid, prio in ((blank_id, 80), (mat_id, 70), (rest_id, 60)):
            conn.execute(text("""
                INSERT INTO attachment_parents(attachment_id,parent_document_id,page_number,priority)
                VALUES(:aid,:pid,1,:prio)
            """), {"aid": aid, "pid": parent, "prio": prio})

    before = client.get("/attachments").json()["summary"]
    assert before["actionable_review"] == 3
    assert before["informational_dispositions"] == 0
    assert before["ocr_required"] == 1

    # Recover supported queues ONLY the confirmed blank-page PDF, leaving both corrigenda untouched.
    resp = client.post("/attachments/actions", json={"action": "recover_supported"}).json()
    assert resp["queued"] == 1
    assert linked.process_one_attachment()
    assert linked.process_one_attachment() is False

    after_snap = client.get("/attachments").json()
    after = after_snap["summary"]
    assert after["actionable_review"] == 2
    assert after["informational_dispositions"] == 1
    assert after["ocr_required"] == 0

    detail = client.get(f"/attachments/{blank_id}").json()
    assert detail["extraction_state"] == "extracted"
    assert detail["outcome"] == "blank_page_confirmed"
    assert detail["review_reason"] == "blank_page_confirmed"
    assert detail["review_disposition"] == "informational"
    assert detail["digest"] == blank_digest
    assert detail["findings"]["confirmed_blank_pages"] == [2]
    assert UNREAD_PAGE_NOTE not in detail["findings"]["notes"]
    assert client.get(f"/attachments/{blank_id}/original").content == blank_duplex_bytes
    # Extraction checkpoint history is preserved untouched.
    with database_engine().connect() as conn:
        cp_count = conn.scalar(text(
            "SELECT count(*) FROM attachment_page_checkpoints WHERE digest=:d"
        ), {"d": blank_digest})
        assert cp_count == 3

    # Corrigenda remain strictly in actionable_review with exact original classifications.
    mat_detail = client.get(f"/attachments/{mat_id}").json()
    assert mat_detail["review_reason"] == "material_terms_need_confirmation"
    assert mat_detail["review_disposition"] == "actionable"
    rest_detail = client.get(f"/attachments/{rest_id}").json()
    assert rest_detail["review_reason"] == "official_access_restricted"
    assert rest_detail["review_disposition"] == "actionable"


def test_pdf_attachment_durable_checkpoints_resume_beyond_page_limit(attachment_seed, client, monkeypatch):
    from critical_app import document_extract

    with pymupdf.open() as pdf:
        p1 = pdf.new_page()
        p1.insert_text((40, 50), f"Bid Number: {REFERENCE}")
        p1.insert_text((40, 80), "Item Category: Syringe Pump")
        p2 = pdf.new_page()
        p2.insert_text((40, 50), "General specification terms page 2 for procurement.")
        p3 = pdf.new_page()
        p3.insert_text((40, 50), "Item Category: Bi-Phasic Defibrillator")
        pdf_bytes = pdf.tobytes()

    pdf_digest = sha256(pdf_bytes).hexdigest()
    keep_original(document_path(pdf_digest), pdf_bytes)
    pdf_url = "https://mkp.gem.gov.in/uploaded_documents/51/16/877/OrderItem/BoqDocument/2026/12/06/large-boq.pdf"

    with database_engine().begin() as conn:
        parent = conn.scalar(text("SELECT id FROM tender_documents WHERE tender_id=:id"), {"id": attachment_seed})
        conn.execute(text("INSERT INTO scan_hosts(host) VALUES('mkp.gem.gov.in') ON CONFLICT DO NOTHING"))
        conn.execute(text("""
            INSERT INTO document_files(digest,kind,bytes,findings)
            VALUES(:digest,'pdf',:size,'{"items":[],"fields":{},"notes":[]}')
        """), {"digest": pdf_digest, "size": len(pdf_bytes)})
        aid = conn.scalar(text("""
            INSERT INTO attachment_inspections(url,host,kind,role,priority,state,retrieval_state,access_requirement,digest)
            VALUES(:url,'mkp.gem.gov.in','pdf','boq_document',90,'queued','downloaded','public_robots_required',:digest)
            RETURNING id
        """), {"url": pdf_url, "digest": pdf_digest})
        conn.execute(text("""
            INSERT INTO attachment_parents(attachment_id,parent_document_id,page_number,priority)
            VALUES(:aid,:pid,1,90)
        """), {"aid": aid, "pid": parent})

    orig_extract = document_extract.extract_document
    monkeypatch.setattr(
        linked,
        "extract_document",
        lambda blob, kind, **kw: orig_extract(blob, kind, max_pages=2, **kw),
    )

    # Pass 1 inspects pages 1-2, persists window checkpoint, and re-queues for page 3.
    assert linked.process_one_attachment()
    mid = client.get(f"/attachments/{aid}").json()
    assert mid["state"] == "queued"
    assert mid["findings"]["document_coverage"]["resumable"] is True
    assert mid["findings"]["document_coverage"]["next_cursor"] == {"page": 3}

    # Pass 2 resumes at page 3, recovers Bi-Phasic Defibrillator without duplicating Syringe Pump, and completes.
    assert linked.process_one_attachment()
    done = client.get(f"/attachments/{aid}").json()
    assert done["state"] == "processed"
    assert done["outcome"] == "tender_updated"
    assert done["findings"]["document_coverage"]["complete"] is True
    assert done["findings"]["document_coverage"]["resumable"] is False
    assert [(i["category"], i["location"]) for i in done["findings"]["items"]] == [
        ("INFUSION_PUMPS", "Page 1"),
        ("DEFIBRILLATORS", "Page 3"),
    ]
    with database_engine().connect() as conn:
        cats = conn.scalars(text("SELECT category_key FROM tender_items ORDER BY category_key")).all()
        assert cats == ["DEFIBRILLATORS", "INFUSION_PUMPS"]
