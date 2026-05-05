"""Alembic environment for ansa-core.

Two modes:

- **Programmatic** (the daemon, `SQLiteRepository`, `ansa db migrate`): the
  caller supplies an open Connection via ``config.attributes["connection"]``.
  We bind alembic to it and run migrations in-process. This is what makes
  ``sqlite:///:memory:`` work — a second engine wouldn't see the same DB.

- **CLI** (``alembic upgrade head`` from the source tree): we fall back to
  ``config.get_main_option("sqlalchemy.url")`` or the ``ANSA_DB_URL`` env
  var, build an engine, and drive it the standard way.
"""
from __future__ import annotations

import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from ansa_core.repository.schema import metadata as target_metadata

config = context.config


def _resolved_url() -> str | None:
    return (
        config.get_main_option("sqlalchemy.url")
        or os.environ.get("ANSA_DB_URL")
        or None
    )


def run_migrations_offline() -> None:
    url = _resolved_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        return

    url = _resolved_url()
    if url:
        config.set_main_option("sqlalchemy.url", url)
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as conn:
        context.configure(
            connection=conn,
            target_metadata=target_metadata,
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
