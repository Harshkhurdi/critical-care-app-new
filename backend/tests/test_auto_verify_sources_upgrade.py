"""Deterministic unit tests for SKIMS/KCGMC auto-document routing and dynamic adapter hooks."""

import pytest

from critical_app import auto_verify_sources as avs
from critical_app.adapters import ADAPTERS
from critical_app.adapters.types import FetchError


def test_skims_and_kcgmc_in_automatic_sources():
    assert "skims" in avs.AUTOMATIC_SOURCES
    assert "kcgmc-karnal" in avs.AUTOMATIC_SOURCES
    assert "skims" in avs.automatic_sources()
    assert "kcgmc-karnal" in avs.automatic_sources()
    assert avs.AUTOMATIC_SOURCES.count("skims") == 1
    assert avs.AUTOMATIC_SOURCES.count("kcgmc-karnal") == 1


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://skims.ac.in/images/Tenders_Purchase/2025/Notice.pdf",
            ("https://skims.ac.in/images/Tenders_Purchase/2025/Notice.pdf", "pdf"),
        ),
        (
            "https://skims.ac.in/images/Tenders_Purchase/Ventilator%20NIT.pdf",
            ("https://skims.ac.in/images/Tenders_Purchase/Ventilator%20NIT.pdf", "pdf"),
        ),
        (
            "https://kcgmc.edu.in/Tender/ShowPDF/101",
            ("https://kcgmc.edu.in/Tender/ShowPDF/101", "pdf"),
        ),
        (
            "https://kcgmc.edu.in/Tender/ShowPDF/9876543210",
            ("https://kcgmc.edu.in/Tender/ShowPDF/9876543210", "pdf"),
        ),
    ],
)
def test_skims_and_kcgmc_document_routes_accept_official_pdfs(url, expected):
    assert avs.document_route(url) == expected


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://skims.ac.in/index.php/tenders/51-materials-management-imports/10001-notice.html",
        "https://skims.ac.in/images/Tenders_Purchase/2025/notice.docx",
        "https://skims.ac.in/images/Tenders_Purchase/2025/notice.pdf?download=1",
        "https://skims.ac.in/images/Other/2025/notice.pdf",
        "http://skims.ac.in/images/Tenders_Purchase/2025/Notice.pdf",
        "https://kcgmc.edu.in/Tender/ShowPDF/abc",
        "https://kcgmc.edu.in/Tender/ShowPDF/101?next=1",
        "https://kcgmc.edu.in/Tender/ShowPDF/101#page=2",
        "https://kcgmc.edu.in/Tender/Tender",
        "http://kcgmc.edu.in/Tender/ShowPDF/101",
    ],
)
def test_skims_and_kcgmc_document_routes_reject_invalid_urls(bad_url):
    assert avs.document_route(bad_url) is None


def test_retrieve_document_downloads_skims_and_kcgmc_pdfs(monkeypatch):
    robots_calls = []
    get_calls = []
    pdf_bytes = b"%PDF-1.4\n%official tender document\n"

    monkeypatch.setattr(avs, "check_robots", lambda u, r: robots_calls.append((u, r)))

    def fake_get(u, *, content_type, limit):
        get_calls.append((u, content_type, limit))
        return pdf_bytes

    monkeypatch.setattr(avs, "public_get", fake_get)

    for url, expected_robots in (
        ("https://skims.ac.in/images/Tenders_Purchase/2025/Notice.pdf", "https://skims.ac.in/robots.txt"),
        ("https://kcgmc.edu.in/Tender/ShowPDF/101", "https://kcgmc.edu.in/robots.txt"),
    ):
        body, kind = avs.retrieve_document(url)
        assert (body, kind) == (pdf_bytes, "pdf")
        assert (url, expected_robots) in robots_calls

    assert len(get_calls) == 2


def test_dynamic_auto_documents_adapter_hook_registers_routes_and_redirect_hosts(monkeypatch):
    class DynamicInstitutionAdapter:
        source = "test-dynamic-gmc"
        auto_documents = True
        document_hosts = ("newgmc.gov.in", "www.newgmc.gov.in")
        document_extensions = ("pdf", "docx")
        allowed_redirect_hosts = ("www.newgmc.gov.in",)

    class ManualOnlyAdapter:
        source = "test-manual-only"
        auto_documents = False
        document_hosts = ("manualonly.gov.in",)

    monkeypatch.setitem(ADAPTERS, "test-dynamic-gmc", DynamicInstitutionAdapter())
    monkeypatch.setitem(ADAPTERS, "test-manual-only", ManualOnlyAdapter())

    assert "test-dynamic-gmc" in avs.AUTOMATIC_SOURCES
    assert "test-dynamic-gmc" in list(avs.AUTOMATIC_SOURCES)
    assert avs.AUTOMATIC_SOURCES.count("test-dynamic-gmc") == 1
    assert "test-manual-only" not in avs.AUTOMATIC_SOURCES

    # Accepts declared extensions on declared hosts.
    pdf_url = "https://newgmc.gov.in/uploads/2026/ventilator-nit.pdf"
    docx_url = "https://www.newgmc.gov.in/uploads/2026/boq.docx"
    assert avs.document_route(pdf_url) == (pdf_url, "pdf")
    assert avs.document_route(docx_url) == (docx_url, "docx")

    # Rejects undeclared extensions, traversal, query strings, http, and non-auto adapters.
    assert avs.document_route("https://newgmc.gov.in/uploads/2026/sheet.xlsx") is None
    assert avs.document_route("https://newgmc.gov.in/uploads/../secret.pdf") is None
    assert avs.document_route("https://newgmc.gov.in/uploads/file.pdf?v=1") is None
    assert avs.document_route("http://newgmc.gov.in/uploads/file.pdf") is None
    assert avs.document_route("https://manualonly.gov.in/uploads/file.pdf") is None

    # retrieve_document forwards adapter.allowed_redirect_hosts to check_robots and public_get.
    seen_robots = []
    seen_get = []
    monkeypatch.setattr(avs, "check_robots", lambda u, r, **kw: seen_robots.append((u, r, kw)))
    monkeypatch.setattr(avs, "public_get", lambda u, **kw: (seen_get.append((u, kw)), b"%PDF-1.4\n")[1])

    body, kind = avs.retrieve_document(pdf_url)
    assert (body, kind) == (b"%PDF-1.4\n", "pdf")
    assert seen_robots == [
        (pdf_url, "https://newgmc.gov.in/robots.txt", {"allowed_redirect_hosts": frozenset({"www.newgmc.gov.in"})}),
    ]
    assert seen_get[0][1]["allowed_redirect_hosts"] == frozenset({"www.newgmc.gov.in"})


def test_dynamic_auto_documents_adapter_supports_custom_document_route(monkeypatch):
    class CustomRouteAdapter:
        source = "test-custom-route-gmc"
        auto_documents = True
        document_hosts = ("customgmc.gov.in",)

        def document_route(self, value: str):
            if value == "https://customgmc.gov.in/download?id=42":
                return value, "pdf"
            return None

    monkeypatch.setitem(ADAPTERS, "test-custom-route-gmc", CustomRouteAdapter())
    assert "test-custom-route-gmc" in avs.AUTOMATIC_SOURCES
    assert avs.document_route("https://customgmc.gov.in/download?id=42") == (
        "https://customgmc.gov.in/download?id=42",
        "pdf",
    )
    assert avs.document_route("https://customgmc.gov.in/download?id=99") is None
    with pytest.raises(FetchError) as err:
        avs.retrieve_document("https://customgmc.gov.in/download?id=99")
    assert err.value.error_code == "UNSUPPORTED_ROUTE"


def test_browser_documents_adapter_routes_through_fetch_binary_via_browser(monkeypatch):
    class BrowserDocAdapter:
        source = "test-browser-docs"
        auto_documents = True
        browser_documents = True
        document_hosts = ("browsergmc.gov.in",)
        allowed_redirect_hosts = ("www.browsergmc.gov.in",)
        document_referer = "https://browsergmc.gov.in/tenders"

    monkeypatch.setitem(ADAPTERS, "test-browser-docs", BrowserDocAdapter())
    assert "test-browser-docs" in avs.AUTOMATIC_SOURCES

    pdf_url = "https://browsergmc.gov.in/uploads/2026/icu-ventilator.pdf"
    assert avs.document_route(pdf_url) == (pdf_url, "pdf")

    browser_calls = []
    pdf_bytes = b"%PDF-1.4\n%browser verified document\n"

    def fake_browser_binary(url, **kwargs):
        browser_calls.append((url, kwargs))
        return pdf_bytes, "application/pdf", url

    monkeypatch.setattr(avs, "fetch_binary_via_browser", fake_browser_binary)
    monkeypatch.setattr(
        avs,
        "public_get",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("browser_documents adapter must not use public_get")),
    )
    monkeypatch.setattr(
        avs,
        "check_robots",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("browser_documents adapter delegates robots to browser_fetch")),
    )

    body, kind = avs.retrieve_document(pdf_url)
    assert (body, kind) == (pdf_bytes, "pdf")
    assert len(browser_calls) == 1
    call_url, call_kw = browser_calls[0]
    assert call_url == pdf_url
    assert call_kw["robots_url"] == "https://browsergmc.gov.in/robots.txt"
    assert call_kw["referer"] == "https://browsergmc.gov.in/tenders"
    assert call_kw["allowed_hosts"] == frozenset({"browsergmc.gov.in", "www.browsergmc.gov.in"})
    assert call_kw["use_chromium_default_ua"] is True
    assert call_kw["check_robots_in_browser"] is True
    assert "application/pdf" in call_kw["allowed_content_types"]

    # Still validates magic bytes / HTML rejection through the same verified pipeline.
    monkeypatch.setattr(
        avs,
        "fetch_binary_via_browser",
        lambda u, **kw: (b"<html><body>Not a PDF</body></html>", "application/octet-stream", u),
    )
    with pytest.raises(FetchError) as bad_err:
        avs.retrieve_document(pdf_url)
    assert bad_err.value.error_code == "UNEXPECTED_RESPONSE"
