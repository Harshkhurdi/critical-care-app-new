"""Audit regression tests for 93-authority coverage classification, upstream status, and idempotent catalog seeding."""

from __future__ import annotations

from pathlib import Path
import sys

from sqlalchemy import text

from critical_app.adapters import ADAPTERS
from critical_app.coverage_matrix import read_matrix
from critical_app.database import database_engine
from critical_app.source_requirements import (
    CLASSIFICATIONS,
    COVERAGE_MODES,
    INTERACTIVE_HANDOFF_KEYS,
    REQUIRED,
    UPSTREAM_STATUS_METADATA,
    read_source_requirements,
    source_audits,
)
from tests.test_foundation import migrate, test_schema  # noqa: F401

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import source_catalog  # noqa: E402


EXPECTED_SHARED_PORTAL_SEEDS = {
    "hpmscl",
    "hmscl",
    "nhm-uttarakhand",
    "uttarakhand-health",
    "gmc-doon",
    "gmc-hamirpur",
    "gmc-nahan",
    "slbsgmch-nerchowk",
    "gmc-haldwani",
    "hnbumu",
}

EXPECTED_INTERACTIVE_HANDOFF_PORTALS = {
    "gmch-sector32",
    "tmc",
    "hbch-punjab",
    "nhm-himachal",
    "himachal-district-hospitals",
    "defence-eproc",
}


def test_static_audit_overlay_and_catalog_metadata_invariants():
    required_keys = [key for entries in REQUIRED.values() for key, _ in entries]
    assert len(required_keys) == 93
    assert len(set(required_keys)) == 93
    assert set(INTERACTIVE_HANDOFF_KEYS) == EXPECTED_INTERACTIVE_HANDOFF_PORTALS

    audits = source_audits()
    assert audits["ireps"]["classification"] == "manual_only"
    assert audits["defence-eproc"]["url"] == "https://defproc.gov.in/nicgep/app"
    assert audits["defence-eproc"]["classification"] == "blocked_by_portal"
    assert audits["defence-eproc"]["coverage_mode"] == "interactive_handoff"
    assert audits["defence-eproc"]["shared_with"] == "cppp"
    assert audits["defence-eproc"]["indirect_sources"] == ["cppp", "gem"]

    for key in ("gmc-kathua", "gmc-doda", "jk-district-hospitals"):
        assert audits[key]["classification"] == "shared_publication"
        assert audits[key]["coverage_mode"] == "covered_via_shared_portal"
        assert audits[key]["shared_with"] == "jk-etenders"
        assert audits[key]["indirect_sources"] == ["jk-etenders", "jkmscl", "gem"]

    for key in ("bbmb-nangal", "gmsh-sector16", "slbsgmch-nerchowk", "gmc-anantnag"):
        assert key in UPSTREAM_STATUS_METADATA
        assert UPSTREAM_STATUS_METADATA[key]["code"] in {"http_500", "expired_ssl"}

    assert ("defence-eproc", "Defence eProcurement", None, "https://defproc.gov.in/nicgep/app") in source_catalog.SOURCES
    assert set(source_catalog.SHARED_PORTAL_SOURCES) == EXPECTED_SHARED_PORTAL_SEEDS
    assert set(source_catalog.INTERACTIVE_HANDOFF_SOURCES) == {"nhm-himachal", "defence-eproc"}
    assert source_catalog.MANUAL_SOURCES == {}
    assert "allowlisted plain-http pdf" in source_catalog.AUTOMATED_DEFAULTS["hscc"].lower()


def test_93_authority_coverage_modes_classifications_and_upstream_status(test_schema):
    migrate()
    with database_engine().begin() as conn:
        raw = conn.connection.driver_connection
        source_catalog.seed(raw)
        matrix = read_source_requirements(conn)

    rows = {row["key"]: row for row in matrix["rows"]}
    required_keys = {key for entries in REQUIRED.values() for key, _ in entries}
    assert len(required_keys) == 93
    assert set(rows) == required_keys

    # Totals preserve registered + all CLASSIFICATIONS and expose coverage_modes summing to 93.
    totals = matrix["totals"]
    assert isinstance(totals["registered"], int)
    for cls in CLASSIFICATIONS:
        assert cls in totals and isinstance(totals[cls], int)
    mode_counts = totals["coverage_modes"]
    assert set(mode_counts) == set(COVERAGE_MODES)
    assert sum(mode_counts.values()) == 93
    assert mode_counts == {
        "direct_automated": 55,
        "covered_via_shared_portal": 31,
        "interactive_handoff": 6,
        "manual_only": 1,
    }

    # Direct automated matches ADAPTERS 1-to-1.
    direct_keys = {k for k, r in rows.items() if r["coverage_mode"] == "direct_automated"}
    assert direct_keys == set(ADAPTERS)

    # Manual-only contains strictly IREPS (robots.txt disallowed).
    manual_only_keys = {k for k, r in rows.items() if r["coverage_mode"] == "manual_only"}
    assert manual_only_keys == {"ireps"}
    assert rows["ireps"]["classification"] == "manual_only"
    assert rows["ireps"]["upstream_status"]["code"] == "robots_disallowed"

    # Interactive handoff contains all 6 portals including defence-eproc.
    handoff_keys = {k for k, r in rows.items() if r["coverage_mode"] == "interactive_handoff"}
    assert handoff_keys == EXPECTED_INTERACTIVE_HANDOFF_PORTALS
    assert set(INTERACTIVE_HANDOFF_KEYS) == EXPECTED_INTERACTIVE_HANDOFF_PORTALS

    defence = rows["defence-eproc"]
    assert defence["url"] == "https://defproc.gov.in/nicgep/app"
    assert defence["classification"] == "blocked_by_portal"
    assert defence["coverage_mode"] == "interactive_handoff"
    assert defence["shared_with"] == "cppp"
    assert defence["indirect_sources"] == ["cppp", "gem"]
    assert defence["upstream_status"]["code"] == "captcha_gated"

    # J&K shared-portal authorities are covered_via_shared_portal via jk-etenders, jkmscl, and gem.
    for key in ("gmc-kathua", "gmc-doda", "jk-district-hospitals"):
        row = rows[key]
        assert row["classification"] == "shared_publication"
        assert row["coverage_mode"] == "covered_via_shared_portal"
        assert row["shared_with"] == "jk-etenders"
        assert row["indirect_sources"] == ["jk-etenders", "jkmscl", "gem"]

    # Degraded upstream sites carry structured upstream_status metadata while still covered indirectly.
    expected_degraded = {
        "bbmb-nangal": ("http_500", "Upstream HTTP 500"),
        "gmsh-sector16": ("http_500", "Upstream HTTP 500"),
        "slbsgmch-nerchowk": ("expired_ssl", "Expired SSL"),
        "gmc-anantnag": ("expired_ssl", "Expired SSL"),
        "gmc-hamirpur": ("anti_bot_wall", "Anti-bot challenge"),
        "gmch-sector32": ("http_403_robots", "Upstream HTTP 403"),
        "nhm-himachal": ("http_403_robots", "Upstream HTTP 403"),
        "himachal-district-hospitals": ("http_403_robots", "Upstream HTTP 403"),
        "tmc": ("waf_blocked", "F5 WAF blocked"),
        "hbch-punjab": ("waf_blocked", "F5 WAF blocked"),
        "defence-eproc": ("captcha_gated", "CAPTCHA-gated"),
        "ireps": ("robots_disallowed", "robots.txt disallowed"),
    }
    for key, (expected_code, expected_label) in expected_degraded.items():
        status = rows[key]["upstream_status"]
        assert status is not None, f"Missing upstream_status for {key}"
        assert status["code"] == expected_code
        assert status["label"] == expected_label
        assert status["detail"]

    # HSCC audit detail notes plain-HTTP PDF allowlist.
    audits = source_audits()
    assert "allowlist" in audits["hscc"]["detail"].lower()
    assert "auto_documents=True" in audits["hscc"]["detail"]


def test_source_catalog_seeds_honest_statuses_idempotently_without_resetting_active_sources(test_schema):
    migrate()
    assert set(source_catalog.SHARED_PORTAL_SOURCES) == EXPECTED_SHARED_PORTAL_SEEDS
    assert set(source_catalog.INTERACTIVE_HANDOFF_SOURCES) == {"nhm-himachal", "defence-eproc"}
    assert source_catalog.MANUAL_SOURCES == {}
    assert "allowlisted plain-http pdf" in source_catalog.AUTOMATED_DEFAULTS["hscc"].lower()

    with database_engine().begin() as conn:
        raw = conn.connection.driver_connection
        # Simulate a legacy database where shared/handoff authorities were previously seeded as manual_only
        # and an automated source already has verified/partial scan history + a saved tender.
        conn.exec_driver_sql(
            """
            INSERT INTO sources (key, name, region, url, status, detail) VALUES
              ('hpmscl', 'HPMSCL', 'himachal-pradesh', 'https://hptenders.gov.in/nicgep/app', 'manual_only', 'Legacy manual_only'),
              ('nhm-himachal', 'NHM HP', 'himachal-pradesh', 'https://nhm.hp.gov.in/tender', 'manual_only', 'Legacy manual_only'),
              ('gem', 'GeM All Bids', NULL, 'https://bidplus.gem.gov.in/all-bids', 'partial', 'Active scan history'),
              ('hscc', 'HSCC', NULL, 'http://hsccltd.co.in/tender.html', 'verified', 'Verified scan history')
            """
        )
        conn.exec_driver_sql(
            """
            INSERT INTO tenders (identity_namespace, official_id, title, source_key, url)
            VALUES ('gem', 'GEM/2026/B/9990001', 'ICU Ventilator', 'gem', 'https://bidplus.gem.gov.in/showbidDocument/1')
            """
        )

        # First seed migrates legacy manual_only statuses without touching active/verified rows or tenders.
        source_catalog.seed(raw)
        # Second seed is completely idempotent.
        source_catalog.seed(raw)

        statuses = dict(conn.execute(text("SELECT key, status FROM sources")).all())
        tender_count = conn.execute(text("SELECT count(*) FROM tenders")).scalar_one()

        # Verify no misleading manual_only statuses exist in seeded catalog.
        for key in EXPECTED_SHARED_PORTAL_SEEDS:
            assert statuses[key] == "covered_via_shared_portal", f"{key} should be covered_via_shared_portal"
        assert statuses["nhm-himachal"] == "interactive_handoff"
        assert statuses["defence-eproc"] == "interactive_handoff"
        assert "manual_only" not in statuses.values()

        # Active/verified scan statuses and tender history remain untouched.
        assert statuses["gem"] == "partial"
        assert statuses["hscc"] == "verified"
        assert tender_count == 1

        # Regional coverage_matrix access_limits does not misclassify covered_via_shared_portal / interactive_handoff.
        regional_matrix = read_matrix(conn)
        hp_rows = [r for r in regional_matrix["rows"] if r["region_key"] == "himachal-pradesh"]
        assert hp_rows
        for row in hp_rows:
            assert all("HPMSCL" not in limit for limit in row["access_limits"])
            assert all("HTTP 403 on robots.txt" not in limit for limit in row["access_limits"])
