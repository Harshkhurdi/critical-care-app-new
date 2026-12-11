# Phase 12 Workflow, Search & Operational Diagnostics (`exp-workflow-search-ops`)

**Timestamp:** 2026-12-06 ~04:20 IST  
**Scope:** Phases 17, 18, 19, 20, 21 (visibility/filtering), 23, 24 — Starvation-Free Verification Queueing, Fair Scan Pacing, Rich Search & Buyer Watchlist Visibility, Disposition Explanations, Schedule Visibility, and CAPTCHA Workflow Diagnostics.  
**Production Constraints Preserved:** `local_scan_schedule = off` in production PostgreSQL; loopback ports `3010`/`8775` preserved; Apple HIG top-nav UI, light/dark modes, mobile navigation, and all existing Playwright selectors preserved; zero git push.

---

## 1. Starvation-Free Priority Queue & Per-Source Re-Verification (Phase 17)

### `backend/critical_app/auto_verify.py`
- **Age-Based Anti-Starvation Promotion (`ANTI_STARVATION_PROMOTION_HOURS = 6`)**:
  - Updated `claim()` ordering so any queued job whose `created_at <= clock_timestamp() - interval '6 hours'` enters the promoted anti-starvation bucket ahead of continuous fresh Tier 1/2 bursts and drains strictly oldest-first (`j.created_at ASC`), preventing lower-priority Tier 3 (`unresolved`) and Tier 4 (`historical` / `reprocess_saved`) jobs—even those with `deadline IS NULL`—from being starved indefinitely.
  - Jobs younger than 6 hours retain exact 4-tier prioritization (`1: urgent` -> `2: potential_commercial` -> `3: unresolved` -> `4: historical`), and already-started jobs (`j.started_at IS NOT NULL`) continue finishing first.
  - `GET /verification/jobs` now exposes `starvation_promoted`, `effective_priority_tier`, `summary.starvation_promoted`, and `summary.anti_starvation_hours` for full queue transparency.
- **Per-Source Re-Verification (`verify_source` scope)**:
  - Added `"verify_source"` to `FULL_CHECK_ACTIONS`, `VerificationRequest.action`, `VerificationRequest.scope` (`"verify_source"` / `"source"`), and `VerificationRequest.source_key`.
  - Supports both `POST /verification/jobs {"action": "verify_source", "source_key": "<key>"}` and `{"action": "verify_eligible", "scope": "verify_source", "source_key": "<key>"}`.
  - Validates `source_key` against the `sources` table (`404` if unknown, `422` if omitted), strictly excludes `review_state='excluded'`, `closed`/`cancelled`/`withdrawn`, expired, `outside_target`, `non_qualifying_boq`, and user-disabled `aiims-jammu` (`eligible: 0, queued: 0`), while allowing re-verification of currently open/active/unresolved tenders for the selected source.

---

## 2. Fair Scan Source Pacing (Phase 18)

### `backend/critical_app/scans_worker.py`
- Audited and upgraded `claim_page()` source scheduling:
  1. Prefers sources that do **not** currently have another page in `status='running'`, preventing a multi-host source from occupying multiple concurrent worker slots ahead of idle sources.
  2. Runs untouched sources (`NULLS FIRST`) before any already-attempted source gets a second turn.
  3. Among attempted sources, orders by `max(greatest(q.last_attempt, coalesce(q.completed_at, q.last_attempt)))` plus a bounded degraded-source pacing penalty (`least(10, count(*) FILTER (WHERE q.status='failed')) * interval '30 seconds'`).
  4. Updated `fail_page()` to stamp `last_attempt=clock_timestamp()` on failure so slow timing-out requests advance the source's activity timestamp to failure completion rather than keeping a stale start time.
  5. Within the same source, preserves exact `p.page_number` ordering (so non-contiguous gap recovery remains intact).

---

## 3. Rich Search, Buyer Watchlist Filtering & Clear Disposition Explanations (Phases 20 & 21)

### `backend/critical_app/overview.py` & `backend/critical_app/main.py`
- **Rich `/tenders/search` (`search_tenders_rich`)**:
  - Wired `GET /tenders/search` in `main.py` ahead of `register_router` to execute `search_tenders_rich()` across:
    - Exact tender ID / verified reference (**strictly ranked first**)
    - Partial/substring tender ID (**ranked second**)
    - Titles, buyers, consignees, source names/keys, delivery regions, and equipment categories (`tsvector` + `pg_trgm` + token matching)
    - **Institution aliases** (dynamically integrated with `buyer_watchlist.WATCHLIST_BUYERS` plus built-in fallback `INSTITUTION_WATCHLIST`, supporting both standalone alias queries like `"PGIMS"` / `"AIIMS Kichha"` / `"SKIMS"` and combined cross-field queries like `"PGIMS defibrillator"`)
    - Equipment descriptions (`tender_items.description`, `tender_items.evidence`)
    - Official document text (`tender_documents` + `document_files.findings`, `verification_evidence`, `source_observations`)
    - Extracted child **BOQ attachment content** (`attachment_parents` -> `attachment_inspections` -> `document_files.findings`).
- **Watchlist Buyer Visibility & Per-Tender Disposition Explanations**:
  - Added optional backward-compatible fields `watchlist_buyer: str | None` and `disposition_explanation: str` to `Tender` in `overview.py` (strictly for search/visibility/triage; never weakens equipment, geography, or legal verification gates).
  - Every canonical tender now carries a deterministic one-sentence `disposition_explanation` clearly stating why it is included (`verified_active`, `verified_upcoming`), excluded (`excluded`, `cancelled`, `outside_target`, `non_qualifying`), held (`human_review`, `buyer_clarification`), or blocked (`external_blocked` including explicit `aiims-jammu` user-policy pause).
- **Frontend Visibility (`web/app/tender-visibility.tsx`, `web/app/page.tsx`)**:
  - Added `DispositionExplanation` component and `"watchlist"` scope in `tender-visibility.tsx`.
  - Updated `page.tsx` to preserve backend search rank order (exact ID first), added a **Watchlist buyer** filter inside the existing collapsible Filters panel (with backward-compatible saved-view hydration), and displayed `disposition_explanation` in `TenderDetails` and cleanly in `TenderTable` rows without modifying existing `TenderReasons` or tab selectors.

### Live Read-Only Search & Overview Benchmark (2026-12-06 ~04:20 IST, 299 canonical tenders)
| Query | Matches | Latency (ms) | Notes |
| --- | ---: | ---: | --- |
| `GEM/2026/B/8005002` | 2 | 237.2 | Exact canonical bid ranked #1 |
| `8005002` | 2 | 90.5 | Partial ID ranked #1 |
| `AIIMS Kichha` | 8 | 389.5 | Institution alias expansion (`buyer_watchlist.py`) |
| `PGIMS` | 3 | 258.6 | Alias expansion (`Pt. B.D. Sharma` / `UHSR` / `Rohtak`) |
| `HLL` | 15 | 223.5 | Buyer/source & alias match |
| `SKIMS` | 1 | 345.2 | Alias match (`Sher-i-Kashmir Institute`) |
| `syringe pump` | 39 | 97.3 | Multi-word equipment & BOQ search |
| `defibrillator vijaypur` | 1 | 95.8 | Cross-field equipment + institution match |
| `ventilator` | 95 | 107.3 | Full register + document match |

- Live `/overview`: `299` tenders, `74` matched to canonical watchlist buyers, `299 / 299` populated with non-empty `disposition_explanation`.

---

## 4. Schedule Visibility, CAPTCHA Workflow Clarity & Runtime Diagnostics (Phases 19, 23, 24)

### `backend/critical_app/main.py`, `web/app/scan-schedule.tsx`, `web/app/scan-workspace.tsx`, `web/app/page.tsx`
- **Enriched `/scans/schedule` & `scan-schedule.tsx`**:
  - Enriched both `GET /scans/schedule` and `PUT /scans/schedule` in `main.py` with:
    - `enabled` (`frequency != 'off'`), `next_scheduled_execution`, `last_execution` & `last_execution_at`, `last_successful_completion_at`, `last_successful_scheduled_completion_at`, `missed_executions`, `pending_scan_retries`, `pending_verification_retries`, `pending_retries`, `worker_available`, `active_workers`, and `worker_last_seen_at`.
  - Updated `web/app/scan-schedule.tsx` to display an explicit `Enabled` / `Disabled (Off)` badge and a structured `Schedule runtime diagnostics` readout while preserving all existing form controls.
  - **Verified Live Production State:** `frequency='off'`, `enabled=False`, `next_scheduled_execution=None`, `last_execution_at='2026-12-03T15:10:22+05:30'`, `last_successful_completion_at='2026-12-01T01:48:59+05:30'`, `missed_executions=0`, `pending_retries=2` (`2` scan / `0` verification), `worker_available=True` (`active_workers=1`).
- **Enriched `/assistance` & CAPTCHA UI Clarity**:
  - Enriched `GET /assistance` and `POST /assistance/{task_id}/actions` in `main.py` with `workflow_diagnostics` clearly separating:
    - `workflow_validation_status`: `"fixture_tested"`
    - `live_session_validation_status`: `"no_live_captcha_observed"` (live DB currently has `0` recorded CAPTCHA events) vs `"live_captcha_observed_manual_only"`
    - `session_continuation_supported`: `false` (manual portal solving + document import only)
    - `independent_source_isolation`: `true`, `healthy_sources_continue`: `true`, `blocked_captcha_hosts`, `completed_healthy_sources` (`15` in latest live scan).
  - Rendered `<AssistanceWorkflowDiagnostics />` in `web/app/page.tsx` (`#assistance`) and clarified independent healthy-source continuation on CAPTCHA-blocked rows in `web/app/scan-workspace.tsx`.

---

## 5. Changed & Created Files (Strict Ownership)

- `backend/critical_app/auto_verify.py` — anti-starvation aging (`6h`), `verify_source` scope, queue telemetry
- `backend/critical_app/scans_worker.py` — fair source page claiming + failure completion timestamping
- `backend/critical_app/overview.py` — `search_tenders_rich()`, watchlist buyer matching + alias expansion, `disposition_explanation`
- `backend/critical_app/main.py` — enriched `/tenders/search`, `/scans/schedule` (GET/PUT), and `/assistance` (GET/POST)
- `web/app/tender-visibility.tsx` — `DispositionExplanation` component, `"watchlist"` scope
- `web/app/page.tsx` — search ranking preservation, watchlist buyer filter, disposition explanations, `AssistanceWorkflowDiagnostics`
- `web/app/scan-schedule.tsx` — schedule enabled/disabled badge & runtime diagnostics readout
- `web/app/scan-workspace.tsx` — independent healthy-source continuation clarity for CAPTCHA-blocked sources
- `backend/tests/test_workflow_phase12.py` — created (6 comprehensive end-to-end regression tests)
- `docs/phase12-workflow-ops.md` — created (this report)

---

## 6. Verification Evidence

1. **Targeted Backend Pytest (`backend/tests/`):**
   - Command:
     ```bash
     cd backend && env -u LC_ALL -u LANG LC_ALL=C \
       PGHOST=/Users/harshkhurdi/Documents/critical-app/.runtime/pg-socket \
       PGPORT=55432 PGUSER=criticalcare \
       TEST_DATABASE_URL=postgresql+psycopg:///criticalcare_test \
       .venv/bin/python -m pytest -q \
       tests/test_workflow_phase12.py \
       tests/test_auto_verify_pipeline.py \
       tests/test_auto_verify.py \
       tests/test_scans.py \
       tests/test_status_classification.py \
       tests/test_restore_validation.py \
       tests/test_documents.py \
       tests/test_likely_active.py \
       tests/test_verification_job_monitor.py
     ```
   - Result: **`127 passed, 0 failed`** (`29.46s`).
2. **Frontend TypeScript Typecheck:**
   - Command: `export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH" && npm --prefix web run typecheck`
   - Result: **`0` errors** (exit code `0`).
3. **Production Schedule Safety Check:**
   - Verified `local_scan_schedule` remains `frequency='off'`, `next_due_at=None`, `last_enqueued_at=None`.
4. **Limitations / Integration Notes:**
   - The running backend/frontend services on ports `8775`/`3010` were not restarted by this worker (left to coordinator integration after all parallel workstreams complete).
   - Live browser Playwright E2E suite (`web/tests/*.spec.ts`) should be executed by the coordinator after restarting the local stack so all parallel workers' changes are validated together.
