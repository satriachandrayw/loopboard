"""Write API logic (D1: state change + event in one batch)."""
import json
import re

from . import empty_tasks, kinds, merged_questions
from .model import (AUTO_DONE_WHEN, EPIC_KEY, MERGE_DEPTH, DocLinksPut, EpicIn, EpicPatch, FilingIn, RelationIn,
                    TaskIn, TaskPatch, ValidationError)
from .derive import derive_task
from .issue_links import SOURCE as ISSUES, tasks_of_issues
from .recompute import recompute_epic, recompute_epics
from .redirects import NEXT_EPIC_SEQ, NEXT_TASK_SEQ, current_key
from .source_text import task_text

# The task fields a source's text fills while `text_from_source` is 1 (docs/design-source-text.md).
SOURCE_TEXT_FIELDS = {"goal", "description", "done_when"}

EVENT = ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
         "values(?, ?, 'api', ?, ?, ?, ?)")
EVENT_BY_SQL = ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
                "select ?, ?, 'api', ?, id, ?, ? from {table} where {where}")
EPIC_FIELDS = ("title", "goal", "stage", "owner", "next_step", "waiting_on", "home_url", "spec_url",
               "plan_url", "manual_column", "question", "answer_how", "reply_code")
NOT_NULL = ("title", "goal", "stage", "manual_column")
TASK_ASK_RULE = "A task waiting on a human needs a question and how to answer."
EPIC_ASK_RULE = "An epic waiting on a human needs a question and how to answer."


# The stalled clock, `last_activity_at` (loopboard#64): only real work moves it (a status change, a question, an answer,
# a note, the agent's reply; a link brings its source's own activity). Filing, linking, merging, words, labels, types,
# owners and waiters are edits: they move `updated_at` alone, through the _edited helpers.
TASK_WORK = ("question",)
EPIC_WORK = ("manual_column", "question")


def _clock(changed: dict, work: tuple) -> str:
    """The set clause that moves the clock, when a patch changed a field that is work; else empty."""
    return "last_activity_at = ?, " if any(changed.get(k) for k in work) else ""


def _waits_without_ask(row) -> bool:
    """True when the row waits on a human but lacks a question or how to answer."""
    return (row.get("waiting_on") or "").startswith("human:") and not (row.get("question") and row.get("answer_how"))


def _check_ask(before, given, message):
    """The waiting-on-a-human rule for a patch: only when it sets waiting_on to a human or touches
    question/answer_how, so rows from before the rule keep taking other patches."""
    sets_human = (given.get("waiting_on") or "").startswith("human:")
    touches = "question" in given or "answer_how" in given
    if (sets_human or touches) and _waits_without_ask({**before, **given}):
        raise ValidationError(message)


def _collection(given: dict) -> dict:
    """Stored as 1, or null for an ordinary epic."""
    if "collection" in given:
        given["collection"] = 1 if given["collection"] else None
    return given


def _change_type(given: dict) -> dict:
    """A change type a person sets is `manual` (never overwritten by the rules or the AI); null clears it,
    handing it back to them (docs/design-filing-format.md)."""
    if "change_type" in given:
        given["change_type_source"] = "manual" if given["change_type"] is not None else None
        given["change_type_confidence"] = None
    return given


class NotFound(LookupError):
    pass


class Conflict(Exception):
    pass


class Forbidden(Exception):
    pass


def _ev(now, actor, stype, sid, kind, payload, via="api"):
    return (EVENT.replace("'api'", "?"), (now, actor, via, stype, sid, kind, json.dumps(payload)))


def filed_away_stmt(stype, sid, ttype, tid, *, actor, now) -> tuple:
    """A subject moved off a target by hand (docs/design-auto-filing.md): the auto-filer never files it back
    there. An open or accepted record becomes `dismissed`, an `auto` one `moved`; a new record is `dismissed`."""
    return (
        "insert into filing_suggestions(subject_type, subject_id, target_type, target_id, score, rank, sure, reasons, "
        "state, decided_by, created_at, updated_at) values (?, ?, ?, ?, 0, 0, 0, '[]', 'dismissed', ?, ?, ?) "
        "on conflict(subject_type, subject_id, target_type, target_id) do update set "
        "state = case filing_suggestions.state when 'auto' then 'moved' when 'open' then 'dismissed' "
        "when 'accepted' then 'dismissed' else filing_suggestions.state end, "
        "decided_by = case when filing_suggestions.state in ('open', 'accepted') then excluded.decided_by "
        "else filing_suggestions.decided_by end, updated_at = excluded.updated_at",
        (stype, sid, ttype, tid, actor, now, now))


async def _batch(repo, stmts, what):
    """repo.batch, mapping a UNIQUE violation (lost race) to Conflict. sqlite3 raises IntegrityError and
    D1 a JS exception, both with "UNIQUE constraint failed" in the message; other errors propagate."""
    try:
        return await repo.batch(stmts)
    except Exception as e:
        if "UNIQUE constraint failed" in str(e):
            raise Conflict(what) from e
        raise


async def _one(repo, sql, args, what):
    row = await repo.first(sql, args)
    if row is None:
        raise NotFound(what)
    return row


async def _project(repo, key):
    return await _one(repo, "select * from projects where key = ?", (key,), f"project {key} not found")


async def _by_key_or_old_key(repo, table, stype, key):
    """The row with this key; an old key of a moved row (key_redirects) gets the row it moved to."""
    row = await repo.first(f"select * from {table} where key = ?", (key,))
    if row is None and (new := await current_key(repo, key, stype)) is not None:
        row = await repo.first(f"select * from {table} where key = ?", (new,))
    if row is None:
        raise NotFound(f"{stype} {key} not found")
    return row


async def _epic(repo, key):
    return await _by_key_or_old_key(repo, "epics", "epic", key)


async def create_project(repo, *, key, name, actor, now):
    if await repo.first("select id from projects where key = ?", (key,)):
        raise Conflict(f"project {key} exists")
    await _batch(repo, [
        ("insert into projects(key, name, created_at) values (?, ?, ?)", (key, name, now)),
        (EVENT_BY_SQL.format(table="projects", where="key = ?"),
         (now, actor, "project", "project.created", json.dumps({"key": key, "name": name}), key)),
    ], f"project {key} exists")
    return await _project(repo, key)


async def create_epic(repo, *, project_key, body: EpicIn, actor, now):
    if _waits_without_ask(body.model_dump()):
        raise ValidationError(EPIC_ASK_RULE)
    project = await _project(repo, project_key)
    row = await repo.first(NEXT_EPIC_SEQ, (project["id"], project["id"]))
    seq = (row["m"] or 0) + 1
    key = f"{project_key}-E{seq}"
    fields = body.model_dump()
    if fields["change_type"] is not None:
        _change_type(fields)
    if not _collection(fields)["collection"]:
        del fields["collection"]
    payload = {"key": key, "project_id": project["id"], **fields}
    cols = ["project_id", "seq", "key", *fields, "board_column", "last_activity_at", "created_at", "updated_at"]
    vals = [project["id"], seq, key, *fields.values(), fields["manual_column"], now, now, now]
    await _batch(repo, [
        (f"insert into epics({', '.join(cols)}) values ({', '.join('?' * len(cols))})", vals),
        (EVENT_BY_SQL.format(table="epics", where="key = ?"),
         (now, actor, "epic", "epic.created", json.dumps(payload), key)),
    ], f"epic {key} exists")
    epic = await _epic(repo, key)
    await recompute_epic(repo, epic["id"], actor=actor, via="api", now=now)
    return await _epic(repo, key)


async def patch_epic(repo, *, key, changes: EpicPatch, actor, now):
    given = {k: getattr(changes, k) for k in changes.model_fields_set}
    if not given:
        raise ValidationError("empty patch")
    for k in NOT_NULL:
        if k in given and given[k] is None:
            raise ValidationError(f"{k} cannot be null")
    epic = await _epic(repo, key)
    after = {**epic, **given}
    if after["manual_column"] != "canceled" and not after["waiting_on"] and (
            "waiting_on" in given or epic["manual_column"] == "canceled"):
        raise ValidationError("waiting_on is required unless the epic is canceled")
    _check_ask(epic, given, EPIC_ASK_RULE)
    _collection(_change_type(given))
    changed = {k: v for k, v in given.items() if epic[k] != v}
    if changed:
        sets = ", ".join(f"{k} = ?" for k in changed)
        # Its tasks already show it as started, so taking it out of Backlog moves nothing: no clock restarts (#69).
        started = (epic["manual_column"] == "backlog" and changed.get("manual_column") == "todo"
                   and epic["board_column"] != "backlog")
        clock = _clock(changed, TASK_WORK if started else EPIC_WORK)
        stmts = [
            (f"update epics set {sets}, {clock}updated_at = ? where id = ?",
             [*changed.values(), *([now] if clock else []), now, epic["id"]]),
            _ev(now, actor, "epic", epic["id"], "epic.updated", changed),
        ]
        if epic["manual_column"] == "backlog" and "manual_column" in changed and not started:
            # Leaving Backlog restarts the clock of the open tasks, so they do not all stall at once.
            stmts.append(("update tasks set last_activity_at = ?, updated_at = ? "
                          "where epic_id = ? and status in ('todo','in_progress','review')",
                          (now, now, epic["id"])))
        await repo.batch(stmts)
        await recompute_epic(repo, epic["id"], actor=actor, via="api", now=now)
    return await _epic(repo, key)


async def confirm_done(repo, *, key, actor, now):
    epic = await _epic(repo, key)
    await repo.batch([
        ("update epics set done_confirmed_at = ?, last_activity_at = ?, updated_at = ? where id = ?",
         (now, now, now, epic["id"])),
        _ev(now, actor, "epic", epic["id"], "epic.confirmed_done", {"done_confirmed_at": now}),
    ])
    await recompute_epic(repo, epic["id"], actor=actor, via="api", now=now)
    return await _epic(repo, key)


async def set_filing(repo, *, item_id, body: FilingIn, actor, now):
    """epic/standalone keep the tasks invariant: the item's task moves (same project) or an
    auto-task is made for it; ignored unlinks it."""
    item = await _item(repo, item_id)
    if body.filing == "ignored":
        return await unlink_item(repo, item_id=item_id, actor=actor, now=now, filing="ignored")
    if body.filing == "epic":
        if not body.epic_key:
            raise ValidationError("epic_key is required to file under an epic")
        epic = await _epic(repo, body.epic_key)
        project_id, epic_id = epic["project_id"], epic["id"]
    else:
        project_id = (await _project(repo, body.project_key))["id"] if body.project_key else item["project_id"]
        if not project_id:
            raise ValidationError("standalone needs a project (project_key or the item's project)")
        epic_id = None
    task = await repo.first("select * from tasks where id = ?", (item["task_id"],)) if item["task_id"] else None
    if task is not None and task["project_id"] == project_id and task["status"] != "canceled":
        if task["epic_id"] != epic_id:
            await _move_task(repo, task, epic_id, actor=actor, now=now)
        return await _item(repo, item_id)
    await check_issue_task(repo, item)
    seq = await _next_seq(repo, project_id)
    key = f"{await _project_key(repo, project_id)}-{seq}"
    stmts = auto_task_stmts(item, project_id=project_id, epic_id=epic_id, seq=seq, key=key, actor=actor, now=now)
    stmts += _link_stmts(item, task_sql=TASK_BY_KEY, task_args=(key,), epic_id=epic_id, project_id=project_id,
                         actor=actor, now=now, payload={"task_key": key, "filing": body.filing})
    stmts += empty_tasks.cancel_stmts(item["task_id"], to=key, item=item, actor=actor, via="api", now=now)
    await _batch(repo, stmts, f"task {key} exists")
    await recompute_epics(repo, {item["epic_id"], epic_id} - {None}, actor=actor, via="api", now=now)
    return await _item(repo, item_id)


async def mark_deployed(repo, *, item_id, live_at: int, actor, now):
    if live_at > now + 3600:
        raise ValidationError("live_at is more than 1 hour in the future")
    item = await _one(repo, "select * from items where id = ?", (item_id,), f"item {item_id} not found")
    if item["merged_at"] is None:
        raise ValidationError("item has no merged PR")
    stmts = [
        ("update items set live_at = ?, updated_at = ? where id = ?", (live_at, now, item_id)),
        _ev(now, actor, "item", item_id, "item.deployed", {"live_at": live_at}),
    ]
    if item["epic_id"]:
        stmts.append(("update epics set last_activity_at = ?, updated_at = ? where id = ?",
                      (now, now, item["epic_id"])))
    await repo.batch(stmts)
    if item["epic_id"] and item["filing"] == "epic":
        await recompute_epic(repo, item["epic_id"], actor=actor, via="api", now=now)
    return await repo.first("select * from items where id = ?", (item_id,))


TABLES = {"epic": "epics", "item": "items", "task": "tasks"}


async def _endpoint(repo, typ, id_):
    return await _one(repo, f"select * from {TABLES[typ]} where id = ?", (id_,), f"{typ} {id_} not found")


def _touch(typ, row, now):
    out = []
    if typ == "task":
        out.append(("update tasks set updated_at = ? where id = ?", (now, row["id"])))
    eid = row["id"] if typ == "epic" else row["epic_id"]
    if eid:
        out.append(("update epics set updated_at = ? where id = ?", (now, eid)))
    return out


async def create_relation(repo, *, body: RelationIn, actor, now):
    if (body.from_type, body.from_id) == (body.to_type, body.to_id):
        raise ValidationError("a relation cannot point at itself")
    a = await _endpoint(repo, body.from_type, body.from_id)
    b = await _endpoint(repo, body.to_type, body.to_id)
    args = (body.from_type, body.from_id, body.to_type, body.to_id)
    if await repo.first("select id from relations where kind='blocks' and from_type=? and from_id=? "
                        "and to_type=? and to_id=?", args):
        raise Conflict("relation exists")
    payload = {"kind": "blocks", **body.model_dump()}
    await _batch(repo, [
        ("insert into relations(kind, from_type, from_id, to_type, to_id, created_at) "
         "values ('blocks', ?, ?, ?, ?, ?)", (*args, now)),
        (EVENT_BY_SQL.format(table="relations", where="kind='blocks' and from_type=? and from_id=? "
                             "and to_type=? and to_id=?"),
         (now, actor, "relation", "relation.created", json.dumps(payload), *args)),
        *_touch(body.from_type, a, now), *_touch(body.to_type, b, now),
    ], "relation exists")
    return await repo.first("select * from relations where kind='blocks' and from_type=? and from_id=? "
                            "and to_type=? and to_id=?", args)


async def delete_relation(repo, *, relation_id, actor, now):
    r = await _one(repo, "select * from relations where id = ?", (relation_id,), f"relation {relation_id} not found")
    payload = {k: r[k] for k in ("kind", "from_type", "from_id", "to_type", "to_id")}
    stmts = [
        ("delete from relations where id = ?", (relation_id,)),
        _ev(now, actor, "relation", relation_id, "relation.deleted", payload),
    ]
    for typ, id_ in ((r["from_type"], r["from_id"]), (r["to_type"], r["to_id"])):
        row = await repo.first(f"select * from {TABLES[typ]} where id = ?", (id_,))
        if row:
            stmts += _touch(typ, row, now)
    await repo.batch(stmts)


async def put_source(repo, *, name, stall_hours, actor, now):
    await repo.batch([
        ("insert into sources(name, stall_hours, updated_at) values (?, ?, ?) "
         "on conflict(name) do update set stall_hours = excluded.stall_hours, updated_at = excluded.updated_at",
         (name, stall_hours, now)),
        _ev(now, actor, "source", 0, "source.updated", {"name": name, "stall_hours": stall_hours}),
    ])
    return await repo.first("select * from sources where name = ?", (name,))


# --- tasks ---

TASK_FIELDS = ("summary", "description", "done_when", "goal", "owner", "waiting_on", "type", "priority", "refs",
               "question", "answer_how", "reply_code", "ask_kind", "not_before", "work_kind", "change_type")
TASK_NOT_NULL = ("summary", "description", "done_when", "owner", "type", "priority", "refs")
TASK_BY_KEY = "(select id from tasks where key = ?)"
OPEN_STATUSES = ("todo", "in_progress", "review")


async def _item(repo, item_id):
    return await _one(repo, "select * from items where id = ?", (item_id,), f"item {item_id} not found")


async def _task(repo, key):
    return await _by_key_or_old_key(repo, "tasks", "task", key)


async def _next_seq(repo, project_id) -> int:
    row = await repo.first(NEXT_TASK_SEQ, (project_id, project_id))
    return (row["m"] or 0) + 1


async def _project_key(repo, project_id) -> str:
    return (await repo.first("select key from projects where id = ?", (project_id,)))["key"]


async def check_issue_task(repo, item, *, task_id=None):
    """Refuse a second task for a GitHub issue (#49): when the one Orca item that links it has a live task, in
    any project (#70), the issue goes on that task (`task_id` is it) or stays unfiled, never on another or a new one."""
    if item["source"] != ISSUES:
        return
    issue = item["external_id"]
    t = (await tasks_of_issues(repo, [issue])).get(issue)
    if t is None or t["id"] == task_id:
        return
    raise Conflict(f"{kinds.noun(t)} {t['item']} already links issue {issue} and is on task {t['key']}: link the issue to "
                   f"{t['key']}, or take the link off the {kinds.noun(t)} first")


def _touch_epic(eid, now):
    return [("update epics set last_activity_at = ?, updated_at = ? where id = ?", (now, now, eid))] if eid else []


def _edited_epic(eid, now):
    return [("update epics set updated_at = ? where id = ?", (now, eid))] if eid else []


def _edited_task(tid, now):
    return [("update tasks set updated_at = ? where id = ?", (now, tid))]


def item_origin(item: dict) -> str:
    if item.get("record_kind") and item["source"] not in kinds.TODAY:  # its address says nothing to a person, and the task links to it anyway
        return f"{kinds.called(item['source'])} {item['external_id']}"
    return item.get("url") or f"{item['source']}:{item['external_id']}"


def source_task_text(item: dict) -> dict:
    """The goal, description and done when of a task made from `item`, read from the text its source gave
    it (`body`, `done_means`; docs/design-source-text.md), with the defaults ("Created from <origin>", the
    auto done when) for what the text lacks. `text_from_source` is 1 when there was any text. A pull
    request's checklist is its review steps, never the done when."""
    t = task_text(item.get("body"), item.get("done_means"), checklist=not kinds.is_(item, "change"))
    return {"goal": (t or {}).get("goal"),
            "description": (t or {}).get("description") or f"Created from {item_origin(item)}",
            "done_when": (t or {}).get("done_when") or AUTO_DONE_WHEN,
            "text_from_source": 1 if t else 0}


def auto_task_stmts(item: dict, *, project_id, epic_id, seq, key, actor, now, via="api", ask=None,
                    refs=None) -> list:
    """Insert a task made from an item (epic tag, filing, ask, own task) and its task.created event.
    The item is found by (source, external_id), so it may be inserted later in the same batch. `ask`
    sets the task's question, answer_how, reply_code and ask_kind; the goal, description and done when
    come from the item's source text (source_task_text); `refs` are the task's refs (default none)."""
    ask = ask or {}
    owner = ((item.get("owner") or "").strip() or item["source"])[:100]
    summary = item["title"].strip()[:300] or key
    text = source_task_text(item)
    payload = {"key": key, "project_id": project_id, "epic_id": epic_id, "summary": summary,
               "origin": item_origin(item), **ask, **({"refs": list(refs)} if refs else {})}
    return [
        ("insert into tasks(project_id, epic_id, seq, key, type, summary, description, done_when, goal, "
         "text_from_source, status, "
         "priority, owner, waiting_on, reporter, refs, origin_item_id, last_activity_at, created_at, updated_at"
         ", question, answer_how, reply_code, ask_kind) "
         "values (?, ?, ?, ?, 'task', ?, ?, ?, ?, ?, 'todo', 'medium', ?, ?, ?, ?, "
         "(select id from items where source = ? and external_id = ?), ?, ?, ?, ?, ?, ?, ?)",
         (project_id, epic_id, seq, key, summary, text["description"], text["done_when"], text["goal"],
          text["text_from_source"], owner,
          item.get("waiting_on") or f"source:{item['source']}", actor, json.dumps(list(refs or [])),
          item["source"], item["external_id"], now, now, now,
          *(ask.get(c) for c in ("question", "answer_how", "reply_code", "ask_kind")))),
        ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
         "select ?, ?, ?, 'task', id, 'task.created', ? from tasks where key = ?",
         (now, actor, via, json.dumps(payload), key)),
    ]


def _link_stmts(item, *, task_sql, task_args, epic_id, project_id, actor, now, payload) -> list:
    """Point an item at a task (task_sql selects its id), following the task's epic and project."""
    filing = "epic" if epic_id else "standalone"
    return [
        (f"update items set task_id = {task_sql}, epic_id = ?, project_id = ?, filing = ?, updated_at = ? "
         "where id = ?", (*task_args, epic_id, project_id, filing, now, item["id"])),
        _ev(now, actor, "item", item["id"], "item.linked", payload),
        (f"update tasks set updated_at = ? where id = {task_sql}", (now, *task_args)),
        *_edited_epic(epic_id, now), *_edited_epic(item["epic_id"] if item["epic_id"] != epic_id else None, now),
    ]


async def _resolve_epic(repo, epic_key, project_id):
    if epic_key is None:
        return None
    epic = await _epic(repo, epic_key)
    if epic["project_id"] != project_id:
        raise ValidationError(f"epic {epic_key} is not in this task's project")
    return epic


def _label_stmts(project_id, task_sql, task_args, names, now) -> list:
    """Make `names` the task's whole label set: upsert per project, link, unlink the rest."""
    names = list(names)
    marks = ", ".join("?" * len(names))
    stmts = [("insert or ignore into labels(project_id, name, created_at) values (?, ?, ?)", (project_id, n, now))
             for n in names]
    keep = f"select id from labels where project_id = ? and name in ({marks})"
    if names:
        stmts.append((f"delete from task_labels where task_id = {task_sql} and label_id not in ({keep})",
                      (*task_args, project_id, *names)))
        stmts.append((f"insert or ignore into task_labels(task_id, label_id) select {task_sql}, id from labels "
                      f"where project_id = ? and name in ({marks})", (*task_args, project_id, *names)))
    else:
        stmts.append((f"delete from task_labels where task_id = {task_sql}", tuple(task_args)))
    return stmts


async def _labels_of(repo, task_id) -> list[str]:
    rows = await repo.query("select l.name from task_labels tl join labels l on l.id = tl.label_id "
                            "where tl.task_id = ? order by l.name", (task_id,))
    return [r["name"] for r in rows]


async def create_task(repo, *, project_key, body: TaskIn, actor, now) -> dict:
    if _waits_without_ask(body.model_dump()):
        raise ValidationError(TASK_ASK_RULE)
    project = await _project(repo, project_key)
    epic = await _resolve_epic(repo, body.epic_key, project["id"])
    epic_id = epic["id"] if epic else None
    item = await _item(repo, body.item_id) if body.item_id is not None else None
    if item is not None:
        await check_issue_task(repo, item)
    seq = await _next_seq(repo, project["id"])
    key = f"{project_key}-{seq}"
    labels = body.labels or []
    fields = {k: getattr(body, k) for k in TASK_FIELDS}
    fields["refs"] = json.dumps(body.refs)
    if body.no_epic:
        fields["no_epic"] = 1
    if fields["change_type"] is not None:
        _change_type(fields)
    cols = ["project_id", "epic_id", "seq", "key", *fields, "status", "reporter", "last_activity_at",
            "created_at", "updated_at"]
    vals = [project["id"], epic_id, seq, key, *fields.values(), "todo", actor, now, now, now]
    payload = {"key": key, "epic_key": body.epic_key, **body.model_dump(exclude={"epic_key"} | (set() if body.no_epic else {"no_epic"}))}
    stmts = [
        (f"insert into tasks({', '.join(cols)}) values ({', '.join('?' * len(cols))})", vals),
        (EVENT_BY_SQL.format(table="tasks", where="key = ?"),
         (now, actor, "task", "task.created", json.dumps(payload), key)),
        *_edited_epic(epic_id, now),
        *(_label_stmts(project["id"], TASK_BY_KEY, (key,), labels, now) if labels else []),
    ]
    if item is not None:
        stmts += _link_stmts(item, task_sql=TASK_BY_KEY, task_args=(key,), epic_id=epic_id,
                             project_id=project["id"], actor=actor, now=now, payload={"task_key": key})
        stmts += empty_tasks.cancel_stmts(item["task_id"], to=key, item=item, actor=actor, via="api", now=now)
    await _batch(repo, stmts, f"task {key} exists")
    await recompute_epics(repo, {epic_id, item and item["epic_id"]} - {None}, actor=actor, via="api", now=now)
    return await _task(repo, key)


async def _move_task(repo, task, epic_id, *, actor, now, extra=None):
    """Re-point a task (and its linked items) at another epic of its project, or No epic."""
    from .ask_tasks import along_stmts  # it needs moves, which needs this file

    epic_key = (await repo.first("select key from epics where id = ?", (epic_id,)))["key"] if epic_id else None
    old_key = (await repo.first("select key from epics where id = ?", (task["epic_id"],)))["key"] \
        if task["epic_id"] else None
    changed = {**(extra or {}), "epic_key": {"from": old_key, "to": epic_key}}
    stmts = [
        # In an epic, nothing is left of what was said about having none.
        ("update tasks set epic_id = ?, no_epic = case when ? is null then no_epic end, updated_at = ? where id = ?",
         (epic_id, epic_id, now, task["id"])),
        ("update items set epic_id = ?, filing = ?, updated_at = ? where task_id = ?",
         (epic_id, "epic" if epic_id else "standalone", now, task["id"])),
        _ev(now, actor, "task", task["id"], "task.updated", changed),
        *along_stmts(task["id"], old=task["epic_id"], new=epic_id, actor=actor, via="api", now=now),
        *_edited_epic(task["epic_id"], now), *_edited_epic(epic_id, now),
    ]
    if task["epic_id"] is not None and task["epic_id"] != epic_id:
        stmts.append(filed_away_stmt("task", task["id"], "epic", task["epic_id"], actor=actor, now=now))
    await repo.batch(stmts)
    await recompute_epics(repo, {task["epic_id"], epic_id} - {None}, actor=actor, via="api", now=now)


async def patch_task(repo, *, key, changes: TaskPatch, actor, now) -> dict:
    given = {k: getattr(changes, k) for k in changes.model_fields_set}
    if not given:
        raise ValidationError("empty patch")
    for k in TASK_NOT_NULL:
        if k in given and given[k] is None:
            raise ValidationError(f"{k} cannot be null")
    task = await _task(repo, key)
    if "waiting_on" in given and given["waiting_on"] is None and task["status"] not in ("done", "canceled"):
        raise ValidationError("waiting_on is required while the task is open")
    _check_ask(task, given, TASK_ASK_RULE)
    if given.get("question") and not given.get("ask_kind", task["ask_kind"]):
        given["ask_kind"] = "decide"
    move = "epic_key" in given
    new_epic = await _resolve_epic(repo, given.pop("epic_key", None), task["project_id"]) if move else None
    if given.get("no_epic") and (new_epic["id"] if new_epic else None if move else task["epic_id"]) is not None:
        raise ValidationError("a task with an epic cannot be marked as fitting none")
    if given.get("no_epic") is not None:
        given["no_epic"] = int(given["no_epic"])
    if "refs" in given:
        given["refs"] = json.dumps(given["refs"])
    labels = given.pop("labels", None)
    _change_type(given)
    changed = {k: v for k, v in given.items() if task[k] != v}
    old_labels = await _labels_of(repo, task["id"]) if labels is not None else None
    labels_changed = labels is not None and labels != old_labels
    payload = {**_payload(changed, task),
               **({"labels": {"from": old_labels, "to": sorted(labels)}} if labels_changed else {})}
    if changed.keys() & SOURCE_TEXT_FIELDS and task["text_from_source"]:
        # the page says the task no longer follows its source, and since when (reads.stopped_following_source)
        payload["text_from_source"] = {"from": 1, "to": 0}
    new_epic_id = new_epic["id"] if new_epic else None
    moving = move and new_epic_id != task["epic_id"]
    if changed or labels_changed:
        sets = "".join(f"{k} = ?, " for k in changed)
        if changed.keys() & SOURCE_TEXT_FIELDS:  # a person's words: the source no longer changes them
            sets += "text_from_source = 0, "
        clock = _clock(changed, TASK_WORK)
        await repo.batch([
            (f"update tasks set {sets}{clock}updated_at = ? where id = ?",
             [*changed.values(), *([now] if clock else []), now, task["id"]]),
            *(_label_stmts(task["project_id"], "?", (task["id"],), labels, now) if labels_changed else []),
            *([] if moving else [_ev(now, actor, "task", task["id"], "task.updated", payload)]),
            *(_touch_epic if clock else _edited_epic)(task["epic_id"], now),
        ])
    if moving:
        await _move_task(repo, task, new_epic_id, actor=actor, now=now, extra=payload)
    elif changed or labels_changed:
        await recompute_epics(repo, {task["epic_id"]} - {None}, actor=actor, via="api", now=now)
    return await _task(repo, key)


def _payload(changed, before):
    """Each changed field as `{"from": old, "to": new}`, so the task's activity can say what changed."""
    def val(k, v):
        return json.loads(v or "[]") if k == "refs" else bool(v) if k == "no_epic" and v is not None else v

    return {k: {"from": val(k, before[k]), "to": val(k, v)} for k, v in changed.items()}


async def _live_link_count(repo, task_id) -> int:
    row = await repo.first("select count(*) as n from items where task_id = ? and filing != 'ignored' "
                           "and status_category != 'canceled'", (task_id,))
    return row["n"]


async def set_task_status(repo, *, key, status, actor, human: bool, now) -> dict:
    task = await _task(repo, key)
    if task["merged_into"] is not None:
        raise ValidationError("a merged task stays canceled")
    if status != "canceled" and await _live_link_count(repo, task["id"]):
        raise ValidationError("status follows its links")
    if status in OPEN_STATUSES and not task["waiting_on"]:
        raise ValidationError("waiting_on is required while the task is open")
    confirmed = now if status == "done" and human else None
    await repo.batch([
        ("update tasks set status = ?, done_confirmed_at = ?, last_activity_at = ?, updated_at = ? where id = ?",
         (status, confirmed, now, now, task["id"])),
        _ev(now, actor, "task", task["id"], "task.status_changed",
            {"from": task["status"], "to": status, "confirmed": bool(confirmed)}),
        *_touch_epic(task["epic_id"], now),
    ])
    await recompute_epics(repo, {task["epic_id"]} - {None}, actor=actor, via="api", now=now)
    return await _task(repo, key)


async def confirm_task_done(repo, *, key, actor, human: bool, now) -> dict:
    if not human:
        raise Forbidden("only a human can confirm a task done")
    task = await _task(repo, key)
    if await _live_link_count(repo, task["id"]):
        return await _confirm_linked_done(repo, task, actor=actor, now=now)
    if task["status"] != "done" or task["done_confirmed_at"]:
        raise ValidationError("task is not waiting for a human to confirm it")
    await repo.batch([
        ("update tasks set done_confirmed_at = ?, last_activity_at = ?, updated_at = ? where id = ?",
         (now, now, now, task["id"])),
        _ev(now, actor, "task", task["id"], "task.done_confirmed", {"done_confirmed_at": now}),
        *_touch_epic(task["epic_id"], now),
    ])
    await recompute_epics(repo, {task["epic_id"]} - {None}, actor=actor, via="api", now=now)
    return await _task(repo, key)


async def _confirm_linked_done(repo, task, *, actor, now) -> dict:
    """A human closes a linked task whose links are not all done (after its agent validated it, say): its status
    is done from now on, whatever the links say (derive.py). A done, canceled or merged task is refused."""
    items = await repo.query("select * from items where task_id = ?", (task["id"],))
    if task["merged_into"] is not None or derive_task(task, items).status in ("done", "canceled"):
        raise ValidationError("task is already closed")
    await repo.batch([
        ("update tasks set status = 'done', done_confirmed_at = ?, done_over_links_at = ?, last_activity_at = ?, "
         "updated_at = ? where id = ?", (now, now, now, now, task["id"])),
        _ev(now, actor, "task", task["id"], "task.done_confirmed",
            {"done_confirmed_at": now, "from": task["status"], "over_links": True}),
        *_touch_epic(task["epic_id"], now),
    ])
    await recompute_epics(repo, {task["epic_id"]} - {None}, actor=actor, via="api", now=now)
    return await _task(repo, task["key"])


_MERGED_ITEMS = ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
                 "select ?, ?, ?, 'item', id, 'item.linked', ? from items where task_id = ?")


async def merge_tasks(repo, *, key, into, actor, now) -> dict:
    a, b = await _task(repo, key), await _task(repo, into)
    if a["id"] == b["id"]:
        raise ValidationError("a task cannot be merged into itself")
    if a["project_id"] != b["project_id"]:
        raise ValidationError("tasks can only be merged within one project")
    if "canceled" in (a["status"], b["status"]):
        raise ValidationError("cannot merge from or into a canceled task")
    stmts, took = await merge_all(repo, a, b, actor=actor, via="api", now=now)
    # Kept for an Undo, like a merge the filing reader made or suggested.
    stmts.append(("insert into filing_suggestions(subject_type, subject_id, target_type, target_id, score, rank, sure, reasons, state, decided_by, "
                  "created_at, updated_at, detail) values ('task', ?, 'task', ?, 1, 1, 0, '[]', 'accepted', ?, ?, ?, ?) "
                  "on conflict(subject_type, subject_id, target_type, target_id) do update set state = 'accepted', decided_by = excluded.decided_by, "
                  "updated_at = excluded.updated_at, detail = excluded.detail",
                  (a["id"], b["id"], actor, now, now, json.dumps(took))))
    await repo.batch(stmts)
    await recompute_epics(repo, {a["epic_id"], b["epic_id"]} - {None}, actor=actor, via="api", now=now)
    return await _task(repo, into)


async def merge_all(repo, a, b, *, actor, via, now, extra=None) -> tuple[list, dict]:
    """The statements that merge task `a` into `b` with everything on it, and what they take along."""
    took = await merged_questions.goods(repo, a, b)
    return (merge_stmts(a, b, actor=actor, via=via, now=now, extra=extra, took=took)
            + await merged_questions.carry(repo, a, b, took=took, actor=actor, via=via, now=now)), took


def merge_stmts(a, b, *, actor, via, now, extra=None, took=None) -> list:
    """The records of task `a` go to `b`, and `a` is canceled as merged into it."""
    extra = extra or {}
    refs = json.loads(b["refs"] or "[]")
    for r in [a["key"], *json.loads(a["refs"] or "[]")]:
        if r not in refs and r != b["key"]:
            refs.append(r)
    if len(refs) > 10:
        raise ValidationError("merged refs would exceed 10; trim the survivor's refs first")
    filing = "epic" if b["epic_id"] else "standalone"
    return [
        (_MERGED_ITEMS, (now, actor, via, json.dumps({"task_key": b["key"], "from_task_key": a["key"], "merge": True, **extra}), a["id"])),
        ("update items set task_id = ?, epic_id = ?, project_id = ?, filing = ?, updated_at = ? where task_id = ?",
         (b["id"], b["epic_id"], b["project_id"], filing, now, a["id"])),
        ("update tasks set refs = ?, updated_at = ? where id = ?", (json.dumps(refs), now, b["id"])),
        ("update tasks set status = 'canceled', merged_into = ?, last_activity_at = ?, updated_at = ? where id = ?",
         (b["id"], now, now, a["id"])),
        _ev(now, actor, "task", a["id"], "task.merged", {"into": b["key"], **extra, **({"took": took} if took else {})}, via),
        _ev(now, actor, "task", b["id"], "task.updated",
            {"refs": {"from": json.loads(b["refs"] or "[]"), "to": refs}, "merged_from": a["key"]}, via),
        *_edited_epic(a["epic_id"], now), *_edited_epic(b["epic_id"] if b["epic_id"] != a["epic_id"] else None, now),
    ]


async def unmerge_tasks(repo, a, into_id, *, items, status, actor, now) -> None:
    """Undo a merge the filing reader made: `a` is open again with the records it had, those that are still where the merge
    put them."""
    b = await _one(repo, "select * from tasks where id = ?", (into_id,), "task not found")
    from .ask_tasks import task_stmts  # it needs moves, which needs this file

    questions = await merged_questions.bring_back(repo, a, b, actor=actor, now=now)
    gained = (await merged_questions.took_by(repo, a)).get("refs", [a["key"]])
    refs = [r for r in json.loads(b["refs"] or "[]") if r not in gained]
    filing = "epic" if a["epic_id"] else "standalone"
    here = "task_id = ? and id in (select value from json_each(?))"
    where = (into_id, json.dumps(items))
    await repo.batch([
        (_MERGED_ITEMS.partition(" where ")[0] + f" where {here}",
         (now, actor, "api", json.dumps({"task_key": a["key"], "from_task_key": b["key"], "undo": True}), *where)),
        ("update tasks set status = ?, merged_into = null, updated_at = ? where id = ? and merged_into = ?", (status, now, a["id"], into_id)),
        (f"update items set task_id = ?, epic_id = ?, project_id = ?, filing = ?, updated_at = ? where {here}",
         (a["id"], a["epic_id"], a["project_id"], filing, now, *where)),
        ("update tasks set refs = ?, updated_at = ? where id = ?", (json.dumps(refs), now, into_id)),
        _ev(now, actor, "task", a["id"], "task.status_changed", {"from": "canceled", "to": status, "reason": f"Not the same work as {b['key']}"}),
        _ev(now, actor, "task", into_id, "task.updated", {"refs": {"from": json.loads(b["refs"] or "[]"), "to": refs}}),
        *questions,
        # Its question may have been answered meanwhile: then it closes, as it would have.
        *(task_stmts(a["reply_code"], actor=actor, via="api", now=now) if a["reply_code"] else ()),
        *_edited_epic(a["epic_id"], now), *_edited_epic(b["epic_id"] if b["epic_id"] != a["epic_id"] else None, now),
    ])
    await recompute_epics(repo, {a["epic_id"], b["epic_id"]} - {None}, actor=actor, via="api", now=now)


async def link_item(repo, *, item_id, task_key, actor, now) -> dict:
    item = await _item(repo, item_id)
    task = await _task(repo, task_key)
    for _ in range(MERGE_DEPTH):  # a merged-away key links to its survivor, as in ingest
        if task["status"] != "canceled" or not task["merged_into"]:
            break
        task = await _one(repo, "select * from tasks where id = ?", (task["merged_into"],), f"task {task_key} not found")
    if task["status"] == "canceled":
        raise ValidationError(f"task {task_key} is canceled")
    if item["task_id"] == task["id"]:
        return item
    await check_issue_task(repo, item, task_id=task["id"])
    stmts = _link_stmts(item, task_sql="?", task_args=(task["id"],), epic_id=task["epic_id"],
                        project_id=task["project_id"], actor=actor, now=now, payload={"task_key": task_key})
    if item["task_id"]:
        stmts.append(filed_away_stmt("item", item_id, "task", item["task_id"], actor=actor, now=now))
        stmts += empty_tasks.cancel_stmts(item["task_id"], to=task["key"], item=item, actor=actor, via="api", now=now)
    await repo.batch(stmts)
    await recompute_epics(repo, {item["epic_id"], task["epic_id"]} - {None}, actor=actor, via="api", now=now)
    return await _item(repo, item_id)


async def unlink_item(repo, *, item_id, actor, now, filing="unfiled") -> dict:
    item = await _item(repo, item_id)
    if item["filing"] == filing and item["task_id"] is None:
        return item
    old = await repo.first("select key from tasks where id = ?", (item["task_id"],)) if item["task_id"] else None
    stmts = [
        ("update items set task_id = null, epic_id = null, filing = ?, updated_at = ? where id = ?",
         (filing, now, item_id)),
        _ev(now, actor, "item", item_id, "item.unlinked" if filing == "unfiled" else "item.filed",
            {"task_key": old and old["key"], "filing": filing}),
        *_edited_epic(item["epic_id"], now),
    ]
    if item["task_id"]:
        stmts += _edited_task(item["task_id"], now)
        stmts.append(filed_away_stmt("item", item_id, "task", item["task_id"], actor=actor, now=now))
        stmts += empty_tasks.cancel_stmts(item["task_id"], item=item, actor=actor, via="api", now=now,
                                          reason=empty_tasks.IGNORED if filing == "ignored" else empty_tasks.UNFILED)
    await repo.batch(stmts)
    await recompute_epics(repo, {item["epic_id"]} - {None}, actor=actor, via="api", now=now)
    return await _item(repo, item_id)


# --- doc links (docs/design-lifecycle-evidence.md) ---

DOC_LINK_COLS = "kind, ref, title, role, added_by, added_at"


async def _doc_subject(repo, key) -> tuple[str, dict]:
    """("epic" | "task", row) for a key; a merged-away task key resolves to its survivor."""
    if re.fullmatch(EPIC_KEY, key):
        return "epic", await _epic(repo, key)
    task = await _task(repo, key)
    for _ in range(MERGE_DEPTH):
        if task["status"] != "canceled" or not task["merged_into"]:
            break
        task = await _one(repo, "select * from tasks where id = ?", (task["merged_into"],), f"task {key} not found")
    return "task", task


async def doc_links_of(repo, stype, sid, writer=None) -> list[dict]:
    sql = f"select {DOC_LINK_COLS} from doc_links where subject_type = ? and subject_id = ?"
    args: tuple = (stype, sid)
    if writer is not None:
        sql += " and added_by = ?"
        args += (writer,)
    return await repo.query(sql + " order by id", args)


async def put_doc_links(repo, principal, body: DocLinksPut, *, now: int) -> dict:
    """Replace the links this writer (principal name) added to one task or epic; other writers' links stay.
    A link another writer already holds (same role and ref) stays theirs. One doc_links.replaced event."""
    writer = principal.name
    stype, row = await _doc_subject(repo, body.subject)
    sid = row["id"]
    current = await doc_links_of(repo, stype, sid)
    before = [r for r in current if r["added_by"] == writer]
    others = {(r["role"], r["ref"]) for r in current if r["added_by"] != writer}
    links, seen = [], set()
    for link in body.links:
        if (link.role, link.ref) not in seen:
            seen.add((link.role, link.ref))
            if (link.role, link.ref) not in others:
                links.append(link)
    old = {(r["role"], r["ref"]) for r in before}
    added = [link.ref for link in links if (link.role, link.ref) not in old]
    removed = [r["ref"] for r in before if (r["role"], r["ref"]) not in seen]
    stmts = [("delete from doc_links where subject_type = ? and subject_id = ? and added_by = ?", (stype, sid, writer))]
    for link in links:
        prev = next((r for r in before if (r["role"], r["ref"]) == (link.role, link.ref)), None)
        stmts.append(("insert or ignore into doc_links(subject_type, subject_id, kind, ref, title, role, added_by, "
                      "added_at) values (?, ?, ?, ?, ?, ?, ?, ?)",
                      (stype, sid, link.kind, link.ref, link.title, link.role, writer,
                       prev["added_at"] if prev else now)))
    stmts.append(_ev(now, writer, stype, sid, "doc_links.replaced",
                     {"writer": writer, "added": added, "removed": removed}))
    await repo.batch(stmts)
    return {"subject": row["key"], "links": await doc_links_of(repo, stype, sid, writer)}
