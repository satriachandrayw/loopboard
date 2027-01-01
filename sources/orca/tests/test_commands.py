"""Each command of the owner is on the item once, whatever stops in between (docs/contract.md, Commands)."""
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from commands import HEAD, Desk, words
from contract_kit.standin import Gateway, Server, Source
from talk import iso

CONNECTOR = Path(__file__).resolve().parents[1] / "connector"
KEY = "key-of-orca"
DECLARATION = json.loads((CONNECTOR / "connector.json").read_text())


def serve(gate) -> Server:
    gate.reported = {}

    def answer(method, path, headers, raw):
        if path.endswith("/report"):
            gate.reported[path.split("/")[2]] = json.loads(raw)
        return gate.handle(method, path, headers.get("Authorization"), raw)
    return Server(answer)


@pytest.fixture
def line(here):
    """The whole connector against the kit's gateway."""
    gate = Gateway({KEY: "orca"}, clock=time.time)
    src = gate.sources["orca"] = Source(commands=DECLARATION["commands"])
    server = serve(gate)
    here.w.item(7, "Helper")
    here.w.item(8, "Second", status="done", closedAt=int(time.time() * 1000))

    class Line:
        gateway, source = gate, src

        def run(self):
            r = subprocess.run([sys.executable, "-I", str(CONNECTOR), "--config", str(here.config)], capture_output=True, text=True,
                               env={"LOOPBOARD_ADDRESS": server.url, "LOOPBOARD_KEY": KEY, "PATH": "/usr/bin:/bin"})
            assert r.returncode == 0, r.stdout + r.stderr
            return r

        def give(self, record="7", kind="note", **more):
            return gate.give(src, {"kind": kind, "record": record, "from": "human:sam", "text": "Please add a test.", **more})["id"]

        def state(self, cid):
            return next(c for c in src.commands if c["out"]["id"] == cid)
    yield Line()
    server.close()


def test_every_kind_reaches_the_item_once_with_what_it_is_about(here, line):
    task = {"key": "DEMO-1", "summary": "Ship it", "done_when": ["The page opens.", "Check: open it"], "url": "https://board.test/#/task/DEMO-1"}
    given = {k: line.give(kind=k, task=task, **({"about": "https://github.com/acme/app/pull/7"} if k in ("merge", "close") else {})) for k in HEAD}
    for _ in range(8):  # of one record only one command is given out at a time
        line.run()
    texts = here.w.mail(7)
    assert len(texts) == len(HEAD) and {line.state(c)["status"] for c in given.values()} == {"delivered"}
    of = {k: next(t for t in texts if t.endswith(f"[loopboard {c}]")) for k, c in given.items()}
    assert all("DEMO-1 “Ship it”" in t and "Please add a test." in t for t in of.values())
    assert "1. The page opens.\n2. Check: open it" in of["validate"] and "https://github.com/acme/app/pull/7" in of["merge"]
    [sent] = [x for x in here.w.read()["said"] if x.startswith("orchestration send") and "DEMO-1" in x][:1]
    assert "--from bot:id-helper --to bot:id-helper --item 7 --type handoff" in sent


def test_orca_takes_no_message_without_a_sender(here):
    """What the real one answers to a job that runs in no chat."""
    (here.config.parent / "m.md").write_text("x")
    here.w.item(7, "Helper")
    args = ["orchestration", "send", "--to", "bot:id-helper", "--item", "7", "--type", "handoff", "--subject", "s", "--body-file", str(here.config.parent / "m.md"), "--retry-request", "r", "--json"]
    for more, code in (([], "no_active_sender_terminal"), (["--from", "bot:id-helper"], None)):
        r = subprocess.run([str(here.w.program), *args, *more], capture_output=True, text=True)
        assert (json.loads(r.stdout).get("error") or {}).get("code") == code


@pytest.mark.parametrize("how, times", [("lost", 1), ("nothing", 0), ("unknown", 0)])
def test_one_that_was_sent_but_not_confirmed_is_looked_up_and_never_sent_blind(here, line, how, times):
    c = line.give()
    here.w.faults(say=how)
    line.run()
    assert here.w.times(c) == times
    assert line.state(c)["status"] == ("delivered" if times else "unsure")
    here.w.faults()
    line.run()
    assert here.w.times(c) == times, "the one who sent it still holds it"
    line.gateway.skew += 360
    line.run()
    assert here.w.times(c) == 1 and line.state(c)["status"] == "delivered"


def test_while_orca_cannot_be_read_nothing_is_sent_and_what_may_be_there_stays_unsure(here, line):
    c = line.give()
    line.run()
    found = here.read()
    here.w.faults(show=[7], say="refuse")
    said = []

    class Gate:
        def ask(self, method, path, body=None, fits=None):
            said.append(body)
            return {}
    for more in ({}, {"unsure": True}):
        Desk(here.orca, Gate(), found, human="sam").carry_out({"id": "c-new", "kind": "note", "record": "7", "lease": "x", "lease_seconds": 300, "expires_at": iso(time.time() + 99), "text": "x", **more}, time.monotonic())
    assert [(b["status"], b.get("reason")) for b in said] == [("waiting", "source_down"), ("unsure", None)] and here.w.times("c-new") == 0
    assert here.w.times(c) == 1


def test_what_orca_cannot_say_yet_stays_unsure_and_is_not_sent(here, line):
    c = line.give()
    here.w.faults(standing="pending")
    line.run()
    assert (line.state(c)["status"], here.w.times(c)) == ("unsure", 0)
    here.w.faults(requests=True)
    line.gateway.skew += 360
    line.run()
    assert (line.state(c)["status"], here.w.times(c)) == ("unsure", 0)


def test_one_that_orca_never_finished_goes_again_as_the_same_request(here, line):
    """Orca stopped in the middle of it and says `pending` for ever. Only the same request again tells what became of it."""
    c = line.give()
    here.w.faults(standing="pending")
    line.run()
    for _ in range(2):
        line.gateway.skew += 360
        line.run()
    assert (line.state(c)["status"], here.w.times(c)) == ("delivered", 1)


def test_one_command_that_breaks_does_not_hold_up_the_others(here, line, monkeypatch):
    class Gate:
        said = []

        def ask(self, method, path, body=None, fits=None):
            if path == "/commands/take":
                good = {"id": "c-good", "kind": "note", "record": "7", "lease": "x", "lease_seconds": 300, "expires_at": iso(time.time() + 99), "text": "x"}
                return {"commands": [{"id": "c-bad", "kind": "note", "record": "7"}, good]}
            self.said.append((path, body["status"]))
            return {}
    Desk(here.orca, Gate(), here.read(), human="sam").carry_out_all()
    assert Gate.said == [("/commands/c-good/report", "delivered")]


def test_what_was_sent_is_still_sent_when_its_item_is_gone(here, line):
    c = line.give()
    here.w.faults(say="lost")
    here.w.change(lambda w: None)
    found = here.read()
    from commands import request_of
    here.w.faults()
    (here.config.parent / "m.md").write_text(f"x [loopboard {c}]")
    here.orca.say(20, bot="id-helper", number="7", file=str(here.config.parent / "m.md"), subject="s", request=request_of(c))
    here.w.change(lambda w: (w["items"].pop("7"), w["events"].pop("7")))
    line.run()
    assert line.state(c)["status"] == "delivered" and found


def test_the_same_request_twice_is_one_message_even_if_nobody_looked(here):
    from commands import request_of
    (here.config.parent / "m.md").write_text("x [loopboard c1]")
    here.w.item(7, "Helper")
    for _ in range(2):
        here.orca.say(20, bot="id-helper", number="7", file=str(here.config.parent / "m.md"), subject="s", request=request_of("c1"))
    assert here.w.times("c1") == 1


def test_orca_refuses_it_and_takes_it_later(here, line):
    c = line.give()
    here.w.faults(say="refuse")
    line.run()
    assert (line.state(c)["status"], here.w.times(c)) == ("waiting", 0)
    here.w.faults()
    line.run()
    assert (line.state(c)["status"], here.w.times(c)) == ("delivered", 1)


@pytest.mark.parametrize("stop_at", ["say", "report"])
def test_a_connector_that_is_killed_halfway_sends_it_once(here, line, stop_at):
    """Killed right after Orca has it, or right before the gateway hears of it: the next run asks Orca and does not send. Also
    when Orca would carry out the same request a second time."""
    here.w.faults(repeats=True)
    c = line.give()
    kill = f"""
import os, sys
sys.path.insert(0, {str(CONNECTOR)!r})
import cli, commands, runpy
real = cli.Orca.say
def say(self, *a, **k):
    real(self, *a, **k)
    os.kill(os.getpid(), 9)
def report(self, c, status, *a, **k):
    os.kill(os.getpid(), 9)
{"cli.Orca.say = say" if stop_at == "say" else "commands.Desk.report = report"}
sys.argv = ["x", "--config", {str(here.config)!r}]
runpy.run_path({str(CONNECTOR / "__main__.py")!r}, run_name="__main__")
"""
    server = serve(line.gateway)
    r = subprocess.run([sys.executable, "-c", kill], env={"LOOPBOARD_ADDRESS": server.url, "LOOPBOARD_KEY": KEY, "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
    server.close()
    assert r.returncode == -9 and here.w.times(c) == 1, r.stderr
    line.gateway.skew += 360
    line.run()
    assert here.w.times(c) == 1 and line.state(c)["status"] == "delivered"


def test_a_done_item_takes_a_message_and_a_canceled_or_missing_one_does_not(here, line):
    here.w.item(9, "Helper", status="canceled", closedAt=int(time.time() * 1000))
    done, canceled, missing = line.give("8", "send_back"), line.give("9"), line.give("99")
    worker = line.give("7/ctx_a")
    line.run()
    assert [line.state(c)["status"] for c in (done, worker, canceled, missing)] == ["delivered", "delivered", "not_sent", "not_sent"]
    assert here.w.times(worker) == 1 and here.w.mail(7)[0].endswith(f"{worker}]")


def test_an_item_of_a_bot_that_cannot_be_read_waits(here, line):
    line.run()
    here.w.faults(bots=["Second"])
    c = line.give("8")
    line.run()
    assert (line.state(c)["status"], here.w.times(c)) == ("waiting", 0)


def test_the_reply_is_the_comment_that_names_the_message(here, line):
    a, b = line.give(), line.give(kind="validate")
    line.run()
    line.run()
    here.w.event(7, text="Half of the other work is done.")
    line.run()
    assert line.state(a)["status"] == line.state(b)["status"] == "delivered", "a comment without the mark may be about something else"
    here.w.event(7, text=f"Checked ({b}): met.")
    here.w.event(7, text=f"Added the test.\n\nIt passes.\n\n[loopboard {a}]")
    line.run()
    assert [(line.state(c)["status"], line.gateway.reported[c].get("reply")) for c in (a, b)] == [("acted", "Added the test.\n\nIt passes."), ("acted", f"Checked ({b}): met.")]
    assert [ln["text"] for ln in here.record("7")["progress"]][0] == "Added the test."


def test_a_reply_without_the_mark_counts_after_half_an_hour(here, line):
    c, v = line.give(), line.give(kind="validate")
    line.run()
    line.run()
    here.w.event(7, text="Added the test.", at=int((time.time() + 1) * 1000))
    here.w.event(7, kind="status", **{"from": "in_progress", "to": "done"})
    line.run()
    assert line.state(c)["status"] == "delivered"
    said = []

    class Gate:
        def ask(self, method, path, body=None, fits=None):
            if method == "GET":
                return {"commands": [{"id": x, "kind": k, "record": "7", "delivered_at": n, "ref": "e0"} for n, x, k in (("1", c, "note"), ("2", v, "validate"))]}
            said.append((path.split("/")[2], body["status"], body.get("reply")))
            return {}
    Desk(here.orca, Gate(), here.read(), human="sam", clock=lambda: time.time() + 1900).collect_replies({})
    assert said == [(c, "acted", "Added the test.")], "a moved item answers no Ask to validate"


def test_an_agent_that_only_moves_the_item_has_acted_on_a_send_back(here, line):
    c, n = line.give(kind="send_back"), None
    line.run()
    here.w.event(7, kind="status", **{"from": "done", "to": "in_progress"})
    line.run()
    assert line.state(c)["status"] == "acted"
    n = line.give()
    line.run()
    here.w.event(7, kind="status", **{"from": "in_progress", "to": "waiting"})
    line.run()
    assert line.state(n)["status"] == "delivered", "a note gets half an hour for its reply"


def test_replies_are_looked_for_only_when_something_happened(here, line):
    line.give()
    line.run()
    line.run()
    n = len(here.w.read()["said"])
    line.run()
    assert not [x for x in here.w.read()["said"][n:] if "item show" in x]


def test_the_mark_is_always_whole():
    assert words({"id": "c1", "kind": "note", "text": "x" * 9000}).endswith("[loopboard c1]")
