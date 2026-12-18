"""Bid pipeline tracking, NIT auto-suggestions, CSV export, and RFC 5545 .ics calendar export."""

from __future__ import annotations

import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
import json
import math
import re
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError

from critical_app.database import database_engine
from critical_app.readiness import schema_ready

router = APIRouter()

IST = ZoneInfo("Asia/Kolkata")

PIPELINE_STAGES: tuple[str, ...] = (
    "none",
    "shortlisted",
    "preparing_docs",
    "submitted",
    "won",
    "lost",
    "no_bid",
)
SUMMARY_STAGES: tuple[str, ...] = (
    "shortlisted",
    "preparing_docs",
    "submitted",
    "won",
    "lost",
    "no_bid",
)
ACTIVE_PIPELINE_STAGES: tuple[str, ...] = (
    "shortlisted",
    "preparing_docs",
    "submitted",
)
PIPELINE_STAGE_LABELS: dict[str, str] = {
    "none": "Not set",
    "shortlisted": "Shortlisted",
    "preparing_docs": "Preparing Docs",
    "submitted": "Quoted",
    "won": "Won",
    "lost": "Lost",
    "no_bid": "No Bid",
}
VALID_PIPELINE_STAGE_FILTERS: frozenset[str] = frozenset((*PIPELINE_STAGES, "active_pipeline"))

CHECKLIST_KEYS: tuple[str, ...] = (
    "tech_specs_checked",
    "oem_maf_ready",
    "emd_arranged",
    "boq_priced",
    "docs_uploaded",
)

MAX_MONETARY_INR = 999_999_999_999.99  # numeric(14, 2) max
MAX_SUGGESTED_EMD_INR = 1e11

_MONTH_MAP: dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

# Safe, bounded-repetition regexes for NIT EMD and Pre-Bid extraction
_EMD_CURRENCY_RE = re.compile(
    r"(?:\bEMD(?:\s*(?:Amount|Value|Fee|Deposit))?|\bEarnest\s+Money(?:\s+Deposit)?)"
    r"(?:\s*\([^)]{0,32}\))?"
    r"\s*[:=\-]?\s*"
    r"(?:(?:Rs\.?|INR|₹)\s*)"
    r"([\d,]+(?:\.\d{1,2})?)"
    r"(?:\s*/-)?"
    r"(?:\s*(lakhs?|lacs?|crores?|cr\.?))?(?!\s*%)",
    re.IGNORECASE,
)

_EMD_UNIT_RE = re.compile(
    r"(?:\bEMD(?:\s*(?:Amount|Value|Fee|Deposit))?|\bEarnest\s+Money(?:\s+Deposit)?)"
    r"(?:\s*\([^)]{0,32}\))?"
    r"\s*[:=\-]?\s*"
    r"(?:(?:Rs\.?|INR|₹)\s*)?"
    r"([\d,]+(?:\.\d{1,2})?)"
    r"\s*(lakhs?|lacs?|crores?)(?!\s*%)",
    re.IGNORECASE,
)

_EMD_PAREN_CURRENCY_RE = re.compile(
    r"(?:\bEMD(?:\s*(?:Amount|Value|Fee|Deposit))?|\bEarnest\s+Money(?:\s+Deposit)?)"
    r"\s*\(\s*(?:in\s+)?(?:Rs\.?|INR|₹)\s*\)"
    r"\s*[:=\-]?\s*"
    r"([\d,]+(?:\.\d{1,2})?)"
    r"(?:\s*/-)?"
    r"(?:\s*(lakhs?|lacs?|crores?|cr\.?))?(?!\s*%)",
    re.IGNORECASE,
)

_PRE_BID_ANCHOR_RE = re.compile(
    r"\bpre[\s-]*bid(?:\s+(?:meeting|conference|briefing))?\b"
    r"(?:\s+(?:date|schedule)\b(?:\s*(?:&|and)\s*time\b)?)?"
    r"(?:\s+(?:is|on|at|held\s+on|scheduled\s+(?:on|for))\b)?"
    r"\s*[:=\-]?\s*",
    re.IGNORECASE,
)

_TIME_SUFFIX = r"(?:(?:\s*(?:at|@|,|T)\s*|\s+)(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s*(AM|PM|A\.M\.|P\.M\.|hrs?\.?|hours?|IST))?)?"

_DATE_ISO_RE = re.compile(
    r"^(\d{4})-(\d{1,2})-(\d{1,2})" + _TIME_SUFFIX,
    re.IGNORECASE,
)
_DATE_DMY_NUM_RE = re.compile(
    r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})" + _TIME_SUFFIX,
    re.IGNORECASE,
)
_DATE_DMY_TEXT_RE = re.compile(
    r"^(\d{1,2})(?:st|nd|rd|th)?[\s,/-]+([A-Za-z]{3,9})[\s,/-]+(\d{4})" + _TIME_SUFFIX,
    re.IGNORECASE,
)


def normalize_checklist(raw: dict[str, Any] | None) -> dict[str, bool]:
    source = raw if isinstance(raw, dict) else {}
    return {key: bool(source.get(key, False)) for key in CHECKLIST_KEYS}


def _to_float(value: Decimal | float | int | None) -> float | None:
    if value is None:
        return None
    return float(value)


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def _ensure_tz(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=IST)
    return value


def _effective_closing_dt(
    submission_closes_at: datetime | None,
    deadline: datetime | None,
    deadline_date: date | None,
) -> datetime | None:
    if submission_closes_at is not None:
        return _ensure_tz(submission_closes_at)
    if deadline is not None:
        return _ensure_tz(deadline)
    if deadline_date is not None:
        return datetime(deadline_date.year, deadline_date.month, deadline_date.day, 17, 0, tzinfo=IST)
    return None


class TenderPipelineRecord(BaseModel):
    tender_id: UUID
    pipeline_stage: str = "none"
    emd_amount_inr: float | None = None
    emd_exempt: bool = False
    estimated_value_inr: float | None = None
    quoted_value_inr: float | None = None
    pre_bid_meeting_at: datetime | None = None
    pre_bid_location: str | None = None
    assigned_owner: str | None = None
    internal_notes: str | None = None
    costing_notes: str | None = None
    checklist_json: dict[str, bool] = Field(default_factory=lambda: normalize_checklist(None))
    created_at: datetime | None = None
    updated_at: datetime | None = None
    suggested_emd_inr: float | None = None
    suggested_pre_bid_at: datetime | None = None


class TenderPipelinePatch(BaseModel):
    pipeline_stage: str | None = None
    emd_amount_inr: float | None = None
    emd_exempt: bool | None = None
    estimated_value_inr: float | None = None
    quoted_value_inr: float | None = None
    pre_bid_meeting_at: datetime | None = None
    pre_bid_location: str | None = None
    assigned_owner: str | None = None
    internal_notes: str | None = None
    costing_notes: str | None = None
    checklist_json: dict[str, bool] | None = None

    @field_validator("emd_amount_inr", "estimated_value_inr", "quoted_value_inr")
    @classmethod
    def validate_monetary(cls, value: float | None) -> float | None:
        if value is None:
            return None
        if not math.isfinite(value):
            raise ValueError("Monetary values must be finite numbers.")
        if value < 0:
            raise ValueError("Monetary values cannot be negative.")
        if value > MAX_MONETARY_INR:
            raise ValueError("Monetary value exceeds maximum supported INR amount.")
        return round(float(value), 2)

    @field_validator("pre_bid_location", "assigned_owner", "internal_notes", "costing_notes")
    @classmethod
    def validate_strings(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @field_validator("pre_bid_meeting_at")
    @classmethod
    def validate_pre_bid_at(cls, value: datetime | None) -> datetime | None:
        return _ensure_tz(value)

    @model_validator(mode="after")
    def validate_non_nullable_fields(self) -> TenderPipelinePatch:
        if "pipeline_stage" in self.model_fields_set:
            if self.pipeline_stage is None or self.pipeline_stage not in PIPELINE_STAGES:
                raise ValueError(
                    f"Invalid pipeline_stage '{self.pipeline_stage}'. Allowed values: {', '.join(PIPELINE_STAGES)}."
                )
        if "emd_exempt" in self.model_fields_set and self.emd_exempt is None:
            raise ValueError("emd_exempt cannot be null.")
        return self


class UpcomingPipelineEvent(BaseModel):
    tender_id: UUID
    bid_number: str
    title: str
    institution: str | None = None
    pipeline_stage: str
    event_type: Literal["submission_deadline", "pre_bid_meeting"]
    event_at: datetime
    location: str | None = None
    emd_amount_inr: float | None = None
    emd_exempt: bool = False


class PipelineSummary(BaseModel):
    stage_counts: dict[str, int]
    active_count: int
    total_active_emd_inr: float
    total_active_estimated_value_inr: float
    total_active_quoted_value_inr: float
    upcoming_events_7d: int
    upcoming_deadlines: list[UpcomingPipelineEvent]


# ------------------------------------------------------------------------------
# Safe read-only NIT auto-suggestions
# ------------------------------------------------------------------------------


def _collect_text_fragments(obj: Any, out: list[str], budget: list[int], depth: int = 0) -> None:
    if budget[0] <= 0 or depth > 8 or obj is None:
        return
    if isinstance(obj, str):
        chunk = obj.strip()
        if chunk:
            take = chunk[: budget[0]]
            out.append(take)
            budget[0] -= len(take)
    elif isinstance(obj, dict):
        for key, value in obj.items():
            if budget[0] <= 0:
                break
            if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                pair = f"{key}: {value}".strip()
                take = pair[: budget[0]]
                out.append(take)
                budget[0] -= len(take)
            else:
                _collect_text_fragments(value, out, budget, depth + 1)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            if budget[0] <= 0:
                break
            _collect_text_fragments(item, out, budget, depth + 1)


def _parse_emd_value(raw_number: str, unit: str | None) -> float | None:
    cleaned = raw_number.replace(",", "").strip()
    if not cleaned:
        return None
    try:
        amount = float(cleaned)
    except ValueError:
        return None
    if not math.isfinite(amount) or amount <= 0:
        return None
    if unit:
        u = unit.lower().rstrip(".")
        if u in ("lakh", "lakhs", "lac", "lacs"):
            amount *= 100_000.0
        elif u in ("crore", "crores", "cr"):
            amount *= 10_000_000.0
    if amount <= 0 or amount > MAX_SUGGESTED_EMD_INR:
        return None
    return round(amount, 2)


def parse_suggested_emd_inr(texts: list[str]) -> float | None:
    for fragment in texts:
        for pattern in (_EMD_CURRENCY_RE, _EMD_PAREN_CURRENCY_RE, _EMD_UNIT_RE):
            for match in pattern.finditer(fragment):
                parsed = _parse_emd_value(match.group(1), match.group(2))
                if parsed is not None:
                    return parsed
    return None


def _build_ist_datetime(
    year: int,
    month: int,
    day: int,
    hour_str: str | None,
    minute_str: str | None,
    second_str: str | None,
    meridiem: str | None,
) -> datetime | None:
    if not (2020 <= year <= 2035):
        return None
    try:
        date(year, month, day)
    except ValueError:
        return None
    if hour_str is not None and minute_str is not None:
        hour = int(hour_str)
        minute = int(minute_str)
        second = int(second_str) if second_str else 0
        mer = (meridiem or "").replace(".", "").strip().upper()
        if mer in ("AM", "PM"):
            if not (1 <= hour <= 12):
                return None
            if mer == "AM":
                hour = 0 if hour == 12 else hour
            else:
                hour = 12 if hour == 12 else hour + 12
        if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
            return None
        return datetime(year, month, day, hour, minute, second, tzinfo=IST)
    # Date-only pre-bid meeting: default to 11:00 IST so the calendar day is preserved cleanly.
    return datetime(year, month, day, 11, 0, 0, tzinfo=IST)


def _parse_date_at_prefix(snippet: str) -> datetime | None:
    m = _DATE_ISO_RE.match(snippet)
    if m:
        return _build_ist_datetime(
            int(m.group(1)), int(m.group(2)), int(m.group(3)),
            m.group(4), m.group(5), m.group(6), m.group(7),
        )
    m = _DATE_DMY_NUM_RE.match(snippet)
    if m:
        return _build_ist_datetime(
            int(m.group(3)), int(m.group(2)), int(m.group(1)),
            m.group(4), m.group(5), m.group(6), m.group(7),
        )
    m = _DATE_DMY_TEXT_RE.match(snippet)
    if m:
        month = _MONTH_MAP.get(m.group(2).lower())
        if month is not None:
            return _build_ist_datetime(
                int(m.group(3)), month, int(m.group(1)),
                m.group(4), m.group(5), m.group(6), m.group(7),
            )
    return None


def parse_suggested_pre_bid_at(texts: list[str]) -> datetime | None:
    for fragment in texts:
        for anchor in _PRE_BID_ANCHOR_RE.finditer(fragment):
            tail = fragment[anchor.end() : anchor.end() + 64].lstrip()
            if not tail:
                continue
            parsed = _parse_date_at_prefix(tail)
            if parsed is not None:
                return parsed
    return None


def extract_nit_suggestions(conn: Connection, tender_id: UUID) -> dict[str, float | datetime | None]:
    """Read-only extraction of suggested EMD and pre-bid timestamp from already-stored tender text."""
    fragments: list[str] = []
    budget = [200_000]

    # 1. Verification evidence (highest signal, already structured/extracted)
    ev_rows = conn.execute(
        text(
            """
            SELECT field, value, excerpt
            FROM verification_evidence
            WHERE tender_id = :tender_id
            ORDER BY observed_at DESC, id DESC
            LIMIT 100
            """
        ),
        {"tender_id": tender_id},
    ).mappings().all()
    for row in ev_rows:
        field_name = (row["field"] or "").strip()
        val = (row["value"] or "").strip()
        excerpt = (row["excerpt"] or "").strip()
        if field_name and val:
            _collect_text_fragments(f"{field_name}: {val}", fragments, budget)
        if excerpt:
            _collect_text_fragments(excerpt, fragments, budget)

    # 2. Document findings (joined via tender_documents)
    doc_rows = conn.execute(
        text(
            """
            SELECT f.findings
            FROM tender_documents d
            JOIN document_files f ON f.digest = d.digest
            WHERE d.tender_id = :tender_id
            ORDER BY d.imported_at DESC
            LIMIT 20
            """
        ),
        {"tender_id": tender_id},
    ).scalars().all()
    for findings in doc_rows:
        _collect_text_fragments(findings, fragments, budget)

    # 3. Source observation payloads
    obs_rows = conn.execute(
        text(
            """
            SELECT payload
            FROM source_observations
            WHERE tender_id = :tender_id
            ORDER BY observed_at DESC, id DESC
            LIMIT 20
            """
        ),
        {"tender_id": tender_id},
    ).scalars().all()
    for payload in obs_rows:
        _collect_text_fragments(payload, fragments, budget)

    # 4. Tender title
    title = conn.scalar(text("SELECT title FROM tenders WHERE id = :tender_id"), {"tender_id": tender_id})
    if title:
        _collect_text_fragments(title, fragments, budget)

    return {
        "suggested_emd_inr": parse_suggested_emd_inr(fragments),
        "suggested_pre_bid_at": parse_suggested_pre_bid_at(fragments),
    }


# ------------------------------------------------------------------------------
# Pipeline read / upsert / summary helpers
# ------------------------------------------------------------------------------


def _build_pipeline_record(
    conn: Connection,
    tender_id: UUID,
    row: dict[str, Any] | None,
) -> TenderPipelineRecord:
    if row is None:
        emd_amount_inr = None
        emd_exempt = False
        pre_bid_meeting_at = None
        record_kwargs: dict[str, Any] = {
            "tender_id": tender_id,
            "pipeline_stage": "none",
            "emd_amount_inr": None,
            "emd_exempt": False,
            "estimated_value_inr": None,
            "quoted_value_inr": None,
            "pre_bid_meeting_at": None,
            "pre_bid_location": None,
            "assigned_owner": None,
            "internal_notes": None,
            "costing_notes": None,
            "checklist_json": normalize_checklist(None),
            "created_at": None,
            "updated_at": None,
        }
    else:
        emd_amount_inr = _to_float(row["emd_amount_inr"])
        emd_exempt = bool(row["emd_exempt"])
        pre_bid_meeting_at = row["pre_bid_meeting_at"]
        record_kwargs = {
            "tender_id": tender_id,
            "pipeline_stage": row["pipeline_stage"],
            "emd_amount_inr": emd_amount_inr,
            "emd_exempt": emd_exempt,
            "estimated_value_inr": _to_float(row["estimated_value_inr"]),
            "quoted_value_inr": _to_float(row["quoted_value_inr"]),
            "pre_bid_meeting_at": pre_bid_meeting_at,
            "pre_bid_location": row["pre_bid_location"],
            "assigned_owner": row["assigned_owner"],
            "internal_notes": row["internal_notes"],
            "costing_notes": row["costing_notes"],
            "checklist_json": normalize_checklist(row["checklist_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    need_emd = emd_amount_inr is None and not emd_exempt
    need_pre_bid = pre_bid_meeting_at is None
    suggested_emd: float | None = None
    suggested_pre_bid: datetime | None = None
    if need_emd or need_pre_bid:
        suggestions = extract_nit_suggestions(conn, tender_id)
        if need_emd:
            suggested_emd = suggestions["suggested_emd_inr"]  # type: ignore[assignment]
        if need_pre_bid:
            suggested_pre_bid = suggestions["suggested_pre_bid_at"]  # type: ignore[assignment]

    return TenderPipelineRecord(
        **record_kwargs,
        suggested_emd_inr=suggested_emd,
        suggested_pre_bid_at=suggested_pre_bid,
    )


def read_tender_pipeline(conn: Connection, tender_id: UUID) -> TenderPipelineRecord:
    exists = conn.scalar(text("SELECT 1 FROM tenders WHERE id = :tender_id"), {"tender_id": tender_id})
    if not exists:
        raise HTTPException(404, "Tender not found.")
    row = conn.execute(
        text(
            """
            SELECT
                tender_id, pipeline_stage, emd_amount_inr, emd_exempt,
                estimated_value_inr, quoted_value_inr, pre_bid_meeting_at,
                pre_bid_location, assigned_owner, internal_notes, costing_notes,
                checklist_json, created_at, updated_at
            FROM tender_bid_tracking
            WHERE tender_id = :tender_id
            """
        ),
        {"tender_id": tender_id},
    ).mappings().one_or_none()
    return _build_pipeline_record(conn, tender_id, dict(row) if row is not None else None)


def patch_tender_pipeline(conn: Connection, tender_id: UUID, patch: TenderPipelinePatch) -> TenderPipelineRecord:
    exists = conn.scalar(text("SELECT 1 FROM tenders WHERE id = :tender_id"), {"tender_id": tender_id})
    if not exists:
        raise HTTPException(404, "Tender not found.")

    existing = conn.execute(
        text(
            """
            SELECT
                pipeline_stage, emd_amount_inr, emd_exempt,
                estimated_value_inr, quoted_value_inr, pre_bid_meeting_at,
                pre_bid_location, assigned_owner, internal_notes, costing_notes,
                checklist_json
            FROM tender_bid_tracking
            WHERE tender_id = :tender_id
            FOR UPDATE
            """
        ),
        {"tender_id": tender_id},
    ).mappings().one_or_none()

    fields = patch.model_fields_set
    current = dict(existing) if existing is not None else {}

    def pick(name: str, default: Any = None) -> Any:
        if name in fields:
            return getattr(patch, name)
        return current.get(name, default)

    checklist = normalize_checklist(current.get("checklist_json"))
    if "checklist_json" in fields:
        if patch.checklist_json is None:
            checklist = normalize_checklist(None)
        else:
            for key in CHECKLIST_KEYS:
                if key in patch.checklist_json:
                    checklist[key] = bool(patch.checklist_json[key])

    params = {
        "tender_id": tender_id,
        "pipeline_stage": pick("pipeline_stage", "none"),
        "emd_amount_inr": pick("emd_amount_inr", None),
        "emd_exempt": bool(pick("emd_exempt", False)),
        "estimated_value_inr": pick("estimated_value_inr", None),
        "quoted_value_inr": pick("quoted_value_inr", None),
        "pre_bid_meeting_at": pick("pre_bid_meeting_at", None),
        "pre_bid_location": pick("pre_bid_location", None),
        "assigned_owner": pick("assigned_owner", None),
        "internal_notes": pick("internal_notes", None),
        "costing_notes": pick("costing_notes", None),
        "checklist_json": json.dumps(checklist),
    }

    saved = conn.execute(
        text(
            """
            INSERT INTO tender_bid_tracking (
                tender_id, pipeline_stage, emd_amount_inr, emd_exempt,
                estimated_value_inr, quoted_value_inr, pre_bid_meeting_at,
                pre_bid_location, assigned_owner, internal_notes, costing_notes,
                checklist_json, created_at, updated_at
            )
            VALUES (
                :tender_id, :pipeline_stage, :emd_amount_inr, :emd_exempt,
                :estimated_value_inr, :quoted_value_inr, :pre_bid_meeting_at,
                :pre_bid_location, :assigned_owner, :internal_notes, :costing_notes,
                CAST(:checklist_json AS jsonb), now(), now()
            )
            ON CONFLICT (tender_id) DO UPDATE SET
                pipeline_stage = EXCLUDED.pipeline_stage,
                emd_amount_inr = EXCLUDED.emd_amount_inr,
                emd_exempt = EXCLUDED.emd_exempt,
                estimated_value_inr = EXCLUDED.estimated_value_inr,
                quoted_value_inr = EXCLUDED.quoted_value_inr,
                pre_bid_meeting_at = EXCLUDED.pre_bid_meeting_at,
                pre_bid_location = EXCLUDED.pre_bid_location,
                assigned_owner = EXCLUDED.assigned_owner,
                internal_notes = EXCLUDED.internal_notes,
                costing_notes = EXCLUDED.costing_notes,
                checklist_json = EXCLUDED.checklist_json,
                updated_at = now()
            RETURNING
                tender_id, pipeline_stage, emd_amount_inr, emd_exempt,
                estimated_value_inr, quoted_value_inr, pre_bid_meeting_at,
                pre_bid_location, assigned_owner, internal_notes, costing_notes,
                checklist_json, created_at, updated_at
            """
        ),
        params,
    ).mappings().one()

    return _build_pipeline_record(conn, tender_id, dict(saved))


def read_pipeline_summary(conn: Connection) -> PipelineSummary:
    now = conn.scalar(text("SELECT now()"))
    horizon = now + timedelta(days=7)

    stage_rows = conn.execute(
        text(
            """
            SELECT pipeline_stage, count(*) AS cnt
            FROM tender_bid_tracking
            WHERE pipeline_stage <> 'none'
            GROUP BY pipeline_stage
            """
        )
    ).mappings().all()
    stage_counts = {stage: 0 for stage in SUMMARY_STAGES}
    for row in stage_rows:
        stage = row["pipeline_stage"]
        if stage in stage_counts:
            stage_counts[stage] = int(row["cnt"])

    totals = conn.execute(
        text(
            """
            SELECT
                coalesce(sum(emd_amount_inr) FILTER (
                    WHERE pipeline_stage IN ('shortlisted', 'preparing_docs') AND NOT emd_exempt
                ), 0) AS total_active_emd_inr,
                coalesce(sum(estimated_value_inr) FILTER (
                    WHERE pipeline_stage IN ('shortlisted', 'preparing_docs', 'submitted')
                ), 0) AS total_active_estimated_value_inr,
                coalesce(sum(quoted_value_inr) FILTER (
                    WHERE pipeline_stage IN ('shortlisted', 'preparing_docs', 'submitted')
                ), 0) AS total_active_quoted_value_inr
            FROM tender_bid_tracking
            """
        )
    ).mappings().one()

    active_rows = conn.execute(
        text(
            """
            SELECT
                t.id AS tender_id,
                coalesce(t.verified_reference, t.official_id) AS bid_number,
                t.title,
                coalesce(t.consignee, t.buyer) AS institution,
                bt.pipeline_stage,
                w.closes_at AS submission_closes_at,
                t.deadline,
                t.deadline_date,
                bt.pre_bid_meeting_at,
                bt.pre_bid_location,
                bt.emd_amount_inr,
                bt.emd_exempt
            FROM tender_bid_tracking bt
            JOIN tenders t ON t.id = bt.tender_id
            LEFT JOIN current_submission_windows w ON w.tender_id = t.id
            WHERE bt.pipeline_stage IN ('shortlisted', 'preparing_docs', 'submitted')
            """
        )
    ).mappings().all()

    events: list[UpcomingPipelineEvent] = []
    for row in active_rows:
        closing_dt = _effective_closing_dt(
            row["submission_closes_at"], row["deadline"], row["deadline_date"]
        )
        if closing_dt is not None and now <= closing_dt <= horizon:
            events.append(
                UpcomingPipelineEvent(
                    tender_id=row["tender_id"],
                    bid_number=row["bid_number"],
                    title=row["title"],
                    institution=row["institution"],
                    pipeline_stage=row["pipeline_stage"],
                    event_type="submission_deadline",
                    event_at=closing_dt,
                    location=None,
                    emd_amount_inr=_to_float(row["emd_amount_inr"]),
                    emd_exempt=bool(row["emd_exempt"]),
                )
            )
        pre_bid_dt = _ensure_tz(row["pre_bid_meeting_at"])
        if pre_bid_dt is not None and now <= pre_bid_dt <= horizon:
            events.append(
                UpcomingPipelineEvent(
                    tender_id=row["tender_id"],
                    bid_number=row["bid_number"],
                    title=row["title"],
                    institution=row["institution"],
                    pipeline_stage=row["pipeline_stage"],
                    event_type="pre_bid_meeting",
                    event_at=pre_bid_dt,
                    location=row["pre_bid_location"],
                    emd_amount_inr=_to_float(row["emd_amount_inr"]),
                    emd_exempt=bool(row["emd_exempt"]),
                )
            )

    events.sort(key=lambda e: (e.event_at, e.event_type, str(e.tender_id)))

    active_count = sum(stage_counts[stage] for stage in ACTIVE_PIPELINE_STAGES)
    return PipelineSummary(
        stage_counts=stage_counts,
        active_count=active_count,
        total_active_emd_inr=float(totals["total_active_emd_inr"] or 0.0),
        total_active_estimated_value_inr=float(totals["total_active_estimated_value_inr"] or 0.0),
        total_active_quoted_value_inr=float(totals["total_active_quoted_value_inr"] or 0.0),
        upcoming_events_7d=len(events),
        upcoming_deadlines=events[:25],
    )


# ------------------------------------------------------------------------------
# CSV export
# ------------------------------------------------------------------------------


def _safe_csv_text(value: str | None) -> str:
    if not value:
        return ""
    if value[:1] in ("\t", "\r") or value.lstrip()[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def _format_decimal_csv(value: Decimal | float | None) -> str:
    if value is None:
        return ""
    return f"{float(value):.2f}"


def build_pipeline_csv(conn: Connection) -> str:
    rows = conn.execute(
        text(
            """
            SELECT
                coalesce(t.verified_reference, t.official_id) AS bid_number,
                t.title,
                coalesce(t.consignee, t.buyer) AS institution,
                s.name AS source,
                bt.pipeline_stage,
                w.closes_at AS submission_closes_at,
                t.deadline,
                t.deadline_date,
                bt.pre_bid_meeting_at,
                bt.pre_bid_location,
                bt.emd_amount_inr,
                bt.emd_exempt,
                bt.estimated_value_inr,
                bt.quoted_value_inr,
                bt.assigned_owner,
                bt.checklist_json,
                bt.internal_notes,
                bt.costing_notes,
                t.url
            FROM tender_bid_tracking bt
            JOIN tenders t ON t.id = bt.tender_id
            JOIN sources s ON s.key = t.source_key
            LEFT JOIN current_submission_windows w ON w.tender_id = t.id
            WHERE bt.pipeline_stage <> 'none'
            ORDER BY
                CASE bt.pipeline_stage
                    WHEN 'shortlisted' THEN 1
                    WHEN 'preparing_docs' THEN 2
                    WHEN 'submitted' THEN 3
                    WHEN 'won' THEN 4
                    WHEN 'lost' THEN 5
                    WHEN 'no_bid' THEN 6
                    ELSE 7
                END ASC,
                coalesce(
                    w.closes_at,
                    t.deadline,
                    CASE WHEN t.deadline_date IS NOT NULL
                         THEN (t.deadline_date + time '17:00') AT TIME ZONE 'Asia/Kolkata'
                         ELSE NULL
                    END
                ) ASC NULLS LAST,
                t.title ASC,
                t.id ASC
            """
        )
    ).mappings().all()

    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Bid Number",
        "Title",
        "Institution",
        "Source",
        "Pipeline Stage",
        "Closing Date",
        "Pre-Bid Date",
        "Pre-Bid Location",
        "EMD (INR)",
        "EMD Exempt",
        "Estimated Value (INR)",
        "Quoted Value (INR)",
        "Assigned Owner",
        "Checklist Progress",
        "Internal Notes",
        "Costing Notes",
        "Official URL",
    ])
    for row in rows:
        closing_dt = _effective_closing_dt(
            row["submission_closes_at"], row["deadline"], row["deadline_date"]
        )
        checklist = normalize_checklist(row["checklist_json"])
        done = sum(1 for value in checklist.values() if value)
        writer.writerow([
            _safe_csv_text(row["bid_number"]),
            _safe_csv_text(row["title"]),
            _safe_csv_text(row["institution"]),
            _safe_csv_text(row["source"]),
            row["pipeline_stage"],
            closing_dt.astimezone(IST).isoformat() if closing_dt is not None else "",
            row["pre_bid_meeting_at"].astimezone(IST).isoformat() if row["pre_bid_meeting_at"] is not None else "",
            _safe_csv_text(row["pre_bid_location"]),
            _format_decimal_csv(row["emd_amount_inr"]),
            "Yes" if row["emd_exempt"] else "No",
            _format_decimal_csv(row["estimated_value_inr"]),
            _format_decimal_csv(row["quoted_value_inr"]),
            _safe_csv_text(row["assigned_owner"]),
            f"{done}/{len(CHECKLIST_KEYS)}",
            _safe_csv_text(row["internal_notes"]),
            _safe_csv_text(row["costing_notes"]),
            row["url"] or "",
        ])
    return buf.getvalue()


# ------------------------------------------------------------------------------
# RFC 5545 .ics calendar export
# ------------------------------------------------------------------------------


_CONTROL_TEXT_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_CONTROL_ANY_RE = re.compile(r"[\x00-\x1f\x7f]+")


def _sanitize_ics_url(url: str | None) -> str | None:
    if not url:
        return None
    cleaned = _CONTROL_ANY_RE.sub("", url).strip()
    return cleaned or None


def ics_escape(value: str) -> str:
    text_val = _CONTROL_TEXT_RE.sub("", value)
    text_val = text_val.replace("\r\n", "\n").replace("\r", "\n")
    text_val = text_val.replace("\\", "\\\\")
    text_val = text_val.replace(";", "\\;")
    text_val = text_val.replace(",", "\\,")
    text_val = text_val.replace("\n", "\\n")
    return text_val


def ics_fold_line(line: str, max_octets: int = 75) -> str:
    """Fold an RFC 5545 content line to <= 75 UTF-8 octets using CRLF + single space without splitting UTF-8 chars."""
    raw_bytes = line.encode("utf-8")
    if len(raw_bytes) <= max_octets:
        return line
    chunks: list[str] = []
    current: list[str] = []
    current_octets = 0
    limit = max_octets
    for ch in line:
        ch_len = len(ch.encode("utf-8"))
        if current and current_octets + ch_len > limit:
            chunks.append("".join(current))
            current = [ch]
            current_octets = ch_len
            limit = max_octets - 1  # Continuation line includes leading single space (1 octet)
        else:
            current.append(ch)
            current_octets += ch_len
    if current:
        chunks.append("".join(current))
    return "\r\n ".join(chunks)


def ics_format_utc(dt: datetime) -> str:
    return _ensure_tz(dt).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _safe_ics_filename(bid_number: str | None, tender_id: UUID) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (bid_number or "").strip()).strip("._-")
    if not cleaned:
        cleaned = f"tender-{str(tender_id)[:8]}"
    return cleaned[:100]


def _format_emd_label(emd_amount_inr: float | None, emd_exempt: bool) -> str:
    if emd_exempt:
        return "Exempt"
    if emd_amount_inr is not None:
        return f"INR {emd_amount_inr:,.2f}"
    return "Not set"


def _build_vevent_lines(
    *,
    uid: str,
    dtstamp: datetime,
    dtstart: datetime,
    dtend: datetime,
    summary: str,
    description: str,
    url: str | None,
    alarms: list[tuple[str, str]],
    location: str | None = None,
) -> list[str]:
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{ics_format_utc(dtstamp)}",
        f"DTSTART:{ics_format_utc(dtstart)}",
        f"DTEND:{ics_format_utc(dtend)}",
        f"SUMMARY:{ics_escape(summary)}",
        f"DESCRIPTION:{ics_escape(description)}",
    ]
    if location:
        lines.append(f"LOCATION:{ics_escape(location)}")
    clean_url = _sanitize_ics_url(url)
    if clean_url:
        lines.append(f"URL:{clean_url}")
    for trigger, alarm_desc in alarms:
        lines.extend([
            "BEGIN:VALARM",
            f"TRIGGER:{trigger}",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{ics_escape(alarm_desc)}",
            "END:VALARM",
        ])
    lines.append("END:VEVENT")
    return lines


def _format_stage_description(stage: str) -> str:
    label = PIPELINE_STAGE_LABELS.get(stage, stage)
    if stage == "none" or label.lower() == stage.lower():
        return label
    return f"{label} ({stage})"


def _build_deadline_event(row: dict[str, Any], dtstart: datetime, now_utc: datetime, *, pending: bool = False) -> list[str]:
    bid_number = row["bid_number"]
    title = row["title"]
    institution = row["institution"] or "Unspecified"
    stage = row["pipeline_stage"] or "none"
    stage_display = _format_stage_description(stage)
    emd_label = _format_emd_label(_to_float(row["emd_amount_inr"]), bool(row["emd_exempt"]))
    url = _sanitize_ics_url(row["url"]) or ""
    summary_prefix = "[Bid Deadline Pending]" if pending else "[Bid Deadline]"
    desc_lines = [
        f"Bid Number: {bid_number}",
        f"Institution: {institution}",
        f"Pipeline Stage: {stage_display}",
        f"EMD: {emd_label}",
    ]
    if pending:
        desc_lines.append("Note: Deadline pending verification on official portal.")
    if url:
        desc_lines.append(f"Official Portal: {url}")
    return _build_vevent_lines(
        uid=f"deadline-{row['tender_id']}@criticalcare.local",
        dtstamp=now_utc,
        dtstart=dtstart,
        dtend=dtstart + timedelta(minutes=30),
        summary=f"{summary_prefix} {bid_number} - {title}",
        description="\n".join(desc_lines),
        url=url or None,
        alarms=[
            ("-PT48H", f"Bid deadline in 48 hours: {bid_number} - {title}"),
            ("-PT4H", f"Bid deadline in 4 hours: {bid_number} - {title}"),
        ],
    )


def _build_pre_bid_event(row: dict[str, Any], dtstart: datetime, now_utc: datetime) -> list[str]:
    bid_number = row["bid_number"]
    title = row["title"]
    institution = row["institution"] or "Unspecified"
    stage = row["pipeline_stage"] or "none"
    stage_display = _format_stage_description(stage)
    location = row["pre_bid_location"]
    url = _sanitize_ics_url(row["url"]) or ""
    desc_lines = [
        f"Bid Number: {bid_number}",
        f"Institution: {institution}",
        f"Pipeline Stage: {stage_display}",
    ]
    if location:
        desc_lines.append(f"Location: {location}")
    if url:
        desc_lines.append(f"Official Portal: {url}")
    return _build_vevent_lines(
        uid=f"prebid-{row['tender_id']}@criticalcare.local",
        dtstamp=now_utc,
        dtstart=dtstart,
        dtend=dtstart + timedelta(hours=1),
        summary=f"[Pre-Bid Meeting] {bid_number} - {title}",
        description="\n".join(desc_lines),
        location=location,
        url=url or None,
        alarms=[
            ("-PT24H", f"Pre-bid meeting in 24 hours: {bid_number} - {title}"),
            ("-PT1H", f"Pre-bid meeting in 1 hour: {bid_number} - {title}"),
        ],
    )


def build_vcalendar(events: list[list[str]]) -> str:
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//CriticalCare Tender Intelligence//Bid Pipeline//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for event_lines in events:
        lines.extend(event_lines)
    lines.append("END:VCALENDAR")
    folded = [ics_fold_line(line) for line in lines]
    return "\r\n".join(folded) + "\r\n"


def build_tender_ics(conn: Connection, tender_id: UUID) -> tuple[str, str]:
    now_utc = conn.scalar(text("SELECT now()")).astimezone(timezone.utc)
    row = conn.execute(
        text(
            """
            SELECT
                t.id AS tender_id,
                coalesce(t.verified_reference, t.official_id) AS bid_number,
                t.title,
                coalesce(t.consignee, t.buyer) AS institution,
                t.url,
                w.closes_at AS submission_closes_at,
                t.deadline,
                t.deadline_date,
                coalesce(bt.pipeline_stage, 'none') AS pipeline_stage,
                bt.emd_amount_inr,
                coalesce(bt.emd_exempt, false) AS emd_exempt,
                bt.pre_bid_meeting_at,
                bt.pre_bid_location
            FROM tenders t
            LEFT JOIN current_submission_windows w ON w.tender_id = t.id
            LEFT JOIN tender_bid_tracking bt ON bt.tender_id = t.id
            WHERE t.id = :tender_id
            """
        ),
        {"tender_id": tender_id},
    ).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Tender not found.")

    data = dict(row)
    closing_dt = _effective_closing_dt(
        data["submission_closes_at"], data["deadline"], data["deadline_date"]
    )
    pre_bid_dt = _ensure_tz(data["pre_bid_meeting_at"])

    events: list[list[str]] = []
    if closing_dt is not None:
        events.append(_build_deadline_event(data, closing_dt, now_utc))
    if pre_bid_dt is not None:
        events.append(_build_pre_bid_event(data, pre_bid_dt, now_utc))
    if not events:
        # Fallback placeholder so calendar import always receives a valid event
        events.append(_build_deadline_event(data, now_utc + timedelta(days=1), now_utc, pending=True))

    filename = f"{_safe_ics_filename(data['bid_number'], tender_id)}.ics"
    return build_vcalendar(events), filename


def build_pipeline_ics(conn: Connection) -> str:
    now_utc = conn.scalar(text("SELECT now()")).astimezone(timezone.utc)
    rows = conn.execute(
        text(
            """
            SELECT
                t.id AS tender_id,
                coalesce(t.verified_reference, t.official_id) AS bid_number,
                t.title,
                coalesce(t.consignee, t.buyer) AS institution,
                t.url,
                w.closes_at AS submission_closes_at,
                t.deadline,
                t.deadline_date,
                bt.pipeline_stage,
                bt.emd_amount_inr,
                bt.emd_exempt,
                bt.pre_bid_meeting_at,
                bt.pre_bid_location
            FROM tender_bid_tracking bt
            JOIN tenders t ON t.id = bt.tender_id
            LEFT JOIN current_submission_windows w ON w.tender_id = t.id
            WHERE bt.pipeline_stage IN ('shortlisted', 'preparing_docs', 'submitted')
            """
        )
    ).mappings().all()

    timed_events: list[tuple[datetime, str, list[str]]] = []
    for row in rows:
        data = dict(row)
        closing_dt = _effective_closing_dt(
            data["submission_closes_at"], data["deadline"], data["deadline_date"]
        )
        if closing_dt is not None and closing_dt >= now_utc:
            timed_events.append((
                closing_dt.astimezone(timezone.utc),
                f"deadline-{data['tender_id']}",
                _build_deadline_event(data, closing_dt, now_utc),
            ))
        pre_bid_dt = _ensure_tz(data["pre_bid_meeting_at"])
        if pre_bid_dt is not None and pre_bid_dt >= now_utc:
            timed_events.append((
                pre_bid_dt.astimezone(timezone.utc),
                f"prebid-{data['tender_id']}",
                _build_pre_bid_event(data, pre_bid_dt, now_utc),
            ))

    timed_events.sort(key=lambda item: (item[0], item[1]))
    return build_vcalendar([event_lines for _, _, event_lines in timed_events])


# ------------------------------------------------------------------------------
# FastAPI endpoints
# ------------------------------------------------------------------------------


def _require_json_content_type(request: Request) -> None:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Pipeline updates require a JSON request.")


@router.get("/tenders/{tender_id}/pipeline", response_model=TenderPipelineRecord)
def get_tender_pipeline(tender_id: UUID) -> TenderPipelineRecord:
    try:
        with database_engine().connect() as conn:
            with conn.begin():
                conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                if not schema_ready(conn):
                    raise HTTPException(503, "Database migrations are incomplete. Run local setup.")
                return read_tender_pipeline(conn, tender_id)
    except HTTPException:
        raise
    except (ValueError, psycopg.Error, SQLAlchemyError):
        raise HTTPException(503, "Bid pipeline storage is unavailable. Check /health for diagnostics.") from None


@router.patch(
    "/tenders/{tender_id}/pipeline",
    response_model=TenderPipelineRecord,
    dependencies=[Depends(_require_json_content_type)],
)
def update_tender_pipeline(tender_id: UUID, body: TenderPipelinePatch) -> TenderPipelineRecord:
    try:
        with database_engine().begin() as conn:
            if not schema_ready(conn):
                raise HTTPException(503, "Database migrations are incomplete. Run local setup.")
            return patch_tender_pipeline(conn, tender_id, body)
    except HTTPException:
        raise
    except (ValueError, psycopg.Error, SQLAlchemyError):
        raise HTTPException(503, "Bid pipeline storage is unavailable. Check /health for diagnostics.") from None


@router.get("/pipeline/summary", response_model=PipelineSummary)
def get_pipeline_summary() -> PipelineSummary:
    try:
        with database_engine().connect() as conn:
            with conn.begin():
                conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                if not schema_ready(conn):
                    raise HTTPException(503, "Database migrations are incomplete. Run local setup.")
                return read_pipeline_summary(conn)
    except HTTPException:
        raise
    except (ValueError, psycopg.Error, SQLAlchemyError):
        raise HTTPException(503, "Bid pipeline summary is unavailable. Check /health for diagnostics.") from None


@router.get("/pipeline/export.csv", response_class=Response)
def export_pipeline_csv() -> Response:
    try:
        with database_engine().connect() as conn:
            with conn.begin():
                conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                if not schema_ready(conn):
                    raise HTTPException(503, "Database migrations are incomplete. Run local setup.")
                csv_body = build_pipeline_csv(conn)
    except HTTPException:
        raise
    except (ValueError, psycopg.Error, SQLAlchemyError):
        raise HTTPException(503, "Bid pipeline export is unavailable. Check /health for diagnostics.") from None
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="criticalcare-bid-pipeline.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/tenders/{tender_id}/calendar.ics", response_class=Response)
def export_tender_calendar(tender_id: UUID) -> Response:
    try:
        with database_engine().connect() as conn:
            with conn.begin():
                conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                if not schema_ready(conn):
                    raise HTTPException(503, "Database migrations are incomplete. Run local setup.")
                ics_body, filename = build_tender_ics(conn, tender_id)
    except HTTPException:
        raise
    except (ValueError, psycopg.Error, SQLAlchemyError):
        raise HTTPException(503, "Calendar export is unavailable. Check /health for diagnostics.") from None
    return Response(
        content=ics_body,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/pipeline/calendar.ics", response_class=Response)
def export_pipeline_calendar() -> Response:
    try:
        with database_engine().connect() as conn:
            with conn.begin():
                conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                if not schema_ready(conn):
                    raise HTTPException(503, "Database migrations are incomplete. Run local setup.")
                ics_body = build_pipeline_ics(conn)
    except HTTPException:
        raise
    except (ValueError, psycopg.Error, SQLAlchemyError):
        raise HTTPException(503, "Pipeline calendar export is unavailable. Check /health for diagnostics.") from None
    return Response(
        content=ics_body,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="criticalcare-bid-pipeline.ics"',
            "Cache-Control": "no-store",
        },
    )
