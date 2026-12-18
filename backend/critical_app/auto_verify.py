"""Durable, fenced verification of the official public evidence behind discovered tenders."""
from datetime import datetime, timedelta, timezone
from collections import defaultdict
from hashlib import sha256
import json
import logging
import random
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from critical_app.adapters import gem
from critical_app.adapters.gem_corrigenda import AmendmentLookupError
from critical_app.adapters.gem_global import LISTING as GTE_LISTING, check_ongoing as check_gte_ongoing
from critical_app.adapters.gem_public_status import check_cancellation
from critical_app.adapters.listings import stable_hash
from critical_app.adapters.nic_chamba import REFERENCE as CHAMBA_REFERENCE, SOURCE_URL as CHAMBA_LISTING, fetch_chamba_submission_window
from critical_app.adapters.types import FetchError
from critical_app.auto_verify_evidence import evidence, explicit_deadline, mark_conflict, persist_document, publication_stamp
from critical_app.auto_verify_sources import (
    AUTOMATIC_SOURCES, BILASPUR_LISTINGS, HLL_LISTING, HLL_LISTINGS, INSTITUTION_LISTINGS, IST, RISHIKESH_LISTING,
    document_route, fetch_listing, indian_deadline, retrieve_document,
)
from critical_app.database import database_engine
from critical_app.document_extract import MAX_DOCUMENT_BYTES, PARSER_VERSION, extract_document
from critical_app.documents import document_space_available, read_protected_original
from critical_app.processing_metrics import measure, measure_job
from critical_app.reverse_auction import check_result as check_auction_result
from critical_app.submission_windows import record_submission_window
from critical_app.verification_recovery import (
    BULK_RECOVERY_GUARDS_SQL, BULK_RETRY_STAGE_SQL, HUMAN as RECOVERY_HUMAN, MAX_RETRY_ATTEMPTS,
    NON_QUALIFYING_BOQ_SQL, OUTSIDE_TARGET_SQL, RECOVERY_WINDOW_SQL, REVERSE_AUCTION_SQL,
    STAGES as RECOVERY_STAGES_SQL, TRANSIENT as RECOVERY_TRANSIENT,
    classify_recovery, eligible_stages, gap_report,
)

router = APIRouter(prefix="/verification")
log = logging.getLogger(__name__)

QUEUE_CONTROL_CACHE_KEY = "__control__:verification_queue"
ANTI_STARVATION_PROMOTION_HOURS = 6
SCAN_CONTENTION_YIELD_SECONDS = 15
TRANSIENT_BACKOFF_BASE_SECONDS = 15
TRANSIENT_BACKOFF_MAX_SECONDS = 300
TRANSIENT_BACKOFF_JITTER_MAX_SECONDS = 5.0
TRANSIENT_BACKOFF_CODES = frozenset({
    "TIMEOUT", "NETWORK_TIMEOUT", "RATE_LIMITED", "NETWORK_ERROR",
    "CONNECTION_ERROR", "DNS_FAILURE", "SOURCE_UNAVAILABLE", "HTTP_ERROR",
})
TRANSIENT_TIMEOUT_RESET_CODES = tuple(sorted(
    (set(RECOVERY_TRANSIENT) | {"HTTP_ERROR", "UNEXPECTED_RESPONSE"}) - {"RATE_LIMITED"}
))
PRIORITY_LABELS = {1: "urgent", 2: "potential_commercial", 3: "unresolved", 4: "historical"}
FULL_CHECK_ACTIONS = {
    "verify", "verify_eligible", "verify_all_eligible", "verify_target_candidates",
    "verify_likely_active", "verify_deadline_unknown", "verify_recently_discovered",
    "verify_source", "retry_incomplete", "verify_closest",
}
ACTION_ALIASES = {
    "verify_all_eligible": "verify_eligible",
    "retry_eligible_failures": "retry_failures",
    "reprocess_saved_documents": "reprocess_saved",
}
SCOPE_TO_ACTION = {
    "all_eligible": "verify_eligible",
    "target_candidates": "verify_target_candidates",
    "likely_active": "verify_likely_active",
    "deadline_unknown": "verify_deadline_unknown",
    "recently_discovered": "verify_recently_discovered",
    "verify_source": "verify_source",
    "source": "verify_source",
}
TRANSIENT_ERROR_CODES = set(RECOVERY_TRANSIENT) | {"HTTP_ERROR", "UNEXPECTED_RESPONSE"}
RECOVERABLE_SAVED_CODES = {"DOCUMENT_ERROR", "PARSE_ERROR", "EXTRACTION_FAILED", "ITEM_UNCONFIRMED", "VERIFICATION_ERROR"}
WAITING_EXTERNAL_CODES = set(RECOVERY_HUMAN) | {
    "LOW_DISK_SPACE", "UNSUPPORTED_ROUTE", "UNSUPPORTED_PAGE", "LISTING_UNCONFIRMED", "EFFECTIVE_TIME_UNCONFIRMED",
}
BUYER_CLARIFICATION_CODES = {"MATERIAL_AMENDMENT_REVIEW"}
HUMAN_ACTION_CODES = {
    "FIELD_CONFLICT", "AMENDMENT_REVIEW", "AMENDMENT_DATE_UNVERIFIED", "AMENDMENT_DEADLINE_UNVERIFIED",
    "IDENTITY_MISMATCH", "IDENTITY_UNCONFIRMED", "DUPLICATE_REFERENCE", "DEADLINE_UNVERIFIED",
    "TERMINAL_STATUS_UNRESOLVED", "RA_STAGE_UNVERIFIED", "PAUSED",
}
FINAL_DISPOSITION_CODES = {"EXCLUDED", "INSTITUTION_EXCLUDED", "CANCELLED"}
BULK_STAGE_HOLD_CODES = sorted(
    WAITING_EXTERNAL_CODES | BUYER_CLARIFICATION_CODES | HUMAN_ACTION_CODES | FINAL_DISPOSITION_CODES
    | {"BUYER_CLARIFICATION"}
)

FRESH_OFFICIAL_CHANGE_SQL = """(
    EXISTS(
        SELECT FROM verification_listing_changes c
        WHERE c.tender_id=t.id AND NOT EXISTS(
            SELECT FROM verification_jobs j WHERE j.tender_id=t.id AND j.action<>'reprocess_saved' AND j.created_at > c.changed_at
        )
    )
    OR EXISTS(
        SELECT FROM source_observations o
        WHERE o.tender_id=t.id AND o.legal_change_at IS NOT NULL AND NOT EXISTS(
            SELECT FROM verification_jobs j WHERE j.tender_id=t.id AND j.action<>'reprocess_saved' AND j.created_at > o.legal_change_at
        )
    )
)"""

RECENT_GEM_ONGOING_SQL = """EXISTS(
    SELECT FROM source_observations o
    WHERE o.tender_id=t.id AND o.source_key='gem'
      AND o.listing_url='https://bidplus.gem.gov.in/all-bids'
      AND coalesce(o.reappeared_at, o.observed_at) >= now() - interval '3 days'
      AND coalesce(o.payload->>'listed_extension_date', o.payload->>'listed_end_date', o.payload->>'listed_closing')
          ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}'
      AND left(coalesce(o.payload->>'listed_extension_date', o.payload->>'listed_end_date', o.payload->>'listed_closing'), 10)::date
          >= (now() AT TIME ZONE 'Asia/Kolkata')::date
)"""


def priority_tier_sql(action_expr: str = "NULL") -> str:
    return f"""CASE
        WHEN {action_expr} = 'reprocess_saved' THEN 4
        WHEN t.procurement_status IN ('closed','cancelled','withdrawn')
             OR (t.deadline_verified AND t.deadline <= now())
             OR (NOT t.deadline_verified AND t.deadline_date IS NOT NULL
                 AND t.deadline_date < (now() AT TIME ZONE 'Asia/Kolkata')::date
                 AND NOT {FRESH_OFFICIAL_CHANGE_SQL})
             OR ({OUTSIDE_TARGET_SQL} AND NOT {FRESH_OFFICIAL_CHANGE_SQL}) THEN 4
        WHEN (
            (t.deadline_verified AND t.deadline > now() AND t.deadline <= now() + interval '7 days')
            OR (t.deadline_date IS NOT NULL
                AND t.deadline_date >= (now() AT TIME ZONE 'Asia/Kolkata')::date
                AND t.deadline_date <= (now() AT TIME ZONE 'Asia/Kolkata')::date + 7)
            OR {FRESH_OFFICIAL_CHANGE_SQL}
            OR EXISTS(SELECT FROM pending_tender_legal_review p WHERE p.tender_id=t.id)
            OR {action_expr} IN ('recheck_status','recheck_corrigenda')
        ) THEN 1
        WHEN (
            EXISTS(SELECT FROM current_tender_regions r WHERE r.tender_id=t.id)
            OR EXISTS(SELECT FROM tender_items i WHERE i.tender_id=t.id AND i.classification='confirmed')
            OR t.procurement_status = 'open'
            OR {RECENT_GEM_ONGOING_SQL}
            OR t.first_seen >= now() - interval '7 days'
        ) THEN 2
        ELSE 3
    END"""


def starvation_promoted_sql(action_expr: str = "j.action", created_expr: str = "j.created_at") -> str:
    """True when a lower-priority queued job has waited past the anti-starvation threshold."""
    return (
        f"({created_expr} <= clock_timestamp() - interval '{ANTI_STARVATION_PROMOTION_HOURS} hours'"
        f" AND {priority_tier_sql(action_expr)} > 1)"
    )


def effective_priority_tier_sql(action_expr: str = "j.action", created_expr: str = "j.created_at") -> str:
    return f"CASE WHEN {starvation_promoted_sql(action_expr, created_expr)} THEN 1 ELSE {priority_tier_sql(action_expr)} END"


def compute_transient_backoff(
    consecutive_failures: int,
    *,
    error_code: str | None = None,
    retry_after_seconds: int | float | None = None,
    jitter_fn=None,
) -> float:
    """Compute exponential backoff with bounded jitter for transient host failures.

    Scales 15s -> 30s -> 60s -> 120s -> 240s -> capped at 300s (plus 0..5s bounded jitter).
    RATE_LIMITED starts at 30s and always honors Retry-After as a strict floor.
    """
    step = max(0, int(consecutive_failures) - 1)
    base = TRANSIENT_BACKOFF_BASE_SECONDS * (2 ** min(step, 5))
    if error_code == "RATE_LIMITED":
        base = max(base, 30 * (2 ** min(step, 4)))
    capped = min(TRANSIENT_BACKOFF_MAX_SECONDS, base)
    sampler = jitter_fn or random.uniform
    jitter = max(
        0.0,
        min(TRANSIENT_BACKOFF_JITTER_MAX_SECONDS, float(sampler(0.0, TRANSIENT_BACKOFF_JITTER_MAX_SECONDS))),
    )
    computed = capped + jitter
    if retry_after_seconds is not None and retry_after_seconds > 0:
        return max(computed, float(retry_after_seconds))
    return computed


def active_scan_hosts(conn) -> set[str]:
    """Return portal hosts with pending or running pages in an active (queued/running) scan."""
    rows = conn.execute(text("""
        SELECT DISTINCT p.host
        FROM scan_pages p
        JOIN scans s ON s.id = p.scan_id
        WHERE s.status IN ('queued', 'running')
          AND p.status IN ('pending', 'running')
          AND p.host IS NOT NULL
    """)).scalars().all()
    return set(rows)


def _consecutive_host_transient_failures(conn, host: str) -> int:
    """Count consecutive recent transient verification failures on a host within the last 30 minutes."""
    if not host:
        return 0
    rows = conn.execute(text("""
        SELECT state, code
        FROM verification_steps
        WHERE split_part(url, '/', 3) = :host
          AND finished_at IS NOT NULL
          AND finished_at >= clock_timestamp() - interval '30 minutes'
        ORDER BY finished_at DESC, id DESC
        LIMIT 8
    """), {"host": host}).mappings().all()
    count = 0
    for row in rows:
        if row["state"] in {"failed", "blocked", "partial"} and row["code"] in TRANSIENT_BACKOFF_CODES:
            count += 1
        else:
            break
    return count


def _clear_expired_transient_host_blocks(conn) -> None:
    """Clear stale transient timeout blocks/cooldowns on idle non-scanning hosts without touching policy blocks."""
    busy = sorted(active_scan_hosts(conn))
    conn.execute(
        text("UPDATE scan_hosts SET block_code = NULL WHERE block_code = ANY(:transient)"),
        {"transient": list(TRANSIENT_ERROR_CODES)},
    )
    conn.execute(text("""
        UPDATE scan_hosts h
        SET next_allowed = NULL
        WHERE h.block_code IS NULL
          AND h.next_allowed IS NOT NULL
          AND (h.lease_until IS NULL OR h.lease_until <= clock_timestamp())
          AND NOT (h.host = ANY(:busy_hosts))
          AND (
              h.next_allowed <= clock_timestamp()
              OR (
                  SELECT s.code
                  FROM verification_steps s
                  WHERE split_part(s.url, '/', 3) = h.host
                    AND s.finished_at IS NOT NULL
                  ORDER BY s.finished_at DESC, s.id DESC
                  LIMIT 1
              ) = ANY(:timeout_codes)
          )
    """), {"busy_hosts": busy, "timeout_codes": list(TRANSIENT_TIMEOUT_RESET_CODES)})


def is_verification_paused(conn) -> bool:
    row = conn.execute(
        text("SELECT payload FROM verification_source_cache WHERE cache_key=:key"),
        {"key": QUEUE_CONTROL_CACHE_KEY},
    ).mappings().first()
    return bool(row and isinstance(row["payload"], dict) and row["payload"].get("paused"))


def set_verification_paused(conn, paused: bool) -> None:
    payload = json.dumps({"paused": bool(paused), "updated_at": datetime.now(timezone.utc).isoformat()})
    conn.execute(text("""
        INSERT INTO verification_source_cache(cache_key, checked_at, payload, digest)
        VALUES (:key, clock_timestamp(), CAST(:payload AS jsonb), 'control')
        ON CONFLICT (cache_key) DO UPDATE SET checked_at=excluded.checked_at, payload=excluded.payload
    """), {"key": QUEUE_CONTROL_CACHE_KEY, "payload": payload})


def classify_job_error(
    state: str,
    error_code: str | None,
    steps: list[dict],
    *,
    has_saved_original: bool = False,
    reason: str = "",
    final_tender_state: bool = False,
) -> str | None:
    if state == "complete":
        return "final_disposition"
    if state in {"queued", "running"}:
        return "human_action" if error_code == "PAUSED" else None
    codes = [code for code in [error_code, *(step.get("code") for step in steps)] if code]
    lower_reason = (reason or "").lower()
    if error_code in FINAL_DISPOSITION_CODES:
        return "final_disposition"
    if any(code in BUYER_CLARIFICATION_CODES for code in codes) or (
        "buyer clarification" in lower_reason or "amended terms" in lower_reason or "material terms" in lower_reason
    ):
        return "buyer_clarification"
    if any(code in TRANSIENT_ERROR_CODES for code in codes):
        return "automatically_retryable"
    if has_saved_original and any(code in RECOVERABLE_SAVED_CODES for code in codes):
        return "recoverable_saved"
    if any(code in WAITING_EXTERNAL_CODES for code in codes):
        return "waiting_external"
    if any(code in HUMAN_ACTION_CODES for code in codes) or (
        "conflict" in lower_reason or "manual review" in lower_reason or "amendment" in lower_reason
    ):
        return "human_action"
    if final_tender_state:
        return "final_disposition"
    if has_saved_original and state in {"partial", "failed"}:
        return "recoverable_saved"
    return "waiting_external" if state == "blocked" else "human_action"


class VerificationRequest(BaseModel):
    action: Literal[
        "verify", "verify_eligible", "verify_all_eligible",
        "verify_target_candidates", "verify_likely_active",
        "verify_deadline_unknown", "verify_recently_discovered",
        "verify_source",
        "retry_incomplete", "recheck_status", "recheck_corrigenda",
        "retry_failures", "retry_eligible_failures", "resume_incomplete",
        "verify_closest", "reprocess_saved", "reprocess_saved_documents",
        "pause_verification", "resume_verification", "cancel_verification",
        "reconcile_queue",
    ]
    scope: Literal[
        "all_eligible", "target_candidates", "likely_active",
        "deadline_unknown", "recently_discovered", "verify_source", "source",
    ] | None = None
    tender_id: UUID | None = None
    source_key: str | None = Field(default=None, min_length=1, max_length=80)
    limit: int = Field(250, ge=1, le=250)

    @model_validator(mode="after")
    def require_record(self):
        if self.action == "verify" and not self.tender_id:
            raise ValueError("Select a tender to verify.")
        if (self.action == "verify_source" or self.scope in {"verify_source", "source"}) and not self.source_key:
            raise ValueError("Select a source_key to verify.")
        return self


# Recovery stages are based on the latest attempt for each kind and URL.
RECONCILIATION_CANDIDATES_SQL = RECOVERY_STAGES_SQL + f"""
        , latest_job AS (
            SELECT DISTINCT ON (tender_id) id, tender_id, state, error_code, action, finished_at
            FROM verification_jobs
            WHERE action <> 'reprocess_saved' AND (CAST(:tender AS uuid) IS NULL OR tender_id=:tender)
            ORDER BY tender_id, id DESC
        ), retryable_stages AS (
            SELECT s.tender_id, s.kind, s.url
            FROM stages s
            LEFT JOIN scan_hosts h ON h.host = split_part(s.url, '/', 3)
            WHERE s.code = ANY(:transient)
              AND s.state IN ('failed','partial','blocked')
              AND s.transient_attempts < :retry_limit
              AND {BULK_RETRY_STAGE_SQL}
              AND (s.url LIKE 'https://%' OR s.url LIKE 'http://hsccltd.co.in/%' OR s.url LIKE 'http://www.hsccltd.co.in/%')
              AND h.block_code IS NULL
              AND (h.next_allowed IS NULL OR h.next_allowed <= now())
        ), candidates AS (
            SELECT t.id,
                {priority_tier_sql("'verify'")} AS priority_tier,
                t.deadline,
                CASE
                    WHEN {FRESH_OFFICIAL_CHANGE_SQL} THEN 'reopened'
                    WHEN lj.id IS NULL THEN 'stranded'
                    ELSE 'retryable'
                END AS reconcile_kind
            FROM tenders t
            LEFT JOIN sources s ON s.key = t.source_key
            LEFT JOIN latest_job lj ON lj.tender_id = t.id
            LEFT JOIN scan_hosts sh ON sh.host = split_part(t.url, '/', 3)
            WHERE (CAST(:tender AS uuid) IS NULL OR t.id=:tender)
              AND t.review_state <> 'excluded'
              AND coalesce(s.status, '') <> 'disabled'
              AND (t.source_key = ANY(:sources) OR EXISTS(
                  SELECT FROM source_observations o WHERE o.tender_id=t.id AND o.source_key=ANY(:sources)
              ))
              AND NOT EXISTS(
                  SELECT FROM verification_jobs live WHERE live.tender_id=t.id AND live.state IN ('queued','running')
              )
              AND (
                  {FRESH_OFFICIAL_CHANGE_SQL}
                  OR (
                      {RECOVERY_WINDOW_SQL}
                      AND {BULK_RECOVERY_GUARDS_SQL}
                      AND coalesce(sh.block_code, '') = ''
                      AND (
                          (lj.id IS NULL AND NOT (
                              {REVERSE_AUCTION_SQL}
                              AND EXISTS(SELECT FROM verification_jobs anyj WHERE anyj.tender_id=t.id)
                          ))
                          OR (
                              lj.id IS NOT NULL
                              AND lj.state IN ('failed','partial','blocked')
                              AND lj.error_code = ANY(:transient)
                              AND NOT ({REVERSE_AUCTION_SQL})
                              AND EXISTS(SELECT FROM retryable_stages s WHERE s.tender_id=t.id)
                          )
                      )
                  )
              )
        )
"""


def reconciliation_parameters(tender_id=None):
    return {
        "sources": list(AUTOMATIC_SOURCES),
        "transient": list(TRANSIENT_ERROR_CODES),
        "retry_limit": MAX_RETRY_ATTEMPTS,
        "tender": tender_id,
    }


def reconcile_unverified_candidates(
    conn=None, *, limit: int = 100, dry_run: bool = False, operator_request: bool = False,
) -> dict:
    """Detect and queue safe automatic verification candidates with bounded retries."""
    if conn is None:
        with database_engine().begin() as owned_conn:
            return reconcile_unverified_candidates(
                owned_conn, limit=limit, dry_run=dry_run, operator_request=operator_request,
            )

    if not dry_run:
        conn.execute(text("SELECT pg_advisory_xact_lock(712054303)"))
    paused = is_verification_paused(conn)
    if paused and not (dry_run or operator_request):
        return {"eligible": 0, "queued": 0, "reopened": 0, "stranded": 0, "retryable": 0, "paused": True}

    reported_total = ", count(*) OVER () AS total_eligible" if operator_request else ""
    rows = conn.execute(text(RECONCILIATION_CANDIDATES_SQL + f"""
        SELECT c.id, c.reconcile_kind, CASE WHEN c.reconcile_kind = 'retryable' THEN (
            SELECT jsonb_agg(jsonb_build_object('kind', s.kind, 'url', s.url) ORDER BY s.kind, s.url)
            FROM retryable_stages s WHERE s.tender_id=c.id
        ) END AS retry_stages{reported_total}
        FROM candidates c
        ORDER BY c.priority_tier ASC, c.deadline ASC NULLS LAST, c.id ASC
        LIMIT :limit
    """), {**reconciliation_parameters(), "limit": limit}).mappings().all()

    eligible = rows[0]["total_eligible"] if rows and operator_request else len(rows)
    reopened = sum(1 for row in rows if row["reconcile_kind"] == "reopened")
    stranded = sum(1 for row in rows if row["reconcile_kind"] == "stranded")
    retryable = sum(1 for row in rows if row["reconcile_kind"] == "retryable")
    if dry_run:
        return {
            "eligible": eligible, "queued": 0, "reopened": reopened,
            "stranded": stranded, "retryable": retryable, "paused": paused,
        }

    queued = 0
    for row in rows:
        reason = (
            "Authentic official listing change or deadline extension arrived. Reopening verification."
            if row["reconcile_kind"] == "reopened"
            else "Retryable verification stage reconciled automatically."
            if row["reconcile_kind"] == "retryable"
            else "Stranded eligible candidate reconciled automatically for official verification."
        )
        is_retry = row["reconcile_kind"] == "retryable"
        inserted = conn.scalar(text("""
            INSERT INTO verification_jobs(tender_id, action, initialized, error_code, reason)
            VALUES (:tender, :action, :initialized, :error_code, :reason)
            ON CONFLICT DO NOTHING RETURNING id
        """), {
            "tender": row["id"],
            "action": "retry_failures" if is_retry else "verify",
            "initialized": is_retry,
            "error_code": "PAUSED" if paused else None,
            "reason": "Verification paused by operator." if paused else reason,
        })
        if inserted:
            for stage in row["retry_stages"] or []:
                add_step(conn, inserted, stage["kind"], stage["url"])
            queued += 1
    return {
        "eligible": eligible, "queued": queued, "reopened": reopened,
        "stranded": stranded, "retryable": retryable, "paused": paused,
    }


@router.post("/jobs")
def enqueue(request: VerificationRequest):
    action = ACTION_ALIASES.get(request.action, request.action)
    if action == "verify_eligible" and request.scope:
        action = SCOPE_TO_ACTION[request.scope]

    with database_engine().begin() as conn:
        if action == "verify_eligible" and request.tender_id is None:
            outcome = reconcile_unverified_candidates(conn, limit=request.limit, operator_request=True)
            return {"eligible": outcome["eligible"], "queued": outcome["queued"]}

        conn.execute(text("SELECT pg_advisory_xact_lock(712054303)"))
        if request.tender_id and not conn.scalar(text("SELECT 1 FROM tenders WHERE id=:tender"), {"tender": request.tender_id}):
            raise HTTPException(404, "Tender record not found.")

        if action == "pause_verification":
            if request.tender_id is None:
                set_verification_paused(conn, True)
            affected = conn.execute(text("""
                UPDATE verification_jobs
                SET error_code='PAUSED', reason='Verification paused by operator.'
                WHERE state='queued' AND coalesce(error_code,'') <> 'PAUSED'
                  AND (CAST(:tender AS uuid) IS NULL OR tender_id=:tender)
            """), {"tender": request.tender_id}).rowcount
            return {"eligible": affected, "queued": 0, "affected": affected, "paused": True, "action": action}

        if action == "resume_verification":
            if request.tender_id is None:
                set_verification_paused(conn, False)
            resumed = conn.execute(text("""
                UPDATE verification_jobs
                SET error_code=NULL, not_before=clock_timestamp(), reason='Verification resumed by operator.'
                WHERE state='queued' AND error_code='PAUSED'
                  AND (CAST(:tender AS uuid) IS NULL OR tender_id=:tender)
            """), {"tender": request.tender_id}).rowcount
            return {"eligible": resumed, "queued": resumed, "affected": resumed, "paused": False, "action": action}

        if action == "cancel_verification":
            cancelled = conn.execute(text("""
                UPDATE verification_jobs
                SET state='partial', error_code='CANCELLED', reason='Verification cancelled by operator.',
                    lease_token=NULL, lease_until=NULL, finished_at=clock_timestamp()
                WHERE state IN ('queued','running')
                  AND (CAST(:tender AS uuid) IS NULL OR tender_id=:tender)
            """), {"tender": request.tender_id}).rowcount
            if request.tender_id is None:
                set_verification_paused(conn, False)
            return {
                "eligible": cancelled, "queued": 0, "affected": cancelled,
                "paused": is_verification_paused(conn), "action": action,
            }

        if action == "reconcile_queue":
            outcome = reconcile_unverified_candidates(conn, limit=request.limit)
            return {"eligible": outcome["eligible"], "queued": outcome["queued"]}

        queue_paused = is_verification_paused(conn)
        if action in {"retry_failures", "resume_incomplete"}:
            _clear_expired_transient_host_blocks(conn)
            groups = defaultdict(list)
            for step in eligible_stages(
                conn, request.tender_id, bulk_hold_codes=BULK_STAGE_HOLD_CODES,
                include_unreached=action == "resume_incomplete", limit=request.limit,
            ):
                groups[step["tender_id"]].append(step)
            queued = 0
            for tender, steps in groups.items():
                job_id = conn.scalar(text("""
                    INSERT INTO verification_jobs(tender_id,action,initialized,reason,error_code)
                    SELECT :tender,:action,true,:reason,:code
                    WHERE NOT EXISTS (
                        SELECT 1 FROM verification_jobs live
                        WHERE live.tender_id=:tender AND live.state IN ('queued','running')
                    )
                    ON CONFLICT DO NOTHING RETURNING id
                """), {
                    "tender": tender, "action": action,
                    "reason": "Verification paused by operator." if queue_paused else "Waiting to retry the remaining eligible stages.",
                    "code": "PAUSED" if queue_paused else None,
                })
                if not job_id:
                    continue
                for step in steps:
                    add_step(conn, job_id, step["kind"], step["url"])
                queued += 1
            return {"eligible": len(groups), "queued": queued}

        if action == "verify_source":
            if not conn.scalar(text("SELECT 1 FROM sources WHERE key=:source"), {"source": request.source_key}):
                raise HTTPException(404, "Source not found.")

        parameters = {
            "tender": request.tender_id, "action": action, "sources": list(AUTOMATIC_SOURCES),
            "source_key": request.source_key,
            "version": PARSER_VERSION, "limit": request.limit,
            "paused_code": "PAUSED" if queue_paused else None,
            "paused_reason": "Verification paused by operator." if queue_paused else (
                f"Per-source re-verification requested for {request.source_key}." if action == "verify_source" else ""
            ),
        }
        rows = conn.execute(text(f"""
            WITH candidates AS MATERIALIZED (
                SELECT t.id,
                    max(o.payload->>'listed_end_date') AS closing,
                    EXISTS(SELECT FROM current_tender_regions r WHERE r.tender_id=t.id) AS has_region,
                    (t.procurement_status='open') AS known_open,
                    EXISTS(SELECT FROM tender_items i WHERE i.tender_id=t.id AND i.classification='confirmed') AS has_item,
                    (t.deadline_verified AND coalesce(t.deadline>now(),false)) AS has_future,
                    {priority_tier_sql(":action")} AS priority_tier,
                    t.deadline
                FROM tenders t LEFT JOIN source_observations o ON o.tender_id=t.id
                WHERE (CAST(:tender AS uuid) IS NULL OR t.id=:tender)
                    AND t.review_state<>'excluded'
                    AND (:action IN ('verify','reprocess_saved') OR t.source_key=ANY(:sources) OR o.source_key=ANY(:sources))
                    AND (:action<>'verify_source' OR (
                        (t.source_key=:source_key OR EXISTS(
                            SELECT FROM source_observations o2 WHERE o2.tender_id=t.id AND o2.source_key=:source_key
                        ))
                        AND t.procurement_status NOT IN ('closed','cancelled','withdrawn')
                        AND NOT (t.deadline_verified AND t.deadline<=now())
                        AND NOT {OUTSIDE_TARGET_SQL}
                        AND NOT {NON_QUALIFYING_BOQ_SQL}
                    ))
                    AND (:action<>'verify_target_candidates' OR (
                        NOT EXISTS (SELECT FROM active_tenders a WHERE a.id=t.id)
                        AND t.procurement_status NOT IN ('closed','cancelled','withdrawn')
                        AND NOT (t.deadline_verified AND t.deadline<=now())
                        AND NOT {OUTSIDE_TARGET_SQL}
                        AND NOT {NON_QUALIFYING_BOQ_SQL}
                        AND (
                            EXISTS(SELECT FROM current_tender_regions r WHERE r.tender_id=t.id)
                            OR (
                                (t.deadline_date IS NULL OR t.deadline_date>=(now() AT TIME ZONE 'Asia/Kolkata')::date)
                                AND (
                                    EXISTS(SELECT FROM tender_items i WHERE i.tender_id=t.id AND i.classification='confirmed')
                                    OR t.procurement_status='open'
                                    OR {RECENT_GEM_ONGOING_SQL}
                                )
                            )
                        )
                    ))
                    AND (:action<>'verify_likely_active' OR (
                        NOT EXISTS (SELECT FROM active_tenders a WHERE a.id=t.id)
                        AND t.procurement_status NOT IN ('closed','cancelled','withdrawn')
                        AND NOT (t.deadline_verified AND t.deadline<=now())
                        AND NOT {OUTSIDE_TARGET_SQL}
                        AND NOT {NON_QUALIFYING_BOQ_SQL}
                        AND NOT (upper(coalesce(t.verified_reference,t.official_id)) LIKE 'GEM/%/R/%')
                        AND NOT t.auto_verification_conflict
                        AND (
                            (t.procurement_status='open' AND t.deadline_date IS NOT NULL
                             AND t.deadline_date>=(now() AT TIME ZONE 'Asia/Kolkata')::date)
                            OR {RECENT_GEM_ONGOING_SQL}
                        )
                    ))
                    AND (:action<>'verify_deadline_unknown' OR (
                        t.procurement_status NOT IN ('closed','cancelled','withdrawn')
                        AND NOT {OUTSIDE_TARGET_SQL}
                        AND NOT {NON_QUALIFYING_BOQ_SQL}
                        AND t.deadline IS NULL AND t.deadline_date IS NULL
                    ))
                    AND (:action<>'verify_recently_discovered' OR (
                        NOT EXISTS (SELECT FROM active_tenders a WHERE a.id=t.id)
                        AND t.procurement_status NOT IN ('closed','cancelled','withdrawn')
                        AND NOT {OUTSIDE_TARGET_SQL}
                        AND NOT {NON_QUALIFYING_BOQ_SQL}
                        AND t.first_seen >= now() - interval '7 days'
                    ))
                    AND (:action<>'retry_incomplete' OR (SELECT j.state FROM verification_jobs j
                         WHERE j.tender_id=t.id ORDER BY j.id DESC LIMIT 1) IN ('partial','blocked','failed'))
                    AND (:action<>'verify_closest' OR (t.procurement_status IN ('open','unknown') AND
                        NOT EXISTS (SELECT FROM active_tenders a WHERE a.id=t.id) AND (t.deadline_date IS NULL OR
                        t.deadline_date>=(now() AT TIME ZONE 'Asia/Kolkata')::date) AND (
                            EXISTS(SELECT FROM current_tender_regions r WHERE r.tender_id=t.id)
                            OR NOT EXISTS(SELECT FROM current_delivery_evidence e WHERE e.tender_id=t.id AND e.outside AND NOT e.unresolved)
                        )))
                    AND (:action<>'reprocess_saved' OR EXISTS (
                        SELECT FROM tender_documents d JOIN document_files f USING(digest) WHERE d.tender_id=t.id
                          AND d.provenance='official_retrieval'
                          AND (d.manual_amendment_at IS NOT NULL OR NOT EXISTS (
                              SELECT FROM attachment_inspections a WHERE a.url=d.source_url AND a.digest=d.digest)) AND (
                              f.findings->>'parser_version' IS DISTINCT FROM :version OR NOT EXISTS (
                                  SELECT FROM verification_evidence e WHERE e.tender_id=t.id AND e.document_hash=d.digest
                                      AND e.parser_version=:version
                              )) AND NOT EXISTS (
                                  SELECT FROM verification_jobs j JOIN verification_steps s ON s.job_id=j.id
                                  WHERE j.tender_id=t.id AND j.action='reprocess_saved' AND s.url=d.source_url
                                      AND s.digest=d.digest AND s.state IN ('complete','partial')
                                      AND s.detail LIKE 'Saved document replay ' || :version || '.%'
                              )
                    ))
                GROUP BY t.id
            ), queued AS (
                INSERT INTO verification_jobs(tender_id,action,error_code,reason)
                SELECT id,:action,:paused_code,:paused_reason FROM candidates c
                WHERE NOT EXISTS (SELECT FROM verification_jobs j WHERE j.tender_id=c.id AND j.state IN ('queued','running'))
                ORDER BY priority_tier ASC,
                    CASE WHEN :action IN ('verify_closest','verify_target_candidates')
                        THEN 2*has_region::integer + has_item::integer + has_future::integer + known_open::integer ELSE 0 END DESC,
                    (closing >= to_char(now() AT TIME ZONE 'Asia/Kolkata','YYYY-MM-DD')) DESC NULLS LAST,
                    deadline ASC NULLS LAST, closing NULLS LAST, id LIMIT :limit ON CONFLICT DO NOTHING RETURNING id
            )
            SELECT (SELECT count(*) FROM candidates) AS eligible,(SELECT count(*) FROM queued) AS queued
        """), parameters).mappings().one()
        response = dict(rows)
        if action == "verify_source":
            response["source_key"] = request.source_key
        return response


@router.get("/gaps")
def verification_gaps():
    with database_engine().begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        report = gap_report(conn)
        pending = eligible_stages(conn, bulk_hold_codes=BULK_STAGE_HOLD_CODES, include_unreached=True, limit=None)
    retryable = {row["tender_id"] for row in pending}
    report["summary"]["retryable_tenders"] = len(retryable)
    classify_recovery(report, retryable)
    return report


JOB_STAGE_LIMIT = 32
STAGE_PRIORITY = "CASE WHEN kind='document' THEN 0 WHEN kind IN ('bilaspur_listing','rishikesh_listing','hll_listing') THEN 1 WHEN kind='related' THEN 2 ELSE 3 END"
STAGE_PRIORITY_VS = "CASE WHEN vs.kind='document' THEN 0 WHEN vs.kind IN ('bilaspur_listing','rishikesh_listing','hll_listing') THEN 1 WHEN vs.kind='related' THEN 2 ELSE 3 END"
GEM_DEADLINE_CONFLICT = "GeM's current listing timestamp and official document deadline differ."
MIRROR_DEADLINE_CONFLICT = "An official listing date still disagrees after checking the linked amendments."
INDEPENDENT_STATUS = {"gte_status": GTE_LISTING, "ra_status": gem.LISTING, "gem_cancellation": gem.LISTING}
SKIMS_REFERENCE = "GEM/2026/B/7610104"
SKIMS_ORIGINAL = f"{gem.ORIGIN}/showbidDocument/9407843"
SKIMS_ARTICLES = {
    "10719": "10719-cancellation-notice-for-gem-bid-no-gemb20267610104-dated-23062026-for-procurement-of-mid-end-ventilators-at-skims-soura-srinagar.html",
    "10593": "10593-pre-bid-meeting-reference-gem-bid-vide-no-gem2026b7610104-dated-23062026.html",
}
SKIMS_IMPORTS = "https://skims.ac.in/index.php/tenders/51-materials-management-imports/"
STAGE_CODE_DETAILS = {
    "ACCESS_DENIED": "The official portal denied access.",
    "AMENDMENT_DATE_UNVERIFIED": "The amendment's publication date could not be verified.",
    "AMENDMENT_DEADLINE_UNVERIFIED": "The revised deadline or amendment chronology is unresolved.",
    "AMENDMENT_REVIEW": "Review the linked notice for legal or technical changes.",
    "RA_STAGE_UNVERIFIED": "The official auction schedule is saved. Verify current auction stage and supplier eligibility separately.",
    "MATERIAL_AMENDMENT_REVIEW": "Review the buyer's amended terms and the linked technical documents.",
    "AUTH_REQUIRED": "The official portal requires sign-in.",
    "CANCELLED": "Verification cancelled by operator.",
    "CAPTCHA_REQUIRED": "The official portal requested human verification.",
    "DEADLINE_UNVERIFIED": "The deadline or its publication date could not be verified.",
    "DOCUMENT_ERROR": "The official document could not be read or parsed.",
    "DUPLICATE_REFERENCE": "Another tender already owns this exact issuer reference.",
    "LOW_DISK_SPACE": "The document check is on hold until local disk space is available.",
    "EFFECTIVE_TIME_UNCONFIRMED": "The ongoing listing did not corroborate the exact closing instant.",
    "EXCLUDED": "The tender or institution was excluded from automatic processing.",
    "EXTRACTION_FAILED": "The official document was retained and its fields require manual review.",
    "FIELD_CONFLICT": "Conflicting official fields require review.",
    "HTTP_ERROR": "The official portal returned an HTTP error.",
    "IDENTITY_MISMATCH": "The official document identifies a different tender.",
    "IDENTITY_UNCONFIRMED": "The official document did not establish a matching tender reference.",
    "INSTITUTION_EXCLUDED": "The official document identified an excluded institution.",
    "ITEM_UNCONFIRMED": "The document did not establish a qualifying purchase line.",
    "LISTING_UNCONFIRMED": "The official listing did not establish a unique matching tender.",
    "NETWORK_ERROR": "The official portal connection failed.",
    "PARSE_ERROR": "The official response could not be interpreted.",
    "PAUSED": "Verification paused by operator.",
    "PERSISTENCE_ERROR": "The stage result could not be saved locally.",
    "RATE_LIMITED": "The official portal requested a pause.",
    "REDIRECT_DISALLOWED": "The official portal redirected the reviewed request.",
    "RESPONSE_TOO_LARGE": "The official response exceeded the size limit.",
    "ROBOTS_DISALLOWED": "The official portal's robots rules disallow this request.",
    "ROBOTS_UNVERIFIED": "The official portal's robots rules require review.",
    "TERMINAL_STATUS_UNRESOLVED": "The terminal status requires matching, in-effect official evidence.",
    "TIMEOUT": "The official portal exceeded the request time limit.",
    "TLS_VERIFICATION_FAILED": "The official portal's TLS certificate could not be verified.",
    "UNEXPECTED_RESPONSE": "The official portal returned an unexpected response.",
    "UNSUPPORTED_PAGE": "The requested page is outside the reviewed listing scope.",
    "UNSUPPORTED_ROUTE": "No reviewed public route is available for this check.",
    "VERIFICATION_ERROR": "The verification stage failed unexpectedly.",
}
STAGE_COMPLETE_DETAILS = {
    "document": "Purchased-item and available tender fields recorded.",
    "related": "Dated, tender-specific amendment fields recorded.",
    "bilaspur_listing": "Matching institutional row and its linked notices were checked.",
    "rishikesh_listing": "Matching institutional row and its linked notices were checked.",
    "hll_listing": "Matching institutional row and its linked notices were checked.",
    "gem_status": "Current ongoing status and exact closing instant matched the official bid.",
    "chamba_submission": "The exact official submission window was saved.",
    "gte_status": "The matching GTE result and reported clocks were saved. Legal clearance remains separate.",
    "ra_status": "The matching reverse-auction stage and parent evidence were saved.",
    "gem_cancellation": "GeM confirmed the cancellation against the protected bid original.",
}
STAGE_STATE_DETAILS = {
    "queued": "Waiting for the verification worker.",
    "running": "The verification worker is checking this stage.",
    "partial": "The check left official evidence unresolved.",
    "blocked": "The check could not proceed.",
    "failed": "The check failed.",
    "excluded": "The stage was excluded from automatic processing.",
    "not_reached": "The job ended before this stage ran.",
}


def job_stage(row, job_state, active_lease, first_queued):
    kind, state, code = row["kind"], row["state"], row["code"]
    if state == "queued":
        if job_state == "running" and active_lease and first_queued:
            state = "running"
        elif job_state not in {"queued", "running"}:
            state = "not_reached"
    if state == "complete":
        detail = ("Reused previously verified original." if row["reused"] else STAGE_COMPLETE_DETAILS.get(kind, "Official evidence recorded."))
    else:
        detail = STAGE_CODE_DETAILS.get(code, STAGE_STATE_DETAILS.get(state, "Stage result recorded."))
    return {"kind": kind, "state": state, "code": code if code in STAGE_CODE_DETAILS else None, "detail": detail}


@router.get("/jobs")
def jobs(tender_id: UUID | None = None, limit: int = Query(default=50, ge=1, le=250)):
    with database_engine().connect() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        parameters = {"id": tender_id, "limit": limit, "stage_limit": JOB_STAGE_LIMIT + 1}
        condition = " WHERE (CAST(:id AS uuid) IS NULL OR tender_id=:id)"
        queue_paused = is_verification_paused(conn)
        result = conn.execute(text(f"""
            WITH recent_jobs AS (
                SELECT j.id,j.tender_id,j.action,j.state,j.reason,j.error_code,j.created_at,j.started_at,j.finished_at,j.not_before,
                    coalesce(nullif(t.verified_reference, ''), nullif(t.official_id, '')) AS bid_number,
                    t.title AS tender_title,
                    t.source_key AS source_key,
                    coalesce(src.name, t.source_key) AS source_name,
                    t.deadline AS closing_date,
                    t.url AS official_url,
                    coalesce(j.lease_until > transaction_timestamp(),false) AS active_lease,
                    {priority_tier_sql("j.action")} AS priority_tier,
                    (j.state='queued' AND coalesce(j.error_code,'')<>'PAUSED' AND {starvation_promoted_sql("j.action", "j.created_at")}) AS starvation_promoted,
                    EXISTS(SELECT FROM tender_documents d WHERE d.tender_id=t.id AND d.provenance='official_retrieval') AS has_saved_original,
                    (
                        EXISTS(SELECT FROM active_tenders a WHERE a.id=t.id)
                        OR t.procurement_status IN ('closed','cancelled','withdrawn')
                        OR (t.deadline_verified AND t.deadline<=now())
                        OR {OUTSIDE_TARGET_SQL}
                        OR {NON_QUALIFYING_BOQ_SQL}
                    ) AS final_tender_state
                FROM verification_jobs j
                JOIN tenders t ON t.id=j.tender_id
                LEFT JOIN sources src ON src.key=t.source_key
                WHERE (CAST(:id AS uuid) IS NULL OR j.tender_id=:id)
                ORDER BY j.id DESC LIMIT :limit
            )
            SELECT j.*,coalesce(s.stages,'[]'::jsonb) AS stages
            FROM recent_jobs j LEFT JOIN LATERAL (
                SELECT jsonb_agg(jsonb_build_object('kind',kind,'state',state,'code',code,
                    'reused',detail='Reused previously verified original.') ORDER BY priority,id) AS stages
                FROM (
                    SELECT id,kind,state,code,detail,""" + STAGE_PRIORITY + """ AS priority FROM verification_steps
                    WHERE job_id=j.id ORDER BY priority,id LIMIT :stage_limit
                ) limited_steps
            ) s ON true ORDER BY j.id DESC
        """), parameters).mappings().all()
        counts = dict(conn.execute(text("SELECT state,count(*) FROM verification_jobs" + condition + " GROUP BY state"),
                                   parameters).all())
        queue_stats = conn.execute(text(f"""
            SELECT
                count(*) FILTER (WHERE j.state='queued' AND coalesce(j.error_code,'')<>'PAUSED') AS pending,
                count(*) FILTER (WHERE j.state='queued' AND j.error_code='PAUSED') AS paused,
                count(*) FILTER (WHERE j.state='queued' AND coalesce(j.error_code,'')<>'PAUSED' AND {starvation_promoted_sql("j.action", "j.created_at")}) AS starvation_promoted,
                count(*) FILTER (WHERE j.state='running') AS running,
                count(*) FILTER (WHERE j.state='complete') AS completed,
                count(*) FILTER (WHERE j.state='partial') AS partial,
                count(*) FILTER (WHERE j.state='blocked') AS blocked,
                count(*) FILTER (WHERE j.state='failed') AS failed
            FROM verification_jobs j JOIN tenders t ON t.id=j.tender_id
            WHERE (CAST(:id AS uuid) IS NULL OR j.tender_id=:id)
        """), parameters).mappings().one()
        eligible = conn.scalar(
            text(RECONCILIATION_CANDIDATES_SQL + "SELECT count(*) FROM candidates"),
            reconciliation_parameters(tender_id),
        )
        # Mutually exclusive tender-level backlog buckets (precedence:
        # buyer_clarification > human_review > externally_blocked) so one unresolved
        # tender is never double-counted across operator-attention summary counters.
        backlog_stats = conn.execute(text(f"""
            WITH latest_job AS (
                SELECT DISTINCT ON (tender_id) tender_id, state, error_code, reason
                FROM verification_jobs
                WHERE action <> 'reprocess_saved'
                ORDER BY tender_id, id DESC
            ), classified_backlog AS (
                SELECT
                    t.id,
                    CASE
                        WHEN t.review_state = 'excluded'
                          OR EXISTS(SELECT FROM active_tenders a WHERE a.id = t.id)
                          OR t.procurement_status IN ('closed','cancelled','withdrawn')
                          OR {OUTSIDE_TARGET_SQL}
                          OR {NON_QUALIFYING_BOQ_SQL}
                        THEN NULL
                        WHEN lj.error_code = ANY(:buyer_codes)
                          OR EXISTS(
                              SELECT FROM verification_evidence e
                              WHERE e.tender_id = t.id AND e.field = 'gem_corrigendum_pending'
                          )
                        THEN 'buyer_clarification'
                        WHEN t.auto_verification_conflict
                          OR EXISTS(
                              SELECT FROM pending_tender_legal_review p
                              WHERE p.tender_id = t.id AND p.kind = 'amendment'
                          )
                          OR lj.error_code = ANY(:human_codes)
                        THEN 'human_review'
                        WHEN EXISTS(SELECT FROM sources s WHERE s.key = t.source_key AND s.status = 'disabled')
                          OR lj.error_code = ANY(:external_codes)
                          OR EXISTS(
                              SELECT FROM scan_hosts h
                              WHERE h.host = split_part(t.url,'/',3) AND h.block_code IS NOT NULL
                          )
                        THEN 'externally_blocked'
                        ELSE NULL
                    END AS backlog_bucket
                FROM tenders t
                LEFT JOIN latest_job lj ON lj.tender_id = t.id
                WHERE (CAST(:id AS uuid) IS NULL OR t.id = :id)
            )
            SELECT
                count(*) FILTER (WHERE backlog_bucket = 'externally_blocked') AS externally_blocked,
                count(*) FILTER (WHERE backlog_bucket = 'buyer_clarification') AS buyer_clarification,
                count(*) FILTER (WHERE backlog_bucket = 'human_review') AS human_review
            FROM classified_backlog
        """), {
            "id": tender_id,
            "external_codes": list(WAITING_EXTERNAL_CODES),
            "buyer_codes": list(BUYER_CLARIFICATION_CODES),
            "human_codes": list(HUMAN_ACTION_CODES - {"PAUSED"}),
        }).mappings().one()

        history = []
        classifications = defaultdict(int)
        for row in result:
            job = dict(row)
            active_lease = job.pop("active_lease")
            has_saved_original = job.pop("has_saved_original")
            final_tender_state = job.pop("final_tender_state")
            closing_date = job.get("closing_date")
            job["closing_date"] = closing_date.isoformat() if isinstance(closing_date, datetime) else closing_date
            priority_tier = int(job.get("priority_tier") or 3)
            stages = job.pop("stages")
            first_queued = True
            job["steps"] = []
            for stage in stages[:JOB_STAGE_LIMIT]:
                job["steps"].append(job_stage(stage, job["state"], active_lease, first_queued))
                if stage["state"] == "queued":
                    first_queued = False
            job["steps_truncated"] = len(stages) > JOB_STAGE_LIMIT
            job["lease_expired"] = job["state"] == "running" and not active_lease
            job["paused"] = job["state"] == "queued" and job["error_code"] == "PAUSED"
            job["priority_tier"] = priority_tier
            job["effective_priority_tier"] = 1 if job.get("starvation_promoted") else priority_tier
            job["starvation_promoted"] = bool(job.get("starvation_promoted"))
            job["priority_label"] = PRIORITY_LABELS.get(priority_tier, "unresolved")
            classification = classify_job_error(
                job["state"], job["error_code"], job["steps"],
                has_saved_original=has_saved_original, reason=job.get("reason") or "",
                final_tender_state=final_tender_state,
            )
            job["error_classification"] = classification
            if classification:
                classifications[classification] += 1
            history.append(job)
        summary = {
            "pending": int(queue_stats["pending"]),
            "paused": int(queue_stats["paused"]),
            "starvation_promoted": int(queue_stats["starvation_promoted"]),
            "anti_starvation_hours": ANTI_STARVATION_PROMOTION_HOURS,
            "eligible": eligible,
            "running": int(queue_stats["running"]),
            "completed": int(queue_stats["completed"]),
            "partial": int(queue_stats["partial"]),
            "blocked": int(queue_stats["blocked"]),
            "failed": int(queue_stats["failed"]),
            "externally_blocked": int(backlog_stats["externally_blocked"]),
            "human_review": int(backlog_stats["human_review"]),
            "buyer_clarification": int(backlog_stats["buyer_clarification"]),
        }
        return {
            "jobs": history,
            "counts": counts,
            "paused": queue_paused,
            "summary": summary,
            "summary_scope": "backlog_tenders",
            "error_classifications": dict(classifications),
            "error_classifications_scope": "recent_jobs",
        }


def lock_tender(conn, tender_id):
    return conn.execute(text("""SELECT t.*,
        v.checked_at IS NOT NULL AS manual_legal,v.checked_at AS manual_checked_at,
        v.status AS manual_status,v.source_url AS manual_source_url,
        EXISTS(SELECT FROM manual_review_decisions r WHERE r.tender_id=t.id) AS manual_review
        FROM tenders t LEFT JOIN LATERAL (SELECT checked_at,status,source_url FROM tender_verifications
            WHERE tender_id=t.id ORDER BY checked_at DESC,id DESC LIMIT 1) v ON true
        WHERE t.id=:id FOR NO KEY UPDATE OF t"""),{"id":tender_id}).mappings().one()


def add_step(conn, job_id, kind, url):
    if kind in {"document","related"}:
        route = document_route(url)
        if not route:
            if isinstance(url, str) and url:
                record_unsupported_step(conn, job_id, kind, url)
            return
        url = route[0]
    conn.execute(text("""INSERT INTO verification_steps(job_id,kind,url) VALUES (:job,:kind,:url)
        ON CONFLICT DO NOTHING"""),{"job":job_id,"kind":kind,"url":url})


def record_unsupported_step(conn, job_id, kind, identity, *, listing_scope=False):
    if listing_scope:
        marker = identity
        detail = "Check the attachments on this official listing and record an official source check against the listing URL."
    else:
        marker = "unsupported:" + sha256(identity.encode()).hexdigest()
        detail = "A listed attachment is outside the reviewed retrieval routes. Check it manually."
    conn.execute(text("""
        INSERT INTO verification_steps(job_id,kind,url,state,code,detail,finished_at)
        VALUES (:job,:kind,:marker,'blocked','UNSUPPORTED_ROUTE',:detail,clock_timestamp())
        ON CONFLICT DO NOTHING
    """), {"job": job_id, "kind": kind, "marker": marker, "detail": detail})


def related_steps(conn, job, payload, listing_url):
    links = payload.get("linked_notices") or []
    for link in links[:20]:
        if isinstance(link,dict):
            add_step(conn,job["id"],"related",link.get("url"))
    if len(links) > 20 or payload.get("unreviewed_related_count", 0):
        record_unsupported_step(conn, job["id"], "related", listing_url, listing_scope=True)


def skims_archive(conn):
    rows = conn.execute(text("""
        SELECT id,tender_id,payload FROM source_observations
        WHERE source_key='skims' AND observation_key=ANY(:keys)
            AND payload->>'reference'=:ref AND payload->>'kind'='supplemental'
    """), {"keys": [stable_hash("skims", article) for article in SKIMS_ARTICLES], "ref": SKIMS_REFERENCE}).mappings()
    return [row for row in rows if (slug := SKIMS_ARTICLES.get(row["payload"].get("listing_notice_id")))
            and row["payload"].get("notice_url") == SKIMS_IMPORTS + slug
            and row["payload"].get("listed_references") == [SKIMS_REFERENCE]]


def prepare_skims_cancellation(conn):
    # Reconcile both earlier scans and newly discovered copies of the reviewed articles.
    articles = skims_archive(conn)
    if (not any(row["payload"]["listing_notice_id"] == "10719" for row in articles)
            or all(row["tender_id"] for row in articles)):
        return
    namespace = "gem:issuer-id:" + SKIMS_REFERENCE
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:namespace,101))"), {"namespace": namespace})
    owners = conn.execute(text("""
        SELECT id,review_state FROM tenders
        WHERE verified_reference=:ref OR (upper(official_id)=:ref AND
            (identity_namespace=:namespace OR source_key IN ('gem','gem-global','aiims-bilaspur','hll','icmr')))
        LIMIT 2
    """), {"ref": SKIMS_REFERENCE, "namespace": namespace}).all()
    if len(owners) > 1 or (owners and owners[0].review_state == "excluded"):
        return
    tender_id = owners[0].id if owners else conn.scalar(text("""
        INSERT INTO tenders(identity_namespace,official_id,title,source_key,url)
        SELECT :namespace,:ref,'ICU ventilators · ' || :ref,key,:url FROM sources WHERE key='gem'
        RETURNING id
    """), {"namespace": namespace, "ref": SKIMS_REFERENCE, "url": SKIMS_ORIGINAL})
    if not tender_id or any(row["tender_id"] and row["tender_id"] != tender_id for row in articles):
        return
    updated = conn.execute(text("""
        UPDATE source_observations SET tender_id=:tender WHERE id=ANY(:ids) AND tender_id IS NULL RETURNING id
    """), {"tender": tender_id, "ids": [row["id"] for row in articles]}).scalars().all()
    if not any(row["id"] in updated and row["payload"]["listing_notice_id"] == "10719" for row in articles):
        return
    job = conn.scalar(text("""
        INSERT INTO verification_jobs(tender_id,action,reason) VALUES(:tender,'verify',
            'The archived SKIMS cancellation requires the GeM original and the exact cancelled-bid result.')
        ON CONFLICT DO NOTHING RETURNING id
    """), {"tender": tender_id})
    if not job:
        job = conn.scalar(text("""SELECT id FROM verification_jobs WHERE tender_id=:tender
            AND state IN ('queued','running') FOR UPDATE"""), {"tender": tender_id})
    if job:
        add_step(conn, job, "document", SKIMS_ORIGINAL)
        add_step(conn, job, "gem_cancellation", gem.LISTING)


def initialize(conn, job, tender):
    if job["action"] == "reprocess_saved":
        conn.execute(text("""INSERT INTO verification_steps(job_id,kind,url,digest)
            SELECT DISTINCT ON (d.source_url) :job,CASE WHEN d.manual_amendment_at IS NOT NULL OR EXISTS (
                SELECT FROM verification_steps old JOIN verification_jobs j ON j.id=old.job_id
                  WHERE j.tender_id=:tender AND old.url=d.source_url AND old.kind='related')
                THEN 'related' ELSE 'document' END,d.source_url,d.digest
            FROM tender_documents d JOIN document_files f USING(digest)
            WHERE d.tender_id=:tender AND d.provenance='official_retrieval' AND d.source_url IS NOT NULL
                AND (d.manual_amendment_at IS NOT NULL OR NOT EXISTS (
                    SELECT FROM attachment_inspections a WHERE a.url=d.source_url AND a.digest=d.digest))
                AND (f.findings->>'parser_version' IS DISTINCT FROM :version OR NOT EXISTS (
                    SELECT FROM verification_evidence e WHERE e.tender_id=:tender AND e.document_hash=d.digest
                       AND e.parser_version=:version))
                AND NOT EXISTS (SELECT FROM verification_jobs j JOIN verification_steps s ON s.job_id=j.id
                    WHERE j.tender_id=:tender AND j.action='reprocess_saved' AND s.url=d.source_url
                        AND s.digest=d.digest AND s.state IN ('complete','partial')
                        AND s.detail LIKE 'Saved document replay ' || :version || '.%')
            ORDER BY d.source_url,d.imported_at DESC ON CONFLICT DO NOTHING
        """), {"job":job["id"], "tender":tender["id"], "version":PARSER_VERSION})
        conn.execute(text("UPDATE verification_jobs SET initialized=true WHERE id=:id"), {"id":job["id"]})
        return
    rows = conn.execute(text("""SELECT DISTINCT ON(source_key,listing_url) source_key,listing_url,payload
        FROM source_observations WHERE tender_id=:id AND source_key=ANY(:sources)
        ORDER BY source_key,listing_url,coalesce(reappeared_at,observed_at) DESC,id DESC"""),
        {"id":tender["id"],"sources":list(AUTOMATIC_SOURCES)}).mappings().all()
    full = job["action"] in FULL_CHECK_ACTIONS
    if full and tender["source_key"] in AUTOMATIC_SOURCES:
        add_step(conn,job["id"],"document",tender["url"])
    for row in rows:
        if full:
            add_step(conn,job["id"],"document",row["payload"].get("url"))
        related_steps(conn,job,row["payload"],row["listing_url"])
        if row["source_key"]=="aiims-bilaspur" and row["listing_url"] in BILASPUR_LISTINGS:
            add_step(conn,job["id"],"bilaspur_listing",row["listing_url"])
        if row["source_key"]=="aiims-rishikesh" and row["listing_url"] == RISHIKESH_LISTING:
            add_step(conn,job["id"],"rishikesh_listing",row["listing_url"])
        if row["source_key"]=="hll" and row["listing_url"] in HLL_LISTINGS:
            add_step(conn,job["id"],"hll_listing",row["listing_url"])
    ref = tender["verified_reference"] or tender["official_id"]
    if tender["source_key"] == "hp-etenders" and ref == CHAMBA_REFERENCE:
        add_step(conn, job["id"], "chamba_submission", CHAMBA_LISTING)
    has_gem_listing = tender["source_key"] in {"gem", "aiims-rishikesh", "hll"} or any(row["source_key"] == "gem" for row in rows)
    has_cancellation = ref == SKIMS_REFERENCE and any(row["tender_id"] == tender["id"]
            and row["payload"]["listing_notice_id"] == "10719" for row in skims_archive(conn))
    if has_cancellation:
        if full:
            add_step(conn, job["id"], "document", SKIMS_ORIGINAL)
        add_step(conn, job["id"], "gem_cancellation", gem.LISTING)
    elif gem.BID_NUMBER.fullmatch(ref) and "/R/" not in ref and has_gem_listing:
        add_step(conn,job["id"],"gem_status",gem.LISTING)
    if gem.BID_NUMBER.fullmatch(ref) and "/B/" in ref and (tender["source_key"] == "gem-global"
            or any(row["source_key"] == "gem-global" for row in rows)):
        add_step(conn, job["id"], "gte_status", GTE_LISTING)
    if gem.BID_NUMBER.fullmatch(ref) and "/R/" in ref and has_gem_listing:
        add_step(conn, job["id"], "ra_status", gem.LISTING)
    conn.execute(text("UPDATE verification_jobs SET initialized=true WHERE id=:job"),{"job":job["id"]})


def finish_job(conn, job, state, reason, code=None, delay=0):
    conn.execute(text("""UPDATE verification_jobs SET state=:state,reason=:reason,error_code=:code,
        lease_token=NULL,lease_until=NULL,not_before=clock_timestamp()+(:delay * interval '1 second'),
        finished_at=CASE WHEN :state='queued' THEN NULL ELSE clock_timestamp() END WHERE id=:job"""),
        {"job":job["id"],"state":state,"reason":reason[:1000],"code":code,"delay":delay})


def clear_unconfirmed_open(conn, tender):
    if tender["procurement_status"] == "open" and not tender["manual_legal"]:
        conn.execute(text("UPDATE tenders SET procurement_status='unknown',verification_at=NULL WHERE id=:id"),
                     {"id": tender["id"]})
        return True
    return False


def finish_checks(conn, job, tender):
    steps = conn.execute(text("SELECT kind,state,code,detail FROM verification_steps WHERE job_id=:id ORDER BY id"),
                         {"id":job["id"]}).mappings().all()
    if not steps:
        finish_job(conn,job,"partial","No reviewed official route is available for this requested check.","UNSUPPORTED_ROUTE")
        return
    if any(s["state"]=="excluded" for s in steps):
        finish_job(conn,job,"blocked","Institution excluded from automatic processing.","INSTITUTION_EXCLUDED")
        return
    problems = list(dict.fromkeys(s["detail"] for s in steps if s["state"] != "complete"))
    listing_dates = conn.execute(text("""
        SELECT DISTINCT value,source_url,excerpt LIKE 'Published closing date %' AS original_listing_date
        FROM verification_evidence
        WHERE job_id=:id AND field='listing_effective_date'
    """), {"id": job["id"]}).all()
    original_dates = set()
    if listing_dates and any(s["kind"] == "gem_status" and s["state"] == "complete" for s in steps):
        original_dates = set(conn.execute(text("""
            SELECT DISTINCT left(value,10) FROM verification_evidence
            WHERE tender_id=:tender AND field='original_deadline' AND EXISTS (
                SELECT FROM verification_evidence WHERE job_id=:job
                    AND field='gem_corrigendum_result' AND value='extension')
        """), {"tender":tender["id"],"job":job["id"]}).scalars())
    mismatches = [url for value,url,original in listing_dates if tender["deadline_date"]
                  and value != tender["deadline_date"].isoformat() and not (original and value in original_dates)]
    if mismatches:
        mark_conflict(conn, job, MIRROR_DEADLINE_CONFLICT, sorted(mismatches)[0])
        problems.append("Official listing and document deadlines still disagree.")
    elif original_dates and tender["auto_verification_conflict"] and not tender["manual_legal"]:
        conn.execute(text("""UPDATE tenders SET auto_verification_conflict=EXISTS (
            SELECT FROM verification_evidence e WHERE e.tender_id=:id AND e.field='conflict'
                AND NOT (e.value=:conflict AND e.source_url=ANY(:checked_mirrors))
                AND NOT (e.value=:gem_conflict AND e.source_url=:gem_listing)) WHERE id=:id"""),
            {"id":tender["id"],"conflict":MIRROR_DEADLINE_CONFLICT,
             "checked_mirrors":sorted({url for _,url,_ in listing_dates}),
             "gem_conflict":GEM_DEADLINE_CONFLICT,"gem_listing":gem.LISTING})
        tender = lock_tender(conn, job["tender_id"])
    holds = conn.execute(text("SELECT kind,url FROM pending_tender_legal_review WHERE tender_id=:id"),
                         {"id":tender["id"]}).all()
    amendment_unresolved = any(kind == "amendment" and not url.startswith("manual-document:") for kind, url in holds)
    cleared_open = amendment_unresolved and clear_unconfirmed_open(conn, tender)
    if amendment_unresolved:
        problems.append("A known linked amendment still requires official verification.")
    if any(url.startswith("manual-document:") for _, url in holds):
        problems.append("An imported amendment requires review of the exact document.")
    if any(kind == "listing_change" for kind, _ in holds):
        problems.append("A changed official listing still requires verification.")
    checked_gem_amendments = conn.scalar(text("""SELECT EXISTS(SELECT FROM verification_evidence
        WHERE job_id=:id AND field='gem_corrigendum_result')"""), {"id":job["id"]})
    if (any(s["kind"] == "gem_status" for s in steps) and not checked_gem_amendments
            and not any(s["kind"] in INSTITUTION_LISTINGS for s in steps)):
        problems.append("This GeM route checks the original and ongoing status. Independent amendment coverage is unavailable.")
    line_checks = conn.execute(text("""
        SELECT EXISTS(SELECT FROM tender_items WHERE tender_id=:id AND classification='confirmed'),
               EXISTS(SELECT FROM current_tender_regions WHERE tender_id=:id),
               EXISTS(SELECT FROM verified_equipment_destinations WHERE tender_id=:id)
    """), {"id":tender["id"]}).one()
    has_equipment, has_target, has_link = line_checks
    if not has_equipment:
        problems.append("Qualifying purchased equipment is unconfirmed.")
    if not has_target:
        problems.append("Target delivery location is unverified.")
    if has_equipment and has_target and not has_link:
        problems.append("The official delivery evidence does not identify the qualifying equipment line.")
    if not tender["deadline_verified"]:
        problems.append("Submission time is unpublished or unverified.")
    if cleared_open or tender["procurement_status"]=="unknown" or not tender["verification_at"]:
        problems.append("Current procurement status has no official confirmation.")
    elif tender["verification_at"] < datetime.now(timezone.utc) - timedelta(days=7):
        problems.append("The last authoritative status check is outside the seven-day freshness window.")
    if tender["auto_verification_conflict"]:
        problems.append("Official evidence conflicts and needs review.")
    if not problems:
        finish_job(conn,job,"complete","Official fields and current status checks completed.")
    else:
        blocked = all(s["state"]=="blocked" for s in steps)
        code = next((s["code"] for s in steps if s["code"]),None)
        finish_job(conn,job,"blocked" if blocked else "partial"," ".join(problems),code)


def claim():
    with database_engine().begin() as conn:
        if is_verification_paused(conn):
            return None
        prepare_skims_cancellation(conn)
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id,action,reason)
            SELECT t.id,CASE WHEN t.source_key='gem' THEN 'recheck_status' ELSE 'verify' END,
                'The published submission window has opened. Waiting for a current official check.'
            FROM current_submission_windows w JOIN tenders t ON t.id=w.tender_id
            WHERE w.observed_at<w.opens_at AND w.opens_at<=now() AND w.closes_at>now()
              AND t.review_state<>'excluded' AND t.procurement_status NOT IN ('cancelled','withdrawn')
              AND (t.source_key='gem' OR (t.source_key='hp-etenders' AND t.official_id=:chamba))
              AND NOT EXISTS (SELECT FROM verification_jobs j WHERE j.tender_id=t.id AND (
                    j.state IN ('queued','running') OR j.created_at>=w.opens_at AND j.action IN ('verify','recheck_status')))
            ORDER BY w.opens_at,t.id LIMIT 25 ON CONFLICT DO NOTHING
        """), {"chamba": CHAMBA_REFERENCE})
        conn.execute(text("""
            INSERT INTO verification_jobs(tender_id,action,reason)
            SELECT t.id,'verify','Official listing evidence changed during verification. Waiting for a fresh check.'
            FROM verification_listing_changes c JOIN tenders t ON t.id=c.tender_id
            WHERE t.review_state<>'excluded'
                AND (t.source_key=ANY(:sources) OR EXISTS(SELECT FROM source_observations o
                    WHERE o.tender_id=t.id AND o.source_key=ANY(:sources)))
                AND NOT EXISTS (SELECT FROM verification_jobs j WHERE j.tender_id=t.id AND (
                    j.state IN ('queued','running') OR j.created_at>c.changed_at))
            ORDER BY c.changed_at,t.id LIMIT 25 ON CONFLICT DO NOTHING
        """), {"sources": list(AUTOMATIC_SOURCES)})
        # Anti-starvation aging: any queued job older than ANTI_STARVATION_PROMOTION_HOURS
        # is promoted ahead of fresh Tier 1/2 bursts and drained strictly oldest-first.
        # Host-contention coordination: yield verification jobs targeting a portal host
        # that currently has pending/running pages in an active scan (e.g. bidplus.gem.gov.in
        # during a Comprehensive Scan) or an active pacing/backoff gate, while allowing
        # non-contending hosts, local saved-document replays, and finalization to proceed.
        busy_scan_hosts = sorted(active_scan_hosts(conn))
        aged_expr = f"j.created_at <= clock_timestamp() - interval '{ANTI_STARVATION_PROMOTION_HOURS} hours'"
        target_host_expr = """CASE
            WHEN j.action = 'reprocess_saved' THEN NULL
            WHEN j.initialized AND next_step.url IS NULL THEN NULL
            ELSE coalesce(next_step.host, nullif(split_part(t.url, '/', 3), ''))
        END"""
        job = conn.execute(text(f"""
            SELECT j.*
            FROM verification_jobs j
            JOIN tenders t ON t.id = j.tender_id
            LEFT JOIN LATERAL (
                SELECT vs.url, nullif(split_part(vs.url, '/', 3), '') AS host
                FROM verification_steps vs
                WHERE vs.job_id = j.id AND vs.state = 'queued'
                ORDER BY {STAGE_PRIORITY_VS}, vs.id
                LIMIT 1
            ) next_step ON j.initialized
            LEFT JOIN scan_hosts sh ON sh.host = ({target_host_expr})
            WHERE ((j.state='queued' AND j.not_before<=clock_timestamp() AND coalesce(j.error_code,'')<>'PAUSED') OR
                   (j.state='running' AND j.lease_until<=clock_timestamp()))
              AND (({target_host_expr}) IS NULL OR NOT (({target_host_expr}) = ANY(:busy_scan_hosts)))
              AND (
                  ({target_host_expr}) IS NULL
                  OR sh.host IS NULL
                  OR sh.block_code IS NOT NULL
                  OR (
                      (sh.lease_until IS NULL OR sh.lease_until <= clock_timestamp())
                      AND (sh.next_allowed IS NULL OR sh.next_allowed <= clock_timestamp())
                  )
              )
            ORDER BY
                (j.started_at IS NULL),
                CASE WHEN {aged_expr} THEN 0 ELSE 1 END,
                CASE WHEN {aged_expr} THEN j.created_at ELSE NULL END ASC NULLS LAST,
                {priority_tier_sql("j.action")},
                t.deadline ASC NULLS LAST,
                j.not_before,
                j.id
            FOR UPDATE OF j SKIP LOCKED LIMIT 1
        """), {"busy_scan_hosts": busy_scan_hosts}).mappings().first()
        if not job:
            return None
        tender = lock_tender(conn,job["tender_id"])
        if tender["review_state"]=="excluded":
            finish_job(conn,job,"blocked","Institution or tender excluded from automatic processing.","EXCLUDED")
            return {}
        if not job["initialized"]:
            initialize(conn,job,tender)
        step = conn.execute(text("""SELECT * FROM verification_steps WHERE job_id=:job AND state='queued'
            ORDER BY """ + STAGE_PRIORITY + ",id LIMIT 1"),{"job":job["id"]}).mappings().first()
        if not step:
            finish_checks(conn,job,tender)
            return {}
        # Cache pages briefly to avoid repeatedly requesting the same cross-publication list for several candidates.
        ref = tender["verified_reference"] or tender["official_id"]
        cache_key = (
            step["url"] + "#public-amendments-v2:" + ref if step["kind"] == "gem_status"
            else HLL_LISTING + "#hll-v1:" + ref if step["kind"] == "hll_listing"
            else step["url"]
        )
        cache = None
        if step["kind"] == "gem_status" or step["kind"] in INSTITUTION_LISTINGS:
            cache = conn.execute(text("""SELECT * FROM verification_source_cache WHERE cache_key=:key
                AND checked_at>=clock_timestamp()-interval '10 minutes'"""),{"key":cache_key}).mappings().first()
        elif step["kind"] not in {"chamba_submission", *INDEPENDENT_STATUS} and job["action"] in {
            "retry_incomplete", "verify_closest", "resume_incomplete", "retry_failures", "reprocess_saved",
            "verify_target_candidates", "verify_likely_active", "verify_deadline_unknown", "verify_recently_discovered",
        }:
            cached_document = conn.execute(text("""SELECT d.digest,f.kind,d.imported_at FROM tender_documents d JOIN document_files f USING(digest)
                WHERE d.tender_id=:id AND d.source_url=:url AND d.provenance='official_retrieval'
                ORDER BY d.imported_at DESC LIMIT 1"""),{"id":tender["id"],"url":step["url"]}).mappings().first()
            if cached_document:
                body = read_protected_original(cached_document["digest"])
                if body is not None:
                    cache = {"body": body, "kind": cached_document["kind"], "checked_at": cached_document["imported_at"]}
            if job["action"] == "reprocess_saved" and (cache is None or cached_document["digest"] != step["digest"]):
                conn.execute(text("""UPDATE verification_steps SET state='failed',code='DOCUMENT_ERROR',detail=:detail,
                    finished_at=clock_timestamp() WHERE id=:id"""),
                    {"id":step["id"],"detail":f"Saved document replay {PARSER_VERSION}. Protected checksum could not be verified."})
                finish_job(conn,job,"queued","Continuing with the other protected originals.")
                return {}
        token = uuid4()
        host = urlsplit(step["url"]).netloc
        if cache is None:
            if host in busy_scan_hosts:
                finish_job(
                    conn, job, "queued",
                    "Deferred while an active scan is querying this official portal.",
                    delay=SCAN_CONTENTION_YIELD_SECONDS,
                )
                return {}
            conn.execute(text("INSERT INTO scan_hosts(host) VALUES(:host) ON CONFLICT DO NOTHING"),{"host":host})
            gate = conn.execute(text("""SELECT *,clock_timestamp() AS current_time FROM scan_hosts
                WHERE host=:host FOR UPDATE"""),{"host":host}).mappings().one()
            if gate["block_code"]:
                conn.execute(text("""UPDATE verification_steps SET state='blocked',code=:code,
                    detail=:detail,finished_at=clock_timestamp() WHERE id=:id"""),
                    {"code":gate["block_code"],"detail":f"Official portal is on hold ({gate['block_code']}).","id":step["id"]})
                finish_job(conn,job,"queued","Checking remaining official sources.")
                return {}
            until = max(filter(None,(gate["current_time"],gate["next_allowed"],
                min(gate["lease_until"],gate["current_time"]+timedelta(seconds=3)) if gate["lease_until"] else None)))
            if until>gate["current_time"]:
                finish_job(conn,job,"queued","Waiting for the official portal request interval.",
                           delay=max(2,(until-gate["current_time"]).total_seconds()))
                return {}
            conn.execute(text("""UPDATE scan_hosts SET lease_token=:token,lease_until=clock_timestamp()+interval '120 seconds'
                WHERE host=:host"""),{"host":host,"token":token})
        conn.execute(text("""UPDATE verification_jobs SET state='running',lease_token=:token,
            lease_until=clock_timestamp()+interval '150 seconds',started_at=coalesce(started_at,clock_timestamp()),
            reason=:detail WHERE id=:id"""),{"id":job["id"],"token":token,"detail":"Checking "+step["kind"].replace("_"," ")+". "})
        attempt = conn.scalar(text("""UPDATE verification_steps SET measured_attempts=measured_attempts+1
                                  WHERE id=:id RETURNING measured_attempts"""), {"id": step["id"]})
        return dict(job=job,tender=tender,step=step,token=token,host=host,cache=cache,cache_key=cache_key,ref=ref,attempt=attempt)


def process_listing(conn, claim_data, tender, notices, digest, at):
    job,step = claim_data["job"],claim_data["step"]
    url,kind = step["url"],step["kind"]
    ref = (tender["verified_reference"] or tender["official_id"]).upper()
    matches = [n for n in notices if (n.get("reference") or "").upper() == ref]
    if kind in INSTITUTION_LISTINGS and (len(matches) != 1 or kind == "rishikesh_listing"):
        keys = set(conn.execute(text("""SELECT observation_key FROM source_observations
            WHERE tender_id=:id AND source_key=:source AND listing_url=:url"""),
            {"id":tender["id"],"source":INSTITUTION_LISTINGS[kind],"url":url}).scalars())
        matches = [n for n in notices if n.get("key") in keys]
    if len(matches)!=1:
        if kind == "gem_status":
            clear_unconfirmed_open(conn, tender)
        return "partial","LISTING_UNCONFIRMED","Exact candidate was absent or ambiguous on this listing. Status remains unverified."
    notice=matches[0]
    if kind in INSTITUTION_LISTINGS:
        related_steps(conn,job,notice,url)
        if job["action"] in FULL_CHECK_ACTIONS:
            add_step(conn,job["id"],"document",notice.get("url"))
        extension=notice.get("listed_extension_date")
        fresh_day=extension or notice.get("listed_end_date")
        if fresh_day:
            evidence(conn,job,"listing_effective_date",fresh_day,"Institution tender row",
                     f"Published {'extended' if extension else 'closing'} date {fresh_day}",url,digest,at)
        links=notice.get("linked_notices") or []
        total = len(links) + notice.get("unreviewed_related_count", 0)
        evidence(conn,job,"corrigenda_listing",f"{total} linked notices","Institution tender row",
                 f"The matching public row lists {total} related notice(s).",url,digest,at)
        return "complete",None,"Matching institutional row and its linked notices were checked."
    if tender["source_key"] == "hll" and job["action"] in FULL_CHECK_ACTIONS:
        add_step(conn, job["id"], "document", notice.get("url"))
    # Compare the clock shown in the public UI with the IST original. The form renders
    # this sort field's UTC digits directly rather than applying a timezone conversion.
    evidence(conn,job,"ongoing_listing",ref,"GeM ongoing bids search",
             f"Exact issuer ID {ref} appeared under the official ongoing-bids filter.",url,digest,at)
    date_value=notice.get("source_end_timestamp")
    if date_value:
        evidence(conn,job,"listing_end_timestamp",date_value,"GeM ongoing bids search",
                 f"The listing supplied final_end_date_sort {date_value}.",url,digest,at)
    try:
        sort_value = datetime.fromisoformat(date_value) if date_value else None
    except (TypeError, ValueError):
        sort_value = None
    displayed = sort_value.astimezone(timezone.utc).replace(tzinfo=IST) if sort_value and sort_value.tzinfo else None
    if displayed:
        evidence(conn,job,"listing_displayed_deadline",displayed.isoformat(),"GeM ongoing bids search",
                 "Closing date and clock digits rendered by the public form, compared in India Standard Time.",url,digest,at)
    amendment = notice.get("gem_amendment")
    if notice.get("gem_bid_type") and amendment is None:
        clear_unconfirmed_open(conn, tender)
        return "partial", "UNSUPPORTED_ROUTE", "This GeM bid type needs a manual amendment check."
    if amendment:
        amendment_url, amendment_hash = amendment["url"], amendment["digest"]
        location = "GeM public corrigendum"
        if amendment["state"] in {"extension", "extension_with_material_review"}:
            for entry in reversed(amendment.get("history", [])):
                if not publication_stamp({"value": entry["issued"]}):
                    clear_unconfirmed_open(conn, tender)
                    return "partial", "AMENDMENT_DEADLINE_UNVERIFIED", "A published amendment could not be dated in effect."
                if entry["kind"] == "material":
                    evidence(conn, job, "published_material_amendment", entry["issued"], location,
                             "A dated downloadable corrigendum is listed. Its terms require separate review.", amendment_url, amendment_hash, at)
                    continue
                evidence(conn, job, "published_deadline_revision", entry["closing"], location,
                         f"Updated {entry['issued']} IST. Closing time is the submission deadline.", amendment_url, amendment_hash, at)
                if entry.get("opening"):
                    evidence(conn, job, "published_opening_revision", entry["opening"], location,
                             f"Updated {entry['issued']} IST. Opening time is a separate event.", amendment_url, amendment_hash, at)
            closing = {"value": amendment["closing"], "location": location}
            issued = {"value": amendment["issued"], "location": location}
            _, amended = indian_deadline(closing["value"])
            if not amended or amended != displayed or not publication_stamp(issued):
                clear_unconfirmed_open(conn, tender)
                mark_conflict(conn, job, "GeM's published corrigendum and its ongoing listing disagree.",
                              amendment_url, amendment_hash)
                return "partial", "AMENDMENT_DEADLINE_UNVERIFIED", "The listed and amended closing times do not agree."
            if not explicit_deadline(conn, job, tender, closing, amendment_url, amendment_hash, issued):
                clear_unconfirmed_open(conn, tender)
                return "partial", "AMENDMENT_DEADLINE_UNVERIFIED", "The amendment chronology could not be established."
            if amendment.get("opening"):
                evidence(conn,job,"revised_opening",amendment["opening"],location,
                         "Opening time published separately from the submission deadline.",amendment_url,amendment_hash,at)
            tender = lock_tender(conn, job["tender_id"])
        evidence(conn,job,"gem_corrigendum_result",amendment["state"],location,
                 "The public action confirmed the available corrigendum information for this exact issuer ID.",
                 amendment_url,amendment_hash,at)
        if amendment["state"] == "extension_with_material_review":
            evidence(conn, job, "gem_corrigendum_pending", "Unresolved", location,
                     "The published submission extension matches the ongoing listing. Material terms still require review.",
                     amendment.get("details_url") or amendment_url, amendment_hash, at)
            clear_unconfirmed_open(conn, tender)
            if not tender["manual_legal"] and tender["auto_verification_conflict"]:
                conn.execute(text("""UPDATE tenders SET auto_verification_conflict=EXISTS (
                    SELECT FROM verification_evidence e WHERE e.tender_id=:id AND e.field='conflict'
                        AND (e.value<>:resolved OR e.source_url<>:url)) WHERE id=:id"""),
                    {"id": tender["id"], "resolved": GEM_DEADLINE_CONFLICT, "url": url})
            return "partial", "MATERIAL_AMENDMENT_REVIEW", "Submission deadline corroborated. The dated technical or commercial amendment remains under review."
    if not tender["deadline"] or displayed != tender["deadline"]:
        clear_unconfirmed_open(conn, tender)
        if tender["deadline"] and displayed:
            mark_conflict(conn,job,GEM_DEADLINE_CONFLICT,url,digest)
        return "partial","EFFECTIVE_TIME_UNCONFIRMED","The original exact closing instant was not corroborated by the ongoing listing."
    if ((not tender["manual_legal"] or tender["manual_status"] == "open")
            and tender["procurement_status"] not in {"withdrawn","cancelled","closed"}
            and (not tender["manual_checked_at"] or at >= tender["manual_checked_at"])):
        conn.execute(text("""UPDATE tenders SET procurement_status='open',verification_at=greatest(verification_at,:at),
            auto_verification_conflict=auto_verification_conflict AND EXISTS (
                SELECT FROM verification_evidence e WHERE e.tender_id=:id AND e.field='conflict'
                    AND (e.value<>:resolved OR e.source_url<>:url)) WHERE id=:id"""),
                     {"id":tender["id"],"at":at,"resolved":GEM_DEADLINE_CONFLICT,"url":url})
    return "complete",None,"Current ongoing status and exact closing instant matched the official bid."


def run_one_verification():
    task=claim()
    if task is None:
        return False
    if not task:
        return True
    with measure_job("verification_step", f"{task['job']['id']}:{task['step']['id']}",
                     task["tender"]["source_key"], task["attempt"]):
        return process_verification_task(task)


def persist_independent_status(conn, job, tender, kind, notices, at):
    reference = tender["verified_reference"] or tender["official_id"]
    if len(notices) != 1 or notices[0].get("reference") != reference:
        return "partial", "LISTING_UNCONFIRMED", "No unique matching result was shown on the exact official status route."
    notice = notices[0]
    if kind == "gem_cancellation":
        return persist_cancellation(conn, job, tender, notice, at)
    matching_original = conn.scalar(text("""
        SELECT EXISTS(SELECT FROM tender_documents d JOIN document_files f USING(digest)
            WHERE d.tender_id=:id AND d.source_url=:url AND d.provenance='official_retrieval'
              AND f.findings #>> '{fields,bid_reference,value}'=:reference
              AND (CAST(:parent AS text) IS NULL OR f.findings #>> '{fields,ra_parent_bid_reference,value}'=:parent))
    """), {"id": tender["id"], "url": notice["url"], "reference": reference,
            "parent": notice.get("parent_reference")})
    if not matching_original or (kind == "ra_status" and not notice.get("parent_reference")):
        return "partial", "IDENTITY_UNCONFIRMED", "The official result needs the matching protected original and parent reference."
    for field in notice["legal_evidence"]:
        evidence(conn, job, field["field"], field["value"], field["location"], field["excerpt"],
                 field["url"], field["digest"], at)
    if kind == "gte_status":
        return "partial", "AMENDMENT_REVIEW", "The GTE ongoing listing is verified. Independent amendment, cancellation and withdrawal evidence remains incomplete."
    return "complete", None, "The official result, printed reverse-auction status and matching parent were saved."


def persist_cancellation(conn, job, tender, notice, at):
    if (notice["reference"] != SKIMS_REFERENCE or notice.get("url") != SKIMS_ORIGINAL
            or not any(row["tender_id"] == tender["id"] and row["payload"]["listing_notice_id"] == "10719"
                       for row in skims_archive(conn))):
        return "partial", "IDENTITY_UNCONFIRMED", "The cancellation does not match the archived SKIMS notice and GeM bid."
    digest = conn.scalar(text("""
        SELECT d.digest FROM tender_documents d JOIN document_files f USING(digest)
        WHERE d.tender_id=:tender AND d.source_url=:url AND d.provenance='official_retrieval'
            AND f.findings #>> '{fields,bid_reference,value}'=:ref ORDER BY d.imported_at DESC LIMIT 1
    """), {"tender": tender["id"], "url": SKIMS_ORIGINAL, "ref": SKIMS_REFERENCE})
    if not digest or read_protected_original(digest) is None:
        return "partial", "IDENTITY_UNCONFIRMED", "The cancellation needs the checksum-verified matching GeM original."
    field = next((entry for entry in notice.get("legal_evidence", ()) if entry["field"] == "gem_cancelled_status"
                  and entry["value"] == "Bid Cancelled" and entry["url"] == gem.LISTING), None)
    if not field:
        return "partial", "LISTING_UNCONFIRMED", "The official exact search did not establish Bid Cancelled."
    evidence(conn, job, field["field"], field["value"], field["location"], field["excerpt"], field["url"], field["digest"], at)
    if ((tender["manual_legal"] and tender["manual_status"] != "cancelled")
            or tender["procurement_status"] in {"closed", "withdrawn"}
            or tender["verification_at"] and tender["verification_at"] > at):
        mark_conflict(conn, job, "The exact cancelled-bid result conflicts with an existing legal decision.", gem.LISTING, field["digest"])
        return "partial", "FIELD_CONFLICT", "Review the exact GeM cancellation against the existing decision."
    evidence(conn, job, "effective_terminal_status", "cancelled", field["location"], field["excerpt"], gem.LISTING, field["digest"], at)
    conn.execute(text("UPDATE tenders SET procurement_status='cancelled',verification_at=:at WHERE id=:id"),
                 {"at": at, "id": tender["id"]})
    return "complete", None, "GeM confirmed the cancellation against the protected bid original."


def process_verification_task(task):
    job,step,cache=task["job"],task["step"],task["cache"]
    digest=None
    failure=None
    result=None
    listing=step["kind"] == "gem_status" or step["kind"] in INSTITUTION_LISTINGS
    chamba_window = step["kind"] == "chamba_submission"
    independent_status = step["kind"] in INDEPENDENT_STATUS
    at=datetime.now(timezone.utc)
    try:
        if chamba_window:
            if step["url"] != CHAMBA_LISTING or task["ref"] != CHAMBA_REFERENCE:
                raise FetchError("UNSUPPORTED_ROUTE", "The exact Chamba procurement reference or route changed.")
            window = fetch_chamba_submission_window()
            digest, at = window["digest"], window["observed_at"]
        elif independent_status:
            if step["url"] != INDEPENDENT_STATUS[step["kind"]]:
                raise FetchError("UNSUPPORTED_ROUTE", "The independent official status route changed.")
            with measure("legal_verification"):
                if step["kind"] == "gte_status":
                    data, digest = check_gte_ongoing(task["ref"])
                elif step["kind"] == "gem_cancellation":
                    data, digest = check_cancellation(task["ref"])
                else:
                    data, digest = check_auction_result(task["ref"])
        elif listing:
            if cache:
                data,digest,at=cache["payload"],cache["digest"],cache["checked_at"]
            else:
                data,digest=fetch_listing(step["kind"],step["url"],task["ref"])
        else:
            if cache:
                blob,kind,at=cache["body"],cache["kind"],cache["checked_at"]
            else:
                if not document_space_available(MAX_DOCUMENT_BYTES):
                    raise FetchError("LOW_DISK_SPACE", "The disk threshold paused the official document download.")
                with measure("document_retrieval") as stage:
                    blob,kind=retrieve_document(step["url"])
                    stage["byte_length"] = len(blob)
            digest=sha256(blob).hexdigest()
            with database_engine().connect() as conn:
                findings=conn.scalar(text("SELECT findings FROM document_files WHERE digest=:digest AND findings->>'parser_version'=:v"),
                                     {"digest":digest,"v":PARSER_VERSION})
            if not findings or any("failed" in note.lower() or note.startswith("OCR was paused")
                                   for note in findings.get("notes",[])):
                try:
                    findings=extract_document(blob,kind,allow_ocr=document_space_available())
                except Exception:
                    findings={"items":[],"fields":{},"notes":["Extraction failed. Review the protected official original."],
                              "parser_version":PARSER_VERSION}
    except FetchError as exc:
        failure=exc
    except (ValueError, OSError, UnicodeError):
        failure=FetchError("DOCUMENT_ERROR","Official content could not be read or parsed.")
    except Exception:
        log.exception("Unexpected verification lookup error for job %s",job["id"])
        failure=FetchError("VERIFICATION_ERROR","The verification stage failed unexpectedly.")
    with measure("database_persistence") as persistence, database_engine().begin() as conn:
        owned=conn.scalar(text("""SELECT 1 FROM verification_jobs WHERE id=:id AND state='running'
            AND lease_token=:token AND lease_until>clock_timestamp() FOR UPDATE"""),{"id":job["id"],"token":task["token"]})
        blocked={"CAPTCHA_REQUIRED","ACCESS_DENIED","AUTH_REQUIRED","ROBOTS_DISALLOWED"}
        host_delay = 0.0
        if not cache:
            if failure is None or failure.error_code == "LOW_DISK_SPACE":
                host_delay = 2.0
            elif failure.error_code in TRANSIENT_BACKOFF_CODES:
                consecutive = _consecutive_host_transient_failures(conn, task["host"]) + 1
                host_delay = compute_transient_backoff(
                    consecutive,
                    error_code=failure.error_code,
                    retry_after_seconds=failure.retry_after_seconds,
                )
            else:
                host_delay = float(max(15, failure.retry_after_seconds or 0))
            conn.execute(text("""UPDATE scan_hosts SET lease_token=NULL,lease_until=NULL,
                next_allowed=greatest(next_allowed,clock_timestamp()+:delay),block_code=coalesce(block_code,:block)
                WHERE host=:host AND lease_token=:token"""),{"host":task["host"],"token":task["token"],
                    "delay":timedelta(seconds=host_delay),
                    "block":failure.error_code if failure and failure.error_code in blocked else None})
        if not owned:
            persistence["success"] = False
            return True
        tender=lock_tender(conn,job["tender_id"])
        if failure:
            if isinstance(failure, AmendmentLookupError):
                evidence(conn,job,"gem_corrigendum_pending","Unresolved", "GeM public corrigendum",
                         "The exact public bid reports a corrigendum whose contents still need verification.",
                         failure.details_url,failure.details_digest,at)
                clear_unconfirmed_open(conn, tender)
            state = "blocked" if failure.error_code in blocked or failure.error_code in {"RATE_LIMITED", "LOW_DISK_SPACE"} else (
                "partial" if failure.error_code == "AMENDMENT_REVIEW" else "failed")
            result=(state,failure.error_code,str(failure))
        elif tender["review_state"]=="excluded":
            result=("excluded","EXCLUDED","Tender or institution excluded from automatic processing.")
        else:
            try:
                with conn.begin_nested():
                    if chamba_window:
                        recorded = record_submission_window(
                            conn, tender, reference=window["reference"], opens_at=window["opens_at"],
                            closes_at=window["closes_at"], observed_at=at, source_url=CHAMBA_LISTING,
                            digest=digest, location="Official tender detail — Critical Dates")
                        result = ("complete", None, "Official Chamba submission dates saved. The bid original and current legal status need separate evidence.") if recorded else (
                            "partial", "FIELD_CONFLICT", "The official Chamba submission dates could not be matched to this record.")
                    elif independent_status:
                        result = persist_independent_status(conn, job, tender, step["kind"], data, at)
                    elif listing:
                        if not cache:
                            conn.execute(text("""INSERT INTO verification_source_cache(cache_key,checked_at,payload,digest)
                                VALUES (:key,:at,CAST(:payload AS jsonb),:digest) ON CONFLICT(cache_key)
                                DO UPDATE SET payload=excluded.payload,digest=excluded.digest,checked_at=excluded.checked_at
                                WHERE verification_source_cache.checked_at<=excluded.checked_at"""),
                                {"key":task["cache_key"],"at":at,"payload":json.dumps(data),"digest":digest})
                        result=process_listing(conn,task,tender,data,digest,at)
                    else:
                        result=persist_document(conn,job,tender,step,blob,kind,digest,findings,schedule_related=add_step,observed_at=at)
            except HTTPException as exc:
                result=("blocked",f"LOCAL_HTTP_{exc.status_code}",str(exc.detail))
            except (SQLAlchemyError,OSError):
                log.exception("Could not persist verification for job %s",job["id"])
                persistence["success"] = False
                result=("failed","PERSISTENCE_ERROR","Could not save this stage's official evidence.")
            except Exception:
                log.exception("Could not interpret verification evidence for job %s",job["id"])
                persistence["success"] = False
                result=("failed","VERIFICATION_ERROR","The verification stage failed unexpectedly.")
        state,code,reason=result
        if job["action"] == "reprocess_saved":
            reason = f"Saved document replay {PARSER_VERSION}. {reason}"
        elif cache and not listing and state == "complete" and step["kind"] == "document":
            reason = "Reused previously verified original."
        conn.execute(text("""UPDATE verification_steps SET state=:state,code=:code,detail=:reason,
            digest=:digest,evidence_checked_at=:at,finished_at=clock_timestamp() WHERE id=:id"""),
            {"state":state,"code":code,"reason":reason,"digest":digest,"at":at,"id":step["id"]})
        if state=="excluded":
            if code == "INSTITUTION_EXCLUDED":
                clear_unconfirmed_open(conn, tender)
            finish_job(conn,job,"blocked",reason,code)
        elif conn.scalar(text("SELECT 1 FROM verification_steps WHERE job_id=:id AND state='queued' LIMIT 1"),{"id":job["id"]}):
            next_host = conn.scalar(text("""
                SELECT split_part(url, '/', 3) FROM verification_steps
                WHERE job_id=:id AND state='queued' ORDER BY """ + STAGE_PRIORITY + ", id LIMIT 1"), {"id": job["id"]})
            requeue_delay = (
                host_delay
                if failure is not None and failure.error_code in TRANSIENT_BACKOFF_CODES and next_host == task["host"]
                else 0
            )
            finish_job(conn,job,"queued",reason,code,delay=requeue_delay)
        else:
            finish_checks(conn,job,lock_tender(conn,job["tender_id"]))
    return True
