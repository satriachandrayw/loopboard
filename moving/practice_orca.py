"""Practises Orca's move on this computer: the board and the gateway as real local Workers, and a made-up Orca with three bots.

    uv run --python 3.13 python practice_orca.py
    uv run --python 3.13 python practice_orca.py --job <script>     with the owner's own job instead of the small one below

scripts/practice-move.sh orca starts this. It must print PRACTICE PASS. Everything lives in a temporary folder."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "gateway" / "scripts"), str(ROOT / "sources" / "orca" / "kit")]

import made_up  # noqa: E402
import shown  # noqa: E402
from acceptance import BOARD, FAILED, GATE, LOCAL, Local, call, check, script  # noqa: E402
from move import Move, Stop, World  # noqa: E402

JOB = """set -u
cd "$HOME"; set -a; . .config/loopboard/sync.env; set +a
if [ -e .local/state/loopboard/moved-orca ]; then
  LOOPBOARD_ADDRESS="$LOOPBOARD_GATEWAY_ADDRESS" LOOPBOARD_KEY="$LOOPBOARD_KEY_ORCA" exec python3 -I .local/share/loopboard/orca/current --config .config/loopboard/connectors-orca.toml
fi
bad=0
for c in .config/loopboard/old/connectors-orca-*.toml; do
  PYTHONPATH=projects/loopboard/connectors/src LOOPBOARD_EVERY_MINUTES=5 python3 -m loopboard_connectors.cli sync orca --config "$c" || bad=1
done
exit $bad
"""
# All that must survive: every line, step, task, question and place, with its own number on the board.
HISTORY = ("select json_object('lines', (select json_group_array(json_array(p.id, p.item_id, p.ref, p.text)) from progress p where p.item_id not in (select id from items where external_id = 'third#5')), "
           "'events', (select json_group_array(json_array(id, kind, subject_id, payload)) from events), "
           "'tasks', (select json_group_array(json_array(id, key, status, waiting_on, origin_item_id, last_activity_at)) from tasks), "
           "'questions', (select json_group_array(json_array(reply_code, status, answer, task_id)) from decisions), "
           "'places', (select json_group_array(json_array(id, external_id, filing, task_id, epic_id, project_id)) from items)) as j")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job", type=Path)
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="move-"))
    home, w = tmp / "home", Local(tmp, NUDGE_ENABLED="true")
    cfg, state = home / ".config" / "loopboard", home / ".local" / "state" / "loopboard"
    try:
        for d in (cfg / "moving", cfg / "old", state / "orca-configs", home / "projects"):
            d.mkdir(parents=True)
        (home / "projects" / "loopboard").symlink_to(ROOT)
        orca = made_up.fill(tmp / "orca")
        config, _ = made_up.settings(orca, cfg / "old", url=BOARD, token_env="LOOPBOARD_TOKEN_ORCA")
        shutil.move(config, cfg / config.name)
        for f in (cfg / "old").glob("*.toml"):  # where the owner's job looks for them
            shutil.copy(f, state / "orca-configs")
        installed = home / ".local" / "share" / "loopboard"
        subprocess.run([sys.executable, str(ROOT / "sources" / "install.py"), "orca", "--to", str(installed)], check=True)
        job = tmp / "job.sh"
        job.write_text(a.job.read_text() if a.job else JOB)
        sql = 'cd "$0" && exec npx wrangler d1 execute "$1" --local --json -c "$2" --persist-to "$3" --command "$4"'
        s = {"source": "orca", "flag": str(state / "moved-orca"), "lock": str(state / "moving-orca.lock"), "queue": "orca", "busy": True,
             "run": ["env", f"HOME={home}", "LOOPBOARD_LEG_LOCKED=1", "bash", str(job)],
             "warm": ["python3", "-I", str(installed / "orca" / "current"), "--config", str(cfg / config.name), "--warm"],
             "board_sql": ["bash", "-c", sql, str(ROOT / "worker"), "loopboard", LOCAL, str(tmp / "worker"), "{sql}"],
             "gateway_sql": ["bash", "-c", sql, str(ROOT / "gateway"), "loopboard-gateway", LOCAL, str(tmp / "gateway"), "{sql}"]}
        (cfg / "moving" / "orca.toml").write_text("".join(f"{k} = {json.dumps(v)}\n" for k, v in s.items()))
        os.environ |= w.env
        world = World(s)

        w.migrate("worker", "loopboard")
        w.migrate("gateway", "loopboard-gateway")
        out, err = script("gateway", "make_source.py", "--source", "orca", "--declaration", str(ROOT / "sources" / "orca" / "connector" / "connector.json"))
        w.sql("gateway", "loopboard-gateway", out)
        key, tokens, inserts = err.split("KEY=", 1)[1].strip(), {}, []
        for name, scopes in (("owner", ["--scopes", "read,write,human"]), ("old", ["--scopes", "ingest", "--source", "orca"]), ("asks", ["--scopes", "ingest", "--source", "hermes-asks"]),
                             ("github", ["--scopes", "ingest", "--source", "github"]), ("issues", ["--scopes", "ingest", "--source", "github-issues"]), ("plugin", ["--scopes", "runner:orca"])):
            out, _ = script("worker", "make_token.py", "--name", name, *scopes)
            tokens[name] = next(x for x in out.splitlines() if x.startswith("TOKEN=")).removeprefix("TOKEN=")
            inserts.append(next(x for x in out.splitlines() if x.startswith("INSERT")))
        w.sql("worker", "loopboard", " ".join(x if x.rstrip().endswith(";") else x + ";" for x in inserts))
        (cfg / "sync.env").write_text(f"LOOPBOARD_TOKEN_ORCA={tokens['old']}\nLOOPBOARD_KEY_ORCA={key}\nLOOPBOARD_GATEWAY_ADDRESS={GATE}\n")
        w.start("worker")
        w.start("gateway")
        for k, name in (("DEMO", "Demo"), ("SITE", "Site")):
            call("POST", BOARD + "/api/projects", tokens["owner"], {"key": k, "name": name})
        today = {"last_activity_at": "2026-12-01T00:00:00Z", "project_key": "DEMO"}
        call("POST", BOARD + "/api/ingest", tokens["github"], {"source": "github", "items": [
            {**today, "external_id": "acme/app#7", "title": "Pages", "url": "https://github.com/acme/app/pull/7", "status_category": "review", "waiting_on": "agent:helper"}]})
        call("POST", BOARD + "/api/ingest", tokens["issues"], {"source": "github-issues", "items": [
            {**today, "external_id": "acme/app#3", "title": "Pages are slow", "url": "https://github.com/acme/app/issues/3", "status_category": "todo", "waiting_on": "agent:helper", "own_task": True}]})
        question = {"external_id": "D-12", "title": "Blue or red?", "status_category": "todo", "waiting_on": "human:owner", "question": "Blue or red?", "answer_how": "Reply", "reply_code": "D-12",
                    "decision": {"status": "open", "options": ["Blue", "Red"], "created_at": int(time.time()) - 60, "asked_in": {"kind": "orca_chat", "ref": "c-main"}}}
        call("POST", BOARD + "/api/ingest", tokens["asks"], {"source": "hermes-asks", "items": [{**today, **question}]})

        said: list[str] = []

        def move(way: str) -> bool:
            said.clear()
            began = time.time()
            with Move(s, world, say=said.append) as m:
                try:
                    ok = getattr(m, way)()
                except Stop as e:
                    said.append(f"STOPPED: {e}")
                    ok = None
            print(f"     {way} took {round(time.time() - began)} seconds: {' / '.join(said)}", flush=True)
            return ok

        def now() -> dict:
            return shown.read(world.board(shown.sql("orca", via=True)))

        def history() -> dict:
            return json.loads(world.board(HISTORY)[0]["j"])

        def until(want, seconds=40) -> bool:
            for _ in range(seconds // 2):
                if want():
                    return True
                time.sleep(2)
            return False

        def task(name: str) -> str:
            return world.board(f"select t.key from tasks t join items i on i.task_id = t.id where i.source = 'orca' and i.external_id = '{name}'")[0]["key"]

        def press(name: str, kind: str, text: str | None = None) -> tuple[int, dict]:
            return call("POST", f"{BOARD}/api/tasks/{task(name)}/messages", tokens["owner"], {"kind": kind, **({"text": text} if text else {})})

        def sent(name: str) -> list[dict]:
            return call("GET", f"{BOARD}/api/tasks/{task(name)}/messages", tokens["owner"])[1]["messages"]

        check("the old script fills the board, one bot after the other", world.run() is None and world.run() is None and len(now()["records"]) >= 20, now()["run"])
        was, before = now(), history()
        check("the question is on its item's task", any(q[3] for q in before["questions"]), before["questions"])

        code, m = press("helper#1", "comment", "Sent the old way.")
        check("a nudge waits in the old queue", code == 201 and m["runner"] == "orca" and "command" not in m, (code, m))
        check("the switch waits for it", move("switch") is None and "1 messages of yours" in said[-1], said)
        pulled = call("GET", f"{BOARD}/api/runners/orca/messages", tokens["plugin"])[1]["messages"]
        for x in pulled:  # what the plugin does
            call("POST", f"{BOARD}/api/runners/orca/messages/{x['id']}/ack", tokens["plugin"], {"state": "delivered", "evidence": "told its bot"})
        before = history()

        orca.faults()
        check("switch", move("switch"), said)
        got = now()
        check(f"all {len(got['records'])} records are the same", not [d.words() for d in shown.diff(was, got) if d.record != "third#5"], [d.words() for d in shown.diff(was, got)])
        check("the same history, tasks, questions and places", history() == before, [k for k, v in history().items() if v != before[k]])
        via = {n for n, v in got["via"].items() if v is None}
        check("every record is the connector's, but those neither sends", all(got["records"][n]["status"] in ("done", "canceled") for n in via), via)

        code, m = press("helper#1", "comment", "Please add a test.")
        check("the same button sends through the gateway", code == 201 and m.get("command") and m["state"] == "queued", (code, m))
        check("and nothing into the old queue", call("GET", f"{BOARD}/api/runners/orca/messages", tokens["plugin"])[1] == {"messages": []})
        check("no way back while it is on its way", move("back") is None and "still on their way" in said[-1], said)
        orca.faults(say="lost")  # Orca has it, and the answer never came
        world.run()
        orca.faults()
        check("its bot got it once", orca.times(m["command"]) == 1)
        check("and the board says so", until(lambda: sent("helper#1")[0]["state"] == "delivered"), sent("helper#1")[:1])
        orca.event(1, text=f"The test is there.\n\n[loopboard {m['command']}]")
        world.run()
        check("the reply stands under it", until(lambda: sent("helper#1")[0].get("reply") == "The test is there."), sent("helper#1")[:1])

        w.stop("gateway")
        away = press("second#4", "send_back", "The banner has the old date.")
        check("the gateway is away: nothing says it was sent", away[0] == 503 and not sent("second#4"), away)
        w.start("gateway")
        tries = []
        until(lambda: tries.append(press("second#4", "send_back", "The banner has the old date.")) or tries[-1][0] == 201, 60)
        code, m = tries[-1]
        check("pressed again until it took it: one message", code == 201 and len(sent("second#4")) == 1
              and world.gateway("select count(*) as n from commands where kind = 'send_back'")[0]["n"] == 1, tries)
        orca.faults(say="nothing")  # Orca dies before it has it
        world.run()
        check("one that Orca never got is not called sent", orca.times(m["command"]) == 0 and sent("second#4")[0]["state"] == "queued", sent("second#4")[:1])
        orca.faults()
        world.gateway("update commands set until = 1 where status = 'unsure'")  # the five minutes of its hold
        world.run()
        check("a later run looks, and then sends it once, also to an item that is done", orca.times(m["command"]) == 1 and until(lambda: sent("second#4")[0]["state"] == "delivered"), sent("second#4")[:1])

        orca.faults(bots=["Third"])
        n = {k: r["status"] for k, r in now()["records"].items()}
        world.gateway("update records set at = at - 900000")
        world.run()
        check("a bot that can't be read closes nothing", until(lambda: now()["run"]["outcome"] == "partly_good") and {k: r["status"] for k, r in now()["records"].items()} == n, now()["run"])
        orca.faults()

        orca.item(61, "Second", title="[DEMO-900] Made for a later task")
        world.run()
        check("an item that names a task nobody made waits in Unfiled", until(lambda: now()["records"].get("second#61", {}).get("filing") == "unfiled"), now()["records"].get("second#61"))
        world.board("insert into tasks(project_id, seq, key, summary, description, done_when, status, owner, waiting_on, reporter, last_activity_at, created_at, updated_at) "
                    "values (1, 900, 'DEMO-900', 'The later task', '', '', 'todo', 'owner', 'human:owner', 'owner', 1, 1, 1)")
        call("GET", BOARD + "/cdn-cgi/handler/scheduled")
        check("the board files it by itself once the task is there", until(lambda: now()["records"]["second#61"]["task"] == "DEMO-900"), now()["records"]["second#61"])

        # Something is stuck at the gateway when we go back.
        w.stop("worker")
        orca.item(20, title="Older, and stuck at the gateway")
        world.run()
        check("the board is away: messages wait at the gateway", world.gateway("select count(*) as n from messages where state = 'waiting'")[0]["n"] >= 1)
        w.start("worker")
        orca.item(20, title="Newer, sent by the old script")
        names, past = set(now()["records"]), history()
        check("back", move("back"), said)
        for _ in range(3):
            call("GET", GATE + "/cdn-cgi/handler/scheduled")
            time.sleep(1)
        got = now()
        check("the old script has every record again", set(got["records"]) == names and got["records"]["third#20"]["title"] == "Newer, sent by the old script" and not any(got["via"].values()),
              [n for n, v in got["via"].items() if v])
        late = history()
        check("nothing of the history is gone", all({json.dumps(x) for x in past[k]} <= {json.dumps(x) for x in late[k]} for k in ("lines", "events")), "")
        check("no message was lost or sent twice", all(orca.times(x["command"]) == 1 for n in ("helper#1", "second#4") for x in sent(n) if x.get("command")))
        code, m = press("helper#1", "comment", "The old way again.")
        check("the same button uses the old queue again", code == 201 and "command" not in m and m["target"] == "orca:helper#1", (code, m))
        for x in call("GET", f"{BOARD}/api/runners/orca/messages", tokens["plugin"])[1]["messages"]:
            call("POST", f"{BOARD}/api/runners/orca/messages/{x['id']}/ack", tokens["plugin"], {"state": "delivered", "evidence": "told its bot"})
        was = history()
        check("switch again, with the same history", move("switch") and history() == was, said)
    finally:
        w.close()
        if not FAILED:
            shutil.rmtree(tmp, ignore_errors=True)
    print("PRACTICE " + (f"FAIL, see {tmp}" if FAILED else "PASS"))
    return bool(FAILED)


if __name__ == "__main__":
    sys.exit(main())
