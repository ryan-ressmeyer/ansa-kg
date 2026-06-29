"""Orphaned-file garbage collection (#3).

`find_orphan_files` lists storage files no node references; `prune_orphan_files`
removes them. Referenced files (including non-file_ref scratchpad refs) survive.
"""

from __future__ import annotations

from ansa_plugin_sdk.testing import make_client


def _seed_referenced_paper(c, citekey: str) -> dict:
    paper = c.add_node(
        type="paper",
        properties={
            "title": citekey, "citekey": citekey,
            "pdf": {"kind": "file_ref", "path": f"papers/pdfs/{citekey}.pdf", "managed_by_plugin": "papers"},
            "scratchpad_path": f"papers/scratchpads/{citekey}.md",
        },
        provenance="test",
    )
    c.put_file("papers", "pdfs", f"{citekey}.pdf", b"%PDF", content_type="application/pdf")
    c.put_file("papers", "scratchpads", f"{citekey}.md", b"# notes", content_type="text/markdown")
    return paper


def test_find_orphan_files_lists_only_unreferenced(graph_with_papers):
    g = graph_with_papers
    c = make_client(g)
    try:
        _seed_referenced_paper(c, "kept2020paper")
        # Orphans: files on disk with no referencing node.
        c.put_file("papers", "pdfs", "orphan.pdf", b"%PDF", content_type="application/pdf")
        c.put_file("papers", "ocr", "orphan.txt", b"text", content_type="text/plain")
    finally:
        c.close()

    orphans = set(g.find_orphan_files())
    assert orphans == {"papers/pdfs/orphan.pdf", "papers/ocr/orphan.txt"}


def test_prune_orphan_files_removes_them(graph_with_papers):
    g = graph_with_papers
    c = make_client(g)
    try:
        _seed_referenced_paper(c, "kept2020paper")
        c.put_file("papers", "pdfs", "orphan.pdf", b"%PDF", content_type="application/pdf")
    finally:
        c.close()

    pruned = set(g.prune_orphan_files())
    assert pruned == {"papers/pdfs/orphan.pdf"}
    assert g.storage.head("papers", "pdfs", "orphan.pdf") is None
    # Referenced files untouched.
    assert g.storage.head("papers", "pdfs", "kept2020paper.pdf") is not None
    assert g.storage.head("papers", "scratchpads", "kept2020paper.md") is not None
    assert g.find_orphan_files() == []


def test_storage_gc_over_http(graph_with_papers):
    g = graph_with_papers
    c = make_client(g)
    try:
        c.put_file("papers", "pdfs", "orphan.pdf", b"%PDF", content_type="application/pdf")

        dry = c.storage_gc(prune=False)
        assert dry["dry_run"] is True
        assert dry["orphans"] == ["papers/pdfs/orphan.pdf"]
        assert dry["pruned"] == 0
        # Dry-run leaves the file in place.
        assert c.head_file("papers", "pdfs", "orphan.pdf") is not None

        wet = c.storage_gc(prune=True)
        assert wet["pruned"] == 1
        assert c.head_file("papers", "pdfs", "orphan.pdf") is None
    finally:
        c.close()
