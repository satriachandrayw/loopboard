"""Passing stored messages on to the board, and what is done every minute.

The board answers for each message by itself, and remembers per record the last one it used (`seq`), so passing a message on
twice does nothing. That makes this side simple: a message stays `waiting` until the board has said what became of it."""
import asyncio
import json
import time

from . import commands
from .source import dumps

BATCH = 20
CALL_SECONDS, PROBE_SECONDS = 40, 10
RETRY = (60, 300, 900, 3600, 21600)  # seconds until the next try after the first, second, ... failure
GRACE = 30_000  # ms the minute check leaves a new message to the request that brought it
KEEP = 30 * 86_400_000  # ms a used message stays
CLEAN_CHUNK = 2000

BATCH_CHARS = 2_000_000
# At most BATCH messages, and no more after the first than fit in one call.
DUE = ("select * from (select *, sum(length(body)) over (order by due, seq) as so_far from (select id, subject, version, type, seq, at, tries, due, body "
       "from messages where source = ? and state = 'waiting' and due <= ? order by due, seq limit ?)) "
       f"where so_far <= {BATCH_CHARS} or so_far = length(body) order by due, seq")
# The board shows an action only when the source declared that command.
DECLARED = "select commands from sources where source = ?"
USED = "update messages set state = 'used' where source = ? and state = 'waiting' and id in (select value from json_each(?))"
AGAIN = "update messages set tries = tries + 1, due = ?, reason = ? where source = ? and state = 'waiting' and id = ?"
# Only one message about a thing is shown as set aside: the newest.
OLDER_ASIDE = ("update messages set state = 'used' where source = ? and subject = ? and state = 'aside' and seq < ? "
               "and (version is null or ? is null or version <= ?)")
# One the board refused while a newer one about the same thing was already on its way: that one solves it.
SOLVED = ("update messages set state = 'used' where source = ? and state = 'aside' and aside_by = 'board' and exists ("
          "select 1 from json_each(?) j where json_extract(j.value, '$[0]') = messages.subject and json_extract(j.value, '$[1]') > messages.seq)")
# Straight to `dismissed` when somebody dismissed this fault before (the same rule as Desk._dismissed).
ASIDE = ("update messages set state = case when exists (select 1 from dismissals d where d.source = messages.source and "
         "d.subject = messages.subject and case when d.version is null or messages.version is null then d.reason = ?1 "
         "else messages.version <= d.version end) then 'dismissed' else 'aside' end, tries = tries + 1, reason = ?1, aside_by = 'board', aside_at = ?2 "
         "where source = ?3 and state = 'waiting' and id = ?4")
# The board used something about these: a fault without a version is over (intake.OVER).
OVER = "delete from dismissals where source = ? and version is null and subject in (select json_extract(value, '$[0]') from json_each(?))"
CLEAN = ("delete from messages where (source, id) in (select source, id from messages where state in ('used', 'dismissed') "
         "and case state when 'dismissed' then aside_at else at end < ? limit ?)")


class BoardDown(Exception):
    """The board does not take anything now. Everything waits, and no try is used up."""


def _for_board(row: dict) -> dict:
    m = json.loads(row["body"])
    part = {k: m[k] for k in ("record", "run", "close") if k in m}
    return {"id": row["id"], "seq": row["seq"], "at": row["at"] // 1000, "type": row["type"], **part}


async def _call(board, source: str, rows: list[dict], declared: list[str]) -> dict[str, dict]:
    text = await asyncio.wait_for(board.take_in(dumps({"source": source, "commands": declared, "messages": [_for_board(r) for r in rows]})), CALL_SECONDS)
    got = {r["id"]: r for r in json.loads(text)["results"]}
    if got.keys() != {r["id"] for r in rows}:
        raise ValueError("the board did not answer for every message")
    return got


async def _stands(board) -> bool:
    """Whether the board can write at all, so that a failure is about the message and not about the board."""
    try:
        return await asyncio.wait_for(board.probe(), PROBE_SECONDS) == "ok"
    except Exception:  # noqa: BLE001 - any failure means the same here
        return False


async def _ask(board, source: str, rows: list[dict], declared: list[str]) -> dict[str, dict]:
    """What the board says about each message. A call that breaks while the board stands is made again one message at a
    time, so that the one that breaks it is found and the others go through."""
    try:
        got = await _call(board, source, rows, declared)
    except Exception as e:  # noqa: BLE001 - the binding raises its own types
        if not await _stands(board):
            raise BoardDown(str(e)[:200]) from None
        if len(rows) == 1:
            return {rows[0]["id"]: {"result": "failed", "reason": f"the board stopped on it: {type(e).__name__} {e}"[:300]}}
        got = {}
        for r in rows:
            got |= await _ask(board, source, [r], declared)
        return got
    if any(r["result"] == "failed" for r in got.values()) and not await _stands(board):
        raise BoardDown("the board cannot write")
    return got


def _settle(source: str, rows: list[dict], got: dict[str, dict], now: int) -> list:
    done, stmts = [], []
    for r in rows:
        said = got[r["id"]]
        reason = (said.get("reason") or "no reason given")[:300]
        if said["result"] in ("applied", "already"):
            done.append(r["id"])
        elif said["result"] == "refused" or r["tries"] >= len(RETRY):
            if said["result"] != "refused":
                reason = f"tried {r['tries'] + 1} times: {reason}"[:300]
            stmts += [(OLDER_ASIDE, (source, r["subject"], r["seq"], r["version"], r["version"])), (ASIDE, (reason, now, source, r["id"]))]
        else:
            stmts.append((AGAIN, (now + RETRY[r["tries"]] * 1000, reason, source, r["id"])))
    if done:
        used = [[r["subject"], r["seq"]] for r in rows if r["id"] in set(done)]
        stmts = [(USED, (source, dumps(done))), *stmts, (SOLVED, (source, dumps(used))), (OVER, (source, dumps(used)))]
    return stmts


async def pass_on(repo, board, source: str, *, clock, seconds: float, grace: int = 0) -> int:
    """Pass on what is due for one source, oldest first, until nothing is left or the time is up. Returns how many the
    board answered for. Raises BoardDown."""
    end, n = time.monotonic() + seconds, 0
    while time.monotonic() < end:
        rows, said = await repo.read((DUE, (source, clock() - grace, BATCH)), (DECLARED, (source,)))
        if not rows:
            break
        got = await _ask(board, source, rows, json.loads(said[0]["commands"]))
        await repo.write(_settle(source, rows, got, clock()))
        n += len(rows)
    return n


async def every_minute(repo, board, *, clock, seconds: float = 45) -> dict:
    """Each source by itself and all at once, so a slow or failing one holds up nobody."""
    now = clock()
    [rows] = await repo.read((
        "select source, exists(select 1 from messages m where m.source = s.source and m.state = 'waiting' and m.due <= ?) as due "
        "from sources s", (now - GRACE,)))
    due = [r["source"] for r in rows if r["due"]]
    jobs = {s: pass_on(repo, board, s, clock=clock, seconds=seconds, grace=GRACE) for s in due} if board is not None else {}
    said = dict(zip(jobs, await asyncio.gather(*jobs.values(), return_exceptions=True)))
    await commands.tidy_all(repo, now)
    minute = now // 60_000 % 1440
    if minute // 60 == 18 and minute % 15 == 0:  # four chances in the night; the later ones find nothing
        await clean(repo, now)
    return said


async def clean(repo, now: int) -> int:
    """Used messages go after 30 days, and dismissed ones 30 days after that. A waiting one, or one set aside, never does."""
    gone = 0
    for _ in range(100):
        [n] = await repo.write([(CLEAN, (now - KEEP, CLEAN_CHUNK))])
        gone += n
        if n < CLEAN_CHUNK:
            break
    return gone
