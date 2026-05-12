"""Tests for the citation-graph extractor (Phase F).

Regression case `usrey-reid-1999` carries `cites_expected.json` listing
the `(ordinal, target_doi)` tuples the extractor should emit from that
paper's `_raw.crossref.reference[]`. The Crossref work record itself is
already on disk under `responses.json` (the captured title-search hit).

The materialize/reconcile tests build a minimal in-memory graph,
plant papers with synthetic DOIs, and walk the extractor end-to-end.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ansa_papers import citations
from ansa_papers.citations import (
    CITES_PROVENANCE,
    extract_tentative_cites,
    materialize_cites,
    reconcile_all_candidates,
    reconcile_candidates_for_paper,
)
from ansa_plugin_sdk.testing import make_client


REGRESSION_ROOT = Path(__file__).parent.parent / "fixtures" / "regression"


# ---- extractor (pure function) ----------------------------------------


def _load_usrey_crossref_work() -> dict:
    """Pull the Crossref work record out of the captured title-search hit."""
    responses = json.loads(
        (REGRESSION_ROOT / "usrey-reid-1999" / "responses.json").read_text()
    )
    # The captured response is a title-search /works call; first item is
    # the matched work, which carries `reference[]`.
    return responses[0]["json"]["message"]["items"][0]


def test_extract_tentative_cites_usrey_1999():
    work = _load_usrey_crossref_work()
    paper_props = {"_raw": {"crossref": work}}

    expected = json.loads(
        (REGRESSION_ROOT / "usrey-reid-1999" / "cites_expected.json").read_text()
    )

    tentative = extract_tentative_cites(paper_props)
    got = [{"ordinal": tc.ordinal, "target_doi": tc.target_doi} for tc in tentative]

    assert got == expected["tentative_cites"]

    with_doi, without_doi = citations.count_references(paper_props)
    assert with_doi == expected["references_with_doi"]
    assert without_doi == expected["references_without_doi"]


def test_extract_tentative_cites_no_crossref():
    assert extract_tentative_cites({}) == []
    assert extract_tentative_cites({"_raw": {}}) == []
    assert extract_tentative_cites({"_raw": {"crossref": {}}}) == []
    assert extract_tentative_cites({"_raw": {"crossref": {"reference": []}}}) == []


def test_extract_tentative_cites_lowercases_doi():
    paper_props = {
        "_raw": {
            "crossref": {
                "reference": [
                    {"DOI": "10.1038/FOO"},
                    {"DOI": " 10.1038/Bar "},
                    {"unstructured": "no doi here"},
                ]
            }
        }
    }
    out = extract_tentative_cites(paper_props)
    assert [tc.target_doi for tc in out] == ["10.1038/foo", "10.1038/bar"]
    assert [tc.ordinal for tc in out] == [1, 2]


# ---- materialize / reconcile (end-to-end) -----------------------------


def _make_paper(client, *, doi: str | None, title: str = "T", references: list[dict] | None = None) -> str:
    props = {"title": title, "year": 2020}
    if doi:
        props["doi"] = doi
    if references is not None:
        props["_raw"] = {"crossref": {"reference": references}}
    node = client.add_node(type="paper", properties=props, provenance="manual")
    return node["id"]


def test_materialize_cites_creates_edges_and_candidates(graph_with_papers):
    client = make_client(graph_with_papers)
    try:
        target_doi = "10.1234/known"
        target = _make_paper(client, doi=target_doi)
        source = _make_paper(
            client, doi="10.9999/src",
            references=[
                {"DOI": target_doi.upper()},   # matches target; lowercase normalised
                {"DOI": "10.1234/unknown"},   # → cite_candidate
                {"unstructured": "no doi"},   # dropped
            ],
        )

        res = materialize_cites(client, source)

        assert res.references_total == 3
        assert res.references_with_doi == 2
        assert res.references_without_doi == 1
        assert res.edges_added == 1
        assert res.candidates_added == 1

        cite_edges = client.list_edges(source=source, type="cites")
        assert len(cite_edges) == 1
        assert cite_edges[0]["target"] == target
        assert cite_edges[0]["provenance"] == CITES_PROVENANCE
        assert cite_edges[0]["properties"]["ordinal"] == 1

        candidates = client.query({"type": "cite_candidate"})
        assert len(candidates) == 1
        assert candidates[0]["properties"]["target_doi"] == "10.1234/unknown"
        assert candidates[0]["properties"]["ordinal"] == 2

        # pending_cite_of edge candidate → source
        pending = client.list_edges(target=source, type="pending_cite_of")
        assert len(pending) == 1
        assert pending[0]["source"] == candidates[0]["id"]
    finally:
        client.close()


def test_materialize_cites_idempotent(graph_with_papers):
    client = make_client(graph_with_papers)
    try:
        target = _make_paper(client, doi="10.1234/known")
        source = _make_paper(
            client, doi="10.9999/src",
            references=[
                {"DOI": "10.1234/known"},
                {"DOI": "10.1234/unknown"},
            ],
        )

        first = materialize_cites(client, source)
        assert first.edges_added == 1 and first.candidates_added == 1

        second = materialize_cites(client, source)
        assert second.edges_added == 0
        assert second.candidates_added == 0
        assert second.edges_skipped == 1
        assert second.candidates_skipped == 1

        # No duplicates created.
        assert len(client.list_edges(source=source, type="cites")) == 1
        assert len(client.query({"type": "cite_candidate"})) == 1
    finally:
        client.close()


def test_reconcile_candidate_when_target_lands(graph_with_papers):
    client = make_client(graph_with_papers)
    try:
        source = _make_paper(
            client, doi="10.9999/src",
            references=[{"DOI": "10.1234/late"}],
        )
        materialize_cites(client, source)
        assert len(client.query({"type": "cite_candidate"})) == 1
        assert len(client.list_edges(source=source, type="cites")) == 0

        # Now the cited paper enters the graph.
        target = _make_paper(client, doi="10.1234/late", title="Late Paper")
        resolved = reconcile_candidates_for_paper(client, target)
        assert resolved == 1

        # Candidate disappeared; real cites edge appeared.
        assert client.query({"type": "cite_candidate"}) == []
        edges = client.list_edges(source=source, type="cites")
        assert len(edges) == 1
        assert edges[0]["target"] == target
        assert edges[0]["properties"]["ordinal"] == 1
    finally:
        client.close()


def test_reconcile_all_candidates_groups_by_doi(graph_with_papers):
    client = make_client(graph_with_papers)
    try:
        # Two source papers both citing the same dangling DOI.
        s1 = _make_paper(
            client, doi="10.9999/s1",
            references=[{"DOI": "10.1234/late"}],
        )
        s2 = _make_paper(
            client, doi="10.9999/s2",
            references=[{"DOI": "10.1234/late"}],
        )
        materialize_cites(client, s1)
        materialize_cites(client, s2)
        assert len(client.query({"type": "cite_candidate"})) == 2

        _make_paper(client, doi="10.1234/late", title="Late")

        summary = reconcile_all_candidates(client)
        assert summary["resolved"] == 2
        assert summary["remaining"] == 0
        # Each source got a real cites edge.
        assert len(client.list_edges(source=s1, type="cites")) == 1
        assert len(client.list_edges(source=s2, type="cites")) == 1
    finally:
        client.close()
