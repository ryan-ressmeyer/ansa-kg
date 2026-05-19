"""Tests for `POST /api/papers/{id}/pdf` — upload/replace primary PDF."""

from __future__ import annotations

import hashlib
import uuid

import pymupdf
import pytest

from ansa_cli.client import ClientError
from ansa_plugin_sdk.testing import make_client


def _make_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text, fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


def _seed_paper(c, *, citekey: str = "smith2020on") -> dict:
    return c.add_node(
        type="paper",
        properties={"title": "On Vision", "citekey": citekey},
        provenance="test",
    )


def test_upload_first_pdf(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    data = _make_pdf("First version of the paper text.")
    out = c.replace_paper_pdf(p["id"], file_bytes=data, filename="orig.pdf")

    assert out["paper_id"] == p["id"]
    assert out["citekey"] == "smith2020on"
    assert out["pdf_path"] == "papers/pdfs/smith2020on.pdf"
    assert out["content_hash"] == hashlib.sha256(data).hexdigest()
    assert out["replaced"] is False
    assert out["size_bytes"] == len(data)
    # refresh_text ran and produced sidecar text.
    assert out["text_status"] in ("done", "extracted-text")

    # Storage holds the new bytes; node props reflect the new ref.
    raw = c.get_file("papers", "pdfs", "smith2020on.pdf")
    assert raw == data
    node = c.get_node(p["id"])
    assert node["properties"]["pdf"]["content_hash"] == out["content_hash"]
    assert node["properties"]["pdf"]["path"] == "papers/pdfs/smith2020on.pdf"
    assert node["properties"]["pdf"]["managed_by_plugin"] == "papers"
    assert node["properties"]["text"]["path"] == "papers/ocr/smith2020on.txt"


def test_replace_existing_pdf(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    first = _make_pdf("First.")
    c.replace_paper_pdf(p["id"], file_bytes=first, filename="a.pdf")

    second = _make_pdf("Completely different second version body.")
    assert second != first
    out = c.replace_paper_pdf(p["id"], file_bytes=second, filename="b.pdf")

    assert out["replaced"] is True
    assert out["content_hash"] == hashlib.sha256(second).hexdigest()

    raw = c.get_file("papers", "pdfs", "smith2020on.pdf")
    assert raw == second
    node = c.get_node(p["id"])
    assert node["properties"]["pdf"]["content_hash"] == out["content_hash"]


def test_rejects_empty_upload(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    with pytest.raises(ClientError) as ei:
        c.replace_paper_pdf(p["id"], file_bytes=b"", filename="empty.pdf")
    assert ei.value.status == 400
    assert "empty" in str(ei.value.detail).lower()


def test_rejects_non_pdf_magic(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    with pytest.raises(ClientError) as ei:
        c.replace_paper_pdf(
            p["id"], file_bytes=b"not a pdf at all", filename="x.pdf",
        )
    assert ei.value.status == 400
    assert "pdf" in str(ei.value.detail).lower()


def test_404_unknown_paper(graph_with_papers):
    c = make_client(graph_with_papers)
    data = _make_pdf("Body.")
    with pytest.raises(ClientError) as ei:
        c.replace_paper_pdf(
            str(uuid.uuid4()), file_bytes=data, filename="x.pdf",
        )
    assert ei.value.status == 404


def test_404_non_paper_node(graph_with_papers):
    c = make_client(graph_with_papers)
    other = c.add_node(type="author", properties={"name": "x"}, provenance="t")
    data = _make_pdf("Body.")
    with pytest.raises(ClientError) as ei:
        c.replace_paper_pdf(other["id"], file_bytes=data, filename="x.pdf")
    assert ei.value.status == 404
