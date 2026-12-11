# Phase 15: Independent Official-Source Tender Discovery Recall Benchmark & Root-Cause Audit (Sections 8 & 15)

**Worker:** `p15-discovery-recall` (`Gemini 4 Neon XHigh`)  
**Phase 15 Sections Covered:** Section 8 (Independent Official-Source Discovery Recall Benchmark & HP/Uttarakhand Deep Probe) & Section 15 (Missed-Tender Root-Cause Analysis & Actionable Fix Handoff)  
**Execution Date & Time:** `7 December 2026` (`11:53–15:25 IST`)  
**Canonical Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Live Stack Baseline (`2026-12-07 15:18 IST`):** FastAPI `http://127.0.0.1:8775/overview` (`active=19`, `closing_24h=1`, `closing_3=7`, `closing_7=10`, `closing_14=17`) · PG18 (`.runtime/pg-socket:55432`, `db=criticalcare`, Alembic `0038_phase12_new_sources`, parser `official-layout-17`)  
**Independence & Compliance Protocol:** All official public sources were queried **independently FIRST** (`11:55–15:17 IST`, respecting `robots.txt`, `truststore` TLS, and rate limits) **before** querying PostgreSQL `tenders` or `/overview`. Zero `.py`/`.tsx` files were modified; all concrete code-level root causes are handed off to `@coordinator` with exact file paths, line numbers, and reproductions.

---

## 1. Executive Summary & Headline Benchmark Metrics

We independently assembled a fresh benchmark of **`38` genuine qualifying official procurement tenders** (`37` publicly accessible + `1` externally blocked on `hptenders.gov.in` maintenance) plus **`15` live non-qualifying / outside-target control tenders** by sweeping:
- **100% of all 33 clinical GeM categories nationwide** (`bidplus.gem.gov.in/search-bids`, 90-day window `2026-12-07` to `2027-03-07`, **`133` live nationwide bids**, verifying all **`81`** non-outside-state official GeM PDFs directly),
- **All 6 target states' Health & Medical Education departments on GeM** (including `organization='N/A'` state departments discovered via `dept-list-adv`, plus HLL Lifecare, HITES, and PGIMER), and
- **19 live institutional & centralized agency portals** (HLL pages 1–6 + detail pages/PDFs, HITES public JSON API current + regional archive, AIIMS Jammu, AIIMS Bilaspur, AIIMS Rishikesh, SKIMS, JKMSCL, RPGMC Tanda, AIMSS Chamiana, GMC Chamba, AIMS Mohali, GMC Patiala, NHM Punjab, UHSR Rohtak, SHKM GMC, KCGMC Karnal).

Cross-checking the independent benchmark against live PostgreSQL (`tenders`, `tender_items`, `current_tender_regions`, `tender_documents`, `verification_evidence`, `active_tenders`) and `/overview` produced the following measured scores:

| Benchmark Metric | Exact Ratio | Measured Rate | Scope & Interpretation |
| --- | :---: | ---: | --- |
| **Discovery Recall (Accessible Official Sources)** | **`37 / 37`** | **`100.0%`** | Every accessible qualifying tender across GeM, HLL, HITES, AIIMS Jammu/Bilaspur/Rishikesh, SKIMS, and JKMSCL is present in PostgreSQL `tenders` (incl. `38 / 38 = 100.0%` including externally blocked `2026_GMCC_148679_1`). |
| **Equipment-Classification Recall (Confirmed 5-Family)** | **`36 / 37`** | **`97.3%`** | `1` miss: AIIMS Bilaspur `GEM/2026/B/7872464` (*High End Advanced Multipara Monitor with continuous cardiac output Monitoring*) stuck in `review` (`ITEM_UNCONFIRMED`). |
| **Regional Delivery Recognition Recall (Full Target-Region Match)** | **`34 / 37`** | **`91.9%`** | **`3` HIGH-IMPACT MISSES** hidden in `outside_target` due to HLL/HITES HQ placeholder consignees (`GEM/2026/B/8351612` HP 5-CCB `65` devices; HITES `GEM/2026/B/7986174` `449` Defibrillators across 4 target regions; HITES `GEM/2026/B/7986969` `1,753` Syringe Pumps across 2 target regions). |
| **Document Retrieval Success Rate** | **`37 / 37`** *(primary)*<br>**`36 / 37`** *(incl. ATC)* | **`100.0%`** *(primary)*<br>**`97.3%`** *(complete)* | All `37/37` accessible tenders have `≥1` official retrieved primary PDF; `1` tender (`GEM/2026/B/8351612`) lacked retrieval of its linked `Buyer uploaded ATC document` (`ATC118` on `fulfilment.gem.gov.in/contract/slafds`). |
| **Verified Active Recognition Rate (All Open Accessible Qualifying)** | **`19 / 24`** | **`79.2%`** | Of `24` currently open accessible qualifying tenders: `19` are `verified_active`, `2` (`8064986`, `7925826`) are properly held in `human_review` (material corrigenda), `2` (`7986174`, `7986969`) are missed from target regions & also carry material corrigenda, and **`1` clean tender (`GEM/2026/B/8351612` HP)** is missed solely due to ATC118 delivery gap. |
| **Verified Active Recognition Rate (Clean Eligible — Excl. 4 Legal Material-Corrigendum Holds)** | **`19 / 20`** | **`95.0%`** | Fixing the single HLL `ATC118` delivery gap on **`GEM/2026/B/8351612`** immediately raises clean eligible active recognition to **`20 / 20 (100.0%)`** and doubles Himachal Pradesh active coverage **`1 → 2`**. |
| **False-Positive Rate (`verified_active` Audit + Live Non-Qualifying Controls)** | **`0 / 19`** *(active)*<br>**`0 / 15`** *(controls)* | **`0.0%`** | All `19/19` live `verified_active` tenders are genuine qualifying 5-family target-region opportunities; `0/15` independently sampled non-qualifying or outside-target live tenders entered `verified_active`. |

> [!IMPORTANT]
> **Biggest Commercial Discovery of Phase 15:** Independent sweeping uncovered **three live, high-value target-region critical-care tenders** that the application had ALREADY discovered and equipment-confirmed, yet silently buried in `outside_target` (`regions=[]`) because their GeM primary PDFs show HLL/HITES headquarters addresses:
> 1. **`GEM/2026/B/8351612`** (**HLL Lifecare HP 5 Critical Care Blocks**, closes `18 Dec 2026 13:00 IST`, EMD ₹11L) — **55 ICU Ventilators + 5 Portable Ventilators + 5 Infusion Pumps = 65 devices** across **`Dr. RKGMC Tanda`, `SLBSGMC Mandi`, `RH Una`, `CH Ghawandal`, `AIMSS Chamiyana` (Himachal Pradesh)** (`ATC118` Section P, Page 64 / PDF Page 66).
> 2. **`GEM/2026/B/7986174`** (**HITES PMSSY**, closes `16 Dec 2026 15:00 IST`, **₹22.45 Crore**, EMD ₹44.90L) — **449 Defibrillators with CPR Monitoring & TC Pacing** explicitly naming **`AIIMS Bilaspur (HP)`**, **`AIIMS Rewari (Haryana)`**, **`AIIMS Awantipora (J&K)`**, and **`AIIMS Bathinda (Punjab)`** in its already-downloaded 3.15 MB `.doc` ATC (Section V, Part VI). *(Also has `extension_with_material_review` → belongs in `human_review`, not `outside_target`.)*
> 3. **`GEM/2026/B/7986969`** (**HITES PMSSY**, closes `16 Dec 2026 15:00 IST`, **₹5.96 Crore**, EMD ₹11.92L) — **1,753 Syringe Infusion Pumps** explicitly naming **`AIIMS Rewari (Haryana)`** and **`AIIMS Awantipora (J&K)`** in its already-downloaded 3.15 MB `.doc` ATC (Section V, Part VI). *(Also has `extension_with_material_review` → belongs in `human_review`, not `outside_target`.)*

---

## 2. Dedicated Deep Probe: Himachal Pradesh & Uttarakhand Low Active Count Diagnosis

A primary mandate of Phase 15 was establishing empirically whether the low `verified_active` count in **Himachal Pradesh (`1`)** and **Uttarakhand (`1`)** reflects genuine market volume, external portal outage, or an application discovery/verification gap.

### 2.1 Himachal Pradesh — Empirical Findings (`Discovery/Verification Gap` + `External Outage`)
- **Live GeM Clinical Category Census (`33` categories, `133` bids nationwide):** Found `0` direct HP state-department category bids.
- **Live GeM State Health Department Census (`buyerState='HIMACHAL PRADESH'`):**
  - `organization='N/A'`, `department='Health and Family Welfare Department Himachal Pradesh'`: **`6` total active bids** (`0` qualifying critical-care equipment — Arthroscopic Instrument, Glucometer Strips, Lab Consumables BOQ, Laptops, Desktops, Vertical Autoclave).
  - `Dr YASHWANT SINGH PARMAR MEDICAL COLLEGE NAHAN`: **`0`** active bids; `Dental Health Services HP`: **`0`** active bids.
- **Live Institutional & Agency Portals:**
  - `aiims-bilaspur`: `0` open critical-care bids (`4` closed 2026 bids: `8049724`, `7872464`, `7610134`, `7060078`).
  - `rpgmc-tanda`, `aimss`, `gmc-chamba` institutional sites: `0` open critical-care bids.
  - **`hll` (`lifecarehll.com/tender`):** **`2` major open HP critical-care packages**:
    1. `GEM/2026/B/8315522` (4-MCH HP, `164` devices, closes `9 Dec`) → **`verified_active` (PASS)**.
    2. **`GEM/2026/B/8351612`** (**5-CCB HP, `65` devices: 55 ICU Ventilators + 5 Portable Ventilators + 5 Infusion Pumps**, published `4 Dec`, closes `18 Dec`) → **VERIFY GAP: wrongly marked `outside_target` (Kerala HQ `695012`)!**
  - **`hites` (`api.hllhites.com` + GeM):** **`GEM/2026/B/7986174`** (**449 Defibrillators including `AIIMS Bilaspur, Himachal Pradesh`**, closes `16 Dec`) → **VERIFY GAP: `.doc` ATC unparsed, wrongly marked `outside_target` (Noida HQ `201307`)!**
  - **External Outages:** `hp-etenders` (`hptenders.gov.in`, `302 → Announcement.html`, blocking **`2026_GMCC_148679_1`** GMC Chamba C-Arm closing `17 Dec` plus all HPMSCL/DMER/GMC state tenders) and `igmc-shimla` (`TimeoutError`) remain externally unavailable as of `7 Dec 11:53 IST`.
- **Verdict for Himachal Pradesh:** HP's `1` `verified_active` count is **NOT merely low market volume** — **3 of 4 real active HP critical-care opportunities are missing from HP's active/review views**: `1` due to `hptenders.gov.in` NIC outage (`2026_GMCC_148679_1`) and **`2` due to concrete, fixable HLL/HITES ATC delivery-extraction gaps (`8351612` & `7986174`)**. Fixing `8351612` immediately doubles HP `verified_active` from **`1 → 2`** (`+65` devices).

### 2.2 Uttarakhand — Empirical Findings (`Genuine Market Volume` + `Disciplined Legal Hold` + `GePNIC 2X CAPTCHA`)
- **Live GeM Clinical Category Census (`33` categories, `133` bids nationwide) + State Departments (`31` live Uttarakhand health/DME bids):**
  - `Medical Education Department Uttarakhand` (`org='N/A'`): **`4`** active bids (Ultrasound, Fire AMC, Security FMS, Electric Cars — `0` critical-care).
  - `Medical Health and Family Welfare Department Uttarakhand` (`org='N/A'`): **`14`** active bids — **`1`** qualifying critical-care bid (**`GEM/2026/B/8346503`**, 26 Multipara Monitors, Dehradun, closes `18 Dec` → **`verified_active`**!), plus `1` Anaesthesia Workstation (`8064433`, outside the 5 families), `1` Monthly Ambulance Service (`8327064`), `1` Rudraprayag BOQ (`8307273`: BP Apparatus / Examination Gloves / OVE Kit — non-qualifying), and lab/IT/ECG/autoclave tenders.
  - `Uttarakhand Health and Family Welfare Society Dehradun `: **`13`** active bids — inspected `GEM/2026/B/8289330` (CMO Pithoragarh, BOQ `items for hospital`): BOQ CSV confirmed **non-qualifying consumables** (Micropore Tape, Bandages, Disposable Syringes 3/5/10ml, Gloves, Drip Sets, IV Cannulas, Plastic Aprons); remaining 12 are Hematology/PCR/Biochemistry/Spirometer/BMW.
- **Live Institutional Portal (`aiims-rishikesh`):**
  - **`GEM/2026/B/7925826`** (AIIMS Rishikesh, 22 High-End Multipara Monitors, extended to `22 Dec 2026`) → **Discovered & Uttarakhand-verified**, properly held in **`human_review`** due to unretrieved `01 Dec` material corrigendum & Odisha/MII/CMS conflicts.
  - **`GEM/2026/B/8005002`** (AIIMS Kichha Satellite Centre, 109 Syringe Pumps) → Closed today `07 Dec 11:00 IST`, properly held in **`buyer_clarification`**.
  - `4` historical closed 2026 bids (`8015198` C-Arm, `7863818` Defibrillator, `7674064` Defibrillator Kichha, `7606056` Monitors) → All **`4/4` discovered, confirmed, Uttarakhand-verified, and retrieved**.
- **External Friction:** `uttarakhand-etenders` (`uktenders.gov.in`, GePNIC 2X) lists `371` active state organisations (including DME, DG Medical Health, NHM Uttarakhand, and all state GMCs) whose search/organisation pages require interactive human CAPTCHA (`21` checkpoints gated).
- **Verdict for Uttarakhand:** **Zero missed GeM critical-care tenders.** Uttarakhand's `1` `verified_active` (+ `1` open `human_review` `7925826` + `1` today-closing `buyer_clarification` `8005002`) accurately reflects **genuine GeM market volume + strict material-corrigendum discipline + `uktenders.gov.in` GePNIC 2X CAPTCHA gating**.

---

## 3. Regional & Equipment-Family Breakdown (`N = 38` Benchmark, `37` Accessible)

### 3.1 Breakdown by Target Region *(multi-region tenders counted under each true delivery state)*

| Target Region | Benchmark Total (Acc.) | Discovered (Acc.) | Regional Delivery Recognized | Open Accessible Qualifying | Clean Open Eligible *(excl. legal holds)* | Live `verified_active` | Primary Gap / Observation |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | --- |
| **Chandigarh** | `6` (`6`) | `6 / 6` (`100%`) | `6 / 6` (`100%`) | `5` | `5` | **`5`** | Zero gaps (`8258438` closed naturally `12:00 IST` today). |
| **Punjab** | `4` (`4`) | `4 / 4` (`100%`) | `3 / 4` (`75.0%`) | `4` | `3` | **`3`** | Missed region on HITES `7986174` (AIIMS Bathinda in `.doc` ATC). |
| **Haryana** | `6` (`6`) | `6 / 6` (`100%`) | `4 / 6` (`66.7%`) | `6` | `4` | **`4`** | Missed region on HITES `7986174` & `7986969` (AIIMS Rewari in `.doc` ATC). |
| **Himachal Pradesh** | `8` (`7`) | `7 / 7` (`100%`) | `5 / 7` (`71.4%`) | `3` *(+1 NIC outage)* | `2` | **`1`** | **2 regional misses** (`8351612` HLL 5-CCB; `7986174` AIIMS Bilaspur) + `1` equip miss (`7872464`) + `1` NIC outage (`2026_GMCC_148679_1`). |
| **Uttarakhand** | `7` (`7`) | `7 / 7` (`100%`) | `7 / 7` (`100%`) | `2` | `1` | **`1`** | Zero GeM/institutional misses (`7925826` legal hold; `8005002` closed `11:00 IST`). |
| **Jammu and Kashmir** | `12` (`12`) | `12 / 12` (`100%`) | `10 / 12` (`83.3%`) | `9` | `6` | **`6`** | Missed region on HITES `7986174` & `7986969` (AIIMS Awantipora in `.doc` ATC); `8064986` legal hold. |

### 3.2 Breakdown by Equipment Family *(multi-family packages counted under each true family)*

| Equipment Family | Benchmark Total (Acc.) | Discovered (Acc.) | Strictly Confirmed (`tender_items`) | Classification Recall | Miss Detail |
| --- | :---: | :---: | :---: | ---: | --- |
| **`VENTILATORS`** | `9` (`9`) | `9 / 9` | `9 / 9` | **`100.0%`** | None |
| **`DEFIBRILLATORS`** | `7` (`7`) | `7 / 7` | `7 / 7` | **`100.0%`** | None |
| **`PATIENT_MONITORS`** | `12` (`12`) | `12 / 12` | `11 / 12` | **`91.7%`** | `GEM/2026/B/7872464` (AIIMS Bilaspur *High End Advanced Multipara Monitor with CCO*) |
| **`C_ARM`** | `4` (`3`) | `3 / 3` | `3 / 3` | **`100.0%`** | `2026_GMCC_148679_1` externally blocked (`hptenders.gov.in`) |
| **`INFUSION_PUMPS`** | `9` (`9`) | `9 / 9` | `9 / 9` | **`100.0%`** | None |

---

## 4. Complete 38-Tender Independent Qualifying Benchmark Ledger

| # | Official Reference | Independent Source & Procurement Format | Ground-Truth Region(s) | Ground-Truth Family(s) | Status (`7 Dec 15:18 IST`) | In PG? | Equip Conf.? | Region Match? | Docs (Off.) | Live `verified_active`? | Benchmark Outcome |
| ---: | --- | --- | --- | --- | --- | :---: | :---: | :---: | :---: | :---: | --- |
| 1 | `GEM/2026/B/8216457` | GeM Cat + Ext (BBMB Nangal, PSU) | PB | `VENTILATORS` | Open (`10 Dec`) | Yes | Yes | Yes | `2` | **Yes** | **PASS** |
| 2 | `GEM/2026/B/8351141` | GeM BOQ / AED (Punjab, 12 AEDs) | PB | `DEFIBRILLATORS` | Open (`19 Dec`) | Yes | Yes | Yes | `1` | **Yes** | **PASS** |
| 3 | `GEM/2026/B/8129042` | GeM Agency Multi-Hospital (AFMS, 46 Vents) | PB, J&K | `VENTILATORS` | Open (`16 Dec`) | Yes | Yes | Yes | `2` | **Yes** | **PASS** |
| 4 | `GEM/2026/B/8280209` | GeM Cat (GMCH-32, 8 Neonatal Vents) | CHD | `VENTILATORS` | Open (`07 Dec 17:00`) | Yes | Yes | Yes | `2` | **Yes** | **PASS** |
| 5 | `GEM/2026/B/8285478` | GeM Cat (GMCH-32, 20 Monitors) | CHD | `PATIENT_MONITORS` | Open (`08 Dec`) | Yes | Yes | Yes | `2` | **Yes** | **PASS** |
| 6 | `GEM/2026/B/8287946` | GeM Cat (GMCH-32, 1 C-Arm) | CHD | `C_ARM` | Open (`09 Dec`) | Yes | Yes | Yes | `2` | **Yes** | **PASS** |
| 7 | `GEM/2026/B/8270154` | GeM BOQ (PGIMER, C-Arm + FPD) | CHD | `C_ARM` | Open (`09 Dec`) | Yes | Yes | Yes | `4` | **Yes** | **PASS** |
| 8 | `GEM/2026/B/8267858` | GeM BOQ (PGIMER, Defib w/ Pacing) | CHD | `DEFIBRILLATORS` | Open (`11 Dec`) | Yes | Yes | Yes | `4` | **Yes** | **PASS** |
| 9 | `GEM/2026/B/8258438` | GeM Cat (GMCH-32, 20 Monitors) | CHD | `PATIENT_MONITORS` | Closed `12:00 IST` today | Yes | Yes | Yes | `2` | No (expired) | **PASS** |
| 10 | `GEM/2026/B/8315522` | HLL + GeM BOQ Multi-Hospital (4-MCH HP, 164 dev.) | HP | `DEFIB`, `INFUS`, `MON` | Open (`09 Dec`) | Yes | Yes | Yes | `4` | **Yes** | **PASS** |
| **11** | **`GEM/2026/B/8351612`** | **HLL + GeM BOQ Multi-Hospital (5-CCB HP, 65 dev.)** | **HP** | **`VENT`, `INFUS`** | **Open (`18 Dec 13:00`)** | **Yes** | **Yes** | **NO (`[]`)** | **`2` *(no ATC118)*** | **NO** | **REGION & ACTIVE MISS (RC-1)** |
| **12** | **`GEM/2026/B/7986174`** | **HITES + GeM Cat + Ext (PMSSY, 449 Defibs, ₹22.45Cr)** | **HP, HR, J&K, PB** | **`DEFIBRILLATORS`** | **Open (`16 Dec`) + Mat.Corr.** | **Yes** | **Yes** | **NO (`[]`)** | **`2` *(`.doc` unparsed)*** | No *(legal hold)* | **REGION MISS (RC-2)** |
| **13** | **`2026_GMCC_148679_1`** | **HP eTenders DMER (GMC Chamba, C-Arm)** | **HP** | **`C_ARM`** | **Reported `17 Dec` *(blocked)*** | Yes | No | No | `0` | No | **EXTERNAL OUTAGE (`hptenders`)** |
| 14 | `GEM/2026/B/8049724` | AIIMS Bilaspur + GeM (Syringe Pumps) | HP | `INFUSION_PUMPS` | Closed (`24 Oct`) | Yes | Yes | Yes | `3` | No | **PASS** |
| **15** | **`GEM/2026/B/7872464`** | **AIIMS Bilaspur + GeM PAC (High End Adv. Monitor)** | **HP** | **`PATIENT_MONITORS`** | **Closed (`01 Sep`)** | **Yes** | **NO (`review`)** | **Yes** | **`4`** | No | **EQUIP CLASS MISS (RC-3)** |
| 16 | `GEM/2026/B/7610134` | AIIMS Bilaspur + GeM + Ext (Monitor w/ CMS) | HP | `PATIENT_MONITORS` | Closed (`Jul/Sep`) | Yes | Yes | Yes | `4` | No | **PASS** |
| 17 | `GEM/2026/B/7060078` | AIIMS Bilaspur + GeM (Transport Ventilator) | HP | `VENTILATORS` | Closed (`Mar 2026`) | Yes | Yes | Yes | `4` | No | **PASS** |
| 18 | `GEM/2026/B/8033864` | GeM Cat + Ext (PGIMS Rohtak, 10 Monitors) | HR | `PATIENT_MONITORS` | Open (`09 Dec`) | Yes | Yes | Yes | `1` | **Yes** | **PASS** |
| 19 | `GEM/2026/B/8051265` | HITES + GeM Cat + Ext (NCI-AIIMS Jhajjar, 40 Pumps) | HR | `INFUSION_PUMPS` | Open (`17 Dec`) | Yes | Yes | Yes | `2` | **Yes** | **PASS** |
| 20 | `GEM/2026/B/8305046` | GeM Defence Bid (Indian Army Hisar, 1 ICU Vent) | HR | `VENTILATORS` | Open (`17 Dec`) | Yes | Yes | Yes | `1` | **Yes** | **PASS** |
| 21 | `GEM/2026/B/8319460` | GeM Cat (DMER / PGIMS Rohtak, 10 Vol. Pumps) | HR | `INFUSION_PUMPS` | Open (`26 Dec`) | Yes | Yes | Yes | `1` | **Yes** | **PASS** |
| **22** | **`GEM/2026/B/7986969`** | **HITES + GeM Cat + Ext (PMSSY, 1753 Pumps, ₹5.96Cr)** | **HR, J&K** | **`INFUSION_PUMPS`** | **Open (`16 Dec`) + Mat.Corr.** | **Yes** | **Yes** | **NO (`[]`)** | **`2` *(`.doc` unparsed)*** | No *(legal hold)* | **REGION MISS (RC-2)** |
| 23 | `GEM/2026/B/8346503` | GeM Cat (Uttarakhand MHFW Dehradun, 26 Monitors) | UK | `PATIENT_MONITORS` | Open (`18 Dec`) | Yes | Yes | Yes | `1` | **Yes** | **PASS** |
| 24 | `GEM/2026/B/7925826` | AIIMS Rishikesh + GeM + Ext (22 High-End Monitors) | UK | `PATIENT_MONITORS` | Open (`22 Dec`) + Mat.Corr. | Yes | Yes | Yes | `3` | No *(legal hold)* | **PASS (`human_review`)** |
| 25 | `GEM/2026/B/8005002` | AIIMS Rishikesh + GeM + 2x Ext (Kichha, 109 Pumps) | UK | `INFUSION_PUMPS` | Closed `11:00 IST` today | Yes | Yes | Yes | `5` | No *(clarif.)* | **PASS (`buyer_clarif`)** |
| 26 | `GEM/2026/B/8015198` | AIIMS Rishikesh + GeM (C-Arm Fluoroscope) | UK | `C_ARM` | Closed (`23 Sep`) | Yes | Yes | Yes | `2` | No | **PASS** |
| 27 | `GEM/2026/B/7863818` | AIIMS Rishikesh + GeM + Ext (Adv. Defibrillator) | UK | `DEFIBRILLATORS` | Closed (`23 Sep`) | Yes | Yes | Yes | `3` | No | **PASS** |
| 28 | `GEM/2026/B/7674064` | AIIMS Rishikesh + GeM (Kichha Defibrillator) | UK | `DEFIBRILLATORS` | Closed (`27 Jul`) | Yes | Yes | Yes | `2` | No | **PASS** |
| 29 | `GEM/2026/B/7606056` | AIIMS Rishikesh + GeM (Recovery/Multipara Monitor) | UK | `PATIENT_MONITORS` | Closed (`25 Jul`) | Yes | Yes | Yes | `2` | No | **PASS** |
| 30 | `GEM/2026/B/8064986` | AIIMS Jammu + GeM + Ext (30 Defibrillators) | J&K | `DEFIBRILLATORS` | Open (`09 Dec`) + Mat.Corr. | Yes | Yes | Yes | `2` | No *(legal hold)* | **PASS (`human_review`)** |
| 31 | `GEM/2026/B/8249367` | AIIMS Jammu + GeM Custom/BOQ (21 ICU Monitors) | J&K | `PATIENT_MONITORS` | Open (`11 Dec`) | Yes | Yes | Yes | `6` | **Yes** | **PASS** |
| 32 | `GEM/2026/B/8303377` | GeM Cat (CCRAS Jammu, 1 Patient Monitor) | J&K | `PATIENT_MONITORS` | Open (`12 Dec`) | Yes | Yes | Yes | `1` | **Yes** | **PASS** |
| 33 | `GEM/2026/B/8289539` | AIIMS Jammu + GeM Cat (35 Vol. Infusion Pumps) | J&K | `INFUSION_PUMPS` | Open (`14 Dec`) | Yes | Yes | Yes | `4` | **Yes** | **PASS** |
| 34 | `GEM/2026/B/8275287` | AIIMS Jammu + GeM Cat (10 ICU Ventilators) | J&K | `VENTILATORS` | Open (`17 Dec`) | Yes | Yes | Yes | `4` | **Yes** | **PASS** |
| 35 | `GEM/2026/B/8351998` | GeM Cat (SKIMS Bemina Srinagar, 112 Monitors) | J&K | `PATIENT_MONITORS` | Open (`04 Jan 2027`) | Yes | Yes | Yes | `1` | **Yes** | **PASS** |
| 36 | `GEM/2026/B/7610104` | GeM + SKIMS Imports Cancellation (ICU Ventilators) | J&K | `VENTILATORS` | Cancelled | Yes | Yes | Yes | `1` | No (cancelled) | **PASS (`cancelled`)** |
| 37 | `JKMSCL/Criticalcare/2025-26/New/06` | JKMSCL State Agency (JTFRP, 100 Ventilators) | J&K | `VENTILATORS` | Closed (`27 May`) | Yes | Yes | Yes | `1` | No | **PASS** |
| 38 | `JKMSCL/Criticalcare/2025-26/New/03` | JKMSCL State Agency (JTFRP, 300 HL-7 Pumps) | J&K | `INFUSION_PUMPS` | Closed (`27 May`) | Yes | Yes | Yes | `1` | No | **PASS** |

### 4.1 Live False-Positive Control Audit (`0 / 15` Control FPs · `0 / 19` Active FPs = `0.0%`)
Independently sampled live non-qualifying or outside-target tenders verified **absent** from `verified_active`:
- **Outside-Target Multi-Site Controls (`5`):** HLL `GEM/2026/B/8315688` (verified Assam via `ATC114`), HITES CCHB `GEM/2026/B/8304209` / `8302151` / `8302296` / `8302514` (verified AIIMS Guwahati, Assam via primary PDF + `.docx` ATC), HITES `GEM/2026/B/8098239` (AIIMS CAPFIMS New Delhi `110068`), AFMS `GEM/2026/B/7776201` & `7834862` (South West Delhi only), TMC `GEM/2026/B/7722618` / `8025940` / `R/782466` (ACTREC Navi Mumbai), Indian Railways `8295859` / `8296333` / `8335919` / `8318177` (NEFR / ECR / Central Railway).
- **Non-Qualifying Equipment / Service / Consumable Controls in Target Regions (`10`):** HLL `GEM/2026/B/8300546` (SDH Bhaderwah J&K — Biochemistry/Haematology/ECG), HLL `GEM/2026/B/8290766` (HP MCH OT — Colposcope/Laparoscope/CPAP/CTG), HLL `HLL/CMO/HCD/NE-MGPS/HP/26-27` (HP Nephrology + MGPS), Uttarakhand `GEM/2026/B/8289330` (Pithoragarh — Disposable Syringes/Gloves/Bandages), Uttarakhand `GEM/2026/B/8307273` (Rudraprayag — BP Apparatus/Gloves), Uttarakhand `GEM/2026/B/8064433` (Anaesthesia Workstation), Uttarakhand `GEM/2026/B/8327064` (Monthly Ambulance Service), PGIMER `GEM/2026/B/8343494` (Advanced Trauma Simulator), Haryana `GEM/2026/B/8360126` (Computer Monitor), AIIMS Jammu `9180770` / `GEM/2026/B/7406673` (CRRT mislink preserved in `human_review`).

---

## 5. Missed-Tender & Structural Root-Cause Analysis (Section 15 — Actionable Handoff to `@coordinator`)

Every missed/degraded case uncovered by the independent benchmark has an exact, reproducible code-level root cause (except `2026_GMCC_148679_1`, which is genuinely externally blocked by NIC):

### RC-1 (CRITICAL — Immediate `+1` HP `verified_active`, `+65` Devices): Hardcoded Single-Tender HLL HP Delivery Override
- **Affected Tender:** **`GEM/2026/B/8351612`** (`HLL/PSD/2026-27/TENDER/118`, tender UUID `3a5aa78f-43f3-4ab6-b00d-e3fb3df34af6`, closes **`18 Dec 2026 13:00 IST`**) — **55 ICU Ventilators + 5 Portable Ventilators + 5 Infusion Pumps** across **5 Himachal Pradesh hospitals** (`Dr. RKGMC Tanda`, `SLBSGMC Mandi`, `RH Una`, `CH Ghawandal`, `AIMSS Chamiyana`; verified in `ATC118` Section P, Page 64 / PDF Page 66).
- **Exact Files & Lines:**
  - `backend/critical_app/hll_hp_delivery.py:9-87` — hardcodes `HLL_HP_REFERENCE = "GEM/2026/B/8315522"` (`ATC97` URL + SHA-256).
  - `backend/critical_app/auto_verify_evidence.py:427-441` — only triggers HLL ATC specification resolution when `reference == expected == HLL_HP_REFERENCE`.
  - `backend/critical_app/attachments.py:490-491, 1066, 1195` — only recovers `HLL_HP_ATC_URL` (`ATC97`).
  - `backend/critical_app/delivery_geography.py:88-133` — omits `CH Ghawandal` (Bilaspur, HP) and the `Chamiyana` spelling variant (`AIMSS Chamiyana`).
- **Reproduction:** Query `verification_jobs` for `3a5aa78f-43f3-4ab6-b00d-e3fb3df34af6`: Job `#1739` finished `partial` (`Target delivery location is unverified`) with `delivery_outside='Kerala'` (`695012, HLL LIFECARE LTD, POOJAPURA, THIRUVANANTHAPURAM`) without fetching `https://fulfilment.gem.gov.in/contract/slafds?fileDownloadPath=SLA_UPLOAD_PATH/2026/Dec/GEM_2026_B_8351612/CLM0010/ATC118_e29a4791-63a7-4468-9df01796368547289_sourcing3.pdf` linked on Page 10 of `10255703.pdf`.
- **Targeted Fix:** Generalize HLL BOQ ATC retrieval & Section P consignee-table extraction whenever an HLL GeM PDF carries the `695012` Thiruvananthapuram HQ placeholder + `"Advisory-Please refer attached BOQ document for detailed consignee list"` + a linked `fulfilment.gem.gov.in/contract/slafds` PDF, and add `AIMSS Chamiyana` and `CH Ghawandal` to `delivery_geography.py`.

### RC-2 (CRITICAL — ₹28.41 Crore Multi-Region HITES Tenders Buried in `outside_target`): Standalone `.doc`/`.docx` `slafds` ATC Files Not Parsed for Consignee Tables
- **Affected Tenders:**
  - **`GEM/2026/B/7986174`** (HITES, **449 Defibrillators**, ₹22.45 Cr, closes `16 Dec 2026 15:00 IST`) — `.doc` ATC already stored on disk (`9b091de1...`, 3.15 MB), Section V Part VI explicitly lists **`AIIMS Bilaspur (HP)`**, **`AIIMS Rewari (Haryana)`**, **`AIIMS Awantipora (J&K)`**, and **`AIIMS Bathinda (Punjab)`**.
  - **`GEM/2026/B/7986969`** (HITES, **1,753 Syringe Infusion Pumps**, ₹5.96 Cr, closes `16 Dec 2026 15:00 IST`) — `.doc` ATC already stored on disk (`577d02e7...`, 3.15 MB), Section V Part VI explicitly lists **`AIIMS Rewari (Haryana)`** and **`AIIMS Awantipora (J&K)`**.
- **Exact Files & Lines:**
  - `backend/critical_app/document_extract.py:30` — `DOCUMENT_TYPES = {"pdf", "html", "htm", "csv", "xlsx", "xls", "zip"}` omits standalone `"doc"` and `"docx"` (even though line 40 `ZIP_SUPPORTED_INNER_TYPES` and line 49 `TEXTUTIL_PATH` already implement safe OLE2 macro checks + `textutil`/XML extraction for inner archive members!).
  - `backend/critical_app/attachments.py` / `auto_verify_evidence.py` — saves `fulfilment.gem.gov.in/contract/slafds` files as filename `"slafds"` without extension and does not extract Section V Part VI consignee hospital tables when primary GeM consignee is HITES Noida HQ (`201307`).
  - `backend/critical_app/delivery_geography.py:88-133` — lacks `AIIMS Awantipora` (Pulwama, J&K) and `AIIMS Rewari` (Rewari, Haryana) in `CAMPUS_REFERENCES`.
- **Reproduction:** Both tenders are in `tenders` with `review_state='confirmed'`, `regions=[]`, `consignee='201307,B 14A, Sector 62, Noida'`, and `slafds` `.doc` originals on disk, yet remain hidden in `outside_target` instead of surfacing in **`human_review`** (both also carry `extension_with_material_review` corrigenda).
- **Targeted Fix:** Enable magic-byte-verified standalone `"doc"` and `"docx"` parsing in `document_extract.py:30`, parse HITES Section V Part VI consignee lists when primary consignee is HITES HQ `201307`, and add `AIIMS Awantipora` & `AIIMS Rewari` to `delivery_geography.py`.

### RC-3 (MEDIUM — Equipment Classification Recall `97.3% → 100.0%`): Missing Modifier in `PATIENT_MONITORS` Regex
- **Affected Tender:** **`GEM/2026/B/7872464`** (AIIMS Bilaspur, Himachal Pradesh — *High End Advanced Multipara Monitor with continuous cardiac output Monitoring (PAC Only)*, `4` official docs retrieved, `regions=['himachal-pradesh']`, Job `#1395` failed with `ITEM_UNCONFIRMED`).
- **Exact File & Lines:** `backend/critical_app/document_extract.py:85-100` (`CATEGORIES["PATIENT_MONITORS"]` does not match `"advanced"` between `"high end"` and `"multipara"` or `"continuous cardiac output monitoring"` in the `with ...` specification tail).
- **Targeted Fix:** Permit optional `advanced ` before `multipara` and `continuous cardiac output monitoring` in the `with ...` clause of `CATEGORIES["PATIENT_MONITORS"]` while retaining strict exclusion of standalone CCO sensors.

### RC-4 (HIGH — Structural Prevention of Future Misses Across HITES, GeM State Health Depts, & HLL):
1. **`backend/critical_app/adapters/regional_institutions.py:91`:** Remove `awantipora` from `HITES_OUTSIDE_SITE` (AIIMS Awantipora is in Pulwama, **Jammu & Kashmir** — bug dropped HITES `GEM/2026/B/7827192` and would drop future AIIMS Awantipora critical-care bids!) and add `awantipora` to `hll.py:32-40` (`REGION`) and `regional_institutions.py:43-52` (`HITES_ARCHIVE_SEARCHES`).
2. **`backend/critical_app/adapters/gem.py:144-152, 487-489`:** Add optional `department: str = ""` to `RegionalQuery` & `advanced_payload()` so GeM `buyer-state` queries can target `organization='N/A'` state Health & Medical Education departments (`Health and Family Welfare Department Himachal Pradesh`, `Medical Education Department Uttarakhand`, `Medical Health and Family Welfare Department Uttarakhand`, `Health Department Haryana`, `Health and Family Welfare Department Jammu and Kashmir`, `Health and Family Welfare Department Punjab`).
3. **`backend/critical_app/adapters/hll.py:31`:** Tolerate HLL reference typos that omit `/B/` (e.g., `GEM/2026/8300546` observed on HLL Page 2 Row 23) as an unverified fallback reference rather than failing GeM ID extraction.
4. **GeM Keyword Pagination Noise (`gem.py:50`):** Full-text search `"C Arm"` returns `14,255` noisy results (matching `"arm"`/`"c"` tokens beyond the 8-page cap), whereas `"C Arm Fluoroscope"` / `"fluoroscope"` returns `13` exact hits (`gem.py`'s category queries `c-arm-v2`/`mobile-c-arm` currently mask this gap, so no C-Arm tender was missed today, but adding `"fluoroscope"` or `"C Arm Fluoroscope"` strengthens custom/BOQ C-Arm recall).
