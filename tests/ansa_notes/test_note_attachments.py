"""Tests for note image/media attachments (POST /api/notes/{id}/attachments).

Media bytes live under the notes plugin's `attachments` storage root and are
served inline via the generic `/api/storage/...` route. They must be tracked as
owned files so storage GC never reaps an image a note still embeds.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from ansa_api.app import create_app

PNG = b"\x89PNG\r\n\x1a\nfake-image-bytes"


@pytest.fixture
def http(graph_with_notes):
    app = create_app(graph=graph_with_notes)
    app.state.graph = graph_with_notes
    loop = asyncio.new_event_loop()
    transport = httpx.ASGITransport(app=app)
    client = httpx.AsyncClient(transport=transport, base_url="http://ansa")

    class Sync:
        def post(self, path, **kwargs):
            return loop.run_until_complete(client.post(path, **kwargs))

        def get(self, path, **kwargs):
            return loop.run_until_complete(client.get(path, **kwargs))

        def delete(self, path, **kwargs):
            return loop.run_until_complete(client.delete(path, **kwargs))

    yield Sync()
    loop.run_until_complete(client.aclose())
    loop.close()


def _make_note(http, body="# n\n") -> str:
    r = http.post("/api/notes", json={"title": "n", "body": body})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_upload_stores_and_serves_inline(http):
    note_id = _make_note(http)
    r = http.post(
        f"/api/notes/{note_id}/attachments",
        files={"file": ("fig1.png", PNG, "image/png")},
    )
    assert r.status_code == 201, r.text
    out = r.json()
    # A URL the note body can embed with ![alt](url).
    assert out["url"] == f"/api/storage/notes/attachments/{note_id}/fig1.png"

    # The bytes are served inline (no forced-download disposition) with an
    # image content-type.
    got = http.get(out["url"])
    assert got.status_code == 200, got.text
    assert got.content == PNG
    assert got.headers["content-type"].startswith("image/")
    assert "attachment" not in got.headers.get("content-disposition", "")


def test_uploaded_media_is_not_orphaned(http, graph_with_notes):
    note_id = _make_note(http)
    http.post(
        f"/api/notes/{note_id}/attachments",
        files={"file": ("fig1.png", PNG, "image/png")},
    )
    # GC must see the image as owned by the note.
    orphans = graph_with_notes.find_orphan_files()
    assert f"notes/attachments/{note_id}/fig1.png" not in orphans


def test_deleting_note_removes_its_media(http, graph_with_notes):
    note_id = _make_note(http)
    http.post(
        f"/api/notes/{note_id}/attachments",
        files={"file": ("fig1.png", PNG, "image/png")},
    )
    rel = f"notes/attachments/{note_id}/fig1.png"
    assert graph_with_notes.storage.resolve("notes", "attachments", f"{note_id}/fig1.png").exists()
    http.delete(f"/api/notes/{note_id}")
    assert not graph_with_notes.storage.resolve("notes", "attachments", f"{note_id}/fig1.png").exists()
