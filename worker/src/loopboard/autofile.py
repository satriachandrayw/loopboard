"""Auto-filing run, records, owner actions and the read (docs/design-auto-filing.md).

`run` is called by the cron under AUTO_FILING (`off`, `suggest`, `auto`): seven selects, then write
batches and one epic recompute. `plan` is its pure core, also used by the dry-run script.
"""
import json
from dataclasses import dataclass, field

from . import ask_tasks, epic_evidence, issue_links, kinds, record_links, writes
from .autofile_match import TOP, Match, corpus, effective, item_candidate, match_items, match_tasks
from .model import OPEN_CATEGORIES
from .recompute import recompute_epics
from .source_text import epics_said

ACTOR = "auto-file"
VIA = "auto"
MODES = ("suggest", "auto")
MAX_AUTO = 100  # auto-filings per run
WRITE_CHUNK = 400  # statements per batch
RECENT_SECONDS = 14 * 86400
OWN = {"item": "task", "task": "epic"}  # what the words file: a subject to its target
NO_AUTO = ("auto", "undone", "moved")  # a subject with one of these is never filed automatically again
NO_SUGGEST = ("dismissed", "undone", "moved")  # a pair with one of these is never suggested again

TASKS_SQL = ("select id, project_id, epic_id, key, summary, refs, status, question, created_at, no_epic from tasks "
             "where status != 'canceled'")
ITEMS_SQL = ("select id, source, external_id, record_kind, project_id, task_id, filing, title, status_category, merged_at, "
             "live_at, last_activity_at, branch, closes, issue_ref, named_key, created_at from items "
             f"where filing != 'ignored' and {kinds.sql_filed_by_text('items')}")
EPICS_SQL = "select id, project_id, key, title, goal, manual_column, board_column from epics"
# The texts that may say something about the epic of a task without one (epic_evidence.py), and those of unfiled items that may
# name their epic: a few KB, not every text.
TEXTS_SQL = ("select i.id, i.body from tasks t join items i on i.task_id = t.id where t.epic_id is null "
             "and t.status in ('todo', 'in_progress', 'review') and t.question is null and i.filing != 'ignored' "
             "and i.status_category != 'canceled' and (i.body like '%epic%' "
             f"or {kinds.sql_not('i', 'change')} and (i.body like '%part of%' or i.body like '%issue%')) "
             "union all select id, body from items where filing = 'unfiled' and status_category != 'canceled' and body like '%epic%:%'")
OLD_KEYS_SQL = "select old_key, subject_id from key_redirects where subject_type = 'epic'"
RECORDS_SQL = ("select id, subject_type, subject_id, target_type, target_id, score, rank, sure, reasons, state, by_reader "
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


def _epics_named(items, epics, texts, old_keys) -> dict[int, set]:
    """Unfiled item -> the epics it names, by an `Epic:` line or the key its source sent: an epic's id, or a key nobody has."""
    by_key = {**(old_keys or {}), **{e["key"]: e["id"] for e in epics}}
    out = {}
    for i in items:
        if item_candidate(i):
            said = epics_said(texts.get(i["id"])) - {"none"} | {k for k in (i.get("named_key"),) if k and "-E" in k}
            if said:
                out[i["id"]] = {by_key.get(k, k) for k in said}
    return out


def plan(tasks, items, epics, records, *, mode: str, max_auto: int | None = None, waiting=frozenset(),
         texts=None, old_keys=None) -> Plan:
    """`waiting`: ids of items left alone, because their own issue will name their task (issue_links.waiting_items).
    `texts` and `old_keys`: what epic_evidence.find reads, and what the unfiled items say of their epic."""
    max_auto = MAX_AUTO if max_auto is None else max_auto
    idfs = corpus(tasks, items)
    tm = match_tasks(tasks, epics, items, idfs=idfs)
    said = epic_evidence.find(tasks, epics, items, texts or {}, by_text=tm, old_keys=old_keys)
    fits = {t["id"] for t in tasks if t.get("no_epic") == 1} | set(said.fits_none)
    tm = {**{tid: ms for tid, ms in tm.items() if tid not in fits}, **said.matches}
    p = Plan(task_matches=tm, fits_none=said.fits_none if mode == "auto" else [])
    no_auto, blocked = set(), set()
    task_by_id = {t["id"]: t for t in tasks}
    item_by_id = {i["id"]: i for i in items}
    read = {(r["subject_type"], r["subject_id"]) for r in records if r["by_reader"] and r["state"] == "open"
            and OWN.get(r["subject_type"]) == r["target_type"]}
    for r in records:
        subject = (r["subject_type"], r["subject_id"])
        if r["target_type"] != OWN.get(r["subject_type"]):
            continue  # a kind of filing only the reader makes (reader.py)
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
        if ("task", tid) in read:
            continue  # what it means says more than what its words look like
        for rank, m in enumerate(ms[:TOP], 1):
            p.open_rows[("task", tid, "epic", m.target_id)] = (m.score, rank, int(m.sure), m.reasons)
    im = p.item_matches = match_items(items, tasks, idfs=idfs, epics_named=_epics_named(items, epics, texts or {}, old_keys), epic_of=new_epic)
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
        if _visible(it) and ("item", iid) not in read:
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
            *ask_tasks.along_stmts(a.subject_id, old=None, new=a.target_id, actor=ACTOR, via=VIA, now=now),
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
            for r in records if r["state"] == "open" and not r["by_reader"]}
    taken = {(r["subject_type"], r["subject_id"], r["target_type"], r["target_id"])
             for r in records if r["state"] != "open" or r["by_reader"]}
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
    if row["target_type"] != OWN.get(row["subject_type"]):
        from . import reader

        await reader.accept(repo, row, actor=actor, now=now)
    elif row["subject_type"] == "item":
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
        # A note or an epic says nothing about the other; a task it joined or a project it went to says it all.
        ("delete from filing_suggestions where subject_type = ? and subject_id = ? and state = 'open' "
         "and (target_type = ? or ? or subject_type = 'item')",
         (row["subject_type"], row["subject_id"], row["target_type"], int(row["target_type"] in ("task", "project")))),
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
    # Of what a person did, a merge and a move to another project can be undone here: they leave nothing to put back by hand.
    if row["state"] != "auto" and not (row["state"] == "accepted" and row["detail"] and row["target_type"] in ("task", "project")):
        raise writes.Conflict(f"suggestion {suggestion_id} is {row['state']}, not an auto-filing")
    if row["target_type"] != OWN.get(row["subject_type"]):
        from . import reader

        if not await reader.undo(repo, row, actor=actor, now=now):
            if row["state"] == "auto":
                await _set_state(repo, row, "moved", ACTOR, now)
            raise writes.Conflict("it was changed since")
    elif row["subject_type"] == "item":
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

TARGET = ("s.target_type, coalesce(tt.key, te.key, tp.key, n.ref) as target_key, coalesce(tt.summary, te.title, tp.name, n.title) as target_title")
TARGETS = ("left join tasks tt on s.target_type = 'task' and tt.id = s.target_id "
           "left join epics te on s.target_type = 'epic' and te.id = s.target_id "
           "left join projects tp on s.target_type = 'project' and tp.id = s.target_id "
           "left join filing_notes n on s.target_type = 'note' and n.id = s.target_id ")
IS_THERE = "coalesce(tt.id, te.id, tp.id, n.id) is not null"
ITEM_ROWS = (
    f"select s.id, s.subject_id as item_id, s.score, s.rank, s.sure, s.reasons, s.by_reader, p.key as project_key, {TARGET}, "
    "e.key as target_epic_key from filing_suggestions s join items i on i.id = s.subject_id "
    f"{TARGETS}left join projects p on p.id = i.project_id left join epics e on e.id = tt.epic_id "
    f"where s.subject_type = 'item' and s.state = 'open' and i.filing = 'unfiled' and {IS_THERE} and coalesce(tt.status, '') != 'canceled'")
TASK_ROWS = (
    f"select s.id, t.key as task_key, t.summary as task_summary, s.score, s.rank, s.sure, s.reasons, s.by_reader, p.key as project_key, {TARGET} "
    f"from filing_suggestions s join tasks t on t.id = s.subject_id {TARGETS}join projects p on p.id = t.project_id "
    "where s.subject_type = 'task' and s.state = 'open' and t.status != 'canceled' and (t.epic_id is null and coalesce(t.no_epic, 0) = 0 or s.target_type in ('task', 'note')) "
    f"and {IS_THERE} and coalesce(tt.status, '') != 'canceled'")
# What a question is about, for one that has nothing nearer to the work yet.
QUESTION_ROWS = (
    f"select s.id, d.reply_code, d.question, d.status, s.score, s.rank, s.sure, s.reasons, s.by_reader, p.key as project_key, {TARGET} "
    f"from filing_suggestions s join decisions d on d.id = s.subject_id {TARGETS}left join projects p on p.id = d.project_id "
    "where s.subject_type = 'decision' and s.state = 'open' and d.task_id is null and (d.epic_id is null or s.target_type = 'task') and d.link_how != 'manual' "
    f"and {IS_THERE} and coalesce(tt.status, '') != 'canceled'")
AUTO_ROWS = (
    f"select s.id, s.subject_type, s.score, s.reasons, s.by_reader, s.updated_at as filed_at, i.id as item_id, coalesce(i.title, t.summary, q.question) as title, "
    f"i.url, t.key as task_key, q.reply_code, s.state = 'accepted' as by_hand, p.key as project_key, {TARGET} "
    "from filing_suggestions s left join items i on s.subject_type = 'item' and i.id = s.subject_id "
    f"left join tasks t on s.subject_type = 'task' and t.id = s.subject_id "
    f"left join decisions q on s.subject_type = 'decision' and q.id = s.subject_id {TARGETS}"
    "join projects p on p.id = coalesce(tt.project_id, te.project_id, tp.id, t.project_id) "
    "where (s.state = 'auto' or s.state = 'accepted' and s.detail is not null and s.subject_type = 'task' and s.target_type in ('task', 'project')) "
    f"and s.updated_at >= ? and coalesce(i.id, t.id, q.id) is not null and {IS_THERE}")


async def suggestions(repo, *, now, project_key=None) -> dict:
    """Open suggestions for unfiled items, for tasks and for questions, best first per subject, the auto-filings of the last 14 days
    (newest first), and the epics the filing reader proposes."""
    where, args = (" and p.key = ?", (project_key,)) if project_key else ("", ())
    items = await repo.query(ITEM_ROWS + where + " order by s.subject_id desc, s.target_type desc, s.rank", args)
    tasks = await repo.query(TASK_ROWS + where + " order by t.id desc, s.target_type, s.rank", args)
    questions = await repo.query(QUESTION_ROWS + where + " order by d.id desc, s.target_type desc, s.rank", args)
    since = now - RECENT_SECONDS
    auto = await repo.query(AUTO_ROWS + where + " order by s.updated_at desc, s.id desc", (since, *args))
    for r in auto:
        r["by_hand"] = bool(r["by_hand"])
    for r in (*items, *tasks, *questions, *auto):
        r["reasons"] = json.loads(r["reasons"])
        r["by_reader"] = bool(r["by_reader"])
        if "sure" in r:
            r["sure"] = bool(r["sure"])
    from . import reader

    return {"items": items, "tasks": tasks, "questions": questions, "auto": auto, "proposals": await reader.proposals(repo, project_key)}
