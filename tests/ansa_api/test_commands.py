"""GET /api/commands aggregate endpoint + etag behavior."""

from __future__ import annotations

import json

from ansa_cli.client import Client


def _client(graph):
    return Client.in_process(graph)


def test_commands_endpoint_includes_core_specs(graph_with_papers):
    with _client(graph_with_papers) as c:
        payload = c._request("GET", "/commands")
    assert "etag" in payload
    names = [(spec["group_path"], spec["name"]) for spec in payload["commands"]]
    # A few core commands that should always appear:
    assert (["node"], "list") in names
    assert (["edge"], "add") in names
    assert ([], "search") in names
    assert ([], "neighbors") in names


def test_commands_endpoint_includes_papers_specs(graph_with_papers):
    with _client(graph_with_papers) as c:
        payload = c._request("GET", "/commands")
    names = [(spec["group_path"], spec["name"]) for spec in payload["commands"]]
    assert (["paper"], "import") in names
    assert (["paper"], "verify") in names
    assert (["paper"], "rekey") in names
    assert (["paper"], "extract") in names
    assert (["paper"], "set-doi") in names
    assert (["paper"], "edit") in names


def test_commands_etag_matches_payload_hash(graph_with_papers):
    from ansa_plugin_sdk import CommandSpec, commands_etag

    with _client(graph_with_papers) as c:
        payload = c._request("GET", "/commands")
    specs = [CommandSpec.model_validate(c) for c in payload["commands"]]
    assert payload["etag"] == commands_etag(specs)


def test_commands_if_none_match_returns_304(graph_with_papers):
    # Use the raw backend so we can pass headers and observe status.
    with _client(graph_with_papers) as c:
        first = c._backend.request("GET", "/api/commands")
        etag = first.headers["etag"]
        second = c._backend.request(
            "GET", "/api/commands", headers={"If-None-Match": etag},
        )
    assert second.status_code == 304


def test_plugin_commands_endpoint_404s_for_unknown(graph_with_papers):
    with _client(graph_with_papers) as c:
        r = c._backend.request("GET", "/api/plugins/bogus/commands")
    assert r.status_code == 404


def test_plugin_commands_endpoint_returns_subset(graph_with_papers):
    with _client(graph_with_papers) as c:
        payload = c._request("GET", "/plugins/papers/commands")
    # Every spec in this group has group_path starting with "paper".
    for spec in payload["commands"]:
        assert spec["group_path"][:1] == ["paper"]


def test_commands_etag_changes_with_plugins(graph):
    """A bare graph (no papers plugin) has a different etag than one with it."""
    from ansa_papers import plugin as papers_plugin

    with _client(graph) as c:
        bare = c._request("GET", "/commands")["etag"]
    graph.plugins.register_module(papers_plugin, name="papers")
    with _client(graph) as c:
        with_papers = c._request("GET", "/commands")["etag"]
    assert bare != with_papers
