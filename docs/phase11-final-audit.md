# CriticalCare Tender Intelligence — Phase 11 Independent Final Audit

**Audit Date:** 2 December 2026 (~21:34–21:41 IST)  
**Auditor:** Workstream F (`p11-final-auditor`, Independent Final Auditor — Gemini 4 Neon XHigh per `AGENTS.md`)  
**Canonical Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Audit Posture:** Strictly read-only against live services (`127.0.0.1:3010` / `8775`), PostgreSQL (`SET TRANSACTION READ ONLY` on every SQL transaction), disk originals, backup archives, and source code. Zero code, tests, database rows, or Desktop files were modified.

---

## Executive Verdict: **CONDITIONAL PASS**

All Phase 11 software, status-model, 216-cohort reconciliation, verification-gate integrity, document-recall, attachment-recovery, protected-original (`565/565` full SHA-256 verified), quiescence, and backup-integrity criteria in `/Users/harshkhurdi/Documents/critical-app` **PASS** with zero data-integrity or gate-weakening defects.

The audit is held at **CONDITIONAL PASS** due to **one unresolved host-level operational finding** in Checklist #1:
- **Condition for unconditional PASS:** Terminate the still-running legacy 4-service stack under `/Users/harshkhurdi/Desktop/critical-app` (`22` OS processes including PostgreSQL `PID 18170`, Next.js `PID 21260` on `127.0.0.1:3001`, FastAPI `PID 21266` on `127.0.0.1:8766`, and `scans_worker` `PID 21305`), and re-confirm `0` Desktop processes remain. `lsof` and `scan_workers` confirm the Desktop stack is isolated to its own socket/ports and did **not** contaminate the canonical Documents database or files, but it violates the explicit `0 Desktop processes` split-brain hygiene requirement.

---

## 1. Runtime, Ports & Split-Brain Audit — **CONDITIONAL (1 Operational Finding)**

### Canonical Documents Stack — PASS
All 4 canonical services are running cleanly from `/Users/harshkhurdi/Documents/critical-app` (started 2 Dec 21:31 IST):

| Service | PID | Working Directory / Data Dir | Listener / Endpoint | Status |
| --- | ---: | --- | --- | --- |
| Web (`next-server v16.4.6`) | `29388` | `/Users/harshkhurdi/Documents/critical-app/web` | `127.0.0.1:3010` | Running (`service_logs.py` `29387`) |
| Backend (`uvicorn`) | `29396` | `/Users/harshkhurdi/Documents/critical-app/backend` | `127.0.0.1:8775` | Running (`service_logs.py` `29395`) |
| PostgreSQL `18.6` | `29416` | `/Users/harshkhurdi/Documents/critical-app/.runtime/postgres` | Unix socket `.runtime/pg-socket` port `55432` | Running |
| Worker (`scans_worker`) | `29437` | `/Users/harshkhurdi/Documents/critical-app/backend` | DB worker `3f63a0f1-08e3-4033-bd3e-ae5312b52eb3` | Heartbeat `<5s` (`service_logs.py` `29436`) |

- **Legacy default ports `3000` / `8765`:** `0` listeners verified via `lsof -nP -iTCP:3000 -iTCP:8765 -sTCP:LISTEN`.
- **`GET http://127.0.0.1:3010/backend/health` (and direct `127.0.0.1:8775/health`):** HTTP `200`, `status="ready"`, **`10/10`** checks `ready`.
  - `canonical_project_path`: `/Users/harshkhurdi/Documents/critical-app`
  - `git_revision`: `bea8207`
  - `parser_version`: `official-layout-15`
  - `alembic_revision`: `0037_hll_listing_verification` (verified against PostgreSQL `alembic_version`)
  - `database_identity`: `postgresql 18.6 (Homebrew) db=criticalcare port=55432`
- **`local_scan_schedule`:** `frequency = 'off'` in PostgreSQL (`local_scan_schedule`) and `/overview` (`coverage.scan_schedule = "off"`).
- **`aiims-jammu` policy & observations:** Disabled in code and SQL (`source_requirements.py:228`, `overview.py:305`, `auto_verify.py`, `scans_worker.py`, `active_tenders` view `source_key <> 'aiims-jammu'`); all **`88`** rows in `source_observations` for `aiims-jammu` are preserved intact (`8` candidates routed cleanly to `external_blocked` with `source_disabled` badge).

### Split-Brain / Desktop Process Finding — FAIL (`0` Desktop processes required)
- **Observed:** A complete legacy 4-service stack from `/Users/harshkhurdi/Desktop/critical-app` (started 2 Dec 15:52–16:02 IST) is concurrently active (**22 OS processes**):
  - PostgreSQL `18.6` (`PID 18170` + 9 background daemons + 6 idle backends) on `/Users/harshkhurdi/Desktop/critical-app/.runtime/pg-socket/.s.PGSQL.55432`
  - Next.js `v16.4.6` (`PID 21260`) listening on **`127.0.0.1:3001`**
  - FastAPI `uvicorn` (`PID 21266`) listening on **`127.0.0.1:8766`** (responds `200 ready` without `runtime_identity`, confirming older code)
  - Background worker `scans_worker` (`PID 21305`) + log wrappers (`PIDs 21259, 21265, 21304`)
- **Containment confirmed:** `lsof` verifies all Desktop processes open only Desktop `.venv`, `.runtime`, and Unix socket paths; Documents PostgreSQL shows only `1` active worker (`3f63a0f1-...`). No cross-workspace writes occurred. Still, keeping a duplicate worker and live web/API pair running violates Checklist #1 and creates operational confusion.

---

## 2. Status Model, 216-Cohort Reconciliation & Gate Integrity — **PASS**

### Live `/overview` ↔ PostgreSQL Parity
`GET http://127.0.0.1:3010/backend/overview` and `GET http://127.0.0.1:8775/overview` return identical payloads (`282` total records = `281` discovered + `1` excluded duplicate `GEM/2026/B/8005002` on `aiims-rishikesh`), matching read-only PostgreSQL queries 1:1:

| Metric / Disposition | Expected | Live `/overview` | PostgreSQL | Result |
| --- | ---: | ---: | ---: | --- |
| `discovered` (non-excluded) / `excluded` | `281` / `1` | `281` / `1` | `281` / `1` (`282` total) | PASS |
| `sum(disposition_counts)` | `281` | `281` (13 mutually exclusive keys) | Matches non-excluded tenders | PASS |
| `verified_active` | `16` | `16` | `16` (`active_tenders` view) | PASS |
| `verified_upcoming` / `published_upcoming` | `0` / `1` | `0` / `1` (`2026_GMCC_148679_1`) | Confirmed | PASS |
| `likely_active` | `0` | `0` | Confirmed | PASS |
| `awaiting_verification` | `10` | `10` | Confirmed (`0` future qualifying bids) | PASS |
| `outside_target` (primary / total non-excl geo) | `172` / `215` | `172` | `215` outside (`48` target + `215` outside + `18` unknown = `281`) | PASS |
| `non_qualifying` | `3` | `3` | Confirmed (`8310386`, `8298167`, `8270646`) | PASS |
| `reverse_auction` | `7` | `7` | Confirmed | PASS |
| `human_review` / `buyer_clarification` / `external_blocked` | `12` / `1` / `8` | `12` / `1` / `8` | Confirmed (`8005002` GeM = `buyer_clarification`) | PASS |
| `expired` / `cancelled` | `50` / `1` | `50` / `1` | Confirmed (`7610104` SKIMS = `cancelled`) | PASS |
| Overlapping: `deadline_unknown` / `recently_discovered` | `16` / `69` | `16` / `69` | `69 == coverage.newly_discovered` | PASS |
| `confirmed_equipment` / `target_region_confirmed` | `221` / `38` | `221` / `38` | Confirmed | PASS |

### Key Verified-Active Spot Checks
- **`GEM/2026/B/8033864` (PGIMS Rohtak, Haryana — newly recovered):**
  - PostgreSQL & `/overview`: `deadline = 2026-12-04 09:00:00+05:30`, `deadline_verified = t`, `procurement_status = open`, `review_state = confirmed`, `auto_verification_conflict = f`, `material_review = false`.
  - Confirmed item: `Multipara Monitor - Low End (V2) (Q2)`, `PATIENT_MONITORS`, `qty = 10`.
  - Confirmed region: `haryana` (`automatically_verified = t`, Page 5 delivery address `124001,PGIMS, ROHTAK 124001 University of Health Sciences, Rohtak HARYANA`).
  - Live job `#1638` (`2026-12-02 21:26:44 IST`) recorded `ongoing_listing`, `listing_displayed_deadline = 2026-12-04T09:00:00+05:30`, and `gem_corrigendum_result = extension` from `viewCorrigendum/9889809` (pure date extension; `0` rows in `pending_tender_legal_review` and `pending_manual_amendment_reviews`).
  - *Minor display note (non-blocking):* `tenders.buyer` is empty/`null` in DB & `/overview` (the institution is populated under `consignee`/`institution`, while the completion report table displays Buyer as `PGIMS Rohtak`).
- **`GEM/2026/B/8315522` (HLL Lifecare Limited, Himachal Pradesh):**
  - PostgreSQL & `/overview`: `deadline = 2026-12-09 17:00:00+05:30`, `himachal-pradesh` verified (`KNH Shimla / CH Sunder Nagar / CH Nurpur / RH Una`), `material_review = false`.
  - Exactly **`9`** confirmed `tender_items` rows summing to **exact `164` devices** (`10` Defibrillators, `25` Infusion Pumps, `30` Syringe Pumps, `99` Patient Monitors across 6 rows).
  - Independent read of Page 22 (`SECTION E — LIST OF REQUIREMENTS`) of the protected ATC PDF (`76ec6932...`) confirms row 7 **`Central Monitoring System` (`qty = 6`)**, plus ECG Machine (`12`), Anesthesia Work Station (`7`), and Boyles Apparatus (`1`), are cleanly excluded.

### 216-Cohort CSV Reconciliation (`docs/phase11-cohort-216.csv`)
- File integrity: exact **`216` rows × `18` columns**, `216` unique `tender_id`s, `0` missing in live non-excluded tenders.
- Live primary-disposition distribution across the exact 216 cohort IDs sums to `216`:
  - `172` `outside_target`, `12` `human_review`, `10` `awaiting_verification`, `8` `external_blocked`, `7` `reverse_auction`, `3` `non_qualifying`, `1` `verified_active` (`8033864`), `1` `expired` (`8156522`), `1` `buyer_clarification` (`8005002`), `1` `published_upcoming` (`2026_GMCC_148679_1`).
- Verified all `10` remaining `awaiting_verification` rows: `4` historical May–Jun JKMSCL notices, `5` historical Jun–Oct AIIMS Rishikesh/Bilaspur mirrors, and `1` HLL MGPS notice (`HLL/CMO/HCD/NE-MGPS/HP/26-27, Dt. 27.11.2026`). Zero future qualifying tenders remain stranded.
- Verified `GEM/2026/B/8313379` (present in `cohort-216.csv` and previously the sole `likely_active=1`) and `GEM/2026/B/8289153` both have `outside = t, unresolved = f` in `current_delivery_evidence`.

### Verification-Gate Integrity & Recall Audit
Direct code review of `overview.py`, `auto_verify.py`, `scans_worker.py`, `document_extract.py`, `attachments.py`, `attachment_ocr.py`, `delivery_geography.py`, `migrations/versions/0037_hll_listing_verification.py`, `adapters/`, and the PostgreSQL `active_tenders` view definition confirms **no verification gates were weakened**:
1. **`active_tenders` SQL view & `overview.py`:** `verified_active` remains gated strictly by `active_tenders` (confirmed equipment + target delivery destination + verified future exact deadline + `open` status + fresh 7-day verification + zero pending legal/amendment review + non-RA + strict GTE corroboration + `source_key <> 'aiims-jammu'`). `outside_target` requires `NOT EXISTS current_tender_regions` and `outside AND NOT unresolved`. `non_qualifying_boq` fails closed across bid original and all BOQ attachments.
2. **`auto_verify.py` & `scans_worker.py`:** `reconcile_unverified_candidates` and `queue_listing_verification` exclude `aiims-jammu`, `excluded`, `outside_target`, `non_qualifying_boq`, and unresolved legal holds unless authentic listing changes or urgent refreshes occur. Material corrigenda (`extension_with_material_review`) continue to call `clear_unconfirmed_open()` and route to `MATERIAL_AMENDMENT_REVIEW`.
3. **`document_extract.py` (`official-layout-15`) & holdout verification:** Strict `re.fullmatch` + `QUALIFIERS` exclusion preserved; standalone `Central Monitoring System` remains rejected. Pure in-memory pytest run (`pytest -q tests/test_holdout_benchmark.py -k "not stage3"`) independently passed **`4/4`** (`13/13` frozen holdout recall, `0/23` FPs; `14/14` Phase 11 unseen positives, `0/23` hard-negative FPs).
4. **`attachments.py` & `attachment_ocr.py`:** `blank_page_confirmed` requires forensic `is_confirmed_blank_unread` (`native_characters == 0`, `extracted_characters == 0`, `interior_dark_fraction < NEAR_BLANK_INK_FRACTION`, zero deferred/other unread pages). Live `/backend/attachments` & PostgreSQL confirm `315` total, `314` extracted, `0` `ocr_required`, `275` informational, and `2` actionable (`8005002` material corrigendum, `7610134` restricted corrigendum). `GEM/2026/B/8015198` (`91e4abb5-...`) preserves all `11` page checkpoints (pages 1–10 `attachment-pdf-ocr-1` + page 4 `attachment-pdf-ocr-2` `near_blank_scan_no_readable_text`).
5. **`adapters/` & `0037_hll_listing_verification`:** All official adapters retain `check_robots()` enforcement; `0037` cleanly adds `hll_listing` to `verification_steps_kind_check` and listing-change clearance without relaxing any other legal hold. Scan `6079ca6c` preserves `251` completed, `7` deferred, and `21` failed NIC checkpoints (`251/279`).

---

## 3. Protected Originals, Quiescence & Backup Integrity — **PASS**

| Check | Expected | Independently Measured | Result |
| --- | --- | --- | --- |
| Protected originals count (DB vs Disk) | `565` | `565` in `document_files` == `565` in `.runtime/documents` (`0` missing, `0` extra) | PASS |
| Protected originals total size | `420,553,204` B | `420,553,204` B (`0` size mismatches, `0` zero-byte files) | PASS |
| Protected originals SHA-256 verification | All intact | **`565/565` files re-hashed with SHA-256: `0` mismatches** | PASS |
| Running / queued scans | `0` | `0` (`scans`: `9 completed`, `6 partial`) | PASS |
| Running / queued verification jobs | `0` | `0` (`verification_jobs`: `89 complete`, `1555 partial`, `2 blocked`) | PASS |
| Running / queued / pending attachments | `0` | `0` (`GET /backend/attachments`: `pending=0, queued=0, running=0`) | PASS |
| Quiescent backup file & size | `criticalcare-20261202T160238Z-aa93fa05.dump` (`5,437,514` B) | Exact match: `5,437,514` B (`.runtime/backups/` + `local_backups` table) | PASS |
| Quiescent backup SHA-256 | `7615b8df043f026d46104f0f2dad346cc6b13c993439184b13c4c36bb23a9215` | Exact match via `shasum -a 256` and `.runtime/backup-receipts/7615b8df...` | PASS |
| `pg_restore --list` | Clean pass | Exit code `0`, `249` TOC entries (`PG 18.6`, `CUSTOM` gzip archive) | PASS |

---

## Summary of Action Required to Clear Conditional Hold

1. **Required (Split-Brain Hygiene):** Stop all 4 legacy services running out of `/Users/harshkhurdi/Desktop/critical-app` (`PIDs 18170, 21260, 21266, 21305` and child/wrapper processes listening on `127.0.0.1:3001` and `127.0.0.1:8766`) and confirm `0` Desktop processes remain.
2. **Optional minor polish (non-blocking):** Populate `tenders.buyer` for `GEM/2026/B/8033864` on next scheduled document/listing refresh if desired (consignee/institution already displays PGIMS Rohtak, Haryana).
