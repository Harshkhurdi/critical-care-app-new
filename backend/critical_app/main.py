from contextlib import asynccontextmanager, contextmanager
from functools import cache
import os
from pathlib import Path
import subprocess
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, Field, model_validator
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from critical_app.database import database_engine
from critical_app.document_extract import PARSER_VERSION
from critical_app.auto_verify import router as auto_verify_router
from critical_app.attachments import router as attachments_router
from critical_app.bid_pipeline import VALID_PIPELINE_STAGE_FILTERS, router as bid_pipeline_router
from critical_app.documents import router as documents_router
from critical_app.operations import router as operations_router
from critical_app.evidence import router as evidence_router
from critical_app.insights import router as insights_router
from critical_app.coverage_matrix import router as coverage_matrix_router
from critical_app.captcha_sessions import (
    captcha_workflow_diagnostics,
    enrich_assistance_tasks,
    list_assisted_institutional_portals,
    router as captcha_sessions_router,
    shutdown_captcha_sessions,
)
from critical_app.scans import (ScanConflict, ScanMissing, assistance_action, assistance_tasks, mode_options,
                                read_scan, regional_scan_plan, scan_action, scan_history, scan_report, start_scan, transaction)
from critical_app.overview import (
    Overview,
    OverviewSummary,
    Tender,
    TenderPage,
    VALID_TENDER_SCOPES,
    VALID_TENDER_STATUS_FILTERS,
    read_overview,
    read_overview_summary,
    read_tender_register,
    read_tenders_page,
    resolve_category_keys,
    search_tenders_rich,
)
from critical_app.rate_contracts import router as rate_contracts_router
from critical_app.readiness import Health, health_report, schema_ready
from critical_app.register import router as register_router
from critical_app.scan_schedule import (
    ScheduleSettings,
    report as base_schedule_report,
    settings_transaction,
    update_schedule as base_update_schedule,
)
from critical_app.standalone_import import router as standalone_import_router
from critical_app.verification import router as verification_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    shutdown_captcha_sessions()
    if database_engine.cache_info().currsize:
        database_engine().dispose()
        database_engine.cache_clear()


def _port_from_env(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if raw.isdigit() and 1 <= int(raw) <= 65535:
        return int(raw)
    return default


def configured_ports() -> tuple[int, int]:
    return _port_from_env("CRITICALCARE_WEB_PORT", 3010), _port_from_env("CRITICALCARE_API_PORT", 8775)


def configured_local_origins() -> set[str]:
    web_port, api_port = configured_ports()
    return {f"http://{host}:{port}" for host in ("127.0.0.1", "localhost") for port in (web_port, api_port)}


def configured_cors_origins() -> list[str]:
    web_port, _ = configured_ports()
    return [f"http://localhost:{web_port}", f"http://127.0.0.1:{web_port}"]


app = FastAPI(title="CriticalCare Tender Intelligence", version="0.1.0", lifespan=lifespan)
LOCAL_ORIGINS = configured_local_origins()


def _enrich_schedule_report(conn, base: dict) -> dict:
    with conn.cursor(row_factory=dict_row) as cur:
        clock = cur.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
        latest_scan = cur.execute("""
            SELECT s.id, s.mode, s.status, s.started_at, s.finished_at,
                EXISTS(SELECT 1 FROM scan_events e WHERE e.scan_id=s.id AND e.kind='scheduled_scan') AS scheduled
            FROM scans s
            ORDER BY s.started_at DESC, s.id DESC
            LIMIT 1
        """).fetchone()
        last_success_at = cur.execute(
            "SELECT max(finished_at) AS at FROM scans WHERE status='completed'"
        ).fetchone()["at"]
        last_scheduled_success_at = cur.execute("""
            SELECT max(s.finished_at) AS at
            FROM scans s
            WHERE s.status='completed'
              AND EXISTS(SELECT 1 FROM scan_events e WHERE e.scan_id=s.id AND e.kind='scheduled_scan')
        """).fetchone()["at"]
        pending_scan_retries = cur.execute("""
            WITH latest AS (
                SELECT id FROM scans ORDER BY started_at DESC, id DESC LIMIT 1
            )
            SELECT count(*) AS n
            FROM scan_pages p
            JOIN latest l ON l.id=p.scan_id
            JOIN scan_hosts h ON h.host=p.host
            WHERE p.status='failed' AND p.retryable AND h.block_code IS NULL
        """).fetchone()["n"]
        pending_verification_retries = cur.execute("""
            SELECT count(*) AS n
            FROM verification_jobs
            WHERE state='queued' AND coalesce(error_code,'')<>'PAUSED'
              AND action IN ('retry_failures','retry_incomplete','resume_incomplete')
        """).fetchone()["n"]
        worker_row = cur.execute("""
            SELECT
                count(*) FILTER (WHERE seen_at > now() - interval '45 seconds') AS active_workers,
                max(seen_at) AS last_seen_at
            FROM scan_workers
        """).fetchone()

    enabled = base.get("frequency") != "off"
    next_due_at = base.get("next_due_at")
    due_waiting = bool(base.get("due_waiting"))
    missed_executions = 0
    if enabled and due_waiting and next_due_at is not None:
        cadence_seconds = 604800 if base.get("frequency") == "weekly" else 86400
        overdue_seconds = max(0.0, (clock - next_due_at).total_seconds())
        missed_executions = 1 + int(overdue_seconds // cadence_seconds)

    active_workers = int(worker_row["active_workers"] or 0)
    last_execution = None
    if latest_scan is not None:
        last_execution = {
            "scan_id": str(latest_scan["id"]),
            "mode": latest_scan["mode"],
            "status": latest_scan["status"],
            "started_at": latest_scan["started_at"],
            "finished_at": latest_scan["finished_at"],
            "scheduled": bool(latest_scan["scheduled"]),
        }

    return {
        **base,
        "enabled": enabled,
        "next_scheduled_execution": next_due_at,
        "last_execution": last_execution,
        "last_execution_at": latest_scan["started_at"] if latest_scan else None,
        "last_successful_completion_at": last_success_at,
        "last_successful_scheduled_completion_at": last_scheduled_success_at,
        "missed_executions": missed_executions,
        "pending_scan_retries": int(pending_scan_retries or 0),
        "pending_verification_retries": int(pending_verification_retries or 0),
        "pending_retries": int(pending_scan_retries or 0) + int(pending_verification_retries or 0),
        "worker_available": active_workers > 0,
        "active_workers": active_workers,
        "worker_last_seen_at": worker_row["last_seen_at"],
    }


@app.get("/tenders", response_model=TenderPage)
def list_tenders(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    q: str | None = Query(default=None, max_length=180),
    status: str | None = Query(default=None),
    source: str | None = Query(default=None, max_length=180),
    region: str | None = Query(default=None, max_length=80),
    category: str | None = Query(default=None, max_length=180),
    scope: str | None = Query(default=None, max_length=60),
    pipeline_stage: str | None = Query(default=None),
    sort: Literal["closing_at", "published_at", "title", "source"] = Query(default="closing_at"),
    order: Literal["asc", "desc"] = Query(default="asc"),
) -> TenderPage:
    cleaned_status = (status or "").strip() or None
    if cleaned_status is not None and cleaned_status not in VALID_TENDER_STATUS_FILTERS:
        raise HTTPException(
            422,
            f"Unsupported tender status filter '{cleaned_status}'. Allowed values: {', '.join(sorted(VALID_TENDER_STATUS_FILTERS))}.",
        )
    cleaned_scope = (scope or "").strip() or None
    if cleaned_scope is not None and cleaned_scope not in VALID_TENDER_SCOPES:
        raise HTTPException(
            422,
            f"Unsupported scope filter '{cleaned_scope}'. Allowed values: {', '.join(sorted(VALID_TENDER_SCOPES))}.",
        )
    try:
        resolve_category_keys(category)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    cleaned_pipeline_stage = (pipeline_stage or "").strip() or None
    if cleaned_pipeline_stage is not None and cleaned_pipeline_stage not in VALID_PIPELINE_STAGE_FILTERS:
        raise HTTPException(
            422,
            f"Unsupported pipeline_stage filter '{cleaned_pipeline_stage}'. Allowed values: {', '.join(sorted(VALID_PIPELINE_STAGE_FILTERS))}.",
        )
    try:
        with database_engine().connect() as conn:
            with conn.begin():
                conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                if not schema_ready(conn):
                    raise HTTPException(503, "Database migrations are incomplete. Run local setup.")
                return read_tenders_page(
                    conn,
                    page=page,
                    page_size=page_size,
                    q=q,
                    status=cleaned_status,
                    source=source,
                    region=region,
                    category=category,
                    scope=cleaned_scope,
                    pipeline_stage=cleaned_pipeline_stage,
                    sort=sort,
                    order=order,
                )
    except HTTPException:
        raise
    except (ValueError, SQLAlchemyError):
        raise HTTPException(503, "Saved records are unavailable. Check /health for connection and migration diagnostics.") from None


@app.get("/tenders/search")
def search_tenders(q: Annotated[str, Query(min_length=1, max_length=180)]):
    query = q.strip()
    if not query:
        return {"ids": []}
    try:
        with database_engine().connect() as connection:
            with connection.begin():
                connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                if not schema_ready(connection):
                    raise HTTPException(503, "Database migrations are incomplete. Run local setup.")
                return {"ids": search_tenders_rich(connection, query)}
    except HTTPException:
        raise
    except (ValueError, SQLAlchemyError):
        raise HTTPException(503, "Search is unavailable. Check database readiness.") from None


@app.get("/scans/schedule")
def enriched_schedule_settings():
    with settings_transaction() as conn:
        return _enrich_schedule_report(conn, base_schedule_report(conn))


@app.put("/scans/schedule")
def enriched_update_schedule(settings: ScheduleSettings, request: Request):
    updated = base_update_schedule(settings, request)
    with settings_transaction() as conn:
        return _enrich_schedule_report(conn, updated)


app.include_router(evidence_router)
app.include_router(documents_router)
app.include_router(operations_router)
app.include_router(verification_router)
app.include_router(auto_verify_router)
app.include_router(attachments_router)
app.include_router(insights_router)
app.include_router(coverage_matrix_router)
app.include_router(register_router)
app.include_router(rate_contracts_router)
app.include_router(bid_pipeline_router)
app.include_router(captcha_sessions_router)
app.include_router(standalone_import_router)


@app.get("/tenders/{tender_id}", response_model=Tender)
def get_tender(tender_id: UUID) -> Tender:
    try:
        with database_engine().connect() as conn:
            with conn.begin():
                conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                if not schema_ready(conn):
                    raise HTTPException(503, "Database migrations are incomplete. Run local setup.")
                items = read_tender_register(conn, tender_ids=[tender_id])
                if not items:
                    raise HTTPException(404, "Tender not found.")
                return items[0]
    except HTTPException:
        raise
    except (ValueError, SQLAlchemyError):
        raise HTTPException(503, "Saved records are unavailable. Check /health for connection and migration diagnostics.") from None
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
app.add_middleware(CORSMiddleware, allow_origins=configured_cors_origins(),
                   allow_methods=["GET", "POST", "PUT", "PATCH"], allow_headers=["Content-Type"])


class RuntimeIdentity(BaseModel):
    canonical_project_path: str
    git_revision: str
    backend_version: str
    alembic_revision: str
    parser_version: str
    worker_identity: str
    database_identity: str


class HealthResponse(Health):
    runtime_identity: RuntimeIdentity


@cache
def _git_revision(project_root: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", project_root, "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=2, check=False,
        )
        rev = result.stdout.strip()
        return rev if result.returncode == 0 and rev else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def collect_runtime_identity() -> RuntimeIdentity:
    project_root = str(Path(__file__).resolve().parents[2])
    alembic_revision = "unavailable"
    worker_identity = "unavailable"
    database_identity = "unavailable"
    try:
        with database_engine().connect() as conn:
            db_name, server_version, port = conn.execute(text(
                "SELECT current_database(), current_setting('server_version'), current_setting('port')"
            )).one()
            database_identity = f"postgresql {server_version} db={db_name} port={port}"
            try:
                revs = list(conn.execute(text("SELECT version_num FROM alembic_version ORDER BY version_num")).scalars())
                alembic_revision = ", ".join(revs) if revs else "none"
            except SQLAlchemyError:
                alembic_revision = "unavailable"
            try:
                workers = list(conn.execute(text(
                    "SELECT id FROM scan_workers WHERE seen_at > now() - interval '45 seconds' ORDER BY seen_at DESC LIMIT 3"
                )).scalars())
                worker_identity = f"{len(workers)} active ({', '.join(str(w) for w in workers)})" if workers else "0 active"
            except SQLAlchemyError:
                worker_identity = "unavailable"
    except (ValueError, SQLAlchemyError):
        pass
    return RuntimeIdentity(
        canonical_project_path=project_root,
        git_revision=_git_revision(project_root),
        backend_version=app.version,
        alembic_revision=alembic_revision,
        parser_version=PARSER_VERSION,
        worker_identity=worker_identity,
        database_identity=database_identity,
    )


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    report = health_report()
    return HealthResponse(status=report.status, checks=report.checks, runtime_identity=collect_runtime_identity())


@app.get("/overview/summary", response_model=OverviewSummary)
def overview_summary() -> OverviewSummary:
    try:
        with database_engine().connect() as conn:
            with conn.begin():
                conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                if not schema_ready(conn):
                    raise HTTPException(503, "Database migrations are incomplete. Run local setup.")
                return read_overview_summary(conn)
    except HTTPException:
        raise
    except (ValueError, SQLAlchemyError):
        raise HTTPException(503, "Saved records are unavailable. Check /health for connection and migration diagnostics.") from None


@app.get("/overview", response_model=Overview)
def overview() -> Overview:
    try:
        with database_engine().connect() as conn:
            with conn.begin():
                # Migration compatibility must be checked even when a stale table is readable.
                conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                if not schema_ready(conn):
                    raise HTTPException(503, "Database migrations are incomplete. Run local setup.")
                return read_overview(conn)
    except HTTPException:
        raise
    except (ValueError, SQLAlchemyError):
        raise HTTPException(503, "Saved records are unavailable. Check /health for connection and migration diagnostics.") from None


class NewScan(BaseModel):
    mode: Literal['quick','deep','comprehensive','verify']
    regions: list[Literal['punjab','chandigarh','himachal-pradesh','jammu-and-kashmir','haryana','uttarakhand']] | None = Field(
        default=None, min_length=1, max_length=6,
    )

    @model_validator(mode='after')
    def validate_regions(self):
        if self.regions and self.mode != 'comprehensive':
            raise ValueError('Select Comprehensive Deep for a regional scan.')
        return self


class ScanAction(BaseModel):
    action: Literal['pause','resume','cancel','retry_failed','resume_source','retry_source','reconcile_source','rescan_source']
    source_key: str | None = None


@app.middleware('http')
async def local_mutation_guard(request: Request, call_next):
    if request.method in ('GET','HEAD','OPTIONS'):
        return await call_next(request)
    origin = request.headers.get('origin')
    site = request.headers.get('sec-fetch-site')
    allowed_origins = configured_local_origins()
    if (origin and origin not in allowed_origins) or site == 'cross-site':
        return JSONResponse(status_code=403, content={'detail':'Only the local application may change saved data.'})
    return await call_next(request)


def require_local_json(request: Request):
    if request.headers.get('content-type', '').split(';')[0].strip().lower() != 'application/json':
        raise HTTPException(415, 'Scan controls require a JSON request.')


@contextmanager
def scan_db(*, snapshot=False):
    try:
        with transaction(snapshot=snapshot) as conn:
            yield conn
    except ScanConflict as error:
        raise HTTPException(409, str(error)) from None
    except ScanMissing as error:
        raise HTTPException(404, str(error)) from None
    except (ValueError, psycopg.Error, SQLAlchemyError):
        raise HTTPException(503, 'Scan storage unavailable. Check the database and migration status in /health.') from None


@app.get('/scans/latest')
def latest_scan():
    with scan_db(snapshot=True) as conn:
        return {**read_scan(conn), 'modes': mode_options(conn)}


@app.post('/scans', dependencies=[Depends(require_local_json)])
def create_scan(body: NewScan):
    with scan_db() as conn:
        plan = regional_scan_plan(conn, body.regions) if body.regions else None
        scan_id = start_scan(conn, body.mode, page_plan=plan)
        return {**read_scan(conn, scan_id), 'modes': mode_options(conn)}


@app.post('/scans/{scan_id}/actions', dependencies=[Depends(require_local_json)])
def change_scan(scan_id: UUID, body: ScanAction):
    with scan_db() as conn:
        effective_id = scan_action(conn, scan_id, body.action, body.source_key) or scan_id
        return {**read_scan(conn, effective_id), 'modes': mode_options(conn)}


@app.get('/scans/history')
def recent_scans(limit: int = Query(25, ge=1, le=200)):
    with scan_db(snapshot=True) as conn:
        return scan_history(conn, limit)


@app.get('/scans/{scan_id}/report')
def report(scan_id: UUID):
    with scan_db(snapshot=True) as conn:
        return scan_report(conn, scan_id)


@app.get('/assistance')
def manual_tasks():
    with scan_db(snapshot=True) as conn:
        result = assistance_tasks(conn)
        tasks = enrich_assistance_tasks(conn, result["tasks"])
        return {
            "tasks": tasks,
            "assisted_portals": list_assisted_institutional_portals(),
            "workflow_diagnostics": captcha_workflow_diagnostics(conn, tasks),
        }


class ManualTaskAction(BaseModel):
    action: Literal['defer','resolve','reopen']


@app.post('/assistance/{task_id}/actions', dependencies=[Depends(require_local_json)])
def update_manual_task(task_id: UUID, body: ManualTaskAction):
    with scan_db() as conn:
        result = assistance_action(conn, task_id, body.action)
        tasks = enrich_assistance_tasks(conn, result["tasks"])
        return {
            "tasks": tasks,
            "assisted_portals": list_assisted_institutional_portals(),
            "workflow_diagnostics": captcha_workflow_diagnostics(conn, tasks),
        }
