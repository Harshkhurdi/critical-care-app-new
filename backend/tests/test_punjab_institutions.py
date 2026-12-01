import pytest

from critical_app.adapters.punjab_institutions import (
    ICMR_ADAPTER,
    NHM_ADAPTER,
    PATIALA_ADAPTER,
    document_route,
    parse_icmr,
    parse_nhm,
    parse_patiala,
)


ICMR_HEAD = """
<table class="table table-bordered">
<tr><th>Serial Number</th><th>Title</th><th>Link</th><th>Last Date</th></tr>
"""
PATIALA_HEAD = """
<table id="example"><tr><th>Date of Submission</th><th>Tender</th>
<th>Last Date of Submission</th><th>File</th><th>Status</th></tr>
"""


def test_icmr_preserves_document_labels_and_does_not_classify_compatibility():
    html = ICMR_HEAD + """
    <tr><td>1</td><td>Purchase of Digital Fluoroscopy with C-Arm compatibility</td><td>
    <a href="/icmrobject/uploads/Tender/1791199709_notice.pdf">Bid Document (1.02 MB) View</a>
    <a href="/icmrobject/uploads/Tender/1791199709_notice.pdf">Download</a>
    </td><td>Nov. 19, 2026</td></tr>
    <tr><td>2</td><td>Purchase of ventilators GEM/2026/B/8100000</td><td>
    <a href="/icmrobject/uploads/Tender/1791199710_revised.pdf">Date Extended (57 KB) View</a>
    <a href="/icmrobject/uploads/Tender/1791199710_original.pdf">Bid Document (50 KB) View</a>
    <a href="/icmrobject/uploads/Tender/1791199710_original.pdf">Download</a>
    </td><td>Dec. 11, 2026</td></tr></table>
    """
    notice, ventilators = parse_icmr(html, ICMR_ADAPTER.plan()[0])
    assert notice["categories"] == []
    assert notice["listed_end_date"] == "2026-11-19"
    assert ventilators["categories"] == ["VENTILATORS"]
    assert ventilators["reference"] == "GEM/2026/B/8100000"
    assert ventilators["url"].endswith("_original.pdf")
    assert [link["label"] for link in ventilators["linked_notices"]] == ["Date Extended"]
    assert "status" not in ventilators
    pages = ICMR_ADAPTER.plan_deep()
    assert [page.key for page in pages] == [f"tenders-{ordinal}" for ordinal in range(1, 7)]
    assert ICMR_ADAPTER.plan() == pages[:1]
    for ordinal, first_row in ((5, 201), (6, 251)):
        page = pages[ordinal - 1]
        assert page.number == ordinal and page.url.endswith(f"?page={ordinal}")
        archive_html = html.replace("<td>1</td>", f"<td>{first_row}</td>").replace(
            "<td>2</td>", f"<td>{first_row + 1}</td>"
        )
        assert parse_icmr(archive_html, page) == [notice, ventilators]
    with pytest.raises(ValueError, match="row or page"):
        parse_icmr(html, pages[1])


def test_patiala_reused_links_do_not_create_candidates_or_assert_legal_status():
    html = PATIALA_HEAD + """
    <tr><td>2026-08-01</td><td>Procurement of infusion pumps</td><td>2026-09-09</td>
    <td><a href="/uploads/quotation.pdf">Click</a></td><td>Active</td></tr>
    <tr><td>2026-11-01</td><td>Laboratory bench quotation</td><td>2026-11-30</td>
    <td><a href="/uploads/quotation.pdf">Click</a></td><td>Active</td></tr>
    <tr><td>2026-11-02</td><td>Purchase of medical equipment</td><td>2026-12-07</td>
    <td><a href="/uploads/equipment tender.pdf">Click</a></td><td>Active</td></tr>
    </table>"""
    reused, bench, package = parse_patiala(html, PATIALA_ADAPTER.plan()[0])
    assert reused["key"] != bench["key"]
    assert reused["ambiguous_document_match"]
    assert reused["categories"] == []
    assert reused["listed_status_text"] == "Active"
    assert reused["listed_end_date"] == "2026-09-09"
    assert "listed_status" not in reused
    assert package["potential_medical"]
    assert package["url"].endswith("/equipment%20tender.pdf")


def test_nhm_extracts_only_rendered_articles_and_retains_their_sections():
    html = """
    <div id="active" class="tab-pane active">
      <!-- <article><h4>Purchase of defibrillators</h4></article> -->
      <article><h4>Acquisition of defibrillators</h4><div>
      <a href="../advertisements/tenders/revised.pdf">Corrigendum</a>
      <a href="../advertisements/tenders/original.pdf">Bid document</a>
      <a href="../advertisements/tenders/equipment + counts.xlsx">BOQ</a></div></article>
    </div>
    <div id="inactive" class="tab-pane">
      <article><h4>AMC of syringe pumps</h4><a href="/advertisements/tenders/amc.pdf">Bid document</a></article>
    </div>
    """
    purchase, maintenance = parse_nhm(html, NHM_ADAPTER.plan()[0])
    assert purchase["categories"] == ["DEFIBRILLATORS"]
    assert purchase["listed_section"] == "active"
    assert purchase["url"].endswith("/original.pdf")
    assert purchase["linked_notices"][1]["url"].endswith("/equipment%20%2B%20counts.xlsx")
    assert maintenance["categories"] == []
    assert maintenance["listed_section"] == "closed"
    with pytest.raises(ValueError, match="both complete tender sections"):
        parse_nhm(html.removesuffix("</div>\n    "), NHM_ADAPTER.plan()[0])


@pytest.mark.parametrize("url", (
    "https://lookalike.icmr.gov.in/icmrobject/uploads/Tender/1791199709_notice.pdf",
    "https://www.icmr.gov.in/icmrobject/uploads/Tender/1791199709_%2fuploads.pdf",
    "http://tenders.gmcpatiala.edu.in/uploads/notice.pdf",
    "https://tenders.gmcpatiala.edu.in/uploads/notice.pdf?download=true",
    "https://nhm.punjab.gov.in/advertisements/tenders/notice.xlsm",
    "https://nhm.punjab.gov.in/advertisements/tenders/notice%0a.pdf",
))
def test_document_routes_reject_unreviewed_hosts_paths_and_formats(url):
    assert document_route(url) is None
