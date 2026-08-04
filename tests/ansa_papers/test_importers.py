"""Tests for DOI/arXiv/PDF importers.

Live HTTP is mocked via `httpx.MockTransport` so the tests are offline.
"""

from __future__ import annotations

import json

import httpx
import pytest

from ansa_papers.importers import (
    import_arxiv,
    import_doi,
    import_pdf,
    make_citekey,
    normalize_arxiv_id,
)
from ansa_plugin_sdk.testing import make_client


# ---------- citekey generation -----------------------------------------


def test_make_citekey_family_first():
    # Leading preposition "On" is skipped in favor of the first content word.
    assert make_citekey(first_author="Smith, Jane", year=2020, title="On Vision Models") == "smith2020vision"


def test_make_citekey_given_first():
    assert make_citekey(first_author="Jane Smith", year=2021, title="LGN Models") == "smith2021lgn"


def test_make_citekey_skips_leading_article():
    assert make_citekey(first_author="Doe", year=2020, title="The Visual Cortex") == "doe2020visual"
    assert make_citekey(first_author="Doe", year=2020, title="A Survey of Models") == "doe2020survey"
    assert make_citekey(first_author="Doe", year=2020, title="An Atlas") == "doe2020atlas"


def test_make_citekey_skips_multiple_stopwords():
    # Both "On" and "the" are stopwords; first content word is "Origin".
    assert make_citekey(first_author="Darwin", year=1859, title="On the Origin of Species") == "darwin1859origin"


def test_make_citekey_all_stopwords_falls_back():
    # Degenerate title made entirely of stopwords: keep the first word rather
    # than emitting the generic "paper" placeholder.
    assert make_citekey(first_author="Doe", year=2020, title="Of The") == "doe2020of"


def test_make_citekey_strips_unicode():
    assert make_citekey(first_author="Müller, Hans", year=2019, title="Über Sehen") == "muller2019uber"


def test_make_citekey_no_year():
    assert make_citekey(first_author="Doe", year=None, title="Foo") == "doenodatefoo"


def test_normalize_arxiv_id():
    assert normalize_arxiv_id("2106.12345v2") == "2106.12345"
    assert normalize_arxiv_id("arXiv:2106.12345") == "2106.12345"
    assert normalize_arxiv_id("arXiv:cs.LG/0102001") == "cs.LG/0102001"
    assert normalize_arxiv_id("  2106.12345  ") == "2106.12345"


# ---------- DOI / Crossref ---------------------------------------------


def _crossref_handler(payload: dict):
    def _h(req: httpx.Request) -> httpx.Response:
        assert "crossref" in str(req.url)
        return httpx.Response(200, json=payload)
    return _h


def test_import_doi_creates_paper_and_authors(graph_with_papers):
    g = graph_with_papers
    c = make_client(g)
    payload = {
        "status": "ok",
        "message": {
            "DOI": "10.1234/test",
            "title": ["Vision and Computation"],
            "author": [
                {"family": "Smith", "given": "Jane"},
                {"family": "Doe", "given": "John"},
            ],
            "issued": {"date-parts": [[2022, 4, 1]]},
            "container-title": ["Journal of Vision"],
            "abstract": "<jats:p>We study LGN.</jats:p>",
            "type": "journal-article",
        },
    }
    http = httpx.Client(transport=httpx.MockTransport(_crossref_handler(payload)))
    try:
        summary = import_doi(c, "10.1234/test", http=http)
    finally:
        http.close()

    assert summary.papers_added == 1
    assert summary.authors_added == 2
    assert summary.edges_added == 2

    papers = g.list_nodes(type="paper")
    assert len(papers) == 1
    p = papers[0]
    assert p.properties["title"] == "Vision and Computation"
    assert p.properties["doi"] == "10.1234/test"
    assert p.properties["year"] == 2022
    assert p.properties["journal"] == "Journal of Vision"
    assert p.properties["abstract"] == "We study LGN."
    assert p.properties["citekey"] == "smith2022vision"
    # raw response quarantined
    assert "_raw" in p.properties and "crossref" in p.properties["_raw"]
    c.close()


def test_import_doi_dedupe(graph_with_papers):
    c = make_client(graph_with_papers)
    payload = {"status": "ok", "message": {
        "DOI": "10.1/abc", "title": ["X"],
        "author": [{"family": "A", "given": "B"}],
        "issued": {"date-parts": [[2020]]},
    }}
    http = httpx.Client(transport=httpx.MockTransport(_crossref_handler(payload)))
    s1 = import_doi(c, "10.1/abc", http=http)
    s2 = import_doi(c, "10.1/abc", http=http)
    http.close()
    assert s1.papers_added == 1
    assert s2.papers_added == 0
    assert s2.skipped
    c.close()


# ---------- arXiv -------------------------------------------------------


_ARXIV_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2106.12345v2</id>
    <title>Cortical Vision Models</title>
    <summary>An abstract about V1.</summary>
    <published>2021-06-22T00:00:00Z</published>
    <author><name>Jane Smith</name></author>
    <author><name>John Doe</name></author>
    <arxiv:doi xmlns:arxiv="http://arxiv.org/schemas/atom">10.9999/arx</arxiv:doi>
    <arxiv:journal_ref xmlns:arxiv="http://arxiv.org/schemas/atom">Neural Comput.</arxiv:journal_ref>
  </entry>
</feed>
"""


def _arxiv_handler(req: httpx.Request) -> httpx.Response:
    assert "arxiv" in str(req.url)
    return httpx.Response(200, text=_ARXIV_FEED)


def test_import_arxiv(graph_with_papers):
    g = graph_with_papers
    c = make_client(g)
    http = httpx.Client(transport=httpx.MockTransport(_arxiv_handler))
    try:
        summary = import_arxiv(c, "2106.12345v2", http=http)
    finally:
        http.close()

    assert summary.papers_added == 1
    assert summary.authors_added == 2
    p = g.list_nodes(type="paper")[0]
    assert p.properties["title"] == "Cortical Vision Models"
    assert p.properties["arxiv_id"] == "2106.12345"
    assert p.properties["year"] == 2021
    assert p.properties["doi"] == "10.9999/arx"
    assert p.properties["journal"] == "Neural Comput."
    assert p.properties["citekey"] == "smith2021cortical"
    assert "_raw" in p.properties and "arxiv" in p.properties["_raw"]
    c.close()


def test_import_arxiv_dedupe(graph_with_papers):
    c = make_client(graph_with_papers)
    http = httpx.Client(transport=httpx.MockTransport(_arxiv_handler))
    s1 = import_arxiv(c, "2106.12345", http=http)
    s2 = import_arxiv(c, "arXiv:2106.12345v3", http=http)
    http.close()
    assert s1.papers_added == 1
    assert s2.papers_added == 0
    assert s2.skipped
    c.close()


# ---------- PDF drop ----------------------------------------------------


def test_import_pdf_writes_file_and_creates_paper(graph_with_papers, tmp_path):
    g = graph_with_papers
    c = make_client(g)
    pdf = tmp_path / "in.pdf"
    pdf.write_bytes(b"%PDF-1.4\nfake")
    summary = import_pdf(
        c, pdf,
        title="A Local Paper",
        authors=["Smith, Jane", "Doe, John"],
        year=2024,
    )
    assert summary.papers_added == 1
    assert summary.authors_added == 2

    p = g.list_nodes(type="paper")[0]
    assert p.properties["citekey"] == "smith2024local"
    pdf_ref = p.properties["pdf"]
    assert pdf_ref["kind"] == "file_ref"
    assert pdf_ref["managed_by_plugin"] == "papers"
    assert pdf_ref["path"].endswith("smith2024local.pdf")
    assert len(pdf_ref["content_hash"]) == 64

    # File actually landed in storage
    stored = g.storage.get("papers", "pdfs", "smith2024local.pdf")
    assert stored.read_bytes() == b"%PDF-1.4\nfake"
    c.close()


def test_import_pdf_citekey_collision(graph_with_papers, tmp_path):
    """Second PDF with same author/year/title gets a hash suffix."""
    c = make_client(graph_with_papers)
    pdf1 = tmp_path / "a.pdf"; pdf1.write_bytes(b"contents-A")
    pdf2 = tmp_path / "b.pdf"; pdf2.write_bytes(b"contents-B")

    s1 = import_pdf(c, pdf1, title="Same Title", authors=["Smith, J"], year=2024)
    s2 = import_pdf(c, pdf2, title="Same Title", authors=["Smith, J"], year=2024)

    assert s1.papers_added == 1
    assert s2.papers_added == 1

    keys = sorted(p.properties["citekey"] for p in graph_with_papers.list_nodes(type="paper"))
    assert keys[0] == "smith2024same"
    assert keys[1].startswith("smith2024same") and len(keys[1]) > len("smith2024same")
    c.close()


def test_import_pdf_explicit_citekey(graph_with_papers, tmp_path):
    c = make_client(graph_with_papers)
    pdf = tmp_path / "x.pdf"; pdf.write_bytes(b"%PDF")
    summary = import_pdf(
        c, pdf, title="T", authors=["Doe"], year=2023, citekey="custom-key",
    )
    assert summary.papers_added == 1
    p = graph_with_papers.list_nodes(type="paper")[0]
    assert p.properties["citekey"] == "custom-key"
    c.close()


# ---- auto-extraction (no overrides) ------------------------------------


def _born_digital_pdf(title: str, authors_line: str, body: str = "") -> bytes:
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((72, 100), title, fontsize=20)
    page.insert_text((72, 140), authors_line, fontsize=11)
    if body:
        page.insert_text((72, 200), body, fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


def test_import_pdf_auto_extracts_metadata(graph_with_papers, tmp_path):
    c = make_client(graph_with_papers)
    pdf = tmp_path / "auto.pdf"
    pdf.write_bytes(_born_digital_pdf(
        "Receptive Fields in V1",
        "Hubel, David and Wiesel, Torsten",
        body="© 1962 Journal of Physiology. doi: 10.1113/jphysiol.1962.sp006837",
    ))
    summary = import_pdf(c, pdf, enrich_crossref=False)
    assert summary.papers_added == 1, summary.skipped
    p = graph_with_papers.list_nodes(type="paper")[0]
    assert "Receptive Fields" in p.properties["title"]
    assert p.properties["year"] == 1962
    assert p.properties["doi"].startswith("10.1113/")
    c.close()


def test_import_pdf_explicit_flags_override_extraction(graph_with_papers, tmp_path):
    c = make_client(graph_with_papers)
    pdf = tmp_path / "flag-override.pdf"
    pdf.write_bytes(_born_digital_pdf("Wrong Title From PDF", "Some Author"))
    summary = import_pdf(
        c, pdf,
        title="Override Title", authors=["Smith, Jane"], year=2099,
        enrich_crossref=False,
    )
    assert summary.papers_added == 1
    p = graph_with_papers.list_nodes(type="paper")[0]
    assert p.properties["title"] == "Override Title"
    assert p.properties["year"] == 2099
    c.close()


def test_import_pdf_skipped_when_title_unextractable(graph_with_papers, tmp_path):
    """No flags + extractor returns nothing -> skipped, no crash, no paper added."""
    c = make_client(graph_with_papers)
    pdf = tmp_path / "junk.pdf"
    pdf.write_bytes(b"not a real pdf at all")
    summary = import_pdf(c, pdf, enrich_crossref=False)
    assert summary.papers_added == 0
    assert summary.skipped and "could not extract title" in summary.skipped[0]
    c.close()


def _junk_xmp_only_pdf() -> bytes:
    """A PDF whose only title-ish metadata is garbage and has no on-page title."""
    import pymupdf
    doc = pymupdf.open()
    doc.new_page(width=612, height=792)  # blank page, no text
    doc.set_metadata({"title": "Untitled-3"})
    data = doc.tobytes()
    doc.close()
    return data


def test_import_pdf_skips_junk_metadata_title(graph_with_papers, tmp_path):
    """Garbage XMP title + no real title -> skipped, no junk citekey minted (#5)."""
    c = make_client(graph_with_papers)
    pdf = tmp_path / "junk-meta.pdf"
    pdf.write_bytes(_junk_xmp_only_pdf())
    summary = import_pdf(c, pdf, enrich_crossref=False)
    assert summary.papers_added == 0
    assert summary.skipped and "could not extract title" in summary.skipped[0]
    assert graph_with_papers.list_nodes(type="paper") == []
    c.close()


def test_import_pdf_flags_low_confidence_when_extracted(graph_with_papers, tmp_path):
    """A title pulled from the PDF (no resolver) is flagged low-confidence (#5)."""
    c = make_client(graph_with_papers)
    pdf = tmp_path / "extracted.pdf"
    pdf.write_bytes(_born_digital_pdf("Receptive Fields in V1", "Hubel, David"))
    summary = import_pdf(c, pdf, enrich_crossref=False)
    assert summary.papers_added == 1
    assert summary.warnings and "low-confidence" in summary.warnings[0]
    assert "set-doi" in summary.warnings[0]
    p = graph_with_papers.list_nodes(type="paper")[0]
    assert p.properties.get("metadata_score") == 0.0
    c.close()


def _pdf_with_foreign_doi(tmp_path):
    """A paper whose front matter carries a DOI belonging to a different work.

    Models the OmniMouse failure: a conference paper with no DOI of its own,
    where a scraped DOI resolves to an unrelated article.
    """
    pdf = tmp_path / "foreign-doi.pdf"
    pdf.write_bytes(_born_digital_pdf(
        "OmniMouse: A Foundation Model of Mouse Visual Cortex",
        "Willeke, Konstantin",
        body="Comment on doi:10.1371/journal.pcbi.1006897 — see prior work.",
    ))
    return pdf


def _crossref_transport(*, doi_title: str):
    """Crossref mock: the DOI resolves, but to `doi_title`; no title match."""
    def handler(request: httpx.Request) -> httpx.Response:
        if "/works/" in request.url.path:
            return httpx.Response(200, json={"message": {
                "title": [doi_title],
                "type": "journal-article",
                "DOI": "10.1371/journal.pcbi.1006897",
                "author": [{"family": "Otherperson", "given": "Alice"}],
            }})
        # Title search / bibliographic fallback find nothing.
        return httpx.Response(200, json={"message": {"items": []}})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_import_pdf_drops_scraped_doi_the_resolver_rejected(
    graph_with_papers, tmp_path, monkeypatch,
):
    """A DOI Crossref says belongs to another paper must not be adopted.

    The resolver already checks each scraped DOI's Crossref title against the
    extracted title; adopting it anyway in the fallback branch contradicts the
    check that just ran.
    """
    monkeypatch.setenv("ANSA_AUTO_CITES", "0")
    c = make_client(graph_with_papers)
    pdf = _pdf_with_foreign_doi(tmp_path)
    with _crossref_transport(
        doi_title="A Completely Unrelated Study Of Something Else",
    ) as http:
        summary = import_pdf(c, pdf, enrich_crossref=True, http=http)
    assert summary.papers_added == 1, summary.skipped
    p = graph_with_papers.list_nodes(type="paper")[0]
    assert "doi" not in p.properties
    assert any("10.1371/journal.pcbi.1006897" in w for w in summary.warnings)
    c.close()


def test_import_pdf_records_doi_source_for_unvalidated_scrape(
    graph_with_papers, tmp_path, monkeypatch,
):
    """Without Crossref validation a scraped DOI is adopted but marked as such."""
    monkeypatch.setenv("ANSA_AUTO_CITES", "0")
    c = make_client(graph_with_papers)
    pdf = tmp_path / "scraped.pdf"
    pdf.write_bytes(_born_digital_pdf(
        "Receptive Fields in V1", "Hubel, David",
        body="doi: 10.1113/jphysiol.1962.sp006837",
    ))
    summary = import_pdf(c, pdf, enrich_crossref=False)
    assert summary.papers_added == 1
    p = graph_with_papers.list_nodes(type="paper")[0]
    assert p.properties["doi"].startswith("10.1113/")
    assert p.properties["doi_source"] == "pdf-front-matter"
    c.close()


def test_import_pdf_records_doi_source_when_resolved(
    graph_with_papers, tmp_path, monkeypatch,
):
    monkeypatch.setenv("ANSA_AUTO_CITES", "0")
    c = make_client(graph_with_papers)
    pdf = tmp_path / "resolved.pdf"
    pdf.write_bytes(_born_digital_pdf(
        "Receptive Fields in V1", "Hubel, David",
        body="doi: 10.1113/jphysiol.1962.sp006837",
    ))
    with _crossref_transport(doi_title="Receptive Fields in V1") as http:
        summary = import_pdf(c, pdf, enrich_crossref=True, http=http)
    assert summary.papers_added == 1, summary.skipped
    p = graph_with_papers.list_nodes(type="paper")[0]
    assert p.properties["doi_source"] == "crossref-doi"
    c.close()


def test_import_pdf_doi_dedupe(graph_with_papers, tmp_path):
    """Second import with same DOI in PDF text is skipped."""
    c = make_client(graph_with_papers)
    pdf1 = tmp_path / "a.pdf"
    pdf1.write_bytes(_born_digital_pdf(
        "Some Paper", "Smith, J", body="doi: 10.5555/dupe.x",
    ))
    pdf2 = tmp_path / "b.pdf"
    pdf2.write_bytes(_born_digital_pdf(
        "Some Paper Reformatted", "Smith, J", body="doi: 10.5555/dupe.x",
    ))
    s1 = import_pdf(c, pdf1, enrich_crossref=False)
    s2 = import_pdf(c, pdf2, enrich_crossref=False)
    assert s1.papers_added == 1
    assert s2.papers_added == 0
    assert any("already present by DOI" in x for x in s2.skipped)
    c.close()
