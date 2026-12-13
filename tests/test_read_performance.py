from __future__ import annotations

import json
import re

import pytest
from ansa_api import create_app
from ansa_collections import plugin as collections_plugin
from fastapi.testclient import TestClient
from sqlalchemy import event

RAW_NODE_PROPS = re.compile(r"(?:select |, )nodes\.properties(?: as \w+)?(?:,| from )")


@pytest.fixture
def read_api(graph_with_plugin):
    graph = graph_with_plugin(collections_plugin, name="collections")
    statements = []

    def record(_conn, _cursor, sql, params, _context, _many):
        statements.append((" ".join(sql.lower().split()), params))

    with TestClient(create_app(graph)) as http:
        event.listen(graph.repo.engine, "before_cursor_execute", record)
        try:
            yield graph, http, statements
        finally:
            event.remove(graph.repo.engine, "before_cursor_execute", record)


@pytest.mark.parametrize("endpoint", ["node", "list", "query", "neighbors", "members"])
@pytest.mark.parametrize("explicit", [True, False], ids=["fields", "summary"])
def test_api_projection_preserves_json_without_selecting_full_properties(
    read_api,
    endpoint,
    explicit,
):
    graph, http, statements = read_api
    retained = {
        'quoted".key[0]\\': 2**90,
        "nul\0key": 'literal "quotes" and \\ escapes\0',
        "é💙": False,
        "nullable": None,
        "nested": {"list": [True, None, {"inner": []}], "empty": {}},
        "wide": 2**90,
    }
    heavy = {"_raw": {"refs": [None, True]}, "text": "x" * 4096, "embedding": [1.0]}
    node = graph.add_node("widget", retained | heavy)
    anchor = graph.add_node("collection", {"name": "C", "text": "x" * 4096})
    edge = graph.add_edge(node.id, anchor.id, "in_collection", {"role": "primary"})
    statements.clear()

    params = {"summary": "true"}
    expected = retained.copy()
    if explicit:
        params["fields"] = ",".join([*retained, "_raw", "absent", "$.nested.list"])
        expected["_raw"] = heavy["_raw"]
    if endpoint == "node":
        row = http.get(f"/api/nodes/{node.id}", params=params).json()
    elif endpoint == "list":
        (row,) = http.get("/api/nodes", params=params | {"type": "widget"}).json()
    elif endpoint == "query":
        (row,) = http.post("/api/query", params=params, json={"type": "widget"}).json()
    elif endpoint == "neighbors":
        (pair,) = http.get(f"/api/nodes/{anchor.id}/neighbors", params=params).json()
        assert pair["edge"]["properties"] == edge.properties
        row = pair["node"]
    else:
        params["type"] = "widget"
        (row,) = http.get(f"/api/collections/{anchor.id}/members", params=params).json()
        assert row["edge_properties"] == edge.properties
        assert any(
            "nodes.type =" in sql and "widget" in bindings
            for sql, bindings in statements
        )
    assert row["id"] == str(node.id)
    # JSON comparison distinguishes bool from 0/1 (unlike Python equality).
    assert json.dumps(row["properties"], sort_keys=True) == json.dumps(
        expected, sort_keys=True
    )
    assert all(not RAW_NODE_PROPS.search(sql) for sql, _ in statements)


def test_collection_list_groups_member_counts_in_a_single_query(read_api):
    graph, http, statements = read_api
    populated = graph.add_node("collection", {"name": "Populated", "kind": "theme"})
    empty = graph.add_node("collection", {"name": "Empty", "kind": "theme"})
    graph.add_node("collection", {"name": "Different", "kind": "project"})
    member = graph.add_node("widget", {"text": "large"})
    graph.add_edge(member.id, populated.id, "in_collection")
    graph.add_edge(member.id, populated.id, "in_collection")
    graph.add_edge(member.id, empty.id, "related")
    statements.clear()

    rows = http.get("/api/collections", params={"kind": "theme"}).json()
    assert [(r["id"], r["member_count"]) for r in rows] == [
        (str(populated.id), 2),
        (str(empty.id), 0),
    ]
    assert len(statements) == 1
    assert "group by" in statements[0][0]


def test_collection_detail_limits_preview_in_sql_without_limiting_counts(read_api):
    graph, http, statements = read_api
    coll = graph.add_node("collection", {"name": "C"})
    path = f"/api/collections/{coll.id}"
    for i in range(24):
        member = graph.add_node(
            "widget" if i < 23 else "other",
            {"title": str(i), "text": "heavy"},
        )
        graph.add_edge(member.id, coll.id, "in_collection", {"role": "primary"})
    statements.clear()

    lean = http.get(path, params={"summary": "true"}).json()
    assert lean["member_types"] == {"widget": 23, "other": 1}
    assert lean["member_count"] == 24
    assert len(lean["member_preview"]) == 20
    assert all("text" not in row["properties"] for row in lean["member_preview"])
    assert all(
        row["edge_properties"] == {"role": "primary"} for row in lean["member_preview"]
    )
    assert any("group by" in sql for sql, _ in statements)
    assert any("limit" in sql and 20 in bindings for sql, bindings in statements)
    assert all(
        not RAW_NODE_PROPS.search(sql) for sql, _ in statements if "join nodes" in sql
    )
    full = http.get(path).json()
    assert all(row["properties"]["text"] == "heavy" for row in full["member_preview"])
    fields = http.get(path, params={"summary": True, "fields": "text"}).json()
    assert all(
        row["properties"] == {"text": "heavy"} for row in fields["member_preview"]
    )


def test_collection_membership_checks_select_only_matching_edges(read_api):
    graph, http, statements = read_api
    coll = graph.add_node("collection", {"name": "C"})
    member = graph.add_node("widget", {"text": "keep in response"})
    other = graph.add_node("widget", {"text": "do not load"})
    first = graph.add_edge(member.id, coll.id, "in_collection", {"role": "primary"})
    graph.add_edge(member.id, coll.id, "in_collection")
    graph.add_edge(other.id, coll.id, "in_collection")
    path = f"/api/collections/{coll.id}/members"
    statements.clear()

    existing = http.post(
        path, json={"node_id": str(member.id), "role": "ignored"}
    ).json()
    assert existing["edge_id"] == str(first.id)
    assert existing["edge_properties"] == {"role": "primary"}
    assert existing["properties"] == member.properties
    removed = http.delete(f"{path}/{member.id}").json()
    assert removed["deleted"] == 2
    assert not any("join nodes" in sql for sql, _ in statements)
    assert (
        sum(
            "where edges.source_id =" in sql and "edges.target_id =" in sql
            for sql, _ in statements
        )
        == 2
    )
    assert [r["id"] for r in http.get(path).json()] == [str(other.id)]


def test_fts_status_counts_indexable_rows_without_loading_nodes(read_api):
    graph, http, statements = read_api
    graph.add_node("paper", {"title": "P", "text": "heavy"})
    graph.add_node("collection", {"name": "C"})
    graph.add_node("widget", {"title": "not indexed"})
    statements.clear()

    assert http.get("/api/fts/status").json() == {
        "enabled": True,
        "indexed": 2,
        "indexable": 2,
        "stale": False,
    }
    assert len(statements) == 2
    assert all("count(" in sql and "properties" not in sql for sql, _ in statements)


def test_similarity_returns_stable_top_k_with_display_metadata(read_api):
    graph, http, _ = read_api
    anchor = graph.add_node("widget", {"embedding": [1.0, 0.0], "text": "heavy"})
    for vec in (None, [], [1.0], [0.0, 0.0], [-1.0, 0.0]):
        graph.add_node("widget", {"embedding": vec})
    graph.add_node("other", {"embedding": [1.0, 0.0]})
    tied_first = graph.add_node("widget", {"title": "First", "embedding": [1.0, 1.0]})
    graph.add_node("widget", {"title": "Second", "embedding": [2.0, 2.0]})
    exact = graph.add_node(
        "widget",
        {
            "title": "Exact match",
            "citekey": "exact",
            "year": 2026,
            "embedding": [3.0, 0.0],
            "_raw": {"heavy": True},
        },
    )
    r = http.post("/api/similar", json={"node_id": str(anchor.id), "limit": 2})
    assert r.status_code == 200
    hits = r.json()
    assert [h["id"] for h in hits] == [str(exact.id), str(tied_first.id)]
    assert [h["id"] for h in hits] == [h["node_id"] for h in hits]
    assert [h["score"] for h in hits] == pytest.approx([1.0, 2**-0.5])
    assert (hits[0].get("title"), hits[0].get("citekey"), hits[0].get("year")) == (
        "Exact match",
        "exact",
        2026,
    )
    assert (hits[1].get("title"), hits[1]["citekey"], hits[1]["year"]) == (
        "First",
        None,
        None,
    )


def test_similarity_generic_hit_ignores_non_display_metadata(read_api):
    graph, http, _ = read_api
    anchor = graph.add_node("widget", {"embedding": [1.0]})
    graph.add_node(
        "other",
        {
            "embedding": [1.0],
            "title": {"label": "custom"},
            "citekey": [],
            "year": {},
        },
    )

    r = http.post("/api/similar", json={"node_id": str(anchor.id), "type": "other"})
    assert r.status_code == 200
    (hit,) = r.json()
    assert (hit["type"], hit.get("title"), hit.get("citekey"), hit.get("year")) == (
        "other",
        None,
        None,
        None,
    )
    assert {"title", "citekey", "year"} <= hit.keys()


def test_similarity_projects_vectors_and_reads_anchor_once(read_api):
    graph, http, statements = read_api
    anchor = graph.add_node("widget", {"embedding": [1.0], "text": "x" * 4096})
    graph.add_node("widget", {"embedding": [1.0], "text": "x" * 4096})
    statements.clear()

    r = http.post("/api/similar", json={"node_id": str(anchor.id), "limit": 1})
    assert r.status_code == 200
    assert len(r.json()) == 1
    assert len(statements) == 2
    assert all(not RAW_NODE_PROPS.search(sql) for sql, _ in statements)
    assert any("json_type(" in sql and "nodes.id !=" in sql for sql, _ in statements)
    # The four known fields must not require a virtual table scan per candidate.
    assert all("json_each" not in sql for sql, _ in statements if "nodes.id !=" in sql)


def test_similarity_zero_norm_stops_after_anchor_read(read_api):
    graph, http, statements = read_api
    anchor = graph.add_node("widget", {"embedding": [0.0]})
    statements.clear()

    r = http.post("/api/similar", json={"node_id": str(anchor.id)})
    assert r.status_code == 200
    assert r.json() == []
    assert len(statements) == 1
