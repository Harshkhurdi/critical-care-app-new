from collections import Counter
import json

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import text

from critical_app import auto_verify as worker
from critical_app import auto_verify_sources as sources
from critical_app.adapters.hll import HOST as HLL_HOST, PAGES as HLL_PAGES, HLLAdapter
from critical_app.adapters.types import FetchedPage, FetchError
from critical_app.auto_verify_sources import (
    AUTOMATIC_SOURCES,
    HLL_LISTING,
    HLL_LISTINGS,
    INSTITUTION_LISTINGS,
    fetch_listing,
)
from critical_app.database import database_engine
from critical_app.hll_hp_delivery import (
    HLL_HP_ATC,
    HLL_HP_ATC_URL,
    HLL_HP_BOQ,
    HLL_HP_ISSUER_MIRROR,
    HLL_HP_ORIGINAL,
    HLL_HP_ORIGINAL_URL,
    HLL_HP_PORTAL_CONSIGNEE,
    HLL_HP_REFERENCE,
    HLL_HP_SPECIFICATIONS,
    hll_hp_purchase,
)
from tests.test_auto_verify import pdf, run_to_finish
from tests.test_foundation import migrate, test_schema


def original():
    return {
        "fields": {"bid_reference": {"value": HLL_HP_REFERENCE, "location": "Page 1"}},
        "items": [{"description": "Infusion Pump", "category": "INFUSION_PUMPS", "quantity": None}],
        "destinations": [{"address": HLL_HP_PORTAL_CONSIGNEE, "quantity": 25, "location": "Page 8"}],
    }


def test_issued_hll_schedule_allocation_and_intermediate_consignee():
    findings = original()
    resolved = hll_hp_purchase(
        findings, reference=HLL_HP_REFERENCE, original_digest=HLL_HP_ORIGINAL,
        specifications=HLL_HP_SPECIFICATIONS,
    )
    assert findings == original()
    assert resolved["fields"]["gem_administrative_consignee"]["value"] == HLL_HP_PORTAL_CONSIGNEE
    assert resolved["package_base"] == {"items": findings["items"], "destinations": findings["destinations"]}
    assert resolved["matched_purchase_specifications"] == HLL_HP_SPECIFICATIONS

    purchased = {line["description"]: line for line in resolved["items"]}
    assert len(purchased) == 9
    assert "Central Monitoring System" not in purchased
    assert all(line["unit"] == "pieces" for line in purchased.values())

    allocation = Counter()
    totals = Counter()
    for destination in resolved["destinations"]:
        name = destination["item_description"]
        assert destination["geography"]["region_key"] == "himachal-pradesh"
        assert destination["state"] == "Himachal Pradesh"
        assert destination["quantity"] > 0
        assert destination["evidence_url"] == HLL_HP_ATC_URL and destination["evidence_digest"] == HLL_HP_ATC
        assert "Page 64" in destination["location"] and "Page 22" in destination["item_location"]
        assert destination["item_declared_quantity"] == purchased[name]["quantity"]
        allocation[purchased[name]["category"], destination["consignee_name"]] += destination["quantity"]
        totals[name] += destination["quantity"]

    assert dict(totals) == {name: item["quantity"] for name, item in purchased.items()}
    assert dict(allocation) == {
        ("INFUSION_PUMPS", "KNH Shimla"): 10, ("INFUSION_PUMPS", "CH Sunder Nagar"): 30,
        ("INFUSION_PUMPS", "CH Nurpur"): 15,
        ("DEFIBRILLATORS", "KNH Shimla"): 3, ("DEFIBRILLATORS", "CH Sunder Nagar"): 3,
        ("DEFIBRILLATORS", "RH Una"): 1, ("DEFIBRILLATORS", "CH Nurpur"): 3,
        ("PATIENT_MONITORS", "KNH Shimla"): 22, ("PATIENT_MONITORS", "CH Sunder Nagar"): 26,
        ("PATIENT_MONITORS", "RH Una"): 6, ("PATIENT_MONITORS", "CH Nurpur"): 45,
    }


@pytest.mark.parametrize("overrides", (
    {"reference": "GEM/2026/B/8315523"},
    {"original_digest": "0" * 64},
    {"specifications": {HLL_HP_ATC_URL: HLL_HP_ATC}},
    {"specifications": {**HLL_HP_SPECIFICATIONS, HLL_HP_ATC_URL: HLL_HP_BOQ}},
    {"specifications": {**HLL_HP_SPECIFICATIONS, "https://example.invalid/file.csv": HLL_HP_BOQ}},
))
def test_both_exact_parent_links_and_original_are_required(overrides):
    context = {"reference": HLL_HP_REFERENCE, "original_digest": HLL_HP_ORIGINAL,
               "specifications": HLL_HP_SPECIFICATIONS, **overrides}
    assert hll_hp_purchase(original(), **context) is None


def test_independent_original_extract_must_have_the_exact_bid_identity():
    findings = original()
    findings["fields"]["bid_reference"]["value"] = "GEM/2026/B/8315523"
    assert hll_hp_purchase(findings, reference=HLL_HP_REFERENCE, original_digest=HLL_HP_ORIGINAL,
                           specifications=HLL_HP_SPECIFICATIONS) is None


def _hll_table(header, rows):
    return '<table class="table_general"><tr>' + "".join(f"<th>{c}</th>" for c in header) + "</tr>" + "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows
    ) + "</table>"


def _hll_detail_html(title, reference, docs, *, tender_id="12601", closing="09-12-2099 05:00 PM"):
    return (
        _hll_table(("Basic Details",), (("Tender ID:", tender_id), ("Tender Title:", title),
                                        ("Tender Reference Number:", reference)))
        + _hll_table(("Dates:",), (("Bid Submission Closing Date", closing),
                                   ("Bid Opening Date", "10-12-2099 05:00 PM")))
        + _hll_table(("Documents",), docs)
    )


def _seed_hll_tender(*, reference=HLL_HP_REFERENCE, listing_url=HLL_LISTING, file_url=HLL_HP_ISSUER_MIRROR,
                     legal_change=True):
    with database_engine().begin() as conn:
        conn.execute(text("""
            INSERT INTO sources(key,name,url) VALUES
                ('hll','HLL Lifecare',:hll),
                ('gem','GeM All Bids',:gem)
            ON CONFLICT (key) DO NOTHING
        """), {"hll": HLL_LISTING, "gem": worker.gem.LISTING})
        tid = conn.scalar(text("""
            INSERT INTO tenders(identity_namespace,official_id,title,source_key,url)
            VALUES ('gem:issuer-id:' || :ref,:ref,'HLL Himachal Pradesh Equipment Package','hll',:url)
            RETURNING id
        """), {"ref": reference, "url": file_url})
        notice = {"key": "hll-known", "reference": reference, "url": file_url, "linked_notices": []}
        conn.execute(text("""
            INSERT INTO source_observations
                (source_key,listing_url,observation_key,payload,content_hash,tender_id,legal_change_at)
            VALUES ('hll',:listing,'hll-known',CAST(:payload AS jsonb),'hll-obs',:id,
                    CASE WHEN :changed THEN clock_timestamp() ELSE NULL END)
        """), {"listing": listing_url, "payload": json.dumps(notice), "id": tid, "changed": legal_change})
        if legal_change:
            conn.execute(text("""
                INSERT INTO verification_listing_changes(tender_id,changed_at)
                SELECT tender_id,legal_change_at FROM source_observations WHERE tender_id=:id
            """), {"id": tid})
        return tid


def _pending_holds():
    with database_engine().connect() as conn:
        return set(conn.exec_driver_sql("SELECT kind,url FROM pending_tender_legal_review").all())


def test_hll_listing_fetch_scans_register_normalizes_date_and_merges_supplemental(monkeypatch):
    assert INSTITUTION_LISTINGS["hll_listing"] == "hll"
    assert HLL_LISTING == "https://www.lifecarehll.com/tender"
    assert HLL_LISTING in HLL_LISTINGS
    assert AUTOMATIC_SOURCES.count("hll") == 1

    supp_detail = HLL_HOST + "/tender/view/reference/" + "c" * 32 + "hYSupp01"
    supp_pdf = HLL_HOST + "/file/download/reference/" + "d" * 32 + "hYAmend1"
    supp_title = "Amendment for Supply of ICU Equipment to Himachal Pradesh"
    inst_ref = f"HLL/PSD/2026-27/TENDER/97 & {HLL_HP_REFERENCE} Dt.25.11.2026"

    pages_seen = []

    def fake_fetch(self, page):
        pages_seen.append(page.key)
        if page == HLL_PAGES[0]:
            return FetchedPage([{
                "key": "supp-key", "kind": "supplemental", "reference": HLL_HP_REFERENCE,
                "institution_reference": inst_ref, "listing_title": supp_title,
                "notice_url": supp_detail, "url": supp_detail, "categories": [],
            }], 100, "p1" * 32, page)
        if page == HLL_PAGES[1]:
            return FetchedPage([{
                "key": "primary-key", "kind": "tender", "reference": HLL_HP_REFERENCE,
                "institution_reference": inst_ref,
                "listing_title": "Supply of ICU Equipment to Himachal Pradesh",
                "notice_url": HLL_HOST + "/tender/view/reference/" + "a" * 32 + "hYMain01",
                "url": HLL_HP_ISSUER_MIRROR, "listing_notice_id": "12601",
                "listed_end_date_text": "09-12-2099 05:00 PM",
                "linked_notices": [], "unreviewed_related_count": 0, "categories": [],
            }], 100, "p2" * 32, page)
        pytest.fail(f"Unexpected page fetch after match: {page.key}")

    robots_checked = []
    monkeypatch.setattr(HLLAdapter, "fetch", fake_fetch)
    monkeypatch.setattr(sources, "check_robots", lambda target, robots: robots_checked.append((target, robots)))
    monkeypatch.setattr(
        sources, "public_get",
        lambda url, **_: _hll_detail_html(
            supp_title, inst_ref, (("Amendment", "12 Kb", f'<a href="{supp_pdf}">Download</a>'),), tender_id="12699"
        ).encode(),
    )

    notices, digest = fetch_listing("hll_listing", HLL_LISTING, HLL_HP_REFERENCE)
    assert pages_seen == ["tenders-1", "tenders-2"]
    assert robots_checked == [(supp_detail, HLL_HOST + "/robots.txt")]
    assert len(digest) == 64
    assert len(notices) == 1
    matched = notices[0]
    assert matched["reference"] == HLL_HP_REFERENCE
    assert matched["url"] == HLL_HP_ISSUER_MIRROR
    assert matched["listed_end_date"] == "2099-12-09"
    assert matched["linked_notices"] == [{"label": "Amendment", "url": supp_pdf}]
    assert matched["unreviewed_related_count"] == 0

    with pytest.raises(FetchError) as bad_url:
        fetch_listing("hll_listing", "https://www.lifecarehll.com/other", HLL_HP_REFERENCE)
    assert bad_url.value.error_code == "UNSUPPORTED_ROUTE"


def test_hll_listing_clears_listing_change_only_after_matching_post_change_check(test_schema, monkeypatch, tmp_path):
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    tid = _seed_hll_tender()
    assert _pending_holds() == {("listing_change", HLL_LISTING)}
    with database_engine().connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM active_tenders").scalar_one() == 0

    original_pdf = pdf([
        "Bid Number: " + HLL_HP_REFERENCE,
        "Item Category: Syringe Pump",
        "Consignee Address: KNH Shimla, Himachal Pradesh",
        "Closing Date: 09-12-2099 17:00:00",
    ])
    monkeypatch.setattr(worker, "retrieve_document", lambda _url: (original_pdf, "pdf"))

    gem_notice = [{
        "reference": HLL_HP_REFERENCE,
        "url": HLL_HP_ORIGINAL_URL,
        "source_end_timestamp": "2099-12-09T17:00:00Z",
        "gem_amendment": {
            "state": "none",
            "url": "https://bidplus.gem.gov.in/public-bid-other-details/10213965",
            "digest": "e" * 64,
        },
    }]

    # 1. An unmatched HLL listing check cannot clear the HLL listing_change hold even when GeM confirms open.
    def unmatched_hll(kind, url, ref):
        if kind == "hll_listing":
            assert url == HLL_LISTING and ref == HLL_HP_REFERENCE
            return [], "1" * 64
        if kind == "gem_status":
            return gem_notice, "2" * 64
        pytest.fail(f"Unexpected listing kind: {kind}")

    monkeypatch.setattr(worker, "fetch_listing", unmatched_hll)
    worker.enqueue(worker.VerificationRequest(tender_id=tid, action="verify"))
    run_to_finish(tid)
    with database_engine().connect() as conn:
        assert conn.exec_driver_sql("SELECT procurement_status,review_state FROM tenders").one() == ("open", "confirmed")
        assert conn.exec_driver_sql(
            "SELECT state,code FROM verification_steps WHERE kind='hll_listing' ORDER BY id DESC LIMIT 1"
        ).one() == ("partial", "LISTING_UNCONFIRMED")
        assert conn.exec_driver_sql("SELECT count(*) FROM active_tenders").scalar_one() == 0
    assert _pending_holds() == {("listing_change", HLL_LISTING)}

    # 2. A post-change matching HLL listing check with zero unreviewed amendments clears the hold.
    with database_engine().begin() as conn:
        conn.exec_driver_sql("TRUNCATE verification_source_cache")

    def matched_hll(kind, url, ref):
        if kind == "hll_listing":
            assert url == HLL_LISTING and ref == HLL_HP_REFERENCE
            return [{
                "key": "hll-known",
                "reference": HLL_HP_REFERENCE,
                "url": HLL_HP_ISSUER_MIRROR,
                "listed_end_date": "2099-12-09",
                "linked_notices": [],
                "unreviewed_related_count": 0,
            }], "3" * 64
        if kind == "gem_status":
            return gem_notice, "4" * 64
        pytest.fail(f"Unexpected listing kind: {kind}")

    monkeypatch.setattr(worker, "fetch_listing", matched_hll)
    worker.enqueue(worker.VerificationRequest(tender_id=tid, action="verify"))
    run_to_finish(tid)
    with database_engine().connect() as conn:
        assert conn.exec_driver_sql(
            "SELECT state,code FROM verification_steps WHERE kind='hll_listing' ORDER BY id DESC LIMIT 1"
        ).one() == ("complete", None)
        assert conn.exec_driver_sql(
            "SELECT value,source_url FROM verification_evidence WHERE field='corrigenda_listing' ORDER BY id DESC LIMIT 1"
        ).one() == ("0 linked notices", HLL_LISTING)
        assert conn.exec_driver_sql("SELECT count(*) FROM active_tenders").scalar_one() == 1
    assert _pending_holds() == set()

    # 3. If the job's document evidence predates the HLL listing change, the hold stays active.
    with database_engine().begin() as conn:
        conn.exec_driver_sql("""
            UPDATE verification_steps SET evidence_checked_at=now()-interval '2 days'
            WHERE kind='document'
        """)
    assert _pending_holds() == {("listing_change", HLL_LISTING)}
    with database_engine().connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM active_tenders").scalar_one() == 0


def test_hll_unreviewed_amendment_keeps_tender_held_out_of_active_tenders(test_schema, monkeypatch, tmp_path):
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    tid = _seed_hll_tender()
    amendment_url = HLL_HOST + "/file/download/reference/" + "f" * 32 + "hYAmend2"
    original_pdf = pdf([
        "Bid Number: " + HLL_HP_REFERENCE,
        "Item Category: Syringe Pump",
        "Consignee Address: KNH Shimla, Himachal Pradesh",
        "Closing Date: 09-12-2099 17:00:00",
    ])
    amendment_pdf = pdf([
        "Bid Number: " + HLL_HP_REFERENCE,
        "Corrigendum Date: 20-11-2026",
        "Revised technical compliance terms attached.",
    ])

    monkeypatch.setattr(
        worker, "retrieve_document",
        lambda url: (amendment_pdf if url == amendment_url else original_pdf, "pdf"),
    )

    def hll_with_amendment(kind, url, ref):
        if kind == "hll_listing":
            return [{
                "key": "hll-known",
                "reference": HLL_HP_REFERENCE,
                "url": HLL_HP_ISSUER_MIRROR,
                "listed_end_date": "2099-12-09",
                "linked_notices": [{"label": "Amendment", "url": amendment_url}],
                "unreviewed_related_count": 0,
            }], "5" * 64
        if kind == "gem_status":
            return [{
                "reference": HLL_HP_REFERENCE,
                "url": HLL_HP_ORIGINAL_URL,
                "source_end_timestamp": "2099-12-09T17:00:00Z",
                "gem_amendment": {
                    "state": "none",
                    "url": "https://bidplus.gem.gov.in/public-bid-other-details/10213965",
                    "digest": "6" * 64,
                },
            }], "7" * 64
        pytest.fail(f"Unexpected listing kind: {kind}")

    monkeypatch.setattr(worker, "fetch_listing", hll_with_amendment)
    worker.enqueue(worker.VerificationRequest(tender_id=tid, action="verify"))
    run_to_finish(tid)
    with database_engine().connect() as conn:
        assert conn.exec_driver_sql(
            "SELECT url,state,code FROM verification_steps WHERE kind='related' ORDER BY id DESC LIMIT 1"
        ).one() == (amendment_url, "partial", "AMENDMENT_REVIEW")
        assert conn.exec_driver_sql("SELECT procurement_status FROM tenders").scalar_one() == "unknown"
        assert conn.exec_driver_sql("SELECT count(*) FROM active_tenders").scalar_one() == 0
    assert _pending_holds() == {("amendment", amendment_url), ("listing_change", HLL_LISTING)}


def test_hll_unreviewed_external_link_keeps_tender_held_out_of_active_tenders(test_schema, monkeypatch, tmp_path):
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    tid = _seed_hll_tender()
    original_pdf = pdf([
        "Bid Number: " + HLL_HP_REFERENCE,
        "Item Category: Syringe Pump",
        "Consignee Address: KNH Shimla, Himachal Pradesh",
        "Closing Date: 09-12-2099 17:00:00",
    ])
    monkeypatch.setattr(worker, "retrieve_document", lambda _url: (original_pdf, "pdf"))

    def hll_with_unreviewed_link(kind, url, ref):
        if kind == "hll_listing":
            return [{
                "key": "hll-known",
                "reference": HLL_HP_REFERENCE,
                "url": HLL_HP_ISSUER_MIRROR,
                "listed_end_date": "2099-12-09",
                "linked_notices": [],
                "unreviewed_related_count": 1,
            }], "8" * 64
        if kind == "gem_status":
            return [{
                "reference": HLL_HP_REFERENCE,
                "url": HLL_HP_ORIGINAL_URL,
                "source_end_timestamp": "2099-12-09T17:00:00Z",
                "gem_amendment": {
                    "state": "none",
                    "url": "https://bidplus.gem.gov.in/public-bid-other-details/10213965",
                    "digest": "9" * 64,
                },
            }], "0" * 64
        pytest.fail(f"Unexpected listing kind: {kind}")

    monkeypatch.setattr(worker, "fetch_listing", hll_with_unreviewed_link)
    worker.enqueue(worker.VerificationRequest(tender_id=tid, action="verify"))
    run_to_finish(tid)
    with database_engine().connect() as conn:
        assert conn.exec_driver_sql(
            "SELECT url,state,code FROM verification_steps WHERE kind='related' ORDER BY id DESC LIMIT 1"
        ).one() == (HLL_LISTING, "blocked", "UNSUPPORTED_ROUTE")
        assert conn.exec_driver_sql("SELECT count(*) FROM active_tenders").scalar_one() == 0
    assert _pending_holds() == {("amendment", HLL_LISTING), ("listing_change", HLL_LISTING)}


def test_migration_0037_preserves_prior_legal_holds_and_round_trips(test_schema):
    cfg = Config("alembic.ini")
    migrate()
    tid = _seed_hll_tender()
    with database_engine().begin() as conn:
        job = conn.execute(
            text("INSERT INTO verification_jobs(tender_id,action) VALUES(:id,'verify') RETURNING id,tender_id"),
            {"id": tid},
        ).mappings().one()
        conn.execute(text("""
            INSERT INTO verification_steps(job_id,kind,url,state,digest,evidence_checked_at)
            VALUES (:job,'document',:doc,'complete','doc-hash',clock_timestamp()),
                   (:job,'hll_listing',:list,'complete','list-hash',clock_timestamp())
        """), {"job": job["id"], "doc": HLL_HP_ISSUER_MIRROR, "list": HLL_LISTING})
        worker.evidence(conn, job, "corrigenda_listing", "0 linked notices", "Institution tender row",
                        "The matching public row lists 0 related notice(s).", HLL_LISTING, "a" * 64)
    assert _pending_holds() == set()

    # Verify 0021 MATERIAL_AMENDMENT_REVIEW and 0023 manual-document holds remain intact in 0037.
    manual_digest = "b" * 64
    with database_engine().begin() as conn:
        conn.execute(text("""
            INSERT INTO verification_steps(job_id,kind,url,state,code,digest,evidence_checked_at)
            VALUES (:job,'document',:doc,'partial','MATERIAL_AMENDMENT_REVIEW',:digest,clock_timestamp())
        """), {"job": job["id"], "doc": HLL_HP_ORIGINAL_URL, "digest": "c" * 64})
        conn.execute(text("""
            INSERT INTO document_files(digest,kind,bytes,findings) VALUES (:digest,'pdf',12,'{}')
        """), {"digest": manual_digest})
        manual_doc = conn.scalar(text("""
            INSERT INTO tender_documents(tender_id,digest,filename,source_url,provenance,manual_amendment_at)
            VALUES (:id,:digest,'amend.pdf',NULL,'manual_upload',clock_timestamp())
            RETURNING id
        """), {"id": tid, "digest": manual_digest})
    assert _pending_holds() == {
        ("amendment", HLL_HP_ORIGINAL_URL),
        ("amendment", f"manual-document:{manual_doc}"),
        ("listing_change", HLL_LISTING),
    }

    # Remove the material/manual holds and verify downgrade -> upgrade round-trip cleanly toggles hll_listing clearance.
    with database_engine().begin() as conn:
        conn.execute(text("DELETE FROM verification_steps WHERE code='MATERIAL_AMENDMENT_REVIEW'"))
        conn.execute(text("UPDATE tender_documents SET manual_amendment_at=NULL WHERE id=:doc"), {"doc": manual_doc})
    assert _pending_holds() == set()
    command.downgrade(cfg, "0036_gem_cancellation")
    assert _pending_holds() == {("listing_change", HLL_LISTING)}
    command.upgrade(cfg, "head")
    assert _pending_holds() == set()


def test_hll_schema_enrichment_and_expired_history_suppress_synthetic_listing_change(test_schema):
    from psycopg.types.json import Jsonb
    from critical_app import overview, scans, scans_worker

    migrate()
    expired_ref = "GEM/2026/B/8263130"
    hll_doc_url = HLL_HOST + "/file/download/reference/192d80a88b27b3e4115e1a45a782fe1bhYSLfHs"
    hll_p4 = f"{HLL_LISTING}/index/p/4"
    hll_p5 = f"{HLL_LISTING}/index/p/5"

    with database_engine().begin() as conn:
        conn.execute(text("""
            INSERT INTO sources(key,name,url) VALUES
                ('hll','HLL Lifecare',:hll),
                ('gem','GeM All Bids',:gem)
            ON CONFLICT (key) DO NOTHING
        """), {"hll": HLL_LISTING, "gem": worker.gem.LISTING})
        expired_tid = conn.scalar(text("""
            INSERT INTO tenders(identity_namespace,official_id,verified_reference,title,source_key,url,
                review_state,procurement_status,deadline,deadline_date,deadline_verified,verification_at)
            VALUES ('gem:issuer-id:' || :ref,:ref,:ref,'Defibrillators · ' || :ref,'gem',:doc,
                'confirmed','open','2026-11-25 14:00:00+05:30','2026-11-25',true,'2026-11-25 09:52:36+05:30')
            RETURNING id
        """), {"ref": expired_ref, "doc": hll_doc_url})
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id,action,state,finished_at)
            VALUES (:id,'verify','partial',now())
        """), {"id": expired_tid})
        old_payload = {
            "key": "hll-8263130",
            "url": hll_doc_url,
            "kind": "tender",
            "reference": expired_ref,
            "linked_notices": [],
            "unreviewed_related_count": 0,
            "listed_end_date_text": "25-11-2026 02:00 PM",
            "listed_publication_text": "11-11-2026 10:00 AM",
        }
        conn.execute(text("""
            INSERT INTO source_observations
                (source_key,listing_url,observation_key,payload,content_hash,tender_id,observed_at)
            VALUES ('hll',:p4,'hll-8263130',CAST(:payload AS jsonb),'old-schema',:id,now()-interval '4 days')
        """), {"p4": hll_p4, "payload": json.dumps(old_payload), "id": expired_tid})

        # Also seed a live future HLL tender whose raw closing text is unchanged across schema upgrade.
        live_tid = conn.scalar(text("""
            INSERT INTO tenders(identity_namespace,official_id,verified_reference,title,source_key,url,
                review_state,procurement_status,deadline,deadline_date,deadline_verified,verification_at)
            VALUES ('gem:issuer-id:' || :ref,:ref,:ref,'HLL HP Package','hll',:doc,
                'confirmed','open','2099-12-09 17:00:00+05:30','2099-12-09',true,now())
            RETURNING id
        """), {"ref": HLL_HP_REFERENCE, "doc": HLL_HP_ISSUER_MIRROR})
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id,action,state,finished_at)
            VALUES (:id,'verify','complete',now())
        """), {"id": live_tid})
        live_old = {
            "key": "hll-8315522",
            "url": HLL_HP_ISSUER_MIRROR,
            "kind": "tender",
            "reference": HLL_HP_REFERENCE,
            "linked_notices": [],
            "unreviewed_related_count": 0,
            "listed_end_date_text": "09-12-2099 05:00 PM",
        }
        conn.execute(text("""
            INSERT INTO source_observations
                (source_key,listing_url,observation_key,payload,content_hash,tender_id,observed_at)
            VALUES ('hll',:listing,'hll-8315522',CAST(:payload AS jsonb),'live-old',:id,now()-interval '1 day')
        """), {"listing": HLL_LISTING, "payload": json.dumps(live_old), "id": live_tid})

        # Seed an expired tender whose old observation lacked listed_end_date_text altogether.
        no_text_tid = conn.scalar(text("""
            INSERT INTO tenders(identity_namespace,official_id,verified_reference,title,source_key,url,
                review_state,procurement_status,deadline,deadline_date,deadline_verified,verification_at)
            VALUES ('gem:issuer-id:GEM/2026/B/8260473','GEM/2026/B/8260473','GEM/2026/B/8260473',
                'Expired HLL','hll',:doc,'confirmed','open','2026-11-24 17:00:00+05:30','2026-11-24',true,
                '2026-11-24 10:00:00+05:30')
            RETURNING id
        """), {"doc": HLL_HP_ISSUER_MIRROR})
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id,action,state,finished_at)
            VALUES (:id,'verify','partial',now())
        """), {"id": no_text_tid})
        conn.execute(text("""
            INSERT INTO source_observations
                (source_key,listing_url,observation_key,payload,content_hash,tender_id,observed_at)
            VALUES ('hll',:p4,'hll-8260473',CAST(:payload AS jsonb),'notext-old',:id,now()-interval '4 days')
        """), {"p4": hll_p4, "payload": json.dumps({
            "key": "hll-8260473", "url": HLL_HP_ISSUER_MIRROR, "linked_notices": [], "unreviewed_related_count": 0,
        }), "id": no_text_tid})

    # Re-observe all three with parser schema enrichment (newly populated structured date fields, unchanged facts).
    with scans.transaction() as conn:
        conn.execute("""
            INSERT INTO source_observations
                (source_key,listing_url,observation_key,payload,content_hash,tender_id)
            VALUES ('hll',%s,'hll-8263130',%s,'new-schema',%s),
                   ('hll',%s,'hll-8315522',%s,'live-new',%s),
                   ('hll',%s,'hll-8260473',%s,'notext-new',%s)
        """, (
            hll_p5, Jsonb({
                **old_payload,
                "listed_end_date": "2026-11-25",
                "listed_closing": "2026-11-25T14:00:00+05:30",
                "listed_start_date": "2026-11-11",
            }), expired_tid,
            HLL_LISTING, Jsonb({
                **live_old,
                "listed_end_date": "2099-12-09",
                "listed_closing": "2099-12-09T17:00:00+05:30",
                "listed_start_date": "2026-11-25",
            }), live_tid,
            hll_p5, Jsonb({
                "key": "hll-8260473",
                "url": HLL_HP_ISSUER_MIRROR,
                "linked_notices": [],
                "unreviewed_related_count": 0,
                "listed_end_date": "2026-11-24",
                "listed_closing": "2026-11-24T17:00:00+05:30",
            }), no_text_tid,
        ))
        queued = scans_worker.queue_listing_verification(
            conn, "hll", [str(expired_tid), str(live_tid), str(no_text_tid)],
        )
        assert queued == 0

    assert _pending_holds() == set()
    with database_engine().connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM verification_listing_changes").scalar_one() == 0
        assert conn.exec_driver_sql("SELECT count(*) FROM source_observations WHERE legal_change_at IS NOT NULL").scalar_one() == 0
        ov = overview.read_overview(conn)
        by_id = {item.id: item for item in ov.tenders}
        assert "expired" in by_id[expired_ref].buckets
        assert "likely_active" not in by_id[expired_ref].buckets


def test_hll_genuine_listing_changes_and_amendments_still_trigger_legal_holds(test_schema):
    from psycopg.types.json import Jsonb
    from critical_app import scans, scans_worker

    migrate()
    doc_url = HLL_HOST + "/file/download/reference/192d80a88b27b3e4115e1a45a782fe1bhYSLfHs"
    amend_url = HLL_HOST + "/file/download/reference/" + "a" * 32 + "hYAmend9"

    with database_engine().begin() as conn:
        conn.execute(text("""
            INSERT INTO sources(key,name,url) VALUES ('hll','HLL Lifecare',:hll)
            ON CONFLICT (key) DO NOTHING
        """), {"hll": HLL_LISTING})

        def seed_case(ref, obs_key, payload, *, expired=False):
            tid = conn.scalar(text("""
                INSERT INTO tenders(identity_namespace,official_id,verified_reference,title,source_key,url,
                    review_state,procurement_status,deadline,deadline_date,deadline_verified,verification_at)
                VALUES ('gem:issuer-id:' || :ref,:ref,:ref,:ref,'hll',:doc,'confirmed','open',
                    CASE WHEN :expired THEN '2026-11-25 14:00:00+05:30'::timestamptz ELSE '2099-12-09 17:00:00+05:30'::timestamptz END,
                    CASE WHEN :expired THEN '2026-11-25'::date ELSE '2099-12-09'::date END,
                    true, now())
                RETURNING id
            """), {"ref": ref, "doc": doc_url, "expired": expired})
            conn.execute(text("""
                INSERT INTO verification_jobs(tender_id,action,state,finished_at)
                VALUES (:id,'verify','complete',now())
            """), {"id": tid})
            conn.execute(text("""
                INSERT INTO source_observations
                    (source_key,listing_url,observation_key,payload,content_hash,tender_id,observed_at)
                VALUES ('hll',:listing,:key,CAST(:payload AS jsonb),'before',:id,now()-interval '2 days')
            """), {"listing": HLL_LISTING, "key": obs_key, "payload": json.dumps(payload), "id": tid})
            return tid

        # 1. Expired tender gets a genuine future extension during schema enrichment -> MUST hold.
        tid_ext = seed_case("GEM/2026/B/8263131", "k-ext", {
            "key": "k-ext", "url": doc_url, "linked_notices": [], "unreviewed_related_count": 0,
            "listed_end_date_text": "25-11-2026 02:00 PM",
        }, expired=True)
        # 2. Live tender gains a material amendment PDF link (unchanged date text) -> MUST hold.
        tid_amend = seed_case("GEM/2026/B/8263132", "k-amend", {
            "key": "k-amend", "url": doc_url, "linked_notices": [], "unreviewed_related_count": 0,
            "listed_end_date_text": "09-12-2099 05:00 PM",
        }, expired=False)
        # 3. Live tender without prior listed_end_date_text gains a new closing date -> MUST hold.
        tid_new_date = seed_case("GEM/2026/B/8263133", "k-newdate", {
            "key": "k-newdate", "url": doc_url, "linked_notices": [], "unreviewed_related_count": 0,
        }, expired=False)
        # 4. Already-structured live tender changes closing date -> MUST hold.
        tid_shift = seed_case("GEM/2026/B/8263134", "k-shift", {
            "key": "k-shift", "url": doc_url, "linked_notices": [], "unreviewed_related_count": 0,
            "listed_end_date": "2099-12-09", "listed_closing": "2099-12-09T17:00:00+05:30",
            "listed_end_date_text": "09-12-2099 05:00 PM",
        }, expired=False)

    with scans.transaction() as conn:
        conn.execute("""
            INSERT INTO source_observations
                (source_key,listing_url,observation_key,payload,content_hash,tender_id)
            VALUES ('hll',%s,'k-ext',%s,'after-1',%s),
                   ('hll',%s,'k-amend',%s,'after-2',%s),
                   ('hll',%s,'k-newdate',%s,'after-3',%s),
                   ('hll',%s,'k-shift',%s,'after-4',%s)
        """, (
            HLL_LISTING, Jsonb({
                "key": "k-ext", "url": doc_url, "linked_notices": [], "unreviewed_related_count": 0,
                "listed_end_date_text": "16-12-2099 05:00 PM",
                "listed_end_date": "2099-12-16", "listed_closing": "2099-12-16T17:00:00+05:30",
            }), tid_ext,
            HLL_LISTING, Jsonb({
                "key": "k-amend", "url": doc_url,
                "linked_notices": [{"label": "Corrigendum 1", "url": amend_url}],
                "unreviewed_related_count": 0,
                "listed_end_date_text": "09-12-2099 05:00 PM",
                "listed_end_date": "2099-12-09", "listed_closing": "2099-12-09T17:00:00+05:30",
            }), tid_amend,
            HLL_LISTING, Jsonb({
                "key": "k-newdate", "url": doc_url, "linked_notices": [], "unreviewed_related_count": 0,
                "listed_end_date": "2099-12-20", "listed_closing": "2099-12-20T17:00:00+05:30",
            }), tid_new_date,
            HLL_LISTING, Jsonb({
                "key": "k-shift", "url": doc_url, "linked_notices": [], "unreviewed_related_count": 0,
                "listed_end_date_text": "19-12-2099 05:00 PM",
                "listed_end_date": "2099-12-19", "listed_closing": "2099-12-19T17:00:00+05:30",
            }), tid_shift,
        ))
        queued = scans_worker.queue_listing_verification(
            conn, "hll", [str(tid_ext), str(tid_amend), str(tid_new_date), str(tid_shift)],
        )
        assert queued == 4

    with database_engine().connect() as conn:
        held_ids = set(conn.exec_driver_sql(
            "SELECT tender_id FROM pending_tender_legal_review WHERE kind='listing_change'"
        ).scalars())
        assert held_ids == {tid_ext, tid_amend, tid_new_date, tid_shift}


def test_hll_paginated_listing_steps_share_cache_and_clear_hold(test_schema, monkeypatch, tmp_path):
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    p4 = f"{HLL_LISTING}/index/p/4"
    p5 = f"{HLL_LISTING}/index/p/5"
    tid = _seed_hll_tender(listing_url=p4, legal_change=False)
    with database_engine().begin() as conn:
        conn.execute(text("""
            INSERT INTO source_observations
                (source_key,listing_url,observation_key,payload,content_hash,tender_id,legal_change_at)
            VALUES ('hll',:p5,'hll-known',CAST(:payload AS jsonb),'hll-p5',:id,clock_timestamp())
        """), {"p5": p5, "payload": json.dumps({
            "key": "hll-known", "reference": HLL_HP_REFERENCE, "url": HLL_HP_ISSUER_MIRROR, "linked_notices": [],
        }), "id": tid})
    assert _pending_holds() == {("listing_change", p5)}

    original_pdf = pdf([
        "Bid Number: " + HLL_HP_REFERENCE,
        "Item Category: Syringe Pump",
        "Consignee Address: KNH Shimla, Himachal Pradesh",
        "Closing Date: 09-12-2099 17:00:00",
    ])
    monkeypatch.setattr(worker, "retrieve_document", lambda _url: (original_pdf, "pdf"))

    hll_fetches = []

    def fake_fetch(kind, url, ref):
        if kind == "hll_listing":
            hll_fetches.append((url, ref))
            return [{
                "key": "hll-known", "reference": HLL_HP_REFERENCE, "url": HLL_HP_ISSUER_MIRROR,
                "listed_end_date": "2099-12-09", "linked_notices": [], "unreviewed_related_count": 0,
            }], "a" * 64
        if kind == "gem_status":
            return [{
                "reference": HLL_HP_REFERENCE, "url": HLL_HP_ORIGINAL_URL,
                "source_end_timestamp": "2099-12-09T17:00:00Z",
                "gem_amendment": {
                    "state": "none",
                    "url": "https://bidplus.gem.gov.in/public-bid-other-details/10213965",
                    "digest": "b" * 64,
                },
            }], "c" * 64
        pytest.fail(f"Unexpected listing kind: {kind}")

    monkeypatch.setattr(worker, "fetch_listing", fake_fetch)
    worker.enqueue(worker.VerificationRequest(tender_id=tid, action="verify"))
    run_to_finish(tid)
    # Both p/4 and p/5 steps ran, but HLL was crawled only ONCE thanks to the shared register cache key.
    assert len(hll_fetches) == 1
    assert _pending_holds() == set()
    with database_engine().connect() as conn:
        states = conn.execute(text("""
            SELECT url, state FROM verification_steps WHERE kind='hll_listing' ORDER BY url
        """)).all()
        assert states == [(p4, "complete"), (p5, "complete")]

