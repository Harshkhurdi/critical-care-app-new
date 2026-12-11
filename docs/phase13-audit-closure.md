# CriticalCare Tender Intelligence — Phase 13 Audit Remediation & Closure Ledger (Sections 4.1–4.6)

**Worker:** `p13-audit-fixes` (Gemini 4 Neon XHigh)  
**Date:** 6 December 2026 (`12:41–12:58 IST`)  
**Scope:** Phase 13 Sections 4.1–4.6 (closing every Phase 12 Final Audit defect and hygiene item in [`docs/phase12-final-audit.md`](phase12-final-audit.md)) and Section 19 regression tests  
**Workspace:** `/Users/harshkhurdi/Documents/critical-app`

---

## Executive Closure Matrix

| Section | Phase 12 Audit Finding | Owned Files Changed | Verification Evidence | Status |
| :---: | --- | --- | --- | :---: |
| **4.1** | HITES & institutional cross-source GeM deduplication + live reconciliation of 4 duplicate HITES rows | `backend/critical_app/adapters/listings.py`, live PG `criticalcare` | `GEM_DEDUP_SOURCES` expanded; all 4 HITES PDFs cryptographically verified byte-identical (SHA-256) to canonical GeM PDFs; 4 observations re-pointed & 4 duplicate rows excluded with `0` deletions (`external_blocked: 5 → 1`, `discovered: 303 → 299`) | **CLOSED** |
| **4.2** | HITES automatic document retrieval (`api.hllhites.com` missing from `document_route()`) | `backend/critical_app/auto_verify_sources.py` | Strict host-pinned HTTPS-only `hites_document_route()` added; live `retrieve_document()` fetched all 4 real `api.hllhites.com` official PDFs with `robots.txt` check, `%PDF-1.4` verification, and exact SHA-256 match | **CLOSED** |
| **4.3** | Non-PDF `MIME[kind]` `KeyError` hazard & magic-byte validation (`docx`, `doc`, `odt`, `zip`, `jpg`, `jpeg`, `png`) | `backend/critical_app/auto_verify_sources.py`, `backend/critical_app/attachments.py` | Expanded `MIME` + `ALLOWED_CONTENT_TYPES` + `validate_document_magic()`; eliminated all `KeyError` paths (`UNSUPPORTED_FORMAT`); tested across AIIMS Jammu and RPGMC Tanda routes | **CLOSED** |
| **4.4** | GePNIC 2X coverage status (`punjab-eproc`, `uttarakhand-etenders`) & `aiims-jammu` discovery method | `backend/critical_app/source_requirements.py`, `backend/critical_app/phase9_source_audit.json` | Both GePNIC 2X portals accurately classified `automated_partial` (`captcha_observed=True`; `automated_validated: 11 → 9`, `automated_partial: 17 → 19`); explicit `aiims-jammu` branch added in `discovery_methods()` | **CLOSED** |
| **4.5** | Migration `0038_phase12_new_sources.py` `downgrade()` FK crash & missing `aiims-jammu` revert | `backend/migrations/versions/0038_phase12_new_sources.py` | Hardened `downgrade()` guards deletes against all 6 referencing tables, preserves referenced rows as `manual_only`, reverts `aiims-jammu` → `disabled` and `rpgmc-tanda` → `manual_only`; validated `upgrade → downgrade → upgrade` on isolated `criticalcare_test` | **CLOSED** |
| **4.6** | Stale Wave-1 comment in `buyer_watchlist.py:966`, regression suite & audit closure ledger | `backend/critical_app/buyer_watchlist.py`, `backend/tests/test_phase13_audit_fixes.py`, `docs/phase13-audit-closure.md` | Stale note updated; **43** new Phase 13 tests passing; **83 passed** on brief-specified 6-file suite (`3.11s`) and **170 passed** on expanded 11-file regression suite (`12.51s`) | **CLOSED** |

---

## Detailed Item-by-Item Evidence

### 4.1 HITES & Institutional Cross-Source GeM Deduplication + Live PostgreSQL Reconciliation

#### Code Changes (`backend/critical_app/adapters/listings.py`)
- Introduced `GEM_DEDUP_SOURCES` containing `"gem"`, `"gem-global"`, `"aiims-bilaspur"`, `"aiims-jammu"`, `"hll"`, `"hites"`, `"icmr"`, `"skims"`, `"gmc-patiala"`, `"nhm-punjab"`, `"aims-mohali"`, `"aimss"`, `"rpgmc-tanda"`, `"uhsr-rohtak"`, `"shkm-gmc"`, and `"jkmscl"`.
- Updated `ListingAdapter.record_candidate()` so any supported publisher displaying an exact official `GEM/YYYY/B/<digits>` or `GEM/YYYY/R/<digits>` reference (`GEM_ISSUER_REFERENCE.fullmatch(candidate_ref)`) deduplicates onto the single canonical `gem:issuer-id:<REF>` record under PostgreSQL advisory transaction lock `hashtextextended(namespace, 101)`.
- Ordered canonical lookup by `(review_state <> 'excluded') DESC, (source_key = 'gem') DESC, (upper(verified_reference) = %s) DESC NULLS LAST, first_seen, id LIMIT 1` so live canonical `gem` records always take precedence over any historically excluded duplicate mirror row.
- Strictly preserved the anti-false-merge rule: notices without an exact official `GEM/YYYY/[BR]/<digits>` ID never merge on title similarity alone, and `aiims-rishikesh` continues linking only to existing canonical records without collapsing unverified Rishikesh mirrors.

#### Live PostgreSQL Reconciliation (`criticalcare` on `.runtime/pg-socket:55432`)
Before modifying any row, all 4 duplicate `hites` PDF URLs from Quick Scan `37712bf4-713d-4b3c-bac3-f4be7463c750` were fetched read-only via `retrieve_document()` and cryptographically compared against the retained GeM originals on the 4 canonical `gem` tenders:

| Official GeM ID | Duplicate `hites` UUID | Canonical `gem` UUID | Live `api.hllhites.com` PDF Size | Verified SHA-256 (100% Byte-Identical to GeM Original) | Observation Re-pointed | Audit Decision ID |
| --- | --- | --- | ---: | --- | :---: | :---: |
| `GEM/2026/B/8302151` | `f6e21f75-380c-4344-86ea-9916ec35f48b` | `68b403dd-e546-4576-8c56-2c3aabf1dbbd` | `153,975 B` | `cfb5da196c041a5535f8eb87e252a03021abd2bc7821d6e18f30f914ae398264` | `obs #24514` → `68b403dd` | `decision #2` |
| `GEM/2026/B/8302296` | `df8916c7-bb05-46ae-85ae-901b268f1acd` | `f8a2950e-37f8-46a2-96c4-7bf841a7edee` | `154,234 B` | `69f1c387bf8ef6090d1e6108ec2ede3469d9411a73e19405aba21965bb5917f3` | `obs #24513` → `f8a2950e` | `decision #3` |
| `GEM/2026/B/8302514` | `1393734c-105b-497f-bac6-7dd6e2658484` | `20674d5f-f0ee-4dc3-9b4a-a8fe1ca232b2` | `156,767 B` | `c8e618b4e1f4e9869c058637fc0b0e583bed4e31c71d62cb5abdc849dddb6411` | `obs #24512` → `20674d5f` | `decision #4` |
| `GEM/2026/B/8304209` | `e809f8bf-f22e-46ac-acd4-9959ad7aee8c` | `17918185-0c10-48d5-9e3e-f844723a0283` | `167,454 B` | `da0f4b47e5316f653c49917dde30fb7129bb93e4a5e5fbac6990854b14e0e291` | `obs #24510` → `17918185` | `decision #5` |

- **Zero deletions:** All `4` `source_observations` were re-pointed to the canonical `gem` UUIDs (`7,362 → 7,362` total `source_observations`); `0` `tender_documents` and `0` `verification_evidence` existed on the duplicate rows; all `4` historical `verification_jobs` (`#1735–#1738`), `verification_steps`, and `tender_items` remain intact on the excluded duplicate rows (following the exact `c8dc6aae` consolidation convention so canonical `gem` rows retain their clean `outside_target` AIIMS Guwahati verification history rather than inheriting a newer `UNSUPPORTED_ROUTE` job as `latest_job`).
- **Live post-reconciliation invariants verified:**
  - `tenders`: `304` total (`299` active corpus / `discovered`, `5` `excluded` = `c8dc6aae` + 4 HITES duplicates).
  - `overview.buckets`: `verified_active=13`, `external_blocked=1` *(down from `5`)*, `outside_target=155`, `human_review=22`, `buyer_clarification=1`, `awaiting_verification=10`, `likely_active=2`, `expired=82`, `reverse_auction=11`, `cancelled=1`, `non_qualifying=1`.
  - `document_files`: `585` protected originals (`423,415,057` bytes) intact.
  - `aiims-jammu`: `204` observations intact.
  - `GEM/2026/B/8315522`: `9` confirmed lines / `164` units intact.
  - `hites` in `read_source_requirements()`: still accurately reports `candidates=4, confirmed_equipment=4` via the re-pointed `source_observations`.

---

### 4.2 HITES Automatic Document Retrieval (`api.hllhites.com`)

- Added `hites_document_route()` in `backend/critical_app/auto_verify_sources.py` and wired it into `document_route()` for `HITES_HOSTS = frozenset({"api.hllhites.com", "hllhites.com"})`:
  - **HTTPS only:** rejects `http://` and any non-HTTPS scheme.
  - **Host-pinned:** rejects lookalikes (`api.hllhites.com.evil.invalid`), arbitrary subdomains (`sub.hllhites.com`), userinfo (`user@api.hllhites.com`), and explicit ports.
  - **Strict path & extension allowlist:** requires `/data/HITES/[^\\?#]{1,300}\.(pdf|xlsx?|docx?|zip)` with zero queries, zero fragments, zero double slashes, zero `.`/`..` traversal segments, zero percent-encoding smuggling (`%` after unquote), and zero non-printable/control characters.
  - **Retrieval safeguards (`retrieve_document()`):** enforces `check_robots(url, "https://api.hllhites.com/robots.txt")`, `NoRedirect` (3xx raises `REDIRECT_DISALLOWED`), `MAX_DOCUMENT_BYTES` (16 MiB cap), exact `Content-Type` allowlist + magic-byte verification, and SHA-256 content addressing in `auto_verify.py` / `document_files`.
- **Live Verification (`2026-12-06 ~12:51 IST`):** Executed `retrieve_document()` live against all 4 official `api.hllhites.com` PDFs (including `https://api.hllhites.com/data/HITES/2026/November/ContentDocs/TF_ID_1795263115301SOvyDxUjgf6fqfD/8304209.pdf`); all 4 passed `robots.txt`, returned `%PDF-1.4`, extracted exact GeM bid references (`GEM/2026/B/8302151`, `8302296`, `8302514`, `8304209`), and matched the canonical GeM SHA-256 hashes 100%, proving `UNSUPPORTED_ROUTE` is resolved.

---

### 4.3 Non-PDF MIME Handling (`auto_verify_sources.py` & `attachments.py`)

- Expanded `MIME` and added `ALLOWED_CONTENT_TYPES` and `validate_document_magic()` in `backend/critical_app/auto_verify_sources.py`, shared with `backend/critical_app/attachments.py`:
  - **`docx`:** `application/vnd.openxmlformats-officedocument.wordprocessingml.document` (+ `application/zip`), magic `PK\x03\x04`.
  - **`doc`:** `application/msword` (+ `application/vnd.ms-word`, `application/rtf`, `text/rtf`), magic `OLE2_MAGIC` (`\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1`) or `{\rtf`.
  - **`odt`:** `application/vnd.oasis.opendocument.text` (+ `application/zip`), magic `PK\x03\x04`.
  - **`zip`:** `application/zip` (+ `application/x-zip-compressed`, `multipart/x-zip`), magic `PK\x03\x04` or `PK\x05\x06`.
  - **`jpg` / `jpeg`:** `image/jpeg` (+ `image/pjpeg`), magic `\xff\xd8\xff`.
  - **`png`:** `image/png`, magic `\x89PNG\r\n\x1a\n`.
  - **`pdf`, `html`, `htm`, `csv`, `xlsx`, `xls`:** preserved with strict magic/NUL/HTML-markup validation.
- **Strict format separation & zero `KeyError` crashes:**
  - Serving `%PDF-` bytes under any non-PDF route or serving non-PDF bytes under a `.pdf` route raises `FetchError("UNEXPECTED_RESPONSE", ...)`.
  - Any unmapped/unsupported format raises `FetchError("UNSUPPORTED_FORMAT", ...)` instead of `KeyError` in both `retrieve_document()` and `attachments.retrieve_attachment()`.
  - `attachments.fail_attachment()` classifies `UNSUPPORTED_FORMAT` as `state="manual", outcome="requires_manual_review"` and `attachments.attachment_result()` surfaces `review_reason="unsupported_document_format"` cleanly for `doc`, `odt`, `zip`, `jpg`, `jpeg`, `png` and `UNSUPPORTED_FORMAT`.
- Verified across actual **AIIMS Jammu** (`www.aiimsjammu.edu.in/wp-content/uploads/...`) and **RPGMC Tanda** (`rpgmc.ac.in/wp-content/uploads/...`) attachment routes in `backend/tests/test_phase13_audit_fixes.py`.

---

### 4.4 GePNIC 2X Coverage Status & `aiims-jammu` Discovery Method

- Added `"punjab-eproc"` and `"uttarakhand-etenders"` entries to `backend/critical_app/phase9_source_audit.json` (`classification: "automated_partial"`, `checked_date: "2026-12-06"`) documenting automated GePNIC 2X homepage discovery vs. CAPTCHA-gated search, organisation, and closing endpoints.
- Updated `backend/critical_app/source_requirements.py`:
  - Added `GEPNIC2X_PARTIAL_PORTALS = frozenset(("punjab-eproc", "uttarakhand-etenders"))` and dynamic `"GePNIC 2X"` `scope_limit` detection so GePNIC 2X portals never over-report as `automated_validated` and accurately report `captcha_observed = True`.
  - Added explicit `aiims-jammu` branch to `discovery_methods()` returning `["AIIMS Jammu current tenders (/tenders-new/), all quotations (/all-quotations/), and open-tenders archive (/open-tenders/)"]`.
- Verified live read-only against `criticalcare`: `87` tracked authorities now report `automated_validated: 9`, `automated_partial: 19`, `manual_only: 19`, `shared_publication: 24`, `permission_required: 15`, `temporarily_unavailable: 1`, `no_relevant_route: 0`, `not_implemented: 0`, `user_disabled: 0`.

---

### 4.5 Migration `0038_phase12_new_sources.py` Safety

- Hardened `downgrade()` in `backend/migrations/versions/0038_phase12_new_sources.py`:
  1. Reverts `rpgmc-tanda` to `status = 'manual_only'`.
  2. Reverts `aiims-jammu` to `status = 'disabled'` cleanly.
  3. Deletes `hites`, `aims-mohali`, `aimss` only when `NOT EXISTS` in all 6 referencing tables (`tenders`, `source_observations`, `scan_sources`, `scan_events`, `scan_pages`, `scan_assistance`), and safely downgrades any referenced row to `status = 'manual_only'` without crashing or deleting any historical records.
- Validated full `upgrade → downgrade → upgrade` on isolated schemas in `criticalcare_test` (never on live `criticalcare`) for **both** clean unreferenced databases and FK-populated databases with rows across `tenders`, `source_observations`, `scan_sources`, `scan_events`, and `scan_pages`.

---

### 4.6 Stale Comment Cleanup & Regression Verification

- Updated `backend/critical_app/buyer_watchlist.py:966` (`aiims-vijaypur-jammu`) from the stale Wave-1 note (`"Institutional portal aiimsjammu.edu.in remains user-disabled..."`) to `"Public GeM discovery and dedicated robots-permitted institutional connector (aiimsjammu.edu.in) are both active."`.
- Created `backend/tests/test_phase13_audit_fixes.py` (**43** tests covering Sections 4.1–4.6).
- **Executed Pytest Verification (against `criticalcare_test` on `.runtime/pg-socket:55432`):**
  1. `tests/test_phase13_audit_fixes.py`: **`43 passed, 0 failed`** (`1.37s`).
  2. Brief-specified 6-file suite (`test_phase13_audit_fixes.py`, `test_sources_phase9.py`, `test_sources_phase10.py`, `test_sources_phase11.py`, `test_nic_and_aiims_jammu.py`, `test_regional_expansion.py`): **`83 passed, 0 failed`** (`3.11s`).
  3. Expanded 11-file suite (+ `test_attachments.py`, `test_auto_verify.py`, `test_phase5_regional_adapters.py`, `test_institutional_adapters.py`, `test_punjab_institutions.py`): **`170 passed, 0 failed`** (`12.51s`).

---

## Operational Note for Stage 2 Integration

- The live FastAPI (`127.0.0.1:8775`) and worker processes should be restarted in Stage 2 so the running runtime picks up the updated `listings.py`, `auto_verify_sources.py`, `attachments.py`, `source_requirements.py`, `phase9_source_audit.json`, and `buyer_watchlist.py` code prior to the live Comprehensive Deep Scan.
