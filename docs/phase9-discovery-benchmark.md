# Phase 9 Discovery Engine Audit and Independent Benchmark

Evaluated on **2 December 2026 IST** via deterministic benchmark suite [`backend/tests/test_discovery_benchmark.py`](../backend/tests/test_discovery_benchmark.py) and regression suite [`backend/tests/test_sources_phase9.py`](../backend/tests/test_sources_phase9.py).

## 1. Discovery Engine Audit

Audited across `gem.py`, `gem_global.py`, `listings.py`, `institutional_candidates.py`, `hll.py`, `punjab_institutions.py`, `skims.py`, `nic_portal.py`, `nic_organisations.py`, `bilaspur.py`, `rishikesh.py`, `chamba.py`, `jkmscl.py`, `kcgmc.py`, and `shkm.py`:

| Capability Area | Verified Implementation Status | Phase 9 Fixes Applied |
| --- | --- | --- |
| **Quick / Deep / Comprehensive Pagination & Partitioning** | GeM Quick checks 5 core keywords (page 1); Deep checks 19 keywords (`DEEP_SEARCH_TERMS`) up to `CRITICALCARE_GEM_DEEP_PAGE_CAP` (default 8, max 20); Comprehensive executes 33 `REGIONAL_QUERIES` partitioned across adjacent IST closing windows (`CONSIGNEE_WINDOWS = (3, 4, 7, 7, 9)` = 30 days). HLL Quick=1 / Deep=1–6; ICMR Quick=1 / Deep=1–6; SKIMS Quick=1 / Deep=1–3 across 3 registers; NIC Comprehensive checks Rolling + Closing Today + 7-Day Window (`hp`, `haryana`, `uttarakhand`) + Public Organisation views (`hp`, `uttarakhand`). | Expanded HLL Deep pagination 4→6 pages; added `organisation:gmc-doon` to Uttarakhand NIC organisations; allowed partial final archive pages in SKIMS. |
| **Generic Equipment Packages & BOQ Discovery** | GeM covers `"medical equipment BOQ"`, `"hospital equipment"`, `"ICU equipment"`, `boq-defibrillator`, `boq-aed-hs1`, `boq-medical-equipment`, plus `MEDICAL_BUNDLE` regex. Institutional adapters use `is_medical_package()` and HLL `PACKAGE` regex to flag generic equipment packages as `potential_medical=True` without prematurely asserting a device family. | Expanded HLL `PACKAGE` to recognize `"operating theatre"`, `"life support"`, and clinical equipment packages alongside `"operation theatre"`. |
| **Strict 5-Family Classification & Exclusions** | Strict document-level classification (`document_extract.equipment_category()`) enforces exact purchase-item matching across `VENTILATORS`, `DEFIBRILLATORS`, `PATIENT_MONITORS`, `C_ARM`, `INFUSION_PUMPS` and excludes parts, consumables, simulators, vet/fetal/computer monitors, ICDs, and standalone central monitoring stations. | Fixed **3 listing-stage gaps** in `listings.py`: (1) added `"volumetric"` to `INFUSION_PUMPS` so `"Volumetric Pump"` listings are discovered; (2) added `NON_DEVICE_PHRASES` phrase-stripping in `matches_for()` to exclude standalone central monitoring stations, accessories/pads/circuits/tubing, simulators, industrial ventilators, and vet/fetal/computer monitors while keeping valid bundled titles (`"AED with pads"`, `"Patient Monitor with Central Monitoring Station"`); (3) added `infusion_pump_subtype()` separating `syringe`, `volumetric`, `combined`, and `generic` pumps (refined after benchmark caught `"Infusion Pump ... Syringe Pump"` bundles). |
| **Cross-Source Deduplication** | GeM issuer-ID canonicalization (`gem:issuer-id:<ID>`) merges duplicate observations across `gem`, `gem-global`, `aiims-bilaspur`, `hll`, `icmr`, and `skims`. | **Fixed root cause of duplicate `GEM/2026/B/8005002` rows**: `listings.py` previously omitted `aiims-rishikesh` from GeM cross-source lookup. `aiims-rishikesh` now links to an already-canonical GeM/verified row while still keeping two conflicting unverified Rishikesh mirror rows separate (preserving `test_rishikesh.py` invariants). |

## 2. Independent Curated Benchmark Design

The benchmark in [`backend/tests/test_discovery_benchmark.py`](../backend/tests/test_discovery_benchmark.py) evaluates **3 independent corpora**:

1. **Positive Reference Set (`N = 24` real official tenders)** spanning **all 6 target regions** (`jammu-and-kashmir`: 6, `himachal-pradesh`: 4, `chandigarh`: 6, `uttarakhand`: 4, `haryana`: 2, `punjab`: 2 including multi-region `GEM/2026/B/8129042`) and **all 5 equipment families** (`VENTILATORS`, `DEFIBRILLATORS`, `PATIENT_MONITORS`, `C_ARM`, `INFUSION_PUMPS`), sourced across 5 distinct official adapters (`gem`, `hll`, `hp-etenders`, `aiims-bilaspur`, `aiims-rishikesh`). Includes:
   - **`GEM/2026/B/8275287`** — AIIMS Jammu/Vijaypur (`181134`), `ICU Ventilators (V2) (Q2)`, deadline `2026-12-17 18:00 IST` (`jammu-and-kashmir`, `VENTILATORS`).
   - **`GEM/2026/B/8315522`** — HLL Lifecare HP 4-MCH package (`KNH Shimla`, `CH Sunder Nagar`, `RH Una`, `CH Nurpur`), deadline `2026-12-09 17:00 IST`: exact **164 qualifying devices** (**10 defibrillators + 25 volumetric/infusion pumps + 30 syringe pumps + 99 bedside patient monitors**), explicitly **excluding 6 standalone central monitoring systems** and rejecting HLL's `695012` Thiruvananthapuram HQ address as `outside`.
   - **`2026_GMCC_148679_1`** — GMC Chamba (`hp-etenders` DMER), `C_ARM`, closing `2026-12-17 12:00 IST`.
   - **`GEM/2026/B/8005002`** — AIIMS Rishikesh/Kichha (`263148`), `Syringe Infusion Pump (Q2)` (`syringe` subtype), closing `2026-12-07 11:00 IST`.
   - **`GEM/2026/B/8319460`** — PGIMS Rohtak (`124001`), `Volumetric Infusion Pump (Q2)` (`volumetric` subtype), closing `2026-12-26 16:00 IST`.
   - **`GEM/2026/B/7610104`** — SKIMS Soura (`190011`), `ICU Ventilators (V2) (Q2)` (cancelled on SKIMS Imports).
2. **Negative / False-Positive Trap Set (`M = 16` non-qualifying items)**: standalone `Central Monitoring Station`, `Central Patient Monitoring System`, `AED Pads`, `Philips Heart Start HS1 AED Replacement Pads`, `Defibrillator Battery`, `Ventilator Circuit`, `Ventilator Tubing and Breathing Filters`, `Ventilator Calibrator and Analyzer`, `Patient Monitor Simulator Machine`, `Multipara Monitor Display 12.1 with Connector`, `C-Arm Compatible OT Table`, `Syringe Pump Extension Tubing`, `Industrial Roof Ventilator`, `Vet Multipara Monitor`, `Cardiac Implantable Defibrillator`, and `Disposable Syringe 5ml`.
3. **Cross-Source Deduplication Set (`D = 5` multi-source pairs)** persisted into an isolated PostgreSQL test schema: `GEM/2026/B/8315522` (`hll`+`gem`), `GEM/2026/B/8005002` (`gem`+`aiims-rishikesh`), `GEM/2026/B/7060078` (`aiims-bilaspur`+`gem`), `GEM/2026/B/8275287` (`gem`+`gem-global`), and `GEM/2026/B/7610104` (`gem`+`skims` supplemental cancellation).

## 3. Measured Benchmark Metrics

| Metric | Numerator / Denominator | Score | Scope & Verification |
| --- | :---: | ---: | --- |
| **Discovery Recall** | **24 / 24** | **100.0%** | Direct 5-family match or `potential_medical` generic package flag across 5 adapters. |
| **5-Family Classification Precision & Recall** | **24 / 24** | **100.0%** | Strict `equipment_category()` on official purchase-item descriptions + syringe vs volumetric subtype check (`syringe`, `volumetric`, `combined`). |
| **HLL `GEM/2026/B/8315522` Device Reconciliation** | **164 / 164** (6 excluded) | **100.0%** | 10 defibrillators + 25 infusion + 30 syringe + 99 bedside monitors across 4 HP sites; 6 central stations excluded (`equipment_category` = `None`, `matches_for` = `[]`). |
| **False-Positive Rate (Listing Stage `matches_for`)** | **0 / 16** | **0.0%** | Zero false positives across all 16 exclusion traps including standalone central monitoring stations. |
| **False-Positive Rate (Document Stage `equipment_category`)** | **0 / 16** | **0.0%** | Zero false positives across all 16 exclusion traps. |
| **Deadline Date Parsing Accuracy** | **24 / 24** | **100.0%** | Exact ISO date match across GeM ISO-8601, HLL `DD-MM-YYYY HH:MM AM/PM` (IST), NIC `DD-Mon-YYYY HH:MM AM/PM`, Bilaspur/Rishikesh `DD-MM-YYYY`. |
| **Consignee Delivery Geography Accuracy** | **24 / 24** (+ 1 HQ rejected) | **100.0%** | Strict consignee-only classification across all 6 target regions; HLL Thiruvananthapuram `695012` rejected as `outside`. |
| **Cross-Source Deduplication Accuracy** | **5 / 5** | **100.0%** | 5 canonical tenders created in PostgreSQL across 10 cross-source observations (including `aiims-rishikesh`→`gem` and `skims` cancellation non-duplication). |

## 4. Benchmark-Driven Fixes & Remaining Limitations

- **Caught & Fixed During Benchmark Execution**: Initial benchmark run caught `listings.infusion_pump_subtype("Infusion Pump ... Syringe Pump")` returning `"syringe"` instead of `"combined"` on HLL `GEM/2026/B/8315522`; fixed by checking non-syringe infusion pump patterns after stripping syringe-pump mentions.
- **Honest Scope Limits**:
  - Benchmark tests deterministic adapter parsing, classification, geography, deadline parsing, and DB deduplication against real curated official tenders; live end-to-end discovery on the 8 NIC eProcurement portals (`cppp`, `hp-etenders`, `uktenders`, etc.) remains externally blocked by NIC's ongoing `Announcement.html` maintenance / timeout as of 2 December 2026 IST.
  - At listing stage on `gem.py` (`LISTING_ALIASES`) and `jkmscl.py` (`CENTRAL_MONITOR`), a listing titled `"Central Monitoring System"` still triggers candidate document retrieval (`classification='review'`) so bundled bedside monitors inside the PDF are not missed, while `matches_for()` and strict confirmation (`document_extract.equipment_category()` / `hll_hp_delivery.py`) strictly exclude standalone central monitoring stations from bedside monitors.
