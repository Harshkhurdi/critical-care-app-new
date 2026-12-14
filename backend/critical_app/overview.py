from collections import Counter
from datetime import date, datetime, timedelta
import re
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from critical_app.auto_verify_sources import AUTOMATIC_SOURCES
from critical_app.bid_pipeline import CHECKLIST_KEYS, VALID_PIPELINE_STAGE_FILTERS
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


class TenderDimensions(BaseModel):
    equipment: str
    geography: str
    lifecycle: str
    workflow: str
    legal: str


class TenderPipelineSummary(BaseModel):
    pipeline_stage: str = "none"
    emd_amount_inr: float | None = None
    emd_exempt: bool = False
    pre_bid_meeting_at: datetime | None = None
    assigned_owner: str | None = None
    estimated_value_inr: float | None = None
    quoted_value_inr: float | None = None
    checklist_done: int = 0
    checklist_total: int = len(CHECKLIST_KEYS)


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
    primary_disposition: str
    dimensions: TenderDimensions
    secondary_badges: list[str]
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
    confirmed_equipment: bool
    target_region_confirmed: bool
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
    watchlist_buyer: str | None = None
    disposition_explanation: str = ""
    pipeline: TenderPipelineSummary = Field(default_factory=TenderPipelineSummary)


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
    disposition_counts: dict[str, int]
    confirmed_relevant: int
    confirmed_equipment: int
    target_region_confirmed: int


class OverviewSummary(Overview):
    tenders: list[Tender] = []
    tenders_omitted: bool = True
    total_tenders: int = 0


class TenderPage(BaseModel):
    items: list[Tender]
    total: int
    page: int
    page_size: int
    pages: int


IST = ZoneInfo("Asia/Kolkata")
PRIMARY_DISPOSITIONS = (
    "verified_active",
    "verified_upcoming",
    "published_upcoming",
    "likely_active",
    "cancelled",
    "expired",
    "reverse_auction",
    "outside_target",
    "non_qualifying",
    "human_review",
    "buyer_clarification",
    "external_blocked",
    "awaiting_verification",
)
REGISTER_BUCKETS = (
    "discovered",
    *PRIMARY_DISPOSITIONS,
    "excluded",
    "deadline_unknown",
    "recently_discovered",
)
TENDER_STATUS_VALUES = (
    "active",
    "review",
    "unverified",
    "closed",
    "cancelled",
    "withdrawn",
    "excluded",
)
VALID_TENDER_STATUS_FILTERS: frozenset[str] = frozenset((
    "all",
    *TENDER_STATUS_VALUES,
    *REGISTER_BUCKETS,
))
VALID_TENDER_SCOPES: frozenset[str] = frozenset((
    "confirmed",
    "target_confirmed",
    "watchlist",
    "recently_discovered",
    "recently_extended",
    "material_review",
    "closing_24h",
    "closing_3",
    "closing_7",
    "closing_14",
))
CATEGORY_ALIASES: dict[str, str] = {
    "ventilators": "VENTILATORS",
    "defibrillators": "DEFIBRILLATORS",
    "patient_monitors": "PATIENT_MONITORS",
    "multiparameter patient monitors": "PATIENT_MONITORS",
    "c_arm": "C_ARM",
    "c_arms": "C_ARM",
    "c-arm imaging systems": "C_ARM",
    "infusion_pumps": "INFUSION_PUMPS",
    "pumps": "INFUSION_PUMPS",
    "syringe and infusion pumps": "INFUSION_PUMPS",
}
SQL_PAGING_STATUSES: frozenset[str] = frozenset((
    "all",
    "discovered",
    "excluded",
    "active",
    "verified_active",
    "recently_discovered",
))
HUMAN_REVIEW_CODES = frozenset({
    "MATERIAL_AMENDMENT_REVIEW",
    "AMENDMENT_REVIEW",
    "FIELD_CONFLICT",
    "IDENTITY_MISMATCH",
    "IDENTITY_UNCONFIRMED",
    "DUPLICATE_REFERENCE",
    "TERMINAL_STATUS_UNRESOLVED",
    "EXTRACTION_FAILED",
})
EXTERNAL_BLOCK_CODES = frozenset({
    "CAPTCHA_REQUIRED",
    "AUTH_REQUIRED",
    "ACCESS_DENIED",
    "ROBOTS_DISALLOWED",
    "ROBOTS_UNVERIFIED",
    "REDIRECT_DISALLOWED",
    "INSTITUTION_EXCLUDED",
    "EXCLUDED",
    "UNSUPPORTED_ROUTE",
})
DISABLED_OR_MANUAL_SOURCE_STATUSES = frozenset({
    "manual_only",
    "permission_required",
    "temporarily_unavailable",
    "user_disabled",
})
RA_URL_PATTERN = re.compile(
    r"^https://bidplus\.gem\.gov\.in/(?:showradocumentPdf|showdirectradocumentPdf)/"
)

# Canonical target-region and national institutional buyers with search aliases.
# Used strictly for search alias expansion and watchlist visibility (never weakens
# equipment, delivery geography, or legal verification gates).
INSTITUTION_WATCHLIST: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    # Punjab
    ("PHSC Punjab", "punjab", ("phsc", "punjab health systems corporation")),
    ("AIIMS Bathinda", "punjab", ("aiims bathinda", "all india institute of medical sciences bathinda")),
    ("AIMS Mohali", "punjab", ("aims mohali", "ambedkar state institute of medical sciences", "b. r. ambedkar state institute")),
    ("PILBS Mohali", "punjab", ("pilbs", "punjab institute of liver and biliary sciences")),
    ("GMC Patiala", "punjab", ("gmc patiala", "government medical college patiala", "rajindra hospital")),
    ("GMC Amritsar", "punjab", ("gmc amritsar", "government medical college amritsar", "guru nanak dev hospital", "gndh")),
    ("BFUHS / GGSMCH Faridkot", "punjab", ("bfuhs", "ggsmch", "baba farid university of health sciences", "guru gobind singh medical college")),
    ("HBCH Mullanpur / Sangrur", "punjab", ("hbch", "homi bhabha cancer hospital", "mullanpur", "sangrur cancer")),
    ("PGIMER Sangrur", "punjab", ("pgimer sangrur", "pgi satellite centre sangrur")),
    ("ESIC Ludhiana", "punjab", ("esic ludhiana", "esic model hospital ludhiana")),
    ("BBMB Nangal", "punjab", ("bbmb", "bhakra beas management board")),
    # Chandigarh UT
    ("PGIMER Chandigarh", "chandigarh", ("pgimer", "pgi chandigarh", "postgraduate institute of medical education and research")),
    ("GMCH-32 Chandigarh", "chandigarh", ("gmch-32", "gmch 32", "gmch chandigarh", "government medical college and hospital sector 32")),
    ("GMSH-16 Chandigarh", "chandigarh", ("gmsh-16", "gmsh 16", "multi specialty hospital sector 16")),
    # Haryana
    ("HMSCL Haryana", "haryana", ("hmscl", "haryana medical services corporation")),
    ("PGIMS Rohtak / UHSR", "haryana", ("pgims", "pgims rohtak", "uhsr", "pandit bhagwat dayal sharma", "university of health sciences rohtak")),
    ("MAMC Agroha", "haryana", ("mamc agroha", "maharaja agrasen medical college agroha")),
    ("KCGMC Karnal", "haryana", ("kcgmc", "kalpana chawla government medical college")),
    ("BPS GMC Khanpur", "haryana", ("bps gmc", "bhagat phool singh government medical college", "khanpur kalan")),
    ("NCI AIIMS Jhajjar", "haryana", ("nci jhajjar", "aiims jhajjar", "national cancer institute jhajjar")),
    ("ESIC Faridabad / Gurugram", "haryana", ("esic faridabad", "esic gurugram", "esic manesar", "esic medical college faridabad")),
    ("SHKM GMC Nalhar", "haryana", ("shkm", "shaheed hasan khan mewati", "gmc mewat", "nalhar")),
    # Himachal Pradesh
    ("HPMSCL Himachal", "himachal-pradesh", ("hpmscl", "himachal pradesh medical services corporation")),
    ("AIIMS Bilaspur", "himachal-pradesh", ("aiims bilaspur", "all india institute of medical sciences bilaspur")),
    ("IGMC Shimla", "himachal-pradesh", ("igmc", "igmc shimla", "indira gandhi medical college shimla")),
    ("AIMSS Chamiana", "himachal-pradesh", ("aimss", "chamiana", "atal institute of medical super specialities")),
    ("RPGMC Tanda", "himachal-pradesh", ("rpgmc", "tanda", "rajendra prasad government medical college")),
    ("SLBSGMCH Nerchowk", "himachal-pradesh", ("slbsgmch", "slbsgmc", "nerchowk", "lal bahadur shastri government medical college")),
    ("GMC Chamba", "himachal-pradesh", ("gmc chamba", "gmcc", "jawahar lal nehru government medical college chamba")),
    ("GMC Hamirpur", "himachal-pradesh", ("gmc hamirpur", "radhakrishnan government medical college")),
    ("GMC Nahan", "himachal-pradesh", ("gmc nahan", "ysp gmc", "y.s. parmar government medical college")),
    # Jammu & Kashmir
    ("JKMSCL", "jammu-and-kashmir", ("jkmscl", "jammu and kashmir medical supplies corporation")),
    ("SKIMS Soura", "jammu-and-kashmir", ("skims", "skims soura", "sher-i-kashmir institute of medical sciences")),
    ("AIIMS Vijaypur Jammu", "jammu-and-kashmir", ("aiims vijaypur", "aiims jammu", "all india institute of medical sciences vijaypur", "all india institute of medical sciences jammu")),
    ("GMC Jammu", "jammu-and-kashmir", ("gmc jammu", "government medical college jammu")),
    ("GMC Srinagar", "jammu-and-kashmir", ("gmc srinagar", "government medical college srinagar")),
    # Uttarakhand
    ("AIIMS Rishikesh", "uttarakhand", ("aiims rishikesh", "all india institute of medical sciences rishikesh")),
    ("AIIMS Kichha", "uttarakhand", ("aiims kichha", "satellite centre kichha", "kichha", "udham singh nagar")),
    ("GDMC Dehradun", "uttarakhand", ("gdmc", "gdmc dehradun", "government doon medical college")),
    ("GMC Haldwani", "uttarakhand", ("gmc haldwani", "government medical college haldwani")),
    ("GMC Srinagar Garhwal", "uttarakhand", ("vcsggmc", "veer chandra singh garhwali", "gmc srinagar garhwal")),
    ("NHM Uttarakhand", "uttarakhand", ("nhm uttarakhand", "national health mission uttarakhand")),
    # National procurement agencies
    ("HLL Lifecare", "national", ("hll", "hll lifecare")),
    ("HITES", "national", ("hites", "hll infra tech services")),
    ("Tata Memorial Centre", "national", ("tmc", "tata memorial centre", "tata memorial hospital")),
    ("ESIC", "national", ("esic", "employees state insurance corporation")),
    ("AFMS / Defence", "national", ("afms", "armed forces medical services", "command hospital", "military hospital")),
    ("Indian Railways / IREPS", "national", ("ireps", "indian railways", "northern railway hospital")),
)

_ALIAS_BOUNDARY_CACHE: dict[str, re.Pattern[str]] = {}


def _alias_pattern(alias: str) -> re.Pattern[str]:
    compiled = _ALIAS_BOUNDARY_CACHE.get(alias)
    if compiled is None:
        compiled = re.compile(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", re.IGNORECASE)
        _ALIAS_BOUNDARY_CACHE[alias] = compiled
    return compiled


def match_watchlist_institution(*texts: str | None) -> str | None:
    combined = " ".join(part.strip() for part in texts if isinstance(part, str) and part.strip())
    if not combined:
        return None
    try:
        from critical_app import buyer_watchlist as _bw  # type: ignore[import-not-found]
        matcher = getattr(_bw, "match_watchlist_buyer", None)
        if callable(matcher):
            match = matcher(combined)
            if isinstance(match, dict):
                label = match.get("canonical_name") or match.get("name") or match.get("buyer")
                if isinstance(label, str) and label.strip():
                    return label.strip()
            elif isinstance(match, str) and match.strip():
                return match.strip()
    except ImportError:
        pass
    for canonical, _region, aliases in INSTITUTION_WATCHLIST:
        for alias in aliases:
            if _alias_pattern(alias).search(combined):
                return canonical
    return None


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _watchlist_alias_groups() -> list[tuple[str, tuple[str, ...]]]:
    groups: list[tuple[str, tuple[str, ...]]] = []
    try:
        from critical_app import buyer_watchlist as _bw  # type: ignore[import-not-found]
        buyers = getattr(_bw, "WATCHLIST_BUYERS", None)
        if buyers:
            for buyer in buyers:
                forms = tuple(dict.fromkeys(
                    form.strip().lower()
                    for form in (
                        getattr(buyer, "canonical_name", ""),
                        getattr(buyer, "official_name", ""),
                        getattr(buyer, "short_name", ""),
                        *(getattr(buyer, "aliases", ()) or ()),
                    )
                    if isinstance(form, str) and len(form.strip()) >= 3
                ))
                if forms:
                    groups.append((getattr(buyer, "canonical_name", forms[0]), forms))
    except ImportError:
        pass
    for canonical, _region, aliases in INSTITUTION_WATCHLIST:
        forms = tuple(dict.fromkeys(
            form.strip().lower()
            for form in (canonical, *aliases)
            if len(form.strip()) >= 3
        ))
        if forms:
            groups.append((canonical, forms))
    return groups


def expand_search_aliases(query: str) -> tuple[list[str], list[str]]:
    """Return (alias_like_patterns, remaining_term_patterns) when query references a known institution alias."""
    normalized = re.sub(r"\s+", " ", query.strip()).lower()
    if not normalized:
        return [], []
    matched_aliases: list[str] = []
    remaining = normalized
    for _canonical, all_forms in _watchlist_alias_groups():
        hit = next((form for form in sorted(all_forms, key=len, reverse=True) if _alias_pattern(form).search(remaining)), None)
        if hit:
            for form in all_forms:
                if len(form) >= 3:
                    matched_aliases.append(f"%{_escape_like(form)}%")
            remaining = _alias_pattern(hit).sub(" ", remaining)
            break
    extra_terms = [
        f"%{_escape_like(tok)}%"
        for tok in re.split(r"\s+", remaining.strip())
        if len(tok) >= 2
    ]
    return list(dict.fromkeys(matched_aliases)), list(dict.fromkeys(extra_terms))


def build_disposition_explanation(
    primary_disposition: str,
    *,
    source_disabled: bool = False,
) -> str:
    if primary_disposition == "verified_active":
        return "Included as Verified Active: confirmed qualifying critical-care equipment, verified target-region delivery, and fresh official open status."
    if primary_disposition == "verified_upcoming":
        return "Included as Verified Upcoming: confirmed qualifying equipment and target-region delivery for a published future submission window."
    if primary_disposition == "published_upcoming":
        return "Published future submission window recorded; official document and amendment verification remain pending."
    if primary_disposition == "likely_active":
        return "Likely Active from current official listing evidence; full equipment, delivery, or legal verification is still pending."
    if primary_disposition == "cancelled":
        return "Excluded from active opportunities: official notice confirms this procurement was cancelled or withdrawn."
    if primary_disposition == "expired":
        return "Closed: the verified or recorded official submission deadline has passed."
    if primary_disposition == "reverse_auction":
        return "Reverse auction stage: bid-to-RA progression and supplier eligibility require separate verification."
    if primary_disposition == "outside_target":
        return "Excluded from target scope: official consignee delivery evidence is outside the six target regions."
    if primary_disposition == "non_qualifying":
        return "Excluded from equipment scope: complete official BOQ and bid original established no qualifying critical-care equipment."
    if primary_disposition == "human_review":
        return "Held for human review: conflicting official dates, unresolved amendments, or ambiguous evidence require operator inspection."
    if primary_disposition == "buyer_clarification":
        return "Held for buyer clarification: published superseding terms or corrigendum conflicts await clarification from the buyer."
    if primary_disposition == "external_blocked":
        if source_disabled:
            return "Blocked by policy: source connector is disabled by user policy; automatic verification is paused."
        return "Blocked by external portal access: CAPTCHA, authentication, robots policy, or manual-only route prevents automatic retrieval."
    if primary_disposition == "excluded":
        return "Excluded from active tracking by operator review decision."
    return "Awaiting verification: official document, equipment, delivery region, or status checks are not yet complete."


def search_tenders_rich(conn: Connection, query: str, *, limit: int = 500) -> list[UUID]:
    """Search across exact IDs (ranked first), titles, buyers, institution aliases, equipment, BOQs, and documents."""
    cleaned = query.strip()
    if not cleaned:
        return []
    like_q = f"%{_escape_like(cleaned)}%"
    tokens = [tok for tok in re.split(r"\s+", cleaned) if tok]
    term_patterns = [f"%{_escape_like(tok)}%" for tok in tokens]
    alias_patterns, extra_term_patterns = expand_search_aliases(cleaned)

    conn.exec_driver_sql("SET LOCAL pg_trgm.similarity_threshold = 0.45")
    return list(conn.execute(text(r"""
        WITH corpus AS (
            SELECT
                t.id,
                t.title,
                t.buyer,
                t.consignee,
                t.deadline,
                (
                    lower(coalesce(t.verified_reference, '')) = lower(:q)
                    OR lower(t.official_id) = lower(:q)
                ) AS exact_id_match,
                (
                    lower(coalesce(t.verified_reference, '')) LIKE lower(:like_q) ESCAPE '\'
                    OR lower(t.official_id) LIKE lower(:like_q) ESCAPE '\'
                ) AS partial_id_match,
                (
                    coalesce(t.title, '') || ' ' ||
                    coalesce(t.official_id, '') || ' ' ||
                    coalesce(t.verified_reference, '') || ' ' ||
                    coalesce(t.buyer, '') || ' ' ||
                    coalesce(t.consignee, '') || ' ' ||
                    coalesce(s.name, '') || ' ' ||
                    coalesce(s.key, '') || ' ' ||
                    coalesce((
                        SELECT string_agg(r.label, ' ')
                        FROM current_tender_regions tr JOIN regions r ON r.key = tr.region_key
                        WHERE tr.tender_id = t.id
                    ), '') || ' ' ||
                    coalesce((
                        SELECT string_agg(
                            coalesce(i.description, '') || ' ' || coalesce(i.evidence, '') || ' ' || coalesce(c.label, ''),
                            ' '
                        )
                        FROM tender_items i LEFT JOIN categories c ON c.key = i.category_key
                        WHERE i.tender_id = t.id
                    ), '')
                ) AS core_text,
                (
                    coalesce((
                        SELECT string_agg(coalesce(e.value, '') || ' ' || coalesce(e.excerpt, ''), ' ')
                        FROM verification_evidence e
                        WHERE e.tender_id = t.id
                    ), '') || ' ' ||
                    coalesce((
                        SELECT string_agg(coalesce(d.filename, '') || ' ' || coalesce(f.findings::text, ''), ' ')
                        FROM tender_documents d JOIN document_files f ON f.digest = d.digest
                        WHERE d.tender_id = t.id
                    ), '') || ' ' ||
                    coalesce((
                        SELECT string_agg(coalesce(a.detail, '') || ' ' || coalesce(f.findings::text, ''), ' ')
                        FROM tender_documents d
                        JOIN attachment_parents ap ON ap.parent_document_id = d.id
                        JOIN attachment_inspections a ON a.id = ap.attachment_id
                        LEFT JOIN document_files f ON f.digest = a.digest
                        WHERE d.tender_id = t.id
                    ), '') || ' ' ||
                    coalesce((
                        SELECT string_agg(o.payload::text, ' ')
                        FROM source_observations o
                        WHERE o.tender_id = t.id
                    ), '')
                ) AS doc_text
            FROM tenders t
            JOIN sources s ON s.key = t.source_key
        )
        SELECT id
        FROM corpus
        WHERE
            exact_id_match
            OR partial_id_match
            OR title OPERATOR(public.%) :q
            OR coalesce(buyer, '') OPERATOR(public.%) :q
            OR coalesce(consignee, '') OPERATOR(public.%) :q
            OR to_tsvector('simple', core_text) @@ websearch_to_tsquery('simple', :q)
            OR (
                coalesce(array_length(CAST(:term_patterns AS text[]), 1), 0) > 0
                AND NOT EXISTS (
                    SELECT 1 FROM unnest(CAST(:term_patterns AS text[])) AS req(pat)
                    WHERE NOT ((core_text || ' ' || doc_text) ILIKE req.pat ESCAPE '\')
                )
            )
            OR (
                coalesce(array_length(CAST(:alias_patterns AS text[]), 1), 0) > 0
                AND EXISTS (
                    SELECT 1 FROM unnest(CAST(:alias_patterns AS text[])) AS al(pat)
                    WHERE (core_text || ' ' || doc_text) ILIKE al.pat ESCAPE '\'
                )
                AND NOT EXISTS (
                    SELECT 1 FROM unnest(CAST(:extra_term_patterns AS text[])) AS req(pat)
                    WHERE NOT ((core_text || ' ' || doc_text) ILIKE req.pat ESCAPE '\')
                )
            )
        ORDER BY
            exact_id_match DESC,
            partial_id_match DESC,
            (
                CASE WHEN to_tsvector('simple', core_text) @@ websearch_to_tsquery('simple', :q) THEN 40 ELSE 0 END
                + CASE WHEN core_text ILIKE :like_q ESCAPE '\' THEN 30 ELSE 0 END
                + CASE WHEN title OPERATOR(public.%) :q THEN 20 ELSE 0 END
                + CASE WHEN doc_text ILIKE :like_q ESCAPE '\' THEN 10 ELSE 0 END
            ) DESC,
            deadline ASC NULLS LAST,
            title ASC,
            id ASC
        LIMIT :limit
    """), {
        "q": cleaned,
        "like_q": like_q,
        "term_patterns": term_patterns,
        "alias_patterns": alias_patterns,
        "extra_term_patterns": extra_term_patterns,
        "limit": limit,
    }).scalars())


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
    source_key = data.pop("source_key", None)
    source_status = data.pop("source_status", None)
    auction_stage = data.pop("auction_stage", None)
    auction_schedule = data.pop("auction_schedule", False)
    global_listing = data.pop("global_listing", False)
    has_superseding_buyer_terms = bool(data.pop("has_superseding_buyer_terms", False))
    has_buyer_clarification_evidence = bool(data.pop("has_buyer_clarification_evidence", False))
    has_published_material_amendment = bool(data.pop("has_published_material_amendment", False))
    has_official_document = bool(data.pop("has_official_document", False))
    has_active_job = bool(data.pop("has_active_job", False))
    latest_job_state = data.pop("latest_job_state", None)
    latest_job_code = data.pop("latest_job_code", None)
    host_blocked = bool(data.pop("host_blocked", False))
    has_automatic_source = bool(data.pop("has_automatic_source", True))
    bt_pipeline_stage = data.pop("bt_pipeline_stage", None) or "none"
    bt_emd_amount_inr = data.pop("bt_emd_amount_inr", None)
    bt_emd_exempt = bool(data.pop("bt_emd_exempt", False))
    bt_pre_bid_meeting_at = data.pop("bt_pre_bid_meeting_at", None)
    bt_assigned_owner = data.pop("bt_assigned_owner", None)
    bt_estimated_value_inr = data.pop("bt_estimated_value_inr", None)
    bt_quoted_value_inr = data.pop("bt_quoted_value_inr", None)
    bt_checklist_json = data.pop("bt_checklist_json", None)
    if not isinstance(bt_checklist_json, dict):
        bt_checklist_json = {}
    pipeline_summary = TenderPipelineSummary(
        pipeline_stage=bt_pipeline_stage,
        emd_amount_inr=float(bt_emd_amount_inr) if bt_emd_amount_inr is not None else None,
        emd_exempt=bt_emd_exempt,
        pre_bid_meeting_at=bt_pre_bid_meeting_at,
        assigned_owner=bt_assigned_owner,
        estimated_value_inr=float(bt_estimated_value_inr) if bt_estimated_value_inr is not None else None,
        quoted_value_inr=float(bt_quoted_value_inr) if bt_quoted_value_inr is not None else None,
        checklist_done=sum(1 for key in CHECKLIST_KEYS if bool(bt_checklist_json.get(key, False))),
        checklist_total=len(CHECKLIST_KEYS),
    )
    auction = (
        (data["id"].upper().startswith("GEM/") and "/R/" in data["id"].upper())
        or bool(data.get("url") and RA_URL_PATTERN.match(data["url"]))
    )
    active = data.pop("is_active")
    verified_upcoming = data.pop("is_verified_upcoming", False)
    opens_at = data.get("submission_opens_at")
    upcoming = opens_at is not None and opens_at > now
    confirmed = bool(data["confirmed_category_keys"]) and not excluded
    outside = data.pop("outside_target")
    geography = "verified" if data["region_keys"] else "outside_target" if outside else "unverified"
    target_region_confirmed = confirmed and geography == "verified"
    unresolved_amendment = data.pop("unresolved_amendment")
    gte_conflict = gte_deadline_conflicts(data.get("gte_reported_closing"), data["deadline"], data["deadline_date"])
    data["material_review"] = (unresolved_amendment or gte_conflict) and not excluded
    listing_change_pending = data.pop("listing_change_pending")
    non_qualifying_boq = (
        bool(data.pop("non_qualifying_boq", False))
        and not confirmed
        and not unresolved_amendment
        and not listing_change_pending
    )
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

    not_past_deadline = (
        (deadline == "exact" and data["deadline"] is not None and data["deadline"] > now)
        or (data["deadline_date"] is not None and data["deadline_date"] >= today)
        or data["deadline_date"] is None
    )
    past_deadline_unverified = (
        procurement == "unknown"
        and not expired
        and not upcoming
        and data["deadline_date"] is not None
        and data["deadline_date"] < today
    )
    buyer_clarification = (
        has_buyer_clarification_evidence
        or latest_job_code == "BUYER_CLARIFICATION"
        or (has_superseding_buyer_terms and unresolved_amendment and not_past_deadline)
    )
    source_disabled = source_status == "disabled"
    if source_disabled:
        active = False
    portal_blocked = (
        source_disabled
        or (
            not has_active_job
            and (
                host_blocked
                or latest_job_state == "blocked"
                or latest_job_code in EXTERNAL_BLOCK_CODES
                or (source_status in DISABLED_OR_MANUAL_SOURCE_STATUSES and not has_automatic_source)
            )
        )
    )
    strict_human_review = (
        deadline == "conflicting"
        or (
            unresolved_amendment
            and (
                procurement != "open"
                or has_published_material_amendment
                or latest_job_code in HUMAN_REVIEW_CODES
            )
        )
        or (not has_active_job and latest_job_code in HUMAN_REVIEW_CODES)
    )
    likely_active = (
        not auction
        and not outside
        and not non_qualifying_boq
        and not buyer_clarification
        and not strict_human_review
        and not portal_blocked
        and deadline != "conflicting"
        and (
            ongoing_listing
            or (procurement == "open" and data["deadline_date"] and data["deadline_date"] >= today)
        )
    )

    reasons = []
    secondary_badges = []
    if excluded:
        primary_disposition = "excluded"
        buckets = ["excluded"]
        dimensions = TenderDimensions(
            equipment="excluded",
            geography="excluded",
            lifecycle="excluded",
            workflow="excluded",
            legal="excluded",
        )
    else:
        if not confirmed:
            reasons.append(
                "Complete official BOQ and bid original established no qualifying critical-care equipment."
                if non_qualifying_boq
                else "Purchased equipment still needs document evidence."
            )
        if geography == "unverified":
            reasons.append("Delivery destination still needs confirmation.")
        elif outside:
            reasons.append("The documented delivery destinations are outside the six target regions.")
        elif confirmed and not data["verified_equipment_regions"]:
            reasons.append("The confirmed equipment still needs a matching target delivery destination.")
        if deadline == "unknown":
            reasons.append("Official submission deadline is unknown.")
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
        if buyer_clarification:
            reasons.append("Published superseding terms or official notice conflicts await buyer clarification.")
        if source_disabled:
            reasons.append("Source connector is disabled by user policy; automatic verification is paused.")
        elif portal_blocked and not (procurement in {"cancelled", "withdrawn"} or expired or active or outside or non_qualifying_boq or auction):
            reasons.append("Official portal access is currently blocked or requires manual verification.")
        if procurement == "unknown" and not (auction and auction_stage):
            reasons.append("Current procurement status has not been verified.")
            if data["deadline_date"] and data["deadline_date"] < today:
                reasons.append("The recorded date has passed. Check the current effective deadline and amendments.")
        elif procurement == "open" and not active and (
            not data["checked"] or data["checked"] < now - timedelta(days=7)
        ):
            reasons.append("The official status check needs refreshing.")
        if upcoming:
            reasons.append("The official submission window opens on a future date.")

        # Exact mutually exclusive primary_disposition precedence (13 non-excluded dispositions).
        if procurement in {"cancelled", "withdrawn"}:
            primary_disposition = "cancelled"
        elif expired:
            primary_disposition = "expired"
        elif active:
            primary_disposition = "verified_active"
        elif upcoming:
            primary_disposition = "verified_upcoming" if verified_upcoming else "published_upcoming"
        elif auction:
            primary_disposition = "reverse_auction"
        elif outside:
            primary_disposition = "outside_target"
        elif non_qualifying_boq:
            primary_disposition = "non_qualifying"
        elif buyer_clarification:
            primary_disposition = "buyer_clarification"
        elif strict_human_review:
            primary_disposition = "human_review"
        elif portal_blocked:
            primary_disposition = "external_blocked"
        elif likely_active:
            primary_disposition = "likely_active"
            if data["status"] == "review" and confirmed and not any("review" in r.lower() for r in reasons):
                reasons.append("Equipment classification still awaits review confirmation.")
            if not reasons:
                reasons.append("Official verification requirements remain incomplete.")
        elif unresolved_amendment:
            primary_disposition = "human_review"
        else:
            primary_disposition = "awaiting_verification"

        buckets = ["discovered", primary_disposition]
        if deadline == "unknown":
            buckets.append("deadline_unknown")
        if data["recently_discovered"]:
            buckets.append("recently_discovered")

        # 5 independent verification dimensions.
        equip_dim = (
            "confirmed" if confirmed
            else "non_qualifying" if non_qualifying_boq
            else "ambiguous" if has_official_document
            else "unverified"
        )
        geo_dim = (
            "target_verified" if geography == "verified"
            else "outside_target" if geography == "outside_target"
            else "unverified"
        )
        if procurement in {"cancelled", "withdrawn"}:
            lifecycle_dim = "cancelled"
        elif expired:
            lifecycle_dim = "expired"
        elif auction:
            lifecycle_dim = "reverse_auction"
        elif upcoming:
            lifecycle_dim = "upcoming"
        elif procurement == "open":
            lifecycle_dim = "open"
        elif past_deadline_unverified:
            lifecycle_dim = "past_deadline_unverified"
        else:
            lifecycle_dim = "unknown"

        if active or verified_upcoming:
            workflow_dim = "verified"
        elif primary_disposition in {"cancelled", "expired", "reverse_auction", "outside_target", "non_qualifying"}:
            workflow_dim = "resolved_out_of_scope"
        elif has_active_job:
            workflow_dim = "in_progress"
        elif buyer_clarification:
            workflow_dim = "buyer_clarification"
        elif primary_disposition == "human_review":
            workflow_dim = "human_review"
        elif portal_blocked:
            workflow_dim = "external_blocked"
        else:
            workflow_dim = "pending_verification"

        if buyer_clarification:
            legal_dim = "buyer_clarification"
        elif deadline == "conflicting":
            legal_dim = "conflict"
        elif unresolved_amendment:
            legal_dim = "amendment_review"
        elif listing_change_pending:
            legal_dim = "listing_change_pending"
        elif procurement in {"cancelled", "withdrawn", "closed"}:
            legal_dim = "cleared"
        elif procurement == "open" and deadline == "exact" and not (global_listing and not active):
            if expired or (data["checked"] and data["checked"] >= now - timedelta(days=7)):
                legal_dim = "cleared"
            else:
                legal_dim = "stale"
        else:
            legal_dim = "unverified"

        dimensions = TenderDimensions(
            equipment=equip_dim,
            geography=geo_dim,
            lifecycle=lifecycle_dim,
            workflow=workflow_dim,
            legal=legal_dim,
        )

        # Orthogonal secondary badges (never duplicating primary_disposition).
        if deadline == "unknown":
            secondary_badges.append("deadline_unknown")
        if data["recently_discovered"]:
            secondary_badges.append("recently_discovered")
        if data["recently_extended"]:
            secondary_badges.append("recently_extended")
        if data["material_review"]:
            secondary_badges.append("material_review")
        if listing_change_pending:
            secondary_badges.append("listing_change_pending")
        if deadline == "conflicting":
            secondary_badges.append("deadline_conflict")
        if global_listing and not active:
            secondary_badges.append("gte_listing")
        if source_disabled:
            secondary_badges.append("source_disabled")
        elif portal_blocked:
            secondary_badges.append("portal_blocked")
        if past_deadline_unverified:
            secondary_badges.append("past_deadline_unverified")
        if has_active_job:
            secondary_badges.append("verification_in_progress")
        if data.get("closing_24h"):
            secondary_badges.append("closing_24h")
        elif data.get("closing_3"):
            secondary_badges.append("closing_3")

    watchlist_buyer = match_watchlist_institution(
        data.get("buyer"), data.get("institution"), data.get("source"), data.get("title"),
    )
    explanation = build_disposition_explanation(
        primary_disposition, source_disabled=source_disabled,
    )

    return Tender(
        **data,
        primary_disposition=primary_disposition,
        dimensions=dimensions,
        secondary_badges=secondary_badges,
        buckets=buckets,
        reported_deadline_date=listed,
        confirmed_relevant=confirmed,
        confirmed_equipment=confirmed,
        target_region_confirmed=target_region_confirmed,
        verification_reasons=reasons,
        equipment_verification=("excluded" if excluded else "confirmed" if confirmed else "ambiguous"),
        geography_verification=geography,
        deadline_verification=deadline,
        watchlist_buyer=watchlist_buyer,
        disposition_explanation=explanation,
        pipeline=pipeline_summary,
    )


def read_tender_register(conn: Connection, *, tender_ids: list[UUID] | None = None) -> list[Tender]:
    if tender_ids is not None and not tender_ids:
        return []
    now = conn.scalar(text("SELECT now()"))
    if tender_ids is not None:
        from_clause = (
            "FROM unnest(CAST(:tender_ids AS uuid[])) WITH ORDINALITY AS chosen(id, ord) "
            "JOIN tenders t ON t.id = chosen.id JOIN sources s ON s.key = t.source_key"
        )
        order_clause = "ORDER BY chosen.ord"
        params: dict[str, object] = {"auto_sources": list(AUTOMATIC_SOURCES), "tender_ids": tender_ids}
    else:
        from_clause = "FROM tenders t JOIN sources s ON s.key = t.source_key"
        order_clause = "ORDER BY t.deadline ASC NULLS LAST, t.title, t.id"
        params = {"auto_sources": list(AUTOMATIC_SOURCES)}
    rows = conn.execute(text(f"""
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
                    AND authority.review_state<>'excluded'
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
            (
                NOT EXISTS(SELECT FROM tender_items i WHERE i.tender_id=t.id AND i.classification='confirmed')
                AND EXISTS(
                    SELECT FROM tender_documents d JOIN document_files f USING(digest)
                    WHERE d.tender_id=t.id AND d.provenance='official_retrieval'
                      AND NOT EXISTS(SELECT FROM attachment_inspections a WHERE a.url=d.source_url AND a.digest=d.digest)
                )
                AND NOT EXISTS(
                    SELECT FROM tender_documents d JOIN document_files f USING(digest)
                    WHERE d.tender_id=t.id AND d.provenance='official_retrieval'
                      AND NOT EXISTS(SELECT FROM attachment_inspections a WHERE a.url=d.source_url AND a.digest=d.digest)
                      AND (
                          jsonb_array_length(coalesce(f.findings->'items','[]'::jsonb)) > 0
                          OR coalesce((f.findings->'sheet_coverage'->>'complete')::boolean, true) = false
                          OR EXISTS(
                              SELECT FROM jsonb_array_elements_text(coalesce(f.findings->'notes','[]'::jsonb)) n(v)
                              WHERE n.v ILIKE '%failed%' OR n.v ILIKE '%was capped%' OR n.v ILIKE '%may be unread%'
                                 OR n.v ILIKE '%very little extractable text%' OR n.v ILIKE '%OCR%'
                                 OR n.v ILIKE '%No readable%' OR n.v ILIKE '%Table geometry could not%'
                          )
                      )
                )
                AND EXISTS(
                    SELECT FROM tender_documents d
                    JOIN attachment_parents p ON p.parent_document_id=d.id
                    JOIN attachment_inspections a ON a.id=p.attachment_id
                    JOIN document_files f ON f.digest=a.digest
                    WHERE d.tender_id=t.id AND d.provenance='official_retrieval'
                      AND a.role='boq_line_items' AND a.retrieval_state='downloaded'
                      AND a.extraction_state='extracted' AND NOT a.relevant
                )
                AND NOT EXISTS(
                    SELECT FROM tender_documents d
                    JOIN attachment_parents p ON p.parent_document_id=d.id
                    JOIN attachment_inspections a ON a.id=p.attachment_id
                    LEFT JOIN document_files f ON f.digest=a.digest
                    WHERE d.tender_id=t.id AND d.provenance='official_retrieval'
                      AND (
                          a.relevant
                          OR a.state IN ('pending','queued','running','failed','blocked')
                          OR a.extraction_state <> 'extracted'
                          OR (a.role IN ('boq_line_items','boq_document') AND (
                              a.retrieval_state <> 'downloaded'
                              OR f.digest IS NULL
                              OR jsonb_array_length(coalesce(f.findings->'items','[]'::jsonb)) > 0
                              OR coalesce((f.findings->'sheet_coverage'->>'complete')::boolean, true) = false
                              OR EXISTS(
                                  SELECT FROM jsonb_array_elements_text(coalesce(f.findings->'notes','[]'::jsonb)) n(v)
                                  WHERE n.v ILIKE '%failed%' OR n.v ILIKE '%was capped%' OR n.v ILIKE '%may be unread%'
                                     OR n.v ILIKE '%very little extractable text%' OR n.v ILIKE '%OCR%'
                                     OR n.v ILIKE '%No readable%' OR n.v ILIKE '%Table geometry could not%'
                              )
                          ))
                      )
                )
            ) AS non_qualifying_boq,
            ARRAY(SELECT tr.region_key FROM current_tender_regions tr WHERE tr.tender_id=t.id) AS region_keys,
            coalesce((SELECT jsonb_object_agg(category_key,region_keys) FROM (
                SELECT category_key,array_agg(region_key ORDER BY region_key) AS region_keys
                FROM verified_equipment_destinations d WHERE d.tender_id=t.id GROUP BY category_key
            ) matched), '{{}}'::jsonb) AS verified_equipment_regions,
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
                t.official_id ~ '^[0-9a-f]{{16}}$' OR lower(t.official_id) LIKE '%.pdf'
                OR t.official_id LIKE 'listing:%'
             )) AS listing_reference_only,
            (t.identity_namespace LIKE t.source_key || ':%'
             OR t.identity_namespace LIKE 'gem:issuer-id:%') AS synthesized_title,
            t.source_key, s.status AS source_status,
            EXISTS(SELECT FROM verification_evidence e WHERE e.tender_id=t.id
                   AND e.field='superseding_buyer_terms') AS has_superseding_buyer_terms,
            EXISTS(SELECT FROM verification_evidence e WHERE e.tender_id=t.id
                   AND e.field='buyer_clarification') AS has_buyer_clarification_evidence,
            EXISTS(SELECT FROM verification_evidence e WHERE e.tender_id=t.id
                   AND e.field='published_material_amendment') AS has_published_material_amendment,
            EXISTS(SELECT FROM tender_documents d WHERE d.tender_id=t.id
                   AND d.provenance='official_retrieval') AS has_official_document,
            EXISTS(SELECT FROM verification_jobs j WHERE j.tender_id=t.id
                   AND j.state IN ('queued','running')) AS has_active_job,
            (SELECT j.state FROM verification_jobs j WHERE j.tender_id=t.id
             ORDER BY j.id DESC LIMIT 1) AS latest_job_state,
            (SELECT j.error_code FROM verification_jobs j WHERE j.tender_id=t.id
             ORDER BY j.id DESC LIMIT 1) AS latest_job_code,
            EXISTS(SELECT FROM scan_hosts h WHERE h.block_code IS NOT NULL
                   AND h.host = split_part(t.url, '/', 3)) AS host_blocked,
            (t.source_key = ANY(:auto_sources) OR EXISTS(
                SELECT FROM source_observations o WHERE o.tender_id=t.id AND o.source_key = ANY(:auto_sources)
            )) AS has_automatic_source,
            coalesce(bt.pipeline_stage, 'none') AS bt_pipeline_stage,
            bt.emd_amount_inr AS bt_emd_amount_inr,
            coalesce(bt.emd_exempt, false) AS bt_emd_exempt,
            bt.pre_bid_meeting_at AS bt_pre_bid_meeting_at,
            bt.assigned_owner AS bt_assigned_owner,
            bt.estimated_value_inr AS bt_estimated_value_inr,
            bt.quoted_value_inr AS bt_quoted_value_inr,
            coalesce(bt.checklist_json, '{{}}'::jsonb) AS bt_checklist_json
        {from_clause}
        LEFT JOIN active_tenders a ON a.id = t.id
        LEFT JOIN current_submission_windows w ON w.tender_id=t.id
        LEFT JOIN upcoming_tenders u ON u.id=t.id
        LEFT JOIN extensions x ON x.tender_id=t.id
        LEFT JOIN tender_bid_tracking bt ON bt.tender_id = t.id
        {order_clause}
    """), params).mappings().all()
    return [describe_tender(row, now) for row in rows]


def resolve_category_keys(raw: str | None) -> list[str] | None:
    """Resolve a comma-separated list of DB category keys, labels, or UI aliases into canonical keys."""
    if raw is None or not raw.strip():
        return None
    resolved: list[str] = []
    for part in raw.split(","):
        token = re.sub(r"\s+", " ", part.strip()).lower()
        if not token or token not in CATEGORY_ALIASES:
            raise ValueError(f"Unsupported category filter '{part.strip()}'.")
        resolved.append(CATEGORY_ALIASES[token])
    return list(dict.fromkeys(resolved))


def _tender_matches_status(item: Tender, cleaned_status: str) -> bool:
    if cleaned_status == "all":
        return True
    if cleaned_status == "discovered":
        return "discovered" in item.buckets
    if cleaned_status in {"active", "verified_active"}:
        return item.primary_disposition == "verified_active"
    if cleaned_status == "review":
        return (item.status == "review" or item.material_review) and not item.review_under
    return (
        item.primary_disposition == cleaned_status
        or item.status == cleaned_status
        or cleaned_status in item.buckets
    )


def _tender_matches_category(
    item: Tender,
    cat_keys: list[str],
    cleaned_status: str | None,
    cleaned_scope: str | None,
    resolved_region_key: str | None,
) -> bool:
    if cleaned_status in {"active", "verified_active"}:
        for ck in cat_keys:
            regions = item.verified_equipment_regions.get(ck)
            if regions is not None and (resolved_region_key is None or resolved_region_key in regions):
                return True
        return False
    if cleaned_scope in {"confirmed", "target_confirmed"}:
        return any(ck in item.confirmed_category_keys for ck in cat_keys)
    return any(ck in item.candidate_category_keys for ck in cat_keys)


def _tender_matches_scope(item: Tender, cleaned_scope: str) -> bool:
    if cleaned_scope == "confirmed":
        return bool(item.confirmed_equipment)
    if cleaned_scope == "target_confirmed":
        return bool(item.target_region_confirmed)
    if cleaned_scope == "watchlist":
        return bool(item.watchlist_buyer)
    if cleaned_scope == "recently_discovered":
        return bool(item.recently_discovered)
    if cleaned_scope == "recently_extended":
        return bool(item.recently_extended)
    if cleaned_scope == "material_review":
        return bool(item.material_review)
    if cleaned_scope == "closing_24h":
        return bool(item.closing_24h)
    if cleaned_scope == "closing_3":
        return bool(item.closing_3)
    if cleaned_scope == "closing_7":
        return bool(item.closing_7)
    if cleaned_scope == "closing_14":
        return bool(item.closing_14)
    raise ValueError(f"Unsupported scope filter: {cleaned_scope}")


def read_tenders_page(
    conn: Connection,
    *,
    page: int = 1,
    page_size: int = 50,
    q: str | None = None,
    status: str | None = None,
    source: str | None = None,
    region: str | None = None,
    category: str | None = None,
    scope: str | None = None,
    pipeline_stage: str | None = None,
    sort: Literal["closing_at", "published_at", "title", "source"] = "closing_at",
    order: Literal["asc", "desc"] = "asc",
) -> TenderPage:
    cleaned_q = (q or "").strip() or None
    cleaned_status = (status or "").strip() or None
    cleaned_source = (source or "").strip() or None
    cleaned_region = (region or "").strip() or None
    cleaned_scope = (scope or "").strip() or None
    cleaned_pipeline_stage = (pipeline_stage or "").strip() or None

    if cleaned_status is not None and cleaned_status not in VALID_TENDER_STATUS_FILTERS:
        raise ValueError(f"Unsupported status filter: {cleaned_status}")
    if cleaned_scope is not None and cleaned_scope not in VALID_TENDER_SCOPES:
        raise ValueError(f"Unsupported scope filter: {cleaned_scope}")
    cat_keys = resolve_category_keys(category)
    if cleaned_pipeline_stage is not None and cleaned_pipeline_stage not in VALID_PIPELINE_STAGE_FILTERS:
        raise ValueError(f"Unsupported pipeline_stage filter: {cleaned_pipeline_stage}")

    resolved_region_key: str | None = None
    if cleaned_region is not None:
        resolved_region_key = conn.scalar(
            text("SELECT key FROM regions WHERE key = :region OR lower(label) = lower(:region) LIMIT 1"),
            {"region": cleaned_region},
        )
        if resolved_region_key is None:
            return TenderPage(items=[], total=0, page=page, page_size=page_size, pages=0)

    matched_ids: list[UUID] | None = None
    if cleaned_q is not None:
        matched_ids = search_tenders_rich(conn, cleaned_q, limit=5000)
        if not matched_ids:
            return TenderPage(items=[], total=0, page=page, page_size=page_size, pages=0)

    clauses: list[str] = []
    params: dict[str, object] = {}
    if matched_ids is not None:
        clauses.append("t.id = ANY(CAST(:matched_ids AS uuid[]))")
        params["matched_ids"] = matched_ids
    if cleaned_source is not None:
        clauses.append("(s.key = :source OR lower(s.name) = lower(:source))")
        params["source"] = cleaned_source
    if resolved_region_key is not None:
        region_table = (
            "verified_equipment_destinations"
            if cleaned_status in {"active", "verified_active"}
            else "current_tender_regions"
        )
        clauses.append(
            f"EXISTS (SELECT 1 FROM {region_table} tr WHERE tr.tender_id = t.id AND tr.region_key = :region_key)"
        )
        params["region_key"] = resolved_region_key
    if cleaned_pipeline_stage == "active_pipeline":
        clauses.append("bt.pipeline_stage IN ('shortlisted', 'preparing_docs', 'submitted')")
    elif cleaned_pipeline_stage is not None:
        clauses.append("coalesce(bt.pipeline_stage, 'none') = :pipeline_stage")
        params["pipeline_stage"] = cleaned_pipeline_stage

    direction = "DESC" if order == "desc" else "ASC"
    order_sql = {
        "closing_at": f"t.deadline {direction} NULLS LAST, t.deadline_date {direction} NULLS LAST, t.title ASC, t.id ASC",
        "published_at": f"t.published {direction} NULLS LAST, t.title ASC, t.id ASC",
        "title": f"lower(t.title) {direction}, t.title {direction}, t.id ASC",
        "source": f"lower(s.name) {direction}, t.deadline ASC NULLS LAST, t.title ASC, t.id ASC",
    }[sort]

    base_joins = "FROM tenders t JOIN sources s ON s.key = t.source_key LEFT JOIN tender_bid_tracking bt ON bt.tender_id = t.id"
    offset = (page - 1) * page_size
    if (cleaned_status is None or cleaned_status in SQL_PAGING_STATUSES) and cat_keys is None and cleaned_scope is None:
        joins = base_joins
        if cleaned_status == "discovered":
            clauses.append("t.review_state <> 'excluded'")
        elif cleaned_status == "excluded":
            clauses.append("t.review_state = 'excluded'")
        elif cleaned_status == "recently_discovered":
            clauses.append("t.review_state <> 'excluded' AND t.first_seen >= now() - interval '7 days'")
        elif cleaned_status in {"active", "verified_active"}:
            joins += " JOIN active_tenders a ON a.id = t.id"
            clauses.append("s.status <> 'disabled'")
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        total = int(conn.scalar(text(f"SELECT count(*) {joins} {where_sql}"), params) or 0)
        pages = (total + page_size - 1) // page_size if total > 0 else 0
        if total == 0 or offset >= total:
            return TenderPage(items=[], total=total, page=page, page_size=page_size, pages=pages)
        page_ids = list(
            conn.execute(
                text(f"SELECT t.id {joins} {where_sql} ORDER BY {order_sql} LIMIT :limit OFFSET :offset"),
                {**params, "limit": page_size, "offset": offset},
            ).scalars()
        )
        items = read_tender_register(conn, tender_ids=page_ids)
        return TenderPage(items=items, total=total, page=page, page_size=page_size, pages=pages)

    # Computed disposition/status/category/scope filter: apply SQL pre-filters & ordering first so only
    # candidate tenders matching q/source/region/pipeline_stage are enriched before slicing the requested page.
    if cleaned_status == "excluded":
        clauses.append("t.review_state = 'excluded'")
    else:
        clauses.append("t.review_state <> 'excluded'")
    if cleaned_status in {"active", "verified_active"}:
        clauses.append("EXISTS (SELECT 1 FROM active_tenders a WHERE a.id = t.id) AND s.status <> 'disabled'")
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    candidate_ids = list(
        conn.execute(
            text(f"SELECT t.id {base_joins} {where_sql} ORDER BY {order_sql}"),
            params,
        ).scalars()
    )
    candidates = read_tender_register(conn, tender_ids=candidate_ids)
    filtered = [
        item for item in candidates
        if (cleaned_status is None or _tender_matches_status(item, cleaned_status))
        and (cat_keys is None or _tender_matches_category(item, cat_keys, cleaned_status, cleaned_scope, resolved_region_key))
        and (cleaned_scope is None or _tender_matches_scope(item, cleaned_scope))
    ]
    total = len(filtered)
    pages = (total + page_size - 1) // page_size if total > 0 else 0
    return TenderPage(
        items=filtered[offset : offset + page_size],
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )


def read_overview_summary(conn: Connection) -> OverviewSummary:
    full = read_overview(conn)
    return OverviewSummary(
        counts=full.counts,
        categories=full.categories,
        regions=full.regions,
        sources=full.sources,
        tenders=[],
        tenders_omitted=True,
        total_tenders=len(full.tenders),
        coverage=full.coverage,
        buckets=full.buckets,
        disposition_counts=full.disposition_counts,
        confirmed_relevant=full.confirmed_relevant,
        confirmed_equipment=full.confirmed_equipment,
        target_region_confirmed=full.target_region_confirmed,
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
        WHERE NOT EXISTS (SELECT FROM sources s WHERE s.key = active_tenders.source_key AND s.status = 'disabled')
    """)).mappings().one()
    categories = conn.execute(text("""
        SELECT c.key, c.label, count(DISTINCT a.id) AS active,
            count(DISTINCT t.id) FILTER (WHERE i.classification='confirmed') AS confirmed,
            count(DISTINCT t.id) FILTER (WHERE i.classification='review' AND t.review_state='review') AS candidates
        FROM categories c
        LEFT JOIN tender_items i ON i.category_key = c.key
        LEFT JOIN tenders t ON t.id=i.tender_id AND t.review_state<>'excluded'
        LEFT JOIN active_tenders a ON a.id = t.id
            AND NOT EXISTS (SELECT FROM sources s WHERE s.key = a.source_key AND s.status = 'disabled')
            AND EXISTS (
            SELECT FROM verified_equipment_destinations d WHERE d.tender_id=a.id AND d.category_key=c.key)
        GROUP BY c.key ORDER BY c.sort_order
    """)).mappings().all()
    regions = conn.execute(text("""
        SELECT r.key, r.label, count(DISTINCT a.id) AS active
        FROM regions r
        LEFT JOIN verified_equipment_destinations tr ON tr.region_key = r.key
        LEFT JOIN active_tenders a ON a.id = tr.tender_id
            AND NOT EXISTS (SELECT FROM sources s WHERE s.key = a.source_key AND s.status = 'disabled')
        GROUP BY r.key ORDER BY r.sort_order
    """)).mappings().all()
    sources = conn.execute(text("""
        SELECT s.key, s.name, r.label AS region, s.url, s.status, s.detail
        FROM sources s LEFT JOIN regions r ON r.key = s.region ORDER BY s.name
    """)).mappings().all()
    tenders = read_tender_register(conn)
    bucket_counts = Counter(key for item in tenders for key in item.buckets)
    disposition_counter = Counter(
        item.primary_disposition for item in tenders if item.primary_disposition != "excluded"
    )
    disposition_counts = {key: disposition_counter[key] for key in PRIMARY_DISPOSITIONS}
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
    confirmed_equipment = sum(row.confirmed_equipment for row in tenders)
    target_region_confirmed = sum(row.target_region_confirmed for row in tenders)
    return Overview.model_validate(dict(
        counts={**counts, "review": review_count},
        categories=categories,
        regions=regions,
        sources=sources,
        tenders=tenders,
        coverage={**coverage, "material_review": sum(row.material_review for row in tenders)},
        buckets={key: bucket_counts[key] for key in REGISTER_BUCKETS},
        disposition_counts=disposition_counts,
        confirmed_relevant=confirmed_equipment,
        confirmed_equipment=confirmed_equipment,
        target_region_confirmed=target_region_confirmed,
    ))
