"""HTTP routes mirroring the CLI.

All endpoints are mounted under the `/api` prefix so the SvelteKit SPA
owns the root URL space (without this, hard-loading e.g. `/nodes` in a
browser hits the JSON list endpoint instead of the SPA fallback).

Endpoints:
  GET    /api/healthz
  GET    /api/nodes                  list nodes (type, limit)
  POST   /api/nodes                  create
  GET    /api/nodes/{id}             fetch
  PUT    /api/nodes/{id}             replace properties / provenance
  PATCH  /api/nodes/{id}             alias for PUT (also replaces, not merges)
  DELETE /api/nodes/{id}
  GET    /api/nodes/{id}/neighbors   one-hop traversal (edge, direction)
  GET    /api/edges                  list (source, target, type, limit)
  POST   /api/edges                  create
  GET    /api/edges/{id}
  DELETE /api/edges/{id}
  POST   /api/query                  run query DSL spec
  GET    /api/types                  list registered node/edge type names
  GET    /api/types/{name}           show one (kind=node|edge)
  GET    /api/plugins                list installed plugins

Validation errors from the type system raise 422; missing nodes/edges 404;
bad inputs 400. Bodies and responses are JSON.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse

from ansa_core import Edge, Graph, Node
from ansa_core.graph import GraphValidationError
from ansa_core.storage import StorageError
from ansa_plugin_sdk import CommandSpec, commands_etag

from ansa_api.command_specs import core_command_specs

from ansa_api.schemas import (
    DeleteResult,
    EdgeCreate,
    FtsRebuildResult,
    NeighborItem,
    NodeCreate,
    NodeUpdate,
    PluginRecord,
    SearchHit,
    SearchRequest,
    SimilarHit,
    SimilarRequest,
    TypeListResponse,
    TypeShowResponse,
)


def _graph(request: Request) -> Graph:
    return request.app.state.graph


# Properties that bloat list/graph payloads but are never shown in those views:
# Crossref reference dumps (`_raw`), embedding vectors, and extracted full text.
# `summary=true` strips these (measured ~100x payload drop). Public so plugins
# serving their own list endpoints can offer the same option.
SUMMARY_DROP_PROPS = ("_raw", "embedding", "text")
_SUMMARY_DROP_PROPS = SUMMARY_DROP_PROPS  # back-compat alias


def strip_heavy_props(props: dict | None) -> dict:
    """Drop the bulky properties from a single property dict."""
    return {
        k: v for k, v in (props or {}).items() if k not in SUMMARY_DROP_PROPS
    }


def parse_fields(fields: str | None) -> set[str] | None:
    """Parse a comma-separated `fields` query param into a key set."""
    if not fields:
        return None
    keep = {f.strip() for f in fields.split(",") if f.strip()}
    return keep or None


def shape_props(
    props: dict | None, *, summary: bool, keep: set[str] | None,
) -> dict:
    """Apply `fields` projection, else the `summary` strip, else pass through.

    `fields` wins: naming keys explicitly is a stronger statement than asking
    for a summary, and it lets a caller pull back one heavy key (say
    `embedding`) without the rest.
    """
    if keep is not None:
        return {k: v for k, v in (props or {}).items() if k in keep}
    if summary:
        return strip_heavy_props(props)
    return dict(props or {})


def register_routes(app: FastAPI) -> None:
    router = APIRouter(prefix="/api")

    @router.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    # ---- nodes ---------------------------------------------------------

    @router.get("/nodes", response_model=list[Node])
    def list_nodes(
        type: str | None = None,
        limit: int | None = None,
        summary: bool = False,
        fields: str | None = None,
        graph: Graph = Depends(_graph),
    ) -> list[Node]:
        result = graph.list_nodes(type=type, limit=limit)
        keep = parse_fields(fields)
        if summary or keep is not None:
            for n in result:
                n.properties = shape_props(n.properties, summary=summary, keep=keep)
        return result

    @router.post("/nodes", response_model=Node, status_code=201)
    def create_node(body: NodeCreate, graph: Graph = Depends(_graph)) -> Node:
        try:
            return graph.add_node(body.type, body.properties, provenance=body.provenance)
        except GraphValidationError as e:
            raise HTTPException(status_code=422, detail={"errors": e.result.errors})

    @router.get("/nodes/{node_id}", response_model=Node)
    def get_node(
        node_id: UUID,
        summary: bool = False,
        fields: str | None = None,
        graph: Graph = Depends(_graph),
    ) -> Node:
        n = graph.get_node(node_id)
        if n is None:
            raise HTTPException(status_code=404, detail=f"node {node_id} not found")
        keep = parse_fields(fields)
        if summary or keep is not None:
            n.properties = shape_props(n.properties, summary=summary, keep=keep)
        return n

    @router.put("/nodes/{node_id}", response_model=Node)
    @router.patch("/nodes/{node_id}", response_model=Node)
    def update_node(
        node_id: UUID, body: NodeUpdate, graph: Graph = Depends(_graph),
    ) -> Node:
        """Replace a node's properties. PUT and PATCH are equivalent.

        Both *replace* the properties dict rather than merging into it —
        callers unset a field by omitting it from the payload. PATCH is kept
        as an alias because clients already depend on it.
        """
        n = graph.get_node(node_id)
        if n is None:
            raise HTTPException(status_code=404, detail=f"node {node_id} not found")
        n.properties = body.properties
        if body.provenance is not None:
            n.provenance = body.provenance
        try:
            return graph.update_node(n)
        except GraphValidationError as e:
            raise HTTPException(status_code=422, detail={"errors": e.result.errors})

    @router.delete("/nodes/{node_id}", response_model=DeleteResult)
    def delete_node(node_id: UUID, graph: Graph = Depends(_graph)) -> DeleteResult:
        return DeleteResult(deleted=graph.delete_node(node_id))

    @router.get("/nodes/{node_id}/neighbors", response_model=list[NeighborItem])
    def neighbors(
        node_id: UUID,
        edge: str | None = Query(default=None),
        direction: str = Query(default="both"),
        summary: bool = False,
        fields: str | None = None,
        graph: Graph = Depends(_graph),
    ) -> list[NeighborItem]:
        if direction not in ("out", "in", "both"):
            raise HTTPException(status_code=400, detail="direction must be out|in|both")
        if graph.get_node(node_id) is None:
            raise HTTPException(status_code=404, detail=f"node {node_id} not found")
        pairs = graph.neighbors(node_id, edge_type=edge, direction=direction)
        keep = parse_fields(fields)
        out: list[NeighborItem] = []
        for e, n in pairs:
            node = n.model_dump(mode="json")
            if summary or keep is not None:
                node["properties"] = shape_props(
                    node.get("properties"), summary=summary, keep=keep,
                )
            out.append(NeighborItem(edge=e.model_dump(mode="json"), node=node))
        return out

    @router.get("/orphans", response_model=list[Node])
    def list_orphans(
        type: str,
        edge: str,
        direction: str,
        limit: int | None = None,
        graph: Graph = Depends(_graph),
    ) -> list[Node]:
        if direction not in ("incoming", "outgoing"):
            raise HTTPException(
                status_code=400,
                detail="direction must be incoming|outgoing",
            )
        return graph.find_orphans(
            node_type=type, edge_type=edge, direction=direction, limit=limit,
        )

    # ---- edges ---------------------------------------------------------

    @router.get("/edges", response_model=list[Edge])
    def list_edges(
        source: UUID | None = None,
        target: UUID | None = None,
        type: str | None = None,
        limit: int | None = None,
        graph: Graph = Depends(_graph),
    ) -> list[Edge]:
        return graph.list_edges(source=source, target=target, type=type, limit=limit)

    @router.post("/edges", response_model=Edge, status_code=201)
    def create_edge(body: EdgeCreate, graph: Graph = Depends(_graph)) -> Edge:
        try:
            return graph.add_edge(
                body.source, body.target, body.type,
                body.properties, provenance=body.provenance,
            )
        except GraphValidationError as e:
            raise HTTPException(status_code=422, detail={"errors": e.result.errors})
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.get("/edges/{edge_id}", response_model=Edge)
    def get_edge(edge_id: UUID, graph: Graph = Depends(_graph)) -> Edge:
        e = graph.get_edge(edge_id)
        if e is None:
            raise HTTPException(status_code=404, detail=f"edge {edge_id} not found")
        return e

    @router.delete("/edges/{edge_id}", response_model=DeleteResult)
    def delete_edge(edge_id: UUID, graph: Graph = Depends(_graph)) -> DeleteResult:
        return DeleteResult(deleted=graph.delete_edge(edge_id))

    # ---- query ---------------------------------------------------------

    @router.post("/query", response_model=list[Node])
    def run_query(
        spec: dict[str, Any],
        summary: bool = False,
        fields: str | None = None,
        graph: Graph = Depends(_graph),
    ) -> list[Node]:
        try:
            result = graph.query(spec)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        keep = parse_fields(fields)
        if summary or keep is not None:
            for n in result:
                n.properties = shape_props(n.properties, summary=summary, keep=keep)
        return result

    # ---- types ---------------------------------------------------------

    @router.get("/types", response_model=TypeListResponse)
    def list_types(graph: Graph = Depends(_graph)) -> TypeListResponse:
        return TypeListResponse(
            nodes=[t.name for t in graph.types.node_types()],
            edges=[t.name for t in graph.types.edge_types()],
            transient_nodes=[t.name for t in graph.types.node_types() if t.transient],
        )

    @router.get("/types/{name}", response_model=TypeShowResponse)
    def show_type(
        name: str, kind: str = "node", graph: Graph = Depends(_graph),
    ) -> TypeShowResponse:
        if kind not in ("node", "edge"):
            raise HTTPException(status_code=400, detail="kind must be node|edge")
        td = (
            graph.types.get_node_type(name) if kind == "node"
            else graph.types.get_edge_type(name)
        )
        if td is None:
            raise HTTPException(
                status_code=404, detail=f"{kind} type {name!r} not registered",
            )
        return TypeShowResponse(
            name=td.name,
            kind=td.kind,
            extends=td.extends,
            fields={
                f.name: {
                    "type": f.type_spec,
                    "required": f.required,
                    "unique": f.unique,
                    "managed_by": f.managed_by,
                }
                for f in td.fields.values()
            },
            transient=td.transient if td.kind == "node" else False,
            valid_source_types=td.valid_source_types,
            valid_target_types=td.valid_target_types,
        )

    # ---- plugins -------------------------------------------------------

    @router.get("/plugins", response_model=list[PluginRecord])
    def list_plugins(graph: Graph = Depends(_graph)) -> list[PluginRecord]:
        return [PluginRecord.model_validate(rec.info) for rec in graph.plugins.records]

    # ---- manifest ------------------------------------------------------

    @router.get("/manifest")
    def manifest(request: Request, graph: Graph = Depends(_graph)) -> dict:
        node_types = []
        for td in graph.types.node_types():
            required = [f.name for f in td.fields.values() if f.required]
            optional = [f.name for f in td.fields.values() if not f.required]
            node_types.append({
                "name": td.name,
                "required": required,
                "optional": optional,
                "description": "",
                "transient": td.transient,
            })

        edge_types = []
        for td in graph.types.edge_types():
            edge_types.append({
                "name": td.name,
                "valid_source_types": td.valid_source_types or [],
                "valid_target_types": td.valid_target_types or [],
            })

        routes = []
        seen: set[tuple[str, str]] = set()
        for route in request.app.routes:
            path = getattr(route, "path", None)
            methods = getattr(route, "methods", None) or set()
            if not path or not path.startswith("/api/"):
                continue
            summary = getattr(route, "summary", None) or getattr(route, "name", "") or ""
            for method in sorted(methods - {"HEAD", "OPTIONS"}):
                key = (method, path)
                if key in seen:
                    continue
                seen.add(key)
                routes.append({"method": method, "path": path, "summary": summary})
        routes.sort(key=lambda r: (r["path"], r["method"]))

        plugins = [
            {
                "name": rec.info.get("name", rec.name),
                "version": rec.info.get("version", ""),
                "description": rec.info.get("description", ""),
            }
            for rec in graph.plugins.records
        ]

        return {
            "version": request.app.version,
            "node_types": node_types,
            "edge_types": edge_types,
            "routes": routes,
            "plugins": plugins,
        }

    # ---- commands (dynamic CLI) ---------------------------------------

    def _collect_commands(graph: Graph) -> dict[str, list[CommandSpec]]:
        """Group CommandSpecs by source: 'core' plus one entry per plugin."""
        groups: dict[str, list[CommandSpec]] = {"core": core_command_specs()}
        for name, specs in graph.plugins.describe_commands().items():
            # Specs may already be CommandSpec instances or plain dicts —
            # the hookimpl is free to return either. Normalize to model.
            groups[name] = [
                s if isinstance(s, CommandSpec) else CommandSpec.model_validate(s)
                for s in specs
            ]
        return groups

    def _all_specs(graph: Graph) -> list[CommandSpec]:
        flat: list[CommandSpec] = []
        for specs in _collect_commands(graph).values():
            flat.extend(specs)
        return flat

    @router.get("/commands")
    def list_commands(
        request: Request,
        if_none_match: str | None = Header(default=None),
        graph: Graph = Depends(_graph),
    ):
        specs = _all_specs(graph)
        etag = commands_etag(specs)
        if if_none_match and if_none_match.strip('"') == etag:
            return Response(
                status_code=304, headers={"ETag": f'"{etag}"'},
            )
        payload = {
            "etag": etag,
            "commands": [s.model_dump(mode="json") for s in specs],
        }
        return JSONResponse(payload, headers={"ETag": f'"{etag}"'})

    @router.get("/plugins/{name}/commands")
    def list_plugin_commands(
        name: str,
        graph: Graph = Depends(_graph),
    ):
        groups = _collect_commands(graph)
        if name not in groups:
            raise HTTPException(
                status_code=404, detail=f"plugin {name!r} not registered",
            )
        return {
            "commands": [s.model_dump(mode="json") for s in groups[name]],
        }

    # ---- storage -------------------------------------------------------

    def _storage_error(e: StorageError) -> HTTPException:
        if e.code == "undeclared":
            return HTTPException(status_code=404, detail=str(e))
        if e.code == "missing":
            return HTTPException(status_code=404, detail=str(e))
        return HTTPException(status_code=400, detail=str(e))

    @router.put("/storage/{plugin}/{root}/{path:path}")
    async def storage_put(
        plugin: str, root: str, path: str, request: Request,
        graph: Graph = Depends(_graph),
    ) -> dict:
        body = await request.body()
        try:
            full = graph.storage.put(plugin, root, path, body)
        except StorageError as e:
            raise _storage_error(e)
        return {
            "plugin": plugin,
            "root": root,
            "path": path,
            "size": full.stat().st_size,
            "content_type": graph.storage.guess_content_type(path),
        }

    @router.get("/storage/{plugin}/{root}/{path:path}")
    def storage_get(
        plugin: str, root: str, path: str,
        graph: Graph = Depends(_graph),
    ) -> FileResponse:
        try:
            full = graph.storage.get(plugin, root, path)
        except StorageError as e:
            raise _storage_error(e)
        return FileResponse(
            full, media_type=graph.storage.guess_content_type(path),
        )

    @router.post("/storage/{plugin}/{root}/move")
    async def storage_move(
        plugin: str, root: str, request: Request,
        graph: Graph = Depends(_graph),
    ) -> dict:
        body = await request.json()
        src = body.get("src")
        dst = body.get("dst")
        overwrite = bool(body.get("overwrite", False))
        if not isinstance(src, str) or not isinstance(dst, str):
            raise HTTPException(status_code=400, detail="src and dst required")
        try:
            full = graph.storage.move(
                plugin, root, src, dst, overwrite=overwrite,
            )
        except StorageError as e:
            raise _storage_error(e)
        return {
            "plugin": plugin, "root": root, "src": src, "dst": dst,
            "size": full.stat().st_size,
        }

    @router.post("/storage/gc")
    def storage_gc(
        body: dict[str, Any] | None = None,
        graph: Graph = Depends(_graph),
    ) -> dict:
        """List orphaned storage files; prune them when ``{"prune": true}``.

        Dry-run by default so a scheduled sweep can report before removing.
        """
        prune = bool((body or {}).get("prune", False))
        if prune:
            removed = graph.prune_orphan_files()
            return {"orphans": removed, "pruned": len(removed), "dry_run": False}
        orphans = graph.find_orphan_files()
        return {"orphans": orphans, "pruned": 0, "dry_run": True}

    @router.delete("/storage/{plugin}/{root}/{path:path}")
    def storage_delete(
        plugin: str, root: str, path: str,
        graph: Graph = Depends(_graph),
    ) -> dict:
        try:
            deleted = graph.storage.delete(plugin, root, path, missing_ok=True)
        except StorageError as e:
            raise _storage_error(e)
        return {"plugin": plugin, "root": root, "path": path, "deleted": deleted}

    @router.head("/storage/{plugin}/{root}/{path:path}")
    def storage_head(
        plugin: str, root: str, path: str,
        graph: Graph = Depends(_graph),
    ) -> Response:
        try:
            info = graph.storage.head(plugin, root, path)
        except StorageError as e:
            raise _storage_error(e)
        if info is None:
            raise HTTPException(status_code=404, detail="not found")
        return Response(
            status_code=200,
            headers={
                "Content-Length": str(info["size"]),
                "Content-Type": info["content_type"],
            },
        )

    # ---- search / similar / fts admin ----------------------------------

    @router.post("/search", response_model=list[SearchHit])
    def search(body: SearchRequest, graph: Graph = Depends(_graph)) -> list[SearchHit]:
        if body.limit <= 0 or body.limit > 500:
            raise HTTPException(status_code=400, detail="limit must be in 1..500")
        hits = graph.search(
            body.q, type=body.type, limit=body.limit, authors=body.authors,
        )
        return [SearchHit(**h) for h in hits]

    @router.post("/similar", response_model=list[SimilarHit])
    def similar(body: SimilarRequest, graph: Graph = Depends(_graph)) -> list[SimilarHit]:
        if body.limit <= 0 or body.limit > 500:
            raise HTTPException(status_code=400, detail="limit must be in 1..500")
        anchor = graph.get_node(body.node_id)
        if anchor is None:
            raise HTTPException(status_code=404, detail=f"node {body.node_id} not found")
        anchor_emb = (anchor.properties or {}).get("embedding")
        if not anchor_emb:
            raise HTTPException(
                status_code=400,
                detail=f"node {body.node_id} has no embedding; run `ansa paper enrich --embed` first",
            )
        hits = graph.similar(body.node_id, limit=body.limit, type=body.type)
        return [SimilarHit(**h) for h in hits]

    @router.post("/fts/rebuild", response_model=FtsRebuildResult)
    def fts_rebuild(graph: Graph = Depends(_graph)) -> FtsRebuildResult:
        return FtsRebuildResult(rebuilt=graph.rebuild_fts())

    @router.get("/fts/status")
    def fts_status(graph: Graph = Depends(_graph)) -> dict:
        return graph.fts_status()

    # ---- saved views (stub) -------------------------------------------
    # Phase 1 ships an empty list. A future schema/table will back this.

    @router.get("/views", response_model=list[dict])
    def list_views() -> list[dict]:
        return []

    app.include_router(router)
