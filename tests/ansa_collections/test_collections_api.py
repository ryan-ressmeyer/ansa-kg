"""HTTP/Client tests for the collections plugin."""

from __future__ import annotations

import uuid

import pytest

from ansa_cli.client import ClientError
from ansa_plugin_sdk.testing import make_client


def _seed_paper(c, *, citekey="smith2020on", title="On Vision") -> dict:
    return c.add_node(
        type="paper",
        properties={"title": title, "citekey": citekey},
        provenance="test",
    )


# ---- CRUD --------------------------------------------------------------


def test_create_collection_minimal(graph_with_collections):
    c = make_client(graph_with_collections)
    out = c.create_collection(name="Thesis")
    assert out["type"] == "collection"
    assert out["properties"]["name"] == "Thesis"
    assert "description" not in out["properties"]


def test_create_collection_full(graph_with_collections):
    c = make_client(graph_with_collections)
    out = c.create_collection(
        name="V1 reading list", description="Papers on V1",
        status="active", kind="reading-list",
    )
    p = out["properties"]
    assert p["name"] == "V1 reading list"
    assert p["description"] == "Papers on V1"
    assert p["status"] == "active"
    assert p["kind"] == "reading-list"


def test_create_collection_missing_name_422(graph_with_collections):
    c = make_client(graph_with_collections)
    # Use add_node to bypass the Client signature (name is required client-side too).
    with pytest.raises(ClientError) as ei:
        c.add_node(type="collection", properties={}, provenance="test")
    assert ei.value.status == 422


def test_get_collection_includes_member_preview(graph_with_collections_and_papers):
    c = make_client(graph_with_collections_and_papers)
    coll = c.create_collection(name="x")
    p1 = _seed_paper(c, citekey="a2020", title="A")
    p2 = _seed_paper(c, citekey="b2021", title="B")
    c.add_collection_member(coll["id"], p1["id"], role="primary")
    c.add_collection_member(coll["id"], p2["id"])
    got = c.get_collection(coll["id"])
    assert got["member_count"] == 2
    assert got["member_types"] == {"paper": 2}
    assert len(got["member_preview"]) == 2


def test_get_collection_404(graph_with_collections):
    c = make_client(graph_with_collections)
    with pytest.raises(ClientError) as ei:
        c.get_collection(str(uuid.uuid4()))
    assert ei.value.status == 404


def test_update_collection_partial(graph_with_collections):
    c = make_client(graph_with_collections)
    coll = c.create_collection(name="orig", kind="project")
    out = c.update_collection(coll["id"], name="renamed")
    assert out["properties"]["name"] == "renamed"
    assert out["properties"]["kind"] == "project"
    out = c.update_collection(coll["id"], status="archived")
    assert out["properties"]["status"] == "archived"


def test_delete_collection_cascades_edges(graph_with_collections_and_papers):
    c = make_client(graph_with_collections_and_papers)
    coll = c.create_collection(name="x")
    p = _seed_paper(c)
    c.add_collection_member(coll["id"], p["id"])
    edges = c.list_edges(source=p["id"], type="in_collection")
    assert len(edges) == 1

    out = c.delete_collection(coll["id"])
    assert out["deleted"] is True
    with pytest.raises(ClientError) as ei:
        c.get_collection(coll["id"])
    assert ei.value.status == 404
    # FK cascade kills the edges
    assert c.list_edges(source=p["id"], type="in_collection") == []


# ---- list with kind/status filters ------------------------------------


def test_list_collections_filters(graph_with_collections):
    c = make_client(graph_with_collections)
    c.create_collection(name="t1", kind="theme", status="active")
    c.create_collection(name="t2", kind="theme", status="archived")
    c.create_collection(name="p1", kind="project", status="active")
    all_rows = c.list_collections()
    assert len(all_rows) == 3
    by_kind = c.list_collections(kind="theme")
    assert {r["properties"]["name"] for r in by_kind} == {"t1", "t2"}
    by_status = c.list_collections(status="active")
    assert {r["properties"]["name"] for r in by_status} == {"t1", "p1"}
    both = c.list_collections(kind="theme", status="active")
    assert {r["properties"]["name"] for r in both} == {"t1"}


def test_list_collections_member_count(graph_with_collections_and_papers):
    c = make_client(graph_with_collections_and_papers)
    coll = c.create_collection(name="x")
    p1 = _seed_paper(c, citekey="a2020")
    p2 = _seed_paper(c, citekey="b2021")
    c.add_collection_member(coll["id"], p1["id"])
    c.add_collection_member(coll["id"], p2["id"])
    rows = c.list_collections()
    assert rows[0]["member_count"] == 2


# ---- membership --------------------------------------------------------


def test_add_member_edge_properties_round_trip(graph_with_collections_and_papers):
    c = make_client(graph_with_collections_and_papers)
    coll = c.create_collection(name="x")
    p = _seed_paper(c)
    row = c.add_collection_member(
        coll["id"], p["id"],
        role="primary", relevance=0.9, notes="key reference",
    )
    assert row["edge_properties"] == {
        "role": "primary", "relevance": 0.9, "notes": "key reference",
    }
    # Listing reflects the same edge props.
    members = c.list_collection_members(coll["id"])
    assert members[0]["edge_properties"]["role"] == "primary"


def test_add_member_idempotent(graph_with_collections_and_papers):
    c = make_client(graph_with_collections_and_papers)
    coll = c.create_collection(name="x")
    p = _seed_paper(c)
    a = c.add_collection_member(coll["id"], p["id"], role="primary")
    b = c.add_collection_member(coll["id"], p["id"], role="secondary")
    # Same edge returned (role NOT overwritten — second call is a no-op).
    assert a["edge_id"] == b["edge_id"]
    assert b["edge_properties"]["role"] == "primary"
    members = c.list_collection_members(coll["id"])
    assert len(members) == 1


def test_add_member_404_bad_node(graph_with_collections):
    c = make_client(graph_with_collections)
    coll = c.create_collection(name="x")
    with pytest.raises(ClientError) as ei:
        c.add_collection_member(coll["id"], str(uuid.uuid4()))
    assert ei.value.status == 404


def test_add_member_400_invalid_uuid(graph_with_collections):
    c = make_client(graph_with_collections)
    coll = c.create_collection(name="x")
    with pytest.raises(ClientError) as ei:
        c.add_collection_member(coll["id"], "not-a-uuid")
    assert ei.value.status == 400


def test_add_member_self_400(graph_with_collections):
    c = make_client(graph_with_collections)
    coll = c.create_collection(name="x")
    with pytest.raises(ClientError) as ei:
        c.add_collection_member(coll["id"], coll["id"])
    assert ei.value.status == 400


def test_in_collection_rejects_non_collection_target(graph_with_collections_and_papers):
    c = make_client(graph_with_collections_and_papers)
    p1 = _seed_paper(c, citekey="a2020")
    p2 = _seed_paper(c, citekey="b2021")
    # Try to use a paper as a collection (target type constraint should fire).
    with pytest.raises(ClientError) as ei:
        c.add_edge(source=p1["id"], target=p2["id"], type="in_collection")
    # Validation raises somewhere in the 4xx range.
    assert ei.value.status in (400, 422)


def test_remove_member(graph_with_collections_and_papers):
    c = make_client(graph_with_collections_and_papers)
    coll = c.create_collection(name="x")
    p = _seed_paper(c)
    c.add_collection_member(coll["id"], p["id"])
    out = c.remove_collection_member(coll["id"], p["id"])
    assert out["deleted"] == 1
    assert c.list_collection_members(coll["id"]) == []


def test_remove_member_404(graph_with_collections_and_papers):
    c = make_client(graph_with_collections_and_papers)
    coll = c.create_collection(name="x")
    p = _seed_paper(c)
    with pytest.raises(ClientError) as ei:
        c.remove_collection_member(coll["id"], p["id"])
    assert ei.value.status == 404


def test_list_members_type_filter(graph_with_collections_and_notes):
    c = make_client(graph_with_collections_and_notes)
    coll = c.create_collection(name="x")
    note = c.create_note(title="n", body="b")
    untyped = c.add_node(
        type="widget", properties={"x": 1}, provenance="test",
    )
    c.add_collection_member(coll["id"], note["id"])
    c.add_collection_member(coll["id"], untyped["id"])
    notes = c.list_collection_members(coll["id"], type="note")
    assert len(notes) == 1
    assert notes[0]["type"] == "note"


# ---- /api/nodes/{id}/collections --------------------------------------


def test_list_collections_for_node(graph_with_collections_and_papers):
    c = make_client(graph_with_collections_and_papers)
    p = _seed_paper(c)
    c1 = c.create_collection(name="A")
    c2 = c.create_collection(name="B")
    c.add_collection_member(c1["id"], p["id"], role="primary")
    c.add_collection_member(c2["id"], p["id"])
    rows = c.list_collections_for(p["id"])
    assert {r["name"] for r in rows} == {"A", "B"}
    for r in rows:
        if r["name"] == "A":
            assert r["edge_properties"]["role"] == "primary"


def test_list_collections_for_node_404(graph_with_collections):
    c = make_client(graph_with_collections)
    with pytest.raises(ClientError) as ei:
        c.list_collections_for(str(uuid.uuid4()))
    assert ei.value.status == 404


# ---- FTS ---------------------------------------------------------------


def test_fts_indexes_name_and_description(graph_with_collections):
    c = make_client(graph_with_collections)
    c.create_collection(name="findme_xyz", description="needle inside")
    hits = c.search("findme_xyz")
    assert any(h["type"] == "collection" for h in hits)
    hits = c.search("needle")
    assert any(h["type"] == "collection" for h in hits)


def test_fts_updates_on_rename(graph_with_collections):
    c = make_client(graph_with_collections)
    coll = c.create_collection(name="original_alpha")
    assert any(h["node_id"] == coll["id"] for h in c.search("original_alpha"))
    c.update_collection(coll["id"], name="renamed_beta")
    assert not any(h["node_id"] == coll["id"] for h in c.search("original_alpha"))
    assert any(h["node_id"] == coll["id"] for h in c.search("renamed_beta"))


def test_fts_clears_on_delete(graph_with_collections):
    c = make_client(graph_with_collections)
    coll = c.create_collection(name="zzz_unique_collection")
    assert any(h["node_id"] == coll["id"] for h in c.search("zzz_unique_collection"))
    c.delete_collection(coll["id"])
    assert not any(h["node_id"] == coll["id"] for h in c.search("zzz_unique_collection"))


def test_fts_rebuild_includes_collections(graph_with_collections):
    c = make_client(graph_with_collections)
    coll = c.create_collection(name="rebuild_target")
    c.rebuild_fts()
    assert any(h["node_id"] == coll["id"] for h in c.search("rebuild_target"))


# ---- Phase E prep: note attached to a collection ----------------------


def test_note_can_attach_to_collection(graph_with_collections_and_notes):
    c = make_client(graph_with_collections_and_notes)
    coll = c.create_collection(name="theme: V1", kind="theme")
    note = c.create_note(
        title="theme summary", body="synthesis text", attach_to=coll["id"],
    )
    rows = c.list_notes_for(coll["id"])
    assert any(r["id"] == note["id"] for r in rows)


# ---- lean payloads -----------------------------------------------------


def _seed_heavy_paper(c, *, citekey="heavy2024big") -> dict:
    """A paper carrying the bulky properties that blow up an agent's context."""
    return c.add_node(
        type="paper",
        properties={
            "title": "Heavy Paper",
            "citekey": citekey,
            "year": 2024,
            "embedding": [0.1] * 768,
            "text": {"kind": "file_ref", "path": "papers/ocr/heavy2024big.txt"},
            "_raw": {"crossref": {"reference": [{"key": f"r{i}"} for i in range(200)]}},
        },
        provenance="test",
    )


def test_list_members_summary_strips_heavy_props(graph_with_collections_and_papers):
    """`summary=true` drops embedding/text/_raw — a 16-member collection is
    otherwise far too large to read in an agent context."""
    c = make_client(graph_with_collections_and_papers)
    coll = c.create_collection(name="theme")
    paper = _seed_heavy_paper(c)
    c.add_collection_member(coll["id"], node_id=paper["id"])

    rows = c.list_collection_members(coll["id"], summary=True)
    props = rows[0]["properties"]
    assert props["title"] == "Heavy Paper"
    assert props["year"] == 2024
    for dropped in ("embedding", "text", "_raw"):
        assert dropped not in props
    # Membership metadata still rides along.
    assert rows[0]["edge_id"]


def test_list_members_full_by_default_over_http(graph_with_collections_and_papers):
    """The wire default is unchanged so the web UI keeps working."""
    c = make_client(graph_with_collections_and_papers)
    coll = c.create_collection(name="theme")
    paper = _seed_heavy_paper(c)
    c.add_collection_member(coll["id"], node_id=paper["id"])

    rows = c.list_collection_members(coll["id"])
    assert "embedding" in rows[0]["properties"]


def test_list_members_fields_projects_properties(graph_with_collections_and_papers):
    c = make_client(graph_with_collections_and_papers)
    coll = c.create_collection(name="theme")
    paper = _seed_heavy_paper(c)
    c.add_collection_member(coll["id"], node_id=paper["id"])

    rows = c.list_collection_members(coll["id"], fields="citekey,title")
    assert set(rows[0]["properties"]) == {"citekey", "title"}
    assert rows[0]["edge_id"]
