# CriticalCare Tender Intelligence — Phase 9 Independent Final Audit

- **Audit Date & Window:** 2 December 2026, 10:03–10:15 IST (`Asia/Kolkata`)
- **Auditor Role:** Workstream F (`phase9-final-auditor`, Independent Final Auditor, `Gemini 4 Neon (XHigh)`)
- **Canonical Workspace Audited:** `/Users/harshkhurdi/Documents/critical-app`
- **Audit Mode:** Strictly read-only inspection (`PGOPTIONS="-c default_transaction_read_only=on"` + `BEGIN TRANSACTION READ ONLY` for all SQL; zero edits to code, tests, database rows, runtime state, or `/Users/harshkhurdi/Desktop/critical-app`)

---

## Executive Verdict: **CONDITIONAL PASS**

**Summary:** Every core Phase 9 engineering, legal-verification, extraction, geography, storage-integrity, split-brain-prevention, and security invariant **PASSED** independent verification with **zero weakened verification gates**, **zero Desktop processes**, **10/10 ready `/health` checks** with credential-free `runtime_identity`, **535/535 baseline protected originals (`400,649,140` bytes) SHA-256 verified intact**, exact **`GEM/2026/B/8315522`** (`164` devices, `6` central monitoring stations excluded) and **`GEM/2026/B/8005002`** (canonical `06b85426` keeping `material_review=true` + both amendment holds; mirror `c8dc6aae` excluded with `0` deletions) fidelity, **`local_scan_schedule = off`**, and **`aiims-jammu` disabled (`88` observations, `0` scan pages)**.

An unconditional **PASS** is withheld solely because of **one High operational-quiescence finding** (plus **one Medium** and **four Low** documentation/hygiene findings):

1. **Unaccounted in-flight `comprehensive` scan (`6079ca6c-7948-4363-a80c-419552d85794`) started at `2026-12-02 10:00:56 IST`** (via Next.js proxy `POST /scans` right before the `10:01:01` restart) resumed under `scans_worker` and was **actively running during the `10:02:35 IST` post-Phase-9 backup and throughout this audit**. As a result:
   - The post-Phase-9 dump (`criticalcare-20261202T043235Z-0f53334a.dump`) passes SHA-256 and `pg_restore --list` integrity checks, **but captures an in-flight `running` scan (`125` pages: `95` pending, `1` running) and `8` active verification jobs (`7` queued, `1` running)** rather than a quiescent database.
   - Between `10:04:10` and `10:13:54 IST`, the running scan mutated live PostgreSQL and `/overview` away from the frozen snapshot reported in `docs/phase9-completion-report.md` (`expired: 44 → 43` via HLL parser-schema re-observation of `GEM/2026/B/8263130`; `discovered: 257 → 264`; `unverified geo: 19 → 25`; `document_files: 535 → 538`; `verification_jobs: 27–32 queued`). Live PostgreSQL and `/overview` remain in exact 1:1 parity with each other at every instant, and **zero** protected Phase 9 invariants were broken.

### Conditions to Convert to Unconditional PASS
1. Allow scan `6079ca6c-7948-4363-a80c-419552d85794` and its queued verification jobs (`1521`, `1534`, etc.) to complete (or cleanly cancel/drain them) until `scans` has `0` `running` rows and `verification_jobs` has `0` `queued`/`running` rows.
2. Capture a fresh quiescent database backup (and optionally verify an isolated `pg_restore` on that final backup), confirming `0` running scans and `0` active verification jobs inside the dump.
3. Reconcile the minor documentation discrepancies noted in §6 (`docs/phase9-completion-report.md` §1/§3 counts & backup ID, `docs/phase9-operations-validation.md` stale `official-layout-12` reference, and `docs/final-requirements-matrix.md` `aiims-jammu` status label).

---

## 1. Runtime & Split-Brain Verification — **PASS**

### Live Process & Port Binding Audit (`ps aux`, `lsof`)
All application processes run exclusively from `/Users/harshkhurdi/Documents/critical-app` on loopback / private Unix socket only:

| Service | PID | Started (IST) | Verified CWD (`lsof -d cwd`) | Listener / Binding |
| --- | ---: | --- | --- | --- |
| `next-server (v16.4.6)` | `2454` | `2026-12-02 10:01:01` | `/Users/harshkhurdi/Documents/critical-app/web` | `TCP 127.0.0.1:3000 (LISTEN)` (`HTTP 200`, `17,425` B) |
| `uvicorn` (`critical_app.main:app`) | `2462` | `2026-12-02 10:01:01` | `/Users/harshkhurdi/Documents/critical-app/backend` | `TCP 127.0.0.1:8765 (LISTEN)` |
| `scans_worker` | `2507` | `2026-12-02 10:01:03` | `/Users/harshkhurdi/Documents/critical-app/backend` | Local PostgreSQL worker |
| `postgres` (`18.6 Homebrew`) | `2483` | `2026-12-02 10:01:03` | `/Users/harshkhurdi/Documents/critical-app/.runtime/postgres` | Unix socket only (`-h '' -p 55432 -k .../pg-socket`, `0700`, no TCP listener) |
| `service_logs.py` wrappers | `2453`, `2461`, `2506` | `2026-12-02 10:01:01–03` | `/Users/harshkhurdi/Documents/critical-app/{web,backend}` | `.runtime/{web,backend,worker}.log` |

- **Legacy Desktop split-brain check:** `ps aux | grep Desktop/critical-app` and `lsof | grep /Desktop/critical-app` both returned **0 processes and 0 open file handles**.

### `/health` & Credential-Free `runtime_identity` Verification
Verified identically on both direct backend (`GET http://127.0.0.1:8765/health`) and Next.js proxy (`GET http://127.0.0.1:3000/backend/health`):
- **HTTP Status:** `200 OK`
- **Overall Status:** `"ready"` (**10 / 10 checks `"ready"`**: Python backend, Configuration, PostgreSQL `18.6 (Homebrew)`, Database schema, Source registry `43 saved procurement sources`, Background workers `1 scan worker(s)`, Interrupted scan recovery `0 expired lease(s)`, CAPTCHA assistance `0 outstanding task(s)`, Document processing, Local OCR).
- **`runtime_identity` (7 fields, strictly credential-free — zero passwords, users, tokens, or raw DSNs):**
  - `canonical_project_path`: `"/Users/harshkhurdi/Documents/critical-app"`
  - `git_revision`: `"bea8207"`
  - `backend_version`: `"0.1.0"`
  - `alembic_revision`: `"0037_hll_listing_verification"` *(independently confirmed in `alembic_version` table)*
  - `parser_version`: `"official-layout-13"`
  - `worker_identity`: `"1 active (b371c881-d22c-4f5f-87b9-82fa777ac6e8)"`
  - `database_identity`: `"postgresql 18.6 (Homebrew) db=criticalcare port=55432"`
- **UI & Runtime Check:** Verified collapsible `Runtime identity` `<details>` block and `Copy Diagnostic Report` button in [`web/app/page.tsx`](../web/app/page.tsx); verified zero hosted AI SDKs or API keys in application runtime.

---

## 2. Database & API Parity + Invariants (READ-ONLY SQL)

All SQL executed with `PGOPTIONS="-c default_transaction_read_only=on"` and `BEGIN TRANSACTION READ ONLY;` (`SHOW transaction_read_only = on`).

### 2.1 Overview / PostgreSQL Parity & In-Flight Scan Reconciliation

| Metric | Checklist / Report Snapshot (10:02 IST) | Pre-Scan 258 Cohort in PG & `10:02:35` Dump | Live PG & `/overview` at `10:04:04 IST` | Live PG & `/overview` at `10:13:54 IST` | Verdict & Exact Cause |
| --- | ---: | ---: | ---: | ---: | --- |
| Total `tenders` rows | 258 | **258** | 258 | **265** (+7 GeM) | Live PG = `/overview` (1:1); +7 from running scan `6079ca6c` |
| `discovered` (non-excluded) | 257 | **257** | 257 | **264** | Exact pre-scan match; +7 from `6079ca6c` |
| `excluded` | 1 | **1** | 1 | **1** | **PASS** (`c8dc6aae`) |
| `verified_active` / `active_tenders` | 12 | **12** | 12 | **12** | **PASS** (12/12 fresh 1–2 Dec; closing windows `0/0/2/9`) |
| `likely_active` | 4 | **4** | 4 | **4** | **PASS** (`8090611` resolved `outside_target`) |
| `published_upcoming` / `verified_upcoming` | 1 / 0 | **1 / 0** | 1 / 0 | **1 / 0** | **PASS** (`2026_GMCC_148679_1`) |
| `expired` | 44 | **44** *(at 10:02:35)* | **43** *(at 10:04:13)* | **43** | **DRIFT EXPLAINED** — `8263130` got synthetic `listing_change` at `10:04:10.687` (§2.2) |
| `cancelled` | 1 | **1** | 1 | **1** | **PASS** (`GEM/2026/B/7610104`, SKIMS Soura) |
| Geography `{verified, outside_target, unverified}` | `{46, 193, 19}` | **`{46, 193, 19}`** | `{46, 193, 19}` | `{46, 194, 25}` | **PASS** on pre-scan 258 cohort; +1 outside / +6 unverified from 7 new GeM tenders |
| `local_scan_schedule` | `off` | **`off`** | `off` | **`off`** | **PASS** (`frequency='off'`, `next_due_at=NULL`) |
| `aiims-jammu` | disabled / `88` obs / `0` pages | **`user_disabled` / `88` / `0`** | `user_disabled` / `88` / `0` | **`user_disabled` / `88` / `0`** | **PASS** (zero crawl pages even during running scan `6079ca6c`) |
| Attachment inventory | `315` (`38` proc / `277` manual / `0` capped) | **`315` (`38` / `277` / `0`)** | `315` (`38` / `277` / `0`) | **`315` (`38` / `277` / `0`)** | **PASS** (`15` `tender_updated` + `22` `shared_document_review` + `1` `verification_queued`) |
| Source requirements (`/coverage/sources`) | `82` (`9/14/23/25/9/1/1`) | **`82` (`9/14/23/25/9/1/1`)** | `82` (`9/14/23/25/9/1/1`) | **`82` (`9/14/23/25/9/1/1`)** | **PASS** (exact match across all 82 rows / 43 registered sources) |

### 2.2 Forensic Explanation of `expired = 43` vs `44` and Running Scan `6079ca6c`
1. `.runtime/backend.log` line `4854` records `127.0.0.1:0 - "POST /scans HTTP/1.1" 200 OK` (Next.js proxy) at **`2026-12-02 10:00:56.079863+05:30`**, creating `comprehensive` scan `6079ca6c-7948-4363-a80c-419552d85794` (`status = 'running'`) immediately before uvicorn PID `1996` shut down during restart (`10:01:01`).
2. Upon restart (`10:01:03`), `scans_worker` PID `2507` resumed `6079ca6c` across all 23 supported portals (failing closed on the 7 NIC portals redirecting to `Announcement.html` and `jk-etenders` timeout; completing `hll` pages 1–6, `aiims-bilaspur`, `skims`, `icmr`, etc., and running through GeM pages).
3. At **`10:04:10.687284+05:30`**, `6079ca6c` fetched HLL page 5 (`https://www.lifecarehll.com/tender/index/p/5`) and re-observed already-expired `GEM/2026/B/8263130` (`e9443a28-baac-4b5d-a057-98bbebc2bb15`, `deadline = 2026-11-25 14:00:00+05:30`, `procurement_status = 'open'`). Although HLL's source text (`listed_end_date_text = "25-11-2026 02:00 PM"`) did **not** change, the Phase 9 `hll.py` parser added structured fields (`listed_closing`, `listed_end_date`, `listed_start_date`) to the observation JSON, producing a new `content_hash` and setting `listing_change_pending = true`. Because [`overview.py`](../backend/critical_app/overview.py#L179-L184) requires `not listing_change_pending` for `expired`, `8263130` moved out of `expired` (`44 → 43`) and queued verification job `1534`.
4. Between `10:04:52` and `10:13:54`, `6079ca6c` discovered 7 additional GeM tenders (`GEM/2026/B/8332182`, `GEM/2026/R/780627`, `GEM/2026/B/8331601`, `GEM/2026/B/8332115`, `GEM/2026/B/8232619`, `GEM/2026/B/8318265`, plus 1 additional row), queued 30+ verification jobs (`1513` onward), and saved 3 new PDFs (`document_files: 535 → 538`).

### 2.3 Key Tender Invariants — **PASS**

#### `GEM/2026/B/8315522` (`c08858cf-4006-4757-84ef-7522a243a50b`) — **PASS**
Independently verified across PostgreSQL `tender_items`, `current_tender_regions`, `active_tenders`, live `/overview`, AND directly against Page 22 (Section E, *List of Requirements*) of the protected original HLL ATC PDF on disk (`76ec6932eccc5be9018d5ac07cf63bf4eb4bd2048d1cf114e20a7183b0a7015a`, 74 pages, `parser_version = official-layout-13`):

| Category | Confirmed DB Rows (`tender_items`) | Exact PDF Section E Rows (Page 22) | Verified Qty |
| --- | ---: | --- | ---: |
| `DEFIBRILLATORS` | 1 | Row 2: Defibrillator (`10`) | **10** |
| `INFUSION_PUMPS` | 2 | Row 1: Infusion Pump (`25`) + Row 11: Syringe Pump (`30`) | **55** (`25 + 30`) |
| `PATIENT_MONITORS` | 6 | Rows 4 (`21`), 5 (`12`), 6 (`17`), 8 (`35`), 9 (`9`), 10 (`5`) | **99** |
| **Total Qualifying** | **9** | **9 qualifying rows** | **164** |
| **Excluded Non-Qualifying** | **0 in DB** | **Row 7: Central Monitoring System (`6`)**, Row 3: ECG Machine (`12`), Row 12: Anesthesia Workstation (`7`), Row 13: Boyles Apparatus (`1`) | **6 central stations excluded** |

- Delivery region verified as `himachal-pradesh` (`KNH Shimla`, `CH Sunder Nagar`, `CH Nurpur`, `RH Una`), `deadline = 2026-12-09 17:00:00+05:30`, `buckets = ["discovered", "verified_active"]`, `material_review = false`, `quantity = 164`.

#### `GEM/2026/B/8005002` Consolidation & Legal Holds — **PASS**
- **Canonical GeM record (`06b85426-f8fe-42a7-a892-1bf8f4eb7059`):**
  - `review_state = 'confirmed'`, `procurement_status = 'unknown'`, `deadline = '2026-12-07 11:00:00+05:30'`, `deadline_verified = true`, `auto_verification_conflict = false`, `confirmed_category_keys = ['INFUSION_PUMPS']`, `quantity = 109` (`Syringe Infusion Pump (Q2)`), `region_keys = ['uttarakhand']` (`263148, AIIMS Kichha`).
  - Live `/overview`: `material_review = true`, `deadline_verification = "exact"`, `buckets = ["discovered", "awaiting_verification"]` (NOT in `active_tenders`).
  - `pending_tender_legal_review`: **both** amendment holds preserved (`https://bidplus.gem.gov.in/bidding/bid/viewCorrigendum/9856752` observed `2026-12-02 09:55:03 IST` and `https://aiimsrishikesh.edu.in/images/upload_documents/GeM-Bidding-Corr-9856752-3.pdf` observed `2026-11-25 10:11:12 IST`).
- **Redundant AIIMS Rishikesh mirror (`c8dc6aae-7a2c-4072-bc47-419d35d12784`):**
  - `review_state = 'excluded'`, `buckets = ["excluded"]`, `review_under = "06b85426-f8fe-42a7-a892-1bf8f4eb7059"`.
  - Audited via `manual_review_decisions` row `#1` (`decision = 'exclude'`, `created_at = 2026-12-02 09:55:10.209115+05:30`).
  - **Zero deletions verified:** `2` `source_observations`, `6` `tender_documents`, `159` `verification_evidence`, `7` `verification_jobs`, and `1` `tender_items` row all remain intact.

#### Geography Resolution Spot-Check (`JKMSCL` & `GEM/2026/B/8090611`) — **PASS**
- `JKMSCL/Criticalcare/2025-26/New/02` (`200` units), `New/03` (`300` units), and `New/06` (`100` units): all 3 verified `jammu-and-kashmir` (`600` total devices).
- `GEM/2026/B/8090611` (`abb8f495-f434-45f2-99e0-d39977ffa9b3`): Job `1498` recorded `82` `delivery_address`, `82` `delivery_outside` (`1` distinct state: `Gujarat`), `81` `delivery_pin_code` (excluding typo PIN `381012`, resolved via explicit `Gandhinagar` district), and `0` `delivery_unresolved`; `current_delivery_evidence = (outside=t, unresolved=f)`.

### 2.4 Verification Gate Integrity Audit (`git diff` Line-by-Line) — **PASS (0 Weakened Gates)**
Reviewed complete `git diff` across all modified verification, extraction, geography, attachment, and adapter modules:

- **[`backend/critical_app/auto_verify.py`](../backend/critical_app/auto_verify.py):** Adds `hll_listing` parity with `bilaspur_listing`/`rishikesh_listing` (backed by Alembic `0037_hll_listing_verification`). In `process_listing` (`extension_with_material_review`), clears `auto_verification_conflict` **only** if no other unresolved conflict exists in `verification_evidence` and `not tender["manual_legal"]`, while still executing `clear_unconfirmed_open(conn, tender)` (`procurement_status = 'unknown'`), recording `gem_corrigendum_pending`, and returning `("partial", "MATERIAL_AMENDMENT_REVIEW", ...)`. No gate weakened.
- **[`backend/critical_app/auto_verify_evidence.py`](../backend/critical_app/auto_verify_evidence.py):** Adds null-safe `.get()` guards fixing `KeyError: 'location'` while preserving publication-date validation and `MATERIAL_AMENDMENT_REVIEW` holds. No gate weakened.
- **[`backend/critical_app/auto_verify_sources.py`](../backend/critical_app/auto_verify_sources.py):** Adds `hll_listing` verification with strict `first_party_url` validation, `check_robots()`, `has_captcha()` fail-closed checks, and `unreviewed_related_count` accounting. No gate weakened.
- **[`backend/critical_app/delivery_geography.py`](../backend/critical_app/delivery_geography.py):** Adds `Andaman & Nicobar` state aliases, `Gandhinagar` to `DISTRICTS["Gujarat"]`, `190011` (`SKIMS Soura`) to `INSTITUTIONS_BY_DELIVERY_PIN`, and 61 verified official PINs (backed by India Post / `.nic.in` / `.gov.in` citations). Buyer typo PIN `381012` is **not** added; ambiguous `Una` is **not** added to Gujarat `DISTRICTS`; no buyer-address fallback introduced. No gate weakened.
- **[`backend/critical_app/document_extract.py`](../backend/critical_app/document_extract.py):** Bumps `PARSER_VERSION` to `official-layout-13` and bounded extraction limits (`MAX_TEXT`: `160,000 → 250,000`, `MAX_PAGES`: `100 → 120`, cap notes still emitted). Adds fail-closed `sheet_coverage` manifest + resumable checkpoints. Single-item cover binding requires `len(items) == len(destinations) == 1` with non-null quantity and non-service equipment; `SCC_DELIVERY_DESTINATION` fires only when `not destinations` and `len(clauses) == 1` on exact `"The delivery shall be made at ..."` clause. No gate weakened.
- **[`backend/critical_app/attachments.py`](../backend/critical_app/attachments.py):** `resolve_exact_attachment_duplicates()` expands cross-role deduplication strictly within `('product_specification','buyer_terms','boq_document')` (explicitly excluding `corrigendum` and `boq_line_items`), still enforcing identical SHA-256 `digest`, identical `kind`, identical official parent-tender `scope`, `t.source_key <> 'aiims-jammu'`, `t.review_state <> 'excluded'`, and intact on-disk original bytes. `finish_extraction()` strengthens `requires_review` to fail closed whenever `not sheet_coverage.get("complete", True)`. No gate weakened.
- **[`backend/critical_app/adapters/`](../backend/critical_app/adapters/):**
  - `gem.py` & `public_http.py`: Bounded backoff retries (`0.3–1.5s`) apply strictly to transient `RemoteDisconnected`/`ConnectionResetError` on repeatable requests; `REDIRECT_DISALLOWED` (including improved `Announcement.html` maintenance messaging), `TLS_VERIFICATION_FAILED`, `CAPTCHA_REQUIRED`, `RATE_LIMITED`, and `check_robots()` all remain fail-closed.
  - `listings.py`: **Strengthens** precision via `NON_DEVICE_PHRASES` exclusion (standalone central monitoring stations, pads, tubing, simulators, vet/fetal/computer monitors, industrial ventilators) while adding `volumetric` pump discovery, `infusion_pump_subtype()`, and `aiims-rishikesh`/`skims` GeM canonical lookup without merging conflicting unverified Rishikesh mirrors.
  - `hll.py`, `punjab_institutions.py`, `skims.py`, `nic_organisations.py`: Respect `robots.txt` and strict URL path validation (`tenders.gmcpatiala.edu.in` keeps `kind == "pdf"` for primary candidate promotion; `nhm-punjab` allows only `\xa0` alongside printable chars while rejecting `%`, `\`, `#`, `?`, control chars; `skims.py` permits `1..20` rows only on `ordinal == total_pages`). No gate weakened.

---

## 3. Storage & Backup Integrity — **PASS (with Quiescence Caveat)**

### Protected Original Documents (`.runtime/documents/`)
- **Pre-backup baseline (`added_at < 2026-12-02 10:02:36+05:30`):** All **`535 / 535`** protected originals (**`400,649,140` bytes**) exist intact on disk and passed **100% full byte-for-byte SHA-256 verification** against `document_files` (`0` missing, `0` zero-byte, `0` size mismatches, `0` SHA-256 mismatches).
- *(Note: 3 additional newly downloaded documents from post-`10:02:35` verification jobs brought live `document_files` to `538` by `10:13:54 IST` without affecting any baseline original.)*

### Post-Phase-9 Backup (`criticalcare-20261202T043235Z-0f53334a.dump`)
- **Path:** `.runtime/backups/criticalcare-20261202T043235Z-0f53334a.dump`
- **File size:** **`4,369,782` bytes** (exact match to checklist & `local_backups` row `0f53334a-9a31-4c80-8ae0-be1fe6b8a6d5`).
- **SHA-256:** **`4321679dbefce729ba17f32b76421468ffced9c00bc5e8ba106bf9a2ad8fecbf`** (exact match to checklist AND receipt `.runtime/backup-receipts/4321679dbefce729ba17f32b76421468ffced9c00bc5e8ba106bf9a2ad8fecbf`).
- **`pg_restore --list`:** Passed cleanly (exit code `0`, `249` TOC entries, `38` `TABLE DATA` entries matching all `38` public tables, PostgreSQL `18.6 (Homebrew)` custom gzip format).
- **In-memory read-only data check (`pg_restore -f - --data-only`):** Confirmed `tenders = 258` (`review: 56`, `confirmed: 201`, `excluded: 1`), `document_files = 535`, `manual_review_decisions = 1`, `local_scan_schedule = 1` (`off`), `attachment_inspections = 315`.
- **Quiescence caveat (High Finding #1):** Inside this dump, `scans` row `6079ca6c-7948-4363-a80c-419552d85794` has `status = 'running'` (`125` `scan_pages`: `95 pending`, `1 running`, `17 completed`, `12 failed`), and `verification_jobs` contains `7 queued` + `1 running` jobs. Restoring this dump would wake up an unfinished comprehensive scan upon starting `scans_worker`.

---

## 4. Git Hygiene Check — **PASS**

- `.gitignore` excludes `.runtime/`, `.env`, `.env.*`, `.venv/`, `__pycache__/`, `.pytest_cache/`, `node_modules/`, `.next/`, `next-env.d.ts`, `*.tsbuildinfo`, and `.DS_Store`.
- `git ls-files` and `git ls-files --others --exclude-standard` confirmed:
  - **0** secrets, `.env` files, private keys, or credentialed PostgreSQL DSNs tracked or untracked-unignored.
  - **0** `.runtime/` files, database dumps (`.dump`, `.tar.gz`), or protected documents tracked or untracked-unignored.
  - **0** tracked files exceeding `500 KB`.
  - All 10 untracked non-ignored files are legitimate Phase 9 artifacts (`backend/critical_app/phase9_source_audit.json`, `backend/migrations/versions/0037_hll_listing_verification.py`, 3 new test files, and 5 Phase 9 docs).
- *(Low observation: 47 tracked modified files + 10 untracked files are currently uncommitted above `bea8207`.)*

---

## 5. Phase 9 Documentation & Claims Spot-Check

Spot-checked all 6 required reports against live code, APIs, and read-only PostgreSQL:

| Document | Honesty & Core Accuracy | Verified Discrepancies / Notes |
| --- | --- | --- |
| [`docs/phase9-completion-report.md`](phase9-completion-report.md) | 12 Verified Active tenders, attachment totals (`315`/`38`/`277`/`0` capped), `82` source counts (`9/14/23/25/9/1/1`), benchmark metrics, and `535` baseline originals all match DB/code. No false 100% real-world coverage claims. | **High:** §3 claims no broad multi-source scan was triggered, and §1 presents `discovered=257`, `expired=44`, `unverified=19` as steady live state, whereas `comprehensive` scan `6079ca6c` started at `10:00:56` and actively mutated live DB counts (`257→264`, `44→43`, `19→25`, `535→538`). **Medium:** §1 Engineering table implies full `pg_restore` was run on the post-Phase-9 state without noting it was executed on the 1 Dec `98b25ccc` dump (`phase9-operations-validation.md` §2). |
| [`docs/phase9-evidence-resolution.md`](phase9-evidence-resolution.md) | Accurate and thorough: `12→13→11→12` reconciliation, 5→4 `likely_active` analysis, `7942368` GTE 4-step chronology, `2026_GMCC_148679_1` maintenance, `8005002` consolidation & Clauses 5/7/16 citations, RAs (`775309`, `775808`), SKIMS `7610104` cancellation, and `8064986` C3 hold all verified. | **Low:** Line 6 claims `0 queued/running verification jobs` and line 30 lists `8315522` last check as `2026-12-01 22:16:26` (accurate at its `09:56 IST` stamp, superseded 5 minutes later by `6079ca6c` / job `1518` at `10:01:55 IST`). |
| [`docs/phase9-source-coverage.md`](phase9-source-coverage.md) | **Exact match** with live `/coverage/sources` (`82` total: `9/14/23/25/9/1/1`), `/coverage/matrix` (`12/30` active cells), `phase9_source_audit.json`, and adapter diffs (`hll`, `gmc-patiala`, `nhm-punjab`, `icmr`, `skims`, `nic_organisations`, `public_http`). Candidly documents NIC maintenance and external blocks. | None. |
| [`docs/phase9-discovery-benchmark.md`](phase9-discovery-benchmark.md) | Accurately describes `backend/tests/test_discovery_benchmark.py` and `listings.py`/`document_extract.py` behavior, candidly distinguishing deterministic benchmark metrics (`24/24`, `0/16` FP, `164/164` on `8315522`) from live NIC portal limitations. | None. |
| [`docs/phase9-operations-validation.md`](phase9-operations-validation.md) | Accurately documents `runtime_identity`, isolated `pg_restore` proof of `98b25ccc`, 10 worker recovery tests, `local_scan_schedule=off`, and CAPTCHA limits. | **Medium:** Captured at `00:36–00:45 IST` before Workstreams A & C landed; still cites `parser_version = official-layout-12` (live is `official-layout-13`), `4` backups (now `5`), and `manual_review_decisions = 0` (now `1`). |
| [`docs/final-requirements-matrix.md`](final-requirements-matrix.md) | Clean 11-state taxonomy and honest separation of validated vs blocked/pending items. | **Low:** Line 22 classifies `AIIMS Jammu institutional portal exclusion` as `Permission required`, inconsistent with `user_disabled` in live `/coverage/sources` and `phase9-source-coverage.md` (despite `User-disabled` existing in the matrix taxonomy). Line 20 cites only 1 Dec for HP portal maintenance (re-confirmed 2 Dec). |

*(Verification boundary note: To maintain strict read-only audit independence without mutating `criticalcare_test` or `.pytest_cache`, backend pytest was not re-executed; static audit verified 46 test files containing 288 `def test_*` definitions including the 3 new Phase 9 suites, and `.runtime/playwright-results/.last-run.json` confirmed `"status": "passed", "failedTests": []`.)*

---

## 6. Findings Register

| ID | Severity | Finding | Evidence | Recommended Action |
| --- | --- | --- | --- | --- |
| **F-1** | **High** | **Unaccounted in-flight `comprehensive` scan (`6079ca6c`) active during backup & audit, causing dirty backup state and live drift from Phase 9 report snapshot.** | `scans` row `6079ca6c-7948-4363-a80c-419552d85794` (`comprehensive`, `running`, `started_at=2026-12-02 10:00:56+05:30`); `.runtime/backend.log` line `4854` (`POST /scans`); `10:02:35` dump contains `status='running'` + `95` pending `scan_pages` + `8` active `verification_jobs`; live DB drifted `tenders: 258→265`, `expired: 44→43`, `doc_files: 535→538`. | Drain or cleanly cancel `6079ca6c` and active verification jobs (`0` running scans, `0` queued/running jobs), take a new quiescent post-Phase-9 backup, and update `docs/phase9-completion-report.md`. |
| **F-2** | **Medium** | **Stale figures in `docs/phase9-operations-validation.md` & unclarified restore-test target in `docs/phase9-completion-report.md`.** | `phase9-operations-validation.md` line 17 lists `official-layout-12` (live is `official-layout-13`), line 29 lists `4` backups (now `5`), and §2 restore-tested `98b25ccc` (1 Dec) rather than `0f53334a` (2 Dec). | Refresh or annotate `phase9-operations-validation.md` with final `official-layout-13` / 5-backup state, and either clarify in `phase9-completion-report.md` which dump was restore-tested or run one isolated `pg_restore` on the final quiescent backup. |
| **F-3** | **Low** | **HLL parser schema addition triggered a synthetic `listing_change` hold on already-expired `GEM/2026/B/8263130`.** | `source_observations` for `e9443a28` at `10:04:10.678 IST` had unchanged `listed_end_date_text="25-11-2026 02:00 PM"`, but added `listed_closing`/`listed_end_date`/`listed_start_date`, shifting `expired` from `44→43`. (Fails closed safely; job `1534` queued.) | Allow queued job `1534` to clear the hold; optionally ignore schema-additive derived fields in `content_hash` on future parser upgrades. |
| **F-4** | **Low** | **`aiims-jammu` status taxonomy mismatch in `docs/final-requirements-matrix.md`.** | Line 22 labels `aiims-jammu` as `Permission required`, whereas live `/coverage/sources` and `phase9-source-coverage.md` classify it as `user_disabled`. | Update line 22 in `docs/final-requirements-matrix.md` to `User-disabled` (noting permission policy in the disposition column). |
| **F-5** | **Low** | **Uncommitted Phase 8/9 working tree (`47` modified, `10+` untracked files) makes `runtime_identity.git_revision` report `bea8207` without dirty status.** | `git status --short` shows all Phase 8/9 code/doc changes uncommitted above `bea8207`; `collect_runtime_identity()` runs `git rev-parse --short HEAD` only. | Commit verified Phase 9 changes when ready (or optionally append `-dirty` in `_git_revision()` in a future pass). |
