"""A running daemon should not rediscover static state on each request."""

import subprocess
import sys

from ansa_cli.client import Client


def test_command_snapshot_shared_by_etag_and_plugin_routes(graph_with_papers, monkeypatch):
    plugins = graph_with_papers.plugins
    describe = plugins.describe_commands
    calls = []

    def counted():
        calls.append(1)
        return describe()

    monkeypatch.setattr(plugins, "describe_commands", counted)
    with Client.in_process(graph_with_papers) as client:
        first = client._request("GET", "/commands")
        response = client._backend.request(
            "GET", "/api/commands", headers={"If-None-Match": first["etag"]},
        )
        assert response.status_code == 304
        assert client._request("GET", "/commands") == first
        assert client._request("GET", "/plugins/papers/commands")["commands"]
    assert len(calls) == 1


def test_nested_paper_requests_do_not_register_routes_again(graph_with_papers, monkeypatch):
    plugins = graph_with_papers.plugins
    register = plugins.call_register_routes
    apps = []

    def counted(app):
        apps.append(app)
        register(app=app)

    monkeypatch.setattr(plugins, "call_register_routes", counted)
    with Client.in_process(graph_with_papers) as client:
        paper = client.add_node(type="paper", properties={"title": "Sample"})
        assert client.extract_cites(paper["id"])["paper_id"] == paper["id"]
        assert list(client.extract_cites_bulk(ids=[paper["id"]]))[-1]["total"] == 1
    assert len(apps) == 1


def test_plugin_discovery_does_not_load_the_database():
    program = """
import sys
from ansa_api.command_specs import core_command_specs
from ansa_core.plugins import PluginHost
assert core_command_specs()
host = PluginHost()
host.discover()
assert 'papers' in host.describe_commands()
print(sorted(set(sys.modules) & {'alembic', 'sqlalchemy', 'ansa_core.graph', 'fastapi'}))
from ansa_core import Graph
assert Graph.__name__ == 'Graph'
"""
    result = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "[]"
