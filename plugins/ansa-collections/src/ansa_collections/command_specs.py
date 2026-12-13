"""CommandSpecs for the collections plugin (dynamic remote CLI)."""

from __future__ import annotations

from ansa_plugin_sdk import Arg, ArgBind, CommandSpec, Route


def collection_command_specs() -> list[CommandSpec]:
    return [
        CommandSpec(
            name="add",
            group_path=["collection"],
            help="Create a collection.",
            args=[
                Arg(name="name", required=True, cli_name="--name",
                    bind=ArgBind(target="body", name="name")),
                Arg(name="description", cli_name="--description",
                    bind=ArgBind(target="body", name="description")),
                Arg(name="status", cli_name="--status",
                    help="Free-form status string.",
                    bind=ArgBind(target="body", name="status")),
                Arg(name="kind", cli_name="--kind",
                    help="Free-form kind (e.g. project|theme|reading-list).",
                    bind=ArgBind(target="body", name="kind")),
                Arg(name="provenance", cli_name="--provenance",
                    bind=ArgBind(target="body", name="provenance")),
            ],
            route=Route(method="POST", path="/collections", body_style="json"),
        ),
        CommandSpec(
            name="ls",
            group_path=["collection"],
            help="List collections.",
            args=[
                Arg(name="kind", cli_name="--kind",
                    bind=ArgBind(target="query", name="kind")),
                Arg(name="status", cli_name="--status",
                    bind=ArgBind(target="query", name="status")),
                Arg(name="limit", type="int", cli_name="--limit",
                    bind=ArgBind(target="query", name="limit")),
            ],
            route=Route(method="GET", path="/collections"),
        ),
        CommandSpec(
            name="show",
            group_path=["collection"],
            help="Print a collection with counts and up to 20 preview members.",
            args=[
                Arg(name="coll_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="coll_id")),
                Arg(name="full", flag_pair=True, default=False,
                    help="Include heavy properties in the member preview.",
                    bind=ArgBind(target="query", name="summary", transform="negate")),
                Arg(name="fields", help="Comma-separated preview member properties to keep.",
                    bind=ArgBind(target="query")),
            ],
            route=Route(method="GET", path="/collections/{coll_id}"),
        ),
        CommandSpec(
            name="rm",
            group_path=["collection"],
            help="Delete a collection (cascades in_collection edges).",
            args=[
                Arg(name="coll_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="coll_id")),
            ],
            route=Route(method="DELETE", path="/collections/{coll_id}"),
        ),
        CommandSpec(
            name="add-member",
            group_path=["collection"],
            help="Add a node to a collection.",
            args=[
                Arg(name="coll_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="coll_id")),
                Arg(name="node_id", is_argument=True, required=True,
                    bind=ArgBind(target="body", name="node_id")),
                Arg(name="role", cli_name="--role",
                    bind=ArgBind(target="body", name="role")),
                Arg(name="relevance", type="float", cli_name="--relevance",
                    bind=ArgBind(target="body", name="relevance")),
                Arg(name="notes", cli_name="--notes",
                    bind=ArgBind(target="body", name="notes")),
                Arg(name="provenance", cli_name="--provenance",
                    bind=ArgBind(target="body", name="provenance")),
            ],
            route=Route(
                method="POST", path="/collections/{coll_id}/members",
                body_style="json",
            ),
        ),
        CommandSpec(
            name="rm-member",
            group_path=["collection"],
            help="Remove a node from a collection.",
            args=[
                Arg(name="coll_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="coll_id")),
                Arg(name="node_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="node_id")),
            ],
            route=Route(
                method="DELETE",
                path="/collections/{coll_id}/members/{node_id}",
            ),
        ),
        CommandSpec(
            name="members",
            group_path=["collection"],
            help="List a collection's members.",
            args=[
                Arg(name="coll_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="coll_id")),
                Arg(name="type_", cli_name="--type",
                    help="Filter by node type.",
                    bind=ArgBind(target="query", name="type")),
                Arg(name="full", flag_pair=True, default=False,
                    help="Include heavy fields (_raw, embedding, text).",
                    bind=ArgBind(target="query", name="summary",
                                 transform="negate")),
                Arg(name="fields", cli_name="--fields",
                    help="Comma-separated property keys to keep.",
                    bind=ArgBind(target="query", name="fields")),
            ],
            route=Route(
                method="GET", path="/collections/{coll_id}/members",
            ),
        ),
    ]
