# Phase 14 Verification Cohorts, Historical Partial-Job Reconciliation & Active Revalidation Audit

**Audit Date:** 7 December 2026 (`09:50–11:21 IST`)  
**Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Audit Role:** `p14-cohorts-audit` (Phase 14 Sections 7, 8, 9, 10, and 17)  
**Runtime Audited:** FastAPI `http://127.0.0.1:8775` (ready `10/10`), PostgreSQL 18.6 (`.runtime/pg-socket:55432`, db `criticalcare`, strictly read-only queries), Alembic `0038_phase12_new_sources`, parser upgraded mid-phase from `official-layout-16` to `official-layout-17`, protected originals `634` (`431,314,332` bytes), local scan schedule `off`.

---

## Executive Summary

Between `09:50 IST` and `10:25 IST` on `7 December 2026`, we conducted an end-to-end evidence audit across every non-terminal verification cohort (`likely_active`, `awaiting_verification`, `human_review`, `buyer_clarification`, `external_blocked`, and `verified_active`) and reconciled all `1,691` baseline `partial` verification jobs (`verification_jobs.id <= 1821`).

During inspection of stored official originals and live PostgreSQL state, we isolated **five reproducible verification-eligibility and parser bugs** that were blocking four genuine target-region critical-care tenders and seven historical AIIMS Jammu PDFs. All five bugs were reported to the coordinator (board `#128`), resolved cleanly by `p14-surgical-fixes` (`#131`, parser bumped to `official-layout-17`, `304 + 158` pytest passing, `13/13` holdout recall / `0/23` false positives), and validated live after service restart (`#132`) via **38 targeted API verification jobs** (`POST http://127.0.0.1:8775/verification/jobs`, `#1827–#1849` and `#1851–#1865`) without weakening any verification standard or force-promoting any record.

### Headline Outcomes (Baseline `09:50 IST` → Post-Phase-14 `10:25 IST` → Report Snapshot `11:20 IST`)

| Primary Disposition | Baseline (`09:50 IST`, `id <= 1821`) | Post-Wave-2 (`10:25 IST`, `id <= 1865`) | Live Snapshot (`11:20 IST`) | Key Phase 14 Movement |
|---|---:|---:|---:|---|
| **`verified_active`** | **16** | **20** | **20** | **`+4` promoted** (`8249367`, `8275287`, `8289539`, `8305046`); **20/20 live-checked `7 Dec 2026`** |
| `verified_upcoming` / `published_upcoming` | 0 / 0 | 0 / 0 | 0 / 0 | No verified upcoming tenders |
| `likely_active` | 11 | 9 | 9 | `+1` (`8358375` GeM discovery), `-3` promoted to `verified_active`; all `9` remaining proven non-promotable |
| `awaiting_verification` | 17 | 18 | 18 | `+3` 2024 AIIMS Jammu PDFs parsed (`5245048`, `5369292`, `5400351`), `-2` moved to `human_review` (`6949297`, `7102916`) |
| `human_review` | 19 | 17 | 17 | `-1` promoted (`8289539`), `-3` 2024 Jammu → `awaiting_verification`, `+2` 2024 Jammu (`IDENTITY_MISMATCH`); `9180770` CRRT mislink preserved intact |
| `buyer_clarification` | 1 | 1 | 1 | `GEM/2026/B/8005002` (AIIMS Kichcha, 109 pumps) rechecked `10:01:34 IST`; crossed `11:00 IST` deadline still requiring legal review |
| `external_blocked` | 1 | 1 | 1 | `2026_GMCC_148679_1` (GMC Chamba C-Arm); live probe `09:53 IST` confirmed `hptenders.gov.in` still `302 → Announcement.html` |
| `outside_target` | 186 | 189 | 188 | `+3` GeM Phase 14 discoveries (`8334689`, `8355177`, `7838155`); `-1` (`8204544`) expired at `11:00 IST` |
| `expired` | 70 | 70 | 71 | `+1` (`GEM/2026/B/8204544`, outside-target) closed at `11:00 IST` today |
| `reverse_auction` | 13 | 14 | 14 | `+1` (`GEM/2026/R/782466`) discovered in GeM checkpoint run |
| `cancelled` / `non_qualifying` / `excluded` | 1 / 1 / 9 | 1 / 1 / 9 | 1 / 1 / 9 | Unchanged |
| **Total Canonical Tenders** | **345** (`336` + `9` excl.) | **350** (`341` + `9` excl.) | **350** (`341` + `9` excl.) | Queue cleanly drained: `queued=0`, `running=0`, `failed=0`, `retryable_tenders=0` |

### Active Target-Region & Category Coverage (`20` `verified_active` Tenders)

- **Target Regions (21 region-tender assignments across 20 unique tenders; `GEM/2026/B/8129042` covers both Punjab and J&K):**
  - Chandigarh: **6** (`8258438`, `8280209`, `8285478`, `8287946`, `8270154`, `8267858`)
  - Jammu & Kashmir: **6** *(up from 3)* (`8249367` [+1], `8303377`, `8289539` [+1], `8129042`, `8275287` [+1], `8351998`)
  - Haryana: **4** *(up from 3)* (`8033864`, `8051265`, `8305046` [+1], `8319460`)
  - Punjab: **3** (`8216457`, `8129042`, `8351141`)
  - Himachal Pradesh: **1** (`8315522` — HLL multi-hospital package, 9 lines / 164 devices)
  - Uttarakhand: **1** (`8346503`)
- **Equipment Categories (22 category-tender assignments; `8315522` spans 3 categories):** `PATIENT_MONITORS: 8`, `VENTILATORS: 5`, `INFUSION_PUMPS: 4`, `DEFIBRILLATORS: 3`, `C_ARM: 2`.
- **Urgency Distribution (as of `11:20 IST`):** `closing_24h: 2` (`8258438` at `12:00 IST`, `8280209` at `17:00 IST`), `closing_3: 8`, `closing_7: 11`, `closing_14: 18`.

### Five Reproducible Verification-Eligibility Bugs Found & Fixed (`#128` → `#131`)

1. **False `legal_change_at` on `aiims-jammu` observations (`scans_worker.py:176-179` + `0037_hll_listing_verification.py:18-19`):** Comparing `unreviewed_related_count` `0 IS DISTINCT FROM NULL` stamped bogus `legal_change_at = 2026-12-06 12:15:24 IST` on 7 `aiims-jammu` rows, and `pending_tender_legal_review` lacked any clearing rule for `aiims-jammu`, trapping active tenders `8275287`, `8249367`, and `8289539` in `pending_legal_review`. Fixed in `scans_worker.py` + `0037` and the 7 spurious timestamps cleared.
2. **False conflict on metadata-only 3-byte PDF mirror diffs (`auto_verify_evidence.py:559-560`):** GeM and AIIMS Jammu hosted text-identical copies of `10183834.pdf` / `GeM-Bidding-10183834.pdf` (`138,811 B`, differing in 3 bytes of `wkhtmltopdf` `/CreationDate`) for `GEM/2026/B/8289539`, and `10137208.pdf` / `Final-GeM-Bidding-10137208.pdf` (`139,469 B`) for `GEM/2026/B/8249367`, creating false `auto_verification_conflict` and `ITEM_UNCONFIRMED`. Fixed via `pdf_originals_text_equivalent()` and `_recompute_auto_verification_conflict()`.
3. **Missing `"Hissar"` alias & `"01 x VENTILATOR FOR ICU"` phrasing (`delivery_geography.py:67`, `document_extract.py:59-67`):** Blocked `GEM/2026/B/8305046` (Indian Army, `***********HISSAR`, qty `1`, closing `2026-12-17 17:00 IST`). Fixed → promoted cleanly to `verified_active`.
4. **En-dash trailing hyphen in state normalization (`delivery_geography.py:367-370`):** `.strip(" .:-()")` ran before replacing en-dash `–`, leaving `"haryana -"` on `GEM/2026/B/8358375` (`AIIMS Rewari, Haryana – 123102`). Fixed → Haryana delivery now verified (correctly remains `ITEM_UNCONFIRMED` as non-qualifying OPD gear).
5. **Legacy 2024 GeM `English/Hindi` label order (`document_extract.py:1226-1233`):** `label_text()` only matched `Hindi/English` labels, leaving 7 historical 2024/Jan-2025 AIIMS Jammu PDFs (`6942649`, `6949297`, `7102916`, `7354376`, `5245048`, `5369292`, `5400351`) completely unextracted. Fixed under `official-layout-17` → all 7 now extract full 2024/Jan-2025 references, dates, items, and consignee lines.

---

## Section 7 — Audit of All `11` Baseline (+ `1` Phase 14) `likely_active` Tenders

At baseline (`09:50 IST`), `11` tenders sat in `likely_active`; GeM checkpoint recovery (`job#1826` at `09:54 IST`) added a 12th (`GEM/2026/B/8358375`). Every single one of the 12 tenders was audited directly against PostgreSQL evidence and its stored official GeM PDF.

### Outcome Summary
- **Promoted to `verified_active` (`3`):** `GEM/2026/B/8249367` (AIIMS Jammu, 21 ICU Monitors), `GEM/2026/B/8275287` (AIIMS Jammu, 10 ICU Ventilators), and `GEM/2026/B/8305046` (Indian Army Hisar, 1 ICU Ventilator). All three now have live `7 Dec 2026` `complete` checks.
- **Legitimately Remaining in `likely_active` (`9`):** **Zero missed target-region critical-care opportunities.** Specifically:
  - `2` are **target-region non-qualifying** tenders (`8277216` IAF Jalandhar injectable drugs; `8358375` HITES/AIIMS Rewari OPD equipment).
  - `4` are **outside-target non-qualifying** tenders (`8318094` Kerala industrial autoclave; `8126516` Kolkata trauma kits; `8299683` & `8299774` AIIMS Bhopal generic group/OT tenders) whose non-target PINs are not in `DELIVERY_PINS`.
  - `3` are **outside-target confirmed critical-care** tenders (`8301382` CGMSCL Raipur Chhattisgarh; `8341482` Bengaluru Karnataka; `8335727` Puducherry/Karaikal UT) that remained `likely_active` rather than `outside_target` due to benign parser safeguards (`100`-row consignee cap on CGMSCL's 99-page PDF, unmapped Bengaluru PIN `560003`, and a Hindi header artifact `माा /` on Page 3 of Puducherry's PDF).

### Complete Audit Table (All `12` Audited `likely_active` Records)

| # | Tender ID / Source | Stored Original(s) | Buyer & Verified Consignee / Geography | Equipment & Qty (from Stored PDF) | Effective Closing (IST) & Amendments | Exact Baseline Blocker | Phase 14 Action & Post-Verification Outcome |
|---|---|---|---|---|---|---|---|
| 1 | **`GEM/2026/B/8249367`** (`gem` + `aiims-jammu`) | `10137208.pdf` (`139,469 B`), `Final-GeM-Bidding-10137208.pdf` (`139,469 B`), + 4 spec/ATC PDFs | AIIMS Jammu, Vijaypur `181134` (**Jammu & Kashmir**, verified) | **21** Automated Integrated ICU Monitoring & Charting Systems (+3 Centralized Monitoring Stations) | `2026-12-11 18:00` (no corrigenda; verified `10:02:58 IST`) | Bug #1 (`aiims-jammu` bogus `legal_change_at`) + Bug #2 (3-byte `/CreationDate` mirror diff causing `ITEM_UNCONFIRMED`) | `job#1845` (`recheck_status`) + `job#1854` (`reprocess_saved` `official-layout-17`, **`complete`**) → **PROMOTED to `verified_active`** |
| 2 | **`GEM/2026/B/8275287`** (`gem` + `aiims-jammu`) | `10167158.pdf` (`161,208 B`), `GeM-Bidding-10167158-3.pdf` (`161,208 B`, identical SHA), + 2 ATC PDFs | AIIMS Jammu, Vijaypur `181134` (**Jammu & Kashmir**, verified) | **10** ICU Ventilators (V2) (Q2) | `2026-12-17 18:00` (no corrigenda; verified `10:23:18 IST`) | Bug #1 (bogus `aiims-jammu` `legal_change_at` with no clearing path) | `job#1846` (`HTTP_ERROR`) → retried `job#1864` (`recheck_status`, **`complete`**) → **PROMOTED to `verified_active`** |
| 3 | **`GEM/2026/B/8305046`** (`gem`) | `10201784.pdf` (`130,765 B`, 11 pp.) | Indian Army, `***********HISSAR` (**Haryana**, verified after fix) | **1** `01 x VENTILATOR FOR ICU` | `2026-12-17 17:00` (no corrigenda; verified `10:24:14 IST`) | Bug #3 (missing `"Hissar"` alias + `"01 x VENTILATOR FOR ICU"` phrasing) | `job#1852` (`reprocess_saved` `official-layout-17`, **`complete`**) + `job#1865` (`recheck_status`, **`complete`**) → **PROMOTED to `verified_active`** |
| 4 | `GEM/2026/B/8277216` (`gem`) | `10169424.pdf` (`193,719 B`, 20 pp.) | Indian Air Force, `***********Jalandhar` (**Punjab**, verified) | **Non-qualifying:** 25 items (`1,835` total) — all injectable drugs & IV cannulas (Labetalol, Ketamine, Fentanyl, Tramadol, etc.) | `2026-12-07 14:00` (extended `2026-11-30 → 12-03 → 12-07`) | `ITEM_UNCONFIRMED` — zero qualifying critical-care items | Verified non-qualifying from PDF P1–20; correctly stays `likely_active` (`review`) — no promotion |
| 5 | `GEM/2026/B/8358375` (`gem`, *added `09:54 IST`*) | `10263379.pdf` (`162,178 B`, 13 pp.) | HITES for AIIMS Rewari, Majra M. Bhalkhi, **Haryana – 123102** (verified after Bug #4 fix) | **Non-qualifying:** 10 OPD items (`89` total) — weighing scales, laryngoscope, spotlight, 12-ch ECG, BP monitor, exam lamp, ophthalmoscope, psychological tests, haemoglobinometer | `2026-12-16 14:00` (no corrigenda; checked `09:54:40 IST`) | Bug #4 blocked Haryana + `ITEM_UNCONFIRMED` (non-qualifying OPD package) | `job#1853` (`reprocess_saved` `official-layout-17`): Haryana now verified; legitimately stays `likely_active` (`ITEM_UNCONFIRMED`, non-qualifying) |
| 6 | `GEM/2026/B/8318094` (`gem`) | `10216998.pdf` (`146,412 B`, 12 pp.) | HLL Lifecare Ltd, Akkulam Factory, Sreekariyam PO `695017`, Thiruvananthapuram (**Kerala — outside target**) | **Non-qualifying:** Industrial autoclave & accessories (`137` total; matched keyword via `"new ventilator autoclave Equipment job no 1279"`) | `2026-12-07 14:00` (no corrigenda) | `ITEM_UNCONFIRMED` + `target_delivery` unverified (`695017` not in `DELIVERY_PINS`) | Verified outside-target & non-qualifying from PDF P1/P10; no promotion |
| 7 | `GEM/2026/B/8126516` (`gem`) | `9996113.pdf` (`115,365 B`, 8 pp.) | NSG 29 SCG Regional Centre, Rajarhat New Town, Kolkata `743502` (**West Bengal — outside target**) | **Non-qualifying:** `5` Trauma Medical Equipment kits (pelvic binder, traction splint, trauma shears, bone injection gun) | `2026-12-08 14:00` (no corrigenda) | `ITEM_UNCONFIRMED` + `target_delivery` unverified (`743502`/Kolkata not mapped) | Verified outside-target & non-qualifying from PDF P1/P5; no promotion |
| 8 | `GEM/2026/B/8301382` (`gem`) | `10197462.pdf` (`705,742 B`, 99 pp.) | Chhattisgarh Medical Services Corp. (CGMSCL), Pt. JNM Medical College, Raipur `492001` (**Chhattisgarh — outside target**) | **Confirmed 5 categories** (`597` total: 35 High End Monitors, C-Arm, Infusion Pump, ICU Ventilator, Defibrillator) — all in Chhattisgarh | `2026-12-14 12:00` (no corrigenda) | `target_delivery` unverified: 99-page PDF exceeds 100-row consignee cap (`delivery_unresolved=True`) | Full 99-page inspection confirmed 100% Chhattisgarh delivery; outside target — no promotion |
| 9 | `GEM/2026/B/8341482` (`gem`) | `10244125.pdf` (`154,293 B`, 14 pp.) | K C General Hospital, Malleshwaram, Bengaluru `560003` (**Karnataka — outside target**) | **Confirmed:** Defibrillator (`2`) + Multipara Monitor (within 18-item hospital package, `32` total) | `2026-12-19 12:00` (no corrigenda) | `target_delivery` unverified (`560003`/Bengaluru not in `DELIVERY_PINS`/`DISTRICTS`) | Verified 100% Bengaluru, Karnataka from PDF P1/P12; outside target — no promotion |
| 10 | `GEM/2026/B/8299683` (`gem`) | `10195521.pdf` (`128,690 B`, 10 pp.) | HITES for **AIIMS Bhopal**, Saket Nagar `462020` (**Madhya Pradesh — outside target**) | **Non-specific:** `Group Tender for various Medical equipment (Group-2)` (qty `1`) | `2026-12-19 15:00` (extended `2026-12-05 → 12-19`) | `ITEM_UNCONFIRMED` + `target_delivery` unverified (`462020`/Bhopal outside target) | Verified AIIMS Bhopal, MP from PDF P1/P7; outside target — no promotion |
| 11 | `GEM/2026/B/8299774` (`gem`) | `10195623.pdf` (`128,740 B`, 10 pp.) | HITES for **AIIMS Bhopal**, Saket Nagar `462020` (**Madhya Pradesh — outside target**) | **Non-specific:** `Group Tender for various Medical equipment (Semi modular OT Group-3)` (qty `1`) | `2026-12-19 15:00` (extended `2026-12-05 → 12-19`) | `ITEM_UNCONFIRMED` + `target_delivery` unverified (`462020`/Bhopal outside target) | Verified AIIMS Bhopal, MP from PDF P1/P7; outside target — no promotion |
| 12 | `GEM/2026/B/8335727` (`gem`) | `10237633.pdf` (`136,959 B`, 15 pp.) | Health & Family Welfare Dept., **Puducherry** (`605009`, qty 4) & Karaikal (`609602`, qty 3) (**Puducherry UT — outside target**) | **Confirmed:** `7` Volumetric Infusion Pumps (Q2) | `2026-12-25 15:00` (no corrigenda) | `target_delivery` unverified: Hindi header artifact `Consignee Address: माा /` on Page 3 emitted `delivery_unresolved=Unknown` | Verified 100% Puducherry/Karaikal from PDF P1/P5; outside target — no promotion |

---

## Section 8 — Audit of All `17` Baseline (`18` Final) `awaiting_verification` Tenders

### Cohort Classification Summary

| Sub-Class | Baseline (`09:50 IST`) | Final (`10:25 IST`) | Characteristics & Actionability |
|---|---:|---:|---|
| **Current / Active-Window** | 1 | **1** | `HLL/CMO/HCD/NE-MGPS/HP/26-27, Dt. 27.11.2026` (closing `2026-12-09 15:00 IST`). Executed `job#1849` (`verify`): `hll_listing` succeeded `complete`; Page 33 Section IV List of Requirements proves **non-qualifying Nephrology + MGPS** (zero critical-care items). |
| **Upcoming** | 0 | **0** | Zero upcoming tenders in `awaiting_verification`. |
| **Historical Past-Deadline Unverified (2024–Oct 2026)** | 12 | **17** | All `17` have saved official originals, verified target-region delivery, and exact elapsed deadlines (`2024-08-24` to `2026-10-24`; 44 days to 27 months past closing). None can advance to `verified_active` because deadlines have passed and neither institutional portals nor GeM's ongoing-only endpoint expose terminal closed/awarded states. |
| **Unparsed Legacy 2024 AIIMS Jammu PDFs (`deadline=None`)** | 4 | **0** | All `4` reprocessed under `official-layout-17` (`#1855–#1858`): `6942649` & `7354376` extracted full 2024/Jan-2025 fields (moved into Historical above); `6949297` & `7102916` extracted real bid IDs `GEM/2024/B/5439424` & `GEM/2024/B/5576454` with custom item labels and moved to `human_review` (`IDENTITY_MISMATCH`). Meanwhile, 3 other 2024 AIIMS Jammu PDFs (`5245048`, `5369292`, `5400351`) graduated from `human_review` → Historical `awaiting_verification` (`#1859–#1861`). |
| **Total** | **17** | **18** | **Zero actionable active critical-care opportunities remain stuck in `awaiting_verification`.** |

### Complete Item-by-Item Ledger (All `18` Final `awaiting_verification` Records)

| # | Official ID / Verified Ref | Source | Class | Stored Original(s) | Region & Delivery | Equipment & Qty | Closing Date (IST) | Phase 14 Action & Reason Record Cannot Advance |
|---|---|---|---|---|---|---|---|---|
| 1 | `HLL/CMO/HCD/NE-MGPS/HP/26-27, Dt. 27.11.2026` (`ref=None`) | `hll` | **Active-Window (Non-Qualifying)** | `91dacc0f5b8d...hYWCeYA.pdf` (`1,090,171 B`, 86 pp.) | **HP** (verified across 8 HP hospitals: Solan, Dehra, Paonta, Manali, Hamirpur, Reckong Peo, etc.) | **Non-qualifying (Page 33 Sec IV):** 16 Hemo Dialysis Machines, 8 RO Plants, 8 Dialysis Reprocessors, 6 Centralized MGPS | Portal lists `2026-12-09 15:00`; PDF deadline unparsed (`None`) | Ran `job#1849` (`verify`, `10:01:19 IST`): `hll_listing` **`complete`** (`0` corrigenda), `document` `ITEM_UNCONFIRMED`. Confirmed non-qualifying Nephrology+MGPS; must NOT promote. |
| 2 | `GEM/2024/B/5245048` *(exited `human_review`)* | `aiims-jammu` | Historical (Aug 2024) | `GeM-Bidding-6733399-1.pdf` (`127,782 B`) | **J&K** (AIIMS Vijaypur `184102`) | `DEFIBRILLATORS`: **2** Cardiac Monitor with defibrillator (Q2) | `2024-08-24 15:00` | Ran `job#1859` (`reprocess_saved`, `official-layout-17`): `document` **`complete`**; 27 months past closing, status `unknown`. |
| 3 | `GEM/2024/B/5369292` *(exited `human_review`)* | `aiims-jammu` | Historical (Sep 2024) | `GeM-Bidding-6871151-3-2.pdf` (`115,191 B`) | **J&K** (AIIMS Vijaypur `184120`) | `C_ARM`: **1** C Arm Fluoroscope X-Ray Machine (V2) (Q2) | `2024-09-30 18:00` | Ran `job#1860` (`reprocess_saved`, `official-layout-17`): `document` **`complete`**; 26 months past closing, status `unknown`. |
| 4 | `GEM/2024/B/5400351` *(exited `human_review`)* | `aiims-jammu` | Historical (Oct 2024) | `GeM-Bidding-6905758-1.pdf` (`130,332 B`) | **J&K** (AIIMS Vijaypur `184120`) | 4 confirmed categories (Ambulance pkg: Monitor, Defib, Transport Vent, Infusion Pumps) | `2024-10-05 13:00` | Ran `job#1861` (`reprocess_saved`, `official-layout-17`): `document` **`complete`**; 26 months past closing + generic consignee line mapping. |
| 5 | `GeM-Bidding-6942649.pdf` (`GEM/2024/B/5433426`) | `aiims-jammu` | Historical (Oct 2024) | `GeM-Bidding-6942649.pdf` (`138,899 B`, 12 pp.) | **J&K** (AIIMS Vijaypur `184120`) | `PATIENT_MONITORS`: **12** Multipara Monitor - Low End (Q2) | `2024-10-17 18:00` | Ran `job#1855` (`reprocess_saved`, `official-layout-17`): `document` **`complete`**; 25 months past closing, status `unknown`. |
| 6 | `GeM-Bidding-7354376.pdf` (`GEM/2025/B/5800003`) | `aiims-jammu` | Historical (Jan 2025) | `GeM-Bidding-7354376.pdf` (`129,311 B`, 10 pp.) | **J&K** (AIIMS Vijaypur `184120`) | `C_ARM`: **1** C Arm Fluoroscope X-Ray Machine (V2) (Q2) | `2025-01-30 20:00` | Ran `job#1858` (`reprocess_saved`, `official-layout-17`): `document` **`complete`**; 22 months past closing, status `unknown`. |
| 7 | `GeM-Bidding-8485742-1-1.pdf` (`GEM/2025/B/6801364`) | `aiims-jammu` | Historical (Nov 2025) | `GeM-Bidding-8485742-1-1.pdf` (`123,844 B`) | **J&K** (AIIMS Vijaypur `184120`) | `VENTILATORS`: **6** High End Ventilator (CTVS) | `2025-11-14 13:00` | Bogus `legal_change_at` cleared in Bug #1 fix; 13 months past closing, status `unknown`. |
| 8 | `GeM-Bidding-8483966.pdf` (`GEM/2025/B/6799845`) | `aiims-jammu` | Historical (Nov 2025) | `GeM-Bidding-8483966.pdf` (`124,772 B`, 10 pp.) | **J&K** (AIIMS Vijaypur `181134`) | `ITEM_UNCONFIRMED` (custom string: `High End Monitors with Automated Integrated ICU Monitoring...`, qty 6) | `2025-11-14 18:00` | Bogus `legal_change_at` cleared; 13 months past closing, status `unknown`. |
| 9 | `GeM-Bidding-8975222-2.pdf` (`GEM/2026/B/7229740`) | `aiims-jammu` | Historical (Mar 2026) | `GeM-Bidding-8975222-2.pdf` (`125,101 B`, 10 pp.) | **J&K** (AIIMS Vijaypur `184120`) | `ITEM_UNCONFIRMED` (same custom CTVS monitor string, qty 6) | `2026-03-13 20:00` | 9 months past closing, status `unknown`. |
| 10 | `JKMSCL/Criticalcare/2025-26/New/02` | `jkmscl` | Historical (May 2026) | `monitor.pdf` (`1,272,423 B`) | **J&K** (Bemina Srinagar `190018`) | `PATIENT_MONITORS`: **200** Multichannel Monitor | `2026-05-27 11:00` | Document `complete` (`job#1508`); 6+ months past closing; JKMSCL publishes no terminal closed status. |
| 11 | `JKMSCL/Criticalcare/2025-26/New/03` | `jkmscl` | Historical (May 2026) | `infsbd.pdf` (`1,245,504 B`) | **J&K** (Bemina Srinagar `190018`) | `INFUSION_PUMPS`: **300** HL-7 Compatible Infusion Pumps | `2026-05-27 11:00` | Document `complete` (`job#1509`); 6+ months past closing; no terminal status on portal. |
| 12 | `JKMSCL/Criticalcare/2025-26/New/06` | `jkmscl` | Historical (May 2026) | `vansbd.pdf` (`1,228,500 B`) | **J&K** (Bemina Srinagar `190018`) | `VENTILATORS`: **100** Adult and Pediatric Ventilator | `2026-05-27 11:00` | Document `complete` (`job#1510`); 6+ months past closing; no terminal status on portal. |
| 13 | `NIT/JKMSCL/M&E/2026/689` | `jkmscl` | Historical (Jun 2026) | `sbd24042026.pdf` (`1,771,729 B`) | **J&K** (`UT of Jammu and Kashmir`, Page 66) | `DEFIBRILLATORS` + `PATIENT_MONITORS` (Invasive patient monitor) | `2026-06-05 16:00` | Document `complete` (`job#1596`); 6 months past closing + `equipment_destination_match` missing (generic UT clause). |
| 14 | `GEM/2026/B/7461682` | `aiims-rishikesh` | Historical (Jun 2026) | `GEM2026B7461682.pdf` (`145,078 B`) + 4.8 MB spec PDF | **Uttarakhand** (AIIMS Rishikesh `249203`) | `C_ARM`: **1** C Arm Fluoroscope X-Ray Machine (V2) (Q2) | `2026-06-26 15:00` | Document `complete` (`job#1391`); 5+ months past closing; no longer in GeM ongoing bids. |
| 15 | `GEM/2026/B/7606056` | `aiims-rishikesh` | Historical (Jul 2026) | `GEM2026B7606056.pdf` (`149,053 B`) + 1.25 MB spec PDF | **Uttarakhand** (AIIMS Rishikesh `249203`) | `PATIENT_MONITORS`: **7** High End Multipara Monitor (V3) (Q2) | `2026-07-25 12:00` | Document `complete` (`job#1393`); 4+ months past closing; no longer in GeM ongoing bids. |
| 16 | `GEM/2026/B/7674064` | `aiims-rishikesh` | Historical (Jul 2026) | `GEM2026B7674064.pdf` (`147,518 B`) + 2.4 MB spec PDF | **Uttarakhand** (AIIMS Kichcha `263148`) | `DEFIBRILLATORS`: **5** Defibrillator (Q2) | `2026-07-27 15:00` | `rishikesh_listing` & `document` `complete` (`job#1612`), `gem_status` hit `HTTP_ERROR`; 4+ months past closing (`0` linked notices). |
| 17 | `GEM/2026/B/7872464` | `aiims-bilaspur` | Historical (Sep 2026) | `GeM-Bidding-9704608 (6)_0.pdf` (`134,126 B`) + 3 spec/ATC PDFs | **HP** (AIIMS Bilaspur `174001`) | `ITEM_UNCONFIRMED` (custom PAC string: `High End Advanced Multipara Monitor with continuous cardiac output Monitoring (PAC Only)`, qty 8) | `2026-09-01 13:00` | 3+ months past closing, status `unknown`. |
| 18 | `GEM/2026/B/8049724` | `aiims-bilaspur` | Historical (Oct 2026) | `bilaspur-syringe-evidence.pdf` (`151,734 B`) + 2 ATC PDFs | **HP** (AIIMS Bilaspur `174001`) | `INFUSION_PUMPS`: **43** Syringe Infusion Pump (Q2) | `2026-10-24 17:00` | `bilaspur_listing` & `document` `complete` (`job#1514`, `0` corrigenda); 44 days past closing, status `unknown`. |

---

## Section 9 — Full Reconciliation of All `1,691` Historical `partial` Verification Jobs

### 9.1 Baseline vs. Live `verification_jobs` Ledger (Zero History Deleted)

| Job State | Baseline (`id <= 1821`) | Phase 14 New Jobs (`id 1822–1865`) | Live Total (`id <= 1865`) | Notes |
|---|---:|---:|---:|---|
| `partial` | **1,691** (`338` distinct tenders) | **23** | **1,714** | Baseline `1,691` span `2,306` `verification_steps` rows |
| `complete` | **122** (`23` distinct tenders) | **21** | **143** | All `20/20` `verified_active` tenders have fresh `7 Dec` `complete` jobs |
| `blocked` | **6** (`6` distinct tenders) | **0** | **6** | 2 legacy `INSTITUTION_EXCLUDED` (`#78` `8289539`, `#148` `8249367` — later superseded) + 4 HITES `UNSUPPORTED_ROUTE` (`#1735–#1738`: `8302514`, `8302296`, `8304209`, `8302151`) |
| `queued` / `running` / `failed` | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | Queue cleanly drained |
| **Total** | **1,819** | **44** | **1,863** | All historical job records preserved intact |

### 9.2 Mutually Exclusive 5-Way Reconciliation of ALL `1,691` Baseline `partial` Jobs (`id <= 1821`)

Every single one of the `1,691` baseline `partial` jobs across all `338` distinct tenders is assigned to exactly one category below. Note that the distinct tender counts across latest-job outcomes sum strictly to `338` (`16 + 299 + 19 + 4 = 338`).

| Reconciliation Category | Partial Jobs | % of `1,691` | Distinct Tenders | Exact Sub-Breakdown & Recovery Verdict |
|---|---:|---:|---:|---|
| **(a) Successfully superseded by newer `complete` job** *(tender's latest baseline job `id <= 1821` is `complete`)* | **51** | 3.02% | **16** | `verified_active`: 39 jobs; `expired`: 10 jobs; `cancelled`: 2 jobs. **Do not requeue** — already resolved by a later `complete` run. |
| **(b) Duplicate historical attempts** *(older `partial` job on a tender whose latest baseline job is still non-`complete`)* | **1,318** | 77.94% | *(258 overlapping)* | **`899`** historical `reprocess_saved` parser-upgrade replays (`outside_target: 534`, `expired: 268`, `human_review: 37`, `awaiting_verification: 26`, `reverse_auction: 13`, `buyer_clarification: 6`, `excluded: 5`, `non_qualifying: 5`, `verified_active: 5`) + **`419`** earlier `verify`/`recheck_status`/retry attempts (`outside_target: 221`, `expired: 105`, `human_review: 40`, `awaiting_verification: 17`, `reverse_auction: 11`, `buyer_clarification: 9`, `excluded: 5`, `likely_active: 5`, `external_blocked: 2`, `non_qualifying: 2`, `verified_active: 2`). **Do not requeue** — superseded by newer job on same canonical tender. |
| **(c) Terminal / out-of-scope / evidence-limited latest `partial` jobs** | **299** | 17.68% | **299** | **Terminal/out-of-scope (`272`):** `outside_target: 186` (`141` NULL, `23` `ITEM_UNCONFIRMED`, `10` `MATERIAL_AMENDMENT_REVIEW`, `6` `NETWORK_ERROR`, `3` `AMENDMENT_REVIEW`, `2` `HTTP_ERROR`, `1` `TIMEOUT`), `expired: 67` (`51` NULL, `15` `ITEM_UNCONFIRMED`, `1` `HTTP_ERROR`), `reverse_auction: 13` (`11` `RA_STAGE_UNVERIFIED`, `2` NULL), `excluded: 5` (`DUPLICATE_REFERENCE`), `non_qualifying: 1` (`ITEM_UNCONFIRMED`). **Evidence/parser-limited (`27`):** `awaiting_verification: 16` (`8` NULL, `7` `ITEM_UNCONFIRMED`, `1` `HTTP_ERROR` on Jul-2026 historical `7674064`), `likely_active: 11` (`7` `ITEM_UNCONFIRMED`, `4` NULL — *note: 3 of these 11 later became promotable ONLY after Phase 14 code/DB bug fixes #1–#3 landed*). **Do not blindly requeue** — no new executable progress without external evidence or code fixes. |
| **(d) Human-review / buyer-clarification / external-blocked latest `partial` jobs** | **19** | 1.12% | **19** | `human_review: 17` (`5` `IDENTITY_UNCONFIRMED`, `4` `MATERIAL_AMENDMENT_REVIEW`, `3` `ITEM_UNCONFIRMED`, `2` NULL, `1` `AMENDMENT_REVIEW`, `1` `HTTP_ERROR` [Sep-2026 `8015198`], `1` `IDENTITY_MISMATCH` [`9180770`]); `buyer_clarification: 1` (`8005002`, `MATERIAL_AMENDMENT_REVIEW`); `external_blocked: 1` (`2026_GMCC_148679_1`, `REDIRECT_DISALLOWED`). **Requires human/external action** — not automated requeue. |
| **(e) Genuinely recoverable latest `partial` jobs** | **4** | 0.24% | **4** | **`job#1717`** (`GEM/2026/B/8051265`, `verified_active`, `NETWORK_ERROR` → **recovered `job#1828` `complete`**); **`job#1730`** (`GEM/2026/B/8289539`, `human_review`, `NETWORK_ERROR` → **recovered `job#1842` + `#1851` `complete` → `verified_active`**); **`job#1707`** (`GEM/2026/B/8244284`, `human_review`, `HTTP_ERROR` on 5 Dec deadline → **retried `job#1843` → `PARSE_ERROR` post-deadline**); **`job#1597`** (`HLL/CMO/HCD/NE-MGPS/HP/26-27`, `awaiting_verification`, pre-`0037` HLL → **retried `job#1849` → `hll_listing` `complete`, `document` `ITEM_UNCONFIRMED`, confirmed non-qualifying**). |
| **TOTAL RECONCILED** | **1,691** | **100.00%** | **338** | **`51 + 1,318 + 299 + 19 + 4 = 1,691` (exact match)** |

### 9.3 Structural Breakdown of All `1,691` Baseline `partial` Jobs

#### By Action & Source

| Action | Jobs | | Source | Jobs |
|---|---:|---|---|---:|
| `reprocess_saved` | 1,076 | | `gem` | 1,521 |
| `verify` | 459 | | `aiims-rishikesh` | 44 |
| `recheck_status` | 102 | | `aiims-bilaspur` | 42 |
| `verify_eligible` | 26 | | `aiims-jammu` | 26 |
| `resume_incomplete` | 15 | | `hll` | 22 |
| `retry_failures` | 8 | | `jkmscl` | 17 |
| `recheck_corrigenda` | 3 | | `gem-global` | 11 |
| `retry_incomplete` | 2 | | `icmr` | 5 |
| **Total** | **1,691** | | `hp-etenders` | 3 |
| | | | **Total** | **1,691** |

#### By Error Code & Evidence Parser Version

| Job `error_code` | Jobs | | Evidence `parser_version` | Jobs |
|---|---:|---|---|---:|
| `(NULL)` *(all steps `complete`, tender still non-promotable)* | 1,009 | | `official-layout-11` | 243 |
| `ITEM_UNCONFIRMED` | 404 | | `official-layout-12` | 241 |
| `NETWORK_ERROR` | 55 | | `official-fields-3` | 234 |
| `MATERIAL_AMENDMENT_REVIEW` | 50 | | `official-layout-7` | 210 |
| `EFFECTIVE_TIME_UNCONFIRMED` | 49 | | `official-layout-5` | 203 |
| `IDENTITY_UNCONFIRMED` | 25 | | `official-layout-6` | 189 |
| `AMENDMENT_REVIEW` | 23 | | `official-layout-13` | 96 |
| `RA_STAGE_UNVERIFIED` | 23 | | `official-layout-16` | 75 |
| `HTTP_ERROR` | 16 | | `(no_evidence)` | 45 |
| `IDENTITY_MISMATCH` | 15 | | `official-layout-15` | 45 |
| `DUPLICATE_REFERENCE` | 8 | | `official-layout-8` | 42 |
| `TIMEOUT` | 6 | | `official-layout-14` | 38 |
| `FIELD_CONFLICT` | 4 | | `official-layout-9` | 12 |
| `REDIRECT_DISALLOWED` | 3 | | `official-layout-10` | 11 |
| `LISTING_UNCONFIRMED` | 1 | | `official-fields-4` | 7 |
| **Total** | **1,691** | | **Total** | **1,691** |

#### By Original Execution Date (IST) & Per-Tender Repetition Histogram

| Execution Date (IST) | Jobs | Primary Wave Driver | | Partial Jobs / Tender | Tenders |
|---|---:|---|---|---|---:|
| `2026-11-24` | 180 | Initial discovery & verification | | 1 job | 64 |
| `2026-11-25` | 460 | `official-layout-5` / `6` replays | | 2 jobs | 36 |
| `2026-11-26` | 212 | `official-layout-7` replay | | 3 jobs | 25 |
| `2026-11-27` | 39 | Incremental scans | | 4 jobs | 18 |
| `2026-11-28` | 15 | Incremental scans & Chamba probe | | 5 jobs | 9 |
| `2026-11-29` | 13 | Incremental scans | | 6 jobs | 46 |
| `2026-11-30` | 72 | GTE + `official-layout-10` wave | | 7 jobs | 76 |
| `2026-12-01` | 413 | `official-layout-11` / `12` replays | | 8 jobs | 43 |
| `2026-12-02` | 151 | `official-layout-13` / `14` replays | | 9 jobs | 16 |
| `2026-12-03` | 30 | `official-layout-15` rechecks | | 10 jobs | 3 |
| `2026-12-06` | 106 | Phase 13 GeM & AIIMS Jammu scan | | 16 jobs (`8005002`) | 1 |
| **Total** | **1,691** | | | 21 jobs (`7060078`) | 1 |
| | | | | **Total Distinct Tenders** | **338** |

Top repeat tenders (`id <= 1821`): `GEM/2026/B/7060078` (`21`: 5 replay + 16 live), `GEM/2026/B/8005002` (`16`: 6 replay + 10 live), `GEM/2026/B/8090611` (`10`), `GEM/2026/B/8246013` (`10`), `GEM/2026/R/775309` (`10`), followed by 16 tenders with `9` partial jobs each (each reflecting repeated `reprocess_saved` parser upgrades rather than worker thrashing).

#### By Verification Step Kind, State & Code (`2,306` Total Steps Across `1,691` Jobs)

| Step Kind | Step State | Step Code | Count | | Step Kind | Step State | Step Code | Count |
|---|---|---|---:|---|---|---|---|---:|
| `document` | `complete` | `(NULL)` | 1,121 | | `document` | `partial` | `IDENTITY_UNCONFIRMED` | 12 |
| `document` | `partial` | `ITEM_UNCONFIRMED` | 411 | | `document` | `failed` | `NETWORK_ERROR` | 12 |
| `gem_status` | `complete` | `(NULL)` | 276 | | `related` | `partial` | `AMENDMENT_REVIEW` | 11 |
| `gem_status` | `partial` | `EFFECTIVE_TIME_UNCONFIRMED` | 120 | | `document` | `partial` | `DUPLICATE_REFERENCE` | 11 |
| `gem_status` | `failed` | `NETWORK_ERROR` | 48 | | `gte_status` | `partial` | `AMENDMENT_REVIEW` | 10 |
| `bilaspur_listing` | `complete` | `(NULL)` | 38 | | `related` | `complete` | `(NULL)` | 8 |
| `gem_status` | `partial` | `MATERIAL_AMENDMENT_REVIEW` | 35 | | `document` | `failed` | `TIMEOUT` | 5 |
| `related` | `partial` | `MATERIAL_AMENDMENT_REVIEW` | 32 | | `ra_status` | `complete` | `(NULL)` | 4 |
| `document` | `partial` | `RA_STAGE_UNVERIFIED` | 23 | | `document` | `partial` | `FIELD_CONFLICT` | 4 |
| `gem_status` | `failed` | `HTTP_ERROR` | 22 | | `document` | `partial` | `MATERIAL_AMENDMENT_REVIEW` | 3 |
| `related` | `partial` | `IDENTITY_UNCONFIRMED` | 19 | | `chamba_submission` | `failed` | `REDIRECT_DISALLOWED` | 3 |
| `document` | `partial` | `IDENTITY_MISMATCH` | 15 | | Other (`hll_listing` `TIMEOUT`: 1, `gem_cancellation` `NETWORK_ERROR`: 1, `bilaspur_listing` `TIMEOUT`: 1, `gem_status` `TIMEOUT`: 1, `gem_cancellation` `complete`: 1, `ra_status` `NETWORK_ERROR`: 1) | mixed | mixed | 6 |
| `gem_status` | `partial` | `AMENDMENT_REVIEW` | 15 | | | | | |
| `rishikesh_listing` | `complete` | `(NULL)` | 15 | | | | | |
| `ra_status` | `partial` | `LISTING_UNCONFIRMED` | 14 | | | | | |
| `hll_listing` | `complete` | `(NULL)` | 13 | | **Total Steps** | | | **2,306** |

#### By Live Disposition × Lifecycle (`11:20 IST` Snapshot of All `1,691` Baseline Jobs)

`outside_target | open`: **576**; `expired | expired`: **458**; `outside_target | past_deadline_unverified`: **249**; `outside_target | unknown`: **108**; `human_review | past_deadline_unverified`: **66**; `awaiting_verification | past_deadline_unverified`: **57**; `verified_active | open`: **57**; `reverse_auction | reverse_auction`: **37**; `human_review | unknown`: **27**; `buyer_clarification | unknown`: **16**; `excluded | excluded`: **15**; `non_qualifying | unknown`: **8**; `likely_active | open`: **8**; `awaiting_verification | unknown`: **4**; `external_blocked | unknown`: **3**; `cancelled | cancelled`: **2**. *(Sum = `1,691`.)*

### 9.4 Verdict: Did `pending=0` Accurately Reflect Zero Remaining Executable Verification Work?

- **At baseline (`09:50 IST`): NO.** An empty queue (`pending=0`, `retryable_tenders=0`) **did not** accurately reflect zero remaining executable work for three concrete reasons:
  1. **Four genuinely recoverable baseline `partial` jobs** (`job#1717` on `8051265`, `job#1730` on `8289539`, `job#1707` on `8244284`, and `job#1597` on `HLL/CMO/HCD/NE-MGPS/HP/26-27`) were missed by automatic retry logic because `verification_recovery.py:9-12` omits `HTTP_ERROR`/`UNEXPECTED_RESPONSE` from its `TRANSIENT` set (unlike `auto_verify.py:66`) and `BULK_RECOVERY_GUARDS_SQL` excludes already-`verified_active` tenders (`8051265`) whose latest `recheck_status` failed with `NETWORK_ERROR` (leaving `8051265` 4 days stale since `3 Dec`).
  2. **Fresh `7 Dec 2026` live status checks** were still warranted for `15` baseline `verified_active` tenders (including today's `17:00 IST` closing `8280209`) plus active-window target-region review tenders (`8005002`, `8064986`, `7925826`, `8249367`, `8275287`).
  3. **Post-fix parser replays** under `official-layout-17` were required to clear Bugs #1–#5 on `8249367`, `8289539`, `8305046`, `8358375`, and the 7 legacy 2024 AIIMS Jammu PDFs.
- **Post-Phase-14 (`10:25 IST` onwards): YES.** Every one of the `4` recoverable baseline jobs, all `20/20` `verified_active` tenders, all active-window target-region tenders, and all post-fix `official-layout-17` replays have now been executed and drained cleanly (`queued=0`, `running=0`, `failed=0`, `retryable_tenders=0`). Zero genuinely executable verification work remains in the historical `partial` backlog; re-enqueueing any of the other `1,687` historical `partial` jobs would be redundant or non-productive.

### 9.5 Ledger of All `44` Phase 14 Verification Jobs (`id 1822–1865`)

- **GeM Checkpoint & Scan Discovery (`6` jobs: `1 complete`, `5 partial`):** `#1822` (`8258438`, `complete` `09:52:02`), `#1823` (`8334689`, `outside_target`), `#1824` (`8355177`, `outside_target`), `#1825` (`GEM/2026/R/782466`, `RA_STAGE_UNVERIFIED`), `#1826` (`8358375`, `ITEM_UNCONFIRMED`), `#1850` (`7838155` AIIMS Gorakhpur UP, `outside_target` / `MATERIAL_AMENDMENT_REVIEW`).
- **Wave 1 Targeted Cohort Revalidation (`23` jobs `#1827–#1849`, `10:00–10:04 IST`):** `13 complete` (`8280209`, `8051265`, `8315522`, `8129042`, `8351141`, `8351998`, `8285478`, `8033864`, `8216457`, `8267858`, `8303377`, `8346503`, `8319460`), `3` transient `HTTP_ERROR` (`#1835` `8287946`, `#1836` `8270154`, `#1846` `8275287` — all 3 retried and completed in Wave 2), `2` pre-fix AIIMS Jammu mirrors (`#1842` `8289539`, `#1845` `8249367` — refreshed live status, completed in Wave 2), `3` genuine `MATERIAL_AMENDMENT_REVIEW` (`#1844` `8005002`, `#1847` `8064986`, `#1848` `7925826`), `1` post-deadline `PARSE_ERROR` (`#1843` `8244284`), and `1` HLL non-qualifying confirmation (`#1849` `HLL/CMO/HCD/NE-MGPS/HP/26-27`).
- **Wave 2 Post-Fix Verification & Retries (`15` jobs `#1851–#1865`, `10:23–10:24 IST`, `official-layout-17`):** `7 complete` (`#1851` `8289539`, `#1852` & `#1865` `8305046`, `#1854` `8249367`, `#1862` `8287946`, `#1863` `8270154`, `#1864` `8275287`) and `8 partial` expected document replays (`#1853` `8358375` Haryana verified / `ITEM_UNCONFIRMED`; `#1855`, `#1858–#1861` historical 2024/2025 AIIMS Jammu PDFs extracted cleanly; `#1856` `6949297` & `#1857` `7102916` moved to `human_review` under `IDENTITY_MISMATCH`).

---

## Section 10 — Audit of `human_review` (`19` → `17`), `buyer_clarification` (`1`), and `external_blocked` (`1`)

### Cohort Transitions During Phase 14
- **Exited `human_review` (`4`):**
  - **`GEM/2026/B/8289539`** (AIIMS Jammu, 35 Volumetric Infusion Pumps, closing `2026-12-14 18:00 IST`) → **PROMOTED to `verified_active`** after Bug #1 + Bug #2 fixes (`job#1842` live status + `job#1851` `reprocess_saved` `complete` with `resolved_version_conflict`).
  - `GEM/2024/B/5245048`, `GEM/2024/B/5369292`, `GEM/2024/B/5400351` (2024 AIIMS Jammu archives) → moved cleanly to `awaiting_verification` (`past_deadline_unverified`) after `official-layout-17` parsed their `English/Hindi` headers (`#1859–#1861`).
- **Entered `human_review` (`2`):** `GeM-Bidding-6949297.pdf` (`GEM/2024/B/5439424`, 26 Oct 2024) and `GeM-Bidding-7102916.pdf` (`GEM/2024/B/5576454`, 27 Nov 2024) from `awaiting_verification` under `IDENTITY_MISMATCH` after `official-layout-17` extracted real 2024 bid IDs whose custom item labels (`High end multipara monitor with automated integrated charting system` and `Flat panel C-arm with DSA`) did not map to a standard catalog line.
- **Mandatory Integrity Preservation Confirmed:** AIIMS Jammu `GeM-Bidding-9180770-1-1.pdf` (`VENTILATORS` listing linked to CRRT PDF `GEM/2026/B/7406673`) remains **preserved intact** in `human_review` (`IDENTITY_MISMATCH`, `docs=0`).

### 10.1 Active / High-Priority Target-Region Escalations Requiring Immediate Human Action

| Cohort | Tender ID & Source | Stored Document(s) & Page/Clause | Missing / Contradictory Field | Attempted Phase 14 Recovery | Required Human Action |
|---|---|---|---|---|---|
| **`buyer_clarification`** | **`GEM/2026/B/8005002`** (`gem` + `aiims-rishikesh`) — AIIMS Kichcha, Uttarakhand (`263148`), **109** Syringe Infusion Pumps (Q2) | `9856752.pdf` (P1/P6), `GeM-Bidding-Corr-9856752-3.pdf` (`GEM/2026/B/8005002-C3` superseding terms, `51,752 B`), `slafds.pdf` (`1.4 MB` Nov 2026), `Bid Finalization (9)/(10).pdf` | `MATERIAL_AMENDMENT_REVIEW` (`2026-11-04 12:04:16` downloadable corrigendum + `C3` superseding buyer terms) + `aiims-rishikesh` listing date `2026-11-10` vs GeM `2026-12-07 11:00 IST` conflict + `slafds.pdf` `IDENTITY_UNCONFIRMED`. *(Crossed `11:00 IST` deadline during audit window.)* | `job#1844` (`recheck_status`, `10:01:34 IST`) confirmed `2026-12-07 11:00 IST` ongoing listing & `extension_with_material_review` on GeM | Check GeM `viewCorrigendum/9856752` immediately to confirm whether bid closed at `11:00 IST` or was extended again, and legally review `GEM/2026/B/8005002-C3` + Nov `slafds.pdf` before acting. |
| **`human_review`** | **`GEM/2026/B/8064986`** (`gem` + `aiims-jammu`) — AIIMS Jammu (`181134`), **30** Defibrillators (Q2), closes **`2026-12-09 18:00 IST`** | `9925584.pdf` (P1 original deadline `2026-10-22`, P7 consignee Vijaypur Jammu) + `slafds` ATC | `MATERIAL_AMENDMENT_REVIEW`: dated downloadable corrigendum published `2026-11-27 13:50:11 IST` at `viewCorrigendum/9925584` (extended deadline to `2026-12-09 18:00`). *(Bogus `aiims-jammu` listing hold cleared by Bug #1 fix.)* | `job#1847` (`recheck_status`, `10:02:42 IST`) corroborated `2026-12-09 18:00 IST` ongoing status & flagged unresolved `2026-11-27` material corrigendum | Download and inspect the `2026-11-27 13:50:11` GeM corrigendum (`viewCorrigendum/9925584`) for technical/commercial spec changes before the **9 Dec 18:00 IST** cutoff. |
| **`human_review`** | **`GEM/2026/B/7925826`** (`aiims-rishikesh` + `gem`) — AIIMS Rishikesh (`249203`), **22** High End Multipara Monitors (V3) (Q2), closes **`2026-12-22 17:00 IST`** | `9765690.pdf` (`149,085 B`), `GeM-Bidding-9765690 (2).pdf` (`149,085 B`, same SHA), `slafds` (`4.25 MB` Monitor specs) | `MATERIAL_AMENDMENT_REVIEW` (`2026-12-01 15:43:02 IST` downloadable corrigendum at `viewCorrigendum/9765690`) + `deadline_conflict` between AIIMS Rishikesh listing and GeM revised closing `2026-12-22 17:00` + `listing_change` from `2026-12-02` | `job#1848` (`recheck_status`, `10:01:46 IST`): `rishikesh_listing` `complete`, `gem_status` corroborated `2026-12-22 17:00` (`extension_with_material_review`) | Download and review the `2026-12-01 15:43:02` GeM corrigendum (`viewCorrigendum/9765690`) and verify AIIMS Rishikesh alignment before the **22 Dec 17:00 IST** deadline. |
| **`human_review`** | **`GEM/2026/B/8244284`** (`gem`) — HSCC for CHC Ramgarh, Samba, J&K (`181141`), **1** C-Arm Fluoroscope (V2), deadline **`2026-12-05 13:00 IST`** *(elapsed)* | `10131486.pdf` (`125,202 B`, P1/P5) + `slafds` (`1.38 MB` `specsCarm`) | `published_material_amendment` (`2026-11-24 20:53:02`, `viewCorrigendum/10131486`) + `5 Dec` deadline elapsed; live status unconfirmed | Retried baseline `HTTP_ERROR` (`#1707`) via `job#1843` (`10:04:13 IST`) → GeM `all-bids` returned `PARSE_ERROR` (not in ongoing bids) | Confirm directly on GeM portal whether `GEM/2026/B/8244284` closed on `5 Dec` or received a late extension, and inspect `viewCorrigendum/10131486` if still open. |
| **`external_blocked`** | **`2026_GMCC_148679_1`** (`hp-etenders`) — GMC Chamba, HP, C-Arm imaging system, retained window **`2026-12-04 17:30` – `2026-12-17 12:00 IST`** | `0` stored originals (portal blocked before download) | `REDIRECT_DISALLOWED`: `hptenders.gov.in` redirects `302 → Announcement.html` (NIC maintenance); missing original PDF, confirmed equipment, geography, and live status | Probed live `2026-12-07 09:53–09:54 IST` (`p14-portals-recovery` `#127`) — `hptenders.gov.in` still serving `302 → Announcement.html` (`job#1687` remains accurate) | Monitor `hptenders.gov.in` for NIC restoration before **17 Dec 12:00 IST**; once live, trigger `verify` to pull NIT/BOQ and confirm C-Arm scope. |

### 10.2 Remaining `14` Unresolved `human_review` Records (Historical Target-Region, Non-Target, & Jammu Identity Mismatches)

| # | Tender ID & Source | Document(s) & Page/Clause | Missing / Contradictory Field | Attempted Recovery | Required Human Action |
|---|---|---|---|---|---|
| 1 | **`GeM-Bidding-9180770-1-1.pdf`** (`aiims-jammu`) — **PRESERVED MISLINK** | AIIMS Jammu listing `/tenders-new/` (pub `2026-04-12`) → PDF `GEM/2026/B/7406673` (`docs=0` attached) | `IDENTITY_MISMATCH`: Listing expects `ICU VENTILATOR HIGH END` (`VENTILATORS`), linked PDF `GEM/2026/B/7406673` declares `CRRT MACHINE` | Verified preserved intact (`job#1744`); intentionally NOT altered or forced | Confirm with AIIMS Jammu procurement whether a separate valid Ventilator GeM PDF exists or close listing as portal mislink. |
| 2 | `GeM-Bidding-6949297.pdf` (`aiims-jammu`, Oct 2024) | `GeM-Bidding-6949297.pdf` (`110,328 B`, P1: `GEM/2024/B/5439424`, deadline `2024-10-26 18:00`, qty 12) | `IDENTITY_MISMATCH`: Listing expects `PATIENT_MONITORS`, PDF declares custom string `High end multipara monitor with automated integrated charting system` | `job#1856` (`reprocess_saved`, `official-layout-17`) extracted 2024 bid ID; safely routed to `human_review` | Historical Oct-2024 tender (25 months elapsed); archive/close after confirming no active procurement impact. |
| 3 | `GeM-Bidding-7102916.pdf` (`aiims-jammu`, Nov 2024) | `GeM-Bidding-7102916.pdf` (`112,733 B`, P1: `GEM/2024/B/5576454`, deadline `2024-11-27 21:00`, qty 1) | `IDENTITY_MISMATCH`: Listing expects `C_ARM`, PDF declares custom string `Flat panel C-arm with DSA` | `job#1857` (`reprocess_saved`, `official-layout-17`) extracted 2024 bid ID; safely routed to `human_review` | Historical Nov-2024 tender (24 months elapsed); archive/close after verifying historical status. |
| 4 | `GEM/2026/B/7060078` (`aiims-bilaspur`, Mar/Oct 2026) | `3e07ik5yOBG TV Bid doc. (1)_0.pdf` (P1/P6, 1 Transport Vent), `Corrigendum Transport ventillator.pdf`, `slafds.pdf` (`GEM/2026/B/7060078-C11`, P1/P3/P7) | `MATERIAL_AMENDMENT_REVIEW` (`C11` dated `21-10-2026`, technical spec reply P3/P7 changed Tidal Volume `20 ml` → `30 ml` on `26-09-2026`) + listing dates (`2026-02-10` / ext `2026-10-31`) vs PDF (`2026-03-03`) conflict | `21` historical jobs (`#1758` latest) extracted full `C11` spec diff; all dates elapsed | Historical Bilaspur tender (>5 weeks past Oct 31 ext); review `C11` only if archiving technical precedent, otherwise close. |
| 5 | `41aa9bd5b7918945` / `GEM/2026/B/7410483` (`aiims-bilaspur`, May/Nov 2026) | `GeM tender...Target Controlled Infusion Pumps...pdf` (P1 deadline `2026-05-11 17:00`, P6 qty 4) + 2 spec PDFs (`817 KB`) | `ITEM_UNCONFIRMED` (custom TCI Pump phrasing) + `deadline_conflict` (Bilaspur listing `2026-11-11` vs PDF `2026-05-11`) | `job#1513` (`bilaspur_listing` `complete`, `0` linked notices); both dates elapsed | Historical Bilaspur tender; confirm closure on AIIMS Bilaspur portal and dismiss conflict. |
| 6 | `GEM/2026/B/7610134` (`aiims-bilaspur`, Jul/Sep 2026) | `...GEM-2026-B-7610134_0.pdf` (P1/P6, 7 Multipara Monitors w/ CMS), `cor_2.pdf` (`1.15 MB`), buyer corrigendum `showcorrigendumpdf/4567890/9407874` | `IDENTITY_UNCONFIRMED` on `cor_2.pdf` + `deadline_conflict` (PDF `2026-07-09` vs listing ext `2026-09-18`) | `job#1392` replayed saved originals; both Jul & Sep dates elapsed | Historical Bilaspur tender; inspect `cor_2.pdf` only for audit archive, otherwise close. |
| 7 | `GEM/2026/B/8015198` (`aiims-rishikesh`, Sep 2026) | `24361.pdf` (`145,794 B`, P1/P6, 1 C-Arm for AIIMS Kichcha `263148`) + `slafds` (`1.69 MB`, P4 blank scan) | `deadline_conflict` (PDF `2026-09-23 13:00` vs Rishikesh listing `2026-09-24`) + `gem_status` `HTTP_ERROR` (off ongoing list) | `job#1614` (`rishikesh_listing` `complete`, `0` notices); 2+ months past closing | Historical Sep-2026 tender; confirm 1-day listing typo and archive. |
| 8 | `GEM/2026/B/7863818` (`aiims-rishikesh`, Sep 2026) | `GeM-Bidding-9694405 (1).pdf` (P1/P7, 4 Defibrillators, deadline `2026-09-23 17:00`), `GeM _ Bid Finalization (11).pdf` (`291 KB`), `slafds` (`2.3 MB`) | `IDENTITY_UNCONFIRMED` on `Bid Finalization (11).pdf` (buyer print lacks matching protected GeM original) + `gem_status` `HTTP_ERROR` | `job#1613` (`document` & `rishikesh_listing` `complete`); 2+ months past closing | Historical Sep-2026 tender; inspect `Bid Finalization (11).pdf` to confirm closure and archive. |
| 9 | `GEM/2026/B/8096375` (`gem`, Oct/Nov 2026) | `9961526.pdf` (`171,754 B`, P1/P8, 1 Defibrillator, ESIC Kala Amb HP `173030`) + 2 ATC PDFs | `deadline_conflict` (PDF `2026-10-30 16:00` vs GeM listing `2026-11-26`, uncorroborated `EFFECTIVE_TIME_UNCONFIRMED`) | `job#1432` document `complete`; both Oct 30 and Nov 26 dates elapsed | Historical HP tender (11 days past Nov 26); confirm closed on GeM and archive. |
| 10 | `GEM/2026/B/8205981` (`gem`, Nov 2026) | `10087502.pdf` (`157,048 B`, P1/P6, 8 Neonatal Multipara Monitors, GMC Baramulla J&K `193103`) + 4 spec PDFs | `deadline_conflict` (PDF `2026-11-14 12:00` vs GeM listing `2026-11-30`) | `job#1472` document `complete`; both Nov 14 and Nov 30 dates elapsed | Historical J&K tender (7 days past Nov 30); confirm closed on GeM and archive. |
| 11 | `GEM/2026/B/8269179` (`gem`, active **outside target**) | `10160161.pdf` (`192,599 B`, P14–P15: NMDC Limited, Bacheli Complex `494553`, **Chhattisgarh** — outside target) | `ITEM_UNCONFIRMED` (Portable X-Ray, ECG, Radiant Warmers) + `AMENDMENT_REVIEW` (`viewCorrigendum/10160161`), closing `2026-12-07 15:00` | `job#1816` (`verify`, `6 Dec`): confirmed non-target Bacheli Complex (`494553`, Chhattisgarh) | Outside target region & non-qualifying; dismiss/exclude from North-India critical-care workflow. |
| 12 | `GEM/2026/B/8224813` (`gem`, active **outside target**) | `10109128.pdf` (P2 Infusion Pump; P28–P56 `814101, COLLECTIATE BUILDING A BLOCK`, **Dumka, Jharkhand** — outside target) | `MATERIAL_AMENDMENT_REVIEW` (`2026-11-17 13:47:30` corrigendum, extended to `2026-12-21 11:00`) + `814101` unmapped PIN | `job#1815` (`verify`, `6 Dec`): confirmed Dumka, Jharkhand (`814101`) | Outside target region (Jharkhand); dismiss/exclude from target-region review. |
| 13 | `GEM/2026/B/8226900` (`gem-global`, active **outside target**) | `3.pdf` (`110,530 B`, P1 Office: `Raipur`, **AIIMS Raipur, Chhattisgarh** — outside target; closes `2026-12-25 15:00`) | `AMENDMENT_REVIEW` (GTE portal lacks independent amendment/cancellation feed) + `ITEM_UNCONFIRMED` + unresolved delivery text (`i.e. Trauma & Emergency`) | `job#1647` (`gte_status`, `2 Dec`): confirmed AIIMS Raipur GTE listing | Outside target region (AIIMS Raipur, Chhattisgarh); dismiss from target-region queue. |
| 14 | `GEM/2026/B/7926140` (`gem-global`, active **outside target**) | `3.pdf` (`111,800 B`, P1 Office: `Raipur`, **AIIMS Raipur, Chhattisgarh** — outside target; PDF `2026-10-24` vs GTE listing `2026-12-08 15:00`) | `ITEM_UNCONFIRMED` + `deadline_conflict` + GTE independent amendment coverage unavailable | `job#1329` (`reprocess_saved`): confirmed AIIMS Raipur GTE listing | Outside target region (AIIMS Raipur, Chhattisgarh); dismiss from target-region queue. |

---

## Section 17 — Live `7 December 2026` Revalidation of All `20` `verified_active` Tenders

Every single one of the **`20` `verified_active` tenders** (`16` baseline + `4` Phase 14 recoveries) was live-revalidated on **`7 December 2026` (`09:51:58 – 10:24:14 IST`)** through existing API endpoints (`recheck_status` / post-fix `reprocess_saved` + `recheck_status`). All `20/20` confirmed `procurement_status = open`, `review_state = confirmed`, `conflict = False`, `pending_legal_review = []`, and `gap.missing = []`.

### Priority Callouts Verified Live on `7 Dec 2026`
- **Closing TODAY (`7 Dec 2026`):**
  - **`GEM/2026/B/8258438`** (GMCH-32 Chandigarh, 20 High End Multipara Monitors) — closes **`12:00 IST` today**; live-confirmed open at `09:51:58 IST` (`job#1822`, extension `2026-12-04 → 2026-12-07` intact, zero material corrigenda).
  - **`GEM/2026/B/8280209`** (GMCH-32 Chandigarh, 8 Neonatal Ventilators) — closes **`17:00 IST` today**; live-confirmed open at `10:01:48 IST` (`job#1827`, zero corrigenda).
- **Phase 13 Discoveries (`8258438`, `8351141`, `8351998`):** All 3 confirmed live & unchanged on `7 Dec 2026` — `8351141` (Directorate of Sports Punjab, **12** Automated External Defibrillators, `160036` Sector 42-A, closes `19 Dec 18:00 IST`, checked `10:03:44 IST`) and `8351998` (SKIMS JVC Bemina Srinagar, **112** Low End Multipara Monitors, closes `4 Jan 2027 15:00 IST`, checked `10:03:53 IST`).
- **Multi-Region DG AFMS (`GEM/2026/B/8129042`):** Live-confirmed open at `10:03:11 IST` (`job#1830`, closes `16 Dec 15:00 IST`). Exact consignee split across `18` rows (`46` total Transport Ventilators): **15 target units** = **Punjab `11`** (Gurdaspur `3`, Patiala `3`, Sangrur `3`, Bathinda `2`) + **J&K `4`** (Jammu `2`, Rajauri `2`); plus `31` outside-target units (Leh/Ladakh `9`, Tinsukia `4`, Barmer `3`, Sonitpur `3`, South Andaman `3`, Uttara Kannada `3`, Meerut `2`, Prayagraj `2`, Bikaner `1`, Jaisalmer `1`).
- **HLL Himachal Pradesh Package (`GEM/2026/B/8315522`):** Live-confirmed open on **both** HLL portal (`/tender` + `/tender/index/p/2`, `0` corrigenda) and GeM (`10:01:36 IST`, `job#1829`, closes `9 Dec 17:00 IST`). Exact scope: **9 confirmed lines / 164 devices** (`55` Infusion/Syringe Pumps, `10` Defibrillators, `99` Patient Monitors) across **4 HP hospitals**: CH Nurpur (`63`), CH Sunder Nagar (`59`), KNH Shimla (`35`), RH Una (`7`).
- **Staleness Cleared (`GEM/2026/B/8051265`):** Cleared 4-day staleness from baseline `NETWORK_ERROR` (`job#1717`); live-confirmed open at `10:03:15 IST` (`job#1828`, NCI-AIIMS Badsa Jhajjar Haryana, 40 Volumetric Infusion Pumps, extended `3 Dec → 17 Dec 15:00 IST`).
- **Four Newly Recovered Phase 14 Opportunities:** `GEM/2026/B/8249367` (AIIMS Jammu, 21 ICU Monitors), `GEM/2026/B/8289539` (AIIMS Jammu, 35 Volumetric Infusion Pumps), `GEM/2026/B/8305046` (Indian Army Hisar, 1 ICU Ventilator), and `GEM/2026/B/8275287` (AIIMS Jammu, 10 ICU Ventilators) — all 4 live-confirmed on `7 Dec 2026`.

### Complete `7 Dec 2026` Live Revalidation Matrix (All `20` `verified_active` Tenders)

| # | Official ID (Source) | Buyer & Verified Target Consignee | Region(s) | Confirmed Equipment & Qty | Closing (IST) | `7 Dec` Live Check (IST) & Job | Amendments / Notes |
|---|---|---|---|---|---|---|---|
| 1 | **`GEM/2026/B/8258438`** (`gem`) | GMCH Sector 32, Chandigarh (`160031`) | Chandigarh | `PATIENT_MONITORS`: **20** High End Multipara Monitor (V3) (Q2) | **`2026-12-07 12:00`** *(TODAY)* | `09:51:58` (`#1822` `complete`) | Extended `12-04 → 12-07` (`4 Dec`); `closing_24h`; Phase 13 recovery |
| 2 | **`GEM/2026/B/8280209`** (`gem`) | GMCH Sector 32, Chandigarh (`160031`) | Chandigarh | `VENTILATORS`: **8** Neonatal Ventilators (Q2) | **`2026-12-07 17:00`** *(TODAY)* | `10:01:48` (`#1827` `complete`) | None; `closing_24h` |
| 3 | `GEM/2026/B/8285478` (`gem`) | GMCH Sector 32, Chandigarh (`160031`) | Chandigarh | `PATIENT_MONITORS`: **20** Multipara Monitor - Low End (V2) (Q2) | `2026-12-08 17:00` | `10:01:53` (`#1833` `complete`) | None; `closing_3` |
| 4 | `GEM/2026/B/8033864` (`gem`) | PGIMS Rohtak (`124001`) | Haryana | `PATIENT_MONITORS`: **10** Multipara Monitor - Low End (V2) (Q2) | `2026-12-09 09:00` | `10:01:58` (`#1834` `complete`) | Extended `12-04 → 12-09` (`4 Dec`); `closing_3` |
| 5 | `GEM/2026/B/8287946` (`gem`) | GMCH Sector 32, Chandigarh (`160031`) | Chandigarh | `C_ARM`: **1** C Arm Fluoroscope X-Ray Machine (V2) (Q2) | `2026-12-09 15:00` | `10:23:05` (`#1862` `complete`) | None (`#1835` `HTTP_ERROR` retried cleanly); `closing_3` |
| 6 | `GEM/2026/B/8270154` (`gem`) | PGIMER Nehru Hospital, Sector 12, Chandigarh (`160012`) | Chandigarh | `C_ARM`: **1** C ARM with Flat Panel Detector *(BOQ CSV row 2)* | `2026-12-09 16:00` | `10:23:10` (`#1863` `complete`) | None (`#1836` `HTTP_ERROR` retried cleanly); `closing_3` |
| 7 | **`GEM/2026/B/8315522`** (`hll` + `gem`) | HLL Lifecare HP — 4 HP hospitals (Nurpur `63`, Sunder Nagar `59`, Shimla `35`, Una `7`) | Himachal Pradesh | **9 lines / 164 devices:** `INFUSION_PUMPS` (55: 25 Infusion + 30 Syringe), `DEFIBRILLATORS` (10), `PATIENT_MONITORS` (99 across 6 lines) | `2026-12-09 17:00` | `10:01:36` (`#1829` `complete`) | Dual-verified `hll_listing` + `gem_status`; `0` corrigenda; `closing_3` |
| 8 | `GEM/2026/B/8216457` (`gem`) | BBMB Irrigation Wing, Nangal Township (`140124`) | Punjab | `VENTILATORS`: **1** ICU Ventilators (V2) (Q2) | `2026-12-10 09:00` | `10:02:44` (`#1837` `complete`) | Extended `11-30 → 12-10` (`30 Nov`); `closing_3` |
| 9 | `GEM/2026/B/8267858` (`gem`) | PGIMER Nehru Hospital, Sector 12, Chandigarh (`160012`) | Chandigarh | `DEFIBRILLATORS`: **1** Defibrillator with Pacing Mode *(BOQ CSV row 2)* | `2026-12-11 11:00` | `10:02:52` (`#1838` `complete`) | None; `closing_7` |
| 10 | **`GEM/2026/B/8249367`** (`gem` + `aiims-jammu`) *(NEW)* | AIIMS Jammu, Vijaypur (`181134`) | Jammu & Kashmir | `PATIENT_MONITORS`: **21** Automated Integrated ICU Monitoring & Charting Systems (+3 CMS) | `2026-12-11 18:00` | `10:02:58` (`#1845` + `#1854` `complete`) | **Recovered in Phase 14** (Bugs #1 + #2); `closing_7` |
| 11 | `GEM/2026/B/8303377` (`gem`) | CCRAS RARI, Bantalab, Jammu (`181123`) | Jammu & Kashmir | `PATIENT_MONITORS`: **1** Multipara Monitor - Low End (V2) (Q2) | `2026-12-12 15:00` | `10:03:02` (`#1839` `complete`) | None; `closing_7` |
| 12 | **`GEM/2026/B/8289539`** (`gem` + `aiims-jammu`) *(NEW)* | AIIMS Jammu, Vijaypur (`181134`) | Jammu & Kashmir | `INFUSION_PUMPS`: **35** Volumetric Infusion Pump (Q2) | `2026-12-14 18:00` | `10:03:07` (`#1842` + `#1851` `complete`) | **Recovered in Phase 14** (Bugs #1 + #2 + baseline `NETWORK_ERROR`) |
| 13 | **`GEM/2026/B/8129042`** (`gem`) | DG AFMS (Multi-region: **15 target** / 46 total) | Punjab (`11`), Jammu & Kashmir (`4`) | `VENTILATORS`: **46** Transport Ventilators (Q2) *(15 target: Punjab 11 + J&K 4)* | `2026-12-16 15:00` | `10:03:11` (`#1830` `complete`) | None; verified dual-region target split |
| 14 | `GEM/2026/B/8051265` (`gem`) | HITES for NCI-AIIMS Badsa, Jhajjar (`124105`) | Haryana | `INFUSION_PUMPS`: **40** Volumetric Infusion Pump (Q2) | `2026-12-17 15:00` | `10:03:15` (`#1828` `complete`) | Extended `12-03 → 12-17` (`3 Dec`); cleared 4-day baseline staleness (`#1717`) |
| 15 | **`GEM/2026/B/8305046`** (`gem`) *(NEW)* | Indian Army, `***********HISSAR` | Haryana | `VENTILATORS`: **1** `01 x VENTILATOR FOR ICU` | `2026-12-17 17:00` | `10:24:14` (`#1852` + `#1865` `complete`) | **Recovered in Phase 14** (Bug #3: `"Hissar"` alias + ICU ventilator phrasing) |
| 16 | **`GEM/2026/B/8275287`** (`gem` + `aiims-jammu`) *(NEW)* | AIIMS Jammu, Vijaypur (`181134`) | Jammu & Kashmir | `VENTILATORS`: **10** ICU Ventilators (V2) (Q2) | `2026-12-17 18:00` | `10:23:18` (`#1864` `complete`) | **Recovered in Phase 14** (Bug #1; `#1846` `HTTP_ERROR` retried cleanly) |
| 17 | `GEM/2026/B/8346503` (`gem`) | DG Health & Family Welfare, Dehradun (`248001`) | Uttarakhand | `PATIENT_MONITORS`: **26** Multipara Monitor - Low End (V2) (Q2) | `2026-12-18 14:00` | `10:03:39` (`#1840` `complete`) | None |
| 18 | **`GEM/2026/B/8351141`** (`gem`) | Directorate of Sports Punjab, Yuwa Bhawan Sec 42-A (`160036`) | Punjab | `DEFIBRILLATORS`: **12** Automated External Defibrillator *(PDF P14)* | `2026-12-19 18:00` | `10:03:44` (`#1831` `complete`) | None; Phase 13 discovery |
| 19 | `GEM/2026/B/8319460` (`gem`) | DMER / PGIMS Rohtak (`124001`) | Haryana | `INFUSION_PUMPS`: **10** Volumetric Infusion Pump (Q2) | `2026-12-26 16:00` | `10:03:48` (`#1841` `complete`) | None |
| 20 | **`GEM/2026/B/8351998`** (`gem`) | SKIMS Medical College & Hospital (JVC) Bemina, Srinagar (`190018`) | Jammu & Kashmir | `PATIENT_MONITORS`: **112** Multipara Monitor - Low End (V2) (Q2) | `2027-01-04 15:00` | `10:03:53` (`#1832` `complete`) | None; Phase 13 discovery |

---

## Non-Blocking Observations for Future Hardening

1. **`verification_recovery.py:9-12` transient error parity:** Adding `HTTP_ERROR` and `UNEXPECTED_RESPONSE` to `verification_recovery.TRANSIENT` (matching `auto_verify.py:66`) and permitting stale `verified_active` tenders whose latest `recheck_status` failed transiently (`job#1717` on `8051265`) to surface in `retryable_tenders` will ensure `pending=0` / `retryable_tenders=0` remains self-consistent under transient GeM blips.
2. **Non-target delivery PIN/header polish (noise reduction only, zero missed target coverage):** Mapping non-target state capitals/cities (`560003` Bengaluru, `462020` Bhopal, `695017` Thiruvananthapuram, `743502` Kolkata, `494553` Bacheli, `814101` Dumka) and filtering Devanagari table-header fragments (`माा /` on `8335727`) would move 7 clearly non-target tenders cleanly from `likely_active`/`human_review` into `outside_target`.
