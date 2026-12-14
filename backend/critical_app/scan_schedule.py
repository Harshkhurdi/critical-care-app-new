"""Opt-in local scan scheduling. Selecting and consuming a due slot is one transaction."""
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

import psycopg
from fastapi import APIRouter, HTTPException, Request
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.exc import SQLAlchemyError

from critical_app.scans import ScanConflict, event, mode_plans, regional_scan_plan, start_scan, transaction

router = APIRouter(prefix='/scans/schedule')
SCHEDULE_ZONE = ZoneInfo('Asia/Kolkata')
RegionKey = Literal['punjab', 'chandigarh', 'himachal-pradesh', 'jammu-and-kashmir', 'haryana', 'uttarakhand']


class ScheduleSettings(BaseModel):
    frequency: Literal['off', 'daily', 'weekly']
    mode: Literal['quick', 'deep', 'comprehensive']
    local_time: str = Field(pattern=r'^(?:[01][0-9]|2[0-3]):[0-5][0-9]$')
    weekday: int = Field(ge=0, le=6)
    regions: list[RegionKey] | None = Field(default=None, min_length=1, max_length=6)

    @model_validator(mode='after')
    def validate_regions(self):
        if self.regions:
            if self.mode != 'comprehensive':
                raise ValueError('Select Comprehensive Deep to schedule regional scans.')
            self.regions = list(dict.fromkeys(self.regions))
        return self


def next_due(frequency, clock_time, weekday, now):
    if frequency == 'off':
        return None
    local_now = now.astimezone(SCHEDULE_ZONE)
    target_date = local_now.date()
    if frequency == 'weekly':
        target_date += timedelta(days=(weekday - target_date.weekday()) % 7)
    due = datetime.combine(target_date, clock_time, SCHEDULE_ZONE)
    if due <= local_now:
        due += timedelta(days=7 if frequency == 'weekly' else 1)
    return due


def report(conn):
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute("""SELECT frequency,mode,local_time,weekday,regions,next_due_at,last_enqueued_at,
            coalesce(frequency<>'off' AND next_due_at<=clock_timestamp(),false) AS due_waiting
            FROM local_scan_schedule WHERE id""").fetchone()
    if row is None:
        raise HTTPException(503, 'Local scan schedule is not initialized. Run local setup.')
    regions = list(row['regions']) if row.get('regions') else None
    return {**row, 'regions': regions, 'local_time': row['local_time'].strftime('%H:%M'), 'timezone': SCHEDULE_ZONE.key}


@contextmanager
def settings_transaction():
    try:
        with transaction() as conn:
            yield conn
    except (psycopg.Error, SQLAlchemyError, ValueError):
        raise HTTPException(503, 'Local schedule storage is unavailable. Check database readiness.') from None


@router.get('')
def schedule_settings():
    with settings_transaction() as conn:
        return report(conn)


@router.put('')
def update_schedule(settings: ScheduleSettings, request: Request):
    if request.headers.get('content-type', '').partition(';')[0].strip().lower() != 'application/json':
        raise HTTPException(415, 'Schedule settings require a JSON request.')
    with settings_transaction() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            row = cur.execute('SELECT *,clock_timestamp() AS clock FROM local_scan_schedule WHERE id FOR UPDATE').fetchone()
        if row is None:
            raise HTTPException(503, 'Local scan schedule is not initialized. Run local setup.')
        regions_val = settings.regions if settings.mode == 'comprehensive' and settings.regions else None
        if settings.frequency != 'off':
            available = regional_scan_plan(conn, regions_val) if regions_val else mode_plans(conn, settings.mode)
            if not available:
                raise HTTPException(409, 'No supported source pages are available for this scan mode.')
        clock_time = time.fromisoformat(settings.local_time)
        changed = (settings.frequency != row['frequency'] or clock_time != row['local_time']
                   or settings.frequency == 'weekly' and settings.weekday != row['weekday'])
        due = next_due(settings.frequency, clock_time, settings.weekday, row['clock']) if changed else row['next_due_at']
        conn.execute('''UPDATE local_scan_schedule SET frequency=%s,mode=%s,local_time=%s,weekday=%s,regions=%s,next_due_at=%s
                        WHERE id''', (settings.frequency, settings.mode, clock_time, settings.weekday, regions_val, due))
        return report(conn)


def enqueue_due_scan():
    with transaction() as conn, conn.cursor(row_factory=dict_row) as cur:
        schedule = cur.execute('''SELECT * FROM local_scan_schedule WHERE next_due_at<=clock_timestamp()
                                  FOR UPDATE SKIP LOCKED''').fetchone()
        if schedule is None:
            return None
        regions = list(schedule['regions']) if schedule.get('regions') else None
        try:
            plan = regional_scan_plan(conn, regions) if schedule['mode'] == 'comprehensive' and regions else None
            scan_id = start_scan(conn, schedule['mode'], page_plan=plan)
        except ScanConflict:
            # Preserve the overdue slot while another run is active or no adapter has eligible work.
            return None
        now, = conn.execute('SELECT clock_timestamp()').fetchone()
        due = next_due(schedule['frequency'], schedule['local_time'], schedule['weekday'], now)
        conn.execute('UPDATE local_scan_schedule SET last_enqueued_at=%s,next_due_at=%s WHERE id', (now, due))
        scope_note = f" for regions ({', '.join(regions)})" if regions else ""
        event(conn, scan_id, 'scheduled_scan', f"Enqueued the {schedule['frequency']} {schedule['mode']} scan{scope_note} due "
              f"{schedule['next_due_at'].astimezone(SCHEDULE_ZONE):%Y-%m-%d %H:%M %Z}.")
        return scan_id
