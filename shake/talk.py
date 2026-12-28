"""Messages: what the owner sends from a task goes out once, and the agent's reply comes back once, on the right task. The
real delivery scripts carry them; Orca, Paperclip, Telegram and the agents are stand-ins on this computer.

The Paperclip script is in this repository. The one for the other agents belongs to the agent host and is not: `SHAKE_DELIVERY`
names a copy of its folder. Without it only the Paperclip side runs, and the summary says so."""
import contextlib
import io
import json
import logging
import os
import random
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

import stage
from loopboard_connectors import paperclip_cards, paperclip_notes
from syncing import WORDS, fault, set_up
from world import Killed, World, card_id, iso

fake_paperclip = stage._module("shake_fake_paperclip", stage.ROOT / "connectors" / "tests" / "fake_paperclip.py")
DELIVERY = os.environ.get("SHAKE_DELIVERY")
PAPER = "http://paperclip.invalid"  # no such place: every call to it is answered by the stand-in
URL = "https://paperclip.example.test/issues/{identifier}"
ORCA_MODES = ("ok", "down", "slow", "lost", "refuse")
MERGE = {"version": 1, "prompt": "Did you merge it?", "acceptLabel": "Yes, merged", "rejectLabel": "Not yet"}
WHERE = ("item 1", "item 2", "card", "nobody", "issue 1", "issue 2")


def make(seed: int, plain: bool = False) -> list[dict]:
    r, steps, sent = random.Random(seed), [], 0

    def add(do, **kw):
        steps.append({"do": do, "dt": r.choice([0, 5, 60, 60, 700]), **kw})
    for _ in range(r.randint(3, 14)):
        x = r.random()
        if x < .35 or not sent:
            where = r.choice(WHERE if DELIVERY else WHERE[4:])
            kind = "comment" if where in ("nobody", "issue 1", "issue 2") else r.choice(["comment", "comment", "validate"])
            add("answer") if where == "issue 2" and r.random() < .5 else add("send", where=where, kind=kind, text=f"{r.choice(WORDS).capitalize()} please.")
            sent += 1
        elif x < .8:
            which = r.choice(["queue", "paper"] if DELIVERY else ["paper"])
            what = r.choice([None, None, "down", "deaf", "killed", "refused", "other"])
            add("deliver", which=which, fault=what, at=r.randint(0, 6), orca=r.choice(ORCA_MODES) if what == "other" and which == "queue" else "ok")
        else:
            add("agent", m=r.randint(0, 6), how=r.choice(["reply", "reply", "twice", "dies"]))
    return steps


class Room:
    """The stand-ins, and the delivery scripts run against them."""

    def __init__(self, where: Path, b: stage.Stage):
        self.dir, self.b, self.w = where, b, World(where, b)
        self.paper = fake_paperclip.Fake(lambda: self.b.now)
        self.turns: list[dict] = []  # what reached an agent: {place, text, reply}
        self.messages: list[dict] = []  # what the owner sent: {id, key, where, text}
        self.dead: set[int] = set()
        w = self.w
        for n in (1, 2):
            w.orca_new(n, title=f"{WORDS[n].capitalize()} work", status="in_progress", links=[["pr", f"acme/app#{10 + n}"]])
            self.paper.add(n)
        w.card_new(1, title="[DEMO-E1] Kettle work", status="running")
        self.card = self.paper.ask(2, 2, payload=MERGE)
        w.sync("orca:helper"), w.sync("kanban")
        items = []
        for n in (1, 2):
            url = URL.replace("{identifier}", f"OPS-{n}")
            pending, _ = paperclip_cards.of_issue(json.loads(json.dumps(self.paper.cards.get(fake_paperclip.iid(n), []))), url=url, known=[], human="owner",
                                                  users=["u1"], names={"a1": "Builder"}, answers=True)
            items.append({"external_id": f"OPS-{n}", "title": f"Issue {n}", "status_category": "in_progress", "raw_status": "in_progress", "epic_key": "DEMO-E1",
                          "owner": "agent:builder", "waiting_on": "agent:builder", "url": url, "last_activity_at": iso(b.now), "cards": pending})
        b.call("POST", "/api/ingest", {"source": "paperclip", "items": items}, "paperclip")
        key = {f"{r['source']} {r['external_id']}": r["key"] for r in
               b.rows("select i.source, i.external_id, t.key from items i join tasks t on t.id = i.task_id")}
        self.key = {"item 1": key["orca helper#1"], "item 2": key["orca helper#2"], "card": key[f"kanban {card_id(1)}"], "nobody": "DEMO-3",
                    "issue 1": key["paperclip OPS-1"], "issue 2": key["paperclip OPS-2"]}
        (where / "notes.toml").write_text(
            f'[loopboard]\nurl = "{stage.BASE}"\ntoken_env = "T"\n[paperclip_notes]\nenabled = true\nanswers = true\nurl = "{PAPER}"\nread_key_env = "R"\n'
            f'post_key_env = "P"\nissue_url = "{URL}"\ncompanies = ["{fake_paperclip.C}"]\nhuman_users = ["u1"]\n'.replace("http://paperclip.invalid", "https://paperclip.invalid"))
        if DELIVERY:
            self._hermes()

    def _hermes(self):
        cos = delivery()
        self.ledger = cos["ledger"].Ledger(self.dir / "ledger.sqlite", clock=lambda: self.b.now)
        chats = [("chat-1", "One"), ("chat-2", "Two"), ("chat-op", "Loopboard: operator")]
        self.orca = cos["fake_orca"].FakeOrca(chats=chats, items=[x["raw"] for x in self.w.items.values()],
                                              hits=[{"structuredSession": {"sessionId": "chat-2"}, "sessionId": "local-2"}])
        with contextlib.closing(sqlite3.connect(self.dir / "cards.db")) as db:
            db.executescript("create table tasks(id text, title text, status text, created_at integer); create table task_events(id integer primary key, "
                             "task_id text, kind text, payload text, created_at integer); create table kanban_notify_subs(task_id text, platform text, "
                             "chat_id text, thread_id text, created_at integer);")
            db.execute("insert into tasks values (?, 'Kettle work', 'running', ?)", (card_id(1), self.b.now))
            db.commit()

    def close(self):
        self.w.close()
        if DELIVERY:
            self.ledger.close()

    # --- the owner

    def send(self, where, kind, text, **_):
        words = f"{text} ({len(self.messages) + 1})"  # each one can be told from the others
        status, out = self.b.send("POST", f"{stage.BASE}/api/tasks/{self.key[where]}/messages", {"kind": kind, "text": words}, "ui")
        if status == 201:
            self.messages.append({"id": out["id"], "where": where, "text": words, "kind": kind})
        return status

    def answer(self, **_):
        code = f"pc:{self.card['id'][:8]}"
        one = self.b.call("GET", f"/api/decisions/{code}")
        status, _ = self.b.send("POST", f"{stage.BASE}/api/decisions/{code}/card-answer", {"action": "accept", "expected_seq": one["seq"]}, "ui")
        if status == 200:
            [m, *_] = self.b.call("GET", f"/api/tasks/{self.key['issue 2']}/messages")["messages"]
            self.messages.append({"id": m["id"], "where": "issue 2", "text": None, "kind": "answer"})

    # --- the delivery scripts, with what may go wrong at call `at`:
    # down: no call to the board gets through from there on; deaf: the board took it, its answer got lost; killed: the script dies
    # right after that call; refused: the agent's side refuses; other: Orca behaves as `orca` says, or Paperclip loses its answer

    def deliver(self, which, fault=None, at=0, orca="ok", **_):
        n = [0]

        def trouble(call, lost, board):
            k, n[0] = n[0], n[0] + 1
            if fault == "down" and board and k >= at:
                return lost()
            out = call()
            if fault == "killed" and k == at:
                raise Killed
            return lost() if fault == "deaf" and board and k == at else out
        with contextlib.suppress(Killed), contextlib.redirect_stdout(io.StringIO()):
            self._paper(trouble, fault) if which == "paper" else self._queue(trouble, fault, orca) if DELIVERY else None

    def _paper(self, trouble, fault):
        self.paper.down, self.paper.lose_answer = fault == "refused", fault == "other"

        def send(method, url, headers, body=None):
            if url.startswith(stage.BASE):
                return trouble(lambda: self.b.send(method, url, body, "run-paperclip"), lambda: (0, None), True)
            path, _, query = url.removeprefix("https://paperclip.invalid").partition("?")
            q = dict(x.split("=", 1) for x in query.split("&") if x)
            return trouble(lambda: self.paper.answer(headers["Authorization"].removeprefix("Bearer "), method, path, q, body), None, False)
        try:
            paperclip_notes.main(["--config", str(self.dir / "notes.toml")], env={"T": "x", "R": fake_paperclip.READ, "P": fake_paperclip.POST}, send=send,
                                 clock=lambda: self.b.now, sleep=lambda s: None)
        finally:
            self.paper.down = self.paper.lose_answer = False

    def _queue(self, trouble, fault, mode):
        cos = delivery()
        self.orca.mode = mode

        def transport(method, url, token, body):
            def lost():
                raise cos["runner_queue"].QueueError("no answer")

            def call():
                status, out = self.b.send(method, url, body, f"run-{token}")
                if status >= 400:
                    raise cos["runner_queue"].QueueError(f"{status}")
                return out
            return trouble(call, lost, True)

        def run(argv):
            before = len(self.orca.messages)
            try:
                return trouble(lambda: self.orca(argv), None, False)
            finally:
                for m in self.orca.messages[before:]:
                    self.turns.append({"place": m["to"], "text": f"{m['subject']}\n{m['body']}", "reply": None})

        def inject(session, text):
            if fault == "refused":
                return False
            self.turns.append({"place": session, "text": text, "reply": None})
            return True
        pinot = cos["pinot_route"].PinotRoute(self.ledger, cos["orca_answer"].OrcaSender(run=run, cli="orca", bot="Pinot"), ["bump"])
        try:
            cos["runner_queue"].run_pass(self.ledger, inject, cos["runner_queue"].Readers(self.dir / "cards.db", run=run, orca_cli="orca"),
                                         env={"LOOPBOARD_URL": stage.BASE, "LOOPBOARD_RUNNER_ORCA_TOKEN": "orca", "LOOPBOARD_RUNNER_HERMES_TOKEN": "hermes"},
                                         transport=transport, now=self.b.now, bump_thread="61000", pinot=pinot)
        finally:
            self.orca.mode = "ok"

    # --- the agents

    def got(self, m) -> list:
        """Every turn or comment that carries this message."""
        if m["kind"] == "answer":
            return [p for p in self.paper.presses if p[0] == self.card["id"]]
        if m["where"].startswith("issue"):
            return [c for c in self.paper.comments.get(fake_paperclip.iid(int(m["where"][-1])), []) if c["clientRequestId"] and m["text"] in c["body"]]
        return [t for t in self.turns if m["text"] in t["text"]]

    def agent(self, m=0, how="reply", **_):
        if not self.messages:
            return
        k = m % len(self.messages)
        m = self.messages[k]
        turns = self.got(m)
        if how == "dies":
            self.dead.add(m["id"])
        if not turns or m["id"] in self.dead or m["kind"] == "answer":
            return
        for go in range(2 if how == "twice" else 1):
            said = f"Reply {go + 1} to message {k + 1}."
            if m["where"].startswith("issue"):
                if go or not any(said == c["body"] for c in self.paper.comments[fake_paperclip.iid(int(m["where"][-1]))]):
                    self.paper.say(int(m["where"][-1]), said)
                continue
            mid = re.findall(r"cos\.runner_reply (\d+)", turns[0]["text"])
            code = delivery()["runner_reply"].main([mid[-1] if mid else str(m["id"]), "--kanban-db", "/nonexistent", "--ledger", str(self.dir / "ledger.sqlite")],
                                                   stdin=io.StringIO(said), stdout=io.StringIO(), stderr=io.StringIO(), ledger=self.ledger)
            if code == 0:
                turns[0]["reply"] = said

    # --- the end

    def judge(self) -> list[dict]:
        out = []
        shown = {m["id"]: (key, m) for key in dict.fromkeys(self.key.values()) for m in self.b.call("GET", f"/api/tasks/{key}/messages")["messages"]}
        for k, m in enumerate(self.messages, 1):
            me, times = f"message {k} ({m['kind']} on {m['where']})", len(self.got(m))
            key, now = shown.get(m["id"], (None, None))
            if now is None or key != self.key[m["where"]]:
                out.append(fault("message.place", me, key, self.key[m["where"]]))
                continue
            if now["state"] == "not_sent":
                if times:
                    out.append(fault("message.said_not_sent", me, now["not_sent_reason"], f"it reached the agent {times} times"))
                elif not now["not_sent_reason"]:
                    out.append(fault("message.no_reason", me, None, "why it was not sent"))
                continue
            if times != 1:
                out.append(fault("message.lost" if not times else "message.doubled", me, f"reached the agent {times} times, the board says {now['state']}", "once"))
                continue
            if now["state"] == "queued":
                out.append(fault("message.state", me, "queued", "delivered: the agent has it"))
            rows = self.b.rows("select kind, count(*) as n from events where subject_type = 'task' and kind like 'task.message_%' and "
                               "json_extract(payload, '$.message') = ? group by kind", m["id"])
            if more := {r["kind"]: r["n"] for r in rows if r["n"] > 1}:
                out.append(fault("message.activity", me, more, "each step once"))
            if m["kind"] == "answer" or m["id"] in self.dead:
                continue
            if m["where"].startswith("issue"):
                said = [c["body"] for c in self.paper.comments[fake_paperclip.iid(int(m["where"][-1]))] if c["authorType"] == "agent"]
                if now["state"] != "acted" or now["reply"] not in said:
                    out.append(fault("reply.lost", me, [now["state"], now["reply"]], said))
            else:
                said = self.got(m)[0]["reply"]
                if now["state"] != "acted" or said and now["reply"] != said:
                    out.append(fault("reply.lost", me, [now["state"], now["reply"]], said))
        return out


def delivery() -> dict:
    """The agent host's own delivery code, from the copy. Its ways out of this computer are closed first."""
    if not hasattr(delivery, "mods"):
        import importlib
        sys.dont_write_bytecode = True
        sys.path.insert(0, DELIVERY)
        logging.getLogger("cos").setLevel(logging.CRITICAL)
        delivery.mods = {n: importlib.import_module(f"cos.{n}") for n in ("ledger", "runner_queue", "runner_reply", "pinot_route", "orca_answer")}

        def closed(*a, **k):
            raise SystemExit("refused: the delivery script tried to reach a real tool or address")
        for mod, name in (("runner_queue", "run_cli"), ("runner_queue", "_request"), ("orca_answer", "run_cli")):
            getattr(delivery.mods[mod], name)  # it must exist, or it is not closed
            setattr(delivery.mods[mod], name, closed)
        delivery.mods["fake_orca"] = stage._module("shake_fake_orca", Path(DELIVERY) / "tests" / "fake_orca.py")
    return delivery.mods


def run(b: stage.Stage, steps: list[dict]) -> tuple[list[dict], dict[str, int]]:
    set_up(b)
    with tempfile.TemporaryDirectory(prefix="lb-shake-") as d:
        room = Room(Path(d), b)
        try:
            for s in steps:
                b.advance(s.get("dt", 0))
                getattr(room, s["do"])(**{k: v for k, v in s.items() if k not in ("do", "dt")})
            for _ in range(8):  # quiet: runs that all go well, past every wait for another try
                b.advance(700)
                for which in ("queue", "paper"):
                    room.deliver(which)
            for n in range(len(room.messages)):  # who has not replied and is alive does so now
                m = room.messages[n]
                if m["kind"] != "answer" and m["id"] not in room.dead and not any(t.get("reply") for t in room.got(m)):
                    b.advance(5)
                    room.agent(n)
            for _ in range(3):
                b.advance(700)
                for which in ("queue", "paper"):
                    room.deliver(which)
            return room.judge(), {}
        finally:
            room.close()
