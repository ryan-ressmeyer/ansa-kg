"""Explicit OCR, page-preserving text, and within-book search."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import httpx
import pymupdf

from ansa_cli.client import Client


@dataclass
class EmbedResult:
    book_id: str
    citekey: str | None
    status: str
    dim: int = 0


@dataclass
class OcrResult:
    book_id: str
    citekey: str | None
    status: str
    pages: int | None = None


def _book(client: Client, book_id: str) -> dict:
    node = client.get_node(book_id)
    if node.get("type") != "book":
        raise ValueError(f"node {book_id} is not a book")
    return node


def _read_ref(client: Client, ref: dict) -> bytes:
    parts = str(ref.get("path") or "").split("/", 2)
    if len(parts) != 3:
        raise ValueError("invalid storage file reference")
    return client.get_file(parts[0], parts[1], parts[2])


def _page_text(pdf_bytes: bytes) -> list[str]:
    document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        return [document[index].get_text("text") for index in range(document.page_count)]
    finally:
        document.close()


def _default_ocr_runner(pdf_bytes: bytes) -> bytes:
    executable = shutil.which("ocrmypdf")
    if executable is None:
        raise RuntimeError("ocrmypdf is not installed")
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "source.pdf"
        output = Path(directory) / "searchable.pdf"
        source.write_bytes(pdf_bytes)
        command = [
            executable,
            "--skip-text",
            "--output-type",
            "pdf",
            str(source),
            str(output),
        ]
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=7200,
        )
        if completed.returncode != 0 or not output.exists():
            message = completed.stderr.strip() or f"ocrmypdf exited {completed.returncode}"
            raise RuntimeError(message)
        return output.read_bytes()


def _text_artifacts(pages: list[str]) -> tuple[str, dict]:
    chunks: list[str] = []
    page_rows: list[dict] = []
    offset = 0
    for index, page in enumerate(pages, start=1):
        if chunks:
            chunks.append("\f")
            offset += 1
        start = offset
        chunks.append(page)
        offset += len(page)
        page_rows.append({"pdf_page": index, "start": start, "end": offset})
    return "".join(chunks), {"version": 1, "pages": page_rows}


def run_ocr(
    client: Client,
    book_id: str,
    *,
    force: bool = False,
    ocr_runner: Callable[[bytes], bytes] | None = None,
) -> OcrResult:
    book = _book(client, book_id)
    props = dict(book.get("properties") or {})
    citekey = props.get("citekey")
    if props.get("text_status") in ("done", "extracted-text") and not force:
        return OcrResult(book_id=book_id, citekey=citekey, status="skipped-already")
    pdf_ref = props.get("pdf")
    if not isinstance(pdf_ref, dict):
        return OcrResult(book_id=book_id, citekey=citekey, status="skipped-no-pdf")

    props["text_status"] = "running"
    client.update_node(book_id, properties=props)
    try:
        source_pdf = _read_ref(client, pdf_ref)
        pages = _page_text(source_pdf)
        searchable_pdf: bytes | None = None
        native_text = any(page.strip() for page in pages)
        if ocr_runner is not None or not native_text:
            searchable_pdf = (ocr_runner or _default_ocr_runner)(source_pdf)
            pages = _page_text(searchable_pdf)
            if not any(page.strip() for page in pages):
                raise RuntimeError("OCR produced no text")
            status = "done"
        else:
            status = "extracted-text"

        text, page_map = _text_artifacts(pages)
        stem = citekey or book_id
        text_name = f"{stem}.txt"
        map_name = f"{stem}.json"
        text_bytes = text.encode("utf-8")
        map_bytes = json.dumps(page_map, ensure_ascii=False).encode("utf-8")
        client.put_file("books", "text", text_name, text_bytes, content_type="text/plain")
        client.put_file(
            "books", "page-maps", map_name, map_bytes, content_type="application/json"
        )
        props["text"] = {
            "kind": "file_ref",
            "path": f"books/text/{text_name}",
            "content_hash": hashlib.sha256(text_bytes).hexdigest(),
            "managed_by_plugin": "books",
        }
        props["page_map"] = {
            "kind": "file_ref",
            "path": f"books/page-maps/{map_name}",
            "content_hash": hashlib.sha256(map_bytes).hexdigest(),
            "managed_by_plugin": "books",
        }
        if searchable_pdf is not None:
            searchable_name = f"{stem}.pdf"
            client.put_file(
                "books",
                "searchable-pdfs",
                searchable_name,
                searchable_pdf,
                content_type="application/pdf",
            )
            props["searchable_pdf"] = {
                "kind": "file_ref",
                "path": f"books/searchable-pdfs/{searchable_name}",
                "content_hash": hashlib.sha256(searchable_pdf).hexdigest(),
                "managed_by_plugin": "books",
            }
        props["text_status"] = status
        client.update_node(book_id, properties=props)
        return OcrResult(
            book_id=book_id,
            citekey=citekey,
            status=status,
            pages=len(pages),
        )
    except Exception as error:
        props["text_status"] = f"failed:{type(error).__name__}"
        client.update_node(book_id, properties=props)
        return OcrResult(book_id=book_id, citekey=citekey, status=props["text_status"])


def run_embed(
    client: Client,
    book_id: str,
    *,
    model: str | None = None,
    force: bool = False,
    http: httpx.Client | None = None,
) -> EmbedResult:
    book = _book(client, book_id)
    props = dict(book.get("properties") or {})
    citekey = props.get("citekey")
    if props.get("embedding") and not force:
        return EmbedResult(book_id=book_id, citekey=citekey, status="skipped-already")
    parts = [props.get("title"), props.get("subtitle"), props.get("description")]
    parts.extend(props.get("subjects") or [])
    prompt = "\n\n".join(str(part).strip() for part in parts if str(part or "").strip())
    if not prompt:
        return EmbedResult(book_id=book_id, citekey=citekey, status="skipped-no-text")
    model = model or os.environ.get("ANSA_EMBED_MODEL", "nomic-embed-text")
    base_url = os.environ.get("ANSA_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    own_http = http is None
    http = http or httpx.Client(timeout=60)
    try:
        try:
            response = http.post(
                f"{base_url}/api/embeddings",
                json={"model": model, "prompt": prompt},
                timeout=60,
            )
            response.raise_for_status()
            embedding = response.json().get("embedding")
            if not isinstance(embedding, list) or not embedding:
                raise ValueError("embedding provider returned no vector")
            vector = [float(value) for value in embedding]
        except (httpx.HTTPError, ValueError) as error:
            props["embedding_model"] = f"failed:{type(error).__name__}"
            client.update_node(book_id, properties=props)
            return EmbedResult(
                book_id=book_id,
                citekey=citekey,
                status=f"failed:{type(error).__name__}",
            )
    finally:
        if own_http:
            http.close()
    props["embedding"] = vector
    props["embedding_model"] = model
    client.update_node(book_id, properties=props)
    return EmbedResult(
        book_id=book_id, citekey=citekey, status="done", dim=len(vector)
    )


def _selected_pages(expression: str, page_count: int) -> list[int]:
    selected: set[int] = set()
    for part in expression.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start_text, end_text = part.split("-", 1)
            start, end = int(start_text), int(end_text)
            selected.update(range(start, end + 1))
        else:
            selected.add(int(part))
    if any(page < 1 or page > page_count for page in selected):
        raise ValueError(f"page range must be between 1 and {page_count}")
    return sorted(selected)


def _pages(client: Client, book_id: str) -> list[str]:
    props = _book(client, book_id).get("properties") or {}
    text_ref = props.get("text")
    if not isinstance(text_ref, dict):
        raise ValueError(f"book {book_id} has no extracted text")
    return _read_ref(client, text_ref).decode("utf-8").split("\f")


def read_text(client: Client, book_id: str, *, pages: str | None = None) -> str:
    all_pages = _pages(client, book_id)
    if pages is None:
        return "\f".join(all_pages)
    return "\f".join(all_pages[index - 1] for index in _selected_pages(pages, len(all_pages)))


def search_text(client: Client, book_id: str, query: str) -> list[dict]:
    if not query.strip():
        return []
    pattern = re.compile(re.escape(query), re.IGNORECASE)
    results: list[dict] = []
    for page_number, page in enumerate(_pages(client, book_id), start=1):
        match = pattern.search(page)
        if match is None:
            continue
        start = max(0, match.start() - 100)
        end = min(len(page), match.end() + 100)
        results.append(
            {
                "pdf_page": page_number,
                "snippet": page[start:end].strip(),
            }
        )
    return results
