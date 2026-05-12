"""HTTP + Client + auto-import tests for citation extraction (Phase F)."""

from __future__ import annotations

import pytest

from ansa_cli.client import Client


@pytest.fixture
def client(graph_with_papers):
    c = Client.in_process(graph_with_papers)
    yield c
    c.close()


def _seed(client, *, doi, references=None, title="T"):
    props = {"title": title, "year": 2020, "doi": doi}
    if references is not None:
        props["_raw"] = {"crossref": {"reference": references}}
    return client.add_node(type="paper", properties=props, provenance="manual")["id"]


def test_single_extract_route_shape(client):
    target = _seed(client, doi="10.1/known")
    src = _seed(client, doi="10.9/src", references=[
        {"DOI": "10.1/known"}, {"DOI": "10.1/unknown"},
    ])
    out = client.extract_cites(src)
    assert out["paper_id"] == src
    assert out["edges_added"] == 1
    assert out["candidates_added"] == 1
    assert out["references_with_doi"] == 2
    assert out["references_without_doi"] == 0


def test_bulk_extract_streams_info_then_result(client):
    target = _seed(client, doi="10.1/k")
    src = _seed(client, doi="10.9/s", references=[{"DOI": "10.1/k"}])

    events = list(client.extract_cites_bulk(all=True))
    info = [e for e in events if e["type"] == "info"]
    result = [e for e in events if e["type"] == "result"]

    assert len(result) == 1
    assert result[0]["edges_added"] >= 1
    # Two papers in the graph; both processed.
    assert result[0]["total"] == 2
    assert len(info) == 2


def test_bulk_extract_ids_filter(client):
    a = _seed(client, doi="10.1/a")
    b = _seed(client, doi="10.1/b", references=[{"DOI": "10.1/a"}])
    events = list(client.extract_cites_bulk(ids=[b]))
    result = next(e for e in events if e["type"] == "result")
    assert result["total"] == 1
    assert result["edges_added"] == 1


def test_reconcile_route(client):
    src = _seed(client, doi="10.9/src", references=[{"DOI": "10.1/late"}])
    out_extract = client.extract_cites(src)
    assert out_extract["candidates_added"] == 1

    _seed(client, doi="10.1/late", title="Late")
    # The auto-import hook is disabled in tests, so reconcile is needed.
    events = list(client.reconcile_cites())
    result = next(e for e in events if e["type"] == "result")
    assert result["resolved"] == 1
    assert result["remaining"] == 0


def test_auto_cites_on_import_when_enabled(monkeypatch, client, tmp_path):
    """ANSA_AUTO_CITES=1 → bibtex import should auto-reconcile candidates."""
    monkeypatch.setenv("ANSA_AUTO_CITES", "1")

    # Plant a source paper that cites a DOI not yet in the graph.
    src = _seed(client, doi="10.9/src", references=[{"DOI": "10.1/latebib"}])
    client.extract_cites(src)
    assert len(client.query({"type": "cite_candidate"})) == 1

    # Importing a paper with the matching DOI should trigger the auto-cites
    # hook (which calls reconcile_candidates_for_paper) and convert the
    # candidate into a real `cites` edge.
    bib = tmp_path / "late.bib"
    bib.write_text(
        "@article{late2020,\n"
        "  title = {Late Paper},\n"
        "  author = {Roe, John},\n"
        "  year = {2020},\n"
        "  doi = {10.1/latebib},\n"
        "}\n",
        encoding="utf-8",
    )
    from ansa_papers.importers import import_bibtex

    summary = import_bibtex(client, bib)
    assert summary.papers_added == 1

    assert client.query({"type": "cite_candidate"}) == []
    edges = client.list_edges(source=src, type="cites")
    assert len(edges) == 1
