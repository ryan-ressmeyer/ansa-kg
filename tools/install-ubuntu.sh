#!/usr/bin/env bash
# Install the ansa CLI on Ubuntu (or any Debian-ish distro). Idempotent: safe
# to re-run; existing shell/remote config is left alone unless --force.
#
# Usage:
#   tools/install-ubuntu.sh
#   tools/install-ubuntu.sh --remote NAME URL          # register a daemon remote
#   tools/install-ubuntu.sh --remote lab http://lab:7327 --force
#   tools/install-ubuntu.sh --no-alias                 # don't touch shell rc files
#   tools/install-ubuntu.sh --repo-dir ~/src/ansa-kg
#
# What it does:
#   1. Verifies prerequisites (git, curl) and installs uv if missing.
#   2. Clones github.com/ryan-ressmeyer/ansa-kg into --repo-dir if absent.
#   3. Runs `uv sync` to materialize the workspace venv.
#   4. Adds an `ansa` alias to ~/.zshrc and/or ~/.bashrc (whichever exists).
#   5. (Optional) Registers a remote via `ansa connect add --use`.
#   6. (Optional) Verifies the CLI can talk to that remote.
#
# Remote config is opt-in: pass --remote NAME URL or configure later with
#   `ansa connect add NAME URL --use`.

set -euo pipefail

REPO_URL="https://github.com/ryan-ressmeyer/ansa-kg.git"
REPO_DIR="${HOME}/code/ansa-kg"
REMOTE_NAME=""
REMOTE_URL=""
DO_ALIAS=1
FORCE=0

usage() { sed -n '2,22p' "$0"; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo-dir)  REPO_DIR="$2"; shift 2 ;;
    --remote)
      [[ $# -ge 3 ]] || { echo "--remote requires NAME and URL" >&2; exit 2; }
      REMOTE_NAME="$2"; REMOTE_URL="$3"; shift 3 ;;
    --no-alias)  DO_ALIAS=0; shift ;;
    --force)     FORCE=1; shift ;;
    -h|--help)   usage; exit 0 ;;
    *) echo "unknown arg: $1" >&2; usage >&2; exit 2 ;;
  esac
done

log()  { printf '\033[1;34m[ansa-install]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[ansa-install]\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[ansa-install]\033[0m %s\n' "$*" >&2; exit 1; }

# 1. prerequisites ------------------------------------------------------------
for bin in git curl; do
  command -v "$bin" >/dev/null || die "missing '$bin' — install with: sudo apt-get install -y $bin"
done

if ! command -v uv >/dev/null; then
  log "installing uv (astral)"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="${HOME}/.local/bin:${PATH}"
  command -v uv >/dev/null || die "uv install ran but 'uv' still not on PATH — open a new shell or add ~/.local/bin to PATH"
else
  log "uv already installed: $(uv --version)"
fi

# 2. repo ---------------------------------------------------------------------
if [[ -d "${REPO_DIR}/.git" ]]; then
  log "repo present at ${REPO_DIR}"
else
  log "cloning ${REPO_URL} into ${REPO_DIR}"
  mkdir -p "$(dirname "${REPO_DIR}")"
  git clone "${REPO_URL}" "${REPO_DIR}"
fi

# 3. uv sync ------------------------------------------------------------------
log "running uv sync in ${REPO_DIR}"
(cd "${REPO_DIR}" && uv sync)

ANSA_CMD=(uv run --project "${REPO_DIR}" ansa)

# 4. shell alias --------------------------------------------------------------
add_alias() {
  local rcfile="$1"
  [[ -f "${rcfile}" ]] || return 0
  if grep -qE "^alias ansa=" "${rcfile}"; then
    if [[ "${FORCE}" -eq 1 ]]; then
      log "rewriting ansa alias in ${rcfile}"
      sed -i.bak -E "s|^alias ansa=.*|alias ansa='uv run --project ${REPO_DIR} ansa'|" "${rcfile}"
    else
      log "alias already present in ${rcfile} (use --force to overwrite)"
    fi
    return 0
  fi
  log "adding ansa alias to ${rcfile}"
  printf '\n# ansa CLI (workspace at %s)\nalias ansa=%s\n' \
    "${REPO_DIR}" "'uv run --project ${REPO_DIR} ansa'" >> "${rcfile}"
}

if [[ "${DO_ALIAS}" -eq 1 ]]; then
  add_alias "${HOME}/.zshrc"
  add_alias "${HOME}/.bashrc"
else
  log "skipping shell alias (--no-alias)"
fi

# 5. remote config (opt-in) ---------------------------------------------------
if [[ -n "${REMOTE_NAME}" && -n "${REMOTE_URL}" ]]; then
  log "registering remote ${REMOTE_NAME} -> ${REMOTE_URL}"
  # `connect add` is add-or-update; --use marks it the default.
  "${ANSA_CMD[@]}" connect add "${REMOTE_NAME}" "${REMOTE_URL}" --use

  log "verifying connectivity to ${REMOTE_NAME}"
  if "${ANSA_CMD[@]}" --remote "${REMOTE_NAME}" node list --limit 1 >/dev/null 2>&1; then
    log "ok — ${REMOTE_NAME} responded"
  else
    warn "could not reach ${REMOTE_URL} — check network / daemon status"
    warn "  manual probe: curl -sS ${REMOTE_URL}/api/manifest"
  fi
else
  log "no --remote provided; configure later with: ansa connect add NAME URL --use"
fi

log "done. Open a new shell (or 'source ~/.zshrc') so the 'ansa' alias is on PATH."
