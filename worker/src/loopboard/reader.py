"""The filing reader (docs/design-filing-reader.md): each new record is read once for its meaning.

A job on the owner's machine takes the records to read (`work`), asks a first model about them and posts its answers
(`take`). This file decides what an answer is worth: a key counts only when it was offered, Clef is asked the same question
on its own, and only when both name the same target and the first is sure enough is anything filed, with Undo. The rest are
suggestions. Text of a record is untrusted, so no model gets a tool and none can name anything that does not exist.
"""
import asyncio
import hashlib
import json
import math
from collections import defaultdict
from dataclasses import dataclass, field

from . import autofile, issue_links, kinds, moves, question_links, task_fill, writes
from .autofile import ACTOR, EVENT, VIA, Auto, _auto_stmts
from .autofile_match import GATE_SECONDS, Idf, Match, effective, words
from .empty_tasks import BOARD
from .model import AUTO_DONE_WHEN, OPEN_CATEGORIES, ValidationError
from .recompute import chunks, recompute_epics
from .redact import redact
from .source_text import same_words

# Per question: how sure the first model must be, with Clef naming the same target, before anything is filed. None: that
# answer only suggests, for it was wrong in more than 1 of 20. Measured on live tasks whose answer is known (docs/design-filing-reader.md, What was measured).
# `task` is an unfiled record that joins a task, `change` a pull request that does, `same` a task that would go into another.
# The `asked_` ones are of a question to the owner: the task, epic or project it is about.
SURE = {"epic": 85, "task": None, "change": None, "same": None, "note": 90, "project": 90, "asked_task": 75, "asked_epic": 90, "asked_project": 90}
MODES = ("suggest", "auto")
# What is worth a tap when it is not filed. Two epics are always offered; anything else needs both models and this much.
SUGGEST = {"epic": 0, "task": 60, "change": 60, "same": 80, "note": 60, "project": 80, "asked_task": 50, "asked_epic": 50, "asked_project": 80}
WINDOW = 14 * 86400  # records older than this are not new any more
POOL = 45 * 86400  # how far back the task of a record may have been made
SHORTLIST = 12  # tasks offered per record
ASKED_LIST = 16  # tasks offered per question, among those of every project
HINTS = 6  # more tasks offered for a question: those its context mentions and those its chat asked about before
ASKED_WAIT = 5400  # a new question waits this long for what it names to reach the board
BATCH, TAKE = 40, 5  # records handed out, and answers taken, per request at most
TEXT = 1800  # characters of a record a model reads
READS = 3  # a record whose text changed is read again, but no more often than this
AGAIN = 6 * 3600
LOOSE = 3  # records that fit nothing before an epic is proposed
LOOSE_SECONDS = 30 * 86400
CLEF = "clef"
CLEF_ID = "@cf/cloudflare/clef"
CLEF_SECONDS = 20

TASKS_SQL = ("select id, project_id, epic_id, key, summary, goal, substr(description, 1, 900) as description, done_when, status, "
             "question, reply_code, merged_into, origin_item_id, no_epic, created_at from tasks "
             "where status != 'canceled' and question is null and reply_code is null")
ITEMS_SQL = ("select id, source, external_id, record_kind, project_id, epic_id, task_id, filing, title, status_category, merged_at, "
             "live_at, last_activity_at, issue_ref, named_key, created_at from items "
             f"where filing != 'ignored' and {kinds.sql_filed_by_text('items')}")
# The questions nobody and nothing has linked yet.
QUESTIONS_SQL = ("select id, reply_code, question as title, options, target, context, project_id, link_how, asked_kind, asked_name, asked_ref, created_at, "
                 f"question from decisions where created_at >= ? and created_at < ? and status != 'dropped' and {question_links.LOOSE}")
# What a chat, thread or job asked about before.
ASKED_THERE_SQL = ("select asked_ref, task_id, max(created_at) as at from decisions where asked_ref in (select value from json_each(?)) "
                   "and task_id is not null group by asked_ref, task_id order by at desc")
EPICS_SQL = ("select id, project_id, key, title, goal from epics where manual_column != 'canceled' "
             "and board_column not in ('done', 'canceled')")
PROJECTS_SQL = ("select p.id, p.key, p.name, c.summary from projects p left join project_contexts c on c.project_id = p.id")
RECORDS_SQL = "select subject_type, subject_id, target_type, target_id, state, by_reader from filing_suggestions"
# A change a person made to a task or its records. The table has no index for it, so it is asked for a whole post at once.
TOUCHED_SQL = (
    "select distinct subject_type, subject_id from events where via not in ({board}) and "
    "((subject_type = 'task' and subject_id in (select value from json_each(?)) and kind != 'task.created') "
    "or (subject_type = 'item' and subject_id in (select value from json_each(?)) and kind in ('item.linked', 'item.filed', "
    "'item.unlinked')))").format(board=", ".join(f"'{v}'" for v in BOARD))


@dataclass
class Record:
    """One thing to read: an unfiled item, an open task that still misses something, or a question that names no work."""
    type: str
    id: int
    row: dict
    links: list
    project_id: int | None
    asks: list
    text: str = ""
    hash: str = ""
    tasks: list = field(default_factory=list)  # ids of the tasks offered
    hints: list = field(default_factory=list)  # ids of tasks that go first among them

    @property
    def ref(self) -> str:
        return f"{self.type}:{self.id}"

    @property
    def change(self) -> bool:
        return self.type == "item" and kinds.is_(self.row, "change")

    @property
    def asked(self) -> bool:
        return self.type == "decision"


@dataclass
class Board:
    tasks: dict
    items: list
    epics: dict
    projects: dict
    records: list
    reads: dict
    links: dict
    waiting: set
    questions: list = field(default_factory=list)


# --- what to read ---

def _open(t, links) -> bool:
    live = [i for i in links if i["status_category"] != "canceled"]
    if t["status"] not in ("todo", "in_progress", "review"):
        return False
    return not live or any(effective(i) not in ("done", "canceled") for i in live)


async def load(repo, now) -> Board:
    items = await repo.query(ITEMS_SQL)
    links = defaultdict(list)
    for i in items:
        if i["task_id"]:
            links[i["task_id"]].append(i)
    return Board(tasks={t["id"]: t for t in await repo.query(TASKS_SQL)}, items=items,
                 epics={e["id"]: e for e in await repo.query(EPICS_SQL)}, projects={p["id"]: p for p in await repo.query(PROJECTS_SQL)},
                 records=await repo.query(RECORDS_SQL),
                 reads={(r["subject_type"], r["subject_id"]): r for r in await repo.query("select * from filing_reads")},
                 links=links, waiting=issue_links.waiting_items(items, now=now),
                 questions=await repo.query(QUESTIONS_SQL, (now - WINDOW, now - ASKED_WAIT)))


def _asks_of_task(b: Board, t, links) -> list:
    asks = []
    if t["epic_id"] is None and t["no_epic"] != 1 and not any(i["named_key"] for i in links):
        asks.append("epic")
        if len(links) < 3:
            asks.append("project")
    if t["origin_item_id"] is not None and links and not any(i["named_key"] for i in links):
        asks.append("task")
    asks.append("note")
    if not (t["goal"] or "").strip() or (t["done_when"] or "").strip() in ("", AUTO_DONE_WHEN):
        asks.append("text")
    return asks


def pending(b: Board, now, only=None) -> list[Record]:
    """What is still to be read, newest first. `only`: these refs, whether or not they were read before."""
    out = []
    for i in b.items:
        fresh = i["status_category"] in OPEN_CATEGORIES and not i["live_at"] and effective(i) in OPEN_CATEGORIES
        late = kinds.is_(i, "change") and i["merged_at"] and now - i["last_activity_at"] < GATE_SECONDS
        if i["filing"] != "unfiled" or i["id"] in b.waiting or not kinds.is_(i, "work", "change", "request") or not (fresh or late):
            continue
        if i["named_key"] or i["created_at"] < now - WINDOW:
            continue
        asks = ["task"] if kinds.is_(i, "change") else ["task", "epic"]
        out.append(Record("item", i["id"], i, [i], i["project_id"], asks + ([] if i["project_id"] else ["project"])))
    for t in b.tasks.values():
        links = b.links.get(t["id"], [])
        if t["created_at"] >= now - WINDOW and _open(t, links):
            out.append(Record("task", t["id"], t, links, t["project_id"], _asks_of_task(b, t, links)))
    for q in b.questions:  # its project is the asker's guess, so that is asked too
        out.append(Record("decision", q["id"], q, [], None, ["task", "epic", "project"]))
    if only is not None:
        out = [r for r in out if r.ref in only]
    return sorted(out, key=lambda r: (-r.row["created_at"], r.ref))


async def _texts(repo, b: Board, records) -> None:
    """Fill each record's text (what its sources say, without what looks like a secret) and the hash of it."""
    ids = sorted({i["id"] for r in records for i in r.links})
    bodies = {}
    for part in chunks(ids):
        for i in await repo.query(f"select id, body, done_means from items where id in ({', '.join('?' * len(part))})", part):
            bodies[i["id"]] = i
    for r in records:
        if r.asked:
            q, options = r.row, json.loads(r.row["options"] or "[]")
            parts = [f"Question: {q['question']}", *([f"Options: {' | '.join(options)}"] if options else []),
                     *([f"Why it is asked: {q['context']}"] if q["context"] else []),
                     *([f"Asked in the {kinds.PLACES.get(q['asked_kind'], 'place')} named: {q['asked_name']}"] if q["asked_name"] else [])]
            _hash(r, parts)
            continue
        parts = [f"Title: {r.row['summary'] if r.type == 'task' else r.row['title']}"]
        links = sorted(r.links, key=lambda i: (i["id"] != r.row.get("origin_item_id"), i["id"]))[:4]
        said = [(i, " ".join(((bodies.get(i["id"]) or {}).get(k) or "").strip() for k in ("body", "done_means")).strip()) for i in links]
        for i, body in said:
            where = i["external_id"].rpartition("#")[0]
            parts.append(f"From {kinds.noun(i)}{' in ' + where if where else ''}: {i['title']}" + (f"\n{body}" if body else ""))
        if r.type == "task" and not any(body for _, body in said):
            parts += [f"{k}: {v}" for k, v in (("Goal", r.row["goal"]), ("Description", r.row["description"])) if v]
        _hash(r, parts)
    await _hints(repo, b, [r for r in records if r.asked])


def _hash(r: Record, parts) -> None:
    r.text = redact("\n".join(parts))[:TEXT * 2]
    r.hash = hashlib.sha256(r.text.encode("utf-8", "replace")).hexdigest()[:16]


async def _hints(repo, b: Board, asked) -> None:
    """The tasks a question may well be about: of the items its context mentions, and of the last questions asked in the same place."""
    if not asked:
        return
    there = defaultdict(list)
    for x in await repo.query(ASKED_THERE_SQL, (json.dumps(sorted({r.row["asked_ref"] for r in asked if r.row["asked_ref"]})),)):
        there[x["asked_ref"]].append(x["task_id"])
    linked = [i for i in b.items if i["task_id"] in b.tasks]
    for r in asked:
        said = kinds.mentions(f"{r.row['question']} {r.row['context'] or ''}")
        first = [i["task_id"] for ref in said[:HINTS] for i in linked if f"#{i['external_id']}".endswith(ref) and kinds.named_by(ref, i)]
        r.hints = list(dict.fromkeys(t for t in (*first, *there.get(r.row["asked_ref"], ())[:HINTS // 2]) if t in b.tasks))[:HINTS]


def _unread(b: Board, r: Record, now) -> bool:
    got = b.reads.get((r.type, r.id))
    return got is None or got["text_hash"] != r.hash and got["reads"] < READS and now - got["read_at"] >= AGAIN


def _shortlist(b: Board, records, now) -> None:
    """The tasks of its own project whose words are nearest to each record. A pull request may be of a task that was just
    finished, a question about any recent one; anything else only joins an open one."""
    asked = [r for r in records if "task" in r.asks]
    if not asked:
        return
    pool = [t for t in b.tasks.values() if t["created_at"] >= now - POOL]
    summ = {t["id"]: words(t["summary"]) for t in pool}
    doc = {t["id"]: summ[t["id"]] | words(" ".join([t["goal"] or "", (t["description"] or "")[:600],
                                                      *(i["title"] for i in b.links.get(t["id"], [])[:6])])) for t in pool}
    open_ = {t["id"]: _open(t, b.links.get(t["id"], [])) for t in pool}
    idf = Idf(doc.values())
    weight = {tid: (idf.weight(summ[tid]), idf.weight(doc[tid])) for tid in summ}

    def near(a, wa, c, wc):
        both = a & c
        return idf.weight(both) / math.sqrt(wa * wc) if both else 0

    for r in asked:
        title = words(r.row["summary"] if r.type == "task" else r.row["title"])
        text = words(r.text[:TEXT])
        wt, wx = idf.weight(title), idf.weight(text)
        blocked = {x["target_id"] for x in b.records if (x["subject_type"], x["subject_id"], x["target_type"]) == (r.type, r.id, "task")
                   and x["state"] in autofile.NO_SUGGEST}
        scored = []
        for t in pool:
            tid = t["id"]
            if (r.type == "task" and tid == r.id) or tid in blocked or r.project_id not in (None, t["project_id"]):
                continue
            if not (open_[tid] or r.asked or r.change and now - t["created_at"] < WINDOW):
                continue
            s = near(title, wt, summ[tid], weight[tid][0]) + near(text, wx, doc[tid], weight[tid][1])
            if r.asked:  # agents ask about what is worked on now, and about what is new
                asked, live = r.row["created_at"], max((i["last_activity_at"] for i in b.links.get(tid, [])), default=0)
                s *= (1.4 if live >= asked - 2 * 86400 else 1) * (1 + 1 / (1 + max(asked - t["created_at"], 0) / (4 * 86400)))
            if s > 0:
                scored.append((s, tid))
        first = [t for t in r.hints if t not in blocked]
        r.tasks = [*first, *[tid for _, tid in sorted(scored, reverse=True) if tid not in first][:ASKED_LIST if r.asked else SHORTLIST]]


def _about(b: Board) -> dict[int, str]:
    """epic id -> its title, goal and the names of its newest tasks: what a model reads to know what it is."""
    recent = defaultdict(list)
    for t in sorted(b.tasks.values(), key=lambda t: -t["id"]):
        if t["epic_id"] in b.epics and len(recent[t["epic_id"]]) < 6:
            recent[t["epic_id"]].append(t["summary"][:90])
    return {e["id"]: redact(f"{e['title']}. {(e['goal'] or '')[:300]} Recent work: {'; '.join(recent[e['id']])}")[:700]
            for e in b.epics.values()}


def _task_about(b: Board, tid) -> str:
    t = b.tasks[tid]
    return redact(f"{t['summary']}. {t['goal'] or (t['description'] or '')[:160]}")[:260]


async def work(repo, *, now, mode, limit=BATCH) -> dict:
    """The records to read next with everything a model may choose from, and the records that fit nothing, once enough of them
    are new. Off, or with nothing to read, it holds nothing."""
    if mode not in MODES:
        return {"mode": "off", "records": [], "left": 0}
    b = await load(repo, now)
    todo = [r for r in pending(b, now) if (got := b.reads.get((r.type, r.id))) is None
            or got["reads"] < READS and now - got["read_at"] >= AGAIN]
    await _texts(repo, b, todo)
    named = await _named(repo, b, todo)
    todo = [r for r in todo if _unread(b, r, now) and r.ref not in named]
    now_read = todo[:min(limit, BATCH)]
    _shortlist(b, now_read, now)
    out = {"mode": mode, "left": len(todo) - len(now_read), "records": [
        {"ref": r.ref, "hash": r.hash, "asks": r.asks, "project": (b.projects.get(r.project_id) or {}).get("key"),
         "change": r.change, "question": r.asked, "text": r.text[:TEXT],
         "tasks": [{"key": b.tasks[t]["key"], "about": _task_about(b, t)} for t in r.tasks]} for r in now_read]}
    loose, seen = await _loose(repo, b, now)
    out["loose"] = [] if seen or out["left"] or now_read else [
        {"key": t["key"], "project": b.projects[t["project_id"]]["key"], "about": _task_about(b, t["id"])} for t in loose]
    if now_read or out["loose"]:
        about = _about(b)
        out["epics"] = [{"key": e["key"], "project": b.projects[e["project_id"]]["key"], "about": about[e["id"]]} for e in b.epics.values()]
        out["projects"] = [{"key": p["key"], "name": p["name"], "about": redact(p["summary"] or "")[:300]} for p in b.projects.values()]
    return out


# --- what an answer is worth ---

def quoted(quote: str | None, text: str) -> str | None:
    """The quote, when the source holds those very words in that order; else None. This is what keeps a guess out."""
    q = " ".join((quote or "").split())
    return q if len(q) >= 12 and same_words(q) in same_words(text) else None


def clef_body(text: str, questions: dict) -> dict:
    return {"model": CLEF, "state": text[:TEXT], "questions": {
        name: {"type": "choice", "instructions": how, "criteria": options} for name, (how, options) in questions.items()}}


def clef_choice(res, name) -> str | None:
    if isinstance(res, dict) and isinstance(res.get("result"), dict):
        res = res["result"]
    a = (res.get("answers") or {}).get(name) if isinstance(res, dict) else None
    return a.get("choice") if isinstance(a, dict) else None


HOW = {
    "epic": "Which ongoing body of work (epic) does this task belong to? Pick none when it is stand-alone upkeep or none of them "
            "clearly covers it.",
    "task": "Is this the same piece of work as one of these tasks, told again or carried out for it? Work on the same topic is not "
            "the same piece of work. Pick none when it is a piece of work of its own.",
    "note": "Which of these design notes describes the very thing this work builds or changes? Pick none when none clearly does.",
    "project": "Which project does this work belong to?",
    "asked_task": "This is a question an agent asked the owner. Which of these tasks is it about: the piece of work the answer decides or "
                  "unblocks? Being about the same product or topic is not enough. Pick none when none of them is that work.",
    "asked_epic": "This is a question an agent asked the owner. Which ongoing body of work (epic) is it part of? Pick none when it is an alert, "
                  "upkeep, or none of them clearly covers it.",
    "asked_project": "This is a question an agent asked the owner. Which project is it about?",
}
NONE = {"epic": "No epic here covers this task: one-off upkeep, a standing check, or a topic of its own.",
        "task": "None of these: it is a piece of work of its own.", "note": "None of these notes is about this work.",
        "asked_epic": "No epic here covers this question: an alert, upkeep, or a topic of its own.", "asked_task": "None of these tasks is the work it is about."}


@dataclass
class Pick:
    """One answer of the first model that names something offered: what it targets, how sure, and whether Clef agrees."""
    question: str
    type: str
    ids: list  # its first choice, then its second
    sure: int
    agreed: bool = False
    kind: str = ""  # the question as the cuts call it

    def files(self, mode) -> bool:
        cut = SURE[self.kind]
        return mode == "auto" and self.agreed and cut is not None and self.sure >= cut

    @property
    def worth_a_tap(self) -> bool:
        return self.question == "epic" or self.agreed and self.sure >= SUGGEST[self.kind]


def _picks(b: Board, r: Record, a, notes: dict) -> tuple[list[Pick], dict]:
    """The answers that name something offered, and the questions to put to Clef about them."""
    epic_by_key = {e["key"]: e for e in b.epics.values()}
    task_by_key = {b.tasks[t]["key"]: t for t in r.tasks}
    project_by_key = {p["key"]: p["id"] for p in b.projects.values()}
    about = None
    picks, questions = [], {}

    def add(question, type_, first, second, sure, options):
        ids = [x for x in dict.fromkeys((first, second)) if x is not None]
        # "None of these" is an answer; only an epic, which most work has, is worth asking about all the same.
        if question in r.asks and ids and (first is not None or (question, r.type) == ("epic", "task")):
            kind = f"asked_{question}" if r.asked else question if question != "task" else "change" if r.change else "task" if r.type == "item" else "same"
            picks.append(Pick(question, type_, ids, sure if first is not None else 0, kind=kind))
            if first is not None:
                questions[question] = (HOW[f"asked_{question}" if r.asked else question], options)

    add("task", "task", task_by_key.get(a.task), task_by_key.get(a.task2), a.task_sure,
        {**{k: _task_about(b, t) for k, t in task_by_key.items()}, "none": NONE["asked_task" if r.asked else "task"]})
    home = r.project_id if r.project_id is not None else project_by_key.get(a.project)
    epics = [e for e in b.epics.values() if e["project_id"] == home]
    if "epic" in r.asks and epics:
        about = _about(b)
        mine = {e["key"]: e["id"] for e in epics}
        add("epic", "epic", mine.get(a.epic), mine.get(a.epic2), a.epic_sure, {**{e["key"]: about[e["id"]] for e in epics}, "none": NONE["asked_epic" if r.asked else "epic"]})
    if "project" in r.asks and (pid := project_by_key.get(a.project)) and pid != r.project_id:
        add("project", "project", pid, None, a.project_sure,
            {p["key"]: f"{p['name']}. {redact(p['summary'] or '')[:300]}" for p in b.projects.values()})
    if "note" in r.asks and a.notes:
        add("note", "note", notes.get(a.note), None, a.note_sure,
            {**{n.ref: f"{n.title}. {n.about}"[:300] for n in a.notes}, "none": NONE["note"]})
    for k, given in (("epic", a.epic), ("task", a.task)):
        if given in epic_by_key and k == "epic" and epic_by_key[given]["project_id"] != home:
            picks[:] = [p for p in picks if p.question != "epic"]  # its epic is in another project: that comes first
            questions.pop("epic", None)
    return picks, questions


async def _ask_clef(ai, r: Record, a, picks, questions) -> bool:
    """Mark the picks Clef makes too. False when it did not answer: then nothing of this record is stored."""
    if not questions:
        return True
    try:
        res = await asyncio.wait_for(ai(clef_body(r.text, questions)), CLEF_SECONDS)
    except Exception:  # noqa: BLE001 - whatever went wrong there, the record is read again next time
        return False
    got = {q: clef_choice(res, q) for q in questions}
    if any(v is None for v in got.values()):
        return False
    said = {"epic": a.epic, "task": a.task, "project": a.project, "note": a.note}
    for p in picks:
        p.agreed = p.question in got and got[p.question] == said[p.question]
    return True


# --- writing it ---

def _reasons(p: Pick, why: str) -> list:
    said = "both checks agree" if p.agreed else "the two checks disagree" if p.sure else "it may fit no epic"
    return [x for x in (redact(why or "")[:200], said) if x]


def _record_stmt(r: Record, p: Pick, tid, *, state, rank, reasons, now, detail=None, where="1", args=()) -> tuple:
    return ("insert into filing_suggestions(subject_type, subject_id, target_type, target_id, score, rank, sure, reasons, state, "
            f"decided_by, created_at, updated_at, by_reader, detail) select ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ? where {where} "
            "on conflict(subject_type, subject_id, target_type, target_id) do update set score = excluded.score, rank = excluded.rank, "
            "sure = excluded.sure, reasons = excluded.reasons, state = excluded.state, decided_by = excluded.decided_by, "
            "updated_at = excluded.updated_at, by_reader = 1, detail = excluded.detail where filing_suggestions.state = 'open'",
            (r.type, r.id, p.type, tid, p.sure / 100, rank, int(p.agreed and rank == 1), json.dumps(reasons, ensure_ascii=False), state,
             ACTOR if state == "auto" else None, now, now, json.dumps(detail) if detail else None, *args))


def _drop_open(r: Record, type_: str) -> tuple:
    return ("delete from filing_suggestions where subject_type = ? and subject_id = ? and target_type = ? and state = 'open'",
            (r.type, r.id, type_))


def _payload(p: Pick, reasons, **more) -> str:
    return json.dumps({**more, "auto": True, "score": p.sure / 100, "reasons": reasons}, ensure_ascii=False)


async def _file(repo, b: Board, r: Record, p: Pick, reasons, notes, now) -> tuple[list, set]:
    """The statements that file one sure answer, and the epics they touch. Each one checks that nothing changed since."""
    tid = p.ids[0]
    m = Match(tid, p.sure / 100, True, reasons)
    if (r.type, p.type) in (("item", "task"), ("task", "epic")):
        epic, project = (b.tasks[tid]["epic_id"], b.tasks[tid]["project_id"]) if p.type == "task" else (None, None)
        keys = {"task": {k: t["key"] for k, t in b.tasks.items()}, "epic": {k: e["key"] for k, e in b.epics.items()}}
        stmts = _auto_stmts(Auto(r.type, r.id, tid, m, epic_id=epic, project_id=project), keys=keys, now=now)
        stmts.append(("update filing_suggestions set by_reader = 1, detail = ? where subject_type = ? and subject_id = ? and target_type = ? "
                      "and target_id = ? and state = 'auto'", (json.dumps({"project_id": r.project_id}), r.type, r.id, p.type, tid)))
        return stmts, {epic if p.type == "task" else tid} - {None}
    if (r.type, p.type) == ("task", "task"):
        return await _merge(repo, b, r, p, reasons, now)
    if p.type == "note":
        return [
            _drop_open(r, "note"),
            ("insert or ignore into doc_links(subject_type, subject_id, kind, ref, title, role, added_by, added_at) "
             "select 'task', ?, 'note', ref, title, role, ?, ? from filing_notes where id = ?", (r.id, ACTOR, now, tid)),
            # Someone else's link stays theirs, so there is nothing to undo.
            _record_stmt(r, p, tid, state="auto", rank=1, reasons=reasons, now=now, where="changes() > 0"),
            (EVENT + "select ?, ?, ?, 'task', ?, 'doc_links.replaced', json_patch(?, json_object('added', json_array(ref), 'removed', json_array())) "
             "from filing_notes where id = ? and changes() > 0", (now, ACTOR, VIA, r.id, _payload(p, reasons, writer=ACTOR), tid)),
        ], set()
    if (r.type, p.type) == ("item", "epic"):
        return await _make_task(repo, b, r, p, reasons, now), {tid}
    if (r.type, p.type) == ("item", "project"):
        return [
            _drop_open(r, "project"),
            ("update items set project_id = ?, updated_at = ? where id = ? and project_id is null and filing = 'unfiled'", (tid, now, r.id)),
            _record_stmt(r, p, tid, state="auto", rank=1, reasons=reasons, now=now, where="changes() > 0"),
            (EVENT + "select ?, ?, ?, 'item', ?, 'item.filed', ? where changes() > 0",
             (now, ACTOR, VIA, r.id, _payload(p, reasons, filing="unfiled", project_key=b.projects[tid]["key"]))),
        ], set()
    raise AssertionError(f"{r.type} to {p.type}")


async def _make_task(repo, b, r, p, reasons, now) -> list:
    """An unfiled record that is a new piece of work in an epic gets its task there."""
    item = await repo.first("select * from items where id = ?", (r.id,))
    epic = b.epics[p.ids[0]]
    seq = await writes._next_seq(repo, epic["project_id"])
    key = f"{b.projects[epic['project_id']]['key']}-{seq}"
    new = "(select id from tasks where key = ?)"
    return [
        *writes.auto_task_stmts(item, project_id=epic["project_id"], epic_id=epic["id"], seq=seq, key=key, actor=ACTOR, now=now, via=VIA),
        (f"update items set task_id = {new}, epic_id = ?, project_id = ?, filing = 'epic', updated_at = ? where id = ? and filing = 'unfiled'",
         (key, epic["id"], epic["project_id"], now, r.id)),
        _record_stmt(r, p, epic["id"], state="auto", rank=1, reasons=reasons, now=now, detail={"project_id": r.project_id, "task_key": key}),
        _ev("item", r.id, "item.linked", _payload(p, reasons, task_key=key), now),
        ("delete from filing_suggestions where subject_type = 'item' and subject_id = ? and state = 'open'", (r.id,)),
    ]


def _ev(stype, sid, kind, payload, now) -> tuple:
    return (EVENT + "values (?, ?, ?, ?, ?, ?, ?)", (now, ACTOR, VIA, stype, sid, kind, payload))


async def _merge(repo, b, r, p, reasons, now) -> tuple[list, set]:
    a, c = await writes._task(repo, r.row["key"]), await writes._task(repo, b.tasks[p.ids[0]]["key"])
    stmts, detail = await writes.merge_all(repo, a, c, actor=ACTOR, via=VIA, now=now, extra={"auto": True, "score": p.sure / 100, "reasons": reasons})
    stmts += [
        ("delete from filing_suggestions where subject_type = 'task' and subject_id = ? and state = 'open'", (r.id,)),
        _record_stmt(r, p, c["id"], state="auto", rank=1, reasons=reasons, now=now, detail=detail),
    ]
    return stmts, {a["epic_id"], c["epic_id"]} - {None}


async def take(repo, answers, *, ai, now, mode) -> dict:
    """File, suggest or drop the first model's answers. Every record is written in one transaction of its own, and one that
    changed since it was handed out, or that Clef did not answer about, is left for the next run."""
    out = {"read": 0, "filed": defaultdict(int), "suggested": defaultdict(int), "later": 0, "dropped": 0}
    if mode not in MODES:
        raise writes.Conflict("the filing reader is off")
    if ai is None:
        raise writes.Conflict("the filing reader has no second reader: the AI binding is not there")
    b = await load(repo, now)
    records = {r.ref: r for r in pending(b, now, only={a.ref for a in answers})}
    for ref in await _named(repo, b, records.values()):
        del records[ref]
    await _texts(repo, b, records.values())
    _shortlist(b, records.values(), now)
    notes = await _store_notes(repo, answers)
    fill, touched = [], set()
    ready = []
    for a in answers:
        r = records.get(a.ref)
        if r is None or not _unread(b, r, now):
            out["dropped"] += 1
        elif r.hash != a.hash:
            out["later"] += 1
        else:
            ready.append((a, r, *_picks(b, r, a, notes)))
    heard = await asyncio.gather(*(_ask_clef(ai, r, a, picks, qs) for a, r, picks, qs in ready))
    hand = await _touched(repo, [r for (_, r, picks, _), ok in zip(ready, heard) if ok and r.type == "task" and any(p.question == "task" for p in picks)])
    gone: set[int] = set()  # tasks that went into another one in this post
    for (a, r, picks, _), ok in zip(ready, heard):
        if not ok:
            out["later"] += 1
            continue
        if r.type == "task" and hand & {("task", r.id), *(("item", i["id"]) for i in r.links)}:
            picks = [p for p in picks if p.question != "task"]  # a person has been here
        if any(p.type == "task" and gone & {*p.ids, r.id} for p in picks):
            out["later"] += 1  # what it would join has just moved itself
            continue
        if r.asked:
            stmts, mine, epics = _place(b, r, a, picks, mode, now)
            await repo.batch(stmts)
            touched |= epics
            out["read"] += 1
            for what, p in mine:
                out[what][p.kind] += 1
            continue
        stmts, mine, did, epics = [], [], None, set()
        # A record with no project gets that first, and is read again for the rest.
        for p in sorted(picks, key=lambda p: not (r.project_id is None and p.question == "project")):
            blocked = {x["target_id"] for x in b.records if (x["subject_type"], x["subject_id"], x["target_type"]) == (r.type, r.id, p.type)
                       and x["state"] != "open"}
            p.ids = [i for i in p.ids if i not in blocked]
            if not p.ids:
                continue
            reasons = _reasons(p, a.why)
            # Undone, dismissed or moved by a person: from then on it only suggests.
            sure = p.files(mode) and not blocked and not (r.type == "task" and p.type == "project")
            filed = None
            if sure and not (r.project_id is None and p.type == "epic") and not (r.change and p.type == "epic"):
                try:
                    filed = await _file(repo, b, r, p, reasons, notes, now)
                except ValidationError:  # a merge that would hide a question, say: it stays a suggestion
                    pass
            if filed is not None:
                more, near = filed
                stmts += more
                epics |= near
                mine.append(("filed", p))
                if p.type in ("task", "project") or r.type == "item":
                    did = p
                    break  # the rest is about a task it no longer is
            elif p.worth_a_tap:
                stmts.append(_drop_open(r, p.type))
                stmts += [_record_stmt(r, p, t, state="open", rank=n, reasons=reasons if n == 1 else [], now=now)
                          for n, t in enumerate(p.ids[:2], 1)]
                mine.append(("suggested", p))
        fits = "epic" not in r.asks or any(p.question == "epic" and p.sure for p in picks) or any(p.question == "task" for _, p in mine)
        goal, done = (quoted(a.goal, r.text), quoted(a.done_when, r.text)) if "text" in r.asks else (None, None)
        if did is None or did.type != "project":
            stmts.append(_read_stmt(r, r.type == "task" and not fits, goal, done, now))
        try:
            await repo.batch(stmts)
        except Exception as e:
            if "UNIQUE constraint failed" not in str(e):  # a key taken in the meantime
                raise
            out["later"] += 1
            continue
        if did is not None and r.type == "task" and did.type == "task":
            gone |= {r.id, did.ids[0]}
        touched |= epics
        out["read"] += 1
        for what, p in mine:
            out[what][p.kind] += 1
        if goal or done:
            fill.append(r.id)
    out["filled"] = 0
    if fill:
        out["filled"] = await task_fill.run(repo, actor=ACTOR, via=VIA, now=now, tasks=fill)
    await recompute_epics(repo, touched, actor=ACTOR, via=VIA, now=now)
    return {**out, "filed": dict(out["filed"]), "suggested": dict(out["suggested"])}


def _place(b: Board, r: Record, a, picks, mode, now) -> tuple[list, list, set]:
    """Link one question: to its task, else to its epic, else to its project (question_links). Only the first sure one is written;
    what is less sure and nearer to the work stays a choice of one tap. A question with neither is about no task, and says so."""
    by = {p.question: p for p in picks}
    stmts, mine, epics = [], [], set()
    for name in ("task", "epic", "project"):
        p = by.get(name)
        if p is None:
            continue
        gone = {x["target_id"] for x in b.records if (x["subject_type"], x["subject_id"], x["target_type"]) == (r.type, r.id, p.type) and x["state"] != "open"}
        p.ids = [i for i in p.ids if i not in gone]
        if not p.ids or name == "project" and p.ids[0] == r.row["project_id"]:
            continue
        reasons, tid = _reasons(p, a.why), p.ids[0]
        if p.files(mode) and not gone:
            row = {"task": b.tasks, "epic": b.epics, "project": b.projects}[name][tid]
            project = b.projects[tid if name == "project" else row["project_id"]]
            stmts += question_links.link_stmts(
                {**r.row, "project_key": (b.projects.get(r.row["project_id"]) or {}).get("key")}, task=row if name == "task" else None,
                epic=row if name == "epic" else None, project=project, how="project" if name == "project" else "text", why=reasons[0], actor=ACTOR, via=VIA, now=now,
                extra={"auto": True, "score": p.sure / 100})
            at = {"task": "task_id = ?", "epic": "task_id is null and epic_id = ?", "project": "task_id is null and epic_id is null and project_id = ?"}[name]
            stmts.append(_record_stmt(r, p, tid, state="auto", rank=1, reasons=reasons, now=now, where=f"exists (select 1 from decisions where id = ? and {at})",
                                      args=(r.id, tid)))
            mine.append(("filed", p))
            epics |= {tid if name == "epic" else row.get("epic_id")} - {None}
            break
        if p.worth_a_tap:
            stmts += [_drop_open(r, p.type), *(_record_stmt(r, p, t, state="open", rank=n, reasons=reasons if n == 1 else [], now=now)
                                               for n, t in enumerate(p.ids[:2], 1))]
            mine.append(("suggested", p))
    alone = not any(p.question != "project" for _, p in mine)
    stmts.append(_read_stmt(r, alone, None, None, now))
    return stmts, mine, epics


def _read_stmt(r: Record, loose, goal, done, now) -> tuple:
    return ("insert into filing_reads(subject_type, subject_id, text_hash, loose, goal, done_when, read_at) values (?, ?, ?, ?, ?, ?, ?) "
            "on conflict(subject_type, subject_id) do update set text_hash = excluded.text_hash, reads = filing_reads.reads + 1, "
            "loose = excluded.loose, goal = excluded.goal, done_when = excluded.done_when, read_at = excluded.read_at",
            (r.type, r.id, r.hash, int(loose), goal, done, now))


async def _named(repo, b: Board, records) -> set:
    """The questions among these that name their work after all: the cron links them (question_links.settle), not a model."""
    keys = {pid: p["key"] for pid, p in b.projects.items()}
    asked = [{**r.row, "project_key": keys.get(r.row["project_id"])} for r in records if r.asked]
    found = await question_links.named(repo, asked) if asked else {}
    return {f"decision:{d['id']}" for d in asked if d["reply_code"] in found}


async def _touched(repo, records) -> set:
    if not records:
        return set()
    rows = await repo.query(TOUCHED_SQL, (json.dumps([r.id for r in records]), json.dumps([i["id"] for r in records for i in r.links])))
    return {(x["subject_type"], x["subject_id"]) for x in rows}


async def _store_notes(repo, answers) -> dict[str, int]:
    """ref -> id of the notes the answers name, among those they were offered."""
    named = {n.ref: n for a in answers for n in a.notes if n.ref == a.note}
    if not named:
        return {}
    await repo.batch([("insert into filing_notes(ref, title, role) values (?, ?, ?) on conflict(ref) do update set title = excluded.title, "
                       "role = excluded.role", (n.ref, n.title, n.role)) for n in named.values()])
    rows = await repo.query("select id, ref from filing_notes where ref in (select value from json_each(?))", (json.dumps(sorted(named)),))
    return {x["ref"]: x["id"] for x in rows}


# --- an epic for what fits nothing ---

async def _loose(repo, b: Board, now) -> tuple[list, bool]:
    """The open tasks the reader found no epic for and that are in no proposal yet, and whether this very set was looked at."""
    held = {m for p in await repo.query("select members from filing_proposals") for m in json.loads(p["members"])}
    rows = [b.tasks[sid] for (stype, sid), r in b.reads.items() if stype == "task" and r["loose"] and sid in b.tasks and sid not in held
            and b.tasks[sid]["epic_id"] is None and b.tasks[sid]["no_epic"] != 1 and now - b.tasks[sid]["created_at"] < LOOSE_SECONDS
            and _open(b.tasks[sid], b.links.get(sid, []))]
    rows.sort(key=lambda t: t["id"])
    last = b.reads.get(("group", 0))
    return (rows, last is not None and last["text_hash"] == _set_hash(rows)) if len(rows) >= LOOSE else ([], True)


def _set_hash(tasks) -> str:
    return hashlib.sha256(",".join(str(t["id"]) for t in tasks).encode()).hexdigest()[:16]


async def propose(repo, groups, *, now, mode) -> dict:
    """Store each group of at least three loose tasks as one proposal. It makes nothing on the board."""
    if mode not in MODES:
        raise writes.Conflict("the filing reader is off")
    b = await load(repo, now)
    loose, _ = await _loose(repo, b, now)
    free = {t["key"]: t for t in loose}
    known = {p["key"]: p["id"] for p in b.projects.values()}
    stmts, made = [], 0
    for g in groups:
        members = [free.pop(k) for k in dict.fromkeys(g.members) if k in free]
        pid = known.get(g.project)
        if len(members) < LOOSE or pid is None and not (g.new_name and g.project not in known):
            free.update({t["key"]: t for t in members})
            continue
        if any(pid == e["project_id"] and e["title"].casefold() == g.title.casefold() for e in b.epics.values()):
            continue
        stmts.append(("insert into filing_proposals(project_id, new_key, new_name, title, goal, why, members, created_at, updated_at) "
                      "values (?, ?, ?, ?, ?, ?, ?, ?, ?)", (pid, None if pid else g.project, None if pid else g.new_name, redact(g.title), redact(g.goal),
                                                             redact(g.why)[:300], json.dumps([t["id"] for t in members]), now, now)))
        made += 1
    if loose:
        left = [t for t in loose if t["key"] in free]
        stmts.append(("insert into filing_reads(subject_type, subject_id, text_hash, read_at) values ('group', 0, ?, ?) "
                      "on conflict(subject_type, subject_id) do update set text_hash = excluded.text_hash, read_at = excluded.read_at",
                      (_set_hash(left), now)))
        await repo.batch(stmts)
    return {"proposed": made}


async def proposals(repo, project_key=None) -> list:
    rows = await repo.query("select x.id, coalesce(p.key, x.new_key) as project_key, coalesce(p.name, x.new_name) as project_name, "
                            "x.project_id is null as new_project, x.title, x.goal, x.why, x.members from filing_proposals x "
                            "left join projects p on p.id = x.project_id where x.state = 'open' order by x.id desc")
    rows = [r for r in rows if project_key in (None, r["project_key"])]
    ids = sorted({m for r in rows for m in json.loads(r["members"])})
    tasks = {}
    for part in chunks(ids):
        for t in await repo.query(f"select id, key, summary from tasks where epic_id is null and status != 'canceled' and id in "
                                  f"({', '.join('?' * len(part))})", part):
            tasks[t["id"]] = {"key": t["key"], "summary": t["summary"]}
    return [{**r, "new_project": bool(r["new_project"]), "members": ms} for r in rows
            if (ms := [tasks[m] for m in json.loads(r["members"]) if m in tasks])]


async def decide(repo, *, proposal_id, yes: bool, actor, now) -> dict:
    """A person's answer to a proposal: yes makes the epic (and its project) and files the tasks that still have none."""
    from .model import EpicIn

    p = await writes._one(repo, "select * from filing_proposals where id = ?", (proposal_id,), f"proposal {proposal_id} not found")
    if p["state"] != "open":
        raise writes.Conflict(f"proposal {proposal_id} is {p['state']}")
    epic = None
    if yes:
        pid = p["project_id"]
        if pid is None:
            row = await repo.first("select id from projects where key = ?", (p["new_key"],))
            pid = row["id"] if row else (await writes.create_project(repo, key=p["new_key"], name=p["new_name"], actor=actor, now=now))["id"]
        key = (await repo.first("select key from projects where id = ?", (pid,)))["key"]
        epic = await writes.create_epic(repo, project_key=key, actor=actor, now=now,
                                        body=EpicIn(title=p["title"], goal=p["goal"], waiting_on="agent:unassigned"))
        epic = await writes._epic(repo, epic["key"])
        for tid in json.loads(p["members"]):
            t = await repo.first("select * from tasks where id = ?", (tid,))
            if t is None or t["epic_id"] is not None or t["status"] == "canceled":
                continue
            if t["project_id"] != pid:
                await moves.move_one(repo, key=t["key"], dst=key, actor=actor, now=now)
                t = await repo.first("select * from tasks where id = ?", (tid,))
            await writes._move_task(repo, t, epic["id"], actor=actor, now=now)
    await repo.batch([("update filing_proposals set state = ?, epic_id = ?, decided_by = ?, updated_at = ? where id = ? and state = 'open'",
                       ("accepted" if yes else "dismissed", epic and epic["id"], actor, now, proposal_id))])
    return {"id": proposal_id, "state": "accepted" if yes else "dismissed", "epic_key": epic and epic["key"]}


# --- what a person does with a suggestion or a filing of these kinds (autofile.accept and autofile.undo ask here) ---

async def accept(repo, row, *, actor, now) -> None:
    stype, sid, ttype, tid = (row[k] for k in ("subject_type", "subject_id", "target_type", "target_id"))
    if stype == "decision":
        await _accept_question(repo, sid, ttype, tid, actor=actor, now=now)
        return
    table = "items" if stype == "item" else "tasks"
    subject = await writes._one(repo, f"select * from {table} where id = ?", (sid,), f"{stype} not found")
    if stype == "item" and subject["filing"] != "unfiled":
        raise writes.Conflict("the item is already filed")
    if (stype, ttype) == ("task", "task"):
        into = await writes._one(repo, "select key, status, project_id, (select key from projects p where p.id = tasks.project_id) as project from tasks "
                                 "where id = ?", (tid,), "task not found")
        plan = None
        if into["project_id"] != subject["project_id"]:
            # Two projects (loopboard#110): it moves over first, and an Undo of the merge brings it back.
            if "canceled" in (subject["status"], into["status"]):
                raise writes.Conflict("one of the two tasks is canceled")
            plan = await moves.move_one(repo, key=subject["key"], dst=into["project"], actor=actor, now=now)
            subject = await writes._one(repo, "select key from tasks where id = ?", (sid,), "task not found")
        try:
            await writes.merge_tasks(repo, key=subject["key"], into=into["key"], actor=actor, now=now)
        except ValidationError:
            if plan is not None:
                await moves.undo_one(repo, plan, actor=actor, now=now)
            raise
        if plan is not None:
            await repo.batch([("update filing_suggestions set detail = json_set(detail, '$.plan', json(?)) where id = ?",
                               (json.dumps(plan, ensure_ascii=False), row["id"]))])
    elif ttype == "note":
        n = await writes._one(repo, "select * from filing_notes where id = ?", (tid,), "note not found")
        await repo.batch([
            ("insert or ignore into doc_links(subject_type, subject_id, kind, ref, title, role, added_by, added_at) "
             "values ('task', ?, 'note', ?, ?, ?, ?, ?)", (sid, n["ref"], n["title"], n["role"], actor, now)),
            writes._ev(now, actor, "task", sid, "doc_links.replaced", {"writer": actor, "added": [n["ref"]], "removed": []})])
    elif (stype, ttype) == ("item", "epic"):
        from .model import FilingIn

        epic = await writes._one(repo, "select key from epics where id = ?", (tid,), "epic not found")
        await writes.set_filing(repo, item_id=sid, body=FilingIn(filing="epic", epic_key=epic["key"]), actor=actor, now=now)
    elif stype == "item":
        await repo.batch([("update items set project_id = ?, updated_at = ? where id = ?", (tid, now, sid)),
                          ("delete from filing_reads where subject_type = 'item' and subject_id = ?", (sid,))])
    else:
        if subject["epic_id"] is not None:
            raise writes.Conflict("the task already has an epic")
        to = await writes._one(repo, "select key from projects where id = ?", (tid,), "project not found")
        plan = await moves.move_one(repo, key=subject["key"], dst=to["key"], actor=actor, now=now)
        await repo.batch([("update filing_suggestions set detail = ? where id = ?", (json.dumps({"plan": plan}, ensure_ascii=False), row["id"])),
                          # Its epics are other ones now, so it is read again.
                          ("delete from filing_reads where subject_type = 'task' and subject_id = ?", (sid,))])


async def _accept_question(repo, did, ttype, tid, *, actor, now) -> None:
    d = await writes._one(repo, "select d.id, d.reply_code, d.link_how, d.task_id, d.epic_id, p.key as project_key from decisions d "
                          "left join projects p on p.id = d.project_id where d.id = ?", (did,), "question not found")
    if d["task_id"] or d["link_how"] == "manual" or d["epic_id"] and ttype != "task":
        raise writes.Conflict("the question is already linked")
    table = {"task": "tasks", "epic": "epics", "project": "projects"}[ttype]
    at = await writes._one(repo, f"select * from {table} where id = ?", (tid,), f"{ttype} not found")
    if ttype == "task" and at["status"] == "canceled":
        raise writes.Conflict(f"task {at['key']} is canceled")
    project = at if ttype == "project" else await repo.first("select id, key from projects where id = ?", (at["project_id"],))
    await repo.batch(question_links.link_stmts(d, task=at if ttype == "task" else None, epic=at if ttype == "epic" else None, project=project,
                                               how="manual", why="linked by hand", actor=actor, via="api", now=now))
    await question_links._recompute(repo, [d["reply_code"]], actor=actor, via="api", now=now)


async def undo(repo, row, *, actor, now) -> bool:
    """Put it back. False when it was moved since."""
    stype, sid, ttype, tid = (row[k] for k in ("subject_type", "subject_id", "target_type", "target_id"))
    detail = json.loads(row["detail"] or "{}")
    if stype == "decision":
        d = await repo.first("select reply_code, task_id, epic_id, project_id, link_how from decisions where id = ?", (sid,))
        if d is None or d["link_how"] == "manual" or d[f"{ttype}_id"] != tid:
            return False
        await question_links.undo(repo, d["reply_code"], actor=actor, now=now)
        return True
    if (stype, ttype) == ("task", "project"):
        return "plan" in detail and await moves.undo_one(repo, detail["plan"], actor=actor, now=now)
    if stype == "item":
        item = await repo.first("select * from items where id = ?", (sid,))
        if ttype == "project":
            if item is None or item["project_id"] != tid or item["filing"] != "unfiled":
                return False
            await repo.batch([("update items set project_id = null, updated_at = ? where id = ?", (now, sid)),
                              writes._ev(now, actor, "item", sid, "item.unlinked", {"task_key": None, "filing": "unfiled"})])
            return True
        at = item and await repo.first("select key from tasks where id = ?", (item["task_id"],))
        if not at or at["key"] != detail.get("task_key") or item["epic_id"] != tid:
            return False
        await writes.unlink_item(repo, item_id=sid, actor=actor, now=now)
        await repo.batch([("update items set project_id = ? where id = ?", (detail.get("project_id"), sid))])
        return True
    if ttype == "note":
        n = await repo.first("select ref, role from filing_notes where id = ?", (tid,))
        changes = await repo.batch([
            ("delete from doc_links where subject_type = 'task' and subject_id = ? and ref = ? and added_by = ?", (sid, n["ref"], ACTOR)),
            writes._ev(now, actor, "task", sid, "doc_links.replaced", {"writer": actor, "added": [], "removed": [n["ref"]], "undo": True})])
        return changes[0] != 0
    a = await repo.first("select * from tasks where id = ?", (sid,))
    if a is None or a["merged_into"] != tid or "items" not in detail:
        return False
    await writes.unmerge_tasks(repo, a, tid, items=detail["items"], status=detail["status"], actor=actor, now=now)
    if "plan" in detail:
        await moves.undo_one(repo, detail["plan"], actor=actor, now=now)
    return True
