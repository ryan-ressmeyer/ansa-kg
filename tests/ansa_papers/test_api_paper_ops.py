"""Tests for the new paper HTTP routes: extract, verify, rekey, enrich.

Covers single-id + bulk streaming forms via `Client.in_process(graph)`,
which exercises the ASGI sync-stream bridge in `_AsgiBackend`.
"""

from __future__ import annotations

import asyncio
from uuid import UUID

import httpx
import pytest

from ansa_api.app import create_app
from ansa_cli.client import Client, ClientError


@pytest.fixture(autouse=True)
def _stub_resolver(monkeypatch):
    """Verify routes call into metadata_resolver.resolve; the seeded papers
    here exist only to exercise the route plumbing, not the network. Stub
    it out so the bulk-verify tests don't take seconds each on a live
    Crossref round-trip."""
    from ansa_papers import metadata_resolver as mr
    monkeypatch.setattr(mr, "resolve", lambda *a, **k: None)


@pytest.fixture
def client(graph_with_papers):
    """In-process Client for the papers-plugin app."""
    c = Client.in_process(graph_with_papers)
    yield c
    c.close()


@pytest.fixture
def http(graph_with_papers):
    """Raw httpx client for tests that need multipart uploads or streaming."""
    app = create_app(graph=graph_with_papers)
    app.state.graph = graph_with_papers
    loop = asyncio.new_event_loop()
    transport = httpx.ASGITransport(app=app)
    raw = httpx.AsyncClient(transport=transport, base_url="http://ansa")

    class Sync:
        def post(self, path, **kwargs):
            return loop.run_until_complete(raw.post(path, **kwargs))

    yield Sync()
    loop.run_until_complete(raw.aclose())
    loop.close()


# ---- /papers/extract ----------------------------------------------------


def test_extract_route_returns_metadata(http):
    files = {"pdf": ("in.pdf", b"%PDF-1.4\nfake", "application/pdf")}
    r = http.post("/api/papers/extract", files=files)
    assert r.status_code == 200, r.text
    body = r.json()
    # Shape: ExtractedMeta fields (minus _raw).
    for key in (
        "title", "authors", "year", "doi", "abstract",
        "title_candidates", "doi_candidates", "arxiv_candidates",
    ):
        assert key in body


def test_extract_rejects_empty_pdf(http):
    files = {"pdf": ("empty.pdf", b"", "application/pdf")}
    r = http.post("/api/papers/extract", files=files)
    assert r.status_code == 400


def test_client_extract_pdf(client):
    out = client.extract_pdf(b"%PDF-1.4\nfake")
    assert "title_candidates" in out


# ---- /papers/{id}/verify ------------------------------------------------


def _seed_paper(graph, *, title: str = "Hello", year: int = 2024) -> str:
    node = graph.add_node(
        "paper",
        {"title": title, "year": year, "citekey": "anon2024hello"},
    )
    return str(node.id)


@pytest.mark.parametrize(
    "bogus_id",
    ["00000000-0000-0000-0000-000000000000", "not-a-uuid"],
    ids=["unknown-uuid", "malformed-id"],
)
def test_verify_404_on_invalid_id(client, bogus_id):
    with pytest.raises(ClientError) as exc:
        client.verify_paper(bogus_id)
    assert exc.value.status == 404


def test_verify_single_id_returns_summary_shape(client, graph_with_papers):
    pid = _seed_paper(graph_with_papers)
    # No PDF bytes, no candidates — should fail-no-candidates without
    # touching the network. Response shape mirrors the CLI's stdout
    # (single-row results list wrapped in the same total/matched/...
    # envelope as the bulk endpoint).
    out = client.verify_paper(pid, dry_run=True)
    assert out["total"] == 1
    assert out["dry_run"] is True
    row = out["results"][0]
    assert row["id"] == pid
    assert row["status"].startswith("failed") or row["status"].startswith("skipped")


# ---- /papers/verify (bulk streaming) ------------------------------------


def test_verify_bulk_streams_info_then_result(client, graph_with_papers):
    p1 = _seed_paper(graph_with_papers, title="A")
    p2 = _seed_paper(graph_with_papers, title="B")

    events = list(client.verify_papers(all=True, dry_run=True))
    info = [e for e in events if e["type"] == "info"]
    result = [e for e in events if e["type"] == "result"]
    assert len(info) == 2
    assert {e["id"] for e in info} == {p1, p2}
    assert all(e["total"] == 2 for e in info)
    assert len(result) == 1
    assert result[0]["total"] == 2
    assert len(result[0]["results"]) == 2
    assert result[0]["dry_run"] is True


def test_verify_bulk_ids_filter(client, graph_with_papers):
    _seed_paper(graph_with_papers, title="A")
    p2 = _seed_paper(graph_with_papers, title="B")

    events = list(client.verify_papers(ids=[p2], dry_run=True))
    info = [e for e in events if e["type"] == "info"]
    assert len(info) == 1
    assert info[0]["id"] == p2


def test_verify_bulk_ids_404s_on_bogus(client):
    with pytest.raises(ClientError) as exc:
        list(client.verify_papers(ids=["00000000-0000-0000-0000-000000000000"]))
    assert exc.value.status == 404


def test_verify_bulk_dry_run_does_not_mutate(client, graph_with_papers):
    pid = _seed_paper(graph_with_papers, title="Stable")
    before = graph_with_papers.get_node(UUID(pid)).properties

    list(client.verify_papers(all=True, dry_run=True))

    after = graph_with_papers.get_node(UUID(pid)).properties
    assert before == after


# ---- /papers/{id}/rekey -------------------------------------------------


def test_rekey_single_no_change(client, graph_with_papers):
    # paper with no first author → "anon"; no title → rekey can't compute.
    # Give it a title + an author so rekey produces a stable citekey.
    paper = graph_with_papers.add_node(
        "paper",
        {"title": "Some Title", "year": 2024, "citekey": "smith2024some"},
    )
    author = graph_with_papers.add_node("author", {"name": "Smith"})
    graph_with_papers.add_edge(
        source=paper.id, target=author.id, type="authored_by",
        properties={"position": 0},
    )

    out = client.rekey_paper(str(paper.id), dry_run=True)
    # Old citekey already matches make_citekey(Smith, 2024, "Some Title").
    # CLI-shape: changed=0, results=[].
    assert out["scanned"] == 1
    assert out["changed"] == 0
    assert out["results"] == []


def test_rekey_404_on_bogus_id(client):
    with pytest.raises(ClientError) as exc:
        client.rekey_paper("00000000-0000-0000-0000-000000000000")
    assert exc.value.status == 404


def test_rekey_bulk_streams_and_summarizes(client, graph_with_papers):
    p1 = graph_with_papers.add_node(
        "paper",
        {"title": "First", "year": 2024, "citekey": "WRONG-CITEKEY-1"},
    )
    a1 = graph_with_papers.add_node("author", {"name": "Alice"})
    graph_with_papers.add_edge(
        source=p1.id, target=a1.id, type="authored_by",
        properties={"position": 0},
    )

    events = list(client.rekey_papers(all=True, dry_run=True))
    info = [e for e in events if e["type"] == "info"]
    result = [e for e in events if e["type"] == "result"]
    # At least the one with the wrong citekey produces an info event.
    assert len(info) >= 1
    assert result[0]["dry_run"] is True
    assert result[0]["scanned"] >= 1


# ---- /papers/{id}/enrich ------------------------------------------------


def test_enrich_requires_at_least_one_kind(client, graph_with_papers):
    pid = _seed_paper(graph_with_papers)
    with pytest.raises(ClientError) as exc:
        client.enrich_paper(pid)
    assert exc.value.status == 400


def test_enrich_404_on_bogus_id(client):
    with pytest.raises(ClientError) as exc:
        client.enrich_paper(
            "00000000-0000-0000-0000-000000000000", refresh_text=True,
        )
    assert exc.value.status == 404


def test_enrich_single_refresh_text_no_pdf(client, graph_with_papers):
    pid = _seed_paper(graph_with_papers)  # no PDF
    out = client.enrich_paper(pid, refresh_text=True)
    # CLI-shape: per-kind list of trimmed rows.
    assert out["refresh_text"][0]["status"] == "skipped-no-pdf"
    assert out["refresh_text"][0]["id"] == pid


# ---- /papers/enrich (bulk streaming) ------------------------------------


def test_enrich_bulk_streams_info_per_kind(client, graph_with_papers):
    pid = _seed_paper(graph_with_papers)  # no PDF — refresh-text skips

    events = list(client.enrich_papers(
        ids=[pid], refresh_text=True,
    ))
    # iter_targets(kind="refresh-text") with paper_ids gets the single paper
    # back; refresh_text sees no PDF and skips.
    info = [e for e in events if e["type"] == "info"]
    result = [e for e in events if e["type"] == "result"]
    assert any(e["kind"] == "refresh_text" for e in info)
    assert len(result) == 1
    assert "refresh_text" in result[0]


def test_enrich_bulk_requires_selector(client):
    with pytest.raises(ClientError) as exc:
        list(client.enrich_papers(refresh_text=True))
    assert exc.value.status == 400


def test_enrich_bulk_requires_a_kind(client, graph_with_papers):
    pid = _seed_paper(graph_with_papers)
    with pytest.raises(ClientError) as exc:
        list(client.enrich_papers(ids=[pid]))
    assert exc.value.status == 400


# ---- /papers/{id}/metadata (edit) ---------------------------------------


def _seed_rich_paper(graph):
    """Paper carrying _raw/pdf/embedding so edits can prove they're preserved."""
    node = graph.add_node(
        "paper",
        {
            "title": "Original Title",
            "year": 2020,
            "journal": "Journal of Originals",
            "abstract": "Original abstract.",
            "citekey": "anon2020original",
            "doi": "10.1/orig",
            "_raw": {"crossref": {"sentinel": 1}},
            "pdf": {
                "kind": "file_ref",
                "path": "papers/pdfs/anon2020original.pdf",
                "content_hash": "deadbeef",
            },
            "embedding": [0.1, 0.2, 0.3],
            "embedding_model": "nomic-embed-text",
        },
    )
    return str(node.id)


def _authors_of(client, paper_id):
    """Return [(name, position, provenance)] sorted by position."""
    edges = client.list_edges(source=paper_id, type="authored_by")
    rows = []
    for e in edges:
        target = client.get_node(e["target"])
        rows.append((
            (target.get("properties") or {}).get("name"),
            (e.get("properties") or {}).get("position", 0),
            e.get("provenance"),
        ))
    rows.sort(key=lambda r: r[1])
    return rows


def test_set_metadata_merges_scalars_preserves_raw(client, graph_with_papers):
    pid = _seed_rich_paper(graph_with_papers)

    out = client.set_paper_metadata(pid, title="New Title", year=2021)

    assert out["properties"]["title"] == "New Title"
    assert out["properties"]["year"] == 2021
    # Untouched scalar fields stay.
    assert out["properties"]["journal"] == "Journal of Originals"
    assert out["properties"]["abstract"] == "Original abstract."
    # Identity / storage / enrichment fields must survive the merge.
    assert out["properties"]["citekey"] == "anon2020original"
    assert out["properties"]["doi"] == "10.1/orig"
    assert out["properties"]["_raw"] == {"crossref": {"sentinel": 1}}
    assert out["properties"]["pdf"]["content_hash"] == "deadbeef"
    assert out["properties"]["embedding"] == [0.1, 0.2, 0.3]


def test_set_metadata_partial_only_changes_given(client, graph_with_papers):
    pid = _seed_rich_paper(graph_with_papers)

    out = client.set_paper_metadata(pid, journal="New Journal")

    assert out["properties"]["journal"] == "New Journal"
    assert out["properties"]["title"] == "Original Title"
    assert out["properties"]["year"] == 2020


def test_set_metadata_rebuilds_authors_with_manual_provenance(
    client, graph_with_papers,
):
    pid = _seed_rich_paper(graph_with_papers)
    # Pre-existing author edge that should be replaced.
    old = graph_with_papers.add_node("author", {"name": "Old Author"})
    graph_with_papers.add_edge(
        source=UUID(pid), target=old.id, type="authored_by",
        properties={"position": 0},
    )

    out = client.set_paper_metadata(pid, authors=["Ada Lovelace", "Alan Turing"])

    rows = _authors_of(client, pid)
    assert [r[0] for r in rows] == ["Ada Lovelace", "Alan Turing"]
    assert [r[1] for r in rows] == [0, 1]
    # Hand edits stamp "manual" provenance, not "metadata-verify".
    assert all(r[2] == "manual" for r in rows)
    # Title etc. untouched when only authors are sent.
    assert out["properties"]["title"] == "Original Title"


def test_set_metadata_empty_authors_leaves_authors_alone(
    client, graph_with_papers,
):
    pid = _seed_rich_paper(graph_with_papers)
    keep = graph_with_papers.add_node("author", {"name": "Keep Me"})
    graph_with_papers.add_edge(
        source=UUID(pid), target=keep.id, type="authored_by",
        properties={"position": 0},
    )

    client.set_paper_metadata(pid, authors=[], title="Just A Title")

    rows = _authors_of(client, pid)
    assert [r[0] for r in rows] == ["Keep Me"]


def test_set_metadata_404_on_bogus_id(client):
    with pytest.raises(ClientError) as exc:
        client.set_paper_metadata(
            "00000000-0000-0000-0000-000000000000", title="x",
        )
    assert exc.value.status == 404


def test_set_metadata_clears_named_optional_fields(client, graph_with_papers):
    """`--clear journal --clear abstract` unsets those fields entirely."""
    pid = _seed_rich_paper(graph_with_papers)

    out = client.set_paper_metadata(pid, clear=["journal", "abstract"])

    assert "journal" not in out["properties"]
    assert "abstract" not in out["properties"]
    # Everything else survives.
    assert out["properties"]["title"] == "Original Title"
    assert out["properties"]["year"] == 2020
    assert out["properties"]["citekey"] == "anon2020original"


def test_set_metadata_clear_year(client, graph_with_papers):
    pid = _seed_rich_paper(graph_with_papers)
    out = client.set_paper_metadata(pid, clear=["year"])
    assert "year" not in out["properties"]


def test_set_metadata_refuses_to_clear_required_title(client, graph_with_papers):
    from ansa_cli.client import ClientError

    pid = _seed_rich_paper(graph_with_papers)
    with pytest.raises(ClientError) as exc:
        client.set_paper_metadata(pid, clear=["title"])
    assert exc.value.status == 400


def test_set_metadata_rejects_unknown_clear_field(client, graph_with_papers):
    from ansa_cli.client import ClientError

    pid = _seed_rich_paper(graph_with_papers)
    with pytest.raises(ClientError) as exc:
        client.set_paper_metadata(pid, clear=["citekey"])
    assert exc.value.status == 400


def test_set_metadata_clear_is_idempotent(client, graph_with_papers):
    pid = _seed_rich_paper(graph_with_papers)
    client.set_paper_metadata(pid, clear=["journal"])
    out = client.set_paper_metadata(pid, clear=["journal"])
    assert "journal" not in out["properties"]
