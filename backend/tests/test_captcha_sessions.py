"""Unit tests for interactive CAPTCHA session bootstrap, state machine, router, and zero-cookie persistence."""

from __future__ import annotations

from contextlib import contextmanager
import logging
import threading
from time import sleep
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from critical_app import captcha_sessions as cs
from critical_app.adapters.nic_portal import (
    CLEAN_PORTAL_ENTRY_URLS,
    build_captcha_target_context,
    clean_portal_entry_url,
)
from critical_app.adapters.types import FetchedPage, PageSpec, PersistedPage
from tests.test_foundation import migrate, test_schema  # noqa: F401


CAPTCHA_FORM_HTML = """
<html><body>
  <h2>Tenders by Closing Date</h2>
  <form>
    <input id="captcha" name="captcha" placeholder="Enter Captcha" type="text">
    <button type="submit">Search</button>
  </form>
</body></html>
"""

INVALID_CAPTCHA_HTML = """
<html><body>
  <div class="error">Invalid Captcha entered. Please try again.</div>
  <form>
    <input id="captcha" name="captcha" placeholder="Enter Captcha" type="text">
    <button type="button" aria-label="Refresh Captcha">Refresh</button>
  </form>
</body></html>
"""

SESSION_EXPIRED_HTML = """
<html><body>
  <p>Your session in the client area has expired. Click here to Re-Login</p>
</body></html>
"""

POST_CAPTCHA_RESULTS_HTML = """
<html><body>
  <table id="results">
    <tr>
      <th>S.No</th>
      <th>e-Published Date</th>
      <th>Bid Submission Closing Date</th>
      <th>Tender Opening Date</th>
      <th>Title and Ref.No./Tender ID</th>
      <th>Organisation Chain</th>
    </tr>
    <tr>
      <td>1.</td>
      <td>10-Dec-2026 10:00 AM</td>
      <td>22-Dec-2026 05:00 PM</td>
      <td>23-Dec-2026 11:00 AM</td>
      <td><a href="/detail">[Supply of ICU Ventilator for District Hospital][PHSC/2026/VENT/42][2026_PHSC_998877_1]</a></td>
      <td>Department of Health and Family Welfare||Punjab Health System Corporation</td>
    </tr>
  </table>
</body></html>
"""

SECRET_COOKIE_VALUE = "SECRET_JSESSIONID_DO_NOT_PERSIST_998877"
SECRET_CSRF_VALUE = "SECRET_CSRF_TOKEN_DO_NOT_LOG_112233"


class FakeBrowserDriver:
    """Deterministic in-memory browser driver recording exact call sequence."""

    def __init__(self, initial_html: str = CAPTCHA_FORM_HTML) -> None:
        self.events: list[tuple] = []
        self._html = initial_html
        self._url = ""
        self._closed = False
        self._lock = threading.Lock()
        self.refresh_count = 0

    def set_html(self, html: str) -> None:
        with self._lock:
            self._html = html

    def start(self) -> None:
        self.events.append(("start",))

    def goto(self, url: str) -> None:
        assert not cs.is_stale_session_bound_url(url), f"goto called on stale session URL: {url}"
        self.events.append(("goto", url))
        self._url = url

    def navigate_in_session(self, source_key: str, target_context: dict) -> None:
        self.events.append(("navigate_in_session", source_key, dict(target_context)))
        self._url = f"{self._url}#/in-session"

    def refresh_captcha(self) -> None:
        self.refresh_count += 1
        self.events.append(("refresh_captcha",))
        # After refreshing, remove the invalid banner so human sees fresh CAPTCHA prompt.
        with self._lock:
            self._html = CAPTCHA_FORM_HTML

    def content(self) -> str:
        with self._lock:
            return self._html

    def current_url(self) -> str:
        return self._url

    def cookies(self) -> list[dict]:
        return [
            {
                "name": "JSESSIONID",
                "value": SECRET_COOKIE_VALUE,
                "domain": "eproc.punjab.gov.in",
                "path": "/",
                "secure": True,
            },
            {
                "name": "XSRF-TOKEN",
                "value": SECRET_CSRF_VALUE,
                "domain": "eproc.punjab.gov.in",
                "path": "/",
                "secure": True,
            },
        ]

    def is_closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        self._closed = True
        self.events.append(("close",))


def _make_task(source_key: str = "punjab-eproc", page_key: str = "organisation:phsc") -> cs.TaskSnapshot:
    stale_deep_url = (
        "https://eproc.punjab.gov.in/nicgep/app"
        "?component=%24DirectLink_1&page=FrontEndTendersByOrganisation&service=direct&session=T&sp=SstaleToken"
    )
    return cs.TaskSnapshot(
        task_id=str(uuid4()),
        scan_id=uuid4(),
        source_key=source_key,
        page_key=page_key,
        page_number=202,
        page_url=stale_deep_url,
        host="eproc.punjab.gov.in",
        entry_url=clean_portal_entry_url(source_key, stale_deep_url),
        target_context=build_captcha_target_context(source_key, page_key, 202, url=stale_deep_url),
        reason="The GePNIC 2X portal requires interactive CAPTCHA.",
        status="open",
    )


def _wait_until(predicate, timeout: float = 3.0) -> bool:
    deadline = threading.Event()
    elapsed = 0.0
    while elapsed < timeout:
        if predicate():
            return True
        deadline.wait(0.03)
        elapsed += 0.03
    return predicate()


# --- 1. Clean entry_url & target_context tests ---


@pytest.mark.parametrize(
    "source_key",
    [
        "punjab-eproc",
        "uttarakhand-etenders",
        "defence-eproc",
        "cppp",
        "hp-etenders",
        "haryana-etenders",
        "jk-etenders",
        "chandigarh-etenders",
    ],
)
def test_clean_portal_entry_urls_are_session_free(source_key):
    url = clean_portal_entry_url(
        source_key,
        "https://example.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=direct&session=T&sp=S123",
    )
    assert url == CLEAN_PORTAL_ENTRY_URLS[source_key]
    assert not cs.is_stale_session_bound_url(url)
    assert "?" not in url


def test_build_captcha_target_context_variants():
    org_ctx = build_captcha_target_context("punjab-eproc", "organisation:phsc", 202)
    assert org_ctx["target_kind"] == "organisation"
    assert org_ctx["organisation"] == "Punjab Health System Corporation"
    assert org_ctx["page_key"] == "organisation:phsc"
    assert org_ctx["page_number"] == 202

    close_ctx = build_captcha_target_context("uttarakhand-etenders", "closing-today:2026-12-13:1", 2)
    assert close_ctx["target_kind"] == "closing_today"
    assert "2026-12-13" in close_ctx["description"]

    week_ctx = build_captcha_target_context("hp-etenders", "closing-week:2026-12-13:2", 102)
    assert week_ctx["target_kind"] == "closing_week"

    nit_ctx = build_captcha_target_context(
        "cppp", "nit:download", 5, tender_ref="2026_AIIMS_123456_1"
    )
    assert nit_ctx["target_kind"] == "nit_download"
    assert nit_ctx["tender_ref"] == "2026_AIIMS_123456_1"


def test_playwright_driver_refuses_stale_deep_url_goto():
    driver = cs.PlaywrightCaptchaDriver()
    with pytest.raises(ValueError, match="session-bound deep URL"):
        driver.goto(
            "https://eprocure.gov.in/eprocure/app?page=FrontEndTendersByOrganisation&service=direct&session=T&sp=Sabc"
        )


def test_gepnic2x_ticking_clock_with_no_record_found_stays_awaiting_captcha():
    """On GePNIC 2X Active Tenders, a live clock ticks while 'No Record Found' + CAPTCHA input remain visible."""
    html_t1 = """
    <html><body>
      <div>SUN 13-Dec-2026 14:17:09</div>
      <input id="captcha" name="captcha" placeholder="Enter Captcha" type="text">
      <table><tr><th>S.No</th><th>e-Published Date</th><th>Bid Submission Closing Date</th><th>Title and Ref. No. / Tender ID</th></tr>
      <tr><td colspan="4">No Record Found</td></tr></table>
    </body></html>
    """
    html_t2 = html_t1.replace("14:17:09", "14:17:10")
    from hashlib import sha256

    fp1 = sha256(html_t1.encode()).hexdigest()
    assert cs.detect_captcha_page_state(html_t1, baseline_fingerprint=fp1) == "awaiting_captcha"
    assert cs.detect_captcha_page_state(html_t2, baseline_fingerprint=fp1) == "awaiting_captcha"


# --- 2. Fresh Bootstrap Order + Full State Machine + Zero Cookie Leakage ---


def test_bootstrap_order_state_machine_and_zero_cookie_persistence(caplog):
    caplog.set_level(logging.DEBUG)
    driver = FakeBrowserDriver(CAPTCHA_FORM_HTML)
    recorded_states: list[tuple[str, str | None, bool]] = []
    persisted_pages: list[FetchedPage] = []

    def fake_state_persister(tid, state, msg, resolved):
        recorded_states.append((state, msg, resolved))

    def fake_resolution_persister(task, fetched):
        persisted_pages.append(fetched)
        return PersistedPage(candidates=1, observation_count=len(fetched.data), tender_ids=["t-1"])

    mgr = cs.CaptchaSessionManager(
        poll_interval_seconds=0.05,
        driver_factory=lambda: driver,
        availability_check=lambda: (True, None),
        state_persister=fake_state_persister,
        resolution_persister=fake_resolution_persister,
    )
    task = _make_task("punjab-eproc", "organisation:phsc")

    try:
        # 1. Launch: open -> bootstrapping -> awaiting_captcha
        status = mgr.launch(task, wait_seconds=5.0)
        assert status.session_state == "awaiting_captcha"
        assert [s[0] for s in recorded_states[:2]] == ["bootstrapping", "awaiting_captcha"]

        # Verify exact bootstrap order: start -> goto(clean root) -> navigate_in_session
        assert driver.events[0] == ("start",)
        assert driver.events[1] == ("goto", "https://eproc.punjab.gov.in/")
        assert driver.events[2][0] == "navigate_in_session"
        assert driver.events[2][1] == "punjab-eproc"
        assert driver.events[2][2]["organisation"] == "Punjab Health System Corporation"

        # 2. Explicit retry BEFORE human submits CAPTCHA keeps session open at awaiting_captcha
        status_still = mgr.retry(task, wait_seconds=5.0)
        assert status_still.session_state == "awaiting_captcha"

        # 3. Mistyped CAPTCHA -> captcha_rejected + refresh_captcha() called, session stays alive
        driver.set_html(INVALID_CAPTCHA_HTML)
        assert _wait_until(lambda: mgr.get_status(task.task_id).session_state == "captcha_rejected")
        assert driver.refresh_count >= 1

        # 4. Human solves CAPTCHA -> results table appears -> auto-detected -> retrying -> resolved!
        driver.set_html(POST_CAPTCHA_RESULTS_HTML)
        assert _wait_until(lambda: mgr.get_status(task.task_id).session_state == "resolved")

        # Verify full state sequence occurred in order
        states_seen = [s[0] for s in recorded_states]
        assert "bootstrapping" in states_seen
        assert "awaiting_captcha" in states_seen
        assert "captcha_rejected" in states_seen
        assert "retrying" in states_seen
        assert states_seen[-1] == "resolved"
        assert recorded_states[-1][2] is True  # mark_task_resolved

        # Verify ingested notices
        assert len(persisted_pages) == 1
        assert len(persisted_pages[0].data) == 1
        assert persisted_pages[0].data[0]["categories"] == ["VENTILATORS"]
        assert persisted_pages[0].data[0]["reference"] == "2026_PHSC_998877_1"

        # Verify session closed cleanly after resolution
        assert _wait_until(lambda: mgr.active_count() == 0)

        # CRITICAL SECURITY INVARIANT: cookies NEVER appear in logs, persisted states, or FetchedPage
        all_logs = "\n".join(rec.getMessage() for rec in caplog.records)
        all_persisted = repr(recorded_states) + repr(persisted_pages)
        for secret in (SECRET_COOKIE_VALUE, SECRET_CSRF_VALUE, "JSESSIONID", "XSRF-TOKEN"):
            assert secret not in all_logs
            assert secret not in all_persisted
    finally:
        mgr.shutdown_all()


def test_session_expired_mid_session_rebootstraps_cleanly():
    driver = FakeBrowserDriver(CAPTCHA_FORM_HTML)
    recorded: list[str] = []

    mgr = cs.CaptchaSessionManager(
        poll_interval_seconds=0.05,
        driver_factory=lambda: driver,
        availability_check=lambda: (True, None),
        state_persister=lambda tid, state, msg, resolved: recorded.append(state),
        resolution_persister=lambda task, fetched: PersistedPage(0, 0, []),
    )
    task = _make_task("uttarakhand-etenders", "closing-today:2026-12-13:1")
    try:
        assert mgr.launch(task, wait_seconds=5.0).session_state == "awaiting_captcha"
        gotos_before = [e for e in driver.events if e[0] == "goto"]
        assert gotos_before == [("goto", "https://uktenders.gov.in/")]

        # Simulate portal timing out mid-session -> manager re-bootstraps from clean root URL
        driver.set_html(SESSION_EXPIRED_HTML)
        # Once re-bootstrapped, FakeBrowserDriver still returns SESSION_EXPIRED unless we reset it on goto:
        orig_goto = driver.goto

        def goto_resets_html(url):
            orig_goto(url)
            driver.set_html(CAPTCHA_FORM_HTML)

        driver.goto = goto_resets_html  # type: ignore[method-assign]
        driver.set_html(SESSION_EXPIRED_HTML)
        assert _wait_until(lambda: len([e for e in driver.events if e[0] == "goto"]) >= 2)
        assert _wait_until(lambda: mgr.get_status(task.task_id).session_state == "awaiting_captcha")
        assert [e for e in driver.events if e[0] == "goto"] == [
            ("goto", "https://uktenders.gov.in/"),
            ("goto", "https://uktenders.gov.in/"),
        ]
    finally:
        mgr.shutdown_all()


def test_retry_failed_on_persistence_error():
    driver = FakeBrowserDriver(CAPTCHA_FORM_HTML)

    def failing_persister(task, fetched):
        raise RuntimeError("simulated db failure")

    mgr = cs.CaptchaSessionManager(
        poll_interval_seconds=5.0,  # disable passive auto-detect so explicit retry triggers it
        driver_factory=lambda: driver,
        availability_check=lambda: (True, None),
        state_persister=lambda *a: None,
        resolution_persister=failing_persister,
    )
    task = _make_task()
    try:
        assert mgr.launch(task, wait_seconds=5.0).session_state == "awaiting_captcha"
        driver.set_html(POST_CAPTCHA_RESULTS_HTML)
        status = mgr.retry(task, wait_seconds=5.0)
        assert status.session_state == "retry_failed"
    finally:
        mgr.shutdown_all()


def test_browser_unavailable_degrades_cleanly():
    persisted: list[tuple] = []
    mgr = cs.CaptchaSessionManager(
        availability_check=lambda: (False, "Headed Chromium binary missing."),
        state_persister=lambda tid, state, msg, resolved: persisted.append((state, msg)),
    )
    task = _make_task()
    status = mgr.launch(task)
    assert status.session_state == "browser_unavailable"
    assert "Chromium" in (status.session_message or "")
    assert persisted == [("browser_unavailable", "Headed Chromium binary missing.")]


def test_max_concurrent_sessions_and_single_session_per_task():
    mgr = cs.CaptchaSessionManager(
        max_concurrent=2,
        poll_interval_seconds=0.5,
        driver_factory=lambda: FakeBrowserDriver(CAPTCHA_FORM_HTML),
        availability_check=lambda: (True, None),
        state_persister=lambda *a: None,
        resolution_persister=lambda *a: PersistedPage(0, 0, []),
    )
    t1, t2, t3 = _make_task(), _make_task(), _make_task()
    try:
        assert mgr.launch(t1, wait_seconds=5.0).session_state == "awaiting_captcha"
        # Re-launching same task reuses existing active session
        assert mgr.launch(t1, wait_seconds=5.0).session_state == "awaiting_captcha"
        assert mgr.active_count() == 1

        assert mgr.launch(t2, wait_seconds=5.0).session_state == "awaiting_captcha"
        assert mgr.active_count() == 2

        with pytest.raises(cs.SessionConflict, match="At most 2"):
            mgr.launch(t3, wait_seconds=5.0)
    finally:
        mgr.shutdown_all()


def test_idle_timeout_closes_browser_cleanly():
    driver = FakeBrowserDriver(CAPTCHA_FORM_HTML)
    mgr = cs.CaptchaSessionManager(
        idle_timeout_seconds=0.15,
        poll_interval_seconds=0.05,
        driver_factory=lambda: driver,
        availability_check=lambda: (True, None),
        state_persister=lambda *a: None,
    )
    task = _make_task()
    try:
        assert mgr.launch(task, wait_seconds=5.0).session_state == "awaiting_captcha"
        assert _wait_until(lambda: driver.is_closed() and mgr.active_count() == 0, timeout=2.0)
        assert mgr.get_status(task.task_id).session_state == "open"
    finally:
        mgr.shutdown_all()


# --- 3. FastAPI Router Endpoint Contract Tests ---


def test_captcha_sessions_router_endpoints(monkeypatch):
    app = FastAPI()
    app.include_router(cs.router)
    driver = FakeBrowserDriver(CAPTCHA_FORM_HTML)
    task = _make_task("punjab-eproc", "organisation:phsc")

    test_mgr = cs.CaptchaSessionManager(
        poll_interval_seconds=5.0,
        driver_factory=lambda: driver,
        availability_check=lambda: (True, None),
        state_persister=lambda *a: None,
        resolution_persister=lambda t, f: PersistedPage(1, len(f.data), ["t-1"]),
    )
    monkeypatch.setattr(cs, "SESSION_MANAGER", test_mgr)

    class DummyCtx:
        def __enter__(self):
            return object()

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(cs, "transaction", lambda **kw: DummyCtx())
    monkeypatch.setattr(cs, "_load_task_snapshot", lambda conn, tid: task if str(tid) == task.task_id else (_ for _ in ()).throw(cs.SessionMissing("Not found")))

    def fake_fetch_enriched(tid):
        live = test_mgr.get_status(str(tid))
        return {
            "id": str(tid),
            "source_key": task.source_key,
            "page_key": task.page_key,
            "status": "resolved" if live and live.session_state == "resolved" else "open",
            "session_state": live.session_state if live else "open",
            "session_message": live.session_message if live else None,
            "session_updated_at": cs._iso_or_none(live.session_updated_at) if live else None,
            "session_continuation_supported": True,
            "entry_url": task.entry_url,
            "target_context": task.target_context,
        }

    monkeypatch.setattr(cs, "_fetch_enriched_task", fake_fetch_enriched)

    try:
        with TestClient(app) as client:
            # Non-JSON rejected with 415
            bad = client.post(f"/assistance/{task.task_id}/launch-captcha", content="{}", headers={"Content-Type": "text/plain"})
            assert bad.status_code == 415

            # Missing task returns 404
            missing = client.post(f"/assistance/{uuid4()}/launch-captcha", json={})
            assert missing.status_code == 404

            # Retry before launch returns 409
            early = client.post(f"/assistance/{task.task_id}/retry", json={})
            assert early.status_code == 409

            # Launch CAPTCHA session
            launched = client.post(f"/assistance/{task.task_id}/launch-captcha", json={})
            assert launched.status_code == 200
            body = launched.json()
            assert body["session_state"] == "awaiting_captcha"
            assert body["entry_url"] == "https://eproc.punjab.gov.in/"
            assert body["target_context"]["organisation"] == "Punjab Health System Corporation"
            assert body["session_continuation_supported"] is True

            # Cheap polling endpoint GET /assistance/{id}/session
            polled = client.get(f"/assistance/{task.task_id}/session")
            assert polled.status_code == 200
            assert polled.json()["task_id"] == task.task_id
            assert polled.json()["session_state"] == "awaiting_captcha"
            assert polled.json()["session_updated_at"] is not None

            # Human submits CAPTCHA -> explicit POST /retry resolves task
            driver.set_html(POST_CAPTCHA_RESULTS_HTML)
            retried = client.post(f"/assistance/{task.task_id}/retry", json={})
            assert retried.status_code == 200
            assert retried.json()["session_state"] == "resolved"
            assert retried.json()["status"] == "resolved"
    finally:
        test_mgr.shutdown_all()


# --- 4. Assisted Institutional & Defence eProcurement Persistence & Lifecycle Tests ---


DEFENCE_POST_CAPTCHA_HTML = """
<html><body>
  <table class="outer_layout">
    <tr><td>
      <table id="table" class="list_table">
        <tr>
          <th>S.No</th>
          <th>e-Published Date</th>
          <th>Bid Submission Closing Date</th>
          <th>Tender Opening Date</th>
          <th>Title and Ref.No./Tender ID</th>
          <th>Organisation Chain</th>
        </tr>
        <tr>
          <td>1.</td>
          <td>14-Dec-2026 09:30 AM</td>
          <td>26-Dec-2026 05:00 PM</td>
          <td>27-Dec-2026 11:00 AM</td>
          <td><a href="/nicgep/app?page=FrontEndViewTender">[Procurement of ICU Ventilator and C-Arm System][MOD/CHWC/2026/01][2026_IHQ_665544_1]</a></td>
          <td>IHQ of MoD (Army)||Command Hospital Western Command Chandimandir</td>
        </tr>
      </table>
    </td></tr>
  </table>
</body></html>
"""

INSTITUTIONAL_SAMPLE_HTML = {
    "gmch-sector32": """
    <html><body><table>
      <tr><th>S.No</th><th>Tender Description</th><th>Document</th></tr>
      <tr><td>1</td><td>Supply of ICU Ventilator at GMCH Sector 32 Chandigarh</td>
          <td><a href="/sites/default/files/gmch-vent-2026.pdf">PDF</a></td></tr>
    </table></body></html>
    """,
    "tmc": """
    <html><body><table>
      <tr><th>Ref No</th><th>Tender Title</th><th>Document</th></tr>
      <tr><td>TMH/MUM/2026/01</td><td>Supply of Biphasic Defibrillator at Tata Memorial Hospital Mumbai</td>
          <td><a href="/tenders/tmh-defib-2026.pdf">PDF</a></td></tr>
    </table></body></html>
    """,
    "hbch-punjab": """
    <html><body><table>
      <tr><th>Ref No</th><th>Tender Title</th><th>Document</th></tr>
      <tr><td>TMC/HBCH&amp;RC/NC/2026/02</td><td>Procurement of Syringe Infusion Pump for HBCH&amp;RC New Chandigarh Mullanpur</td>
          <td><a href="/tenders/hbch-nc-pump-2026.pdf">PDF</a></td></tr>
    </table></body></html>
    """,
    "nhm-himachal": """
    <html><body><table>
      <tr><th>S.No</th><th>Tender Subject</th><th>Notice</th></tr>
      <tr><td>1</td><td>Procurement of Multiparameter Patient Monitors for NHM Himachal Pradesh</td>
          <td><a href="/uploads/nhm-hp-monitors.pdf">NIT PDF</a></td></tr>
    </table></body></html>
    """,
    "himachal-district-hospitals": """
    <html><body><table>
      <tr><th>S.No</th><th>Notice Title</th><th>File</th></tr>
      <tr><td>1</td><td>e-Tender for Mobile C-Arm Imaging System at DDU Zonal Hospital Shimla</td>
          <td><a href="/notices/ddu-shimla-carm.pdf">Download</a></td></tr>
    </table></body></html>
    """,
    "defence-eproc": DEFENCE_POST_CAPTCHA_HTML,
}


@pytest.mark.parametrize(
    "source_key",
    [
        "gmch-sector32",
        "tmc",
        "hbch-punjab",
        "nhm-himachal",
        "himachal-district-hospitals",
        "defence-eproc",
    ],
)
def test_default_persist_resolution_succeeds_for_all_assisted_portals_unit(monkeypatch, source_key):
    entry_url = cs.resolve_assisted_entry_url(source_key)
    host = urlsplit(entry_url).hostname or ""
    page_spec = PageSpec("interactive-check", 1, entry_url)
    target_ctx = cs.build_assisted_target_context(source_key, "interactive-check", 1)
    fetched = cs.parse_post_captcha_page(
        INSTITUTIONAL_SAMPLE_HTML[source_key],
        source_key=source_key,
        page_spec=page_spec,
        target_context=target_ctx,
    )
    assert len(fetched.data) == 1
    assert fetched.data[0]["categories"], f"Expected medical category match for {source_key}"

    executed_sql: list[tuple[str, tuple]] = []

    class FakeConn:
        def execute(self, sql, params=()):
            executed_sql.append((str(sql), tuple(params) if params else ()))
            return self

    @contextmanager
    def fake_tx(**_kwargs):
        yield FakeConn()

    commit_calls: list[dict] = []

    def fake_commit_assisted_page(conn, **kwargs):
        commit_calls.append(kwargs)
        assert isinstance(kwargs["adapter"], cs._AssistedPortalPersistenceAdapter)
        assert kwargs["adapter"].source == source_key
        assert kwargs["adapter"].parser_version == "assisted-portal-handoff-v1"
        assert kwargs["adapter"].accepts_page(kwargs["fetched"].page) is True
        return PersistedPage(candidates=1, observation_count=len(kwargs["fetched"].data), tender_ids=["t-1"])

    monkeypatch.setattr(cs, "transaction", fake_tx)
    monkeypatch.setattr(cs, "commit_assisted_page", fake_commit_assisted_page)
    monkeypatch.setattr(cs, "_has_captcha_session_columns", lambda _conn: True)

    task = cs.TaskSnapshot(
        task_id=str(uuid4()),
        scan_id=uuid4(),
        source_key=source_key,
        page_key="interactive-check",
        page_number=1,
        page_url=entry_url,
        host=host,
        entry_url=entry_url,
        target_context=target_ctx,
        reason=cs.ASSISTED_INSTITUTIONAL_PORTALS[source_key]["block_reason"],
        status="open",
    )

    result = cs._default_persist_resolution(task, fetched)
    assert result == PersistedPage(candidates=1, observation_count=1, tender_ids=["t-1"])
    assert len(commit_calls) == 1
    assert commit_calls[0]["source_key"] == source_key
    assert commit_calls[0]["task_id"] == UUID(task.task_id)

    # Verified sources row ensured before commit and scan_assistance marked resolved
    assert any("INSERT INTO sources" in sql and source_key in params for sql, params in executed_sql)
    assert any(
        "UPDATE scan_assistance" in sql and "status='resolved'" in sql and UUID(task.task_id) in params
        for sql, params in executed_sql
    )


def test_defence_eproc_launch_parse_persist_resolve_lifecycle(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    driver = FakeBrowserDriver(CAPTCHA_FORM_HTML)
    recorded_states: list[tuple[str, str | None, bool]] = []
    commit_calls: list[dict] = []

    class FakeConn:
        def execute(self, _sql, _params=()):
            return self

    @contextmanager
    def fake_tx(**_kwargs):
        yield FakeConn()

    def fake_commit(conn, **kwargs):
        commit_calls.append(kwargs)
        return PersistedPage(candidates=1, observation_count=len(kwargs["fetched"].data), tender_ids=["def-1"])

    monkeypatch.setattr(cs, "transaction", fake_tx)
    monkeypatch.setattr(cs, "commit_assisted_page", fake_commit)
    monkeypatch.setattr(cs, "_has_captcha_session_columns", lambda _conn: True)

    mgr = cs.CaptchaSessionManager(
        poll_interval_seconds=5.0,
        driver_factory=lambda: driver,
        availability_check=lambda: (True, None),
        state_persister=lambda tid, state, msg, resolved: recorded_states.append((state, msg, resolved)),
        # Exercise the REAL _default_persist_resolution path (not a stub lambda)
        resolution_persister=cs._default_persist_resolution,
    )

    entry_url = cs.resolve_assisted_entry_url("defence-eproc")
    task = cs.TaskSnapshot(
        task_id=str(uuid4()),
        scan_id=uuid4(),
        source_key="defence-eproc",
        page_key="interactive-check",
        page_number=1,
        page_url=entry_url,
        host="defproc.gov.in",
        entry_url=entry_url,
        target_context=cs.build_assisted_target_context("defence-eproc", "interactive-check", 1),
        reason=cs.ASSISTED_INSTITUTIONAL_PORTALS["defence-eproc"]["block_reason"],
        status="open",
    )

    try:
        status = mgr.launch(task, wait_seconds=5.0)
        assert status.session_state == "awaiting_captcha"
        assert driver.events[0] == ("start",)
        assert driver.events[1] == ("goto", "https://defproc.gov.in/nicgep/app")
        assert driver.events[2][0] == "navigate_in_session"
        assert driver.events[2][1] == "defence-eproc"

        # Mistyped CAPTCHA -> captcha_rejected + refresh_captcha
        driver.set_html(INVALID_CAPTCHA_HTML)
        rejected = mgr.retry(task, wait_seconds=5.0)
        assert rejected.session_state == "captcha_rejected"
        assert driver.refresh_count == 1

        # Human submits CAPTCHA -> NIC GePNIC results table appears -> retry commits via _default_persist_resolution
        driver.set_html(DEFENCE_POST_CAPTCHA_HTML)
        resolved = mgr.retry(task, wait_seconds=5.0)
        assert resolved.session_state == "resolved"
        assert recorded_states[-1][0] == "resolved"
        assert recorded_states[-1][2] is True
        assert len(commit_calls) == 1
        assert isinstance(commit_calls[0]["adapter"], cs._AssistedPortalPersistenceAdapter)
        fetched = commit_calls[0]["fetched"]
        assert len(fetched.data) == 1
        assert fetched.data[0]["reference"] == "2026_IHQ_665544_1"
        assert set(fetched.data[0]["categories"]) == {"VENTILATORS", "C_ARM"}

        # Zero cookie leakage
        logs_text = "\n".join(rec.getMessage() for rec in caplog.records)
        assert SECRET_COOKIE_VALUE not in logs_text
        assert SECRET_COOKIE_VALUE not in repr(recorded_states)
        assert SECRET_COOKIE_VALUE not in repr(fetched)
    finally:
        mgr.shutdown_all()


@pytest.mark.parametrize(
    "source_key",
    [
        "gmch-sector32",
        "tmc",
        "hbch-punjab",
        "nhm-himachal",
        "himachal-district-hospitals",
        "defence-eproc",
    ],
)
def test_db_assisted_portal_full_launch_persist_and_resolve(test_schema, monkeypatch, source_key):
    """End-to-end PostgreSQL test exercising _ensure_assisted_portal_task, _default_persist_resolution, and commit_assisted_page."""
    migrate()

    app = FastAPI()
    app.include_router(cs.router)
    driver = FakeBrowserDriver(CAPTCHA_FORM_HTML)
    test_mgr = cs.CaptchaSessionManager(
        poll_interval_seconds=5.0,
        driver_factory=lambda: driver,
        availability_check=lambda: (True, None),
        state_persister=cs._default_persist_session_state,
        resolution_persister=cs._default_persist_resolution,
    )
    monkeypatch.setattr(cs, "SESSION_MANAGER", test_mgr)

    try:
        with TestClient(app) as client:
            # 1. Launch on empty DB (sources row does not exist yet)
            launched = client.post(f"/assistance/sources/{source_key}/launch", json={})
            assert launched.status_code == 200, launched.text
            task_body = launched.json()
            task_id = task_body["id"]
            assert task_body["source_key"] == source_key
            assert task_body["session_state"] == "awaiting_captcha"
            assert task_body["entry_url"] == cs.ASSISTED_INSTITUTIONAL_ENTRY_URLS[source_key]

            # 2. Operator completes verification and lands on tender listing -> click Retry
            driver.set_html(INSTITUTIONAL_SAMPLE_HTML[source_key])
            retried = client.post(f"/assistance/{task_id}/retry", json={})
            assert retried.status_code == 200, retried.text
            resolved_body = retried.json()
            assert resolved_body["status"] == "resolved"
            assert resolved_body["session_state"] == "resolved"

        # 3. Verify PostgreSQL state: sources, scan_pages checkpoint, tenders, tender_items, source_observations, scan_assistance
        with cs.transaction(snapshot=True) as conn:
            src_row = conn.execute(
                "SELECT key, status, detail FROM sources WHERE key=%s", (source_key,)
            ).fetchone()
            assert src_row is not None
            assert src_row[0] == source_key
            assert src_row[1] == "partial"

            page_row = conn.execute(
                """SELECT status, parser_version, candidates, observation_count, error_code
                   FROM scan_pages WHERE source_key=%s AND page_key='interactive-check'""",
                (source_key,),
            ).fetchone()
            assert page_row == ("completed", "assisted-portal-handoff-v1", 1, 1, None)

            assist_row = conn.execute(
                "SELECT status, session_state FROM scan_assistance WHERE id=%s",
                (UUID(task_id),),
            ).fetchone()
            assert assist_row == ("resolved", "resolved")

            obs_count = conn.execute(
                "SELECT count(*) FROM source_observations WHERE source_key=%s AND tender_id IS NOT NULL",
                (source_key,),
            ).fetchone()[0]
            assert obs_count == 1

            tender_row = conn.execute(
                "SELECT id, source_key FROM tenders WHERE source_key=%s",
                (source_key,),
            ).fetchone()
            assert tender_row is not None
            item_count = conn.execute(
                "SELECT count(*) FROM tender_items WHERE tender_id=%s",
                (tender_row[0],),
            ).fetchone()[0]
            assert item_count >= 1
    finally:
        test_mgr.shutdown_all()
