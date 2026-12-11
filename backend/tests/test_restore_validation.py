"""Phase 9 operations, runtime identity, storage safeguards, scheduling, and restore validation tests."""

from collections import namedtuple
from hashlib import sha256
import os
from pathlib import Path

from fastapi.testclient import TestClient
import psycopg
import pytest
from sqlalchemy import text

from critical_app import main, operations, recover, reset_data, scan_schedule
from critical_app.database import database_engine
from critical_app.document_extract import PARSER_VERSION
from tests.test_foundation import client, migrate, test_schema


DiskUsage = namedtuple("DiskUsage", ["total", "used", "free"])


def test_health_exposes_runtime_identity_without_credentials(test_schema, client):
    migrate()
    response = client.get("/health")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] in ("ready", "degraded")
    identity = payload["runtime_identity"]
    expected_keys = {
        "canonical_project_path",
        "git_revision",
        "backend_version",
        "alembic_revision",
        "parser_version",
        "worker_identity",
        "database_identity",
    }
    assert set(identity.keys()) == expected_keys
    assert Path(identity["canonical_project_path"]).is_dir()
    assert identity["backend_version"] == main.app.version
    assert identity["parser_version"] == PARSER_VERSION
    assert identity["alembic_revision"] not in ("", "unavailable", "none")
    assert "postgresql" in identity["database_identity"].lower()
    # Ensure no credentials or connection URI secrets are exposed.
    serialized = str(identity).lower()
    assert "password" not in serialized
    assert "://" not in serialized


def test_health_reports_stale_worker_and_expired_lease_recovery(test_schema, client):
    migrate()
    with database_engine().begin() as conn:
        conn.exec_driver_sql("""
            DELETE FROM scan_workers;
            INSERT INTO scan_workers(id, seen_at) VALUES ('00000000-0000-0000-0000-000000000001', now() - interval '5 minutes');
            INSERT INTO sources(key, name, url) VALUES ('lease-fixture', 'Lease Fixture', 'https://example.invalid/lease');
            INSERT INTO scan_hosts(host) VALUES ('example.invalid') ON CONFLICT DO NOTHING;
            INSERT INTO scans(mode, status) VALUES ('quick', 'running');
            INSERT INTO scan_sources(scan_id, source_key, supported)
            SELECT id, 'lease-fixture', true FROM scans LIMIT 1;
            INSERT INTO scan_pages(scan_id, source_key, page_key, page_number, url, host, status, worker_id, lease_token, lease_until)
            SELECT id, 'lease-fixture', 'p1', 1, 'https://example.invalid/lease/1', 'example.invalid', 'running',
                   '00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000002', now() - interval '2 minutes'
            FROM scans LIMIT 1;
        """)
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    checks = {c["name"]: c for c in payload["checks"]}
    assert checks["Background workers"]["status"] == "warning"
    assert "0 scan worker(s)" in checks["Background workers"]["detail"]
    assert checks["Interrupted scan recovery"]["status"] == "warning"
    assert "1 expired lease(s)" in checks["Interrupted scan recovery"]["detail"]
    assert payload["runtime_identity"]["worker_identity"] == "0 active"


def test_storage_safeguards_protected_retention_pinning_and_dedup(test_schema, client, tmp_path, monkeypatch):
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    contents = b"Protected canonical tender notice PDF bytes for Phase 9 verification."
    digest = sha256(contents).hexdigest()
    original = tmp_path / "documents" / digest[:2] / digest
    original.parent.mkdir(parents=True)
    original.write_bytes(contents)

    cache_copy = tmp_path / "document-cache" / f"{digest}.cache"
    cache_copy.parent.mkdir(parents=True)
    cache_copy.write_bytes(contents)
    # Age the cache copy past disposable_days so cleanup considers it eligible.
    old_ts = os.path.getmtime(cache_copy) - 30 * 86400
    os.utime(cache_copy, (old_ts, old_ts))

    with database_engine().begin() as conn:
        conn.execute(text("""
            INSERT INTO document_files(digest, kind, bytes, pinned, findings)
            VALUES (:digest, 'pdf', :size, true, '{}')
        """), {"digest": digest, "size": len(contents)})
        # Set an artificially tiny original budget to verify protected originals are NEVER deleted.
        conn.execute(text("UPDATE storage_settings SET original_budget_bytes = 1, disposable_days = 1"))

    # 1. While pinned, both protected original AND cache copy remain untouched.
    result_pinned = operations.clean_disposable()
    assert original.is_file() and original.read_bytes() == contents
    assert cache_copy.is_file()
    assert result_pinned["files_removed"] == 0

    # 2. Unpin via API -> cache copy is safely deduplicated/reclaimed, protected original STILL retained.
    unpin = client.put(f"/storage/documents/{digest}/pin", json={"pinned": False})
    assert unpin.status_code == 200 and unpin.json() == {"digest": digest, "pinned": False}
    result_unpinned = operations.clean_disposable()
    assert original.is_file() and original.read_bytes() == contents
    assert not cache_copy.exists()
    assert result_unpinned["files_removed"] == 1


def test_low_disk_guard_and_missing_original_detection_fail_closed(test_schema, tmp_path, monkeypatch):
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))

    # 1. Low-disk guard must block backup with HTTP 507.
    monkeypatch.setattr(operations, "disk_usage", lambda _path: DiskUsage(total=500 * 1024**3, used=495 * 1024**3, free=5 * 1024**3))
    with pytest.raises(operations.HTTPException) as low_disk_err:
        operations.create_backup("database")
    assert low_disk_err.value.status_code == 507

    # 2. Missing protected original must stop complete backup with HTTP 409.
    monkeypatch.setattr(operations, "disk_usage", lambda _path: DiskUsage(total=500 * 1024**3, used=100 * 1024**3, free=400 * 1024**3))
    missing_digest = "a" * 64
    with database_engine().begin() as conn:
        conn.execute(text("""
            INSERT INTO document_files(digest, kind, bytes, findings)
            VALUES (:digest, 'pdf', 128, '{}')
        """), {"digest": missing_digest})
    with pytest.raises(operations.HTTPException) as missing_err:
        operations.create_backup("complete")
    assert missing_err.value.status_code == 409
    assert "missing or damaged" in missing_err.value.detail.lower()


def test_safe_reset_confirmation_guard_blocks_invalid_phrases(tmp_path, monkeypatch):
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    for bad in ("", "reset", "RESET", "reset collected tender data", "YES"):
        with pytest.raises(ValueError, match="Confirmation"):
            reset_data.prepare(bad, True)
    assert not (tmp_path / reset_data.PENDING).exists()


def test_schedule_api_defaults_off_and_isolated_updates(test_schema, client):
    migrate()
    initial = client.get("/scans/schedule")
    assert initial.status_code == 200
    data = initial.json()
    assert data["frequency"] == "off"
    assert data["next_due_at"] is None
    assert data["timezone"] == "Asia/Kolkata"

    # Reject non-JSON schedule mutations
    bad_ct = client.put(
        "/scans/schedule",
        content='{"frequency":"off","mode":"quick","local_time":"08:30","weekday":1}',
        headers={"Content-Type": "text/plain"},
    )
    assert bad_ct.status_code in (415, 422)

    # Updating to 'off' always succeeds cleanly even with no eligible sources
    off_resp = client.put("/scans/schedule", json={
        "frequency": "off", "mode": "quick", "local_time": "08:30", "weekday": 1
    })
    assert off_resp.status_code == 200
    assert off_resp.json()["frequency"] == "off"
    assert off_resp.json()["local_time"] == "08:30"
    assert scan_schedule.enqueue_due_scan() is None
