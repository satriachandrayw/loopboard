"""The checks for a gateway. The kit plays two connectors, `main` and `other`, over HTTP.

What a gateway stored cannot be seen from outside, but the answer to a listing shows it: `send` names every record the
gateway does not have in the listed form. So most checks end with `holds` or `lacks`, which send an incomplete listing.
"""
from __future__ import annotations

import http.client
import json
import secrets
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import schema
from .checks import NotChecked, expect
from .standin import epoch, iso

AGENT = "loopboard-contract-kit/0.1"
MINUTE, HOUR = 60, 3600


def call(method: str, url: str, key: str | None, body=None, raw: bytes | None = None) -> tuple[int, object]:
    """(status, JSON or None). Status 0: no answer."""
    data = raw if raw is not None else None if body is None else json.dumps(body).encode()
    headers = {"User-Agent": AGENT, **({"Content-Type": "application/json"} if data is not None else {}),
               **({"Authorization": f"Bearer {key}"} if key else {})}
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            status, got = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, got = e.code, e.read()
    except (OSError, http.client.HTTPException):
        return 0, None
    try:
        return status, json.loads(got)
    except ValueError:
        return status, None


class Peer:
    """One connector, as the gateway sees it."""

    def __init__(self, kit: "Kit", key: str):
        self.kit, self.key = kit, key

    def ask(self, method: str, path: str, body=None, raw=None):
        return call(method, self.kit.address + path, self.key, body, raw)

    def send(self, *messages) -> list[dict]:
        status, got = self.ask("POST", "/messages", {"messages": list(messages)})
        expect(status == 200, f"POST /messages answered {status} {got}, not 200")
        wrong = schema.problems("answer", got)
        expect(not wrong, f"the answer is not in the format: {wrong[:1]}")
        expect(len(got["results"]) == len(messages), f"{len(got['results'])} results for {len(messages)} messages")
        for m, r in zip(messages, got["results"]):
            if isinstance(m, dict) and isinstance(m.get("id"), str) and 0 < len(m["id"]) <= 64:
                expect(r.get("id") == m["id"], "the results are not in the order of the messages")
        return got["results"]

    def one(self, message, status: str = "accepted") -> dict:
        [r] = self.send(message)
        expect(r["status"] == status, f"expected `{status}`, got {r}")
        return r

    def listing(self, listed: dict[str, str], *, complete=False, started: float | None = None, status="accepted", **more) -> dict:
        return self.one(self.kit.listing(listed, complete=complete, started=started, **more), status)

    def asked(self, listed: dict[str, str]) -> dict[str, int | None]:
        return {x["id"]: x.get("version") for x in self.listing(listed).get("send", [])}

    def holds(self, listed: dict[str, str], why: str) -> None:
        asked = self.asked(listed)
        expect(not asked, f"{why}: the gateway asks for {sorted(asked)}")

    def lacks(self, listed: dict[str, str], why: str) -> dict:
        asked = self.asked(listed)
        expect(set(asked) == set(listed), f"{why}: the gateway asks for {sorted(asked)}, not for {sorted(listed)}")
        return asked

    def take(self, limit: int = 10) -> list[dict]:
        status, got = self.ask("POST", "/commands/take", {"contract": 1, "limit": limit})
        expect(status == 200, f"POST /commands/take answered {status}")
        wrong = schema.problems("commands", got)
        expect(not wrong, f"the commands are not in the format: {wrong[:1]}")
        return got["commands"]

    def report(self, command: dict, said: str, *, expect_status=200, **more):
        body = {"contract": 1, "status": said, "evidence": "kit", **({"lease": command["lease"]} if "lease" in command else {}), **more}
        status, got = self.ask("POST", f"/commands/{command['id']}/report", body)
        expect(status == expect_status, f"the report `{said}` got {status}, not {expect_status}")
        return got["status"] if status == 200 and isinstance(got, dict) else None

    def waiting_reply(self) -> list[str]:
        status, got = self.ask("GET", "/commands/delivered")
        expect(status == 200, f"GET /commands/delivered answered {status}")
        wrong = schema.problems("delivered_commands", got)
        expect(not wrong, f"the delivered commands are not in the format: {wrong[:1]}")
        return [c["id"] for c in got["commands"]]


class Kit:
    def __init__(self, address: str, test_address: str, keys: dict[str, str], clock=time.time):
        self.address, self.test_address = address.rstrip("/"), test_address.rstrip("/")
        self.keys, self.clock, self.skew = keys, clock, 0.0
        self.main, self.other = Peer(self, keys["main"]), Peer(self, keys["other"])
        kinds = ["note", "answer", "cancel"]
        self.hook("reset", {"connectors": {
            "main": {"contract": 1, "name": "Kit main", "every_minutes": 15, "commands": kinds, "can_look_up": True},
            "other": {"contract": 1, "name": "Kit other", "every_minutes": 15, "commands": kinds, "can_look_up": False}}})

    def hook(self, name: str, body: dict):
        status, got = call("POST", f"{self.test_address}/{name}", None, body)
        if status != 200:
            raise RuntimeError(f"the test address answered {status} to /{name}: see the kit's README")
        return got

    def now(self) -> float:
        return self.clock() + self.skew

    def later(self, seconds: float) -> None:
        """Move the gateway's clock, and the kit's own with it."""
        self.hook("clock", {"advance_seconds": seconds})
        self.skew += seconds

    def command(self, who: str = "main", kind: str = "note", **more) -> dict:
        got = self.hook("command", {"connector": who, "command": {"kind": kind, "text": "from the kit", **more}})
        expect(isinstance(got, dict) and isinstance(got.get("id"), str), "the test address gave no command id")
        return got

    def _message(self, kind: str, **part) -> dict:
        return {"contract": 1, "id": secrets.token_hex(8), "type": kind, **part}

    def changed(self, rid: str, version: int, fingerprint: str, **more) -> dict:
        record = {"id": rid, "version": version, "fingerprint": fingerprint, "kind": "work", "title": f"Record {rid}",
                  "state": "todo", "waits_on": "agent:helper", **more}
        return self._message("record.changed", record=record)

    def gone(self, rid: str, version: int) -> dict:
        return self._message("record.gone", record={"id": rid, "version": version})

    def listing(self, listed: dict[str, str], *, complete=False, started: float | None = None, **more) -> dict:
        return self._message("listing", listing={
            # a minute ahead: what the kit just sent is older than this listing, also when the two clocks differ a little
            "started_at": iso(self.now() + MINUTE if started is None else started), "complete": complete,
            "records": [{"id": i, "fingerprint": f} for i, f in listed.items()], **more})

    def filled(self, n: int, who: Peer | None = None) -> dict[str, str]:
        """n open records the gateway has had for an hour, as a listing would name them."""
        who = who or self.main
        for r in who.send(*(self.changed(f"r{i}", 10, "a") for i in range(n))):
            expect(r["status"] == "accepted", f"a good record got {r}")
        self.later(HOUR)
        return {f"r{i}": "a" for i in range(n)}


# --- messages ---


def one_report_alone(k: Kit):
    """A run.report as the whole request body gets {"accepted": true}."""
    status, got = k.main.ask("POST", "/messages", k._message("run.report", run={"outcome": "good", "records": 3}))
    expect(status == 200 and isinstance(got, dict) and got.get("accepted") is True, f"got {status} {got}")
    status, _ = k.main.ask("POST", "/messages", k._message("run.report", run={"outcome": "fine"}))
    expect(status == 422, f"a report with an unknown outcome got {status}, not 422")


def late_report(k: Kit):
    """A report of an older run gets `older`. One without a time, or with a time in the future, does not block the others."""
    def report(started=None):
        run = {"outcome": "good", **({} if started is None else {"started_at": iso(k.now() + started)})}
        return k._message("run.report", run=run)
    k.main.one(report(-10 * MINUTE))
    k.main.one(report(-30 * MINUTE), "older")
    k.main.one(report(-5 * MINUTE))
    status, got = k.main.ask("POST", "/messages", report(-30 * MINUTE))
    expect(status == 200 and got.get("accepted") is True, f"an older report alone got {status} {got}")
    k.main.one(report())
    k.main.one(report(-20 * MINUTE))  # the last one had no time, so there is nothing to compare
    k.main.one(report(HOUR))
    k.main.one(report(-MINUTE))


def all_four_messages(k: Kit):
    """All four messages in one request are taken, with one result each, in order."""
    got = k.main.send(k.changed("a", 1, "f"), k.gone("b", 1), k.listing({"a": "f"}),
                      k._message("run.report", run={"outcome": "good", "records": 1}))
    expect([r["status"] for r in got] == ["accepted"] * 4, f"got {got}")
    k.main.holds({"a": "f"}, "an accepted record was not stored")


def every_kind_of_record(k: Kit):
    """A record of every kind, with every field, is accepted, and no known field is called unknown."""
    now = iso(k.now())
    work = dict(url="https://tracker.example/1", addresses=["https://tracker.example/1", "chat:7"],
                links=[{"type": "asks", "to": "code:D-1", "in": "chat:7"}, {"type": "a_later_type", "to": "x:1"}],
                project="DEMO", epic="DEMO-E1", task="DEMO-1", refs=["OPS-1"], own_task=True, catch_all=True, source_state="Doing",
                owner="agent:helper", next_step="Test it", last_activity_at=now, text="All of it", done_when="It works",
                labels=["bug"], progress=[{"id": "1", "at": now, "by": "helper", "kind": "comment", "text": "Started"}],
                sign_of_life={"at": now, "note": "Testing", "idle": False}, wait={"until": now, "event": "the build"},
                answers=[{"to": "code:D-1", "text": "Yes", "at": now, "by": "human:owner", "id": "9"}], not_read=["refs"])
    form = {"version": "v1", "type": "questions", "cut": False, "questions": [
        {"id": "q", "prompt": "Which?", "mode": "multi", "required": True, "other": True, "options": [{"id": "a", "label": "A", "note": "n"}]}]}
    asked = dict(text="Send it?", code="D-1", status="open", how_to_answer="Here", options=[{"id": "accept", "label": "Yes"}, {"id": "reject", "label": "No"}],
                 pick="accept", details="Why", details_from="chat", details_drafted=True, optional=False, asked_at=now,
                 asked_in={"kind": "chat", "name": "Desk", "address": "chat:7"}, form=form)
    records = [
        k.changed("w", 1, "f", **work), k.changed("r", 1, "f", kind="run"), k.changed("i", 1, "f", kind="request"), k.changed("u", 1, "f", kind="follow_up"),
        k.changed("c", 1, "f", kind="change", state="done", change={"merged_at": now, "live_at": now, "scope": "code", "branch": "b"}),
        k.changed("q", 1, "f", kind="question", waits_on="human:owner", question=asked),
        k._message("record.changed", record={"id": "x", "version": 1, "fingerprint": "f", "kind": "context", "title": "Demo", "project": "DEMO", "context": {
            "page": "hubs/Demo.md", "summary": "What it is", "topics": [{"name": "T", "page": "topics/T.md", "line": "l"}]}})]
    for m, r in zip(records, k.main.send(*records)):
        expect(r["status"] == "accepted" and not r.get("ignored"), f"the {m['record']['kind']} record got {r}")


def repeated_message(k: Kit):
    """A message id that was already taken does nothing, and gets its first answer with `repeat`."""
    first, second = k.changed("a", 5, "one"), k.changed("a", 5, "two")
    k.main.one(first)
    k.main.one(second)
    r = k.main.one(first)
    expect(r.get("repeat") is True, f"the repeat was not marked: {r}")
    k.main.holds({"a": "two"}, "the repeated message was used a second time")
    bad = k.changed("b", 1, "f", title="")
    k.main.one(bad, "set_aside")
    r = k.main.one(bad, "set_aside")
    expect(r.get("repeat") is True and r.get("reason"), "a repeated bad message must keep its `set_aside` and reason")


def repeated_listing(k: Kit):
    """A listing sent again, because its answer was lost, gets the same `send` and closes nothing twice."""
    listed = k.filled(10)
    listed.pop("r9")
    msg = k.listing({**listed, "new": "f"}, complete=True)
    first, again = k.main.one(msg), k.main.one(msg)
    expect(first.get("closed") == 1 and [x["id"] for x in first["send"]] == ["new"], f"the listing got {first}")
    expect(again == {**first, "repeat": True}, f"the repeat got {again}, the first time was {first}")


def same_id_twice_at_once(k: Kit):
    """The same request arriving twice at the same moment counts once."""
    msgs = [k.changed(f"r{i}", 1, "f") for i in range(5)]
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda _: k.main.send(*msgs), range(4)))
    fresh = [sum(not r.get("repeat") for r in results) for results in zip(*got)]
    expect(fresh == [1] * 5, f"each message must be new exactly once, was new {fresh} times")


def wrong_order(k: Kit):
    """An older version that arrives later gets `older`, with the version held, and changes nothing."""
    k.main.one(k.changed("a", 20, "new"))
    r = k.main.one(k.changed("a", 10, "old"), "older")
    expect(r.get("version") == 20, f"`older` must name version 20: {r}")
    k.main.holds({"a": "new"}, "the older version replaced the newer one")
    a, b, c = k.main.send(k.changed("b", 3, "x3"), k.changed("b", 1, "x1"), k.changed("b", 2, "x2"))
    expect((a["status"], b["status"], c["status"]) == ("accepted", "older", "older"), "the same holds inside one request")


def same_version(k: Kit):
    """Same version, other content: the later one is used."""
    k.main.one(k.changed("a", 7, "one"))
    k.main.one(k.changed("a", 7, "two"))
    k.main.holds({"a": "two"}, "the later message with the same version was not used")


def bad_among_good(k: Kit):
    """A message that cannot be used is set aside with a reason, and the ones beside it are stored."""
    bad = {
        "no title": {"title": None}, "an empty title": {"title": ""}, "an unknown state": {"state": "paused"},
        "an unknown kind": {"kind": "banana"}, "nobody to wait on": {"waits_on": None}, "a version in words": {"version": "7"},
        "a title that is too long": {"title": "x" * 301}, "a null field": {"url": "NULL"}, "a question with no question in it": {"kind": "question"}}
    msgs, names = [k.changed("good0", 1, "f")], [None]
    for n, (what, change) in enumerate(bad.items(), 1):
        m = k.changed(f"bad{n}", 1, "f")
        for key, v in change.items():
            if v is None:
                del m["record"][key]
            else:
                m["record"][key] = None if v == "NULL" else v
        msgs += [m, k.changed(f"good{n}", 1, "f")]
        names += [what, None]
    more = {"not an object": "hello", "no id": {k_: v for k_, v in k.changed("x", 1, "f").items() if k_ != "id"},
            "contract 2": {**k.changed("x", 1, "f"), "contract": 2}, "an unknown type": {**k.changed("x", 1, "f"), "type": "record.moved"}}
    msgs += [*more.values(), k.changed("good99", 1, "f")]
    names += [*more, None]
    for what, r in zip(names, k.main.send(*msgs)):
        if what is None:
            expect(r["status"] == "accepted", f"a good record beside a bad one got {r}")
        else:
            expect(r["status"] == "set_aside" and r.get("reason"), f"a message with {what} got {r}")
    k.main.holds({f"good{n}": "f" for n in [*range(len(bad) + 1), 99]}, "a good record beside a bad one was not stored")
    k.main.lacks({f"bad{n}": "f" for n in range(1, len(bad) + 1)}, "a bad record was stored")


def bad_change_keeps_the_record(k: Kit):
    """A change that cannot be used leaves the record as it was, and a usable one replaces it."""
    k.main.one(k.changed("a", 1, "one"))
    k.main.one(k.changed("a", 2, "two", next_step="x" * 201), "set_aside")
    k.main.holds({"a": "one"}, "the bad change damaged the record")
    k.main.one(k.changed("a", 2, "two"))
    k.main.holds({"a": "two"}, "the usable change was not taken")


def unknown_field(k: Kit):
    """A field the gateway does not know is ignored and named, never a reason to refuse."""
    m = k.changed("a", 1, "f", colour="red", change={"merged_at": iso(k.now()), "size": 3})
    r = k.main.one({**m, "later": {"x": 1}})
    expect({"later", "record.colour", "record.change.size"} <= set(r.get("ignored", ())), f"`ignored` must name the fields: {r}")
    k.main.holds({"a": "f"}, "the record with an unknown field was not stored")


# --- a record that is gone ---


def gone(k: Kit):
    """A record that is gone is not open any more, and an older change cannot bring it back."""
    listed = k.filled(3)
    k.main.one(k.gone("r0", 30))
    expect(k.main.lacks({"r0": "a"}, "the record that is gone is still there") == {"r0": 30}, "`send` must name the removal's version")
    k.main.one(k.changed("r0", 20, "late"), "older")
    k.main.lacks({"r0": "late"}, "an older change brought the record back")
    k.later(HOUR)
    listed.pop("r0")
    r = k.main.listing(listed, complete=True)
    expect(r.get("closed") == 0, f"a listing closed a record that was gone already: {r}")


def gone_before_known(k: Kit):
    """A removal that arrives before the change it follows still wins."""
    k.main.one(k.gone("a", 9))
    k.main.one(k.changed("a", 8, "f"), "older")
    k.main.lacks({"a": "f"}, "the older change created the record")


def old_removal(k: Kit):
    """A removal older than the record's newest change does nothing."""
    k.main.one(k.changed("a", 9, "f"))
    k.main.one(k.gone("a", 8), "older")
    k.main.holds({"a": "f"}, "an old removal took the record away")


def comes_back(k: Kit):
    """A record that comes back is taken with the version the gateway asked for."""
    k.main.one(k.changed("a", 5, "f"))
    k.main.one(k.gone("a", 1000))
    version = k.main.lacks({"a": "f"}, "the record that is gone is still there")["a"]
    expect(version == 1000, f"`send` must name version 1000, was {version}")
    k.main.one(k.changed("a", version, "f"))
    k.main.holds({"a": "f"}, "the record that came back was not taken")


# --- listings ---


def listing_asks(k: Kit):
    """A listing's answer names the records that are missing or different, and only those."""
    k.main.send(k.changed("same", 4, "f"), k.changed("other", 5, "old"))
    for complete in (False, True):
        asked = {x["id"]: x.get("version") for x in k.main.listing(
            {"same": "f", "other": "new", "missing": "f"}, complete=complete)["send"]}
        expect(asked == {"other": 5, "missing": None}, f"asked for {asked}, with their versions")


def finished_record_listed(k: Kit):
    """A finished record may be named in a listing: it is asked for when it differs, and never closed."""
    k.main.one(k.changed("a", 1, "f", state="done"))
    k.later(HOUR)
    r = k.main.listing({}, complete=True)
    expect(r.get("closed") == 0, f"a finished record was closed again: {r}")
    k.main.holds({"a": "f"}, "a finished record that is the same was asked for")
    k.main.lacks({"a": "g"}, "a finished record that differs was not asked for")


def complete_listing_closes(k: Kit):
    """An open record that a complete listing does not name is closed, and opens again when it is listed later."""
    listed = k.filled(10)
    short = {i: f for i, f in listed.items() if i not in ("r3", "r4")}
    r = k.main.listing(short, complete=True)
    expect((r.get("closed"), r.get("held")) == (2, 0), f"2 of 10 missing must close 2: {r}")
    k.main.lacks({"r3": "a", "r4": "a"}, "a closed record that is listed again must be asked for")
    k.main.one(k.changed("r3", 10, "a"))
    k.main.holds({"r3": "a"}, "a closed record that is sent again, with the same version, must open")


def partial_listing_closes_nothing(k: Kit):
    """A listing that is not complete closes nothing."""
    listed = k.filled(10)
    r = k.main.listing({"r0": "a"}, complete=False)
    expect(r.get("closed", 0) == 0 and r.get("held", 0) == 0, f"got {r}")
    k.main.holds(listed, "a partial listing closed records")


def out_of_date_listing(k: Kit):
    """A listing leaves alone what is newer than it, and one that started before the last one does nothing."""
    listed = k.filled(5)
    started = k.now()
    k.later(10 * MINUTE)
    k.main.one(k.changed("brand-new", 1, "f"))
    k.main.one(k.changed("r1", 11, "b"))
    k.later(10 * MINUTE)
    r = k.main.listing({i: f for i, f in listed.items() if i != "r1"}, complete=True, started=started)
    expect(r.get("closed") == 0, f"a listing closed a record that is newer than it: {r}")
    k.main.holds({"brand-new": "f", "r1": "b"}, "a newer record was closed")
    r = k.main.listing({}, complete=True, started=started - HOUR, status="older")
    expect(not r.get("send") and not r.get("closed"), f"an older listing must do nothing: {r}")
    k.main.holds({**listed, "r1": "b", "brand-new": "f"}, "an older listing changed something")


def slow_listing(k: Kit):
    """A listing read before a change or a removal does not ask for that record: old content must not win."""
    k.filled(2)
    started = k.now()
    k.later(MINUTE)
    k.main.one(k.changed("r0", 11, "b"))
    k.main.one(k.gone("r1", 11))
    r = k.main.listing({"r0": "a", "r1": "a", "new": "f"}, complete=True, started=started)
    expect([x["id"] for x in r["send"]] == ["new"], f"asked for {r['send']}, though a newer message about r0 and r1 is here")
    k.later(HOUR)
    k.main.lacks({"r0": "a", "r1": "a"}, "the next listing must ask for both")


def clocks_differ(k: Kit):
    """A record from the five minutes before a listing is left alone, and a listing from the future is set aside."""
    listed = k.filled(5)
    k.main.one(k.changed("brand-new", 1, "f"))
    k.later(2 * MINUTE)
    r = k.main.listing(listed, complete=True)
    expect(r.get("closed") == 0, f"a record of two minutes ago was closed: {r}")
    k.main.listing({}, complete=True, started=k.now() + HOUR, status="set_aside")
    k.main.listing(listed)  # and it does not count as the last listing


def too_much_would_close(k: Kit):
    """More than two records and more than 20% of the open ones: nothing is closed, and `held` says how many."""
    listed = k.filled(10)
    r = k.main.listing({i: f for i, f in listed.items() if i not in ("r1", "r2", "r3")}, complete=True)
    expect((r.get("closed"), r.get("held")) == (0, 3), f"3 of 10 missing must be held: {r}")
    k.main.holds(listed, "a held listing closed records")
    r = k.main.listing(listed, complete=True)
    expect((r.get("closed"), r.get("held")) == (0, 0), f"the records are back, so nothing is held: {r}")


def just_below_the_guard(k: Kit):
    """Exactly 20%, or only two records, is closed."""
    listed = k.filled(15)
    r = k.main.listing({i: f for i, f in listed.items() if i not in ("r1", "r2", "r3")}, complete=True)
    expect((r.get("closed"), r.get("held")) == (3, 0), f"3 of 15 missing must close 3: {r}")
    for i in range(2):
        k.other.one(k.changed(f"o{i}", 1, "f"))
    k.later(HOUR)
    r = k.other.listing({}, complete=True)
    expect((r.get("closed"), r.get("held")) == (2, 0), f"2 of 2 missing must close 2: {r}")


def unread_is_left_alone(k: Kit):
    """A complete listing leaves the records it names in `unread` as they are, and closes the others it does not name."""
    listed = k.filled(12)
    seen = {i: f for i, f in listed.items() if i not in ("r3", "r4", "r5", "r6")}
    r = k.main.listing(seen, complete=True, unread=["r3", "r4", "never-sent"])
    expect((r.get("closed"), r.get("held")) == (2, 0), f"2 of 12 missing and 2 unread must close 2: {r}")
    expect(r.get("send") == [], f"a record nobody could read must not be asked for: {r}")
    k.main.holds({"r3": "a", "r4": "a"}, "a record that could not be read was closed")
    k.main.lacks({"r5": "a", "r6": "a"}, "a record that is missing was not closed")


def listing_names_an_id_twice(k: Kit):
    """A listing that names an id twice, or both as read and as unread, is set aside."""
    m = k.listing({"a": "f"})
    m["listing"]["records"] *= 2
    k.main.one(m, "set_aside")
    k.main.listing({"a": "f"}, complete=True, unread=["a"], status="set_aside")


# --- commands ---


def command_taken_once(k: Kit):
    """While one run holds a command no other run gets it, also when they ask at the same moment."""
    ids = {k.command(record=f"r{i}")["id"] for i in range(6)}
    with ThreadPoolExecutor(6) as pool:
        got = [c["id"] for part in pool.map(lambda _: k.main.take(3), range(6)) for c in part]
    expect(sorted(got) == sorted(ids), f"6 commands were handed out {len(got)} times")
    expect(k.main.take() == [], "a held command was handed out again")


def command_as_given(k: Kit):
    """A command carries what the owner gave, a lease of five minutes and an end after 24 hours. Oldest first, and never
    more than asked."""
    given = [k.command(record=f"r{i}", text=f"note {i}") for i in range(3)]
    got = k.main.take(2)
    expect([(c["id"], c["record"], c["text"]) for c in got] == [(c["id"], c["record"], c["text"]) for c in given[:2]], f"got {got}")
    expect(got[0]["lease_seconds"] == 300 and not got[0].get("unsure"), f"got {got[0]}")
    expect(abs(epoch(got[0]["expires_at"]) - epoch(got[0]["at"]) - 24 * HOUR) <= 1, "`expires_at` must be 24 hours after `at`")


def hold_ends(k: Kit):
    """A command whose run stopped is free again after five minutes, marked `unsure` when the connector can look."""
    k.command()
    [first] = k.main.take()
    k.later(4 * MINUTE)
    expect(k.main.take() == [], "the command was free before five minutes were over")
    k.later(2 * MINUTE)
    again = k.main.take()
    expect(len(again) == 1 and again[0]["id"] == first["id"], f"the command was not free after five minutes: {again}")
    expect(again[0].get("unsure") is True, "a command that may have been carried out must say `unsure`")
    expect(again[0]["lease"] != first["lease"], "a new taking needs a new lease")
    k.main.report(first, "waiting", reason="source_down", expect_status=409)
    k.main.report(first, "unsure", expect_status=409)
    k.main.report(first, "not_sent", reason="refused", expect_status=409)
    expect(k.main.take() == [], "a report with an old lease freed the command")
    expect(k.main.report(first, "delivered") == "delivered", "`delivered` counts, also with an old lease")
    k.later(HOUR)
    expect(k.main.take() == [], "a delivered command was handed out again")


def report_repeated(k: Kit):
    """A repeated report changes nothing, and nothing takes back `delivered` or `acted`."""
    k.command()
    [c] = k.main.take()
    expect([k.main.report(c, "delivered") for _ in range(2)] == ["delivered"] * 2, "a repeated `delivered` must say `delivered`")
    expect(k.main.report(c, "waiting", reason="source_down") == "delivered", "`waiting` took back `delivered`")
    expect(k.main.waiting_reply() == [c["id"]], "a delivered command must be listed until it is acted on")
    acted = {"id": c["id"]}
    expect(k.main.report(acted, "acted", reply="Done.", reply_by="Helper") == "acted", "`acted` needs no lease")
    expect(k.main.report(c, "delivered") == "acted", "`delivered` took back `acted`")
    expect(k.main.waiting_reply() == [], "an acted command must leave the list of delivered ones")
    expect(k.main.take() == [], "a finished command was handed out again")


def waiting_frees_the_command(k: Kit):
    """`waiting` ends the hold, so the next run gets the command, and it is not `unsure`."""
    k.command()
    [c] = k.main.take()
    expect(k.main.report(c, "waiting", reason="agent_busy") == "waiting", "the report must say `waiting`")
    [again] = k.main.take()
    expect(again["id"] == c["id"] and not again.get("unsure"), f"got {again}")
    expect(k.main.report(again, "not_sent", reason="agent_off") == "not_sent", "the report must say `not_sent`")
    k.later(HOUR)
    expect(k.main.take() == [], "a command that is not sent was handed out again")


def unsure_and_no_way_to_look(k: Kit):
    """A connector that cannot look does not get an `unsure` command again. One that can look does."""
    k.command("other")
    k.command("main")
    for peer in (k.other, k.main):
        [c] = peer.take()
        expect(peer.report(c, "unsure") == "unsure", "the report must say `unsure`")
        expect(peer.take() == [], "an unsure command was handed out while its run still holds it")
    k.later(6 * MINUTE)
    expect(k.other.take() == [], "a command that may have gone was handed to a connector that cannot look")
    got = k.main.take()
    expect(len(got) == 1 and got[0].get("unsure") is True, f"a connector that can look must get it, as `unsure`: {got}")


def not_unsure_before_acting(k: Kit):
    """A connector that cannot look reports `unsure` before it acts, so a command it never reported on is safe to offer again."""
    k.command("other")
    [c] = k.other.take()
    k.later(6 * MINUTE)
    again = k.other.take()
    expect([x["id"] for x in again] == [c["id"]] and not again[0].get("unsure"), f"got {again}")


def too_old(k: Kit):
    """After 24 hours a command is not handed out any more, unless it is unsure."""
    k.command(record="a")
    unsure = k.command(record="b")
    for c in k.main.take():
        if c["id"] == unsure["id"]:
            k.main.report(c, "unsure")
        else:
            k.main.report(c, "waiting", reason="source_down")
    k.later(25 * HOUR)
    got = [c["id"] for c in k.main.take()]
    expect(got == [unsure["id"]], f"only the unsure command may still be handed out: {got}")


def order_of_commands(k: Kit):
    """Of several commands for one record, the next one comes only when the one before is dealt with."""
    first, second = k.command(record="a"), k.command(record="a", kind="cancel")
    elsewhere = k.command(record="b")
    got = k.main.take()
    expect([c["id"] for c in got] == [first["id"], elsewhere["id"]], f"got {[c['id'] for c in got]}")
    expect(k.main.take() == [], "the second command came while the first was held")
    k.main.report(got[0], "delivered")
    expect([c["id"] for c in k.main.take()] == [second["id"]], "the second command must come after the first")
    first, second = k.command("other", record="a"), k.command("other", record="a")
    [c] = k.other.take()
    k.other.report(c, "unsure")
    expect(k.other.take() == [], "the second command came while the first was being carried out")
    k.later(6 * MINUTE)
    expect([c["id"] for c in k.other.take()] == [second["id"]], "an unsure command that nobody can look up must not hold up the next for good")


def wrong_report(k: Kit):
    """A report that is not in the format gets 422, and one about an unknown command 404."""
    k.command()
    [c] = k.main.take()
    k.main.report(c, "waiting", expect_status=422)
    k.main.report(c, "maybe", expect_status=422)
    k.main.report({"id": c["id"]}, "delivered", expect_status=422)
    k.main.report({**c, "id": "c_unknown"}, "delivered", expect_status=404)


# --- keys and limits ---


def keys(k: Kit):
    """Without a known key nothing is taken and nothing is given."""
    for key in (None, "wrong"):
        stranger = Peer(k, key)
        for method, path, body in (("POST", "/messages", {"messages": [k.changed("a", 1, "f")]}),
                                   ("POST", "/commands/take", {"contract": 1}), ("GET", "/commands/delivered", None)):
            status, _ = stranger.ask(method, path, body)
            expect(status == 401, f"{method} {path} with {'an unknown' if key else 'no'} key got {status}, not 401")
    k.main.lacks({"a": "f"}, "a record sent without a known key was stored")


def connectors_are_apart(k: Kit):
    """One connector's records, message ids and commands are nothing to another."""
    m = k.changed("a", 5, "main's")
    k.main.one(m)
    r = k.other.one({**m, "record": {**m["record"], "version": 1, "fingerprint": "other's"}})
    expect(not r.get("repeat"), "a message id of one connector was taken for a repeat of another's")
    k.main.holds({"a": "main's"}, "another connector overwrote the record")
    k.other.holds({"a": "other's"}, "the second connector's own record was not stored")
    k.later(HOUR)
    expect(k.other.listing({}, complete=True).get("closed") == 1, "a listing closes its own source's records only")
    k.main.holds({"a": "main's"}, "another connector's listing closed the record")
    k.command("main")
    expect(k.other.take() == [], "a command was given to the wrong connector")
    [c] = k.main.take()
    k.other.report(c, "delivered", expect_status=404)


def two_keys(k: Kit):
    """While a key is replaced, both keys work for the same source."""
    if not k.keys.get("second"):
        raise NotChecked("no --second-key was given")
    k.main.one(k.changed("a", 5, "f"))
    second = Peer(k, k.keys["second"])
    second.holds({"a": "f"}, "the second key sees another source")
    second.one(k.changed("a", 6, "g"))
    k.main.holds({"a": "g"}, "the first key does not see what the second sent")


def limits(k: Kit):
    """A request that breaks a limit is refused as a whole, and nothing of it is stored."""
    many = [k.changed(f"r{i}", 1, "f") for i in range(101)]
    for what, want, kw in (
            ("101 messages", 422, {"body": {"messages": many}}), ("no messages", 422, {"body": {"messages": []}}),
            ("no list", 422, {"body": {"message": many[0]}}), ("not JSON", 422, {"raw": b"{"}),
            ("more than 1,000,000 bytes", 413, {"body": {"messages": [k.changed("big", 1, "f", later="x" * 1_000_000)]}})):
        status, got = k.main.ask("POST", "/messages", **kw)
        expect(status == want, f"{what} got {status}, not {want}")
        expect(not schema.problems("error", got), f"{what}: the body must be {{\"error\", \"detail\"}}, was {got}")
    k.main.lacks({"r0": "f", "big": "f"}, "part of a refused request was stored")
    results = k.main.send(*many[:100])
    expect(all(r["status"] == "accepted" for r in results), "100 messages must be taken")


def large_listing(k: Kit):
    """A listing of 5,000 records is taken."""
    r = k.main.listing({f"record-{i:05}": "0123456789abcdef" for i in range(5000)}, complete=True)
    expect(len(r.get("send", ())) == 5000, f"{len(r.get('send', ()))} of 5000 missing records were asked for")


CHECKS = (one_report_alone, late_report, all_four_messages, every_kind_of_record, repeated_message, repeated_listing, same_id_twice_at_once,
          wrong_order, same_version, bad_among_good, bad_change_keeps_the_record, unknown_field, gone, gone_before_known, old_removal, comes_back,
          listing_asks, finished_record_listed, complete_listing_closes, partial_listing_closes_nothing, out_of_date_listing,
          slow_listing, clocks_differ, too_much_would_close, just_below_the_guard, unread_is_left_alone,
          listing_names_an_id_twice, command_taken_once,
          command_as_given, hold_ends, report_repeated, waiting_frees_the_command, unsure_and_no_way_to_look,
          not_unsure_before_acting, too_old, order_of_commands, wrong_report, keys, connectors_are_apart, two_keys, limits, large_listing)
