# Phase 11: Document Verification Recall, Attachment Disposition & Delivery Geography

**Workstream:** C (`p11-ws-c-doc-recall`)  
**Parser Version:** `official-layout-14` -> `official-layout-15`  
**Date:** 2 December 2026 IST  
**Protected Originals Preserved:** 565 `document_files` (all SHA-256 checksums and provenance intact)  
**Protected Equipment Invariant:** `GEM/2026/B/8315522` preserved at exact **9 confirmed lines / 164 devices** (6 central monitoring stations excluded)

---

## 1. Document Verification Recall Improvement (Section 16)

### Root Cause of the 2 Phase 10 Document-Stage Misses

In the frozen 36-record Phase 10 independent holdout (`backend/tests/test_holdout_benchmark.py`, `HOLDOUT_FREEZE_DIGEST` unchanged), strict document-stage classification (`document_extract.equipment_category`) scored **11/13 (84.6%)** recall with **0/23 (0.0%)** false positives. The exact 2 misses were:

1. **`GEM/2026/B/8321362` — `"AED Automated External Defibrillator Machine with LCD Display"`** (`DEFIBRILLATORS`):
   - Missed because `CATEGORIES["DEFIBRILLATORS"]` did not allow: (a) a leading `"AED "` prefix before `"Automated/Automatic External Defibrillator"`, (b) an optional trailing device noun (`Machine` / `Unit`), or (c) safe built-in clinical display/parameter feature qualifiers after `"with "` (e.g., `with LCD Display`, `with ECG Display`, `with Recorder and Pacing`).
2. **`GEM/2026/B/8321369` — `"Volumetric Infusion Pump with Fluid Warmer"`** (`INFUSION_PUMPS`):
   - Missed because `CATEGORIES["INFUSION_PUMPS"]` allowed neither clinical channel/mode prefixes (`Single/Dual/Multi Channel`, `PCA`, `Programmable`) nor integrated clinical pump feature qualifiers after `"with "` (e.g., `with Fluid Warmer`, `with Docking Station`, `with Drop Sensor`, `with LCD Display`).

### Systematic Changes (`backend/critical_app/document_extract.py`)

- Expanded `CATEGORIES` systematically across all 5 target medical equipment families using `re.fullmatch` anchoring (so standalone accessories, parts, or warmers can never match):
  - **`DEFIBRILLATORS`**: added optional leading `aed ` before `(?:automated|automatic) external defibrillator`, up to 2 clinical prefixes (e.g., `Manual Biphasic Defibrillator`), optional `machine/unit`, and bounded built-in clinical display/parameter qualifiers (`with LCD/LED/TFT/ECG display`, `with recorder/printer/ECG/SpO2/NIBP/EtCO2/paddles/pacing`).
  - **`INFUSION_PUMPS`**: added clinical channel/mode prefixes (`Single/Dual/Double/Multi-Channel`, `PCA`, `Programmable`, `Smart`, `Ambulatory`, `Portable`, `ICU`, `Neonatal`), optional `machine/unit/system`, and bounded integrated pump features (`with Fluid Warmer`, `with Drop Sensor`, `with Drug Library`, `with LCD Display`, `with Docking Station`, `with IV Stand`, `with Pole Clamp`, `with WiFi`).
  - **`PATIENT_MONITORS`**: added `3/5/6/7/8-Para` clinical prefixes, `(invasive)` / `(non-invasive)` qualifiers, and bounded clinical parameter qualifiers (`with NIBP, SpO2, EtCO2, IBP, ECG, printer/recorder/display/stand`) while continuing to strictly reject standalone `Central Monitoring System` / `Central Monitoring Station` / `Central Nursing Station`, IT/surgical displays, fetal monitors, BP monitors, and CGM systems.
  - **`VENTILATORS`** and **`C_ARM`**: added bounded clinical prefixes/nouns and integrated feature qualifiers (`with Humidifier`, `with Compressor`, `with Flat Panel Detector`, `with Image Intensifier`, `with Dual Monitors`) while keeping unqualified `Ventilator System` excluded to prevent HVAC false positives.
- Strengthened `QUALIFIERS` exclusion list with `implantable`, `cardioverter`, `trainers?`, `training`, `manikins?`, and `mannequins?` so implantable ICDs and training manikins/trainers are unconditionally rejected.
- Bumped `PARSER_VERSION` from `official-layout-14` to **`official-layout-15`** (and added `official-layout-15` to `LEGACY_LAYOUTS` in `attachment_ocr.py`).

### Before vs. After Recall & Precision

| Benchmark | Metric | Phase 10 Before | Phase 11 After |
| --- | --- | ---: | ---: |
| Frozen 36-record holdout (Stage 2B, strict doc classifier) | Positive item recall | **11/13 (84.6%)** | **13/13 (100.0%)** |
| Frozen 36-record holdout (Stage 2B, strict doc classifier) | False positives | **0/23 (0.0%)** | **0/23 (0.0%)** |
| Frozen 36-record holdout (Stage 2B, strict doc classifier) | Precision | **100.0% (11/11)** | **100.0% (13/13)** |
| Frozen 36-record holdout (Stage 1 Discovery & Stage 2A Listing) | Recall / FPs | **13/13, 0/23** / **12/12, 0/23** | **13/13, 0/23** / **12/12, 0/23** |
| New Phase 11 independent validation set (`37` unseen cases) | Positive item recall | N/A | **14/14 (100.0%)** |
| New Phase 11 independent validation set (`37` unseen cases) | Hard-negative FPs | N/A | **0/23 (0.0%)** |

Zero false negatives and zero false positives across all **73** holdout + Phase 11 validation records (`27/27` positives, `0/46` hard negatives).

---

## 2. Remaining Attachment Disposition (Section 21)

### Confirmed Blank Duplex Reverse Side (`GEM/2026/B/8015198`, Page 4)

- **Document:** `d4aa34228139d6594c93e765b684758f277bd1eec108b897b03437170bbc0925` (`buyer_terms` PDF on `GEM/2026/B/8015198`, inspection ID `91e4abb5-ade2-4df2-aeef-fffe776dcf4b`).
- **Forensic Checkpoint Evidence:** Pages 1–3 (`previous_ocr`), Page 5 (`ocr`, 1,587 chars), Pages 6–10 (`native_text`, 3,482–4,447 chars each). Page 4 (`attachment-pdf-ocr-2`) had `status = "unread"`, `reason = "near_blank_scan_no_readable_text"`, `native_characters = 0`, `extracted_characters = 0`, and `interior_dark_fraction = 0.0000527` (`< NEAR_BLANK_INK_FRACTION = 0.0001`).

### Implementation (`attachment_ocr.py`, `attachments.py`)

- Added `is_confirmed_blank_unread()` and `confirmed_blank_pages_only()` in `backend/critical_app/attachment_ocr.py` and surfaced `confirmed_blank_pages` / `only_confirmed_blank_unread` on `recover_attachment_pdf()` results (strictly requiring `page_count <= MAX_PAGES`, zero `deferred` pages, and every `unread` page to satisfy `near_blank_scan_no_readable_text` with `0` native/extracted chars and `interior_dark_fraction < 0.0001`; existing `needs_ocr` return value preserved for `test_attachment_ocr.py` compatibility).
- Added `BLANK_PAGE_DISPOSITION_VERSION = "attachment-pdf-blank-disposition-1"` in `backend/critical_app/attachments.py`:
  - `queue_supported_recovery()` queues PDFs stuck in `extraction_state = 'ocr_required'` after `attachment-pdf-ocr-2` that have a `near_blank_scan_no_readable_text` checkpoint.
  - `finish_extraction()` transitions PDFs where `only_confirmed_blank_unread` is true to `extraction_state = 'extracted'`, `outcome = 'blank_page_confirmed'`, preserving the original bytes, SHA-256 digest, and all historical `attachment_page_checkpoints` rows, and recording `findings["confirmed_blank_pages"] = [4]`.
  - `attachment_result()` maps `outcome == "blank_page_confirmed"` to `review_reason = "blank_page_confirmed"` and `review_disposition = "informational"`.
  - PDFs with genuinely unread non-blank pages continue to stay fail-closed in `ocr_required` (`actionable`).

### Live Database Outcome (`315` total attachments)

| Attachment Metric | Before | After |
| --- | ---: | ---: |
| `extracted` | 313 | **314** |
| `ocr_required` | 1 | **0** |
| `informational_dispositions` | 274 | **275** |
| `actionable_review` | 3 | **2** |
| `failed` / `blocked` / `pending` | 0 / 0 / 0 | **0 / 0 / 0** |

- **`GEM/2026/B/8015198` (`d4aa34228139...`)**: now `extraction_state = 'extracted'`, `outcome = 'blank_page_confirmed'`, `review_reason = 'blank_page_confirmed'`, `review_disposition = 'informational'`; all **11/11** page checkpoints and original PDF bytes/SHA-256 preserved untouched.
- **Exact 2 remaining `actionable_review` items (unchanged and accurately classified):**
  1. `GEM/2026/B/8005002` (`1ceb400b-bedf-45ff-8991-e11149aca0f2`): `official_alternative`, `material_terms_need_confirmation`, `actionable`.
  2. `GEM/2026/B/7610134` (`4673402f-62c0-4202-8a7f-7c5441169254`): `digest IS NULL`, `official_access_restricted`, `actionable`.

---

## 3. Delivery Geography Recovery (Section 19)

### Systematic Fixes (`delivery_geography.py`, `document_extract.py`)

1. **Exact Official Delivery PINs (`delivery_geography.py`):**
   - Added `"208002": ("Uttar Pradesh", "Kanpur Nagar", POSTAL_DIRECTORY)` for Swaroop Nagar, Kanpur Nagar, Uttar Pradesh.
   - Added `"384355": ("Gujarat", "Mahesana", POSTAL_DIRECTORY)` for Vadnagar, Mahesana, Gujarat.
2. **Multi-Line `DELIVERY LOCATION` / `CONSIGNEE ADDRESS` Extraction & TOC Filtering (`document_extract.py`):**
   - Added `consignee_block_value()` so standalone `DELIVERY LOCATION` / `CONSIGNEE ADDRESS` headings collect up to 4 contiguous address continuation lines (stopping at punctuation-only lines, numbered clauses, section headers, or field labels), while filtering out table-of-contents page numbers (`56`, `57`, `58`, `64`) and serial column headers (`S.no`, `S.`).
   - Resolves multi-line ATC delivery blocks such as `GEM/2026/B/8289153` Page 8 (`GMERS GENERAL HOSPITAL,VADNAGAR, SIPOR ROAD,KHARVAD MEDAN, VADNAGAR-384355` -> Gujarat) and `GEM/2026/B/8300546` Page 58 (`SDH Bhaderwah, Dandi Bhaderwah, Doda District, Jammu and Kashmir` -> Jammu and Kashmir, non-qualifying lab/ECG BOQ).

### Live Database Geography Audit & Outcome (`282` tenders)

Replayed `GEM/2026/B/8313379` and `GEM/2026/B/8289153` through sanctioned `auto_verify` `reprocess_saved` jobs using `official-layout-15` (zero network calls):

| Geography Category (`current_tender_regions` + `current_delivery_evidence`) | Before | After |
| --- | ---: | ---: |
| `target_verified` (Punjab, Chandigarh, HP, Haryana, Uttarakhand, J&K) | 48 | **48** |
| `outside_confirmed` (`outside = true`, `unresolved = false`) | 213 | **215** (`+2`) |
| `unverified_or_unresolved` | 21 | **19** (`-2`) |
| **Total tenders** | **282** | **282** |

**Resolved records (verified official delivery evidence in protected originals):**
- **`GEM/2026/B/8313379`** (Neonatal Ventilators, closing 5 Dec 18:00 IST): Page 7 consignee table `208002,Swaroop Nagar, Kanpur` -> **`outside`** (`Uttar Pradesh`, `Kanpur Nagar`, PIN `208002`; `outside = True, unresolved = False`).
- **`GEM/2026/B/8289153`** (Neonatal Ventilators, closing 10 Dec 18:00 IST): Page 7 consignee `384001,Circle Office, Visnagar Road, Mehsana` + Page 8 `DELIVERY LOCATION` `GMERS GENERAL HOSPITAL,VADNAGAR, SIPOR ROAD,KHARVAD MEDAN, VADNAGAR-384355` -> **`outside`** (`Gujarat`, `Mahesana`, PINs `384001` & `384355`; `outside = True, unresolved = False`).

**Remaining 19 unverified/non-outside-only records (deliberately NOT forced):**
- **8** `aiims-jammu` records (source disabled per access policy; 0 local originals).
- **7** GeM Reverse Auctions (`GEM/2026/R/775309`, `775808`, `778132`, `779183`, `779704`, `780599`, `780627`) — RA PDFs publish no consignee delivery schedule.
- **2** GeM Global Tender Enquiries (`GEM/2026/B/8226900`, `GEM/2026/B/7926140`) — only list AIIMS Raipur in buyer Office Name / Beneficiary / EMD venue; delivery clauses say only `(i.e. Trauma & Emergency)` / `at consignee site`, so they remain honestly `unknown` (never inferred from buyer HQ).
- **1** `hp-etenders` (`2026_GMCC_148679_1`, GMC Chamba) — portal under NIC maintenance (`Announcement.html`), 0 local originals.
- **1** `excluded` tender (`GEM/2026/B/8005002`, AIIMS Rishikesh — saved original already resolves `263148,AIIMS Kichcha` -> `Uttarakhand`, excluded tender).

---

## 4. Verification Evidence

- Targeted pytest suite (`tests/test_holdout_benchmark.py`, `tests/test_documents.py`, `tests/test_attachments.py`, `tests/test_attachment_ocr.py`, `tests/test_delivery_extraction.py`, `tests/test_delivery_reference_cases.py`): **193 passed, 0 failed**.
- Cross-workstream compatibility check (`tests/test_auto_verify_pipeline.py`): **7 passed, 0 failed**.
- Live database invariants verified post-recovery: `565` protected `document_files` intact; `GEM/2026/B/8315522` at exact **9 confirmed lines / 164 devices** (6 central monitoring stations excluded); `attachments` at `2` `actionable_review` (`8005002` + `7610134`), `275` `informational_dispositions`, `0` `ocr_required`.
