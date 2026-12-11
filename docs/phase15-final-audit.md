# CriticalCare Tender Intelligence — Phase 15 Independent Final Audit

**Audit Date & Window:** 7 December 2026 (`15:39–15:43 IST`)  
**Auditor:** `phase15-final-auditor` (`Gemini 4 Neon XHigh`, independent read-only audit per `AGENTS.md` & Phase 15 Section 21)  
**Workspace:** `/Users/harshkhurdi/Documents/critical-app` (Git HEAD `bea8207`, uncommitted working tree)  
**Scope Verified Directly:** Live API (`http://127.0.0.1:8775`), Live Web (`http://127.0.0.1:3010`), PostgreSQL 18.6 (`.runtime/pg-socket:55432`, `db=criticalcare`, read-only transactions), on-disk originals & backups, and repository code/docs. Zero code, database rows, migrations, or backups were modified.

---

## Overall Verdict: **PASS WITH CAVEATS**

All Phase 15 engineering refinements, data-integrity invariants, performance recoveries, backup checks, and compliance boundaries **passed independent verification** with zero regressions and zero tender deletions. The verdict carries **four narrow, transparent caveats** (two documented commercial recall follow-ups affecting open HLL/HITES bids, one unreprocessed historical DB row after the `RC-3` regex fix, and pending operator handoff items).

---

## 1. Independent Verification Matrix

| Audit Area | Check | Direct Observed Evidence | Status |
| --- | --- | --- | :---: |
| **1. Endpoint-Scoped CAPTCHA Locking** | `PUBLIC_HOMEPAGE_PAGE_KEY`, `HOST_WIDE_BLOCKS`, `page_blocked_sql()` | Verified in `backend/critical_app/scans.py:43-80,181,226,292-325` and `backend/critical_app/scans_worker.py:22,32,69-104,324-357`. `PUBLIC_HOMEPAGE_PAGE_KEY = 'latest-home'`; `HOST_WIDE_BLOCKS = frozenset({'AUTH_REQUIRED', 'ROBOTS_DISALLOWED', 'ACCESS_DENIED'})`. `CAPTCHA_REQUIRED` on secondary search/org routes inserts `scan_assistance` (`ON CONFLICT DO NOTHING`), preserves host-wide blocks without downgrading, and leaves `latest-home` unblocked/un-deferred unless `latest-home` itself fails with `CAPTCHA_REQUIRED`. | **PASS** |
| **2. GeM Buyer Scopes & `92`-Buyer Watchlist** | 5 appended scopes, ordinal preservation, `92` buyers, LRU cache, `<2s` `/overview` | `gem.py`: all 5 scopes (`pilbs-mohali`, `bbmb-nangal`, `mamc-agroha`, `gmc-srinagar-garhwal`, `northern-railway-firozpur`) strictly appended at `DEEP_SEARCH_TERMS` ordinals `47–51` (`:98-104`) and `REGIONAL_QUERIES` ordinals `81–85` (`:257-263`, total `85 < 100`), preserving all prior ordinals. `buyer_watchlist.py`: `92` unique buyers (`18` PB, `5` CHD, `16` HR, `17` J&K, `13` HP, `14` UK, `9` national); `gmc-srinagar-garhwal` (`:1983-1985`) explicitly excludes J&K/SKIMS/Kashmir terms; `northern-railway-firozpur` (`:398-418`) covers `Firozpur`/`Ferozepur` (`medical_dedicated=False`); `bbmb-nangal` sets `medical_dedicated=False`. Live `/overview` matches **`89`** non-excluded corpus tenders (`98` incl. excluded). Caches: `_alias_regex` `maxsize=4096` (`:2473`), `_raw_regex` `maxsize=2048` (`:2480`). Live `/overview` latency (3 runs): **`1.092s`, `1.102s`, `1.126s`** (`< 2.0s`). | **PASS** |
| **3. GeM Page `8077`, Recall Fixes & Docs** | Scan `142ffcff` `400` pages, `gem` `349/351`, `awantipora` & `CCO` fixes, docs vs live reality | PostgreSQL `scan_pages` for `142ffcff`: **`400 / 484` completed** (`84` remaining: `53` external outages, `29` GePNIC 2X search/org pages, `2` non-retryable GeM `RESULT_SET_CHANGED` drift pages `6051` & `12021`). `gem`: **`349 / 351` completed**, **`0` retryable GeM failures**. Page `8077` (`deep:regional-buyer-afms:w0:2026-12-06:2027-01-04:8`) **`completed`** (`2026-12-07 11:52:23 IST`). `regional_institutions.py:89-96`: `awantipora` removed from `HITES_OUTSIDE_SITE` (`search("AIIMS Awantipora") == None`). `document_extract.py:86,95`: `PATIENT_MONITORS` matches `"High End Advanced Multipara Monitor with continuous cardiac output Monitoring"` (`True`) and rejects `"continuous cardiac output sensor"` (`False`). All 4 Phase 15 docs match live counts & realities. | **PASS** *(see caveats 1–2)* |
| **4. Data Integrity, Preservation, Backups & Policy** | `350` tenders, `0` deletions, `19` active across `6` regions, `634` originals, backup, schedule, tests, policy | PG18 `tenders`: **`350`** (`341` corpus + `9` excluded); dump diff `be168063` vs `6789e71b`: **`0` deletions** (`350 == 350`). Live `verified_active`: **`19`** across all **`6` regions** (`J&K: 6, CHD: 5, HR: 4, PB: 3, HP: 1, UK: 1`; sum `20`, unique `19`); `8129042` (`{jammu-and-kashmir, punjab}`) counted once; `8315522` exact **`9` confirmed lines / `164` devices** (`6` CMS excluded); `9180770` (`92cbe810`) intact in `review`/`human_review` (`IDENTITY_MISMATCH`, Job `#1744`). Originals: **`634` rows / `431,314,332` B** in `document_files` **== `634` files / `431,314,332` B** in `.runtime/documents`, **`0` temporary bytes**, `0` storage warnings. Backup `.runtime/backups/criticalcare-20261207T100635Z-6789e71b.dump`: **`7,400,316` B**, SHA-256 **`97bcb5038321cc6d5c98d68b2091174ab06d4fff7e1e9495e49cff475969864c`**, `pg_restore --list` clean (`249` TOC entries). Stack: `/health` `200 ready` (`10/10` checks, Alembic `0038_phase12_new_sources`, `official-layout-17`, 1 active worker), `:3010` `200 OK`, `local_scan_schedule = off`, verification queue `0` queued / `0` running / `0` failed (`144` complete). Pytest collection: **`851 tests collected`** (`1.01s`). Policy grep across `backend/critical_app` & `web/app`: **zero** TLS/robots/CAPTCHA bypasses or hosted AI calls. | **PASS** |

---

## 2. Detailed Findings & Caveats

1. **Caveat 1 — Open High-Value Target-Region Bids Remaining in `outside_target` (`RC-1` & `RC-2`, Commercially Material):**
   - Verified directly in live PostgreSQL: **`GEM/2026/B/8351612`** (HLL HP 5-CCB, `65` devices, closes `18 Dec 2026 13:00 IST`), **`GEM/2026/B/7986174`** (HITES PMSSY, `449` defibrillators, closes `16 Dec`), and **`GEM/2026/B/7986969`** (HITES PMSSY, `1,753` syringe pumps, closes `16 Dec`) are present and `review_state = 'confirmed'`, but remain with `regions = NULL` (`outside_target`).
   - These gaps are honestly disclosed in `docs/phase15-discovery-recall.md` and `docs/phase15-completion-report.md` as targeted follow-ups (`hll_hp_delivery.py` generalization and standalone `.doc`/`.docx` extraction in `document_extract.py:30`), plus secondary HITES/GeM state-department expansion hooks (`awantipora`/`rewari` in `hll.py`/`delivery_geography.py`/`buyer_watchlist.py`, and optional `department` in `gem.py:RegionalQuery`). Because `8351612` closes `18 Dec` and would double Himachal Pradesh clean `verified_active` (`1 → 2`), prioritizing `RC-1` and `RC-2` before mid-December is recommended.

2. **Caveat 2 — Historical `GEM/2026/B/7872464` Not Yet Reprocessed Post-`RC-3` Fix (Minor):**
   - The `PATIENT_MONITORS` regex fix (`advanced` + `continuous cardiac output monitoring`) is verified in `backend/critical_app/document_extract.py:86,95`. However, the historical closed row `GEM/2026/B/7872464` (`0da2f2cf`, closed `2026-09-01`, `himachal-pradesh`) still holds `review_state = 'review'` in live PostgreSQL until a saved-document reprocess runs. `docs/phase15-completion-report.md` accurately keeps confirmed equipment at `265`, so there is no metric inflation.

3. **Caveat 3 — Pre-Phase-15 Scan `142ffcff` GePNIC 2X Rows & Live Verification Boundary (Informational):**
   - In historical Scan `142ffcff` (started `2026-12-06`), `punjab-eproc` and `uttarakhand-etenders` recorded `latest-home = completed` and `closing-today:2026-12-06:1 = failed (AUTH_REQUIRED)` under pre-fix mapping; `scan_hosts` currently has `block_code = NULL` for both hosts (only `eprocure.gov.in` holds `ACCESS_DENIED`) and `scan_assistance` has `0` rows. Endpoint-scoped `CAPTCHA_REQUIRED` locking is verified by code inspection (`scans.py`, `scans_worker.py`, `nic_portal.py:410-414,487-489`, `nic_organisations.py:236`) and dedicated regression tests (`test_phase15_captcha_buyers.py`), and will govern subsequent live GePNIC 2X scans.

4. **Caveat 4 — Read-Only Test Scope & Operator Handoff State:**
   - To preserve strict read-only auditing, `pytest` was verified via `--collect-only` (`851 tests collected in 1.01s`) rather than re-executed against the test database; pass counts (`851 passed, 0 failed`, Playwright `12 passed, 1 skipped`) rely on the Phase 15 verification record.
   - Live operations remain safely parked (`local_scan_schedule = off`, working tree uncommitted at `bea8207`, `82` external-outage/CAPTCHA checkpoints on Scan `142ffcff`, and `4` commercial operator escalations documented in `docs/phase15-commercial-review.md`, led by `GEM/2026/B/8064986` closing `9 Dec 18:00 IST` and `GEM/2026/B/8280209` closing today `17:00 IST`).

---

## 3. Policy & Compliance Confirmation

- **Local macOS Loopback Only:** Verified Next.js (`127.0.0.1:3010`), FastAPI (`127.0.0.1:8775`), PostgreSQL 18.6 (`.runtime/pg-socket:55432`), local document extraction & Tesseract English OCR, and zero hosted model/LLM API dependencies.
- **Official Source Rules Respected:** Zero CAPTCHA solvers, zero `robots.txt` overrides, zero TLS verification bypasses (`verify=False`/`CERT_NONE`), and `0/8` externally unavailable portals honestly held without wasted retry traffic.
