# CriticalCare Tender Intelligence — Independent Phase 14 Final Audit

**Audit Date:** 7 December 2026 (`11:28–11:41 IST`)  
**Auditor:** `phase14-final-auditor` (`Gemini 4 Neon XHigh`, independent read-only audit per `AGENTS.md` and Phase 14 §20)  
**Canonical Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Audited Runtime:** Frontend `http://127.0.0.1:3010` (`next-server v16.4.6`) · Backend `http://127.0.0.1:8775` (`uvicorn`, `10/10` checks ready, `official-layout-17`) · PostgreSQL `18.6` (Unix socket `.runtime/pg-socket:55432`, `-h ''`, `0700`, `db=criticalcare`, strictly `default_transaction_read_only=on`) · Active scan worker (`PID 8669`, heartbeat current)  
**Audit Posture:** Zero mutations to application code, database rows, migrations, or backups; single audit artifact written here.

---

## Overall Verdict: **PASS WITH CAVEATS**

All five Phase 14 engineering, recovery, verification-cohort, data-integrity, backup, and policy-compliance pillars **verified cleanly** against live PostgreSQL, the live loopback stack, on-disk originals/backups, and source code. Zero data loss, zero corrupted originals (`634/634` SHA-256 verified), zero policy violations, and all `20` `verified_active` tenders across all 6 regions were independently confirmed.

The verdict is **PASS WITH CAVEATS** rather than unqualified `PASS` due to **four minor factual discrepancies** found during documentation spot-checking and **one non-blocking residual operational caveat** on host-wide `CAPTCHA_REQUIRED` persistence (plus disclosure of strict read-only test scope below). None of these affect production data integrity, active commercial opportunity accuracy, or policy compliance.

---

## Pillar-by-Pillar Verification Matrix

| Pillar | Scope Verified | Outcome | Primary Evidence |
| --- | --- | :---: | --- |
| **1. Scan `142ffcff` Recovery** | `355 → 394` completed (`453 → 479` total), GeM `310 → 343` (`233` cand, `3` rem), ICMR `6/6` (`300` obs), `82` non-GeM incomplete (`53` outage + `29` GePNIC CAPTCHA) | **PASS** | Baseline dump `3e5e1dae` vs live `scan_pages` & `/scans/142ffcff.../report` |
| **2. Surgical Fixes & `official-layout-17`** | All 5 fixes, holdout `13/13` recall / `0/23` FP, `.runtime/tessdata`, cleared `scan_hosts.block_code` (`eproc.punjab.gov.in`, `uktenders.gov.in`) | **PASS (with 1 caveat)** | Direct code inspection, live DB rows, `test_holdout_benchmark.py`, `test_phase14_fixes.py` |
| **3. Verification Cohorts & `1,691` Jobs** | `20` live `verified_active` (all 6 regions; `8129042` counted once; `8315522` 9 lines/164 devices), `likely_active=9`, `human_review=17` (`9180770` intact), `awaiting_verification=18`, `external_blocked=1`, queue `0/0/0`, exact `1,691` reconciliation | **PASS** | Live `/overview`, `/verification/jobs`, `active_tenders`, `tender_items`, `verification_jobs`, `verification_steps` |
| **4. Integrity, Backups, Tests & Policy** | `350` tenders (`341+9`, `0` deleted vs `3e5e1dae`), `634` originals (`431,314,332` B DB==disk==SHA-256), `0` temp B, `0` warnings, backup `be168063`, `local_scan_schedule=off`, `838` pytest / `13` Playwright / `0` TS errors, policy & loopback compliance | **PASS** | Full SHA-256 disk scan, `pg_restore --list`, `pytest --collect-only`, `tsc --noEmit`, `lsof`, policy grep |
| **5. Documentation Spot-Check** | Cross-check of `phase14-completion-report.md`, `phase14-progress.md`, `phase14-verification-cohorts.md`, `phase14-portal-checkpoint-recovery.md` | **4 minor discrepancies** | Detailed in Findings §5 below |

---

## 1. Scan `142ffcff` Checkpoint Recovery (`355 → 394`)

Verified directly by comparing `scan_pages` in Phase 13 baseline dump `criticalcare-20261206T133930Z-3e5e1dae.dump` against live PostgreSQL `criticalcare`:

- **Scan `142ffcff-394f-434c-8fe2-e51e68fa8fd4` Totals:** `453 → 479` total pages (`+26` newly discovered follow-up pagination pages), **`355 → 394` completed pages (`+39`)**, **`85` remaining incomplete** (`3` GeM + `82` non-GeM).
- **GeM (`gem`):** `310/320 → 343/346` completed (`+33` completed on `2026-12-07`; all `310` baseline pages retained their `2026-12-06` completion timestamps with zero redundant repetition), **`233` completed candidates** (`2,765` observations).
  - Exact `3` remaining incomplete GeM pages in PostgreSQL:
    1. `deep:regional-buyer-afms:w0:2026-12-06:2027-01-04:8` (page `8077`, `failed`, `HTTP_ERROR`, HTTP `500`, `retryable=true`)
    2. `deep:regional-generic-icu-equipment:w0:2026-12-06:2027-01-04:6` (page `6051`, `failed`, `RESULT_SET_CHANGED`, `retryable=false`)
    3. `deep:regional-chandigarh:w0:2026-12-06:2026-12-08:12` (page `12021`, `failed`, `RESULT_SET_CHANGED`, `retryable=false`)
- **ICMR (`icmr`):** `0/6 → 6/6` completed on `2026-12-07`, **`300` observations** (`2` candidates), `428` total `source_observations` rows for `icmr`.
- **Remaining `82` Non-GeM Incomplete Checkpoints (`88 → 82`):**
  - **`53` External Portal Outage** across 7 portals: `cppp` (`13`: 1 failed `ACCESS_DENIED` + 12 deferred), `hp-etenders` (`13`: 4 `REDIRECT_DISALLOWED` + 9 deferred), `haryana-etenders` (`10`: 4 `REDIRECT_DISALLOWED` + 6 deferred), `jk-etenders` (`8`: 1 `REDIRECT_DISALLOWED` + 2 `TIMEOUT` + 5 deferred), `chandigarh-etenders` (`6`: 3 `REDIRECT_DISALLOWED` + 3 deferred), `cppp-epublish` (`2`: 2 `ACCESS_DENIED`), `igmc-shimla` (`1`: 1 `TIMEOUT`).
  - **`29` GePNIC 2X CAPTCHA-Gated Search** across 2 portals (retaining historical `6 Dec` `AUTH_REQUIRED`/`deferred` status from Scan `142ffcff` prior to Fix #5): `punjab-eproc` (`8`: 1 failed + 7 deferred), `uttarakhand-etenders` (`21`: 1 failed + 20 deferred).

---

## 2. Surgical Fixes, Parser `official-layout-17`, Holdout & Host Locks

Every one of the five targeted fixes was inspected in source code and corroborated against live PostgreSQL and pure-Python tests:

1. **`backend/critical_app/scans_worker.py` (`L180–L184`):** Guards `unreviewed_related_count` so `NULL`, `'null'::jsonb`, and `'0'::jsonb` are treated as equivalent (preventing bogus `legal_change_at`), while genuine transitions (`0/NULL → 2`, `2 → 0`) still stamp `legal_change_at`. Live DB verified **`0`** remaining `aiims-jammu` rows with `legal_change_at IS NOT NULL`.
2. **`backend/critical_app/auto_verify_evidence.py` (`L42–L112`, `L613`, `L640–L655`):** `pdf_originals_text_equivalent()` requires valid unencrypted `%PDF-`, identical non-zero page counts, identical whitespace-normalized per-page text (`>= 20` chars, rejecting image-only scans), and identical `extract_document(allow_ocr=False)` `fields`, `destinations`, `_normalized_item_signature(items)`, and `notes`. `_recompute_auto_verification_conflict()` clears `MULTIPLE_VERSIONS_CONFLICT` only when superseded by `resolved_version_conflict` on that `document_hash` (`GEM/2026/B/8289539` verified live: `resolved_version_conflict = 1`, `auto_verification_conflict = false`).
3. **`backend/critical_app/delivery_geography.py` (`L109–L111`, `L135`, `L165`, `L360`, `L371`, `L388–L391`):** Verified `Hisar` → `r"hiss?ar"`, `Ferozepur` → `r"f(?:eroze?|iroze?)pur"`, `Agroha` + PIN `125047` → Haryana (`Hisar`), and en-dash (`–`) / em-dash (`—`) normalization prior to `.strip(" .:-()")`. Verified live on `GEM/2026/B/8305046` (`{haryana}`) and `GEM/2026/B/8358375` (`{haryana}`).
4. **`backend/critical_app/document_extract.py` (`L31`, `L62`, `L157`, `L229–L237`, `L1228–L1248`):** Verified `PARSER_VERSION = "official-layout-17"` (active in live `/health`), `.runtime/tessdata` fallback (`.runtime/tessdata/eng.traineddata`, `4,113,088` B present), `<qty> x` / `<qty> ×` prefix stripping, `for icu` / clinical ward ventilator phrasing, and `English/Hindi` + `Hindi/English` bilingual `label_text()` parsing. Verified live across `8305046` and all `7` legacy 2024/Jan-2025 AIIMS Jammu PDFs (`5` extracted into `awaiting_verification`, `2` routed safely to `human_review` `IDENTITY_MISMATCH`).
5. **`backend/critical_app/adapters/nic_portal.py` (`L68`, `L406–L418`, `L487–L492`):** Verified `_classify_secondary_block()` and `PriorityNICTenderAdapter.fetch()` map session-expired/login-shell gates on `GEPNIC2X_PORTALS = {"punjab-eproc", "uttarakhand-etenders"}` to `CAPTCHA_REQUIRED` while preserving `SOURCE_UNAVAILABLE` for maintenance and `AUTH_REQUIRED` for legacy portals (`hp-etenders`). Verified `scan_hosts.block_code IS NULL` in PostgreSQL for both **`eproc.punjab.gov.in`** and **`uktenders.gov.in`** (`eprocure.gov.in` remains `ACCESS_DENIED`).
6. **Holdout Benchmark (`backend/tests/test_holdout_benchmark.py`):** Executed live pure-Python tests (`5 passed, 1 DB-skipped`): Stage 1 discovery **`13/13`** positives / **`0/23`** FPs; Stage 2 listing `12/12` (+1 package) / `0/23` FPs and strict document `equipment_category` **`13/13` recall / `0/23` FP**; Phase 11 independent validation `14/14` / `0/23` hard negatives; Phase 12 pump subtypes & package signals `0` FPs.

- **Residual Operational Caveat (Non-Blocking):** Because `CAPTCHA_REQUIRED` remains in `scans_worker.py:29` `ACCESS_BLOCKS`, when a *future* comprehensive scan hits a GePNIC 2X secondary search page (`closing-today` / `organisation:*`), `fail_page()` (`scans_worker.py:320–323`) will insert the `scan_assistance` task **and** latch host-wide `scan_hosts.block_code = 'CAPTCHA_REQUIRED'` (explicitly asserted in `test_phase14_fixes.py:534–537`). Until cleared or scoped to secondary routes, that host lock will pre-fail even Page 1 (`latest-home`) on *subsequent* scans (Defect B from `docs/phase14-portal-checkpoint-recovery.md` §12.2 remains open for future hardening).

---

## 3. Verification Cohorts & `1,691` Partial-Job Reconciliation

Verified directly against live `/overview`, `/verification/jobs`, `active_tenders`, `current_tender_regions`, `tender_items`, `verification_jobs`, and `verification_steps`:

- **`20` Live `verified_active` Tenders (`20/20` checked `complete` on `2026-12-07`):**
  - **Chandigarh (`6`):** `GEM/2026/B/8258438` (closes `12:00 IST` today), `8280209` (closes `17:00 IST` today), `8285478`, `8287946`, `8270154`, `8267858`.
  - **Jammu & Kashmir (`6`):** `GEM/2026/B/8249367`, `8303377`, `8289539`, `8129042`, `8275287`, `8351998`.
  - **Haryana (`4`):** `GEM/2026/B/8033864`, `8051265`, `8305046`, `8319460`.
  - **Punjab (`3`):** `GEM/2026/B/8216457`, `8129042`, `8351141`.
  - **Himachal Pradesh (`1`):** `GEM/2026/B/8315522` — verified exact **`9` confirmed lines / `164` devices** in `tender_items` (`25` Infusion Pump, `30` Syringe Pump, `10` Defibrillator, `21 + 12 + 17 + 35 + 9 + 5 = 99` Patient Monitors).
  - **Uttarakhand (`1`):** `GEM/2026/B/8346503`.
  - **`GEM/2026/B/8129042` Multi-Region Accounting:** Appears under both `punjab` and `jammu-and-kashmir` (`21` region-tender links across `20` unique tenders) and is counted **once** in `active_tenders` (`20`); `verification_evidence` confirms `18` consignee rows totaling `46` Transport Ventilators (`11` Punjab + `4` J&K = `15` target; `31` outside target).
- **All Other Cohorts (Exact Live Match):** `verified_upcoming=0`, `published_upcoming=0`, `likely_active=9`, `human_review=17` (with AIIMS Jammu `GeM-Bidding-9180770-1-1.pdf` CRRT mislink preserved intact: `docs=0`, `review_state='review'`, latest job `#1744:partial:IDENTITY_MISMATCH`), `awaiting_verification=18`, `buyer_clarification=1` (`GEM/2026/B/8005002`), `external_blocked=1` (`2026_GMCC_148679_1`), `outside_target=188`, `expired=71`, `reverse_auction=14`, `cancelled=1`, `non_qualifying=1`, `excluded=9`.
- **Verification Queue & Exact `1,691` Baseline Partial-Job Reconciliation:**
  - Live queue `/verification/jobs`: **`pending=0, running=0, failed=0, eligible=0`**; DB totals `1,863` (`1,714` `partial`, `143` `complete`, `6` `blocked`; `44` Phase 14 jobs `#1822–#1865`: `21` `complete`, `23` `partial`).
  - Independently reproduced the exact `1,691` baseline (`id <= 1821`) `partial` job breakdown in PostgreSQL: **`51`** superseded by newer `complete` (`16` tenders) + **`1,318`** duplicate historical attempts (`899` `reprocess_saved` + `419` other) + **`322`** latest `partial` (`299` terminal/evidence-limited + `19` human/clarification/blocked + `4` recoverable `#1597`, `#1707`, `#1717`, `#1730`, all `4` executed via `#1849`, `#1843`, `#1828`, `#1842/#1851`) = **`1,691`** across **`338`** distinct tenders and **`2,306`** `verification_steps` rows. Every count by `action`, `source_key`, `error_code`, `created_at` (IST), per-tender histogram, and top step counts matches `docs/phase14-verification-cohorts.md` verbatim.

---

## 4. Data Integrity, Backups, Tests & Policy Compliance

- **Zero Deletions (`3e5e1dae` vs Live):** Parsed `COPY public.tenders` from `criticalcare-20261206T133930Z-3e5e1dae.dump` (`345` rows) and diffed against live `tenders` (`350` rows: `341` corpus + `9` excluded) → **`0` deleted**, **`+5` GeM additions** (`GEM/2026/R/782466`, `GEM/2026/B/8334689`, `7838155`, `8355177`, `8358375`).
- **Protected Originals (`634` Files, Full SHA-256 Audit):** `document_files` has **`634` rows / `431,314,332` B**; `.runtime/documents` has **`634` files / `431,314,332` B** (`0` `.DS_Store`). Full SHA-256 and byte-size recomputation across all `634` files verified **`0` missing, `0` SHA-256 mismatches, `0` size mismatches**.
- **Temp Storage, Warnings & Schedule:** `.runtime/downloads` = `0` files / `0` B; `/storage` reports `temporary_bytes = 0`, `warnings = []` (`0` warnings); `local_scan_schedule` = `off` (`enabled = false`) in both PostgreSQL and `/scans/schedule`.
- **Post-Phase-14 Backup Verification:** `.runtime/backups/criticalcare-20261207T055605Z-be168063.dump` verified on disk and in `local_backups`:
  - Size: **`7,381,628` B** (exact match)
  - SHA-256: **`defae5c44b963402458f4afd6b941e033b981450c341bc44c090d2a9af3349ac`** (exact match, matching `.runtime/backup-receipts/` entry)
  - `pg_restore --list`: succeeded cleanly (`249` TOC entries, PG 18.6 custom gzip archive).
- **Tests, Frontend & Loopback Isolation:**
  - `pytest --collect-only -q`: **`838` tests collected** (`62` in `tests/test_phase14_fixes.py`). Pure-Python runs executed cleanly (`test_phase14_fixes.py`: `59 passed, 3 DB-skipped`; `test_holdout_benchmark.py`: `5 passed, 1 DB-skipped`). *Audit disclosure:* Full DB-backed `pytest` (`criticalcare_test`) and Playwright E2E were not re-executed during this audit to guarantee zero database/filesystem writes; test collection (`838` pytest, `13` Playwright specs across `startup.spec.ts` 3, `tender-visibility.spec.ts` 6, `scan.spec.ts` 4 with `1` opt-in `CRITICALCARE_LIVE_SCAN=1` skip), `npm run typecheck` (`tsc --noEmit`: `0` errors), and live Next.js proxy checks (`http://127.0.0.1:3010/backend/health`, `/backend/overview`, foreign `Host` header rejected `HTTP 400`) were verified directly.
  - Loopback-only bindings verified via `lsof` and `ps`: Next.js `127.0.0.1:3010`, FastAPI `127.0.0.1:8775`, PostgreSQL 18.6 Unix socket only (`-h ''`, `.runtime/pg-socket:55432`, `0700`).
- **Policy Compliance:** Repo-wide grep and dependency inspection (`backend/pyproject.toml`, `web/package.json`, `public_http.py`, `hmscl_catalogue.py:486`) confirmed **zero** CAPTCHA/auth/`robots.txt` bypasses and **zero** hosted AI SDKs or runtime model calls.

---

## 5. Documentation Accuracy Spot-Check Findings (Minor, Non-Blocking)

Cross-checking the four Phase 14 docs against live PostgreSQL, APIs, and code surfaced four minor inaccuracies that should be noted (none affect system behavior):

1. **Wrong Remaining GeM `HTTP_ERROR` Page Key (`docs/phase14-completion-report.md:54`):** Lists `deep:regional-aiims:w1:12` as the single remaining GeM `HTTP_ERROR` page. In PostgreSQL `scan_pages`, `deep:regional-aiims:w1:2026-12-09:2026-12-12:12` (along with `:13` and `:14`) **completed** at `10:01:13–10:01:24 IST`. The actual remaining GeM `HTTP_ERROR` page is **`deep:regional-buyer-afms:w0:2026-12-06:2027-01-04:8`** (page `8077`, HTTP `500`, `retryable=true`).
2. **`19/28` vs `18/28` Completed Adapters on Scan `142ffcff` (`docs/phase14-completion-report.md:55`, `docs/phase14-progress.md:15`, `docs/phase14-portal-checkpoint-recovery.md:264`):** The docs state `19/28 active adapters completed`, conflating `/assistance`'s `completed_healthy_sources` (which counts any source with `>=1` completed page and `block_code IS NULL` — `19` at `09:57 IST` because it included partial `gem`, and **`21`** now after clearing `eproc.punjab.gov.in` & `uktenders.gov.in` host locks) with fully completed adapters. In live `scan_pages` and `/scans/142ffcff.../report`, **`18 / 28`** supported adapters have `status = 'completed'`, `3` are `partial` (`gem`, `punjab-eproc`, `uttarakhand-etenders`), and `7` are `failed`.
3. **Migration `0037` Attribution (`docs/phase14-verification-cohorts.md:47`):** States Bug #1 was *"Fixed in `scans_worker.py` + `0037` and the 7 spurious timestamps cleared"*. In fact, `backend/migrations/versions/0037_hll_listing_verification.py` was **not** modified for `aiims-jammu` (`NEW_LISTINGS` remains `('rishikesh_listing','bilaspur_listing','hll_listing')`); the fix lives cleanly in `scans_worker.py:180–184` plus clearing the 7 spurious `legal_change_at` rows in PostgreSQL.
4. **Minor Definition / Snapshot Nuances:**
   - `docs/phase14-completion-report.md:25` reports `Unknown deadlines (active corpus): 20` (exact count of `deadline IS NULL` in the `341`-tender corpus), whereas `/overview` `buckets.deadline_unknown` (`deadline_verification = 'unknown'`) is **`19`** (the 20th null-deadline record, `GEM/2026/B/7926140`, carries `deadline_verification = 'conflicting'`).
   - `docs/phase14-completion-report.md:88` and `docs/phase14-progress.md:22` say Fix 5 replaces *"host-poisoning `AUTH_REQUIRED`"* with `CAPTCHA_REQUIRED`; as noted in §2 above, `CAPTCHA_REQUIRED` fixes `scan_assistance` creation and stale locks were cleared, but `scans_worker.py:29,320–323` still writes host-wide `scan_hosts.block_code = 'CAPTCHA_REQUIRED'` when triggered in a future scan.
   - `docs/phase14-portal-checkpoint-recovery.md` preserves its explicit `09:51–09:58 IST` mid-phase snapshot (`official-layout-16`, `16` `verified_active`, `390/476` pages) prior to later Phase 14 waves; accurately timestamped, with `docs/phase14-completion-report.md` serving as the final Phase 14 ledger.
