# Phase 10: Attachment Triage, Legacy `.doc` Extraction, Forensic OCR & Delivery Geography Resolution

**Assessment timestamp:** 2 December 2026, 10:37–10:55 IST (`Asia/Kolkata`)  
**Canonical workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Parser version:** `official-layout-14` (`PostgreSQL 18.6`, Alembic `0037_hll_listing_verification`)  
**Invariants verified:**
- **`562 / 562`** protected original documents intact on disk (`420,110,825` bytes; `0` missing, `0` SHA-256 mismatches).
- **`GEM/2026/B/8315522`** exact counts preserved: **`164`** confirmed qualifying devices (`10` defibrillators + `25` infusion pumps + `30` syringe pumps + `99` patient monitors across 9 lines; `6` central monitoring stations excluded).
- **Zero** macros or active content executed during `.doc` inspection/extraction.
- **Zero** delivery geography assigned from buyer HQ, tender title, or search query alone; `18` genuinely undocumented tenders remain honestly `unverified`.

---

## 1. Separation of Informational Dispositions vs Actionable Attachment Review Tasks

### 1.1 Exact Before/After Audit of All 315 Linked Attachments

Before Phase 10 changes, `/attachments` grouped all `277` non-processed attachments under a single undifferentiated `manual` count, conflating `268` cleanly extracted contextual/non-qualifying documents with `9` genuinely actionable items.

| Category / `review_reason` | Disposition Class | Pre-Phase 10 | Post-Phase 10 | Notes |
| --- | --- | ---: | ---: | --- |
| `tender_updated` (CSV BOQ line items) | Processed | 15 | 15 | Qualifying purchase lines linked to parent tender |
| `previously_processed_duplicate` (PDF spec/terms) | Processed | 23 | 23 | Exact byte & parent-scope duplicates consolidated |
| `supporting_terms_need_context` (`buyer_terms` / `product_specification`, extracted cleanly) | **Informational** | 234 | **240** | `151` PDF `buyer_terms`, `49` PDF `product_specification`, `34` DOCX `buyer_terms`, **`+6` legacy `.doc` `buyer_terms`** |
| `missing_purchased_item_evidence` (`boq_document` / `boq_line_items`, extracted cleanly, 0 qualifying items) | **Informational** | 34 | **34** | `24` PDF `boq_document` + `10` CSV `boq_line_items` |
| `unsupported_document_format` (legacy `.doc`, unretrieved) | **Actionable** | 6 | **0** | All 6 retrieved & safely extracted locally (§2) |
| `material_terms_need_confirmation` (`GEM/2026/B/8005002` C3 corrigendum) | **Actionable** | 1 | **1** | Checksum-matched institutional copy (`8a693a55f61b...`); awaits human/buyer clarification |
| `official_access_restricted` (`GEM/2026/B/7610134` buyer-view corrigendum) | **Actionable** | 1 | **1** | Restricted `bidplus.gem.gov.in` buyer-view corrigendum (`digest = NULL`) |
| `unread_document_pages` (`GEM/2026/B/8015198` p. 4) | **Actionable** | 1 | **1** | Forensically confirmed blank duplex scan (§3); honestly retained in `ocr_required` |
| `failed` / `blocked` / `captcha` | **Actionable** | 0 | **0** | Zero retrieval/parse failures or portal blocks |
| **Total** | — | **315** | **315** | **`38` processed · `274` informational · `3` actionable** |

### 1.2 Reconciliation of the 5 Previously Text-Truncated Records

All **5** attachments previously flagged for text truncation were re-extracted under `recovery_method = 'text-limit-1:official-layout-13'` (after raising `MAX_TEXT` to `250,000` characters) and **100% overlap with the `234` pre-Phase 10 `supporting_terms_need_context` (`buyer_terms`) informational dispositions** (`0` truncation notes remain in `document_files.findings->'notes'`):

| Attachment UUID | Parent Tender | Kind / Role | SHA-256 Prefix | Extraction State | Notes | Disposition |
| --- | --- | --- | --- | --- | --- | --- |
| `56b0df7d-9fbd-4d0c-96f8-0511b4fa2ad0` | `GEM/2026/B/8257023` | `pdf` / `buyer_terms` | `f3fc153de8e0` | `extracted` | `[]` | Informational (`supporting_terms_need_context`) |
| `95701d50-f398-42c9-8a5f-29b628fbe3f0` | `GEM/2026/B/8260473` | `pdf` / `buyer_terms` | `6107b0c73ee2` | `extracted` | `[]` | Informational (`supporting_terms_need_context`) |
| `52016b36-a93a-4af2-ba64-a1b1b3c8eb4b` | `GEM/2026/B/8263130` | `pdf` / `buyer_terms` | `14d6b89644cb` | `extracted` | `[]` | Informational (`supporting_terms_need_context`) |
| `d2343b4c-09a7-4f87-b203-653925b4001f` | `GEM/2026/B/8273101` | `docx` / `buyer_terms` | `b60e5c2394f0` | `extracted` | `[]` | Informational (`supporting_terms_need_context`) |
| `9191d551-8490-44c4-933d-e45b9d8e8047` | `GEM/2026/B/8315522` | `pdf` / `buyer_terms` | `76ec6932eccc` | `extracted` | `[]` | Informational (`supporting_terms_need_context`) |

None of the 5 remain truncated; they sit in `state = 'manual'` solely because buyer-terms documents are supporting context rather than standalone qualifying purchase lines.

### 1.3 API & Minimal UI Separation (Zero History Alteration)

- **[`backend/critical_app/attachments.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/attachments.py)**:
  - Added mutually exclusive `informational_dispositions` and `actionable_review` counts to `SUMMARY` (`actionable_review + informational_dispositions == manual + failed + blocked`), plus per-row `review_disposition` (`"actionable"`, `"informational"`, or `None`) in `attachment_result()`.
  - No `attachment_review_decisions`, `state`, or `outcome` rows were artificially cleared or altered.
- **[`web/app/attachment-monitor.tsx`](file:///Users/harshkhurdi/Documents/critical-app/web/app/attachment-monitor.tsx)**:
  - Minimal surgical update preserving the existing 6-column `.attachment-headline-stats` layout: surfaces `Actionable review` and `Informational dispositions` in the headline strip, retains `Manual dispositions (total)` and `Tenders updated` in the detail breakdown, and appends the disposition tag beside `review_reason` per row.

---

## 2. Safe Local Extraction of the 6 Legacy `.doc` Attachments

### 2.1 Zero-Macro-Execution Local Architecture

- **[`backend/critical_app/document_extract.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/document_extract.py)** (`doc_findings()`):
  1. Enforces the `16 MiB` local byte cap (`MAX_DOCUMENT_BYTES`).
  2. For OLE2 Compound Binary Files (`D0 CF 11 E0 A1 B1 1A E1`), passively parses directory entries in pure Python via `xlrd.compdoc.CompDoc` before touching any external binary:
     - Rejects containers with `> 500` directory entries.
     - Rejects any macro storage/stream (`Macros`, `VBA`, `_VBA_PROJECT`, `_VBA_PROJECT_CUR`, `VBA_PROJECT`, `PROJECT`, `PROJECTwm`, case-insensitive).
     - Rejects encrypted documents (`EncryptedPackage` stream or Word FIB `fEncrypted` bit `0x0100` in bytes `10..11` of `WordDocument`).
     - Requires an authentic `WordDocument` stream.
  3. Supports passive RTF (`{\rtf...`) fallback as well; rejects HTML/web markup or arbitrary binary headers.
  4. Extracts UTF-8 plain text via macOS native `/usr/bin/textutil -convert txt -format doc|rtf -stdin -stdout -encoding UTF-8` (`shell=False`, `timeout=20s`, in-memory stdin/stdout, zero temporary files, zero macro execution).
- **[`backend/critical_app/attachments.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/attachments.py)**:
  - Added `LEGACY_DOC_DOWNLOAD` / `reviewed_buyer_attachment()` matching the exact reviewed `https://fulfilment.gem.gov.in/contract/slafds?fileDownloadPath=SLA_UPLOAD_PATH/20YY/Mon/GEM_.../CLM..../....doc` pattern (still keeping `.docm` and unreviewed queries in `manual`), `LEGACY_DOC_RECOVERY_VERSION = "buyer-legacy-doc-1"`, robots-checked retrieval, and protected original storage.

### 2.2 Live Processing Results for All 6 Legacy `.doc` Files

All 6 files were politely fetched from `fulfilment.gem.gov.in` (robots-permitted, 2.5 s spacing), stored intact in `.runtime/documents/` with SHA-256 provenance, verified macro-free and unencrypted via `CompDoc`, and extracted locally with `0` errors and `0` truncation notes:

| Attachment UUID | Parent Tender | Filename | Bytes | Protected SHA-256 | Extracted Chars | Macros / Encrypted | Final State & Disposition |
| --- | --- | --- | ---: | --- | ---: | --- | --- |
| `505dea3e-c3c8-4b2b-bb96-7a6b542898ec` | `GEM/2026/B/7986174` | `ATCRDefeb_..._PCDPUR18.doc` | 3,153,408 | `9b091de14438...` | 122,200 | No / No | `extracted` · Informational (`supporting_terms_need_context`) |
| `43af32b8-1bcc-49c4-a13d-266585dd1952` | `GEM/2026/B/7986969` | `ATCRSIP_..._PCDPUR18.doc` | 3,148,288 | `577d02e7c17a...` | 121,858 | No / No | `extracted` · Informational (`supporting_terms_need_context`) |
| `0edd5e96-6293-42e1-84c3-74d33d8f9db6` | `GEM/2026/B/8098239` | `ATC_N_Vent_..._TARUNSOLANKI.doc` | 4,358,656 | `ef597b67e4e8...` | 125,496 | No / No | `extracted` · Informational (`supporting_terms_need_context`) |
| `8ea38c86-3384-4652-9e9c-bdbba631fe4b` | `GEM/2026/B/8204544` | `formats_..._pur_hos2.doc` | 95,744 | `5af04e722aa3...` | 8,620 | No / No | `extracted` · Informational (`supporting_terms_need_context`) |
| `fb56dbdc-509e-41c4-a4c2-2b0eabf6a770` | `GEM/2026/B/8216581` | `CertD_..._buycon13.uduhdg.gj@gembuyer.in.doc` | 66,048 | `eec75cb8ac95...` | 12,798 | No / No | `extracted` · Informational (`supporting_terms_need_context`) |
| `b82db324-deec-4f90-9457-b41c7c4f5f65` | `GEM/2026/B/8278219` | `GTChepto_..._ASPO1960.doc` | 5,650,432 | `2b0c6f97cb75...` | 46,585 | No / No | `extracted` · Informational (`supporting_terms_need_context`) |

**Net impact:** `downloaded: 306 → 312`, `local: 308 → 314`, `extracted: 307 → 313`, `actionable_review: 9 → 3`, `informational_dispositions: 268 → 274`.

---

## 3. Forensic OCR Recovery Attempt on `GEM/2026/B/8015198` Page 4

- **Attachment ID:** `91e4abb5-ade2-4df2-aeef-fffe776dcf4b`
- **Protected SHA-256:** `d4aa34228139d6594c93e765b684758f277bd1eec108b897b03437170bbc0925` (`1,690,099` bytes, `10` pages)
- **Document context:** Pages 1–3 (`rotation=90`, scanned landscape) contain the *Technical Specification for Flat Panel Mobile C-Arm and Fluoroscopy System, Department of Urology, AIIMS Satellite Center, Kiccha*. Pages 5–10 (`rotation=0`, portrait) contain the GFR 144(xi) Self-Declaration (p. 5, OCR-recovered `1,587` chars) and Pre-Contract Integrity Pact (pp. 6–10, native text `19,537` chars).

### 3.1 Embedded Object & Geometry Proof (Page 4)

- **Page geometry:** `MediaBox = CropBox = Rect(0, 0, 595, 841)`, `rotation = 90`, effective `rect = 841 × 595 pt`.
- **Non-raster objects:** Native text `""` (`0` chars), vector drawings `0`, annotations `0`, widgets `0`, form XObjects `0`.
- **Embedded raster images (3 total):**
  1. **`xref=43` (`JI4Obj1`)**: `1240 × 1754` px (`2,174,960` pixels), 8-bit `DeviceGray` JPEG (`29,695` bytes), covering the full page (`bbox 0.0..-0.68 × 595.2..841.0`).
     - **Exact pixel histogram:** `min = 181`, `max = 255`; **`0` pixels `< 128`**; `336` pixels `< 200` (`0.015%`); `8,641` pixels `< 240` (`0.397%`); `12,905` pixels `< 250` (`0.593%`); `1,583,128` pure white (`255`) + `523,986` near-white (`254`) + `47,099` (`253`) = `99.05%` blank paper background.
     - **10×10 spatial distribution of all `8,641` pixels `< 240`:** `6,567` (`76.0%`) lie in the bottom 10% edge strip and `1,904` (`22.0%`) lie in the right 10% edge strip (scanner shadow borders). Only **`70` pixels** across all 84 interior grid cells fall below `240` (all light gray `≥ 181`, JPEG compression/paper grain).
  2. **`xref=44` (`TI4Obj1`)**: `24 × 20` px, 1-bit `CCITTFaxDecode` (`120` bytes), rendered at `5.76 × 4.80 pt` (~`2.0 × 1.7 mm`) at `(556.8, 788.4)` — isolated scanner dust speck near page edge.
  3. **`xref=45` (`TI4Obj2`)**: `24 × 16` px, 1-bit `CCITTFaxDecode` (`111` bytes), rendered at `5.76 × 3.84 pt` (~`2.0 × 1.3 mm`) at `(272.6, 111.6)` — isolated scanner dust speck.
- **300 DPI grayscale render (`3505 × 2480`, `8,692,400` px):** `min = 79` (from the two 2mm specks), `89` pixels `< 128` (`0.0010%`), `41,615` pixels `< 245`, of which `97.6%` (`40,629`) lie in the 5% outer edge strips and only `986` (`0.011%`) in the interior.

### 3.2 Exhaustive Alternate Local OCR Attempts

| Pass | Preprocessing | Resolution / Rotation | OCR Output (`eng`) |
| --- | --- | --- | --- |
| Raw `xref=43` | Contrast stretch `180..250 → 0..255` | Native `1240×1754` @ 300 DPI | `""` (empty) |
| Raw `xref=43` | Binary threshold `< 245` | Native `1240×1754` @ 300 DPI | Border noise only (`"\| 4 SSSSs"`) |
| Raw `xref=43` | Binary threshold `< 250` | Native `1240×1754` @ 300 DPI | Border noise only (`"; \| ."`) |
| Full Page 4 | 5% edge trim + stretch `200..250 → 0..255` | 300 DPI × `0°`, `90°`, `180°`, `270°` | `""` on all 4 rotations |
| Full Page 4 | 5% edge trim + stretch `200..250 → 0..255` | 400 DPI × `0°`, `90°`, `180°`, `270°` | `""` (`90°`, `270°`); 2–3 speck punctuation chars (`0°`, `180°`) |

**Forensic conclusion:** Page 4 is a **genuinely blank scanned page** (the blank reverse side of the 3-page landscape C-arm technical specification scanned in duplex mode). No text exists to recover. In accordance with strict evidentiary rules, `91e4abb5-ade2-4df2-aeef-fffe776dcf4b` is **not** artificially cleared and remains honestly visible under `ocr_required` / `actionable_review` with this forensic record.

---

## 4. Remaining Unknown Delivery Geography Resolution

### 4.1 Pre-Scan vs Scan `6079ca6c` Baseline & Post-Replay Summary

Across all **`278`** non-excluded tenders (257 pre-scan + 21 discovered on 2 Dec in scan `6079ca6c`):

| Cohort | Before Phase 10 Replay | Resolved in Phase 10 (Saved Originals Only) | Remaining Unverified |
| --- | ---: | ---: | ---: |
| **Previously unresolved (pre-2 Dec)** | **19** (`18` no geo + `1` `verified` with stray `"Qua"` unresolved flag) | **3** (`2` newly verified target + `1` cleaned to `0` unresolved) | **16** |
| **Newly discovered (2 Dec scan `6079ca6c`)** | **13** (`11` GeM bids with new PINs + `2` Reverse Auctions) | **11** (all `11` cleanly resolved to `outside_target`) | **2** |
| **Combined total (`278` non-excluded)** | **`46` verified (`1` w/ unres) · `201` outside · `32` unverified/unres** | **`14` resolved locally (`0` re-downloads)** | **`48` verified (`0` unres) · `212` outside · `18` unverified** |

### 4.2 All 14 Cases Resolved from Saved Protected Originals (`official-layout-14`)

Zero documents were re-downloaded. Every tender below was replayed locally against its checksum-verified protected original via `reprocess_saved` (`verification_jobs` `1595–1608`):

| Cohort | Tender Reference | Replay Job | Evidence Recovered from Protected Original | Official Reference Source | New Geography Status |
| --- | --- | ---: | --- | --- | --- |
| Pre-scan | `GEM/2026/B/8270646` | `1595` | Filtered stray split column-header `"Qua"` (`split_quantity_header`); all `29/29` destinations verified at `190018, Bemina, Srinagar` | `https://srinagar.gov.in/public-utility-category/hospitals/` | **`verified`** (`jammu-and-kashmir`, `unresolved=false`) |
| Pre-scan | `NIT/JKMSCL/M&E/2026/689` | `1596` | Explicit contractual supply clause (pp. 66 & 71, Clause 2.3): *"to be supplied at a specific location/ locations within the UT of Jammu and Kashmir."* | `https://www.india.gov.in/directory/web-directory/state-uts` | **`verified`** (`jammu-and-kashmir`) |
| Pre-scan | `HLL/CMO/HCD/NE-MGPS/HP/26-27, Dt. 27.11.2026` | `1597` | Rejected blank template `___________________________________.` (p. 78); extracted Section XV `SITE DETAILS` 8-hospital matrix (p. 86, 30 rows: `RH Solan`, `CH Dehra`, `CH Poanta`, `CH Manali`, `Dr.RKGMC Hamirpur`, `RH Reckong Peo`, `CH Rohru`, `CH Tegubehar`; 0 qualifying critical-care items so stays `review`) | Official HP district portals (`hpsolan.nic.in`, `hpkangra.nic.in`, `hpsirmaur.nic.in`, `hpkullu.nic.in`, `hphamirpur.nic.in`, `hpkinnaur.nic.in`, `hpshimla.nic.in`) | **`verified`** (`himachal-pradesh`) |
| Scan `6079ca6c` | `GEM/2026/B/8331601` | `1598` | Consignee PIN `387002` (Kheda District Panchayat, Nadiad) | `https://kheda.nic.in/` | **`outside`** (`Gujarat`, Kheda) |
| Scan `6079ca6c` | `GEM/2026/B/8232619` | `1599` | Consignee PIN `400093` (ESIC Medical College & Hospital, Andheri East, Mumbai) | India Post Official Directory (`POSTAL_DIRECTORY`) | **`outside`** (`Maharashtra`, Mumbai) |
| Scan `6079ca6c` | `GEM/2026/B/8318265` | `1600` | Consignee PIN `815301` (DC Office Giridih) | `https://giridih.nic.in/` | **`outside`** (`Jharkhand`, Giridih) |
| Scan `6079ca6c` | `GEM/2026/B/8332115` | `1601` | Consignee PIN `573116` (Taluk General Hospital, Channarayapatna, Hassan) | `https://hassan.nic.in/` | **`outside`** (`Karnataka`, Hassan) |
| Scan `6079ca6c` | `GEM/2026/B/8339337` | `1602` | Consignee PIN `231219` (Obra Thermal Power Plant, 10 rows) | India Post Official Directory (`POSTAL_DIRECTORY`) | **`outside`** (`Uttar Pradesh`, Sonbhadra) |
| Scan `6079ca6c` | `GEM/2026/B/8297666` | `1603` | Consignee PIN `425201` (Divisional Railway Hospital, Bhusawal) | `https://jalgaon.gov.in/` | **`outside`** (`Maharashtra`, Jalgaon) |
| Scan `6079ca6c` | `GEM/2026/B/8318177` | `1604` | Consignee PIN `440001` (DRM Office Central Railway, Kingsway, Nagpur) | `https://nagpur.gov.in/` | **`outside`** (`Maharashtra`, Nagpur) |
| Scan `6079ca6c` | `GEM/2026/B/8333339` | `1605` | Consignee PIN `641105` (Singanallur, Coimbatore) | `https://coimbatore.nic.in/` | **`outside`** (`Tamil Nadu`, Coimbatore) |
| Scan `6079ca6c` | `GEM/2026/B/8296333` | `1606` | Consignee PIN `848101` (Railway Hospital, East Central Railway, Samastipur) | `https://samastipur.nic.in/` | **`outside`** (`Bihar`, Samastipur) |
| Scan `6079ca6c` | `GEM/2026/B/8315059` | `1607` | Consignee PIN `209101` (Autonomous State Medical College, Kanpur Dehat) | `https://kanpurdehat.nic.in/` | **`outside`** (`Uttar Pradesh`, Kanpur Dehat) |
| Scan `6079ca6c` | `GEM/2026/B/8332651` | `1608` | Consignee PIN `209101` (Autonomous State Medical College, Kanpur Dehat) | `https://kanpurdehat.nic.in/` | **`outside`** (`Uttar Pradesh`, Kanpur Dehat) |

### 4.3 Remaining 18 Honestly Unverified Delivery Geography Cases

All 18 remaining cases genuinely lack verifiable delivery-destination evidence in saved originals and are intentionally kept `unverified` (never inferred from buyer HQ, title, or search query):

| Category | Count | Exact References | Evidentiary Reason Kept Unverified |
| --- | ---: | --- | --- |
| Disabled institutional connector (`aiims-jammu`) | **8** | `Final-GeM-Bidding-10137208.pdf`, `GeM-Bidding-10167158-3.pdf`, `GeM-Bidding-10183834.pdf`, `GeM-Bidding-8483966.pdf`, `GeM-Bidding-8485742-1-1.pdf`, `GeM-Bidding-8975222-2.pdf`, `GeM-Bidding-9180770-1-1.pdf`, `GeM-Bidding-9925584.pdf` | `docs = 0`; institutional connector remains `user_disabled` per policy (`88` observations preserved). |
| GeM Reverse Auctions (pre-scan + scan `6079ca6c`) | **7** | Pre-scan (5): `GEM/2026/R/775309`, `775808`, `778132`, `779183`, `779704`; Post-scan (2): `GEM/2026/R/780627`, `780599` | Official 1–2 page GeM RA PDFs contain only `Organisation Name` / `Office Name` and omit consignee delivery schedules. |
| NIC portal under maintenance (`hp-etenders`) | **1** | `2026_GMCC_148679_1` (GMC Chamba C-arm) | `docs = 0`; `hptenders.gov.in` remains under maintenance, so NIT/spec/BOQ originals are not yet downloadable. |
| GeM Global Tenders omitting delivery address (`gem-global`) | **2** | `GEM/2026/B/7926140`, `GEM/2026/B/8226900` | GTE PDFs print only buyer office (`Raipur`) and generic delivery text (`"consignee site"` / `"i.e. Trauma & Emergency"`). Their linked buyer ATC files (`ATCDSA_...pdf`, `LOBmoni_...docx`) are not yet inventoried; delivery must not be inferred from buyer office. |

---

## 5. Changed Files & Verification Evidence

### 5.1 Strictly Owned Files Modified / Created

- [`backend/critical_app/delivery_geography.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/delivery_geography.py): Added 10 verified official `DELIVERY_PINS` and 8 official Himachal Pradesh government hospital `CAMPUS_REFERENCES` (strictly requiring hospital prefix + locality).
- [`backend/critical_app/document_extract.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/document_extract.py): Bumped `PARSER_VERSION` to `official-layout-14`; added safe passive `doc_findings()` (OLE2 macro/encryption inspection + macOS `textutil`); rejected blank underscore/dot lines in `official_value()`; expanded `split_quantity_header()` (`"qua"`, etc.); added `site_details_delivery()` for explicit `SITE DETAILS` multi-hospital matrices and `CONTRACTUAL_SUPPLY_DESTINATION` for explicit contractual jurisdiction supply clauses.
- [`backend/critical_app/attachments.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/attachments.py): Added `informational_dispositions` and `actionable_review` summary counts + per-row `review_disposition`; added safe reviewed `.doc` route, retrieval validation, extraction dispatch, and `buyer-legacy-doc-1` recovery.
- [`backend/critical_app/attachment_ocr.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/attachment_ocr.py): Added `"official-layout-14"` to `LEGACY_LAYOUTS`.
- [`web/app/attachment-monitor.tsx`](file:///Users/harshkhurdi/Documents/critical-app/web/app/attachment-monitor.tsx): Minimal surgical update surfacing `Actionable review` vs `Informational dispositions` in the 6-card headline strip and per-row disposition tag.
- [`backend/tests/test_attachments.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/tests/test_attachments.py), [`backend/tests/test_documents.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/tests/test_documents.py), [`backend/tests/test_delivery_extraction.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/tests/test_delivery_extraction.py), [`backend/tests/test_delivery_reference_cases.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/tests/test_delivery_reference_cases.py): Added regression tests for disposition separation, safe `.doc` extraction & macro/encryption rejection, split `"Qua"` rejection, contractual UT supply clause, `SITE DETAILS` multi-hospital matrix, all 10 new PINs, and all 8 HP hospital sites.
- [`docs/phase10-attachments-geography.md`](file:///Users/harshkhurdi/Documents/critical-app/docs/phase10-attachments-geography.md): This report.

### 5.2 Automated Test & Typecheck Results

- **Targeted pytest (`cd backend && env -u LC_ALL -u LANG LC_ALL=C TEST_DATABASE_URL=postgresql+psycopg:///criticalcare_test .venv/bin/pytest tests/test_attachments.py tests/test_documents.py tests/test_delivery_extraction.py tests/test_delivery_reference_cases.py tests/test_attachment_ocr.py tests/test_hll_hp_delivery.py -v`):** **`188 passed, 0 failed`** (`15.02s`).
- **Next.js TypeScript typecheck (`npm --prefix web run typecheck`):** **`tsc --noEmit` exited `0` (0 errors)**.
- **Operational note for integration:** Because `PARSER_VERSION` moved to `official-layout-14` and `/attachments` + `web/app/attachment-monitor.tsx` were updated, the running `uvicorn`, `scans_worker`, and `next-server` processes should be restarted/rebuilt by `@coordinator` during Phase 10 integration so live HTTP responses and the web UI reflect the new code.
