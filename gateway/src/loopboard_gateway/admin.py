"""What the board may ask: how each source stands, and what a person or an agent decides on the Sources page."""
import json

from . import intake
from .source import Refused, change, dumps

SHOWN, HELD_SHOWN = 50, 500  # set-aside messages and held records named per source


async def overview(repo) -> dict:
    sources, waiting, asides, holds = await repo.read(
        ("select source, label, every_minutes, switched_on from sources order by source", ()),
        ("select source, count(*) as n, min(at) as since from messages where state = 'waiting' group by source", ()),
        # The title alone: a body can be large. A body that was cut because nothing can use it is no JSON.
        ("select m.source, m.id, m.type, m.subject, m.reason, m.aside_by, m.aside_at, w.n, "
         "case when json_valid(m.body) then json_extract(m.body, '$.record.title') end as title from (select source, id, "
         "row_number() over (partition by source order by aside_at desc, seq desc) as i, count(*) over (partition by source) as n "
         "from messages where state = 'aside') w join messages m on m.source = w.source and m.id = w.id where w.i <= ? "
         "order by m.source, w.i", (SHOWN,)),
        ("select source, code, at, open_records, json_array_length(ids) as n, ids from holds", ()))
    wait, hold = {w["source"]: w for w in waiting}, {h["source"]: h for h in holds}
    out = []
    for s in sources:
        name = s["source"]
        mine = [a for a in asides if a["source"] == name]
        one = {"name": name, "label": s["label"], "every_minutes": s["every_minutes"], "switched_on": bool(s["switched_on"]),
               "waiting": wait[name]["n"] if name in wait else 0,
               "waiting_since": wait[name]["since"] // 1000 if name in wait else None,
               "set_aside_total": mine[0]["n"] if mine else 0,
               "set_aside": [_shown(a) for a in mine]}
        if h := hold.get(name):
            one["held"] = {"code": h["code"], "at": h["at"] // 1000, "records": h["n"], "open_records": h["open_records"],
                           "ids": json.loads(h["ids"])[:HELD_SHOWN]}
        out.append(one)
    return {"sources": out}


def _shown(a: dict) -> dict:
    title = a["title"]
    return {"id": a["id"], "record": a["subject"][2:] if a["subject"].startswith("r:") else None, "type": a["type"],
            "title": title[:300] if isinstance(title, str) and title.strip() else None,
            "reason": a["reason"], "by": a["aside_by"], "at": a["aside_at"] // 1000}


async def _source(repo, source: str) -> None:
    [rows] = await repo.read(("select 1 from sources where source = ?", (source,)))
    if not rows:
        raise Refused(404, "unknown_source", "the gateway has no such source")


def _log(now: int, source: str, who: str, what: str, detail: str):
    return "insert into actions(at, source, who, what, detail) values (?, ?, ?, ?, ?)", (now, source, who[:100], what, detail[:300])


async def try_again(repo, source: str, mid: str, *, who: str, now: int) -> str:
    """Try a set-aside message once more: one the board refused goes to the board again, one the gateway could not use is
    read again as if it had just come. Returns `waiting`, `used` or `aside`."""
    await _source(repo, source)

    async def plan():
        [rows] = await repo.read(("select body, aside_by, state from messages where source = ? and id = ?", (source, mid)))
        if not rows or rows[0]["state"] != "aside":
            raise Refused(409, "not_set_aside", "it is not set aside any more")
        try:
            raw = json.loads(rows[0]["body"])
        except ValueError:
            raw = None  # only a part of it was kept, because it can never be used
        log = _log(now, source, who, "try_again", mid)
        if rows[0]["aside_by"] == "board":
            [[src]] = await repo.read((intake.SOURCE, (source,)))
            return "waiting", src["rev"], max(src["seq"], now), [
                ("update messages set state = 'waiting', tries = 0, due = ? where source = ? and id = ? and state = 'aside'", (now, source, mid)), log]
        m = intake.Message(raw)
        if raw is None:
            return "aside", 0, 0, []
        m.key = mid
        d, _ = await intake.desk(repo, source, [m], now)
        answer = d.keep(m, again=True)
        return {"accepted": "waiting", "older": "used", "set_aside": "aside"}[answer["status"]], d.rev, d.seq, [*d.finish(), log]
    return await change(repo, source, plan)


async def dismiss(repo, source: str, mid: str, *, who: str, now: int) -> dict:
    """Take a set-aside message off the page. The board is not told, and what the gateway holds of the record stays, so a newer
    version arrives as always. The same fault again stays off the page too (`dismissals`)."""
    await _source(repo, source)

    async def plan():
        [src], rows = await repo.read((intake.SOURCE, (source,)), (
            "select subject, version from messages where source = ? and id = ? and state = 'aside'", (source, mid)))
        if not rows:
            raise Refused(409, "not_set_aside", "it is not set aside any more")
        subject, version = rows[0]["subject"], rows[0]["version"]
        return {"state": "dismissed"}, src["rev"], max(src["seq"], now), [
            ("insert into dismissals(source, subject, version, reason, aside_by) select source, subject, version, reason, aside_by "
             "from messages where source = ? and id = ? and state = 'aside' on conflict(source, subject) do update set "
             "version = excluded.version, reason = excluded.reason, aside_by = excluded.aside_by", (source, mid)),
            # An older version of the same record that is set aside too goes with it.
            ("update messages set state = 'dismissed', aside_at = ? where source = ? and subject = ? and state = 'aside' "
             "and (id = ? or version <= ?)", (now, source, subject, mid, version)),
            _log(now, source, who, "dismiss", mid)]
    return await change(repo, source, plan)


async def switches(repo) -> dict:
    """Which sources are switched on, for the board's own answer to what is quiet."""
    [rows] = await repo.read(("select source, switched_on from sources", ()))
    return {"sources": {r["source"]: bool(r["switched_on"]) for r in rows}}


async def state_of(repo, source: str, mid: str) -> dict:
    [rows] = await repo.read(("select state, reason from messages where source = ? and id = ?", (source, mid)))
    return {"state": rows[0]["state"], "reason": rows[0]["reason"]} if rows else {"state": "used", "reason": None}


async def held(repo, source: str, code: str, action: str, *, who: str, now: int) -> dict:
    """Let a held listing through (`close`), or drop it (`keep`). `code` stands for exactly the records that were shown."""
    if action not in ("close", "keep"):
        raise Refused(422, "wrong_format", "action must be `close` or `keep`")
    await _source(repo, source)

    async def plan():
        [src], holds, all_open = await repo.read(
            (intake.SOURCE, (source,)), ("select code, before, ids from holds where source = ?", (source,)),
            (intake.RECORDS + "and is_open = 1", (source,)))
        if not holds or holds[0]["code"] != code:
            raise Refused(409, "changed", "the held records changed since they were shown; look again")
        d = intake.Desk(source, now, src, all_open, [], None, [])
        # One that changed since is there, whatever the listing said.
        ids = [i for i in json.loads(holds[0]["ids"]) if i in d.records and d.records[i]["at"] <= holds[0]["before"]]
        stmts = [("delete from holds where source = ?", (source,)), _log(now, source, who, f"held_{action}", f"{len(ids)} records, {code}")]
        if action == "keep" or not ids:
            return {"closed": 0}, d.rev, d.seq, stmts
        d.seq += 1
        d.close(ids)
        body = dumps({"type": "listing", "close": ids})
        # An id of its own, longer than any a connector may use.
        stmts.append((intake.STORE, (source, f"gateway-close:{code}:{d.seq:064d}", "listing", "listing", None, d.seq, now, body,
                                     dumps({"status": "accepted", "closed": len(ids)}), "waiting", now, None, None, None)))
        return {"closed": len(ids)}, d.rev, d.seq, [*stmts, *d.finish()]
    return await change(repo, source, plan)
