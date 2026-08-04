"""HTTP routes for the collections plugin.

A `collection` is a graph-only entity (no on-disk file). Membership is
represented by an `in_collection` edge from any node → the collection,
carrying optional `relevance` / `role` / `notes` per-membership.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel


class CollectionCreate(BaseModel):
    name: str
    description: str | None = None
    status: str | None = None
    kind: str | None = None
    provenance: str | None = None


class CollectionUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    status: str | None = None
    kind: str | None = None


class MemberAdd(BaseModel):
    node_id: str
    relevance: float | None = None
    role: str | None = None
    notes: str | None = None
    provenance: str | None = None


def _require_collection(graph, coll_id: str):
    try:
        uid = UUID(coll_id)
    except ValueError:
        raise HTTPException(status_code=404, detail=f"collection {coll_id} not found")
    node = graph.get_node(uid)
    if node is None or node.type != "collection":
        raise HTTPException(status_code=404, detail=f"collection {coll_id} not found")
    return node


def _serialize(node) -> dict:
    return {
        "id": str(node.id),
        "type": node.type,
        "properties": dict(node.properties or {}),
        "provenance": node.provenance,
        "created_at": node.created_at.isoformat() if node.created_at else None,
        "updated_at": node.updated_at.isoformat() if node.updated_at else None,
    }


def _member_row(edge, node, *, summary: bool = False, keep=None) -> dict:
    from ansa_api.routes import shape_props

    props = shape_props(node.properties, summary=summary, keep=keep)
    return {
        "id": str(node.id),
        "type": node.type,
        "properties": props,
        "created_at": node.created_at.isoformat() if node.created_at else None,
        "updated_at": node.updated_at.isoformat() if node.updated_at else None,
        "edge_id": str(edge.id),
        "edge_properties": dict(edge.properties or {}),
    }


def register(app: FastAPI) -> None:
    @app.post("/api/collections", status_code=201)
    def collections_create(body: CollectionCreate, request: Request):
        graph = request.app.state.graph
        from ansa_core.graph import GraphValidationError

        props: dict = {"name": body.name}
        if body.description is not None:
            props["description"] = body.description
        if body.status is not None:
            props["status"] = body.status
        if body.kind is not None:
            props["kind"] = body.kind
        try:
            node = graph.add_node(
                "collection",
                properties=props,
                provenance=body.provenance or "manual",
            )
        except GraphValidationError as e:
            raise HTTPException(status_code=422, detail={"errors": e.result.errors})
        return _serialize(node)

    @app.get("/api/collections")
    def collections_list(
        request: Request,
        kind: str | None = None,
        status: str | None = None,
        limit: int | None = None,
    ):
        graph = request.app.state.graph
        rows = graph.list_nodes(type="collection", limit=limit)
        out: list[dict] = []
        for n in rows:
            props = n.properties or {}
            if kind is not None and props.get("kind") != kind:
                continue
            if status is not None and props.get("status") != status:
                continue
            # Cheap member count via incoming in_collection edges.
            count = 0
            for _e, _ in graph.neighbors(n.id, edge_type="in_collection", direction="in"):
                count += 1
            row = _serialize(n)
            row["member_count"] = count
            out.append(row)
        return out

    @app.get("/api/collections/{coll_id}")
    def collections_get(coll_id: str, request: Request):
        graph = request.app.state.graph
        node = _require_collection(graph, coll_id)
        members = list(graph.neighbors(node.id, edge_type="in_collection", direction="in"))
        preview = [_member_row(e, n) for e, n in members[:20]]
        by_type: dict[str, int] = {}
        for _e, n in members:
            by_type[n.type] = by_type.get(n.type, 0) + 1
        out = _serialize(node)
        out["member_count"] = len(members)
        out["member_types"] = by_type
        out["member_preview"] = preview
        return out

    @app.patch("/api/collections/{coll_id}")
    def collections_update(coll_id: str, body: CollectionUpdate, request: Request):
        graph = request.app.state.graph
        node = _require_collection(graph, coll_id)
        props = dict(node.properties or {})
        changed = False
        for field in ("name", "description", "status", "kind"):
            val = getattr(body, field)
            if val is not None:
                props[field] = val
                changed = True
        if changed:
            node.properties = props
            node = graph.update_node(node)
        return _serialize(node)

    @app.delete("/api/collections/{coll_id}")
    def collections_delete(coll_id: str, request: Request):
        graph = request.app.state.graph
        node = _require_collection(graph, coll_id)
        ok = graph.delete_node(node.id)
        return {"deleted": ok, "id": str(node.id)}

    @app.post("/api/collections/{coll_id}/members", status_code=201)
    def collections_add_member(coll_id: str, body: MemberAdd, request: Request):
        graph = request.app.state.graph
        from ansa_core.graph import GraphValidationError

        coll = _require_collection(graph, coll_id)
        try:
            member_uid = UUID(body.node_id)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"invalid node_id: {body.node_id!r}")
        member = graph.get_node(member_uid)
        if member is None:
            raise HTTPException(status_code=404, detail=f"node {body.node_id} not found")
        if member.id == coll.id:
            raise HTTPException(status_code=400, detail="cannot add a collection to itself")

        # Idempotent at the user-facing level: if an in_collection edge already
        # exists from this source to this collection, return it instead of
        # creating a duplicate. The multigraph semantics allow duplicates, but
        # for collection membership a single edge per (member, collection) is
        # the obvious caller intent.
        for edge, _ in graph.neighbors(
            coll.id, edge_type="in_collection", direction="in",
        ):
            if edge.source == member.id:
                return _member_row(edge, member)

        props: dict = {}
        if body.relevance is not None:
            props["relevance"] = body.relevance
        if body.role is not None:
            props["role"] = body.role
        if body.notes is not None:
            props["notes"] = body.notes
        try:
            edge = graph.add_edge(
                source=member.id, target=coll.id, type="in_collection",
                properties=props, provenance=body.provenance or "manual",
            )
        except GraphValidationError as e:
            raise HTTPException(status_code=422, detail={"errors": e.result.errors})
        return _member_row(edge, member)

    @app.delete("/api/collections/{coll_id}/members/{node_id}")
    def collections_remove_member(coll_id: str, node_id: str, request: Request):
        graph = request.app.state.graph
        coll = _require_collection(graph, coll_id)
        try:
            member_uid = UUID(node_id)
        except ValueError:
            raise HTTPException(status_code=404, detail=f"node {node_id} not found")
        removed = 0
        for edge, _ in graph.neighbors(
            coll.id, edge_type="in_collection", direction="in",
        ):
            if edge.source == member_uid:
                if graph.delete_edge(edge.id):
                    removed += 1
        if removed == 0:
            raise HTTPException(
                status_code=404,
                detail=f"node {node_id} is not in collection {coll_id}",
            )
        return {"deleted": removed, "collection_id": str(coll.id), "node_id": node_id}

    @app.get("/api/collections/{coll_id}/members")
    def collections_list_members(
        coll_id: str,
        request: Request,
        type: str | None = None,
        summary: bool = False,
        fields: str | None = None,
    ):
        """List a collection's members.

        `summary=true` drops `_raw`/`embedding`/`text` from each member; a
        comma-separated `fields` projects to exactly those property keys.
        Papers carry a 768-float embedding and their extracted full text, so a
        modest collection is otherwise tens of KB per member.
        """
        from ansa_api.routes import parse_fields

        graph = request.app.state.graph
        coll = _require_collection(graph, coll_id)
        keep = parse_fields(fields)
        out: list[dict] = []
        for edge, member in graph.neighbors(
            coll.id, edge_type="in_collection", direction="in",
        ):
            if type is not None and member.type != type:
                continue
            out.append(_member_row(edge, member, summary=summary, keep=keep))
        return out

    @app.get("/api/nodes/{node_id}/collections")
    def collections_for_node(node_id: str, request: Request):
        """Convenience: collections this node is a member of."""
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
            uid, edge_type="in_collection", direction="out",
        ):
            if neighbor.type != "collection":
                continue
            props = neighbor.properties or {}
            out.append({
                "id": str(neighbor.id),
                "name": props.get("name"),
                "description": props.get("description"),
                "status": props.get("status"),
                "kind": props.get("kind"),
                "edge_id": str(edge.id),
                "edge_properties": dict(edge.properties or {}),
            })
        return out
