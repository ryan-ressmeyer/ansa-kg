"""Tests for `ansa paper rekey` — citekey recomputation + storage rename."""

from __future__ import annotations

import pytest

from ansa_papers.rekey import compute_proposed_citekey, rekey_paper
from ansa_plugin_sdk.testing import make_client


# ---- helpers -----------------------------------------------------------


def _seed_paper(
    c,
    *,
    citekey: str,
    title: str,
    year: int | None,
    first_author: str,
    extra_authors: list[str] | None = None,
    pdf_bytes: bytes | None = b"%PDF-fake",
    sidecar: str | None = None,
    content_hash: str = "deadbeef" * 4,
) -> dict:
    """Create a paper with authored_by edges + optional pdf/sidecar in storage."""
    props: dict = {"title": title, "citekey": citekey}
    if year is not None:
        props["year"] = year
    if pdf_bytes is not None:
        props["pdf"] = {
            "kind": "file_ref",
            "path": f"papers/pdfs/{citekey}.pdf",
            "content_hash": content_hash,
            "managed_by_plugin": "papers",
        }
    paper = c.add_node(type="paper", properties=props, provenance="test")

    authors = [first_author] + (extra_authors or [])
    for pos, name in enumerate(authors):
        a = c.add_node(type="author", properties={"name": name}, provenance="test")
        c.add_edge(
            source=paper["id"], target=a["id"], type="authored_by",
            properties={"position": pos}, provenance="test",
        )

    if pdf_bytes is not None:
        c.put_file("papers", "pdfs", f"{citekey}.pdf", pdf_bytes,
                   content_type="application/pdf")
    if sidecar is not None:
        c.put_file("papers", "ocr", f"{citekey}.txt", sidecar.encode(),
                   content_type="text/plain")
    return paper


# ---- compute_proposed_citekey -----------------------------------------


def test_proposed_citekey_unchanged_when_correct(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(
        c, citekey="thilo2003site", title="The site of saccadic suppression",
        year=2003, first_author="Thilo, Karen V.",
    )
    assert compute_proposed_citekey(c, p) == "thilo2003site"


def test_proposed_citekey_recomputes_from_metadata(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(
        c, citekey="indeed2004brief", title="The site of saccadic suppression",
        year=2003, first_author="Thilo, Karen V.",
    )
    assert compute_proposed_citekey(c, p) == "thilo2003site"


# ---- rekey_paper -------------------------------------------------------


def test_rekey_unchanged_no_op(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(
        c, citekey="smith2020vision", title="On Vision Models", year=2020,
        first_author="Smith, Jane",
    )
    res = rekey_paper(c, p["id"])
    assert res.status == "unchanged"
    assert res.old_citekey == res.new_citekey == "smith2020vision"


def test_rekey_renames_pdf_and_sidecar(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(
        c, citekey="indeed2004brief", title="The site of saccadic suppression",
        year=2003, first_author="Thilo, Karen V.",
        pdf_bytes=b"%PDF-real-content", sidecar="extracted text",
    )
    res = rekey_paper(c, p["id"])
    assert res.status == "renamed"
    assert res.old_citekey == "indeed2004brief"
    assert res.new_citekey == "thilo2003site"

    # DB updated
    refreshed = c.get_node(p["id"])
    assert refreshed["properties"]["citekey"] == "thilo2003site"
    assert refreshed["properties"]["pdf"]["path"] == "papers/pdfs/thilo2003site.pdf"

    # Files moved
    assert c.get_file("papers", "pdfs", "thilo2003site.pdf") == b"%PDF-real-content"
    assert c.get_file("papers", "ocr", "thilo2003site.txt") == b"extracted text"
    assert c.head_file("papers", "pdfs", "indeed2004brief.pdf") is None
    assert c.head_file("papers", "ocr", "indeed2004brief.txt") is None


def test_rekey_collision_resolved_with_hash_suffix(graph_with_papers):
    c = make_client(graph_with_papers)
    # Existing paper already owns the natural citekey.
    _seed_paper(
        c, citekey="thilo2003site", title="Some other Thilo paper", year=2003,
        first_author="Thilo, Karen V.", pdf_bytes=None,
    )
    p = _seed_paper(
        c, citekey="indeed2004brief", title="The site of saccadic suppression",
        year=2003, first_author="Thilo, Karen V.", pdf_bytes=None,
    )
    res = rekey_paper(c, p["id"])
    assert res.status == "collision-resolved"
    assert res.new_citekey.startswith("thilo2003site")
    assert res.new_citekey != "thilo2003site"
    assert len(res.new_citekey) == len("thilo2003site") + 4


def test_rekey_dry_run_does_not_mutate(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(
        c, citekey="indeed2004brief", title="The site of saccadic suppression",
        year=2003, first_author="Thilo, Karen V.",
        pdf_bytes=b"%PDF-real", sidecar="text",
    )
    res = rekey_paper(c, p["id"], dry_run=True)
    assert res.status == "would-rename"
    assert res.new_citekey == "thilo2003site"

    # Nothing actually changed.
    refreshed = c.get_node(p["id"])
    assert refreshed["properties"]["citekey"] == "indeed2004brief"
    assert c.head_file("papers", "pdfs", "indeed2004brief.pdf") is not None
    assert c.head_file("papers", "ocr", "indeed2004brief.txt") is not None
    assert c.head_file("papers", "pdfs", "thilo2003site.pdf") is None


def test_rekey_paper_without_pdf(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(
        c, citekey="indeed2004brief", title="The site of saccadic suppression",
        year=2003, first_author="Thilo, Karen V.", pdf_bytes=None,
    )
    res = rekey_paper(c, p["id"])
    assert res.status == "renamed"
    refreshed = c.get_node(p["id"])
    assert refreshed["properties"]["citekey"] == "thilo2003site"
    assert "pdf" not in refreshed["properties"]


def test_rekey_moves_scratchpad_when_present(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(
        c, citekey="indeed2004brief", title="The site of saccadic suppression",
        year=2003, first_author="Thilo, Karen V.",
    )
    # Materialize scratchpad through the API (stamps scratchpad_path).
    c.get_scratchpad(p["id"])
    c.put_scratchpad(p["id"], "# my notes\n")

    res = rekey_paper(c, p["id"])
    assert res.status == "renamed"
    assert res.warnings == []

    refreshed = c.get_node(p["id"])
    assert refreshed["properties"]["scratchpad_path"] == "papers/scratchpads/thilo2003site.md"

    assert c.get_file("papers", "scratchpads", "thilo2003site.md") == b"# my notes\n"
    assert c.head_file("papers", "scratchpads", "indeed2004brief.md") is None


def test_rekey_noop_for_scratchpads_when_unset(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(
        c, citekey="indeed2004brief", title="The site of saccadic suppression",
        year=2003, first_author="Thilo, Karen V.",
    )
    # No scratchpad_path stamped, no file on disk.
    res = rekey_paper(c, p["id"])
    assert res.status == "renamed"
    assert res.warnings == []
    assert c.head_file("papers", "scratchpads", "indeed2004brief.md") is None
    assert c.head_file("papers", "scratchpads", "thilo2003site.md") is None


def test_rekey_warns_when_scratchpad_path_set_but_file_missing(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(
        c, citekey="indeed2004brief", title="The site of saccadic suppression",
        year=2003, first_author="Thilo, Karen V.",
        pdf_bytes=None,
    )
    # Stamp scratchpad_path but never write the file.
    props = c.get_node(p["id"])["properties"]
    props["scratchpad_path"] = "papers/scratchpads/indeed2004brief.md"
    c.update_node(p["id"], properties=props)

    res = rekey_paper(c, p["id"])
    assert res.status == "renamed-with-warning"
    assert "scratchpad-missing" in res.warnings

    refreshed = c.get_node(p["id"])
    # Citekey moved; scratchpad_path NOT rewritten since nothing moved.
    assert refreshed["properties"]["citekey"] == "thilo2003site"
    assert refreshed["properties"]["scratchpad_path"] == "papers/scratchpads/indeed2004brief.md"


def _seed_paper_with_text_ref(c, *, citekey: str) -> dict:
    """Paper carrying explicit pdf + text(OCR) file_refs, both on disk."""
    props = {
        "title": "The site of saccadic suppression",
        "citekey": citekey,
        "year": 2003,
        "pdf": {
            "kind": "file_ref", "path": f"papers/pdfs/{citekey}.pdf",
            "content_hash": "abc123" * 4, "managed_by_plugin": "papers",
        },
        "text": {
            "kind": "file_ref", "path": f"papers/ocr/{citekey}.txt",
            "managed_by_plugin": "papers",
        },
    }
    paper = c.add_node(type="paper", properties=props, provenance="test")
    a = c.add_node(type="author", properties={"name": "Thilo, Karen V."}, provenance="test")
    c.add_edge(source=paper["id"], target=a["id"], type="authored_by",
               properties={"position": 0}, provenance="test")
    c.put_file("papers", "pdfs", f"{citekey}.pdf", b"%PDF-real", content_type="application/pdf")
    c.put_file("papers", "ocr", f"{citekey}.txt", b"ocr text", content_type="text/plain")
    return paper


def test_rekey_updates_text_ref_and_all_refs_agree(graph_with_papers):
    """Every file_ref and on-disk name must agree after rekey (#4)."""
    c = make_client(graph_with_papers)
    p = _seed_paper_with_text_ref(c, citekey="indeed2004brief")

    res = rekey_paper(c, p["id"])
    assert res.status == "renamed"

    props = c.get_node(p["id"])["properties"]
    assert props["citekey"] == "thilo2003site"
    # Both refs repointed at the new key — the text ref is the bug fix.
    assert props["pdf"]["path"] == "papers/pdfs/thilo2003site.pdf"
    assert props["text"]["path"] == "papers/ocr/thilo2003site.txt"

    # On-disk names agree with the refs; old names gone; no duplicate left behind.
    assert c.get_file("papers", "pdfs", "thilo2003site.pdf") == b"%PDF-real"
    assert c.get_file("papers", "ocr", "thilo2003site.txt") == b"ocr text"
    assert c.head_file("papers", "pdfs", "indeed2004brief.pdf") is None
    assert c.head_file("papers", "ocr", "indeed2004brief.txt") is None


def test_rekey_overwrites_orphan_destination(graph_with_papers):
    """A leftover orphan at the destination key is overwritten, not a hard fail (#4)."""
    c = make_client(graph_with_papers)
    p = _seed_paper_with_text_ref(c, citekey="indeed2004brief")
    # A stale orphan already sits at the destination filename.
    c.put_file("papers", "pdfs", "thilo2003site.pdf", b"%PDF-orphan-stale",
               content_type="application/pdf")

    res = rekey_paper(c, p["id"])
    assert res.status == "renamed"
    # The real content wins; the orphan is gone.
    assert c.get_file("papers", "pdfs", "thilo2003site.pdf") == b"%PDF-real"
    assert c.head_file("papers", "pdfs", "indeed2004brief.pdf") is None


def test_rekey_rolls_back_on_move_failure(graph_with_papers, monkeypatch):
    """If a later move fails, earlier moves roll back and the DB is untouched (#4)."""
    from ansa_cli.client import ClientError

    c = make_client(graph_with_papers)
    p = _seed_paper_with_text_ref(c, citekey="indeed2004brief")

    real_move = c.move_file

    def flaky_move(plugin, root, src, dst, *, overwrite=False):
        # Let the pdf move through, then blow up on the ocr sidecar move.
        if root == "ocr" and src.startswith("indeed2004brief"):
            raise ClientError(400, "induced failure")
        return real_move(plugin, root, src, dst, overwrite=overwrite)

    monkeypatch.setattr(c, "move_file", flaky_move)

    res = rekey_paper(c, p["id"])
    assert res.status.startswith("failed:move")

    # DB untouched.
    props = c.get_node(p["id"])["properties"]
    assert props["citekey"] == "indeed2004brief"
    assert props["pdf"]["path"] == "papers/pdfs/indeed2004brief.pdf"

    # The pdf move was rolled back to its original name.
    assert c.get_file("papers", "pdfs", "indeed2004brief.pdf") == b"%PDF-real"
    assert c.head_file("papers", "pdfs", "thilo2003site.pdf") is None


def test_rekey_uses_first_author_by_position(graph_with_papers):
    """First author is determined by authored_by edge position, not insertion order."""
    c = make_client(graph_with_papers)
    p = _seed_paper(
        c, citekey="wrong2020paper", title="Vision Stuff", year=2020,
        first_author="Smith, Jane",  # position 0
        extra_authors=["Adams, Bob"],  # position 1
        pdf_bytes=None,
    )
    # Expected: smith2020vision (position-0 author)
    assert compute_proposed_citekey(c, p) == "smith2020vision"
