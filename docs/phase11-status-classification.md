# Phase 11 Status Classification Model & Verification Disposition Reconciliation

**Assessment timestamp:** 2 December 2026, 18:43 IST (`Asia/Kolkata`)  
**Canonical workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Workstream:** B (`p11-ws-b-status-model`, Gemini 4 Neon XHigh)  
**Database revision:** `0037_hll_listing_verification` (`PostgreSQL 18.6`)  
**Preserved invariants:** Zero weakened `verified_active` / `upcoming_tenders` / legal verification gates; SQL views `active_tenders`, `upcoming_tenders`, `verified_equipment_destinations`, and `pending_tender_legal_review` untouched; backward-compatible `confirmed_relevant`, `counts`, `status`, `equipment_verification`, `geography_verification`, and `deadline_verification` keys preserved 100%; `aiims-jammu` remains `user_disabled` (`88` observations preserved).

---

## 1. Root Cause of the `awaiting_verification` Catch-All Defect

Prior to Phase 11, [`backend/critical_app/overview.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/overview.py) classified non-excluded tenders using a shallow 5-branch `if/elif/else` (`cancelled`, `expired`, `upcoming`, `verified_active`, and a single catch-all `else: buckets.append("awaiting_verification")`), and additionally appended `"awaiting_verification"` to every `published_upcoming` and `likely_active` record.

As a result, **216 of 281** discovered tenders (`76.9%`) were collapsed into `awaiting_verification`, burying genuinely unfinished work (such as `GEM/2026/B/8033864`, PGIMS Rohtak Haryana 10 monitors) underneath:
- **170** already-resolved `outside_target` tenders (confirmed outside Punjab, Chandigarh, HP, Haryana, Uttarakhand, and J&K);
- **7** GeM Reverse Auctions (`GEM/2026/R/*`, excluded from open competitive bids);
- **8** user-disabled `aiims-jammu` PDF records (blocked by user connector policy);
- **4** completely audited non-qualifying BOQ tenders (`non_qualifying_boq = true`);
- **1** `published_upcoming` tender (`2026_GMCC_148679_1`, opens 4 Dec 17:30 IST);
- **1** `buyer_clarification` tender (`GEM/2026/B/8005002`, superseding ATC terms C3);
- **12** `human_review` tenders (material amendment holds / official evidence conflicts); and
- **1** `likely_active` tender (`GEM/2026/B/8313379`, later resolved to `outside_target` during Phase 11).

Only **12 of the 216** records (`5.6%`) were genuinely unfinished `awaiting_verification` work.

---

## 2. Mutually Exclusive `primary_disposition` Precedence

Every canonical tender in `/overview` now carries an explicit, deterministic **`primary_disposition`**:
- Excluded tenders (`review_state == "excluded"`) receive `primary_disposition = "excluded"` and `buckets = ["excluded"]`. They are excluded from `discovered` and `disposition_counts`.
- Every non-excluded canonical tender (`discovered`) receives **EXACTLY ONE** of the **13** values in `PRIMARY_DISPOSITIONS`, evaluated in strict top-to-bottom precedence order:

| Priority | `primary_disposition` | Exact Trigger Condition (Evaluated Only After Higher Priorities Fail) |
| ---: | --- | --- |
| 1 | `cancelled` | `procurement_status IN ('cancelled', 'withdrawn')` (official terminal cancellation/withdrawal). |
| 2 | `expired` | `procurement_status == 'closed'`, OR (`not upcoming` AND `procurement_status == 'open'` AND `not listing_change_pending` AND (`deadline == 'exact' and deadline <= now` OR `deadline == 'date_only' and deadline_date < today_IST`)). Never auto-expires `procurement_status == 'unknown'` records whose recorded date passed, because an unverified extension may exist. |
| 3 | `verified_active` | Present in SQL view `active_tenders` (`is_active == True`). Strict gate completely unchanged. |
| 4 | `verified_upcoming` | Future published submission window (`submission_opens_at > now`) AND present in SQL view `upcoming_tenders` (`is_verified_upcoming == True`). Strict gate completely unchanged. |
| 5 | `published_upcoming` | Future published submission window (`submission_opens_at > now`) AND not in `upcoming_tenders`. |
| 6 | `reverse_auction` | GeM Reverse Auction (`GEM/*/R/*` reference OR `https://bidplus.gem.gov.in/(showradocumentPdf\|showdirectradocumentPdf)/*` URL). |
| 7 | `outside_target` | Zero rows in `current_tender_regions` AND at least one resolved row in `current_delivery_evidence` with `outside = true AND NOT unresolved`. Precedes equipment/amendment holds so resolved non-target tenders never pollute target-region review or verification queues. |
| 8 | `non_qualifying` | Fail-closed `non_qualifying_boq == True`: zero confirmed items, at least one clean official primary document with 0 items/complete coverage/no error or OCR notes, at least one downloaded & extracted non-relevant `boq_line_items` attachment, zero pending/failed/unextracted/relevant/capped/error attachments, and zero unresolved amendments or listing changes. |
| 9 | `buyer_clarification` | Explicit `verification_evidence.field == 'buyer_clarification'`, OR `latest_job_code == 'BUYER_CLARIFICATION'`, OR (`has_superseding_buyer_terms` AND `unresolved_amendment` AND deadline is not known-past). |
| 10 | `human_review` | Conflicting official deadline/status (`deadline == 'conflicting'`, i.e., `auto_verification_conflict` or `gte_deadline_conflicts`), OR `unresolved_amendment` with (`procurement_status != 'open'` OR `has_published_material_amendment` OR `latest_job_code in HUMAN_REVIEW_CODES`), OR (`not has_active_job` AND `latest_job_code in HUMAN_REVIEW_CODES`). |
| 11 | `external_blocked` | `source_key == 'aiims-jammu'` (`user_disabled` connector policy), OR (`not has_active_job` AND (`host_blocked` in `scan_hosts` OR `latest_job_state == 'blocked'` OR `latest_job_code in EXTERNAL_BLOCK_CODES` OR (`source_status in {'manual_only','permission_required','temporarily_unavailable','user_disabled'}` AND `not has_automatic_source`))). Transient errors (`TIMEOUT`, `HTTP_ERROR`, `NETWORK_ERROR`, `RATE_LIMITED`) are intentionally **not** in `EXTERNAL_BLOCK_CODES` so automatic retries continue. |
| 12 | `likely_active` | Not RA/outside/non-qualifying/clarification/human-review/external-blocked/conflicting, AND (`ongoing_listing` within 3 days on GeM `all-bids` OR (`procurement_status == 'open'` AND `deadline_date >= today_IST`)). |
| 13 | `human_review` *(fallback)* | Any remaining `unresolved_amendment` not already caught by priorities 1–12. |
| 14 | `awaiting_verification` | All remaining genuinely unfinished verification candidates. |

**Error-code sets in `overview.py`:**
- `HUMAN_REVIEW_CODES`: `MATERIAL_AMENDMENT_REVIEW`, `AMENDMENT_REVIEW`, `FIELD_CONFLICT`, `IDENTITY_MISMATCH`, `IDENTITY_UNCONFIRMED`, `DUPLICATE_REFERENCE`, `TERMINAL_STATUS_UNRESOLVED`, `EXTRACTION_FAILED`.
- `EXTERNAL_BLOCK_CODES`: `CAPTCHA_REQUIRED`, `AUTH_REQUIRED`, `ACCESS_DENIED`, `ROBOTS_DISALLOWED`, `ROBOTS_UNVERIFIED`, `REDIRECT_DISALLOWED`, `INSTITUTION_EXCLUDED`, `EXCLUDED`, `UNSUPPORTED_ROUTE`.

---

## 3. Five Independent Verification Dimensions & `secondary_badges`

Every tender object in `/overview` exposes `dimensions: {equipment, geography, lifecycle, workflow, legal}` so orthogonal evidence states remain visible even when a higher-precedence `primary_disposition` governs the main register tab (for example, `2026_GMCC_148679_1` has `primary_disposition = "published_upcoming"` while simultaneously reporting `dimensions.workflow = "external_blocked"` due to `hptenders.gov.in` maintenance):

| Dimension | Allowed Enum Values | Exact Meaning |
| --- | --- | --- |
| `equipment` | `confirmed`, `non_qualifying`, `ambiguous`, `unverified`, `excluded` | `confirmed` = confirmed qualifying item line; `non_qualifying` = fail-closed `non_qualifying_boq`; `ambiguous` = official primary doc retrieved without qualifying line; `unverified` = no official primary doc yet. |
| `geography` | `target_verified`, `outside_target`, `unverified`, `excluded` | `target_verified` = verified destination in ≥1 of the 6 target regions; `outside_target` = resolved delivery outside all 6 target regions; `unverified` = delivery destination not yet verified. |
| `lifecycle` | `open`, `upcoming`, `reverse_auction`, `expired`, `cancelled`, `past_deadline_unverified`, `unknown`, `excluded` | Distinguishes `past_deadline_unverified` (`procurement_status == 'unknown'` with `deadline_date < today_IST`) from `expired` and `unknown`. |
| `workflow` | `verified`, `resolved_out_of_scope`, `in_progress`, `buyer_clarification`, `human_review`, `external_blocked`, `pending_verification`, `excluded` | `verified` = `verified_active`/`verified_upcoming`; `resolved_out_of_scope` = terminal/outside/non-qualifying/RA; `in_progress` = active `queued`/`running` job; holds (`buyer_clarification`/`human_review`/`external_blocked`); `pending_verification` = actionable verification workload. |
| `legal` | `cleared`, `buyer_clarification`, `conflict`, `amendment_review`, `listing_change_pending`, `stale`, `unverified`, `excluded` | Tracks legal/amendment/freshness status independently of geography and equipment. |

**`secondary_badges` (`list[str]`):** Deterministic non-primary tags attached to each non-excluded tender (`[]` for `excluded`): `deadline_unknown`, `recently_discovered`, `recently_extended`, `material_review`, `listing_change_pending`, `deadline_conflict`, `gte_listing`, `source_disabled`, `portal_blocked`, `past_deadline_unverified`, `verification_in_progress`, `closing_24h`, `closing_3`.

---

## 4. Dashboard Metric Definitions & Mathematical Invariants

### Top-Level `/overview` Fields
- **`buckets` (17 keys — `REGISTER_BUCKETS`):**
  - **Universe:** `discovered` (all non-excluded canonical tenders), `excluded` (`review_state == 'excluded'`).
  - **13 Mutually Exclusive Primary Dispositions:** `verified_active`, `verified_upcoming`, `published_upcoming`, `likely_active`, `cancelled`, `expired`, `reverse_auction`, `outside_target`, `non_qualifying`, `human_review`, `buyer_clarification`, `external_blocked`, `awaiting_verification`.
  - **2 Overlapping Cross-Cutting Attribute Buckets:**
    - `deadline_unknown`: non-excluded tenders with `deadline_verification == "unknown"` (overlaps across `reverse_auction`, `external_blocked`, `awaiting_verification`, etc.; excludes `published_upcoming` windows and `excluded` records).
    - `recently_discovered`: non-excluded tenders with `first_seen >= now() - interval '7 days'` (strictly equal to `coverage.newly_discovered`).
- **`disposition_counts` (13 keys — `PRIMARY_DISPOSITIONS`):** Exact partition of `discovered`.
- **`confirmed_equipment` & `confirmed_relevant`:** Both equal the count of non-excluded tenders with ≥1 confirmed qualifying critical-care equipment line **nationwide** (`confirmed_relevant` preserved for 100% backward compatibility).
- **`target_region_confirmed`:** Count of non-excluded tenders with **BOTH** `confirmed_equipment == True` **AND** verified delivery in at least one of the 6 target regions (`geography_verification == "verified"`). Strict subset of `confirmed_equipment`.
- **`counts` (`active`, `closing_24h`, `closing_3`, `closing_7`, `closing_14`, `review`):** Preserved unchanged from `active_tenders` and review state.

### Hard Invariants Guaranteed by `overview.py` and Tested in `test_status_classification.py`
1. `sum(disposition_counts.values()) == buckets["discovered"]`
2. `buckets["discovered"] + buckets["excluded"] == len(tenders)`
3. For every `k` in `PRIMARY_DISPOSITIONS`: `disposition_counts[k] == buckets[k] == sum(t.primary_disposition == k for t in tenders)`
4. For every `k` in `REGISTER_BUCKETS`: `buckets[k] == sum(k in t.buckets for t in tenders)`
5. `buckets["verified_active"] == counts.active == SELECT count(*) FROM active_tenders`
6. `buckets["verified_upcoming"] == SELECT count(*) FROM upcoming_tenders`
7. `buckets["recently_discovered"] == coverage.newly_discovered`
8. `confirmed_equipment == confirmed_relevant == sum(t.confirmed_equipment for t in tenders)`
9. `target_region_confirmed == sum(t.target_region_confirmed for t in tenders) <= confirmed_equipment`

---

## 5. Before / After Live Bucket Reconciliation (2 Dec 2026)

Reconciled directly against PostgreSQL `criticalcare` (`282` canonical rows = `281` `discovered` + `1` `excluded`):

| Metric / Bucket | Pre-Phase 11 Baseline (`18:24 IST`, old `overview.py`) | Phase 11 Reclassification Only (`18:35 IST`, pre-WS-C replay) | Phase 11 Live (`18:43 IST`, post-WS-C geo replay of `8313379` & `8289153`) | Notes |
| --- | ---: | ---: | ---: | --- |
| `discovered` | 281 | **281** | **281** | Unchanged canonical universe |
| `verified_active` | 15 | **15** | **15** | Exact parity with SQL `active_tenders` |
| `verified_upcoming` | 0 | **0** | **0** | Exact parity with SQL `upcoming_tenders` |
| `published_upcoming` | 1 *(also in awaiting)* | **1** | **1** | `2026_GMCC_148679_1` (GMC Chamba C-arm, opens 4 Dec) |
| `likely_active` | 1 *(also in awaiting)* | **1** | **0** | `GEM/2026/B/8313379` resolved by WS-C to Kanpur, UP (`outside_target`) |
| `cancelled` | 1 | **1** | **1** | `GEM/2026/B/7610104` (SKIMS Soura ventilators) |
| `expired` | 49 | **49** | **49** | Unchanged terminal closed/past-open tenders |
| `reverse_auction` | *(in awaiting)* | **7** | **7** | `R/775309`, `775808`, `778132`, `779183`, `779704`, `780599`, `780627` |
| `outside_target` | *(in awaiting)* | **170** | **172** | +2 (`8313379` UP, `8289153` Gujarat) from WS-C saved-original replay |
| `non_qualifying` | *(in awaiting)* | **4** | **4** | `8156522` *(expires 19:00 IST)*, `8270646`, `8298167`, `8310386` |
| `human_review` | *(in awaiting)* | **12** | **11** | `7060078`, `7410483`, `7610134`, `7863818`, `7925826`, `7926140`, `8015198`, `8064986`, `8096375`, `8205981`, `8244284` (`8289153` moved to `outside_target`) |
| `buyer_clarification` | *(in awaiting)* | **1** | **1** | `GEM/2026/B/8005002` (AIIMS Rishikesh/Kichha, C3 superseding buyer terms) |
| `external_blocked` | *(in awaiting)* | **8** | **8** | 8 `user_disabled` `aiims-jammu` PDF notices |
| `awaiting_verification` | **216** | **12** | **12** | **−204 (−94.4%) catch-all noise removed!** Only 12 genuinely unfinished records remain: `7461682`, `7606056`, `7674064`, `7872464`, `8033864` *(extended to 4 Dec per WS-A!)*, `8049724`, `8226900`, `HLL/CMO/HCD/NE-MGPS/HP/26-27`, and 4 JKMSCL records. |
| **Sum of 13 `disposition_counts`** | N/A *(overlapped)* | **281** | **281** | **100% exact partition of `discovered`** |
| `excluded` | 1 | **1** | **1** | `c8dc6aae` (excluded Rishikesh duplicate mirror) |
| `deadline_unknown` *(overlap)* | 16 | **16** | **16** | `8` `external_blocked` (`aiims-jammu`) + `7` `reverse_auction` + `1` `awaiting_verification` (`HLL MGPS`) |
| `recently_discovered` *(overlap)* | *(coverage only: 69)* | **69** | **69** | Exact parity with `coverage.newly_discovered` |
| `confirmed_relevant` / `confirmed_equipment` | 221 / *(new)* | **221 / 221** | **221 / 221** | Nationwide confirmed critical-care equipment across all 281 discovered records |
| `target_region_confirmed` | *(new)* | **38** | **38** | Confirmed equipment **and** verified delivery in the 6 target regions (`38` of `221`) |

### Exact 216-Cohort Accounting (18:24 IST Snapshot → Reclassification)
`170` `outside_target` + `12` `human_review` + `12` `awaiting_verification` + `8` `external_blocked` + `7` `reverse_auction` + `4` `non_qualifying` + `1` `published_upcoming` + `1` `likely_active` + `1` `buyer_clarification` = **`216 / 216` (100.0% reconciled)**.

---

## 6. Changed Files & Verification Evidence

### Changed / Created Files
- [`backend/critical_app/overview.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/critical_app/overview.py) — Implemented mutually exclusive 13-value `PRIMARY_DISPOSITIONS`, 17-key `REGISTER_BUCKETS`, `TenderDimensions` (5 independent dimensions), `secondary_badges`, `disposition_counts`, `confirmed_equipment` (alongside `confirmed_relevant`), and `target_region_confirmed`, eliminating the `awaiting_verification` catch-all defect without weakening any verification gate.
- [`backend/tests/test_status_classification.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/tests/test_status_classification.py) *(created)* — 8 comprehensive regression tests covering all 13 mutually exclusive dispositions + `excluded`, SQL/API parity, `outside_target` exclusion from `awaiting_verification`, fail-closed `non_qualifying`, `reverse_auction` / `cancelled` precedence, `deadline_unknown` and `recently_discovered` overlap accuracy, `human_review` / `buyer_clarification` / `external_blocked` separation (plus transient errors & active jobs), and unchanged `verified_active` strictness.
- [`backend/tests/test_likely_active.py`](file:///Users/harshkhurdi/Documents/critical-app/backend/tests/test_likely_active.py#L188-L192) *(updated line 189 with `@coordinator` approval in `#78`)* — Aligned Phase 10's stale `awaiting_verification` assertion on complete `non_qualifying_boq` with Phase 11's `non_qualifying` primary disposition contract.
- [`docs/phase11-status-classification.md`](file:///Users/harshkhurdi/Documents/critical-app/docs/phase11-status-classification.md) *(created)* — This specification and reconciliation report.

### Automated Verification
- **Command:** `cd backend && env -u LC_ALL -u LANG LC_ALL=C PGHOST=/Users/harshkhurdi/Documents/critical-app/.runtime/pg-socket PGPORT=55432 PGUSER=criticalcare TEST_DATABASE_URL=postgresql+psycopg:///criticalcare_test .venv/bin/python -m pytest -q tests/test_status_classification.py tests/test_likely_active.py tests/test_foundation.py tests/test_submission_windows.py tests/test_reviewed_purchase_packages.py tests/test_hll_hp_delivery.py tests/test_documents.py tests/test_phase4_coverage.py tests/test_auto_verify_pipeline.py tests/test_auto_verify.py tests/test_gem_public_legal.py`
- **Result:** **`148 passed, 0 failed`** (`20.65s`).
- **Live PostgreSQL Read-Only Parity Check (`read_overview` on `criticalcare`):** All 9 mathematical invariants verified live against all `282` canonical records (`281` `discovered` = `sum(disposition_counts)`, `1` `excluded`, `0` assertion failures).
