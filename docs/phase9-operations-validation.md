# Phase 9 Operations, Disaster Recovery, Performance & Workflow Validation

**Observed date:** 2 December 2026 (00:36–00:45 IST)  
**Canonical workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Production schedule invariant:** `local_scan_schedule = off` (verified via `/scans/schedule` and PostgreSQL; never enabled during validation)

---

## 1. Runtime Identity Indicator & Split-Brain Prevention (Section 19)

### Implementation
- Added `RuntimeIdentity` and `HealthResponse` to [`backend/critical_app/main.py`](../backend/critical_app/main.py) on `GET /health` with 7 credential-free fields:
  - `canonical_project_path`
  - `git_revision`
  - `backend_version` (`0.1.0`)
  - `alembic_revision` (`0037_hll_listing_verification`)
  - `parser_version` (`official-layout-12` at 00:40 IST; upgraded to `official-layout-13` by Workstream C at 09:55 IST)
  - `worker_identity` (active worker count & IDs within the 45-second heartbeat window)
  - `database_identity` (PostgreSQL version, database name, local port; zero credentials or raw DSNs)
- Added a collapsible **Runtime identity** disclosure and a **Copy Diagnostic Report** button to `SystemChecks` in [`web/app/page.tsx`](../web/app/page.tsx) (Overview, Settings, and Startup views), preserving the Apple HIG top-nav layout, light/dark modes, and mobile responsiveness without CSS redesign.

### Read-Only Inspection of `/Users/harshkhurdi/Desktop/critical-app`
Inspected strictly read-only on 2 December 2026:

| Dimension | `/Users/harshkhurdi/Documents/critical-app` (Canonical) | `/Users/harshkhurdi/Desktop/critical-app` (Legacy) |
| --- | --- | --- |
| Active processes (`uvicorn`, `scans_worker`, `next-server`, `postgres`) | All 4 services running from Documents | **0 processes** |
| Protected originals (`.runtime/documents`) | 535 files (`400,649,140` bytes) | 535 files (**0 Desktop-only hashes**) |
| Local backups (`.runtime/backups`) | 4 backups (24 Nov, 30 Nov, 1 Dec 13:15, 1 Dec 22:21) | 2 older backups (**0 Desktop-only backups**) |
| Docs & `.runtime` top-level files | Current Phase 8/9 state | **0 Desktop-only docs or runtime entries** |
| Symlinks / LaunchAgents / shell rc references | None pointing to Desktop | **0 active dependencies** |
| Disk footprint | `2.3 GiB` (`.runtime`) | `3.0 GiB` total |

**Archive assessment:** `/Users/harshkhurdi/Desktop/critical-app` contains **zero unique data, zero unique protected documents, zero unique backups, and zero active process or shell dependencies**. It can be safely archived or deleted by the user to eliminate split-brain risk and reclaim ~3.0 GiB of disk space.

---

## 2. End-to-End Disaster Recovery Restore Validation (Section 18)

### Isolated Restore Proof (`criticalcare-20261201T165122Z-98b25ccc.dump`)
- **Backup file:** `.runtime/backups/criticalcare-20261201T165122Z-98b25ccc.dump` (`4,198,637` bytes)
- **SHA-256 verification:** `8edb60dba177f266a1d1675ee44f254f55d73778fbd101c19edad4602fbb5efe` matched `.runtime/backup-receipts/8edb60dba177f266a1d1675ee44f254f55d73778fbd101c19edad4602fbb5efe`
- **Target database:** Isolated temporary database `criticalcare_restore_verify` in the local PG 18.6 cluster (`-p 55432`)
- **Restore command:** `pg_restore --no-owner --no-privileges --exit-on-error --dbname=criticalcare_restore_verify`
- **Restore result:** Exit code `0`, `0.66s` elapsed, `0` stderr warnings/errors
- **Alembic revision:** `0037_hll_listing_verification`
- **Preserved invariants:** `local_scan_schedule = off | quick`, `aiims-jammu` observations = `88`

| Object | Restored Count | Live Count | Match |
| --- | ---: | ---: | --- |
| `alembic_version` | 1 | 1 | Exact match |
| `sources` | 43 | 43 | Exact match |
| `tenders` | 258 | 258 | Exact match |
| `source_observations` | 5,605 | 5,605 | Exact match |
| `tender_documents` | 562 | 562 | Exact match |
| `document_files` | 535 | 535 | Exact match |
| `verification_jobs` | 1,483 | 1,483 | Exact match |
| `verification_steps` | 1,839 | 1,839 | Exact match |
| `verification_evidence` | 37,239 | 37,239 | Exact match |
| `manual_review_decisions` | 0 | 0 | Exact match |
| `scans` | 13 | 13 | Exact match |
| `scan_pages` | 802 | 802 | Exact match |
| `attachment_inspections` | 315 | 315 | Exact match |
| `attachment_page_checkpoints` | 655 | 655 | Exact match |
| `storage_settings` | 1 | 1 | Exact match |
| `local_scan_schedule` | 1 | 1 | Exact match |
| `local_backups` | 3 | 4 | Expected (4th row recorded post-snapshot) |
| `tender_submission_windows` | 1 | 1 | Exact match |
| `active_tenders` (view) | 12 | 12 | Exact match |
| `current_delivery_evidence` (view) | 243 | 243 | Exact match |
| `verified_equipment_destinations` (view) | 38 | 38 | Exact match |
| `pending_tender_legal_review` (view) | 34 | 34 | Exact match |

### Protected Document Archive Hash Validation
- Copied `.runtime/documents` to an isolated temporary directory (`/private/tmp/cc-restore-docs-*`, `0.65s` copy, `0.44s` full SHA-256 verification).
- **Result:** `535 / 535` protected originals matched exact byte length (`400,649,140` bytes) and SHA-256 digest (`0` missing, `0` corrupted, `0` orphaned files).
- **Cleanup:** Dropped `criticalcare_restore_verify` (`remaining = 0` in `pg_database`) and removed temporary document copy.

### Storage Safeguards & Reset Guard (Automated Isolated Tests)
Verified in [`backend/tests/test_restore_validation.py`](../backend/tests/test_restore_validation.py) and [`backend/tests/test_operations.py`](../backend/tests/test_operations.py):
- **Protected retention:** `clean_disposable()` never removes canonical originals under `documents/`, even when `original_budget_bytes` is exceeded.
- **Deduplication & pinning:** Duplicate cache files in `document-cache/` are reclaimed only when verified against the canonical original and unpinned; `PUT /storage/documents/{digest}/pin` protects pinned documents.
- **Low-disk guard:** `create_backup()` fails closed with HTTP `507` when free space falls below `max(15 GiB, 10% of disk)`.
- **Missing/corrupted original detection:** `create_backup("complete")` fails closed with HTTP `409` if any protected original is missing or hash-corrupted; `recover.recover()` reports exact missing counts.
- **Safe Scan Data Reset confirmation guard:** `reset_data.prepare()` rejects any phrase other than exact `RESET COLLECTED TENDER DATA` without writing a pending journal; interrupted resets resume idempotently.

---

## 3. Performance & Resource Instrumentation (Section 17)

### Per-Stage Processing Instrumentation (`processing_measurements`)
16 operational stages are instrumented via `measure()` / `measure_job()` in `processing_metrics.py` with bounded retention (30 days / 50,000 rows):
- Fast local stages: `consignee_extraction` (`0.01 ms` avg, 6,836 calls), `item_classification` (`0.13 ms` avg, 4,116 calls), `pagination` (`0.21 ms` avg), `deadline_verification` (`0.67 ms` avg), `geographic_verification` (`1.63 ms` avg), `listing_parsing` (`7.24 ms` avg), `database_persistence` (`18.72 ms` avg).
- I/O & OCR stages: `pdf_layout_and_consignee_extraction` (`701 ms` avg), `pdf_extraction` (`811 ms` avg), `corrigendum_verification` (`821 ms` avg), `document_retrieval` (`1,206 ms` avg), `source_request` (`1,486 ms` avg), `listing_fetch_and_parse` (`2,280 ms` avg), `legal_verification` (`2,500 ms` avg), `ocr` (`4,675 ms` avg, 164 calls).

### PostgreSQL `EXPLAIN (ANALYZE, BUFFERS)` on Hot Queries
| Query / View | Planning Time | Execution Time | Assessment |
| --- | ---: | ---: | --- |
| `attachment_inspections` monitor | 0.56 ms | **0.26 ms** | Optimal |
| `verification_evidence` by tender (`verification_fields` Bitmap Index Scan) | 1.00 ms | **0.28 ms** | Optimal |
| `tenders` search (`ILIKE`) | 1.62 ms | **0.29 ms** | Optimal |
| `verification_jobs` recent | 0.69 ms | **0.65 ms** | Optimal |
| `pending_tender_legal_review` view | 5.28 ms | **4.93 ms** | Optimal |
| `verified_equipment_destinations` view | 3.02 ms | **8.16 ms** | Optimal |
| `active_tenders` view | 11.43 ms | **16.87 ms** | Optimal |
| `current_delivery_evidence` view | 0.99 ms | **24.54 ms** | Optimal |

### Warm Loopback API Latencies & Local Resource Footprint
- **API median latency:** `/scans/schedule` (`1.4 ms`), `/health` (`2.6 ms`), `/verification/jobs` (`4.4 ms`), `/scans/latest` (`6.3 ms`), `/attachments` (`6.3 ms`), `/coverage/sources` (`31.2 ms`), `/storage` (`58.9 ms`), `/insights` (`68.3 ms`), `/overview` (`191.7 ms` for full `406 KiB` dashboard payload).
- **Memory (RSS):** `next-server` `89.2 MiB`, `uvicorn` `116.7 MiB`, `scans_worker` `85.4 MiB`, `postgres` main `16.4 MiB` (~`310 MiB` total local stack footprint).
- **Disk footprint:** `.runtime/` `2.3 GiB` total (`postgres` `505 MiB`, `documents` `383 MiB`, `backups` `358 MiB`).
- **Conclusion:** No query or memory bottleneck exists at current scale; no speculative schema or index modifications were introduced.

---

## 4. Worker Recovery (Section 16), Scheduling (Section 14), & CAPTCHA Continuation (Section 13)

### 10 Mandatory Worker Recovery Scenarios Mapping
| # | Scenario | Automated Test Coverage |
| --- | --- | --- |
| 1 | Mid-scan interruption & non-contiguous resume (e.g., 52/100 pages) | `tests/test_scans.py::test_full_52_of_100_and_noncontiguous_resume` |
| 2 | Worker crash, lease expiry, atomic rollback & fencing token protection | `tests/test_scans.py::test_atomic_rollback_and_crash_fencing`, `test_delayed_response_cannot_overwrite_a_new_host_owner` |
| 3 | Historical partial scan resume (exact missing pages only) | `tests/test_scans.py::test_historical_partial_scan_resumes_only_its_missing_page` |
| 4 | Pause / resume / cancel with portal cooldown preservation | `tests/test_scans.py::test_controls_modes_and_heartbeat`, `test_cancelled_response_still_protects_portal` |
| 5 | Source-level isolation on HTTP 429 / 5xx / CAPTCHA / permanent page error | `tests/test_scans.py::test_restrictions_and_independent_sources`, `test_permanent_page_error_does_not_strand_a_healthy_unvisited_page` |
| 6 | Verification job partial-stage retry (preserves completed stages) | `tests/test_phase3_recovery.py::test_retry_only_schedules_unfinished_transient_stages` |
| 7 | Attachment & spreadsheet mid-sheet durable checkpoint continuation | `tests/test_attachments.py::test_audit_inventory_provenance_and_durable_fenced_recovery`, `test_spreadsheet_attachment_durable_checkpoints_resume_13th_worksheet_and_boq_rows` |
| 8 | Scheduled scan overdue catch-up after restart & active-run deferral | `tests/test_scans.py::test_scheduled_slot_is_opt_in_atomic_and_waits_for_active_runs`, `test_weekly_local_slot_and_scheduled_deep_plan` |
| 9 | Interrupted offline reset & log-compression cleanup restartability | `tests/test_operations.py::test_two_backup_formats_restricted_restore_and_restartable_reset`, `tests/test_storage_lifecycle.py::test_cleanup_resumes_after_gzip_publication_and_preserves_unknown_bytes` |
| 10 | Stale worker heartbeat & expired lease reporting in `/health` | `tests/test_restore_validation.py::test_health_reports_stale_worker_and_expired_lease_recovery` |

### Scheduling (Section 14)
- API (`GET/PUT /scans/schedule`), worker catch-up (`enqueue_due_scan`), and UI (`web/app/scan-schedule.tsx`) are complete and verified in isolated tests (`test_scans.py`, `test_restore_validation.py`).
- Production `local_scan_schedule` remains strictly `off`.

### CAPTCHA Continuation (Section 13)
- **Fixture-tested & implemented:** CAPTCHA detection, portal hold (`scan_hosts.block_code`), durable checkpoint preservation, manual assistance queue (`GET /assistance`, `POST /assistance/{id}/actions` for defer/reopen/resolve), UI panel (`web/app/scan-assistance.tsx`), and standalone document import (`standalone_import.py`).
- **Awaiting permitted live validation:** Same-session automated worker continuation inside a human-verified browser session has not been demonstrated by any reviewed official procurement portal under its published access rules; manual official lookup + document import remains the sanctioned workflow.

---

## 5. Daily Workflow Audit (Section 15)
Audited in `web/app/page.tsx` and backend routers:
- **Action queue & closing windows:** Verified Active, Upcoming, Needs Review, Historical/Expired, and Cancelled tabs with live IST closing-window evaluation.
- **Tender details:** Full modal with evidence chronology, amendments, delivery geography, manual review controls, document upload/import, and safe official links.
- **Saved filters & search:** `SavedTenderView` persisted in `localStorage`, PostgreSQL full-text search (`/backend/tenders/search`) with automatic offline local-matching fallback, exact-reference mode, multi-category checkboxes, region/source/buyer/status/date filters.
- **Exports:** Formula-injection-safe CSV export (`exportCsv`) and backend Excel export (`/backend/tenders/export`).
- **Diagnostics:** `/health` `runtime_identity` + collapsible Runtime Identity panel + **Copy Diagnostic Report** button (added in Phase 9).
- **Offline access & security:** Loopback-only (`127.0.0.1`/`localhost`), `TrustedHostMiddleware`, loopback CORS, `local_mutation_guard` CSRF protection, `safeSource` URL scheme guard, symlink rejection across storage/backup/reset, and zero hosted model dependencies.
