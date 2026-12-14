"""Phase 15 regression tests: endpoint-scoped CAPTCHA locking, 5 GeM buyer scopes, and watchlist expansion."""

from datetime import date, datetime
import json
from uuid import uuid4

import pytest

from critical_app import buyer_watchlist as bw
from critical_app import scans
from critical_app import scans_worker as worker
from critical_app.adapters import ADAPTERS, FetchError, FetchedPage, PageSpec, gem, nic_organisations, nic_portal
from tests.test_foundation import client, migrate, test_schema  # noqa: F401
from tests.test_gem import results, row


GEPNIC2X_LOGIN_SHELL = (
    '<script>var warName = "nggepnic_home_service/";</script>'
    '<form method="post" action="/nicgep/app" id="WebRightMenuLogin">'
    '<input type="text" name="UserName"><input type="password" name="Password">'
    '</form>'
)
GEPNIC2X_SESSION_EXPIRED = "<p>Your session in the client area has expired. Click here to Re-Login</p>"
GEPNIC2X_HOME_JSON = json.dumps({
    "latestTenders": {
        "isEnable": True,
        "latestTendersList": [
            {
                "tenderTitle": "1. Supply of ICU Ventilator for District Hospital",
                "referenceNo": "STATE/2026/VENT/01",
                "id": "ephemeralToken01",
                "closingDate": "20-Dec-2026 05:00 PM",
                "BidOpeningDate": "21-Dec-2026 11:00 AM",
            },
        ],
    },
    "latestCorregendum": {
        "isEnable": True,
        "latestCorregendumList": [],
    },
}).encode()


def _expire_gates():
    with scans.transaction() as conn:
        conn.execute("UPDATE scan_hosts SET next_allowed=now()-interval '1 second'")
        conn.execute("UPDATE scan_pages SET retry_at=now()-interval '1 second' WHERE retry_at IS NOT NULL")


def _seed_source(source_key: str):
    names = {
        "punjab-eproc": "Punjab eProcurement",
        "uttarakhand-etenders": "Uttarakhand eTenders",
        "hp-etenders": "Himachal Pradesh eTenders",
    }
    with scans.transaction() as conn:
        conn.execute(
            "INSERT INTO sources(key,name,url) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
            (source_key, names[source_key], nic_portal.PORTALS[source_key]),
        )


def _mock_gepnic2x(monkeypatch, *, home_error: FetchError | None = None):
    monkeypatch.setattr(nic_portal, "check_robots", lambda *_: None)
    monkeypatch.setattr(nic_organisations, "check_robots", lambda *_: None)

    def fake_get(url, **_):
        if "FrontEndListTendersbyDate" in url or "FrontEndTendersByOrganisation" in url:
            return GEPNIC2X_SESSION_EXPIRED.encode()
        if url.endswith(nic_portal.GEPNIC2X_TOKEN_PATH):
            return b"Server is up"
        if home_error is not None:
            raise home_error
        return GEPNIC2X_LOGIN_SHELL.encode()

    def fake_browser_fallback(*_, **__):
        if home_error is not None:
            raise home_error
        raise FetchError("BROWSER_UNAVAILABLE", "Mocked browser unavailable")

    monkeypatch.setattr(nic_portal, "public_get", fake_get)
    monkeypatch.setattr(nic_organisations, "public_get", fake_get)
    monkeypatch.setattr(nic_portal, "_fetch_nic_html_via_browser", fake_browser_fallback)
    monkeypatch.setattr(nic_portal, "gepnic2x_post_json", lambda *_, **__: GEPNIC2X_HOME_JSON)


# =============================================================================
# 1. Endpoint-Scoped CAPTCHA Locking (Sections 4 & 11)
# =============================================================================


@pytest.mark.parametrize(
    ("source_key", "host"),
    [
        ("punjab-eproc", "eproc.punjab.gov.in"),
        ("uttarakhand-etenders", "uktenders.gov.in"),
    ],
)
def test_endpoint_scoped_captcha_holds_search_pages_while_latest_home_runs_cleanly(
    test_schema, monkeypatch, source_key, host
):
    migrate()
    _seed_source(source_key)
    _mock_gepnic2x(monkeypatch)

    adapter = ADAPTERS[source_key]
    home = adapter.plan()[0]
    day = datetime.now(nic_portal.IST).date().isoformat()
    closing = nic_portal.closing_page(source_key, day, 1)
    org_page = adapter.plan_deep()[0]
    assert home.key == "latest-home"

    # Scan 1: search page fails with CAPTCHA_REQUIRED BEFORE latest-home runs.
    # latest-home must NOT be deferred or pre-failed; search/org pages ARE held and create scan_assistance.
    with scans.transaction() as conn:
        scan1 = scans.start_scan(conn, mode="comprehensive", page_plan={source_key: [closing, org_page, home]})
        # Force closing-today to be claimed first by temporarily holding latest-home as lower priority via page_number
        # Note: closing has number=2, org_page=200, home=1, so run closing first via paused/reordered or sequential:
        conn.execute(
            "UPDATE scan_pages SET status='paused' WHERE scan_id=%s AND page_key='latest-home'",
            (scan1,),
        )

    # Worker processes closing-today -> hits CAPTCHA_REQUIRED -> creates scan_assistance & defers org_page,
    # while leaving latest-home intact (NOT deferred, NOT blocked!).
    assert worker.process_one(uuid4()) is True
    with scans.transaction() as conn:
        pages1 = {
            r[0]: (r[1], r[2], r[3])
            for r in conn.execute(
                "SELECT page_key, status, error_code, attempts FROM scan_pages WHERE scan_id=%s", (scan1,)
            ).fetchall()
        }
        assert pages1[closing.key] == ("failed", "CAPTCHA_REQUIRED", 1)
        assert pages1[org_page.key] == ("deferred", None, 0)
        assert pages1["latest-home"] == ("paused", None, 0)
        tasks = scans.assistance_tasks(conn)["tasks"]
        assert len(tasks) == 1
        assert tasks[0]["source_key"] == source_key
        assert tasks[0]["page_key"] == closing.key
        assert tasks[0]["status"] == "open"
        # Resume latest-home on the same host despite host having search CAPTCHA_REQUIRED!
        snap = scans.read_scan(conn, scan1)["scan"]
        src_view = next(s for s in snap["sources"] if s["key"] == source_key)
        home_view = next(p for p in src_view["pages"] if p["key"] == "latest-home")
        org_view = next(p for p in src_view["pages"] if p["key"] == org_page.key)
        assert home_view["can_continue"] is True
        assert home_view["block_code"] is None
        assert org_view["can_continue"] is False
        assert org_view["block_code"] == "CAPTCHA_REQUIRED"
        scans.scan_action(conn, scan1, "resume_source", source_key)

    _expire_gates()
    assert worker.process_one(uuid4()) is True
    assert worker.process_one(uuid4()) is False
    with scans.transaction() as conn:
        pages1_after = {
            r[0]: (r[1], r[2], r[3])
            for r in conn.execute(
                "SELECT page_key, status, error_code, attempts FROM scan_pages WHERE scan_id=%s", (scan1,)
            ).fetchall()
        }
        assert pages1_after["latest-home"] == ("completed", None, 1)
        assert pages1_after[closing.key] == ("failed", "CAPTCHA_REQUIRED", 1)
        assert pages1_after[org_page.key] == ("deferred", None, 0)

    # Scan 2 (quick scan): latest-home is NOT pre-failed even though host recorded search CAPTCHA_REQUIRED!
    _expire_gates()
    with scans.transaction() as conn:
        scan2 = scans.start_scan(conn, mode="quick", page_plan={source_key: [home]})
        row2 = conn.execute(
            "SELECT status, error_code, attempts FROM scan_pages WHERE scan_id=%s AND page_key='latest-home'",
            (scan2,),
        ).fetchone()
        assert row2 == ("pending", None, 0)
    assert worker.process_one(uuid4()) is True
    _expire_gates()
    with scans.transaction() as conn:
        snap2 = scans.read_scan(conn, scan2)["scan"]
        assert snap2["status"] == "completed"
        src2 = next(s for s in snap2["sources"] if s["key"] == source_key)
        assert src2["status"] == "completed"
        assert src2["pages_completed"] == 1
        # Public homepage quick rescan remains allowed when only search pages hit CAPTCHA.
        assert src2["can_rescan"] is True

    # Scan 3 (comprehensive scan): latest-home runs cleanly while search/org pages stay pre-held (attempts=0).
    _expire_gates()
    with scans.transaction() as conn:
        scan3 = scans.start_scan(conn, mode="comprehensive", page_plan={source_key: [home, closing, org_page]})
        pages3_init = {
            r[0]: (r[1], r[2], r[3])
            for r in conn.execute(
                "SELECT page_key, status, error_code, attempts FROM scan_pages WHERE scan_id=%s", (scan3,)
            ).fetchall()
        }
        assert pages3_init["latest-home"] == ("pending", None, 0)
        assert pages3_init[closing.key] == ("failed", "CAPTCHA_REQUIRED", 0)
        assert pages3_init[org_page.key] == ("failed", "CAPTCHA_REQUIRED", 0)
    assert worker.process_one(uuid4()) is True
    assert worker.process_one(uuid4()) is False
    with scans.transaction() as conn:
        snap3 = scans.read_scan(conn, scan3)["scan"]
        src3 = next(s for s in snap3["sources"] if s["key"] == source_key)
        assert src3["pages_completed"] == 1
        assert src3["pages_remaining"] == 2
        assert src3["status"] == "blocked_captcha"
        # No duplicate scan_assistance tasks created for pre-held search pages.
        assert len(scans.assistance_tasks(conn)["tasks"]) == 1


def test_latest_home_not_deferred_when_pending_during_search_captcha(test_schema, monkeypatch):
    """If closing-today fails with CAPTCHA while latest-home is pending, latest-home still executes."""
    migrate()
    _seed_source("punjab-eproc")
    _mock_gepnic2x(monkeypatch)

    adapter = ADAPTERS["punjab-eproc"]
    home = adapter.plan()[0]
    day = datetime.now(nic_portal.IST).date().isoformat()
    closing = nic_portal.closing_page("punjab-eproc", day, 1)
    org_page = adapter.plan_deep()[0]

    with scans.transaction() as conn:
        scan_id = scans.start_scan(conn, mode="comprehensive", page_plan={"punjab-eproc": [home, closing, org_page]})
        # Simulate closing-today claimed directly while latest-home and org_page are still pending.
        token = uuid4()
        conn.execute(
            """UPDATE scan_pages SET status='running', lease_token=%s, lease_until=clock_timestamp()+interval '60 seconds',
                   attempts=1, first_attempt=clock_timestamp(), last_attempt=clock_timestamp()
               WHERE scan_id=%s AND page_key=%s""",
            (token, scan_id, closing.key),
        )
        conn.execute(
            "UPDATE scan_hosts SET lease_token=%s, lease_until=clock_timestamp()+interval '60 seconds' WHERE host='eproc.punjab.gov.in'",
            (token,),
        )
        conn.execute("UPDATE scans SET status='running' WHERE id=%s", (scan_id,))

    claim = worker.Claim(scan_id, "punjab-eproc", closing.key, closing.number, closing.url, "eproc.punjab.gov.in", token, 1)
    assert worker.fail_page(claim, "CAPTCHA_REQUIRED", "GePNIC 2X search requires CAPTCHA.") is True

    with scans.transaction() as conn:
        statuses = dict(
            conn.execute("SELECT page_key, status FROM scan_pages WHERE scan_id=%s", (scan_id,)).fetchall()
        )
        assert statuses[closing.key] == "failed"
        assert statuses[org_page.key] == "deferred"
        assert statuses["latest-home"] == "pending"

    _expire_gates()
    assert worker.process_one(uuid4()) is True
    with scans.transaction() as conn:
        statuses = dict(
            conn.execute("SELECT page_key, status FROM scan_pages WHERE scan_id=%s", (scan_id,)).fetchall()
        )
        assert statuses["latest-home"] == "completed"


@pytest.mark.parametrize("block_code", ["ACCESS_DENIED", "ROBOTS_DISALLOWED", "AUTH_REQUIRED"])
def test_genuine_host_wide_blocks_still_block_latest_home_and_escalate_captcha(test_schema, monkeypatch, block_code):
    migrate()
    source_key = "hp-etenders" if block_code == "AUTH_REQUIRED" else "punjab-eproc"
    host = "hptenders.gov.in" if source_key == "hp-etenders" else "eproc.punjab.gov.in"
    _seed_source(source_key)

    adapter = ADAPTERS[source_key]
    home = adapter.plan()[0]
    day = datetime.now(nic_portal.IST).date().isoformat()
    closing = nic_portal.closing_page(source_key, day, 1)

    # First record a search CAPTCHA_REQUIRED on the host.
    with scans.transaction() as conn:
        conn.execute("INSERT INTO scan_hosts(host, block_code) VALUES (%s, 'CAPTCHA_REQUIRED')", (host,))
        scan1 = scans.start_scan(conn, mode="quick", page_plan={source_key: [home]})
        # latest-home starts pending despite search CAPTCHA.
        assert conn.execute(
            "SELECT status FROM scan_pages WHERE scan_id=%s AND page_key='latest-home'", (scan1,)
        ).fetchone() == ("pending",)

    # Now latest-home encounters a genuine host-wide block -> escalates scan_hosts.block_code!
    _mock_gepnic2x(monkeypatch, home_error=FetchError(block_code, f"Host-wide {block_code}.", http_status=403))
    assert worker.process_one(uuid4()) is True

    with scans.transaction() as conn:
        assert conn.execute("SELECT block_code FROM scan_hosts WHERE host=%s", (host,)).fetchone() == (block_code,)
        # Any subsequent scan MUST pre-fail latest-home AND closing-today with the host-wide block.
        scan2 = scans.start_scan(conn, mode="comprehensive", page_plan={source_key: [home, closing]})
        rows2 = {
            r[0]: (r[1], r[2], r[3])
            for r in conn.execute(
                "SELECT page_key, status, error_code, attempts FROM scan_pages WHERE scan_id=%s", (scan2,)
            ).fetchall()
        }
        assert rows2["latest-home"] == ("failed", block_code, 0)
        assert rows2[closing.key] == ("failed", block_code, 0)
        snap2 = scans.read_scan(conn, scan2)["scan"]
        src2 = next(s for s in snap2["sources"] if s["key"] == source_key)
        assert src2["can_rescan"] is False
        assert src2["can_resume"] is False


def test_latest_home_itself_hitting_captcha_blocks_subsequent_latest_home_runs(test_schema, monkeypatch):
    migrate()
    _seed_source("punjab-eproc")
    _mock_gepnic2x(monkeypatch, home_error=FetchError("CAPTCHA_REQUIRED", "Homepage itself challenged with CAPTCHA."))

    adapter = ADAPTERS["punjab-eproc"]
    home = adapter.plan()[0]

    with scans.transaction() as conn:
        scan1 = scans.start_scan(conn, mode="quick", page_plan={"punjab-eproc": [home]})
    assert worker.process_one(uuid4()) is True

    with scans.transaction() as conn:
        tasks = scans.assistance_tasks(conn)["tasks"]
        assert len(tasks) == 1
        assert tasks[0]["page_key"] == "latest-home"
        scan2 = scans.start_scan(conn, mode="quick", page_plan={"punjab-eproc": [home]})
        row2 = conn.execute(
            "SELECT status, error_code, attempts FROM scan_pages WHERE scan_id=%s AND page_key='latest-home'",
            (scan2,),
        ).fetchone()
        assert row2 == ("failed", "CAPTCHA_REQUIRED", 0)
        snap2 = scans.read_scan(conn, scan2)["scan"]
        src2 = next(s for s in snap2["sources"] if s["key"] == "punjab-eproc")
        assert src2["status"] == "blocked_captcha"
        assert src2["can_rescan"] is False


def test_rate_limit_still_enforced_on_latest_home_with_search_captcha(test_schema, monkeypatch):
    migrate()
    _seed_source("uttarakhand-etenders")
    _mock_gepnic2x(monkeypatch)

    adapter = ADAPTERS["uttarakhand-etenders"]
    home = adapter.plan()[0]

    with scans.transaction() as conn:
        conn.execute(
            """INSERT INTO scan_hosts(host, block_code, next_allowed)
               VALUES ('uktenders.gov.in', 'CAPTCHA_REQUIRED', clock_timestamp() + interval '10 minutes')"""
        )
        scan_id = scans.start_scan(conn, mode="quick", page_plan={"uttarakhand-etenders": [home]})
        assert conn.execute(
            "SELECT status FROM scan_pages WHERE scan_id=%s AND page_key='latest-home'", (scan_id,)
        ).fetchone() == ("pending",)

    # Worker MUST respect next_allowed cooldown even though latest-home is not CAPTCHA-blocked.
    assert worker.claim_page(uuid4()) is None
    _expire_gates()
    assert worker.process_one(uuid4()) is True
    with scans.transaction() as conn:
        assert conn.execute(
            "SELECT status FROM scan_pages WHERE scan_id=%s AND page_key='latest-home'", (scan_id,)
        ).fetchone() == ("completed",)


# =============================================================================
# 2. Five Dedicated GeM Buyer Discovery Scopes (Section 5)
# =============================================================================


def test_five_new_gem_buyer_scopes_preserve_existing_ordinals_and_round_trip():
    adapter = gem.GeMAdapter()

    # Preserve all prior 46 DEEP_SEARCH_TERMS ordinals (1..46) and append 5 new ones at 47..51 (< 100).
    assert gem.GeMAdapter.query_numbers["gem-ventilators"] == 1
    assert gem.GeMAdapter.query_numbers["gem-icu-equipment"] == 19
    assert gem.GeMAdapter.query_numbers["gem-buyer-aiims-bathinda"] == 32
    assert gem.GeMAdapter.query_numbers["gem-buyer-afms"] == 46
    assert gem.GeMAdapter.query_numbers["gem-buyer-pilbs-mohali"] == 47
    assert gem.GeMAdapter.query_numbers["gem-buyer-bbmb-nangal"] == 48
    assert gem.GeMAdapter.query_numbers["gem-buyer-mamc-agroha"] == 49
    assert gem.GeMAdapter.query_numbers["gem-buyer-gmc-srinagar-garhwal"] == 50
    assert gem.GeMAdapter.query_numbers["gem-buyer-northern-railway-firozpur"] == 51
    assert 51 <= len(gem.DEEP_SEARCH_TERMS) < 100

    # Preserve all prior 80 REGIONAL_QUERIES indices (1..80) and append 5 new ones at 81..85 (< 100).
    assert gem.REGIONAL_BY_KEY["icu-ventilators-v2"][0] == 1
    assert gem.REGIONAL_BY_KEY["multipara-high-end-alt"][0] == 39
    assert gem.REGIONAL_BY_KEY["buyer-gmc-amritsar"][0] == 80
    assert gem.REGIONAL_BY_KEY["buyer-pilbs-mohali"][0] == 81
    assert gem.REGIONAL_BY_KEY["buyer-bbmb-nangal"][0] == 82
    assert gem.REGIONAL_BY_KEY["buyer-mamc-agroha"][0] == 83
    assert gem.REGIONAL_BY_KEY["buyer-gmc-srinagar-garhwal"][0] == 84
    assert gem.REGIONAL_BY_KEY["buyer-northern-railway-firozpur"][0] == 85
    assert 85 <= len(gem.REGIONAL_QUERIES) < gem.REGIONAL_QUERY_STRIDE

    # All 5 new scopes map to valid watchlist buyers and buyer_watchlist discovery layer.
    new_pairs = [
        ("gem-buyer-pilbs-mohali", "buyer-pilbs-mohali", "pilbs-mohali"),
        ("gem-buyer-bbmb-nangal", "buyer-bbmb-nangal", "bbmb-nangal"),
        ("gem-buyer-mamc-agroha", "buyer-mamc-agroha", "mamc-agroha"),
        ("gem-buyer-gmc-srinagar-garhwal", "buyer-gmc-srinagar-garhwal", "gmc-srinagar-garhwal"),
        ("gem-buyer-northern-railway-firozpur", "buyer-northern-railway-firozpur", "northern-railway-firozpur"),
    ]
    start = date(2026, 12, 7)
    comp_pages = {p.key.split(":")[1]: p for p in adapter.plan_comprehensive(start)}
    deep_pages = {p.key.split(":")[1]: p for p in adapter.plan_deep()}
    assert len({p.number for p in comp_pages.values()}) == len(comp_pages)

    for deep_key, reg_key, buyer_key in new_pairs:
        assert buyer_key in bw.WATCHLIST_BY_KEY
        assert gem.BUYER_ANCHORED_DEEP_KEYS[deep_key] == buyer_key
        assert gem.deep_query_discovery_layer(deep_key) == "buyer_watchlist"
        assert gem.REGIONAL_WATCHLIST_KEYS[reg_key] == buyer_key
        _, q = gem.REGIONAL_BY_KEY[reg_key]
        assert q.form == "buyer-keyword"
        assert gem.regional_query_discovery_layer(q) == "buyer_watchlist"
        assert deep_key in deep_pages and adapter.accepts_page(deep_pages[deep_key])
        reg_page = comp_pages[f"regional-{reg_key}"]
        assert reg_page.url == gem.LISTING
        assert adapter.accepts_page(reg_page)
        assert adapter.regional_position(reg_page)[0] == q


def test_bbmb_nangal_excludes_non_medical_power_bids_and_keeps_hospital_equipment():
    body = results([
        # 1. Live-style BBMB ventilator bid (with GeM's real 'Managemet' typo) -> captured!
        row(
            b_id=[101001],
            b_bid_number=["GEM/2026/B/8216457"],
            b_category_name=["ICU Ventilator (V2)"],
            ba_official_details_minName=["Ministry of Power"],
            ba_official_details_deptName=["Bhakra Beas Managemet Board"],
        ),
        # 2. Non-medical BBMB power/engineering bid -> excluded!
        row(
            b_id=[101002],
            b_bid_number=["GEM/2026/B/8262491"],
            b_category_name=["General Purpose Battery Chargers, Stationary Valve Regulated Lead Acid Batteries (V3)"],
            ba_official_details_minName=["Ministry of Power"],
            ba_official_details_deptName=["Bhakra Beas Managemet Board"],
        ),
        # 3. Opaque BBMB Custom Bid for Goods / BOQ with NO hospital/medical cue -> strictly excluded!
        row(
            b_id=[101003],
            b_bid_number=["GEM/2026/B/8331737"],
            b_category_name=["Custom Bid for Goods"],
            bbt_title=["BOQ-12"],
            bd_details_is_boq=[True],
            ba_official_details_minName=["Ministry of Power"],
            ba_official_details_deptName=["Bhakra Beas Managemet Board"],
        ),
        # 4. Opaque BBMB Hospital BOQ with explicit hospital mention -> captured as unconfirmed medical candidate!
        row(
            b_id=[101004],
            b_bid_number=["GEM/2026/B/8331999"],
            b_category_name=["Custom Bid for Goods"],
            bbt_title=["BOQ-04"],
            bd_details_is_boq=[True],
            ba_official_details_minName=["Ministry of Power"],
            ba_official_details_deptName=["Bhakra Beas Management Board"],
            ba_official_details_orgName=["BBMB Hospital Nangal Township"],
        ),
        # 5. Unrelated Ministry of Power PSU (NTPC) -> must NEVER anchor onto bbmb-nangal!
        row(
            b_id=[101005],
            b_bid_number=["GEM/2026/B/8332000"],
            b_category_name=["Custom Bid for Goods"],
            bbt_title=["BOQ-99"],
            bd_details_is_boq=[True],
            ba_official_details_minName=["Ministry of Power"],
            ba_official_details_deptName=["NTPC Limited"],
        ),
    ])
    notices, _ = gem.parse_result_page(
        body,
        1,
        discovery_layer="buyer_watchlist",
        query_key="buyer-bbmb-nangal",
        anchor_buyer_key="bbmb-nangal",
        anchor_query_value="Bhakra Beas",
    )
    vent, power_batt, opaque_power, opaque_hosp, ntpc = notices
    assert vent["categories"] == ["VENTILATORS"]
    assert vent["watchlist_match"]["buyer_key"] == "bbmb-nangal"
    assert power_batt["categories"] == [] and not power_batt.get("potential_medical")
    assert opaque_power["categories"] == [] and not opaque_power.get("potential_medical")
    assert opaque_hosp["categories"] == [] and opaque_hosp["potential_medical"] is True
    assert opaque_hosp["candidate_reason"] == "buyer_watchlist_generic_boq"
    assert ntpc["categories"] == [] and not ntpc.get("potential_medical") and "watchlist_match" not in ntpc


def test_gmc_srinagar_garhwal_strictly_disambiguates_from_srinagar_jk_and_non_medical_uk():
    # Direct watchlist disambiguation (including HNB Base Hospital & 'Vir' spelling variant)
    for uk_text in (
        "GMC Srinagar Garhwal",
        "HNB Base Hospital Srinagar Garhwal",
        "H.N.B. Base Hospital",
        "Hemwati Nandan Bahuguna Base Hospital Srinagar",
        "Principal Vir Chandra Singh Garhwali Institute of Medical Science and Research",
    ):
        m = bw.match_watchlist_buyer(uk_text)
        assert m is not None and m["buyer_key"] == "gmc-srinagar-garhwal" and m["region_group"] == "uttarakhand"

    for jk_text, expected in (
        ("Government Medical College Srinagar, Jammu and Kashmir", "gmc-srinagar"),
        ("SMHS Hospital Srinagar", "gmc-srinagar"),
        ("Sher-i-Kashmir Institute of Medical Sciences Srinagar", "skims-soura"),
    ):
        m = bw.match_watchlist_buyer(jk_text)
        assert m is not None and m["buyer_key"] == expected and m["region_group"] == "jammu-and-kashmir"

    # Inside GeM buyer-gmc-srinagar-garhwal query parsing:
    body = results([
        # 1. Genuine HNB Base Hospital / GMC Srinagar Garhwal bid
        row(
            b_id=[201001],
            b_bid_number=["GEM/2026/B/9201001"],
            b_category_name=["Custom Bid for Goods"],
            bbt_title=["BOQ-02"],
            bd_details_is_boq=[True],
            ba_official_details_deptName=["Department of Medical Education, Uttarakhand"],
            ba_official_details_orgName=["HNB Base Hospital Srinagar Garhwal"],
        ),
        # 2. Srinagar J&K bid returned by full-text search -> MUST match gmc-srinagar (J&K), NEVER Uttarakhand!
        row(
            b_id=[201002],
            b_bid_number=["GEM/2026/B/9201002"],
            b_category_name=["Multiparameter Patient Monitor"],
            ba_official_details_deptName=["Health and Medical Education Department Jammu and Kashmir"],
            ba_official_details_orgName=["Government Medical College Srinagar"],
        ),
        # 3. Non-medical Uttarakhand Irrigation bid -> must NOT anchor onto gmc-srinagar-garhwal!
        row(
            b_id=[201003],
            b_bid_number=["GEM/2026/B/9201003"],
            b_category_name=["Custom Bid for Goods"],
            bbt_title=["BOQ-09"],
            bd_details_is_boq=[True],
            ba_official_details_deptName=["Government of Uttarakhand"],
            ba_official_details_orgName=["Irrigation Department Garhwal Division"],
        ),
    ])
    notices, _ = gem.parse_result_page(
        body,
        1,
        discovery_layer="buyer_watchlist",
        query_key="buyer-gmc-srinagar-garhwal",
        anchor_buyer_key="gmc-srinagar-garhwal",
        anchor_query_value="Garhwal",
    )
    uk_hnb, jk_gmc, uk_irrig = notices
    assert uk_hnb["watchlist_match"]["buyer_key"] == "gmc-srinagar-garhwal"
    assert uk_hnb["potential_medical"] is True
    assert jk_gmc["watchlist_match"]["buyer_key"] == "gmc-srinagar"
    assert jk_gmc["watchlist_match"]["region_group"] == "jammu-and-kashmir"
    assert "watchlist_match" not in uk_irrig and not uk_irrig.get("potential_medical")


def test_northern_railway_firozpur_aliases_and_non_medical_exclusion():
    for alias in (
        "Northern Railway Firozpur",
        "Northern Railway Ferozepur",
        "Divisional Railway Hospital Firozpur",
        "Divisional Railway Hospital Ferozepur",
        "Firozpur Railway Hospital",
        "Ferozepur Railway Hospital",
        "Northern Railway Divisional Hospital, Ferozepur",
    ):
        m = bw.match_watchlist_buyer(alias)
        assert m is not None
        assert m["buyer_key"] == "northern-railway-firozpur"
        assert m["region_group"] == "punjab"
        assert m["known_delivery_regions"] == ["punjab"]
        assert m["verifies_delivery"] is False

    body = results([
        # 1. Medical equipment bid from Northern Railway Ferozepur -> captured & upgraded to regional buyer!
        row(
            b_id=[301001],
            b_bid_number=["GEM/2026/B/9301001"],
            b_category_name=["Biphasic Defibrillator"],
            bbt_title=["Supply for Divisional Railway Hospital Ferozepur"],
            ba_official_details_minName=["Ministry of Railways"],
            ba_official_details_deptName=["Indian Railways"],
        ),
        # 2. Non-medical railway platform truck -> excluded!
        row(
            b_id=[301002],
            b_bid_number=["GEM/2026/B/8294889"],
            b_category_name=["Industrial Platform Truck"],
            ba_official_details_minName=["Ministry of Railways"],
            ba_official_details_deptName=["Indian Railways"],
        ),
        # 3. Opaque non-medical Indian Railways BOQ -> strictly excluded!
        row(
            b_id=[301003],
            b_bid_number=["GEM/2026/B/9301003"],
            b_category_name=["Custom Bid for Goods"],
            bbt_title=["BOQ-07"],
            bd_details_is_boq=[True],
            ba_official_details_minName=["Ministry of Railways"],
            ba_official_details_deptName=["Indian Railways"],
        ),
    ])
    notices, _ = gem.parse_result_page(
        body,
        1,
        discovery_layer="buyer_watchlist",
        query_key="buyer-northern-railway-firozpur",
        anchor_buyer_key="northern-railway-firozpur",
        anchor_query_value="Ferozepur",
    )
    med, truck, opaque_rail = notices
    assert med["categories"] == ["DEFIBRILLATORS"]
    assert med["watchlist_match"]["buyer_key"] == "northern-railway-firozpur"
    assert truck["categories"] == [] and not truck.get("potential_medical")
    assert opaque_rail["categories"] == [] and not opaque_rail.get("potential_medical")


# =============================================================================
# 3. Evidence-Backed Buyer Watchlist Audit & Expansion (Section 6)
# =============================================================================


def test_evidence_backed_watchlist_expansion_and_zero_false_positives():
    samples = [
        # Punjab
        ("PILBS SAS Nagar", "pilbs-mohali", "punjab"),
        ("EMPLOYEE STATE INSURANCE HOSPITAL SECTOR 73 MOHALI", "esic-mohali", "punjab"),
        ("Military Hospital Jalandhar", "mh-punjab", "punjab"),
        ("Civil Hospital Ludhiana", "punjab-civil-district-hospitals", "punjab"),
        # Chandigarh
        ("ESIC Model Hospital Ram Darbar", "esic-chandigarh", "chandigarh"),
        # Haryana
        ("Government Medical College Narnaul", "gmc-narnaul", "haryana"),
        ("National Health Mission Haryana", "nhm-haryana", "haryana"),
        ("Pandit Deen Dayal Upadhayaya University of Health Sciences, Karnal", "pduhs-karnal", "haryana"),
        ("Military Hospital Hisar", "mh-haryana", "haryana"),
        ("Directorate General of Health Services Haryana", "haryana-dghs-civil-hospitals", "haryana"),
        ("Civil Hospital Panchkula", "haryana-dghs-civil-hospitals", "haryana"),
        # J&K
        ("Government Medical College Kathua", "gmc-kathua", "jammu-and-kashmir"),
        ("Government Medical College Rajauri", "gmc-rajouri", "jammu-and-kashmir"),
        ("GMC Anantnag", "gmc-anantnag", "jammu-and-kashmir"),
        ("Government Medical College and Associated Hospital Baramulla", "gmc-baramulla", "jammu-and-kashmir"),
        ("GMC Doda", "gmc-doda", "jammu-and-kashmir"),
        ("GMC Handwara", "gmc-handwara", "jammu-and-kashmir"),
        ("GMC Udhampur", "gmc-udhampur", "jammu-and-kashmir"),
        ("All India Institute of Medical Sciences Awantipora", "aiims-awantipora", "jammu-and-kashmir"),
        ("Directorate of Health Services Kashmir", "dhs-jk", "jammu-and-kashmir"),
        # Live GeM PDF pipe-delimited AIIMS buyer lines
        (
            "All India Institute Of Medical Sciences (aiims) | Department Of Health And Family Welfare | Bilaspur Himachal Pradesh",
            "aiims-bilaspur",
            "himachal-pradesh",
        ),
        (
            "All India Institute Of Medical Sciences (aiims) | Department Of Health And Family Welfare | Jammu",
            "aiims-vijaypur-jammu",
            "jammu-and-kashmir",
        ),
        # Himachal Pradesh
        ("National Health Mission Himachal Pradesh", "nhm-himachal", "himachal-pradesh"),
        ("Directorate of Health Services Himachal Pradesh", "himachal-health-dmer", "himachal-pradesh"),
        ("Regional Hospital Solan", "himachal-regional-district-hospitals", "himachal-pradesh"),
        ("Zonal Hospital Mandi", "himachal-regional-district-hospitals", "himachal-pradesh"),
        # Uttarakhand
        ("Soban Singh Jeena Government Institute of Medical Science and Research Almora", "gmc-almora", "uttarakhand"),
        ("Hemwati Nandan Bahuguna Uttarakhand Medical Education University", "hnbumu", "uttarakhand"),
        ("Government Medical College Haridwar", "gmc-haridwar", "uttarakhand"),
        ("Government Medical College Rudrapur", "gmc-rudrapur", "uttarakhand"),
        ("Government Medical College Pithoragarh", "gmc-pithoragarh", "uttarakhand"),
        ("Base Hospital Kotdwar", "uttarakhand-base-district-hospitals", "uttarakhand"),
        ("Coronation Hospital Dehradun", "uttarakhand-base-district-hospitals", "uttarakhand"),
        # National medical procurement agencies observed in codebase/DB
        ("Hospital Services Consultancy Corporation (i) Limited (hscc)", "hscc", "national"),
        ("Indian Council of Medical Research", "icmr", "national"),
        ("Central Medical Services Society", "cmss", "national"),
    ]
    for text_sample, expected_key, expected_region in samples:
        m = bw.match_watchlist_buyer(text_sample)
        assert m is not None, f"Expected match for {text_sample!r}"
        assert m["buyer_key"] == expected_key, f"{text_sample!r} matched {m['buyer_key']!r} != {expected_key!r}"
        assert m["region_group"] == expected_region
        assert m["verifies_delivery"] is False

    # Pan-India Northern Railway outside Punjab/Haryana falls back to umbrella IREPS (never Firozpur/Ambala).
    lucknow_nr = bw.match_watchlist_buyer("Northern Railway Lucknow Division")
    assert lucknow_nr is not None and lucknow_nr["buyer_key"] == "indian-railways-ireps"
    assert lucknow_nr["delivery_scope"] == "pan_india"

    # Outside-region civil/district hospitals and non-target agencies must NEVER falsely match.
    for negative in (
        "Civil Hospital Amdavad",
        "Civil Hospital Jaipur",
        "District Hospital Lucknow",
        "Military Hospital Pune",
        "AIIMS Patna",
        "AIIMS Majra Rewari",
    ):
        assert bw.match_watchlist_buyer(negative) is None, f"Unexpected match for {negative!r}"
