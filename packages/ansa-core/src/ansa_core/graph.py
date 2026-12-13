"""The `Graph` class: the public API plugins, the CLI, and the API all use.

This is the *intended* plugin surface. Anything not on `Graph` is private to
the host. Phase 0 keeps it deliberately small; growth happens by adding
methods that real plugins demand.
"""

from __future__ import annotations

import math
from heapq import nlargest
from operator import itemgetter
from pathlib import Path
from typing import Any
from uuid import UUID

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
        added = self.repo.add_node(node)
        self._fts_resync_node(added)
        return added

    def get_node(
        self, node_id: UUID, *, summary: bool = False, fields: set[str] | None = None,
    ) -> Node | None:
        return self.repo.get_node(node_id, summary=summary, fields=fields)

    def update_node(self, node: Node) -> Node:
        result = self.types.validate_node(node)
        if not result.ok:
            raise GraphValidationError(
                f"node type {node.type!r} validation failed: {result.errors}", result
            )
        updated = self.repo.update_node(node)
        self._fts_resync_node(updated)
        if updated.type == "author":
            # Contributor renames invalidate every indexed publication.
            for paper in self._papers_for_author(updated.id):
                self._fts_resync_paper(paper)
            for book in self._books_for_author(updated.id):
                self._fts_resync_book(book)
        return updated

    def delete_node(self, node_id: UUID) -> bool:
        existing = self.repo.get_node(node_id)
        if existing is None:
            # Idempotent: nothing to delete, no files to clean.
            return self.repo.delete_node(node_id)

        # Clean plugin-managed storage files *before* removing the row, so a
        # filesystem error aborts the whole delete rather than orphaning the
        # row. Files still referenced by another node are left in place.
        for relpath in self._owned_files(existing):
            if self._path_referenced_by_other(relpath, exclude_id=node_id):
                continue
            self._delete_storage_path(relpath)

        ok = self.repo.delete_node(node_id)
        if ok and hasattr(self.repo, "fts_delete"):
            self.repo.fts_delete(node_id)
        return ok

    def list_nodes(
        self, *, type: str | None = None, limit: int | None = None,
        summary: bool = False, fields: set[str] | None = None,
    ) -> list[Node]:
        return self.repo.list_nodes(type=type, limit=limit, summary=summary, fields=fields)

    def list_nodes_with_incoming_counts(
        self, *, type: str, edge_type: str, limit: int | None = None,
    ) -> list[tuple[Node, int]]:
        return self.repo.list_nodes_with_incoming_counts(type=type, edge_type=edge_type, limit=limit)

    def incoming_counts_by_type(self, node_id: UUID, *, edge_type: str) -> dict[str, int]:
        return self.repo.incoming_counts_by_type(node_id, edge_type=edge_type)

    def find_orphans(
        self,
        *,
        node_type: str,
        edge_type: str,
        direction: str,
        limit: int | None = None,
    ) -> list[Node]:
        """Nodes of `node_type` with zero edges of `edge_type` attached in `direction`.

        `direction="incoming"` → node has no edges of that type where it is the
        target. `direction="outgoing"` → no edges where it is the source.
        """
        if direction not in ("incoming", "outgoing"):
            raise ValueError(
                f"direction must be 'incoming' or 'outgoing', got {direction!r}"
            )
        from sqlalchemy import and_, exists, select
        from ansa_core.repository.schema import edges as edges_t, nodes as nodes_t
        from ansa_core.repository.sqlite import _row_to_node

        anchor = edges_t.c.target_id if direction == "incoming" else edges_t.c.source_id
        subq = (
            select(edges_t.c.id)
            .where(and_(edges_t.c.type == edge_type, anchor == nodes_t.c.id))
        )
        stmt = (
            select(nodes_t)
            .where(and_(nodes_t.c.type == node_type, ~exists(subq)))
            .order_by(nodes_t.c.created_at)
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        with self.repo.engine.connect() as conn:  # type: ignore[attr-defined]
            return [_row_to_node(r) for r in conn.execute(stmt)]

    def validate_node(self, node: Node) -> ValidationResult:
        return self.types.validate_node(node)

    # ---- storage-file ownership / cleanup ------------------------------

    def _owned_files(self, node: Node) -> set[str]:
        """Storage-relative paths a node owns.

        Two sources, unioned: a generic scan for any
        ``{"kind": "file_ref", "path": ...}`` dict in the node's properties,
        plus whatever plugins declare via the `ansa_node_file_refs` hook
        (covers non-standard refs like a bare scratchpad path).
        """
        paths: set[str] = set()
        props = node.properties or {}
        for value in props.values():
            if (
                isinstance(value, dict)
                and value.get("kind") == "file_ref"
                and isinstance(value.get("path"), str)
            ):
                paths.add(value["path"])
        paths |= self.plugins.node_file_refs(node)
        return paths

    def _path_referenced_by_other(self, relpath: str, *, exclude_id: UUID) -> bool:
        """True if any node other than `exclude_id` owns `relpath`.

        Guards against deleting a shared/hash-deduped blob still in use. Brute
        force over all nodes — fine at personal-KG scale.
        """
        for node in self.repo.list_nodes():
            if node.id == exclude_id:
                continue
            if relpath in self._owned_files(node):
                return True
        return False

    def _delete_storage_path(self, relpath: str) -> bool:
        """Delete a storage file from a ``{plugin}/{root}/{rel}`` path string."""
        parts = relpath.split("/", 2)
        if len(parts) != 3:
            return False
        plugin, root, rel = parts
        return self.storage.delete(plugin, root, rel, missing_ok=True)

    def _referenced_files(self) -> set[str]:
        """Every storage path referenced by any node."""
        referenced: set[str] = set()
        for node in self.repo.list_nodes():
            referenced |= self._owned_files(node)
        return referenced

    def find_orphan_files(self) -> list[str]:
        """Storage files under declared roots that no node references.

        Returns sorted ``{plugin}/{root}/{rel}`` paths. This is the file-level
        analogue of `find_orphans` (which only handles anchorless nodes).
        """
        referenced = self._referenced_files()
        on_disk: set[str] = set()
        for plugin, roots in self.plugins.storage_roots().items():
            for root in roots:
                on_disk.update(self.storage.iter_files(plugin, root))
        return sorted(on_disk - referenced)

    def prune_orphan_files(self) -> list[str]:
        """Delete every orphaned storage file. Returns the paths removed."""
        orphans = self.find_orphan_files()
        for relpath in orphans:
            self._delete_storage_path(relpath)
        return orphans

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
        added = self.repo.add_edge(edge)
        if added.type in ("authored_by", "contributed_by"):
            src = self.repo.get_node(added.source)
            if src is not None and src.type == "paper":
                self._fts_resync_paper(src)
            elif src is not None and src.type == "book":
                self._fts_resync_book(src)
        return added

    def get_edge(self, edge_id: UUID) -> Edge | None:
        return self.repo.get_edge(edge_id)

    def delete_edge(self, edge_id: UUID) -> bool:
        existing = self.repo.get_edge(edge_id)
        ok = self.repo.delete_edge(edge_id)
        if ok and existing is not None and existing.type in ("authored_by", "contributed_by"):
            src = self.repo.get_node(existing.source)
            if src is not None and src.type == "paper":
                self._fts_resync_paper(src)
            elif src is not None and src.type == "book":
                self._fts_resync_book(src)
        return ok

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
        summary: bool = False,
        fields: set[str] | None = None,
        neighbor_type: str | None = None,
        limit: int | None = None,
    ) -> list[tuple[Edge, Node]]:
        return list(self.repo.neighbors(
            node_id, edge_type=edge_type, direction=direction, summary=summary,
            fields=fields, neighbor_type=neighbor_type, limit=limit,
        ))

    # ---- queries -------------------------------------------------------

    def query(
        self, spec: dict, *, summary: bool = False, fields: set[str] | None = None,
    ) -> list[Node]:
        from ansa_core.repository.sqlite import _row_to_node

        stmt = compile_query(spec, summary=summary, fields=fields)
        with self.repo.engine.connect() as conn:  # type: ignore[attr-defined]
            return [_row_to_node(r) for r in conn.execute(stmt)]

    # ---- search --------------------------------------------------------

    def search(
        self,
        q: str,
        *,
        type: str | None = None,
        limit: int = 50,
        authors: list[str] | None = None,
    ) -> list[dict]:
        if not hasattr(self.repo, "search"):
            return []
        return self.repo.search(q, type=type, limit=limit, authors=authors)

    def similar(
        self,
        node_id: UUID | Node,
        *,
        limit: int = 10,
        type: str | None = None,
    ) -> list[dict]:
        """Exact cosine similarity over `properties.embedding`, excluding the anchor.

        Accept an already-fetched anchor to avoid reloading its embedding.
        Candidates default to the anchor's type.
        """
        anchor = (
            node_id if isinstance(node_id, Node) else self.get_node(node_id, fields={"embedding"})
        )
        if anchor is None:
            return []
        anchor_emb = (anchor.properties or {}).get("embedding")
        if not anchor_emb or limit == 0:
            return []
        anchor_norm = _l2(anchor_emb)
        if anchor_norm == 0.0:
            return []
        ntype = type if type is not None else anchor.type

        def scored():
            for nid, props in self.repo.iter_similarity_candidates(anchor.id, type=ntype):
                emb = props.pop("embedding", None)
                if not emb or len(emb) != len(anchor_emb):
                    continue
                denom = anchor_norm * _l2(emb)
                if denom != 0.0:
                    yield _dot(anchor_emb, emb) / denom, nid, props

        score_key = itemgetter(0)
        # Keep the old slice semantics for direct callers with a negative limit.
        top = (
            nlargest(limit, scored(), key=score_key) if limit > 0
            else sorted(scored(), key=score_key, reverse=True)[:limit]
        )
        display_types = {"title": str, "citekey": str, "year": (int, str)}
        return [
            {
                "node_id": nid,
                "type": ntype,
                "score": score,
                **{
                    key: props.get(key) if isinstance(props.get(key), allowed) else None
                    for key, allowed in display_types.items()
                },
            }
            for score, nid, props in top
        ]

    # Node types the FTS index covers (must match `rebuild_fts`).
    _FTS_INDEXED_TYPES = ("paper", "book", "note", "collection")

    def fts_status(self) -> dict:
        """Report FTS index health: indexed rows vs indexable nodes.

        ``stale`` is True when the counts disagree — i.e. some indexable node
        is missing from the index (or an orphan row lingers), which a
        `fts rebuild` resolves. Lets a scheduled job detect drift.
        """
        if not hasattr(self.repo, "fts_count"):
            return {"enabled": False, "indexed": 0, "indexable": 0, "stale": False}
        indexed = self.repo.fts_count()
        indexable = self.repo.count_nodes(types=self._FTS_INDEXED_TYPES)
        return {
            "enabled": True,
            "indexed": indexed,
            "indexable": indexable,
            "stale": indexed != indexable,
        }

    def rebuild_fts(self) -> int:
        """Rebuild the FTS index from current node state. Returns row count."""
        if not hasattr(self.repo, "fts_clear"):
            return 0
        self.repo.fts_clear()
        count = 0
        for paper in self.repo.list_nodes(type="paper"):
            self._fts_resync_paper(paper)
            count += 1
        for book in self.repo.list_nodes(type="book"):
            self._fts_resync_book(book)
            count += 1
        for note in self.repo.list_nodes(type="note"):
            self._fts_resync_note(note)
            count += 1
        for coll in self.repo.list_nodes(type="collection"):
            self._fts_resync_collection(coll)
            count += 1
        return count

    # ---- FTS internals -------------------------------------------------

    def _fts_resync_node(self, node: Node) -> None:
        if node.type == "paper":
            self._fts_resync_paper(node)
        elif node.type == "book":
            self._fts_resync_book(node)
        elif node.type == "note":
            self._fts_resync_note(node)
        elif node.type == "collection":
            self._fts_resync_collection(node)

    def _fts_resync_collection(self, coll: Node) -> None:
        """Index a collection: name (as title) + description (as abstract)."""
        if not hasattr(self.repo, "fts_upsert"):
            return
        props = coll.properties or {}
        title = props.get("name") or ""
        description = props.get("description") or ""
        self.repo.fts_upsert(
            coll.id, type="collection",
            title=title, abstract=description, authors_text="",
        )

    def _fts_resync_note(self, note: Node) -> None:
        """Index a note: title + body (read from storage) + tags as authors_text."""
        if not hasattr(self.repo, "fts_upsert"):
            return
        props = note.properties or {}
        title = props.get("title") or ""
        # Body lives on disk at notes/notes/<id>.md. Missing file = empty body.
        body = ""
        try:
            full = self.storage.get("notes", "notes", f"{note.id}.md")
            body = full.read_text(encoding="utf-8")
        except Exception:
            pass
        tags = props.get("tags") or []
        tags_text = " ".join(str(t) for t in tags) if tags else ""
        self.repo.fts_upsert(
            note.id, type="note",
            title=title, abstract=body, authors_text=tags_text,
        )

    def _fts_resync_paper(self, paper: Node) -> None:
        if not hasattr(self.repo, "fts_upsert"):
            return
        props = paper.properties or {}
        title = props.get("title") or ""
        abstract = props.get("abstract") or ""
        authors_text = self._authors_text(paper.id)
        self.repo.fts_upsert(
            paper.id, type="paper",
            title=title, abstract=abstract, authors_text=authors_text,
        )

    def _fts_resync_book(self, book: Node) -> None:
        if not hasattr(self.repo, "fts_upsert"):
            return
        props = book.properties or {}
        title = " ".join(
            str(value) for value in (props.get("title"), props.get("subtitle"))
            if value
        )
        description_parts = [
            props.get("description"), props.get("publisher"), props.get("series"),
            props.get("isbn_10"), props.get("isbn_13"),
        ]
        description_parts.extend(props.get("subjects") or [])
        abstract = " ".join(str(value) for value in description_parts if value)
        self.repo.fts_upsert(
            book.id,
            type="book",
            title=title,
            abstract=abstract,
            authors_text=self._contributors_text(book.id),
        )

    def _authors_text(self, paper_id: UUID) -> str:
        return self._names_via_edge(paper_id, "authored_by")

    def _contributors_text(self, book_id: UUID) -> str:
        return self._names_via_edge(book_id, "contributed_by")

    def _names_via_edge(self, node_id: UUID, edge_type: str) -> str:
        names: list[str] = []
        for _edge, neighbor in self.repo.neighbors(
            node_id, edge_type=edge_type, direction="out",
        ):
            if neighbor.type == "author":
                name = (neighbor.properties or {}).get("name")
                if name:
                    names.append(str(name))
        return " ".join(names)

    def _papers_for_author(self, author_id: UUID) -> list[Node]:
        papers: list[Node] = []
        for _edge, neighbor in self.repo.neighbors(
            author_id, edge_type="authored_by", direction="in",
        ):
            if neighbor.type == "paper":
                papers.append(neighbor)
        return papers

    def _books_for_author(self, author_id: UUID) -> list[Node]:
        books: list[Node] = []
        for _edge, neighbor in self.repo.neighbors(
            author_id, edge_type="contributed_by", direction="in",
        ):
            if neighbor.type == "book":
                books.append(neighbor)
        return books


def _l2(v: list[float]) -> float:
    return math.sqrt(sum(float(x) * float(x) for x in v))


def _dot(a: list[float], b: list[float]) -> float:
    return sum(float(x) * float(y) for x, y in zip(a, b))
