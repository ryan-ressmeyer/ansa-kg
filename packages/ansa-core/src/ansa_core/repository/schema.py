"""SQLAlchemy Core schema. Single source of truth for the graph DB."""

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
)

metadata = MetaData()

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
