"""Release audit wave 1 regression tests for connectors, Playwright/CAPTCHA, document safety, and worker reliability."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import stat
import threading
from types import SimpleNamespace
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook
import psycopg
import pymupdf
import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from critical_app import auto_verify, auto_verify_sources as avs, captcha_sessions as cs, document_extract, scans, scans_worker
from critical_app.adapters import ADAPTERS, browser_fetch, esic_and_state, gem, js_portals, listings, nic_organisations, unlocked_institutions
from critical_app.adapters.nic_portal import PORTALS
from critical_app.adapters.types import FetchedPage, FetchError, PageSpec
from critical_app.database import database_engine
from critical_app.source_requirements import REQUIRED
from tests.test_auto_verify import GEM, pdf
from tests.test_foundation import migrate, test_schema  # noqa: F401


def _repo_backend_critical_app() -> Path:
    return Path(__file__).resolve().parents[1] / "critical_app"


# ---------------------------------------------------------------------------
# 1. Connector & Registry Consistency + Policy Invariants
# ---------------------------------------------------------------------------


def test_connector_and_registry_exact_counts_and_consistency():
    assert len(ADAPTERS) == 55
    assert len(avs.AUTOMATIC_SOURCES) == 47
    required_keys = [key for group in REQUIRED.values() for key, _ in group]
    assert len(required_keys) == 93
    assert len(set(required_keys)) == 93
    assert set(ADAPTERS) <= set(required_keys)

    assert sum(len(entries) for entries in nic_organisations.ORGANISATIONS.values()) == 77
    assert len(gem.REGIONAL_QUERIES) == 139
    assert len({q.key for q in gem.REGIONAL_QUERIES}) == 139
    assert len(gem.DEEP_SEARCH_TERMS) == 74

    # All 47 AUTOMATIC_SOURCES are registered adapters (including hscc with its narrowly
    # allowlisted plain-HTTP PDF route); the remaining 8 adapters are the 8 NIC portals.
    assert set(avs.AUTOMATIC_SOURCES) <= set(ADAPTERS)
    assert set(ADAPTERS) - set(avs.AUTOMATIC_SOURCES) == set(PORTALS)


def test_gem_dedup_sources_cover_all_non_nic_institutional_adapters_except_rishikesh():
    non_nic = {key for key in ADAPTERS if key not in PORTALS}
    expected_present = non_nic - {"aiims-rishikesh"}
    assert expected_present <= set(listings.GEM_DEDUP_SOURCES)
    assert {
        "iiser-mohali",
        "gmc-handwara",
        "gmc-rudrapur",
        "igmc-shimla",
        "gmc-chamba",
        "kcgmc-karnal",
    } <= set(listings.GEM_DEDUP_SOURCES)
    # aiims-rishikesh MUST remain excluded so its dedicated trailing-dot elif branch stays active.
    assert "aiims-rishikesh" not in listings.GEM_DEDUP_SOURCES


def test_security_invariants_across_all_owned_connector_and_worker_modules():
    root = _repo_backend_critical_app()
    owned_files = [
        *sorted((root / "adapters").rglob("*.py")),
        root / "scans.py",
        root / "scans_worker.py",
        root / "auto_verify.py",
        root / "auto_verify_sources.py",
        root / "captcha_sessions.py",
        root / "document_extract.py",
        root / "attachment_ocr.py",
        root / "source_requirements.py",
    ]
    assert len(owned_files) >= 20
    forbidden = (
        r"\bCERT_NONE\b",
        r"check_hostname\s*=\s*False",
        r"ignore_https_errors\s*=\s*True",
        r"verify\s*=\s*False",
        r"_create_unverified_context",
        r"yspgmc\.org",
        r"osakasushi",
    )
    for path in owned_files:
        text_content = path.read_text(encoding="utf-8")
        for pattern in forbidden:
            assert not re.search(pattern, text_content, re.I), f"Forbidden {pattern} found in {path}"
        if "ireps.gov.in" in text_content:
            pytest.fail(f"Unexpected ireps.gov.in reference in {path}")


def test_new_and_legacy_institutional_adapters_dedup_exact_gem_ids_in_db(test_schema):
    migrate()
    with database_engine().begin() as conn:
        conn.exec_driver_sql(
            """
            INSERT INTO sources(key, name, url, region, status) VALUES
              ('gem', 'GeM', 'https://bidplus.gem.gov.in/all-bids', NULL, 'partial'),
              ('iiser-mohali', 'IISER Mohali', 'https://web.iisermohali.ac.in/noticeportal/tender-invitation', 'punjab', 'partial'),
              ('gmc-handwara', 'GMC Handwara', 'https://www.gmchandwara.co.in/tender.php', 'jammu-and-kashmir', 'partial'),
              ('gmc-rudrapur', 'GMC Rudrapur', 'https://www.gmcrudrapur.com/tender.php', 'uttarakhand', 'partial'),
              ('igmc-shimla', 'IGMC Shimla', 'https://igmcshimla.edu.in/meta/meta_tender.jsp', 'himachal-pradesh', 'partial'),
              ('gmc-chamba', 'GMC Chamba', 'https://gmcchamba.edu.in/tenders/', 'himachal-pradesh', 'partial'),
              ('kcgmc-karnal', 'KCGMC Karnal', 'https://kcgmc.edu.in/Tender/Tender', 'haryana', 'partial')
            ON CONFLICT (key) DO UPDATE SET status = EXCLUDED.status;
            """
        )
        raw = conn.connection.driver_connection
        gem_page = ADAPTERS["gem"].plan()[0]

        # 1. GeM discovers GEM/2026/B/9100001 first; Wave 3 + legacy institutional adapters merge onto it.
        gem_res = ADAPTERS["gem"].persist(
            raw,
            FetchedPage(
                [{
                    "key": listings.stable_hash("gem-bid", "GEM/2026/B/9100001"),
                    "reference": "GEM/2026/B/9100001",
                    "url": "https://bidplus.gem.gov.in/showbidDocument/10900001",
                    "categories": ["VENTILATORS"],
                }],
                120,
                "fp-gem-9100001",
                gem_page,
            ),
        )
        for source_key, doc_url in (
            ("iiser-mohali", "https://web.iisermohali.ac.in/noticeportal/attachments/article/10/9100001.pdf"),
            ("gmc-handwara", "https://www.gmchandwara.co.in/pdf/9100001.pdf"),
            ("gmc-rudrapur", "https://www.gmcrudrapur.com/admin/tender/9100001.pdf"),
            ("igmc-shimla", "https://igmcshimla.edu.in/meta/download_tender.jsp?idk1=91&val1=9100001.pdf"),
            ("gmc-chamba", "https://gmcchamba.edu.in/wp-content/uploads/2026/12/9100001.pdf"),
            ("kcgmc-karnal", "https://kcgmc.edu.in/Tender/ShowPDF/9100001"),
        ):
            res = ADAPTERS[source_key].persist(
                raw,
                FetchedPage(
                    [{
                        "key": listings.stable_hash(source_key, "9100001"),
                        "reference": "GEM/2026/B/9100001",
                        "url": doc_url,
                        "categories": ["VENTILATORS"],
                    }],
                    100,
                    f"fp-{source_key}-9100001",
                    ADAPTERS[source_key].plan()[0],
                ),
            )
            assert res.tender_ids == gem_res.tender_ids

        assert conn.execute(text("SELECT count(*) FROM tenders WHERE official_id='GEM/2026/B/9100001'")).scalar_one() == 1

        # 2. Reverse discovery: iiser-mohali discovers GEM/2026/B/9100002 first, then GeM merges cleanly.
        iiser_res = ADAPTERS["iiser-mohali"].persist(
            raw,
            FetchedPage(
                [{
                    "key": listings.stable_hash("iiser-mohali", "9100002"),
                    "reference": "gem/2026/b/9100002",
                    "url": "https://web.iisermohali.ac.in/noticeportal/attachments/article/11/9100002.pdf",
                    "categories": ["DEFIBRILLATORS"],
                }],
                100,
                "fp-iiser-9100002",
                ADAPTERS["iiser-mohali"].plan()[0],
            ),
        )
        gem_res2 = ADAPTERS["gem"].persist(
            raw,
            FetchedPage(
                [{
                    "key": listings.stable_hash("gem-bid", "GEM/2026/B/9100002"),
                    "reference": "GEM/2026/B/9100002",
                    "url": "https://bidplus.gem.gov.in/showbidDocument/10900002",
                    "categories": ["DEFIBRILLATORS"],
                }],
                120,
                "fp-gem-9100002",
                gem_page,
            ),
        )
        assert iiser_res.tender_ids == gem_res2.tender_ids
        assert conn.execute(text("SELECT count(*) FROM tenders WHERE official_id='GEM/2026/B/9100002'")).scalar_one() == 1


# ---------------------------------------------------------------------------
# 2. Strict Disjoint Multi-Slice Partitioning
# ---------------------------------------------------------------------------


def test_all_multi_slice_partitions_are_strictly_disjoint():
    # 1. ESIC 5-way partition
    esic_cases = [
        ("ESIC Model Hospital, Baddi", "Supply of ICU Ventilator at Baddi & Chandigarh"),
        ("ESIC Regional Office, Chandigarh", "Procurement of Syringe Pump for Sector 30"),
        ("ESIC Sub-Regional Office, Ludhiana", "Multipara Monitor for Mandi Gobindgarh"),
        ("ESIC Medical College, Faridabad", "Biphasic Defibrillator for Haryana units"),
        ("ESIC Hospital, Rudrapur", "C-Arm system for Udham Singh Nagar"),
        ("ESIC Headquarters, New Delhi", "National procurement for Delhi Okhla"),
        ("ESIC Headquarters, New Delhi", "Equipment for ESIC Model Hospital Baddi"),
    ]
    esic_rows = "".join(
        f"<tr><td>{i}</td><td>{office}</td>"
        f"<td><a href='/attachments/tenderfile/t{i}.pdf'>{subj}</a></td>"
        f"<td>2026-12-01</td><td>2026-12-30</td><td>{18000 + i}/2026</td></tr>"
        for i, (office, subj) in enumerate(esic_cases, 1)
    )
    esic_html = (
        '<table class="_tbl-grid"><tr><th>S.No.</th><th>Name of Office</th><th>Subject</th>'
        f'<th>Publish Date</th><th>Last Date</th><th>Console Sl. No.</th></tr>{esic_rows}</table>'
    )
    esic_page = PageSpec("page-1", 1, esic_and_state.ESIC_URL)
    esic_by_slice = {
        s: {n["institution_reference"] for n in esic_and_state.parse_esic_listing(esic_html, esic_page, source=s)}
        for s in esic_and_state.ESIC_SOURCES
    }
    assert sum(len(v) for v in esic_by_slice.values()) == len(esic_cases)
    for i, a in enumerate(esic_and_state.ESIC_SOURCES):
        for b in esic_and_state.ESIC_SOURCES[i + 1 :]:
            assert esic_by_slice[a].isdisjoint(esic_by_slice[b])

    # 2. AIIMS Central vs NCI Jhajjar
    aiims_html = (
        '<table class="aiimstender"><tr><th>S. No.</th><th>Tender Category</th><th>Tender Title</th>'
        '<th>Date of Publishing</th><th>Date of Closing</th></tr>'
        '<tr><td>1</td><td>Equip</td><td><a href="?id=101">ICU Ventilator for Main AIIMS New Delhi</a></td><td>01-12-2026</td><td>28-12-2026</td></tr>'
        '<tr><td>2</td><td>Equip</td><td><a href="?id=102">Defibrillator for NCI-AIIMS Badsa Jhajjar</a></td><td>01-12-2026</td><td>28-12-2026</td></tr>'
        '<tr><td>3</td><td>Equip</td><td><a href="?id=103">Syringe Pump for National Cancer Institute Jhajjar</a></td><td>01-12-2026</td><td>29-12-2026</td></tr>'
        '</table>'
    )
    c_aiims = unlocked_institutions.parse_aiims_listing(aiims_html, ADAPTERS["aiims-central"].plan()[0], source="aiims-central", nci_only=False)
    n_aiims = unlocked_institutions.parse_aiims_listing(aiims_html, ADAPTERS["aiims-nci-jhajjar"].plan()[0], source="aiims-nci-jhajjar", nci_only=True)
    c_ids = {n["listing_notice_id"] for n in c_aiims}
    n_ids = {n["listing_notice_id"] for n in n_aiims}
    assert c_ids == {"101"}
    assert n_ids == {"102", "103"}
    assert c_ids.isdisjoint(n_ids)

    # 3. PGIMER Chandigarh vs PGIMER Satellites
    pgi_html = (
        '<table><tr><th>S.No.</th><th>Tender</th><th>Date of Submission</th><th>Category</th></tr>'
        '<tr><td>1.</td><td><a href="tenderViewNew.jsp?record=1&tenderId=501&cname=Equip">ICU Ventilator at PGIMER Chandigarh</a></td><td>28 Dec 2026</td><td>Equipment</td></tr>'
        '<tr><td>2.</td><td><a href="tenderViewNew.jsp?record=2&tenderId=502&cname=Equip">Defibrillator at PGIMER Satellite Centre Sangrur</a></td><td>28 Dec 2026</td><td>Equipment</td></tr>'
        '<tr><td>3.</td><td><a href="tenderViewNew.jsp?record=3&tenderId=503&cname=Equip">Patient Monitor for PGIMER Una H.P.</a></td><td>29 Dec 2026</td><td>Equipment</td></tr>'
        '<tr><td>4.</td><td><a href="tenderViewNew.jsp?record=4&tenderId=504&cname=Equip">Syringe Pump for Satellite Centre Firozpur</a></td><td>29 Dec 2026</td><td>Equipment</td></tr>'
        '</table>'
    )
    p_main = js_portals.parse_pgimer(pgi_html, ADAPTERS["pgimer-chandigarh"].plan()[0])
    p_sat = unlocked_institutions.parse_pgimer_satellites_listing(pgi_html, ADAPTERS["pgimer-satellites"].plan()[0])
    p_main_ids = {n["listing_notice_id"] for n in p_main}
    p_sat_ids = {n["listing_notice_id"] for n in p_sat}
    assert p_main_ids == {"501"}
    assert p_sat_ids == {"502", "503", "504"}
    assert p_main_ids.isdisjoint(p_sat_ids)

    # 4. TMC vs HBCH Punjab (including URL-only Punjab marker in table row + passive state guard)
    tmc_html = """
    <html><body><table>
      <tr><th>Ref</th><th>Title</th><th>File</th></tr>
      <tr><td>TMH/2026/01</td><td>ICU Ventilator for Tata Memorial Hospital Parel Mumbai</td><td><a href="/tenders/tmh_01.pdf">PDF</a></td></tr>
      <tr><td>TMC/HBCH/02</td><td>Procurement of ICU Ventilator for Hospital</td><td><a href="/tenders/hbch_sangrur_vent.pdf">PDF</a></td></tr>
      <tr><td>TMC/HBCHRC/NC/03</td><td>Biphasic Defibrillator for New Chandigarh Mullanpur</td><td><a href="/tenders/nc_03.pdf">PDF</a></td></tr>
    </table></body></html>
    """
    tmc_only_mumbai = """
    <html><body><table>
      <tr><th>Ref</th><th>Title</th><th>File</th></tr>
      <tr><td>TMH/2026/01</td><td>ICU Ventilator for Tata Memorial Hospital Parel Mumbai</td><td><a href="/tenders/tmh_01.pdf">PDF</a></td></tr>
    </table></body></html>
    """
    page_spec = PageSpec("tenders", 1, "https://tmc.gov.in/m_events/Events/Tenders")
    tmc_res = cs.parse_post_captcha_page(
        tmc_html, source_key="tmc", page_spec=page_spec, target_context=cs.build_assisted_target_context("tmc", "tenders", 1)
    )
    hbch_res = cs.parse_post_captcha_page(
        tmc_html, source_key="hbch-punjab", page_spec=page_spec, target_context=cs.build_assisted_target_context("hbch-punjab", "tenders", 1)
    )
    tmc_urls = {n["url"] for n in tmc_res.data}
    hbch_urls = {n["url"] for n in hbch_res.data}
    assert len(tmc_urls) == 1
    assert len(hbch_urls) == 2
    assert tmc_urls.isdisjoint(hbch_urls)
    # Passive polling for hbch-punjab must NOT prematurely trigger results_ready on central-only Mumbai rows
    assert cs.detect_captcha_page_state(tmc_only_mumbai, target_kind="institutional_waf_handoff", source_key="hbch-punjab") == "awaiting_captcha"
    assert cs.detect_captcha_page_state(tmc_only_mumbai, target_kind="institutional_waf_handoff", source_key="tmc") == "results_ready"


# ---------------------------------------------------------------------------
# 3. Playwright Resource Cleanup, CAPTCHA 503 Handling & Worker Shutdown Join
# ---------------------------------------------------------------------------


def test_browser_fetch_closes_context_and_browser_on_timeout_and_new_context_error(monkeypatch):
    import playwright.sync_api as pw_sync

    monkeypatch.setattr(browser_fetch, "check_robots", lambda *a, **kw: None)
    monkeypatch.setattr(browser_fetch, "chromium_availability", lambda **kw: (True, None))

    events: list[str] = []

    class BoomContext:
        def set_default_timeout(self, ms):
            pass

        def set_default_navigation_timeout(self, ms):
            pass

        def new_page(self):
            class TimeoutPage:
                def route(self, *_):
                    pass

                def goto(self, *_a, **_kw):
                    raise TimeoutError("Timed out loading portal")

            return TimeoutPage()

        def close(self):
            events.append("context.close")

    class FakeBrowser:
        def __init__(self, fail_new_context=False):
            self.fail_new_context = fail_new_context

        def new_context(self, **_kw):
            if self.fail_new_context:
                raise RuntimeError("context creation failed")
            return BoomContext()

        def close(self):
            events.append("browser.close")

    class FakePW:
        def __init__(self, fail_new_context=False):
            self.fail_new_context = fail_new_context

        def __enter__(self):
            return SimpleNamespace(chromium=SimpleNamespace(launch=lambda **_kw: FakeBrowser(self.fail_new_context)))

        def __exit__(self, *_args):
            events.append("pw.exit")
            return False

    monkeypatch.setattr(pw_sync, "sync_playwright", lambda: FakePW(False))
    with pytest.raises(FetchError) as exc:
        browser_fetch.fetch_rendered_page("https://example.gov.in/tenders")
    assert exc.value.error_code == "TIMEOUT"
    assert events == ["context.close", "browser.close", "pw.exit"]

    events.clear()
    monkeypatch.setattr(pw_sync, "sync_playwright", lambda: FakePW(True))
    with pytest.raises(FetchError) as exc2:
        browser_fetch.fetch_binary_via_browser("https://example.gov.in/file.pdf", check_robots_in_browser=False)
    assert exc2.value.error_code == "BROWSER_ERROR"
    assert events == ["browser.close", "pw.exit"]


def test_playwright_captcha_driver_closes_resources_on_partial_start_failure(monkeypatch):
    import playwright.sync_api as pw_sync

    events: list[str] = []

    class FailingContext:
        def set_default_timeout(self, _ms):
            pass

        def set_default_navigation_timeout(self, _ms):
            pass

        def new_page(self):
            raise RuntimeError("tab failed")

        def close(self):
            events.append("context.close")

    class FakeBrowser:
        def new_context(self, **_kw):
            return FailingContext()

        def close(self):
            events.append("browser.close")

    class FakePW:
        def __enter__(self):
            return SimpleNamespace(chromium=SimpleNamespace(launch=lambda **_kw: FakeBrowser()))

        def __exit__(self, *_args):
            events.append("pw.exit")
            return False

    monkeypatch.setattr(pw_sync, "sync_playwright", lambda: FakePW())
    driver = cs.PlaywrightCaptchaDriver(headless=True)
    with pytest.raises(RuntimeError, match="tab failed"):
        driver.start()
    assert events == ["context.close", "browser.close", "pw.exit"]


def test_captcha_routes_return_503_on_db_errors_and_config_value_error(monkeypatch):
    app = FastAPI()
    app.include_router(cs.router)
    tid = uuid4()

    class BrokenDBContext:
        def __init__(self, exc):
            self.exc = exc

        def __enter__(self):
            raise self.exc

        def __exit__(self, *_a):
            return False

    with TestClient(app) as client:
        for exc in (
            psycopg.OperationalError("connection refused"),
            OperationalError("SELECT 1", {}, Exception("down")),
            SQLAlchemyError("pool exhausted"),
            ValueError("Set DATABASE_URL to the local PostgreSQL database."),
        ):
            monkeypatch.setattr(cs, "transaction", lambda **kw: BrokenDBContext(exc))
            r1 = client.post("/assistance/sources/gmch-sector32/launch", json={})
            r2 = client.post(f"/assistance/{tid}/launch-captcha", json={})
            r3 = client.post(f"/assistance/{tid}/retry", json={})
            r4 = client.get(f"/assistance/{tid}/session")
            for resp in (r1, r2, r3, r4):
                assert resp.status_code == 503
                assert resp.json()["detail"] == "Assistance storage unavailable. Check /health for diagnostics."


def test_scans_worker_main_joins_maintenance_thread_on_shutdown(monkeypatch):
    joined_names: list[str] = []
    orig_thread = threading.Thread

    class RecordingThread(orig_thread):
        def join(self, timeout=None):
            joined_names.append(self.name)
            return super().join(timeout=timeout)

    monkeypatch.setattr(scans_worker.threading, "Thread", RecordingThread)
    monkeypatch.setattr(scans_worker.signal, "signal", lambda *a, **kw: None)
    monkeypatch.setattr(scans_worker, "heartbeat", lambda *a, **kw: None)
    monkeypatch.setattr("critical_app.operations.maintenance_tick", lambda: None)
    monkeypatch.setattr("critical_app.scan_schedule.enqueue_due_scan", lambda: None)
    monkeypatch.setattr("critical_app.auto_verify.run_one_verification", lambda: False)
    monkeypatch.setattr("critical_app.auto_verify.reconcile_unverified_candidates", lambda **kw: {})
    monkeypatch.setattr("critical_app.attachments.process_one_attachment", lambda: False)
    monkeypatch.setattr(scans_worker, "active_scan_running", lambda: False)

    def stop_on_first_poll(_worker_id):
        raise KeyboardInterrupt()

    class _FakeTx:
        def __enter__(self):
            return SimpleNamespace(execute=lambda *a: None)

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr(scans_worker, "process_one", stop_on_first_poll)
    monkeypatch.setattr(scans_worker, "transaction", lambda **kw: _FakeTx())

    with pytest.raises(KeyboardInterrupt):
        scans_worker.main()

    assert set(joined_names) >= {"scan-heartbeat", "official-verification", "storage-maintenance"}


# ---------------------------------------------------------------------------
# 4. Document Extraction Security Guards (Traversal, Zip-Bombs, Macros)
# ---------------------------------------------------------------------------


def test_document_extract_hardened_traversal_split_zip_bomb_xlsx_and_ole2_macros(monkeypatch):
    # 1. Path traversal variants including double slash, trailing dot, drive letter, control char
    for bad in ("a//b.pdf", "sub/.", "C:evil.pdf", "bad\x01name.pdf", "bad\nname.pdf"):
        buf = BytesIO()
        with ZipFile(buf, "w") as z:
            z.writestr(bad, b"Item Description,Quantity\nSyringe Pump,1\n")
        with pytest.raises(ValueError, match="path-traversal"):
            document_extract.extract_zip_archive(buf.getvalue())

    # 2. Directory entry with non-zero spoofed payload rejected
    dir_buf = BytesIO()
    with ZipFile(dir_buf, "w") as z:
        info = ZipInfo("subdir/")
        z.writestr(info, b"spoofed")
    with pytest.raises(ValueError, match="directory payload"):
        document_extract.extract_zip_archive(dir_buf.getvalue())

    # 3. Split sub-1 MiB zip bomb (3 x 512 KiB = 1.5 MiB total < 48 MiB, each < 1 MiB, ratio > 100:1)
    split_bomb = BytesIO()
    with ZipFile(split_bomb, "w", compression=ZIP_DEFLATED) as z:
        for idx in range(3):
            z.writestr(f"part_{idx}.csv", b"0" * (512 * 1024))
    with pytest.raises(ValueError, match="compression ratio"):
        document_extract.extract_zip_archive(split_bomb.getvalue())

    # 4. Trailing space/dot obfuscated macro extension & vbaData.xml / vbaProject.bin. inside ZIP
    obf_buf = BytesIO()
    with ZipFile(obf_buf, "w") as z:
        z.writestr("safe.csv", b"Item Description,Quantity\nSyringe Pump,2\n")
        z.writestr("evil.docm.", b"PK\x03\x04macro")
        z.writestr("word/vbaData.xml", b"<vba/>")
        z.writestr("word/vbaProject.bin.", b"macro")
    obf_res = document_extract.extract_zip_archive(obf_buf.getvalue(), allow_ocr=False)
    reasons = {m["path"]: m["reason"] for m in obf_res["archive"]["skipped_members"]}
    assert reasons["evil.docm."] == "macro_or_script_blocked"
    assert reasons["word/vbaData.xml"] == "macro_or_script_blocked"
    assert reasons["word/vbaProject.bin."] == "macro_or_script_blocked"
    assert len(obf_res["items"]) == 1

    # 5. DOCX macro (vbaData.xml) & symlink rejection
    docx_vba = BytesIO()
    with ZipFile(docx_vba, "w") as z:
        z.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body/></w:document>',
        )
        z.writestr("word/vbaData.xml", b"<vba/>")
    with pytest.raises(ValueError, match="macro project"):
        document_extract.extract_docx_passive(docx_vba.getvalue())

    docx_link = BytesIO()
    with ZipFile(docx_link, "w") as z:
        info = ZipInfo("word/document.xml")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(info, b"/etc/passwd")
    with pytest.raises(ValueError, match="unexpected layout"):
        document_extract.extract_docx_passive(docx_link.getvalue())

    # 6. XLSX zip-bomb ratio and macro-smuggling rejection
    wb = Workbook()
    ws = wb.active
    ws.append(["Item Description", "Quantity"])
    for _ in range(5):
        ws.append(["Syringe Pump", 1])
    xlsx_buf = BytesIO()
    wb.save(xlsx_buf)
    # Inject a compressed 2 MiB dummy XML entry into the XLSX zip
    bomb_xlsx = BytesIO()
    with ZipFile(BytesIO(xlsx_buf.getvalue()), "r") as zin, ZipFile(bomb_xlsx, "w", compression=ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.writestr("xl/worksheets/dummy.xml", b"0" * (2 * 1024 * 1024))
    with pytest.raises(ValueError, match="compression ratio"):
        document_extract.extract_document(bomb_xlsx.getvalue(), "xlsx")

    macro_xlsx = BytesIO()
    with ZipFile(BytesIO(xlsx_buf.getvalue()), "r") as zin, ZipFile(macro_xlsx, "w", compression=ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.writestr("xl/vbaProject.bin", b"macro-payload")
    with pytest.raises(ValueError, match="macro project"):
        document_extract.extract_document(macro_xlsx.getvalue(), "xlsx")

    # 7. OLE2 macro storage with trailing whitespace
    class TrailingSpaceMacroDoc:
        dirlist = [
            SimpleNamespace(name="Root Entry", etype=5),
            SimpleNamespace(name="WordDocument", etype=2),
            SimpleNamespace(name="Macros ", etype=1),
        ]

    monkeypatch.setattr(document_extract.compdoc, "CompDoc", lambda _b: TrailingSpaceMacroDoc())
    with pytest.raises(ValueError, match="macro project"):
        document_extract.doc_findings(document_extract.OLE2_MAGIC + b"\x00" * 64)


# ---------------------------------------------------------------------------
# 5. DB-Backed Proof: Scan, Assisted Commit, Verify & Reparse Never Touch tender_bid_tracking
# ---------------------------------------------------------------------------


def test_scan_assisted_commit_verify_and_reparse_never_touch_tender_bid_tracking(test_schema, monkeypatch, tmp_path):
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    migrate()

    ref = "GEM/2026/B/9555111"
    pdf_url = "https://bidplus.gem.gov.in/showbidDocument/9555111"
    pdf_bytes = pdf([
        f"Bid Number: {ref}",
        "Bid End Date/Time: 29-12-2026 17:00:00",
        "Item Category: ICU Ventilator (V2)",
        "Consignee Address: 160030, GMCH Sector 32, Chandigarh",
    ])

    with database_engine().begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO sources(key, name, url, status) VALUES ('gem', 'GeM', 'https://bidplus.gem.gov.in/all-bids', 'partial')"
        )
        raw = conn.connection.driver_connection
        page = ADAPTERS["gem"].plan()[0]
        persisted = ADAPTERS["gem"].persist(
            raw,
            FetchedPage(
                [{
                    "key": listings.stable_hash("gem-bid", ref),
                    "reference": ref,
                    "url": pdf_url,
                    "categories": ["VENTILATORS"],
                }],
                100,
                "fp-seed-bid",
                page,
            ),
        )
        tender_id = persisted.tender_ids[0]

        # Seed operator bid tracking data that MUST NEVER be modified or deleted by background pipelines.
        conn.execute(
            text(
                """
                INSERT INTO tender_bid_tracking (
                    tender_id, pipeline_stage, emd_amount_inr, emd_exempt,
                    estimated_value_inr, quoted_value_inr,
                    pre_bid_meeting_at, pre_bid_location, assigned_owner,
                    internal_notes, costing_notes, checklist_json
                ) VALUES (
                    :tid, 'preparing_docs', 125000.50, false,
                    2500000.00, 2390000.00,
                    :prebid, 'Room 204, Admin Block', 'Priya Sharma',
                    'OEM authorization signed', 'Margin 14%', CAST(:chk AS jsonb)
                )
                """
            ),
            {
                "tid": tender_id,
                "prebid": datetime(2026, 12, 20, 10, 30, tzinfo=timezone.utc),
                "chk": '{"emd_ready": true, "oem_auth": true}',
            },
        )
        baseline = dict(
            conn.execute(text("SELECT * FROM tender_bid_tracking WHERE tender_id = :tid"), {"tid": tender_id})
            .mappings()
            .one()
        )

        # Create a scan + page to exercise finish_page and commit_assisted_page
        scan_id = scans.start_scan(raw, "quick", page_plan={"gem": [page]})

    # 1. Exercise scans_worker.finish_page
    claim = scans_worker.claim_page(uuid4())
    assert claim is not None
    fetched_scan = FetchedPage(
        [{
            "key": listings.stable_hash("gem-bid", ref),
            "reference": ref,
            "url": pdf_url,
            "categories": ["VENTILATORS"],
            "listed_end_date": "2026-12-29",
        }],
        150,
        "fp-finish-page",
        page,
    )
    assert scans_worker.finish_page(claim, ADAPTERS["gem"], fetched_scan) is True

    # 2. Exercise scans_worker.commit_assisted_page
    with scans.transaction() as raw_conn:
        scans_worker.commit_assisted_page(
            raw_conn,
            scan_id=scan_id,
            source_key="gem",
            page_key=page.key,
            page_number=page.number,
            url=page.url,
            host="bidplus.gem.gov.in",
            adapter=ADAPTERS["gem"],
            fetched=FetchedPage(
                [{
                    "key": listings.stable_hash("gem-bid", ref),
                    "reference": ref,
                    "url": pdf_url,
                    "categories": ["VENTILATORS"],
                    "listed_end_date": "2026-12-30",
                }],
                160,
                "fp-assisted-page",
                page,
            ),
        )

    # 3. Exercise auto_verify.run_one_verification (document download + extraction + persist_document)
    monkeypatch.setattr(avs, "retrieve_document", lambda url: (pdf_bytes, "pdf"))
    monkeypatch.setattr(
        avs,
        "fetch_listing",
        lambda kind, url, r: (
            [{"reference": ref, "source_end_timestamp": "2026-12-30T17:00:00Z"}],
            sha256(b"gem-status").hexdigest(),
        ),
    )
    with database_engine().begin() as conn:
        conn.execute(text("UPDATE scan_hosts SET next_allowed = NULL, lease_until = NULL, lease_token = NULL"))
        conn.execute(
            text("UPDATE verification_jobs SET state='partial', finished_at=clock_timestamp() WHERE state IN ('queued','running')")
        )
        conn.execute(
            text("INSERT INTO verification_jobs(tender_id, action, reason) VALUES (:tid, 'verify', 'Audit verification test')"),
            {"tid": tender_id},
        )
    assert auto_verify.run_one_verification() is True

    # 4. Exercise auto_verify reprocess_saved (document reparse)
    with database_engine().begin() as conn:
        conn.execute(text("UPDATE scan_hosts SET next_allowed = NULL, lease_until = NULL, lease_token = NULL"))
        conn.execute(
            text("UPDATE verification_jobs SET state='partial', finished_at=clock_timestamp() WHERE state IN ('queued','running')")
        )
        conn.execute(
            text("UPDATE document_files SET findings = jsonb_set(findings, '{parser_version}', '\"old-parser-v1\"'::jsonb)")
        )
        conn.execute(
            text("INSERT INTO verification_jobs(tender_id, action, reason) VALUES (:tid, 'reprocess_saved', 'Audit reparse test')"),
            {"tid": tender_id},
        )
    assert auto_verify.run_one_verification() is True

    with database_engine().begin() as conn:
        after = dict(
            conn.execute(text("SELECT * FROM tender_bid_tracking WHERE tender_id = :tid"), {"tid": tender_id})
            .mappings()
            .one()
        )
    assert after == baseline
    assert after["pipeline_stage"] == "preparing_docs"
    assert after["emd_amount_inr"] == Decimal("125000.50")
    assert after["assigned_owner"] == "Priya Sharma"
    assert after["internal_notes"] == "OEM authorization signed"
