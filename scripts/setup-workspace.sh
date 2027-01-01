#!/usr/bin/env bash
# Installs what the tests of a fresh checkout need: the packages of every Python project and of web/.
# Orca runs it for each new workspace (orca.yaml); without Orca: bash scripts/setup-workspace.sh
# Safe to run again: it installs only what is missing or changed. Needs uv, Node and npm; uv fetches Python 3.13.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
UV_MIN=0.13.4   # required-version in every pyproject.toml
UV_PIN=0.13.7   # the version scripts/test.sh falls back to

stop() { echo "setup-workspace: $1" >&2; exit 1; }

# A setup terminal can have a shorter PATH than a login shell: also look where the uv and nvm installers put things.
command -v uv >/dev/null 2>&1 || PATH="$PATH:${XDG_BIN_HOME:-$HOME/.local/bin}"
command -v uv >/dev/null 2>&1 || stop "uv is missing; install uv $UV_MIN or newer: https://docs.astral.sh/uv/"
if ! { command -v node && command -v npm; } >/dev/null 2>&1; then
  NVM_SH="${NVM_DIR:-$HOME/.nvm}/nvm.sh"
  if [ -s "$NVM_SH" ]; then
    set +eu   # nvm does not run under these
    # shellcheck source=/dev/null
    . "$NVM_SH" --no-use
    # The repo's version, else nvm's default, else the newest one that is installed.
    for v in "$(cat web/.nvmrc)" default node; do nvm use --silent "$v" >/dev/null 2>&1 && break; done
    set -eu
  fi
fi
{ command -v node && command -v npm; } >/dev/null 2>&1 || stop "Node or npm is missing; install Node $(cat web/.nvmrc): https://nodejs.org/"

UV=(uv)
uv_version="$(uv --version | awk '{print $2}')"
if [ "$(printf '%s\n%s\n' "$UV_MIN" "$uv_version" | sort -V | head -n 1)" != "$UV_MIN" ]; then
  echo "setup-workspace: uv $uv_version is older than $UV_MIN; using uv $UV_PIN for this setup only; 'uv run' still needs a newer uv, <project>/.venv/bin/pytest does not"
  UV=(uv tool run --from "uv==$UV_PIN" uv)
fi

for project in worker connectors contract-kit gateway sources/wiki sources/orca moving shake; do
  echo "== $project"
  "${UV[@]}" sync --quiet --frozen --python 3.13 --project "$project"
done

# npm ci always starts from nothing, so run it only when the packages it installed last time are not these.
echo "== web"
STAMP=web/node_modules/.setup-workspace
WANT="$(cat web/package.json web/package-lock.json | git hash-object --stdin)"
if [ "$(cat "$STAMP" 2>/dev/null || true)" != "$WANT" ]; then
  (cd web && npm ci --no-audit --no-fund)
  echo "$WANT" > "$STAMP"
fi
echo "setup-workspace: ready"
