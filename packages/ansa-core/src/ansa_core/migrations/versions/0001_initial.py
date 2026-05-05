"""initial schema: nodes, edges, indexes, FTS5 (sqlite-only)

Revision ID: 0001
Revises:
Create Date: 2026-05-04
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from ansa_core.repository.schema import FTS_DDL

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "nodes",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("properties", sa.JSON(), nullable=False),
        sa.Column("provenance", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_nodes_type", "nodes", ["type"])

    op.create_table(
        "edges",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "source_id",
            sa.String(length=36),
            sa.ForeignKey("nodes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "target_id",
            sa.String(length=36),
            sa.ForeignKey("nodes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("properties", sa.JSON(), nullable=False),
        sa.Column("provenance", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_edges_source_type", "edges", ["source_id", "type"])
    op.create_index("ix_edges_target_type", "edges", ["target_id", "type"])
    op.create_index("ix_edges_type", "edges", ["type"])

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute(FTS_DDL)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TABLE IF EXISTS nodes_fts")
    op.drop_index("ix_edges_type", table_name="edges")
    op.drop_index("ix_edges_target_type", table_name="edges")
    op.drop_index("ix_edges_source_type", table_name="edges")
    op.drop_table("edges")
    op.drop_index("ix_nodes_type", table_name="nodes")
    op.drop_table("nodes")
