# Phase 12 Comprehensive Regional & National Institutional Source Investigation & Automation Expansion

Evaluated live on **6 December 2026 (`04:08–04:24 IST`)** in `/Users/harshkhurdi/Documents/critical-app` using single polite, `robots.txt`-verified checks (`critical_app.adapters.public_http`), live PostgreSQL (`criticalcare`) measurements, and isolated regression tests ([`backend/tests/test_regional_expansion.py`](../backend/tests/test_regional_expansion.py)).

All access rules were strictly enforced: **zero** CAPTCHA bypasses, **zero** `robots.txt` overrides, **zero** authentication bypasses, **zero** scraping of copyright/reproduction-restricted portals, and **zero** conflation of shared GeM/CPPP/NIC routes with direct institutional adapters.

---

## 1. Executive Summary & Measured 87-Authority Matrix (6 Dec 2026 IST)

Expanding [`backend/critical_app/source_requirements.py`](../backend/critical_app/source_requirements.py) to include **5 newly investigated authorities** (`pilbs-mohali`, `bbmb-nangal`, `mamc-agroha`, `esic-baddi`, `esic-rudrapur`) brings the tracked matrix from **82 → 87** authorities.

Across all manual-only, partial, unavailable, and newly investigated authorities, **4 genuinely automatable, robots-permitted, policy-clean public institutional tender registers** were discovered, implemented in [`backend/critical_app/adapters/regional_institutions.py`](../backend/critical_app/adapters/regional_institutions.py), and live-validated:

1. **`hites`** — **HITES (HLL Infra Tech Services Ltd.)** via its public unauthenticated JSON API (`https://api.hllhites.com/hites/service/website/tender` + `tenderFile`) returning **55 live active tenders**, including **4 active 21 Dec 2026 CCHB critical-care bids** (`GEM/2026/B/8304209` ICU Ventilator, `GEM/2026/B/8302514` & `GEM/2026/B/8302296` Multipara Monitors, `GEM/2026/B/8302151` Syringe Infusion Pump) and `GEM/2026/B/8358375` (AIIMS Rewari, Haryana) with verified `%PDF-1.4` attachments.
2. **`aims-mohali`** — **AIMS Mohali (Punjab Priority 1)** via its canonical `/en/tenders/` register behind the root `302` redirect (**23 live dated table rows** through 2 Dec 2026, **22 first-party PDFs**, zero copyright restriction).
3. **`aimss`** — **AIMSS Chamiana (Himachal Pradesh)** via `https://aimsschamiana.edu.in/tender.php` (**10 live `.tender-card` notices**, **10 first-party PDFs** including 2026 medical equipment procurement and cancellation notices).
4. **`rpgmc-tanda`** — **Dr. RPGMC Tanda (Himachal Pradesh)** via `https://rpgmc.ac.in/tenders/` (recovered from its 2 Dec timeout; **49 live dated table rows** including 2026/2025 medical equipment PDFs, with honest note of ~15s host latency).

### Exact Live Distribution (`read_source_requirements()` on `criticalcare`, 6 Dec 2026 `04:24 IST`)

| Classification | Count | Breakdown / Notes |
| --- | ---: | --- |
| `automated_validated` | **10** | `gem`, `gem-global`, `aiims-bilaspur`, `igmc-shimla`, `gmc-chamba`, `uhsr-rohtak`, `kcgmc-karnal`, `shkm-gmc`, `aiims-rishikesh`, `jkmscl` |
| `automated_partial` | **17** | 8 NIC portals + 5 existing partial institutional adapters (`hll`, `icmr`, `gmc-patiala`, `nhm-punjab`, `skims`) + **4 newly implemented institutional adapters** (`hites`, `aims-mohali`, `aimss`, `rpgmc-tanda`, exported in `REGIONAL_ADAPTERS` for Wave 2 `ADAPTERS` wiring) |
| `shared_publication` | **24** | Verified shared state-portal/parent-institution publication routes (never counted as direct institutional adapters) |
| `permission_required` | **15** | Strictly withheld due to explicit reproduction/hyperlink permission clauses (`pilbs-mohali`, `aiims-bathinda`, `tmc`, `hbch-punjab`, `esic`, `esic-punjab-chandigarh`, `esic-haryana`, `esic-baddi`, `esic-rudrapur`, `gmch-sector32`, `pgimer-satellites`, `aiims-central`, `aiims-nci-jhajjar`, `haryana-health`, `haryana-medical-education`) |
| `manual_only` | **19** | Honestly retained where `robots.txt` disallows/fails, TLS fails, host returns 403, listing is empty/JS-only/Wix/DNS-dead, or search is CAPTCHA-gated (includes newly investigated `bbmb-nangal` and `mamc-agroha`) |
| `temporarily_unavailable` | **1** | `gmsh-sector16` (`chdpr.gov.in/robots.txt` still `HTTP 500` at `04:09:49 IST`) |
| `user_disabled` | **1** | `aiims-jammu` (guard preserved untouched in Wave 1 pending `@coordinator`'s Wave 2 activation per board `#98`) |
| `no_relevant_route` / `not_implemented` | **0 / 0** | Every authority has live-verified evidence |
| **Total** | **87** | **27 unique adapters** once Wave 2 wires `REGIONAL_ADAPTERS` (+ `aiims-jammu` → **28**) |

---

## 2. Region-Wise Coverage Summary

| Region / Group | Total | Automated Validated | Automated Partial | Shared Publication | Permission Required | Manual Only | Temp. Unavail. | User Disabled |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **National & State Portals** | 17 | 2 | 11 | 0 | 2 | 2 | 0 | 0 |
| **Punjab & Chandigarh** | 19 | 0 | 3 | 3 | 7 | 5 | 1 | 0 |
| **Himachal Pradesh** | 15 | 3 | 2 | 5 | 1 | 4 | 0 | 0 |
| **Haryana** | 13 | 3 | 0 | 3 | 4 | 3 | 0 | 0 |
| **Uttarakhand** | 11 | 1 | 0 | 8 | 1 | 1 | 0 | 0 |
| **Jammu & Kashmir** | 12 | 1 | 1 | 5 | 0 | 4 | 0 | 1 |
| **All Regions Combined** | **87** | **10** | **17** | **24** | **15** | **19** | **1** | **1** |

---

## 3. Explicit Diagnosis: Why Uttarakhand Had 0 Verified Active Tenders (and 6 Dec Live State)

Prior to 3 Dec 2026, Uttarakhand showed **0 Verified Active** tenders in the register. Live database inspection and 6 Dec 2026 source probes explain **both** why it historically stood at 0 and why **2 additional open Uttarakhand critical-care tenders remain outside `Verified Active` today**:

1. **Current Live DB State (6 Dec 2026)**:
   - **`1` Verified Active** (entered via GeM on 3 Dec): **`GEM/2026/B/8346503`** — *Multiparameter patient monitors* (qty **26**), consignee `248001, DG Health and Family Welfare, Dehradun, Uttarakhand`, closing **`2026-12-18 14:00 IST`**, `procurement_status = open`, zero corrigenda.
   - **`2` Open Uttarakhand Critical-Care Tenders Held Out of `Verified Active` by Honest Legal/Amendment Gates**:
     - **`GEM/2026/B/8005002`** (AIIMS Rishikesh / **AIIMS Kichha**, `263148`, *Syringe and infusion pumps*, closing **`2026-12-07 11:00 IST`**): confirmed equipment + verified Uttarakhand geography, but `procurement_status = unknown` because GeM published a **material amendment** (`2026-11-04`, `GEM/2026/B/8005002-C3` superseding buyer terms) flagged `gem_corrigendum_result = extension_with_material_review` / `gem_corrigendum_pending = Unresolved`.
     - **`GEM/2026/B/7925826`** (AIIMS Rishikesh, `249203`, *Multiparameter patient monitors*, closing **`2026-12-22 17:00 IST`**): confirmed equipment + verified Uttarakhand geography, but held on **two** legal guards: (i) `gem_corrigendum_result = extension_with_material_review` (`published_material_amendment` `2026-12-01`) and (ii) `conflict` because AIIMS Rishikesh's `page_id=2525` still displays the original `23-09-2026` closing date while GeM extended it to `22-12-2026`.
   - **5 Older AIIMS Rishikesh Tenders** (`GEM/2026/B/7863818`, `8015198`, `7674064`, `7606056`, `7461682`) all have elapsed deadlines (June–September 2026).

2. **Structural Supply-Side Bottlenecks Across Uttarakhand Institutional Sources (6 Dec 2026)**:
   - **`uktenders.gov.in` (`uttarakhand-etenders`)**: Was offline under NIC maintenance (`HTTP 302 Announcement.html`) from 2 Dec; on 6 Dec (`04:08 IST`, verified by `exp-nic-aiims-jammu`) it migrated to **Next-Gen GePNIC 2X**, where the public active-org list confirms **371 active Uttarakhand organisations** (including DME, MHFW DG Medical Health, NHM UK, GMC Doon/Haldwani/Rudrapur/Haridwar/Pithoragarh, SSJ Almora, VCSG Srinagar Garhwal, HNBUMU, and Base Hospital Kotdwar), but **org-filtered search, closing-date search, and active search strictly enforce CAPTCHA** (`HTTP 400`). Consequently `uttarakhand-etenders` has `146` historical observations (last collected 28 Nov) and `0` linked active tenders.
   - **State Department S3WaaS Portals (`nhm.uk.gov.in`, `health.uk.gov.in`, `medicaleducation.uk.gov.in`)**: All three explicitly carry GIGW/S3WaaS copyright reproduction bans on `/website-policies/` (*"may be reproduced free of charge after taking proper permission by sending a mail to us"*) AND `/notice-category/tenders/` on both `nhm.uk.gov.in` and `health.uk.gov.in` rendered **0 table rows** on 6 Dec 2026.
   - **Medical College Websites**:
     - `gdmcuk.com/tenders/` (GDMC Dehradun): **0 procurement tenders** (only 1 CME PDF and 2 holiday PDFs).
     - `gmchld.org` (GMC Haldwani): **DNS resolution failed** (`gaierror`); live canteen tender observed on GePNIC 2X home feed (`GMCHLD/EPro/Hospital Canteen/26-27/415`).
     - `vcsggmc.org` (VCSG Srinagar Garhwal): **DNS resolution failed** (`gaierror`); active domain `vcsgsrinagar.org/page/tendor` hosts **0 tender PDFs** and explicitly directs bidders to `www.uktenders.gov.in`.
     - `ssjgimsralmora.org/tenders.html` (GMC Almora): administrative PDFs + 1 medical-books EOI only (**0 equipment tenders**).
     - `hnbumu.ac.in/tenders.html`: university Act, council minutes, and newsletters only (**0 tenders**).
     - `esic-rudrapur`: governed by `esic.gov.in` (`robots.txt` `301→302→/404` `ROBOTS_UNVERIFIED` + copyright reproduction permission requirement).
   - **Actionable Upgrade Applied**: `adapters/rishikesh.py` now explicitly tags Kichha Satellite Centre rows with `listing_satellite="aiims-kichha"`, normalizes trailing comma/dot GeM references, and attaches `scope_limit`; `adapters/hll.py` adds Uttarakhand institutional aliases (`gdmc`, `vcsg`, `gmchld`); and `HITESAdapter` now captures national PMSSY-AIIMS / CCHB bids that can deliver into Uttarakhand.

---

## 4. New & Upgraded Adapters Implemented

### 4.1 New Adapters in [`backend/critical_app/adapters/regional_institutions.py`](../backend/critical_app/adapters/regional_institutions.py)

Exported as `REGIONAL_ADAPTERS = {"hites": HITES_ADAPTER, "aims-mohali": AIMS_MOHALI_ADAPTER, "aimss": AIMSS_ADAPTER, "rpgmc-tanda": RPGMC_TANDA_ADAPTER}`:

| Adapter Key | Class / Parser | Live Endpoint | Live 6 Dec Validation | Safety & Honest Scope Limits |
| --- | --- | --- | --- | --- |
| **`hites`** | `HITESAdapter` (`parse_hites_tenders`, `enrich_hites_files`) | `https://api.hllhites.com/hites/service/website/tender` + `tenderFile` | `04:20 IST`: **55 active rows**, **4 critical-care candidates** enriched with verified `%PDF-1.4` URLs (`GEM/2026/B/8304209`, `8302514`, `8302296`, `8302151` closing `2026-12-21`) | Checks both `hllhites.com/robots.txt` and `api.hllhites.com/robots.txt`; caps `tenderFile` at 12 calls/scan; rejects path traversal and external URLs; excludes non-target sites (e.g., AIIMS Bhopal/RIPANS) and `aiims-jammu`; archive/NOA remain manual. |
| **`aims-mohali`** | `AIMS_MOHALI_ADAPTER` (`parse_aims_mohali`) | `https://aimsmohali.punjab.gov.in/en/tenders/` | `04:20 IST`: **23 rows**, **22 first-party PDFs**, 1 supplemental corrigendum, latest date `2026-12-02` | Canonical `/en/tenders/` behind root `302`; `robots.txt` checked; Django AP-style dates mapped strictly to `listed_start_date` (never closing date); excludes auctions/stationery/plans; Punjab eProc & GeM remain separate. |
| **`aimss`** | `AIMSS_ADAPTER` (`parse_aimss`) | `https://aimsschamiana.edu.in/tender.php` | `04:20 IST`: **10 `.tender-card` notices**, **10 first-party PDFs**, 1 cancellation classified `supplemental` | `robots.txt` checked; deduplicates identical Download/View Online PDFs; restricts paths to `/tender/` & `/order/`; cards omit closing dates; HP eTenders & GeM remain separate. |
| **`rpgmc-tanda`** | `RPGMC_TANDA_ADAPTER` (`parse_rpgmc_tanda`) | `https://rpgmc.ac.in/tenders/` | `04:09:53 IST` live capture parsed: **49 dated rows**, **29 first-party PDFs** (including `..pdf` filenames) | `robots.txt` checked; upgrades legacy `http://rpgmc.ac.in/` uploads to `https://`; blocks directory traversal (`..` path segments) while accepting harmless `..pdf` filenames; excludes condemned scrap/vehicle hiring; host has ~15s latency (intermittent `TIMEOUT` at `04:20 IST`). |

### 4.2 Existing Owned Adapters Live-Checked & Upgraded (6 Dec 2026)

| Adapter Key | File | 6 Dec Live Result (`04:09–04:10 IST`) | Phase 12 Upgrades Applied |
| --- | --- | --- | --- |
| **`hll`** | [`adapters/hll.py`](../backend/critical_app/adapters/hll.py) | `OK`, 15 rows on p1 (`109,501` B, 9 live pages) | Expanded `REGION` with `nangal`, `baddi`, `chamiana`, `agroha`, `aimss`, `pilbs`, `bbmb`, `mamc`, `gdmc`, `vcsg`, `gmchld`; added `critical care equipments?` to `PACKAGE`. |
| **`aiims-rishikesh`** | [`adapters/rishikesh.py`](../backend/critical_app/adapters/rishikesh.py) | `OK`, 185 rows (`184,743` B) | Added `listing_satellite="aiims-kichha"` tagging for Kichha Satellite Centre notices, comma/dot GeM ref stripping, and `scope_limit=self.scope` on `fetch()`. |
| **`aiims-bilaspur`** | [`adapters/bilaspur.py`](../backend/critical_app/adapters/bilaspur.py) | `OK`, 100 rows on gem-p1 (`421,255` B); verified 100% live page coverage across 5 pages | Attached `scope_limit=self.scope` on `fetch()`. |
| **`gmc-patiala`** | [`adapters/punjab_institutions.py`](../backend/critical_app/adapters/punjab_institutions.py) | `OK`, 94 rows (`40,106` B) | Verified intact. |
| **`nhm-punjab`** | [`adapters/punjab_institutions.py`](../backend/critical_app/adapters/punjab_institutions.py) | `OK`, 24 rows (`50,124` B) | Verified intact. |
| **`icmr`** | [`adapters/punjab_institutions.py`](../backend/critical_app/adapters/punjab_institutions.py) | `HTTP_ERROR` (`HTTP 500` at `04:09:53 IST`) | Transient server error recorded honestly in `phase9_source_audit.json`. |
| **`skims`** | [`adapters/skims.py`](../backend/critical_app/adapters/skims.py) | `OK`, 20 rows on `imports:1` (`93,213` B) | Verified intact. |
| **`igmc-shimla` / `gmc-chamba` / `uhsr-rohtak` / `kcgmc-karnal` / `shkm-gmc`** | Existing adapters (read-only live check) | All 5 `OK`: IGMC (3), Chamba (14), UHSR (6), KCGMC (193), SHKM (36) | Verified live-healthy on 6 Dec 2026. |

---

## 5. Complete Source-by-Source Live Investigation Log (6 Dec 2026 IST)

### 5.1 Punjab (Priority 1) & Chandigarh UT

| Key | Institution | Probed Endpoint | Live 6 Dec Result (`IST`) | Policy / Robots Finding | Classification |
| --- | --- | --- | --- | --- | --- |
| `aims-mohali` | AIMS Mohali | `https://aimsmohali.punjab.gov.in/en/tenders/` | `04:14–04:20`: `OK` (`57,862` B, 23 rows, 22 PDFs) | `robots.txt` OK; no copyright ban | **`automated_partial` (NEW)** |
| `pilbs-mohali` | PILBS Mohali | `https://pilbs.punjab.gov.in/en/downloads/tenders/` + `/en/terms-condition/copyright-policy/` | `04:14–04:15`: `OK` (165 rows), **copyright ban found** | Prior email permission required for reproduction | **`permission_required` (NEW)** |
| `gmc-patiala` | GMC Patiala | `https://tenders.gmcpatiala.edu.in/` | `04:09:53`: `OK` (94 rows) | `robots.txt` OK; stale Active labels | `automated_partial` |
| `nhm-punjab` | NHM Punjab | `https://nhm.punjab.gov.in/nhmwebsite/tender.php` | `04:09:55`: `OK` (24 rows, 63 links) | `robots.txt` OK; no closing dates | `automated_partial` |
| `aiims-bathinda` | AIIMS Bathinda | `https://aiimsbathinda.edu.in/WebsitePolicy.aspx` + `Procurements.aspx` | `04:13`: `WebsitePolicy.aspx` `OK`; `Procurements.aspx` `302` | Explicit policy: *"Any other proposed use... subject to the approval of AIIMS"* | **`permission_required`** |
| `phsc` | PHSC | `https://phsc.punjab.gov.in/robots.txt` | `04:09:29`: `NETWORK_ERROR` (`SSLError`) | TLS failed; GePNIC 2X lists PHSC org (CAPTCHA search) | `manual_only` |
| `gmc-amritsar` | GMC Amritsar | `https://www.gmc.edu.in/notices` | `04:09:33`: `OK` (`997,764` B, Wix `wix:document://`) | Only 2 consumables NIQs; Wix mixed notices | `manual_only` |
| `bfuhs` | BFUHS Faridkot | `https://bfuhs.ac.in/`, `www.bfuhs.ac.in`, `examination.bfuhs.ac.in/...` | `04:09:36–04:11`: `www` DNS `gaierror`; apex 0 tender links; viewer `404` | Published via `punjab-eproc` (GePNIC 2X active org) | `shared_publication` |
| `ggsmch` | GGSMCH Faridkot | `https://ggsmch.org/` | `04:09:38`: `OK`, links to `404` BFUHS viewer | Published via `punjab-eproc` (BFUHS branch) | `shared_publication` |
| `punjab-dmer` | DMER Punjab | `https://www.punjabmedicaleducation.org/tenders.html` | `04:09:40`: `OK`, legacy 2011–2013 notices only | Published via `punjab-eproc` (GePNIC 2X) | `shared_publication` |
| `punjab-health` | Health Dept Punjab | `https://health.punjab.gov.in/robots.txt` | `04:09:39`: `ROBOTS_UNVERIFIED` | `Crawl-delay: 10` in `robots.txt` | `manual_only` |
| `hbch-punjab` | HBCH Mullanpur/Sangrur | `https://tmc.gov.in/TERMPOLI` | `04:10:32`: `OK` | TMC `TERMPOLI` prohibits reproduction without permission | **`permission_required`** |
| `pgimer-satellites` | PGIMER Sangrur | `https://pgimer.edu.in/` | `04:09:50`: 446 B stub | PGIMER hyperlink/reproduction approval required | `permission_required` |
| `esic-punjab-chandigarh` | ESIC Ludhiana / Chd | `https://www.esic.gov.in/robots.txt` | `04:10:33`: `301→302→/404` `ROBOTS_UNVERIFIED` | ESIC copyright reproduction permission required | `permission_required` |
| `bbmb-nangal` | BBMB Hospital Nangal | `https://bbmb.gov.in/robots.txt` | `04:09:39`: `302` → `error.htm` (`ROBOTS_UNVERIFIED`) | Cannot verify `robots.txt`; monitor CPPP/GeM | **`manual_only` (NEW)** |
| `gmsh-sector16` | GMSH-16 Chandigarh | `https://chdpr.gov.in/robots.txt` | `04:09:49`: `HTTP_ERROR` (`HTTP 500`) | Persistent `robots.txt` 500 since 28 Nov | `temporarily_unavailable` |
| `gmch-sector32` | GMCH-32 Chandigarh | `https://gmch.gov.in/robots.txt` | `04:09:50`: `ACCESS_DENIED` (`HTTP 403`) | 403 + institutional reproduction policy | `permission_required` |
| `pgimer-chandigarh` | PGIMER Chandigarh | `https://pgimer.edu.in/` | `04:09:50`: 446 B stub | Hyperlink/reproduction policy + CPPP CAPTCHA (covered on GeM) | `manual_only` |

### 5.2 Haryana

| Key | Institution | Probed Endpoint | Live 6 Dec Result (`IST`) | Policy / Robots Finding | Classification |
| --- | --- | --- | --- | --- | --- |
| `uhsr-rohtak` | UHSR Rohtak | `https://uhsr.ac.in/tenders` | `04:10:10`: `OK` (6 rows) | Existing validated adapter | `automated_validated` |
| `pgims-rohtak` | PGIMS Rohtak | `https://uhsr.ac.in/tenders` | Covered via `uhsr-rohtak` + GeM | Shared with `uhsr-rohtak` | `shared_publication` |
| `kcgmc-karnal` | KCGMC Karnal | `https://kcgmc.edu.in/Tender/Tender` | `04:10:12`: `OK` (193 rows) | Existing validated adapter | `automated_validated` |
| `shkm-gmc` / `gmc-narnaul` | SHKM Nuh / GMC Narnaul | `https://gmcmewat.ac.in/Tender` | `04:10:14`: `OK` (36 rows) | Existing validated adapter (`gmc-narnaul` shared) | `automated_validated` / `shared_publication` |
| `hmscl` | HMSCL | `https://hmscl.org.in/Page.aspx?slug=equipment-tenders` + `Notices.aspx` | `04:09:40–04:12`: `OK` (**`0 tender(s) found`** in Active & All Published) | Empty portal; Haryana eTenders under NIC maintenance | `manual_only` |
| `mamc-agroha` | MAMC Agroha | `https://mamc.edu.in/robots.txt` | `04:09:42`: `ACCESS_DENIED` (`HTTP 403`) | Automated access denied by host | **`manual_only` (NEW)** |
| `bps-gmc` | BPS GMC Khanpur | `https://bpsgmckhanpur.ac.in/` | `04:09:42`: `OK` (`1.09` MB), ASP.NET postbacks `news-details.aspx` | No direct tender PDFs; Tender links to Haryana eProc | `manual_only` |
| `aiims-nci-jhajjar` | NCI AIIMS Jhajjar | `aiims.edu` / CPPP / GeM | Policy verified | AIIMS New Delhi approval required for reuse | `permission_required` |
| `esic-haryana` | ESIC Faridabad / Gurugram | `https://www.esic.gov.in/robots.txt` | `04:10:33`: `ROBOTS_UNVERIFIED` | ESIC copyright reproduction permission required | `permission_required` |
| `haryana-medical-education` | DMER Haryana | `https://dmer.haryana.gov.in/site/Dmer/tender` | `04:09:43–04:17`: `OK`, 5 expired May–Jun 2025 TPQA/SI rows | Copyright policy requires permission; links to Haryana eProc | **`permission_required`** |
| `haryana-health` | Health Dept Haryana | `https://haryanahealth.gov.in/notice-category/tenders/` | `04:09:46`: `OK`, 1 row | S3WaaS reproduction permission required | `permission_required` |

### 5.3 Himachal Pradesh

| Key | Institution | Probed Endpoint | Live 6 Dec Result (`IST`) | Policy / Robots Finding | Classification |
| --- | --- | --- | --- | --- | --- |
| `aiims-bilaspur` | AIIMS Bilaspur | `https://aiimsbilaspur.edu.in/...` | `04:10:00`: `OK` (100/54/20/100/42 rows across 5 pages) | Existing validated adapter (upgraded `scope_limit`) | `automated_validated` |
| `igmc-shimla` | IGMC Shimla | `https://igmcshimla.edu.in/meta/meta_tender.jsp` | `04:10:06`: `OK` (3 rows) | Existing validated adapter | `automated_validated` |
| `gmc-chamba` | GMC Chamba | `https://gmcchamba.edu.in/tenders/` | `04:10:09`: `OK` (14 rows) | Existing validated adapter | `automated_validated` |
| `aimss` | AIMSS Chamiana | `https://aimsschamiana.edu.in/tender.php` | `04:11–04:20`: `OK` (10 cards, 10 PDFs) | `robots.txt` OK; zero reproduction restriction | **`automated_partial` (NEW)** |
| `rpgmc-tanda` | Dr. RPGMC Tanda | `https://rpgmc.ac.in/tenders/` | `04:09:53`: `OK` (49 rows, 29 PDFs; slow ~15s host) | `robots.txt` OK; zero reproduction restriction | **`automated_partial` (NEW)** |
| `hpmscl` | HPMSCL | `https://hptenders.gov.in/nicgep/app` | `04:08:22`: `HTTP 302 Announcement.html` | Monitored via `hp-etenders` `organisation:medical-services` | `shared_publication` |
| `gmc-nahan` | Dr. YSPGMC Nahan | *(legacy domain retired/squatted — removed from catalog)* | `04:10:12`: redirected to unrelated third-party domain | Strictly rejected; monitored via `hp-etenders` + GeM | `shared_publication` |
| `slbsgmch-nerchowk` | SLBSGMCH Nerchowk | `https://slbsgmchmandi.com/robots.txt` | `04:10:10`: `TLS_VERIFICATION_FAILED` | Untrusted TLS cert | `manual_only` |
| `gmc-hamirpur` | GMC Hamirpur | `https://www.rgmchamirpur.org/robots.txt` | `04:10:11`: `302` → `index.php` (`ROBOTS_UNVERIFIED`) | Cannot verify `robots.txt` | `manual_only` |
| `nhm-himachal` | NHM Himachal | `https://nhm.hp.gov.in/robots.txt` | `04:10:12`: `ACCESS_DENIED` (`HTTP 403`) | Denied automated access | `manual_only` |
| `himachal-district-hospitals` | HP District Hospitals | `https://dduzhshimla.hp.gov.in/robots.txt` | `04:10:12`: `ACCESS_DENIED` (`HTTP 403`) | No statewide register; DDU Shimla 403 | `manual_only` |
| `esic-baddi` | ESIC Model Hospital Baddi | `https://www.esic.gov.in/robots.txt` | `04:10:33`: `ROBOTS_UNVERIFIED` | ESIC copyright reproduction permission required | **`permission_required` (NEW)** |

### 5.4 Uttarakhand

| Key | Institution | Probed Endpoint | Live 6 Dec Result (`IST`) | Policy / Robots Finding | Classification |
| --- | --- | --- | --- | --- | --- |
| `aiims-rishikesh` | AIIMS Rishikesh / Kichha | `https://aiimsrishikesh.edu.in/a1_1/?page_id=2525` | `04:10:00`: `OK` (185 rows incl. Kichha Satellite Centre) | Existing validated adapter (upgraded Kichha tag + `scope_limit`) | `automated_validated` |
| `gmc-doon` | GDMC Dehradun | `https://gdmcuk.com/tenders/` | `04:10:13`: `OK`, 0 procurement tenders (CME/holidays only) | Active org in `uktenders.gov.in` GePNIC 2X + GeM | `shared_publication` |
| `gmc-haldwani` | GMC Haldwani | `https://gmchld.org/robots.txt` | `04:10:14`: `NETWORK_ERROR` (DNS `gaierror`) | Active org + live bid on `uktenders.gov.in` GePNIC 2X | `shared_publication` |
| `gmc-srinagar-garhwal` | VCSG Srinagar Garhwal | `vcsggmc.org` + `https://vcsgsrinagar.org/page/tendor` | `04:10:24`: `vcsggmc.org` DNS `gaierror`; `vcsgsrinagar.org` directs to `uktenders.gov.in` | Active org in `uktenders.gov.in` GePNIC 2X | `shared_publication` |
| `gmc-almora` | SSJGIMSR Almora | `https://ssjgimsralmora.org/tenders.html` | `04:10:29`: `OK`, 0 equipment tenders (books EOI + admin PDFs) | Active org in `uktenders.gov.in` GePNIC 2X | `shared_publication` |
| `nhm-uttarakhand` | NHM Uttarakhand | `https://nhm.uk.gov.in/notice-category/tenders/` + `/website-policies/` | `04:10:25–04:13`: 0 table rows; **copyright permission required** | Shared via `uktenders.gov.in` GePNIC 2X + GeM | `shared_publication` |
| `uttarakhand-health` | DGHFW Uttarakhand | `https://health.uk.gov.in/notice-category/tenders/` + `/website-policies/` | `04:10:28–04:13`: 0 table rows; **copyright permission required** | Shared via `uktenders.gov.in` GePNIC 2X + GeM (`GEM/2026/B/8346503`) | `shared_publication` |
| `uttarakhand-medical-education` | DME Uttarakhand | `https://medicaleducation.uk.gov.in/website-policies/` | `04:10:26–04:13`: **copyright permission required** | Shared via `uktenders.gov.in` GePNIC 2X | `shared_publication` |
| `hnbumu` | HNBUMU | `https://hnbumu.ac.in/tenders.html` | `04:10:29`: `OK`, Act/minutes/newsletters only (0 tenders) | Confirmed in GePNIC 2X org list; check manually | `manual_only` |
| `esic-rudrapur` | ESIC Hospital Rudrapur | `https://www.esic.gov.in/robots.txt` | `04:10:33`: `ROBOTS_UNVERIFIED` | ESIC copyright reproduction permission required | **`permission_required` (NEW)** |

### 5.5 National Agencies & J&K Rechecks

| Key | Agency / Institution | Probed Endpoint | Live 6 Dec Result (`IST`) | Policy / Robots Finding | Classification |
| --- | --- | --- | --- | --- | --- |
| `hll` | HLL Lifecare | `https://www.lifecarehll.com/tender` | `04:09:47`: `OK` (15 rows p1, 9 live pages) | Expanded regional aliases + `critical care equipments?` | `automated_partial` |
| `hites` | HITES | `https://api.hllhites.com/hites/service/website/tender` | `04:16–04:20`: `OK` (**55 active rows**, 4 CCHB critical-care bids + verified `%PDF-1.4`) | Both `hllhites.com` & `api.hllhites.com` robots OK; no copyright ban | **`automated_partial` (NEW)** |
| `icmr` | ICMR | `https://www.icmr.gov.in/tenders` | `04:09:53`: transient `HTTP 500` | Previously validated live 50 rows/77 pages | `automated_partial` |
| `tmc` | Tata Memorial Centre | `https://tmc.gov.in/TERMPOLI` | `04:10:32`: `OK` | Explicitly prohibits reproduction without TMC permission | `permission_required` |
| `esic` | ESIC Central | `https://www.esic.gov.in/robots.txt` | `04:10:33`: `301→302→/404` `ROBOTS_UNVERIFIED` | Copyright policy requires prior permission | `permission_required` |
| `defence-eproc` | AFMS / Defence eProc | `https://defproc.gov.in/robots.txt` | `04:10:33`: `ROBOTS_UNVERIFIED` | CAPTCHA-gated search | `manual_only` |
| `ireps` | Indian Railways / IREPS | `https://www.ireps.gov.in/robots.txt` | `04:10:33`: `ROBOTS_DISALLOWED` | Strictly respected | `manual_only` |
| `skims` | SKIMS Soura / Bemina | `https://skims.ac.in/...` | `04:09:56`: `OK` (20 rows `imports:1`) | Verified live | `automated_partial` |
| `gmc-kathua` / `gmc-baramulla` / `gmc-doda` | J&K Manual GMCs | Institutional URLs | `04:10:33–35`: Committees page / Next.js shell / DNS `gaierror` | Remain `manual_only` | `manual_only` |
| `gmc-jammu` / `gmc-srinagar` / `gmc-rajouri` / `gmc-anantnag` / `nhm-jk` | J&K Shared Institutions | Institutional URLs | `04:10:35–48`: DNS `gaierror` / Jun-2024 table / `TIMEOUT` / `HTTP 526` / Jan-2024 table | Remain `shared_publication` with `jk-etenders` | `shared_publication` |

---

## 6. Wave 2 Integration Handoff & Verification Evidence

### Exact Adapter Keys Ready for Wave 2 Wiring (`@coordinator`)
- **Module**: [`backend/critical_app/adapters/regional_institutions.py`](../backend/critical_app/adapters/regional_institutions.py) (`REGIONAL_ADAPTERS`):
  - `"hites"` (`HITES_ADAPTER`, `https://api.hllhites.com/hites/service/website/tender`, region `None`)
  - `"aims-mohali"` (`AIMS_MOHALI_ADAPTER`, `https://aimsmohali.punjab.gov.in/en/tenders/`, region `"punjab"`)
  - `"aimss"` (`AIMSS_ADAPTER`, `https://aimsschamiana.edu.in/tender.php`, region `"himachal-pradesh"`)
  - `"rpgmc-tanda"` (`RPGMC_TANDA_ADAPTER`, `https://rpgmc.ac.in/tenders/`, region `"himachal-pradesh"`)
- **Wave 2 Wiring Points** (outside this worker's strict file ownership):
  1. Register `**REGIONAL_ADAPTERS` in `backend/critical_app/adapters/__init__.py` (`ADAPTERS`).
  2. Upsert/update rows in `sources` table (and `auto_verify_sources.py` if direct PDF auto-retrieval is enabled for `api.hllhites.com`, `aimsmohali.punjab.gov.in`, `aimsschamiana.edu.in`, `rpgmc.ac.in`).
  3. Reconcile historical Phase 9/11 count & date assertions in `backend/tests/test_sources_phase9.py:206` and `backend/tests/test_sources_phase11.py:201-224` (`82 → 87`, `2026-12-02 → 2026-12-06`, promoted 4 adapters).

### Automated Test Verification
```bash
source scripts/local.sh && cd backend && \
env -u LC_ALL -u LANG LC_ALL=C TEST_DATABASE_URL=postgresql+psycopg:///criticalcare_test \
  .venv/bin/pytest tests/test_regional_expansion.py tests/test_hll_adapter.py \
  tests/test_punjab_institutions.py tests/test_skims_adapter.py tests/test_rishikesh.py \
  tests/test_adapters.py tests/test_institutional_adapters.py tests/test_phase5_regional_adapters.py -q
```
- **Result**: **`80 passed, 0 failed`** (`1.61s`), including all **6 new Phase 12 tests** in [`backend/tests/test_regional_expansion.py`](../backend/tests/test_regional_expansion.py) with zero regressions across existing institutional adapter suites.
