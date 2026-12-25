#!/usr/bin/env bash
# The gateway and the board as local Workers: contract kit, example connector, and what happens when one of them stops.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../gateway"
exec uv run --python 3.13 python scripts/acceptance.py
