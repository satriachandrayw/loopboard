# Filing format: one template for every epic, task and pull request (design)

Status: built, 13 Dec 2026. The owner's rulings: a template plus flags, nothing refused; the type comes
from labels and the commit prefix first, an AI pass for the rest. Public copy of a private design:
examples use the project key `DEMO`, the owner login `owner` and repos `acme/*`.

## Why

Agents file work however they like. Tasks land without an epic, without a done-when, owned by a
connector name, and recurring upkeep makes one new task per revision ("sync the triage routine with
live rev 13", then rev 16, rev 17) instead of linking to one standing task. Nothing tells initiative
work (new capability) from operational work (bugs, debt, chores, security), so neither can be counted.

## The template

Every new piece of work is filed in this shape. Loopboard flags a missing part on the row and counts it
in For agents › Format (`#/gaps?tab=format`); it never refuses a write, an ingest or a status move because of one.

**Task**

| Part | Field | Written as |
|---|---|---|
| Epic | `epic_key`, or `no_epic` | the epic the task belongs to, or that it fits none. In an issue or an agent's item: a first line `Epic: DEMO-E2` or `Epic: none` |
| Goal | `goal` | one short sentence on the outcome for the user or the business |
| Summary | `summary` + `description` | a one-line title, and a description of the problem, who it is for and what changes, in 2 to 5 short sentences (not the auto `Created from <url>` line) |
| Done when | `done_when` | 1 to 5 short outcomes that must be true, one per line, then one check at the end as the last line, `Check: ...` (not the auto `The linked work is live.`) |
| Owner | `owner` | `agent:<name>` or `human:<login>`, never a connector name (`github`, `kanban`, …) |
| Type | `change_type` | `enhancement`, `bug`, `tech-debt`, `chore` or `security` |

Goal, description and done when follow the writing standard (docs/design-writing-standard.md): plain
English written like a product manager's note, for the person who reads the board; the agent's specifics go
under a `Details:` line after the description.

**Epic:** a goal (`goal`, its first paragraph one short sentence), a design or a plan link (`spec_url` or `plan_url`, or `PUT /api/doc-links` role `design` or `plan`)
and a type (`change_type`). An epic that is a collection of small fixes says so (`collection: true`): it and its tasks need no design or plan.

**What is counted (GitHub issue #107).** Missing parts are listed and counted. Writing style (the writing standard, its closing check
included), an unnamed owner and an unsure type are notes for agents: beside the row, on the task and epic pages and in the API, never counted.

**Pull request:** its title carries the task key (`[DEMO-12] fix: …`, or `fix(DEMO-12): …`) or its body
closes the tracker issue (`Closes #12`). The commit prefix (`feat`, `fix`, `refactor`, `perf`, `chore`,
`docs`, `ci`, `build`, `security`) sets the type of the task it lands on.

**Recurring upkeep** (routine doc syncs, dependency bumps, periodic reports): one standing task per
routine, and every revision links to it (its PR names the standing task's key). A new task per revision
is flagged as a likely duplicate of the oldest task with the same summary.

The one-line rule agents carry: *File every Loopboard epic and task in the filing format (epic, goal, summary,
done-when, owner, type; epics add goal and a design or plan link; PRs carry [KEY-n] or a closes link;
recurring upkeep links to its standing task), with the text in plain PRD style (one-sentence goal, 2-5
sentence description, done when as 1-5 short outcomes, a `Check: ...` last line with the one check at the end,
specifics under `Details:`):
docs/design-filing-format.md and docs/design-writing-standard.md.*

## Change type

| Type | Class | Means |
|---|---|---|
| `enhancement` | Initiative | new capability or a visible improvement for users |
| `bug` | Operational | fixes something broken or wrong |
| `tech-debt` | Operational | improves code or infrastructure without changing what users get |
| `chore` | Operational | upkeep with no product change: bumps, docs, CI, routine syncs, backfills |
| `security` | Operational | fixes or hardens security |

The field is `change_type` on tasks and epics, with `change_type_source` and `change_type_confidence`;
the class is derived, never stored. It is separate from a task's `type` (`task` or `bug`) and from
`work_kind` (`code` or `other`, which picks the Review evidence rule), so none of the three can be
read as another.

Who sets it, strongest first:

1. **A person** (`manual`): the type picker on the task or epic page, or `change_type` in a write-API
   create or patch (the assistant sets it when it files work). Never overwritten; choosing **Auto**
   clears it and hands it back to the rules below.
2. **A label** (`label`) of a linked GitHub issue or pull request: `enhancement` (also `feature`),
   `bug`, `tech-debt`, `chore` (also `docs`, `documentation`, `dependencies`, `ci`), `security`. A
   security label wins; labels that name two other types give none. The GitHub connectors send labels
   with `[github] labels = true`.
3. **The commit prefix** (`commit_prefix`) of the oldest linked pull request that has one, else of the
   task's own summary (agents title Kanban cards and Orca items the same way): `feat` →
   enhancement, `fix` → bug, `refactor`/`perf` → tech-debt, `chore`/`docs`/`ci`/`build`/`style`/`test`
   → chore, `security` (or a `security` scope, `fix(security): …`) → security.
4. **The AI pass** (`ai`), for open tasks and epics no rule types: one Workers AI call per subject to the
   decision model `@cf/cloudflare/clef-flash` (a `choice` question over the five types plus
   `unclear`), the same model the assistant's coder-card router already uses for classification. Its
   probability is stored as the confidence; below 0.5 the tag ends in `?` and the row is flagged
   `type_unsure` so a person confirms it (the owner set the cut at 0.5 on 13 Dec 2026, D-6165: Clef spreads its
   probability over six choices, so 0.8 left most AI types unsure in the dry run). An `unclear` answer stores the best real type with its own low
   probability, so nothing is asked twice.

The cron (every 15 minutes) applies 2 and 3 on every run: a rule value replaces an AI value or an older
rule value when it differs, and a task whose rules stop applying keeps its type. It then runs the AI pass
on at most 25 subjects, only while the Worker variable `WORK_TYPE_AI` is `on` and the Workers AI binding
`AI` is configured (both off by default). Every change of the type writes a `task.updated` or `epic.updated`
event; a rule that keeps the type and only takes over who set it (an AI value a label confirms) updates the
source quietly, and the task page folds the pass's rows with the sync changes (issue #25).
Decision tasks (a question for the owner) get no type.

**Cost.** Clef-flash costs $0.038 per million input tokens and a task's text is capped at 2,000
characters (about 500 tokens): typing 1,000 tasks costs about $0.02. The text stays inside the
Cloudflare account that already holds the board.

## The format check

Computed at read time from the stored row (no extra D1 call on the task reads; one doc-links select on
the board for the epic cards):

| Kind | Rule | Missing when |
|---|---|---|
| task | `epic` | no epic, and nobody said that it fits none |
| task | `goal` | blank goal |
| task | `summary` | the description is blank or the auto line |
| task | `done_when` | blank or the auto line |
| task | `owner` | blank or a connector name |
| task, epic | `type` / `type_unsure` | no change type / an AI type below 0.5 |
| task | `duplicate` | flagged as a likely duplicate (below) |
| epic | `goal`, `design`, `plan` | blank goal, no design / plan doc link (or `spec_url` / `plan_url`) |
| task, epic | `goal_plain` | the goal (an epic's first paragraph) is not one short sentence (writing standard; an epic goal fits in 95 characters) |
| task | `description_plain`, `done_plain`, `check` | the description is not 2-5 short plain sentences; the done when is not 1-5 short outcomes; it has no `Check:` last line, on tasks filed since 16 Dec 2026 (writing standard) |
| pr | `key` | an open pull request names no key and closes no issue |

It applies to open work only: decision tasks, done and canceled work and tasks of canceled epics are
never flagged. `FORMAT_SINCE` (Worker variable, epoch seconds) limits it to work created after the
template started; unset, every open row is checked.

**Likely duplicates.** The cron compares task summaries inside a project after removing the commit
prefix, keys, `rev N`, every token with a digit and punctuation. An open task whose summary names a
revision (`rev 13`, `revision 4`, a bump, a version, a date, a week number) and names the same routine as
an older per-revision task (the same normalized summary, or at least 80% of the shorter one's routine
words, leaving out words such as `sync`, `live`, `routine`, `docs`, `group`) gets `likely_duplicate_of` =
the oldest such task (not merged away, not a decision task). The first revision is the standing task; a
design task that only mentions the routine is never the match. "sync backlog triage routine with live rev 13" and "sync
Owner - Backlog Triage to live rev 16" match; "Release Notes Triage rev 12" does not match the backlog
triage. The flag
clears by itself when the task is merged into the standing task or closed.

## Where it shows

- **Rows:** a small type tag on task cards, epic cards and the task and epic page headers (Initiative
  soft blue, Operational neutral, never amber or red), and a muted `N to file` chip whose tooltip lists
  the gaps. Unfiled pull requests and pull request links on a task carry the chip too.
- **Task and epic pages:** a **Change type** picker with where the value came from, and a **Format**
  row listing the gaps.
- **For agents › Format:** open tasks, epics and pull requests with gaps, newest first per kind, with their
  own tab count (not in the Inbox headline count). `GET /api/format` returns the same rows.

## Release

1. Deploy (migration `0010_filing_format.sql` is expand-only: nullable columns, nothing rebuilt).
2. Set `FORMAT_SINCE` to the deploy time in the private config and its CI secret copy, so only new work
   is flagged; older work keeps its gaps out of the count until the triage cleans it up.
3. Turn on `[github] labels = true` in the GitHub connector config once the Worker that accepts
   `labels` is live (an older Worker refuses the field).
4. Add the Workers AI binding (`"ai": {"binding": "AI"}`) and `WORK_TYPE_AI = "on"` to the private
   config and its CI secret copy, after reviewing the dry run's AI samples.
5. Point the agent skills that file work at this template (the one-line rule above).
