"""Release Audit Wave 1 regression tests for backend contracts, deduplicated routes, readiness, .ics/CSV hardening, and security invariants."""

from __future__ import annotations

from collections import Counter
import csv
from datetime import datetime, timedelta, timezone
import hashlib
from io import BytesIO, StringIO
from pathlib import Path
import sys
from uuid import UUID, uuid4
import warnings
from zoneinfo import ZoneInfo

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import HTTPException
from fastapi.routing import APIRoute
from openpyxl import load_workbook
import pytest
from pydantic import ValidationError
from sqlalchemy import text

from critical_app import bid_pipeline, main, overview, readiness, register, scan_schedule
from critical_app.adapters import ADAPTERS
from critical_app.database import database_engine
from tests.test_foundation import client, migrate, test_schema  # noqa: F401

IST = ZoneInfo("Asia/Kolkata")
REPO_ROOT = Path(__file__).resolve().parents[2]


def _iter_api_routes(routes):
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif hasattr(route, "original_router"):
            yield from _iter_api_routes(route.original_router.routes)


def _unfold_ics_lines(ics_text: str) -> list[str]:
    assert "\r\n" in ics_text
    stripped = ics_text.replace("\r\n", "")
    assert "\n" not in stripped
    assert "\r" not in stripped
    raw_lines = ics_text.split("\r\n")
    for raw_line in raw_lines:
        assert len(raw_line.encode("utf-8")) <= 75
    unfolded: list[str] = []
    for raw_line in raw_lines:
        if raw_line == "":
            continue
        if raw_line.startswith((" ", "\t")):
            assert unfolded
            unfolded[-1] += raw_line[1:]
        else:
            unfolded.append(raw_line)
    return unfolded


def _seed_comprehensive_register() -> dict[str, UUID]:
    """Seed tenders covering active multi-region, confirmed-only, candidates, material_review, review_under, watchlist, and excluded."""
    with database_engine().begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO sources(key, name, region, url, status, detail) VALUES
                ('gem', 'GeM All Bids', NULL, 'https://bidplus.gem.gov.in/all-bids', 'partial', ''),
                ('hites', 'HITES', NULL, 'https://hllhites.com/tenders/', 'partial', ''),
                ('disabled-src', 'Disabled Source', NULL, 'https://disabled.example.invalid/', 'disabled', 'Disabled');
        """)
        rows = conn.execute(text("""
            INSERT INTO tenders(
                identity_namespace, official_id, verified_reference, title, source_key, url,
                published, deadline, deadline_date, first_seen,
                review_state, procurement_status, deadline_verified, verification_at,
                buyer, consignee
            )
            VALUES
                -- 1. Verified active Ventilator in Punjab closing in 12h (closing_24h, closing_3, closing_7, closing_14), watchlist PGIMER
                ('gem', 'GEM/2026/B/9000001', 'GEM/2026/B/9000001',
                 'ICU Ventilator — PGIMER Chandigarh', 'gem', 'https://bidplus.gem.gov.in/showbidDocument/9000001',
                 now() - interval '3 days', now() + interval '12 hours', (now() + interval '12 hours')::date,
                 now() - interval '3 days',
                 'confirmed', 'open', true, now(), 'PGIMER Chandigarh', 'PGIMER Chandigarh'),

                -- 2. Verified active C-arm in Haryana closing in 5 days (closing_7, closing_14), recently_extended
                ('gem', 'GEM/2026/B/9000002', 'GEM/2026/B/9000002',
                 'Digital C-Arm Imaging System', 'gem', 'https://bidplus.gem.gov.in/showbidDocument/9000002',
                 now() - interval '10 days', now() + interval '5 days', (now() + interval '5 days')::date,
                 now() - interval '10 days',
                 'confirmed', 'open', true, now(), 'HMSCL Haryana', 'HMSCL Panchkula'),

                -- 3. Confirmed Equipment (Infusion Pump) WITHOUT verified target region -> confirmed_equipment=True, target_region_confirmed=False
                ('hites', 'HITES/2026/9003', NULL,
                 'Volumetric Infusion Pump Confirmed Equipment', 'hites', 'https://hllhites.com/tenders/9003',
                 now() - interval '12 days', now() + interval '9 days', (now() + interval '9 days')::date,
                 now() - interval '12 days',
                 'confirmed', 'open', false, now(), 'Some Buyer', 'Unspecified Location'),

                -- 4. Review candidate with C_ARM + INFUSION_PUMPS review items (recently_discovered)
                ('hites', 'HITES/2026/9004', NULL,
                 'Candidate C-Arm and Syringe Pump', 'hites', 'https://hllhites.com/tenders/9004',
                 now() - interval '1 day', now() + interval '10 days', (now() + interval '10 days')::date,
                 now() - interval '1 day',
                 'review', 'open', false, now(), 'AIIMS Bathinda', 'AIIMS Bathinda'),

                -- 5. Confirmed tender held in material_review via GTE deadline conflict (must count in status=review!)
                ('gem', 'GEM/2026/B/9000005', 'GEM/2026/B/9000005',
                 'Patient Monitor with Material Review Conflict', 'gem', 'https://bidplus.gem.gov.in/showbidDocument/9000005',
                 now() - interval '2 days', now() + interval '4 days', (now() + interval '4 days')::date,
                 now() - interval '2 days',
                 'confirmed', 'open', true, now(), 'IGMC Shimla', 'IGMC Shimla'),

                -- 6. Duplicate review listing with review_under pointing to GEM/2026/B/9000001 (must NOT count in status=review!)
                ('hites', 'GEM/2026/B/9000001', NULL,
                 'Mirror listing of PGIMER Ventilator', 'hites', 'https://hllhites.com/tenders/mirror1',
                 now() - interval '2 days', now() + interval '12 hours', (now() + interval '12 hours')::date,
                 now() - interval '2 days',
                 'review', 'open', false, now(), 'PGIMER Chandigarh', 'PGIMER Chandigarh'),

                -- 7. Active-eligible row on DISABLED source (must be excluded from verified_active/active!)
                ('disabled-src', 'DIS/2026/9007', 'DIS/2026/9007',
                 'Disabled Source Defibrillator', 'disabled-src', 'https://disabled.example.invalid/9007',
                 now() - interval '1 day', now() + interval '2 days', (now() + interval '2 days')::date,
                 now() - interval '1 day',
                 'confirmed', 'open', true, now(), 'GMCH-32 Chandigarh', 'GMCH-32 Chandigarh'),

                -- 8. Excluded tender (must only appear in status=excluded or unfiltered status=None)
                ('gem', 'GEM/2026/B/9000008', 'GEM/2026/B/9000008',
                 'Excluded PGIMER Non-Medical Item', 'gem', 'https://bidplus.gem.gov.in/showbidDocument/9000008',
                 now() - interval '4 days', now() + interval '3 days', (now() + interval '3 days')::date,
                 now() - interval '4 days',
                 'excluded', 'open', false, now(), 'PGIMER Chandigarh', 'PGIMER Chandigarh')
            RETURNING official_id, id
        """)).all()

        by_id = {official_id: tid for official_id, tid in rows}
        # Note: row 6 has official_id='GEM/2026/B/9000001' too, so query explicitly for mirror id
        mirror_id = conn.scalar(text("SELECT id FROM tenders WHERE source_key='hites' AND official_id='GEM/2026/B/9000001'"))
        authority_id = conn.scalar(text("SELECT id FROM tenders WHERE source_key='gem' AND official_id='GEM/2026/B/9000001'"))
        by_id["AUTHORITY_1"] = authority_id
        by_id["MIRROR_6"] = mirror_id

        # Items
        conn.execute(text("""
            INSERT INTO tender_items(tender_id, item_key, description, category_key, classification, evidence, evidence_url)
            VALUES
                (:t1, 'i1', 'ICU Ventilator', 'VENTILATORS', 'confirmed', 'BOQ Vent', 'https://bidplus.gem.gov.in/showbidDocument/9000001'),
                (:t2, 'i1', 'C-Arm System', 'C_ARM', 'confirmed', 'BOQ C-Arm', 'https://bidplus.gem.gov.in/showbidDocument/9000002'),
                (:t3, 'i1', 'Infusion Pump', 'INFUSION_PUMPS', 'confirmed', 'BOQ Pump', 'https://hllhites.com/tenders/9003'),
                (:t4, 'i1', 'C-Arm Candidate', 'C_ARM', 'review', 'Listing C-Arm', 'https://hllhites.com/tenders/9004'),
                (:t4, 'i2', 'Syringe Pump Candidate', 'INFUSION_PUMPS', 'review', 'Listing Pump', 'https://hllhites.com/tenders/9004'),
                (:t5, 'i1', 'Patient Monitor', 'PATIENT_MONITORS', 'confirmed', 'BOQ Monitor', 'https://bidplus.gem.gov.in/showbidDocument/9000005'),
                (:t6, 'i1', 'Mirror Ventilator', 'VENTILATORS', 'review', 'Mirror listing', 'https://hllhites.com/tenders/mirror1'),
                (:t7, 'i1', 'Defibrillator', 'DEFIBRILLATORS', 'confirmed', 'BOQ Defib', 'https://disabled.example.invalid/9007')
        """), {
            "t1": authority_id,
            "t2": by_id["GEM/2026/B/9000002"],
            "t3": by_id["HITES/2026/9003"],
            "t4": by_id["HITES/2026/9004"],
            "t5": by_id["GEM/2026/B/9000005"],
            "t6": mirror_id,
            "t7": by_id["DIS/2026/9007"],
        })

        # Regions (t3 has NO region; t5 has himachal-pradesh; t1 has punjab; t2 has haryana; t4 has punjab; t7 has chandigarh)
        conn.execute(text("""
            INSERT INTO tender_regions(tender_id, region_key, evidence, evidence_url)
            VALUES
                (:t1, 'punjab', 'Consignee Punjab', 'https://bidplus.gem.gov.in/showbidDocument/9000001'),
                (:t2, 'haryana', 'Consignee Haryana', 'https://bidplus.gem.gov.in/showbidDocument/9000002'),
                (:t4, 'punjab', 'Consignee Bathinda', 'https://hllhites.com/tenders/9004'),
                (:t5, 'himachal-pradesh', 'Consignee Shimla', 'https://bidplus.gem.gov.in/showbidDocument/9000005'),
                (:t7, 'chandigarh', 'Consignee Chandigarh', 'https://disabled.example.invalid/9007')
        """), {
            "t1": authority_id,
            "t2": by_id["GEM/2026/B/9000002"],
            "t4": by_id["HITES/2026/9004"],
            "t5": by_id["GEM/2026/B/9000005"],
            "t7": by_id["DIS/2026/9007"],
        })

        # Evidence:
        # - t2 deadline_extended -> recently_extended=True
        # - t5 gte_listed_end differing from t5.deadline -> gte_conflict=True -> material_review=True
        # - t6 duplicate_reference pointing to GEM/2026/B/9000001 with official_retrieval doc -> review_under=t1
        future_gte = (datetime.now(timezone.utc) + timedelta(days=20)).strftime("%d-%m-%Y %H:%M")
        digest_mirror = hashlib.sha256(b"mirror-doc-bytes").hexdigest()
        conn.execute(
            text("INSERT INTO document_files(digest, kind, bytes, findings) VALUES (:d, 'pdf', 128, '{}'::jsonb)"),
            {"d": digest_mirror},
        )
        conn.execute(
            text("""
                INSERT INTO tender_documents(tender_id, digest, filename, source_url, provenance)
                VALUES (:t6, :d, 'mirror.pdf', 'https://hllhites.com/tenders/mirror1', 'official_retrieval')
            """),
            {"t6": mirror_id, "d": digest_mirror},
        )
        j2 = conn.scalar(
            text("INSERT INTO verification_jobs(tender_id, action, state) VALUES (:tid, 'verify', 'complete') RETURNING id"),
            {"tid": by_id["GEM/2026/B/9000002"]},
        )
        j5 = conn.scalar(
            text("INSERT INTO verification_jobs(tender_id, action, state) VALUES (:tid, 'verify', 'complete') RETURNING id"),
            {"tid": by_id["GEM/2026/B/9000005"]},
        )
        j6 = conn.scalar(
            text("INSERT INTO verification_jobs(tender_id, action, state) VALUES (:tid, 'verify', 'complete') RETURNING id"),
            {"tid": mirror_id},
        )
        conn.execute(
            text("""
                INSERT INTO verification_evidence(job_id, tender_id, field, value, location, excerpt, source_url, document_hash, parser_version)
                VALUES
                    (:j2, :t2, 'deadline_extended', 'Extended by 5 days', 'page 1', 'Extended by 5 days', 'https://bidplus.gem.gov.in/showbidDocument/9000002', NULL, 'test'),
                    (:j5, :t5, 'gte_listed_end', :gte_val, 'gte', :gte_val, 'https://bidplus-global.gem.gov.in/', NULL, 'test'),
                    (:j6, :t6, 'duplicate_reference', 'GEM/2026/B/9000001', 'page 1', 'GEM/2026/B/9000001', 'https://hllhites.com/tenders/mirror1', :d, 'test')
            """),
            {
                "d": digest_mirror,
                "j2": j2,
                "j5": j5,
                "j6": j6,
                "t2": by_id["GEM/2026/B/9000002"],
                "t5": by_id["GEM/2026/B/9000005"],
                "t6": mirror_id,
                "gte_val": future_gte,
            },
        )
    return by_id


# ------------------------------------------------------------------------------
# 1. Route deduplication, OpenAPI cleanliness, & route precedence
# ------------------------------------------------------------------------------


def test_no_duplicate_routes_and_clean_openapi_schema():
    routes = list(_iter_api_routes(main.app.routes))
    counts = Counter((method, route.path) for route in routes for method in route.methods)
    duplicates = {key: count for key, count in counts.items() if count > 1}
    assert duplicates == {}

    tender_paths = [route.path for route in routes if route.path.startswith("/tenders")]
    assert tender_paths.index("/tenders/search") < tender_paths.index("/tenders/{tender_id}")
    assert tender_paths.index("/tenders/export") < tender_paths.index("/tenders/{tender_id}")
    assert tender_paths.index("/tenders/import") < tender_paths.index("/tenders/{tender_id}")

    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter("always")
        schema = main.app.openapi()
    assert "/tenders/{tender_id}" in schema["paths"]
    assert "/scans/schedule" in schema["paths"]
    dup_warnings = [w for w in captured if issubclass(w.category, UserWarning) and "Duplicate Operation ID" in str(w.message)]
    assert dup_warnings == []


# ------------------------------------------------------------------------------
# 2. GET /tenders/{tender_id} & static subpath precedence
# ------------------------------------------------------------------------------


def test_get_tender_by_id_contract_and_precedence(test_schema, client):
    # Incomplete schema -> 503
    assert client.get(f"/tenders/{uuid4()}").status_code == 503

    migrate()
    ids = _seed_comprehensive_register()
    t1 = ids["AUTHORITY_1"]

    # Malformed UUID -> 422
    assert client.get("/tenders/not-a-uuid").status_code == 422

    # Missing valid UUID -> 404
    missing = client.get(f"/tenders/{uuid4()}")
    assert missing.status_code == 404

    # Found -> full Tender payload
    res = client.get(f"/tenders/{t1}")
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["key"] == str(t1)
    assert payload["id"] == "GEM/2026/B/9000001"
    assert payload["primary_disposition"] == "verified_active"
    assert payload["verified_equipment_regions"] == {"VENTILATORS": ["punjab"]}
    assert payload["watchlist_buyer"] == "PGIMER Chandigarh"
    assert payload["closing_24h"] is True
    assert payload["pipeline"]["pipeline_stage"] == "none"

    # Static subpaths still resolve ahead of /tenders/{tender_id}
    search = client.get("/tenders/search", params={"q": "PGIMER"})
    assert search.status_code == 200
    assert str(t1) in search.json()["ids"]

    export = client.post("/tenders/export", json={"ids": [str(t1)]})
    assert export.status_code == 200
    assert export.headers["content-type"].startswith(register.XLSX_TYPE)


# ------------------------------------------------------------------------------
# 3. GET /tenders category, scope, and zero-drift review filtering
# ------------------------------------------------------------------------------


def test_tenders_category_scope_and_review_consistency(test_schema, client):
    migrate()
    ids = _seed_comprehensive_register()
    t1 = ids["AUTHORITY_1"]
    t2 = ids["GEM/2026/B/9000002"]
    t3 = ids["HITES/2026/9003"]
    t4 = ids["HITES/2026/9004"]
    t5 = ids["GEM/2026/B/9000005"]
    t6 = ids["MIRROR_6"]
    t7 = ids["DIS/2026/9007"]
    t8 = ids["GEM/2026/B/9000008"]

    # Zero count drift between overview.counts.review and GET /tenders?status=review:
    # Includes t4 (status='review') AND t5 (material_review=True), excludes t6 (review_under=t1)
    ov = client.get("/overview").json()
    rev = client.get("/tenders", params={"status": "review"}).json()
    assert ov["counts"]["review"] == rev["total"] == 2
    assert {item["key"] for item in rev["items"]} == {str(t4), str(t5)}
    assert str(t6) not in {item["key"] for item in rev["items"]}

    # Invalid scope / category -> 422
    assert client.get("/tenders", params={"scope": "bogus_scope"}).status_code == 422
    assert client.get("/tenders", params={"category": "NOT_A_CAT"}).status_code == 422
    assert client.get("/tenders", params={"category": "VENTILATORS,"}).status_code == 422
    assert client.get("/tenders", params={"category": ","}).status_code == 422

    # Category resolution: DB keys, case-insensitive labels, UI aliases (c_arms, pumps), comma-separated
    cand_carm = client.get("/tenders", params={"category": "c_arms"}).json()
    assert {item["key"] for item in cand_carm["items"]} == {str(t4)}
    cand_pumps = client.get("/tenders", params={"category": "Syringe and Infusion Pumps"}).json()
    assert {item["key"] for item in cand_pumps["items"]} == {str(t4)}
    cand_multi = client.get("/tenders", params={"category": "c_arms,pumps"}).json()
    assert {item["key"] for item in cand_multi["items"]} == {str(t4)}

    # Category branch 1: status=verified_active (+ region by label!) uses verified_equipment_regions
    act_vent = client.get(
        "/tenders",
        params={"status": "verified_active", "category": "VENTILATORS", "region": "Punjab"},
    ).json()
    assert [item["key"] for item in act_vent["items"]] == [str(t1)]
    # Disabled source t7 must NEVER appear under verified_active
    act_defib = client.get(
        "/tenders",
        params={"status": "verified_active", "category": "DEFIBRILLATORS"},
    ).json()
    assert act_defib["total"] == 0
    # Active C_ARM in Haryana works via alias c_arms and region label Haryana
    act_carm = client.get(
        "/tenders",
        params={"status": "active", "category": "c_arms", "region": "Haryana"},
    ).json()
    assert [item["key"] for item in act_carm["items"]] == [str(t2)]

    # Category branch 2: scope=confirmed / target_confirmed uses confirmed_category_keys
    conf_pumps = client.get(
        "/tenders",
        params={"scope": "confirmed", "category": "pumps"},
    ).json()
    assert [item["key"] for item in conf_pumps["items"]] == [str(t3)]
    target_conf_pumps = client.get(
        "/tenders",
        params={"scope": "target_confirmed", "category": "pumps"},
    ).json()
    assert target_conf_pumps["total"] == 0  # t3 has no verified region

    # Scope filters match Overview KPIs exactly
    assert client.get("/tenders", params={"scope": "confirmed"}).json()["total"] == ov["confirmed_equipment"]
    assert client.get("/tenders", params={"scope": "target_confirmed"}).json()["total"] == ov["target_region_confirmed"]
    assert client.get("/tenders", params={"scope": "material_review"}).json()["total"] == ov["coverage"]["material_review"]
    assert client.get("/tenders", params={"scope": "recently_extended"}).json()["total"] == ov["coverage"]["recently_extended"]
    assert client.get("/tenders", params={"scope": "recently_discovered"}).json()["total"] == ov["coverage"]["newly_discovered"]
    assert client.get("/tenders", params={"status": "verified_active", "scope": "closing_24h"}).json()["total"] == ov["counts"]["closing_24h"]
    assert client.get("/tenders", params={"status": "verified_active", "scope": "closing_3"}).json()["total"] == ov["counts"]["closing_3"]
    assert client.get("/tenders", params={"status": "verified_active", "scope": "closing_7"}).json()["total"] == ov["counts"]["closing_7"]
    assert client.get("/tenders", params={"status": "verified_active", "scope": "closing_14"}).json()["total"] == ov["counts"]["closing_14"]

    # Watchlist scope excludes excluded tender t8 unless status=excluded
    watch_non_excl = client.get("/tenders", params={"scope": "watchlist"}).json()
    assert str(t8) not in {item["key"] for item in watch_non_excl["items"]}
    assert str(t1) in {item["key"] for item in watch_non_excl["items"]}

    watch_excl = client.get("/tenders", params={"status": "excluded", "scope": "watchlist"}).json()
    assert [item["key"] for item in watch_excl["items"]] == [str(t8)]

    # status=all with scope works cleanly
    all_scoped = client.get("/tenders", params={"status": "all", "scope": "recently_extended"}).json()
    assert [item["key"] for item in all_scoped["items"]] == [str(t2)]


# ------------------------------------------------------------------------------
# 4. Readiness, empty schedule guard, rate-contracts, storage, and Excel export
# ------------------------------------------------------------------------------


def test_readiness_and_unmigrated_503_guards(test_schema, client):
    # Before migrations: endpoints fail closed cleanly with 503 (never 500)
    assert client.get("/rate-contracts").status_code == 503
    assert client.get("/tenders/search", params={"q": "ventilator"}).status_code == 503
    assert client.post("/tenders/export", json={"ids": [str(uuid4())]}).status_code == 503
    assert client.get("/storage").status_code == 503
    assert client.get("/storage/documents").status_code == 503
    assert client.get("/scans/schedule").status_code == 503

    migrate()
    with database_engine().connect() as conn:
        assert readiness.schema_ready(conn) is True

    # Dropping local_scan_schedule or hmscl_rate_contracts makes schema_ready return False
    with database_engine().begin() as conn:
        conn.execute(text("DROP TABLE hmscl_rate_contracts"))
        assert readiness.schema_ready(conn) is False
    migrate()

    with database_engine().begin() as conn:
        conn.execute(text("DROP TABLE local_scan_schedule"))
        assert readiness.schema_ready(conn) is False


def test_scan_schedule_empty_row_returns_503_not_attribute_error(test_schema, client):
    migrate()
    with database_engine().begin() as conn:
        conn.execute(text("DELETE FROM local_scan_schedule"))

    res_get = client.get("/scans/schedule")
    assert res_get.status_code == 503

    res_put = client.put(
        "/scans/schedule",
        json={"frequency": "off", "mode": "quick", "local_time": "09:00", "weekday": 0},
    )
    assert res_put.status_code == 503


def test_xlsx_formula_neutralization(test_schema, client):
    migrate()
    with database_engine().begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO sources(key, name, url) VALUES ('gem', 'GeM', 'https://bidplus.gem.gov.in/all-bids');
        """)
        tid = conn.scalar(text("""
            INSERT INTO tenders(identity_namespace, official_id, title, source_key, url, buyer)
            VALUES ('gem', 'GEM/2026/B/111', E'\t=HYPERLINK("http://evil")', 'gem',
                    'https://bidplus.gem.gov.in/showbidDocument/111', '+cmd|"/C calc"!A0')
            RETURNING id
        """))

    res = client.post("/tenders/export", json={"ids": [str(tid)]})
    assert res.status_code == 200
    wb = load_workbook(BytesIO(res.content))
    ws = wb["Tenders"]
    row = list(ws.iter_rows(min_row=2, values_only=True))[0]
    assert row[0].startswith("'")
    assert row[3].startswith("'")


# ------------------------------------------------------------------------------
# 5. Bid pipeline .ics URL injection sanitization & validation edge cases
# ------------------------------------------------------------------------------


def test_bid_pipeline_ics_url_sanitization_and_edge_cases(test_schema, client):
    migrate()
    with database_engine().begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO sources(key, name, url) VALUES ('gem', 'GeM', 'https://bidplus.gem.gov.in/all-bids');
        """)
        # Tender with NO deadline and NO pre-bid -> must emit fallback pending VEVENT
        no_deadline_id = conn.scalar(text("""
            INSERT INTO tenders(identity_namespace, official_id, verified_reference, title, source_key, url)
            VALUES ('gem', 'GEM/2026/B/8800001', 'GEM/2026/B/8800001',
                    'No Deadline Ventilator — ₹1,50,000; देवनागरी', 'gem',
                    'https://bidplus.gem.gov.in/showbidDocument/8800001')
            RETURNING id
        """))

    # Unit-test direct _build_vevent_lines URL control/CRLF sanitization
    now_utc = datetime.now(timezone.utc)
    event_lines = bid_pipeline._build_vevent_lines(
        uid="test@criticalcare.local",
        dtstamp=now_utc,
        dtstart=now_utc,
        dtend=now_utc + timedelta(minutes=30),
        summary="Test",
        description="Line1\nLine2",
        url="  https://bidplus.gem.gov.in/show\r\nX-INJECTED:true\x00  ",
        alarms=[],
    )
    url_lines = [line for line in event_lines if line.startswith("URL:")]
    assert url_lines == ["URL:https://bidplus.gem.gov.in/showX-INJECTED:true"]
    assert all("X-INJECTED" != line.split(":")[0] for line in event_lines)

    # Control chars in summary/description stripped cleanly
    escaped = bid_pipeline.ics_escape("Hello\x00\x07World\r\nNext")
    assert escaped == r"HelloWorld\nNext"

    # Multibyte folding preserves <= 75 octets and unfolds identically
    long_summary = "SUMMARY:" + ("₹9,99,999 वेंटिलेटर — " * 10)
    folded = bid_pipeline.ics_fold_line(long_summary)
    for physical in folded.split("\r\n"):
        assert len(physical.encode("utf-8")) <= 75

    # Missing deadline fallback event via HTTP
    ics_res = client.get(f"/tenders/{no_deadline_id}/calendar.ics")
    assert ics_res.status_code == 200
    unfolded = _unfold_ics_lines(ics_res.text)
    assert unfolded.count("BEGIN:VEVENT") == 1
    assert any(line.startswith("SUMMARY:[Bid Deadline Pending]") for line in unfolded)

    # Malformed UUID -> 422; unknown UUID -> 404
    assert client.get("/tenders/not-a-uuid/pipeline").status_code == 422
    assert client.get(f"/tenders/{uuid4()}/pipeline").status_code == 404
    assert client.get("/tenders/not-a-uuid/calendar.ics").status_code == 422

    # Monetary overflow / NaN / negative rejected at Pydantic & HTTP 422
    with pytest.raises(ValidationError):
        bid_pipeline.TenderPipelinePatch(emd_amount_inr=float("nan"))
    with pytest.raises(ValidationError):
        bid_pipeline.TenderPipelinePatch(emd_amount_inr=float("inf"))
    assert client.patch(
        f"/tenders/{no_deadline_id}/pipeline",
        json={"emd_amount_inr": 1e15},
    ).status_code == 422
    assert client.patch(
        f"/tenders/{no_deadline_id}/pipeline",
        json={"pipeline_stage": "invalid_stage"},
    ).status_code == 422

    # CSV formula neutralization for tab and carriage return prefixes
    assert bid_pipeline._safe_csv_text("\t=1+1") == "'\t=1+1"
    assert bid_pipeline._safe_csv_text("\r+cmd") == "'\r+cmd"
    assert bid_pipeline._safe_csv_text("  -2+3") == "'  -2+3"
    assert bid_pipeline._safe_csv_text("@SUM(1,2)") == "'@SUM(1,2)"

    client.patch(
        f"/tenders/{no_deadline_id}/pipeline",
        json={"pipeline_stage": "shortlisted", "internal_notes": "\t=HYPERLINK(\"http://bad\")"},
    )
    csv_res = client.get("/pipeline/export.csv")
    assert csv_res.status_code == 200
    parsed = list(csv.reader(StringIO(csv_res.text)))
    assert parsed[1][14].startswith("'=HYPERLINK")


# ------------------------------------------------------------------------------
# 6. Alembic single-head chain, source catalog counts, & security invariants
# ------------------------------------------------------------------------------


def test_alembic_single_head_linear_chain_and_source_catalog():
    cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "backend" / "migrations"))
    sd = ScriptDirectory.from_config(cfg)
    assert sd.get_heads() == ["0041_bid_pipeline_tracking"]
    assert sd.get_bases() == ["0001_foundation"]
    revs = list(sd.walk_revisions("base", "heads"))
    assert len(revs) == 41

    scripts_dir = str(REPO_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import source_catalog

    assert len(source_catalog.SOURCES) == 67
    assert len(ADAPTERS) == 55
    assert len(source_catalog.MANUAL_SOURCES) == 0
    assert len(source_catalog.SHARED_PORTAL_SOURCES) == 10
    assert len(source_catalog.INTERACTIVE_HANDOFF_SOURCES) == 2
    non_adapter_seeded = (
        set(source_catalog.SHARED_PORTAL_SOURCES)
        | set(source_catalog.INTERACTIVE_HANDOFF_SOURCES)
        | set(source_catalog.MANUAL_SOURCES)
    )
    assert set(ADAPTERS) | non_adapter_seeded == {s[0] for s in source_catalog.SOURCES}
    assert set(ADAPTERS).isdisjoint(non_adapter_seeded)


def test_security_middleware_and_no_tls_weakening(client):
    # Cross-site Sec-Fetch-Site rejected even on local host
    resp = client.post(
        "/scans",
        json={"mode": "quick"},
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert resp.status_code == 403

    # Unknown Host rejected by TrustedHostMiddleware
    assert client.get("/health", headers={"Host": "attacker.example"}).status_code == 400

    # Zero TLS weakening in owned backend core modules
    core_dir = REPO_ROOT / "backend" / "critical_app"
    for filename in (
        "main.py", "overview.py", "bid_pipeline.py", "rate_contracts.py",
        "scan_schedule.py", "operations.py", "readiness.py", "register.py",
    ):
        text_body = (core_dir / filename).read_text(encoding="utf-8")
        for forbidden in ("CERT_NONE", "check_hostname=False", "ignore_https_errors=True", "verify=False"):
            assert forbidden not in text_body, f"{forbidden} found in {filename}"


def test_all_core_endpoints_smoke(test_schema, client, tmp_path, monkeypatch):
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    migrate()
    ids = _seed_comprehensive_register()
    t1 = ids["AUTHORITY_1"]

    for path in (
        "/health",
        "/overview",
        "/overview/summary",
        "/tenders",
        f"/tenders/{t1}",
        f"/tenders/{t1}/pipeline",
        f"/tenders/{t1}/calendar.ics",
        "/pipeline/summary",
        "/pipeline/calendar.ics",
        "/pipeline/export.csv",
        "/rate-contracts",
        "/scans/latest",
        "/scans/history",
        "/scans/schedule",
        "/verification/jobs",
        "/assistance",
        "/coverage/matrix",
        "/coverage/sources",
        "/insights",
        "/storage",
        "/storage/documents",
    ):
        resp = client.get(path)
        assert resp.status_code == 200, f"GET {path} failed: {resp.status_code} {resp.text}"

    assert client.get("/tenders/search", params={"q": "Ventilator"}).status_code == 200
    assert client.get(f"/storage/backups/{uuid4()}").status_code == 404
    scan_resp = client.post("/scans", json={"mode": "quick"})
    assert scan_resp.status_code == 200, scan_resp.text
    assert scan_resp.json()["scan"]["mode"] == "quick"
