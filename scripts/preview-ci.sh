#!/usr/bin/env bash
# Preview upload for the development branch, run by CI after test and acceptance pass.
# It uploads a new Worker version under the stable preview alias "development" so the
# owner can click a link. It does NOT change production traffic and does NOT touch the
# production D1 database: migrations ship on main only (scripts/deploy-ci.sh).
# Needs two values from the CI secret store: CLOUDFLARE_API_TOKEN and WRANGLER_LOCAL.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
: "${CLOUDFLARE_API_TOKEN:?missing}" "${WRANGLER_LOCAL:?missing}"
ALIAS=development
export WRANGLER_SEND_METRICS=false

# Guard: a migration file on this branch that main does not have yet must not be previewed.
# The preview shares the production database, so the migration would run there without review.
# The CI clone uses SSH with a key only the clone step has; the repo is public, so fetch main over HTTPS.
: "${CI_REPO:?missing (set by CI: owner/name)}"
git -C "$ROOT" fetch --depth=1 -q "https://github.com/${CI_REPO}.git" +refs/heads/main:refs/remotes/origin/main
PENDING="$(comm -23 \
  <(git -C "$ROOT" ls-tree -r --name-only HEAD worker/migrations | LC_ALL=C sort) \
  <(git -C "$ROOT" ls-tree -r --name-only origin/main worker/migrations | LC_ALL=C sort))"
if [ -n "$PENDING" ]; then
  echo "preview refused: migration files on development that are not on main:" >&2
  echo "$PENDING" >&2
  echo "Migrations ship only from main. Merge the epic into main first; then this preview can run." >&2
  exit 1
fi

cd "$ROOT/worker"
CFG=wrangler.local.jsonc
trap 'rm -f "$ROOT/worker/$CFG"' EXIT
(umask 077 && printf '%s\n' "$WRANGLER_LOCAL" > "$CFG")
# Preview URLs are an explicit switch in the private config. Refuse with a plain message if it is off.
grep -qE '"preview_urls": *true' "$CFG" || { echo "preview URLs are off in the private deploy config; the owner must turn them on (see docs/install.md)." >&2; exit 1; }

echo "== web build"
(cd "$ROOT/web" && npm ci --no-audit --no-fund >/dev/null && npm run build >/dev/null)
ls "$ROOT"/worker/public/assets/index-*.js >/dev/null

echo "== preview upload (alias: $ALIAS, no migrations, production traffic unchanged)"
OUT="$(uv run --python 3.13 pywrangler versions upload --preview-alias "$ALIAS" --config "$CFG" 2>&1)" || { echo "$OUT" | tail -20; exit 1; }
echo "$OUT" | tail -15
echo "preview ready: the link is printed above (alias $ALIAS)."
