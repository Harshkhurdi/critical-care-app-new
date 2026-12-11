# Phase 9 Legal Verification & Urgent Evidence Resolution

**Assessment timestamp:** 2 December 2026, 00:35–09:56 IST (`Asia/Kolkata`)  
**Canonical workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Database revision:** `0037_hll_listing_verification` (`PostgreSQL 18.6`, `parser_version = official-layout-13`)  
**Live verification invariants preserved:** `12` Verified Active, `0` Verified Upcoming, `1` Published Upcoming, `535 / 535` protected originals intact, `88` `aiims-jammu` observations preserved (`user_disabled`, `0` scan pages), `local_scan_schedule = off`, `0` queued/running verification jobs.

---

## 1. Reconciliation of the Phase 8 `verified_active = 12` Count

The apparent paradox—how `verified_active` ended Phase 8 at **12** after **two** 1 December tenders expired (`GEM/2026/B/8258438`, `GEM/2026/B/8304644`) and only **one** entered (`GEM/2026/B/8315522`)—is resolved by the exact PostgreSQL transition ledger (`tenders`, `verification_jobs`, `verification_evidence`). The count was **12** at the Phase 7 opening baseline (28 November), rose to **13** on 29 November when AIIMS Vijaypur (`GEM/2026/B/8249367`) entered, remained **13** at Phase 8 opening (30 November – 1 December morning), and then moved **`13 − 2 + 1 = 12`** on 1 December:

| Transition timestamp (IST) | Delta | `verified_active` | Tender ID & UUID | Exact PostgreSQL / Worker Cause |
| --- | --- | --- | --- | --- |
| 28 Nov 2026, 16:04 | Baseline | **12** | 12 open GeM bids (`8258438`, `8304644`, `8280209`, `8285478`, `8287946`, `8270154`, `8267858`, `8303377`, `8289539`, `8129042`, `8275287`, `8319460`) | All 12 passed exact GeM status & corrigendum checks on 28 Nov (`16:03–16:04 IST`). Earlier active bids `GEM/2026/B/8278925` and `GEM/2026/B/8245828` had already expired on 26 Nov at 14:00 and 16:00 IST respectively. |
| 29 Nov 2026, 11:23:27 | **+1** | **13** | `GEM/2026/B/8249367` (`8821ede6-df08-469e-a275-421c1143e7b1`) | AIIMS Vijaypur (21 ICU patient monitors, J&K, closing 11 Dec 18:00 IST). `recheck_status` job `951` (10:53:50 IST) confirmed `open`, followed by `reprocess_saved` job `953` (11:23:27 IST) confirming equipment from the two checksum-matched linked specifications. Held at **13** across 30 Nov 10:04 IST, 1 Dec 01:51 IST, and 1 Dec 08:36 IST audits. |
| 1 Dec 2026, 12:00:00 | **−1** | **12** | `GEM/2026/B/8258438` (`c1f537b0-dab5-467b-8690-ce31d97c869f`) | 20 high-end patient monitors (Chandigarh). Passed exact closing instant `2026-12-01 12:00:00+05:30` and exited `active_tenders` automatically (`deadline > now()` false). Post-close `recheck_status` job `1051` returned `partial / HTTP_ERROR` at 13:16:28 IST; pre-close verification (`2026-11-30 10:04:51 IST`) retained. |
| 1 Dec 2026, 21:00:00 | **−1** | **11** | `GEM/2026/B/8304644` (`776ff124-bd31-48ec-b08f-07ef172bf067`) | Defibrillators & multiparameter monitors (Rajauri, J&K). Confirmed `open` at 13:17:47 IST (job `1052`), then passed exact closing instant `2026-12-01 21:00:00+05:30` and exited `active_tenders` automatically. |
| 1 Dec 2026, 22:16:31 | **+1** | **12** | `GEM/2026/B/8315522` (`c08858cf-4006-4757-84ef-7522a243a50b`) | HLL Himachal Pradesh package (164 devices across 3 families — 10 defibrillators, 55 infusion/syringe pumps, 99 bedside monitors; 6 central stations excluded — closing 9 Dec 17:00 IST). Live worker job `1236` (`verify`) completed `document`, `hll_listing` (22:16:26 IST), and `gem_status` (22:16:26 IST, `corrigendum=none`), clearing the prior `listing_change` hold. |

### Current Verified Active Register (12 tenders, all freshly verified 1–2 Dec 2026)

| Tender ID | Source | Verified Region(s) | Confirmed Equipment & Qty | Closing (IST) | Last Official Verification (IST) |
| --- | --- | --- | --- | --- | --- |
| `GEM/2026/B/8280209` | `gem` | Chandigarh | Ventilators (8) | `2026-12-07 17:00` | `2026-12-01 13:17:14` |
| `GEM/2026/B/8285478` | `gem` | Chandigarh | Patient Monitors (20) | `2026-12-08 17:00` | `2026-12-01 13:18:17` |
| `GEM/2026/B/8287946` | `gem` | Chandigarh | C-arm (1) | `2026-12-09 15:00` | **`2026-12-02 00:42:03`** (job `1485`) |
| `GEM/2026/B/8270154` | `gem` | Chandigarh | C-arm | `2026-12-09 16:00` | `2026-12-01 13:17:07` |
| `GEM/2026/B/8315522` | `hll` | Himachal Pradesh | Defibrillators (10), Infusion/Syringe Pumps (55), Patient Monitors (99) = 164 | `2026-12-09 17:00` | `2026-12-01 22:16:26` |
| `GEM/2026/B/8267858` | `gem` | Chandigarh | Defibrillators | `2026-12-11 11:00` | `2026-12-01 13:17:02` |
| `GEM/2026/B/8249367` | `gem` | Jammu & Kashmir | Patient Monitors (21) | `2026-12-11 18:00` | `2026-12-01 13:17:18` |
| `GEM/2026/B/8303377` | `gem` | Jammu & Kashmir | Patient Monitors (1) | `2026-12-12 15:00` | `2026-12-01 13:18:29` |
| `GEM/2026/B/8289539` | `gem` | Jammu & Kashmir | Infusion Pumps (35) | `2026-12-14 18:00` | `2026-12-01 13:16:56` |
| `GEM/2026/B/8129042` | `gem` | Jammu & Kashmir, Punjab | Ventilators (46) | `2026-12-16 15:00` | `2026-12-01 13:17:51` |
| `GEM/2026/B/8275287` | `gem` | Jammu & Kashmir | Ventilators (10) | `2026-12-17 18:00` | `2026-12-01 13:18:25` |
| `GEM/2026/B/8319460` | `gem` | Haryana | Infusion Pumps (10) | `2026-12-26 16:00` | **`2026-12-02 00:42:08`** (job `1486`) |

---

## 2. Resolution of the 5 `Likely Active` Tenders (Including 3 Closing Today, 2 Dec 2026)

All 5 opening Phase 9 `likely_active` tenders had their saved originals, BOQ CSVs, and ATC attachments inspected line-by-line AND underwent live GeM `recheck_status` verification on 2 December 2026 (`00:43 IST`, jobs `1487–1491`). **None of the 5 qualifies for `verified_active`.** `GEM/2026/B/8090611` resolved cleanly to `outside_target` (Gujarat) under `official-layout-13` replay job `1498`, reducing `likely_active` from **5 → 4**.

| Tender ID | Missing dimension | Available evidence | Recovery attempted | Result | Remaining blocker | Next action |
| --- | --- | --- | --- | --- | --- | --- |
| `GEM/2026/B/8304866` *(closes **2 Dec 11:00 IST**)* | Confirmed qualifying equipment (`review_state=review`) | GeM original `10201572.pdf` (`sha 3d70fa53...`, Indian Army Bathinda, Punjab, qty 5); BOQ CSV (`sha 201378f2...`) lists 5 lines: *1. Patient Monitor Simulator Machine (1), 2. Adopter (1), 3. SPO2 Simulator Machine (1), 4. IBP connector wire with sensor (1), 5. Temperature connector wire with sensor (1)*; BOQ PDF (`20da0cc6...`) & ATC PDF (`a8afb804...`). | Full BOQ CSV inspection + live GeM `recheck_status` job `1487` (`2026-12-02 00:43:06 IST`). | GeM confirmed `open`, closing `2026-12-02 11:00:00 IST`, `gem_corrigendum_result = none` (`sha baa77d88...`). Scope confirmed as **calibration simulators & cables**, not a complete bedside patient monitor. Remains unpromoted (`likely_active`). | Non-qualifying scope (simulators/sensors/adapter, not complete critical-care equipment). | Do not promote. Allow natural expiration at `2026-12-02 11:00 IST` (or mark `excluded` as out-of-scope simulator/accessories if operator prefers). |
| `GEM/2026/B/8090611` *(closes **2 Dec 16:00 IST**)* | Target delivery geography (previously `unverified`) | GeM original `9954929.pdf` (`sha db76e28a...`, GMSCL / Health & Family Welfare Dept. Gujarat, 547 low-end + 401 high-end multipara monitors = 948 units); GTC DOCX (`115bf06f...`, 153 KB, no alternate schedule). Direct table audit of pages 7–20 confirms **82 printed consignee rows** — Low-End rows `#1–#50` = `513/547` (GeM PDF 50-row table truncation leaves 34 units unprinted), High-End #1 rows `#1–#23` = `271/271`, High-End #2 rows `#1–#9` = `130/130` — **all 82 printed rows are Gujarat hospitals** (PINs `360xxx–396xxx`). | Full consignee table audit + live GeM `recheck_status` job `1488` (`2026-12-02 00:43:24 IST`) + `official-layout-13` replay job `1498` (`2026-12-02 09:55:03 IST`). | GeM confirmed `open`, closing `2026-12-02 16:00:00 IST`, `gem_corrigendum_result = none` (`sha 335235f1...`). Job `1498` classified `82 / 82` printed consignee rows as `delivery_outside = Gujarat` (`0` unresolved, `0` target), moving `8090611` to **`outside_target`** and **out of `likely_active` (`5 → 4`)**. | Outside the 6 target regions (Gujarat state procurement; 34 unprinted low-end units beyond GeM's 50-row PDF cap remain undocumented in the PDF). | No target-region action needed. Retain saved original and Gujarat outside-target classification; reopen only if an official addendum allocates units to a target region. |
| `GEM/2026/B/8156522` *(closes **2 Dec 19:00 IST**)* | Confirmed qualifying equipment (`review_state=review`) | GeM original `10030292.pdf` (`sha fca4eda3...`, Indian Army Jalandhar City, Punjab, total qty 1,697); full 18-line BOQ CSV (`sha a9cc5c57...`): *1. Flow meter for GE ventilator (9), 2. Inspiratory safety guard for GE ventilator (6), 3–6 & 13–14. Chlorhexidine/Virkon antiseptics & dressings, 7. Fresubin powder, 8–12 & 15 & 18. Catheters/T-pieces/QC cartridge/feeding bags/AAA batteries/urine bags/printer paper, 16–17. ECG cables for Nihon monitor (6) & Mindray defibrillator (3)*; BOQ PDF (`8bfa943f...`) & ATC DOCX (`edb0add7...`). | Full 18-line BOQ CSV inspection + live GeM `recheck_status` job `1489` (`2026-12-02 00:43:28 IST`). | GeM confirmed `open`, closing `2026-12-02 19:00:00 IST`, `gem_corrigendum_result = none` (`sha 8102963a...`). Scope confirmed as **spare parts, cables & consumables only** (zero complete critical-care devices). Remains unpromoted (`likely_active`). | Non-qualifying scope (parts & consumables only; excluded under strict 5-family device policy). | Do not promote. Allow natural expiration at `2026-12-02 19:00 IST` (or mark `excluded` as consumables/parts). |
| `GEM/2026/B/8310386` *(closes 4 Dec 12:00 IST)* | Confirmed qualifying equipment (`review_state=review`) | GeM original `10208084.pdf` (`sha de173af6...`, Indian Army Kupwara, J&K, total qty 24); full 7-line BOQ CSV (`sha ad3fb154...`): *1. Infrared lamp (3), 2. Vein finder (5), 3. IV fluid warmer (2), 4. Surgical stapler (5), 5. Removal scissor (5), 6. IV practice mannequin arm injection (1), 7. Suturing kit (3)*; spec PDF (`fcaab0ee...`). | Full 7-line BOQ CSV inspection + live GeM `recheck_status` job `1490` (`2026-12-02 00:43:41 IST`). | GeM confirmed `open`, closing `2026-12-04 12:00:00 IST`, `gem_corrigendum_result = none` (`sha 20dd5e6a...`). Scope confirmed as **unrelated general medical/training items** (zero qualifying critical-care devices). Remains unpromoted (`likely_active`). | Non-qualifying scope (no ventilator, patient monitor, infusion pump, defibrillator, or C-arm in BOQ). | Do not promote. Reconsider only if a formal corrigendum adds qualifying critical-care equipment lines; otherwise let expire 4 Dec 12:00 IST (or mark `excluded`). |
| `GEM/2026/B/8298167` *(closes 4 Dec 13:00 IST)* | Confirmed qualifying equipment (`review_state=review`) | GeM original `10193787.pdf` (`sha f5fc21c7...`, Border Roads Organisation Gurdaspur, Punjab, total qty 180); full 6-line BOQ CSV (`sha 2ec19335...`): *1. Turbo Ventilator with MOC SS 304, Size 30 inch with cutting and cutouts of existing roof sheets (30), 2. FRP Base Plate with ACP (30), 3. Bottom ring dia 30 inch (30), 4. Bearing SS (30), 5. MOC turbo ventilator wing shaft/body SS 316 (30), 6. Installation & commissioning (30)*; spec PDF (`24d71295...`) & ATC PDF (`5ada3445...`). | Full 6-line BOQ CSV inspection + live GeM `recheck_status` job `1491` (`2026-12-02 00:43:33 IST`). | GeM confirmed `open`, closing `2026-12-04 13:00:00 IST`, `gem_corrigendum_result = none` (`sha 3daff433...`). Scope confirmed as **industrial/building roof exhaust turbo ventilators**, not medical ventilators. Remains unpromoted (`likely_active`). | Non-qualifying scope (building/roof ventilation hardware false-matched by word "ventilator"). | Do not promote. Allow natural expiration at `2026-12-04 13:00 IST` (or mark `excluded` as non-medical building equipment). |

---

## 3. Freshness Rechecks & Automatic Expiration Verification

1. **`GEM/2026/B/8287946`** (GMCH Sector 32 Chandigarh, 1 C-arm, closing `2026-12-09 15:00 IST`) — previously last checked `2026-11-28 16:04:35 IST` (1 Dec job `1055` hit transient `NETWORK_ERROR`):
   - Live `recheck_status` job **`1485`** completed at **`2026-12-02 00:42:06 IST`** (`verification_at = 2026-12-02 00:42:03.618767+05:30`), confirming `ongoing_listing`, exact closing `2026-12-09T15:00:00+05:30` (`sha 3bfdcd9d...`), and `gem_corrigendum_result = none` (`sha 3c429b3f...`).
2. **`GEM/2026/B/8319460`** (PGIMS Rohtak, Haryana, 10 syringe/infusion pumps, closing `2026-12-26 16:00 IST`) — previously last checked `2026-11-28 16:04:30 IST` (1 Dec job `1063` hit transient `NETWORK_ERROR`):
   - Live `recheck_status` job **`1486`** completed at **`2026-12-02 00:42:10 IST`** (`verification_at = 2026-12-02 00:42:08.118455+05:30`), confirming `ongoing_listing`, exact closing `2026-12-26T16:00:00+05:30` (`sha 0c7386ba...`), and `gem_corrigendum_result = none` (`sha 3c429b3f...`).
3. **Result:** All **12 / 12** `verified_active` tenders now carry fresh official verification timestamps from 1–2 December 2026 (ages 9.2–20.6 hours as of 09:55 IST, zero approaching the 7-day freshness gate).
4. **Automatic expiration proof:**
   - **Live database:** Both `GEM/2026/B/8258438` (`deadline = 2026-12-01 12:00 IST`) and `GEM/2026/B/8304644` (`deadline = 2026-12-01 21:00 IST`) retain `procurement_status = 'open'` from their pre-close checks yet are absent from `active_tenders` (`0` expired rows in `active_tenders`) and automatically carry `buckets = ["discovered", "expired"]`.
   - **Automated regression test:** Added `test_expired_tender_leaves_active_tenders_automatically` in [`backend/tests/test_gem_public_legal.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/tests/test_gem_public_legal.py) proving that passing the exact closing instant removes a verified tender from `active_tenders` without any external mutation.

---

## 4. GTE Deadline Conflict Resolution (`GEM/2026/B/7942368`)

**Previously unresolved conflict:** Original GTE PDF (`9784325/AugQ326/3`, dated `24-09-2026`, `sha a1337d9d...`) printed closing `21-10-2026 19:00:00 IST`, while `bidplus-global.gem.gov.in` displayed `03-12-2026 15:00 IST` with no tender-specific corrigendum action exposed on the GTE card.

**Authoritative resolution (2 December 2026, 00:43 IST — Live Job `1492`):**  
Live `recheck_status` job **`1492`** executed both `gem_status` (against `bidplus.gem.gov.in/all-bids` + `viewCorrigendum/9784325`) and `gte_status` (against `bidplus-global.gem.gov.in/`). GeM's official public corrigendum endpoint (`https://bidplus.gem.gov.in/bidding/bid/viewCorrigendum/9784325`, `sha 996680d7...` in job `1492`, re-inspected raw HTML `sha db002583...`, 10,254 B) returned the **complete 4-step dated extension chronology with zero material corrigendum attachments (`gem_corrigendum_result = extension`)**:

| Step | Corrigendum ID / Source | Issued / Modified (IST) | Submission Closing (IST) | Bid Opening (IST) | Material Terms Changed? |
| --- | --- | --- | --- | --- | --- |
| Original Bid | `9784325/AugQ326/3` (`sha a1337d9d...`) | `2026-09-24` | `2026-10-21 19:00:00` | `2026-10-22 19:00:00` | Original baseline |
| Extension 1 | `viewCorrigendum/9784325` (`span_4693771`) | `2026-10-21 10:54:48` | `2026-11-06 15:00:00` | `2026-11-07 15:00:00` | No (date extension only) |
| Extension 2 | `viewCorrigendum/9784325` (`span_4728485`) | `2026-11-02 15:21:32` | `2026-11-13 15:00:00` | `2026-11-14 15:00:00` | No (date extension only) |
| Extension 3 | `viewCorrigendum/9784325` (`span_4728487`) | `2026-11-02 15:22:10` | `2026-11-20 15:00:00` | `2026-11-21 15:00:00` | No (date extension only) |
| Extension 4 | `viewCorrigendum/9784325` (`span_4780037`) | `2026-11-19 12:28:26` | **`2026-12-03 15:00:00`** | **`2026-12-04 15:00:00`** | No (date extension only) |

**Preserved state & boundaries:**
- Both `bidplus.gem.gov.in/all-bids` (`sha 793ddb4f...`) and `bidplus-global.gem.gov.in/` (`sha b274f0d3...`) independently corroborate **`2026-12-03 15:00:00+05:30`**.
- Full chronological provenance (`original_deadline`, all four `published_deadline_revision` and `published_opening_revision` entries, `effective_amendment_date`, `amended_deadline`, `gte_listed_end`) is preserved in `verification_evidence`.
- `GEM/2026/B/7942368` remains properly **excluded from `verified_active`**: contractual delivery is **Department of Pulmonary Medicine, AIIMS Raipur, Chhattisgarh** (`outside_target`), and `review_state` remains `review` (`GlobalTenderCategory (Q3)` for Flat Panel Mobile C-arm and Fluoroscopy System; GTE `gte_status` step preserves `AMENDMENT_REVIEW` notice for independent GTE legal review).

---

## 5. GMC Chamba C-arm (`2026_GMCC_148679_1`) — Single Respectful Portal Check

- **Single respectful check:** `2026-12-02 00:42:04 IST` (`Tue, 01 Dec 2026 19:12:04 GMT`) against `https://hptenders.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=page`.
- **Exact observed response:** `HTTP/1.1 302 Found` → `Location: https://hptenders.gov.in/Announcement.html`. Single GET to the redirect target returned `HTTP/1.1 200 OK` (`Last-Modified: Sat, 28 Nov 2026 09:37:00 GMT`, `3,199` bytes): **"Portal Under Maintenance — SERVICE TEMPORARILY UNAVAILABLE — The portal is temporarily unavailable while maintenance activities are in progress. Users are requested not to initiate any transactions during this period. Services will be restored as soon as the maintenance work is completed."** No restoration ETA is published. No further requests were sent.
- **Current status:** Safely retained in **`Published Upcoming`** (`0` `verified_upcoming`, never promoted to `verified_active` before submission opens on `2026-12-04 17:30 IST`).

| Actionable Follow-Up Field | Verified Detail |
| --- | --- |
| Official Tender ID | `2026_GMCC_148679_1` (`8996cc5b-f664-4263-977b-ce486785524f`) |
| Institutional Reference | `GMC/CBA/C-Arm/-24816-19 dt 23.11.2026` (Pt. JLNGMCH Chamba, PIN `176310`, Directorate of Medical Education and Research) |
| Saved Submission Window | **Opens `2026-12-04 17:30:00 IST` → Closes `2026-12-17 12:00:00 IST`** (Bid opening `2026-12-17 12:30:00 IST`; retained capture `sha bfb78d33...`, observed `2026-11-28 01:52:03 IST`) |
| Portal URLs | Organisation index: `https://hptenders.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=page` · Corrigendum register: `https://hptenders.gov.in/nicgep/app?page=FrontEndLatestActiveCorrigendums&service=page` · Maintenance notice: `https://hptenders.gov.in/Announcement.html` |
| Missing Required Evidence | `Tendernotice_1.pdf` (NIT), `C-ArmTender.pdf` (specifications & contractual consignee), `BOQ_222525.xls` (exact C-arm quantity), and current exact-ID corrigendum register result |
| Next Check Procedure | Check once daily (starting 3–4 Dec) whether `hptenders.gov.in` stops redirecting to `Announcement.html`. Once live, open *Tenders by Organisation → Directorate of Medical Education and Research → `2026_GMCC_148679_1`*, download the 3 files (solving any portal CAPTCHA in a visible browser), check the corrigendum register, import against the existing record, and verify post-opening live status **on or after `2026-12-04 17:30 IST`**. |

---

## 6. AIIMS Rishikesh / Kichha Syringe Infusion Pumps (`GEM/2026/B/8005002`, 109 Units, Closing 7 Dec 11:00 IST)

### 6.1 Root Cause & Safe Consolidation of Duplicate `/overview` Records + Stale Conflict Fix

1. **Why two records existed:** On `2026-11-24 23:03:13 IST`, the `aiims-rishikesh` scan discovered `GEM/2026/B/8005002` four minutes before the `gem` scan (`23:07:06 IST`). Because no canonical `gem` row existed yet, `listings.py` created `c8dc6aae-7a2c-4072-bc47-419d35d12784` (`identity_namespace = 'aiims-rishikesh:8a9b3f61...'`, `verified_reference = NULL`). Four minutes later, `gem` created canonical `06b85426-f8fe-42a7-a892-1bf8f4eb7059` (`identity_namespace = 'gem:issuer-id:GEM/2026/B/8005002'`) and claimed `verified_reference = 'GEM/2026/B/8005002'`. When `c8dc6aae` verified its PDF mirror, `auto_verify_evidence.py` flagged `DUPLICATE_REFERENCE`. Although `overview.py` set `review_under = 06b85426...` to suppress `c8dc6aae` from `counts.review` and the Review Queue UI, `c8dc6aae` remained `review_state = 'review'`, double-counting `8005002` in `buckets.discovered`, `buckets.awaiting_verification`, `coverage.material_review`, and `/verification/gaps` (`unknown` geography & `requires_review`).
2. **Safe consolidation performed (2 Dec 2026, 09:55:10 IST):** Consolidated `c8dc6aae-7a2c-4072-bc47-419d35d12784` via the sanctioned `decide_review` (`POST /tenders/{id}/review`, `decision = "exclude"`) with a full audit note linking canonical GeM tender `06b85426-f8fe-42a7-a892-1bf8f4eb7059`. **Zero rows deleted:** all `2` `source_observations`, `6` `tender_documents` (including mirror original `e1d278e1...`, Nov ATC `07e4d835...`, Sep ATC `cc36dbde...`), `159` `verification_evidence` rows, `7` `verification_jobs`, and all `535 / 535` protected originals remain preserved. Future `aiims-rishikesh` scans automatically attach to `06b85426` via `listings.py` (`verified_reference = 'GEM/2026/B/8005002'`). `buckets.discovered` moved `258 → 257`, `buckets.excluded` moved `0 → 1`, and `coverage.material_review` no longer double-counts `8005002`.
3. **Code fix for stale deadline conflict on canonical `06b85426`:** In [`backend/critical_app/auto_verify.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/auto_verify.py#L703-L713), `process_listing` returned early on `amendment["state"] == "extension_with_material_review"` before clearing a prior resolved `GEM_DEADLINE_CONFLICT` (recorded on 25 Nov in job `160` before GeM corrigendum extension parsing existed). Even after `explicit_deadline` corroborated the `2026-12-07 11:00:00+05:30` extension matching the ongoing listing, `06b85426` remained falsely stuck at `auto_verification_conflict = true` (`deadline_verification = "conflicting"`). Fixing this narrowly clears **only** the resolved `GEM_DEADLINE_CONFLICT` while keeping `procurement_status = 'unknown'`, `gem_corrigendum_pending`, `MATERIAL_AMENDMENT_REVIEW`, and any other unresolved conflict 100% intact. Live `recheck_status` job **`1512`** (`2026-12-02 09:55:03–09:55:07 IST`) confirmed:
   - `deadline_verification = "exact"` (`2026-12-07 11:00:00+05:30`), `auto_verification_conflict = false`
   - `procurement_status = "unknown"`, `material_review = true`, both amendment holds (`viewCorrigendum/9856752` and `GeM-Bidding-Corr-9856752-3.pdf`) preserved, NOT promoted to `verified_active`.
4. **Live check for newer official clarifications (2 Dec 2026):**
   - GeM `viewCorrigendum/9856752` (`00:46 IST` & job `1512` at `09:55:03 IST`, `sha d770445f...`): still lists only 3 events — `2026-11-04 12:02:36` extension to 17 Nov, `2026-11-04 12:04:16` C3 download (`4735888/9856752`), and `2026-11-16 10:44:09` extension to `2026-12-07 11:00:00` (opening `2026-12-08 11:00:00`).
   - AIIMS Rishikesh tender listing `https://aiimsrishikesh.edu.in/a1_1/?page_id=2525` (`00:46 IST`, `sha 03fe09e7...`, 184 rows): still lists the exact same 3 linked PDFs (`Bid Finalization (9)`, `Corr-9856752-3`, `Bid Finalization (10)`). **No newer clarifications have been published.**

### 6.2 Exact Citations, Original vs Amended Wording & Ambiguity Analysis (Clauses 5, 7, 16)

All quotes below were extracted and visually verified directly from the protected originals on disk:
- **GeM Original (`9856752.pdf`, `sha 296721c0d3cf9bb53db752d480b38b4d2970235fb1d7925b9b1fd52b4591de27`, 12 pp., dated `26-10-2026`)**
- **Previous Sep ATC (`cc36dbde298de87036c014dea1a3dd4e23715db11c052fed2a5a5876aa4dd10e`, 10 pp.)** — pp. 1–3 erroneously contained internal eOffice noting (`File No. E/18/2026-23`, Computer No. `24436`, generated `07/09/2026`, confirming `20 + 89 = 109` units for AIIMS Satellite Centre Kichha) with no technical specification sheet.
- **Corrigendum C3 (`GeM-Bidding-Corr-9856752-3.pdf`, `sha 8a693a55f61bea835fabc3586dbb49ae0c2892feafd83f9e3f750b10fc5c6368`, 3 pp., dated `04-11-2026`)** — supersedes all Buyer Added Bid Specific ATC and replaces Clause 9's uploaded ATC with the Nov ATC.
- **Revised Nov ATC (`07e4d835810b6619a11330f3dc6cb3ce0ba1b4b2cc624428ca46f8c1e6b12dee`, 8 pp.)** — Page 1 is a scanned, faculty-signed 19-clause technical sheet titled *Infusion Pump* (signed `05-02-2026` by Dr. Vishal Mago [Prof & HOD], Dr. Madhubari Vathulya, Dr. Debarati Chattopadhyay, Dr. Neeraj, and Dr. Akshay Kapoor, Dept. of Burns & Plastic Surgery, AIIMS Rishikesh); pp. 2–8 match Sep ATC pp. 4–10 (MII, GFR 144(xi), Integrity Pact).

| Clause / Topic | Original Bid Wording & Exact Citation | Amended Wording (4 Nov C3 + Nov ATC) & Exact Citation | Legal / Technical Ambiguity Analysis |
| --- | --- | --- | --- |
| **Clause 5 — Flow Rate** | **GeM Original `9856752.pdf`, Page 6** (*Bid Requirement (Allowed Values)*): `Flow rate Range in ml/hr`: **`0.01 - 1500 ml/hr, 0.1 - 1500 ml/hr, 0.01 - 2000 ml/hr, 0.1 - 2000 ml/hr Or higher`**. Same page (*Additional Specification Parameters*): *"The technical specification of the indented product are attached at ATC. Notwithstanding anything contained above, the technical specifications mentioned in ATC must be compiled [complied]."* **Page 7, STC Clause 5:** ATC supersedes STC/GTC. **Page 10, GeM Disclaimer Clause 12:** *"Buyer added ATC Clauses which are in contravention of clauses defined in bid detail section, including specifications... shall be treated as null & void."* *(Previous Sep ATC had no spec sheet.)* | **C3 `GeM-Bidding-Corr-9856752-3.pdf`, Page 1 Clause 9** (supersedes prior ATC) → **Revised Nov ATC (`07e4d835...`), Page 1, Clause 5:** **`5. Should have flow rate up to 1200 ml / hr`** *(also repeats GeM Disclaimer Clause 12 on C3 Page 2)*. | **Two-way conflict:** (1) GeM's online catalog filter enforces the Page 6 Bid Detail minimum (`≥ 1,500 mL/h` or `≥ 2,000 mL/h`), meaning a pump whose maximum flow is `1,200 mL/h` may fail automated GeM catalog matching despite satisfying ATC Clause 5. (2) Conversely, if ATC Clause 5 is read literally as a cap rather than a minimum (`"up to 1200 ml/hr"`), clarity is needed that pumps rated `1,500–2,000 mL/h` (which cover every rate up to `1,200 mL/h` and pass GeM catalog matching) are fully compliant. |
| **Clause 7 — Bolus Flow Rate** | **GeM Original `9856752.pdf`, Page 6:** No separate bolus-rate parameter appears in the GeM catalog table. *(Previous Sep ATC had no spec sheet.)* | **Revised Nov ATC (`07e4d835...`), Page 1, Clause 7:** **`7. Should have bolus rate upto 1200 ml/hr`** (alongside Clause 1: *compatible with 5, 10, 20, 30 and 50 ml syringes* and Clause 11: *Should have anti bolus function*). | Standard clinical syringe pumps tie maximum bolus rate to syringe barrel size (e.g., `1,200 mL/h` is typically achievable on 50 mL syringes, whereas 5/10/20 mL syringes have lower safety-capped bolus rates). Ambiguous whether `1,200 mL/h` applies specifically to the 50 mL syringe size, whether higher maximum bolus rates (`1,500–2,000 mL/h`) are accepted, and whether manual/programmable bolus modes are both acceptable. |
| **Clause 16 — CAMC % Cap (incl. GST)** | **GeM Original `9856752.pdf`, Page 6** (*Comprehensive Maintenance*): `Comprehensive Maintenance (Minimum Percentage)`: **`3 %`**; `Comprehensive Maintenance (Maximum Percentage)`: **`25 %`**; `Warranty of required product`: **`2 Year`**; `Comprehensive Maintenance Duration (Post Warranty)`: **`8 Year`**. **Page 10** (*Additional Clause For Comprehensive Maintenance Charges*): *"2. CMC charges to be indicated as percentage of cost of equipment quoted for each year after the warranty period. 3. GST shall be included in the CMC Charges quoted. 4. Cost of CMC will be added for Ranking/Evaluation purpose with depreciation formula. A 10% discounting rate per year shall be applied on CMC Charges for price evaluation on Net Present Value."* | **Revised Nov ATC (`07e4d835...`), Page 1, Clause 16:** **`16. 2 years warranty + 8 years CAMC (@ 3-5% of item cost with GST)`**. **C3 Page 2 Disclaimer Clause 12** declares ATC clauses contravening the bid detail section null & void unless allowed by GeM GTC. | **5× tighter commercial ceiling:** GeM's bid table allows `3%–25%` per year, while ATC Clause 16 restricts CAMC to **`3%–5%` of item cost including GST**. Ambiguous: (a) whether the `3–5%` ceiling is strictly enforced per year for each of the 8 post-warranty years (disqualifying bids quoting `>5%` even though GeM accepts up to `25%`), (b) whether bidders may escalate within `3%–5%` across years 3–10, and (c) how AIIMS reconciles this narrower ATC cap with Page 6 (`3–25%`) and GeM Disclaimer Clause 12. |

### 6.3 Concise Draft Clarification Questions for the User (DO NOT SEND AUTOMATICALLY)

> **Subject:** Clarification Request — GeM Bid No. `GEM/2026/B/8005002` (109 Syringe Infusion Pumps for AIIMS Satellite Centre, Kichha) & Corrigendum `GEM/2026/B/8005002-C3`
>
> Dear Sir/Madam,
>
> With reference to GeM Bid `GEM/2026/B/8005002` (closing 07-12-2026, 11:00 IST) and Corrigendum `GEM/2026/B/8005002-C3` dated 04-11-2026 (replacing the buyer-uploaded ATC), kindly clarify the following three points prior to bid submission:
>
> 1. **Flow Rate Range (Revised ATC Page 1, Clause 5 vs. Original Bid Page 6):** Original Page 6 requires GeM catalog values of `0.01/0.1–1500 ml/hr` or `0.01/0.1–2000 ml/hr or higher`, whereas Revised ATC Clause 5 specifies `"flow rate up to 1200 ml/hr"`. Please confirm (a) whether syringe pumps with a higher maximum flow rate (`1,500–2,000 ml/hr`, covering all flow rates up to `1,200 ml/hr` and satisfying the GeM catalog filter) are fully compliant, and (b) whether a pump with a maximum flow rate of `1,200 ml/hr` is eligible despite the Page 6 GeM catalog threshold and GeM Disclaimer Clause 12.
> 2. **Bolus Rate Specification (Revised ATC Page 1, Clause 7):** Clause 7 states `"bolus rate upto 1200 ml/hr"`. Please confirm whether achieving `1,200 ml/hr` with a 50 ml syringe (with standard lower safety-capped bolus rates for 5/10/20/30 ml syringes) satisfies Clause 7, and whether pumps supporting bolus rates higher than `1,200 ml/hr` are accepted.
> 3. **Post-Warranty CAMC Ceiling (Revised ATC Page 1, Clause 16 vs. Original Bid Pages 6 & 10):** Original Page 6 specifies 8-year CMC within `3%–25%` per year (inclusive of GST per Page 10 Clause 3), whereas Revised ATC Clause 16 specifies `"2 years warranty + 8 years CAMC (@ 3-5% of item cost with GST)"`. Please confirm whether the `3%–5%` cap applies per year for each of the 8 post-warranty CAMC years (inclusive of GST), and whether quotes above `5%` per year will be treated as non-compliant notwithstanding the `3%–25%` range on Page 6.
>
> Regards,  
> *[User / Bidder Representative Name & Contact Details]*

### 6.4 Verified Public Official Contact Information (AIIMS Rishikesh / GeM)

*All contacts below were verified from protected official tender PDFs and `aiimsrishikesh.edu.in`; no external communication was sent.*

| Channel / Role | Verified Public Detail | Official Provenance |
| --- | --- | --- |
| **Primary Formal Channel (Binding on GeM)** | GeM Seller Dashboard → Bid `GEM/2026/B/8005002` → **Representation Window** *(Buyer is obligated on GeM to reply before bid opening)* | `9856752.pdf` p. 10 & `GeM-Bidding-Corr-9856752-3.pdf` p. 3 |
| **Buyer Official (GeM Grievance Redressal)** | **Upendra Singh**, Buyer Email: `con43.aiimsa.ua@gembuyer.in` · Phone: **`0135-2462506`** · Address: Central Store, AIIMS Rishikesh, Virbhadra Road, Near Bairaj Lake, Rishikesh, Dehradun, Uttarakhand – `249203` | `9856752.pdf` p. 1 & `GeM _ Bid Finalization (10).pdf` p. 1 |
| **HOD Email (GeM Grievance Redressal)** | `rajnisharora.aiimsr@gov.in` | `9856752.pdf` p. 1 |
| **Consignee / Reporting Officer** | **Roop Bhushan Kalia**, `263148, AIIMS Kichha` | `9856752.pdf` p. 6 |
| **AIIMS Rishikesh Procurement / Tender Office** | Senior Procurement-cum-Stores Officer: `spcso@aiimsrishikesh.edu.in` · Tender enquiries: `tender@aiimsrishikesh.edu.in` · Landlines (`0135`): Tender Office `2462915`, Central Store `2462958`, Institute/Admin `2462503` / `2462940` | Official `aiimsrishikesh.edu.in` notices & homepage (`2026-12-02 00:46–00:48 IST`) |

---

## 7. Reverse Auctions (`GEM/2026/R/775309`, `GEM/2026/R/775808`)

Live `recheck_status` jobs **`1493`** (`2026-12-02 00:43:19 IST`) and **`1494`** (`2026-12-02 00:43:13 IST`) re-verified both Reverse Auctions via GeM's exact Bid/RA Status card and RA result view (`ra_status`):

| RA Number | Verified Parent Bid | Cover Schedule (IST) | Observed Extended Result Window (IST) | Live 2 Dec Stage & Portal Status | Award / Cancellation Published? | Register Treatment |
| --- | --- | --- | --- | --- | --- | --- |
| `GEM/2026/R/775309` (`cd3d5212...`, doc `10202852`) | `GEM/2026/B/7966330` (doc `9812144`, `sha 503b8090...`) | `24 Nov 11:00` → `25 Nov 11:00` (unlimited 15-min auto-extensions) | `24 Nov 11:00:00` → `25 Nov 12:19:43` (`sha 3b508b53...`) | Card stage: **`Financial Evaluation`** (`sha 81691387...`); Result panel `RA Status: Active`. H1-elimination rule verified on parent p. 5. | **No** (no award, completion, or cancellation published as of 2 Dec 00:43 IST). | `procurement_status = unknown`, `review_state = review`, `buckets = [discovered, deadline_unknown, awaiting_verification]`. **Never** in `verified_active` or `likely_active`. |
| `GEM/2026/R/775808` (`4edf0880...`, doc `10206177`) | `GEM/2026/B/7991814` (doc `9841503`, `sha 4cbea9c3...`) | `24 Nov 17:00` → `25 Nov 17:00` (unlimited 15-min auto-extensions) | `24 Nov 17:00:00` → `25 Nov 18:40:42` (`sha 375640e5...`) | Card stage: **`Financial Evaluation`** (`sha ea091a71...`); Result panel `RA Status: Active`. H1-elimination rule verified on parent p. 4. | **No** (no award, completion, or cancellation published as of 2 Dec 00:43 IST). | `procurement_status = unknown`, `review_state = review`, `buckets = [discovered, deadline_unknown, awaiting_verification]`. **Never** in `verified_active` or `likely_active`. |

*(Note: `GEM/2026/R/775309` also retains 2 historical `listing_change` holds from `2026-11-25 10:49 IST` reflecting its 25 Nov auto-extension; `overview.py` hard-excludes `/R/` reverse auctions from `likely_active` and `active_tenders` enforces ordinary verified open-bid gates.)*

---

## 8. SKIMS Cancellation & Successor Search (`GEM/2026/B/7610104`)

- **Live GeM cancellation re-confirmation (2 Dec 2026, 00:47 IST):** `check_cancellation("GEM/2026/B/7610104")` returned exact `Bid Cancelled` (`sha 6f240b39a080926b22cef6bdd51ee659b22d219a148a0bfdfcc829fc967ffb32`, identical to 29 Nov and 1 Dec job `1049`). Canonical DB row `5b0996c3-a1ae-46cf-ad3e-482342b9a9c4` stays `procurement_status = 'cancelled'`, `review_state = 'confirmed'`, verified `jammu-and-kashmir` delivery (SKIMS Soura, PIN `190011`), `0` legal holds.
- **Official successor / retender search conducted (2 Dec 2026):**
  1. **SKIMS live official listings (`skims.ac.in`):** Checked all 9 planned pages across `imports:1–3`, `purchase-i:1–3`, and `purchase-ii:1–3` (**180** current/archived notices). Only two notices reference `GEM/2026/B/7610104` (article `10719` Cancellation Notice of 31 Aug 2026, and article `10593` Pre-Bid Meeting of Jun 2026). Article `10580` (*spare parts for ventilators installed in pulmonary ICU SKIMS*) carries no reference to `7610104`. **Zero successor or retender notices found.**
  2. **GeM public ongoing search:** Full-text queries for `SKIMS`, `Sher-I-Kashmir`, `Soura`, `GEM/2026/B/7610104`, and `7610104` under `ongoing_bids` all returned **`numFound = 0`**.
  3. **Local PostgreSQL cross-source check (`source_observations` & J&K ventilator tenders):** The only other J&K ventilator tenders are `GEM/2026/B/8275287` (AIIMS Vijaypur, Jammu), `GEM/2026/B/8129042` (DG Armed Forces Medical Services), and `GEM/2026/B/8270646` (GMC Srinagar/Bemina tubing) — none issued by SKIMS Soura.
  4. **Web / CPPP / JKTenders check (`skims.ac.in`, `jktenders.gov.in`, `eprocure.gov.in`):** Only the 31 Aug 2026 cancellation of `GEM/2026/B/7610104` is published; no officially referenced successor or retender exists. (The SKIMS cancellation PDF attachment under `/images/Tenders_Purchase/...` remains robots-excluded and was not fetched.)
- **Disposition:** Successor/replacement link remains **intentionally unassigned** in strict compliance with evidentiary provenance rules (never linked by title similarity alone).

---

## 9. General Legal Pipeline Audit & Test Evidence

### 9.1 Full PostgreSQL Legal Hold & Conflict Inventory (Post-Consolidation & Fix, 2 Dec 09:56 IST)

| Category | Time Bucket | Count | Exact Tenders & Assessment |
| --- | --- | --- | --- |
| `pending_tender_legal_review` (`amendment`) | **Future** | **3 holds across 2 tenders** | (1) **`GEM/2026/B/8005002`** (`06b85426`, 109 syringe pumps, AIIMS Kichha, closing 7 Dec 11:00 IST) — 2 holds (`viewCorrigendum/9856752`, `Corr-9856752-3.pdf`); awaiting buyer clarification (§6).<br>(2) **`GEM/2026/B/8064986`** (`51fe223d`, **30 Defibrillators, AIIMS Vijaypur Jammu, PIN `181134`, closing 9 Dec 18:00 IST**) — 1 hold (`viewCorrigendum/9925584`). Live job **`1495`** (`2026-12-02 00:43:37 IST`) confirmed 27 Nov extension (`13:35:44 IST`) to `2026-12-09 18:00 IST` plus material corrigendum `GEM/2026/B/8064986-C3` (`13:50:11 IST`, `showcorrigendumpdf/4803967/9925584`, `sha f2981f0d...`, 3 pp.) linking buyer-uploaded `Corrig_d71d2790-3a4e-455b-bd721795767493792_AIIMSBUYER1.pdf`. **Properly held out of `verified_active` pending human legal/technical review of C3 & attached corrigendum PDF** (note: `aiims-jammu` institutional site kept disabled; inspection used only public GeM). |
| `pending_tender_legal_review` (`amendment` / `listing_change`) | **No deadline** | **2 holds on 1 active-queue RA** *(+ 5 on excluded `c8dc6aae`)* | `GEM/2026/R/775309` (2 stale `listing_change` holds from 25 Nov RA extension; stays safely out of active tenders). `c8dc6aae` (`8005002` mirror) is now `excluded` so its 5 historical holds no longer pollute active discovery or review counts. |
| `pending_tender_legal_review` (`amendment` / `listing_change`) | **Past / Expired** | **24 holds across 16 expired tenders** | Historical closed bids (Mar–Nov 2026): 11 expired tenders with 13 amendment holds (including the single `pending_manual_amendment_reviews` row on expired `GEM/2026/B/7060078`) and 9 expired tenders with 11 `listing_change` holds. Retained as immutable historical audit trail. |
| `unresolved_related_amendments` | All | **5 rows across 4 tenders** | `c8dc6aae` (`8005002`, now excluded duplicate), plus 3 expired historical tenders (`7863818`, `7060078` ×2, `7610134`). Zero open/unaddressed future tenders missing related downloads. |
| `auto_verification_conflict = true` | **Future** | **0** *(down from 1)* | **Zero** future-deadline tenders have unresolved `auto_verification_conflict` after fixing `auto_verify.py` and re-verifying `06b85426` (`8005002`) in job `1512`. (47 expired historical rows + excluded mirror `c8dc6aae` retain their historical conflict flags.) |
| `procurement_status IN ('cancelled','withdrawn','closed')` | All | **1** | `GEM/2026/B/7610104` (SKIMS Soura, `cancelled`). |

### 9.2 Code Changes & Targeted Test Verification

- **Changed code files (strict Workstream A ownership):**
  - [`backend/critical_app/auto_verify.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/auto_verify.py#L703-L713): Clear only a previously recorded resolved `GEM_DEADLINE_CONFLICT` when `extension_with_material_review` corroborates `amended == displayed` via `explicit_deadline`, while preserving `procurement_status = 'unknown'`, `gem_corrigendum_pending`, `MATERIAL_AMENDMENT_REVIEW`, and any other unresolved conflict.
  - [`backend/tests/test_gem_public_legal.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/tests/test_gem_public_legal.py#L412-L508): Added parametrized regression test `test_extension_with_material_review_clears_only_resolved_gem_deadline_conflict[False|True]` and `test_expired_tender_leaves_active_tenders_automatically`.
- **Targeted pytest execution (`env -u LC_ALL -u LANG LC_ALL=C`, `TEST_DATABASE_URL=postgresql+psycopg:///criticalcare_test`):**
  - `tests/test_gem_public_legal.py` (28 tests), `tests/test_skims_cancellation.py` (6 tests), `tests/test_hll_hp_delivery.py` (13 tests), `tests/test_auto_verify.py` (29 tests), `tests/test_gem.py` (26 tests): **`102 passed, 0 failed` in `12.47s`**.

### 9.3 Remaining Blockers & Follow-Ups

1. **External portal maintenance (GMC Chamba `2026_GMCC_148679_1`):** `hptenders.gov.in` remains under NIC maintenance (`302 → Announcement.html`, last modified 28 Nov 09:37 GMT). Re-check once daily; verify live status and download NIT/spec/BOQ after maintenance clears and after `4 Dec 2026 17:30 IST`.
2. **Buyer clarification required (`GEM/2026/B/8005002`, closing 7 Dec 11:00 IST):** Operator should submit the 3 draft questions (§6.3) via GeM's Seller Representation window and/or AIIMS Rishikesh official contacts (§6.4) before committing to bid.
3. **Human review of 27 Nov corrigendum (`GEM/2026/B/8064986`, 30 defibrillators, AIIMS Vijaypur Jammu, closing 9 Dec 18:00 IST):** Review `GEM/2026/B/8064986-C3` (`showcorrigendumpdf/4803967/9925584`) and its linked buyer corrigendum PDF (`Corrig_d71d2790...AIIMSBUYER1.pdf`) before recording a manual legal verification decision.
4. **Reverse auctions (`GEM/2026/R/775309`, `GEM/2026/R/775808`):** Await official GeM award, completion, or cancellation publications.
5. **SKIMS successor (`GEM/2026/B/7610104`):** Await an official SKIMS/GeM/CPPP retender notice explicitly referencing `GEM/2026/B/7610104`.
