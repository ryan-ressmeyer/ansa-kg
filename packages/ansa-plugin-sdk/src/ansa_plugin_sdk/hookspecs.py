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
    def ansa_register_routes(self, app) -> None:
        """Mount HTTP routes on the FastAPI app.

        Plugins receive the same `FastAPI` instance the core API is mounted on
        and are free to add routes under any path. Convention: namespace routes
        under the plugin's domain (e.g. `/papers/...`) to avoid collisions.
        """
