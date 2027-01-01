#!/usr/bin/env bash
# The local board on made-up data, signed in through the stand-in for Cloudflare Access (access.py).
#   board.sh seed    throw the local database away and fill a new one (about a minute)
#   board.sh start   the stand-in on 8811 and the Worker on 8810; returns once the owner is signed in
#                    PLUGINS=sandboxes board.sh start   the same, with that plugin on
#                    NUDGE=true board.sh start          the same, with the nudge box on
#                    BUMP='{"builder":"hermes"}' NUDGE=true board.sh start   the same, and a question without a D-code is answered here
#   board.sh stop    end both, with everything they started
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
STATE="$ROOT/worker/.wrangler/verify"  # git-ignored
export WRANGLER_SEND_METRICS=false
mkdir -p "$STATE"

run() { # run <name> <command...>: in the background, as a process group of its own, so stop reaches its children
  local name="$1"; shift
  (cd "$ROOT/worker"; exec setsid bash -c 'echo $$ >"$0.pid"; exec "$@"' "$STATE/$name" "$@") >"$STATE/$name.log" 2>&1 </dev/null &
}
stop() {
  local f pid
  for f in "$STATE"/*.pid; do
    [ -e "$f" ] || continue
    pid="$(cat "$f")"
    # A pid can be reused after a reboot: only a group that still runs from this checkout's files is ours.
    if pgrep -g "$pid" -f "$STATE" >/dev/null; then kill -9 -- "-$pid"; fi
    rm -f "$f"
  done
}
health() { curl -s -m 5 -H "Cf-Access-Jwt-Assertion: $(cat "$STATE/access/owner.jwt")" http://localhost:8810/api/health; }

case "${1:-}" in
  seed)
    stop
    rm -rf "$STATE/data"
    python3 "$ROOT/scripts/paperclip-answers-local.py" --keep "$STATE/data" | tee "$STATE/seed.log"
    # It leaves its own Worker running, without sign-in: end it, only its database is wanted.
    kill -9 -- "-$(sed -n 's/^Worker left on .*kill -9 -- -//p' "$STATE/seed.log")"
    ;;
  start)
    [ -d "$STATE/data/d1" ] || { echo "no local data yet: run board.sh seed first" >&2; exit 1; }
    [ -f "$ROOT/worker/public/index.html" ] || { echo "no built web app yet: run npm run build in web/" >&2; exit 1; }
    stop
    if (exec 3<>/dev/tcp/localhost/8810) 2>/dev/null; then echo "port 8810 is taken, maybe by another checkout" >&2; exit 1; fi
    rm -f "$STATE/access/owner.jwt"
    run access uv run --python 3.13 python "$HERE/access.py" "$STATE/access"
    for _ in $(seq 20); do [ -s "$STATE/access/owner.jwt" ] && break; sleep 0.5; done
    run dev env NODE_EXTRA_CA_CERTS="$STATE/access/ca.pem" uv run --python 3.13 pywrangler dev --port 8810 --persist-to "$STATE/data/d1" \
      --var ACCESS_TEAM_DOMAIN:localhost:8811 --var ACCESS_AUD:verify --var DECISIONS_ANSWER_ENABLED:true --var PAPERCLIP_ANSWERS:DEMO --var "NUDGE_ENABLED:${NUDGE:-false}" --var "BUMP_AGENTS:${BUMP:-}" --var "FRONT_DESK_AGENT:${FRONT_DESK:-}" --var "PLUGINS:${PLUGINS:-}"
    for _ in $(seq 60); do
      if health | grep '"ok":true'; then echo "ready: http://localhost:8810"; exit 0; fi
      sleep 1
    done
    tail -20 "$STATE/dev.log" "$STATE/access.log" >&2
    stop
    echo "the board did not start" >&2
    exit 1
    ;;
  stop) stop ;;
  *) sed -n '2,7p' "$0" >&2; exit 2 ;;
esac
