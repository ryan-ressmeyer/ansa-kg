#!/usr/bin/env bash
#
# Install the `ansa` CLI onto your PATH as a uv tool.
#
# ansa-cli lives in a uv workspace and depends on sibling packages
# (ansa-core, ansa-api) plus the plugins, which must share its environment so
# entry-point discovery finds them. `uv tool install --with-editable` wires
# all of them in, editable, so `git pull` updates the CLI with no reinstall.
#
# Usage:
#   scripts/install-cli.sh            # install/upgrade from this checkout
#
# After install, if the tool bin dir isn't on PATH, run `uv tool update-shell`
# and restart your shell.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if ! command -v uv >/dev/null 2>&1; then
  echo "error: uv is not installed. See https://docs.astral.sh/uv/ ." >&2
  exit 1
fi

# Workspace members that must be present in the tool environment. ansa-cli is
# the --from package; the rest are siblings + plugins discovered at runtime.
members=(
  packages/ansa-core
  packages/ansa-api
  packages/ansa-plugin-sdk
  plugins/ansa-papers
  plugins/ansa-books
  plugins/ansa-notes
  plugins/ansa-collections
)

with_args=()
for m in "${members[@]}"; do
  with_args+=(--with-editable "$REPO/$m")
done

echo "Installing the ansa CLI (editable) from $REPO ..."
uv tool install --force --editable \
  --from "$REPO/packages/ansa-cli" ansa-cli \
  "${with_args[@]}"

# ---- verify -----------------------------------------------------------------
# Resolve against a config with no configured remote so the check sees the
# locally-installed command tree (a configured remote makes the CLI mirror
# that daemon's commands instead).
echo "Verifying installation ..."
bin="$(command -v ansa || true)"
if [[ -z "$bin" ]]; then
  echo "ansa was installed but is not on your PATH yet." >&2
  echo "Run: uv tool update-shell   (then restart your shell), and re-run this script to verify." >&2
  exit 1
fi

clean_cfg="$(mktemp -d)"
trap 'rm -rf "$clean_cfg"' EXIT
help_out="$(XDG_CONFIG_HOME="$clean_cfg" ansa --help 2>/dev/null || true)"
missing=()
for grp in note paper book collection storage fts; do
  grep -qE "^[[:space:]]+${grp}\b" <<<"$help_out" || missing+=("$grp")
done
if (( ${#missing[@]} > 0 )); then
  echo "error: ansa installed but these command groups are missing: ${missing[*]}" >&2
  echo "Plugin discovery likely failed — check that all workspace members built." >&2
  exit 1
fi

echo "OK: $bin ($(ansa --version 2>/dev/null))"
echo "All plugin command groups discovered (note, paper, book, collection, storage, fts)."
