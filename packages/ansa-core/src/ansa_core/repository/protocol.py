from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Protocol
from uuid import UUID

from ansa_core.models import Edge, Node


class Repository(Protocol):
    """Storage interface. SQLite is the default; Postgres/DuckDB swap here."""

    def add_node(self, node: Node) -> Node: ...
    def get_node(
        self, node_id: UUID, *, summary: bool = False, fields: set[str] | None = None,
    ) -> Node | None: ...
    def update_node(self, node: Node) -> Node: ...
    def delete_node(self, node_id: UUID) -> bool: ...
    def list_nodes(
        self, *, type: str | None = None, limit: int | None = None,
        summary: bool = False, fields: set[str] | None = None,
    ) -> list[Node]: ...
    def count_nodes(self, *, types: Iterable[str]) -> int: ...
    def list_nodes_with_incoming_counts(
        self, *, type: str, edge_type: str, limit: int | None = None,
    ) -> list[tuple[Node, int]]: ...
    def incoming_counts_by_type(self, node_id: UUID, *, edge_type: str) -> dict[str, int]: ...
    def iter_similarity_candidates(self, node_id: UUID, *, type: str) -> Iterator[tuple[str, dict]]: ...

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
        summary: bool = False,
        fields: set[str] | None = None,
        neighbor_type: str | None = None,
        limit: int | None = None,
    ) -> Iterable[tuple[Edge, Node]]: ...

    def execute_select(self, stmt) -> list[dict]: ...
    """Run a SQLAlchemy Core SELECT (built by the query DSL) and return rows as dicts."""
