# CriticalCare Tender Intelligence — Phase 12 Master Expansion & Completion Report

**Date:** 6 December 2026 (`12:20 IST`)  
**Canonical Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Runtime Endpoints:** Frontend `http://127.0.0.1:3010` · Backend `http://127.0.0.1:8775` · PostgreSQL 18 `.runtime/pg-socket:55432`  
**Schema / Parser:** Alembic `0038_phase12_new_sources` · Parser `official-layout-16`  
**Pre-Expansion Backup:** `criticalcare-20261205T223509Z-8e1f2694.dump` (`5,930,515` B, SHA-256 `dbd0a86b1c97f2d5557d6e0b549a328ddf0dca07d4bc115d84c9b7766341302a`)  
**Post-Expansion Backup:** `criticalcare-20261206T065007Z-79b0a20a.dump` (`6,163,232` B, SHA-256 `a9041dd8c837ed5869984b21fc98f600bf8a3db53170dec84f0fe486f4065b55`)

---

## 1. Executive Summary & Before-vs-After Live Metrics

All additive workstreams across the 66-section Master Implementation Directive were implemented, integrated, tested, and live-validated against the running local stack without resetting the database, deleting collected tenders, weakening verification standards, bypassing access controls/CAPTCHAs, or enabling unrequested scheduled scans.

| Metric | Pre-Expansion Baseline (`04:05 IST`) | Post-Expansion Live State (`12:20 IST`) | Delta / Notes |
| --- | ---: | ---: | --- |
| Total canonical tenders (incl. 1 excluded) | 299 (`298` active corpus) | 304 (`303` active corpus) | `+5` net new from live Quick Scan `37712bf4` |
| Confirmed equipment tenders | 233 | 234 | `+1` |
| Confirmed equipment + verified target region | 39 | 39 | Preserved; **all 6 target regions have active tenders** |
| Watchlist buyer matched tenders | — (new) | 78 | New 61-buyer regional watchlist active |
| `verified_active` | 15 | 13 | Caught live GeM extension `8033864` (`15→16`), then 3 midday-6-Dec closings naturally expired |
| `likely_active` | 1 | 2 | `8313497` resolved; new live candidates entered |
| `awaiting_verification` | 11 | 10 | `-1` (kept low via 6h anti-starvation & auto-verify) |
| `external_blocked` | 8 | 5 | `-3` |
| `outside_target` | 153 | 155 | `+2` |
| `expired` | 84 | 82 | Live deadline reconciliation |
| `reverse_auction` / `cancelled` / `non_qualifying` | 11 / 1 / 1 | 11 / 1 / 1 | Preserved |
| `human_review` / `buyer_clarification` | 12 / 1 | 22 / 1 | Newly ingested `aiims-jammu` / `hites` notices queued cleanly |
| Delivery geography (`verified` / `outside_target` / `unverified`) | 49 / 226 / 23 | 49 / 228 / 26 | +14 verified PINs incl. `700104` (ESIC Joka) |
| Protected original documents on disk | 582 (`422,996,706` B) | 585 (`423,415,057` B) | `+3` originals, `0` temporary bytes, `0` warnings |
| Unique automated source adapters | 23 | **28** | `+5` (`aiims-jammu`, `hites`, `aims-mohali`, `aimss`, `rpgmc-tanda`) |
| Registered `sources` rows in PostgreSQL | 43 | **46** | `+3` new rows added via Alembic `0038_phase12_new_sources` (`aiims-jammu` & `hites` already existed) |
| Tracked source requirements (`source_requirements.py`) | 82 | **87** | Added `pilbs-mohali`, `bbmb-nangal`, `mamc-agroha`, `esic-baddi`, `esic-rudrapur` |
| AIIMS Jammu observations | 88 (disabled) | **204** (`partial`, active) | 88/88 historical preserved + 116 newly observed live notices |
| Backend automated test suite | 625 passing | **716 passed, 0 failed** | `+91` new tests (`70.97s`) |
| Playwright browser E2E suite | 12 passing | **12 passed, 1 skipped** | Clean against live `3010` + `8775` (`12.5s`) |
| Frontend TypeScript + Next.js build | Clean | **0 TS errors, clean build** | Additive UI enhancements only |
| Local scheduled scans (`local_scan_schedule`) | `off` | **`off`** (`enabled: false`) | Preserved per user rule |

### Live Verified Active Tenders Across All 6 Mandatory Regions (`13` total at `12:20 IST`)

Every one of the six mandatory target regions now has live Verified Active coverage:
- **Chandigarh (`5`):** `GEM/2026/B/8280209` (Ventilators, closes `2026-12-07 17:00`), `GEM/2026/B/8285478` (Monitors, `2026-12-08 17:00`), `GEM/2026/B/8287946` (C-Arm, `2026-12-09 15:00`), `GEM/2026/B/8270154` (C-Arm, `2026-12-09 16:00`), `GEM/2026/B/8267858` (Defibrillators, `2026-12-11 11:00`).
- **Haryana (`3`):** `GEM/2026/B/8033864` (Monitors, PGIMS Rohtak — live extension caught to `2026-12-09 09:00`), `GEM/2026/B/8051265` (Infusion pumps, `2026-12-17 15:00`), `GEM/2026/B/8319460` (Infusion pumps, `2026-12-26 16:00`).
- **Punjab (`2`):** `GEM/2026/B/8216457` (Ventilators, `2026-12-10 09:00`), `GEM/2026/B/8129042` (Ventilators, multi-state Punjab + J&K, `2026-12-16 15:00`).
- **Jammu and Kashmir (`2`):** `GEM/2026/B/8303377` (Monitors, `2026-12-12 15:00`), `GEM/2026/B/8129042` (Ventilators, multi-state Punjab + J&K, `2026-12-16 15:00`).
- **Himachal Pradesh (`1`):** `GEM/2026/B/8315522` (HLL Lifecare medical equipment package, `2026-12-09 17:00`).
- **Uttarakhand (`1`):** `GEM/2026/B/8346503` (Monitors, `2026-12-18 14:00`).

---

## 2. Workstream Delivery Summary

### A. GeM Buyer Watchlist & Generic/Custom BOQ Discovery
- **Files:** `backend/critical_app/buyer_watchlist.py`, `backend/critical_app/adapters/gem.py`, `backend/critical_app/adapters/listings.py`, `backend/tests/test_gem_buyer_boq_discovery.py`.
- **Implementation:** Created a 61-buyer regional watchlist covering Punjab, Haryana, J&K, Chandigarh, Himachal Pradesh, Uttarakhand, and national agencies (HITES, HLL, ICMR, ESIC, BBMB). Expanded GeM deep discovery beyond category keywords to include generic/custom BOQ queries (`custom bid`, `boq`, `icu`, `critical care`, `operation theatre`, `turnkey`) and buyer-anchored queries while preserving all existing checkpoint ordinals.
- **Verification:** `96 passed, 0 failed`; `78` live canonical tenders matched against the watchlist in `/overview`.

### B. Central & State NIC Portals (GePNIC 2X) & Mandatory AIIMS Jammu Automation
- **Files:** `backend/critical_app/adapters/nic_portal.py`, `backend/critical_app/adapters/nic_organisations.py`, `backend/critical_app/adapters/aiims_jammu.py`, `backend/tests/test_nic_and_aiims_jammu.py`, `docs/phase12-nic-aiims-jammu.md`.
- **NIC Portals:** Live-audited all 8 NIC portals. `punjab-eproc` and `uttarakhand-etenders` migrated to Next-Gen GePNIC 2X (`/nggepnic_home_service/`); implemented public `POST /home/get-home-page-active-tenders` ingestion (20 notices each, zero CAPTCHA) and 7-state failure discrimination (`REDIRECT_DISALLOWED` for `Announcement.html` maintenance, `CAPTCHA_REQUIRED`, `TIMEOUT`, etc.). Expanded `nic_organisations.py` to **64 buyer filters + 20 alias groups**. The other 6 NIC portals (`cppp`, `cppp-epublish`, `chandigarh-etenders`, `haryana-etenders`, `hp-etenders`, `jk-etenders`) remain in `Announcement.html` maintenance or `TIMEOUT` as of 6 Dec 2026.
- **AIIMS Jammu (Section 19):** Live 6 Dec verification confirmed `robots.txt` permits non-AI-training crawling (`Allow: /`, `/wp-content/uploads/`), zero CAPTCHA/auth, and `privacy-policy/` applies only to Mobile Apps. Implemented `AIIMSJammuAdapter` covering `/tenders-new/` (93 rows, 88/88 overlap with historical observations + 5 new), `/all-quotations/` (23 rows), and `/open-tenders/` (216 rows) with GeM doc-ID cross-source dedup (`GEM/2026/B/8275287`). Lifted hardcoded `aiims-jammu` exclusions across 10 backend modules while keeping generic `source.status == "disabled"` guards intact. Live Quick Scan `37712bf4` completed `2/2` pages with `7` equipment candidates (`8` canonical tenders, `204` observations).

### C. Regional & National Source Expansion (4 New Live-Validated Adapters)
- **Files:** `backend/critical_app/adapters/regional_institutions.py`, `backend/critical_app/adapters/hll.py`, `backend/critical_app/adapters/rishikesh.py`, `backend/critical_app/adapters/bilaspur.py`, `backend/critical_app/source_requirements.py`, `backend/critical_app/phase9_source_audit.json`, `backend/tests/test_regional_expansion.py`, `docs/phase12-regional-national-coverage.md`.
- **New Policy-Clean Adapters:**
  1. `hites` (`HITESAdapter`): Public JSON API (`55` active tenders; live Quick Scan `1/1` page, `4` equipment candidates).
  2. `aims-mohali` (`AIMSMohaliAdapter`): Dr. B.R. Ambedkar State Institute of Medical Sciences Mohali (`23` live rows; Quick Scan `1/1` page).
  3. `aimss` (`AIMSSAdapter`): Atal Institute of Medical Super Specialities, Chamiyana Shimla (`10` live cards; Quick Scan `1/1` page).
  4. `rpgmc-tanda` (`RPGMCTandaAdapter`): Dr. Rajendra Prasad GMC Kangra at Tanda (`49` live rows; Quick Scan `1/1` page).
- **Coverage Matrix (`87` authorities):** `11` automated validated, `17` automated partial (`28` total automated), `19` manual-only, `24` shared publication, `15` permission required, `1` temporarily unavailable, `0` not implemented, `0` user disabled.

### D. Document Intelligence, Safe ZIP Inspection, Delivery Geography & 6 Dec Verification
- **Files:** `backend/critical_app/document_extract.py` (`PARSER_VERSION = "official-layout-16"`), `backend/critical_app/attachments.py`, `backend/critical_app/attachment_ocr.py`, `backend/critical_app/delivery_geography.py`, `docs/phase12-docs-backlog-evidence.md`.
- **Enhancements:** Added read-only ZIP archive inspection with zip-bomb, path-traversal, and macro guards; `document_coverage` incremental PDF continuation; syringe/infusion pump subtypes; non-confirming package signals; +14 verified delivery PINs (including `700104` ESIC Joka).
- **Holdout Benchmark:** Preserved **`13/13` + `14/14` (`100.0%`) recall** and **`0/23` + `0/23` (`0.0%`) false positives**.
- **6 Dec Live Verification:** Caught pure GeM deadline extension on `GEM/2026/B/8033864` (PGIMS Rohtak Haryana → `2026-12-09 09:00 IST`), resolved `8313497`, refreshed 15/16 active tenders, delta-checked `8005002`/`8064986`/`8315522` (exact 164 devices / 6 CMS excluded), and transitioned `2026_GMCC_148679_1` to `external_blocked` post-4-Dec opening.

### E. Nine Dedicated Institutional Scopes, HITES Archive Group 1061 & HMSCL Rate-Contract Catalogue
- **Files:** `backend/critical_app/adapters/hmscl_catalogue.py`, `backend/tests/test_master_regression_cases.py`, `docs/phase12-nine-scopes-and-matrix.md`, `docs/phase12-hites-hmscl-cases.md`, `docs/comprehensive-completion-progress.md`.
- **Nine Dedicated Scopes:** All 9 mandatory scopes (PILBS Mohali, BBMB Nangal, Northern Railway Firozpur, Jalandhar Defence Medical Facilities, Punjab District Hospitals, Chandigarh Health Department, MAMC Agroha, AIIMS Kichha, HNB Base Hospital) audited with live evidence, along with all 16 historical scans / 147 incomplete checkpoints and ESIC/BBMB coverage.
- **HITES Group 1061 & NCI-AIIMS Jhajjar:** Audited live HITES Archive Group `1061` (14 `tenderFile` records + 16 GeM PDFs inside ZIP `4469`) and NCI-AIIMS Jhajjar `HITES/PCD/NCI AIIMS/Equip-III/26-27` (`2026_HITE_290734_3` 15 monitors, `2026_HITE_290734_4` 10 ICU ventilators).
- **HMSCL Catalogue:** Implemented read-only `HMSCLCatalogueAdapter` (`3/3` pages, `58/58` entries, exact `7` tracked-equipment matches, strictly tagged `is_open_tender=False` so rate-contract catalogue items never pollute open tender feeds).
- **AIIMS Jammu Visual PDF Inspection:** Visually inspected 17 live AIIMS Jammu quotation PDFs, documenting handwritten date/ref suffixes for accurate human review handling.

### F. Workflow Reliability, Search Enrichment & Anti-Starvation Operations
- **Files:** `backend/critical_app/auto_verify.py`, `backend/critical_app/scans_worker.py`, `backend/critical_app/overview.py`, `backend/critical_app/main.py`, `web/app/page.tsx`, `web/components/tender-visibility.tsx`, `web/components/scan-schedule.tsx`, `web/components/scan-workspace.tsx`, `backend/tests/test_workflow_phase12.py`, `docs/phase12-workflow-ops.md`.
- **Enhancements:** Added 6-hour anti-starvation promotion & `verify_source` scope to `auto_verify.py`; fair round-robin source pacing to `scans_worker.py`; rich BOQ/document/watchlist search + `watchlist_buyer` badge + `disposition_explanation` to `/overview` and UI; enriched `/scans/schedule` and `/assistance` operational visibility.

---

## 3. Live Operational Validation (Quick Scan `37712bf4-713d-4b3c-bac3-f4be7463c750`)

- **Executed:** `2026-12-06 12:15:16 IST` → `12:17:19 IST` (`2m 03s`) across all `28` active adapters.
- **Succeeded Live (`19` adapters):** `aiims-jammu` (`2/2`, 7 candidates), `hites` (`1/1`, 4 candidates), `aiims-rishikesh` (`1/1`, 6 candidates), `aiims-bilaspur` (`3/3`, 5 candidates), `jkmscl` (`1/1`, 4 candidates), `hll` (`1/1`, 3 candidates), `gem-global` (`1/1`, 1 candidate), `punjab-eproc` (`1/1`, GePNIC 2X), `uttarakhand-etenders` (`1/1`, GePNIC 2X), `aims-mohali` (`1/1`), `aimss` (`1/1`), `rpgmc-tanda` (`1/1`), `gmc-patiala` (`1/1`), `gmc-chamba` (`1/1`), `kcgmc-karnal` (`1/1`), `nhm-punjab` (`1/1`), `shkm-gmc` (`1/1`), `skims` (`3/3`), `uhsr-rohtak` (`1/1`). (`19` completed + `9` failed = `28` active adapters.)
- **External Portal Failures (Honest Reporting):**
  - 5 NIC portals (`cppp`, `cppp-epublish`, `chandigarh-etenders`, `haryana-etenders`, `hp-etenders`): `REDIRECT_DISALLOWED` (external `Announcement.html` portal maintenance).
  - `jk-etenders`, `igmc-shimla`: `TIMEOUT`.
  - `icmr`: `HTTP_ERROR`.
  - `gem`: transient `NETWORK_ERROR` during Quick Scan window (previously verified live earlier on 6 Dec; retry scheduled).
- **Verification Queue After Scan:** `pending: 0`, `running: 0`, `failed: 0`, `completed: 113`, `partial: 1619`, `worker_available: true`.

---

## 4. Existing Functionality Preservation & Verification Evidence

- **Backend pytest (`criticalcare_test`):** **`716 passed, 0 failed`** (`70.97s`, Alembic `0038_phase12_new_sources`).
- **Frontend typecheck & build:** `tsc --noEmit` (`0` errors) + `next build` clean.
- **Playwright E2E (`web/e2e`):** **`12 passed, 1 skipped`** (`12.5s`) against live `http://127.0.0.1:3010` + `http://127.0.0.1:8775`.
- **Health Checks:** `GET http://127.0.0.1:8775/health` and `GET http://127.0.0.1:3010/backend/health` → `10/10` subsystems ready, `parser_version: official-layout-16`, `local_scan_schedule: off`.
- **Independent Final Audit:** Completed by `phase12-final-auditor` (`Gemini 4 Neon XHigh`) in `docs/phase12-final-audit.md` — **Verdict: `PASS WITH CAVEATS`** (noting HITES cross-source GeM dedup & `api.hllhites.com` `document_route` follow-up, legacy AIIMS Jammu filename-ID `IDENTITY_MISMATCH` routing to `human_review`, non-PDF `MIME[kind]` hardening, and GePNIC 2X partial-status label refinement).
- **Zero Destructive Actions:** No database reset, no deleted tenders or documents (`585` protected originals intact), no CAPTCHA/auth/robots bypasses, no hosted AI runtime dependencies, and legacy Desktop workspace untouched.

---

## 5. Remaining External Blockers (Non-Code)

1. **6 NIC Portals in Upstream Maintenance / Timeout:** `cppp`, `cppp-epublish`, `chandigarh-etenders`, `haryana-etenders`, `hp-etenders` (`Announcement.html`), and `jk-etenders` (`TIMEOUT`). GePNIC 2X + expanded 64-buyer org filters are ready when NIC restores service.
2. **GePNIC 2X Search CAPTCHA:** On recovered `punjab-eproc` and `uttarakhand-etenders`, `/home/get-home-page-active-tenders` works publicly, while search/org endpoints strictly enforce CAPTCHA (correctly classified as `CAPTCHA_REQUIRED`, never bypassed).
3. **15 Permission-Required / 19 Manual-Only Sources:** Documented accurately in `source_requirements.py` and `phase9_source_audit.json` with zero silent drops or fabricated automation claims.
