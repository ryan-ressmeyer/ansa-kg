"""The `Graph` class: the public API plugins, the CLI, and the API all use.

This is the *intended* plugin surface. Anything not on `Graph` is private to
the host. Phase 0 keeps it deliberately small; growth happens by adding
methods that real plugins demand.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pathlib import Path

from ansa_core.models import Edge, Node
from ansa_core.plugins import PluginHost
from ansa_core.query import compile_query
from ansa_core.repository import Repository, SQLiteRepository
from ansa_core.storage import StorageRoots, default_base_path
from ansa_core.types import TypeRegistry, ValidationResult


class GraphValidationError(ValueError):
    """Raised when a write would create a node/edge that fails type validation."""

    def __init__(self, message: str, result: ValidationResult):
        super().__init__(message)
        self.result = result


class Graph:
    """High-level graph operations. Wraps repository + types + plugins."""

    def __init__(
        self,
        repository: Repository,
        *,
        types: TypeRegistry | None = None,
        plugins: PluginHost | None = None,
        storage_root: str | Path | None = None,
    ):
        self.repo = repository
        self.types = types or TypeRegistry()
        self.plugins = plugins or PluginHost()
        base = Path(storage_root) if storage_root else default_base_path()
        self.storage = StorageRoots(base_path=base, host=self.plugins)

    @classmethod
    def open(
        cls,
        url: str = "sqlite:///graph.db",
        *,
        discover_plugins: bool = True,
        storage_root: str | Path | None = None,
    ) -> "Graph":
        """Default constructor: SQLite repo + plugin discovery + schema registration."""
        repo = SQLiteRepository(url)
        types = TypeRegistry()
        plugins = PluginHost()
        g = cls(repo, types=types, plugins=plugins, storage_root=storage_root)
        if discover_plugins:
            plugins.discover()
            plugins.call_register_schemas(types)
        return g

    # ---- nodes ---------------------------------------------------------

    def add_node(
        self,
        type: str,
        properties: dict[str, Any] | None = None,
        *,
        provenance: str = "manual",
    ) -> Node:
        node = Node(type=type, properties=properties or {}, provenance=provenance)
        result = self.types.validate_node(node)
        if not result.ok:
            raise GraphValidationError(
                f"node type {type!r} validation failed: {result.errors}", result
            )
        return self.repo.add_node(node)

    def get_node(self, node_id: UUID) -> Node | None:
        return self.repo.get_node(node_id)

    def update_node(self, node: Node) -> Node:
        result = self.types.validate_node(node)
        if not result.ok:
            raise GraphValidationError(
                f"node type {node.type!r} validation failed: {result.errors}", result
            )
        return self.repo.update_node(node)

    def delete_node(self, node_id: UUID) -> bool:
        return self.repo.delete_node(node_id)

    def list_nodes(self, *, type: str | None = None, limit: int | None = None) -> list[Node]:
        return self.repo.list_nodes(type=type, limit=limit)

    def validate_node(self, node: Node) -> ValidationResult:
        return self.types.validate_node(node)

    # ---- edges ---------------------------------------------------------

    def add_edge(
        self,
        source: UUID,
        target: UUID,
        type: str,
        properties: dict[str, Any] | None = None,
        *,
        provenance: str = "manual",
    ) -> Edge:
        edge = Edge(
            source=source, target=target, type=type,
            properties=properties or {}, provenance=provenance,
        )
        src_node = self.repo.get_node(source)
        tgt_node = self.repo.get_node(target)
        if src_node is None or tgt_node is None:
            raise ValueError(
                f"edge endpoints must exist: source={source} target={target}"
            )
        result = self.types.validate_edge(
            edge, source_type=src_node.type, target_type=tgt_node.type,
        )
        if not result.ok:
            raise GraphValidationError(
                f"edge type {type!r} validation failed: {result.errors}", result
            )
        return self.repo.add_edge(edge)

    def get_edge(self, edge_id: UUID) -> Edge | None:
        return self.repo.get_edge(edge_id)

    def delete_edge(self, edge_id: UUID) -> bool:
        return self.repo.delete_edge(edge_id)

    def list_edges(
        self,
        *,
        source: UUID | None = None,
        target: UUID | None = None,
        type: str | None = None,
        limit: int | None = None,
    ) -> list[Edge]:
        return self.repo.list_edges(source=source, target=target, type=type, limit=limit)

    def neighbors(
        self,
        node_id: UUID,
        *,
        edge_type: str | None = None,
        direction: str = "both",
    ) -> list[tuple[Edge, Node]]:
        return list(self.repo.neighbors(node_id, edge_type=edge_type, direction=direction))

    # ---- queries -------------------------------------------------------

    def query(self, spec: dict) -> list[Node]:
        from ansa_core.repository.sqlite import _row_to_node

        stmt = compile_query(spec)
        with self.repo.engine.connect() as conn:  # type: ignore[attr-defined]
            return [_row_to_node(r) for r in conn.execute(stmt)]
