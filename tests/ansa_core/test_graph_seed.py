from pathlib import Path
from runpy import run_path

import pytest

from ansa_core import Graph

script = run_path(str(Path(__file__).resolve().parents[2] / 'tools/seed_graph_explorer.py'))
create_sandbox, seed = script['create_sandbox'], script['seed']


def test_synthetic_graph_is_isolated_and_contains_dense_and_disconnected_nodes(tmp_path):
    sandbox = create_sandbox(tmp_path / 'ansa-graph-sample')
    graph = Graph.open(f"sqlite:///{sandbox / 'graph.db'}", discover_plugins=False,
                       storage_root=sandbox / 'storage')
    seed(graph)
    nodes = graph.list_nodes()
    edges = graph.list_edges()
    assert len(nodes) > 500
    assert len(edges) > 1500
    assert len({e.source for e in edges if e.source in {n.id for n in nodes[:40]}}) > 1
    endpoints = {id for e in edges for id in (e.source, e.target)}
    assert sum(n.id not in endpoints for n in nodes) >= 25
    assert graph.storage.base_path == sandbox / 'storage'
    with pytest.raises(FileExistsError):
        create_sandbox(sandbox)
    assert len(Graph.open(f"sqlite:///{sandbox / 'graph.db'}", discover_plugins=False,
                          storage_root=sandbox / 'storage').list_nodes()) == len(nodes)
