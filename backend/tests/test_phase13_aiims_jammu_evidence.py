"""Phase 13 Section 7 regression tests: AIIMS Jammu filename-to-GeM reconciliation and quotation date safety."""

from hashlib import sha256
import json

import pymupdf
import pytest
from sqlalchemy import text

from critical_app import auto_verify as worker
from critical_app.adapters import aiims_jammu
from critical_app.adapters.listings import stable_hash
from critical_app.adapters.types import FetchedPage
from critical_app.auto_verify_evidence import persist_document
from critical_app.database import database_engine
from critical_app.document_extract import PARSER_VERSION, extract_document
from tests.test_foundation import migrate, test_schema  # noqa: F401


def _make_pdf(lines: list[str]) -> bytes:
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((36, 42), "\n".join(lines))
        return doc.tobytes()


def _make_blank_image_pdf() -> bytes:
    """Create a 0-extractable-text image-only PDF simulating an OKEN Scanner CFQ/CFO scan."""
    with pymupdf.open() as doc:
        page = doc.new_page(width=595, height=842)
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 120, 160), False)
        pix.set_rect(pix.irect, (255, 255, 255))
        page.insert_image(pymupdf.Rect(0, 0, 595, 842), pixmap=pix)
        return doc.tobytes()


def _seed_sources(conn) -> None:
    conn.exec_driver_sql("""
        INSERT INTO sources(key, name, url, region, status) VALUES
          ('gem', 'GeM', 'https://bidplus.gem.gov.in/all-bids', NULL, 'partial'),
          ('aiims-jammu', 'AIIMS Jammu', 'https://www.aiimsjammu.edu.in/tenders-new/', 'jammu-and-kashmir', 'partial')
        ON CONFLICT (key) DO UPDATE SET status = EXCLUDED.status;
    """)


def _seed_legacy_aiims_jammu_tender(
    conn,
    *,
    official_id: str,
    title: str,
    url: str,
    category_key: str | None = None,
) -> tuple[str, dict]:
    tid = conn.execute(
        text("""
            INSERT INTO tenders(identity_namespace, official_id, title, source_key, url)
            VALUES ('aiims-jammu', :oid, :title, 'aiims-jammu', :url)
            RETURNING id
        """),
        {"oid": official_id, "title": title, "url": url},
    ).scalar_one()
    if category_key:
        conn.execute(
            text("""
                INSERT INTO tender_items(tender_id, item_key, description, category_key, classification, evidence, evidence_url)
                VALUES (:id, :ikey, :desc, :cat, 'review', 'Listing title only.', :listing)
            """),
            {
                "id": tid,
                "ikey": f"listing:{category_key}",
                "desc": title,
                "cat": category_key,
                "listing": aiims_jammu.TENDERS_URL,
            },
        )
    job = conn.execute(
        text("INSERT INTO verification_jobs(tender_id, action) VALUES (:id, 'verify') RETURNING id, tender_id, action"),
        {"id": tid},
    ).mappings().one()
    return tid, dict(job)


# ---------------------------------------------------------------------------
# 1. Pure Helpers: Page-1 Item Category & AIIMS Jammu Issuer Verification
# ---------------------------------------------------------------------------

def test_extract_gem_pdf_item_category_ignores_gemarpts_suggestions():
    vent_pdf = _make_pdf([
        "Bid Details",
        "Bid Number: GEM/2025/B/6801364",
        "Item Category",
        "High End Ventilator",
        "GeMARPTS / Searched Result generated in GeMARPTS",
        "High End Multipara Monitor (V2), Multipara Monitor - Low End",
    ])
    assert aiims_jammu.extract_gem_pdf_item_category(vent_pdf) == "High End Ventilator"

    monitor_pdf = _make_pdf([
        "Bid Details",
        "Item Category",
        "High End Monitors with Automated Integrated ICU",
        "Monitoring and Charting System with Accessories",
        "GeMARPTS / Searched Strings used in GeMARPTS",
        "Advance Fire Monitor (V2)",
    ])
    assert aiims_jammu.extract_gem_pdf_item_category(monitor_pdf) == (
        "High End Monitors with Automated Integrated ICU Monitoring and Charting System with Accessories"
    )

    crrt_pdf = _make_pdf(["Bid Number: GEM/2026/B/7406673", "Item Category: CRRT MACHINE"])
    assert aiims_jammu.extract_gem_pdf_item_category(crrt_pdf) == "CRRT MACHINE"
    assert aiims_jammu.extract_gem_pdf_item_category(b"not-a-pdf") is None


def test_pdf_confirms_aiims_jammu_strict_issuer_matching():
    assert aiims_jammu.pdf_confirms_aiims_jammu(
        {
            "organization": {"value": "All India Institute Of Medical Sciences (aiims)"},
            "office": {"value": "Jammu"},
        },
        [],
    )
    assert aiims_jammu.pdf_confirms_aiims_jammu(
        {"buyer": {"value": "AIIMS"}},
        [{"address": "181134, All India Institute Of Medical Science, Vijaypur, Jammu"}],
    )
    # Reject other AIIMS campuses and unrelated buyers
    assert not aiims_jammu.pdf_confirms_aiims_jammu(
        {
            "organization": {"value": "All India Institute Of Medical Sciences (aiims)"},
            "office": {"value": "Rishikesh"},
        },
        [],
    )
    assert not aiims_jammu.pdf_confirms_aiims_jammu(
        {
            "organization": {"value": "All India Institute Of Medical Sciences (aiims)"},
            "office": {"value": "Raipur"},
        },
        [],
    )
    assert not aiims_jammu.pdf_confirms_aiims_jammu(
        {"organization": {"value": "Bharat Heavy Electricals Limited"}, "office": {"value": "Jammu"}},
        [],
    )
    assert not aiims_jammu.pdf_confirms_aiims_jammu({}, [])


# ---------------------------------------------------------------------------
# 2. Evidence-Backed Filename-to-GeM-ID Reconciliation in persist_document()
# ---------------------------------------------------------------------------

def test_reconciles_standalone_legacy_filename_and_preserves_subsequent_identity_gate(
    test_schema, monkeypatch, tmp_path
):
    """Legacy GeM-Bidding-8485742-1-1.pdf reconciles cleanly to GEM/2025/B/6801364, and a later wrong PDF fails."""
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2025/10/GeM-Bidding-8485742-1-1.pdf"
    blob = _make_pdf([
        "Bid Number: GEM/2025/B/6801364",
        "Dated: 17-10-2025",
        "Bid End Date/Time: 14-11-2025 13:00:00",
        "Organisation Name: All India Institute Of Medical Sciences (aiims)",
        "Office Name: Jammu",
        "Total Quantity: 6",
        "Item Category: High End Ventilator",
        "Consignee Address: 184120, All India Institute Of Medical Science, Vijaypur, Jammu, 184120",
    ])
    digest = sha256(blob).hexdigest()
    findings = extract_document(blob, "pdf", allow_ocr=False)

    with database_engine().begin() as conn:
        _seed_sources(conn)
        tid, job = _seed_legacy_aiims_jammu_tender(
            conn,
            official_id="GeM-Bidding-8485742-1-1.pdf",
            title="Tender for the purchase of HIGH-END VENTILATOR for DEPARTMENT OF CTVS AIIMS Jammu",
            url=url,
            category_key="VENTILATORS",
        )
        tender = worker.lock_tender(conn, tid)
        result = persist_document(conn, job, tender, {"kind": "document", "url": url}, blob, "pdf", digest, findings)
        assert result[0] == "complete"
        assert result[1] is None

        row = conn.execute(
            text("SELECT official_id, verified_reference, review_state, deadline_verified, auto_verification_conflict FROM tenders WHERE id=:id"),
            {"id": tid},
        ).mappings().one()
        assert row["official_id"] == "GeM-Bidding-8485742-1-1.pdf"
        assert row["verified_reference"] == "GEM/2025/B/6801364"
        assert row["review_state"] == "confirmed"
        assert row["deadline_verified"] is True
        assert row["auto_verification_conflict"] is False

        reconciled_ev = conn.execute(
            text("SELECT value, excerpt FROM verification_evidence WHERE tender_id=:id AND field='reconciled_gem_reference'"),
            {"id": tid},
        ).one()
        assert reconciled_ev[0] == "GEM/2025/B/6801364"
        assert "8485742" in reconciled_ev[1]
        assert conn.execute(
            text("SELECT region_key FROM tender_regions WHERE tender_id=:id"), {"id": tid}
        ).scalar_one() == "jammu-and-kashmir"

        # Identity validation is NEVER disabled: once verified_reference is set, a different PDF MUST fail!
        wrong_blob = _make_pdf([
            "Bid Number: GEM/2025/B/9999999",
            "Dated: 17-10-2025",
            "Organisation Name: All India Institute Of Medical Sciences (aiims)",
            "Office Name: Jammu",
            "Item Category: High End Ventilator",
        ])
        wrong_findings = extract_document(wrong_blob, "pdf", allow_ocr=False)
        reloaded = worker.lock_tender(conn, tid)
        bad_result = persist_document(
            conn, job, reloaded, {"kind": "document", "url": url},
            wrong_blob, "pdf", sha256(wrong_blob).hexdigest(), wrong_findings,
        )
        assert bad_result[0] == "partial"
        assert bad_result[1] == "IDENTITY_MISMATCH"


def test_reconciles_custom_item_category_legacy_tender_without_fabricating_items(
    test_schema, monkeypatch, tmp_path
):
    """Legacy GeM-Bidding-8483966.pdf reconciles to GEM/2025/B/6799845 while keeping custom item unconfirmed."""
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2025/11/05/GeM-Bidding-8483966.pdf"
    blob = _make_pdf([
        "Bid Number: GEM/2025/B/6799845",
        "Dated: 17-10-2025",
        "Bid End Date/Time: 14-11-2025 18:00:00",
        "Organisation Name: All India Institute Of Medical Sciences (aiims)",
        "Office Name: Jammu",
        "Total Quantity: 6",
        "Item Category",
        "High End Monitors with Automated Integrated ICU Monitoring and Charting System with Accessories",
        "GeMARPTS / Searched Strings used in GeMARPTS",
        "Consignee Address: 181134, All India Institute Of Medical Science, Vijaypur, Jammu, 181134",
    ])
    digest = sha256(blob).hexdigest()
    # Explicitly simulate extract_document returning items=[] (custom GeM Item Category awaiting spec check)
    findings = {
        "parser_version": PARSER_VERSION,
        "fields": {
            "bid_reference": {"value": "GEM/2025/B/6799845", "location": "Page 1"},
            "publication_date": {"value": "17-10-2025", "location": "Page 1"},
            "submission_deadline": {"value": "14-11-2025 18:00:00", "location": "Page 1"},
            "organization": {"value": "All India Institute Of Medical Sciences (aiims)", "location": "Page 1"},
            "buyer": {"value": "All India Institute Of Medical Sciences (aiims)", "location": "Page 1"},
            "office": {"value": "Jammu", "location": "Page 1"},
        },
        "items": [],
        "destinations": [
            {"address": "181134, All India Institute Of Medical Science, Vijaypur, Jammu, 181134", "location": "Page 5"}
        ],
        "notes": [],
    }

    with database_engine().begin() as conn:
        _seed_sources(conn)
        tid, job = _seed_legacy_aiims_jammu_tender(
            conn,
            official_id="GeM-Bidding-8483966.pdf",
            title="Tender for the purchase of HIGH END MONITOR for Department of CTVS of AIIMS Jammu",
            url=url,
            category_key="PATIENT_MONITORS",
        )
        tender = worker.lock_tender(conn, tid)
        result = persist_document(conn, job, tender, {"kind": "document", "url": url}, blob, "pdf", digest, findings)
        assert result == (
            "partial",
            "ITEM_UNCONFIRMED",
            "No unambiguous qualifying purchase line was found in this document.",
        )
        row = conn.execute(
            text("SELECT verified_reference, review_state, deadline_verified FROM tenders WHERE id=:id"),
            {"id": tid},
        ).mappings().one()
        assert row["verified_reference"] == "GEM/2025/B/6799845"
        assert row["review_state"] == "review"
        assert row["deadline_verified"] is True


def test_reconciles_duplicate_mirror_to_duplicate_reference_without_double_counting(
    test_schema, monkeypatch, tmp_path
):
    """Legacy GeM-Bidding-10167158-3.pdf with canonical GEM/2026/B/8275287 routes to DUPLICATE_REFERENCE."""
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10167158-3.pdf"
    blob = _make_pdf([
        "Bid Number: GEM/2026/B/8275287",
        "Dated: 19-11-2026",
        "Bid End Date/Time: 17-12-2026 18:00:00",
        "Organisation Name: All India Institute Of Medical Sciences (aiims)",
        "Office Name: Jammu",
        "Total Quantity: 10",
        "Item Category: ICU Ventilators (V2) (Q2)",
        "Consignee Address: 181134, All India Institute Of Medical Science, Vijaypur, Jammu, 181134",
    ])
    digest = sha256(blob).hexdigest()
    findings = extract_document(blob, "pdf", allow_ocr=False)

    with database_engine().begin() as conn:
        _seed_sources(conn)
        conn.execute(text("""
            INSERT INTO tenders(identity_namespace, official_id, verified_reference, title, source_key, url,
                                review_state, procurement_status, deadline, deadline_verified, verification_at)
            VALUES ('gem:issuer-id:GEM/2026/B/8275287', 'GEM/2026/B/8275287', 'GEM/2026/B/8275287',
                    'Ventilators · GEM/2026/B/8275287', 'gem',
                    'https://bidplus.gem.gov.in/showbidDocument/10167158',
                    'confirmed', 'open', '2026-12-17 18:00:00+05:30', true, now())
        """))
        tid, job = _seed_legacy_aiims_jammu_tender(
            conn,
            official_id="GeM-Bidding-10167158-3.pdf",
            title="Tender for the purchase of ICU Ventilator for Department of CTVS & Peaditric Medicine of AIIMS Jammu",
            url=url,
            category_key="VENTILATORS",
        )
        tender = worker.lock_tender(conn, tid)
        result = persist_document(conn, job, tender, {"kind": "document", "url": url}, blob, "pdf", digest, findings)
        assert result[0] == "partial"
        assert result[1] == "DUPLICATE_REFERENCE"

        row = conn.execute(
            text("SELECT verified_reference, review_state, auto_verification_conflict FROM tenders WHERE id=:id"),
            {"id": tid},
        ).mappings().one()
        assert row["verified_reference"] is None
        assert row["review_state"] == "review"
        assert row["auto_verification_conflict"] is True

        # Zero duplicate confirmed items on the mirror record!
        confirmed_items = conn.execute(
            text("SELECT count(*) FROM tender_items WHERE tender_id=:id AND classification='confirmed'"),
            {"id": tid},
        ).scalar_one()
        assert confirmed_items == 0
        dup_val = conn.execute(
            text("SELECT value FROM verification_evidence WHERE tender_id=:id AND field='duplicate_reference'"),
            {"id": tid},
        ).scalar_one()
        assert dup_val == "GEM/2026/B/8275287"


# ---------------------------------------------------------------------------
# 3. Rejection of Contradictory & Ambiguous Documents (Real-World Mislinks)
# ---------------------------------------------------------------------------

def test_rejects_contradictory_crrt_pdf_linked_to_ventilator_listing(
    test_schema, monkeypatch, tmp_path
):
    """Real-world regression for GeM-Bidding-9180770-1-1.pdf: listing says ICU VENTILATOR, PDF is CRRT MACHINE."""
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/04/GeM-Bidding-9180770-1-1.pdf"
    blob = _make_pdf([
        "Bid Number: GEM/2026/B/7406673",
        "Dated: 06-04-2026",
        "Bid End Date/Time: 29-04-2026 12:00:00",
        "Organisation Name: All India Institute Of Medical Sciences (aiims)",
        "Office Name: Jammu",
        "Total Quantity: 2",
        "Item Category",
        "CRRT MACHINE",
        "GeMARPTS / Searched Strings used in GeMARPTS",
        "CRRT MACHINE",
        "Consignee Address: 181134, All India Institute Of Medical Science, Vijaypur, Jammu, 181134",
    ])
    digest = sha256(blob).hexdigest()
    findings = extract_document(blob, "pdf", allow_ocr=False)

    with database_engine().begin() as conn:
        _seed_sources(conn)
        tid, job = _seed_legacy_aiims_jammu_tender(
            conn,
            official_id="GeM-Bidding-9180770-1-1.pdf",
            title="Tender for the purchase of ICU VENTILATOR HIGH END for Department of ANAESTHESIOLOGY & GENERAL MEDICINE of AIIMS Jammu",
            url=url,
            category_key="VENTILATORS",
        )
        tender = worker.lock_tender(conn, tid)
        result = persist_document(conn, job, tender, {"kind": "document", "url": url}, blob, "pdf", digest, findings)
        assert result[0] == "partial"
        assert result[1] == "IDENTITY_MISMATCH"
        assert "CRRT MACHINE" in result[2]
        assert "VENTILATORS" in result[2]

        # Must remain untouched in human review with zero mutated fields or attached contradictory documents
        row = conn.execute(
            text("SELECT verified_reference, review_state, deadline, deadline_verified FROM tenders WHERE id=:id"),
            {"id": tid},
        ).mappings().one()
        assert row["verified_reference"] is None
        assert row["review_state"] == "review"
        assert row["deadline"] is None
        assert row["deadline_verified"] is False
        assert conn.execute(
            text("SELECT count(*) FROM tender_documents WHERE tender_id=:id"), {"id": tid}
        ).scalar_one() == 0


def test_rejects_cross_source_doc_id_contradiction_wrong_issuer_and_unsafe_steps(
    test_schema, monkeypatch, tmp_path
):
    """Reject showbidDocument/<id> conflict, non-AIIMS-Jammu office, related steps, RA IDs, and non-GeM filenames."""
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10167158-3.pdf"

    with database_engine().begin() as conn:
        _seed_sources(conn)
        # Canonical GeM says doc ID 10167158 belongs to GEM/2026/B/8275287
        conn.execute(text("""
            INSERT INTO tenders(identity_namespace, official_id, verified_reference, title, source_key, url, review_state)
            VALUES ('gem:issuer-id:GEM/2026/B/8275287', 'GEM/2026/B/8275287', 'GEM/2026/B/8275287',
                    'Ventilators · GEM/2026/B/8275287', 'gem',
                    'https://bidplus.gem.gov.in/showbidDocument/10167158', 'confirmed')
        """))
        tid, job = _seed_legacy_aiims_jammu_tender(
            conn,
            official_id="GeM-Bidding-10167158-3.pdf",
            title="Tender for the purchase of ICU Ventilator for AIIMS Jammu",
            url=url,
            category_key="VENTILATORS",
        )
        tender = worker.lock_tender(conn, tid)

        # (a) Contradictory GeM bid number vs showbidDocument/10167158 -> IDENTITY_MISMATCH
        conflict_pdf = _make_pdf([
            "Bid Number: GEM/2026/B/9999999",
            "Organisation Name: All India Institute Of Medical Sciences (aiims)",
            "Office Name: Jammu",
            "Item Category: ICU Ventilators (V2)",
        ])
        res_doc_id = persist_document(
            conn, job, tender, {"kind": "document", "url": url},
            conflict_pdf, "pdf", sha256(conflict_pdf).hexdigest(),
            extract_document(conflict_pdf, "pdf", allow_ocr=False),
        )
        assert res_doc_id[0] == "partial" and res_doc_id[1] == "IDENTITY_MISMATCH"
        assert "GEM/2026/B/8275287" in res_doc_id[2]

        # (b) Wrong AIIMS campus (Rishikesh instead of Jammu) -> IDENTITY_MISMATCH
        rishikesh_url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-99999999.pdf"
        tid2, job2 = _seed_legacy_aiims_jammu_tender(
            conn,
            official_id="GeM-Bidding-99999999.pdf",
            title="Tender for the purchase of ICU Ventilator for AIIMS Jammu",
            url=rishikesh_url,
            category_key="VENTILATORS",
        )
        tender2 = worker.lock_tender(conn, tid2)
        wrong_campus_pdf = _make_pdf([
            "Bid Number: GEM/2026/B/8888888",
            "Organisation Name: All India Institute Of Medical Sciences (aiims)",
            "Office Name: Rishikesh",
            "Item Category: ICU Ventilators (V2)",
        ])
        res_campus = persist_document(
            conn, job2, tender2, {"kind": "document", "url": rishikesh_url},
            wrong_campus_pdf, "pdf", sha256(wrong_campus_pdf).hexdigest(),
            extract_document(wrong_campus_pdf, "pdf", allow_ocr=False),
        )
        assert res_campus[0] == "partial" and res_campus[1] == "IDENTITY_MISMATCH"
        assert "AIIMS Jammu" in res_campus[2]

        # (c) Related step, Reverse Auction /R/ ID, and non-GeM filename MUST NOT reconcile
        valid_pdf = _make_pdf([
            "Bid Number: GEM/2026/B/8888888",
            "Organisation Name: All India Institute Of Medical Sciences (aiims)",
            "Office Name: Jammu",
            "Item Category: ICU Ventilators (V2)",
        ])
        valid_findings = extract_document(valid_pdf, "pdf", allow_ocr=False)
        res_related = persist_document(
            conn, job2, tender2, {"kind": "related", "url": rishikesh_url},
            valid_pdf, "pdf", sha256(valid_pdf).hexdigest(), valid_findings,
        )
        assert res_related[0] == "partial" and res_related[1] == "IDENTITY_MISMATCH"

        ra_findings = {
            **valid_findings,
            "fields": {**valid_findings["fields"], "bid_reference": {"value": "GEM/2026/R/8888888", "location": "Page 1"}},
        }
        res_ra = persist_document(
            conn, job2, tender2, {"kind": "document", "url": rishikesh_url},
            valid_pdf, "pdf", sha256(valid_pdf).hexdigest(), ra_findings,
        )
        assert res_ra[0] == "partial" and res_ra[1] == "IDENTITY_MISMATCH"

        non_gem_url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/enit-ventilator.pdf"
        tid3, job3 = _seed_legacy_aiims_jammu_tender(
            conn,
            official_id="enit-ventilator.pdf",
            title="Tender for the purchase of ICU Ventilator for AIIMS Jammu",
            url=non_gem_url,
            category_key="VENTILATORS",
        )
        res_non_gem = persist_document(
            conn, job3, worker.lock_tender(conn, tid3), {"kind": "document", "url": non_gem_url},
            valid_pdf, "pdf", sha256(valid_pdf).hexdigest(), valid_findings,
        )
        assert res_non_gem[0] == "partial" and res_non_gem[1] == "IDENTITY_MISMATCH"


def test_aiims_jammu_adapter_prefers_active_canonical_gem_over_excluded_mirror(test_schema):
    """After excluding a legacy duplicate mirror, fresh AIIMS Jammu scans link directly to canonical GeM."""
    migrate()
    adapter = aiims_jammu.AIIMSJammuAdapter()
    page = adapter.plan()[0]
    url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10183834.pdf"

    with database_engine().begin() as conn:
        _seed_sources(conn)
        gem_tid = conn.execute(text("""
            INSERT INTO tenders(identity_namespace, official_id, verified_reference, title, source_key, url, review_state)
            VALUES ('gem:issuer-id:GEM/2026/B/8289539', 'GEM/2026/B/8289539', 'GEM/2026/B/8289539',
                    'Syringe and infusion pumps · GEM/2026/B/8289539', 'gem',
                    'https://bidplus.gem.gov.in/showbidDocument/10183834', 'confirmed')
            RETURNING id
        """)).scalar_one()
        conn.execute(text("""
            INSERT INTO tenders(identity_namespace, official_id, title, source_key, url, review_state)
            VALUES ('aiims-jammu', 'GeM-Bidding-10183834.pdf', 'Legacy duplicate mirror',
                    'aiims-jammu', :url, 'excluded')
        """), {"url": url})

        html = (
            '<table id="tablepress-2"><thead><tr><th>Upload Date</th><th>Title of Tender</th><th>Download</th></tr></thead>'
            f'<tbody><tr><td>23.11.2026</td><td>Tender for the purchase of Volumetric Infusion Pump for AIIMS Jammu</td>'
            f'<td><a href="{url}">PDF</a></td></tr></tbody></table>'
        )
        notices = aiims_jammu.parse_tenders_new(html, page)
        persisted = adapter.persist(conn.connection.driver_connection, FetchedPage(notices, len(html), stable_hash(html), page))
        assert persisted.tender_ids == [str(gem_tid)]


# ---------------------------------------------------------------------------
# 4. Handwritten & Blank AIIMS Jammu Quotation PDF Safety Tests
# ---------------------------------------------------------------------------

def test_quotations_parser_never_invents_deadlines_or_false_equipment_signals():
    """Live-like /all-quotations/ rows (incl. Last Date in title & non-qualifying items) never promote deadlines."""
    html = (
        '<table id="tablepress-7"><thead><tr><th>Upload Date</th><th>Title</th><th>Download</th></tr></thead><tbody>'
        '<tr><td>03.07.2026</td>'
        '<td>Call for objection against procurement of &ldquo;AMIKA Enteral Feeding Pump&rdquo;</td>'
        '<td><a href="https://www.aiimsjammu.edu.in/wp-content/uploads/2026/08/CFO-Amika-Enteral-Feeding-pump-1.pdf">PDF</a></td></tr>'
        '<tr><td>24.07.2026</td>'
        '<td>CFQ for purchase of Equipment/Items for the Department of Surgical Oncology</td>'
        '<td><a href="https://www.aiimsjammu.edu.in/wp-content/uploads/2026/07/CFQ-Surgical-Oncology.pdf">PDF</a></td></tr>'
        '<tr><td>29.04.2026</td>'
        '<td>Notice Inviting Quotation (NIQ) for Proper servicing and maintenance of the Centralized RO Plant Last Date : 11/05/2026 '
        '<a href="https://www.aiimsjammu.edu.in/wp-content/uploads/2026/05/Corrigendum-of-CRO.pdf">Corrigendum</a></td>'
        '<td><a href="https://www.aiimsjammu.edu.in/wp-content/uploads/2026/04/NIQ-of-CRO-for-approval1.pdf">PDF</a></td></tr>'
        '</tbody></table>'
    )
    rows = aiims_jammu.parse_all_quotations(html)
    assert len(rows) == 3
    for row in rows:
        # Upload date is recorded as listed_start_date ONLY; closing deadline is NEVER inferred from table metadata
        assert "listed_end_date" not in row
        assert "deadline" not in row
        assert row["categories"] == []
    assert rows[0]["kind"] == "supplemental"
    assert rows[2]["corrigendum_link_count"] == 1
    assert rows[2]["linked_notices"][0]["url"].endswith("/Corrigendum-of-CRO.pdf")


def test_scanned_handwritten_and_blank_slot_quotation_pdfs_never_invent_dates(
    test_schema, monkeypatch, tmp_path
):
    """Both 0-char image scans and blank-slot digital quotation templates keep deadline=None and deadline_verified=False."""
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))

    # 1. Image-only scanned quotation PDF (simulating OKEN Scanner 0-char CFQ/CFO)
    scanned_blob = _make_blank_image_pdf()
    scanned_findings = extract_document(scanned_blob, "pdf", allow_ocr=False)
    assert scanned_findings["fields"] == {}
    assert scanned_findings["items"] == []
    assert any("very little extractable text" in note for note in scanned_findings["notes"])

    # 2. Digital-text template with blank closing day slot (simulating AIIMS Jammu NIQ/CFQ templates)
    blank_template_blob = _make_pdf([
        "ALL INDIA INSTITUTE OF MEDICAL SCIENCES, VIJAYPUR, JAMMU-181134",
        "Ref-No.-AIIMS/JMU/BOO/2026-27/LP/              Dated: 09 July 2026",
        "Notice Inviting Quotations",
        "The sealed quotations should be submitted up to     /07 /2026 till 03:00 PM.",
        "The same shall reach this office by or before the last date of receiving Quotations, i.e.,",
        "considered.",
    ])
    blank_findings = extract_document(blank_template_blob, "pdf", allow_ocr=False)
    assert "submission_deadline" not in blank_findings["fields"]
    assert "revised_deadline" not in blank_findings["fields"]

    # Persist into DB via persist_document -> must strictly keep deadline=None, deadline_verified=False
    with database_engine().begin() as conn:
        _seed_sources(conn)
        q_url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/07/CQF-Quotation-final-1.pdf"
        tid, job = _seed_legacy_aiims_jammu_tender(
            conn,
            official_id="CQF-Quotation-final-1.pdf",
            title="Calling for Quotation for purchase of Items at AIIMS Vijaypur Jammu",
            url=q_url,
        )
        result = persist_document(
            conn, job, worker.lock_tender(conn, tid), {"kind": "document", "url": q_url},
            blank_template_blob, "pdf", sha256(blank_template_blob).hexdigest(), blank_findings,
        )
        assert result[0] == "partial"
        row = conn.execute(
            text("SELECT deadline, deadline_date, deadline_verified, review_state, procurement_status FROM tenders WHERE id=:id"),
            {"id": tid},
        ).mappings().one()
        assert row["deadline"] is None
        assert row["deadline_date"] is None
        assert row["deadline_verified"] is False
        assert row["review_state"] == "review"
        assert row["procurement_status"] == "unknown"
