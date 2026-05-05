"""Helpers for driving alembic against an open Connection.

Programmatic alembic use, so callers don't have to ship/find an
``alembic.ini``. The migrations directory is resolved via
``importlib.resources`` so this works from a wheel as well as the source
tree.
"""
from __future__ import annotations

import logging
from importlib import resources
from pathlib import Path
from typing import Optional

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.engine import Connection, Engine

logger = logging.getLogger(__name__)


def _script_location() -> str:
    """Filesystem path to the migrations directory inside ``ansa_core``."""
    return str(resources.files("ansa_core").joinpath("migrations"))


def _build_config(connection: Connection) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", _script_location())
    cfg.attributes["connection"] = connection
    return cfg


def head_revision() -> str:
    cfg = Config()
    cfg.set_main_option("script_location", _script_location())
    script = ScriptDirectory.from_config(cfg)
    head = script.get_current_head()
    if head is None:
        raise RuntimeError("alembic script directory has no head revision")
    return head


def current_revision(connection: Connection) -> Optional[str]:
    return MigrationContext.configure(connection).get_current_revision()


def has_table(connection: Connection, name: str) -> bool:
    return inspect(connection).has_table(name)


def upgrade_to_head(engine: Engine) -> None:
    """Bring the DB at ``engine`` to head, handling the legacy-DB case.

    Three states:

    1. ``alembic_version`` absent and no ``nodes`` table — fresh DB; run
       ``upgrade head``.
    2. ``alembic_version`` absent but ``nodes`` exists — pre-alembic dev DB;
       stamp 0001 (logged once) then upgrade to head.
    3. ``alembic_version`` present — at or behind head; upgrade is a no-op
       at head.
    """
    with engine.begin() as conn:
        cfg = _build_config(conn)
        has_version = has_table(conn, "alembic_version")
        has_nodes = has_table(conn, "nodes")
        if not has_version and has_nodes:
            logger.warning(
                "ansa-core: pre-alembic schema detected at %s; stamping 0001",
                engine.url,
            )
            command.stamp(cfg, "0001")
        command.upgrade(cfg, "head")


def verify_at_head(engine: Engine) -> None:
    """Raise if the DB isn't at head. Used when ANSA_AUTO_MIGRATE=0."""
    head = head_revision()
    with engine.connect() as conn:
        current = current_revision(conn)
    if current != head:
        raise RuntimeError(
            f"ansa-core: schema at {engine.url} is at revision {current!r}, "
            f"expected head {head!r}; ANSA_AUTO_MIGRATE=0 disables auto-upgrade. "
            f"Run `ansa db migrate` to upgrade."
        )
