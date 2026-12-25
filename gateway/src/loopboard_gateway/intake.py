"""Messages coming in (docs/contract.md). A request is read, decided in memory and stored in one transaction, and only then
answered. Passing a message on to the board comes after that (pass_on.py)."""
import hashlib
import json

from . import schema
from .source import Refused, change, dumps, epoch

OPEN = ("backlog", "todo", "in_progress", "blocked", "review")
MAX_MESSAGES = 100
MARGIN = 300_000  # ms two clocks may differ
HELD_OVER, HELD_SHARE = 2, 0.20
IGNORED_MAX = 20
IN = "(select value from json_each(?))"

SOURCE = "select rev, seq, listed_at, report_started from sources where source = ?"
RECORDS = "select id, version, fingerprint, is_open, at from records where source = ? "
PUT_RECORDS = (
    "insert into records(source, id, version, fingerprint, is_open, at) select ?1, json_extract(value, '$[0]'), "
    "json_extract(value, '$[1]'), json_extract(value, '$[2]'), json_extract(value, '$[3]'), json_extract(value, '$[4]') "
    "from json_each(?2) where true on conflict(source, id) do update set version = excluded.version, "
    "fingerprint = excluded.fingerprint, is_open = excluded.is_open, at = excluded.at")
CLOSE_RECORDS = f"update records set is_open = 0, fingerprint = null where source = ? and id in {IN}"
# A later message about the same thing solves one that was set aside, unless the one set aside is the newer of the two.
SOLVE = ("update messages set state = 'used' where source = ? and subject = ? and state = 'aside' "
         "and (version is null or ? is null or version <= ?)")
STORE = ("insert into messages(source, id, type, subject, version, seq, at, body, answer, state, due, reason, aside_by, aside_at) "
         "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")
# A fault without a version is over once a message about the same thing can be used; the next one is told again.
OVER = "delete from dismissals where source = ? and version is null and aside_by = 'gateway' and subject = ?"
HOLD = ("insert into holds(source, code, listing_id, before, at, open_records, ids) values (?, ?, ?, ?, ?, ?, ?) on conflict(source) "
        "do update set code = excluded.code, listing_id = excluded.listing_id, before = excluded.before, at = excluded.at, "
        "open_records = excluded.open_records, ids = excluded.ids")


def _unusable(text: str) -> bool:
    return "\x00" in text or any("\ud800" <= c <= "\udfff" for c in text)


def _bad_text(v) -> bool:
    """Text the database cannot keep: U+0000, or half of a surrogate pair."""
    if isinstance(v, str):
        return _unusable(v)
    if isinstance(v, dict):
        return any(_bad_text(k) or _bad_text(x) for k, x in v.items())
    return isinstance(v, list) and any(map(_bad_text, v))


class Message:
    """One message as it came: its id, what it is about, and what is wrong with it."""

    def __init__(self, raw):
        self.raw = raw
        d = raw if isinstance(raw, dict) else {}
        mid = d.get("id")
        self.id = mid if isinstance(mid, str) and 0 < len(mid) <= 64 and not _unusable(mid) else None
        self.type = d.get("type") if d.get("type") in ("record.changed", "record.gone", "listing", "run.report") else None
        bad_text = _bad_text(raw)
        self.wrong = "it holds the character U+0000 or half of a surrogate pair" if bad_text else schema.problem("message", raw)
        # Escaped when it cannot be stored as it is. It is set aside then and can never be used, so a part of it will do.
        self.body = json.dumps(raw)[:100_000] if bad_text else dumps(raw)
        self.subject, self.version = self._subject(d)
        # Without a usable id it can never be recognised as a repeat, so its own content stands in. Longer than any id.
        self.key = self.id or "no-id:" + hashlib.sha256(self.body.encode()).hexdigest()

    def _subject(self, d) -> tuple[str, int | None]:
        r = d.get("record")
        if self.type in ("record.changed", "record.gone") and isinstance(r, dict):
            rid, v = r.get("id"), r.get("version")
            if isinstance(rid, str) and 0 < len(rid) <= 200 and not _unusable(rid):
                return f"r:{rid}", v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 2**53 - 1 else None
        if self.type in ("listing", "run.report"):
            return self.type.removesuffix(".report"), None
        rest = json.dumps({k: v for k, v in d.items() if k != "id"} if d else self.raw, sort_keys=True)
        return "#" + hashlib.sha256(rest.encode()).hexdigest(), None

    @property
    def record_id(self) -> str | None:
        return self.subject[2:] if self.subject.startswith("r:") else None


class Desk:
    """One source in memory while a request is worked out. `stmts` is what will be stored."""

    def __init__(self, source: str, now: int, row: dict, records: list[dict], asides: list[dict], hold: dict | None, dismissed: list[dict]):
        self.source, self.now = source, now
        self.rev, self.seq = row["rev"], max(row["seq"], now - 1)
        self.listed_at, self.report_started = row["listed_at"], row["report_started"]
        self.records = {r["id"]: r for r in records}
        self.asides = {a["subject"] for a in asides}
        self.hold = hold
        self.dismissed = {d["subject"]: d for d in dismissed}
        self.touched: set[str] = set()
        self.stmts: list = []

    def take(self, m: Message) -> tuple[dict, str, str]:
        """(answer, state, what is passed on) for one message that was not here before."""
        self.seq += 1
        if m.wrong:
            return {"status": "set_aside", "reason": m.wrong}, "aside", m.body
        odd = schema.unknown("message", m.raw)
        out, state, body = getattr(self, "_" + m.type.replace(".", "_"))(m)
        if odd:
            out["ignored"] = [path[:200] for path in odd[:IGNORED_MAX]]
        return out, state, body

    def keep(self, m: Message, *, again: bool = False) -> dict:
        """Work a message out and store it. `again`: it is here already, set aside, and is tried once more."""
        answer, state, body = self.take(m)
        if m.id:
            answer = {"id": m.id, **answer}
        aside = state == "aside"
        if aside and not again and self._dismissed(m, answer["reason"]):
            state = "dismissed"  # and it leaves what else is shown about this alone
        elif self.asides and m.subject in self.asides and answer["status"] != "older":
            self.stmts.append((SOLVE, (self.source, m.subject, m.version, m.version)))
        if state == "aside":
            self.asides.add(m.subject)
        if answer["status"] == "accepted" and self.dismissed.get(m.subject, {"version": 0})["version"] is None:
            self.stmts.append((OVER, (self.source, m.subject)))
            del self.dismissed[m.subject]
        why = (answer["reason"], "gateway", self.now) if aside else (None, None, None)
        if again:
            self.stmts.append(("update messages set seq = ?, body = ?, answer = ?, state = ?, tries = 0, due = ?, reason = ?, "
                               "aside_by = ?, aside_at = ? where source = ? and id = ?",
                               (self.seq, body, dumps(answer), state, self.now, *why, self.source, m.key)))
        else:
            # Something without an id that comes again is the same thing again.
            sql = STORE if m.id else STORE.replace("insert", "insert or replace", 1)
            self.stmts.append((sql, (self.source, m.key, m.type, m.subject, m.version, self.seq, self.now, body,
                                     dumps(answer), state, self.now, *why)))
        return answer

    def _dismissed(self, m: Message, reason: str) -> bool:
        d = self.dismissed.get(m.subject)
        if d is None:
            return False
        return d["reason"] == reason if d["version"] is None or m.version is None else m.version <= d["version"]

    def finish(self) -> list:
        """The statements, with each record written once however many messages were about it."""
        if self.touched:
            rows = [[r["id"], r["version"], r["fingerprint"], r["is_open"], r["at"]] for r in map(self.records.get, sorted(self.touched))]
            self.stmts.append((PUT_RECORDS, (self.source, dumps(rows))))
        self.stmts.append(("update sources set listed_at = ?, report_started = ? where source = ? "
                           "and (listed_at is not ? or report_started is not ?)",
                           (self.listed_at, self.report_started, self.source, self.listed_at, self.report_started)))
        return self.stmts

    # --- one method per type ---

    def _put(self, r: dict, fingerprint: str | None, is_open: bool) -> tuple[dict, str]:
        held = self.records.get(r["id"])
        if held and r["version"] < held["version"]:
            return {"status": "older", "version": held["version"]}, "used"
        self.records[r["id"]] = {"id": r["id"], "version": int(r["version"]), "fingerprint": fingerprint, "is_open": int(is_open), "at": self.now}
        self.touched.add(r["id"])
        return {"status": "accepted"}, "waiting"

    def _record_changed(self, m):
        r = m.raw["record"]
        return *self._put(r, r["fingerprint"], r["kind"] == "context" or r["state"] in OPEN), m.body

    def _record_gone(self, m):
        return *self._put(m.raw["record"], None, False), m.body

    def _run_report(self, m):
        started = epoch(m.raw["run"]["started_at"]) if "started_at" in m.raw["run"] else None
        if started is not None and started > self.now + MARGIN:
            started = None  # a wrong clock must not make every later report look old
        if started is not None and self.report_started is not None and started < self.report_started:
            return {"status": "older"}, "used", m.body
        self.report_started = started
        return {"status": "accepted"}, "waiting", m.body

    def _listing(self, m):
        got = m.raw["listing"]
        started = epoch(got["started_at"])
        listed = {x["id"]: x["fingerprint"] for x in got["records"]}
        unread = set(got.get("unread", ()))
        for wrong, why in (
                (started > self.now + MARGIN, "listing.started_at is in the future: the connector's clock is wrong"),
                (len(listed) != len(got["records"]), "listing.records names an id twice"),
                (unread & listed.keys(), "listing.unread names a record that listing.records names too")):
            if wrong:
                return {"status": "set_aside", "reason": why}, "aside", m.body
        # What it named is in the answer and in `records`; the list itself is not kept.
        short = {**m.raw, "listing": {"started_at": got["started_at"], "complete": got["complete"], "listed": len(listed), "unread": len(unread)}}
        if self.listed_at is not None and started < self.listed_at:
            return {"status": "older"}, "used", dumps(short)
        self.listed_at = started
        send = []
        for rid, fingerprint in listed.items():
            held = self.records.get(rid)
            if held and held["at"] > started:
                continue  # this listing may have been read before that message
            if held is None or held["fingerprint"] != fingerprint:
                send.append({"id": rid, **({"version": held["version"]} if held else {})})
        out = {"status": "accepted", "send": send, "closed": 0, "held": 0}
        if not got["complete"]:
            self._not_missing(listed.keys() | unread)
            return out, "used", dumps(short)
        now_open = [r for r in self.records.values() if r["is_open"]]
        away = sorted(r["id"] for r in now_open if r["id"] not in listed and r["id"] not in unread and r["at"] <= started - MARGIN)
        if len(away) > HELD_OVER and len(away) > HELD_SHARE * len(now_open):
            self.hold = {"code": hashlib.sha256(dumps(away).encode()).hexdigest()[:16], "ids": dumps(away)}
            self.stmts.append((HOLD, (self.source, self.hold["code"], m.key, started - MARGIN, self.now, len(now_open), self.hold["ids"])))
            return {**out, "held": len(away)}, "used", dumps(short)
        if self.hold:
            self.stmts.append(("delete from holds where source = ?", (self.source,)))
            self.hold = None
        if not away:
            return out, "used", dumps(short)
        self.close(away)
        return {**out, "closed": len(away)}, "waiting", dumps({**short, "close": away})

    def _not_missing(self, seen) -> None:
        """A listing that is not complete still shows that some held records are there."""
        if not self.hold:
            return
        ids = json.loads(self.hold["ids"])
        left = [i for i in ids if i not in seen]
        if len(left) < len(ids):
            self.hold = {"code": hashlib.sha256(dumps(left).encode()).hexdigest()[:16], "ids": dumps(left)} if left else None
            self.stmts.append(("update holds set code = ?, ids = ? where source = ?", (self.hold["code"], self.hold["ids"], self.source))
                              if left else ("delete from holds where source = ?", (self.source,)))

    def close(self, ids: list[str]) -> None:
        for i in ids:
            self.records[i] = {**self.records[i], "is_open": 0, "fingerprint": None}
        self.touched.update(ids)


async def desk(repo, source: str, messages: list[Message], now: int) -> tuple[Desk, dict[str, dict]]:
    """The source as it is now, with what these messages need, and the answers of those that were here before."""
    ids = {m.record_id for m in messages if m.record_id is not None}
    listings = [m for m in messages if m.type == "listing" and not m.wrong]
    for m in listings:
        ids.update(x["id"] for x in m.raw["listing"]["records"])
    rows, known, records, all_open, asides, holds, dismissed = await repo.read(
        (SOURCE, (source,)),
        (f"select id, answer from messages where source = ? and id in {IN}", (source, dumps([m.id for m in messages if m.id]))),
        (RECORDS + f"and id in {IN}", (source, dumps(sorted(ids)))),
        (RECORDS + "and is_open = 1 and ?", (source, int(any(m.raw["listing"]["complete"] for m in listings)))),
        ("select distinct subject from messages where source = ? and state = 'aside'", (source,)),
        ("select code, ids from holds where source = ?", (source,)),
        (f"select subject, version, reason from dismissals where source = ? and subject in {IN}",
         (source, dumps(sorted({m.subject for m in messages})))))
    return Desk(source, now, rows[0], records + all_open, asides, holds[0] if holds else None, dismissed), \
        {r["id"]: json.loads(r["answer"]) for r in known}


async def messages(repo, source: str, body, now: int) -> tuple[dict, bool]:
    """(the answer, whether something waits to be passed on)."""
    alone = isinstance(body, dict) and body.get("type") == "run.report" and "messages" not in body
    if not alone:
        raw = body.get("messages") if isinstance(body, dict) else None
        if not isinstance(raw, list) or not raw or len(raw) > MAX_MESSAGES:
            raise Refused(422, "wrong_format", f"a request holds `messages`, a list of 1 to {MAX_MESSAGES}")
    came = [Message(m) for m in ([body] if alone else raw)]
    if alone and came[0].wrong:
        raise Refused(422, "wrong_format", came[0].wrong)

    async def plan():
        d, known = await desk(repo, source, came, now)
        results = []
        for m in came:
            if m.id in known:
                results.append({**known[m.id], "repeat": True})
            else:
                results.append(d.keep(m))
                if m.id:
                    known[m.id] = results[-1]
        return results, d.rev, d.seq, d.finish() if d.stmts else []
    results = await change(repo, source, plan)
    return ({"accepted": True} if alone else {"results": results}), any(r["status"] == "accepted" for r in results)
