# CriticalCare Tender Intelligence — Phase 12 Independent Final Audit

**Audit Date:** 6 December 2026 (`12:21–12:28 IST`)  
**Auditor:** `phase12-final-auditor` (Independent Read-Only Audit, AGENTS.md & Section 56)  
**Workspace:** `/Users/harshkhurdi/Documents/critical-app` (`git HEAD bea8207`, `main`)  
**Audit Method:** Direct read-only verification against live FastAPI (`http://127.0.0.1:8775`), Next.js (`http://127.0.0.1:3010`), PostgreSQL 18 (`.runtime/pg-socket:55432`, `default_transaction_read_only=on`), on-disk originals (`.runtime/documents`), read-only `pg_restore --data-only` diff of pre/post backups, static/in-memory Python checks, and Phase 12 documentation. Zero application files, database rows, migrations, or backups were modified.

---

## Overall Verdict: **PASS WITH CAVEATS**

Core data integrity, backup verifiability, historical preservation, verification strictness, loopback isolation, policy/robots/CAPTCHA compliance, safe ZIP guards, and HMSCL rate-contract isolation **all pass**. However, an unreserved `PASS` is withheld due to **three concrete Phase 12 integration defects** (most notably HITES cross-source GeM duplication paired with a missing `api.hllhites.com` auto-verify document route) and **five factual/editorial inaccuracies** in [`docs/phase12-completion-report.md`](phase12-completion-report.md). None of these compromise data safety, policy compliance, or existing verified functionality, and all have bounded fixes.

---

## 1. Live Runtime & Health Verification — **PASS** *(1 doc URL discrepancy)*

| Check | Expected | Observed Live Evidence | Result |
| --- | --- | --- | :---: |
| FastAPI direct health | Ready, `official-layout-16` | `GET http://127.0.0.1:8775/health` → `HTTP 200`, `status: "ready"`, `10/10` checks ready, `parser_version: "official-layout-16"`, `alembic_revision: "0038_phase12_new_sources"` | **PASS** |
| Next.js proxy health | Proxied `/backend/health` | `GET http://127.0.0.1:3010/backend/health` → `HTTP 200` (same `10/10` payload). *Note: `GET http://127.0.0.1:8775/backend/health` returns `404 Not Found` (contradicting completion report line 111).* | **PASS** *(doc note)* |
| PostgreSQL 18 & Alembic | `0038_phase12_new_sources` | `alembic_version.version_num = '0038_phase12_new_sources'`, PostgreSQL `18.6 (Homebrew)` on `.runtime/pg-socket:55432`, `38` tables | **PASS** |
| Scheduled scan policy | `local_scan_schedule = off` | `local_scan_schedule`: `frequency='off'`, `next_due_at=NULL`; `GET /scans/schedule`: `enabled: false`, `frequency: "off"` | **PASS** |
| Active worker heartbeat | Active worker | `scan_workers`: `9357b01a-3400-4a08-bc8f-fe5f9b7d1d18`, `seen_at` age `5s`; `/scans/schedule`: `worker_available: true`, `active_workers: 1` | **PASS** |
| Loopback binding & UI | `127.0.0.1:3010` & `8775` | `lsof`: `node` on `127.0.0.1:3010`, `python3.12` on `127.0.0.1:8775`; `GET http://127.0.0.1:3010/` → `HTTP 200` (`<title>CriticalCare Tender Intelligence</title>`); `/backend/{health,overview,storage,scans/schedule,coverage/sources}` all `200`; `web/proxy.ts` enforces localhost-only host header | **PASS** |

---

## 2. Data Integrity, Preservation & Verification Rigor — **PASS**

| Check | Expected | Observed Live / Read-Only Evidence | Result |
| --- | --- | --- | :---: |
| Canonical tender counts | `304` total / `303` non-excluded / `1` excluded | PostgreSQL `tenders`: `304` total, `303` non-excluded, `1` excluded (`c8dc6aae-7a2c-4072-bc47-419d35d12784`, `aiims-rishikesh` mirror of `GEM/2026/B/8005002`). Pre-vs-post backup diff: `299/299` pre-expansion IDs preserved (`0` deleted, `+5` added). | **PASS** |
| Protected originals & temp bytes | `585` files, `423,415,057` B, `0` temp B | PostgreSQL `document_files`: `585` rows, `423,415,057` B (`582/582` pre-expansion digests preserved + `3` added). On-disk `.runtime/documents`: exact `585` files, `423,415,057` B. `.runtime/downloads`: `0` files. `/storage`: `temporary_bytes: 0`, `browser_bytes: 0`, `warnings: []`. | **PASS** |
| Pre- & post-expansion backups | Exist on disk with valid SHA-256 | Both exist in `.runtime/backups/`, pass `pg_restore --list` (`260` TOC entries each), and match recorded sizes & SHA-256 hashes exactly: `criticalcare-20261205T223509Z-8e1f2694.dump` (`5,930,515` B, `dbd0a86b...1302a`) and `criticalcare-20261206T065007Z-79b0a20a.dump` (`6,163,232` B, `a9041dd8...65b55`). | **PASS** |
| AIIMS Jammu historical preservation | `88/88` preserved, `204` total | Pre-vs-post backup diff on `source_observations` (`source_key='aiims-jammu'`): **`88/88`** historical observation IDs preserved (`0` missing) + `116` new 6 Dec rows = exact **`204`** (`181` on `/tenders-new/`, `23` on `/all-quotations/`). | **PASS** |
| Zero fabricated data / intact verification gates | Zero synthetic records, no weakened standards | `0` non-HTTPS URLs, `0` localhost/example/mock URLs, `0` `confirmed` tenders lacking evidence, `0` `deadline_verified` without deadline, `628/628` `tender_documents` carry `provenance='official_retrieval'`. Protected invariant `GEM/2026/B/8315522`: exact `9` confirmed lines / `164` units. In-memory holdout benchmark (`test_holdout_benchmark.py`): `13/13` positive recall, `0/23` false positives at both listing and document stages. | **PASS** |

---

## 3. Coverage, Adapter Wiring & Live Quick Scan — **PASS WITH CAVEATS**

### Verified Passing Metrics
- **Adapter Registry (`backend/critical_app/adapters/__init__.py`):** Exact **`28`** unique registered adapters (`len(ADAPTERS) == 28`), including `aiims-jammu`, `hites`, `aims-mohali`, `aimss`, `rpgmc-tanda`, `punjab-eproc`, and `uttarakhand-etenders`.
- **PostgreSQL `sources` Table:** Exact **`46`** rows (`28` `partial`, `18` `manual_only`, `0` `disabled`).
- **Source Requirements Matrix (`backend/critical_app/source_requirements.py` & `/coverage/sources`):** Exact **`87`** tracked authorities: `automated_validated: 11`, `automated_partial: 17`, `manual_only: 19`, `shared_publication: 24`, `permission_required: 15`, `temporarily_unavailable: 1` (`gmsh-sector16`), `no_relevant_route: 0`, `not_implemented: 0`, `user_disabled: 0`.
- **Watchlist & NIC Filters:** `buyer_watchlist.WATCHLIST_BUYERS` = **`61`** entries (`78` non-excluded / `79` total tenders matched in `/overview`); `nic_organisations.ORGANISATIONS` = **`64`** buyer filters across `7` portals + **`20`** alias groups; rich `/tenders/search` verified live (`ventilator`: `97`, `syringe`: `41`, `HITES`: `12`, `Kichha`: `4`, `PGIMS`: `3`, `Rohtak`: `2`, `BBMB`: `1`).
- **Quick Scan `37712bf4-713d-4b3c-bac3-f4be7463c750` (`2026-12-06 12:15:16 → 12:17:19 IST`):** Executed across all `28` active adapters (`46` total sources incl. `18` `unavailable` manual-only):
  - **`19` completed live:** `aiims-jammu` (`2/2`, `7` cand), `hites` (`1/1`, `4` cand), `aims-mohali` (`1/1`, `0` cand, `23` obs), `aimss` (`1/1`, `0` cand, `10` obs), `rpgmc-tanda` (`1/1`, `0` cand, `49` obs), `punjab-eproc` (`1/1`, GePNIC 2X), `uttarakhand-etenders` (`1/1`, GePNIC 2X), plus `aiims-bilaspur` (`3/3`, `5` cand), `aiims-rishikesh` (`1/1`, `6` cand), `jkmscl` (`1/1`, `4` cand), `hll` (`1/1`, `3` cand), `gem-global` (`1/1`, `1` cand), `gmc-chamba`, `gmc-patiala`, `kcgmc-karnal`, `nhm-punjab`, `shkm-gmc`, `skims` (`3/3`), `uhsr-rohtak`.
  - **`9` failed externally (honestly reported):** `chandigarh-etenders`, `cppp`, `cppp-epublish`, `haryana-etenders`, `hp-etenders` (`REDIRECT_DISALLOWED` → `Announcement.html`); `igmc-shimla`, `jk-etenders` (`TIMEOUT`); `icmr` (`HTTP_ERROR`); `gem` (`NETWORK_ERROR`, `RemoteDisconnected`).
- **Live Verified Active Tenders Across All 6 Target Regions (`13` unique tenders):**
  - **Chandigarh (`5`):** `GEM/2026/B/8280209`, `8285478`, `8287946`, `8270154`, `8267858`.
  - **Haryana (`3`):** `GEM/2026/B/8033864` (live extension to `2026-12-09 09:00 IST` confirmed), `8051265`, `8319460`.
  - **Punjab (`2`):** `GEM/2026/B/8216457` (BBMB Nangal), `8129042` (multi-state AFMS Punjab + J&K).
  - **Jammu and Kashmir (`2`):** `GEM/2026/B/8303377`, `8129042` (multi-state).
  - **Himachal Pradesh (`1`):** `GEM/2026/B/8315522` (`hll`, `9` lines / `164` units).
  - **Uttarakhand (`1`):** `GEM/2026/B/8346503`.
- **Verification Queue:** `pending: 0`, `running: 0`, `failed: 0`, `complete: 113`, `partial: 1619`, `blocked: 6` (`4` `UNSUPPORTED_ROUTE` + `2` `INSTITUTION_EXCLUDED`), `anti_starvation_hours: 6`.

### Integration Caveats Identified (Functional Defects)
1. **HITES Cross-Source GeM Duplication + Missing Auto-Verify Document Route (Medium):**
   - `ListingAdapter.record_candidate()` (`backend/critical_app/adapters/listings.py:213`) only deduplicates canonical GeM issuer references for `{"gem", "gem-global", "aiims-bilaspur", "hll", "icmr", "skims"}`, omitting `"hites"` (and `"aims-mohali"`, `"aimss"`, `"rpgmc-tanda"`). Consequently, **4 of the 5 "new" tenders** created by Quick Scan `37712bf4` (`GEM/2026/B/8302151`, `8302296`, `8302514`, `8304209`) are **duplicate non-excluded canonical rows** (`identity_namespace='hites:<hash>'`) of 4 GeM bids already confirmed and resolved as `outside_target` under `source_key='gem'`. Only `1` tender from Quick Scan `37712bf4` (`hll` `GEM/2026/B/8351612`) was genuinely net-new.
   - Simultaneously, `"hites"` is included in `auto_verify_sources.AUTOMATIC_SOURCES` (so `/coverage/sources` reports `document_route: true`), **but `api.hllhites.com` has no handler in `auto_verify_sources.document_route()`** (`document_route("https://api.hllhites.com/data/HITES/test.pdf") is None`). All 4 HITES verification jobs (`#1735–#1738`) therefore blocked on `UNSUPPORTED_ROUTE` with `0` saved documents and account for `4` of the `5` live `external_blocked` items in `/overview`.
2. **Legacy AIIMS Jammu Tenders Hit `IDENTITY_MISMATCH` During Auto-Verify (Low–Medium):**
   - All `8` historical `aiims-jammu` canonical tenders (`first_seen = 2026-11-23`) use PDF filenames as `official_id` (e.g., `GeM-Bidding-10183834.pdf`), whereas the downloaded official GeM PDFs carry `GEM/2026/B/...` references. `auto_verify_evidence.persist_document()` strictly refuses to confirm on reference mismatch (`IDENTITY_MISMATCH`), saving `0` `tender_documents` (`primary_source_originals_saved: false`) and routing them to `human_review` (driving `human_review` from `12 → 22`). While this proves verification rigor was **not** weakened, those 8 legacy rows cannot complete automated verification without filename-to-GeM-ID reconciliation.
3. **Uncaught `KeyError` Hazard on Non-PDF Attachments in `auto_verify_sources.retrieve_document()` (Low):**
   - `document_route()` delegates to `aiims_jammu_document_route()` (permits `pdf, doc, docx, xls, xlsx, odt, zip, png, jpg, jpeg`) and `rpgmc_tanda_document()` (permits `pdf, doc, docx, jpg, jpeg`), returning `(url, ext)`. However, `retrieve_document()` indexes `MIME[kind]` where `MIME` only contains `{"pdf", "html", "htm", "csv", "xlsx", "xls"}`; any `docx`/`doc`/`odt`/`zip`/`jpg`/`png` primary link would raise `KeyError`.
4. **Minor Classification / Migration Hygiene Items (Low):**
   - `/coverage/sources` classifies `punjab-eproc` and `uttarakhand-etenders` as `automated_validated` (since Quick Scan completed `1/1` page and their audit JSONs do not pin `automated_partial`), even though GePNIC 2X search/closing/org endpoints are `CAPTCHA_REQUIRED` and `sources.status = 'partial'`.
   - `0038_phase12_new_sources.py` `downgrade()` omits reverting `aiims-jammu` and runs `DELETE FROM sources WHERE key IN ('hites', 'aims-mohali', 'aimss')`, which will fail on FK constraints once `source_observations`/`scan_sources` rows exist.
   - `buyer_watchlist.py:966` retains a stale Wave-1 comment (`"aiimsjammu.edu.in remains user-disabled"`), and `source_requirements.discovery_methods()` lacks a custom branch for `aiims-jammu`.

---

## 4. Policy & Security Compliance — **PASS**

- **Zero CAPTCHA / Auth / `robots.txt` Bypasses:** Codebase-wide inspection confirms zero CAPTCHA solvers, zero TLS bypasses (`verify=False`/`CERT_NONE`), and consistent `check_robots()` + `has_captcha()` enforcement across `public_http.py`, `nic_portal.py`, `nic_organisations.py`, `aiims_jammu.py`, `regional_institutions.py`, `hmscl_catalogue.py`, `auto_verify_sources.py`, and `attachments.py`. GePNIC 2X `HTTP 400` CAPTCHA errors are explicitly classified as `CAPTCHA_REQUIRED`; `Announcement.html` `302` redirects raise `REDIRECT_DISALLOWED`.
- **Zero Hosted AI Runtime Calls:** Static grep across `backend/critical_app/` and `web/app/` found zero references to OpenAI, Anthropic, Gemini/GenAI, Vertex AI, LiteLLM, HuggingFace, or external model endpoints.
- **Safe Read-Only ZIP Inspection (`document_extract.py` & `attachments.py`):** Verified in code and via direct in-memory tests against `extract_zip_archive()`: pure in-memory `ZipFile(io.BytesIO(blob), "r")` (no `extractall`), rejects path traversal (`../`), absolute paths, backslashes, NUL bytes, duplicate member paths, symlinks (`S_IFLNK`), member counts `> 64`, per-member uncompressed size `> 16 MiB`, streamed total uncompressed size `> 48 MiB`, and compression ratio `> 100x` (`>= 1 MiB`); blocks macro/script extensions (`.xlsm`, `.docm`, `vbaProject.bin`, etc.) and skips nested archives/encrypted members while setting `complete=False`. `attachments.py` limits automated retrieval to explicitly reviewed non-ZIP public MIME/magic-header routes and delegates extraction to `extract_document()` / `docx_findings()` / `doc_findings()`.
- **HMSCL Rate-Contract Catalogue Isolation (`hmscl_catalogue.py`):** `RateContractEntry.__post_init__` raises `ValueError` if `procurement_type != "rate_contract"` or `is_open_tender` is truthy; serializes `deadline: None`, `deadline_verified: False`, `is_open_tender: False`; `"hmscl"` is **not** in `ADAPTERS`; PostgreSQL has `sources.hmscl.status = 'manual_only'`, `0` `tenders`, and `0` `source_observations`.

---

## 5. Documentation & Test Claims Spot-Check — **PASS WITH CAVEATS**

### Verified Claims
- **Test Inventory:** `pytest -p no:cacheprovider --collect-only -q backend/tests` collected exact **`716`** backend tests; `web/tests/` contains exact **`13`** Playwright specs (`12` standard + `1` env-gated `CRITICALCARE_LIVE_SCAN` skip), matching the reported `12 passed, 1 skipped`.
- **Supporting Docs Accuracy:** `docs/phase12-nic-aiims-jammu.md`, `docs/phase12-regional-national-coverage.md`, `docs/phase12-docs-backlog-evidence.md`, `docs/phase12-hites-hmscl-cases.md`, `docs/phase12-nine-scopes-and-matrix.md`, `docs/phase12-workflow-ops.md`, and `docs/comprehensive-completion-progress.md` are thoroughly grounded in live evidence. (Note that Wave-1 docs dated `04:20–11:54 IST` intentionally reflect pre-restart `299`-tender / `user_disabled` snapshots prior to Wave-2 migration `0038` and Quick Scan `37712bf4`.)

### Discrepancies Found in `docs/phase12-completion-report.md`
1. **Wrong Nine Dedicated Scopes Enumerated (Line 82):** Lists `PGIMER Chandigarh, AIIMS Bathinda, AIIMS Jammu, AIIMS Bilaspur, AIIMS Rishikesh, GMC Chandigarh, PGIMS Rohtak, SKIMS Srinagar, IGMC Shimla`. The actual 9 scopes (A–I) audited in [`docs/phase12-nine-scopes-and-matrix.md`](phase12-nine-scopes-and-matrix.md#L15-L25) are **PILBS Mohali, BBMB Nangal, Northern Railway Firozpur, Jalandhar Defence Medical Facilities, Punjab District Hospitals, Chandigarh Health Department, MAMC Agroha, AIIMS Kichha, and HNB Base Hospital**.
2. **Wrong Health Check URL (Line 111):** States `GET http://127.0.0.1:8775/backend/health` → `10/10` ready; that URL returns `404 Not Found`. Live ready URLs are `http://127.0.0.1:8775/health` and `http://127.0.0.1:3010/backend/health`.
3. **Quick Scan Succeeded-Adapter Count Typo (Line 96):** Header says `Succeeded Live (18 adapters):` while enumerating **`19`** completed adapters (`19` completed + `9` failed = `28` active).
4. **Pre-Expansion `sources` Row Count (Line 33):** Reports `41 → 46`; pre-expansion backup `8e1f2694` actually contained **`43`** `sources` rows (`aiims-jammu` and `rpgmc-tanda` already existed), with **`+3`** inserted (`aims-mohali`, `aimss`, `hites`) and `2` updated by `0038_phase12_new_sources`.
5. **Non-Existent File Paths Cited (Lines 66, 88, 110):** References `backend/critical_app/data/phase9_source_audit.json` (actual: `backend/critical_app/phase9_source_audit.json`) and `frontend/app/...`, `frontend/components/...`, `frontend/e2e` (actual: `web/app/...`, `web/tests/`).

---

## 6. Residual Operational Risks & Recommended Follow-Ups

1. **Fix HITES dedup + document route:** Add `"hites"` (and `"aims-mohali"`, `"aimss"`, `"rpgmc-tanda"`) to `ListingAdapter.record_candidate()`'s GeM issuer-ID dedup set in `adapters/listings.py`, add `api.hllhites.com` handling to `auto_verify_sources.document_route()`, and reconcile/exclude the 4 duplicate `hites` rows created by Quick Scan `37712bf4`.
2. **Guard non-PDF MIME lookups & reconcile legacy AIIMS Jammu IDs:** Restrict `document_route()` to `kind in MIME` (or expand `MIME` + magic-header checks in `retrieve_document()`), and add a safe reconciliation path for the 8 legacy filename-ID AIIMS Jammu tenders (`GeM-Bidding-*.pdf`).
3. **Correct `docs/phase12-completion-report.md`:** Fix the 5 factual discrepancies listed in Section 5 above (especially the 9 scopes list, `/health` URL, `19` succeeded adapters, `43 → 46` sources, and `web/` file paths).
4. **External upstream blockers (non-code):** `6/8` NIC portals remain down/timing out (`Announcement.html` / `TIMEOUT`); GePNIC 2X search/closing/org routes require interactive CAPTCHA; `gem` had a transient `NETWORK_ERROR` during Quick Scan `37712bf4` (`4` pending scan retries); all `13` live `verified_active` tenders currently originate from `gem` (`12`) and `hll` (`1`).
5. **Git working tree hygiene:** `git status` shows `113` uncommitted changes (`67` modified, `46` untracked) on `main` (`bea8207`). Consider creating a local checkpoint commit (without pushing unless requested) once follow-up fixes land.
