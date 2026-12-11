# Phase 10 Evidence Resolution, Legal Verification & HLL Defect Fix

**Assessment timestamp:** 2 December 2026, 10:36–10:58 IST (`Asia/Kolkata`)  
**Canonical workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Database revision:** `0037_hll_listing_verification` (`PostgreSQL 18.6`)  
**Comprehensive scan `6079ca6c-7948-4363-a80c-419552d85794`:** Finished at `2026-12-02 10:51:20 IST` (`status = partial` solely due to 8 external NIC/J&K portals under maintenance/timeout; `251` completed pages, `0` pending/running pages, `21` newly discovered tenders, `0` queued/running verification jobs).  
**Preserved invariants:** `aiims-jammu` user-disabled (`88` observations preserved, `0` scan pages), `local_scan_schedule = off`, `562` protected original documents (`420,110,825` bytes — all 535 Phase 8/9 originals + 27 new Phase 9/10 official retrievals intact), `0` weakened verification gates, `0` external communications sent, `0` modifications to `/Users/harshkhurdi/Desktop/critical-app`.

> **Runtime note:** `backend/critical_app/scans_worker.py`, `backend/critical_app/auto_verify.py`, and `backend/critical_app/overview.py` have been updated and verified via pytest and direct read-only execution against PostgreSQL. The running loopback `uvicorn` and `scans_worker` processes (started `10:01 IST`) will pick up the updated modules upon Phase 10 service restart.

---

## Executive Summary (Live State as of 2 Dec 2026, ~10:57 IST)

| Metric | Phase 9 Post-Pause (10:18 IST) | Phase 10 Post-Resolution (10:57 IST, updated `overview.py`) | Delta & Cause |
| --- | ---: | ---: | --- |
| Discovered canonical tenders | 277 | **278** | +1 (`GEM/2026/B/8230038` discovered on resumed GeM pages at `10:40:29 IST`) |
| Excluded duplicate records | 1 | **1** | Preserved (`c8dc6aae`, `GEM/2026/B/8005002` Rishikesh mirror; 0 deletions) |
| **Verified Active** | 12 | **15** | **+3** genuine GeM deadline extensions verified live during `6079ca6c`: `GEM/2026/B/8051265` (40 pumps, Haryana, 3 Dec 15:00), `GEM/2026/B/8258438` (20 monitors, Chandigarh, 4 Dec 12:00), `GEM/2026/B/8216457` (1 ventilator, Punjab, 10 Dec 09:00) |
| **Likely Active** | 6 *(peaked at 15 mid-scan)* | **0** | −4 non-device BOQ tenders canonically resolved via fail-closed `non_qualifying_boq` in `overview.py`; −11 new scan tenders resolved to `outside_target` via saved-original geography replay |
| Published Upcoming / Verified Upcoming | 1 / 0 | **1 / 0** | `2026_GMCC_148679_1` (GMC Chamba C-arm, opens 4 Dec 17:30 IST; `hptenders.gov.in` still under NIC maintenance) |
| Expired | 41 | **42** | +1 (`GEM/2026/B/8263130` synthetic HLL `listing_change` hold cleared via live job `1609`; 3 prior expired bids genuinely extended into `verified_active`) |
| Cancelled / Withdrawn | 1 | **1** | `GEM/2026/B/7610104` (SKIMS Soura 25 ICU ventilators) |
| Geography (`verified` / `outside_target` / `unverified`) | 46 / 194 / 38 | **48 / 212 / 18** | All 19 non-RA newly discovered tenders resolved cleanly to `outside_target`; only 2 new RAs (`R/780627`, `R/780599`) remain `unverified` |
| Active verification jobs (`queued` / `running`) | 14+ | **0 / 0** | `complete: 84`, `partial: 1,523`, `blocked: 2` |

---

## 1. HLL Synthetic `listing_change` Defect Fix (Section 11)

### 1.1 Exact Root Causes Identified
1. **Primary root cause — [`backend/critical_app/scans_worker.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/scans_worker.py#L138-L185) (`queue_listing_verification`):**
   - Previously checked `current.payload->field.key IS DISTINCT FROM previous.payload->field.key` across `ARRAY['url','listed_extension_date','listed_end_date','listed_closing','source_end_timestamp','linked_notices','unreviewed_related_count']`.
   - When Phase 9 added `parse_hll_datetime()` to `adapters/hll.py`, all 7 re-observed HLL tenders (`GEM/2026/B/8263130`, `8257023`, `8260473`, `8294053`, `8300546`, `8315522`, and `HLL/CMO/HCD/NE-MGPS/HP/26-27, Dt. 27.11.2026`) carried **identical** `listed_end_date_text`, `url`, `linked_notices`, and `unreviewed_related_count` as their 28 Nov / 1 Dec observations, differing **only** by newly populated derived schema fields (`listed_closing`, `listed_end_date`, `listed_start_date`).
   - Treating `NULL -> value` on derived date fields as a legal listing change stamped synthetic `legal_change_at` rows and inserted `verification_listing_changes` across all 7 tenders, pulling already-expired `GEM/2026/B/8263130` (`deadline = 2026-11-25 14:00 IST`) out of `expired`.
2. **Secondary root cause — [`backend/critical_app/auto_verify.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/auto_verify.py#L563-L568) (`claim`):**
   - `hll_listing` verification cache was keyed by `step["url"] + "#hll-v1:" + ref`. Because HLL rows paginate down the register over time (`.../p/4` on 28 Nov → `.../p/5` on 2 Dec), `initialize()` queued two separate `hll_listing` steps (`p/4` and `p/5`), and `fetch_listing("hll_listing", ...)` executed two redundant uncached 5-page HLL crawls back-to-back, causing job `1534`'s `p/5` step on `8263130` to hit `TIMEOUT` and leave the synthetic hold uncleared.

### 1.2 Surgical Fixes Implemented
- **[`backend/critical_app/scans_worker.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/scans_worker.py#L138-L185):**
  - Joins `tenders t ON t.id = current.tender_id` inside `queue_listing_verification`.
  - Suppresses `IS DISTINCT FROM` **strictly** for `field.key IN ('listed_end_date','listed_closing','source_end_timestamp')` when `previous.payload->field.key` was absent/`null`, `current.payload->field.key` is newly populated, AND **either**:
    1. `previous.payload->>'listed_end_date_text'` was non-empty and its whitespace-normalized text is **identical** to `current.payload->>'listed_end_date_text'` (pure parser schema enrichment from unchanged official text); **or**
    2. `t.deadline_verified AND t.deadline <= transaction_timestamp()` (already expired tender) AND the newly populated date is `<= least(t.deadline_date, today_IST)` (historical past closing date, not a future extension).
  - Also explicitly detects changes in whitespace-normalized `listed_end_date_text` when both prior and current observations carry it.
  - **Never suppresses** `url`, `listed_extension_date`, `linked_notices`, `unreviewed_related_count`, any change where a prior structured date existed and shifted, any newly populated date on a non-expired tender lacking prior unchanged `listed_end_date_text`, or any future extension on an already-expired tender.
- **[`backend/critical_app/auto_verify.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/auto_verify.py#L24-L28), [L563-L568](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/auto_verify.py#L563-L568):**
  - Shares the 10-minute `hll_listing` verification cache key across all HLL register pages via `HLL_LISTING + "#hll-v1:" + ref` (each `hll_listing` step still writes `corrigenda_listing` evidence under its own `step["url"]`, so `pending_tender_legal_review` clearance semantics remain 100% intact with half the portal traffic).

### 1.3 Live Re-Verification Proof (`GEM/2026/B/8263130`) & Regression Tests
- Enqueued live `POST /verification/jobs` (`{"action":"verify","tender_id":"e9443a28-baac-4b5d-a057-98bbebc2bb15"}`) → **Job `1609`** completed at `2026-12-02 10:55:24 IST`:
  - `document` (`showbidDocument/10153273`): `complete`
  - `document` (`lifecarehll.com/file/download/reference/192d80a8...`): `complete`
  - `hll_listing` (`.../tender/index/p/4`): `complete`
  - `hll_listing` (`.../tender/index/p/5`): `complete`
  - (`gem_status` returned expected `HTTP_ERROR` because the bid expired on `25-11-2026 14:00 IST` and is no longer an ongoing GeM bid.)
- **Result:** `pending_tender_legal_review` holds for `GEM/2026/B/8263130` cleared to **`[]`** (0 holds), and `8263130` returned cleanly to `buckets = ["discovered", "expired"]`.
- *(Historical note: 3 non-qualifying HLL observations — `GEM/2026/B/8294053`, `GEM/2026/B/8300546`, and `HLL/CMO/HCD/NE-MGPS/HP/26-27` — were stamped at `10:01–10:03 IST` prior to this fix and retain their historical `source_observations.legal_change_at` timestamps untouched per zero-manual-DB-mutation policy; their `document` steps are `ITEM_UNCONFIRMED` and none is a qualifying tender. Future scans under the fixed `scans_worker.py` will never generate synthetic holds.)*
- **Regression tests added in [`backend/tests/test_hll_hp_delivery.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/tests/test_hll_hp_delivery.py#L458-L699):**
  1. `test_hll_schema_enrichment_and_expired_history_suppress_synthetic_listing_change` — reproduces `8263130`, live `8315522`, and textless expired `8260473`; proves `0` synthetic holds and `expired` bucket preservation.
  2. `test_hll_genuine_listing_changes_and_amendments_still_trigger_legal_holds` — proves all 4 genuine cases (expired tender extended into future during schema upgrade, live tender gaining a material corrigendum link in `linked_notices`, live tender gaining a newly published date without prior raw text, structured date shift) still create `listing_change` holds and queue `verify`.
  3. `test_hll_paginated_listing_steps_share_cache_and_clear_hold` — proves `p/4` + `p/5` share a single HLL register crawl and cleanly clear the hold.

---

## 2. Canonical Reconciliation of All `Likely Active` Tenders (Section 6)

### 2.1 Root Cause of the 4 Non-Device `Likely Active` Tenders
In [`backend/critical_app/overview.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/overview.py#L244-L265), `likely_active` excluded proven non-qualifying geography (`not outside`) and reverse auctions (`not auction`), **but lacked a symmetric proven-negative equipment check**. Consequently, tenders whose complete official GeM bid original PDF **and** complete official BOQ CSV (`role = 'boq_line_items'`) had both been retrieved and fully extracted with zero qualifying critical-care devices remained in `likely_active` purely because `review_state = 'review'`.

### 2.2 Fail-Closed Canonical Fix in `overview.py`
Added `non_qualifying_boq` in [`backend/critical_app/overview.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/overview.py#L154-L168), [L209-L265](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/overview.py#L209-L265), [L360-L418](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/overview.py#L360-L418). A tender is marked `non_qualifying_boq = true` (excluded from `likely_active` while remaining in `discovered`, `awaiting_verification`, and `status = 'review'` with all observations, documents, items, and review history 100% preserved) **only when every fail-closed condition holds**:
1. Zero `confirmed` rows in `tender_items`.
2. At least one official retrieved primary document exists, and **all** primary documents extracted cleanly with zero items, complete `sheet_coverage`, and zero error/cap/OCR/unread notes.
3. At least one official `boq_line_items` attachment is `downloaded`, `extracted`, and `relevant = false`.
4. **No** linked attachment on the tender (of any role) is `relevant = true`, in `('pending','queued','running','failed','blocked')`, or has `extraction_state <> 'extracted'`; and **no** `boq_line_items` or `boq_document` attachment has items, incomplete `sheet_coverage`, or error/cap/OCR/unread notes.
5. Zero unresolved `amendment` or `listing_change` holds in `pending_tender_legal_review`.

Also added a defensive guarantee in `describe_tender()` ensuring **every** tender entering `likely_active` exposes at least one explicit missing verification condition in `verification_reasons`.

### 2.3 Complete Reconciliation Table (All 4 Audited Non-Device + All 11 Scan-`6079ca6c` Candidates → **0 Remaining**)

| Cohort & Tender ID | Verified Deadline (IST) | Equipment / BOQ Proof | Delivery Geography | Previous Bucket | Final Disposition (Updated `overview.py`) | Explicit Missing / Disqualifying Condition |
| --- | --- | --- | --- | --- | --- | --- |
| **Prior #1:** `GEM/2026/B/8304866` | `2026-12-02 11:00` | Complete BOQ CSV (`201378f2`, 5 lines): Patient Monitor Simulator, Adopter, SpO2 Simulator, IBP & Temp cables (0 devices) | Punjab (Bathinda) | `likely_active` | **Exited `likely_active`** (`awaiting_verification` / `review`; expires 11:00 IST) | Complete official BOQ and bid original established no qualifying critical-care equipment (calibration simulators & cables only). |
| **Prior #2:** `GEM/2026/B/8156522` | `2026-12-02 19:00` | Complete BOQ CSV (`a9cc5c57`, 18 lines): ventilator flow meter/safety guard, antiseptics, catheters, batteries, ECG cables, urine bags (0 devices) | Punjab (Jalandhar) | `likely_active` | **Exited `likely_active`** (`awaiting_verification` / `review`) | Complete official BOQ and bid original established no qualifying critical-care equipment (spares & consumables only). |
| **Prior #3:** `GEM/2026/B/8310386` | `2026-12-04 12:00` | Complete BOQ CSV (`ad3fb154`, 7 lines): IR lamp, vein finder, IV fluid warmer, stapler, scissor, mannequin, suturing kit (0 devices) | J&K (Kupwara) | `likely_active` | **Exited `likely_active`** (`awaiting_verification` / `review`) | Complete official BOQ and bid original established no qualifying critical-care equipment (unrelated general medical items). |
| **Prior #4:** `GEM/2026/B/8298167` | `2026-12-04 13:00` | Complete BOQ CSV (`2ec19335`, 6 lines): 30-inch SS 304 roof exhaust Turbo Ventilator + FRP base plate + installation (0 devices) | Punjab (Gurdaspur) | `likely_active` | **Exited `likely_active`** (`awaiting_verification` / `review`) | Complete official BOQ and bid original established no qualifying critical-care equipment (building roof exhaust hardware). |
| **Scan `6079ca6c` #1–#11:** `8331601`, `8232619`, `8318265`, `8332115`, `8339337`, `8297666`, `8318177`, `8333339`, `8296333`, `8315059`, `8332651` *(incl. the 2 candidates visible at 10:18 IST)* | `2026-12-05` to `2026-12-21` | 10 confirmed devices (`PATIENT_MONITORS`, `C_ARM`, `VENTILATORS`) + 1 generic package (`8339337`, UPRVUNL `Med Equipment 1..10`) | All **11 / 11** verified **`outside_target`** (Gujarat `387002`, Maharashtra `400093`/`425201`/`440001`, Jharkhand `815301`, Karnataka `573116`, UP `231219`/`209101`, Bihar `848101`, Tamil Nadu `641105`) | Briefly `likely_active` while PINs were unverified | **Exited `likely_active`** (`awaiting_verification`, `outside_target`) | Documented delivery destinations are outside the six target regions (resolved via saved-original replay jobs `1598–1608`). |

**Regression tests added in [`backend/tests/test_likely_active.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/tests/test_likely_active.py):** 11 tests verifying complete non-qualifying BOQ exit with 100% history preservation, all 8 fail-closed boundary conditions (missing BOQ CSV, pending BOQ, capped spreadsheet, unreadable BOQ PDF, primary PDF OCR failure, unextracted extra attachment, pending amendment, pending listing change), explicit missing-condition invariants for every remaining `likely_active` shape, and outside-target / reverse-auction exclusion.

---

## 3. Resolution of Remaining Urgent Cases (Section 5)

### 3.1 `GEM/2026/B/8064986` — AIIMS Vijaypur, Jammu (30 Bi-Phasic Defibrillators, Closing 9 Dec 18:00 IST)

#### Complete Official Package Audited (Public GeM Only; `aiims-jammu` Kept Disabled)
| Document | Official Public GeM URL | Pages / Size | SHA-256 |
| --- | --- | ---: | --- |
| Original Bid Document (`9925584.pdf`, dated `01-10-2026`) | `https://bidplus.gem.gov.in/showbidDocument/9925584` | 13 pp. / 151,331 B | `8c2a434d3dc48b3cee81800e77c0eef9b3d03dad10cc757b76601e45171786b1` |
| Original Buyer Added ATC (`FSATC_096d1c92...AIIMSBUYER1.pdf`) | `https://fulfilment.gem.gov.in/contract/slafds?fileDownloadPath=SLA_UPLOAD_PATH/2026/Sep/GEM_2026_B_8064986/CLM0010/FSATC_096d1c92-5899-49fc-86371789995929512_AIIMSBUYER1.pdf` | 19 pp. / 705,979 B | `bceaade218ac188839be223c2bf69db8f11bcd48bc0234e806849295f5a7bb71` |
| Pre-Contract Integrity Pact (`Integr_de709484...AIIMSBUYER1.pdf`, **unchanged** in C3) | `https://fulfilment.gem.gov.in/contract/slafds?fileDownloadPath=SLA_UPLOAD_PATH/2026/Sep/GEM_2026_B_8064986/CL10360/Integr_de709484-4ce5-41bc-8cac1789995833074_AIIMSBUYER1.pdf` | 6 pp. / 668,990 B | `87a3cf429150360cb2174e3eb2f62f1fbe21604730aeee6a979da16063d87efe` |
| Bid Corrigendum `GEM/2026/B/8064986-C3` (dated `27-11-2026`) | `https://bidplus.gem.gov.in/bidding/bid/showcorrigendumpdf/4803967/9925584` | 3 pp. / 52,882 B | `f2981f0d5822edc7ae03958f7dda42207dfca8e1fe53162d06f3c6185d487cd6` |
| C3 Buyer-Uploaded Representation Reply (`Corrig_d71d2790...AIIMSBUYER1.pdf`, scanned 4 pp.) | `https://fulfilment.gem.gov.in/contract/slafds?fileDownloadPath=SLA_UPLOAD_PATH/2026/Nov/GEM_2026_B_8064986/CLM0010/Corrig_d71d2790-3a4e-455b-bd721795767493792_AIIMSBUYER1.pdf` | 4 pp. / 681,223 B | `995517d143b5a32f2e154d48364d65cab9c3e63f8c61abcaf7511409216a1673` |
| GeM Corrigendum Action HTML (`viewCorrigendum/9925584`, re-checked `10:45 IST`) | `https://bidplus.gem.gov.in/bidding/bid/viewCorrigendum/9925584` | 9,100 B | `aaf0b1c17a12fac0b46cc09495c721e653d2ed8b59667e11e071396773341c57` |

#### Machine-Verifiable Fields & Exact Changes Summary
- **Deadline Change (`viewCorrigendum/9925584`, `span_4803938` issued `2026-11-27 13:35:44 IST`):** Extended from `22-10-2026 18:00:00 IST` → **`09-12-2026 18:00:00 IST`** (Bid Opening `23-10-2026 18:00:00 IST` → **`10-12-2026 18:00:00 IST`**). Corroborated live on GeM ongoing bids (`final_end_date_sort = 2026-12-09T18:00:00Z`).
- **Quantity / Delivery / Consignee — UNCHANGED:** `30` Bi-Phasic Defibrillators (`Defibrillator (Q2)`), consignee `Shagun Ganotra, 181134, All India Institute Of Medical Science, Vijaypur, Jammu, 181134` (`jammu-and-kashmir`), delivery `60` days, training `20` employees for `2` days (`9925584.pdf` pp. 1, 7, 9).
- **Commercial / Eligibility / Integrity Pact — UNCHANGED in C3 text (`8064986-C3` pp. 1–2 verbatim identical to `9925584.pdf` pp. 8–10 on Clauses 1–17):** Bidder avg turnover `₹70 Lakh` (3 yrs), OEM avg turnover `₹240 Lakh` (3 yrs), Past Experience `3 yrs`, Past Performance `50%`, MSE/Startup turnover relaxation `Yes | Complete`, EMD `₹2,95,500` (SBI / FDR / surety bond in favour of `ED & CEO, AIIMS Vijaypur, Samba, J&K-181134`), ePBG `5.00%` (`26 months`), **Class 1 / Class 2 Local Suppliers only** (MII `L1+20%` up to 50%; MSE `L1+15%` up to 25%), Bid-to-RA enabled (`H1-Highest Priced Bid Elimination`), Option Clause `±50%`, Warranty `2 Years` + Post-Warranty CMC `8 Years` (`3%–25%` on GeM p. 6). Buyer contacts (`9925584.pdf` p. 1): Buyer `sanjaygarg.545y@gov.in`, HOD `jgoswami.dad@nic.in`.
- **Technical Specification Changes (`Corrig_d71d2790...pdf`, 15 vendor representation rows across pp. 1–4, visually inspected):**
  - **3 Accepted Amendments (`Agree`, across 5 rows):**
    1. **Display Size (`FSATC` p. 1 Point 2 → `Corrig_d71d2790...pdf` p. 1 Rows 1 & 2):** Relaxed from *"minimum 8 inch or more"* → **"Minimum display size amended to 6 to 8 inches or more, with the specified display functionality retained."**
    2. **Trend Memory (`FSATC` p. 1 Point 14 → `Corrig_d71d2790...pdf` p. 2 Rows 5 & 9):** Relaxed from *"72 hrs graphical as well as tabular memory for all parameters"* → **"Memory requirement amended from 72 hours to 24 hours or more."**
    3. **CPR Feedback (`FSATC` p. 1 Point 20 → `Corrig_d71d2790...pdf` p. 3 Row 10):** Original *"Upgradable to CPR Feedback with Realtime feedback of Depth and Rate of CPR"* vs vendor query *"Shall provide real-time audiovisual CPR feedback for compression rate and depth, with CPR Dashboard or equivalent CPR quality display"* → Buyer marked **`Agree`**: **"Include the proposed CPR feedback functionality in the finalized specification."**
  - **10 Rejected Representations (`Disagree`, original requirements retained):** Row 3 (p. 1: 4 simultaneous ECG waveforms retained), Row 4 (p. 1: energy selection on **both** paddles and unit retained), Row 6 (p. 2: Upgradable to Dual IBP retained), Row 7 (p. 2: Upgradable to Dual Temperature retained), Row 8 (p. 2: Upgradable to 12-Lead ECG from 10-Lead cable retained), Row 11 (p. 3: post-event CPR recording not added), Row 12 (p. 3: `2–200 J or more` retained; rejected `1–360 J`), Row 13 (pp. 3–4: battery backup `up to 2 hours or at least 50 shocks` retained; rejected `5 hrs / 200 shocks`), Row 14 (p. 4: charging time `< 5 seconds up to 200 J` retained; rejected `up to 7 s`), Row 15 (p. 4: 12-lead ECG upgradability unchanged).

#### Exact Legal / Technical Issues Requiring Human / Buyer Judgment
| # | Issue | Exact Wording, Document & Page Citation | Judgment Needed |
| --- | --- | --- | --- |
| **1** | **Clause 18 ATC Overwrite Hazard** | `8064986-C3` p. 1 (*"Following terms and conditions supersede all existing 'Buyer added Bid Specific Terms and conditions'..."*) & p. 3 (*"*This document shall overwrite all previous versions of Bid Specific Additional Terms and Conditions."*) replaces Clause 18's 19-page `FSATC_096d1c92...pdf` with **only** the 4-page representation table `Corrig_d71d2790...pdf` without re-attaching the consolidated specifications, 21-item checklist, 30 ATC clauses, or 5 annexure forms. | Confirm whether `FSATC` pp. 1–19 remains binding as modified by the 3 accepted rows in `Corrig_d71d2790...pdf` and that all 5 `FSATC` annexures (MAF, Non-Blacklisting, Fall Clause, GFR 144(xi), Local Content) must still be submitted. |
| **2** | **CPR Feedback: Mandatory in Base Supply vs. Upgradable** | `FSATC` p. 1 Bullet 20 (*"Upgradable to CPR Feedback with Realtime feedback of Depth and Rate of CPR"*) vs `Corrig_d71d2790...pdf` p. 3 Row 10 (*"Shall provide real-time audiovisual CPR feedback for compression rate and depth, with CPR Dashboard or equivalent CPR quality display"* → `Agree`: *"Include the proposed CPR feedback functionality in the finalized specification."*). | Clarify whether real-time audiovisual CPR feedback + CPR Dashboard/equivalent is now **mandatory in the base supply** (with feedback sensors/pads included in bid pricing for all 30 units) or remains optional/upgradable. |
| **3** | **Warranty / CAMC / Uptime / CMC-PBG Contradictions** | `9925584.pdf` p. 6 (`2 Year` warranty + `8 Year` CMC `3%–25%`), p. 7 STC Cl. 6 & p. 11 CMC Cl. 1 (**`98%` uptime**, consumables **excluded** from CMC, **quarterly** payment), p. 12 CMC Cl. 10 (CMC PBG `2.5%–10%` of **total CMC Charges**) vs `FSATC` p. 2 Cl. A.2 (*"Warranty period of 2 years and comprehensive warranty will be for 8 years"*), Cl. A.3 (CAMC years 3–10), p. 9 Cl. 14(c) & p. 13 Cl. 26(a)/(d)/(e)/(g) (`2/3/5 years` template including **all consumables/accessories**, free lifetime supply of unquoted items, **`95%` uptime** + `0.25%/day` cash penalty, **six-monthly/yearly** payment, CMC PBG `2.5%` of **equipment cost**). | Resolve conflicting uptime (`98%` vs `95%`), consumable inclusion in CAMC, CMC PBG base (CMC cost vs equipment cost), and payment cadence under GeM Disclaimer Cl. 12 (`8064986-C3` p. 3). |
| **4** | **Handwritten CDSCO Mandate, ICMED & Blank Turnover Clause** | `FSATC` p. 1 (*"Company Should be ICMED"*), p. 2 Section B (*"System should have European CE or US FDA or BIS quality certification."* with **handwritten blue-ink annotation `"CDSCO is mandatory"`**), and p. 14 Cl. 30(f) (unedited blank *"Rs____ Lakh Annual Turnover in any two consecutive financial years"* vs `9925584.pdf` p. 1 `70 Lakh` 3-year average). | Verify bidder/OEM holds mandatory valid CDSCO license + ICMED + CE/FDA/BIS, and confirm `9925584.pdf` p. 1 turnover (`70L`/`240L`) governs over blank Cl. 30(f). |
| **5** | **Internal Defibrillation & ECG Lead Spec Mismatch** | `9925584.pdf` p. 6 (`Internal defibrillation: Yes`, `ECG monitoring: Using 3 lead`) vs `FSATC` p. 1 (`Upgradable to internal defibrillation`, `ECG Cable 5 lead – 1` + upgradable to 12-lead). | Confirm catalog matching / technical compliance for 5-lead ECG cable and upgradable (vs built-in) internal defibrillation under `9925584.pdf` p. 7 (*Final Specifications*) and GeM Disclaimer Cl. 12. |

**Legal Gate Disposition:** All machine-verifiable fields are resolved (`confirmed`, `jammu-and-kashmir`, `30` defibrillators, exact deadline `2026-12-09 18:00:00 IST`). **`GEM/2026/B/8064986` MUST remain held out of `verified_active`** (`material_review = true`, `pending_tender_legal_review` hold on `viewCorrigendum/9925584`) until human legal/technical sign-off on the 5 items above.

---

### 3.2 `GEM/2026/B/8005002` — AIIMS Rishikesh / Kichha (109 Syringe Infusion Pumps, Closing 7 Dec 11:00 IST)
- **Delta check only (`2026-12-02 ~10:45 IST`, no Phase 9 repetition):**
  - GeM `viewCorrigendum/9856752` (`sha 9ad27b5f5ba3100b9f92291bf0810d84339711826e62d08b37b12b9e8e32fe86`, 9,604 B): unchanged 3 events (`2026-11-04 12:02:36` extension to 17 Nov; `2026-11-04 12:04:16` C3 download `4735888/9856752`; `2026-11-16 10:44:09` extension to `2026-12-07 11:00:00`).
  - AIIMS Rishikesh `https://aiimsrishikesh.edu.in/a1_1/?page_id=2525` (`184` rows, `sha 8bb5f419b09405293a4652ae8b02fd57bc106d5ec60e1fcbb69ad7834e7941e0`): unchanged 3 linked notices (`Bid Finalization (9)`, `GeM-Bidding-Corr-9856752-3.pdf`, `Bid Finalization (10)`).
- **Result:** **Zero newer official clarifications published** on Clauses 5 (flow rate `1,200` vs `1,500–2,000 mL/h`), 7 (bolus rate), or 16 (`3%–5%` CAMC incl. GST vs GeM `3%–25%`). Canonical GeM record `06b85426` retains `uttarakhand` delivery, `material_review = true`, both amendment holds, and the buyer-clarification requirement (draft questions & official contacts remain ready in [`docs/phase9-evidence-resolution.md`](phase9-evidence-resolution.md); nothing sent). Redundant mirror `c8dc6aae` remains `excluded` with `0` deletions.

### 3.3 `GEM/2026/B/7942368` — GeM Global Tender Enquiry (Closing 3 Dec 15:00 IST)
- **Current status & legal verification gate check:**
  - `deadline = 2026-12-03 15:00:00+05:30` (`deadline_verification = exact`, `auto_verification_conflict = false`, `0` `pending_tender_legal_review` holds).
  - Live Job `1492` (`2026-12-02 00:43:47 IST`): `gem_status` `complete` (authoritative 4-step date extension chronology from `viewCorrigendum/9784325`, `gem_corrigendum_result = extension`, 0 material corrigenda, corroborated on both `bidplus.gem.gov.in` and `bidplus-global.gem.gov.in`); `gte_status` `partial / AMENDMENT_REVIEW` (`procurement_stage = "GTE ongoing listing · independent legal review pending"`).
- **Explicit reasons why `GEM/2026/B/7942368` is NOT eligible for `verified_active` (3 independent gates):**
  1. **`outside_target` delivery geography:** Contractual consignee is **Department of Pulmonary Medicine, AIIMS Raipur, Chhattisgarh** — outside all six target regions (Punjab, Chandigarh, Haryana, Himachal Pradesh, Uttarakhand, Jammu & Kashmir).
  2. **Unconfirmed equipment line (`review_state = 'review'` / `ITEM_UNCONFIRMED`):** Listed under generic `GlobalTenderCategory (Q3)` (Flat Panel Mobile C-arm & Fluoroscopy System) without a confirmed standard GeM line item.
  3. **Independent GTE legal review gate (`gte_status = partial / AMENDMENT_REVIEW`):** GTE portal listing does not independently establish full amendment/cancellation/withdrawal clearance.

### 3.4 `2026_GMCC_148679_1` — GMC Chamba C-arm (Opens 4 Dec 17:30 IST)
- **Coordinated single check (zero duplicate polling):** Confirmed with `p10-sources-holdout` (`2026-12-02 10:38:07 IST`) that `hptenders.gov.in/nicgep/app` (along with the other 6 NIC eProcurement portals) still returns `HTTP 302 → Announcement.html` (`REDIRECT_DISALLOWED`, NIC portal maintenance).
- **Disposition:** Safely retained in **`Published Upcoming`** (`0` `verified_upcoming`, `buckets = ["discovered", "published_upcoming", "awaiting_verification"]`, saved window `2026-12-04 17:30 IST` → `2026-12-17 12:00 IST`). Must remain `Published Upcoming` until submission opens on `2026-12-04 17:30 IST`, `hptenders.gov.in` exits maintenance, `Tendernotice_1.pdf`/`C-ArmTender.pdf`/`BOQ_222525.xls` are verified, and all legal/corrigendum gates pass.

### 3.5 Note on Current `Verified Active` (`15`) & Extended Target-Region Hold (`GEM/2026/B/7925826`)
- Resuming scan `6079ca6c` surfaced **3 genuinely extended target-region bids** that passed every automated legal/corrigendum/delivery gate into `verified_active` (`12 → 15`):
  - `GEM/2026/B/8051265` — HLL Infra Tech Services Ltd, **40 Syringe/Infusion Pumps**, **Haryana**, extended to **`2026-12-03 15:00 IST`** (verified `10:46:33 IST`).
  - `GEM/2026/B/8258438` — GMCH Chandigarh, **20 Multiparameter Patient Monitors**, **Chandigarh**, extended from 1 Dec 12:00 → **`2026-12-04 12:00 IST`** (verified `10:21:32 IST`).
  - `GEM/2026/B/8216457` — Bhakra Beas Management Board, **1 Ventilator**, **Punjab**, extended to **`2026-12-10 09:00 IST`** (verified `10:20:32 IST`).
- Scan `6079ca6c` also captured an extension on `GEM/2026/B/7925826` (AIIMS Rishikesh, **22 High-End Multipara Monitors**, **Uttarakhand**, extended to `2026-12-22 17:00 IST`), which remains properly held out of `verified_active` under `MATERIAL_AMENDMENT_REVIEW` + `listing_change` (job `1580`).

---

## 4. Complete Tender-by-Tender Disposition of All 21 Newly Discovered Tenders from Scan `6079ca6c` (Section 4)

All **20** tenders discovered prior to the 10:18 IST pause **plus 1 additional tender (`GEM/2026/B/8230038`)** discovered on the resumed GeM pages (`10:40:29 IST`) completed official verification (`0` queued, `0` running, `0` transient errors; `GEM/2026/B/8047555`'s initial transient `HTTP_ERROR` in job `1589` was cleanly resolved via live `recheck_status` job `1610`). **None of the 21 qualifies for `verified_active`** (19 are verified `outside_target` across 8 non-target states/UTs; 2 are scheduled GeM Reverse Auctions for DMET Uttar Pradesh).

| # | Tender ID | Source | Equipment | Family | Qty | Buyer | Consignee | Delivery Location (Verified) | Deadline (IST) | Status | Corrigenda | Evidence (File / SHA / Job) | Outcome |
| ---: | --- | --- | --- | --- | ---: | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `GEM/2026/B/8332182` | `gem` | Syringe Infusion Pump (Q2) | `INFUSION_PUMPS` | 20 | Dr. RML Hospital, New Delhi | Jasbir Singh | `110001`, Dr. RML Hospital, New Delhi (**Delhi** — `outside_target`) | `2026-12-22 09:00` | `open` | `none` | `10233485.pdf` (`ff28cf579b3b`), Job `1539` | `outside_target` (not eligible) |
| 2 | `GEM/2026/R/780627` | `gem` | Syringe Infusion Pump *(RA parent `GEM/2026/B/8141730`)* | `INFUSION_PUMPS` *(cand.)* | 45 *(RA cover)* | DMET Uttar Pradesh (Prayagraj) | Not printed on RA cover | `unverified` (RA cover omits consignee; buyer UP) | RA `02-12 18:00` → `03-12 18:00` *(auto-ext)* | `unknown` (`RA_STAGE_UNVERIFIED`) | N/A (RA) | `10241344.pdf` (`07055c67bec8`), Job `1540` | Reverse Auction excluded from open competitive bids |
| 3 | `GEM/2026/B/8331601` | `gem` | Multipara Monitor - Low End (V2) (Q2) | `PATIENT_MONITORS` | 6 | Kheda District Panchayat | Manat Dipakkumar Lalubhai | `387002`, Kheda District Panchayat, Nadiad (**Gujarat** — `outside_target`) | `2026-12-10 15:00` | `open` | `none` | `10232801.pdf` (`5e0b2a883d4c`), Jobs `1558`/`1598` | `outside_target` (not eligible) |
| 4 | `GEM/2026/B/8232619` | `gem` | C Arm Fluoroscope X-Ray Machine (V2) (Q2) | `C_ARM` | 1 | ESIC (West Zone) | Mittal Roopin Joshi | `400093`, ESIC Medical College & Hospital, Andheri East, Mumbai (**Maharashtra** — `outside_target`) | `2026-12-12 15:00` | `open` | `none` | `10118405.pdf` (`274848f8f063`), Jobs `1561`/`1599` | `outside_target` (not eligible) |
| 5 | `GEM/2026/B/8318265` | `gem` | C Arm Fluoroscope X-Ray Machine (V2) (Q2) | `C_ARM` | 1 | DC Office Giridih | Mukesh Kumar | `815301`, DC Office Giridih (**Jharkhand** — `outside_target`) | `2026-12-07 14:00` | `open` | `none` | `10217188.pdf` (`3bbd69b60100`), Jobs `1562`/`1600` | `outside_target` (not eligible) |
| 6 | `GEM/2026/B/8332115` | `gem` | C Arm Fluoroscope X-Ray Machine (V2) (Q2) | `C_ARM` | 1 | Mysuru / Health Dept. | Dharanesh B | `573116`, Taluk General Hospital, Channarayapatna, Hassan (**Karnataka** — `outside_target`) | `2026-12-10 16:00` | `open` | `none` | `10233406.pdf` (`247482bfdf48`), Jobs `1560`/`1601` | `outside_target` (not eligible) |
| 7 | `GEM/2026/B/8339337` | `gem` | Generic `Med Equipment 1..10` (`ITEM_UNCONFIRMED`, est. ₹2.75L) | None *(unconfirmed)* | 111 *(BOQ)* | UPRVUNL Lucknow | Dr. Pradeep Kumar Singh | `231219`, Obra Thermal Power Plant, Sonbhadra (**Uttar Pradesh** — `outside_target`) | `2026-12-11 20:00` | `open` | `none` | `10241675.pdf` (`9d8254208893`), Jobs `1563`/`1602` | `outside_target` & `ITEM_UNCONFIRMED` (not eligible) |
| 8 | `GEM/2026/B/8297666` | `gem` | High End Multipara Monitor (V3) (Q2) | `PATIENT_MONITORS` | 8 | Central Railway | Mattipalli Vineela | `425201`, Divisional Railway Hospital, Bhusawal (**Maharashtra** — `outside_target`) | `2026-12-05 13:00` | `open` | `none` | `10193226.pdf` (`a0dc76fdde5a`), Jobs `1572`/`1603` | `outside_target` (not eligible) |
| 9 | `GEM/2026/B/8311917` | `gem` | High End Multipara Monitor (V3) (Q2) | `PATIENT_MONITORS` | 1 | Commissionerate of Technical Education | Parmar Ghanshyam Dalsukhbhai | `382028`, Govt. Engg. College, Sector-28, Gandhinagar (**Gujarat** — `outside_target`) | `2026-12-15 21:00` | `open` | `none` | `10209768.pdf` (`5246d1db9ddb`), Job `1571` | `outside_target` (not eligible) |
| 10 | `GEM/2026/B/8330588` | `gem` | High End Multipara Monitor (V3) (Q2) | `PATIENT_MONITORS` | 6 | DMET Uttar Pradesh | Ashish Kumaar Gaur | `274304`, Autonomous State Medical College, Kushinagar (**Uttar Pradesh** — `outside_target`) | `2026-12-21 12:00` | `open` | `none` | `10231575.pdf` (`93edd9073b22`), Job `1573` | `outside_target` (not eligible) |
| 11 | `GEM/2026/B/8206030` | `gem` | Multipara Monitor - Low End (V2) (Q2) | `PATIENT_MONITORS` | 8 | ESIC | Bhanu Pratap | `495677`, ESIC Hospital Dingapur, Korba (**Chhattisgarh** — `outside_target`) | `2026-12-21 12:00` | `open` | `none` | `10087557.pdf` (`c6ef0c4621a8`), Job `1581` | `outside_target` (not eligible) |
| 12 | `GEM/2026/B/8318177` | `gem` | Multipara Monitor - Low End (V2) (Q2) | `PATIENT_MONITORS` | 12 | Central Railway | Shubhangee Ajay Sakhare | `440001`, DRM Office Central Railway, Kingsway, Nagpur (**Maharashtra** — `outside_target`) | `2026-12-12 11:00` | `open` | `none` | `10217093.pdf` (`8f5d461b6137`), Jobs `1583`/`1604` | `outside_target` (not eligible) |
| 13 | `GEM/2026/B/8333339` | `gem` | Multipara Monitor - Low End (V2) (Q2) | `PATIENT_MONITORS` | 2 | Directorate of Medical Education | Jeyasingh T | `641105`, Singanallur, Coimbatore (**Tamil Nadu** — `outside_target`) | `2026-12-21 17:00` | `open` | `none` | `10234810.pdf` (`4ec001eaf1a9`), Jobs `1582`/`1605` | `outside_target` (not eligible) |
| 14 | `GEM/2026/B/8296333` | `gem` | C Arm Fluoroscope X-Ray Machine (V2) (Q2) | `C_ARM` | 1 | East Central Railway | Swathi S | `848101`, Railway Hospital, ECR, Samastipur (**Bihar** — `outside_target`) | `2026-12-12 09:00` | `open` | `none` | `10191611.pdf` (`c25bbe8b8e1c`), Jobs `1584`/`1606` | `outside_target` (not eligible) |
| 15 | `GEM/2026/B/8315059` | `gem` | C Arm Fluoroscope X-Ray Machine (V2) (Q2) | `C_ARM` | 1 | DMET Uttar Pradesh | Shweta Sharma | `209101`, Autonomous State Medical College, Kanpur Dehat (**Uttar Pradesh** — `outside_target`) | `2026-12-10 17:00` | `open` | `none` | `10213445.pdf` (`88f73ca71c2c`), Jobs `1585`/`1607` | `outside_target` (not eligible) |
| 16 | `GEM/2026/B/7769352` | `gem` | ICU Ventilators (V2) (Q2) | `VENTILATORS` | 6 | Dr. RML Hospital, New Delhi | Harikesh Meena | `110001`, Dr. RML Hospital, New Delhi (**Delhi** — `outside_target`) | `2026-08-25 11:00` *(orig; corr. out-of-order)* | `unknown` | `AMENDMENT_REVIEW` (`gem_corrigendum_pending`) | `9586645.pdf` (`88c2f0e87f4c`), Job `1588` | `outside_target` & material/corrigendum review |
| 17 | `GEM/2026/B/8047555` | `gem` | ICU Ventilators (V2) (Q2) | `VENTILATORS` | 6 | AIIMS (Mangalagiri) | Grandhi Vinod Kumar | `522503`, AIIMS Mangalagiri, Guntur (**Andhra Pradesh** — `outside_target`) | `2026-12-16 09:00` *(ext. from 20 Oct)* | `unknown` | `extension_with_material_review` (`MATERIAL_AMENDMENT_REVIEW`) | `9905594.pdf` (`d2ddf0f40242`), Jobs `1589`/`1610` | `outside_target` & material amendment hold |
| 18 | `GEM/2026/B/8303283` | `gem` | ICU Ventilators (V2) (Q2) | `VENTILATORS` | 2 | DMET Uttar Pradesh | Shanthosh Kanna V E | `206122`, Autonomous State Medical College, Auraiya (**Uttar Pradesh** — `outside_target`) | `2026-12-22 17:00` | `open` | `none` | `10199712.pdf` (`1617910c1da9`), Job `1586` | `outside_target` (not eligible) |
| 19 | `GEM/2026/B/8332651` | `gem` | ICU Ventilators (V2) (Q2) | `VENTILATORS` | 1 | DMET Uttar Pradesh | Shweta Sharma | `209101`, Autonomous State Medical College, Kanpur Dehat (**Uttar Pradesh** — `outside_target`) | `2026-12-15 18:00` | `open` | `none` | `10234028.pdf` (`5b998ce1df11`), Jobs `1587`/`1608` | `outside_target` (not eligible) |
| 20 | `GEM/2026/R/780599` | `gem` | High End Multipara Monitor (V3) *(RA parent `GEM/2026/B/8141415`)* | `PATIENT_MONITORS` *(cand.)* | 30 *(RA cover)* | DMET Uttar Pradesh (Prayagraj) | Not printed on RA cover | `unverified` (RA cover omits consignee; buyer UP) | RA `02-12 18:00` → `03-12 18:00` *(auto-ext)* | `unknown` (`RA_STAGE_UNVERIFIED`) | N/A (RA) | `10241073.pdf` (`4263699b8228`), Job `1591` | Reverse Auction excluded from open competitive bids |
| 21 | `GEM/2026/B/8230038` *(resumed GeM page, 10:40:29 IST)* | `gem` | `CENTRAL MONITORING STATION/SYSTEM` *(excluded standalone CMS)* | None *(cand. `PATIENT_MONITORS`, `ITEM_UNCONFIRMED`)* | 1 | AIIMS (Gorakhpur) | Ravi Kumar | `273008`, AIIMS Kunraghat, Gorakhpur (**Uttar Pradesh** — `outside_target`) | `2026-12-08 17:00` | `open` | `none` | `10115345.pdf` (`a126a3fd9a63`), Job `1594` | `outside_target` & non-qualifying standalone CMS (not eligible) |

---

## 5. Changed Files & Verification Evidence

### Changed / Created Files (Strict Ownership Respected; `scans_worker.py` Approved by `@coordinator` in `#63`)
- [`backend/critical_app/scans_worker.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/scans_worker.py) — Suppress synthetic schema-enrichment and non-extending expired-history `listing_change` holds while preserving all genuine date/text/URL/amendment listing changes.
- [`backend/critical_app/auto_verify.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/auto_verify.py) — Share `hll_listing` 10-minute verification cache across paginated HLL URLs (`HLL_LISTING + "#hll-v1:" + ref`).
- [`backend/critical_app/overview.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/overview.py) — Add fail-closed `non_qualifying_boq` predicate excluding completely audited non-device BOQ tenders from `likely_active` (preserving all observations/documents/items/review state) and guaranteeing explicit missing verification conditions on every `likely_active` tender.
- [`backend/tests/test_hll_hp_delivery.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/tests/test_hll_hp_delivery.py) — Added 3 regression tests (`+3` → 15 tests total) covering synthetic HLL schema-enrichment suppression, genuine listing-change/amendment hold retention, and paginated HLL cache sharing.
- [`backend/tests/test_likely_active.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/tests/test_likely_active.py) *(created)* — Added 11 tests covering canonical BOQ reconciliation, 8 fail-closed incomplete/capped/unreadable/amended scenarios, explicit missing verification conditions, and outside-target/RA exclusions.
- [`docs/phase10-evidence-resolution.md`](file:///Users/harshkhurdi/Documents/critical-app/docs/phase10-evidence-resolution.md) *(created)* — This report.

### Automated Verification
- Command: `env -u LC_ALL -u LANG LC_ALL=C TEST_DATABASE_URL=postgresql+psycopg:///criticalcare_test .venv/bin/python -m pytest -v tests/test_hll_hp_delivery.py tests/test_likely_active.py tests/test_gem_public_legal.py tests/test_scans.py tests/test_legal_chronology.py tests/test_auto_verify.py`
- Result: **121 passed, 0 failed** (`test_hll_hp_delivery.py`: 15, `test_likely_active.py`: 11, `test_gem_public_legal.py`: 28, `test_scans.py`: 28, `test_legal_chronology.py`: 10, `test_auto_verify.py`: 29).
