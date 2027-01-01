"""The gateway and the board as real local Workers with real local databases. scripts/acceptance-gateway.sh starts this.

It runs the contract kit's gateway checks, then the example connector, then stops the board and the gateway in turn and
looks for anything lost or doubled. Everything lives in a temporary folder; nothing outside this machine is touched."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import trial

ROOT = Path(__file__).resolve().parents[2]
BOARD_PORT, GATE_PORT = 8797, 8798
BOARD, GATE = f"http://localhost:{BOARD_PORT}", f"http://localhost:{GATE_PORT}"
UV = ["uv", "run", "--python", "3.13"]
LOCAL = "wrangler.gateway-local.jsonc"
FAILED = []


def check(what: str, ok, shown="") -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {what}{'' if ok else f': {shown}'}", flush=True)
    if not ok:
        FAILED.append(what)


def call(method: str, url: str, key: str | None = None, body=None, headers=None):
    req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(), headers={
        "User-Agent": "loopboard-acceptance/1", "Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {}), **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            text = r.read()
            return r.status, json.loads(text) if text[:1] in (b"{", b"[") else text
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")[:300]
    except OSError as e:
        return 0, str(e)


class Local:
    """The two Workers, each with a config of its own next to the real one (a config's paths are read from where it lies)."""

    def __init__(self, tmp: Path, **more):
        """`more`: settings of the board beside the usual ones."""
        self.tmp, self.procs = tmp, {}
        self.env = {**os.environ, "WRANGLER_SEND_METRICS": "false", "WRANGLER_REGISTRY_PATH": str(tmp / "registry"), "XDG_CONFIG_HOME": str(tmp / "xdg")}
        self.configs = []
        self._config("worker", lambda c: c | {"vars": {**c.get("vars", {}), "DECISIONS_ANSWER_ENABLED": "true", **more}, "services": [{"binding": "GATEWAY", "service": "loopboard-gateway", "entrypoint": "FromBoard"}]})
        # Without the request limit: the kit sends far more in a minute than a connector may.
        self._config("gateway", lambda c: {k: v for k, v in c.items() if k != "ratelimits"} | {"main": "src/kit_main.py"})
        (ROOT / "worker" / "public").mkdir(exist_ok=True)

    def _config(self, part: str, change) -> None:
        text = (ROOT / part / "wrangler.jsonc").read_text()
        plain = "\n".join(line for line in text.splitlines() if not line.strip().startswith("//"))
        path = ROOT / part / LOCAL
        path.write_text(json.dumps(change(json.loads(plain)), indent=1))
        self.configs.append(path)

    def sql(self, part: str, name: str, text: str) -> list[dict]:
        # The command line opens the file that the running Worker has open, and rarely fails at it. Only a read is tried again.
        tries = 3 if text.lstrip().lower().startswith("select") else 1
        for n in range(1, tries + 1):
            r = subprocess.run(["npx", "wrangler", "d1", "execute", name, "--local", "--json", "-c", LOCAL, "--persist-to", str(self.tmp / part),
                                "--command", text], cwd=ROOT / part, env=self.env, capture_output=True, text=True)
            if r.returncode == 0:
                return json.loads(r.stdout[r.stdout.index("["):])[0]["results"]
            print(f"     reading the local database failed (try {n}): {r.stdout[-300:]} {r.stderr[-300:]}", flush=True)
            time.sleep(2)
        raise SystemExit("FAIL the local database cannot be read or written")

    def migrate(self, part: str, name: str) -> None:
        subprocess.run(["npx", "wrangler", "d1", "migrations", "apply", name, "--local", "-c", LOCAL, "--persist-to", str(self.tmp / part)],
                       cwd=ROOT / part, env=self.env, capture_output=True, check=True)

    def start(self, part: str) -> None:
        port = {"worker": BOARD_PORT, "gateway": GATE_PORT}[part]
        log = (self.tmp / f"{part}.log").open("a")
        self.procs[part] = subprocess.Popen(
            [*UV, "pywrangler", "dev", "-c", LOCAL, "--port", str(port), "--inspector-port", str(port + 1000), "--test-scheduled",
             "--persist-to", str(self.tmp / part)], cwd=ROOT / part, env=self.env, stdout=log, stderr=log, start_new_session=True)
        for _ in range(180):
            if call("GET", f"http://localhost:{port}/api/health")[0] in (401, 404):
                return
            time.sleep(1)
        print((self.tmp / f"{part}.log").read_text()[-3000:])
        raise SystemExit(f"FAIL {part} did not start")

    def stop(self, part: str) -> None:
        """Killed, not asked: what is in memory is lost."""
        p = self.procs.pop(part, None)
        if p:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            time.sleep(2)

    def close(self) -> None:
        for part in list(self.procs):
            self.stop(part)
        for c in self.configs:
            c.unlink(missing_ok=True)


def script(part: str, name: str, *args) -> tuple[str, str]:
    r = subprocess.run([*UV, "python", f"scripts/{name}", *args], cwd=ROOT / part, capture_output=True, text=True, check=True)
    return r.stdout, r.stderr


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="gateway-"))
    w = Local(tmp)
    try:
        w.migrate("worker", "loopboard")
        w.migrate("gateway", "loopboard-gateway")
        declaration = tmp / "kit.json"
        declaration.write_text(json.dumps({"contract": 1, "name": "Kit", "every_minutes": 15, "commands": ["note", "answer", "cancel"], "can_look_up": True}))
        keys = {}
        for name, source, more in (("main", "main", ["--declaration", str(declaration)]), ("second", "main", ["--new-key"]),
                                   ("other", "other", ["--declaration", str(declaration)]),
                                   ("desk", "desk", ["--declaration", str(ROOT / "contract-kit" / "example" / "connector.json")]),
                                   ("answers", "answers", ["--declaration", str(declaration)]),
                                   ("trial", trial.SOURCE, ["--declaration", str(ROOT / "contract-kit" / "example" / "connector.json")])):
            out, err = script("gateway", "make_source.py", "--source", source, *more)
            w.sql("gateway", "loopboard-gateway", out)
            keys[name] = err.split("KEY=", 1)[1].strip()
        out, _ = script("worker", "make_token.py", "--name", "acceptance", "--scopes", "read,write,human")
        token = next(x for x in out.splitlines() if x.startswith("TOKEN=")).removeprefix("TOKEN=")
        w.sql("worker", "loopboard", next(x for x in out.splitlines() if x.startswith("INSERT")))
        check("two databases, six keys, one token", True)

        w.start("worker")
        w.start("gateway")
        check("both Workers answer", True)

        kit = subprocess.run([*UV, "contract-kit", "gateway", "--address", GATE, "--test-address", GATE + "/kit", "--key", keys["main"],
                              "--second-key", keys["second"], "--other-key", keys["other"]], cwd=ROOT / "contract-kit", capture_output=True, text=True)
        lines = kit.stdout.strip().splitlines()
        check(f"contract kit: {lines[-1] if lines else kit.stderr[-500:]}", kit.returncode == 0 and " 0 do not apply" in lines[-1],
              "\n".join(x for x in lines if not x.startswith("ok")))
        call("POST", GATE + "/kit/reset", body={"connectors": {}})

        def desk(requests: list[dict]) -> None:
            (tmp / "desk.json").write_text(json.dumps({"requests": requests}))
            r = subprocess.run([sys.executable, str(ROOT / "contract-kit" / "example" / "desk.py")], capture_output=True, text=True, env={
                **os.environ, "LOOPBOARD_ADDRESS": GATE, "LOOPBOARD_KEY": keys["desk"], "DESK_SOURCE": str(tmp / "desk.json"), "DESK_BOOK": str(tmp / "book.txt")})
            if r.returncode:
                raise RuntimeError(f"desk.py failed: {r.stdout[-300:]} {r.stderr[-500:]}")

        def request(n: int, state="new", minute=0) -> dict:
            return {"id": str(n), "title": f"Book request {n}, {state}", "state": state, "assignee": "staff", "text": "t", "revision": minute,
                    "url": f"https://desk.example/requests/{n}", "last_activity_at": time.strftime(f"%Y-%m-%dT0{minute}:00:00Z", time.gmtime(time.time() - 86400))}

        def items() -> dict[str, str]:
            return {r["external_id"]: r["title"] for r in w.sql("worker", "loopboard", "select external_id, title from items where source = 'desk'")}

        def wait_for(want, seconds=30) -> bool:
            for _ in range(seconds):
                if want():
                    return True
                time.sleep(1)
            return False

        def created_once() -> bool:
            return not w.sql("worker", "loopboard", "select subject_id from events where kind = 'item.created' group by subject_id having count(*) > 1")

        def minute() -> None:
            call("GET", GATE + "/cdn-cgi/handler/scheduled")

        desk([request(n) for n in range(1, 6)])
        check("the example connector's 5 records are on the board", wait_for(lambda: len(items()) == 5), items())
        desk([request(1, "working", 1), *[request(n) for n in range(2, 6)]])
        check("its change is on the board", wait_for(lambda: items().get("1") == "Book request 1, working"), items())
        status, src = call("GET", BOARD + "/api/sources", token)
        check("the board knows the source and calls it good", status == 200 and "good" in [s["state"] for s in src["sources"] if s["name"] == "desk"], src)

        w.stop("worker")
        desk([request(1, "done", 2), *[request(n) for n in range(2, 8)]])
        waiting = w.sql("gateway", "loopboard-gateway", "select count(*) as n from messages where source = 'desk' and state = 'waiting'")[0]["n"]
        check(f"board stopped: the gateway accepts, {waiting} messages wait", waiting >= 3, waiting)
        w.stop("gateway")
        w.start("gateway")
        left = w.sql("gateway", "loopboard-gateway", "select count(*) as n from messages where source = 'desk' and state = 'waiting'")[0]["n"]
        check("they are still there after the gateway was killed", left == waiting, (left, waiting))
        time.sleep(31)
        minute()
        w.start("worker")
        check("not on the board yet", len(items()) == 5, items())

        def caught_up() -> bool:
            minute()  # on Cloudflare this comes every minute; here a few seconds apart
            return len(items()) == 7 and items()["1"] == "Book request 1, done"
        check("board back: the minute check catches up by itself", wait_for(caught_up), items())
        tried = w.sql("gateway", "loopboard-gateway", "select max(tries) as n from messages where source = 'desk'")[0]["n"]
        check("waiting used up no tries", tried == 0, tried)
        check("no record was made twice", created_once())

        ask = {"contract": 1, "id": "aside-1", "type": "record.changed", "record": {
            "id": "q1", "version": 1, "kind": "context", "title": "Notes", "project": "NOPE", "fingerprint": "f", "context": {"summary": "Not on the board."}}}
        call("POST", GATE + "/messages", keys["desk"], {"messages": [ask]})

        def aside():
            _, got = call("GET", BOARD + "/api/ingest/gateway", token)
            return [a for s in got["sources"] if s["name"] == "desk" for a in s["set_aside"]]
        check("a record the board cannot use is shown with its reason", wait_for(lambda: len(aside()) == 1) and "NOPE" in aside()[0]["reason"], aside())
        status, said = call("POST", BOARD + "/api/ingest/gateway/desk/retry", token, {"id": "aside-1"})
        check("Try again goes through both Workers and back", status == 200 and said["state"] == "aside", (status, said))
        status, said = call("POST", BOARD + "/api/ingest/gateway/desk/held", token, {"code": "none", "action": "close"})
        check("a held listing that is not there is a 409", status == 409, (status, said))

        status, said = call("POST", BOARD + "/api/ingest/gateway/desk/dismiss", token, {"id": "aside-1"})
        check("Dismiss takes it off the page", status == 200 and said["state"] == "dismissed" and aside() == [], (status, said))
        call("POST", GATE + "/messages", keys["desk"], {"messages": [{**ask, "id": "aside-2"}]})
        call("POST", GATE + "/messages", keys["desk"], {"messages": [{**ask, "id": "aside-3", "record": {**ask["record"], "id": "q2"}}]})
        check("the same version again stays off the page, another record is shown",
              wait_for(lambda: [a["record"] for a in aside()] == ["q2"]) and "aside-2" not in json.dumps(aside()), aside())

        # Every kind, through both Workers, in an order in which most links come before what they point to.
        call("POST", BOARD + "/api/projects", token, {"key": "DEMO", "name": "Demo"})
        kinds = [
            {"id": "k-question", "kind": "question", "title": "Which cover?", "waits_on": "human:owner", "links": [{"type": "about", "to": "desk:k"}],
             "question": {"text": "Which cover?", "code": "desk-1", "status": "open", "options": [{"id": "a", "label": "Blue"}, {"id": "b", "label": "Red"}]}},
            {"id": "k-follow", "kind": "follow_up", "title": "Ask about the index", "waits_on": "agent:desk", "links": [{"type": "about", "to": "desk:k"}]},
            {"id": "k-change", "kind": "change", "title": "New cover", "state": "review", "waits_on": "human:owner", "addresses": ["desk:k-change"]},
            {"id": "k-run", "kind": "run", "title": "Draw the cover", "state": "in_progress", "waits_on": "source:desk", "links": [{"type": "worked_by", "to": "desk:k"}]},
            {"id": "k-request", "kind": "request", "title": "A cover, please", "waits_on": "agent:desk", "addresses": ["desk:k-request"]},
            {"id": "k-work", "kind": "work", "title": "Make the cover", "project": "DEMO", "own_task": True, "state": "in_progress", "waits_on": "agent:desk",
             "addresses": ["desk:k"], "links": [{"type": "delivered_by", "to": "desk:k-change"}, {"type": "requested_by", "to": "desk:k-request"}]},
            {"id": "k-context", "kind": "context", "title": "Notes", "project": "DEMO", "context": {"summary": "A demo."}}]
        for n, r in enumerate(kinds):
            more = {} if r["kind"] == "context" else {"state": r.get("state", "todo")}
            call("POST", GATE + "/messages", keys["desk"], {"messages": [
                {"contract": 1, "id": f"kind-{n}", "type": "record.changed", "record": {"version": 1, "fingerprint": "f", **r, **more}}]})
        linked = lambda: [r["external_id"] for r in w.sql("worker", "loopboard", "select i.external_id from items i join tasks t on t.id = i.task_id "  # noqa: E731
                                                         "where t.key = 'DEMO-1' order by i.external_id")]
        check("seven kinds: five records on one task", wait_for(lambda: len(linked()) == 5), linked())  # a question has a task of its own
        _, asked = call("GET", BOARD + "/api/decisions/desk-1", token)
        check("the question is on that task and is answered at its source", isinstance(asked, dict) and asked["task_key"] == "DEMO-1" and asked["answer_at"], asked)
        _, notes = call("GET", BOARD + "/api/projects/DEMO/context", token)
        check("the project has its notes", isinstance(notes, dict) and (notes["context"] or {}).get("summary") == "A demo.", notes)

        # A question answered on the board, and a made-up connector that collects and reports.
        code = {"Q": "desk-9", "Q2": "desk-10"}

        def ask(n: int, rid="Q", version="v1", label="Blue", state="todo", **q) -> None:
            q = {"text": "Which cover?", "code": code[rid], "status": "open", "options": [{"id": "a", "label": label}, {"id": "b", "label": "Red"}], "pick": "a",
                 "form": {"version": version, "type": "questions", "questions": [{"id": "cover", "prompt": "Which cover?", "required": True, "mode": "single", "other": True,
                          "options": [{"id": "a", "label": label}, {"id": "b", "label": "Red"}]}]}, **q}
            call("POST", GATE + "/messages", keys["answers"], {"messages": [{"contract": 1, "id": f"ask-{n}", "type": "record.changed", "record": {
                "id": rid, "version": n, "kind": "question", "title": "Which cover?", "project": "DEMO", "state": state, "fingerprint": f"f{n}", "url": "https://desk.example/q",
                **({"waits_on": "human:owner"} if state == "todo" else {}), "links": [{"type": "about", "to": "desk:k"}], "question": q}}]})

        def question(name="desk-9") -> dict:
            got = call("GET", BOARD + f"/api/decisions/{name}", token)[1]
            return got if isinstance(got, dict) else {}

        def needs() -> list:
            return [r["reply_code"] for r in call("GET", BOARD + "/api/needs-you", token)[1]]

        def press(choice: str, name="desk-9") -> tuple:
            return call("POST", BOARD + f"/api/decisions/{name}/card-answer", token, {"expected_seq": question(name)["seq"], "action": "respond",
                                                                                 "answers": [{"question": "cover", "options": [choice]}]})

        def collect() -> list:
            return call("POST", GATE + "/commands/take", keys["answers"], {"contract": 1})[1]["commands"]

        def report(c: dict, status: str, **more) -> int:
            return call("POST", f"{GATE}/commands/{c['id']}/report", keys["answers"], {"contract": 1, "status": status, "lease": c["lease"], "evidence": "seen", **more})[0]

        def story() -> list:
            _, t = call("GET", BOARD + "/api/tasks/DEMO-1?activity_limit=50", token)
            return [(r["kind"].removeprefix("task.message_"), r["message"]["text"]) for r in reversed(t["activity"]) if r["type"] == "event" and r["kind"].startswith("task.message_")]

        ask(1)
        check("answer: the question is in Needs you with its form", wait_for(lambda: "card_form" in question()) and "desk-9" in needs(), question())
        status, said = press("b")
        check("answer: he answers", status == 200 and said["answer"] == "Red" and "desk-9" not in needs(), (status, said))
        check("answer: pressed again it is the same one", press("b")[0] == 409)
        got = collect()
        check("answer: the connector collects it once, by its id", [c["answer"]["questions"] for c in got] == [[{"id": "cover", "options": ["b"]}]] and collect() == [], got)
        report(got[0], "not_sent", reason="agent_off")
        check("answer: not sent, so it is back with the reason", wait_for(lambda: "desk-9" in needs()) and question()["card_form"]["not_sent"]["reason"] == "agent_off", question())
        press("a")
        [c] = collect()
        w.stop("worker")
        check("answer: the board is away, the report is kept", report(c, "delivered") == 200)
        w.stop("gateway")  # killed too, so nothing but its database knows of the report
        w.start("gateway")
        w.start("worker")  # the local tool may need a minute to find it again
        check("answer: the minute check tells it later", wait_for(lambda: minute() or question().get("status") == "done", 120), question())
        check("answer: the task's history has it all", story() == [("queued", "Red"), ("not_sent", "Red"), ("queued", "Blue"), ("delivered", "Blue")] and "desk-9" not in needs(), story())

        ask(3, "Q2")  # for later, when the gateway is stopped
        check("answer: a second question is open", wait_for(lambda: "card_form" in question("desk-10")), question("desk-10"))

        # The trial of the release plan, as it will run on the live gateway.
        (tmp / "key").write_text("KEY=" + keys["trial"])
        gate_facts = lambda: w.sql("gateway", "loopboard-gateway", " ".join(trial.GATEWAY_SQL.split()))[0]  # noqa: E731
        board_facts = lambda: w.sql("worker", "loopboard", " ".join(trial.BOARD_SQL.split()))[0]  # noqa: E731
        ran = [trial.send(tmp, GATE)]
        time.sleep(2)  # a listing leaves alone what came in the second it started; the live runs are 15 minutes apart
        ran.append(trial.send(tmp, GATE))
        check("trial: two runs arrive", all(r["ok"] for r in ran) and wait_for(lambda: board_facts()["title"] == "Gateway trial 1, run 2"), ran)
        check("trial: a bad record is set aside", trial.bad(tmp, GATE)["status"] == "set_aside")
        word, why = trial.verdict(ran, {**gate_facts(), "aside": 0}, board_facts(), None, time.time() + 600)
        check("trial: the check says GOOD", word == "GOOD", why)

        def state(name: str) -> str:
            _, got = call("GET", BOARD + "/api/sources", token)
            return next(s["state"] for s in got["sources"] if s["name"] == name)
        w.sql("worker", "loopboard", f"update source_runs set last_good_at = 1, first_heard_at = 1 where source = '{trial.SOURCE}'")
        check("a source that stopped is quiet", state(trial.SOURCE) == "quiet", state(trial.SOURCE))
        w.sql("gateway", "loopboard-gateway", script("gateway", "make_source.py", "--source", trial.SOURCE, "--off")[0])
        check("switched off at the gateway it is not", state(trial.SOURCE) == "off", state(trial.SOURCE))

        w.stop("gateway")
        check("gateway stopped: it still is not", state(trial.SOURCE) == "off", state(trial.SOURCE))
        status, said = call("GET", BOARD + "/api/ingest/gateway", token)
        check("gateway stopped: an answer is refused and the question stays", (got := press("a", "desk-10"))[0] == 503 and "desk-10" in needs(), got)
        check("gateway stopped: the board says so and goes on", status == 200 and said["answers"] is False and call("GET", BOARD + "/api/board", token)[0] == 200, (status, said))
    finally:
        w.close()
    print("GATEWAY ACCEPTANCE " + ("FAIL" if FAILED else "PASS"))
    if FAILED:
        print(f"logs: {tmp}")
    return bool(FAILED)


if __name__ == "__main__":
    sys.exit(main())
