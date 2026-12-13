from __future__ import annotations

import os
from collections.abc import Iterable, Iterator
from datetime import datetime, timezone
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import (
    Engine,
    String,
    and_,
    create_engine,
    delete,
    event,
    func,
    literal,
    select,
    text,
    type_coerce,
    update,
)
from sqlalchemy.engine import Row
from sqlalchemy.pool import StaticPool

from ansa_core.models import Edge, Node
from ansa_core.repository.migrations import upgrade_to_head, verify_at_head
from ansa_core.repository.schema import FTS_DDL, FTS_TABLE_NAME, edges, metadata, nodes

SUMMARY_DROP_PROPS = ("_raw", "embedding", "text")


def _project_properties(*, summary: bool, fields: set[str] | None):
    props = nodes.c.properties
    if fields is None:
        if not summary:
            return props
        projected = func.json_remove(props, *(f"$.{key}" for key in SUMMARY_DROP_PROPS))
    elif not fields:
        projected = func.json_object()
    else:
        # Match bound top-level keys, not paths. Use JSON text for both key and
        # value so NULs, booleans, and wide integers survive SQLite conversion.
        item = func.json_each(props).table_valued("key")
        key = func.json_quote(item.c.key, type_=String)
        # Older SQLite needs \u0022 for quotes inside a path segment. Exclude
        # the closing quote when replacing, in case the key ends in a backslash.
        path = literal("$.") + func.replace(
            func.substr(key, 1, func.length(key) - 1), r'\"', r"\u0022",
        ) + '"'
        value = props.op("->")(path.self_group())
        members = func.group_concat(key + ":" + value)
        projected = (
            select(literal("{") + func.coalesce(members, "") + "}")
            .where(item.c.key.in_(sorted(fields)))
            .correlate(nodes)
            .scalar_subquery()
        )
    return type_coerce(projected, props.type).label("properties")


def node_columns(*, summary: bool = False, fields: set[str] | None = None):
    """Columns for a Node-shaped SELECT on `nodes`, optionally projecting properties.

    Explicit fields (including an empty set) override summary. Without either,
    select the original column unchanged.
    """
    props = nodes.c.properties
    projection = _project_properties(summary=summary, fields=fields)
    return tuple(projection if col is props else col for col in nodes.c)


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

    def get_node(
        self, node_id: UUID, *, summary: bool = False, fields: set[str] | None = None,
    ) -> Node | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                select(*node_columns(summary=summary, fields=fields))
                .where(nodes.c.id == str(node_id))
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
        self, *, type: str | None = None, limit: int | None = None,
        summary: bool = False, fields: set[str] | None = None,
    ) -> list[Node]:
        stmt = select(*node_columns(summary=summary, fields=fields))
        if type is not None:
            stmt = stmt.where(nodes.c.type == type)
        stmt = stmt.order_by(nodes.c.created_at)
        if limit is not None:
            stmt = stmt.limit(limit)
        with self.engine.connect() as conn:
            return [_row_to_node(r) for r in conn.execute(stmt)]

    def count_nodes(self, *, types: Iterable[str]) -> int:
        stmt = select(func.count()).select_from(nodes).where(nodes.c.type.in_(types))
        with self.engine.connect() as conn:
            return conn.execute(stmt).scalar_one()

    def list_nodes_with_incoming_counts(
        self, *, type: str, edge_type: str, limit: int | None = None,
    ) -> list[tuple[Node, int]]:
        stmt = (
            select(nodes, func.count(edges.c.target_id).label("edge_count"))
            .outerjoin(edges, and_(edges.c.target_id == nodes.c.id, edges.c.type == edge_type))
            .where(nodes.c.type == type)
            .group_by(nodes.c.id)
            .order_by(nodes.c.created_at)
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        with self.engine.connect() as conn:
            return [(_row_to_node(r), r.edge_count) for r in conn.execute(stmt)]

    def incoming_counts_by_type(self, node_id: UUID, *, edge_type: str) -> dict[str, int]:
        stmt = (
            select(nodes.c.type, func.count())
            .join_from(edges, nodes, edges.c.source_id == nodes.c.id)
            .where(edges.c.target_id == str(node_id), edges.c.type == edge_type)
            .group_by(nodes.c.type)
        )
        with self.engine.connect() as conn:
            return dict(conn.execute(stmt).tuples().all())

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
        summary: bool = False,
        fields: set[str] | None = None,
        neighbor_type: str | None = None,
        limit: int | None = None,
    ) -> Iterable[tuple[Edge, Node]]:
        if direction not in ("out", "in", "both"):
            raise ValueError(f"direction must be out|in|both, got {direction!r}")
        props = _project_properties(summary=summary, fields=fields)
        if props is not nodes.c.properties:
            props = props.label("node_properties")
        out: list[tuple[Edge, Node]] = []
        with self.engine.connect() as conn:
            for flow, anchor, neighbor in (
                ("out", edges.c.source_id, edges.c.target_id),
                ("in", edges.c.target_id, edges.c.source_id),
            ):
                if direction not in (flow, "both"):
                    continue
                stmt = (
                    select(
                        edges, nodes.c.id, nodes.c.type, props, nodes.c.provenance,
                        nodes.c.created_at, nodes.c.updated_at,
                    )
                    .join(nodes, nodes.c.id == neighbor)
                    .where(anchor == str(node_id))
                )
                if edge_type:
                    stmt = stmt.where(edges.c.type == edge_type)
                if neighbor_type is not None:
                    stmt = stmt.where(nodes.c.type == neighbor_type)
                if limit is not None and limit >= 0:
                    if len(out) >= limit:
                        break
                    stmt = stmt.limit(limit - len(out))
                for row in conn.execute(stmt):
                    values = row._mapping
                    out.append(
                        (
                            _row_to_edge(row),
                            Node(
                                id=UUID(values[nodes.c.id]),
                                type=values[nodes.c.type],
                                properties=values[props] or {},
                                provenance=values[nodes.c.provenance],
                                created_at=_ensure_aware(values[nodes.c.created_at]),
                                updated_at=_ensure_aware(values[nodes.c.updated_at]),
                            ),
                        )
                    )
        return out

    # ---- query DSL passthrough -----------------------------------------

    def execute_select(self, stmt) -> list[dict]:
        with self.engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(stmt)]

    def iter_similarity_candidates(self, node_id: UUID, *, type: str) -> Iterator[tuple[str, dict]]:
        # Fixed fields: no json_each scan. Keep arrays in JSON for Pydantic's
        # numeric parser rather than decoding the full property blob per paper.
        get = nodes.c.properties.op("->")
        props = func.json_object(
            "embedding", get("$.embedding"), "title", get("$.title"),
            "citekey", get("$.citekey"), "year", get("$.year"),
        )
        decode = TypeAdapter(dict).validate_json
        stmt = (
            select(nodes.c.id, props)
            .where(
                nodes.c.type == type,
                nodes.c.id != str(node_id),
                func.json_type(nodes.c.properties, "$.embedding").is_not(None),
            )
            .order_by(nodes.c.created_at)
        )
        with self.engine.connect() as conn:
            for nid, raw in conn.execute(stmt):
                yield nid, decode(raw)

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
