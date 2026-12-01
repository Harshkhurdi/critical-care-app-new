"""SKIMS archive checkpoints, shared references and listing-only classification."""

from html import escape

import pytest

from critical_app.adapters.skims import ADAPTER, ARCHIVE_PAGES, ORIGIN, QUICK_PAGES, enrich_documents, parse_listing
from critical_app.adapters.types import FetchedPage
from critical_app.database import database_engine

from .test_foundation import migrate, test_schema

CATEGORY = "51-materials-management-imports"
CANCELLATION = "Cancellation notice for GeM bid No. GEM/B/2026/7610104 for procurement of Mid End Ventilators"
CANDIDATE = "Abbreviated notice inviting e-tenders for supply and installation of infusion pumps"
DOCUMENT = ORIGIN + "/images/Tenders_Purchase/2025/Notice.pdf"


def listing(*titles, page=1):
    titles = [*titles, *("Supply of laboratory consumables" for _ in range(20 - len(titles)))]
    start = (page - 1) * 20 + 1
    rows = "".join(
        f'<tr class="sectiontableentry1"><td>{index}</td><td>'
        f'<a href="{CATEGORY}/{10000 + index}-notice.html">{escape(title)}</a>'
        "</td><td>91</td></tr>"
        for index, title in enumerate(titles, start)
    )
    return (
        '<form name="adminForm"><table><tr><td><table><tr><td>Filter</td></tr></table></td></tr>'
        "<tr><td>#</td><td>Article Title</td><td>Hits</td></tr>"
        f"{rows}<tr><td> </td></tr><tr><td>Pages</td></tr><tr><td>Page {page} of 43</td></tr>"
        "</table></form>"
    )


def test_category_archives_have_independent_checkpoint_keys():
    assert ADAPTER.plan() == list(QUICK_PAGES)
    assert ADAPTER.plan_deep() == [*QUICK_PAGES, *ARCHIVE_PAGES]
    assert [(page.key, page.number) for page in ADAPTER.plan_deep()] == [
        ("imports:1", 1), ("purchase-i:1", 2), ("purchase-ii:1", 3),
        ("imports:2", 4), ("purchase-i:2", 5), ("purchase-ii:2", 6),
        ("imports:3", 7), ("purchase-i:3", 8), ("purchase-ii:3", 9),
    ]
    archive = parse_listing(listing(CANDIDATE, page=2), ARCHIVE_PAGES[0])
    assert archive[0]["listing_notice_id"] == "10021"
    assert archive[0]["categories"] == ["INFUSION_PUMPS"]
    with pytest.raises(ValueError):
        parse_listing(listing(CANDIDATE), ARCHIVE_PAGES[0])
    third_page = ARCHIVE_PAGES[3]
    assert third_page.url.endswith("?start=40")
    assert parse_listing(listing(CANDIDATE, page=3), third_page)[0]["listing_notice_id"] == "10041"


def test_classification_respects_cancellation_spares_and_institution_exclusion():
    notices = parse_listing(listing(
        CANCELLATION,
        "Supply of spare parts for ventilators installed in the pulmonary ICU",
        "Notice: Opening of price bid for defibrillators",
        CANDIDATE,
        "Procurement of infusion pumps for AIIMS Jammu",
    ), QUICK_PAGES[0])
    cancelled, spare_parts, opening, tender = notices[:4]
    assert (cancelled["kind"], cancelled["reference"], cancelled["categories"]) == (
        "supplemental", "GEM/2026/B/7610104", [],
    )
    assert spare_parts["categories"] == []
    assert opening["kind"] == "supplemental" and opening["categories"] == []
    assert tender["categories"] == ["INFUSION_PUMPS"]
    assert len(notices) == 19


def test_detail_records_only_first_party_pdf_links_for_exact_article():
    notice = parse_listing(listing(CANCELLATION), QUICK_PAGES[0])[0]
    detail = (
        f'<meta name="title" content="{escape(CANCELLATION)}">'
        f'<a class="edocs_link" href="{DOCUMENT}">Download</a>'
        f'<a class="edocs_link" href="{DOCUMENT}">Download</a>'
        '<a class="edocs_link" href="https://external.example/notice.pdf">Download</a>'
        '<a class="edocs_link" href="/images/Tenders_Purchase/2025/a%2fb.pdf">Download</a>'
        '<iframe src="https://external.example/embed/notice.pdf">Embedded viewer</iframe>'
    )
    enrich_documents(notice, detail)
    assert notice["linked_notices"] == [{"label": "Listed official document", "url": DOCUMENT}]
    assert notice["url"] == notice["notice_url"]
    with pytest.raises(ValueError):
        enrich_documents(notice, detail.replace(CANCELLATION, CANDIDATE))


def test_reject_unrecognized_or_duplicate_notice_links():
    valid = listing(CANDIDATE)
    for html in (
        valid.replace(f"{CATEGORY}/10001-notice.html", "https://external.example/10001-notice.html"),
        valid.replace("/10002-notice.html", "/10001-notice.html"),
        valid.removesuffix("</table></form>"),
    ):
        with pytest.raises(ValueError):
            parse_listing(html, QUICK_PAGES[0])


def test_listing_persistence_does_not_turn_cancellation_into_a_tender(test_schema):
    migrate()
    page = QUICK_PAGES[0]
    notices = parse_listing(listing(CANCELLATION, CANDIDATE), page)
    fetched = FetchedPage(notices, 100, "fixture", page)
    with database_engine().begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO sources(key,name,url) VALUES ('skims','SKIMS Soura',%s)", (ORIGIN,),
        )
        first = ADAPTER.persist(connection.connection.driver_connection, fetched)
        repeated = ADAPTER.persist(connection.connection.driver_connection, fetched)
        assert first == repeated
        assert first.candidates == 1 and first.observation_count == 20
        assert connection.exec_driver_sql("SELECT count(*) FROM source_observations").scalar_one() == 20
        assert connection.exec_driver_sql("""
            SELECT payload->>'reference', tender_id FROM source_observations
            WHERE payload->>'kind'='supplemental'
        """).one() == ("GEM/2026/B/7610104", None)
        assert connection.exec_driver_sql("SELECT count(*) FROM active_tenders").scalar_one() == 0
