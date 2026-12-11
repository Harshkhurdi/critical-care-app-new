# CriticalCare Tender Intelligence — Phase 11 Completion Report

**Completed:** 2 December 2026 (~21:33 IST)  
**Canonical Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Live URLs:** `http://127.0.0.1:3010` (Web) · `http://127.0.0.1:8775` (FastAPI) · PG18 Unix socket `55432`  
**Migration Revision:** `0037_hll_listing_verification`  
**Document Parser Version:** `official-layout-15`  
**Quiescent Post-Phase-11 Backup:** `criticalcare-20261202T160238Z-aa93fa05.dump` (`5,437,514` bytes, SHA-256 `7615b8df043f026d46104f0f2dad346cc6b13c993439184b13c4c36bb23a9215`)

---

## 1. Before-vs-After Measured Results (2 Dec 18:22 IST → 21:33 IST)

### Procurement & Status Metrics

| Metric | Before (18:22 IST) | After (21:33 IST) | Delta & Explanation |
| --- | ---: | ---: | --- |
| Discovered canonical tenders | 281 (+1 excluded) | **281** (+1 excluded) | Zero records deleted or concealed |
| Confirmed equipment | 221 | **221** | Relabeled from `Confirmed Relevant` → `Confirmed Equipment` (`221/281`, all regions) with separate `Target-Region Confirmed: 38` |
| Verified target-region delivery | 48 | **48** | Preserved (`38` confirmed equipment + target delivery) |
| Confirmed outside target region | 213 | **215** (**+2**) | WS-C `official-layout-15` replay resolved `GEM/2026/B/8313379` (Kanpur UP `208002`) & `GEM/2026/B/8289153` (Mehsana/Vadnagar Gujarat `384001`/`384355`) |
| Unknown geography (non-excluded) | 20 | **18** (**−2**) | Remaining 18 genuinely lack site evidence (`8` disabled `aiims-jammu`, `7` GeM RAs, `2` GTEs `8226900`/`7926140`, `1` `hp-etenders` Chamba); 0 forced |
| **Verified Active** | **15** | **16** (**+1**) | **`GEM/2026/B/8033864`** (PGIMS Rohtak **Haryana**, 10 Low-End Multipara Monitors, pure date extension closing **`2026-12-04 09:00 IST`**, `material_review=false`) recovered from 30 Nov `NETWORK_ERROR` via live job `#1638` |
| **Likely Active** | **1** | **0** (**−1**) | Sole `likely_active` (`GEM/2026/B/8313379`) resolved `outside_target` (Kanpur UP) |
| **Awaiting Verification** | **216** (76.9%) | **10** (3.6%, **−95.4%**) | Eliminated catch-all fallback in `overview.py` (`201` status-classification corrections + `4` newly recovered evidence + `1` auto-expiration); remaining `10` have **0 future qualifying bids** (`4` historical May–Jun JKMSCL, `5` historical Jun–Oct AIIMS mirrors, `1` non-qualifying HLL MGPS) |
| Outside Target Region (primary) | *(absorbed in Awaiting)* | **172** | Mutually exclusive primary disposition (215 total incl. expired) |
| Non-qualifying (primary) | *(absorbed in Awaiting)* | **3** | Proven non-qualifying BOQ scopes |
| Reverse Auction (primary) | *(absorbed in Awaiting)* | **7** | GeM Reverse Auctions separated cleanly from open bids |
| Human Review / Buyer Clarification / External Blocked | *(absorbed in Awaiting)* | **12 / 1 / 8** | `12` material/legal review holds, `1` buyer clarification (`8005002`), `8` disabled `aiims-jammu` |
| Published Upcoming / Verified Upcoming | 1 / 0 | **1 / 0** | `2026_GMCC_148679_1` (GMC Chamba C-arm, opens 4 Dec 17:30 IST; `hptenders.gov.in` under maintenance) |
| Expired | 49 | **50** (**+1**) | `GEM/2026/B/8156522` auto-expired at `19:00 IST` |
| Cancelled | 1 | **1** | `GEM/2026/B/7610104` (SKIMS Soura) |
| Deadline Unknown (overlapping filter) | 16 | **16** | 100% audited (`8` disabled `aiims-jammu`, `7` GeM RAs, `1` non-qualifying HLL MGPS); `0/16` recoverable without inventing dates |
| Recently Discovered (overlapping filter) | 69 | **69** | Matches `coverage.newly_discovered` 1:1 |

### Original 216-Record `Awaiting Verification` Cohort Reconciliation

100% of the frozen `18:24:03 IST` cohort (`docs/phase11-cohort-216.csv`, 216 rows × 18 columns) is accounted for:
- **Newly recovered official evidence (4):** `GEM/2026/B/8033864` (`verified_active`), `GEM/2026/B/8313379` (`outside_target`), `GEM/2026/B/8289153` (`outside_target`), `GEM/2026/B/8226900` (`human_review`).
- **Automatic clock expiration (1):** `GEM/2026/B/8156522` (`expired` at 19:00 IST).
- **Status-classification corrections (201):** `170` `outside_target`, `11` `human_review`, `8` `external_blocked`, `7` `reverse_auction`, `3` `non_qualifying`, `1` `buyer_clarification`, `1` `published_upcoming`.
- **Remaining genuine `awaiting_verification` (10):** `4` historical JKMSCL notices (`jktenders.gov.in` unreachable), `5` historical AIIMS mirrors (closed on GeM), `1` non-qualifying HLL MGPS tender (`HLL/CMO/HCD/NE-MGPS/HP/26-27`).

### Document Recall, Attachments & Source Coverage

- **Frozen 36-case Phase 10 holdout (`HOLDOUT_FREEZE_DIGEST` unchanged):** strict document recall **`11/13 (84.6%) → 13/13 (100.0%)`**, false positives **`0/23 (0.0%)`**, precision **`100.0%`**. Fixed the exact 2 misses (`GEM/2026/B/8321362` AED with LCD Display, `GEM/2026/B/8321369` Volumetric Infusion Pump with Fluid Warmer).
- **New Phase 11 independent validation set (`37` unseen cases):** **`14/14 (100.0%)`** positives across all 5 families, **`0/23 (0.0%)`** hard-negative false positives.
- **Attachments (`315` total):** `extracted: 314`, `ocr_required: 0` (`1 → 0`), `informational_dispositions: 275`, **`actionable_review: 2`** (`3 → 2`; `GEM/2026/B/8015198` blank p.4 properly moved to `blank_page_confirmed`, preserving bytes/SHA-256/11 checkpoints; only `8005002` material corrigendum & `7610134` restricted corrigendum remain actionable).
- **Source Coverage (2 Dec 18:25 IST):** `0/8` NIC portals recovered (`Announcement.html` / `TIMEOUT`); `251/279` scan `6079ca6c` pages completed (`28` blocked NIC checkpoints preserved untouched). Upgraded all 5 partial institutional adapters (`hll`, `icmr`, `gmc-patiala`, `nhm-punjab`, `skims`). Live 82-requirement distribution: `10` validated, `13` partial, `25` shared, `23` manual-only, `9` permission, `1` unavailable, `1` disabled (`aiims-jammu`, 88 obs preserved).

---

## 2. Current Verified Active Opportunities (16 Tenders — 2 Dec 2026, 21:33 IST)

| Tender ID | Equipment | Region | Qty | Deadline (IST) | Last Verified (IST) | Buyer | Official Link |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| `GEM/2026/B/8051265` | Syringe and infusion pumps | Haryana | 40 | **2026-12-03 15:00** | 2026-12-02 21:25 | HITES | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/9909754) |
| **`GEM/2026/B/8033864`** *(New)* | Multiparameter patient monitors | Haryana | 10 | **2026-12-04 09:00** | 2026-12-02 21:26 | PGIMS Rohtak | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/9889809) |
| `GEM/2026/B/8258438` | Multiparameter patient monitors | Chandigarh | 20 | **2026-12-04 12:00** | 2026-12-02 21:26 | GMCH Chandigarh | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/10147955) |
| `GEM/2026/B/8280209` | Ventilators | Chandigarh | 8 | 2026-12-07 17:00 | 2026-12-01 13:17 | GMCH Chandigarh | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/10173106) |
| `GEM/2026/B/8285478` | Multiparameter patient monitors | Chandigarh | 20 | 2026-12-08 17:00 | 2026-12-01 13:18 | GMCH Chandigarh | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/10179150) |
| `GEM/2026/B/8287946` | C-arm imaging systems | Chandigarh | 1 | 2026-12-09 15:00 | 2026-12-02 00:42 | GMCH Chandigarh | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/10182002) |
| `GEM/2026/B/8270154` | C-arm imaging systems | Chandigarh | See doc | 2026-12-09 16:00 | 2026-12-01 13:17 | PGIMER Chandigarh | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/10161292) |
| `GEM/2026/B/8315522` | Defibrillators (10), Monitors (99), Infusion (25) & Syringe Pumps (30) | Himachal Pradesh | 164 | 2026-12-09 17:00 | 2026-12-02 21:26 | HLL Lifecare Limited | [HLL Doc](https://www.lifecarehll.com/file/download/reference/637489250d6a28176d466c0aa567e65bhYWCeXk) |
| `GEM/2026/B/8216457` | Ventilators | Punjab | 1 | 2026-12-10 09:00 | 2026-12-02 10:20 | Bhakra Beas Management Board | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/10099466) |
| `GEM/2026/B/8267858` | Defibrillators | Chandigarh | See doc | 2026-12-11 11:00 | 2026-12-01 13:17 | PGIMER Chandigarh | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/10158674) |
| `GEM/2026/B/8249367` | Multiparameter patient monitors | Jammu and Kashmir | 21 | 2026-12-11 18:00 | 2026-12-01 13:17 | AIIMS Vijaypur (Jammu) | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/10137208) |
| `GEM/2026/B/8303377` | Multiparameter patient monitors | Jammu and Kashmir | 1 | 2026-12-12 15:00 | 2026-12-01 13:18 | CCRAS | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/10199818) |
| `GEM/2026/B/8289539` | Syringe and infusion pumps | Jammu and Kashmir | 35 | 2026-12-14 18:00 | 2026-12-01 13:16 | AIIMS Vijaypur (Jammu) | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/10183834) |
| `GEM/2026/B/8129042` | Ventilators | Punjab, Jammu and Kashmir | 46 | 2026-12-16 15:00 | 2026-12-01 13:17 | DG Armed Forces Medical Service | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/9998873) |
| `GEM/2026/B/8275287` | Ventilators | Jammu and Kashmir | 10 | 2026-12-17 18:00 | 2026-12-01 13:18 | AIIMS Vijaypur (Jammu) | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/10167158) |
| `GEM/2026/B/8319460` | Syringe and infusion pumps | Haryana | 10 | 2026-12-26 16:00 | 2026-12-02 00:42 | DMER Haryana | [Bid PDF](https://bidplus.gem.gov.in/showbidDocument/10218549) |

---

## 3. Phase 11 Supporting Reports

- [phase11-verification-backlog.md](phase11-verification-backlog.md) & [phase11-cohort-216.csv](phase11-cohort-216.csv) — Full 216-record cohort audit, 16 Deadline Unknown records, durable jobs `#1638–#1647`, urgent checks.
- [phase11-status-classification.md](phase11-status-classification.md) — 13 mutually exclusive `PRIMARY_DISPOSITIONS`, 5 independent dimensions, SQL/API parity.
- [phase11-automatic-verification.md](phase11-automatic-verification.md) — 4-tier priority queue, durable reconciliation, 6-category error classification, Verification Workspace UI.
- [phase11-document-recall.md](phase11-document-recall.md) — `84.6% → 100.0%` frozen holdout recall, 37-case unseen validation, `8015198` p.4 `blank_page_confirmed`, `8313379`/`8289153` geography.
- [phase11-source-coverage.md](phase11-source-coverage.md) — 2 Dec portal availability recheck, 5 partial institutional adapter upgrades, 23 manual-only review.
- [phase11-final-audit.md](phase11-final-audit.md) — Independent `Gemini 4 Neon (XHigh)` final audit.
