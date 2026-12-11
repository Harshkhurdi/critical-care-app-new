"""Regression tests for Phase 11 mutually exclusive primary dispositions and 5-dimension status model."""
from datetime import timedelta
from hashlib import sha256
import json

from sqlalchemy import text

from critical_app import overview
from critical_app.database import database_engine
from critical_app.submission_windows import record_submission_window
from tests.test_foundation import client, migrate, test_schema  # noqa: F401


GEM_LISTING = "https://bidplus.gem.gov.in/all-bids"


def _ensure_source(conn, key: str, name: str, url: str, status: str = "partial"):
    conn.execute(
        text(
            """
            INSERT INTO sources(key, name, url, status)
            VALUES (:key, :name, :url, :status)
            ON CONFLICT (key) DO UPDATE SET status = EXCLUDED.status
            """
        ),
        {"key": key, "name": name, "url": url, "status": status},
    )


def _seed_tender(
    conn,
    *,
    reference: str,
    source_key: str = "gem",
    source_name: str = "GeM All Bids",
    source_url: str = GEM_LISTING,
    source_status: str = "partial",
    url: str | None = None,
    review_state: str = "review",
    procurement_status: str = "unknown",
    deadline: str | None = "2099-12-10 15:00:00+05:30",
    deadline_date: str | None = "2099-12-10",
    deadline_verified: bool = True,
    verification_age: str | None = "1 hour",
    first_seen_age: str = "1 day",
    auto_verification_conflict: bool = False,
    target_region: str | None = None,
    outside_delivery: bool = False,
    confirmed_category: str | None = None,
    candidate_category: str | None = "PATIENT_MONITORS",
    with_official_doc: bool = True,
    with_non_qualifying_boq: bool = False,
    pending_boq: bool = False,
    pending_amendment: bool = False,
    published_material_amendment: bool = False,
    superseding_buyer_terms: bool = False,
    buyer_clarification_evidence: bool = False,
    pending_listing_change: bool = False,
    job_state: str | None = "partial",
    job_code: str | None = None,
    with_gem_listing: bool = False,
    upcoming_window: bool = False,
):
    _ensure_source(conn, source_key, source_name, source_url, source_status)
    conn.execute(text("INSERT INTO scan_hosts(host) VALUES ('mkp.gem.gov.in') ON CONFLICT DO NOTHING"))
    notice_url = url or f"https://bidplus.gem.gov.in/showbidDocument/{abs(hash(reference)) % 9000000 + 1000000}"
    verif_sql = f"now() - interval '{verification_age}'" if verification_age else "NULL"
    tid = conn.scalar(
        text(
            f"""
            INSERT INTO tenders(
                identity_namespace, official_id, verified_reference, title, source_key, url,
                review_state, procurement_status, deadline, deadline_date, deadline_verified,
                verification_at, first_seen, auto_verification_conflict
            )
            VALUES (
                :ns, :ref, :vref, :title, :src, :url,
                :rev, :proc, CAST(:dl AS timestamptz), CAST(:dld AS date), :dlv,
                {verif_sql}, now() - interval '{first_seen_age}', :conflict
            )
            RETURNING id
            """
        ),
        {
            "ns": f"{source_key}:test:{reference}",
            "ref": reference,
            "vref": None if source_status == "disabled" else reference,
            "title": f"Tender {reference}",
            "src": source_key,
            "url": notice_url,
            "rev": review_state,
            "proc": procurement_status,
            "dl": deadline,
            "dld": deadline_date,
            "dlv": deadline_verified,
            "conflict": auto_verification_conflict,
        },
    )

    if with_gem_listing or pending_listing_change:
        obs_payload = {"reference": reference, "listed_end_date": deadline_date or "2099-12-10"}
        conn.execute(
            text(
                """
                INSERT INTO source_observations
                    (source_key, listing_url, observation_key, payload, content_hash, tender_id, legal_change_at)
                VALUES (:src, :listing, :key, CAST(:payload AS jsonb), :hash, :id,
                        CASE WHEN :chg THEN clock_timestamp() ELSE NULL END)
                """
            ),
            {
                "src": "gem" if with_gem_listing else source_key,
                "listing": GEM_LISTING if with_gem_listing else source_url,
                "key": f"obs:{reference}",
                "payload": json.dumps(obs_payload),
                "hash": sha256(reference.encode()).hexdigest(),
                "id": tid,
                "chg": pending_listing_change,
            },
        )

    if candidate_category:
        conn.execute(
            text(
                """
                INSERT INTO tender_items(tender_id, item_key, description, category_key, classification, evidence, evidence_url)
                VALUES (:id, 'listing:' || :cat, :cat, :cat, 'review', 'Listing match', :url)
                """
            ),
            {"id": tid, "cat": candidate_category, "url": source_url},
        )

    if confirmed_category:
        conn.execute(
            text(
                """
                INSERT INTO tender_items(tender_id, item_key, description, category_key, classification, evidence, evidence_url, quantity)
                VALUES (:id, 'doc:confirmed:0', 'Confirmed device', :cat, 'confirmed', 'Page 1', :url, 5)
                """
            ),
            {"id": tid, "cat": confirmed_category, "url": notice_url},
        )

    if target_region:
        conn.execute(
            text(
                """
                INSERT INTO tender_regions(tender_id, region_key, evidence, evidence_url, automatically_verified)
                VALUES (:id, :reg, 'Page 7 consignee', :url, false)
                """
            ),
            {"id": tid, "reg": target_region, "url": notice_url},
        )

    job_id = None
    if job_state is not None:
        if job_state == "running":
            job_id = conn.scalar(
                text(
                    """
                    INSERT INTO verification_jobs(
                        tender_id, action, state, error_code, started_at, finished_at, lease_token, lease_until
                    )
                    VALUES (
                        :id, 'verify', 'running', :code, now(), NULL, gen_random_uuid(), now() + interval '5 minutes'
                    )
                    RETURNING id
                    """
                ),
                {"id": tid, "code": job_code},
            )
        elif job_state == "queued":
            job_id = conn.scalar(
                text(
                    """
                    INSERT INTO verification_jobs(tender_id, action, state, error_code, finished_at)
                    VALUES (:id, 'verify', 'queued', :code, NULL)
                    RETURNING id
                    """
                ),
                {"id": tid, "code": job_code},
            )
        else:
            job_id = conn.scalar(
                text(
                    """
                    INSERT INTO verification_jobs(tender_id, action, state, error_code, finished_at)
                    VALUES (:id, 'verify', :state, :code, now())
                    RETURNING id
                    """
                ),
                {"id": tid, "state": job_state, "code": job_code},
            )

    def add_evidence(field: str, value: str, excerpt: str, ev_url: str | None = None):
        nonlocal job_id
        if job_id is None:
            job_id = conn.scalar(
                text("INSERT INTO verification_jobs(tender_id, action, state, finished_at) VALUES (:id, 'verify', 'partial', now()) RETURNING id"),
                {"id": tid},
            )
        conn.execute(
            text(
                """
                INSERT INTO verification_evidence
                    (job_id, tender_id, field, value, location, excerpt, source_url, parser_version)
                VALUES (:job, :id, :field, :value, 'Page 1', :excerpt, :url, 'official-layout-14')
                """
            ),
            {"job": job_id, "id": tid, "field": field, "value": value, "excerpt": excerpt, "url": ev_url or notice_url},
        )

    if outside_delivery:
        add_evidence("delivery_outside", "Gujarat", "Gujarat consignee address")
    if pending_amendment:
        add_evidence(
            "gem_corrigendum_pending",
            "Unresolved",
            "Pending material review",
            f"https://bidplus.gem.gov.in/bidding/bid/viewCorrigendum/{abs(hash(reference)) % 9000000 + 100000}",
        )
    if published_material_amendment:
        add_evidence("published_material_amendment", "2026-11-27 13:50:11", "Dated downloadable corrigendum")
    if superseding_buyer_terms:
        add_evidence("superseding_buyer_terms", f"{reference}-C3", "Following terms and conditions supersede all existing Buyer added Bid Specific Terms")
    if buyer_clarification_evidence:
        add_evidence("buyer_clarification", "Open clarification questions", "Awaiting buyer clarification on revised ATC clauses")

    parent_doc_id = None
    if with_official_doc:
        orig_digest = sha256(f"orig:{reference}".encode()).hexdigest()
        orig_findings = {
            "parser_version": "official-layout-14",
            "items": [],
            "fields": {"bid_reference": {"value": reference, "location": "Page 1"}},
            "notes": [],
        }
        conn.execute(
            text(
                """
                INSERT INTO document_files(digest, kind, bytes, findings)
                VALUES (:digest, 'pdf', 1024, CAST(:findings AS jsonb))
                ON CONFLICT (digest) DO NOTHING
                """
            ),
            {"digest": orig_digest, "findings": json.dumps(orig_findings)},
        )
        parent_doc_id = conn.scalar(
            text(
                """
                INSERT INTO tender_documents(tender_id, digest, filename, source_url, provenance)
                VALUES (:id, :digest, 'original.pdf', :url, 'official_retrieval')
                RETURNING id
                """
            ),
            {"id": tid, "digest": orig_digest, "url": notice_url},
        )

    if (with_non_qualifying_boq or pending_boq) and parent_doc_id is not None:
        boq_url = f"https://mkp.gem.gov.in/uploaded_documents/{reference.replace('/', '_')}/boq.csv"
        boq_digest = None
        if not pending_boq:
            boq_digest = sha256(f"boq:{reference}".encode()).hexdigest()
            boq_findings = {"parser_version": "official-layout-14", "items": [], "notes": [], "sheet_coverage": {"complete": True}}
            conn.execute(
                text(
                    """
                    INSERT INTO document_files(digest, kind, bytes, findings)
                    VALUES (:digest, 'csv', 256, CAST(:findings AS jsonb))
                    ON CONFLICT (digest) DO NOTHING
                    """
                ),
                {"digest": boq_digest, "findings": json.dumps(boq_findings)},
            )
            conn.execute(
                text(
                    """
                    INSERT INTO tender_documents(tender_id, digest, filename, source_url, provenance)
                    VALUES (:id, :digest, 'boq.csv', :url, 'official_retrieval')
                    ON CONFLICT DO NOTHING
                    """
                ),
                {"id": tid, "digest": boq_digest, "url": boq_url},
            )
        att_id = conn.scalar(
            text(
                """
                INSERT INTO attachment_inspections
                    (url, host, kind, role, priority, state, outcome, retrieval_state, extraction_state,
                     verification_state, access_requirement, relevant, digest)
                VALUES (:url, 'mkp.gem.gov.in', 'csv', 'boq_line_items', 95, :state, 'requires_manual_review',
                        :rstate, :estate, 'unresolved', 'public_robots_required', false, :digest)
                RETURNING id
                """
            ),
            {
                "url": boq_url,
                "state": "queued" if pending_boq else "manual",
                "rstate": "pending" if pending_boq else "downloaded",
                "estate": "pending" if pending_boq else "extracted",
                "digest": boq_digest,
            },
        )
        conn.execute(
            text("INSERT INTO attachment_parents(attachment_id, parent_document_id, page_number, priority) VALUES (:att, :parent, 1, 95)"),
            {"att": att_id, "parent": parent_doc_id},
        )

    if upcoming_window:
        row = conn.execute(text("SELECT * FROM tenders WHERE id = :id"), {"id": tid}).mappings().one()
        now = conn.scalar(text("SELECT now()"))
        closes_at = row["deadline"] or (now + timedelta(days=10))
        record_submission_window(
            conn,
            row,
            reference=reference,
            source_url=notice_url,
            digest=sha256(f"win:{reference}".encode()).hexdigest(),
            location="Critical Dates",
            observed_at=now,
            opens_at=now + timedelta(days=2),
            closes_at=closes_at,
        )

    return tid


def test_mutually_exclusive_dispositions_and_sql_api_parity(test_schema, client):
    migrate()
    with database_engine().begin() as conn:
        # 1. verified_active
        _seed_tender(
            conn, reference="GEM/2026/B/1000001", review_state="confirmed", procurement_status="open",
            confirmed_category="VENTILATORS", target_region="punjab",
        )
        # 2. verified_upcoming
        _seed_tender(
            conn, reference="GEM/2026/B/1000002", review_state="confirmed", procurement_status="open",
            confirmed_category="C_ARM", target_region="himachal-pradesh", upcoming_window=True,
        )
        # 3. published_upcoming (portal currently in maintenance redirect)
        _seed_tender(
            conn, reference="2026_GMCC_148679_1", source_key="hp-etenders", source_name="HP eTenders",
            source_url="https://hptenders.gov.in/nicgep/app", url="https://hptenders.gov.in/nicgep/app",
            review_state="review", procurement_status="unknown", deadline=None, deadline_date=None,
            deadline_verified=False, with_official_doc=False, upcoming_window=True,
            job_state="partial", job_code="REDIRECT_DISALLOWED",
        )
        # 4. likely_active
        _seed_tender(
            conn, reference="GEM/2026/B/1000004", review_state="confirmed", procurement_status="open",
            confirmed_category="PATIENT_MONITORS", target_region=None, with_gem_listing=True,
        )
        # 5. cancelled
        _seed_tender(
            conn, reference="GEM/2026/B/1000005", review_state="confirmed", procurement_status="cancelled",
            confirmed_category="VENTILATORS", target_region="jammu-and-kashmir",
        )
        # 6. expired
        _seed_tender(
            conn, reference="GEM/2026/B/1000006", review_state="confirmed", procurement_status="open",
            deadline="2020-01-10 15:00:00+05:30", deadline_date="2020-01-10",
            confirmed_category="DEFIBRILLATORS", target_region="punjab",
        )
        # 7. reverse_auction (with unknown deadline -> tests overlap!)
        _seed_tender(
            conn, reference="GEM/2026/R/780999", review_state="review", procurement_status="unknown",
            deadline=None, deadline_date=None, deadline_verified=False, job_code="RA_STAGE_UNVERIFIED",
        )
        # 8. outside_target (confirmed equipment outside 6 regions)
        _seed_tender(
            conn, reference="GEM/2026/B/1000008", review_state="confirmed", procurement_status="open",
            confirmed_category="INFUSION_PUMPS", outside_delivery=True,
        )
        # 9. non_qualifying (complete official BOQ with zero critical-care devices)
        _seed_tender(
            conn, reference="GEM/2026/B/1000009", review_state="review", procurement_status="open",
            target_region="punjab", with_non_qualifying_boq=True,
        )
        # 10. human_review (published material amendment hold)
        _seed_tender(
            conn, reference="GEM/2026/B/1000010", review_state="confirmed", procurement_status="unknown",
            confirmed_category="DEFIBRILLATORS", target_region="jammu-and-kashmir",
            pending_amendment=True, published_material_amendment=True, job_code="MATERIAL_AMENDMENT_REVIEW",
        )
        # 11. buyer_clarification (superseding buyer terms on future bid)
        _seed_tender(
            conn, reference="GEM/2026/B/1000011", review_state="confirmed", procurement_status="unknown",
            confirmed_category="INFUSION_PUMPS", target_region="uttarakhand",
            pending_amendment=True, superseding_buyer_terms=True, job_code="MATERIAL_AMENDMENT_REVIEW",
        )
        # 12. external_blocked (user-disabled source PDF notice with unknown deadline)
        _seed_tender(
            conn, reference="GeM-Bidding-9925584.pdf", source_key="disabled-source", source_name="Disabled Portal", source_status="disabled",
            source_url="https://aiimsjammu.edu.in/tender", url="https://aiimsjammu.edu.in/GeM-Bidding-9925584.pdf",
            review_state="review", procurement_status="unknown", deadline=None, deadline_date=None,
            deadline_verified=False, with_official_doc=False, job_state=None,
        )
        # 13. awaiting_verification (genuinely unfinished candidate with unknown deadline)
        _seed_tender(
            conn, reference="HLL/TEST/2026/01", source_key="hll", source_name="HLL Lifecare",
            source_url="https://www.lifecarehll.com/tender", url="https://www.lifecarehll.com/tender/view/1",
            review_state="review", procurement_status="unknown", deadline=None, deadline_date=None,
            deadline_verified=False, target_region="himachal-pradesh", job_code="ITEM_UNCONFIRMED",
        )
        # 14. excluded duplicate mirror
        _seed_tender(
            conn, reference="GEM/2026/B/1000014", review_state="excluded", procurement_status="unknown",
            deadline=None, deadline_date=None, deadline_verified=False, with_official_doc=False,
        )

    response = client.get("/overview")
    assert response.status_code == 200
    data = response.json()

    # Exact 13 mutually exclusive primary dispositions summing to discovered (13).
    assert set(data["disposition_counts"].keys()) == set(overview.PRIMARY_DISPOSITIONS)
    assert all(data["disposition_counts"][key] == 1 for key in overview.PRIMARY_DISPOSITIONS)
    assert sum(data["disposition_counts"].values()) == data["buckets"]["discovered"] == 13
    assert data["buckets"]["excluded"] == 1
    assert data["buckets"]["discovered"] + data["buckets"]["excluded"] == len(data["tenders"]) == 14

    # Bucket parity: every key in buckets matches exact count of tenders carrying that bucket.
    assert set(data["buckets"].keys()) == set(overview.REGISTER_BUCKETS)
    for bucket_key, expected_count in data["buckets"].items():
        actual_count = sum(bucket_key in row["buckets"] for row in data["tenders"])
        assert actual_count == expected_count, f"Bucket mismatch for {bucket_key}: {actual_count} != {expected_count}"
    for disp in overview.PRIMARY_DISPOSITIONS:
        assert data["disposition_counts"][disp] == data["buckets"][disp]

    # Confirmed equipment vs target-region confirmed & backward-compatible confirmed_relevant.
    # Confirmed equipment: 1000001, 1000002, 1000004 (unverified geo), 1000005, 1000006, 1000008 (outside), 1000010, 1000011 = 8
    # Target-region confirmed: 1000001, 1000002, 1000005, 1000006, 1000010, 1000011 = 6
    assert data["confirmed_relevant"] == data["confirmed_equipment"] == 8
    assert data["target_region_confirmed"] == 6

    # SQL / API parity checks.
    with database_engine().connect() as conn:
        sql_active = conn.scalar(text("SELECT count(*) FROM active_tenders"))
        sql_upcoming = conn.scalar(text("SELECT count(*) FROM upcoming_tenders"))
        sql_discovered = conn.scalar(text("SELECT count(*) FROM tenders WHERE review_state <> 'excluded'"))
        sql_excluded = conn.scalar(text("SELECT count(*) FROM tenders WHERE review_state = 'excluded'"))
        ov_direct = overview.read_overview(conn)
    assert data["counts"]["active"] == data["buckets"]["verified_active"] == sql_active == 1
    assert data["buckets"]["verified_upcoming"] == sql_upcoming == 1
    assert data["buckets"]["discovered"] == sql_discovered == 13
    assert data["buckets"]["excluded"] == sql_excluded == 1
    assert data["buckets"]["recently_discovered"] == data["coverage"]["newly_discovered"] == 13
    assert data["disposition_counts"] == ov_direct.disposition_counts
    assert data["buckets"] == ov_direct.buckets

    by_id = {row["id"]: row for row in data["tenders"]}
    assert by_id["GEM/2026/B/1000001"]["primary_disposition"] == "verified_active"
    assert by_id["GEM/2026/B/1000001"]["dimensions"] == {
        "equipment": "confirmed", "geography": "target_verified",
        "lifecycle": "open", "workflow": "verified", "legal": "cleared",
    }
    assert by_id["GEM/2026/B/1000002"]["primary_disposition"] == "verified_upcoming"
    assert by_id["GEM/2026/B/1000002"]["dimensions"]["workflow"] == "verified"
    assert by_id["2026_GMCC_148679_1"]["primary_disposition"] == "published_upcoming"
    assert by_id["2026_GMCC_148679_1"]["dimensions"]["lifecycle"] == "upcoming"
    assert by_id["2026_GMCC_148679_1"]["dimensions"]["workflow"] == "external_blocked"
    assert "awaiting_verification" not in by_id["2026_GMCC_148679_1"]["buckets"]
    assert by_id["GEM/2026/B/1000004"]["primary_disposition"] == "likely_active"
    assert by_id["GEM/2026/B/1000004"]["dimensions"]["workflow"] == "pending_verification"
    assert by_id["GEM/2026/B/1000005"]["primary_disposition"] == "cancelled"
    assert by_id["GEM/2026/B/1000006"]["primary_disposition"] == "expired"
    assert by_id["GEM/2026/R/780999"]["primary_disposition"] == "reverse_auction"
    assert by_id["GEM/2026/B/1000008"]["primary_disposition"] == "outside_target"
    assert by_id["GEM/2026/B/1000009"]["primary_disposition"] == "non_qualifying"
    assert by_id["GEM/2026/B/1000009"]["dimensions"]["equipment"] == "non_qualifying"
    assert by_id["GEM/2026/B/1000010"]["primary_disposition"] == "human_review"
    assert by_id["GEM/2026/B/1000011"]["primary_disposition"] == "buyer_clarification"
    assert by_id["GeM-Bidding-9925584.pdf"]["primary_disposition"] == "external_blocked"
    assert "source_disabled" in by_id["GeM-Bidding-9925584.pdf"]["secondary_badges"]
    assert by_id["HLL/TEST/2026/01"]["primary_disposition"] == "awaiting_verification"
    assert by_id["GEM/2026/B/1000014"]["primary_disposition"] == "excluded"
    assert by_id["GEM/2026/B/1000014"]["buckets"] == ["excluded"]


def test_outside_target_excluded_from_awaiting_verification_even_with_holds(test_schema):
    migrate()
    with database_engine().begin() as conn:
        t_clean = _seed_tender(
            conn, reference="GEM/2026/B/2000001", review_state="confirmed", procurement_status="open",
            confirmed_category="VENTILATORS", outside_delivery=True,
        )
        t_amended = _seed_tender(
            conn, reference="GEM/2026/B/2000002", review_state="confirmed", procurement_status="unknown",
            confirmed_category="PATIENT_MONITORS", outside_delivery=True,
            pending_amendment=True, published_material_amendment=True, job_code="MATERIAL_AMENDMENT_REVIEW",
        )
        t_ambig = _seed_tender(
            conn, reference="GEM/2026/B/2000003", review_state="review", procurement_status="open",
            deadline="2020-01-01 12:00:00+05:30", deadline_date="2020-01-01",
            outside_delivery=True, pending_listing_change=True,
        )

    with database_engine().connect() as conn:
        ov = overview.read_overview(conn)
    assert ov.buckets["awaiting_verification"] == 0
    assert ov.buckets["human_review"] == 0
    assert ov.buckets["likely_active"] == 0
    assert ov.buckets["outside_target"] == 3
    assert ov.disposition_counts["outside_target"] == 3
    assert sum(ov.disposition_counts.values()) == ov.buckets["discovered"] == 3
    assert ov.confirmed_equipment == ov.confirmed_relevant == 2
    assert ov.target_region_confirmed == 0

    by_key = {t.key: t for t in ov.tenders}
    for tid in (t_clean, t_amended, t_ambig):
        row = by_key[tid]
        assert row.primary_disposition == "outside_target"
        assert "outside_target" in row.buckets
        assert "awaiting_verification" not in row.buckets
        assert row.dimensions.geography == "outside_target"
        assert row.dimensions.workflow == "resolved_out_of_scope"
    assert by_key[t_amended].dimensions.legal == "amendment_review"
    assert by_key[t_ambig].dimensions.legal == "listing_change_pending"


def test_non_qualifying_disposition_fail_closed_and_excluded_from_awaiting_verification(test_schema):
    migrate()
    with database_engine().begin() as conn:
        t_complete = _seed_tender(
            conn, reference="GEM/2026/B/3000001", review_state="review", procurement_status="open",
            target_region="punjab", with_non_qualifying_boq=True, with_gem_listing=True,
        )
        t_pending = _seed_tender(
            conn, reference="GEM/2026/B/3000002", review_state="review", procurement_status="open",
            target_region="punjab", pending_boq=True, with_gem_listing=True,
        )

    with database_engine().connect() as conn:
        ov = overview.read_overview(conn)
    by_key = {t.key: t for t in ov.tenders}

    assert by_key[t_complete].primary_disposition == "non_qualifying"
    assert "non_qualifying" in by_key[t_complete].buckets
    assert "awaiting_verification" not in by_key[t_complete].buckets
    assert "likely_active" not in by_key[t_complete].buckets
    assert by_key[t_complete].dimensions.equipment == "non_qualifying"
    assert by_key[t_complete].dimensions.workflow == "resolved_out_of_scope"

    # Incomplete BOQ must fail closed and NOT be classified as non_qualifying.
    assert by_key[t_pending].primary_disposition == "likely_active"
    assert "non_qualifying" not in by_key[t_pending].buckets
    assert by_key[t_pending].dimensions.equipment == "ambiguous"
    assert ov.buckets["non_qualifying"] == 1
    assert ov.buckets["awaiting_verification"] == 0


def test_reverse_auction_and_cancelled_dispositions_and_precedence(test_schema):
    migrate()
    with database_engine().begin() as conn:
        t_ra_id = _seed_tender(
            conn, reference="GEM/2026/R/775309", review_state="review", procurement_status="unknown",
            deadline=None, deadline_date=None, deadline_verified=False,
        )
        t_ra_url = _seed_tender(
            conn, reference="RA-DOC-100", url="https://bidplus.gem.gov.in/showradocumentPdf/10241344",
            review_state="review", procurement_status="unknown",
            deadline=None, deadline_date=None, deadline_verified=False,
        )
        t_cancelled = _seed_tender(
            conn, reference="GEM/2026/B/7610104", review_state="confirmed", procurement_status="cancelled",
            confirmed_category="VENTILATORS", target_region="jammu-and-kashmir",
        )
        t_cancelled_ra = _seed_tender(
            conn, reference="GEM/2026/R/775999", review_state="review", procurement_status="cancelled",
            deadline=None, deadline_date=None, deadline_verified=False,
        )

    with database_engine().connect() as conn:
        ov = overview.read_overview(conn)
    by_key = {t.key: t for t in ov.tenders}

    for tid in (t_ra_id, t_ra_url):
        assert by_key[tid].primary_disposition == "reverse_auction"
        assert "reverse_auction" in by_key[tid].buckets
        assert "awaiting_verification" not in by_key[tid].buckets
        assert by_key[tid].dimensions.lifecycle == "reverse_auction"
        assert by_key[tid].dimensions.workflow == "resolved_out_of_scope"

    assert by_key[t_cancelled].primary_disposition == "cancelled"
    assert "cancelled" in by_key[t_cancelled].buckets
    assert "awaiting_verification" not in by_key[t_cancelled].buckets
    assert by_key[t_cancelled].dimensions.lifecycle == "cancelled"

    # Cancelled takes precedence over reverse_auction.
    assert by_key[t_cancelled_ra].primary_disposition == "cancelled"
    assert "reverse_auction" not in by_key[t_cancelled_ra].buckets
    assert ov.buckets["reverse_auction"] == 2
    assert ov.buckets["cancelled"] == 2
    assert ov.buckets["awaiting_verification"] == 0
    assert sum(ov.disposition_counts.values()) == ov.buckets["discovered"] == 4


def test_deadline_unknown_overlap_accuracy(test_schema):
    migrate()
    with database_engine().begin() as conn:
        # 1. Disabled source PDF (external_blocked + deadline_unknown)
        t_jammu = _seed_tender(
            conn, reference="Final-GeM-Bidding-10137208.pdf", source_key="disabled-source", source_name="Disabled Portal", source_status="disabled",
            source_url="https://aiimsjammu.edu.in/tender", url="https://aiimsjammu.edu.in/Final-GeM-Bidding-10137208.pdf",
            deadline=None, deadline_date=None, deadline_verified=False, with_official_doc=False, job_state=None,
        )
        # 2. GeM RA (reverse_auction + deadline_unknown)
        t_ra = _seed_tender(
            conn, reference="GEM/2026/R/780599", deadline=None, deadline_date=None, deadline_verified=False,
        )
        # 3. Unfinished HLL candidate (awaiting_verification + deadline_unknown)
        t_hll = _seed_tender(
            conn, reference="HLL/MGPS/2026", source_key="hll", source_name="HLL Lifecare",
            source_url="https://www.lifecarehll.com/tender", url="https://www.lifecarehll.com/tender/view/2",
            deadline=None, deadline_date=None, deadline_verified=False, target_region="himachal-pradesh",
        )
        # 4. Published upcoming (submission window -> NOT deadline_unknown)
        t_up = _seed_tender(
            conn, reference="2026_GMCC_999", source_key="hp-etenders", source_name="HP eTenders",
            source_url="https://hptenders.gov.in/nicgep/app", url="https://hptenders.gov.in/nicgep/app",
            deadline=None, deadline_date=None, deadline_verified=False, with_official_doc=False, upcoming_window=True,
        )
        # 5. Excluded without deadline (excluded -> NOT deadline_unknown)
        t_ex = _seed_tender(
            conn, reference="EXCL-NO-DL", review_state="excluded",
            deadline=None, deadline_date=None, deadline_verified=False, with_official_doc=False,
        )

    with database_engine().connect() as conn:
        ov = overview.read_overview(conn)
    by_key = {t.key: t for t in ov.tenders}

    assert ov.buckets["deadline_unknown"] == 3
    assert ov.buckets["external_blocked"] == 1
    assert ov.buckets["reverse_auction"] == 1
    assert ov.buckets["awaiting_verification"] == 1
    assert ov.buckets["published_upcoming"] == 1
    assert sum(ov.disposition_counts.values()) == ov.buckets["discovered"] == 4

    for tid in (t_jammu, t_ra, t_hll):
        assert "deadline_unknown" in by_key[tid].buckets
        assert "deadline_unknown" in by_key[tid].secondary_badges
        assert by_key[tid].deadline_verification == "unknown"
    assert "deadline_unknown" not in by_key[t_up].buckets
    assert by_key[t_up].deadline_verification == "published_window"
    assert by_key[t_ex].buckets == ["excluded"]


def test_human_review_buyer_clarification_and_external_blocked_separation(test_schema):
    migrate()
    with database_engine().begin() as conn:
        # Buyer clarification via superseding buyer terms on future bid
        t_bc_terms = _seed_tender(
            conn, reference="GEM/2026/B/8005002", review_state="confirmed", procurement_status="unknown",
            confirmed_category="INFUSION_PUMPS", target_region="uttarakhand",
            pending_amendment=True, superseding_buyer_terms=True, job_code="MATERIAL_AMENDMENT_REVIEW",
        )
        # Buyer clarification via explicit evidence field
        t_bc_ev = _seed_tender(
            conn, reference="GEM/2026/B/8005099", review_state="confirmed", procurement_status="unknown",
            confirmed_category="VENTILATORS", target_region="punjab",
            buyer_clarification_evidence=True,
        )
        # Human review via published material amendment hold
        t_hr_mat = _seed_tender(
            conn, reference="GEM/2026/B/8064986", review_state="confirmed", procurement_status="unknown",
            confirmed_category="DEFIBRILLATORS", target_region="jammu-and-kashmir",
            pending_amendment=True, published_material_amendment=True, job_code="MATERIAL_AMENDMENT_REVIEW",
        )
        # Human review via conflicting deadline evidence
        t_hr_conf = _seed_tender(
            conn, reference="GEM/2026/B/8015198", review_state="confirmed", procurement_status="unknown",
            confirmed_category="C_ARM", target_region="uttarakhand",
            auto_verification_conflict=True,
        )
        # Historical past-deadline superseding terms + conflict -> human_review (not active buyer_clarification)
        t_hr_past_sup = _seed_tender(
            conn, reference="GEM/2026/B/7060078", review_state="confirmed", procurement_status="unknown",
            deadline="2026-03-03 11:00:00+05:30", deadline_date="2026-03-03",
            confirmed_category="VENTILATORS", target_region="himachal-pradesh",
            auto_verification_conflict=True, pending_amendment=True, superseding_buyer_terms=True,
            job_code="MATERIAL_AMENDMENT_REVIEW",
        )
        # External blocked via CAPTCHA_REQUIRED
        t_ext_cap = _seed_tender(
            conn, reference="CAP-001", source_key="punjab-eproc", source_name="Punjab eProcurement",
            source_url="https://eproc.punjab.gov.in/nicgep/app", url="https://eproc.punjab.gov.in/nicgep/app",
            job_state="blocked", job_code="CAPTCHA_REQUIRED", with_official_doc=False,
        )
        # External blocked via manual_only source without automatic route
        t_ext_manual = _seed_tender(
            conn, reference="MAN-001", source_key="pgimer-chandigarh", source_name="PGIMER Chandigarh",
            source_url="https://pgimer.edu.in/tenders", url="https://pgimer.edu.in/tenders/1",
            source_status="manual_only", with_official_doc=False, job_state=None,
        )
        # External blocked via blocked host in scan_hosts
        conn.execute(
            text("INSERT INTO scan_hosts(host, block_code) VALUES ('blocked.example.gov.in', 'ROBOTS_DISALLOWED') ON CONFLICT (host) DO UPDATE SET block_code='ROBOTS_DISALLOWED'")
        )
        t_ext_host = _seed_tender(
            conn, reference="HOST-001", source_key="hll", source_name="HLL Lifecare",
            source_url="https://www.lifecarehll.com/tender", url="https://blocked.example.gov.in/notice/1",
            with_official_doc=False, job_state="partial", job_code=None,
        )
        # Transient TIMEOUT stays in awaiting_verification (NOT external_blocked!)
        t_transient = _seed_tender(
            conn, reference="GEM/2026/B/4000001", review_state="review", procurement_status="unknown",
            job_state="partial", job_code="TIMEOUT",
        )
        # Running verification job shows workflow == in_progress and stays in awaiting_verification
        t_running = _seed_tender(
            conn, reference="GEM/2026/B/4000002", review_state="review", procurement_status="unknown",
            job_state="running", job_code=None,
        )

    with database_engine().connect() as conn:
        ov = overview.read_overview(conn)
    by_key = {t.key: t for t in ov.tenders}

    for tid in (t_bc_terms, t_bc_ev):
        assert by_key[tid].primary_disposition == "buyer_clarification"
        assert by_key[tid].dimensions.workflow == "buyer_clarification"
        assert by_key[tid].dimensions.legal == "buyer_clarification"
    for tid in (t_hr_mat, t_hr_conf, t_hr_past_sup):
        assert by_key[tid].primary_disposition == "human_review"
        assert by_key[tid].dimensions.workflow == "human_review"
    assert by_key[t_hr_conf].dimensions.legal == "conflict"
    assert by_key[t_hr_mat].dimensions.legal == "amendment_review"

    for tid in (t_ext_cap, t_ext_manual, t_ext_host):
        assert by_key[tid].primary_disposition == "external_blocked"
        assert by_key[tid].dimensions.workflow == "external_blocked"
        assert "awaiting_verification" not in by_key[tid].buckets

    assert by_key[t_transient].primary_disposition == "awaiting_verification"
    assert by_key[t_transient].dimensions.workflow == "pending_verification"
    assert by_key[t_running].primary_disposition == "awaiting_verification"
    assert by_key[t_running].dimensions.workflow == "in_progress"
    assert "verification_in_progress" in by_key[t_running].secondary_badges

    assert ov.buckets["buyer_clarification"] == 2
    assert ov.buckets["human_review"] == 3
    assert ov.buckets["external_blocked"] == 3
    assert ov.buckets["awaiting_verification"] == 2
    assert sum(ov.disposition_counts.values()) == ov.buckets["discovered"] == 10


def test_verified_active_strictness_unchanged(test_schema):
    migrate()
    with database_engine().begin() as conn:
        # Compliant tender -> verified_active
        t_ok = _seed_tender(
            conn, reference="GEM/2026/B/5000001", review_state="confirmed", procurement_status="open",
            confirmed_category="VENTILATORS", target_region="punjab",
        )
        # Missing region
        t_no_geo = _seed_tender(
            conn, reference="GEM/2026/B/5000002", review_state="confirmed", procurement_status="open",
            confirmed_category="VENTILATORS", target_region=None,
        )
        # Outside region
        t_out = _seed_tender(
            conn, reference="GEM/2026/B/5000003", review_state="confirmed", procurement_status="open",
            confirmed_category="VENTILATORS", outside_delivery=True,
        )
        # Unverified exact time (date-only)
        t_date_only = _seed_tender(
            conn, reference="GEM/2026/B/5000004", review_state="confirmed", procurement_status="open",
            deadline=None, deadline_date="2099-12-10", deadline_verified=False,
            confirmed_category="VENTILATORS", target_region="punjab",
        )
        # Stale (>7 days) verification check
        t_stale = _seed_tender(
            conn, reference="GEM/2026/B/5000005", review_state="confirmed", procurement_status="open",
            verification_age="10 days", confirmed_category="VENTILATORS", target_region="punjab",
        )
        # Pending material amendment
        t_amend = _seed_tender(
            conn, reference="GEM/2026/B/5000006", review_state="confirmed", procurement_status="unknown",
            confirmed_category="VENTILATORS", target_region="punjab",
            pending_amendment=True, published_material_amendment=True, job_code="MATERIAL_AMENDMENT_REVIEW",
        )
        # Pending listing change
        t_list_chg = _seed_tender(
            conn, reference="GEM/2026/B/5000007", review_state="confirmed", procurement_status="open",
            confirmed_category="VENTILATORS", target_region="punjab", pending_listing_change=True,
        )
        # Conflicting deadline/status evidence
        t_conf = _seed_tender(
            conn, reference="GEM/2026/B/5000008", review_state="confirmed", procurement_status="open",
            confirmed_category="VENTILATORS", target_region="punjab", auto_verification_conflict=True,
        )
        # Unconfirmed review_state='review'
        t_rev = _seed_tender(
            conn, reference="GEM/2026/B/5000009", review_state="review", procurement_status="open",
            confirmed_category="VENTILATORS", target_region="punjab",
        )
        # Future submission window
        t_up = _seed_tender(
            conn, reference="GEM/2026/B/5000010", review_state="confirmed", procurement_status="open",
            confirmed_category="VENTILATORS", target_region="punjab", upcoming_window=True,
        )
        # Disabled source (even if all other columns were populated!)
        t_jammu = _seed_tender(
            conn, reference="GEM/2026/B/5000011", source_key="disabled-source", source_name="Disabled Portal", source_status="disabled",
            source_url="https://aiimsjammu.edu.in/tender", review_state="confirmed", procurement_status="open",
            confirmed_category="VENTILATORS", target_region="jammu-and-kashmir",
        )
        # Reverse auction
        t_ra = _seed_tender(
            conn, reference="GEM/2026/R/5000012", review_state="confirmed", procurement_status="open",
            confirmed_category="VENTILATORS", target_region="punjab",
        )

    with database_engine().connect() as conn:
        ov = overview.read_overview(conn)
    by_key = {t.key: t for t in ov.tenders}

    assert ov.counts.active == 1
    assert ov.buckets["verified_active"] == 1
    assert ov.disposition_counts["verified_active"] == 1
    assert by_key[t_ok].primary_disposition == "verified_active"

    for tid in (t_no_geo, t_out, t_date_only, t_stale, t_amend, t_list_chg, t_conf, t_rev, t_up, t_jammu, t_ra):
        assert by_key[tid].primary_disposition != "verified_active"
        assert "verified_active" not in by_key[tid].buckets
    assert by_key[t_stale].dimensions.legal == "stale"
    assert by_key[t_up].primary_disposition == "verified_upcoming"
    assert by_key[t_jammu].primary_disposition == "external_blocked"
    assert by_key[t_ra].primary_disposition == "reverse_auction"
    assert sum(ov.disposition_counts.values()) == ov.buckets["discovered"] == 12


def test_recently_discovered_overlap_matches_coverage_newly_discovered(test_schema):
    migrate()
    with database_engine().begin() as conn:
        t_fresh = _seed_tender(
            conn, reference="GEM/2026/B/6000001", first_seen_age="2 days",
            review_state="confirmed", procurement_status="open", confirmed_category="VENTILATORS", target_region="punjab",
        )
        t_old = _seed_tender(
            conn, reference="GEM/2026/B/6000002", first_seen_age="20 days",
            review_state="confirmed", procurement_status="open", confirmed_category="VENTILATORS", target_region="punjab",
        )
        t_ex_fresh = _seed_tender(
            conn, reference="GEM/2026/B/6000003", first_seen_age="1 day", review_state="excluded",
        )

    with database_engine().connect() as conn:
        ov = overview.read_overview(conn)
    by_key = {t.key: t for t in ov.tenders}

    assert ov.buckets["recently_discovered"] == ov.coverage.newly_discovered == 1
    assert "recently_discovered" in by_key[t_fresh].buckets
    assert "recently_discovered" in by_key[t_fresh].secondary_badges
    assert "recently_discovered" not in by_key[t_old].buckets
    assert by_key[t_ex_fresh].buckets == ["excluded"]
