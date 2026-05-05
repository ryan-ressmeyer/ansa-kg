"""Paper enrichers: plain-text extraction + embeddings.

Both are soft dependencies — missing tooling sets `text_status` /
`embedding_model` to a `failed:<reason>` value and returns without
crashing the import. CLI invocations (`ansa paper enrich --ocr/--embed`)
surface failures in their JSON output but still exit 0 unless the user
asked for a single id that produced an error; bulk runs report counts.

Text pipeline (`run_ocr`):
  - Default: ocrmypdf with `--skip-text`. Born-digital pages no-op,
    image-only pages get OCR'd. The original PDF is *not* overwritten on
    a no-op or normal run.
  - If the resulting sidecar is empty or only ocrmypdf skip-markers, fall
    back to PyMuPDF text extraction so `properties.text` always points at
    real plain text.
  - `--force`: ocrmypdf is invoked with `--redo-ocr`; the cleaned PDF
    replaces the original in storage.
  - Exit-7 (Ghostscript PDF/A render failure) triggers a single retry
    with `--output-type pdf` before giving up.

Text status vocabulary stored on the paper (`properties.text_status`):
  - `done`            — ocrmypdf actually OCR'd image pages
  - `extracted-text`  — born-digital, sidecar populated via PyMuPDF
  - `failed:<reason>` — tooling missing, subprocess failed, etc.

Embedding input is `title + "\\n\\n" + abstract`. Plain-text body is
intentionally not folded in — abstracts are what users search by analogy.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import httpx
import pymupdf

from ansa_cli.client import Client, ClientError


DEFAULT_EMBED_MODEL = "nomic-embed-text"
DEFAULT_OLLAMA_URL = "http://localhost:11434"


# ---- common helpers -----------------------------------------------------


def _load_paper(client: Client, paper_id: str) -> dict:
    paper = client.get_node(paper_id)
    if paper.get("type") != "paper":
        raise ValueError(f"node {paper_id} is type {paper['type']!r}, not 'paper'")
    return paper


def _patch_props(client: Client, paper: dict, updates: dict, *, drop: list[str] | None = None) -> dict:
    """Read-modify-write — PATCH replaces the whole properties dict."""
    merged = dict(paper.get("properties") or {})
    merged.update(updates)
    for k in drop or ():
        merged.pop(k, None)
    return client.update_node(paper["id"], properties=merged)


def _all_papers(client: Client) -> list[dict]:
    return client.query({"type": "paper", "limit": 100000})


# ---- OCR / text extraction ---------------------------------------------


@dataclass
class OcrResult:
    paper_id: str
    citekey: str | None
    status: str  # see vocabulary above; "skipped-no-pdf"/"skipped-already" for early exits
    sidecar_bytes: int = 0


def _ocrmypdf_available() -> str | None:
    return shutil.which("ocrmypdf")


_OCR_SKIP_RE = re.compile(r"\[OCR skipped on page\(s\)[^\]]*\]")


def _strip_ocr_skip_markers(text: str) -> str:
    return _OCR_SKIP_RE.sub("", text)


def _pymupdf_extract_text(pdf_bytes: bytes) -> str:
    """Open a PDF and concatenate text from every page. Empty on failure."""
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception:
        return ""
    try:
        return "\n\n".join(page.get_text() for page in doc).strip()
    finally:
        doc.close()


def _run_ocrmypdf(cmd: list[str], in_pdf: Path, out_pdf: Path, sidecar: Path) -> tuple[int, str]:
    """Returns (returncode, last-stderr-line)."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    reason_line = ((proc.stderr or proc.stdout or "").strip().splitlines() or ["unknown"])[-1]
    return proc.returncode, reason_line[:120]


def run_ocr(
    client: Client,
    paper_id: str,
    *,
    force: bool = False,
    storage_root: Path | None = None,
) -> OcrResult:
    paper = _load_paper(client, paper_id)
    props = paper.get("properties") or {}
    citekey = props.get("citekey")
    pdf_ref = props.get("pdf")

    if not pdf_ref or not pdf_ref.get("path"):
        return OcrResult(paper_id=paper["id"], citekey=citekey, status="skipped-no-pdf")

    if props.get("text") and not force:
        return OcrResult(paper_id=paper["id"], citekey=citekey, status="skipped-already")

    pdf_rel = pdf_ref["path"]  # e.g. "papers/pdfs/foo.pdf"
    parts = pdf_rel.split("/", 2)
    if len(parts) != 3:
        return OcrResult(
            paper_id=paper["id"], citekey=citekey,
            status="failed:bad-pdf-ref",
        )
    plugin, root, rel_path = parts
    try:
        pdf_bytes = client.get_file(plugin, root, rel_path)
    except ClientError as e:
        _patch_props(client, paper, {"text_status": f"failed:pdf-missing:{e.status}"})
        return OcrResult(
            paper_id=paper["id"], citekey=citekey,
            status=f"failed:pdf-missing:{e.status}",
        )

    bin_path = _ocrmypdf_available()
    sidecar_name = f"{citekey or paper['id']}.txt"
    sidecar_text = ""
    cleaned_pdf: bytes | None = None
    did_ocr = False
    ocr_failure: str | None = None

    if bin_path is None:
        ocr_failure = "ocrmypdf-not-installed"
    else:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            in_pdf = td_path / "in.pdf"
            out_pdf = td_path / "out.pdf"
            sidecar = td_path / "sidecar.txt"
            in_pdf.write_bytes(pdf_bytes)

            base_cmd = [bin_path, "--quiet", "--sidecar", str(sidecar)]
            base_cmd.append("--redo-ocr" if force else "--skip-text")
            cmd = base_cmd + [str(in_pdf), str(out_pdf)]

            rc, reason = _run_ocrmypdf(cmd, in_pdf, out_pdf, sidecar)
            # Ghostscript PDF/A render failure — retry as plain PDF.
            if rc == 7:
                if out_pdf.exists():
                    out_pdf.unlink()
                if sidecar.exists():
                    sidecar.unlink()
                retry_cmd = base_cmd + ["--output-type", "pdf", str(in_pdf), str(out_pdf)]
                rc, reason = _run_ocrmypdf(retry_cmd, in_pdf, out_pdf, sidecar)

            if rc == 124:
                ocr_failure = "timeout"
            elif rc != 0:
                ocr_failure = f"ocrmypdf-exit-{rc}:{reason[:80]}"
            else:
                if sidecar.exists():
                    sidecar_text = sidecar.read_text(encoding="utf-8")
                did_ocr = bool(_strip_ocr_skip_markers(sidecar_text).strip())
                if force and did_ocr and out_pdf.exists():
                    cleaned_pdf = out_pdf.read_bytes()

    # If OCR didn't produce real text (no-op, skip-marker only, or tool
    # missing), fall back to PyMuPDF extraction so the sidecar is useful.
    used_extraction = False
    if not did_ocr:
        extracted = _pymupdf_extract_text(pdf_bytes)
        if extracted:
            sidecar_text = extracted
            used_extraction = True

    sidecar_bytes = len(sidecar_text.encode("utf-8"))

    if not did_ocr and not used_extraction:
        # Nothing worked. Record the most informative failure we have.
        status = f"failed:{ocr_failure}" if ocr_failure else "failed:no-text"
        _patch_props(client, paper, {"text_status": status})
        return OcrResult(paper_id=paper["id"], citekey=citekey, status=status)

    client.put_file(
        "papers", "ocr", sidecar_name, sidecar_text.encode("utf-8"),
        content_type="text/plain; charset=utf-8",
    )

    status = "done" if did_ocr else "extracted-text"
    updates: dict = {
        "text": {
            "kind": "file_ref",
            "path": f"papers/ocr/{sidecar_name}",
            "managed_by_plugin": "papers",
        },
        "text_status": status,
    }

    if cleaned_pdf is not None:
        client.put_file(
            plugin, root, rel_path, cleaned_pdf, content_type="application/pdf",
        )

    # Drop legacy keys when migrating an old DB.
    _patch_props(client, paper, updates, drop=["ocr_text", "ocr_status"])
    return OcrResult(
        paper_id=paper["id"], citekey=citekey,
        status=status,
        sidecar_bytes=sidecar_bytes,
    )


# ---- Embeddings ---------------------------------------------------------


@dataclass
class EmbedResult:
    paper_id: str
    citekey: str | None
    status: str  # "done" | "skipped-no-text" | "skipped-already" | "failed:<reason>"
    dim: int = 0


def _ollama_url() -> str:
    return os.environ.get("ANSA_OLLAMA_URL", DEFAULT_OLLAMA_URL).rstrip("/")


def _embed_model() -> str:
    return os.environ.get("ANSA_EMBED_MODEL", DEFAULT_EMBED_MODEL)


def _ollama_embed(text: str, *, model: str, http: httpx.Client) -> list[float]:
    """Call Ollama's /api/embeddings. Raises httpx errors; caller catches."""
    r = http.post(
        f"{_ollama_url()}/api/embeddings",
        json={"model": model, "prompt": text},
        timeout=60,
    )
    r.raise_for_status()
    body = r.json()
    emb = body.get("embedding")
    if not isinstance(emb, list) or not emb:
        raise ValueError(f"ollama returned no embedding: {body!r}")
    return [float(x) for x in emb]


def run_embed(
    client: Client,
    paper_id: str,
    *,
    model: str | None = None,
    force: bool = False,
    http: httpx.Client | None = None,
) -> EmbedResult:
    paper = _load_paper(client, paper_id)
    props = paper.get("properties") or {}
    citekey = props.get("citekey")
    model = model or _embed_model()

    if props.get("embedding") and not force:
        return EmbedResult(paper_id=paper["id"], citekey=citekey, status="skipped-already")

    title = (props.get("title") or "").strip()
    abstract = (props.get("abstract") or "").strip()
    text = (title + "\n\n" + abstract).strip()
    if not text:
        return EmbedResult(paper_id=paper["id"], citekey=citekey, status="skipped-no-text")

    own_http = http is None
    http = http or httpx.Client(timeout=60)
    try:
        try:
            emb = _ollama_embed(text, model=model, http=http)
        except (httpx.HTTPError, httpx.ConnectError, httpx.TimeoutException, ValueError) as e:
            reason = type(e).__name__
            _patch_props(
                client, paper,
                {"embedding_model": f"failed:{reason}"},
            )
            return EmbedResult(
                paper_id=paper["id"], citekey=citekey,
                status=f"failed:{reason}",
            )
    finally:
        if own_http:
            http.close()

    _patch_props(
        client, paper,
        {"embedding": emb, "embedding_model": model},
    )
    return EmbedResult(
        paper_id=paper["id"], citekey=citekey, status="done", dim=len(emb),
    )


# ---- bulk helpers (used by CLI) -----------------------------------------


def _missing_text(paper: dict) -> bool:
    props = paper.get("properties") or {}
    return bool(props.get("pdf")) and not props.get("text")


def _missing_embed(paper: dict) -> bool:
    props = paper.get("properties") or {}
    return bool(props.get("title") or props.get("abstract")) and not props.get("embedding")


def _marker_only_text(paper: dict) -> bool:
    """True for any paper whose plain-text sidecar is missing or stale.

    Catches three cases that `--refresh-text` should cover:
      - legacy `ocr_text` / `ocr_status` keys from before the rename
      - phase-2b `text_status == "skipped-has-text"` (no real text was
        ever written; it was just a "ocrmypdf no-op'd" marker)
      - a PDF exists but no `text` artifact yet
    """
    props = paper.get("properties") or {}
    if not props.get("pdf"):
        return False
    if "ocr_text" in props or "ocr_status" in props:
        return True
    if props.get("text_status") == "skipped-has-text":
        return True
    return not props.get("text")


def iter_targets(
    client: Client, *, all_missing: bool, paper_ids: Iterable[str], kind: str,
) -> list[dict]:
    if all_missing:
        papers = _all_papers(client)
        if kind == "ocr":
            pred = _missing_text
        elif kind == "embed":
            pred = _missing_embed
        elif kind == "refresh-text":
            pred = _marker_only_text
        else:
            raise ValueError(f"unknown iter_targets kind: {kind!r}")
        return [p for p in papers if pred(p)]
    return [client.get_node(pid) for pid in paper_ids]


def refresh_text(client: Client, paper_id: str) -> OcrResult:
    """Force-regenerate the sidecar for a paper.

    Used by `ansa paper enrich --refresh-text`. Skips OCR (we already
    OCR'd; we just want PyMuPDF text now), and migrates legacy
    `ocr_text` / `ocr_status` keys onto the new field names.
    """
    paper = _load_paper(client, paper_id)
    props = paper.get("properties") or {}
    citekey = props.get("citekey")
    pdf_ref = props.get("pdf")

    if not pdf_ref or not pdf_ref.get("path"):
        return OcrResult(paper_id=paper["id"], citekey=citekey, status="skipped-no-pdf")

    pdf_rel = pdf_ref["path"]
    parts = pdf_rel.split("/", 2)
    if len(parts) != 3:
        return OcrResult(paper_id=paper["id"], citekey=citekey, status="failed:bad-pdf-ref")
    plugin, root, rel_path = parts
    try:
        pdf_bytes = client.get_file(plugin, root, rel_path)
    except ClientError as e:
        _patch_props(client, paper, {"text_status": f"failed:pdf-missing:{e.status}"})
        return OcrResult(
            paper_id=paper["id"], citekey=citekey,
            status=f"failed:pdf-missing:{e.status}",
        )

    extracted = _pymupdf_extract_text(pdf_bytes)
    if not extracted:
        _patch_props(
            client, paper, {"text_status": "failed:pymupdf-empty"},
            drop=["ocr_text", "ocr_status"],
        )
        return OcrResult(paper_id=paper["id"], citekey=citekey, status="failed:pymupdf-empty")

    sidecar_name = f"{citekey or paper['id']}.txt"
    client.put_file(
        "papers", "ocr", sidecar_name, extracted.encode("utf-8"),
        content_type="text/plain; charset=utf-8",
    )
    # Preserve `done` if real OCR was previously recorded; otherwise mark
    # this as PyMuPDF extraction.
    prior_status = props.get("text_status") or props.get("ocr_status")
    new_status = "done" if prior_status == "done" else "extracted-text"
    _patch_props(
        client, paper,
        {
            "text": {
                "kind": "file_ref",
                "path": f"papers/ocr/{sidecar_name}",
                "managed_by_plugin": "papers",
            },
            "text_status": new_status,
        },
        drop=["ocr_text", "ocr_status"],
    )
    return OcrResult(
        paper_id=paper["id"], citekey=citekey,
        status=new_status, sidecar_bytes=len(extracted.encode("utf-8")),
    )
