"""An issue's pending question cards as decisions on the issue's own task (loopboard#5; docs/api.md, Cards).

An agent asks the owner by putting a card with buttons on its issue. The connector sends every card still pending
there as `cards` on the issue's item, and each becomes a decision linked to the task the issue is filed to: no item and
no task of its own, so an issue stays one task. The list is live state: a stored card it no longer names was settled at
the source and closes here; an issue that closed closes its cards; a payload without `cards` (the read failed) changes
nothing. The owner answers at the source, or here when the card came with its `form` (card_answers.py); this file never sends
anything back.
"""
import json

from . import kinds
from .decisions import OPTION_MAX, OPTIONS_MAX
from .model import OPEN_CATEGORIES

CARD_PREFIX = "card:"  # a card decision's external_id: `card:<the card's id at the source>`
SETTLED = {"answered": "done", "gone": "moot"}

STORED_SQL = ("select id, reply_code, external_id, target, status, question, options, context, card, task_id, answered_via "
              "from decisions "
              "where source = ? and external_id like 'card:%' and target in (select value from json_each(?))")
SEQ = "(select coalesce(max(seq), 0) + 1 from decisions)"
EVENT = "insert into decision_events(decision_id, at, actor, via, kind, payload) "


def target_of(source: str, external_id: str) -> str:
    return f"{source}:{external_id}"


def reply_code(card_id: str) -> str:
    return f"pc:{card_id[:8]}"


def _fields(card) -> dict:
    options = [] if card.link_only else [b.label[:OPTION_MAX] for b in card.buttons or ()][:OPTIONS_MAX]
    return {"question": card.question, "options": json.dumps(options), "context": card.context,
            "card": json.dumps({"id": card.id, "kind": card.kind, "url": card.url, "link_only": bool(card.link_only),
                                "buttons": [b.model_dump() for b in card.buttons or ()],
                                **({"form": card.form.model_dump(exclude_none=True)} if card.form and not card.link_only else {})},
                               sort_keys=True)}


async def store(repo, items, *, source, stmts, out, actor, via, now) -> None:
    """Append the statements that bring the stored cards of `items` (those not older than their stored row) in line
    with what the source says. One select, only for a source that has cards and items that may have some."""
    if not kinds.source(source).cards_on_record:
        return
    last = {it.external_id: it for it in items if it.cards is not None or it.status_category not in OPEN_CATEGORIES}
    if not last:
        return
    stored: dict[str, dict[str, dict]] = {}
    for r in await repo.query(STORED_SQL, (source, json.dumps(sorted(target_of(source, e) for e in last)))):
        stored.setdefault(r["target"], {})[r["external_id"]] = r
    for ext, it in last.items():
        target = target_of(source, ext)
        have = stored.get(target, {})
        pending = {CARD_PREFIX + c.id: c for c in it.cards or ()} if it.status_category in OPEN_CATEGORIES else {}
        settled = {CARD_PREFIX + c.id: c for c in it.settled_cards or ()}
        for card_ext, card in pending.items():
            cur, new = have.get(card_ext), _fields(card)
            if cur is None:
                _create(card_ext, card, new, ext, target, source=source, stmts=stmts, actor=actor, via=via, now=now)
                out["cards_created"] += 1
                continue
            changes = {k: v for k, v in new.items() if v != cur[k]}
            if cur["status"] == "moot":
                changes.update(status="open", status_at=now, outcome_evidence=None)  # pending again at the source
            elif cur["status"] != "open":
                continue
            if changes:
                _update(cur, changes, "decision.updated", stmts=stmts, actor=actor, via=via, now=now)
        for card_ext, cur in have.items():
            # Answered here and still on its way counts as open too: what the source says about a settled card wins.
            sent = cur["status"] == "answered" and cur["answered_via"] == kinds.ON_BOARD
            if not (cur["status"] == "open" or sent) or card_ext in pending:
                continue
            s = settled.get(card_ext)
            answer = s.answer if s is not None else None
            changes = {"status": SETTLED["answered" if answer else "gone"], "status_at": now,
                       "outcome_evidence": "Answered at the source" if answer else
                       "Its issue closed" if it.status_category not in OPEN_CATEGORIES else "Closed at the source"}
            if answer:
                changes.update(answer=answer, answered_by=s.answered_by, answered_at=s.answered_at or now)
            elif sent:
                changes.update(answer=None, answered_by=None, answered_at=None, answered_via=None)
            _update(cur, changes, "decision.answered" if answer else "decision.updated",
                    stmts=stmts, actor=actor, via=via, now=now)
            out["cards_closed"] += 1


def _create(card_ext, card, new, ext, target, *, source, stmts, actor, via, now) -> None:
    """The decision, on the task and in the project its issue is filed to by the end of this batch. A code already
    taken (two ids that start alike) is left to its first card."""
    cols = {"reply_code": reply_code(card.id), **new, "answer_how": card.answer_how, "status": "open", "target": target,
            "link_how": "task", "source": source, "external_id": card_ext,
            "created_at": card.asked_at if card.asked_at is not None else now, "updated_at": now, "status_at": now}
    stmts += [
        (f"insert into decisions({', '.join(cols)}, task_id, project_id, seq) "
         f"select {', '.join('?' * len(cols))}, i.task_id, coalesce(t.project_id, i.project_id), {SEQ} "
         "from items i left join tasks t on t.id = i.task_id where i.source = ? and i.external_id = ? "
         "and not exists (select 1 from decisions d where d.reply_code = ?)",
         [*cols.values(), source, ext, cols["reply_code"]]),
        (EVENT + "select id, ?, ?, ?, 'decision.created', ? from decisions where reply_code = ? and changes() > 0",
         (now, actor, via, json.dumps({"status": "open", "link_how": "task", "target": target}, sort_keys=True),
          cols["reply_code"])),
    ]


def _update(cur, changes, kind, *, stmts, actor, via, now) -> None:
    sets = ", ".join(f"{k} = ?" for k in changes)
    payload = {"from": cur["status"], **{k: v for k, v in changes.items() if k != "card"}}
    stmts += [
        (f"update decisions set {sets}, updated_at = ?, seq = {SEQ} where id = ? and status = ?",
         [*changes.values(), now, cur["id"], cur["status"]]),
        (EVENT + "select ?, ?, ?, ?, ?, ? where changes() > 0",
         (cur["id"], now, actor, via, kind, json.dumps(payload, sort_keys=True))),
    ]
