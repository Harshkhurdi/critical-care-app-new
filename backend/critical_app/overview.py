from collections import Counter
from datetime import date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import Connection, text

from critical_app.gte_deadlines import gte_deadline_conflicts


class Counts(BaseModel):
    active: int
    closing_24h: int
    closing_3: int
    closing_7: int
    closing_14: int
    review: int


class Bucket(BaseModel):
    key: str
    label: str
    active: int
    candidates: int = 0
    confirmed: int = 0


class Source(BaseModel):
    key: str
    name: str
    region: str | None
    url: str
    status: str
    detail: str


class Tender(BaseModel):
    key: UUID
    id: str
    title: str
    source: str
    published: datetime | None
    deadline: datetime | None
    submission_opens_at: datetime | None = None
    submission_closes_at: datetime | None = None
    submission_window_checked_at: datetime | None = None
    submission_window_url: str | None = None
    procurement_stage: str | None = None
    gte_reported_closing: str | None = None
    original_closing_under_review: datetime | date | None = None
    url: str
    region: str | None
    category: str | None
    status: str
    listing_reference_only: bool
    synthesized_title: bool
    deadline_date: date | None
    buyer: str | None
    institution: str | None
    checked: datetime | None
    buckets: list[str]
    equipment_verification: str
    geography_verification: str
    deadline_verification: str
    verification_reasons: list[str]
    reported_deadline_date: date | None
    quantity: int | None
    recently_discovered: bool
    recently_extended: bool
    confirmed_relevant: bool
    candidate_category_keys: list[str]
    confirmed_category_keys: list[str]
    region_keys: list[str]
    verified_equipment_regions: dict[str, list[str]]
    closing_3: bool
    closing_24h: bool = False
    closing_7: bool
    closing_14: bool
    material_review: bool = False
    review_under: UUID | None = None


class Coverage(BaseModel):
    observed_sources: int
    source_failures: int
    captcha_required: int
    newly_discovered: int
    recently_extended: int
    material_review: int = 0
    last_successful_scan: datetime | None = None
    last_official_verification: datetime | None = None
    scan_schedule: str = "off"


class Overview(BaseModel):
    counts: Counts
    categories: list[Bucket]
    regions: list[Bucket]
    sources: list[Source]
    tenders: list[Tender]
    coverage: Coverage
    buckets: dict[str, int]
    confirmed_relevant: int


IST = ZoneInfo("Asia/Kolkata")
REGISTER_BUCKETS = (
    "discovered", "verified_active", "verified_upcoming", "published_upcoming", "likely_active", "awaiting_verification",
    "deadline_unknown", "expired", "cancelled", "excluded",
)


def reported_deadline(observations, now, last_gem_sighting):
    recent_future = False
    gem_found = False
    first = None
    for entry in observations:
        for key in ("listed_extension_date", "listed_end_date", "listed_closing"):
            value = entry["payload"].get(key)
            if not isinstance(value, str):
                continue
            try:
                listed = date.fromisoformat(value[:10])
            except ValueError:
                continue
            if first is None:
                first = listed
            if entry["source"] == "gem" and entry["listing_url"] == "https://bidplus.gem.gov.in/all-bids" and not gem_found:
                gem_found = True
                observed = datetime.fromisoformat(entry["observed_at"])
                latest = max(observed, last_gem_sighting) if last_gem_sighting else observed
                recent_future = listed >= now.astimezone(IST).date() and latest >= now - timedelta(days=3)
            break
    return first, recent_future


def describe_tender(row, now):
    data = dict(row)
    today = now.astimezone(IST).date()
    listed, ongoing_listing = reported_deadline(
        data.pop("listing_evidence"), now, data.pop("last_gem_sighting"),
    )
    excluded = data.pop("review_state") == "excluded"
    procurement = data.pop("procurement_status")
    auction_stage = data.pop("auction_stage", None)
    auction_schedule = data.pop("auction_schedule", False)
    global_listing = data.pop("global_listing", False)
    auction = data["id"].upper().startswith("GEM/") and "/R/" in data["id"].upper()
    active = data.pop("is_active")
    verified_upcoming = data.pop("is_verified_upcoming", False)
    opens_at = data.get("submission_opens_at")
    upcoming = opens_at is not None and opens_at > now
    confirmed = bool(data["confirmed_category_keys"]) and not excluded
    outside = data.pop("outside_target")
    geography = "verified" if data["region_keys"] else "outside_target" if outside else "unverified"
    unresolved_amendment = data.pop("unresolved_amendment")
    gte_conflict = gte_deadline_conflicts(data.get("gte_reported_closing"), data["deadline"], data["deadline_date"])
    data["material_review"] = (unresolved_amendment or gte_conflict) and not excluded
    listing_change_pending = data.pop("listing_change_pending")
    stored_conflict = data.pop("date_conflict")
    checked_exact = data.pop("deadline_verified")
    if gte_conflict:
        data["original_closing_under_review"] = data["deadline"] or data["deadline_date"]
        data["deadline"] = data["deadline_date"] = listed = None
        if data["status"] == "closed" and procurement == "open":
            data["status"] = "unverified"
        deadline = "conflicting"
    elif stored_conflict:
        deadline = "conflicting"
    elif checked_exact:
        deadline = "exact"
    elif upcoming and data.get("submission_closes_at"):
        deadline = "published_window"
    elif data["deadline_date"]:
        deadline = "date_only"
    else:
        deadline = "unknown"
    expired = procurement == "closed" or (not upcoming and
        procurement == "open" and not listing_change_pending and (
            (deadline == "exact" and data["deadline"] <= now) or
            (deadline == "date_only" and data["deadline_date"] < today)
        )
    )
    if procurement in {"cancelled", "withdrawn"}:
        data["procurement_stage"] = procurement.capitalize()
    elif auction:
        data["procurement_stage"] = (
            f"Reverse auction · {auction_stage}" if auction_stage else
            "Reverse auction schedule published" if auction_schedule else "Reverse auction announced"
        )
    elif upcoming:
        data["procurement_stage"] = "Submission window published"
    elif global_listing and not active:
        data["procurement_stage"] = "GTE ongoing listing · independent legal review pending"
    elif expired:
        data["procurement_stage"] = "Submission closed"
    elif procurement == "open":
        data["procurement_stage"] = "Submission open"
    reasons = []
    buckets = ["excluded"] if excluded else ["discovered"]
    if not excluded:
        if not confirmed:
            reasons.append("Purchased equipment still needs document evidence.")
        if geography == "unverified":
            reasons.append("Delivery destination still needs confirmation.")
        elif outside:
            reasons.append("The documented delivery destinations are outside the six target regions.")
        elif confirmed and not data["verified_equipment_regions"]:
            reasons.append("The confirmed equipment still needs a matching target delivery destination.")
        if deadline == "unknown":
            reasons.append("Official submission deadline is unknown.")
            buckets.append("deadline_unknown")
        elif deadline == "date_only":
            reasons.append("The official deadline has a date without a published time.")
        elif deadline == "published_window":
            reasons.append("The official submission dates are published. The original and current amendments need verification.")
        elif deadline == "conflicting":
            reasons.append("Official deadline or procurement status evidence conflicts.")
        if listing_change_pending:
            reasons.append("Official listing details changed after the last status check.")
        if unresolved_amendment:
            reasons.append("A known linked amendment still needs verification.")
        if procurement == "unknown" and not (auction and auction_stage):
            reasons.append("Current procurement status has not been verified.")
            if data["deadline_date"] and data["deadline_date"] < today:
                reasons.append("The recorded date has passed. Check the current effective deadline and amendments.")
        elif procurement == "open" and not active and (
            not data["checked"] or data["checked"] < now - timedelta(days=7)
        ):
            reasons.append("The official status check needs refreshing.")
        if procurement in {"cancelled", "withdrawn"}:
            buckets.append("cancelled")
        elif expired:
            buckets.append("expired")
        elif upcoming:
            buckets.append("verified_upcoming" if verified_upcoming else "published_upcoming")
            if not verified_upcoming:
                buckets.append("awaiting_verification")
            reasons.append("The official submission window opens on a future date.")
        elif active:
            buckets.append("verified_active")
        else:
            buckets.append("awaiting_verification")
            if not auction and not outside and deadline != "conflicting" and (ongoing_listing or (
                procurement == "open" and data["deadline_date"] and data["deadline_date"] >= today
            )):
                buckets.append("likely_active")
    return Tender(
        **data, buckets=buckets, reported_deadline_date=listed, confirmed_relevant=confirmed,
        verification_reasons=reasons, equipment_verification=(
            "excluded" if excluded else "confirmed" if confirmed else "ambiguous"
        ), geography_verification=geography, deadline_verification=deadline,
    )


def read_overview(conn: Connection) -> Overview:
    counts = conn.execute(text("""
        SELECT count(*) AS active,
            count(*) FILTER (WHERE deadline <= now() + interval '24 hours') AS closing_24h,
            count(*) FILTER (WHERE deadline <= now() + interval '3 days') AS closing_3,
            count(*) FILTER (WHERE deadline <= now() + interval '7 days') AS closing_7,
            count(*) FILTER (WHERE deadline <= now() + interval '14 days') AS closing_14,
            (SELECT count(*) FROM tenders t WHERE review_state = 'review') AS review
        FROM active_tenders
    """)).mappings().one()
    categories = conn.execute(text("""
        SELECT c.key, c.label, count(DISTINCT a.id) AS active,
            count(DISTINCT t.id) FILTER (WHERE i.classification='confirmed') AS confirmed,
            count(DISTINCT t.id) FILTER (WHERE i.classification='review' AND t.review_state='review') AS candidates
        FROM categories c
        LEFT JOIN tender_items i ON i.category_key = c.key
        LEFT JOIN tenders t ON t.id=i.tender_id AND t.review_state<>'excluded'
        LEFT JOIN active_tenders a ON a.id = t.id AND EXISTS (
            SELECT FROM verified_equipment_destinations d WHERE d.tender_id=a.id AND d.category_key=c.key)
        GROUP BY c.key ORDER BY c.sort_order
    """)).mappings().all()
    regions = conn.execute(text("""
        SELECT r.key, r.label, count(DISTINCT a.id) AS active
        FROM regions r
        LEFT JOIN verified_equipment_destinations tr ON tr.region_key = r.key
        LEFT JOIN active_tenders a ON a.id = tr.tender_id
        GROUP BY r.key ORDER BY r.sort_order
    """)).mappings().all()
    sources = conn.execute(text("""
        SELECT s.key, s.name, r.label AS region, s.url, s.status, s.detail
        FROM sources s LEFT JOIN regions r ON r.key = s.region ORDER BY s.name
    """)).mappings().all()
    now = conn.scalar(text("SELECT now()"))
    rows = conn.execute(text("""
        WITH deadline_history AS (
            SELECT tender_id,deadline_date,deadline_time,checked_at,
                lag(deadline_date) OVER history AS previous_date,
                lag(deadline_time) OVER history AS previous_time
            FROM tender_verifications WHERE deadline_date IS NOT NULL
            WINDOW history AS (PARTITION BY tender_id ORDER BY id)
        ), extensions AS (
            SELECT tender_id FROM deadline_history
            WHERE checked_at >= now() - interval '7 days'
              AND (deadline_date > previous_date OR (deadline_date=previous_date AND deadline_time>previous_time))
            UNION
            SELECT tender_id FROM verification_evidence
            WHERE field='deadline_extended' AND observed_at >= now() - interval '7 days'
        )
        SELECT t.id AS key, coalesce(t.verified_reference,t.official_id) AS id, t.title, s.name AS source,
            t.published, t.deadline, t.deadline_date, t.url, t.buyer,
            w.opens_at AS submission_opens_at,w.closes_at AS submission_closes_at,
            w.observed_at AS submission_window_checked_at,w.source_url AS submission_window_url,
            u.id IS NOT NULL AS is_verified_upcoming,
            t.consignee AS institution, t.verification_at AS checked,
            (SELECT authority.id FROM verification_evidence mirror
                JOIN tender_documents original ON original.tender_id=mirror.tender_id
                    AND original.digest=mirror.document_hash AND original.provenance='official_retrieval'
                JOIN tenders authority ON authority.verified_reference=mirror.value AND authority.id<>t.id
                WHERE mirror.tender_id=t.id AND mirror.field='duplicate_reference'
                    AND mirror.value=upper(t.official_id) AND t.verified_reference IS NULL
                    AND authority.review_state<>'excluded' AND authority.source_key<>'aiims-jammu'
                ORDER BY mirror.id DESC LIMIT 1) AS review_under,
            t.review_state,
            t.procurement_status, t.deadline_verified,
            (SELECT e.value FROM verification_evidence e WHERE e.tender_id=t.id AND e.field='ra_evaluation_stage'
                AND e.observed_at>=now()-interval '7 days' ORDER BY e.id DESC LIMIT 1) AS auction_stage,
            EXISTS(SELECT FROM verification_evidence e WHERE e.tender_id=t.id AND e.field='ra_scheduled_start') AS auction_schedule,
            EXISTS(SELECT FROM verification_evidence e WHERE e.tender_id=t.id AND e.field='gte_listing_status'
                AND e.observed_at>=now()-interval '7 days') AS global_listing,
            (SELECT e.value FROM verification_evidence e WHERE e.tender_id=t.id AND e.field='gte_listed_end'
                ORDER BY e.observed_at DESC,e.id DESC LIMIT 1) AS gte_reported_closing,
            t.auto_verification_conflict AS date_conflict, a.id IS NOT NULL AS is_active,
            EXISTS (SELECT FROM pending_tender_legal_review c WHERE c.tender_id=t.id AND c.kind='listing_change')
                AS listing_change_pending,
            coalesce(a.deadline <= now() + interval '3 days',false) AS closing_3,
            coalesce(a.deadline <= now() + interval '24 hours',false) AS closing_24h,
            coalesce(a.deadline <= now() + interval '7 days',false) AS closing_7,
            coalesce(a.deadline <= now() + interval '14 days',false) AS closing_14,
            t.first_seen >= now() - interval '7 days' AS recently_discovered,
            (SELECT max(p.completed_at) FROM scan_pages p
             WHERE p.source_key='gem' AND p.status='completed'
                AND p.url='https://bidplus.gem.gov.in/all-bids'
                AND p.completed_at>=now()-interval '3 days' AND p.tender_ids @> ARRAY[t.id::text])
                AS last_gem_sighting,
            x.tender_id IS NOT NULL AS recently_extended,
            EXISTS(SELECT FROM pending_tender_legal_review a WHERE a.tender_id=t.id AND a.kind='amendment')
                AS unresolved_amendment,
            (NOT EXISTS(SELECT FROM current_tender_regions r WHERE r.tender_id=t.id) AND EXISTS (
                SELECT FROM current_delivery_evidence e WHERE e.tender_id=t.id AND e.outside AND NOT e.unresolved))
                AS outside_target,
            ARRAY(SELECT tr.region_key FROM current_tender_regions tr WHERE tr.tender_id=t.id) AS region_keys,
            coalesce((SELECT jsonb_object_agg(category_key,region_keys) FROM (
                SELECT category_key,array_agg(region_key ORDER BY region_key) AS region_keys
                FROM verified_equipment_destinations d WHERE d.tender_id=t.id GROUP BY category_key
            ) matched), '{}'::jsonb) AS verified_equipment_regions,
            ARRAY(SELECT DISTINCT category_key FROM tender_items i WHERE i.tender_id=t.id
                  AND i.classification='confirmed' AND category_key IS NOT NULL) AS confirmed_category_keys,
            ARRAY(SELECT DISTINCT category_key FROM tender_items i WHERE i.tender_id=t.id
                  AND i.classification='review' AND t.review_state='review'
                  AND category_key IS NOT NULL) AS candidate_category_keys,
            (SELECT CASE WHEN count(*)=count(quantity) AND (count(*)=1 OR (
                 count(*)=count(nullif(btrim(quantity_unit),'')) AND count(DISTINCT lower(btrim(quantity_unit)))=1
             )) THEN sum(quantity) END
             FROM tender_items i WHERE i.tender_id=t.id AND i.classification='confirmed') AS quantity,
            COALESCE((SELECT jsonb_agg(jsonb_build_object('payload',s2.payload,'source',s2.source_key,'listing_url',s2.listing_url,
                      'observed_at',s2.observed_at) ORDER BY s2.observed_at DESC,s2.id DESC)
              FROM (SELECT id,payload,source_key,listing_url,coalesce(reappeared_at,observed_at) AS observed_at FROM source_observations
                    WHERE tender_id=t.id AND (payload ? 'listed_closing' OR payload ? 'listed_end_date'
                          OR payload ? 'listed_extension_date') ORDER BY observed_at DESC,id DESC LIMIT 6) s2),
                '[]'::jsonb) AS listing_evidence,
            (SELECT string_agg(r.label, ', ' ORDER BY r.sort_order)
             FROM current_tender_regions tr JOIN regions r ON r.key = tr.region_key
             WHERE tr.tender_id = t.id) AS region,
            (SELECT string_agg(c.label, ', ' ORDER BY c.sort_order) FROM categories c
             WHERE EXISTS (SELECT FROM tender_items i WHERE i.tender_id = t.id
                 AND i.category_key = c.key AND (
                    i.classification = 'confirmed' OR (t.review_state = 'review' AND i.classification = 'review')
                 ))) AS category,
            CASE
                WHEN t.review_state = 'excluded' THEN 'excluded'
                WHEN t.review_state = 'review' THEN 'review'
                WHEN t.procurement_status IN ('closed','cancelled','withdrawn') THEN t.procurement_status
                WHEN t.procurement_status='open' AND t.deadline_verified AND t.deadline <= now() THEN 'closed'
                WHEN a.id IS NOT NULL THEN 'active'
                ELSE 'unverified'
            END AS status,
            (t.verified_reference IS NULL AND (
                t.official_id ~ '^[0-9a-f]{16}$' OR lower(t.official_id) LIKE '%.pdf'
                OR t.official_id LIKE 'listing:%'
             )) AS listing_reference_only,
            (t.identity_namespace LIKE t.source_key || ':%'
             OR t.identity_namespace LIKE 'gem:issuer-id:%') AS synthesized_title
        FROM tenders t JOIN sources s ON s.key = t.source_key
        LEFT JOIN active_tenders a ON a.id = t.id
        LEFT JOIN current_submission_windows w ON w.tender_id=t.id
        LEFT JOIN upcoming_tenders u ON u.id=t.id
        LEFT JOIN extensions x ON x.tender_id=t.id
        ORDER BY t.deadline ASC NULLS LAST, t.title, t.id
    """)).mappings().all()
    tenders = [describe_tender(row, now) for row in rows]
    bucket_counts = Counter(key for item in tenders for key in item.buckets)
    coverage = conn.execute(text("""
        WITH latest AS (
            SELECT DISTINCT ON (source_key) source_key, scan_id
            FROM scan_pages JOIN scans ON scans.id=scan_pages.scan_id
            ORDER BY source_key, started_at DESC, scan_id DESC
        ), deadline_history AS (
            SELECT tender_id,deadline_date,deadline_time,checked_at,
                lag(deadline_date) OVER history AS previous_date,
                lag(deadline_time) OVER history AS previous_time
            FROM tender_verifications WHERE deadline_date IS NOT NULL
            WINDOW history AS (PARTITION BY tender_id ORDER BY id)
        ), extensions AS (
            SELECT h.tender_id FROM deadline_history h
            WHERE h.checked_at >= now() - interval '7 days'
              AND (h.deadline_date>previous_date OR (h.deadline_date=previous_date AND deadline_time>previous_time))
            UNION
            SELECT tender_id FROM verification_evidence
            WHERE field='deadline_extended' AND observed_at >= now() - interval '7 days'
        )
        SELECT (SELECT count(DISTINCT source_key) FROM source_observations) AS observed_sources,
            (SELECT count(DISTINCT p.source_key) FROM scan_pages p JOIN latest l USING (source_key, scan_id)
             WHERE p.status='failed') AS source_failures,
            (SELECT count(*) FROM scan_assistance WHERE status IN ('open','deferred')) AS captcha_required,
            (SELECT count(*) FROM tenders t WHERE review_state <> 'excluded'
                AND first_seen >= now() - interval '7 days') AS newly_discovered,
            (SELECT count(*) FROM extensions x JOIN tenders t ON t.id=x.tender_id
                WHERE t.review_state<>'excluded')
                AS recently_extended,
            (SELECT max(finished_at) FROM scans WHERE status='completed') AS last_successful_scan,
            (SELECT max(verification_at) FROM active_tenders) AS last_official_verification,
            coalesce((SELECT frequency FROM local_scan_schedule WHERE id),'off') AS scan_schedule
    """)).mappings().one()
    review_count = sum((row.status == "review" or row.material_review) and not row.review_under for row in tenders)
    return Overview.model_validate(dict(counts={**counts, "review": review_count}, categories=categories, regions=regions,
                                        sources=sources, tenders=tenders, coverage={**coverage,
                                            "material_review":sum(row.material_review for row in tenders)},
                                        buckets={key: bucket_counts[key] for key in REGISTER_BUCKETS},
                                        confirmed_relevant=sum(row.confirmed_relevant for row in tenders)))
