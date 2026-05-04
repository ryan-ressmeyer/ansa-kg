# ANSA-KG

**A**nastomotic **N**ode **S**tore & **A**PI — a minimal, plugin-extensible knowledge-graph core.

The name comes from *ansa* (Latin for "loop" or "handle"; in anatomy, a small anastomotic loop). It captures what the tool is for: weaving previously separate knowledge into a network where flow becomes possible across the joins.

## Status

Planning phase. No code yet. Design is in [`PLANNING.md`](./PLANNING.md).

## What it is

A general-purpose knowledge-graph tool with a tiny core (typed nodes, edges, queries) and an explicit plugin contract (schemas, importers, storage policies, enrichers, UI extensions, CLI commands). Research papers will be the first reference plugin, but the tool is not paper-specific.

The host is Python; plugins are pip-installable Python packages discovered via [Pluggy](https://pluggy.readthedocs.io/) (the same plugin system used by pytest and Datasette). Default storage is SQLite, accessed through SQLAlchemy Core so Postgres/DuckDB are swappable later. The CLI (`ansa`) is the canonical surface for both humans and agents — no MCP, no special protocol.

See [`PLANNING.md`](./PLANNING.md) for the full design.

## Naming

- **Project / repo:** `ansa-kg`
- **Binary / CLI:** `ansa`
