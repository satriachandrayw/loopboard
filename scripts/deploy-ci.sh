#!/usr/bin/env bash
# Production deploy, run by CI on a push to main after the test gate and acceptance passed.
# Needs three values from the CI secret store:
#   CLOUDFLARE_API_TOKEN   Workers Scripts + D1 for this account, Workers Routes for the zone
#   WRANGLER_LOCAL         the private deploy config (wrangler.local.jsonc: D1 id, domain, Access, flags)
#   LOOPBOARD_READ_TOKEN   a read-scope token for the live check
# Order: config -> web build -> D1 migrations (Time Travel bookmark logged first) -> deploy -> live check.
# LB_DEPLOY_DRY_RUN=1 does everything except applying migrations and deploying.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
: "${CLOUDFLARE_API_TOKEN:?missing}" "${WRANGLER_LOCAL:?missing}" "${LOOPBOARD_READ_TOKEN:?missing}"
DRY="${LB_DEPLOY_DRY_RUN:-0}"
WRANGLER="npx --yes wrangler@4.173.0"
DB=loopboard
export WRANGLER_SEND_METRICS=false

LB_TMP="${LB_TMP_DIR:-/tmp/lb-uv-$(id -u)}"
mkdir -p "$LB_TMP" && chmod 700 "$LB_TMP"
export UV_CACHE_DIR="$LB_TMP/cache" UV_PYTHON_INSTALL_DIR="$LB_TMP/py" npm_config_cache="$LB_TMP/npm"
if ! command -v uv >/dev/null 2>&1; then
  [ -x "$LB_TMP/bin/uv" ] || python3 -m pip install --quiet --target "$LB_TMP" uv==0.13.7
  export PATH="$LB_TMP/bin:$PATH"
fi

cd "$ROOT/worker"
CFG=wrangler.local.jsonc
trap 'rm -f "$ROOT/worker/$CFG"' EXIT
(umask 077 && printf '%s\n' "$WRANGLER_LOCAL" > "$CFG")
grep -q '"custom_domain": true' "$CFG" || { echo "deploy config has no custom domain; refusing" >&2; exit 1; }
HOST="$(grep -oE '"pattern": *"[^"]+"' "$CFG" | head -1 | cut -d'"' -f4)"
[ -n "$HOST" ] || { echo "deploy config has no route pattern; refusing" >&2; exit 1; }
URL="https://$HOST"
echo "== commit ${CI_COMMIT_SHA:-$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)}"

echo "== web build"
(cd "$ROOT/web" && npm ci --no-audit --no-fund >/dev/null && npm run build >/dev/null)
ls "$ROOT"/worker/public/assets/index-*.js >/dev/null

echo "== D1 migrations"
MIG="$($WRANGLER d1 migrations list "$DB" --remote --config "$CFG" 2>&1)" || { echo "$MIG" | tail -20; exit 1; }
if echo "$MIG" | grep -q "No migrations to apply"; then
  echo "none pending"
else
  echo "$MIG" | grep -E "^[│|] *[0-9]{4}_" || true
  echo "restore point before migrating (D1 Time Travel, wrangler d1 time-travel restore $DB --bookmark <b>):"
  $WRANGLER d1 time-travel info "$DB" --json --config "$CFG"
  if [ "$DRY" = 1 ]; then
    echo "dry run: not applying"
  else
    $WRANGLER d1 migrations apply "$DB" --remote --config "$CFG"
  fi
fi

echo "== deploy"
if [ "$DRY" = 1 ]; then
  echo "dry run: not deploying"
else
  uv run --python 3.13 pywrangler deploy --config "$CFG" 2>&1 | grep -vE "^\s*$" | tail -15
fi

echo "== live check"
# A freshly deployed Python Worker can take more than 20 s on its first request, and a curl
# timeout (exit 28) must not fail the run under `set -e`: try each check up to 5 times.
code() {
  local want="$1" got="" i
  shift
  for i in 1 2 3 4 5; do
    got="$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$@" || true)"
    [ "$got" = "$want" ] && break
    echo "live check try $i answered ${got:-none}, retrying" >&2
    sleep 5
  done
  printf '%s' "$got"
}
r="$(code 302 "$URL/")"
[ "$r" = 302 ] || { echo "root answered $r, expected 302 (Access login)" >&2; exit 1; }
r="$(code 200 -H "Authorization: Bearer $LOOPBOARD_READ_TOKEN" "$URL/api/decisions?limit=1")"
[ "$r" = 200 ] || { echo "decisions read answered $r, expected 200" >&2; exit 1; }
echo "live ok: root 302, decisions read 200"
