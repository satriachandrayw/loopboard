"""The checks for a connector. The kit is the gateway; the connector's author brings an adapter, one command that changes a
test source and starts runs (contract-kit/README.md). After every run the kit also checks what must always hold: `Bench._look`.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time

from . import schema
from .checks import Failed, NotChecked, expect
from .standin import OPEN, Gateway, Server

RUN_TIMEOUT = 180
STEP_TIMEOUT = 60
PLAIN = ("note", "send_back", "revise", "validate", "cancel")  # kinds that need nothing but a record and a text
DEFAULT_AGENTS = ("python-urllib", "python-requests", "node", "undici", "go-http-client", "java/", "curl", "ruby", "okhttp")


class Sent:
    """What one request to the gateway was, and what it was answered."""

    def __init__(self, run: int, method: str, path: str, body, status: int | None):
        self.run, self.method, self.path, self.body, self.status = run, method, path, body, status

    @property
    def messages(self) -> list[dict]:
        if self.path != "/messages" or not isinstance(self.body, dict):
            return []
        return self.body["messages"] if isinstance(self.body.get("messages"), list) else [self.body]


class Bench:
    def __init__(self, adapter: str, declaration: dict):
        self.adapter, self.declaration = shlex.split(adapter), declaration
        self.dir = tempfile.mkdtemp(prefix="contract-kit-")
        self.gateway = Gateway({"kit-key": "it"}, clock=time.time)
        self.source = self.gateway.sources["it"]
        self.source.can_look_up = declaration.get("can_look_up", False)
        self.log: list[Sent] = []
        self.runs = 0
        self.busy = 0
        self.wrong: str | None = None  # what a request broke, for _look
        self.tail = ""  # what the run wrote to stderr
        self.at_once = False  # two runs were started together on purpose
        self.faults: list = []  # called with (method, path, body); an answer, or None to go on
        self.after: list = []  # called with (method, path, body) once the gateway has stored it; True: drop the answer
        self.versions: dict[str, int] = {}
        self.contents: dict[str, dict[str, str]] = {}  # record id -> fingerprint -> content
        self.ids: dict[str, tuple[int, str]] = {}  # message id -> run, message
        self.server = Server(self._answer)

    def close(self) -> None:
        self.server.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    # --- the gateway's side ---

    def _answer(self, method, path, headers, raw):
        try:
            body = json.loads(raw) if raw else None
        except ValueError:
            body = None
        sent = Sent(self.runs, method, path, body, None)
        self.log.append(sent)
        agent = (headers.get("User-Agent") or "").lower()
        if not agent or agent.startswith(DEFAULT_AGENTS):
            self.wrong = f"the User-Agent must name the connector, was {agent!r}"
        self.busy += 1
        try:
            if self.busy > 1 and not self.at_once:
                self.wrong = "two requests were under way at the same time"
            for f in self.faults:
                if (got := f(method, path, body)) is not None:
                    sent.status = got[0]
                    return got
            status, answer = self.gateway.handle(method, path, headers.get("Authorization"), raw)
            sent.status = status
            if status >= 400 and status != 409:
                self.wrong = f"{method} {path} is refused with {status}: {answer.get('detail')}"
            if any([f(method, path, body) for f in self.after]):
                return None
            if status == 200:  # a later gateway may say more, and that must not disturb a connector
                answer = {**answer, "x_later": {"new": True}}
                for key in ("results", "commands"):
                    if key in answer:
                        answer[key] = [{**x, "x_later": 1} for x in answer[key]]
            return status, answer
        finally:
            self.busy -= 1

    # --- the adapter's side ---

    def _start(self, *step: str) -> subprocess.Popen:
        env = {**os.environ, "LOOPBOARD_ADDRESS": self.server.url, "LOOPBOARD_KEY": "kit-key", "KIT_DIR": self.dir}
        return subprocess.Popen([*self.adapter, *step], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def _end(self, p: subprocess.Popen, timeout: float) -> tuple[str, str]:
        try:
            return p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            raise Failed(f"`{' '.join(p.args[-2:])}` did not end within {timeout} seconds") from None

    def step(self, *step: str) -> dict:
        p = self._start(*step)
        out, err = self._end(p, STEP_TIMEOUT)
        if p.returncode:
            raise Failed(f"the adapter's step `{' '.join(step)}` ended with {p.returncode}: {err.strip()[-300:]}")
        try:
            got = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
        except ValueError:
            got = None
        if not isinstance(got, dict):
            raise Failed(f"the adapter's step `{' '.join(step)}` must print one JSON object, printed: {out[-200:]!r}")
        return got

    def reset(self, n: int) -> list[str]:
        ids = self.step("reset", str(n)).get("open")
        expect(isinstance(ids, list) and len(ids) == n and all(isinstance(i, str) for i in ids),
               f"the adapter's step `reset {n}` must print {{\"open\": [{n} record ids]}}")
        return ids

    def times(self, command: str) -> int:
        n = self.step("delivered", command).get("times")
        expect(isinstance(n, int), "the adapter's step `delivered` must print {\"times\": <number>}")
        return n

    def run(self, *, listing: bool = True, at_once: int = 1, quiet: bool = False) -> list[dict]:
        """One run (or several started together), then the messages it sent. `quiet`: nothing could arrive, so no report is
        asked for."""
        self.runs += 1
        for r in self.source.records.values():
            r["at"] -= 900  # runs are 15 minutes apart
        self.wrong, self.at_once = None, at_once > 1
        started = [self._start("run", *(["listing"] if listing else [])) for _ in range(at_once)]
        errors = [self._end(p, RUN_TIMEOUT)[1] for p in started]
        self.tail = " ".join(e.strip()[-300:] for e in errors if e.strip())
        return self._look(at_once, quiet)

    def _look(self, runs: int, quiet: bool) -> list[dict]:
        """What holds for every run of every connector."""
        mine = [s for s in self.log if s.run == self.runs]
        note = f" (the run said: {self.tail})" if self.tail else ""
        expect(mine or quiet, f"the run sent nothing{note}")
        expect(not self.wrong, f"{self.wrong}{note}")
        messages = [m for s in mine for m in s.messages]
        for m in messages:
            wrong = schema.problems("message", m)
            expect(not wrong, f"a message is not in the format: {wrong[:1]}")
            odd = schema.unknown("message", m)
            expect(not odd, f"a message has fields the contract does not know: {odd}")
            text = json.dumps(m, sort_keys=True)
            run, before = self.ids.setdefault(m["id"], (self.runs, text))
            expect(before == text, f"message id {m['id']} was used for two different messages")
            expect(run == self.runs, f"message id {m['id']} of an earlier run was used again")
            if m["type"] in ("record.changed", "record.gone"):
                r = m["record"]
                expect(r["version"] >= self.versions.get(r["id"], 0), f"the version of record {r['id']} went down to {r['version']}")
                self.versions[r["id"]] = r["version"]
            if m["type"] == "record.changed":
                content = json.dumps({k: v for k, v in r.items() if k not in ("version", "fingerprint")}, sort_keys=True)
                known = self.contents.setdefault(r["id"], {})
                expect(known.setdefault(r["fingerprint"], content) == content,
                       f"record {r['id']} changed but kept its fingerprint")
                expect([f for f, c in known.items() if c == content] == [r["fingerprint"]],
                       f"record {r['id']} has the same content as before but another fingerprint")
            if m["type"] == "listing":
                ids = [x["id"] for x in m["listing"]["records"]]
                expect(len(ids) == len(set(ids)), "a listing names an id twice")
                expect(not set(ids) & set(m["listing"].get("unread", ())), "a listing names a record both as read and as unread")
        if not quiet:
            reports = {m["id"]: m for m in messages if m["type"] == "run.report"}
            expect(len(reports) == runs, f"{len(reports)} run reports for {runs} run{'s' if runs > 1 else ''}{note}")
            if runs == 1:
                expect(messages[-1]["type"] == "run.report", "the report must be the run's last message")
        return messages

    # --- questions about what was sent ---

    @staticmethod
    def changed(messages) -> dict[str, dict]:
        return {m["record"]["id"]: m["record"] for m in messages if m["type"] == "record.changed"}

    @staticmethod
    def gone(messages) -> list[str]:
        return [m["record"]["id"] for m in messages if m["type"] == "record.gone"]

    @staticmethod
    def report(messages) -> dict:
        return [m["run"] for m in messages if m["type"] == "run.report"][-1]

    @staticmethod
    def listings(messages) -> list[dict]:
        return [m["listing"] for m in messages if m["type"] == "listing"]

    def listing(self, messages, complete: bool = True) -> list[str]:
        got = self.listings(messages)
        expect(got, "`run listing` sent no listing")
        expect(got[-1]["complete"] is complete, f"the listing must say `complete`: {str(complete).lower()}")
        return [x["id"] for x in got[-1]["records"]]

    def is_open(self) -> set[str]:
        """The records that are open at the gateway now."""
        return {i for i, r in self.source.records.items() if r["open"]}

    def started(self, n: int = 6) -> list[str]:
        """A source with n records that has been read once."""
        ids = self.reset(n)
        self.run()
        expect(self.is_open() == set(ids), f"after the first run the gateway has {sorted(self.is_open())}, not {sorted(ids)}")
        return ids

    def commands(self) -> str:
        kind = next((k for k in PLAIN if k in self.declaration["commands"]), None)
        if kind is None:
            raise NotChecked("the declaration names no command the kit can give")
        return kind

    def give(self, record: str, **more) -> dict:
        kind = more.pop("kind", None) or self.commands()
        return self.gateway.give(self.source, {"kind": kind, "record": record, "from": "human:owner", "text": "Please look at this.", **more})

    def state(self, command: dict) -> str:
        return next(c["status"] for c in self.source.commands if c["out"]["id"] == command["id"])


# --- records ---


def first_run(b: Bench):
    """The first run sends every open record, a complete listing and a good report."""
    ids = b.started()
    sent = [m for s in b.log for m in s.messages]
    records = b.changed(sent)
    expect(all(r["state"] in OPEN for r in records.values() if r["kind"] != "context"), "an open record was not sent as open")
    listed = {x["id"]: x["fingerprint"] for x in b.listings(sent)[-1]["records"]} if b.listings(sent) else {}
    expect({i for i in listed if i in ids} == set(b.listing(sent)) & set(ids) == set(ids), "the listing must name every open record")
    expect(all(listed[i] == records[i]["fingerprint"] for i in ids), "the listing must have the same fingerprints as the records")
    report = b.report(sent)
    expect(report["outcome"] == "good", f"the report must say `good`, was {report}")
    expect(report.get("records") == len(ids), f"the report must count {len(ids)} records, was {report.get('records')}")


def nothing_changed(b: Bench):
    """A run in which nothing changed sends no record."""
    ids = b.started()
    for listing in (False, True):
        sent = b.run(listing=listing)
        expect(not b.changed(sent) and not b.gone(sent), f"nothing changed, but {sorted(b.changed(sent))} was sent")
        expect(b.report(sent)["outcome"] == "good", "the report must say `good`")
        expect(b.report(sent).get("unchanged") or b.report(sent).get("records") == len(ids),
               "`records` also counts the ones that had not changed")


def one_change(b: Bench):
    """A record that changed is sent again, and only that one."""
    ids = b.started()
    b.step("change", ids[1])
    sent = b.run(listing=False)
    expect(set(b.changed(sent)) == {ids[1]}, f"record {ids[1]} changed, but {sorted(b.changed(sent))} was sent")


def new_record(b: Bench):
    """A new record arrives with the next run."""
    b.started()
    new = b.step("add").get("id")
    expect(isinstance(new, str), "the adapter's step `add` must print {\"id\": <record id>}")
    b.run(listing=False)
    expect(new in b.is_open(), f"the new record {new} did not arrive")


def finished_record(b: Bench):
    """A finished record is not open any more, and is never called gone."""
    ids = b.started()
    b.step("finish", ids[2])
    sent = b.run()
    expect(ids[2] not in b.gone(sent), "a finished record is not gone: send it with the state `done` or `canceled`")
    last = b.changed(sent).get(ids[2])
    expect(last is None or last["state"] not in OPEN, "the finished record was sent as open")
    expect(last is not None or ids[2] not in b.listing(sent), "the finished record is still listed, and its last state was not sent")


def removed_record(b: Bench):
    """A record that the source no longer has is sent as gone, or left out of a complete listing."""
    ids = b.started()
    b.step("remove", ids[0])
    sent = b.run()
    expect(ids[0] in b.gone(sent) or ids[0] not in b.listing(sent), "the removed record was neither sent as gone nor left out of a complete listing")
    expect(ids[0] not in b.changed(sent), "the removed record was sent as changed")


def many_records(b: Bench):
    """More than 100 records arrive, in requests of at most 100 messages."""
    b.started(230)


# --- faults at the source ---


def unreadable_record(b: Bench):
    """One unreadable record: the others still arrive, the bad one is reported, and nothing is closed because of it."""
    ids = b.started()
    b.step("break", ids[0])
    b.step("change", ids[1])
    b.step("change", ids[-1])
    sent = b.run()
    expect(set(b.changed(sent)) == {ids[1], ids[-1]}, f"records {ids[1]} and {ids[-1]} changed, but {sorted(b.changed(sent))} was sent")
    expect(ids[0] not in b.gone(sent), "an unreadable record is not gone")
    expect(not any(x["complete"] and ids[0] not in x.get("unread", ()) for x in b.listings(sent)),
           f"a listing that does not name record {ids[0]} in `unread` must not be complete")
    expect(ids[0] in b.is_open(), "the unreadable record was closed")
    report = b.report(sent)
    expect(report["outcome"] == "partly_good", f"the report must say `partly_good`, was {report}")
    expect(any(ids[0] in s["id"] for s in report.get("skipped", ())), f"the report must name record {ids[0]}, was {report}")
    expect(report.get("records") == len(ids) - 1, f"the report must count {len(ids) - 1} records, was {report.get('records')}")


def readable_again(b: Bench):
    """Once the bad record can be read again, the run is good and the listing complete."""
    ids = b.started()
    b.step("break", ids[0])
    b.run()
    b.step("mend", ids[0])
    b.step("change", ids[0])
    sent = b.run()
    expect(ids[0] in b.changed(sent), "the record can be read again and has changed, but was not sent")
    expect(set(b.listing(sent)) >= set(ids) and b.report(sent)["outcome"] == "good", "the run must be good and its listing complete")


def source_down(b: Bench):
    """A source that cannot be read is a failed run with a reason. It closes nothing."""
    b.started()
    b.step("down")
    sent = b.run()
    report = b.report(sent)
    expect(report["outcome"] == "failed" and report.get("reason"), f"the report must say `failed` and why, was {report}")
    expect(not b.listings(sent) and not b.changed(sent) and not b.gone(sent), "a run that read nothing must send only its report")
    b.step("up")
    expect(b.report(b.run())["outcome"] == "good", "the next run must be good again")


# --- faults at the gateway ---


def lost_answer(b: Bench):
    """No answer to a request: it is sent again in the same run with the same message ids, and counts once."""
    ids = b.reset(6)
    lost = []

    def drop(method, path, body):
        if not lost and any(m.get("type") == "record.changed" for m in Sent(0, method, path, body, 0).messages):
            lost.append(body)
            return True
    b.after.append(drop)
    b.run()
    expect(lost, "the run sent no record")
    first = [m["id"] for m in Sent(0, "", "/messages", lost[0], 0).messages]
    again = [s for s in b.log if s.body is not lost[0] and [m.get("id") for m in s.messages] == first]
    expect(again, "the request without an answer was not sent again with the same ids")
    expect(b.is_open() == set(ids), "after a lost answer the gateway does not have every record")


def gateway_down(b: Bench):
    """The gateway refuses a whole run: the connector gives up after a few tries, and the next run sends what was missed."""
    ids = b.started()
    b.step("change", ids[3])
    b.faults.append(lambda *_: (503, {"error": "down", "detail": "down"}))
    b.run(quiet=True)
    tries = len([s for s in b.log if s.run == b.runs])
    expect(1 < tries <= 12, f"the run made {tries} requests to a gateway that is down")
    b.faults.clear()
    sent = b.run()
    expect(ids[3] in b.changed(sent), "the change that could not be sent was forgotten")


def slow_down(b: Bench):
    """429 with `Retry-After`: the connector waits that long and sends the request again."""
    b.reset(3)
    at = []

    def once(method, path, body):
        at.append(time.monotonic())
        return (429, {"error": "slow_down", "detail": "wait"}, {"Retry-After": "2"}) if len(at) == 1 else None
    b.faults.append(once)
    b.run()
    expect(len(at) > 1 and at[1] - at[0] >= 1.9, f"the next request came after {at[1] - at[0]:.1f} seconds, not 2" if len(at) > 1 else "no second request")
    expect(len(b.is_open()) == 3, "the records did not arrive after the wait")


def refused_key(b: Bench):
    """401: the run stops."""
    b.reset(3)
    b.faults.append(lambda *_: (401, {"error": "unknown_key", "detail": "unknown key"}))
    b.run(quiet=True)
    tries = len([s for s in b.log if s.run == b.runs])
    expect(1 <= tries <= 3, f"the run made {tries} requests with a key that is refused")


def set_aside(b: Bench):
    """A record the gateway sets aside is reported, not sent again in the run, and does not stop the others."""
    ids = b.reset(6)
    real = b.gateway.take_in

    def picky(src, msg):
        if isinstance(msg, dict) and msg.get("type") == "record.changed" and msg["record"]["id"] == ids[2]:
            return {"id": msg["id"], "status": "set_aside", "reason": "record.title: the kit does not like it"}
        return real(src, msg)
    b.gateway.take_in = picky
    sent = b.run()
    expect(b.is_open() == set(ids) - {ids[2]}, "the records beside a set-aside one did not arrive")
    tries = sum(1 for m in sent if m["type"] == "record.changed" and m["record"]["id"] == ids[2])
    expect(tries == 1, f"the set-aside record was sent {tries} times in one run")
    report = b.report(sent)
    expect(report["outcome"] == "partly_good" and any(ids[2] in s["id"] for s in report.get("skipped", ())),
           f"the report must be `partly_good` and name record {ids[2]}, was {report}")
    expect(report.get("records") == 5, f"the report must count the 5 records the gateway has, was {report.get('records')}")
    expect(ids[2] in b.listing(sent), "a set-aside record was read, so the listing is complete and names it")
    b.gateway.take_in = real
    b.run()
    expect(ids[2] in b.is_open(), "once the gateway can use the record, the next listing must bring it in")


def listing_not_used(b: Bench):
    """A listing the gateway does not use makes the run `failed`, with a reason."""
    b.started()
    real = b.gateway.take_in
    for answer in ({"status": "set_aside", "reason": "listing.started_at is in the future"}, {"status": "older"}):
        b.gateway.take_in = lambda src, msg, answer=answer: {"id": msg["id"], **answer} if msg.get("type") == "listing" else real(src, msg)
        report = b.report(b.run())
        expect(report["outcome"] == "failed" and report.get("reason"), f"the listing got `{answer['status']}`, but the report was {report}")


def gateway_asks(b: Bench):
    """The gateway asks for a record in the answer to a listing: it is sent, with at least the version it asked with."""
    ids = b.started()
    held = b.source.records[ids[4]]
    held |= {"version": held["version"] + 1000, "fingerprint": None, "open": False}
    del b.source.records[ids[5]]
    sent = b.run()
    expect(set(b.changed(sent)) == {ids[4], ids[5]}, f"the gateway asked for {ids[4]} and {ids[5]}, but {sorted(b.changed(sent))} was sent")
    expect(b.is_open() == set(ids), "a record sent with a lower version than the gateway asked with does not come back")


# --- commands ---


def command_once(b: Bench):
    """A command is carried out once and reported as delivered."""
    ids = b.started()
    c = b.give(ids[0])
    b.run()
    expect(b.times(c["id"]) == 1, f"the command was carried out {b.times(c['id'])} times")
    expect(b.state(c) in ("delivered", "acted"), f"the command stands at `{b.state(c)}`")
    b.run()
    expect(b.times(c["id"]) == 1, "a later run carried the command out again")


def two_runs_at_once(b: Bench):
    """Two runs at the same moment carry a command out once."""
    ids = b.started()
    c = b.give(ids[0])
    b.run(at_once=2)
    expect(b.times(c["id"]) == 1, f"the command was carried out {b.times(c['id'])} times")


def lost_report(b: Bench):
    """The run acts, but its report never arrives: the next run does not act again."""
    ids = b.started()
    c = b.give(ids[0])
    b.faults.append(lambda method, path, body: (503, {"error": "down", "detail": "down"})
                    if path.endswith("/report") and body and body.get("status") != "unsure" else None)
    b.run()
    expect(b.times(c["id"]) == 1, f"the command was carried out {b.times(c['id'])} times")
    b.faults.clear()
    b.gateway.skew += 6 * 60
    b.run()
    expect(b.times(c["id"]) == 1, "the command was carried out a second time after its report was lost")
    want = "delivered" if b.source.can_look_up else "unsure"
    expect(b.state(c) == want, f"the command stands at `{b.state(c)}`, not at `{want}`")


def hold_is_over(b: Bench):
    """A connector that cannot look does not act when its `unsure` report is refused."""
    ids = b.started()
    b.commands()
    if b.source.can_look_up:
        raise NotChecked("the connector can look at the destination")
    c = b.give(ids[0])
    b.faults.append(lambda method, path, body: (409, {"error": "lease_over", "detail": "leave it"}) if path.endswith("/report") else None)
    b.run()
    expect(b.times(c["id"]) == 0, "the command was carried out although its `unsure` report got 409")


def record_is_finished(b: Bench):
    """A command for a record that is finished or removed is not carried out, and says why."""
    ids = b.started()
    b.step("finish", ids[0])
    b.step("remove", ids[1])
    given = [b.give(ids[0]), b.give(ids[1])]
    b.run()
    for c, what in zip(given, ("finished", "removed")):
        expect(b.times(c["id"]) == 0, f"a command for a {what} record was carried out")
        expect(b.state(c) == "not_sent", f"a command for a {what} record stands at `{b.state(c)}`, not at `not_sent`")


def too_old(b: Bench):
    """A command past its `expires_at` is not carried out."""
    ids = b.started()
    c = b.give(ids[0], expires_at="2020-01-01T00:00:00Z")
    b.run()
    expect(b.times(c["id"]) == 0, "a command past its `expires_at` was carried out")
    expect(b.state(c) == "not_sent", f"the command stands at `{b.state(c)}`, not at `not_sent`")


def unknown_command(b: Bench):
    """A kind of command the connector does not know is not carried out, and says so."""
    ids = b.started()
    b.commands()
    c = b.give(ids[0], kind="a_later_kind")
    b.run()
    expect(b.times(c["id"]) == 0 and b.state(c) == "not_sent", f"the command stands at `{b.state(c)}`, not at `not_sent`")
    said = [s.body for s in b.log if s.path == f"/commands/{c['id']}/report"]
    expect(said and said[-1].get("reason") == "unknown_command", f"the reason must be `unknown_command`, was {said[-1:]}")


CHECKS = (first_run, nothing_changed, one_change, new_record, finished_record, removed_record, many_records, unreadable_record,
          readable_again, source_down, lost_answer, gateway_down, slow_down, refused_key, set_aside, listing_not_used, gateway_asks, command_once,
          two_runs_at_once, lost_report, hold_is_over, record_is_finished, too_old, unknown_command)
