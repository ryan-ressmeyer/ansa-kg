"""CLI ↔ daemon HTTP client.

Single transport surface (HTTP), with three flavors:

- `Client.over_http(base_url)` — talk to a remote daemon over TCP.
- `Client.over_uds(path)` — talk to a running daemon over a Unix socket.
- `Client.in_process(graph)` — mount the FastAPI app via `httpx.ASGITransport`.
  No socket; same wire shape; used for tests and as a fallback when no
  daemon is reachable.

Resolution order (used by `resolve_client`):
  1. explicit `--remote NAME` flag
  2. `ANSA_REMOTE` env var
  3. `remotes.yaml` default
  4. explicit `--socket PATH` flag
  5. `ANSA_SOCKET` env var
  6. `XDG_RUNTIME_DIR/ansa/ansa.sock` if it exists
  7. fall back to in-process: `Graph.open(db_url)` + ASGITransport

The fallback intentionally mirrors what tests do: zero protocol divergence,
one path through the API layer for both modes.
"""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator
from uuid import UUID

import httpx

if TYPE_CHECKING:
    from ansa_core import Graph


class ClientError(RuntimeError):
    """Raised when the daemon returns an error response."""

    def __init__(self, status: int, detail: Any):
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status
        self.detail = detail


def _error_detail(text: str) -> Any:
    """The `detail` of a FastAPI error body, else the raw body text."""
    try:
        return json.loads(text).get("detail", text)
    except (ValueError, AttributeError):
        return text


class NoBackendError(RuntimeError):
    """No remote, no daemon socket, and no local database to fall back to."""


class _SyncBackend:
    """Common sync request shape implemented by both transports."""

    def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        raise NotImplementedError

    def stream_lines(
        self, method: str, path: str, **kwargs,
    ) -> Iterator[bytes]:
        """Yield response body line-by-line for streaming endpoints.

        Convention: each line is a JSON object on the server side
        (NDJSON). Caller is responsible for parsing.
        """
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


class _UdsBackend(_SyncBackend):
    def __init__(self, path: str):
        transport = httpx.HTTPTransport(uds=path)
        self._http = httpx.Client(transport=transport, base_url="http://ansa")

    def request(self, method, path, **kwargs):
        return self._http.request(method, path, **kwargs)

    def stream_lines(self, method, path, **kwargs):
        with self._http.stream(method, path, **kwargs) as r:
            if r.status_code >= 400:
                detail = r.read().decode("utf-8", "replace")
                raise ClientError(r.status_code, _error_detail(detail))
            for line in r.iter_lines():
                if line:
                    yield line

    def close(self):
        self._http.close()


class _HttpBackend(_SyncBackend):
    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ):
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
        )

    def request(self, method, path, **kwargs):
        return self._http.request(method, path, **kwargs)

    def stream_lines(self, method, path, **kwargs):
        with self._http.stream(method, path, **kwargs) as r:
            if r.status_code >= 400:
                detail = r.read().decode("utf-8", "replace")
                raise ClientError(r.status_code, _error_detail(detail))
            for line in r.iter_lines():
                if line:
                    yield line

    def close(self):
        self._http.close()


class _AsgiBackend(_SyncBackend):
    """In-process backend: async httpx.AsyncClient on a private event loop.

    `ASGITransport` is async-only, so we keep one persistent event loop and
    run each request via `loop.run_until_complete`. The Graph singleton is
    set on the app directly, bypassing lifespan.
    """

    def __init__(self, app):
        self._loop = asyncio.new_event_loop()
        transport = httpx.ASGITransport(app=app)
        self._http = httpx.AsyncClient(transport=transport, base_url="http://ansa")

    def request(self, method, path, **kwargs):
        return self._loop.run_until_complete(
            self._http.request(method, path, **kwargs)
        )

    def stream_lines(self, method, path, **kwargs):
        # Bridge async streaming to sync. We hold the request context
        # open via __aenter__/__aexit__ pumped through the private loop,
        # pulling one line at a time. Cleanup runs in a finally so an
        # early break doesn't leak the response.
        loop = self._loop
        req = self._http.build_request(method, path, **kwargs)
        send = loop.run_until_complete(
            self._http.send(req, stream=True)
        )
        try:
            if send.status_code >= 400:
                body = loop.run_until_complete(send.aread())
                raise ClientError(
                    send.status_code, _error_detail(body.decode("utf-8", "replace")),
                )
            aiter = send.aiter_lines()
            while True:
                try:
                    line = loop.run_until_complete(aiter.__anext__())
                except StopAsyncIteration:
                    break
                if line:
                    yield line.encode("utf-8")
        finally:
            loop.run_until_complete(send.aclose())

    def close(self):
        self._loop.run_until_complete(self._http.aclose())
        self._loop.close()


class Client:
    """One method per endpoint; sync surface; transport-agnostic."""

    def __init__(self, backend: _SyncBackend):
        self._backend = backend

    @classmethod
    def over_uds(cls, path: str) -> "Client":
        return cls(_UdsBackend(path))

    @classmethod
    def over_http(
        cls,
        base_url: str,
        *,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> "Client":
        return cls(_HttpBackend(base_url, timeout=timeout, transport=transport))

    @classmethod
    def in_process(cls, graph: Graph) -> "Client":
        from ansa_api import create_app

        app = create_app(graph=graph)
        app.state.graph = graph  # ASGITransport does not run lifespan.
        return cls.for_app(app)

    @classmethod
    def for_app(cls, app) -> Client:
        """Reuse a running app's routes, with a private event loop per client."""
        return cls(_AsgiBackend(app))

    def close(self) -> None:
        self._backend.close()

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---- helpers -------------------------------------------------------

    def _request(self, method: str, path: str, **kwargs) -> Any:
        r = self._backend.request(method, "/api" + path, **kwargs)
        if r.status_code >= 400:
            raise ClientError(r.status_code, _error_detail(r.text))
        if r.status_code == 204 or not r.content:
            return None
        return r.json()

    def _request_stream(
        self, method: str, path: str, **kwargs,
    ) -> Iterator[dict]:
        """Yield parsed NDJSON events from a streaming endpoint.

        Server-side convention: each line is a JSON object with a
        `type` discriminator — `info` for mid-stream events,
        `result` for the terminal payload. Endpoint authors decide
        the payload shape inside each event.
        """
        for raw in self._backend.stream_lines(
            method, "/api" + path, **kwargs,
        ):
            yield json.loads(raw)

    # ---- nodes ---------------------------------------------------------

    def list_nodes(
        self, *, type: str | None = None, limit: int | None = None,
        summary: bool = False, fields: str | None = None,
    ) -> list[dict]:
        params: dict = {}
        if type is not None:
            params["type"] = type
        if limit is not None:
            params["limit"] = limit
        if summary:
            params["summary"] = True
        if fields:
            params["fields"] = fields
        return self._request("GET", "/nodes", params=params)

    def add_node(self, *, type: str, properties: dict, provenance: str = "manual") -> dict:
        return self._request(
            "POST", "/nodes",
            json={"type": type, "properties": properties, "provenance": provenance},
        )

    def get_node(
        self, node_id: UUID | str, *,
        summary: bool = False, fields: str | None = None,
    ) -> dict:
        params: dict = {}
        if summary:
            params["summary"] = True
        if fields:
            params["fields"] = fields
        return self._request("GET", f"/nodes/{node_id}", params=params or None)

    def update_node(
        self, node_id: UUID | str, *, properties: dict, provenance: str | None = None,
    ) -> dict:
        body: dict = {"properties": properties}
        if provenance is not None:
            body["provenance"] = provenance
        return self._request("PATCH", f"/nodes/{node_id}", json=body)

    def delete_node(self, node_id: UUID | str) -> dict:
        return self._request("DELETE", f"/nodes/{node_id}")

    def neighbors(
        self,
        node_id: UUID | str,
        *,
        edge_type: str | None = None,
        direction: str = "both",
        summary: bool = False,
        fields: str | None = None,
    ) -> list[dict]:
        params: dict = {"direction": direction}
        if edge_type is not None:
            params["edge"] = edge_type
        if summary:
            params["summary"] = True
        if fields:
            params["fields"] = fields
        return self._request("GET", f"/nodes/{node_id}/neighbors", params=params)

    def find_orphans(
        self,
        *,
        type: str,
        edge: str,
        direction: str,
        limit: int | None = None,
    ) -> list[dict]:
        params: dict = {"type": type, "edge": edge, "direction": direction}
        if limit is not None:
            params["limit"] = limit
        return self._request("GET", "/orphans", params=params)

    # ---- edges ---------------------------------------------------------

    def list_edges(
        self,
        *,
        source: UUID | str | None = None,
        target: UUID | str | None = None,
        type: str | None = None,
        limit: int | None = None,
    ) -> list[dict]:
        params: dict = {}
        if source is not None:
            params["source"] = str(source)
        if target is not None:
            params["target"] = str(target)
        if type is not None:
            params["type"] = type
        if limit is not None:
            params["limit"] = limit
        return self._request("GET", "/edges", params=params)

    def add_edge(
        self,
        *,
        source: UUID | str,
        target: UUID | str,
        type: str,
        properties: dict | None = None,
        provenance: str = "manual",
    ) -> dict:
        return self._request(
            "POST", "/edges",
            json={
                "source": str(source),
                "target": str(target),
                "type": type,
                "properties": properties or {},
                "provenance": provenance,
            },
        )

    def delete_edge(self, edge_id: UUID | str) -> dict:
        return self._request("DELETE", f"/edges/{edge_id}")

    # ---- query / types / plugins --------------------------------------

    def query(
        self, spec: dict, *, summary: bool = False, fields: str | None = None,
    ) -> list[dict]:
        params: dict = {}
        if summary:
            params["summary"] = True
        if fields:
            params["fields"] = fields
        return self._request("POST", "/query", json=spec, params=params or None)

    def list_types(self) -> dict:
        return self._request("GET", "/types")

    def show_type(self, name: str, *, kind: str = "node") -> dict:
        return self._request("GET", f"/types/{name}", params={"kind": kind})

    def list_plugins(self) -> list[dict]:
        return self._request("GET", "/plugins")

    def manifest(self) -> dict:
        return self._request("GET", "/manifest")

    # ---- search / similar / fts admin ---------------------------------

    def search(
        self,
        q: str,
        *,
        type: str | None = None,
        limit: int = 50,
        authors: list[str] | None = None,
    ) -> list[dict]:
        body: dict = {"q": q, "limit": limit}
        if type is not None:
            body["type"] = type
        if authors is not None:
            body["authors"] = list(authors)
        return self._request("POST", "/search", json=body)

    def similar(
        self,
        node_id: UUID | str,
        *,
        limit: int = 10,
        type: str | None = None,
    ) -> list[dict]:
        body: dict = {"node_id": str(node_id), "limit": limit}
        if type is not None:
            body["type"] = type
        return self._request("POST", "/similar", json=body)

    def rebuild_fts(self) -> dict:
        return self._request("POST", "/fts/rebuild")

    def fts_status(self) -> dict:
        return self._request("GET", "/fts/status")

    # ---- papers plugin -------------------------------------------------

    def get_papers(
        self, identifiers: list[str | UUID], *, summary: bool = False, fields: str | None = None,
    ) -> dict | list[dict]:
        """Return one paper or an ordered batch including per-identifier errors."""
        return self._request(
            "POST", "/papers/get", json={"identifiers": list(map(str, identifiers))},
            params={"summary": summary, "fields": fields or ""},
        )

    def set_paper_doi(
        self,
        paper_id: UUID | str,
        *,
        doi: str | None = None,
        fetch: bool = True,
        dry_run: bool = False,
        rebuild_authors: bool = True,
        clear: bool = False,
    ) -> dict:
        return self._request(
            "POST",
            f"/papers/{paper_id}/doi",
            json={
                "doi": doi,
                "fetch": fetch,
                "dry_run": dry_run,
                "rebuild_authors": rebuild_authors,
                "clear": clear,
            },
        )

    def set_paper_metadata(
        self,
        paper_id: UUID | str,
        *,
        title: str | None = None,
        year: int | None = None,
        journal: str | None = None,
        abstract: str | None = None,
        authors: list[str] | None = None,
        clear: list[str] | None = None,
    ) -> dict:
        """Edit a paper's descriptive metadata; merges into existing properties.

        Only the provided fields are sent (and changed server-side). A
        non-empty `authors` list replaces the `authored_by` edges with
        `provenance="manual"`. `clear` names optional fields to unset —
        setting a field and clearing it in the same call is an error.
        Returns the updated paper node.
        """
        body: dict = {}
        if title is not None:
            body["title"] = title
        if year is not None:
            body["year"] = year
        if journal is not None:
            body["journal"] = journal
        if abstract is not None:
            body["abstract"] = abstract
        if authors is not None:
            body["authors"] = authors
        if clear:
            body["clear"] = clear
        return self._request("POST", f"/papers/{paper_id}/metadata", json=body)

    def replace_paper_pdf(
        self,
        paper_id: UUID | str,
        *,
        file_bytes: bytes,
        filename: str = "upload.pdf",
    ) -> dict:
        """Upload (or replace) the primary PDF on a paper node."""
        files = {"file": (filename, file_bytes, "application/pdf")}
        return self._request(
            "POST", f"/papers/{paper_id}/pdf", files=files,
        )

    def fetch_paper_pdf(
        self,
        paper_id: UUID | str,
        *,
        tiers: list[str] | None = None,
        force: bool = False,
    ) -> dict:
        """Best-effort download of a public PDF for a paper.

        Server-side resolution against Unpaywall / Crossref-link /
        OpenAlex / Europe PMC / arXiv / bioRxiv. Returns the same shape
        the CLI prints.
        """
        body: dict = {"force": force}
        if tiers is not None:
            body["tiers"] = tiers
        return self._request(
            "POST", f"/papers/{paper_id}/pdf/fetch", json=body,
        )

    def fetch_paper_pdfs(
        self,
        *,
        ids: list[str] | None = None,
        all_missing: bool = False,
        limit: int | None = None,
        tiers: list[str] | None = None,
        force: bool = False,
    ) -> Iterator[dict]:
        """Stream NDJSON events from `POST /papers/pdf/fetch`."""
        body: dict = {
            "ids": ids, "all_missing": all_missing, "limit": limit,
            "force": force,
        }
        if tiers is not None:
            body["tiers"] = tiers
        return self._request_stream("POST", "/papers/pdf/fetch", json=body)

    def get_scratchpad(self, paper_id: UUID | str) -> dict:
        return self._request("GET", f"/papers/{paper_id}/scratchpad")

    def put_scratchpad(self, paper_id: UUID | str, body: str) -> dict:
        return self._request(
            "PUT", f"/papers/{paper_id}/scratchpad", json={"body": body},
        )

    def extract_pdf(self, pdf_bytes: bytes) -> dict:
        """Dry-run metadata extraction. Returns the ExtractedMeta dict."""
        files = {"pdf": ("upload.pdf", pdf_bytes, "application/pdf")}
        return self._request("POST", "/papers/extract", files=files)

    def verify_paper(
        self,
        paper_id: UUID | str,
        *,
        dry_run: bool = False,
        force: bool = False,
        no_s2: bool = False,
        no_rebuild_authors: bool = False,
    ) -> dict:
        return self._request(
            "POST", f"/papers/{paper_id}/verify",
            json={
                "dry_run": dry_run, "force": force,
                "no_s2": no_s2, "no_rebuild_authors": no_rebuild_authors,
            },
        )

    def verify_papers(
        self,
        *,
        ids: list[str] | None = None,
        all: bool = False,
        limit: int | None = None,
        dry_run: bool = False,
        force: bool = False,
        no_s2: bool = False,
        no_rebuild_authors: bool = False,
    ) -> Iterator[dict]:
        """Stream NDJSON events from `POST /papers/verify`."""
        body = {
            "ids": ids, "all": all, "limit": limit,
            "dry_run": dry_run, "force": force,
            "no_s2": no_s2, "no_rebuild_authors": no_rebuild_authors,
        }
        return self._request_stream("POST", "/papers/verify", json=body)

    def rekey_paper(
        self, paper_id: UUID | str, *, dry_run: bool = False,
    ) -> dict:
        return self._request(
            "POST", f"/papers/{paper_id}/rekey",
            json={"dry_run": dry_run},
        )

    def rekey_papers(
        self,
        *,
        ids: list[str] | None = None,
        all: bool = False,
        limit: int | None = None,
        dry_run: bool = False,
    ) -> Iterator[dict]:
        """Stream NDJSON events from `POST /papers/rekey`."""
        body = {
            "ids": ids, "all": all, "limit": limit, "dry_run": dry_run,
        }
        return self._request_stream("POST", "/papers/rekey", json=body)

    def enrich_paper(
        self,
        paper_id: UUID | str,
        *,
        ocr: bool = False,
        refresh_text: bool = False,
        embed: bool = False,
        force: bool = False,
        model: str | None = None,
    ) -> dict:
        return self._request(
            "POST", f"/papers/{paper_id}/enrich",
            json={
                "ocr": ocr, "refresh_text": refresh_text, "embed": embed,
                "force": force, "model": model,
            },
        )

    def enrich_papers(
        self,
        *,
        ids: list[str] | None = None,
        all_missing: bool = False,
        all: bool = False,
        limit: int | None = None,
        ocr: bool = False,
        refresh_text: bool = False,
        embed: bool = False,
        force: bool = False,
        model: str | None = None,
    ) -> Iterator[dict]:
        """Stream NDJSON events from `POST /papers/enrich`."""
        body = {
            "ids": ids, "all_missing": all_missing, "all": all, "limit": limit,
            "ocr": ocr, "refresh_text": refresh_text, "embed": embed,
            "force": force, "model": model,
        }
        return self._request_stream("POST", "/papers/enrich", json=body)

    # ---- papers plugin: citations --------------------------------------

    def extract_cites(self, paper_id: UUID | str) -> dict:
        """Extract `cites` edges (and `cite_candidate` nodes) for one paper."""
        return self._request("POST", f"/papers/{paper_id}/cites/extract")

    def extract_cites_bulk(
        self,
        *,
        ids: list[str] | None = None,
        all: bool = False,
        limit: int | None = None,
    ) -> Iterator[dict]:
        """Stream NDJSON events from `POST /papers/cites/extract`."""
        body = {"ids": ids, "all": all, "limit": limit}
        return self._request_stream("POST", "/papers/cites/extract", json=body)

    def reconcile_cites(self) -> Iterator[dict]:
        """Stream NDJSON events from `POST /papers/cites/reconcile`."""
        return self._request_stream("POST", "/papers/cites/reconcile", json={})

    # ---- papers plugin: attachments ------------------------------------

    def create_attachment(
        self,
        paper_id: UUID | str,
        *,
        file_bytes: bytes,
        filename: str,
        kind: str,
        title: str | None = None,
        description: str | None = None,
        mime_type: str | None = None,
        provenance: str | None = None,
    ) -> dict:
        files = {"file": (filename, file_bytes, mime_type or "application/octet-stream")}
        data: dict = {"kind": kind}
        if title is not None:
            data["title"] = title
        if description is not None:
            data["description"] = description
        if mime_type is not None:
            data["mime_type"] = mime_type
        if provenance is not None:
            data["provenance"] = provenance
        return self._request(
            "POST", f"/papers/{paper_id}/attachments",
            files=files, data=data,
        )

    def list_attachments_for(self, paper_id: UUID | str) -> list[dict]:
        return self._request("GET", f"/papers/{paper_id}/attachments")

    def get_attachment(self, attachment_id: UUID | str) -> dict:
        return self._request("GET", f"/attachments/{attachment_id}")

    def get_attachment_content(self, attachment_id: UUID | str) -> bytes:
        r = self._backend.request(
            "GET", f"/api/attachments/{attachment_id}/content",
        )
        if r.status_code >= 400:
            raise ClientError(r.status_code, _error_detail(r.text))
        return r.content

    def update_attachment(
        self,
        attachment_id: UUID | str,
        *,
        title: str | None = None,
        description: str | None = None,
        kind: str | None = None,
    ) -> dict:
        payload: dict = {}
        if title is not None:
            payload["title"] = title
        if description is not None:
            payload["description"] = description
        if kind is not None:
            payload["kind"] = kind
        return self._request(
            "PATCH", f"/attachments/{attachment_id}", json=payload,
        )

    def delete_attachment(self, attachment_id: UUID | str) -> dict:
        return self._request("DELETE", f"/attachments/{attachment_id}")

    # ---- notes plugin --------------------------------------------------

    def create_note(
        self,
        *,
        title: str,
        body: str = "",
        tags: list[str] | None = None,
        attach_to: UUID | str | None = None,
        provenance: str | None = None,
    ) -> dict:
        payload: dict = {"title": title, "body": body}
        if tags is not None:
            payload["tags"] = list(tags)
        if attach_to is not None:
            payload["attach_to"] = str(attach_to)
        if provenance is not None:
            payload["provenance"] = provenance
        return self._request("POST", "/notes", json=payload)

    def get_note(self, note_id: UUID | str) -> dict:
        return self._request("GET", f"/notes/{note_id}")

    def update_note(
        self,
        note_id: UUID | str,
        *,
        title: str | None = None,
        body: str | None = None,
        tags: list[str] | None = None,
    ) -> dict:
        payload: dict = {}
        if title is not None:
            payload["title"] = title
        if body is not None:
            payload["body"] = body
        if tags is not None:
            payload["tags"] = list(tags)
        return self._request("PUT", f"/notes/{note_id}", json=payload)

    def delete_note(self, note_id: UUID | str) -> dict:
        return self._request("DELETE", f"/notes/{note_id}")

    def list_notes_for(self, node_id: UUID | str) -> list[dict]:
        return self._request("GET", f"/nodes/{node_id}/notes")

    # ---- collections plugin --------------------------------------------

    def create_collection(
        self,
        *,
        name: str,
        description: str | None = None,
        status: str | None = None,
        kind: str | None = None,
        provenance: str | None = None,
    ) -> dict:
        payload: dict = {"name": name}
        if description is not None:
            payload["description"] = description
        if status is not None:
            payload["status"] = status
        if kind is not None:
            payload["kind"] = kind
        if provenance is not None:
            payload["provenance"] = provenance
        return self._request("POST", "/collections", json=payload)

    def list_collections(
        self,
        *,
        kind: str | None = None,
        status: str | None = None,
        limit: int | None = None,
    ) -> list[dict]:
        params: dict = {}
        if kind is not None:
            params["kind"] = kind
        if status is not None:
            params["status"] = status
        if limit is not None:
            params["limit"] = limit
        return self._request("GET", "/collections", params=params or None)

    def get_collection(
        self, coll_id: UUID | str, *, summary: bool = False, fields: str | None = None,
    ) -> dict:
        return self._request(
            "GET", f"/collections/{coll_id}", params={"summary": summary, "fields": fields or ""},
        )

    def update_collection(
        self,
        coll_id: UUID | str,
        *,
        name: str | None = None,
        description: str | None = None,
        status: str | None = None,
        kind: str | None = None,
    ) -> dict:
        payload: dict = {}
        for field, val in (
            ("name", name), ("description", description),
            ("status", status), ("kind", kind),
        ):
            if val is not None:
                payload[field] = val
        return self._request("PATCH", f"/collections/{coll_id}", json=payload)

    def delete_collection(self, coll_id: UUID | str) -> dict:
        return self._request("DELETE", f"/collections/{coll_id}")

    def add_collection_member(
        self,
        coll_id: UUID | str,
        node_id: UUID | str,
        *,
        relevance: float | None = None,
        role: str | None = None,
        notes: str | None = None,
        provenance: str | None = None,
    ) -> dict:
        payload: dict = {"node_id": str(node_id)}
        if relevance is not None:
            payload["relevance"] = relevance
        if role is not None:
            payload["role"] = role
        if notes is not None:
            payload["notes"] = notes
        if provenance is not None:
            payload["provenance"] = provenance
        return self._request("POST", f"/collections/{coll_id}/members", json=payload)

    def remove_collection_member(
        self, coll_id: UUID | str, node_id: UUID | str,
    ) -> dict:
        return self._request(
            "DELETE", f"/collections/{coll_id}/members/{node_id}",
        )

    def list_collection_members(
        self, coll_id: UUID | str, *, type: str | None = None,
        summary: bool = False, fields: str | None = None,
    ) -> list[dict]:
        params: dict = {}
        if type is not None:
            params["type"] = type
        if summary:
            params["summary"] = True
        if fields:
            params["fields"] = fields
        return self._request(
            "GET", f"/collections/{coll_id}/members", params=params or None,
        )

    def list_collections_for(self, node_id: UUID | str) -> list[dict]:
        return self._request("GET", f"/nodes/{node_id}/collections")

    # ---- storage -------------------------------------------------------

    def put_file(
        self,
        plugin: str,
        root: str,
        path: str,
        data: bytes,
        *,
        content_type: str | None = None,
    ) -> dict:
        headers = {"Content-Type": content_type} if content_type else {}
        return self._request(
            "PUT", f"/storage/{plugin}/{root}/{path}", content=data, headers=headers,
        )

    def get_file(self, plugin: str, root: str, path: str) -> bytes:
        r = self._backend.request("GET", f"/api/storage/{plugin}/{root}/{path}")
        if r.status_code >= 400:
            raise ClientError(r.status_code, _error_detail(r.text))
        return r.content

    def move_file(
        self, plugin: str, root: str, src: str, dst: str,
        *, overwrite: bool = False,
    ) -> dict:
        return self._request(
            "POST", f"/storage/{plugin}/{root}/move",
            json={"src": src, "dst": dst, "overwrite": overwrite},
        )

    def storage_gc(self, *, prune: bool = False) -> dict:
        """List orphaned storage files (dry-run); pass ``prune=True`` to remove."""
        return self._request("POST", "/storage/gc", json={"prune": prune})

    def delete_file(self, plugin: str, root: str, path: str) -> dict:
        """Remove a storage file. Idempotent: an absent file returns
        ``{"deleted": False}`` rather than raising."""
        return self._request("DELETE", f"/storage/{plugin}/{root}/{path}")

    def head_file(self, plugin: str, root: str, path: str) -> dict | None:
        r = self._backend.request("HEAD", f"/api/storage/{plugin}/{root}/{path}")
        if r.status_code == 404:
            return None
        if r.status_code >= 400:
            raise ClientError(r.status_code, r.text)
        return {
            "size": int(r.headers.get("content-length", 0)),
            "content_type": r.headers.get("content-type", "application/octet-stream"),
        }


def _xdg_socket_path() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return Path(runtime) / "ansa" / "ansa.sock"


@contextmanager
def resolve_client(
    *,
    socket: str | None = None,
    db_url: str | None,
    remote: str | None = None,
) -> Iterator[Client]:
    """Pick a transport per the resolution order and yield a Client.

    Precedence: `remote` arg → `ANSA_REMOTE` env → remotes.yaml default →
    `socket` arg → `ANSA_SOCKET` env → XDG socket → in-process Graph on
    `db_url`, or on an existing ./graph.db when `db_url` is None.

    The Client is closed on exit. Unknown remote names raise UnknownRemoteError;
    no backend at all raises NoBackendError (never a fresh, empty database).
    """
    from ansa_cli.remotes import (
        default_remote_name,
        resolve_remote_url,
    )

    remote_name = remote or os.environ.get("ANSA_REMOTE") or default_remote_name()
    if remote_name:
        url = resolve_remote_url(remote_name)
        client = Client.over_http(url)
        try:
            yield client
        finally:
            client.close()
        return

    chosen = socket or os.environ.get("ANSA_SOCKET")
    if chosen is None:
        candidate = _xdg_socket_path()
        if candidate.exists():
            chosen = str(candidate)

    if chosen is not None:
        client = Client.over_uds(chosen)
        try:
            yield client
        finally:
            client.close()
        return

    if db_url is None:
        if not Path("graph.db").exists():
            raise NoBackendError(
                "no ansa backend: no remote configured (add one with "
                "`ansa connect add NAME URL --use`), no daemon socket, and no "
                "./graph.db; pass --db or set ANSA_DB_URL for a local database",
            )
        db_url = "sqlite:///graph.db"

    from ansa_core import Graph

    graph = Graph.open(db_url)
    client = Client.in_process(graph)
    try:
        yield client
    finally:
        client.close()
