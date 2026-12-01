"""Exact official routes and bounded document or source lookups for verification."""
from datetime import datetime
from hashlib import sha256
from pathlib import PurePosixPath
import re
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from critical_app.adapters import gem
from critical_app.adapters.bilaspur import BilaspurAdapter
from critical_app.adapters.chamba import SOURCE as CHAMBA_SOURCE, chamba_attachment
from critical_app.adapters.gem_corrigenda import check_corrigendum
from critical_app.adapters.gem_global import GEM_GLOBAL_ORIGINAL
from critical_app.adapters.gem_public_status import ongoing_response
from critical_app.adapters.hll import HOST as HLL_HOST, first_party_url as hll_file_url
from critical_app.adapters.jkmscl import LISTING as JKMSCL_LISTING, SOURCE_KEY as JKMSCL_SOURCE, document_url as jkmscl_document_url
from critical_app.adapters.institutional import (
    IGMC_SOURCE, IGMC_URL, UHSR_SOURCE, UHSR_URL, igmc_document, uhsr_document_url,
)
from critical_app.adapters.public_http import check_robots, has_captcha, public_get
from critical_app.adapters.punjab_institutions import ICMR, NHM, PATIALA, document_route as punjab_document_route
from critical_app.adapters.rishikesh import LISTING as RISHIKESH_LISTING, RishikeshAdapter, document_url as rishikesh_document
from critical_app.adapters.shkm import SOURCE as SHKM_SOURCE, shkm_document
from critical_app.adapters.types import FetchError
from critical_app.amendment_documents import UPLOAD_HOST, upload_reference
from critical_app.delivery_geography import classify_delivery
from critical_app.document_extract import MAX_DOCUMENT_BYTES

IST = ZoneInfo("Asia/Kolkata")
BILASPUR_LISTINGS = {page.url: page for page in BilaspurAdapter().pages}
BILASPUR = {"aiimsbilaspur.edu.in", "www.aiimsbilaspur.edu.in"}
INSTITUTION_LISTINGS = {"bilaspur_listing": "aiims-bilaspur", "rishikesh_listing": "aiims-rishikesh"}
AUTOMATIC_SOURCES = (
    "gem", "gem-global", "hll", *INSTITUTION_LISTINGS.values(), UHSR_SOURCE, IGMC_SOURCE, CHAMBA_SOURCE, SHKM_SOURCE,
    JKMSCL_SOURCE, ICMR, PATIALA, NHM,
)
MIME = {"pdf": "application/pdf", "html": "text/html", "htm": "text/html", "csv": "text/csv",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "xls": "application/vnd.ms-excel"}


def document_route(value):
    if not isinstance(value, str) or len(value) > 1600 or not value.isprintable():
        return None
    try:
        url = urlsplit(value)
        if url.scheme != "https":
            return None
        if url.netloc == UPLOAD_HOST:
            return (value, "pdf") if upload_reference(value) else None
        if url.netloc in {"www.icmr.gov.in", "tenders.gmcpatiala.edu.in", "nhm.punjab.gov.in"}:
            return punjab_document_route(value)
        if url.netloc == "igmcshimla.edu.in":
            link = igmc_document(IGMC_URL, value)
            return (link[1], "pdf") if link else None
        if url.netloc == "uhsr.ac.in":
            link = uhsr_document_url(UHSR_URL, value)
            return (link, "pdf") if link else None
        if url.netloc == "gmcmewat.ac.in":
            link = shkm_document(value)
            return (link[1], "pdf") if link else None
        if url.netloc == "gmcchamba.edu.in":
            link = chamba_attachment(value)
            return link if link and link[1] == "pdf" else None
        if url.netloc == urlsplit(HLL_HOST).netloc:
            return (value, "pdf") if hll_file_url(value, "/file/download/reference/") else None
        if url.netloc == urlsplit(JKMSCL_LISTING).netloc and url.path.startswith("/pdf/"):
            link = jkmscl_document_url(JKMSCL_LISTING, [value])
            return (link, "pdf") if link and link.casefold().endswith(".pdf") else None
        path = unquote(url.path)
        if (url.query or url.fragment or not path.isprintable()
                or any(c in path for c in ("\\", "?", "#", "%")) or "//" in path
                or any(part in {".", ".."} for part in path.split("/"))):
            return None
        if url.netloc == "bidplus.gem.gov.in" and re.fullmatch(
            r"/(?:showbidDocument|showradocumentPdf|showdirectradocumentPdf)/[1-9][0-9]{0,17}", path,
        ):
            return value, "pdf"
        if url.netloc == "bidplus-global.gem.gov.in" and GEM_GLOBAL_ORIGINAL.fullmatch(path):
            return urlunsplit(("https", url.netloc, path, "", "")), "pdf"
        kind = PurePosixPath(path).suffix.lower()[1:]
        if url.netloc in BILASPUR and path.startswith("/sites/default/files/") and kind in MIME:
            return urlunsplit(("https", url.netloc, quote(path,safe="/-._~"), "", "")), kind
        if url.netloc == "aiimsrishikesh.edu.in" and rishikesh_document(RISHIKESH_LISTING, value):
            return urlunsplit(("https", url.netloc, quote(path,safe="/-._~"), "", "")), "pdf"
    except (UnicodeError, ValueError):
        pass
    return None


def retrieve_document(url):
    route = document_route(url)
    if not route:
        raise FetchError("UNSUPPORTED_ROUTE", "No reviewed public attachment route is available.")
    url, kind = route
    check_robots(url, f"https://{urlsplit(url).netloc}/robots.txt")
    body = public_get(url, content_type={MIME[kind], "application/octet-stream"}, limit=MAX_DOCUMENT_BYTES)
    if kind not in {"html", "htm"} and body.lstrip().startswith(b"<"):
        if has_captcha(body[:2_000_000].decode("utf-8", errors="replace")):
            raise FetchError("CAPTCHA_REQUIRED", "The portal requested human verification.")
        raise FetchError("UNEXPECTED_RESPONSE", "The official attachment returned HTML instead of a document.")
    if not body or (kind == "pdf" and not body.startswith(b"%PDF-")):
        raise FetchError("UNEXPECTED_RESPONSE", "The official attachment had an unexpected file header.")
    if kind in {"html", "htm"} and has_captcha(body.decode("utf-8", errors="replace")):
        raise FetchError("CAPTCHA_REQUIRED", "The portal requested human verification.")
    return body, kind


def fetch_listing(kind, url, reference):
    if kind == "bilaspur_listing" and url in BILASPUR_LISTINGS:
        page = BilaspurAdapter().fetch(BILASPUR_LISTINGS[url])
        return page.data, page.content_fingerprint
    if kind == "rishikesh_listing" and url == RISHIKESH_LISTING:
        adapter = RishikeshAdapter()
        page = adapter.fetch(adapter.plan()[0])
        return page.data, page.content_fingerprint
    if kind == "gem_status" and gem.BID_NUMBER.fullmatch(reference) and url == gem.LISTING:
        check_robots(gem.LISTING, gem.ROBOTS)
        check_robots(gem.SEARCH, gem.ROBOTS)
        session = gem.public_search_session()
        body = ongoing_response(reference, session)
        try:
            notices, _ = gem.parse_result_page(body.decode("utf-8-sig"), 1, include_portal_identity=True)
            matching = [notice for notice in notices if notice["reference"] == reference]
            if len(matching) == 1:
                matching[0]["gem_amendment"] = check_corrigendum(session, matching[0])
            return notices, sha256(body).hexdigest()
        except (UnicodeError, TypeError, ValueError, OverflowError):
            if has_captcha(body.decode("utf-8", errors="replace")):
                raise FetchError("CAPTCHA_REQUIRED", "The portal requested human verification.") from None
            raise FetchError("PARSE_ERROR", "The official bid status response could not be interpreted.") from None
    raise FetchError("UNSUPPORTED_ROUTE", "This source has no reviewed status or amendment lookup.")


def indian_deadline(value):
    if not value:
        return None, None
    for day_format in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d"):
        for suffix in (" %H:%M:%S", " %H:%M", " %I:%M %p", ""):
            try:
                parsed = datetime.strptime(value.strip(), day_format+suffix)
                return parsed.date(), parsed.replace(tzinfo=IST) if suffix else None
            except ValueError:
                continue
    return None, None


def delivery_region(address, office=""):
    return classify_delivery(address, office).region_key


