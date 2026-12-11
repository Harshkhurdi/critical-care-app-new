"""Phase 14 surgical regression tests covering all 5 high-impact fixes."""

from datetime import datetime
from hashlib import sha256
import json
from uuid import uuid4

import pymupdf
import pytest
from sqlalchemy import text

from critical_app import auto_verify_evidence, scans, scans_worker
from critical_app.adapters import ADAPTERS, nic_organisations, nic_portal
from critical_app.adapters.types import FetchError
from critical_app.database import database_engine
from critical_app.delivery_geography import classify_delivery
from critical_app.document_extract import PARSER_VERSION, equipment_category, extract_document, label_text
from critical_app.documents import document_path, keep_original
from tests.test_auto_verify import BASE, BID, GEM, LIST, REF, seed
from tests.test_foundation import migrate, test_schema  # noqa: F401


def _make_pdf(pages: list[list[str]], *, creation_date: str | None = None) -> bytes:
    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page(width=595, height=842)
        y = 50
        for line in lines:
            page.insert_text((45, y), line, fontsize=10)
            y += 16
    if creation_date is not None:
        doc.set_metadata({"creationDate": creation_date, "modDate": creation_date})
    data = doc.tobytes()
    doc.close()
    return data


def _make_image_only_pdf(shade: int) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=200)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 32, 32), False)
    pix.clear_with(shade)
    page.insert_image(pymupdf.Rect(10, 10, 100, 100), pixmap=pix)
    data = doc.tobytes()
    doc.close()
    return data


# ---------------------------------------------------------------------------
# Fix 1: scans_worker.py — unreviewed_related_count 0 vs NULL equivalence
# ---------------------------------------------------------------------------

def test_unreviewed_related_count_zero_vs_null_does_not_stamp_legal_change(test_schema):
    migrate()
    tender_id = seed("aiims-jammu", "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10167158-3.pdf")
    obs_key = "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10167158-3.pdf"
    base_payload = {
        "url": obs_key,
        "linked_notices": [],
        "title": "Tender for ICU Ventilator",
    }
    with scans.transaction() as conn:
        # Remove seed's default observation so we control exact prior vs current payloads.
        conn.execute("DELETE FROM source_observations WHERE tender_id=%s", (tender_id,))
        conn.execute(
            """INSERT INTO source_observations(source_key,listing_url,observation_key,payload,content_hash,tender_id,observed_at)
               VALUES ('aiims-jammu',%s,%s,%s,'h1',%s,now()-interval '1 day')""",
            ("https://www.aiimsjammu.edu.in/tenders-new/", obs_key, json.dumps(base_payload), tender_id),
        )

    # 1) Adding "unreviewed_related_count": 0 when prior lacked the key must NOT stamp legal_change_at.
    with scans.transaction() as conn:
        conn.execute(
            """INSERT INTO source_observations(source_key,listing_url,observation_key,payload,content_hash,tender_id,observed_at)
               VALUES ('aiims-jammu',%s,%s,%s,'h2',%s,transaction_timestamp())""",
            (
                "https://www.aiimsjammu.edu.in/tenders-new/",
                obs_key,
                json.dumps({**base_payload, "unreviewed_related_count": 0}),
                tender_id,
            ),
        )
        scans_worker.queue_listing_verification(conn, "aiims-jammu", [str(tender_id)])
        stamped = conn.execute(
            "SELECT count(*) FROM source_observations WHERE tender_id=%s AND legal_change_at IS NOT NULL",
            (tender_id,),
        ).fetchone()[0]
        vlc = conn.execute(
            "SELECT count(*) FROM verification_listing_changes WHERE tender_id=%s",
            (tender_id,),
        ).fetchone()[0]
        holds = conn.execute(
            "SELECT count(*) FROM pending_tender_legal_review WHERE tender_id=%s AND kind='listing_change'",
            (tender_id,),
        ).fetchone()[0]
        assert (stamped, vlc, holds) == (0, 0, 0)

    # 2) Omitting "unreviewed_related_count" (or setting JSON null) when prior was 0 must ALSO NOT stamp.
    with scans.transaction() as conn:
        conn.execute("UPDATE source_observations SET observed_at=now()-interval '1 hour' WHERE tender_id=%s", (tender_id,))
        conn.execute(
            """INSERT INTO source_observations(source_key,listing_url,observation_key,payload,content_hash,tender_id,observed_at)
               VALUES ('aiims-jammu',%s,%s,%s,'h3',%s,transaction_timestamp())""",
            (
                "https://www.aiimsjammu.edu.in/tenders-new/",
                obs_key,
                json.dumps({**base_payload, "unreviewed_related_count": None}),
                tender_id,
            ),
        )
        scans_worker.queue_listing_verification(conn, "aiims-jammu", [str(tender_id)])
        assert conn.execute(
            "SELECT count(*) FROM source_observations WHERE tender_id=%s AND legal_change_at IS NOT NULL",
            (tender_id,),
        ).fetchone()[0] == 0

    # 3) Real increase 0/NULL -> 2 MUST stamp legal_change_at and record verification_listing_changes.
    with scans.transaction() as conn:
        conn.execute("UPDATE source_observations SET observed_at=now()-interval '30 minutes' WHERE tender_id=%s", (tender_id,))
        conn.execute(
            """INSERT INTO source_observations(source_key,listing_url,observation_key,payload,content_hash,tender_id,observed_at)
               VALUES ('aiims-jammu',%s,%s,%s,'h4',%s,transaction_timestamp())""",
            (
                "https://www.aiimsjammu.edu.in/tenders-new/",
                obs_key,
                json.dumps({**base_payload, "unreviewed_related_count": 2}),
                tender_id,
            ),
        )
        scans_worker.queue_listing_verification(conn, "aiims-jammu", [str(tender_id)])
        assert conn.execute(
            "SELECT count(*) FROM source_observations WHERE tender_id=%s AND legal_change_at IS NOT NULL",
            (tender_id,),
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT count(*) FROM verification_listing_changes WHERE tender_id=%s",
            (tender_id,),
        ).fetchone()[0] == 1

    # 4) Real decrease 2 -> 0 MUST also stamp legal_change_at.
    with scans.transaction() as conn:
        conn.execute("UPDATE source_observations SET observed_at=now()-interval '10 minutes' WHERE tender_id=%s", (tender_id,))
        conn.execute(
            """INSERT INTO source_observations(source_key,listing_url,observation_key,payload,content_hash,tender_id,observed_at)
               VALUES ('aiims-jammu',%s,%s,%s,'h5',%s,transaction_timestamp())""",
            (
                "https://www.aiimsjammu.edu.in/tenders-new/",
                obs_key,
                json.dumps({**base_payload, "unreviewed_related_count": 0}),
                tender_id,
            ),
        )
        scans_worker.queue_listing_verification(conn, "aiims-jammu", [str(tender_id)])
        assert conn.execute(
            "SELECT count(*) FROM source_observations WHERE tender_id=%s AND legal_change_at IS NOT NULL",
            (tender_id,),
        ).fetchone()[0] == 2


# ---------------------------------------------------------------------------
# Fix 2: auto_verify_evidence.py — /CreationDate metadata-only PDF equivalence
# ---------------------------------------------------------------------------

def test_pdf_originals_text_equivalent_distinguishes_metadata_diff_from_content_diff():
    lines_base = [
        "Bid Number: GEM/2026/B/8289539",
        "Dated: 23-11-2026",
        "Bid End Date/Time: 14-12-2026 18:00:00",
        "Item Category: Volumetric Infusion Pump (Q2)",
        "Total Quantity: 35",
        "Consignee Address: 181134, AIIMS Vijaypur, Jammu",
    ]
    pdf_a = _make_pdf([lines_base, ["Page two terms identical."]], creation_date="D:20261123154737+05'30'")
    pdf_b = _make_pdf([lines_base, ["Page two terms identical."]], creation_date="D:20261123154415+05'30'")
    pdf_qty_diff = _make_pdf(
        [[line.replace("35", "40") for line in lines_base], ["Page two terms identical."]],
        creation_date="D:20261123154415+05'30'",
    )
    pdf_clause_diff = _make_pdf(
        [lines_base, ["Page two terms modified by addendum."]],
        creation_date="D:20261123154415+05'30'",
    )
    pdf_extra_page = _make_pdf(
        [lines_base, ["Page two terms identical."], ["Extra annexure page."]],
        creation_date="D:20261123154415+05'30'",
    )
    scan_a = _make_image_only_pdf(120)
    scan_b = _make_image_only_pdf(200)

    assert sha256(pdf_a).hexdigest() != sha256(pdf_b).hexdigest()
    assert auto_verify_evidence.pdf_originals_text_equivalent(pdf_a, pdf_b) is True
    assert auto_verify_evidence.pdf_originals_text_equivalent(pdf_a, pdf_qty_diff) is False
    assert auto_verify_evidence.pdf_originals_text_equivalent(pdf_a, pdf_clause_diff) is False
    assert auto_verify_evidence.pdf_originals_text_equivalent(pdf_a, pdf_extra_page) is False
    assert auto_verify_evidence.pdf_originals_text_equivalent(scan_a, scan_b) is False


def test_persist_document_skips_false_conflict_on_creation_date_only_diff_and_keeps_strict_conflict(
    test_schema, monkeypatch, tmp_path
):
    migrate()
    monkeypatch.setenv("CRITICALCARE_RUNTIME_DIR", str(tmp_path))
    tender_id = seed("gem", GEM)
    lines = [
        f"Bid Number: {REF}",
        "Dated: 23-11-2026",
        "Bid End Date/Time: 14-12-2099 18:00:00",
        "Item Category: Volumetric Infusion Pump (Q2)",
        "Consignee Address: 181134, AIIMS Vijaypur, Jammu",
    ]
    pdf_a = _make_pdf([lines], creation_date="D:20261123154737+05'30'")
    pdf_b = _make_pdf([lines], creation_date="D:20261123154415+05'30'")
    pdf_diff = _make_pdf([lines + ["Additional amended requirement."]], creation_date="D:20261123154900+05'30'")

    dig_a, dig_b, dig_diff = sha256(pdf_a).hexdigest(), sha256(pdf_b).hexdigest(), sha256(pdf_diff).hexdigest()
    assert len({dig_a, dig_b, dig_diff}) == 3

    findings_a = extract_document(pdf_a, "pdf", allow_ocr=False)
    findings_b = extract_document(pdf_b, "pdf", allow_ocr=False)
    findings_diff = extract_document(pdf_diff, "pdf", allow_ocr=False)

    with database_engine().begin() as conn:
        job = conn.execute(
            text("INSERT INTO verification_jobs(tender_id,action) VALUES(:id,'verify') RETURNING id,tender_id,action"),
            {"id": tender_id},
        ).mappings().one()
        tender = dict(conn.execute(text("SELECT * FROM tenders WHERE id=:id"), {"id": tender_id}).mappings().one())
        tender["manual_legal"] = tender["manual_review"] = False

        # 1) First official original confirms item cleanly.
        state_a, code_a, _ = auto_verify_evidence.persist_document(
            conn, job, tender, {"kind": "document", "url": GEM}, pdf_a, "pdf", dig_a, findings_a,
        )
        assert (state_a, code_a) == ("complete", None)

        # 2) Second copy with 3-byte /CreationDate-only diff must NOT flag conflict or duplicate tender_items.
        tender = dict(conn.execute(text("SELECT * FROM tenders WHERE id=:id"), {"id": tender_id}).mappings().one())
        tender["manual_legal"] = tender["manual_review"] = False
        mirror_url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10183834.pdf"
        state_b, code_b, _ = auto_verify_evidence.persist_document(
            conn, job, tender, {"kind": "document", "url": mirror_url}, pdf_b, "pdf", dig_b, findings_b,
        )
        assert (state_b, code_b) == ("complete", None)
        assert conn.scalar(text("SELECT auto_verification_conflict FROM tenders WHERE id=:id"), {"id": tender_id}) is False
        assert conn.scalar(
            text("SELECT count(*) FROM tender_items WHERE tender_id=:id AND classification='confirmed'"),
            {"id": tender_id},
        ) == 1

        # 3) Text-equivalent mirror with empty items (e.g. package-bound canonical original) must NOT fail ITEM_UNCONFIRMED.
        findings_b_no_items = {**findings_b, "items": []}
        state_b2, code_b2, _ = auto_verify_evidence.persist_document(
            conn, job, tender, {"kind": "document", "url": mirror_url}, pdf_b, "pdf", dig_b, findings_b_no_items,
        )
        assert (state_b2, code_b2) == ("complete", None)

        # 4) Stale MULTIPLE_VERSIONS_CONFLICT on pdf_b is cleanly resolved when pdf_b is re-verified.
        auto_verify_evidence.mark_conflict(
            conn, job, auto_verify_evidence.MULTIPLE_VERSIONS_CONFLICT, mirror_url, dig_b,
        )
        tender = dict(conn.execute(text("SELECT * FROM tenders WHERE id=:id"), {"id": tender_id}).mappings().one())
        tender["manual_legal"] = tender["manual_review"] = False
        assert tender["auto_verification_conflict"] is True
        state_b3, code_b3, _ = auto_verify_evidence.persist_document(
            conn, job, tender, {"kind": "document", "url": mirror_url}, pdf_b, "pdf", dig_b, findings_b,
        )
        assert (state_b3, code_b3) == ("complete", None)
        assert conn.scalar(text("SELECT auto_verification_conflict FROM tenders WHERE id=:id"), {"id": tender_id}) is False
        assert conn.scalar(
            text("SELECT count(*) FROM verification_evidence WHERE tender_id=:id AND field='resolved_version_conflict'"),
            {"id": tender_id},
        ) == 1

        # 5) Genuine content diff MUST still strictly flag auto_verification_conflict = True!
        tender = dict(conn.execute(text("SELECT * FROM tenders WHERE id=:id"), {"id": tender_id}).mappings().one())
        tender["manual_legal"] = tender["manual_review"] = False
        alt_url = "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10183834-v2.pdf"
        auto_verify_evidence.persist_document(
            conn, job, tender, {"kind": "document", "url": alt_url}, pdf_diff, "pdf", dig_diff, findings_diff,
        )
        assert conn.scalar(text("SELECT auto_verification_conflict FROM tenders WHERE id=:id"), {"id": tender_id}) is True


# ---------------------------------------------------------------------------
# Fix 3: delivery_geography.py — Hissar, Firozpur, Agroha/125047, en/em-dash
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("address", "expected_status", "expected_region", "expected_state", "expected_district", "expected_pin"),
    [
        ("***********HISSAR", "verified", "haryana", "Haryana", "Hisar", None),
        ("Hisar, Haryana", "verified", "haryana", "Haryana", "Hisar", None),
        ("Firozpur", "verified", "punjab", "Punjab", "Ferozepur", None),
        ("Ferozepur", "verified", "punjab", "Punjab", "Ferozepur", None),
        ("Divisional Railway Hospital, Northern Railway, Firozpur", "verified", "punjab", "Punjab", "Ferozepur", None),
        ("Agroha", "verified", "haryana", "Haryana", "Hisar", None),
        ("125047, Central Medical Store", "verified", "haryana", "Haryana", "Hisar", "125047"),
        ("Maharaja Agrasen Medical College, Agroha, 125047", "verified", "haryana", "Haryana", "Hisar", "125047"),
        ("MAMC Agroha", "verified", "haryana", "Haryana", "Hisar", None),
        (
            "123102,All India Institute of Medical Sciences (AIIMS), Rewari Majra M. Bhalkhi, Haryana – 123102",
            "verified", "haryana", "Haryana", "Rewari", "123102",
        ),
        ("AIIMS Rewari, Haryana — 123102", "verified", "haryana", "Haryana", "Rewari", "123102"),
        ("AIIMS Rewari, Haryana–123102", "verified", "haryana", "Haryana", "Rewari", "123102"),
    ],
)
def test_phase14_delivery_geography_aliases_and_dashes(
    address, expected_status, expected_region, expected_state, expected_district, expected_pin
):
    geo = classify_delivery(address)
    assert (geo.status, geo.region_key, geo.state, geo.district, geo.pin_code) == (
        expected_status, expected_region, expected_state, expected_district, expected_pin,
    )
    assert geo.reference_url and geo.reference_url.startswith("https://")


def test_phase14_delivery_geography_preserves_conflict_and_non_agroha_guards():
    assert classify_delivery("125047, Agroha, Punjab").status == "unknown"
    delhi = classify_delivery("MAMC, Bahadur Shah Zafar Marg, New Delhi")
    assert (delhi.status, delhi.state, delhi.institution) == ("outside", "Delhi", None)


# ---------------------------------------------------------------------------
# Fix 4: document_extract.py — "01 x VENTILATOR FOR ICU" + English/Hindi GeM
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("01 x VENTILATOR FOR ICU", "VENTILATORS"),
        ("02 × ICU Ventilator", "VENTILATORS"),
        ("VENTILATOR FOR ICU", "VENTILATORS"),
        ("Ventilator for NICU", "VENTILATORS"),
        ("NIV Ventilator for Adult and Paediatric", "VENTILATORS"),
        ("05 x Syringe Infusion Pump", "INFUSION_PUMPS"),
        ("10 x Multipara Patient Monitor", "PATIENT_MONITORS"),
        ("03 x Biphasic Defibrillator", "DEFIBRILLATORS"),
        # Strict negative controls: must NEVER match
        ("01 x Wind Ventilator", None),
        ("01 x AMC for Ventilator", None),
        ("01 x Battery for Syringe Infusion Pump", None),
        ("01 x ICU Bed", None),
        ("01 x Ventilator Circuit", None),
        ("Ventilator for Kitchen", None),
        ("Spare Parts for Ventilators", None),
        ("Paediatric Patient Bed for ICU and HDU", None),
    ],
)
def test_phase14_equipment_category_qty_prefix_and_clinical_ward(description, expected):
    assert equipment_category(description) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # 2024 / Jan-2025 English/Hindi order
        ("Bid Details/बड ववरण", "Bid Details"),
        ("Bid End Date/Time/बड बंद होने क तारख/समय", "Bid End Date/Time"),
        ("Bid Opening Date/Time/बड खुलने क तारख/समय", "Bid Opening Date/Time"),
        ("Ministry/State Name/मं ालय/रा!य का नाम", "Ministry/State Name"),
        ("Department Name/वभाग का नाम", "Department Name"),
        ("Organisation Name/संगठन का नाम", "Organisation Name"),
        ("Office Name/कायाल% य का नाम", "Office Name"),
        ("Total Quantity/कुल मा ा", "Total Quantity"),
        ("Item Category/मद केटेगर", "Item Category"),
        ("Bid Number/बोली 9मांक (बड सं<या):", "Bid Number"),
        ("Bid Number/बोली 9मांक (बड सं<या): GEM/2024/B/5245048", "Bid Number: GEM/2024/B/5245048"),
        ("Dated/=दनांक : 03-08-2024", "Dated: 03-08-2024"),
        ("Dated/Bदनांक : 05-10-2024", "Dated: 05-10-2024"),
        ("S.No./9. सं.", "S.No."),
        ("Consignee Reporting/Officer/ परेषती/Dरपो=ट[ग अिधकार", "Consignee Reporting/Officer"),
        ("Address/पता", "Address"),
        ("Quantity/मा ा", "Quantity"),
        ("Delivery Days/Bडलीवर के Bदन", "Delivery Days"),
        # 2025/2026 Hindi/English order (strictly preserved)
        ("बड संBया/Bid Number: GEM/2026/B/8305046", "Bid Number: GEM/2026/B/8305046"),
        ("बड बंद होने क तार ख/समय /Bid End Date/Time", "Bid End Date/Time"),
        ("मं ालय/रा!य का नाम/Ministry/State Name", "Ministry/State Name"),
        ("Cदनांक /Dated: 06-12-2026", "Dated: 06-12-2026"),
        ("GeMARPTS म' खोजी गई +,-ंग / Searched Strings used in GeMARPTS", "Searched Strings used in GeMARPTS"),
    ],
)
def test_label_text_supports_both_english_hindi_and_hindi_english(raw, expected):
    assert label_text(raw) == expected


def test_extract_document_recovers_8305046_and_2024_english_hindi_gem_pdfs():
    # 1) 8305046-style Indian Army Hisar ICU Ventilator PDF
    army_pdf = _make_pdf([
        [
            "Bid Details",
            "Bid Number: GEM/2026/B/8305046",
            "Dated: 06-12-2026",
            "Bid End Date/Time",
            "17-12-2026 17:00:00",
            "Organisation Name",
            "Indian Army",
            "Total Quantity",
            "1",
            "Item Category",
            "01 x VENTILATOR FOR ICU",
            "Consignee Address: ***********HISSAR",
        ]
    ])
    army = extract_document(army_pdf, "pdf", allow_ocr=False)
    assert army["parser_version"] == PARSER_VERSION
    assert army["fields"]["bid_reference"]["value"] == "GEM/2026/B/8305046"
    assert len(army["items"]) == 1
    assert army["items"][0]["category"] == "VENTILATORS"
    assert army["items"][0]["description"] == "01 x VENTILATOR FOR ICU"
    assert len(army["destinations"]) == 1
    assert army["destinations"][0]["geography"]["status"] == "verified"
    assert army["destinations"][0]["geography"]["region_key"] == "haryana"
    assert army["destinations"][0]["geography"]["district"] == "Hisar"

    # 2) 2024 English/Hindi GeM layout (both tab-separated table rows and line-by-line fields)
    html_2024 = (
        "<html><body><table>"
        "<tr><td>Bid End Date/Time/बड बंद होने क तारख/समय</td><td>24-08-2024 15:00:00</td></tr>"
        "<tr><td>Organisation Name/संगठन का नाम</td><td>All India Institute Of Medical Sciences (aiims)</td></tr>"
        "<tr><td>Office Name/कायाल% य का नाम</td><td>Jammu</td></tr>"
        "<tr><td>Item Category/मद केटेगर</td><td>Cardiac Monitor with defibrillator (Q2)</td></tr>"
        "</table>"
        "<p>Total Quantity/कुल मा ा</p><p>2</p>"
        "<p>Bid Number/बोली 9मांक (बड सं&lt;या):</p><p>GEM/2024/B/5245048</p>"
        "<p>Dated/=दनांक : 03-08-2024</p>"
        "</body></html>"
    ).encode("utf-8")
    old_gem = extract_document(html_2024, "html", allow_ocr=False)
    assert old_gem["fields"]["bid_reference"]["value"] == "GEM/2024/B/5245048"
    assert old_gem["fields"]["submission_deadline"]["value"] == "24-08-2024 15:00:00"
    assert old_gem["fields"]["publication_date"]["value"] == "03-08-2024"
    assert old_gem["fields"]["organization"]["value"] == "All India Institute Of Medical Sciences (aiims)"
    assert old_gem["fields"]["total_quantity"]["value"] == "2"
    assert [i["category"] for i in old_gem["items"]] == ["DEFIBRILLATORS"]

    # Also verify explicit English/Hindi GeM line-by-line PDF extraction (matching 2024 GeM PDFs)
    pdf_2024 = _make_pdf([
        [
            "Bid Details",
            "Bid End Date/Time",
            "24-08-2024 15:00:00",
            "Organisation Name",
            "All India Institute Of Medical Sciences (aiims)",
            "Total Quantity",
            "2",
            "Item Category",
            "Cardiac Monitor with defibrillator (Q2)",
            "Bid Number",
            "GEM/2024/B/5245048",
            "Dated: 03-08-2024",
        ]
    ])
    old_gem_pdf = extract_document(pdf_2024, "pdf", allow_ocr=False)
    assert old_gem_pdf["fields"]["bid_reference"]["value"] == "GEM/2024/B/5245048"
    assert [i["category"] for i in old_gem_pdf["items"]] == ["DEFIBRILLATORS"]


# ---------------------------------------------------------------------------
# Fix 5: adapters/nic_portal.py — GePNIC 2X closing-today CAPTCHA_REQUIRED
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("source", ["punjab-eproc", "uttarakhand-etenders"])
@pytest.mark.parametrize(
    "html",
    [
        "<p>Your session in the client area has expired. Click here to Re-Login</p>",
        '<form id="WebRightMenuLogin"><script src="/nggepnic_home_service/app.js"></script></form>',
    ],
)
def test_gepnic2x_secondary_pages_classify_session_gate_as_captcha_required(monkeypatch, source, html):
    adapter = ADAPTERS[source]
    day = datetime.now(nic_portal.IST).date().isoformat()
    closing = nic_portal.closing_page(source, day, 1)
    org_page = adapter.plan_deep()[0]

    monkeypatch.setattr(nic_portal, "check_robots", lambda *_: None)
    monkeypatch.setattr(nic_portal, "public_get", lambda *_, **__: html.encode())
    with pytest.raises(FetchError) as closing_err:
        adapter.fetch(closing)
    assert closing_err.value.error_code == "CAPTCHA_REQUIRED"

    if source in nic_portal.WEEK_SOURCES:
        week = nic_portal.week_page(source, day, 1)
        with pytest.raises(FetchError) as week_err:
            adapter.fetch(week)
        assert week_err.value.error_code == "CAPTCHA_REQUIRED"

    monkeypatch.setattr(nic_organisations, "check_robots", lambda *_: None)
    monkeypatch.setattr(nic_organisations, "public_get", lambda *_, **__: html.encode())
    with pytest.raises(FetchError) as org_err:
        adapter.fetch(org_page)
    assert org_err.value.error_code == "CAPTCHA_REQUIRED"


def test_gepnic2x_maintenance_still_source_unavailable_and_legacy_hp_keeps_auth_required(monkeypatch):
    day = datetime.now(nic_portal.IST).date().isoformat()
    monkeypatch.setattr(nic_portal, "check_robots", lambda *_: None)

    # Maintenance on GePNIC 2X must remain SOURCE_UNAVAILABLE (not CAPTCHA_REQUIRED).
    maint = b"<p>The portal is currently under maintenance.</p>"
    monkeypatch.setattr(nic_portal, "public_get", lambda *_, **__: maint)
    with pytest.raises(FetchError) as err:
        ADAPTERS["punjab-eproc"].fetch(nic_portal.closing_page("punjab-eproc", day, 1))
    assert err.value.error_code == "SOURCE_UNAVAILABLE"

    # Legacy hp-etenders session-expired page keeps AUTH_REQUIRED.
    session_expired = b"<p>Your session in the client area has expired. Click here to Re-Login</p>"
    monkeypatch.setattr(nic_portal, "public_get", lambda *_, **__: session_expired)
    with pytest.raises(FetchError) as hp_err:
        ADAPTERS["hp-etenders"].fetch(nic_portal.closing_page("hp-etenders", day, 1))
    assert hp_err.value.error_code == "AUTH_REQUIRED"


def test_gepnic2x_closing_today_creates_scan_assistance_task_instead_of_auth_block(test_schema, monkeypatch):
    migrate()
    day = datetime.now(nic_portal.IST).date().isoformat()
    closing = nic_portal.closing_page("punjab-eproc", day, 1)
    monkeypatch.setattr(nic_portal, "check_robots", lambda *_: None)
    monkeypatch.setattr(
        nic_portal,
        "public_get",
        lambda *_, **__: b"<p>Your session in the client area has expired. Click here to Re-Login</p>",
    )
    with scans.transaction() as conn:
        conn.execute(
            """INSERT INTO sources(key,name,url) VALUES ('punjab-eproc','Punjab eProcurement','https://eproc.punjab.gov.in/nicgep/app')
               ON CONFLICT DO NOTHING"""
        )
        scan_id = scans.start_scan(conn, mode="comprehensive", page_plan={"punjab-eproc": [closing]})
    assert scans_worker.process_one(uuid4()) is True
    with scans.transaction() as conn:
        host_block = conn.execute(
            "SELECT block_code FROM scan_hosts WHERE host='eproc.punjab.gov.in'"
        ).fetchone()[0]
        assert host_block == "CAPTCHA_REQUIRED"
        tasks = scans.assistance_tasks(conn)["tasks"]
        assert len(tasks) == 1
        assert tasks[0]["source_key"] == "punjab-eproc"
        assert tasks[0]["page_key"] == closing.key
        assert tasks[0]["status"] == "open"
        snap = scans.read_scan(conn, scan_id)["scan"]
        pb = next(s for s in snap["sources"] if s["key"] == "punjab-eproc")
        assert pb["status"] == "blocked_captcha"
