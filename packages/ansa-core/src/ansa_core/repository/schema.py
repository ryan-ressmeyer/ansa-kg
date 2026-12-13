"""SQLAlchemy Core schema. Single source of truth for the graph DB.

The `nodes`/`edges` tables are dialect-portable. The `nodes_fts` virtual
table (FTS5) is SQLite-specific; it is created out-of-band on connect by
`SQLiteRepository` and is *not* part of the SQLAlchemy metadata. Other
dialects simply skip the FTS path.
"""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    String,
    Table,
    literal_column,
)

from ansa_core.identifiers import sqlite_canonical_doi

metadata = MetaData()

# FTS5 virtual table for full-text search.
#
# Columns: title, abstract, authors_text are tokenized; node_id and type are
# UNINDEXED — stored verbatim, queryable for filtering, but not part of the
# tokenization stream. We keep `type` here so a single FTS table can cover
# multiple node types in the future without an extra join.
FTS_TABLE_NAME = "nodes_fts"
FTS_DDL = f"""
CREATE VIRTUAL TABLE IF NOT EXISTS {FTS_TABLE_NAME} USING fts5(
    node_id UNINDEXED,
    type UNINDEXED,
    title,
    abstract,
    authors_text,
    tokenize = 'porter unicode61'
)
"""

nodes = Table(
    "nodes",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("type", String, nullable=False),
    Column("properties", JSON, nullable=False, default=dict),
    Column("provenance", String, nullable=False, default="manual"),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Index("ix_nodes_type", "type"),
)

IDENTIFIER_FIELDS = frozenset({"citekey", "doi"})
DOI_FIELDS = frozenset({"doi", "target_doi"})


def identifier_column(field: str, table=nodes):
    """JSON identifier expression with a literal path for SQLite's planner."""
    if field not in IDENTIFIER_FIELDS | DOI_FIELDS:
        raise ValueError(f"not an identifier property: {field!r}")
    return table.c.properties[literal_column(f"'$.\"{field}\"'")]


# Non-unique: keep legacy data intact and detect ambiguity at read time. The
# type column also supports queries scoped to papers or citation candidates.
IDENTIFIER_INDEXES = (
    Index("ix_nodes_citekey", identifier_column("citekey").as_string(), nodes.c.type),
    Index("ix_nodes_doi", identifier_column("doi").as_string(), nodes.c.type),
    Index(
        "ix_nodes_canonical_doi",
        sqlite_canonical_doi(identifier_column("doi").as_string()),
        nodes.c.type,
    ),
    Index(
        "ix_nodes_canonical_target_doi",
        sqlite_canonical_doi(identifier_column("target_doi").as_string()),
        nodes.c.type,
    ),
)
for index in IDENTIFIER_INDEXES:
    index.ddl_if(dialect="sqlite")

edges = Table(
    "edges",
    metadata,
    Column("id", String(36), primary_key=True),
    Column(
        "source_id",
        String(36),
        ForeignKey("nodes.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column(
        "target_id",
        String(36),
        ForeignKey("nodes.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("type", String, nullable=False),
    Column("properties", JSON, nullable=False, default=dict),
    Column("provenance", String, nullable=False, default="manual"),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Index("ix_edges_source_type", "source_id", "type"),
    Index("ix_edges_target_type", "target_id", "type"),
    Index("ix_edges_type", "type"),
)
