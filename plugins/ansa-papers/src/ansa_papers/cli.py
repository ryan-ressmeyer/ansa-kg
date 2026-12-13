"""Compatibility export for the paper Click group."""

from ansa_cli.dynamic import build_group
from ansa_papers.command_specs import paper_command_specs

paper = build_group("paper", paper_command_specs())
