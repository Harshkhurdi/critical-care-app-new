# Phase 11 — Continuous Automatic Verification Pipeline & Verification Workspace

**Repository:** `/Users/harshkhurdi/Documents/critical-app`  
**Workstream:** Phase 11 Workstream E (`p11-ws-e-auto-workflow`)  
**Date:** 2026-12-02 (IST)  
**Runtime Invariants Preserved:** Loopback ports `3010`/`8775`, `local_scan_schedule = off`, zero weakened verification gates, zero uncontrolled retry loops, zero Alembic schema breaks, zero `web/next.config.ts` route changes, Apple HIG top-nav UI + light/dark mode + mobile responsiveness preserved.

---

## 1. Continuous Automatic Verification Pipeline (Sections 7, 8, 15, 22)

### Automatic Scan-to-Verification Handoff (`backend/critical_app/scans_worker.py`)
- `finish_page()` invokes `queue_listing_verification()` inside the same database transaction whenever a `quick`, `deep`, `comprehensive`, or `reconcile` scan commits tender observations from an automatic source (`AUTOMATIC_SOURCES`).
- Newly discovered candidates are immediately queued for durable verification so they are never stranded waiting for a manual "Verify" click.
- **No duplicate work for resolved records:** When `changed.tender_id IS NULL` (no authentic official listing change or deadline extension), `queue_listing_verification()` explicitly skips:
  - Already-confirmed `outside_target` delivery records (`current_delivery_evidence.outside AND NOT unresolved`, no target region),
  - Already-confirmed `non_qualifying` BOQ records,
  - Terminal statuses (`closed`, `cancelled`, `withdrawn`) and exact expired deadlines,
  - Conflict / unresolved amendment holds (`auto_verification_conflict`, `pending_tender_legal_review`),
  - Permanently blocked/hold error codes (`CAPTCHA_REQUIRED`, `AUTH_REQUIRED`, `ACCESS_DENIED`, `ROBOTS_DISALLOWED`, `ROBOTS_UNVERIFIED`, `UNSUPPORTED_ROUTE`, `UNSUPPORTED_PAGE`, `MATERIAL_AMENDMENT_REVIEW`, `FIELD_CONFLICT`, `AMENDMENT_REVIEW`).
- **Safe reopening on authentic changes:** When an authentic official deadline extension, revised URL, or new linked notice arrives (`changed.tender_id IS NOT NULL`), a fresh `verify` job is safely queued even if the record was previously expired or outside scope.
- Soon-closing verified qualifying opportunities (`refresh.due`) continue to receive bounded `recheck_status` freshness checks without being suppressed by saved-document replays.

### Safe Queue Reconciliation (`reconcile_unverified_candidates` in `backend/critical_app/auto_verify.py`)
- `reconcile_unverified_candidates(conn=None, *, limit=100, dry_run=False)` detects and queues:
  1. **`reopened`**: records with an authentic official change (`verification_listing_changes.changed_at` or `source_observations.legal_change_at`) newer than any verification job.
  2. **`stranded`**: eligible non-excluded, non-`aiims-jammu` automatic-source records that never received a non-`reprocess_saved` verification job and do not already have a resolved disposition or active block.
  3. **`retryable`**: records whose latest non-`reprocess_saved` job ended in a transient error (`TIMEOUT`, `NETWORK_ERROR`, `RATE_LIMITED`, etc.) with fewer than `MAX_RETRY_ATTEMPTS = 3` attempts on an unblocked host.
- **Hard non-duplication guarantee:** Never creates duplicate jobs for already-resolved `verified_active`, `verified_upcoming`, `outside_target`, `non_qualifying`, `closed`/`cancelled`/`withdrawn`, expired, reverse auction (already checked), `human_review`, `buyer_clarification`, `external_blocked`, or retry-exhausted records.
- Respects global operator pause (`paused: True` → queues `0`).
- Called periodically (every 60s when idle) from the background verification loop in `scans_worker.py` and also invocable via `POST /verification/jobs` (`{"action": "reconcile_queue"}`).

---

## 2. Four-Tier Verification Priority Ordering

Both job enqueueing (`auto_verify.py`, `scans_worker.py`) and worker claiming (`auto_verify.claim()`) use the shared `priority_tier_sql()` helper:

| Tier | Label | Criteria |
| --- | --- | --- |
| **Priority 1** | `urgent` | Non-excluded, non-outside-target, non-terminal candidates closing within 7 days, OR records with fresh official listing changes / pending legal review, OR `recheck_status` / `recheck_corrigenda` jobs. |
| **Priority 2** | `potential_commercial` | Non-outside-target, non-terminal candidates with verified target region, confirmed critical-care equipment, open status, recent GeM ongoing listing, or discovered within the last 7 days. |
| **Priority 3** | `unresolved` | Remaining eligible unresolved candidates (e.g., unknown deadline/geography, not expired/terminal/outside). |
| **Priority 4** | `historical` | Expired/past-deadline, closed/cancelled/withdrawn, outside-target, or saved-document replay (`reprocess_saved`) jobs. |

In `claim()`, already-started multi-step jobs finish their remaining steps first (`started_at IS NULL`), followed by `priority_tier ASC`, earliest `deadline ASC NULLS LAST`, `not_before`, and `id`.

---

## 3. Explicit Error & Retry Classification

Every completed, partial, blocked, failed, or paused job returned by `GET /verification/jobs` carries an explicit `error_classification` computed by `classify_job_error()`:

| Classification | Trigger Conditions |
| --- | --- |
| `automatically_retryable` | Transient network/portal failures (`TIMEOUT`, `NETWORK_TIMEOUT`, `NETWORK_ERROR`, `RATE_LIMITED`, `TLS_VERIFICATION_FAILED`, `CONNECTION_ERROR`, `DNS_FAILURE`, `SOURCE_UNAVAILABLE`, `PERSISTENCE_ERROR`, `HTTP_ERROR`, `UNEXPECTED_RESPONSE`). |
| `recoverable_saved` | Document parsing/extraction errors (`DOCUMENT_ERROR`, `PARSE_ERROR`, `EXTRACTION_FAILED`, `ITEM_UNCONFIRMED`, `VERIFICATION_ERROR`) when a protected official original is already saved locally for replay without network requests. |
| `waiting_external` | External portal or access blocks (`CAPTCHA_REQUIRED`, `AUTH_REQUIRED`, `ACCESS_DENIED`, `ROBOTS_DISALLOWED`, `ROBOTS_UNVERIFIED`, `LOW_DISK_SPACE`, `UNSUPPORTED_ROUTE`, `UNSUPPORTED_PAGE`, `LISTING_UNCONFIRMED`, `EFFECTIVE_TIME_UNCONFIRMED`). |
| `buyer_clarification` | `MATERIAL_AMENDMENT_REVIEW` or contradictory amended technical/commercial terms requiring buyer clarification. |
| `human_action` | Operator review / conflict / amendment judgment (`FIELD_CONFLICT`, `AMENDMENT_REVIEW`, `AMENDMENT_DATE_UNVERIFIED`, `AMENDMENT_DEADLINE_UNVERIFIED`, `IDENTITY_MISMATCH`, `IDENTITY_UNCONFIRMED`, `DUPLICATE_REFERENCE`, `DEADLINE_UNVERIFIED`, `TERMINAL_STATUS_UNRESOLVED`, `RA_STAGE_UNVERIFIED`, `PAUSED`). |
| `final_disposition` | `state == "complete"`, `EXCLUDED`, `INSTITUTION_EXCLUDED`, `CANCELLED`, or finalized terminal/out-of-scope tenders. |

---

## 4. Verification Workspace Backend Controls (Section 14)

Extended existing `POST /verification/jobs` and `GET /verification/jobs` in `backend/critical_app/auto_verify.py` (zero `web/next.config.ts` changes required):

### Supported Actions on `POST /verification/jobs`
- **Batch verification scopes** (also selectable via optional `scope` field with `verify_eligible`):
  - `verify_all_eligible` / `verify_eligible`: all genuinely eligible non-excluded, non-terminal, non-outside-target, non-qualifying-excluded candidates.
  - `verify_target_candidates`: target-region or high-signal potential target candidates.
  - `verify_likely_active`: open / recent GeM ongoing future-dated candidates (excluding reverse auctions, conflicts, outside-target, non-qualifying).
  - `verify_deadline_unknown`: eligible records missing both exact deadline and deadline date.
  - `verify_recently_discovered`: eligible records first seen within the last 7 days.
  - `retry_eligible_failures` / `retry_failures`: bounded retry of unfinished transient failed stages (`< MAX_RETRY_ATTEMPTS = 3`, unblocked hosts only).
  - `reprocess_saved_documents` / `reprocess_saved`: zero-network replay of locally stored protected originals under current `PARSER_VERSION`.
  - `resume_incomplete`, `retry_incomplete`, `verify_closest`, `reconcile_queue`, and per-tender `verify`, `recheck_status`, `recheck_corrigenda`.
- **Durable queue controls** (persisted in `verification_source_cache` under `__control__:verification_queue` + `verification_jobs.error_code`):
  - `pause_verification`: durably pauses the queue (or a single `tender_id`), tags queued jobs `error_code = 'PAUSED'`, and causes `claim()` and `reconcile_unverified_candidates()` to halt claiming.
  - `resume_verification`: durably clears the pause state and releases `PAUSED` jobs back to `not_before = clock_timestamp()`.
  - `cancel_verification`: transitions `queued` and `running` jobs to `partial` with `error_code = 'CANCELLED'` and clears `lease_token`/`lease_until`, cleanly fencing any in-flight worker while preserving recorded stage checkpoints.

### Queue Summary on `GET /verification/jobs`
Preserves `counts` (`GROUP BY state`) and step structure for backward compatibility, and adds:
- `paused: bool`
- `summary`: `{pending, paused, eligible, running, completed, partial, blocked, failed, externally_blocked, human_review, buyer_clarification}`
- `error_classifications`: per-classification counts across returned jobs
- Per-job metadata: `priority_tier`, `priority_label`, `paused`, `error_classification`.

---

## 5. Dashboard & Verification Workspace UI Enhancements (Sections 10, 12, 13, 14)

- **`web/app/page.tsx`**:
  - Clarified `"Confirmed relevant"` → **`"Confirmed Equipment"`** with explicit denominator (`of N discovered · all regions`) and added **`"Target-Region Confirmed"`** (`of N confirmed equipment`).
  - Separated Overview KPIs into three clear, Apple HIG-consistent tiers:
    1. *Procurement Opportunities & Discovery* (`Discovered candidates`, `Confirmed Equipment`, `Verified active`, `Likely active`)
    2. *Verification Workload & Discovery Metrics* (`Awaiting verification`, `Target-Region Confirmed`, `Deadline unknown`, `Recently discovered`)
    3. *Resolved Inventory & Hold Dispositions* (clickable pills for `Outside Target Region`, `Non-qualifying`, `Reverse Auction`, `Human Review`, `External Evidence`, `Expired`, `Cancelled / Withdrawn`).
  - Uses defensive TypeScript fallbacks aligned with WS-B's finalized `overview.py` schema (`primary_disposition`, `dimensions`, `buckets`, `confirmed_equipment`, `target_region_confirmed`, `disposition_counts`).
  - Displays `primary_disposition` and the 5 independent dimensions (`equipment`, `geography`, `lifecycle`, `workflow`, `legal`) inside `TenderDetails` when present.
- **`web/app/tender-visibility.tsx`**:
  - Preserved all 10 existing status tab names and ordering (`All Discovered` → `Verified Active` first for keyboard navigation tests) while exposing the new Phase 11 filter tabs: `Outside Target Region`, `Non-qualifying`, `Reverse Auction`, `Human Review`, `Buyer Clarification`, and `External Evidence`.
- **`web/app/verification-jobs.tsx` & `web/app/tender-visibility.css`**:
  - Upgraded the Verification Jobs panel into the **Verification Workspace** with all real batch actions, live queue status badge, Pause / Resume / Cancel controls, queue summary KPI strip (`Pending`, `Eligible`, `Running`, `Completed`, `Failed`, `Paused`), hold/classification breakdown (`Externally blocked`, `Human review`, `Buyer clarification`, error classifications), and priority/classification badges per job.
  - Preserved all existing Playwright button labels and request contracts (`"Verify All Eligible Candidates"` → `action: "verify_eligible"`, single-tender controls, gap report link).

---

## 6. Verification & Regression Test Evidence

- **New regression test suite:** `backend/tests/test_auto_verify_pipeline.py` (7 tests covering Section 26 items 5–8, 13, 16, 20):
  1. `test_priority_ordering_claims_urgent_before_commercial_unresolved_historical`
  2. `test_reconcile_queues_stranded_and_reopened_never_duplicates_resolved`
  3. `test_scan_worker_skips_resolved_records_without_change_and_reopens_on_extension`
  4. `test_batch_scopes_and_pause_resume_cancel_controls`
  5. `test_explicit_error_classifications_and_queue_summary`
  6. `test_retry_eligible_failures_and_cancel_running_fencing`
  7. `test_reconcile_queue_endpoint_and_per_tender_pause_resume`
- **Existing backend regression suites verified:** `test_auto_verify.py`, `test_verification_job_monitor.py`, `test_phase3_recovery.py`, `test_scans.py` (63 existing + 7 new = **70 passed**, 0 failed).
- **Frontend typecheck:** `npm --prefix web run typecheck` (`tsc --noEmit`) passed with 0 errors.
