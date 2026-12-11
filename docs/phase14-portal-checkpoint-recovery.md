# Phase 14: Live External Portal Probes, Non-GeM Checkpoint Recovery (`88 → 82`), GePNIC 2X Human Assistance Validation & Six-Region Source Ledger

**Worker:** `p14-portals-recovery` (`Gemini 4 Neon High`)  
**Phase 14 Sections Covered:** Sections 6, 11, 12, 13, 14, and 15  
**Execution Date & Time:** `2026-12-07 09:51–09:58 IST`  
**Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Runtime Identity:** FastAPI `http://127.0.0.1:8775` · Next.js `http://127.0.0.1:3010` · PostgreSQL `18.6` (`.runtime/pg-socket:55432`, `db=criticalcare`, `git=bea8207`, Alembic `0038_phase12_new_sources`, parser `official-layout-16`)  
**Scope & Compliance Posture:** Strictly read-only on `.py`/`.tsx` files; zero edits to `gem` checkpoints (Coordinator owns `gem` recovery); single bounded, `truststore`-verified, no-redirect live probe per external portal (`User-Agent: CriticalCareTenderIntelligence/0.1`); zero CAPTCHA, authentication, TLS, or `robots.txt` bypasses.

---

## Executive Summary

1. **Live Availability Probe of All `9` Previously Unavailable External Portals (`2026-12-07 09:53–09:54 IST`, Section 11):**
   - **`1 / 9` Recovered Online Today — `icmr` (`https://www.icmr.gov.in/tenders`):** Returned **`HTTP 200 OK`** (`1,383 ms`, `text/html; charset=utf-8`, `nginx`, title *`Tenders | Indian Council of Medical Research | Government of India`*), recovering from persistent `HTTP 500` on `6 Dec 2026`.
   - **`8 / 9` Remain Externally Unavailable:** `cppp` (`TimeoutError` `12.3s`), `cppp-epublish` (`HTTP 302 → Announcement.html`), `chandigarh-etenders` (`HTTP 302 → Announcement.html`), `haryana-etenders` (`HTTP 302 → Announcement.html`), `hp-etenders` (`HTTP 302 → Announcement.html`), `jk-etenders` (`ConnectionResetError` `[Errno 54]`), `gmsh-sector16` (`chdpr.gov.in/robots.txt` `HTTP 500`), and `igmc-shimla` (`TimeoutError` `12.6s`).
2. **Immediate Live Recovery of `icmr` on Scan `142ffcff-394f-434c-8fe2-e51e68fa8fd4` (`09:55:30–09:56:03 IST`, Section 6):**
   - Triggered `POST http://127.0.0.1:8775/scans/142ffcff-394f-434c-8fe2-e51e68fa8fd4/actions` with `{"action": "resume_source", "source_key": "icmr"}` (using `resume_source` rather than `retry_source` because `retry_source` only queues `can_retry` page `tenders-1` while `resume_source` queues both failed `tenders-1` and all 5 deferred pages `tenders-2..6` without touching `gem` or any other source).
   - **Result:** **`6 / 6` ICMR pages completed cleanly in `32.4s`** (`1,018,760` B fetched across `78` observed live pages), committing **`300`** listing observations (`50`/page), **`+42`** net new PostgreSQL `source_observations` (`386 → 428`), **`2`** refreshed existing candidates (`GEM/2026/B/8107271` on p5, `GEM/2026/B/8032317` on p6; `0` duplicates), raising `completed_healthy_sources` from `18 → 19` and reducing non-GeM incomplete checkpoints on Scan `142ffcff` from **`88 → 82`**.
3. **Full Accountability for All `88` Non-GeM Incomplete Checkpoints of Scan `142ffcff` (Section 6):**
   - **`6` recovered today (`icmr` `tenders-1..6`)**, **`53` genuinely blocked by upstream external outages** across `7` portals (`cppp` 13, `cppp-epublish` 2, `chandigarh-etenders` 6, `haryana-etenders` 10, `hp-etenders` 13, `jk-etenders` 8, `igmc-shimla` 1), and **`29` gated by GePNIC 2X interactive search CAPTCHA** (`punjab-eproc` 8, `uttarakhand-etenders` 21).
4. **Human-Assisted GePNIC 2X Search Root-Cause Audit (`punjab-eproc`, `uttarakhand-etenders`, Section 12):**
   - Identified the **exact reproducible code defect** explaining why `/assistance` displays **`0` active tasks** despite `punjab-eproc` (`1/9`) and `uttarakhand-etenders` (`1/22`) failing on search routes: legacy Tapestry search URLs on GePNIC 2X portals return a session-expired HTML shell classified as **`AUTH_REQUIRED`** (`nic_organisations.py:224-228`), whereas `scan_assistance` task insertion (`scans_worker.py:319-321`), `blocked_captcha` source badge (`scans.py:211-212`), and `/assistance` host diagnostics (`main.py:345`) trigger **only** on `CAPTCHA_REQUIRED`. Worse, `AUTH_REQUIRED` latches a host-wide `scan_hosts.block_code = 'AUTH_REQUIRED'` (`scans_worker.py:29,315-318`), which will pre-fail even the working GePNIC 2X public JSON `latest-home` page in future scans (`scans.py:140-143,259-260`) until cleared.
5. **Six-Region Source Coverage & Concrete Discoverability Gaps (Sections 13–15):**
   - All `6` target regions remain active with **`16`** unique live `verified_active` tenders (`17` region-tender links; `GEM/2026/B/8129042` spans Punjab + J&K) across `46` registered sources (`28` active adapters, `87` tracked source requirements). Documented 3 concrete non-policy discoverability/operational gaps (GeM buyer-keyword queries for 4 dedicated scopes, `Firozpur`/`Agroha` geography aliases, and stale `scan_hosts.block_code` clearing on `eprocure.gov.in`, `eproc.punjab.gov.in`, `uktenders.gov.in`).

---

## Section 11: Live Availability Probe of All `9` Previously Unavailable External Portals (`7 Dec 2026`)

Every portal received **exactly one** respectful, bounded HTTPS `GET` via `backend/.venv/bin/python` with system `truststore` TLS validation, `NoRedirect()`, `User-Agent: CriticalCareTenderIntelligence/0.1`, `12s` socket timeout, and a `1.5s` spacing between the two `eprocure.gov.in` paths.

| # | Source Key | Probed URL | Timestamp (`IST`) | HTTP Status | Redirect / Error Detail | Latency | 6 Dec 2026 Baseline | Changed Today? |
| ---: | --- | --- | --- | :---: | --- | ---: | --- | :---: |
| 1 | `cppp` | `https://eprocure.gov.in/eprocure/app` | `09:53:49` | *None* | `TimeoutError: The read operation timed out` | `12,272 ms` | `ACCESS_DENIED` (`403`) in Scan `142ffcff` / `TIMEOUT` at 04:08 | **No (still down)** |
| 2 | `cppp-epublish` | `https://eprocure.gov.in/epublish/app` | `09:54:03` | **`302`** | `Location: https://eprocure.gov.in/Announcement.html` (`Server`) | `6,301 ms` | `302 → Announcement.html` (host held on `ACCESS_DENIED`) | **No (still NIC maintenance)** |
| 3 | `chandigarh-etenders` | `https://etenders.chd.nic.in/nicgep/app` | `09:54:09` | **`302`** | `Location: https://etenders.chd.nic.in/Announcement.html` | `286 ms` | `302 → Announcement.html` | **No (still NIC maintenance)** |
| 4 | `haryana-etenders` | `https://etenders.hry.nic.in/nicgep/app` | `09:54:09` | **`302`** | `Location: https://etenders.hry.nic.in/Announcement.html` | `5,360 ms` | `302 → Announcement.html` | **No (still NIC maintenance)** |
| 5 | `hp-etenders` | `https://hptenders.gov.in/nicgep/app` | `09:54:15` | **`302`** | `Location: https://hptenders.gov.in/Announcement.html` | `3,333 ms` | `302 → Announcement.html` | **No (still NIC maintenance)** |
| 6 | `jk-etenders` | `https://jktenders.gov.in/nicgep/app` | `09:54:18` | *None* | `URLError` / `ConnectionResetError: [Errno 54] Connection reset by peer` | `120 ms` | `302 → Announcement.html` + `TIMEOUT` | **No (still down / TCP reset)** |
| 7 | `gmsh-sector16` | `https://chdpr.gov.in/robots.txt` | `09:54:18` | **`500`** | `HTTPError 500: Internal Server Error` (HTML `<title>404 Page Not Found</title>` served with HTTP 500) | `1,147 ms` | `HTTP 500` on `robots.txt` (persistent since 28 Nov) | **No (still HTTP 500)** |
| 8 | `igmc-shimla` | `https://igmcshimla.edu.in/meta/meta_tender.jsp` | `09:54:19` | *None* | `TimeoutError: The read operation timed out` | `12,623 ms` | `TIMEOUT` | **No (still timing out)** |
| **9** | **`icmr`** | **`https://www.icmr.gov.in/tenders`** | **`09:54:32`** | **`200`** | **`HTTP 200 OK` (`text/html; charset=utf-8`, `nginx`, title `Tenders \| Indian Council of Medical Research \| Government of India`)** | **`1,383 ms`** | **`HTTP 500` (`HTTP_ERROR`)** | **YES — ONLINE & RECOVERED** |

### Live Recovery & Ingestion Results for `icmr` on Scan `142ffcff-394f-434c-8fe2-e51e68fa8fd4`

- **Action Dispatched (`2026-12-07 09:55:30 IST`):**
  ```bash
  POST http://127.0.0.1:8775/scans/142ffcff-394f-434c-8fe2-e51e68fa8fd4/actions
  Content-Type: application/json
  {"action": "resume_source", "source_key": "icmr"}
  ```
  *(Note: In `backend/critical_app/scans.py:324-326`, `retry_source` only re-queues pages where `can_retry=True` — i.e., page 1 `tenders-1` — leaving sibling deferred pages `tenders-2..6` stuck in `deferred`. `resume_source` re-queues both `can_retry` and `can_continue` pages scoped strictly to `source_key="icmr"`, leaving `gem` and all other sources untouched.)*
- **Page-by-Page Committed Checkpoints (`09:55:31 → 09:56:03 IST`):**

| Page # | `page_key` | Status | Attempts | Committed Obs | Candidates | Bytes | Completed At (`IST`) | Listing Drift vs Prior Snapshot |
| ---: | --- | :---: | ---: | ---: | ---: | ---: | --- | --- |
| 1 | `tenders-1` | `completed` | 2 | 50 | 0 | `178,736` | `09:55:34` | `+7` added, `7` absent, `0` changed, `6` reordered |
| 2 | `tenders-2` | `completed` | 1 | 50 | 0 | `165,337` | `09:55:42` | `+7` added, `7` absent, `0` changed, `0` reordered |
| 3 | `tenders-3` | `completed` | 1 | 50 | 0 | `164,493` | `09:55:47` | `+7` added, `7` absent, `0` changed, `0` reordered |
| 4 | `tenders-4` | `completed` | 1 | 50 | 0 | `167,999` | `09:55:53` | `+7` added, `7` absent, `0` changed, `0` reordered |
| 5 | `tenders-5` | `completed` | 1 | 50 | 1 | `169,583` | `09:55:58` | `+7` added, `7` absent (`GEM/2026/B/8107271`) |
| 6 | `tenders-6` | `completed` | 1 | 50 | 1 | `172,612` | `09:56:03` | `+7` added, `7` absent (`GEM/2026/B/8032317`) |
| **Total** | **6 / 6 pages** | **`completed`** | — | **`300`** | **`2`** | **`1,018,760`** | **`32.4s`** | **78 live ICMR pages observed; `0` follow-ups needed >p6** |

- **Database Delta Verified:**
  - `source_observations` for `icmr`: **`386 → 428` (`+42` net new historical/current rows)**, `last_seen = 2026-12-07 09:56:03+05:30`.
  - Candidate records linked (`0` duplicates created):
    - `b3a8c54e-fc9d-4ec6-ac40-f46e7791b233` — `GEM/2026/B/8107271` (*Medical equipment package*, `review` / `unknown`, deadline `2026-10-22 17:00+05:30`, historical/expired).
    - `acdfddb6-ac0d-4457-8ad3-59ff229d5527` — `GEM/2026/B/8032317` (*Medical equipment package*, `review` / `unknown`, deadline `2026-10-07 09:00+05:30`, historical/expired).
  - Scan `142ffcff` `icmr` status: `failed (0/6)` → **`completed (6/6)`**; `/assistance` `completed_healthy_sources`: `18 → 19`; non-GeM incomplete checkpoints: **`88 → 82`**.

---

## Section 6: Accountable Outcome for All `88` Non-GeM Incomplete Checkpoints of Scan `142ffcff-394f-434c-8fe2-e51e68fa8fd4`

### 6.1 Summary Roll-Up (`88` Starting → `6` Recovered Today + `82` Remaining)

| Source Key | Starting Incomplete (`09:50 IST`) | Failed | Deferred | Error Code(s) & HTTP | Live 7 Dec Availability | Retry / Resume Eligibility (`scans.py`) | Final Phase 14 Outcome |
| --- | ---: | ---: | ---: | --- | --- | --- | --- |
| **`icmr`** | **6** | 1 | 5 | `HTTP_ERROR` (`500`) | **Online (`HTTP 200`)** | Eligible (`can_retry=1`, `can_continue=5`) | **RECOVERED (`6/6` completed today)** |
| `chandigarh-etenders` | 6 | 3 | 3 | `REDIRECT_DISALLOWED` (`302`) | Unavailable (`302 → Announcement.html`) | `can_retry=False`, `can_continue=True` (3 deferred), held out due to live outage | **Externally blocked (NIC maintenance)** |
| `cppp` | 13 | 1 | 12 | `ACCESS_DENIED` (`403`) | Unavailable (`TimeoutError` `12.3s`) | `can_retry=False`, `can_resume=False` (`scan_hosts.block_code='ACCESS_DENIED'`) | **Externally blocked (NIC outage + host lock)** |
| `cppp-epublish` | 2 | 2 | 0 | `ACCESS_DENIED` (`attempts=0`) | Unavailable (`302 → Announcement.html`) | `can_retry=False`, `can_resume=False` (blocked by `eprocure.gov.in` host lock) | **Externally blocked (NIC maintenance + host lock)** |
| `haryana-etenders` | 10 | 4 | 6 | `REDIRECT_DISALLOWED` (`302`) | Unavailable (`302 → Announcement.html`) | `can_retry=False`, `can_continue=True` (6 deferred), held out due to live outage | **Externally blocked (NIC maintenance)** |
| `hp-etenders` | 13 | 4 | 9 | `REDIRECT_DISALLOWED` (`302`) | Unavailable (`302 → Announcement.html`) | `can_retry=False`, `can_continue=True` (9 deferred), held out due to live outage | **Externally blocked (NIC maintenance)** |
| `igmc-shimla` | 1 | 1 | 0 | `TIMEOUT` | Unavailable (`TimeoutError` `12.6s`) | `can_retry=True` (transient), held out — live probe confirmed persistent timeout | **Externally blocked (persistent timeout)** |
| `jk-etenders` | 8 | 3 | 5 | `REDIRECT_DISALLOWED` (`302`, 1) + `TIMEOUT` (2) | Unavailable (`ConnectionResetError`) | `can_retry=True` (2 timeout), `can_continue=True` (5 deferred), held out — live TCP reset | **Externally blocked (NIC outage / TCP reset)** |
| `punjab-eproc` | 8 | 1 | 7 | `AUTH_REQUIRED` | GePNIC 2X online (`latest-home` `1/9` OK; search CAPTCHA-gated) | `can_retry=False`, `can_resume=False` (`scan_hosts.block_code='AUTH_REQUIRED'`) | **Human CAPTCHA assistance required** |
| `uttarakhand-etenders` | 21 | 1 | 20 | `AUTH_REQUIRED` | GePNIC 2X online (`latest-home` `1/22` OK; search CAPTCHA-gated) | `can_retry=False`, `can_resume=False` (`scan_hosts.block_code='AUTH_REQUIRED'`) | **Human CAPTCHA assistance required** |
| **Total Non-GeM** | **88** | **21** | **67** | — | **`1` online / `7` down / `2` CAPTCHA-search** | **`6` recovered, `82` honestly retained** | **`6` Recovered · `53` External Outage · `29` CAPTCHA** |

*(Note: Closing-today and closing-week checkpoints planned for `2026-12-06` — `closing-today:2026-12-06:1` and `closing-week:2026-12-06:1` — also incur `LISTING_WINDOW_EXPIRED` if retried on `2026-12-07` (`nic_portal.py:386-387,406-407`), so even after NIC maintenance clears, fresh closing-window scans should use a new scan rather than replaying elapsed `2026-12-06` date keys.)*

### 6.2 Complete Per-Checkpoint Accountability Ledger (All `88` Non-GeM Rows from `scan_pages`)

| # | Source Key | Page # | `page_key` | Starting Status (`att`) | `error_code` (`HTTP`) | `retryable` | 7 Dec Availability | Recovery Outcome |
| ---: | --- | ---: | --- | --- | --- | :---: | --- | --- |
| 1 | `chandigarh-etenders` | 1 | `latest-home` | `failed` (`1`) | `REDIRECT_DISALLOWED` (`302`) | `f` | `302 Announcement.html` | External NIC maintenance |
| 2 | `chandigarh-etenders` | 2 | `closing-today:2026-12-06:1` | `failed` (`1`) | `REDIRECT_DISALLOWED` (`302`) | `f` | `302 Announcement.html` | External NIC maintenance (+ date elapsed) |
| 3 | `chandigarh-etenders` | 200 | `organisation:chandigarh-admin` | `failed` (`1`) | `REDIRECT_DISALLOWED` (`302`) | `f` | `302 Announcement.html` | External NIC maintenance |
| 4 | `chandigarh-etenders` | 201 | `organisation:health-department` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 5 | `chandigarh-etenders` | 202 | `organisation:gmch-sector32` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 6 | `chandigarh-etenders` | 203 | `organisation:gmsh-sector16` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 7 | `cppp` | 1 | `latest-home` | `failed` (`1`) | `ACCESS_DENIED` (`403`) | `f` | `TimeoutError` (`12.3s`) | External NIC outage (+ host lock) |
| 8 | `cppp` | 2 | `closing-today:2026-12-06:1` | `deferred` (`0`) | — | `f` | `TimeoutError` (`12.3s`) | External NIC outage (+ date elapsed) |
| 9 | `cppp` | 200 | `organisation:aiims-bathinda` | `deferred` (`0`) | — | `f` | `TimeoutError` (`12.3s`) | External NIC outage |
| 10 | `cppp` | 201 | `organisation:aiims-bilaspur` | `deferred` (`0`) | — | `f` | `TimeoutError` (`12.3s`) | External NIC outage |
| 11 | `cppp` | 202 | `organisation:aiims-rishikesh` | `deferred` (`0`) | — | `f` | `TimeoutError` (`12.3s`) | External NIC outage |
| 12 | `cppp` | 203 | `organisation:aiims-vijaypur` | `deferred` (`0`) | — | `f` | `TimeoutError` (`12.3s`) | External NIC outage |
| 13 | `cppp` | 204 | `organisation:aiims-new-delhi` | `deferred` (`0`) | — | `f` | `TimeoutError` (`12.3s`) | External NIC outage |
| 14 | `cppp` | 205 | `organisation:pgimer-chandigarh` | `deferred` (`0`) | — | `f` | `TimeoutError` (`12.3s`) | External NIC outage |
| 15 | `cppp` | 206 | `organisation:esic` | `deferred` (`0`) | — | `f` | `TimeoutError` (`12.3s`) | External NIC outage |
| 16 | `cppp` | 207 | `organisation:tmc` | `deferred` (`0`) | — | `f` | `TimeoutError` (`12.3s`) | External NIC outage |
| 17 | `cppp` | 208 | `organisation:hll-lifecare` | `deferred` (`0`) | — | `f` | `TimeoutError` (`12.3s`) | External NIC outage |
| 18 | `cppp` | 209 | `organisation:hites` | `deferred` (`0`) | — | `f` | `TimeoutError` (`12.3s`) | External NIC outage |
| 19 | `cppp` | 210 | `organisation:icmr` | `deferred` (`0`) | — | `f` | `TimeoutError` (`12.3s`) | External NIC outage |
| 20 | `cppp-epublish` | 1 | `latest-home` | `failed` (`0`) | `ACCESS_DENIED` (host lock) | `f` | `302 Announcement.html` | External NIC maintenance (+ host lock) |
| 21 | `cppp-epublish` | 2 | `closing-today:2026-12-06:1` | `failed` (`0`) | `ACCESS_DENIED` (host lock) | `f` | `302 Announcement.html` | External NIC maintenance (+ date elapsed) |
| 22 | `haryana-etenders` | 1 | `latest-home` | `failed` (`1`) | `REDIRECT_DISALLOWED` (`302`) | `f` | `302 Announcement.html` | External NIC maintenance |
| 23 | `haryana-etenders` | 2 | `closing-today:2026-12-06:1` | `failed` (`1`) | `REDIRECT_DISALLOWED` (`302`) | `f` | `302 Announcement.html` | External NIC maintenance (+ date elapsed) |
| 24 | `haryana-etenders` | 101 | `closing-week:2026-12-06:1` | `failed` (`1`) | `REDIRECT_DISALLOWED` (`302`) | `f` | `302 Announcement.html` | External NIC maintenance (+ date elapsed) |
| 25 | `haryana-etenders` | 200 | `organisation:haryana-government` | `failed` (`1`) | `REDIRECT_DISALLOWED` (`302`) | `f` | `302 Announcement.html` | External NIC maintenance |
| 26 | `haryana-etenders` | 201 | `organisation:haryana-board-corporation` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 27 | `haryana-etenders` | 202 | `organisation:hmscl` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 28 | `haryana-etenders` | 203 | `organisation:health-department` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 29 | `haryana-etenders` | 204 | `organisation:medical-education` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 30 | `haryana-etenders` | 205 | `organisation:pgims-rohtak` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 31 | `haryana-etenders` | 206 | `organisation:nhm-haryana` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 32 | `hp-etenders` | 1 | `latest-home` | `failed` (`1`) | `REDIRECT_DISALLOWED` (`302`) | `f` | `302 Announcement.html` | External NIC maintenance |
| 33 | `hp-etenders` | 2 | `closing-today:2026-12-06:1` | `failed` (`1`) | `REDIRECT_DISALLOWED` (`302`) | `f` | `302 Announcement.html` | External NIC maintenance (+ date elapsed) |
| 34 | `hp-etenders` | 101 | `closing-week:2026-12-06:1` | `failed` (`1`) | `REDIRECT_DISALLOWED` (`302`) | `f` | `302 Announcement.html` | External NIC maintenance (+ date elapsed) |
| 35 | `hp-etenders` | 200 | `organisation:medical-education` | `failed` (`1`) | `REDIRECT_DISALLOWED` (`302`) | `f` | `302 Announcement.html` | External NIC maintenance |
| 36 | `hp-etenders` | 201 | `organisation:medical-services` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 37 | `hp-etenders` | 202 | `organisation:health-department` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 38 | `hp-etenders` | 203 | `organisation:nhm-himachal` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 39 | `hp-etenders` | 204 | `organisation:igmc-shimla` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 40 | `hp-etenders` | 205 | `organisation:rpgmc-tanda` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 41 | `hp-etenders` | 206 | `organisation:slbsgmch-nerchowk` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 42 | `hp-etenders` | 207 | `organisation:gmc-chamba` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 43 | `hp-etenders` | 208 | `organisation:gmc-hamirpur` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| 44 | `hp-etenders` | 209 | `organisation:gmc-nahan` | `deferred` (`0`) | — | `f` | `302 Announcement.html` | External NIC maintenance |
| **45** | **`icmr`** | **1** | **`tenders-1`** | `failed` (`1`) | `HTTP_ERROR` (`500`) | `t` | **`HTTP 200 OK`** | **RECOVERED (`50` obs, `0` cand, `09:55:34 IST`)** |
| **46** | **`icmr`** | **2** | **`tenders-2`** | `deferred` (`0`) | — | `f` | **`HTTP 200 OK`** | **RECOVERED (`50` obs, `0` cand, `09:55:42 IST`)** |
| **47** | **`icmr`** | **3** | **`tenders-3`** | `deferred` (`0`) | — | `f` | **`HTTP 200 OK`** | **RECOVERED (`50` obs, `0` cand, `09:55:47 IST`)** |
| **48** | **`icmr`** | **4** | **`tenders-4`** | `deferred` (`0`) | — | `f` | **`HTTP 200 OK`** | **RECOVERED (`50` obs, `0` cand, `09:55:53 IST`)** |
| **49** | **`icmr`** | **5** | **`tenders-5`** | `deferred` (`0`) | — | `f` | **`HTTP 200 OK`** | **RECOVERED (`50` obs, `1` cand `8107271`, `09:55:58 IST`)** |
| **50** | **`icmr`** | **6** | **`tenders-6`** | `deferred` (`0`) | — | `f` | **`HTTP 200 OK`** | **RECOVERED (`50` obs, `1` cand `8032317`, `09:56:03 IST`)** |
| 51 | `igmc-shimla` | 1 | `tenders` | `failed` (`1`) | `TIMEOUT` | `t` | `TimeoutError` (`12.6s`) | External persistent timeout |
| 52 | `jk-etenders` | 1 | `latest-home` | `failed` (`1`) | `REDIRECT_DISALLOWED` (`302`) | `f` | `ConnectionResetError` | External NIC outage / TCP reset |
| 53 | `jk-etenders` | 2 | `closing-today:2026-12-06:1` | `failed` (`1`) | `TIMEOUT` | `t` | `ConnectionResetError` | External NIC outage (+ date elapsed) |
| 54 | `jk-etenders` | 200 | `organisation:health-medical-education` | `failed` (`1`) | `TIMEOUT` | `t` | `ConnectionResetError` | External NIC outage / TCP reset |
| 55 | `jk-etenders` | 201 | `organisation:jkmscl` | `deferred` (`0`) | — | `f` | `ConnectionResetError` | External NIC outage / TCP reset |
| 56 | `jk-etenders` | 202 | `organisation:skims` | `deferred` (`0`) | — | `f` | `ConnectionResetError` | External NIC outage / TCP reset |
| 57 | `jk-etenders` | 203 | `organisation:gmc-jammu` | `deferred` (`0`) | — | `f` | `ConnectionResetError` | External NIC outage / TCP reset |
| 58 | `jk-etenders` | 204 | `organisation:gmc-srinagar` | `deferred` (`0`) | — | `f` | `ConnectionResetError` | External NIC outage / TCP reset |
| 59 | `jk-etenders` | 205 | `organisation:nhm-jk` | `deferred` (`0`) | — | `f` | `ConnectionResetError` | External NIC outage / TCP reset |
| 60 | `punjab-eproc` | 2 | `closing-today:2026-12-06:1` | `failed` (`1`) | `AUTH_REQUIRED` | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 61 | `punjab-eproc` | 200 | `organisation:health-department` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 62 | `punjab-eproc` | 201 | `organisation:medical-education` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 63 | `punjab-eproc` | 202 | `organisation:phsc` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 64 | `punjab-eproc` | 203 | `organisation:nhm-punjab` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 65 | `punjab-eproc` | 204 | `organisation:bfuhs` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 66 | `punjab-eproc` | 205 | `organisation:aims-mohali` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 67 | `punjab-eproc` | 206 | `organisation:pilbs-mohali` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 68 | `uttarakhand-etenders` | 2 | `closing-today:2026-12-06:1` | `failed` (`1`) | `AUTH_REQUIRED` | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 69 | `uttarakhand-etenders` | 101 | `closing-week:2026-12-06:1` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 70 | `uttarakhand-etenders` | 200 | `organisation:base-hospital-kotdwar` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 71 | `uttarakhand-etenders` | 201 | `organisation:nhm` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 72 | `uttarakhand-etenders` | 202 | `organisation:medical-health` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 73 | `uttarakhand-etenders` | 203 | `organisation:gmc-haldwani` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 74 | `uttarakhand-etenders` | 204 | `organisation:gmc-rudrapur` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 75 | `uttarakhand-etenders` | 205 | `organisation:gmc-doon` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 76 | `uttarakhand-etenders` | 206 | `organisation:medical-education` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 77 | `uttarakhand-etenders` | 207 | `organisation:gmc-srinagar-garhwal` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 78 | `uttarakhand-etenders` | 208 | `organisation:gmc-almora` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 79 | `uttarakhand-etenders` | 209 | `organisation:gmc-haridwar` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 80 | `uttarakhand-etenders` | 210 | `organisation:gmc-pithoragarh` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 81 | `uttarakhand-etenders` | 211 | `organisation:hnbumu` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 82 | `uttarakhand-etenders` | 212 | `organisation:uk-health-systems` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 83 | `uttarakhand-etenders` | 213 | `organisation:base-hospital-haldwani` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 84 | `uttarakhand-etenders` | 214 | `organisation:coronation-hospital-dehradun` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 85 | `uttarakhand-etenders` | 215 | `organisation:district-hospital-haridwar` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 86 | `uttarakhand-etenders` | 216 | `organisation:district-hospital-almora` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 87 | `uttarakhand-etenders` | 217 | `organisation:bd-pandey-nainital` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |
| 88 | `uttarakhand-etenders` | 218 | `organisation:base-hospital-almora` | `deferred` (`0`) | — | `f` | GePNIC 2X CAPTCHA search | Human CAPTCHA assistance required |

---

## Section 12: Human-Assisted GePNIC 2X Search Validation (`punjab-eproc`, `uttarakhand-etenders`)

### 12.1 Architecture Verification (Backend + Frontend)

Inspected the complete Human Assistance pipeline across:
- **Backend:** [`backend/critical_app/scans_worker.py`](../backend/critical_app/scans_worker.py) (`L29`, `L66-74`, `L305-344`), [`backend/critical_app/scans.py`](../backend/critical_app/scans.py) (`L140-143`, `L209-215`, `L250-260`, `L361-386`), [`backend/critical_app/main.py`](../backend/critical_app/main.py) (`L340-411`), [`backend/critical_app/adapters/nic_portal.py`](../backend/critical_app/adapters/nic_portal.py) (`L76-162`, `L334-470`), and [`backend/critical_app/adapters/nic_organisations.py`](../backend/critical_app/adapters/nic_organisations.py) (`L217-239`).
- **Frontend:** [`web/app/scan-assistance.tsx`](../web/app/scan-assistance.tsx) (`L1-116`), [`web/app/scan-workspace.tsx`](../web/app/scan-workspace.tsx) (`L91-92`, `L218`, `L589`, `L601`, `L651`, `L719`), and [`web/app/page.tsx`](../web/app/page.tsx) (`L1005-1047`).
- **Live `/assistance` API Snapshot (`2026-12-07 09:57 IST`):**
  - `tasks: []` (`0` open, `0` deferred, `0` resolved)
  - `workflow_validation_status: "fixture_tested"` (verified by `backend/tests/test_scans.py:268-364`, `test_nic_and_aiims_jammu.py:210,236`)
  - `live_session_validation_status: "no_live_captcha_observed"`
  - `session_continuation_supported: false` (strictly `manual_only`: the UI opens the official portal in a new tab, allows Defer / Reopen / Mark Manual Task Complete, and directs operators to import downloaded PDFs; marking a task resolved intentionally leaves the listing checkpoint incomplete at `scans.py:383`)
  - `independent_source_isolation: true`, `healthy_sources_continue: true`, `completed_healthy_sources: 19`

### 12.2 Exact Root Cause: Why `/assistance` Has `0` Active Tasks Despite `punjab-eproc` (`1/9`) & `uttarakhand-etenders` (`1/22`) Failing

Traced end-to-end across Scan `142ffcff` live PostgreSQL state (`scan_pages`, `scan_hosts`, `scan_assistance`, `scan_events`) and source code:

1. **Page 1 (`latest-home`) succeeds via GePNIC 2X JSON:** `NICTenderAdapter.fetch()` (`nic_portal.py:365-370`) detects `is_gepnic2x_login_shell(html)` on `/nicgep/app` and calls `fetch_gepnic2x_home()` (`/nggepnic_home_service/home/getToken` + `/home/get-home-page-active-tenders`), committing `17` observations on `punjab-eproc` and `13` on `uttarakhand-etenders`.
2. **Page 2 (`closing-today:2026-12-06:1`) still requests the legacy Tapestry URL:** `NICTenderAdapter.fetch()` (`nic_portal.py:382-403`) hits `https://eproc.punjab.gov.in/nicgep/app?page=FrontEndListTendersbyDate&service=page` and `https://uktenders.gov.in/nicgep/app?page=FrontEndListTendersbyDate&service=page` — **not** the GePNIC 2X JSON search endpoints (`/nggepnic_home_service/activesearch/tender-auction-by-closing-list` or `/rightmenu/tenders-organisation-list`).
3. **Legacy Tapestry URL returns `AUTH_REQUIRED`, not `CAPTCHA_REQUIRED`:** On migrated GePNIC 2X hosts, the legacy Tapestry query returns an HTTP 200 HTML page saying *"Your session in the client area has expired ... Click here to Re-Login"*. `classify_nic_html_block()` (`nic_organisations.py:224-228`) maps `SESSION_EXPIRED_MARKERS` to **`FetchError("AUTH_REQUIRED", "The legacy NIC endpoint returned a session-expired re-login page (migrated GePNIC 2X portals require interactive CAPTCHA on new search routes).")`**.
4. **Assistance task creation is strictly gated on `code == 'CAPTCHA_REQUIRED'`:**
   - `scans_worker.py:319-321`:
     ```python
     if host_updated and code == 'CAPTCHA_REQUIRED':
         conn.execute('''INSERT INTO scan_assistance(scan_id,source_key,page_key,reason) ...''')
     ```
   - Because `code` is `'AUTH_REQUIRED'`, **no row is inserted into `scan_assistance`** (`0` rows in PostgreSQL).
   - `scans.py:210-212` assigns source status `'partial'` instead of `'blocked_captcha'`, so `scan-workspace.tsx:589,601` suppresses the CAPTCHA guidance banner and `"Review CAPTCHA Tasks"` link for both sources.
   - `main.py:345` queries `SELECT host FROM scan_hosts WHERE block_code='CAPTCHA_REQUIRED'`, returning `blocked_captcha_hosts: []` and `live_session_validation_status: "no_live_captcha_observed"`.
5. **Reproducible Second-Order Defect (Host-Wide `scan_hosts.block_code` Poisoning):**
   - `AUTH_REQUIRED` is in `ACCESS_BLOCKS` (`scans_worker.py:29`), so `scans_worker.py:315-318` permanently wrote `block_code = 'AUTH_REQUIRED'` onto `scan_hosts` for **`eproc.punjab.gov.in`** and **`uktenders.gov.in`**.
   - Consequently, in any future scan, `start_scan()` (`scans.py:140-143`) and `claim_page()` (`scans_worker.py:66-69`) will **immediately pre-fail even page 1 (`latest-home`)**, and `scans.py:250-260` disables `can_rescan` (`Rescan Supported Pages`) — breaking automated retrieval of the healthy, unauthenticated GePNIC 2X public JSON homepage!
   - *(Note: The exact same host-lock persistence also affects `eprocure.gov.in`, which still carries `block_code = 'ACCESS_DENIED'` from `cppp` page 1 even though `/epublish/app` returned `HTTP 302 Announcement.html` today, causing `cppp-epublish` to pre-fail with `attempts=0`.)*

**Reproducible Code Defects Reported to `@coordinator` (Read-Only Assessment):**
- **Defect A (`nic_portal.py:382-470`, `nic_organisations.py:224-228`, `scans_worker.py:315-321`):** On migrated GePNIC 2X portals (`punjab-eproc`, `uttarakhand-etenders`), search/organisation endpoints (`closing-today`, `closing-week`, `organisation:*`) raise `AUTH_REQUIRED` instead of `CAPTCHA_REQUIRED`, failing to populate `scan_assistance` and latching host-wide `scan_hosts.block_code = 'AUTH_REQUIRED'` that blocks future `latest-home` public JSON reads. Fix: emit `CAPTCHA_REQUIRED` for GePNIC 2X search routes (or probe the GePNIC 2X search route which naturally returns `HTTP 400 {"error-details":{"captcha":...}}` → `CAPTCHA_REQUIRED` via `nic_portal.py:121-134`), scope search-route CAPTCHA locks so they do not pre-fail `latest-home`, and clear stale `AUTH_REQUIRED` host locks on `eproc.punjab.gov.in` and `uktenders.gov.in`.
- **Defect B (`scans_worker.py:29,315-318` & `scans.py:140-143,250-260`):** `scan_hosts.block_code` (`ACCESS_DENIED` on `eprocure.gov.in`, `AUTH_REQUIRED` on `eproc.punjab.gov.in` & `uktenders.gov.in`) has no expiry or operator-triggered host-reset control once upstream portals recover from maintenance.

### 12.3 Actionable Operator Instructions for Manual GePNIC 2X CAPTCHA Continuation

Because `session_continuation_supported = false` by design (no automated CAPTCHA solving or browser-session hijacking is performed), follow these exact steps whenever checking CAPTCHA-gated GePNIC 2X search routes on **Punjab eProcurement** (`https://eproc.punjab.gov.in/`) or **Uttarakhand eTenders** (`https://uktenders.gov.in/`):

1. **Open the Official GePNIC 2X Portal in Your Browser:**
   - **Punjab:** `https://eproc.punjab.gov.in/` (Vue SPA home; do **not** use `/nicgep/app`, which is the bidder login form).
   - **Uttarakhand:** `https://uktenders.gov.in/` (Vue SPA home).
2. **Navigate to Targeted Search & Complete the Official Portal CAPTCHA Directly:**
   - **Tenders by Organisation** (*Right Menu → Tenders by Organisation*): Enter the displayed CAPTCHA and filter for the target health organisations:
     - *Punjab (`7` priority orgs):* `Department of Health and Family Welfare`, `Department of Medical Education and Research`, `Punjab Health System Corporation`, `National Health Mission`, `Baba Farid University of Health Sciences`, `Dr B R Ambedkar Inst. of Medical Sciences - Mohali`, `Punjab Institute of Liver and Biliary Sciences` (`PILBS`).
     - *Uttarakhand (`19` priority orgs):* `MHFW - DG (Medical Health)`, `Director (Medical Education)`, `Director (NHM Uttarakhand Health and Family Welfare Society Dehradun)`, `Principal - Government Doon Medical College Dehradun`, `Principal - Government Medical College Haldwani`, `Principal Vir Chandra Singh Garhwali Institute of Medical Science and Research` (HNB Base Hospital / GMC Srinagar Garhwal), `Principal Soban Singh Jeena Government Institute of Medical Science and Research Almora`, `Principal- Government Medical College Haridwar`, `Principal Government Medical College Pithoragarh`, `Principal Government Medical College Rudrapur`, `VC-H.N. Bahuguna Medical Education University Dehradun`, plus Base/District Hospitals (Kotdwar, Haldwani, Dehradun Coronation, Haridwar, Almora, B.D. Pandey Nainital).
   - **Tenders by Closing Date** (*Active Tenders / Tenders Closing Today & Within 7 Days*): Enter the portal CAPTCHA and inspect medical equipment notices matching Ventilators, Multipara Patient Monitors, Defibrillators, Syringe/Infusion Pumps, and C-Arm Systems.
3. **Download & Import Official Documents into CriticalCare:**
   - Download the official NIT / SBD / BOQ / Corrigendum PDFs directly from the portal.
   - Open `http://127.0.0.1:3010` → **Tenders** (existing tender detail view → *Import Official Document*) or **Standalone Official Import** for newly spotted notices not yet in PostgreSQL.
   - If a task is present under **Human Assistance** (`#assistance`), click **Mark Manual Task Complete** after importing the documents (remembering this records human review completion and intentionally preserves the automated checkpoint audit trail).
   - **Validation Honesty Note:** No live CAPTCHA solve has been executed in this automated run; live-session CAPTCHA workflow remains `fixture_tested` / `no_live_captcha_observed`.

---

## Sections 13, 14 & 15: Remaining Source Capabilities, Discoverability Gaps & 6-Region Operational Ledger (`7 Dec 2026 ~09:57 IST`)

### 13.1 Current Source Registry & Requirements Classification (`87` Requirements · `46` PG Sources · `28` Adapters)

From live `GET http://127.0.0.1:8775/coverage/sources` (post-ICMR recovery):

| Classification | Count | Notes (`7 Dec 2026`) |
| --- | ---: | --- |
| `automated_validated` | **9** | Fully validated on latest scan with `0` remaining pages |
| `automated_partial` | **19** | Includes newly recovered **`icmr` (`6/6` pages completed today, `0` remaining, `428` obs)**, `gem`, `hites`, `hll`, `skims`, `punjab-eproc`, `uttarakhand-etenders`, and `6` NIC maintenance portals + `igmc-shimla` |
| `shared_publication` | **24** | Monitored via shared official portals (`hp-etenders`, `uttarakhand-etenders`, `shkm-gmc`, etc.) |
| `manual_only` | **19** | Audited and closed in Phase 13 (`docs/phase13-hites-hmscl-regional.md` §10.1 — not repeated) |
| `permission_required` | **15** | Audited and closed in Phase 13 (§10.3 — explicit copyright/reproduction/WAF terms; indirect GeM/CPPP routes active) |
| `temporarily_unavailable` | **1** | `gmsh-sector16` (`chdpr.gov.in/robots.txt` still `HTTP 500` today) |
| `no_relevant_route` / `not_implemented` / `user_disabled` | **0 / 0 / 0** | Zero unimplemented or user-disabled gaps |
| **Total** | **87** | **`19 / 28` active adapters completed cleanly in Scan `142ffcff` (+ `icmr` recovered today)** |

### 14.1 Concrete Non-Policy Discoverability & Operational Gaps (Zero Duplication of Phase 13 Policy Audits)

Without re-auditing the already-closed `19` `manual_only` and `15` `permission_required` portals from Phase 13, live code and DB inspection identified **4 concrete, legitimately actionable improvements** (for `@coordinator` prioritization):

1. **GePNIC 2X Human-Assistance Surfacing & Public-Home Protection (`nic_portal.py`, `nic_organisations.py`, `scans_worker.py`):** Fix Defect A above so `punjab-eproc` and `uttarakhand-etenders` search routes emit `CAPTCHA_REQUIRED` into `scan_assistance` without poisoning `latest-home` via host-wide `scan_hosts.block_code`.
2. **Stale Host Block Recovery Control (`scans.py` / `scans_worker.py`):** Add a safe operator/rescan reset or time-bounded probe for `scan_hosts.block_code` (`ACCESS_DENIED` / `AUTH_REQUIRED`), preventing `eprocure.gov.in` (`cppp` + `cppp-epublish`), `eproc.punjab.gov.in`, and `uktenders.gov.in` from staying permanently pre-failed after upstream NIC maintenance ends.
3. **Missing Dedicated GeM `buyer-keyword` Queries (`backend/critical_app/adapters/gem.py:82-98,228-245`):** Currently `15` major regional/national buyers have dedicated `buyer-keyword` queries on GeM, while **`4` mandatory dedicated scopes** rely only on general category/consignee searches:
   - `pilbs-mohali` (*Punjab Institute of Liver and Biliary Sciences*)
   - `bbmb-nangal` (*Bhakra Beas Management Board / BBMB Hospital Nangal*)
   - `mamc-agroha` (*Maharaja Agrasen Medical College Agroha*)
   - `gmc-srinagar-garhwal` (*VCSG GMC / HNB Base Hospital Srinagar Garhwal*)
   - plus `northern-railway-firozpur` (*Northern Railway Firozpur Division* — currently umbrella `ireps` only).
4. **Targeted Delivery-Geography Aliases (`backend/critical_app/delivery_geography.py:56`):**
   - Add **`Firozpur`** spelling alias alongside existing **`Ferozepur`** (Punjab) so Indian Railways / GeM consignee lines using `Firozpur` classify cleanly.
   - Add standalone **`Agroha`** / PIN **`125047`** → Haryana (`Hisar`) mapping for MAMC Agroha notices that omit `Hisar` or `Haryana`.
5. **No Newly Available Official Institutional Route Today:** Across all `9` previously unavailable portals probed live on `7 Dec 2026`, **only `icmr`** came back online (and its `6/6` checkpoints are already recovered above); all `6` NIC maintenance portals, `gmsh-sector16`, and `igmc-shimla` remain externally blocked.

### 15.1 Six-Region Operational Ledger (Live PostgreSQL State `2026-12-07 09:56 IST`)

Total target-region live inventory: **`16` unique `verified_active` tenders** (`17` region-tender links because `GEM/2026/B/8129042` delivers to both Punjab and Jammu & Kashmir), covering **all `6` mandatory regions** (`Chandigarh: 6`, `Punjab: 3`, `Jammu & Kashmir: 3`, `Haryana: 3`, `Himachal Pradesh: 1`, `Uttarakhand: 1`).

| Region | DB Target Tenders | Confirmed Equip | Live `verified_active` | Matrix Pages Done / Rem | Implemented / Checked Sources | Live `verified_active` Tenders (`IST` Deadlines) & Current Operational Posture |
| --- | ---: | ---: | ---: | ---: | :---: | --- |
| **1. Punjab** | **9** | **3** | **3** | `23 / 8` | `5 / 5` | **VA (`3`):** `GEM/2026/B/8216457` (BBMB Nangal Ventilator, `12-10 09:00`), `GEM/2026/B/8129042` (AFMS Ventilators PB+J&K, `12-16 15:00`), `GEM/2026/B/8351141` (Defibrillators, `12-19 18:00`). **Open in review (`1`):** `GEM/2026/B/8277216` (closes `12-07 14:00`). **Healthy institutional:** `aims-mohali` (`23` obs), `gmc-patiala` (`191` obs), `nhm-punjab` (`38` obs), `punjab-eproc` GePNIC 2X `latest-home` (`147` obs). **Blocked:** `8` `punjab-eproc` search/org checkpoints (GePNIC 2X CAPTCHA). |
| **2. Haryana** | **3** | **3** | **3** | `18 / 10` | `5 / 4` | **VA (`3`):** `GEM/2026/B/8033864` (PGIMS Rohtak Monitors, `12-09 09:00`), `GEM/2026/B/8051265` (HITES NCI-AIIMS Jhajjar Pumps, `12-17 15:00`), `GEM/2026/B/8319460` (DMER/PGIMS Rohtak Pumps, `12-26 16:00`). **Healthy institutional:** `kcgmc-karnal` (`195` obs), `shkm-gmc` (`36` obs, incl. Narnaul), `uhsr-rohtak` (`6` obs), `hites` (`59` obs). **HMSCL:** `58/58` RC catalogue read-only (`is_open_tender=False`). **Blocked:** `10` `haryana-etenders` checkpoints (`302 Announcement.html`). |
| **3. Jammu & Kashmir** | **21** | **17** | **3** | `22 / 8` | `5 / 4` | **VA (`3`):** `GEM/2026/B/8303377` (Monitors, `12-12 15:00`), `GEM/2026/B/8129042` (AFMS Ventilators PB+J&K, `12-16 15:00`), `GEM/2026/B/8351998` (Monitors, `2027-01-04 15:00`). **Open / held J&K bids:** `8270646` (`12-07 10:00`), `8064986` (`12-09 18:00`), `8249367` (`12-11 18:00`), `8289539` (`12-14 18:00`), `8275287` (`12-17 18:00`). **Healthy institutional:** `aiims-jammu` (`420` obs, `3/3`), `jkmscl` (`365` obs, `1/1`), `skims` (`236` obs, `11/11`). **Blocked:** `8` `jk-etenders` checkpoints (`ConnectionResetError`). |
| **4. Chandigarh** | **7** | **7** | **6** | `63 / 7` | `2 / 1` | **VA (`6`):** `GEM/2026/B/8258438` (GMCH-32 Monitors, **closes today `12-07 12:00`**), `8280209` (GMCH-32 Ventilators, **closes today `12-07 17:00`**), `8285478` (Monitors, `12-08 17:00`), `8287946` (C-Arm, `12-09 15:00`), `8270154` (PGIMER C-Arm, `12-09 16:00`), `8267858` (PGIMER Defibrillators, `12-11 11:00`). **Blocked:** `6` `chandigarh-etenders` checkpoints (`302 Announcement.html`), `gmsh-sector16` (`chdpr.gov.in` `HTTP 500`), `gmch-sector32` (`permission_required`). |
| **5. Himachal Pradesh** | **8** | **5** | **1** | `14 / 14` | `7 / 5` | **VA (`1`):** `hll` `GEM/2026/B/8315522` (HLL HP Medical Equipment Package, `9` confirmed lines / `164` devices, `12-09 17:00`). **Healthy institutional:** `aiims-bilaspur` (`329` obs, `5/5`), `hll` (`245` obs, `7/7`), `rpgmc-tanda` (`49` obs, `1/1`), `gmc-chamba` (`14` obs, `1/1`), `aimss` (`10` obs, `1/1`). **Blocked:** `13` `hp-etenders` checkpoints (`302 Announcement.html`, also holding GMC Chamba `2026_GMCC_148679_1`) + `1` `igmc-shimla` checkpoint (`TimeoutError`). |
| **6. Uttarakhand** | **8** | **8** | **1** | `58 / 21` | `3 / 3` | **VA (`1`):** `GEM/2026/B/8346503` (Monitors, `12-18 14:00`). **Open / held:** `GEM/2026/B/8005002` (AIIMS Kichha `109` Pumps, **closes today `12-07 11:00`**, `buyer_clarification` on material GeM `C3` amendment) & `7925826` (AIIMS Rishikesh Monitors, `12-22 17:00`, `human_review`). **Healthy institutional:** `aiims-rishikesh` (`426` obs, `1/1`), `uttarakhand-etenders` GePNIC 2X `latest-home` (`169` obs). **Blocked:** `21` `uttarakhand-etenders` search/org checkpoints (GePNIC 2X CAPTCHA). |
| **National / Cross-Region** | — | — | *(above)* | — | **`icmr` `6/6` OK today** | **`icmr` recovered today (`428` obs, `6/6`)**, `gem-global` (`89` obs, `5/5`), `hites` (`59` obs, `1/1`), `hll` (`245` obs, `7/7`). **Blocked:** `cppp` (`13`, `TimeoutError`), `cppp-epublish` (`2`, `302 Announcement.html`). *(GeM `4` remaining pages owned by Coordinator.)* |

---

## Verification Evidence

- **File Created (Strict Ownership):** [`docs/phase14-portal-checkpoint-recovery.md`](phase14-portal-checkpoint-recovery.md) (`0` `.py`/`.tsx` files modified; `0` `gem` checkpoints touched).
- **Live Portal Probe (`2026-12-07 09:53:49–09:54:33 IST`):** Single bounded `truststore` HTTPS `GET` per portal across all `9` targets → `1/9` online (`icmr` `HTTP 200`), `8/9` externally down (`4× 302 Announcement.html`, `2× TimeoutError`, `1× ConnectionResetError`, `1× HTTP 500`).
- **Live Scan Action & PostgreSQL Verification (`2026-12-07 09:55:30–09:57:38 IST`):**
  - `POST /scans/142ffcff-394f-434c-8fe2-e51e68fa8fd4/actions` `{"action":"resume_source","source_key":"icmr"}` → `6/6` ICMR pages `completed`, `300` observations committed (`source_observations` `386 → 428`), `2` candidates refreshed, `0` errors.
  - `GET /scans/142ffcff-394f-434c-8fe2-e51e68fa8fd4/report` → `390 / 476` completed, `86` remaining (`82` non-GeM + `4` GeM).
  - `GET /assistance` → `0` active tasks (`workflow_validation_status=fixture_tested`, `live_session_validation_status=no_live_captcha_observed`, `completed_healthy_sources=19`).
