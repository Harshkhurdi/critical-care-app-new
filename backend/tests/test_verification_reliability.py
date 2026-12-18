"""Deterministic unit and DB-backed tests for Wave 3 verification reliability & on-demand assisted handoff."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from critical_app import auto_verify, auto_verify_sources as avs, captcha_sessions as cs, scans, scans_worker
from critical_app.adapters.types import FetchError, PersistedPage
from critical_app.database import database_engine, database_url
from tests.test_auto_verify import BID, GEM
from tests.test_auto_verify_pipeline import _seed_source, _seed_tender
from tests.test_captcha_sessions import CAPTCHA_FORM_HTML, FakeBrowserDriver
from tests.test_foundation import client, migrate  # noqa: F401


@pytest.fixture
def test_schema(monkeypatch):
    """Isolated per-test PostgreSQL schema on criticalcare_test or criticalcare_test_* (never live DB)."""
    raw_url = os.getenv("TEST_DATABASE_URL")
    if not raw_url:
        pytest.skip("Set TEST_DATABASE_URL to a dedicated local criticalcare_test* database.")
    db_name = make_url(raw_url).database or ""
    if db_name != "criticalcare_test" and not db_name.startswith("criticalcare_test_"):
        pytest.fail("Integration tests require a dedicated criticalcare_test* database.")
    monkeypatch.setenv("DATABASE_URL", raw_url)
    engine = create_engine(database_url())
    schema = "test_" + uuid4().hex
    with engine.begin() as conn:
        assert conn.exec_driver_sql("SELECT current_database()").scalar_one() == db_name
        conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    monkeypatch.setenv("PGOPTIONS", f"-c search_path={schema}")
    database_engine.cache_clear()
    try:
        yield
    finally:
        if database_engine.cache_info().currsize:
            database_engine().dispose()
            database_engine.cache_clear()
        with engine.begin() as conn:
            conn.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        engine.dispose()


# --- 1. Pure Unit Tests (Timeouts, Exponential Backoff, Assisted Portal Catalog) ---


def test_verification_http_profiles_give_generous_timeouts_without_weakening_tls(monkeypatch):
    gem_url = "https://bidplus.gem.gov.in/showbidDocument/9911223"
    global_gem_url = "https://bidplus-global.gem.gov.in/showbidDocument/9911223"
    inst_url = "https://aiimsbilaspur.edu.in/sites/default/files/ventilator-nit.pdf"

    gem_prof = avs.verification_http_profile(gem_url)
    assert gem_prof.socket_timeout == 12.0
    assert gem_prof.response_timeout == 45.0
    assert avs.verification_http_profile(global_gem_url) == gem_prof

    inst_prof = avs.verification_http_profile(inst_url)
    assert inst_prof.socket_timeout == 12.0
    assert inst_prof.response_timeout == 35.0

    captured = []
    monkeypatch.setattr(avs, "check_robots", lambda *a, **kw: None)

    def fake_public_get(url, **kwargs):
        captured.append((url, kwargs))
        return b"%PDF-1.4\n%test\n"

    monkeypatch.setattr(avs, "public_get", fake_public_get)

    body, kind = avs.retrieve_document(gem_url)
    assert kind == "pdf" and body.startswith(b"%PDF-")
    assert captured[-1][0] == gem_url
    assert captured[-1][1]["profile"] == avs.GEM_VERIFICATION_PROFILE

    body2, kind2 = avs.retrieve_document(inst_url)
    assert kind2 == "pdf" and body2.startswith(b"%PDF-")
    assert captured[-1][0] == inst_url
    assert captured[-1][1]["profile"] == avs.VERIFICATION_DOCUMENT_PROFILE


def test_compute_transient_backoff_scales_exponentially_with_bounded_jitter():
    zero_jitter = lambda _a, _b: 0.0
    max_jitter = lambda _a, b: b

    assert auto_verify.compute_transient_backoff(1, error_code="TIMEOUT", jitter_fn=zero_jitter) == 15.0
    assert auto_verify.compute_transient_backoff(2, error_code="TIMEOUT", jitter_fn=zero_jitter) == 30.0
    assert auto_verify.compute_transient_backoff(3, error_code="TIMEOUT", jitter_fn=zero_jitter) == 60.0
    assert auto_verify.compute_transient_backoff(4, error_code="TIMEOUT", jitter_fn=zero_jitter) == 120.0
    assert auto_verify.compute_transient_backoff(5, error_code="TIMEOUT", jitter_fn=zero_jitter) == 240.0
    assert auto_verify.compute_transient_backoff(6, error_code="TIMEOUT", jitter_fn=zero_jitter) == 300.0
    assert auto_verify.compute_transient_backoff(10, error_code="TIMEOUT", jitter_fn=zero_jitter) == 300.0

    # Bounded jitter never exceeds TRANSIENT_BACKOFF_JITTER_MAX_SECONDS
    with_jitter = auto_verify.compute_transient_backoff(2, error_code="TIMEOUT", jitter_fn=max_jitter)
    assert with_jitter == 30.0 + auto_verify.TRANSIENT_BACKOFF_JITTER_MAX_SECONDS

    # RATE_LIMITED starts higher and respects Retry-After as a strict floor
    assert auto_verify.compute_transient_backoff(1, error_code="RATE_LIMITED", jitter_fn=zero_jitter) == 30.0
    assert auto_verify.compute_transient_backoff(
        1, error_code="RATE_LIMITED", retry_after_seconds=180, jitter_fn=zero_jitter
    ) == 180.0


def test_list_assisted_institutional_portals_exposes_all_six_assisted_portals():
    portals = cs.list_assisted_institutional_portals()
    keys = [p["source_key"] for p in portals]
    assert keys == [
        "gmch-sector32",
        "tmc",
        "hbch-punjab",
        "nhm-himachal",
        "himachal-district-hospitals",
        "defence-eproc",
    ]
    for portal in portals:
        assert set(portal.keys()) == {
            "source_key",
            "name",
            "entry_url",
            "portal_home_url",
            "indirect_sources",
            "reason",
        }
        assert portal["entry_url"].startswith("https://")
        assert isinstance(portal["indirect_sources"], list) and len(portal["indirect_sources"]) >= 1
        assert portal["name"] and portal["reason"]


# --- 2. DB-Backed Tests (Enriched Jobs, Non-Overlapping Summary, Contention, Backoff, Retries, Launch) ---


def test_enriched_verification_jobs_and_non_overlapping_summary_vs_recent_classifications(test_schema, client):
    migrate()
    closing_ts = datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)

    with database_engine().begin() as conn:
        _seed_source(conn, "gem", "GeM All Bids", "https://bidplus.gem.gov.in/all-bids")
        _seed_source(conn, "aiims-bilaspur", "AIIMS Bilaspur", "https://aiimsbilaspur.edu.in/")

        # Tender 1: verified_reference overrides official_id, exact deadline set
        t1 = _seed_tender(
            conn,
            "RAW-ID-1",
            source="gem",
            url="https://bidplus.gem.gov.in/showbidDocument/7001",
            deadline=closing_ts,
            deadline_date=closing_ts.date(),
            deadline_verified=True,
        )
        conn.execute(
            text("UPDATE tenders SET verified_reference='GEM/2026/B/7890123', title='Supply of ICU Ventilators' WHERE id=:id"),
            {"id": t1},
        )

        # Tender 2: overlapping conditions (buyer_clarification + human_review conflict + blocked host)
        # MUST be counted ONLY ONCE in summary (under buyer_clarification, zero overlap!).
        t2 = _seed_tender(
            conn,
            "GEM/2026/B/7890124",
            source="gem",
            url="https://bidplus.gem.gov.in/showbidDocument/7002",
            conflict=True,
        )
        j2 = conn.scalar(text("""
            INSERT INTO verification_jobs(tender_id, action, state, error_code, reason, finished_at)
            VALUES (:tid, 'verify', 'partial', 'MATERIAL_AMENDMENT_REVIEW', 'Buyer amended technical terms.', now() - interval '3 hours')
            RETURNING id
        """), {"tid": t2})
        conn.execute(text("""
            INSERT INTO verification_evidence(
                job_id, tender_id, field, value, location, excerpt, source_url, document_hash, parser_version
            )
            VALUES (
                :job, :tid, 'gem_corrigendum_pending', 'Unresolved', 'GeM public corrigendum',
                'Material terms require review.', :url, 'hash-2', 'official-layout-14'
            )
        """), {"job": j2, "tid": t2, "url": auto_verify.gem.LISTING})

        # Tender 3: second buyer_clarification tender
        t3 = _seed_tender(
            conn,
            "GEM/2026/B/7890125",
            source="gem",
            url="https://bidplus.gem.gov.in/showbidDocument/7003",
        )
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id, action, state, error_code, reason, finished_at)
            VALUES (:tid, 'verify', 'partial', 'MATERIAL_AMENDMENT_REVIEW', 'Buyer clarification required.', now() - interval '2 hours')
        """), {"tid": t3})

        # Tender 4: pure human_review tender
        t4 = _seed_tender(
            conn,
            "GEM/2026/B/7890126",
            source="gem",
            url="https://bidplus.gem.gov.in/showbidDocument/7004",
            conflict=True,
        )
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id, action, state, error_code, reason, finished_at)
            VALUES (:tid, 'verify', 'partial', 'FIELD_CONFLICT', 'Conflicting dates.', now() - interval '90 minutes')
        """), {"tid": t4})

        # Tender 5: pure externally_blocked tender on a blocked host (no deadline -> closing_date is None)
        t5 = _seed_tender(
            conn,
            "AIIMS/BLS/2026/42",
            source="aiims-bilaspur",
            url=BID,
            deadline=None,
        )
        conn.execute(text("UPDATE tenders SET title='Multipara Patient Monitors' WHERE id=:id"), {"id": t5})
        conn.execute(text("""
            INSERT INTO scan_hosts(host, block_code) VALUES ('aiimsbilaspur.edu.in', 'CAPTCHA_REQUIRED')
            ON CONFLICT (host) DO UPDATE SET block_code='CAPTCHA_REQUIRED'
        """))
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id, action, state, error_code, reason, finished_at)
            VALUES (:tid, 'verify', 'blocked', 'CAPTCHA_REQUIRED', 'Portal requested CAPTCHA.', now() - interval '30 minutes')
        """), {"tid": t5})

        # Most recent job (highest id) is on t1 as complete -> window limit=2 sees ONLY t1 and t5!
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id, action, state, reason, finished_at)
            VALUES (:tid, 'verify', 'complete', 'All official checks completed.', now())
        """), {"tid": t1})

    resp = client.get("/verification/jobs", params={"limit": 2})
    assert resp.status_code == 200, resp.text
    payload = resp.json()

    assert payload["summary_scope"] == "backlog_tenders"
    assert payload["error_classifications_scope"] == "recent_jobs"

    # Enriched metadata on every returned job
    assert len(payload["jobs"]) == 2
    newest, second = payload["jobs"][0], payload["jobs"][1]
    assert newest["tender_id"] == str(t1)
    assert newest["bid_number"] == "GEM/2026/B/7890123"
    assert newest["tender_title"] == "Supply of ICU Ventilators"
    assert newest["source_key"] == "gem"
    assert newest["source_name"] == "GeM All Bids"
    assert newest["closing_date"] is not None
    assert datetime.fromisoformat(newest["closing_date"]) == closing_ts
    assert newest["official_url"] == "https://bidplus.gem.gov.in/showbidDocument/7001"
    assert newest["error_classification"] == "final_disposition"

    assert second["tender_id"] == str(t5)
    assert second["bid_number"] == "AIIMS/BLS/2026/42"
    assert second["tender_title"] == "Multipara Patient Monitors"
    assert second["source_key"] == "aiims-bilaspur"
    assert second["source_name"] == "AIIMS Bilaspur"
    assert second["closing_date"] is None
    assert second["official_url"] == BID
    assert second["error_classification"] == "waiting_external"

    # Non-overlapping tender-level backlog counts:
    # t2 + t3 -> buyer_clarification=2 (t2 NOT double-counted in human_review!)
    # t4 -> human_review=1
    # t5 -> externally_blocked=1
    summary = payload["summary"]
    assert summary["buyer_clarification"] == 2
    assert summary["human_review"] == 1
    assert summary["externally_blocked"] == 1

    # Recent-jobs error_classifications ONLY counts the 2 jobs in the limit=2 page
    assert payload["error_classifications"] == {
        "final_disposition": 1,
        "waiting_external": 1,
    }
    assert payload["error_classifications"].get("buyer_clarification", 0) == 0


def test_scan_contention_yields_gem_verification_while_non_gem_continues(test_schema):
    migrate()
    now = datetime.now(timezone.utc)

    with database_engine().begin() as conn:
        _seed_source(conn, "gem", "GeM All Bids", "https://bidplus.gem.gov.in/all-bids")
        _seed_source(conn, "aiims-bilaspur", "AIIMS Bilaspur", "https://aiimsbilaspur.edu.in/")

        # Urgent GeM tender (Tier 1) and normal AIIMS Bilaspur tender (Tier 2)
        t_gem = _seed_tender(
            conn,
            "GEM/2026/B/8100001",
            source="gem",
            url="https://bidplus.gem.gov.in/showbidDocument/8100001",
            procurement_status="open",
            deadline=now + timedelta(days=2),
            deadline_date=(now + timedelta(days=2)).date(),
            deadline_verified=True,
        )
        t_bilaspur = _seed_tender(
            conn,
            "AIIMS/BLS/2026/8100002",
            source="aiims-bilaspur",
            url=BID,
            procurement_status="unknown",
        )
        conn.execute(
            text("INSERT INTO verification_jobs(tender_id, action, reason) VALUES (:tid, 'verify', 'Waiting for checks.')"),
            {"tid": t_gem},
        )
        conn.execute(
            text("INSERT INTO verification_jobs(tender_id, action, reason) VALUES (:tid, 'verify', 'Waiting for checks.')"),
            {"tid": t_bilaspur},
        )

        # Active running scan with pending page on bidplus.gem.gov.in
        scan_id = conn.scalar(text("INSERT INTO scans(mode, status) VALUES ('comprehensive', 'running') RETURNING id"))
        conn.execute(
            text("INSERT INTO scan_sources(scan_id, source_key, supported) VALUES (:sid, 'gem', true)"),
            {"sid": scan_id},
        )
        conn.execute(text("INSERT INTO scan_hosts(host) VALUES ('bidplus.gem.gov.in') ON CONFLICT DO NOTHING"))
        conn.execute(text("""
            INSERT INTO scan_pages(scan_id, source_key, page_key, page_number, url, host, status)
            VALUES (:sid, 'gem', 'deep:ventilator:1', 1, 'https://bidplus.gem.gov.in/all-bids', 'bidplus.gem.gov.in', 'pending')
        """), {"sid": scan_id})

        assert auto_verify.active_scan_hosts(conn) == {"bidplus.gem.gov.in"}

    with scans.transaction() as pconn:
        assert scans_worker.has_active_scan_for_host(pconn, "bidplus.gem.gov.in") is True
        assert scans_worker.has_active_scan_for_host(pconn, "aiimsbilaspur.edu.in") is False

    # 1. Even though GeM is Tier 1, claim() yields bidplus.gem.gov.in and picks AIIMS Bilaspur immediately!
    task1 = auto_verify.claim()
    assert task1 is not None and task1["tender"]["id"] == t_bilaspur

    # Finish Bilaspur job
    with database_engine().begin() as conn:
        conn.execute(
            text("UPDATE verification_jobs SET state='complete', lease_token=NULL, lease_until=NULL, finished_at=clock_timestamp() WHERE id=:id"),
            {"id": task1["job"]["id"]},
        )

    # 2. Only GeM job remains while GeM scan is active -> claim() returns None (no spin / no reason stomp!)
    assert auto_verify.claim() is None
    with database_engine().connect() as conn:
        gem_reason = conn.scalar(
            text("SELECT reason FROM verification_jobs WHERE tender_id=:tid"),
            {"tid": t_gem},
        )
        assert gem_reason == "Waiting for checks."

    # 3. Once the GeM scan page completes, claim() immediately claims the GeM verification job!
    with database_engine().begin() as conn:
        conn.execute(text("""
            UPDATE scan_pages SET status='completed', completed_at=clock_timestamp()
            WHERE scan_id=:sid AND source_key='gem'
        """), {"sid": scan_id})
        conn.execute(text("UPDATE scans SET status='completed', finished_at=clock_timestamp() WHERE id=:sid"), {"sid": scan_id})

    task2 = auto_verify.claim()
    assert task2 is not None and task2["tender"]["id"] == t_gem


def test_exponential_host_backoff_persisted_on_consecutive_timeouts(test_schema, monkeypatch):
    migrate()
    monkeypatch.setattr(auto_verify.random, "uniform", lambda _a, _b: 0.0)
    monkeypatch.setattr(
        auto_verify,
        "retrieve_document",
        lambda _url: (_ for _ in ()).throw(FetchError("TIMEOUT", "The source response exceeded the time limit.")),
    )

    with database_engine().begin() as conn:
        t1 = _seed_tender(conn, "GEM/2026/B/8200001", source="gem", url="https://bidplus.gem.gov.in/showbidDocument/8200001")
        t2 = _seed_tender(conn, "GEM/2026/B/8200002", source="gem", url="https://bidplus.gem.gov.in/showbidDocument/8200002")
        t3 = _seed_tender(conn, "GEM/2026/B/8200003", source="gem", url="https://bidplus.gem.gov.in/showbidDocument/8200003")
        for tid in (t1, t2, t3):
            jid = conn.scalar(
                text("INSERT INTO verification_jobs(tender_id, action, initialized) VALUES (:tid, 'verify', true) RETURNING id"),
                {"tid": tid},
            )
            conn.execute(
                text("INSERT INTO verification_steps(job_id, kind, url) VALUES (:jid, 'document', :url)"),
                {"jid": jid, "url": f"https://bidplus.gem.gov.in/showbidDocument/{tid.int % 1000000 + 1}"},
            )

    observed_delays = []
    for _ in range(3):
        with database_engine().begin() as conn:
            conn.exec_driver_sql("UPDATE scan_hosts SET next_allowed=NULL, lease_token=NULL, lease_until=NULL")
        assert auto_verify.run_one_verification() is True
        with database_engine().connect() as conn:
            seconds = conn.scalar(text("""
                SELECT EXTRACT(EPOCH FROM (next_allowed - clock_timestamp()))
                FROM scan_hosts WHERE host='bidplus.gem.gov.in'
            """))
            observed_delays.append(float(seconds))

    # Attempt 1 ~= 15s, Attempt 2 ~= 30s, Attempt 3 ~= 60s
    assert 12.0 <= observed_delays[0] <= 16.5
    assert 27.0 <= observed_delays[1] <= 31.5
    assert 57.0 <= observed_delays[2] <= 61.5


def test_retry_eligible_failures_clears_transient_timeout_blocks_without_duplicates(test_schema, client):
    migrate()
    with database_engine().begin() as conn:
        t_timeout = _seed_tender(conn, "GEM/2026/B/8300001", source="gem", url=GEM)
        t_captcha = _seed_tender(conn, "AIIMS/BLS/2026/8300002", source="aiims-bilaspur", url=BID)

        # GeM failed with TIMEOUT and host currently has a future timeout cooldown AND stale transient block_code
        j1 = conn.scalar(text("""
            INSERT INTO verification_jobs(tender_id, action, state, error_code, finished_at)
            VALUES (:tid, 'verify', 'failed', 'TIMEOUT', now() - interval '5 minutes') RETURNING id
        """), {"tid": t_timeout})
        conn.execute(text("""
            INSERT INTO verification_steps(job_id, kind, url, state, code, finished_at)
            VALUES (:job, 'gem_status', :url, 'failed', 'TIMEOUT', now() - interval '5 minutes')
        """), {"job": j1, "url": auto_verify.gem.LISTING})
        conn.execute(text("""
            INSERT INTO scan_hosts(host, block_code, next_allowed)
            VALUES ('bidplus.gem.gov.in', 'TIMEOUT', clock_timestamp() + interval '120 seconds')
            ON CONFLICT (host) DO UPDATE SET block_code='TIMEOUT', next_allowed=clock_timestamp() + interval '120 seconds'
        """))

        # Bilaspur has a genuine CAPTCHA_REQUIRED policy block — MUST NOT be cleared!
        j2 = conn.scalar(text("""
            INSERT INTO verification_jobs(tender_id, action, state, error_code, finished_at)
            VALUES (:tid, 'verify', 'blocked', 'CAPTCHA_REQUIRED', now() - interval '5 minutes') RETURNING id
        """), {"tid": t_captcha})
        conn.execute(text("""
            INSERT INTO verification_steps(job_id, kind, url, state, code, finished_at)
            VALUES (:job, 'document', :url, 'blocked', 'CAPTCHA_REQUIRED', now() - interval '5 minutes')
        """), {"job": j2, "url": BID})
        conn.execute(text("""
            INSERT INTO scan_hosts(host, block_code, next_allowed)
            VALUES ('aiimsbilaspur.edu.in', 'CAPTCHA_REQUIRED', clock_timestamp() + interval '120 seconds')
            ON CONFLICT (host) DO UPDATE SET block_code='CAPTCHA_REQUIRED', next_allowed=clock_timestamp() + interval '120 seconds'
        """))

    # 1. Operator clicks Retry Eligible Failures
    r1 = client.post("/verification/jobs", json={"action": "retry_eligible_failures"})
    assert r1.status_code == 200, r1.text
    assert r1.json() == {"eligible": 1, "queued": 1}

    with database_engine().connect() as conn:
        gem_host = conn.execute(
            text("SELECT block_code, next_allowed FROM scan_hosts WHERE host='bidplus.gem.gov.in'")
        ).one()
        assert gem_host == (None, None)
        bls_host = conn.scalar(
            text("SELECT block_code FROM scan_hosts WHERE host='aiimsbilaspur.edu.in'")
        )
        assert bls_host == "CAPTCHA_REQUIRED"

    # 2. Repeated retries while queued NEVER enqueue duplicates
    r2 = client.post("/verification/jobs", json={"action": "retry_eligible_failures"})
    assert r2.status_code == 200 and r2.json() == {"eligible": 0, "queued": 0}
    r3 = client.post("/verification/jobs", json={"action": "retry_failures"})
    assert r3.status_code == 200 and r3.json() == {"eligible": 0, "queued": 0}

    # 3. Claim into running state -> retry still NEVER creates duplicate live jobs
    task = auto_verify.claim()
    assert task and task["tender"]["id"] == t_timeout
    r4 = client.post("/verification/jobs", json={"action": "retry_eligible_failures"})
    assert r4.status_code == 200 and r4.json() == {"eligible": 0, "queued": 0}

    with database_engine().connect() as conn:
        live_count = conn.scalar(
            text("SELECT count(*) FROM verification_jobs WHERE tender_id=:tid AND state IN ('queued','running')"),
            {"tid": t_timeout},
        )
        assert live_count == 1


def test_on_demand_assisted_portal_launch_and_assistance_catalog(test_schema, client, monkeypatch):
    migrate()
    driver = FakeBrowserDriver(CAPTCHA_FORM_HTML)
    test_mgr = cs.CaptchaSessionManager(
        poll_interval_seconds=5.0,
        driver_factory=lambda: driver,
        availability_check=lambda: (True, None),
        state_persister=cs._default_persist_session_state,
        resolution_persister=lambda _t, f: PersistedPage(1, len(f.data), []),
    )
    monkeypatch.setattr(cs, "SESSION_MANAGER", test_mgr)

    try:
        # 1. GET /assistance returns all 6 assisted_portals even when scans table is empty
        initial = client.get("/assistance")
        assert initial.status_code == 200, initial.text
        data = initial.json()
        assert data["tasks"] == []
        assert len(data["assisted_portals"]) == 6
        assert {p["source_key"] for p in data["assisted_portals"]} == {
            "gmch-sector32",
            "tmc",
            "hbch-punjab",
            "nhm-himachal",
            "himachal-district-hospitals",
            "defence-eproc",
        }

        # 2. Unknown source returns 404; non-JSON returns 415
        assert client.post("/assistance/sources/not-a-waf-portal/launch", json={}).status_code == 404
        assert client.post(
            "/assistance/sources/gmch-sector32/launch",
            content="{}",
            headers={"Content-Type": "text/plain"},
        ).status_code == 415

        # 3. First launch creates task on empty DB, launches headed Chromium to clean entry_url
        launched = client.post("/assistance/sources/gmch-sector32/launch", json={})
        assert launched.status_code == 200, launched.text
        task = launched.json()
        assert task["source_key"] == "gmch-sector32"
        assert task["source_name"] == "GMCH Sector 32, Chandigarh"
        assert task["entry_url"] == "https://gmch.gov.in/"
        assert task["session_state"] == "awaiting_captcha"
        assert task["target_context"]["target_kind"] == "institutional_waf_handoff"
        assert ("goto", "https://gmch.gov.in/") in driver.events

        # 4. Second launch reuses the exact same open task without creating a duplicate row
        relaunched = client.post("/assistance/sources/gmch-sector32/launch", json={})
        assert relaunched.status_code == 200, relaunched.text
        assert relaunched.json()["id"] == task["id"]
        assert relaunched.json()["session_state"] == "awaiting_captcha"

        with database_engine().connect() as conn:
            count = conn.scalar(
                text("SELECT count(*) FROM scan_assistance WHERE source_key='gmch-sector32'")
            )
            assert count == 1

        # 5. POST /assistance/{task_id}/actions also returns assisted_portals
        deferred = client.post(f"/assistance/{task['id']}/actions", json={"action": "defer"})
        assert deferred.status_code == 200, deferred.text
        assert len(deferred.json()["assisted_portals"]) == 6
    finally:
        test_mgr.shutdown_all()
