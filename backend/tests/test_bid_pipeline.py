"""DB-backed integration and unit tests for bid pipeline tracking, NIT suggestions, CSV, and RFC 5545 .ics exports."""

from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import hashlib
from io import StringIO
import json
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from critical_app import bid_pipeline, readiness
from critical_app.database import database_engine
from tests.test_foundation import client, migrate, test_schema  # noqa: F401

IST = ZoneInfo("Asia/Kolkata")


def _seed_tenders() -> dict[str, UUID]:
    """Insert a deterministic set of tenders for pipeline testing and return {official_id: uuid}."""
    with database_engine().begin() as conn:
        conn.exec_driver_sql(
            """
            INSERT INTO sources(key, name, region, url, status, detail) VALUES
                ('gem', 'GeM All Bids', NULL, 'https://bidplus.gem.gov.in/all-bids', 'partial', ''),
                ('hites', 'HITES', NULL, 'https://hllhites.com/tenders/', 'partial', '');
            """
        )
        rows = conn.execute(
            text(
                """
                INSERT INTO tenders(
                    identity_namespace, official_id, verified_reference, title, source_key, url,
                    published, deadline, deadline_date,
                    review_state, procurement_status, deadline_verified, verification_at,
                    buyer, consignee
                )
                VALUES
                    ('gem', 'GEM/2026/B/7000001', 'GEM/2026/B/7000001',
                     'ICU Ventilator — Adult & Paediatric; Model A, B', 'gem',
                     'https://bidplus.gem.gov.in/showbidDocument/7000001',
                     now() - interval '3 days', now() + interval '3 days', (now() + interval '3 days')::date,
                     'confirmed', 'open', true, now(), 'AIIMS Bathinda', 'AIIMS Bathinda ICU'),
                    ('gem', 'GEM/2026/B/7000002', 'GEM/2026/B/7000002',
                     'Multipara Patient Monitor with Central Station', 'gem',
                     'https://bidplus.gem.gov.in/showbidDocument/7000002',
                     now() - interval '2 days', now() + interval '5 days', (now() + interval '5 days')::date,
                     'confirmed', 'open', true, now(), 'PGIMER Chandigarh', 'PGIMER Chandigarh'),
                    ('hites', 'HITES/2026/7003', NULL,
                     'Biphasic Defibrillator & AED', 'hites',
                     'https://hllhites.com/tenders/7003',
                     now() - interval '4 days', now() + interval '12 days', (now() + interval '12 days')::date,
                     'review', 'open', false, now(), 'HMSCL Haryana', 'HMSCL Panchkula'),
                    ('gem', 'GEM/2026/B/7000004', 'GEM/2026/B/7000004',
                     'Syringe Infusion Pump', 'gem',
                     'https://bidplus.gem.gov.in/showbidDocument/7000004',
                     now() - interval '10 days', now() + interval '2 days', (now() + interval '2 days')::date,
                     'confirmed', 'open', true, now(), 'IGMC Shimla', 'IGMC Shimla'),
                    ('gem', 'GEM/2026/B/7000005', 'GEM/2026/B/7000005',
                     'Anaesthesia Workstation Past Closing', 'gem',
                     'https://bidplus.gem.gov.in/showbidDocument/7000005',
                     now() - interval '15 days', now() - interval '2 days', (now() - interval '2 days')::date,
                     'confirmed', 'closed', true, now(), 'AIIMS Rishikesh', 'AIIMS Rishikesh'),
                    ('hites', 'HITES/2026/7006', NULL,
                     'Date-Only Oxygen Concentrator', 'hites',
                     'https://hllhites.com/tenders/7006',
                     now() - interval '1 day', NULL, (now() + interval '4 days')::date,
                     'review', 'open', false, now(), 'GMC Patiala', 'GMC Patiala')
                RETURNING official_id, id
                """
            )
        ).all()
        conn.exec_driver_sql(
            """
            INSERT INTO tender_items(tender_id, item_key, description, category_key, classification, evidence, evidence_url)
            SELECT id, 'item-1', title, 'VENTILATORS',
                   CASE WHEN review_state = 'confirmed' THEN 'confirmed' ELSE 'review' END,
                   'Test BOQ', url
            FROM tenders;
            INSERT INTO tender_regions(tender_id, region_key, evidence, evidence_url)
            SELECT id, 'punjab', 'Test consignee', url
            FROM tenders;
            """
        )
    return {official_id: tid for official_id, tid in rows}


def _unfold_ics_lines(ics_text: str) -> list[str]:
    assert "\r\n" in ics_text
    # Ensure no bare LF without preceding CR
    stripped = ics_text.replace("\r\n", "")
    assert "\n" not in stripped
    assert "\r" not in stripped
    raw_lines = ics_text.split("\r\n")
    # Every raw physical line must be <= 75 UTF-8 octets
    for raw_line in raw_lines:
        assert len(raw_line.encode("utf-8")) <= 75, f"Line exceeded 75 octets: {raw_line!r}"
    unfolded: list[str] = []
    for raw_line in raw_lines:
        if raw_line == "":
            continue
        if raw_line.startswith((" ", "\t")):
            assert unfolded, "Continuation line without preceding content line"
            unfolded[-1] += raw_line[1:]
        else:
            unfolded.append(raw_line)
    return unfolded


# ------------------------------------------------------------------------------
# 1. Migration 0041 schema, constraints, indexes, ON DELETE CASCADE, downgrade
# ------------------------------------------------------------------------------


def test_migration_0041_schema_constraints_indexes_and_cascade(test_schema):
    migrate()
    tids = _seed_tenders()
    t1 = tids["GEM/2026/B/7000001"]

    with database_engine().connect() as conn:
        assert readiness.schema_ready(conn) is True
        indexes = set(
            conn.execute(
                text(
                    "SELECT indexname FROM pg_indexes WHERE tablename = 'tender_bid_tracking'"
                )
            ).scalars()
        )
        assert "idx_tender_bid_tracking_stage" in indexes
        assert "idx_tender_bid_tracking_pre_bid" in indexes

    # Invalid pipeline_stage rejected by CHECK constraint
    with pytest.raises(IntegrityError):
        with database_engine().begin() as conn:
            conn.execute(
                text("INSERT INTO tender_bid_tracking(tender_id, pipeline_stage) VALUES (:tid, 'invalid_stage')"),
                {"tid": t1},
            )

    # Negative EMD rejected by CHECK constraint
    with pytest.raises(IntegrityError):
        with database_engine().begin() as conn:
            conn.execute(
                text("INSERT INTO tender_bid_tracking(tender_id, emd_amount_inr) VALUES (:tid, -100)"),
                {"tid": t1},
            )

    # Insert valid row and confirm ON DELETE CASCADE
    with database_engine().begin() as conn:
        conn.execute(
            text("INSERT INTO tender_bid_tracking(tender_id, pipeline_stage) VALUES (:tid, 'shortlisted')"),
            {"tid": t1},
        )
        assert conn.scalar(text("SELECT count(*) FROM tender_bid_tracking WHERE tender_id = :tid"), {"tid": t1}) == 1
        conn.execute(text("DELETE FROM tender_items WHERE tender_id = :tid"), {"tid": t1})
        conn.execute(text("DELETE FROM tender_regions WHERE tender_id = :tid"), {"tid": t1})
        conn.execute(text("DELETE FROM tenders WHERE id = :tid"), {"tid": t1})
        assert conn.scalar(text("SELECT count(*) FROM tender_bid_tracking WHERE tender_id = :tid"), {"tid": t1}) == 0

    # Downgrade and re-upgrade cleanly
    cfg = Config("alembic.ini")
    command.downgrade(cfg, "0040_captcha_sessions")
    with database_engine().connect() as conn:
        assert conn.scalar(text("SELECT to_regclass('tender_bid_tracking')")) is None
    command.upgrade(cfg, "head")
    with database_engine().connect() as conn:
        assert conn.scalar(text("SELECT to_regclass('tender_bid_tracking')")) is not None


# ------------------------------------------------------------------------------
# 2. NIT Auto-Suggestions parsing & GET /tenders/{id}/pipeline
# ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text_sample, expected",
    [
        ("EMD Amount: Rs. 1,50,000/- payable via DD", 150000.0),
        ("Earnest Money Deposit - INR 5,00,000.50", 500000.5),
        ("EMD: ₹75,000", 75000.0),
        ("EMD Fee: Rs. 2.5 Lakh", 250000.0),
        ("Earnest Money: 3.25 Lakhs", 325000.0),
        ("EMD Value: Rs 1 Crore", 10000000.0),
        ("EMD (in INR): 45,000", 45000.0),
        ("EMD: Rs. 0", None),
        ("EMD: 2% of estimated value", None),
        ("EMD Amount: Rs. 999999999999999", None),
    ],
)
def test_parse_suggested_emd_patterns(text_sample, expected):
    assert bid_pipeline.parse_suggested_emd_inr([text_sample]) == expected


@pytest.mark.parametrize(
    "text_sample, expected_dt",
    [
        ("Pre-Bid Meeting Date & Time: 20-12-2026 11:00 AM", datetime(2026, 12, 20, 11, 0, tzinfo=IST)),
        ("Pre bid meeting: 05/01/2027 15:30 hrs", datetime(2027, 1, 5, 15, 30, tzinfo=IST)),
        ("Pre-bid Date: 18.02.2027 at 02:15 PM", datetime(2027, 2, 18, 14, 15, tzinfo=IST)),
        ("Pre-Bid Meeting scheduled on 22 Dec 2026 10:30 AM", datetime(2026, 12, 22, 10, 30, tzinfo=IST)),
        ("Pre-bid conference: 2026-12-28 16:00", datetime(2026, 12, 28, 16, 0, tzinfo=IST)),
        ("Pre-bid meeting on 25-12-2026", datetime(2026, 12, 25, 11, 0, tzinfo=IST)),
        ("No pre-bid scheduled for this tender", None),
    ],
)
def test_parse_suggested_pre_bid_patterns(text_sample, expected_dt):
    assert bid_pipeline.parse_suggested_pre_bid_at([text_sample]) == expected_dt


def test_get_pipeline_defaults_and_nit_suggestions(test_schema, client):
    migrate()
    tids = _seed_tenders()
    t1 = tids["GEM/2026/B/7000001"]

    # Attach document findings + source observation with EMD & Pre-Bid details
    digest = hashlib.sha256(b"nit-sample-pdf").hexdigest()
    with database_engine().begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO document_files(digest, kind, bytes, findings)
                VALUES (:digest, 'pdf', 4096, CAST(:findings AS jsonb))
                """
            ),
            {
                "digest": digest,
                "findings": json.dumps({
                    "notes": [
                        "Earnest Money Deposit: Rs. 2.5 Lakh by BG or DD.",
                        "Pre-Bid Meeting Date & Time: 19-12-2026 11:30 AM at Conference Hall.",
                    ]
                }),
            },
        )
        conn.execute(
            text(
                """
                INSERT INTO tender_documents(tender_id, digest, filename, source_url, provenance)
                VALUES (:tid, :digest, 'nit.pdf', 'https://bidplus.gem.gov.in/showbidDocument/7000001', 'official_retrieval')
                """
            ),
            {"digest": digest, "tid": t1},
        )

    res = client.get(f"/tenders/{t1}/pipeline")
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["tender_id"] == str(t1)
    assert data["pipeline_stage"] == "none"
    assert data["emd_amount_inr"] is None
    assert data["emd_exempt"] is False
    assert data["checklist_json"] == {k: False for k in bid_pipeline.CHECKLIST_KEYS}
    assert data["suggested_emd_inr"] == 250000.0
    assert datetime.fromisoformat(data["suggested_pre_bid_at"]) == datetime(2026, 12, 19, 11, 30, tzinfo=IST)

    # Saving emd_exempt=True hides suggested_emd_inr while keeping suggested_pre_bid_at
    patched = client.patch(f"/tenders/{t1}/pipeline", json={"emd_exempt": True})
    assert patched.status_code == 200, patched.text
    pdata = patched.json()
    assert pdata["emd_exempt"] is True
    assert pdata["suggested_emd_inr"] is None
    assert pdata["suggested_pre_bid_at"] is not None

    # Saving pre_bid_meeting_at hides suggested_pre_bid_at
    patched2 = client.patch(
        f"/tenders/{t1}/pipeline",
        json={"pre_bid_meeting_at": "2026-12-19T11:30:00+05:30"},
    )
    assert patched2.status_code == 200
    assert patched2.json()["suggested_pre_bid_at"] is None

    # 404 on unknown tender
    assert client.get(f"/tenders/{uuid4()}/pipeline").status_code == 404


# ------------------------------------------------------------------------------
# 3. PATCH /tenders/{id}/pipeline validation, partial updates, null clearing, CORS
# ------------------------------------------------------------------------------


def test_patch_pipeline_partial_updates_null_clearing_and_validation(test_schema, client):
    migrate()
    tids = _seed_tenders()
    t1 = tids["GEM/2026/B/7000001"]

    # Validation failures
    assert client.patch(f"/tenders/{t1}/pipeline", json={"pipeline_stage": "bogus"}).status_code == 422
    assert client.patch(f"/tenders/{t1}/pipeline", json={"emd_amount_inr": -50}).status_code == 422
    assert client.patch(f"/tenders/{t1}/pipeline", json={"estimated_value_inr": -1}).status_code == 422
    assert client.patch(f"/tenders/{t1}/pipeline", json={"quoted_value_inr": -0.01}).status_code == 422
    assert client.patch(f"/tenders/{t1}/pipeline", content="plain", headers={"Content-Type": "text/plain"}).status_code == 415
    assert client.patch(f"/tenders/{uuid4()}/pipeline", json={"pipeline_stage": "shortlisted"}).status_code == 404

    # Foreign origin rejected by local_mutation_guard
    assert client.patch(
        f"/tenders/{t1}/pipeline",
        json={"pipeline_stage": "shortlisted"},
        headers={"Origin": "https://evil.example"},
    ).status_code == 403

    # CORS preflight allows PATCH
    preflight = client.options(
        f"/tenders/{t1}/pipeline",
        headers={
            "Origin": "http://127.0.0.1:3010",
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "Content-Type",
        },
    )
    assert preflight.status_code == 200
    assert "PATCH" in preflight.headers.get("access-control-allow-methods", "")

    # Initial upsert
    r1 = client.patch(
        f"/tenders/{t1}/pipeline",
        json={
            "pipeline_stage": "shortlisted",
            "emd_amount_inr": 125000.50,
            "estimated_value_inr": 4500000,
            "assigned_owner": "Harsh",
            "internal_notes": "OEM confirmed availability",
            "checklist_json": {"tech_specs_checked": True, "oem_maf_ready": True},
        },
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["pipeline_stage"] == "shortlisted"
    assert d1["emd_amount_inr"] == 125000.50
    assert d1["estimated_value_inr"] == 4500000.0
    assert d1["assigned_owner"] == "Harsh"
    assert d1["checklist_json"] == {
        "tech_specs_checked": True,
        "oem_maf_ready": True,
        "emd_arranged": False,
        "boq_priced": False,
        "docs_uploaded": False,
    }
    assert d1["created_at"] is not None
    assert d1["updated_at"] is not None

    # Partial update preserves omitted fields and merges checklist
    r2 = client.patch(
        f"/tenders/{t1}/pipeline",
        json={
            "pipeline_stage": "preparing_docs",
            "quoted_value_inr": 4250000,
            "checklist_json": {"emd_arranged": True},
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["pipeline_stage"] == "preparing_docs"
    assert d2["emd_amount_inr"] == 125000.50
    assert d2["estimated_value_inr"] == 4500000.0
    assert d2["quoted_value_inr"] == 4250000.0
    assert d2["assigned_owner"] == "Harsh"
    assert d2["internal_notes"] == "OEM confirmed availability"
    assert d2["checklist_json"]["tech_specs_checked"] is True
    assert d2["checklist_json"]["oem_maf_ready"] is True
    assert d2["checklist_json"]["emd_arranged"] is True
    assert d2["checklist_json"]["boq_priced"] is False

    # Explicit null clears nullable fields while preserving others
    r3 = client.patch(
        f"/tenders/{t1}/pipeline",
        json={"assigned_owner": None, "emd_amount_inr": None, "internal_notes": None},
    )
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["assigned_owner"] is None
    assert d3["emd_amount_inr"] is None
    assert d3["internal_notes"] is None
    assert d3["pipeline_stage"] == "preparing_docs"
    assert d3["quoted_value_inr"] == 4250000.0


# ------------------------------------------------------------------------------
# 4. GET /tenders pipeline_stage filter & compact pipeline summary payload
# ------------------------------------------------------------------------------


def test_tenders_list_pipeline_filter_and_compact_summary(test_schema, client):
    migrate()
    tids = _seed_tenders()
    t1 = tids["GEM/2026/B/7000001"]
    t2 = tids["GEM/2026/B/7000002"]
    t3 = tids["HITES/2026/7003"]
    t4 = tids["GEM/2026/B/7000004"]

    client.patch(
        f"/tenders/{t1}/pipeline",
        json={
            "pipeline_stage": "shortlisted",
            "emd_amount_inr": 50000,
            "assigned_owner": "Asha",
            "checklist_json": {"tech_specs_checked": True, "emd_arranged": True},
        },
    )
    client.patch(f"/tenders/{t2}/pipeline", json={"pipeline_stage": "preparing_docs", "emd_exempt": True})
    client.patch(f"/tenders/{t3}/pipeline", json={"pipeline_stage": "submitted", "quoted_value_inr": 900000})
    client.patch(f"/tenders/{t4}/pipeline", json={"pipeline_stage": "won"})

    # Invalid filter -> 422
    assert client.get("/tenders", params={"pipeline_stage": "nonexistent"}).status_code == 422

    # Specific stage: shortlisted
    res_short = client.get("/tenders", params={"pipeline_stage": "shortlisted"}).json()
    assert res_short["total"] == 1
    item = res_short["items"][0]
    assert item["key"] == str(t1)
    assert item["pipeline"]["pipeline_stage"] == "shortlisted"
    assert item["pipeline"]["emd_amount_inr"] == 50000.0
    assert item["pipeline"]["assigned_owner"] == "Asha"
    assert item["pipeline"]["checklist_done"] == 2
    assert item["pipeline"]["checklist_total"] == 5

    # active_pipeline -> shortlisted + preparing_docs + submitted (excludes won & none)
    res_active = client.get("/tenders", params={"pipeline_stage": "active_pipeline"}).json()
    assert res_active["total"] == 3
    assert {it["key"] for it in res_active["items"]} == {str(t1), str(t2), str(t3)}

    # none -> tenders without row or stage='none'
    res_none = client.get("/tenders", params={"pipeline_stage": "none"}).json()
    assert res_none["total"] == 2
    for it in res_none["items"]:
        assert it["pipeline"]["pipeline_stage"] == "none"
        assert it["pipeline"]["checklist_done"] == 0
        assert it["pipeline"]["checklist_total"] == 5

    # Computed disposition path (status=likely_active) combined with pipeline_stage
    res_combo = client.get("/tenders", params={"status": "likely_active", "pipeline_stage": "submitted"}).json()
    assert res_combo["total"] == 1
    assert res_combo["items"][0]["key"] == str(t3)


# ------------------------------------------------------------------------------
# 5. GET /pipeline/summary calculations & upcoming 7-day events
# ------------------------------------------------------------------------------


def test_pipeline_summary_metrics_and_upcoming_events(test_schema, client):
    migrate()
    tids = _seed_tenders()
    t1 = tids["GEM/2026/B/7000001"]  # deadline +3d
    t2 = tids["GEM/2026/B/7000002"]  # deadline +5d
    t3 = tids["HITES/2026/7003"]     # deadline +12d (outside 7d)
    t4 = tids["GEM/2026/B/7000004"]  # deadline +2d (won -> excluded from active)
    t5 = tids["GEM/2026/B/7000005"]  # deadline -2d (lost)

    now = datetime.now(timezone.utc)
    prebid_soon = (now + timedelta(days=1, hours=2)).isoformat()
    prebid_later = (now + timedelta(days=9)).isoformat()

    # t1: shortlisted, EMD 100k (counted), est 10L, quoted 9.5L, pre-bid in +1d (counted)
    client.patch(
        f"/tenders/{t1}/pipeline",
        json={
            "pipeline_stage": "shortlisted",
            "emd_amount_inr": 100000,
            "emd_exempt": False,
            "estimated_value_inr": 1000000,
            "quoted_value_inr": 950000,
            "pre_bid_meeting_at": prebid_soon,
            "pre_bid_location": "AIIMS Bathinda Board Room",
        },
    )
    # t2: preparing_docs, EMD 200k but EXEMPT (excluded from active EMD!), est 20L, quoted 18L, pre-bid in +9d (outside 7d)
    client.patch(
        f"/tenders/{t2}/pipeline",
        json={
            "pipeline_stage": "preparing_docs",
            "emd_amount_inr": 200000,
            "emd_exempt": True,
            "estimated_value_inr": 2000000,
            "quoted_value_inr": 1800000,
            "pre_bid_meeting_at": prebid_later,
        },
    )
    # t3: submitted, EMD 50k (excluded from active EMD because submitted), est 5L, quoted 4.8L
    client.patch(
        f"/tenders/{t3}/pipeline",
        json={
            "pipeline_stage": "submitted",
            "emd_amount_inr": 50000,
            "emd_exempt": False,
            "estimated_value_inr": 500000,
            "quoted_value_inr": 480000,
        },
    )
    # t4: won, EMD 75k (excluded), est 8L (excluded)
    client.patch(
        f"/tenders/{t4}/pipeline",
        json={"pipeline_stage": "won", "emd_amount_inr": 75000, "estimated_value_inr": 800000, "quoted_value_inr": 790000},
    )
    # t5: lost
    client.patch(f"/tenders/{t5}/pipeline", json={"pipeline_stage": "lost", "emd_amount_inr": 25000})

    res = client.get("/pipeline/summary")
    assert res.status_code == 200, res.text
    summary = res.json()
    assert summary["stage_counts"] == {
        "shortlisted": 1,
        "preparing_docs": 1,
        "submitted": 1,
        "won": 1,
        "lost": 1,
        "no_bid": 0,
    }
    assert summary["active_count"] == 3
    assert summary["total_active_emd_inr"] == 100000.0
    assert summary["total_active_estimated_value_inr"] == 3500000.0
    assert summary["total_active_quoted_value_inr"] == 3230000.0

    # Upcoming 7d events for active tenders:
    # 1. t1 pre-bid (+1d 2h)
    # 2. t1 deadline (+3d)
    # 3. t2 deadline (+5d)
    # (t3 deadline +12d outside 7d; t2 pre-bid +9d outside 7d; t4 deadline +2d is 'won')
    assert summary["upcoming_events_7d"] == 3
    events = summary["upcoming_deadlines"]
    assert len(events) == 3
    assert [e["event_type"] for e in events] == ["pre_bid_meeting", "submission_deadline", "submission_deadline"]
    assert events[0]["tender_id"] == str(t1)
    assert events[0]["location"] == "AIIMS Bathinda Board Room"
    assert events[1]["tender_id"] == str(t1)
    assert events[2]["tender_id"] == str(t2)


# ------------------------------------------------------------------------------
# 6. RFC 5545 .ics calendar exports (single tender + pipeline bundle)
# ------------------------------------------------------------------------------


def test_ics_helpers_escaping_and_multibyte_folding():
    escaped = bid_pipeline.ics_escape("ICU, Wing; Block \\A\r\nLine 2\nLine 3")
    assert escaped == r"ICU\, Wing\; Block \\A\nLine 2\nLine 3"

    # Multibyte UTF-8 characters (₹ = 3 bytes, — = 3 bytes)
    long_line = "SUMMARY:" + ("₹1,50,000 — वेंटिलेटर " * 8)
    folded = bid_pipeline.ics_fold_line(long_line)
    parts = folded.split("\r\n")
    assert len(parts) > 1
    for part in parts:
        assert len(part.encode("utf-8")) <= 75
    # Unfolding recovers the exact original Unicode string without corruption
    reconstructed = parts[0] + "".join(p[1:] for p in parts[1:])
    assert reconstructed == long_line


def test_build_pipeline_ics_unit_includes_quoted_and_excludes_past_and_terminal():
    """Unit test for build_pipeline_ics() that runs even without TEST_DATABASE_URL."""
    now_utc = datetime(2026, 12, 15, 6, 0, tzinfo=timezone.utc)
    t_short = uuid4()
    t_prep = uuid4()
    t_quoted = uuid4()
    t_quoted_past = uuid4()
    t_won = uuid4()
    t_lost = uuid4()
    t_no_bid = uuid4()

    all_rows = [
        {
            "tender_id": t_short,
            "bid_number": "GEM/2026/B/9001",
            "title": "ICU Ventilator Shortlisted",
            "institution": "AIIMS Bathinda",
            "url": "https://bidplus.gem.gov.in/showbidDocument/9001",
            "submission_closes_at": now_utc + timedelta(days=3),
            "deadline": None,
            "deadline_date": None,
            "pipeline_stage": "shortlisted",
            "emd_amount_inr": 100000.0,
            "emd_exempt": False,
            "pre_bid_meeting_at": None,
            "pre_bid_location": None,
        },
        {
            "tender_id": t_prep,
            "bid_number": "GEM/2026/B/9002",
            "title": "Patient Monitor Preparing Docs",
            "institution": "PGIMER Chandigarh",
            "url": "https://bidplus.gem.gov.in/showbidDocument/9002",
            "submission_closes_at": now_utc + timedelta(days=4),
            "deadline": None,
            "deadline_date": None,
            "pipeline_stage": "preparing_docs",
            "emd_amount_inr": None,
            "emd_exempt": True,
            "pre_bid_meeting_at": None,
            "pre_bid_location": None,
        },
        {
            "tender_id": t_quoted,
            "bid_number": "HITES/2026/9003",
            "title": "Defibrillator Quoted Upcoming",
            "institution": "HMSCL Panchkula",
            "url": "https://hllhites.com/tenders/9003",
            "submission_closes_at": now_utc + timedelta(days=6),
            "deadline": None,
            "deadline_date": None,
            "pipeline_stage": "submitted",
            "emd_amount_inr": 50000.0,
            "emd_exempt": False,
            "pre_bid_meeting_at": now_utc + timedelta(days=2),
            "pre_bid_location": "HITES Hall",
        },
        {
            "tender_id": t_quoted_past,
            "bid_number": "GEM/2026/B/9004",
            "title": "Syringe Pump Quoted Past",
            "institution": "IGMC Shimla",
            "url": "https://bidplus.gem.gov.in/showbidDocument/9004",
            "submission_closes_at": now_utc - timedelta(hours=2),
            "deadline": None,
            "deadline_date": None,
            "pipeline_stage": "submitted",
            "emd_amount_inr": None,
            "emd_exempt": False,
            "pre_bid_meeting_at": now_utc - timedelta(days=1),
            "pre_bid_location": None,
        },
        {
            "tender_id": t_won,
            "bid_number": "GEM/2026/B/9005",
            "title": "Won Tender",
            "institution": "AIIMS Rishikesh",
            "url": "https://bidplus.gem.gov.in/showbidDocument/9005",
            "submission_closes_at": now_utc + timedelta(days=2),
            "deadline": None,
            "deadline_date": None,
            "pipeline_stage": "won",
            "emd_amount_inr": None,
            "emd_exempt": False,
            "pre_bid_meeting_at": now_utc + timedelta(days=1),
            "pre_bid_location": None,
        },
        {
            "tender_id": t_lost,
            "bid_number": "GEM/2026/B/9006",
            "title": "Lost Tender",
            "institution": "GMC Patiala",
            "url": "https://bidplus.gem.gov.in/showbidDocument/9006",
            "submission_closes_at": now_utc + timedelta(days=2),
            "deadline": None,
            "deadline_date": None,
            "pipeline_stage": "lost",
            "emd_amount_inr": None,
            "emd_exempt": False,
            "pre_bid_meeting_at": None,
            "pre_bid_location": None,
        },
        {
            "tender_id": t_no_bid,
            "bid_number": "GEM/2026/B/9007",
            "title": "No Bid Tender",
            "institution": "GMC Jammu",
            "url": "https://bidplus.gem.gov.in/showbidDocument/9007",
            "submission_closes_at": now_utc + timedelta(days=2),
            "deadline": None,
            "deadline_date": None,
            "pipeline_stage": "no_bid",
            "emd_amount_inr": None,
            "emd_exempt": False,
            "pre_bid_meeting_at": None,
            "pre_bid_location": None,
        },
    ]

    class _FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def mappings(self):
            return self

        def all(self):
            return self._rows

    class _FakeConn:
        def __init__(self):
            self.last_sql = ""

        def scalar(self, stmt):
            assert "now()" in str(stmt)
            return now_utc

        def execute(self, stmt):
            sql = str(stmt)
            self.last_sql = sql
            # Apply the SQL IN (...) filter faithfully
            included_stages = set()
            for stage in bid_pipeline.PIPELINE_STAGES:
                if f"'{stage}'" in sql:
                    included_stages.add(stage)
            return _FakeResult([r for r in all_rows if r["pipeline_stage"] in included_stages])

    conn = _FakeConn()
    ics_text = bid_pipeline.build_pipeline_ics(conn)  # type: ignore[arg-type]
    assert "'shortlisted'" in conn.last_sql
    assert "'preparing_docs'" in conn.last_sql
    assert "'submitted'" in conn.last_sql
    for terminal in ("'won'", "'lost'", "'no_bid'"):
        assert terminal not in conn.last_sql

    lines = _unfold_ics_lines(ics_text)
    assert lines.count("BEGIN:VEVENT") == 4
    assert f"UID:deadline-{t_short}@criticalcare.local" in lines
    assert f"UID:deadline-{t_prep}@criticalcare.local" in lines
    assert f"UID:prebid-{t_quoted}@criticalcare.local" in lines
    assert f"UID:deadline-{t_quoted}@criticalcare.local" in lines
    assert f"UID:deadline-{t_quoted_past}@criticalcare.local" not in lines
    assert f"UID:prebid-{t_quoted_past}@criticalcare.local" not in lines
    for excluded in (t_won, t_lost, t_no_bid):
        assert f"UID:deadline-{excluded}@criticalcare.local" not in lines
        assert f"UID:prebid-{excluded}@criticalcare.local" not in lines

    descriptions = [line for line in lines if line.startswith("DESCRIPTION:")]
    assert any("Pipeline Stage: Shortlisted" in desc for desc in descriptions)
    assert any("Pipeline Stage: Preparing Docs (preparing_docs)" in desc for desc in descriptions)
    assert any("Pipeline Stage: Quoted (submitted)" in desc for desc in descriptions)


def test_single_tender_and_pipeline_calendar_ics(test_schema, client):
    migrate()
    tids = _seed_tenders()
    t1 = tids["GEM/2026/B/7000001"]  # shortlisted, deadline +3d, pre-bid +1d
    t2 = tids["GEM/2026/B/7000002"]  # preparing_docs, deadline +5d
    t3 = tids["HITES/2026/7003"]     # submitted, deadline +12d (MUST be in pipeline.ics)
    t4 = tids["GEM/2026/B/7000004"]  # won, deadline +2d (must NOT be in pipeline.ics)
    t5 = tids["GEM/2026/B/7000005"]  # shortlisted but past deadline (must NOT be in pipeline.ics)
    t6 = tids["HITES/2026/7006"]     # date-only deadline (+4d -> 17:00 IST)

    now = datetime.now(timezone.utc).replace(microsecond=0)
    prebid_dt = now + timedelta(days=1, hours=3)

    # Also test submission_windows override on t1
    win_open = now - timedelta(days=1)
    win_close = now + timedelta(days=3, hours=4)
    doc_hash = hashlib.sha256(b"window-doc").hexdigest()
    with database_engine().begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO tender_submission_windows(
                    tender_id, source_url, observed_at, opens_at, closes_at, document_hash, evidence_location
                ) VALUES (
                    :tid, 'https://bidplus.gem.gov.in/showbidDocument/7000001', now(), :opens_at, :closes_at, :h, 'page 1'
                )
                """
            ),
            {"tid": t1, "opens_at": win_open, "closes_at": win_close, "h": doc_hash},
        )

    client.patch(
        f"/tenders/{t1}/pipeline",
        json={
            "pipeline_stage": "shortlisted",
            "emd_amount_inr": 150000,
            "pre_bid_meeting_at": prebid_dt.isoformat(),
            "pre_bid_location": "Room 204, Admin Block; Bathinda",
        },
    )
    client.patch(f"/tenders/{t2}/pipeline", json={"pipeline_stage": "preparing_docs", "emd_exempt": True})
    client.patch(f"/tenders/{t3}/pipeline", json={"pipeline_stage": "submitted"})
    client.patch(f"/tenders/{t4}/pipeline", json={"pipeline_stage": "won"})
    client.patch(f"/tenders/{t5}/pipeline", json={"pipeline_stage": "shortlisted"})

    # Single tender .ics
    res = client.get(f"/tenders/{t1}/calendar.ics")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/calendar")
    assert 'filename="GEM_2026_B_7000001.ics"' in res.headers["content-disposition"]

    lines = _unfold_ics_lines(res.text)
    assert lines[0] == "BEGIN:VCALENDAR"
    assert "VERSION:2.0" in lines
    assert "PRODID:-//CriticalCare Tender Intelligence//Bid Pipeline//EN" in lines
    assert "CALSCALE:GREGORIAN" in lines
    assert "METHOD:PUBLISH" in lines
    assert lines[-1] == "END:VCALENDAR"

    # Both VEVENTs present (Submission Deadline + Pre-Bid Meeting)
    assert lines.count("BEGIN:VEVENT") == 2
    assert f"UID:deadline-{t1}@criticalcare.local" in lines
    assert f"UID:prebid-{t1}@criticalcare.local" in lines
    # Uses submission_windows.closes_at for DTSTART
    assert f"DTSTART:{bid_pipeline.ics_format_utc(win_close)}" in lines
    assert f"DTEND:{bid_pipeline.ics_format_utc(win_close + timedelta(minutes=30))}" in lines
    # Pre-bid DTSTART / DTEND (+1h) and escaped LOCATION
    assert f"DTSTART:{bid_pipeline.ics_format_utc(prebid_dt)}" in lines
    assert f"DTEND:{bid_pipeline.ics_format_utc(prebid_dt + timedelta(hours=1))}" in lines
    assert r"LOCATION:Room 204\, Admin Block\; Bathinda" in lines
    # Escaped semicolon and comma in SUMMARY
    assert any(
        line.startswith("SUMMARY:[Bid Deadline] GEM/2026/B/7000001") and r"\;" in line and r"\," in line
        for line in lines
    )
    # VALARMs
    assert "TRIGGER:-PT48H" in lines
    assert "TRIGGER:-PT4H" in lines
    assert "TRIGGER:-PT24H" in lines
    assert "TRIGGER:-PT1H" in lines
    assert lines.count("ACTION:DISPLAY") == 4

    # Date-only tender uses 17:00 IST (11:30 UTC)
    res_t6 = client.get(f"/tenders/{t6}/calendar.ics")
    assert res_t6.status_code == 200
    lines_t6 = _unfold_ics_lines(res_t6.text)
    assert any(line.startswith("DTSTART:") and line.endswith("T113000Z") for line in lines_t6)

    # 404 for unknown tender
    assert client.get(f"/tenders/{uuid4()}/calendar.ics").status_code == 404

    # Pipeline bundle .ics: shortlisted + preparing_docs + submitted upcoming events
    bundle = client.get("/pipeline/calendar.ics")
    assert bundle.status_code == 200
    assert bundle.headers["content-type"].startswith("text/calendar")
    assert 'filename="criticalcare-bid-pipeline.ics"' in bundle.headers["content-disposition"]
    blines = _unfold_ics_lines(bundle.text)
    # Expected events: t1 pre-bid, t1 deadline, t2 deadline, t3 deadline (4 events total; t4 won & t5 past excluded)
    assert blines.count("BEGIN:VEVENT") == 4
    assert f"UID:prebid-{t1}@criticalcare.local" in blines
    assert f"UID:deadline-{t1}@criticalcare.local" in blines
    assert f"UID:deadline-{t2}@criticalcare.local" in blines
    assert f"UID:deadline-{t3}@criticalcare.local" in blines
    assert f"UID:deadline-{t4}@criticalcare.local" not in blines
    assert f"UID:deadline-{t5}@criticalcare.local" not in blines


def test_pipeline_ics_stage_inclusion_exclusion_and_quoted_events(test_schema, client):
    """Verify pipeline .ics includes upcoming shortlisted, preparing_docs, and submitted (Quoted)
    deadlines/pre-bids, excludes past submitted deadlines, and excludes won/lost/no_bid stages."""
    migrate()
    tids = _seed_tenders()
    t1 = tids["GEM/2026/B/7000001"]  # +3d -> shortlisted (included)
    t2 = tids["GEM/2026/B/7000002"]  # +5d -> preparing_docs (included)
    t3 = tids["HITES/2026/7003"]     # +12d -> submitted / Quoted with upcoming deadline & pre-bid (included)
    t4 = tids["GEM/2026/B/7000004"]  # +2d -> won with upcoming pre-bid (excluded)
    t5 = tids["GEM/2026/B/7000005"]  # -2d -> submitted / Quoted with past deadline (excluded)
    t6 = tids["HITES/2026/7006"]     # +4d -> no_bid with upcoming pre-bid (excluded)

    # Seed one more upcoming tender for 'lost' stage exclusion check
    with database_engine().begin() as conn:
        t7 = conn.scalar(
            text(
                """
                INSERT INTO tenders(
                    identity_namespace, official_id, verified_reference, title, source_key, url,
                    published, deadline, deadline_date,
                    review_state, procurement_status, deadline_verified, verification_at,
                    buyer, consignee
                )
                VALUES (
                    'gem', 'GEM/2026/B/7000007', 'GEM/2026/B/7000007',
                    'Lost Stage Upcoming Ventilator', 'gem',
                    'https://bidplus.gem.gov.in/showbidDocument/7000007',
                    now() - interval '1 day', now() + interval '6 days', (now() + interval '6 days')::date,
                    'confirmed', 'open', true, now(), 'AIIMS Bilaspur', 'AIIMS Bilaspur'
                )
                RETURNING id
                """
            )
        )

    now = datetime.now(timezone.utc).replace(microsecond=0)
    quoted_prebid = now + timedelta(days=2, hours=2)
    past_prebid = now - timedelta(days=1)
    future_prebid = now + timedelta(days=1, hours=4)

    client.patch(f"/tenders/{t1}/pipeline", json={"pipeline_stage": "shortlisted"})
    client.patch(f"/tenders/{t2}/pipeline", json={"pipeline_stage": "preparing_docs"})
    client.patch(
        f"/tenders/{t3}/pipeline",
        json={
            "pipeline_stage": "submitted",
            "pre_bid_meeting_at": quoted_prebid.isoformat(),
            "pre_bid_location": "HITES Conference Room",
        },
    )
    client.patch(
        f"/tenders/{t4}/pipeline",
        json={"pipeline_stage": "won", "pre_bid_meeting_at": future_prebid.isoformat()},
    )
    client.patch(
        f"/tenders/{t5}/pipeline",
        json={"pipeline_stage": "submitted", "pre_bid_meeting_at": past_prebid.isoformat()},
    )
    client.patch(
        f"/tenders/{t6}/pipeline",
        json={"pipeline_stage": "no_bid", "pre_bid_meeting_at": future_prebid.isoformat()},
    )
    client.patch(
        f"/tenders/{t7}/pipeline",
        json={"pipeline_stage": "lost", "pre_bid_meeting_at": future_prebid.isoformat()},
    )

    bundle = client.get("/pipeline/calendar.ics")
    assert bundle.status_code == 200
    blines = _unfold_ics_lines(bundle.text)

    # Expected VEVENTs: t1 deadline, t2 deadline, t3 prebid, t3 deadline (4 total)
    assert blines.count("BEGIN:VEVENT") == 4
    assert f"UID:deadline-{t1}@criticalcare.local" in blines
    assert f"UID:deadline-{t2}@criticalcare.local" in blines
    assert f"UID:prebid-{t3}@criticalcare.local" in blines
    assert f"UID:deadline-{t3}@criticalcare.local" in blines

    # Past submitted tender excluded
    assert f"UID:deadline-{t5}@criticalcare.local" not in blines
    assert f"UID:prebid-{t5}@criticalcare.local" not in blines

    # Terminal stages (won, lost, no_bid) excluded even with upcoming deadlines/pre-bids
    for excluded_id in (t4, t6, t7):
        assert f"UID:deadline-{excluded_id}@criticalcare.local" not in blines
        assert f"UID:prebid-{excluded_id}@criticalcare.local" not in blines

    # Clear human-readable stage labels present in event descriptions
    descriptions = [line for line in blines if line.startswith("DESCRIPTION:")]
    assert any("Pipeline Stage: Shortlisted" in desc for desc in descriptions)
    assert any("Pipeline Stage: Preparing Docs (preparing_docs)" in desc for desc in descriptions)
    assert any("Pipeline Stage: Quoted (submitted)" in desc for desc in descriptions)


# ------------------------------------------------------------------------------
# 7. GET /pipeline/export.csv
# ------------------------------------------------------------------------------


def test_pipeline_export_csv(test_schema, client):
    migrate()
    tids = _seed_tenders()
    t1 = tids["GEM/2026/B/7000001"]
    t2 = tids["GEM/2026/B/7000002"]
    t3 = tids["HITES/2026/7003"]

    client.patch(
        f"/tenders/{t1}/pipeline",
        json={
            "pipeline_stage": "shortlisted",
            "emd_amount_inr": 150000,
            "estimated_value_inr": 2500000,
            "quoted_value_inr": 2400000,
            "assigned_owner": "Dr. Mehta",
            "internal_notes": "=SUM(A1:A2) formula test",
            "costing_notes": "Margin 14%",
            "checklist_json": {"tech_specs_checked": True, "boq_priced": True},
        },
    )
    client.patch(f"/tenders/{t2}/pipeline", json={"pipeline_stage": "submitted", "emd_exempt": True})
    client.patch(f"/tenders/{t3}/pipeline", json={"pipeline_stage": "none"})

    res = client.get("/pipeline/export.csv")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/csv")
    assert 'filename="criticalcare-bid-pipeline.csv"' in res.headers["content-disposition"]

    rows = list(csv.reader(StringIO(res.text)))
    assert rows[0] == [
        "Bid Number",
        "Title",
        "Institution",
        "Source",
        "Pipeline Stage",
        "Closing Date",
        "Pre-Bid Date",
        "Pre-Bid Location",
        "EMD (INR)",
        "EMD Exempt",
        "Estimated Value (INR)",
        "Quoted Value (INR)",
        "Assigned Owner",
        "Checklist Progress",
        "Internal Notes",
        "Costing Notes",
        "Official URL",
    ]
    # Only shortlisted + submitted exported (none & untracked excluded), ordered by stage priority
    assert len(rows) == 3
    assert rows[1][0] == "GEM/2026/B/7000001"
    assert rows[1][4] == "shortlisted"
    assert rows[1][8] == "150000.00"
    assert rows[1][9] == "No"
    assert rows[1][12] == "Dr. Mehta"
    assert rows[1][13] == "2/5"
    assert rows[1][14].startswith("'=SUM")  # Formula neutralized
    assert rows[1][15] == "Margin 14%"
    assert rows[2][0] == "GEM/2026/B/7000002"
    assert rows[2][4] == "submitted"
    assert rows[2][9] == "Yes"


# ------------------------------------------------------------------------------
# 8. Scraper / Rescan isolation proof
# ------------------------------------------------------------------------------


def test_scraper_and_rescan_updates_do_not_clobber_bid_tracking(test_schema, client):
    migrate()
    tids = _seed_tenders()
    t1 = tids["GEM/2026/B/7000001"]

    prebid = "2026-12-21T11:00:00+05:30"
    initial = client.patch(
        f"/tenders/{t1}/pipeline",
        json={
            "pipeline_stage": "preparing_docs",
            "emd_amount_inr": 175000.25,
            "emd_exempt": False,
            "estimated_value_inr": 3200000.0,
            "quoted_value_inr": 3050000.0,
            "pre_bid_meeting_at": prebid,
            "pre_bid_location": "PGI Auditorium",
            "assigned_owner": "Priya",
            "internal_notes": "Do not overwrite on rescan",
            "costing_notes": "OEM quote locked for 90 days",
            "checklist_json": {
                "tech_specs_checked": True,
                "oem_maf_ready": True,
                "emd_arranged": True,
                "boq_priced": False,
                "docs_uploaded": False,
            },
        },
    ).json()

    # Simulate a full scraper rescan + verification update touching tenders, observations, and documents
    new_digest = hashlib.sha256(b"corrigendum-rescan-pdf").hexdigest()
    with database_engine().begin() as conn:
        conn.execute(
            text(
                """
                UPDATE tenders
                SET title = 'Updated Title After Corrigendum Rescan',
                    deadline = now() + interval '9 days',
                    deadline_date = (now() + interval '9 days')::date,
                    verification_at = now(),
                    procurement_status = 'open',
                    review_state = 'confirmed'
                WHERE id = :tid
                """
            ),
            {"tid": t1},
        )
        conn.execute(
            text(
                """
                INSERT INTO source_observations(
                    tender_id, source_key, listing_url, observation_key, content_hash, observed_at, payload
                ) VALUES (
                    :tid, 'gem', 'https://bidplus.gem.gov.in/all-bids', 'GEM/2026/B/7000001',
                    :content_hash, now(), '{"listed_end_date": "2026-12-25", "emd": "Rs. 9,99,999"}'::jsonb
                )
                """
            ),
            {"tid": t1, "content_hash": new_digest},
        )
        conn.execute(
            text(
                """
                INSERT INTO document_files(digest, kind, bytes, findings)
                VALUES (:digest, 'pdf', 2048, '{"notes": ["EMD Amount: Rs. 9,99,999"]}'::jsonb)
                """
            ),
            {"digest": new_digest},
        )
        conn.execute(
            text(
                """
                INSERT INTO tender_documents(tender_id, digest, filename, source_url, provenance)
                VALUES (:tid, :digest, 'corrigendum.pdf', 'https://bidplus.gem.gov.in/corrigendum/1', 'official_retrieval')
                """
            ),
            {"tid": t1, "digest": new_digest},
        )

    after = client.get(f"/tenders/{t1}/pipeline").json()
    for field in (
        "pipeline_stage",
        "emd_amount_inr",
        "emd_exempt",
        "estimated_value_inr",
        "quoted_value_inr",
        "pre_bid_meeting_at",
        "pre_bid_location",
        "assigned_owner",
        "internal_notes",
        "costing_notes",
        "checklist_json",
        "created_at",
        "updated_at",
    ):
        assert after[field] == initial[field], f"Field {field} was altered by rescan!"
    # Saved EMD/Pre-Bid still suppress new NIT suggestions
    assert after["suggested_emd_inr"] is None
    assert after["suggested_pre_bid_at"] is None
