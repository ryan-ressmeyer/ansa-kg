from __future__ import annotations

from typing import Iterable, Protocol
from uuid import UUID

from ansa_core.models import Edge, Node


class Repository(Protocol):
    """Storage interface. SQLite is the default; Postgres/DuckDB swap here."""

    def add_node(self, node: Node) -> Node: ...
    def get_node(self, node_id: UUID) -> Node | None: ...
    def update_node(self, node: Node) -> Node: ...
    def delete_node(self, node_id: UUID) -> bool: ...
    def list_nodes(self, *, type: str | None = None, limit: int | None = None) -> list[Node]: ...

    def add_edge(self, edge: Edge) -> Edge: ...
    def get_edge(self, edge_id: UUID) -> Edge | None: ...
    def delete_edge(self, edge_id: UUID) -> bool: ...
    def list_edges(
        self,
        *,
        source: UUID | None = None,
        target: UUID | None = None,
        type: str | None = None,
        limit: int | None = None,
    ) -> list[Edge]: ...

    def neighbors(
        self,
        node_id: UUID,
        *,
        edge_type: str | None = None,
        direction: str = "both",  # "out" | "in" | "both"
    ) -> Iterable[tuple[Edge, Node]]: ...

    def execute_select(self, stmt) -> list[dict]: ...
    """Run a SQLAlchemy Core SELECT (built by the query DSL) and return rows as dicts."""
