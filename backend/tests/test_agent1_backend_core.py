"""Integration and unit tests for Agent 1 backend core, seeding, HITES archive, rate contracts, schedule, ports, and paginated APIs."""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
from pathlib import Path
import sys

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import text

from critical_app import main, overview, rate_contracts, scans
from critical_app.adapters import ADAPTERS, hmscl_catalogue, regional_institutions
from critical_app.adapters.types import FetchError, PageSpec
from critical_app.database import database_engine
from critical_app.scan_schedule import enqueue_due_scan
from tests.test_foundation import client, migrate, test_schema  # noqa: F401


REPO_ROOT = Path(__file__).resolve().parents[2]


# ------------------------------------------------------------------------------
# 1. Source catalog completeness, idempotence, and yspgmc.org cleanup
# ------------------------------------------------------------------------------

def test_source_catalog_covers_all_adapters_and_removes_hijacked_domain():
    scripts_dir = str(REPO_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import source_catalog

    keys = [row[0] for row in source_catalog.SOURCES]
    assert len(keys) == len(set(keys)) == 67
    assert set(ADAPTERS) <= set(keys)
    for key in (
        "hites", "aims-mohali", "aimss", "rpgmc-tanda", "aiims-jammu",
        "pilbs-mohali", "aiims-central", "aiims-nci-jhajjar", "aiims-bathinda",
        "pgimer-satellites", "haryana-health", "haryana-medical-education",
        "gmc-baramulla", "bps-gmc", "gmc-amritsar", "pgimer-chandigarh",
        "esic", "esic-punjab-chandigarh", "esic-haryana", "esic-baddi",
        "esic-rudrapur", "phsc", "mamc-agroha",
        "uttarakhand-medical-education", "gmc-almora", "gmc-srinagar-garhwal",
        "becil", "hscc", "csir-csio", "iiser-mohali", "gmc-handwara", "gmc-rudrapur",
    ):
        assert key in keys
        assert key not in source_catalog.MANUAL_SOURCES
    assert len(source_catalog.MANUAL_SOURCES) == 0
    assert len(source_catalog.SHARED_PORTAL_SOURCES) == 10
    assert len(source_catalog.INTERACTIVE_HANDOFF_SOURCES) == 2
    assert "defence-eproc" in source_catalog.INTERACTIVE_HANDOFF_SOURCES

    catalog_text = (REPO_ROOT / "scripts" / "source_catalog.py").read_text(encoding="utf-8")
    assert "yspgmc.org" not in catalog_text.lower()
    assert "osakasushi" not in catalog_text.lower()

    audit_path = REPO_ROOT / "backend" / "critical_app" / "phase9_source_audit.json"
    audit_text = audit_path.read_text(encoding="utf-8")
    assert "yspgmc.org" not in audit_text.lower()
    assert "osakasushi" not in audit_text.lower()
    assert "ready for ADAPTERS wiring" not in audit_text
    audit_data = json.loads(audit_text)
    assert audit_data["gmc-nahan"]["classification"] == "shared_publication"


def test_source_catalog_seeding_is_idempotent_and_preserves_runtime_status(test_schema):
    scripts_dir = str(REPO_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import source_catalog

    migrate()
    with scans.transaction() as conn:
        source_catalog.seed(conn)
        rows = dict(conn.execute("SELECT key, status FROM sources").fetchall())
        assert len(rows) == 67
        assert sum(status == "manual_only" for status in rows.values()) == 0
        assert sum(status == "covered_via_shared_portal" for status in rows.values()) == 10
        assert sum(status == "interactive_handoff" for status in rows.values()) == 2
        assert sum(status == "unscanned" for status in rows.values()) == 55
        for key in ("hites", "aims-mohali", "aimss", "rpgmc-tanda", "aiims-jammu"):
            assert rows[key] == "unscanned"

        # Simulate runtime observation on hites and user disable on icmr, plus legacy manual_only on rpgmc-tanda
        conn.execute("UPDATE sources SET status='partial', detail='Observed live runtime detail' WHERE key='hites'")
        conn.execute("UPDATE sources SET status='disabled', detail='Disabled by user' WHERE key='icmr'")
        conn.execute("UPDATE sources SET status='manual_only', detail='Old timeout' WHERE key='rpgmc-tanda'")

        # Re-seed: preserves runtime 'partial' and 'disabled', upgrades stale 'manual_only' on rpgmc-tanda
        source_catalog.seed(conn)
        hites_row = conn.execute("SELECT status, detail FROM sources WHERE key='hites'").fetchone()
        icmr_row = conn.execute("SELECT status, detail FROM sources WHERE key='icmr'").fetchone()
        tanda_row = conn.execute("SELECT status, detail FROM sources WHERE key='rpgmc-tanda'").fetchone()
        assert hites_row == ("partial", "Observed live runtime detail")
        assert icmr_row == ("disabled", "Disabled by user")
        assert tanda_row[0] == "unscanned"


# ------------------------------------------------------------------------------
# 2. HITESAdapter.plan_archive() wired into scans.mode_plans()
# ------------------------------------------------------------------------------

def test_hites_archive_wired_into_deep_and_comprehensive_mode_plans(test_schema):
    migrate()
    with scans.transaction() as conn:
        conn.execute(
            "INSERT INTO sources(key, name, region, url, status, detail) "
            "VALUES ('hites', 'HITES', NULL, 'https://hllhites.com/tenders/', 'unscanned', '')"
        )
        quick = scans.mode_plans(conn, "quick")
        deep = scans.mode_plans(conn, "deep")
        comp = scans.mode_plans(conn, "comprehensive")

    archive_keys = {p.key for p in regional_institutions.HITES_ARCHIVE_PAGES}
    assert [p.key for p in quick["hites"]] == ["current-tenders"]
    assert "current-tenders" in {p.key for p in deep["hites"]}
    assert archive_keys <= {p.key for p in deep["hites"]}
    assert "current-tenders" in {p.key for p in comp["hites"]}
    assert archive_keys <= {p.key for p in comp["hites"]}


# ------------------------------------------------------------------------------
# 3. Dynamic port & CORS configuration
# ------------------------------------------------------------------------------

def test_dynamic_ports_and_local_mutation_guard(monkeypatch, client):
    monkeypatch.setenv("CRITICALCARE_WEB_PORT", "3456")
    monkeypatch.setenv("CRITICALCARE_API_PORT", "8999")
    assert main.configured_ports() == (3456, 8999)
    assert main.configured_cors_origins() == ["http://localhost:3456", "http://127.0.0.1:3456"]
    assert main.configured_local_origins() == {
        "http://127.0.0.1:3456",
        "http://localhost:3456",
        "http://127.0.0.1:8999",
        "http://localhost:8999",
    }

    # Foreign origin and old default port origin rejected when overridden
    blocked = client.post(
        "/rate-contracts/refresh",
        json={},
        headers={"Origin": "http://127.0.0.1:3010"},
    )
    assert blocked.status_code == 403

    # Configured web port origin passes guard (hits handler, fails only if DB/fetch fails, never 403)
    monkeypatch.setattr(
        hmscl_catalogue,
        "fetch_hmscl_catalogue",
        lambda: (_ for _ in ()).throw(FetchError("NETWORK_ERROR", "simulated")),
    )
    allowed = client.post(
        "/rate-contracts/refresh",
        json={},
        headers={"Origin": "http://127.0.0.1:3456"},
    )
    assert allowed.status_code == 200
    assert allowed.json()["status"] == "failed"


# ------------------------------------------------------------------------------
# 4. Paginated GET /tenders and lightweight GET /overview/summary
# ------------------------------------------------------------------------------

def _seed_sample_tenders():
    with database_engine().begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO sources(key, name, region, url, status, detail) VALUES
                ('gem', 'GeM All Bids', NULL, 'https://bidplus.gem.gov.in/all-bids', 'partial', ''),
                ('hites', 'HLL Infra Tech Services Limited (HITES)', NULL, 'https://hllhites.com/tenders/', 'partial', '');
            INSERT INTO tenders(identity_namespace, official_id, title, source_key, url,
                                published, deadline, deadline_date,
                                review_state, procurement_status, deadline_verified, verification_at, buyer)
            VALUES
                ('gem', 'GEM/2026/B/1000001', 'ICU Ventilator Alpha', 'gem', 'https://bidplus.gem.gov.in/showbidDocument/1',
                 now() - interval '5 days', now() + interval '2 days', (now() + interval '2 days')::date,
                 'confirmed', 'open', true, now(), 'AIIMS Bathinda'),
                ('gem', 'GEM/2026/B/1000002', 'Biphasic Defibrillator Beta', 'gem', 'https://bidplus.gem.gov.in/showbidDocument/2',
                 now() - interval '2 days', now() + interval '10 days', (now() + interval '10 days')::date,
                 'confirmed', 'open', true, now(), 'PGIMER Chandigarh'),
                ('hites', 'HITES/2026/0003', 'Syringe Infusion Pump Gamma', 'hites', 'https://api.hllhites.com/data/HITES/gamma.pdf',
                 now() - interval '1 day', now() + interval '6 days', (now() + interval '6 days')::date,
                 'review', 'open', false, now(), 'HITES Haryana'),
                ('gem', 'GEM/2026/B/1000004', 'Excluded Office Chair Delta', 'gem', 'https://bidplus.gem.gov.in/showbidDocument/4',
                 now() - interval '8 days', now() + interval '4 days', (now() + interval '4 days')::date,
                 'excluded', 'open', false, now(), 'General Office');

            INSERT INTO tender_items(tender_id, item_key, description, category_key, classification, evidence, evidence_url)
            SELECT id, 'item-1', title,
                   CASE official_id
                       WHEN 'GEM/2026/B/1000001' THEN 'VENTILATORS'
                       WHEN 'GEM/2026/B/1000002' THEN 'DEFIBRILLATORS'
                       ELSE 'INFUSION_PUMPS'
                   END,
                   CASE WHEN review_state = 'confirmed' THEN 'confirmed' ELSE 'review' END,
                   'Test BOQ evidence', url
            FROM tenders WHERE review_state <> 'excluded';

            INSERT INTO tender_regions(tender_id, region_key, evidence, evidence_url)
            SELECT id,
                   CASE official_id
                       WHEN 'GEM/2026/B/1000001' THEN 'punjab'
                       WHEN 'GEM/2026/B/1000002' THEN 'chandigarh'
                       ELSE 'haryana'
                   END,
                   'Verified consignee', url
            FROM tenders WHERE review_state <> 'excluded';
        """)


def test_paginated_tenders_and_overview_summary(test_schema, client, monkeypatch):
    migrate()
    _seed_sample_tenders()

    # /overview/summary matches /overview KPIs without unbounded tenders array
    full = client.get("/overview").json()
    summary = client.get("/overview/summary").json()
    assert len(full["tenders"]) == 4
    assert summary["tenders"] == []
    assert summary["tenders_omitted"] is True
    assert summary["total_tenders"] == 4
    assert summary["counts"] == full["counts"]
    assert summary["buckets"] == full["buckets"]
    assert summary["disposition_counts"] == full["disposition_counts"]
    assert summary["confirmed_equipment"] == full["confirmed_equipment"]
    assert summary["target_region_confirmed"] == full["target_region_confirmed"]
    assert summary["sources"] == full["sources"]

    # Track enrichment calls to verify off-page tenders are NOT enriched on SQL-paged queries
    enriched_batches = []
    real_register = overview.read_tender_register

    def spy_register(conn, *, tender_ids=None):
        enriched_batches.append(list(tender_ids) if tender_ids is not None else None)
        return real_register(conn, tender_ids=tender_ids)

    monkeypatch.setattr(overview, "read_tender_register", spy_register)

    # Page 1, page_size=2, sort=title asc
    res = client.get("/tenders", params={"page": 1, "page_size": 2, "sort": "title", "order": "asc"})
    assert res.status_code == 200, res.text
    page1 = res.json()
    assert page1["total"] == 4
    assert page1["page"] == 1
    assert page1["page_size"] == 2
    assert page1["pages"] == 2
    assert [t["title"] for t in page1["items"]] == ["Biphasic Defibrillator Beta", "Excluded Office Chair Delta"]
    assert len(enriched_batches[-1]) == 2  # Only the 2 on-page tenders were enriched!

    # Page 2
    page2 = client.get("/tenders", params={"page": 2, "page_size": 2, "sort": "title", "order": "asc"}).json()
    assert [t["title"] for t in page2["items"]] == ["ICU Ventilator Alpha", "Syringe Infusion Pump Gamma"]

    # Filter by status=verified_active (fast SQL path)
    active_res = client.get("/tenders", params={"status": "verified_active", "sort": "closing_at", "order": "asc"}).json()
    assert active_res["total"] == 2
    assert [t["id"] for t in active_res["items"]] == ["GEM/2026/B/1000001", "GEM/2026/B/1000002"]

    # Filter by status=excluded
    excl_res = client.get("/tenders", params={"status": "excluded"}).json()
    assert excl_res["total"] == 1
    assert excl_res["items"][0]["id"] == "GEM/2026/B/1000004"

    # Filter by status=review (Python disposition/status path)
    rev_res = client.get("/tenders", params={"status": "review"}).json()
    assert rev_res["total"] == 1
    assert rev_res["items"][0]["id"] == "HITES/2026/0003"

    # Filter by source (key and name) and region (key and label)
    assert client.get("/tenders", params={"source": "hites"}).json()["total"] == 1
    assert client.get("/tenders", params={"source": "GeM All Bids"}).json()["total"] == 3
    assert client.get("/tenders", params={"region": "punjab"}).json()["total"] == 1
    assert client.get("/tenders", params={"region": "Chandigarh"}).json()["total"] == 1

    # Rich search via q=
    q_res = client.get("/tenders", params={"q": "Bathinda"}).json()
    assert q_res["total"] == 1
    assert q_res["items"][0]["id"] == "GEM/2026/B/1000001"

    # Sort by published_at desc and source desc
    pub_desc = client.get("/tenders", params={"sort": "published_at", "order": "desc"}).json()
    assert pub_desc["items"][0]["id"] == "HITES/2026/0003"
    src_desc = client.get("/tenders", params={"sort": "source", "order": "desc"}).json()
    assert src_desc["items"][0]["source"] == "HLL Infra Tech Services Limited (HITES)"

    # Validation checks
    assert client.get("/tenders", params={"page_size": 201}).status_code == 422
    assert client.get("/tenders", params={"status": "not_a_real_status"}).status_code == 422

    # Route precedence: /tenders/search still works
    search_res = client.get("/tenders/search", params={"q": "Ventilator"})
    assert search_res.status_code == 200
    assert len(search_res.json()["ids"]) == 1


# ------------------------------------------------------------------------------
# 5. Rate contracts API (GET /rate-contracts + POST /rate-contracts/refresh)
# ------------------------------------------------------------------------------

def test_rate_contracts_refresh_filter_and_failure_preservation(test_schema, client, monkeypatch):
    migrate()

    # Empty initially
    empty = client.get("/rate-contracts")
    assert empty.status_code == 200
    assert empty.json() == {
        "items": [],
        "total": 0,
        "page": 1,
        "page_size": 50,
        "pages": 0,
        "last_refreshed_at": None,
    }

    # Content-Type enforcement
    assert client.post("/rate-contracts/refresh", content="{}", headers={"Content-Type": "text/plain"}).status_code == 415

    # Mock HMSCL catalogue fetch with 3 entries: active, expired, unknown validity
    entries = (
        hmscl_catalogue.RateContractEntry(
            sr_no=1,
            equipment_name="ICU Ventilator Adult/Pediatric",
            rc_number="3/3-RC-HMSCL-472-H/Tend./2025-26/10699-10700",
            rate_inr_excl_gst="745000",
            rate_inr_numeric=745000.0,
            vendor="Mindray Medical India Pvt Ltd",
            valid_from="2025-04-01",
            valid_till="2099-03-31",
            valid_from_text="01 Apr 2025",
            valid_till_text="31 Mar 2099",
            tracked_categories=("VENTILATORS",),
            entry_key="rc-entry-1",
        ),
        hmscl_catalogue.RateContractEntry(
            sr_no=2,
            equipment_name="Biphasic Defibrillator",
            rc_number="3/3-RC-HMSCL-301-H/Tend./2023-24/4100",
            rate_inr_excl_gst="185000",
            rate_inr_numeric=185000.0,
            vendor="BPL Medical Technologies",
            valid_from="2023-04-01",
            valid_till="2024-03-31",
            valid_from_text="01 Apr 2023",
            valid_till_text="31 Mar 2024",
            tracked_categories=("DEFIBRILLATORS",),
            entry_key="rc-entry-2",
        ),
        hmscl_catalogue.RateContractEntry(
            sr_no=3,
            equipment_name="Syringe Infusion Pump",
            rc_number="3/3-RC-HMSCL-510-H/Tend./2025-26/11200",
            rate_inr_excl_gst="42000",
            rate_inr_numeric=42000.0,
            vendor="BPL Medical Technologies",
            valid_from="2025-05-01",
            valid_till=None,
            valid_from_text="01 May 2025",
            valid_till_text="",
            tracked_categories=("INFUSION_PUMPS",),
            entry_key="rc-entry-3",
        ),
    )
    snapshot = hmscl_catalogue.HMSCLCatalogueSnapshot(
        entries=entries,
        reported_total=3,
        pages_fetched=1,
        total_pages=1,
        total_bytes=4096,
        content_hash="abc123",
    )
    monkeypatch.setattr(hmscl_catalogue, "fetch_hmscl_catalogue", lambda: snapshot)

    refreshed = client.post("/rate-contracts/refresh", json={})
    assert refreshed.status_code == 200, refreshed.text
    body = refreshed.json()
    assert body["status"] == "completed"
    assert body["fetched"] == 3
    assert body["last_refreshed_at"] is not None

    # List all
    all_rc = client.get("/rate-contracts").json()
    assert all_rc["total"] == 3
    assert all_rc["pages"] == 1
    assert all_rc["last_refreshed_at"] is not None
    by_id = {item["id"]: item for item in all_rc["items"]}
    assert by_id["rc-entry-1"]["validity_status"] == "active"
    assert by_id["rc-entry-1"]["tender_reference"] == "3/3-HMSCL-472-H/Tend./2025-26"
    assert by_id["rc-entry-1"]["currency"] == "INR"
    assert by_id["rc-entry-1"]["procurement_type"] == "rate_contract"
    assert by_id["rc-entry-2"]["validity_status"] == "expired"
    assert by_id["rc-entry-3"]["validity_status"] == "unknown"

    # Filters: validity, vendor, q, pagination
    assert client.get("/rate-contracts", params={"validity": "active"}).json()["total"] == 1
    assert client.get("/rate-contracts", params={"validity": "expired"}).json()["total"] == 1
    assert client.get("/rate-contracts", params={"vendor": "BPL"}).json()["total"] == 2
    assert client.get("/rate-contracts", params={"q": "Ventilator"}).json()["total"] == 1
    paged = client.get("/rate-contracts", params={"page": 2, "page_size": 2}).json()
    assert paged["total"] == 3 and paged["pages"] == 2 and len(paged["items"]) == 1

    # Failed refresh preserves existing DB rows
    monkeypatch.setattr(
        hmscl_catalogue,
        "fetch_hmscl_catalogue",
        lambda: (_ for _ in ()).throw(FetchError("TIMEOUT", "HMSCL timed out")),
    )
    failed = client.post("/rate-contracts/refresh", json={}).json()
    assert failed["status"] == "failed"
    assert failed["fetched"] == 0
    assert "TIMEOUT" in failed["message"]
    assert failed["last_refreshed_at"] is not None
    assert client.get("/rate-contracts").json()["total"] == 3


# ------------------------------------------------------------------------------
# 6. Comprehensive + regional scan scheduling and migration 0039 round-trip
# ------------------------------------------------------------------------------

def test_schedule_comprehensive_with_and_without_regions(test_schema, client):
    migrate()
    with scans.transaction() as conn:
        conn.execute("""
            INSERT INTO sources(key, name, region, url, status, detail) VALUES
                ('gem', 'GeM All Bids', NULL, 'https://bidplus.gem.gov.in/all-bids', 'unscanned', ''),
                ('nhm-punjab', 'NHM Punjab', 'punjab', 'https://nhm.punjab.gov.in/nhmwebsite/tender.php', 'unscanned', ''),
                ('aiims-bilaspur', 'AIIMS Bilaspur', 'himachal-pradesh', 'https://aiimsbilaspur.edu.in/index.php/procurement/tender/gem', 'unscanned', '')
        """)

    # Validation: regions rejected on quick/deep and empty list rejected
    base = {"frequency": "daily", "local_time": "06:30", "weekday": 1}
    assert client.put("/scans/schedule", json={**base, "mode": "quick", "regions": ["punjab"]}).status_code == 422
    assert client.put("/scans/schedule", json={**base, "mode": "deep", "regions": ["punjab"]}).status_code == 422
    assert client.put("/scans/schedule", json={**base, "mode": "comprehensive", "regions": []}).status_code == 422

    # Schedule comprehensive with regions=['punjab']
    put_res = client.put("/scans/schedule", json={**base, "mode": "comprehensive", "regions": ["punjab", "punjab"]})
    assert put_res.status_code == 200, put_res.text
    sched = put_res.json()
    assert sched["mode"] == "comprehensive"
    assert sched["regions"] == ["punjab"]  # deduplicated
    assert client.get("/scans/schedule").json()["regions"] == ["punjab"]

    # Force due and enqueue -> must use regional_scan_plan (includes nhm-punjab & Punjab GeM, excludes aiims-bilaspur)
    with scans.transaction() as conn:
        conn.execute("UPDATE local_scan_schedule SET next_due_at = now() - interval '1 hour'")
    scan_id = enqueue_due_scan()
    assert scan_id is not None

    with scans.transaction() as conn:
        snapshot = scans.read_scan(conn, scan_id)["scan"]
    assert snapshot["mode"] == "comprehensive"
    planned_sources = {s["key"] for s in snapshot["sources"] if s["pages_total"] > 0}
    assert "nhm-punjab" in planned_sources
    assert "gem" in planned_sources
    assert "aiims-bilaspur" not in planned_sources
    assert any("for regions (punjab)" in e["detail"] for e in snapshot["events"] if e["kind"] == "scheduled_scan")

    # Cancel active scan and test comprehensive with regions=None (all regions)
    client.post(f"/scans/{scan_id}/actions", json={"action": "cancel"}).raise_for_status()
    put_all = client.put("/scans/schedule", json={**base, "mode": "comprehensive", "regions": None})
    assert put_all.status_code == 200
    assert put_all.json()["regions"] is None
    with scans.transaction() as conn:
        conn.execute("UPDATE local_scan_schedule SET next_due_at = now() - interval '1 hour'")
    scan_id_all = enqueue_due_scan()
    assert scan_id_all is not None
    with scans.transaction() as conn:
        snapshot_all = scans.read_scan(conn, scan_id_all)["scan"]
    planned_all = {s["key"] for s in snapshot_all["sources"] if s["pages_total"] > 0}
    assert {"gem", "nhm-punjab", "aiims-bilaspur"} <= planned_all


def test_migration_0039_upgrade_downgrade_roundtrip(test_schema):
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0039_rate_contracts_schedule")
    with database_engine().begin() as conn:
        assert conn.scalar(text("SELECT to_regclass('hmscl_rate_contracts') IS NOT NULL")) is True
        conn.execute(text("UPDATE local_scan_schedule SET mode='comprehensive', regions=ARRAY['punjab'] WHERE id"))
    command.downgrade(cfg, "0038_phase12_new_sources")
    with database_engine().begin() as conn:
        assert conn.scalar(text("SELECT to_regclass('hmscl_rate_contracts') IS NOT NULL")) is False
        assert conn.scalar(text("SELECT mode FROM local_scan_schedule WHERE id")) == "deep"
    command.upgrade(cfg, "head")
    with database_engine().begin() as conn:
        assert conn.scalar(text("SELECT to_regclass('hmscl_rate_contracts') IS NOT NULL")) is True
