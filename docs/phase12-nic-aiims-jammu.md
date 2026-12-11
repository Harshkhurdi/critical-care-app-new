# Phase 12 (Phases 5 & 8): NIC/State Portal Recovery (GePNIC 2X), Expanded Buyer-Organisation Filters, and Mandatory AIIMS Jammu Dedicated Connector

Evaluated on **6 December 2026 IST (`04:08–04:26 IST`)** in `/Users/harshkhurdi/Documents/critical-app` using single polite, `robots.txt`-compliant live checks, live PostgreSQL read-only audits (`criticalcare`), and automated regression suite [`backend/tests/test_nic_and_aiims_jammu.py`](../backend/tests/test_nic_and_aiims_jammu.py).

---

## 1. Live Availability Recheck of All 8 NIC / State Portals (6 Dec 2026 IST)

Each of the 8 NIC GePNIC portals received **one polite, `robots.txt`-compliant check** via `critical_app.adapters.public_http`:

| Source Key | Legacy Endpoint Checked | Exact Timestamp (IST) | Live Result | Recovered? | Real Listing & Search Validation |
| --- | --- | --- | --- | :---: | --- |
| `hp-etenders` | `https://hptenders.gov.in/nicgep/app` | `2026-12-06T04:08:22+05:30` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | Reported immediately to `@exp-docs-geo-backlog` (board `#96`) so GMC Chamba `2026_GMCC_148679_1` check was not duplicated. |
| `cppp` | `https://eprocure.gov.in/eprocure/app` | `2026-12-06T04:08:26+05:30` | `TIMEOUT` (exceeded 15s response limit) | **No** | Preserved cleanly; not retried. |
| `cppp-epublish` | `https://eprocure.gov.in/epublish/app` | `2026-12-06T04:08:34+05:30` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | Still under NIC emergency maintenance. |
| **`punjab-eproc`** | `https://eproc.punjab.gov.in/nicgep/app` → `/` + `/nggepnic_home_service/` | `2026-12-06T04:08:39+05:30` | **Migrated to GePNIC 2X** (`HTTP 200`, `46,120 B` login shell on `/nicgep/app`; live Vue SPA on `/`) | **Yes (Partial — GePNIC 2X)** | Live-validated `POST /nggepnic_home_service/home/get-home-page-active-tenders` (**20 live notices**: 10 latest tenders incl. `PILBS/2025/TENDER/0033` + 10 corrigenda; `5,702 B`, zero CAPTCHA) and `POST /activesearch/get-org-list-active` (**65** active orgs, incl. `Department of Health and Family Welfare` [17 sub-depts] and `Department of Medical Education and Research` [6 sub-depts]). Closing Date, Organisation Search, and Active Search explicitly enforce CAPTCHA (`HTTP 400`). |
| `chandigarh-etenders` | `https://etenders.chd.nic.in/nicgep/app` | `2026-12-06T04:08:40+05:30` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | Still under NIC emergency maintenance. |
| `haryana-etenders` | `https://etenders.hry.nic.in/nicgep/app` | `2026-12-06T04:08:40+05:30` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | Confirmed `Announcement.html` notice: *"Due to an emergency situation, the portal is currently under maintenance... All affected tenders will be extended as per the defined System Malfunctioning Process."* |
| `jk-etenders` | `https://jktenders.gov.in/nicgep/app` | `2026-12-06T04:08:44+05:30` | `REDIRECT_DISALLOWED` (`HTTP 302` → `Announcement.html`) | **No** | Still under NIC emergency maintenance. |
| **`uttarakhand-etenders`** | `https://uktenders.gov.in/nicgep/app` → `/` + `/nggepnic_home_service/` | `2026-12-06T04:08:47+05:30` | **Migrated to GePNIC 2X** (`HTTP 200`, `46,213 B` login shell on `/nicgep/app`; live Vue SPA on `/`) | **Yes (Partial — GePNIC 2X)** | Live-validated `POST /nggepnic_home_service/home/get-home-page-active-tenders` (**20 live notices**: 10 latest tenders incl. GMC Haldwani `GMCHLD/EPro/Hospital Canteen/26-27/415` + 10 corrigenda; `4,957 B`, zero CAPTCHA) and `POST /activesearch/get-org-list-active` (**371** active orgs, verifying exact UK medical college, DME, DGHFW, NHM, HNBUMU, and district hospital strings). Closing Date, Organisation Search, and Active Search explicitly enforce CAPTCHA (`HTTP 400`). |

### Key Discovery: NIC Migration from Legacy GePNIC (`/nicgep/app`) to Next-Gen GePNIC 2X (`GePNIC_2X_Home_UI`)

On recovered portals (`punjab-eproc` and `uttarakhand-etenders`), NIC replaced the legacy Tapestry landing page with a Vue SPA at `/` backed by `/nggepnic_home_service/`:
- **Legacy `/nicgep/app`** now renders ONLY the authenticated **User Login form** (`form#WebRightMenuLogin` with a login CAPTCHA).
- **Legacy `/nicgep/app?page=FrontEndListTendersbyDate&service=page` and `FrontEndTendersByOrganisation`** now return an `HTTP 200` Tapestry error page (`"Your session in the client area has expired. ... Click here to Re-Login"`).
- **GePNIC 2X public unauthenticated endpoints (strictly `robots.txt`-checked, zero CAPTCHA/auth bypass)**:
  - `GET /nggepnic_home_service/home/getToken` → `HTTP 200 "Server is up"` (initializes anonymous session cookie).
  - `POST /nggepnic_home_service/home/get-home-page-active-tenders` (`{}`) → `HTTP 200 application/json` returning `latestTenders.latestTendersList` (10) and `latestCorregendum.latestCorregendumList` (10).
  - `POST /nggepnic_home_service/activesearch/get-org-list-active` (`{}`) → `HTTP 200 application/json` returning the official registered organisation list (`65` active PB orgs; `371` active UK orgs).
- **GePNIC 2X strictly CAPTCHA-gated endpoints (NEVER bypassed — cleanly classified as `CAPTCHA_REQUIRED`)**:
  - `POST /nggepnic_home_service/activesearch/tender-auction-by-closing-list` → `HTTP 400 VALIDATION FAILED {"error-details":{"captcha":"captcha not found in server session"}}`.
  - `POST /nggepnic_home_service/rightmenu/tenders-organisation-list` → `HTTP 400 VALIDATION FAILED {"error-details":{"captcha":"captcha not found in server session"}}`.
  - `POST /nggepnic_home_service/activesearch/active-tender-list` → `HTTP 400 VALIDATION FAILED {"error-details":{"captcha":"captcha not found in server session"}}`.

### Live Adapter Validation After Upgrade (`nic_portal.py`, `2026-12-06 04:21 IST`)

- `ADAPTERS["punjab-eproc"].fetch(plan()[0])` → **20 live notices** (10 tenders, 10 corrigenda, `5,702 B`, `GePNIC 2X` scope limit).
- `ADAPTERS["uttarakhand-etenders"].fetch(plan()[0])` → **20 live notices** (10 tenders, 10 corrigenda, `4,957 B`, `GePNIC 2X` scope limit).
- `ADAPTERS["punjab-eproc"].fetch(plan_deep()[0])` and `ADAPTERS["uttarakhand-etenders"].fetch(plan_deep()[0])` → cleanly raised `FetchError("AUTH_REQUIRED", "The legacy NIC endpoint returned a session-expired re-login page (migrated GePNIC 2X portals require interactive CAPTCHA on new search routes).")` rather than misreporting `PARSE_ERROR`.

---

## 2. Expanded Buyer-Organisation Filters & 7-State Error Classification

Updated [`backend/critical_app/adapters/nic_organisations.py`](../backend/critical_app/adapters/nic_organisations.py) and [`backend/critical_app/adapters/nic_portal.py`](../backend/critical_app/adapters/nic_portal.py):

### Expanded `ORGANISATIONS` Registry (All Existing Ordinals Strictly Preserved)

| Portal | Preserved Existing Ordinals | Newly Appended Buyer-Organisation Filters (Ordinals) | Total Filters |
| --- | --- | --- | ---: |
| `hp-etenders` | `200` `medical-education` (DMER), `201` `medical-services` (HPMSCL), `202` `health-department` (DHFW) | `203` `nhm-himachal`, `204` `igmc-shimla`, `205` `rpgmc-tanda`, `206` `slbsgmch-nerchowk`, `207` `gmc-chamba`, `208` `gmc-hamirpur`, `209` `gmc-nahan` | **10** |
| `uttarakhand-etenders` | `200` `base-hospital-kotdwar`, `201` `nhm`, `202` `medical-health` (DGHFW), `203` `gmc-haldwani`, `204` `gmc-rudrapur`, `205` `gmc-doon` | Live-verified exact GePNIC 2X strings: `206` `medical-education` (`Director (Medical Education)`), `207` `gmc-srinagar-garhwal` (VCSG), `208` `gmc-almora` (SSJ), `209` `gmc-haridwar`, `210` `gmc-pithoragarh`, `211` `hnbumu`, `212` `uk-health-systems`, `213` `base-hospital-haldwani`, `214` `coronation-hospital-dehradun`, `215` `district-hospital-haridwar`, `216` `district-hospital-almora`, `217` `bd-pandey-nainital`, `218` `base-hospital-almora` | **19** |
| `punjab-eproc` | *(new)* | Live-verified exact GePNIC 2X strings: `200` `health-department` (`Department of Health and Family Welfare`, parent of 17 depts incl. PHSC, NHM, ESI, District Hospitals), `201` `medical-education` (`Department of Medical Education and Research`, parent of BFUHS, AIMS Mohali, GMC Patiala, PILBS), `202` `phsc` (`Punjab Health System Corporation`), `203` `nhm-punjab`, `204` `bfuhs`, `205` `aims-mohali`, `206` `pilbs-mohali` | **7** |
| `chandigarh-etenders` | *(new)* | `200` `chandigarh-admin` (`Chandigarh Administration`), `201` `health-department`, `202` `gmch-sector32`, `203` `gmsh-sector16` | **4** |
| `haryana-etenders` | *(new)* | `200` `haryana-government` (`Haryana Government`), `201` `haryana-board-corporation` (`Haryana Board Corporation`), `202` `hmscl`, `203` `health-department`, `204` `medical-education` (DMER), `205` `pgims-rohtak`, `206` `nhm-haryana` | **7** |
| `jk-etenders` | *(new)* | `200` `health-medical-education` (`Health and Medical Education`), `201` `jkmscl`, `202` `skims`, `203` `gmc-jammu`, `204` `gmc-srinagar`, `205` `nhm-jk` | **6** |
| `cppp` | *(new)* | `200` `aiims-bathinda`, `201` `aiims-bilaspur`, `202` `aiims-rishikesh`, `203` `aiims-vijaypur`, `204` `aiims-new-delhi` (covers NCI Jhajjar), `205` `pgimer-chandigarh`, `206` `esic`, `207` `tmc` (covers HBCH Mullanpur/Sangrur), `208` `hll-lifecare`, `209` `hites`, `210` `icmr` | **11** |
| **Total** | **9 preserved** | **55 newly configured filters (+ 20 verified `ORGANISATION_ALIASES` groups)** | **64** |

### Complete NIC Outcome & Failure-Mode Discrimination

| Portal Condition | Detection Mechanism | Resulting Behavior / `FetchError.error_code` |
| --- | --- | --- |
| **Genuine empty result** | Closing Today/7-Day `<span class="error">No Tenders found.</span>` with exact official scope header and no `#table`; OR organisation absent from public default index | Returns `FetchedPage([], ...)` with explicit observed `scope_limit` (never an error) |
| **Maintenance (302 redirect)** | HTTP `302` with `Location: .../Announcement.html` | `REDIRECT_DISALLOWED` (exact `Announcement.html` detail preserved) |
| **Maintenance (HTTP 200 HTML)** | `MAINTENANCE_MARKERS` (`portal is currently under maintenance`, `System Malfunctioning Process`, `page-under-maintenance`, etc.) | `SOURCE_UNAVAILABLE` (transient, distinct from `PARSE_ERROR`) |
| **Timeout** | Socket / response deadline exceeded (`8s` / `15s`) | `TIMEOUT` |
| **CAPTCHA** | Legacy HTML CAPTCHA inputs (`has_captcha()`) OR GePNIC 2X JSON `HTTP 400` with `"captcha"` in `error-details` | `CAPTCHA_REQUIRED` |
| **Authentication / login / expired session** | `WebRightMenuLogin` login gate (without GePNIC 2X public API fallback), legacy Tapestry `"Your session in the client area has expired"` / `"Click here to Re-Login"`, or GePNIC 2X `HTTP 401` | `AUTH_REQUIRED` |
| **Rate limiting** | `HTTP 429` or `HTTP 503` with `Retry-After` header | `RATE_LIMITED` (preserving parsed `retry_after_seconds`) |
| **Layout / schema change** | Non-maintenance, non-CAPTCHA, non-auth HTTP 200 with missing/altered table headers, row counts, or malformed JSON | `PARSE_ERROR` |

---

## 3. Mandatory AIIMS Jammu Dedicated Completion (Phase 8)

### Live Legal & Technical Investigation of `www.aiimsjammu.edu.in` (`2026-12-06 04:13–04:14 IST`)

| Check | Endpoint | Observed Live Result | Policy / Legal Assessment |
| --- | --- | --- | --- |
| `robots.txt` | `https://www.aiimsjammu.edu.in/robots.txt` | `HTTP 200` (`2,875 B`): `User-agent: * / Content-Signal: search=yes,ai-train=no,use=reference / Allow: /`, plus `Disallow: /wp-admin/ ...`, `Allow: /wp-content/uploads/`. Named AI training crawlers (`GPTBot`, `ClaudeBot`, etc.) disallowed. | **Explicitly PERMITS** local deterministic search/reference indexing (`CriticalCareTenderIntelligence/0.1`, zero hosted AI/training use) for `/tenders-new/`, `/all-quotations/`, `/open-tenders/`, and `/wp-content/uploads/`. |
| Terms / Privacy Policy | `https://www.aiimsjammu.edu.in/privacy-policy/` & site footer | `HTTP 200` (`516,963 B`). Text explicitly governs only *"the mobile applications (Apps) that are hosted at AIIMS Jammu Mobile App Account in Google Play Store and Apple App Store"*. Website footer contains no web-reproduction prohibition. | **No website crawling or linking prohibition** (unlike `tmc.gov.in/TERMPOLI`, `esic.gov.in/copyright-policy`, or `aiimsbathinda.edu.in/WebsitePolicy.aspx`). |
| Current Tenders | `https://www.aiimsjammu.edu.in/tenders-new/` | `HTTP 200` (`554,687 B`), `captcha=False`, `table#tablepress-2`: **93 dated rows** (`17.09.2025` through `03.12.2026`) + 1 archive link row (`Previous Tenders` → `/open-tenders/`). | **Fully automatable.** Contains **88/88 exact overlap** with preserved historical observations + **5 new notices** (`29.11.2026`–`03.12.2026`), **7** critical-care equipment candidates, **47** GeM bid-document IDs, and **10** rows with inline corrigendum links. |
| All Quotations | `https://www.aiimsjammu.edu.in/all-quotations/` | `HTTP 200` (`517,669 B`), `captcha=False`, `table#tablepress-7`: **23 dated rows** + 1 navigation row (`Previous Quotations`). | **Fully automatable.** Covers NIQs and Call-for-Objection (CFO) notices (`0` critical-care matches on 6 Dec; `5` CFOs classified cleanly as `supplemental`). |
| Open Tenders Archive | `https://www.aiimsjammu.edu.in/open-tenders/` | `HTTP 200` (`641,187 B`), `captcha=False`, `<table class="tafe-table ">`: **216 archive rows** (`28.05.2022`–`25.08.2025`). | **Fully automatable** in Deep/Comprehensive scope (`7` historical critical-care candidates, `173` GeM doc IDs, `66` canonical GeM refs; gracefully tolerates `"Dummy Date"` and rejects external SharePoint / malformed hrefs into `unreviewed_related_count`). |
| Procurements | `https://www.aiimsjammu.edu.in/procurements/` | `HTTP 200` (`504,135 B`), empty Elementor placeholder (`"You need to add a widget..."`). | No tender data; intentionally excluded from adapter. |
| Direct PDF Retrieval | `https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10167158-3.pdf` | `HTTP 200` (`161,208 B`, valid `%PDF-` header), `captcha=False`. | **First-party PDFs directly retrievable** under `robots.txt` (`Allow: /wp-content/uploads/`). |

### Why `aiims-jammu` Was Previously `user_disabled`

Audit of git history, `docs/final-requirements-matrix.md`, `docs/phase8-source-capability.md`, and backend guards confirmed that `aiims-jammu` was **never** blocked by `robots.txt`, CAPTCHA, or institutional terms — it had been disabled by an earlier manual user-policy exclusion (`user_disabled`) while preserving the 88 notices captured on 23 November 2026.

### Implemented Dedicated Connector: [`backend/critical_app/adapters/aiims_jammu.py`](../backend/critical_app/adapters/aiims_jammu.py)

Per coordinator decision `#98` (**A1 — Restore & Enable per Phase 8 mandate**, coordinated across Wave 1 / Wave 2 to prevent file conflicts):
- **Adapter**: `AIIMSJammuAdapter` (singleton `ADAPTER`), `plan()` = `tenders-new` + `all-quotations`, `plan_deep()` / `plan_comprehensive()` adds `open-tenders-archive`.
- **88 Historical Observations Preserved 100%**:
  - Live comparison against PostgreSQL confirmed **`88 / 88` exact `observation_key` match** (`0` missing, `0` orphaned, `+5` new notices through `03.12.2026`).
  - `persist()` uses strictly append-only `INSERT INTO source_observations ... ON CONFLICT (source_key, observation_key, content_hash) DO NOTHING` — never deletes or overwrites historical procurement records.
- **Cross-Source Deduplication with GeM & Historical Missed-Tender Regression (`GEM/2026/B/8275287`)**:
  - Extracts both explicit `GEM/YYYY/[BR]/NNNNN` / NIC references AND GeM bid-document IDs from institutional PDF filenames (`GeM-Bidding-10167158-3.pdf` → `10167158`, `GeM-Bidding-10183834.pdf` → `10183834`, `Final-GeM-Bidding-10137208.pdf` → `10137208`, `GeM-Bidding-9925584.pdf` → `9925584`).
  - All 4 active AIIMS Jammu critical-care bids cleanly map onto their canonical GeM records (`10167158` ↔ **`GEM/2026/B/8275287`**, `10183834` ↔ `GEM/2026/B/8289539`, `10137208` ↔ `GEM/2026/B/8249367`, `9925584` ↔ `GEM/2026/B/8064986`), linking observations without creating duplicate tenders.
  - Standalone cancellations, corrigenda, and Call-for-Objection notices are classified `supplemental` (`categories=[]`), while original equipment notices that have inline corrigendum links appended inside the title cell retain their equipment signal and record `corrigendum_link_count`.
  - All new institutional candidates enter strictly gated at `review_state='review'`, `procurement_status='unknown'`, `deadline=NULL`, `deadline_verified=false`, `tender_items.classification='review'`.

### Wave 2 Integration Activation Checklist (for `@coordinator`)

Because Wave 1 peers own `overview.py`, `auto_verify.py`, `scans_worker.py`, `attachments.py`, `listings.py`, and `source_requirements.py`, `AIIMSJammuAdapter` is implemented, tested, and live-validated in Wave 1 with zero merge conflicts. To complete Wave 2 activation:

1. **Register adapter & document route**:
   - `backend/critical_app/adapters/__init__.py`: import `ADAPTER as AIIMS_JAMMU_ADAPTER` from `.aiims_jammu` and register `"aiims-jammu": AIIMS_JAMMU_ADAPTER` in `ADAPTERS`.
   - `backend/critical_app/auto_verify_sources.py`: wire `aiims_jammu.document_route` into `document_route()` and add `"aiims-jammu"` to `AUTOMATIC_SOURCES` / `INSTITUTION_LISTINGS`.
2. **Lift `user_disabled` / `source_key <> 'aiims-jammu'` guards (10 backend files)**:
   - `backend/critical_app/source_requirements.py:228` (remove `excluded` branch for `aiims-jammu`; add `aiims-jammu` discovery methods; update `key in ORGANISATIONS` in `discovery_methods(key)`).
   - `backend/critical_app/overview.py:593, 875` (remove hardcoded `source_disabled = source_key == "aiims-jammu"` and `authority.source_key<>'aiims-jammu'`).
   - `backend/critical_app/auto_verify.py:248, 455, 707, 1107, 1132, 1455` (remove `aiims-jammu` skip filters).
   - `backend/critical_app/auto_verify_evidence.py:276` (remove `INSTITUTION_EXCLUDED` branch).
   - `backend/critical_app/scans_worker.py:232` (remove `t.source_key<>'aiims-jammu'`).
   - `backend/critical_app/attachments.py:225, 522, 579, 1063` (remove `aiims-jammu` exclusions).
   - `backend/critical_app/verification_recovery.py:119, 231` (remove `aiims-jammu` exclusions).
   - `backend/critical_app/standalone_import.py:50` & `submission_windows.py:14` & `coverage_matrix.py:109-110`.
   - `backend/critical_app/adapters/listings.py:84-104` (keep or retire `excluded_institution` on non-Jammu adapters as desired; `aiims_jammu.py` never calls it).
3. **Reconcile historical test assertions (8 test files)**:
   - `backend/tests/test_sources_phase9.py:206, 208` (`len(rows)` & `aiims-jammu` classification)
   - `backend/tests/test_sources_phase10.py:215-217, 257` (`len(REQUIRED)`, `len(ADAPTERS)`, `aiims-jammu`)
   - `backend/tests/test_sources_phase11.py:201-203, 240` (`len(REQUIRED)`, `len(ADAPTERS)`, `aiims-jammu`)
   - `backend/tests/test_adapters.py:81` (`"aiims-jammu" not in ADAPTERS`)
   - `backend/tests/test_institutional_adapters.py:97-98` (`"aiims-jammu" not in ADAPTERS` / `AUTOMATIC_SOURCES`)
   - `backend/tests/test_status_classification.py:87, 392-394, 602-604, 804-806` (switch `source_disabled` fixture to a synthetic disabled source key)
   - `backend/tests/test_insights.py:12-14` & `backend/tests/test_workflow_phase12.py:114-153, 269, 349` (update disabled-source fixture key)

---

## 4. Verification Evidence & Preserved Invariants

- **Targeted Pytest Suite** (`cd backend && env -u LC_ALL -u LANG LC_ALL=C PGHOST=/Users/harshkhurdi/Documents/critical-app/.runtime/pg-socket PGPORT=55432 PGUSER=criticalcare TEST_DATABASE_URL=postgresql+psycopg:///criticalcare_test .venv/bin/python -m pytest -q tests/test_nic_and_aiims_jammu.py tests/test_cppp_closing.py tests/test_nic_organisation_listings.py tests/test_nic_chamba.py tests/test_adapters.py tests/test_institutional_adapters.py tests/test_discovery_benchmark.py tests/test_phase4_coverage.py`):
  - **`14 / 14`** new Phase 12 regression tests in [`backend/tests/test_nic_and_aiims_jammu.py`](../backend/tests/test_nic_and_aiims_jammu.py) **PASSED**.
  - **`101 passed`** across NIC, AIIMS Jammu, institutional, benchmark, and coverage suites; the only `3` failures when running `tests/test_sources*.py` are the expected Wave-1 `assert 87 == 82` assertions in `test_sources_phase9/10/11.py` caused by `@exp-regional-sources` adding 5 authorities to `REQUIRED` (queued for Wave 2 reconciliation per board `#101`).
- **Live Validation (`2026-12-06 04:21–04:23 IST`)**:
  - `punjab-eproc` & `uttarakhand-etenders` GePNIC 2X `latest-home`: **20 live notices each**, `AUTH_REQUIRED` on expired legacy org endpoints.
  - `AIIMSJammuAdapter` across all 3 pages: **332 live notices parsed cleanly** (`93` `tenders-new` + `23` `all-quotations` + `216` `open-tenders-archive`), **88/88 exact key overlap** with historical PostgreSQL observations.
- **Live PostgreSQL Integrity Confirmed (Read-Only)**:
  - `source_observations` for `aiims-jammu`: **`88` rows intact (`88` distinct keys, `8` distinct tenders)**, **`0` scan pages** added during Wave 1.
  - `GEM/2026/B/8275287`: `open`, `confirmed`, `2026-12-17 18:00+05:30`, `https://bidplus.gem.gov.in/showbidDocument/10167158` intact.
  - Zero CAPTCHA, auth, or `robots.txt` bypasses; zero git pushes.
