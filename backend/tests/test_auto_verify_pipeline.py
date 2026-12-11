"""Phase 11 regression tests for automatic verification, prioritization, reconciliation, and workspace controls."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json

import pytest
from sqlalchemy import text

from critical_app import auto_verify, scans, scans_worker
from critical_app.database import database_engine
from critical_app.documents import document_path
from tests.test_auto_verify import GEM, pdf, run_to_finish
from tests.test_foundation import client, migrate, test_schema  # noqa: F401


def _seed_source(conn, key="gem", name="GeM", url="https://bidplus.gem.gov.in/all-bids"):
    conn.execute(
        text("INSERT INTO sources(key,name,url) VALUES (:key,:name,:url) ON CONFLICT DO NOTHING"),
        {"key": key, "name": name, "url": url},
    )


def _seed_tender(
    conn,
    ref,
    *,
    source="gem",
    url=GEM,
    review_state="review",
    procurement_status="unknown",
    deadline=None,
    deadline_date=None,
    deadline_verified=False,
    first_seen_days_ago=0,
    conflict=False,
    listed_end_date=None,
    observation_days_ago=0,
):
    _seed_source(conn, source)
    tid = conn.scalar(text("""
        INSERT INTO tenders(
            identity_namespace, official_id, title, source_key, url,
            review_state, procurement_status, deadline, deadline_date,
            deadline_verified, first_seen, auto_verification_conflict
        )
        VALUES (
            :ns, :ref, :title, :source, :url,
            :review_state, :procurement_status, :deadline, :deadline_date,
            :deadline_verified, now() - (:days * interval '1 day'), :conflict
        )
        RETURNING id
    """), {
        "ns": f"{source}:{ref}",
        "ref": ref,
        "title": f"Tender {ref}",
        "source": source,
        "url": url,
        "review_state": review_state,
        "procurement_status": procurement_status,
        "deadline": deadline,
        "deadline_date": deadline_date,
        "deadline_verified": deadline_verified,
        "days": first_seen_days_ago,
        "conflict": conflict,
    })
    payload = {"reference": ref, "url": url}
    if listed_end_date:
        payload["listed_end_date"] = listed_end_date
    conn.execute(text("""
        INSERT INTO source_observations(source_key, listing_url, observation_key, payload, content_hash, tender_id, observed_at)
        VALUES (:source, :listing, :key, CAST(:payload AS jsonb), :hash, :tid, now() - (:obs_days * interval '1 day'))
    """), {
        "source": source,
        "listing": auto_verify.gem.LISTING if source == "gem" else url,
        "key": f"obs-{ref}",
        "payload": json.dumps(payload),
        "hash": sha256(ref.encode()).hexdigest()[:16],
        "tid": tid,
        "obs_days": observation_days_ago,
    })
    return tid


def _mark_outside_target(conn, tender_id):
    job_id = conn.scalar(text("""
        INSERT INTO verification_jobs(tender_id, action, state, finished_at)
        VALUES (:tid, 'verify', 'partial', now() - interval '14 days') RETURNING id
    """), {"tid": tender_id})
    conn.execute(text("""
        INSERT INTO verification_evidence(
            job_id, tender_id, field, value, location, excerpt, source_url, document_hash, parser_version
        )
        VALUES (
            :job, :tid, 'delivery_outside', 'Maharashtra', 'Consignee table',
            'District Hospital, Mumbai, Maharashtra 400001', :url, 'outside-hash', 'official-layout-14'
        )
    """), {"job": job_id, "tid": tender_id, "url": GEM})


def _mark_target_region(conn, tender_id, region="punjab"):
    conn.execute(text("""
        INSERT INTO tender_regions(tender_id, region_key, evidence, evidence_url)
        VALUES (:tid, :region, 'Official consignee table', :url)
    """), {"tid": tender_id, "region": region, "url": GEM})


def _mark_confirmed_equipment(conn, tender_id, category="INFUSION_PUMPS"):
    conn.execute(text("""
        INSERT INTO tender_items(tender_id, item_key, description, category_key, classification, evidence, evidence_url)
        VALUES (:tid, 'item-1', 'Syringe infusion pump', :category, 'confirmed', 'Page 1', :url)
    """), {"tid": tender_id, "category": category, "url": GEM})


def _mark_non_qualifying_boq(conn, tender_id):
    digest_parent = sha256(f"parent-{tender_id}".encode()).hexdigest()
    digest_boq = sha256(f"boq-{tender_id}".encode()).hexdigest()
    conn.execute(text("INSERT INTO scan_hosts(host) VALUES ('mkp.gem.gov.in') ON CONFLICT DO NOTHING"))
    for digest in (digest_parent, digest_boq):
        conn.execute(text("""
            INSERT INTO document_files(digest, kind, bytes, findings)
            VALUES (:d, 'pdf', 100, CAST(:f AS jsonb))
            ON CONFLICT DO NOTHING
        """), {"d": digest, "f": json.dumps({"items": [], "notes": [], "sheet_coverage": {"complete": True}})})
    doc_id = conn.scalar(text("""
        INSERT INTO tender_documents(tender_id, digest, filename, source_url, provenance)
        VALUES (:tid, :d, 'bid.pdf', :url, 'official_retrieval') RETURNING id
    """), {"tid": tender_id, "d": digest_parent, "url": f"{GEM}/{tender_id}"})
    att_id = conn.scalar(text("""
        INSERT INTO attachment_inspections(
            url, host, kind, role, priority, state, retrieval_state, extraction_state,
            access_requirement, digest, relevant
        )
        VALUES (
            :url, 'mkp.gem.gov.in', 'spreadsheet', 'boq_line_items', 100,
            'processed', 'downloaded', 'extracted', 'public', :d, false
        )
        RETURNING id
    """), {"url": f"https://mkp.gem.gov.in/boq/{tender_id}.csv", "d": digest_boq})
    conn.execute(text("""
        INSERT INTO attachment_parents(attachment_id, parent_document_id, page_number, priority)
        VALUES (:att, :doc, 1, 100)
    """), {"att": att_id, "doc": doc_id})


def test_priority_ordering_claims_urgent_before_commercial_unresolved_historical(test_schema):
    migrate()
    now = datetime.now(timezone.utc)
    with database_engine().begin() as conn:
        # Seed in reverse priority order so insertion ID cannot accidentally satisfy priority ordering.
        t_hist = _seed_tender(
            conn, "GEM/2026/B/9000004",
            procurement_status="open", deadline=now - timedelta(days=2),
            deadline_date=(now - timedelta(days=2)).date(), deadline_verified=True,
            first_seen_days_ago=20,
        )
        t_unresolved = _seed_tender(
            conn, "GEM/2026/B/9000003",
            procurement_status="unknown", deadline=None, deadline_date=None,
            first_seen_days_ago=20,
        )
        t_commercial = _seed_tender(
            conn, "GEM/2026/B/9000002",
            procurement_status="open", deadline=now + timedelta(days=21),
            deadline_date=(now + timedelta(days=21)).date(), deadline_verified=True,
            first_seen_days_ago=15,
        )
        _mark_target_region(conn, t_commercial, "haryana")
        t_urgent = _seed_tender(
            conn, "GEM/2026/B/9000001",
            procurement_status="open", deadline=now + timedelta(days=2),
            deadline_date=(now + timedelta(days=2)).date(), deadline_verified=True,
            first_seen_days_ago=15,
        )
        _mark_target_region(conn, t_urgent, "punjab")

        for tid in (t_hist, t_unresolved, t_commercial, t_urgent):
            conn.execute(text("INSERT INTO verification_jobs(tender_id, action) VALUES (:tid, 'verify')"), {"tid": tid})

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

    assert claimed_order == [t_urgent, t_commercial, t_unresolved, t_hist]


def test_reconcile_queues_stranded_and_reopened_never_duplicates_resolved(test_schema, client):
    migrate()
    now = datetime.now(timezone.utc)
    with database_engine().begin() as conn:
        t_stranded = _seed_tender(conn, "GEM/2026/B/9100001", first_seen_days_ago=1)
        t_outside = _seed_tender(conn, "GEM/2026/B/9100002", first_seen_days_ago=1)
        _mark_outside_target(conn, t_outside)

        t_non_qual = _seed_tender(conn, "GEM/2026/B/9100003", first_seen_days_ago=1)
        _mark_non_qualifying_boq(conn, t_non_qual)

        t_cancelled = _seed_tender(conn, "GEM/2026/B/9100004", procurement_status="cancelled")
        t_expired = _seed_tender(
            conn, "GEM/2026/B/9100005", procurement_status="open",
            deadline=now - timedelta(days=1), deadline_date=(now - timedelta(days=1)).date(), deadline_verified=True,
        )
        t_past_date = _seed_tender(
            conn, "GEM/2026/B/9100012", deadline_date=(now - timedelta(days=2)).date(),
        )
        t_human = _seed_tender(conn, "GEM/2026/B/9100006", conflict=True)
        t_buyer = _seed_tender(conn, "GEM/2026/B/9100007")
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id, action, state, error_code, finished_at)
            VALUES (:tid, 'verify', 'partial', 'MATERIAL_AMENDMENT_REVIEW', now() - interval '1 day')
        """), {"tid": t_buyer})

        t_external = _seed_tender(conn, "GEM/2026/B/9100008")
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id, action, state, error_code, finished_at)
            VALUES (:tid, 'verify', 'blocked', 'CAPTCHA_REQUIRED', now() - interval '1 day')
        """), {"tid": t_external})

        # Previously expired tender that received an authentic official listing extension AFTER its last job
        t_reopened = _seed_tender(
            conn, "GEM/2026/B/9100009", procurement_status="open",
            deadline=now - timedelta(days=1), deadline_date=(now - timedelta(days=1)).date(), deadline_verified=True,
        )
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id, action, state, created_at, finished_at)
            VALUES (:tid, 'verify', 'complete', now() - interval '2 days', now() - interval '2 days')
        """), {"tid": t_reopened})
        conn.execute(text("""
            INSERT INTO verification_listing_changes(tender_id, changed_at)
            VALUES (:tid, now() - interval '1 hour')
        """), {"tid": t_reopened})

        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id, action, state, created_at, finished_at)
            VALUES (:tid, 'reprocess_saved', 'complete', now() - interval '20 minutes', now() - interval '20 minutes')
        """), {"tid": t_reopened})

        # A completed document must stay complete when the rate-limited status check is retried.
        t_retry = _seed_tender(conn, "GEM/2026/B/9100010")
        conn.execute(text("""
            WITH previous AS (
                INSERT INTO verification_jobs(tender_id, action, state, error_code, finished_at)
                VALUES (:tid, 'verify', 'failed', 'TIMEOUT', now() - interval '2 hours') RETURNING id
            )
            INSERT INTO verification_steps(job_id, kind, url, state, code)
            SELECT id, 'document', :url, 'failed', 'TIMEOUT' FROM previous
        """), {"tid": t_retry, "url": GEM})
        j_retry = conn.scalar(text("""
            INSERT INTO verification_jobs(tender_id, action, state, error_code, finished_at)
            VALUES (:tid, 'verify', 'blocked', 'RATE_LIMITED', now() - interval '1 hour') RETURNING id
        """), {"tid": t_retry})
        conn.execute(text("""
            INSERT INTO verification_steps(job_id, kind, url, state, code)
            VALUES (:job, 'gem_status', :url, 'blocked', 'RATE_LIMITED')
        """), {"job": j_retry, "url": auto_verify.gem.LISTING})

        conn.execute(text("""
            INSERT INTO verification_steps(job_id, kind, url, state)
            VALUES (:job, 'document', :url, 'complete')
        """), {"job": j_retry, "url": GEM})

        # Transient failure that already exhausted MAX_RETRY_ATTEMPTS=3 -> must NOT loop
        t_exhausted = _seed_tender(conn, "GEM/2026/B/9100011")
        for idx in range(3):
            je = conn.scalar(text("""
                INSERT INTO verification_jobs(tender_id, action, state, error_code, finished_at)
                VALUES (:tid, 'verify', 'failed', 'TIMEOUT', now() - (:h * interval '1 hour')) RETURNING id
            """), {"tid": t_exhausted, "h": 4 - idx})
            conn.execute(text("""
                INSERT INTO verification_steps(job_id, kind, url, state, code)
                VALUES (:job, 'gem_status', :url, 'failed', 'TIMEOUT')
            """), {"job": je, "url": auto_verify.gem.LISTING})

    dry = auto_verify.reconcile_unverified_candidates(dry_run=True)
    assert dry == {"eligible": 3, "queued": 0, "reopened": 1, "stranded": 1, "retryable": 1, "paused": False}

    monitor = client.get("/verification/jobs", params={"limit": 1})
    assert monitor.status_code == 200, monitor.text
    assert monitor.json()["summary"]["eligible"] == dry["eligible"]
    for tender, expected in ((t_retry, 1), (t_buyer, 0), (t_outside, 0), (t_past_date, 0)):
        monitor = client.get("/verification/jobs", params={"tender_id": str(tender), "limit": 1})
        assert monitor.status_code == 200, monitor.text
        assert monitor.json()["summary"]["eligible"] == expected

    response = client.post("/verification/jobs", json={"action": "verify_eligible", "scope": "all_eligible", "limit": 1})
    assert response.status_code == 200, response.text
    assert response.json() == {"eligible": 3, "queued": 1}

    result = auto_verify.reconcile_unverified_candidates()
    assert result["eligible"] == result["queued"] == 2

    # Second call creates zero duplicates
    second = auto_verify.reconcile_unverified_candidates()
    assert second["queued"] == 0

    with database_engine().connect() as conn:
        queued_ids = set(conn.exec_driver_sql(
            "SELECT tender_id FROM verification_jobs WHERE state='queued'"
        ).scalars().all())
        retry = conn.execute(text("""
            SELECT j.action, j.initialized, s.kind, s.url, s.state
            FROM verification_jobs j JOIN verification_steps s ON s.job_id=j.id
            WHERE j.tender_id=:tender AND j.state='queued'
        """), {"tender": t_retry}).all()
    assert retry == [("retry_failures", True, "gem_status", auto_verify.gem.LISTING, "queued")]
    assert queued_ids == {t_stranded, t_reopened, t_retry}
    assert queued_ids.isdisjoint({
        t_outside, t_non_qual, t_cancelled, t_expired, t_past_date, t_human, t_buyer, t_external, t_exhausted,
    })


def test_scan_worker_skips_resolved_records_without_change_and_reopens_on_extension(test_schema):
    migrate()
    import psycopg.types.json

    with database_engine().begin() as conn:
        t_new = _seed_tender(conn, "GEM/2026/B/9200001")
        t_outside = _seed_tender(conn, "GEM/2026/B/9200002")
        _mark_outside_target(conn, t_outside)
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id, action, state, finished_at)
            VALUES (:tid, 'verify', 'partial', now() - interval '14 days')
        """), {"tid": t_outside})

    with scans.transaction() as conn:
        queued = scans_worker.queue_listing_verification(conn, "gem", [str(t_new), str(t_outside)])
        assert queued == 1
        rows = conn.execute("SELECT tender_id FROM verification_jobs WHERE state='queued'").fetchall()
        assert [r[0] for r in rows] == [t_new]

    # Now an authentic deadline extension arrives for the previously outside/old record
    with scans.transaction() as conn:
        conn.execute("""
            INSERT INTO source_observations(source_key, listing_url, observation_key, payload, content_hash, tender_id)
            VALUES ('gem', %s, %s, %s, 'ext-hash', %s)
        """, (
            auto_verify.gem.LISTING,
            "obs-GEM/2026/B/9200002",
            psycopg.types.json.Jsonb({"reference": "GEM/2026/B/9200002", "url": GEM, "listed_extension_date": "2099-12-20"}),
            t_outside,
        ))
        reopened = scans_worker.queue_listing_verification(conn, "gem", [str(t_outside)])
        assert reopened == 1


def test_batch_scopes_and_pause_resume_cancel_controls(test_schema, client, monkeypatch, tmp_path):
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    now = datetime.now(timezone.utc)
    future_date = (now + timedelta(days=5)).date().isoformat()

    with database_engine().begin() as conn:
        # Target candidate with confirmed region & future deadline
        t_target = _seed_tender(
            conn, "GEM/2026/B/9300001", procurement_status="open",
            deadline=now + timedelta(days=5), deadline_date=(now + timedelta(days=5)).date(),
            deadline_verified=False, first_seen_days_ago=12, listed_end_date=future_date,
        )
        _mark_target_region(conn, t_target, "punjab")
        _mark_confirmed_equipment(conn, t_target)

        # Deadline unknown & recently discovered
        t_unknown = _seed_tender(
            conn, "GEM/2026/B/9300002", procurement_status="unknown",
            deadline=None, deadline_date=None, first_seen_days_ago=2,
        )

        # Outside target -> must be skipped by eligible/target/likely_active/deadline_unknown/recently_discovered
        t_outside = _seed_tender(
            conn, "GEM/2026/B/9300003", procurement_status="open",
            deadline=None, deadline_date=None, first_seen_days_ago=1, listed_end_date=future_date,
        )
        _mark_outside_target(conn, t_outside)

        # Reverse auction -> excluded from verify_likely_active
        t_ra = _seed_tender(
            conn, "GEM/2026/R/9300004", procurement_status="open",
            deadline_date=(now + timedelta(days=3)).date(), first_seen_days_ago=1, listed_end_date=future_date,
        )

    # 1. verify_likely_active picks t_target (not outside, not RA, not unknown-deadline without listing)
    res = client.post("/verification/jobs", json={"action": "verify_likely_active"})
    assert res.status_code == 200, res.text
    assert res.json() == {"eligible": 1, "queued": 1}

    # 2. Pause verification globally
    paused = client.post("/verification/jobs", json={"action": "pause_verification"})
    assert paused.status_code == 200
    assert paused.json()["paused"] is True
    assert paused.json()["affected"] == 1

    # While paused, claim() returns None and reconcile does not queue
    assert auto_verify.claim() is None
    assert auto_verify.reconcile_unverified_candidates()["paused"] is True

    # GET /verification/jobs reflects paused state and summary counts
    snap = client.get("/verification/jobs").json()
    assert snap["paused"] is True
    assert snap["summary"]["paused"] == 1
    assert snap["summary"]["pending"] == 0
    assert snap["jobs"][0]["paused"] is True

    # 3. Resume verification
    resumed = client.post("/verification/jobs", json={"action": "resume_verification"})
    assert resumed.status_code == 200
    assert resumed.json()["paused"] is False
    assert resumed.json()["affected"] == 1

    snap = client.get("/verification/jobs").json()
    assert snap["paused"] is False
    assert snap["summary"]["pending"] == 1
    assert snap["summary"]["paused"] == 0

    # 4. Cancel verification
    cancelled = client.post("/verification/jobs", json={"action": "cancel_verification"})
    assert cancelled.status_code == 200
    assert cancelled.json()["affected"] == 1
    with database_engine().connect() as conn:
        row = conn.execute(
            text("SELECT state, error_code, lease_token FROM verification_jobs WHERE tender_id=:tid"),
            {"tid": t_target},
        ).one()
        assert row == ("partial", "CANCELLED", None)

    # 5. verify_deadline_unknown picks t_unknown (and skips outside_target)
    res = client.post("/verification/jobs", json={"action": "verify_deadline_unknown"})
    assert res.status_code == 200
    assert res.json() == {"eligible": 1, "queued": 1}
    client.post("/verification/jobs", json={"action": "cancel_verification"})

    # 6. verify_recently_discovered picks t_unknown + t_ra (not t_target 12d old, not t_outside)
    res = client.post("/verification/jobs", json={"action": "verify_recently_discovered"})
    assert res.status_code == 200
    assert res.json() == {"eligible": 2, "queued": 2}
    client.post("/verification/jobs", json={"action": "cancel_verification"})

    # 7. verify_target_candidates picks t_target (and also verify scope param works)
    res = client.post("/verification/jobs", json={"action": "verify_eligible", "scope": "target_candidates"})
    assert res.status_code == 200
    assert res.json()["eligible"] >= 1 and res.json()["queued"] >= 1
    client.post("/verification/jobs", json={"action": "cancel_verification"})

    # 8. The global alias does not replay cancelled jobs or pick outside-region tenders.
    res = client.post("/verification/jobs", json={"action": "verify_all_eligible"})
    assert res.status_code == 200
    assert res.json() == {"eligible": 0, "queued": 0}
    client.post("/verification/jobs", json={"action": "cancel_verification"})

    # 9. reprocess_saved_documents alias works with zero network requests
    body = pdf(["Bid Number: GEM/2026/B/9300001", "Item Category: Syringe Pump", "Delivery Address: Hospital, Punjab",
                "Closing Date: 31-12-2099 17:00:00"])
    digest = sha256(body).hexdigest()
    path = document_path(digest)
    path.parent.mkdir(parents=True)
    path.write_bytes(body)
    with database_engine().begin() as conn:
        conn.execute(text("""
            INSERT INTO document_files(digest, kind, bytes, findings)
            VALUES (:d, 'pdf', :b, '{"parser_version":"old","items":[],"notes":[]}')
        """), {"d": digest, "b": len(body)})
        conn.execute(text("""
            INSERT INTO tender_documents(tender_id, digest, filename, source_url, provenance)
            VALUES (:tid, :d, 'orig.pdf', :url, 'official_retrieval')
        """), {"tid": t_target, "d": digest, "url": GEM})
    monkeypatch.setattr(auto_verify, "retrieve_document", lambda *a: pytest.fail("Should not download during replay"))
    monkeypatch.setattr(auto_verify, "fetch_listing", lambda *a: pytest.fail("Should not fetch during replay"))
    res = client.post("/verification/jobs", json={"action": "reprocess_saved_documents"})
    assert res.status_code == 200
    assert res.json() == {"eligible": 1, "queued": 1}
    run_to_finish(t_target)


def test_explicit_error_classifications_and_queue_summary(test_schema, client):
    migrate()
    with database_engine().begin() as conn:
        t1 = _seed_tender(conn, "GEM/2026/B/9400001")
        t2 = _seed_tender(conn, "GEM/2026/B/9400002")
        t3 = _seed_tender(conn, "GEM/2026/B/9400003")
        t4 = _seed_tender(conn, "GEM/2026/B/9400004")
        t5 = _seed_tender(conn, "GEM/2026/B/9400005")
        t6 = _seed_tender(conn, "GEM/2026/B/9400006")

        # Save protected original for t2 so DOCUMENT_ERROR classifies as recoverable_saved
        d2 = sha256(b"orig").hexdigest()
        conn.execute(text("INSERT INTO document_files(digest, kind, bytes, findings) VALUES (:d, 'pdf', 4, '{}')"), {"d": d2})
        conn.execute(text("""
            INSERT INTO tender_documents(tender_id, digest, filename, source_url, provenance)
            VALUES (:tid, :d, 'orig.pdf', :url, 'official_retrieval')
        """), {"tid": t2, "d": d2, "url": GEM})

        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id, action, state, error_code, reason, finished_at)
            VALUES
                (:t1, 'verify', 'failed', 'TIMEOUT', 'Official portal timed out.', now()),
                (:t2, 'verify', 'failed', 'EXTRACTION_FAILED', 'Document could not be parsed.', now()),
                (:t3, 'verify', 'blocked', 'CAPTCHA_REQUIRED', 'Portal requested CAPTCHA.', now()),
                (:t4, 'verify', 'partial', 'FIELD_CONFLICT', 'Conflicting dates need review.', now()),
                (:t5, 'verify', 'partial', 'MATERIAL_AMENDMENT_REVIEW', 'Buyer amended technical terms.', now()),
                (:t6, 'verify', 'complete', NULL, 'Completed.', now())
        """), {"t1": t1, "t2": t2, "t3": t3, "t4": t4, "t5": t5, "t6": t6})

    resp = client.get("/verification/jobs", params={"limit": 20})
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    by_tender = {job["tender_id"]: job["error_classification"] for job in payload["jobs"]}
    assert by_tender[str(t1)] == "automatically_retryable"
    assert by_tender[str(t2)] == "recoverable_saved"
    assert by_tender[str(t3)] == "waiting_external"
    assert by_tender[str(t4)] == "human_action"
    assert by_tender[str(t5)] == "buyer_clarification"
    assert by_tender[str(t6)] == "final_disposition"

    summary = payload["summary"]
    assert summary["failed"] == 2
    assert summary["blocked"] == 1
    assert summary["completed"] == 1
    assert summary["externally_blocked"] >= 1
    assert summary["human_review"] >= 1
    assert summary["buyer_clarification"] >= 1
    assert set(payload["error_classifications"]) == {
        "automatically_retryable", "recoverable_saved", "waiting_external",
        "human_action", "buyer_clarification", "final_disposition",
    }


def test_bulk_retry_and_gap_count_skip_resolved_and_special_purpose_records(test_schema, client):
    migrate()
    with database_engine().begin() as conn:
        outside = _seed_tender(conn, "GEM/2026/B/9600001")
        _mark_outside_target(conn, outside)
        non_qualifying = _seed_tender(conn, "GEM/2026/B/9600002")
        _mark_non_qualifying_boq(conn, non_qualifying)
        auction = _seed_tender(conn, "GEM/2026/R/9600003")
        cancellation = _seed_tender(conn, "GEM/2026/B/9600004")
        retryable = _seed_tender(conn, "GEM/2026/B/9600005")
        for tender, kind in (
            (outside, "gem_status"), (non_qualifying, "gem_status"), (auction, "ra_status"),
            (cancellation, "gem_cancellation"), (retryable, "gem_status"),
        ):
            conn.execute(text("""
                WITH failed AS (
                    INSERT INTO verification_jobs(tender_id, action, state, error_code, finished_at)
                    VALUES (:tender, 'verify', 'failed', 'TIMEOUT', now()) RETURNING id
                )
                INSERT INTO verification_steps(job_id, kind, url, state, code)
                SELECT id, :kind, :url, 'failed', 'TIMEOUT' FROM failed
            """), {"tender": tender, "kind": kind, "url": auto_verify.gem.LISTING})

        for suffix, state, code in [(91, 'partial', 'CANCELLED'), (92, 'blocked', 'CAPTCHA_REQUIRED')]:
            held = _seed_tender(conn, f"GEM/2026/B/94000{suffix}")
            prior = conn.scalar(text("""
                INSERT INTO verification_jobs(tender_id,action,state,error_code,finished_at)
                VALUES (:tender,'verify','failed','TIMEOUT',now()) RETURNING id
            """), {"tender": held})
            conn.execute(text("""
                INSERT INTO verification_steps(job_id,kind,url,state,code)
                VALUES (:job,'gem_status',:url,'failed','TIMEOUT')
            """), {"job": prior, "url": auto_verify.gem.LISTING})
            conn.execute(text("""
                INSERT INTO verification_jobs(tender_id,action,state,error_code,finished_at)
                VALUES (:tender,'verify',:state,:code,now())
            """), {"tender": held, "state": state, "code": code})

    gaps = client.get("/verification/gaps")
    assert gaps.status_code == 200, gaps.text
    assert gaps.json()["summary"]["retryable_tenders"] == 1
    response = client.post("/verification/jobs", json={"action": "resume_incomplete"})
    assert response.status_code == 200, response.text
    assert response.json() == {"eligible": 1, "queued": 1}
    response = client.post("/verification/jobs", json={"action": "retry_failures"})
    assert response.status_code == 200, response.text
    assert response.json() == {"eligible": 0, "queued": 0}

    response = client.post("/verification/jobs", json={"action": "retry_failures", "tender_id": str(outside)})
    assert response.status_code == 200, response.text
    assert response.json() == {"eligible": 1, "queued": 1}


def test_retry_eligible_failures_and_cancel_running_fencing(test_schema, client):
    migrate()
    with database_engine().begin() as conn:
        t_transient = _seed_tender(conn, "GEM/2026/B/9500001")
        t_captcha = _seed_tender(conn, "GEM/2026/B/9500002")
        t_exhausted = _seed_tender(conn, "GEM/2026/B/9500003")

        j_trans = conn.scalar(text("""
            INSERT INTO verification_jobs(tender_id, action, state, error_code, finished_at)
            VALUES (:tid, 'verify', 'failed', 'TIMEOUT', now() - interval '10 minutes') RETURNING id
        """), {"tid": t_transient})
        conn.execute(text("""
            INSERT INTO verification_steps(job_id, kind, url, state, code)
            VALUES (:job, 'gem_status', :url, 'failed', 'TIMEOUT')
        """), {"job": j_trans, "url": auto_verify.gem.LISTING})

        j_cap = conn.scalar(text("""
            INSERT INTO verification_jobs(tender_id, action, state, error_code, finished_at)
            VALUES (:tid, 'verify', 'blocked', 'CAPTCHA_REQUIRED', now() - interval '10 minutes') RETURNING id
        """), {"tid": t_captcha})
        conn.execute(text("""
            INSERT INTO verification_steps(job_id, kind, url, state, code)
            VALUES (:job, 'gem_status', :url, 'blocked', 'CAPTCHA_REQUIRED')
        """), {"job": j_cap, "url": auto_verify.gem.LISTING})

        for idx in range(3):
            je = conn.scalar(text("""
                INSERT INTO verification_jobs(tender_id, action, state, error_code, finished_at)
                VALUES (:tid, 'verify', 'failed', 'TIMEOUT', now() - (:m * interval '1 minute')) RETURNING id
            """), {"tid": t_exhausted, "m": 10 - idx})
            conn.execute(text("""
                INSERT INTO verification_steps(job_id, kind, url, state, code)
                VALUES (:job, 'gem_status', :url, 'failed', 'TIMEOUT')
            """), {"job": je, "url": auto_verify.gem.LISTING})

    # retry_eligible_failures queues ONLY the bounded transient failure (not CAPTCHA, not exhausted)
    resp = client.post("/verification/jobs", json={"action": "retry_eligible_failures"})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"eligible": 1, "queued": 1}

    # Claim the job so it transitions to 'running' with an active lease token
    task = auto_verify.claim()
    assert task and task["tender"]["id"] == t_transient

    # Cancel while running -> sets partial/CANCELLED and clears lease_token
    cancelled = client.post("/verification/jobs", json={"action": "cancel_verification", "tender_id": str(t_transient)})
    assert cancelled.status_code == 200
    assert cancelled.json()["affected"] == 1

    # Verify the cancelled job has cleared lease so any in-flight worker is fenced
    with database_engine().connect() as conn:
        state, code, lease = conn.execute(text("""
            SELECT state, error_code, lease_token FROM verification_jobs WHERE id=:id
        """), {"id": task["job"]["id"]}).one()
        assert (state, code, lease) == ("partial", "CANCELLED", None)


def test_reconcile_queue_endpoint_and_per_tender_pause_resume(test_schema, client):
    migrate()
    with database_engine().begin() as conn:
        t1 = _seed_tender(conn, "GEM/2026/B/9600001")
        t2 = _seed_tender(conn, "GEM/2026/B/9600002")

    # Reconcile via API queues both stranded candidates
    resp = client.post("/verification/jobs", json={"action": "reconcile_queue"})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"eligible": 2, "queued": 2}

    # Pause only t1
    p1 = client.post("/verification/jobs", json={"action": "pause_verification", "tender_id": str(t1)})
    assert p1.status_code == 200 and p1.json()["affected"] == 1

    # claim() skips paused t1 and claims unpaused t2
    task = auto_verify.claim()
    assert task and task["tender"]["id"] == t2

    # Resume t1 -> now t1 can be claimed after host gate resets
    r1 = client.post("/verification/jobs", json={"action": "resume_verification", "tender_id": str(t1)})
    assert r1.status_code == 200 and r1.json()["affected"] == 1
    with database_engine().begin() as conn:
        conn.exec_driver_sql("UPDATE scan_hosts SET lease_token=NULL, lease_until=NULL, next_allowed=NULL")
    task2 = auto_verify.claim()
    assert task2 and task2["tender"]["id"] == t1

