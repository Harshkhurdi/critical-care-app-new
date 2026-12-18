"""Public GeM All Bids and Advanced Search forms."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from html import unescape
from html.parser import HTMLParser
from http.client import HTTPException
from http.cookiejar import CookieJar
import json
import logging
import os
import random
import re
import ssl
import threading
from time import monotonic, sleep as _time_sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPSHandler, ProxyHandler, Request, build_opener
from zoneinfo import ZoneInfo

from critical_app.buyer_watchlist import WATCHLIST_BY_KEY, anchor_watchlist_match, match_watchlist_buyer
from critical_app.processing_metrics import measure

from . import public_http
from .listings import (
    DISCOVERY_LAYERS, NON_QUALIFYING_PACKAGE, ListingAdapter, is_generic_medical_package, matches_for, stable_hash,
)
from .public_http import (
    HTML_LIMIT, TLS_CONTEXT, USER_AGENT, NoRedirect, access_error,
    check_robots, error_type_name, has_captcha, is_remote_disconnect, read_body, retry_after, safe_target,
)
from .types import FetchedPage, FetchError, PageSpec

log = logging.getLogger(__name__)

# GeM search and status endpoints experience intermittent load spikes; use slightly
# more generous timeouts than the generic public_http defaults (TLS remains strict).
SOCKET_TIMEOUT = 12
RESPONSE_TIMEOUT = 30

# Exponential backoff with random jitter on GeM RemoteDisconnected / connection resets.
_PUBLIC_HTTP_DEFAULT_BACKOFF = public_http.DISCONNECT_BACKOFF
DISCONNECT_BACKOFF: tuple[float, ...] = (1.0, 2.0, 4.0, 8.0)
DISCONNECT_JITTER_RATIO = 0.25

# Thread-safe session/CSRF cache TTL for GeM public search forms.
SESSION_TTL_SECONDS = 480.0

# Coordinated concurrency & inter-request pacing for GeM hosts shared between the
# scan worker and the official-verification background thread.
COORDINATED_GEM_HOSTS: frozenset[str] = frozenset({
    "bidplus.gem.gov.in",
    "bidplus-global.gem.gov.in",
})
GEM_HOST_MAX_CONCURRENCY = 1
GEM_HOST_MIN_INTERVAL_SECONDS = 0.5


class _HostGateState:
    def __init__(self, max_concurrency: int) -> None:
        self.semaphore = threading.BoundedSemaphore(max_concurrency)
        self.lock = threading.Lock()
        self.next_allowed = 0.0
        self.max_concurrency = max_concurrency


_HOST_GATES_LOCK = threading.Lock()
_HOST_GATES: dict[str, _HostGateState] = {}
_HOST_GATE_LOCAL = threading.local()
_gate_sleep = _time_sleep


def _normalize_gem_host(host_or_url: str | None) -> str:
    if not host_or_url:
        return ""
    raw = host_or_url.strip()
    if "://" in raw:
        return (urlsplit(raw).hostname or "").strip().lower()
    return raw.lower()


def _effective_host_concurrency() -> int:
    raw = os.getenv("CRITICALCARE_GEM_HOST_CONCURRENCY")
    if raw is not None and raw.strip():
        try:
            parsed = int(raw.strip())
            if parsed >= 1:
                return parsed
        except ValueError:
            pass
    return max(1, int(GEM_HOST_MAX_CONCURRENCY))


def _effective_host_min_interval() -> float:
    raw = os.getenv("CRITICALCARE_GEM_HOST_MIN_INTERVAL")
    if raw is not None and raw.strip():
        try:
            parsed = float(raw.strip())
            if parsed >= 0.0:
                return parsed
        except ValueError:
            pass
    return max(0.0, float(GEM_HOST_MIN_INTERVAL_SECONDS))


def configure_gem_host_gate(
    *,
    max_concurrency: int | None = None,
    min_interval: float | None = None,
) -> None:
    """Configure shared GeM per-host concurrency limit and minimum pacing interval."""
    global GEM_HOST_MAX_CONCURRENCY, GEM_HOST_MIN_INTERVAL_SECONDS
    if max_concurrency is not None:
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be >= 1.")
        GEM_HOST_MAX_CONCURRENCY = int(max_concurrency)
    if min_interval is not None:
        if min_interval < 0.0:
            raise ValueError("min_interval must be >= 0.0.")
        GEM_HOST_MIN_INTERVAL_SECONDS = float(min_interval)
    with _HOST_GATES_LOCK:
        _HOST_GATES.clear()


def reset_gem_host_gate() -> None:
    """Clear per-host semaphore and pacing state (intended for tests)."""
    with _HOST_GATES_LOCK:
        _HOST_GATES.clear()


@contextmanager
def host_request_slot(host_or_url: str):
    """Coordinate concurrency and inter-request spacing for shared GeM hosts.

    Re-entrant per thread so nested worker -> adapter -> request_body calls never
    deadlock while strictly serializing/limiting concurrent in-flight requests
    between the scan worker and the official-verification background thread.
    """
    host = _normalize_gem_host(host_or_url)
    if host not in COORDINATED_GEM_HOSTS:
        yield
        return

    depths = getattr(_HOST_GATE_LOCAL, "depths", None)
    if depths is None:
        depths = {}
        _HOST_GATE_LOCAL.depths = depths

    if depths.get(host, 0) > 0:
        depths[host] += 1
        try:
            yield
        finally:
            depths[host] -= 1
        return

    max_conc = _effective_host_concurrency()
    min_interval = _effective_host_min_interval()
    with _HOST_GATES_LOCK:
        state = _HOST_GATES.get(host)
        if state is None or state.max_concurrency != max_conc:
            state = _HostGateState(max_conc)
            _HOST_GATES[host] = state

    state.semaphore.acquire()
    depths[host] = 1
    try:
        if min_interval > 0:
            with state.lock:
                now = monotonic()
                wait = max(0.0, state.next_allowed - now)
                state.next_allowed = max(now, state.next_allowed) + min_interval
            if wait > 0:
                _gate_sleep(wait)
        yield
    finally:
        depths[host] = 0
        if min_interval > 0:
            with state.lock:
                now = monotonic()
                state.next_allowed = max(state.next_allowed, now + min_interval)
        state.semaphore.release()

ORIGIN = "https://bidplus.gem.gov.in"
LISTING = f"{ORIGIN}/all-bids"
SEARCH = f"{ORIGIN}/all-bids-data"
ADVANCED = f"{ORIGIN}/advance-search"
ADVANCED_SEARCH = f"{ORIGIN}/search-bids"
BOQ_OPTIONS = f"{ORIGIN}/boq-title-adv"
ROBOTS = f"{ORIGIN}/robots.txt"
PAGE_SIZE = 10
CSRF_FIELD = "csrf_bd_gem_nk"
SEARCH_TERMS = {
    "gem-ventilators": "ventilator",
    "gem-defibrillators": "defibrillator",
    "gem-patient-monitors": "patient monitor",
    # The public search returned HTTP 404 with the hyphenated spelling.
    "gem-c-arm": "C Arm",
    "gem-infusion-pumps": "syringe infusion pump",
}
DEEP_SEARCH_TERMS = {
    **SEARCH_TERMS,
    "gem-icu-ventilators": "ICU ventilator",
    "gem-biphasic-defibrillators": "biphasic defibrillator",
    "gem-multipara-monitors": "multipara monitor",
    "gem-mobile-c-arm": "mobile C Arm",
    "gem-volumetric-pumps": "volumetric infusion pump",
    "gem-syringe-pumps": "syringe pump",
    "gem-hospital-equipment": "hospital equipment",
    "gem-medical-equipment-boq": "medical equipment BOQ",
    "gem-aed": "AED",
    "gem-multiparameter-monitor": "multiparameter monitor",
    "gem-bedside-monitor": "bedside monitor",
    "gem-icu-monitor": "ICU monitor",
    "gem-vital-signs-monitor": "vital signs monitor",
    "gem-icu-equipment": "ICU equipment",
    # Appended generic & custom BOQ discovery terms (never auto-confirmed from titles).
    "gem-medical-equipment": "Medical Equipment",
    "gem-nicu": "NICU",
    "gem-picu": "PICU",
    "gem-critical-care": "Critical Care",
    "gem-emergency-equipment": "Emergency Equipment",
    "gem-trauma-centre": "Trauma Centre",
    "gem-ot-equipment": "OT Equipment",
    "gem-cardiac-equipment": "Cardiac Equipment",
    "gem-anaesthesia": "Anaesthesia",
    "gem-biomedical-equipment": "Biomedical Equipment",
    "gem-custom-bid-goods": "Custom Bid for Goods",
    "gem-boq-bids": "BOQ",
    # Appended buyer-anchored GeM discovery terms for priority regional & national buyers.
    "gem-buyer-aiims-bathinda": "AIIMS Bathinda",
    "gem-buyer-aiims-vijaypur": "AIIMS Vijaypur",
    "gem-buyer-aiims-bilaspur": "AIIMS Bilaspur",
    "gem-buyer-aiims-rishikesh": "AIIMS Rishikesh",
    "gem-buyer-pgimer": "PGIMER",
    "gem-buyer-gmch-chandigarh": "GMCH Chandigarh",
    "gem-buyer-pgims-rohtak": "PGIMS Rohtak",
    "gem-buyer-skims": "SKIMS",
    "gem-buyer-jkmscl": "JKMSCL",
    "gem-buyer-phsc": "PHSC",
    "gem-buyer-hmscl": "HMSCL",
    "gem-buyer-hpmscl": "HPMSCL",
    "gem-buyer-hll": "HLL",
    "gem-buyer-hites": "HITES",
    "gem-buyer-afms": "AFMS",
    # Appended Phase 15 dedicated regional buyer discovery scopes (strictly append-only).
    "gem-buyer-pilbs-mohali": "PILBS Mohali",
    "gem-buyer-bbmb-nangal": "Bhakra Beas",
    "gem-buyer-mamc-agroha": "Agroha",
    "gem-buyer-gmc-srinagar-garhwal": "Garhwal",
    "gem-buyer-northern-railway-firozpur": "Ferozepur",
    # Appended Wave 3 expanded critical-care / ICU / OT / neonatal / diagnostic keywords (strictly append-only).
    "gem-hfnc": "HFNC",
    "gem-bipap": "BiPAP",
    "gem-cpap": "CPAP",
    "gem-multipara-patient-monitor": "multipara patient monitor",
    "gem-central-monitoring-system": "central monitoring system",
    "gem-icu-bed": "ICU bed",
    "gem-anaesthesia-workstation": "anaesthesia workstation",
    "gem-abg-analyzer": "ABG analyzer",
    "gem-neonatal-incubator": "neonatal incubator",
    "gem-radiant-warmer": "radiant warmer",
    "gem-phototherapy-unit": "phototherapy unit",
    "gem-ecg-machine": "ECG machine",
    "gem-ultrasound": "ultrasound",
    "gem-portable-xray": "portable X-ray",
    "gem-suction-apparatus": "suction apparatus",
    "gem-video-laryngoscope": "video laryngoscope",
    "gem-oxygen-concentrator": "oxygen concentrator",
    "gem-medical-gas-pipeline": "medical gas pipeline",
    "gem-autoclave": "autoclave",
    "gem-ot-table": "OT table",
    "gem-ot-light": "OT light",
    "gem-dialysis-machine": "dialysis machine",
    "gem-crash-cart": "crash cart",
}
GENERIC_BOQ_DEEP_KEYS: frozenset[str] = frozenset((
    "gem-hospital-equipment",
    "gem-medical-equipment-boq",
    "gem-icu-equipment",
    "gem-medical-equipment",
    "gem-nicu",
    "gem-picu",
    "gem-critical-care",
    "gem-emergency-equipment",
    "gem-trauma-centre",
    "gem-ot-equipment",
    "gem-cardiac-equipment",
    "gem-anaesthesia",
    "gem-biomedical-equipment",
    "gem-custom-bid-goods",
    "gem-boq-bids",
))
BUYER_ANCHORED_DEEP_KEYS: dict[str, str] = {
    "gem-buyer-aiims-bathinda": "aiims-bathinda",
    "gem-buyer-aiims-vijaypur": "aiims-vijaypur-jammu",
    "gem-buyer-aiims-bilaspur": "aiims-bilaspur",
    "gem-buyer-aiims-rishikesh": "aiims-rishikesh",
    "gem-buyer-pgimer": "pgimer-chandigarh",
    "gem-buyer-gmch-chandigarh": "gmch-32",
    "gem-buyer-pgims-rohtak": "pgims-rohtak",
    "gem-buyer-skims": "skims-soura",
    "gem-buyer-jkmscl": "jkmscl",
    "gem-buyer-phsc": "phsc",
    "gem-buyer-hmscl": "hmscl",
    "gem-buyer-hpmscl": "hpmscl",
    "gem-buyer-hll": "hll",
    "gem-buyer-hites": "hites",
    "gem-buyer-afms": "afms",
    "gem-buyer-pilbs-mohali": "pilbs-mohali",
    "gem-buyer-bbmb-nangal": "bbmb-nangal",
    "gem-buyer-mamc-agroha": "mamc-agroha",
    "gem-buyer-gmc-srinagar-garhwal": "gmc-srinagar-garhwal",
    "gem-buyer-northern-railway-firozpur": "northern-railway-firozpur",
}
DEFAULT_DEEP_CAP = 8
MAX_DEEP_CAP = 20
SCOPE = (
    "GeM Quick checks nationwide equipment keywords. Deep and Comprehensive discovery cover clinical categories, "
    "generic/custom BOQ medical packages, buyer-anchored watchlist queries, and dated consignee/state searches. "
    "A matching search alone never verifies equipment, delivery geography, or legal status."
)
HEALTH_MINISTRY = "Ministry of Health and Family Welfare"
DEFENCE_MINISTRY = "Ministry of Defence"


@dataclass(frozen=True)
class RegionalQuery:
    key: str
    form: str
    value: str
    parent: str = ""
    # Fixed adjacent closing windows, measured in days from the run's IST start date.
    windows: tuple[int, ...] = (30,)
    watchlist_buyer_key: str = ""
    department: str = ""


# Append new entries to preserve the checkpoint numbering of existing runs.
# Values are the category options and exact ministry, organization and consignee
# choices offered by the public Advanced Search form, including significant case/space,
# plus appended generic/custom BOQ and buyer-anchored public listing searches.
REGIONAL_QUERY_STRIDE = 10_000
REGIONAL_WINDOW_STRIDE = 100
REGIONAL_ORDINAL_STRIDE = REGIONAL_WINDOW_STRIDE * REGIONAL_QUERY_STRIDE
LEGACY_REGIONAL_ORDINAL_STRIDE = 1_000
LEGACY_REGIONAL_WINDOW_STRIDE = 100
MAX_PG_INT32 = 2_147_483_647


def encode_regional_page_number(ordinal: int, window: int, index: int) -> int:
    """Collision-proof regional checkpoint page number supporting up to 9,999 queries and 100 windows."""
    if type(ordinal) is not int or ordinal < 1:
        raise ValueError("Regional page ordinal must be a positive integer.")
    if type(window) is not int or not 0 <= window < REGIONAL_WINDOW_STRIDE:
        raise ValueError(f"Regional window index must be between 0 and {REGIONAL_WINDOW_STRIDE - 1}.")
    if type(index) is not int or not 1 <= index < REGIONAL_QUERY_STRIDE:
        raise ValueError(f"Regional query index must be between 1 and {REGIONAL_QUERY_STRIDE - 1}.")
    encoded = REGIONAL_ORDINAL_STRIDE * ordinal + REGIONAL_QUERY_STRIDE * window + index
    if encoded > MAX_PG_INT32:
        raise ValueError("Encoded regional page number exceeds PostgreSQL 32-bit integer range.")
    return encoded


def legacy_regional_page_number(ordinal: int, window: int, index: int) -> int | None:
    """Return the pre-upgrade checkpoint page number if representable without collision."""
    if (type(ordinal) is int and 1 <= ordinal < 1000
            and type(window) is int and 0 <= window < 10
            and type(index) is int and 1 <= index < 100):
        return LEGACY_REGIONAL_ORDINAL_STRIDE * ordinal + LEGACY_REGIONAL_WINDOW_STRIDE * window + index
    return None


def decode_regional_page_number(page_number: int) -> tuple[int, int, int]:
    """Decode (ordinal, window, query_index) from either new stride or legacy persisted checkpoints."""
    if type(page_number) is not int or page_number < LEGACY_REGIONAL_ORDINAL_STRIDE or page_number > MAX_PG_INT32:
        raise ValueError("Invalid GeM regional checkpoint page number.")
    if page_number >= REGIONAL_ORDINAL_STRIDE:
        ordinal, remainder = divmod(page_number, REGIONAL_ORDINAL_STRIDE)
        window, index = divmod(remainder, REGIONAL_QUERY_STRIDE)
        if ordinal >= 1 and 0 <= window < REGIONAL_WINDOW_STRIDE and 1 <= index < REGIONAL_QUERY_STRIDE:
            return ordinal, window, index
        raise ValueError("Invalid GeM regional checkpoint page number.")
    ordinal, remainder = divmod(page_number, LEGACY_REGIONAL_ORDINAL_STRIDE)
    window, index = divmod(remainder, LEGACY_REGIONAL_WINDOW_STRIDE)
    if 1 <= ordinal < 1000 and 0 <= window < 10 and 1 <= index < 100:
        return ordinal, window, index
    raise ValueError("Invalid legacy GeM regional checkpoint page number.")


CONSIGNEE_WINDOWS = (3, 4, 7, 7, 9)
REGIONAL_QUERIES = (
    RegionalQuery("icu-ventilators-v2", "category", "home_medi_resp_posi_ic30503835"),
    RegionalQuery("pgimer-chandigarh", "ministry", "Post Graduate Institute of Medical Education and Research Chandigarh", HEALTH_MINISTRY),
    RegionalQuery("samba", "consignee", "Samba", "JAMMU & KASHMIR", CONSIGNEE_WINDOWS),
    RegionalQuery("punjab-health-systems", "buyer-state", "PUNJAB HEALTH SYSTEMS CORPORATION", "PUNJAB"),
    RegionalQuery("gmch-chandigarh", "buyer-state", "Government Medical College and Hospital", "CHANDIGARH"),
    RegionalQuery("gmc-nahan", "buyer-state", "Dr YASHWANT SINGH PARMAR MEDICAL COLLEGE NAHAN", "HIMACHAL PRADESH"),
    RegionalQuery("jk-medical-supplies", "buyer-state", "JK Medical Supplies Corporation", "JAMMU & KASHMIR"),
    RegionalQuery("haryana-medical-education", "buyer-state", "Directorate of Medical Education & Research", "HARYANA"),
    RegionalQuery("uttarakhand-health", "buyer-state", "Uttarakhand Health and Family Welfare Society Dehradun ", "UTTARAKHAND"),
    RegionalQuery("aiims", "ministry", "All India Institute of Medical Sciences (AIIMS)", HEALTH_MINISTRY, (3, 4)),
    RegionalQuery("syringe-pumps", "category", "home_medi_intr_in70778182_syri"),
    RegionalQuery("volumetric-pumps", "category", "home_medi_intr_in70778182_volu"),
    RegionalQuery("defibrillators", "category", "home_me11112750_pa13066875_elec_defi"),
    RegionalQuery("aed", "category", "home_medi_emer_mobi_auto"),
    RegionalQuery("multipara-high-end", "category", "home_medi_pa46613086_acut_hi06331207"),
    RegionalQuery("multipara-low-end", "category", "home_medi_pa46613086_acut_mu05214533"),
    RegionalQuery("patient-monitors", "category", "home_medi_pa46613086_acut_acut"),
    RegionalQuery("c-arm-v2", "category", "home_medi_me82145311_me36660418_carm"),
    RegionalQuery("mobile-c-arm", "category", "home_medi_me82145311_me36660418_mobi"),
    RegionalQuery("bathinda", "consignee", "BATHINDA", "PUNJAB", CONSIGNEE_WINDOWS),
    RegionalQuery("chandigarh", "consignee", "CHANDIGARH", "CHANDIGARH", CONSIGNEE_WINDOWS),
    RegionalQuery("bilaspur", "consignee", "BILASPUR", "HIMACHAL PRADESH", CONSIGNEE_WINDOWS),
    RegionalQuery("jhajjar", "consignee", "JHAJJAR", "HARYANA", CONSIGNEE_WINDOWS),
    RegionalQuery("dehradun", "consignee", "DEHRADUN", "UTTARAKHAND", CONSIGNEE_WINDOWS),
    RegionalQuery("boq-defibrillator", "boq", "Defibrillator"),
    RegionalQuery("boq-aed-hs1", "boq", "Philips Heart Start HS1 AED"),
    RegionalQuery("boq-medical-equipment", "boq", "MEDICAL EQUIPMENT"),
    RegionalQuery("cardiac-monitor-with-defibrillator", "category", "home_medi_emer_mobi_card"),
    RegionalQuery("defibrillator-cpr-pacing", "category", "home_medi_emer_mobi_de38262287"),
    RegionalQuery("multipara-high-end-v2", "category", "home_medi_pa46613086_acut_hi35377526"),
    RegionalQuery("multipara-high-end-legacy", "category", "home_medi_pa46613086_acut_hi27020520"),
    RegionalQuery("multipara-low-end-legacy", "category", "home_medi_pa46613086_acut_mult"),
    RegionalQuery("central-monitoring-station", "category", "home_medi_pa46613086_acut_ce66633281"),
    RegionalQuery("neonatal-ventilators", "category", "home_medi_resp_posi_ne40558627"),
    RegionalQuery("transport-ventilators", "category", "home_medi_resp_posi_tr17277278"),
    RegionalQuery("portable-ventilators-v2", "category", "home_medi_resp_posi_po37227350"),
    RegionalQuery("niv-ventilators", "category", "home_medi_resp_posi_nivv"),
    RegionalQuery("infusion-pump-combined", "category", "home_medi_intr_in70778182_intr"),
    RegionalQuery("multipara-high-end-alt", "category", "home_medi_pa46613086_acut_mu72134163"),
    # Appended Phase 12 missing official clinical categories (verified live in GeM categorybid).
    RegionalQuery("icu-ventilator-legacy", "category", "home_medi_resp_posi_icuv"),
    RegionalQuery("neonatal-ventilator-legacy", "category", "home_medi_resp_posi_neon"),
    RegionalQuery("portable-ventilator-legacy", "category", "home_medi_resp_posi_port"),
    RegionalQuery("transport-ventilator-legacy", "category", "home_medi_resp_posi_tran"),
    RegionalQuery("adult-paediatric-ventilator", "category", "home_medi_resp_posi_vent"),
    RegionalQuery("ventilator-generic", "category", "home_medi_resp_posi_ve77388422"),
    RegionalQuery("niv-bipap-ventilator", "category", "home_medi_resp_posi_noni"),
    RegionalQuery("c-arm-legacy", "category", "home_me11112750_me34755705_me07567488_carm"),
    RegionalQuery("cardiac-support-pump-defibrillator", "category", "home_medi_emer_mobi_noni"),
    # Appended Phase 12 generic & custom BOQ discovery queries (routed as unconfirmed candidates only).
    RegionalQuery("generic-medical-equipment", "generic-boq", "Medical Equipment"),
    RegionalQuery("generic-hospital-equipment", "generic-boq", "Hospital Equipment"),
    RegionalQuery("generic-icu-equipment", "generic-boq", "ICU Equipment"),
    RegionalQuery("generic-nicu", "generic-boq", "NICU"),
    RegionalQuery("generic-picu", "generic-boq", "PICU"),
    RegionalQuery("generic-critical-care", "generic-boq", "Critical Care"),
    RegionalQuery("generic-emergency-equipment", "generic-boq", "Emergency Equipment"),
    RegionalQuery("generic-trauma-centre", "generic-boq", "Trauma Centre"),
    RegionalQuery("generic-ot-equipment", "generic-boq", "OT Equipment"),
    RegionalQuery("generic-cardiac-equipment", "generic-boq", "Cardiac Equipment"),
    RegionalQuery("generic-anaesthesia", "generic-boq", "Anaesthesia"),
    RegionalQuery("generic-biomedical-equipment", "generic-boq", "Biomedical Equipment"),
    RegionalQuery("generic-custom-bid-goods", "generic-boq", "Custom Bid for Goods"),
    RegionalQuery("generic-boq-bids", "generic-boq", "BOQ"),
    # Appended Phase 12 buyer-anchored GeM discovery queries across priority target-region & national buyers.
    # Exact GeM Advanced Search ministry/buyer-state org names (verified live in org-list-adv) plus
    # keyword anchors for sub-campus/state-corporation bids with generic or misfiled categories.
    RegionalQuery("buyer-aiims-bathinda", "buyer-keyword", "AIIMS Bathinda", watchlist_buyer_key="aiims-bathinda"),
    RegionalQuery("buyer-aiims-vijaypur", "buyer-keyword", "AIIMS Vijaypur", watchlist_buyer_key="aiims-vijaypur-jammu"),
    RegionalQuery("buyer-aiims-bilaspur", "buyer-keyword", "AIIMS Bilaspur", watchlist_buyer_key="aiims-bilaspur"),
    RegionalQuery("buyer-aiims-rishikesh", "buyer-keyword", "AIIMS Rishikesh", watchlist_buyer_key="aiims-rishikesh"),
    RegionalQuery("buyer-pgimer", "buyer-keyword", "PGIMER", watchlist_buyer_key="pgimer-chandigarh"),
    RegionalQuery("buyer-gmch-chandigarh", "buyer-keyword", "GMCH Chandigarh", watchlist_buyer_key="gmch-32"),
    RegionalQuery("buyer-pgims-rohtak", "buyer-keyword", "PGIMS Rohtak", watchlist_buyer_key="pgims-rohtak"),
    RegionalQuery("buyer-skims", "buyer-state", "Sher-i-Kashmir Institute of Medical Sciences Srinagar", "JAMMU & KASHMIR", watchlist_buyer_key="skims-soura"),
    RegionalQuery("buyer-jkmscl", "buyer-keyword", "JKMSCL", watchlist_buyer_key="jkmscl"),
    RegionalQuery("buyer-phsc", "buyer-keyword", "PHSC", watchlist_buyer_key="phsc"),
    RegionalQuery("buyer-hmscl", "buyer-keyword", "HMSCL", watchlist_buyer_key="hmscl"),
    RegionalQuery("buyer-hpmscl", "buyer-keyword", "HPMSCL", watchlist_buyer_key="hpmscl"),
    RegionalQuery("buyer-hll", "ministry", "HLL Lifecare Limited", HEALTH_MINISTRY, watchlist_buyer_key="hll"),
    RegionalQuery("buyer-hites", "ministry", "HLL INFRA TECH SERVICES Limited", HEALTH_MINISTRY, watchlist_buyer_key="hites"),
    RegionalQuery("buyer-afms", "ministry", "DG Armed Forces Medical Service", DEFENCE_MINISTRY, watchlist_buyer_key="afms"),
    RegionalQuery("buyer-bfuhs-faridkot", "buyer-state", "Baba Farid University of Health Sciences Faridkot", "PUNJAB", watchlist_buyer_key="bfuhs-ggsmch-faridkot"),
    RegionalQuery("buyer-aims-mohali", "buyer-state", "Dr B R Ambedkar State Institute of Medical Science", "PUNJAB", watchlist_buyer_key="aims-mohali"),
    RegionalQuery("buyer-gmc-amritsar", "buyer-state", "Government Medical College Amritsar", "PUNJAB", watchlist_buyer_key="gmc-amritsar"),
    # Appended Phase 15 dedicated regional buyer-keyword discovery scopes (strictly append-only).
    RegionalQuery("buyer-pilbs-mohali", "buyer-keyword", "PILBS Mohali", watchlist_buyer_key="pilbs-mohali"),
    RegionalQuery("buyer-bbmb-nangal", "buyer-keyword", "Bhakra Beas", watchlist_buyer_key="bbmb-nangal"),
    RegionalQuery("buyer-mamc-agroha", "buyer-keyword", "Agroha", watchlist_buyer_key="mamc-agroha"),
    RegionalQuery("buyer-gmc-srinagar-garhwal", "buyer-keyword", "Garhwal", watchlist_buyer_key="gmc-srinagar-garhwal"),
    RegionalQuery("buyer-northern-railway-firozpur", "buyer-keyword", "Ferozepur", watchlist_buyer_key="northern-railway-firozpur"),
    # Appended Phase 16 state Health/Medical Education department scopes (organization='N/A' on GeM).
    RegionalQuery("dept-punjab-health", "buyer-state", "N/A", "PUNJAB", watchlist_buyer_key="punjab-civil-district-hospitals", department="Health and Family Welfare Department Punjab"),
    RegionalQuery("dept-haryana-health", "buyer-state", "N/A", "HARYANA", watchlist_buyer_key="haryana-dghs-civil-hospitals", department="Health Department Haryana"),
    RegionalQuery("dept-jk-health", "buyer-state", "N/A", "JAMMU & KASHMIR", watchlist_buyer_key="dhs-jk", department="Health and Medical Education Department Jammu and Kashmir"),
    RegionalQuery("dept-chandigarh-health", "buyer-state", "N/A", "CHANDIGARH", watchlist_buyer_key="chandigarh-health", department="Health Department Chandigarh"),
    RegionalQuery("dept-hp-health", "buyer-state", "N/A", "HIMACHAL PRADESH", watchlist_buyer_key="himachal-health-dmer", department="Health and Family Welfare Department Himachal Pradesh"),
    RegionalQuery("dept-uk-health", "buyer-state", "N/A", "UTTARAKHAND", watchlist_buyer_key="uttarakhand-base-district-hospitals", department="Medical Health and Family Welfare Department Uttarakhand"),
    # Appended Wave 3 explicit regional buyer-keyword coverage for remediated Uttarakhand, HP, and Chandigarh authorities (strictly append-only).
    RegionalQuery("buyer-uk-medical-education", "buyer-keyword", "Medical Education Uttarakhand", watchlist_buyer_key="dme-dghfw-uttarakhand"),
    RegionalQuery("buyer-uk-health-directorate", "buyer-keyword", "Medical Health Uttarakhand", watchlist_buyer_key="dme-dghfw-uttarakhand"),
    RegionalQuery("buyer-nhm-uttarakhand", "buyer-keyword", "NHM Uttarakhand", watchlist_buyer_key="nhm-uttarakhand"),
    RegionalQuery("buyer-gmc-doon", "buyer-keyword", "Doon Medical College", watchlist_buyer_key="gdmc-dehradun"),
    RegionalQuery("buyer-gmc-haldwani", "buyer-keyword", "Medical College Haldwani", watchlist_buyer_key="gmc-haldwani"),
    RegionalQuery("buyer-gmc-almora", "buyer-keyword", "Soban Singh Jeena", watchlist_buyer_key="gmc-almora"),
    RegionalQuery("buyer-hnbumu", "buyer-keyword", "HNBUMU", watchlist_buyer_key="hnbumu"),
    RegionalQuery("buyer-gmc-nahan", "buyer-keyword", "Medical College Nahan", watchlist_buyer_key="gmc-nahan"),
    RegionalQuery("buyer-nhm-himachal", "buyer-keyword", "NHM Himachal", watchlist_buyer_key="nhm-himachal"),
    RegionalQuery("buyer-gmc-hamirpur", "buyer-keyword", "Radhakrishnan Government Medical College", watchlist_buyer_key="gmc-hamirpur"),
    RegionalQuery("buyer-slbsgmch-nerchowk", "buyer-keyword", "Nerchowk", watchlist_buyer_key="slbsgmch-nerchowk"),
    RegionalQuery("buyer-gmsh-sector16", "buyer-keyword", "Multi Specialty Hospital Sector 16", watchlist_buyer_key="gmsh-16"),
    # Appended Wave 3 expanded critical-care / ICU / OT / neonatal / diagnostic equipment keywords (strictly append-only).
    RegionalQuery("kw-hfnc", "equipment-keyword", "HFNC"),
    RegionalQuery("kw-bipap", "equipment-keyword", "BiPAP"),
    RegionalQuery("kw-cpap", "equipment-keyword", "CPAP"),
    RegionalQuery("kw-multipara-patient-monitor", "equipment-keyword", "multipara patient monitor"),
    RegionalQuery("kw-central-monitoring-system", "equipment-keyword", "central monitoring system"),
    RegionalQuery("kw-icu-bed", "equipment-keyword", "ICU bed"),
    RegionalQuery("kw-anaesthesia-workstation", "equipment-keyword", "anaesthesia workstation"),
    RegionalQuery("kw-abg-analyzer", "equipment-keyword", "ABG analyzer"),
    RegionalQuery("kw-neonatal-incubator", "equipment-keyword", "neonatal incubator"),
    RegionalQuery("kw-radiant-warmer", "equipment-keyword", "radiant warmer"),
    RegionalQuery("kw-phototherapy-unit", "equipment-keyword", "phototherapy unit"),
    RegionalQuery("kw-ecg-machine", "equipment-keyword", "ECG machine"),
    RegionalQuery("kw-ultrasound", "equipment-keyword", "ultrasound"),
    RegionalQuery("kw-portable-xray", "equipment-keyword", "portable X-ray"),
    RegionalQuery("kw-suction-apparatus", "equipment-keyword", "suction apparatus"),
    RegionalQuery("kw-video-laryngoscope", "equipment-keyword", "video laryngoscope"),
    RegionalQuery("kw-oxygen-concentrator", "equipment-keyword", "oxygen concentrator"),
    RegionalQuery("kw-medical-gas-pipeline", "equipment-keyword", "medical gas pipeline"),
    RegionalQuery("kw-autoclave", "equipment-keyword", "autoclave"),
    RegionalQuery("kw-ot-table", "equipment-keyword", "OT table"),
    RegionalQuery("kw-ot-light", "equipment-keyword", "OT light"),
    RegionalQuery("kw-dialysis-machine", "equipment-keyword", "dialysis machine"),
    RegionalQuery("kw-crash-cart", "equipment-keyword", "crash cart"),
    # Appended Wave 3 (Agent 4) GeM buyer-keyword coverage for national & regional targets (strictly append-only).
    RegionalQuery("buyer-cmss", "buyer-keyword", "Central Medical Services Society", watchlist_buyer_key="cmss"),
    RegionalQuery("buyer-hscc", "buyer-keyword", "HSCC", watchlist_buyer_key="hscc"),
    RegionalQuery("buyer-aiims-awantipora", "buyer-keyword", "AIIMS Awantipora", watchlist_buyer_key="aiims-awantipora"),
    RegionalQuery("buyer-nhm-haryana", "buyer-keyword", "NHM Haryana", watchlist_buyer_key="nhm-haryana"),
    RegionalQuery("buyer-amru-hp", "buyer-keyword", "Atal Medical", watchlist_buyer_key=""),
    RegionalQuery("buyer-abvgmc-faridabad", "buyer-keyword", "ABVGMC Faridabad", watchlist_buyer_key=""),
    RegionalQuery("buyer-pduhs-karnal", "buyer-keyword", "Deen Dayal Upadhyaya University of Health Sciences", watchlist_buyer_key="pduhs-karnal"),
    RegionalQuery("buyer-gmc-udhampur", "buyer-keyword", "GMC Udhampur", watchlist_buyer_key="gmc-udhampur"),
    RegionalQuery("buyer-gmc-handwara", "buyer-keyword", "GMC Handwara", watchlist_buyer_key="gmc-handwara"),
    RegionalQuery("buyer-gmc-rudrapur", "buyer-keyword", "GMC Rudrapur", watchlist_buyer_key="gmc-rudrapur"),
    RegionalQuery("buyer-gmc-haridwar", "buyer-keyword", "GMC Haridwar", watchlist_buyer_key="gmc-haridwar"),
    RegionalQuery("buyer-gmc-pithoragarh", "buyer-keyword", "GMC Pithoragarh", watchlist_buyer_key="gmc-pithoragarh"),
    RegionalQuery("buyer-niper-mohali", "buyer-keyword", "NIPER Mohali", watchlist_buyer_key=""),
)
REGIONAL_BY_KEY = {query.key: (index, query) for index, query in enumerate(REGIONAL_QUERIES, 1)}
REGIONAL_WATCHLIST_KEYS: dict[str, str] = {
    "pgimer-chandigarh": "pgimer-chandigarh",
    "punjab-health-systems": "phsc",
    "gmch-chandigarh": "gmch-32",
    "gmc-nahan": "gmc-nahan",
    "jk-medical-supplies": "jkmscl",
    "haryana-medical-education": "dmer-haryana",
    "uttarakhand-health": "nhm-uttarakhand",
    **{query.key: query.watchlist_buyer_key for query in REGIONAL_QUERIES if query.watchlist_buyer_key},
}
KEYWORD_REGIONAL_FORMS: frozenset[str] = frozenset(("generic-boq", "buyer-keyword", "equipment-keyword"))
BID_NUMBER = re.compile(r"GEM/[0-9]{4}/[BR]/[0-9]{1,18}")
LISTING_ALIASES = {
    "PATIENT_MONITORS": r"\bcentral (?:patient )?monitoring (?:systems?|stations?)\b",
    "C_ARM": r"\bc[‐‑–—]arms?\b",
    "INFUSION_PUMPS": r"\binfusion workstations?\b",
}
MEDICAL_BUNDLE = re.compile(
    r"\b(?:intensive care(?: unit)?|ICU|NICU|PICU|CCU|critical[ -]care(?: block| unit)?|"
    r"emergency(?: department)?|trauma(?: centre| center)?|OT|operation theat(?:re|er)|"
    r"operating theat(?:re|er)|cardiac(?: care)?|ana?esthesia|biomedical)\s+(?:medical\s+)?"
    r"(?:equipments?|machinery|devices?|packages?|bundles?|BOQ|setup|turnkey)\b"
    r"|\b(?:hospital|medical|clinical|biomedical)\s+equipments?\s+(?:packages?|bundles?|BOQ)\b"
    r"|\b(?:supply|procurement|purchase)\s+(?:and installation\s+)?of\s+(?:various\s+)?"
    r"(?:medical|hospital|biomedical|radiology|operating theat(?:re|er)|operation theat(?:re|er)|"
    r"OT|ICU|NICU|PICU|critical[ -]care|emergency|trauma(?: centre| center)?|cardiac|ana?esthesia)\s+"
    r"(?:equipments?|packages?|bundles?|items?)\b"
    r"|\bBOQ\b.{0,40}\b(?:medical|hospital|biomedical|ICU|NICU|PICU|critical[ -]care|emergency|"
    r"trauma(?: centre| center)?|OT|cardiac|ana?esthesia)\s+(?:equipments?|packages?|items?)\b"
    r"|^(?:medical|hospital|biomedical)\s+equipments?(?: items)?\.?$",
    re.IGNORECASE,
)
OPAQUE_GENERIC_CATEGORY = re.compile(
    r"^(?:custom bid(?: for goods)?|boq(?: bid| title)?|bunch bid|"
    r"(?:medical|hospital|icu|nicu|picu|critical[ -]care|emergency|ot|biomedical)?"
    r"\s*(?:equipments?|machinery|items?|goods))$",
    re.IGNORECASE,
)
OPAQUE_GENERIC_TITLE = re.compile(
    r"^(?:|boq(?:[ _/-]*[0-9a-z]{1,8})?|custom bid(?: for goods)?|"
    r"tender(?:[ _/-]*[0-9a-z]{1,8})?|procurement(?: of)?(?: goods| items| equipments?)?|"
    r"(?:medical|hospital|icu|nicu|picu|critical[ -]care|emergency|trauma(?: centre| center)?|"
    r"ot|cardiac|ana?esthesia|biomedical)\s*(?:equipments?|items?|goods|boq|package|setup)?)$",
    re.IGNORECASE,
)
ROW_BUYER_FIELDS: tuple[str, ...] = (
    "ba_official_details_minName",
    "ba_official_details_deptName",
    "ba_official_details_orgName",
    "b_organization",
    "b_buyer_name",
)


def deep_query_discovery_layer(query_key: str) -> str:
    if query_key in BUYER_ANCHORED_DEEP_KEYS:
        return "buyer_watchlist"
    if query_key in GENERIC_BOQ_DEEP_KEYS:
        return "generic_boq"
    return "category"


def regional_query_discovery_layer(query: RegionalQuery) -> str:
    if query.form in {"category", "equipment-keyword"}:
        return "category"
    if query.form in {"boq", "generic-boq"}:
        return "generic_boq"
    return "buyer_watchlist"


def extract_row_buyer_text(row: dict) -> str:
    parts: list[str] = []
    for field in ROW_BUYER_FIELDS:
        raw = row.get(field)
        values = raw if isinstance(raw, list) else [raw]
        for value in values:
            if isinstance(value, str) and value.strip():
                cleaned = " ".join(unescape(value).split())
                if cleaned and cleaned not in parts:
                    parts.append(cleaned)
    return " | ".join(parts)


def is_opaque_generic_boq_or_custom_goods(row: dict, visible_fields: list[str]) -> bool:
    """Identify opaque Custom Bid for Goods / BOQ rows without non-medical exclusions.

    Used strictly when paired with a medical buyer-watchlist anchor so bids with
    opaque titles like 'Custom Bid for Goods / BOQ-04' are queued as unconfirmed
    candidates for document-level verification rather than silently missed.
    """
    combined = " ".join(part for part in visible_fields if part)
    if not combined or NON_QUALIFYING_PACKAGE.search(combined):
        return False
    category_field = visible_fields[0] if visible_fields else ""
    title_field = visible_fields[1] if len(visible_fields) > 1 else ""
    if not OPAQUE_GENERIC_CATEGORY.fullmatch(category_field):
        return False
    if not OPAQUE_GENERIC_TITLE.fullmatch(title_field):
        return False
    cat_id = first_value(row, "b_cat_id")
    is_boq = first_value(row, "bd_details_is_boq") in {True, 1, "1", "true", "True"}
    is_custom = first_value(row, "b_is_custom_item") in {True, 1, "1", "true", "True"}
    is_boq_cat = isinstance(cat_id, str) and "boq" in cat_id.lower()
    is_explicit_label = bool(re.search(r"\b(?:custom bid|boq)\b", combined, re.IGNORECASE))
    return is_boq or is_custom or is_boq_cat or is_explicit_label


def detect_repeated_page(
    seen_references: set[str],
    notices: list[dict],
    *,
    page_number: int,
) -> bool:
    """Detect repeated result pages (> 1) when every bid reference was already observed."""
    if page_number <= 1 or not notices or len(seen_references) < 2:
        return False
    page_refs = {n["reference"] for n in notices if isinstance(n.get("reference"), str) and n["reference"]}
    return bool(page_refs) and page_refs <= seen_references


class SearchControls(HTMLParser):
    def __init__(self):
        super().__init__()
        self.has_keyword = False
        self.has_submit = False
        self.has_ongoing = False
        self.fields = {}

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        control = attributes.get("id")
        if tag == "input" and control == "searchBid" and attributes.get("type") == "search":
            self.has_keyword = True
        if control == "searchBidRA" and tag in {"a", "button", "input"}:
            self.has_submit = True
        if tag == "input" and control == "ongoing_bids" and attributes.get("type") == "checkbox":
            self.has_ongoing = True
        if tag == "input" and attributes.get("type") == "hidden" and control in {"cname", "chash"}:
            self.fields[control] = attributes.get("value")


def search_token(html: str) -> str:
    if has_captcha(html):
        raise FetchError("CAPTCHA_REQUIRED", "GeM explicitly requested a CAPTCHA.")
    controls = SearchControls()
    controls.feed(html)
    default_filter = re.search(r"window\.filter\[['\"]bidStatusType['\"]\]\s*=\s*['\"]ongoing_bids['\"]", html)
    if not (controls.has_keyword and controls.has_submit and controls.has_ongoing and default_filter):
        raise FetchError("PARSE_ERROR", "GeM no longer exposes the verified ongoing-bid search controls.")
    token = controls.fields.get("chash")
    if controls.fields.get("cname") != CSRF_FIELD or not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
        raise FetchError("PARSE_ERROR", "GeM no longer exposes the verified public search session field.")
    if SEARCH not in html or not re.search(r"['\"]" + re.escape(CSRF_FIELD) + r"['\"]\s*:\s*['\"]" + token + r"['\"]", html):
        raise FetchError("PARSE_ERROR", "GeM no longer matches the verified public search submission.")
    return token


@dataclass
class _CachedGemSession:
    form_url: str
    opener: object
    cookie_jar: CookieJar | None
    headers: dict[str, str]
    html: str
    token: str | None
    created_at: float
    transport_fns: tuple[object, object, object]
    last_payload_sig: str | None = None


_SESSION_CACHE_LOCK = threading.Lock()
_SESSION_CACHE: dict[str, _CachedGemSession] = {}


def _build_gem_opener(cookie_jar: CookieJar | None = None):
    jar = cookie_jar if cookie_jar is not None else CookieJar()
    opener = build_opener(
        ProxyHandler({}),
        HTTPSHandler(context=TLS_CONTEXT),
        NoRedirect(),
        HTTPCookieProcessor(jar),
    )
    opener._gem_cookie_jar = jar
    return opener


def _close_opener_quietly(opener) -> None:
    close_fn = getattr(opener, "close", None)
    if callable(close_fn):
        try:
            close_fn()
        except Exception:
            pass


def _reset_gem_opener(opener):
    """Discard a potentially broken opener/handler and build a fresh strict-TLS opener."""
    jar = getattr(opener, "_gem_cookie_jar", None)
    if jar is None:
        return opener
    _close_opener_quietly(opener)
    return _build_gem_opener(jar)


def clear_gem_session_cache() -> None:
    """Discard all cached GeM form sessions, cookies, and openers."""
    with _SESSION_CACHE_LOCK:
        entries = list(_SESSION_CACHE.values())
        _SESSION_CACHE.clear()
    for entry in entries:
        _close_opener_quietly(entry.opener)


def _invalidate_gem_session(form_url: str, expected_entry: _CachedGemSession | None = None) -> None:
    removed = None
    with _SESSION_CACHE_LOCK:
        current = _SESSION_CACHE.get(form_url)
        if current is not None and (expected_entry is None or current is expected_entry):
            removed = _SESSION_CACHE.pop(form_url, None)
    if removed is not None:
        _close_opener_quietly(removed.opener)


def _invalidate_session_by_opener(opener) -> None:
    removed: list[_CachedGemSession] = []
    with _SESSION_CACHE_LOCK:
        for key, entry in list(_SESSION_CACHE.items()):
            if entry.opener is opener:
                removed.append(_SESSION_CACHE.pop(key))
    for entry in removed:
        _close_opener_quietly(entry.opener)


def _transport_fns() -> tuple[object, object, object]:
    return (request_body, anonymous_form, public_search_session)


def _same_transport(left: tuple[object, object, object], right: tuple[object, object, object]) -> bool:
    return all(a is b for a, b in zip(left, right))


def _disconnect_backoff_config() -> tuple[tuple[float, ...], bool]:
    # Preserve deterministic test overrides that monkeypatch public_http.DISCONNECT_BACKOFF.
    if public_http.DISCONNECT_BACKOFF != _PUBLIC_HTTP_DEFAULT_BACKOFF:
        return public_http.DISCONNECT_BACKOFF, False
    return DISCONNECT_BACKOFF, True


def read_response_body(response, limit: int, deadline: float) -> bytes:
    """Read and cleanly decompress gzip/deflate/identity GeM response bodies with byte limits."""
    return read_body(response, limit, deadline)


@measure("source_request")
def request_body(opener, request: Request, allowed_types: set[str], *, empty_404=None) -> bytes:
    repeatable = request.data is None or isinstance(request.data, (bytes, bytearray))
    base_delays, use_jitter = _disconnect_backoff_config()
    delays = base_delays if repeatable else ()
    active_opener = opener
    disconnected = False
    with host_request_slot(request.full_url):
        for attempt in range(len(delays) + 1):
            deadline = monotonic() + RESPONSE_TIMEOUT
            try:
                with active_opener.open(request, timeout=SOCKET_TIMEOUT) as response:
                    if response.headers.get("CF-Mitigated", "").lower() == "challenge":
                        raise access_error(response, HTML_LIMIT, deadline, response.status)
                    if response.status != 200 or response.headers.get_content_type() not in allowed_types:
                        raise FetchError("UNEXPECTED_RESPONSE", "GeM returned an unexpected response type.", http_status=response.status)
                    body = read_response_body(response, HTML_LIMIT, deadline)
                    if disconnected:
                        # Never keep a stale/reset opener in the session cache after a disconnect.
                        _invalidate_session_by_opener(opener)
                    return body
            except HTTPError as response:
                with response:
                    status = response.code
                    delay = retry_after(response.headers.get("Retry-After"))
                    if status == 429 or (status == 503 and delay is not None):
                        raise FetchError("RATE_LIMITED", "GeM requested a pause.", http_status=status, retry_after_seconds=delay) from None
                    if status in {401, 403, 407, 451} or response.headers.get("CF-Mitigated", "").lower() == "challenge":
                        raise access_error(response, HTML_LIMIT, deadline, status) from None
                    if status == 404 and request.get_method() == "POST" and (
                        request.full_url in {ADVANCED_SEARCH, SEARCH} or empty_404
                    ):
                        body = read_response_body(response, HTML_LIMIT, deadline)
                        if (empty_404 or is_empty_advanced_result)(body):
                            if disconnected:
                                _invalidate_session_by_opener(opener)
                            return body
                    if 300 <= status < 400:
                        raise FetchError("REDIRECT_DISALLOWED", "GeM redirected the verified search.", http_status=status) from None
                    raise FetchError("HTTP_ERROR", "GeM returned an HTTP error.", http_status=status, retry_after_seconds=delay) from None
            except (URLError, OSError, HTTPException) as error:
                if is_remote_disconnect(error):
                    disconnected = True
                    _invalidate_session_by_opener(opener)
                    if attempt < len(delays):
                        sleep_delay = float(delays[attempt])
                        if use_jitter and sleep_delay > 0:
                            sleep_delay += random.uniform(0.0, sleep_delay * DISCONNECT_JITTER_RATIO)
                        public_http.sleep(sleep_delay)
                        active_opener = _reset_gem_opener(active_opener)
                        continue
                if isinstance(error, ssl.SSLCertVerificationError) or isinstance(
                    getattr(error, "reason", None), ssl.SSLCertVerificationError
                ):
                    raise FetchError("TLS_VERIFICATION_FAILED", "The system did not trust the GeM TLS certificate.") from None
                if isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError):
                    raise FetchError("TIMEOUT", "GeM exceeded the request time limit.") from None
                log.warning("GeM connection failed for %s (%s).", safe_target(request.full_url), error_type_name(error))
                raise FetchError("NETWORK_ERROR", "The GeM connection failed.") from None


def anonymous_form(url):
    opener = _build_gem_opener()
    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"}
    body = request_body(opener, Request(url, headers={**headers, "Accept": "text/html"}), {"text/html"})
    try:
        html = body.decode("utf-8-sig")
    except UnicodeError:
        raise FetchError("PARSE_ERROR", "GeM returned an unreadable public search form.") from None
    if has_captcha(html):
        raise FetchError("CAPTCHA_REQUIRED", "GeM explicitly requested a CAPTCHA.")
    return opener, headers, html


def public_search_session():
    opener, headers, html = anonymous_form(LISTING)
    return opener, headers, html, search_token(html)


def _acquire_cached_session(
    form_url: str,
    *,
    payload_sig: str | None,
    force_refresh: bool = False,
) -> tuple[_CachedGemSession, bool]:
    """Return a cached (entry, reused=True) GeM form session or acquire a fresh one."""
    transport = _transport_fns()
    stale: _CachedGemSession | None = None
    if not force_refresh:
        with _SESSION_CACHE_LOCK:
            entry = _SESSION_CACHE.get(form_url)
            if entry is not None:
                valid = (
                    _same_transport(entry.transport_fns, transport)
                    and (monotonic() - entry.created_at) < SESSION_TTL_SECONDS
                    and (payload_sig is None or entry.last_payload_sig != payload_sig)
                )
                if valid:
                    return entry, True
                stale = _SESSION_CACHE.pop(form_url, None)
    else:
        with _SESSION_CACHE_LOCK:
            stale = _SESSION_CACHE.pop(form_url, None)
    if stale is not None:
        _close_opener_quietly(stale.opener)

    if form_url == LISTING:
        opener, headers, html, token = public_search_session()
    else:
        opener, headers, html = anonymous_form(form_url)
        token = None

    fresh = _CachedGemSession(
        form_url=form_url,
        opener=opener,
        cookie_jar=getattr(opener, "_gem_cookie_jar", None),
        headers=dict(headers),
        html=html,
        token=token,
        created_at=monotonic(),
        transport_fns=transport,
    )
    replaced: _CachedGemSession | None = None
    with _SESSION_CACHE_LOCK:
        replaced = _SESSION_CACHE.get(form_url)
        _SESSION_CACHE[form_url] = fresh
    if replaced is not None and replaced is not fresh:
        _close_opener_quietly(replaced.opener)
    return fresh, False


def _is_csrf_or_session_error(body: bytes) -> bool:
    if not body or is_empty_advanced_result(body):
        return False
    prefix = body[:4096].decode("utf-8", errors="ignore").lower()
    if "the action you have requested is not allowed" in prefix:
        return True
    try:
        parsed = json.loads(body)
    except (UnicodeError, ValueError, RecursionError):
        return False
    if isinstance(parsed, dict) and parsed.get("status") == 0:
        code = parsed.get("code")
        msg = str(parsed.get("message") or "").lower()
        if code in {403, 419} or any(
            term in msg for term in ("csrf", "session expired", "invalid token", "token mismatch", "not allowed")
        ):
            return True
    return False


def _should_refresh_cached_session_on_error(error: BaseException) -> bool:
    if is_remote_disconnect(error):
        return True
    if isinstance(error, FetchError):
        if error.error_code in {"CAPTCHA_REQUIRED", "RATE_LIMITED"}:
            return False
        if error.http_status in {403, 419}:
            return True
        if error.error_code == "NETWORK_ERROR":
            return True
    return False


def is_empty_advanced_result(body):
    try:
        reply = json.loads(body)
    except (UnicodeError, ValueError, RecursionError):
        return False
    return (isinstance(reply, dict) and type(reply.get("status")) is int and reply["status"] == 0
            and reply.get("code") == 404 and reply.get("message") == "No data found")


def advanced_payload(query, start, end, ordinal):
    if query.form == "category":
        return {"searchType": "bidNumber", "bidNumber": "", "category": query.value,
                "bidEndFrom": start, "bidEndTo": end, "page": ordinal}
    if query.form == "consignee":
        return {"searchType": "con", "state_name_con": query.parent, "city_name_con": query.value,
                "bidEndFromCon": start, "bidEndToCon": end, "page": ordinal}
    if query.form == "boq":
        return {"searchType": "boq", "boqtitle_con": query.value, "bidvalue": "",
                "bidEndFromBoq": start, "bidEndToBoq": end, "page": ordinal}
    return {"searchType": "ministry-search", "ministry": query.parent if query.form == "ministry" else "",
            "buyerState": query.parent if query.form == "buyer-state" else "", "organization": query.value,
            "department": query.department, "bidEndFromMin": start, "bidEndToMin": end, "page": ordinal}


def advanced_token(html, query, payload):
    fields = set(re.findall(r"""payload\[['"](\w+)['"]\]\s*=\s*document\.getElementById\(""", html))
    matches = set(re.findall(r"""['"]""" + CSRF_FIELD + r"""['"]\s*:\s*['"]([0-9a-f]{32})['"]""", html))
    if (not set(payload).difference({"searchType", "page"}) <= fields or len(matches) != 1
            or f"searchBid('{payload['searchType']}')" not in html or ADVANCED_SEARCH not in html
            or "dateFormat: 'yy-mm-dd'" not in html or "payload['page'] = window.currentPage" not in html
            or not re.search(r"onPageClick\s*:\s*function\s*\(pageNumber\)\s*\{\s*window\.currentPage\s*=\s*pageNumber;\s*loadBids\(payload\)", html)):
        raise FetchError("PARSE_ERROR", "GeM changed the reviewed public advanced search form or pagination.")
    if query.form == "category":
        category = re.search(r'<select\b[^>]*\bid="categorybid"[^>]*>(.*?)</select>', html, re.DOTALL)
        if not category or f'<option value="{query.value}"' not in category.group(1):
            raise FetchError("PARSE_ERROR", "GeM no longer offers the planned equipment category.")
    elif query.form == "consignee":
        if not all(f"{ORIGIN}/{path}" in html for path in ("state-list-adv", "city-list-adv")):
            raise FetchError("PARSE_ERROR", "GeM changed the public consignee location controls.")
    elif query.form == "boq":
        if BOQ_OPTIONS not in html or 'id="boqtitle_con"' not in html:
            raise FetchError("PARSE_ERROR", "GeM changed the public BOQ title controls.")
    elif not all(f"{ORIGIN}/{path}" in html for path in ("ministry-list-adv", "org-list-adv")):
        raise FetchError("PARSE_ERROR", "GeM changed the public ministry and organization controls.")
    return matches.pop()


def submit_advanced(query, start, end, ordinal):
    check_robots(ADVANCED, ROBOTS)
    check_robots(ADVANCED_SEARCH, ROBOTS)
    payload = advanced_payload(query, start.isoformat(), end.isoformat(), ordinal)
    payload_sig = json.dumps(payload, sort_keys=True)
    entry, reused = _acquire_cached_session(ADVANCED, payload_sig=payload_sig)
    try:
        token = advanced_token(entry.html, query, payload)
    except FetchError:
        if reused:
            _invalidate_gem_session(ADVANCED, expected_entry=entry)
            entry, reused = _acquire_cached_session(ADVANCED, payload_sig=payload_sig, force_refresh=True)
            try:
                token = advanced_token(entry.html, query, payload)
            except FetchError:
                _invalidate_gem_session(ADVANCED, expected_entry=entry)
                raise
        else:
            _invalidate_gem_session(ADVANCED, expected_entry=entry)
            raise

    try:
        body = post_search(entry.opener, entry.headers, token, ADVANCED, ADVANCED_SEARCH, payload)
        if reused and _is_csrf_or_session_error(body):
            raise FetchError("HTTP_ERROR", "GeM rejected the cached advanced search session token.", http_status=419)
        with _SESSION_CACHE_LOCK:
            entry.token = token
            entry.last_payload_sig = payload_sig
        return body
    except (FetchError, URLError, OSError, HTTPException) as error:
        _invalidate_gem_session(ADVANCED, expected_entry=entry)
        if not reused or not _should_refresh_cached_session_on_error(error):
            raise
        fresh, _ = _acquire_cached_session(ADVANCED, payload_sig=payload_sig, force_refresh=True)
        try:
            fresh_token = advanced_token(fresh.html, query, payload)
            body = post_search(fresh.opener, fresh.headers, fresh_token, ADVANCED, ADVANCED_SEARCH, payload)
        except Exception:
            _invalidate_gem_session(ADVANCED, expected_entry=fresh)
            raise
        with _SESSION_CACHE_LOCK:
            fresh.token = fresh_token
            fresh.last_payload_sig = payload_sig
        return body


def _validate_search_form(html: str, page_number: int | None, require_end_clock: bool) -> None:
    if page_number is not None and not (
        re.search(r"postdata\[['\"]page['\"]\]\s*=\s*page\b", html)
        and re.search(r"onPageClick\s*:\s*function\s*\(pageNumber\)\s*\{[^}]*\bloadBids\(pageNumber\)", html)
    ):
        raise FetchError("PARSE_ERROR", "GeM no longer exposes the verified result page controls.")
    if require_end_clock and not (
        re.search(r"end_date_js\s*=\s*new Date\(bidData\.final_end_date_sort\)", html)
        and re.search(r"end_date_js\.getUTCDate\(\).*?end_date_js\.getUTCMonth\(\).*?end_date_js\.getUTCFullYear\(\)", html)
        and re.search(r"end_date_js\.toLocaleTimeString\([^\n]*timeZone:\s*['\"]UTC['\"]", html)
    ):
        raise FetchError("PARSE_ERROR", "GeM's public closing-time display no longer matches the reviewed format.")


def submit_search(keyword: str, page_number: int | None = None, *, require_end_clock: bool = False,
                  exact: bool = False, session=None) -> bytes:
    payload = {
        "param": {"searchBid": keyword, "searchType": "exact" if exact else "fullText"},
        "filter": {
            "bidStatusType": "ongoing_bids",
            "byType": "all",
            "highBidValue": "",
            "byEndDate": {"from": "", "to": ""},
            "sort": "Bid-End-Date-Oldest",
        },
    }
    if page_number is not None and page_number > 1:
        payload["page"] = page_number

    if session is not None:
        opener, headers, html, token = session
        _validate_search_form(html, page_number, require_end_clock)
        return post_search(opener, headers, token, LISTING, SEARCH, payload)

    payload_sig = json.dumps(payload, sort_keys=True)
    entry, reused = _acquire_cached_session(LISTING, payload_sig=payload_sig)
    try:
        _validate_search_form(entry.html, page_number, require_end_clock)
    except FetchError:
        _invalidate_gem_session(LISTING, expected_entry=entry)
        raise

    try:
        body = post_search(entry.opener, entry.headers, entry.token, LISTING, SEARCH, payload)
        if reused and _is_csrf_or_session_error(body):
            raise FetchError("HTTP_ERROR", "GeM rejected the cached search session token.", http_status=419)
        with _SESSION_CACHE_LOCK:
            entry.last_payload_sig = payload_sig
        return body
    except (FetchError, URLError, OSError, HTTPException) as error:
        _invalidate_gem_session(LISTING, expected_entry=entry)
        if not reused or not _should_refresh_cached_session_on_error(error):
            raise
        fresh, _ = _acquire_cached_session(LISTING, payload_sig=payload_sig, force_refresh=True)
        try:
            _validate_search_form(fresh.html, page_number, require_end_clock)
            body = post_search(fresh.opener, fresh.headers, fresh.token, LISTING, SEARCH, payload)
        except Exception:
            _invalidate_gem_session(LISTING, expected_entry=fresh)
            raise
        with _SESSION_CACHE_LOCK:
            fresh.last_payload_sig = payload_sig
        return body


def post_search(opener, headers, token, form, endpoint, payload):
    request = Request(endpoint, data=urlencode({"payload": json.dumps(payload), CSRF_FIELD: token}).encode(), headers={
        **headers,
        "Accept": "application/json, text/html",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Origin": ORIGIN,
        "Referer": form,
        "X-Requested-With": "XMLHttpRequest",
    })
    return request_body(opener, request, {"application/json", "text/html"})


def first_value(row: dict, name: str):
    value = row.get(name)
    if isinstance(value, list):
        return value[0] if value else None
    return value


def decimal(value) -> str:
    if type(value) is int:
        value = str(value)
    if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,17}", value):
        return value
    raise ValueError("Invalid GeM numeric identifier.")


def listed_date(value) -> tuple[str | None, str | None]:
    if value is None:
        return None, None
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|[+-][0-9]{2}:[0-9]{2})", value,
    ):
        raise ValueError("Invalid GeM date.")
    date = datetime.fromisoformat(value)
    # The listing displays the calendar date of this timestamp in UTC.
    return date.astimezone(timezone.utc).date().isoformat(), value


BROAD_NON_MEDICAL_HIERARCHY_LEVELS: frozenset[str] = frozenset((
    "government of punjab",
    "government of haryana",
    "government of uttarakhand",
    "government of himachal pradesh",
    "government of jammu and kashmir",
    "chandigarh administration",
    "ministry of power",
    "ministry of railways",
    "ministry of defence",
    "ministry of labour and employment",
    "department of atomic energy",
    "northern railway",
))
MEDICAL_UNIT_HINT = re.compile(
    r"\b(?:hospital|medical|clinical|dispensary|health(?:\s+care|\s+centre|\s+center|\s+unit)?|"
    r"icu|nicu|picu|trauma|cardiac|surgical|pharmacy)\b",
    re.IGNORECASE,
)


def _buyer_text_compatible_with_anchor(buyer_text: str, anchor_buyer_key: str) -> bool:
    buyer = WATCHLIST_BY_KEY.get(anchor_buyer_key)
    if buyer is None:
        return False
    if not buyer_text:
        return buyer.medical_dedicated
    for guard in buyer.exclude_patterns:
        if re.search(guard, buyer_text, re.IGNORECASE):
            return False
    lowered = buyer_text.casefold()
    levels = buyer.department_hierarchy[-1:] if not buyer.medical_dedicated else buyer.department_hierarchy
    for level in levels:
        cleaned = re.sub(r"\s*\([^)]*\)\s*", " ", level).strip().casefold()
        if cleaned and cleaned not in BROAD_NON_MEDICAL_HIERARCHY_LEVELS and cleaned in lowered:
            return True
    return False


@measure("listing_parsing")
def parse_result_page(
    body: str,
    page_number: int,
    *,
    include_portal_identity=False,
    document_link=None,
    discovery_layer: str | None = None,
    query_key: str | None = None,
    anchor_buyer_key: str | None = None,
    anchor_query_value: str | None = None,
    strict_anchor: bool = False,
) -> tuple[list[dict], int]:
    if discovery_layer is not None and discovery_layer not in DISCOVERY_LAYERS:
        raise ValueError("Invalid GeM discovery layer.")
    envelope = json.loads(body)
    if not isinstance(envelope, dict) or type(envelope.get("status")) is not int or envelope["status"] != 1:
        raise ValueError("Unsuccessful GeM envelope.")
    if type(envelope.get("code")) is not int or envelope["code"] != 200:
        raise ValueError("Unsuccessful GeM search.")
    results = envelope.get("response")
    results = results.get("response") if isinstance(results, dict) else None
    if not isinstance(results, dict):
        raise ValueError("Missing GeM search results.")
    total, offset, rows = results.get("numFound"), results.get("start"), results.get("docs")
    if type(total) is not int or total < 0 or type(offset) is not int or offset != (page_number - 1) * PAGE_SIZE:
        raise ValueError("Invalid GeM page counts or offset.")
    if not isinstance(rows, list) or len(rows) != min(max(total - offset, 0), PAGE_SIZE):
        raise ValueError("Incomplete GeM result page.")

    notices = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid GeM search row.")
        reference = first_value(row, "b_bid_number")
        if not isinstance(reference, str) or not BID_NUMBER.fullmatch(reference):
            raise ValueError("Invalid GeM bid number.")
        # The status lookup must never confirm a bid the public card labels cancelled.
        if include_portal_identity and str(first_value(row, "b_status")) in {"3", "5"}:
            continue
        identifier = decimal(first_value(row, "b_id"))
        bid_type = decimal(first_value(row, "b_bid_type"))
        if bid_type == "5":
            document = "showdirectradocumentPdf"
        elif bid_type == "2":
            evaluation = first_value(row, "b_eval_type")
            if type(evaluation) is int:
                evaluation = str(evaluation)
            if not isinstance(evaluation, str) or not re.fullmatch(r"[0-9]{1,6}", evaluation):
                raise ValueError("Invalid GeM auction evaluation type.")
            document = "list-ra-schedules" if int(evaluation) > 0 else "showradocumentPdf"
        else:
            document = "showbidDocument"
        category = first_value(row, "b_category_name")
        title = first_value(row, "bbt_title")
        if not isinstance(category, str) or (title is not None and not isinstance(title, str)):
            raise ValueError("Invalid GeM listed equipment text.")
        visible_fields = [" ".join(unescape(value).split()) for value in (category, title or "")]
        visible_text = " ".join(visible_fields)
        categories = matches_for(visible_text)
        for group, alias in LISTING_ALIASES.items():
            if group not in categories and re.search(alias, visible_text, re.IGNORECASE):
                categories.append(group)
        full_category = first_value(row, "bd_category_name")
        if isinstance(full_category, str) and full_category.strip():
            full_category_clean = " ".join(unescape(full_category).split())
            for group in matches_for(full_category_clean):
                if group not in categories:
                    categories.append(group)
            for group in ("C_ARM", "INFUSION_PUMPS"):
                if group not in categories and re.search(LISTING_ALIASES[group], full_category_clean, re.IGNORECASE):
                    categories.append(group)
        start_date, start_timestamp = listed_date(first_value(row, "final_start_date_sort"))
        end_date, end_timestamp = listed_date(first_value(row, "final_end_date_sort"))
        buyer_text = extract_row_buyer_text(row)
        watchlist_match = match_watchlist_buyer(buyer_text) if buyer_text else None
        if visible_text.strip() and (
            watchlist_match is None or watchlist_match["delivery_scope"] == "pan_india"
        ):
            visible_match = match_watchlist_buyer(visible_text)
            if visible_match is not None and (
                watchlist_match is None or visible_match["delivery_scope"] != "pan_india"
            ):
                watchlist_match = visible_match
        if watchlist_match is None and anchor_buyer_key and (
            strict_anchor or _buyer_text_compatible_with_anchor(buyer_text, anchor_buyer_key)
        ):
            watchlist_match = anchor_watchlist_match(anchor_buyer_key, query_value=anchor_query_value)
        notice = {
            "key": stable_hash("gem-bid", reference),
            "reference": reference,
            "url": document_link(row, document, identifier) if document_link else f"{ORIGIN}/{document}/{identifier}",
            "categories": categories,
            "listed_start_date": start_date,
            "listed_end_date": end_date,
            "source_start_timestamp": start_timestamp,
            "source_end_timestamp": end_timestamp,
        }
        if include_portal_identity:
            notice.update(gem_bid_id=identifier, gem_bid_type=bid_type)
        if discovery_layer is not None:
            notice["discovery_layer"] = discovery_layer
        if query_key is not None:
            notice["discovery_query"] = query_key
        if buyer_text:
            notice["listed_buyer_department"] = buyer_text
        if watchlist_match is not None:
            notice["watchlist_match"] = watchlist_match
        if not categories:
            if not NON_QUALIFYING_PACKAGE.search(visible_text) and any(
                MEDICAL_BUNDLE.search(field) or is_generic_medical_package(field)
                for field in (*visible_fields, visible_text)
            ):
                notice["potential_medical"] = True
                if discovery_layer is not None:
                    notice["candidate_reason"] = "generic_medical_bundle"
            elif (
                watchlist_match is not None
                and (watchlist_match["region_group"] != "national" or strict_anchor)
                and (
                    watchlist_match.get("medical_dedicated", True)
                    or bool(MEDICAL_UNIT_HINT.search(f"{buyer_text} {visible_text}"))
                )
                and is_opaque_generic_boq_or_custom_goods(row, visible_fields)
            ):
                notice["potential_medical"] = True
                notice["candidate_reason"] = "buyer_watchlist_generic_boq"
        notices.append(notice)
    return notices, total


def parse_listing(body: str) -> list[dict]:
    notices, _ = parse_result_page(body, 1)
    return notices


class GeMAdapter(ListingAdapter):
    deep_replaces_quick = True
    query_numbers = {key: number for number, key in enumerate(DEEP_SEARCH_TERMS, start=1)}

    def __init__(self):
        configured_cap = os.getenv("CRITICALCARE_GEM_DEEP_PAGE_CAP", str(DEFAULT_DEEP_CAP))
        if not re.fullmatch(r"[1-9][0-9]?", configured_cap) or int(configured_cap) > MAX_DEEP_CAP:
            raise ValueError(f"CRITICALCARE_GEM_DEEP_PAGE_CAP must be an integer from 1 to {MAX_DEEP_CAP}.")
        self.deep_page_cap = int(configured_cap)
        self.quick_pages = tuple(PageSpec(key, number, LISTING) for number, key in enumerate(SEARCH_TERMS, start=1))
        self._seen_query_refs: dict[str, set[str]] = {}
        super().__init__("gem", self.quick_pages, parse_listing,
                         "gem-ongoing-keywords-v3", SCOPE)

    def _record_and_check_pagination(self, scope: str, ordinal: int, notices: list[dict]) -> None:
        if ordinal > 1 and not notices:
            raise FetchError(
                "RESULT_SET_CHANGED",
                "GeM returned an unexpected empty result page after page 1. Recheck this search.",
            )
        refs = {n["reference"] for n in notices if isinstance(n.get("reference"), str) and n["reference"]}
        if ordinal == 1:
            if len(refs) >= 2:
                if len(self._seen_query_refs) >= 256 and scope not in self._seen_query_refs:
                    self._seen_query_refs.pop(next(iter(self._seen_query_refs)))
                self._seen_query_refs[scope] = set(refs)
            else:
                self._seen_query_refs.pop(scope, None)
            return
        prior = self._seen_query_refs.get(scope)
        if prior and detect_repeated_page(prior, notices, page_number=ordinal):
            raise FetchError(
                "RESULT_SET_CHANGED",
                "GeM repeated previously seen bid results on a later page. Recheck this search.",
            )
        if prior is not None and len(refs) >= 2:
            prior.update(refs)

    def plan(self) -> list[PageSpec]:
        return list(self.quick_pages)

    def plan_deep(self) -> list[PageSpec]:
        return [self.deep_page(key, 1, self.deep_page_cap) for key in DEEP_SEARCH_TERMS]

    def plan_comprehensive(self, start: date | None = None) -> list[PageSpec]:
        first_day = start or datetime.now(ZoneInfo("Asia/Kolkata")).date()
        pages = []
        for query in REGIONAL_QUERIES:
            begin = first_day
            for window, length in enumerate(query.windows):
                end = begin + timedelta(days=length - 1)
                pages.append(self.regional_page(query, window, begin, end, 1))
                begin = end + timedelta(days=1)
        return pages

    @staticmethod
    def regional_page(query, window, start, end, ordinal):
        index, _ = REGIONAL_BY_KEY[query.key]
        key = f"deep:regional-{query.key}:w{window}:{start.isoformat()}:{end.isoformat()}:{ordinal}"
        url = LISTING if query.form in KEYWORD_REGIONAL_FORMS else ADVANCED
        return PageSpec(key, encode_regional_page_number(ordinal, window, index), url)

    @classmethod
    def regional_position(cls, page):
        if page is None or page.url not in {ADVANCED, LISTING}:
            return None
        match = re.fullmatch(
            r"deep:regional-([a-z0-9-]+):w([0-9]{1,2}):(\d{4}-\d{2}-\d{2}):(\d{4}-\d{2}-\d{2}):([1-9][0-9]*)",
            page.key,
            re.ASCII,
        )
        if not match:
            return None
        key, window, start, end, ordinal = match.groups()
        if key not in REGIONAL_BY_KEY:
            return None
        index, query = REGIONAL_BY_KEY[key]
        try:
            start, end = date.fromisoformat(start), date.fromisoformat(end)
            window, ordinal = int(window), int(ordinal)
            expected = cls.regional_page(query, window, start, end, ordinal)
        except ValueError:
            return None
        accepted_numbers = {expected.number}
        legacy_number = legacy_regional_page_number(ordinal, window, index)
        if legacy_number is not None:
            accepted_numbers.add(legacy_number)
        if (window >= len(query.windows) or (end - start).days + 1 != query.windows[window]
                or (query.form in KEYWORD_REGIONAL_FORMS and ordinal > MAX_DEEP_CAP)
                or page.key != expected.key or page.url != expected.url
                or page.number not in accepted_numbers):
            return None
        return query, window, start, end, ordinal

    @classmethod
    def deep_page(cls, key: str, ordinal: int, cap: int | None) -> PageSpec:
        # Keep query numbers append-only. Page numbers interleave searches at the same depth.
        prefix = f"deep:{key}:cap{cap}" if cap is not None else f"deep:{key}"
        return PageSpec(f"{prefix}:{ordinal}", 100 * ordinal + cls.query_numbers[key], LISTING)

    @classmethod
    def deep_position(cls, page: PageSpec | None):
        if page is None:
            return None
        match = re.fullmatch(r"deep:([a-z0-9-]+):(?:cap([1-9][0-9]?):)?([1-9][0-9]?)", page.key)
        if not match:
            return None
        key, configured_cap, position = match.groups()
        cap = int(configured_cap) if configured_cap else None
        ordinal = int(position)
        if (key in cls.query_numbers and ordinal <= (cap or MAX_DEEP_CAP) <= MAX_DEEP_CAP
                and page == cls.deep_page(key, ordinal, cap)):
            return key, ordinal, cap
        return None

    def accepts_page(self, page: PageSpec | None) -> bool:
        return page in self.quick_pages or self.deep_position(page) is not None or self.regional_position(page) is not None

    def fetch(self, page: PageSpec) -> FetchedPage:
        regional = self.regional_position(page)
        if regional:
            return self.fetch_regional(page, *regional)
        position = self.deep_position(page)
        if page not in self.quick_pages and position is None:
            raise FetchError("UNSUPPORTED_PAGE", "The requested page is outside the verified GeM searches.")
        check_robots(LISTING, ROBOTS)
        check_robots(SEARCH, ROBOTS)
        checkpoint_cap = None
        if position is None:
            query_key, ordinal, cap = page.key, 1, 1
            term = SEARCH_TERMS[query_key]
            body = submit_search(term)
        else:
            query_key, ordinal, checkpoint_cap = position
            # Older runs used the original default without storing it in the key.
            cap = checkpoint_cap if checkpoint_cap is not None else max(DEFAULT_DEEP_CAP, ordinal)
            term = DEEP_SEARCH_TERMS[query_key]
            body = submit_search(term, ordinal)
        layer = deep_query_discovery_layer(query_key)
        anchor_buyer = BUYER_ANCHORED_DEEP_KEYS.get(query_key)
        if is_empty_advanced_result(body):
            if ordinal != 1:
                raise FetchError("RESULT_SET_CHANGED", "GeM no longer returns a previously reported result page. Recheck this search.")
            notices, total = [], 0
        else:
            try:
                notices, total = parse_result_page(
                    body.decode("utf-8-sig"),
                    ordinal,
                    discovery_layer=layer,
                    query_key=query_key,
                    anchor_buyer_key=anchor_buyer,
                    anchor_query_value=term,
                )
            except (ValueError, OverflowError, RecursionError):
                if has_captcha(body.decode("utf-8", errors="replace")):
                    raise FetchError("CAPTCHA_REQUIRED", "GeM explicitly requested a CAPTCHA.") from None
                raise FetchError("PARSE_ERROR", "GeM returned an unverified page of search results.") from None
        self._record_and_check_pagination(f"deep:{query_key}", ordinal, notices)
        reported_pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
        followups = tuple(self.deep_page(query_key, later, checkpoint_cap)
                          for later in range(ordinal + 1, min(reported_pages, cap) + 1))
        scope_limit = None
        if reported_pages > cap:
            scope_limit = f"GeM search scope covers the first {cap} result page(s) per query."
        return FetchedPage(notices, len(body), sha256(body).hexdigest(), page, followups, total, scope_limit)

    def fetch_regional(self, page, query, window, start, end, ordinal):
        layer = regional_query_discovery_layer(query)
        anchor_buyer = REGIONAL_WATCHLIST_KEYS.get(query.key)
        scope = f"regional:{query.key}:w{window}:{start.isoformat()}:{end.isoformat()}"
        if query.form in KEYWORD_REGIONAL_FORMS:
            check_robots(LISTING, ROBOTS)
            check_robots(SEARCH, ROBOTS)
            body = submit_search(query.value, ordinal)
            if is_empty_advanced_result(body):
                if ordinal != 1:
                    raise FetchError("RESULT_SET_CHANGED", "GeM no longer returns a previously reported result page. Recheck this search.")
                notices, total = [], 0
            else:
                try:
                    notices, total = parse_result_page(
                        body.decode("utf-8-sig"),
                        ordinal,
                        discovery_layer=layer,
                        query_key=query.key,
                        anchor_buyer_key=anchor_buyer,
                        anchor_query_value=query.value,
                    )
                except (ValueError, OverflowError, RecursionError):
                    if has_captcha(body.decode("utf-8", errors="replace")):
                        raise FetchError("CAPTCHA_REQUIRED", "GeM explicitly requested a CAPTCHA.") from None
                    raise FetchError("PARSE_ERROR", "GeM returned an unverified keyword discovery page.") from None
            self._record_and_check_pagination(scope, ordinal, notices)
            cap = self.deep_page_cap
            reported_pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
            followups = (self.regional_page(query, window, start, end, ordinal + 1),) if ordinal < min(reported_pages, cap) else ()
            scope_limit = (
                f"GeM {layer.replace('_', ' ')} search scope covers the first {cap} result page(s) per query."
                if reported_pages > cap else None
            )
            return FetchedPage(notices, len(body), sha256(body).hexdigest(), page, followups, total, scope_limit)

        body = submit_advanced(query, start, end, ordinal)
        if is_empty_advanced_result(body):
            if ordinal != 1:
                raise FetchError("RESULT_SET_CHANGED", "GeM no longer returns a previously reported result page. Recheck this search.")
            notices, total = [], 0
        else:
            try:
                notices, total = parse_result_page(
                    body.decode("utf-8-sig"),
                    ordinal,
                    discovery_layer=layer,
                    query_key=query.key,
                    anchor_buyer_key=anchor_buyer,
                    anchor_query_value=query.value,
                    strict_anchor=query.form in {"ministry", "buyer-state"},
                )
                if any(not n["listed_end_date"] or not start.isoformat() <= n["listed_end_date"] <= end.isoformat()
                       for n in notices):
                    raise ValueError("GeM returned results outside the submitted closing window.")
            except (ValueError, OverflowError, RecursionError):
                if has_captcha(body.decode("utf-8", errors="replace")):
                    raise FetchError("CAPTCHA_REQUIRED", "GeM explicitly requested a CAPTCHA.") from None
                raise FetchError("PARSE_ERROR", "GeM returned an unverified advanced search page or closing date.") from None
        self._record_and_check_pagination(scope, ordinal, notices)
        followups = ()
        if ordinal * PAGE_SIZE < total:
            followups = (self.regional_page(query, window, start, end, ordinal + 1),)
        return FetchedPage(notices, len(body), sha256(body).hexdigest(), page, followups, total)
