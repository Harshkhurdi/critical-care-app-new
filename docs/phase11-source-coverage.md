# Phase 11 Official Government Portal Recheck, 5 Partial Institutional Adapters, and 23 Manual-Only Source Audit

Evaluated on **2 December 2026 IST (`18:24–18:36 IST`)** in `/Users/harshkhurdi/Documents/critical-app` against live PostgreSQL (`criticalcare`), single polite robots-compliant checks of official public endpoints, and automated regression suite [`backend/tests/test_sources_phase11.py`](../backend/tests/test_sources_phase11.py).

---

## 1. Official Government Portal Recheck (Section 17)

Each of the 8 NIC GePNIC portals and Chandigarh Public Relations (`chdpr.gov.in`) received **one polite, robots-compliant check** via `critical_app.adapters.public_http`:

| Source Key | Endpoint Checked | Exact Timestamp (IST) | Live Result | Recovered? | `6079ca6c` Remaining Pages | Action Taken |
| --- | --- | --- | --- | :---: | :---: | --- |
| `cppp` | `https://eprocure.gov.in/eprocure/app` | `2026-12-02T18:24:46+05:30` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | 2 failed | Preserved cleanly; not retried. |
| `cppp-epublish` | `https://eprocure.gov.in/epublish/app` | `2026-12-02T18:25:13+05:30` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | 2 failed | Preserved cleanly; not retried. |
| `punjab-eproc` | `https://eproc.punjab.gov.in/nicgep/app` | `2026-12-02T18:25:18+05:30` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | 2 failed | Preserved cleanly; not retried. |
| `chandigarh-etenders` | `https://etenders.chd.nic.in/nicgep/app` | `2026-12-02T18:25:24+05:30` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | 2 failed | Preserved cleanly; not retried. |
| `hp-etenders` | `https://hptenders.gov.in/nicgep/app` | `2026-12-02T18:25:31+05:30` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | 4 failed + 2 deferred | Posted immediately to `@p11-ws-a-backlog` (board `#75`) so GMC Chamba `2026_GMCC_148679_1` check was not duplicated; preserved cleanly. |
| `jk-etenders` | `https://jktenders.gov.in/nicgep/app` | `2026-12-02T18:25:35+05:30` | `TIMEOUT` (exceeded 15s response limit) | **No** | 2 failed | Preserved cleanly; not retried. |
| `haryana-etenders` | `https://etenders.hry.nic.in/nicgep/app` | `2026-12-02T18:25:43+05:30` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | 3 failed | Preserved cleanly; not retried. |
| `uttarakhand-etenders` | `https://uktenders.gov.in/nicgep/app` | `2026-12-02T18:25:48+05:30` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | 4 failed + 5 deferred | Preserved cleanly; not retried. |
| `gmsh-sector16` (`chdpr.gov.in`) | `https://chdpr.gov.in/robots.txt` | `2026-12-02T18:25:52+05:30` | `HTTP_ERROR` (`HTTP 500` on `robots.txt`) | **No** | N/A (manual) | Kept `temporarily_unavailable`. |

### Scan `6079ca6c` Checkpoint Status

- **Scan ID**: `6079ca6c-7948-4363-a80c-419552d85794` (`comprehensive`, status `partial`, started `2026-12-02T10:00:56+05:30`, finished `2026-12-02T10:51:20+05:30`).
- **Exact Page Counts**: **`251` completed** (all 15 non-NIC adapters 100% completed, untouched) + **`21` failed** + **`7` deferred** = **`28` remaining NIC checkpoints** across the 8 unavailable NIC portals (`279` total pages).
- Because **0 of 8 NIC portals** recovered, **0** pages were retried, **0** completed pages were repeated, and **no new comprehensive scan** was started.

---

## 2. Exact Updated 82-Requirement Matrix Distribution

Measured directly from live PostgreSQL via `critical_app.source_requirements.read_source_requirements()` on `2026-12-02T18:36 IST`:

| Classification | Count | Adapters / Authorities | Notes |
| --- | ---: | --- | --- |
| `automated_validated` | **10** | `gem`, `gem-global`, `aiims-bilaspur`, `igmc-shimla`, `gmc-chamba`, `uhsr-rohtak`, `kcgmc-karnal`, `shkm-gmc`, `aiims-rishikesh`, `jkmscl` | 100% completed pages in latest scan and no scope-cap pin. |
| `automated_partial` | **13** | **8 NIC portals** (`cppp`, `cppp-epublish`, `punjab-eproc`, `chandigarh-etenders`, `hp-etenders`, `jk-etenders`, `haryana-etenders`, `uttarakhand-etenders`) + **5 partial institutional adapters** (`hll`, `icmr`, `gmc-patiala`, `nhm-punjab`, `skims`) | 8 externally blocked by NIC maintenance/timeout; 5 genuinely partial due to archive/separate-portal/non-legal-label boundaries. |
| `shared_publication` | **25** | Verified state/institutional shared publication routes (`hpmscl`, `gmc-nahan`, `gmc-doon`, `pgims-rohtak`, `gmc-narnaul`, etc.) | Never counted as independent adapters. |
| `manual_only` | **23** | Reviewed in full in Section 4 below | Zero bogus promotions; every authority verified honestly. |
| `permission_required` | **9** | `esic`, `aiims-central`, `gmch-sector32`, `pgimer-satellites`, `esic-punjab-chandigarh`, `tmc`, `aiims-nci-jhajjar`, `esic-haryana`, `haryana-health` | `tmc` permissions strictly respected (`tmc.gov.in/TERMPOLI`). |
| `temporarily_unavailable` | **1** | `gmsh-sector16` (`chdpr.gov.in`) | `robots.txt` returned `HTTP 500` at `18:25:52 IST`. |
| `user_disabled` | **1** | `aiims-jammu` | Strictly kept disabled; **`88`** saved observations preserved intact; excluded from `ADAPTERS`. |
| **Total** | **82** | **23 unique implemented adapters** (`43` registered in `sources`) | Zero inflation; `no_relevant_route = 0`, `not_implemented = 0`. |

---

## 3. Audit & Upgrades of the 5 Partial Institutional Adapters (Section 18)

Separate from the 8 externally blocked NIC portals, the **exact 5 partial institutional adapters** are `hll`, `icmr`, `gmc-patiala`, `nhm-punjab`, and `skims`. Each was audited against its live official HTML on **2 Dec 2026 (`18:27–18:35 IST`)**, upgraded for remaining technically recoverable gaps, and re-validated live:

| # | Adapter | File(s) Updated | Phase 11 Recoverable Gaps Fixed | Live Validation (`2026-12-02 18:35 IST`) | Remaining Honest Partial Limits |
| ---: | --- | --- | --- | --- | --- |
| 1 | **`hll`** | [`adapters/hll.py`](../backend/critical_app/adapters/hll.py), [`source_requirements.py`](../backend/critical_app/source_requirements.py) | Expanded target-region `REGION` aliases (missing districts/spellings like `sonipat`, `panchkula`, `mullanpur`, `vijaypur`, `kangra`, `pithoragarh`, and target institutional acronyms `pgimer`, `igmc`, `gmch`, `skims`, `jkmscl`, `hpmscl`, `hmscl`, etc.); supported plural `equipments` in `PACKAGE`/package checks without admitting non-equipment HVAC/AHU notices; parsed `Bid Opening Date` into IST ISO `listed_opening`; surfaced dynamic observed live page count in `FetchedPage.scope_limit`. | Page 1 fetched `15` rows, enriched `2` regional equipment packages with `listed_opening` (`2026-12-10T15:00:00+05:30` for `HLL/CMO/HCD/NE-MGPS/HP/26-27` and `2026-12-10T17:00:00+05:30` for `GEM/2026/B/8315522`), reported `Observed 9 live listing pages.`. Also inspected `/tender/archive`: responded at `18:27 IST` as a single unpaginated **1.74 MB** HTML tree with **6,271** historical links (87% of `HTML_LIMIT = 2 MB`, intermittently timing out as seen at `10:40 IST`). | `/tender/archive` remains manual (fragile 1.74 MB unpaginated dump near 2 MB cap); independent GeM amendments and site-level delivery schedules require tender-level verification. |
| 2 | **`icmr`** | [`adapters/punjab_institutions.py`](../backend/critical_app/adapters/punjab_institutions.py), [`source_requirements.py`](../backend/critical_app/source_requirements.py) | Added **date-aware bounded dynamic pagination** (`ICMRAdapter.fetch()` + `icmr_followup_pages()` accepting pages `7–10` when page `6+` still has open deadlines `>= today`, while stopping cleanly when page `6` is already historical); surfaced dynamic live total page count (`icmr_total_pages()`); added unique NIC/CPPP reference extraction (`YYYY_ORG_NNNNN_N`) alongside GeM refs; expanded `SUPPLEMENT` patterns (`revised tender`, `time extension`, `price/technical/financial bid opening`, `technical evaluation`, `shortlisted`). | Live page 1 returned `50` rows, `16` GeM refs, `0` unknown links; live page 6 returned `50` rows spanning `2026-08-20..2026-10-07` (`0` open deadlines), emitted `followups=()` cleanly, and reported `Observed 77 live listing pages.`. | Historical archive pages beyond page 6/10 (up to page 77), separate CPPP/GeM mirrors, and delivery schedules remain manual. |
| 3 | **`gmc-patiala`** | [`adapters/punjab_institutions.py`](../backend/critical_app/adapters/punjab_institutions.py), [`source_requirements.py`](../backend/critical_app/source_requirements.py) | Enabled canonical GeM/NIC official reference extraction (`extract_official_reference()`) when present in titles for downstream cross-source deduplication; confirmed via live HTML link audit that `tenders.gmcpatiala.edu.in` has zero hidden tabs, archives, or pagination (only `Back to website`). | Live register fetched all `94` distinct rows (`93/94` structured `listed_start_date`, `94/94` `listed_end_date` up to `2026-10-22`, `6` duplicate-filename rows safely marked `ambiguous_document_match`, `0` other unknown links). | All rows display stale `"Active"` regardless of elapsed dates (never asserted as legal status); Punjab eProcurement separately publishes college bids under DMER / GMC Patiala. |
| 4 | **`nhm-punjab`** | [`adapters/punjab_institutions.py`](../backend/critical_app/adapters/punjab_institutions.py), [`source_requirements.py`](../backend/critical_app/source_requirements.py) | Extracted unambiguous `Dated DD-MM-YYYY` notice dates from official PDF filenames into `listed_document_date` (explicitly NOT `listed_end_date`); tracked `corrigendum_link_count` for corrigendum/extension/pre-bid attachments; enabled canonical GeM/NIC reference extraction when present. | Live register fetched all `24` rendered notices (`11` Active, `13` Closed; `25` commented-out entries excluded), `63` official PDF/XLSX links (`0` unknown), `5` notices with extracted `listed_document_date`, and `9` notices with explicit `corrigendum_link_count`. | Institutional listing provides no structured closing dates; independent State Health Society bids publish on Punjab eProcurement. |
| 5 | **`skims`** | [`adapters/skims.py`](../backend/critical_app/adapters/skims.py), [`source_requirements.py`](../backend/critical_app/source_requirements.py) | Fixed live misclassification of `"Notice for price bid opening..."` and `"Notice for technical bid opening..."` as `tender` instead of `supplemental` (`OTHER_SUPPLEMENTAL`); extracted Joomla 1.5 detail-page `<td class="createdate">` and `<td class="modifydate">` timestamps into `listed_start_date`, `listed_publication_text`, and `listed_updated_text`; reported dynamic observed register page count in `FetchedPage.scope_limit`. Also audited `114-quotations.html` (`10–12` miscellaneous non-equipment rows, no pagination footer). | Live `imports:1` fetched `20` rows, enriched `GEM/2026/B/7610104` with Joomla `listed_start_date="2026-08-31"` (`Monday, 31 August 2026 14:49`), and reported `Observed 43 live pages in imports register.`; live `purchase-i:1` classified **4 / 4** live price/technical bid-opening notices as `supplemental`. | Deep historical archive pages across Imports (`43p`), Purchase I (`22p`), Purchase II (`28p`), and Bemina (`16p`) plus non-Materials-Management departments remain manual. |

---

## 4. Complete Review of All 23 `manual_only` Requirements (Section 18)

All 23 `manual_only` requirements were reviewed for any legitimately newly available public automation route (respecting `robots.txt`, access/copyright policies, and never counting a homepage or shared portal as an independent automated adapter). **0 of 23** qualified for promotion to automated collection:

| # | Key | Group | Checked Date | Live / Policy Evidence (2 Dec 2026 IST) | Classification Decision |
| ---: | --- | --- | --- | --- | --- |
| 1 | `defence-eproc` | National & State | `2026-12-02` | `18:28 IST`: `ROBOTS_UNVERIFIED` on `defproc.gov.in/robots.txt`; search is CAPTCHA-gated. | Keep `manual_only` |
| 2 | `ireps` | National & State | `2026-12-02` | `18:28 IST`: `ROBOTS_DISALLOWED` by `ireps.gov.in/robots.txt`. | Keep `manual_only` |
| 3 | `hites` | National & State | `2026-12-02` | `18:28 IST`: `hllhites.com/tenders/tender` returned a `17,137`-byte client-side SPA shell (`0` PDFs, `0` rendered tender titles). | Keep `manual_only` |
| 4 | `pgimer-chandigarh` | Punjab & Chandigarh | Policy-verified | Institutional portal requires prior permission for website links/reuse; CPPP org search requires CAPTCHA (covered separately via GeM buyer queries). | Keep `manual_only` |
| 5 | `gmc-amritsar` | Punjab & Chandigarh | `2026-12-02` | `18:28 IST`: Wix page uses non-HTTP `wix:document://` URIs in static HTML with only 2 consumables NIQ rows. | Keep `manual_only` |
| 6 | `aims-mohali` | Punjab & Chandigarh | `2026-12-02` | `18:28 IST`: `aimsmohali.punjab.gov.in` returned `HTTP 302`; Punjab eProcurement under NIC maintenance. | Keep `manual_only` |
| 7 | `phsc` | Punjab & Chandigarh | `2026-12-02` | `18:28 IST`: `phsc.punjab.gov.in` failed TLS/SSL (`SSLError`); Punjab eProcurement under NIC maintenance. | Keep `manual_only` |
| 8 | `punjab-health` | Punjab & Chandigarh | `2026-11-28` | Institutional `robots.txt` inconclusive; state bids publish on Punjab eProcurement (under NIC maintenance). | Keep `manual_only` |
| 9 | `hbch-punjab` | Punjab & Chandigarh | `2026-11-28` | Hosted on `tmc.gov.in` (prior permission required per `tmc.gov.in/TERMPOLI`); CPPP lists unit bids. | Keep `manual_only` |
| 10 | `aiims-bathinda` | Punjab & Chandigarh | Policy-verified | Institutional policy requires prior permission for automated reuse. | Keep `manual_only` |
| 11 | `rpgmc-tanda` | Himachal Pradesh | `2026-12-02` | `rpgmc.ac.in/tenders/` timed out; HP eTenders under NIC maintenance. | Keep `manual_only` |
| 12 | `slbsgmch-nerchowk` | Himachal Pradesh | `2026-12-02` | `slbsgmchmandi.com/noticeboard` failed TLS certificate verification. | Keep `manual_only` |
| 13 | `gmc-hamirpur` | Himachal Pradesh | `2026-12-02` | `rgmchamirpur.org/robots.txt` returned `HTTP 302`. | Keep `manual_only` |
| 14 | `nhm-himachal` | Himachal Pradesh | `2026-12-02` | `nhm.hp.gov.in/robots.txt` returned `HTTP 403`. | Keep `manual_only` |
| 15 | `himachal-district-hospitals` | Himachal Pradesh | `2026-12-02` | `dduzhshimla.hp.gov.in/robots.txt` returned `HTTP 403`; no statewide district register exists. | Keep `manual_only` |
| 16 | `hmscl` | Haryana | `2026-12-02` | `18:28–18:30 IST`: Checked `/Notices.aspx`, `/Page.aspx?slug=equipment-procurement`, and `/Page.aspx?slug=equipment-tenders` (`Active` and `All Published` filters) — **`0 tender(s) found`** (`Showing 0–0 of 0`). | Keep `manual_only` |
| 17 | `bps-gmc` | Haryana | `2026-12-02` | `18:28–18:29 IST`: Homepage responded (`1.09 MB`), but Tender menu links to `bpsgmckhanpur.haryanaeprocurement.gov.in` and homepage quotation entries use ASP.NET JS postbacks (`news-details.aspx` with no query IDs or direct PDFs). | Keep `manual_only` |
| 18 | `haryana-medical-education` | Haryana | Policy-verified | `dmer.haryana.gov.in` Copyright Policy requires permission to reproduce; links to Haryana eProcurement. | Keep `manual_only` |
| 19 | `hnbumu` | Uttarakhand | `2026-12-02` | `hnbumu.ac.in/tenders.html` lists only university Act, governance minutes, and newsletters (`0` tenders). | Keep `manual_only` |
| 20 | `gmc-kathua` | Jammu & Kashmir | `2026-12-02` | `18:28–18:29 IST`: `tenders.php` renders `"Committees - GMC Kathua"` with 3 tuck-shop/cafeteria auction PDFs and 1 untitled/undated GeM PDF link. | Keep `manual_only` |
| 21 | `gmc-baramulla` | Jammu & Kashmir | `2026-12-02` | `18:28 IST`: `/notifications` returned a client-side shell (`0` PDFs, `0` tender rows in static HTML). | Keep `manual_only` |
| 22 | `gmc-doda` | Jammu & Kashmir | `2026-12-02` | `18:28 IST`: `gmcdoda.in` failed DNS resolution (`gaierror`); no dedicated institutional register. | Keep `manual_only` |
| 23 | `jk-district-hospitals` | Jammu & Kashmir | `2026-11-28` | Fragmented across JK eTenders district branches; no statewide institutional register. | Keep `manual_only` |

---

## 5. Verification Evidence & Preserved Invariants

Executed against isolated PostgreSQL test database (`TEST_DATABASE_URL=postgresql+psycopg:///criticalcare_test`):

```bash
source scripts/local.sh && cd backend && \
env -u LC_ALL -u LANG LC_ALL=C TEST_DATABASE_URL=postgresql+psycopg:///criticalcare_test \
  .venv/bin/pytest tests/test_sources_phase11.py tests/test_sources_phase10.py \
  tests/test_sources_phase9.py tests/test_adapters.py tests/test_hll_adapter.py \
  tests/test_punjab_institutions.py tests/test_skims_adapter.py \
  tests/test_institutional_adapters.py tests/test_jkmscl_adapter.py \
  tests/test_kcgmc_adapter.py tests/test_rishikesh.py tests/test_gem.py \
  tests/test_gem_phase4.py tests/test_gem_regional.py \
  tests/test_nic_organisation_listings.py tests/test_phase4_coverage.py \
  tests/test_phase5_regional_adapters.py tests/test_discovery_benchmark.py -q
```

- **Result**: **`191 passed, 0 failed`** (`3.70s`), including **5 new Phase 11 regression tests** in [`backend/tests/test_sources_phase11.py`](../backend/tests/test_sources_phase11.py) and zero regressions across Phase 9, Phase 10, and adapter suites.
- **Policy Invariants Verified**:
  - `aiims-jammu`: `user_disabled`, **`88`** observations intact, excluded from `ADAPTERS`.
  - `tmc`: `permission_required`, `tmc.gov.in` untouched.
  - Zero CAPTCHA, auth, or `robots.txt` bypasses; zero new comprehensive scan started; all `251` completed + `28` remaining NIC pages in scan `6079ca6c` preserved intact.
