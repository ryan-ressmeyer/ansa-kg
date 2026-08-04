from __future__ import annotations

import httpx
import pytest

from ansa_plugin_sdk.testing import make_client


CROSSREF_MSG = {
    "DOI": "10.1037/h0037368",
    "type": "journal-article",
    "title": ["Saccadic suppression: A review and an analysis."],
    "container-title": ["Psychological Bulletin"],
    "issued": {"date-parts": [[1974]]},
    "author": [{"given": "Ethel", "family": "Matin"}],
    "abstract": "<jats:p>Classic review.</jats:p>",
}


def _crossref_http() -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/works/10.1037/h0037368"
        return httpx.Response(200, json={"message": CROSSREF_MSG})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_normalize_doi_accepts_doi_url():
    from ansa_papers.doi_override import normalize_doi

    assert normalize_doi("https://doi.org/10.1037/H0037368") == "10.1037/h0037368"


def test_set_paper_doi_fetches_crossref_preserves_storage_and_rebuilds_authors(graph_with_papers):
    from ansa_papers.doi_override import set_paper_doi

    client = make_client(graph_with_papers)
    paper = client.add_node(
        type="paper",
        properties={
            "title": "Saccadic Suppression",
            "citekey": "anon2020saccadic",
            "doi": "10.2307/j.ctvwh8dr6.50",
            "year": 2020,
            "metadata_source": "crossref-doi",
            "pdf": {"kind": "file_ref", "path": "papers/pdfs/anon2020saccadic.pdf"},
            "text": {"kind": "file_ref", "path": "papers/ocr/anon1974isc.txt"},
            "embedding": [0.1, 0.2],
            "_raw": {"pdf_meta": {"title_candidates": ["SACCADIC SUPPRESSION:"]}},
        },
    )
    old_author = client.add_node(type="author", properties={"name": "anon"})
    client.add_edge(source=paper["id"], target=old_author["id"], type="authored_by")

    http = _crossref_http()
    try:
        result = set_paper_doi(client, paper["id"], "https://doi.org/10.1037/H0037368", http=http)
    finally:
        http.close()
        client.close()

    assert result.status == "updated"
    assert result.old_doi == "10.2307/j.ctvwh8dr6.50"
    assert result.new_doi == "10.1037/h0037368"

    updated = graph_with_papers.get_node(paper["id"])
    assert updated.properties["doi"] == "10.1037/h0037368"
    assert updated.properties["title"] == "Saccadic suppression: A review and an analysis."
    assert updated.properties["year"] == 1974
    assert updated.properties["journal"] == "Psychological Bulletin"
    assert updated.properties["abstract"] == "Classic review."
    assert updated.properties["metadata_source"] == "doi-override-crossref"
    assert updated.properties["citekey"] == "anon2020saccadic"
    assert updated.properties["pdf"]["path"] == "papers/pdfs/anon2020saccadic.pdf"
    assert updated.properties["text"]["path"] == "papers/ocr/anon1974isc.txt"
    assert updated.properties["embedding"] == [0.1, 0.2]
    assert updated.properties["_raw"]["pdf_meta"] == {"title_candidates": ["SACCADIC SUPPRESSION:"]}
    assert updated.properties["_raw"]["crossref"] == CROSSREF_MSG

    authored = graph_with_papers.list_edges(source=paper["id"], type="authored_by")
    assert len(authored) == 1
    author = graph_with_papers.get_node(authored[0].target)
    assert author.properties["name"] == "Matin, Ethel"


def test_set_paper_doi_rejects_duplicate_doi(graph_with_papers):
    from ansa_papers.doi_override import DOIOverrideError, set_paper_doi

    client = make_client(graph_with_papers)
    existing = client.add_node(
        type="paper",
        properties={"title": "Existing", "doi": "10.1037/h0037368"},
    )
    target = client.add_node(type="paper", properties={"title": "Target"})

    with pytest.raises(DOIOverrideError, match=existing["id"]):
        set_paper_doi(client, target["id"], "10.1037/h0037368", fetch=False)

    client.close()


def test_clear_paper_doi_removes_doi_and_metadata_signals_preserving_rest(graph_with_papers):
    from ansa_papers.doi_override import clear_paper_doi

    client = make_client(graph_with_papers)
    paper = client.add_node(
        type="paper",
        properties={
            "title": "Fast and accurate spike sorting",
            "citekey": "pachitariu2016fast",
            "doi": "10.5040/bogus",
            "year": 2016,
            "metadata_source": "s2-match",
            "metadata_score": 100,
            "pdf": {"kind": "file_ref", "path": "papers/pdfs/pachitariu2016fast.pdf"},
            "_raw": {"pdf_meta": {"title_candidates": ["KiloSort"]}},
        },
    )
    author = client.add_node(type="author", properties={"name": "Pachitariu, M."})
    client.add_edge(source=paper["id"], target=author["id"], type="authored_by")

    try:
        result = clear_paper_doi(client, paper["id"])
    finally:
        client.close()

    assert result.status == "cleared"
    assert result.old_doi == "10.5040/bogus"
    assert result.new_doi is None
    assert result.source == "doi-cleared"

    updated = graph_with_papers.get_node(paper["id"]).properties
    assert "doi" not in updated
    assert "metadata_source" not in updated
    assert "metadata_score" not in updated
    assert updated["citekey"] == "pachitariu2016fast"
    assert updated["title"] == "Fast and accurate spike sorting"
    assert updated["year"] == 2016
    assert updated["pdf"]["path"] == "papers/pdfs/pachitariu2016fast.pdf"
    assert updated["_raw"]["pdf_meta"] == {"title_candidates": ["KiloSort"]}

    authored = graph_with_papers.list_edges(source=paper["id"], type="authored_by")
    assert len(authored) == 1


def test_clear_paper_doi_idempotent_when_no_doi(graph_with_papers):
    from ansa_papers.doi_override import clear_paper_doi

    client = make_client(graph_with_papers)
    paper = client.add_node(type="paper", properties={"title": "No DOI here"})
    try:
        result = clear_paper_doi(client, paper["id"])
    finally:
        client.close()

    assert result.status == "cleared"
    assert result.old_doi is None
    assert result.new_doi is None


def test_set_paper_doi_dry_run_does_not_write(graph_with_papers):
    from ansa_papers.doi_override import set_paper_doi

    client = make_client(graph_with_papers)
    paper = client.add_node(
        type="paper",
        properties={"title": "Saccadic Suppression", "doi": "10.2307/j.ctvwh8dr6.50"},
    )

    http = _crossref_http()
    try:
        result = set_paper_doi(
            client, paper["id"], "10.1037/h0037368", http=http, dry_run=True
        )
    finally:
        http.close()
        client.close()

    assert result.status == "dry-run"
    unchanged = graph_with_papers.get_node(paper["id"])
    assert unchanged.properties["doi"] == "10.2307/j.ctvwh8dr6.50"
    assert unchanged.properties["title"] == "Saccadic Suppression"


def test_set_paper_doi_records_user_provenance(graph_with_papers):
    """A hand-set DOI is authoritative — record that it came from the user."""
    from ansa_papers.doi_override import set_paper_doi

    client = make_client(graph_with_papers)
    paper = client.add_node(
        type="paper",
        properties={
            "title": "Saccadic Suppression",
            "citekey": "anon2020saccadic",
            "doi_source": "pdf-front-matter",
        },
    )
    with _crossref_http() as http:
        set_paper_doi(client, paper["id"], "10.1037/h0037368", http=http)
    props = graph_with_papers.get_node(paper["id"]).properties
    assert props["doi_source"] == "user"


def test_clear_paper_doi_drops_doi_source(graph_with_papers):
    from ansa_papers.doi_override import clear_paper_doi

    client = make_client(graph_with_papers)
    paper = client.add_node(
        type="paper",
        properties={
            "title": "Some Paper",
            "citekey": "anon2020some",
            "doi": "10.1234/abcd",
            "doi_source": "pdf-front-matter",
        },
    )
    clear_paper_doi(client, paper["id"])
    props = graph_with_papers.get_node(paper["id"]).properties
    assert "doi" not in props
    assert "doi_source" not in props
