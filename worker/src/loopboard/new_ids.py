"""A record that got another id at its source: an item handed to another bot, say (`former_ids`, GitHub issue #90).

The source sends the record under its id of now and names the ids it may have had. What is stored under one of those is the
same record, so it goes on under the id of now, with its task, lines and history: a task never has two of it. Only a record
that arrives does this. One that is missing from a list, or whose list could not be read, changes nothing.

Where both ids are stored already, the record with the task stays and the other is taken off the board (GONE): it keeps
its row and the lines the first one has too, but no task, so nothing waits on it."""
import json

from . import empty_tasks
from .model import parse_ts

GONE = "moved"  # `raw_status` of a row that is only what is left of a record that goes on in another one
ROWS_SQL = ("select i.* from (select distinct value from json_each(?)) j cross join items i on i.source = ? "
            "and i.external_id = j.value")
EVENT = ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
         "values (?, ?, ?, 'item', ?, 'item.updated', ?)")
OFF = {"status_category": "canceled", "raw_status": GONE, "waiting_on": None, "blocked_reason": None, "next_step": None,
       "filing": "ignored", "task_id": None, "epic_id": None, "issue_ref": None}


# What the gateway keeps beside a record's own row, by the name the board knows it by.
BESIDE = ("record_addresses", "record_links", "record_answers", "record_asks", "record_waits")


def leave_stmts(source: str, names) -> list:
    """These records are sent the old way again, so nothing of what the gateway said of them counts any more."""
    return [(f"delete from {t} where source = ? and record in (select value from json_each(?))", (source, json.dumps(sorted(names)))) for t in BESIDE]


async def take_over(repo, items, *, source: str, touched: set, actor: str, via: str, now: int, gateway: bool = False) -> int:
    """How many records moved to the id one of `items` has now, written before anything else reads the board, so the rest
    of the ingest finds each under that id. `touched` gets the epics whose tasks moved with them. One select, only when
    some item names a former id, and one batch, only when something is stored under it."""
    sent = {it.external_id for it in items}
    former = {f: it for it in items for f in it.former_ids or () if f not in sent}
    if not former:
        return 0
    rows = await repo.query(ROWS_SQL, (json.dumps(sorted(former.keys() | {it.external_id for it in former.values()})), source))
    state = {r["external_id"]: r for r in rows}
    stmts, n, renamed = [], 0, {}
    for was, it in sorted(former.items()):
        old, ext, have = state.get(was), it.external_id, state.get(it.external_id)
        if old is None or old["raw_status"] == GONE:
            continue
        if not gateway and parse_ts(it.last_activity_at) < max(old["last_activity_at"], have["last_activity_at"] if have else 0):
            continue  # an older message must not take back a record that has moved on since
        n += 1
        renamed[f"{source}:{was}"] = f"{source}:{ext}"
        if old["record_kind"]:  # the record that brings the new name has all of this with it
            stmts += leave_stmts(source, [was])
        keep, spare = old, have
        if have is not None and have["task_id"] and not old["task_id"]:
            keep, spare = have, old
        if spare is not None:
            if keep is old:  # the two ids change places; `moved:<n>` is free, for no source has such an id
                stmts += [_rename(spare, f"moved:{spare['id']}"), _rename(keep, ext)]
            cols = {"external_id": was, **OFF, "updated_at": now}
            said = {k: {"from": spare[k], "to": cols[k]} for k in ("status_category", "raw_status", "task_id", "filing")
                    if spare[k] != cols[k]}
            stmts += [
                (f"update items set {', '.join(f'{k} = ?' for k in cols)} where id = ?", (*cols.values(), spare["id"])),
                # A line both have stays with the row that is taken off; each other one moves along.
                ("update or ignore progress set item_id = ? where item_id = ?", (keep["id"], spare["id"])),
                ("update tasks set origin_item_id = ? where origin_item_id = ? and id = ?", (keep["id"], spare["id"], keep["task_id"])),
                (EVENT, (now, actor, via, spare["id"], json.dumps({**said, "goes_on_as": keep["id"]}))),
            ]
            if spare["task_id"] != keep["task_id"]:
                stmts += empty_tasks.cancel_stmts(spare["task_id"], to_id=keep["task_id"], item={**spare, "external_id": ext},
                                                  actor=actor, via=via, now=now)
        else:
            stmts.append(_rename(keep, ext))
        stmts.append((EVENT, (now, actor, via, keep["id"], json.dumps({"record": {"from": was, "to": ext}}))))
        touched.update(r["epic_id"] for r in (keep, spare) if r and r["epic_id"])
        state[ext] = {**keep, "external_id": ext}
    if renamed:  # a question's answer, and a message not delivered yet, goes to the record as it is called now
        ids = json.dumps(renamed)
        stmts += [(f"update {table} set target = (select j.value from json_each(?) j where j.key = {table}.target) "
                   f"where target in (select key from json_each(?)){only}", (ids, ids))
                  for table, only in (("decisions", ""), ("runner_messages", " and delivered_at is null"))]
        await repo.batch(stmts)
    return n


def _rename(row: dict, ext: str) -> tuple:
    return "update items set external_id = ? where id = ?", (ext, row["id"])
