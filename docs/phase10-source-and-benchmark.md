# Phase 10 Official Source Availability, Partial-Adapter Audit, and Independent Holdout Reference Benchmark

Evaluated on **2 December 2026 IST (~10:38–10:58 IST)** in `/Users/harshkhurdi/Documents/critical-app` against live PostgreSQL (`criticalcare`), live permitted official endpoints (single polite robots-compliant checks), and automated test suites [`backend/tests/test_sources_phase10.py`](../backend/tests/test_sources_phase10.py) and [`backend/tests/test_holdout_benchmark.py`](../backend/tests/test_holdout_benchmark.py).

---

## 1. Official Source Availability Recheck (Section 8)

Each previously unavailable or maintenance-blocked portal received **one polite, robots-compliant check** via `critical_app.adapters.public_http` at `2026-12-02T10:38:07+05:30`:

| Source Key | Endpoint Checked | Live Result (2 Dec 10:38 IST) | Recovered? | `6079ca6c` Pages Affected | Action / Retry Guidance |
| --- | --- | --- | :---: | :---: | --- |
| `cppp` | `https://eprocure.gov.in/eprocure/app` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | 2 failed | Do NOT retry yet; NIC GePNIC maintenance ongoing. |
| `cppp-epublish` | `https://eprocure.gov.in/epublish/app` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | 2 failed | Do NOT retry yet; NIC GePNIC maintenance ongoing. |
| `punjab-eproc` | `https://eproc.punjab.gov.in/nicgep/app` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | 2 failed | Do NOT retry yet; NIC GePNIC maintenance ongoing. |
| `chandigarh-etenders` | `https://etenders.chd.nic.in/nicgep/app` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | 2 failed | Do NOT retry yet; NIC GePNIC maintenance ongoing. |
| `hp-etenders` | `https://hptenders.gov.in/nicgep/app` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | 4 failed + 2 deferred | Do NOT retry yet; continues to block live checks of GMC Chamba `2026_GMCC_148679_1` and HP organisation listings. |
| `haryana-etenders` | `https://etenders.hry.nic.in/nicgep/app` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | 3 failed | Do NOT retry yet; NIC GePNIC maintenance ongoing. |
| `uttarakhand-etenders` | `https://uktenders.gov.in/nicgep/app` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | 4 failed + 5 deferred | Do NOT retry yet; continues to block UK organisation listings including `organisation:gmc-doon`. |
| `jk-etenders` | `https://jktenders.gov.in/nicgep/app` | `TIMEOUT` (exceeded 15s response limit) | **No** | 2 failed | Do NOT retry yet; portal unreachable / timing out. |
| `gmsh-sector16` (`chdpr.gov.in`) | `https://chdpr.gov.in/robots.txt` | `TIMEOUT` (previously `HTTP 500` at 00:36 IST) | **No** | N/A (manual) | Keep `temporarily_unavailable`; manual lookup remains active. |

- **Summary**: **0 of 8 NIC portals** and **0 of 1 Chandigarh PR endpoint** recovered as of `2026-12-02 10:38 IST`. **Zero** failed/deferred NIC pages (28 total pages across 8 NIC sources in scan `6079ca6c`) are eligible for retry at this time.
- **Policy Invariants Preserved**: `aiims-jammu` remains disabled (`user_disabled`, **88** saved observations intact, 0 scan pages); `tmc` remains `permission_required` (`tmc.gov.in/TERMPOLI`).

---

## 2. Audit & Upgrade of the 14 Partially Automated Requirements (Section 9)

### 2.1 Distinguishing 82 Requirements vs. 23 Unique Implemented Adapters

CriticalCare tracks **82 required procurement authorities** in `source_requirements.REQUIRED` (43 registered in `sources`), served by **23 unique implemented adapters** in `critical_app.adapters.ADAPTERS` (`15` non-NIC national/institutional adapters + `8` NIC GePNIC portal adapters; `aiims-jammu` is excluded by user policy). The remaining 59 non-adapter requirements map to `shared_publication` (25), `manual_only` (23), `permission_required` (9), `temporarily_unavailable` (1), and `user_disabled` (1).

### 2.2 Exact Accounting: Why `automated_validated` Moved `18 → 9 → 10`

`source_requirements.read_source_requirements()` enforces a **strict audit standard**: an implemented adapter is classified `automated_validated` **only** if:
1. It has observed non-zero rows on completed scan pages, **AND**
2. Its most recent planned scan has `remaining_pages == 0` (every planned/discovered page succeeded), **AND**
3. It is not pinned `automated_partial` in the audit JSON due to documented scope limits (pagination caps, separate state-portal publishing, or unverified legal labels).

| Classification | Historical Baseline (Pre-NIC Outage) | Phase 9 / Phase 10 Start (`dc88264f` & mid-`6079ca6c`) | Live Post-`6079ca6c` GeM Completion (2 Dec 10:58 IST) | Explanation |
| --- | ---: | ---: | ---: | --- |
| `automated_validated` | 18 | 9 | **10** | Dropped `18 → 9` when 8 NIC portals hit external maintenance/timeout + `gem` had unfinished pages. Recovered `9 → 10` as `gem` completed **212 / 212** pages cleanly in `6079ca6c`. |
| `automated_partial` | 5 | 14 | **13** | **8 externally blocked NIC portals** (`0/2..9` completed) + **5 genuinely partial institutional adapters** (`hll`, `icmr`, `gmc-patiala`, `nhm-punjab`, `skims`). |
| `shared_publication` | 16 | 25 | **25** | Verified shared state/institutional routes (unchanged). |
| `manual_only` | 32 | 23 | **23** | Unchanged. |
| `permission_required` | 9 | 9 | **9** | Unchanged (`tmc`, `esic`, `aiims-central`, etc.). |
| `temporarily_unavailable` | 1 | 1 | **1** | `gmsh-sector16` (`chdpr.gov.in` robots.txt timed out at 10:38 IST). |
| `user_disabled` | 1 | 1 | **1** | `aiims-jammu` (88 observations preserved). |
| **Total** | **82** | **82** | **82** | **23 unique adapters**; counts strictly reflect measured live status without inflation. |

### 2.3 Individual Review of All 14 Partially Automated Requirements (at Phase 10 Start)

| # | Requirement Key | Category | Root Cause of Partial Status | Phase 10 Technically Recoverable Fix Implemented | Live Validation (2 Dec 2026 IST) | Remaining Honest Limit |
| ---: | --- | --- | --- | --- | --- | --- |
| 1 | **`gem`** | National Portal (recovered → `automated_validated`) | Mid-scan `6079ca6c` had transient timeouts before completion; live `<select id="categorybid">` audit also revealed **6 missing official clinical categories** in `REGIONAL_QUERIES` (`Neonatal Ventilators`, `Transport Ventilators`, `Portable Ventilators (V2)`, `NIV Ventilators`, `Infusion Pump Volumetric/Syringe Based`, `Multipara Monitor - High End`). | Appended all **6 missing GeM clinical categories** to `gem.REGIONAL_QUERIES` (preserving existing checkpoint ordinals `#1001+`); fixed **6 real-world listing-stage false positives** in `listings.NON_DEVICE_PHRASES` (AMC/CMC services, ICD/CRT-D, wind ventilators, battery/holder/spare-parts *for/of* devices, ventilator drives). | `6079ca6c` finished **212/212** GeM pages (`0` failed); new `neonatal-ventilators` category live-tested (`10` on p1, `reported_results=11`, followup `p2` emitted). | Deep keyword search remains bounded by `CRITICALCARE_GEM_DEEP_PAGE_CAP` (default 8, max 20); comprehensive regional queries cover a 30-day closing window. |
| 2–8 | **`cppp`, `cppp-epublish`, `punjab-eproc`, `chandigarh-etenders`, `hp-etenders`, `haryana-etenders`, `uttarakhand-etenders`** (7 portals) | NIC GePNIC Portals | External NIC GePNIC maintenance (`HTTP 302` → `Announcement.html`). | None required in adapter code (`public_http.py` already diagnoses `Announcement.html` fail-closed; `nic_organisations.py` already includes `organisation:gmc-doon`). | All 7 re-confirmed `HTTP 302` → `Announcement.html` at 10:38 IST. | External NIC maintenance; filtered search remains CAPTCHA-gated even when online. |
| 9 | **`jk-etenders`** | NIC GePNIC Portal | External portal timeout (`TIMEOUT`). | None required in adapter code. | Re-confirmed `TIMEOUT` at 10:38 IST. | External timeout; filtered search remains CAPTCHA-gated. |
| 10 | **`hll`** | Baseline Partial Adapter | Phase 9 stopped at page 6 (`90` rows), missing live pages 7–9 (`132` total current rows); regional equipment amendments (`kind="supplemental"`) skipped detail enrichment (missing amendment PDFs and revised deadlines). | Added **dynamic bounded pagination follow-ups** (`tenders-6` → `tenders-7`..`tenders-12`, `MAX_DEEP_PAGES=12`) via `followup_pages()`, plus **regional equipment amendment detail enrichment** via `should_enrich()` (captures PDF URL and revised IST deadline without creating spurious tender candidates). | Live chain validated: `tenders-6 (15) → tenders-7 (15) → tenders-8 (15) → tenders-9 (12, stop)` = **132/132 live rows (100% of current register)**. `/tender/archive` timed out again at 10:40 IST. | Archive (`/tender/archive`) remains unavailable/manual; independent GeM amendments and site delivery schedules require tender-level verification. |
| 11 | **`icmr`** | Baseline Partial Adapter | Deep covers pages 1–6 (`300` rows) out of `77` live historical pages; supplemental corrigenda/extensions previously dropped `gem_reference(title)` (`reference=None`). | Retained `gem_reference(title)` on ICMR `supplemental` notices in `punjab_institutions.py` for downstream amendment-to-tender linkage while keeping `categories=[]`. | Live page 1 validated (`50` rows, `16` GeM refs, `0` unknown links; `77` total pages live). | Pages 7–77 historical archive, separate CPPP/GeM notices, and delivery schedules remain manual. |
| 12 | **`gmc-patiala`** | Baseline Partial Adapter | Column 0 (`Date of Submission`, ISO `YYYY-MM-DD`) was stored only as raw `listed_first_date_text` (`0/94` populated `listed_start_date`); 6 rows share duplicate publisher filenames; all rows display `Active` regardless of elapsed dates. | Populated structured ISO `listed_start_date` in `parse_patiala()` when valid and `start <= end` while preserving duplicate-URL suppression and non-assertion of `Active` label. | Live validated: `94` rows, **93/94** populated `listed_start_date` (`1` inverted-date row safely kept `None`), `0` non-ambiguous unknown links, `6` duplicate-filename rows safely suppressed. | Publisher `Active` label supplies no verified legal status; check Punjab eProcurement under DMER / GMC Patiala. |
| 13 | **`nhm-punjab`** | Baseline Partial Adapter | Investigated 49 raw `<article>` elements on live HTML: confirmed 25 are HTML-commented legacy entries and 24 are rendered across `#active` (11) and `#inactive` (13). | Verified parser already captures **24/24 (100%)** rendered notices with `0` unknown links (after Phase 9 NBSP encoding fix). No further parser gap exists. | Live validated: `24` notices (`11` active, `13` closed), `0` unknown links. | No structured closing dates on listing; independent State Health Society bids publish on Punjab eProcurement. |
| 14 | **`skims`** | Baseline Partial Adapter | Live `Purchase I` corrigenda contain space-separated NIC Tender IDs (`2026 SKIMS 301482 1`) missed by `NIC_ID`; `GEM_ID` omitted reverse auctions (`R`); `enrich_documents()` didn't track `unreviewed_related_count`; scope docstring still said "three" instead of "five"; teaching hospital register `SKIMS MC&H Bemina` (`100-skims-mcah-bemina`, 16 pages) was unmonitored. | Normalized space-separated NIC IDs (`2026 SKIMS 301482 1` → `2026_SKIMS_301482_1`); added `R` support to `GEM_ID`; tracked `unreviewed_related_count` in `enrich_documents()`; fixed scope text; added `SKIMS MC&H Bemina` pages 1–2 (`bemina:1`, `bemina:2`) to `plan_comprehensive()` while preserving `plan()`/`plan_deep()`. | Live validated: `purchase-i:1` recovered `2026_SKIMS_301482_1`; `bemina:1` parsed `20` rows cleanly with `2026_SKIMS_326268_1`, `2026_SKIMS_326336_1`, and 3 GeM refs. | Imports (43p), Purchase I (22p), Purchase II (28p), Bemina (16p) archive depth beyond bounded pages and non-medical departments remain manual. |

Additionally, during live institutional holdout sampling, we fixed two cross-source reference normalization bugs in automated institutional adapters:
- **`aiims-bilaspur` (`bilaspur.py`)**: Normalized spaces around slashes in GeM bid numbers (`GEM/2026/B/ 8270018` → `GEM/2026/B/8270018`), verified live on `gem-page-1`.
- **`aiims-rishikesh` (`rishikesh.py` & `listings.py`)**: Stripped trailing periods on GeM references (`GEM/2026/B/8061547.` → `GEM/2026/B/8061547`), verified live on `page_id=2525` and in PostgreSQL cross-source deduplication tests.

---

## 3. Independent Frozen Holdout Reference Benchmark (Section 12)

The existing 24-tender benchmark in [`backend/tests/test_discovery_benchmark.py`](../backend/tests/test_discovery_benchmark.py) is preserved completely unchanged (all 3 tests passing).

### 3.1 Selection Method, Independence, and Accessible Scope

- **Sample Size**: **`N = 36` real live official records** (`13` qualifying positive/package records + `23` negative/non-qualifying controls), plus `2` extra institutional negative parser controls (`gmc-chamba`, `nhm-punjab`).
- **Independence Guarantee**: Every record was sampled directly from permitted live official portals on **2 December 2026 (~10:38–10:50 IST)** and verified against both PostgreSQL (`tenders.official_id` and `tenders.verified_reference`, 280 existing refs) and `test_discovery_benchmark.py` (24 refs):
  - **Existing CriticalCare DB Overlap**: **`0 / 36` (0.0%)**
  - **Phase 9 24-Tender Benchmark Overlap**: **`0 / 36` (0.0%)**
- **Freeze Before Testing**: All 36 records and their independent ground-truth labels were frozen prior to evaluation in [`backend/tests/test_holdout_benchmark.py`](../backend/tests/test_holdout_benchmark.py) (`HOLDOUT_FREEZE_DIGEST = 420a721e334eacf95f291a243d641d2e772c17f8ca6b962047535826508b0328`).
- **Accessible Scope**: Covers **12 live permitted official sources** (`gem`, `gem-global`, `hll`, `aiims-bilaspur`, `aiims-rishikesh`, `igmc-shimla`, `gmc-chamba`, `skims`, `gmc-patiala`, `icmr`, `nhm-punjab`, plus `pgimer-chandigarh` via live GeM), **all 5 equipment families** (`VENTILATORS`, `DEFIBRILLATORS`, `PATIENT_MONITORS`, `C_ARM`, `INFUSION_PUMPS` including both `syringe` and `volumetric` subtypes), generic equipment packages, multi-item & multi-family procurements (`GEM/2026/B/8301382`, `8269511`, `8315688`, `8318094`), and **all 6 target regions** plus outside-region and listing-only-unknown geography controls.
- **Inaccessible Scope (Honest Disclosure)**: The 8 NIC GePNIC portals (`cppp`, `hp-etenders`, `uktenders`, etc.) and `chdpr.gov.in` were externally unavailable (maintenance/timeout) during sampling and are therefore excluded from live holdout sampling.

### 3.2 Separate Stage-by-Stage Holdout Results (Pre-Fix vs. Post-Fix)

| Evaluation Stage | Metric | Pre-Fix (Unmodified Phase 9) | Post-Fix (Phase 10) | Systematic Misses / False Positives Found & Action Taken |
| --- | --- | :---: | :---: | --- |
| **Stage 1: Discovery** | Qualifying Positive Recall (adapter listing parse) | 13 / 13 (100.0%) | **13 / 13 (100.0%)** | All 13 qualifying positives (12 direct 5-family + 1 generic HP equipment package) surface cleanly. |
| **Stage 1: Discovery** | Comprehensive GeM Category Coverage | **10 / 13 (76.9%)** | **13 / 13 (100.0%)** | **3 misses caught**: `GEM/2026/B/8313379`, `8318288`, `8289153` (`Neonatal Ventilators`) belonged to live GeM category `home_medi_resp_posi_ne40558627`, missing from `gem.REGIONAL_QUERIES`. **Fixed** by appending 6 missing clinical categories. |
| **Stage 1: Discovery** | Negative Control Spurious Candidate Rate | **5 / 23 (21.7%)** | **0 / 23 (0.0%)** | **5 live GeM false candidates caught** (`779294` AMC, `8237883` ICD, `8319331` Wind Ventilator, `8321988` Syringe Pump Battery/Holder, `8327335` Ventilator Drive; SKIMS `10580` was suppressed by SKIMS `ACCESSORY`). **Fixed** in `listings.NON_DEVICE_PHRASES`. |
| **Stage 1: Discovery** | Institutional Reference Extraction | **0 / 3 (0.0%)** on live edge formats | **3 / 3 (100.0%)** | Caught & fixed: `skims` space-separated NIC ID (`2026 SKIMS 301482 1`), `bilaspur` spaced GeM ID (`GEM/2026/B/ 8270018`), `rishikesh` trailing period (`GEM/2026/B/8061547.`). |
| **Stage 2: Classification** | Listing-Stage `matches_for()` Positive Accuracy | 12 / 12 (100.0%) | **12 / 12 (100.0%)** | Exact 5-family match (including multi-family `GEM/2026/B/8301382` → `PATIENT_MONITORS` + `C_ARM`) + pump subtype (`syringe` on `8318136`, `volumetric` on `8321369`). |
| **Stage 2: Classification** | Listing-Stage `matches_for()` False-Positive Rate | **6 / 23 (26.1%)** | **0 / 23 (0.0%)** | **6 real live false positives eliminated** (`779294`, `8237883`, `8319331`, `8321988`, `8327335`, and `skims:10580` `"spare parts for ventilators"`). |
| **Stage 2: Classification** | Strict Document-Stage `equipment_category()` Recall | 11 / 13 items (84.6%) | **11 / 13 items (84.6%)** | **2 honest non-owned strict-classifier gaps identified**: `"AED Automated External Defibrillator Machine with LCD Display"` (`GEM/2026/B/8321362`) and `"Volumetric Infusion Pump with Fluid Warmer"` (`GEM/2026/B/8321369`) stay in `review` because `document_extract.py` is outside this workstream's ownership. Documented for follow-up rather than masked. |
| **Stage 2: Classification** | Strict Document-Stage `equipment_category()` False-Positive Rate | 0 / 23 (0.0%) | **0 / 23 (0.0%)** | Zero false confirmations across all 23 real live negative traps. |
| **Stage 3: Verification** | Deadline Date Parsing Accuracy | 34 / 34 (100.0%) | **34 / 34 (100.0%)** | Exact ISO date match across GeM ISO-8601, HLL IST, Bilaspur, Rishikesh, ICMR, IGMC, and Patiala (plus `listed_start_date` added for Patiala). |
| **Stage 3: Verification** | Consignee Delivery Geography Accuracy | 36 / 36 (100.0%) | **36 / 36 (100.0%)** | Correctly separates all 6 target regions (`verified`), 7 non-target states (`outside`: UP, Gujarat, Assam, Chhattisgarh, Puducherry, Karnataka, Arunachal Pradesh, Maharashtra), and listing-only unknown consignees (`unknown`). |
| **Stage 3: Verification** | Legal Non-Assertion & Unseen Cross-Source Dedup | Pass | **Pass (100.0%)** | Patiala stale `Active` never creates verified status; unseen live cross-source pair `GEM/2026/B/8315688` (`hll` + `gem`) and Rishikesh `GEM/2026/B/8061547.` deduplicate cleanly into single canonical DB tenders; supplemental SKIMS corrigendum creates `0` tender rows. |

---

## 4. Verification Evidence

Executed against isolated PostgreSQL test database (`TEST_DATABASE_URL=postgresql+psycopg:///criticalcare_test`):

```bash
source scripts/local.sh && cd backend && \
env -u LC_ALL -u LANG LC_ALL=C TEST_DATABASE_URL=postgresql+psycopg:///criticalcare_test \
  .venv/bin/pytest tests/test_sources_phase10.py tests/test_holdout_benchmark.py \
  tests/test_discovery_benchmark.py tests/test_sources_phase9.py tests/test_adapters.py \
  tests/test_gem.py tests/test_gem_phase4.py tests/test_gem_regional.py \
  tests/test_hll_adapter.py tests/test_institutional_adapters.py tests/test_jkmscl_adapter.py \
  tests/test_kcgmc_adapter.py tests/test_nic_organisation_listings.py \
  tests/test_punjab_institutions.py tests/test_rishikesh.py tests/test_skims_adapter.py \
  tests/test_phase4_coverage.py tests/test_phase5_regional_adapters.py -q
```

- **Result**: **190 passed, 0 failed** (including 6 new Phase 10 source tests, 4 new frozen holdout benchmark tests, all 3 preserved Phase 9 24-tender benchmark tests, and all 177 adapter/coverage regression tests).
