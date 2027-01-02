"""Derived task status, epic column, flags and progress (D5-D8, tasks design)."""
import json
import re
from dataclasses import dataclass, field

from . import kinds
from .model import DONE_HIDE_SECONDS, OPEN_CATEGORIES


# A merged pull request that changes only these has nothing to release (GitHub issue #46): the ingest reads it live at
# its merge, so its task leaves Review like any other finished link.
NO_RELEASE = {"docs": "docs", "tests": "tests", "docs_tests": "docs and tests"}


def no_release_reason(items) -> str | None:
    """The reason a done task gives when its merged pull requests only changed docs or tests, else None."""
    prs = [i for i in items if i.get("merged_at")]
    scopes = [i.get("change_scope") for i in prs]
    if not prs or any(s not in NO_RELEASE for s in scopes):
        return None
    words = "pull request only changes" if len(prs) == 1 else "pull requests only change"
    what = NO_RELEASE[scopes[0]] if len(set(scopes)) == 1 else "docs and tests"
    return f"Done: its {words} {what}, so nothing waits for a release"


def effective_category(item: dict) -> str:
    cat = item["status_category"]
    if cat == "review" and item.get("merged_at") and item.get("live_at"):
        return "done"
    return cat


@dataclass
class Derived:
    board_column: str
    flags: list[str] = field(default_factory=list)
    review_owner: str | None = None
    done: int = 0
    total: int = 0
    has_code: bool = False
    hidden: bool = False
    needs_input: list[dict] = field(default_factory=list)  # the asks of its open tasks (task_asks), in task order
    # The stage and waiting-on the reads show (epic_state.epic_state); set by reads._derive, None elsewhere.
    state: dict | None = None


def _human(w) -> bool:
    return bool(w) and w.startswith("human:")


REASONS = {
    "canceled": "Canceled",
    "closed_at_source": "Its work was closed at the source.",
    "manual": "Moved by hand",
    "confirmed_over_links": "Confirmed done by a human",
    "awaiting_confirmation": "Done by an agent; waiting for a human to confirm",
    "in_progress": "In progress: a linked item is running",
    "waiting": "Waiting: nothing runs, and its work waits for a date or an event",
    "merged_not_live": "Review: a linked PR is merged but not live yet",
    "review": "Review: a linked item is in review",
    "done": "Done: every linked item is done",
    "blocked": "In progress: a linked item is blocked",
    "blocked_on_you": "In progress: a linked item waits on you",
    "todo": "Todo: linked items haven't started",
    "todo_rest": "Todo: some linked items are done, but the rest haven't started",
    "issue_open": "Review: its pull request is merged, but its issue is still open",
    "issues_open": "Review: its pull requests are merged, but its issue is still open",
    "work_issue_open": "Review: its work is finished, but its issue is still open",
}


@dataclass
class TaskDerived:
    status: str
    flags: list[str]
    reason: str
    linked: bool
    links_done: int
    links_total: int
    waiting_on: str | None = None  # the task's own waiting_on, for the epic's review owner
    # Canceled because every item it was made from was closed at the source without being done (an issue closed as not
    # planned): it no longer counts in its epic, whose page lists it apart (loopboard#66).
    closed_at_source: bool = False
    # Only questions to the owner stand behind it: done, it was answered, which is no started work (loopboard#69).
    only_asks: bool = False
    # What this open task asks the human (task_asks), behind its `blocked_needs_input` flag; and whether it
    # waits on the human with nothing to answer (a stale waiter, listed as "waiting on you, no question").
    asks: list[dict] = field(default_factory=list)
    stale_wait: bool = False
    # An open task that is only a question he may leave (only_optional): no work, so its epic counts without it.
    optional: bool = False


def only_optional(task: dict, items: list[dict]) -> bool:
    """The task is an open question its agent marked as optional, and nothing else (`optional`, reads.TASKS_SQL; loopboard#122):
    nobody has to act on it."""
    return bool(task.get("optional") and task.get("question")) and all(
        kinds.is_(i, "question") or effective_category(i) == "done" for i in live_links(items))


def live_links(items: list[dict]) -> list[dict]:
    """Linked items that count: not ignored and not canceled at the source."""
    return [i for i in items if i.get("filing") != "ignored" and i["status_category"] != "canceled"]


def untriaged(i: dict) -> bool:
    """An open request nobody sorted or took yet: only those are sent as `backlog`. Its
    `waiting_on` is the connector's triage default (who would sort it), never someone who took it (loopboard#64)."""
    return i.get("status_category") == "backlog" and kinds.is_(i, "request")


def untouched(items: list[dict]) -> bool:
    """Only requests stand behind the task: no run, card or pull request, finished or not (a closed question is no
    work), none that names the request either (`named_at`), and nobody is assigned. Triaged or not, nobody has started
    on it."""
    found = False
    for i in live_links(items):
        kind = kinds.kind(i)
        if kind == "question" and effective_category(i) == "done":
            continue
        if kind != "request" or i.get("owner") or i.get("named_at") or effective_category(i) == "done":
            return False
        found = True
    return found


def answered_state(i: dict) -> str:
    """How a record stood when he answered what the board asked about it: the same state is the same question."""
    return f"{i['status_category']}|{(i.get('next_step') or '').strip()}"


ANSWER_SETTLES = 24 * 3600  # a record that changes this long after his answer arrived, and still asks, asks anew


def past_answers(task: dict, items: list[dict]) -> list[dict]:
    """The records behind the task, each one he answered here (`answers`, reads.TASKS_SQL; loopboard#130) waiting on the agent that has his
    answer instead of on him. It asks him again when it stands another way, or changed after the agent acted."""
    told = {a["item"]: a for a in json.loads(task.get("answers") or "[]") if a["item"]}

    def out(i: dict) -> bool:
        a = told.get(i["id"])
        if a is None or a["seen"] != answered_state(i):
            return False
        until = a["acted"] or (a["sent"] + ANSWER_SETTLES if a["sent"] else None)
        return until is None or (i.get("updated_at") or 0) <= until
    return [{**i, "waiting_on": told[i["id"]]["waits"]} if out(i) else i for i in items] if told else items


def not_taken(task: dict, items: list[dict]) -> bool:
    """An open task that only untriaged issues stand behind and nobody took: it reads Not started, with no owner and
    no waiter. Taken: any other live link (a run, a card, a pull request, finished or not; a closed ask is no work), a
    question of its own, an owner it names itself, or a waiter other than the issue's triage default."""
    if task.get("status") == "canceled" or task.get("done_over_links_at") or task.get("question") \
            or json.loads(task.get("answers") or "[]"):  # he answered its question, so somebody has it now (loopboard#130)
        return False
    if not untouched(items):
        return False
    links = [i for i in live_links(items) if kinds.is_(i, "request")]
    if not all(untriaged(i) for i in links):
        return False
    return (task.get("owner") in {None, "", *(i["source"] for i in links)}  # a task made from a request is owned by its source
            and task.get("waiting_on") in {None, *(i.get("waiting_on") for i in links)})


def worked_by(task: dict, items: list[dict]) -> str | None:
    """Who an open task waits on while a run works on it: the run's own agent, when the stored waiter is another agent.
    A task made from a request keeps the agent that would have opened its card as its waiter, though the bot whose worker
    runs has the work now (loopboard#103). A task that waits on a person or a source goes on waiting on it. None: as stored."""
    if task.get("status") == "canceled" or not (task.get("waiting_on") or "").startswith("agent:"):
        return None
    runs = [i for i in live_links(items) if kinds.is_(i, "run") and i["status_category"] == "in_progress"
            and (i.get("waiting_on") or "").startswith("agent:")]
    return max(runs, key=lambda i: (i["last_activity_at"] or 0, i["id"]))["waiting_on"] if runs else None


# What an open pull request needs before it can be merged, as a page says it after its number.
MERGE_NEEDS = {"draft": "is still a draft", "conflict": "has a conflict with its base branch", "checks_failed": "has a failed check",
               "checks_running": "has checks still running", "changes_requested": "has changes requested in its review",
               "agent": "is with its agent", "on_hold": "is on hold. Nothing for you to do until its label is taken off."}
HOLD_LABELS = frozenset(("onhold", "hold"))  # without case, spaces, `-` and `_`


def on_hold(i: dict) -> bool:
    """A pull request put on hold: it carries the label. Taking the label off ends the hold, so no old answer is read for it."""
    return kinds.is_(i, "change") and '"' in (i.get("labels") or "") and any(
        re.sub(r"[\s_-]+", "", str(x)).lower() in HOLD_LABELS for x in json.loads(i["labels"]))


def held(items: list[dict]) -> bool:
    """Work on hold: it has open pull requests, and all of them are (loopboard#110)."""
    prs = [i for i in live_links(items) if _open_pr(i)]
    return bool(prs) and all(on_hold(i) for i in prs)


def merge_need(i: dict) -> str | None:
    """What this open pull request needs before anyone can merge it (MERGE_NEEDS), else None: it is ready, or nobody could
    read it (`merge_unread`). A question to the owner only when None (loopboard#105)."""
    if on_hold(i):
        return "on_hold"
    if effective_category(i) == "in_progress":
        return "draft"
    if i.get("merge_state") in MERGE_NEEDS:
        return i["merge_state"]
    w = i.get("waiting_on") or ""
    return "checks_running" if w == "source:CI" else "agent" if w.startswith("agent:") else None


def merge_unread(i: dict) -> bool:
    return merge_need(i) is None and i.get("merge_state") != "ready"


def waits_with_change(task: dict, items: list[dict]) -> str | None:
    """Who an open task waits on when only pull requests that cannot be merged yet made it wait on the owner: whoever the
    newest of them waits on. A task made from a pull request keeps the waiter it was made with (loopboard#105). None: as
    stored, also when he has a question on it or another open record names him."""
    if task.get("status") == "canceled" or not _human(task.get("waiting_on")) or task.get("question") or task.get("asked_elsewhere") \
            or task.get("card_ask"):
        return None
    links = [i for i in live_links(items) if effective_category(i) not in ("done", "canceled") and not _merged_not_live(i)]
    prs = [i for i in links if _open_pr(i)]
    hold = held(items)
    if not prs or any(merge_need(i) is None for i in prs) or any(_human(i.get("waiting_on")) and not (hold and _only_his(i)) for i in links if not _open_pr(i)):
        return None
    p = max(prs, key=lambda i: (i["last_activity_at"] or 0, i["id"]))
    if hold:
        return f"source:{p['source']}"
    return f"source:{p['source']}" if _human(p.get("waiting_on")) or not p.get("waiting_on") else p["waiting_on"]


def change_need(task: dict, items: list[dict]) -> str | None:
    """`PR #12 has a failed check`: what the pull request the task waits with needs; None when it waits on anything else."""
    w = task.get("waiting_on") or ""
    prs = [i for i in live_links(items) if _open_pr(i) and merge_need(i)
           and (i.get("waiting_on") == w or (_human(i.get("waiting_on")) or on_hold(i)) and w == f"source:{i['source']}")]
    if not w.startswith("source:") or not prs:
        return None
    p = max(prs, key=lambda i: (i["last_activity_at"] or 0, i["id"]))
    return f"PR {kinds.number(p)} {MERGE_NEEDS[merge_need(p)]}"


def link_at(i: dict) -> int:
    """When a link last moved: its own activity, or that of work that names it in its title (an open issue's `named_at`,
    reads.NAMED_AT_SQL, loopboard#68)."""
    return max(i["last_activity_at"] or 0, i.get("named_at") or 0)


def moved_at(task: dict, links: list[dict]) -> int:
    """When work on the task last moved: its own clock (`last_activity_at`: status changes, questions, answers, notes
    and the agent's replies; plain edits never move it, loopboard#64) or a link's. A task that only was created has no
    work of its own, so with links theirs count alone: filing an old issue does not make it fresh."""
    own, at = task["last_activity_at"], [link_at(i) for i in links]
    return max(at) if at and own == task.get("created_at") else max([own, *at])


def _issue_left_open(links: list[dict], cats: list[str]) -> str | None:
    """The reason when a task's work is in and the only links not done are requests still open: the issue just isn't
    closed. Its work is in when a pull request is merged (loopboard#46) or an item or card of agent work is finished
    (loopboard#132); a finished run alone is not, since its item may go on. Else None."""
    left = [i for i, c in zip(links, cats) if c != "done"]
    if not left or any(not kinds.is_(i, "request") for i in left):
        return None
    prs = [i for i in links if kinds.is_(i, "change")]
    if any(i.get("merged_at") for i in prs):
        return REASONS["issue_open" if len(prs) == 1 else "issues_open"]
    if any(c == "done" and kinds.is_(i, "work") and kinds.agent_work(i) for i, c in zip(links, cats)):
        return REASONS["work_issue_open"]
    return None


def _merged_not_live(i: dict) -> bool:
    return bool(i.get("merged_at")) and not i.get("live_at")


# The open statuses the board shows. A task's stored `status` is never `waiting` (model.TASK_STATUSES, the table's own
# check): that one is only worked out here (loopboard#134), so a rule about the stored status does not name it.
OPEN_STATUSES = ("todo", "in_progress", "waiting", "review")


def is_run(i: dict) -> bool:
    """An active run: in progress, waiting on its agent, and not idle at its prompt. An Orca item parked on a timer or
    another source (`waiting`: in progress, waiting on `source:orca`) is not a run, and neither is a card blocked on
    the owner. Nor is an Orca worker that ended its turn and waits for input (`beat_idle`, GitHub issue #26): it reads
    Not working with its last beat, so Quiet stays for a worker that is gone or silent mid-step."""
    return (i["status_category"] == "in_progress" and (i.get("waiting_on") or "").startswith("agent:")
            and not i.get("beat_idle"))


def link_waits(i: dict) -> bool:
    """An open link that waits on its source and whose connector reported the wait (booked or not). The links line
    says `waiting` for it rather than `running` (reads.link_state, status.link_words)."""
    return (bool(i.get("wait_known")) and (i.get("waiting_on") or "").startswith("source:")
            and effective_category(i) not in ("done", "canceled"))


def only_waits(task: dict, items: list[dict]) -> bool:
    """Started work that only waits for a date or an event (loopboard#134): nothing runs, a link waits and so does every other
    open piece of agent work, save a worker idle at its prompt. Never while a question to the owner about the task is
    open anywhere (`asked_elsewhere`, `card_ask`, reads.TASKS_SQL) or a link is blocked on his input: that is his turn."""
    links = [i for i in live_links(items) if effective_category(i) != "done"]
    if task.get("asked_elsewhere") or card_ask(task) or any(is_run(i) or _on_his_input(i) for i in links):
        return False
    return any(link_waits(i) for i in links) and all(link_waits(i) or i.get("beat_idle") for i in links if kinds.agent_work(i))


def _ask(task, kind, text, item=None) -> dict:
    return {"task_key": task.get("key"), "kind": kind, "text": text,
            "source": item and item.get("source"), "ref": item and item.get("external_id"),
            "url": item and item.get("url")}


def _open_pr(i: dict) -> bool:
    return kinds.is_(i, "change") and not i.get("merged_at") and effective_category(i) not in ("done", "canceled")


def _input_text(i: dict) -> str:
    if i.get("next_step"):
        return i["next_step"]
    if kinds.words(i).decided_as_card:
        return f"What should card {i.get('external_id')} do next?"
    return f"{i.get('source')} {i.get('external_id')} needs your input"


def _on_his_input(i: dict) -> bool:
    """A link blocked for the human's input and waiting on him (an Orca Needs-you item, a Kanban card)."""
    return i.get("blocked_reason") == "needs_input" and _human(i.get("waiting_on"))


ASSIGNED = "Open the "


def assigned_how(item: dict) -> str:
    what = kinds.words(item).item or f"issue in {kinds.named(item['source'])}"
    return f"{ASSIGNED}{what}, then finish it or give it back to an agent."


def card_ask(task: dict) -> dict | None:
    """The oldest question card pending on the task's issue (reads.TASKS_SQL, loopboard#5): {reply_code, question,
    answer_how, url, open}; None without one, or while a question about the same task is open elsewhere (one row, not
    two: the task page still shows both)."""
    raw = task.get("card_ask")
    c = json.loads(raw) if isinstance(raw, str) else raw
    if not c or c.get("optional") or task.get("asked_elsewhere") and not c.get("own"):
        return None
    return c


def card_answer_out(task: dict, item: dict) -> bool:
    """He answered a question card of the task here and the board has not heard from its issue since (loopboard#73):
    the issue's stored state is from before the answer, so it does not wait on him."""
    return kinds.of(item).cards_on_record and (item.get("updated_at") or 0) <= (task.get("card_answered_at") or -1)


def _asks_when_his(i: dict) -> bool:
    return kinds.of(i).asks_when_his and not i.get("asks_by_code")


def _only_his(i: dict) -> bool:
    """Work that is only assigned to him: it asks nothing in words of its own, so the board asks what happens next."""
    return kinds.agent_work(i) and _asks_when_his(i) and not (effective_category(i) == "blocked" and (i.get("next_step") or "").strip())


def assigned_issue(task: dict, items: list[dict]) -> dict | None:
    """The open record of work behind the task that waits on the human (loopboard#4), else None; None too while
    another question about the task is open. An approval is an ask of its own. Work he put on hold does not ask what
    happens next (loopboard#110)."""
    if task.get("asked_elsewhere"):
        return None
    hold = held(items)
    return next((i for i in live_links(items) if kinds.agent_work(i) and _asks_when_his(i)
                 and _human(i.get("waiting_on")) and effective_category(i) != "done"
                 and not card_answer_out(task, i) and not (hold and _only_his(i))), None)


def card_words(item: dict) -> tuple[str, str, str] | None:
    """What a source whose records are cards asks him about one: the question, how to answer it, and the code."""
    cid, state = item["external_id"], effective_category(item)
    if kinds.words(item).decided_as_card and state == "blocked":
        return f"What should card {cid} do next?", "Read the block reason on the card, then reply to your agent:", f"{cid}: <answer>"
    if kinds.words(item).decided_as_card and state == "review":
        return f"Approve card {cid}?", "Reply to your agent:", f"push {cid}"
    return None


def assigned_question(item: dict) -> str:
    if card := card_words(item):
        return card[0]
    if effective_category(item) == "blocked" and (said := (item.get("next_step") or "").strip()):
        return said  # what it asks, in its own words
    return f"{item['external_id']} is assigned to you. What happens next?"


def task_asks(task: dict, items: list[dict]) -> list[dict]:
    """What an open task asks the human, as the "needs your input" label lists it: its stored question
    (answered on the task), else a live item blocked on his input (an Orca Needs-you item, a Kanban card),
    else an open PR waiting on him. [] when nothing here is his to answer, even if the task waits on him."""
    links = live_links(items)
    human = _human(task.get("waiting_on"))
    needs = [i for i in links if effective_category(i) == "blocked" and _on_his_input(i)]
    # A question whose decision was answered here (or moved on) waits on the agent now, as in Needs you.
    asked = task.get("question") and task.get("reply_status", "open") in (None, "open")
    # One that waits for another task is not his to answer yet (loopboard#105).
    if asked and (human or needs) and not task.get("held_by") and not task.get("optional"):
        return [_ask(task, "question", task["question"])]
    if (c := card_ask(task)) is not None:
        return [{**_ask(task, "card", c["question"]), "source": c["source"], "url": c["url"]}]
    if needs:
        return [_ask(task, "input", _input_text(needs[0]), needs[0])]
    prs = [i for i in links if _open_pr(i) and merge_need(i) is None and (human or _human(i.get("waiting_on")))]
    if prs:
        prs.sort(key=lambda i: not _human(i.get("waiting_on")))
        return [_ask(task, "pr", f"PR {kinds.number(prs[0])} waiting for your review", prs[0])]
    if (mine := assigned_issue(task, items)) is not None:
        return [_ask(task, "assigned", assigned_question(mine), mine)]
    return []


def derive_task(task: dict, items: list[dict], merged_into_key: str | None = None) -> TaskDerived:
    """Displayed status of a task (spec "Lifecycle"), then what it asks the human (task_asks)."""
    d = _derive_task(task, items, merged_into_key)
    if d.status not in OPEN_STATUSES:
        return d
    d.asks, d.optional = task_asks(task, items), only_optional(task, items)
    if d.asks:
        at = d.flags.index("blocked") + 1 if "blocked" in d.flags else len(d.flags)
        d.flags.insert(at, "blocked_needs_input")
        # Blocked only because it waits on his input (issue #35): his turn, not stuck, so the label he reads says
        # it once ("needs you"), not "blocked" beside it. A link blocked on anything else keeps `blocked`.
        if "blocked" in d.flags and all(_on_his_input(i) for i in live_links(items)
                                        if effective_category(i) == "blocked"):
            d.flags.remove("blocked")
            if d.reason == REASONS["blocked"]:
                d.reason = REASONS["blocked_on_you"]
    else:
        d.stale_wait = (_human(task.get("waiting_on")) and not task.get("question") and not task.get("asked_elsewhere")
                        and "awaiting_confirmation" not in d.flags
                        and not any(card_answer_out(task, i) for i in live_links(items))
                        and not any(_merged_not_live(i) for i in live_links(items)))
        if d.status == "in_progress" and only_waits(task, items):
            d.status, d.reason = "waiting", REASONS["waiting"]
    return d


def _derive_task(task: dict, items: list[dict], merged_into_key: str | None = None) -> TaskDerived:
    """Displayed status of a task (spec "Lifecycle"): canceled wins; live links decide; else manual."""
    links = live_links(items)
    cats = [effective_category(i) for i in links]
    d = TaskDerived("todo", [], "", bool(links), sum(1 for c in cats if c == "done"), len(links),
                    task.get("waiting_on"), only_asks=bool(links) and all(kinds.is_(i, "question") for i in links))
    counted = [i for i in items if i.get("filing") != "ignored"]
    closed = bool(task.get("origin_item_id") and counted
                  and all(i["status_category"] == "canceled" for i in counted))
    if task["status"] == "canceled":
        d.status = "canceled"
        if merged_into_key:
            d.reason = f"Merged into {merged_into_key}"
        else:
            d.reason, d.closed_at_source = REASONS["closed_at_source" if closed else "canceled"], closed
        return d
    if links and task["status"] == "done" and task.get("done_over_links_at"):
        d.status, d.reason = "done", REASONS["confirmed_over_links"]  # a human closed it; links no longer decide
        return d
    if closed:  # so no live link either
        d.status, d.reason, d.closed_at_source = "canceled", REASONS["closed_at_source"], True
        return d
    if not links:
        if task["status"] == "done" and not task.get("done_confirmed_at"):
            d.status, d.flags, d.reason = "review", ["awaiting_confirmation"], REASONS["awaiting_confirmation"]
        else:
            d.status, d.reason = task["status"], REASONS["manual"]
        return d
    blocked = [i for i, c in zip(links, cats) if c == "blocked"]
    if blocked:
        d.flags.append("blocked")
    if any(_merged_not_live(i) for i in links):
        d.flags.append("merged_not_live")
    if "in_progress" in cats:
        d.status, d.reason = "in_progress", REASONS["in_progress"]
    elif "review" in cats:
        mnl = any(c == "review" and _merged_not_live(i) for i, c in zip(links, cats))
        d.status, d.reason = "review", REASONS["merged_not_live" if mnl else "review"]
    elif all(c == "done" for c in cats):
        d.status, d.reason = "done", no_release_reason(links) or REASONS["done"]
    elif blocked:
        d.status, d.reason = "in_progress", REASONS["blocked"]
    elif reason := _issue_left_open(links, cats):
        d.status, d.reason = "review", reason  # nothing new to ask: task_asks reads the links, not the status
    else:
        d.status, d.reason = "todo", REASONS["todo_rest" if "done" in cats else "todo"]
    return d


def derive_epic(epic: dict, tasks: list[TaskDerived], now: int) -> Derived:
    """The epic column over its derived tasks (spec "Epics on top of tasks")."""
    live = [t for t in tasks if t.status != "canceled" and not t.optional]
    stats = [t.status for t in live]
    d = Derived("todo", done=stats.count("done"), total=len(live))

    if epic["manual_column"] == "canceled":
        d.board_column = "canceled"
        d.hidden = True
        return d

    flags: list[str] = []
    for t in live:
        for f in t.flags:
            if f not in flags:
                flags.append(f)
    d.needs_input = [a for t in live for a in t.asks]

    confirmed = bool(epic.get("done_confirmed_at"))
    if "in_progress" in stats or "waiting" in stats:  # an epic has no Waiting column: it is under way
        col = "in_progress"
    elif "review" in stats:  # Review only when every open task is: one still to do, a question too, holds it back (#69)
        col = "in_progress" if "todo" in stats else "review"
    elif live and all(s == "done" for s in stats):
        col = "done"
    elif not live and confirmed:
        col = "done"
    elif epic["manual_column"] == "todo" and any(t.status == "done" and not t.only_asks for t in live):
        col = "in_progress"  # started, though nobody works on it now (#69); one parked in Backlog stays there
    else:
        col = epic["manual_column"]
    d.board_column = col

    nobody = not {"in_progress", "waiting", "review"} & set(stats)
    if col in ("todo", "in_progress") and nobody and epic.get("stage") in ("spec", "plan") and _human(epic.get("waiting_on")):
        flags.append("awaiting_approval")
    if col == "review":
        human = any(t.status == "review" and ("awaiting_confirmation" in t.flags or _human(t.waiting_on))
                    for t in live)
        d.review_owner = "human" if human else "agent"
    d.flags = flags
    d.hidden = bool(col == "done" and epic.get("done_at")
                    and now - epic["done_at"] > DONE_HIDE_SECONDS)
    return d


def open_items(items: list[dict]) -> list[dict]:
    return [i for i in items if i.get("filing") != "ignored"
            and effective_category(i) in OPEN_CATEGORIES]
