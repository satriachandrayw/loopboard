#!/usr/bin/env bash
# The switch of a source to the gateway and the way back (docs/moving.md), on local Workers. Must print PRACTICE PASS.
#   practice-move.sh            the wiki, then Orca
#   practice-move.sh wiki ...   only that one, with its own arguments
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../moving"
which="${1:-all}"; [ $# -eq 0 ] || shift
case "$which" in
  wiki) exec uv run --python 3.13 python practice.py "$@" ;;
  orca) exec uv run --python 3.13 python practice_orca.py "$@" ;;
  all) uv run --python 3.13 python practice.py; exec uv run --python 3.13 python practice_orca.py ;;
  *) exec uv run --python 3.13 python practice.py "$which" "$@" ;;
esac
