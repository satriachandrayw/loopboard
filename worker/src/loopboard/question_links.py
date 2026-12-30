"""The link of a question to its task, epic or project (loopboard#108; docs/design-filing-reader.md, Questions).

A question gets its link when it comes in, from what it names (`ingest.link_rule`). `settle` asks that rule again for a while,
because the pull request or item it names is often on the board only later. What names nothing is read by the filing reader
(reader.py). Every link says why it is there and can be undone; what a person linked or undid is never changed again.
"""
import json
from collections import Counter

from . import ask_tasks, moves, writes
from .recompute import recompute_epics

DAY = 86400
WINDOW = 14 * DAY
SEQ = "(select coalesce(max(seq), 0) + 1 from decisions)"
EVENT = "insert into decision_events(decision_id, at, actor, via, kind, payload) "
# A question nobody has linked yet: no task, no epic, and its project is only the asker's guess.
LOOSE = "task_id is null and epic_id is null and link_how in ('project', 'none')"
RULE = {"task": "the agent named it", "text": "its text names it", "card_id": "it names the card", "pr": "it names the pull request or issue",
        "tracker_key": "it names the issue"}


def link_stmts(d, *, task=None, epic=None, project, how, why, actor, via, now, extra=None) -> list:
    """Link the question `d` (id, reply_code, project_key, link_how) to a task or epic (`id`, `key`), or only to `project`, unless it
    has a link by then. The task made from the question follows (ask_tasks). The first statement changes a row only when it took."""
    to = {"project": project["key"], "task": (task or epic or {}).get("key"), "link_how": how}
    frm = {"project": d["project_key"], "task": None, "link_how": d["link_how"]}
    return [
        (f"update decisions set task_id = ?, epic_id = ?, project_id = ?, link_how = ?, updated_at = ?, seq = {SEQ} where id = ? and {LOOSE}",
         (task and task["id"], epic and epic["id"], project["id"], how, now, d["id"])),
        (EVENT + "select ?, ?, ?, ?, 'decision.linked', ? where changes() > 0",
         (d["id"], now, actor, via, json.dumps({"from": frm, "to": to, "who": actor, "why": why, **(extra or {})}, ensure_ascii=False))),
        *(follow_stmts(d["reply_code"], actor=actor, via=via, now=now) if task or epic else ()),
    ]


def follow_stmts(code, *, actor, via, now) -> list:
    return [*ask_tasks.project_stmts([code], actor=actor, via=via, now=now), *ask_tasks.epic_stmts([code], actor=actor, via=via, now=now)]


async def named(repo, rows) -> dict[str, dict]:
    """code -> {task | epic, project, how, why} for the questions among `rows` that name their work, by today's link rule."""
    from .ingest import link_rule, rule_input

    news = {d["reply_code"]: rule_input(d["question"], json.loads(d["options"] or "[]"), d["target"], project_id=d["project_id"],
                                        context=d["context"]) for d in rows}
    if not any(n["tracker_keys"] or n["card_ids"] or n["prs"] or n["targets"] or n["opens"] for n in news.values()):
        return {}
    links, _, keys, _ = await link_rule(repo, news, out=Counter())
    return {code: {kind: {"id": at, "key": keys[code][0]}, "project": {"id": pid, "key": keys[code][1]}, "how": how, "why": news[code]["why"]}
            for code, (kind, at, how, pid) in links.items() if kind}


async def settle(repo, *, now: int) -> int:
    """The cron: link the questions that name work the board knows by now. Those of the last two days once an hour, the
    others of the last two weeks once a day, for each look reads many records."""
    if now % 3600 >= 900:
        return 0
    since = now - (WINDOW if now % DAY < 900 else 2 * DAY)
    rows = await repo.query("select d.id, d.reply_code, d.question, d.options, d.target, d.context, d.project_id, d.link_how, p.key as project_key "
                            f"from decisions d left join projects p on p.id = d.project_id where d.created_at >= ? and {LOOSE}",
                            (since,))
    found = await named(repo, rows)
    stmts = [s for d in rows if (f := found.get(d["reply_code"])) for s in link_stmts(
        d, task=f.get("task"), epic=f.get("epic"), project=f["project"], how=f["how"], why=f["why"], actor="cron", via="cron", now=now)]
    for i in range(0, len(stmts), 400):
        await repo.batch(stmts[i:i + 400])
    if found:
        await _recompute(repo, found, actor="cron", via="cron", now=now)
    return len(found)


async def _recompute(repo, codes, *, actor, via, now, also=()):
    rows = await repo.query("select t.epic_id as mine, coalesce(k.epic_id, d.epic_id) as its from decisions d left join tasks t on t.reply_code = d.reply_code "
                            "left join tasks k on k.id = d.task_id where d.reply_code in (select value from json_each(?))", (json.dumps(sorted(codes)),))
    epics = {e for r in rows for e in r.values()} | set(also)
    await recompute_epics(repo, epics - {None}, actor=actor, via=via, now=now)


async def undo(repo, code: str, *, actor, now) -> None:
    """Take a question off the task or epic it was linked to by itself: back to the project it had. From then on only a person
    links it."""
    d = await writes._one(repo, "select d.*, p.key as project_key, coalesce(t.key, e.key) as at, coalesce(t.epic_id, d.epic_id) as its_epic from decisions d "
                          "left join projects p on p.id = d.project_id left join tasks t on t.id = d.task_id left join epics e on e.id = d.epic_id "
                          "where d.reply_code = ?", (code,), f"decision {code} not found")
    last = await _last_link(repo, d["id"])
    if d["link_how"] == "manual" or d["at"] is None and not (last or {}).get("auto"):
        raise writes.Conflict("nothing linked it by itself")
    before = (last or {}).get("from")
    home = d["project_id"], d["project_key"]
    if before and "project" in before:
        p = await repo.first("select id, key from projects where key = ?", (before["project"],)) or {"id": None, "key": None}
        home = p["id"], p["key"]
    mine = await repo.first(f"select t.id, t.project_id, t.epic_id from decisions d join tasks t on {ask_tasks.MIRROR} where d.id = ?", (d["id"],))
    payload = {"from": {"project": d["project_key"], "task": d["at"], "link_how": d["link_how"]},
               "to": {"project": home[1], "task": None, "link_how": "manual"}, "who": actor, "undo": True}
    stmts = [
        (f"update decisions set task_id = null, epic_id = null, project_id = ?, link_how = 'manual', updated_at = ?, seq = {SEQ} where id = ?",
         (home[0], now, d["id"])),
        (EVENT + "values (?, ?, ?, 'api', 'decision.linked', ?)", (d["id"], now, actor, json.dumps(payload))),
        ("update filing_suggestions set state = 'undone', decided_by = ?, updated_at = ? where subject_type = 'decision' and subject_id = ? "
         "and state = 'auto'", (actor, now, d["id"])),
    ]
    if mine and home[0] is not None and mine["project_id"] != home[0]:
        # Its own task went along to the other project, open: it comes back too.
        stmts += moves.follow_stmts(
            "select id, ? as dst, ? as why, ? as follows from tasks where id = ? and project_id != ? and status in ('todo', 'in_progress', 'review') "
            "and exists (select 1 from events e where e.subject_type = 'task' and e.subject_id = tasks.id and e.kind = 'task.moved' "
            "and json_extract(e.payload, '$.follows') = ?)",
            (home[0], f"the link of {code} was undone", code, mine["id"], home[0], code), actor=actor, via="api", now=now)
    stmts += ask_tasks.epic_stmts([code], actor=actor, via="api", now=now)
    await repo.batch(stmts)
    await _recompute(repo, [code], actor=actor, via="api", now=now, also=(d["its_epic"], mine and mine["epic_id"]))


async def _last_link(repo, did) -> dict | None:
    """The event that gave the question the link it has: a merge or a move of its task only took it along."""
    e = await repo.first("select payload from decision_events where decision_id = ? and kind in ('decision.linked', 'decision.created') "
                         "and json_extract(payload, '$.merged') is null and (json_extract(payload, '$.undo') is null) order by id desc limit 1", (did,))
    return e and json.loads(e["payload"])


# --- what the screens say about it ---

def said(r, events, own=False) -> dict:
    """`link`: why the question is where it is, and whether that can be undone. `r` is a row of reads.DECISIONS_SQL, `events` its newest.
    `own`: the question came on the very record it is about, so there is nothing to undo."""
    at = r["task_key"] or r["epic_key"]
    if r["link_how"] == "manual":
        return {"why": "linked by hand" if at else "a person took it off a task" if any(e["payload"].get("undo") for e in events) else "filed by hand",
                "undo": False}
    if own and at is not None:
        return {"why": "asked on its own record", "undo": False}
    if at is None:
        if r["read_loose"] is None:
            return {"why": "names no task, not read yet", "undo": False}
        return {"why": "about no task" if r["read_loose"] else "a task is suggested", "undo": False}
    for e in events:
        if e["kind"] in ("decision.linked", "decision.created") and not e["payload"].get("merged"):
            why = e["payload"].get("why")
            return {"why": why or RULE.get(r["link_how"], "its source says so"), "undo": True}
    return {"why": RULE.get(r["link_how"], "its source says so"), "undo": True}
