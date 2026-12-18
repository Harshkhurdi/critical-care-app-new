"""Seed the initial official portal registry without resetting observation status."""

import os

import psycopg

LISTING_URL = "https://www.aiimsjammu.edu.in/tenders-new/"
SOURCES = (
    ("gem", "GeM All Bids", None, "https://bidplus.gem.gov.in/all-bids"),
    ("gem-global", "GeM Global Tender Enquiry", None, "https://bidplus-global.gem.gov.in/"),
    ("cppp", "Central Public Procurement Portal", None, "https://eprocure.gov.in/eprocure/app"),
    ("cppp-epublish", "CPPP ePublishing", None, "https://eprocure.gov.in/epublish/app"),
    ("hll", "HLL Lifecare", None, "https://www.lifecarehll.com/tender"),
    ("hites", "HLL Infra Tech Services Limited (HITES)", None, "https://hllhites.com/tenders/"),
    ("icmr", "Indian Council of Medical Research", None, "https://www.icmr.gov.in/tenders"),
    ("becil", "Broadcast Engineering Consultants India Limited (BECIL)", None, "https://www.becil.com/offering-/tenders"),
    ("hscc", "HSCC (India) Limited", None, "http://hsccltd.co.in/tender.html"),
    ("aiims-central", "AIIMS New Delhi (Central Procurement)", None, "https://www.aiims.edu/index.php/en/tenders/aiims-tender"),
    ("esic", "Employees’ State Insurance Corporation", None, "https://esic.gov.in/tenders"),
    ("defence-eproc", "Defence eProcurement", None, "https://defproc.gov.in/nicgep/app"),
    ("punjab-eproc", "Punjab eProcurement", "punjab", "https://eproc.punjab.gov.in/nicgep/app"),
    ("chandigarh-etenders", "Chandigarh eTenders", "chandigarh", "https://etenders.chd.nic.in/nicgep/app"),
    ("hp-etenders", "Himachal Pradesh eTenders", "himachal-pradesh", "https://hptenders.gov.in/nicgep/app"),
    ("jk-etenders", "Jammu and Kashmir eTenders", "jammu-and-kashmir", "https://jktenders.gov.in/nicgep/app"),
    ("haryana-etenders", "Haryana eTenders", "haryana", "https://etenders.hry.nic.in/nicgep/app"),
    ("uttarakhand-etenders", "Uttarakhand eTenders", "uttarakhand", "https://uktenders.gov.in/nicgep/app"),
    ("aiims-jammu", "AIIMS Jammu", "jammu-and-kashmir", LISTING_URL),
    ("aiims-bathinda", "AIIMS Bathinda", "punjab", "https://aiimsbathinda.edu.in/ProcurementTypes.aspx"),
    ("aims-mohali", "Dr. B.R. Ambedkar State Institute of Medical Sciences, Mohali", "punjab", "https://aimsmohali.punjab.gov.in/en/tenders/"),
    ("pilbs-mohali", "Punjab Institute of Liver and Biliary Sciences, Mohali", "punjab", "https://pilbs.punjab.gov.in/en/downloads/tenders/"),
    ("gmc-patiala", "Government Medical College Patiala", "punjab", "https://tenders.gmcpatiala.edu.in/"),
    ("gmc-amritsar", "Government Medical College, Amritsar", "punjab", "https://www.gmc.edu.in/notices"),
    ("nhm-punjab", "National Health Mission, Punjab", "punjab", "https://nhm.punjab.gov.in/nhmwebsite/tender.php"),
    ("phsc", "Punjab Health Systems Corporation", "punjab", "https://phsc.punjab.gov.in/en/tendersProcurement"),
    ("esic-punjab-chandigarh", "ESIC in Punjab and Chandigarh", "punjab", "https://esic.gov.in/tenders"),
    ("pgimer-satellites", "PGIMER Satellite Centres", "punjab", "https://pgimer.edu.in/PGIMER_PORTAL/PGIMERPORTAL/Tender/JSP/View_Catg.jsp"),
    ("csir-csio", "CSIR-Central Scientific Instruments Organisation, Chandigarh", "chandigarh", "https://www.csio.res.in/PurchaseTenders.php"),
    ("iiser-mohali", "IISER Mohali", "punjab", "https://web.iisermohali.ac.in/noticeportal/tender-invitation"),
    ("aiims-bilaspur", "AIIMS Bilaspur", "himachal-pradesh", "https://aiimsbilaspur.edu.in/index.php/procurement/tender/gem"),
    ("aimss", "Atal Institute of Medical Super Specialities, Chamiana", "himachal-pradesh", "https://aimsschamiana.edu.in/tender.php"),
    ("esic-baddi", "ESIC Model Hospital, Baddi", "himachal-pradesh", "https://esic.gov.in/tenders"),
    ("aiims-rishikesh", "AIIMS Rishikesh", "uttarakhand", "https://aiimsrishikesh.edu.in/a1_1/?page_id=2525"),
    ("esic-rudrapur", "ESIC Hospital, Rudrapur", "uttarakhand", "https://esic.gov.in/tenders"),
    ("gmc-rudrapur", "Pt. Ram Sumer Shukla Government Medical College, Rudrapur", "uttarakhand", "https://www.gmcrudrapur.com/tender.php"),
    ("aiims-nci-jhajjar", "AIIMS National Cancer Institute, Jhajjar", "haryana", "https://www.aiims.edu/index.php/en/tenders/aiims-tender"),
    ("kcgmc-karnal", "Kalpana Chawla Government Medical College, Karnal", "haryana", "https://kcgmc.edu.in/Tender/Tender"),
    ("haryana-health", "Haryana Health Department", "haryana", "https://haryanahealth.gov.in/notice-category/tenders/"),
    ("esic-haryana", "ESIC in Haryana", "haryana", "https://esic.gov.in/tenders"),
    ("mamc-agroha", "Maharaja Agrasen Medical College, Agroha", "haryana", "https://mamc.edu.in/tenders/"),
    ("jkmscl", "Jammu and Kashmir Medical Supplies Corporation Limited", "jammu-and-kashmir", "https://www.jkmsclbusiness.com/tender.php"),
    ("skims", "SKIMS Soura", "jammu-and-kashmir", "https://skims.ac.in/index.php/tenders.html"),
    ("gmc-baramulla", "Government Medical College, Baramulla", "jammu-and-kashmir", "https://www.gmcbaramulla.ac.in/notifications"),
    ("gmc-handwara", "Government Medical College, Handwara", "jammu-and-kashmir", "https://www.gmchandwara.co.in/tender.php"),
    ("hpmscl", "Himachal Pradesh Medical Services Corporation Limited", "himachal-pradesh", "https://hptenders.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=page"),
    ("pgimer-chandigarh", "PGIMER Chandigarh", "chandigarh", "https://pgimer.edu.in/PGIMER_PORTAL/PGIMERPORTAL/Tender/JSP/Tender_Catg_View.jsp?countt=0"),
    ("igmc-shimla", "Indira Gandhi Medical College and Hospital, Shimla", "himachal-pradesh", "https://igmcshimla.edu.in/meta/meta_tender.jsp"),
    ("uhsr-rohtak", "University of Health Sciences, Rohtak", "haryana", "https://uhsr.ac.in/tenders"),
    ("hmscl", "Haryana Medical Services Corporation Limited", "haryana", "https://hmscl.org.in/Notices.aspx"),
    ("nhm-uttarakhand", "National Health Mission, Uttarakhand", "uttarakhand", "https://nhm.uk.gov.in/notice-category/tenders/"),
    ("uttarakhand-medical-education", "Department of Medical Education, Uttarakhand", "uttarakhand", "https://medicaleducation.uk.gov.in/notice-category/tenders/"),
    ("uttarakhand-health", "Department of Medical Health and Family Welfare, Uttarakhand", "uttarakhand", "https://health.uk.gov.in/notice-category/tenders/"),
    ("gmc-doon", "Government Doon Medical College, Dehradun", "uttarakhand", "https://gdmcuk.com/tenders/"),
    ("rpgmc-tanda", "Dr. Rajendra Prasad Government Medical College, Tanda", "himachal-pradesh", "https://rpgmc.ac.in/tenders/"),
    ("gmc-chamba", "Government Medical College, Chamba", "himachal-pradesh", "https://gmcchamba.edu.in/tenders/"),
    ("gmc-hamirpur", "Dr. Radhakrishnan Government Medical College, Hamirpur", "himachal-pradesh", "https://www.rgmchamirpur.org/index.php"),
    ("gmc-nahan", "Dr. Yashwant Singh Parmar Government Medical College, Nahan", "himachal-pradesh", "https://hptenders.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=page"),
    ("slbsgmch-nerchowk", "Shri Lal Bahadur Shastri Government Medical College and Hospital, Nerchowk", "himachal-pradesh", "https://slbsgmchmandi.com/noticeboard"),
    ("nhm-himachal", "National Health Mission, Himachal Pradesh", "himachal-pradesh", "https://nhm.hp.gov.in/tender"),
    ("haryana-medical-education", "Directorate of Medical Education and Research, Haryana", "haryana", "https://dmer.haryana.gov.in/site/Dmer/tender"),
    ("shkm-gmc", "SHKM Government Medical College, Nuh and GMC Narnaul notices", "haryana", "https://gmcmewat.ac.in/Tender"),
    ("bps-gmc", "Bhagat Phool Singh Government Medical College for Women, Khanpur Kalan", "haryana", "https://bpsgmckhanpur.ac.in/news-details.aspx"),
    ("gmc-haldwani", "Government Medical College, Haldwani", "uttarakhand", "https://medicaleducation.uk.gov.in/gmc-haldwani/"),
    ("hnbumu", "Hemwati Nandan Bahuguna Uttarakhand Medical Education University", "uttarakhand", "https://hnbumu.ac.in/tenders.html"),
    ("gmc-almora", "Soban Singh Jeena Government Institute of Medical Science and Research, Almora", "uttarakhand", "https://ssjgimsralmora.org/tenders.html"),
    ("gmc-srinagar-garhwal", "Veer Chandra Singh Garhwali Government Institute of Medical Science and Research", "uttarakhand", "https://vcsgsrinagar.org/"),
)
SHARED_PORTAL_SOURCES = {
    "hpmscl": "Covered via Himachal Pradesh eTenders (HPMSCL) and GeM buyer queries; no standalone institutional website exists.",
    "hmscl": "Open tenders covered via Haryana eTenders (HMSCL) and GeM buyer queries; 58 active approved rate contracts are tracked in Rate Contracts.",
    "nhm-uttarakhand": "Institutional tender page currently displays zero notices; covered via Uttarakhand eTenders (NHM UKHFWS) and GeM buyer queries.",
    "uttarakhand-health": "Institutional tender page currently displays zero notices; covered via Uttarakhand eTenders (DG Medical Health) and GeM buyer queries.",
    "gmc-doon": "Institutional tenders page shows Coming soon; covered via Uttarakhand eTenders (GMC Dehradun) and GeM buyer queries.",
    "gmc-hamirpur": "Institutional site serves an InfinityFree slowAES anti-bot wall; covered via Himachal Pradesh eTenders (DMER / GMC Hamirpur) and GeM buyer queries.",
    "gmc-nahan": "No standalone institutional tender register; covered via Himachal Pradesh eTenders (DMER / Dr. YSP GMC Nahan) and GeM buyer queries.",
    "slbsgmch-nerchowk": "Institutional site presents an expired self-signed TLS certificate; covered via Himachal Pradesh eTenders (DMER / SLBSGMCH Nerchowk) and GeM buyer queries.",
    "gmc-haldwani": "No live standalone tender table; covered via Uttarakhand eTenders (GMC Haldwani), Uttarakhand DME tenders, and GeM buyer queries.",
    "hnbumu": "Institutional tenders page shows No New Tender; covered via Uttarakhand eTenders (HNBUMU) and GeM buyer queries.",
}
INTERACTIVE_HANDOFF_SOURCES = {
    "nhm-himachal": "Institutional portal returns HTTP 403 on robots.txt; wired for on-demand Interactive Handoff and covered via Himachal Pradesh eTenders and GeM buyer queries.",
    "defence-eproc": "Defence eProcurement (defproc.gov.in) search is CAPTCHA-gated with unverified robots.txt; wired for on-demand Interactive Handoff and covered indirectly via CPPP and GeM buyer queries.",
}
# Kept empty so re-seeding never tags shared-portal or interactive-handoff authorities as manual_only.
MANUAL_SOURCES: dict[str, str] = {}
AUTOMATED_DEFAULTS = {
    "gmc-chamba": "Public tender listing connector is configured. Ingestion has not been verified.",
    "gem": "GeM ongoing bids. Each planned equipment search reads the first result page.",
    "hites": "Public HITES JSON tender API (api.hllhites.com) and first-party tender PDFs.",
    "aims-mohali": "Public AIMS Mohali tender table and first-party PDF notices.",
    "aimss": "Public AIMSS Chamiana tender cards and first-party PDF notices.",
    "rpgmc-tanda": "Public RPGMC Tanda tender register and first-party PDF notices.",
    "aiims-jammu": "Public AIIMS Jammu tenders, quotations, and archive register (robots-permitted).",
    "pilbs-mohali": "Public PILBS Mohali institutional tender table and first-party PDFs.",
    "aiims-central": "Public AIIMS New Delhi active tender table (excluding NCI Jhajjar) and detail PDFs.",
    "aiims-nci-jhajjar": "Public AIIMS tender feed scoped to NCI-AIIMS Badsa/Jhajjar and detail PDFs.",
    "aiims-bathinda": "Public AIIMS Bathinda Open Tenders, Limited Tenders, and Quotations with first-party PDFs.",
    "pgimer-satellites": "Public PGIMER View_Catg.jsp scoped to satellite centres (Sangrur/Una/Ferozepur/Mullanpur) and detail PDFs.",
    "haryana-health": "Public Haryana Health S3WaaS active and archived tender tables with bucket-pinned PDFs.",
    "haryana-medical-education": "Public DMER Haryana institutional tender register and first-party /uploads/ PDFs.",
    "gmc-baramulla": "Playwright headless browser adapter for GMC Baramulla Next.js Tenders tab and first-party PDFs.",
    "bps-gmc": "Playwright headless browser adapter for BPS GMC Khanpur Kalan ASP.NET GridView and first-party PDFs.",
    "gmc-amritsar": "Playwright headless browser adapter for GMC Amritsar Wix notices table and first-party PDFs.",
    "pgimer-chandigarh": "Playwright headless browser adapter for PGIMER Chandigarh View_Catg.jsp iframe register (excluding satellite centres).",
    "esic": "ESIC public tender register (national/central/Delhi/non-regional slice) and first-party /attachments/tenderfile/ PDFs.",
    "esic-punjab-chandigarh": "ESIC tender register strictly scoped to Punjab & Chandigarh units (Baddi/HP excluded) and first-party PDFs.",
    "esic-haryana": "ESIC tender register strictly scoped to Haryana units and first-party PDFs.",
    "esic-baddi": "ESIC tender register strictly scoped to Himachal Pradesh / Baddi units and first-party PDFs.",
    "esic-rudrapur": "ESIC tender register strictly scoped to Uttarakhand / Rudrapur units and first-party PDFs.",
    "phsc": "PHSC Procurement Wing, Others, and Engg. Wing Drupal tender tables with first-party /sites/default/files/ PDFs/DOCs.",
    "mamc-agroha": "Playwright headless browser adapter for MAMC Agroha (/tenders/) with browser-backed PDF/DOCX/JPEG retrieval.",
    "uttarakhand-medical-education": "Uttarakhand DME S3WaaS active and archived tender tables with bucket-pinned PDF attachments.",
    "gmc-almora": "SSJGIMSR Almora public tenders page (/tenders.html) and first-party /assets/admin/uploads/ PDFs.",
    "gmc-srinagar-garhwal": "VCSG Srinagar Garhwal Recent Updates notice board (vcsgsrinagar.org/) and first-party /p-contents/uploads/ documents.",
    "becil": "Public BECIL Drupal tender table (/offering-/tenders, p1 Quick / p1-3 Deep) with direct /sites/default/files/ PDFs and /node/ corrigenda enrichment.",
    "hscc": "Public HSCC (India) Ltd. tender register (http://hsccltd.co.in/tender.html; plain HTTP listing ingestion with narrowly allowlisted plain-HTTP PDF verification while port 443 rejects TLS 1.2+; monitor GeM/CPPP for HTTPS bid files).",
    "csir-csio": "Public CSIR-CSIO Chandigarh PurchaseTenders.php register with GeM/CSIO references and direct /upload/PurchaseTender/ PDFs.",
    "iiser-mohali": "Public IISER Mohali Joomla noticeportal (Tender & Quotation Invitations) with bounded detail enrichment for /noticeportal/attachments/article/ PDFs/XLS.",
    "gmc-handwara": "Public GMC Handwara tender table (/tender.php) with direct first-party /pdf/ PDFs.",
    "gmc-rudrapur": "Public GMC Rudrapur tender table (/tender.php) with direct first-party /admin/tender/ PDFs.",
}


def connect(dbname: str | None = None):
    if not os.environ.get("PGHOST"):
        raise RuntimeError("Load scripts/local.sh first to select the private PostgreSQL instance.")
    return psycopg.connect(dbname=dbname or os.environ.get("PGDATABASE") or "criticalcare")


def seed(connection):
    with connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO sources (key, name, region, url, detail)
            VALUES (%s, %s, %s, %s, 'Official portal registered. Ingestion has not been verified.')
            ON CONFLICT (key) DO UPDATE
            SET name = EXCLUDED.name,
                region = COALESCE(EXCLUDED.region, sources.region),
                url = EXCLUDED.url
            WHERE sources.name IS DISTINCT FROM EXCLUDED.name
               OR sources.region IS DISTINCT FROM COALESCE(EXCLUDED.region, sources.region)
               OR sources.url IS DISTINCT FROM EXCLUDED.url
            """,
            SOURCES,
        )
        cursor.executemany(
            """
            UPDATE sources
            SET status='covered_via_shared_portal', detail=%s
            WHERE key=%s AND status IN ('unscanned', 'manual_only', 'covered_via_shared_portal', 'interactive_handoff')
            """,
            [(detail, key) for key, detail in SHARED_PORTAL_SOURCES.items()],
        )
        cursor.executemany(
            """
            UPDATE sources
            SET status='interactive_handoff', detail=%s
            WHERE key=%s AND status IN ('unscanned', 'manual_only', 'covered_via_shared_portal', 'interactive_handoff')
            """,
            [(detail, key) for key, detail in INTERACTIVE_HANDOFF_SOURCES.items()],
        )
        if MANUAL_SOURCES:
            cursor.executemany(
                """
                UPDATE sources
                SET status='manual_only', detail=%s
                WHERE key=%s AND status IN ('unscanned', 'manual_only', 'covered_via_shared_portal', 'interactive_handoff')
                """,
                [(detail, key) for key, detail in MANUAL_SOURCES.items()],
            )
        cursor.executemany(
            """
            UPDATE sources
            SET status='unscanned', detail=%s
            WHERE key=%s AND status IN ('unscanned', 'manual_only', 'covered_via_shared_portal', 'interactive_handoff')
            """,
            [(detail, key) for key, detail in AUTOMATED_DEFAULTS.items()],
        )


if __name__ == "__main__":
    with connect() as connection:
        seed(connection)
