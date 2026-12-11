"""Regression tests for canonical Likely Active eligibility and fail-closed BOQ reconciliation."""
from hashlib import sha256
import json

import pytest
from sqlalchemy import text

from critical_app import overview
from critical_app.database import database_engine
from tests.test_foundation import migrate, test_schema


GEM_LISTING = "https://bidplus.gem.gov.in/all-bids"


def _seed_base(
    conn,
    *,
    reference: str,
    review_state: str = "review",
    procurement_status: str = "open",
    deadline: str | None = "2099-12-10 15:00:00+05:30",
    deadline_date: str | None = "2099-12-10",
    deadline_verified: bool = True,
    verification_age: str = "1 hour",
    target_region: str | None = "punjab",
    outside_delivery: bool = False,
    confirmed_category: str | None = None,
    candidate_category: str | None = "PATIENT_MONITORS",
    original_notes: list[str] | None = None,
    original_items: list[dict] | None = None,
    boq_csv: dict | None = None,
    boq_pdf: dict | None = None,
    extra_attachment: dict | None = None,
    pending_amendment: bool = False,
    pending_listing_change: bool = False,
):
    conn.execute(text("""
        INSERT INTO sources(key,name,url) VALUES ('gem','GeM All Bids',:url)
        ON CONFLICT (key) DO NOTHING
    """), {"url": GEM_LISTING})
    conn.execute(text("INSERT INTO scan_hosts(host) VALUES ('mkp.gem.gov.in') ON CONFLICT DO NOTHING"))
    bid_url = f"https://bidplus.gem.gov.in/showbidDocument/{abs(hash(reference)) % 9000000 + 1000000}"
    tid = conn.scalar(text(f"""
        INSERT INTO tenders(identity_namespace,official_id,verified_reference,title,source_key,url,
            review_state,procurement_status,deadline,deadline_date,deadline_verified,verification_at)
        VALUES ('gem:issuer-id:' || :ref,:ref,:ref,:ref,'gem',:url,:rev,:proc,
            CAST(:dl AS timestamptz),CAST(:dld AS date),:dlv,
            CASE WHEN :proc='open' THEN now() - interval '{verification_age}' ELSE NULL END)
        RETURNING id
    """), {
        "ref": reference, "url": bid_url, "rev": review_state, "proc": procurement_status,
        "dl": deadline, "dld": deadline_date, "dlv": deadline_verified,
    })

    obs_payload = {"reference": reference, "listed_end_date": deadline_date or "2099-12-10"}
    conn.execute(text("""
        INSERT INTO source_observations
            (source_key,listing_url,observation_key,payload,content_hash,tender_id,legal_change_at)
        VALUES ('gem',:listing,:key,CAST(:payload AS jsonb),:hash,:id,
                CASE WHEN :chg THEN clock_timestamp() ELSE NULL END)
    """), {
        "listing": GEM_LISTING, "key": f"obs:{reference}", "payload": json.dumps(obs_payload),
        "hash": sha256(reference.encode()).hexdigest(), "id": tid, "chg": pending_listing_change,
    })

    if candidate_category:
        conn.execute(text("""
            INSERT INTO tender_items(tender_id,item_key,description,category_key,classification,evidence,evidence_url)
            VALUES (:id,'listing:' || :cat,:cat,:cat,'review','Listing match',:listing)
        """), {"id": tid, "cat": candidate_category, "listing": GEM_LISTING})
    if confirmed_category:
        conn.execute(text("""
            INSERT INTO tender_items(tender_id,item_key,description,category_key,classification,evidence,evidence_url,quantity)
            VALUES (:id,'doc:confirmed:0','Confirmed device',:cat,'confirmed','Page 1',:url,5)
        """), {"id": tid, "cat": confirmed_category, "url": bid_url})

    if target_region:
        conn.execute(text("""
            INSERT INTO tender_regions(tender_id,region_key,evidence,evidence_url,automatically_verified)
            VALUES (:id,:reg,'Page 7 consignee',:url,true)
        """), {"id": tid, "reg": target_region, "url": bid_url})

    job_id = conn.scalar(text("""
        INSERT INTO verification_jobs(tender_id,action,state,finished_at)
        VALUES (:id,'verify','partial',now()) RETURNING id
    """), {"id": tid})

    if outside_delivery:
        conn.execute(text("""
            INSERT INTO verification_evidence
                (job_id,tender_id,field,value,location,excerpt,source_url,parser_version)
            VALUES (:job,:id,'delivery_outside','Gujarat','Page 7','Gujarat address',:url,'official-layout-13')
        """), {"job": job_id, "id": tid, "url": bid_url})

    if pending_amendment:
        conn.execute(text("""
            INSERT INTO verification_evidence
                (job_id,tender_id,field,value,location,excerpt,source_url,parser_version)
            VALUES (:job,:id,'gem_corrigendum_pending','Unresolved','GeM public corrigendum',
                    'Pending material review','https://bidplus.gem.gov.in/public-bid-other-details/999',
                    'official-layout-13')
        """), {"job": job_id, "id": tid})

    orig_digest = sha256(f"orig:{reference}".encode()).hexdigest()
    orig_findings = {
        "parser_version": "official-layout-13",
        "items": original_items or [],
        "fields": {"bid_reference": {"value": reference, "location": "Page 1"}},
        "notes": original_notes or [],
    }
    conn.execute(text("""
        INSERT INTO document_files(digest,kind,bytes,findings)
        VALUES (:digest,'pdf',1024,CAST(:findings AS jsonb))
    """), {"digest": orig_digest, "findings": json.dumps(orig_findings)})
    parent_doc_id = conn.scalar(text("""
        INSERT INTO tender_documents(tender_id,digest,filename,source_url,provenance)
        VALUES (:id,:digest,'original.pdf',:url,'official_retrieval') RETURNING id
    """), {"id": tid, "digest": orig_digest, "url": bid_url})

    def attach(spec, suffix):
        att_url = f"https://mkp.gem.gov.in/uploaded_documents/{reference.replace('/', '_')}/{suffix}"
        digest = None
        if spec.get("downloaded", True):
            digest = sha256(f"{reference}:{suffix}".encode()).hexdigest()
            findings = {
                "parser_version": "official-layout-13",
                "items": spec.get("items", []),
                "notes": spec.get("notes", []),
            }
            if "sheet_coverage" in spec:
                findings["sheet_coverage"] = spec["sheet_coverage"]
            conn.execute(text("""
                INSERT INTO document_files(digest,kind,bytes,findings)
                VALUES (:digest,:kind,256,CAST(:findings AS jsonb))
                ON CONFLICT (digest) DO NOTHING
            """), {"digest": digest, "kind": spec.get("kind", "csv"), "findings": json.dumps(findings)})
            conn.execute(text("""
                INSERT INTO tender_documents(tender_id,digest,filename,source_url,provenance)
                VALUES (:id,:digest,:fn,:url,'official_retrieval')
                ON CONFLICT DO NOTHING
            """), {"id": tid, "digest": digest, "fn": suffix, "url": att_url})
        att_id = conn.scalar(text("""
            INSERT INTO attachment_inspections
                (url,host,kind,role,priority,state,outcome,retrieval_state,extraction_state,verification_state,
                 access_requirement,relevant,digest)
            VALUES (:url,'mkp.gem.gov.in',:kind,:role,95,:state,:outcome,:rstate,:estate,'unresolved',
                    'public_robots_required',:rel,:digest)
            RETURNING id
        """), {
            "url": att_url,
            "kind": spec.get("kind", "csv"),
            "role": spec["role"],
            "state": spec.get("state", "manual"),
            "outcome": spec.get("outcome", "requires_manual_review"),
            "rstate": spec.get("retrieval_state", "downloaded" if spec.get("downloaded", True) else "pending"),
            "estate": spec.get("extraction_state", "extracted" if spec.get("downloaded", True) else "pending"),
            "rel": spec.get("relevant", False),
            "digest": digest,
        })
        conn.execute(text("""
            INSERT INTO attachment_parents(attachment_id,parent_document_id,page_number,priority)
            VALUES (:att,:parent,1,95)
        """), {"att": att_id, "parent": parent_doc_id})

    if boq_csv is not None:
        attach({"role": "boq_line_items", "kind": "csv", **boq_csv}, "boq.csv")
    if boq_pdf is not None:
        attach({"role": "boq_document", "kind": "pdf", **boq_pdf}, "boq.pdf")
    if extra_attachment is not None:
        attach(extra_attachment, "extra.doc")
    return tid


def test_complete_non_qualifying_boq_exits_likely_active_and_preserves_history(test_schema):
    migrate()
    with database_engine().begin() as conn:
        tid = _seed_base(
            conn,
            reference="GEM/2026/B/8304866",
            boq_csv={"items": [], "notes": [], "sheet_coverage": {"complete": True}},
            boq_pdf={"items": [], "notes": []},
        )

    with database_engine().connect() as conn:
        ov = overview.read_overview(conn)
        item = next(t for t in ov.tenders if t.key == tid)
        assert "likely_active" not in item.buckets
        assert "discovered" in item.buckets and "non_qualifying" in item.buckets
        assert "awaiting_verification" not in item.buckets
        assert item.primary_disposition == "non_qualifying"
        assert item.dimensions.equipment == "non_qualifying"
        assert item.status == "review"
        assert item.equipment_verification == "ambiguous"
        assert "Complete official BOQ and bid original established no qualifying critical-care equipment." in item.verification_reasons
        # Original observations, items, and documents remain completely preserved.
        assert conn.execute(text("SELECT count(*) FROM source_observations WHERE tender_id=:id"), {"id": tid}).scalar_one() == 1
        assert conn.execute(text("SELECT count(*) FROM tender_documents WHERE tender_id=:id"), {"id": tid}).scalar_one() == 3
        assert conn.execute(text("SELECT count(*) FROM tender_items WHERE tender_id=:id"), {"id": tid}).scalar_one() == 1


@pytest.mark.parametrize("case,kwargs", [
    ("no_boq_csv_yet", {"boq_csv": None, "boq_pdf": {"items": [], "notes": []}}),
    ("pending_boq_csv", {"boq_csv": {"downloaded": False, "state": "queued", "retrieval_state": "pending", "extraction_state": "pending"}}),
    ("capped_boq_sheet", {"boq_csv": {"items": [], "notes": ["Review was capped at 500 rows."], "sheet_coverage": {"complete": False}}}),
    ("unreadable_boq_pdf", {"boq_csv": {"items": [], "notes": []}, "boq_pdf": {"items": [], "notes": ["Page 2 has very little extractable text."]}}),
    ("primary_pdf_ocr_failure", {"original_notes": ["OCR failed on page 3."], "boq_csv": {"items": [], "notes": []}}),
    ("unsupported_extra_attachment", {"boq_csv": {"items": [], "notes": []}, "extra_attachment": {"role": "buyer_terms", "kind": "doc", "downloaded": False, "state": "manual", "retrieval_state": "pending", "extraction_state": "pending"}}),
    ("pending_material_amendment", {"boq_csv": {"items": [], "notes": []}, "pending_amendment": True}),
    ("pending_listing_change", {"boq_csv": {"items": [], "notes": []}, "pending_listing_change": True}),
])
def test_incomplete_or_amended_boq_stays_in_likely_active_fail_closed(test_schema, case, kwargs):
    migrate()
    with database_engine().begin() as conn:
        tid = _seed_base(conn, reference=f"GEM/2026/B/9000{abs(hash(case)) % 900 + 100}", **kwargs)

    with database_engine().connect() as conn:
        ov = overview.read_overview(conn)
        item = next(t for t in ov.tenders if t.key == tid)
        assert "likely_active" in item.buckets, f"Case {case} should stay fail-closed in likely_active"
        assert item.verification_reasons, f"Case {case} must expose explicit missing verification conditions"


def test_every_remaining_likely_active_tender_has_explicit_missing_verification_condition(test_schema):
    migrate()
    with database_engine().begin() as conn:
        # 1. Missing delivery geography
        t_geo = _seed_base(
            conn, reference="GEM/2026/B/8331601", review_state="confirmed",
            confirmed_category="PATIENT_MONITORS", target_region=None,
        )
        # 2. Missing equipment evidence (no BOQ inspected yet)
        t_equip = _seed_base(conn, reference="GEM/2026/B/8339337", target_region="punjab")
        # 3. Date-only deadline
        t_date = _seed_base(
            conn, reference="GEM/2026/B/8331602", review_state="confirmed",
            confirmed_category="VENTILATORS", deadline=None, deadline_verified=False,
        )
        # 4. Stale freshness check (>7 days)
        t_stale = _seed_base(
            conn, reference="GEM/2026/B/8331603", review_state="confirmed",
            confirmed_category="DEFIBRILLATORS", verification_age="10 days",
        )
        # 5. Confirmed item still in review_state='review'
        t_rev = _seed_base(
            conn, reference="GEM/2026/B/8331604", review_state="review",
            confirmed_category="C_ARM",
        )

    with database_engine().connect() as conn:
        ov = overview.read_overview(conn)
        by_key = {t.key: t for t in ov.tenders}
        for tid in (t_geo, t_equip, t_date, t_stale, t_rev):
            assert "likely_active" in by_key[tid].buckets
            assert len(by_key[tid].verification_reasons) >= 1
        assert "Delivery destination still needs confirmation." in by_key[t_geo].verification_reasons
        assert "Purchased equipment still needs document evidence." in by_key[t_equip].verification_reasons
        assert "The official deadline has a date without a published time." in by_key[t_date].verification_reasons
        assert "The official status check needs refreshing." in by_key[t_stale].verification_reasons
        assert "Equipment classification still awaits review confirmation." in by_key[t_rev].verification_reasons


def test_outside_target_and_reverse_auction_never_enter_likely_active(test_schema):
    migrate()
    with database_engine().begin() as conn:
        t_out = _seed_base(
            conn, reference="GEM/2026/B/8332182", review_state="confirmed",
            confirmed_category="INFUSION_PUMPS", target_region=None, outside_delivery=True,
        )
        t_ra = _seed_base(
            conn, reference="GEM/2026/R/780627", review_state="review",
            procurement_status="unknown", deadline=None, deadline_date=None, deadline_verified=False,
            target_region=None,
        )

    with database_engine().connect() as conn:
        ov = overview.read_overview(conn)
        by_key = {t.key: t for t in ov.tenders}
        assert "likely_active" not in by_key[t_out].buckets
        assert by_key[t_out].geography_verification == "outside_target"
        assert "likely_active" not in by_key[t_ra].buckets
