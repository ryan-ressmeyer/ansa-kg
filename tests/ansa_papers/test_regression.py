"""Regression tests for the metadata resolver.

Each case under ``tests/fixtures/regression/<name>/`` carries:

  - ``extraction.json``: the candidate set produced by ``pdf_meta.extract``.
  - ``responses.json``: every HTTP request/response captured during the
    original live run.
  - ``expected.json``: the resolver output the case is pinned to.

The test replays the recorded responses through ``httpx.MockTransport``
and asserts the resolver produces the same output. Cases are generated
by ``tools/capture_regression_case.py`` (run once per problem PDF;
re-run with ``--overwrite`` to refresh after a deliberate change).

The PDFs themselves live in ``tests/fixtures/papers/`` and are
gitignored — these JSON snapshots are the portable, copyright-safe
contract.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from ansa_papers import metadata_resolver as mr
from ansa_papers.metadata_resolver import ResolverCandidates, resolve


REGRESSION_ROOT = Path(__file__).parent.parent / "fixtures" / "regression"


def _case_dirs() -> list[Path]:
    if not REGRESSION_ROOT.exists():
        return []
    return sorted(p for p in REGRESSION_ROOT.iterdir() if p.is_dir())


@pytest.fixture(autouse=True)
def _no_s2_sleep(monkeypatch):
    monkeypatch.setattr(mr, "S2_MIN_INTERVAL", 0.0)
    monkeypatch.setattr(mr._s2_limiter, "min_interval", 0.0)
    monkeypatch.delenv("S2_API_KEY", raising=False)


def _replay_handler(responses: list[dict]):
    """Build an httpx handler that replays recorded responses in order.

    Match key is ``(method, host, path)`` plus a hint at request params so
    multiple Crossref title-search calls within one case stay distinct.
    """
    # Index by (method, host, path) → queue of responses (FIFO).
    from collections import defaultdict, deque
    queues: dict[tuple[str, str, str], deque] = defaultdict(deque)
    for r in responses:
        queues[(r["method"], r["host"], r["path"])].append(r)

    def handler(request: httpx.Request) -> httpx.Response:
        key = (request.method, request.url.host, request.url.path)
        q = queues.get(key)
        if not q:
            raise AssertionError(
                f"no recorded response for {request.method} {request.url}"
            )
        rec = q.popleft()
        if rec.get("json") is not None:
            return httpx.Response(rec["status"], json=rec["json"])
        return httpx.Response(rec["status"], text=rec.get("text") or "")

    return handler


@pytest.mark.parametrize(
    "case_dir",
    _case_dirs(),
    ids=lambda p: p.name,
)
def test_regression_case(case_dir: Path):
    extraction = json.loads((case_dir / "extraction.json").read_text())
    responses = json.loads((case_dir / "responses.json").read_text())
    expected = json.loads((case_dir / "expected.json").read_text())

    candidates = ResolverCandidates(
        title_candidates=extraction["title_candidates"],
        doi_candidates=extraction["doi_candidates"],
        arxiv_candidates=extraction.get("arxiv_candidates") or [],
        first_page_text=extraction.get("first_page_text") or "",
    )

    transport = httpx.MockTransport(_replay_handler(responses))
    with httpx.Client(transport=transport, timeout=5) as http:
        resolved = resolve(candidates, http=http)

    if not expected.get("matched"):
        assert resolved is None, (
            f"{case_dir.name}: expected no match, got {resolved}"
        )
        return

    assert resolved is not None, f"{case_dir.name}: resolver returned no match"
    assert resolved.source == expected["source"]
    assert resolved.title == expected["title"]
    assert resolved.doi == expected["doi"]
    assert resolved.year == expected["year"]
    assert list(resolved.authors) == list(expected["authors"])
