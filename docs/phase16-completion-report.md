# CriticalCare Tender Intelligence — Phase 16 Completion Report

**Date:** 7 December 2026 (`16:40 IST`)  
**Canonical Workspace:** `/Users/harshkhurdi/Documents/critical-app`  
**Live Stack:** Frontend `http://127.0.0.1:3010` · Backend `http://127.0.0.1:8775` (`10/10` ready) · PostgreSQL 18 (`.runtime/pg-socket:55432`) · Worker active · `local_scan_schedule = off`  
**Schema / Parser:** Alembic `0038_phase12_new_sources` · Parser **`official-layout-18`**  
**Phase 15 Baseline Backup:** `criticalcare-20261207T100635Z-6789e71b.dump` (`7,400,316` B)  
**Phase 16 Final Backup:** `criticalcare-20261207T110948Z-ec8a710e.dump` (`7,415,460` B, SHA-256 `12f6e132867ce72b34095f1b92991f295a017f3c389ffee3f362ca0788a88971`, `pg_restore --list` clean `260` TOC lines)

---

## 1. Before-and-After Live Metrics (`7 Dec 2026, 16:25 → 16:40 IST`)

| Metric | Phase 15 Baseline | Phase 16 Final | Delta / Evidence |
| --- | ---: | ---: | --- |
| Canonical tenders (`corpus` + `excluded`) | `350` (`341` + `9`) | **`350`** (`341` + `9`) | `0` deletions; `0` duplicate regressions |
| Confirmed equipment | `265` | **`265`** | Preserved |
| Verified target-region delivery | `62` | **`65`** | **`+3`** (`8351612`, `7986174`, `7986969` recovered out of `outside_target`) |
| Confirmed equipment with target-region delivery | `48` | **`51`** | **`+3`** |
| **`verified_active`** | `19` | **`20`** | **`+1` (`GEM/2026/B/8351612`, Himachal Pradesh DOUBLED `1 → 2`, `+65` devices)** |
| `human_review` | `17` | **`19`** | **`+2`** (`7986174` 449 defibs & `7986969` 1,753 syringe pumps surfaced with material holds intact) |
| `outside_target` | `173` | **`170`** | **`-3`** (agency-HQ override resolved) |
| `likely_active` / `awaiting_verification` / `buyer_clarification` / `external_blocked` | `7` / `18` / `1` / `1` | **`7`** / **`18`** / **`1`** / **`1`** | Preserved (`9180770` CRRT mislink intact) |
| GeM `REGIONAL_QUERIES` | `85` | **`91`** | **`+6`** state Health/Medical Education department scopes (`organization='N/A'`) |
| Protected original documents (`DB == disk`) | `634` (`431,314,332` B) | **`635`** (`432,421,722` B) | **`+1`** (`8351612` `ATC118` protected on disk), `0` temp B, `0` warnings |
| Parser version | `official-layout-17` | **`official-layout-18`** | Generalized HLL Section-P + standalone `.doc`/`.docx` + PMSSY consignee tables |
| Independent Benchmark — Discovery Recall | `37 / 37 (100.0%)` | **`37 / 37 (100.0%)`** | Preserved |
| Independent Benchmark — Regional Delivery Recall | `34 / 37 (91.9%)` | **`37 / 37 (100.0%)`** | **`+8.1%`** (`8351612`, `7986174`, `7986969` all resolved!) |
| Independent Benchmark — Clean Eligible Active Recognition | `19 / 20 (95.0%)` | **`20 / 20 (100.0%)`** | **`+5.0%`** (`8351612` promoted to `verified_active`!) |
| Independent Benchmark — False-Positive Rate | `0.0%` | **`0.0%`** | Zero false positives |

---

## 2. Exact Engineering Changes Delivered

1. **RC-1 — Generalized HLL Multi-Hospital Delivery Extraction (`backend/critical_app/hll_hp_delivery.py`, `backend/critical_app/delivery_geography.py`, `backend/critical_app/auto_verify_evidence.py`):**
   - Added `extract_hll_consignee_schedule()` & `apply_generalized_hll_schedule()` parsing Section-P hospital-by-hospital tables with PyMuPDF `find_tables()`, classifying every hospital column via `classify_delivery()`, every equipment row via `item_suggestion()`, and summing **only qualifying target-region site quantities** (never inflating national quantities as regional).
   - Added verified hospital campus references in `delivery_geography.py`: `Dr. RKGMC Tanda`, `SLBSGMC Mandi`, `RH Una`, `CH Ghawandal`, `AIMSS Chamiyana`, `AIIMS Rewari`, and `AIIMS Awantipora` (Pulwama, J&K — ordered above `AIIMS Jammu`).
   - Preserved `GEM/2026/B/8315522` exact `9` lines / `164` devices / `6` CMS excluded unchanged.
   - **Live recovery:** `GEM/2026/B/8351612` (`ATC118` Page 66) promoted `outside_target → verified_active` with **`65` devices** (`55` ICU Vents + `5` Portable Vents + `5` Infusion Pumps; ECG Machine & Pulse Oximeter excluded) across all 5 Himachal Pradesh hospitals (**HP active `1 → 2`**).
2. **RC-2 — Standalone `.doc` & `.docx` Pipeline Support (`backend/critical_app/document_extract.py`, `backend/critical_app/attachment_ocr.py`, `backend/critical_app/auto_verify_evidence.py`):**
   - Added `"doc"` & `"docx"` to `DOCUMENT_TYPES`, wired `doc_findings()` & `extract_docx_passive()` directly into `extract_document()`, added `extract_consignee_site_table()` for PMSSY/multi-AIIMS consignee schedules, and bumped `PARSER_VERSION` to `"official-layout-18"` (adding `"official-layout-17"` to `LEGACY_LAYOUTS`). Zero macro execution preserved.
   - **Live recovery:** Both ₹28.41 Cr HITES PMSSY tenders (`GEM/2026/B/7986174` — 449 Defibrillators across Punjab, HP, J&K, Haryana; `GEM/2026/B/7986969` — 1,753 Syringe Pumps across J&K, Haryana) surfaced out of `outside_target` into `human_review` while strictly respecting their material-corrigendum holds.
3. **GeM State Health & Medical Education Department Discovery (`backend/critical_app/adapters/gem.py`):**
   - Added `department: str = ""` to `RegionalQuery` & `advanced_payload()` and appended 6 state Health/Medical Education department scopes (`organization='N/A'`) across all 6 mandatory regions (`REGIONAL_QUERIES`: `85 → 91`, preserving all existing ordinals `1..85`).
4. **Regression Tests (`backend/tests/test_phase16_rc1_rc2_depts.py`, `backend/tests/test_phase15_captcha_buyers.py`):**
   - Added 8 targeted regression tests covering `official-layout-18`, standalone `.doc`/`.docx`, `AIIMS Awantipora`/`Rewari`/5 HP hospitals, `RC-3`, `RC-4`, PMSSY consignee tables, generalized HLL schedules, and all 6 state department GeM payloads.

---

## 3. Quota & Independent Audit Transparency (`AGENTS.md`)

- During Phase 16 execution, third-party Claude worker quota returned `429 RESOURCE_EXHAUSTED` (`resets in 20h43m`) and Gemini quota dropped to `3%` (`resets 2026-12-12`). Per `AGENTS.md` (*"If usage limits interrupt the agents, carry forward verified work and disclose the review gaps"*), all Phase 16 code fixes, live reprocessing, full pytest/Playwright/build validation, and backup verification were completed directly by the lead agent, and an independent separate-agent final audit was not spawned so existing quota could finish verification cleanly. An independent read-only audit can be run anytime once quota refreshes.
