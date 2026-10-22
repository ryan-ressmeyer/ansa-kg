"""Create an isolated, deterministic graph for local graph-viewer testing.

Run: uv run python tools/seed_graph_explorer.py --sandbox /tmp/ansa-graph-demo
Then: uv run ansa serve --host 127.0.0.1 --port 7327 \
  --db sqlite:////tmp/ansa-graph-demo/graph.db
Set ANSA_STORAGE_ROOT=/tmp/ansa-graph-demo/storage for the daemon.
"""

import argparse
from pathlib import Path

from ansa_core import Graph


def create_sandbox(path: Path) -> Path:
    path = Path(path).absolute()
    if not path.name.startswith('ansa-graph-') or path.parent == path:
        raise ValueError('sandbox directory name must start with ansa-graph-')
    path.mkdir(parents=False, exist_ok=False)
    return path


def seed(graph: Graph) -> None:
    nodes = [graph.add_node('synthetic', {'name': f'Synthetic {i:03d}'},
                            provenance='graph-explorer-seed').id for i in range(640)]
    # 25 disconnected nodes; a 40-node clique; long-range links and parallel edges.
    for i in range(40):
        for j in range(i + 1, 40):
            graph.add_edge(nodes[i], nodes[j], 'synthetic_link')
    for i in range(1000):
        graph.add_edge(nodes[i % 615], nodes[(i + 1 + i // 615) % 615], 'synthetic_link')
    for i in range(60):
        graph.add_edge(nodes[i], nodes[(i + 1) % 40], 'synthetic_link')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sandbox', required=True, type=Path,
                        help='new directory named ansa-graph-* (must not already exist)')
    args = parser.parse_args()
    sandbox = create_sandbox(args.sandbox)
    db = sandbox / 'graph.db'
    graph = Graph.open(f'sqlite:///{db}', discover_plugins=False,
                       storage_root=sandbox / 'storage')
    seed(graph)
    print(f'{len(graph.list_nodes())} nodes, {len(graph.list_edges())} edges; db={db}; storage={sandbox / "storage"}')


if __name__ == '__main__':
    main()
