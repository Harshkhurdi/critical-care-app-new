"""Local scan worker. A page's evidence and fenced checkpoint share one transaction."""
import logging
import random
import signal
import threading
from dataclasses import dataclass
from datetime import timedelta
from time import monotonic
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from sqlalchemy.exc import SQLAlchemyError

from critical_app.adapters.gem import host_request_slot
from critical_app.adapters.nic_portal import build_captcha_target_context, clean_portal_entry_url
from critical_app.auto_verify import (
    NON_QUALIFYING_BOQ_SQL, OUTSIDE_TARGET_SQL, priority_tier_sql,
)
from critical_app.auto_verify_sources import AUTOMATIC_SOURCES
from critical_app.processing_metrics import measure, measure_job
from critical_app.scans import (
    HOST_WIDE_BLOCKS, PUBLIC_HOMEPAGE_PAGE_KEY, adapters, event, page_blocked_sql,
    save_listing_comparison, settle, transaction,
)

log = logging.getLogger(__name__)
LEASE_SECONDS = 90
HEARTBEAT_SECONDS = 5
MAX_CONCURRENT_HOSTS = 3
TRANSIENT = {'TIMEOUT','NETWORK_TIMEOUT','NETWORK_ERROR','DNS_FAILURE','CONNECTION_ERROR','HTTP_429',
             'HTTP_5XX','RATE_LIMITED','SOURCE_UNAVAILABLE','DATABASE_ERROR'}
ACCESS_BLOCKS = set(HOST_WIDE_BLOCKS) | {'CAPTCHA_REQUIRED'}


@dataclass(frozen=True)
class Claim:
    scan_id: UUID
    source_key: str
    page_key: str
    number: int
    url: str
    host: str
    token: UUID
    attempts: int


def has_active_scan_for_host(conn, host: str) -> bool:
    """Return True when an active (queued/running) scan has pending or running pages on `host`."""
    if not host:
        return False
    row = conn.execute(
        """SELECT EXISTS(
               SELECT 1
               FROM scan_pages p
               JOIN scans s ON s.id = p.scan_id
               WHERE s.status IN ('queued', 'running')
                 AND p.status IN ('pending', 'running')
                 AND p.host = %s
           )""",
        (host,),
    ).fetchone()
    return bool(row and row[0])


def active_scan_running() -> bool:
    """Return True when any queued/running scan still has pending or running listing pages."""
    with transaction() as conn:
        row = conn.execute(
            """SELECT EXISTS(
                   SELECT 1
                   FROM scan_pages p
                   JOIN scans s ON s.id = p.scan_id
                   WHERE s.status IN ('queued', 'running')
                     AND p.status IN ('pending', 'running')
               )"""
        ).fetchone()
        return bool(row and row[0])


def heartbeat(worker_id):
    with transaction() as conn:
        conn.execute('''INSERT INTO scan_workers VALUES (%s,clock_timestamp()) ON CONFLICT(id)
            DO UPDATE SET seen_at=EXCLUDED.seen_at''', (worker_id,))
        conn.execute("DELETE FROM scan_workers WHERE seen_at < now() - interval '1 day'")


def claim_page(worker_id):
    with transaction() as conn, conn.cursor(row_factory=dict_row) as cur:
        scan = cur.execute("""SELECT id,status FROM scans WHERE status IN ('queued','running','paused')
            FOR UPDATE SKIP LOCKED LIMIT 1""").fetchone()
        if not scan:
            return None
        scan_id = scan['id']
        expired = cur.execute("""UPDATE scan_pages SET status=%s, worker_id=NULL,lease_token=NULL,lease_until=NULL
            WHERE scan_id=%s AND status='running' AND lease_until <= clock_timestamp() RETURNING source_key,page_number""",
            ('paused' if scan['status']=='paused' else 'pending', scan_id)).fetchall()
        for page in expired:
            event(conn, scan_id, 'lease_expired', 'Recovered an unfinished page after its worker lease expired.',
                  source=page['source_key'], number=page['page_number'])
        if scan['status'] == 'paused':
            return None
        blocked_expr = page_blocked_sql('h', 'p.source_key', 'p.page_key')
        blocked = cur.execute(f"""UPDATE scan_pages p SET status='failed',error_code=h.block_code,
            detail='Automated access is on hold for this portal.' FROM scan_hosts h
            WHERE p.scan_id=%s AND p.status='pending' AND h.host=p.host AND {blocked_expr}
            RETURNING source_key,page_number,error_code""", (scan_id,)).fetchall()
        for page in blocked:
            event(conn, scan_id, 'access_blocked', 'Automated access is on hold for this portal.',
                  source=page['source_key'], number=page['page_number'], code=page['error_code'])
        if blocked:
            settle(conn, scan_id, scan['status'])
        leased = cur.execute('SELECT count(*) AS n FROM scan_hosts WHERE lease_until > clock_timestamp()').fetchone()['n']
        if leased >= MAX_CONCURRENT_HOSTS:
            return None
        # Fair source scheduling: prefer sources without an in-flight page, then
        # untouched sources first, then least-recently-active source with a bounded
        # pacing penalty for sources with failed pages in this scan so one slow or
        # failing source cannot monopolize worker turns ahead of healthy sources.
        # Within a source, preserve smallest unfinished page order.
        page = cur.execute(f"""SELECT p.* FROM scan_pages p JOIN scan_hosts h USING(host)
            WHERE p.scan_id=%s AND p.status='pending' AND NOT {blocked_expr} AND
                  (h.lease_until IS NULL OR h.lease_until <= clock_timestamp()) AND
                  (h.next_allowed IS NULL OR h.next_allowed <= clock_timestamp())
            ORDER BY
                EXISTS(
                    SELECT 1 FROM scan_pages r
                    WHERE r.scan_id=p.scan_id AND r.source_key=p.source_key AND r.status='running'
                ),
                (
                    SELECT max(greatest(q.last_attempt, coalesce(q.completed_at, q.last_attempt)))
                           + (least(10, count(*) FILTER (WHERE q.status='failed')) * interval '30 seconds')
                    FROM scan_pages q
                    WHERE q.scan_id=p.scan_id AND q.source_key=p.source_key
                ) NULLS FIRST,
                p.page_number,
                p.source_key
            FOR UPDATE OF p,h SKIP LOCKED LIMIT 1""", (scan_id,)).fetchone()
        if not page:
            return None
        token = uuid4()
        params = (token, timedelta(seconds=LEASE_SECONDS), worker_id, scan_id, page['source_key'], page['page_key'])
        cur.execute("""UPDATE scan_pages SET status='running',lease_token=%s,lease_until=clock_timestamp()+%s,
            worker_id=%s,attempts=attempts+1,first_attempt=coalesce(first_attempt,clock_timestamp()),last_attempt=clock_timestamp()
            WHERE scan_id=%s AND source_key=%s AND page_key=%s""", params)
        cur.execute('UPDATE scan_hosts SET lease_token=%s,lease_until=clock_timestamp()+%s WHERE host=%s',
                    (token, timedelta(seconds=LEASE_SECONDS), page['host']))
        cur.execute("UPDATE scans SET status='running' WHERE id=%s", (scan_id,))
        event(conn, scan_id, 'page_started', 'Retrieving the official listing.', source=page['source_key'],
              number=page['page_number'], attempt=page['attempts']+1)
        return Claim(scan_id, page['source_key'], page['page_key'], page['page_number'], page['url'],
                     page['host'], token, page['attempts']+1)


def lock_claim(conn, claim):
    scan = conn.execute('SELECT status,mode FROM scans WHERE id=%s FOR UPDATE', (claim.scan_id,)).fetchone()
    if scan is None:
        return None
    row = conn.execute("""SELECT 1 FROM scan_pages WHERE scan_id=%s AND source_key=%s AND page_key=%s
        AND status='running' AND lease_token=%s AND lease_until > clock_timestamp() FOR UPDATE""",
        (claim.scan_id, claim.source_key, claim.page_key, claim.token)).fetchone()
    # An expired token must never update evidence, page state, or a successor's gate.
    if row and scan[0] in ('running','paused'):
        return scan
    return None


def append_discovered_pages(conn, claim, adapter, followups, status):
    if not followups:
        return 0
    if len(followups) > 30 or not hasattr(adapter, "accepts_page"):
        raise ValueError("Unexpected additional pages from listing adapter.")
    added = 0
    for page in followups:
        if (page.key == claim.page_key or urlsplit(page.url).hostname != claim.host
                or not adapter.accepts_page(page)):
            raise ValueError("Additional page does not belong to this verified listing.")
        inserted = conn.execute("""
            INSERT INTO scan_pages(scan_id,source_key,page_key,page_number,url,host,status)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (scan_id,source_key,page_key) DO NOTHING
        """, (claim.scan_id, claim.source_key, page.key, page.number, page.url, claim.host,
              "paused" if status == "paused" else "pending")).rowcount
        if not inserted:
            saved = conn.execute("""
                SELECT page_number,url FROM scan_pages WHERE scan_id=%s AND source_key=%s AND page_key=%s
            """, (claim.scan_id, claim.source_key, page.key)).fetchone()
            if saved != (page.number, page.url):
                raise ValueError("Additional page identity changed within a scan.")
        added += inserted
    return added


def queue_listing_verification(conn, source_key, tender_ids):
    outside_sql = OUTSIDE_TARGET_SQL.replace("%", "%%")
    non_qualifying_sql = NON_QUALIFYING_BOQ_SQL.replace("%", "%%")
    priority_sql = priority_tier_sql(
        "CASE WHEN changed.tender_id IS NULL AND refresh.due THEN 'recheck_status' ELSE 'verify' END"
    ).replace("%", "%%")
    query = """
        WITH changed AS (
            SELECT current.id
            FROM source_observations current
            JOIN tenders t ON t.id=current.tender_id
            CROSS JOIN LATERAL (
                SELECT prior.payload FROM source_observations prior
                WHERE prior.source_key=current.source_key AND prior.observation_key=current.observation_key
                    AND coalesce(prior.reappeared_at,prior.observed_at)<transaction_timestamp()
                ORDER BY coalesce(prior.reappeared_at,prior.observed_at) DESC,prior.id DESC LIMIT 1
            ) previous
            WHERE current.source_key=%s AND current.tender_id IS NOT NULL
                AND coalesce(current.reappeared_at,current.observed_at)=transaction_timestamp()
                AND (
                    EXISTS (
                        SELECT FROM unnest(ARRAY['url','listed_extension_date','listed_end_date','listed_closing',
                            'source_end_timestamp','linked_notices','unreviewed_related_count']) AS field(key)
                        WHERE current.payload->field.key IS DISTINCT FROM previous.payload->field.key
                          AND NOT (
                              field.key = 'unreviewed_related_count'
                              AND (current.payload->field.key IS NULL OR current.payload->field.key IN ('null'::jsonb, '0'::jsonb))
                              AND (previous.payload->field.key IS NULL OR previous.payload->field.key IN ('null'::jsonb, '0'::jsonb))
                          )
                          AND NOT (
                              field.key IN ('listed_end_date','listed_closing','source_end_timestamp')
                              AND (previous.payload->field.key IS NULL OR previous.payload->field.key = 'null'::jsonb)
                              AND current.payload->field.key IS NOT NULL
                              AND current.payload->field.key <> 'null'::jsonb
                              AND (
                                  (
                                      nullif(btrim(previous.payload->>'listed_end_date_text'), '') IS NOT NULL
                                      AND regexp_replace(btrim(coalesce(current.payload->>'listed_end_date_text', '')), '\\s+', ' ', 'g')
                                          = regexp_replace(btrim(previous.payload->>'listed_end_date_text'), '\\s+', ' ', 'g')
                                  )
                                  OR (
                                      t.deadline_verified
                                      AND t.deadline <= transaction_timestamp()
                                      AND (current.payload->>field.key) ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}'
                                      AND left(current.payload->>field.key, 10)::date <= least(
                                          coalesce(t.deadline_date, (transaction_timestamp() AT TIME ZONE 'Asia/Kolkata')::date),
                                          (transaction_timestamp() AT TIME ZONE 'Asia/Kolkata')::date
                                      )
                                  )
                              )
                          )
                    )
                    OR (
                        nullif(btrim(previous.payload->>'listed_end_date_text'), '') IS NOT NULL
                        AND nullif(btrim(current.payload->>'listed_end_date_text'), '') IS NOT NULL
                        AND regexp_replace(btrim(current.payload->>'listed_end_date_text'), '\\s+', ' ', 'g')
                            IS DISTINCT FROM regexp_replace(btrim(previous.payload->>'listed_end_date_text'), '\\s+', ' ', 'g')
                    )
                )
        ), stamped AS (
            UPDATE source_observations o SET legal_change_at=clock_timestamp()
            FROM changed WHERE o.id=changed.id RETURNING o.tender_id,o.legal_change_at
        ), recorded AS (
            INSERT INTO verification_listing_changes(tender_id,changed_at)
            SELECT tender_id,max(legal_change_at) FROM stamped GROUP BY tender_id
            ON CONFLICT (tender_id) DO UPDATE SET changed_at=greatest(verification_listing_changes.changed_at,
                excluded.changed_at)
            RETURNING tender_id
        )
        INSERT INTO verification_jobs(tender_id,action,reason)
        SELECT t.id, CASE WHEN changed.tender_id IS NULL AND refresh.due THEN 'recheck_status' ELSE 'verify' END,
           CASE WHEN changed.tender_id IS NOT NULL
            THEN 'Official listing evidence changed. Waiting for document checks.'
            WHEN refresh.due THEN 'A qualifying opportunity needs a fresh official status check.'
            ELSE 'Discovered through an official listing. Waiting for document checks.' END
        FROM tenders t LEFT JOIN recorded AS changed ON changed.tender_id=t.id
        CROSS JOIN LATERAL (SELECT coalesce((%s='gem' AND t.deadline_verified AND t.deadline>now()
             AND t.procurement_status IN ('open','unknown') AND t.deadline<=now()+interval '7 days'
             AND EXISTS(SELECT FROM verified_equipment_destinations d WHERE d.tender_id=t.id)
             AND (t.verification_at IS NULL OR t.verification_at<now()-CASE WHEN t.deadline<=now()+interval '3 days'
                  THEN interval '12 hours' ELSE interval '36 hours' END)),false) AS due) refresh
        WHERE %s AND t.id::text=ANY(%s::text[]) AND t.review_state<>'excluded'
            AND (
                changed.tender_id IS NOT NULL
                OR refresh.due
                OR (
                    t.procurement_status NOT IN ('closed','cancelled','withdrawn')
                    AND NOT (t.deadline_verified AND t.deadline<=now())
                    AND NOT """ + outside_sql + """
                    AND NOT """ + non_qualifying_sql + """
                    AND NOT t.auto_verification_conflict
                    AND NOT EXISTS(SELECT FROM pending_tender_legal_review p WHERE p.tender_id=t.id AND p.kind='amendment')
                )
            )
            AND NOT EXISTS (SELECT FROM verification_jobs j WHERE j.tender_id=t.id
                  AND (j.state IN ('queued','running')
                       OR (changed.tender_id IS NULL AND (
                           (refresh.due AND j.action='recheck_status' AND j.finished_at>=now()-interval '12 hours')
                           OR (NOT refresh.due AND j.action<>'reprocess_saved' AND j.error_code IS DISTINCT FROM 'INSTITUTION_EXCLUDED'
                               AND (
                                   j.finished_at>=now()-interval '7 days'
                                   OR j.error_code IN (
                                       'CAPTCHA_REQUIRED','AUTH_REQUIRED','ACCESS_DENIED','ROBOTS_DISALLOWED',
                                       'ROBOTS_UNVERIFIED','UNSUPPORTED_ROUTE','UNSUPPORTED_PAGE',
                                       'MATERIAL_AMENDMENT_REVIEW','FIELD_CONFLICT','AMENDMENT_REVIEW'
                                   )
                               ))))))
        ORDER BY """ + priority_sql + """ ASC,
                 t.deadline ASC NULLS LAST, t.id ASC
        ON CONFLICT DO NOTHING
    """
    return conn.execute(query, (source_key, source_key, source_key in AUTOMATIC_SOURCES, tender_ids)).rowcount


def finish_page(claim, adapter, fetched):
    with transaction() as conn:
        owner = lock_claim(conn, claim)
        # The portal gate belongs to the request, even if an operator cancelled the page.
        # A subsequently leased host carries another token and cannot be touched here.
        conn.execute("""UPDATE scan_hosts SET lease_token=NULL,lease_until=NULL,
            next_allowed=greatest(next_allowed,clock_timestamp()+interval '2 seconds')
            WHERE host=%s AND lease_token=%s""", (claim.host, claim.token))
        if owner is None:
            return False
        status,mode = owner
        if mode == 'verify':
            result = adapter.persist_verify(conn, fetched)
        else:
            result = adapter.persist(conn, fetched)
            save_listing_comparison(conn, claim, fetched, adapter.parser_version)
        if mode in {"quick", "deep", "comprehensive", "reconcile"} and result.tender_ids:
            queued = queue_listing_verification(conn, claim.source_key, result.tender_ids)
            if queued:
                event(conn, claim.scan_id, 'verification_queued',
                      f'Queued {queued} candidate(s) for official verification.', source=claim.source_key)
        if mode in {'deep', 'comprehensive'}:
            with measure("pagination"):
                added = append_discovered_pages(conn, claim, adapter, fetched.followups, status)
            if added:
                event(conn, claim.scan_id, 'pages_discovered',
                      f'Added {added} additional official result page(s).', source=claim.source_key, number=claim.number)
        conn.execute("""UPDATE scan_pages SET status='completed', completed_at=clock_timestamp(),lease_token=NULL,
            lease_until=NULL,worker_id=NULL,content_fingerprint=%s,parser_version=%s,tender_ids=%s,
            candidates=%s,observation_count=%s,byte_length=%s,reported_results=%s,scope_limit=%s
            WHERE scan_id=%s AND source_key=%s AND page_key=%s""",
            (fetched.content_fingerprint, adapter.parser_version, result.tender_ids, result.candidates,
             result.observation_count, fetched.byte_length, fetched.reported_results, fetched.scope_limit,
             claim.scan_id, claim.source_key, claim.page_key))
        event(conn, claim.scan_id, 'page_completed', f'Committed {result.observation_count} listing observations and '
              f'{result.candidates} candidate(s).', source=claim.source_key, number=claim.number, attempt=claim.attempts)
        settle(conn, claim.scan_id, status)
        return True


def _has_captcha_session_columns(conn) -> bool:
    row = conn.execute(
        """SELECT EXISTS(
               SELECT 1 FROM pg_attribute
               WHERE attrelid = 'scan_assistance'::regclass
                 AND attname = 'entry_url'
                 AND NOT attisdropped
           )"""
    ).fetchone()
    return bool(row and row[0])


def commit_assisted_page(conn, *, scan_id, source_key, page_key, page_number, url, host, adapter, fetched, task_id=None):
    """Ingest a human-assisted CAPTCHA-resolved page through the standard worker persistence path."""
    scan = conn.execute('SELECT status,mode FROM scans WHERE id=%s FOR UPDATE', (scan_id,)).fetchone()
    if scan is None:
        raise ValueError('Scan for assistance task not found.')
    status, mode = scan
    pseudo_claim = Claim(scan_id, source_key, page_key, page_number, url, host, uuid4(), 1)
    if mode == 'verify' and hasattr(adapter, 'persist_verify'):
        result = adapter.persist_verify(conn, fetched)
    else:
        result = adapter.persist(conn, fetched)
        save_listing_comparison(conn, pseudo_claim, fetched, adapter.parser_version)
    if mode in {'quick', 'deep', 'comprehensive', 'reconcile'} and result.tender_ids:
        queued = queue_listing_verification(conn, source_key, result.tender_ids)
        if queued:
            event(conn, scan_id, 'verification_queued',
                  f'Queued {queued} candidate(s) for official verification.', source=source_key)
    if mode in {'deep', 'comprehensive'} and fetched.followups:
        with measure("pagination"):
            added = append_discovered_pages(conn, pseudo_claim, adapter, fetched.followups, status)
        if added:
            event(conn, scan_id, 'pages_discovered',
                  f'Added {added} additional official result page(s).', source=source_key, number=page_number)
    conn.execute("""UPDATE scan_pages SET status='completed', completed_at=clock_timestamp(),lease_token=NULL,
        lease_until=NULL,worker_id=NULL,error_code=NULL,detail=NULL,http_status=NULL,retryable=false,retry_at=NULL,
        content_fingerprint=%s,parser_version=%s,tender_ids=%s,candidates=%s,observation_count=%s,
        byte_length=%s,reported_results=%s,scope_limit=%s
        WHERE scan_id=%s AND source_key=%s AND page_key=%s""",
        (fetched.content_fingerprint, adapter.parser_version, result.tender_ids, result.candidates,
         result.observation_count, fetched.byte_length, fetched.reported_results, fetched.scope_limit,
         scan_id, source_key, page_key))
    # Clear host CAPTCHA_REQUIRED block if no other open assistance tasks remain on this host.
    other_open = conn.execute(
        """SELECT EXISTS(
               SELECT 1 FROM scan_assistance sa
               JOIN scan_pages sp USING (scan_id, source_key, page_key)
               WHERE sp.host=%s AND sa.status='open' AND (%s::uuid IS NULL OR sa.id <> %s::uuid)
           )""",
        (host, task_id, task_id),
    ).fetchone()[0]
    if not other_open:
        conn.execute(
            "UPDATE scan_hosts SET block_code=NULL WHERE host=%s AND block_code='CAPTCHA_REQUIRED'",
            (host,),
        )
    event(conn, scan_id, 'page_completed',
          f'Committed {result.observation_count} listing observations and {result.candidates} candidate(s) '
          'via human-assisted CAPTCHA session.',
          source=source_key, number=page_number)
    settle(conn, scan_id, status)
    return result


def fail_page(claim, code, detail, *, http=None, retry_after=None):
    transient = code in TRANSIENT or code == 'HTTP_ERROR' and http is not None and (http in (408,429) or 500 <= http < 600)
    with transaction() as conn:
        owner = lock_claim(conn, claim)
        delay = min(1800, 5 * 2**min(9, claim.attempts-1)) + random.uniform(0, 2)
        # Treat Retry-After as a minimum, even when longer than local backoff.
        seconds = max(delay, retry_after or 0)
        retry_at = None
        if transient:
            retry_at, = conn.execute('SELECT clock_timestamp()+%s', (timedelta(seconds=seconds),)).fetchone()
        host_block = code if code in HOST_WIDE_BLOCKS else None
        captcha_block = code if code == 'CAPTCHA_REQUIRED' else None
        host_updated = conn.execute("""UPDATE scan_hosts SET lease_token=NULL,lease_until=NULL,
            next_allowed=greatest(next_allowed,%s),
            block_code=CASE
                WHEN block_code IS NOT NULL AND block_code <> 'CAPTCHA_REQUIRED' THEN block_code
                ELSE coalesce(%s::text, block_code, %s::text)
            END
            WHERE host=%s AND lease_token=%s RETURNING host""",
            (retry_at, host_block, captcha_block, claim.host, claim.token)).fetchone()
        if host_updated and code == 'CAPTCHA_REQUIRED':
            entry_url = clean_portal_entry_url(claim.source_key, claim.url)
            target_context = build_captcha_target_context(
                claim.source_key, claim.page_key, claim.number, url=claim.url, reason=detail,
            )
            if _has_captcha_session_columns(conn):
                conn.execute(
                    '''INSERT INTO scan_assistance(
                           scan_id,source_key,page_key,reason,session_state,entry_url,target_context,session_updated_at
                       ) VALUES (%s,%s,%s,%s,'open',%s,%s,clock_timestamp())
                       ON CONFLICT (scan_id,source_key,page_key) DO UPDATE
                       SET reason=EXCLUDED.reason,
                           entry_url=COALESCE(NULLIF(scan_assistance.entry_url, ''), EXCLUDED.entry_url),
                           target_context=CASE
                               WHEN scan_assistance.target_context = '{}'::jsonb THEN EXCLUDED.target_context
                               ELSE scan_assistance.target_context
                           END,
                           updated_at=clock_timestamp()''',
                    (claim.scan_id, claim.source_key, claim.page_key, detail, entry_url, Jsonb(target_context)),
                )
            else:
                conn.execute(
                    '''INSERT INTO scan_assistance(scan_id,source_key,page_key,reason) VALUES (%s,%s,%s,%s)
                       ON CONFLICT DO NOTHING''',
                    (claim.scan_id, claim.source_key, claim.page_key, detail),
                )
        if owner is None:
            if host_updated and (code in ACCESS_BLOCKS or transient):
                event(conn, claim.scan_id, 'host_restricted', detail, source=claim.source_key, number=claim.number,
                      code=code, http=http, attempt=claim.attempts, retry_at=retry_at)
            return False
        status,mode = owner
        conn.execute("""UPDATE scan_pages SET status='failed',lease_token=NULL,lease_until=NULL,worker_id=NULL,
            last_attempt=clock_timestamp(),error_code=%s,detail=%s,http_status=%s,retry_at=%s,retryable=%s
            WHERE scan_id=%s AND source_key=%s AND page_key=%s""", (code, detail, http, retry_at, transient,
                                                                   claim.scan_id, claim.source_key, claim.page_key))
        separate_nic_window = claim.page_key.startswith(("closing-today:", "closing-week:")) or claim.page_key == PUBLIC_HOMEPAGE_PAGE_KEY
        independent_query = (mode in {"deep", "comprehensive"}
                             and (separate_nic_window or claim.source_key == "gem" and claim.page_key.startswith("deep:"))
                             and code not in ACCESS_BLOCKS
                             and code not in {"HTTP_429", "RATE_LIMITED"} and http != 429)
        query_prefix = (claim.page_key.rsplit(":", 1)[0] + ":" if ":" in claim.page_key else claim.page_key) if independent_query else ""
        preserve_public_home = (code == 'CAPTCHA_REQUIRED' and claim.page_key != PUBLIC_HOMEPAGE_PAGE_KEY)
        conn.execute("""UPDATE scan_pages SET status='deferred' WHERE scan_id=%s AND source_key=%s
            AND status IN ('pending','paused') AND left(page_key,length(%s))=%s
            AND NOT (%s AND page_key=%s)
        """, (claim.scan_id, claim.source_key, query_prefix, query_prefix, preserve_public_home, PUBLIC_HOMEPAGE_PAGE_KEY))
        event(conn, claim.scan_id, 'page_failed', detail, source=claim.source_key, number=claim.number,
              code=code, http=http, attempt=claim.attempts, retry_at=retry_at)
        settle(conn, claim.scan_id, status)
        return True


def process_one(worker_id):
    claim = claim_page(worker_id)
    if not claim:
        return False
    adapter = adapters().get(claim.source_key)
    if adapter is None:
        fail_page(claim, 'UNSUPPORTED_SOURCE', 'The adapter for this saved page is unavailable.')
        return True
    with measure_job("scan_page", f"{claim.scan_id}:{claim.page_key}", claim.source_key, claim.attempts):
        process_claim(claim, adapter)
    return True


def process_claim(claim, adapter):
    from critical_app.adapters import FetchError, PageSpec

    try:
        with measure("listing_fetch_and_parse") as stage:
            with host_request_slot(claim.host):
                fetched = adapter.fetch(PageSpec(key=claim.page_key, number=claim.number, url=claim.url))
            stage["byte_length"] = fetched.byte_length
        with measure("database_persistence") as stage:
            stage["success"] = finish_page(claim, adapter, fetched)
    except FetchError as exc:
        # Adapter errors use fixed, sanitized diagnostics without third-party body, cookie or query data.
        fail_page(claim, exc.error_code, str(exc)[:800], http=exc.http_status, retry_after=exc.retry_after_seconds)
    except (psycopg.Error, SQLAlchemyError):
        fail_page(claim, 'DATABASE_ERROR', 'The page transaction failed. Its checkpoint and evidence were rolled back.')
    except Exception:
        fail_page(claim, 'ADAPTER_ERROR', 'The listing adapter failed unexpectedly. Inspect the adapter before retrying.')


def main():
    from critical_app.attachments import process_one_attachment
    from critical_app.auto_verify import reconcile_unverified_candidates, run_one_verification

    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    worker_id = uuid4()
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    def pulse():
        while not stop.is_set():
            try:
                heartbeat(worker_id)
            except (psycopg.Error, SQLAlchemyError, ValueError):
                log.warning('Heartbeat unavailable. Check the local database and migrations.')
            stop.wait(HEARTBEAT_SECONDS)

    def maintain():
        from critical_app.operations import maintenance_tick
        while not stop.is_set():
            try:
                maintenance_tick()
            except (psycopg.Error, SQLAlchemyError, ValueError):
                log.warning('Storage maintenance unavailable. Check the local database and migrations.')
            stop.wait(60)

    def verify():
        next_reconcile = 0.0
        while not stop.is_set():
            try:
                verified = run_one_verification()
                inspected = process_one_attachment() if not stop.is_set() else False
                if not verified and not inspected:
                    scan_busy = active_scan_running()
                    now = monotonic()
                    if now >= next_reconcile:
                        next_reconcile = now + (120 if scan_busy else 60)
                        reconcile_unverified_candidates(limit=50)
                    stop.wait(2 if scan_busy else 1)
            except (psycopg.Error, SQLAlchemyError, ValueError):
                log.warning('Verification queue unavailable. Reconnecting to the local database.')
                stop.wait(5)

    maintenance = threading.Thread(target=maintain, name='storage-maintenance', daemon=True)
    maintenance.start()
    thread = threading.Thread(target=pulse, name='scan-heartbeat', daemon=True)
    thread.start()
    verification = threading.Thread(target=verify, name='official-verification', daemon=True)
    verification.start()
    from critical_app.scan_schedule import enqueue_due_scan
    next_schedule_check = 0.0
    try:
        while not stop.is_set():
            try:
                now = monotonic()
                if now >= next_schedule_check:
                    next_schedule_check = now + 30
                    enqueue_due_scan()
                if not process_one(worker_id):
                    stop.wait(1)
            except (psycopg.Error, SQLAlchemyError, ValueError):
                log.warning('Scan queue unavailable. Reconnecting to the local database.')
                stop.wait(5)
    finally:
        stop.set()
        thread.join(timeout=6)
        verification.join(timeout=6)
        maintenance.join(timeout=6)
        try:
            with transaction() as conn:
                conn.execute('DELETE FROM scan_workers WHERE id=%s', (worker_id,))
        except (psycopg.Error, SQLAlchemyError, ValueError):
            pass  # A dead worker's heartbeat expires independently.


if __name__ == '__main__':
    main()
