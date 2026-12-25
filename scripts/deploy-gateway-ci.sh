#!/usr/bin/env bash
# Production deploy of the gateway, and of nothing else. .github/workflows/deploy-gateway.yml runs it, and only by hand.
# Needs two values from the CI secret store:
#   CLOUDFLARE_API_TOKEN    the board's own deploy token: Workers Scripts + D1 for this account, Workers Routes for the zone
#   GATEWAY_WRANGLER_LOCAL  the gateway's private config (gateway/scripts/private_config.py makes it)
# Order: config -> D1 migrations (Time Travel bookmark logged first) -> deploy -> live check.
# LB_DEPLOY_DRY_RUN=1 lists the migrations and builds the Worker, and changes nothing.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
: "${CLOUDFLARE_API_TOKEN:?missing}" "${GATEWAY_WRANGLER_LOCAL:?missing}"
DRY="${LB_DEPLOY_DRY_RUN:-0}"
WRANGLER="npx --yes wrangler@4.173.0"
DB=loopboard-gateway
export WRANGLER_SEND_METRICS=false

cd "$ROOT/gateway"
CFG=wrangler.local.jsonc
[ ! -e "$CFG" ] || { echo "gateway/$CFG is there already; move it away first" >&2; exit 1; }
trap 'rm -f "$ROOT/gateway/$CFG"' EXIT
(umask 077 && printf '%s\n' "$GATEWAY_WRANGLER_LOCAL" > "$CFG")
HOST="$(python3 scripts/private_config.py check "$CFG")"
echo "== commit ${CI_COMMIT_SHA:-$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)}"

# The log is public: no empty lines, and no address.
short() { sed -e '/^[[:space:]]*$/d' -e "s/$HOST/<address>/g" | tail -15; }

echo "== D1 migrations"
MIG="$($WRANGLER d1 migrations list "$DB" --remote --config "$CFG" 2>&1)" || { echo "$MIG" | tail -20; exit 1; }
if echo "$MIG" | grep -q "No migrations to apply"; then
  echo "none pending"
else
  echo "$MIG" | grep -E "^[│|] *[0-9]{4}_" || true
  echo "restore point before migrating (wrangler d1 time-travel restore $DB --bookmark <b>):"
  $WRANGLER d1 time-travel info "$DB" --json --config "$CFG"
  if [ "$DRY" = 1 ]; then
    echo "dry run: not applying"
  else
    $WRANGLER d1 migrations apply "$DB" --remote --config "$CFG"
  fi
fi

if [ "$DRY" = 1 ]; then
  echo "== build only"
  uv run --python 3.13 pywrangler deploy --dry-run --config "$CFG" 2>&1 | short
  echo "dry run: nothing applied, nothing deployed"
  exit 0
fi

echo "== deploy"
uv run --python 3.13 pywrangler deploy --config "$CFG" 2>&1 | short

echo "== live check"
# A new address gets its certificate first, which can take minutes. Nobody without a key gets in, and the answer is the
# gateway's own: a login page or another Worker would answer something else.
for i in $(seq 1 "${LB_LIVE_TRIES:-40}"); do
  got="$(curl -s --max-time 20 -w '\n%{http_code}' "https://$HOST/messages" || true)"
  if [ "${got##*$'\n'}" = 401 ] && [[ "$got" == *unknown_key* ]]; then
    echo "live ok: a request without a key gets 401"
    exit 0
  fi
  echo "live check try $i answered ${got##*$'\n'}, retrying" >&2
  sleep "${LB_LIVE_WAIT:-10}"
done
echo "a request without a key must get the gateway's 401" >&2
exit 1
