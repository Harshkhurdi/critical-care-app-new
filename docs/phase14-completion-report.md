# CriticalCare Tender Intelligence — Phase 14 Completion Report

**Date:** 7 December 2026 (`11:27 IST`)  
**Canonical Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Live Stack:** Frontend `http://127.0.0.1:3010` · Backend `http://127.0.0.1:8775` · PostgreSQL 18 (`.runtime/pg-socket:55432`) · Worker active · `local_scan_schedule = off`  
**Schema / Parser:** Alembic `0038_phase12_new_sources` · Parser `official-layout-17`  
**Phase 13 Baseline Backup:** `criticalcare-20261206T133930Z-3e5e1dae.dump` (`7,234,357` B, SHA-256 `796abaf0d40a7d6ece6a38fde18b4446e9a6aa499f4b57c1c1f8bf6ceee6d8bf`)  
**Phase 14 Final Backup:** `criticalcare-20261207T055605Z-be168063.dump` (`7,381,628` B, SHA-256 `defae5c44b963402458f4afd6b941e033b981450c341bc44c090d2a9af3349ac`)

---

## Before-and-After Measurements (`2026-12-07 09:50 IST` → `11:27 IST`)

| Metric | Phase 13 Baseline | Phase 14 Final | Delta / Evidence |
| --- | ---: | ---: | --- |
| Canonical tender records (`corpus` + `excluded`) | `345` (`336` + `9`) | **`350`** (`341` + `9`) | **`+5`** net new from GeM checkpoint recovery (`0` deleted) |
| Confirmed equipment | `256` | **`265`** | **`+9`** |
| Verified target-region delivery | `55` | **`62`** | **`+7`** |
| Confirmed equipment with target-region delivery | `42` | **`48`** | **`+6`** |
| **`verified_active`** | `16` | **`20`** | **`+4`** newly recovered & live-verified active opportunities |
| `verified_upcoming` / `published_upcoming` | `0` / `0` | **`0`** / **`0`** | Strictly enforced |
| `likely_active` | `11` | **`9`** | `3` promoted (`8249367`, `8275287`, `8305046`); `9` verified non-promotable |
| `awaiting_verification` | `17` | **`18`** | `1` non-qualifying active HLL + `17` historical past-deadline |
| `human_review` / `buyer_clarification` / `external_blocked` | `19` / `1` / `1` | **`17`** / **`1`** / **`1`** | `8289539` promoted; `9180770` CRRT mislink preserved |
| Unknown deadlines (`deadline IS NULL` / `buckets.deadline_unknown`) | `20` / `19` | **`20` / `19`** | Reconciled (`7926140` is `deadline_verification='conflicting'`) |
| Unknown geography (`unverified`) | `34` | **`29`** | **`-5`** resolved via `official-layout-17` & geography aliases |
| Historical partial verification jobs | `1,691` | **`1,714`** (`4` baseline recoverable executed) | Full `1,691`-row reconciliation complete (`+21` `completed`: `122 → 143`) |
| Verification queue (`pending` / `running` / `failed`) | `0` / `0` / `0` | **`0`** / **`0`** / **`0`** | Accurately empty (zero remaining executable jobs) |
| Scan `142ffcff` completed checkpoints | `355 / 453` | **`394 / 479`** | **`+39`** pages recovered (`+33` GeM, `+6` ICMR) |
| Recovered GeM / non-GeM checkpoints | — | **`+33` GeM / `+6` ICMR** | `gem` `343/346` (`233` cand); `icmr` `6/6` (`300` obs) |
| Remaining incomplete checkpoints (`142ffcff`) | `98` (`10` GeM + `88` non-GeM) | **`85`** (`3` GeM + `82` non-GeM) | `53` external outage + `29` GePNIC CAPTCHA + `3` GeM follow-up/drift |
| Coverage (`validated` / `partial` / `manual` / `shared` / `perm` / `temp`) | `9` / `19` / `19` / `24` / `15` / `1` | **`9`** / **`19`** / **`19`** / **`24`** / **`15`** / **`1`** | `0` unimplemented, `0` user_disabled (`87` total) |
| Protected original documents on disk | `629` (`430,603,270` B) | **`634`** (`431,314,332` B) | **`+5`** originals, `0` temp bytes, `0` warnings |
| Passing backend tests (`criticalcare_test`) | `776` | **`838 passed, 0 failed`** | **`+62`** new Phase 14 tests (`72.70s`), holdout `13/13` recall / `0/23` FP |
| Frontend TypeScript + `next build` + Playwright E2E | `12` (`1` skip) | **0 TS errors · clean build · `12 passed, 1 skipped`** | Live `3010`/`8775` |

---

## 1. Current Commercial Opportunities (`20` Unique Live Verified Active Tenders — All Revalidated `7 Dec 2026`)

Every single one of the **`20` Verified Active** tenders was live-revalidated `complete` on `7 December 2026` across all six mandatory regions (`GEM/2026/B/8129042` counted once in the unique `20` total while appearing under both Punjab and Jammu & Kashmir):
- **Chandigarh (`6`):** `GEM/2026/B/8258438` (GMCH-32, 20 monitors, closes **today `12:00 IST`**), `8280209` (GMCH-32, 8 neonatal ventilators, closes **today `17:00 IST`**), `8285478`, `8287946`, `8270154`, `8267858`.
- **Jammu and Kashmir (`6`):** `GEM/2026/B/8249367` (**NEWLY RECOVERED**, AIIMS Jammu, 21 ICU monitors, closes `11 Dec`), `8303377`, `8289539` (**NEWLY RECOVERED**, AIIMS Jammu, 35 volumetric infusion pumps, closes `14 Dec`), `8129042` (multi-state Punjab + J&K), `8275287` (**NEWLY RECOVERED**, AIIMS Jammu, 10 ICU ventilators, closes `17 Dec`), `8351998` (SKIMS JVC, 112 monitors, closes `4 Jan 2027`).
- **Haryana (`4`):** `GEM/2026/B/8033864` (PGIMS Rohtak live extension `9 Dec 09:00`), `8305046` (**NEWLY RECOVERED**, Indian Army Hisar, 1 ICU ventilator, closes `17 Dec`), `8051265` (4-day staleness cleared, closes `17 Dec`), `8319460` (`26 Dec`).
- **Punjab (`3`):** `GEM/2026/B/8216457` (BBMB Nangal, `10 Dec`), `8129042` (multi-state AFMS, `16 Dec`), `8351141` (12 AEDs, `19 Dec`).
- **Himachal Pradesh (`1`):** `GEM/2026/B/8315522` (HLL Lifecare, exact `9` confirmed lines / `164` devices / `6` CMS excluded, `9 Dec`).
- **Uttarakhand (`1`):** `GEM/2026/B/8346503` (Monitors, `18 Dec`).

---

## 2. Scan Checkpoint Recovery (`142ffcff-394f-434c-8fe2-e51e68fa8fd4`)

Full checkpoint-by-checkpoint accounting in [`docs/phase14-portal-checkpoint-recovery.md`](phase14-portal-checkpoint-recovery.md):
- **GeM (`+33` pages recovered without repeating any of the `310` completed pages):** Executed bounded `retry_source` on `gem`. Recovered all `9` original retryable failures (`8` `NETWORK_ERROR` + `1` `TIMEOUT`) plus `24` newly discovered follow-up pagination pages (`310 → 343` completed pages, `211 → 233` candidates, `+5` net new canonical tenders). Remaining `3` GeM pages: `1` retryable follow-up `HTTP_ERROR` (`deep:regional-buyer-afms:w0:2026-12-06:2027-01-04:8`, page `8077`), `2` non-retryable `RESULT_SET_CHANGED` pagination drift pages (`icu-equipment:6`, `chandigarh:w0:12`).
- **ICMR (`+6` pages recovered live):** Live probe on `7 Dec 2026` returned `HTTP 200 OK`; executed `resume_source` and completed **`6/6` ICMR pages** (`300` observations, `+42` new PG rows, `0` errors). Scan `142ffcff` final adapter breakdown: **`18/28` `completed`**, `3` `partial` (`gem`, `punjab-eproc`, `uttarakhand-etenders`), `7` `failed`.
- **Remaining `82` non-GeM incomplete checkpoints:** `53` confirmed external portal outages across 7 portals + `29` GePNIC 2X CAPTCHA-gated search pages (`punjab-eproc` 8, `uttarakhand-etenders` 21).

---

## 3. Verification Cohort Reconciliation

Full tender-by-tender tables in [`docs/phase14-verification-cohorts.md`](phase14-verification-cohorts.md):
- **`likely_active` (`11 → 9`):** `3` promoted to `verified_active` (`8249367`, `8275287`, `8305046`). All `9` remaining records verified legitimately non-promotable (zero missed target-region critical-care opportunities).
- **`awaiting_verification` (`17 → 18`):** `1` active-window non-qualifying HLL tender (`HLL/CMO/HCD/NE-MGPS/HP/26-27`, Nephrology + MGPS), `0` upcoming, `17` historical past-deadline (including `5` legacy 2024/Jan-2025 AIIMS Jammu PDFs newly extracted under `official-layout-17`).
- **`human_review` (`19 → 17`), `buyer_clarification` (`1`), `external_blocked` (`1`):** `8289539` promoted to `verified_active`; AIIMS Jammu `9180770` vs CRRT `GEM/2026/B/7406673` mislink preserved intact; `2026_GMCC_148679_1` remains `external_blocked` (`hptenders.gov.in` live-confirmed `302 → Announcement.html`).

---

## 4. Partial Verification Job Reconciliation (`1,691` Baseline Jobs)

Reconciled to the exact single row (`51 + 1,318 + 299 + 19 + 4 = 1,691` across `338` distinct tenders):
- **`51`** superseded by newer `complete` jobs (`16` tenders).
- **`1,318`** duplicate historical attempts (`899` `reprocess_saved` + `419` earlier attempts).
- **`299`** terminal / evidence-limited latest jobs (`272` expired/outside-target/cancelled + `27` evidence/parser-limited).
- **`19`** human-review / buyer-clarification / external-blocked holds.
- **`4`** genuinely recoverable jobs (`#1717` `8051265`, `#1730` `8289539`, `#1707` `8244284`, `#1597` HLL HP) — **all `4` executed via live API** (`completed` jobs `122 → 143`). The empty queue (`pending=0, running=0, failed=0`) now accurately reflects zero remaining executable verification work.

---

## 5. Regional Source Recovery

All 6 regions have accountable operational outcomes and live `verified_active` coverage: **Chandigarh (`6`), Jammu & Kashmir (`6`), Haryana (`4`), Punjab (`3`), Himachal Pradesh (`1`), Uttarakhand (`1`)**. Geography alias coverage expanded for `Hissar` (Hisar, Haryana), `Firozpur`/`Ferozpur` (Punjab), and `Agroha`/`125047` (Hisar, Haryana), plus en-dash state normalization.

---

## 6. Human Assistance Requirements (`punjab-eproc` & `uttarakhand-etenders`)

Fixed the reproducible GePNIC 2X root cause in `adapters/nic_portal.py`: secondary GePNIC 2X pages (`closing-today`, `closing-week`, `organisation:*`) now emit `CAPTCHA_REQUIRED` (triggering `scan_assistance` tasks) instead of host-poisoning `AUTH_REQUIRED`, and cleared stale `scan_hosts.block_code='AUTH_REQUIRED'` for `eproc.punjab.gov.in` and `uktenders.gov.in`. Live CAPTCHA solve was **not** simulated or bypassed (`no_live_captcha_observed`); operator steps for interactive completion are documented in `docs/phase14-portal-checkpoint-recovery.md`.

---

## 7. Remaining Legitimate External Restrictions

Live-probed on `7 Dec 2026`:
- **8 Externally Unavailable Portals:** `cppp` (`TimeoutError`), `cppp-epublish` (`302 → Announcement.html`), `chandigarh-etenders` (`302 → Announcement.html`), `haryana-etenders` (`302 → Announcement.html`), `hp-etenders` (`302 → Announcement.html`), `jk-etenders` (`ConnectionResetError`), `gmsh-sector16` (`HTTP 500`), `igmc-shimla` (`TimeoutError`).
- **2 CAPTCHA-Gated Search Portals:** `punjab-eproc`, `uttarakhand-etenders` (public homepage automated; search/org endpoints require interactive CAPTCHA).
- **15 Permission-Required & 19 Manual-Only Sources:** Preserved with documented evidence and Manual Import support.

---

## 8. Existing Functionality Preservation

- **Independent Final Audit (`docs/phase14-final-audit.md`):** Completed by `phase14-final-auditor` (`Gemini 4 Neon XHigh`). Verified **PASS** across Scan `142ffcff` recovery, all 5 surgical fixes + `official-layout-17`, all `20/20` live `verified_active` + exact `1,691` partial-job reconciliation, `0` deletions, `634/634` DB==disk SHA-256 match, verified backup `be168063`, `838` tests, and policy compliance. Noted one residual operational nuance (`CAPTCHA_REQUIRED` in `scans_worker.ACCESS_BLOCKS` scopes host-wide until cleared/endpoint-scoped in future scans).
