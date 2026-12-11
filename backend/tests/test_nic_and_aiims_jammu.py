"""Phase 12 regression tests for NIC portal recovery (GePNIC 2X), expanded org filters, and AIIMS Jammu."""

from datetime import datetime
from email.message import Message
from html import escape
from io import BytesIO
import json
from urllib.error import HTTPError

import pytest
from sqlalchemy import text

from critical_app.adapters import ADAPTERS, FetchError, PageSpec
from critical_app.adapters import aiims_jammu, nic_organisations, nic_portal
from critical_app.adapters.listings import stable_hash
from critical_app.adapters.types import FetchedPage
from critical_app.database import database_engine
from tests.test_foundation import migrate, test_schema  # noqa: F401
from tests.test_nic_organisation_listings import HREF, index as nic_index, notice as nic_notice


# ---------------------------------------------------------------------------
# 1. Expanded NIC Buyer-Organisation Filters across all 6 Target States + CPPP
# ---------------------------------------------------------------------------

def test_nic_organisations_preserve_existing_ordinals_and_cover_all_six_states_plus_cppp():
    # Existing HP ordinals (200..202) strictly preserved
    hp_pages = nic_organisations.organisation_pages("hp-etenders", nic_portal.PORTALS["hp-etenders"])
    assert [(p.key, p.number) for p in hp_pages[:3]] == [
        ("organisation:medical-education", 200),
        ("organisation:medical-services", 201),
        ("organisation:health-department", 202),
    ]
    hp_keys = {p.key for p in hp_pages}
    for key in (
        "organisation:nhm-himachal",
        "organisation:igmc-shimla",
        "organisation:rpgmc-tanda",
        "organisation:slbsgmch-nerchowk",
        "organisation:gmc-chamba",
        "organisation:gmc-hamirpur",
        "organisation:gmc-nahan",
    ):
        assert key in hp_keys

    # Existing UK ordinals (200..205) strictly preserved
    uk_pages = nic_organisations.organisation_pages("uttarakhand-etenders", nic_portal.PORTALS["uttarakhand-etenders"])
    assert [(p.key, p.number) for p in uk_pages[:6]] == [
        ("organisation:base-hospital-kotdwar", 200),
        ("organisation:nhm", 201),
        ("organisation:medical-health", 202),
        ("organisation:gmc-haldwani", 203),
        ("organisation:gmc-rudrapur", 204),
        ("organisation:gmc-doon", 205),
    ]
    uk_keys = {p.key for p in uk_pages}
    for key in ("organisation:medical-education", "organisation:gmc-srinagar-garhwal", "organisation:gmc-almora", "organisation:hnbumu"):
        assert key in uk_keys

    # All 6 target states + CPPP are configured as PriorityNICTenderAdapter with unique keys/ordinals
    expected_portals = {
        "punjab-eproc": {"organisation:health-department", "organisation:medical-education", "organisation:phsc", "organisation:nhm-punjab", "organisation:bfuhs", "organisation:aims-mohali", "organisation:pilbs-mohali"},
        "chandigarh-etenders": {"organisation:chandigarh-admin", "organisation:health-department", "organisation:gmch-sector32", "organisation:gmsh-sector16"},
        "haryana-etenders": {"organisation:haryana-government", "organisation:haryana-board-corporation", "organisation:hmscl", "organisation:health-department", "organisation:medical-education", "organisation:pgims-rohtak", "organisation:nhm-haryana"},
        "jk-etenders": {"organisation:health-medical-education", "organisation:jkmscl", "organisation:skims", "organisation:gmc-jammu", "organisation:gmc-srinagar", "organisation:nhm-jk"},
        "cppp": {"organisation:aiims-bathinda", "organisation:aiims-bilaspur", "organisation:aiims-rishikesh", "organisation:aiims-vijaypur", "organisation:aiims-new-delhi", "organisation:pgimer-chandigarh", "organisation:esic", "organisation:tmc", "organisation:hll-lifecare", "organisation:hites", "organisation:icmr"},
    }
    for source, required_keys in expected_portals.items():
        adapter = ADAPTERS[source]
        assert isinstance(adapter, nic_portal.PriorityNICTenderAdapter)
        deep_pages = adapter.plan_deep()
        keys = [p.key for p in deep_pages]
        numbers = [p.number for p in deep_pages]
        assert len(keys) == len(set(keys))
        assert len(numbers) == len(set(numbers))
        assert min(numbers) == 200
        assert required_keys <= set(keys)
        assert all(adapter.accepts_page(p) for p in deep_pages)
        assert all(p in adapter.plan_comprehensive() for p in deep_pages)

    # Cross-portal isolation: a Punjab org page is never accepted by Haryana
    assert not ADAPTERS["haryana-etenders"].accepts_page(ADAPTERS["punjab-eproc"].plan_deep()[0])


def test_nic_organisation_alias_matching_is_unique_and_strict(monkeypatch):
    adapter = ADAPTERS["cppp"]
    vijaypur_page = next(p for p in adapter.plan_deep() if p.key == "organisation:aiims-vijaypur")
    cppp_href = HREF.replace("/nicgep/app", "/eprocure/app")
    alias_label = "All India Institute of Medical Sciences, Jammu"
    chain = f"{alias_label}||Procurement Wing"

    monkeypatch.setattr(nic_organisations, "check_robots", lambda *_: None)

    def fake_get(url, **_):
        if url == vijaypur_page.url:
            return nic_index(href=cppp_href, count=1, organisation=alias_label).encode()
        return nic_notice(
            title="Supply of ICU Ventilator for Emergency",
            org=chain,
        ).replace("2026_GMCC_148679_1", "2026_AIIMSJ_998877_1").encode()

    monkeypatch.setattr(nic_organisations, "public_get", fake_get)
    fetched = adapter.fetch(vijaypur_page)
    assert fetched.reported_results == 1
    assert len(fetched.data) == 1
    assert fetched.data[0]["reference"] == "2026_AIIMSJ_998877_1"
    assert fetched.data[0]["categories"] == ["VENTILATORS"]
    assert fetched.data[0]["listed_organisation"] == chain

    # Ambiguous duplicate aliases in index must fail closed with PARSE_ERROR
    dup_rows = (
        f'<tr><td>1</td><td>AIIMS Jammu</td><td><a href="{escape(cppp_href)}">1</a></td></tr>'
        f'<tr><td>2</td><td>All India Institute of Medical Sciences, Vijaypur</td><td><a href="{escape(cppp_href)}">2</a></td></tr>'
    )
    dup_html = f'<table id="table"><tr><td>S.No</td><td>Organisation Name</td><td>Tender Count</td></tr>{dup_rows}</table>'
    monkeypatch.setattr(nic_organisations, "public_get", lambda *_, **__: dup_html.encode())
    with pytest.raises(FetchError) as err:
        adapter.fetch(vijaypur_page)
    assert err.value.error_code == "PARSE_ERROR"


# ---------------------------------------------------------------------------
# 2. GePNIC 2X Recovery & Complete NIC Failure-Mode Classification
# ---------------------------------------------------------------------------

def test_nic_gepnic2x_home_recovery_and_whitespace_normalization(monkeypatch):
    adapter = ADAPTERS["punjab-eproc"]
    home_page = adapter.plan()[0]
    login_shell = (
        '<script>var warName = "nggepnic_home_service/";</script>'
        '<form method="post" action="/nicgep/app" id="WebRightMenuLogin">'
        '<input type="text" name="UserName"><input type="password" name="Password">'
        '<input type="text" name="CaptchaText" placeholder="Enter captcha">'
        '</form>'
    )
    api_payload = {
        "latestTenders": {
            "isEnable": True,
            "latestTendersList": [
                {
                    "tenderTitle": "1. Supply of Biphasic Defibrillator\tfor ICU",
                    "referenceNo": "\tPHSC/2026/DEFIB/01 ",
                    "id": "ephemeralToken123",
                    "closingDate": "18-Dec-2026 05:00 PM",
                    "BidOpeningDate": "19-Dec-2026 11:00 AM",
                },
            ],
        },
        "latestCorregendum": {
            "isEnable": True,
            "latestCorregendumList": [
                {
                    "corrigendumType": "Admin Corrigendum Date Extend",
                    "corrigendumTitle": "Due Date Extended for Defibrillator tender",
                    "referenceNo": "PHSC/2026/DEFIB/01",
                    "id": "ephemeralCorr456",
                    "closingDate": "20-Dec-2026 05:00 PM",
                    "BidOpeningDate": "21-Dec-2026 11:00 AM",
                },
            ],
        },
    }

    robots_seen = []
    monkeypatch.setattr(nic_portal, "check_robots", lambda url, robots: robots_seen.append((url, robots)))

    def fake_get(url, **_):
        if url == home_page.url:
            return login_shell.encode()
        assert url == "https://eproc.punjab.gov.in/nggepnic_home_service/home/getToken"
        return b"Server is up"

    monkeypatch.setattr(nic_portal, "public_get", fake_get)
    monkeypatch.setattr(
        nic_portal,
        "gepnic2x_post_json",
        lambda url, payload, **_: json.dumps(api_payload).encode(),
    )

    fetched = adapter.fetch(home_page)
    assert "GePNIC 2X" in (fetched.scope_limit or "")
    assert [u for u, _ in robots_seen] == [
        home_page.url,
        "https://eproc.punjab.gov.in/nggepnic_home_service/home/getToken",
        "https://eproc.punjab.gov.in/nggepnic_home_service/home/get-home-page-active-tenders",
    ]
    tender, corr = fetched.data
    assert tender["kind"] == "tender"
    assert tender["reference"] == "PHSC/2026/DEFIB/01"
    assert tender["categories"] == ["DEFIBRILLATORS"]
    assert tender["url"] == "https://eproc.punjab.gov.in/"
    assert tender["listed_closing"] == "2026-12-18T17:00:00+05:30"
    assert tender["listed_opening"] == "2026-12-19T11:00:00+05:30"
    assert corr["kind"] == "corrigendum"
    assert corr["categories"] == []
    assert corr["listed_closing"] == "2026-12-20T17:00:00+05:30"

    # Changing ephemeral session id produces the exact same stable key
    api_payload["latestTenders"]["latestTendersList"][0]["id"] = "differentSessionToken999"
    replayed = nic_portal.parse_gepnic2x_home(json.dumps(api_payload).encode(), home_page)
    assert replayed[0]["key"] == tender["key"]


@pytest.mark.parametrize(
    ("html", "expected_code"),
    [
        ("<h1>Important Notice</h1><p>Due to an emergency situation, the portal is currently under maintenance.</p>", "SOURCE_UNAVAILABLE"),
        ("<p>Your session in the client area has expired. Click here to Re-Login</p>", "AUTH_REQUIRED"),
        ('<form id="WebRightMenuLogin"><p>Please enter your Login ID and Password</p></form>', "AUTH_REQUIRED"),
        ('<form><input type="text" name="captchaText" placeholder="Enter captcha"></form>', "CAPTCHA_REQUIRED"),
        ("<html><body><table id='changedTable'><tr><td>Unknown layout</td></tr></table></body></html>", "PARSE_ERROR"),
    ],
)
def test_nic_cleanly_distinguishes_maintenance_auth_captcha_and_layout_changes(monkeypatch, html, expected_code):
    adapter = ADAPTERS["hp-etenders"]
    day = datetime.now(nic_portal.IST).date().isoformat()
    closing = nic_portal.closing_page("hp-etenders", day, 1)
    org_page = adapter.plan_deep()[0]

    monkeypatch.setattr(nic_portal, "check_robots", lambda *_: None)
    monkeypatch.setattr(nic_portal, "public_get", lambda *_, **__: html.encode())
    with pytest.raises(FetchError) as closing_err:
        adapter.fetch(closing)
    assert closing_err.value.error_code == expected_code

    monkeypatch.setattr(nic_organisations, "check_robots", lambda *_: None)
    monkeypatch.setattr(nic_organisations, "public_get", lambda *_, **__: html.encode())
    with pytest.raises(FetchError) as org_err:
        adapter.fetch(org_page)
    assert org_err.value.error_code == expected_code


@pytest.mark.parametrize(
    ("status", "body", "headers_extra", "expected_code"),
    [
        (400, '{"error-details":{"captcha":"captcha not found in server session"},"status-code":400}', {}, "CAPTCHA_REQUIRED"),
        (401, '{"status-code":401,"error":"Unauthorized"}', {}, "AUTH_REQUIRED"),
        (429, '{"error":"Too Many Requests"}', {"Retry-After": "45"}, "RATE_LIMITED"),
        (302, "", {"Location": "https://eproc.punjab.gov.in/Announcement.html"}, "REDIRECT_DISALLOWED"),
    ],
)
def test_gepnic2x_post_json_error_classification(status, body, headers_extra, expected_code):
    class ErrorOpener:
        def open(self, request, timeout):
            headers = Message()
            headers["Content-Type"] = "application/json"
            for k, v in headers_extra.items():
                headers[k] = v
            raise HTTPError(request.full_url, status, "err", headers, BytesIO(body.encode()))

    with pytest.raises(FetchError) as err:
        nic_portal.gepnic2x_post_json(
            "https://eproc.punjab.gov.in/nggepnic_home_service/rightmenu/tenders-organisation-list",
            {},
            opener=ErrorOpener(),
            referer="https://eproc.punjab.gov.in/",
        )
    assert err.value.error_code == expected_code
    if expected_code == "RATE_LIMITED":
        assert err.value.retry_after_seconds == 45
    if expected_code == "REDIRECT_DISALLOWED":
        assert "Announcement.html" in str(err.value)


# ---------------------------------------------------------------------------
# 3. Dedicated AIIMS Jammu Connector (Phase 8) + 88-Obs Preservation + Dedup
# ---------------------------------------------------------------------------

def _table(table_attr: str, headers: tuple[str, ...], rows_html: str) -> str:
    head = "".join(f"<th>{h}</th>" for h in headers)
    return f"<table {table_attr}><thead><tr>{head}</tr></thead><tbody>{rows_html}</tbody></table>"


def test_aiims_jammu_document_routes_and_reference_extractors():
    assert aiims_jammu.document_route(
        "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10167158-3.pdf"
    ) == ("https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10167158-3.pdf", "pdf")
    assert aiims_jammu.document_route(
        "/wp-content/uploads/2026/10/NIQ-of-HEPA-filers-1-1.odt"
    ) == ("https://www.aiimsjammu.edu.in/wp-content/uploads/2026/10/NIQ-of-HEPA-filers-1-1.odt", "odt")
    assert aiims_jammu.document_route(
        "https://www.aiimsjammu.edu.in/wp-content/uploads/2024/11/RTPCR-BID-EXTENDED-UP-TO-29.11.2024.png"
    ) == ("https://www.aiimsjammu.edu.in/wp-content/uploads/2024/11/RTPCR-BID-EXTENDED-UP-TO-29.11.2024.png", "png")

    # Reject foreign hosts, path traversal, queries, fragments, non-upload paths, and broken relative strings
    for bad in (
        "https://aiimsjammu-my.sharepoint.com/:x:/g/personal/sheet.xlsx",
        "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/../../etc/passwd.pdf",
        "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/file.pdf?download=1",
        "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/file.pdf#page=1",
        "https://www.aiimsjammu.edu.in/wp-admin/admin.pdf",
        "Tender for the purchase of ABG ANALYSER for DEPARTMENT OF CTVS AIIMS Jammu",
    ):
        assert aiims_jammu.document_route(bad) is None

    assert aiims_jammu.extract_gem_document_id("https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10167158-3.pdf") == "10167158"
    assert aiims_jammu.extract_gem_document_id("https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/Final-GeM-Bidding-10137208.pdf") == "10137208"
    assert aiims_jammu.extract_gem_document_id("https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/enitcivillatest-1-1.pdf") is None
    assert aiims_jammu.extract_official_reference("Equipments For Ambulance (GEM/2024/B/5400351)") == "GEM/2024/B/5400351"
    assert aiims_jammu.extract_official_reference("Supply vide 2026_AIIMSJ_123456_1") == "2026_AIIMSJ_123456_1"


def test_aiims_jammu_parsers_cover_tenders_quotations_archive_and_inline_corrigenda(monkeypatch):
    tenders_html = _table(
        'id="tablepress-2"',
        aiims_jammu.TENDERS_HEADERS,
        """
        <tr>
          <td>23.11.2026</td>
          <td>Tender for the purchase of ICU Ventilator for Department of CTVS &amp; Peaditric Medicine of AIIMS Jammu
              <a href="https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/Corrigendum1.pdf">Corrigendum1</a></td>
          <td><a href="https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10167158-3.pdf">PDF</a></td>
        </tr>
        <tr>
          <td>17.11.2026</td>
          <td>Cancellation of Work Rate Contract Tender for Supply of ICU Ventilator Reagents</td>
          <td><a href="https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/CorrigendumBC01-2.pdf">PDF</a></td>
        </tr>
        <tr>
          <td>Previous Tenders</td>
          <td><a href="https://www.aiimsjammu.edu.in/open-tenders/">Link</a></td>
          <td></td>
        </tr>
        """,
    )
    vent, cancel = aiims_jammu.parse_tenders_new(tenders_html)
    # Original ventilator row keeps VENTILATORS signal even with inline Corrigendum1 link!
    assert vent["kind"] == "tender"
    assert vent["categories"] == ["VENTILATORS"]
    assert vent["gem_document_id"] == "10167158"
    assert vent["key"] == "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10167158-3.pdf"
    assert vent["listed_start_date"] == "2026-11-23"
    assert "listed_end_date" not in vent
    assert vent["corrigendum_link_count"] == 1
    assert len(vent["linked_notices"]) == 1
    # Standalone cancellation is marked supplemental with zero equipment candidates
    assert cancel["kind"] == "supplemental"
    assert cancel["categories"] == []

    quotations_html = _table(
        'id="tablepress-7"',
        aiims_jammu.QUOTATIONS_HEADERS,
        """
        <tr>
          <td>11.11.2026</td>
          <td>Call for Objection against procurement of Multiparameter Patient Monitor</td>
          <td><a href="https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/CFO-Monitor.pdf">PDF</a></td>
        </tr>
        <tr>
          <td>22.10.2026</td>
          <td>NIQ for Supply of Volumetric Infusion Pump</td>
          <td><a href="https://www.aiimsjammu.edu.in/wp-content/uploads/2026/10/NIQ-Pump.odt">PDF</a></td>
        </tr>
        <tr>
          <td></td><td></td><td><a href="https://www.aiimsjammu.edu.in/quotations/">Previous Quotations</a></td>
        </tr>
        """,
    )
    cfo, niq = aiims_jammu.parse_all_quotations(quotations_html)
    assert cfo["kind"] == "supplemental" and cfo["categories"] == []
    assert niq["kind"] == "tender" and niq["categories"] == ["INFUSION_PUMPS"]
    assert niq["url"].endswith(".odt")

    archive_html = _table(
        'class="tafe-table "',
        aiims_jammu.TENDERS_HEADERS,
        """
        <tr>
          <td>Dummy Date</td>
          <td>GEM/2024/B/5369292 (C Arm Fluoroscope X - Ray Machine)
              <a href="https://aiimsjammu-my.sharepoint.com/x.xlsx">External Sheet</a></td>
          <td><a href="https://www.aiimsjammu.edu.in/wp-content/uploads/2024/09/GeM-Bidding-6871151-1.pdf">PDF</a></td>
        </tr>
        """,
    )
    arch, = aiims_jammu.parse_open_tenders(archive_html)
    assert arch["listed_start_date"] is None
    assert arch["reference"] == "GEM/2024/B/5369292"
    assert arch["gem_document_id"] == "6871151"
    assert arch["categories"] == ["C_ARM"]
    assert arch["unreviewed_related_count"] == 1

    # Fetch respects robots.txt and rejects unsupported pages
    adapter = aiims_jammu.AIIMSJammuAdapter()
    assert [p.key for p in adapter.plan()] == ["tenders-new", "all-quotations"]
    assert [p.key for p in adapter.plan_deep()] == ["tenders-new", "all-quotations", "open-tenders-archive"]
    with pytest.raises(FetchError) as unsup:
        adapter.fetch(PageSpec("other", 99, "https://www.aiimsjammu.edu.in/other/"))
    assert unsup.value.error_code == "UNSUPPORTED_PAGE"

    robots_calls = []
    monkeypatch.setattr(aiims_jammu, "check_robots", lambda u, r: robots_calls.append((u, r)))
    monkeypatch.setattr(aiims_jammu, "public_get", lambda *_, **__: tenders_html.encode())
    fetched = adapter.fetch(adapter.plan()[0])
    assert fetched.reported_results == 2
    assert robots_calls == [(aiims_jammu.TENDERS_URL, aiims_jammu.ROBOTS_URL)]


def test_aiims_jammu_preserves_historical_observations_and_dedups_gem_2026_b_8275287(test_schema):
    """Regression for historical missed-tender case GEM/2026/B/8275287 + 88-obs preservation."""
    migrate()
    adapter = aiims_jammu.AIIMSJammuAdapter()
    page = adapter.plan()[0]

    vent_url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10167158-3.pdf"
    hist_mon_url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2025/11/05/GeM-Bidding-8483966.pdf"
    new_defib_url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/12/GeM-Bidding-10299999.pdf"

    with database_engine().begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO sources(key,name,url,region,status) VALUES
              ('gem','GeM','https://bidplus.gem.gov.in/all-bids',NULL,'partial'),
              ('aiims-jammu','AIIMS Jammu','https://www.aiimsjammu.edu.in/tenders-new/','jammu-and-kashmir','partial')
            ON CONFLICT (key) DO UPDATE SET status = EXCLUDED.status;
        """)
        # Seed canonical GeM tender GEM/2026/B/8275287 (bid document 10167158)
        gem_tid = conn.execute(text("""
            INSERT INTO tenders(identity_namespace, official_id, verified_reference, title, source_key, url,
                                review_state, procurement_status, deadline, deadline_verified, verification_at)
            VALUES ('gem:issuer-id:GEM/2026/B/8275287', 'GEM/2026/B/8275287', 'GEM/2026/B/8275287',
                    'Ventilators · GEM/2026/B/8275287', 'gem',
                    'https://bidplus.gem.gov.in/showbidDocument/10167158',
                    'confirmed', 'open', '2026-12-17 18:00:00+05:30', true, now())
            RETURNING id
        """)).scalar_one()

        # Seed a preserved historical AIIMS Jammu tender + observation (simulating the 88 historical rows)
        hist_tid = conn.execute(text("""
            INSERT INTO tenders(identity_namespace, official_id, title, source_key, url)
            VALUES ('aiims-jammu', 'GeM-Bidding-8483966.pdf',
                    'Tender for the purchase of High End Monitors with Automated Integrated ICU Monitoring',
                    'aiims-jammu', :url)
            RETURNING id
        """), {"url": hist_mon_url}).scalar_one()
        conn.execute(text("""
            INSERT INTO source_observations(source_key, listing_url, observation_key, payload, content_hash, tender_id, observed_at)
            VALUES
              ('aiims-jammu', :listing, :vent_url, CAST(:p1 AS jsonb), 'hist-hash-1', NULL, '2026-11-23 18:09:46+05:30'),
              ('aiims-jammu', :listing, :hist_mon_url, CAST(:p2 AS jsonb), 'hist-hash-2', :hist_tid, '2026-11-23 18:09:46+05:30')
        """), {
            "listing": aiims_jammu.TENDERS_URL,
            "vent_url": vent_url,
            "hist_mon_url": hist_mon_url,
            "p1": json.dumps({"url": vent_url, "date": "2026-11-23T00:00:00+05:30", "title": "Historical ICU Ventilator"}),
            "p2": json.dumps({"url": hist_mon_url, "date": "2025-11-03T00:00:00+05:30", "title": "Historical Monitor"}),
            "hist_tid": hist_tid,
        })

        html = _table(
            'id="tablepress-2"',
            aiims_jammu.TENDERS_HEADERS,
            f"""
            <tr><td>23.11.2026</td><td>Tender for the purchase of ICU Ventilator for Department of CTVS of AIIMS Jammu</td>
                <td><a href="{vent_url}">PDF</a></td></tr>
            <tr><td>03.11.2025</td><td>Tender for the purchase of High End Monitors with Automated Integrated ICU Monitoring</td>
                <td><a href="{hist_mon_url}">PDF</a></td></tr>
            <tr><td>06.12.2026</td><td>Tender for the purchase of Biphasic Defibrillator for AIIMS Jammu</td>
                <td><a href="{new_defib_url}">PDF</a></td></tr>
            """,
        )
        notices = aiims_jammu.parse_tenders_new(html, page)
        fetched = FetchedPage(notices, len(html), stable_hash(html), page)

        raw = conn.connection.driver_connection
        first = adapter.persist(raw, fetched)
        second = adapter.persist(raw, fetched)
        assert first.tender_ids == second.tender_ids
        assert str(gem_tid) in first.tender_ids
        assert str(hist_tid) in first.tender_ids
        assert len(first.tender_ids) == 3

        # 1. Both historical observations are 100% preserved untouched
        hist_rows = conn.execute(text("""
            SELECT observation_key, content_hash FROM source_observations
            WHERE source_key='aiims-jammu' AND content_hash IN ('hist-hash-1', 'hist-hash-2')
            ORDER BY content_hash
        """)).all()
        assert hist_rows == [(vent_url, "hist-hash-1"), (hist_mon_url, "hist-hash-2")]

        # 2. GEM/2026/B/8275287 was NOT duplicated — AIIMS Jammu ventilator observation linked directly to canonical GeM UUID
        assert conn.execute(text("SELECT count(*) FROM tenders WHERE title ILIKE '%ventilator%'")).scalar_one() == 1
        linked_tid = conn.execute(text("""
            SELECT tender_id FROM source_observations
            WHERE source_key='aiims-jammu' AND observation_key=:url AND content_hash <> 'hist-hash-1'
        """), {"url": vent_url}).scalar_one()
        assert linked_tid == gem_tid

        # 3. Brand-new AIIMS Jammu defibrillator tender enters strictly gated at review/unknown/unverified
        new_row = conn.execute(text("""
            SELECT review_state, procurement_status, deadline, deadline_verified, official_id
            FROM tenders WHERE source_key='aiims-jammu' AND official_id='GeM-Bidding-10299999.pdf'
        """)).one()
        assert new_row == ("review", "unknown", None, False, "GeM-Bidding-10299999.pdf")
        assert conn.execute(text("SELECT count(*) FROM active_tenders WHERE official_id='GeM-Bidding-10299999.pdf'")).scalar_one() == 0
