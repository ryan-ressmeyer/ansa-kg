"""Pluggy hookspecs for ANSA-KG plugins.

Plugins import `hookimpl` from this module and decorate their implementations:

    from ansa_plugin_sdk import hookimpl

    @hookimpl
    def ansa_register_schemas(registry):
        registry.register(...)

    @hookimpl
    def ansa_register_cli_commands(cli):
        cli.add_command(my_group)
"""

from __future__ import annotations

import pluggy

PROJECT_NAME = "ansa"

hookspec = pluggy.HookspecMarker(PROJECT_NAME)
hookimpl = pluggy.HookimplMarker(PROJECT_NAME)


class AnsaHookSpecs:
    """The set of extension points a plugin may implement."""

    @hookspec
    def ansa_plugin_info(self) -> dict:
        """Return `{name, version, description}` for `ansa plugin list`."""

    @hookspec
    def ansa_register_schemas(self, registry) -> None:
        """Register node and edge type definitions on the given TypeRegistry."""

    @hookspec
    def ansa_register_cli_commands(self, cli) -> None:
        """Add Click subcommands to the top-level `ansa` group."""

    @hookspec
    def ansa_storage_roots(self) -> list[str]:
        """Declare relative storage-root names this plugin owns."""

    @hookspec
    def ansa_describe_commands(self) -> "list":
        """Return a list of `CommandSpec` objects describing this plugin's CLI.

        Used by the dynamic remote CLI: a daemon serves the aggregated specs
        via `GET /api/commands`, and a client without the plugin installed
        locally rebuilds Click commands from the spec and dispatches each
        invocation to the declared HTTP route.
        """

    @hookspec
    def ansa_node_file_refs(self, node) -> "list":
        """Return storage-relative paths the given node *owns* in storage.

        Used by the host to cascade file cleanup on `node rm` and to compute
        the set of referenced files for orphaned-file garbage collection.
        Paths are relative to the storage base and include the plugin + root
        prefix (e.g. ``"papers/pdfs/smith2020.pdf"``).

        The host already discovers any ``{"kind": "file_ref", "path": ...}``
        dicts in node properties generically; implement this hook only for
        refs that don't follow that shape (e.g. a bare string path).
        """

    @hookspec
    def ansa_register_routes(self, app) -> None:
        """Mount HTTP routes on the FastAPI app.

        Plugins receive the same `FastAPI` instance the core API is mounted on
        and are free to add routes under any path. Convention: namespace routes
        under the plugin's domain (e.g. `/papers/...`) to avoid collisions.
        """
