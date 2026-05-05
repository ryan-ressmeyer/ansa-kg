"""Schema-migration lifecycle for SQLiteRepository."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, inspect

from ansa_core import Graph
from ansa_core.repository import SQLiteRepository
from ansa_core.repository.migrations import current_revision, head_revision


def _has(engine, name: str) -> bool:
    with engine.connect() as conn:
        return inspect(conn).has_table(name)


def test_fresh_db_reaches_head(tmp_path):
    url = f"sqlite:///{tmp_path / 'fresh.db'}"
    SQLiteRepository(url, use_migrations=True)
    engine = create_engine(url, future=True)
    try:
        assert _has(engine, "nodes")
        assert _has(engine, "edges")
        assert _has(engine, "alembic_version")
        with engine.connect() as conn:
            assert current_revision(conn) == head_revision()
    finally:
        engine.dispose()


def test_legacy_db_gets_stamped(tmp_path):
    """A DB built with use_migrations=False (the legacy path) should be
    stamped + upgraded the next time it's opened with use_migrations=True,
    rather than crashing on duplicate-table errors."""
    url = f"sqlite:///{tmp_path / 'legacy.db'}"
    # Build the schema the old way and write a node so the DB is non-empty.
    g = Graph(SQLiteRepository(url, use_migrations=False), storage_root=tmp_path / "s")
    g.add_node("paper", {"title": "T", "authors": ["A"]})

    # Now reopen with migrations on; should not raise.
    SQLiteRepository(url, use_migrations=True)

    engine = create_engine(url, future=True)
    try:
        assert _has(engine, "alembic_version")
        with engine.connect() as conn:
            assert current_revision(conn) == head_revision()
            row = conn.exec_driver_sql("SELECT count(*) FROM nodes").first()
            assert row[0] == 1
    finally:
        engine.dispose()


def test_auto_migrate_disabled_raises_when_behind(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'behind.db'}"
    # Build legacy schema (no alembic_version row).
    SQLiteRepository(url, use_migrations=False)

    monkeypatch.setenv("ANSA_AUTO_MIGRATE", "0")
    with pytest.raises(RuntimeError, match="ANSA_AUTO_MIGRATE=0"):
        SQLiteRepository(url, use_migrations=True)


def test_auto_migrate_disabled_passes_when_at_head(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'athead.db'}"
    SQLiteRepository(url, use_migrations=True)  # bring to head with auto on

    monkeypatch.setenv("ANSA_AUTO_MIGRATE", "0")
    # Should be a no-op verification, not a raise.
    SQLiteRepository(url, use_migrations=True)
