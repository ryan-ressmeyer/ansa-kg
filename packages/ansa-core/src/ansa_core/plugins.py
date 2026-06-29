"""Plugin host: entry-point discovery + Pluggy hookcalls.

Plugins register via the `ansa.plugins` entry-point group. Each entry point
points to a Python module containing `@hookimpl`-decorated functions matching
specs in `ansa_plugin_sdk.hookspecs`.

The host is intentionally thin: it discovers plugins, calls hooks, and gives
plugins a `Graph` handle. There is no sandboxing — see PLANNING.md §3 for the
explicit tradeoff.
"""

from __future__ import annotations

import importlib
import importlib.metadata as md
from dataclasses import dataclass

import pluggy

from ansa_plugin_sdk.hookspecs import PROJECT_NAME, AnsaHookSpecs

ENTRY_POINT_GROUP = "ansa.plugins"


@dataclass
class PluginRecord:
    name: str
    module: object
    info: dict


def _direct_call(plugin, hook_name: str):
    """Call a hookimpl on a single plugin module, bypassing Pluggy aggregation.

    Pluggy's hookcall machinery aggregates results across all registered
    plugins; for per-plugin queries (info, storage_roots) we want to ask
    one plugin at a time.
    """
    fn = getattr(plugin, hook_name, None)
    if fn is None:
        return None
    return fn()


class PluginHost:
    def __init__(self) -> None:
        self.pm = pluggy.PluginManager(PROJECT_NAME)
        self.pm.add_hookspecs(AnsaHookSpecs)
        self.records: list[PluginRecord] = []

    def discover(self) -> list[PluginRecord]:
        """Load every plugin registered under the `ansa.plugins` entry point."""
        for ep in md.entry_points(group=ENTRY_POINT_GROUP):
            module = importlib.import_module(ep.value)
            self.register_module(module, name=ep.name)
        return self.records

    def register_module(self, module, name: str | None = None) -> PluginRecord:
        """Register an already-imported module (used by tests and discover)."""
        plugin_name = name or getattr(module, "__name__", "anon")
        self.pm.register(module, name=plugin_name)
        info = _direct_call(module, "ansa_plugin_info") or {"name": plugin_name}
        rec = PluginRecord(name=plugin_name, module=module, info=info)
        self.records.append(rec)
        return rec

    def call_register_schemas(self, registry) -> None:
        self.pm.hook.ansa_register_schemas(registry=registry)

    def call_register_cli_commands(self, cli) -> None:
        self.pm.hook.ansa_register_cli_commands(cli=cli)

    def call_register_routes(self, app) -> None:
        self.pm.hook.ansa_register_routes(app=app)

    def describe_commands(self) -> dict[str, list]:
        """Map plugin name -> list[CommandSpec] for that plugin's CLI.

        Each plugin implements `ansa_describe_commands` to return a JSON-
        serializable description of its commands. Plugins without the hook
        contribute nothing. The host does not aggregate across plugins —
        the caller (the daemon's /api/commands route) flattens.
        """
        out: dict[str, list] = {}
        for rec in self.records:
            specs = _direct_call(rec.module, "ansa_describe_commands")
            if specs:
                out[rec.name] = list(specs)
        return out

    def node_file_refs(self, node) -> set[str]:
        """Union of storage-relative paths every plugin says `node` owns.

        Aggregates across all registered plugins via the `ansa_node_file_refs`
        hook. Plugins without the hook contribute nothing.
        """
        out: set[str] = set()
        for result in self.pm.hook.ansa_node_file_refs(node=node):
            if not result:
                continue
            out.update(str(p) for p in result if p)
        return out

    def storage_roots(self) -> dict[str, list[str]]:
        """Map plugin name -> declared storage-root names."""
        out: dict[str, list[str]] = {}
        for rec in self.records:
            roots = _direct_call(rec.module, "ansa_storage_roots")
            if roots:
                out[rec.name] = list(roots)
        return out
