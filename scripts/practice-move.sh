#!/usr/bin/env bash
# The switch of a source to the gateway and the way back (docs/moving.md), on local Workers. Must print PRACTICE PASS.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../moving"
exec uv run --python 3.13 python practice.py "$@"
