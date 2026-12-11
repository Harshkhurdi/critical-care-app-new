# Phase 9 Source Coverage and Capability Audit

Audited on **2 December 2026 IST** against `/Users/harshkhurdi/Documents/critical-app`, live PostgreSQL (`criticalcare`), live API endpoints (`/coverage/sources`, `/coverage/matrix`), and single respectful live probes of permitted official endpoints.

## 1. 82-Requirement Source Capability Matrix — Before vs After

All 82 required procurement authorities (43 registered in `sources`) were audited against actual `scan_pages`, `source_observations`, and `phase6`/`phase7`/`phase9` audit registries.

| Classification | Phase 7 / Phase 8 Morning Baseline | Phase 9 Pre-Audit Live (2 Dec 00:36 IST) | Phase 9 Post-Upgrade (2 Dec) | Delta vs Pre-Audit | Notes |
| --- | ---: | ---: | ---: | ---: | --- |
| `automated_validated` | 18 | 9 | **9** | 0 | 9 sources dropped from 18→9 due to unfinished pages in 30 Nov comprehensive scan `dc88264f` (8 NIC portals under maintenance/timeout + 27 pre-retry-fix GeM disconnects). |
| `automated_partial` | 5 | 14 | **14** | 0 | 5 baseline partial sources (`hll`, `icmr`, `gmc-patiala`, `nhm-punjab`, `skims`) + 9 degraded automated portals (`gem` + 8 NIC portals). |
| `manual_only` | 32 | 32 | **23** | **−9** | 9 evidenced HP/Uttarakhand routes promoted to `shared_publication` with verified official portal routing. |
| `shared_publication` | 16 | 16 | **25** | **+9** | Added `hpmscl`, `gmc-nahan` (`hp-etenders`); `nhm-uttarakhand`, `uttarakhand-health`, `uttarakhand-medical-education`, `gmc-doon`, `gmc-haldwani`, `gmc-srinagar-garhwal`, `gmc-almora` (`uttarakhand-etenders`). |
| `permission_required` | 9 | 9 | **9** | 0 | Unchanged; `tmc.gov.in/TERMPOLI` re-confirmed HTTP 200 on 2 Dec 2026. |
| `temporarily_unavailable` | 1 | 1 | **1** | 0 | `gmsh-sector16`: `chdpr.gov.in/robots.txt` re-confirmed HTTP 500 on 2 Dec 2026. |
| `user_disabled` | 1 | 1 | **1** | 0 | `aiims-jammu` remains disabled by user policy: **88 saved observations intact, 0 scan pages**. |
| `no_relevant_route` / `not_implemented` | 0 | 0 | **0** | 0 | Every requirement has a verified status and actionable next step. |
| **Total** | **82** | **82** | **82** | **0** | 43 registered in `sources` table. |

### Why 9 Formerly `automated_validated` Sources Read `automated_partial` Live

`source_requirements.py` classifies an implemented adapter as `automated_partial` whenever its most recent planned scan has `remaining_pages > 0`. In the latest comprehensive scan (`dc88264f-f271-4020-846b-7bf04cc0023d`, started 30 Nov 2026 17:25 IST, finished `partial` at 17:52 IST):

1. **7 NIC GePNIC Portals (`cppp`, `cppp-epublish`, `punjab-eproc`, `chandigarh-etenders`, `hp-etenders`, `haryana-etenders`, `uttarakhand-etenders`)**: All failed with `REDIRECT_DISALLOWED` (0/2..8 completed). Single polite live checks on 2 Dec 2026 confirmed all 7 return `HTTP 302` redirecting to `/Announcement.html`, which renders **"Portal Under Maintenance — SERVICE TEMPORARILY UNAVAILABLE"**. `public_http.py` now surfaces the exact maintenance redirect diagnosis (`Announcement.html`) while keeping `REDIRECT_DISALLOWED` fail-closed.
2. **1 NIC Portal (`jk-etenders`)**: Failed with `TIMEOUT` (0/2 completed); single live check on 2 Dec 2026 again timed out (`TimeoutError`).
3. **1 National Portal (`gem`)**: Completed 77/104 pages (27 remaining with `NETWORK_ERROR` on 30 Nov, **before** Wave 1 #23 deployed `RemoteDisconnected` backoff retries in `gem.py` on 1 Dec 22:04 IST).

The 9 currently `automated_validated` sources (100% completed in their latest scan) are: `gem-global`, `aiims-bilaspur`, `igmc-shimla`, `gmc-chamba`, `uhsr-rohtak`, `kcgmc-karnal`, `shkm-gmc`, `aiims-rishikesh`, and `jkmscl`.

## 2. 30-Cell Region × Equipment Coverage Matrix (`/coverage/matrix`)

Observed against latest comprehensive scan `dc88264f` (30 Nov 2026 17:25 IST, `partial`):

| Region | Regional Pages Completed | Ventilators | Defibrillators | Multiparameter Monitors | C-Arm Systems | Syringe & Infusion Pumps |
| --- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Punjab** | 12 / 16 | **1 active** (2 ver / 5 cand) | 0 | 0 (2 review cand) | 0 | 0 |
| **Chandigarh** | 7 / 15 | **1 active** (1 ver) | **1 active** (1 ver) | **1 active** (2 ver) | **2 active** (2 ver) | 0 active (1 ver) |
| **Himachal Pradesh** | 10 / 19 | 0 active (1 ver) | **1 active** (2 ver) | **1 active** (2 ver / 3 cand) | 0 | **1 active** (2 ver / 3 cand) |
| **Jammu and Kashmir** | 16 / 18 | **2 active** (3 ver / 5 cand) | 0 active (2 ver / 3 cand) | **2 active** (5 ver / 7 cand) | 0 active (1 ver) | **1 active** (1 ver / 2 cand) |
| **Haryana** | 10 / 15 | 0 | 0 | 0 active (1 ver) | 0 | **1 active** (2 ver) |
| **Uttarakhand** | 18 / 30 | 0 | 0 active (2 ver) | 0 active (2 ver) | 0 active (2 ver) | 0 active (1 ver / 2 cand) |

- **12 / 30 cells** have verified active opportunities.
- **8 / 30 cells** have verified deliveries lacking current open status / exact future deadline (including Uttarakhand's 4 non-ventilator cells).
- **1 / 30 cell** (Punjab Monitors) has unverified review candidates.
- **9 / 30 cells** have 0 candidates in the checked (incomplete) scope.

## 3. Partially Automated Adapters — Live Validation & Phase 9 Upgrades

All 5 baseline partially automated adapters were audited and validated against live official pages on **2 December 2026 IST** after respecting `robots.txt`:

| Source | Technical Gaps Found | Phase 9 Fix Implemented | Live Validation Result (2 Dec 2026) |
| --- | --- | --- | --- |
| **`hll`** (`adapters/hll.py`) | Deep scan stopped at page 4 (live register has 6+ pages); detail dates (`09-12-2026 05:00 PM`) were stored only as raw text without parsed ISO `listed_end_date`/`listed_closing`; relative URLs not resolved via `urljoin`; `PACKAGE` missed `"operating theatre"` and `"life support"`; `REGION` missed several target districts. | Expanded Deep scope to pages 1–6 (`tenders-1`..`tenders-6`); added `parse_hll_datetime()` producing IST `listed_end_date`, `listed_closing`, `listed_start_date`; added `urljoin()` resolution; broadened `PACKAGE` and target-region `REGION` coverage. | `tenders-1`: 15 rows, 3 regional equipment candidates with exact IST closing timestamps (including `GEM/2026/B/8315522` → `2026-12-09T17:00:00+05:30`); `tenders-5`: 15 rows; `tenders-6`: 15 rows; 0 unknown links. `/tender/archive` timed out and stays manual. |
| **`gmc-patiala`** (`adapters/punjab_institutions.py`) | 3 real `/uploads/*.jpeg` notices were flagged as `unreviewed_related_count` because `DOCUMENT_PATHS` only allowed `.pdf`. | Permitted `\.(?:pdf\|jpe?g)` in `tenders.gmcpatiala.edu.in` `DOCUMENT_PATHS` while preserving `pdf`-only primary candidate promotion and 6-row duplicate-URL suppression. | 94 notices, **non-ambiguous unknown links reduced from 3 → 0**; 6 duplicate-filename rows remain safely suppressed. |
| **`nhm-punjab`** (`adapters/punjab_institutions.py`) | 1 live official Addendum PDF (`...eligible\xa0bidders.pdf`) failed `str.isprintable()` due to a non-breaking space (`\xa0`), leaving `unknown_links=1`. | Updated `_safe_path_text()` to allow `\xa0` (percent-encoded as `%C2%A0` via `quote()`) while still rejecting all control characters. | 24 notices across Active & Closed tabs, **unknown links reduced from 1 → 0**. |
| **`icmr`** (`adapters/punjab_institutions.py`) | Verified live page 1 against existing 6-page Deep scope (300 notices). | Preserved 6-page Deep checkpoints (`tenders-1`..`tenders-6`) and strict path validation. | `tenders-1`: 50 notices, **0 unknown links**. Pages >6 remain manual. |
| **`skims`** (`adapters/skims.py`) | `parse_listing()` rejected final archive pages with `<20` rows; per-page detail enrichment stopped at 3 notices. | Permitted `1..20` rows on the final page (`ordinal == total_pages`) while still rejecting truncated intermediate pages; raised per-page detail cap from 3 → 5. | `imports:1`, `purchase-i:1`, `purchase-ii:1`: 20 rows each, **0 unknown links**. |

## 4. Himachal Pradesh & Uttarakhand Coverage Review

### Automated Institutional Connectors (Live-Verified 2 Dec 2026)
- **`aiims-bilaspur`**: OK — 100 notices, 5 candidates on `gem-page-1`.
- **`igmc-shimla`**: OK — 3 notices, 0 candidates.
- **`gmc-chamba`**: OK — 14 notices, 0 candidates.
- **`aiims-rishikesh`**: OK — 184 notices, 6 candidates.

### Promoted to Evidenced `shared_publication` (9 Authorities in `phase9_source_audit.json`)
- **Himachal Pradesh (2)**:
  - `hpmscl` → `hp-etenders` (`organisation:medical-services`, 2 rows observed 28 Nov; filtered search remains CAPTCHA-gated).
  - `gmc-nahan` → `hp-etenders` (DMER branch + GeM buyer-state query `Dr YASHWANT SINGH PARMAR MEDICAL COLLEGE NAHAN`).
- **Uttarakhand (7)**:
  - `nhm-uttarakhand` → `uttarakhand-etenders` (`organisation:nhm`, 1 row observed 28 Nov + GeM buyer-state query).
  - `uttarakhand-health` → `uttarakhand-etenders` (`organisation:medical-health`, 1 row observed 28 Nov).
  - `uttarakhand-medical-education` → `uttarakhand-etenders` (publishes state medical college clinical equipment tenders; institutional S3WaaS site has reproduction restrictions).
  - `gmc-doon` → `uttarakhand-etenders` (`gdmcuk.com/tenders/` confirmed placeholder-only on 2 Dec 2026; official issuer `Principal - Government Doon Medical College Dehradun` now added as `organisation:gmc-doon` in `nic_organisations.py`, ordinal 205).
  - `gmc-haldwani` → `uttarakhand-etenders` (`organisation:gmc-haldwani`, 2 rows observed 28 Nov).
  - `gmc-srinagar-garhwal` → `uttarakhand-etenders` (official page `vcsgsrinagar.org/page/tendor` confirmed live on 2 Dec 2026 to state *"Tender form is available on the web site www.uktenders.gov.in"*).
  - `gmc-almora` → `uttarakhand-etenders` (`ssjgimsralmora.org/tenders.html` confirmed live 2 Dec 2026 to hold only 1 medical-books EOI; equipment bids publish on `uktenders.gov.in`).

### Genuinely Manual-Only / Restricted HP & Uttarakhand Routes (Verified 2 Dec 2026)
Each retains enriched manual fallback metadata (portal URL, buyer aliases, equipment keywords, section names) in `phase9_source_audit.json`:
- `rpgmc-tanda` (`https://rpgmc.ac.in/tenders/`): `TIMEOUT`.
- `slbsgmch-nerchowk` (`https://slbsgmchmandi.com/noticeboard`): `TLS_VERIFICATION_FAILED`.
- `gmc-hamirpur` (`https://www.rgmchamirpur.org/index.php`): `ROBOTS_UNVERIFIED` (HTTP 302).
- `nhm-himachal` (`https://nhm.hp.gov.in/tender`): `ACCESS_DENIED` (HTTP 403 on `robots.txt`).
- `himachal-district-hospitals` (`https://dduzhshimla.hp.gov.in/tenders/`): `ACCESS_DENIED` (HTTP 403 on `robots.txt`).
- `hnbumu` (`https://hnbumu.ac.in/tenders.html`): HTTP 200, 0 procurement notices (Act/minutes/newsletters only).
- `hites` (`https://hllhites.com/tenders/tender`): HTTP 200 client-side shell without rendered tender rows; links to CPPP and `/tenders/archieveTender`.

## 5. External Portal Access Status Log (Single Polite Check, 2 Dec 2026 IST)

| Endpoint | Observed Status | Diagnosis & Action |
| --- | --- | --- |
| `https://eprocure.gov.in/eprocure/app` (`cppp`) | `HTTP 302` → `/Announcement.html` | NIC Portal Maintenance. Do not hammer; retry after NIC maintenance lifts. |
| `https://eprocure.gov.in/epublish/app` (`cppp-epublish`) | `HTTP 302` → `/Announcement.html` | NIC Portal Maintenance. |
| `https://eproc.punjab.gov.in/nicgep/app` (`punjab-eproc`) | `HTTP 302` → `/Announcement.html` | NIC Portal Maintenance. |
| `https://etenders.chd.nic.in/nicgep/app` (`chandigarh-etenders`) | `HTTP 302` → `/Announcement.html` | NIC Portal Maintenance. |
| `https://hptenders.gov.in/nicgep/app` (`hp-etenders`) | `HTTP 302` → `/Announcement.html` | NIC Portal Maintenance (blocks live check of `2026_GMCC_148679_1` and HP org listings). |
| `https://etenders.hry.nic.in/nicgep/app` (`haryana-etenders`) | `HTTP 302` → `/Announcement.html` | NIC Portal Maintenance. |
| `https://uktenders.gov.in/nicgep/app` (`uttarakhand-etenders`) | `HTTP 302` → `/Announcement.html` | NIC Portal Maintenance (blocks live check of UK org listings including new `organisation:gmc-doon`). |
| `https://jktenders.gov.in/nicgep/app` (`jk-etenders`) | `TimeoutError` (read timed out) | External portal unreachable / slow. |
| `https://chdpr.gov.in/robots.txt` (`gmsh-sector16`) | `HTTP 500` | Remains `temporarily_unavailable`; manual fallback active. |
| `https://tmc.gov.in/TERMPOLI` (`tmc`) | `HTTP 200` | Reproduction permission still required; remains `permission_required`. |
