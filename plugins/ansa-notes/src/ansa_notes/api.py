"""HTTP routes for the notes plugin.

Mounted on the running FastAPI app via the `ansa_register_routes` hook.

Notes are UUID-keyed markdown files at `notes/<note-id>.md` under storage,
plus a `note` graph node carrying `title`, `tags`, and a `body` `file_ref`
pointing at the same file. Attachments to other nodes are represented by
`note_of` edges (note → target). The plugin's HTTP surface mirrors the
scratchpad pattern: bodies are read/overwritten as a whole string.
"""

from __future__ import annotations

import mimetypes
import re
from uuid import UUID

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from pydantic import BaseModel


class NoteCreate(BaseModel):
    title: str
    body: str = ""
    tags: list[str] | None = None
    attach_to: str | None = None
    provenance: str | None = None


class NoteUpdate(BaseModel):
    title: str | None = None
    body: str | None = None
    tags: list[str] | None = None


def _note_rel(note_id: str) -> str:
    """Path within the notes/notes/ storage root."""
    return f"{note_id}.md"


def _sanitize_filename(name: str) -> str:
    """Basename only, restricted to a safe charset. Guards path traversal."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base).lstrip(".")
    return base or "upload.bin"


def _media_rel(note_id: str, filename: str) -> str:
    """Path within the notes/attachments/ storage root."""
    return f"{note_id}/{filename}"


def _file_ref(note_id: str) -> dict:
    return {
        "kind": "file_ref",
        "path": f"notes/notes/{_note_rel(note_id)}",
        "managed_by_plugin": "notes",
    }


def _require_note(graph, note_id: str):
    try:
        uid = UUID(note_id)
    except ValueError:
        raise HTTPException(status_code=404, detail=f"note {note_id} not found")
    node = graph.get_node(uid)
    if node is None or node.type != "note":
        raise HTTPException(status_code=404, detail=f"note {note_id} not found")
    return node


def _read_body(graph, note_id: str) -> str:
    """Return the markdown body string, or '' if the file is missing."""
    rel = _note_rel(note_id)
    try:
        full = graph.storage.get("notes", "notes", rel)
    except Exception:
        return ""
    return full.read_text(encoding="utf-8")


def _serialize(graph, node) -> dict:
    """Node dict + resolved body string + mtime, parallel to scratchpad."""
    note_id = str(node.id)
    rel = _note_rel(note_id)
    body = ""
    mtime: float | None = None
    try:
        full = graph.storage.get("notes", "notes", rel)
    except Exception:
        full = None
    if full is not None:
        body = full.read_text(encoding="utf-8")
        mtime = full.stat().st_mtime
    return {
        "id": note_id,
        "type": node.type,
        "properties": dict(node.properties or {}),
        "provenance": node.provenance,
        "created_at": node.created_at.isoformat() if node.created_at else None,
        "updated_at": node.updated_at.isoformat() if node.updated_at else None,
        "body": body,
        "mtime": mtime,
    }


def register(app: FastAPI) -> None:
    @app.post("/api/notes", status_code=201)
    def notes_create(body: NoteCreate, request: Request):
        graph = request.app.state.graph

        # Validate attach_to up front (404 if missing) so we don't leave an
        # orphan note + storage file behind on a bad target.
        target_node = None
        if body.attach_to:
            try:
                tgt_uid = UUID(body.attach_to)
            except ValueError:
                raise HTTPException(
                    status_code=400,
                    detail=f"invalid attach_to: {body.attach_to!r}",
                )
            target_node = graph.get_node(tgt_uid)
            if target_node is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"attach_to target {body.attach_to} not found",
                )

        # Add node first so we know the id, then write the file, then
        # patch in the file_ref. Failure mid-flight leaves the node and
        # file as-is; caller may delete to clean up.
        from ansa_core.graph import GraphValidationError

        try:
            note = graph.add_node(
                "note",
                properties={
                    "title": body.title,
                    "tags": body.tags or [],
                },
                provenance=body.provenance or "manual",
            )
        except GraphValidationError as e:
            raise HTTPException(
                status_code=422, detail={"errors": e.result.errors},
            )

        note_id = str(note.id)
        graph.storage.put(
            "notes", "notes", _note_rel(note_id),
            (body.body or "").encode("utf-8"),
        )
        props = dict(note.properties or {})
        props["body"] = _file_ref(note_id)
        note.properties = props
        note = graph.update_node(note)

        if target_node is not None:
            graph.add_edge(
                source=note.id, target=target_node.id, type="note_of",
                provenance="manual",
            )

        return _serialize(graph, note)

    @app.get("/api/notes/{note_id}")
    def notes_get(note_id: str, request: Request):
        graph = request.app.state.graph
        node = _require_note(graph, note_id)
        return _serialize(graph, node)

    @app.put("/api/notes/{note_id}")
    def notes_update(note_id: str, body: NoteUpdate, request: Request):
        graph = request.app.state.graph
        node = _require_note(graph, note_id)
        props = dict(node.properties or {})
        changed = False
        if body.title is not None:
            props["title"] = body.title
            changed = True
        if body.tags is not None:
            props["tags"] = body.tags
            changed = True
        if body.body is not None:
            graph.storage.put(
                "notes", "notes", _note_rel(note_id),
                body.body.encode("utf-8"),
            )
            # Ensure the file_ref is stamped (idempotent).
            props["body"] = _file_ref(note_id)
            changed = True
        if changed:
            node.properties = props
            node = graph.update_node(node)
        return _serialize(graph, node)

    @app.post("/api/notes/{note_id}/attachments", status_code=201)
    def notes_upload_attachment(
        note_id: str, request: Request, file: UploadFile = File(...),
    ):
        """Upload an image/media file embedded by a note.

        Bytes land under the `notes/attachments/<note-id>/` storage root and are
        served inline via `/api/storage/...`. The ref is recorded in
        `properties.media` so the file is owned (GC-safe) and cleaned up when the
        note is deleted.
        """
        graph = request.app.state.graph
        node = _require_note(graph, note_id)

        data = file.file.read()
        if not data:
            raise HTTPException(status_code=400, detail="empty file upload")
        filename = _sanitize_filename(file.filename or "upload.bin")
        mime = file.content_type or (
            mimetypes.guess_type(filename)[0] or "application/octet-stream"
        )
        rel = _media_rel(note_id, filename)

        existing = graph.storage.resolve("notes", "attachments", rel)
        if existing.exists():
            raise HTTPException(
                status_code=409,
                detail=(
                    f"attachment {filename!r} already exists for note {note_id}; "
                    "delete it or rename your upload"
                ),
            )

        graph.storage.put("notes", "attachments", rel, data)

        storage_path = f"notes/attachments/{rel}"
        props = dict(node.properties or {})
        media = list(props.get("media") or [])
        media.append({
            "kind": "file_ref",
            "path": storage_path,
            "managed_by_plugin": "notes",
            "filename": filename,
            "mime_type": mime,
            "size_bytes": len(data),
        })
        props["media"] = media
        node.properties = props
        graph.update_node(node)

        return {
            "filename": filename,
            "path": storage_path,
            "url": f"/api/storage/{storage_path}",
            "mime_type": mime,
            "size_bytes": len(data),
        }

    @app.delete("/api/notes/{note_id}")
    def notes_delete(note_id: str, request: Request):
        graph = request.app.state.graph
        node = _require_note(graph, note_id)

        # Delete the storage file first (best-effort; missing file is fine).
        try:
            full = graph.storage.resolve("notes", "notes", _note_rel(note_id))
            if full.is_file():
                full.unlink()
        except Exception:
            pass

        ok = graph.delete_node(node.id)
        return {"deleted": ok, "id": note_id}

    @app.get("/api/nodes/{node_id}/notes")
    def notes_for_node(node_id: str, request: Request):
        """Convenience: notes attached to the given target node.

        Walks `note_of` edges incoming to `node_id`. Body field is a short
        preview (first 500 chars) so list rendering stays cheap.
        """
        graph = request.app.state.graph
        try:
            uid = UUID(node_id)
        except ValueError:
            raise HTTPException(status_code=404, detail=f"node {node_id} not found")
        node = graph.get_node(uid)
        if node is None:
            raise HTTPException(status_code=404, detail=f"node {node_id} not found")

        out: list[dict] = []
        for edge, neighbor in graph.neighbors(
            uid, edge_type="note_of", direction="in",
        ):
            if neighbor.type != "note":
                continue
            body = _read_body(graph, str(neighbor.id))
            preview = body[:500]
            props = dict(neighbor.properties or {})
            out.append({
                "id": str(neighbor.id),
                "type": neighbor.type,
                # Nested under `properties` to match every other node response;
                # the flat `title`/`tags` keys stay for existing callers.
                "properties": props,
                "title": props.get("title"),
                "tags": props.get("tags") or [],
                "body_preview": preview,
                "updated_at": neighbor.updated_at.isoformat() if neighbor.updated_at else None,
                "edge_id": str(edge.id),
            })
        return out
