# Phase 12: HITES Archive Group 1061 & NCI-AIIMS Jhajjar Lots, HMSCL Rate-Contract Catalogue, AIIMS Jammu Handwritten Quotations, and Mandatory Regression Evidence Cases

**Worker:** `w2-hites-hmscl-cases` (Gemini 4 Neon XHigh)  
**Sections Covered:** Sections 12, 13, 19 (handwritten quotations), 27 (HITES Archive Group 1061 & NCI-AIIMS Jhajjar lots), 28 (HMSCL Rate-Contract Catalogue), 29 (Mandatory Historical Evidence Cases), and 47 (Mandatory Regression Fixtures)  
**Evaluation Date:** `2026-12-06 ~11:35–12:15 IST`  
**Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Policy Compliance:** Strictly additive; `robots.txt` verified before every external request; zero CAPTCHA/auth bypasses; zero macro execution (in-memory read-only PDF/ZIP inspection); zero fabricated handwriting; zero external buyer communications; zero git pushes; zero modifications to existing adapters, verification gates, or protected PostgreSQL records.

---

## 1. HITES Archive Group `1061` & NCI-AIIMS Jhajjar Lots (Sections 13 & 27)

Politely inspected `https://hllhites.com/robots.txt` (`OK`), `https://api.hllhites.com/robots.txt` (`OK`), and HITES public JSON endpoints (`api.hllhites.com/hites/service/website/tender` with `isArchive=0` / `isArchive=1` and `tenderFile`) on **6 December 2026 IST**.

### 1.1 Archive Group `1061` — Parent Record & All 14 Live `tenderFile` Attachments

- **Parent Archive Record (`id="1061"`, `isArchive=1`)**:
  - **Title:** *Procurement of Various Medical Equipment for Department of Onco-Anaesthesia, Pain and Palliative Medicine and on behalf of NCI-AIIMS, Jhajjar-Campus*
  - **`tenderNo`:** `"Bid Document"` *(non-identifying placeholder; real IDs are 16 distinct GeM bids inside)*
  - **Wrapper Dates:** `tenderDate = 2023-01-24 IST`, `closingDate = 2023-08-31 IST` *(archive wrapper date — does NOT match any individual lot's actual final closing date!)*, `corrigendumFileUrl = "Amendment 9_GeM Tender_NCI-AIIMS_2023-07-19-17-13.pdf"` (`2023-07-19 IST`).
  - **Cross-posted sibling anomaly:** HITES also cross-posted two byte-identical (`226,802 B`) copies of Group `1061`'s `31.03.2023` GeM amendment (`file_id=4777`) onto sibling archive **`1060`** (`HITES/PCD/NCI-AIIMS/51/22-23`, 18 files, floated same day `24.01.2023` for Integrated & PeriOperative Anesthesia Charting System) as `file_id=4739` and `file_id=4771`.

#### Individual Outcome for Every File in HITES Archive Group `1061` (`14` Live Files — Zero Canonical Tenders Created from Attachments)

| # | HITES `file_id` | Live Label | URL (`api.hllhites.com/...`) | Size / Format | Classification Outcome | Exact Scope & Deadline-Isolation Rule |
| ---: | ---: | --- | --- | --- | --- | --- |
| 1 | `4468` | `Tender List` | `data/HITES/tenders/_1456904961.pdf` | `128,736 B` (1 p. PDF) | **Administrative master lot index** *(historical)* | Enumerates all **16** independent GeM bids (`GEM/2023/B/3020052`–`3032773`), floated `23–24.01.2023`, pre-bid `30.01.2023`. Never creates a separate tender. |
| 2 | `4469` | `Bid Document` | `data/HITES/tenders/_36078429.zip` | `1,474,645 B` (**16 PDFs** in ZIP) | **Multi-bid original package** *(historical)* | Contains the **16** separate GeM bid PDFs (catalogued individually in Section 1.2 below). Quarantined as ZIP for read-only member inspection; never spawns 14 or 16 tenders from HITES wrapper attachments. |
| 3 | `4552` | `Amendment 1` | `data/HITES/tenders/_1148140025.pdf` | `225,432 B` (2 pp. PDF) | **Multi-lot date-extension amendment** *(historical)* | Dated `20.02.2023`: extends all **16** GeM bids from `15/17/18.02.2023` → `06.03.2023 @ 15:00`. |
| 4 | `4630` | `Amendment 2` | `data/HITES/tenders/_486282440.pdf` | `224,622 B` (2 pp. PDF) | **Multi-lot date-extension amendment** *(historical)* | Dated `13.03.2023`: extends all **16** GeM bids from `06.03.2023` → `27.03.2023 @ 15:00`. |
| 5 | `4777` | `Amendment no 3` | `data/HITES/tenders/_1546251543.pdf` | `226,802 B` (2 pp. PDF) | **Multi-lot date-extension amendment** *(historical)* | Dated `31.03.2023` *(internal heading misprints "Amendment No. 2")*: extends all **16** GeM bids `27.03.2023` → `18.04.2023 @ 15:00`. |
| 6 | `4867` | `Amendment no 4` | `data/HITES/tenders/_1369885203.pdf` | `216,904 B` (2 pp. PDF) | **Selective-subset split-deadline amendment** *(historical)* | Dated `26.04.2023`: covers **only 11 of 16** bids — **5 omitted** (incl. `Transport ventilator` `3020212` kept at `18.04.2023`); **4** extended to `04.05.2023` (incl. `PCA Pump` `3032607`); **7** extended to `10.05.2023` (incl. `Defibrillator` `3027660`, `HF Ventilator` `3031158`). |
| 7 | `4906` | `Amendment ` | `data/HITES/tenders/_2128828933.zip` | `2,806,164 B` (4 PDFs in ZIP) | **Technical specification amendment (Amend. No. 5)** *(historical)* | Dated `01.05.2023`: revises technical specs for **only 4** bids (`3020284` Video Laryngoscope, **`3027660` Defibrillator**, **`3031158` High Frequency Ventilator**, `3032773` Fluid Warming Cabinet). Never applies to the other 12 bids. |
| 8 | `4907` | `Response to pre bid` | `data/HITES/tenders/_805321173.zip` | `599,175 B` (5 PDFs in ZIP) | **Pre-bid clarification attachment** *(historical)* | Pre-bid responses for 5 bids (`3020284`, `3027660`, `3030820`, `3031158`, `3032773`); superseded by `4909`. |
| 9 | `4909` | `Response to pre bid` | `data/HITES/tenders/_354387691.zip` | `686,162 B` (6 PDFs in ZIP) | **Pre-bid clarification attachment** *(historical)* | Expanded pre-bid responses (same 5 PDFs + `GEM_2023_B_THROMBOELASTOGRAM.pdf` for `3031041`). Administrative attachment only. |
| 10 | `4910` | `amendment 6` | `data/HITES/tenders/_259817478.pdf` | `212,057 B` (2 pp. PDF) | **Mixed cancellation + subset extension** *(historical)* | Dated `01.05.2023`: covers **only 7** bids — **cancels `GEM/2023/B/3020052` (Patient warming system)** and extends **6** bids (`3027660`, `3020284`, `3030820`, `3031041`, `3031158`, `3032773`) to `19.05.2023 @ 15:00`. Must never cancel or extend unrelated bids. |
| 11 | `5088` | `Amendment No 7` | `data/HITES/tenders/_6427852.pdf` | `196,526 B` (1 p. PDF) | **Selective-subset extension** *(historical)* | Dated `13.06.2023`: covers **only 3** bids (**`3027660` Defibrillator**, `3020361` ECG, `3030820` ABG) `09.06.2023` → `27.06.2023 @ 15:00`. Does NOT extend `3031158` or `3020212`. |
| 12 | `5190` | `Amendment no 8` | `data/HITES/tenders/_38779883.pdf` | `193,681 B` (1 p. PDF) | **Selective-subset extension** *(historical)* | Dated `04.07.2023`: extends the same **3** bids (`3027660`, `3020361`, `3030820`) `27.06.2023` → `20.07.2023 @ 15:00`. |
| 13 | `5191` | `Amendment no 8` | `data/HITES/tenders/_2131366329.pdf` | `193,681 B` (1 p. PDF) | **Duplicate administrative attachment** *(historical)* | Byte-identical duplicate upload of `file_id=5190` (`193,681 B`, identical text). |
| 14 | `5231` | `Amendment no 9` | `data/HITES/tenders/_2132425427.pdf` | `195,556 B` (1 p. PDF) | **Selective-subset final extension** *(historical)* | Dated `19.07.2023`: extends only the same **3** bids (`3027660`, `3020361`, `3030820`) `20.07.2023` → **`04.08.2023 @ 15:00`**. |

### 1.2 All 16 Individual GeM Bid PDFs Inside `file_id=4469` (`_36078429.zip`)

| Sl. | GeM Bid Number | Inner ZIP Member Filename (`_36078429.zip`) | Qty | Tracked Category | Effective Lot Outcome (Amendments 1–9) |
| ---: | --- | --- | ---: | --- | --- |
| 1 | `GEM/2023/B/3020052` | `GEM_2023_B_3020052_Patient warming system.pdf` (7 pp.) | 39 | Non-qualifying | **Cancelled** (`Amendment 6`, `01.05.2023` — administrative reason) |
| 2 | `GEM/2023/B/3027487` | `GEM_2023_B_3027487_DVT_Pump.pdf` (7 pp.) | 41 | Non-qualifying *(pneumatic compression)* | Historical; last amended `18.04.2023` (`Amend. 3`) |
| 3 | `GEM/2023/B/3027587` | `GEM_2023_B_3027587_Crash_Cart.pdf` (7 pp.) | 28 | Non-qualifying | Historical; last amended `18.04.2023` (`Amend. 3`) |
| **4** | **`GEM/2023/B/3027660`** | **`GEM_2023_B_3027660_Defibrillator.pdf`** (7 pp.) | **30** | **`DEFIBRILLATORS`** | Independent historical GeM tender; Tech Amend. 5 (`01.05.2023`); extended through Amend. 9 to **`04.08.2023 @ 15:00`** |
| **5** | **`GEM/2023/B/3020212`** | **`GEM_2023_B_3020212_Portable Ventilator.pdf`** (9 pp.) | **12** | **`VENTILATORS`** | Independent historical GeM tender; **NOT** in Amend. 4/6/7/8/9 (last amended **`18.04.2023 @ 15:00`**) |
| 6 | `GEM/2023/B/3020284` | `GEM_2023_B_3020284_Video_laryngoscope.pdf` (8 pp.) | 13 | Non-qualifying | Historical; Tech Amend. 5 + Amend. 6 (`19.05.2023`) |
| 7 | `GEM/2023/B/3020361` | `GEM_2023_B_3020361_ECG_Machine.pdf` (10 pp.) | 7 | Non-qualifying | Historical; extended through Amend. 9 (`04.08.2023`) |
| 8 | `GEM/2023/B/3030728` | `GEM_2023_B_3030728_Mobile_patient transport system.pdf` (7 pp.) | 11 | Non-qualifying | Historical; last amended `18.04.2023` (`Amend. 3`) |
| 9 | `GEM/2023/B/3030820` | `GEM_2023_B_3030820_ABG_Machine.pdf` (7 pp.) | 2 | Non-qualifying | Historical; extended through Amend. 9 (`04.08.2023`) |
| 10 | `GEM/2023/B/3030887` | `GEM_2023_B_3030887_Diffcult airway cart.pdf` (7 pp.) | 17 | Non-qualifying | Historical; last amended `18.04.2023` (`Amend. 3`) |
| 11 | `GEM/2023/B/3030951` | `GEM_2023_B_3030951_Radio_frequency_ablation.pdf` (7 pp.) | 1 | Non-qualifying | Historical; Amend. 4 (`04.05.2023`) |
| 12 | `GEM/2023/B/3031041` | `GEM_2023_B_3031041_Thrombolelasto gram (TEG).pdf` (7 pp.) | 2 | Non-qualifying | Historical; Amend. 6 (`19.05.2023`) |
| **13** | **`GEM/2023/B/3031158`** | **`GEM_2023_B_3031158_High_Frequency_Ventilator.pdf`** (7 pp.) | **6** | **`VENTILATORS`** | Independent historical GeM tender; Tech Amend. 5 (`01.05.2023`); last amended **`19.05.2023 @ 15:00`** (`Amend. 6` — **NOT** in Amend. 7/8/9!) |
| 14 | `GEM/2023/B/3032607` | `GEM_2023_B_3032607_PCA_Pump.pdf` (7 pp.) | 10 | Review / PCA Infusion Pump *(spec-verify)* | Independent historical GeM tender; Amend. 4 (`04.05.2023`) |
| 15 | `GEM/2023/B/3032681` | `GEM_2023_B_3032681_Peripheral Nerve stimulator.pdf` (7 pp.) | 9 | Non-qualifying | Historical; Amend. 4 (`04.05.2023`) |
| 16 | `GEM/2023/B/3032773` | `GEM_2023_B_3032773_Fluid warming cabinet.pdf` (7 pp.) | 6 | Non-qualifying | Historical; Tech Amend. 5 + Amend. 6 (`19.05.2023`) |

### 1.3 NCI-AIIMS Jhajjar Multi-Lot Tender (`HITES/PCD/NCI AIIMS/Equip-III/26-27` — 15 Multipara Monitors + 10 ICU Ventilators)

Live HITES archive query (`isArchive=1`, `search="Jhajjar"`) identified **`T_ID_1789714011388GAQ04zmBc7jVBC4`** (`HITES/PCD/NCI AIIMS/Equip-III/26-27`, dated `14.09.2026`, single 100-page PDF `BMTEQUIP3.pdf`, `6,781,354 B`, `data/HITES/2026/September/ContentDocs/TF_ID_17897141807638ojhWNZ56Ykf5bq/BMTEQUIP3.pdf`).

- **Consignee (Section VI Part VI, p. 45):** *The Director, National Cancer Institute – AIIMS (Jhajjar Campus), Badsha Village, Jhajjar, Haryana* (`verified` → `haryana`, district `Jhajjar`; 90-day delivery, 2 yr warranty + 8 yr CAMC).
- **Published Schedule (Section I NIB, p. 3):** Pre-bid `25.09.2026 11:30 AM`; initial online submission closing **`15.10.2026 13:00 IST`**; physical EMD/fee `16.10.2026 14:00`; tender opening `16.10.2026 14:30`. Zero HITES active/archive corrigenda returned on `api.hllhites.com` on 6 Dec 2026 (`cppp` currently `TIMEOUT`).
- **Individual Lot Outcomes (5 Independent CPPP/NIC Lots Inside 1 Bidding Document):**

| Lot | CPPP Tender ID | Short Description (Section I p. 3 & Section VI p. 44) | Qty | Est. Cost (INR) | EMD (INR) | Outcome & Guardrail |
| ---: | --- | --- | ---: | ---: | ---: | --- |
| 1 | `2026_HITE_290734_1` | Endoscopy-UGI, LGI, Broncho videoscope | 01 | ₹1,00,00,000 | ₹2,00,000 | **Non-qualifying lot** *(Section VII p. 46 lists a 20" surgical display monitor — strictly excluded from `PATIENT_MONITORS`)* |
| 2 | `2026_HITE_290734_2` | Dialysis / CRRT Unit | 01 | ₹35,00,000 | ₹70,000 | **Non-qualifying lot** *(nephrology / CRRT)* |
| **3** | **`2026_HITE_290734_3`** | **High end Multipara Monitor with Electronic Data Management System** | **15** | **₹75,00,000** | **₹1,50,000** | **Independent qualifying lot (`PATIENT_MONITORS`, qty 15, Haryana)** — historical (`15.10.2026` passed; separate CPPP lot identity; never shares deadlines/status with Lot 4) |
| **4** | **`2026_HITE_290734_4`** | **ICU Ventilator with Automatic Closed-loop Weaning with PAV** | **10** | **₹3,50,00,000** | **₹7,00,000** | **Independent qualifying lot (`VENTILATORS`, qty 10, Haryana)** — historical (`15.10.2026` passed; separate CPPP lot identity) |
| 5 | `2026_HITE_290734_5` | HFNC | 04 | ₹20,00,000 | ₹40,000 | **Non-qualifying lot** *(high-flow nasal cannula oxygen therapy — not a mechanical ICU ventilator)* |

*(Cross-check note: HITES also archived **`GEM/2026/B/8051265`** [40 Volumetric Infusion Pumps for NCI-AIIMS Badsa, Jhajjar] with wrapper closing `2026-10-08`, whereas live GeM extended `GEM/2026/B/8051265` to **`2026-12-17 15:00 IST`** where it is tracked as `verified_active` in PostgreSQL (`f8b9f02b-dc99-47e4-b5f0-6372426dcdf8`) — further confirming that HITES archive dates must never overwrite live GeM closing dates.)*

---

## 2. HMSCL Approved Rate-Contract Catalogue (Sections 13 & 28)

### 2.1 Live Policy, `robots.txt`, and Structure Verification (`2026-12-06 IST`)

- **`https://hmscl.org.in/robots.txt`:** `HTTP 200` (`24 B`) — `User-agent: * / Allow: /` (**explicitly permitted**).
- **`https://hmscl.org.in/Page.aspx?slug=disclaimer`:** `HTTP 200` — zero copyright/reproduction ban; explicitly advises visitors to consult Haryana eProcurement (`https://etenders.hry.nic.in/`) for active tender notices, documents, and corrigenda.
- **`https://hmscl.org.in/Page.aspx?slug=equipment-instruments`:** `HTTP 200`, zero CAPTCHA, paginated HTML table (`<table class="catalogue-table">` with 7 columns: `Sr No`, `Equipment / Instrument`, `RC Number`, `RC Rate in INR (excl. GST)`, `Vendor`, `Valid From`, `Valid Till`).
- **Live Validation via [`backend/critical_app/adapters/hmscl_catalogue.py`](../backend/critical_app/adapters/hmscl_catalogue.py) (`fetch_hmscl_catalogue()`):**
  - Pages fetched: **`3 / 3`** (`page=1` rows 1–25, `page=2` rows 26–50, `page=3` rows 51–58; total `60,887 B`).
  - Reported & parsed entries: **`58 / 58`** active approved rate contracts.
  - Tracked-equipment matches: **exact `7 / 58`** (zero false positives across all 51 other items including `150 MA X-RAY MACHINE HF`, `ANAESTHSIA WORKSTATION`, `ICU BED`, `BUBBLE CPAP`, `ADVANCE LIFE SUPPORT AMBULANCE`, `ABG BENCHTOP`, `RADIANT WARMER`, `ELECTRO HYDRAULIC OT TABLE`).

### 2.2 All 7 Live Tracked-Equipment Rate-Contract Matches (`procurement_type = "rate_contract"`, `is_open_tender = False`)

| Sr No | Equipment / Instrument | Tracked Family | RC Number | RC Rate INR (excl. GST) | Vendor | Valid From | Valid Till |
| ---: | --- | --- | --- | ---: | --- | --- | --- |
| 2 | `NEONATAL VENTILATOR` | `VENTILATORS` | `3/3-RC-HMSCL-380-H/TEND./2026-27/9905-9906` | `3,464,601` | SRI SRI ENTERPRISES | `2026-07-24` | `2027-05-26` |
| 7 | `BI-PHASIC DEFIBRILLATOR` | `DEFIBRILLATORS` | `3/3-RC-HMSCL-472-H/Tend./2025-26/10699-10700` | `508,000` | Adiaarj Technologies Pvt. Ltd. | `2026-09-22` | `2028-09-21` |
| 8 | `SYRINGE INFUSION PUMP` | `INFUSION_PUMPS` | `3/3-RC-HMSCL-494-H/Tend./2025-26/10686-10687` | `43,000` | Falcon Biotech Pvt. Ltd. | `2026-09-22` | `2028-09-20` |
| 22 | `HIGH FREQUENCY MOBILE C-ARM WITH FLAT PANEL DETECTOR SYSTEM` | `C_ARM` | `3/3-RC-HMSCL-440-H/Tend./2025-26/7240` | `2,300,000` | Prognosys Medical Systems Private Limited | `2026-03-25` | `2028-03-24` |
| 28 | `HIGH FREQUENCY MOBILE C-ARM WITH FLAT PANEL DETECTOR SYSTEM` | `C_ARM` | `3/3-RC-HMSCL-440-H/Tend./2025-26/7236-37` | `2,300,000` | Allengers Medical Systems Limited | `2026-03-25` | `2028-03-24` |
| 43 | `AUTOMATED EXTERNAL DEFIBRILLATOR` | `DEFIBRILLATORS` | `3/3-RC-HMSCL-406-H/Tend./2025-26/4247` | `86,000` | Adiaarj Technologies Pvt. Ltd. | `2025-11-10` | `2027-11-09` |
| 51 | `NEONATAL VENTILATOR` | `VENTILATORS` | `3/3-RC-HMSCL-380-H/Tend./2025-26/1411-1412` | `3,464,601.77` | SRI SRI ENTERPRISES | `2025-05-27` | `2027-05-26` |

### 2.3 Strict Non-Tender Safeguards in `hmscl_catalogue.py`

- `RateContractEntry.__post_init__` raises `ValueError` if `procurement_type != "rate_contract"` or `is_open_tender is True`.
- `RateContractEntry.to_record()` hard-codes `"kind": "rate_contract"`, `"is_open_tender": False`, `"is_purchase_tender": False`, `"deadline": None`, `"deadline_verified": False` so `Valid Till` can **never** be mistaken for a bid submission deadline.
- `hmscl-rate-contracts` is intentionally **NOT** registered in open-tender `ADAPTERS` (`backend/critical_app/adapters/__init__.py`) and performs zero database writes to `tenders` / `active_tenders`.

---

## 3. AIIMS Jammu Handwritten Quotation Fields Audit (Section 19)

Politely inspected `https://www.aiimsjammu.edu.in/all-quotations/` (`robots.txt` explicitly allows `Allow: /` and `Allow: /wp-content/uploads/`): **23** dated quotation rows observed (`22` PDFs + `1` ODT). Sampled **17** PDFs across Call for Quotation (`CFQ`), Call for Objection (`CFO`), and Notice Inviting Quotation (`NIQ`) notices — visually inspecting rendered page images for scanned PDFs and extracting raw text for digital PDFs.

### 3.1 Observed Field-by-Field Handwriting Impact

| Field | Handwritten in Live Samples? | Exact Live Evidence Across 17 Sampled PDFs | Risk / Policy Rule |
| --- | :---: | --- | --- |
| **Reference Number** | **YES (100% of scanned CFQ/CFO/NIQ)** | Blue-ink suffix hand-written after printed prefix on **Page 1 top-left**: e.g. `LP/65` (`row15`), `LP/64` (`row16`), `LP/30(1)` (`row17`), `LP/69` (`row09`), `LP/71` (`row07`), `LP/68` (`row10`), `LP/66` (`row13`), `LP/62` (`row22`), `LP/36(1)` (`row23`), `LP/72/R2` (`row05`), `EE(E)/2026/07` (`row18`), `CFO/25` (`row01`), `CFO/24` (`row03`), and **`CFO/19` with printed `2025` hand-overwritten to `2026`** (`row08`). Digital `row12` leaves suffix **blank**. | **High** — automated OCR/regex must never invent or guess unreadable ink suffixes; hold for human visual confirmation of Page 1 top-left. |
| **Submission / Objection Deadline** | **YES (100% of scanned CFQ/CFO)** | Legal closing day/month (or full date) is **ALWAYS handwritten in blue/black ink**: English CFQs **Page 2 Clause A.6** (`30/06`, `22/06`, `07/08`, `31/08`, `03/07`) or **Page 2 Clause A.3** (`15/04` on `row22`) or **Page 1 Clause A.5** (`19/10` on `row05`); Hindi/bilingual CFQs **Page 1 Clause 3** (`24/04` cramped over printed colon on `row23`) or **Page 2 Clause 6** (`16/06` written superscript above line on `row17`); CFOs **Page 1 body** (`30-11-2026` on `row01`, `30-10-26` on `row03`, **`22.08.2026` with `6` overwritten over `5`** on `row08`). Digital `row11` (`up to     /07 /2026`) and `row12` (`i.e.,         considered.`) leave closing day/date **blank**. | **Critical** — NEVER promote any AIIMS Jammu quotation deadline from OCR or table `Upload Date` (`row08` table says `03.07.2026` while handwritten notice date is `01/08/2026`). Keep `deadline=None`, `deadline_verified=False` until verified visually on exact page. |
| **Issue Date** | **YES (100% of scanned CFQ/CFO)** | Day (or full date) handwritten on **Page 1 top-right** (`16 June 2026`, `08 June 2026`, `2nd June 2026`, `09 अप्रैल 2026`, `01/08/2026`, `09 Nov, 2026`). | Never substitute for closing deadline; verify mismatch against portal upload date. |
| **Equipment Name** | **No** *(typed inside 0-char image scans)* | Printed/typed in Page 1 table (or CFO Subject line): e.g., `Surgical Loupe`, `Volumetric Incentive Spirometer` *(non-qualifying!)*, `Hand held vascular Doppler`, `ABG Analyzer` (Hindi), `AMIKA Enteral Feeding Pump`. Zero critical-care matches in current 23 rows. | Still inside 0-text-char OKEN Scanner PDFs (`14/17` sampled); verify printed table + technical annexure if any future CFQ names critical-care equipment. |
| **Quantity** | **No** *(typed inside 0-char image scans)* | Printed/typed in Page 1 table (`01`, `02`, `500`, `36 Nos`). Clause B.5 reserves right to vary quantity. | Verify visually for any handwritten strike-through or margin correction on future scans. |
| **Delivery / Submission Address** | **No** *(typed inside 0-char image scans)* | Printed in letterhead (`AIIMS, VIJAYPUR, JAMMU-181134` on CFQs/NIQs; `184120` on CFOs) and Clause A.5 (`5th Floor, Procurement Section, Academic Block, AIIMS, Vijaypur, Jammu – 181134`). | Both PINs (`181134`, `184120`) resolve to Samba/Vijaypur, J&K; verify delivery annexure when applicable. |

### 3.2 Exact Page-Specific Human Review Guidance (Zero Fabricated Handwriting)

1. **Scanned CFQs (OKEN Scanner, `0` extractable chars):**
   - Inspect **Page 1 top-left** for handwritten `Ref-No.` suffix and **Page 1 top-right** for handwritten `Dated:` day (check for overwritten years/digits).
   - Inspect **Page 1 table** for printed equipment name, quantity, and any ink corrections.
   - Inspect **Page 2 Clause A.6** (or **Page 2 Clause A.3**, **Page 1 Clause A.5**, or **Page 1 Clause 3 / Page 2 Clause 6** in Hindi/bilingual notices) for the **handwritten `DD/MM` closing date** — pay special attention to superscripts (`16/06`), tight margins (`24/04`), and overwritten digits (`2025 → 2026`).
2. **Scanned CFOs (Proprietary Article Notices):**
   - Treat as `supplemental` (not open competitive tenders). Inspect **Page 1 top-left** (`Ref No.`), **Page 1 top-right** (`Date`), and **Page 1 body** (`on or before ... up to 05:00 PM`) for handwritten/overwritten dates.
3. **Digital-Text Templates with Blank Slots (`row11`, `row12`, `row14`):**
   - When `up to     /07 /2026` or `Ref-No..../LP/   Dated:` is blank in the PDF text, **never infer a deadline** from upload date or filename; hold for manual check of institutional corrigenda.
4. **Hard Rule on Illegible Handwriting:** If any handwritten digit in a reference, date, or quantity is smudged, overwritten ambiguously, or illegible, record the field as `unresolved / illegible handwriting — manual buyer verification required` and **never invent characters**.

---

## 4. Mandatory Historical Evidence Cases & Regression Fixtures (Sections 29 & 47)

Live PostgreSQL (`criticalcare`, read-only audit `2026-12-06 ~11:56 IST`) verified against automated offline & DB regression suite [`backend/tests/test_master_regression_cases.py`](../backend/tests/test_master_regression_cases.py):

| Case | Reference / Scope | Live PostgreSQL (`criticalcare`) State (6 Dec 2026) | Regression Assertion Verified in `test_master_regression_cases.py` |
| --- | --- | --- | --- |
| **HLL Bathinda** | `GEM/2025/B/6731967` | Historical 2025 bid (`0` rows in current 2026 DB — preserved as deterministic fixture) | `151001, AIIMS Bathinda, Bathinda, Punjab` → `verified` `punjab`; 3 `Central Monitoring Workstation` / `Central Monitoring System` strictly excluded from bedside `PATIENT_MONITORS` (both PDF & CSV BOQ). |
| **HLL Himachal** | `GEM/2026/B/8315522` | **Preserved exact:** `c08858cf-...`, `hll`, `confirmed`, `open`, `2026-12-09 17:00 IST`, **`9` confirmed lines / `164` qualifying devices**, `himachal-pradesh`, `0` CMS lines | `hll_hp_purchase()` exact **9 lines / 164 devices** (`10` Defib + `55` Pumps + `99` Monitors across KNH Shimla, CH Sunder Nagar, RH Una, CH Nurpur); **6 CMS excluded**; Thiruvananthapuram `695012` separated as `gem_administrative_consignee`. |
| **AIIMS Jammu** | `GEM/2026/B/8275287` | **Preserved:** `873cac42-...`, `gem`, `confirmed`, `open`, `2026-12-17 18:00 IST`, `10` ICU Ventilators, `181134` J&K (`verified_active`) | Cross-source GeM bid-doc ID (`GeM-Bidding-10167158-3.pdf` → `10167158`) deduplicates onto canonical GeM record in `criticalcare_test` with `0` duplicates; `verified_active`. |
| **SKIMS Cancellation** | `GEM/2026/B/7610104` | **Preserved:** `5b0996c3-...`, `gem`, `confirmed`, **`cancelled`**, `2026-07-14 15:00 IST`, `25` ICU Ventilators, `190011, Skims Soura` J&K | SKIMS cancellation notice parses as `supplemental` referencing `GEM/2026/B/7610104`; `read_overview()` classifies `cancelled` (never `verified_active`). |
| **GMC Chamba** | `2026_GMCC_148679_1` | **Preserved:** `8996cc5b-...`, `hp-etenders`, `review`, `unknown`, `deadline=None`, `0` docs (`hptenders.gov.in` in NIC maintenance) | Buyer name (`GMC Chamba`) alone never verifies delivery (`status="unknown"`); unverified record never promoted to `verified_active`. |
| **AIIMS Kichha** | `GEM/2026/B/8005002` & delivery | **Preserved:** canonical `06b85426-...` (`gem`, `confirmed`, `unknown`, `2026-12-07 11:00 IST`, `109` Syringe Infusion Pumps, `263148, AIIMS Kichcha`, `uttarakhand`, 2 active amendment holds) + mirror `c8dc6aae-...` (`aiims-rishikesh`, `excluded`) | `263148, AIIMS Kichha` → `uttarakhand` / `Udham Singh Nagar` / `AIIMS Satellite Centre Kichha` even with Rishikesh HQ office; Rishikesh adapter tags `listing_satellite="aiims-kichha"`; material amendment hold blocks `verified_active`. |
| **AIIMS Vijaypur** | `GEM/2026/B/8064986` | **Preserved:** `51fe223d-...`, `gem`, `confirmed`, `unknown`, `2026-12-09 18:00 IST`, `30` Defibrillators, `181134` J&K, active GeM corrigendum hold | `Bi-Phasic Defibrillator` & `Defibrillator (Q2)` → `DEFIBRILLATORS`; `181134` → J&K Samba AIIMS Jammu; material amendment hold blocks `verified_active`. |
| **Restricted Corrigendum** | `GEM/2026/B/7610134` | **Preserved:** `28ee586e-...`, `aiims-bilaspur`, `confirmed`, `unknown`, `2026-07-09 16:00 IST`, `7` Multipara Monitors, `174001` HP, restricted `cor_2.pdf` (`digest IS NULL`) hold | `174001` → HP Bilaspur AIIMS Bilaspur; `Multipara Monitor with Central Monitoring System` → `PATIENT_MONITORS`; restricted corrigendum hold (`digest IS NULL`) blocks `verified_active`. |
| **GTE Outside Target** | `GEM/2026/B/7942368` | **Preserved:** `33eb5858-...`, `gem-global`, `review`, `open`, `2026-12-14 15:00 IST`, `Department of Pulmonary Medicine at AIIMS Raipur`, `outside=True` | `Department of Pulmonary Medicine at AIIMS Raipur` → `outside` (`Chhattisgarh`); `read_overview()` strictly classifies `outside_target`. |
| **PGIMS Rohtak Extension** | `GEM/2026/B/8033864` | **Preserved:** `d43ea525-...`, `gem`, `confirmed`, `open`, `2026-12-09 09:00 IST` *(extended from 4 Dec)*, `10` Low-End Multipara Monitors, `124001` Haryana (`verified_active`) | `124001` → Haryana Rohtak; pure extension with `open` + `confirmed` + `0` holds classifies `verified_active`. |
| **PHSC Distinct Procurements** | PHSC ventilator vs monitor | Watchlist `phsc` (`punjab`) + `punjab-eproc` GePNIC 2X org `202` | Distinct ventilator (`VENTILATORS`) vs monitor (`PATIENT_MONITORS`) PHSC procurements stay 2 separate canonical tenders in `criticalcare_test` (never merged). |
| **JKMSCL Separate Lots + Warehouse** | `New/02`, `New/03`, `New/06`, `NIT/689` | **Preserved all 4:** `New/02` (200 monitors), `New/03` (300 pumps), `New/06` (100 ventilators) delivering to Bemina Srinagar `190018`; `NIT/689` rate contract (`qty=None`) | `jkmscl_cover_evidence()` preserves 4 separate canonical IDs, exact quantities (`200`, `300`, `100`, `None`), and Bemina Srinagar `190018` → J&K Srinagar. |
| **Chandigarh vs New Chandigarh** | UT vs Punjab disambiguation | `buyer_watchlist` maps `hbch-punjab` (`HBCHRC New Chandigarh`) → `punjab` | Sector 32 / PGIMER Sector 12 Chandigarh → `chandigarh`; `HBCHRC Medicity, New Chandigarh, SAS Nagar, Punjab` / `New Chandigarh, Mohali, Punjab` / `New Chandigarh, Punjab` → `punjab` *(note: bare unanchored `"New Chandigarh"` without Punjab/SAS Nagar/Mohali currently hits trailing `chandigarh` token in `delivery_geography.py` — documented honestly without modifying out-of-scope file)*. |
| **Srinagar Garhwal vs Kashmir** | UK vs J&K disambiguation | `uttarakhand-etenders` `gmc-srinagar-garhwal` + SKIMS `190011` / JKMSCL `190018` | `Srinagar Garhwal` / `246174` → `uttarakhand` (`Pauri Garhwal`); `190011` / `190018` Srinagar J&K → `jammu-and-kashmir` (`Srinagar`); bare `"Srinagar"` → strictly `unknown`. |
| **HNB Base Hospital** | Uttarakhand Base Hospital | `uttarakhand-etenders` orgs `base-hospital-kotdwar` (4 obs) & `gmc-srinagar-garhwal` (3 obs) | `HNB Base Teaching Hospital, Srinagar Pauri Garhwal, Uttarakhand` & `CMS Govt. Base Hospital Kotdwar, Pauri Garhwal, Uttarakhand` → `uttarakhand` (`Pauri Garhwal`); NIC org pages verified. |

---

## 5. Files Created & Verification Evidence

### Strictly Owned Created Files
1. [`backend/critical_app/adapters/hmscl_catalogue.py`](../backend/critical_app/adapters/hmscl_catalogue.py) — Read-only `robots.txt`-verified HMSCL Approved Equipment Rate-Contract Catalogue parser (`58` entries / `3` pages / `7` tracked matches live-verified; strictly `rate_contract`, `is_open_tender=False`, `deadline=None`).
2. [`backend/tests/test_master_regression_cases.py`](../backend/tests/test_master_regression_cases.py) — Deterministic offline + isolated `criticalcare_test` PostgreSQL regression suite covering Sections 12, 13, 19, 27, 28, 29, and 47.
3. [`docs/phase12-hites-hmscl-cases.md`](phase12-hites-hmscl-cases.md) — This evidence report.

### Verification Commands & Results
1. **Live HMSCL Catalogue Validation (`2026-12-06 IST`):**
   - `fetch_hmscl_catalogue()` → **`3 / 3` pages**, **`58 / 58` entries**, **`7` tracked-equipment matches**, **`60,887` bytes**, `procurement_type='rate_contract'`, `is_open_tender=False`.
2. **Targeted Pytest Suite:**
   ```bash
   env -u LC_ALL -u LANG LC_ALL=C \
     PGHOST=/Users/harshkhurdi/Documents/critical-app/.runtime/pg-socket \
     PGPORT=55432 PGUSER=criticalcare \
     TEST_DATABASE_URL=postgresql+psycopg:///criticalcare_test \
     backend/.venv/bin/python -m pytest -q backend/tests/test_master_regression_cases.py
   ```
   - **Result:** **`11 passed, 0 failed`** (`1.20s`).
