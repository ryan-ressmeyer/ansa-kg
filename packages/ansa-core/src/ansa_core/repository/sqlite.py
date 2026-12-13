from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Iterable
from uuid import UUID

from sqlalchemy import Engine, and_, create_engine, delete, event, select, text, update
from sqlalchemy.engine import Row
from sqlalchemy.pool import StaticPool

from ansa_core.models import Edge, Node
from ansa_core.repository.migrations import upgrade_to_head, verify_at_head
from ansa_core.repository.schema import FTS_DDL, FTS_TABLE_NAME, edges, metadata, nodes


def _ensure_aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _row_to_node(row: Row) -> Node:
    return Node(
        id=UUID(row.id),
        type=row.type,
        properties=row.properties or {},
        provenance=row.provenance,
        created_at=_ensure_aware(row.created_at),
        updated_at=_ensure_aware(row.updated_at),
    )


def _row_to_edge(row: Row) -> Edge:
    return Edge(
        id=UUID(row.id),
        source=UUID(row.source_id),
        target=UUID(row.target_id),
        type=row.type,
        properties=row.properties or {},
        provenance=row.provenance,
        created_at=_ensure_aware(row.created_at),
        updated_at=_ensure_aware(row.updated_at),
    )


class SQLiteRepository:
    """Default repository: SQLite via SQLAlchemy Core."""

    def __init__(
        self,
        url: str = "sqlite:///graph.db",
        *,
        echo: bool = False,
        use_migrations: bool = True,
    ):
        # In-memory SQLite is per-connection; use StaticPool so all threads
        # (e.g. FastAPI's sync-handler thread pool) share one connection and
        # see the same DB. File-backed URLs use the default pool.
        kwargs: dict = {"echo": echo, "future": True}
        if url == "sqlite:///:memory:" or url == "sqlite://":
            kwargs["poolclass"] = StaticPool
            kwargs["connect_args"] = {"check_same_thread": False}
        self.engine: Engine = create_engine(url, **kwargs)
        # SQLite needs PRAGMA foreign_keys ON per connection.
        if url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def _fk_on(dbapi_conn, _):  # noqa: ANN001
                dbapi_conn.execute("PRAGMA foreign_keys = ON")

        self._fts_enabled = url.startswith("sqlite")
        if use_migrations:
            auto = os.environ.get("ANSA_AUTO_MIGRATE", "1") != "0"
            if auto:
                upgrade_to_head(self.engine)
            else:
                verify_at_head(self.engine)
        else:
            # Test/legacy fast path: build schema directly, no alembic.
            metadata.create_all(self.engine)
            if self._fts_enabled:
                with self.engine.begin() as conn:
                    conn.exec_driver_sql(FTS_DDL)

    # ---- nodes ----------------------------------------------------------

    def add_node(self, node: Node) -> Node:
        with self.engine.begin() as conn:
            conn.execute(
                nodes.insert().values(
                    id=str(node.id),
                    type=node.type,
                    properties=node.properties,
                    provenance=node.provenance,
                    created_at=node.created_at,
                    updated_at=node.updated_at,
                )
            )
        return node

    def get_node(self, node_id: UUID) -> Node | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                select(nodes).where(nodes.c.id == str(node_id))
            ).first()
        return _row_to_node(row) if row else None

    def update_node(self, node: Node) -> Node:
        node.updated_at = datetime.now(timezone.utc)
        with self.engine.begin() as conn:
            conn.execute(
                update(nodes)
                .where(nodes.c.id == str(node.id))
                .values(
                    type=node.type,
                    properties=node.properties,
                    provenance=node.provenance,
                    updated_at=node.updated_at,
                )
            )
        return node

    def delete_node(self, node_id: UUID) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(delete(nodes).where(nodes.c.id == str(node_id)))
        return result.rowcount > 0

    def list_nodes(
        self, *, type: str | None = None, limit: int | None = None
    ) -> list[Node]:
        stmt = select(nodes)
        if type is not None:
            stmt = stmt.where(nodes.c.type == type)
        stmt = stmt.order_by(nodes.c.created_at)
        if limit is not None:
            stmt = stmt.limit(limit)
        with self.engine.connect() as conn:
            return [_row_to_node(r) for r in conn.execute(stmt)]

    # ---- edges ----------------------------------------------------------

    def add_edge(self, edge: Edge) -> Edge:
        with self.engine.begin() as conn:
            conn.execute(
                edges.insert().values(
                    id=str(edge.id),
                    source_id=str(edge.source),
                    target_id=str(edge.target),
                    type=edge.type,
                    properties=edge.properties,
                    provenance=edge.provenance,
                    created_at=edge.created_at,
                    updated_at=edge.updated_at,
                )
            )
        return edge

    def get_edge(self, edge_id: UUID) -> Edge | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                select(edges).where(edges.c.id == str(edge_id))
            ).first()
        return _row_to_edge(row) if row else None

    def delete_edge(self, edge_id: UUID) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(delete(edges).where(edges.c.id == str(edge_id)))
        return result.rowcount > 0

    def list_edges(
        self,
        *,
        source: UUID | None = None,
        target: UUID | None = None,
        type: str | None = None,
        limit: int | None = None,
    ) -> list[Edge]:
        stmt = select(edges)
        clauses = []
        if source is not None:
            clauses.append(edges.c.source_id == str(source))
        if target is not None:
            clauses.append(edges.c.target_id == str(target))
        if type is not None:
            clauses.append(edges.c.type == type)
        if clauses:
            stmt = stmt.where(and_(*clauses))
        stmt = stmt.order_by(edges.c.created_at)
        if limit is not None:
            stmt = stmt.limit(limit)
        with self.engine.connect() as conn:
            return [_row_to_edge(r) for r in conn.execute(stmt)]

    def neighbors(
        self,
        node_id: UUID,
        *,
        edge_type: str | None = None,
        direction: str = "both",
    ) -> Iterable[tuple[Edge, Node]]:
        if direction not in ("out", "in", "both"):
            raise ValueError(f"direction must be out|in|both, got {direction!r}")
        sid = str(node_id)
        out: list[tuple[Edge, Node]] = []
        with self.engine.connect() as conn:
            if direction in ("out", "both"):
                stmt = (
                    select(edges, nodes)
                    .join(nodes, nodes.c.id == edges.c.target_id)
                    .where(edges.c.source_id == sid)
                )
                if edge_type:
                    stmt = stmt.where(edges.c.type == edge_type)
                for row in conn.execute(stmt):
                    edge_row = row._mapping
                    out.append(
                        (
                            Edge(
                                id=UUID(edge_row[edges.c.id]),
                                source=UUID(edge_row[edges.c.source_id]),
                                target=UUID(edge_row[edges.c.target_id]),
                                type=edge_row[edges.c.type],
                                properties=edge_row[edges.c.properties] or {},
                                provenance=edge_row[edges.c.provenance],
                                created_at=_ensure_aware(edge_row[edges.c.created_at]),
                                updated_at=_ensure_aware(edge_row[edges.c.updated_at]),
                            ),
                            Node(
                                id=UUID(edge_row[nodes.c.id]),
                                type=edge_row[nodes.c.type],
                                properties=edge_row[nodes.c.properties] or {},
                                provenance=edge_row[nodes.c.provenance],
                                created_at=_ensure_aware(edge_row[nodes.c.created_at]),
                                updated_at=_ensure_aware(edge_row[nodes.c.updated_at]),
                            ),
                        )
                    )
            if direction in ("in", "both"):
                stmt = (
                    select(edges, nodes)
                    .join(nodes, nodes.c.id == edges.c.source_id)
                    .where(edges.c.target_id == sid)
                )
                if edge_type:
                    stmt = stmt.where(edges.c.type == edge_type)
                for row in conn.execute(stmt):
                    edge_row = row._mapping
                    out.append(
                        (
                            Edge(
                                id=UUID(edge_row[edges.c.id]),
                                source=UUID(edge_row[edges.c.source_id]),
                                target=UUID(edge_row[edges.c.target_id]),
                                type=edge_row[edges.c.type],
                                properties=edge_row[edges.c.properties] or {},
                                provenance=edge_row[edges.c.provenance],
                                created_at=_ensure_aware(edge_row[edges.c.created_at]),
                                updated_at=_ensure_aware(edge_row[edges.c.updated_at]),
                            ),
                            Node(
                                id=UUID(edge_row[nodes.c.id]),
                                type=edge_row[nodes.c.type],
                                properties=edge_row[nodes.c.properties] or {},
                                provenance=edge_row[nodes.c.provenance],
                                created_at=_ensure_aware(edge_row[nodes.c.created_at]),
                                updated_at=_ensure_aware(edge_row[nodes.c.updated_at]),
                            ),
                        )
                    )
        return out

    # ---- query DSL passthrough -----------------------------------------

    def execute_select(self, stmt) -> list[dict]:
        with self.engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(stmt)]

    # ---- full-text search (SQLite FTS5) --------------------------------

    def fts_upsert(
        self,
        node_id: UUID,
        *,
        type: str,
        title: str | None,
        abstract: str | None,
        authors_text: str | None,
    ) -> None:
        if not self._fts_enabled:
            return
        nid = str(node_id)
        with self.engine.begin() as conn:
            conn.exec_driver_sql(
                f"DELETE FROM {FTS_TABLE_NAME} WHERE node_id = ?", (nid,),
            )
            conn.exec_driver_sql(
                f"INSERT INTO {FTS_TABLE_NAME} "
                "(node_id, type, title, abstract, authors_text) "
                "VALUES (?, ?, ?, ?, ?)",
                (nid, type, title or "", abstract or "", authors_text or ""),
            )

    def fts_delete(self, node_id: UUID) -> None:
        if not self._fts_enabled:
            return
        with self.engine.begin() as conn:
            conn.exec_driver_sql(
                f"DELETE FROM {FTS_TABLE_NAME} WHERE node_id = ?", (str(node_id),),
            )

    def fts_clear(self) -> None:
        if not self._fts_enabled:
            return
        with self.engine.begin() as conn:
            conn.exec_driver_sql(f"DELETE FROM {FTS_TABLE_NAME}")

    def fts_count(self) -> int:
        if not self._fts_enabled:
            return 0
        with self.engine.connect() as conn:
            row = conn.exec_driver_sql(
                f"SELECT count(*) FROM {FTS_TABLE_NAME}"
            ).first()
        return int(row[0]) if row else 0

    def search(
        self,
        q: str,
        *,
        type: str | None = None,
        limit: int = 50,
        authors: list[str] | None = None,
    ) -> list[dict]:
        """FTS5 MATCH ranked by bm25; returns node_id, type, score, snippet,
        and the hit's title, citekey, and year (None where absent).

        The snippet is taken from whichever indexed column matched first
        (title -> abstract -> authors_text). When `authors` is provided, each
        token is column-scoped to ``authors_text:"..."`` and ANDed against
        the title/body free-text expression (if any).
        """
        if not self._fts_enabled:
            return []
        q = (q or "").strip()
        # Normalize author tokens: lowercase, strip, drop empties.
        author_tokens: list[str] = []
        if authors:
            for raw in authors:
                if not isinstance(raw, str):
                    continue
                tok = raw.strip().lower()
                if tok:
                    author_tokens.append(tok)
        # Short-circuit: nothing usable -> no match.
        if not q and not author_tokens:
            return []
        parts: list[str] = []
        if q:
            parts.append(_fts5_quote(q))
        for tok in author_tokens:
            # Escape embedded `"` by doubling, wrap, scope to column.
            parts.append('authors_text:"' + tok.replace('"', '""') + '"')
        match_expr = " ".join(parts)
        params: dict = {"q": match_expr, "lim": int(limit)}
        f = FTS_TABLE_NAME
        sql = (
            f"SELECT {f}.node_id, {f}.type, bm25({f}) AS score, {f}.title, "
            "json_extract(n.properties, '$.citekey') AS citekey, "
            "json_extract(n.properties, '$.year') AS year, "
            f"snippet({f}, 2, '<mark>', '</mark>', '…', 16) AS snip_title, "
            f"snippet({f}, 3, '<mark>', '</mark>', '…', 16) AS snip_abstract, "
            f"snippet({f}, 4, '<mark>', '</mark>', '…', 16) AS snip_authors "
            f"FROM {f} JOIN nodes AS n ON n.id = {f}.node_id "
            f"WHERE {f} MATCH :q "
        )
        if type is not None:
            sql += f"AND {f}.type = :type "
            params["type"] = type
        sql += "ORDER BY score LIMIT :lim"
        with self.engine.connect() as conn:
            rows = conn.execute(text(sql), params).all()
        out: list[dict] = []
        for r in rows:
            m = r._mapping
            # Pick the most informative snippet (highest mark count).
            snippets = [m["snip_title"], m["snip_abstract"], m["snip_authors"]]
            snippets = [s for s in snippets if s and "<mark>" in s]
            snippet = snippets[0] if snippets else (m["snip_title"] or "")
            out.append(
                {
                    "node_id": m["node_id"],
                    "type": m["type"],
                    "score": float(m["score"]),
                    "snippet": snippet,
                    "title": m["title"] or None,
                    "citekey": m["citekey"],
                    "year": m["year"],
                }
            )
        return out


def _fts5_quote(q: str) -> str:
    """Escape a user query for SQLite FTS5 MATCH.

    FTS5 is permissive but treats `"` specially; the safe path is to wrap
    each whitespace-separated token in double quotes (escaping any embedded
    `"` by doubling) and AND them together. Empty after filtering -> match
    nothing (caller should short-circuit before calling).
    """
    tokens = [t for t in q.split() if t]
    return " ".join('"' + t.replace('"', '""') + '"' for t in tokens) or '""'
