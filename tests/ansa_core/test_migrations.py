"""Schema-migration lifecycle for SQLiteRepository."""
from __future__ import annotations

import pytest
from alembic import command
from ansa_core import Graph
from ansa_core.query import compile_query
from ansa_core.repository import SQLiteRepository
from ansa_core.repository.migrations import (
    _build_config,
    current_revision,
    head_revision,
)
from sqlalchemy import create_engine, inspect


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


@pytest.mark.parametrize("origin", ["fresh", "0001", "pre-alembic", "schema-only"])
def test_identifier_indexes_are_used(origin, tmp_path):
    url = f"sqlite:///{tmp_path / 'identifiers.db'}"
    if origin in ("0001", "pre-alembic"):
        engine = create_engine(url)
        with engine.begin() as conn:
            command.upgrade(_build_config(conn), "0001")
            conn.exec_driver_sql("""
                INSERT INTO nodes VALUES
                  ('8ef61134-d241-48c7-9ae9-faac1412269b', 'paper',
                   '{"doi":" DOI:10.1234/Mixed). "}', 'manual', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """)
            if origin == "pre-alembic":
                conn.exec_driver_sql("DROP TABLE alembic_version")
        engine.dispose()

    repo = SQLiteRepository(url, use_migrations=origin != "schema-only")
    with repo.engine.connect() as conn:
        for field, condition, index in [
            ("citekey", "Key", "ix_nodes_citekey"),
            ("citekey", {"in": ["Key", "another"]}, "ix_nodes_citekey"),
            ("doi", {"eq": " DOI:10.1234/Mixed). "}, "ix_nodes_doi"),
            ("doi", {"in": ["10.1234/mixed).", "another"]}, "ix_nodes_doi"),
            ("doi", {"doi_in": ["10.1234/mixed)."]}, "ix_nodes_canonical_doi"),
            (
                "target_doi",
                {"doi_in": ["10.1234/mixed)."]},
                "ix_nodes_canonical_target_doi",
            ),
        ]:
            typ = "cite_candidate" if field == "target_doi" else "paper"
            stmt = compile_query({"type": typ, "where": {field: condition}})
            sql = stmt.compile(
                dialect=conn.dialect, compile_kwargs={"render_postcompile": True}
            )
            params = tuple(sql.params[name] for name in sql.positiontup)
            plan = conn.exec_driver_sql(f"EXPLAIN QUERY PLAN {sql}", params).all()
            assert any(index in row[3] and "<expr>=?" in row[3] for row in plan), plan
        if origin in ("0001", "pre-alembic"):
            exact = compile_query(
                {"type": "paper", "where": {"doi": "10.1234/mixed)."}}
            )
            canonical = compile_query(
                {
                    "type": "paper",
                    "where": {"doi": {"doi_in": ["10.1234/mixed)."]}},
                }
            )
            assert conn.execute(exact).first() is None
            assert (
                conn.execute(canonical).one().properties["doi"]
                == " DOI:10.1234/Mixed). "
            )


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
