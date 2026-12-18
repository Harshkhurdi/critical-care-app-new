"""Required procurement authorities and independently measured connector coverage."""

from collections import defaultdict
import json
from pathlib import Path

from sqlalchemy import text

from critical_app.adapters import ADAPTERS
from critical_app.adapters.nic_organisations import ORGANISATIONS
from critical_app.adapters.nic_portal import PORTALS, WEEK_SOURCES
from critical_app.auto_verify_sources import AUTOMATIC_SOURCES, INSTITUTION_LISTINGS
from critical_app.scans import listing_position


REQUIRED = {
    "National and state portals": (
        ("gem", "GeM All Bids"), ("gem-global", "GeM Global Tender Enquiry"),
        ("cppp", "Central Public Procurement Portal"), ("cppp-epublish", "CPPP ePublishing"),
        ("punjab-eproc", "Punjab eProcurement"), ("chandigarh-etenders", "Chandigarh eTenders"),
        ("hp-etenders", "Himachal Pradesh eTenders"), ("jk-etenders", "Jammu and Kashmir eTenders"),
        ("haryana-etenders", "Haryana eTenders"), ("uttarakhand-etenders", "Uttarakhand eTenders"),
        ("esic", "Employees’ State Insurance Corporation"), ("defence-eproc", "Defence eProcurement"),
        ("ireps", "Indian Railways eProcurement"), ("hll", "HLL Lifecare"), ("hites", "HITES"),
        ("becil", "Broadcast Engineering Consultants India Limited (BECIL)"), ("hscc", "HSCC (India) Limited"),
        ("icmr", "Indian Council of Medical Research"), ("aiims-central", "Central AIIMS procurement"),
    ),
    "Punjab and Chandigarh": (
        ("pgimer-chandigarh", "PGIMER Chandigarh"), ("gmch-sector32", "GMCH Sector 32"),
        ("gmsh-sector16", "GMSH Sector 16"), ("bfuhs", "BFUHS Faridkot"), ("gmc-patiala", "GMC Patiala"),
        ("gmc-amritsar", "GMC Amritsar"), ("ggsmch", "Guru Gobind Singh Medical College and Hospital"),
        ("aims-mohali", "AIMS Mohali"), ("pilbs-mohali", "Punjab Institute of Liver and Biliary Sciences, Mohali"),
        ("phsc", "Punjab Health Systems Corporation"),
        ("punjab-dmer", "Punjab Medical Education and Research"), ("punjab-health", "Punjab Health and Family Welfare"),
        ("nhm-punjab", "NHM Punjab"), ("pgimer-satellites", "PGIMER satellite centres"),
        ("esic-punjab-chandigarh", "ESIC in Punjab and Chandigarh"),
        ("hbch-punjab", "Homi Bhabha Cancer Hospital and Research Centre"), ("tmc", "Tata Memorial Centre"),
        ("aiims-bathinda", "AIIMS Bathinda"), ("bbmb-nangal", "BBMB Hospital, Nangal"),
        ("csir-csio", "CSIR-CSIO Chandigarh"), ("iiser-mohali", "IISER Mohali"),
    ),
    "Himachal Pradesh": (
        ("hpmscl", "Himachal Pradesh Medical Services Corporation"), ("aiims-bilaspur", "AIIMS Bilaspur"),
        ("igmc-shimla", "IGMC Shimla"), ("rpgmc-tanda", "Dr. RPGMC Tanda"), ("slbsgmch-nerchowk", "SLBSGMCH Nerchowk"),
        ("gmc-nahan", "GMC Nahan"), ("gmc-chamba", "GMC Chamba"), ("gmc-hamirpur", "GMC Hamirpur"),
        ("aimss", "Atal Institute of Medical Super Specialities"), ("kamla-nehru", "Kamla Nehru State Hospital"),
        ("esic-baddi", "ESIC Model Hospital, Baddi"),
        ("nhm-himachal", "NHM Himachal Pradesh"), ("himachal-health", "Himachal Pradesh Health Department"),
        ("himachal-medical-education", "Himachal Pradesh Medical Education"),
        ("himachal-district-hospitals", "Himachal Pradesh government district hospitals"),
    ),
    "Haryana": (
        ("hmscl", "Haryana Medical Services Corporation"), ("pgims-rohtak", "PGIMS Rohtak"),
        ("uhsr-rohtak", "University of Health Sciences Rohtak"), ("aiims-nci-jhajjar", "AIIMS NCI Jhajjar"),
        ("mamc-agroha", "Maharaja Agrasen Medical College, Agroha"),
        ("kcgmc-karnal", "KCGMC Karnal"), ("bps-gmc", "BPS Government Medical College"),
        ("shkm-gmc", "SHKM Government Medical College"), ("gmc-narnaul", "Government Medical College Narnaul"),
        ("esic-haryana", "ESIC in Haryana"),
        ("haryana-medical-education", "Directorate of Medical Education and Research, Haryana"),
        ("haryana-health", "Haryana state health departments"), ("haryana-district-hospitals", "Haryana government district hospitals"),
    ),
    "Uttarakhand": (
        ("aiims-rishikesh", "AIIMS Rishikesh"), ("nhm-uttarakhand", "NHM Uttarakhand"),
        ("uttarakhand-medical-education", "Department of Medical Education"),
        ("uttarakhand-health", "Directorate of Medical Health and Family Welfare"),
        ("gmc-doon", "Government Doon Medical College"), ("gmc-haldwani", "GMC Haldwani"),
        ("gmc-srinagar-garhwal", "GMC Srinagar Garhwal"), ("gmc-almora", "Government Medical College Almora"),
        ("hnbumu", "HNB Uttarakhand Medical Education University"), ("esic-rudrapur", "ESIC Hospital, Rudrapur"),
        ("gmc-rudrapur", "GMC Rudrapur"),
        ("uttarakhand-district-hospitals", "Uttarakhand government district hospitals"),
    ),
    "Jammu and Kashmir": (
        ("aiims-jammu", "AIIMS Jammu institutional connector"), ("jkmscl", "JKMSCL"), ("skims", "SKIMS Soura"),
        ("gmc-jammu", "GMC Jammu"), ("gmc-srinagar", "GMC Srinagar"), ("gmc-kathua", "GMC Kathua"),
        ("gmc-rajouri", "GMC Rajouri"), ("gmc-anantnag", "GMC Anantnag"), ("gmc-baramulla", "GMC Baramulla"),
        ("gmc-handwara", "GMC Handwara"),
        ("gmc-doda", "GMC Doda"), ("nhm-jk", "NHM Jammu and Kashmir"),
        ("jk-district-hospitals", "Jammu and Kashmir government district hospitals"),
    ),
}

CLASSIFICATIONS = (
    "automated_validated", "automated_partial", "manual_only", "shared_publication",
    "permission_required", "blocked_by_portal", "temporarily_unavailable", "no_relevant_route", "not_implemented", "user_disabled",
)
COVERAGE_MODES = (
    "direct_automated",
    "covered_via_shared_portal",
    "interactive_handoff",
    "manual_only",
)
GEPNIC2X_PARTIAL_PORTALS: frozenset[str] = frozenset(("punjab-eproc", "uttarakhand-etenders"))

# Live verification overlay (2026-12-13): Wave A (HTTP/TLS-blocked) & Wave B (unlocked institutional HTML registers).
LIVE_SOURCE_AUDITS_2026_12_13: dict[str, dict[str, str]] = {
    # --- Wave B Unlocked Institutional Adapters (7 newly wired in ADAPTERS with auto_documents=True) ---
    "pilbs-mohali": {
        "url": "https://pilbs.punjab.gov.in/en/downloads/tenders/",
        "classification": "automated_partial",
        "checked_date": "2026-12-13",
        "detail": (
            "Unlocked and verified live 13 Dec 2026: pilbs.punjab.gov.in/robots.txt returned HTTP 404 (RFC 9309 permitted). "
            "Public table (/en/downloads/tenders/) returned 171 rows with direct first-party /media/documents/*.pdf links. "
            "PILBSMohaliAdapter is wired in ADAPTERS with auto_documents=True. Rows omit structured closing dates; "
            "Punjab eProcurement (DMER -> PILBS) and GeM separately publish bids."
        ),
    },
    "aiims-central": {
        "url": "https://www.aiims.edu/index.php/en/tenders/aiims-tender",
        "classification": "automated_partial",
        "checked_date": "2026-12-13",
        "detail": (
            "Unlocked and verified live 13 Dec 2026: www.aiims.edu/robots.txt returned HTTP 404 (RFC 9309 permitted). "
            "Active table (table.aiimstender) returned 110 rows (99 non-NCI rows owned by aiims-central; 11 NCI/Jhajjar rows "
            "partitioned cleanly into aiims-nci-jhajjar to prevent double-counting), including live ICU Ventilator bid "
            "2026_AIMSD_934249_1 with /images/pdf/tender/*.pdf detail enrichment. AIIMSSharedFeedAdapter is wired with auto_documents=True."
        ),
    },
    "aiims-nci-jhajjar": {
        "url": "https://www.aiims.edu/index.php/en/tenders/aiims-tender",
        "classification": "automated_partial",
        "checked_date": "2026-12-13",
        "detail": (
            "Unlocked and verified live 13 Dec 2026: shares the robots-permitted www.aiims.edu/index.php/en/tenders/aiims-tender "
            "feed with a strict disjoint filter for NCI-AIIMS Badsa/Jhajjar rows (11 live NCI rows observed today, 0 overlap with "
            "aiims-central) plus bounded detail-page /images/pdf/tender/*.pdf enrichment and GeM/CPPP reference extraction. "
            "Wired in ADAPTERS with auto_documents=True; CPPP and GeM separately publish NCI Jhajjar bids."
        ),
    },
    "aiims-bathinda": {
        "url": "https://aiimsbathinda.edu.in/ProcurementTypes.aspx",
        "classification": "automated_partial",
        "checked_date": "2026-12-13",
        "detail": (
            "Unlocked and verified live 13 Dec 2026: aiimsbathinda.edu.in/robots.txt returned HTTP 404 (RFC 9309 permitted). "
            "ASP.NET ProcurementTypes.aspx category postbacks returned Open Tenders (277 rows, 17 equipment candidates), "
            "Limited Tenders (4 rows, incl. Defibrillator), and Quotations (320 rows in Deep) with GeM/institutional refs, "
            "start/end dates, and first-party /images/procurements/*.pdf links. Wired in ADAPTERS with auto_documents=True."
        ),
    },
    "pgimer-satellites": {
        "url": "https://pgimer.edu.in/PGIMER_PORTAL/PGIMERPORTAL/Tender/JSP/View_Catg.jsp",
        "classification": "automated_partial",
        "checked_date": "2026-12-13",
        "detail": (
            "Unlocked and verified live 13 Dec 2026: pgimer.edu.in/robots.txt returned HTTP 404 (RFC 9309 permitted). "
            "View_Catg.jsp returned 95 tender rows; adapter strictly scopes to PGIMER satellite centres (Sangrur, Una, Ferozepur, "
            "Mullanpur — 2 live Sangrur satellite rows observed today, zero overlap with PGIMER Chandigarh) and enriches via "
            "tenderViewNew.jsp with IST deadlines and AbstractFilePath PDFs. Wired in ADAPTERS with auto_documents=True."
        ),
    },
    "haryana-health": {
        "url": "https://haryanahealth.gov.in/notice-category/tenders/",
        "classification": "automated_partial",
        "checked_date": "2026-12-13",
        "detail": (
            "Unlocked and verified live 13 Dec 2026: haryanahealth.gov.in/robots.txt returned HTTP 200 (permitted). "
            "S3WaaS /notice-category/tenders/ (Quick: 1 active row) and /past-notices/tenders/ (Deep: 5 archived rows, incl. "
            "2024_HRY_419581_3) expose direct PDFs on cdnbbsr.s3waas.gov.in pinned to Haryana Health's bucket prefix. "
            "Wired in ADAPTERS with auto_documents=True; Haryana eTenders and GeM separately publish state health bids."
        ),
    },
    "haryana-medical-education": {
        "url": "https://dmer.haryana.gov.in/site/Dmer/tender",
        "classification": "automated_partial",
        "checked_date": "2026-12-13",
        "detail": (
            "Unlocked and verified live 13 Dec 2026: dmer.haryana.gov.in/robots.txt returned HTTP 404 (RFC 9309 permitted). "
            "Public table #example2 (/site/Dmer/tender) returned 5 dated rows with first-party /uploads/*.pdf links (plus external "
            "etenders.hry.nic.in pointers). Wired in ADAPTERS with auto_documents=True; Haryana eTenders and GeM separately publish "
            "medical-college equipment bids."
        ),
    },
    # --- Playwright Headless Browser Adapters (4 JS-rendered portals wired in ADAPTERS with auto_documents=True) ---
    "gmc-baramulla": {
        "url": "https://www.gmcbaramulla.ac.in/notifications",
        "classification": "automated_partial",
        "checked_date": "2026-12-13",
        "detail": (
            "Unlocked via Playwright headless Chromium 13 Dec 2026: Next.js notifications page (Tenders tab) returned 5 live "
            "tenders with direct /storage/notifications/*.pdf links and GeM references (robots-permitted). Wired in ADAPTERS with auto_documents=True."
        ),
    },
    "bps-gmc": {
        "url": "https://bpsgmckhanpur.ac.in/news-details.aspx",
        "classification": "automated_partial",
        "checked_date": "2026-12-13",
        "detail": (
            "Unlocked via Playwright headless Chromium 13 Dec 2026: ASP.NET WebForms GridView (/news-details.aspx) with __doPostBack "
            "pagination returned 25 live notices and direct /rwe/documents/*.pdf links (robots-permitted). Wired in ADAPTERS with auto_documents=True."
        ),
    },
    "gmc-amritsar": {
        "url": "https://www.gmc.edu.in/notices",
        "classification": "automated_partial",
        "checked_date": "2026-12-13",
        "detail": (
            "Unlocked via Playwright headless Chromium 13 Dec 2026: Wix notices table (/notices) returned 10 live notices with "
            "direct /_files/ugd/*.pdf links (robots-permitted). Wired in ADAPTERS with auto_documents=True."
        ),
    },
    "pgimer-chandigarh": {
        "url": "https://pgimer.edu.in/PGIMER_PORTAL/PGIMERPORTAL/Tender/JSP/Tender_Catg_View.jsp?countt=0",
        "classification": "automated_partial",
        "checked_date": "2026-12-13",
        "detail": (
            "Unlocked via Playwright headless Chromium 13 Dec 2026: Tender_Catg_View.jsp iframe (View_Catg.jsp) returned live "
            "PGIMER Chandigarh tender rows (strictly excluding Sangrur/Una/Ferozepur/Mullanpur satellite rows owned by pgimer-satellites). "
            "Wired in ADAPTERS with auto_documents=True; CPPP and GeM separately publish PGIMER bids."
        ),
    },
    # --- Wave A Live-Probed Portals (1 reachable-empty indirect, 7 blocked_by_portal) ---
    "punjab-health": {
        "url": "https://eproc.punjab.gov.in/nicgep/app",
        "classification": "shared_publication",
        "shared_with": "punjab-eproc",
        "checked_date": "2026-12-13",
        "detail": (
            "Live-probed 13 Dec 2026 with Crawl-delay: 10 pacing: health.punjab.gov.in/robots.txt (HTTP 200, permitted) and "
            "/?q=tenders (HTTP 200) load cleanly, but its sole linked Tender page (/?q=node/252) is completely empty (0 rows, 0 PDFs). "
            "No institutional tender register exists; monitor indirectly via Punjab eProcurement (Health and Family Welfare / "
            "Medical Wing / State Health Agency) and GeM."
        ),
    },
    "bbmb-nangal": {
        "url": "https://eprocure.gov.in/eprocure/app",
        "classification": "temporarily_unavailable",
        "shared_with": "cppp",
        "checked_date": "2026-12-14",
        "detail": (
            "Re-probed live 14 Dec 2026 (temporarily_unavailable): bbmb.gov.in/robots.txt (RFC 9309) and homepage now load "
            "HTTP 200, but both official tender endpoints (/tenderslist.htm and /tenderslist-hi.htm) return HTTP 500 Internal "
            "Server Error (/public-notices.htm has only non-medical dam/lease notices 2017-2026; /award-of-tenders.htm is "
            "post-award only). Monitor via CPPP (Bhakra Beas Management Board) and GeM until tenderslist.htm recovers."
        ),
    },
    "gmc-hamirpur": {
        "url": "https://hptenders.gov.in/nicgep/app",
        "classification": "blocked_by_portal",
        "shared_with": "hp-etenders",
        "checked_date": "2026-12-14",
        "detail": (
            "Re-probed live 14 Dec 2026 (blocked_by_portal): rgmchamirpur.org/robots.txt passes RFC 9309, but / serves an "
            "InfinityFree/ByetHost slowAES JavaScript anti-bot challenge gate (aes.js -> __test cookie -> /?i=1). Bypassing "
            "anti-bot challenge gates is prohibited by policy, and no alternate official .gov.in/.ac.in register exists. "
            "Monitor indirectly via Himachal Pradesh eTenders (DMER -> Dr. Radhakrishnan GMC Hamirpur) and GeM."
        ),
    },
    "nhm-himachal": {
        "url": "https://hptenders.gov.in/nicgep/app",
        "classification": "blocked_by_portal",
        "shared_with": "hp-etenders",
        "checked_date": "2026-12-14",
        "detail": (
            "Re-probed live 14 Dec 2026 in compliant Chromium (blocked_by_portal): nhm.hp.gov.in/robots.txt returns "
            "HTTP 403 ACCESS_DENIED (www.nhm.hp.gov.in fails strict TLS). Registered for interactive headed-browser "
            "handoff in captcha_sessions (entry_url=https://nhm.hp.gov.in/); monitor indirectly via Himachal Pradesh "
            "eTenders (HPMSCL / State Health Society NHM HP) and GeM."
        ),
    },
    "himachal-district-hospitals": {
        "url": "https://hptenders.gov.in/nicgep/app",
        "classification": "blocked_by_portal",
        "shared_with": "hp-etenders",
        "checked_date": "2026-12-14",
        "detail": (
            "Re-probed live 14 Dec 2026 in compliant Chromium (blocked_by_portal): dduzhshimla.hp.gov.in/robots.txt "
            "returns HTTP 403 ACCESS_DENIED (www.dduzhshimla.hp.gov.in fails strict TLS; health.hp.gov.in unreachable). "
            "Registered for interactive headed-browser handoff in captcha_sessions (entry_url=https://dduzhshimla.hp.gov.in/); "
            "monitor indirectly via Himachal Pradesh eTenders, HLL MCH packages, and GeM."
        ),
    },
    "mamc-agroha": {
        "url": "https://mamc.edu.in/tenders/",
        "classification": "automated_partial",
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked via compliant Playwright Chromium 14 Dec 2026: mamc.edu.in/robots.txt returned HTTP 200 "
            "(permits /tenders/ and /wp-content/uploads/YYYY/MM/*). /tenders/ returned 355 live notices "
            "(290 PDF/DOCX/JPG links + 65 scanned notice images, 42 Haryana NIC IDs, live ICU/Peads Ventilator "
            "and ICU equipment notices). Wired in ADAPTERS with auto_documents=True and browser_documents=True "
            "(PDF/DOCX/JPG verified live via fetch_binary_via_browser); Haryana eTenders and GeM separately publish bids."
        ),
    },
    "slbsgmch-nerchowk": {
        "url": "https://hptenders.gov.in/nicgep/app",
        "classification": "blocked_by_portal",
        "shared_with": "hp-etenders",
        "checked_date": "2026-12-14",
        "detail": (
            "Re-probed live 14 Dec 2026 (blocked_by_portal): slbsgmchmandi.com still fails strict TLS verification "
            "(TLS_VERIFICATION_FAILED — self-signed expired certificate notAfter=May 22 2022; weakening TLS is prohibited), "
            "and no alternate official .gov.in/.ac.in register exists. Monitor indirectly via Himachal Pradesh eTenders "
            "(DMER -> SLBSGMCH Mandi at Nerchowk) and GeM."
        ),
    },
    "phsc": {
        "url": "https://phsc.punjab.gov.in/en/tendersProcurement",
        "classification": "automated_partial",
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked and verified live 14 Dec 2026: phsc.punjab.gov.in/robots.txt returned HTTP 200 (Allow: /) via scoped "
            "OP_LEGACY_SERVER_CONNECT with strict DigiCert cert + hostname verification. Procurement Wing (p1-3), Others, "
            "and Engg. Wing (Deep) returned 39+ live notices with verified first-party /sites/default/files/ PDF/DOC/DOCX "
            "downloads. Wired in ADAPTERS with auto_documents=True; Punjab eProcurement and GeM separately publish bids."
        ),
    },
    # --- Wave B Unlocked (5x ESIC) & Interactive-Handoff Blocked Hosts (GMCH-32, TMC, HBCH Punjab) ---
    "gmch-sector32": {
        "url": "https://etenders.chd.nic.in/nicgep/app",
        "classification": "blocked_by_portal",
        "shared_with": "chandigarh-etenders",
        "checked_date": "2026-12-14",
        "detail": (
            "Re-probed live 14 Dec 2026 in compliant Chromium (blocked_by_portal): both gmch.gov.in/robots.txt and "
            "www.gmch.gov.in/robots.txt return HTTP 403 ACCESS_DENIED. Registered for interactive headed-browser "
            "handoff in captcha_sessions (entry_url=https://gmch.gov.in/); monitor indirectly via Chandigarh eTenders "
            "(GMCH Sector 32) and GeM."
        ),
    },
    "esic": {
        "url": "https://esic.gov.in/tenders",
        "classification": "automated_partial",
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked and verified live 14 Dec 2026: esic.gov.in/robots.txt soft-404 handled per RFC 9309. "
            "Public table (._tbl-grid, pages 1-3 Quick / 1-6 Deep) returned 56 live non-regional rows (incl. "
            "Multipara Monitor bids 17875/2026 and 17856/2026) with direct /attachments/tenderfile/*.pdf links "
            "(strictly disjoint from the 4 regional ESIC slices). Wired in ADAPTERS with auto_documents=True."
        ),
    },
    "esic-punjab-chandigarh": {
        "url": "https://esic.gov.in/tenders",
        "classification": "automated_partial",
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked and verified live 14 Dec 2026: ESIC state=18 (Punjab/Chandigarh) filter plus national sweep "
            "returned 3 live Quick rows (6 with Deep pages 4-5 Ludhiana rows; Baddi/HP strictly excluded) with direct "
            "/attachments/tenderfile/*.pdf links and 0 overlap with other ESIC slices. Wired in ADAPTERS with auto_documents=True."
        ),
    },
    "esic-haryana": {
        "url": "https://esic.gov.in/tenders",
        "classification": "automated_partial",
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked and verified live 14 Dec 2026: ESIC state=8 (Haryana) filter plus national sweep returned 12 live "
            "Haryana rows (RO Haryana, Bahadurgarh, Faridabad) with direct /attachments/tenderfile/*.pdf links and 0 overlap "
            "with other ESIC slices. Wired in ADAPTERS with auto_documents=True."
        ),
    },
    "esic-baddi": {
        "url": "https://esic.gov.in/tenders",
        "classification": "automated_partial",
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked and verified live 14 Dec 2026: ESIC state=9 (Himachal Pradesh) filter plus national sweep returned "
            "3 live Baddi/HP rows (RO Baddi, ESIC Model Hospital Baddi) with direct /attachments/tenderfile/*.pdf links "
            "and 0 overlap with other ESIC slices. Wired in ADAPTERS with auto_documents=True."
        ),
    },
    "esic-rudrapur": {
        "url": "https://esic.gov.in/tenders",
        "classification": "automated_partial",
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked and verified live 14 Dec 2026: ESIC state=22 (Uttarakhand) filter plus national sweep returned 20 live "
            "ESIC Hospital Rudrapur rows (incl. Multipara Monitor bid 15355/2026) with direct /attachments/tenderfile/*.pdf "
            "links and 0 overlap with other ESIC slices. Wired in ADAPTERS with auto_documents=True."
        ),
    },
    "tmc": {
        "url": "https://eprocure.gov.in/eprocure/app",
        "classification": "blocked_by_portal",
        "shared_with": "cppp",
        "checked_date": "2026-12-14",
        "detail": (
            "Re-probed live 14 Dec 2026 in compliant Chromium (blocked_by_portal): tmc.gov.in/robots.txt returns an "
            "F5 BIG-IP ASM WAF block ('Request Rejected'). Registered for interactive headed-browser handoff in "
            "captcha_sessions (entry_url=https://tmc.gov.in/m_events/Events/Tenders, disjoint from hbch-punjab); "
            "monitor indirectly via CPPP (Tata Memorial Centre) and GeM."
        ),
    },
    "hbch-punjab": {
        "url": "https://eprocure.gov.in/eprocure/app",
        "classification": "blocked_by_portal",
        "shared_with": "cppp",
        "checked_date": "2026-12-14",
        "detail": (
            "Re-probed live 14 Dec 2026 in compliant Chromium (blocked_by_portal): hbchs.tmc.gov.in loads cleanly "
            "(HTTP 200) but links Tenders to tmc.gov.in/m_events/Events/Tenders where tmc.gov.in/robots.txt returns "
            "an F5 BIG-IP ASM WAF block, and hbchrcm.tmc.gov.in exposes no tender subpages (404). Registered for "
            "interactive headed-browser handoff in captcha_sessions with strict Sangrur/New Chandigarh partitioning; "
            "monitor indirectly via CPPP and GeM."
        ),
    },
    # --- Re-verified Temporarily Unavailable Host ---
    "gmsh-sector16": {
        "url": "https://chdpr.gov.in/advertisments/tenders",
        "classification": "temporarily_unavailable",
        "shared_with": "chandigarh-etenders",
        "checked_date": "2026-12-13",
        "detail": (
            "Re-probed live 13 Dec 2026: chdpr.gov.in/robots.txt still returns HTTP 500 (persistent since Nov 2026). "
            "Keep temporarily_unavailable until robots.txt recovers; monitor indirectly via Chandigarh eTenders (Health Department / GMSH-16) and GeM."
        ),
    },
}


INTERACTIVE_HANDOFF_KEYS: frozenset[str] = frozenset((
    "gmch-sector32", "tmc", "hbch-punjab", "nhm-himachal", "himachal-district-hospitals", "defence-eproc",
))

# Structured upstream health / access status for degraded, WAF/anti-bot, CAPTCHA, or robots-blocked portals.
UPSTREAM_STATUS_METADATA: dict[str, dict[str, str]] = {
    "bbmb-nangal": {
        "code": "http_500",
        "label": "Upstream HTTP 500",
        "detail": "bbmb.gov.in tender endpoints return HTTP 500; covered indirectly via CPPP and GeM.",
    },
    "gmsh-sector16": {
        "code": "http_500",
        "label": "Upstream HTTP 500",
        "detail": "chdcityhospital.gov.in tender listing returns HTTP 500; covered indirectly via Chandigarh eTenders and GeM.",
    },
    "slbsgmch-nerchowk": {
        "code": "expired_ssl",
        "label": "Expired SSL",
        "detail": "slbsgmchmandi.com serves an expired self-signed TLS certificate; covered indirectly via HP eTenders and GeM.",
    },
    "gmc-anantnag": {
        "code": "expired_ssl",
        "label": "Expired SSL",
        "detail": "gmcanantnag.net serves an expired TLS certificate; covered indirectly via J&K eTenders, JKMSCL, and GeM.",
    },
    "gmc-hamirpur": {
        "code": "anti_bot_wall",
        "label": "Anti-bot challenge",
        "detail": "rgmchamirpur.org serves an InfinityFree slowAES anti-bot wall; covered indirectly via HP eTenders and GeM.",
    },
    "gmch-sector32": {
        "code": "http_403_robots",
        "label": "Upstream HTTP 403",
        "detail": "gmch.gov.in returns HTTP 403 on robots.txt; available via Interactive Handoff and covered indirectly via Chandigarh eTenders and GeM.",
    },
    "nhm-himachal": {
        "code": "http_403_robots",
        "label": "Upstream HTTP 403",
        "detail": "nhm.hp.gov.in returns HTTP 403 on robots.txt; available via Interactive Handoff and covered indirectly via HP eTenders and GeM.",
    },
    "himachal-district-hospitals": {
        "code": "http_403_robots",
        "label": "Upstream HTTP 403",
        "detail": "dduzhshimla.hp.gov.in returns HTTP 403 on robots.txt; available via Interactive Handoff and covered indirectly via HP eTenders, HLL, and GeM.",
    },
    "tmc": {
        "code": "waf_blocked",
        "label": "F5 WAF blocked",
        "detail": "tmc.gov.in enforces an F5 BIG-IP ASM WAF block against automated crawlers; available via Interactive Handoff and covered indirectly via CPPP and GeM.",
    },
    "hbch-punjab": {
        "code": "waf_blocked",
        "label": "F5 WAF blocked",
        "detail": "HBCH Sangrur / New Chandigarh routes tenders to WAF-blocked tmc.gov.in; available via Interactive Handoff and covered indirectly via CPPP and GeM.",
    },
    "defence-eproc": {
        "code": "captcha_gated",
        "label": "CAPTCHA-gated",
        "detail": "defproc.gov.in tender search is CAPTCHA-gated with unverified robots.txt; available via Interactive Handoff and covered indirectly via CPPP and GeM.",
    },
    "ireps": {
        "code": "robots_disallowed",
        "label": "robots.txt disallowed",
        "detail": "Indian Railways eProcurement disallows automated access via robots.txt; strictly manual lookup only.",
    },
}

# Wave 3 remediation & net-new connector overlay (2026-12-14).
WAVE3_AUDITS_2026_12_14: dict[str, dict] = {
    "uttarakhand-medical-education": {
        "url": "https://medicaleducation.uk.gov.in/notice-category/tenders/",
        "classification": "automated_partial",
        "coverage_mode": "direct_automated",
        "indirect_sources": ["uttarakhand-etenders", "gem"],
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked 14 Dec 2026: medicaleducation.uk.gov.in/robots.txt HTTP 200 (permitted). S3WaaS /notice-category/tenders/ "
            "(1 active Dec 2026-Jan 2027 row) and /past-notices/tenders/ (6 archived rows) expose verified bucket-pinned PDFs on "
            "cdnbbsr.s3waas.gov.in. Wired in ADAPTERS with auto_documents=True."
        ),
    },
    "gmc-almora": {
        "url": "https://ssjgimsralmora.org/tenders.html",
        "classification": "automated_partial",
        "coverage_mode": "direct_automated",
        "indirect_sources": ["uttarakhand-etenders", "gem"],
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked 14 Dec 2026: ssjgimsralmora.org/robots.txt HTTP 404 (RFC 9309 permitted). /tenders.html exposes live CMS notices "
            "with verified first-party /assets/admin/uploads/*.pdf links. Wired in ADAPTERS with auto_documents=True; Uttarakhand eTenders "
            "and GeM separately publish equipment bids."
        ),
    },
    "gmc-srinagar-garhwal": {
        "url": "https://vcsgsrinagar.org/",
        "classification": "automated_partial",
        "coverage_mode": "direct_automated",
        "indirect_sources": ["uttarakhand-etenders", "gem"],
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked 14 Dec 2026: vcsgsrinagar.org/robots.txt HTTP 404 (RFC 9309 permitted). Recent Updates notice board returned 46 live "
            "notices (quotations, EDL, rate contracts) with verified first-party /p-contents/uploads/*.pdf links. Wired in ADAPTERS with "
            "auto_documents=True; Uttarakhand eTenders and GeM separately publish major equipment bids."
        ),
    },
    "uttarakhand-health": {
        "url": "https://uktenders.gov.in/nicgep/app",
        "classification": "shared_publication",
        "shared_with": "uttarakhand-etenders",
        "indirect_sources": ["uttarakhand-etenders", "gem"],
        "coverage_mode": "covered_via_shared_portal",
        "checked_date": "2026-12-14",
        "detail": (
            "Live-probed 14 Dec 2026: health.uk.gov.in/notice-category/tenders/ and /past-notices/tenders/ load HTTP 200 cleanly "
            "(robots permitted) but both report zero notices. Actively monitored via Uttarakhand eTenders (MHFW - DG Medical Health) and GeM."
        ),
    },
    "nhm-uttarakhand": {
        "url": "https://uktenders.gov.in/nicgep/app",
        "classification": "shared_publication",
        "shared_with": "uttarakhand-etenders",
        "indirect_sources": ["uttarakhand-etenders", "gem"],
        "coverage_mode": "covered_via_shared_portal",
        "checked_date": "2026-12-14",
        "detail": (
            "Live-probed 14 Dec 2026: nhm.uk.gov.in/notice-category/tenders/ and /past-notices/tenders/ load HTTP 200 cleanly "
            "(robots permitted) but both report zero notices. Actively monitored via Uttarakhand eTenders (Director NHM UKHFWS) and GeM."
        ),
    },
    "gmc-doon": {
        "url": "https://uktenders.gov.in/nicgep/app",
        "classification": "shared_publication",
        "shared_with": "uttarakhand-etenders",
        "indirect_sources": ["uttarakhand-etenders", "gem"],
        "coverage_mode": "covered_via_shared_portal",
        "checked_date": "2026-12-14",
        "detail": (
            "Live-probed 14 Dec 2026: gdmcuk.com/tenders/ displays 'Tenders - Coming soon' (0 tender rows). Actively monitored via "
            "Uttarakhand eTenders (Principal - Government Doon Medical College Dehradun) and GeM."
        ),
    },
    "gmc-haldwani": {
        "url": "https://uktenders.gov.in/nicgep/app",
        "classification": "shared_publication",
        "shared_with": "uttarakhand-etenders",
        "indirect_sources": ["uttarakhand-etenders", "uttarakhand-medical-education", "gem"],
        "coverage_mode": "covered_via_shared_portal",
        "checked_date": "2026-12-14",
        "detail": (
            "Live-probed 14 Dec 2026: medicaleducation.uk.gov.in/gmc-haldwani/ lists admission SOPs only; legacy gmchld domains unreachable. "
            "Actively monitored via Uttarakhand eTenders (Principal - GMC Haldwani), Uttarakhand DME tenders, and GeM."
        ),
    },
    "hnbumu": {
        "url": "https://uktenders.gov.in/nicgep/app",
        "classification": "shared_publication",
        "shared_with": "uttarakhand-etenders",
        "indirect_sources": ["uttarakhand-etenders", "gem"],
        "coverage_mode": "covered_via_shared_portal",
        "checked_date": "2026-12-14",
        "detail": (
            "Live-probed 14 Dec 2026: hnbumu.ac.in/tenders.html loads HTTP 200 (robots permitted) displaying 'No New Tender'. "
            "Actively monitored via Uttarakhand eTenders (VC-H.N. Bahuguna Medical Education University) and GeM."
        ),
    },
    "gmc-nahan": {
        "url": "https://hptenders.gov.in/nicgep/app",
        "classification": "shared_publication",
        "shared_with": "hp-etenders",
        "indirect_sources": ["hp-etenders", "gem"],
        "coverage_mode": "covered_via_shared_portal",
        "checked_date": "2026-12-14",
        "detail": (
            "Verified 14 Dec 2026: no official .hp.gov.in/.ac.in institutional tender site exists (squatted domain strictly excluded). "
            "Actively monitored via Himachal Pradesh eTenders (DMER / Dr. YSP GMC Nahan) and GeM."
        ),
    },
    "hpmscl": {
        "url": "https://hptenders.gov.in/nicgep/app",
        "classification": "shared_publication",
        "shared_with": "hp-etenders",
        "indirect_sources": ["hp-etenders", "gem"],
        "coverage_mode": "covered_via_shared_portal",
        "checked_date": "2026-12-14",
        "detail": (
            "Verified 14 Dec 2026: no standalone hpmscl.hp.gov.in portal exists; HPMSCL publishes official bids via Himachal Pradesh "
            "eTenders and GeM, both actively monitored."
        ),
    },
    "hmscl": {
        "url": "https://etenders.hry.nic.in/nicgep/app",
        "classification": "shared_publication",
        "shared_with": "haryana-etenders",
        "indirect_sources": ["haryana-etenders", "gem"],
        "coverage_mode": "covered_via_shared_portal",
        "checked_date": "2026-12-14",
        "detail": (
            "Open-tender page (hmscl.org.in/Notices.aspx) is empty; 58 active HMSCL Rate Contracts are ingested in /rate-contracts, "
            "and open bids are actively monitored via Haryana eTenders (HMSCL) and GeM."
        ),
    },
    "nhm-himachal": {
        "url": "https://hptenders.gov.in/nicgep/app",
        "classification": "blocked_by_portal",
        "shared_with": "hp-etenders",
        "indirect_sources": ["hp-etenders", "gem"],
        "coverage_mode": "interactive_handoff",
        "checked_date": "2026-12-14",
        "detail": (
            "Wave 2 verified: nhm.hp.gov.in/robots.txt returns HTTP 403 ACCESS_DENIED. Registered for on-demand Interactive Handoff in "
            "captcha_sessions and actively monitored indirectly via Himachal Pradesh eTenders (NHM HP / HPMSCL) and GeM."
        ),
    },
    "gmc-hamirpur": {
        "url": "https://hptenders.gov.in/nicgep/app",
        "classification": "shared_publication",
        "shared_with": "hp-etenders",
        "indirect_sources": ["hp-etenders", "gem"],
        "coverage_mode": "covered_via_shared_portal",
        "checked_date": "2026-12-14",
        "detail": (
            "Wave 2 verified: rgmchamirpur.org serves an InfinityFree slowAES anti-bot wall (bypass prohibited by policy) and no "
            "alternate official register exists. Actively monitored indirectly via Himachal Pradesh eTenders (DMER / GMC Hamirpur) and GeM."
        ),
    },
    "slbsgmch-nerchowk": {
        "url": "https://hptenders.gov.in/nicgep/app",
        "classification": "shared_publication",
        "shared_with": "hp-etenders",
        "indirect_sources": ["hp-etenders", "gem"],
        "coverage_mode": "covered_via_shared_portal",
        "checked_date": "2026-12-14",
        "detail": (
            "Wave 2 verified: slbsgmchmandi.com serves an expired May 2022 self-signed TLS certificate (weakening TLS prohibited) and "
            "no alternate official register exists. Actively monitored indirectly via Himachal Pradesh eTenders (DMER / SLBSGMCH Nerchowk) and GeM."
        ),
    },
    "gmch-sector32": {
        "url": "https://etenders.chd.nic.in/nicgep/app",
        "classification": "blocked_by_portal",
        "shared_with": "chandigarh-etenders",
        "indirect_sources": ["chandigarh-etenders", "gem"],
        "coverage_mode": "interactive_handoff",
        "checked_date": "2026-12-14",
        "detail": (
            "Re-probed live 14 Dec 2026 in compliant Chromium (blocked_by_portal): both gmch.gov.in/robots.txt and "
            "www.gmch.gov.in/robots.txt return HTTP 403 ACCESS_DENIED. Registered for on-demand Interactive Handoff in "
            "captcha_sessions (entry_url=https://gmch.gov.in/); monitor indirectly via Chandigarh eTenders (GMCH Sector 32) and GeM."
        ),
    },
    "tmc": {
        "url": "https://eprocure.gov.in/eprocure/app",
        "classification": "blocked_by_portal",
        "shared_with": "cppp",
        "indirect_sources": ["cppp", "gem"],
        "coverage_mode": "interactive_handoff",
        "checked_date": "2026-12-14",
        "detail": (
            "Re-probed live 14 Dec 2026 in compliant Chromium (blocked_by_portal): tmc.gov.in/robots.txt returns an F5 BIG-IP ASM "
            "WAF block ('Request Rejected'). Registered for on-demand Interactive Handoff in captcha_sessions "
            "(entry_url=https://tmc.gov.in/m_events/Events/Tenders, disjoint from hbch-punjab); monitor indirectly via CPPP and GeM."
        ),
    },
    "hbch-punjab": {
        "url": "https://eprocure.gov.in/eprocure/app",
        "classification": "blocked_by_portal",
        "shared_with": "cppp",
        "indirect_sources": ["cppp", "gem"],
        "coverage_mode": "interactive_handoff",
        "checked_date": "2026-12-14",
        "detail": (
            "Re-probed live 14 Dec 2026 in compliant Chromium (blocked_by_portal): hbchs.tmc.gov.in links Tenders to F5-blocked "
            "tmc.gov.in. Registered for on-demand Interactive Handoff in captcha_sessions with strict Sangrur/New Chandigarh "
            "partitioning; monitor indirectly via CPPP and GeM."
        ),
    },
    "himachal-district-hospitals": {
        "url": "https://hptenders.gov.in/nicgep/app",
        "classification": "blocked_by_portal",
        "shared_with": "hp-etenders",
        "indirect_sources": ["hp-etenders", "hll", "gem"],
        "coverage_mode": "interactive_handoff",
        "checked_date": "2026-12-14",
        "detail": (
            "Re-probed live 14 Dec 2026 in compliant Chromium (blocked_by_portal): dduzhshimla.hp.gov.in/robots.txt returns HTTP 403 "
            "ACCESS_DENIED. Registered for on-demand Interactive Handoff in captcha_sessions (entry_url=https://dduzhshimla.hp.gov.in/); "
            "monitor indirectly via Himachal Pradesh eTenders, HLL MCH packages, and GeM."
        ),
    },
    # --- Net-New Healthcare & Regional Connectors (6 newly wired direct HTTP adapters) ---
    "becil": {
        "url": "https://www.becil.com/offering-/tenders",
        "classification": "automated_partial",
        "coverage_mode": "direct_automated",
        "indirect_sources": ["cppp", "gem"],
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked and verified live 14 Dec 2026: robots.txt permitted, Drupal table.cols-7 returned 9 unique notices/page "
            "(p1 Quick, p1-3 Deep) with verified /sites/default/files/*.pdf downloads and /node/<id> corrigenda enrichment. "
            "Wired in ADAPTERS with auto_documents=True."
        ),
    },
    "hscc": {
        "url": "http://hsccltd.co.in/tender.html",
        "classification": "automated_partial",
        "coverage_mode": "direct_automated",
        "indirect_sources": ["cppp", "gem"],
        "checked_date": "2026-12-14",
        "detail": (
            "Verified live 14 Dec 2026: https://hsccindia.com/ links to http://hsccltd.co.in/tender.html (port 443 rejects TLS 1.2+; "
            "plain HTTP listing returns 100 unique hospital/CCB/AIIMS notices incl. GeM IDs). Wired with auto_documents=True using a "
            "narrowly scoped plain-HTTP PDF allowlist for first-party hsccltd.co.in tender documents; GeM/CPPP separately publish HSCC bids."
        ),
    },
    "csir-csio": {
        "url": "https://www.csio.res.in/PurchaseTenders.php",
        "classification": "automated_partial",
        "coverage_mode": "direct_automated",
        "indirect_sources": ["cppp", "gem"],
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked and verified live 14 Dec 2026: robots.txt permitted, PurchaseTenders.php returned 348 active purchase tenders "
            "with GeM/CSIO references, timestamps, and verified /upload/PurchaseTender/*.pdf downloads. Wired in ADAPTERS with auto_documents=True."
        ),
    },
    "iiser-mohali": {
        "url": "https://web.iisermohali.ac.in/noticeportal/tender-invitation",
        "classification": "automated_partial",
        "coverage_mode": "direct_automated",
        "indirect_sources": ["cppp", "gem"],
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked and verified live 14 Dec 2026: robots.txt permitted, Joomla noticeportal returned 10 rows/page (p1 Quick; "
            "p1-3 + Quotation Invitation in Deep) with bounded detail enrichment and verified /noticeportal/attachments/article/*.pdf downloads. "
            "Wired in ADAPTERS with auto_documents=True."
        ),
    },
    "gmc-handwara": {
        "url": "https://www.gmchandwara.co.in/tender.php",
        "classification": "automated_partial",
        "coverage_mode": "direct_automated",
        "indirect_sources": ["jk-etenders", "gem"],
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked and verified live 14 Dec 2026: robots.txt permitted, /tender.php returned 7 live department tenders with "
            "verified /pdf/*.pdf downloads. Wired in ADAPTERS with auto_documents=True; J&K eTenders and GeM separately publish formal e-tenders."
        ),
    },
    "gmc-rudrapur": {
        "url": "https://www.gmcrudrapur.com/tender.php",
        "classification": "automated_partial",
        "coverage_mode": "direct_automated",
        "indirect_sources": ["uttarakhand-etenders", "gem"],
        "checked_date": "2026-12-14",
        "detail": (
            "Unlocked and verified live 14 Dec 2026: robots.txt permitted, /tender.php returned live tender table with verified "
            "/admin/tender/*.pdf download. Wired in ADAPTERS with auto_documents=True; Uttarakhand eTenders and GeM separately publish bids."
        ),
    },
    # --- Reclassified J&K Shared-Portal Authorities, GMC Narnaul & Interactive-Handoff Defence Portal ---
    "gmc-kathua": {
        "url": "https://jktenders.gov.in/nicgep/app",
        "classification": "shared_publication",
        "shared_with": "jk-etenders",
        "indirect_sources": ["jk-etenders", "jkmscl", "gem"],
        "coverage_mode": "covered_via_shared_portal",
        "checked_date": "2026-12-14",
        "detail": (
            "Verified 14 Dec 2026: gmckathua.in/tenders.php renders committee PDFs rather than a structured institutional tender register. "
            "Official GMC Kathua procurement is actively monitored via J&K eTenders, JKMSCL, and GeM."
        ),
    },
    "gmc-doda": {
        "url": "https://jktenders.gov.in/nicgep/app",
        "classification": "shared_publication",
        "shared_with": "jk-etenders",
        "indirect_sources": ["jk-etenders", "jkmscl", "gem"],
        "coverage_mode": "covered_via_shared_portal",
        "checked_date": "2026-12-14",
        "detail": (
            "Verified 14 Dec 2026: gmcdoda.in has no reachable standalone institutional tender register (DNS unreachable). "
            "Official GMC Doda procurement is actively monitored via J&K eTenders, JKMSCL, and GeM."
        ),
    },
    "jk-district-hospitals": {
        "url": "https://jktenders.gov.in/nicgep/app",
        "classification": "shared_publication",
        "shared_with": "jk-etenders",
        "indirect_sources": ["jk-etenders", "jkmscl", "gem"],
        "coverage_mode": "covered_via_shared_portal",
        "checked_date": "2026-12-14",
        "detail": (
            "Verified 14 Dec 2026: J&K government district hospitals publish official procurement via shared state channels; "
            "actively monitored through J&K eTenders (Health and Medical Education / DHS Jammu & Kashmir), JKMSCL, and GeM."
        ),
    },
    "defence-eproc": {
        "url": "https://defproc.gov.in/nicgep/app",
        "classification": "blocked_by_portal",
        "shared_with": "cppp",
        "indirect_sources": ["cppp", "gem"],
        "coverage_mode": "interactive_handoff",
        "checked_date": "2026-12-14",
        "detail": (
            "Verified 14 Dec 2026 (blocked_by_portal): defproc.gov.in/robots.txt is unverified and tender search is CAPTCHA-gated. "
            "Registered for on-demand Interactive Handoff in captcha_sessions (entry_url=https://defproc.gov.in/nicgep/app); "
            "AFMS and Military Hospital bids are also monitored via CPPP and GeM."
        ),
    },
    "gmc-narnaul": {
        "url": "https://gmcmewat.ac.in/Tender",
        "classification": "shared_publication",
        "shared_with": "shkm-gmc",
        "indirect_sources": ["shkm-gmc", "haryana-etenders", "gem"],
        "coverage_mode": "covered_via_shared_portal",
        "checked_date": "2026-12-14",
        "detail": (
            "GMC Narnaul notices are published jointly on the monitored SHKM GMC Mewat listing alongside Haryana eTenders and GeM."
        ),
    },
}


def source_audits():
    audited = {}
    for file_name in (
        "phase6_national_source_audit.json",
        "phase6_priority_source_audit.json",
        "phase7_source_audit.json",
        "phase9_source_audit.json",
    ):
        path = Path(__file__).with_name(file_name)
        if path.is_file():
            audited.update(json.loads(path.read_text(encoding="utf-8")))
    audited.update(LIVE_SOURCE_AUDITS_2026_12_13)
    audited.update(WAVE3_AUDITS_2026_12_14)
    return audited


def read_source_activity(conn):
    return {row["source_key"]: row for row in conn.execute(text("""
        WITH latest AS (
            SELECT DISTINCT ON (p.source_key) p.source_key,p.scan_id,s.status AS scan_status,s.mode,s.started_at
            FROM scan_pages p JOIN scans s ON s.id=p.scan_id
            ORDER BY p.source_key,s.started_at DESC,s.id DESC
        ), scoped AS (
            SELECT l.source_key,l.mode,l.started_at,l.scan_status,count(*) AS expected_pages,
                count(*) FILTER (WHERE p.status='completed') AS completed_pages,
                count(*) FILTER (WHERE p.status<>'completed') AS remaining_pages,
                bool_or(p.status='failed' AND p.error_code='CAPTCHA_REQUIRED') AS has_captcha,
                bool_or(p.status IN ('pending','running')) AS in_progress,
                bool_or(l.scan_status<>'cancelled' AND h.block_code IS NULL AND (
                    (p.status='failed' AND p.retryable AND COALESCE(p.retry_at<=now(),true)
                     AND COALESCE(h.next_allowed<=now(),true)) OR
                    (p.status IN ('paused','deferred') AND NOT EXISTS (
                        SELECT FROM scan_pages held WHERE held.host=p.host AND held.status='failed' AND held.retry_at>now()
                    )))) AS can_resume
            FROM latest l JOIN scan_pages p USING(source_key,scan_id) JOIN scan_hosts h ON h.host=p.host
            GROUP BY l.source_key,l.mode,l.started_at,l.scan_status
        ), errors AS (
            SELECT DISTINCT ON (p.source_key) p.source_key,p.error_code,p.detail AS last_error
            FROM latest l JOIN scan_pages p USING(source_key,scan_id)
            WHERE p.status='failed' AND p.error_code IS NOT NULL
            ORDER BY p.source_key,p.last_attempt DESC NULLS LAST,p.page_number
        )
        SELECT scoped.*,errors.error_code,errors.last_error FROM scoped LEFT JOIN errors USING(source_key)
    """)).mappings()}


def read_source_tenders(conn):
    return {row["source_key"]: row for row in conn.execute(text("""
        WITH seen AS (
            SELECT source_key,tender_id FROM source_observations WHERE tender_id IS NOT NULL
            UNION SELECT source_key,id FROM tenders
        )
        SELECT s.source_key,count(*) AS candidates,
            count(*) FILTER (WHERE EXISTS (SELECT FROM tender_items i WHERE i.tender_id=t.id AND i.classification='confirmed')) AS confirmed_equipment,
            count(*) FILTER (WHERE a.id IS NOT NULL) AS verified_active
        FROM seen s JOIN tenders t ON t.id=s.tender_id LEFT JOIN active_tenders a ON a.id=t.id
        WHERE t.review_state<>'excluded' GROUP BY s.source_key
    """)).mappings()}


def recovery_action(automation, activity):
    if automation == "user_disabled":
        return None
    if activity.get("has_captcha"):
        return "Launch Solve CAPTCHA & Retry in Human Assistance to bootstrap a fresh portal session."
    if activity.get("can_resume"):
        return "Resume remaining pages in Scan Monitor."
    if activity.get("in_progress"):
        return "Check the running scan in Scan Monitor."
    if activity.get("last_error"):
        return "Review the latest portal error in Scan Monitor."
    return {
        "manual_only": "Open the official portal and import the evidence.",
        "shared_publication": "Use the monitored shared portal for current listings.",
        "permission_required": "Manual official lookup or written portal permission is needed.",
        "blocked_by_portal": "Direct automated access is blocked by the portal (WAF/TLS/robots); monitor via indirect GeM/NIC coverage or manual lookup.",
        "temporarily_unavailable": "Recheck official access before enabling collection.",
        "automated_partial": "Validate the remaining listing scope.",
    }.get(automation)


def discovery_methods(key):
    if key in PORTALS:
        return (["Rolling tenders and corrigenda", "Closing Today"]
                + (["Closing within seven days"] if key in WEEK_SOURCES else [])
                + (["Public organisation listings"] if key in ORGANISATIONS else []))
    if key == "gem":
        return ["Public keyword search", "Advanced category, BOQ, buyer and consignee searches"]
    if key == "gem-global":
        return ["Public Global Tender Enquiry ongoing list"]
    if key == "aiims-bilaspur":
        return ["Institutional GeM, CPPP and notice-inviting-quotation sections"]
    if key == "aiims-jammu":
        return ["AIIMS Jammu current tenders (/tenders-new/), all quotations (/all-quotations/), and open-tenders archive (/open-tenders/)"]
    if key == "aiims-rishikesh":
        return ["AIIMS Rishikesh New Tenders register (including Kichha Satellite Centre bids)"]
    if key == "hll":
        return ["Current HLL tender register (dynamic pages 1–12) and regional equipment package/amendment details"]
    if key == "hites":
        return ["HITES public current tender JSON API (api.hllhites.com) and tenderFile official PDF attachments"]
    if key == "icmr":
        return ["ICMR public tender register (pages 1–6 plus date-aware dynamic follow-ups up to page 10)"]
    if key == "gmc-patiala":
        return ["GMC Patiala institutional tender table (full single-page register)"]
    if key == "nhm-punjab":
        return ["NHM Punjab Active and Closed institutional tender sections"]
    if key == "aims-mohali":
        return ["AIMS Mohali institutional tender table (/en/tenders/) and first-party PDFs"]
    if key == "aimss":
        return ["AIMSS Chamiana institutional tender cards (tender.php) and first-party PDFs"]
    if key == "rpgmc-tanda":
        return ["Dr. RPGMC Tanda institutional tender table (/tenders/) and first-party PDFs"]
    if key == "skims":
        return ["SKIMS Soura Imports, Purchase I, Purchase II, and SKIMS MC&H Bemina registers"]
    if key == "pilbs-mohali":
        return ["PILBS Mohali institutional tender table (/en/downloads/tenders/) and first-party PDFs"]
    if key == "aiims-central":
        return ["AIIMS New Delhi active tender table (/index.php/en/tenders/aiims-tender, excluding NCI Jhajjar) and detail PDFs"]
    if key == "aiims-nci-jhajjar":
        return ["AIIMS central tender feed strictly scoped to NCI-AIIMS Badsa/Jhajjar notices and detail PDFs"]
    if key == "aiims-bathinda":
        return ["AIIMS Bathinda Open Tenders, Limited Tenders, and Quotations (ProcurementTypes.aspx) with first-party PDFs"]
    if key == "pgimer-satellites":
        return ["PGIMER View_Catg.jsp strictly scoped to Sangrur/Una/Ferozepur/Mullanpur satellite centres and tenderViewNew.jsp PDFs"]
    if key == "haryana-health":
        return ["Haryana Health Department S3WaaS active (/notice-category/tenders/) and archived (/past-notices/tenders/) tables with PDFs"]
    if key == "haryana-medical-education":
        return ["DMER Haryana institutional tender register (/site/Dmer/tender) and first-party /uploads/ PDFs"]
    if key == "gmc-baramulla":
        return ["Playwright headless browser adapter for GMC Baramulla Next.js Tenders tab and first-party PDFs"]
    if key == "bps-gmc":
        return ["Playwright headless browser adapter for BPS GMC Khanpur Kalan ASP.NET GridView postbacks and first-party PDFs"]
    if key == "gmc-amritsar":
        return ["Playwright headless browser adapter for GMC Amritsar Wix notices table and first-party PDFs"]
    if key == "pgimer-chandigarh":
        return ["Playwright headless browser adapter for PGIMER Chandigarh View_Catg.jsp iframe register (excluding satellite centres)"]
    if key == "esic":
        return ["ESIC public tender register (esic.gov.in/tenders, pages 1–3 Quick / 1–6 Deep, excluding 4 regional slices) and first-party PDFs"]
    if key == "esic-punjab-chandigarh":
        return ["ESIC tender register scoped to Punjab & Chandigarh (state=18 filter + national sweep, excluding Baddi/HP) and first-party PDFs"]
    if key == "esic-haryana":
        return ["ESIC tender register scoped to Haryana (state=8 filter + national sweep) and first-party PDFs"]
    if key == "esic-baddi":
        return ["ESIC tender register scoped to Himachal Pradesh / Baddi (state=9 filter + national sweep) and first-party PDFs"]
    if key == "esic-rudrapur":
        return ["ESIC tender register scoped to Uttarakhand / Rudrapur (state=22 filter + national sweep) and first-party PDFs"]
    if key == "phsc":
        return ["PHSC Procurement Wing (/en/tendersProcurement), Others (/en/otherstenders), and Engg. Wing (/en/tenders-Engg-Wing) with first-party PDFs/DOCs"]
    if key == "mamc-agroha":
        return ["Playwright headless browser adapter for MAMC Agroha (/tenders/) with browser-backed PDF/DOCX/JPEG retrieval"]
    if key == "uttarakhand-medical-education":
        return ["Uttarakhand DME S3WaaS active (/notice-category/tenders/) and archived (/past-notices/tenders/) tables with bucket-pinned PDFs"]
    if key == "gmc-almora":
        return ["SSJGIMSR Almora public tenders page (/tenders.html) and first-party /assets/admin/uploads/ PDFs"]
    if key == "gmc-srinagar-garhwal":
        return ["VCSG Srinagar Garhwal Recent Updates notice board (vcsgsrinagar.org/) and first-party /p-contents/uploads/ documents"]
    if key == "becil":
        return ["BECIL public Drupal tender table (/offering-/tenders, p1 Quick / p1-3 Deep) with /sites/default/files/ PDFs and /node/ corrigenda"]
    if key == "hscc":
        return ["HSCC (India) Ltd. public tender register (http://hsccltd.co.in/tender.html) with hospital/CCB/AIIMS notices and GeM/CPPP cross-refs"]
    if key == "csir-csio":
        return ["CSIR-CSIO Chandigarh PurchaseTenders.php register with GeM/CSIO references and direct /upload/PurchaseTender/ PDFs"]
    if key == "iiser-mohali":
        return ["IISER Mohali noticeportal (Tender & Quotation Invitations) with detail enrichment and /noticeportal/attachments/article/ PDFs"]
    if key == "gmc-handwara":
        return ["GMC Handwara public tender table (/tender.php) and first-party /pdf/ PDFs"]
    if key == "gmc-rudrapur":
        return ["GMC Rudrapur public tender table (/tender.php) and first-party /admin/tender/ PDFs"]
    return ["Reviewed institutional listing"] if key in ADAPTERS else []


def checked_method(key, page):
    if key in PORTALS:
        if page.startswith("organisation:"):
            return "Public organisation listings"
        if page.startswith("closing-week:"):
            return "Closing within seven days"
        if page.startswith("closing-today:"):
            return "Closing Today"
        return "Rolling tenders and corrigenda"
    if key == "gem":
        return discovery_methods(key)[1 if page.startswith("deep:regional-") else 0]
    return next(iter(discovery_methods(key)), "Other saved listing")


def read_source_requirements(conn):
    sources = {row["key"]: row for row in conn.execute(text("SELECT key,name,url,status,detail FROM sources")).mappings()}
    validations = conn.execute(text("""
        SELECT source_key,scan_id,page_key,url,completed_at,scope_limit,error_code,status,observation_count FROM scan_pages
        WHERE completed_at IS NOT NULL OR error_code='CAPTCHA_REQUIRED' ORDER BY completed_at DESC NULLS LAST
    """)).mappings()
    by_source = defaultdict(list)
    for page in validations:
        by_source[page["source_key"]].append(page)
    document_checks = set(conn.execute(text("""
        SELECT DISTINCT t.source_key FROM tender_documents d JOIN tenders t ON t.id=d.tender_id
        WHERE d.provenance='official_retrieval'
    """)).scalars())
    activity = read_source_activity(conn)
    counts = read_source_tenders(conn)
    audits = source_audits()
    assistance = dict(conn.execute(text("""
        SELECT source_key,count(*) FROM scan_assistance WHERE status<>'resolved' GROUP BY source_key
    """)).all())
    narnaul = conn.execute(text("""SELECT count(*) AS observations,max(coalesce(reappeared_at,observed_at)) AS last_seen
        FROM source_observations WHERE source_key='shkm-gmc' AND payload->>'listing_institution'='gmc-narnaul'""")).mappings().one()
    by_key = {key: (group, label) for group, entries in REQUIRED.items() for key, label in entries}
    for key, source in sources.items():
        by_key.setdefault(key, ("Other registered sources", source["name"]))
    rows = []
    for key, (group, label) in by_key.items():
        source = sources.get(key)
        audit = audits.get(key, {})
        recent = activity.get(key, {})
        tenders = counts.get(key, {})
        pages = by_source[key]
        checked = [page for page in pages if page["completed_at"]]
        pagination = any(listing_position(key, p["page_key"], p["url"])[1] > 0 for p in checked)
        automation = ("implemented" if source and key in ADAPTERS else
                      "manual_only" if source and source["status"] == "manual_only" else "unimplemented")
        methods = defaultdict(list)
        for page in checked:
            methods[checked_method(key, page["page_key"])].append(page)
        shared = sources.get("shkm-gmc") if key == "gmc-narnaul" else None
        classification = audit.get("classification", "not_implemented")
        if classification not in CLASSIFICATIONS:
            classification = "not_implemented"
        if automation == "excluded":
            classification = "user_disabled"
        elif shared:
            classification = "shared_publication"
        elif automation == "implemented":
            gepnic2x_partial = key in GEPNIC2X_PARTIAL_PORTALS or any(
                "GePNIC 2X" in (p["scope_limit"] or "") for p in checked
            )
            classification = ("automated_validated" if any(p["observation_count"] for p in checked)
                              and not recent.get("remaining_pages") and classification != "automated_partial"
                              and not gepnic2x_partial
                              else "automated_partial")
        elif automation == "manual_only" and classification == "not_implemented":
            classification = "manual_only"
        shared_with_key = "shkm-gmc" if shared else audit.get("shared_with")
        raw_indirect = audit.get("indirect_sources")
        if raw_indirect:
            indirect_sources = list(dict.fromkeys(raw_indirect))
        elif shared_with_key:
            indirect_sources = [shared_with_key, "gem"] if shared_with_key != "gem" else ["gem"]
        else:
            indirect_sources = []
        coverage_mode = audit.get("coverage_mode") or (
            "direct_automated" if (automation == "implemented" or key in ADAPTERS)
            else "interactive_handoff" if key in INTERACTIVE_HANDOFF_KEYS
            else "covered_via_shared_portal" if (classification == "shared_publication" or shared_with_key)
            else "manual_only"
        )
        upstream_meta = audit.get("upstream_status") or UPSTREAM_STATUS_METADATA.get(key)
        upstream_status = dict(upstream_meta) if upstream_meta else None
        rows.append({
            "key": key, "name": label, "group": group, "registered": source is not None,
            "url": source["url"] if source else shared["url"] if shared else audit.get("url"),
            "automation": "shared_listing" if shared else automation,
            "classification": classification,
            "shared_with": shared_with_key,
            "indirect_sources": indirect_sources,
            "coverage_mode": coverage_mode,
            "upstream_status": upstream_status,
            "manual_check_date": audit.get("checked_date"),
            "unresolved_tasks": assistance.get(key, 0),
            "scan_scope": recent.get("mode"), "scan_started_at": recent.get("started_at"),
            "expected_pages": recent.get("expected_pages", 0), "completed_pages": recent.get("completed_pages", 0),
            "remaining_pages": recent.get("remaining_pages", 0), "can_resume": bool(recent.get("can_resume")),
            "candidates": tenders.get("candidates", 0), "confirmed_equipment": tenders.get("confirmed_equipment", 0),
            "verified_active": tenders.get("verified_active", 0), "last_error": recent.get("last_error"),
            "next_action": recovery_action(classification, recent),
            "discovery_methods": ["Narnaul notices published by SHKM"] if shared else discovery_methods(key),
            "method_checks": [{"method": method, "last_successful_validation": values[0]["completed_at"],
                               "pages_in_last_successful_scan": sum(p["scan_id"] == values[0]["scan_id"] for p in values)}
                              for method, values in methods.items()],
            "pagination_observed": pagination,
            "document_route": key in AUTOMATIC_SOURCES, "primary_source_originals_saved": key in document_checks,
            "corrigendum_route": key == "gem" or key in INSTITUTION_LISTINGS.values(),
            "captcha_observed": key in {"hpmscl"} | GEPNIC2X_PARTIAL_PORTALS or any(p["error_code"] == "CAPTCHA_REQUIRED" for p in pages),
            "last_successful_validation": narnaul["last_seen"] if shared else checked[0]["completed_at"] if checked else None,
            "limits": list(dict.fromkeys(([f"{narnaul['observations']} saved observations labeled Narnaul on the SHKM listing."] if shared else [])
                + [p["scope_limit"] for p in checked[:8] if p["scope_limit"]]
                + ([source["detail"]] if source and source["detail"] else [])
                + ([audit["detail"]] if audit.get("detail") else []))),
        })
    return {
        "rows": rows,
        "totals": {
            "registered": sum(row["registered"] for row in rows),
            **{status: sum(row["classification"] == status for row in rows) for status in CLASSIFICATIONS},
            "coverage_modes": {
                mode: sum(row["coverage_mode"] == mode for row in rows) for mode in COVERAGE_MODES
            },
        },
        "basis": "Page totals reflect the last planned scan for each source. Candidate totals count distinct saved tenders observed there. Document retrieval and legal checks are measured separately.",
    }
