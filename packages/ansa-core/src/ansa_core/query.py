"""Minimal query DSL.

Phase 0 scope (deliberately small, per design principle 8):

  type: paper                      # required: node type filter
  where:                           # property filters
    year: { ge: 2020 }             # ops: eq, ne, gt, ge, lt, le, in
    doi: "10.1038/foo"             # bare scalar = eq
  outgoing_edges:                  # optional one-hop traversal
    type: cites
    to: { type: paper, where: {...} }
  incoming_edges:                  # alternative direction
    type: cites
    from: { type: paper, where: {...} }
  order_by: created_at             # property or column name
  limit: 50

Compiles to SQLAlchemy Core SELECTs. Returns rows as Node-shaped dicts.
Array `contains`, multi-hop traversal, and aggregations are deferred until
real queries demand them.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import and_, exists, select

from ansa_core.identifiers import canonical_doi, sqlite_canonical_doi
from ansa_core.repository.schema import (
    DOI_FIELDS,
    IDENTIFIER_FIELDS,
    edges,
    identifier_column,
    nodes,
)
from ansa_core.repository.sqlite import node_columns

_BUILTIN_COLS = {"id", "type", "provenance", "created_at", "updated_at"}
_OPS = {"eq", "ne", "gt", "ge", "lt", "le", "in"}


def _column_for(field: str, table=nodes):
    """Resolve a field name to an expression on `table`.

    Built-in columns (id, type, ...) map to real columns; everything else
    is treated as a JSON property path.
    """
    if field in _BUILTIN_COLS:
        return table.c[field]
    return table.c.properties[field]


def _coerce(col, value: Any):
    """Cast a JSON-extracted column to the SQL type of `value`.

    SQLAlchemy's JSON indexing wraps with `JSON_QUOTE`, which makes
    numeric comparisons compare as text. `.as_integer()` / `.as_float()` /
    `.as_string()` / `.as_boolean()` strip that wrapping.
    """
    # Built-in column expressions don't have `as_*`; pass through.
    if not hasattr(col, "as_integer"):
        return col
    if isinstance(value, bool):
        return col.as_boolean()
    if isinstance(value, int):
        return col.as_integer()
    if isinstance(value, float):
        return col.as_float()
    return col.as_string()


def _apply_op(col, op: str, value: Any):
    typed = _coerce(col, value)
    if op == "eq":
        return typed == value
    if op == "ne":
        return typed != value
    if op == "gt":
        return typed > value
    if op == "ge":
        return typed >= value
    if op == "lt":
        return typed < value
    if op == "le":
        return typed <= value
    if op == "in":
        if not isinstance(value, (list, tuple)):
            raise ValueError("'in' op requires a list value")
        sample = value[0] if value else ""
        typed = _coerce(col, sample)
        return typed.in_(value)
    raise ValueError(f"unknown op {op!r}")


def _compile_where(where: dict, table=nodes):
    clauses = []
    for field, condition in where.items():
        ops = condition if isinstance(condition, dict) else {"eq": condition}
        for op, value in ops.items():
            if op == "doi_in" and field in DOI_FIELDS:
                if not isinstance(value, (list, tuple)) or not all(
                    isinstance(v, str) for v in value
                ):
                    raise ValueError("'doi_in' op requires a list of strings")
                col = sqlite_canonical_doi(identifier_column(field, table).as_string())
                clauses.append(col.in_([canonical_doi(v) for v in value]))
                continue
            if op not in _OPS:
                raise ValueError(f"unknown op {op!r} for field {field!r}")
            if op in {"eq", "in"} and field in IDENTIFIER_FIELDS:
                col = identifier_column(field, table)
            else:
                col = _column_for(field, table)
            clauses.append(_apply_op(col, op, value))
    return clauses


def _node_subselect(spec: dict):
    """Build a SELECT that yields node ids matching the given spec.

    Used inside edge-traversal EXISTS clauses.
    """
    stmt = select(nodes.c.id)
    clauses = []
    if "type" in spec:
        clauses.append(nodes.c.type == spec["type"])
    if "where" in spec:
        clauses.extend(_compile_where(spec["where"]))
    if clauses:
        stmt = stmt.where(and_(*clauses))
    return stmt


def compile_query(
    spec: dict, *, summary: bool = False, fields: set[str] | None = None,
):
    """Compile a query spec dict to a SQLAlchemy SELECT statement on `nodes`."""
    if not isinstance(spec, dict):
        raise ValueError("query spec must be a dict")

    stmt = select(*node_columns(summary=summary, fields=fields))
    clauses = []

    if "type" in spec:
        clauses.append(nodes.c.type == spec["type"])

    if "where" in spec:
        clauses.extend(_compile_where(spec["where"]))

    if "outgoing_edges" in spec and "incoming_edges" in spec:
        raise ValueError(
            "Phase 0 supports either outgoing_edges OR incoming_edges, not both"
        )

    if "outgoing_edges" in spec:
        traversal = spec["outgoing_edges"]
        target_spec = traversal.get("to") or {}
        target_ids = _node_subselect(target_spec).scalar_subquery()
        edge_clauses = [edges.c.source_id == nodes.c.id, edges.c.target_id.in_(target_ids)]
        if "type" in traversal:
            edge_clauses.append(edges.c.type == traversal["type"])
        clauses.append(exists(select(1).where(and_(*edge_clauses))))

    if "incoming_edges" in spec:
        traversal = spec["incoming_edges"]
        source_spec = traversal.get("from") or {}
        source_ids = _node_subselect(source_spec).scalar_subquery()
        edge_clauses = [edges.c.target_id == nodes.c.id, edges.c.source_id.in_(source_ids)]
        if "type" in traversal:
            edge_clauses.append(edges.c.type == traversal["type"])
        clauses.append(exists(select(1).where(and_(*edge_clauses))))

    if clauses:
        stmt = stmt.where(and_(*clauses))

    if "order_by" in spec:
        col = _column_for(spec["order_by"])
        stmt = stmt.order_by(col)

    if "limit" in spec:
        stmt = stmt.limit(int(spec["limit"]))

    return stmt
