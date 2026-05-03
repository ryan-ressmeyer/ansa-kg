# ANSA-KG

**A**nastomotic **N**ode **S**tore & **A**PI — a minimal, plugin-extensible knowledge-graph core.

The name comes from *ansa* (Latin for "loop" or "handle"; in anatomy, a small anastomotic loop). It captures what the tool is for: weaving previously separate knowledge into a network where flow becomes possible across the joins.

## Status

Planning phase. No code yet. Design is in [`PLANNING.md`](./PLANNING.md).

## What it is

A general-purpose knowledge-graph tool with a tiny core (typed nodes, edges, queries) and an explicit plugin contract (schemas, importers, storage policies, enrichers, UI extensions, CLI commands). Research papers will be the first reference plugin, but the tool is not paper-specific.

The intended host is Rust; plugins are WASM modules loaded via Extism, so plugin authors can use any language that targets WASM. Default storage is SQLite. The CLI (`ansa`) is the canonical surface for both humans and agents — no MCP, no special protocol.

See [`PLANNING.md`](./PLANNING.md) for the full design.

## Naming

- **Project / repo:** `ansa-kg`
- **Binary / CLI:** `ansa`
