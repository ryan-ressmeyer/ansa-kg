"""Unit tests for ansa_papers.pdf_meta.extract().

PDFs are built in-memory with PyMuPDF so the tests are hermetic.
"""

from __future__ import annotations

import pymupdf
import pytest

from ansa_papers import pdf_meta


def _build_pdf(
    *,
    title: str | None = None,
    authors: list[str] | None = None,
    body: str = "",
    info_title: str | None = None,
    info_author: str | None = None,
) -> bytes:
    """One-page PDF. Title is rendered with a large font, authors smaller, then body."""
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    y = 100
    if title:
        page.insert_text((72, y), title, fontsize=20)
        y += 40
    if authors:
        page.insert_text((72, y), ", ".join(authors), fontsize=11)
        y += 30
    if body:
        for line in body.split("\n"):
            page.insert_text((72, y), line, fontsize=10)
            y += 14
    meta = {}
    if info_title is not None:
        meta["title"] = info_title
    if info_author is not None:
        meta["author"] = info_author
    if meta:
        doc.set_metadata(meta)
    data = doc.tobytes()
    doc.close()
    return data


def test_extract_xmp_title_and_author():
    pdf = _build_pdf(
        title="Visible Title",
        info_title="Embedded XMP Title",
        info_author="Smith, Jane; Doe, John",
        body="Some body content here.",
    )
    meta = pdf_meta.extract(pdf)
    assert meta.title == "Embedded XMP Title"
    assert meta.authors == ["Smith, Jane", "Doe, John"]


@pytest.mark.parametrize("junk", [
    "Untitled-3",
    "Untitled",
    "untitled1",
    "/users/joe/src/tops/dvips",
    "C:\\Documents\\paper",
    "dvips",
    "ghostscript",
    "Microsoft Word - paper.doc",
    "paper.pdf",
])
def test_is_junk_title_flags_garbage(junk):
    assert pdf_meta.is_junk_title(junk) is True


@pytest.mark.parametrize("good", [
    "The site of saccadic suppression",
    "Receptive Fields in V1",
    "A Cortical Column Hypothesis",
])
def test_is_junk_title_accepts_real_titles(good):
    assert pdf_meta.is_junk_title(good) is False


def test_extract_rejects_untitled_xmp_title():
    # Junk XMP title + no extractable page title -> no title at all.
    pdf = _build_pdf(info_title="Untitled-3")
    meta = pdf_meta.extract(pdf)
    assert meta.title is None
    assert "Untitled-3" not in meta.title_candidates


def test_extract_prefers_real_title_over_junk_xmp():
    # Junk XMP title must never win over a real on-page title.
    pdf = _build_pdf(
        title="The Site of Saccadic Suppression",
        info_title="/users/joe/src/tops/dvips",
    )
    meta = pdf_meta.extract(pdf)
    assert meta.title and "Saccadic Suppression" in meta.title
    assert "/users/joe/src/tops/dvips" not in meta.title_candidates


def test_extract_first_page_heuristic_when_xmp_missing():
    pdf = _build_pdf(
        title="A Cortical Column Hypothesis",
        authors=["Vernon Mountcastle"],
        body="Abstract\nWe propose a unifying theory.\n1. Introduction",
    )
    meta = pdf_meta.extract(pdf)
    assert meta.title and "Cortical Column" in meta.title
    # Single comma-less name; heuristic will return it as-is.
    assert any("Mountcastle" in a for a in meta.authors)


def test_extract_reconstructs_old_apa_two_line_title_candidate():
    """Old APA PDFs use a large journal masthead above a smaller title.

    The resolver needs the article title candidate, not just font-size groups
    like "Bulletin" or the first title line "SACCADIC SUPPRESSION:".
    """
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((72, 52), "VOL. 81, No. 12", fontsize=9)
    page.insert_text((200, 75), "Psychological", fontsize=27)
    page.insert_text((345, 75), "Bulletin", fontsize=28)
    page.insert_text(
        (120, 116),
        "Copyright © 1974 by the American Psychological Association, Inc.",
        fontsize=7,
    )
    page.insert_text((160, 145), "SACCADIC SUPPRESSION:", fontsize=12)
    page.insert_text((158, 163), "A REVIEW AND AN ANALYSIS", fontsize=10.5)
    page.insert_text((230, 187), "ETHEL MATIN", fontsize=8.8)
    page.insert_text((220, 203), "Columbia University", fontsize=8.5)
    page.insert_text(
        (72, 230),
        "The history of saccadic suppression is reviewed and the suggested causes",
        fontsize=8.5,
    )
    data = doc.tobytes()
    doc.close()

    meta = pdf_meta.extract(data)

    assert "SACCADIC SUPPRESSION: A REVIEW AND AN ANALYSIS" in meta.title_candidates


def test_extract_doi_from_first_pages():
    pdf = _build_pdf(
        title="Some Paper",
        body="Cite as: 10.1038/nrn.2023.42 — Nature Reviews Neuroscience.",
    )
    meta = pdf_meta.extract(pdf)
    assert meta.doi == "10.1038/nrn.2023.42"


def _build_paper_with_references(
    *, front_doi: str | None, reference_doi: str, heading: str = "References",
) -> bytes:
    """Two-page PDF: front matter on page 1, a reference list on page 2.

    Models the OmniMouse case — a conference paper with no DOI of its own
    whose bibliography cites a DOI-bearing journal article.
    """
    doc = pymupdf.open()
    page1 = doc.new_page(width=612, height=792)
    page1.insert_text((72, 100), "OmniMouse: A Foundation Model", fontsize=20)
    page1.insert_text((72, 140), "Willeke, Konstantin, Smith, Jane", fontsize=11)
    y = 180
    if front_doi:
        page1.insert_text((72, y), f"https://doi.org/{front_doi}", fontsize=10)
        y += 20
    page1.insert_text(
        (72, y), "Abstract  We present a model of mouse visual cortex.", fontsize=10,
    )
    page2 = doc.new_page(width=612, height=792)
    page2.insert_text((72, 100), heading, fontsize=14)
    page2.insert_text(
        (72, 130),
        f"Smith et al. A prior study. PLoS Comput Biol. doi:{reference_doi}",
        fontsize=10,
    )
    data = doc.tobytes()
    doc.close()
    return data


def test_extract_ignores_doi_in_reference_list():
    """A DOI that appears only in the bibliography is not the paper's own."""
    pdf = _build_paper_with_references(
        front_doi=None, reference_doi="10.1371/journal.pcbi.1006897",
    )
    meta = pdf_meta.extract(pdf)
    assert meta.doi is None
    assert "10.1371/journal.pcbi.1006897" not in meta.doi_candidates


def test_extract_keeps_front_matter_doi_alongside_reference_list():
    pdf = _build_paper_with_references(
        front_doi="10.1234/real.paper.5678",
        reference_doi="10.1371/journal.pcbi.1006897",
    )
    meta = pdf_meta.extract(pdf)
    assert meta.doi == "10.1234/real.paper.5678"
    assert "10.1371/journal.pcbi.1006897" not in meta.doi_candidates


def test_extract_records_reference_dois_for_audit():
    """Discarded reference DOIs stay in `raw` so a bad import is auditable."""
    pdf = _build_paper_with_references(
        front_doi=None, reference_doi="10.1371/journal.pcbi.1006897",
    )
    meta = pdf_meta.extract(pdf)
    assert "10.1371/journal.pcbi.1006897" in meta.raw.get("reference_dois", [])


@pytest.mark.parametrize(
    "heading", ["References", "REFERENCES", "Bibliography", "Literature Cited"],
)
def test_extract_recognizes_reference_headings(heading):
    pdf = _build_paper_with_references(
        front_doi=None,
        reference_doi="10.1371/journal.pcbi.1006897",
        heading=heading,
    )
    meta = pdf_meta.extract(pdf)
    assert meta.doi is None


def test_extract_year_prefers_copyright():
    pdf = _build_pdf(
        title="Old paper from 2008 cited recently",
        body="© 2023 Nature Publishing Group. Some references from 2008 and 2015.",
    )
    meta = pdf_meta.extract(pdf)
    assert meta.year == 2023


def test_extract_returns_empty_meta_for_unreadable_bytes():
    meta = pdf_meta.extract(b"definitely not a pdf")
    assert meta.title is None
    assert meta.authors == []
    assert meta.year is None
    assert "open-failed" in meta.raw.get("error", "")


def test_extract_no_title_path():
    """A blank PDF with no XMP info — extractor returns title=None gracefully."""
    doc = pymupdf.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    meta = pdf_meta.extract(data)
    assert meta.title is None


def test_extract_rejects_pii_xmp_title_and_recovers_doi():
    """PSCRIPT-era Elsevier PDFs put a PII string in the XMP title slot.

    The PII (e.g. S0959-4388(99)80026-9) is not a real title — it's the
    publisher's tracking ID and also the DOI suffix under 10.1016/. The
    extractor should reject it as a title and reconstruct the DOI.
    """
    pdf = _build_pdf(
        title="Time as coding space?",
        info_title="PII: S0959-4388(99)80026-9",
        body="Some body text.",
    )
    meta = pdf_meta.extract(pdf)
    assert meta.title != "PII: S0959-4388(99)80026-9"
    assert "10.1016/s0959-4388(99)80026-9" in meta.doi_candidates


def test_extract_recovers_doi_from_pii_in_body_text():
    pdf = _build_pdf(
        title="Some Paper",
        body="PII S0896-6273(00)80060-6 published by Cell Press.",
    )
    meta = pdf_meta.extract(pdf)
    assert "10.1016/s0896-6273(00)80060-6" in meta.doi_candidates


def test_looks_like_name_filters_body_text_fragments():
    # Real names — accept.
    assert pdf_meta._looks_like_name("Wolf Singer")
    assert pdf_meta._looks_like_name("Jane M. Smith")
    assert pdf_meta._looks_like_name("J. Smith")
    # Body-text fragments — reject.
    assert not pdf_meta._looks_like_name(
        "electrophysiological analysis of synaptic integration in principle",
    )
    assert not pdf_meta._looks_like_name("this provides the option to encode information")
    assert not pdf_meta._looks_like_name("single-")  # no capitalization
    assert not pdf_meta._looks_like_name("psychophysical analysis")  # no capital


def test_split_author_string_handles_semicolons():
    assert pdf_meta._split_author_string("Smith, J.; Doe, J.; Brown, T.") == [
        "Smith, J.", "Doe, J.", "Brown, T.",
    ]


def test_split_author_string_handles_and():
    assert pdf_meta._split_author_string("Jane Smith and John Doe") == [
        "Jane Smith", "John Doe",
    ]


def test_split_author_string_pairs_family_given_commas():
    assert pdf_meta._split_author_string("Smith, Jane, Doe, John") == [
        "Smith, Jane", "Doe, John",
    ]
