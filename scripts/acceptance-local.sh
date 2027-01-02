#!/usr/bin/env bash
# Local stack check for v1a, tasks and the asks connector. Exits 0 only when every check passes.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LB_TMP="${LB_TMP_DIR:-/tmp/lb-uv-$(id -u)}"
if [ -e "$LB_TMP" ] && [ ! -O "$LB_TMP" ]; then
  echo "refusing to use $LB_TMP: it is owned by another user" >&2
  exit 1
fi
if [ -L "$LB_TMP" ]; then
  echo "refusing to use $LB_TMP: it is a symlink" >&2
  exit 1
fi
mkdir -p "$LB_TMP"
chmod 700 "$LB_TMP"
export UV_CACHE_DIR="$LB_TMP/cache" UV_PYTHON_INSTALL_DIR="$LB_TMP/py" npm_config_cache="$LB_TMP/npm"
export XDG_CONFIG_HOME="$LB_TMP/xdg" WRANGLER_SEND_METRICS=false
need_bootstrap=1
if command -v uv >/dev/null 2>&1; then
  v="$(uv --version | awk '{print $2}')"
  if [ "$(printf '%s\n0.13.4\n' "$v" | sort -V | head -1)" = "0.13.4" ]; then need_bootstrap=0; fi
fi
if [ "$need_bootstrap" = 1 ] && [ ! -x "$LB_TMP/bin/uv" ]; then
  python3 -m pip install --quiet --target "$LB_TMP" uv==0.13.7
fi
export PATH="$LB_TMP/bin:$PATH"

PORT=8799
BASE="http://localhost:$PORT"
TMP="$(mktemp -d)"
DEV_PID=""
FAILED=0
cleanup() {
  if [ -n "$DEV_PID" ]; then
    kill -- "-$DEV_PID" 2>/dev/null || kill "$DEV_PID" 2>/dev/null || true
    sleep 1
    pkill -f "workerd.*$TMP" 2>/dev/null || true
  fi
  rm -rf "$TMP"
}
trap cleanup EXIT

ok() { echo "ok   $*"; }
fail() { echo "FAIL $*"; FAILED=1; }
check() { # check <label> <command...>
  local label="$1"; shift
  if "$@"; then ok "$label"; else fail "$label"; fi
}
jget() { python3 -c "import sys,json; d=json.load(sys.stdin); print($1)"; }

echo "== build web"
(cd "$ROOT/web" && npm ci --no-audit --no-fund >"$TMP/npm.log" 2>&1 && npm run build >>"$TMP/npm.log" 2>&1) \
  || { tail -20 "$TMP/npm.log"; echo "FAIL web build"; exit 1; }
ok "web build"

STATE="$TMP/state"
cd "$ROOT/worker"
echo "== migrations (fresh local D1 in temp dir)"
npx wrangler d1 migrations apply loopboard --local --persist-to "$STATE" >"$TMP/mig.log" 2>&1 \
  || { tail -20 "$TMP/mig.log"; echo "FAIL migrations"; exit 1; }
ok "migrations applied"

mk_token() { # mk_token <name> <scopes> [source] -> sets TOKEN_OUT, inserts row
  local out sql
  out="$(uv run --python 3.13 python scripts/make_token.py --name "$1" --scopes "$2" ${3:+--source "$3"})"
  TOKEN_OUT="$(printf '%s\n' "$out" | sed -n 's/^TOKEN=//p')"
  sql="$(printf '%s\n' "$out" | grep '^INSERT')"
  npx wrangler d1 execute loopboard --local --persist-to "$STATE" --command "$sql" >"$TMP/tok.log" 2>&1 \
    || { tail -10 "$TMP/tok.log"; return 1; }
}
mk_token acceptance-rw read,write; RW="$TOKEN_OUT"
mk_token acceptance-ingest ingest kanban; export LB_INGEST_TOKEN="$TOKEN_OUT"
mk_token acceptance-asks ingest asks; export LB_ASKS_TOKEN="$TOKEN_OUT"
mk_token acceptance-github ingest github; LB_GITHUB_TOKEN="$TOKEN_OUT"
mk_token acceptance-orca ingest orca; LB_ORCA_TOKEN="$TOKEN_OUT"
mk_token acceptance-issues ingest github-issues; LB_ISSUES_TOKEN="$TOKEN_OUT"
mk_token acceptance-paperclip ingest paperclip; LB_PAPERCLIP_TOKEN="$TOKEN_OUT"
mk_token acceptance-human read,write,human; LB_HUMAN_TOKEN="$TOKEN_OUT"
mk_token acceptance-runner-orca runner:orca; LB_RUNNER_ORCA_TOKEN="$TOKEN_OUT"
mk_token acceptance-runner-hermes runner:hermes; LB_RUNNER_HERMES_TOKEN="$TOKEN_OUT"
ok "tokens created"

echo "== dev server"
setsid uv run --python 3.13 pywrangler dev --port "$PORT" --test-scheduled --persist-to "$STATE" --var AUTO_FILING:auto \
  >"$TMP/dev.log" 2>&1 &
DEV_PID=$!
code=000
for _ in $(seq 1 120); do
  if ! kill -0 "$DEV_PID" 2>/dev/null; then echo "     dev server exited"; break; fi
  code="$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $RW" "$BASE/api/health" || true)"
  [ "$code" = 200 ] && break
  sleep 1
done
if [ "$code" != 200 ]; then
  tail -30 "$TMP/dev.log"
  echo "FAIL 3 dev server /api/health (last HTTP $code)"
  exit 1
fi
ok "3 /api/health with read token -> 200"

api() { # api <method> <path> [json]
  curl -s -X "$1" -H "Authorization: Bearer $RW" -H 'Content-Type: application/json' \
    ${3:+-d "$3"} -w '\n%{http_code}' "$BASE$2"
}

r="$(api POST /api/projects '{"key":"DEMO","name":"Demo"}')"
[ "${r##*$'\n'}" = 201 ] && ok "4 POST /api/projects -> 201" || fail "4 POST /api/projects -> ${r##*$'\n'}"

cat >"$TMP/config.toml" <<CFG
[loopboard]
url = "$BASE"
token_env = "LB_INGEST_TOKEN"

[general]
human = "owner"

[kanban.tenants]
demo = "DEMO"
CFG
set +e
SUMMARY="$(cd "$ROOT/connectors" && uv run --python 3.13 loopboard sync kanban --config "$TMP/config.toml" \
  --cli-replay "$ROOT/connectors/tests/fixtures/kanban" | tail -1)"
RC=$?
set -e
echo "     sync summary: $SUMMARY"
if [ "$RC" = 0 ] && printf '%s' "$SUMMARY" | python3 -c \
  "import sys,json; d=json.load(sys.stdin); sys.exit(0 if d['collected']==8 and d['accepted']==8 else 1)"; then
  ok "5 sync kanban exit 0, collected 8, accepted 8"
else
  fail "5 sync kanban (exit $RC)"
fi

# R3: create epic DEMO-E1, file every unfiled item to it, compare board counts.
# Step 6 runs without set -e so any failure prints FAIL instead of exiting silently.
set +e
EXPECTED="$ROOT/connectors/tests/fixtures/kanban/expected-board.json"
r="$(api POST /api/projects/DEMO/epics '{"title":"Acceptance epic","goal":"Acceptance goal.","waiting_on":"human:owner","question":"Ship the acceptance epic?","answer_how":"Reply to your agent:"}')"
[ "${r##*$'\n'}" = 201 ] || fail "6 create epic -> ${r##*$'\n'}"
EPIC="$(printf '%s' "${r%$'\n'*}" | jget "d['key']" 2>/dev/null || echo "")"
if [ "$EPIC" != "DEMO-E1" ]; then fail "6 epic key is '$EPIC', expected DEMO-E1"; fi
IDS="$(api GET '/api/unfiled?state=all' | sed '$d' | jget "' '.join(str(i['id']) for i in d)")" \
  || { fail "6 GET /api/unfiled?state=all"; IDS=""; }
WANT_UNFILED="$(jget "d['unfiled']" <"$EXPECTED")"
N_UNFILED="$(echo $IDS | wc -w)"
[ "$N_UNFILED" = "$WANT_UNFILED" ] && ok "6 /api/unfiled?state=all count $N_UNFILED matches expected-board.json" \
  || fail "6 /api/unfiled?state=all count $N_UNFILED, expected $WANT_UNFILED"
# The default lists open items only: the done card is left out.
WANT_OPEN="$(jget "d['unfiled'] - d['categories']['done']" <"$EXPECTED")"
N_OPEN="$(api GET /api/unfiled | sed '$d' | jget "len(d)" 2>/dev/null || echo "")"
[ "$N_OPEN" = "$WANT_OPEN" ] && ok "6 /api/unfiled lists $N_OPEN open items" \
  || fail "6 /api/unfiled lists '$N_OPEN' items, expected $WANT_OPEN open"
for id in $IDS; do
  r="$(api POST "/api/items/$id/filing" "{\"filing\":\"epic\",\"epic_key\":\"DEMO-E1\"}")"
  [ "${r##*$'\n'}" = 200 ] || fail "6 file item $id -> ${r##*$'\n'}"
done
echo "     filed $N_UNFILED items to DEMO-E1"
BOARD="$(api GET /api/board | sed '$d')"
printf '%s' "$BOARD" >"$TMP/board.json"
if python3 - "$TMP/board.json" "$EXPECTED" <<'PY'
import json, sys
board = json.load(open(sys.argv[1]))
want = json.load(open(sys.argv[2]))["board"]
got = {c["column"]: c["count"] for c in board["columns"]}
print("     board counts:", got)
sys.exit(0 if got == want else 1)
PY
then ok "6 /api/board column counts match expected-board.json"; else fail "6 /api/board column counts differ from expected-board.json"; fi
set -e

# 6b: update an existing item on real D1, then replay an older timestamp (skipped_older).
set +e
ING_BASE="$(cd "$ROOT/connectors" && uv run --python 3.13 python - "$ROOT/connectors/tests/fixtures/kanban" <<'PY'
import json, sys
from loopboard_connectors import kanban
items = kanban.collect(kanban.replay_runner(sys.argv[1]), human="owner", tenants={"demo": "DEMO"}, board=None)
print(json.dumps(items[0].to_payload()))
PY
)"
UPD_ID="$(printf '%s' "$ING_BASE" | jget "d['external_id']" 2>/dev/null)"
NEW_TITLE="Acceptance updated title"
ts_ago() { python3 -c "import datetime as d; print((d.datetime.now(d.timezone.utc)-d.timedelta(minutes=$1)).strftime('%Y-%m-%dT%H:%M:%SZ'))"; }
ing_post() { # ing_post <last_activity_at> <title> -> response body
  local body
  body="$(printf '%s' "$ING_BASE" | python3 -c "import sys,json; d=json.load(sys.stdin); d['last_activity_at']=sys.argv[1]; d['title']=sys.argv[2]; print(json.dumps({'source':'kanban','items':[d]}))" "$1" "$2")"
  curl -s -X POST -H "Authorization: Bearer $LB_INGEST_TOKEN" -H 'Content-Type: application/json' -d "$body" "$BASE/api/ingest"
}
r="$(ing_post "$(ts_ago 1)" "$NEW_TITLE")"
[ "$(printf '%s' "$r" | jget "d['updated']" 2>/dev/null)" = 1 ] \
  && ok "6b ingest update of $UPD_ID -> updated == 1" || fail "6b ingest update -> $r"
r="$(ing_post "$(ts_ago 120)" "Older title must not win")"
[ "$(printf '%s' "$r" | jget "d['skipped_older']" 2>/dev/null)" = 1 ] \
  && ok "6b ingest older timestamp -> skipped_older == 1" || fail "6b ingest older -> $r"
# Epic detail lists tasks; each filed item is one task, so find the updated item among their links.
DETAIL="$(api GET /api/epics/DEMO-E1 | sed '$d')"
printf '%s' "$DETAIL" >"$TMP/detail.json"
: >"$TMP/links.jsonl"
for key in $(jget "' '.join(t['key'] for t in d['tasks'])" <"$TMP/detail.json" 2>/dev/null); do
  api GET "/api/tasks/$key" | sed '$d' | jget "json.dumps(d['links'])" >>"$TMP/links.jsonl" 2>/dev/null
done
if python3 - "$TMP/detail.json" "$TMP/links.jsonl" "$UPD_ID" "$NEW_TITLE" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
links = [i for line in open(sys.argv[2]) for i in json.loads(line)]
ts = [i for i in links if i["external_id"] == sys.argv[3]]
assert ts and ts[0]["title"] == sys.argv[4], ts
assert any(e["kind"] == "item.updated" for e in d["events"]), "no item.updated event"
PY
then ok "6b epic detail shows new title and an item.updated event"; else fail "6b epic detail after update"; fi
set -e

# 8: tasks. Create a task under DEMO-E1, see it in the DEMO-E1 lane, link a new unfiled item to it.
set +e
r="$(api POST /api/projects/DEMO/tasks '{"summary":"Acceptance task","description":"Checks the task API.","done_when":"The linked card is done.","owner":"owner","waiting_on":"agent:coder","epic_key":"DEMO-E1"}')"
[ "${r##*$'\n'}" = 201 ] && ok "8 create task under DEMO-E1 -> 201" || fail "8 create task -> ${r##*$'\n'}"
TASK="$(printf '%s' "${r%$'\n'*}" | jget "d['key']" 2>/dev/null || echo "")"
case "$TASK" in DEMO-[0-9]*) ok "8 task key $TASK";; *) fail "8 task key is '$TASK'";; esac
api GET /api/projects/DEMO/tasks | sed '$d' >"$TMP/tasks.json"
if python3 - "$TMP/tasks.json" "$TASK" <<'PY'
import json, sys
b = json.load(open(sys.argv[1]))
lane = [l for l in b["lanes"] if l["epic"] and l["epic"]["key"] == "DEMO-E1"]
assert lane, [l["epic"] for l in b["lanes"]]
assert any(t["key"] == sys.argv[2] for col in lane[0]["tasks"].values() for t in col), lane[0]
PY
then ok "8 GET /api/projects/DEMO/tasks shows $TASK in the DEMO-E1 lane"; else fail "8 tasks board lane"; fi
EXTRA="$(printf '%s' "$ING_BASE" | python3 -c "import sys,json; d=json.load(sys.stdin); d['external_id']='acceptance-extra'; print(json.dumps(d))")"
ING_BASE="$EXTRA" ing_post "$(ts_ago 1)" "Acceptance extra card" >"$TMP/extra.json"
EXTRA_ID="$(api GET /api/unfiled | sed '$d' | jget "[i['id'] for i in d if i['external_id']=='acceptance-extra'][0]" 2>/dev/null || echo "")"
[ -n "$EXTRA_ID" ] && ok "8 new item acceptance-extra is unfiled" || fail "8 new item not unfiled: $(cat "$TMP/extra.json")"
r="$(api POST "/api/items/$EXTRA_ID/link" "{\"task_key\":\"$TASK\"}")"
[ "${r##*$'\n'}" = 200 ] && ok "8 link item $EXTRA_ID to $TASK -> 200" || fail "8 link item -> ${r##*$'\n'}"
api GET "/api/tasks/$TASK" | sed '$d' >"$TMP/task.json"
if python3 - "$TMP/task.json" "$EXTRA_ID" <<'PY'
import json, sys
t = json.load(open(sys.argv[1]))
assert [i["id"] for i in t["links"]] == [int(sys.argv[2])], t["links"]
assert t["epic_key"] == "DEMO-E1" and t["reason"], t
PY
then ok "8 GET /api/tasks/$TASK shows the link"; else fail "8 task detail after link"; fi
set -e

# 9: needs-you questions. A task waiting on a human needs a question and how to answer.
set +e
ASK_TASK='{"summary":"Acceptance ask","description":"Checks the ask rule.","done_when":"The owner answered.","owner":"owner","waiting_on":"human:owner"'
r="$(api POST /api/projects/DEMO/tasks "$ASK_TASK}")"
[ "${r##*$'\n'}" = 422 ] && printf '%s' "${r%$'\n'*}" | grep -q 'A task waiting on a human needs a question and how to answer.' \
  && ok "9 human task without a question -> 422" || fail "9 human task without a question -> ${r##*$'\n'}"
r="$(api POST /api/projects/DEMO/tasks "$ASK_TASK,\"question\":\"Ship the acceptance task?\",\"answer_how\":\"Reply to your agent:\",\"reply_code\":\"ship DEMO\"}")"
[ "${r##*$'\n'}" = 201 ] && ok "9 human task with a question -> 201" || fail "9 human task with a question -> ${r##*$'\n'}"
ASK_KEY="$(printf '%s' "${r%$'\n'*}" | jget "d['key']" 2>/dev/null || echo "")"
api GET /api/needs-you | sed '$d' >"$TMP/needs.json"
if python3 - "$TMP/needs.json" "$ASK_KEY" <<'PY'
import json, sys
rows = json.load(open(sys.argv[1]))
row = [r for r in rows if r["ref"] == sys.argv[2]]
assert row, [r["ref"] for r in rows]
assert row[0]["question"] == "Ship the acceptance task?" and row[0]["ask_kind"] == "decide", row[0]
assert row[0]["reply_code"] == "ship DEMO", row[0]
assert all(r.get("question") and r.get("ask_kind") for r in rows), rows
PY
then ok "9 GET /api/needs-you row for $ASK_KEY carries question and ask_kind"; else fail "9 needs-you row question"; fi
set -e

# 10: asks connector. An open ask becomes its own Needs you row with its reply code; closed, it leaves.
set +e
cat >"$TMP/asks.toml" <<CFG
[loopboard]
url = "$BASE"
token_env = "LB_ASKS_TOKEN"

[general]
human = "owner"

[asks]
file = "$TMP/asks.json"
default_project = "DEMO"

[asks.projects]
"demo app" = "DEMO"
CFG
write_ask() { # write_ask <status> <seconds ago>
  python3 -c "import json,sys,time; json.dump({'asks':[{'code':'D-1','question':'Ship the acceptance ask?','project':'Demo App','status':sys.argv[1],'updated_at':int(time.time())-int(sys.argv[2]),'url':None}]}, open(sys.argv[3],'w'))" "$1" "$2" "$TMP/asks.json"
}
sync_asks() { (cd "$ROOT/connectors" && uv run --python 3.13 loopboard sync asks --config "$TMP/asks.toml" | tail -1); }
needs_ask() { # needs_ask <want 1|0>: is there a Needs you row with reply_code D-1?
  api GET /api/needs-you | sed '$d' >"$TMP/needs-asks.json"
  python3 - "$TMP/needs-asks.json" "$1" <<'PY'
import json, sys
rows = [r for r in json.load(open(sys.argv[1])) if r.get("reply_code") == "D-1"]
if sys.argv[2] == "1":
    assert len(rows) == 1 and rows[0]["question"] == "Ship the acceptance ask?" and rows[0]["ask_kind"] == "decide", rows
else:
    assert rows == [], rows
PY
}
write_ask open 120
SUMMARY="$(sync_asks)"
echo "     asks sync summary: $SUMMARY"
[ "$(printf '%s' "$SUMMARY" | jget "d['ask_tasks']" 2>/dev/null)" = 1 ] \
  && ok "10 sync asks: open ask -> ask_tasks == 1" || fail "10 sync asks open -> $SUMMARY"
check "10 GET /api/needs-you has the ask row with reply_code D-1" needs_ask 1
write_ask resolved 30
SUMMARY="$(sync_asks)"
[ "$(printf '%s' "$SUMMARY" | jget "d['updated']" 2>/dev/null)" = 1 ] \
  && ok "10 sync asks: resolved ask -> updated == 1" || fail "10 sync asks resolved -> $SUMMARY"
check "10 GET /api/needs-you no longer has the ask row" needs_ask 0
set -e

# 10b: decisions. An ask with a task and options is ingested; the task and the decision log show it.
set +e
r="$(api POST /api/projects/DEMO/tasks '{"summary":"Acceptance decision task","description":"Carries a decision.","done_when":"The decision is answered.","owner":"owner","waiting_on":"agent:coder"}')"
[ "${r##*$'\n'}" = 201 ] && ok "10b create decision task -> 201" || fail "10b create decision task -> ${r##*$'\n'}"
DTASK="$(printf '%s' "${r%$'\n'*}" | jget "d['key']" 2>/dev/null || echo "")"
python3 - "$ROOT/connectors/tests/fixtures/asks/decision-demo.json" "$DTASK" "$TMP/asks.json" <<'PY'
import json, sys, time
d = json.load(open(sys.argv[1]))
for a in d["asks"]:
    a["task"] = sys.argv[2]
    a["updated_at"] = int(time.time())
json.dump(d, open(sys.argv[3], "w"))
PY
SUMMARY="$(sync_asks)"
echo "     decision sync summary: $SUMMARY"
[ "$(printf '%s' "$SUMMARY" | jget "d.get('error') is None and d['accepted']" 2>/dev/null)" = 1 ] \
  && ok "10b sync asks: decision ask accepted" || fail "10b sync decision ask -> $SUMMARY"
api GET "/api/tasks/$DTASK" | sed '$d' >"$TMP/dtask.json"
api GET '/api/decisions?since=0' | sed '$d' >"$TMP/decisions.json"
has_decision() { # has_decision <file> <key in object or list>: exactly the D-1 decision, with its options
  python3 - "$1" "$DTASK" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
rows = d["decisions"] if isinstance(d, dict) and "decisions" in d else d
rows = [r for r in rows if r.get("reply_code") == "D-1" or r.get("code") == "D-1"]
assert len(rows) == 1, rows
assert len(rows[0].get("options") or []) == 2, rows[0]
PY
}
check "10b GET /api/tasks/$DTASK shows the D-1 decision" has_decision "$TMP/dtask.json"
has_mirror_row() { # the mirror carries no options (wire contract row keys): exactly one D-1 row on the task
  python3 - "$1" "$DTASK" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
rows = [r for r in d["decisions"] if r.get("reply_code") == "D-1"]
assert len(rows) == 1 and rows[0]["task_key"] == sys.argv[2], rows
assert isinstance(d.get("cursor"), int) and d["cursor"] > 0, d.get("cursor")
PY
}
check "10b GET /api/decisions?since=0 returns the D-1 decision" has_mirror_row "$TMP/decisions.json"
set -e

# 11: work of a Backlog epic never stalls; the same work under a Todo epic does.
set +e
mk_epic11() { # mk_epic11 <label> <manual_column> -> prints the epic key ("" on failure)
  local r
  r="$(api POST /api/projects/DEMO/epics "{\"title\":\"$1 epic\",\"goal\":\"Acceptance goal.\",\"manual_column\":\"$2\",\"waiting_on\":\"agent:builder\"}")"
  if [ "${r##*$'\n'}" != 201 ]; then fail "11 create $1 epic -> ${r##*$'\n'}"; return; fi
  printf '%s' "${r%$'\n'*}" | jget "d['key']" 2>/dev/null
}
PARKED_KEY="$(mk_epic11 acceptance-parked backlog)"   # acceptance-parked
CONTROL_KEY="$(mk_epic11 acceptance-control todo)"   # acceptance-control
[ -n "$PARKED_KEY" ] && [ -n "$CONTROL_KEY" ] && ok "11 created epics $PARKED_KEY (backlog) and $CONTROL_KEY (todo)" \
  || fail "11 epic keys: '$PARKED_KEY' '$CONTROL_KEY'"
ing11() { # ing11 <label> <epic key> -> ingest response
  local body
  body="$(python3 -c "import json,sys; print(json.dumps({'source':'kanban','items':[{'external_id':sys.argv[1],'title':sys.argv[1],'status_category':'todo','waiting_on':'agent:builder','project_key':'DEMO','epic_key':sys.argv[2],'last_activity_at':sys.argv[3]}]}))" "$1" "$2" "$(ts_ago 4320)")"
  curl -s -X POST -H "Authorization: Bearer $LB_INGEST_TOKEN" -H 'Content-Type: application/json' -d "$body" "$BASE/api/ingest"
}
r="$(ing11 acceptance-parked-item "$PARKED_KEY")"
[ "$(printf '%s' "$r" | jget "d['created']" 2>/dev/null)" = 1 ] && ok "11 ingest item under backlog epic" || fail "11 ingest parked item -> $r"
r="$(ing11 acceptance-control-item "$CONTROL_KEY")"
[ "$(printf '%s' "$r" | jget "d['created']" 2>/dev/null)" = 1 ] && ok "11 ingest item under todo epic" || fail "11 ingest control item -> $r"
api GET /api/stalled | sed '$d' >"$TMP/stalled11.json"
python3 - "$TMP/stalled11.json" "$PARKED_KEY" "$CONTROL_KEY" <<'PY'
import json, sys
rows = json.load(open(sys.argv[1]))
parked, control = sys.argv[2], sys.argv[3]
# the control epic's work stalls (as the epic row: its new auto-task counts as fresh activity)
assert any(control in (r.get("epic_key"), r["ref"]) for r in rows), rows
assert not any(parked in (r.get("epic_key"), r["ref"]) for r in rows), rows
PY
[ $? = 0 ] && ok "11 /api/stalled lists the control epic's work and nothing of the backlog epic" \
  || fail "11 /api/stalled parked/control check"
api GET "/api/epics/$PARKED_KEY" | sed '$d' >"$TMP/parked11.json"
python3 - "$TMP/parked11.json" <<'PY'
import json, sys
tasks = json.load(open(sys.argv[1]))["tasks"]
assert tasks and all(t["parked"] is True and t["stalled"] is False for t in tasks), tasks
PY
[ $? = 0 ] && ok "11 backlog epic task has parked true, stalled false" || fail "11 parked task flags"
# 11b: quiet board (#16): the control epic's new todo auto-task has no goal, so it sits in the Backlog and waits on
# nobody's answer; the epic still stalls (above) while the task stays out of Stalled.
api GET "/api/epics/$CONTROL_KEY" | sed '$d' >"$TMP/control11.json"
python3 - "$TMP/control11.json" "$TMP/stalled11.json" <<'PY'
import json, sys
tasks = json.load(open(sys.argv[1]))["tasks"]
assert tasks and all(t["status"] == "todo" and t["in_backlog"] is True and t["waits_on_you"] is False for t in tasks), tasks
stalled = {r["ref"] for r in json.load(open(sys.argv[2])) if r["kind"] == "task"}
assert not stalled & {t["key"] for t in tasks}, stalled
PY
[ $? = 0 ] && ok "11b goal-less todo task is in_backlog and out of Stalled" || fail "11b quiet board backlog flags"

# 12: an Orca item gets its own task and files its PR and its worker into it.
ing12() { # ing12 <token> <source> <items json> -> ingest response
  curl -s -X POST -H "Authorization: Bearer $1" -H 'Content-Type: application/json' \
    -d "{\"source\":\"$2\",\"items\":$3}" "$BASE/api/ingest"
}
T12="$(ts_ago 60)"
r="$(ing12 "$LB_GITHUB_TOKEN" github "[{\"external_id\":\"acme/app#12\",\"title\":\"Acceptance PR\",\"status_category\":\"review\",\"waiting_on\":\"human:owner\",\"project_key\":\"DEMO\",\"last_activity_at\":\"$T12\"}]")"
[ "$(printf '%s' "$r" | jget "d['created']" 2>/dev/null)" = 1 ] && ok "12 github PR ingested unfiled" || fail "12 github PR -> $r"
r="$(ing12 "$LB_ORCA_TOKEN" orca "[{\"external_id\":\"helper#12/ctx_a\",\"title\":\"Worker\",\"status_category\":\"done\",\"project_key\":\"DEMO\",\"last_activity_at\":\"$T12\"},{\"external_id\":\"helper#12\",\"title\":\"Acceptance Orca item\",\"status_category\":\"in_progress\",\"waiting_on\":\"agent:helper\",\"project_key\":\"DEMO\",\"last_activity_at\":\"$T12\",\"own_task\":true,\"task_done_when\":\"The PR is merged.\",\"claims\":[\"github:acme/app#12\",\"orca:helper#12/ctx_a\"]}]")"
[ "$(printf '%s' "$r" | jget "(d['own_tasks'], d['claims_filed'])" 2>/dev/null)" = "(1, 2)" ] \
  && ok "12 orca item -> own_tasks 1, claims_filed 2" || fail "12 orca item -> $r"

# 13: a triaged issue joins the task its closing PR is on; an untriaged one stays Unfiled.
r="$(ing12 "$LB_ISSUES_TOKEN" github-issues "[{\"external_id\":\"acme/app#30\",\"title\":\"Acceptance issue\",\"status_category\":\"todo\",\"waiting_on\":\"source:github\",\"project_key\":\"DEMO\",\"last_activity_at\":\"$T12\",\"own_task\":true,\"task_description\":\"Created from an acceptance issue\",\"claims\":[\"github:acme/app#12\"]},{\"external_id\":\"acme/app#31\",\"title\":\"Untriaged issue\",\"status_category\":\"backlog\",\"waiting_on\":\"human:owner\",\"project_key\":\"DEMO\",\"last_activity_at\":\"$T12\"}]")"
[ "$(printf '%s' "$r" | jget "(d['created'], d['own_tasks'], d['linked_task'])" 2>/dev/null)" = "(2, 0, 1)" ] \
  && ok "13 issues -> triaged one joins its PR's task, untriaged one unfiled" || fail "13 issues -> $r"

# 14: a Paperclip issue gets its own task carrying its identifier as a ref, so a PR naming the
# identifier files to it; a pending approval gets its own Needs you task.
r="$(ing12 "$LB_PAPERCLIP_TOKEN" paperclip "[{\"external_id\":\"OPS-14\",\"title\":\"Acceptance Paperclip issue\",\"status_category\":\"in_progress\",\"waiting_on\":\"agent:builder\",\"project_key\":\"DEMO\",\"last_activity_at\":\"$T12\",\"own_task\":true,\"task_refs\":[\"OPS-14\"]},{\"external_id\":\"approval:a0000014\",\"title\":\"Approve the budget\",\"question\":\"Approve the budget\",\"answer_how\":\"Approve or reject it on the Paperclip board.\",\"reply_code\":\"pc:a0000014\",\"status_category\":\"todo\",\"waiting_on\":\"human:owner\",\"project_key\":\"DEMO\",\"last_activity_at\":\"$T12\"}]")"
[ "$(printf '%s' "$r" | jget "(d['created'], d['own_tasks'], d['ask_tasks'])" 2>/dev/null)" = "(2, 1, 1)" ] \
  && ok "14 paperclip -> issue own task, approval ask task" || fail "14 paperclip -> $r"
r="$(ing12 "$LB_GITHUB_TOKEN" github "[{\"external_id\":\"acme/app#14\",\"title\":\"fix(OPS-14): acceptance\",\"status_category\":\"review\",\"waiting_on\":\"human:owner\",\"project_key\":\"DEMO\",\"last_activity_at\":\"$T12\"}]")"
[ "$(printf '%s' "$r" | jget "(d['created'], d['linked_task'])" 2>/dev/null)" = "(1, 1)" ] \
  && ok "14 PR naming OPS-14 files to the Paperclip issue's task" || fail "14 PR by ref -> $r"

# 15: auto-filing (run by the scheduled handler below, AUTO_FILING=auto): a PR whose branch names an
# epic-less task stays unfiled at ingest and is filed to that task by the cron run.
r="$(api POST /api/projects/DEMO/tasks '{"summary":"Acceptance auto-file target","description":"d","done_when":"w","owner":"agent:helper","waiting_on":"agent:helper"}')"
AF_KEY="$(printf '%s' "${r%$'\n'*}" | jget "d['key']" 2>/dev/null)"
AF_BRANCH="feat/$(printf '%s' "$AF_KEY" | tr 'A-Z' 'a-z')-acceptance"
r="$(ing12 "$LB_GITHUB_TOKEN" github "[{\"external_id\":\"acme/app#15\",\"title\":\"Unrelated words only\",\"status_category\":\"review\",\"waiting_on\":\"human:owner\",\"project_key\":\"DEMO\",\"last_activity_at\":\"$T12\",\"branch\":\"$AF_BRANCH\",\"closes\":[15]}]")"
[ "$(printf '%s' "$r" | jget "(d['created'], d['linked_task'])" 2>/dev/null)" = "(1, 0)" ] \
  && ok "15 PR with a branch hint ingested unfiled" || fail "15 PR with hints -> $r"

# 16: runner queue. The owner sends the Orca item's task back; the Orca runner pulls it once, acks it
# delivered (twice: the first stands) and acted on; the task shows it acted on. A Paperclip task has no queue.
LB_BASE="$BASE" LB_RW="$RW" LB_HUMAN="$LB_HUMAN_TOKEN" LB_RUNNER="$LB_RUNNER_ORCA_TOKEN" \
  LB_RUNNER_HERMES="$LB_RUNNER_HERMES_TOKEN" LB_PAPERCLIP="$LB_PAPERCLIP_TOKEN" python3 - <<'PY'
import json, os, time, urllib.error, urllib.request
base = os.environ["LB_BASE"]
def call(method, path, token, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                                          "User-Agent": "loopboard-acceptance/1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")
_, tasks = call("GET", "/api/projects/DEMO/tasks", os.environ["LB_RW"])
key = {t["summary"]: t["key"] for lane in tasks["lanes"] for col in lane["tasks"].values() for t in col}
orca, paper = key["Acceptance Orca item"], key["Acceptance Paperclip issue"]
st, m = call("POST", f"/api/tasks/{orca}/messages", os.environ["LB_HUMAN"], {"kind": "send_back", "text": "Redo it"})
assert st == 201 and (m["runner"], m["target"], m["state"]) == ("orca", "orca:helper#12", "queued"), (st, m)
st, page = call("GET", "/api/runners/orca/messages", os.environ["LB_RUNNER"])
assert st == 200 and [x["id"] for x in page["messages"]] == [m["id"]], (st, page)
for ev in ("turn queued", "again"):
    st, d = call("POST", f"/api/runners/orca/messages/{m['id']}/ack", os.environ["LB_RUNNER"],
                 {"state": "delivered", "evidence": ev})
    assert st == 200 and d["delivered_evidence"] == "turn queued", (st, d)
assert call("GET", "/api/runners/orca/messages", os.environ["LB_RUNNER"])[1] == {"messages": []}
st, d = call("POST", f"/api/runners/orca/messages/{m['id']}/ack", os.environ["LB_RUNNER"],
             {"state": "acted", "evidence": "item reopened"})
assert st == 200 and d["state"] == "acted", (st, d)
st, q = call("GET", f"/api/tasks/{orca}/messages", os.environ["LB_RW"])
assert [x["state"] for x in q["messages"]] == ["acted"], q
st, q = call("GET", f"/api/tasks/{paper}/messages", os.environ["LB_RW"])
assert q["tracked_only"] is True and q["runner"] is None, q
st, r = call("POST", f"/api/tasks/{paper}/messages", os.environ["LB_HUMAN"], {"kind": "send_back", "text": "x"})
assert st == 409 and r["detail"] == "tracked_only", (st, r)
# Once the Paperclip task waits on the owner, its open PR (acme/app#14, linked by its branch) gets review actions
# with no decision: a merge is queued to Hermes, which acts on the PR and relays to the Paperclip issue.
st, out = call("POST", "/api/ingest", os.environ["LB_PAPERCLIP"], {"source": "paperclip", "items": [
    {"external_id": "OPS-14", "title": "Acceptance Paperclip issue", "status_category": "review",
     "waiting_on": "human:owner", "project_key": "DEMO",
     "last_activity_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
     "own_task": True, "task_refs": ["OPS-14"]}]})
assert st == 200, (st, out)
st, q = call("GET", f"/api/tasks/{paper}/messages", os.environ["LB_RW"])
assert q["review"] is not None and (q["review"]["runner"], q["review"]["target"], q["review"]["relay"]) == (
    "hermes", "github:acme/app#14", "paperclip:OPS-14"), q
st, m = call("POST", f"/api/tasks/{paper}/messages", os.environ["LB_HUMAN"], {"kind": "merge"})
assert st == 201 and (m["runner"], m["kind"], m["pr"]) == ("hermes", "merge", "github:acme/app#14"), (st, m)
st, page = call("GET", "/api/runners/hermes/messages", os.environ["LB_RUNNER_HERMES"])
assert [x["id"] for x in page["messages"]] == [m["id"]], page
PY
[ $? = 0 ] && ok "16 runner queue: send-back pulled once, acked once, acted on; Paperclip tracked only; PR review merge queued to Hermes" \
  || fail "16 runner queue"

# 17: Ask to validate and Confirm done on a linked task (GitHub issue #6). The owner asks the Orca item's agent to
# validate its task (no text); the Orca runner pulls it and acks it acted with the agent's reply, which the task's
# queue shows. The task follows its in-progress Orca item until the owner confirms it done, then stays done.
LB_BASE="$BASE" LB_RW="$RW" LB_HUMAN="$LB_HUMAN_TOKEN" LB_RUNNER="$LB_RUNNER_ORCA_TOKEN" python3 - <<'PY'
import json, os, urllib.error, urllib.request
base = os.environ["LB_BASE"]
def call(method, path, token, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                                          "User-Agent": "loopboard-acceptance/1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")
_, tasks = call("GET", "/api/projects/DEMO/tasks", os.environ["LB_RW"])
key = {t["summary"]: t["key"] for lane in tasks["lanes"] for col in lane["tasks"].values() for t in col}
orca = key["Acceptance Orca item"]
st, m = call("POST", f"/api/tasks/{orca}/messages", os.environ["LB_HUMAN"], {"kind": "validate"})
assert st == 201 and (m["kind"], m["runner"], m["target"], m["text"]) == ("validate", "orca", "orca:helper#12", None), (st, m)
st, page = call("GET", "/api/runners/orca/messages", os.environ["LB_RUNNER"])
assert [x["kind"] for x in page["messages"]] == ["validate"], page
reply = "1. The PR is merged: not met (acme/app#12 is open).\n2. Tests: met (CI green)."
st, d = call("POST", f"/api/runners/orca/messages/{m['id']}/ack", os.environ["LB_RUNNER"],
             {"state": "acted", "evidence": "validation posted", "reply": reply})
assert st == 200 and (d["state"], d["reply"]) == ("acted", reply), (st, d)
st, q = call("GET", f"/api/tasks/{orca}/messages", os.environ["LB_RW"])
assert q["messages"][0]["reply"] == reply, q
st, t = call("GET", f"/api/tasks/{orca}", os.environ["LB_RW"])
assert t["status"] == "in_progress", t
assert call("POST", f"/api/tasks/{orca}/confirm-done", os.environ["LB_RW"], {})[0] == 403  # an agent token
st, t = call("POST", f"/api/tasks/{orca}/confirm-done", os.environ["LB_HUMAN"], {})
assert st == 200 and (t["status"], t["reason"]) == ("done", "Confirmed done by a human"), (st, t)
PY
[ $? = 0 ] && ok "17 validate: queued with no text, acked acted with the agent's reply shown on the task; linked task confirmed done" \
  || fail "17 validate and confirm done"

# 18: routing rules. One repo, two products: the GitHub connector sends a PR whose title has the rule's
# word to the second project, any other PR to the repo's own project. Unknown and old keys read
# key_redirects on real D1 (an unknown title-prefix key, a 404 task).
api POST /api/projects '{"key":"SITE","name":"Site"}' >/dev/null
api POST /api/projects '{"key":"TOOL","name":"Tool"}' >/dev/null
cat >"$TMP/routing.toml" <<CFG
[[routing]]
from = "SITE"
to = "TOOL"
words = ["toolapp"]
CFG
cat >"$TMP/github.toml" <<CFG
[loopboard]
url = "$BASE"
token_env = "LB_GITHUB_TOKEN"

[general]
human = "owner"
routing_file = "routing.toml"

[github]
token_env = "GH_FAKE_TOKEN"

[github.repos]
"acme/site" = "SITE"
CFG
SUMMARY="$(cd "$ROOT/connectors" && LB_GITHUB_TOKEN="$LB_GITHUB_TOKEN" uv run --python 3.13 python - "$TMP/github.toml" <<'PY'
import os, sys, time
from loopboard_connectors import cli
now = int(time.time())
ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 60))
def pr(n, title, head):
    return {"number": n, "title": title, "state": "open", "draft": True, "user": {"login": "someone"},
            "html_url": f"https://github.com/acme/site/pull/{n}", "updated_at": ts,
            "head": {"ref": head, "sha": f"s{n}"}, "base": {"ref": "main"}, "labels": []}
prs = [pr(901, "toolapp: add the order page", "feat/orders"), pr(902, "blog: new article", "blog/new"),
       pr(903, "[SITE-999] fix the footer", "fix/footer")]
sys.exit(cli.main(["sync", "github", "--config", sys.argv[1]],
                  env={"LB_GITHUB_TOKEN": os.environ["LB_GITHUB_TOKEN"], "GH_FAKE_TOKEN": "x"},
                  fetch_json=lambda url: prs if "/pulls?" in url else [], now=now))
PY
)"
printf '%s' "$SUMMARY" | tail -1 | jget "d['created'] == 3 and d['unknown_task'] == 1" 2>/dev/null | grep -qx True \
  && ok "18 sync github with a routing rule -> 3 created, unknown key counted" || fail "18 sync github routing -> $SUMMARY"
r="$(api GET '/api/unfiled?project=TOOL&state=all')"
r2="$(api GET '/api/unfiled?project=SITE&state=all')"
case "$r" in *acme/site#901*) case "$r" in *acme/site#902*) T=bad;; *) T=ok;; esac;; *) T=bad;; esac
case "$r2" in *acme/site#902*) S=ok;; *) S=bad;; esac
[ "$T$S" = okok ] && ok "18 'toolapp: ...' PR lands in TOOL, 'blog: ...' PR stays in SITE" \
  || fail "18 routing: TOOL=$r SITE=$r2"
r="$(api GET /api/tasks/SITE-999)"
[ "${r##*$'\n'}" = 404 ] && ok "18 unknown task key (no redirect) -> 404" || fail "18 unknown task key -> $r"

# 19: source text (GitHub issue #8). The issues leg with send_body sends a triaged issue's body; its task takes
# goal, description and acceptance criteria from it and follows an edit of the body, until a person edits the
# task: the next sync keeps the person's words.
api POST /api/projects '{"key":"TEXT","name":"Text"}' >/dev/null
cat >"$TMP/issues.toml" <<CFG
[loopboard]
url = "$BASE"

[general]
human = "owner"

[github]
token_env = "GH_FAKE_TOKEN"

[github.repos]
"acme/text" = "TEXT"

[github.issues]
token_env = "LB_ISSUES_TOKEN"
send_body = true
CFG
sync_issue() { # sync_issue <seconds ago> <body> -> the connector's summary line
  (cd "$ROOT/connectors" && LB_ISSUES_TOKEN="$LB_ISSUES_TOKEN" uv run --python 3.13 python - "$TMP/issues.toml" "$1" "$2" <<'PY'
import os, sys, time
from loopboard_connectors import cli
now = int(time.time())
ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - int(sys.argv[2])))
node = {"number": 19, "title": "Cards carry their text", "url": "https://github.com/acme/text/issues/19",
        "state": "OPEN", "updatedAt": ts, "author": {"login": "owner"}, "body": sys.argv[3],
        "labels": {"nodes": [{"name": "ready-for-agent"}]}, "assignees": {"nodes": []},
        "closedByPullRequestsReferences": {"nodes": []}}
def graphql(query, variables):
    nodes = [node] if variables["states"] == ["OPEN"] and " body" in query else []
    return {"data": {"repository": {"issues": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": nodes}}}}
sys.exit(cli.main(["sync", "github-issues", "--config", sys.argv[1]],
                  env={"LB_ISSUES_TOKEN": os.environ["LB_ISSUES_TOKEN"], "GH_FAKE_TOKEN": "x"}, graphql=graphql, now=now))
PY
  ) | tail -1
}
SUMMARY="$(sync_issue 300 $'Owner, 14 Dec 2026: "cards are empty".\n\nA card shows its goal. It reads the issue.\n\nDone when:\n- the goal shows\n- the criteria show')"
r="$(api GET /api/tasks/TEXT-1)"
[ "$(printf '%s' "${r%$'\n'*}" | jget "(d['goal'], d['acceptance_criteria'], d['description'].startswith('Owner, 14 Dec'))" 2>/dev/null)" \
  = "('A card shows its goal.', ['the goal shows', 'the criteria show'], True)" ] \
  && ok "19 issue body -> TEXT-1 goal, description and acceptance criteria" || fail "19 issue text -> $SUMMARY $r"
sync_issue 200 $'A card shows its text.\n\nDone when: it shows.' >/dev/null
r="$(api GET /api/tasks/TEXT-1)"
[ "$(printf '%s' "${r%$'\n'*}" | jget "(d['goal'], d['acceptance_criteria'])" 2>/dev/null)" = "('A card shows its text.', ['it shows.'])" ] \
  && ok "19 an edited issue body moves the task's text" || fail "19 text follows the source -> $r"
r="$(curl -s -X PATCH -H "Authorization: Bearer $LB_HUMAN_TOKEN" -H 'Content-Type: application/json' \
  -d '{"description":"The owner wrote this."}' -w '\n%{http_code}' "$BASE/api/tasks/TEXT-1")"
[ "${r##*$'\n'}" = 200 ] && ok "19 the owner edits TEXT-1's description" || fail "19 owner edit -> $r"
sync_issue 100 $'Rewritten by the source.\n\nDone when: never.' >/dev/null
r="$(api GET /api/tasks/TEXT-1)"
[ "$(printf '%s' "${r%$'\n'*}" | jget "(d['description'], d['goal'], d['acceptance_criteria'])" 2>/dev/null)" \
  = "('The owner wrote this.', 'A card shows its text.', ['it shows.'])" ] \
  && ok "19 after the owner's edit a sync keeps the owner's text" || fail "19 person wins -> $r"

# 20: runner progress (docs/design-task-page-f.md, Part A). An Orca item with two progress lines is sent twice
# (each line stored once), then its waiter flips twice: the task's activity shows both lines and folds the flips.
LB_BASE="$BASE" LB_RW="$RW" LB_ORCA="$LB_ORCA_TOKEN" python3 - <<'PY' && ok "20 progress lines stored once, shown, waiter flips folded" || fail "20 runner progress"
import json, os, time, urllib.error, urllib.request
base = os.environ["LB_BASE"]
def call(method, path, token, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                                          "User-Agent": "loopboard-acceptance/1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")
iso = lambda ago: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - ago))
lines = [{"ref": "e2", "at": iso(100), "by": "helper", "kind": "comment", "text": "Reel scheduled for Thursday."},
         {"ref": "report:ctx_p", "at": iso(200), "by": "builder", "kind": "report", "text": "Draft ready for review."}]
def item(ago, waiting):
    return {"external_id": "helper#20", "title": "Acceptance progress item", "status_category": "in_progress",
            "waiting_on": waiting, "project_key": "DEMO", "last_activity_at": iso(ago), "own_task": True,
            "progress": lines}
for ago, waiting in ((300, "agent:helper"), (300, "agent:helper"), (250, "human:owner"), (240, "agent:helper")):
    st, out = call("POST", "/api/ingest", os.environ["LB_ORCA"], {"source": "orca", "items": [item(ago, waiting)]})
    assert st == 200, (st, out)
_, tasks = call("GET", "/api/projects/DEMO/tasks", os.environ["LB_RW"])
key = {t["summary"]: t["key"] for lane in tasks["lanes"] for col in lane["tasks"].values() for t in col}[
    "Acceptance progress item"]
st, d = call("GET", f"/api/tasks/{key}?activity_limit=50", os.environ["LB_RW"])
assert st == 200, (st, d)
got = [(r["ref"], r["text"]) for r in d["activity"] if r["type"] == "progress"]
assert got == [("e2", "Reel scheduled for Thursday."), ("report:ctx_p", "Draft ready for review.")], got
assert d["sync_hidden"] >= 2, d["sync_hidden"]
assert not [r for r in d["activity"] if r["type"] == "event" and r["kind"] == "task.updated"
            and set(r["payload"]) == {"waiting_on"}], d["activity"]
st, a = call("GET", f"/api/tasks/{key}?activity_limit=50&changes=all", os.environ["LB_RW"])
assert a["activity_total"] == d["activity_total"] + d["sync_hidden"], (a["activity_total"], d["activity_total"])
PY

# 21: the project status page (docs/design-task-page-f.md, Part B). The moving Orca task of step 20 shows in the
# week's update with its newest runner line as written; an unknown project is a 404.
LB_BASE="$BASE" LB_RW="$RW" python3 - <<'PY' && ok "21 GET /api/projects/DEMO/status shows the runner line" || fail "21 project status"
import json, os, urllib.error, urllib.request
base = os.environ["LB_BASE"]
def get(path):
    req = urllib.request.Request(base + path, headers={"Authorization": "Bearer " + os.environ["LB_RW"],
                                                       "User-Agent": "loopboard-acceptance/1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None
st, s = get("/api/projects/DEMO/status")
assert st == 200, st
assert s["project"]["key"] == "DEMO" and s["forget_days"] == 7, s["project"]
assert ("Reel scheduled for Thursday.", "helper") in [(u["text"], u["by"]) for u in s["update"]], s["update"]
assert s["headline"]["moving"] >= 1, s["headline"]
assert get("/api/projects/NOPE/status")[0] == 404
PY

# 22: the nudge ships switched off (docs/design-task-page-f.md § The nudge). This Worker runs without
# NUDGE_ENABLED: the owner's `comment` is refused with 409 nudge_off and nothing is queued (step 16 shows the other
# kinds still queue), and /api/health carries no nudge_enabled key.
LB_BASE="$BASE" LB_RW="$RW" LB_HUMAN="$LB_HUMAN_TOKEN" LB_RUNNER="$LB_RUNNER_ORCA_TOKEN" python3 - <<'PY' \
  && ok "22 nudge switched off: comment -> 409 nudge_off, health without nudge_enabled" || fail "22 nudge switched off"
import json, os, urllib.error, urllib.request
base = os.environ["LB_BASE"]
def call(method, path, token, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                                          "User-Agent": "loopboard-acceptance/1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")
_, tasks = call("GET", "/api/projects/DEMO/tasks", os.environ["LB_RW"])
key = {t["summary"]: t["key"] for lane in tasks["lanes"] for col in lane["tasks"].values() for t in col}
orca = key["Acceptance Orca item"]
before = call("GET", f"/api/tasks/{orca}/messages", os.environ["LB_RW"])[1]["messages"]
st, r = call("POST", f"/api/tasks/{orca}/messages", os.environ["LB_HUMAN"], {"kind": "comment", "text": "Use the short copy."})
assert (st, r["detail"]) == (409, "nudge_off"), (st, r)
assert call("GET", f"/api/tasks/{orca}/messages", os.environ["LB_RW"])[1]["messages"] == before
assert [m for m in call("GET", "/api/runners/orca/messages", os.environ["LB_RUNNER"])[1]["messages"]
        if m["kind"] == "comment"] == []
st, h = call("GET", "/api/health", os.environ["LB_HUMAN"])
assert st == 200 and "nudge_enabled" not in h, h
PY

# 23: the heartbeat. With no beat stored the Orca item's task carries no agent_state (the page keeps its links-only
# marker); a beat from the Orca connector makes it Working with its note, and adds no activity row.
LB_BASE="$BASE" LB_RW="$RW" LB_ORCA="$LB_ORCA_TOKEN" T12="$T12" python3 - <<'PY' \
  && ok "23 heartbeat: no beat -> no agent_state; a beat -> working with its note, no event" || fail "23 heartbeat"
import json, os, time, urllib.error, urllib.request
base = os.environ["LB_BASE"]
def call(method, path, token, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                                          "User-Agent": "loopboard-acceptance/1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")
_, tasks = call("GET", "/api/projects/DEMO/tasks", os.environ["LB_RW"])
cards = {t["summary"]: t for lane in tasks["lanes"] for col in lane["tasks"].values() for t in col}
card = cards["Acceptance Orca item"]
assert "agent_state" not in card and all("agent_state" not in t for t in cards.values()), card
before = call("GET", f"/api/tasks/{card['key']}?changes=all", os.environ["LB_RW"])[1]
assert "agent_state" not in before
beat = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 120))
item = {"external_id": "helper#12", "title": "Acceptance Orca item", "status_category": "in_progress",
        "waiting_on": "agent:helper", "project_key": "DEMO", "last_activity_at": os.environ["T12"],
        "beat_at": beat, "beat_note": "Rendering run A"}
st, r = call("POST", "/api/ingest", os.environ["LB_ORCA"], {"source": "orca", "items": [item]})
assert st == 200 and r["updated"] == 1, (st, r)
after = call("GET", f"/api/tasks/{card['key']}?changes=all", os.environ["LB_RW"])[1]
assert after["agent_state"]["state"] == "working" and after["agent_state"]["note"] == "Rendering run A", after
assert after["agent_state"]["agent"] == "helper", after["agent_state"]
assert after["activity_total"] == before["activity_total"], (before["activity_total"], after["activity_total"])
PY

# 24: an Orca worker idle at its prompt (#26). The same beat sent with beat_idle reads Not working with that last
# beat and `idle: true` (#27, the note says idle), on migration 0018 in a real D1; the next payload without it reads
# Working again. No activity row either way.
LB_BASE="$BASE" LB_RW="$RW" LB_ORCA="$LB_ORCA_TOKEN" T12="$T12" python3 - <<'PY' \
  && ok "24 idle worker: beat_idle -> not working with its last beat; without it -> working, no event" \
  || fail "24 idle worker"
import json, os, time, urllib.error, urllib.request
base = os.environ["LB_BASE"]
def call(method, path, token, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                                          "User-Agent": "loopboard-acceptance/1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")
_, tasks = call("GET", "/api/projects/DEMO/tasks", os.environ["LB_RW"])
key = {t["summary"]: t["key"] for lane in tasks["lanes"] for col in lane["tasks"].values() for t in col}
task = key["Acceptance Orca item"]
before = call("GET", f"/api/tasks/{task}?changes=all", os.environ["LB_RW"])[1]
working = before["agent_state"]
assert working["state"] == "working", working
item = {"external_id": "helper#12", "title": "Acceptance Orca item", "status_category": "in_progress",
        "waiting_on": "agent:helper", "project_key": "DEMO", "last_activity_at": os.environ["T12"]}
beat = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(working["beat_at"]))
st, r = call("POST", "/api/ingest", os.environ["LB_ORCA"],
             {"source": "orca", "items": [dict(item, beat_at=beat, beat_idle=True)]})
assert st == 200, (st, r)
idle = call("GET", f"/api/tasks/{task}?changes=all", os.environ["LB_RW"])[1]
assert idle["agent_state"] == {"state": "not_working", "agent": "helper", "beat_at": working["beat_at"],
                               "idle": True}, idle  # #27: the note says idle, not stopped
st, r = call("POST", "/api/ingest", os.environ["LB_ORCA"], {"source": "orca", "items": [item]})
assert st == 200, (st, r)
again = call("GET", f"/api/tasks/{task}?changes=all", os.environ["LB_RW"])[1]
assert again["agent_state"]["state"] == "working", again["agent_state"]
assert again["activity_total"] == before["activity_total"], (before["activity_total"], again["activity_total"])
PY

# 25: a scheduled wait (#7). An Orca item set to Waiting with a check booked later reads `wait` booked and is not
# stalled (migration 0020 on a real D1); the same check 3 h past with nothing moved since is overdue and stalled,
# with `check_due_at` on its Stalled row; a new booking clears it. No activity row for any of it.
LB_BASE="$BASE" LB_RW="$RW" LB_ORCA="$LB_ORCA_TOKEN" python3 - <<'PY' \
  && ok "25 scheduled wait: booked -> not stalled; 3 h overdue -> stalled with check_due_at; rebooked -> clear" \
  || fail "25 scheduled wait"
import json, os, time, urllib.error, urllib.request
base = os.environ["LB_BASE"]
def call(method, path, token, body=None):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                                          "User-Agent": "loopboard-acceptance/1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")
iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
now = int(time.time())
item = {"external_id": "waiter#13", "title": "Acceptance waiting item", "status_category": "in_progress",
        "waiting_on": "source:orca", "owner": "agent:helper", "project_key": "DEMO", "own_task": True,
        "next_step": "The weekly readout", "last_activity_at": iso(now - 4 * 3600)}
def wait(until):
    st, r = call("POST", "/api/ingest", os.environ["LB_ORCA"], {"source": "orca", "items": [dict(item, wait={"until": iso(until)})]})
    assert st == 200, (st, r)
wait(now + 2 * 3600)
_, tasks = call("GET", "/api/projects/DEMO/tasks", os.environ["LB_RW"])
key = {t["summary"]: t["key"] for lane in tasks["lanes"] for col in lane["tasks"].values() for t in col}
task = key["Acceptance waiting item"]
booked = call("GET", f"/api/tasks/{task}?changes=all", os.environ["LB_RW"])[1]
assert booked["wait"] == {"what": "The weekly readout", "until": now + 2 * 3600, "event": None, "state": "booked", "agent": "helper"}, booked["wait"]
assert booked["stalled"] is False, booked["stalled"]
assert booked["status"] == "waiting", booked["status"]
wait(now - 3 * 3600)
overdue = call("GET", f"/api/tasks/{task}?changes=all", os.environ["LB_RW"])[1]
assert overdue["wait"]["state"] == "overdue" and overdue["stalled"] is True, (overdue["wait"], overdue["stalled"])
_, rows = call("GET", "/api/stalled", os.environ["LB_RW"])
assert [r.get("check_due_at") for r in rows if r["ref"] == task] == [now - 3 * 3600], rows
wait(now + 3600)
again = call("GET", f"/api/tasks/{task}?changes=all", os.environ["LB_RW"])[1]
assert again["wait"]["state"] == "booked" and again["stalled"] is False, (again["wait"], again["stalled"])
assert again["activity_total"] == booked["activity_total"], (booked["activity_total"], again["activity_total"])
PY
set -e

code="$(curl -s -o /dev/null -w '%{http_code}' "$BASE/api/board")"
[ "$code" = 401 ] && ok "6 /api/board without token -> 401" || fail "6 /api/board without token -> $code"

code="$(curl -s -o /dev/null -w '%{http_code}' "$BASE/cdn-cgi/handler/scheduled?cron=*/15+*+*+*+*")"
[ "$code" = 200 ] && ok "7 scheduled handler -> 200" || fail "7 scheduled handler -> $code"

set +e
r="$(api GET /api/filing-suggestions)"
[ "$(printf '%s' "${r%$'\n'*}" | jget "('Unrelated words only', '$AF_KEY') in [(a['title'], a['target_key']) for a in d['auto']]" 2>/dev/null)" \
  = True ] && ok "15 cron auto-filed the PR to $AF_KEY" || fail "15 auto-filing -> $r"
AF_ID="$(printf '%s' "${r%$'\n'*}" | jget "[a['id'] for a in d['auto'] if a['title'] == 'Unrelated words only'][0]" 2>/dev/null)"
r="$(api POST "/api/filing-suggestions/$AF_ID/undo")"
[ "${r##*$'\n'}" = 200 ] && ok "15 undo the auto-filing -> 200" || fail "15 undo -> $r"
set -e

r="$(curl -s -X POST -H "Authorization: Bearer $RW" -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_board","arguments":{}}}' "$BASE/api/mcp" || true)"
case "$r" in *'"isError":false'*|*'"isError": false'*) ok "8 POST /api/mcp get_board -> isError false";; *) fail "8 POST /api/mcp get_board: $r";; esac

t="$(curl -s -o /dev/null -w '%{time_total}' -H "Authorization: Bearer $RW" "$BASE/api/board")"
echo "     warm /api/board: ${t}s (informational; cold start and D1 free-tier usage unmeasured)"

if [ "$FAILED" = 0 ]; then
  echo "ACCEPTANCE PASS"
else
  echo "ACCEPTANCE FAIL"
  tail -20 "$TMP/dev.log" || true
  exit 1
fi
