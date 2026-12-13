from uuid import UUID

import pytest
from ansa_api.app import create_app
from fastapi.testclient import TestClient
from sqlalchemy import event


@pytest.fixture
def http(graph_with_papers):
    with TestClient(create_app(graph_with_papers)) as client:
        yield client


def test_get_paper_exact_identifiers_and_projection(http, graph_with_papers):
    paper = graph_with_papers.add_node(
        "paper",
        {
            "title": "Exact",
            "citekey": "Exact2024",
            "doi": "  HTTPS://DX.DOI.ORG/10.1234/Mixed(Suffix);.  ",
            "_raw": {"crossref": {}},
        },
    )
    paper_id = str(paper.id)

    for identifier in (
        "Exact2024",
        paper_id.upper(),
        "doi: 10.1234/mixed(suffix);.",
        "https://doi.org/10.1234/Mixed(Suffix);.",
    ):
        response = http.post("/api/papers/get", json={"identifiers": [identifier]})
        assert response.status_code == 200
        assert response.json() == http.get(f"/api/nodes/{paper_id}").json()

    assert (
        http.post("/api/papers/get", json={"identifiers": ["exact2024"]}).status_code
        == 404
    )
    assert (
        http.post(
            "/api/papers/get", json={"identifiers": ["10.1234/mixed(suffix"]}
        ).status_code
        == 404
    )
    response = http.post(
        "/api/papers/get?summary=true", json={"identifiers": [paper_id]}
    )
    assert "_raw" not in response.json()["properties"]
    response = http.post(
        "/api/papers/get?summary=true&fields=_raw,absent",
        json={"identifiers": [paper_id]},
    )
    assert response.json()["properties"] == {"_raw": {"crossref": {}}}


def test_get_papers_preserves_order_and_combines_matches_by_uuid(
    http, graph_with_papers
):
    graph = graph_with_papers
    first = graph.add_node(
        "paper", {"title": "A", "citekey": "10.1234/both", "doi": "10.1234/both"}
    )
    second = graph.add_node(
        "paper", {"title": "B", "citekey": "B", "doi": "DOI:10.1234/BOTH"}
    )
    outside = graph.add_node("other", {"citekey": "10.1234/both"})
    candidates = sorted([str(first.id), str(second.id)])
    ambiguous = http.post("/api/papers/get", json={"identifiers": ["10.1234/both"]})
    assert ambiguous.status_code == 409
    assert ambiguous.json()["detail"]["candidates"] == candidates

    response = http.post(
        "/api/papers/get",
        json={
            "identifiers": ["B", str(outside.id), "10.1234/both", str(first.id), "B"],
        },
    )
    assert response.status_code == 200
    b, missing, collision, a, repeated = response.json()
    assert b == repeated and b["id"] == str(second.id)
    assert a["id"] == str(first.id)
    assert (
        missing["status"] == 404
        and missing["identifier"] == str(outside.id)
        and missing["error"]
    )
    assert collision["status"] == 409 and collision["identifier"] == "10.1234/both"
    assert collision["error"] and collision["candidates"] == candidates

    graph.delete_node(second.id)
    response = http.post("/api/papers/get", json={"identifiers": ["10.1234/both"]})
    assert response.status_code == 200 and response.json()["id"] == str(first.id)


def test_projected_batch_avoids_reading_full_papers(http, graph_with_papers):
    paper = graph_with_papers.add_node(
        "paper", {"title": "A", "citekey": "Key", "doi": "10.1234/a", "_raw": {"x": "bulk"}}
    )
    statements = []

    @event.listens_for(graph_with_papers.repo.engine, "before_cursor_execute")
    def capture(_conn, _cursor, sql, *_):
        statements.append(sql)

    response = http.post(
        "/api/papers/get?fields=title", json={"identifiers": [str(paper.id), "Key", "10.1234/A"]},
    )
    assert [row["properties"] for row in response.json()] == [{"title": "A"}] * 3
    assert 1 <= len(statements) <= 3
    assert all("nodes.type, nodes.properties," not in sql for sql in statements)


def test_large_uuid_batch_probes_primary_key(http, graph_with_papers):
    paper = graph_with_papers.add_node("paper", {"title": "Exact"})
    identifiers = [str(paper.id)] + [str(UUID(int=i)) for i in range(499)]
    plans = []

    @event.listens_for(graph_with_papers.repo.engine, "before_cursor_execute")
    def explain_id_search(conn, cursor, statement, parameters, context, executemany):
        if "nodes.id IN" in statement:
            plans.extend(
                cursor.execute(f"EXPLAIN QUERY PLAN {statement}", parameters).fetchall()
            )

    response = http.post("/api/papers/get", json={"identifiers": identifiers})
    assert response.status_code == 200
    assert response.json()[0]["id"] == str(paper.id)
    assert any("(id=?)" in row[3] for row in plans), plans


@pytest.mark.parametrize("identifiers", [[], [""], ["a"] * 501])
def test_get_papers_rejects_invalid_batch(http, identifiers):
    assert (
        http.post("/api/papers/get", json={"identifiers": identifiers}).status_code
        == 422
    )
