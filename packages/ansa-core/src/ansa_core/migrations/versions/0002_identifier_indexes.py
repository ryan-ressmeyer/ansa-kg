"""Index exact and canonical identifiers on SQLite.

Revision ID: 0002
Revises: 0001
"""

from alembic import op
from ansa_core.repository.schema import IDENTIFIER_INDEXES
from sqlalchemy.schema import CreateIndex, DropIndex

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        for index in IDENTIFIER_INDEXES:
            # A pre-Alembic DB may have been built from current metadata.
            op.execute(CreateIndex(index, if_not_exists=True))


def downgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        for index in reversed(IDENTIFIER_INDEXES):
            op.execute(DropIndex(index, if_exists=True))
