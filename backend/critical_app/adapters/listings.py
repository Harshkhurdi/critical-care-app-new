"""Persist factual observations and unverified equipment candidates."""

from hashlib import sha256
import json
import re
from typing import Callable
from urllib.parse import urlsplit, urlunsplit

from psycopg import Connection
from psycopg.types.json import Jsonb
from psycopg.rows import tuple_row

from critical_app.processing_metrics import measure

from .public_http import HTML_LIMIT, check_robots, has_captcha, public_get
from .types import FetchedPage, FetchError, PageSpec, PersistedPage

CATEGORIES = {
    "VENTILATORS": ("Ventilators", r"\bventilators?\b"),
    "DEFIBRILLATORS": ("Defibrillators", r"\bdefibrillators?\b|\bAEDs?\b"),
    "PATIENT_MONITORS": (
        "Multiparameter patient monitors",
        r"\b(?:multi[ -]?(?:parameter|para)(?: patient)?|patient|bedside|ICU|vital signs) monitors?\b"
        r"|\bpatient monitoring systems?\b|\bICU monitoring\b",
    ),
    "C_ARM": ("C-arm imaging systems", r"\bc[ -]arms?\b"),
    "INFUSION_PUMPS": ("Syringe and infusion pumps", r"\b(?:syringe|volumetric(?: infusion)?|infusion) pumps?\b"),
}
NON_DEVICE_PHRASES = re.compile(
    r"\bcentral (?:patient )?monitoring (?:systems?|stations?)\b"
    r"|\b(?:industrial|roof|exhaust|turbine|ceiling|wind|turbo|ridge) ventilators?\b"
    r"|\bventilators? (?:circuits?|tubing|filters?|simulators?|calibrators?|testers?|analy[sz]ers?|batter(?:y|ies)|cables?|spares?|spare parts|drives?)\b"
    r"|\b(?:(?:single|dual) chamber )?(?:cardiac )?implantable (?:cardioverter )?defibrillators?\b"
    r"|\bcardiac resynchronization therapy defibrillators?\b"
    r"|\b(?:defibrillators?|aeds?) (?:replacement )?(?:pads?|paddles?|batter(?:y|ies)|gel|cables?|spares?|spare parts|simulators?|testers?|analy[sz]ers?)\b"
    r"|\bc[ -]arms? (?:compatible|compatibility|covers?|drapes?|tables?|monitors?)\b"
    r"|\b(?:vet|veterinary|fetal|foetal|computer|led|lcd|cctv|ecg[ -]only) (?:(?:multi[ -]?(?:parameter|para)|patient|bedside|icu|vital signs) )?monitors?\b"
    r"|\b(?:multi[ -]?(?:parameter|para)(?: patient)?|patient|bedside|icu|vital signs) monitors? (?:simulators?|testers?|displays?|didplay|cables?|probes?|sensors?|batter(?:y|ies)|spares?|spare parts|trolleys?)\b"
    r"|\b(?:syringe|volumetric(?: infusion)?|infusion) pumps? (?:tubing|sets?|extension (?:lines?|sets?|tubing)|stands?|poles?|cables?|batter(?:y|ies)|spares?|spare parts)\b"
    r"|\bcustomized amc/cmc for pre-owned products\b.*"
    r"|\b(?:amc|cmc|amc/cmc|(?:comprehensive )?annual maintenance(?: contract)?|repair(?: and maintenance)?|servicing) (?:of|for) "
    r"(?:(?:icu|neonatal|transport|portable|biphasic|multi[ -]?(?:parameter|para)|patient|bedside|mobile|syringe|volumetric(?: infusion)?|infusion)\s+)*"
    r"(?:ventilators?|defibrillators?|aeds?|monitors?|c[ -]arms?|pumps?)\b"
    r"|\b(?:(?:rechargeable |replacement )?batter(?:y|ies)|spare parts?|spares?|accessories|consumables?|syringe holders?|holders?|cables?|probes?|sensors?|pads?|paddles?|circuits?|tubing|filters?|extension (?:lines?|sets?|tubing)|simulators?|calibrators?|testers?|analy[sz]ers?)"
    r"(?:\s+[^,;]{0,40})?\s+(?:for|of)\s+"
    r"(?:(?:icu|neonatal|transport|portable|biphasic|multi[ -]?(?:parameter|para)|patient|bedside|mobile|syringe|volumetric(?: infusion)?|infusion)\s+)*"
    r"(?:ventilators?|defibrillators?|aeds?|monitors?|c[ -]arms?|pumps?)\b",
    re.I,
)
SYRINGE_PUMP = re.compile(r"\bsyringe(?: infusion)? pumps?\b", re.I)
VOLUMETRIC_PUMP = re.compile(r"\bvolumetric(?: infusion)? pumps?\b", re.I)
GENERIC_INFUSION_PUMP = re.compile(r"\b(?:iv )?infusion (?:pumps?|workstations?)\b", re.I)
GEM_ISSUER_REFERENCE = re.compile(r"GEM/[0-9]{4}/[BR]/[0-9]{1,18}", re.I)
GEM_DEDUP_SOURCES: frozenset[str] = frozenset((
    "gem",
    "gem-global",
    "aiims-bilaspur",
    "aiims-jammu",
    "aiims-central",
    "aiims-nci-jhajjar",
    "aiims-bathinda",
    "hll",
    "hites",
    "icmr",
    "skims",
    "gmc-patiala",
    "gmc-amritsar",
    "gmc-baramulla",
    "nhm-punjab",
    "aims-mohali",
    "pilbs-mohali",
    "aimss",
    "rpgmc-tanda",
    "uhsr-rohtak",
    "shkm-gmc",
    "bps-gmc",
    "jkmscl",
    "pgimer-chandigarh",
    "pgimer-satellites",
    "haryana-health",
    "haryana-medical-education",
    "esic",
    "esic-punjab-chandigarh",
    "esic-haryana",
    "esic-baddi",
    "esic-rudrapur",
    "phsc",
    "mamc-agroha",
    "uttarakhand-medical-education",
    "gmc-almora",
    "gmc-srinagar-garhwal",
    "becil",
    "hscc",
    "csir-csio",
    "iiser-mohali",
    "igmc-shimla",
    "gmc-chamba",
    "kcgmc-karnal",
    "gmc-handwara",
    "gmc-rudrapur",
))
DISCOVERY_LAYERS: frozenset[str] = frozenset(("category", "generic_boq", "buyer_watchlist"))
NON_QUALIFYING_PACKAGE = re.compile(
    r"\b(?:amc|cmc|amc/cmc|annual maintenance|repair(?: and maintenance)?|servicing|calibration|"
    r"leasing|wet lease|dry lease|hiring|rental|operation and maintenance|condemned|disposal|"
    r"medical furniture|hospital furniture|office chairs?|office procurement|stationery|housekeeping|"
    r"security manpower|catering|dietary|kitchen ventilation|air handling units?|\bahu\b|hvac|"
    r"civil works?|electrical works?|plumbing|chemicals? and consumables?|reagents? only|"
    r"disposable (?:syringes?|gloves?|tubing|circuits?)|epidural (?:ana?esthesia )?kits?|"
    r"breathing circuits?|custom bid for services)\b",
    re.I,
)
GENERIC_MEDICAL_PACKAGE = re.compile(
    r"\b(?:intensive care(?: unit)?|ICU|NICU|PICU|CCU|critical[ -]care(?: block| unit)?|"
    r"emergency(?: department)?|trauma(?: centre| center)?|OT|operation theat(?:re|er)|"
    r"operating theat(?:re|er)|cardiac(?: care)?|ana?esthesia|biomedical)"
    r"(?:\s*(?:&|and|/)\s*(?:ICU|NICU|PICU|CCU|critical[ -]care|emergency|trauma(?: centre| center)?|"
    r"OT|operation theat(?:re|er)|operating theat(?:re|er)|cardiac|ana?esthesia|medical|hospital))?"
    r"\s+(?:medical\s+)?(?:equipments?|machinery|devices?|packages?|bundles?|BOQ|setup|turnkey)\b"
    r"|\b(?:hospital|medical|clinical|biomedical)\s+equipments?(?:\s+(?:packages?|bundles?|items?|BOQ|supply|procurement|purchase|installation|for\b))?\b"
    r"|\b(?:supply|procurement|purchase|setting up|establishment)\s+(?:and installation\s+)?of\s+(?:various\s+)?"
    r"(?:medical|hospital|biomedical|radiology|operating theat(?:re|er)|operation theat(?:re|er)|OT|"
    r"ICU|NICU|PICU|critical[ -]care|emergency|trauma(?: centre| center)?|cardiac|ana?esthesia)\s+"
    r"(?:equipments?|machinery|packages?|bundles?|items?)\b"
    r"|\b(?:BOQ|custom bid(?: for goods)?)\b.{0,50}\b(?:medical|hospital|biomedical|ICU|NICU|PICU|"
    r"critical[ -]care|emergency|trauma(?: centre| center)?|OT|operation theat(?:re|er)|"
    r"operating theat(?:re|er)|cardiac|ana?esthesia)(?:\s+(?:equipments?|packages?|bundles?|items?|devices?|machinery))?\b"
    r"|\b(?:NICU|PICU|trauma(?: centre| center)?|critical[ -]care(?: block| unit)?)\b.{0,45}"
    r"\b(?:equipments?|packages?|bundles?|BOQ|setup|turnkey)\b"
    r"|^(?:medical|hospital|biomedical|ICU|NICU|PICU|critical[ -]care|emergency|trauma(?: centre| center)?|OT|cardiac|ana?esthesia)\s+equipments?(?: items)?\.?$",
    re.I,
)
INSTITUTION_EXCLUSION = re.compile(
    r"(?:aiims|all india institute of medical sciences).{0,90}(?:jammu|vijaypur)"
    r"|(?:jammu|vijaypur).{0,40}(?:aiims|all india institute of medical sciences)", re.I,
)


def is_generic_medical_package(text: str) -> bool:
    """Return True for generic clinical/medical equipment bundles requiring document verification.

    Never auto-confirms equipment; excludes maintenance/service, furniture, HVAC, and consumables-only listings.
    """
    if not isinstance(text, str) or not text.strip():
        return False
    cleaned = " ".join(text.split())
    if NON_QUALIFYING_PACKAGE.search(cleaned):
        return False
    return bool(GENERIC_MEDICAL_PACKAGE.search(cleaned))


def excluded_institution(value):
    return bool(INSTITUTION_EXCLUSION.search(value))


def infusion_pump_subtype(title: str) -> str | None:
    cleaned = NON_DEVICE_PHRASES.sub(" ", title)
    has_syringe = bool(SYRINGE_PUMP.search(cleaned))
    without_syringe = SYRINGE_PUMP.sub(" ", cleaned)
    has_volumetric = bool(VOLUMETRIC_PUMP.search(without_syringe))
    has_other_infusion = bool(GENERIC_INFUSION_PUMP.search(without_syringe))
    if has_syringe and (has_volumetric or has_other_infusion):
        return "combined"
    if has_syringe:
        return "syringe"
    if has_volumetric:
        return "volumetric"
    if has_other_infusion:
        return "generic"
    return None


@measure("item_classification")
def matches_for(title: str) -> list[str]:
    cleaned = NON_DEVICE_PHRASES.sub(" ", title)
    return [key for key, (_, pattern) in CATEGORIES.items() if re.search(pattern, cleaned, re.IGNORECASE)]


def stable_hash(*identity: str) -> str:
    return sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


class ListingAdapter:
    def __init__(
        self,
        source: str,
        pages: tuple[PageSpec, ...],
        parser: Callable[[str, PageSpec], list[dict]],
        parser_version: str,
        scope: str,
    ):
        self.source = source
        self.pages = pages
        self.parser = parser
        self.parser_version = parser_version
        self.scope = scope

    def plan(self) -> list[PageSpec]:
        return list(self.pages)

    def accepts_page(self, page: PageSpec | None) -> bool:
        return page in self.pages

    def fetch(self, page: PageSpec) -> FetchedPage:
        if not self.accepts_page(page):
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified listing.")
        parsed_url = urlsplit(page.url)
        robots_url = urlunsplit((parsed_url.scheme, parsed_url.netloc, "/robots.txt", "", ""))
        check_robots(page.url, robots_url)
        body = public_get(page.url, content_type="text/html", limit=HTML_LIMIT)
        try:
            with measure("listing_parsing", len(body)):
                notices = self.parser(body.decode("utf-8-sig"), page)
        except ValueError:
            if has_captcha(body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "The source explicitly requested a CAPTCHA.") from None
            raise FetchError("PARSE_ERROR", "The source no longer matches the expected listing.") from None
        return FetchedPage(notices, len(body), sha256(body).hexdigest(), page)

    def persist(self, connection: Connection, result: FetchedPage) -> PersistedPage:
        if not self.accepts_page(result.page):
            raise ValueError("The observation does not belong to this adapter.")
        candidate_ids = set()
        observed_snapshots = set()
        with connection.cursor(row_factory=tuple_row) as cursor:
            for notice in result.data:
                tender_id = None
                if notice["categories"] or notice.get("potential_medical") is True:
                    tender_id = self.record_candidate(cursor, notice, result.page.url)
                    candidate_ids.add(str(tender_id))
                content = Jsonb(notice)
                digest = stable_hash(result.page.url, json.dumps(notice, sort_keys=True))
                cursor.execute(
                    """
                    INSERT INTO source_observations AS observed
                        (source_key, listing_url, observation_key, payload, content_hash, tender_id)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (source_key, observation_key, content_hash) DO UPDATE
                    SET reappeared_at=transaction_timestamp()
                    WHERE observed.source_key IN (
                            'gem', 'gem-global', 'aiims-bilaspur', 'aiims-rishikesh', 'uhsr-rohtak', 'igmc-shimla', 'hll', 'icmr'
                        ) AND observed.tender_id IS NOT NULL
                        AND observed.content_hash IS DISTINCT FROM (
                            SELECT latest.content_hash FROM source_observations latest
                            WHERE latest.source_key=observed.source_key AND latest.observation_key=observed.observation_key
                            ORDER BY coalesce(latest.reappeared_at,latest.observed_at) DESC,latest.id DESC LIMIT 1
                        )
                    """,
                    (self.source, result.page.url, notice["key"], content, digest, tender_id),
                )
                observed_snapshots.add((notice["key"], digest))
            cursor.execute("UPDATE sources SET status = 'partial', detail = %s WHERE key = %s", (self.scope, self.source))
        return PersistedPage(len(candidate_ids), len(observed_snapshots), sorted(candidate_ids))

    def record_candidate(self, cursor, notice: dict, listing_url: str):
        description = " / ".join(CATEGORIES[key][0] for key in notice["categories"]) or "Medical equipment package"
        official_id = notice["reference"] or notice["key"][:16]
        title = f"{description} · {official_id}"
        namespace = f"{self.source}:{notice['key']}"
        row = None
        candidate_ref = official_id.strip()
        if self.source in GEM_DEDUP_SOURCES and GEM_ISSUER_REFERENCE.fullmatch(candidate_ref):
            # These supported publishers explicitly display a full GeM issuer ID.
            # Older mirror records retain their UUID, review decisions and originals.
            official_id = candidate_ref.upper()
            namespace = f"gem:issuer-id:{official_id}"
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 101))", (namespace,))
            dedup_sources = list(GEM_DEDUP_SOURCES)
            cursor.execute("""
                SELECT id FROM tenders
                WHERE (source_key = ANY(%s) AND upper(official_id) = %s)
                   OR upper(verified_reference) = %s
                ORDER BY (review_state <> 'excluded') DESC,
                         (source_key = 'gem') DESC,
                         (upper(verified_reference) = %s) DESC NULLS LAST,
                         first_seen, id
                LIMIT 1
            """, (dedup_sources, official_id, official_id, official_id))
            row = cursor.fetchone()
        elif self.source == "aiims-rishikesh" and GEM_ISSUER_REFERENCE.fullmatch(candidate_ref.rstrip(".")):
            # Link to an already-canonical GeM record without collapsing conflicting unverified Rishikesh mirror rows.
            upper_id = candidate_ref.rstrip(".").upper()
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 101))", (f"gem:issuer-id:{upper_id}",))
            dedup_sources = list(GEM_DEDUP_SOURCES)
            cursor.execute("""
                SELECT id FROM tenders
                WHERE (source_key = ANY(%s) AND upper(official_id) = %s)
                   OR upper(verified_reference) = %s
                ORDER BY (review_state <> 'excluded') DESC,
                         (source_key = 'gem') DESC,
                         (upper(verified_reference) = %s) DESC NULLS LAST,
                         first_seen, id
                LIMIT 1
            """, (dedup_sources, upper_id, upper_id, upper_id))
            row = cursor.fetchone()
        if row is None:
            cursor.execute(
                """
                INSERT INTO tenders (identity_namespace, official_id, title, source_key, url)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (identity_namespace, official_id) DO NOTHING
                RETURNING id
                """,
                (namespace, official_id, title, self.source, notice["url"]),
            )
            row = cursor.fetchone()
            if row is None:
                cursor.execute(
                    "SELECT id FROM tenders WHERE identity_namespace = %s AND official_id = %s",
                    (namespace, official_id),
                )
                row = cursor.fetchone()
        tender_id = row[0]
        for category in notice["categories"]:
            cursor.execute(
                """
                INSERT INTO tender_items
                    (tender_id, item_key, description, category_key, classification, evidence, evidence_url)
                VALUES (%s, %s, %s, %s, 'review', %s, %s)
                ON CONFLICT (tender_id, item_key) DO NOTHING
                """,
                (
                    tender_id, f"listing:{category}", CATEGORIES[category][0], category,
                    "Equipment category suggested by the official listing title. Verify it in the notice.",
                    listing_url,
                ),
            )
        return tender_id
