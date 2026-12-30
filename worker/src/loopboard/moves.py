"""Moving epics and tasks to another project (docs/design-project-moves.md).

A move changes the rows in place: each task and epic keeps its id, so its items, decisions, doc links,
relations, runner messages and events stay attached. It gets the next free key of the target project;
its old key is kept in `key_redirects`, so links, reads, writes and title prefixes that name it still
reach it, and the old project never hands that key out again.

`plan` only reads and returns everything the move would change with the old values, which is also the
undo data. `apply` writes it in one batch, refusing a plan the board has moved away from; `undo` puts
the old values back. `reorganise` then files moved tasks into new epics of the target project and
renames epics there, through the normal write functions.
"""
import json
import re

from . import writes
from .model import EpicIn, EpicPatch, TaskPatch, ValidationError
from .recompute import _qs, chunks, recompute_epics
from .redirects import NEXT_EPIC_SEQ, NEXT_TASK_SEQ

EVENT = "insert into events(at, actor, via, subject_type, subject_id, kind, payload) values(?, ?, 'move', ?, ?, ?, ?)"
DECISION_EVENT = ("insert into decision_events(decision_id, at, actor, via, kind, payload) "
                  "values(?, ?, ?, 'move', 'decision.moved', ?)")
_STRIP = re.compile(r"[\s_-]+")


def _norm(text) -> str:
    return _STRIP.sub("", text or "").lower()


def _has_word(texts, words) -> bool:
    flat = [_norm(t) for t in texts if t]
    return any(w in t for w in words for t in flat)


async def _in(repo, sql: str, ids, args=()) -> list[dict]:
    """`sql` with one `{}` for an `in (...)` list, run per chunk of ids."""
    out: list[dict] = []
    for part in chunks(sorted(set(ids)), 90):
        out += await repo.query(sql.format(_qs(len(part))), [*args, *part])
    return out


async def plan(repo, *, src: str, dst: str, epics=(), tasks=(), keep=(), words=(), keep_decisions=()) -> dict:
    """What moving `epics` (with their tasks, less `keep`) and `tasks` from `src` to `dst` changes.
    Tasks merged into a moving task move too, so their keys keep resolving. Items and decisions that are
    in `src` but on no task or epic move when their text has one of `words` (matched like the connectors'
    routing rules), unless they are in `keep_decisions`. Problems are listed, never guessed around; `apply`
    refuses a plan with any."""
    spec = {"src": src, "dst": dst, "epics": list(epics), "tasks": list(tasks), "keep": list(keep),
            "words": list(words), "keep_decisions": list(keep_decisions)}
    out = {"spec": spec, "problems": [], "epics": [], "tasks": [], "kept": [], "items": [], "decisions": [],
           "no_word": [], "word_left": []}
    projects = {r["key"]: r["id"] for r in await repo.query("select id, key from projects where key in (?, ?)",
                                                            (src, dst))}
    for k in (src, dst):
        if k not in projects:
            out["problems"].append(f"project {k} not found")
    if out["problems"]:
        return out
    sid, did = projects[src], projects[dst]
    out["src_id"], out["dst_id"] = sid, did
    norm_words = [w for w in dict.fromkeys(_norm(w) for w in words) if w]

    src_epics = {e["key"]: e for e in await repo.query(
        "select id, key, seq, title, project_id from epics where project_id = ? order by seq", (sid,))}
    src_tasks = await repo.query("select id, key, seq, epic_id, status, merged_into, summary, reply_code from tasks "
                                 "where project_id = ? order by seq", (sid,))
    by_key = {t["key"]: t for t in src_tasks}
    by_id = {t["id"]: t for t in src_tasks}
    epic_key_of = {e["id"]: k for k, e in src_epics.items()}

    async def elsewhere(table, key):
        return await repo.first(f"select id from {table} where key = ?", (key,)) is not None

    moved_epics = []
    for k in dict.fromkeys(epics):
        if k in src_epics:
            moved_epics.append(src_epics[k])
        else:
            out["problems"].append(f"epic {k} is not in {src}" if await elsewhere("epics", k) else f"epic {k} not found")
    moved_epic_ids = {e["id"] for e in moved_epics}
    listed = []
    for k in dict.fromkeys(tasks):
        if k in by_key:
            listed.append(by_key[k]["id"])
        else:
            out["problems"].append(f"task {k} is not in {src}" if await elsewhere("tasks", k) else f"task {k} not found")
    kept = []
    for k in dict.fromkeys(keep):
        t = by_key.get(k)
        if t is None or t["epic_id"] not in moved_epic_ids:
            out["problems"].append(f"kept task {k} is not in a moved epic")
        else:
            kept.append(t["id"])

    why: dict[int, str] = {}
    for t in src_tasks:
        if t["epic_id"] in moved_epic_ids and t["id"] not in kept:
            why[t["id"]] = f"epic {epic_key_of[t['epic_id']]}"
    for i in listed:
        why.setdefault(i, "listed")
    grew = True
    while grew:  # a merged-away task follows its survivor, so its key keeps resolving
        grew = False
        for t in src_tasks:
            if t["id"] not in why and t["merged_into"] in why:
                why[t["id"]] = f"merged into {by_id[t['merged_into']]['key']}"
                grew = True

    # A question's own task goes with the task the question is about, when it sat in the same epic: one elsewhere was placed there.
    codes = {t["reply_code"]: t for t in src_tasks if t["reply_code"] and t["id"] not in why and not t["merged_into"]}
    for d in await _in(repo, "select reply_code, task_id from decisions where task_id in ({})", list(why)) if codes else ():
        t = codes.get(d["reply_code"])
        if t is not None and t["epic_id"] == by_id[d["task_id"]]["epic_id"]:
            why[t["id"]] = f"the question {d['reply_code']} about {by_id[d['task_id']]['key']}"

    labelled = await _in(repo, "select tl.task_id, group_concat(l.name, ', ') as names from task_labels tl "
                               "join labels l on l.id = tl.label_id where tl.task_id in ({}) group by tl.task_id", why)
    for r in labelled:
        out["problems"].append(f"task {by_id[r['task_id']]['key']} has labels ({r['names']}): labels are per "
                               "project; remove them first")

    seq = ((await repo.first(NEXT_EPIC_SEQ, (did, did)))["m"] or 0)
    for e in moved_epics:
        seq += 1
        out["epics"].append({"id": e["id"], "old_key": e["key"], "new_key": f"{dst}-E{seq}", "old_seq": e["seq"],
                             "new_seq": seq, "title": e["title"]})
    seq = ((await repo.first(NEXT_TASK_SEQ, (did, did)))["m"] or 0)
    moving = [t for t in src_tasks if t["id"] in why]
    for t in moving:
        seq += 1
        out["tasks"].append({"id": t["id"], "old_key": t["key"], "new_key": f"{dst}-{seq}", "old_seq": t["seq"],
                             "new_seq": seq, "old_epic_id": t["epic_id"],
                             "new_epic_id": t["epic_id"] if t["epic_id"] in moved_epic_ids else None,
                             "status": t["status"], "summary": t["summary"], "why": why[t["id"]]})
    new_epic = {t["id"]: t["new_epic_id"] for t in out["tasks"]}
    out["kept"] = [{"id": i, "key": by_id[i]["key"], "old_epic_id": by_id[i]["epic_id"], "summary": by_id[i]["summary"]}
                   for i in kept]

    cols = "select id, task_id, project_id, epic_id, filing, title, branch from items"
    linked = await _in(repo, cols + " where task_id in ({})", [*why, *kept])
    epic_only = await _in(repo, cols + " where task_id is null and epic_id in ({})", moved_epic_ids)
    loose = await repo.query(cols + " where project_id = ? and task_id is null and epic_id is null", (sid,))
    titles: dict[int, list] = {}
    for i in linked:
        titles.setdefault(i["task_id"], []).extend([i["title"], i["branch"]])
        if i["task_id"] in why:
            e = new_epic[i["task_id"]]
            new = {"project_id": did, "epic_id": e, "filing": "epic" if e else "standalone"}
        else:
            new = {"project_id": i["project_id"], "epic_id": None, "filing": "standalone"}
        _item_change(out, i, new)
    for i in epic_only:
        _item_change(out, i, {"project_id": did, "epic_id": i["epic_id"], "filing": i["filing"]})
    for i in loose:
        if norm_words and _has_word([i["title"], i["branch"]], norm_words):
            _item_change(out, i, {"project_id": did, "epic_id": None, "filing": i["filing"]})

    decs = await repo.query("select id, reply_code, project_id, task_id, epic_id, question from decisions "
                            "where project_id = ?", (sid,))
    decs += [d for d in await _in(repo, "select id, reply_code, project_id, task_id, epic_id, question from decisions "
                                        "where project_id is not ? and task_id in ({})", why, (sid,))]
    for d in sorted({d["id"]: d for d in decs}.values(), key=lambda d: d["id"]):
        free = d["task_id"] is None and d["epic_id"] is None
        if d["task_id"] in why or d["epic_id"] in moved_epic_ids or (
                free and d["project_id"] == sid and d["reply_code"] not in keep_decisions and norm_words
                and _has_word([d["question"]], norm_words)):
            if d["project_id"] != did:
                out["decisions"].append({"id": d["id"], "reply_code": d["reply_code"], "old_project_id": d["project_id"],
                                         "question": d["question"]})

    if norm_words:
        out["no_word"] = [{"old_key": t["old_key"], "summary": t["summary"], "why": t["why"]} for t in out["tasks"]
                          if not _has_word([t["summary"], *titles.get(t["id"], [])], norm_words)]
        out["word_left"] = [{"key": t["key"], "summary": t["summary"]} for t in src_tasks
                            if t["id"] not in why and _has_word([t["summary"], *titles.get(t["id"], [])], norm_words)]
    return out


def _item_change(out, i, new):
    old = {k: i[k] for k in ("project_id", "epic_id", "filing")}
    if old != new:
        out["items"].append({"id": i["id"], "title": i["title"], "old": old, "new": new})


def _essence(p: dict):
    """What a plan writes and what it expects to find, to compare a stored plan with a fresh one."""
    return (p["problems"], [(e["id"], e["old_key"], e["new_key"]) for e in p["epics"]],
            [(t["id"], t["old_key"], t["new_key"], t["old_epic_id"], t["new_epic_id"]) for t in p["tasks"]],
            [(k["id"], k["old_epic_id"]) for k in p["kept"]],
            [(i["id"], i["old"], i["new"]) for i in p["items"]],
            [(d["id"], d["old_project_id"]) for d in p["decisions"]])


def _grouped_items(items, side: str):
    groups: dict[tuple, list[int]] = {}
    for i in items:
        v = i[side]
        groups.setdefault((v["project_id"], v["epic_id"], v["filing"]), []).append(i["id"])
    return groups


def _stmts(p: dict, *, actor: str, now: int, back: bool) -> list:
    src, dst, sid, did = p["spec"]["src"], p["spec"]["dst"], p["src_id"], p["dst_id"]
    frm, to, fid, tid = (dst, src, did, sid) if back else (src, dst, sid, did)
    stmts = []
    for e in p["epics"]:
        old, new = (e["new_key"], e["old_key"]) if back else (e["old_key"], e["new_key"])
        seq = e["old_seq"] if back else e["new_seq"]
        stmts += [
            ("update epics set project_id = ?, seq = ?, key = ?, updated_at = ? where id = ? and key = ? "
             "and project_id = ?", (tid, seq, new, now, e["id"], old, fid)),
            (EVENT, (now, actor, "epic", e["id"], "epic.moved",
                     json.dumps({"from": old, "to": new, "from_project": frm, "to_project": to, "undo": back}))),
            ("delete from key_redirects where old_key = ? and subject_id = ?", (e["old_key"], e["id"])) if back else
            ("insert into key_redirects(old_key, subject_type, subject_id, project_id, seq, created_at) "
             "values (?, 'epic', ?, ?, ?, ?)", (e["old_key"], e["id"], sid, e["old_seq"], now)),
        ]
    for t in p["tasks"]:
        old, new = (t["new_key"], t["old_key"]) if back else (t["old_key"], t["new_key"])
        seq, epic = (t["old_seq"], t["old_epic_id"]) if back else (t["new_seq"], t["new_epic_id"])
        stmts += [
            ("update tasks set project_id = ?, seq = ?, key = ?, epic_id = ?, updated_at = ? where id = ? and key = ? "
             "and project_id = ?", (tid, seq, new, epic, now, t["id"], old, fid)),
            (EVENT, (now, actor, "task", t["id"], "task.moved",
                     json.dumps({"from": old, "to": new, "from_project": frm, "to_project": to, "undo": back}))),
            ("delete from key_redirects where old_key = ? and subject_id = ?", (t["old_key"], t["id"])) if back else
            ("insert into key_redirects(old_key, subject_type, subject_id, project_id, seq, created_at) "
             "values (?, 'task', ?, ?, ?, ?)", (t["old_key"], t["id"], sid, t["old_seq"], now)),
        ]
    epic_keys = {e["id"]: e for e in p["epics"]}
    for k in p["kept"]:
        epic = k["old_epic_id"] if back else None
        ek = epic_keys.get(k["old_epic_id"], {})
        stmts += [
            ("update tasks set epic_id = ?, updated_at = ? where id = ? and project_id = ?", (epic, now, k["id"], sid)),
            (EVENT, (now, actor, "task", k["id"], "task.updated",
                     json.dumps({"epic_key": {"from": None, "to": ek.get("old_key")} if back
                                 else {"from": ek.get("old_key"), "to": None},
                                 "why": f"its epic moved to {dst}" if not back else "move undone"}))),
        ]
    for (project_id, epic_id, filing), ids in _grouped_items(p["items"], "old" if back else "new").items():
        for part in chunks(ids, 90):
            stmts.append((f"update items set project_id = ?, epic_id = ?, filing = ?, updated_at = ? "
                          f"where id in ({_qs(len(part))})", (project_id, epic_id, filing, now, *part)))
    for d in p["decisions"]:
        project = d["old_project_id"] if back else did
        stmts += [
            ("update decisions set project_id = ?, updated_at = ?, seq = (select coalesce(max(seq), 0) + 1 from "
             "decisions) where id = ?", (project, now, d["id"])),
            (DECISION_EVENT, (d["id"], now, actor, json.dumps({"from_project": frm, "to_project": to, "undo": back}))),
        ]
    return stmts


# The next free task seq of the target project, counting keys that moved away (like NEXT_TASK_SEQ).
_DST = "(select dst from {m})"
_NEXT_SEQ = ("(select coalesce(max(x), 0) + 1 from (select max(seq) as x from tasks where project_id = " + _DST +
             " union all select max(seq) from key_redirects where subject_type = 'task' and project_id = " + _DST + "))")
_TO_KEY = "(select key from projects where id = " + _DST + ") || '-' || " + _NEXT_SEQ
_FOLLOW = [
    ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
     "select ?, ?, ?, 'task', t.id, 'task.moved', json_object('from', t.key, 'to', " + _TO_KEY + ", "
     "'from_project', (select key from projects where id = t.project_id), "
     "'to_project', (select key from projects where id = " + _DST + "), 'undo', json('false'), "
     "'why', (select why from {m}), 'follows', (select follows from {m})) "
     "from tasks t where t.id = (select id from {m})", ("now", "actor", "via")),
    ("insert into key_redirects(old_key, subject_type, subject_id, project_id, seq, created_at) "
     "select t.key, 'task', t.id, t.project_id, t.seq, ? from tasks t where t.id = (select id from {m})", ("now",)),
    ("update items set project_id = " + _DST + ", epic_id = null, "
     "filing = case when filing = 'epic' then 'standalone' else filing end, updated_at = ? "
     "where task_id = (select id from {m})", ("now",)),
    ("update decisions set project_id = " + _DST + ", updated_at = ?, "
     "seq = (select coalesce(max(seq), 0) + 1 from decisions) "
     "where task_id = (select id from {m}) and project_id is not " + _DST, ("now",)),
    # The task's own update goes last: until it runs, `pick` still returns the task.
    ("update tasks set project_id = " + _DST + ", seq = " + _NEXT_SEQ + ", key = " + _TO_KEY + ", epic_id = null, "
     "updated_at = ? where id = (select id from {m})", ("now",)),
]
_PART = re.compile(r"(\{m\}|\?)")


def follow_stmts(pick: str, args, *, actor: str, via: str, now: int) -> list:
    """Move one task to another project by itself, as statements for a write batch (no read of their own): the
    writes `apply` makes for one task with no epic. It gets the next free key of the target project; its old key
    goes to `key_redirects`, so it keeps resolving; one `task.moved` event carries `why` and `follows`; it leaves
    its epic; its items follow it (an epic filing becomes standalone), and so do decisions linked to it. `pick` is a
    select of `id, dst, why, follows` (`args` its parameters) that returns the task while it has not moved and
    nothing after, so the statements are a no-op when there is nothing to move."""
    m, own = f"(select * from ({pick}) limit 1)", {"now": now, "actor": actor, "via": via}
    out = []
    for template, names in _FOLLOW:
        sql, vals, names = [], [], list(names)
        for part in _PART.split(template):
            if part == "{m}":
                sql.append(m)
                vals.extend(args)
            elif part == "?":
                sql.append("?")
                vals.append(own[names.pop(0)])
            else:
                sql.append(part)
        out.append(("".join(sql), tuple(vals)))
    return out


def _touched(p: dict) -> set:
    return ({e["id"] for e in p["epics"]} | {t["old_epic_id"] for t in p["tasks"]}
            | {k["old_epic_id"] for k in p["kept"]}) - {None}


async def apply(repo, p: dict, *, actor: str, now: int) -> dict:
    """Write a plan in one batch. Refused (ValidationError) when it has problems, and (Conflict) when a
    fresh plan of the same spec differs: the board moved on, so dry-run again."""
    if p["problems"]:
        raise ValidationError("the plan has problems: " + "; ".join(p["problems"]))
    if _essence(await plan(repo, **p["spec"])) != _essence(p):
        raise writes.Conflict("the board changed since this plan was made; make a new plan")
    changes = await writes._batch(repo, _stmts(p, actor=actor, now=now, back=False), "a moved key is taken")
    await recompute_epics(repo, _touched(p), actor=actor, via="move", now=now)
    return {"epics": len(p["epics"]), "tasks": len(p["tasks"]), "kept": len(p["kept"]), "items": len(p["items"]),
            "decisions": len(p["decisions"]), "statements": len(changes)}


async def undo(repo, p: dict, *, actor: str, now: int) -> dict:
    """Put back the old keys, projects, epics and filings a plan's apply changed, and drop its redirects."""
    changes = await writes._batch(repo, _stmts(p, actor=actor, now=now, back=True), "an old key is taken")
    await recompute_epics(repo, _touched(p), actor=actor, via="move", now=now)
    return {"statements": len(changes)}


async def move_one(repo, *, key: str, dst: str, actor: str, now: int) -> dict:
    """Move one task with all that is on it to another project; the plan it returns is what `undo_one` takes."""
    src = (await writes._one(repo, "select p.key from tasks t join projects p on p.id = t.project_id where t.key = ?", (key,), f"task {key} not found"))["key"]
    p = await plan(repo, src=src, dst=dst, tasks=[key])
    await apply(repo, p, actor=actor, now=now)
    return p


async def undo_one(repo, p: dict, *, actor: str, now: int) -> bool:
    """Take it back. False when any of it was moved, filed or merged since: a part of it would land where it never was."""
    for t in p["tasks"]:
        row = await repo.first("select key, epic_id from tasks where id = ?", (t["id"],))
        if row != {"key": t["new_key"], "epic_id": t["new_epic_id"]}:
            return False
    items = await _in(repo, "select id, project_id, epic_id, filing from items where id in ({})", [i["id"] for i in p["items"]])
    now_at = {i.pop("id"): i for i in items}
    kept = [i for i in p["items"] if now_at.get(i["id"]) == i["new"]]
    decisions = {d["id"] for d in await _in(repo, "select id from decisions where project_id = ? and id in ({})", [d["id"] for d in p["decisions"]], (p["dst_id"],))}
    await undo(repo, {**p, "items": kept, "decisions": [d for d in p["decisions"] if d["id"] in decisions]}, actor=actor, now=now)
    return True


EPIC_FIELDS = set(EpicIn.model_fields)


async def reorganise(repo, *, project: str, new_epics=(), renames=None, actor: str, now: int) -> dict:
    """Inside one project: make each new epic (found by title when it exists) and file its tasks, named by
    current or old key, into it; then rename epics. Idempotent."""
    log = {"epics_created": [], "tasks_filed": [], "renamed": []}
    pid = (await writes._project(repo, project))["id"]
    for spec in new_epics:
        row = await repo.first("select key from epics where project_id = ? and title = ?", (pid, spec["title"]))
        if row is None:
            body = EpicIn(**{k: v for k, v in spec.items() if k in EPIC_FIELDS})
            key = (await writes.create_epic(repo, project_key=project, body=body, actor=actor, now=now))["key"]
            log["epics_created"].append(key)
        else:
            key = row["key"]
        epic = await writes._epic(repo, key)
        for k in spec.get("tasks", []):
            t = await writes._task(repo, k)
            if t["project_id"] != pid:
                raise ValidationError(f"task {k} is not in {project}")
            if t["epic_id"] != epic["id"]:
                await writes.patch_task(repo, key=t["key"], changes=TaskPatch(epic_key=key), actor=actor, now=now)
                log["tasks_filed"].append({"key": t["key"], "named": k, "epic": key})
    for key, title in (renames or {}).items():
        e = await writes._epic(repo, key)
        if e["project_id"] != pid:
            raise ValidationError(f"epic {key} is not in {project}")
        if e["title"] != title:
            await writes.patch_epic(repo, key=e["key"], changes=EpicPatch(title=title), actor=actor, now=now)
            log["renamed"].append({"key": e["key"], "from": e["title"], "to": title})
    return log


async def unreorganise(repo, log: dict, *, actor: str, now: int) -> None:
    """Undo a reorganise log after `undo` put the tasks back: renames revert, the epics it made are canceled
    (an epic is never deleted; its events stay)."""
    for r in log.get("renamed", []):
        await writes.patch_epic(repo, key=r["key"], changes=EpicPatch(title=r["from"]), actor=actor, now=now)
    for key in log.get("epics_created", []):
        await writes.patch_epic(repo, key=key, changes=EpicPatch(manual_column="canceled"), actor=actor, now=now)
