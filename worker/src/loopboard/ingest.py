"""Idempotent item upsert (D1, D11, D12, D13) and linking to tasks (tasks design).

Bounded D1 calls per request (Free plan allows ~50 queries per invocation):
stored rows, epics, projects, tasks by key, refs of open tasks and the task counters are loaded
with `in (...)` selects (99 ids per select), every insert/update/event goes into one batch, and
touched epics are recomputed with recompute_epics.

A new or unfiled item is linked, in this order, to the task its `task_key` names (a merged-away
task resolves to its survivor), to the open task of its project whose ref appears in its title as
a whole token, to the task or epic of the one own-project key anywhere in its title (F3), or to a
new task made under the epic its `epic_key` names. Unknown keys are counted, never an error.

A new or unfiled item that sends `claims` and matched no key, ref or title key joins the one task
its claimed items of other sources are all filed to (before the epic key). One that sends
`own_task` and a project, and matched none of those, gets its own standalone task carrying
`task_description` and `task_done_when`.

An Orca item and the one GitHub issue it claims share a task (#49), in any project and whichever arrives first
(#70): right after the `task_key` step, a new or unfiled item joins the issue's task, and a new or unfiled issue the
item's (`_linked_issue_task`). An item whose issue is not stored yet makes no task of its own for 45 minutes
(`_waits_for_issue`). Two tasks that already exist are left alone.

An item with a `question` (an ask) skips that linking: a new open one gets its own standalone task
carrying the question, a new closed one is filed `ignored`, and a known one is only upserted.

A `follow_up` item (a step an agent owes, GitHub issue #43) is placed by its source on every ingest, whatever its
filing: on the open task its `task_key` names, else the task of the first `about` item filed to an open task, else
the task of this request's `standing` item. A request with `still_open` is the source's full listing: its open
items outside that list and outside the request are closed (`done`), each with an `item.updated` event.
"""
import json
import re
from dataclasses import dataclass, field

from . import ask_tasks, closed_waits, empty_tasks, issue_links, kinds, new_ids, task_fill, twins
from . import cards as question_cards
from . import decisions as dec
from .derive import NO_RELEASE, effective_category, live_links
from .model import AUTO_DONE_WHEN, MERGE_DEPTH, OPEN_CATEGORIES, ItemAnswerIn, ItemIn, ValidationError, parse_ts
from .recompute import _qs, chunks, recompute_epics
from .redirects import rows_by_old_key
from .task_fill import ALONE, AT_DEFAULTS
from .title_keys import keys_of, other_work
from .writes import auto_task_stmts, source_task_text

PLAIN = ("title", "url", "status_category", "raw_status", "owner", "waiting_on",
         "blocked_reason", "next_step", "branch", "change_scope", "merge_state")
# The source state that moves an own task's waiter: its status (for GitHub issues the winning triage
# label), its assignee and its waiter. Anything else (title, activity time, a label that maps to the
# same status) leaves a waiter set on Loopboard alone.
WAITER_KEYS = ("status_category", "raw_status", "owner", "waiting_on")
STORED = PLAIN + ("last_activity_at", "merged_at", "live_at", "project_id", "epic_id", "filing", "task_id",
                  "closes", "labels", "named_key", "body", "done_means", "beat_at", "beat_note", "beat_idle",
                  "wait_known", "wait_until", "wait_event", "issue_ref", "ask_options",
                  "record_kind", "catch_all", "record", "release_project_id", "release_base", "release_opened_at", "release_state", "release_role", "release_pull")
# The source's own text (docs/design-source-text.md): stored on the item, never copied into its events.
TEXT_KEYS = ("body", "done_means")
# The run's heartbeat (docs/design-task-page-f.md § The heartbeat marker): stored on the item, never an event,
# so a beat that moves every sync adds nothing to the activity.
BEAT_KEYS = ("beat_at", "beat_note", "beat_idle")
# The scheduled wait (GitHub issue #7): live state on the item, never an event, like the beat.
WAIT_KEYS = ("wait_known", "wait_until", "wait_event")
# Where it is on its way to the live branch (GitHub issue #119): `merged_at` and `live_at` tell the activity what happened.
RELEASE_KEYS = ("release_project_id", "release_base", "release_opened_at", "release_state", "release_role", "release_pull")
QUIET_KEYS = BEAT_KEYS + WAIT_KEYS + RELEASE_KEYS + ("issue_ref", "record_kind", "catch_all", "record", "ask_options")  # the issue an Orca item claims (#49): never an event either
EVENT = "insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
MAX_FUTURE_SECONDS = 3600


@dataclass
class Sent:
    """One record from the gateway. It is the newest by the gateway's own count, so it is not compared by
    `last_activity_at`; it carries the full state, so what it leaves out is cleared, except the parts in `keep`, which
    its connector could not read (docs/contract.md, Record)."""
    kind: str
    stmts: list  # written in the same transaction, last
    place: dict | None = None  # the task its links lead to: {id, key, project_id, epic_id, project_key}
    catch_all: bool = False
    keep: frozenset = field(default_factory=frozenset)
    request: str | None = None  # the one request of today's source it was made for (issue_links.py)
    awaits: bool = False  # that request is not on the board yet
    choices: list | None = None  # of the question without a code it waits on
    record: str | None = None  # its source's own id, when the board knows it by another name (gateway.py, _name)

    def cleared(self, it) -> dict:
        """The item's columns whose empty value counts here; today's sources only ever add to them."""
        out = {"record_kind": self.kind, "catch_all": 1 if self.catch_all else None, "record": self.record}
        if "links" not in self.keep:
            out["issue_ref"] = self.request
        if "asked_here" not in self.keep:
            out["ask_options"] = json.dumps(self.choices, ensure_ascii=False) if self.choices else None
        times = lambda *names: {n: parse_ts(v) if (v := getattr(it, n)) else None for n in names}  # noqa: E731
        if "change" not in self.keep:
            out |= times("merged_at", "live_at")
        if "sign_of_life" not in self.keep:
            out |= {**times("beat_at"), "beat_note": it.beat_note, "beat_idle": 1 if it.beat_idle else None}
        if "text" not in self.keep:
            out["body"] = it.body
        if "done_when" not in self.keep:
            out["done_means"] = it.task_done_when
        return out


ITEM_ID = "(select id from items where source = ? and external_id = ?)"


async def _by_key(repo, sql: str, keys) -> dict:
    out = {}
    for part in chunks(sorted(keys)):
        for r in await repo.query(sql.format(_qs(len(part))), part):
            out[r["key"]] = r
    return out


RACES = ("UNIQUE constraint failed: items.source, items.external_id",
         "UNIQUE constraint failed: decisions.reply_code",
         "UNIQUE constraint failed: tasks.project_id, tasks.seq", "UNIQUE constraint failed: tasks.key")


def _lost_create_race(e: Exception) -> bool:
    """A concurrent ingest (or task create) took one of our item or task keys first. sqlite3 raises
    IntegrityError and D1 a JS exception, both with these messages."""
    return any(r in str(e) for r in RACES)


def _ref_pattern(ref: str):
    return re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(ref)}(?![A-Za-z0-9_-])")


TITLE_KEY = re.compile(r"(?<![A-Za-z0-9_-])([A-Z][A-Z0-9]{1,9}-E?\d{1,6})(?![A-Za-z0-9_-])")
EPIC_KEY = re.compile(r"[A-Z][A-Z0-9]{1,9}-E\d{1,6}")


def _title_key(it) -> str | None:
    """F3: the one task or epic key of the item's own project anywhere in its title (a repeat is one
    key; other projects' keys are ignored). None for asks, items without a project, and titles with
    zero or several such keys."""
    if it.question is not None or not it.project_key:
        return None
    keys = {k for k in TITLE_KEY.findall(it.title) if k.rsplit("-", 1)[0] == it.project_key}
    return keys.pop() if len(keys) == 1 else None


async def _tasks_by_key(repo, keys) -> dict:
    """Open tasks by key; a merged-away key maps to its survivor. Merges are followed for the whole
    set at once: one chunked `id in (...)` select per hop, at most MERGE_DEPTH hops."""
    cols = "select id, key, project_id, epic_id, status, merged_into from tasks"
    found = await _by_key(repo, cols + " where key in ({})", keys)
    # An old key of a moved task (key_redirects) names the task it moved to; looked up only on a miss.
    if missing := set(keys) - found.keys():
        found.update(await rows_by_old_key(repo, missing, "task",
                                           "s.id, s.key, s.project_id, s.epic_id, s.status, s.merged_into"))
    by_id = {t["id"]: t for t in found.values()}
    merged = lambda t: t["status"] == "canceled" and t["merged_into"]  # noqa: E731
    for _ in range(MERGE_DEPTH):
        want = {t["merged_into"] for t in list(by_id.values()) if merged(t)} - by_id.keys()
        if not want:
            break
        for part in chunks(sorted(want)):
            for r in await repo.query(cols + f" where id in ({_qs(len(part))})", part):
                by_id[r["id"]] = r
    out = {}
    for k, t in found.items():
        hops = 0
        while t is not None and merged(t) and hops < MERGE_DEPTH:
            t = by_id.get(t["merged_into"])
            hops += 1
        if t is not None and t["status"] != "canceled":
            out[k] = t
    return out


# Per project, its highest task seq (keys that moved away, key_redirects, still count, so a project never reuses one),
# then its open tasks with refs, oldest first. Each project's highest seq is one index read (#56): the last entry of
# tasks (project_id, seq) and of key_redirects_seq; a project with neither gives no row. The refs rows come from the
# partial index tasks_refs, which the `refs != '[]'` term names. `{q}`: one `?` per project id, used twice.
REFS_AND_SEQS_SQL = (
    "select 'seq' as kind, project_id, m, null as id, null as key, null as epic_id, null as refs from ("
    "select p.id as project_id, (select max(x) from (select max(seq) as x from tasks where project_id = p.id "
    "union all select max(seq) from key_redirects k where k.subject_type = 'task' and k.project_id = p.id)) as m "
    "from projects p where p.id in ({q})) where m is not null "
    "union all select 'ref', project_id, null, id, key, epic_id, refs from tasks "
    "where status != 'canceled' and refs != '[]' and project_id in ({q}) order by id")


async def _refs_and_seqs(repo, project_ids) -> tuple[dict[int, list], dict[int, int]]:
    """One select per 49 projects: per project (pattern, task) for each ref of its open tasks
    (oldest task first), and the highest task seq."""
    refs: dict[int, list] = {}
    seqs: dict[int, int] = {}
    for part in chunks(sorted(project_ids), 49):
        for r in await repo.query(REFS_AND_SEQS_SQL.format(q=_qs(len(part))), [*part, *part]):
            if r["kind"] == "seq":
                seqs[r["project_id"]] = r["m"] or 0
            else:
                for ref in json.loads(r["refs"]):
                    refs.setdefault(r["project_id"], []).append((_ref_pattern(ref), r))
    return refs, seqs


async def ingest_items(repo, *, source: str, items: list[ItemIn], actor: str, via: str, now: int,
                       still_open: list[str] | None = None, sent: "Sent | None" = None) -> dict:
    """Upsert items. The write batch is one transaction, so a lost create race rolls everything
    back; it is retried once, re-reading state, so the raced item goes through the update path.

    `sent` is for the gateway (gateway.py): what it knows about the one item beyond its fields (`Sent`)."""
    try:
        return await _ingest_once(repo, source=source, items=items, actor=actor, via=via, now=now,
                                  still_open=still_open, sent=sent)
    except Exception as e:
        if not _lost_create_race(e):
            raise
    return await _ingest_once(repo, source=source, items=items, actor=actor, via=via, now=now, still_open=still_open,
                              sent=sent)


async def _ingest_once(repo, *, source: str, items: list[ItemIn], actor: str, via: str, now: int,
                       still_open: list[str] | None = None, sent: "Sent | None" = None) -> dict:
    # Reject far-future timestamps up front: nothing is written for the request.
    for it in items:
        for name in ("last_activity_at", "merged_at", "live_at", "beat_at"):
            v = getattr(it, name)
            if v is not None and parse_ts(v) > now + MAX_FUTURE_SECONDS:
                raise ValidationError(f"{name} is more than 1 hour in the future (item {it.external_id})")
        for p in it.progress or ():
            if parse_ts(p.at) > now + MAX_FUTURE_SECONDS:
                raise ValidationError(f"progress at is more than 1 hour in the future (item {it.external_id})")
    # Resolve every referenced epic/project before any write. An unknown or canceled epic is not an
    # error (v1a.4): the item is ingested as if it had no epic_key and counted in unknown_epic.
    # F3 keys are looked up with the prefix keys, in the same selects (no extra D1 call).
    title_keys = {k for it in items if (k := _title_key(it))}
    epic_keys = {it.epic_key for it in items if it.epic_key} | {k for k in title_keys if EPIC_KEY.fullmatch(k)}
    project_keys = {it.project_key for it in items if it.project_key} | {it.release.project for it in items if it.release}
    found_epics = await _by_key(repo, "select id, project_id, key, manual_column from epics where key in ({})",
                                epic_keys)
    if missing := epic_keys - found_epics.keys():  # old keys of moved epics, only on a miss
        found_epics.update(await rows_by_old_key(repo, missing, "epic", "s.id, s.project_id, s.key, s.manual_column"))
    epics = {k: e for k, e in found_epics.items() if e["manual_column"] != "canceled"}
    projects = await _by_key(repo, "select id, key from projects where key in ({})", project_keys)
    for k in sorted(project_keys - projects.keys()):
        raise ValidationError(f"unknown project_key {k}")
    task_keys = {it.task_key for it in items if it.task_key} | {
        k for k in title_keys if not EPIC_KEY.fullmatch(k)}
    tasks = await _tasks_by_key(repo, task_keys) if task_keys else {}

    # What is stored under an id a record had before goes on under its id of now (#90), before anything reads it.
    touched: set[int] = set()
    taken_over = await new_ids.take_over(repo, items, source=source, touched=touched, actor=actor, via=via, now=now, gateway=sent is not None)
    # Current state per external_id; updated in memory as the batch is applied in order.
    state: dict[str, dict | None] = {}
    for part in chunks(sorted({it.external_id for it in items})):
        for r in await repo.query(
                f"select * from items where source = ? and external_id in ({_qs(len(part))})",
                [source, *part]):
            state[r["external_id"]] = r

    out = {"accepted": len(items), "created": 0, "updated": 0, "skipped_older": 0,
           "unknown_epic": sum(1 for it in items if it.epic_key and it.epic_key not in epics),
           "linked_task": 0, "auto_tasks": 0, "ask_tasks": 0,
           "unknown_task": sum(1 for it in items if it.task_key and it.task_key not in tasks),
           "title_key_links": 0,
           "decisions_created": 0, "decisions_updated": 0, "unknown_decision_task": 0,
           "decision_rejected": 0, "decision_fields_dropped": 0,
           "own_tasks": 0, "claims_filed": 0, "claims_elsewhere": 0, "decisions_linked": 0,
           "decision_link_refused": 0, "decisions_answered_on_item": 0, "follow_ups_placed": 0,
           "follow_ups_unplaced": 0, "closed_gone": 0, "cards_created": 0, "cards_closed": 0,
           "records_moved": taken_over}
    # The decisions' links are resolved before any item (#54): a new ask whose decision names a card in another
    # project gets its task made there. Same selects as before, only earlier.
    dctx = await _resolve_decisions(repo, items=items, projects=projects, out=out, sent=sent)
    homes = _ask_homes(items, dctx, projects)
    # Refs are matched within the item's project; load them once for every project in the batch.
    ref_projects = {p["id"] for p in projects.values()} | {e["project_id"] for e in epics.values()} | {
        r["project_id"] for r in state.values() if r["project_id"] and r["filing"] == "unfiled"} | {
        h[0] for h in homes.values()}
    refs, seqs = await _refs_and_seqs(repo, ref_projects) if ref_projects else ({}, {})
    epic_keys_by_id = {e["id"]: e["key"] for e in epics.values()}
    # Items claimed by an item of this request (`<source>:<external_id>`): one select, only when
    # some item sends claims, so plain payloads keep their D1 budget.
    # The items follow-ups are `about` ride in the same select (#43).
    claim_refs = {c for it in items for c in it.claims or ()} | {
        c for it in items if it.follow_up for c in it.about or ()}
    claimed = await _claimed(repo, claim_refs) if claim_refs else {}
    # The Orca items that link this request's new or unfiled issues (#49): one select, only when there are any.
    fresh = {it.external_id for it in items if (state.get(it.external_id) or {"filing": "unfiled"})["filing"] == "unfiled"} \
        if source == issue_links.SOURCE else set()
    issue_tasks = await issue_links.tasks_of_issues(repo, fresh) if fresh else {}
    standing_ext = next((it.external_id for it in items if it.standing), None)

    stmts: list = []
    made: dict[str, str] = {}  # external_id -> key of the task made for it in this request
    # external_ids that are new or whose source state (WAITER_KEYS) changed; one skipped as older
    # than the stored row is never in it
    moved: set[str] = set()
    guarded: list[int] = []  # indexes of conditional update statements in stmts
    current: list = []  # the items not older than their stored row: only these say which question cards are pending
    told: set[str] = set()  # external_ids whose text or task changed: what their tasks say may change with it
    texts: dict[str, dict] = {}  # external_id -> its source text, for items that sent text and were not older
    for it in items:
        ts = parse_ts(it.last_activity_at)
        stored = state.get(it.external_id)
        if sent is not None and stored is not None:
            ts = max(ts, stored["last_activity_at"])
        upto = ts if sent is None else 2**40  # the row may have moved since: these items are the newest anyway
        if stored is None and (it.closed_ask_without_project or it.question is not None and not it.project_key):
            continue  # the decision is the record: no item row, no task (upserted by _upsert_decisions)
        if stored is not None and stored["last_activity_at"] > ts:
            out["skipped_older"] += 1
            continue
        current.append(it)
        given = it.model_fields_set
        new = {k: getattr(it, k) for k in PLAIN if k in given}
        new["last_activity_at"] = ts
        if "closes" in given and it.closes is not None:
            new["closes"] = json.dumps(sorted(set(it.closes)))
        # The change type rules read the source's labels (docs/design-filing-format.md); a payload without
        # labels keeps the stored ones.
        # None at all is the same as none stored: a source that moves would else write a line of history on every record.
        if "labels" in given and it.labels is not None and (it.labels or stored is not None and stored["labels"] is not None):
            new["labels"] = json.dumps(list(dict.fromkeys(it.labels)))
        # The key the source named (the title prefix the connector split off): the format check reads it.
        if it.task_key or it.epic_key:
            new["named_key"] = it.task_key or it.epic_key
        for k in ("merged_at", "live_at"):
            if getattr(it, k) is not None:
                new[k] = parse_ts(getattr(it, k))
        if (r := it.release) is not None:
            new.update(release_project_id=projects[r.project]["id"], release_base=r.base, release_state=r.state, release_role=r.role,
                       release_opened_at=parse_ts(r.opened_at) if r.opened_at else None, release_pull=r.pull)
        if sent is not None:
            new |= sent.cleared(it)
        elif stored is not None and stored["record_kind"]:
            # Its source went back from the gateway to today's way: what the gateway said about it is over.
            new.update(record_kind=None, catch_all=None, record=None)
            stmts += new_ids.leave_stmts(source, [it.external_id])
        # A merged pull request that only changes docs or tests has nothing to release (#46): live at its merge.
        # An unknown scope (none sent, none stored) keeps today's rule.
        now_ = {k: new[k] if k in new else stored and stored[k]
                for k in ("change_scope", "merged_at", "live_at", "status_category")}
        if now_["change_scope"] in NO_RELEASE and now_["merged_at"] and not now_["live_at"] \
                and now_["status_category"] == "review":
            new["live_at"] = now_["merged_at"]
        # The source's text: a GitHub, Paperclip or Kanban `body`, an Orca item's description and done-means.
        body = it.body if it.body is not None else it.task_description
        if body is not None:
            new["body"] = body
        if it.task_done_when is not None:
            new["done_means"] = it.task_done_when
        # A newer beat replaces the stored one with its note; no beat, or an older one, keeps it (the run's last
        # beat stays after it ends, for the marker's `Not working` note).
        if it.beat_at is not None and sent is None:
            beat = parse_ts(it.beat_at)
            if stored is None or stored["beat_at"] is None or beat > stored["beat_at"]:
                new.update(beat_at=beat, beat_note=it.beat_note)
        # Idle at its prompt (#26) is live state, not a beat: each payload says it afresh, even with a beat no newer
        # than the stored one (an idle worker's last activity stands still), and one without it (working again, or
        # gone with no beat) clears it. Written only when set or stored, so other payloads never touch the column.
        if sent is None and (it.beat_idle or (stored is not None and stored.get("beat_idle"))):
            new["beat_idle"] = 1 if it.beat_idle else None
        # The scheduled wait (#7) is live state too: a payload with `wait` says it afresh (nothing booked is known
        # and empty), and one without it clears a stored one. Items that never carried one are never touched.
        if it.wait is not None:
            new.update(wait_known=1, wait_until=parse_ts(it.wait.until) if it.wait.until else None,
                       wait_event=it.wait.event)
        elif stored is not None and stored.get("wait_known") and (sent is None or "wait" not in sent.keep):
            new.update(wait_known=None, wait_until=None, wait_event=None)
        # The choices of the question without a code that an Orca item waits on (loopboard#108): live state too.
        choices = next((a.options for a in it.uncoded_asks or () if a.open and a.options), None) if kinds.source(source).one_request else None
        if sent is None and (choices or (stored is not None and stored.get("ask_options"))):
            new["ask_options"] = json.dumps(choices, ensure_ascii=False) if choices else None
        # The one issue an Orca item claims (#49) is live state too: a payload without it clears a stored one.
        if sent is None and kinds.source(source).one_request and ((issue := issue_links.claimed_issue(it, source)) or (stored and stored["issue_ref"])):
            new["issue_ref"] = issue
        text = {"source": source, "external_id": it.external_id, "record_kind": new.get("record_kind") or stored and stored.get("record_kind"), "url": it.url,
                **{k: new[k] if k in new else stored and stored[k] for k in TEXT_KEYS}}
        # Its text was there and is gone: a task that still follows it goes back to the defaults.
        text["text_gone"] = stored is not None and any(stored.get(k) for k in TEXT_KEYS) and not any(text[k] for k in TEXT_KEYS)
        if any(k in new for k in TEXT_KEYS):
            texts[it.external_id] = text
        # A tag or ref files only a new or unfiled item; an epic, standalone or ignored filing (set
        # by a human or Hermes) is never overwritten by one.
        # An ask's text often names another tracker's key: it is never linked by key, ref or tag.
        asked = it.question is not None
        # A follow-up is placed by its source below, whatever its filing (#43): never by key, ref or tag.
        follow = bool(it.follow_up) and not asked
        eligible = (stored is None or stored["filing"] == "unfiled") and not asked and not follow
        ask_task = asked and stored is None and it.status_category in OPEN_CATEGORIES
        keeps_project = stored is not None and stored["filing"] in ("epic", "standalone")
        if it.project_key and not keeps_project:
            new["project_id"] = projects[it.project_key]["id"]
        project_id = new.get("project_id", stored and stored["project_id"])
        task = tasks.get(it.task_key) if eligible else None
        if task is None and eligible and sent is not None:
            task = sent.place
        if task is None and eligible and it.project_key:
            task = _linked_issue_task(it, source=source, claimed=claimed, issue_tasks=issue_tasks)
        if task is None and eligible and project_id in refs:
            task = _by_ref(it, refs[project_id], change=kinds.source(source).kind == "change")
        key_epic = None
        if task is None and eligible and (title_key := _title_key(it)):
            task, key_epic = _by_title_key(title_key, tasks=tasks, epics=epics,
                                           project_id=projects[it.project_key]["id"], out=out)
        # Any claiming item joins (Part 2): a PR claims the card whose branch opened it.
        if task is None and key_epic is None and eligible and it.claims and it.project_key:
            task = _join(it, source=source, claimed=claimed, project_id=projects[it.project_key]["id"])
        epic = key_epic or (epics.get(it.epic_key) if eligible and task is None else None)
        own = eligible and bool(it.own_task) and task is None and epic is None and it.project_key \
            and not keeps_project and not _waits_for_issue(it, source=source, claimed=claimed, stored=stored, now=now, sent=sent)
        if follow:
            task = _follow_up_target(it, tasks=tasks, claimed=claimed, state=state, made=made,
                                     standing_ext=standing_ext) or (sent and sent.place)
            if task is None:
                out["follow_ups_unplaced"] += 1
            elif stored is None or stored["task_id"] != task["id"] or stored["filing"] in ("unfiled", "ignored"):
                out["follow_ups_placed"] += 1
        pre: list = []  # auto-task statements, before the item's own
        post: list = []  # statements after the item's (and its events)
        task_key = None
        if task is not None:
            task_key = task["key"]
            new.update(task_id=task["id"], project_id=task["project_id"], epic_id=task["epic_id"],
                       filing="epic" if task["epic_id"] else "standalone")
            if task["id"] is None:  # the standing task made in this request: its id is known only in the batch
                del new["task_id"]
                post = [("update items set task_id = (select id from tasks where key = ?) where source = ? "
                         "and external_id = ? and last_activity_at <= ?", (task_key, source, it.external_id, upto))]
            if not follow:
                out["linked_task"] += 1
        elif epic is not None or ask_task or own:
            if epic is not None:
                pid, epic_id, ask = epic["project_id"], epic["id"], None
                prefix = epic_keys_by_id[epic["id"]].rsplit("-E", 1)[0]
            elif own:
                pid, epic_id, ask, prefix = projects[it.project_key]["id"], None, None, it.project_key
            else:
                pid, epic_id, prefix = projects[it.project_key]["id"], None, it.project_key
                ask = {"question": it.question, "answer_how": it.answer_how, "reply_code": it.reply_code,
                       "ask_kind": "decide"}
                if it.external_id in homes:  # its decision names a card in another project: made there (#54)
                    pid, prefix, why = homes[it.external_id]
                    ask.update(why=why, project_key=prefix)
            seqs[pid] = seqs.get(pid, 0) + 1
            task_key = f"{prefix}-{seqs[pid]}"
            src = {**text, "title": it.title, "owner": it.owner, "waiting_on": it.waiting_on}
            pre = auto_task_stmts(src, project_id=pid, epic_id=epic_id, seq=seqs[pid], key=task_key,
                                  actor=actor, now=now, via=via, ask=ask,
                                  refs=None if ask else list(dict.fromkeys(it.task_refs or ())))
            new.update(project_id=pid, epic_id=epic_id, filing="epic" if epic_id else "standalone")
            post = [
                ("update items set task_id = (select id from tasks where key = ?) where source = ? "
                 "and external_id = ? and last_activity_at <= ?", (task_key, source, it.external_id, upto)),
                ("update tasks set origin_item_id = (select id from items where source = ? and external_id = ?) "
                 "where key = ? and origin_item_id is null", (source, it.external_id, task_key)),
            ]
            out["ask_tasks" if ask else "own_tasks" if epic is None else "auto_tasks"] += 1
            made[it.external_id] = task_key
        elif asked and stored is None:
            new["filing"] = "ignored"  # an ask already closed when first seen needs no task
        linked = task is not None or epic is not None or ask_task or own
        if stored is None or any(k in new and stored[k] != new[k] for k in WAITER_KEYS):
            moved.add(it.external_id)

        if stored is None:
            new.setdefault("filing", "unfiled")
            new["epic_id"] = new.get("epic_id")
            payload = {"source": source, "external_id": it.external_id,
                       **{k: v for k, v in new.items() if k not in TEXT_KEYS and k not in QUIET_KEYS},
                       **({"task_key": task_key} if task_key else {})}
            cols = ["source", "external_id", "created_at", "updated_at", *new]
            vals = [source, it.external_id, now, now, *new.values()]
            stmts += [
                *pre,
                (f"insert into items({', '.join(cols)}) values ({_qs(len(cols))})", vals),
                (EVENT + f"values(?, ?, ?, 'item', {ITEM_ID}, 'item.created', ?)",
                 (now, actor, via, source, it.external_id, json.dumps(payload))),
                *post,
            ]
            state[it.external_id] = {**{k: None for k in STORED}, **new}
            if any(new.get(k) for k in TEXT_KEYS):
                told.add(it.external_id)
            out["created"] += 1
            if new.get("epic_id"):
                touched.add(new["epic_id"])
            continue

        changed = {k: v for k, v in new.items() if stored[k] != v}
        if not changed:
            continue
        sets = ", ".join(f"{k} = ?" for k in changed)
        # Filing by tag, key or ref gets its own item.filed event; the other changes go in item.updated.
        filed = {k: changed[k] for k in ("filing", "epic_id", "project_id", "task_id") if k in changed} \
            if linked else {}
        if filed and task_key:
            filed["task_key"] = task_key
        stmts += pre
        # Each plain change as {"from": old, "to": new}, so a task's activity can say what changed.
        plain: dict = {k: {"from": stored[k], "to": v} for k, v in changed.items()
                       if k not in filed and k not in TEXT_KEYS and k not in QUIET_KEYS}
        if changed.keys() & set(TEXT_KEYS):
            plain["text_changed"] = True
        events = [(kind, payload) for kind, payload in (("item.updated", plain), ("item.filed", filed))
                  if payload]
        # Conditional on the stored timestamp not having advanced since we read it; the events
        # are only written when that update changed a row (changes() is per connection, so it
        # reflects the statement right above it in the same batch: the update, then the first
        # event insert, which inserted a row only if the update changed one).
        guarded.append(len(stmts))
        stmts.append(
            (f"update items set {sets}, updated_at = ? where source = ? and external_id = ? "
             "and last_activity_at <= ?",
             [*changed.values(), now, source, it.external_id, upto]))
        stmts += [
            (EVENT + f"select ?, ?, ?, 'item', id, '{kind}', ? from items "
             "where source = ? and external_id = ? and changes() > 0",
             (now, actor, via, json.dumps(payload), source, it.external_id))
            for kind, payload in events]
        stmts += post
        if follow and task is not None and stored["task_id"] not in (None, task["id"]):
            stmts += empty_tasks.cancel_stmts(stored["task_id"], to=task_key, item=stored, actor=actor, via=via, now=now)
        state[it.external_id] = {**stored, **changed}
        if changed.keys() & {*TEXT_KEYS, "task_id"} or "filing" in changed and any(state[it.external_id].get(k) for k in TEXT_KEYS):
            told.add(it.external_id)
        out["updated"] += 1
        for eid in (stored["epic_id"], changed.get("epic_id")):
            if eid:
                touched.add(eid)

    if still_open is not None:
        await _close_gone(repo, source=source, keep=set(still_open) | {it.external_id for it in items},
                          stmts=stmts, out=out, touched=touched, actor=actor, via=via, now=now)
    # Claims run on every ingest of a claiming item, changed or not (outside the gates above).
    if claimed:
        _file_claims(items, source=source, state=state, made=made, claimed=claimed, projects=projects, stmts=stmts,
                     out=out, touched=touched, actor=actor, via=via, now=now)
    _follow_waiting_on(items, source=source, moved=moved, stmts=stmts, actor=actor, via=via, now=now)
    _follow_source_text(texts, source=source, stmts=stmts, actor=actor, via=via, now=now)
    if sent is None:  # the gateway links questions by address (record_links.py)
        await _link_named_decisions(repo, items, source=source, state=state, made=made, projects=projects,
                                    stmts=stmts, out=out, touched=touched, actor=actor, via=via, now=now)
    # Outside the skipped_older gate above: a decision-only change with an unchanged
    # last_activity_at is applied. Its statements go at the end, so `guarded` indexes stay valid.
    await _upsert_decisions(repo, dctx, projects=projects, stmts=stmts, out=out, touched=touched, made=made,
                            source=source, actor=actor, via=via, now=now, strict=sent is not None)
    # After the items: a card's decision takes the task its issue is filed to by then.
    if sent is None:
        await question_cards.store(repo, current, source=source, stmts=stmts, out=out, actor=actor, via=via, now=now)
    # Also outside the gates: a line is stored on every ingest that sends it, once per (item, ref).
    _store_progress(items, source=source, stmts=stmts, now=now)
    if sent is not None:
        stmts += sent.stmts
    # Last: it reads the items, links and decisions as this request leaves them.
    if closed := {it.external_id for it in current if it.external_id in moved and it.status_category not in OPEN_CATEGORIES}:
        stmts += closed_waits.closed_stmts(closed, source=source, actor=actor, via=via, now=now)
    if stmts:
        changes = await repo.batch(stmts)
        for i in guarded:
            if i < len(changes) and changes[i] == 0:
                out["updated"] -= 1
                out["skipped_older"] += 1
    if told:
        await task_fill.run(repo, source=source, sent=told, actor=actor, via=via, now=now)
    await recompute_epics(repo, touched, actor=actor, via=via, now=now)
    # Which of these pieces of work have a task, however they got it: a connector cannot see one that a person filed,
    # and what it keeps back until then (an item's comments, #89) it may send from now on.
    # Always there, so a connector can ask with no items whether this Worker says it.
    out["on_task"] = sorted({it.external_id for it in items if it.own_task and _task_of(it.external_id, state=state, made=made)
                             and state[it.external_id]["filing"] != "ignored"})
    return out


def _by_ref(it, refs, *, change: bool) -> dict | None:
    """The oldest task a ref of which the title names. A pull request that names two of them, or one it only refers to ("after
    OPS-3"), is filed to none: it is suggested (loopboard#110)."""
    hits = [(pat, t) for pat, t in refs if pat.search(it.title)]
    if change:
        row = {"title": it.title, "named_key": it.task_key}
        hits = [(pat, t) for pat, t in hits if not any(pat.search(k) and other_work(row, k) for k in keys_of(row))]
        if len({t["id"] for _, t in hits}) > 1:
            return None
    return hits[0][1] if hits else None


def _follow_up_target(it, *, tasks, claimed, state, made, standing_ext) -> dict | None:
    """The task a follow-up goes on (#43): the open task its `task_key` names, else the open task of the first
    `about` item filed to one, else the task of this request's standing item (an `id` of None when that task is
    made in this request). None when there is no place, so the item keeps the filing it has."""
    if it.task_key and it.task_key in tasks:
        return tasks[it.task_key]
    for ref in it.about or ():
        r = claimed.get(ref)
        if r and r["task_id"] is not None and r["task_status"] != "canceled":
            return {"id": r["task_id"], "key": r["task_key"], "project_id": r["task_project_id"],
                    "epic_id": r["task_epic_id"]}
    st = state.get(standing_ext) if standing_ext else None
    if st is None or st["project_id"] is None:
        return None
    if standing_ext in made:
        return {"id": None, "key": made[standing_ext], "project_id": st["project_id"], "epic_id": st["epic_id"]}
    if st["task_id"] is None:
        return None
    return {"id": st["task_id"], "key": st.get("_task_key"), "project_id": st["project_id"], "epic_id": st["epic_id"]}


async def _close_gone(repo, *, source, keep, stmts, out, touched, actor, via, now):
    """A full listing (#43): every open item of the source it no longer lists is closed (`done`), with an
    `item.updated` event. One select, only for a request that sends `still_open`."""
    qs = _qs(len(OPEN_CATEGORIES))
    rows = await repo.query(f"select id, external_id, status_category, epic_id from items where source = ? "
                            f"and status_category in ({qs})", (source, *OPEN_CATEGORIES))
    for r in rows:
        if r["external_id"] in keep:
            continue
        payload = {"status_category": {"from": r["status_category"], "to": "done"}, "gone_from_source": True}
        stmts += [
            ("update items set status_category = 'done', updated_at = ? where id = ? and status_category = ?",
             (now, r["id"], r["status_category"])),
            (EVENT + "select ?, ?, ?, 'item', ?, 'item.updated', ? where changes() > 0",
             (now, actor, via, r["id"], json.dumps(payload))),
        ]
        out["closed_gone"] += 1
        if r["epic_id"]:
            touched.add(r["epic_id"])


PROGRESS_SQL = (
    "insert or ignore into progress (item_id, ref, at, by, kind, text, created_at) "
    "select i.id, json_extract(j.value, '$.ref'), json_extract(j.value, '$.at'), json_extract(j.value, '$.by'), "
    "json_extract(j.value, '$.kind'), json_extract(j.value, '$.text'), ? "
    # `cross join` keeps the lines outside (#56): each line is one lookup on the items key (source, external_id).
    # With a plain join SQLite put every item of the source outside and read all the lines for each one.
    "from json_each(?) j cross join items i on i.source = ? and i.external_id = json_extract(j.value, '$.ext') "
    # A payload has the newest line first: stored from its end, the later of two lines of one second has the higher id.
    "order by j.key desc "
    # A report's writer is the owner of its run, which the connector knows better now than when it was stored
    # (loopboard#103). A comment keeps the name it came with: its item may have changed hands since.
    "on conflict (item_id, ref) do update set by = excluded.by where excluded.kind = 'report' and progress.by != excluded.by")


def _store_progress(items, *, source, stmts, now):
    """The runner's progress lines (docs/design-task-page-f.md, Part A) as one statement at the end of the
    batch, so an item made in this request is found. `insert or ignore` on (item, ref): a line re-sent by
    every sync is stored once, and its first text stands (only a report's writer follows). No event rows: the line is the record. A
    payload with no lines adds no statement."""
    rows = [{"ext": it.external_id, "ref": p.ref, "at": parse_ts(p.at), "by": p.by, "kind": p.kind,
             "text": p.text} for it in items for p in it.progress or ()]
    if rows:
        stmts.append((PROGRESS_SQL, (now, json.dumps(rows), source)))


def _by_title_key(key, *, tasks, epics, project_id, out):
    """(task, epic) for an F3 key: an open task of the project (merged-away keys resolve to the
    survivor), else an open epic of the project, else (None, None) counted as unknown."""
    if EPIC_KEY.fullmatch(key):
        e = epics.get(key)
        if e is not None and e["project_id"] == project_id:
            out["title_key_links"] += 1
            return None, e
        out["unknown_epic"] += 1
        return None, None
    t = tasks.get(key)
    if t is not None and t["project_id"] == project_id:
        out["title_key_links"] += 1
        return t, None
    out["unknown_task"] += 1
    return None, None


CLAIMED_SQL = (
    "select i.id, i.source, i.external_id, i.filing, i.project_id, i.epic_id, i.task_id, "
    "t.key as task_key, t.project_id as task_project_id, t.epic_id as task_epic_id, t.status as task_status, "
    "o.source as origin_source "
    # Driven from the list (#56): each `<source>:<external_id>` is one lookup on the items key. Matching the glued
    # `i.source || ':' || i.external_id` read every item. `distinct`, so a ref sent twice still gives one row.
    "from (select distinct value from json_each(?)) j cross join items i "
    "on i.source = substr(j.value, 1, instr(j.value, ':') - 1) "
    "and i.external_id = substr(j.value, instr(j.value, ':') + 1) "
    "left join tasks t on t.id = i.task_id left join items o on o.id = t.origin_item_id")


async def _claimed(repo, refs) -> dict:
    """Stored items by `<source>:<external_id>`, with their task (one select)."""
    rows = await repo.query(CLAIMED_SQL, (json.dumps(sorted(refs)),))
    return {f"{r['source']}:{r['external_id']}": r for r in rows}


def _linked_issue_task(it, *, source, claimed, issue_tasks):
    """The task an Orca item and the one issue it claims share (#49), found from either side and in any project (#70:
    an issue's key files it in another project than its repo's), else None. From the issue: the live task of the one
    Orca item that links it. From the Orca item: the task its issue is filed to, wherever its other claims are, unless
    an Orca item made that task."""
    if source == issue_links.SOURCE:
        return issue_tasks.get(it.external_id)
    issue = issue_links.claimed_issue(it, source)
    row = claimed.get(issue_links.CLAIM_PREFIX + issue) if issue else None
    return _task_of_all([row], source=source, project_id=row["task_project_id"]) if row else None


def _waits_for_issue(it, *, source, claimed, stored, now, sent=None) -> bool:
    """A new Orca item whose one issue the board has not seen yet stays unfiled until the issue arrives or the wait is
    over (#70), so the pair gets the same task whichever syncs first. A gateway record (`sent`) the same."""
    if sent is not None:
        return sent.awaits and (stored is None or now - stored["created_at"] < issue_links.ISSUE_WAIT_SECONDS)
    issue = issue_links.claimed_issue(it, source)
    return bool(issue) and issue_links.CLAIM_PREFIX + issue not in claimed \
        and (stored is None or now - stored["created_at"] < issue_links.ISSUE_WAIT_SECONDS)


def _join(it, *, source, claimed, project_id):
    """The open task every stored claimed item of another source is filed to (`_task_of_all`). An Orca item's issue
    has had its say in `_linked_issue_task`: still unfiled, it does not keep the item off its pull requests' task."""
    issue = issue_links.claimed_issue(it, source)
    return _task_of_all([claimed[c] for c in it.claims if not c.startswith(source + ":") and c in claimed
                         and c != f"{issue_links.CLAIM_PREFIX}{issue}"], source=source, project_id=project_id)


def _task_of_all(others, *, source, project_id):
    """The open task all these stored items are filed to, when there is exactly one, it is in the item's project,
    none of them is unfiled, and the task was not made from an item of this source (a sibling's own task). Else
    None: a partial overlap never joins."""
    others = [r for r in others if r is not None]
    if not others or any(r["filing"] == "unfiled" or r["task_id"] is None for r in others):
        return None
    if len({r["task_id"] for r in others}) != 1:
        return None
    r = others[0]
    if r["task_status"] == "canceled" or r["task_project_id"] != project_id or r["origin_source"] == source:
        return None
    return {"id": r["task_id"], "key": r["task_key"], "project_id": r["task_project_id"],
            "epic_id": r["task_epic_id"]}


def _task_of(ext, *, state, made):
    """The task of a claiming item after this request's linking: (task_sql, arg, ref, project_id,
    epic_id), or None when it has none (unfiled, ignored or no project)."""
    mine = state.get(ext)
    if mine is None or mine["project_id"] is None:
        return None
    if ext in made:
        return "(select id from tasks where key = ?)", made[ext], ("key", made[ext]), mine["project_id"], \
            mine["epic_id"]
    if mine["task_id"] is not None:
        return "?", mine["task_id"], ("id", mine["task_id"]), mine["project_id"], mine["epic_id"]
    return None


def _file_claims(items, *, source, state, made, claimed, projects, stmts, out, touched, actor, via, now):
    """File each claimed item that is unfiled and in the task's project to the claiming item's task (an Orca item
    also takes the ones of its own project, and its one issue from any); count one filed to another task. Same-source claims see this request's writes through `state`."""
    last = {it.external_id: it for it in items if it.claims}
    for ext, it in last.items():
        mine = _task_of(ext, state=state, made=made)
        if mine is None:
            continue
        task_sql, arg, ref, project_id, epic_id = mine
        filing = "epic" if epic_id else "standalone"
        homes, issue = {project_id}, None
        if kinds.source(source).one_request:
            # Its workers and pull requests sit in the project it was sent with, which is not its task's when its
            # issue or its task page led it to another project (#70). Its one issue follows it from any project.
            homes |= {projects[it.project_key]["id"]} if it.project_key else set()
            issue = issue_links.claimed_issue(it, source)
        for c in it.claims:
            csrc, cext = c.split(":", 1)
            local = csrc == source and cext in state
            cur = state[cext] if local else claimed.get(c)
            if cur is None:
                continue
            cref = cur.get("_task_ref") or (("id", cur["task_id"]) if cur["task_id"] is not None else None)
            if cur["filing"] == "unfiled" and (
                    cur["project_id"] in homes or c == f"{issue_links.CLAIM_PREFIX}{issue}"):
                payload = {"filing": filing, "epic_id": epic_id, "project_id": project_id,
                           f"task_{ref[0]}": ref[1], "claimed_by": f"{source}:{ext}"}
                stmts += [
                    (f"update items set task_id = {task_sql}, epic_id = ?, project_id = ?, filing = ?, "
                     "updated_at = ? where source = ? and external_id = ? and filing = 'unfiled'",
                     (arg, epic_id, project_id, filing, now, csrc, cext)),
                    (EVENT + "select ?, ?, ?, 'item', id, 'item.filed', ? from items "
                     "where source = ? and external_id = ? and changes() > 0",
                     (now, actor, via, json.dumps(payload), csrc, cext)),
                ]
                upd = {"filing": filing, "epic_id": epic_id, "task_id": arg if ref[0] == "id" else None,
                       "_task_ref": ref}
                if local:
                    state[cext] = {**cur, **upd}
                else:
                    claimed[c] = {**cur, **upd}
                out["claims_filed"] += 1
                if epic_id:
                    touched.add(epic_id)
            elif cref is not None and cref != ref:
                out["claims_elsewhere"] += 1


def _follow_waiting_on(items, *, source, moved, stmts, actor, via, now):
    """An open own-task item that is its task's origin sets the task's waiting_on when the item is new
    or its source state (WAITER_KEYS) changed in this request; a waiter set on Loopboard stands until
    then, so a sync that re-sends the same state never undoes it (idempotent SQL: the event and the
    update only fire when the value differs)."""
    last = {it.external_id: it for it in items if it.own_task}
    for ext, it in last.items():
        if ext not in moved or it.status_category not in OPEN_CATEGORIES or not it.waiting_on:
            continue
        where = f"origin_item_id = {ITEM_ID} and waiting_on != ?"
        if it.waiting_on.startswith("human:"):
            # A request asks nothing itself: once he answered the task's question, it does not make the task wait on him again (loopboard#130).
            where += (f" and not (exists (select 1 from items o where o.id = tasks.origin_item_id and {kinds.sql_is('o', 'request')}) and exists "
                      "(select 1 from question_messages q where q.task_id = tasks.id and q.kind = 'answer' and q.returned_at is null))")
        stmts += [
            ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
             "select ?, ?, ?, 'task', id, 'task.updated', "
             "json_object('waiting_on', json_object('from', waiting_on, 'to', ?)) from tasks where " + where,
             (now, actor, via, it.waiting_on, source, ext, it.waiting_on)),
            (f"update tasks set waiting_on = ?, updated_at = ? where {where}",
             (it.waiting_on, now, source, ext, it.waiting_on)),
        ]


# The task made from a pull request that this issue is linked to, when this issue is its oldest linked issue with
# text: one issue, so two linked issues never take turns.
PR_TASK_OF_ISSUE = (
    f"id = (select task_id from items where id = {ITEM_ID}) "
    # Its origin item by id (#56): an `in (select id from items where ...)` read every PR item.
    f"and exists (select 1 from items o where o.id = tasks.origin_item_id and {kinds.sql_is('o', 'change')}) "
    f"and (select min(l.id) from items l where l.task_id = tasks.id and {kinds.sql_is('l', 'request')} "
    f"and coalesce(trim(l.body), '') != '') = {ITEM_ID}")
# The issue says what the work is for, so a pull request's own text fills its task only while no linked issue has text.
NO_ISSUE_TEXT = (f"not exists (select 1 from items l where l.task_id = tasks.id and {kinds.sql_is('l', 'request')} "
                 "and coalesce(trim(l.body), '') != '')")


def _follow_source_text(texts, *, source, stmts, actor, via, now):
    """The task made from an item that sent its text takes the goal, description and done when that text
    gives, while no person has edited them (`text_from_source = 1`, or every field still at its default);
    a request's text also goes to the task made from a pull request it is linked to (PR_TASK_OF_ISSUE),
    before the pull request's own (NO_ISSUE_TEXT; docs/design-source-text.md). A task whose records share the telling
    (not ALONE) is left to task_fill. Idempotent SQL: the event and the
    update only fire when a value differs."""
    for ext, item in texts.items():
        t = source_task_text(item)
        gone = not t["text_from_source"]
        if gone and not (item.get("record_kind") and item.get("text_gone")):
            continue
        vals = (t["goal"], t["description"], t["done_when"])
        own = f"origin_item_id = {ITEM_ID} and {ALONE}"
        whom = [(f"{own} and {NO_ISSUE_TEXT}" if kinds.is_(item, "change") else own, (source, ext))]
        if kinds.is_(item, "request"):
            whom.append((PR_TASK_OF_ISSUE, (source, ext, source, ext)))
        for which, args in whom:
            where = (f"{which} and merged_into is null and (text_from_source = 1 or {AT_DEFAULTS if not gone else 'false'}) "
                     "and (goal is not ? or description is not ? or done_when is not ?)")
            wargs = (*args, *([] if gone else [AUTO_DONE_WHEN]), *vals)
            # The event reads the task before the update below: each field as {"from": old, "to": new}.
            payload = ("json_object('from_source', ?, " + ", ".join(
                f"'{k}', json_object('from', {k}, 'to', ?)" for k in ("goal", "description", "done_when")) + ")")
            stmts += [
                (EVENT + f"select ?, ?, ?, 'task', id, 'task.updated', {payload} from tasks where " + where,
                 (now, actor, via, f"{source}:{ext}", *vals, *wargs)),
                ("update tasks set goal = ?, description = ?, done_when = ?, text_from_source = 1, updated_at = ? "
                 "where " + where, (*vals, now, *wargs)),
            ]


DECISIONS_NAMED_SQL = (
    "select d.reply_code, d.project_id, d.task_id, d.epic_id, d.link_how, d.asked_kind, d.asked_ref, d.status, "
    "d.source, "
    f"p.key as project_key, {ask_tasks.MIRROR_EPIC} from decisions d left join projects p on p.id = d.project_id "
    "where d.reply_code in (select value from json_each(?)) "
    f"or (d.asked_kind = '{kinds.RUN}' and d.asked_ref in (select value from json_each(?))) "
    # Asked in an item's own Orca chat (LOOPBOARD-181): open, or asked within CHAT_LINK_RECENT_SECONDS.
    f"or (d.asked_kind = '{kinds.CHAT}' and d.asked_ref in (select value from json_each(?)) "
    "and d.task_id is null and d.epic_id is null and (d.status = 'open' or d.created_at >= ?))")
# A decision asked in an item's own chat links to the item's task while it is open, or when it was asked within the
# last day (answered before the next Orca sync saw it open). Older closed ones stay as they are: a chat drifts to
# other topics over weeks, and those links would be history only, some of them wrong.
CHAT_LINK_RECENT_SECONDS = 86400


def _dispatch_of(ext: str) -> str | None:
    """The Orca dispatch id of a worker item (`<bot>#<n>/<dispatch id>`), or None for any other item."""
    _, slash, rest = ext.partition("/")
    return rest if slash and rest.startswith("ctx_") else None


async def _link_named_decisions(repo, items, *, source, state, made, projects, stmts, out, touched, actor, via, now):
    """Link decisions to an item's task when the decision has no task or epic and no project, the same project,
    or a project that only the asks default gave it (`link_how` `project`), in this order:
    - each code the item names now (`decision_codes`: its open question and description);
    - each code its bot asked earlier (`asked_codes`), only for a decision asked in the chat that posted it;
    - for an Orca worker item, each decision that worker asked (`asked_in` orca_worker with its dispatch id);
    - for an Orca item with a chat of its own (`own_chat`), each decision asked in that chat, while it is open or
      when it was asked within the last day (LOOPBOARD-181).
    - for a question asked on an Orca item without its code (`uncoded_asks`), its one coded twin (twins.join).
    The first link wins. Then the owner's answers given on an Orca item (`decision_answers`, and those to a twin) answer their open
    decisions (`_answer_on_items`). One select, only when some item names codes, answers, is an Orca worker or has a
    chat of its own."""
    named_now = {it.external_id: it for it in items if it.decision_codes}
    asked = {it.external_id: it for it in items if it.asked_codes}
    workers = {it.external_id: d for it in items if kinds.source(source).one_request and (d := _dispatch_of(it.external_id))}
    chats = {it.external_id: it.own_chat for it in items
             if kinds.source(source).one_request and it.own_chat and it.external_id not in workers}
    answering = [(it, a) for it in items if kinds.source(source).one_request for a in it.decision_answers or ()]
    uncoded = [(it, a) for it in items if kinds.source(source).one_request for a in it.uncoded_asks or () if a.options]
    if not (named_now or asked or workers or chats or answering or uncoded):
        return
    codes = {c.strip() for it in named_now.values() for c in it.decision_codes} | {
        a.code.strip() for it in asked.values() for a in it.asked_codes} | {
        a.code for _, a in answering}
    rows = await repo.query(DECISIONS_NAMED_SQL, (_json_list(codes), _json_list(set(workers.values())),
                                                  _json_list(set(chats.values())), now - CHAT_LINK_RECENT_SECONDS))
    named = {r["reply_code"]: r for r in rows}
    by_dispatch: dict[str, list] = {}
    by_chat: dict[str, list] = {}
    for r in rows:
        if r["asked_kind"] == kinds.RUN and r["asked_ref"] in workers.values():
            by_dispatch.setdefault(r["asked_ref"], []).append(r["reply_code"])
        if r["asked_kind"] == kinds.CHAT and r["asked_ref"] in chats.values():
            by_chat.setdefault(r["asked_ref"], []).append(r["reply_code"])
    wanted = [(ext, c.strip(), f"named by {source}:{ext}") for ext, it in named_now.items()
              for c in dict.fromkeys(it.decision_codes)]
    if uncoded:
        times = [a.at for _, a in uncoded]
        there = await repo.query(twins.SQL.format(mirror_epic=ask_tasks.MIRROR_EPIC, chat=kinds.CHAT),
                                 (min(times) - twins.WINDOW, max(times) + twins.WINDOW, _json_list({a.chat for _, a in uncoded})))
        for n, code in twins.join([a for _, a in uncoded], there).items():
            it, a = uncoded[n]
            named.setdefault(code, next(d for d in there if d["reply_code"] == code))
            wanted.append((it.external_id, code, f"asked on {source}:{it.external_id} without its code: same chat, time and choices"))
            if a.answer:
                answering.append((it, ItemAnswerIn(code=code, **a.answer.model_dump())))
    for ext, it in asked.items():
        for a in it.asked_codes:
            d = named.get(a.code.strip())
            if d is not None and d["asked_kind"] == kinds.CHAT and a.chat and d["asked_ref"] == a.chat:
                wanted.append((ext, a.code.strip(), f"asked on {source}:{ext}"))
    wanted += [(ext, code, f"asked by {source}:{ext}") for ext, d in workers.items()
               for code in sorted(by_dispatch.get(d, ()))]
    wanted += [(ext, code, f"asked in the chat of {source}:{ext}") for ext, c in chats.items()
               for code in sorted(by_chat.get(c, ()))]
    keys = {p["id"]: k for k, p in projects.items()}
    linked: list[str] = []
    for ext, code, why in wanted:
        # A worker item's task is its own item's: the claim that files it may land in this same request.
        mine = _task_of(ext, state=state, made=made) or (
            _task_of(ext.partition("/")[0], state=state, made=made) if ext in workers else None)
        d = named.get(code)
        if mine is None or d is None or d["task_id"] is not None or d["epic_id"] is not None or d["link_how"] == "manual":
            continue  # what a person filed or undid stays
        task_sql, arg, _, project_id, card_epic = mine
        if d["project_id"] not in (None, project_id) and d["link_how"] != "project":
            out["decision_link_refused"] += 1
            continue
        stmts += link_stmts(d, task_sql, arg, project_id=project_id, project_key=keys.get(project_id), why=why, actor=actor, via=via, now=now)
        named[code] = {**d, "task_id": -1}  # linked: a later item leaves it
        out["decisions_linked"] += 1
        linked.append(code)
        touched.update(e for e in (card_epic, d["mirror_epic_id"]) if e)
    # Each newly linked decision's mirror task follows the card to its project (#54) and epic (#44), after the
    # links in the same batch.
    stmts += ask_tasks.project_stmts(linked, actor=actor, via=via, now=now)
    stmts += ask_tasks.epic_stmts(linked, actor=actor, via=via, now=now)
    _answer_on_items(answering, named, source=source, stmts=stmts, out=out, touched=touched, actor=actor, via=via, now=now)


def link_stmts(d, task_sql, arg, *, project_id, project_key, why, actor, via, now) -> list:
    """Link the decision `d` (reply_code, project_key, link_how) to a task, unless it has a place by then."""
    frm = {"project": d["project_key"], "task": None, "link_how": d["link_how"]}
    return [
        (DECISION_EVENT + "select id, ?, ?, ?, 'decision.linked', json_object("
         "'from', json(?), 'to', json_object('project', ?, 'task', (select key from tasks where id = "
         f"{task_sql}), 'link_how', 'task'), 'who', ?, 'why', ?) from decisions where reply_code = ? "
         "and task_id is null and epic_id is null",
         (now, actor, via, json.dumps(frm), project_key, arg, actor, why, d["reply_code"])),
        (f"update decisions set task_id = {task_sql}, project_id = ?, link_how = 'task', updated_at = ?, "
         f"seq = {SEQ} where reply_code = ? and task_id is null and epic_id is null",
         (arg, project_id, now, d["reply_code"])),
    ]


def answer_stmts(code, *, text, by, at, ref, item, source, actor, via, now) -> list:
    """The owner answered the decision where `item` lives: his words, cut to the board's limit, while it is still open."""
    text = text if len(text) <= dec.TEXT_MAX else text[:dec.TEXT_MAX - 1].rstrip() + "…"
    payload = {"from": "open", "status": "answered", "answer": text, "answered_by": by, "item": item, "ref": ref}
    return [
        (f"update decisions set status = 'answered', answer = ?, answered_by = ?, answered_at = ?, "
         f"status_at = ?, updated_at = ?, seq = {SEQ} where reply_code = ? and status = 'open'",
         (text, by, at, at, now, code)),
        (DECISION_EVENT + "select id, ?, ?, ?, 'decision.answered', ? from decisions where reply_code = ? "
         "and changes() > 0", (now, actor, source, json.dumps(payload, sort_keys=True), code)),
        *ask_tasks.task_stmts(code, actor=actor, via=via, now=now),
    ]


def _answer_on_items(items, named, *, source, stmts, out, touched, actor, via, now):
    """The owner's answers given on Orca items (loopboard#58): each answers its decision when that is a Hermes ask
    still open on the board, so the board never asks him again what he answered on the item. His first answer per
    code wins; one already answered (on the board, on Telegram, or here) is left as it is. The answer is his words
    cut to the board's own limit; `answered_via` stays empty (its stored vocabulary is the board's and Telegram's)
    and the `decision.answered` event says where: `via` the item's source, with the item and the answer's ref. Nothing is queued
    for the asker: he answered the asker's own question in place. The ask's mirror task closes as on any answer."""
    done: set[str] = set()
    for it, a in sorted(items, key=lambda x: x[1].at):
        d = named.get(a.code)
        if d is None or a.code in done or d["status"] != "open" or d["source"] != kinds.ANSWERS:
            continue
        done.add(a.code)
        stmts += answer_stmts(a.code, text=a.text, by=a.by, at=a.at, ref=a.ref, item=f"{source}:{it.external_id}", source=source,
                              actor=actor, via=via, now=now)
        named[a.code] = {**d, "status": "answered"}
        out["decisions_answered_on_item"] += 1
        touched.update(e for e in (d["mirror_epic_id"],) if e)


DECISION_EVENT = "insert into decision_events(decision_id, at, actor, via, kind, payload) "
DECISION_COLS = ("project_id", "task_id", "epic_id", "question", "answer_how", "options", "pick", "status",
                 "answer", "answered_by", "answered_via", "answered_at", "target", "outcome_evidence",
                 "link_how", "context", "context_source", "context_drafted", "optional", "asked_kind", "asked_name", "asked_ref")
SEQ = "(select coalesce(max(seq), 0) + 1 from decisions)"
CANDIDATES_SQL = (
    "select i.source, i.external_id, i.record_kind, i.title, i.task_id, i.status_category, i.merged_at, i.live_at, i.filing, "
    "t.project_id as task_project_id, t.status as task_status, t.epic_id as task_epic_id, t.key as task_key, "
    "(select p.key from projects p where p.id = t.project_id) as task_project_key, "
    # An ask item whose task is its decision's own echo (the mirror task): never a card (LOOPBOARD-181). Looked up
    # by the task's reply code (a unique key), only for a task that has one.
    "(t.reply_code is not null and t.origin_item_id = i.id and exists (select 1 from decisions dd where "
    "dd.reply_code = t.reply_code and dd.source = i.source and dd.external_id = i.external_id)) as is_ask "
    "from items i join tasks t on t.id = i.task_id "
    "where i.task_id in (select i2.task_id from items i2 join tasks t2 on t2.id = i2.task_id "
    "where t2.project_id in (select value from json_each(?)) and ("
    f"({kinds.sql_is('i2', 'work')} and i2.external_id in (select value from json_each(?))) "
    f"or ({kinds.sql_is('i2', 'change', 'request')} and exists (select 1 from json_each(?) j "
    "where i2.external_id like '%#' || j.value)) "
    "or exists (select 1 from json_each(?) j where i2.title like '%' || j.value || '%')) "
    "union select value from json_each(?) "
    # Targets, `<source>:<external_id>`: driven from the list, so each is one lookup on the items key.
    "union select i3.task_id from json_each(?) j join items i3 on i3.source = substr(j.value, 1, "
    "instr(j.value, ':') - 1) and i3.external_id = substr(j.value, instr(j.value, ':') + 1) "
    "where i3.task_id is not null "
    # The item or request a question's context opens with.
    f"union select i4.task_id from items i4 join json_each(?) j on {kinds.sql_named_by('i4', 'j.value')} where i4.task_id is not null)")


def _decision_event(kind, payload, code, *, actor, via, now, once=False) -> tuple:
    """One decision_events insert. `once`: not when the same event is already stored, so a replay of
    a refused or follow-up payload does not pile up events."""
    body = json.dumps(payload, sort_keys=True)
    if not once:
        return (DECISION_EVENT + "select id, ?, ?, ?, ?, ? from decisions where reply_code = ?",
                (now, actor, via, kind, body, code))
    return (DECISION_EVENT + "select id, ?, ?, ?, ?, ? from decisions where reply_code = ? and not exists "
            "(select 1 from decision_events e where e.decision_id = decisions.id and e.kind = ? "
            "and e.payload = ?)", (now, actor, via, kind, body, code, kind, body))


def _json_list(values) -> str:
    return json.dumps(sorted(values))


def _by_items(n: dict, items: list[dict]):
    """The project-scoped steps of the link rule (card id, PR, issue, tracker key) against the loaded items of
    the decision's project; the first step with exactly one matching item wins. Returns (item, link_how)
    or None."""
    mine = [i for i in items if i["task_project_id"] == n["project_id"] and i["task_status"] != "canceled"
            and not i.get("is_ask")]
    cards = [i for i in mine if kinds.is_(i, "work") and i["external_id"] in n["card_ids"]]
    if len(cards) == 1:
        return cards[0], "card_id"
    # A number step only for a text that names one number (LOOPBOARD-181): "#4013 and #4043", "issues #7 to #19" or
    # "account #1 ... #2" name no single item. A pull request first, then an issue the text calls an issue.
    if len(n["prs"]) == 1:
        for kind, nums in (("change", n["prs"]), ("request", n.get("issues", []))):
            prs = [i for i in mine if kinds.is_(i, kind) and any(i["external_id"].endswith("#" + x) for x in nums)]
            if len(prs) == 1:
                return prs[0], "pr"
    if len(n["tracker_keys"]) == 1:
        hits = [i for i in mine if n["tracker_keys"][0] in dec.keys_in(i["title"])]
        if len(hits) == 1:
            return hits[0], "tracker_key"
    return None


def _by_target(n: dict, items: list[dict]):
    """The target step: the stored item the answer goes to (a Kanban card, a pull request or issue, a
    Paperclip issue), in any project, when it has one live task. Returns (item, link_how) or None."""
    hits = [i for i in items
            if f"{i['source']}:{i['external_id']}" in n["targets"] and i["task_status"] != "canceled"]
    if len({i["task_id"] for i in hits}) != 1:
        return None
    return hits[0], kinds.of(hits[0]).link_how


def _by_opening(n: dict, items: list[dict]):
    """The item or request the question's context opens with ("Item 12. ..."), in any project, when it has one live task."""
    hits = [i for i in items if n["opens"] and kinds.named_by(n["opens"], i) and i["task_status"] != "canceled"]
    if len({i["task_id"] for i in hits}) != 1:
        return None
    return hits[0], kinds.of(hits[0]).link_how if kinds.is_(hits[0], "change", "request") else "text"


def _by_key_ref(n: dict, items: list[dict]):
    """The Paperclip step (LOOPBOARD-181): the Paperclip issues the text names by key (`CLIP-9315`), in any
    project, when they belong to exactly one live task. A job alert about a Paperclip issue is guessed into the
    default project, where the project-scoped tracker step cannot see the issue. Returns (item, link_how) or None."""
    hits = [i for i in items
            if f"{i['source']}:{i['external_id']}" in n["key_refs"] and i["task_status"] != "canceled"]
    if len({i["task_id"] for i in hits}) != 1:
        return None
    return hits[0], "tracker_key"


async def _resolve_decisions(repo, *, items, projects, out, sent=None) -> dict:
    """The reads of _upsert_decisions, run before the items (#54): at most three selects over an ingest with
    decisions (none without): the stored decisions by code, the known task/epic keys, and the candidate items.
    The link rule runs once per new decision. Returns what _upsert_decisions writes from."""
    todo = [it for it in items if it.decision is not None]
    if not todo:
        return {"todo": []}
    state = {r["reply_code"]: r for r in await repo.query(
        f"select d.*, {ask_tasks.MIRROR_EPIC}, {ask_tasks.FOLLOW_COLS}, {ask_tasks.PROJECT_COLS} from decisions d "
        "where d.reply_code in (select value from json_each(?))",
        (_json_list({it.reply_code.strip() for it in todo}),))}

    prep: dict[int, dict] = {}  # id(item) -> cleaned fields
    news: dict[str, dict] = {}  # code -> link candidates of the first item that creates it
    for it in todo:
        code, raw = it.reply_code.strip(), it.decision.model_dump()
        fields, dropped = dec.clean(raw)
        out["decision_fields_dropped"] += dropped
        prep[id(it)] = {"f": fields, "raw": raw}
        if code in state or code in news:
            continue
        task_arg = raw["task"]
        if task_arg is not None and not dec.TASK_ARG_RE.fullmatch(task_arg):
            out["unknown_decision_task"] += 1  # outside the key pattern: an unknown task
            task_arg = None
        # A closed ask with no project (it.project_key None) still runs the rule: a card it names in any
        # project gives it that project; with no card it stays Unsorted.
        news[code] = rule_input(it.question, fields["options"], fields["target"], task_arg=task_arg, context=fields["context"],
                                project_id=projects[it.project_key]["id"] if it.project_key else None)

    # A gateway record says by address what it is about, which wins over what its text happens to name.
    placed = {c: sent.place for c in news} if sent is not None and sent.place and not any(n["task_arg"] for n in news.values()) else {}
    links, card_epics, card_keys, by_task = await link_rule(repo, {} if placed else news, out=out)
    for code, t in placed.items():
        links[code], card_epics[code] = ("task", t["id"], "task", t["project_id"]), t["epic_id"]
        card_keys[code] = (t["key"], t["project_key"])
    return {"todo": todo, "state": state, "prep": prep, "links": links, "card_epics": card_epics,
            "card_keys": card_keys, "by_task": by_task, "why": {c: n["why"] for c, n in news.items() if n.get("why")}}


def rule_input(question, options, target, *, task_arg=None, project_id=None, context=None) -> dict:
    """What the link rule reads of one decision: its question and options (the text), the task argument, its
    target, the one pull request or issue the question names with its repo (else what its context opens with) and its (guessed) project. `needs_target`: no target was sent, so the default one is worked out from
    the card's links."""
    text = " ".join([question, *options])
    keys = dec.keys_in(text)
    return {"project_id": project_id, "text": text, "task_arg": task_arg, "tracker_keys": keys,
            "card_ids": dec.card_ids_in(text), "prs": dec.pr_numbers_in(text), "issues": dec.issue_numbers_in(text),
            "targets": kinds.target_refs(target), "opens": kinds.sole_ref(question) or kinds.opens_with(context), "needs_target": target is None,
            # A Paperclip issue the text names by its key, in any project (LOOPBOARD-181).
            "key_refs": kinds.refs_by_key(keys)}


async def link_rule(repo, news: dict[str, dict], *, out) -> tuple[dict, dict, dict, dict]:
    """The link rule for decisions not linked yet (`news`: code -> `rule_input`), in this order: the task
    argument or a key in the text (`decisions.link_for`, any project); the target's item, then the item the context
    opens with (any project); the card id, pull request, issue and tracker-key steps in the decision's own project (`_by_items`); a Paperclip
    issue the text names by its key (any project). At most two selects (the keys, the candidate items), none
    without decisions. Each linked one of `news` gets a `why`, in words. Returns (links, card_epics, card_keys, by_task): code -> (kind "task" | "epic" | None, its
    id, link_how, the card's project id or None); code -> the card's epic; code -> (card key, its project key);
    task id -> its loaded items."""
    links: dict[str, tuple] = {}
    known: dict[str, dict] = {}  # key -> live task or epic row, any project
    card_epics: dict[str, int | None] = {}  # code -> the epic of the card a new decision links to (#44)
    card_keys: dict[str, tuple] = {}  # code -> (the card's key, its project's key) for a new decision with a card
    keys = {k for n in news.values() for k in (*dec.keys_in(n["text"]), *([n["task_arg"]] if n["task_arg"] else []))}
    if keys:
        for r in await repo.query(
                "select 'task' as kind, key, id, project_id, epic_id, "
                "(select p.key from projects p where p.id = project_id) as project_key from tasks "
                "where key in (select value from json_each(?)) and status != 'canceled' "
                "union all select 'epic', key, id, project_id, id, "
                "(select p.key from projects p where p.id = project_id) from epics "
                "where key in (select value from json_each(?)) and manual_column != 'canceled'",
                (_json_list(keys), _json_list(keys))):
            known[r["key"]] = r
    unresolved = []
    for code, n in news.items():
        own = [k for k, r in known.items() if r["project_id"] == n["project_id"]]
        key, how = dec.link_for(n["task_arg"], n["text"], known, own)
        if n["task_arg"] is not None and key != n["task_arg"]:
            out["unknown_decision_task"] += 1
        if key is not None:
            links[code] = (known[key]["kind"], known[key]["id"], how, known[key]["project_id"])
            card_epics[code] = known[key]["epic_id"]
            card_keys[code] = (key, known[key]["project_key"])
            n["why"] = f"the agent named {key}" if how == "task" else f"it names {key}"
        elif n["targets"] or n["key_refs"] or n["opens"] or n["project_id"] is not None:
            unresolved.append(n)
        else:
            links[code] = (None, None, "none", None)  # no project and nothing to look up: Unsorted
    task_ids = {i for k, i, _, _ in links.values() if k == "task"}
    loaded: list[dict] = []
    if unresolved or any(n["needs_target"] for c, n in news.items() if c in links):
        mine = [n for n in unresolved if n["project_id"] is not None]
        loaded = await repo.query(CANDIDATES_SQL, (
            _json_list({n["project_id"] for n in mine}),
            _json_list({c for n in mine for c in n["card_ids"]}),
            _json_list({x for n in mine for x in n["prs"]}),
            _json_list({n["tracker_keys"][0] for n in mine if len(n["tracker_keys"]) == 1}),
            _json_list(task_ids),
            # Targets and the Paperclip keys the text names: each one lookup on the items key.
            _json_list({r for n in unresolved for r in (*n["targets"], *n["key_refs"])}),
            _json_list({n["opens"] for n in unresolved if n["opens"]})))
    by_task: dict[int, list[dict]] = {}
    for i in loaded:
        by_task.setdefault(i["task_id"], []).append(i)
    for code, n in news.items():
        if code not in links:
            hit = (_by_target(n, loaded) or _by_opening(n, loaded) or (_by_items(n, loaded) if n["project_id"] is not None else None)
                   or _by_key_ref(n, loaded))
            links[code] = (("task", hit[0]["task_id"], hit[1], hit[0]["task_project_id"]) if hit else
                           (None, None, "project" if n["project_id"] is not None else "none", None))
            card_epics[code] = hit[0]["task_epic_id"] if hit else None
            if hit:
                card_keys[code] = (hit[0]["task_key"], hit[0]["task_project_key"])
                n["why"] = f"it names {kinds.noun(hit[0])} {hit[0]['external_id']}"
    return links, card_epics, card_keys, by_task


def _ask_homes(items, dctx, projects) -> dict[str, tuple]:
    """external_id -> (project id, project key, why) for each new open ask whose new decision names a card in another
    project than the ask's (#54): its task is made in the card's project. A decision with no card, or a card in the
    ask's own project, leaves the ask where it is."""
    homes = {}
    for it in dctx["todo"]:
        code = it.reply_code.strip()
        link = dctx["links"].get(code)
        if link is None or link[3] is None or code not in dctx["card_keys"] or not it.project_key:
            continue
        if link[3] != projects[it.project_key]["id"]:
            key, project_key = dctx["card_keys"][code]
            homes.setdefault(it.external_id, (link[3], project_key, f"its decision {code} names {key}"))
    return homes


async def _upsert_decisions(repo, dctx, *, projects, stmts, out, touched, made, source, actor, via, now, strict=False):
    """Upsert the `decision` of each item that has one, in payload order, appending its statements to
    `stmts` (written by reply code, so they need no ids), from the reads of _resolve_decisions. A status change
    moves the decision's mirror task (ask_tasks), whose epic is loaded with the stored decision and added to
    `touched`; a mirror task follows its card's project (#54) and epic (#44)."""
    todo = dctx["todo"]
    if not todo:
        return
    state, prep, links, card_epics, by_task = (dctx[k] for k in ("state", "prep", "links", "card_epics", "by_task"))

    for it in todo:
        code, p = it.reply_code.strip(), prep[id(it)]
        f, raw = p["f"], p["raw"]
        cur = state.get(code)
        if cur is not None:
            if _update_decision(cur, it, f, raw, stmts, out, source=source, actor=actor, via=via, now=now, strict=strict):
                stmts.extend(ask_tasks.task_stmts(code, actor=actor, via=via, now=now))
                if cur.get("mirror_epic_id"):
                    touched.add(cur["mirror_epic_id"])
            continue
        kind, linked_id, how, linked_project = links[code]
        task_id, epic_id = (linked_id if kind == "task" else None), (linked_id if kind == "epic" else None)
        open_links = [i for i in live_links(by_task.get(task_id, [])) if effective_category(i) not in ("done", "canceled")]
        target = f["target"] or dec.default_target(open_links)
        status = raw["status"]
        # A history row (already decided, with its answer time) keeps that time as its own.
        at = raw["answered_at"] if status != "open" and raw["answered_at"] is not None else now
        # The ask's own times: asked (created_at), and for a closed row answered or closed. Never the import time.
        asked = raw["created_at"] if raw["created_at"] is not None else at
        status_at = (raw["answered_at"] or raw["closed_at"] or now) if status != "open" else now
        # A linked decision is in its card's project, which may not be the one the asker guessed.
        project_id = linked_project or (projects[it.project_key]["id"] if it.project_key else None)
        row = {"project_id": project_id, "task_id": task_id, "epic_id": epic_id,
               "question": it.question, "answer_how": it.answer_how, "options": json.dumps(f["options"]),
               "pick": f["pick"], "status": status, "answer": f["answer"], "answered_by": f["answered_by"],
               "answered_via": raw["answered_via"], "answered_at": raw["answered_at"], "target": target,
               "outcome_evidence": f["outcome_evidence"], "link_how": how, "context": f["context"],
               "context_source": f["context_source"], "context_drafted": int(f["context_drafted"]), "optional": int(bool(raw["optional"])),
               **_asked_cols(f["asked"])}
        cols = [*DECISION_COLS, "source", "external_id", "created_at", "updated_at", "status_at"]
        stmts.append((f"insert into decisions(reply_code, {', '.join(cols)}, seq) values "
                      f"(?, {', '.join('?' * len(cols))}, {SEQ})",
                      [code, *row.values(), source, it.external_id, asked, now, status_at]))
        stmts.append(_decision_event("decision.created", {"status": status, "link_how": how, "target": target,
                                                          # What an Undo of the link goes back to.
                                                          **({"why": dctx["why"].get(code, "its source says so"), "from": {"project": it.project_key}}
                                                             if linked_id else {})},
                                     code, actor=actor, via=via, now=now))
        if status != "open":  # first seen closed: an ask task made earlier closes (an open one is left alone)
            stmts.extend(ask_tasks.task_stmts(code, actor=actor, via=via, now=now))
        state[code] = {**row, "reply_code": code, "source": source, "external_id": it.external_id}
        out["decisions_created"] += 1
    # Each decision's mirror task takes the epic of the card it names (#44): one set-based pass over the request's
    # codes, after every statement above. A resent ask whose mirror already sits right moves nothing. The epics it
    # may touch (the mirror's, the card's) are known from the loaded rows, so it costs no D1 call.
    codes = [it.reply_code.strip() for it in todo]
    to_move = []  # codes whose mirror task may change project (#54): five statements each, so only these
    for it in todo:
        code = it.reply_code.strip()
        cur = state.get(code) or {}
        if code in links:  # created now: a mirror made in this request is made in its card's project
            moves = it.external_id in made and card_epics.get(code) is not None
            card = card_epics.get(code)
            asked = projects[it.project_key]["id"] if it.project_key else None
            if it.external_id not in made and links[code][3] not in (None, asked):
                to_move.append(code)  # a task made before its decision, in the asking project
                moves = card is not None
        else:  # stored: the select said whether its mirror would move
            moves, card = bool(cur.get("mirror_follows") or cur.get("mirror_moves_project")), cur.get("card_epic_id")
            if cur.get("mirror_moves_project"):
                to_move.append(code)
        if moves:  # only a mirror that moves recomputes its epics
            touched.update(e for e in (cur.get("mirror_epic_id"), card) if e)
    stmts.extend(ask_tasks.project_stmts(to_move, actor=actor, via=via, now=now))
    stmts.extend(ask_tasks.epic_stmts(codes, actor=actor, via=via, now=now))
    stmts.extend(ask_tasks.words_stmts(codes, actor=actor, via=via, now=now))


def _asked_cols(asked: dict | None) -> dict:
    """The asked_kind, asked_name and asked_ref columns of a cleaned `asked_in` (all None without one)."""
    asked = asked or {}
    return {f"asked_{k}": asked.get(k) for k in ("kind", "name", "ref")}


def _update_decision(cur, it, f, raw, stmts, out, *, source, actor, via, now, strict=False) -> bool:
    """One existing decision. A refused move changes nothing but its counter and one rejected event.
    Returns whether its status, or whether it is optional, changed. `strict` (the gateway): a record that can never be used is refused as a whole,
    with the reason; one that only comes late is not a fault."""
    code = cur["reply_code"]

    def ev(kind, payload, once=False):
        return _decision_event(kind, payload, code, actor=actor, via=via, now=now, once=once)

    def refuse(reason, fault=True):
        if strict and fault:
            raise ValidationError(f"question {code}: {reason}")
        out["decision_rejected"] += 1
        stmts.append(ev("decision.rejected", {"status": raw["status"], "reason": reason}, once=True))

    if cur["source"] != source:
        return refuse("reply_code belongs to another source")
    # Where it was asked is the ask's own record, not a decision value: a sent one that differs replaces the stored
    # one at any status (it may arrive after the decision closed); a payload without it keeps what is stored.
    asked = _asked_cols(f["asked"])
    if f["asked"] is not None and any(cur.get(k) != v for k, v in asked.items()):
        stmts.append(("update decisions set asked_kind = ?, asked_name = ?, asked_ref = ?, updated_at = ? "
                      "where reply_code = ?", [*asked.values(), now, code]))
        cur.update(asked)
    old, new = cur["status"], raw["status"]
    if old == "picked_up" and new == "answered":
        new = old  # the wire cannot say picked_up: its writer still reports the row as answered
    ok, why = dec.transition(old, new)
    if not ok:
        return refuse(why, fault=False)
    if old in dec.TERMINAL and new == old:
        return False  # a final row is never edited; only an unanswered close may reopen (dec.transition)
    changes: dict = {}
    kind = "decision.updated"
    if new != old:
        if new in ("done", "failed") and not (f["outcome_evidence"] or cur["outcome_evidence"]):
            return refuse("done needs outcome_evidence" if new == "done"
                          else "failed needs a reason in outcome_evidence")
        changes = {"status": new, "status_at": (raw["closed_at"] if new != "open" else None) or now}
        if new == "open" and int(bool(raw["optional"])) != cur["optional"]:
            changes["optional"] = int(bool(raw["optional"]))
        if new == "answered":
            kind = "decision.answered"
            changes.update(answer=f["answer"], answered_by=f["answered_by"], answered_via=raw["answered_via"],
                           answered_at=raw["answered_at"] or now, status_at=raw["answered_at"] or now)
            if f["pick"] is not None:
                changes["pick"] = f["pick"]
        if f["outcome_evidence"] is not None:
            changes["outcome_evidence"] = f["outcome_evidence"]
    elif old == "open":
        for k, v in (("question", it.question), ("answer_how", it.answer_how), ("pick", f["pick"]),
                     ("target", f["target"]), ("options", json.dumps(f["options"]) if f["options"] else None),
                     ("optional", int(bool(raw["optional"])))):
            if v is not None and v != cur[k]:
                changes[k] = v
        # A sent context replaces the stored one with its source and mark (a drafted one gives way to the
        # asker's own); a payload without context keeps what is stored.
        if f["context"] is not None:
            ctx = {"context": f["context"], "context_source": f["context_source"],
                   "context_drafted": int(f["context_drafted"])}
            if any(cur.get(k) != v for k, v in ctx.items()):
                changes.update(ctx)
    elif f["answer"] is not None and cur["answer"] is not None and f["answer"] != cur["answer"]:
        # Answered again with other text: the answer stands, the new one is only recorded.
        stmts.append(ev("decision.follow_up", {"answer": f["answer"], "answered_by": f["answered_by"],
                                               "via": raw["answered_via"]}, once=True))
        return
    else:  # answered or picked_up, same status: fill what is still empty
        for k, v in (("answer", f["answer"]), ("answered_by", f["answered_by"]), ("pick", f["pick"]),
                     ("answered_via", raw["answered_via"]), ("answered_at", raw["answered_at"]),
                     ("outcome_evidence", f["outcome_evidence"])):
            if v is not None and cur[k] is None:
                changes[k] = v
    if not changes:
        return False
    sets = ", ".join(f"{k} = ?" for k in changes)
    stmts.append((f"update decisions set {sets}, updated_at = ?, seq = {SEQ} where reply_code = ?",
                  [*changes.values(), now, code]))
    stmts.append(ev(kind, {"from": old, **changes}))
    cur.update(changes)
    out["decisions_updated"] += 1
    return "status" in changes or "optional" in changes
