# CriticalCare Tender Intelligence — Phase 15 Durable Progress Ledger

**Started:** 7 December 2026 (`11:51 IST`) · **Completed:** 7 December 2026 (`15:37 IST`)  
**Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Runtime:** `http://127.0.0.1:3010` (web) · `http://127.0.0.1:8775` (API) · PG18 `.runtime/pg-socket:55432` · `local_scan_schedule = off`  
**Parser / Alembic:** `official-layout-17` · `0038_phase12_new_sources`  
**Phase 14 Baseline Backup:** `criticalcare-20261207T055605Z-be168063.dump` (`7,381,628` B)  
**Phase 15 Final Backup:** `criticalcare-20261207T100635Z-6789e71b.dump` (`7,400,316` B, SHA-256 `97bcb5038321cc6d5c98d68b2091174ab06d4fff7e1e9495e49cff475969864c`)

---

## Completed Phase 15 Workstreams
1. **Endpoint-Scoped CAPTCHA Locking (`scans.py`, `scans_worker.py`):** Added `PUBLIC_HOMEPAGE_PAGE_KEY = 'latest-home'`, `HOST_WIDE_BLOCKS`, and `page_blocked_sql()` so `CAPTCHA_REQUIRED` on secondary search/org routes (`punjab-eproc`, `uttarakhand-etenders`) creates `scan_assistance` tasks and pauses sibling search routes without ever blocking public `latest-home` discovery.
2. **Five Dedicated GeM Buyer Scopes & Watchlist Expansion (`adapters/gem.py`, `buyer_watchlist.py`):**
   - Appended `buyer-pilbs-mohali`, `buyer-bbmb-nangal` (live-validated: retrieved `GEM/2026/B/8216457`, excluded `29/29` non-medical power/engineering bids), `buyer-mamc-agroha`, `buyer-gmc-srinagar-garhwal` (strictly disambiguated from Srinagar J&K), and `buyer-northern-railway-firozpur` (`Firozpur`/`Ferozepur`) preserving all existing checkpoint ordinals.
   - Expanded `buyer_watchlist.py` from **`61 → 92`** evidence-backed regional medical institutions/departments (`watchlist_matched: 85 → 89`), and fixed LRU regex cache sizing (`_alias_regex`: `512 → 4096`, `_raw_regex`: `256 → 2048`), cutting `/overview` latency from `77.1s` → `1.1s`.
3. **GeM Page `8077` Recovery (Scan `142ffcff`):** Completed `deep:regional-buyer-afms:w0:2026-12-06:2027-01-04:8` + `5` follow-up pages (`gem: 343 → 349` completed, total Scan `142ffcff`: **`400` completed pages**, `0` retryable GeM failures left; `2` non-retryable `RESULT_SET_CHANGED` drift pages preserved).
4. **Independent Official-Source Discovery Recall Benchmark (`docs/phase15-discovery-recall.md`) & Source Expansion (`docs/phase15-source-expansion.md`):**
   - Independently swept all `33` GeM clinical categories (`133` live bids, `81` PDFs), all `6` state GeM health/DME departments, and `19` live institutional portals (`N = 38` genuine qualifying tenders: `37` accessible + `1` NIC-blocked + `15` live non-qualifying controls).
   - **Discovery Recall:** **`37/37 (100.0%)`** · **Equipment Recall:** **`36/37 (97.3%)`** · **Regional Delivery Recall:** **`34/37 (91.9%)`** · **Primary Document Retrieval:** **`37/37 (100.0%)`** · **Verified Active Recognition:** **`19/20 (95.0%)`** clean eligible (`19/24 = 79.2%` incl. `4` material-corrigendum holds) · **False-Positive Rate:** **`0.0%`** (`0/19` active, `0/15` controls).
   - Patched two surgical root causes immediately (`regional_institutions.py:91` removed `awantipora` from `HITES_OUTSIDE_SITE`; `document_extract.py:85-96` added `advanced` + `continuous cardiac output monitoring` for `PATIENT_MONITORS`), and documented two deeper multi-file follow-ups (`RC-1` HLL HP `8351612` multi-tender schedule & `RC-2` standalone `.doc` extraction for HITES PMSSY `7986174`/`7986969`).
   - Re-probed all `8` unavailable portals (`0/8` recovered on `7 Dec 11:53 IST`) and audited `24` additional official routes (`0` duplicate standalone adapters justified).
5. **Urgent Commercial Review & Active Inventory (`docs/phase15-commercial-review.md`):**
   - Verified real-time noon expiry of `GEM/2026/B/8258438` (`12:00 IST`), live-verified `GEM/2026/B/8280209` (`closing_24h`, closes `17:00 IST` today), confirmed `19` live `verified_active` across all `6` regions (`8129042` counted once; `8315522` exact `9` lines / `164` devices; `9180770` CRRT mislink preserved), and delivered executive clause-level review blocks for `8064986`, `7925826`, `8005002`, and `2026_GMCC_148679_1`.
6. **Tests, Backup & Independent Final Audit:**
   - Backend pytest (`criticalcare_test`): **`851 passed, 0 failed`**.
   - TypeScript (`0` errors) + Playwright E2E + post-Phase-15 backup `6789e71b` verified.
   - Independent Final Audit (`phase15-final-auditor`, `Gemini 4 Neon XHigh`) → `docs/phase15-final-audit.md`.
