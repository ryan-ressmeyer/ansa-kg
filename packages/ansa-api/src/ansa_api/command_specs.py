"""CommandSpecs for the core CLI (node, edge, query, neighbors, type,
plugin, search, fts).

The dynamic remote CLI rebuilds these client-side when talking to a
daemon that doesn't have the plugin installed locally. The static CLI
keeps its own Click definitions in `ansa_cli.main`; specs here are the
on-the-wire view of the same surface.
"""

from __future__ import annotations

from ansa_plugin_sdk import Arg, ArgBind, CommandSpec, Render, Route


def _opt(name: str, type: str = "str", **kw) -> Arg:
    bind = kw.pop("bind", ArgBind(target="client_only"))
    return Arg(name=name, type=type, bind=bind, **kw)


def _arg(name: str, **kw) -> Arg:
    bind = kw.pop("bind", ArgBind(target="path_param", name=name))
    return Arg(name=name, is_argument=True, required=True, bind=bind, **kw)


def core_command_specs() -> list[CommandSpec]:
    """Specs for every command currently defined statically in `ansa_cli.main`.

    Mirrors the existing surface 1:1 — same arg names, defaults, types,
    help. The dynamic CLI runs this list through its builder to produce
    Click commands identical in shape to the static ones.
    """
    specs: list[CommandSpec] = [
        # ---- node ------------------------------------------------------
        CommandSpec(
            name="add",
            group_path=["node"],
            help="Create a node.",
            args=[
                Arg(name="ntype", cli_name="--type", required=True,
                    help="Node type.", bind=ArgBind(target="body", name="type")),
                Arg(name="props", default="{}",
                    help="Properties as JSON or YAML; '@FILE' or '-' (stdin).",
                    bind=ArgBind(target="body_structured", name="properties")),
                Arg(name="provenance", default="manual", show_default=True,
                    bind=ArgBind(target="body", name="provenance")),
            ],
            route=Route(method="POST", path="/nodes", body_style="json"),
        ),
        CommandSpec(
            name="get",
            group_path=["node"],
            help="Fetch a node by id.",
            args=[
                _arg("node_id"),
                # Lean by default (strip _raw/embedding/text); --full keeps them.
                Arg(name="full", flag_pair=True, default=False,
                    help="Include heavy fields (_raw, embedding, text).",
                    bind=ArgBind(target="query", name="summary", transform="negate")),
                Arg(name="fields", cli_name="--fields",
                    help="Comma-separated property keys to keep.",
                    bind=ArgBind(target="query", name="fields")),
            ],
            route=Route(method="GET", path="/nodes/{node_id}"),
        ),
        CommandSpec(
            name="list",
            group_path=["node"],
            help="List nodes.",
            args=[
                Arg(name="ntype", cli_name="--type", help="Filter by type.",
                    bind=ArgBind(target="query", name="type")),
                Arg(name="limit", type="int",
                    bind=ArgBind(target="query", name="limit")),
                # Lean by default (strip _raw/embedding/text); --full keeps them.
                Arg(name="full", flag_pair=True, default=False,
                    help="Include heavy fields (_raw, embedding, text).",
                    bind=ArgBind(target="query", name="summary", transform="negate")),
                Arg(name="fields", cli_name="--fields",
                    help="Comma-separated property keys to keep.",
                    bind=ArgBind(target="query", name="fields")),
            ],
            route=Route(method="GET", path="/nodes"),
        ),
        CommandSpec(
            name="update",
            group_path=["node"],
            help="Replace a node's properties.",
            args=[
                _arg("node_id"),
                Arg(name="props", required=True,
                    help="Replacement properties as JSON/YAML; "
                         "'@FILE' or '-' (stdin).",
                    bind=ArgBind(target="body_structured", name="properties")),
                Arg(name="provenance",
                    bind=ArgBind(target="body", name="provenance")),
            ],
            route=Route(method="PATCH", path="/nodes/{node_id}",
                        body_style="json"),
        ),
        CommandSpec(
            name="rm",
            group_path=["node"],
            help="Delete a node.",
            args=[_arg("node_id")],
            route=Route(method="DELETE", path="/nodes/{node_id}"),
        ),
        # ---- edge ------------------------------------------------------
        CommandSpec(
            name="add",
            group_path=["edge"],
            help="Create an edge.",
            args=[
                Arg(name="source", required=True,
                    bind=ArgBind(target="body", name="source")),
                Arg(name="target", required=True,
                    bind=ArgBind(target="body", name="target")),
                Arg(name="etype", cli_name="--type", required=True,
                    bind=ArgBind(target="body", name="type")),
                Arg(name="props", default="{}",
                    help="Properties as JSON or YAML; '@FILE' or '-' (stdin).",
                    bind=ArgBind(target="body_structured", name="properties")),
                Arg(name="provenance", default="manual", show_default=True,
                    bind=ArgBind(target="body", name="provenance")),
            ],
            route=Route(method="POST", path="/edges", body_style="json"),
        ),
        CommandSpec(
            name="list",
            group_path=["edge"],
            help="List edges.",
            args=[
                Arg(name="source",
                    bind=ArgBind(target="query", name="source")),
                Arg(name="target",
                    bind=ArgBind(target="query", name="target")),
                Arg(name="etype", cli_name="--type",
                    bind=ArgBind(target="query", name="type")),
                Arg(name="limit", type="int",
                    bind=ArgBind(target="query", name="limit")),
            ],
            route=Route(method="GET", path="/edges"),
        ),
        CommandSpec(
            name="rm",
            group_path=["edge"],
            help="Delete an edge.",
            args=[_arg("edge_id")],
            route=Route(method="DELETE", path="/edges/{edge_id}"),
        ),
        # ---- query -----------------------------------------------------
        CommandSpec(
            name="run",
            group_path=["query"],
            help="Execute a query spec (provide --inline YAML or --file PATH).",
            args=[
                Arg(name="inline_yaml", cli_name="--inline",
                    help="Inline YAML query spec.",
                    bind=ArgBind(target="body_yaml_inline")),
                Arg(name="file_path", cli_name="--file", type="path",
                    help="Path to YAML query file.",
                    bind=ArgBind(target="body_yaml_file")),
                Arg(name="full", flag_pair=True, default=False,
                    help="Include heavy fields (_raw, embedding, text).",
                    bind=ArgBind(target="query", name="summary",
                                 transform="negate")),
                Arg(name="fields", cli_name="--fields",
                    help="Comma-separated property keys to keep.",
                    bind=ArgBind(target="query", name="fields")),
            ],
            route=Route(method="POST", path="/query", body_style="json"),
        ),
        # ---- orphans ---------------------------------------------------
        CommandSpec(
            name="list",
            group_path=["orphans"],
            help="List nodes of TYPE with no EDGE attached in DIRECTION.",
            args=[
                Arg(name="ntype", cli_name="--type", required=True,
                    help="Node type to scan.",
                    bind=ArgBind(target="query", name="type")),
                Arg(name="edge_type", cli_name="--edge", required=True,
                    help="Anchor edge type.",
                    bind=ArgBind(target="query", name="edge")),
                Arg(name="direction", type="choice",
                    choices=["incoming", "outgoing"], required=True,
                    bind=ArgBind(target="query", name="direction")),
                Arg(name="limit", type="int",
                    bind=ArgBind(target="query", name="limit")),
            ],
            route=Route(method="GET", path="/orphans"),
        ),
        # ---- neighbors -------------------------------------------------
        CommandSpec(
            name="neighbors",
            help="List neighbors of a node (one hop).",
            args=[
                _arg("node_id"),
                Arg(name="edge_type", cli_name="--edge",
                    bind=ArgBind(target="query", name="edge")),
                Arg(name="direction", type="choice",
                    choices=["out", "in", "both"], default="both",
                    bind=ArgBind(target="query", name="direction")),
                Arg(name="full", flag_pair=True, default=False,
                    help="Include heavy fields (_raw, embedding, text).",
                    bind=ArgBind(target="query", name="summary",
                                 transform="negate")),
                Arg(name="fields", cli_name="--fields",
                    help="Comma-separated property keys to keep.",
                    bind=ArgBind(target="query", name="fields")),
            ],
            route=Route(method="GET", path="/nodes/{node_id}/neighbors"),
        ),
        # ---- type ------------------------------------------------------
        CommandSpec(
            name="list",
            group_path=["type"],
            help="List all registered node and edge types.",
            route=Route(method="GET", path="/types"),
        ),
        CommandSpec(
            name="show",
            group_path=["type"],
            help="Show a type definition.",
            args=[
                _arg("name"),
                Arg(name="kind", type="choice", choices=["node", "edge"],
                    default="node",
                    bind=ArgBind(target="query", name="kind")),
            ],
            route=Route(method="GET", path="/types/{name}"),
        ),
        # ---- plugin ----------------------------------------------------
        CommandSpec(
            name="list",
            group_path=["plugin"],
            help="List installed plugins.",
            route=Route(method="GET", path="/plugins"),
        ),
        # ---- search / fts ----------------------------------------------
        CommandSpec(
            name="search",
            help="Full-text search over indexed nodes (currently: papers).",
            args=[
                _arg("query", bind=ArgBind(target="body", name="q")),
                Arg(name="ntype", cli_name="--type",
                    help="Restrict to a node type.",
                    bind=ArgBind(target="body", name="type")),
                Arg(name="limit", type="int", default=50, show_default=True,
                    bind=ArgBind(target="body", name="limit")),
                Arg(name="authors", cli_name="--author",
                    multiple=True,
                    help=(
                        "Restrict to papers with a matching author "
                        "(case-insensitive). Multiple --author flags AND together."
                    ),
                    bind=ArgBind(target="body", name="authors")),
            ],
            route=Route(method="POST", path="/search", body_style="json"),
        ),
        CommandSpec(
            name="rebuild",
            group_path=["fts"],
            help="Rebuild the FTS index from current node state.",
            route=Route(method="POST", path="/fts/rebuild"),
        ),
    ]
    return specs
