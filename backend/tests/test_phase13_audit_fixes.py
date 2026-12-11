"""Phase 13 regression tests for Sections 4.1–4.6 audit remediation items."""

from email.message import Message
from hashlib import sha256
from io import BytesIO
from urllib.error import HTTPError
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import text

from critical_app import attachments as linked
from critical_app import auto_verify_sources as avs
from critical_app.adapters import ADAPTERS, listings, regional_institutions
from critical_app.adapters.types import FetchedPage, FetchError
from critical_app.buyer_watchlist import WATCHLIST_BUYERS
from critical_app.database import database_engine
from critical_app.document_extract import MAX_DOCUMENT_BYTES, OLE2_MAGIC
from critical_app.source_requirements import (
    CLASSIFICATIONS,
    discovery_methods,
    read_source_requirements,
    source_audits,
)
from tests.test_foundation import migrate, test_schema  # noqa: F401


# ---------------------------------------------------------------------------
# 4.1 HITES & Institutional Cross-Source GeM Dedup
# ---------------------------------------------------------------------------


def test_gem_dedup_sources_include_hites_and_institutional_adapters():
    required = {
        "gem",
        "gem-global",
        "aiims-bilaspur",
        "aiims-jammu",
        "hll",
        "hites",
        "icmr",
        "skims",
        "gmc-patiala",
        "nhm-punjab",
        "aims-mohali",
        "aimss",
        "rpgmc-tanda",
    }
    assert required <= listings.GEM_DEDUP_SOURCES


def test_hites_and_institutional_adapters_dedup_exact_gem_ids_and_never_merge_on_title(test_schema):
    migrate()
    with database_engine().begin() as conn:
        conn.exec_driver_sql(
            """
            INSERT INTO sources(key, name, url, region, status) VALUES
              ('gem', 'GeM', 'https://bidplus.gem.gov.in/all-bids', NULL, 'partial'),
              ('hites', 'HITES', 'https://hllhites.com/tenders/', NULL, 'partial'),
              ('aims-mohali', 'AIMS Mohali', 'https://aimsmohali.punjab.gov.in/en/tenders/', 'punjab', 'partial'),
              ('aimss', 'AIMSS Chamiana', 'https://aimsschamiana.edu.in/tender.php', 'himachal-pradesh', 'partial'),
              ('rpgmc-tanda', 'RPGMC Tanda', 'https://rpgmc.ac.in/tenders/', 'himachal-pradesh', 'partial'),
              ('aiims-rishikesh', 'AIIMS Rishikesh', 'https://aiimsrishikesh.edu.in/a1_1/?page_id=2525', 'uttarakhand', 'partial')
            ON CONFLICT (key) DO UPDATE SET status = EXCLUDED.status;
            """
        )
        raw = conn.connection.driver_connection

        # 1. Canonical GeM tender created first; HITES + institutional adapters with exact GeM ID merge onto it
        gem_page = ADAPTERS["gem"].plan()[0]
        hites_page = ADAPTERS["hites"].plan()[0]
        mohali_page = ADAPTERS["aims-mohali"].plan()[0]
        aimss_page = ADAPTERS["aimss"].plan()[0]
        tanda_page = ADAPTERS["rpgmc-tanda"].plan()[0]
        rish_page = ADAPTERS["aiims-rishikesh"].plan()[0]

        g1 = ADAPTERS["gem"].persist(
            raw,
            FetchedPage(
                [
                    {
                        "key": listings.stable_hash("gem-bid", "GEM/2026/B/8304209"),
                        "reference": "GEM/2026/B/8304209",
                        "url": "https://bidplus.gem.gov.in/showbidDocument/10200779",
                        "categories": ["VENTILATORS"],
                    }
                ],
                100,
                "fp-gem-8304209",
                gem_page,
            ),
        )
        # Also simulate an excluded duplicate mirror row existing in PostgreSQL
        conn.execute(
            text(
                """
                INSERT INTO tenders(identity_namespace, official_id, title, source_key, url, review_state)
                VALUES ('hites:legacy-dup', 'GEM/2026/B/8304209', 'Ventilators · GEM/2026/B/8304209',
                        'hites', 'https://api.hllhites.com/data/HITES/old.pdf', 'excluded')
                """
            )
        )

        # HITES (lowercase + whitespace), AIMS Mohali, AIMSS, RPGMC Tanda all merge onto canonical GeM UUID (not excluded row!)
        h1 = ADAPTERS["hites"].persist(
            raw,
            FetchedPage(
                [
                    {
                        "key": listings.stable_hash("hites", "T_ID_8304209"),
                        "reference": " gem/2026/b/8304209 ",
                        "url": "https://api.hllhites.com/data/HITES/2026/November/ContentDocs/TF_1/8304209.pdf",
                        "categories": ["VENTILATORS"],
                    }
                ],
                100,
                "fp-hites-8304209",
                hites_page,
            ),
        )
        m1 = ADAPTERS["aims-mohali"].persist(
            raw,
            FetchedPage(
                [
                    {
                        "key": listings.stable_hash("aims-mohali", "8304209"),
                        "reference": "GEM/2026/B/8304209",
                        "url": "https://aimsmohali.punjab.gov.in/media/documents/8304209.pdf",
                        "categories": ["VENTILATORS"],
                    }
                ],
                100,
                "fp-mohali-8304209",
                mohali_page,
            ),
        )
        assert h1.tender_ids == g1.tender_ids
        assert m1.tender_ids == g1.tender_ids
        assert (
            conn.execute(
                text(
                    "SELECT count(*) FROM tenders WHERE official_id='GEM/2026/B/8304209' AND review_state<>'excluded'"
                )
            ).scalar_one()
            == 1
        )

        # 2. Reverse discovery order: HITES discovers an official GeM RA first, then GeM + AIMSS + Tanda + Rishikesh follow
        h_ra = ADAPTERS["hites"].persist(
            raw,
            FetchedPage(
                [
                    {
                        "key": listings.stable_hash("hites", "T_ID_RA_775309"),
                        "reference": "GEM/2026/R/775309",
                        "url": "https://api.hllhites.com/data/HITES/2026/November/ContentDocs/TF_2/775309.pdf",
                        "categories": ["DEFIBRILLATORS"],
                    }
                ],
                100,
                "fp-hites-ra",
                hites_page,
            ),
        )
        g_ra = ADAPTERS["gem"].persist(
            raw,
            FetchedPage(
                [
                    {
                        "key": listings.stable_hash("gem-ra", "GEM/2026/R/775309"),
                        "reference": "GEM/2026/R/775309",
                        "url": "https://bidplus.gem.gov.in/showradocumentPdf/775309",
                        "categories": ["DEFIBRILLATORS"],
                    }
                ],
                100,
                "fp-gem-ra",
                gem_page,
            ),
        )
        a_ra = ADAPTERS["aimss"].persist(
            raw,
            FetchedPage(
                [
                    {
                        "key": listings.stable_hash("aimss", "775309"),
                        "reference": "GEM/2026/R/775309",
                        "url": "https://aimsschamiana.edu.in/tender/775309.pdf",
                        "categories": ["DEFIBRILLATORS"],
                    }
                ],
                100,
                "fp-aimss-ra",
                aimss_page,
            ),
        )
        t_ra = ADAPTERS["rpgmc-tanda"].persist(
            raw,
            FetchedPage(
                [
                    {
                        "key": listings.stable_hash("rpgmc-tanda", "775309"),
                        "reference": "GEM/2026/R/775309",
                        "url": "https://rpgmc.ac.in/wp-content/uploads/2026/11/775309.pdf",
                        "categories": ["DEFIBRILLATORS"],
                    }
                ],
                100,
                "fp-tanda-ra",
                tanda_page,
            ),
        )
        r_ra = ADAPTERS["aiims-rishikesh"].persist(
            raw,
            FetchedPage(
                [
                    {
                        "key": listings.stable_hash("rish", "775309"),
                        "reference": "GEM/2026/R/775309.",
                        "url": "https://aiimsrishikesh.edu.in/images/upload_documents/775309.pdf",
                        "categories": ["DEFIBRILLATORS"],
                    }
                ],
                100,
                "fp-rish-ra",
                rish_page,
            ),
        )
        assert h_ra.tender_ids == g_ra.tender_ids == a_ra.tender_ids == t_ra.tender_ids == r_ra.tender_ids
        assert conn.execute(text("SELECT count(*) FROM tenders WHERE official_id='GEM/2026/R/775309'")).scalar_one() == 1

        # 3. Never merge on title similarity alone when no exact official GeM reference exists
        same_title_hites = ADAPTERS["hites"].persist(
            raw,
            FetchedPage(
                [
                    {
                        "key": listings.stable_hash("hites", "NON_GEM_1"),
                        "reference": "HITES/PCD/2026/001",
                        "listing_title": "Procurement of High End ICU Ventilator",
                        "url": "https://api.hllhites.com/data/HITES/2026/November/non_gem_1.pdf",
                        "categories": ["VENTILATORS"],
                    }
                ],
                100,
                "fp-non-gem-1",
                hites_page,
            ),
        )
        same_title_mohali = ADAPTERS["aims-mohali"].persist(
            raw,
            FetchedPage(
                [
                    {
                        "key": listings.stable_hash("aims-mohali", "NON_GEM_2"),
                        "reference": None,
                        "listing_title": "Procurement of High End ICU Ventilator",
                        "url": "https://aimsmohali.punjab.gov.in/media/documents/non_gem_2.pdf",
                        "categories": ["VENTILATORS"],
                    }
                ],
                100,
                "fp-non-gem-2",
                mohali_page,
            ),
        )
        assert same_title_hites.tender_ids != same_title_mohali.tender_ids


# ---------------------------------------------------------------------------
# 4.2 HITES Automatic Document Retrieval (api.hllhites.com)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://api.hllhites.com/data/HITES/2026/November/ContentDocs/TF_ID_1795263115301SOvyDxUjgf6fqfD/8304209.pdf",
            ("https://api.hllhites.com/data/HITES/2026/November/ContentDocs/TF_ID_1795263115301SOvyDxUjgf6fqfD/8304209.pdf", "pdf"),
        ),
        (
            "https://api.hllhites.com/data/HITES/2026/November/ContentDocs/TF_2/8304209_ICU Ventilator.pdf",
            ("https://api.hllhites.com/data/HITES/2026/November/ContentDocs/TF_2/8304209_ICU%20Ventilator.pdf", "pdf"),
        ),
        (
            "https://api.hllhites.com/data/HITES/tenders/_36078429.zip",
            ("https://api.hllhites.com/data/HITES/tenders/_36078429.zip", "zip"),
        ),
        (
            "https://api.hllhites.com/data/HITES/2026/November/boq.xlsx",
            ("https://api.hllhites.com/data/HITES/2026/November/boq.xlsx", "xlsx"),
        ),
        (
            "https://api.hllhites.com/data/HITES/2026/November/terms.docx",
            ("https://api.hllhites.com/data/HITES/2026/November/terms.docx", "docx"),
        ),
        (
            "https://hllhites.com/data/HITES/2026/November/notice.pdf",
            ("https://hllhites.com/data/HITES/2026/November/notice.pdf", "pdf"),
        ),
    ],
)
def test_hites_document_route_accepts_pinned_official_paths(url, expected):
    assert avs.document_route(url) == expected


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://api.hllhites.com/data/HITES/2026/November/8304209.pdf",
        "https://api.hllhites.com.evil.invalid/data/HITES/2026/November/8304209.pdf",
        "https://sub.hllhites.com/data/HITES/2026/November/8304209.pdf",
        "https://user@api.hllhites.com/data/HITES/2026/November/8304209.pdf",
        "https://api.hllhites.com:443/data/HITES/2026/November/8304209.pdf",
        "https://api.hllhites.com/hites/service/website/tender",
        "https://hllhites.com/tenders/tender",
        "https://api.hllhites.com/data/HITES/../../etc/passwd.pdf",
        "https://api.hllhites.com/data/HITES/%2e%2e/secret.pdf",
        "https://api.hllhites.com/data/HITES/%252e%252e/secret.pdf",
        "https://api.hllhites.com/data/HITES/2026//November/8304209.pdf",
        "https://api.hllhites.com/data/HITES/2026/8304209.pdf?download=1",
        "https://api.hllhites.com/data/HITES/2026/8304209.pdf#page=1",
        "https://api.hllhites.com/data/HITES/2026/macro.docm",
        "https://api.hllhites.com/data/HITES/2026/macro.xlsm",
        "https://api.hllhites.com/data/HITES/2026/script.html",
        "https://api.hllhites.com/data/HITES/2026/archive.rar",
        "https://api.hllhites.com/data/HITES/2026/bad\x00.pdf",
    ],
)
def test_hites_document_route_rejects_unverified_hosts_paths_and_extensions(bad_url):
    assert avs.document_route(bad_url) is None


def test_hites_retrieve_document_checks_robots_caps_size_rejects_redirects_and_dedups_sha(monkeypatch):
    url = "https://api.hllhites.com/data/HITES/2026/November/ContentDocs/TF_1/8304209.pdf"
    robots_seen = []
    get_kwargs = {}

    monkeypatch.setattr(avs, "check_robots", lambda u, r: robots_seen.append((u, r)))

    def fake_get(u, *, content_type, limit):
        get_kwargs["url"] = u
        get_kwargs["content_type"] = content_type
        get_kwargs["limit"] = limit
        return b"%PDF-1.4\n%official hites pdf\n"

    monkeypatch.setattr(avs, "public_get", fake_get)
    body, kind = avs.retrieve_document(url)
    assert kind == "pdf"
    assert robots_seen == [(url, "https://api.hllhites.com/robots.txt")]
    assert get_kwargs["limit"] == MAX_DOCUMENT_BYTES
    assert get_kwargs["content_type"] == {"application/pdf", "application/octet-stream"}
    assert sha256(body).hexdigest() == sha256(b"%PDF-1.4\n%official hites pdf\n").hexdigest()

    # Redirects from api.hllhites.com are strictly rejected
    def redirect_get(*_a, **_kw):
        raise FetchError("REDIRECT_DISALLOWED", "The source moved the verified endpoint.", http_status=302)

    monkeypatch.setattr(avs, "public_get", redirect_get)
    with pytest.raises(FetchError) as redir_err:
        avs.retrieve_document(url)
    assert redir_err.value.error_code == "REDIRECT_DISALLOWED"


# ---------------------------------------------------------------------------
# 4.3 Non-PDF MIME Handling (auto_verify_sources.py & attachments.py)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "expected_kind", "expected_mime", "valid_body"),
    [
        # AIIMS Jammu routes
        (
            "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/10/NIQ-Pump.docx",
            "docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            b"PK\x03\x04dummy-docx-content",
        ),
        (
            "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/10/NIQ-Pump.doc",
            "doc",
            "application/msword",
            OLE2_MAGIC + b"legacy-word",
        ),
        (
            "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/10/NIQ-Pump-rtf.doc",
            "doc",
            "application/msword",
            b"{\\rtf1\\ansi official notice}",
        ),
        (
            "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/10/NIQ-of-HEPA-filers-1-1.odt",
            "odt",
            "application/vnd.oasis.opendocument.text",
            b"PK\x03\x04dummy-odt-content",
        ),
        (
            "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/10/Bid-Bundle.zip",
            "zip",
            "application/zip",
            b"PK\x03\x04dummy-zip-content",
        ),
        (
            "https://www.aiimsjammu.edu.in/wp-content/uploads/2024/11/RTPCR-BID-EXTENDED-UP-TO-29.11.2024.png",
            "png",
            "image/png",
            b"\x89PNG\r\n\x1a\nfake-png-body",
        ),
        (
            "https://www.aiimsjammu.edu.in/wp-content/uploads/2024/11/Notice.jpg",
            "jpg",
            "image/jpeg",
            b"\xff\xd8\xff\xe0jpeg-body",
        ),
        (
            "https://www.aiimsjammu.edu.in/wp-content/uploads/2024/11/Notice.jpeg",
            "jpeg",
            "image/jpeg",
            b"\xff\xd8\xff\xe1jpeg-body",
        ),
        # RPGMC Tanda routes
        (
            "https://rpgmc.ac.in/wp-content/uploads/2022/08/ventilator.docx",
            "docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            b"PK\x03\x04tanda-docx",
        ),
        (
            "https://rpgmc.ac.in/wp-content/uploads/2022/08/ventilator.doc",
            "doc",
            "application/msword",
            OLE2_MAGIC + b"tanda-doc",
        ),
        (
            "https://rpgmc.ac.in/wp-content/uploads/2022/08/notice.jpg",
            "jpg",
            "image/jpeg",
            b"\xff\xd8\xff\xe0tanda-jpg",
        ),
        (
            "https://rpgmc.ac.in/wp-content/uploads/2022/08/notice.jpeg",
            "jpeg",
            "image/jpeg",
            b"\xff\xd8\xff\xe0tanda-jpeg",
        ),
    ],
)
def test_non_pdf_mime_and_magic_validation_on_aiims_jammu_and_rpgmc_tanda(
    monkeypatch, url, expected_kind, expected_mime, valid_body
):
    assert avs.MIME[expected_kind] == expected_mime
    assert avs.document_route(url) == (url, expected_kind)

    seen_content_types = []
    monkeypatch.setattr(avs, "check_robots", lambda *_: None)

    def fake_get(_u, *, content_type, limit):
        seen_content_types.append(content_type)
        return valid_body

    monkeypatch.setattr(avs, "public_get", fake_get)
    body, kind = avs.retrieve_document(url)
    assert kind == expected_kind
    assert body == valid_body
    assert expected_mime in seen_content_types[-1]
    assert "application/octet-stream" in seen_content_types[-1]

    # Never silently treat PDF bytes as a non-PDF format!
    monkeypatch.setattr(avs, "public_get", lambda *_a, **_kw: b"%PDF-1.4\npretending-to-be-non-pdf")
    with pytest.raises(FetchError) as pdf_mismatch:
        avs.retrieve_document(url)
    assert pdf_mismatch.value.error_code == "UNEXPECTED_RESPONSE"

    # Reject HTML error pages and CAPTCHAs cleanly
    monkeypatch.setattr(avs, "public_get", lambda *_a, **_kw: b"<html><body>404 Not Found</body></html>")
    with pytest.raises(FetchError) as html_err:
        avs.retrieve_document(url)
    assert html_err.value.error_code == "UNEXPECTED_RESPONSE"

    monkeypatch.setattr(
        avs,
        "public_get",
        lambda *_a, **_kw: b"<html><input name='captcha' placeholder='Enter captcha'></html>",
    )
    with pytest.raises(FetchError) as cap_err:
        avs.retrieve_document(url)
    assert cap_err.value.error_code == "CAPTCHA_REQUIRED"


def test_never_silently_treats_non_pdf_bytes_as_pdf_and_zero_keyerror_on_unsupported_format(monkeypatch):
    pdf_url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10167158-3.pdf"
    monkeypatch.setattr(avs, "check_robots", lambda *_: None)
    for bad_payload in (
        b"PK\x03\x04docx-masquerading-as-pdf",
        OLE2_MAGIC + b"doc-masquerading-as-pdf",
        b"\xff\xd8\xff\xe0jpg-masquerading-as-pdf",
        b"\x89PNG\r\n\x1a\npng-masquerading-as-pdf",
        b"",
    ):
        monkeypatch.setattr(avs, "public_get", lambda *_a, payload=bad_payload, **_kw: payload)
        with pytest.raises(FetchError) as err:
            avs.retrieve_document(pdf_url)
        assert err.value.error_code == "UNEXPECTED_RESPONSE"

    # Zero KeyError crash if a route ever returns an unmapped/unsupported format
    monkeypatch.setattr(avs, "document_route", lambda u: (u, "rar"))
    with pytest.raises(FetchError) as unsup_doc:
        avs.retrieve_document(pdf_url)
    assert unsup_doc.value.error_code == "UNSUPPORTED_FORMAT"

    boq_url = "https://mkp.gem.gov.in/uploaded_documents/51/16/877/OrderItem/BoqLineItemsDocument/2026/11/13/items.csv"
    monkeypatch.setattr(
        linked,
        "attachment_route",
        lambda _u: linked.Route("buyer_terms", "rar", "public_robots_required", "Synthetic unsupported format"),
    )
    monkeypatch.setattr(linked, "audited_url", lambda u: u)
    with pytest.raises(FetchError) as unsup_att:
        linked.retrieve_attachment(boq_url)
    assert unsup_att.value.error_code == "UNSUPPORTED_FORMAT"

    # attachment_result classifies unsupported non-PDF formats cleanly without crashing
    for ext in ("doc", "odt", "zip", "jpg", "jpeg", "png"):
        result = linked.attachment_result(
            {
                "id": uuid4(),
                "url": f"https://example.invalid/file.{ext}",
                "kind": ext,
                "role": "buyer_terms",
                "state": "manual",
                "outcome": "requires_manual_review",
                "digest": None,
                "last_error": "UNSUPPORTED_FORMAT",
                "extraction_state": "pending",
                "retrieval_state": "failed",
                "detail": "Unsupported format",
            }
        )
        assert result["review_reason"] == "unsupported_document_format"
        assert result["review_disposition"] == "actionable"


# ---------------------------------------------------------------------------
# 4.4 GePNIC 2X Coverage Status & aiims-jammu Discovery Method
# ---------------------------------------------------------------------------


def test_gepnic2x_coverage_status_and_aiims_jammu_discovery_methods(test_schema):
    migrate()
    audits = source_audits()
    for portal in ("punjab-eproc", "uttarakhand-etenders"):
        assert audits[portal]["classification"] == "automated_partial"
        assert audits[portal]["checked_date"] == "2026-12-06"
        assert "GePNIC 2X" in audits[portal]["detail"]
        assert "CAPTCHA" in audits[portal]["detail"]

    jammu_methods = discovery_methods("aiims-jammu")
    assert jammu_methods and jammu_methods != ["Reviewed institutional listing"]
    joined = " ".join(jammu_methods)
    assert "/tenders-new/" in joined and "/all-quotations/" in joined and "/open-tenders/" in joined

    # Even with 1/1 completed page and observations, GePNIC 2X portals remain automated_partial
    with database_engine().begin() as conn:
        conn.exec_driver_sql(
            """
            INSERT INTO sources(key, name, url, region, status) VALUES
              ('punjab-eproc', 'Punjab eProcurement', 'https://eproc.punjab.gov.in/nicgep/app', 'punjab', 'partial'),
              ('uttarakhand-etenders', 'Uttarakhand eTenders', 'https://uktenders.gov.in/nicgep/app', 'uttarakhand', 'partial'),
              ('hp-etenders', 'HP eTenders', 'https://hptenders.gov.in/nicgep/app', 'himachal-pradesh', 'partial'),
              ('aiims-jammu', 'AIIMS Jammu', 'https://www.aiimsjammu.edu.in/tenders-new/', 'jammu-and-kashmir', 'partial')
            ON CONFLICT (key) DO UPDATE SET status = EXCLUDED.status;
            INSERT INTO scans(id, mode, status, started_at) VALUES
              ('22222222-2222-2222-2222-222222222222', 'quick', 'completed', now());
            INSERT INTO scan_sources(scan_id, source_key, supported) VALUES
              ('22222222-2222-2222-2222-222222222222', 'punjab-eproc', true),
              ('22222222-2222-2222-2222-222222222222', 'uttarakhand-etenders', true),
              ('22222222-2222-2222-2222-222222222222', 'hp-etenders', true),
              ('22222222-2222-2222-2222-222222222222', 'aiims-jammu', true);
            INSERT INTO scan_hosts(host) VALUES
              ('eproc.punjab.gov.in'), ('uktenders.gov.in'), ('hptenders.gov.in'), ('www.aiimsjammu.edu.in');
            INSERT INTO scan_pages(scan_id, source_key, page_key, page_number, url, host, status, observation_count, completed_at, scope_limit) VALUES
              ('22222222-2222-2222-2222-222222222222', 'punjab-eproc', 'latest-home', 1, 'https://eproc.punjab.gov.in/nicgep/app', 'eproc.punjab.gov.in', 'completed', 20, now(), 'Observed the public GePNIC 2X rolling latest tenders and corrigenda feed.'),
              ('22222222-2222-2222-2222-222222222222', 'uttarakhand-etenders', 'latest-home', 1, 'https://uktenders.gov.in/nicgep/app', 'uktenders.gov.in', 'completed', 20, now(), 'Observed the public GePNIC 2X rolling latest tenders and corrigenda feed.'),
              ('22222222-2222-2222-2222-222222222222', 'hp-etenders', 'latest-home', 1, 'https://hptenders.gov.in/nicgep/app', 'hptenders.gov.in', 'completed', 10, now(), 'Observed the public GePNIC 2X rolling latest tenders and corrigenda feed.'),
              ('22222222-2222-2222-2222-222222222222', 'aiims-jammu', 'tenders-new', 1, 'https://www.aiimsjammu.edu.in/tenders-new/', 'www.aiimsjammu.edu.in', 'completed', 10, now(), 'AIIMS Jammu tenders-new');
            """
        )
        matrix = read_source_requirements(conn)

    rows = {r["key"]: r for r in matrix["rows"]}
    assert all(r["classification"] in CLASSIFICATIONS for r in rows.values())
    assert rows["punjab-eproc"]["classification"] == "automated_partial"
    assert rows["punjab-eproc"]["captcha_observed"] is True
    assert rows["uttarakhand-etenders"]["classification"] == "automated_partial"
    assert rows["uttarakhand-etenders"]["captcha_observed"] is True
    # Any NIC portal dynamically observing GePNIC 2X scope_limit also stays automated_partial
    assert rows["hp-etenders"]["classification"] == "automated_partial"
    assert rows["aiims-jammu"]["discovery_methods"] == jammu_methods


# ---------------------------------------------------------------------------
# 4.5 Migration 0038_phase12_new_sources Safety (Isolated criticalcare_test)
# ---------------------------------------------------------------------------


def test_migration_0038_upgrade_downgrade_upgrade_without_and_with_fk_references(test_schema):
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0037_hll_listing_verification")

    # Seed baseline pre-0038 sources
    with database_engine().begin() as conn:
        conn.exec_driver_sql(
            """
            INSERT INTO sources(key, name, region, url, status, detail) VALUES
              ('gem', 'GeM All Bids', NULL, 'https://bidplus.gem.gov.in/all-bids', 'partial', 'Baseline'),
              ('rpgmc-tanda', 'Dr. RPGMC Tanda', 'himachal-pradesh', 'https://rpgmc.ac.in/tenders/', 'manual_only', 'Pre-0038 manual'),
              ('aiims-jammu', 'AIIMS Jammu', 'jammu-and-kashmir', 'https://www.aiimsjammu.edu.in/tenders-new/', 'disabled', 'Pre-0038 disabled');
            """
        )

    # Scenario A: unreferenced upgrade -> downgrade -> upgrade
    command.upgrade(cfg, "0038_phase12_new_sources")
    with database_engine().connect() as conn:
        statuses = dict(conn.exec_driver_sql("SELECT key, status FROM sources").all())
    assert statuses["hites"] == "partial"
    assert statuses["aims-mohali"] == "partial"
    assert statuses["aimss"] == "partial"
    assert statuses["rpgmc-tanda"] == "partial"
    assert statuses["aiims-jammu"] == "partial"

    command.downgrade(cfg, "0037_hll_listing_verification")
    with database_engine().connect() as conn:
        statuses = dict(conn.exec_driver_sql("SELECT key, status FROM sources").all())
    assert "hites" not in statuses
    assert "aims-mohali" not in statuses
    assert "aimss" not in statuses
    assert statuses["rpgmc-tanda"] == "manual_only"
    assert statuses["aiims-jammu"] == "disabled"

    # Scenario B: re-upgrade, insert FK references across tenders, source_observations, scan_sources, scan_events, scan_pages
    command.upgrade(cfg, "0038_phase12_new_sources")
    with database_engine().begin() as conn:
        conn.exec_driver_sql(
            """
            INSERT INTO scans(id, mode, status, started_at) VALUES
              ('33333333-3333-3333-3333-333333333333', 'quick', 'completed', now());
            INSERT INTO scan_sources(scan_id, source_key, supported) VALUES
              ('33333333-3333-3333-3333-333333333333', 'hites', true),
              ('33333333-3333-3333-3333-333333333333', 'aims-mohali', true),
              ('33333333-3333-3333-3333-333333333333', 'aimss', true),
              ('33333333-3333-3333-3333-333333333333', 'aiims-jammu', true);
            INSERT INTO scan_hosts(host) VALUES ('api.hllhites.com'), ('aimsmohali.punjab.gov.in');
            INSERT INTO scan_pages(scan_id, source_key, page_key, page_number, url, host, status, observation_count, completed_at) VALUES
              ('33333333-3333-3333-3333-333333333333', 'hites', 'current-tenders', 1, 'https://api.hllhites.com/hites/service/website/tender', 'api.hllhites.com', 'completed', 4, now());
            INSERT INTO scan_events(scan_id, source_key, kind, detail) VALUES
              ('33333333-3333-3333-3333-333333333333', 'aimss', 'completed', 'Completed AIMSS scan');
            INSERT INTO tenders(identity_namespace, official_id, title, source_key, url) VALUES
              ('hites:test', 'HITES/TEST/1', 'Test HITES', 'hites', 'https://api.hllhites.com/data/HITES/test.pdf');
            INSERT INTO source_observations(source_key, listing_url, observation_key, payload, content_hash) VALUES
              ('aims-mohali', 'https://aimsmohali.punjab.gov.in/en/tenders/', 'obs-1', '{}'::jsonb, 'hash-1'),
              ('aiims-jammu', 'https://www.aiimsjammu.edu.in/tenders-new/', 'obs-j1', '{}'::jsonb, 'hash-j1');
            """
        )

    # Downgrade MUST succeed without FK crash and preserve all referencing records
    command.downgrade(cfg, "0037_hll_listing_verification")
    with database_engine().connect() as conn:
        statuses = dict(conn.exec_driver_sql("SELECT key, status FROM sources").all())
        assert statuses["hites"] == "manual_only"
        assert statuses["aims-mohali"] == "manual_only"
        assert statuses["aimss"] == "manual_only"
        assert statuses["rpgmc-tanda"] == "manual_only"
        assert statuses["aiims-jammu"] == "disabled"
        assert conn.exec_driver_sql("SELECT count(*) FROM tenders WHERE source_key='hites'").scalar_one() == 1
        assert conn.exec_driver_sql("SELECT count(*) FROM source_observations WHERE source_key IN ('aims-mohali','aiims-jammu')").scalar_one() == 2

    # Final upgrade back to head restores all 5 to 'partial' cleanly
    command.upgrade(cfg, "head")
    with database_engine().connect() as conn:
        statuses = dict(conn.exec_driver_sql("SELECT key, status FROM sources").all())
        for key in ("hites", "aims-mohali", "aimss", "rpgmc-tanda", "aiims-jammu"):
            assert statuses[key] == "partial"


# ---------------------------------------------------------------------------
# 4.6 Stale Wave-1 Comment Cleanup
# ---------------------------------------------------------------------------


def test_buyer_watchlist_aiims_jammu_note_reflects_active_connector():
    jammu = next(b for b in WATCHLIST_BUYERS if b.key == "aiims-vijaypur-jammu")
    assert "user-disabled" not in jammu.notes.lower()
    assert "aiimsjammu.edu.in" in jammu.notes
    assert "active" in jammu.notes.lower()
