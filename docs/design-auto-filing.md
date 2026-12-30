# Auto-filing: unfiled items into tasks, epic-less tasks into epics (design)

Status: the owner's pick, 13 Dec 2026: file sure matches automatically with an undo, suggest the
rest. Public copy of a private design note: examples use the project key `DEMO` and repos `acme/*`.

## Why

Filing today uses keys only: a `[KEY-n]` prefix, one own-project key anywhere in the title, a task
ref in the title, a claim (`docs/design-lifecycle-connectors.md`). Most work carries none of these,
so on a real board most synced items sat in Unfiled and most open tasks of a project had no epic. A
typical miss: the PR "ERP screens keep header and filters while reloading (loading audit unit C)"
stayed unfiled although the task "DEMO ERP: screens keep header and filters while loading (unit C)"
is its work, and that task sat outside the epic "ERP inside the admin portal" although every other
ERP task of the project is in that epic.

This design widens the boundary of Part 2 of the lifecycle design ("filing uses deterministic links
only"): text similarity may now **suggest** a filing, and may **file** one only when the match is
sure. Loopboard stays records-only: the matcher writes filings and records, never dispatches work.

## What the owner sees

- **Unfiled**, per item: "Looks like DEMO-17 · <task summary>" with **File to DEMO-17** and **Not
  this**. Up to three suggestions per item, best first.
- **Tasks without an epic** (a section of Unfiled): "DEMO-17 → DEMO-E2 · ERP inside the admin
  portal" with **File** and **Not this**.
- **Filed automatically** (a section of Unfiled, last 14 days): each auto-filing with its score and
  why, and **Undo**.

Records whose words don't match are read for their meaning by the [filing reader](design-filing-reader.md), when that is on. It uses the same
suggestions, reasons and Undo, and the matcher leaves its suggestions alone.

## Matching (always within one project)

An item is only compared with tasks of its own project, and a task only with epics of its own
project. Items without a project, asks (`hermes-asks`), ignored and canceled items are never
matched. Nor is an unfiled Orca item that links a GitHub issue ([api.md](api.md#post-apiingest), `claims`), in the first 45
minutes after it arrived, whether or not that issue is on the board yet (GitHub issue #112), or an unfiled issue that one open Orca
item links (#99): the two belong on one task, and the item's next sync files them there. An item that is still unfiled after the 45
minutes is matched like any other. Ask tasks (with a `question`) and canceled tasks are never targets.

### Item → task

Candidates: the project's tasks that are not canceled and not asks, created at most 3 days after the
item's last activity (an old merged PR never matches a newer task).

**Exact signals.** Each points at one task:

| Signal | Example |
|---|---|
| The PR's branch names the task's key or one of its refs | `feat/demo-17-loading` |
| The PR closes an issue (`closes #12`, `fixes #12`, `resolves #12` in its body) of the same repo, and that issue is filed to the task | issue `acme/app#12` → DEMO-17 |
| Another PR of the same repo on the same branch is filed to the task (not `main`, `master`, `development`, `develop`, `dev`, `staging`, `production`, `release`) | two PRs from `perf/erp-loading` |
| Another tracker's key appears in the item's title and in the task's summary, refs or linked titles | `fix(OPS-88): …` |

The connector sends the branch and the closed issue numbers (never the body text, see Contract).

**Text score** (0..1). Words of the item title and of the task's text (summary plus the titles of
its linked items) are lower-cased, keys and numbers removed, stop words and conventional-commit
prefixes dropped, and lightly stemmed (`filters` → `filter`). Each word weighs its inverse
document frequency within the project, so a word every task of the project shares (the product
name) counts for little. With `a` = the weighted share of the item's words found in the task's text
and `b` = the weighted share of the task summary's words found in the item title, the score is
`2ab / (a + b)`.

**Identifier conflict.** Labels such as `angle A` / `angle B`, `batch 1` / `batch 2`, `plan 2` /
`plan 3`, `v4` / `v5`, short codes (`C17` / `C18`) and other trackers' keys: when the item and the
task both carry a label of the same family and share none of its values, the pair is a conflict and
is never filed automatically (it can still be suggested).

**Sure** (filed automatically) when either:

- exact signals point at exactly one task, with no conflict; or
- the best text score is ≥ 0.60, at least 0.30 above the second best, at least 3 words are shared,
  there is no conflict, and the item does not say itself that it belongs elsewhere (below).

**Belongs elsewhere** (GitHub issue #112). Words alone never file an item in these two cases; it is then a suggestion that says why.
An exact signal still files.

- **The task belongs to another issue.** The issues of a record are the issue it is, the one it links and those it closes; the issues
  of a task are those of its records. Both have one, and none is the same. A record of no issue is matched as before.
- **The item names another epic than the task has**, by an `Epic:` line in its text or the key its source sent. The epic the task gets
  in the same run counts. A task with no epic, and the line `Epic: none`, stop nothing.

**Suggested** otherwise: the best three tasks with an exact signal or a text score ≥ 0.30.

### Task → epic

Candidates: the project's epics that are not canceled and not done. Tasks considered: open
(todo, in progress or review, with at least one open link or none), no epic, not an ask.

- **Title word:** a word of the epic's title that appears in at least 3 of the project's tasks that
  have an epic, at least 80% of them in this epic.
- **Neighbours:** the 5 tasks with an epic whose text is closest to this task's (text score ≥ 0.15),
  each voting for its epic with its score.

**Sure** when exactly one epic has a title word the task carries and the neighbours give that epic
at least 60% of their vote. **Suggested** otherwise: the best three epics by
`(title-word share + neighbour share) / 2` when ≥ 0.30.

### What the text says

GitHub issue #91. Words that look alike rarely make a match sure. The text of a task's records often says more, and it
decides before the words do (`epic_evidence.py`). The strongest kind that is there counts:

| Evidence | Example | Sure |
|---|---|---|
| A record names the epic: a line of its text, or the key its source sent | `Epic: DEMO-E2` | yes, a closed epic too |
| The work was made for a request, or its pull request closes one, and that request's task is in an epic | `GitHub issue: #12`, `Closes #12` | yes |
| The request is part of another one, whose task is in an epic | `Part of #12` | only when that epic is also the best match by words, with a score of at least 0.50 |

Two epics at the same level, or an epic of another project, are never sure. Words that point elsewhere stay suggestions.
A number without a repository counts only when one request of the project has it.

**Fits no epic.** Some work belongs to no epic. A record says so with the line `Epic: none`, or a person says so on the task
page or through the API (`no_epic`). The task then reads "Fits no epic", misses nothing in the
[filing format](design-filing-format.md) and gets no suggestions, except from a line that names an epic. The matcher never
decides this itself. When a person says that the task does need an epic, a line in the source does not change that back.

Measured on a live copy, 28 Dec 2026, by hiding the epic of every task that has one. A request or a closed one: right in
5 of 5. Part of another, with the words agreeing: 26 of 26; the 0.50 was chosen on these same tasks, so expect some
mistakes on new ones. Without that limit it was 33 of 34, and without the words 43 of 49. Named: 169 of 195; the other 26 name the epic they were
made in, and later moved to a newer one.

An item filed to a task follows the task's epic, so a sure item → task plus a sure task → epic files
both in one run.

### Calibration (live copy, 13 Dec 2026)

Leave-one-out with the shipped matcher, in folds of 40, on items already filed to a task (475
items): the sure rule fired on 128 and named the filed task for 125 (98%); one of the 3 misses is
itself arguably misfiled by hand. On tasks already in an epic (635 tasks): the sure rule fired on 73
and named their epic for 69 (95%). The thresholds above are those of that run.

Dry run on the same copy (`worker/scripts/auto_filing_dry_run.py`, mode `auto`, no cap): of 1689
unfiled items with a project, 73 are filed automatically (all merged or done, so their history lands
on the task) and 11 open ones get suggestions; of 153 open tasks without an epic, 2 are filed and 54
get suggestions. The example PR above files to its task (0.78, sure) and the task to its epic.

## Where it runs

In the Worker's 15-minute cron, after the stall pass, under the `AUTO_FILING` variable:

| `AUTO_FILING` | Effect |
|---|---|
| unset or `off` | nothing (the default, so a deploy changes nothing) |
| `suggest` | suggestions only; sure matches are shown as suggestions marked *sure* (the shadow week) |
| `auto` | sure matches are filed, the rest suggested |

One run: seven selects (tasks, items, closing links, epics, records, the texts of tasks with no epic and of unfiled items that may name one, old epic keys), then write batches and one epic recompute.
At most 100 auto-filings per run. Suggestions are stored for open items and open epic-less tasks
only (what Unfiled shows); auto-filing also covers done items, so the history lands on its task.

## A pull request that names an issue

GitHub issue #110. The rules above file a record that has no task yet. When a pull request and the tracker's issue its title names (`fix(OPS-3): ...`)
each got a task of their own, because one of them came first, `named_issues.py` brings them together. It runs in the same cron, under the same variable.

- **Which.** Pull requests that are open, or moved in the last 14 days. Only their title counts (and the key the connector split off its front), never a
  text, and never the title of an issue that names another one.
- **Joined.** The title names exactly one issue the board knows, both tasks are in one project, and nothing below speaks against it. The newer task is
  merged into the older one, as in a merge by hand, with an Undo in Unfiled. A pull request with no task joins the issue's.
- **Only suggested**, with the reason: the title names two issues; the tasks are in two projects; the words before the key say that it is other work ("after
  OPS-3", "part 2 of OPS-3", a revert); the title names a third task; the pull request's task has another issue of the tracker, or another pull request
  that names one; each task was made for a GitHub request of its own; one was confirmed done by hand; both ask him a question.
- **Final.** An Undo, a "Not this" or a move by hand of either one: that pair is left alone from then on.
- At ingest and in the matcher above, a pull request whose title names two issues, or only refers to one, is no longer filed to the first of them.

`worker/scripts/named_pairs.py COPY.db` prints every pair it joins or suggests on a copy, to be read by hand before a release.

**On hold.** A pull request with the label `on-hold` waits on nobody. When all open pull requests of a task have it, the task asks nothing by itself: no
"Merge PR ...?", no "OPS-3 is assigned to you. What happens next?", no Merge button, and it says "PR #416 is on hold". A question an agent asks in words is still
asked. The label is the only signal: an old answer that says "hold" goes stale, and a label is taken off. It needs `[github] labels = true`.

## Records and undo

One table, `filing_suggestions`: subject (item or task), target (task or epic), score, rank, the
reasons, and a state:

| State | Meaning |
|---|---|
| `open` | a live suggestion; rewritten by each run |
| `auto` | filed by the matcher (actor `auto-file`, via `auto`; the `item.linked` or `task.updated` event carries `auto`, the score and the reasons) |
| `accepted` | the owner filed it from the suggestion |
| `dismissed` | the owner said "Not this", or moved the subject away from that target by hand |
| `undone` | the owner undid an auto-filing |
| `moved` | an auto-filed subject was later moved elsewhere by hand |

Rules:

- **Undo** puts the subject back where it was: an item back to Unfiled, a task back to No epic.
  It refuses (409) when the subject was moved since; the record then reads `moved`.
- **Never redone:** a subject that has any `auto`, `undone` or `moved` record is never filed
  automatically again; it can still get suggestions.
- **Not this** and **Undo** also stop that target from being suggested again for the subject.
- A human unlink (`POST /api/items/{id}/unlink`) or epic move (`PATCH /api/tasks/{key}`) records
  `dismissed` for the old target, so the matcher never files it straight back.
- Key rules at ingest (prefix, title key, refs, claims) run first and are unchanged.

## API

- `GET /api/filing-suggestions?project=` (read): open suggestions for items and tasks, and the
  auto-filings of the last 14 days.
- `POST /api/filing-suggestions/{id}/accept`, `/dismiss`, `/undo` (write).

## Contract (GitHub connector)

Two optional item fields, omitted when unset: `branch` (the PR's head branch, ≤ 200) and `closes`
(issue numbers the PR body closes, ≤ 20). The connector parses the numbers from the body and sends
only the numbers. It sends them only when `[github] filing_hints = true`, so the connector can ship
before the Worker that accepts them (an older Worker refuses unknown fields).

## Migration

`0008_auto_filing.sql`, expand-only: `items.branch`, `items.closes` (nullable) and the
`filing_suggestions` table. The live code before it never reads them.

`0036_no_epic.sql`, expand-only: `tasks.no_epic` (null: nobody has said, 1: fits none, 0: a person says it needs one).

## Release

1. Deploy (CI applies 0008 first; with `AUTO_FILING` unset nothing changes).
2. Set `AUTO_FILING = "suggest"` for a week; Unfiled shows suggestions, sure ones marked *sure*.
3. Set `AUTO_FILING = "auto"`; the first runs file up to 100 subjects each.
4. Turn on `[github] filing_hints = true` in the connector config so branches and closed issues count.

## Risks

- A wrong auto-filing: one tap to undo, and it is never redone. The shadow week (`suggest`) counts
  how often a sure match is accepted before `auto` goes on.
- Template titles (ad variants, numbered steps) look alike: the identifier conflict keeps them to
  suggestions.
- Cost: the run reads every non-canceled task and non-ignored item every 15 minutes, about what the
  stall pass already reads.
