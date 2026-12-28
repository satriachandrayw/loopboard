"""Auto-filing run, records, owner actions and the read (docs/design-auto-filing.md).

`run` is called by the cron under AUTO_FILING (`off`, `suggest`, `auto`): seven selects, then write
batches and one epic recompute. `plan` is its pure core, also used by the dry-run script.
"""
import json
from dataclasses import dataclass, field

from . import epic_evidence, issue_links, kinds, record_links, writes
from .autofile_match import TOP, Match, corpus, effective, item_candidate, match_items, match_tasks
from .model import OPEN_CATEGORIES
from .recompute import recompute_epics

ACTOR = "auto-file"
VIA = "auto"
MODES = ("suggest", "auto")
MAX_AUTO = 100  # auto-filings per run
WRITE_CHUNK = 400  # statements per batch
RECENT_SECONDS = 14 * 86400
NO_AUTO = ("auto", "undone", "moved")  # a subject with one of these is never filed automatically again
NO_SUGGEST = ("dismissed", "undone", "moved")  # a pair with one of these is never suggested again

TASKS_SQL = ("select id, project_id, epic_id, key, summary, refs, status, question, created_at, no_epic from tasks "
             "where status != 'canceled'")
ITEMS_SQL = ("select id, source, external_id, record_kind, project_id, task_id, filing, title, status_category, merged_at, "
             "live_at, last_activity_at, branch, closes, issue_ref, named_key, created_at from items "
             f"where filing != 'ignored' and {kinds.sql_filed_by_text('items')}")
EPICS_SQL = "select id, project_id, key, title, goal, manual_column, board_column from epics"
# The texts that may say something about the epic of a task without one (epic_evidence.py): a few KB, not every text.
TEXTS_SQL = ("select i.id, i.body from tasks t join items i on i.task_id = t.id where t.epic_id is null "
             "and t.status in ('todo', 'in_progress', 'review') and t.question is null and i.filing != 'ignored' "
             "and i.status_category != 'canceled' and (i.body like '%epic%' "
             f"or {kinds.sql_not('i', 'change')} and (i.body like '%part of%' or i.body like '%issue%'))")
OLD_KEYS_SQL = "select old_key, subject_id from key_redirects where subject_type = 'epic'"
RECORDS_SQL = ("select id, subject_type, subject_id, target_type, target_id, score, rank, sure, reasons, state "
               "from filing_suggestions")
EVENT = "insert into events(at, actor, via, subject_type, subject_id, kind, payload) "


@dataclass
class Auto:
    subject_type: str
    subject_id: int
    target_id: int
    match: Match
    epic_id: int | None = None  # items: the task's epic after this run's task moves
    project_id: int | None = None


@dataclass
class Plan:
    autos: list[Auto] = field(default_factory=list)
    # (subject_type, subject_id, target_type, target_id) -> (score, rank, sure, reasons)
    open_rows: dict = field(default_factory=dict)
    moved: list[int] = field(default_factory=list)  # auto records whose subject was moved by hand
    item_matches: dict = field(default_factory=dict)
    task_matches: dict = field(default_factory=dict)
    sure_items: int = 0
    sure_tasks: int = 0
    fits_none: list[int] = field(default_factory=list)  # tasks whose records say that they fit no epic


def _visible(i) -> bool:
    """An item the Unfiled screen lists: open and not live."""
    return effective(i) in OPEN_CATEGORIES and not i.get("live_at")


def plan(tasks, items, epics, records, *, mode: str, max_auto: int | None = None, waiting=frozenset(),
         texts=None, old_keys=None) -> Plan:
    """`waiting`: ids of items left alone, because their own issue will name their task (issue_links.waiting_items).
    `texts` and `old_keys`: what epic_evidence.find reads."""
    max_auto = MAX_AUTO if max_auto is None else max_auto
    idfs = corpus(tasks, items)
    im = match_items(items, tasks, idfs=idfs)
    tm = match_tasks(tasks, epics, items, idfs=idfs)
    said = epic_evidence.find(tasks, epics, items, texts or {}, by_text=tm, old_keys=old_keys)
    fits = {t["id"] for t in tasks if t.get("no_epic") == 1} | set(said.fits_none)
    tm = {**{tid: ms for tid, ms in tm.items() if tid not in fits}, **said.matches}
    p = Plan(item_matches=im, task_matches=tm, fits_none=said.fits_none if mode == "auto" else [])
    no_auto, blocked = set(), set()
    task_by_id = {t["id"]: t for t in tasks}
    item_by_id = {i["id"]: i for i in items}
    for r in records:
        subject = (r["subject_type"], r["subject_id"])
        if r["state"] in NO_AUTO:
            no_auto.add(subject)
        if r["state"] in NO_SUGGEST:
            blocked.add((*subject, r["target_type"], r["target_id"]))
        if r["state"] == "auto":
            at = (item_by_id.get(r["subject_id"], {}).get("task_id") if r["subject_type"] == "item"
                  else task_by_id.get(r["subject_id"], {}).get("epic_id"))
            if at != r["target_id"]:
                p.moved.append(r["id"])

    def allowed(stype, sid, ttype, ms):
        return [m for m in ms if (stype, sid, ttype, m.target_id) not in blocked]

    new_epic: dict[int, int] = {}
    for tid in sorted(tm):
        ms = allowed("task", tid, "epic", tm[tid])
        if not ms:
            continue
        p.sure_tasks += ms[0].sure
        if mode == "auto" and ms[0].sure and ("task", tid) not in no_auto and len(p.autos) < max_auto:
            p.autos.append(Auto("task", tid, ms[0].target_id, ms[0]))
            new_epic[tid] = ms[0].target_id
            continue
        for rank, m in enumerate(ms[:TOP], 1):
            p.open_rows[("task", tid, "epic", m.target_id)] = (m.score, rank, int(m.sure), m.reasons)
    for iid in sorted(im):
        if iid in waiting:
            continue
        it = item_by_id[iid]
        ms = allowed("item", iid, "task", im[iid])
        if not ms:
            continue
        p.sure_items += ms[0].sure
        if mode == "auto" and ms[0].sure and ("item", iid) not in no_auto and len(p.autos) < max_auto:
            t = task_by_id[ms[0].target_id]
            p.autos.append(Auto("item", iid, t["id"], ms[0], epic_id=new_epic.get(t["id"], t["epic_id"]),
                                project_id=t["project_id"]))
            continue
        if _visible(it):
            for rank, m in enumerate(ms[:TOP], 1):
                p.open_rows[("item", iid, "task", m.target_id)] = (m.score, rank, int(m.sure), m.reasons)
    return p


def _record_upsert(a: Auto, now) -> tuple:
    """The `auto` record, written only when the filing took (the subject now sits on the target)."""
    ttype = "task" if a.subject_type == "item" else "epic"
    check = ("exists (select 1 from items where id = ? and task_id = ?)" if a.subject_type == "item"
             else "exists (select 1 from tasks where id = ? and epic_id = ?)")
    return (
        "insert into filing_suggestions(subject_type, subject_id, target_type, target_id, score, rank, sure, "
        "reasons, state, decided_by, created_at, updated_at) "
        f"select ?, ?, ?, ?, ?, 1, 1, ?, 'auto', ?, ?, ? where {check} "
        "on conflict(subject_type, subject_id, target_type, target_id) do update set state = 'auto', "
        "score = excluded.score, rank = 1, sure = 1, reasons = excluded.reasons, decided_by = excluded.decided_by, "
        "updated_at = excluded.updated_at",
        (a.subject_type, a.subject_id, ttype, a.target_id, a.match.score, json.dumps(a.match.reasons), ACTOR, now,
         now, a.subject_id, a.target_id))


def _auto_stmts(a: Auto, *, keys, now) -> list:
    payload = {"auto": True, "score": a.match.score, "reasons": a.match.reasons}
    if a.subject_type == "task":
        payload = {"epic_key": {"from": None, "to": keys["epic"][a.target_id]}, **payload}  # only a task with no epic
        return [
            ("update tasks set epic_id = ?, updated_at = ? where id = ? and epic_id is null",
             (a.target_id, now, a.subject_id)),
            (EVENT + "select ?, ?, ?, 'task', id, 'task.updated', ? from tasks where id = ? and changes() > 0",
             (now, ACTOR, VIA, json.dumps(payload), a.subject_id)),
            ("update items set epic_id = ?, filing = 'epic', updated_at = ? where task_id = ? "
             "and filing in ('epic', 'standalone') and exists (select 1 from tasks where id = ? and epic_id = ?)",
             (a.target_id, now, a.subject_id, a.subject_id, a.target_id)),
            _record_upsert(a, now),
            ("delete from filing_suggestions where subject_type = 'task' and subject_id = ? and state = 'open'",
             (a.subject_id,)),
        ]
    filing = "epic" if a.epic_id else "standalone"
    payload = {"task_key": keys["task"][a.target_id], **payload}
    return [
        ("update items set task_id = ?, epic_id = ?, project_id = ?, filing = ?, updated_at = ? "
         "where id = ? and filing = 'unfiled'", (a.target_id, a.epic_id, a.project_id, filing, now, a.subject_id)),
        (EVENT + "select ?, ?, ?, 'item', id, 'item.linked', ? from items where id = ? and changes() > 0",
         (now, ACTOR, VIA, json.dumps(payload), a.subject_id)),
        _record_upsert(a, now),
        ("delete from filing_suggestions where subject_type = 'item' and subject_id = ? and state = 'open'",
         (a.subject_id,)),
    ]


def _fits_none_stmts(tid, now) -> list:
    payload = {"no_epic": {"from": None, "to": True}, "why": "its source says `Epic: none`"}
    return [
        ("update tasks set no_epic = 1, updated_at = ? where id = ? and epic_id is null and no_epic is null", (now, tid)),
        (EVENT + "select ?, ?, ?, 'task', ?, 'task.updated', ? where changes() > 0", (now, ACTOR, VIA, tid, json.dumps(payload))),
    ]


def _sync_open(p: Plan, records, now) -> list:
    """Statements that make the stored open rows equal the plan's (insert, update, delete)."""
    have = {(r["subject_type"], r["subject_id"], r["target_type"], r["target_id"]): r
            for r in records if r["state"] == "open"}
    taken = {(r["subject_type"], r["subject_id"], r["target_type"], r["target_id"])
             for r in records if r["state"] != "open"}
    stmts = []
    for k, r in have.items():
        if k not in p.open_rows:
            stmts.append(("delete from filing_suggestions where id = ? and state = 'open'", (r["id"],)))
    for k, (score, rank, sure, reasons) in p.open_rows.items():
        r = have.get(k)
        body = json.dumps(reasons)
        if r is None:
            if k in taken:
                continue
            stmts.append(("insert into filing_suggestions(subject_type, subject_id, target_type, target_id, score, "
                          "rank, sure, reasons, state, created_at, updated_at) values (?, ?, ?, ?, ?, ?, ?, ?, 'open', "
                          "?, ?) on conflict(subject_type, subject_id, target_type, target_id) do nothing",
                          (*k, score, rank, sure, body, now, now)))
        elif (round(r["score"], 3), r["rank"], r["sure"], r["reasons"]) != (round(score, 3), rank, sure, body):
            stmts.append(("update filing_suggestions set score = ?, rank = ?, sure = ?, reasons = ?, updated_at = ? "
                          "where id = ? and state = 'open'", (score, rank, sure, body, now, r["id"])))
    return stmts


async def run(repo, *, now: int, mode: str | None) -> dict:
    mode = (mode or "").strip().lower()
    if mode not in MODES:
        return {"mode": "off"}
    tasks = await repo.query(TASKS_SQL)
    items = await repo.query(ITEMS_SQL)
    named = await record_links.closing(repo)
    items = [{**i, "closes_refs": named[ref]} if (ref := f"{i['source']} {i['external_id']}") in named else i for i in items]
    epics = await repo.query(EPICS_SQL)
    records = await repo.query(RECORDS_SQL)
    texts = {r["id"]: r["body"] for r in await repo.query(TEXTS_SQL)}
    old_keys = {r["old_key"]: r["subject_id"] for r in await repo.query(OLD_KEYS_SQL)}
    p = plan(tasks, items, epics, records, mode=mode, waiting=issue_links.waiting_items(items, now=now),
             texts=texts, old_keys=old_keys)
    keys = {"task": {t["id"]: t["key"] for t in tasks}, "epic": {e["id"]: e["key"] for e in epics}}
    stmts = [("update filing_suggestions set state = 'moved', updated_at = ? where id = ? and state = 'auto'",
              (now, rid)) for rid in p.moved]
    # Task moves first, so the items filed to those tasks in this run already carry the new epic.
    for a in sorted(p.autos, key=lambda a: a.subject_type != "task"):
        stmts += _auto_stmts(a, keys=keys, now=now)
    for tid in p.fits_none:
        stmts += _fits_none_stmts(tid, now)
    stmts += _sync_open(p, records, now)
    for n in range(0, len(stmts), WRITE_CHUNK):
        await repo.batch(stmts[n:n + WRITE_CHUNK])
    touched = {a.target_id for a in p.autos if a.subject_type == "task"} | {
        a.epic_id for a in p.autos if a.subject_type == "item" and a.epic_id}
    if touched:
        await recompute_epics(repo, touched, actor=ACTOR, via=VIA, now=now)
    autos = [a.subject_type for a in p.autos]
    return {"mode": mode, "items_filed": autos.count("item"), "tasks_filed": autos.count("task"),
            "items_sure": p.sure_items, "tasks_sure": p.sure_tasks,
            "item_suggestions": len({k[1] for k in p.open_rows if k[0] == "item"}),
            "task_suggestions": len({k[1] for k in p.open_rows if k[0] == "task"}), "moved": len(p.moved),
            "fits_no_epic": len(p.fits_none)}


# --- owner actions ---

async def _record(repo, suggestion_id):
    row = await repo.first("select * from filing_suggestions where id = ?", (suggestion_id,))
    if row is None:
        raise writes.NotFound(f"suggestion {suggestion_id} not found")
    return row


async def _set_state(repo, row, state, actor, now):
    await repo.batch([("update filing_suggestions set state = ?, decided_by = ?, updated_at = ? where id = ?",
                       (state, actor, now, row["id"]))])


async def accept(repo, *, suggestion_id, actor, now) -> dict:
    """File the subject to the suggested target: the item links to the task, the task moves into the epic."""
    row = await _record(repo, suggestion_id)
    if row["state"] != "open":
        raise writes.Conflict(f"suggestion {suggestion_id} is {row['state']}")
    if row["subject_type"] == "item":
        item = await repo.first("select * from items where id = ?", (row["subject_id"],))
        task = await repo.first("select key from tasks where id = ?", (row["target_id"],))
        if item is None or task is None:
            raise writes.NotFound("item or task not found")
        if item["filing"] != "unfiled":
            raise writes.Conflict("the item is already filed")
        await writes.link_item(repo, item_id=item["id"], task_key=task["key"], actor=actor, now=now)
    else:
        task = await repo.first("select * from tasks where id = ?", (row["subject_id"],))
        if task is None:
            raise writes.NotFound("task not found")
        if task["epic_id"] is not None:
            raise writes.Conflict("the task already has an epic")
        await writes._move_task(repo, task, row["target_id"], actor=actor, now=now)
    await repo.batch([
        ("update filing_suggestions set state = 'accepted', decided_by = ?, updated_at = ? where id = ?",
         (actor, now, row["id"])),
        ("delete from filing_suggestions where subject_type = ? and subject_id = ? and state = 'open'",
         (row["subject_type"], row["subject_id"])),
    ])
    return await _record(repo, suggestion_id)


async def dismiss(repo, *, suggestion_id, actor, now) -> dict:
    row = await _record(repo, suggestion_id)
    if row["state"] != "open":
        raise writes.Conflict(f"suggestion {suggestion_id} is {row['state']}")
    await _set_state(repo, row, "dismissed", actor, now)
    return await _record(repo, suggestion_id)


async def undo(repo, *, suggestion_id, actor, now) -> dict:
    """Put an auto-filed subject back where it was; refused (409, record `moved`) when it was moved since."""
    row = await _record(repo, suggestion_id)
    if row["state"] != "auto":
        raise writes.Conflict(f"suggestion {suggestion_id} is {row['state']}, not an auto-filing")
    if row["subject_type"] == "item":
        item = await repo.first("select * from items where id = ?", (row["subject_id"],))
        if item is None or item["task_id"] != row["target_id"]:
            await _set_state(repo, row, "moved", ACTOR, now)
            raise writes.Conflict("the item was moved since")
        await writes.unlink_item(repo, item_id=item["id"], actor=actor, now=now)
    else:
        task = await repo.first("select * from tasks where id = ?", (row["subject_id"],))
        if task is None or task["epic_id"] != row["target_id"]:
            await _set_state(repo, row, "moved", ACTOR, now)
            raise writes.Conflict("the task was moved since")
        await writes._move_task(repo, task, None, actor=actor, now=now, extra={"undo": row["id"]})
    await _set_state(repo, row, "undone", actor, now)
    return await _record(repo, suggestion_id)


# --- read ---

ITEM_ROWS = (
    "select s.id, s.subject_id as item_id, s.score, s.rank, s.sure, s.reasons, p.key as project_key, "
    "t.key as target_key, t.summary as target_title, e.key as target_epic_key "
    "from filing_suggestions s join items i on i.id = s.subject_id join tasks t on t.id = s.target_id "
    "join projects p on p.id = i.project_id left join epics e on e.id = t.epic_id "
    "where s.subject_type = 'item' and s.state = 'open' and i.filing = 'unfiled'")
TASK_ROWS = (
    "select s.id, t.key as task_key, t.summary as task_summary, s.score, s.rank, s.sure, s.reasons, "
    "p.key as project_key, e.key as target_key, e.title as target_title "
    "from filing_suggestions s join tasks t on t.id = s.subject_id join epics e on e.id = s.target_id "
    "join projects p on p.id = t.project_id "
    "where s.subject_type = 'task' and s.state = 'open' and t.epic_id is null")
AUTO_ROWS = (
    "select s.id, s.subject_type, s.score, s.reasons, s.updated_at as filed_at, i.id as item_id, i.title, i.url, "
    "null as task_key, p.key as project_key, t.key as target_key, t.summary as target_title "
    "from filing_suggestions s join items i on i.id = s.subject_id join tasks t on t.id = s.target_id "
    "join projects p on p.id = t.project_id "
    "where s.subject_type = 'item' and s.state = 'auto' and s.updated_at >= ?{p} "
    "union all "
    "select s.id, s.subject_type, s.score, s.reasons, s.updated_at, null, t.summary, null, t.key, p.key, e.key, "
    "e.title from filing_suggestions s join tasks t on t.id = s.subject_id join epics e on e.id = s.target_id "
    "join projects p on p.id = t.project_id "
    "where s.subject_type = 'task' and s.state = 'auto' and s.updated_at >= ?{p} "
    "order by 5 desc, 1 desc")


async def suggestions(repo, *, now, project_key=None) -> dict:
    """Open suggestions for unfiled items and epic-less tasks, best first per subject, and the
    auto-filings of the last 14 days (newest first)."""
    where, args = (" and p.key = ?", (project_key,)) if project_key else ("", ())
    items = await repo.query(ITEM_ROWS + where + " order by s.subject_id desc, s.rank", args)
    tasks = await repo.query(TASK_ROWS + where + " order by t.id desc, s.rank", args)
    since = now - RECENT_SECONDS
    auto = await repo.query(AUTO_ROWS.format(p=where), (since, *args, since, *args))
    for r in (*items, *tasks, *auto):
        r["reasons"] = json.loads(r["reasons"])
        if "sure" in r:
            r["sure"] = bool(r["sure"])
    return {"items": items, "tasks": tasks, "auto": auto}
