"""Read-only HMSCL Approved Equipment Rate-Contract API and persistence."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal
from zoneinfo import ZoneInfo

import psycopg
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from critical_app.adapters import hmscl_catalogue
from critical_app.adapters.types import FetchError
from critical_app.database import database_engine
from critical_app.readiness import schema_ready

router = APIRouter(prefix="/rate-contracts")
IST = ZoneInfo("Asia/Kolkata")


class RateContractItem(BaseModel):
    id: str
    sr_no: int
    item_name: str
    vendor: str
    approved_price: float | None
    approved_price_text: str
    currency: str
    unit: str | None
    valid_from: date | None
    valid_to: date | None
    validity_status: Literal["active", "expired", "unknown"]
    tender_reference: str
    rc_number: str
    underlying_tender_code: str | None
    tracked_categories: list[str]
    procurement_type: Literal["rate_contract"] = "rate_contract"
    source_url: str
    fetched_at: datetime


class RateContractPage(BaseModel):
    items: list[RateContractItem]
    total: int
    page: int
    page_size: int
    pages: int
    last_refreshed_at: datetime | None


class RateContractRefreshResponse(BaseModel):
    status: Literal["completed", "failed"]
    fetched: int
    message: str
    last_refreshed_at: datetime | None


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _compute_validity_status(valid_to: date | None, today_ist: date) -> Literal["active", "expired", "unknown"]:
    if valid_to is None:
        return "unknown"
    return "expired" if valid_to < today_ist else "active"


def _parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _row_to_item(row: dict, today_ist: date) -> RateContractItem:
    valid_to = row["valid_to"]
    tender_reference = row["underlying_tender_ref"] or row["rc_number"]
    return RateContractItem(
        id=row["id"],
        sr_no=row["sr_no"],
        item_name=row["item_name"],
        vendor=row["vendor"],
        approved_price=row["approved_price"],
        approved_price_text=row["approved_price_text"],
        currency=row["currency"],
        unit=row["unit"],
        valid_from=row["valid_from"],
        valid_to=valid_to,
        validity_status=_compute_validity_status(valid_to, today_ist),
        tender_reference=tender_reference,
        rc_number=row["rc_number"],
        underlying_tender_code=row["underlying_tender_code"],
        tracked_categories=list(row["tracked_categories"] or ()),
        procurement_type="rate_contract",
        source_url=row["source_url"],
        fetched_at=row["fetched_at"],
    )


def read_rate_contracts(
    conn,
    *,
    q: str | None = None,
    vendor: str | None = None,
    validity: Literal["active", "expired", "all"] = "all",
    page: int = 1,
    page_size: int = 50,
    today_ist: date | None = None,
) -> RateContractPage:
    current_ist_date = today_ist or datetime.now(IST).date()
    clauses: list[str] = []
    params: dict[str, object] = {
        "today_ist": current_ist_date,
        "limit": page_size,
        "offset": (page - 1) * page_size,
    }

    cleaned_q = (q or "").strip()
    if cleaned_q:
        params["q_like"] = f"%{_escape_like(cleaned_q)}%"
        clauses.append(
            r"""(
                item_name ILIKE :q_like ESCAPE '\'
                OR vendor ILIKE :q_like ESCAPE '\'
                OR rc_number ILIKE :q_like ESCAPE '\'
                OR coalesce(underlying_tender_ref, '') ILIKE :q_like ESCAPE '\'
                OR coalesce(underlying_tender_code, '') ILIKE :q_like ESCAPE '\'
                OR array_to_string(tracked_categories, ' ') ILIKE :q_like ESCAPE '\'
            )"""
        )

    cleaned_vendor = (vendor or "").strip()
    if cleaned_vendor:
        params["vendor_like"] = f"%{_escape_like(cleaned_vendor)}%"
        clauses.append(r"vendor ILIKE :vendor_like ESCAPE '\'")

    if validity == "active":
        clauses.append("valid_to IS NOT NULL AND valid_to >= :today_ist")
    elif validity == "expired":
        clauses.append("valid_to IS NOT NULL AND valid_to < :today_ist")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    total = int(
        conn.scalar(text(f"SELECT count(*) FROM hmscl_rate_contracts {where_sql}"), params) or 0
    )
    last_refreshed_at = conn.scalar(text("SELECT max(fetched_at) FROM hmscl_rate_contracts"))

    rows = conn.execute(
        text(
            f"""
            SELECT
                id, sr_no, item_name, rc_number, underlying_tender_ref, underlying_tender_code,
                vendor, approved_price, approved_price_text, currency, unit,
                valid_from, valid_to, tracked_categories, source_url, fetched_at
            FROM hmscl_rate_contracts
            {where_sql}
            ORDER BY
                (valid_to IS NULL) ASC,
                (valid_to < :today_ist) ASC,
                valid_to ASC NULLS LAST,
                sr_no ASC,
                id ASC
            LIMIT :limit OFFSET :offset
            """
        ),
        params,
    ).mappings().all()

    pages = (total + page_size - 1) // page_size if total > 0 else 0
    return RateContractPage(
        items=[_row_to_item(dict(row), current_ist_date) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
        last_refreshed_at=last_refreshed_at,
    )


def persist_rate_contracts(conn, entries: tuple[hmscl_catalogue.RateContractEntry, ...], fetched_at: datetime) -> int:
    if not entries:
        return 0
    rows = [
        {
            "id": entry.entry_key,
            "sr_no": entry.sr_no,
            "item_name": entry.equipment_name,
            "rc_number": entry.rc_number,
            "underlying_tender_ref": entry.underlying_tender_ref,
            "underlying_tender_code": entry.underlying_tender_code,
            "rc_fiscal_year": entry.rc_fiscal_year,
            "rc_revision_kind": entry.rc_revision_kind,
            "vendor": entry.vendor,
            "approved_price": entry.rate_inr_numeric,
            "approved_price_text": entry.rate_inr_excl_gst,
            "currency": "INR",
            "unit": None,
            "valid_from": _parse_iso_date(entry.valid_from),
            "valid_to": _parse_iso_date(entry.valid_till),
            "valid_from_text": entry.valid_from_text,
            "valid_till_text": entry.valid_till_text,
            "tracked_categories": list(entry.tracked_categories),
            "region_key": entry.region_key,
            "source_url": entry.source_url,
            "fetched_at": fetched_at,
        }
        for entry in entries
    ]
    conn.execute(
        text(
            """
            INSERT INTO hmscl_rate_contracts (
                id, sr_no, item_name, rc_number, underlying_tender_ref, underlying_tender_code,
                rc_fiscal_year, rc_revision_kind, vendor, approved_price, approved_price_text,
                currency, unit, valid_from, valid_to, valid_from_text, valid_till_text,
                tracked_categories, region_key, source_url, fetched_at
            )
            VALUES (
                :id, :sr_no, :item_name, :rc_number, :underlying_tender_ref, :underlying_tender_code,
                :rc_fiscal_year, :rc_revision_kind, :vendor, :approved_price, :approved_price_text,
                :currency, :unit, :valid_from, :valid_to, :valid_from_text, :valid_till_text,
                :tracked_categories, :region_key, :source_url, :fetched_at
            )
            ON CONFLICT (id) DO UPDATE SET
                sr_no = EXCLUDED.sr_no,
                item_name = EXCLUDED.item_name,
                rc_number = EXCLUDED.rc_number,
                underlying_tender_ref = EXCLUDED.underlying_tender_ref,
                underlying_tender_code = EXCLUDED.underlying_tender_code,
                rc_fiscal_year = EXCLUDED.rc_fiscal_year,
                rc_revision_kind = EXCLUDED.rc_revision_kind,
                vendor = EXCLUDED.vendor,
                approved_price = EXCLUDED.approved_price,
                approved_price_text = EXCLUDED.approved_price_text,
                currency = EXCLUDED.currency,
                unit = EXCLUDED.unit,
                valid_from = EXCLUDED.valid_from,
                valid_to = EXCLUDED.valid_to,
                valid_from_text = EXCLUDED.valid_from_text,
                valid_till_text = EXCLUDED.valid_till_text,
                tracked_categories = EXCLUDED.tracked_categories,
                region_key = EXCLUDED.region_key,
                source_url = EXCLUDED.source_url,
                fetched_at = EXCLUDED.fetched_at
            """
        ),
        rows,
    )
    fetched_ids = [row["id"] for row in rows]
    conn.execute(
        text("DELETE FROM hmscl_rate_contracts WHERE NOT (id = ANY(CAST(:ids AS text[])))"),
        {"ids": fetched_ids},
    )
    return len(rows)


@router.get("", response_model=RateContractPage)
def list_rate_contracts(
    q: str | None = Query(default=None, max_length=180),
    vendor: str | None = Query(default=None, max_length=180),
    validity: Literal["active", "expired", "all"] = Query(default="all"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> RateContractPage:
    try:
        with database_engine().connect() as conn:
            with conn.begin():
                conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                if not schema_ready(conn):
                    raise HTTPException(503, "Database migrations are incomplete. Run local setup.")
                return read_rate_contracts(conn, q=q, vendor=vendor, validity=validity, page=page, page_size=page_size)
    except HTTPException:
        raise
    except (ValueError, psycopg.Error, SQLAlchemyError):
        raise HTTPException(503, "Rate-contract storage is unavailable. Check database readiness.") from None


@router.post("/refresh", response_model=RateContractRefreshResponse)
def refresh_rate_contracts(request: Request) -> RateContractRefreshResponse:
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Rate-contract refresh requires a JSON request.")
    try:
        snapshot = hmscl_catalogue.fetch_hmscl_catalogue()
    except FetchError as error:
        last_refreshed_at = None
        try:
            with database_engine().connect() as conn:
                last_refreshed_at = conn.scalar(text("SELECT max(fetched_at) FROM hmscl_rate_contracts"))
        except (ValueError, psycopg.Error, SQLAlchemyError):
            pass
        return RateContractRefreshResponse(
            status="failed",
            fetched=0,
            message=f"{error.error_code}: {error}",
            last_refreshed_at=last_refreshed_at,
        )
    except Exception as error:
        last_refreshed_at = None
        try:
            with database_engine().connect() as conn:
                last_refreshed_at = conn.scalar(text("SELECT max(fetched_at) FROM hmscl_rate_contracts"))
        except (ValueError, psycopg.Error, SQLAlchemyError):
            pass
        return RateContractRefreshResponse(
            status="failed",
            fetched=0,
            message=f"HMSCL rate-contract refresh failed: {error}",
            last_refreshed_at=last_refreshed_at,
        )

    fetched_at = datetime.now(timezone.utc)
    try:
        with database_engine().begin() as conn:
            if not schema_ready(conn):
                raise HTTPException(503, "Database migrations are incomplete. Run local setup.")
            count = persist_rate_contracts(conn, snapshot.entries, fetched_at)
            effective_last = (
                fetched_at
                if count > 0
                else conn.scalar(text("SELECT max(fetched_at) FROM hmscl_rate_contracts"))
            )
    except HTTPException:
        raise
    except (ValueError, psycopg.Error, SQLAlchemyError):
        raise HTTPException(503, "Rate-contract storage is unavailable. Check database readiness.") from None

    return RateContractRefreshResponse(
        status="completed",
        fetched=count,
        message=(
            f"Fetched and saved {count} HMSCL approved rate contract(s) across {snapshot.pages_fetched} page(s)."
            if count > 0
            else "HMSCL rate-contract catalogue returned zero rows."
        ),
        last_refreshed_at=effective_last,
    )
