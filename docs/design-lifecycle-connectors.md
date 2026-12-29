# Lifecycle connectors: Orca items, PR auto-filing, GitHub issues, Paperclip issues (design)

Status: Part 1 (Orca items) approved by the owner, 12 Dec 2026. Parts 2-4 are proposals waiting on
the owner's decisions; they are recorded here so the plan can order them. Public copy of a private
design note: examples use the neutral project key `DEMO`, the bot name `helper` and repos `acme/*`.

## Why

The goal is that every stage of agent-run software work (ingest → triage → work → review → live) is
on the board, accurately. On a real board at the time of writing:

- Work tracked as items of an Orca bot (one item per deliverable, with its workers and PRs) was not
  on the board at all: 68 items, 22 open.
- 286 of the 475 PRs opened in the last 14 days sat in Unfiled (60%).
- GitHub issues (147 open in the watched repos) and Paperclip issues were not read at all.

Four parts close these gaps. Each ships and is checked on its own:

| Part | Worker change | Connector change |
|---|---|---|
| 1. Orca items | own tasks, claims, decision links | new `orca` connector |
| 2. PR auto-filing | a project key anywhere in the title; claims join any item | GitHub: card claim from the branch |
| 3. GitHub issues | none beyond 1-2 | GitHub: new `github-issues` leg |
| 4. Paperclip issues | own-task refs | new `paperclip` connector |

No part needs a D1 migration.

## Boundaries (all parts)

- Connectors only read their source and push through `POST /api/ingest`. No status, answer or
  comment goes back to the source, and nothing is dispatched or started. The Worker gets filing
  rules of the same kind as title refs, never dispatch or execution logic.
- Each source has its own ingest token bound to its source name.
- Filing uses deterministic links only. Text similarity, author or branch-word guesses are never
  used; an item without a link stays in Unfiled. (Widened 13 Dec 2026 by
  [design-auto-filing.md](design-auto-filing.md): a later cron run may suggest a filing by text, and
  file it only when the match is sure, with an undo.)
- A human or Hermes filing always wins: a rule only files an item that is new or `unfiled`.

# Part 1. Orca items (approved)

## 1.1 What the owner sees

- Each Orca item becomes one **task** in its project (No epic lane of the Tasks board). The Orca
  item, its **workers** and its **PRs** are the task's links, so the task's status moves by itself.
- The task's Decisions section lists the decision codes the item names (its open question and the
  ruling that started it). Needs you keeps one row per open decision, as before: the Orca item never
  adds a second row for the same question.
- An item whose project can't be worked out stays in **Unfiled**, with no task.

## 1.2 Reading Orca

Three read-only CLI commands, nothing else (the connector refuses any other argv):

| Command | Used for |
|---|---|
| `orca bot item list --bot <bot> --all --json --limit 100 [--cursor <c>]` | every item: status, question, wait, links (worker dispatches with state, agent, title and times; PR refs; URLs), times |
| `orca repo list --json` | Orca repo id → GitHub `owner/repo` |
| `orca orchestration worker-show --dispatch <ref> --json` | a worker's workspace → its Orca repo id; only for items with no PR or GitHub URL, and cached per dispatch |

`--bot` is required outside a bot's own chat (a cron shell has no chat identity). The CLI talks to
the local Orca runtime; when the runtime is down the run fails with one error line and the next run
catches up, since every run re-sends the full state. The child process gets `HOME`, `PATH` and
`LANG` only, never a Loopboard or GitHub token, and a 120 s timeout.

Free text read: title, description, done-means, the wait text, the question's first decision prompt
and its decision codes, worker titles. Never read: worker report bodies, item comments and events,
close notes. A repo's local folder is used only to read its `origin` remote, and is never sent.

## 1.3 Items and status

One Loopboard item per Orca item: source `orca`, `external_id` `<prefix>#<number>` (the prefix is the
bot name in lower case, pinned in config), title (a leading `[KEY-n]`/`[KEY-En]` files it, as for
cards and PRs), no url, `owner` `agent:<prefix>`, `last_activity_at` = the later of `lastActivityAt`
and `updatedAt`.

| Orca status | `status_category` | `waiting_on` | `blocked_reason` | `next_step` (≤ 200) |
|---|---|---|---|---|
| `planned` | `todo` | `agent:<prefix>` | | |
| `in_progress` | `in_progress` | `agent:<prefix>` | | `Worker running: <title>` while one of its workers runs |
| `waiting` | `in_progress` | `source:orca` | | the wait text |
| `needs_you` | `blocked` | `human:<owner>` | `needs_input` | the question's first decision prompt |
| `done` | `done` | | | |
| `canceled` | `canceled` | | | |
| anything else | the run fails with `unknown status: <s>`; nothing is posted | | | |

`waiting` is `in_progress`: the item has started and is parked on an automation, a reminder or
another PR, so a red blocked flag would be wrong. `needs_you` uses Loopboard's existing "blocked:
needs your input" flag. The question text is never sent as a Loopboard `question` (1.6).

**Workers as links.** Each worker dispatch of an item is one more item in source `orca`:
`external_id` `<prefix>#<number>/<dispatch ref>`, title = the worker's title, `owner` `agent:<prefix>`;
`working` → `in_progress`, `completed` → `done`, `failed`/`stopped` → `canceled` (out of the live
links). A running worker makes the task In progress, and stall detection sees worker activity.
Workers of an item with no project are not sent. Workers are posted before items.

**Who is named.** Until GitHub issue #103 a running worker's agent type, which is the program it runs in, stood as the name of
who does the work, so a bot's task read "Hermes is working on it". A worker belongs to its item's bot: the item, its workers
and their reports name `<prefix>` and nothing else. A task that was made from the item's GitHub issue keeps the issue's
waiter, so while a worker runs the board shows the worker's bot instead (`derive.worked_by`; [api.md](api.md)). A note goes to the item (`orca:<prefix>#<number>`), as before.

## 1.4 Project

First match wins:

1. **PR links:** each linked PR's repo through the GitHub connector's repo map (one map for both
   connectors); several PRs → the most common project.
2. **GitHub URL links** (issues, tree links): the same map.
3. **Workers:** each worker's Orca repo → `owner/repo` (Orca's recorded remote identity, else its
   upstream, else the folder's `origin` remote); the project most workers map to; a tie goes to the
   newest worker.
4. Otherwise no project: the item stays in **Unfiled** with no task until a later run finds
   evidence. Items are never filed by their chat siblings.

Config adds `[orca.repos]` (repos the GitHub connector doesn't watch) and `[orca.repo_aliases]` (a
repo's name in Orca → its name in the GitHub config, for a renamed repo: renaming the GitHub config
key would re-create every stored PR under a new id).

## 1.5 One task per Orca item

The Orca item sends `own_task`, its task text and `claims` (its PRs as `github:<owner/repo>#<n>`, its
workers as `orca:<id>`). For a new or `unfiled` item:

1. Existing links win: a title prefix or a task ref in the title.
2. **Join:** when every claimed item of another source that Loopboard knows is filed to one and the
   same open task in the item's project, none of them is `unfiled`, and that task was not made from
   another item of the same source, the item links to that task.
3. Else a **new standalone task**: summary = title, description = the Orca description (or
   `Created from orca:<id>`), done when = done-means (or the auto default), owner and waiting_on from
   the item.

Since GitHub issue #70 two links come first: the one Loopboard task page the item links, then the one GitHub issue it
links, in any project ([connectors.md](connectors.md#orca-items)).

On every run, each claimed item that is stored, `unfiled` and in the task's or the item's project is filed to the
item's task. One filed elsewhere is left there and counted (`claims_elsewhere`) so a task merge can
be proposed through the existing merge write. A partial overlap does not join.

While the Orca item is open and is its task's origin, the task's `waiting_on` follows the item's, so
Needs you and Stalled group it under the right waiter. It follows changes, not every sync: the task
takes the item's waiter when the item is new or its status, owner or waiter changed, and a waiter set
on Loopboard (by hand or by a housekeeping job) stands until then. The same holds for every source that
sends `own_task` (GitHub issues, Paperclip); without it a 15-minute sync undid each move (owner
ruling, 13 Dec 2026). When the item closes and the task stays open, a task that waited on the owner moves on to whoever its
open records name, once nothing on it is his to answer (GitHub issue #104; the rule is in [api.md](api.md)).

## 1.6 Questions and decision codes

Every Orca question is registered as a decision ask, which reaches Loopboard through the asks
connector with its own Needs you row. So:

- The Orca item never sends `question`. Its task waits on the human with the "blocked: needs your
  input" flag and gets no Needs you row of its own (a task waiting on a human with no stored question
  is left off the list).
- The connector sends the decision codes found in the question and the description
  (`decision_codes`). A decision with no task and no epic is linked to the item's task when it has no
  project, the same project, or a project it got only from the asks default (`link_how` `project`);
  it then takes the task's project. A decision filed to another project by any other means is not
  moved (`decision_link_refused`). The link reuses `link_how` `task`, and the `decision.linked` event
  names the Orca item.

## 1.7 Contract

Optional item fields, omitted when unset (other connectors' payloads don't change):

| Field | Type | Meaning |
|---|---|---|
| `own_task` | bool | a new or unfiled item with a project gets its own standalone task (1.5) |
| `task_description` | str ≤ 2000 | that task's description, used once at creation |
| `task_done_when` | str ≤ 300 | that task's done when, used once |
| `claims` | list ≤ 50 of `<source>:<external_id>` | items that belong to this item's task |
| `decision_codes` | list ≤ 20 of reply codes | decisions to link to this item's task |

New response counters: `own_tasks`, `claims_filed`, `claims_elsewhere`, `decisions_linked`,
`decision_link_refused`. The claims and decision selects run only for payloads that carry those
fields, so the 100-item D1 call cap of plain ingests is unchanged. No migration: tasks already have
`description`, `done_when`, `waiting_on` and `origin_item_id`; decisions already have `task_id`; the
link reuses an existing `link_how` value. Deploy the Worker before the connector sends the fields (an
older Worker refuses unknown fields).

## 1.8 Closed items and first import

`done` closes the item; its task shows Done once its other links are done too (a merged PR must be
live). `canceled` drops the item out of the live links; a task left with only closed-at-source links
shows "Its work was closed at the source." The first run sends every item Orca lists
(`--closed-days 0`); after that, a closed item whose `closedAt` is older than `closed_days` (30) is no
longer sent.

## 1.9 Running it

A no-agent cron every 5 minutes, silent on success, one error line on failure. The `orca` source's
stall threshold is 72 hours (about half of the open items had no activity for over a day, none for
over three days).

## 1.10 Dry run at design time

Read-only, nothing posted, every payload validated with the Worker's `IngestIn`: 68 items listed
across all pages and 68 sent, plus 115 workers; projects from PR links 28, URLs 2, workers 22; 16
items (4 open) would stay Unfiled; 43 PR claims would file Unfiled PRs to their Orca task; 3 items
overlap PRs already filed to other tasks (merge candidates); 0 joins.

## 1.11 Risks

- Orca output drift (a new status): the run fails loudly, as the Kanban leg does.
- A multi-repo item lands in its majority repo's project; human filing wins later.
- Unlinking a claimed PR sets it back to `unfiled` and the next run files it again (title refs behave
  the same); Ignore keeps it out.
- A bot rename changes ids; the prefix is pinned in config.

# Part 2. PR auto-filing (proposal)

Of the 286 Unfiled PRs: 8 carry a Loopboard key but not as the leading prefix (`feat(DEMO-E17): …`),
39 name a Paperclip issue (`fix(OPS-88): …`), 27 come from a Kanban card branch (`wt/t_xxxxxxxx`), 42
are linked from an Orca item, 8 close a GitHub issue, 9 are dependency bumps or releases, and 175
carry none of these.

| Rule | Delivered by | Unfiled PRs it files |
|---|---|---|
| F3: exactly one Loopboard key of the PR's own project anywhere in the title (task key → that task; epic key → a new task under it) | Part 2 | 8 |
| F4: branch `wt/t_xxxxxxxx` → the PR claims the card and joins its task once the card is filed | Part 2 | 6 (+21 when their cards are filed) |
| F5: an Orca item links the PR | Part 1 | 42 |
| F6: the PR closes an issue that has a task | Part 3 | 8 |
| F2: a Paperclip identifier that is a ref of the issue's task | Part 4 | 31 |

Together: 95 of the 286, and the filed share of the 475 goes from 40% to 60%. The rest have no
machine link; the forward fix is a convention (PR titles carry the task or epic key), not a guess.
Part 2 also widens the 1.5 join from `own_task` items to any item that sends `claims`.

# Part 3. GitHub issues (proposal)

- Own source `github-issues` with its own token: the reads treat every `github` link as a PR, so
  issues under that source would be asked about as PRs.
- A GraphQL leg of the GitHub connector (REST has no closing-PR references): open issues, plus those
  closed within 14 days. The issue body is never read (since the source-text release, only with `send_body = true`:
  docs/design-source-text.md).
- Status from the triage labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`,
  `wontfix`, plus `blocked`) and the assignee: closed completed → done; not planned or `wontfix` →
  canceled; `blocked` → blocked; `needs-info` → blocked (needs input) on the reporter (an outside
  reporter: `source:github`; an agent or the owner: the needs-info waiter, since agents file under
  the owner's login); `ready-for-agent` → todo on the assigned agent, else `source:github`;
  `ready-for-human` → todo on the assignee or owner; assigned → todo; otherwise backlog on the
  project's triage runner. Only `ready-for-human` puts an issue on the owner.
- Proposed: an issue asks for its own task once triaged or when a PR closes it; untriaged issues stay
  in Unfiled as the triage inbox. The issue claims its closing PRs, so issue and PR are one task.

# Part 4. Paperclip issues (proposal)

- Only routes proven side-effect-free, through a full-match allowlist: the company activity feed
  (`/api/companies/{id}/activity`), pending approvals, agents, and one issue's activity. The issue
  list and issue detail routes can run recovery revalidation and write, so they are never called. The
  only residual write is the API key's last-used time. (Since GitHub issue #19, `send_body = true` adds one more
  read-only route, the issues' chat bootstrap, for their descriptions: docs/design-source-text.md.)
- A read-only key issued by the owner. Paperclip keys carry no read scope of their own: a board key
  acts as its user, and agent key scopes (`standard`, `task_bridge`, `skill_test`) all allow writes.
  What makes a key read-only is its user: a separate user whose role in each mapped company is
  **Viewer** and who is not an instance admin is refused every write on company routes ("Viewer
  access is read-only"), approve and reject included. Viewer reads still run a GET's side effects,
  so the route allowlist stays, and a non-admin user does not see private issues or private
  projects. The feed has no "since", so the connector keeps a state file and flags a gap when a full
  page's oldest row is newer than the last one seen.
- Issue → item (source `paperclip`, `external_id` = the identifier), own task with
  `task_refs: [identifier]`, so the existing title-ref rule files every PR that names it. Pending
  approvals become ask items with their own Needs you row.
- Scope (every non-routine issue, or only issues a PR names, blocked issues and approvals) is decided
  after a dry run counts the volume.
