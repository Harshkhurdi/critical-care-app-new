"""Phase 12 regression tests for starvation-free verification queueing, fair scan pacing,
per-source re-verification, rich search & watchlist explanations, schedule visibility, and CAPTCHA isolation."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from uuid import uuid4

from sqlalchemy import text

from critical_app import auto_verify, scans, scans_worker
from critical_app.adapters import FetchError, PageSpec
from critical_app.database import database_engine
from tests.test_auto_verify import GEM
from tests.test_auto_verify_pipeline import (
    _mark_confirmed_equipment,
    _mark_non_qualifying_boq,
    _mark_outside_target,
    _mark_target_region,
    _seed_source,
    _seed_tender,
)
from tests.test_foundation import client, migrate, test_schema  # noqa: F401
from tests.test_scans import catalog, expire_gates, snapshot, start  # noqa: F401


def test_anti_starvation_aging_promotes_aged_tier3_and_tier4_ahead_of_tier1_bursts(test_schema, client):
    migrate()
    now = datetime.now(timezone.utc)
    with database_engine().begin() as conn:
        # Tier 4 (historical expired) aged 8 hours.
        t_tier4_aged = _seed_tender(
            conn, "GEM/2026/B/9800004",
            procurement_status="open",
            deadline=now - timedelta(days=3),
            deadline_date=(now - timedelta(days=3)).date(),
            deadline_verified=True,
            first_seen_days_ago=30,
        )
        # Tier 3 (unresolved, no deadline, no region) aged 7 hours.
        t_tier3_aged = _seed_tender(
            conn, "GEM/2026/B/9800003",
            procurement_status="unknown",
            deadline=None,
            deadline_date=None,
            first_seen_days_ago=30,
        )
        # Fresh Tier 1 (urgent closing in 2 days) and Tier 2 (target-region commercial).
        t_tier1_fresh = _seed_tender(
            conn, "GEM/2026/B/9800001",
            procurement_status="open",
            deadline=now + timedelta(days=2),
            deadline_date=(now + timedelta(days=2)).date(),
            deadline_verified=True,
            first_seen_days_ago=1,
        )
        _mark_target_region(conn, t_tier1_fresh, "punjab")
        t_tier2_fresh = _seed_tender(
            conn, "GEM/2026/B/9800002",
            procurement_status="open",
            deadline=now + timedelta(days=20),
            deadline_date=(now + timedelta(days=20)).date(),
            deadline_verified=True,
            first_seen_days_ago=10,
        )
        _mark_target_region(conn, t_tier2_fresh, "haryana")

        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id, action, created_at, not_before)
            VALUES (:tid, 'verify', clock_timestamp() - interval '8 hours', clock_timestamp() - interval '8 hours')
        """), {"tid": t_tier4_aged})
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id, action, created_at, not_before)
            VALUES (:tid, 'verify', clock_timestamp() - interval '7 hours', clock_timestamp() - interval '7 hours')
        """), {"tid": t_tier3_aged})
        for tid in (t_tier1_fresh, t_tier2_fresh):
            conn.execute(text("""
                INSERT INTO verification_jobs(tender_id, action, created_at, not_before)
                VALUES (:tid, 'verify', clock_timestamp(), clock_timestamp())
            """), {"tid": tid})

    # Verify GET /verification/jobs exposes starvation promotion telemetry transparently.
    jobs_resp = client.get("/verification/jobs").json()
    assert jobs_resp["summary"]["starvation_promoted"] == 2
    assert jobs_resp["summary"]["anti_starvation_hours"] == auto_verify.ANTI_STARVATION_PROMOTION_HOURS
    by_tender = {row["tender_id"]: row for row in jobs_resp["jobs"]}
    assert by_tender[str(t_tier4_aged)]["starvation_promoted"] is True
    assert by_tender[str(t_tier4_aged)]["effective_priority_tier"] == 1
    assert by_tender[str(t_tier3_aged)]["starvation_promoted"] is True
    assert by_tender[str(t_tier1_fresh)]["starvation_promoted"] is False

    # Claim order must drain aged Tier 4 (8h) -> aged Tier 3 (7h) -> fresh Tier 1 -> fresh Tier 2.
    claimed_order = []
    for _ in range(4):
        with database_engine().begin() as conn:
            conn.exec_driver_sql("UPDATE scan_hosts SET lease_token=NULL, lease_until=NULL, next_allowed=NULL")
        task = auto_verify.claim()
        assert task and "tender" in task
        claimed_order.append(task["tender"]["id"])
        with database_engine().begin() as conn:
            conn.execute(text("""
                UPDATE verification_jobs SET state='complete', lease_token=NULL, lease_until=NULL, finished_at=clock_timestamp()
                WHERE id=:id
            """), {"id": task["job"]["id"]})

    assert claimed_order == [t_tier4_aged, t_tier3_aged, t_tier1_fresh, t_tier2_fresh]


def test_verify_source_scope_queues_only_eligible_tenders_for_requested_source(test_schema, client):
    migrate()
    now = datetime.now(timezone.utc)
    with database_engine().begin() as conn:
        _seed_source(conn, "hll", "HLL Lifecare", "https://www.lifecarehll.com/tender")
        _seed_source(conn, "aiims-bilaspur", "AIIMS Bilaspur", "https://aiimsbilaspur.edu.in/tender")
        _seed_source(conn, "disabled-source", "Disabled Portal", "https://disabled.example.in/")
        conn.exec_driver_sql("UPDATE sources SET status='disabled' WHERE key='disabled-source'")

        t_hll_open = _seed_tender(
            conn, "HLL/2026/001", source="hll",
            url="https://www.lifecarehll.com/tender/001.pdf",
            procurement_status="open",
            deadline=now + timedelta(days=5),
            deadline_date=(now + timedelta(days=5)).date(),
            deadline_verified=True,
        )
        t_hll_closed = _seed_tender(
            conn, "HLL/2026/002", source="hll",
            url="https://www.lifecarehll.com/tender/002.pdf",
            procurement_status="closed",
        )
        t_hll_excluded = _seed_tender(
            conn, "HLL/2026/003", source="hll",
            url="https://www.lifecarehll.com/tender/003.pdf",
            review_state="excluded",
        )
        t_bilaspur = _seed_tender(
            conn, "BILASPUR/2026/001", source="aiims-bilaspur",
            url="https://aiimsbilaspur.edu.in/tender/001.pdf",
            procurement_status="unknown",
        )
        t_jammu = _seed_tender(
            conn, "JAMMU/2026/001", source="disabled-source",
            url="https://disabled.example.in/tender/001.pdf",
            procurement_status="unknown",
        )

    # Validation: missing source_key -> 422; unknown source_key -> 404.
    assert client.post("/verification/jobs", json={"action": "verify_source"}).status_code == 422
    assert client.post("/verification/jobs", json={"action": "verify_eligible", "scope": "verify_source"}).status_code == 422
    assert client.post("/verification/jobs", json={"action": "verify_source", "source_key": "nonexistent-src"}).status_code == 404

    # Policy guard: user-disabled source never queues automatic verification.
    jammu_resp = client.post("/verification/jobs", json={"action": "verify_source", "source_key": "disabled-source"})
    assert jammu_resp.status_code == 200
    assert jammu_resp.json() == {"eligible": 0, "queued": 0, "source_key": "disabled-source"}

    # Action form: verify_source for HLL queues only open/eligible HLL tender (skips closed & excluded).
    hll_resp = client.post("/verification/jobs", json={"action": "verify_source", "source_key": "hll"})
    assert hll_resp.status_code == 200
    assert hll_resp.json() == {"eligible": 1, "queued": 1, "source_key": "hll"}

    # Scope form: verify_eligible with scope=verify_source queues only AIIMS Bilaspur.
    bilaspur_resp = client.post(
        "/verification/jobs",
        json={"action": "verify_eligible", "scope": "verify_source", "source_key": "aiims-bilaspur"},
    )
    assert bilaspur_resp.status_code == 200
    assert bilaspur_resp.json() == {"eligible": 1, "queued": 1, "source_key": "aiims-bilaspur"}

    with database_engine().connect() as conn:
        queued_tenders = set(conn.execute(text(
            "SELECT tender_id FROM verification_jobs WHERE action='verify_source' AND state='queued'"
        )).scalars())
    assert queued_tenders == {t_hll_open, t_bilaspur}
    assert t_hll_closed not in queued_tenders
    assert t_hll_excluded not in queued_tenders
    assert t_jammu not in queued_tenders


def test_fair_source_page_claiming_round_robin_and_failing_source_isolation(catalog, client):
    src_a = catalog("aa", 2)
    src_b = catalog("bb", 2)
    src_c = catalog("cc", 2)
    uid = start(client)

    # First pass: untouched sources must each get a turn before any source gets a second page.
    first_round = []
    for _ in range(3):
        claim = scans_worker.claim_page(uuid4())
        assert claim is not None
        first_round.append((claim.source_key, claim.number))
        adapter = {"aa": src_a, "bb": src_b, "cc": src_c}[claim.source_key]
        if claim.source_key == "aa":
            # Source aa fails on page 1, leaving its second independent page pending.
            scans_worker.fail_page(claim, "TIMEOUT", "Portal timed out on page 1.")
            with scans.transaction() as conn:
                conn.execute(
                    "UPDATE scan_pages SET status='pending' WHERE scan_id=%s AND source_key='aa' AND page_number=2",
                    (uid,),
                )
        else:
            spec = adapter.plan()[claim.number - 1]
            scans_worker.finish_page(claim, adapter, adapter.fetch(spec))
    assert first_round == [("aa", 1), ("bb", 1), ("cc", 1)]

    # Expire host cooldowns so all three sources' page 2 are eligible simultaneously.
    # Even though aa's failure timestamp is older than bb/cc's completion if backdated slightly,
    # aa carries a failed page in this scan so healthy bb and cc must get page 2 BEFORE failing aa.
    with scans.transaction() as conn:
        conn.execute("UPDATE scan_hosts SET next_allowed=NULL, lease_until=NULL, lease_token=NULL")
        conn.execute(
            "UPDATE scan_pages SET last_attempt=now() - interval '10 seconds' WHERE scan_id=%s AND source_key='aa' AND page_number=1",
            (uid,),
        )
        conn.execute(
            "UPDATE scan_pages SET last_attempt=now() - interval '5 seconds', completed_at=now() - interval '5 seconds' WHERE scan_id=%s AND source_key='bb' AND page_number=1",
            (uid,),
        )
        conn.execute(
            "UPDATE scan_pages SET last_attempt=now() - interval '2 seconds', completed_at=now() - interval '2 seconds' WHERE scan_id=%s AND source_key='cc' AND page_number=1",
            (uid,),
        )

    second_round = []
    for _ in range(3):
        expire_gates()
        claim = scans_worker.claim_page(uuid4())
        assert claim is not None
        second_round.append((claim.source_key, claim.number))
        adapter = {"aa": src_a, "bb": src_b, "cc": src_c}[claim.source_key]
        spec = adapter.plan()[claim.number - 1]
        scans_worker.finish_page(claim, adapter, adapter.fetch(spec))

    # Healthy least-recently-finished bb runs first, then healthy cc, and failing aa runs last (not starved!).
    assert second_round == [("bb", 2), ("cc", 2), ("aa", 2)]


def test_healthy_sources_continue_while_one_source_awaits_captcha_and_diagnostics_distinguish_validation(catalog, client):
    src_a = catalog("aa", 2)
    catalog("bb", 1)
    src_a.fetch_error = FetchError("CAPTCHA_REQUIRED", "Official portal presented a CAPTCHA.", http_status=403)
    start(client)

    # Worker processes aa (CAPTCHA_REQUIRED) and then immediately continues with healthy bb.
    assert scans_worker.process_one(uuid4())
    assert scans_worker.process_one(uuid4())
    assert not scans_worker.process_one(uuid4())

    run = snapshot(client)
    sources = {s["key"]: s for s in run["sources"]}
    assert sources["aa"]["status"] == "blocked_captcha"
    assert sources["bb"]["status"] == "completed"

    assistance = client.get("/assistance").json()
    assert len(assistance["tasks"]) == 1
    diag = assistance["workflow_diagnostics"]
    assert diag["workflow_validation_status"] in {"interactive_session_ready", "fixture_tested"}
    assert diag["live_session_validation_status"] in {
        "live_captcha_observed_interactive",
        "live_captcha_observed_manual_only",
    }
    assert isinstance(diag["session_continuation_supported"], bool)
    assert diag["independent_source_isolation"] is True
    assert diag["healthy_sources_continue"] is True
    assert diag["blocked_captcha_hosts"] == ["aa.invalid"]
    assert diag["completed_healthy_sources"] == 1


def test_rich_search_ranks_exact_id_first_and_searches_aliases_equipment_boq_and_documents(test_schema, client):
    migrate()
    now = datetime.now(timezone.utc)
    with database_engine().begin() as conn:
        _seed_source(conn, "gem", "GeM All Bids", "https://bidplus.gem.gov.in/all-bids")
        _seed_source(conn, "disabled-source", "Disabled Portal", "https://disabled.example.in/")
        conn.exec_driver_sql("UPDATE sources SET status='disabled' WHERE key='disabled-source'")

        # Tender A: exact official ID match target.
        t_exact = _seed_tender(
            conn, "GEM/2026/B/9990001",
            procurement_status="open",
            deadline=now + timedelta(days=6),
            deadline_date=(now + timedelta(days=6)).date(),
            deadline_verified=True,
        )
        conn.execute(text("UPDATE tenders SET title='General ICU equipment supply', verified_reference='GEM/2026/B/9990001' WHERE id=:id"), {"id": t_exact})

        # Tender B: mentions Tender A's ID in title (should rank AFTER exact ID match).
        t_mention = _seed_tender(
            conn, "GEM/2026/B/9990002",
            procurement_status="open",
            deadline=now + timedelta(days=2),
            deadline_date=(now + timedelta(days=2)).date(),
            deadline_verified=True,
        )
        conn.execute(text("UPDATE tenders SET title='Aaa Corrigendum referencing GEM/2026/B/9990001' WHERE id=:id"), {"id": t_mention})

        # Tender C: institutional buyer full name, equipment item, direct doc findings, AND child BOQ attachment findings.
        t_rich = _seed_tender(
            conn, "GEM/2026/B/9990003",
            procurement_status="open",
            deadline=now + timedelta(days=10),
            deadline_date=(now + timedelta(days=10)).date(),
            deadline_verified=True,
        )
        conn.execute(text("""
            UPDATE tenders
            SET title='Hospital medical procurement',
                buyer='Pandit Bhagwat Dayal Sharma University of Health Sciences, Rohtak',
                consignee='Department of Anaesthesiology, Rohtak, Haryana'
            WHERE id=:id
        """), {"id": t_rich})
        conn.execute(text("""
            INSERT INTO tender_items(tender_id, item_key, description, category_key, classification, evidence, evidence_url)
            VALUES (:tid, 'defib-1', 'High-frequency biphasic defibrillator with pacing', 'DEFIBRILLATORS', 'confirmed', 'Technical schedule page 4', :url)
        """), {"tid": t_rich, "url": GEM})
        _mark_target_region(conn, t_rich, "haryana")

        doc_digest = sha256(b"direct-doc-9990003").hexdigest()
        boq_digest = sha256(b"boq-sheet-9990003").hexdigest()
        conn.execute(text("INSERT INTO scan_hosts(host) VALUES ('mkp.gem.gov.in') ON CONFLICT DO NOTHING"))
        conn.execute(text("""
            INSERT INTO document_files(digest, kind, bytes, findings)
            VALUES (:d, 'pdf', 200, CAST(:f AS jsonb))
        """), {"d": doc_digest, "f": json.dumps({"notes": ["Official spec clause token: UNIQUE_DOC_SPEC_7741"], "items": []})})
        conn.execute(text("""
            INSERT INTO document_files(digest, kind, bytes, findings)
            VALUES (:d, 'csv', 150, CAST(:f AS jsonb))
        """), {"d": boq_digest, "f": json.dumps({"items": [{"description": "BOQ_MULTI_CHANNEL_SYRINGE_9912", "quantity": 12}], "notes": []})})
        parent_doc_id = conn.scalar(text("""
            INSERT INTO tender_documents(tender_id, digest, filename, source_url, provenance)
            VALUES (:tid, :d, 'gem-bid-9990003.pdf', 'https://bidplus.gem.gov.in/showbidDocument/9990003', 'official_retrieval')
            RETURNING id
        """), {"tid": t_rich, "d": doc_digest})
        att_id = conn.scalar(text("""
            INSERT INTO attachment_inspections(
                url, host, kind, role, priority, state, retrieval_state, extraction_state,
                access_requirement, digest, relevant
            )
            VALUES (
                'https://mkp.gem.gov.in/boq/9990003.csv', 'mkp.gem.gov.in', 'spreadsheet',
                'boq_line_items', 100, 'processed', 'downloaded', 'extracted', 'public', :d, true
            )
            RETURNING id
        """), {"d": boq_digest})
        conn.execute(text("""
            INSERT INTO attachment_parents(attachment_id, parent_document_id, page_number, priority)
            VALUES (:att, :doc, 1, 100)
        """), {"att": att_id, "doc": parent_doc_id})

        # Additional dispositions to verify clear per-tender explanations in /overview.
        t_outside = _seed_tender(conn, "GEM/2026/B/9990004")
        _mark_outside_target(conn, t_outside)
        t_nonqual = _seed_tender(conn, "GEM/2026/B/9990005")
        _mark_non_qualifying_boq(conn, t_nonqual)
        t_jammu = _seed_tender(conn, "JAMMU/2026/9990006", source="disabled-source", url="https://disabled.example.in/n.pdf")
        t_excl = _seed_tender(conn, "GEM/2026/B/9990007", review_state="excluded")

    # 1. Exact tender ID ranks strictly FIRST (even though Tender B sorts earlier alphabetically and has earlier deadline).
    exact_ids = client.get("/tenders/search", params={"q": "gem/2026/b/9990001"}).json()["ids"]
    assert exact_ids[0] == str(t_exact)
    assert str(t_mention) in exact_ids

    # 2. Partial tender ID also ranks exact/substring ID match first.
    partial_ids = client.get("/tenders/search", params={"q": "9990001"}).json()["ids"]
    assert partial_ids[0] == str(t_exact)

    # 3. Institution alias search ("PGIMS" -> Pandit Bhagwat Dayal Sharma / Rohtak).
    alias_ids = client.get("/tenders/search", params={"q": "PGIMS"}).json()["ids"]
    assert str(t_rich) in alias_ids

    # 4. Combined institution alias + equipment description search.
    combo_ids = client.get("/tenders/search", params={"q": "PGIMS defibrillator"}).json()["ids"]
    assert combo_ids == [str(t_rich)]

    # 5. Direct official document findings text search.
    doc_ids = client.get("/tenders/search", params={"q": "UNIQUE_DOC_SPEC_7741"}).json()["ids"]
    assert doc_ids == [str(t_rich)]

    # 6. Extracted child BOQ spreadsheet content search.
    boq_ids = client.get("/tenders/search", params={"q": "BOQ_MULTI_CHANNEL_SYRINGE_9912"}).json()["ids"]
    assert boq_ids == [str(t_rich)]

    # 7. Overview exposes watchlist buyer and clear per-tender inclusion/exclusion/blocked explanations.
    ov = client.get("/overview").json()
    by_key = {row["key"]: row for row in ov["tenders"]}
    assert by_key[str(t_rich)]["watchlist_buyer"] == "PGIMS Rohtak / UHSR"
    assert "outside the six target regions" in by_key[str(t_outside)]["disposition_explanation"].lower()
    assert "no qualifying critical-care equipment" in by_key[str(t_nonqual)]["disposition_explanation"].lower()
    assert "disabled by user policy" in by_key[str(t_jammu)]["disposition_explanation"].lower()
    assert "operator review decision" in by_key[str(t_excl)]["disposition_explanation"].lower()


def test_schedule_visibility_reports_off_state_retries_missed_slots_and_worker_availability(catalog, client):
    src = catalog("one", 1)
    # Default off state with no workers and no scans.
    initial = client.get("/scans/schedule").json()
    assert initial["frequency"] == "off"
    assert initial["enabled"] is False
    assert initial["next_scheduled_execution"] is None
    assert initial["last_execution"] is None
    assert initial["last_successful_completion_at"] is None
    assert initial["missed_executions"] == 0
    assert initial["pending_retries"] == 0
    assert initial["worker_available"] is False
    assert initial["active_workers"] == 0

    # Worker heartbeat marks worker available.
    scans_worker.heartbeat(uuid4())
    with_worker = client.get("/scans/schedule").json()
    assert with_worker["worker_available"] is True
    assert with_worker["active_workers"] == 1
    assert with_worker["worker_last_seen_at"] is not None

    # Completed scan populates last_execution and last_successful_completion_at while schedule stays off.
    start(client)
    claim = scans_worker.claim_page(uuid4())
    assert scans_worker.finish_page(claim, src, src.fetch(src.plan()[0]))
    after_success = client.get("/scans/schedule").json()
    assert after_success["enabled"] is False
    assert after_success["last_execution"]["status"] == "completed"
    assert after_success["last_successful_completion_at"] is not None

    # Failed retryable scan page + queued verification retry job surface in pending_retries while still off.
    expire_gates()
    src.fetch_error = FetchError("TIMEOUT", "Temporary timeout.")
    start(client)
    assert scans_worker.process_one(uuid4())
    with database_engine().begin() as conn:
        t_retry = _seed_tender(conn, "GEM/2026/B/9991111")
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id, action, state)
            VALUES (:tid, 'retry_failures', 'queued')
        """), {"tid": t_retry})
    with_retries = client.get("/scans/schedule").json()
    assert with_retries["enabled"] is False
    assert with_retries["pending_scan_retries"] == 1
    assert with_retries["pending_verification_retries"] == 1
    assert with_retries["pending_retries"] == 2

    # Temporarily enable daily schedule and simulate an overdue slot -> missed_executions > 0, then return to off.
    payload = {"frequency": "daily", "mode": "quick", "local_time": "09:00", "weekday": 0}
    assert client.put("/scans/schedule", json=payload).status_code == 200
    with scans.transaction() as conn:
        conn.execute("UPDATE local_scan_schedule SET next_due_at = now() - interval '25 hours'")
    overdue = client.get("/scans/schedule").json()
    assert overdue["enabled"] is True
    assert overdue["due_waiting"] is True
    assert overdue["missed_executions"] == 2

    turned_off = client.put("/scans/schedule", json={**payload, "frequency": "off"}).json()
    assert turned_off["enabled"] is False
    assert turned_off["next_scheduled_execution"] is None
    assert turned_off["missed_executions"] == 0
