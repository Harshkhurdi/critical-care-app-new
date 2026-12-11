# Phase 13: HITES Procurement Intelligence, HMSCL Underlying Procurement Evidence, Remaining Source Coverage Audit, Nine Dedicated Scopes & Six-Region Reconciliation

**Worker:** `p13-hites-hmscl-sources`  
**Sections Covered:** Phase 13 Sections 8, 9, 10, 11, and 12  
**Evaluation Date:** `2026-12-06 ~12:41–12:56 IST`  
**Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Compliance Posture:** Strictly within owned files; `robots.txt` verified before every live HTTP check; zero CAPTCHA/auth bypasses; zero scraping of reproduction-restricted portals; read-only in-memory PDF/ZIP inspection; zero fabricated records; read-only PostgreSQL audit (`criticalcare`) and isolated test execution (`criticalcare_test`).

---

## Section 8: HITES Procurement Intelligence, Archive Group `1061`, & NCI-AIIMS Jhajjar Lots

### 8.1 Live HITES Public API Behavior & `HITESAdapter` Pagination/Archive Upgrade

Politely re-verified `https://hllhites.com/robots.txt` (`OK`), `https://api.hllhites.com/robots.txt` (`OK`), and `https://api.hllhites.com/hites/service/website/tender` + `tenderFile` on **6 December 2026 (~12:43–12:52 IST)**:

- **Live `isArchive=0` (Active Tenders):**
  - `currentPage=1` returned **`55`** active tenders (`33,806` bytes; first ID `T_ID_1794823060879sYtQ0urLTGVwXzA`, last ID `T_ID_1754651241259Ot3nlZzjm432LPZ`).
  - `currentPage=2` returned the **exact same `55` items** (`first_id` and `last_id` identical; API response keys are only `["status", "message", "object"]` with no server-side pagination counters). HITES currently ignores `currentPage` and serves all active tenders in one array.
  - Live active critical-care / target-region items include the 4 Dec 21 CCHB bids (`GEM/2026/B/8304209` ICU Ventilator, `8302514` High End Multipara Monitor, `8302296` Multipara Patient Monitor, `8302151` Syringe Infusion Pump) and `GEM/2026/B/8358375` (OPD items, AIIMS Rewari).
- **Live `isArchive=1` (Archived Tenders):**
  - Unfiltered `search=""` returned **`2,829`** archived tenders (`1,974,558` bytes — just under `HTML_LIMIT = 2,000,000` B; `488` closing `>= 2026-01-01`; `currentPage=2` returns identical `2,829` items).
  - Server-side `search` header works cleanly and stays compact (`60 B – 48 KB`):
    - `search="Jhajjar"`: `66` records (`47,973 B`, `6` closing in 2026 incl. Group `1061`, `HITES/PCD/NCI AIIMS/Equip-III/26-27`, and `GEM/2026/B/8051265`)
    - `search="Haryana"`: `58` records (`42,165 B`) · `search="Rewari"`: `9` (`5` in 2026) · `search="Himachal"`: `10` (`1` in 2026) · `search="Punjab"`: `7` · `search="Chandigarh"`: `6` (`1` in 2026) · `search="Rishikesh"`: `4` (`2` in 2026) · `search="Uttarakhand"`: `0` (`60 B`).
  - `type="NOA"` returns `1,259` award notices (intentionally excluded from open tender discovery); `Corrigendum` / `Notice` / `Award` return `0`.
- **Upgrades Implemented in [`regional_institutions.py`](../backend/critical_app/adapters/regional_institutions.py):**
  1. **Bounded current-tender pagination (`HITES_MAX_CURRENT_PAGES = 5`):** Added `hites_current_page(n)`, `hites_pagination_followups(payload, page)` (emits bounded next-page follow-up only if HITES introduces `totalPages`/`totalCount` pagination metadata; returns `()` on today's unpaginated API), and `hites_is_repeated_page(previous_ids, notices)` guard. `HITES_ADAPTER.plan()` still returns `[PageSpec("current-tenders", 1, HITES_LISTING_URL)]` for 100% backward compatibility.
  2. **Bounded regional archive discovery (`plan_archive()`):** Added 8 verified target-region archive search `PageSpec`s (`archive:jhajjar`, `archive:haryana`, `archive:rewari`, `archive:punjab`, `archive:himachal`, `archive:chandigarh`, `archive:rishikesh`, `archive:uttarakhand` on `HITES_LISTING_URL`), handling empty archive searches (`object: []`) without `PARSE_ERROR`, prioritizing newest archive notices first within the `12`-call `tenderFile` cap, and explicitly tagging every archived record with `listing_archive=True` and `archive_wrapper_closing_unverified=True` so HITES archive wrapper dates never override live GeM/CPPP deadlines.
  3. **Supporting attachment role classification (`classify_hites_attachment()`):** Classifies every `tenderFile` attachment into non-tender roles (`master_lot_index`, `multi_bid_zip_package`, `amendment`, `amendment_zip_package`, `pre_bid_zip_package`, `corrigendum`, `bid_document`, `supporting_document`), attaching `primary_document_role` and `linked_notices[*]["role"]` while keeping ZIP packages quarantined in `unreviewed_related_count` and **never** creating independent canonical tenders from supporting attachments.
  4. **Live validation (`2026-12-06 ~12:52 IST`):** `HITES_ADAPTER.fetch(current-tenders)` → `55` rows (`4` enriched, `followups=()`, `36,450 B`); `fetch(archive:jhajjar)` → `66` rows (`12` enriched, Group `1061` primary `master_lot_index`, `9` linked amendment PDFs, `4` quarantined ZIPs); `fetch(archive:uttarakhand)` → `0` rows (`60 B`, clean).

### 8.2 Complete Reconciliation of HITES Archive Group `1061` (Parent Wrapper, 14 Live `tenderFile` Attachments, & All 16 Inner GeM Bid PDFs)

- **Parent Procurement Identity:** HITES archive `id="1061"` (`isArchive=1`, `tenderNo="Bid Document"` placeholder; title *"Procurement of Various Medical Equipment for Department of Onco-Anaesthesia, Pain and Palliative Medicine and on behalf of NCI-AIIMS, Jhajjar-Campus"*). Wrapper dates (`2023-01-24` → `2023-08-31`) do **not** represent any individual lot's legal closing date. Cross-posted sibling anomaly: `file_id=4777` (`226,802 B`) was also cross-posted onto sibling archive `1060` as `file_id=4739` and `4771`.
- **Critical Delivery-Geography Finding (Live In-Memory Verification of All 16 GeM PDFs inside `file_id=4469` `_36078429.zip`, `1,474,645 B`):**
  - Every single one of the **16** GeM bid PDFs begins with 4 leading ASCII spaces (`b'    %PDF-1.4\n1 0'`, a 2023 GeM export quirk) and prints GeM `Consignee/Reporting Officer` = **`110029, Ansari Nagar, New Delhi`** (AIIMS New Delhi parent office), whereas the HITES parent procurement and `Tender List` (`file_id=4468`) explicitly procure on behalf of **NCI-AIIMS, Jhajjar-Campus (Haryana)**. Just as with HLL Lifecare (`695012` Thiruvananthapuram HQ), GeM's printed parent-office PIN (`110029`) must **never** be mistaken for a Haryana delivery proof without verifying the attached ATC / schedule of requirements.

#### A. All 14 Live `tenderFile` Attachments on Group `1061` (Zero Independent Tenders Spawned)

| # | `file_id` | Live Label | Format / Size | Supporting Doc Role | Scope & Non-Tender Rule |
| ---: | ---: | --- | --- | --- | --- |
| 1 | `4468` | `Tender List` | PDF (`128,736 B`, 1 p.) | `master_lot_index` | Master index of all 16 independent GeM bids (`3020052`–`3032773`). Primary listing link only; never a standalone tender. |
| 2 | `4469` | `Bid Document` | ZIP (`1,474,645 B`, 16 PDFs) | `multi_bid_zip_package` | Quarantined ZIP container holding all 16 original GeM bid PDFs below (`unreviewed_related_count`). |
| 3 | `4552` | `Amendment 1` | PDF (`225,432 B`) | `amendment` | Programme-level (`20.02.2023`): extends all 16 bids → `06.03.2023 15:00`. |
| 4 | `4630` | `Amendment 2` | PDF (`224,622 B`) | `amendment` | Programme-level (`13.03.2023`): extends all 16 bids → `27.03.2023 15:00`. |
| 5 | `4777` | `Amendment no 3` | PDF (`226,802 B`) | `amendment` | Programme-level (`31.03.2023`, heading misprints "No. 2"): extends all 16 bids → `18.04.2023 15:00`. |
| 6 | `4867` | `Amendment no 4` | PDF (`216,904 B`) | `amendment` | **Selective subset (`26.04.2023`):** covers only 11/16 bids (4 → `04.05.2023`, 7 → `10.05.2023`; 5 omitted incl. `3020212`). |
| 7 | `4906` | `Amendment ` | ZIP (`2,806,164 B`, 4 PDFs) | `amendment_zip_package` | **Technical Amend. 5 (`01.05.2023`):** revises specs for only 4 bids (`3020284`, `3027660`, `3031158`, `3032773`). |
| 8 | `4907` | `Response to pre bid` | ZIP (`599,175 B`, 5 PDFs) | `pre_bid_zip_package` | Pre-bid clarifications for 5 bids; superseded by `4909`. |
| 9 | `4909` | `Response to pre bid` | ZIP (`686,162 B`, 6 PDFs) | `pre_bid_zip_package` | Expanded pre-bid clarifications (same 5 + TEG `3031041`). Administrative attachment only. |
| 10 | `4910` | `amendment 6` | PDF (`212,057 B`) | `amendment` | **Mixed selective (`01.05.2023`):** cancels **only** `3020052`; extends 6 bids (`3027660`, `3020284`, `3030820`, `3031041`, `3031158`, `3032773`) → `19.05.2023 15:00`. |
| 11 | `5088` | `Amendment No 7` | PDF (`196,526 B`) | `amendment` | **Selective subset (`13.06.2023`):** extends only 3 bids (`3027660`, `3020361`, `3030820`) → `27.06.2023 15:00`. |
| 12 | `5190` | `Amendment no 8` | PDF (`193,681 B`) | `amendment` | **Selective subset (`04.07.2023`):** extends same 3 bids → `20.07.2023 15:00`. |
| 13 | `5191` | `Amendment no 8` | PDF (`193,681 B`) | `amendment` | Byte-identical duplicate upload of `file_id=5190`. |
| 14 | `5231` | `Amendment no 9` | PDF (`195,556 B`) | `amendment` | **Selective subset (`19.07.2023`):** final extension for same 3 bids → `04.08.2023 15:00`. |

#### B. All 16 Individual GeM Bid PDFs Inside `file_id=4469` (`_36078429.zip`)

| # | Lot / GeM Bid ID | Equipment (Printed GeM Item Category) | Qty | Tracked Family | GeM Printed Consignee vs HITES Programme Site | Orig. Bid End → Effective Lot Deadline | Legal Status |
| ---: | --- | --- | ---: | --- | --- | --- | --- |
| 1 | `GEM/2023/B/3020052` | Patient Warming System (Q2) | 39 | Non-qualifying | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `15.02.2023` → Cancelled (`01.05.2023` Amend. 6) | **Cancelled** |
| **2** | **`GEM/2023/B/3020212`** | **Portable Ventilator (Q3)** | **12** | **`VENTILATORS`** | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `15.02.2023` → **`18.04.2023 15:00`** (Amend. 3; omitted from 4–9) | Historical / Expired |
| 3 | `GEM/2023/B/3020284` | Video Laryngoscope (Q3) | 13 | Non-qualifying | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `15.02.2023` → `19.05.2023 15:00` (Tech Amend. 5 + Amend. 6) | Historical / Expired |
| 4 | `GEM/2023/B/3020361` | ECG Machine (Q3) | 7 | Non-qualifying | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `15.02.2023` → `04.08.2023 15:00` (Amend. 9) | Historical / Expired |
| 5 | `GEM/2023/B/3027487` | DVT pump (Q3) | 41 | Non-qualifying | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `17.02.2023` → `18.04.2023 15:00` (Amend. 3) | Historical / Expired |
| 6 | `GEM/2023/B/3027587` | Crash Cart (Q3) | 28 | Non-qualifying | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `17.02.2023` → `18.04.2023 15:00` (Amend. 3) | Historical / Expired |
| **7** | **`GEM/2023/B/3027660`** | **Defibrillator with CPR monitoring & Transcutaneous pacing (Q3)** | **30** | **`DEFIBRILLATORS`** | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `17.02.2023` → **`04.08.2023 15:00`** (Tech Amend. 5 + Amend. 9) | Historical / Expired |
| 8 | `GEM/2023/B/3030728` | Mobile patient transport system (Q3) | 11 | Non-qualifying | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `18.02.2023` → `18.04.2023 15:00` (Amend. 3) | Historical / Expired |
| 9 | `GEM/2023/B/3030820` | ABG machine (Q3) | 2 | Non-qualifying | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `18.02.2023` → `04.08.2023 15:00` (Amend. 9) | Historical / Expired |
| 10 | `GEM/2023/B/3030887` | Difficult airway cart (Q3) | 17 | Non-qualifying | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `18.02.2023` → `18.04.2023 15:00` (Amend. 3) | Historical / Expired |
| 11 | `GEM/2023/B/3030951` | Radio frequency ablation (Q3) | 1 | Non-qualifying | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `18.02.2023` → `04.05.2023 15:00` (Amend. 4) | Historical / Expired |
| 12 | `GEM/2023/B/3031041` | Thromboelastogram (TEG) (Q3) | 2 | Non-qualifying | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `18.02.2023` → `19.05.2023 15:00` (Amend. 6) | Historical / Expired |
| **13** | **`GEM/2023/B/3031158`** | **High Frequency ventilator (Q3)** | **6** | **`VENTILATORS`** | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `18.02.2023` → **`19.05.2023 15:00`** (Tech Amend. 5 + Amend. 6; NOT in 7–9) | Historical / Expired |
| 14 | `GEM/2023/B/3032607` | PCA Pump (Q3) | 10 | Review (`INFUSION_PUMPS` spec-verify) | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `18.02.2023` → `04.05.2023 15:00` (Amend. 4) | Historical / Expired |
| 15 | `GEM/2023/B/3032681` | Peripheral Nerve Stimulator (Q3) | 9 | Non-qualifying | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `18.02.2023` → `04.05.2023 15:00` (Amend. 4) | Historical / Expired |
| 16 | `GEM/2023/B/3032773` | Fluid warming cabinet (Q3) | 6 | Non-qualifying | GeM: `110029 New Delhi` (HQ) · HITES: NCI-AIIMS Jhajjar | `18.02.2023` → `19.05.2023 15:00` (Tech Amend. 5 + Amend. 6) | Historical / Expired |

### 8.3 NCI-AIIMS Jhajjar Multi-Lot Tender (`HITES/PCD/NCI AIIMS/Equip-III/26-27`) & Active Jhajjar Cross-Check

- **Parent Archive Record:** `T_ID_1789714011388GAQ04zmBc7jVBC4` (`HITES/PCD/NCI AIIMS/Equip-III/26-27`, `14.09.2026`, single live attachment `TF_ID_17897141807638ojhWNZ56Ykf5bq` → `BMTEQUIP3.pdf`, `6,781,354 B`, 100 pp.). Re-checked live `tenderFile` on `2026-12-06 ~12:43 IST`: still exact `1` file, `0` corrigenda on `api.hllhites.com` (`cppp` unavailable/`REDIRECT_DISALLOWED` maintenance).
- **Verified Haryana Delivery Evidence:** Section VI Part VI (p. 45) explicitly names *"The Director, National Cancer Institute – AIIMS (Jhajjar Campus), Badsha Village, Jhajjar, Haryana"* → `classify_delivery()` returns `("verified", "haryana", "Haryana", "Jhajjar")`.
- **Qualifying Lots (Isolated CPPP IDs & Lot-Specific Amendment Discipline):**
  - **`2026_HITE_290734_3`**: *High end Multipara Monitor with Electronic Data Management System* — **Qty `15`**, `PATIENT_MONITORS`, est. ₹75,00,000, EMD ₹1,50,000, initial online closing `15.10.2026 13:00 IST` (historical/passed).
  - **`2026_HITE_290734_4`**: *ICU Ventilator with Automatic Closed-loop Weaning with PAV* — **Qty `10`**, `VENTILATORS`, est. ₹3,50,00,000, EMD ₹7,00,000, initial online closing `15.10.2026 13:00 IST` (historical/passed).
  - **Strictly Excluded Sibling Lots:** `2026_HITE_290734_1` (Endoscopy + 20" surgical display monitor), `2026_HITE_290734_2` (Dialysis/CRRT), `2026_HITE_290734_5` (HFNC).
  - **Amendment Separation Rule:** Programme-level amendments (referencing `HITES/PCD/NCI AIIMS/Equip-III/26-27` generically) must be cross-checked against all 5 CPPP Tender IDs, whereas lot-specific CPPP corrigenda (`2026_HITE_290734_3` vs `_4`) must **never** propagate deadlines, cancellations, or technical changes across sibling lots.
  - **Parser Precision Note:** `listings.matches_for()` matches the full Equip-III Lot 3 & Lot 4 titles cleanly (`PATIENT_MONITORS` / `VENTILATORS`), while `document_extract.equipment_category()` conservatively requires normalized device phrases (`"High end Multipara Monitor"`, `"ICU Ventilator"`) and rejects `"Management System"` clauses to avoid IT-system false positives.
- **Active NCI-AIIMS Jhajjar Live PostgreSQL Record:** `GEM/2026/B/8051265` (`40` Volumetric Infusion Pumps, buyer `Hll Infra Tech Services Limited`, consignee `124105, National Cancer Institute (NCI)-AIIMS Badsa, Jhajjar`, `haryana`, **`verified_active`**, closing **`2026-12-17 15:00 IST`**, `2` saved official PDFs). HITES archived `8051265` under `cDate=2026-10-08` while live GeM extended it to `2026-12-17` — proving why `HITESAdapter` now flags archive wrapper closing dates as `archive_wrapper_closing_unverified=True`.
- **Live PostgreSQL `hites` Records (`2026-12-06`):** `55` observations, `4` candidate rows from Quick Scan `37712bf4` (`GEM/2026/B/8302151`, `8302296`, `8302514`, `8304209` — owned by `p13-audit-fixes` for cross-source GeM dedup & `api.hllhites.com` `document_route`).

---

## Section 9: HMSCL Underlying Original Procurement Evidence & Catalogue Enrichment

### 9.1 Live Public Policy, Catalogue, & Open-Tender Investigation (`2026-12-06 ~12:43–12:48 IST`)

Politely verified `https://hmscl.org.in/robots.txt` (`HTTP 200`, `User-agent: * / Allow: /`), all public HMSCL endpoints, live GeM buyer query, and live Haryana eTenders:

1. **HMSCL Catalogue (`hmscl.org.in/Page.aspx?slug=equipment-instruments`):** `3 / 3` pages (`60,887 B`), exact **`58 / 58`** active approved rate contracts, exact **`7 / 58`** tracked-equipment matches (also mirrored verbatim on `/Page.aspx?slug=essential-equipment-list`).
2. **Enrichment Applied to [`hmscl_catalogue.py`](../backend/critical_app/adapters/hmscl_catalogue.py):**
   - Added `UnderlyingTenderRef`, `parse_underlying_tender_ref(rc_number)`, `build_validity_window(...)`, and `group_by_underlying_tender(entries)`.
   - Handles **all 58 / 58 (`100%`)** live HMSCL RC number formats (standard `3/3-RC-HMSCL-...`, swapped `3/3-HMSCL-RC-...`, revised `3/3-RV-RC-...`, amended `3/3-AM-RC-...`, `MSCL` typo, double-dot `Tend..`, `-H`/`-N` branches, and trailing notes).
   - Populates `underlying_tender_ref`, `underlying_tender_code`, `rc_fiscal_year`, `rc_dispatch_memo`, `rc_revision_kind`, and `validity_window` (`valid_from`, `valid_till`, `duration_days`, `is_bid_deadline=False`) on every `RateContractEntry` and `to_record()`, while strictly preserving `procurement_type="rate_contract"`, `is_open_tender=False`, `is_purchase_tender=False`, `deadline=None`, `deadline_verified=False`, and exclusion from `ADAPTERS`.
3. **Official Contractual Terms Extracted from HMSCL Policy PDF (`https://hmscl.org.in/documents/hmscl-medical-equipment-procurement-policy-1781335750980.pdf`, `29,241 B`, 10 pp.):**
   - **Delivery Geography (Clause 4.9(f)):** *"The supplier is bound to supply the products anywhere in Haryana."* Jurisdiction: Panchkula, Haryana (Clause 4.12).
   - **Contractual Delivery & Installation (Clauses 4.1 & 4.3):** Domestic supply within **60 days** of PO (imported 120 days) at PO-designated Haryana hospital destinations; installation/commissioning within **15 days** beyond supply period; LD 2.5%–10.0% per week.
   - **Rate-Contract Validity & Extension Rules (Clause 4.8):** Standard **2-year** RC validity (`729–730` days), extendable by mutual consent up to **+6 months** by MD HMSCL and a further **+6 months** by ACS Health; a newly finalized RC overrides any extended RC.
   - **Quantities:** Rate contracts carry **no guaranteed fixed order quantity** in the public catalogue (ordered via subsequent call-off POs; Performance Security is 3% of 2-year estimated purchases per Clause 4.9(h)).
4. **Live Open-Tender Check Across All Three Official Venues (`2026-12-06`):**
   - `hmscl.org.in/Page.aspx?slug=equipment-tenders` (active & `status=all`): **`0 tender(s) found`**; `/Page.aspx?slug=archives`: **`0 historical record(s)`**; `/Notices.aspx`: `0` PDFs.
   - `bidplus.gem.gov.in` (`deep:gem-buyer-hmscl:cap8:1`): **`reported=0, notices=0`** active HMSCL bids on GeM.
   - `etenders.hry.nic.in`: **`REDIRECT_DISALLOWED` (`HTTP 302 Announcement.html`)** — NIC emergency maintenance. Historical PostgreSQL `haryana-etenders` observations (`23–26 Nov 2026`) confirm HMSCL's exact underlying e-tender format (`3/3-HMSCL-680-H/Tend. /2026-27`, `693-H`, `710-H`, `748-H`, `771-FD`, `772-FD` — none matched the 5 RC tender codes below).

### 9.2 Evidence Reconciliation for All 7 Tracked-Equipment HMSCL Rate-Contract Entries (`5` Underlying Original Tenders)

| Underlying Tender Code & Parsed Ref | Catalogue Sr # & RC Number | Equipment & Category | Vendor & Rate (INR excl. GST) | Validity Window (`duration_days`) | Quantities & Delivery | Amendments / Parallel RC Relationship | Separate Open Tender? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **`HMSCL-380-H`**<br>`3/3-HMSCL-380-H/Tend./2025-26` (orig.) & `.../2026-27` (update) | **Sr 51:** `3/3-RC-HMSCL-380-H/Tend./2025-26/1411-1412`<br>**Sr 2:** `3/3-RC-HMSCL-380-H/TEND./2026-27/9905-9906` | `NEONATAL VENTILATOR`<br>(`VENTILATORS`) | SRI SRI ENTERPRISES<br>₹34,64,601.77 (Sr 51) → ₹34,64,601 (Sr 2) | Sr 51: `2025-05-27..2027-05-26` (`729 d`)<br>Sr 2: `2026-07-24..2027-05-26` (`306 d`) | Call-off RC (no fixed qty in catalogue); statewide Haryana delivery (Clause 4.9(f), 60/120d PO) | **Coterminous FY26-27 RC addendum/update:** Sr 2 shares identical underlying tender `HMSCL-380-H`, vendor, and `2027-05-26` expiry with Sr 51 (rate rounded `-.77`). | **No** (`is_open_tender=False`; `0` on HMSCL/GeM; Haryana eTenders in NIC maintenance) |
| **`HMSCL-406-H`**<br>`3/3-HMSCL-406-H/Tend./2025-26` | **Sr 43:** `3/3-RC-HMSCL-406-H/Tend./2025-26/4247` | `AUTOMATED EXTERNAL DEFIBRILLATOR`<br>(`DEFIBRILLATORS`) | Adiaarj Technologies Pvt. Ltd.<br>₹86,000 | `2025-11-10..2027-11-09` (`729 d`, 2-yr RC) | Call-off RC (no fixed qty); anywhere in Haryana (60d PO) | Single awarded RC observed; no amended/revised RC row in catalogue. | **No** (`is_open_tender=False`; `0` on HMSCL/GeM; Haryana eTenders down) |
| **`HMSCL-440-H`**<br>`3/3-HMSCL-440-H/Tend./2025-26` | **Sr 22:** `3/3-RC-HMSCL-440-H/Tend./2025-26/7240`<br>**Sr 28:** `3/3-RC-HMSCL-440-H/Tend./2025-26/7236-37` | `HIGH FREQUENCY MOBILE C-ARM WITH FLAT PANEL DETECTOR SYSTEM`<br>(`C_ARM`) | **Dual-vendor parallel RC:**<br>Prognosys Medical Systems Pvt. Ltd. (₹23,00,000)<br>Allengers Medical Systems Ltd. (₹23,00,000) | Both `2026-03-25..2028-03-24` (`730 d`, 2-yr RC) | Call-off RC (no fixed qty); anywhere in Haryana (60d/120d PO) | **Parallel rate contract:** two vendors matched identical L1 rate (₹23,00,000) under one underlying tender `HMSCL-440-H` with consecutive dispatch memos `7236-37` & `7240`. | **No** (`is_open_tender=False`; `0` on HMSCL/GeM; Haryana eTenders down) |
| **`HMSCL-472-H`**<br>`3/3-HMSCL-472-H/Tend./2025-26` | **Sr 7:** `3/3-RC-HMSCL-472-H/Tend./2025-26/10699-10700` | `BI-PHASIC DEFIBRILLATOR`<br>(`DEFIBRILLATORS`) | Adiaarj Technologies Pvt. Ltd.<br>₹5,08,000 | `2026-09-22..2028-09-21` (`730 d`, 2-yr RC) | Call-off RC (no fixed qty; public tender index notes ~₹7.7 Cr est. RC tender); anywhere in Haryana | Single active 2-year RC awarded `22 Sep 2026`; no amendment row observed. | **No** (`is_open_tender=False`; `0` on HMSCL/GeM; Haryana eTenders down) |
| **`HMSCL-494-H`**<br>`3/3-HMSCL-494-H/Tend./2025-26` | **Sr 8:** `3/3-RC-HMSCL-494-H/Tend./2025-26/10686-10687` | `SYRINGE INFUSION PUMP`<br>(`INFUSION_PUMPS`) | Falcon Biotech Pvt. Ltd.<br>₹43,000 | `2026-09-22..2028-09-20` (`729 d`, 2-yr RC) | Call-off RC (no fixed qty); anywhere in Haryana (60d PO) | Single active 2-year RC awarded `22 Sep 2026`; no amendment row observed. | **No** (`is_open_tender=False`; `0` on HMSCL/GeM; Haryana eTenders down) |

*Note on Original Bid Documents:* Because `etenders.hry.nic.in` is in upstream NIC maintenance (`HTTP 302 Announcement.html`) and `hmscl.org.in` hosts `0` archived/active tender PDFs, original NIT/BOQ PDFs for `HMSCL-380-H` / `406-H` / `440-H` / `472-H` / `494-H` cannot be retrieved directly from official portals until `etenders.hry.nic.in` restores service. No third-party aggregator data is treated as official evidence.

---

## Section 10: Complete Feasibility Audit of All Non-Fully-Validated Sources (`19` `manual_only`, `19` `automated_partial`*, `15` `permission_required`, + `1` `temporarily_unavailable`)

*\*Note: During Phase 13 (`2026-12-06 ~12:55 IST`), `p13-audit-fixes` pinned `punjab-eproc` and `uttarakhand-etenders` to `automated_partial` (reflecting GePNIC 2X search CAPTCHA), moving `automated_partial` from `17 → 19` (`automated_validated` `11 → 9`). All `19 + 19 + 15 + 1 = 54` sources are audited with exact closure below; zero additional legitimately permitted unautomated public endpoints were found beyond our HITES bounded archive-search upgrade in Section 8.1.*

### 10.1 All 19 `manual_only` Sources — Evidence-Backed Closure

| # | Source Key | Authority | Live Probed Evidence (6 Dec 2026 IST) | Additional Permitted Endpoint/Feed? | Closure & Honest Route |
| ---: | --- | --- | --- | :---: | --- |
| 1 | `defence-eproc` | Defence eProcurement | `defproc.gov.in/robots.txt` `ROBOTS_UNVERIFIED` + CAPTCHA-gated search (`04:10 IST`) | No | Retain `manual_only`; AFMS/Defence GeM bids captured via GeM `buyer-afms` & category queries. |
| 2 | `ireps` | Indian Railways eProcurement | `ireps.gov.in/robots.txt` `ROBOTS_DISALLOWED` (`04:10 IST`) | No | Retain `manual_only` (strictly obey `robots.txt`); GeM captures Railway bids posted on GeM. |
| 3 | `pgimer-chandigarh` | PGIMER Chandigarh | `pgimer.edu.in` 446 B frame stub + hyperlink/reproduction approval; CPPP org search CAPTCHA (`04:09 IST`) | No | Retain `manual_only`; GeM captures PGIMER bids (`2` live `verified_active`). |
| 4 | `gmc-amritsar` | GMC Amritsar | `gmc.edu.in/notices` Wix JS page (`997 KB`), `wix:document://` mixed academic/recruitment + 2 consumables NIQs (`04:09 IST`) | No | Retain `manual_only`; monitor via `punjab-eproc` (DMER → GMC Amritsar) & GeM. |
| 5 | `phsc` | Punjab Health Systems Corp. | `phsc.punjab.gov.in/robots.txt` `SSLError` re-confirmed `12:47 IST`; GePNIC 2X org search CAPTCHA | No | Retain `manual_only`; monitor via `punjab-eproc` `latest-home` + GeM `buyer-phsc`. |
| 6 | `punjab-health` | Health & Family Welfare Punjab | `health.punjab.gov.in/robots.txt` declares `Crawl-delay: 10` (`ROBOTS_UNVERIFIED`, `04:09 IST`) | No | Retain `manual_only`; monitor via `punjab-eproc` & GeM. |
| 7 | `bbmb-nangal` | BBMB Hospital, Nangal | `bbmb.gov.in/robots.txt` `HTTP 302 → error.htm` (`ROBOTS_UNVERIFIED`, re-confirmed `12:47 IST`) | No | Retain `manual_only`; live GeM retrieval proven (`GEM/2026/B/8216457`, `verified_active`). |
| 8 | `slbsgmch-nerchowk` | SLBSGMCH Nerchowk | `slbsgmchmandi.com/robots.txt` `TLS_VERIFICATION_FAILED` re-confirmed `12:47 IST` | No | Retain `manual_only`; monitor via `hp-etenders` (DMER) & GeM. |
| 9 | `gmc-hamirpur` | Dr. RKGMC Hamirpur | `rgmchamirpur.org/robots.txt` `HTTP 302 → index.php` (`ROBOTS_UNVERIFIED`, re-confirmed `12:47 IST`) | No | Retain `manual_only`; monitor via `hp-etenders` & GeM. |
| 10 | `nhm-himachal` | NHM Himachal Pradesh | `nhm.hp.gov.in/robots.txt` `HTTP 403 ACCESS_DENIED` re-confirmed `12:47 IST` | No | Retain `manual_only`; monitor via `hp-etenders` & GeM. |
| 11 | `himachal-district-hospitals` | HP Govt District Hospitals | `dduzhshimla.hp.gov.in/robots.txt` `HTTP 403 ACCESS_DENIED` re-confirmed `12:47 IST`; no statewide register | No | Retain `manual_only`; monitor via `hp-etenders` & HLL HP packages (`8315522`). |
| 12 | `hmscl` | HMSCL Haryana | `hmscl.org.in` open tenders (`equipment-tenders`, `Notices.aspx`, `archives`) all return `0` records (`12:45 IST`); approved RC catalogue (`58` rows) is strictly non-tender (`hmscl_catalogue.py`) | Reference RC only (non-tender) | Retain `manual_only` for open tenders; RC catalogue tracked read-only with `is_open_tender=False`. |
| 13 | `mamc-agroha` | MAMC Agroha | `mamc.edu.in/robots.txt` `HTTP 403 ACCESS_DENIED` re-confirmed `12:47 IST` | No | Retain `manual_only`; monitor via `haryana-etenders` & GeM. |
| 14 | `bps-gmc` | BPS GMC Khanpur | `bpsgmckhanpur.ac.in` ASP.NET JS postbacks (`news-details.aspx`), no direct PDFs; Tender links to Haryana eProc (`04:09 IST`) | No | Retain `manual_only`; monitor via `haryana-etenders` & GeM. |
| 15 | `hnbumu` | HNBUMU Dehradun | `hnbumu.ac.in/tenders.html` hosts only Act/minutes/newsletters (`0` tenders, `04:10 IST`) | No | Retain `manual_only`; active org confirmed in `uktenders.gov.in` GePNIC 2X (CAPTCHA search). |
| 16 | `gmc-kathua` | GMC Kathua | `gmckathua.in/tenders.php` renders "Committees" + 1 undated GeM link (`04:10 IST`) | No | Retain `manual_only`; monitor via `jk-etenders`, JKMSCL, & GeM. |
| 17 | `gmc-baramulla` | GMC Baramulla | `gmcbaramulla.ac.in/notifications` Next.js client-side shell (`0` static tender rows/PDFs, `04:10 IST`) | No | Retain `manual_only`; monitor via `jk-etenders` & GeM. |
| 18 | `gmc-doda` | GMC Doda | `gmcdoda.in` DNS `gaierror` re-confirmed `12:47 IST` | No | Retain `manual_only`; monitor via `jk-etenders` & GeM. |
| 19 | `jk-district-hospitals` | J&K Govt District Hospitals | No standalone district portal; DH Kulgam/others publish via `jk-etenders` (currently NIC maintenance) & JKMSCL | No | Retain `manual_only`; monitor via `jk-etenders` & JKMSCL. |

### 10.2 All 19 `automated_partial` Sources (Original 17 + 2 Newly Pinned GePNIC 2X Portals) — Pagination/Endpoint Closure

| # | Source Key | Current Automated Scope | Live / Code Feasibility Check (6 Dec 2026) | Why Partial / Upgrade Applied |
| ---: | --- | --- | --- | --- |
| 1 | `gem` | Keyword, regional consignee, buyer-watchlist, & generic BOQ pagination (`267` cand, `12` VA) | Live public search + status/corrigendum check | Public search caps deep pages and requires separate PDF/corrigendum verification (`auto_verify`). |
| 2 | `cppp` | Rolling + Closing Today + org filters | `REDIRECT_DISALLOWED` (`Announcement.html` maintenance) | Upstream NIC maintenance; full search/docs are CAPTCHA-gated. |
| 3 | `cppp-epublish` | Rolling + Closing Today | `REDIRECT_DISALLOWED` (`Announcement.html` maintenance) | Upstream NIC maintenance; wider search CAPTCHA-gated. |
| 4 | `chandigarh-etenders` | Rolling + Closing Today + 4 org filters | `REDIRECT_DISALLOWED` (`Announcement.html` maintenance) | Upstream NIC maintenance; wider search CAPTCHA-gated. |
| 5 | `hp-etenders` | Rolling + Closing Today/Week + org filters (`1` cand: `2026_GMCC_148679_1`) | `REDIRECT_DISALLOWED` (`Announcement.html` maintenance) | Upstream NIC maintenance; wider search CAPTCHA-gated. |
| 6 | `jk-etenders` | Rolling + Closing Today | `TIMEOUT` / `Announcement.html` maintenance | Upstream NIC maintenance; wider search CAPTCHA-gated. |
| 7 | `haryana-etenders` | Rolling + Closing Today/Week (`168` obs incl. 6 HMSCL) | `REDIRECT_DISALLOWED` (`Announcement.html` maintenance, re-confirmed `12:46 IST`) | Upstream NIC maintenance; wider search CAPTCHA-gated. |
| 8 | `punjab-eproc` *(newly pinned)* | GePNIC 2X public `get-home-page-active-tenders` (`20` rolling notices, `138` obs) | Live `OK` on `latest-home`; org/date search returns `HTTP 400` `CAPTCHA_REQUIRED` | Correctly pinned `automated_partial` — no unauthenticated pagination/search API exists without CAPTCHA. |
| 9 | `uttarakhand-etenders` *(newly pinned)* | GePNIC 2X public `get-home-page-active-tenders` (`20` rolling notices, `166` obs) | Live `OK` on `latest-home`; 371 active orgs visible, org/date search `CAPTCHA_REQUIRED` | Correctly pinned `automated_partial` — no unauthenticated org search without CAPTCHA. |
| 10 | `hll` | Pages 1–6 + dynamic follow-ups up to page 12 (`9` live pages, `8` cand, `1` VA `8315522`) | Live `OK` (`183` obs) | `/tender/archive` (1.74 MB unpaginated 6,271-link historical dump) & GeM site delivery schedules remain separate. |
| 11 | `hites` | Active JSON API (`55` rows) + **`plan_archive()` bounded target-region search & `HITES_MAX_CURRENT_PAGES=5` added in Phase 13** | Live `OK` (`current-tenders` `55` rows, `archive:jhajjar` `66` rows) | **Upgraded in Phase 13** with bounded pagination/archive discovery; NOA awards & GeM/CPPP consignee verification remain separate. |
| 12 | `icmr` | Pages 1–6 + dynamic follow-ups up to page 10 (`386` obs, `2` cand) | Re-checked `12:47 IST`: persistent upstream `HTTP 500` | Upstream server error today; older archive pages beyond page 10 remain manual. |
| 13 | `gmc-patiala` | Full single-page register (`94` rows, `191` obs) | Live `OK`; no pagination exists (full single-page table) | Portal displays stale `Active` status for elapsed tenders; verify via `punjab-eproc`. |
| 14 | `aims-mohali` | Full single-page register `/en/tenders/` (`23` rows, `22` PDFs) | Live `OK`; no pagination exists (single table) | Listed dates are publication dates, not verified closing deadlines; Punjab eProc/GeM separate. |
| 15 | `nhm-punjab` | Full Active + Closed single page (`24` rows, `63` links, `38` obs) | Live `OK`; no pagination exists | No structured closing dates on listing; verify via `punjab-eproc`. |
| 16 | `igmc-shimla` | Single-page `View All` table (`4` obs) | Intermittent `TIMEOUT` during Quick Scan; no pagination | Listing dates only; unlinked amendments & HP eTenders org search remain manual. |
| 17 | `rpgmc-tanda` | Full single-page table `/tenders/` (`49` rows, `29` PDFs) | Live `OK` (`49` obs, ~15s host latency); no pagination | Publication dates only; HP eTenders & GeM separate. |
| 18 | `aimss` | Full single-page `.tender-card` register (`10` cards, `10` PDFs) | Live `OK` (`10` obs); no pagination | Cards omit closing deadlines; HP eTenders & GeM separate. |
| 19 | `skims` | Imports p1–3, Purchase I p1–3, Purchase II p1–3, Bemina p1–2 (`234` obs, `1` linked `7610104`) | Live `OK` across 4 registers (43/22/28/16 historical pages) | Deeper historical archive pages (>p3) & `document_route` remain partial/manual. |

### 10.3 All 15 `permission_required` Sources + 1 `temporarily_unavailable` — Policy Closure

Every single `permission_required` authority has an explicit published copyright/reproduction/hyperlink approval restriction verified live; zero workarounds or policy bypasses are permitted. All 15 are monitored strictly via GeM / CPPP / state portals:

| # | Source Key | Authority | Exact Verified Restriction | Permissible Indirect Route |
| ---: | --- | --- | --- | --- |
| 1–5 | `esic`, `esic-punjab-chandigarh`, `esic-haryana`, `esic-baddi`, `esic-rudrapur` | ESIC Central & 4 Regional ESIC Scopes | `esic.gov.in/robots.txt` `301→302→/404` (`ROBOTS_UNVERIFIED`) + copyright reproduction permission clause | CPPP & GeM buyer queries (`ESIC`). |
| 6–7 | `aiims-central`, `aiims-nci-jhajjar` | AIIMS New Delhi & NCI-AIIMS Jhajjar | `aiims.edu` requires prior approval for reuse beyond download and inbound links | GeM (`8051265` VA), HITES (`HITESAdapter`), & CPPP. |
| 8 | `gmch-sector32` | GMCH Sector 32, Chandigarh | `gmch.gov.in/robots.txt` `HTTP 403` + institutional reproduction permission clause | GeM (`3` live `verified_active`) & `chandigarh-etenders`. |
| 9 | `pilbs-mohali` | PILBS Mohali | `pilbs.punjab.gov.in/en/terms-condition/copyright-policy/` requires prior email permission | `punjab-eproc` (GePNIC 2X org `#206`) & GeM. |
| 10 | `pgimer-satellites` | PGIMER Satellites (Sangrur/Una/Ferozepur) | `pgimer.edu.in` requires prior hyperlink/reproduction approval | CPPP & GeM (`PGIMER` / HITES `7418622`). |
| 11–12 | `hbch-punjab`, `tmc` | HBCH&RC New Chandigarh/Sangrur & TMC | `tmc.gov.in/TERMPOLI` strictly prohibits partial/full reproduction without TMC permission | CPPP & GeM (`Tata Memorial Centre`). |
| 13 | `aiims-bathinda` | AIIMS Bathinda | `aiimsbathinda.edu.in/WebsitePolicy.aspx` (*"Any other proposed use... subject to the approval of AIIMS"*) | GeM (`AIIMS Bathinda`), HLL, & CPPP. |
| 14 | `haryana-medical-education` | DMER Haryana | `dmer.haryana.gov.in` Copyright Policy requires permission (and lists only 5 expired 2025 TPQA/SI rows) | `haryana-etenders` & GeM (`8319460` VA). |
| 15 | `haryana-health` | Haryana Health Dept | `haryanahealth.gov.in` S3WaaS reproduction permission clause (`1` row) | `haryana-etenders` & GeM. |
| *(+1)* | `gmsh-sector16` *(temporarily_unavailable)* | GMSH Sector 16, Chandigarh | `chdpr.gov.in/robots.txt` returned **`HTTP 500`** again at `12:47 IST` (persistent since 28 Nov) | `chandigarh-etenders` & GeM (`chandigarh` consignee). |

---

## Section 11: Reconciliation of All 9 Mandatory Dedicated Institutional Scopes

| Scope | Institution | Watchlist & Matrix Status | Live Retrieval / DB Evidence (6 Dec 2026 `12:45 IST`) | Saved Docs & Verification State | Remaining Honest Gaps |
| :---: | --- | --- | --- | --- | --- |
| **A** | **PILBS Mohali** | `pilbs-mohali` (`buyer_watchlist.py`, `source_requirements.py` `permission_required`, `punjab-eproc` `#206`, `hll.py`) | Institutional site withheld (`copyright-policy`); GePNIC 2X confirmed PILBS org + `PILBS/2025/TENDER/0033` in probe; **`0`** DB tenders | `0` docs; Punjab/Mohali geography ready | Direct site `permission_required`; GePNIC 2X org search `CAPTCHA_REQUIRED`; no dedicated GeM buyer query yet. |
| **B** | **BBMB Nangal** | `bbmb-nangal` (`buyer_watchlist.py`, `source_requirements.py` `manual_only`, `delivery_geography.py` `Nangal Township` → Rupnagar Punjab) | `bbmb.gov.in/robots.txt` `302` (`12:47 IST`); **live GeM retrieval proven:** **`GEM/2026/B/8216457`** (`1` ICU Ventilator, `140124 Nangal Township`, closes `2026-12-10 09:00`) | **`2`** official PDFs; **`verified_active`** | Direct site `ROBOTS_UNVERIFIED`; CPPP in maintenance; no dedicated `bbmb` GeM buyer query. |
| **C** | **Northern Railway Firozpur** | Umbrella `indian-railways-ireps` + national `ireps` (`manual_only`); `Ferozepur` district in `delivery_geography.py` | `ireps.gov.in` `ROBOTS_DISALLOWED`; GeM captured 4 outside-target Railway Hospital bids (`0` Firozpur) | `0` Firozpur tenders/docs | `ireps.gov.in` disallowed; no dedicated `northern-railway-firozpur` watchlist row or `Firozpur` spelling alias alongside `Ferozepur`. |
| **D** | **Jalandhar Defence Medical Facilities** | Umbrella `afms` + national `defence-eproc` (`manual_only`); `gem.py` `buyer-afms`; `Jalandhar` Punjab in `delivery_geography.py` | `defproc.gov.in` `ROBOTS_UNVERIFIED`/CAPTCHA; **live GeM proven:** **`GEM/2026/B/8156522`** (Indian Army `***********JALANDHAR CITY`, closed `2 Dec`, `4` docs) + **`GEM/2026/B/8129042`** (AFMS `46` Transport Ventilators Punjab+J&K, **`verified_active`**, closes `16 Dec`) | **`4`** docs on `8156522` (`expired`/`review`); **`2`** docs on `8129042` (`verified_active`) | GeM masks defence unit names (`***********JALANDHAR CITY`), preventing unit-level MH Jalandhar attribution without unmasked BOQ; `defproc` manual-only. |
| **E** | **Punjab District Hospitals** | `phsc` + `punjab-health-dmer` (`phsc`/`punjab-health` `manual_only`; `nhm-punjab` `automated_partial`; `punjab-eproc` `#200`/`#202`/`#203`; `gem.py` `punjab-health-systems` + `buyer-phsc`) | `nhm-punjab` live (`38` obs, `0` critical-care); `punjab-eproc` `138` obs incl. `2026_DHFW_174073_1` (`PHSC/Proc/RC/Ortho Implant/2026/47`, non-tracked); `phsc.punjab.gov.in` `SSLError` (`12:47 IST`); **`0`** Punjab District/PHSC canonical tenders | `0` tenders/docs (all 23 Punjab districts ready; PHSC ventilator vs monitor isolation regression-tested) | `phsc.punjab.gov.in` TLS failure; `health.punjab.gov.in` `Crawl-delay: 10`; GePNIC 2X org search CAPTCHA. |
| **F** | **Chandigarh Health Department** | `chandigarh-health`, `gmsh-16` (`temporarily_unavailable`), `gmch-32` (`permission_required`); `chandigarh-etenders` `#200–203`; GeM `chandigarh` & `gmch-chandigarh` | `etenders.chd.nic.in` NIC maintenance; `chdpr.gov.in` `HTTP 500` (`12:47 IST`); `gmch.gov.in` `403`; **GeM live proven:** `7` Chandigarh tenders (`5` GMCH-32 + `2` PGIMER; **`0`** DHS/GMSH-16) | **`18`** docs across `7` Chandigarh bids (**`5` `verified_active`**) | `chdpr.gov.in` persistent `HTTP 500`; `etenders.chd.nic.in` maintenance; `0` DHS/GMSH-16 bids observed on GeM. |
| **G** | **MAMC Agroha** | `mamc-agroha` (`buyer_watchlist.py`, `source_requirements.py` `manual_only`, `hll.py`) | `mamc.edu.in/robots.txt` `HTTP 403` (`12:47 IST`); `etenders.hry.nic.in` maintenance; **`0`** DB tenders | `0` docs (`Hisar`/`Haryana` verified in `delivery_geography.py`) | `mamc.edu.in` `403`; Haryana eTenders down; standalone `Agroha`/`125047` not yet mapped if `Hisar`/`Haryana` omitted. |
| **H** | **AIIMS Kichha** | Embedded in `aiims-rishikesh` (`listing_satellite="aiims-kichha"`, `delivery_geography.py` `263148` Udham Singh Nagar Uttarakhand, `automated_validated`) | Live `aiims-rishikesh` (`426` obs) + GeM: **`3` canonical Kichha tenders** (`GEM/2026/B/8005002` `109` Syringe Pumps closes `7 Dec 11:00`, `7674064` `5` Defib, `8015198` `1` C-Arm) + `1` excluded mirror | **`8`** canonical docs (+`6` on excluded mirror); `8005002` held honestly in `buyer_clarification` (material GeM `C3` amendment) | No standalone website (publishes via Rishikesh + GeM); `8005002` awaits official buyer clarification on Clauses 5/7/16. |
| **I** | **HNB Base Hospital** | Alias in `gmc-srinagar-garhwal` (`shared_publication` with `uttarakhand-etenders` `#207`) + `hnbumu` (`manual_only` `#211`); `246174` & `Srinagar Garhwal` disambiguated from J&K | `vcsggmc.org` DNS `gaierror`; `vcsgsrinagar.org` `0` PDFs (defers to `uktenders.gov.in`); GePNIC 2X org search CAPTCHA; **`0`** HNB tenders (`4` Kotdwar Base Hospital obs are strictly distinct) | `0` docs; `246174` / `Srinagar Garhwal` → Uttarakhand Pauri Garhwal verified | Institutional site has `0` PDFs; GePNIC 2X org search CAPTCHA; no dedicated GeM buyer query. |

---

## Section 12: Full Six-Region Workstream Reconciliation (Live PostgreSQL State `2026-12-06 ~12:45 IST`)

Total non-excluded canonical corpus: **`303`** tenders (`304` incl. `1` excluded Rishikesh mirror), **`234`** confirmed equipment, **`39`** confirmed target-region, **`13`** unique live **`verified_active`** tenders across **all 6 target regions** (`14` region-tender links because `GEM/2026/B/8129042` delivers to both Punjab and J&K).

| Region | Target-Region Tenders | Confirmed | Live `verified_active` | Official Docs Linked | Live `verified_active` Tenders & Key Workstream Reconciliation |
| --- | ---: | ---: | ---: | ---: | --- |
| **1. Punjab** | **7** | **2** | **2** | **20** | **VA (`2`):** `GEM/2026/B/8216457` (BBMB Nangal `1` ICU Ventilator, closes `10 Dec`), `GEM/2026/B/8129042` (AFMS `46` Transport Ventilators, multi-state Punjab+J&K, closes `16 Dec`). **5 review/expired:** Indian Army Jalandhar (`8156522`), Bathinda/Patiala/Gurdaspur. **Institutional adapters:** `aims-mohali` (`23` obs), `gmc-patiala` (`191` obs), `nhm-punjab` (`38` obs), `punjab-eproc` GePNIC 2X (`138` obs). **PHSC ventilator/monitor docs:** `0` live PHSC critical-care tenders/documents in DB (`1` historical non-tracked Ortho Implant notice `2026_DHFW_174073_1`); distinct PHSC ventilator vs monitor isolation verified in regression fixtures (`test_master_regression_cases.py`); `phsc.punjab.gov.in` remains `SSLError`. |
| **2. Haryana** | **3** | **3** | **3** | **4** | **VA (`3`):** `GEM/2026/B/8033864` (PGIMS Rohtak `10` Multipara Monitors, extended to `9 Dec 09:00`), `GEM/2026/B/8051265` (HITES NCI-AIIMS Jhajjar `40` Volumetric Infusion Pumps, closes `17 Dec 15:00`), `GEM/2026/B/8319460` (DMER/PGIMS Rohtak `10` Syringe Infusion Pumps, closes `26 Dec 16:00`). **Institutional adapters:** `uhsr-rohtak` (`6` obs), `kcgmc-karnal` (`195` obs), `shkm-gmc` (`36` obs, shared `gmc-narnaul`), `haryana-etenders` (`168` obs, currently NIC maintenance). **HMSCL:** `58/58` approved rate contracts (`7` tracked / `5` underlying tenders) strictly isolated as `rate_contract` (`is_open_tender=False`); `0` open HMSCL tenders live. **HITES Jhajjar historical:** Group `1061` (16 GeM bids) & Equip-III (`2026_HITE_290734_3` 15 monitors, `_4` 10 ventilators) fully reconciled. |
| **3. Jammu & Kashmir** | **17** | **15** | **2** | **43** | **VA (`2`):** `GEM/2026/B/8303377` (RARI Jammu `1` Patient Monitor, closes `12 Dec`), `GEM/2026/B/8129042` (AFMS `46` Ventilators, multi-state Punjab+J&K, closes `16 Dec`). **Open / held J&K bids:** `GEM/2026/B/8275287` (AIIMS Jammu `10` Ventilators, `17 Dec`), `8289539` (`35` Pumps, `14 Dec`), `8249367` (`21` Monitors, `11 Dec`), `8064986` (AIIMS Vijaypur `30` Defibrillators, `9 Dec`, material amendment hold). **JKMSCL lots (`4` separate canonical tenders, `100%` original PDFs saved):** `JKMSCL/Criticalcare/2025-26/New/02` (`200` monitors, `monitor.pdf` `1.27 MB`), `New/03` (`300` pumps, `infsbd.pdf` `1.25 MB`), `New/06` (`100` ventilators, `vansbd.pdf` `1.23 MB`) — all Bemina Srinagar `190018` warehouse; plus `NIT/JKMSCL/M&E/2026/689` (`sbd24042026.pdf` `1.77 MB`, rate contract `qty=None`, Defib + Monitor). **SKIMS originals (`234` obs across 4 registers):** `GEM/2026/B/7610104` (`25` Mid-End Ventilators, `190011 Skims Soura`, `1` official GeM PDF saved, status **`cancelled`** corroborated by SKIMS Imports article `10719` cancellation notice + `10593` pre-bid notice; SKIMS spare-parts `10580` and Bemina PAC accessories `10671` properly excluded from canonical equipment). **AIIMS Jammu:** `204` obs (`12` linked tenders; `8` legacy filename-ID rows handled by `p13-aiims-jammu-evidence`). |
| **4. Chandigarh** | **7** | **7** | **5** | **18** | **VA (`5`):** GMCH-32 `GEM/2026/B/8280209` (`8` Ventilators, `7 Dec`), `8285478` (`20` Monitors, `8 Dec`), `8287946` (`1` C-Arm, `9 Dec`); PGIMER `GEM/2026/B/8270154` (C-Arm, `9 Dec`), `8267858` (Defibrillators, `11 Dec`). **2 historical GMCH-32:** `8258438` (`20` Monitors, `4 Dec`), `8245828` (`100` Pumps, `26 Nov`). **Geography guard:** UT Chandigarh (`160012`/`160031`) strictly separated from New Chandigarh/Mullanpur (`punjab`). `etenders.chd.nic.in` down (NIC maintenance); `chdpr.gov.in` `HTTP 500`. |
| **5. Himachal Pradesh** | **8** | **5** | **1** | **26** | **VA (`1`):** `hll` `GEM/2026/B/8315522` (HLL HP Medical Equipment Package, closes `9 Dec 17:00`, exact **`9` confirmed lines / `164` qualifying devices** across KNH Shimla, CH Sunder Nagar, RH Una, CH Nurpur; `6` Central Monitoring Systems excluded; `4` official docs saved). **Historical / review (`7`):** `aiims-bilaspur` (`5` tenders incl. `7610134` restricted corrigendum hold `7` monitors, `8049724` `43` pumps, `7060078` `1` ventilator), `gem` `8096375` (`1` defib), `hll` `HLL/CMO/HCD/NE-MGPS/HP/26-27`, plus `hp-etenders` `2026_GMCC_148679_1` (GMC Chamba, `external_blocked`, unverified delivery). **Institutional adapters:** `aiims-bilaspur` (`327` obs), `aimss` (`10` obs), `rpgmc-tanda` (`49` obs), `gmc-chamba` (`14` obs), `igmc-shimla` (`4` obs). |
| **6. Uttarakhand** | **8** | **8** | **1** | **19** | **VA (`1`):** `GEM/2026/B/8346503` (DG Health & Family Welfare Dehradun `248001`, `26` Multipara Monitors, closes `18 Dec 14:00`). **2 open bids honestly held out of VA:** `GEM/2026/B/8005002` (AIIMS Kichha `263148`, `109` Syringe Pumps, closes `7 Dec 11:00`, `buyer_clarification` on GeM `C3` material amendment) & `GEM/2026/B/7925826` (AIIMS Rishikesh `249203`, `22` Monitors, closes `22 Dec 17:00`, material amendment + Rishikesh date conflict). **5 historical AIIMS Rishikesh/Kichha bids:** `7863818`, `8015198`, `7674064`, `7606056`, `7461682`. **Institutional / NIC:** `aiims-rishikesh` (`426` obs), `uttarakhand-etenders` GePNIC 2X (`166` obs, org search CAPTCHA). |

---

## Verification Evidence

1. **Changed / Created Files (Strict Ownership):**
   - [`backend/critical_app/adapters/hmscl_catalogue.py`](../backend/critical_app/adapters/hmscl_catalogue.py) — Added `UnderlyingTenderRef`, `parse_underlying_tender_ref()` (`58/58` live HMSCL RC numbers parsed), `build_validity_window()`, `group_by_underlying_tender()`, and `underlying_tender_ref` / `validity_window` serialization while strictly preserving `is_open_tender=False`.
   - [`backend/critical_app/adapters/regional_institutions.py`](../backend/critical_app/adapters/regional_institutions.py) — Added bounded HITES current-tender pagination (`HITES_MAX_CURRENT_PAGES = 5`, `hites_pagination_followups()`, `hites_is_repeated_page()`), bounded target-region archive discovery (`plan_archive()`, newest-first archive enrichment, `listing_archive` / `archive_wrapper_closing_unverified` flags, empty-search tolerance), and `classify_hites_attachment()` supporting-doc role classification.
   - [`backend/tests/test_phase13_hites_hmscl_scopes.py`](../backend/tests/test_phase13_hites_hmscl_scopes.py) — New Phase 13 test suite (`7` tests).
   - [`docs/phase13-hites-hmscl-regional.md`](phase13-hites-hmscl-regional.md) — This report.
2. **Targeted Pytest Execution (`criticalcare_test`):**
   ```bash
   cd /Users/harshkhurdi/Documents/critical-app/backend && \
   env -u LC_ALL -u LANG LC_ALL=C \
     PGHOST=/Users/harshkhurdi/Documents/critical-app/.runtime/pg-socket \
     PGPORT=55432 PGUSER=criticalcare \
     TEST_DATABASE_URL=postgresql+psycopg:///criticalcare_test \
     .venv/bin/python -m pytest -q \
       tests/test_phase13_hites_hmscl_scopes.py \
       tests/test_regional_expansion.py \
       tests/test_master_regression_cases.py
   ```
   - **Result:** **`24 passed, 0 failed`** (`1.55s`).
3. **Live Read-Only Checks (`2026-12-06 ~12:43–12:52 IST`):**
   - `fetch_hmscl_catalogue()` → `3/3` pages, `58/58` entries, **`58/58` `underlying_tender_ref` parsed**, exact `7` tracked matches collapsing into `5` underlying tenders, `is_open_tender=False`.
   - `HITES_ADAPTER.fetch(current-tenders)` → `55` live active rows (`4` enriched); `HITES_ADAPTER.fetch(archive:jhajjar)` → `66` archived rows (`12` enriched); `HITES_ADAPTER.fetch(archive:uttarakhand)` → `0` rows (clean).
