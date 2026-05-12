"""Text + embedding enricher behavior (no real ocrmypdf or Ollama).

Subprocess and HTTP are monkeypatched. We exercise:
  - successful OCR path (sidecar written, status='done', file_ref set)
  - PyMuPDF fallback (empty/skip-marker sidecar -> status='extracted-text')
  - OCR --force replaces the original PDF
  - missing ocrmypdf binary -> PyMuPDF fallback still succeeds
  - successful embedding writes properties.embedding + embedding_model
  - Ollama unreachable -> status='failed:<reason>', no crash
  - skip-already short circuits
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import httpx
import pymupdf
import pytest

from ansa_cli.client import Client
from ansa_papers import enrichers
from ansa_papers.importers import import_pdf


# ---- shared fixtures ---------------------------------------------------


def _make_pdf(text: str = "The cortical column hypothesis is well established.") -> bytes:
    """Build a minimal one-page born-digital PDF in-memory."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text, fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture
def client(graph_with_papers):
    c = Client.in_process(graph_with_papers)
    try:
        yield c
    finally:
        c.close()


@pytest.fixture
def paper(client, tmp_path):
    pdf = tmp_path / "fake.pdf"
    pdf.write_bytes(_make_pdf("The cortical column body text."))
    summary = import_pdf(
        client, pdf,
        title="The cortical column", authors=["Mountcastle, Vernon"], year=1957,
        enrich_crossref=False,
    )
    assert summary.papers_added == 1
    hits = client.query({"type": "paper", "limit": 1})
    return hits[0]


# ---- OCR ---------------------------------------------------------------


class _FakeProc:
    def __init__(self, returncode=0, stderr=""):
        self.returncode = returncode
        self.stderr = stderr
        self.stdout = ""


def _patch_ocrmypdf(monkeypatch, *, available=True, returncode=0, sidecar_text=""):
    """Patch shutil.which + subprocess.run for the OCR pipeline."""
    monkeypatch.setattr(
        enrichers, "_ocrmypdf_available",
        lambda: "/usr/bin/ocrmypdf" if available else None,
    )

    def fake_run(cmd, capture_output=True, text=True, timeout=600):
        # cmd contains ["--sidecar", str(sidecar_path), ..., in_pdf, out_pdf]
        sidecar_idx = cmd.index("--sidecar") + 1
        Path(cmd[sidecar_idx]).write_text(sidecar_text, encoding="utf-8")
        out_pdf = cmd[-1]
        Path(out_pdf).write_bytes(b"%PDF-cleaned\n")
        return _FakeProc(returncode=returncode, stderr="" if returncode == 0 else "boom")

    monkeypatch.setattr(subprocess, "run", fake_run)


def test_ocr_done(client, paper, monkeypatch):
    _patch_ocrmypdf(monkeypatch, sidecar_text="real OCR text from a scanned page")
    res = enrichers.run_ocr(client, paper["id"])
    assert res.status == "done"
    refreshed = client.get_node(paper["id"])
    assert refreshed["properties"]["text_status"] == "done"
    assert refreshed["properties"]["text"]["path"].startswith("papers/ocr/")
    # Sidecar file exists and contains the OCR text.
    body = client.get_file("papers", "ocr", refreshed["properties"]["text"]["path"].split("/", 2)[2])
    assert b"scanned page" in body


def test_ocr_skip_marker_only_falls_back_to_pymupdf(client, paper, monkeypatch):
    """Sidecar with only ocrmypdf's skip-marker -> PyMuPDF extracts the text."""
    _patch_ocrmypdf(monkeypatch, sidecar_text="[OCR skipped on page(s) 1-1]\n")
    res = enrichers.run_ocr(client, paper["id"])
    assert res.status == "extracted-text"
    refreshed = client.get_node(paper["id"])
    assert refreshed["properties"]["text_status"] == "extracted-text"
    body = client.get_file(
        "papers", "ocr",
        refreshed["properties"]["text"]["path"].split("/", 2)[2],
    )
    assert b"cortical column body text" in body


def test_ocr_empty_sidecar_falls_back_to_pymupdf(client, paper, monkeypatch):
    """Empty sidecar (born-digital PDF) -> PyMuPDF extraction; original PDF kept."""
    _patch_ocrmypdf(monkeypatch, sidecar_text="")
    original = client.get_file("papers", "pdfs", f"{paper['properties']['citekey']}.pdf")
    res = enrichers.run_ocr(client, paper["id"])
    assert res.status == "extracted-text"
    refreshed = client.get_node(paper["id"])
    assert refreshed["properties"]["text_status"] == "extracted-text"
    # Original PDF unchanged on the no-OCR path.
    after = client.get_file("papers", "pdfs", f"{paper['properties']['citekey']}.pdf")
    assert after == original


def test_ocr_force_replaces_pdf(client, paper, monkeypatch):
    _patch_ocrmypdf(monkeypatch, sidecar_text="forced re-OCR sidecar")
    res = enrichers.run_ocr(client, paper["id"], force=True)
    assert res.status == "done"
    after = client.get_file("papers", "pdfs", f"{paper['properties']['citekey']}.pdf")
    assert after.startswith(b"%PDF-cleaned")


def test_ocr_missing_binary_falls_back_to_pymupdf(client, paper, monkeypatch):
    """No ocrmypdf -> PyMuPDF still gives us plain text from a born-digital PDF."""
    _patch_ocrmypdf(monkeypatch, available=False)
    res = enrichers.run_ocr(client, paper["id"])
    assert res.status == "extracted-text"
    refreshed = client.get_node(paper["id"])
    assert refreshed["properties"]["text_status"] == "extracted-text"


def test_ocr_missing_binary_and_unreadable_pdf(client, paper, monkeypatch):
    """No ocrmypdf and PyMuPDF can't open the bytes -> failed:no-text."""
    _patch_ocrmypdf(monkeypatch, available=False)
    # Replace the PDF in storage with garbage so PyMuPDF rejects it.
    client.put_file(
        "papers", "pdfs", f"{paper['properties']['citekey']}.pdf",
        b"not a pdf", content_type="application/pdf",
    )
    res = enrichers.run_ocr(client, paper["id"])
    assert res.status.startswith("failed:")
    refreshed = client.get_node(paper["id"])
    assert refreshed["properties"]["text_status"].startswith("failed:")


def test_ocr_skip_already(client, paper, monkeypatch):
    _patch_ocrmypdf(monkeypatch, sidecar_text="x")
    enrichers.run_ocr(client, paper["id"])
    # Second run without force: no-op early return.
    res = enrichers.run_ocr(client, paper["id"])
    assert res.status == "skipped-already"


# ---- Embeddings --------------------------------------------------------


def _ollama_handler(embedding):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/embeddings"
        return httpx.Response(200, json={"embedding": embedding})

    return handler


def test_embed_success(client, paper):
    transport = httpx.MockTransport(_ollama_handler([0.1, 0.2, 0.3]))
    with httpx.Client(transport=transport) as http:
        # Patch the paper to have an abstract first.
        client.update_node(
            paper["id"],
            properties={**paper["properties"], "abstract": "The cortical column hypothesis"},
        )
        res = enrichers.run_embed(client, paper["id"], http=http)
    assert res.status == "done"
    assert res.dim == 3
    refreshed = client.get_node(paper["id"])
    assert refreshed["properties"]["embedding"] == [0.1, 0.2, 0.3]
    assert refreshed["properties"]["embedding_model"]


def test_embed_no_text(client, paper):
    # Paper has no abstract — title is short but non-empty, so there *is*
    # text. Force the no-text path by clearing both.
    client.update_node(paper["id"], properties={"title": "", "citekey": paper["properties"]["citekey"]})
    res = enrichers.run_embed(client, paper["id"])
    assert res.status == "skipped-no-text"


def test_embed_unreachable_soft_fails(client, paper):
    def boom(request):
        raise httpx.ConnectError("nope", request=request)

    transport = httpx.MockTransport(boom)
    with httpx.Client(transport=transport) as http:
        client.update_node(
            paper["id"],
            properties={**paper["properties"], "abstract": "x"},
        )
        res = enrichers.run_embed(client, paper["id"], http=http)
    assert res.status.startswith("failed:")
    refreshed = client.get_node(paper["id"])
    assert refreshed["properties"]["embedding_model"].startswith("failed:")
    assert "embedding" not in refreshed["properties"]


# ---- refresh_text (migration + regeneration) --------------------------


def test_refresh_text_migrates_legacy_keys(client, paper):
    """Paper with legacy ocr_text/ocr_status -> renamed to text/text_status."""
    legacy_props = {
        **paper["properties"],
        "ocr_text": {
            "kind": "file_ref",
            "path": "papers/ocr/legacy.txt",
            "managed_by_plugin": "papers",
        },
        "ocr_status": "skipped-has-text",
    }
    client.update_node(paper["id"], properties=legacy_props)

    res = enrichers.refresh_text(client, paper["id"])
    assert res.status == "extracted-text"
    refreshed = client.get_node(paper["id"])
    props = refreshed["properties"]
    assert "ocr_text" not in props
    assert "ocr_status" not in props
    assert props["text_status"] == "extracted-text"
    assert props["text"]["path"].startswith("papers/ocr/")


def test_refresh_text_preserves_done_status(client, paper):
    """A paper that was really OCR'd before stays 'done' after refresh."""
    client.update_node(
        paper["id"],
        properties={**paper["properties"], "ocr_status": "done"},
    )
    res = enrichers.refresh_text(client, paper["id"])
    assert res.status == "done"
    refreshed = client.get_node(paper["id"])
    assert refreshed["properties"]["text_status"] == "done"


def test_iter_targets_refresh_text_finds_legacy_papers(client, paper):
    legacy = {**paper["properties"], "ocr_status": "skipped-has-text"}
    client.update_node(paper["id"], properties=legacy)
    targets = enrichers.iter_targets(
        client, all_missing=True, paper_ids=[], kind="refresh-text",
    )
    assert any(t["id"] == paper["id"] for t in targets)


def test_embed_skip_already(client, paper):
    transport = httpx.MockTransport(_ollama_handler([1.0]))
    with httpx.Client(transport=transport) as http:
        client.update_node(
            paper["id"],
            properties={**paper["properties"], "abstract": "x"},
        )
        enrichers.run_embed(client, paper["id"], http=http)
        res = enrichers.run_embed(client, paper["id"], http=http)
    assert res.status == "skipped-already"
