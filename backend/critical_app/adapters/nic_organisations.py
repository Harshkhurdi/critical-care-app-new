"""Read specified public NIC organisation listings through their default links."""

from hashlib import sha256
from http.cookiejar import CookieJar
import re
from urllib.parse import parse_qsl, urljoin, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPSHandler, ProxyHandler, build_opener

from .institutional_candidates import equipment_signals
from .listings import stable_hash
from .nic_tender_fields import TENDER_LABEL, listed_datetime
from .public_http import HTML_LIMIT, TLS_CONTEXT, NoRedirect, check_robots, has_captcha, public_get
from .tables import Cell, table_rows
from .types import FetchedPage, FetchError, PageSpec

ENTRY_QUERY = "page=FrontEndTendersByOrganisation&service=page"
INDEX_HEADERS = ("S.No", "Organisation Name", "Tender Count")
NOTICE_HEADERS = (
    "S.No", "e-Published Date", "Closing Date", "Opening Date", "Title and Ref.No./Tender ID", "Organisation Chain",
)
SEARCH_CAPTCHA_LABEL = "Provide Captcha and click on Search button to list By Organisation."

MAINTENANCE_MARKERS = re.compile(
    r"portal is currently under maintenance|portal is under maintenance"
    r"|system malfunctioning process|page-under-maintenance"
    r"|scheduled maintenance|temporarily unavailable due to maintenance",
    re.I,
)
SESSION_EXPIRED_MARKERS = re.compile(
    r"your session in the client area has expired|click here to re-login",
    re.I,
)
LOGIN_GATE_MARKERS = re.compile(
    r'id=["\']WebRightMenuLogin["\']|please enter your login id and password',
    re.I,
)

# Existing ordinals for hp-etenders (200..202) and uttarakhand-etenders (200..205)
# MUST remain strictly unchanged to preserve historical scan_pages checkpoints.
ORGANISATIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "hp-etenders": (
        ("medical-education", "Directorate of Medical Education and Research"),
        ("medical-services", "Himachal Pradesh Medical Services Corporation Limited"),
        ("health-department", "Department of Health and Family Welfare"),
        ("nhm-himachal", "National Health Mission Himachal Pradesh"),
        ("igmc-shimla", "Indira Gandhi Medical College and Hospital Shimla"),
        ("rpgmc-tanda", "Dr. Rajendra Prasad Government Medical College Tanda"),
        ("slbsgmch-nerchowk", "Shri Lal Bahadur Shastri Government Medical College and Hospital Mandi"),
        ("gmc-chamba", "Pt Jawahar Lal Nehru Government Medical College Chamba"),
        ("gmc-hamirpur", "Dr. Radhakrishnan Government Medical College Hamirpur"),
        ("gmc-nahan", "Dr. Yashwant Singh Parmar Government Medical College Nahan"),
        ("amru-hp", "Atal Medical and Research University Himachal Pradesh"),
    ),
    "uttarakhand-etenders": (
        ("base-hospital-kotdwar", "CMS Govt. Base Hospital Kotdwar"),
        ("nhm", "Director (NHM Uttarakhand Health and Family Welfare Society Dehradun)"),
        ("medical-health", "MHFW - DG (Medical Health)"),
        ("gmc-haldwani", "Principal - Government Medical College Haldwani"),
        ("gmc-rudrapur", "Principal Government Medical College Rudrapur"),
        ("gmc-doon", "Principal - Government Doon Medical College Dehradun"),
        ("medical-education", "Director (Medical Education)"),
        ("gmc-srinagar-garhwal", "Principal Vir Chandra Singh Garhwali Institute of Medical Science and Research"),
        ("gmc-almora", "Principal Soban Singh Jeena Government Institute of Medical Science and Research Almora"),
        ("gmc-haridwar", "Principal- Government Medical College Haridwar"),
        ("gmc-pithoragarh", "Principal Government Medical College Pithoragarh"),
        ("hnbumu", "VC-H.N. Bahuguna Medical Education University Dehradun"),
        ("uk-health-systems", "Project Director-Uttarakhand Health Systems Development Project"),
        ("base-hospital-haldwani", "Sup. in Chief S.S.J. Base Hospital Haldwani"),
        ("coronation-hospital-dehradun", "CMS Deen Dayal Upadhyaya (Coronation) Hospital Dehradun"),
        ("district-hospital-haridwar", "PMS District Hospital Haridwar"),
        ("district-hospital-almora", "PMS District Hospital Almora"),
        ("bd-pandey-nainital", "PMS B.D. Pandey Male Hospital Nainital"),
        ("base-hospital-almora", "PMS G.T.R. Base Hospital Almora"),
    ),
    "punjab-eproc": (
        ("health-department", "Department of Health and Family Welfare"),
        ("medical-education", "Department of Medical Education and Research"),
        ("phsc", "Punjab Health System Corporation"),
        ("nhm-punjab", "National Health Mission"),
        ("bfuhs", "Baba Farid University of Health Sciences"),
        ("aims-mohali", "Dr B R Ambedkar Inst. of Medical Sciences - Mohali"),
        ("pilbs-mohali", "Punjab Institute of Liver and Biliary Sciences"),
    ),
    "chandigarh-etenders": (
        ("chandigarh-admin", "Chandigarh Administration"),
        ("health-department", "Health Department"),
        ("gmch-sector32", "Government Medical College and Hospital"),
        ("gmsh-sector16", "Government Multi Specialty Hospital Sector 16"),
    ),
    "haryana-etenders": (
        ("haryana-government", "Haryana Government"),
        ("haryana-board-corporation", "Haryana Board Corporation"),
        ("hmscl", "Haryana Medical Services Corporation Limited"),
        ("health-department", "Health Department Haryana"),
        ("medical-education", "Directorate of Medical Education and Research"),
        ("pgims-rohtak", "Pt. B.D. Sharma University of Health Sciences Rohtak"),
        ("nhm-haryana", "National Health Mission Haryana"),
        ("abvgmc-faridabad", "Shri Atal Bihari Vajpayee Government Medical College Chhainsa Faridabad"),
        ("pduhs-karnal", "Pandit Deen Dayal Upadhyaya University of Health Sciences Karnal"),
    ),
    "jk-etenders": (
        ("health-medical-education", "Health and Medical Education"),
        ("jkmscl", "Jammu and Kashmir Medical Supplies Corporation Limited"),
        ("skims", "Sher-i-Kashmir Institute of Medical Sciences"),
        ("gmc-jammu", "Government Medical College Jammu"),
        ("gmc-srinagar", "Government Medical College Srinagar"),
        ("nhm-jk", "State Health Society National Health Mission J and K"),
        ("gmc-udhampur", "Government Medical College Udhampur"),
        ("gmc-handwara", "Government Medical College Handwara"),
    ),
    "cppp": (
        ("aiims-bathinda", "All India Institute of Medical Sciences-Bathinda"),
        ("aiims-bilaspur", "All India Institute of Medical Sciences-Bilaspur"),
        ("aiims-rishikesh", "All India Institute of Medical Sciences-Rishikesh"),
        ("aiims-vijaypur", "All India Institute of Medical Sciences-Vijaypur"),
        ("aiims-new-delhi", "All India Institute of Medical Sciences-New Delhi"),
        ("pgimer-chandigarh", "Post Graduate Institute of Medical Education and Research Chandigarh"),
        ("esic", "Employees State Insurance Corporation"),
        ("tmc", "Tata Memorial Centre"),
        ("hll-lifecare", "HLL Lifecare Limited"),
        ("hites", "HLL Infra Tech Services Limited"),
        ("icmr", "Indian Council of Medical Research"),
        ("bbmb", "Bhakra Beas Management Board"),
        ("cmss", "Central Medical Services Society"),
        ("hscc", "HSCC (India) Limited"),
        ("becil", "Broadcast Engineering Consultants India Limited"),
        ("aiims-awantipora", "All India Institute of Medical Sciences-Awantipora"),
        ("niper-mohali", "National Institute of Pharmaceutical Education and Research Mohali"),
        ("csir-csio", "Council of Scientific and Industrial Research"),
        ("iiser-mohali", "Indian Institute of Science Education and Research Mohali"),
    ),
}

# Verified naming variants observed across NIC GePNIC portals (matched only when
# the exact canonical name is absent and the alias matches uniquely).
ORGANISATION_ALIASES: dict[tuple[str, str], tuple[str, ...]] = {
    ("punjab-eproc", "phsc"): (
        "Punjab Health Systems Corporation",
        "Punjab Health Systems Corporation Limited",
    ),
    ("punjab-eproc", "nhm-punjab"): (
        "National Health Mission Punjab",
        "State Health Society Punjab",
    ),
    ("chandigarh-etenders", "gmch-sector32"): (
        "Government Medical College and Hospital Sector 32",
        "GMCH Sector 32 Chandigarh",
    ),
    ("chandigarh-etenders", "gmsh-sector16"): (
        "Director Health and Family Welfare Chandigarh",
        "Director Health Services Chandigarh",
    ),
    ("haryana-etenders", "hmscl"): (
        "Haryana Medical Services Corporation Ltd",
        "Haryana Medical Services Corporation Ltd.",
        "HMSCL",
    ),
    ("haryana-etenders", "medical-education"): (
        "Directorate of Medical Education & Research",
        "Directorate of Medical Education and Research Haryana",
        "Directorate of Medical Education & Research Haryana",
    ),
    ("haryana-etenders", "pgims-rohtak"): (
        "Pt. B. D. Sharma University of Health Sciences, Rohtak",
        "PGIMS Rohtak",
    ),
    ("jk-etenders", "health-medical-education"): (
        "Health & Medical Education",
        "Health and Medical Education Department",
    ),
    ("jk-etenders", "jkmscl"): (
        "Jammu and Kashmir Medical Supplies Corporation Ltd",
        "J and K Medical Supplies Corporation Limited",
        "JKMSCL",
    ),
    ("jk-etenders", "skims"): (
        "Sher-i-Kashmir Institute of Medical Sciences Soura",
        "SKIMS Soura",
    ),
    ("jk-etenders", "gmc-jammu"): (
        "GMC Jammu",
        "Govt. Medical College Jammu",
        "Government Medical College and Associated Hospitals Jammu",
    ),
    ("jk-etenders", "gmc-srinagar"): (
        "GMC Srinagar",
        "Govt. Medical College Srinagar",
        "Government Medical College and Associated Hospitals Srinagar",
    ),
    ("hp-etenders", "medical-services"): (
        "HP Medical Services Corporation Limited",
        "Himachal Pradesh Medical Services Corporation Ltd",
        "Himachal Pradesh Medical Services Corporation Ltd.",
        "HPMSCL",
    ),
    ("hp-etenders", "nhm-himachal"): (
        "State Health Society National Health Mission Himachal Pradesh",
        "National Health Mission HP",
        "NHM Himachal Pradesh",
    ),
    ("hp-etenders", "slbsgmch-nerchowk"): (
        "Shri Lal Bahadur Shastri Government Medical College and Hospital Nerchowk",
        "SLBS Government Medical College and Hospital Mandi",
        "SLBSGMCH Mandi",
    ),
    ("hp-etenders", "gmc-hamirpur"): (
        "Dr Radhakrishnan Government Medical College Hamirpur",
        "Dr. Radhakrishnan Govt. Medical College Hamirpur",
        "Radhakrishnan Government Medical College Hamirpur",
    ),
    ("hp-etenders", "gmc-nahan"): (
        "Dr Yashwant Singh Parmar Government Medical College Nahan",
        "Dr. Yashwant Singh Parmar Medical College Nahan",
        "YSP Government Medical College Nahan",
    ),
    ("uttarakhand-etenders", "nhm"): (
        "National Health Mission Uttarakhand",
        "Uttarakhand Health and Family Welfare Society Dehradun",
        "Director NHM Uttarakhand",
    ),
    ("uttarakhand-etenders", "medical-health"): (
        "Director General Medical Health and Family Welfare",
        "Department of Medical Health and Family Welfare",
        "MHFW - DG Medical Health",
    ),
    ("uttarakhand-etenders", "medical-education"): (
        "Directorate of Medical Education",
        "Department of Medical Education",
        "Director Medical Education Uttarakhand",
    ),
    ("uttarakhand-etenders", "gmc-haldwani"): (
        "Principal Government Medical College Haldwani",
        "Government Medical College Haldwani",
    ),
    ("uttarakhand-etenders", "gmc-almora"): (
        "Principal - Soban Singh Jeena Government Institute of Medical Science and Research Almora",
        "Soban Singh Jeena Government Institute of Medical Science and Research Almora",
    ),
    ("uttarakhand-etenders", "hnbumu"): (
        "H.N.B. Uttarakhand Medical Education University Dehradun",
        "Hemwati Nandan Bahuguna Uttarakhand Medical Education University",
        "HNB Uttarakhand Medical Education University",
    ),
    ("uttarakhand-etenders", "gmc-srinagar-garhwal"): (
        "Principal - Vir Chandra Singh Garhwali Government Institute of Medical Science and Research",
        "Principal - Veer Chandra Singh Garhwali Government Institute of Medical Science and Research",
        "Veer Chandra Singh Garhwali Government Institute of Medical Science and Research",
    ),
    ("uttarakhand-etenders", "gmc-doon"): (
        "Principal Government Doon Medical College Dehradun",
        "Government Doon Medical College Dehradun",
    ),
    ("cppp", "bbmb"): (
        "Bhakra Beas Management Board Chandigarh",
        "Bhakra Beas Management Board Nangal",
        "BBMB",
    ),
    ("cppp", "aiims-bathinda"): (
        "All India Institute of Medical Sciences, Bathinda",
        "AIIMS Bathinda",
    ),
    ("cppp", "aiims-bilaspur"): (
        "All India Institute of Medical Sciences, Bilaspur",
        "AIIMS Bilaspur",
    ),
    ("cppp", "aiims-rishikesh"): (
        "All India Institute of Medical Sciences, Rishikesh",
        "AIIMS Rishikesh",
    ),
    ("cppp", "aiims-vijaypur"): (
        "All India Institute of Medical Sciences, Vijaypur",
        "All India Institute of Medical Sciences-Jammu",
        "All India Institute of Medical Sciences, Jammu",
        "All India Institute of Medical Sciences Vijaypur Jammu",
        "AIIMS Vijaypur Jammu",
        "AIIMS Jammu",
    ),
    ("cppp", "aiims-new-delhi"): (
        "All India Institute of Medical Sciences, New Delhi",
        "AIIMS New Delhi",
    ),
    ("cppp", "pgimer-chandigarh"): (
        "Post Graduate Institute of Medical Education and Research, Chandigarh",
        "PGIMER Chandigarh",
    ),
}


def _norm_org(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def classify_nic_html_block(html: str, *, allow_search_captcha: bool = False) -> FetchError | None:
    """Distinguish NIC maintenance, CAPTCHA, and login/session walls from layout changes."""
    if MAINTENANCE_MARKERS.search(html):
        return FetchError(
            "SOURCE_UNAVAILABLE",
            "The NIC portal returned a maintenance announcement page.",
        )
    if SESSION_EXPIRED_MARKERS.search(html):
        return FetchError(
            "AUTH_REQUIRED",
            "The legacy NIC endpoint returned a session-expired re-login page (migrated GePNIC 2X portals require interactive CAPTCHA on new search routes).",
        )
    if LOGIN_GATE_MARKERS.search(html):
        return FetchError(
            "AUTH_REQUIRED",
            "The NIC endpoint returned an authenticated user login page instead of public listings.",
        )
    if has_captcha(html) and not (allow_search_captcha and SEARCH_CAPTCHA_LABEL in html):
        return FetchError(
            "CAPTCHA_REQUIRED",
            "The source explicitly requested a CAPTCHA to display the listing.",
        )
    return None


def organisation_pages(source: str, portal: str) -> list[PageSpec]:
    return [
        PageSpec(f"organisation:{key}", number, f"{portal}?{ENTRY_QUERY}")
        for number, (key, _) in enumerate(ORGANISATIONS.get(source, ()), 200)
    ]


def _rows(html: str, headers: tuple[str, ...]) -> list[list[Cell]]:
    rows = table_rows(html, "table")
    if not rows or tuple(cell.text for cell in rows[0]) != headers:
        raise ValueError("The portal's organisation listing headers changed.")
    return rows[1:-1] if len(rows) > 1 and not rows[-1] else rows[1:]


def _match_organisation_rows(
    rows: list[list[Cell]],
    organisation: str,
    aliases: tuple[str, ...] = (),
) -> tuple[list[list[Cell]], str]:
    exact = [row for row in rows if row[1].text == organisation]
    if exact:
        return exact, organisation
    if not aliases:
        return [], organisation
    candidates = {_norm_org(name) for name in (organisation, *aliases)}
    matched = [row for row in rows if _norm_org(row[1].text) in candidates]
    if not matched:
        return [], organisation
    return matched, matched[0][1].text


def organisation_link(
    html: str,
    page_url: str,
    organisation: str,
    *,
    aliases: tuple[str, ...] = (),
) -> tuple[str, int] | None:
    matched = organisation_link_with_label(html, page_url, organisation, aliases=aliases)
    if matched is None:
        return None
    url, count, _ = matched
    return url, count


def organisation_link_with_label(
    html: str,
    page_url: str,
    organisation: str,
    *,
    aliases: tuple[str, ...] = (),
) -> tuple[str, int, str] | None:
    rows = _rows(html, INDEX_HEADERS)
    if not rows or any(len(row) != len(INDEX_HEADERS) for row in rows):
        raise ValueError("The portal did not show a complete default organisation index.")
    published, matched_label = _match_organisation_rows(rows, organisation, aliases)
    if not published:
        return None
    if len(published) != 1:
        raise ValueError("The portal repeated the requested organisation.")
    count_cell = published[0][2]
    if not re.fullmatch(r"[1-9][0-9]{0,4}", count_cell.text) or len(count_cell.links) != 1:
        raise ValueError("The organisation count or its public link changed.")

    target = urlsplit(urljoin(page_url, count_cell.links[0]))
    entry = urlsplit(page_url)
    fields = parse_qsl(target.query, max_num_fields=5, keep_blank_values=True)
    query = dict(fields)
    if (
        (target.scheme, target.netloc, target.path, target.fragment) != (entry.scheme, entry.netloc, entry.path, "")
        or len(fields) != 5 or set(query) != {"component", "page", "service", "session", "sp"}
        or not re.fullmatch(r"\$DirectLink(?:_[0-9]{1,5})?", query["component"])
        or query["page"] != "FrontEndTendersByOrganisation" or query["service"] != "direct" or query["session"] != "T"
        or not re.fullmatch(r"S[A-Za-z0-9+/=]{1,512}", query["sp"])
    ):
        raise ValueError("The organisation count does not link to a recognized public listing.")
    return target.geturl(), int(count_cell.text), matched_label


def parse_organisation_notices(html: str, page: PageSpec, source: str, organisation: str, count: int) -> list[dict]:
    rows = _rows(html, NOTICE_HEADERS)
    if len(rows) != count:
        raise ValueError("The organisation list differs from its displayed count or now requires pagination.")

    notices = []
    issuer_ids = set()
    for number, row in enumerate(rows, 1):
        if len(row) != len(NOTICE_HEADERS) or row[0].text != str(number) or len(row[4].links) != 1:
            raise ValueError("An organisation result row has an unexpected layout or numbering.")
        label = TENDER_LABEL.fullmatch(row[4].text)
        published, closing, opening = (listed_datetime(cell.text) for cell in row[1:4])
        organisation_chain = row[5].text
        if not label or not published or not closing or not opening or organisation_chain.split("||", 1)[0].strip() != organisation:
            raise ValueError("An organisation row does not match its expected issuer or date fields.")
        title, reference, issuer_id = (part.strip() for part in label.groups())
        if not title or issuer_id in issuer_ids:
            raise ValueError("An organisation row has a missing title or duplicate tender ID.")
        issuer_ids.add(issuer_id)
        notices.append({
            "key": stable_hash(source, issuer_id),
            "kind": "tender",
            "reference": issuer_id,
            "listed_reference": reference or None,
            "listed_organisation": organisation_chain,
            "url": page.url,
            **equipment_signals(title, True),
            "listed_published": published,
            "listed_closing": closing,
            "listed_opening": opening,
        })
    return notices


def fetch_organisation(page: PageSpec, source: str, portal: str, robots_url: str) -> FetchedPage:
    verified_pages = organisation_pages(source, portal)
    if page not in verified_pages:
        raise FetchError("UNSUPPORTED_PAGE", "The requested organisation is outside the verified listing scope.")
    org_key = page.key.removeprefix("organisation:")
    organisation = dict(ORGANISATIONS[source])[org_key]
    aliases = ORGANISATION_ALIASES.get((source, org_key), ())
    opener = build_opener(
        ProxyHandler({}), HTTPSHandler(context=TLS_CONTEXT), NoRedirect(), HTTPCookieProcessor(CookieJar()),
    )
    check_robots(page.url, robots_url)
    front = public_get(page.url, content_type="text/html", limit=HTML_LIMIT, opener=opener)
    try:
        html = front.decode("utf-8-sig")
        # The CAPTCHA only applies to submitting the search form. The default index
        # provides separate public GET links without submitting or editing the form.
        block = classify_nic_html_block(html, allow_search_captcha=True)
        if block is not None:
            raise block
        target = organisation_link_with_label(html, page.url, organisation, aliases=aliases)
        if target is None:
            scope = f"{organisation} was absent from the public default organisation index at this check."
            return FetchedPage([], len(front), sha256(front).hexdigest(), page, scope_limit=scope)

        url, count, matched_org = target
        check_robots(url, robots_url)
        body = public_get(url, content_type="text/html", limit=HTML_LIMIT, opener=opener, referer=page.url)
        html = body.decode("utf-8-sig")
        block = classify_nic_html_block(html, allow_search_captcha=False)
        if block is not None:
            raise block
        notices = parse_organisation_notices(html, page, source, matched_org, count)
    except (ValueError, UnicodeError) as error:
        raise FetchError("PARSE_ERROR", str(error)) from None
    scope = (
        f"Public default organisation listing for {matched_org}. "
        "Observed listing dates and buyer chain. Notice documents, historic searches and legal status require separate checks."
    )
    return FetchedPage(notices, len(front) + len(body), sha256(body).hexdigest(), page,
                       reported_results=count, scope_limit=scope)
