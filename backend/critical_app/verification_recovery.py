"""Canonical tender evidence gaps and bounded recovery of unfinished checks."""

from collections import Counter

from sqlalchemy import text

from critical_app.gte_deadlines import gte_deadline_conflicts

TRANSIENT = (
    "NETWORK_ERROR", "NETWORK_TIMEOUT", "TIMEOUT", "RATE_LIMITED", "TLS_VERIFICATION_FAILED",
    "CONNECTION_ERROR", "DNS_FAILURE", "SOURCE_UNAVAILABLE", "PERSISTENCE_ERROR",
)
HUMAN = ("CAPTCHA_REQUIRED", "AUTH_REQUIRED", "ACCESS_DENIED", "ROBOTS_DISALLOWED", "ROBOTS_UNVERIFIED")
MAX_RETRY_ATTEMPTS = 3

STAGES = """
    WITH attempts AS (
        SELECT j.tender_id,s.kind,s.url,s.state,s.code,j.state AS job_state,j.id AS job_id,
               count(*) FILTER (WHERE s.code=ANY(:transient)) OVER (PARTITION BY j.tender_id,s.kind,s.url)
                    AS transient_attempts
        FROM verification_steps s JOIN verification_jobs j ON j.id=s.job_id
        WHERE j.action<>'reprocess_saved' AND (CAST(:tender AS uuid) IS NULL OR j.tender_id=:tender)
    ), stages AS (
        SELECT DISTINCT ON (tender_id,kind,url) * FROM attempts ORDER BY tender_id,kind,url,job_id DESC
    )
"""


def eligible_stages(conn, tender_id=None, *, include_unreached=False, limit=250):
    return conn.execute(text(STAGES + """
        SELECT s.tender_id,s.kind,s.url FROM stages s JOIN tenders t ON t.id=s.tender_id
        LEFT JOIN scan_hosts h ON h.host=split_part(s.url,'/',3)
        WHERE t.source_key<>'aiims-jammu' AND t.review_state<>'excluded'
            AND t.procurement_status NOT IN ('closed','cancelled','withdrawn')
            AND (t.deadline_date IS NULL OR t.deadline_date>=(now() AT TIME ZONE 'Asia/Kolkata')::date)
            AND s.url LIKE 'https://%' AND h.block_code IS NULL
            AND (h.next_allowed IS NULL OR h.next_allowed<=now())
            AND s.transient_attempts<:retry_limit
            AND (s.code=ANY(:transient) OR (:include_unreached AND s.state='queued'))
            AND s.job_state NOT IN ('queued','running')
            AND NOT EXISTS (SELECT FROM verification_jobs j WHERE j.tender_id=t.id AND j.state IN ('queued','running'))
        ORDER BY EXISTS(SELECT FROM current_tender_regions r WHERE r.tender_id=t.id) DESC,
                 t.deadline NULLS LAST,s.tender_id,s.kind,s.url LIMIT :limit
    """), {"transient": list(TRANSIENT), "tender": tender_id, "include_unreached": include_unreached,
            "retry_limit": MAX_RETRY_ATTEMPTS, "limit": limit}).mappings().all()


def gap_report(conn, *, previous_institution_policy=False):
    rows = conn.execute(text("""
        WITH evidence AS (
            SELECT tender_id,
                bool_or(field IN ('buyer','buyer_name','organization')) AS buyer_confirmed,
                bool_or(field='delivery_address') AS consignee_confirmed,
                max(id) FILTER (WHERE field IN ('gem_corrigendum_result','effective_amendment_date')) AS amendment_ok,
                max(id) FILTER (WHERE field='gem_corrigendum_pending') AS amendment_pending
            FROM verification_evidence GROUP BY tender_id
        ), history AS (
            SELECT tender_id,count(*) AS attempts,
                bool_or(state IN ('queued','running')) AS in_progress,
                bool_or(error_code='INSTITUTION_EXCLUDED') AS legacy_exclusion
            FROM verification_jobs GROUP BY tender_id
        )
        SELECT t.id AS key,t.official_id,t.source_key,t.title,t.deadline,t.deadline_date,t.procurement_status,
            t.review_state, t.verification_at, COALESCE(h.attempts,0) AS attempts,
            coalesce(h.in_progress,false) AS in_progress,coalesce(h.legacy_exclusion,false) AS legacy_exclusion,
            EXISTS(SELECT FROM tender_items i WHERE i.tender_id=t.id AND i.classification='confirmed') AS equipment,
            EXISTS(SELECT FROM verified_equipment_destinations d WHERE d.tender_id=t.id) AS equipment_destination_match,
            coalesce(e.buyer_confirmed,false) AS buyer_verified,
            coalesce(e.consignee_confirmed,false) AS consignee_verified,
            EXISTS(SELECT FROM tender_documents d WHERE d.tender_id=t.id AND d.provenance='official_retrieval') AS saved_original,
            EXISTS(SELECT FROM verification_steps s JOIN verification_jobs j ON j.id=s.job_id
                   WHERE j.tender_id=t.id AND s.code=ANY(:human)) AS previously_blocked_by_portal,
            CASE WHEN EXISTS(SELECT FROM current_tender_regions r WHERE r.tender_id=t.id) THEN 'target'
                 WHEN g.outside AND NOT g.unresolved THEN 'outside' ELSE 'unknown' END AS geography,
            ARRAY(SELECT region_key FROM current_tender_regions r WHERE r.tender_id=t.id ORDER BY region_key) AS regions,
            CASE WHEN t.deadline_verified AND t.deadline IS NOT NULL THEN 'exact'
                 WHEN t.deadline_date IS NOT NULL THEN 'date_only' ELSE 'unknown' END AS deadline_precision,
            (t.deadline_verified AND coalesce(t.deadline>now(),false)) AS exact_future_deadline,
            CASE WHEN t.deadline_verified THEN t.deadline>now()
                 WHEN t.deadline_date<(now() AT TIME ZONE 'Asia/Kolkata')::date THEN false END AS deadline_future,
            (SELECT e.value FROM verification_evidence e WHERE e.tender_id=t.id AND e.field='gte_listed_end'
                ORDER BY e.observed_at DESC,e.id DESC LIMIT 1) AS gte_listed_end,
            coalesce(t.verification_at>=now()-interval '7 days',false) AS status_fresh,
            CASE WHEN EXISTS (SELECT FROM pending_tender_legal_review p WHERE p.tender_id=t.id AND p.kind='amendment')
                    THEN 'unresolved' WHEN e.amendment_ok IS NOT NULL THEN 'checked' ELSE 'unknown' END AS amendments,
            ARRAY(SELECT p.url FROM pending_tender_legal_review p WHERE p.tender_id=t.id AND p.url LIKE 'https://%'
                ORDER BY p.observed_at DESC,p.url) AS pending_official_links,
            t.auto_verification_conflict AS contradictory_evidence, a.id IS NOT NULL AS verified_active,
            latest.state AS latest_job_state,latest.error_code AS latest_error
        FROM tenders t LEFT JOIN evidence e ON e.tender_id=t.id LEFT JOIN history h ON h.tender_id=t.id
        LEFT JOIN current_delivery_evidence g ON g.tender_id=t.id
        LEFT JOIN active_tenders a ON a.id=t.id
        LEFT JOIN LATERAL (SELECT state,error_code FROM verification_jobs j WHERE j.tender_id=t.id
                          ORDER BY id DESC LIMIT 1) latest ON true
        ORDER BY t.official_id,t.id
    """), {"human": list(HUMAN)}).mappings().all()
    summary = Counter()
    candidates = []
    for raw in rows:
        row = dict(raw)
        reported_end = row.pop("gte_listed_end")
        if gte_deadline_conflicts(reported_end, row["deadline"], row["deadline_date"]):
            row["original_closing_under_review"] = row["deadline"] or row["deadline_date"]
            row["gte_reported_closing"] = reported_end
            row["deadline"] = row["deadline_date"] = None
            row.update(deadline_future=None, exact_future_deadline=False, deadline_precision="conflicting",
                       amendments="unresolved", contradictory_evidence=True)
        eligible = row["review_state"] != "excluded" and not (previous_institution_policy and row["legacy_exclusion"])
        row["discovered"] = eligible
        row["missing_active_requirements"] = [name for name, met in (
            ("equipment", row["equipment"]), ("target_delivery", row["geography"] == "target"),
            ("future_exact_deadline", row["exact_future_deadline"]),
            ("official_open_status", row["procurement_status"] == "open"), ("fresh_status", row["status_fresh"]),
            ("consistent_evidence", not row["contradictory_evidence"]),
        ) if not met]
        if row["equipment"] and row["geography"] == "target" and not row["equipment_destination_match"]:
            row["missing_active_requirements"].append("equipment_destination_match")
        if row["pending_official_links"] or row["amendments"] == "unresolved":
            row["missing_active_requirements"].append("pending_legal_review")
        row["needs_human_assistance"] = row["latest_error"] in HUMAN or row["amendments"] == "unresolved"
        row["requires_additional_evidence"] = bool(row["missing_active_requirements"])
        row["may_reuse_saved_original"] = row["saved_original"] and (
            not row["buyer_verified"] or not row["consignee_verified"] or row["geography"] == "unknown" or not row["equipment"]
        )
        if eligible:
            summary["discovered"] += 1
            summary[row["geography"]] += 1
            summary["confirmed_equipment"] += row["equipment"]
            summary["open_status"] += row["procurement_status"] == "open"
            summary["future_exact_deadline"] += row["exact_future_deadline"]
            summary["verified_active"] += row["verified_active"]
            summary["unresolved_tenders"] += not row["verified_active"] and row["latest_job_state"] in ("partial","failed","blocked")
            summary["open_with_target_delivery"] += row["procurement_status"] == "open" and row["geography"] == "target"
        candidates.append(row)
    return {"summary": dict(summary), "candidates": candidates}


def classify_recovery(report, retryable):
    counts = Counter()
    for row in report["candidates"]:
        if not row["discovered"] or row["source_key"] == "aiims-jammu":
            state = "excluded"
        elif row["verified_active"]:
            state = "verified_active"
        elif row["procurement_status"] in {"closed", "cancelled", "withdrawn"} or row["deadline_future"] is False:
            state = "closed_or_expired"
        elif row["geography"] == "outside":
            state = "outside_regions"
        elif row["in_progress"]:
            state = "in_progress"
        elif row["key"] in retryable:
            state = "retryable_stage"
        elif row["contradictory_evidence"] or row["needs_human_assistance"]:
            state = "requires_review"
        elif row["may_reuse_saved_original"]:
            state = "saved_original_needs_evidence"
        elif not row["saved_original"]:
            state = "needs_original"
        else:
            state = "needs_official_status_or_amendment"
        row["recovery_state"] = state
        counts[state] += 1
    report["recovery_counts"] = dict(counts)
