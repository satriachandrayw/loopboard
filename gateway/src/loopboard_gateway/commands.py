"""The owner's commands, kept until the connector collects them (docs/contract.md, Commands). This is the only line they wait in:
the board hands each one over (`give`) and hears what became of it (pass_on.tell)."""
import json
import secrets

from . import schema
from .source import Refused, change, dumps, iso

LEASE = 300_000
AGE = 24 * 3600_000
WATCH = 14 * 86_400_000
ENDED = ("delivered", "acted", "not_sent")
LINE = "select * from commands where source = ? and status in ('waiting', 'unsure') order by seq"
SOURCE = "select rev, seq, commands, can_look_up, switched_on from sources where source = ?"
FIELDS = ("status", "lease", "until", "delivered_at", "evidence", "reason", "link", "ref", "reply", "reply_by")
SAVE = f"update commands set {', '.join(f'{f} = ?' for f in FIELDS)}, changed_at = ?, rev = rev + ? where id = ?"
NEWS = ("status", "evidence", "reason", "link", "ref", "reply", "reply_by")  # the owner hears of a change in one of these


def _save(c: dict, was: dict, now: int):
    return SAVE, (*(c[f] for f in FIELDS), now, int(any(c[f] != was[f] for f in NEWS)), c["id"])


def _tidy(c: dict, can_look: bool, now: int) -> bool:
    """What time alone does to a command. True when it changed."""
    if c["status"] in ENDED or now < c["until"]:
        return False
    before = (c["status"], c["lease"])
    if c["lease"] is not None:  # a run took it and never said what became of it
        c["lease"] = None
        if can_look:
            c["status"] = "unsure"
    if now >= c["expires"] and c["status"] != "unsure":
        c.update(status="not_sent", reason="too_old", evidence="nobody collected it within 24 hours")
    return before != (c["status"], c["lease"])


async def give(repo, source: str, command: dict, now: int) -> dict:
    """Put a command in the line. The same `id` twice is the same command, so the board may ask again."""
    given = {k: v for k, v in command.items() if v is not None and k in (
        "kind", "from", "record", "about", "relay_to", "text", "answer", "task")}
    cid = command.get("id") or "c_" + secrets.token_hex(8)
    out = {"id": cid, "at": iso(now), "expires_at": iso(now + AGE), **given}
    if wrong := schema.problem("command", {**out, "lease": "x", "lease_seconds": 1}):
        raise Refused(422, "wrong_format", wrong)

    async def plan():
        found, known = await repo.read((SOURCE, (source,)), ("select source, body from commands where id = ?", (cid,)))
        if not found:
            raise Refused(404, "unknown_source", "the gateway has no such source")
        [src] = found
        if known:
            if known[0]["source"] != source:
                raise Refused(409, "id_in_use", "another source has a command with this id")
            return json.loads(known[0]["body"]), 0, 0, []
        if not src["switched_on"]:
            raise Refused(409, "switched_off", "this source is switched off")
        if given["kind"] not in json.loads(src["commands"]):
            raise Refused(409, "not_accepted", f"this source does not take a `{given['kind']}`")
        seq = max(src["seq"] + 1, now)
        return out, src["rev"], seq, [(
            "insert into commands(id, source, seq, kind, record, body, at, expires, status, changed_at) values (?, ?, ?, ?, ?, ?, ?, ?, 'waiting', ?)",
            (cid, source, seq, given["kind"], given.get("record"), dumps(out), now, now + AGE, now))]
    return await change(repo, source, plan)


async def take(repo, source: str, body, now: int) -> dict:
    if wrong := schema.problem("take", body):
        raise Refused(422, "wrong_format", wrong)
    limit = int(body.get("limit", 10))

    async def plan():
        [src], line = await repo.read((SOURCE, (source,)), (LINE, (source,)))
        can_look, out, busy, stmts = bool(src["can_look_up"]), [], set(), []
        for c in line:
            was = dict(c)
            changed = _tidy(c, can_look, now)
            offered = c["status"] == "waiting" or c["status"] == "unsure" and can_look
            about = c["record"]
            if offered:
                first = about is None or about not in busy
                busy.add(about)
                if first and now >= c["until"] and len(out) < limit:
                    c["lease"], c["until"], changed = secrets.token_hex(8), now + LEASE, True
                    out.append({**json.loads(c["body"]), "lease": c["lease"], "lease_seconds": LEASE // 1000,
                                **({"unsure": True} if c["status"] == "unsure" else {})})
            elif c["status"] == "unsure" and now < c["until"]:
                busy.add(about)  # its run is acting right now
            if changed:
                stmts.append(_save(c, was, now))
        return {"commands": out}, src["rev"], max(src["seq"], now), stmts
    return await change(repo, source, plan)


async def _withdraw(repo, source: str, arrived: dict, now: int) -> list:
    """An answer thought lost arrived after all. A newer one to the same form that nobody holds yet does not go any more."""
    [line] = await repo.read((LINE, (source,)))
    version = lambda c: (json.loads(c["body"]).get("answer") or {}).get("form_version")  # noqa: E731
    out = []
    for c in line:
        if c["id"] != arrived["id"] and c["kind"] == "answer" and c["record"] == arrived["record"] and version(c) \
                and version(c) == version(arrived) and c["status"] == "waiting" and now >= c["until"]:
            out.append(_save({**c, "status": "not_sent", "lease": None, "reason": "already_answered", "evidence": "an earlier answer had arrived"}, c, now))
    return out


async def report(repo, source: str, cid: str, body, now: int) -> dict:
    async def plan():
        [src], found = await repo.read((SOURCE, (source,)), ("select * from commands where id = ? and source = ?", (cid, source)))
        if not found:
            raise Refused(404, "unknown_command", "this source has no such command")
        if wrong := schema.problem("command_report", body):
            raise Refused(422, "wrong_format", wrong)
        [c] = found
        before = dict(c)
        _tidy(c, bool(src["can_look_up"]), now)
        said, mine = body["status"], c["lease"] is not None and body.get("lease") == c["lease"] and now < c["until"]
        if said in ("delivered", "acted"):
            if c["status"] not in ("delivered", "acted"):
                c.update(delivered_at=now, link=body.get("link"), ref=body.get("ref"), evidence=body["evidence"], reason=None)
            if c["status"] != "acted":
                c["status"] = said
                if said == "acted":
                    c.update(evidence=body["evidence"], reply=body.get("reply"), reply_by=body.get("reply_by"),
                             link=body.get("link") or c["link"], ref=body.get("ref") or c["ref"])
        elif c["status"] not in ENDED:
            if not mine:
                raise Refused(409, "lease_over", "another run may hold this command: leave it alone")
            c.update(evidence=body["evidence"], reason=body.get("reason"))
            if said == "waiting":
                c.update(lease=None, until=0)
            else:
                c["status"] = said
        stmts = [_save(c, before, now)] if c != before else []
        if c["kind"] == "answer" and c["status"] in ("delivered", "acted") and before["status"] not in ("delivered", "acted"):
            stmts += await _withdraw(repo, source, c, now)
        return {"status": c["status"]}, src["rev"], max(src["seq"], now), stmts
    return await change(repo, source, plan)


async def delivered(repo, source: str, now: int) -> dict:
    [rows] = await repo.read(("select id, kind, record, delivered_at, link, ref from commands where source = ? and status = 'delivered' "
                              "and delivered_at >= ? order by delivered_at desc, seq desc limit 1000", (source, now - WATCH)))
    return {"commands": [{"id": r["id"], "kind": r["kind"], "delivered_at": iso(r["delivered_at"]),
                          **{k: r[k] for k in ("record", "link", "ref") if r[k]}} for r in rows]}


async def tidy_all(repo, now: int) -> None:
    """A command nobody collects still ends after 24 hours, also when its connector is dead."""
    [rows] = await repo.read(("select distinct source from commands where status in ('waiting', 'unsure') and until <= ? "
                              "and (lease is not null or status = 'waiting' and expires <= ?)", (now, now)))
    for r in rows:
        async def plan(source=r["source"]):
            [src], line = await repo.read((SOURCE, (source,)), (LINE, (source,)))
            pairs = [(c, dict(c)) for c in line]
            return None, src["rev"], max(src["seq"], now), [_save(c, was, now) for c, was in pairs if _tidy(c, bool(src["can_look_up"]), now)]
        await change(repo, r["source"], plan)
