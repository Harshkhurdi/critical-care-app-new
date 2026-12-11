# CriticalCare Tender Intelligence — Phase 13 Completion Report

**Date:** 6 December 2026 (`19:10 IST`)  
**Canonical Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Live Endpoints:** Frontend `http://127.0.0.1:3010` · Backend `http://127.0.0.1:8775` · PostgreSQL 18 (`.runtime/pg-socket:55432`)  
**Schema / Parser:** Alembic `0038_phase12_new_sources` · Parser `official-layout-16` · `local_scan_schedule = off`  
**Phase 12 Baseline Backup:** `criticalcare-20261206T065007Z-79b0a20a.dump` (`6,163,232` B, SHA-256 `a9041dd8c837ed5869984b21fc98f600bf8a3db53170dec84f0fe486f4065b55`)  
**Phase 13 Final Backup:** `criticalcare-20261206T133930Z-3e5e1dae.dump` (`7,234,357` B, SHA-256 `796abaf0d40a7d6ece6a38fde18b4446e9a6aa499f4b57c1c1f8bf6ceee6d8bf`)

---

## 1. Before-and-After Live Metrics (`12:40 IST` → `19:10 IST`)

| Metric | Phase 12 Baseline (`12:40 IST`) | Phase 13 Final (`19:10 IST`) | Delta / Evidence |
| --- | ---: | ---: | --- |
| Total canonical tenders (`active corpus` + `excluded`) | `304` (`303` + `1`) | **`345`** (`336` + `9`) | **`+41`** net new canonical tenders (`+8` duplicates safely excluded, `0` deleted) |
| Confirmed equipment tenders | `234` | **`256`** | **`+22`** |
| Verified target-region delivery | `49` | **`55`** | **`+6`** |
| Confirmed equipment tied to target-region delivery | `39` | **`42`** | **`+3`** |
| Watchlist buyer matched tenders (`61` buyers) | `78` | **`84`** | **`+6`** |
| `verified_active` | `13` | **`16`** | **`+3`** (`+2` newly discovered `8351141`, `8351998` + `+1` reactivated live extension `8258438`) |
| `verified_upcoming` / `published_upcoming` | `0` / `0` | **`0`** / **`0`** | Strictly enforced |
| `likely_active` | `2` | **`11`** | **`+9`** fresh candidates awaiting final verification evidence |
| `awaiting_verification` | `10` | **`17`** | Freshly discovered candidates (`0` pending jobs — terminal partial/needs evidence) |
| `external_blocked` | `5` | **`1`** | **`-4`** (all 4 HITES `UNSUPPORTED_ROUTE` blockers resolved) |
| `human_review` / `buyer_clarification` | `22` / `1` | **`19`** / **`1`** | **`-3`** (legacy AIIMS Jammu reconciled; 1 genuine mislink preserved) |
| `expired` / `reverse_auction` / `outside_target` | `82` / `11` / `155` | **`70`** / **`13`** / **`186`** | Live deadline & geography classification |
| `cancelled` / `non_qualifying` | `1` / `1` | **`1`** / **`1`** | Preserved |
| Unknown geography (`unverified`) | `26` | **`34`** | Reflects `+41` new tenders |
| Eligible / pending verification jobs | `0` / `0` | **`0`** / **`0`** | Fully drained (`122` complete, `1691` partial, `0` failed) |
| Automated validated scopes | `11` | **`9`** | `punjab-eproc` & `uttarakhand-etenders` accurately reclassified to `automated_partial` |
| Partial automated scopes | `17` | **`19`** | **`+2`** (honest GePNIC 2X CAPTCHA-search classification) |
| Manual-only / Permission-required / Shared / Temp-unavail | `19` / `15` / `24` / `1` | **`19`** / **`15`** / **`24`** / **`1`** | `0` unimplemented, `0` user_disabled (`87` total) |
| Completed / deferred / failed checkpoints (Scan `142ffcff`) | — | **`355`** / **`67`** / **`31`** | `355/453` pages completed across all `28` active portals |
| Protected original documents on disk | `585` (`423,415,057` B) | **`629`** (`430,603,270` B) | **`+44`** originals, `0` temporary bytes, `0` warnings |
| AIIMS Jammu observations | `204` | **`420`** | `88/88` historical preserved + `/tenders-new/`, `/all-quotations/`, `/open-tenders/` |
| Passing backend tests (`criticalcare_test`) | `716` | **`776 passed, 0 failed`** | **`+60`** new Phase 13 tests (`70.92s`) |
| Passing Playwright browser tests (`web/tests`) | `12` (`1` skipped) | **`12 passed, 1 skipped`** | Clean against live `3010`/`8775` (`11.4s`) |
| TypeScript & Next.js production build | Clean | **0 TS errors, clean build** | `next build` compiled in `261ms` |

---

## 2. Comprehensive Discovery Yield (Scan `142ffcff-394f-434c-8fe2-e51e68fa8fd4`)

Executed `2026-12-06 18:09:50 → 19:03:59 IST` (`54m 09s`, `355/453` pages completed, `255` candidates across all `28` active adapters):

| Discovery Channel | Pages Completed / Total | Candidates Observed | New Canonical Tenders (`first_seen >= 12:40 IST`) |
| --- | ---: | ---: | ---: |
| GeM Direct & Equipment Category (`category` layer) | `36 / 38` | *(part of `211` GeM candidates)* | `34` total new GeM canonical tenders across all 3 GeM layers (`+2` new + `+1` reactivated `verified_active`) |
| GeM Generic / Custom BOQ (`generic_boq` layer) | `72 / 73` | *(part of `211` GeM candidates)* | *(included in 34 GeM canonical tenders above)* |
| GeM Buyer Watchlist (`buyer_watchlist` layer, 61 buyers) | `202 / 209` | *(part of `211` GeM candidates)* | *(included in 34 GeM canonical tenders above; `84` corpus tenders watchlist-matched)* |
| AIIMS Jammu (`/tenders-new/`, `/all-quotations/`, `/open-tenders/`) | `3 / 3` | `14` | **`7`** newly ingested open-tender archive records |
| HITES (`api.hllhites.com`) | `1 / 1` | `4` | `0` duplicates created (all 4 merged cleanly onto canonical GeM IDs) |
| Other Institutional (`aiims-bilaspur` 5/5, `aiims-rishikesh` 1/1, `hll` 7/7, `jkmscl` 1/1, `gem-global` 5/5, `skims` 11/11, `aims-mohali` 1/1, `aimss` 1/1, `rpgmc-tanda` 1/1, `gmc-patiala` 1/1, `gmc-chamba` 1/1, `kcgmc-karnal` 1/1, `nhm-punjab` 1/1, `shkm-gmc` 1/1, `uhsr-rohtak` 1/1) | `39 / 39` | `26` | Preserved & refreshed (`0` duplicates) |
| GePNIC 2X (`punjab-eproc` 1/9, `uttarakhand-etenders` 1/22) | `2 / 31` | `0` | Public homepage completed; CAPTCHA-gated search cleanly paused (`AUTH_REQUIRED`) |
| External Outage Portals (`cppp`, `cppp-epublish`, `chandigarh-etenders`, `haryana-etenders`, `hp-etenders`, `jk-etenders`, `icmr`, `igmc-shimla`) | `0 / 59` | `0` | Honestly reported (`ACCESS_DENIED`, `REDIRECT_DISALLOWED`, `HTTP_ERROR`, `TIMEOUT`) |

### Live Verified Active Inventory (`16` Unique Tenders Across All 6 Mandatory Regions)
- **Chandigarh (`6`):** `GEM/2026/B/8258438` (**REACTIVATED via live extension**, Monitors, closes `2026-12-07 12:00`), `8280209` (Ventilators, `12-07 17:00`), `8285478` (Monitors, `12-08 17:00`), `8287946` (C-Arm, `12-09 15:00`), `8270154` (C-Arm, `12-09 16:00`), `8267858` (Defibrillators, `12-11 11:00`).
- **Punjab (`3`):** `GEM/2026/B/8216457` (Ventilators, BBMB Nangal, `12-10 09:00`), `8129042` (Ventilators, multi-state Punjab + J&K, `12-16 15:00`), `8351141` (**NEW**, Defibrillators, `12-19 18:00`).
- **Jammu and Kashmir (`3`):** `GEM/2026/B/8303377` (Monitors, `12-12 15:00`), `8129042` (Ventilators, multi-state Punjab + J&K, `12-16 15:00`), `8351998` (**NEW**, Monitors, `2027-01-04 15:00`).
- **Haryana (`3`):** `GEM/2026/B/8033864` (Monitors, PGIMS Rohtak live extension `12-09 09:00`), `8051265` (Infusion pumps, `12-17 15:00`), `8319460` (Infusion pumps, `12-26 16:00`).
- **Himachal Pradesh (`1`):** `GEM/2026/B/8315522` (HLL Lifecare, exact `9` confirmed lines / `164` devices / `6` CMS excluded, `12-09 17:00`).
- **Uttarakhand (`1`):** `GEM/2026/B/8346503` (Monitors, `12-18 14:00`).

*(Multi-region counting verified: `GEM/2026/B/8129042` is counted once in the `16` unique Verified Active tenders while appearing under both Punjab and Jammu & Kashmir.)*

---

## 3. Phase 12 Audit Caveat Closure Summary

All 6 Phase 12 audit caveats are closed with full regression tests and live evidence (detailed in [`docs/phase13-audit-closure.md`](phase13-audit-closure.md)):
1. **HITES & Institutional Cross-Source GeM Dedup (Sec 4.1):** Added `GEM_DEDUP_SOURCES` in `backend/critical_app/adapters/listings.py`; reconciled all 4 duplicate HITES rows (`8302151`, `8302296`, `8302514`, `8304209`) onto canonical `gem` rows with byte-for-byte SHA-256 verification (`0` deletions).
2. **HITES Automatic Document Retrieval (Sec 4.2):** Added strict host-pinned HTTPS-only `hites_document_route()` in `backend/critical_app/auto_verify_sources.py`; live-fetched all 4 `api.hllhites.com` PDFs (`external_blocked: 5 → 1`).
3. **Non-PDF MIME Handling (Sec 4.3):** Added full `MIME` + `ALLOWED_CONTENT_TYPES` + `validate_document_magic()` for `docx`, `doc`, `odt`, `zip`, `jpg`, `jpeg`, `png` in `auto_verify_sources.py` & `attachments.py` (zero `KeyError` crashes; never treats non-PDFs as PDFs).
4. **GePNIC 2X Coverage Status (Sec 4.4):** Updated `source_requirements.py` & `phase9_source_audit.json` to classify `punjab-eproc` & `uttarakhand-etenders` as `automated_partial` (`automated_validated: 11 → 9`, `automated_partial: 17 → 19`) and added `aiims-jammu` in `discovery_methods()`.
5. **Migration `0038` Safety (Sec 4.5):** Hardened `downgrade()` in `0038_phase12_new_sources.py` and verified `upgrade → downgrade → upgrade` on isolated `criticalcare_test` (both clean and FK-populated schemas).
6. **Stale Comment Cleanup (Sec 4.6):** Fixed stale Wave-1 comment in `buyer_watchlist.py:966`.

---

## 4. Evidence Recovery & Regional/Institutional Reconciliation

- **AIIMS Jammu (Sec 7 — [`docs/phase13-aiims-jammu-evidence.md`](phase13-aiims-jammu-evidence.md)):** All 8 legacy `GeM-Bidding-*.pdf` records resolved via 5-gate fail-closed reconciliation (`3` standalone reconciled incl. `GEM/2025/B/6801364` 6 High-End Ventilators, `4` duplicate mirrors consolidated with `0` deletions, `1` genuine CRRT-vs-Ventilator institutional mislink `9180770` preserved in `human_review`). All 23 live `/all-quotations/` notices audited with exact per-page review actions (`4` corrigendum-backed NIQs recovered; `18` handwritten/blank/overlay PDFs documented without inventing dates).
- **HITES, HMSCL, 9 Dedicated Scopes & 6 Regions (Secs 8–12 — [`docs/phase13-hites-hmscl-regional.md`](phase13-hites-hmscl-regional.md)):**
  - **HITES Archive Group 1061 & NCI-AIIMS Jhajjar:** All 14 `tenderFile` attachments + 16 inner GeM PDFs verified; NCI-AIIMS Jhajjar lots `2026_HITE_290734_3` (15 monitors) & `_4` (10 ICU ventilators) reconciled with Haryana Badsha Village delivery. `HITESAdapter` upgraded with bounded pagination, target-region archive discovery, and supporting-doc role tagging.
  - **HMSCL Underlying Procurement:** All 58/58 catalogue entries parsed with `UnderlyingTenderRef`; all 7 tracked equipment rows collapsed into 5 underlying tenders (`HMSCL-380-H`, `HMSCL-440-H`, `HMSCL-406-H`, `HMSCL-472-H`, `HMSCL-494-H`) with `is_open_tender=False` strictly enforced.
  - **All 9 Dedicated Scopes & All 6 Regions:** Every scope and all 6 regions (Punjab, Haryana, J&K, Chandigarh, Himachal Pradesh, Uttarakhand) reconciled with live DB & portal evidence; all `19` manual-only, `19` automated-partial, `15` permission-required, and `1` temporarily-unavailable sources have documented closure evidence.

---

## 5. Master 66-Section Requirements Closure Summary

Reconciled against [`docs/comprehensive-completion-progress.md`](comprehensive-completion-progress.md):
- **Completed & Validated / Existing Reused Unchanged / Newly Completed in Phase 13:** Core architecture, loopback isolation, PostgreSQL 18, backups, GeM category + generic BOQ + 61-buyer watchlist discovery, HITES API + archive + dedup + auto-verify PDF retrieval, AIIMS Jammu automation + 8 legacy + 23 quotation audit, AIMS Mohali / AIMSS / RPGMC Tanda adapters, HMSCL rate-contract catalogue + underlying-tender parsing, GePNIC 2X public homepage + 64 NIC buyer filters, safe ZIP/non-PDF/OCR document intelligence, strict 13-disposition verification model, 6h anti-starvation & round-robin worker pacing, `776` backend tests + `12` Playwright E2E tests.
- **Genuine External Blockers:** 6 NIC portals (`cppp`, `cppp-epublish`, `chandigarh-etenders`, `haryana-etenders`, `hp-etenders`, `jk-etenders`) in upstream maintenance/timeout; `gmsh-sector16` HTTP 500; `igmc-shimla` timeout; `icmr` HTTP error; `10/320` GeM pages (`8` retryable `NETWORK_ERROR`, `1` retryable `TIMEOUT`, `1` non-retryable `RESULT_SET_CHANGED`).
- **Independent Final Audit (`docs/phase13-final-audit.md`):** Completed by `phase13-final-auditor` (`Gemini 4 Neon XHigh`). Verified **PASS** across all 6 Phase 12 audit caveats, AIIMS Jammu/HITES/HMSCL/Scan `142ffcff`, data/backup integrity, tests, and policy compliance; its single minor code gap (`.runtime/tessdata` fallback in `document_extract.py:227`) and documentation accuracy refinements were immediately applied post-audit.
- **CAPTCHA / Human Assistance Required:** GePNIC 2X search/organisation endpoints on `punjab-eproc` & `uttarakhand-etenders` (`AUTH_REQUIRED`/`CAPTCHA_REQUIRED`, cleanly paused for Human Assistance); 18 handwritten/blank AIIMS Jammu quotation PDFs; 1 AIIMS Jammu institutional CRRT-vs-Ventilator mislink (`9180770`).
- **Permission Required:** 15 sources with explicit robots/copyright/WAF restrictions (`ireps`, `pilbs-mohali`, `gmch-32`, etc.), accurately tracked in `source_requirements.py` and supported via Manual Import.
- **Remaining Internal Engineering Defects:** None known prior to independent Phase 13 audit.

---

## 6. Existing Functionality Preservation

- Modified shared files (`listings.py`, `auto_verify_sources.py`, `attachments.py`, `auto_verify_evidence.py`, `aiims_jammu.py`, `regional_institutions.py`, `hmscl_catalogue.py`, `source_requirements.py`, `phase9_source_audit.json`, `buyer_watchlist.py`, `0038_phase12_new_sources.py`) were all strictly additive/bug-fix edits backed by `776` passing backend tests (`0` removed or weakened), `12` passing Playwright browser tests, `0` deleted tenders/observations/documents, `629` intact protected originals (`430,603,270` B), `local_scan_schedule = off`, and zero remote git pushes.
