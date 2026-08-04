"""HTTP/Client tests for the notes plugin."""

from __future__ import annotations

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


def test_create_note_without_target(graph_with_notes):
    c = make_client(graph_with_notes)
    out = c.create_note(title="hello", body="# hi\n", tags=["x"])
    assert out["properties"]["title"] == "hello"
    assert out["properties"]["tags"] == ["x"]
    assert out["body"] == "# hi\n"
    # body file_ref stamped onto the node
    fr = out["properties"]["body"]
    assert fr["kind"] == "file_ref"
    assert fr["path"] == f"notes/notes/{out['id']}.md"
    # File exists on disk via storage API
    raw = c.get_file("notes", "notes", f"{out['id']}.md")
    assert raw == b"# hi\n"


def test_create_note_attached_to_target(graph_with_notes_and_papers):
    c = make_client(graph_with_notes_and_papers)
    paper = _seed_paper(c)
    note = c.create_note(title="t", body="b", attach_to=paper["id"])
    edges = c.list_edges(source=note["id"], target=paper["id"], type="note_of")
    assert len(edges) == 1


def test_create_note_404_bad_target(graph_with_notes_and_papers):
    c = make_client(graph_with_notes_and_papers)
    import uuid
    with pytest.raises(ClientError) as ei:
        c.create_note(title="t", body="b", attach_to=str(uuid.uuid4()))
    assert ei.value.status == 404


def test_create_note_400_invalid_target(graph_with_notes):
    c = make_client(graph_with_notes)
    with pytest.raises(ClientError) as ei:
        c.create_note(title="t", body="b", attach_to="not-a-uuid")
    assert ei.value.status == 400


def test_get_note(graph_with_notes):
    c = make_client(graph_with_notes)
    created = c.create_note(title="hello", body="x")
    got = c.get_note(created["id"])
    assert got["id"] == created["id"]
    assert got["body"] == "x"


def test_get_note_404(graph_with_notes):
    c = make_client(graph_with_notes)
    import uuid
    with pytest.raises(ClientError) as ei:
        c.get_note(str(uuid.uuid4()))
    assert ei.value.status == 404


def test_update_note_partial(graph_with_notes):
    c = make_client(graph_with_notes)
    n = c.create_note(title="a", body="b", tags=["x"])
    # title only
    out = c.update_note(n["id"], title="A")
    assert out["properties"]["title"] == "A"
    assert out["properties"]["tags"] == ["x"]
    assert out["body"] == "b"
    # body only
    out = c.update_note(n["id"], body="bb")
    assert out["body"] == "bb"
    assert out["properties"]["title"] == "A"
    # tags only (replace)
    out = c.update_note(n["id"], tags=["y", "z"])
    assert out["properties"]["tags"] == ["y", "z"]


def test_update_note_404(graph_with_notes):
    c = make_client(graph_with_notes)
    import uuid
    with pytest.raises(ClientError) as ei:
        c.update_note(str(uuid.uuid4()), title="x")
    assert ei.value.status == 404


def test_delete_note_removes_node_file_edges(graph_with_notes_and_papers):
    c = make_client(graph_with_notes_and_papers)
    paper = _seed_paper(c)
    n = c.create_note(title="t", body="b", attach_to=paper["id"])
    assert c.head_file("notes", "notes", f"{n['id']}.md") is not None

    out = c.delete_note(n["id"])
    assert out["deleted"] is True

    # Node gone
    with pytest.raises(ClientError) as ei:
        c.get_note(n["id"])
    assert ei.value.status == 404
    # File gone
    assert c.head_file("notes", "notes", f"{n['id']}.md") is None
    # Edges cascade-deleted by the node delete
    edges = c.list_edges(source=n["id"], type="note_of")
    assert edges == []


# ---- /api/nodes/{id}/notes ---------------------------------------------


def test_list_notes_for_node(graph_with_notes_and_papers):
    c = make_client(graph_with_notes_and_papers)
    paper = _seed_paper(c)
    n1 = c.create_note(title="one", body="first body", attach_to=paper["id"])
    n2 = c.create_note(title="two", body="second body", attach_to=paper["id"])
    # Unattached note shouldn't show up
    c.create_note(title="orphan", body="no parent")

    rows = c.list_notes_for(paper["id"])
    ids = {r["id"] for r in rows}
    assert ids == {n1["id"], n2["id"]}
    for r in rows:
        assert r["title"] in ("one", "two")
        assert r["body_preview"] in ("first body", "second body")


def test_list_notes_for_node_empty(graph_with_notes_and_papers):
    c = make_client(graph_with_notes_and_papers)
    paper = _seed_paper(c)
    assert c.list_notes_for(paper["id"]) == []


def test_list_notes_for_node_404(graph_with_notes):
    c = make_client(graph_with_notes)
    import uuid
    with pytest.raises(ClientError) as ei:
        c.list_notes_for(str(uuid.uuid4()))
    assert ei.value.status == 404


# ---- FTS ---------------------------------------------------------------


def test_fts_indexes_title_and_body(graph_with_notes):
    c = make_client(graph_with_notes)
    c.create_note(title="findme heading", body="needle word in the body")
    # Title hit
    hits = c.search("findme")
    assert any(h["type"] == "note" for h in hits)
    # Body hit (indexed as the abstract column)
    hits = c.search("needle")
    assert any(h["type"] == "note" for h in hits)


def test_fts_updates_on_body_change(graph_with_notes):
    c = make_client(graph_with_notes)
    n = c.create_note(title="t", body="original_word here")
    assert any(h["type"] == "note" for h in c.search("original_word"))
    c.update_note(n["id"], body="replacement_word here")
    assert not any(h["node_id"] == n["id"] for h in c.search("original_word"))
    assert any(h["node_id"] == n["id"] for h in c.search("replacement_word"))


def test_fts_clears_on_delete(graph_with_notes):
    c = make_client(graph_with_notes)
    n = c.create_note(title="t", body="unique_zzz word")
    assert any(h["node_id"] == n["id"] for h in c.search("unique_zzz"))
    c.delete_note(n["id"])
    assert not any(h["node_id"] == n["id"] for h in c.search("unique_zzz"))


def test_fts_rebuild_includes_notes(graph_with_notes):
    c = make_client(graph_with_notes)
    n = c.create_note(title="t", body="rebuild_token")
    c.rebuild_fts()
    assert any(h["node_id"] == n["id"] for h in c.search("rebuild_token"))


def test_notes_for_node_rows_nest_under_properties(graph_with_notes):
    """Every other node response nests under `properties`; this listing was
    flat, which broke scripts written against the other shapes."""
    from ansa_plugin_sdk.testing import make_client

    c = make_client(graph_with_notes)
    target = c.add_node(type="note", properties={"title": "target"})
    c.create_note(title="Attached", body="b", tags=["t"], attach_to=target["id"])

    rows = c.list_notes_for(target["id"])
    assert rows
    row = rows[0]
    assert row["properties"]["title"] == "Attached"
    assert row["properties"]["tags"] == ["t"]
    # Existing flat keys stay for back-compat.
    assert row["title"] == "Attached"
    assert row["id"]
    c.close()
