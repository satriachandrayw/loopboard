"""The task made from an ask (its mirror task) follows its decision (docs/api.md, Decisions).

When a decision's status changes, its mirror task moves with it: answered (and on to picked up, done or
failed) closes it `done`, confirmed; moot, expired or dropped cancel it; a reopened decision reopens it to
`todo`. Each move writes one `task.status_changed` event whose `reason` names the decision and its outcome.

The mirror task is the task whose origin item is the decision's own ask item (same source and external
id) and that carries the decision's reply code; a task asked by hand with the same code is not one. Only an
open task closes and only a closed one reopens, so a task closed by hand stays closed, and the statements
are a no-op when there is nothing to move. They read the decision's stored status, so they go after the
statement that changes it, in the same batch.
"""
import json

from .decisions import REOPENABLE
from .moves import follow_stmts

DONE = ("answered", "picked_up", "done", "failed")
OPEN_TASK = ("todo", "in_progress", "review")

MIRROR = ("t.reply_code = d.reply_code and t.merged_into is null and t.origin_item_id = "
          "(select i.id from items i where i.source = d.source and i.external_id = d.external_id)")
_IN = lambda vals: ", ".join(f"'{v}'" for v in vals)  # noqa: E731  (constants only, never input)
TO = (f"case when d.status in ({_IN(DONE)}) then 'done' when d.status in ({_IN(REOPENABLE)}) then 'canceled' "
      "when d.status = 'open' then 'todo' end")
MOVES = (f"((d.status != 'open' and t.status in ({_IN(OPEN_TASK)})) "
         "or (d.status = 'open' and t.status in ('done', 'canceled')))")
REASON = "'Decision ' || d.reply_code || ' ' || case when d.status = 'open' then 'reopened' else d.status end"
MOVING = f"select t.id from decisions d join tasks t on {MIRROR} where d.reply_code = ? and {MOVES}"

# The epic of a decision's mirror task, for a select over `decisions d` (the ingest loads it with the decision).
MIRROR_EPIC = f"(select t.epic_id from tasks t where {MIRROR}) as mirror_epic_id"

# --- The mirror task takes the epic of the card its decision names (GitHub issue #44) ---
# Over `decisions d`: the epic of the card (task) the decision is linked to, or the epic it is linked to itself;
# the project of that card or epic; its key.
CARD_EPIC = ("(case when d.task_id is not null then (select k.epic_id from tasks k where k.id = d.task_id) "
             "else d.epic_id end)")
CARD_PROJECT = ("(case when d.task_id is not null then (select k.project_id from tasks k where k.id = d.task_id) "
                "when d.epic_id is not null then (select e.project_id from epics e where e.id = d.epic_id) end)")
CARD_KEY = ("coalesce((select k.key from tasks k where k.id = d.task_id), "
            "(select e.key from epics e where e.id = d.epic_id))")
# An epic set by hand: an epic change on the task that is not a rule's own (a `task.updated` with `epic_key`, or a
# move to another project, without `follows`), newer than the rules' last move and no older than the decision's last
# link to a card (its `decision.created`, or a `decision.linked` to another card or epic). The newest intent wins:
# a hand-set epic holds until the decision is linked to another card; then the task follows the new card.
_RULE_EVENT = "json_extract({a}.payload, '$.follows') is not null"
LINK_AT = ("(select max(x.at) from decision_events x where x.decision_id = d.id and (x.kind = 'decision.created' "
           "or (x.kind = 'decision.linked' and coalesce(json_extract(x.payload, '$.from.task'), '') "
           "!= coalesce(json_extract(x.payload, '$.to.task'), ''))))")
# The same test guards both rules (#44 epic, #54 project): a task placed by hand (its epic or its project) stays.
BY_HAND = ("exists (select 1 from events h where h.subject_type = 'task' and h.subject_id = t.id and "
           "(h.kind = 'task.moved' or (h.kind = 'task.updated' and json_extract(h.payload, '$.epic_key') is not null)) "
           f"and not {_RULE_EVENT.format(a='h')} and h.at >= coalesce({LINK_AT}, 0) "
           "and h.id > coalesce((select max(f.id) from events f "
           "where f.subject_type = 'task' and f.subject_id = t.id and f.kind in ('task.updated', 'task.moved') "
           f"and {_RULE_EVENT.format(a='f')}), 0))")
# An open mirror task whose epic differs from its card's, the card in the task's own project (a card elsewhere moves
# nothing), the card's epic not canceled, and no epic set by hand since the rule last moved it.
FOLLOWS = (f"t.status in ({_IN(OPEN_TASK)}) and coalesce({CARD_PROJECT}, t.project_id) = t.project_id "
           f"and {CARD_EPIC} is not t.epic_id "
           f"and coalesce((select e.manual_column from epics e where e.id = {CARD_EPIC}), '') != 'canceled' "
           f"and not {BY_HAND}")
# For a select over `decisions d`: the card's epic, and 1 when the decision's mirror task would move to it now.
FOLLOW_COLS = f"{CARD_EPIC} as card_epic_id, (select 1 from tasks t where {MIRROR} and {FOLLOWS}) as mirror_follows"
_FOLLOWING = (f"from decisions d join tasks t on {MIRROR} "
              f"where d.reply_code in (select value from json_each(?)) and {FOLLOWS}")
WHY = (f"case when {CARD_KEY} is null then 'its decision ' || d.reply_code || ' names no card' "
       f"else 'its decision ' || d.reply_code || ' names ' || {CARD_KEY} end")


# --- The mirror task is in the project of the card its decision names (GitHub issue #54) ---
# An open, unlabelled mirror task in another project than its decision's card, not placed by hand since the
# decision's last link to a card. A new ask's task is made in the card's project (ingest); this moves one made
# before the link, once, through loopboard.moves. Labels are per project, so a labelled task stays (as in a move).
MOVES_PROJECT = (f"t.status in ({_IN(OPEN_TASK)}) and {CARD_PROJECT} is not null and {CARD_PROJECT} != t.project_id "
                 "and not exists (select 1 from task_labels tl where tl.task_id = t.id) "
                 f"and not {BY_HAND}")
PROJECT_COLS = f"(select 1 from tasks t where {MIRROR} and {MOVES_PROJECT}) as mirror_moves_project"
_PICK = (f"select t.id as id, {CARD_PROJECT} as dst, {WHY} as why, d.reply_code as follows "
         f"from decisions d join tasks t on {MIRROR} where d.reply_code = ? and {MOVES_PROJECT}")


def project_stmts(codes, *, actor: str, via: str, now: int) -> list:
    """The statements that move each decision's open mirror task to its card's project, by itself (moves.follow_stmts):
    a no-op for a decision whose task is already there, has no card, or was placed by hand. Five statements per
    code, so callers pass only the codes that may move. They go after the statements that link the decisions and
    before epic_stmts, which then puts the task in its card's epic."""
    return [s for code in dict.fromkeys(codes) for s in follow_stmts(_PICK, (code,), actor=actor, via=via, now=now)]


def epic_stmts(codes, *, actor: str, via: str, now: int) -> list:
    """The statements that move the mirror tasks of these decisions to their card's epic: the event first (it reads
    the epic before the move), then the task's items, then the task. Set-based over the codes, so a sync adds three
    statements to its batch however many decisions it carries; a no-op when nothing differs. They read the stored
    link, so they go after every statement that links the decisions, in the same batch."""
    if not codes:
        return []
    arg = json.dumps(sorted(set(codes)))
    new_epic = f"(select {CARD_EPIC} from decisions d join tasks t on {MIRROR} where t.id = {{row}} " \
               "and d.reply_code in (select value from json_each(?)))"
    moving = f"(select t.id {_FOLLOWING})"
    return [
        ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
         "select ?, ?, ?, 'task', t.id, 'task.updated', json_object('epic_key', json_object("
         f"'from', (select key from epics where id = t.epic_id), 'to', (select key from epics where id = {CARD_EPIC})), "
         f"'why', {WHY}, 'follows', d.reply_code) {_FOLLOWING}",
         (now, actor, via, arg)),
        (f"update items set epic_id = {new_epic.format(row='items.task_id')}, "
         f"filing = case when {new_epic.format(row='items.task_id')} is null then 'standalone' else 'epic' end, "
         f"updated_at = ? where task_id in {moving} and filing in ('epic', 'standalone')",
         (arg, arg, now, arg)),
        (f"update tasks set epic_id = {new_epic.format(row='tasks.id')}, updated_at = ? "
         f"where id in {moving}",
         (arg, now, arg)),
    ]


# --- The mirror task says what its question says now (loopboard#121) ---
# The task keeps a copy of its question, how to answer it and its title (the ask item's), which the Inbox and the boards show. An
# open one takes the source's newest words, each of the three on its own, except one changed by hand: a `task.updated` with that
# field and without `follows`. The conditions are those of the index of migration 0043, so the look is short.
_TITLE = "(select nullif(substr(trim(i.title, ' ' || char(9, 10, 13)), 1, 300), '') from items i where i.id = t.origin_item_id)"
WORDS = {"question": "d.question", "answer_how": "d.answer_how", "summary": _TITLE}
EDITED = ("exists (select 1 from events h where h.subject_id = t.id and h.subject_type = 'task' and h.kind = 'task.updated' "
          "and json_extract(h.payload, '$.follows') is null and coalesce(json_extract(h.payload, '$.question'), "
          "json_extract(h.payload, '$.answer_how'), json_extract(h.payload, '$.summary')) is not null "
          "and json_extract(h.payload, '$.{field}') is not null)")
# `case` keeps the order: the events are read only for words that differ.
_BEHIND = {k: f"case when {new} is null or {new} is t.{k} then 0 else not {EDITED.format(field=k)} end" for k, new in WORDS.items()}
_ASKING = f"from decisions d join tasks t on {MIRROR} where d.status = 'open' and t.status in ({_IN(OPEN_TASK)})"
BEHIND = f"{_ASKING} and ({' or '.join(_BEHIND.values())})"


def words_stmts(codes, *, actor: str, via: str, now: int) -> list:
    """Bring the words of these decisions' open mirror tasks up to date: one event per task with what changed, then the task. No
    clock moves. Set-based like epic_stmts and a no-op when nothing differs; they go after what writes the decisions and items."""
    if not codes:
        return []
    behind = f"{BEHIND} and d.reply_code in (select value from json_each(?))"
    arg = json.dumps(sorted(set(codes)))
    payload = "json_object('why', 'its question ' || d.reply_code || ' was changed at its source', 'follows', d.reply_code)"
    for k, new in WORDS.items():
        payload = (f"json_patch({payload}, case when {_BEHIND[k]} then json_object('{k}', "
                   f"json_object('from', coalesce(t.{k}, ''), 'to', {new})) else '{{}}' end)")
    values = ", ".join(f"case when {_BEHIND[k]} then {new} else t.{k} end" for k, new in WORDS.items())
    return [
        ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
         f"select ?, ?, ?, 'task', t.id, 'task.updated', {payload} {behind}", (now, actor, via, arg)),
        (f"update tasks set ({', '.join(WORDS)}, updated_at) = (select {values}, ? {_ASKING} and t.id = tasks.id) "
         f"where id in (select t.id {behind})", (now, arg)),
    ]


async def settle(repo, *, now: int) -> int:
    """The cron's pass over every open question, for one whose source does not send it again."""
    codes = [r["reply_code"] for r in await repo.query(f"select d.reply_code {BEHIND}")]
    if codes:
        await repo.batch(words_stmts(codes, actor="cron", via="cron", now=now))
    return len(codes)


def along_stmts(task_id: int, *, old, new, actor: str, via: str, now: int, only=None) -> list:
    """The questions' own tasks go along when the task they are about changes epic (loopboard#108), closed ones too: those that sat
    in the same epic of the same project until now. One that sat elsewhere was placed there. For after the task's own update.
    `only`: the ids of the questions that came to the task, when not all of its."""
    if old == new:
        return []
    pick = (f"select t.id from decisions d join tasks t on {MIRROR} join tasks k on k.id = d.task_id "
            "where d.task_id = ? and t.id != k.id and k.epic_id is ? and t.project_id = k.project_id and t.epic_id is ?"
            + (" and d.id in (select value from json_each(?))" if only is not None else ""))
    args = (task_id, new, old, *([json.dumps(sorted(only))] if only is not None else []))
    return [
        ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
         "select ?, ?, ?, 'task', t.id, 'task.updated', json_object('epic_key', json_object('from', (select key from epics where id = ?), "
         "'to', (select key from epics where id = ?)), 'why', 'its question is about ' || (select key from tasks where id = ?), 'follows', t.reply_code) "
         f"from tasks t where t.id in ({pick})", (now, actor, via, old, new, task_id, *args)),
        ("update items set epic_id = ?, filing = ?, updated_at = ? where filing in ('epic', 'standalone') "
         f"and task_id in ({pick})", (new, "epic" if new else "standalone", now, *args)),
        (f"update tasks set epic_id = ?, updated_at = ? where id in ({pick})", (new, now, *args)),
    ]


def task_stmts(code: str, *, actor: str, via: str, now: int) -> list:
    """Event, then update: the event reads the task's status before it moves. Last, the answer moves the clock of the
    task the decision is about (loopboard#64)."""
    to = f"(select {TO} from decisions d where d.reply_code = ?)"
    return [
        ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
         f"select ?, ?, ?, 'task', t.id, 'task.status_changed', json_object('from', t.status, 'to', {TO}, "
         f"'reason', {REASON}, 'decision', d.reply_code) from decisions d join tasks t on {MIRROR} "
         f"where d.reply_code = ? and {MOVES}",
         (now, actor, via, code)),
        (f"update tasks set status = {to}, done_confirmed_at = case when {to} = 'done' then ? end, "
         f"last_activity_at = ?, updated_at = ? where id in ({MOVING})",
         (code, code, now, now, now, code)),
        ("update tasks set last_activity_at = max(last_activity_at, (select answered_at from decisions where reply_code = ?)) "
         "where id = (select task_id from decisions where reply_code = ? and answered_at is not null)", (code, code)),
    ]
