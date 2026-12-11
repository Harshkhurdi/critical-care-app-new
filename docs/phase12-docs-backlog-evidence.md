# Phase 12: Document Intelligence, Safe ZIP/Incremental Extraction, Delivery Geography & 6 Dec Live Backlog Verification

**Worker:** `exp-docs-geo-backlog` (Gemini 4 Neon XHigh)  
**Phases Covered:** Phases 2, 3, 14, 15, 16  
**Parser Version:** `official-layout-15` -> **`official-layout-16`**  
**Verification Date:** `2026-12-06 ~04:06–04:30 IST`  
**Canonical Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Protected Originals Integrity:** **`582 / 582`** `document_files` (`422,996,706` bytes) SHA-256 verified intact (`0` corrupted, `0` deleted)  
**Protected Equipment Invariant:** `GEM/2026/B/8315522` preserved at exact **`9` confirmed lines / `164` qualifying devices** (`6` Central Monitoring Systems excluded)

---

## 1. Document Intelligence Enhancements (Phases 2 & 14)

### 1.1 Safe, Read-Only ZIP Archive Inspection (`backend/critical_app/document_extract.py`)

Added `extract_zip_archive()` (also routed via `extract_document(blob, "zip", ...)`, with `"zip"` added to `DOCUMENT_TYPES`) and passive `extract_docx_passive()`:

- **Zero Disk Extraction / Zero Macro Execution:** Reads archives purely in memory (`ZipFile(io.BytesIO(blob), "r")`), never calls `extractall()`, and never executes macros or scripts.
- **Zip-Bomb Guards:**
  - Member count limit: `ZIP_MAX_MEMBERS = 64`
  - Per-member uncompressed limit: `ZIP_MAX_MEMBER_BYTES = 16 MiB`
  - Total archive uncompressed limit: `ZIP_MAX_UNCOMPRESSED_BYTES = 48 MiB` (enforced BOTH on central-directory headers AND via chunked runtime decompression byte counting so spoofed headers cannot bypass the budget)
  - Compression ratio guard: `ZIP_MAX_COMPRESSION_RATIO = 100` for members `>= 1 MiB`
- **Path-Traversal, Symlink & Duplicate Guards:** Unconditionally rejects `..` components, absolute paths, leading `/`, backslashes (`\`), NUL bytes, Windows drive colons, case-insensitive duplicate member paths, and POSIX symlink entries (`S_IFLNK`).
- **Active Content & Nested Archive Blocking:** Blocks macro-enabled Office formats and scripts (`.docm`, `.xlsm`, `.pptm`, `.dotm`, `.xltm`, `.vba`, `vbaProject.bin`, `.ps1`, `.bat`, `.sh`, `.exe`, `.js`, etc.), rejects macro-bearing `.docx`/`.doc` inner files via `extract_docx_passive()` / `doc_findings()`, skips nested archives (`.zip`, `.tar`, `.gz`, `.7z`, `.rar`) without recursion, skips encrypted members safely with manual-review notes, and ignores harmless macOS `__MACOSX` / `._*` metadata.
- **Supported Inner Types & Archive SHA-256 Provenance:** Extracts inner `pdf`, `csv`, `xlsx`, `xls`, `docx`, `doc`, `html`, and `htm` files while preserving:
  - Outer `archive.archive_sha256` (exact SHA-256 of the untouched ZIP original)
  - Per-member `member_path`, `member_sha256`, `bytes`, `status`, `items_found`, `destinations_found`, and `skipped_members`
  - Cross-member field conflict detection (never silently overwriting conflicting `bid_reference` / deadlines) and fail-closed `archive.complete` / `document_coverage.complete`.

### 1.2 Extraction Limits Audit (`MAX_TEXT`, `MAX_PAGES`), Completeness Diagnostics & Safe Incremental Continuation

- **Live Originals Audit (`582` `document_files`):** Verified `0 / 582` saved originals currently carry truncation/cap notes (`MAX_TEXT = 250,000`, `MAX_PAGES = 120`, max observed saved PDF = `86` pages / `9.52 MiB`).
- **Eliminated Silent HTML Truncation:** Previously `extract_document(..., "html")` sliced `"".join(parser.parts)[:MAX_TEXT]` with `notes = []`. Replaced with `extract_html_document()` emitting explicit `"Text review was capped at ..."` notes, structured `document_coverage`, and resumable `char_offset` continuation checkpoints.
- **Structured `document_coverage` & Resumable PDF Window Continuation:**
  - Added `_pdf_sections_window()` and `extract_pdf_document()` supporting bounded `max_pages` / `max_text` windows, clean page-boundary stops (preserving table geometry on boundary pages), durable checkpoint merging (`_merge_findings_pass()`), and structured `document_coverage` (`total_pages`, `start_page`, `end_page`, `pages_inspected`, `omitted_pages`, `characters_extracted`, `complete`, `resumable`, `made_progress`, `limits`, `limits_reached`, `next_cursor`).
  - Added `document_coverage` to `doc_findings()`, `extract_docx_passive()`, `extract_zip_archive()`, and `attachment_ocr.recover_attachment_pdf()` (also added `"official-layout-16"` to `LEGACY_LAYOUTS`).
  - Wired durable multi-pass PDF continuation (`recover_protected_pdf_window()` using `TEXT_LIMIT_RECOVERY_VERSION` in `attachment_page_checkpoints`) and `document_coverage.complete` fail-closed checks into `backend/critical_app/attachments.py`.

### 1.3 Equipment Synonyms, Syringe vs. Volumetric Distinction & Non-Confirming Package Signals

- **Strict `re.fullmatch` Equipment Synonyms (`document_extract.CATEGORIES`):** Added bounded clinical synonyms including hyphenated `Bi-Phasic Defibrillator` (matching AIIMS Vijaypur `GEM/2026/B/8064986`), `Biphasic Defibrillator cum Monitor`, `Semi-Automated External Defibrillator`, `High Frequency Oscillatory Ventilator (HFOV)`, `Portable Neonatal Ventilator`, `Critical Care Ventilator`, `Multichannel Monitor`, `Vital Signs Monitor`, `Mobile C-Arm Image Intensifier System` (while keeping standalone `C-Arm Image Intensifier` excluded), `Syringe Driver`, `Large Volume Infusion Pump`, and multi-feature pump qualifiers.
- **Syringe vs. Volumetric Pump Distinction (`infusion_pump_subtype`):** Added `infusion_pump_subtype(description)` gated strictly on `equipment_category(description) == "INFUSION_PUMPS"` returning `"syringe"`, `"volumetric"`, `"combined"`, `"generic"`, or `None` (never matching syringes, holders, fluid warmers, or spares). Populated additive `"pump_subtype"` on `INFUSION_PUMPS` items returned by `item_suggestion()`.
- **Non-Confirming Package Detection (`detect_equipment_package`):** Added `detect_equipment_package()` and `findings["package_signals"]` (with `requires_document_verification: True`) for `icu_package`, `nicu_picu_package`, `ot_package`, `emergency_trauma_package`, and `turnkey_critical_care`, strictly excluding DIPHL/lab, furniture, kitchen/civil works, nephrology/MGPS, AMC/CMC, spares, and standalone OT lights/tables/instruments — **never** creating confirmed `items`.
- **Holdout & Unseen Precision Preserved:**
  - Frozen 36-record Phase 10 holdout (`HOLDOUT_FREEZE_DIGEST` unchanged): **`13/13 (100.0%)`** recall, **`0/23 (0.0%)`** FPs.
  - Phase 11 unseen 37-case validation set: **`14/14 (100.0%)`** recall, **`0/23 (0.0%)`** FPs.
  - Phase 12 pump-subtype & package zero-FP regression suite: **`0.0%`** FPs across all 46 hard negatives.

---

## 2. 6 Dec 2026 Live Backlog, Delivery Geography & Urgent Verification (Phases 3, 15, 16)

### 2.1 Before vs. After Live State (`http://127.0.0.1:8775/overview`, `2026-12-06 04:07 → 04:30 IST`)

| Metric | 6 Dec Baseline (`04:07 IST`) | 6 Dec Post-Phase 12 (`04:30 IST`) | Exact Delta / Explanation |
| --- | ---: | ---: | --- |
| Canonical discovered tenders | 298 (+1 excluded = 299) | **298 (+1 excluded = 299)** | `0` deletions; all `582` originals intact |
| **`likely_active`** | **1** | **0** | **`-1`**: `GEM/2026/B/8313497` resolved to `outside_target` (West Bengal, PIN `700104`, job `#1688`) |
| **`unverified` delivery geography** | **23** | **22** | **`-1`**: `GEM/2026/B/8313497` resolved; remaining `22` genuinely lack official delivery geography (never forced) |
| **`outside_target`** | **153** | **154** | **`+1`**: `GEM/2026/B/8313497` (`700104`, ESIC Hospital Joka, South 24 Parganas, West Bengal) |
| **`verified_active`** | **15** | **16** | **`+1` genuine live recovery!** `GEM/2026/B/8033864` (PGIMS Rohtak, **Haryana**, `10` Low-End Multipara Monitors) extended on GeM to **`2026-12-09 09:00 IST`** (job `#1708`, `complete`). **15/16 freshly verified on `2026-12-06`** (`8051265` fresh from `2026-12-03`, `107h` TTL left); `GEM/2026/B/8315522` exact `9` lines / `164` devices |
| **`expired`** | **84** | **82** | **`-2`**: `8033864` promoted back to `verified_active` after pure GeM extension to 9 Dec; `8258438` (`#1709`) encountered transient `NETWORK_ERROR` with linked amendment |
| **`buyer_clarification`** | **1** | **1** | `GEM/2026/B/8005002` (AIIMS Kichha 109 pumps, closes **tomorrow 7 Dec 11:00 IST**, job `#1710` — `0` newer clarifications) |
| **`human_review`** | **12** | **13** | Includes `GEM/2026/B/8064986` (`#1690`, `0` newer clarifications) & `GEM/2026/B/7925826` (`#1713`, `0` newer clarifications); `8244284` (`#1707`) returned `HTTP_ERROR` post-5 Dec closing |
| **`external_blocked`** | **9** | **9** | `8` Wave-1 `user_disabled` `aiims-jammu` + `1` `hp-etenders` (`2026_GMCC_148679_1`, moved from `published_upcoming` after 4 Dec 17:30 IST open while `hptenders.gov.in` remains in NIC maintenance per `#96`) |
| **`awaiting_verification`** | **10** | **10** | `9` historical May–Oct 2026 notices + `1` non-qualifying HLL Nephrology/MGPS PDF (`0` stranded open qualifying bids) |
| Active verification queue (`queued` / `running`) | 0 / 0 | **0 / 0** | All Phase 12 jobs (`#1688`–`#1718`) drained cleanly |

### 2.2 Complete Audit of All 23 `unverified` Delivery Geography Cases (23 -> 22)

1. **Resolved Case (1) — `GEM/2026/B/8313497` (`likely_active` -> `outside_target`):**
   - Saved original `10211627.pdf` (`sha256: 6c6189a379a1139f62465c22d7478a6842a9be0948e8c5ebe9d32541ae5ac17e`, `14` pp.), `2` `Neonatal Ventilators (Q2)`, closes `2026-12-28 11:00 IST`.
   - Page 8 consignee table: `Dr Md Faiyaz Ahmad | 700104,ESIC HOSPITAL JOKA, DIAMOND HARBOUR ROAD | 2 | 30`.
   - Added officially verified PIN **`700104`** (`West Bengal`, `South 24 Parganas`, `ESIC Medical College and Hospital Joka`, `https://mckolkata.esic.gov.in/`) to `delivery_geography.py` (alongside verified target-region hospital PINs `124001`, `143001`, `147001`, `151203`, `160015`, `160030`, `171001`, `175008`, `176001`, `176310`, `180001`, `248001`, `263139`, expanded unambiguous Punjab/Haryana districts, and table-header guard `NON_ADDRESS_HEADING` eliminating bogus `Consignee Address: Qualification Criteria` captures).
   - Reprocessed via sanctioned `reprocess_saved` job **`#1688`** (`2026-12-06 04:22:34 IST`, `official-layout-16`): `delivery_outside = West Bengal`, `delivery_district = South 24 Parganas`, `delivery_pin_code = 700104`, `delivery_institution = ESIC Medical College and Hospital Joka`, `current_delivery_evidence = {outside: true, unresolved: false}`.
2. **Remaining 22 Genuinely Unverified Delivery Geography Cases (Deliberately NOT Forced):**
   - **11 GeM Reverse Auctions (`reverse_auction`):** `GEM/2026/R/775309`, `775808`, `778132`, `779183`, `779704`, `780599`, `780627`, plus 4 newer RAs from 3 Dec (`781124` AIIMS Raipur, `781302` AIIMS Bibinagar, `781762` DMET UP, `781764` IAF masked `***********` — all 4 scheduled RA ends elapsed 4–5 Dec). GeM RA cover PDFs publish buyer HQ only, never a consignee delivery schedule.
   - **8 `aiims-jammu` PDF listings (`external_blocked`):** Wave-1 `user_disabled`, `0` local originals (`4` active bids canonically tracked & verified on public GeM; `4` historical Oct 2025–Apr 2026).
   - **2 GeM Global Tender Enquiries (`human_review`):** `GEM/2026/B/7926140` (expired Oct 2026) and `GEM/2026/B/8226900` (closes 25 Dec 2026) — full-text audit across all 8 pages confirms AIIMS Raipur appears only as buyer office/EMD venue; delivery clauses specify only `(i.e. Trauma & Emergency)` / `at consignee site`. Never inferred from buyer HQ.
   - **1 `hp-etenders` (`external_blocked`):** `2026_GMCC_148679_1` (GMC Chamba C-arm) — `hptenders.gov.in` remains under NIC maintenance (`0` local originals).

### 2.3 Complete Audit of All 10 `awaiting_verification` Records (`0` Stranded Active Bids)

| # | Tender ID | Source | Region | Recorded Deadline (IST) | Why It Remains in `awaiting_verification` |
| ---: | --- | --- | --- | --- | --- |
| 1–3 | `JKMSCL/Criticalcare/2025-26/New/02`, `03`, `06` | `jkmscl` | J&K | `2026-05-27 11:00` *(past)* | Historical May 2026 PDFs; no closed-status API (`jktenders.gov.in` down per `#97`). |
| 4 | `NIT/JKMSCL/M&E/2026/689` | `jkmscl` | J&K | `2026-06-05 16:00` *(past)* | Historical Jun 2026 UT-wide SBD; no closed-status API. |
| 5–7 | `GEM/2026/B/7461682`, `7606056`, `7674064` | `aiims-rishikesh` | Uttarakhand | `Jun–Jul 2026` *(past)* | Historical Jun–Jul 2026 closed bids; GeM ongoing-bid route returns `HTTP_ERROR`. |
| 8–9 | `GEM/2026/B/7872464`, `8049724` | `aiims-bilaspur` | Himachal Pradesh | `Sep–Oct 2026` *(past)* | Historical Sep–Oct 2026 closed bids (`7872464` also PAC-only proprietary item). |
| 10 | `HLL/CMO/HCD/NE-MGPS/HP/26-27, Dt. 27.11.2026` | `hll` | Himachal Pradesh | `unknown` *(PDF defers to CPPP NIT)* | Forensically non-qualifying Nephrology/MGPS BOQ (`0` critical-care devices); CPPP `etenders.gov.in` down (`TIMEOUT` per `#97`). |

*(Note: `2026_GMCC_148679_1` transitioned automatically from `published_upcoming` to `external_blocked` once its `2026-12-04 17:30 IST` submission open timestamp elapsed while `hptenders.gov.in` remained down — explaining why `awaiting_verification` stands cleanly at `10` and `external_blocked` at `9`.)*

### 2.4 Urgent Opportunities Delta Checks & `verified_active` Freshness Refreshes (6 Dec 2026 IST)

| Tender ID & Buyer / Region | Scope & Closing (IST) | Live 6 Dec Job & Timestamp (IST) | Verified Outcome & Delta vs. 2 Dec |
| --- | --- | --- | --- |
| **`2026_GMCC_148679_1`** — GMC Chamba (**HP**) | C-arm *(opens 4 Dec 17:30, closes 17 Dec 12:00)* | Coordinated with `@exp-nic-aiims-jammu` (**#96**, `04:08:22 IST`, **0 duplicate requests**) | `hptenders.gov.in` still `REDIRECT_DISALLOWED` (`HTTP 302 -> Announcement.html`, NIC maintenance). Remains `external_blocked`. |
| **`GEM/2026/B/8005002`** — AIIMS Kichha (**Uttarakhand**) | `109` Syringe Infusion Pumps; closes **tomorrow `2026-12-07 11:00`** | Job **`#1710`** (`04:26:12 IST`, `MATERIAL_AMENDMENT_REVIEW`) | **Exact 0 delta vs. `#1642` (`exact_same=True`)**: exact same 3 GeM corrigendum events (`4 Nov 12:02`, `4 Nov 12:04` material C3, `16 Nov 10:44`), **0 newer official clarifications** on Clauses 5/7/16. Remains `buyer_clarification` (no external email sent). |
| **`GEM/2026/B/8064986`** — AIIMS Vijaypur (**J&K**) | `30` Bi-Phasic Defibrillators; closes **`2026-12-09 18:00`** | Job **`#1690`** (`04:24:52 IST`, `MATERIAL_AMENDMENT_REVIEW`) | **Exact 0 delta vs. `#1643` (`exact_same=True`)**: exact same 2 GeM events (`27 Nov 13:35` ext to `9 Dec 18:00`, `27 Nov 13:50` material C3), **0 newer official clarifications** on the 5 judgment items. Remains `human_review`. |
| **`GEM/2026/B/8315522`** — HLL Lifecare (**HP**) | **`164` devices / `9` lines** (`6` CMS excluded); closes **`2026-12-09 17:00`** | Job **`#1691`** (`04:23:38 IST`, **`complete`**) | **Exact 0 delta vs. `#1644` (`exact_same=True`)**: both `hll_listing` (`0` linked notices) and `gem_status` (`corrigendum=none`) `complete`; DB verified exact **`9` lines / `164` confirmed devices** (`6` CMS excluded). Freshly `verified_active`. |
| **`GEM/2026/B/7925826`** — AIIMS Rishikesh (**Uttarakhand**) | `22` High-End Monitors; closes **`2026-12-22 17:00`** | Job **`#1713`** (`04:25:59 IST`, `MATERIAL_AMENDMENT_REVIEW`) | **Exact 0 delta vs. `#1646` (`exact_same=True`)**: dated 1 Dec material amendment + Rishikesh listing date conflict unchanged. Remains `human_review`. |
| **Recovered Extension -> `verified_active` (`15 -> 16`)** | **`GEM/2026/B/8033864`** — PGIMS Rohtak (**Haryana**), `10` Low-End Multipara Monitors; extended **`2026-12-04 -> 2026-12-09 09:00`** | Job **`#1708`** (`04:29:04 IST`, **`complete`**) | Pure GeM date extension verified (`complete`); automatically promoted back from `expired` into **`verified_active`** (`closing_7: 9 -> 10`, `closing_14: 14 -> 15`). |
| **Freshly Refreshed `verified_active` Tenders** | All 6 previously 110.9h-old (`1 Dec`) + `8319460` (`99.8h`) + soon-closing (`7–10 Dec`) + Uttarakhand `8346503` | Jobs **`#1691`, `#1693`, `#1694`, `#1695`, `#1697`, `#1699`, `#1700`, `#1701`, `#1705`, `#1708`, `#1712`, `#1714`, `#1715`, `#1716`, `#1718`** (`04:23–04:30 IST`, all **`complete`**) | **`15 / 16` `verified_active` freshly verified on 6 Dec 2026** (`8280209`, `8285478`, `8033864`, `8287946`, `8270154`, `8315522`, `8216457`, `8267858`, `8249367`, `8303377`, `8289539`, `8129042`, `8275287`, `8346503`, `8319460`); `8051265` (`61.2h` old, `107h` TTL remaining) also well inside 7-day freshness TTL. |

---

## 3. Changed Files & Verification Evidence

- **Modified Backend Files (strict ownership):**
  - `backend/critical_app/document_extract.py`
  - `backend/critical_app/delivery_geography.py`
  - `backend/critical_app/attachments.py`
  - `backend/critical_app/attachment_ocr.py`
- **Modified Test Files (strict ownership):**
  - `backend/tests/test_documents.py`
  - `backend/tests/test_attachments.py`
  - `backend/tests/test_delivery_extraction.py`
  - `backend/tests/test_delivery_reference_cases.py`
  - `backend/tests/test_holdout_benchmark.py`
- **Created Evidence Report:**
  - `docs/phase12-docs-backlog-evidence.md`
- **Automated Test Results:**
  - Targeted 10-suite pytest (`tests/test_documents.py`, `tests/test_attachments.py`, `tests/test_attachment_ocr.py`, `tests/test_attachment_recovery_formats.py`, `tests/test_delivery_extraction.py`, `tests/test_delivery_reference_cases.py`, `tests/test_holdout_benchmark.py`, `tests/test_hll_hp_delivery.py`, `tests/test_auto_verify.py`, `tests/test_auto_verify_pipeline.py`): **`268 passed, 0 failed`** (`28.27s`).
- **Preserved Invariants:**
  - `582 / 582` protected `document_files` (`422,996,706` bytes) SHA-256 verified intact.
  - `GEM/2026/B/8315522` exact `9` confirmed lines / `164` devices (`6` Central Monitoring Systems excluded).
  - Holdout & unseen validation precision: `13/13 + 14/14 (100.0%)` recall, `0/23 + 0/23 (0.0%)` FPs (`HOLDOUT_FREEZE_DIGEST` unchanged).
  - Zero weakened legal/equipment/geography gates, zero buyer-HQ geography inference, zero macro/script execution, zero external buyer communications, zero duplicate requests to `hptenders.gov.in`, and zero git pushes.
