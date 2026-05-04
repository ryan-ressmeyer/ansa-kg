"""Tests for the StorageRoots registry: declared roots, traversal, missing files."""

from __future__ import annotations

import pytest

from ansa_core.storage import StorageError


def test_storage_put_get_roundtrip(graph_with_papers):
    g = graph_with_papers
    g.storage.put("papers", "pdfs", "abc.pdf", b"%PDF-fake")
    assert g.storage.get("papers", "pdfs", "abc.pdf").read_bytes() == b"%PDF-fake"


def test_storage_head(graph_with_papers):
    g = graph_with_papers
    g.storage.put("papers", "pdfs", "abc.pdf", b"%PDF-fake")
    info = g.storage.head("papers", "pdfs", "abc.pdf")
    assert info == {"size": 9, "content_type": "application/pdf"}
    assert g.storage.head("papers", "pdfs", "missing.pdf") is None


def test_storage_undeclared_plugin(graph_with_papers):
    with pytest.raises(StorageError) as exc:
        graph_with_papers.storage.put("nope", "pdfs", "x.pdf", b"")
    assert exc.value.code == "undeclared"


def test_storage_undeclared_root(graph_with_papers):
    with pytest.raises(StorageError) as exc:
        graph_with_papers.storage.put("papers", "secrets", "x", b"")
    assert exc.value.code == "undeclared"


def test_storage_rejects_traversal(graph_with_papers):
    with pytest.raises(StorageError) as exc:
        graph_with_papers.storage.put("papers", "pdfs", "../etc/passwd", b"x")
    assert exc.value.code == "invalid"


def test_storage_rejects_absolute(graph_with_papers):
    with pytest.raises(StorageError) as exc:
        graph_with_papers.storage.put("papers", "pdfs", "/etc/passwd", b"x")
    assert exc.value.code == "invalid"


def test_storage_get_missing(graph_with_papers):
    with pytest.raises(StorageError) as exc:
        graph_with_papers.storage.get("papers", "pdfs", "nope.pdf")
    assert exc.value.code == "missing"


def test_storage_lazy_mkdir(graph_with_papers, tmp_path):
    g = graph_with_papers
    # Storage base does not exist yet.
    assert not (tmp_path / "storage").exists() or not (tmp_path / "storage" / "papers").exists()
    g.storage.put("papers", "pdfs", "deep/nested/x.pdf", b"hello")
    assert g.storage.get("papers", "pdfs", "deep/nested/x.pdf").read_bytes() == b"hello"
