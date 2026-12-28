# Source text: tasks made from an item explain themselves

Status: done, 22 Dec 2026 (654f9ea, 113d2e0; GitHub issue #8, closed), with pull request bodies and Paperclip
descriptions (654951f; GitHub issue #19, closed).

GitHub issue #8. A task made from an item (an epic tag, a triaged GitHub issue, an Orca item, a filing)
used to get "Created from <origin>" as its description, the automatic done when and no goal, even when the
source carried a summary and a done-when. Now the task reads its goal, description and done when (shown under
"Done when") from the source's own text, and follows that text until a person edits the task (or the
rewrite pass of docs/design-writing-standard.md stores a plain rewrite).

## What the sources send

| Source | Text | How |
| --- | --- | --- |
| GitHub issues (`github-issues`) | the issue body | `body`, with `[github.issues] send_body = true` (adds `body` to the GraphQL query) |
| GitHub pull requests (`github`) | the pull request body | `body`, with `[github] send_body = true` (already in the listing; [below](#pull-request-bodies)) |
| Paperclip issues | the issue description | `body`, with `[paperclip] send_body = true` (one more read-only route; [below](#paperclip-descriptions)) |
| Hermes Kanban | the card body | `body`, with `[kanban] send_body = true` (already in `kanban list --json`, no extra read) |
| Orca items | the item's description and done-means; without a description, the text of the issue it links ([below](#a-task-that-shares-an-issue)) | `task_description` and `task_done_when`, as before (no change) |

A task made from a pull request takes the text of a linked issue before the pull request's own
([below](#a-task-made-from-a-pull-request)). Kanban results, summaries and comments, and Orca
comments and worker reports, stay unread.

Changed by issue #20 (planned 14 Dec 2026, `docs/design-task-page-f.md` § Nothing orphaned): with
`send_progress = true`, the Orca and Kanban connectors read the runner's own progress lines (the bot's comments
and worker report subjects; Kanban comments, completion and review summaries and block reasons), each cut to
its first plain sentence (at most 140 characters, ids, hashes and links removed), into a separate `progress`
field. They still never feed a task's goal,
description or done when.

`send_body` is off by default: a Worker older than this release refuses the unknown `body` field (422), so
switch it on only once this Worker is live.

### Pull request bodies

(GitHub issue #19.) The body is sent without the parts GitHub does not show at first: HTML comments (template
hints) and folded `<details>` blocks (a dependency bump's release notes, long logs). A pull request's checklist is
its review steps, so it never becomes the done when; an explicit "Done when" does.

The listing covers the pull requests updated within `lookback_days`. An open one that has been idle longer still
has an open task, so with `send_body = true` each run also lists the open pull requests older than that window (one
more request per repo, plus checks and reviews for each one that is not a draft) and sends them. Such a pull request
that the board has never seen is therefore stored too.

### Paperclip descriptions

The issue list and issue detail routes can write (recovery revalidation), so they are never called. One other route
carries the description and only reads: `GET /api/companies/<id>/issues/chat-bootstrap?ids=<up to 10 issue ids>`
(server image 2026.1207.0 and later). Its handler is documented as read-only in the server's source and skips the
writes the other issue reads make. This was checked in the deployed source, and by comparing the issue, recovery,
interaction and activity rows of 24 issues before and after a read: none changed. Check it again when Paperclip is
upgraded.

The answer also holds comments, runs and activity. The connector reads the issue's `id` and `description` and
nothing else. It is a large answer (about 70 KB per issue), so each description is read once: the state file
remembers that it was read (never the text), and an `issue.updated` row that names `description` makes the next run
read it again. At most 100 are read per run, open issues first. A payload without text keeps the text the Worker has.

## Storage

Migration `0014_source_text.sql` (expand-only):

- `items.body`, `items.done_means`: the item's latest source text (`body`, else `task_description`;
  `task_done_when`). A payload without text keeps what is stored. The text never goes into item events; an
  `item.updated` event says `text_changed: true` instead.
- `tasks.text_from_source` (0 or 1): 1 while the task's goal, description and done when are the source's.

## Reading the text (`loopboard/source_text.py`)

Plain rules, no model:

- **Done when**: Orca's done-means; else a `Done when` / `Done means` / `Acceptance criteria` /
  `Definition of done` / `Acceptance` heading (the lines under it) or label (`Done when: ...`, the rest of its line and the
  lines up to a blank one, so a list under it counts); else the body's checklist (`- [ ] x` becomes `- x`),
  except a pull request's.
- **Goal**: the first usable prose sentence of, in this order:
  1. a `Goal` / `Summary` / `Objective` heading or label, anywhere in the body;
  2. the intro (prose before the first heading, or under a leading `# Title`);
  3. a section that says what the work is (`What`, `What happens`, `What to build`, `Problem`, `Proposal`,
     `Bug`, `Task`, `User story`);
  4. a `Why` section;
  5. a `Problem: ...` label, anywhere;
  6. any other top-level section that is not about reviews, rulings, background, scope, files, tests,
     checks, constraints or the agent's run (sub-sections under `###` are details, not the goal).

  Run notes (below) never give the goal. Prose means: not a `Part of ...` line, a list, a block of
  `Key: value` lines, a link alone on its line or a code block. In an attribution line (`The owner approved on 14 Nov 2026 (thread 12):
  move the plan into the app.`) only the words after the colon count, and only when they are not a quote
  (`Owner, 14 Dec 2026: "cards are empty".` is skipped). A paragraph that opens with a
  note to the agent about its run (`Your earlier run already finished this card ...`, `Same file scope.`,
  `Do not run ...`, `Work in your worktree ...`, `Then add ...`) or with a path alone is skipped whole, and a
  sentence that only cites a ruling (`The owner's ruling R2 b (2 Jan 2026).`) or only places the card
  (`Part 2 of 3 of ...`, `Card 1 of 3 for ...`, `Follow-up to PR #12.`, `Dispatched by OPS-1.`) gives way to the next one. A
  body with nothing else has no goal: an empty goal is better than an instruction.

  A source with no body at all but its own done-when (an Orca item with a done-means and no description)
  takes the goal from the done-means: its first usable sentence, by the same rules. The done-means is the
  only text its owner wrote about the outcome; the item's title is already the task's title.
- **Description**: the body, trimmed, without the done-when block it gave (the page shows that block under
  "Done when"). Run notes, the sections a runner or reviewer puts on top of a card after it was
  written (`Review round N`, `Round N`, `SEND-BACK`, `Fix round`, `Resume note`, `Re-run note`,
  `Check fix`, `Owner rulings`, `Hermes rulings`; each runs to the next heading of the same or a higher
  level), move after the card's own text, so the 2000-character cut drops old notes rather than the brief.
  A body without run notes is unchanged.
- **Kanban card bodies over 16,000 characters** (the Worker's `body` limit): the Kanban connector moves the
  same run notes after the card's own text before it cuts (`contract.card_body`), so a card whose brief sits
  under many review rounds still sends its brief. A test keeps the connector's `RUN_NOTE` equal to the
  Worker's.
- Cuts match what a person's edit allows: goal 100 characters, description 2000, done when 300 (whole lines,
  then `- …`).

- **An `Epic:` line** (`Epic: DEMO-E2`, `Epic: none`) says where the work belongs
  ([design-auto-filing.md](design-auto-filing.md#what-the-text-says)). It is not shown as text.

A part the text lacks keeps its default ("Created from <origin>", the automatic done when, no goal). A body
that is only an older connector's `Created from <url>` counts as no text.

## Following the source until a person edits

- A task made from an item with text gets `text_from_source = 1`.
- A task still at its defaults (no goal, the "Created from" description, the automatic done when) holds nothing a
  person wrote, so the first ingest that sends its source's text fills it and sets `text_from_source = 1`, even
  when the task was made before the source had text.
- Each ingest of an item that sends text (and is not older than the stored row) recomputes its task's three
  fields; when one differs, one `task.updated` event (`from_source: "<source>:<external_id>"` and the new
  values) and the update are written. Same text, no write.
- `PATCH /api/tasks/{key}` that changes the goal, description or done when sets `text_from_source = 0`: the
  person's words win and the source no longer changes any of the three. Other edits (priority, labels,
  waiter) keep the task following. The edit's event records the flip (`text_from_source: {from: 1, to: 0}`), as
  the rewrite tool's does, so the task read can say since when (`stopped_following_source`) and the page says
  under the description that the text no longer follows its source, with the source's link.

## A task made from a pull request

A pull request is often linked to the issue it works on, and the issue says what the work is for. So a task made
from a pull request (its origin item is a `github` item) takes the text of its oldest linked `github-issues` item
that holds text, by the same rules as a task made from that issue, and follows it on each ingest of that issue,
until a person edits the task. Only the oldest linked issue counts, so two linked issues never take turns. While no
linked issue holds text, the task takes and follows the pull request's own body; once one does, the pull request's
no longer changes the task. The page's "no longer follows its source" note names that issue.

## A task that shares an issue

GitHub issue #91. An Orca item and the issue it links share one task. The task is often made from the item, and the
item often has a title and a done-means but no description, so the task said nothing while its issue did. Now
`task_fill.compose` takes each part from the first record that has it:

| Part | Taken from |
| --- | --- |
| Description | the item the task was made from, else its issue |
| Goal | the same record as the description; a description with no usable sentence takes the issue's goal |
| Done when | the item, else the issue. A task made from an issue with no done when takes that of the item made for it |

"Its issue" is the one the item links, or the only issue on the task. With several and no link, none is used. A task made
from an issue never takes another issue's text. The rule for pull requests above is unchanged.

Ingest does this when a record sends new text or gets its task. Every 15 minutes the cron does it for each open task that
still misses a part, so tasks from before this rule, and records that were linked later, are filled without a script. Only
a task that follows its source, or holds nothing but the defaults, is ever filled: what a person or the rewrite pass wrote stays.

## Backfill of older tasks

`worker/scripts/backfill_task_text.py` (one-off): tasks whose description still starts with "Created from"
get, from their origin item's stored text (for a task made from a pull request: its oldest linked issue with
text, else its own), only the fields still at their default; a task whose fields are then each its default or its source's
also gets `text_from_source = 1`. `--all` lists every task filled with its goal, and every task that keeps only
its "Created from" line with the reason (its source holds no text). Dry run by default (counts per source and 5 samples);
`--apply --out DIR` writes the undo file first and guards each update on the description it read; `--undo`
restores. `--texts FILE.json` gives text for items with none stored yet (a dry run before the first sync).

## Release order

1. Deploy the Worker (migration 0014 applies before the code ships; old code ignores the new columns).
2. Fast-forward the sync checkout, then set `send_body = true` in the Kanban and GitHub issues connector
   configs. The next sync stores each item's text, and new tasks and their updates take it.
3. Backfill: `--d1` dry run, then `--d1 --apply --out DIR` on the owner's OK.

Pull requests and Paperclip (GitHub issue #19) follow the same order with no migration and no backfill: once the
Worker with the pull request rules is live and the sync checkout has the connectors, set `send_body = true` under
`[github]` and `[paperclip]`. The next sync fills the open tasks that hold only the stub. An older Worker would let a
pull request's text and its issue's take turns, so the Worker goes first.
