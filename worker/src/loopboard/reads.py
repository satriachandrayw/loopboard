"""Read API logic: board, needs-you, stalled, unfiled, epic and task detail, tasks board, projects."""
import json
from dataclasses import replace
import re

from . import commands
from . import evidence as ev
from . import filing_format as ff
from . import kinds
from . import not_live
from . import question_links
from . import status as st
from . import writing_standard as ws
from .ask_tasks import MIRROR as MIRROR_TASK
from .card_facts import card_facts, pr_counts
from .worktype import ACTOR as WORK_TYPE_ACTOR, VIA as WORK_TYPE_VIA, class_of
from . import runner_queue as rq
from .derive import (ASSIGNED, OPEN_STATUSES as OPEN_TASK, assigned_how, _input_text as input_text, assigned_issue, assigned_question, card_ask, card_words, REASONS, Derived, derive_epic, derive_task, effective_category, link_at, live_links, on_hold,
                     moved_at, not_taken, past_answers, open_items, untouched, untriaged, worked_by, change_need,
                     merge_need, merge_unread, only_optional, waits_with_change)
from .epic_state import OWN_WAIT, epic_state
from .heartbeat import agent_state
from .merged_questions import ORPHAN
from .waits import link_waits, task_wait
from .model import AUTO_DONE_WHEN, DONE_HIDE_SECONDS, OPEN_CATEGORIES, REVIEW_WARN_AT
from .next_step import epic_next
from .recompute import _qs, chunks
from . import record_links
from .redact import redact
from .redirects import current_key
from .stall import OPEN_TASK_STATUSES, epic_stalled, item_stalled, task_stalled

COLUMNS = (("backlog", "Backlog"), ("todo", "Todo"), ("in_progress", "In progress"),
           ("review", "Review"), ("done", "Done"))
GROUPS = ("agent", "human", "source")
TASK_COLUMNS = (*OPEN_TASK, "done")  # the epics board has no Waiting column: COLUMNS
# Links summary: the most advanced state among a source's live links wins. `waiting` is an in-progress link whose
# connector reported a scheduled wait (waits.link_waits, GitHub issue #7); a running one beside it wins.
LINK_STATES = ("todo", "blocked", "open", "waiting", "running", "review", "merged", "done", "live")
# How a source's links in several states are read on the links line (issue #7, the owner's pick): what is still
# open first, the work moving now before what waits, then what is finished. `needs_you` (a blocked link waiting on
# the owner) is only a word of the line, never a `state`: it leads, as the one thing on the card that is his turn.
READ_ORDER = ("needs_you", "running", "waiting", "review", "open", "blocked", "todo", "merged", "live", "done")

TASKS_SQL = ("select t.*, p.key as project_key, e.key as epic_key, e.next_step as epic_next_step, e.collection as epic_collection, "
             "m.key as merged_into_key, "
             "dup.key as likely_duplicate_key, "
             # the status of the decision behind the task's question (derive.task_asks), null without one
             "(select d.status from decisions d where d.reply_code = t.reply_code) as reply_status, "
             "(select json_group_array(l.name) from task_labels tl join labels l on l.id = tl.label_id "
             "where tl.task_id = t.id) as label_names, "
             # 1 while that question is open and its agent marked it as optional (loopboard#122)
             "(select 1 from decisions d where d.reply_code = t.reply_code and d.status = 'open' and d.optional = 1) as optional, "
             # the oldest question card pending on the task's issue (loopboard#5) and how many are; null without one
             "(select json_object('reply_code', d.reply_code, 'question', d.question, 'answer_how', d.answer_how, "
             "'url', json_extract(d.card, '$.url'), 'source', d.source, 'open', sum(d.optional = 0) over (), 'own', d.card is null, 'optional', d.optional) "
             # a card, or an ask whose own task was merged away (loopboard#106), which goes first: it has no other row
             f"from decisions d where d.task_id = t.id and d.status = 'open' and (d.card is not null or {ORPHAN}) "
             "order by d.optional, d.card is not null, d.created_at, d.id limit 1) as card_ask, "
             # an open question to the owner about the task from anywhere else (a D-code): it has its own row, so the
             # issue's card and its assignment get none
             "exists (select 1 from decisions d where d.task_id = t.id and d.status = 'open' and d.optional = 0 and d.card is null "
             f"and d.reply_code != coalesce(t.reply_code, '') and not {ORPHAN}) as asked_elsewhere, "
             # when he last answered a question card of the task here (loopboard#73); far ahead while it is on its way
             "(select max(case d.status when 'answered' then 9000000000000 else d.status_at end) from decisions d "
             "where d.task_id = t.id and d.card is not null and d.answered_via = 'loopboard' "
             "and d.status in ('answered', 'done')) as card_answered_at, "
             # the tasks that block this one, by key (loopboard#105): its question waits for the open ones (_hold)
             "(select json_group_array(b.key) from relations r join tasks b on b.id = r.from_id where r.kind = 'blocks' "
             "and r.from_type = 'task' and r.to_type = 'task' and r.to_id = t.id) as blocker_keys, "
             "exists (select 1 from question_messages where task_id = t.id) as said, "
             # what he answered here about a question with no decision (loopboard#130), oldest first (derive.past_answers)
             "(select json_group_array(json_object('item', q.item_id, 'seen', q.seen, 'waits', q.waits_on, "
             "'sent', coalesce((select m.delivered_at from runner_messages m where m.id = q.message_id), (select s.delivered_at from source_messages s where s.command = q.command)), "
             "'acted', coalesce((select m.acted_at from runner_messages m where m.id = q.message_id), (select s.acted_at from source_messages s where s.command = q.command)))) "
             "from (select * from question_messages where task_id = t.id and kind = 'answer' and returned_at is null order by id) q) as answers "
             "from tasks t join projects p on p.id = t.project_id left join epics e on e.id = t.epic_id "
             "left join tasks m on m.id = t.merged_into left join tasks dup on dup.id = t.likely_duplicate_of")
# A decision as REST shows it (the `events` list is added).
DECISION_FIELDS = ("reply_code", "question", "answer_how", "options", "pick", "status", "answer", "answered_by",
                   "answered_via", "answered_at", "target", "link_how", "outcome_evidence", "status_at",
                   "project_key", "task_key", "epic_key", "context", "context_source")
OPEN_DECISIONS = ("open", "answered", "picked_up")
DECISION_EVENTS_SHOWN = 20
# `answer_at_url`: the URL of the item a target names (`kanban:<id>`, `paperclip:<id>`, `github:<owner/repo#n>`),
# by the items' (source, external_id) key; null for a thread decision.
# For a question of a source on the gateway: the record it is about, as `<source> <record>`.
ABOUT_SQL = (f"case when d.answer_url is not null then (select {record_links.OWNER.format(x='l.address')} from record_links l "
             "where l.source = d.source and l.record = d.external_id and l.type = 'about' order by l.id limit 1) end")
DECISIONS_SQL = ("select d.*, p.key as project_key, t.key as task_key, coalesce(te.key, e.key) as epic_key, "
                 "si.url as answer_at_url, (select r.loose from filing_reads r where r.subject_type = 'decision' and r.subject_id = d.id) "
                 "as read_loose, " + ABOUT_SQL + " as about "
                 "from decisions d left join projects p on p.id = d.project_id "
                 "left join items si on d.target != 'thread' "
                 "and si.source = substr(d.target, 1, instr(d.target, ':') - 1) "
                 "and si.external_id = substr(d.target, instr(d.target, ':') + 1) "
                 "left join tasks t on t.id = d.task_id left join epics te on te.id = t.epic_id "
                 "left join epics e on e.id = d.epic_id")
# A note in flight (GitHub issue #37): the task's newest nudge (`comment`) the agent has not acted on yet, as
# {state: queued | delivered, runner, at}; `at` is when it was delivered, else when it was queued. One to Paperclip
# that was not sent reads `not_sent`, `at` when that was settled (loopboard#72). A column of the tasks select
# (load_tasks `with_notes`), so it costs no extra D1 call.
# What he sent to a source on the gateway (`source_messages`) counts the same, here and below.
_SENT = ("(select m.id, m.created_at, m.kind, m.task_id, {runner} as runner, {target} as target, m.pr, m.delivered_at, m.not_sent_at from {table} m "
         "where m.task_id = t.id and m.acted_at is null and m.kind {kinds})")


def _sent_sql(kinds_: str) -> str:
    return (f"(select * from {_SENT.format(table='runner_messages', runner='m.runner', target='m.target', kinds=kinds_)} union all "
            f"select * from {_SENT.format(table='source_messages', runner='m.source', target=_RECORD, kinds=kinds_)})")


_RECORD = "m.source || ':' || coalesce(m.record, '')"
NOTE_SQL = ("(select json_object('state', case when m.not_sent_at is not null then 'not_sent' "
            "when m.delivered_at is null then 'queued' else 'delivered' end, "
            f"'runner', m.runner, 'at', coalesce(m.not_sent_at, m.delivered_at, m.created_at)) from {_sent_sql("= 'comment'")} m "
            "order by m.created_at desc, m.id desc limit 1) as note_flight")
# A review action in flight (loopboard#57): the task's newest Merge, Close or Send back the agent has not acted on
# yet, as {kind, state: queued | delivered, runner, at}; `at` is when the owner sent it. A column of the same tasks
# select (load_tasks `with_notes`), so it costs no extra D1 call either.
# Its `follow_ups` (loopboard#57 part 2): the open decisions asked after it about the same work, which follow it as
# its next step: a decision whose task is the message's task, or whose target is the message's pull request or
# target. Each as {code, question, asked_at, ask_task}, `ask_task` the decision's own question task (its mirror, the
# row the epic page folds into this one). A question card on a Paperclip issue is that issue's agent asking, not this
# one. Same column, same select.
FOLLOW_UPS_SQL = ("json((select json_group_array(json_object('code', d.reply_code, 'question', d.question, "
                  "'asked_at', d.created_at, 'ask_task', (select a.key from tasks a where a.reply_code = d.reply_code "
                  "and a.id != m.task_id order by a.id limit 1))) from decisions d where d.status = 'open' and d.optional = 0 "
                  "and d.created_at > m.created_at and d.card is null and (d.task_id = m.task_id or d.target in (m.pr, m.target))))")
PENDING_SQL = ("(select json_object('kind', m.kind, 'state', case when m.delivered_at is null then 'queued' "
               "else 'delivered' end, 'runner', m.runner, 'at', m.created_at, 'follow_ups', " + FOLLOW_UPS_SQL + ") "
               f"from {_sent_sql("in ('merge', 'close', 'send_back')")} m where m.not_sent_at is null "
               "order by m.created_at desc, m.id desc limit 1) as pending_flight")
# When the task's newest runner progress line was written (status.last_real_progress, the forgotten rule, GitHub
# issue #40): the owner's own lines and lines on ignored or canceled links do not count, as on the status page. A
# column of the tasks select (load_tasks `with_line_at`, the epic page only), so it costs no extra D1 call.
LINE_AT_SQL = ("(select max(p.at) from progress p join items i on i.id = p.item_id where i.task_id = t.id "
               "and i.filing != 'ignored' and i.status_category != 'canceled' and p.by not like 'human:%') "
               "as line_at")
# An open issue's `named_at` (loopboard#68): the newest activity of the work that names it in its title ("(#12)"),
# whichever task that work is filed on, null with none. Only a title that names one issue counts: with several, which one
# it works on is a guess. A pull request names an issue of its own repo; a card names no repo, so its number counts only
# when one issue of the project has it. Questions, chat signals and other issues are no work. The expressions are those
# of the indexes of migrations 0028 and 0034, so each issue is one lookup; a column of the links select, so no more D1 calls.
# The two halves of "a request of this number": today's by the partial index, the gateway's by the project.

def _number(col: str) -> str:
    return f"cast(substr({col}, instr({col}, '#') + 1) as integer)"


def _repo_of(a: str) -> str:
    return f"substr({a}.external_id, 1, instr({a}.external_id, '#'))"


def _twin(half: str) -> str:
    return (f"exists (select 1 from items o where {half} and o.project_id = i.project_id "
            f"and {_number('o.external_id')} = {_number('i.external_id')} and o.id != i.id)")


NAMED_AT_SQL = (
    f"case when {kinds.sql_is('i', 'request')} and i.status_category not in ('done', 'canceled') then "
    f"(select max(w.last_activity_at) from items w where w.project_id = i.project_id "
    f"and {_number('w.title')} = {_number('i.external_id')} "
    "and length(w.title) - length(replace(w.title, '#', '')) = 1 "
    "and substr(w.title, instr(w.title, '#') - 1, 1) not glob '[A-Za-z0-9]' "
    f"and {kinds.sql_not('w', 'request', 'question', 'follow_up')} and w.filing != 'ignored' and w.status_category != 'canceled' "
    f"and case when {kinds.sql_is('w', 'change')} then {_repo_of('w')} = {_repo_of('i')} "
    f"else not ({_twin(kinds.sql_today('o', 'request'))} or {_twin(kinds.sql_own('o', 'request'))}) end) end as named_at")
# Every column of an item but UNREAD, which no read of a task uses: its source's whole text above all, sent with every board.
# Whether there is a text is all that is asked (`has_text`, text_source_item).
UNREAD = ("body", "done_means", "issue_ref", "catch_all", "record", "release_base", "release_opened_at", "release_role", "release_pull")
LINK_COLUMNS = ("id", "source", "external_id", "project_id", "epic_id", "filing", "title", "url", "status_category", "raw_status", "owner", "waiting_on",
                "blocked_reason", "next_step", "last_activity_at", "merged_at", "live_at", "stalled_since", "created_at", "updated_at", "task_id", "branch",
                "closes", "labels", "named_key", "beat_at", "beat_note", "beat_idle", "wait_known", "wait_until", "wait_event", "change_scope", "merge_state", "record_kind", "ask_options",
                "release_project_id", "release_state")
HAS_TEXT_SQL = "trim(coalesce(i.body, ''), ' ' || char(9, 10, 13)) != '' as has_text"
# Whether the source of a gateway record ever sent a sign of life (kinds.for_screen).
LIFE_SQL = "case when i.record_kind is not null then i.source in (select source from items where beat_at is not null) end as life"
# Whether a gateway record that waits for an answer asks it with a question the board has: that question asks him then, and once he
# answered it the agent has the next step, whatever the record still says.
ASKS_SQL = ("case when i.record_kind is not null and i.blocked_reason = 'needs_input' then "
            "exists (select 1 from record_links l join decisions d on d.reply_code = substr(l.address, 6) where l.source = i.source and l.record = i.external_id "
            "and l.type = 'asks' and l.seen_in = '' and l.address like 'code:%') "
            "or exists (select 1 from record_asks k where k.source = i.source and k.record = i.external_id and k.open = 1 and k.code is not null) end as asks_by_code")
LINKS_SQL = f"select {', '.join('i.' + c for c in LINK_COLUMNS)}, {HAS_TEXT_SQL}, {NAMED_AT_SQL}, {LIFE_SQL}, {ASKS_SQL} from items i join tasks t on t.id = i.task_id"
# A task derive_task may call open: not canceled, and with no live link or a live link that is not done. It
# only skips tasks derive_task would call done or canceled, so callers still filter on the derived status.
_LIVE_LINK = "l.task_id = t.id and l.filing != 'ignored' and l.status_category != 'canceled'"
_DONE_LINK = ("(l.status_category = 'done' or (l.status_category = 'review' and coalesce(l.merged_at, 0) != 0 "
              "and coalesce(l.live_at, 0) != 0))")
MAYBE_OPEN = (f"t.status != 'canceled' and (not exists (select 1 from items l where {_LIVE_LINK}) "
              f"or exists (select 1 from items l where {_LIVE_LINK} and not {_DONE_LINK}))")


def group_of(waiting_on) -> str:
    if not waiting_on:
        return "nobody"  # nobody has taken it (loopboard#64)
    prefix = (waiting_on or "").split(":", 1)[0]
    return prefix if prefix in GROUPS else "source"


def item_ref(i: dict) -> str:
    return f"{i['source']}:{i['external_id']}"


async def thresholds(repo) -> dict:
    rows = await repo.query("select name, stall_hours from sources")
    return {r["name"]: r["stall_hours"] for r in rows}


# For a question's own task: the task the question is about. And the open questions about a task (loopboard#108).
WORK_SQL = ("(select k.key from decisions d join tasks k on k.id = d.task_id where d.reply_code = t.reply_code and k.id != t.id) as work_key, "
            "(select json_group_array(json_object('code', d.reply_code, 'question', d.question, 'target', d.target)) from decisions d "
            "where d.task_id = t.id and d.status = 'open' and d.optional = 0 and d.card is null) as asks_about")


async def load_tasks(repo, *, project_id=None, epic_ids=None, keys=None, with_parked=True, open_only=False,
                     with_epic=False, with_docs=False, with_notes=False, with_line_at=False,
                     with_pending=False, with_holds=True) -> list[dict]:
    """Tasks with their linked items and derived state: one tasks select and one items select
    (per 99 epic ids or keys), never one query per task. Each row also has `parked`: its epic's
    derived board column is backlog (one epics select per 99 epic ids). The filters combine: `project_id`
    with epic ids or keys, `open_only` (only tasks that may derive open, MAYBE_OPEN), `with_epic` (only
    tasks in an epic). `with_docs` (only for reads that show evidence; the ingest path never sets it) adds
    `docs`, `epic_docs` and `has_repo` to each row: one doc_links select and one select of the projects
    that have a repo (_attach_docs). `with_notes` (the epic page and the tasks board, issue #37) adds each task's
    note in flight as a column of the same tasks select (NOTE_SQL), so no read costs one more call; `with_line_at`
    (the epic page, issue #40) adds when its newest runner line was written the same way (LINE_AT_SQL). `with_notes`
    also adds the review action in flight (PENDING_SQL, loopboard#57); `with_pending` (Needs you) adds only that. A question
    that waits for another task (loopboard#105) costs two more selects, and only when there is one (_hold)."""
    cols = [c for c, on in ((NOTE_SQL, with_notes), (PENDING_SQL, with_notes or with_pending), (WORK_SQL, with_notes or with_pending), (LINE_AT_SQL, with_line_at))
            if on]
    tasks_sql = TASKS_SQL.replace(" from tasks t ", f", {', '.join(cols)} from tasks t ", 1) if cols else TASKS_SQL
    if epic_ids is not None or keys is not None:
        col, vals = ("t.epic_id", sorted(set(epic_ids))) if epic_ids is not None else ("t.key", sorted(set(keys)))
        parts = [([f"{col} in ({_qs(len(p))})"], p) for p in chunks(vals)]
    else:
        parts = [([], [])]
    extra, extra_args = [], []
    if project_id is not None:
        extra.append("t.project_id = ?")
        extra_args.append(project_id)
    if open_only:
        extra.append(MAYBE_OPEN)
    if with_epic:
        extra.append("t.epic_id is not null")
    parts = [((" where " + " and ".join(c + extra)) if c + extra else "", [*a, *extra_args]) for c, a in parts]
    tasks, items = [], []
    for where, args in parts:
        tasks += await repo.query(tasks_sql + where + " order by t.project_id, t.seq", args)
        items += await repo.query(LINKS_SQL + where + " order by i.id", args)
    by_task: dict[int, list[dict]] = {}
    for i in items:
        by_task.setdefault(i["task_id"], []).append(i)
    for t in tasks:
        if t["id"] in by_task:
            by_task[t["id"]] = past_answers(t, by_task[t["id"]])
    # Nobody has taken it (loopboard#64): every read sees no waiter. The stored one, the triage default, stays, so a
    # nudge (runner_queue, which reads the table) still knows which agent would open the card.
    tasks = [{**t, "waiting_on": None, "not_started": True} if not_taken(t, by_task.get(t["id"], [])) else t for t in tasks]
    # While a worker runs, its bot has the next step, whatever agent the task was filed with (loopboard#103); a task that
    # only has a pull request nobody can merge yet waits with it, not on the owner (loopboard#105). Only shown: the stored
    # waiter is back when that ends, and a note goes by the task's records, never by this name.
    tasks = [{**t, "waiting_on": w} if (w := worked_by(t, by_task.get(t["id"], [])) or waits_with_change(t, by_task.get(t["id"], [])))
             else t for t in tasks]
    # A question he may leave waits on nobody (loopboard#122). Only shown: made required, it waits on him again.
    for t in tasks:
        if only_optional(t, by_task.get(t["id"], [])):
            t["waiting_on"] = None
            by_task[t["id"]] = [{**i, "waiting_on": None} for i in by_task.get(t["id"], [])]
    if with_holds:
        tasks = await _hold(repo, tasks)
    rows = [{"task": t, "items": by_task.get(t["id"], []),
             "derived": derive_task(t, by_task.get(t["id"], []), t.get("merged_into_key"))} for t in tasks]
    parked_epics = await _parked_epics(repo, rows, partial=keys is not None) if with_parked else set()
    for r in rows:
        r["parked"] = r["task"]["epic_id"] in parked_epics
    if with_docs:
        await _attach_docs(repo, rows)
    return rows


DOC_FIELDS = ("kind", "ref", "title", "role", "added_by", "added_at")


async def _attach_docs(repo, rows, *, epic_ids=()) -> dict[int, list[dict]]:
    """Set each load_tasks row's `docs` (its own doc links), `epic_docs` (its epic's; [] with no epic) and
    `has_repo` (its project has a change or a request). Two selects, whatever the row count. Returns
    the doc links of every epic read (the rows' epics and `epic_ids`), by epic id."""
    task_ids = [r["task"]["id"] for r in rows]
    eids = sorted({r["task"]["epic_id"] for r in rows if r["task"]["epic_id"] is not None} | set(epic_ids))
    by_task: dict[int, list[dict]] = {}
    by_epic: dict[int, list[dict]] = {}
    if task_ids or eids:
        for d in await repo.query(
                f"select subject_type, subject_id, {', '.join(DOC_FIELDS)} from doc_links "
                "where (subject_type = 'task' and subject_id in (select value from json_each(?))) "
                "or (subject_type = 'epic' and subject_id in (select value from json_each(?))) order by id",
                (json.dumps(task_ids), json.dumps(eids))):
            out = by_task if d["subject_type"] == "task" else by_epic
            out.setdefault(d["subject_id"], []).append({k: d[k] for k in DOC_FIELDS})
    with_repo = set()
    if rows:
        with_repo = {r["project_id"] for r in await repo.query(
            kinds.sql_halves("select distinct coalesce(i.project_id, t.project_id) as project_id from items i "
                             "left join tasks t on t.id = i.task_id", "i", "change", "request"))}
    for r in rows:
        t = r["task"]
        r["docs"] = by_task.get(t["id"], [])
        r["epic_docs"] = by_epic.get(t["epic_id"], []) if t["epic_id"] is not None else []
        r["has_repo"] = t["project_id"] in with_repo
    return by_epic


def row_evidence(row, since):
    """The row's evidence.Evidence (None for a decision, done or canceled task); needs a with_docs row."""
    return ev.task_evidence(row["task"], row["items"], row["derived"], parked=row["parked"], docs=row["docs"],
                            epic_docs=row["epic_docs"], has_repo=row["has_repo"], since=since)


async def _hold(repo, tasks: list[dict]) -> list[dict]:
    """The tasks, each with a question that waits for another open task carrying those as `held_by` (`[{key, summary}]`). One
    that is done or canceled holds nothing, so a question is never lost behind work that will not finish."""
    asked = {t["id"]: json.loads(t["blocker_keys"]) for t in tasks if t.get("question") and t.get("blocker_keys")}
    keys = {k for ks in asked.values() for k in ks}
    if not keys:
        return tasks
    live = {r["task"]["key"]: r["task"]["summary"] for r in await load_tasks(repo, keys=keys, with_parked=False, with_holds=False)
            if r["derived"].status in OPEN_TASK}
    return [{**t, "held_by": held} if (held := [{"key": k, "summary": live[k]} for k in asked.get(t["id"], []) if k in live])
            else t for t in tasks]


async def _parked_epics(repo, rows, *, partial) -> set:
    """Ids of the epics, among those the rows belong to, whose derived board column is backlog.
    derive_epic reads every task of the epic, so a partial load fetches the full lists first."""
    ids = sorted({r["task"]["epic_id"] for r in rows if r["task"]["epic_id"] is not None})
    if not ids:
        return set()
    full = await load_tasks(repo, epic_ids=ids, with_parked=False) if partial else rows
    derived: dict[int, list] = {}
    for r in full:
        derived.setdefault(r["task"]["epic_id"], []).append(r["derived"])
    out = set()
    for part in chunks(ids):
        for e in await repo.query(f"select * from epics where id in ({_qs(len(part))})", part):
            if derive_epic(e, derived.get(e["id"], []), 0).board_column == "backlog":
                out.add(e["id"])
    return out


async def _epics(repo, project_key=None) -> list[dict]:
    """Epic rows (with project_key) of the project filter, by id."""
    sql = "select e.*, p.key as project_key from epics e join projects p on p.id = e.project_id"
    args: tuple = ()
    if project_key:
        sql += " where p.key = ?"
        args = (project_key,)
    return await repo.query(sql + " order by e.id", args)


async def load_epics(repo, *, project_key=None, with_parked=True, with_pending=False) -> list[dict]:
    """Epics (with project_key), each with its tasks (load_tasks rows), their derived states and
    the items linked to its non-canceled tasks. Only tasks in an epic are read. `with_pending`: the tasks carry
    their review action in flight (load_tasks)."""
    epics = await _epics(repo, project_key)
    if project_key and epics:
        tasks = await load_tasks(repo, project_id=epics[0]["project_id"], with_epic=True, with_parked=with_parked,
                                 with_pending=with_pending)
    elif project_key:
        tasks = []
    else:
        tasks = await load_tasks(repo, with_epic=True, with_parked=with_parked, with_pending=with_pending)
    return _epic_rows(epics, tasks)


def _epic_rows(epics, tasks) -> list[dict]:
    """load_epics rows from epic rows and load_tasks rows (tasks outside these epics are left out)."""
    by_epic: dict[int, list[dict]] = {}
    for t in tasks:
        if t["task"]["epic_id"] is not None:
            by_epic.setdefault(t["task"]["epic_id"], []).append(t)
    return [_epic_row(e, by_epic.get(e["id"], [])) for e in epics]


def _epic_row(e, tasks) -> dict:
    items = [i for t in tasks if t["derived"].status != "canceled" and not t["derived"].optional for i in t["items"]]
    return {"epic": e, "tasks": tasks, "items": items}


def _derive(row, now):
    """The epic's derived column and flags, with `state`: the stage and waiting-on worked out from its tasks and
    linked work (epic_state, GitHub issue #47). \"Awaiting your approval\" holds only while the derived stage is
    spec or plan and the epic's own (hand-set) wait is on the owner."""
    e, tasks = row["epic"], [t["derived"] for t in row["tasks"]]
    s = epic_state(e, row["tasks"], derive_epic(e, tasks, now).board_column)
    own = s["waiting_on"] if s["waiting_from"] in OWN_WAIT else None
    d = derive_epic({**e, "stage": s["stage"], "waiting_on": own}, tasks, now)
    d.state = s
    return d


def _set_fields(e, s) -> dict:
    """The stored (hand-set) stage and waiter beside the derived ones, only where they differ, so a card whose
    values did not change reads as before."""
    out = {}
    if s["stage"] != e["stage"]:
        out["stage_set"] = e["stage"]
    if s["waiting_on"] != e["waiting_on"]:
        out["waiting_on_set"] = e["waiting_on"]
    return out


def _waiting_since(epic, items, tasks) -> int:
    """The newest open item; with none, the newest of the epic and its open tasks (load_tasks rows),
    the same clock epic_stalled uses."""
    op = open_items(items)
    if op:
        return max([epic["last_activity_at"]] + [link_at(i) for i in op])
    return max([epic["last_activity_at"]] + [task_activity(t["task"], t["items"]) for t in tasks
                                             if t["derived"].status in OPEN_TASK_STATUSES and not t["derived"].optional])


def _marker(out: dict, n) -> dict:
    """The decisions_open marker; absent when there is none, so a card without decisions is unchanged."""
    if n:
        out["decisions_open"] = n
    return out


def change_type_fields(row) -> dict:
    """The change type of a task or epic as the views show it (docs/design-filing-format.md)."""
    return {"change_type": row.get("change_type"), "change_class": class_of(row.get("change_type")),
            "change_type_source": row.get("change_type_source"),
            "change_type_confidence": row.get("change_type_confidence")}


def _needs_input(asks) -> dict:
    """`needs_input`: what the "needs your input" label lists (derive.task_asks); absent when it is empty, so a
    card or task with nothing to answer is unchanged."""
    return {"needs_input": list(asks)} if asks else {}


def format_fields(gaps) -> dict:
    """`format_missing`, the missing parts, and `format_notes`, what only agents need to know (ff.split)."""
    missing, notes = ff.split(gaps or [])
    return {"format_missing": missing, "format_notes": notes}


def _card(e, items, tasks, d, now, th, dc=None, docs=None, fsince=None) -> dict:
    """An epic card; `docs` are its doc links (None: the format check is not read, `format_missing` is [])."""
    shut = d.board_column in ("done", "canceled") or e["manual_column"] == "canceled"
    s = d.state or {"stage": e["stage"], "waiting_on": e["waiting_on"]}
    return _marker({
        "id": e["id"], "key": e["key"], "title": e["title"], "goal": e["goal"],
        "project_key": e["project_key"],
        "column": d.board_column, "stage": s["stage"],
        "progress": {"done": d.done, "total": d.total},
        "owner": e["owner"], "waiting_on": s["waiting_on"],
        "waiting_since": _waiting_since(e, items, tasks),
        "stalled": epic_stalled(e, items, tasks, d, now, th),
        "flags": d.flags, "review_owner": d.review_owner,
        **change_type_fields(e),
        **format_fields(ff.epic_gaps(e, docs, since=fsince) if docs is not None and not shut else []),
        **({"collection": True} if e.get("collection") == 1 else {}),
        **_needs_input(d.needs_input),
        **_set_fields(e, s),
    }, (dc or {}).get("epics", {}).get(e["id"]))


def folded_asks(rows) -> dict[str, str]:
    """{question task key: merge task key} over load_tasks rows read with the pending (loopboard#57 part 2, design A):
    an open task's follow-up question (PENDING_SQL `follow_ups`) whose own question task is among `rows` and open
    folds into that task's row: the epic page lists one row per pull request, the question under it, and the task
    page asks it in the Merge panel. Display only; the derived epic, Needs you and the stored rows are unchanged."""
    by_key = {r["task"]["key"]: r for r in rows}
    out: dict[str, str] = {}
    for r in rows:
        if r["derived"].status not in OPEN_TASK:
            continue
        for f in (pending_of(r["task"]) or {}).get("follow_ups", []):
            a = by_key.get(f.get("ask_task") or "")
            if a is not None and a is not r and a["derived"].status in OPEN_TASK:
                out.setdefault(a["task"]["key"], r["task"]["key"])
    return _never_a_chain(own_cards(rows) | out)


def own_cards(rows) -> dict[str, str]:
    """{question's own task: the task it is about} where both are among `rows` (loopboard#108): the work's row stands for both. A question
    still open keeps its own while its work is closed, for a closed task's page asks nothing."""
    by_key = {r["task"]["key"]: r for r in rows}
    out = {}
    for r in rows:
        work = by_key.get(r["task"].get("work_key") or "")
        if work and r["derived"].status != "canceled" and work["derived"].status != "canceled" \
                and (r["derived"].status not in OPEN_TASK or work["derived"].status in OPEN_TASK):
            out[r["task"]["key"]] = work["task"]["key"]
    return _never_a_chain(out)


def _never_a_chain(out) -> dict[str, str]:
    return {k: v for k, v in out.items() if v not in out}  # never a chain: a folded row holds no other


def fold_card(card: dict, rows, fold: dict[str, str]) -> dict:
    """An epic card past its folded question tasks (folded_asks): its progress leaves them out, its "needs your
    input" questions name the merge task they fold into, and so does its Next step."""
    if not fold:
        return card
    gone = [r for r in rows if r["task"]["key"] in fold]
    p, counted = card["progress"], [r for r in gone if not r["derived"].optional]  # an optional one was never in it
    card["progress"] = {"done": p["done"] - sum(1 for r in counted if r["derived"].status == "done"),
                        "total": p["total"] - len(counted)}
    if card.get("needs_input"):
        card["needs_input"] = [{**a, "task_key": fold.get(a["task_key"], a["task_key"])} for a in card["needs_input"]]
    up = card.get("next_up")
    if up and up["task_key"] in fold:
        merge = next(r for r in rows if r["task"]["key"] == fold[up["task_key"]])
        card["next_up"] = {**up, "task_key": merge["task"]["key"],
                           "title": (merge["task"].get("goal") or "").strip() or merge["task"]["summary"]}
    return card


def _past_sent_reviews(row, d):
    """The board card's "needs your input" list leaves out a task's "PR #n waiting for your review" while his Merge,
    Close or Send back is with its agent (loopboard#57), as the epic page does; with nothing left to answer, the card
    drops `blocked_needs_input` too. Display only: the derived epic is unchanged."""
    sent = {t["task"]["key"] for t in row["tasks"] if t["task"].get("pending_flight")}
    if not sent:
        return d
    keep = [a for a in d.needs_input if not (a["kind"] == "pr" and a["task_key"] in sent)]
    flags = d.flags if keep else [f for f in d.flags if f != "blocked_needs_input"]
    # "review · you" (Your review on the phone list): only a review task he has not answered with a send keeps it
    # his; Confirm done stays his whatever was sent (derive_epic's review_owner rule, minus the sent tasks).
    owner = d.review_owner
    if owner == "human":
        def his(t) -> bool:
            x = t["derived"]
            return x.status == "review" and ("awaiting_confirmation" in x.flags
                                             or (_human(x.waiting_on) and t["task"]["key"] not in sent))
        owner = "human" if any(his(t) for t in row["tasks"]) else "agent"
    if keep == d.needs_input and flags == d.flags and owner == d.review_owner:
        return d
    return replace(d, needs_input=keep, flags=flags, review_owner=owner)


def link_state(i: dict) -> str:
    if i.get("merged_at"):
        return "live" if i.get("live_at") else "merged"
    c = effective_category(i)
    if kinds.is_(i, "change") and c != "done":
        return "open"
    if c == "in_progress" and link_waits(i):
        return "waiting"
    return {"backlog": "todo", "in_progress": "running"}.get(c, c)


def links_summary(items) -> dict:
    """Per source of the live links: `{count, state}`, `state` the most advanced (LINK_STATES). A source whose
    links are in more than one state also gets `states`, `[{state, count}]` in READ_ORDER, so the line leads with
    what is still open ("1 waiting · 10 done", issue #7); a source in one state keeps the old shape. In `states` a
    blocked link that waits on the owner counts as `needs_you`, so a source with one also gets `states`; `state`
    still says `blocked` for it, for the readers of the old shape."""
    out: dict[str, dict] = {}
    seen: dict[str, dict[str, int]] = {}
    for i in live_links(items):
        key = kinds.summary_key(i)
        s = out.setdefault(key, {"count": 0, "state": "todo", **({"source": i["source"]} if key != i["source"] else {}), **kinds.for_screen(i),
                                 **({"kind": "work"} if i.get("record_kind") == "run" else {}), **({"queue": q} if (q := kinds.queue(i)) else {})})
        s["count"] += 1
        st = link_state(i)
        if LINK_STATES.index(st) > LINK_STATES.index(s["state"]):
            s["state"] = st
        word = "needs_you" if st == "blocked" and _human(i.get("waiting_on")) else st
        by = seen.setdefault(key, {})
        by[word] = by.get(word, 0) + 1
    for src, by in seen.items():
        if len(by) > 1 or "needs_you" in by:
            out[src]["states"] = [{"state": st, "count": by[st]} for st in sorted(by, key=READ_ORDER.index)]
    return out


def task_activity(task, items) -> int:
    """When work on the task last moved: itself or any live link."""
    return moved_at(task, live_links(items))


def acceptance_criteria(done_when) -> list[str]:
    """The done when outcomes as a list: one item per non-empty line, a leading `- ` or `* ` dropped; the
    boilerplate the worker writes for auto-tasks gives none, and the one check at the end (its labelled last
    line, `end_check`) is not one of them. The name stays for the readers of the API field."""
    if not done_when or done_when.strip() == AUTO_DONE_WHEN:
        return []
    out = []
    for line in ws.split_check(done_when)[0].splitlines():
        line = line.strip()
        if line[:2] in ("- ", "* "):
            line = line[2:].strip()
        if line and line not in ("-", "*"):
            out.append(line)
    return out


def end_check(done_when) -> str | None:
    """The one check at the end: the labelled last line of done when (`Check: ...`), else None."""
    return ws.split_check(done_when)[1]


def task_waiting_since(task, items) -> int:
    """The newest of the task and its open live links."""
    open_links = [i for i in live_links(items) if effective_category(i) not in ("done", "canceled")]
    return moved_at(task, open_links)


def task_view(task, items, derived, *, project_key, epic_key, now, th, parked=False, decisions_open=0,
              evidence_missing=None, format_gaps=None, asked=None) -> dict:
    """`asked`: the open decision the task waits on the owner for (decision_ask); it makes the task wait on him
    (`waits_on_you`) and shows as `decision_ask`, absent without one, so other tasks read as before."""
    return _marker({
        "id": task["id"], "key": task["key"], "type": task["type"], "summary": task["summary"],
        "description": task["description"], "done_when": task["done_when"],
        "acceptance_criteria": acceptance_criteria(task["done_when"]), "end_check": end_check(task["done_when"]),
        "goal": task["goal"], "labels": sorted(json.loads(task["label_names"] or "[]")),
        "project_key": project_key, "epic_key": epic_key,
        **({"no_epic": True} if ff.fits_no_epic(task) else {}),
        "status": derived.status, "flags": derived.flags, "reason": derived.reason,
        "priority": task["priority"], "owner": None if task.get("not_started") else task["owner"],
        "waiting_on": task["waiting_on"], **({"not_started": True} if task.get("not_started") else {}),
        "waiting_since": task_waiting_since(task, items),
        "stalled": task_stalled(task, items, derived, now, th, parked),
        "parked": parked,
        **quiet_fields(task, items, derived, now, asked=asked is not None),
        **({"decision_ask": asked} if asked else {}),
        "refs": json.loads(task["refs"] or "[]"), "reporter": task["reporter"],
        "links_summary": links_summary(items),
        "evidence_missing": list(evidence_missing or []),
        **change_type_fields(task),
        **format_fields(format_gaps),
        "likely_duplicate_of": task.get("likely_duplicate_key"),
        "last_activity_at": task_activity(task, items),
        **_needs_input(derived.asks),
        **_agent(items, now),
        **_wait(items, now),
        **_note(task, derived),
        **card_facts(items),
        **({"pr_need": need} if (need := change_need(task, items)) else {}),
        **({"waits_for": task["held_by"]} if task.get("held_by") else {}),
        **({"optional": True} if derived.optional else {}),
    }, decisions_open)


def _note(task, derived) -> dict:
    """The open task's note in flight (NOTE_SQL, issue #37); absent with none, or when the read did not ask for it,
    so a task reads as before."""
    raw = task.get("note_flight")
    if derived.status not in OPEN_TASK:
        return {}
    out = {"note": json.loads(raw) if isinstance(raw, str) else raw} if raw else {}
    # A Merge, Close or Send back its agent has not acted on yet (PENDING_SQL, loopboard#57), on the same terms.
    if (sent := pending_of(task)) is not None:
        out["pending"] = sent
    return out


def pending_of(task) -> dict | None:
    """The task's review action in flight (PENDING_SQL) as views carry it: {kind, state, runner, at}, plus
    `follow_ups` (oldest first) only when an agent asked something after it; None with none or when not read."""
    raw = task.get("pending_flight")
    if not raw:
        return None
    p = dict(json.loads(raw) if isinstance(raw, str) else raw)
    ups = p.pop("follow_ups", None) or []
    if isinstance(ups, str):
        ups = json.loads(ups)
    if ups:
        p["follow_ups"] = sorted(ups, key=lambda f: (f["asked_at"], f["code"]))
    return p


def _agent(items, now) -> dict:
    """The heartbeat's agent state (heartbeat.agent_state); absent with no beat stored, so a task reads as before."""
    s = agent_state(items, now)
    return {"agent_state": s} if s else {}


def _wait(items, now) -> dict:
    """The task's scheduled wait (waits.task_wait, GitHub issue #7); absent when no link reports one, so a task
    reads as before."""
    w = task_wait(items, now)
    return {"wait": w} if w else {}


def _check_due(items, now) -> dict:
    """`check_due_at` on a Stalled row whose booked check is overdue (waits.task_wait): the list says when it was
    due. Absent otherwise."""
    w = task_wait(items, now)
    return {"check_due_at": w["until"]} if w and w["state"] == "overdue" else {}


def row_format(row, fsince=None) -> list[str]:
    """The filing format gaps of a load_tasks row; [] once the task is done or canceled."""
    if row["derived"].status in ("done", "canceled"):
        return []
    return ff.task_gaps(row["task"], since=fsince, items=row["items"])


def _view(row, now, th, dc=None, since=None, fsince=None) -> dict:
    """The task view of a load_tasks row; `evidence_missing` needs a with_docs row (else [])."""
    t = row["task"]
    e = row_evidence(row, since) if "docs" in row else None
    return task_view(t, row["items"], row["derived"], project_key=t["project_key"], epic_key=t["epic_key"],
                     now=now, th=th, parked=row["parked"], decisions_open=(dc or {}).get("tasks", {}).get(t["id"], 0),
                     evidence_missing=e.missing if e else [], format_gaps=row_format(row, fsince),
                     asked=decision_ask(dc, t["id"], row["derived"]))


async def _epic_doc_links(repo, ids) -> dict[int, list[dict]]:
    """Doc links of these epics, by epic id (one select)."""
    out: dict[int, list[dict]] = {i: [] for i in ids}
    if ids:
        for d in await repo.query(
                f"select subject_id, {', '.join(DOC_FIELDS)} from doc_links where subject_type = 'epic' "
                "and subject_id in (select value from json_each(?)) order by id", (json.dumps(sorted(ids)),)):
            out[d["subject_id"]].append({k: d[k] for k in DOC_FIELDS})
    return out


async def board(repo, *, now, project_key=None, waiting_on=None, fsince=None) -> dict:
    th = await thresholds(repo)
    dc = await decision_counts(repo)
    cols = {c: [] for c, _ in COLUMNS}
    shown = []
    for row in await load_epics(repo, project_key=project_key, with_parked=False, with_pending=True):
        e = row["epic"]
        d = _derive(row, now)
        if d.hidden or d.board_column not in cols:
            continue
        if waiting_on and group_of(d.state["waiting_on"]) != waiting_on:
            continue
        shown.append((row, _past_sent_reviews(row, d)))
    docs = await _epic_doc_links(repo, [row["epic"]["id"] for row, _ in shown])
    for row, d in shown:
        e = row["epic"]
        card = _card(e, row["items"], row["tasks"], d, now, th, dc, docs[e["id"]], fsince)
        cols[d.board_column].append(fold_card(card, row["tasks"], folded_asks(row["tasks"])))
    out = []
    for c, label in COLUMNS:
        cards = sorted(cols[c], key=lambda x: x["id"])
        warn = c == "review" and len(cards) > REVIEW_WARN_AT
        out.append({"column": c, "label": label, "count": len(cards), "warn": warn, "cards": cards})
    return {"columns": out}


async def project_epics(repo, *, project_key, now) -> dict | None:
    """Every epic of one project for the Epics list (navigation D2, GitHub issue #41): open, backlog, done (also
    the ones the board hides after 7 days) and canceled, by id. Each has its derived column, stage, progress,
    `on_you` (its open tasks that wait on the owner, the Needs you rule) and `stalled`. The project, the
    thresholds, its epics, its tasks and their links: the same few selects whatever the number of epics.
    None for an unknown project."""
    p = await repo.first("select key, name from projects where key = ?", (project_key,))
    if p is None:
        return None
    th = await thresholds(repo)
    out = []
    for row in await load_epics(repo, project_key=project_key, with_parked=False, with_pending=True):
        e = row["epic"]
        d = _derive(row, now)
        # a follow-up question folded into its merge task's row (loopboard#57 part 2) counts once, as that row
        fold = folded_asks(row["tasks"])
        # A question counts on the task it folds into.
        you = len({fold.get(t["task"]["key"], t["task"]["key"]) for t in row["tasks"]
                   if t["derived"].status in OPEN_TASK and waits_on_you(t["task"], t["items"], t["derived"], now)})
        card = fold_card({"progress": {"done": d.done, "total": d.total}}, row["tasks"], fold)
        out.append({"key": e["key"], "title": e["title"], "column": d.board_column, "stage": d.state["stage"],
                    "progress": card["progress"], "on_you": you,
                    "stalled": epic_stalled(e, row["items"], row["tasks"], d, now, th)})
    return {"project": {"key": p["key"], "name": p["name"]}, "epics": out,
            "open": sum(1 for e in out if e["column"] in OPEN_TASK)}


async def decision_counts(repo) -> dict:
    """Open decisions (open, answered, picked_up) per task id and per epic id. An epic counts its own
    plus its tasks'; a canceled task's decision does not count on its epic. `asks`: per task id, the newest
    decision still `open` that is not the task's own ask (decision_asks, GitHub issue #35), from the same
    select, so it costs no D1 call of its own."""
    tasks: dict[int, int] = {}
    epics: dict[int, int] = {}
    asks: dict[int, dict] = {}
    for r in await repo.query(
            "select 'n' as k, d.task_id, d.epic_id, t.epic_id as task_epic, t.status as task_status, count(*) as n, "
            "null as id, null as reply_code, null as question, null as answer_how, null as created_at, null as source "
            "from decisions d left join tasks t on t.id = d.task_id "
            f"where d.status in ({_qs(len(OPEN_DECISIONS))}) and not (d.status = 'open' and d.optional = 1) group by d.task_id, d.epic_id, t.epic_id, t.status "
            f"union all {DECISION_ASKS_SQL}",
            OPEN_DECISIONS):
        if r["k"] == "ask":
            _newest_ask(asks, r)
            continue
        if r["task_id"] is not None:
            tasks[r["task_id"]] = tasks.get(r["task_id"], 0) + r["n"]
            eid = r["task_epic"] if r["task_status"] != "canceled" else None
        else:
            eid = r["epic_id"]
        if eid is not None:
            epics[eid] = epics.get(eid, 0) + r["n"]
    return {"tasks": tasks, "epics": epics, "asks": asks}


# A task's open decisions that wait on the owner (GitHub issue #35): linked to the task, still `open` (not yet
# answered), and not the task's own ask (the ask's mirror task carries the reply code and asks it itself). The
# second half of decision_counts' select; its columns line up with the counts' half.
DECISION_ASKS_SQL = (
    "select 'ask' as k, d.task_id, null, null, null, null, d.id, d.reply_code, d.question, d.answer_how, d.created_at, "
    "case when d.answer_url is not null then d.source end "
    "from decisions d join tasks t on t.id = d.task_id "
    "where d.status = 'open' and d.optional = 0 and coalesce(t.reply_code, '') != d.reply_code")


def _newest_ask(asks: dict[int, dict], r) -> None:
    """Keep the newest open decision per task (by when it was asked, then id), and count them."""
    cur = asks.get(r["task_id"])
    n = (cur["open"] if cur else 0) + 1
    if cur is None or (r["created_at"], r["id"]) > (cur["asked_at"], cur["_id"]):
        cur = {"reply_code": r["reply_code"], "question": r["question"], "asked_at": r["created_at"], "_id": r["id"],
               "_answer_how": r["answer_how"], **({"source": r["source"]} if r["source"] else {})}
    asks[r["task_id"]] = {**cur, "open": n}


def decision_ask(dc, task_id, derived) -> dict | None:
    """The decision an open task waits on the owner for (the newest open one, GitHub issue #35): `reply_code`,
    `question`, `asked_at` and `open` (how many are open), and its `source` when that is on the gateway, or None."""
    a = (dc or {}).get("asks", {}).get(task_id)
    if a is None or derived.status not in OPEN_TASK:
        return None
    return {k: a[k] for k in ("reply_code", "question", "asked_at", "open", "source") if k in a}


async def decision_views(
    repo, where: str = "", args=(), *, order: str = "d.id", limit: int | None = None, offset: int = 0,
    with_seq: bool = False,
) -> list[dict]:
    """Decisions as REST shows them (DECISION_FIELDS plus `asked_at`, `asked_in`, `link`, `delivered_at`, `too_late_at`, `answer_at`,
    `answer_posted_to` and `events`, the newest 20), in `order`. Two selects: the decisions, then the events of all of them.
    `with_seq`: each view also carries `seq`, the value the answer route takes as `expected_seq` (the task page answers
    several open decisions from one read, loopboard#58)."""
    sql = DECISIONS_SQL + (f" where {where}" if where else "") + f" order by {order}"
    if limit is not None:
        sql += f" limit {int(limit)}" + (f" offset {int(offset)}" if offset else "")
    rows = await repo.query(sql, args)
    events: dict[int, list] = {}
    # `delivered_at`: when the router first reported the answer delivered to the agent that asked (the earliest
    # decision.delivered event, of all the decision's events, not only the newest 20), null while it waits.
    # `too_late_at`: likewise the first decision.too_late, the router's report that the agent's ask had closed
    # before the answer came. Both taken in the same events read: a window over the rows that read already ranks.
    delivered: dict[int, int] = {}
    too_late: dict[int, int] = {}
    if rows:
        for ev in await repo.query(
                "select decision_id, at, actor, via, kind, payload, first_delivered, first_too_late from ("
                "select e.*, row_number() over (partition by decision_id order by at desc, id desc) as rn, "
                "min(case when kind = 'decision.delivered' then at end) over (partition by decision_id) "
                "as first_delivered, "
                "min(case when kind = 'decision.too_late' then at end) over (partition by decision_id) "
                "as first_too_late "
                "from decision_events e where decision_id in (select value from json_each(?))) "
                "where rn <= ? order by decision_id, at desc, id desc",
                (json.dumps([r["id"] for r in rows]), DECISION_EVENTS_SHOWN)):
            did, first, late = ev.pop("decision_id"), ev.pop("first_delivered"), ev.pop("first_too_late")
            if first is not None:
                delivered[did] = first
            if late is not None:
                too_late[did] = late
            events.setdefault(did, []).append({**ev, "payload": json.loads(ev["payload"])})
    return [{**{k: r[k] for k in DECISION_FIELDS}, "options": json.loads(r["options"] or "[]"),
             "context_drafted": bool(r["context_drafted"]), **({"optional": True} if r["optional"] else {}),
             **({"answered_via": "chat"} if r["answered_via"] == kinds.IN_CHAT and r["answer_url"] is not None else {}),
             "asked_at": r["created_at"], "asked_in": asked_in(r), "delivered_at": delivered.get(r["id"]) or answer_arrived(r), "too_late_at": too_late.get(r["id"]),
             "answer_at": at_its_source(r) or answer_at(r["target"], card_url(r) or r["answer_at_url"], r["source"]),
             "answer_posted_to": None if at_its_source(r) else answer_posted_to(r["target"], r["answer_at_url"], r["source"]),
             "link": question_links.said(r, events.get(r["id"], []), own=bool(r["card"]) or at_its_source(r) is not None),
             "events": events.get(r["id"], []), **({"seq": r["seq"]} if with_seq else {})}
            for r in rows]


def at_its_source(r) -> dict | None:
    """A gateway source's question is answered there, or here when it came with a form (source_answers.attach). `ref`: the
    record of that source it is about, else its own id."""
    if r.get("answer_url") is None:
        return None
    # People know the work by its id there, not the question in it.
    source, _, about = (r.get("about") or "").partition(" ")
    return {"source": r["source"], "ref": about if source == r["source"] else r["external_id"], "url": r["answer_url"] or None,
            "page": True, "gateway": True}


def answer_arrived(r) -> int | None:
    """When an answer handed to the gateway reached the source."""
    sent = json.loads(r["sent"]) if r.get("sent") else {}
    return sent["ended_at"] if sent.get("state") in commands.ARRIVED else None


def card_url(r) -> str | None:
    """The link of the question card the decision was made from (loopboard#5); None for any other decision."""
    return json.loads(r["card"]).get("url") if r.get("card") else None


def asked_in(r) -> dict | None:
    """Where the decision was asked, as reads show it: `{kind, name}` (an Orca chat or worker, a Telegram topic,
    a job; the name may be null), or None when not known. A Telegram topic also carries its thread id as `topic`,
    which the web turns into a link with TELEGRAM_TOPIC_URL (LOOPBOARD-181); every other reference (an Orca chat or
    dispatch id, a job id) stays inside the Worker."""
    kind = r.get("asked_kind")
    if not kind:
        return None
    out = {"kind": kind if r.get("answer_url") is None else kinds.PLACES[kind], "name": r.get("asked_name")}
    ref = r.get("asked_ref")
    if kind == kinds.TOPIC and r.get("answer_url") is None and isinstance(ref, str) and ref.isdigit():
        out["topic"] = ref
    if r.get("answer_url") is not None and isinstance(ref, str) and ref.startswith(("http://", "https://")):
        out["url"] = ref  # a source on the gateway gives the address itself
    return out


def target_item(target, url) -> dict | None:
    """The item a `kanban:`, `paperclip:` or `github:` target names, as `{source, ref, url}`; None for a thread
    target. A GitHub target with no linked item gets the public issue URL, which GitHub redirects to the PR."""
    if not target or target == "thread" or ":" not in target:
        return None
    source, _, ref = target.partition(":")
    return {"source": source, "ref": ref, "url": url if url is not None else kinds.page(target)}


def owned_by_target(target, source) -> bool:
    """True when the decision came from its target's own system (a Kanban card's decision from the Kanban
    connector, and so on). A Hermes ask's target (its `on_answer`) only says where Hermes posts the answer
    afterwards: the asking agent still gets it from Loopboard, so it is never owned there."""
    return any(r.partition(":")[0] == source for r in kinds.target_refs(target))


def answer_at(target, url, source) -> dict | None:
    """Where a decision owned by its target is answered (a Loopboard answer reaches none of them): the target item,
    or None when the decision is answered in Loopboard (a thread target, or one its source does not own)."""
    if not owned_by_target(target, source):
        return None
    at = target_item(target, url)
    # `page`: its link opens the question itself, so the screens show one button to it.
    return {**at, "page": True} if at and kinds.source(source).cards_on_record else at


def answer_posted_to(target, url, source) -> dict | None:
    """Where the answer of a decision answered in Loopboard is also posted afterwards: the target item when its
    source does not own it (a Hermes ask's `on_answer`), else None."""
    return None if owned_by_target(target, source) else target_item(target, url)


def _activity(events: list[dict], decisions: list[dict], lines: list[dict] = ()) -> list[dict]:
    """Events, decisions and runner progress lines interleaved, newest first; `type` is `event`, `decision`
    or `progress` (a decision sits at its status_at, a line at its own `at`)."""
    rows = [{"type": "event", **e} for e in events] + [{"type": "decision", "at": d["status_at"], **d}
                                                      for d in decisions]
    answered = {d["reply_code"] for d in decisions if (d.get("answer") or "").strip()}
    rows += [{"type": "progress", **ln} for ln in lines if not _answer_shown(ln, answered)]
    return sorted(rows, key=lambda r: -r["at"])  # stable: events, decisions, then lines, at a tie


def _answer_shown(ln: dict, answered: set) -> bool:
    """An owner's answer line from his runner's item (`answer:<id>` by `human:*`, GitHub issue #9) whose decision
    codes all have an answered decision on this task: the decision rows already show that answer."""
    if not (ln.get("ref") or "").startswith("answer:") or not (ln.get("by") or "").startswith("human:"):
        return False
    codes = set(DCODE_TEXT.findall(ln.get("text") or ""))
    return bool(codes) and codes <= answered


# The decision codes an owner's answer line names (the Orca connector writes them as `(D-12, D-13)`).
DCODE_TEXT = re.compile(r"(?<![A-Za-z0-9_-])D-[0-9]{1,6}(?![A-Za-z0-9_-])")


# A runner's record changing only these (docs/design-task-page-f.md, Part A) is a sync change: its status,
# waiter, block reason, next step, title, activity time or text. The task page folds these by default.
SYNC_ITEM_KEYS = frozenset(("status_category", "raw_status", "waiting_on", "blocked_reason", "next_step", "title",
                            "last_activity_at", "text_changed", "record"))
# A run has no owner of its own: it is the one of the work it belongs to, whose own change of owner shows (loopboard#103).
SYNC_RUN_KEYS = SYNC_ITEM_KEYS | {"owner"}
# A text change at the source (issue #24): an item of any source whose only changes are its text and activity time,
# and the task text that follows it (`from_source`, or the one-off script that put the source's text back).
SOURCE_TEXT_ITEM_KEYS = frozenset(("text_changed", "last_activity_at"))
TASK_TEXT_KEYS = frozenset(("goal", "description", "done_when"))
# Filing clean-up (issue #25): the work-type pass setting or re-setting a task's change type, and a task change whose
# every value is the same before and after (next to plain notes of who set it or why, which change nothing alone).
WORK_TYPE_KEYS = frozenset(("change_type", "change_type_source", "change_type_confidence"))
WORDS_KEYS = frozenset(("question", "answer_how", "summary", "why", "follows"))
NO_CHANGE_NOTES = frozenset(("change_type_source", "change_type_confidence", "why", "via_script"))
CHANGES = ("default", "all")


def _source_task_text(p: dict) -> bool:
    """A `task.updated` payload that only records the task's text taking its source's text."""
    if isinstance(p.get("from_source"), str):
        return set(p) - {"from_source"} <= TASK_TEXT_KEYS
    fs = p.get("text_from_source")
    if str(p.get("via_script") or "").startswith("rewrite_text"):  # undoing a rewrite shows, as the rewrite does
        return False
    return isinstance(fs, dict) and fs.get("to") == 1 \
        and set(p) - {"text_from_source", "via_script"} <= TASK_TEXT_KEYS


def _from_to(v) -> bool:
    return isinstance(v, dict) and "from" in v and "to" in v


def _same(a, b) -> bool:
    """Equal as the web compares them (JSON text), so `1` and `true` stay different."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _filing_clean_up(r: dict, p: dict) -> bool:
    """A `task.updated` the work-type pass wrote that only sets or re-sets the change type, or one that changes no
    value, whoever wrote it. A person's change type comes from the API with its own actor, so it still shows."""
    if r.get("actor") == WORK_TYPE_ACTOR and r.get("via") == WORK_TYPE_VIA and "change_type" in p \
            and set(p) <= WORK_TYPE_KEYS:
        return True
    pairs = [v for v in p.values() if _from_to(v)]
    return bool(pairs) and all(_same(v["from"], v["to"]) for v in pairs) \
        and all(k in NO_CHANGE_NOTES for k, v in p.items() if not _from_to(v))


def _sync_change(r: dict, items: dict) -> bool:
    """A `task.updated` that changes only `waiting_on`, only takes the source's text or is filing clean-up (the
    work-type pass, or no value changed); an `item.updated` of an item whose source shows its agents working and whose every change is in
    SYNC_ITEM_KEYS (for a run, its owner too), or one of any item whose only change is its text at the source. Every other row shows, including
    any other change of a pull request or an issue, a person's edit of the task's text and a change type a person sets."""
    if r["type"] != "event" or not isinstance(r.get("payload"), dict) or not r["payload"]:
        return False
    p = r["payload"]
    keys = set(p)
    if r["kind"] == "task.updated" and r["subject_type"] == "task":
        if p.get("follows") and keys <= WORDS_KEYS:  # its question's newest words (loopboard#121)
            return True
        return keys == {"waiting_on"} or _source_task_text(p) or _filing_clean_up(r, p)
    if r["kind"] == "item.updated" and r["subject_type"] == "item":
        # An item's activity time moved, or whether its pull request can be merged, nothing else (issue #29, loopboard#105).
        if keys <= {"last_activity_at", "merge_state"}:
            return True
        if p.get("text_changed") is True and keys <= SOURCE_TEXT_ITEM_KEYS:
            return True
        it = items.get(r["subject_id"])
        return it is not None and kinds.seen_working(it) and keys <= (SYNC_RUN_KEYS if kinds.is_(it, "run") else SYNC_ITEM_KEYS)
    return False


# The brief's Last (issue #29): only rows that say where the work stands count. Every other row (filing, labels,
# change type, text changes, backfills, waiter flips, owner and title edits, other task edits, a decision closed as
# moot, a runner's next step on its own, a delivered nudge, task created) stays in the activity but is never Last;
# so is any sync change the page folds, which covers a runner's own status rows. web/src/brief.ts words it.
LAST_DECISIONS = frozenset(("open", "answered", "picked_up", "done"))
LAST_EVENTS = frozenset(("task.message_queued", "task.message_acted", "task.message_not_sent",
                         "task.status_changed", "task.done_confirmed", "stall.started", "stall.cleared", "item.created", "item.deployed",
                         "epic.question_answered", "epic.question_asked"))


def _set(v) -> bool:
    """A field the row moved to a value: a {from, to} pair that differs and ends set, or an older plain value."""
    if _from_to(v):
        return v["to"] is not None and not _same(v["from"], v["to"])
    return v is not None


def _says_where_it_stands(r: dict, sync: bool) -> bool:
    if r["type"] == "progress":
        return True
    if r["type"] == "decision":
        return r["status"] in LAST_DECISIONS
    if sync or r["type"] != "event":
        return False
    p = r["payload"] if isinstance(r.get("payload"), dict) else {}
    if r["kind"] in LAST_EVENTS or r["kind"] == "task.message_delivered" and p.get("kind") == "answer":
        return True  # an answer to a question card closes the question once it is sent (loopboard#73)
    if r["kind"] == "item.updated":
        cat: dict | str | None = p.get("status_category")
        moved = (not _same(cat.get("from"), cat.get("to"))) if isinstance(cat, dict) and _from_to(cat) \
            else cat is not None
        return moved or _set(p.get("merged_at")) or _set(p.get("live_at"))
    if r["kind"] == "task.updated":
        q = p.get("question")
        return bool(q.get("to") if isinstance(q, dict) else q)
    return False


def _last(activity: list[dict], sync: list[bool]) -> dict | None:
    """The newest row that says where the work stands, in the activity's own order (newest first), or None."""
    return next((r for r, s in zip(activity, sync) if _says_where_it_stands(r, s)), None)


PROGRESS_LIMIT = 200


ITEM_CONTEXT = ("source", "title", "url", "external_id")


def _item_context(i: dict) -> dict:
    return {**{k: i.get(k) for k in ITEM_CONTEXT}, "kind": kinds.kind(i)}


async def _activity_context(repo, rows: list[dict], items: list[dict]) -> list[dict]:
    """What a task's activity rows need to say what happened: an item's event gets the item (source, title, url,
    external id), a runner message's event gets the message (kind, text). A nudge (`comment`) also carries its runner,
    when it was delivered and acted on, and the agent's reply, so its rows can name the agent. The task's linked items
    are already loaded; the messages cost one query, only when the page (or Last) has a message event."""
    by_id = {i["id"]: i for i in items}
    mids = {r["payload"].get("message") for r in rows if r["type"] == "event" and r["kind"].startswith("task.message_")
            and isinstance(r.get("payload"), dict)} - {None}
    msgs = {m["id"]: m for m in await repo.query(
        "select id, kind, text, runner, delivered_at, acted_at, reply, link, not_sent_reason, (select json_object('kind', q.kind, 'question', q.question, "
        "'text', q.text) from question_messages q where q.message_id = runner_messages.id) as about from runner_messages "
        "where id in (select value from json_each(?))",
        (json.dumps(sorted(mids)),))} if mids else {}
    sent = await commands.rows(repo, {r["payload"]["command"] for r in rows if r["type"] == "event" and r["kind"].startswith("task.message_")
                                      and isinstance(r.get("payload"), dict) and r["payload"].get("command")})
    out = []
    for r in rows:
        if r["type"] == "progress":
            r = {**r, "item": _item_context(by_id[r["item_id"]]) if r["item_id"] in by_id
                 else {"source": r["source"], "title": None, "url": None, "external_id": r["external_id"], "kind": kinds.kind(r)}}
            r.pop("record_kind", None)
        elif r["type"] == "event" and r["subject_type"] == "item" and r["subject_id"] in by_id:
            r = {**r, "item": _item_context(by_id[r["subject_id"]])}
        elif r["type"] == "event" and isinstance(r.get("payload"), dict) and r["payload"].get("command") and r["kind"].startswith("task.message_"):
            r = {**r, "message": commands.shown(r["payload"], sent.get(r["payload"]["command"]))}
        elif r["type"] == "event" and isinstance(r.get("payload"), dict) and r["payload"].get("message") in msgs:
            m = msgs[r["payload"]["message"]]
            r = {**r, "message": {"kind": m["kind"], "text": m["text"], **({"about": json.loads(m["about"])} if m["about"] else {})}}
            if m["kind"] == "comment" or m["runner"] == rq.CARRIED:  # every other kind reads exactly as before the nudge
                r["message"].update({k: m[k] for k in ("runner", "delivered_at", "acted_at", "reply")})
                if m["runner"] == rq.CARRIED:
                    r["message"].update({k: m[k] for k in ("link", "not_sent_reason")})
        out.append(r)
    return out


def _human(w) -> bool:
    return bool(w) and w.startswith("human:")


async def _project_id(repo, project_key):
    """None when no filter; -1 for an unknown key so the filter matches nothing."""
    if not project_key:
        return None
    p = await repo.first("select id from projects where key = ?", (project_key,))
    return p["id"] if p else -1


# --- Needs you: every row carries its question (docs/design-needs-you-questions.md) ---

ASK_ORDER = ("decide", "review", "release", "confirm", "later")
NO_QUESTION = "No question recorded yet."
ASK_AGENT = "Ask your agent about this task:"
REPLY = "Reply to your agent:"


def _ask(kind, question, answer_how, reply_code, *, auto=True, missing=False, url=None, words=False) -> dict:
    """`words`: a question in words, which the board takes an answer to (`in_words`, questions.py); the others have a button of their own."""
    return {"ask_kind": kind, "question": question, "answer_how": answer_how, "reply_code": reply_code,
            "auto": auto, "missing_question": missing, "url": url, **({"in_words": True} if words else {})}


def epic_ask(e: dict) -> dict | None:
    """What an epic asks him itself (GitHub issue #47); None when it does not wait on him."""
    if not _human(e["waiting_on"]) or e["manual_column"] == "canceled":
        return None
    return (_ask("decide", e["question"], e["answer_how"], e["reply_code"], auto=False, words=True) if e.get("question")
            else _missing(e["key"]))


async def has_decision(repo, a: dict | None) -> bool:
    return bool(a and a["reply_code"] and await _decision_states(repo, [a["reply_code"]]))


async def own_ask(repo, row: dict, now: int) -> dict | None:
    """What a task asks him in words, as its page shows it, or its `No question recorded`; None when it asks nothing, asks with a button,
    or asks with a decision."""
    a = await _detail_ask(repo, row, now)
    if a is None or not (a.get("in_words") or a["missing_question"]) or await has_decision(repo, a):
        return None
    return a


def asked_item(items: list[dict], a: dict | None) -> dict | None:
    """The record behind a question the board worked out (`auto`), else None."""
    if a is None or not a["auto"] or a["missing_question"]:
        return None
    return next((i for i in live_links(items) if a["question"] in ((card_words(i) or ("",))[0], input_text(i), assigned_question(i))), None)


def _missing(ref) -> dict:
    return _ask("decide", NO_QUESTION, ASK_AGENT, f"{ref}?", missing=True)


def _pr_name(external_id: str) -> str:
    """`owner/repo#7` -> `repo#7`."""
    repo, _, n = external_id.rpartition("#")
    return f"{repo.rsplit('/', 1)[-1]}#{n}"


def _computed(task, items, flags):
    """Rules 2-3, 5-8 for one task over its links other than merged-not-live ones (those always fold
    into the Release row): a stored question, else the standard question; None when nothing here
    waits on the human."""
    settled = task.get("reply_status") not in (None, "open") and card_ask(task) is not None  # answered, and another is open
    if task.get("question") and not settled and not task.get("optional"):
        return _ask(task.get("ask_kind") or "decide", task["question"], task.get("answer_how"),
                    task.get("reply_code"), auto=False, words=True)
    if "awaiting_confirmation" in flags:
        return _ask("confirm", "The agent says this is done. Is it?",
                    "Press Confirm done, or tell your agent what is missing.", None)
    if (c := card_ask(task)) is not None:
        return {**_ask("decide", c["question"], c["answer_how"], c["reply_code"], auto=False, url=c["url"]),
                **({"more_questions": c["open"] - 1} if c["open"] > 1 else {})}
    links = live_links(items)
    if "blocked_needs_input" in flags:
        card = next((i for i in links if kinds.of(i).decided_as_card and effective_category(i) == "blocked"
                     and i.get("blocked_reason") == "needs_input"), None)
        if card:
            return _ask("decide", *card_words(card), url=card.get("url"), words=True)
    human = _human(task.get("waiting_on"))
    if human:
        # Only one he can act on: the others say what they need on the task (loopboard#105).
        prs = [i for i in links if kinds.is_(i, "change") and link_state(i) == "open" and merge_need(i) is None]
        prs.sort(key=lambda i: not _human(i.get("waiting_on")))
        if prs:
            name = _pr_name(prs[0]["external_id"])
            said = (f"Look at PR {name}: the board could not read whether it can be merged."
                    if merge_unread(prs[0]) else f"Merge PR {name}?")
            return _ask("review", said, REPLY, f"merge {name}", url=prs[0].get("url"))
        card = next((i for i in links if kinds.of(i).decided_as_card and effective_category(i) == "review"), None)
        if card:
            return _ask("review", *card_words(card), url=card.get("url"), words=True)
    if (mine := assigned_issue(task, items)) is not None:
        # Work that only is his asks nothing in words: he finishes it or gives it back where it is.
        said = card_words(mine) is not None or effective_category(mine) == "blocked" and bool((mine.get("next_step") or "").strip())
        return _ask("decide", *(card_words(mine) or (assigned_question(mine), assigned_how(mine), None)), url=mine.get("url"), words=said)
    if human or "blocked_needs_input" in flags:
        return _missing(task["key"])
    return None


def optional_ask(task: dict) -> dict | None:
    """The task's open question that its agent marked as optional (loopboard#122): its own, or that of a task merged into it. It
    lists under Later, and only when the task asks nothing else."""
    if task.get("optional") and task.get("question"):
        c = task
    elif not (c := json.loads(task.get("card_ask") or "{}")).get("optional"):
        return None
    return {**_ask("later", c["question"], c["answer_how"], c["reply_code"], auto=False), "optional": True}


def review_ask(a: dict) -> bool:
    """The ask is the review question the board computes for an open PR or a card in review ("Merge PR …?",
    "Approve card …?"), not a question someone asked in words. A Merge, Close or Send back answers it (loopboard#57)."""
    return bool(a["auto"]) and a["ask_kind"] == "review"


_MERGE = re.compile(r"(?<!\bno )(?<!\bnot )(?<!\bwithout )\bmerge\b", re.I)
_PR_NAMED = re.compile(r"([\w.-]+)?#(\d+)|\bPRs? (\d+)", re.I)


def merge_asked(task: dict, items: list[dict], codes=None) -> list[int]:
    """The ids of the open pull requests of the task that an open question about it asks to merge: that question, with its choices, stands
    for the board's own "Merge PR ...?" (loopboard#108). It names the pull request, or it is the task's only open one. `codes`: only these."""
    asks = [a for a in json.loads(task.get("asks_about") or "[]") if _MERGE.search(a["question"]) and (codes is None or a["code"] in codes)]
    prs = [i for i in live_links(items) if kinds.is_(i, "change") and link_state(i) == "open"] if asks else []
    out = []
    for a in asks:
        named = [(r or "", n or m) for r, n, m in _PR_NAMED.findall(a["question"])]
        if pull := kinds.target_pull(a["target"]):
            named.append(pull)
        for i in prs:
            repo, _, n = _pr_name(i["external_id"]).rpartition("#")
            if (len(prs) == 1 and not named) or any(m == n and r.lower() in ("", "pr", repo.lower()) for r, m in named):
                out.append(i["id"])
    return out


def ask_beside(task, items, a, flags, now, codes=None):
    """`a`, the task's own ask, or what is left of it past the pull requests a question asks to merge."""
    if a is None or not review_ask(a) or not (gone := merge_asked(task, items, codes)):
        return a
    return resolve_ask(task, [i for i in items if i["id"] not in gone], flags, now)


def _merged(i) -> bool:
    return bool(i.get("merged_at")) and not i.get("live_at")


def _merged_links(items) -> list[dict]:
    out = [i for i in live_links(items) if _merged(i)]
    return sorted(out, key=lambda i: (i["merged_at"], i["id"]))


def resolve_ask(task: dict, items: list[dict], flags: list[str], now: int):
    """The task's own ask (rules 1-3, 5-8), or None when it gets no row of its own. Merged-not-live
    links are left out: they always fold into the project's Release row (rule 4). The "no question
    recorded" fallback is dropped when merged-not-live links are the task's only open work, since
    the Release row covers it. `not_before` in the future only moves the own row to Later; so does an open task the
    stored question waits for, named as `waits_for` (loopboard#105)."""
    rest = [i for i in items if not _merged(i)]
    a = _computed(task, rest, [f for f in flags if f != "merged_not_live"])
    if (a is None or a["missing_question"]) and (o := optional_ask(task)) is not None:
        return {**o, **({"waits_for": task["held_by"]} if task.get("held_by") else {})}
    if a is not None and a["missing_question"] and _merged_links(items):
        if not any(effective_category(i) not in ("done", "canceled") for i in live_links(rest)):
            a = None
    nb = task.get("not_before")
    if a is not None and nb is not None and nb > now:
        a = {**a, "ask_kind": "later"}
    if a is not None and task.get("held_by") and task.get("question"):
        a = {**a, "ask_kind": "later", "waits_for": task["held_by"]}
    return a


# --- Quiet board (docs/design-quiet-board.md): what the default task views show ---

def waits_on_you(task: dict, items: list[dict], derived, now: int) -> bool:
    """True when the open task has a Needs you row of its own with a real question (resolve_ask: a stored
    question whose decision, if any, is still open, Confirm done, a blocked card's question, a PR to merge, a
    card to approve). A task that only waits for its project's release, or waits on the human with nothing
    to answer, does not wait on you, whatever its stored `waiting_on`."""
    if derived.status not in OPEN_TASK or not _task_reasons(task, derived):
        return False
    a = resolve_ask(task, items, derived.flags, now)
    if a is None or a["missing_question"] or a.get("waits_for") or a.get("optional"):
        return False
    return a["reply_code"] != task.get("reply_code") or task.get("reply_status") in (None, "open")


def in_backlog(task: dict, derived, waits: bool) -> bool:
    """True for an open todo task the default views keep behind Backlog: it asks the owner nothing and lacks
    an epic or a goal. In progress, review and asking tasks always show; the rule reads live state, so a task
    leaves the backlog by itself once it moves, gets a question, or has both an epic and a goal."""
    filed = task.get("epic_id") is not None and bool((task.get("goal") or "").strip())
    return derived.status == "todo" and not derived.asks and not waits and not filed


def _input_ask(derived):
    """The ask of a link blocked on his input that has no question of its own on the board (an Orca Needs-you
    item; a Kanban card already asks its own): the item's question, answered where it asks (GitHub issue #35).
    It shows on the card and the task page only: Needs you lists the item's decision, if any, as its own row."""
    i = next((a for a in derived.asks if a["kind"] == "input"), None)
    if i is None or derived.status not in OPEN_TASK:
        return None
    where = kinds.place(i["source"])
    return _ask("decide", i["text"], f"Answer it in {where}, item {i['ref']}.", None, url=i["url"], words=True)


def quiet_fields(task: dict, items: list[dict], derived, now: int, *, asked: bool = False) -> dict:
    """`in_backlog` and `waits_on_you` of a task view. `asked`: the open task has an open decision for the owner
    (decision_ask, GitHub issue #35), so it waits on him whatever its stored waiter; so does a task blocked on
    his input (`_input_ask`), which reads "needs you"."""
    waits = (waits_on_you(task, items, derived, now) or (asked and derived.status in OPEN_TASK)
             or _input_ask(derived) is not None)
    return {"in_backlog": in_backlog(task, derived, waits), "waits_on_you": waits}


def row_in_backlog(row, now: int) -> bool:
    """in_backlog of a load_tasks row."""
    t, d = row["task"], row["derived"]
    return in_backlog(t, d, waits_on_you(t, row["items"], d, now))


def release_ask(name: str, project_key: str) -> dict:
    return _ask("release", f"Release {name} to its live branch?", REPLY, f"release {project_key.lower()}")


def release_rows(tasks: list[dict], waiting: list[dict], names: dict[str, str]) -> list[dict]:
    """One Release row per project whose repo is released, over what waits for it (`waiting`, not_live.waiting), wherever its
    tasks sit, plus the merged-not-live links of the open tasks (load_tasks rows) whose source never said how they stand to a
    release. Its `items` list everything, oldest first, then what users will not notice (`why`); only the others are counted,
    and a project with nothing else gets no row. `id` is the project id."""
    by_project: dict[str, list[dict]] = {}
    pids: dict[str, int] = {}
    for i in waiting:
        pids[i["project_key"]] = i["project_id"]
        by_project.setdefault(i["project_key"], []).append(i)
    for row in tasks:
        if links := [i for i in _merged_links(row["items"]) if i["release_state"] is None]:
            pk = row["task"]["project_key"]
            pids[pk] = row["task"]["project_id"]
            by_project.setdefault(pk, []).extend(links)
    out = []
    for pk, links in by_project.items():
        links.sort(key=lambda i: (not_live.apart(i) is not None, i["merged_at"], i["id"]))
        counted = [i for i in links if not_live.apart(i) is None]
        if not counted:
            continue
        name = names.get(pk, pk)
        a = release_ask(name, pk)
        out.append({
            "kind": "release", "id": pids[pk], "ref": f"release:{pk}",
            "title": f"{name}: {len(counted)} merged, waiting for the release",
            "project_key": pk, "epic_key": None, "url": None, "waiting_on": None,
            "waiting_since": counted[0]["merged_at"], "reasons": ["merged, not live"],
            **{k: v for k, v in a.items() if k != "url"},
            "context": ", ".join(i["title"] for i in counted),
            "items": [{"ref": item_ref(i), "title": i["title"], "url": i["url"], "project_key": pk,
                       **({"why": why} if (why := not_live.apart(i)) else {})} for i in links],
        })
    return out


def _task_reasons(t, d) -> list[str]:
    reasons = []
    if _human(t["waiting_on"]):
        reasons.append("waiting on you")
    if "awaiting_confirmation" in d.flags:
        reasons.append("awaiting your confirmation")
    if "merged_not_live" in d.flags:
        reasons.append("merged, not live")
    if any(a["kind"] == "card" for a in d.asks):
        reasons.append("an agent asked you")
    if any(a["kind"] == "assigned" for a in d.asks) and not reasons:
        reasons.append("assigned to you")
    if any(a["kind"] == "input" for a in d.asks):  # an item blocked on his input; a question or PR has its own row
        reasons.append("blocked: needs your input")
    if optional_ask(t) is not None and not reasons:
        reasons.append("optional question")
    return reasons


async def _decision_states(repo, codes) -> dict[str, dict]:
    """`status` and `seq` of each reply code that has a decision row (one read per 90 codes)."""
    out: dict[str, dict] = {}
    for part in chunks(sorted({c for c in codes if c}), 90):
        for r in await repo.query(
                f"select reply_code, status, seq from decisions where reply_code in ({_qs(len(part))})", part):
            out[r["reply_code"]] = r
    return out


async def _attach_decisions(repo, rows, known: dict[str, dict]) -> None:
    """Set each row's `decision`: the decision view of its reply code as GET /api/decisions/{code} shows it
    (decision_views plus `seq`; `events` are the newest 20), or None. Only codes in `known` (the reply codes
    of the list's epic and task rows that have a decision row) get one. One decision_views read per 90
    codes, so the rows cost one query for their decisions and one for their events."""
    views: dict[str, dict] = {}
    for part in chunks(sorted({r["reply_code"] for r in rows if r.get("reply_code") in known}), 90):
        for v in await decision_views(repo, f"d.reply_code in ({_qs(len(part))})", part):
            views[v["reply_code"]] = {**v, "seq": known[v["reply_code"]]["seq"]}
    for r in rows:
        r["decision"] = views.get(r.get("reply_code"))


PLAN_ROLES = ("design", "plan")  # what was going to be done, so no proof that it was
NOTE_MAX = 280


async def _attach_proof(repo, asks: list[tuple[dict, dict]]) -> None:
    """Give each standard Confirm done ask (with its task) what he needs to judge it, as `proof` (loopboard#105):
    `criteria`, what should be true now; `note` `{text, at}`, what its agent last wrote about the task, or null; `links`
    `[{kind, title, ref}]`, the documents linked to it except its design and plan, `[]` when no proof is linked. Two
    reads, only when the list has such an ask."""
    of = {t["id"]: (a, t) for a, t in asks if a["auto"] and a["ask_kind"] == "confirm"}
    if not of:
        return
    ids = (json.dumps(sorted(of)),)
    notes = {r["task_id"]: r for r in await repo.query(
        "select task_id, reply, acted_at from (select task_id, reply, acted_at from runner_messages union all select task_id, reply, acted_at from source_messages) "
        "where task_id in (select value from json_each(?)) and coalesce(reply, '') != '' order by acted_at", ids)}
    links: dict[int, list[dict]] = {}
    for r in await repo.query("select subject_id, kind, title, ref, role from doc_links where subject_type = 'task' "
                              "and subject_id in (select value from json_each(?)) order by id", ids):
        if r["role"] not in PLAN_ROLES:
            links.setdefault(r["subject_id"], []).append({k: r[k] for k in ("kind", "title", "ref")})
    for i, (a, t) in of.items():
        n = notes.get(i)
        # A card's brief may follow the outcomes as a fenced block: no outcome.
        said = (t["done_when"] or "").split("```")[0]
        a["proof"] = redact({"criteria": acceptance_criteria(said), "check": end_check(said), "note": n and {"text": _clip(n["reply"], NOTE_MAX), "at": n["acted_at"]},
                             "links": links.get(i, [])})


def _clip(text: str, most: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _attach_cards(rows, tasks: dict[str, dict], now: int) -> None:
    """Set each task row's `card`: the task its strip names (design F), with its pull requests, its links and its
    agent. That is the card its decision is linked to while that task is open and in the list's project, else the
    row's own task. From the tasks the list already loaded, so it costs no D1 call."""
    for r in rows:
        if r["kind"] != "task":
            continue
        row = tasks.get((r["decision"] or {}).get("task_key")) or tasks[r["ref"]]
        t, items = row["task"], row["items"]
        counts = pr_counts(items)
        r["card"] = {"key": t["key"], "title": t["summary"], "links_summary": links_summary(items),
                     "last_activity_at": task_activity(t, items), **({"pr_counts": counts} if counts else {}),
                     **_agent(items, now), **_wait(items, now)}


def _asks_past_closed(row) -> bool:
    """A Done epic whose own question still lists: its last open tasks were closed at the source, not finished, and that
    must not take the question away before the owner answers it (loopboard#66)."""
    return bool(row["epic"].get("question")) and any(
        t["derived"].closed_at_source and t["task"]["status"] != "canceled" for t in row["tasks"])


async def _needs_you_rows(repo, *, now, project_key, sort) -> tuple[list[dict], dict[str, dict], dict[str, dict]]:
    """Every Needs-you row in order, without its `decision`, the decision states of the epic and task
    rows' reply codes (for _attach_decisions) and the open tasks' rows by key (for _attach_cards). Reads only what can list: the epics, every task of the epics
    waiting on the human, and the tasks that may derive open (MAYBE_OPEN) with their links."""
    projects = await repo.query("select id, key, name from projects")
    pid = (next((p["id"] for p in projects if p["key"] == project_key), -1) if project_key else None)
    epics = await _epics(repo, project_key)
    rows = []
    asking = [e for e in epics if _human(e["waiting_on"]) and e["manual_column"] != "canceled"]
    tasks = (await load_tasks(repo, epic_ids=[e["id"] for e in asking], project_id=pid, with_parked=False)
             if asking else [])
    for row in _epic_rows(asking, tasks):
        e, items = row["epic"], row["items"]
        d = _derive(row, now)
        if d.board_column in ("done", "canceled") and not _asks_past_closed(row):
            continue
        # Only the epic's own wait lists (GitHub issue #47): an ask of one of its tasks has that task's row, and an
        # epic whose next step an agent holds is not his turn, whatever was set on it.
        if d.state["waiting_from"] not in OWN_WAIT or not _human(d.state["waiting_on"]):
            continue
        reasons = ["waiting on you"]
        if "awaiting_approval" in d.flags:
            reasons.append("awaiting your approval")
        a = epic_ask({**e, "waiting_on": d.state["waiting_on"]})
        rows.append({"kind": "epic", "id": e["id"], "ref": e["key"], "title": e["title"],
                     "project_key": e["project_key"], "epic_key": e["key"], "url": None,
                     "waiting_on": d.state["waiting_on"], "waiting_since": _waiting_since(e, items, row["tasks"]),
                     "reasons": reasons, **{k: v for k, v in a.items() if k != "url"},
                     "context": e["goal"], "items": None})
    # Tasks of hidden epics don't list. An epic is hidden when canceled, or done and old; a done epic has no
    # open task (derive_epic), so for open tasks only canceled epics of the project filter hide them.
    hidden = {e["id"] for e in epics if e["manual_column"] == "canceled"}
    open_tasks = []
    for row in await load_tasks(repo, project_id=pid, open_only=True, with_parked=False, with_pending=True):
        t, d = row["task"], row["derived"]
        if t["epic_id"] in hidden or d.status not in OPEN_TASK:
            continue
        open_tasks.append(row)
        reasons = _task_reasons(t, d)
        if not reasons:
            continue
        a = resolve_ask(t, row["items"], d.flags, now)
        if a is None or a["missing_question"]:
            continue
        if t.get("pending_flight") and review_ask(a):
            continue  # his Merge, Close or Send back answered it and is with the agent (loopboard#57)
        rows.append({"kind": "task", "id": t["id"], "ref": t["key"], "title": t["summary"],
                     "project_key": t["project_key"], "epic_key": t["epic_key"], "url": a["url"],
                     "waiting_on": t["waiting_on"], "waiting_since": task_waiting_since(t, row["items"]),
                     "reasons": reasons, **{k: v for k, v in a.items() if k != "url"}, "context": t["description"],
                     "items": None})
    # One decision read for the whole list: a task or epic ask whose decision was answered here (or moved on)
    # leaves the list at once, before the connector closes its task; a reply code with no decision row keeps
    # listing. Each row shown carries its decision view (`decision`, None without one, _attach_decisions), so
    # the list needs no per-card read.
    known = await _decision_states(repo, [r["reply_code"] for r in rows])
    rows = [r for r in rows if known.get(r["reply_code"], {}).get("status", "open") == "open"]
    codes, of = {r["reply_code"] for r in rows if r["reply_code"] in known}, {r["task"]["key"]: r for r in open_tasks}
    kept = []
    for r in rows:
        if r["kind"] == "task" and review_ask(r):
            row = of[r["ref"]]
            a = ask_beside(row["task"], row["items"], r, row["derived"].flags, now, codes)
            if a is None or a["missing_question"]:
                continue
            r = r if a is r else {**r, **a}
        kept.append(r)
    rows = kept + release_rows(open_tasks, await not_live.waiting(repo, pid), {p["key"]: p["name"] for p in projects})
    kinds = ("epic", "task", "release")
    # The answer-kind groups keep their order; only the date inside each group flips for sort=desc.
    sign = -1 if sort == "desc" else 1
    rows.sort(key=lambda r: (ASK_ORDER.index(r["ask_kind"]), bool(r.get("optional")), sign * r["waiting_since"], kinds.index(r["kind"]),
                             r["id"]))
    return rows, known, {r["task"]["key"]: r for r in open_tasks}


async def needs_you(repo, *, now, project_key=None, sort: str = "asc") -> list[dict]:
    """Rows waiting on the human, each with its question (rules in docs/api.md), grouped by answer kind
    (ASK_ORDER), oldest first inside each group (`sort="desc"`: newest first). Epic rows only for an epic's own
    human wait."""
    rows, known, tasks = await _needs_you_rows(repo, now=now, project_key=project_key, sort=sort)
    await _attach_decisions(repo, rows, known)
    await _attach_proof(repo, [(r, tasks[r["ref"]]["task"]) for r in rows if r["kind"] == "task"])
    _attach_cards(rows, tasks, now)
    return rows


async def needs_you_page(repo, *, now, project_key=None, limit: int, offset: int = 0, sort: str = "asc") -> dict:
    """One page of the Needs-you list (same order and rules as needs_you): `rows`, `total` (every row) and
    `to_answer` (the rows that are not `later`, which is the sidebar count). The filter and sort apply before
    the page is cut, so paging stays correct; only the page's rows read their decision views."""
    rows, known, tasks = await _needs_you_rows(repo, now=now, project_key=project_key, sort=sort)
    page = rows[offset:offset + limit]
    await _attach_decisions(repo, page, known)
    await _attach_proof(repo, [(r, tasks[r["ref"]]["task"]) for r in page if r["kind"] == "task"])
    _attach_cards(page, tasks, now)
    return {"rows": page, "total": len(rows), "to_answer": sum(1 for r in rows if r["ask_kind"] != "later")}


async def stalled(repo, *, now, waiting_on=None, project_key=None) -> list[dict]:
    th = await thresholds(repo)
    rows = []

    def add(kind, id_, ref, title, w_on, since, extra):
        g = group_of(w_on)
        if waiting_on and g != waiting_on:
            return
        rows.append({"kind": kind, "id": id_, "ref": ref, "title": title, "waiting_on": w_on,
                     "waiting_group": g, "waiting_since": since,
                     "stalled_for_hours": round((now - since) / 3600, 1), **extra})

    canceled = set()
    # One tasks read for both passes: the epics' rows are those of load_epics.
    epics = await _epics(repo, project_key)
    tasks = await load_tasks(repo, project_id=await _project_id(repo, project_key))
    for row in _epic_rows(epics, tasks):
        e, items = row["epic"], row["items"]
        if e["manual_column"] == "canceled":
            canceled.add(e["id"])
        d = _derive(row, now)
        if epic_stalled(e, items, row["tasks"], d, now, th):
            add("epic", e["id"], e["key"], e["title"], d.state["waiting_on"],
                _waiting_since(e, items, row["tasks"]), {})
    # A task waiting on the human with nothing to answer (derive.task_asks) lists at once, marked `no_question`
    # ("waiting on you, no question"): it raises no "needs your input" label, so this is where it shows.
    # Backlog tasks (row_in_backlog) never list, like parked ones: the quiet board keeps them one click away.
    # `untouched` marks a task only an issue stands behind, not on the human: the screen folds those under one count
    # (loopboard#64), so quiet issues nobody started never bury stalled work.
    for row in tasks:
        t = row["task"]
        if row["parked"] or t["epic_id"] in canceled or row_in_backlog(row, now):
            continue
        stale = row["derived"].stale_wait
        if not stale and not task_stalled(t, row["items"], row["derived"], now, th):
            continue
        add("task", t["id"], t["key"], t["summary"], t["waiting_on"], task_activity(t, row["items"]),
            {"epic_key": t["epic_key"], **({"no_question": True} if stale else {}),
             **({"untouched": True} if untouched(row["items"]) and group_of(t["waiting_on"]) != "human" else {}),
             **_check_due(row["items"], now)})
    return sorted(rows, key=lambda r: (r["waiting_since"], r["kind"], r["id"]))


_OPEN_SQL = ", ".join(f"'{c}'" for c in OPEN_CATEGORIES)


async def unfiled(repo, *, now, project_key=None, state="open", fsince=None) -> list[dict]:
    """Unfiled items; `open` (the default) only those the Unfiled screen lists: an open effective
    category and not live. A merged PR keeps the stored category `review`, so without this a reader
    counting `status_category` takes merged-and-live history for open work. `all` adds the closed ones."""
    sql = ("select i.id, i.source, i.external_id, i.title, i.url, i.owner, i.waiting_on, "
           "i.last_activity_at, p.key as project_key, i.status_category, i.merged_at, i.live_at, "
           "i.named_key, i.closes, i.created_at "
           "from items i left join projects p on p.id = i.project_id "
           "where i.filing = 'unfiled' and i.status_category != 'canceled'")
    if state == "open":
        sql += f" and i.status_category in ({_OPEN_SQL}) and coalesce(i.live_at, 0) = 0"
    args: tuple = ()
    if project_key:
        sql += " and p.key = ?"
        args = (project_key,)
    rows = await repo.query(sql + " order by i.last_activity_at, i.id", args)
    # `category` folds a merged-and-live review item into done, as everywhere else. `format_missing`: an open
    # pull request that names no key and closes no issue (docs/design-filing-format.md).
    out = []
    for r in rows:
        cat = effective_category(r)
        fmt = ff.pr_gaps(r, since=fsince) if _open_pr(r, cat) else []
        out.append({**{k: v for k, v in r.items() if k not in ("named_key", "closes", "created_at")},
                    "waiting_on": None if untriaged(r) else r["waiting_on"], "category": cat, "format_missing": fmt})
    return out


def _open_pr(i, cat=None) -> bool:
    return kinds.is_(i, "change") and (cat or effective_category(i)) in OPEN_CATEGORIES and not i.get("live_at")


async def projects(repo) -> list[dict]:
    return await repo.query("select id, key, name, created_at from projects order by key")


def _link_entry(i, now, th, parked=False, fsince=None) -> dict:
    cat = effective_category(i)
    fmt = ff.pr_gaps(i, since=fsince) if _open_pr(i, cat) else []
    if cat == "backlog":
        cat = "todo"
    entry = {
        "id": i["id"], "ref": item_ref(i), "source": i["source"], "external_id": i["external_id"], **kinds.for_screen(i),
        "title": i["title"], "url": i["url"], "status_category": i["status_category"],
        "category": cat, "owner": i["owner"], "waiting_on": None if untriaged(i) else i["waiting_on"],
        "next_step": i["next_step"], "last_activity_at": i["last_activity_at"],
        "merged_at": i["merged_at"], "live_at": i["live_at"], "filing": i["filing"],
        "stalled": item_stalled(i, now, th, parked), "format_missing": fmt}
    if i.get("change_scope"):  # only when known (#46), so a link without one reads as before
        entry["change_scope"] = i["change_scope"]
    if i.get("merge_state") and _open_pr(i, cat):
        entry["merge_state"] = i["merge_state"]
    if _open_pr(i, cat) and not i.get("merged_at") and on_hold(i):
        entry["merge_state"] = "on_hold"
    return entry


def _events(rows):
    for ev in rows:
        ev["payload"] = json.loads(ev["payload"])
    return rows


async def epic_detail(repo, *, key, now, since=None, fsince=None):
    from . import questions
    sql = ("select e.*, p.key as project_key, exists (select 1 from question_messages where epic_id = e.id) as said "
           "from epics e join projects p on p.id = e.project_id where e.key = ?")
    e = await repo.first(sql, (key,))
    redirected = None
    if e is None and (new := await current_key(repo, key, "epic")) is not None:  # an old key of a moved epic
        e, redirected = await repo.first(sql, (new,)), key
    if e is None:
        return None
    th = await thresholds(repo)
    rows = await load_tasks(repo, epic_ids=[e["id"]], with_notes=True, with_line_at=True)
    epic_docs = await _attach_docs(repo, rows, epic_ids=[e["id"]])
    row = _epic_row(e, rows)
    d = _derive(row, now)
    dc = await decision_counts(repo)
    card = _card(e, row["items"], row["tasks"], d, now, th, dc, epic_docs.get(e["id"], []), fsince)
    card.update({k: e[k] for k in ("next_step", "home_url", "spec_url", "plan_url")})
    # what the page shows as Next step (#10; past a review action in flight, #57); next_step stays for agents
    card["next_up"] = epic_next(row["tasks"], skip_sent=True, now=now)
    # Since when it is stalled (#40): the time the stall pass stored, shown only while the epic reads as stalled.
    card["stalled_since"] = e["stalled_since"] if card["stalled"] else None
    # An agent's follow-up question on a merge he sent folds into that task's row (loopboard#57 part 2, design A).
    fold = folded_asks(row["tasks"])
    fold_card(card, row["tasks"], fold)
    tasks = []
    for t in row["tasks"]:
        if t["derived"].status == "canceled" or t["task"]["key"] in fold:
            continue
        v = _view(t, now, th, dc, since, fsince)
        if (quiet := _no_progress_since(t, v, d, now)) is not None:
            v["no_progress_since"] = quiet
        tasks.append(v)
    closed = [_view(t, now, th, dc, since, fsince) for t in row["tasks"] if t["derived"].closed_at_source]
    tsub = "select id from tasks where epic_id = ?"
    isub = f"select id from items where task_id in ({tsub})"
    relations = await repo.query(
        "select * from relations where (from_type='epic' and from_id=?) or (to_type='epic' and to_id=?) "
        f"or (from_type='task' and from_id in ({tsub})) or (to_type='task' and to_id in ({tsub})) "
        f"or (from_type='item' and from_id in ({isub})) or (to_type='item' and to_id in ({isub})) order by id",
        (e["id"],) * 6)
    events = await repo.query(
        "select * from events where (subject_type='epic' and subject_id=?) "
        f"or (subject_type='task' and subject_id in ({tsub})) "
        f"or (subject_type='item' and subject_id in ({isub})) order by at desc, id desc limit 50",
        (e["id"],) * 3)
    decisions = await decision_views(
        repo, f"(d.task_id is null and d.epic_id = ?) or d.task_id in ({tsub} and status != 'canceled')",
        (e["id"], e["id"]), order="d.status_at desc, d.id desc")
    # The runner's progress lines on the epic's tasks (#40): one select for the whole epic, never one per task.
    lines = await repo.query(
        "select p.id, p.item_id, p.ref, p.at, p.by, p.kind, p.text, i.source, i.external_id, i.record_kind from progress p "
        f"join items i on i.id = p.item_id where i.task_id in ({tsub}) order by p.at desc, p.id desc limit ?",
        (e["id"], EPIC_LINES))
    events = _events(events)
    activity = _epic_activity(_activity(events, decisions, lines), rows)
    last = next((r for r in activity if _says_where_it_stands(r, r.get("sync", False))), None)
    # The epic's own question, shown while it asks him in Needs you, and what he wrote about it (loopboard#130).
    ask = epic_ask({**e, "waiting_on": d.state["waiting_on"]}) if d.state["waiting_from"] in OWN_WAIT and (
        d.board_column not in ("done", "canceled") or _asks_past_closed(row)) else None
    if ask:
        ask = {k: v for k, v in ask.items() if k != "url"}
        await _attach_decisions(repo, [ask], await _decision_states(repo, [ask["reply_code"]]))
        if (ask["decision"] or {}).get("status", "open") != "open":
            ask = None
    said = await questions.thread(repo, "epic_id", e["id"], now) if e["said"] else []
    return {**({"ask": ask} if ask else {}), **({"question_messages": said} if said else {}), "epic": card, "docs": epic_docs.get(e["id"], []), "tasks": tasks,
            **({"closed_tasks": closed} if closed else {}), "relations": relations,
            "events": events, "decisions": decisions, "activity": redact(activity),
            "last": redact(last) if last else None,
            **({"redirected_from": redirected} if redirected else {})}


EPIC_LINES = 50


def _no_progress_since(row: dict, view: dict, epic: Derived, now: int) -> int | None:
    """When an open task of an open epic last made real progress, when that is longer ago than the status page's
    forgotten window (status.group: not his turn, not only waiting for the release); else None. A parked
    (Backlog), done or canceled epic marks none, as its work never stalls (#40)."""
    if epic.board_column not in OPEN_TASK or row["derived"].status not in OPEN_TASK:
        return None
    t, items = row["task"], row["items"]
    line = {"at": t["line_at"]} if t.get("line_at") else None
    if st.group(t, items, row["derived"], line, now, waits=bool(view.get("waits_on_you"))) != "forgotten":
        return None
    return st.last_real_progress(t, items, line)


def _epic_activity(activity: list[dict], rows: list[dict]) -> list[dict]:
    """The epic's activity rows with the key of the task each is about (`task_key`, None for the epic's own rows),
    the item an item's row or a runner's line is about (as the task page's rows carry it), and `sync: true` on the
    sync changes the task page folds (#40). Built from the loaded tasks and links: no D1 call."""
    items = {i["id"]: i for r in rows for i in r["items"]}
    keys = {r["task"]["id"]: r["task"]["key"] for r in rows}
    out = []
    for r in activity:
        sync = _sync_change(r, items)
        item = None
        if r["type"] == "progress":
            item = items.get(r["item_id"])
            r = {**r, "item": _item_context(item) if item
                 else {"source": r["source"], "title": None, "url": None, "external_id": r["external_id"], "kind": kinds.kind(r)}}
            r.pop("record_kind", None)
        elif r["type"] == "event" and r["subject_type"] == "item" and r["subject_id"] in items:
            item = items[r["subject_id"]]
            r = {**r, "item": _item_context(item)}
        if r["type"] == "decision":
            key = r.get("task_key")
        elif r["type"] == "event" and r["subject_type"] == "task":
            key = keys.get(r["subject_id"])
        else:
            key = keys.get(item["task_id"]) if item else None
        out.append({**r, "task_key": key, **({"sync": True} if sync else {})})
    return out


def text_source_item(t: dict, items: list[dict]) -> dict | None:
    """The item whose text a task follows: the item it was made from, or, for a task made from a pull request, its
    oldest linked issue with text when it has one (ingest.PR_TASK_OF_ISSUE); for work that says nothing itself, the
    one issue on the task (task_fill.compose)."""
    origin = next((i for i in items if i["id"] == t.get("origin_item_id")), None)
    if origin is None or kinds.is_(origin, "request"):
        return origin
    issues = sorted((i for i in items if kinds.is_(i, "request") and i["has_text"]),
                    key=lambda i: i["id"])
    if not kinds.is_(origin, "change") and (origin["has_text"] or len(issues) > 1):
        return origin
    return issues[0] if issues else origin


def stopped_following_source(t: dict, items: list[dict], events: list[dict]) -> dict | None:
    """A task whose text followed its source and no longer does (a person's edit or the rewrite tool): who stopped it
    (`edit` or `rewrite`), when, and the source item, so the page can say so next to its link. None while it follows,
    when it never did, or when it has no source item. Reads the task's events the page loads anyway."""
    origin = text_source_item(t, items)
    if t.get("text_from_source") or origin is None:
        return None
    flip = next((e for e in events if e["subject_type"] == "task" and e["kind"] == "task.updated"
                 and isinstance(e.get("payload"), dict) and _from_to(e["payload"].get("text_from_source"))), None)
    if flip is None or not flip["payload"]["text_from_source"]["from"] or flip["payload"]["text_from_source"]["to"]:
        return None
    by = "rewrite" if str(flip["payload"].get("via_script") or "").startswith("rewrite_text") else "edit"
    return {"by": by, "at": flip["at"], "item": _item_context(origin)}


def sent_back_reason(t: dict, reason: str, events: list[dict]) -> str | None:
    """Now after a note sent a task that waited for Confirm done back to its agent (GitHub issue #36): it reads In
    progress with no link deciding it, which derive words "Moved by hand", but no hand moved it. Only while the
    task's newest status change is that note's (runner_queue.reopen_stmts); a hand's move after it, the agent's next
    done or a link that decides it brings the usual line back. Reads the task's events the page loads anyway."""
    if reason != REASONS["manual"]:
        return None
    last = next((e for e in events if e["subject_type"] == "task" and e["kind"] == "task.status_changed"), None)
    p = last.get("payload") if last else None
    if not isinstance(p, dict) or p.get("reason") != rq.REOPEN_REASON or p.get("to") != t.get("status"):
        return None
    name = rq.waiting_agent(t)
    who = " ".join(w[:1].upper() + w[1:] for w in re.split(r"[\s_-]+", name) if w) if name else "its agent"
    return f"Sent back to {who} with your note"


async def task_detail(repo, *, key, now, activity_limit=10, activity_offset=0, since=None, fsince=None,
                      changes="default"):
    from . import questions
    rows = await load_tasks(repo, keys=[key], with_docs=True, with_pending=True)
    redirected = None
    if not rows and (new := await current_key(repo, key, "task")) is not None:  # an old key of a moved task
        rows, redirected = await load_tasks(repo, keys=[new], with_docs=True, with_pending=True), key
    if not rows:
        return None
    row = rows[0]
    th = await thresholds(repo)
    t = row["task"]
    dc = await decision_counts(repo)
    out = _view(row, now, th, dc, since, fsince)
    e = row_evidence(row, since)
    out.update({"docs": row["docs"], "epic_docs": row["epic_docs"], "work_kind": t["work_kind"],
                "evidence": e.as_dict() if e else None})
    out["merged_into"] = t["merged_into_key"]
    out["created_at"], out["updated_at"] = t["created_at"], t["updated_at"]
    out["done_confirmed_at"] = t["done_confirmed_at"]
    out.update({k: t[k] for k in ("question", "answer_how", "reply_code", "ask_kind", "not_before")})
    # An open question's own task opens on the work it is about (loopboard#108), while that is open.
    if t["work_key"] and row["derived"].status in OPEN_TASK:
        work = await load_tasks(repo, keys=[t["work_key"]], with_parked=False)
        if work and work[0]["derived"].status in OPEN_TASK:
            out["work_key"] = t["work_key"]
    out["epic_next_step"] = t["epic_next_step"]  # the hand-written line, kept for older readers and agents
    # The epic's next step as its page works it out (#10): the epic's tasks and items, on the task page only (the
    # epics select this replaces read the hand-written line, which now comes with the task row).
    out["epic_next_up"] = None
    if t["epic_id"]:
        epic_rows = await load_tasks(repo, epic_ids=[t["epic_id"]], with_parked=False, with_notes=True)
        up = {"next_up": epic_next(epic_rows, skip_sent=True, now=now), "progress": {"done": 0, "total": 0}}
        out["epic_next_up"] = fold_card(up, epic_rows, folded_asks(epic_rows))["next_up"]
    # The questions an agent asked after his Merge, Close or Send back (loopboard#57 part 2, design A): the task page
    # asks them in its Merge panel, each as its decision view (options, pick, context) with its own question task.
    ups = (out.get("pending") or {}).get("follow_ups", [])
    if ups:
        views = {v["reply_code"]: v for v in await decision_views(
            repo, "d.reply_code in (select value from json_each(?))", (json.dumps([f["code"] for f in ups]),))}
        out["follow_ups"] = [{**views[f["code"]], "ask_task": f["ask_task"]} for f in ups if f["code"] in views]
    out["ask"] = await _detail_ask(repo, row, now, (dc["asks"].get(t["id"]) if "decision_ask" in out else None))
    if out["ask"] and out["ask"].get("reply_code"):
        # The ask's own decision view (its context above the answer controls), as Needs you rows carry it.
        await _attach_decisions(repo, [out["ask"]], await _decision_states(repo, [out["ask"]["reply_code"]]))
    if out["ask"]:
        await _attach_proof(repo, [(out["ask"], t)])
    out["links"] = [_link_entry(i, now, th, row["parked"], fsince) for i in row["items"]]
    events = await repo.query(
        "select * from events where (subject_type='task' and subject_id=?) "
        "or (subject_type='item' and subject_id in (select id from items where task_id = ?)) "
        "order by at desc, id desc", (t["id"], t["id"]))
    events = _events(events)
    out["events"] = events[:50]
    if (note := stopped_following_source(t, row["items"], events)) is not None:  # only then: other reads stay as they were
        out["stopped_following_source"] = note
    if (why := sent_back_reason(t, out["reason"], events)) is not None:
        out["reason"] = why
    if t["said"]:  # what he answered or asked about its questions (loopboard#130)
        out["question_messages"] = await questions.thread(repo, "task_id", t["id"], now)
    views = await decision_views(repo, "d.task_id = ?", (t["id"],), order="d.status_at desc, d.id desc", with_seq=True)
    out["decisions"] = [{k: v for k, v in d.items() if k != "seq"} for d in views]
    if asks := open_asks(row["derived"], out["ask"], views):  # only then: other task reads stay as they were
        out["open_asks"] = asks
    # The runner's progress lines (Part A): one query, on the task page only.
    lines = await repo.query(
        "select p.id, p.item_id, p.ref, p.at, p.by, p.kind, p.text, i.source, i.external_id, i.record_kind from progress p "
        "join items i on i.id = p.item_id where i.task_id = ? order by p.at desc, p.id desc limit ?",
        (t["id"], PROGRESS_LIMIT))
    activity = _activity(events, out["decisions"], lines)
    # Sync changes fold by default; `changes=all` shows them, each marked `sync`, so the brief's Last can skip them.
    # Either way the response counts them.
    mine = {i["id"]: i for i in row["items"]}
    sync = [_sync_change(r, mine) for r in activity]
    full = activity
    out["sync_hidden"] = sum(sync)
    if changes == "all":
        activity = [{**r, "sync": True} if hide else r for r, hide in zip(activity, sync)]
    else:
        activity = [r for r, hide in zip(activity, sync) if not hide]
    out["activity_total"] = len(activity)
    page = activity[activity_offset:activity_offset + activity_limit]
    # Last comes from the whole history, so it is right when the first page holds none of the rows that count; it
    # shares the page's context call, so it costs no D1 call of its own.
    last = [r for r in [_last(full, sync)] if r is not None]
    shown = await _activity_context(repo, page + last, row["items"])
    out["activity"] = redact(shown[:len(page)])
    out["last"] = redact(shown[len(page)]) if last else None
    if redirected:
        out["redirected_from"] = redirected
    return out


def open_asks(derived, ask: dict | None, decisions: list[dict]) -> list[dict]:
    """Every decision of an open task still `open` for the owner, each as an ask with its decision view (and its
    `seq`), oldest asked first (loopboard#58): the task page answers all of them at once instead of one at a time.
    The task's own ask counts when it is a decision (an ask's mirror task); its other decisions are the ones linked
    to it (`decisions`, read with seq). Empty for a closed task, as the page's `ask` is."""
    if derived.status not in OPEN_TASK:
        return []
    out: dict[str, dict] = {}
    if ask and ask.get("decision") and ask["decision"]["status"] == "open":
        out[ask["reply_code"]] = ask  # the page's own ask, as it shows it
    for v in decisions:
        if v["status"] == "open" and v["reply_code"] not in out:
            o = v.get("optional")
            out[v["reply_code"]] = {**_ask("later" if o else "decide", v["question"], v["answer_how"], v["reply_code"], auto=False),
                                    **({"optional": True} if o else {}), "decision": v}
    out = {k: {kk: vv for kk, vv in a.items() if kk != "url"} for k, a in out.items()}
    return sorted(out.values(), key=lambda a: (a["decision"].get("asked_at") or 0, _code_order(a["reply_code"])))


def _code_order(code: str) -> tuple:
    """`D-13` sorts after `D-2`: by the number at the end, then the text."""
    m = re.search(r"(\d+)$", code or "")
    return (int(m.group(1)) if m else 0, code or "")


async def _detail_ask(repo, row, now, asked=None):
    """The task's own Needs you ask as its row shows it; else the open decision it waits on the owner for
    (`asked`, decision_counts' `asks` entry, GitHub issue #35); a task whose only ask is its merged-not-live
    work gets its project's Release ask; None when nothing waits on the human."""
    t, d = row["task"], row["derived"]
    if d.status not in OPEN_TASK:
        return None
    a = ask_beside(t, row["items"], resolve_ask(t, row["items"], d.flags, now), d.flags, now) if _task_reasons(t, d) else None
    if (a is None or a["missing_question"]) and asked:
        a = _ask("decide", asked["question"], asked["_answer_how"], asked["reply_code"], auto=False)
    elif (a is None or a["missing_question"]) and (on := _input_ask(d)):
        i = next(x for x in d.asks if x["kind"] == "input")
        choices = next((x["ask_options"] for x in row["items"] if (x["source"], x["external_id"]) == (i["source"], i["ref"])), None)
        a = {**on, **({"choices": json.loads(choices)} if choices else {})}
    if a is None and (merged := _merged_links(row["items"])):  # the project whose repo is released, not the task's (#119)
        p = await repo.first("select key, name from projects where id = ?", (merged[0]["release_project_id"] or t["project_id"],))
        a = release_ask(p["name"], p["key"])
    # The link goes with an ask that has no code and no form to answer it with: an issue assigned to him.
    return a and {k: v for k, v in a.items() if k != "url" or (v and a["auto"] and (a["answer_how"] or "").startswith(ASSIGNED))}


async def task_card(repo, *, key, now, since=None, fsince=None):
    """The task as the boards show it (task_view), or None."""
    rows = await load_tasks(repo, keys=[key], with_docs=True)
    return _view(rows[0], now, await thresholds(repo), await decision_counts(repo), since, fsince) if rows else None


async def tasks_board(repo, *, project_key, now, since=None, fsince=None):
    """One project's tasks in swimlanes: its shown epics in board order, then No epic."""
    p = await repo.first("select id from projects where key = ?", (project_key,))
    if p is None:
        return None
    th = await thresholds(repo)
    dc = await decision_counts(repo)
    order = [c for c, _ in COLUMNS]
    epic_rows = []
    for row in await load_epics(repo, project_key=project_key):
        d = _derive(row, now)
        if d.hidden or d.board_column not in order:
            continue
        epic_rows.append((order.index(d.board_column), row["epic"]["id"], row, d))
    epic_rows.sort(key=lambda x: (x[0], x[1]))
    lanes: list[dict] = []
    lane_of: dict[int | None, dict] = {}
    for _, eid, row, d in epic_rows:
        e = row["epic"]
        lane_of[eid] = {"epic": {"key": e["key"], "title": e["title"],
                                 "progress": {"done": d.done, "total": d.total}},
                        "tasks": {c: [] for c in TASK_COLUMNS}}
        lanes.append(lane_of[eid])
    lane_of[None] = {"epic": None, "tasks": {c: [] for c in TASK_COLUMNS}}
    lanes.append(lane_of[None])
    rows = await load_tasks(repo, project_id=p["id"], with_docs=True, with_notes=True)
    # A follow-up question folds into its merge task's card within the same epic (loopboard#57 part 2), as on the
    # epic page: the lane's progress leaves it out.
    by_epic: dict = {}
    for row in rows:
        by_epic.setdefault(row["task"]["epic_id"], []).append(row)
    fold = own_cards(rows) | {k: v for eid, rs in by_epic.items() if eid is not None for k, v in folded_asks(rs).items()}
    for row in rows:
        t = row["task"]
        if t["key"] in fold and (lane := lane_of.get(t["epic_id"])) is not None and lane["epic"]:
            lane["epic"]["progress"] = fold_card({"progress": lane["epic"]["progress"]}, [row], {t["key"]: ""})["progress"]
    for row in rows:
        t, d = row["task"], row["derived"]
        lane = lane_of.get(t["epic_id"])
        if lane is None or d.status not in TASK_COLUMNS or t["key"] in fold:
            continue
        if d.status == "done" and now - task_activity(t, row["items"]) > DONE_HIDE_SECONDS:
            continue
        lane["tasks"][d.status].append(_view(row, now, th, dc, since, fsince))
    return {"project": project_key, "columns": list(TASK_COLUMNS), "lanes": lanes}


# --- Project status page (docs/design-task-page-f.md, Part B) ---

async def project_status(repo, *, project_key, now) -> dict | None:
    """What a project's status page shows: what waits on the owner, the week's update, forgotten work per epic and
    the rest, over the project's open tasks (derive.OPEN_STATUSES). Mirror tasks of decisions and
    tasks of canceled epics are left out; tasks of parked (Backlog) epics are only counted, except one that waits
    on the owner, which lists as the Inbox lists it. None for an unknown project. Seven queries whatever the size:
    the project, what of its repos is not live (not_live.view), its open tasks and their links, its epics, each task's newest progress line, and the mirrors."""
    p = await repo.first("select id, key, name from projects where key = ?", (project_key,))
    if p is None:
        return None
    rows = [r for r in await load_tasks(repo, project_id=p["id"], open_only=True, with_parked=False)
            if r["derived"].status in OPEN_TASK]
    # The project's epics, with how many non-canceled tasks each holds: an epic none of whose tasks may be open
    # derives its column from that (no tasks: its manual column; only done ones: done).
    epics = await repo.query(
        "select e.*, (select count(*) from tasks t where t.epic_id = e.id and t.status != 'canceled') as task_n "
        "from epics e where e.project_id = ? order by e.id", (p["id"],))
    by_epic: dict[int, list] = {}
    for r in rows:
        if r["task"]["epic_id"] is not None:
            by_epic.setdefault(r["task"]["epic_id"], []).append(r["derived"])
    canceled, parked = set(), set()
    for e in epics:
        if e["manual_column"] == "canceled":
            canceled.add(e["id"])
            continue
        open_ = by_epic.get(e["id"])
        if open_ or not e["task_n"]:
            if derive_epic(e, open_ or [], now).board_column == "backlog":
                parked.add(e["id"])
    lines = {r["task_id"]: r for r in await repo.query(
        "select task_id, at, by, text from (select i.task_id, p.at, p.by, p.text, "
        "row_number() over (partition by i.task_id order by p.at desc, p.id desc) as rn "
        "from progress p join items i on i.id = p.item_id join tasks t on t.id = i.task_id "
        "where t.project_id = ? and i.filing != 'ignored' and i.status_category != 'canceled' "
        # The owner's own lines (GitHub issue #9) are not progress on the work: the runner's lines only.
        "and p.by not like 'human:%') where rn = 1",
        (p["id"],))}
    mirrors = {r["id"] for r in await repo.query(
        f"select t.id from decisions d join tasks t on {MIRROR_TASK} where t.project_id = ?", (p["id"],))}
    titles = {e["id"]: {"key": e["key"], "title": e["title"]} for e in epics}
    srows, needs_you, stuck = [], [], []
    for r in rows:
        t, items, d = r["task"], r["items"], r["derived"]
        if t["id"] in mirrors or t["epic_id"] in canceled:
            continue
        waits = waits_on_you(t, items, d, now)
        if t["epic_id"] in parked and not waits:
            continue
        ln = lines.get(t["id"])
        g = st.group(t, items, d, ln, now, waits=waits)
        s = {"task": t, "items": items, "derived": d, "line": ln, "group": g,
             "last_at": st.last_real_progress(t, items, ln)}
        srows.append(s)
        epic = titles.get(t["epic_id"])
        if g == "you":
            a = resolve_ask(t, items, d.flags, now)
            text = a["question"] if not a["auto"] else f"{t['summary']}: {a['question']}"
            needs_you.append({"key": t["key"], "kind": "you", "text": text, "summary": t["summary"], "epic": epic,
                              "at": task_waiting_since(t, items), "button": "Review" if a["url"] else "Answer",
                              "url": a["url"]})
        elif st.nothing_running(items, d, g):
            stuck.append({"key": t["key"], "kind": "nothing_running", "text": t["summary"], "summary": t["summary"],
                          "epic": epic, "at": s["last_at"], "button": "Open", "url": None})
    needs_you.sort(key=lambda n: (n["at"], n["key"]))
    stuck.sort(key=lambda n: (n["at"], n["key"]))
    counts = {g: sum(1 for s in srows if s["group"] == g) for g in st.GROUPS}
    forgotten = st.forgotten_by_epic(srows, titles)
    update, more = st.update_lines(srows, now)
    released = (await not_live.view(repo, project_key=project_key, with_rows=False, projects=[p]))["projects"][0]
    return redact({
        "project": {"key": p["key"], "name": p["name"]}, "forget_days": st.FORGET_DAYS,
        "headline": st.headline(counts, forgotten),
        "needs": needs_you + stuck[:st.NOTHING_RUNNING_LIMIT],
        "update": update, "more_moved": more, "forgotten": forgotten,
        "not_started": [{"key": s["task"]["key"], "summary": s["task"]["summary"]} for s in srows
                        if s["group"] == "not_started"],
        "waiting": st.waiting_lines(srows, titles, now),
        "release": counts["release"], "parked_epics": len(parked),
        "not_live": {k: released[k] for k in ("waiting", "in_release", "open", "since")},
    })


# --- Evidence gaps (docs/design-lifecycle-evidence.md) ---

EVIDENCE_STAGES = ev.STAGES
FIXERS = ("agent", "human")


async def evidence(repo, *, now, since=None, project_key=None, stage=None, fixer=None) -> dict:
    """Open tasks that lack evidence at their stage: `rows` sorted by stage, then oldest `since` first, and
    `counts` per stage. Decision tasks, done and canceled tasks and tasks of canceled epics never list. The
    counts follow the project and fixer filters; `stage` narrows only the rows. `fixer` `human` = the task's
    owner is `human:<login>`, else `agent`."""
    pid = await _project_id(repo, project_key)
    rows = await load_tasks(repo, project_id=pid, open_only=True, with_docs=True)
    canceled = {e["id"] for e in await repo.query("select id from epics where manual_column = 'canceled'")}
    out = []
    for row in rows:
        t = row["task"]
        if t["epic_id"] in canceled:
            continue
        e = row_evidence(row, since)
        if e is None or not e.missing:
            continue
        who = "human" if _human(t["owner"]) else "agent"
        if fixer and who != fixer:
            continue
        out.append({"key": t["key"], "summary": t["summary"], "project_key": t["project_key"],
                    "epic_key": t["epic_key"], "stage": e.stage, "owner": t["owner"], "waiting_on": t["waiting_on"],
                    "missing": e.missing, "labels": [ev.LABELS[m] for m in e.missing],
                    "since": task_waiting_since(t, row["items"]), "_id": t["id"]})
    out.sort(key=lambda r: (EVIDENCE_STAGES.index(r["stage"]), r["since"], r["_id"]))
    counts = {s: sum(1 for r in out if r["stage"] == s) for s in EVIDENCE_STAGES}
    if stage:
        out = [r for r in out if r["stage"] == stage]
    return {"counts": counts, "rows": [{k: v for k, v in r.items() if k != "_id"} for r in out]}


# --- Filing format gaps (docs/design-filing-format.md) ---

FORMAT_KINDS = ("task", "epic", "pr")


def _format_row(kind, *, ref, title, project_key, epic_key, owner, gaps, row, created_at, url=None,
                task_key=None) -> dict:
    missing, notes = ff.split(gaps)
    return {"kind": kind, "ref": ref, "title": title, "project_key": project_key, "epic_key": epic_key,
            "task_key": task_key, "owner": owner, "url": url, "missing": missing,
            "labels": [ff.label(m, row) for m in missing],
            "notes": notes, "note_labels": [ff.label(m, row) for m in notes], "created_at": created_at}


async def format_gaps(repo, *, now, fsince=None, project_key=None, kind=None, notes=False) -> dict:
    """Open tasks, open epics and open pull requests that miss part of the filing template: `rows`, newest
    first inside each kind (tasks, epics, pull requests), and `counts` per kind. Decision tasks, done and
    canceled work and tasks of canceled epics never list; `kind` narrows only the rows. Flags only.
    A row also carries its `notes` for agents (writing style, owner, unsure type). `notes` true adds the rows that have
    nothing else; the counts never include those, `note_counts` says how many rows of each kind have a note."""
    pid = await _project_id(repo, project_key)
    epics = await _epics(repo, project_key)
    canceled = {e["id"] for e in epics if e["manual_column"] == "canceled"}
    rows: list[dict] = []
    for row in await load_tasks(repo, project_id=pid, open_only=True, with_parked=False):
        t = row["task"]
        if t["epic_id"] in canceled:
            continue
        gaps = row_format(row, fsince)
        if gaps:
            rows.append(_format_row("task", ref=t["key"], title=t["summary"], project_key=t["project_key"],
                                    epic_key=t["epic_key"], owner=t["owner"], gaps=gaps, row=t,
                                    created_at=t["created_at"]))
    live = []
    for row in _epic_rows(epics, await load_tasks(repo, project_id=pid, with_epic=True, with_parked=False)
                          if epics else []):
        d = _derive(row, now)
        if not (d.hidden or d.board_column in ("done", "canceled") or row["epic"]["manual_column"] == "canceled"):
            live.append(row["epic"])
    docs = await _epic_doc_links(repo, [e["id"] for e in live])
    for e in live:
        gaps = ff.epic_gaps(e, docs[e["id"]], since=fsince)
        if gaps:
            rows.append(_format_row("epic", ref=e["key"], title=e["title"], project_key=e["project_key"],
                                    epic_key=e["key"], owner=e["owner"], gaps=gaps, row=e,
                                    created_at=e["created_at"]))
    sql = ("select i.*, p.key as project_key, t.key as task_key, e.key as epic_key from items i "
           "left join projects p on p.id = i.project_id left join tasks t on t.id = i.task_id "
           "left join epics e on e.id = i.epic_id "
           f"where {kinds.sql_is('i', 'change')} and i.filing != 'ignored' and i.status_category in ({_OPEN_SQL}) "
           "and coalesce(i.live_at, 0) = 0")
    args: tuple = ()
    if project_key:
        sql += " and p.key = ?"
        args = (project_key,)
    for i in await repo.query(sql, args):
        gaps = ff.pr_gaps(i, since=fsince) if _open_pr(i) else []
        if gaps:
            rows.append(_format_row("pr", ref=i["external_id"], title=i["title"], project_key=i["project_key"],
                                    epic_key=i["epic_key"], owner=i["owner"], gaps=gaps, row=i,
                                    created_at=i["created_at"], url=i["url"], task_key=i["task_key"]))
    rows.sort(key=lambda r: (FORMAT_KINDS.index(r["kind"]), -(r["created_at"] or 0), r["ref"]))
    counts, note_counts = ({k: sum(1 for r in rows if r["kind"] == k and r[f]) for k in FORMAT_KINDS} for f in ("missing", "notes"))
    rows = [r for r in rows if (notes or r["missing"]) and kind in (None, r["kind"])]
    return {"counts": counts, "note_counts": note_counts, "rows": rows}


STATUS_GROUPS = {"decided": ("answered", "done", "failed"), "unanswered": ("open", "expired", "dropped")}


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


async def decision_log(repo, *, project_key=None, task_key=None, status=None, q=None, before=None,
                       limit=50):
    """The decision log, newest first (by status_at): of one project, and of one task of it when
    `task_key` is given. `status` is `decided`, `unanswered` or one exact status. None for an unknown
    project or task."""
    where, args = [], []
    if project_key is not None:
        p = await repo.first("select id from projects where key = ?", (project_key,))
        if p is None:
            return None
        where.append("d.project_id = ?")
        args.append(p["id"])
    if task_key is not None:
        t = await repo.first("select id from tasks where key = ?", (task_key,))
        if t is None:
            return None
        where.append("d.task_id = ?")
        args.append(t["id"])
    if status is not None:
        wanted = STATUS_GROUPS.get(status, (status,))
        where.append(f"d.status in ({_qs(len(wanted))})")
        args += wanted
    if q:
        where.append("(d.question like ? escape '\\' or d.answer like ? escape '\\')")
        args += [_like(q), _like(q)]
    if before is not None:
        where.append("d.status_at < ?")
        args.append(before)
    return await decision_views(repo, " and ".join(where), args, order="d.status_at desc, d.id desc", limit=limit)


async def decision_mirror(repo, *, since, limit):
    """Rows changed after `since` (the change sequence), oldest change first, and the sequence of the
    last one (or `since` when none): the cursor."""
    rows = await repo.query(
        "select d.reply_code, d.status, d.status_at, t.key as task_key, coalesce(te.key, e.key) as epic_key, "
        "d.link_how, d.target, d.answer, d.answered_by, d.answered_via, d.outcome_evidence, d.updated_at, "
        # Where it was asked (loopboard#58): the Hermes router sends an Orca ask's answer to the asking chat or worker.
        "d.asked_kind, d.asked_name, d.asked_ref, d.seq "
        "from decisions d left join tasks t on t.id = d.task_id left join epics te on te.id = t.epic_id "
        "left join epics e on e.id = d.epic_id where d.seq > ? order by d.seq limit ?", (since, limit))
    cursor = rows[-1]["seq"] if rows else since
    return [{k: v for k, v in r.items() if k != "seq"} for r in rows], cursor


async def decisions_unsorted(repo, *, limit=200, offset=0):
    """Decisions with no project and no task, newest first: one page, and `total` over every such row."""
    where = "d.project_id is null and d.task_id is null"
    count = await repo.first(f"select count(*) as n from decisions d where {where}")
    rows = await decision_views(repo, where, order="d.created_at desc, d.id desc", limit=limit, offset=offset)
    total = count["n"]
    return {"decisions": rows, "total": total}
