"""Exact paper lookup via the graph's structured query interface."""

from __future__ import annotations

import re
from collections import defaultdict
from uuid import UUID

from ansa_core import Graph, Node
from ansa_core.identifiers import canonical_doi

# Keep each IN query below even SQLite's legacy 999-bind limit.
IDENTIFIER_BATCH_SIZE = 500
_DOI = re.compile(r"10\.[0-9]+/\S+")


def _uuid_identifier(value: str) -> str:
    try:
        return str(UUID(value))
    except ValueError:
        return ""


def resolve_papers(
    graph: Graph, identifiers: list[str], *, summary: bool = False, fields: set[str] | None = None,
) -> list[list[Node]]:
    """Return all distinct paper matches for each input, in input order."""
    keys = dict.fromkeys(identifiers)
    matches: dict[str, dict[UUID, Node]] = {key: {} for key in keys}
    for field, op, normalize in (
        ("citekey", "in", lambda value: value),
        ("id", "in", _uuid_identifier),
        ("doi", "doi_in", canonical_doi),
    ):
        by_value: dict[str, list[str]] = defaultdict(list)
        for key in keys:
            value = normalize(key)
            if value and (field != "doi" or _DOI.fullmatch(value)):
                by_value[value].append(key)
        if not by_value:
            continue

        spec = {"where": {field: {op: list(by_value)}}}
        if field != "id":
            spec["type"] = "paper"
        # For many UUIDs, a SQL type filter can make SQLite scan all papers
        # instead of probing the primary key. Filter the bounded result here.
        # We also need the match key to restore order. Never leak it into a
        # projected response if the caller requested different properties.
        extra_key = fields is not None and field != "id" and field not in fields
        select_fields = fields | {field} if extra_key else fields
        for node in graph.query(spec, summary=summary, fields=select_fields):
            if node.type != "paper":
                continue
            value = str(node.id) if field == "id" else normalize(node.properties[field])
            if extra_key:
                del node.properties[field]
            for key in by_value[value]:
                matches[key][node.id] = node

    return [list(matches[key].values()) for key in identifiers]
