# CriticalCare Tender Intelligence — Phase 15 Completion Report

**Date:** 7 December 2026 (`15:37 IST`)  
**Canonical Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Live Stack:** Frontend `http://127.0.0.1:3010` · Backend `http://127.0.0.1:8775` · PostgreSQL 18 (`.runtime/pg-socket:55432`) · Worker active · `local_scan_schedule = off`  
**Schema / Parser:** Alembic `0038_phase12_new_sources` · Parser `official-layout-17`  
**Phase 14 Baseline Backup:** `criticalcare-20261207T055605Z-be168063.dump` (`7,381,628` B)  
**Phase 15 Final Backup:** `criticalcare-20261207T100635Z-6789e71b.dump` (`7,400,316` B, SHA-256 `97bcb5038321cc6d5c98d68b2091174ab06d4fff7e1e9495e49cff475969864c`)

---

## 1. Before-and-After Metrics (`7 Dec 2026, 11:51 → 15:37 IST`)

| Metric | Phase 14 Baseline | Phase 15 Final | Delta / Evidence |
| --- | ---: | ---: | --- |
| Canonical tenders (`corpus` + `excluded`) | `350` (`341` + `9`) | **`350`** (`341` + `9`) | `0` deletions; `0` duplicate regressions |
| Confirmed equipment | `265` | **`265`** | Preserved |
| Confirmed regional delivery | `62` | **`62`** | Preserved |
| Confirmed equipment with regional delivery | `48` | **`48`** | Preserved |
| **`verified_active`** | `20` | **`19`** | Real-time noon expiry of `8258438` (`12:00 IST` today); `8280209` open till `17:00 IST` |
| `verified_upcoming` / `published_upcoming` | `0` / `0` | **`0`** / **`0`** | Strictly enforced |
| `likely_active` | `9` | **`7`** | `8277216` & `8318094` naturally expired at `14:00 IST` |
| `awaiting_verification` / `human_review` / `buyer_clarification` / `external_blocked` | `18` / `17` / `1` / `1` | **`18`** / **`17`** / **`1`** / **`1`** | Preserved (`9180770` CRRT mislink intact) |
| Tracked source requirements / Automated adapters | `87` / `28` | **`87`** / **`28`** | `9` validated, `19` partial, `19` manual, `24` shared, `15` permission, `1` temp-unavail |
| Buyer-watchlist scopes / Matched tenders | `61` / `85` | **`92`** / **`89`** | **`+31`** verified regional buyers (`+4` newly matched, `0` nationwide noise) |
| Scan `142ffcff` completed / remaining checkpoints | `394` / `85` | **`400`** / **`84`** | **`+6`** GeM pages recovered (incl. page `8077`); **`0`** retryable GeM failures left |
| Protected original documents (`DB == disk`) | `634` (`431,314,332` B) | **`634`** (`431,314,332` B) | `0` temp bytes, `0` warnings |
| Verification queue (`pending` / `running` / `failed`) | `0` / `0` / `0` | **`0`** / **`0`** / **`0`** | `completed: 143 → 144` |
| Passing backend tests (`criticalcare_test`) | `838` | **`851 passed, 0 failed`** | **`+13`** new Phase 15 tests |
| Passing Playwright browser tests (`web/tests`) | `12` (`1` skip) | **`12 passed, 1 skipped`** | Clean after `buyer_watchlist.py` LRU cache fix (`77.1s → 1.1s` `/overview`) |

---

## 2. Independent Discovery Recall Benchmark (`docs/phase15-discovery-recall.md`)

Independently swept all `33` GeM clinical categories nationwide (`133` live bids, `81` PDFs), all `6` state GeM health/DME departments, and `19` live institutional portals **prior** to querying PostgreSQL, assembling **`N = 38` genuine qualifying official tenders** (`37` accessible + `1` NIC-blocked `2026_GMCC_148679_1`) plus **`15` live non-qualifying/outside controls**:
- **Discovery Recall:** **`37 / 37 (100.0%)`** accessible (`38 / 38` incl. blocked)
- **Equipment-Classification Recall:** **`36 / 37 (97.3%)`**
- **Regional Delivery Recognition Recall:** **`34 / 37 (91.9%)`**
- **Primary Document Retrieval:** **`37 / 37 (100.0%)`**
- **Verified Active Recognition:** **`19 / 20 (95.0%)`** clean eligible (`19 / 24 = 79.2%` incl. `4` legitimate material-corrigendum holds)
- **False-Positive Rate:** **`0 / 19 (0.0%)`** on live `verified_active` · **`0 / 15 (0.0%)`** on live controls

**Root-Cause Findings & Actions:**
- **Patched immediately in Phase 15:**
  - `RC-4`: Removed `awantipora` (AIIMS Awantipora, Pulwama, **J&K**) from `HITES_OUTSIDE_SITE` in `backend/critical_app/adapters/regional_institutions.py:91`.
  - `RC-3`: Added `advanced` + `continuous cardiac output monitoring` to `PATIENT_MONITORS` in `backend/critical_app/document_extract.py:85-96` (covers AIIMS Bilaspur `GEM/2026/B/7872464`).
- **Documented for targeted follow-up (non-blocking multi-file pipeline enhancements):**
  - `RC-1`: Generalize `hll_hp_delivery.py` beyond `GEM/2026/B/8315522` (`ATC97`) to support `GEM/2026/B/8351612` (`ATC118`, HLL HP 5 Critical Care Blocks: `55` ICU vents + `5` portable vents + `5` infusion pumps, closes `18 Dec`).
  - `RC-2`: Add standalone `.doc`/`.docx` support to `DOCUMENT_TYPES` in `document_extract.py:30` for HITES PMSSY multi-AIIMS ATC `.doc` files (`GEM/2026/B/7986174` & `GEM/2026/B/7986969`, both currently under material-corrigendum review).

---

## 3. Engineering Refinements & Operational Validation

1. **Endpoint-Scoped CAPTCHA Locking (`scans.py`, `scans_worker.py`):** Added `PUBLIC_HOMEPAGE_PAGE_KEY = 'latest-home'`, `HOST_WIDE_BLOCKS`, and `page_blocked_sql()`. A `CAPTCHA_REQUIRED` challenge on a GePNIC 2X secondary search/org endpoint creates `scan_assistance` tasks and pauses sibling search routes while **never** blocking public `latest-home` discovery on `eproc.punjab.gov.in` or `uktenders.gov.in`.
2. **Five Dedicated GeM Buyer Scopes (`adapters/gem.py`) & `92`-Buyer Watchlist (`buyer_watchlist.py`):** Added & live-validated `pilbs-mohali`, `bbmb-nangal` (retrieved `8216457`, excluded `29/29` non-medical bids), `mamc-agroha`, `gmc-srinagar-garhwal` (disambiguated from Srinagar J&K), and `northern-railway-firozpur` (`Firozpur`/`Ferozepur`), plus expanded `buyer_watchlist.py` from `61 → 92` and fixed LRU regex cache sizing (`_alias_regex`: `512→4096`, `_raw_regex`: `256→2048`), restoring `/overview` speed (`77.1s → 1.1s`).
3. **GeM Checkpoint Recovery (Scan `142ffcff`):** Recovered page `8077` (`deep:regional-buyer-afms:w0:8`) + `5` follow-up pages (`394 → 400` completed pages; `0` retryable GeM failures left; `2` `RESULT_SET_CHANGED` drift pages preserved).
4. **Source Expansion & 8-Portal Live Check (`docs/phase15-source-expansion.md`):** `0/8` externally unavailable portals recovered on `7 Dec 11:53 IST`; `24` additional official routes audited with `0` duplicate standalone adapters warranted.
5. **Actionable Commercial Review (`docs/phase15-commercial-review.md`):** Clause-level operator dossiers prepared for `GEM/2026/B/8064986` (`30` defibs, closes `9 Dec`), `GEM/2026/B/7925826` (`22` monitors, closes `22 Dec`), `GEM/2026/B/8005002` (buyer clarification), and `2026_GMCC_148679_1` (`external_blocked`), with all `19` active tenders live-verified across all `6` regions (`8129042` unique-counted, `8315522` exact `9` lines / `164` devices, `9180770` CRRT mislink preserved).

---

## 4. Remaining Operator & External Limitations

- **Operator / Human-Assisted Items:** Interactive GePNIC 2X CAPTCHA search on `punjab-eproc` & `uttarakhand-etenders` (`29` pages), commercial review escalations (`8064986`, `7925826`, `8005002`, `9180770`), enabling `local_scan_schedule` when ready for routine operation, and deciding on a local git commit/push.
- **External Government Portal Outages (`53` checkpoints):** `cppp`, `cppp-epublish`, `chandigarh-etenders`, `haryana-etenders`, `hp-etenders`, `jk-etenders`, `gmsh-sector16`, `igmc-shimla`.
- **Two Documented Follow-Up Enhancements (`RC-1`, `RC-2`):** HLL HP `8351612` multi-tender schedule & standalone `.doc` extraction for HITES PMSSY `7986174`/`7986969`.
