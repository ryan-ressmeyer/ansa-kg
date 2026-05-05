"""HTTP routes mirroring the CLI.

Endpoints:
  GET    /healthz
  GET    /nodes                  list nodes (type, limit)
  POST   /nodes                  create
  GET    /nodes/{id}             fetch
  PATCH  /nodes/{id}             replace properties / provenance
  DELETE /nodes/{id}
  GET    /nodes/{id}/neighbors   one-hop traversal (edge, direction)
  GET    /edges                  list (source, target, type, limit)
  POST   /edges                  create
  GET    /edges/{id}
  DELETE /edges/{id}
  POST   /query                  run query DSL spec
  GET    /types                  list registered node/edge type names
  GET    /types/{name}           show one (kind=node|edge)
  GET    /plugins                list installed plugins

Validation errors from the type system raise 422; missing nodes/edges 404;
bad inputs 400. Bodies and responses are JSON.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse

from ansa_core import Edge, Graph, Node
from ansa_core.graph import GraphValidationError
from ansa_core.storage import StorageError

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


def register_routes(app: FastAPI) -> None:
    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    # ---- nodes ---------------------------------------------------------

    @app.get("/nodes", response_model=list[Node])
    def list_nodes(
        type: str | None = None,
        limit: int | None = None,
        graph: Graph = Depends(_graph),
    ) -> list[Node]:
        return graph.list_nodes(type=type, limit=limit)

    @app.post("/nodes", response_model=Node, status_code=201)
    def create_node(body: NodeCreate, graph: Graph = Depends(_graph)) -> Node:
        try:
            return graph.add_node(body.type, body.properties, provenance=body.provenance)
        except GraphValidationError as e:
            raise HTTPException(status_code=422, detail={"errors": e.result.errors})

    @app.get("/nodes/{node_id}", response_model=Node)
    def get_node(node_id: UUID, graph: Graph = Depends(_graph)) -> Node:
        n = graph.get_node(node_id)
        if n is None:
            raise HTTPException(status_code=404, detail=f"node {node_id} not found")
        return n

    @app.patch("/nodes/{node_id}", response_model=Node)
    def update_node(
        node_id: UUID, body: NodeUpdate, graph: Graph = Depends(_graph),
    ) -> Node:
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

    @app.delete("/nodes/{node_id}", response_model=DeleteResult)
    def delete_node(node_id: UUID, graph: Graph = Depends(_graph)) -> DeleteResult:
        return DeleteResult(deleted=graph.delete_node(node_id))

    @app.get("/nodes/{node_id}/neighbors", response_model=list[NeighborItem])
    def neighbors(
        node_id: UUID,
        edge: str | None = Query(default=None),
        direction: str = Query(default="both"),
        graph: Graph = Depends(_graph),
    ) -> list[NeighborItem]:
        if direction not in ("out", "in", "both"):
            raise HTTPException(status_code=400, detail="direction must be out|in|both")
        if graph.get_node(node_id) is None:
            raise HTTPException(status_code=404, detail=f"node {node_id} not found")
        pairs = graph.neighbors(node_id, edge_type=edge, direction=direction)
        return [
            NeighborItem(edge=e.model_dump(mode="json"), node=n.model_dump(mode="json"))
            for e, n in pairs
        ]

    # ---- edges ---------------------------------------------------------

    @app.get("/edges", response_model=list[Edge])
    def list_edges(
        source: UUID | None = None,
        target: UUID | None = None,
        type: str | None = None,
        limit: int | None = None,
        graph: Graph = Depends(_graph),
    ) -> list[Edge]:
        return graph.list_edges(source=source, target=target, type=type, limit=limit)

    @app.post("/edges", response_model=Edge, status_code=201)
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

    @app.get("/edges/{edge_id}", response_model=Edge)
    def get_edge(edge_id: UUID, graph: Graph = Depends(_graph)) -> Edge:
        e = graph.get_edge(edge_id)
        if e is None:
            raise HTTPException(status_code=404, detail=f"edge {edge_id} not found")
        return e

    @app.delete("/edges/{edge_id}", response_model=DeleteResult)
    def delete_edge(edge_id: UUID, graph: Graph = Depends(_graph)) -> DeleteResult:
        return DeleteResult(deleted=graph.delete_edge(edge_id))

    # ---- query ---------------------------------------------------------

    @app.post("/query", response_model=list[Node])
    def run_query(spec: dict[str, Any], graph: Graph = Depends(_graph)) -> list[Node]:
        try:
            return graph.query(spec)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    # ---- types ---------------------------------------------------------

    @app.get("/types", response_model=TypeListResponse)
    def list_types(graph: Graph = Depends(_graph)) -> TypeListResponse:
        return TypeListResponse(
            nodes=[t.name for t in graph.types.node_types()],
            edges=[t.name for t in graph.types.edge_types()],
        )

    @app.get("/types/{name}", response_model=TypeShowResponse)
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
            valid_source_types=td.valid_source_types,
            valid_target_types=td.valid_target_types,
        )

    # ---- plugins -------------------------------------------------------

    @app.get("/plugins", response_model=list[PluginRecord])
    def list_plugins(graph: Graph = Depends(_graph)) -> list[PluginRecord]:
        return [PluginRecord.model_validate(rec.info) for rec in graph.plugins.records]

    # ---- storage -------------------------------------------------------

    def _storage_error(e: StorageError) -> HTTPException:
        if e.code == "undeclared":
            return HTTPException(status_code=404, detail=str(e))
        if e.code == "missing":
            return HTTPException(status_code=404, detail=str(e))
        return HTTPException(status_code=400, detail=str(e))

    @app.put("/storage/{plugin}/{root}/{path:path}")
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

    @app.get("/storage/{plugin}/{root}/{path:path}")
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

    @app.head("/storage/{plugin}/{root}/{path:path}")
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

    @app.post("/search", response_model=list[SearchHit])
    def search(body: SearchRequest, graph: Graph = Depends(_graph)) -> list[SearchHit]:
        if body.limit <= 0 or body.limit > 500:
            raise HTTPException(status_code=400, detail="limit must be in 1..500")
        hits = graph.search(body.q, type=body.type, limit=body.limit)
        return [SearchHit(**h) for h in hits]

    @app.post("/similar", response_model=list[SimilarHit])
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

    @app.post("/fts/rebuild", response_model=FtsRebuildResult)
    def fts_rebuild(graph: Graph = Depends(_graph)) -> FtsRebuildResult:
        return FtsRebuildResult(rebuilt=graph.rebuild_fts())

    # ---- saved views (stub) -------------------------------------------
    # Phase 1 ships an empty list. A future schema/table will back this.

    @app.get("/views", response_model=list[dict])
    def list_views() -> list[dict]:
        return []
