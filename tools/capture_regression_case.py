"""Capture a metadata-resolution regression case from a real PDF.

Given a PDF path and a case name, runs ``pdf_meta.extract`` and the
resolver against the live network, recording every Crossref / Semantic
Scholar response. Writes:

    tests/fixtures/regression/<name>/extraction.json   # candidate set
    tests/fixtures/regression/<name>/responses.json    # recorded HTTP
    tests/fixtures/regression/<name>/expected.json     # resolver output
    tests/fixtures/regression/<name>/notes.md          # placeholder

The fixtures are then replayed offline by ``tests/ansa_papers/test_regression.py``.

Usage::

    uv run python tools/capture_regression_case.py \\
        tests/fixtures/papers/usrey-reid-1999.pdf usrey-reid-1999

Re-run with ``--overwrite`` to refresh an existing case (e.g. after
fixing a resolver bug — the new ``expected.json`` is the new contract).
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path

import click
import httpx

from ansa_papers import pdf_meta
from ansa_papers.metadata_resolver import ResolverCandidates, resolve


REGRESSION_ROOT = Path("tests/fixtures/regression")


def _make_recording_transport(recorded: list[dict]) -> httpx.HTTPTransport:
    """Real transport that snapshots every (request, response) pair."""
    inner = httpx.HTTPTransport()

    class _Recorder(httpx.BaseTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            response = inner.handle_request(request)
            # Drain the streamed body so we can both record and return it.
            response.read()
            try:
                payload = response.json()
            except Exception:
                payload = None
            recorded.append({
                "method": request.method,
                "url": str(request.url),
                "host": request.url.host,
                "path": request.url.path,
                "params": dict(request.url.params),
                "status": response.status_code,
                "json": payload,
                "text": response.text if payload is None else None,
            })
            return response

    return _Recorder()


@click.command()
@click.argument("pdf_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("case_name")
@click.option("--overwrite", is_flag=True, help="Replace an existing case directory.")
@click.option("--no-s2", is_flag=True, help="Skip the Semantic Scholar branch.")
def main(pdf_path: Path, case_name: str, overwrite: bool, no_s2: bool):
    out_dir = REGRESSION_ROOT / case_name
    if out_dir.exists() and not overwrite:
        click.echo(f"{out_dir} already exists; pass --overwrite to refresh", err=True)
        sys.exit(1)
    out_dir.mkdir(parents=True, exist_ok=True)

    click.echo(f"extracting candidates from {pdf_path}…", err=True)
    extracted = pdf_meta.extract(pdf_path.read_bytes())
    candidates = ResolverCandidates.from_extracted(extracted)

    extraction_payload = {
        "title_candidates": list(candidates.title_candidates),
        "doi_candidates": list(candidates.doi_candidates),
        "arxiv_candidates": list(candidates.arxiv_candidates),
        "first_page_text": candidates.first_page_text,
        "extracted": {
            "title": extracted.title,
            "authors": list(extracted.authors),
            "year": extracted.year,
            "doi": extracted.doi,
            "abstract": extracted.abstract,
        },
    }
    (out_dir / "extraction.json").write_text(
        json.dumps(extraction_payload, indent=2, ensure_ascii=False)
    )
    click.echo(
        f"  title_candidates: {len(candidates.title_candidates)}; "
        f"doi_candidates: {len(candidates.doi_candidates)}",
        err=True,
    )

    click.echo("running resolver against live APIs…", err=True)
    recorded: list[dict] = []
    http = httpx.Client(
        transport=_make_recording_transport(recorded),
        timeout=30,
        follow_redirects=True,
    )
    try:
        resolved = resolve(candidates, http=http, use_s2=not no_s2)
    finally:
        http.close()

    (out_dir / "responses.json").write_text(
        json.dumps(recorded, indent=2, ensure_ascii=False)
    )
    click.echo(f"  recorded {len(recorded)} HTTP response(s)", err=True)

    if resolved is not None:
        expected = {
            "matched": True,
            "source": resolved.source,
            "score": resolved.score,
            "title": resolved.title,
            "authors": list(resolved.authors),
            "year": resolved.year,
            "doi": resolved.doi,
            "journal": resolved.journal,
        }
    else:
        expected = {"matched": False}
    (out_dir / "expected.json").write_text(
        json.dumps(expected, indent=2, ensure_ascii=False)
    )

    notes_path = out_dir / "notes.md"
    if not notes_path.exists():
        notes_path.write_text(
            f"# {case_name}\n\n"
            f"Source PDF: `{pdf_path.name}` (kept locally; gitignored).\n\n"
            f"## What this case exercises\n\n"
            f"_Describe what went wrong before and which resolver branch "
            f"is expected to handle it. Update when the resolver changes._\n"
        )

    click.echo(
        f"matched={expected['matched']} source={expected.get('source')}",
        err=True,
    )
    click.echo(f"wrote case to {out_dir}", err=True)


if __name__ == "__main__":
    main()
