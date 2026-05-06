"""StorageRoots.move: same-root rename of a file."""

from __future__ import annotations

import pytest

from ansa_core.storage import StorageError


def test_move_same_root(graph_with_papers):
    s = graph_with_papers.storage
    s.put("papers", "pdfs", "old.pdf", b"data")
    s.move("papers", "pdfs", "old.pdf", "new.pdf")
    assert s.head("papers", "pdfs", "old.pdf") is None
    assert s.get("papers", "pdfs", "new.pdf").read_bytes() == b"data"


def test_move_missing_source(graph_with_papers):
    with pytest.raises(StorageError) as exc:
        graph_with_papers.storage.move("papers", "pdfs", "nope.pdf", "new.pdf")
    assert exc.value.code == "missing"


def test_move_undeclared_root(graph_with_papers):
    graph_with_papers.storage.put("papers", "pdfs", "x.pdf", b"x")
    with pytest.raises(StorageError) as exc:
        graph_with_papers.storage.move("papers", "secrets", "x.pdf", "y.pdf")
    assert exc.value.code == "undeclared"


def test_move_rejects_dst_traversal(graph_with_papers):
    graph_with_papers.storage.put("papers", "pdfs", "x.pdf", b"x")
    with pytest.raises(StorageError) as exc:
        graph_with_papers.storage.move("papers", "pdfs", "x.pdf", "../escape.pdf")
    assert exc.value.code == "invalid"


def test_move_refuses_overwrite_by_default(graph_with_papers):
    s = graph_with_papers.storage
    s.put("papers", "pdfs", "src.pdf", b"src")
    s.put("papers", "pdfs", "dst.pdf", b"dst")
    with pytest.raises(StorageError) as exc:
        s.move("papers", "pdfs", "src.pdf", "dst.pdf")
    assert exc.value.code == "exists"
    assert s.get("papers", "pdfs", "dst.pdf").read_bytes() == b"dst"
