"""The test address of contract-kit/README.md: start clean, move the clock, give a command. Only kit_main.py and the tests use
it. Never in production: the first one deletes everything."""
import json

from loopboard_gateway import commands
from loopboard_gateway.source import Refused, dumps

SKEW = "create table if not exists kit(one integer primary key, skew integer not null)"


async def skew(repo) -> int:
    [there] = await repo.read(("select 1 from sqlite_master where name = 'kit'", ()))
    if not there:
        return 0
    [rows] = await repo.read(("select skew from kit", ()))
    return rows[0]["skew"] if rows else 0


async def hook(repo, name: str, body: dict, now: int) -> dict:
    if name == "reset":
        stmts = [(SKEW, ()), ("insert or replace into kit values (1, 0)", ()), ("delete from actions", ())]
        for source, said in body["connectors"].items():
            stmts += [(f"delete from {t} where source = ?", (source,)) for t in ("messages", "dismissals", "records", "holds", "commands")]
            stmts.append(("insert into sources(source, label, every_minutes, commands, can_look_up, created_at) values (?, ?, ?, ?, ?, 0) "
                          "on conflict(source) do update set commands = excluded.commands, can_look_up = excluded.can_look_up, "
                          "switched_on = 1, seq = 0, listed_at = null, report_started = null",
                          (source, said["name"], said["every_minutes"], dumps(said["commands"]), int(said.get("can_look_up", False)))))
        await repo.write(stmts)
        return {}
    if name == "clock":
        await repo.write([("update kit set skew = skew + ?", (body["advance_seconds"] * 1000,))])
        return {}
    if name == "command":
        return await commands.give(repo, body["connector"], body["command"], now)
    raise Refused(404, "unknown_path", "no such path")


async def answer(repo, name: str, raw: bytes, now: int) -> tuple[int, dict]:
    try:
        return 200, await hook(repo, name, json.loads(raw), now)
    except Refused as e:
        return e.status, e.body
