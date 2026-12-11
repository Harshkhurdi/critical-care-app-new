# Phase 11 Verification Backlog, 216-Record Cohort Audit, Deadline Unknown & Urgent Procurement Resolution

**Workstream:** A (`p11-ws-a-backlog`)  
**Frozen baseline snapshot:** `2026-12-02 18:24:03 IST` (captured from `http://127.0.0.1:8775/overview` + PostgreSQL prior to WS-B `overview.py` changes)  
**Final live verification snapshot:** `2026-12-02 21:26:54 IST` (`http://127.0.0.1:8775/overview`, `official-layout-15`, `0037_hll_listing_verification`, PostgreSQL 18.6)  
**Canonical workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Companion frozen export:** [`docs/phase11-cohort-216.csv`](phase11-cohort-216.csv) (`216` rows × `18` required columns, `0` empty cells)

---

## 1. Executive Summary — Before vs. After Phase 11

| Metric | Frozen Pre-P11 Baseline (`18:24:03 IST`) | Live Post-P11 State (`21:27 IST`) | Delta & Exact Mechanism |
| --- | ---: | ---: | --- |
| Discovered canonical tenders | 281 | **281** | Unchanged (`+1` excluded Rishikesh mirror `c8dc6aae` = `282` total; `0` deletions) |
| **`awaiting_verification`** | **216** | **10** | **−206 (`−95.4%`)**: `4` newly recovered official evidence + `1` automatic clock expiration + `201` status-classification corrections via mutually exclusive `primary_disposition` |
| **`verified_active`** | **15** | **16** | **+1** genuine newly verified Haryana tender: **`GEM/2026/B/8033864`** (PGIMS Rohtak, 10 Low-End Multipara Monitors, pure date extension to **`2026-12-04 09:00 IST`**, live job `#1638`) |
| `closing_24h` / `closing_3` / `closing_7` / `closing_14` | 1 / 2 / 7 / 13 | **1 / 3 / 8 / 14** | `+1` across `closing_3`, `closing_7`, `closing_14` from `GEM/2026/B/8033864` (closes 4 Dec 09:00 IST) |
| **`likely_active`** | **1** | **0** | **−1**: `GEM/2026/B/8313379` (Kanpur, UP, PIN `208002`) resolved to **`outside_target`** via `official-layout-15` replay (`#1637`) + live status confirmation (`#1639`) |
| `published_upcoming` / `verified_upcoming` | 1 / 0 | **1 / 0** | `2026_GMCC_148679_1` (GMC Chamba C-arm, opens 4 Dec 17:30 IST; `hptenders.gov.in` still under NIC maintenance) |
| `outside_target` | *(buried in `awaiting_verification`)* | **172** | `170` pre-existing verified `outside_target` + `2` newly resolved via `official-layout-15` (`8313379` UP, `8289153` Gujarat) |
| `human_review` | *(buried in `awaiting_verification`)* | **12** | `11` pre-existing material-amendment / date-conflict / GTE holds + `1` live-refreshed GTE (`8226900`, job `#1647`) |
| `buyer_clarification` | *(buried in `awaiting_verification`)* | **1** | `GEM/2026/B/8005002` (AIIMS Kichha 109 pumps, Clauses 5/7/16; live delta check `#1642` + Rishikesh listing confirm `0` newer clarifications) |
| `external_blocked` | *(buried in `awaiting_verification`)* | **8** | All `8` user-disabled `aiims-jammu` PDF notices (`4` already tracked canonically via public GeM; `4` historical 2025–Apr 2026) |
| `reverse_auction` | *(buried in `awaiting_verification`)* | **7** | All `7` GeM Reverse Auctions (`775309`, `775808`, `778132`, `779183`, `779704`, `780599`, `780627`) |
| `non_qualifying` | *(buried in `awaiting_verification`)* | **3** | `3` future target-region proven non-device BOQs (`8310386`, `8298167`, `8270646`; prior 4th `8156522` auto-expired at `19:00 IST`) |
| `expired` / `cancelled` | 49 / 1 | **50 / 1** | `+1` expired (`GEM/2026/B/8156522` passed `2026-12-02 19:00 IST` automatically); `GEM/2026/B/7610104` remains `cancelled` |
| `deadline_unknown` *(overlapping badge)* | 16 | **16** | `8` disabled `aiims-jammu` + `7` GeM RAs + `1` HLL MGPS (Section 3 below proves `0` inventable/recoverable open-bid deadlines) |
| Active verification jobs (`queued` / `running`) | 0 / 0 | **0 / 0** | `complete: 89`, `partial: 1,555`, `blocked: 2` (`+10` targeted durable jobs `#1638`–`#1647` executed cleanly, `0` errors) |

**Exact mutually exclusive partition check (`21:27 IST`):**  
`16 + 0 + 1 + 0 + 1 + 50 + 7 + 172 + 3 + 12 + 1 + 8 + 10 = 281` (`== buckets["discovered"]`; `+ 1 excluded = 282`).

---

## 2. 100% Accounting of the Frozen 216-Record `awaiting_verification` Cohort

All `216` records frozen at `2026-12-02 18:24:03 IST` are exported row-by-row with all `18` required columns in [`docs/phase11-cohort-216.csv`](phase11-cohort-216.csv) (`tender_id`, `title`, `equipment_family`, `equipment_verification`, `buyer`, `consignee`, `delivery_geography`, `geography_verification`, `deadline`, `official_procurement_status`, `corrigendum_status`, `document_availability`, `last_verification_attempt`, `verification_job_status`, `missing_evidence`, `awaiting_reason`, `auto_work_possible`, `proposed_disposition`).

### 2.1 Strict Separation: Newly Recovered Evidence vs. Clock Transition vs. Status-Classification Corrections

| Transition Mechanism | Count | Destination Disposition (`overview.py`) | Exact Tenders / Scope |
| --- | ---: | --- | --- |
| **Newly recovered official evidence** | **1** | `verified_active` | **`GEM/2026/B/8033864`** — PGIMS Rohtak, Haryana (`10` Multipara Monitors). Live job `#1638` (`21:26:50 IST`) recovered GeM `viewCorrigendum/9889809` pure extension (`material_review=false`) to **`2026-12-04 09:00:00 IST`**. |
| **Newly recovered official evidence** | **2** | `outside_target` | **`GEM/2026/B/8313379`** (formerly sole `likely_active`; p.7 PIN `208002, Kanpur` → Uttar Pradesh, job `#1637` + live check `#1639`) and **`GEM/2026/B/8289153`** (p.7 `384001` Mehsana + p.8 `VADNAGAR-384355` → Gujarat). |
| **Newly recovered official evidence** | **1** | `human_review` | **`GEM/2026/B/8226900`** — GeM GTE (`2026-12-25 15:00 IST`, buyer AIIMS Raipur CG). Live job `#1647` (`21:26:17 IST`) refreshed `gte_status` under `AMENDMENT_REVIEW` independent legal gate. |
| **Automatic clock expiration** | **1** | `expired` | **`GEM/2026/B/8156522`** — Punjab non-qualifying spares/consumables BOQ; exact deadline `2026-12-02 19:00:00 IST` elapsed automatically. |
| **Status-classification correction** | **170** | `outside_target` | Already verified `outside_target` across non-target Indian states in PostgreSQL before Phase 11 (`100%` carry explicit `delivery_outside` state evidence); exited `awaiting_verification` once WS-B removed the catch-all bug. |
| **Status-classification correction** | **11** | `human_review` | `3` future target-region material-amendment holds (`8064986`, `8244284`, `7925826` — all live-refreshed in `#1643`, `#1645`, `#1646`); `3` historical institutional amendment holds (`7060078`, `7610134`, `7863818`); `2` historical institutional listing-vs-PDF date conflicts (`7410483`, `8015198`); `2` historical GeM conflict holds whose direct `viewCorrigendum` checks (`18:40 IST`) proved past extended closing (`8096375` closed `2026-11-26 11:00`; `8205981` closed `2026-11-30 12:00`); `1` GTE deadline conflict (`7926140`, buyer AIIMS Raipur CG). |
| **Status-classification correction** | **8** | `external_blocked` | All `8` user-disabled `aiims-jammu` PDF notices (`0` scraping performed; `88` observations preserved). |
| **Status-classification correction** | **7** | `reverse_auction` | All `7` GeM Reverse Auctions (`775309`, `775808`, `778132`, `779183`, `779704`, `780599`, `780627`). |
| **Status-classification correction** | **3** | `non_qualifying` | `3` future target-region complete non-device BOQ bids (`8310386` J&K, `8298167` Punjab, `8270646` J&K). |
| **Status-classification correction** | **1** | `buyer_clarification` | **`GEM/2026/B/8005002`** (AIIMS Kichha Uttarakhand, `109` syringe pumps, `2026-12-07 11:00 IST`; Clauses 5/7/16 contradictory official terms). |
| **Status-classification correction** | **1** | `published_upcoming` | **`2026_GMCC_148679_1`** (GMC Chamba C-arm, opens `2026-12-04 17:30 IST`; `hptenders.gov.in` under NIC maintenance). |
| **Remained in `awaiting_verification`** | **10** | `awaiting_verification` | `9` historical May–Oct 2026 target-region notices with no public closed-status API + `1` non-qualifying HLL Nephrology/MGPS tender lacking a PDF deadline (detailed in Section 2.2). |
| **Total Reconciled** | **216** | **100.0% accounted** | **`4` newly recovered evidence + `1` clock expiration + `201` status-classification corrections + `10` remaining = `216`** |

### 2.2 Complete Audit of the 10 Records Remaining in `awaiting_verification` (`0` Stranded Active Bids)

| # | Tender ID | Source | Verified Region | Equipment | Recorded Deadline (IST) | Why It Remains in `awaiting_verification` (Exact Evidence) | Actionable Now? |
| ---: | --- | --- | --- | --- | --- | --- | --- |
| 1 | `JKMSCL/Criticalcare/2025-26/New/02` | `jkmscl` | J&K | Confirmed (`200` monitors) | `2026-05-27 11:00` *(past)* | `jkmsclbusiness.com` publishes PDF only with no closed/awarded status route; `jktenders.gov.in` is unreachable (`TIMEOUT`). | No — historical May 2026 |
| 2 | `JKMSCL/Criticalcare/2025-26/New/03` | `jkmscl` | J&K | Confirmed (`300` pumps) | `2026-05-27 11:00` *(past)* | Same: exact deadline passed 6 months ago; no public closed-status endpoint (`jktenders.gov.in` unreachable). | No — historical May 2026 |
| 3 | `JKMSCL/Criticalcare/2025-26/New/06` | `jkmscl` | J&K | Confirmed (`100` vents) | `2026-05-27 11:00` *(past)* | Same: exact deadline passed 6 months ago; no public closed-status endpoint (`jktenders.gov.in` unreachable). | No — historical May 2026 |
| 4 | `NIT/JKMSCL/M&E/2026/689` | `jkmscl` | J&K | Confirmed (defib + monitor) | `2026-06-05 16:00` *(past)* | Same: exact deadline passed ~6 months ago; multi-line SBD delivery is UT-wide without per-line table mapping; no closed-status API. | No — historical Jun 2026 |
| 5 | `GEM/2026/B/7461682` | `aiims-rishikesh` | Uttarakhand | Confirmed (`1` C-arm) | `2026-06-26 15:00` *(past)* | `0` linked notices on AIIMS Rishikesh; GeM ongoing-bid route returns `HTTP_ERROR` for closed Jun 2026 bids. | No — historical Jun 2026 |
| 6 | `GEM/2026/B/7606056` | `aiims-rishikesh` | Uttarakhand | Confirmed (`7` monitors) | `2026-07-25 12:00` *(past)* | `0` linked notices on AIIMS Rishikesh; GeM ongoing-bid route returns `HTTP_ERROR` for closed Jul 2026 bids. | No — historical Jul 2026 |
| 7 | `GEM/2026/B/7674064` | `aiims-rishikesh` | Uttarakhand | Confirmed (`5` defibs) | `2026-07-27 15:00` *(past)* | `0` linked notices on AIIMS Rishikesh (`job#1612`); GeM ongoing-bid route returns `HTTP_ERROR` for closed Jul 2026 bids. | No — historical Jul 2026 |
| 8 | `GEM/2026/B/7872464` | `aiims-bilaspur` | Himachal Pradesh | Ambiguous (`PAC Only` monitor) | `2026-09-01 13:00` *(past)* | `0` linked notices on AIIMS Bilaspur; PAC-only proprietary item (`ITEM_UNCONFIRMED`) and past Sep 2026 closing. | No — historical Sep 2026 PAC |
| 9 | `GEM/2026/B/8049724` | `aiims-bilaspur` | Himachal Pradesh | Confirmed (`43` pumps) | `2026-10-24 17:00` *(past)* | `0` linked notices on AIIMS Bilaspur (`job#1514`); historical Oct 2026 bid with no GeM closed-bid status endpoint. | No — historical Oct 2026 |
| 10 | `HLL/CMO/HCD/NE-MGPS/HP/26-27, Dt. 27.11.2026` | `hll` | Himachal Pradesh | Ambiguous *(forensically non-qualifying)* | `unknown` *(PDF defers to CPPP NIT)* | Saved 86-page Tender Document (`7a6e7a1efd6c`, pp. 33 & 86) proves **0 qualifying critical-care devices** (Nephrology + MGPS only); PDF omits deadline (delegated to CPPP NIT on unavailable `etenders.gov.in`). | No — non-qualifying Nephrology + MGPS |

**Conclusion:** **Zero** genuinely open, qualifying future tenders remain stranded in `awaiting_verification`.

---

## 3. Forensic Audit of All 16 `Deadline Unknown` Records (Section 9)

Every one of the `16` records carrying the `deadline_unknown` badge was audited directly against its saved official documents, observations, and PostgreSQL evidence. **Zero (`0 / 16`) have a legitimately recoverable open-bid submission deadline under strict no-invention rules** (never inventing closing times, never substituting publication or technical-opening dates, never scraping disabled `aiims-jammu`, and never treating invite-only Reverse Auction auto-extending clocks as open-bid submission deadlines).

### 3.1 Group A — 7 GeM Reverse Auctions (`primary_disposition = reverse_auction`)

Every RA has its official GeM RA Document PDF saved (`official_retrieval`). All `7` explicitly print an **RA Start Date/Time** and **RA End Date/Time** subject to **unlimited 15-minute auto-extension cycles** (*"If any seller submits the offer price during last 15 minutes of RA end time, then RA will be automatically extended for next 15 minutes... There is no limit on such RA extension cycle."*). An RA is a post-technical-qualification price-reduction stage restricted to qualified bidders of the parent bid — NOT an open competitive submission deadline — and all `7` are for **non-target states/entities**:

| # | RA Number | Saved Official PDF (SHA-256) | Parent Bid Ref | Buyer / State (from RA PDF p.1) | Item & Qty (Cover) | Official RA Schedule / Actual End (IST) | Exact Reason `deadline_unknown` Is Legitimate |
| ---: | --- | --- | --- | --- | --- | --- | --- |
| 1 | `GEM/2026/R/775309` | `10202852.pdf` (`e170fa777d6f`) | `GEM/2026/B/7966330` | NRHM State Health Society, **Gujarat** | Multipara Monitor Low End (`40`) | Scheduled `24-11 11:00` → `25-11 11:00`; actual extended end `25-11-2026 12:19:43` (`Financial Evaluation`, RA Active; job `#1493`) | Post-qualification invite-only RA with auto-extending clock; not an open bid submission deadline. |
| 2 | `GEM/2026/R/775808` | `10206177.pdf` (`421f2663ec17`) | `GEM/2026/B/7991814` | DMET, **Uttar Pradesh** | High End Multipara Monitor (`2`) | Scheduled `24-11 17:00` → `25-11 17:00`; actual extended end `25-11-2026 18:40:42` (`Financial Evaluation`, RA Active; job `#1494`) | Post-qualification invite-only RA with auto-extending clock; not an open bid submission deadline. |
| 3 | `GEM/2026/R/778132` | `10224437.pdf` (`c2605ad35f99`) | `GEM/2026/B/7445920` | BMHRC Bhopal, **Madhya Pradesh** | Defibrillator (`25`) | Scheduled `28-11 16:00` → `30-11 16:00` (auto-ext; `ra_status` `LISTING_UNCONFIRMED`) | Invite-only RA schedule with unlimited auto-extension; no open competitive submission deadline. |
| 4 | `GEM/2026/R/779183` | `10231068.pdf` (`9e8a291646d9`) | `GEM/2026/B/7999677` *(p.2)* | DHS, **Andaman & Nicobar** | Defibrillator (`6`) | Scheduled `01-12 11:00` → `02-12 11:00` (auto-ext; `ra_status` `LISTING_UNCONFIRMED`) | Invite-only RA schedule with unlimited auto-extension; no open competitive submission deadline. |
| 5 | `GEM/2026/R/779704` | `10233912.pdf` (`da1494c5c569`) | `GEM/2026/B/8079219` | MOIL Limited, **Min. of Steel** | Defibrillator (`10`) | Scheduled `01-12 16:00` → `02-12 16:00` (auto-ext; `ra_status` `LISTING_UNCONFIRMED`) | Invite-only RA schedule with unlimited auto-extension; no open competitive submission deadline. |
| 6 | `GEM/2026/R/780599` | `10241073.pdf` (`4263699b8228`) | `GEM/2026/B/8141415` | DMET Prayagraj, **Uttar Pradesh** | High End Multipara Monitor (`30`) | Scheduled `02-12 18:00` → `03-12 18:00` (auto-ext; `ra_status` `LISTING_UNCONFIRMED`) | Invite-only RA schedule with unlimited auto-extension; no open competitive submission deadline. |
| 7 | `GEM/2026/R/780627` | `10241344.pdf` (`07055c67bec8`) | `GEM/2026/B/8141730` | DMET Prayagraj, **Uttar Pradesh** | Syringe Infusion Pump (`45`) | Scheduled `02-12 18:00` → `03-12 18:00` (auto-ext; `ra_status` `LISTING_UNCONFIRMED`) | Invite-only RA schedule with unlimited auto-extension; no open competitive submission deadline. |

### 3.2 Group B — 8 User-Disabled `aiims-jammu` PDF Listings (`primary_disposition = external_blocked`)

`aiims-jammu` remains **user-disabled** (`88` observations preserved, `0` verification jobs, `0` downloads from `aiimsjammu.edu.in`). The imported `tenders-new` index carries **publication dates only** (never closing dates/times). Crucially, cross-matching the GeM document numbers embedded in the 8 filenames against canonical public GeM tenders in PostgreSQL proves **all 4 current Nov/Oct 2026 AIIMS Jammu bids are already tracked and verified via public GeM**, while the other 4 are older Oct 2025–Apr 2026 notices:

| # | `aiims-jammu` Record ID | Listing Pub. Date | Embedded GeM Doc ID | Canonical Public GeM Coverage in DB | Exact Reason `deadline_unknown` Is Legitimate |
| ---: | --- | --- | --- | --- | --- |
| 8 | `Final-GeM-Bidding-10137208.pdf` | `2026-11-13` | `10137208` | **Already tracked:** `GEM/2026/B/8249367` (`verified_active`, `21` monitors, closes `2026-12-11 18:00 IST`) | Source user-disabled; listing prints pub date only (no closing time). Zero coverage gap (tracked canonically on GeM). |
| 9 | `GeM-Bidding-9925584.pdf` | `2026-10-05` | `9925584` | **Already tracked:** `GEM/2026/B/8064986` (`human_review`, `30` defibs, closes `2026-12-09 18:00 IST`) | Source user-disabled; listing prints pub date only. Zero coverage gap (tracked canonically on GeM). |
| 10 | `GeM-Bidding-10167158-3.pdf` | `2026-11-23` | `10167158` | **Already tracked:** `GEM/2026/B/8275287` (`verified_active`, `10` ICU vents, closes `2026-12-17 18:00 IST`) | Source user-disabled; listing prints pub date only. Zero coverage gap (tracked canonically on GeM). |
| 11 | `GeM-Bidding-10183834.pdf` | `2026-11-23` | `10183834` | **Already tracked:** `GEM/2026/B/8289539` (`verified_active`, `35` infusion pumps, closes `2026-12-14 18:00 IST`) | Source user-disabled; listing prints pub date only. Zero coverage gap (tracked canonically on GeM). |
| 12 | `GeM-Bidding-8975222-2.pdf` | `2026-02-24` | `8975222` | None (historical Feb 2026 notice) | Source user-disabled; listing prints pub date only; cannot infer deadline from pub date. |
| 13 | `GeM-Bidding-8485742-1-1.pdf` | `2025-10-26` | `8485742` | None (historical Oct 2025 notice) | Source user-disabled; listing prints pub date only; cannot infer deadline from pub date. |
| 14 | `GeM-Bidding-8483966.pdf` | `2025-11-03` | `8483966` | None (historical Nov 2025 notice) | Source user-disabled; listing prints pub date only; cannot infer deadline from pub date. |
| 15 | `GeM-Bidding-9180770-1-1.pdf` | `2026-04-12` | `9180770` | None (historical Apr 2026 notice) | Source user-disabled; listing prints pub date only; cannot infer deadline from pub date. |

### 3.3 Group C — 1 HLL MGPS Tender (`HLL/CMO/HCD/NE-MGPS/HP/26-27, Dt. 27.11.2026`)

- **Saved official Tender Document:** `91dacc0f5b8d3192aa89bc86db450dc1hYWCeYA.pdf` (`1,090,171 B`, `86` pp., `sha256: 7a6e7a1efd6c5f2afbf7b7df51420a6ce53d37eca419540b70ae34a1110cb264`).
- **Exact reason `deadline_unknown` is legitimate:** The 86-page Tender Document contains **no closing date or time** — Section I Clause 9 (p. 8) and Clause 10 (p. 12) explicitly delegate submission deadlines to the separate NIT on `https://etenders.gov.in/eprocure/app` (*"Bid shall be received only online on or before the date and time as notified in NIT"*). While HLL's notice page (`notice_id=12666`) displays `listed_end_date_text = "09-12-2026 03:00 PM"`, that listing date is **uncorroborated** by the Tender Document and CPPP (`etenders.gov.in`) remains down under NIC maintenance (`REDIRECT_DISALLOWED`, confirmed `18:25 IST` by WS-D). Under strict no-invention rules, copying an uncorroborated listing timestamp into a verified deadline is prohibited.
- **Forensic scope proof (non-qualifying):** Section IV *List of Requirements* (p. 33) and Section XV *Site Details* (p. 86) establish that this tender procures **only Nephrology equipment and MGPS**: `16` Hemo Dialysis Machines, `8` RO Plant Systems, `8` Dialysis Reprocessors, and `6` Centralized MGPS across 8 HP hospitals — **zero qualifying critical-care equipment** (no ventilators, defibrillators, multiparameter monitors, C-arms, or syringe/infusion pumps).

---

## 4. Verification of `Likely Active`, Unfinished Eligible Inventory & Newly Promoted `GEM/2026/B/8033864` (Sections 6 & 20)

### 4.1 Major Discovery & Promotion: `GEM/2026/B/8033864` (PGIMS Rohtak, Haryana → **`verified_active` `15 → 16`**)

Auditing all `45` non-active target/unverified records in the 281-tender inventory uncovered **`GEM/2026/B/8033864`** silently stranded in the pre-Phase-11 `awaiting_verification` backlog because its sole live verification job (`#1027`, `2026-11-30 17:32:01 IST`) failed with a transient `NETWORK_ERROR` on `gem_status` while its `2026-11-30 17:29 IST` GeM observation already recorded `listed_end_date = 2026-12-04`:

- **Official Bid Original:** `9889809.pdf` (`137,747 B`, `11` pp., dated `14-09-2026`, `sha256: 640a4e20a7621da7...`).
- **Buyer / Consignee / Delivery:** Health Department Haryana — **University of Health Sciences, Rohtak (PGIMS Rohtak)**; consignee `Sanjay Gupta, 124001, PGIMS, ROHTAK 124001 University of Health Sciences, Rohtak HARYANA` (**Haryana**, `15` days delivery; `director.pgims@hry.nic.in`, `buyer70.hdh.hr@gembuyer.in`).
- **Confirmed Equipment:** **`10` units — `Multipara Monitor - Low End (V2) (Q2)`** (`PATIENT_MONITORS`, Extra Neonatal Probe + pediatric cuff instead of adult cuff).
- **Commercial Terms:** EMD `No`, ePBG `3.00%` (`84 months`), Warranty `2 Years` + Post-Warranty CMC `5 Years` (`3%–25%`), Bid-to-RA enabled (`H1 Elimination`), Turnover `₹2L` bidder / `₹15L` OEM, MSE/Startup relaxation `Yes | Complete`.
- **Live Verification Proof (Job `#1638`, `POST /verification/jobs` `recheck_status`, completed `2026-12-02 21:26:50 IST`):**
  - GeM ongoing search + `viewCorrigendum/9889809` (`sha256: c89c7325f5e40d22...`): **`material_review = false`**, pure 3-step date-extension chronology (`24-09-2026 13:00` → `07-11-2026 17:00` → `03-12-2026 09:00` → **`04-12-2026 09:00:00 IST`**, opening `05-12-2026 09:00:00 IST`).
  - **Outcome:** `job#1638` finished `complete`; **`GEM/2026/B/8033864` promoted cleanly into `verified_active` (`15 → 16`)**, closing in **~35.5 hours (`4 Dec 09:00 IST`)**!

### 4.2 Sole `Likely Active` Resolved: `GEM/2026/B/8313379` (`likely_active: 1 → 0`)

- **Official Bid Original:** `10211484.pdf` (`156,484 B`, `15` pp., `sha256: 3c2a7e7678cdd97c...`), `4` `Neonatal Ventilators (Q2)`, closes `2026-12-05 18:00:00 IST`.
- **Verified Delivery Geography:** Page 1 Ministry/State `Uttar Pradesh` (DMET UP); Page 7 Consignee `Manish Kumar, 208002, Swaroop Nagar, Kanpur`; Page 9 Actual Delivery Address **`Principal GSVM Medical College Kanpur`** → **Uttar Pradesh (`outside_target`)**.
- **Live Verification Proof:** WS-C `reprocess_saved` job `#1637` (`18:41:45 IST`, `official-layout-15`) resolved PIN `208002` → `outside_target` (Uttar Pradesh), and WS-A live `recheck_status` job `#1639` (`21:26:54 IST`) confirmed ongoing status `2026-12-05 18:00:00 IST` with `corrigendum = none`. **`likely_active` is now `0`.**

### 4.3 All Other Unfinished / Eligible Target-Region & Retryable Checks Across the 281 Inventory

- **Durable verification jobs executed via `POST http://127.0.0.1:8775/verification/jobs` (`21:25:52–21:26:54 IST`, `0` document re-downloads, `0` outside-target spam):**

| Job ID | Tender ID | Action | State / Code | Completed (IST) | Outcome |
| ---: | --- | --- | --- | --- | --- |
| `#1638` | `GEM/2026/B/8033864` | `recheck_status` | **`complete`** | `21:26:50` | **Promoted to `verified_active` (`15 → 16`)** — PGIMS Rohtak Haryana `10` monitors, closes `2026-12-04 09:00 IST` (`material_review=false`). |
| `#1639` | `GEM/2026/B/8313379` | `recheck_status` | `partial` (`gem_status: complete`) | `21:26:54` | Confirmed ongoing `2026-12-05 18:00 IST`, `corrigendum=none`; resolved `outside_target` (Kanpur, UP). |
| `#1640` | `GEM/2026/B/8051265` | `recheck_status` | **`complete`** | `21:25:57` | Urgent Haryana `40` pumps freshly verified (`2026-12-03 15:00 IST`, no newer amendments). |
| `#1641` | `GEM/2026/B/8258438` | `recheck_status` | **`complete`** | `21:26:22` | Urgent Chandigarh `20` monitors extension confirmed effective (`2026-12-04 12:00 IST`). |
| `#1642` | `GEM/2026/B/8005002` | `recheck_status` | `partial` (`MATERIAL_AMENDMENT_REVIEW`) | `21:26:33` | Urgent AIIMS Kichha `109` pumps delta verified — `0` newer GeM clarifications; remains `buyer_clarification`. |
| `#1643` | `GEM/2026/B/8064986` | `recheck_status` | `partial` (`MATERIAL_AMENDMENT_REVIEW`) | `21:26:42` | Urgent AIIMS Vijaypur `30` defibs delta verified — `0` newer GeM clarifications; remains `human_review`. |
| `#1644` | `GEM/2026/B/8315522` | `recheck_status` | **`complete`** | `21:26:06` | Urgent HLL HP `164` devices freshly verified (`hll_listing` + `gem_status` both `complete`, `corrigendum=none`). |
| `#1645` | `GEM/2026/B/8244284` | `recheck_status` | `partial` (`MATERIAL_AMENDMENT_REVIEW`) | `21:26:27` | Future J&K CHC Ramgarh `1` C-arm (`2026-12-05 13:00 IST`) verified unchanged; remains `human_review`. |
| `#1646` | `GEM/2026/B/7925826` | `recheck_status` | `partial` (`MATERIAL_AMENDMENT_REVIEW`) | `21:26:14` | Future UK AIIMS Rishikesh `22` monitors (`2026-12-22 17:00 IST`) verified unchanged (`rishikesh_listing: complete`); remains `human_review`. |
| `#1647` | `GEM/2026/B/8226900` | `recheck_status` | `partial` (`AMENDMENT_REVIEW`) | `21:26:17` | Future GTE (`2026-12-25 15:00 IST`, buyer AIIMS Raipur CG) refreshed; transitioned cleanly from `awaiting_verification` → `human_review`. |

- **Additional Read-Only Audits Completing Target-Region Coverage:**
  - `GEM/2026/B/8096375` (ESIC Hospital Kala Amb, HP, `1` defib): Direct GeM `viewCorrigendum/9961526` check (`18:40:54 IST`, `sha b8587bf5...`) proved final extended closing **`2026-11-26 11:00:00 IST`** (expired 6 days ago, no longer ongoing, had `1` material amendment `2026-10-29 11:49:34`; stays `human_review`).
  - `GEM/2026/B/8205981` (GMC Baramulla, J&K, `8` neonatal monitors): Direct GeM `viewCorrigendum/10087502` check (`18:40:57 IST`, `sha 8ea3e822...`) proved final extended closing **`2026-11-30 12:00:00 IST`** (expired 2 days ago, no longer ongoing, pure date extensions only; stays `human_review`).
  - `5` recently-expired target-region GeM bids (`8304644`, `8293369`, `8292887`, `8245828`, `8278925`): Checked live on GeM (`18:40:59–18:41:00 IST`) → `0 / 5` ongoing (no uncaptured late extensions).
  - `7` `verification_recovery.eligible_stages` retryable tenders (`8044124`, `8309126`, `8326967`, `8332767`, `8047555`, `8318288`, `8303330`): All `7 / 7` are already verified **`outside_target`** — intentionally not re-polled per anti-spam policy.

---

## 5. Urgent Procurement Checks (Section 20, Live Verified `2026-12-02 18:25–21:27 IST`)

| Priority | Tender ID & Buyer / Region | Scope & Qty | Effective Closing (IST) | Live Verification Timestamp & Evidence | Current Disposition & Operational Action |
| --- | --- | --- | --- | --- | --- |
| **URGENT 1 (<24h)** | **`GEM/2026/B/8051265`** — HITES / NCI-AIIMS Badsa, Jhajjar (**Haryana**) | `40` Volumetric Infusion Pumps (Q2) | **`2026-12-03 15:00:00`** *(~17.5 hrs remaining)* | Job `#1640` (`21:25:57 IST`, `complete`) + `viewCorrigendum/9909754` (`sha 04cf00cb...`): 4 date-only extensions (`22 Oct → 5 Nov → 19 Nov → 3 Dec 15:00`), `material_review=false`, **0 newer amendments**. | **`verified_active`** — Finalize & submit bid before **tomorrow 15:00 IST**. |
| **URGENT 2 (NEW, <36h)** | **`GEM/2026/B/8033864`** — PGIMS Rohtak, UHS Rohtak (**Haryana**) | `10` Multipara Monitors - Low End (V2) (Q2) *(+ neonatal probe & ped. cuff)* | **`2026-12-04 09:00:00`** *(~35.5 hrs remaining)* | **Newly promoted** via Job `#1638` (`21:26:50 IST`, `complete`) + `viewCorrigendum/9889809` (`sha c89c7325...`): 3 date-only extensions (`24 Sep → 7 Nov → 3 Dec → 4 Dec 09:00`), `material_review=false`, EMD `No`. | **`verified_active`** *(newly recovered from backlog!)* — Review specs & submit before **4 Dec 09:00 IST**. |
| **URGENT 3 (<40h)** | **`GEM/2026/B/8258438`** — GMCH Sector 32 (**Chandigarh**) | `20` High End Multipara Monitors (V3) (Q2) | **`2026-12-04 12:00:00`** *(~38.5 hrs remaining)* | Job `#1641` (`21:26:22 IST`, `complete`) + `viewCorrigendum/10147955` (`sha 62e997de...`): 1 Dec extension (`15:32:11`) to **`4 Dec 12:00`** remains effective, `material_review=false`, **0 newer amendments**. | **`verified_active`** — Submit before **4 Dec 12:00 IST**. |
| **URGENT 4 (Delta Only)** | **`GEM/2026/B/8005002`** — AIIMS Rishikesh / Kichha (**Uttarakhand**) | `109` Syringe Infusion Pumps (Q2) | **`2026-12-07 11:00:00`** | Job `#1642` (`21:26:33 IST`) + `viewCorrigendum/9856752` (`18:39:02 IST`, exact same 3 events: `4 Nov 12:02`, `4 Nov 12:04` C3, `16 Nov 10:44`) + AIIMS Rishikesh `page_id=2525` (`18:40:54 IST`, `185` rows; `8005002` row unchanged with exact same 3 linked PDFs). **0 newer official clarifications** on Clauses 5, 7, or 16. | **`buyer_clarification`** — Remains properly held out of `verified_active` pending buyer clarification (draft questions & verified contacts remain in [`docs/phase9-evidence-resolution.md`](phase9-evidence-resolution.md); nothing sent). |
| **URGENT 5 (Delta Only)** | **`GEM/2026/B/8064986`** — AIIMS Vijaypur, Samba (**Jammu & Kashmir**) | `30` Bi-Phasic Defibrillators (Q2) | **`2026-12-09 18:00:00`** | Job `#1643` (`21:26:42 IST`) + `viewCorrigendum/9925584` (`18:39:05 IST`, exact same 2 events: `27 Nov 13:35:44` ext to `9 Dec 18:00`, `27 Nov 13:50:11` material C3). **0 newer official clarifications** on the 5 Phase 10 judgment items (Clause 18 ATC overwrite, CPR feedback mandatory vs. upgradable, warranty/CAMC/uptime contradictions, handwritten CDSCO/blank turnover, internal defib/5-lead ECG mismatch). | **`human_review`** — Remains properly held out of `verified_active` pending human legal/technical sign-off (`aiims-jammu` kept disabled). |
| **URGENT 6 (Coordinated)** | **`2026_GMCC_148679_1`** — GMC Chamba (**Himachal Pradesh**) | C-arm imaging system *(pending doc verification)* | Opens **`2026-12-04 17:30:00`**, closes `2026-12-17 12:00:00` | Coordinated with WS-D (`p11-ws-d-sources`, board `#75`, **zero duplicate requests sent**): `hp-etenders` (`https://hptenders.gov.in/nicgep/app`) checked once at `2026-12-02 18:25:31 IST` → still `REDIRECT_DISALLOWED` (`HTTP 302 → Announcement.html`, NIC GePNIC maintenance). | **`published_upcoming`** — Recheck once `hptenders.gov.in` exits NIC maintenance / submission opens on `4 Dec 17:30 IST`. |
| **URGENT 7 (Freshness & Exact Count)** | **`GEM/2026/B/8315522`** — HLL Lifecare (**Himachal Pradesh**) | **`164` confirmed devices** across 9 lines (`6` Central Monitoring Systems excluded) | **`2026-12-09 17:00:00`** | Job `#1644` (`21:26:06 IST`, `complete`: both `hll_listing` and `gem_status` `complete`; `corrigendum=none`, `sha 3c429b3f...`). Verified against DB `tender_items` and saved BOQ CSV (`d44f38631720ffd6`, 13 lines): **Confirmed = `164`** (`25` Infusion Pump + `10` Defibrillator + `21` Patient Monitor w/ Neonatal Probe + `12` Patient Monitor w/ NIBP/EtCO2 + `17` Invasive Multipara + `35` Non-invasive Multipara + `9` Patient Monitor + `5` High End Patient Monitor + `30` Syringe Pump); **Excluded = `26`** (`12` ECG 6-Ch, **`6` Central Monitoring System**, `7` Anesthesia Workstation, `1` Boyles Apparatus). | **`verified_active`** — Freshly verified & exact `164`-device / `6`-CMS-excluded count confirmed intact. |
| **Also Monitored (Future Holds)** | **`GEM/2026/B/8244284`** (HSCC / CHC Ramgarh, Samba, **J&K**, `1` C-arm, `2026-12-05 13:00`) & **`GEM/2026/B/7925826`** (AIIMS Rishikesh, **Uttarakhand**, `22` High-End Monitors, `2026-12-22 17:00`) | `1` C-arm (`8244284`) / `22` High-End Monitors (`7925826`) | `2026-12-05 13:00` / `2026-12-22 17:00` | Jobs `#1645` (`21:26:27 IST`) & `#1646` (`21:26:14 IST`): both confirmed ongoing with dated material amendments (`8244284`: `24 Nov 20:53`; `7925826`: `1 Dec 15:43`, plus `0` linked notices on Rishikesh listing). | **`human_review`** — Both properly held pending human review of their dated GeM material corrigenda (`8244284` closes in ~3 days). |

---

## 6. Preserved Invariants & Workstream A File Ownership Verification

- **Strict Workstream A ownership respected:** Created ONLY [`docs/phase11-cohort-216.csv`](phase11-cohort-216.csv) and [`docs/phase11-verification-backlog.md`](phase11-verification-backlog.md). Zero `.py` or `.tsx` files edited; zero touches to `/Users/harshkhurdi/Desktop/critical-app`; zero git pushes; zero external communications sent.
- **Database & operational invariants verified live (`21:27 IST`):**
  - `aiims-jammu`: remains `user_disabled`, `88` source observations preserved, `0` scan/verification requests issued.
  - Protected originals: **`565` `document_files` (`420,553,204` bytes)** 100% intact.
  - `local_scan_schedule`: **`off`**.
  - Verification queue: **`0` queued, `0` running** (`complete: 89`, `partial: 1,555`, `blocked: 2`).
  - `GEM/2026/B/8315522`: **`9` confirmed lines = exact `164` devices** (`6` Central Monitoring Systems excluded).
  - Legal & active verification gates: **0 weakened**; `verified_active` (`16`) strictly enforces exact future deadline, verified target-region delivery, confirmed equipment, open status, and zero unresolved material amendments/conflicts.
