"""Compatibility export for the collection Click group."""

from ansa_cli.dynamic import build_group
from ansa_collections.command_specs import collection_command_specs

collection = build_group("collection", collection_command_specs())
