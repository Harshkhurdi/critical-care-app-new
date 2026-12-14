# CriticalCare Tender Intelligence

CriticalCare is a Mac-local workspace for collecting and reviewing government tenders for ventilators, defibrillators, multiparameter patient monitors, C-arm systems, and syringe and infusion pumps. The delivery scope covers Punjab, Chandigarh, Himachal Pradesh, Jammu and Kashmir, Haryana, and Uttarakhand.

## Start on macOS

Install Node.js 22 or newer, `uv`, and PostgreSQL 18 command-line tools. The launcher finds Homebrew PostgreSQL 18 on Apple Silicon and Intel. Set `CRITICALCARE_PG_BIN` for a different local PostgreSQL 18 installation.

1. Open `start.command` in Finder or run `./start.command`. On first launch, setup installs project dependencies, optionally prepares offline English OCR data, builds the web app, and migrates the private database.
2. Open [CriticalCare](http://127.0.0.1:3010). The startup panel shows measured readiness for the API, PostgreSQL, schema, worker, and optional services.
3. Open `stop.command` to stop CriticalCare's services and private PostgreSQL instance.

Next.js and FastAPI bind to loopback at ports `3010` and `8775` by default (configurable via `CRITICALCARE_WEB_PORT` and `CRITICALCARE_API_PORT`). PostgreSQL uses a private project Unix socket. The worker runs separately from the browser. Closing the dashboard leaves active work with the local worker. Records, checkpoints, logs, and managed files live under `.runtime/`. Core features run without a hosted model or account.

## Discover and review tenders

- **Scan Monitor** offers Quick, Standard Deep, and Comprehensive Deep scans. Standard Deep has a configurable GeM cap that defaults to eight pages per search. Comprehensive Deep runs public GeM category, generic/custom BOQ, buyer-watchlist, consignee, and state department queries across dated closing windows, saving each next page reported by the official form. Deep and Comprehensive modes also include bounded regional HITES archive searches (`HITESAdapter.plan_archive()`), the GeM Global Tender Enquiry listing, and the verified public Closing Today pages from the eight NIC portals. **Verify Existing** compares saved institutional listing rows.
- Use the **Comprehensive scan region** selector to limit a run to the region’s institutional sources, state portal, and matching GeM buyer and consignee searches. Himachal Pradesh, Haryana, and Uttarakhand include the reviewed public seven-day closing tab. The all-source plan remains available.
- **Scheduled scans** (`GET /scans/schedule`, `PUT /scans/schedule`) support `quick`, `deep`, and `comprehensive` modes on a `daily` or `weekly` IST schedule, with an optional `regions` filter (`punjab`, `chandigarh`, `himachal-pradesh`, `jammu-and-kashmir`, `haryana`, `uttarakhand`) when scheduling `comprehensive` runs. Schedules run while the app worker is running.
- **Paginated Tenders, Single-Tender Lookup & Lightweight Overview**:
  - `GET /tenders` provides server-side paginated, filtered, and sorted tender access (`page`, `page_size` up to 200, `q` reusing rich search, `status`, `source`, `region`, `category`, `scope`, `pipeline_stage`, `sort` in `closing_at|published_at|title|source`, `order` in `asc|desc`) without computing full enrichment for off-page records.
  - `GET /tenders/{id}` returns the full enriched record for a single tender UUID (`404` when absent).
  - `GET /overview/summary` returns lightweight dashboard KPIs, counts, category/region buckets, sources, and coverage without serializing the unbounded `tenders` array (`tenders: []`, `tenders_omitted: true`, `total_tenders`). `GET /overview` remains available for backward compatibility.
- **Tenders** opens on All Discovered. Other tabs show verified active, likely active, pending review, deadline unknown, expired, cancelled or withdrawn, and excluded records. Filters (including **Pipeline Stage**), quick 1-click Shortlist/Noted toggles, saved views, CSV and Excel exports (`POST /tenders/export`) use the selected view. **Import Tender Document** (`POST /tenders/import`) accepts an original PDF, HTML, CSV, XLS, or XLSX without requiring a saved tender or URL. Uploaded evidence keeps its manual provenance.
- **Bid Pipeline & Commercial Tracking** (`GET /pipeline/summary`, `GET /tenders/{id}/pipeline`, `PATCH /tenders/{id}/pipeline`, `GET /pipeline/export.csv`) presents a 4-card KPI strip (**Active Tracked Bids**, **EMD Committed**, **Active Pipeline Value**, **Upcoming 7d Milestones**), a stage board (**Noted**, **Quoted**, **Won**, **Lost**; storing `shortlisted`, `preparing_docs`, `submitted`, `won`, `lost`, `no_bid`, `none`), EMD commitments and exemptions, estimated/quoted INR values, IST pre-bid meeting schedules, 5-step bid-prep checklists, and internal/costing notes in a dedicated `tender_bid_tracking` table isolated from automated rescans and document re-parses. Blank EMD and pre-bid fields surface non-destructive 1-click suggestions parsed from saved NIT/OCR findings.
- **One-Click RFC 5545 `.ics` Calendar Export** (`GET /tenders/{id}/calendar.ics`, `GET /pipeline/calendar.ics`) generates standards-compliant iCalendar files (CRLF endings, 75-octet UTF-8 line folding, `VALARM` reminders at 48h/4h before submission deadlines and 24h/1h before pre-bid meetings) for Apple Calendar and Google Calendar.
- **Rate Contracts** (`GET /rate-contracts`, `POST /rate-contracts/refresh`) expose the read-only HMSCL Approved Equipment Rate-Contract Catalogue (`hmscl.org.in/Page.aspx?slug=equipment-instruments`) with search (`q`), `vendor`, `validity` (`active|expired|all`), `page`, and `page_size`. Entries are stored separately in PostgreSQL (`hmscl_rate_contracts`) as `rate_contract` reference records and are never mixed into open purchase tenders.
- **Official verification** uses reviewed retrieval routes, including GeM, HITES, AIIMS Bilaspur, AIIMS Jammu, AIIMS Rishikesh, AIMS Mohali, AIMSS Chamiana, RPGMC Tanda, UHSR Rohtak, and IGMC Shimla. **Retry Eligible Failures** schedules transient unfinished steps. **Resume Incomplete Verification** also includes stages the earlier job did not reach. **Verify Closest Candidates** prioritizes records by the evidence already saved. **Reprocess Saved Documents** checks the retained SHA-256 and reuses the original locally. Verified Active requires confirmed equipment and target delivery to match, a fresh official open check, an exact future deadline, and resolution of known legal changes.
- **Settings** shows independent storage budgets, protected originals, pin and unpin, cleanup receipts, daily measurements, and native database and complete backups. **Insights** shows weekly activity over the available observation history, with a period of up to 365 days.

## Connectors

CriticalCare tracks **93** required national, state, and regional procurement authorities in **Required procurement sources** (`GET /coverage/sources`, emitting `coverage_mode` and `indirect_sources`) and **Coverage & Recovery** (`GET /coverage/matrix`):

- **66 registered portal records** seeded idempotently via `scripts/source_catalog.py`:
  - **55 automated connectors** (`ADAPTERS`):
    - **42 Automated HTTP connectors** across GeM (`gem` with **139** `REGIONAL_QUERIES` and **74** `DEEP_SEARCH_TERMS`, `gem-global`), national health and procurement agencies (`hll`, `hites`, `becil`, `hscc`, `icmr`, `aiims-central`, `esic`), and regional medical & research institutions (`aiims-bilaspur`, `aiims-jammu`, `aiims-rishikesh`, `aiims-bathinda`, `aiims-nci-jhajjar`, `aims-mohali`, `pilbs-mohali`, `aimss`, `csir-csio`, `iiser-mohali`, `gmc-chamba`, `gmc-patiala`, `gmc-almora`, `gmc-srinagar-garhwal`, `gmc-handwara`, `gmc-rudrapur`, `igmc-shimla`, `jkmscl`, `kcgmc-karnal`, `nhm-punjab`, `pgimer-satellites`, `phsc`, `rpgmc-tanda`, `shkm-gmc`, `skims`, `uhsr-rohtak`, `haryana-health`, `haryana-medical-education`, `uttarakhand-medical-education`, `esic-punjab-chandigarh`, `esic-haryana`, `esic-baddi`, `esic-rudrapur`).
    - **5 Automated Playwright connectors** (`browser_fetch.py` + `js_portals.py` + `waf_portals.py`, headless Chromium with `robots.txt` enforcement): `gmc-baramulla` (Next.js), `bps-gmc` (ASP.NET WebForms postbacks), `gmc-amritsar` (Wix), `pgimer-chandigarh` (JSP iframe, partitioned from `pgimer-satellites`), and `mamc-agroha` (WordPress `/tenders/` with browser-backed PDF/DOCX/JPEG retrieval).
    - **8 NIC / GePNIC 2X portals with CAPTCHA-assisted sessions** (`cppp`, `cppp-epublish`, `punjab-eproc`, `chandigarh-etenders`, `hp-etenders`, `jk-etenders`, `haryana-etenders`, `uttarakhand-etenders`) that fetch live rolling/closing listings and hand off CAPTCHA-gated search pages to human-assisted sessions.
  - **11 indirectly monitored / assisted registered portals** actively covered via GeM buyer queries, state eTenders organisation feeds, HMSCL Rate Contracts (`/rate-contracts`), or on-demand Interactive Handoff (`nhm-himachal`).
- **46 automatic document-download & OCR sources** (`auto_verify_sources.py::AUTOMATIC_SOURCES`) covering all 20 static verified routes plus 26 unlocked HTTPS HTTP and Playwright institutional adapters (`hscc` uses plain HTTP listing ingestion while GeM/CPPP provide HTTPS bid files).
- **46 cross-source GeM deduplication sources** (`adapters/listings.py::GEM_DEDUP_SOURCES`) covering all non-NIC institutional adapters except `aiims-rishikesh` (which uses its dedicated deduplication branch).
- **5 WAF/403-blocked institutional portals with on-demand interactive headed-browser handoff** (`POST /assistance/sources/{source_key}/launch`, `captcha_sessions.py::ASSISTED_INSTITUTIONAL_PORTALS`): `gmch-sector32`, `tmc`, `hbch-punjab`, `nhm-himachal`, and `himachal-district-hospitals` can be launched directly from **Institutions** or **Human Assistance** while remaining indirectly monitored via GeM and NIC portals.

View tested URLs and evidence boundaries in [source verification](docs/source-verification.md) and measured results in the [implementation report](docs/implementation-report.md).

## Human-assisted CAPTCHA sessions

CriticalCare never solves, bypasses, or auto-fills CAPTCHAs. When an official NIC / GePNIC / GePNIC 2X portal returns a CAPTCHA gate (`CAPTCHA_REQUIRED`):

- Only the affected endpoint/host is held in the **Human Assistance** queue (`GET /assistance`, `POST /assistance/{id}/actions`); independent healthy sources continue scanning automatically.
- Clicking **Solve CAPTCHA & Retry** (`POST /assistance/{id}/launch-captcha`) launches a headed Playwright Chromium window that **first loads the portal's clean root/home `entry_url`** to establish a fresh `JSESSIONID` / CSRF cookie, and **then navigates in-session** to the target CAPTCHA form — avoiding stale "Session Expired" pages.
- The operator types and submits the CAPTCHA in person in the visible browser window. CriticalCare monitors the live page (`GET /assistance/{id}/session`) or accepts an explicit **I Entered CAPTCHA — Retry Now** trigger (`POST /assistance/{id}/retry`), executes the blocked fetch inside the authenticated browser context, ingests notices/documents through the worker pipeline, advances the checkpoint, and clears the host block. On-demand checks for the 5 WAF-gated portals use `POST /assistance/sources/{source_key}/launch`.
- Session cookies from human verification remain strictly in memory only and are never written to disk, PostgreSQL, logs, or git. A session-safe `entry_url` fallback and manual PDF import remain available as backup.

## Backup and recovery

Settings can create or download a database-only archive or a complete bundle with protected originals. Retain the displayed SHA-256 with copies moved out of the project. Test a restore with the local receipt or an independently preserved checksum:

```bash
./restore_backup.sh /absolute/path/to/backup.tar.gz
./restore_backup.sh /absolute/path/to/backup.dump --sha256 your-preserved-checksum
```

Recovery creates a separate database within the private cluster, verifies recovered originals, and prints the database name and file directory. The running database stays selected. Clearing old scan history in Settings removes eligible event logs. `reset_collected.command` is the separate typed-confirmation workflow for collected data, with an optional backup and a restartable journal. The normal launcher detects an unfinished reset.

## Checks

```bash
# Standard backend test suite (unit/API tests without live DB)
cd backend
.venv/bin/python -m pytest -q

# Full DB-backed backend test suite (ensure criticalcare_test exists in the private cluster)
source scripts/local.sh
cd backend
TEST_DATABASE_URL=postgresql+psycopg:///criticalcare_test .venv/bin/python -m pytest -q
```

Create `criticalcare_test` in the private cluster before running database tests (`createdb criticalcare_test` after `source scripts/local.sh`). The suite uses private schemas or temporary clusters.

Build and run the browser E2E suite against the running local stack (`./start.command --no-open`):

```bash
cd web
npm run typecheck && npm run build
PLAYWRIGHT_BROWSERS_PATH=../.runtime/playwright npx playwright install --only-shell chromium
PLAYWRIGHT_BROWSERS_PATH=../.runtime/playwright npx playwright test
```

Set `CRITICALCARE_LIVE_SCAN=1` to add an explicit Deep Scan through the browser. That check contacts official sources and saves real checkpoints.

Development model and agent assignments are in [AGENTS.md](AGENTS.md).
