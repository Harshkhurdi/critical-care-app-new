from email.message import Message
from hashlib import sha256
from http.client import RemoteDisconnected
from io import BytesIO
import json
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs
from urllib.request import Request

import pytest

from critical_app import auto_verify as worker
from critical_app import reverse_auction as auction
from critical_app.adapters import gem, gem_global as global_bids, gem_public_status as status, public_http
from critical_app.adapters.types import FetchError
from critical_app.auto_verify_evidence import persist_document
from critical_app.database import database_engine
from critical_app.document_extract import PARSER_VERSION
from tests.test_auto_verify import BID, REF, pdf, seed
from tests.test_foundation import migrate, test_schema
from .test_gem import results, row


GLOBAL = "GEM/2026/B/7942368"
AUCTION = "GEM/2026/R/775309"
PARENT = "GEM/2026/B/7966330"
CANCELLED = "GEM/2026/B/7610104"


def global_row(**changes):
    data = row(b_id=[9784325], b_bid_number=[GLOBAL], b_bid_type=[1], b_is_inactive=[0], b_status=[1],
               qtr_dir=["AugQ326"], b_is_new_upload=[3], ba_is_global_tendering=[1],
               final_start_date_sort=["2026-09-24T11:18:39Z"], final_end_date_sort=["2026-12-03T15:00:00Z"])
    return {**data, **changes}


def auction_row(**changes):
    data = row(b_id=[10202852], b_id_parent=[9812144], b_bid_number=[AUCTION], b_bid_number_parent=[PARENT],
               b_bid_type=[2], b_eval_type=[0], ba_is_single_packet=[0], b_status=[1],
               b_is_inactive=[0], b_buyer_status=[2],
               final_start_date_sort=["2026-11-24T11:00:00Z"], final_end_date_sort=["2026-11-25T12:19:43Z"])
    return {**data, **changes}


def result_html():
    return (f'<div id="collapseOne"><div><p><a href="/showradocumentPdf/10202852">'
            f'RA Number: <span><b>{AUCTION}</b></span></a></p>'
            '<p><strong>RA Status:</strong> <span>Active</span></p>'
            '<p><strong>RA Start Date / Time:</strong> <span>24-11-2026 11:00:00</span></p>'
            '<p><strong>RA End Date / Time:</strong> <span>25-11-2026 12:19:43</span></p></div></div>')


def test_global_exact_card_keeps_printed_indian_clock_and_has_no_legal_clearance(monkeypatch):
    blob = results([global_row()]).encode()
    monkeypatch.setattr(global_bids, "submit", lambda number, *, reference: blob)
    notices, digest = global_bids.check_ongoing(GLOBAL)
    notice, = notices
    assert notice["url"] == global_bids.ORIGIN + "/showbidDocument/9784325/AugQ326/3"
    fields = {entry["field"]: entry["value"] for entry in notice["legal_evidence"]}
    assert fields == {"gte_listing_status": "Ongoing Bids", "gte_listed_start": "2026-09-24 11:18 IST",
                      "gte_listed_end": "2026-12-03 15:00 IST"}
    assert digest == sha256(blob).hexdigest()
    assert all(entry["url"] == global_bids.LISTING and entry["digest"] == digest for entry in notice["legal_evidence"])


@pytest.mark.parametrize("data", [
    [global_row(ba_is_global_tendering=[0])], [global_row(b_status=[3])], [global_row(b_bid_number=[GLOBAL, PARENT])],
    [global_row(b_bid_number=[PARENT])], [global_row(), global_row()], [global_row(b_is_inactive=[1])],
    [global_row(qtr_dir=["AugQ326", "NovQ426"])], [global_row(final_end_date_sort=["2026-09-20T15:00:00Z"])],
])
def test_global_wrong_identity_status_or_window_cannot_create_evidence(monkeypatch, data):
    monkeypatch.setattr(global_bids, "submit", lambda *args, **kwargs: results(data).encode())
    assert global_bids.check_ongoing(GLOBAL)[0] == []


def test_exact_search_stops_on_unoffered_filter_before_post(monkeypatch):
    monkeypatch.setattr(gem, "check_robots", lambda *args: None)
    monkeypatch.setattr(gem, "public_search_session", lambda: (object(), {}, "<p>GeM</p>", "token"))
    monkeypatch.setattr(gem, "request_body", lambda *args, **kwargs: pytest.fail("Unverified form submitted"))
    with pytest.raises(FetchError, match="exact search"):
        status.check_cancellation(CANCELLED)


def test_public_cancellation_requires_unique_cancelled_card_and_never_sets_a_successor(monkeypatch):
    data = row(b_bid_number=[CANCELLED], b_bid_type=[1], b_status=[3], b_id=[9407843])
    monkeypatch.setattr(status, "standard_row", lambda *args: (data, "b"*64))
    notices, _ = status.check_cancellation(CANCELLED)
    notice, = notices
    assert notice["url"] == gem.ORIGIN + "/showbidDocument/9407843"
    assert [(item["field"], item["value"]) for item in notice["legal_evidence"]] == [
        ("gem_cancelled_status", "Bid Cancelled")]
    data["b_status"] = [1]
    assert status.check_cancellation(CANCELLED)[0] == []
    with pytest.raises(FetchError):
        status.check_cancellation("A similar second call")


def test_public_form_only_submits_exact_reviewed_filters(monkeypatch):
    payload = status.search_payload(reference=CANCELLED, mode="cancelled_bids")
    captured = {}

    def capture(opener, request, allowed, *, empty_404):
        captured.update(url=request.full_url, fields=parse_qs(request.data.decode(), keep_blank_values=True),
                        referer=request.get_header("Referer"), empty_404=empty_404)
        return b"body"

    monkeypatch.setattr(gem, "request_body", capture)
    status.post_form(object(), {}, gem.LISTING, gem.SEARCH, gem.ORIGIN, gem.CSRF_FIELD, "test", payload)
    assert captured["url"] == gem.SEARCH and captured["referer"] == gem.LISTING
    submitted = json.loads(captured["fields"]["payload"][0])
    assert submitted["param"] == {"searchBid": CANCELLED, "searchType": "exact"}
    assert submitted["filter"]["bidStatusType"] == "cancelled_bids"
    assert submitted["filter"]["sort"] == "Bid-Start-Date-Latest"
    assert "page" not in submitted
    assert captured["empty_404"] is gem.is_empty_advanced_result


def test_auction_card_result_and_parent_have_separate_provenance(monkeypatch):
    blob = result_html().encode()
    monkeypatch.setattr(status, "standard_row", lambda *args: (auction_row(), "a"*64))
    checked = []
    monkeypatch.setattr(gem, "check_robots", lambda *args: checked.append(args))
    monkeypatch.setattr(auction, "public_get", lambda *args, **kwargs: blob)
    notices, _ = auction.check_result(AUCTION, include_parent=False)
    notice, = notices
    result_url = gem.ORIGIN + "/bidding/bid/getBidResultView/10202852"
    assert checked == [(result_url, gem.ROBOTS)]
    assert notice["parent_reference"] == PARENT
    fields = {item["field"]: item for item in notice["legal_evidence"]}
    assert {key: item["value"] for key, item in fields.items()} == {
        "ra_parent_bid_reference": PARENT, "ra_evaluation_stage": "Financial Evaluation",
        "ra_portal_status": "Active", "ra_result_start": "24-11-2026 11:00:00",
        "ra_result_end": "25-11-2026 12:19:43",
    }
    assert fields["ra_result_end"]["url"] == result_url
    assert fields["ra_result_end"]["digest"] == sha256(blob).hexdigest()
    assert fields["ra_evaluation_stage"]["digest"] == "a"*64


@pytest.mark.parametrize("before,after", [
    (AUCTION, "GEM/2026/R/775808"), ("10202852", "10206177"), ("12:19:43", "11:00:00"),
    ("RA Status:", "Unrelated Status:"), ("</span></p></div></div>", "</span></p><p>RA Status: Active</p></div></div>"),
])
def test_result_mismatch_or_ambiguity_is_refused(before, after):
    with pytest.raises(FetchError):
        auction.result_fields(result_html().replace(before, after).encode(), AUCTION, "10202852", auction_row(), "url")


def test_scheduled_or_unmatched_auction_does_not_go_to_another_result(monkeypatch):
    altered = auction_row(b_eval_type=[1])
    monkeypatch.setattr(status, "standard_row", lambda *args: (altered, "c"*64))
    monkeypatch.setattr(gem, "check_robots", lambda *args: pytest.fail("Unpublished result route attempted"))
    assert auction.check_result(AUCTION, include_parent=False)[0] == []


def test_parent_qualification_needs_matching_parent_identity_rule_and_complete_exceptions():
    clause = " ".join((auction.PARENT_CONDITION, *auction.H1_EXCEPTIONS))
    sections = [("Page 1", f"Bid Number: {PARENT}"), ("Page 2", "RA Qualiﬁcation Rule\nH1-Highest Priced Bid Elimination"),
                ("Page 5", f"8. {clause}")]
    proof = auction.parent_rule(sections, PARENT, "parent-url", "d"*64)
    assert proof["location"] == "Page 5" and proof["url"] == "parent-url"
    assert proof["field"] == "ra_participation_rule"
    assert auction.parent_rule(sections, "GEM/2026/B/7991814", "parent-url", "d"*64) is None
    assert auction.parent_rule(sections[:2] + [("Page 5", auction.PARENT_CONDITION)], PARENT, "url", "d"*64) is None
    assert auction.parent_rule(sections + [sections[-1]], PARENT, "url", "d"*64) is None


class FakeResponse:
    def __init__(self, body: bytes, content_type: str = "application/json", status_code: int = 200):
        self.status = status_code
        self.headers = Message()
        self.headers["Content-Type"] = content_type
        self._buffer = BytesIO(body)

    def read1(self, size=-1):
        return self._buffer.read1(size)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_gem_request_retries_only_remote_disconnected_with_bounded_backoff(monkeypatch):
    sleeps = []
    monkeypatch.setattr(public_http, "sleep", sleeps.append)
    monkeypatch.setattr(public_http, "DISCONNECT_BACKOFF", (0.25, 0.5, 1.0))

    outcomes = [
        RemoteDisconnected("Remote end closed connection without response"),
        URLError(RemoteDisconnected("Wrapped empty reply")),
        ConnectionResetError("Connection reset by peer"),
        URLError(ConnectionResetError("Wrapped reset by peer")),
        FakeResponse(b'{"status":1,"code":200}'),
    ]
    attempts = []

    class FlakyOpener:
        def open(self, request, timeout):
            attempts.append(request.get_method())
            outcome = outcomes.pop(0)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

    monkeypatch.setattr(public_http, "DISCONNECT_BACKOFF", (0.25, 0.5, 1.0, 1.5))
    body = gem.request_body(FlakyOpener(), Request(gem.SEARCH, data=b"payload=ok"), {"application/json"})
    assert body == b'{"status":1,"code":200}'
    assert attempts == ["POST", "POST", "POST", "POST", "POST"]
    assert sleeps == [0.25, 0.5, 1.0, 1.5]

    sleeps.clear()
    attempts.clear()
    monkeypatch.setattr(public_http, "DISCONNECT_BACKOFF", (0.25, 0.5, 1.0))

    class AlwaysDisconnected:
        def open(self, request, timeout):
            attempts.append(request.get_method())
            raise RemoteDisconnected("empty")

    with pytest.raises(FetchError) as exhausted:
        gem.request_body(AlwaysDisconnected(), Request(gem.LISTING), {"text/html"})
    assert exhausted.value.error_code == "NETWORK_ERROR"
    assert len(attempts) == 4
    assert sleeps == [0.25, 0.5, 1.0]

    for error, expected_code in (
        (TimeoutError("timed out"), "TIMEOUT"),
        (OSError("network unreachable"), "NETWORK_ERROR"),
        (HTTPError(gem.SEARCH, 503, "Busy", Message(), BytesIO()), "HTTP_ERROR"),
    ):
        sleeps.clear()
        calls = []

        class FailingOpener:
            def open(self, request, timeout):
                calls.append(request.full_url)
                raise error

        with pytest.raises(FetchError) as failure:
            gem.request_body(FailingOpener(), Request(gem.SEARCH, data=b"payload=ok"), {"application/json"})
        assert failure.value.error_code == expected_code
        assert calls == [gem.SEARCH]
        assert sleeps == []

    # Non-bytes streaming payloads are never retried even on RemoteDisconnected or ConnectionResetError.
    for stream_exc in (RemoteDisconnected("empty"), ConnectionResetError("reset by peer")):
        sleeps.clear()
        stream_calls = []

        class StreamOpener:
            def open(self, request, timeout):
                stream_calls.append(1)
                raise stream_exc

        with pytest.raises(FetchError) as stream_error:
            gem.request_body(StreamOpener(), Request(gem.SEARCH, data=BytesIO(b"stream")), {"application/json"})
        assert stream_error.value.error_code == "NETWORK_ERROR"
        assert stream_calls == [1] and sleeps == []


def test_public_get_retries_remote_disconnected_but_not_form_post_or_http_errors(monkeypatch):
    sleeps = []
    monkeypatch.setattr(public_http, "sleep", sleeps.append)
    monkeypatch.setattr(public_http, "DISCONNECT_BACKOFF", (0.2, 0.4, 0.8))

    responses = [
        RemoteDisconnected("empty"),
        ConnectionResetError("reset by peer"),
        URLError(ConnectionResetError("wrapped reset")),
        FakeResponse(b"%PDF-1.7", content_type="application/pdf"),
    ]
    calls = []

    class Opener:
        def open(self, request, timeout):
            calls.append(request.get_method())
            item = responses.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item

    assert public_http.public_get("https://bidplus.gem.gov.in/showbidDocument/10213965",
                                  content_type="application/pdf", limit=1024, opener=Opener()) == b"%PDF-1.7"
    assert calls == ["GET", "GET", "GET", "GET"]
    assert sleeps == [0.2, 0.4, 0.8]

    for post_exc in (
        RemoteDisconnected("empty"),
        ConnectionResetError("reset by peer"),
        URLError(ConnectionResetError("wrapped reset")),
    ):
        sleeps.clear()
        post_calls = []

        class DisconnectingPostOpener:
            def open(self, request, timeout):
                post_calls.append(request.get_method())
                raise post_exc

        with pytest.raises(FetchError) as post_err:
            public_http.public_form_post("https://example.invalid/search", {"q": "ventilator"}, limit=1024,
                                         opener=DisconnectingPostOpener(), referer="https://example.invalid/")
        assert post_err.value.error_code == "NETWORK_ERROR"
        assert post_calls == ["POST"] and sleeps == []


def test_network_error_logs_underlying_reason_type_instead_of_generic_urlerror(monkeypatch, caplog):
    monkeypatch.setattr(public_http, "DISCONNECT_BACKOFF", ())
    caplog.set_level("WARNING")

    class ReasonOpener:
        def __init__(self, exc):
            self.exc = exc

        def open(self, request, timeout):
            raise self.exc

    with pytest.raises(FetchError) as pub_err:
        public_http.public_get(
            "https://bidplus.gem.gov.in/all-bids",
            content_type="text/html", limit=1024,
            opener=ReasonOpener(URLError(ConnectionResetError("reset by peer"))),
        )
    assert pub_err.value.error_code == "NETWORK_ERROR"
    assert any("(ConnectionResetError)" in rec.message for rec in caplog.records)
    assert not any("(URLError)" in rec.message for rec in caplog.records)

    caplog.clear()
    with pytest.raises(FetchError) as gem_err:
        gem.request_body(
            ReasonOpener(URLError(RemoteDisconnected("empty"))),
            Request(gem.SEARCH, data=b"payload=ok"),
            {"application/json"},
        )
    assert gem_err.value.error_code == "NETWORK_ERROR"
    assert any("(RemoteDisconnected)" in rec.message for rec in caplog.records)
    assert not any("(URLError)" in rec.message for rec in caplog.records)

    caplog.clear()
    with pytest.raises(FetchError) as plain_err:
        gem.request_body(
            ReasonOpener(URLError("plain string reason")),
            Request(gem.SEARCH, data=b"payload=ok"),
            {"application/json"},
        )
    assert plain_err.value.error_code == "NETWORK_ERROR"
    assert any("(URLError)" in rec.message for rec in caplog.records)


@pytest.mark.parametrize("with_appendix_date", [False, True])
def test_amendment_notice_without_location_records_review_without_keyerror(
    test_schema, monkeypatch, tmp_path, with_appendix_date
):
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    tid = seed()
    blob = pdf(["Bid Number: " + REF, "Dated: 21-10-2026"])
    digest = sha256(blob).hexdigest()
    notice = {
        "reference": REF,
        "superseding_terms": "Following terms supersede earlier terms.",
        "technical_revisions": [{
            "row": "1", "issue_date": "21-10-2026",
            "previous": "Old spec", "revised": "New spec",
        }],
        "attachments": [{
            "url": "https://fulfilment.gem.gov.in/contract/slafds?fileDownloadPath="
                   "SLA_UPLOAD_PATH/2026/Oct/" + REF.replace("/", "_") + "/CLM0010/atc.pdf",
        }],
        "unread_attachment": True,
    }
    if with_appendix_date:
        notice["appendix_date"] = "21-10-2026"
    findings = {
        "parser_version": PARSER_VERSION,
        "fields": {
            "bid_reference": {"value": REF, "location": "Page 1"},
            **({} if with_appendix_date else {"publication_date": {"value": "21-10-2026", "location": "Page 1"}}),
        },
        "items": [],
        "destinations": [],
        "notes": [],
        "amendment": notice,
    }
    scheduled = []
    with database_engine().begin() as conn:
        job = conn.execute(
            worker.text("INSERT INTO verification_jobs(tender_id,action) VALUES(:id,'verify') RETURNING id,tender_id,action"),
            {"id": tid},
        ).mappings().one()
        tender = worker.lock_tender(conn, tid)
        result = persist_document(
            conn, job, tender, {"kind": "document", "url": BID}, blob, "pdf", digest, findings,
            schedule_related=lambda _c, _j, kind, url: scheduled.append((kind, url)),
        )
        assert result[0] == "partial" and result[1] == "MATERIAL_AMENDMENT_REVIEW"
        locations = dict(conn.execute(
            worker.text("SELECT field, location FROM verification_evidence WHERE tender_id=:id"),
            {"id": tid},
        ).all())
        assert locations["superseding_buyer_terms"] == ("Amendment document" if with_appendix_date else "Page 1")
        assert locations["amendment_attachment"] == ("Amendment document" if with_appendix_date else "Page 1")
        assert locations["unread_amendment_attachment"] == ("Amendment document" if with_appendix_date else "Page 1")
        assert locations["technical_specification_revised"].startswith(
            ("Amendment document" if with_appendix_date else "Page 1") + " · specification row 1"
        )
        assert scheduled == [("related", notice["attachments"][0]["url"])]


@pytest.mark.parametrize("other_conflict", [False, True])
def test_extension_with_material_review_clears_only_resolved_gem_deadline_conflict(
    test_schema, monkeypatch, tmp_path, other_conflict
):
    from tests.test_auto_verify import GEM, run_to_finish
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    tid = seed("gem", GEM)
    original = pdf([
        "Bid Number: " + REF,
        "Item Category: Syringe Pump",
        "Consignee Address: AIIMS Kichha, Uttarakhand, 263148",
        "Closing Date: 09-11-2026 12:00:00",
    ])
    monkeypatch.setattr(worker, "retrieve_document", lambda _: (original, "pdf"))
    # Initial check sees extended listing without corrigendum parsing -> records GEM_DEADLINE_CONFLICT.
    monkeypatch.setattr(worker, "fetch_listing", lambda *args: ([{
        "reference": REF, "url": GEM, "source_end_timestamp": "2099-12-07T11:00:00Z",
    }], "a" * 64))
    worker.enqueue(worker.VerificationRequest(tender_id=tid, action="verify"))
    run_to_finish(tid)
    with database_engine().begin() as conn:
        assert conn.execute(worker.text("SELECT auto_verification_conflict FROM tenders WHERE id=:id"), {"id": tid}).scalar_one() is True
        conn.exec_driver_sql("DELETE FROM verification_source_cache")
        if other_conflict:
            conn.execute(worker.text("""
                INSERT INTO verification_evidence(job_id,tender_id,field,value,location,excerpt,source_url,parser_version)
                SELECT max(id),:id,'conflict',:msg,'Official evidence comparison',:msg,'https://aiimsrishikesh.edu.in/a1_1/?page_id=2525',:v
                FROM verification_jobs WHERE tender_id=:id
            """), {"id": tid, "msg": worker.MIRROR_DEADLINE_CONFLICT, "v": PARSER_VERSION})

    # Follow-up check corroborates the dated extension alongside a material corrigendum.
    monkeypatch.setattr(worker, "fetch_listing", lambda *args: ([{
        "reference": REF, "url": GEM, "source_end_timestamp": "2099-12-07T11:00:00Z",
        "gem_bid_type": 1,
        "gem_amendment": {
            "state": "extension_with_material_review",
            "url": "https://bidplus.gem.gov.in/bidding/bid/viewCorrigendum/9856752",
            "details_url": "https://bidplus.gem.gov.in/public-bid-other-details/9856752",
            "digest": "b" * 64,
            "issued": "2026-11-16 10:44:09",
            "closing": "2099-12-07 11:00:00",
            "opening": "2099-12-08 11:00:00",
            "history": [
                {"kind": "extension", "issued": "2026-11-16 10:44:09", "closing": "2099-12-07 11:00:00", "opening": "2099-12-08 11:00:00"},
                {"kind": "material", "issued": "2026-11-04 12:04:16"},
            ],
            "material_review": True,
        },
    }], "c" * 64))
    worker.enqueue(worker.VerificationRequest(tender_id=tid, action="recheck_status"))
    run_to_finish(tid)
    with database_engine().connect() as conn:
        row = conn.execute(worker.text("""
            SELECT procurement_status, deadline_verified, auto_verification_conflict,
                   (SELECT count(*) FROM active_tenders WHERE id=:id) AS active_cnt,
                   (SELECT count(*) FROM pending_tender_legal_review WHERE tender_id=:id AND kind='amendment') AS holds
            FROM tenders WHERE id=:id
        """), {"id": tid}).mappings().one()
        assert row["procurement_status"] == "unknown"
        assert row["deadline_verified"] is True
        assert row["auto_verification_conflict"] is other_conflict
        assert row["active_cnt"] == 0
        assert row["holds"] >= 1


def test_expired_tender_leaves_active_tenders_automatically(test_schema, monkeypatch, tmp_path):
    from tests.test_auto_verify import GEM, run_to_finish
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    tid = seed("gem", GEM)
    original = pdf([
        "Bid Number: " + REF,
        "Item Category: Syringe Pump",
        "Consignee Address: PGIMS Rohtak, Haryana, 124001",
        "Closing Date: 09-12-2099 17:00:00",
    ])
    monkeypatch.setattr(worker, "retrieve_document", lambda _: (original, "pdf"))
    monkeypatch.setattr(worker, "fetch_listing", lambda *args: ([{
        "reference": REF, "url": GEM, "source_end_timestamp": "2099-12-09T17:00:00Z",
        "gem_bid_type": 1,
        "gem_amendment": {
            "state": "none",
            "url": "https://bidplus.gem.gov.in/public-bid-other-details/10218549",
            "digest": "d" * 64,
        },
    }], "e" * 64))
    worker.enqueue(worker.VerificationRequest(tender_id=tid, action="verify"))
    run_to_finish(tid)
    with database_engine().begin() as conn:
        assert conn.execute(worker.text("SELECT count(*) FROM active_tenders WHERE id=:id"), {"id": tid}).scalar_one() == 1
        # Simulate clock passing the exact closing instant without any job modifying procurement_status.
        conn.execute(worker.text("UPDATE tenders SET deadline = now() - interval '1 second' WHERE id=:id"), {"id": tid})
        assert conn.execute(worker.text("SELECT count(*) FROM active_tenders WHERE id=:id"), {"id": tid}).scalar_one() == 0

