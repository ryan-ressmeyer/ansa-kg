"""`node rm` must cascade cleanup of plugin-managed storage files (#1).

Deleting a paper node should remove its pdf / ocr-text / scratchpad files from
storage, but must never remove a file still referenced by another node, and
must not choke on nodes that own no files.
"""

from __future__ import annotations

from uuid import UUID

import pytest

from ansa_plugin_sdk.testing import make_client


def _seed_paper(c, *, citekey: str, with_text: bool = True, with_scratchpad: bool = True) -> dict:
    props: dict = {
        "title": f"Title for {citekey}",
        "citekey": citekey,
        "pdf": {
            "kind": "file_ref",
            "path": f"papers/pdfs/{citekey}.pdf",
            "content_hash": "deadbeef" * 4,
            "managed_by_plugin": "papers",
        },
    }
    if with_text:
        props["text"] = {
            "kind": "file_ref",
            "path": f"papers/ocr/{citekey}.txt",
            "managed_by_plugin": "papers",
        }
    if with_scratchpad:
        props["scratchpad_path"] = f"papers/scratchpads/{citekey}.md"

    paper = c.add_node(type="paper", properties=props, provenance="test")
    c.put_file("papers", "pdfs", f"{citekey}.pdf", b"%PDF-fake", content_type="application/pdf")
    if with_text:
        c.put_file("papers", "ocr", f"{citekey}.txt", b"some text", content_type="text/plain")
    if with_scratchpad:
        c.put_file("papers", "scratchpads", f"{citekey}.md", b"# notes", content_type="text/markdown")
    return paper


def test_delete_paper_removes_all_managed_files(graph_with_papers):
    g = graph_with_papers
    c = make_client(g)
    try:
        paper = _seed_paper(c, citekey="smith2020vision")
    finally:
        c.close()

    # Sanity: all three files are present.
    assert g.storage.head("papers", "pdfs", "smith2020vision.pdf") is not None
    assert g.storage.head("papers", "ocr", "smith2020vision.txt") is not None
    assert g.storage.head("papers", "scratchpads", "smith2020vision.md") is not None

    assert g.delete_node(UUID(paper["id"])) is True

    assert g.storage.head("papers", "pdfs", "smith2020vision.pdf") is None
    assert g.storage.head("papers", "ocr", "smith2020vision.txt") is None
    assert g.storage.head("papers", "scratchpads", "smith2020vision.md") is None


def test_delete_does_not_remove_file_referenced_by_another_node(graph_with_papers):
    g = graph_with_papers
    c = make_client(g)
    try:
        # Two papers point at the same pdf path (a shared/dedup blob).
        a = c.add_node(
            type="paper",
            properties={
                "title": "A", "citekey": "shareda",
                "pdf": {"kind": "file_ref", "path": "papers/pdfs/shared.pdf", "managed_by_plugin": "papers"},
            },
            provenance="test",
        )
        c.add_node(
            type="paper",
            properties={
                "title": "B", "citekey": "sharedb",
                "pdf": {"kind": "file_ref", "path": "papers/pdfs/shared.pdf", "managed_by_plugin": "papers"},
            },
            provenance="test",
        )
        c.put_file("papers", "pdfs", "shared.pdf", b"%PDF", content_type="application/pdf")
    finally:
        c.close()

    assert g.delete_node(UUID(a["id"])) is True
    # B still references it → must survive.
    assert g.storage.head("papers", "pdfs", "shared.pdf") is not None


def test_delete_node_without_files_is_noop_on_storage(graph_with_papers):
    g = graph_with_papers
    c = make_client(g)
    try:
        author = c.add_node(type="author", properties={"name": "Nobody"}, provenance="test")
    finally:
        c.close()
    assert g.delete_node(UUID(author["id"])) is True
