# Lifecycle evidence: every stage of a task shows its proof (design)

Status: draft for the owner's review, 12 Dec 2026. The rules per stage, the strictness (flag and
nudge, nothing refused) and the code-vs-other split for Review are the owner's rulings; the open
questions at the end are not decided yet. Public copy of a private design: examples use the
project key `DEMO`, the owner login `owner` and repos `acme/*`.

> **Changed on 30 Dec 2026 (GitHub issue #107).** `design` and `plan` are one rule, `design_or_plan`: a design is enough, and a plan
> when there is no design. A task that fits no epic, or whose epic says that it is a collection of small fixes (`epics.collection`), needs
> neither. A task whose tracker issue is blocked needs no agent. The list left the owner's Inbox for a page of its own, For agents
> (`#/gaps`), because agents fill these gaps. docs/api.md has the rules as they are; the text below is the first design.

## Why

A task on the board says what stage it is in, but not what proves it. A task can sit in Todo with
no design or plan behind it, show In progress when no agent is working on it, or reach Review with
nothing to review. The owner wants each stage to carry its evidence, and to see at a glance where
it is missing.

On a real board at the time of writing (249 open work tasks, read-only count, the method in
"Dry count" below): every Todo task lacks a design and a plan link (the doc links designed earlier
were never built), 61 of 63 In progress tasks have no running agent linked, and 4 of 80 Review tasks
have nothing to review (no pull request or artifact linked).

## Boundaries

- **Records only.** Loopboard shows missing evidence and lists it; it never refuses a write, an
  ingest or a status move because of it, and it never dispatches, pings an agent or sends a
  message. Enforcement at dispatch (not starting work that isn't ready) stays in the assistant and
  the agent runners, outside this repo (see "Outside this repo").
- **Deterministic.** Evidence is a stored link: a linked item from a known source, or a doc link.
  No text matching, no guessing from titles or bodies.
- **Reuse.** Stages come from the derived task status in `derive.py` and the parked rule of the
  navigation design; agent and PR evidence come from items already linked to the task; design,
  plan and artifact evidence come from the doc links of the navigation design (built here).

## Stages

| Stage | A task is in it when | Evidence it needs |
|---|---|---|
| Backlog (idea) | open and parked: its epic's derived column is Backlog | `tracker`: a linked GitHub issue |
| Ready | derived status Todo | `design` and `plan`: doc links |
| In progress | derived status In progress | `agent`: a linked agent run |
| Review | derived status Review (including merged-not-live and awaiting confirmation) | code: `pr`, a linked pull request; other work: `artifact`, a doc link |
| Done, Canceled | derived Done or Canceled | none |

A task with no epic is never parked, so it starts at Ready. Unfiled items are not tasks and have no
stage; untriaged GitHub issues stay there as the triage inbox, as today.

**Which rules apply at a stage.** `tracker`, `design` and `plan` are durable: once a task needs them
it keeps needing them, so a Review task without a plan link is still flagged. `agent`, `pr` and
`artifact` are live: they are checked only at their own stage. (Whether older tasks get the durable
rules at all is open question Q1.)

## Each evidence type

| Rule | Satisfied by | Read from |
|---|---|---|
| `tracker` | a linked item of source `github-issues` (any status except ignored) | `items.task_id` |
| `design` | a doc link with role `design` on the task or on its epic | `doc_links` (new) |
| `plan` | a doc link with role `plan` on the task or on its epic | `doc_links` (new) |
| `agent` | an open linked item from an agent source: a Kanban card (`kanban`), an Orca worker (`orca`, `external_id` with a `/`), a Paperclip issue (`paperclip`, not an `approval:` item) | `items.task_id` |
| `pr` | a linked item of source `github` that is not canceled (open, draft, merged or live) | `items.task_id` |
| `artifact` | a doc link with role `artifact` on the task | `doc_links` (new) |

"Open" means `status_category` in `backlog`, `todo`, `in_progress`, `blocked` or `review`: a blocked
card is still the agent doing the work. Whether a parked Orca item without a running worker counts is
open question Q2. The `paperclip` source counts once its connector syncs (the code is merged, the sync
is not running yet); until then, and for a GitHub issue whose Paperclip issue sits on another task,
a task worked through Paperclip shows the `agent` flag.

A tracker issue counts only through the link: the issue connector already gives each triaged issue
its own task and files the pull requests that close it there, and a task made by hand gets its issue
by a title key (`[DEMO-12]` in the issue title) or a ref.

### Code work and other work

Review needs a pull request for code work and an artifact for other work (content, renders, ops).
The task says which:

1. `tasks.work_kind` (new, nullable): `code` or `other`, set by whoever files the task (the assistant
   sets it from the lane it sends the work to) or by the owner on the task page.
2. Unset: a task with any `github` link is `code`.
3. Unset and no pull request: unknown. In Review it needs either, and the flag reads "No pull request
   or artifact linked".

On the real board, 77 of the 80 Review tasks are code by rule 2 and 3 are unknown.

## Doc links (built here)

As in the navigation design: a `doc_links` table on epics and tasks.

| Column | Values |
|---|---|
| `subject_type`, `subject_id` | `epic` or `task`, and its id |
| `kind` | `note` (a path in the owner's notes, the argument of a wiki read tool) or `url` |
| `ref` | the path (ends in `.md`) or an `http(s)` URL, at most 500 characters |
| `title` | 1-200 characters |
| `role` | `design`, `plan`, `artifact`, `adr`, `research`, `other` |
| `added_by`, `added_at` | the writer's principal name, epoch seconds |

Unique by `(subject_type, subject_id, role, ref)`. The migration copies the epics' unused
`spec_url`, `plan_url` and `home_url` into it (roles `design`, `plan`, `other`) and drops nothing.

- **Write:** `PUT /api/doc-links` replaces the links one writer added to one task or epic:
  `{"subject": "DEMO-12", "links": [{"kind": "note", "ref": "designs/Checkout - Design.md",
  "title": "Checkout - Design", "role": "design"}]}`. Scope `docs` (a new token scope) or the owner's
  Access session; an empty list clears that writer's links. Links of other writers are untouched.
  Unknown subject: 404. It is not part of `/api/ingest`, which takes items only.
- **Read:** the task detail and `get_task` return `docs` (the task's links) and `epic_docs`; the epic
  detail and `get_epic` return `docs`. D1 stores paths, URLs and titles, never note bodies.
- Notes are linked by the assistant (from the plan it filed the task from, or from a note's
  frontmatter naming the task); the owner can add an artifact URL on the task page.
- **Task page form.** The Evidence block lists the task's doc links and has **Add link** (role, kind
  note or URL, title; a blank title is taken from the link). The role starts at the first missing doc
  rule, and a note path under `designs/` or `plans/` picks its role unless the role was chosen by
  hand. It writes through `PUT /api/doc-links` with the signed-in writer's own links plus the new
  one, so other writers' links are untouched. Only
  the writer's own links have a remove button; another writer's says who added it and that only they
  can remove it, and adding a link another writer already holds says so instead of saving. While the
  `agent` rule is missing, **This is mine** sets the task owner to `human:<login>` through
  `PATCH /api/tasks/{key}` (exempting it from `agent`), with an **Undo** back to the previous owner.
  After either action the task reloads and the app refreshes the board chip and the Evidence count.

## How the flag shows

**Task view.** Every task view (boards, lists, task detail) gains `evidence_missing`: the rules the
task fails at its stage, in the table order, empty when nothing is missing or the task is exempt.
The task detail also gains `evidence`:

```json
{"stage": "review", "missing": ["plan", "pr"],
 "checks": [{"rule": "tracker", "ok": true, "ref": "github-issues:acme/app#12"},
            {"rule": "design", "ok": true, "ref": "designs/Checkout - Design.md", "from": "epic"},
            {"rule": "plan", "ok": false},
            {"rule": "pr", "ok": false}],
 "exempt": []}
```

`checks` lists every rule that applies at the stage; `exempt` names the rules skipped and why
(`owner_work`, `no_repo`, `before_rules`).

**Board card.** One small muted chip, `1 missing` / `2 missing`, with the missing rules as its
tooltip. Not amber (reserved for waiting on the owner) and not the stalled red.

**Task page.** An **Evidence** block above Links: one row per rule that applies, a check mark and
the linked item or note, or the missing text below; exempt rows say why in muted text.

| Rule | Missing text |
|---|---|
| `tracker` | No tracker issue linked |
| `design` | No design note linked |
| `plan` | No plan note linked |
| `agent` | No agent linked to the running work |
| `pr` | No pull request linked |
| `artifact` | No artifact linked |
| `pr` or `artifact` (kind unknown) | No pull request or artifact linked |
| exempt `owner_work` | Done by the owner: no agent needed |
| exempt `no_repo` | This project has no repo: no tracker issue needed |

**Inbox.** A third tab, **Evidence**, next to Needs you and Unfiled: open tasks with missing evidence,
grouped by stage (Backlog, Ready, In progress, Review), each row with the key, summary, owner, what
is missing and how long the task has been in its stage, and a filter "who fixes it" (agent, owner).
The tab shows its own count; the Inbox headline count stays Needs you plus Unfiled (open question Q4).

**API.** `GET /api/evidence?project=&stage=&fixer=agent|human` (scope `read`):
`{"counts": {"backlog": 0, "ready": 0, "in_progress": 0, "review": 0}, "rows": [...]}`, rows sorted by
stage then oldest first, each with `key`, `summary`, `project_key`, `epic_key`, `stage`, `owner`,
`waiting_on`, `missing`, `since`. MCP tool `get_evidence_gaps` returns the same JSON. The fixer is
`human` when the task owner is `human:<login>`, else `agent`.

## Daily nudge

Loopboard sends nothing. The owner's assistant reads `GET /api/evidence` once a day with its read
token and:

- adds one line to the daily digest it already posts to the owner (counts per stage and a link to
  For agents › Evidence), plus the gaps on tasks the owner does himself, by key;
- fixes the gaps on agent-owned tasks itself in its daily triage, as a proposal the owner approves
  like other board writes: link the design and plan the task was filed from, file or link the tracker
  issue, link the card or worker that runs it.

So the owner is nudged once a day, and agent-owned gaps become the assistant's own to-do, not his.

## Outside this repo: enforcement at dispatch

Recorded so the evidence exists when work starts; none of it is Worker code.

- **Ready check before a card:** the assistant's Definition of Ready (goal and acceptance checks, no
  open questions, inputs linked, later approvals known) gains: the work has a Loopboard task, the task
  (or its epic) has a design and a plan link (the assistant writes them with `PUT /api/doc-links` in
  the same step), the card title starts with `[DEMO-12]` so the card links to the task as its agent,
  and `work_kind` is set from the lane (code lane `code`, content/render lane `other`).
- **Agent runners:** an Orca item for build work carries the task key in its title or gets its own
  task, so its workers link; a Paperclip issue is a ref of its task (connector Part 4).
- **Pull requests:** the title carries the task key, or the branch claims the card.
- **Ideas:** when an idea becomes a task, the assistant files or links a GitHub issue in the
  project's repo; triaged issues already make their own task.

## Exemptions

1. Done and canceled tasks (merged-away tasks are canceled).
2. Decision tasks: a task with a `reply_code` is a question for the owner, not a stage of work (74
   on the real board).
3. The owner's own work: a task whose owner is `human:<login>` skips `agent`, and only that rule.
4. Projects with no repo: `tracker` does not apply when the project has no `github` or
   `github-issues` item at all.
5. Tasks created before the rules started skip the durable rules, if Q1 goes that way (Worker var
   `EVIDENCE_SINCE`, epoch seconds; unset = every open task).

There are no per-task waivers in this version: a gap that is fine stays visible until its evidence is
linked or the task moves on.

## Dry count

Read-only, from live D1 (SELECTs only) and the repo's `derive.py`, with the exemptions above:

| Stage | Open tasks | Fail their own stage's rule | Fail any rule |
|---|---|---|---|
| Backlog | 11 | 11 (no tracker issue) | 11 |
| Ready | 95 | 95 (no design and plan: no doc links exist) | 95 |
| In progress | 63 | 61 (no agent linked; 1 owner task exempt) | 63 |
| Review | 80 | 4 (all awaiting confirmation: 3 with no links, 1 linked only to a card) | 80 |

Of the 61 In progress gaps: 35 tasks are linked only to a blocked GitHub issue (all in one project whose
agents run in Paperclip, not live yet), 18 only to an Orca item or its pull requests with no worker
running, 4 only to a draft pull request, and 4 have no links (moved by hand). With Q2's lenient rule
(any open agent-source link) the count is 43. The durable rules add 147 `tracker` gaps on tasks past
Backlog and 238 `design`/`plan` gaps, which is why Q1 exists.

## Risks

- **Noise on day one.** Every open task fails `design`/`plan` until links are backfilled; Q1 and the
  assistant's backfill proposal decide how loud the first week is.
- **Paperclip-run work** shows the `agent` flag until that connector is live.
- **Stale note paths** (a renamed note): the assistant's nightly drift check verifies that every
  `note` ref still resolves; Loopboard never reads the notes.
- **D1 cost.** Reads that show evidence add one `doc_links` select and one project-repo select; the
  ingest path does not load doc links, so its pinned call budget is unchanged.

## Open questions

- **Q1. Older tasks.** (a) all rules on every open task (all 249 flagged today); (b) recommended:
  durable rules only for tasks created after the rules start, live rules (`agent`, `pr`, `artifact`)
  for all (today: 0 / 0 / 61 / 4), with the assistant backfilling design and plan links on open tasks;
  (c) only the current stage's rule for every task (11 / 95 / 61 / 4).
- **Q2. What counts as the agent.** (a) only a running worker or card right now (61 flagged); (b)
  recommended: any open link from an agent source, including a parked Orca item and a blocked card
  (43); (c) also a draft pull request (39).
- **Q3. Small work.** (a) every Ready task needs both its own design and plan; (b) recommended: the
  epic's design and plan count for its tasks, and a `bug` needs only a plan (its issue may be that
  plan link); (c) a `plan` link alone always suffices.
- **Q4. Where gaps show in the Inbox.** (a) recommended: a third Inbox tab with its own count, not in
  the Inbox headline count; (b) the same tab, counted in the headline; (c) a sidebar list next to
  Stalled instead of an Inbox tab.
- **Q5. The nudge.** (a) recommended: one line in the existing daily digest, the assistant fixing
  agent-owned gaps through its triage proposal; (b) a separate daily message listing every gap; (c) a
  comment on each agent's own card or issue (a write to the source, so it would need its own OK).
