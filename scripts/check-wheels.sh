#!/usr/bin/env bash
# Build and exercise the distributions without the workspace's editable installs.
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
uv build --all-packages --wheel --no-sources --out-dir "$out"

cd "$out"
args=()
for wheel in "$out"/*.whl; do args+=(--with "$wheel"); done
uv run --isolated --no-project --python 3.12 "${args[@]}" python -I - "$root" <<'PY'
import sys
from pathlib import Path
from zipfile import ZipFile

from ansa_core import Graph

root = Path(sys.argv[1])
plugins = list(root.glob('plugins/ansa-*'))
wheels = list(Path.cwd().glob('*.whl'))
assert len(wheels) == len(plugins) + len(list(root.glob('packages/ansa-*')))
expected = set()
for plugin in plugins:
    package = plugin.name.replace('-', '_')
    wheel, = Path.cwd().glob(f'{package}-*.whl')
    with ZipFile(wheel) as archive:
        for src in (plugin / 'src' / package / 'schemas').glob('*.yaml'):
            path = src.relative_to(plugin / 'src').as_posix()
            assert archive.namelist().count(path) == 1, path
            assert archive.read(path) == src.read_bytes(), path
            expected.add(src.stem)

graph = Graph.open('sqlite:///:memory:')
assert {p.name for p in graph.plugins.records} == {p.name.removeprefix('ansa-') for p in plugins}
registered = {t.name for t in graph.types.node_types() + graph.types.edge_types()}
assert registered == expected, registered ^ expected
print(f'{len(wheels)} wheels, {len(plugins)} plugins, {len(registered)} schemas verified')
PY
