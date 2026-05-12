"""Phase C2: paper attachments — CRUD, multipart upload, content streaming."""

from __future__ import annotations

import uuid

import pytest

from ansa_cli.client import ClientError
from ansa_plugin_sdk.testing import make_client


def _seed_paper(c, *, citekey: str = "smith2020on", title: str = "On Vision") -> dict:
    return c.add_node(
        type="paper",
        properties={"title": title, "citekey": citekey},
        provenance="test",
    )


# ---- create ------------------------------------------------------------


def test_create_attachment(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    out = c.create_attachment(
        p["id"],
        file_bytes=b"PDF-bytes",
        filename="supp.pdf",
        kind="supplementary-pdf",
        mime_type="application/pdf",
        title="Supplement S1",
    )
    assert out["filename"] == "supp.pdf"
    assert out["kind"] == "supplementary-pdf"
    assert out["mime_type"] == "application/pdf"
    assert out["title"] == "Supplement S1"
    assert out["size_bytes"] == 9
    assert out["paper_id"] == p["id"]
    # File on disk + edge to paper.
    raw = c.get_file("papers", "attachments", f"{p['id']}/supp.pdf")
    assert raw == b"PDF-bytes"
    edges = c.list_edges(source=out["id"], target=p["id"], type="attached_to")
    assert len(edges) == 1


def test_create_attachment_sanitizes_filename(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    out = c.create_attachment(
        p["id"],
        file_bytes=b"x",
        filename="../../etc/passwd",
        kind="other",
    )
    # Path components stripped → just the leaf name.
    assert "/" not in out["filename"]
    assert ".." not in out["filename"]
    assert out["filename"] == "passwd"


def test_create_attachment_collision_409(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    c.create_attachment(
        p["id"], file_bytes=b"a", filename="dup.bin", kind="other",
    )
    with pytest.raises(ClientError) as ei:
        c.create_attachment(
            p["id"], file_bytes=b"b", filename="dup.bin", kind="other",
        )
    assert ei.value.status == 409


def test_create_attachment_404_unknown_paper(graph_with_papers):
    c = make_client(graph_with_papers)
    with pytest.raises(ClientError) as ei:
        c.create_attachment(
            str(uuid.uuid4()), file_bytes=b"x", filename="a.bin", kind="other",
        )
    assert ei.value.status == 404


def test_create_attachment_empty_file_400(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    with pytest.raises(ClientError) as ei:
        c.create_attachment(
            p["id"], file_bytes=b"", filename="empty.bin", kind="other",
        )
    assert ei.value.status == 400


# ---- list / get --------------------------------------------------------


def test_list_attachments_for_paper(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    a = c.create_attachment(
        p["id"], file_bytes=b"x", filename="a.bin", kind="other",
    )
    b = c.create_attachment(
        p["id"], file_bytes=b"y", filename="b.bin", kind="dataset",
    )
    rows = c.list_attachments_for(p["id"])
    ids = {r["id"] for r in rows}
    assert ids == {a["id"], b["id"]}
    for r in rows:
        assert r["paper_id"] == p["id"]


def test_list_attachments_empty(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    assert c.list_attachments_for(p["id"]) == []


def test_get_attachment(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    a = c.create_attachment(
        p["id"], file_bytes=b"x", filename="a.bin", kind="other",
        description="seismic data",
    )
    got = c.get_attachment(a["id"])
    assert got["id"] == a["id"]
    assert got["paper_id"] == p["id"]
    assert got["description"] == "seismic data"


def test_get_attachment_404(graph_with_papers):
    c = make_client(graph_with_papers)
    with pytest.raises(ClientError) as ei:
        c.get_attachment(str(uuid.uuid4()))
    assert ei.value.status == 404


# ---- content streaming -------------------------------------------------


def test_get_attachment_content(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    payload = b"\x00\x01\x02binary blob"
    a = c.create_attachment(
        p["id"], file_bytes=payload, filename="data.bin", kind="dataset",
        mime_type="application/octet-stream",
    )
    raw = c.get_attachment_content(a["id"])
    assert raw == payload


def test_get_attachment_content_404(graph_with_papers):
    c = make_client(graph_with_papers)
    with pytest.raises(ClientError) as ei:
        c.get_attachment_content(str(uuid.uuid4()))
    assert ei.value.status == 404


# ---- update ------------------------------------------------------------


def test_update_attachment_metadata(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    a = c.create_attachment(
        p["id"], file_bytes=b"x", filename="a.bin", kind="other",
    )
    out = c.update_attachment(
        a["id"], title="new title", description="d", kind="dataset",
    )
    assert out["title"] == "new title"
    assert out["description"] == "d"
    assert out["kind"] == "dataset"


# ---- delete ------------------------------------------------------------


def test_delete_attachment_removes_node_file_edges(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    a = c.create_attachment(
        p["id"], file_bytes=b"x", filename="a.bin", kind="other",
    )
    assert c.head_file("papers", "attachments", f"{p['id']}/a.bin") is not None

    out = c.delete_attachment(a["id"])
    assert out["deleted"] is True

    with pytest.raises(ClientError) as ei:
        c.get_attachment(a["id"])
    assert ei.value.status == 404
    assert c.head_file("papers", "attachments", f"{p['id']}/a.bin") is None
    # Edge cascade-deleted by the node delete.
    edges = c.list_edges(source=a["id"], type="attached_to")
    assert edges == []


def test_delete_paper_cascades_attachment_edges(graph_with_papers):
    """When the paper is deleted, attached_to edges go with it."""
    c = make_client(graph_with_papers)
    p = _seed_paper(c)
    a = c.create_attachment(
        p["id"], file_bytes=b"x", filename="a.bin", kind="other",
    )
    c.delete_node(p["id"])
    # Edge gone (paper end deleted → edges cascade).
    assert c.list_edges(target=p["id"], type="attached_to") == []
    # Attachment node still exists (we don't reach across the edge to delete it).
    got = c.get_attachment(a["id"])
    assert got["id"] == a["id"]


# ---- edge constraint ---------------------------------------------------


def test_attached_to_rejects_non_paper_target(graph_with_papers):
    """The attached_to edge declares valid_target_types: [paper]."""
    c = make_client(graph_with_papers)
    # An author is in the papers plugin but isn't a valid target.
    author = c.add_node(
        type="author", properties={"name": "Doe"}, provenance="test",
    )
    p = _seed_paper(c)
    a = c.create_attachment(
        p["id"], file_bytes=b"x", filename="a.bin", kind="other",
    )
    with pytest.raises(ClientError) as ei:
        c.add_edge(
            source=a["id"], target=author["id"], type="attached_to",
            provenance="test",
        )
    # Graph layer raises validation error → API returns 422 or 400.
    assert ei.value.status in (400, 422)
