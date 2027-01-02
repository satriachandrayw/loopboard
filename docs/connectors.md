# Connectors

This page is about the connectors that send straight to the board. One that sends to the gateway is a program of its own in `sources/`:
see [moving.md](moving.md) and [contract.md](contract.md).

A connector reads one external source and pushes its items to Loopboard through
`POST /api/ingest`. Run one with `loopboard sync <connector> --config PATH`.

## Contract

- Abilities are read-only: `ABILITIES = ("read",)`. A connector never writes to its source.
- Find/fetch: list the source's items, then fetch the detail needed per item. A listing that fails or cannot be
  parsed fails the whole run and nothing is posted.
- One bad record costs only itself ([contract.md](contract.md)): a record with a missing or unexpected field, one whose own
  detail cannot be read, or one the Worker refuses (422) is skipped and the others are sent. A refused request is halved until
  the record at fault stands alone. The run fails when no record can be read, when more than 20 single reads fail or more
  than 20 records are refused, and at once on a refused login, a rate limit or a source that stops answering.
- Report: after every run the CLI sends a `run.report` ([contract.md](contract.md)) with the source's own token: good, partly
  good (with the skipped ids and reasons), or failed (with the error). It is best effort: a report that cannot be sent is one line
  on stderr and never changes the exit code. A dry run sends none.
- Map: each source record becomes an `Item` (`source`, `external_id`, `title`, `url`,
  `status_category`, `raw_status`, `owner`, `waiting_on`, `blocked_reason`, `next_step`,
  `project_key`, `epic_key`, `task_key`, `last_activity_at`, `merged_at`, `live_at`, and for asks
  `question`, `answer_how`, `reply_code`).
- `last_activity_at` is the newest activity timestamp the source offers, as ISO 8601 with `Z`
  or an offset. Ingest skips a payload older than the stored value.
- Upsert-only: a listing never cancels, unfiles or deletes an item that is absent from it.
  A non-zero exit or unparseable output posts nothing.
- Free text (comments, summaries, results, block reasons) is never read or sent. The exceptions: the
  asks file, whose question text is the point of the connector; Orca item descriptions and done-means;
  with `send_body = true`, GitHub issue and pull request, Kanban card and Paperclip issue bodies, from which the Worker reads the
  task's goal, description and done when ([design-source-text.md](design-source-text.md)); and, with
  `send_progress = true`, the runner's progress lines (below); with `send_beat = true`, the short note of an
  agent run's heartbeat (below).

### Progress lines (`send_progress`)

With `[orca] send_progress = true` or `[kanban] send_progress = true` (default `false`), an item carries
`progress`: lines on the runner's own record, newest first, each `{ref, at, by, kind, text}`. Every sync sends the newest 5, and
before them every line that is new since the last good run, in as many payloads as it takes, oldest first. Lines of the same
second keep the order of their source (GitHub issue #94)
([design-task-page-f.md](design-task-page-f.md) § Part A; ingest field in [api.md](api.md#post-apiingest)).
A Worker older than the progress release refuses the key (422 on the whole request), so switch it on only
once that Worker is live. With the switch off the payloads are byte-for-byte what they were.

Every text goes through the plain-line rule (`plainline.plain_line`): the first paragraph with markdown
emphasis and leading `#`, `>` and `-` dropped and its lines joined; links (with their brackets), ` as <hash>`, ` at <hash>`,
bare hex hashes of 7 to 40 characters with a digit, `ctx_<hex>`-style tokens and `<hh:mm> UTC` times removed;
the first sentence kept (up to `. `, `! ` or `? `; a full stop after `e.g`, `i.e`, `etc`, `vs`, `approx`, `cf` or a
single capital letter, as in an initial, does not end it); cut to 140 characters at a word boundary with `…`. A line
left empty is skipped. A runner that writes one plain sentence first passes through unchanged.

Every sync re-sends the lines it holds; the Worker stores a line once per item and `ref`. The Orca connector sends every
line written since its last run, not only the newest ones ([Every comment arrives](#every-comment-arrives)).

#### The owner's own lines (`[orca] send_own_comments`)

With `[orca] send_own_comments = true` as well (default `false`; it needs `send_progress`; GitHub issue #9), the
owner's own comments and answers on an Orca item ride beside the bot's lines, as his lines: `by` is
`human:<general.human>`, `kind` `comment`, newest 5 of his beside the bot's newest 5 (so a payload holds at most 10).
A comment goes through the plain-line rule as written. An answer to a question (an owner comment whose event
`answers` a bot question) reads as the answer he gave, not as Orca's `<question> (D-12) → <answer>` wrapper: one
line per question it answers, his words through the plain-line rule, then the code it answers in brackets
(`Push now (D-12)`), with `ref` `answer:<event id>` (`answer:<event id>:<code>` when one answer covers several
questions). An answer with no such wrapper is one line naming the codes of the question it answers (the cache
keeps the codes of each item's newest 20 questions, so an answer read on a later sync still names them). The
Worker hides an answer line whose codes all have an answered decision on the same task, since the decision row
already shows it.

A Worker older than this release refuses more than 5 lines per item (422): switch it on only once that Worker is
live. On the first sync with the switch on, each item's history is read once again (lines already stored are
stored once); after that a quiet sync reads nothing. With the switch off, the payloads and the cache are
byte-for-byte what they were.

#### His answers close their decisions (`[orca] send_answers`)

With `[orca] send_answers = true` as well (default `false`; it needs `send_own_comments`; loopboard#58), each
answer of his to a coded question on an item also rides as `decision_answers` (`{code, text, at, by, ref}`, oldest
first, the newest 20 the cache keeps): his words whole (not the one plain line), the code from the `→` line, or
the question's one code when the answer has no `→` lines (an answer to a question with several codes and no `→`
lines names no code and is not sent). The Worker answers each matching Hermes ask that is still open on the board
([Ingest](api.md#post-apiingest)), so the board never asks him again what he answered on the item. Each sync sends
the kept answers again; a decision already answered is left as it is. A Worker older than this release refuses
`decision_answers` (422): switch it on only once that Worker is live. On the first sync with the switch on, each
item's history is read once again. With the switch off, the payloads and the cache are what they were.

#### Decisions asked in an item's own chat (`[orca] send_chat`)

With `[orca] send_chat = true` (default `false`; LOOPBOARD-181), each item whose Orca chat no other item of the bot
shares sends that chat's id as `own_chat`. Uniqueness is counted over every listed item, closed long ago or not: a
project's main chat, where many items were made, names no single item and is never sent; a worker item never sends
one. The Worker links each decision asked in that chat (`asked_in` `orca_chat` with the chat as its reference) to
the item's task while it is open, or when it was asked within the last day ([Ingest](api.md#post-apiingest)); a
decision that has a card keeps it. No extra Orca call: the chat comes with the item list. A Worker older than this
release refuses `own_chat` (422): switch it on only once that Worker is live. With the switch off, the payloads
are what they were.

#### Questions asked without their code (`[orca] send_uncoded`)

With `[orca] send_uncoded = true` (default `false`; needs `send_answers`; loopboard#108), a question that names no code anywhere rides as
`uncoded_asks`, with its choices and his answer, for two days after the question or its answer, and while the item waits on it. The Worker finds its
coded twin ([Ingest](api.md#post-apiingest)). A Worker older than this release refuses the field (422): switch it on only once that Worker is live. On
the first sync with the switch on, each item's history is read once again.

### Heartbeats (`send_beat`)

With `[orca] send_beat = true` or `[kanban] send_beat = true` (default `false`), an item of an agent run carries
`beat_at`, the run's newest sign of life, and `beat_note`, the short note it carried (at most 120 characters)
([design-task-page-f.md](design-task-page-f.md) § The heartbeat marker; ingest fields in
[api.md](api.md#post-apiingest)). The task page reads them into one marker: `Working` (a beat under an hour old),
`Quiet <age>` (a run still active with no beat for over an hour) or `Not working`. Loopboard only reads beats the
runners' own records already hold; it never starts or pings a run. A Worker older than the heartbeat release
refuses the keys (422 on the whole request), so switch it on only once that Worker is live. With the switch off
the payloads are byte-for-byte what they were. The summary line adds `beats`, the number of items that carry one.

- **Kanban:** a card's newest `heartbeat` event is its beat (every card that ever beat sends it, so a stopped one
  says when it last beat). A running card also sends the newest heartbeat note of its current run (the run
  starts at its newest `claimed` event), through the plain-line rule and cut to 120 characters. With `events_db`
  the same one read-only query also selects the heartbeats' payload (only their `note` is kept).
- **Orca:** each working dispatch (its newest follow-up, `latest`) is read with `orca orchestration worker-show
  --dispatch <ref> --json` on every sync; a settled one is never read for it, and one read per dispatch per run
  serves both its repo and its beat. A live worker (`liveness` `live`) beats at its `lastActivity` (`just now`,
  `<n>m ago`, `<n>h ago`, `<n>d ago`), or at the collection time while it waits on its own background command.
  Orca reports an idle terminal as live, so liveness alone is never a beat. A worker that is not live sends no
  beat (the Worker keeps the last one, so the run turns Quiet). The note is the dispatch title, cut to 120
  characters; the worker's own progress note is never read. A settled dispatch beats at its `settledAt` (already
  in the item list, so no read) with no note, so a stopped run says when it stopped. The Orca item carries the
  newest beat of its dispatches.
- **Orca idle at its prompt** (GitHub issue #26): a live worker whose `activity` is `idle` has ended its turn and
  waits for input from its coordinator or the owner. It still beats at its `lastActivity`, so `last beat <time>`
  stays true, and also sends `beat_idle = true`, so the task reads `Not working · last beat <time>` instead of
  turning `Quiet` after an hour. Mid-step (`working`, or `working, but ...`), waiting on its own background
  command, or not live: no `beat_idle`, so a gone or silent mid-step worker still turns `Quiet`. The Orca item is
  idle only when every working dispatch of it is. Same `worker-show` read, no extra call. A Worker older than the
  idle release refuses `beat_idle` (422 on the whole request), so switch `[orca] send_beat` on only once that
  Worker is live.

### Scheduled waits (`send_wait`)

With `[orca] send_wait = true` or `[kanban] send_wait = true` (default `false`), an item that waits on its source
carries `wait: {"until", "event"}`, its next wake and what can wake it sooner (GitHub issue #7,
[design-waiting-label.md](design-waiting-label.md); ingest field in [api.md](api.md#post-apiingest)). The board
then shows `Waiting: <what> · next check <when>` and keeps the stalled flag off while a check is booked. Nothing
booked is an empty wait (`{"until": null, "event": null}`). A Worker older than the wait release (migration 0020)
refuses `wait` (422 on the whole request), so switch it on only once that Worker is live. With the switch off the
payloads are byte-for-byte what they were. The summary line adds `waits`, the number of items that carry one.

- **Orca:** only when an item is Waiting, `orca automations list --json` is read once per run. Each Waiting item
  (one with no project too: filed by hand, it still has a task) joins its active automation links (`{kind: "automation", ref, active: true}`) to that list by id:
  the nearest future due time (a one-time wait's `once.by`, else a repeating one's `nextRunAt`; disabled ones left
  out) is `until`, and that automation's event trigger is `event` as a short phrase (`checks of #459`, `review of
  #12`, `merge of #12`, `a comment on #12`). With only past due times (an automation that has not run yet) the
  newest one is sent, so the Worker can call it overdue. An automation's `prompt` and `name` are never sent. The
  item's `next_step` becomes its wait note, whole (loopboard#133): cleaned as a plain line is (links, hashes and
  tokens out) but with every sentence, `Automation 'X' runs …` read as X, without a closing full stop. One longer
  than 200 characters ends on a word with `…`.
- **Kanban:** a `scheduled` card sends its `scheduled_until` (already in `hermes kanban list`, no extra read) as
  `until`; other cards send no wait.

## Ingest payload

```json
{"source": "kanban", "items": [{"external_id": "7", "title": "Task 7", "url": null,
  "status_category": "todo", "raw_status": "todo", "owner": "agent:builder",
  "waiting_on": "agent:builder", "blocked_reason": null, "next_step": null,
  "project_key": "DEMO", "last_activity_at": "2025-11-12T09:00:00Z"}]}
```

At most 100 items per request; the runner splits larger listings. `epic_key` and `task_key` are
omitted when unset so ingest keeps any existing filing; `question`, `answer_how` and `reply_code`
are omitted when unset, so Kanban and GitHub payloads are unchanged. Open items need `waiting_on` of the form
`agent:<name>`, `human:<name>` or `source:<name>`. The response is
`{"accepted","created","updated","skipped_older","unknown_epic","linked_task","auto_tasks","unknown_task","ask_tasks"}`.
A token bound to another source gets 403.

## Linking by title prefix and refs

Both connectors read a task or epic key from the start of a title (a Kanban card title or a GitHub
PR title) in square brackets. The title must match
`^\s*\[([A-Z][A-Z0-9]{1,9}-(?:E[0-9]+|[0-9]+))\]\s*(.+)$`: a task key (`DEMO-12`) becomes
`task_key`, an epic key (`DEMO-E5`) becomes `epic_key`, and the prefix is stripped from the stored
title (before the 300-character cut).

| Title | `task_key` | `epic_key` | Stored title |
| --- | --- | --- | --- |
| `[DEMO-12] Add checkout retry` | `DEMO-12` | none | `Add checkout retry` |
| `[DEMO-E5] Add checkout retry` | none | `DEMO-E5` | `Add checkout retry` |
| `  [DEMO-E12]Fix login` | none | `DEMO-E12` | `Fix login` |
| `Add checkout retry [DEMO-12]` | none | none | unchanged |
| `fix: [DEMO-E5] retry` | none | none | unchanged |
| `[demo-e5] Add checkout retry` | none | none | unchanged |
| `[DEMO5] Add checkout retry` | none | none | unchanged |

A title may have line breaks after the key (GitHub issue #95). Only the leading position becomes a prefix key, and lowercase or malformed keys are ignored. A key
elsewhere in the stored title (`Add checkout retry [DEMO-12]`, `fix: [DEMO-E5] retry`) is left to the
Worker's title-key step (step 3 below). The title is the only source of a key: bodies, descriptions,
labels and comments are never read.

Ingest links a new or still `unfiled` item, in this order:

1. `task_key` names a task → linked to it. A task merged into another resolves to the survivor.
2. Else a **ref** of an open task in the item's project (another tracker's key, say `OPS-8001`)
   appears in the title as a whole token → linked to that task. `fix(OPS-8001): retry` matches
   ref `OPS-8001`; `OPS-80` does not match inside `OPS-8001`, and refs of other projects never match.
3. Else the title holds **exactly one** key of the item's own project anywhere, as a whole token
   (`fix(DEMO-12): …`, `feat: … (DEMO-E5)`; a repeat is one key, other projects' keys are ignored)
   → a task key links that open task, an epic key makes a task under that open epic as in step 4.
   Zero or several keys, or an unknown or canceled one, → no match.
4. Else `epic_key` names an open epic → a new task is made under it from the item (summary = title,
   goal, description and done when from the item's source text when it sent some, else no goal,
   description `Created from <url or source:external_id>` and done when `The linked work is live.`;
   owner = the item's owner or the source) and the item is linked to it.
5. Else the item stays Unfiled.

A linked item takes the task's project and epic. An existing filing always wins: an item a human
or Hermes filed under an epic, as standalone or as ignored keeps it, even if its title later
carries a key or a ref. Unknown keys never fail the sync: an unknown or canceled epic counts in
`unknown_epic`, an unknown or canceled task in `unknown_task`. `linked_task` counts items linked by
key or ref, `auto_tasks` the tasks made from epic tags, `title_key_links` the items step 3 linked.

## Hermes Kanban mapping

Timestamps from Hermes are epoch seconds and are emitted as UTC ISO. `last_activity_at` is the
newest of created, started, completed and every event time. `owner` is `agent:<assignee>` or
null; `next_step` is always null. Tenant maps to `project_key` through `[kanban.tenants]`.

| Status | Category | `waiting_on` |
| --- | --- | --- |
| triage | todo | `human:<human>` |
| todo, ready | todo | `agent:<assignee>` (`source:kanban` if unassigned) |
| running | in_progress | `agent:<assignee>` |
| review | review | `human:<human>` |
| blocked, newest blocked event kind `needs_input` | blocked | `human:<human>` |
| blocked, any other kind | blocked | `source:kanban` |
| done | done | null |
| archived | canceled | null |

A card with an unknown status is skipped.

The title is truncated to 300 characters. An assignee that does not match the worker name
pattern (`[A-Za-z0-9._-]{1,64}`) is treated as unassigned: `owner` is null and `waiting_on` falls
back to `source:kanban` where it would have been the agent.

With `send_progress = true` (it needs `events_db`; without it the run stops with exit 2,
`[kanban] send_progress needs events_db`), the same one read-only query also returns the cards'
`task_comments` (`id`, `author`, `body`, `created_at`), the `summary` of `completed` and `review_requested`
events and the `reason` of `blocked` events. Each card sends as lines: comments (`ref`
`comment:<id>`, `by` the author, the `default` profile as `hermes`, `kind` `comment`), summaries (`ref`
`event:<id>`, `by` the assignee, `kind` `result`) and block reasons (`ref` `event:<id>`, `kind` `blocked`; a
reason that is a bare code such as `initial_status` is skipped). The `result` column and every other payload
are never read; heartbeat notes only with `send_beat` ([Heartbeats](#heartbeats-send_beat)).

**Every line arrives** (GitHub issue #92), by the rule Orca has ([below](#every-comment-arrives)):
- The cache (`[kanban] cache`, default `kanban-cache.json` beside the config) keeps for each card the last comment and the last
  event that the board has. A sync sends all that came after them, oldest first, then the newest 5 as always.
- The cache moves on only once the board has taken the run. After a failed run the next one sends the same lines again, and the
  board stores each once. A refused card holds back only its own lines. A dry run writes no cache.
- **Without a cache** (the first run with this rule, or a lost file) the connector asks the board with an empty request when the
  last good run was (`last_good_at`, [api.md](api.md#post-apiingest)) and sends what was written since one hour before that. A
  board that never had a good run gets every line. An older Worker does not answer it: then only the newest 5 go and no place is
  kept, so nothing is lost by updating the connector first.
- **In one second** a comment stands where Kanban's own `commented` event stands among the card's events.

**Bringing back lost lines** is a step to run by hand: `loopboard sync kanban --lines-since DAY`, with `--dry-run` and
`--on-board FILE` to count first, as [for Orca](#every-comment-arrives). It has no undo.

Known limitation (parked): items are keyed by `(kanban, task id)`, so syncing two Kanban boards
whose task ids overlap makes them collide and overwrite each other. Sync one board per Loopboard
instance until board-qualified ids are added.

## GitHub pull requests

```
loopboard sync github --config PATH [--dry-run]
```

Lists the pull requests of each repo in `[github.repos]`, most recently updated first, skips those not updated within `lookback_days` (default 14), and posts them as source `github`. The listing is paged (`per_page=100`, `page=1, 2, …`) until a page is empty or shorter than 100, or the last PR on a page was updated before the cutoff (`now - lookback_days`). A repo that would need more than 20 pages (2,000 PRs) fails the run, which posts nothing. The GitHub token comes from the variable named by `[github] token_env`; the Loopboard token from `[loopboard] token_env`. Neither is printed. `[github.agents]` maps a PR author login to an agent name; `[github.live_branches]` lists, per repo, base branches whose merges are live.

| PR state | Column | waiting_on |
|---|---|---|
| draft | In progress | `agent:<mapped author>` (unmapped: `source:github`) |
| open, any completed check-run failed (failure, timed_out, cancelled, action_required, startup_failure) | Review | `agent:<author>` (unmapped: `source:github`) |
| open, any check-run not completed | Review | `source:CI` |
| open, latest review of any reviewer is CHANGES_REQUESTED | Review | `agent:<author>` (unmapped: `source:github`) |
| open, a conflict with its base branch, or a failed commit status | Review | `agent:<author>` (unmapped: `source:github`) |
| open, a commit status still running | Review | `source:CI` |
| open, otherwise | Review | `human:<human>` |
| merged | Review (merged, not live) | `human:<human>` |
| merged into a `live_branches` base | Done (`live_at` = `merged_at`) | `human:<human>` |
| merged elsewhere, and a `live_branches` branch contains the merge commit (D23a) | Done (`live_at` = the release PR's `merged_at`) | `human:<human>` |
| closed, not merged | Canceled | none |

Every merged PR is sent with `status_category = review` and `raw_status = merged`; the Done rows above
are what the Worker derives (D19/D23): a `review` item with both `merged_at` and `live_at` counts as
done everywhere (board, progress, Unfiled), and deploy evidence posted later (`POST
/api/items/{id}/deployed`) only sets `live_at`. So the stored `status_category` alone does not say
whether a PR is open: count the `category` field of `GET /api/unfiled` (which lists only open items by
default), not raw D1 `status_category`.

Card claim: a PR whose head branch is exactly `wt/t_<8 hex>` (the worktree branch of a Hermes Kanban
card) sends `claims = ["kanban:t_<8 hex>"]`; any other branch sends no `claims` key. Ingest then
joins the PR to the card's task once the card is filed, and a PR filed by its title key files its
still-unfiled card there too (see [api.md](api.md#post-apiingest), `claims`). At ingest the branch is
the only link: a PR with no deterministic link stays Unfiled until the auto-filing run matches it.

Text: with `[github] send_body = true` each PR also sends its `body` (from the listing, no extra request) without
HTML comments and folded `<details>` blocks, cut to 16,000 characters. A task made from the PR that holds only its
`Created from ...` line then shows that text, unless a linked issue holds text
([design-source-text.md](design-source-text.md#a-task-made-from-a-pull-request)). The run then also sends every open
PR last updated before the window, so an idle one's task gets its text too: one more listing call per repo
(`state=open`, oldest first), plus checks and reviews for each one that is not a draft. Default off.

Filing hints: with `[github] filing_hints = true` each PR also sends `branch` (its head branch, when at
most 200 characters) and `closes` (the issue numbers of the same repo its body closes: `closes #12`,
`fixes owner/app#12`, `resolved #12`; at most 20). The hints are only those numbers; the body itself
is sent only with `send_body`. The auto-filing run uses them ([design-auto-filing.md](design-auto-filing.md)). Default off:
turn it on only once the Worker that accepts the fields is live (an older Worker refuses them, 422).

Labels: with `[github] labels = true` each PR (from the pulls listing, no extra request) and, in the
`github-issues` leg that reads the same config, each issue also sends `labels` (its label names,
stripped, at most 20 of at most 50 characters; a PR with none sends `[]`). The Worker's change type
rules read them ([design-filing-format.md](design-filing-format.md)). Default off: turn it on only once
the Worker that accepts `labels` is live (an older Worker refuses it, 422).

### Not live yet

With `[github] not_live = true` (GitHub issue #119) the run also sends whatever is not on a live branch, however old, and each PR says how it
stands to its repo's release (`release`, [api.md](api.md#post-apiingest)). It replaces the D23a check above. Default off: an older Worker
refuses the field (422), so deploy the Worker first. An older Worker is noticed before anything is read, and the run then fails with the reason.

- **Whose release.** `release.project` is the project of the repo in `[github.repos]`. Routing rules and filing do not change it.
- **Development branches.** `development`, and the repo's default branch when it is not a live one. For another name:
  `[github.development_branches]` with `"owner/app" = ["next"]`. A repo without the branch costs one compare call that finds nothing.
- **What waits.** The run compares each development branch with each live branch (as in D23a). A merged PR waits when its merge commit
  is among the commits no live branch has. When the oldest of those commits is older than the window, the closed PRs into that branch are
  listed back to that commit.
- **How an old one turns live.** Nothing is kept between runs. The run first asks the board which PRs it holds as open or not live
  (one request to `/api/ingest` without items) and reads those that are not in its lists, one call each. So one released after months, or closed
  while the sync was down, is right after the next run. Its `live_at` is the merge of the first PR into a live branch after it.
- **Open release.** An open PR from a development branch into a live one holds everything that waits there. One from another branch, such as
  `release/1.4`, holds the waiting PRs whose merge commit is among its commits.
- **Merges back.** A PR from a live branch into another is `back_merge`. So is a merged one from a branch of any name when each commit it
  brought is a merge or already live. A squashed one from another branch cannot be recognised and counts as a normal change.
- **Merged into another PR's branch.** It goes with that PR (`carried`) until that is live. Without one it is `elsewhere`. Such a PR
  is found when it is in the window or already on the board; no compare can show an older one.
- **A squashed release.** If the release PR itself is squashed, the commits of development never reach the live branch, so GitHub
  and the board go on listing them. Release with a merge commit.
- **Idle open PRs** are always sent, as with `send_body`.

`worker/scripts/check_not_live.py` compares a copy of the board with GitHub, PR by PR. `scripts/not-live-demo.py` runs the connector against
a made-up GitHub and a local board.

### The list of switches

Code can be live while visitors do not see it: a feature behind a switch, a test for half of them, a test that ended long ago. With
`[github] switches = true` (GitHub issue #136) the run also reads that, and the page [Not live yet](#not-live-yet) shows it. It needs a
short JSON file in the repo, written by whoever builds the feature. Default off. Deploy the Worker first: an older one refuses the lists, which
the run then reports as skipped.

```toml
[github]
switches = true

[github.switch_lists]
"owner/shop" = { settings = "wrangler.jsonc", list = "docs/switches.json" }
```

`settings` is a JSON file, comments allowed, whose top-level `vars` hold the switches (a `wrangler.jsonc`, for example; the `vars` of an environment
inside it are not read). The repo must be in `[github.repos]` and `[github.live_branches]`. The token needs read access to the repo's contents.

```json
{
  "version": 1,
  "switches": {
    "GIFT_WRAP": {
      "name": "Gift wrap",
      "what": "Offers to wrap the order, on the basket page.",
      "kind": "feature",
      "since": "2027-01-02",
      "waits_for": "The price of the paper",
      "next": "2027-01-10T14:00+07:00",
      "next_is": "You get the question about going live",
      "task": "DEMO-12"
    },
    "SHORT_FORM": {
      "name": "Short order form",
      "what": "4 fields, against 9 today.",
      "kind": "test",
      "test": {"share": 50, "of": "new visitors", "start": "2027-01-03T00:00+07:00", "result": "2027-01-17T09:30+07:00"}
    },
    "FRAUD_CHECK": {"name": "Fraud check", "what": "Stops an order that looks false.", "kind": "feature", "on_values": ["block"]}
  },
  "not_features": ["SHIPPING_PRICE"]
}
```

| Field | What it says |
| --- | --- |
| `name`, `what`, `kind` | Required, in plain words: no setting names. `kind` is `feature`, `test` or `pause`, a switch that stops a live feature while it is on |
| `since` | When it was built, or stopped |
| `starts` | For a feature that is on but begins by itself later |
| `waits_for`, `next`, `next_is`, `task` | Why it waits, the next date, what happens then, and its task on the board. Leave out what nobody knows: the page then says "Forgotten" |
| `on_hold` | `true` only when the owner chose to hold it |
| `on_values` | For a switch with more than two settings: only these values count as on |
| `test` | Required while a test runs: `share` (0 to 100), `of` whom, and when known `start` and `result` |
| `cleanup` | One sentence on what was decided. With it the switch is left over and may leave the code. `ended`: when. `careful`: a warning for who removes it. `pull`: the pull request that removes it |

A date is a day (`2027-01-10`) or a time with its zone. A `next_is` with the word "you" in it is something the owner gets: the page then names it at the top.
Names, explanations and reasons that are too long are cut (120 and 500 characters). `not_features` holds the settings that are no switch, such as a price.

- **On or off** is never in the list. It comes from the settings on the live branch (the first of `live_branches`). Missing, empty, `off`, `0` and `false` are
  off, anything else is on. With `on_values` only those values are on. Values are compared as written, capitals included.
- **Which branch.** A switch counts once its entry is in the list on the live branch. Its entry is then read from the development branch (the first of
  `[github.development_branches]`, else `development`), so a corrected date needs no release. Without that branch, or without the entry there, the live one counts.
- **Groups**, the first that matches: with `cleanup`, left over; `pause`, stopped while on and not shown while off; off, switched off; on with `starts` or
  `test.start` still to come, starts by itself; on and a `test`, a test that runs; else on for everybody, which is only counted.
- **What is sent.** For each listed switch its entry and whether it is on, and how many settings are on that the list does not name. Never a value, and never the
  name of a setting that is not a listed switch. `on_values` stays here too.
- **What can't be read.** A list or settings file with an error leaves the last good state on the board, with its time and one line on what is wrong. An
  entry with an error keeps its own last words, and the others go on. The pull requests are sent first and never wait for any of this; the run then counts as partly good.
- **Cost.** At most 3 GitHub calls per repo and run (the list on both branches, and the settings), plus the usual retries; 1 without a list yet.
- **Out again.** A repo taken out of `[github.switch_lists]` leaves the page with the next run. To stop altogether, first run once with an empty `[github.switch_lists]`,
  then set `switches = false`. Setting it to false alone leaves the last lists on the page, which after a day says that there is no news.

`scripts/switches-demo.py` runs the connector against made-up repos and a local board, with every group and a list that breaks.

A check in the repo's own tests keeps the list whole: let it fail when a setting is in neither `switches` nor `not_features`, or a required field is missing, but never because
a date has passed.

Can it be merged (GitHub issue #105): each open PR sends `merge_state`: `draft`, `checks_failed`, `checks_running` and
`changes_requested` as in the table, `conflict`, `ready`, or `unknown`. The check-runs and reviews do not show a conflict, nor a
check that reports as a commit status (Woodpecker, Jenkins). So for the PRs that pass the rows above, one GraphQL query per repo
reads both. GitHub works out a conflict only when asked, so a PR it has no answer for yet is asked once more, 3 seconds later, at
the end. A PR that still has no answer, or whose query failed, is `unknown` and waits on the human: the board then says that it
could not read it, and never guesses. A refused login or a rate limit fails the run, like every other call. A Worker from before
#105 refuses the field (422): deploy the Worker first, and go back with the connector first.

Failing checks win over pending, pending over changes requested. Reviews decide only the changes-requested rule, using each reviewer's latest non-comment review. A merge into a branch not listed stays in Review until a live branch contains it or the item is marked deployed.

Nothing to release (GitHub issue #46): with `[github] change_scope = true`, each merged PR that is still not
live after the release check below also sends `change_scope`: what its files change, `docs`, `tests`,
`docs_tests` (both) or `code`. The Worker reads a merged PR that changes only docs, only tests, or both as live
at its merge, so its task leaves Review by the rule every link follows. It says why: `Done: its pull request
only changes docs, so nothing waits for a release`. A PR that touches any other file sends `code` and keeps
today's rule.

- **Files.** The connector reads them from `GET /repos/{repo}/pulls/{n}/files?per_page=100&page=N`. A renamed
  file counts both its old and new path.
- **Docs.** A file counts as docs if it is under a top-level `docs/` folder, is a Markdown file (`.md`, `.mdx`)
  at the repo root, or is named `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `LICENSE` or `LICENSE.md` at
  any depth.
- **Tests.** A file counts as tests if it sits under a folder named `tests`, `test`, `__tests__`, `e2e` or
  `__snapshots__` at any depth, or is named like a test: `*.test.*`, `*.spec.*`, `*.snap`, `test_*.py`,
  `*_test.py`, `*_test.go` or `conftest.py`.
- **Code.** Everything else is code. That includes Markdown that ships or steers an agent: `AGENTS.md` and
  `CLAUDE.md` in any folder (the repo root too), skills, prompts, `.claude/`, `.agents/` and other agent folders,
  the pull request template, and site content. It also includes CI files, lockfiles and scripts.
- **Unknown.** The scope is unknown when GitHub answers 404 or 422, or the PR has 3,000 files or more (GitHub
  lists no more than that). The connector then sends nothing, and the Worker keeps today's rule; an unknown
  list never reads as done. Any other error on one PR's own calls (files, checks, reviews) costs only that PR; a refused login, a rate limit or no connection fails the run.
- **Cost.** One request per 100 changed files, and only for a merged PR into a base that is not live. A
  merged PR into a live branch is done already, and an open PR is not asked. The answer is kept by merge
  commit in `change_scope_cache` (default `github-change-scope.json` beside the config, rewritten each run with
  the PRs still waiting). So each PR's list is read once, and a steady sync adds no request.
- **Release order.** It is off by default. Switch it on only once the Worker that accepts `change_scope` is live:
  the ingest refuses unknown item fields.

How the rules read in common layouts (in each, "root `*.md`" leaves out `AGENTS.md` and `CLAUDE.md`, which are
code):

| Layout | Docs | Tests |
| --- | --- | --- |
| Monorepo with `apps/` and `packages/` | `docs/`, root `*.md` | a top `tests/` or `e2e/`, `*.test.*` and `*.spec.*` beside the code |
| Worker, web and connectors, like this repo | `docs/`, root `*.md` | `worker/tests/`, `connectors/tests/`, `*.test.ts(x)` in `web/src/` |
| Python package or scripts | `docs/`, root `*.md`, any `README.md` | `tests/`, `scripts/tests/`, `test_*.py`, `conftest.py` |
| Site with content in Markdown | `docs/`, root `*.md` (content folders are code: they ship) | `src/test/`, `e2e/`, `*.test.*` |

Releases (D23a): for each repo with `live_branches`, the connector takes the merged PRs whose base `B` is not a live branch, that have a `merge_commit_sha` and were merged within `lookback_days`. For each such `B` and each live branch `L` it asks `GET /repos/{repo}/compare/{L}...{B}?per_page=250&page=N`, paging until a page has fewer than 250 commits; more than 20 pages fails the run. The commits listed are those `B` has and `L` lacks, so a PR into `B` is live in `L` when its `merge_commit_sha` is not among them. A PR without a `merge_commit_sha` stays merged-not-live. A live PR's `live_at` is the `merged_at` of the earliest PR in the same listing merged into that `L` at or after the PR's own `merged_at` (the release PR, for example `development → main`), or the run time if the listing has none; with several live branches the earliest such time wins, and `merged_at` is kept. A 404 or 422 from compare (for example a deleted `B`) means no PR into that `B` is live in that `L`. Any other compare error fails the run, which posts nothing. The connector keeps no state, so every run checks every PR in the window.

API budget: per repo, one listing call per page, plus check-runs and reviews (each paged at 100) only for open, non-draft PRs; drafts, merged and closed PRs need neither, since their column and `waiting_on` do not depend on checks or reviews. Releases add one compare call per (non-live base, live branch) pair, more only when that base is over 250 commits ahead. A repo with 164 PRs in the window, 8 of them open and ready and the merged ones going into `development` with `main` live, takes 2 + 8 + 8 + 1 = 19 calls; ten such repos take about 190 per 15-minute run. The merge state adds one GraphQL query per repo that has an open PR passing every check and review, at most two; GraphQL has a budget of its own (5,000 points an hour, one point a query), shared with the `github-issues` leg.

Requests send `User-Agent: loopboard-connectors/<version>`, since Cloudflare's Browser Integrity Check rejects the default `Python-urllib` agent (error 1010). Titles are cut at 300 characters.

## GitHub issues

```
loopboard sync github-issues --config PATH [--lookback-days N] [--dry-run]
```

Reads the issues of every repo in `[github.repos]` and posts them as source `github-issues`, the
ingest and triage stages of the work (design: [design-lifecycle-connectors.md](design-lifecycle-connectors.md),
Part 3). Issues have their own source and ingest token because the reads treat every `github` link
as a pull request. The leg uses the same config file, GitHub token, `[github.repos]` and
`[github.agents]` as the pull request leg; its Loopboard token comes from `[github.issues] token_env`.

It reads GitHub GraphQL only (`POST https://api.github.com/graphql`, the same `User-Agent`, retries
and redirect rule as the REST reads): per repo, every open issue (oldest first), then closed issues,
most recently updated first, until a page ends before `now - lookback_days` (default 14). A closed
issue is sent only when it closed within that window. Pages hold 100 issues; a repo that needs more
than 20 pages of either kind (2,000 issues) fails the run, which posts nothing. Fields read: number,
title, url, state and state reason, update and close times, author, the first 20 labels, the first
5 assignees and the first 10 pull requests that close the issue, and the body only with
`[github.issues] send_body = true`. Comments are never read. A GraphQL error fails the run (exit 1) and posts nothing, unless it names single issues: those are skipped.

Each issue is one item, `external_id` `<owner/repo>#<n>` (the repo as written in `[github.repos]`),
its title (a leading `[KEY-n]`/`[KEY-En]` files it), its URL, `owner` the first assignee (`agent:`
for a login in `[github.agents]`, else `human:<login>`) and `last_activity_at` its update time.
Labels match ignoring case; the first matching row sets the status:

| Issue | Column | waiting_on | blocked_reason |
|---|---|---|---|
| closed as completed | Done | none | |
| closed otherwise, or open with label `wontfix` | Canceled | none | |
| label `blocked` | Blocked | `source:github` | `other` |
| label `needs-info` | Blocked (needs input) | an outside reporter: `source:github`; an agent, `<human>` or no author: `needs_info_waiting_on` | `needs_input` |
| label `ready-for-agent` | To do | the first assignee that is an agent, else `source:github` | |
| label `ready-for-human` | To do | the first human assignee, else `human:<human>` | |
| open with an assignee | To do | the first assignee | |
| otherwise (`needs-triage` or no triage label) | Backlog | the project's triage waiter (`triage_by_project`, else `triage_waiting_on`) | |

The triage waiter says who would sort an untriaged issue, not that anyone took it: the board shows its task as
**Not started**, with no owner and no waiter, until something real is behind it (an assignee, a triage label, a run, a
card, a pull request, or an owner or waiter set on the task; [api.md](api.md), `not_started`). The waiter is still who
a nudge on such a task goes to.

Only `ready-for-human` (and a human assignee) puts an issue on the owner. A `needs-info` issue waits
on whoever owes the info: an outside reporter answers on the issue, so it waits on `source:github`
(any `human:` waiter reads as the owner on the board). Agents file issues under the owner's login,
and the owner cannot owe himself information, so the owner's own report, an agent's report and an
issue with no known author go to `needs_info_waiting_on`. A question only the owner can answer is
asked as a real question on the task, not implied by a label.

The issue's task takes this waiter when the task is made and again only when the issue's status row,
first assignee or waiter changes. A sync that finds the same labels and assignee leaves the task's
waiter alone, so a task moved off the human on Loopboard stays there until the issue itself changes
what it asks for (a label such as `bug` that changes no row does not count). An untriaged issue sends
no `own_task`, so a task made for it by hand does not follow it until the issue is triaged.

**Triaged issues get a task.** An issue is triaged when it has a label among `blocked`,
`needs-info`, `ready-for-agent` and `ready-for-human`, an assignee, or at least one pull request
that closes it. A triaged issue sends `own_task` with `task_description` `Created from <url>` (the
done-when is the automatic default; with `[github.issues] send_body = true` it also sends the issue
`body`, and the task's goal, description and done when come from it) and claims each closing pull request in a watched repo
(`github:<owner/repo>#<n>`). Ingest then files the issue and its pull requests to one task: the
issue joins the task its claimed pull requests are already on, or gets its own task and files its
still-unfiled pull requests there (see [api.md](api.md#post-apiingest), `own_task` and `claims`).
An untriaged issue sends neither and stays in Unfiled, the triage inbox, until it is triaged or
filed by hand. Only the closing reference links an issue to a pull request; titles, bodies and
branch names are never used to guess one.

The summary line also has `open` (issues that are open at GitHub), `own_task` (triaged issues) and
`claims` (closing pull requests claimed).

## Asks file

```
loopboard sync asks --config PATH [--dry-run]
```

Reads one JSON file (path from `[asks] file`), written by the owner's assistant, listing the
decisions agents are waiting on the human for. Each ask has a short code the human answers with in
chat; Loopboard only shows it. The connector never writes the file.

```json
{"asks": [{"code": "D-1", "question": "Ship the demo on Friday?", "project": "demo app",
  "status": "open", "updated_at": 1763700000, "url": null}]}
```

- `code`: non-empty string, at most 40 characters.
- `question`: non-empty string.
- `project`: string (may be empty) or null.
- `status`: `open`, `answered`, `resolved`, `expired` or `dropped`.
- `updated_at`: epoch seconds (a number).
- `url`: optional; null or an `http://` / `https://` URL.

An ask with a missing field, a bad type or a bad status is skipped; an unparseable file fails the whole run and posts nothing.

The writer keeps a closed ask in the file, with its closed `status`, until a sync has sent it: an ask left out is not
closed, and its task stays open. That holds for an ask answered on the board or on an Orca item too. The board has
that decision already, so such an ask is sent closed with no decision key.

Optional decision keys (written by the asks writer). A `decision` object is sent with the item only
when `decision_status` is present; the key is omitted otherwise. Other decision keys without
`decision_status` fail the run.

| File key | `decision` key | Rule |
|---|---|---|
| `decision_status` | `status` | `open`, `answered`, `done`, `failed`, `moot`, `expired` or `dropped`; unknown skips the ask |
| `task` | `task` | `KEY-n` or `KEY-En`; otherwise dropped (the Worker counts an unknown task) |
| `options` | `options` | each stripped, blanks dropped, cut to 80 characters, first 6 kept |
| `pick` | `pick` | kept when it equals an option or is an option letter (`^[a-z]{1,2}$`); otherwise dropped |
| `target` | `target` | `thread`, `kanban:<id>`, `paperclip:<id>` or `github:<owner>/<repo>#<n>`; otherwise dropped |
| `answer` | `answer` | cut to 300 characters |
| `answered_by` | `answered_by` | `human` or `agent`, optionally `:<name>`, at most 100 characters; otherwise dropped |
| `answered_via` | `answered_via` | `loopboard` or `telegram`; unknown skips the ask |
| `answered_at` | `answered_at` | integer epoch seconds (not a boolean, not ISO 8601); otherwise dropped |
| `outcome_evidence` | `outcome_evidence` | cut to 300 characters |
| `context` | `context` | why it is asked, what the options mean, where it came from; plain text or light Markdown, trimmed at the ends (line breaks kept), cut to 1000 characters |
| `context_source` | `context_source` | one line, whitespace collapsed, cut to 200 characters; sent only with a `context` |
| `context_drafted` | `context_drafted` | a boolean (true: drafted afterwards from the chat, not by the asker); otherwise dropped; sent only with a `context` |
| `asked_in` | `asked_in` | where it was asked, `{kind, name, ref}`: `kind` one of `orca_chat`, `orca_worker`, `telegram`, `job` (otherwise the whole value is dropped); `name` one line cut to 120 characters, `ref` cut to 100; sent with or without a `context` |
| `optional` | `optional` | `true` when nothing waits for the answer: the board shows the question under Later and does not count it. Left out or `false`: a required question. Any other value is dropped, and the question is required. Sent only when true, because a Worker older than the field refuses it (422): the run then skips that question, reports it and sends the others |

Content is lenient so one old row never stalls a sync: every dropped or cut value is counted, and the
connector prints `decision_fields_dropped: <n>` on stderr. History files from the asks writer
(`{"asks": [...]}`, 200 per file) are synced one by one with `loopboard sync asks` and each file as
`[asks] file`; the runner splits them into requests of 100.

| Item field | Value |
|---|---|
| `source` | `[asks] source` (default `asks`) |
| `external_id`, `reply_code` | `code` |
| `title`, `question` | `question`, trimmed and cut to 300 characters |
| `answer_how` | `Reply to your agent in chat with the code and your answer.` |
| `status_category` | `todo` for `open`; `done` for any other status |
| `waiting_on` | `human:<general.human>` for `open`; null otherwise |
| `raw_status` | `status` |
| `owner`, `next_step`, `epic_key`, `task_key` | null / unset |
| `url` | `url` |
| `project_key` | from `[asks.projects]` (below), else `[asks] default_project`; a closed ask (see below) with no mapped project has none, and Loopboard files it Unsorted |
| `last_activity_at` | `updated_at` as ISO 8601 `Z` |

Project map: `[asks.projects]` maps a project name to a project key. Names are compared after
normalising both sides: lowercase, with spaces, `-` and `_` removed, so `"Cek Mitra"` matches
`cekmitra`. An empty or unmatched name gets `[asks] default_project` (required), except for a closed ask: its `status` is not `open` and its `decision_status` is not `open`. That ask is sent with no `project_key`, and Loopboard files its decision Unsorted. An open ask always takes the default, because its Needs you task needs a project.

**Places.** A chat topic or a scheduled job may ask about several projects and send none, so all its questions would land in the default project. A
`[[asks.places]]` table says where they go: `names` are the places as `asked_in.name` says them (compared like project names), `products` maps the names of
products to project keys, and `project` is for the rest, which is about the agents or their setup. A question that names one product goes to it; its context is
looked at only when the question names none, and two products named are no answer. A `project` that `[asks.projects]` knows still wins, and a pull request or issue the question names wins
on the board ([Decisions](api.md#decisions), the link rule). The names stay in your config. This is only where a question starts: the
[filing reader](design-filing-reader.md) still moves it by what it means. A writer that posts a single ask itself has to send the same `project_key`.

Ingest gives each new open ask its own standalone task, which shows on Needs you as a `decide` row
with the question and reply code; when the ask closes, its task derives `done` and the row goes.
See `POST /api/ingest` in [api.md](api.md). Bind the ingest token to the asks source name. The
Loopboard token comes from the variable named by `[loopboard] token_env` and is never printed;
listings over 100 asks are posted in batches of 100.

Sending one ask at once (issue #35): the asks writer may also post a single new ask the moment it is
registered, with the same token and the same item the connector would build, as `POST /api/ingest`
`{"source": <[asks] source>, "items": [<that item>]}`. Ingest never closes what a request leaves out, so one item
touches no other ask, and the next full sync changes nothing for it when the item is the same (tested in
`worker/tests/test_ask_direct_call.py`). Send only an ask the file will also list: the full sync is what later
carries its close, so an ask sent alone that the file never lists stays open on the board.

Deploy the Worker first: a Worker that predates the ask fields refuses them (`extra="forbid"`), so
the run exits 3 with ingest rejected (HTTP 422).

## Orca items

The connector that reads every bot for the gateway is [sources/orca](../sources/orca/README.md); until the switch ([moving.md](moving.md)) this one is in charge.

```
loopboard sync orca --config PATH [--closed-days N] [--cli-replay DIR] [--dry-run]
                    [--lines-since DAY [--on-board FILE]]
```

An item says what it is about in its description, and what it belongs to in the description's first line: `Epic: DEMO-E2`, or
`Epic: none` ([design-auto-filing.md](design-auto-filing.md#what-the-text-says)). The connector sends the first 2,000 characters of the description, so a line at the end of a long one is lost.

Reads the items of one Orca bot and posts them as source `orca` (design:
[design-lifecycle-connectors.md](design-lifecycle-connectors.md), Part 1). It runs four read-only
Orca CLI commands and refuses any other: `orca bot item list --bot <bot> --all --json --limit 100
[--cursor <c>]` (paged until `nextCursor` is empty), `orca bot list --json`, `orca repo list --json` and `orca
orchestration worker-show --dispatch <ref> --json`. `--bot` makes it work from a plain cron shell with no bot chat.
The child process gets only `HOME`, `PATH` and `LANG`, never a token, and 120 s. Worker reports, item
comments, events and close notes are never read, except with `send_progress` (below; the owner's own comments
only with `send_own_comments` too). With `send_beat`, the
`worker-show` of each working dispatch is read on every sync ([Heartbeats](#heartbeats-send_beat)). With
`send_wait`, `automations list --json` is read once per run when an item is Waiting; automation prompts are never
sent ([Scheduled waits](#scheduled-waits-send_wait)).

With `[orca] send_progress = true`, the connector also runs `orca bot item show <n> --json [--after
<event id>]` (paged with the returned `nextCursor`, at most 40 pages a run; the next run reads on
from there) for each item, open or closed, that has a project or is on a task, and only when its `lastActivityAt` moved since the
last read. The cache file keeps a `progress` map (item number → `last_activity`, `last_event`, `lines`, `asked`), so a
quiet sync reads nothing new and each item re-sends its newest 5 lines. Lines are the bot's own `commented`
events (`ref` the event id, `by` the item owner's bot name, `kind` `comment`); each settled worker item
sends its report's `subject` as one line (`ref` `report:<dispatch ref>`, `by` the bot's `<prefix>`, `kind`
`report`, `at` its settle time; the subject is already in the item list, so no extra read). The owner's
comments, report bodies, attachments and event data other than a comment's text are never read.

#### Every comment arrives

(GitHub issues #88 and #89.)
- **After a gap of any length.** An item that got more lines than one payload holds is sent again in the same run, once
  per payload, the oldest lines first. So all of them arrive, in order.
- **After a failed run.** The cache moves on only once the board has taken the run. When a request fails, the next run
  reads and sends the same comments again. A record that the board refuses holds back only its own comments. A dry run
  writes no cache.
- **An item first seen closed** is read like an open one, within `closed_days`.
- **An item filed by hand.** The connector may not know its project, but the board answers every ingest with `on_task`, the
  sent items that have a task. The cache keeps that list, and the run after the filing sends the item's comments. The
  comments of an item with no project and no task are never read, so they stay in Orca until it is filed.
- **Where it starts.** The cache keeps `since`: an item that is read for the first time sends its comments after that time.
  It is 0 for a new bot. A cache made before this rule starts at the newest activity it had read, so an update brings
  nothing old by itself.

**Bringing back lost comments** is a step to run by hand, once per bot; no normal sync does it. `--lines-since DAY` (a day or
a time with an offset, UTC without one) reads every item that may send comments once more from its first event and sends
all that was written after DAY. The board stores only the lines it does not have. Count first: with `--dry-run` nothing is
sent, and the summary has `lines_sent`, or `lines_to_add` with `--on-board FILE`, a JSON list of the lines the board has
(`[{"external_id": "helper#2", "ref": "e12"}]`). Run a normal sync before the count, because the cache must know which items
are on a task. The step also sends what always goes with an item's comments: the codes its bot asked and, with
`send_answers`, the owner's answers. So an old question can move to its task or close.

#### An item that changes bot

(GitHub issue #90.) Item numbers are shared by all bots of a computer, so `second#12` was `helper#12` before it was handed
over. Every record names the ids it would have under the other bots as `former_ids`, from `orca bot list`; the Worker goes on
with the record it has under one of them ([api.md](api.md#post-apiingest)). This holds for a bot whose `id_prefix` is its name
in lower case, the default. When the list of bots cannot be read, the names from the last run count. A bot whose items could
not be read changes nothing on the board.

`former_ids` goes only to a Worker that answers with `on_task`, because an older one refuses the field. A first run asks with
an empty request. After a refused run (422) the connector asks again, so a Worker that is put back to an older version costs
one failed run.

#### What an item becomes

Each Orca item is one item (`<prefix>#<number>`, `owner` `agent:<prefix>`) that asks for its own
task (`own_task`), with the description and done-means as the task text, and claims its PRs
(`github:<owner/repo>#<n>`) and its workers. Each worker dispatch is one more item
(`<prefix>#<number>/<dispatch ref>`), posted before the Orca items.

An item joins an existing task through one of two links, so its title needs no key (GitHub issue #70). A `[KEY-n]` at
the start of the title still wins over both. A web link counts in both forms Orca stores it in: kind `url`, and kind
`file` with a ref that starts with `url:` (what `orca bot item link --ref url:<address>` makes).

**Its task page.** An item that links the page of exactly one Loopboard task, under the configured `[loopboard] url`
(`<url>/#/task/<KEY-n>` or `<url>/tasks/<KEY-n>`, with or without the title's words after it, as in
`<url>/#/task/<KEY-n>/fix-the-page`), sends that key as `task_key`. An item that links several task
pages, or several issues, names no task. An item with no project of its own takes the task's project when the repo map
has it. Link the page when the item is made: an item that has a task keeps it.

**Its GitHub issue.** An item that links exactly one GitHub issue (a `https://github.com/<owner/repo>/issues/<n>`
link, through the repo aliases) also claims that issue (`github-issues:<owner/repo>#<n>`), so the item and the issue
are one task, in the project and epic the issue's title names (GitHub issue #49; [api.md](api.md#post-apiingest),
`claims`). When the item syncs first, it waits in Unfiled for the issue, at most 45 minutes, and nothing files it by its words meanwhile. An item that links
several issues is an umbrella over them and claims none; an issue that several items link, open or closed, is claimed
by none of them.

| Orca status | Column | waiting_on | next_step |
|---|---|---|---|
| `planned` | To do | `agent:<prefix>` | |
| `in_progress` | In progress | `agent:<prefix>` | `Worker running: <title>` while one of its workers runs |
| `waiting` | In progress | `source:orca` | the wait text |
| `needs_you` | Blocked (needs input) | `human:<human>` | the question's first prompt |
| `done` | Done | none | |
| `canceled` | Canceled | none | |

**The bot is named, never the program.** Orca also says which program a worker runs in (`hermes`, `claude`, `codex`). That
is no one the owner can talk to, so it is never sent: the item, its workers (`owner`, and `waiting_on` while one runs) and
their reports (`by`) all name the bot that owns the item, `<prefix>` (GitHub issue #103). Work Hermes does itself comes from
the Kanban and thread connectors and still says Hermes. The first sync after this rule renames every record it sends. A
worker that Orca no longer has is not sent again, so it keeps the name it was stored with.

A record with any other status is skipped. A worker that is `working` is In progress, `completed` is
Done, `failed` or `stopped` is Canceled, any other state is Done with its raw state kept. The item
never sends `question`: Orca questions arrive as decision asks with their own Needs you row; the
item sends the `D-<n>` codes in its question and description as `decision_codes` instead. With
`send_progress`, it also sends the codes in the bot's own comments over the item's whole history as
`asked_codes`, each with the Orca chat that posted it (`{code, chat}`, newest first, at most 20; kept in the
`progress` map as `asked`, so a quiet sync reads nothing). An answered ask leaves the open question, often
before its decision reaches Loopboard, so the item keeps naming it, and the next sync after the decision
arrives links it, but only to a decision the asks export says was asked in that same chat (`asked_in`, see
the asks table): a code an agent copied from elsewhere links nothing. A code that an item with a project
names in its open question or description now is never sent from any item's history. A `progress` entry
written before `asked` existed is read again from its first event once. Worker items need nothing new: the
Worker links an Orca worker's own asks to its item's task by the dispatch id in the worker's external id.

Project, first match: the repos of its PR links, then GitHub URL links, then the repo most of its
workers ran in (a tie goes to the newest worker), each through the repo map. Otherwise the item has
no project and stays in Unfiled with no task (its workers are not sent); items are never filed by
their chat siblings. A worker's repo comes from `worker-show` (its workspace's Orca repo id), then
the repo's recorded remote identity, its upstream, or its folder's `origin` remote.

A worker Orca no longer has (`worker-show` answers `dispatch_not_found`) does not stop the sync: it gives no beat,
idle state or repo, and that is never cached. When the item list shows it as `missing`, with only its id left, the
item still claims it but its own record is not sent, so the board keeps the title and state it had. Any other Orca
failure still fails the whole sync.

A closed item is sent until `closed_days` after it closed; `--closed-days 0` sends every item (the
first import).

## Hermes thread follow-ups

`loopboard sync hermes-threads` reads a signals file the host writes (`{"signals": [...], "errors": [...],
"written_at": <epoch>}`) and sends one row per owed follow-up: a lost background check, an idle card review, an
owed reply or promise, a failing scheduled job. Only `id`, `kind`, `title`, `next_step`, `link`, `seen_at`,
`about` and `needs_input` leave the host. A signal becomes a row after `consecutive_runs` runs in a row.

These rows are steps an agent owes, not filing work (GitHub issue #43):
- **Where a row goes.** Every row is a `follow_up`. The Worker puts it on the task its card names (a `card_idle`
  row is `about` `kanban:<card id>`; the feed may name other items in `about` as `<source>:<external_id>`), else
  on the **standing task**. No row stays in Unfiled while the standing task exists.
- **The standing task** is the task of the source's one standing row (`external_id` `standing`), which leads
  every request. With `standing_task = "<KEY>"` in `[hermes_threads]` the row joins that task; unset, the Worker
  makes the row a task of its own in `project_key`, once, and keeps using it. Moving the standing row to another
  task moves where new unnamed rows go.
- **Whose step.** A row is the agent's (`todo`, owner and waiting on `agent:hermes`), so a task it sits on does not
  read as waiting on the owner. A signal with `needs_input: true` waits on him (`blocked`, `needs_input`).
- **Closing.** A feed that lists its source errors, has none, and was written within the last hour is a full
  listing: the run sends `still_open` (every signal id in the feed, rows below the threshold included, plus
  `standing`), and the Worker closes (`done`) the source's other open rows. A feed with an error, an old
  `written_at` or no `errors` list closes nothing; a run whose feed or ingest fails sends nothing.
- **Housekeeping.** A row the feed still reports is placed again on every run, whatever its filing: an `ignored`
  set by a housekeeping job lasts until the next sync at most. A row closes only when the feed stops reporting it.

## Paperclip issues and approvals

```
loopboard sync paperclip --config PATH [--replay DIR] [--dry-run]
loopboard sync wiki --config PATH [--dry-run]
```

Reads the issues and pending Board approvals of the Paperclip companies in `[paperclip.companies]`
and posts them as source `paperclip` (design: [design-lifecycle-connectors.md](design-lifecycle-connectors.md),
Part 4). Use a key that can only read: a Paperclip board key belongs to a user, and a user whose
role in each company is **Viewer** (and who is not an instance admin) is refused every write
(`Viewer access is read-only`). Put it in the variable named by `[paperclip] key_env`.

It calls these GET routes and refuses anything else before any request (`refused paperclip
route`, exit 1), matching the whole path and every query value:

| Route | Query | Used for |
|---|---|---|
| `/api/companies/<id>/activity` | `limit=500`, `entityType=issue` | the issue feed |
| `/api/companies/<id>/approvals` | `status=pending` | pending approvals |
| `/api/companies/<id>/agents` | none | agent names for assignees |
| `/api/issues/<id>/activity` | none | back-fill of an issue first seen through an update |
| `/api/companies/<id>/execution-workspaces` | `projectId=<project id>`, `status=active` | only with `[paperclip.projects]`: which issue each open workspace was made for |
| `/api/companies/<id>/issues/chat-bootstrap` | `ids=<1 to 10 issue ids>` | only with `[paperclip] send_body` (the issues' descriptions), `project_only` (the issues' projects) or `questions` (their question cards and assigned person) |

The company issue list, the bare issue route, recovery actions, heartbeat context and any
`breakGlass` query are never called: the issue routes can run recovery revalidation, which writes.
The only write a read causes is the key's last-used time. Requests go to `[paperclip] url` (https;
plain http only for localhost), with the key as a bearer token, the connectors' `User-Agent` and a
30 s timeout. A dropped connection or a 5xx is retried (3 attempts); any other error fails the run
at once, and a redirect is refused. The key never appears in output.

**The feed.** The activity feed is newest first and has no "since", so `[paperclip] state` (a JSON
file, mode 600, written only after a successful post and never by `--dry-run`) keeps the newest row
seen per company and what the feed said per issue. A run reads one page of 500 rows and applies the
rows it has not seen, oldest first: `issue.created` (title, identifier, assignee, status) and
`issue.updated` (`changes.status`, `changes.assigneeAgentId`, `changes.title`; a recovery resolution's
`status` with `_previous.status`). Any other row of a tracked issue only moves its last activity
time; comment text and other details are never read. When the page was full and its oldest row is
still newer than the last one seen, rows were missed: the run still posts, prints `"gap": true` and
exits 4. An issue first seen through an update is back-filled from its own activity (at most 100 per
run); one with no `issue.created` row at all is a routine run's issue and is left out.

**Items.** Each issue is one item: `external_id` its identifier, its title, `url` from
`[paperclip] issue_url`, `owner` and `waiting_on` `agent:<assignee name>` (an unassigned open issue
waits on `source:paperclip`), `own_task` and `task_refs: [identifier]`, so its task carries the
identifier and any PR whose title names it (`fix(OPS-1): …`) files to that task.

**Text.** With `[paperclip] send_body = true` an issue also sends its description as `body`, so its task shows the
issue's own goal and description. The chat bootstrap route is the only read-only route that carries it (server image
2026.1207.0 and later; [why it is safe](design-source-text.md#paperclip-descriptions)). Each description is read once
and again after an edit, at most 100 per run, open issues first; the state file keeps only that it was read. The rest
of that answer (comments, runs, activity) is ignored. `texts` in the summary line counts the descriptions read. An
issue the key cannot see is sent without text and tried again on the next run.

**Question cards.** With `[paperclip] questions = true` (off by default; switch it on only once the Worker that accepts
`cards` is live) every run reads the open issues through the same chat bootstrap route, 10 per request and at most 300,
the ones that moved last first, and sends each issue's cards that still wait for an answer as `cards`
([api.md](api.md#post-apiingest)). The question is the card's title, else its prompt; the prompt, summary, details and
options go into the context, and the button labels are sent as the agent wrote them. The link opens the card on its
issue, where it is answered: Loopboard never answers one. Left out: a card addressed to an agent or to another person,
and one put aside in Paperclip. A card that grants something (a tool call, a secret, a connection, Git access) and any
kind the connector does not know is `link_only`: its title or one plain sentence and its link, never what the tool
would do. The state file keeps the ids of the cards sent, no text, so a card settled since is sent once as
`settled_cards` with what was answered, also when that answer closed its issue.

**Answered on the board.** With `[paperclip] answers = true` (off by default; only once the Worker that accepts `form` is
live) a card whose answer does nothing but record the choice also carries its `form` and a `version`, a fingerprint of the
whole card. The sync itself still answers nothing: the owner's answer goes out through the script below, in the projects the
Worker var `PAPERCLIP_ANSWERS` names. Every kind, and how it is treated:

| Card | On the board |
|---|---|
| `request_confirmation` | answered here: its two buttons, with a reason where the card takes one |
| `request_checkbox_confirmation` | answered here: its two buttons and the options to tick |
| `ask_user_questions` | answered here: each question with its options, and an own answer where the card takes one |
| any of these with a tool call, secret, connection, Git access or quality review in it, or a field the connector does not know | link only: answering it can do more than record a choice |
| a confirmation of a plan (`target` an issue document `plan`) | link only: accepting starts the work |
| a confirmation with any other custom or attachment `target` (a completion review closes the issue) | link only |
| questions an app or a running tool asks (`runtimeRequestId`, an `mcp-` or onboarding key), and any card no agent asked | link only |
| over 8 questions, 40 options or a text too long to show whole, or a typed answer with a format rule | link only |
| `suggest_tasks` (creates tasks), `suggest_routine`, `propose_dashboard_changes`, `request_item_verdicts`, `connection_intent`, any other kind | link only |

A request for cards that fails loses only its ten issues: they are sent without `cards`, so the board keeps what it
has, and `card_reads_failed` counts it. After two failures the run stops asking for more. Cards on issues the
connector does not send (routine runs, chat issues) are not shown.

**Assigned to the owner.** With `questions` on, `[paperclip] human_users` lists the owner's Paperclip user ids. An open
issue assigned to one of them waits on `human:<human>`, so it shows in Needs you until it is reassigned or closed. An
issue assigned to anyone else keeps waiting on its source. The same read gives each issue's
status as it is now: when the feed missed a change (its gap, or a close that writes no status row), that status wins and `status_corrected` counts it, so an
issue closed meanwhile closes on the board. The summary line adds `cards`, `assigned`, `card_reads_failed` and
`status_corrected`.

**Per-project keys.** An item's project key is its company's, unless `[paperclip.projects]` maps the
issue's Paperclip project to another key. The feed does not carry an issue's project, so for each mapped
project the run lists that project's active execution workspaces (one call per company and project) and
takes each workspace's `sourceIssueId`; an `issue.updated` row with `changes.projectId` also moves an
issue. Both are kept in the state file, so an issue keeps its project after its workspace closes. Only
active workspaces are read because a project's full list keeps every archived one (for a busy project,
thousands of rows and megabytes per call). An issue files under the company key until a run sees its
workspace active, so an issue that was never started, or whose workspace closed before any run saw it,
stays there.

**A company with private work.** To show only some projects of a company, list its id in `[paperclip] project_only`
instead of `[paperclip.companies]`. An issue of such a company is sent only when its Paperclip project is in
`[paperclip.projects]`. Every run asks Paperclip for the project of each issue it would send (the chat bootstrap
route, 10 issues per call), so nothing rests on what the feed or an older run said; an issue whose project is unknown,
unmapped or hidden from the key stays out. The company's approvals name no project and are never read. The summary
line counts what stayed out as `left_out`, without titles. An issue already on the board that later moves to an unmapped
project gets no more updates, and its last state stays on the board.

| Paperclip status | Column | waiting_on |
|---|---|---|
| `backlog` | Backlog | the assignee, else `source:paperclip` |
| `todo` | To do | the same |
| `in_progress` | In progress | the same |
| `in_review` | Review | the same |
| `blocked` | Blocked (`other`) | the same |
| `done` | Done | none |
| `cancelled` | Canceled | none |

A record with any other status is skipped. A closed issue is sent until `closed_days` (14) after it
closed. `[paperclip] scope` `non_routine` (default) sends every issue with an `issue.created` row;
`v1` sends only identifiers in `[paperclip] extra` and issues that turned blocked.

Each pending approval is an ask item (`approval:<id>`): the question is its payload title (a hire
says `Hire agent: <name>`, else the approval type), `reply_code` `pc:<first 8 of id>`, waiting on
`human:<human>`, answered on the Paperclip board. When it is no longer pending it is sent once as
done. Approvals of an archived company are not read: map only the live one in `[paperclip.companies]`. The sync never approves, rejects or comments
(a note is posted by its own script, [Notes to Paperclip](#notes-to-paperclip)).

The summary line adds `issues`, `approvals`, `by_status`, `by_project`, `activity_rows` (new rows
read), `backfilled`, `new_issues_per_day` (`issue.created` rows read, per project and day: the volume
to pick a scope from), `gap` and `gap_projects`. `--replay DIR` answers from `activity.json`,
`approvals.json`, `agents.json`, `chat-bootstrap.json` (with `send_body`) and `issue-<id>.json` in DIR
(one company), still through the
allowlist, and needs no key.

## Notes to Paperclip

```
loopboard-paperclip-notes --config PATH [--dry-run]
```

(or `python -m loopboard_connectors.paperclip_notes`). Delivers the owner's notes: it pulls the `paperclip` queue
([api.md](api.md#runner-queue)), posts each note, and each Ask to validate, as one comment starting `From Loopboard: `, and reports the link, the
reason it waits, or the reason it was not sent. For notes already sent it brings the first comment an agent wrote
afterwards as the reply, leaving out Paperclip's system notices and automatic instant answers. It is a script of its
own and no part of `loopboard sync paperclip`, which stays read-only. Run it from a timer; it keeps no state, so runs
may overlap or stop halfway. Design: [design-runner-queue.md](design-runner-queue.md#notes-to-paperclip).

It makes these calls and refuses anything else before any request, matching the whole path, every query value and
the body's keys:

| Call | Key | Used for |
|---|---|---|
| GET `/api/companies/<id>/issues/chat-bootstrap?ids=<issue>` | read | the issue as it is now |
| GET `/api/issues/<id>/comments` | read | the note if it is there already, and the reply |
| GET `/api/companies/<id>/agents` | read | whether the agent is paused, and its name |
| GET `/api/issues/<id>/diagnostics/blockers` | read | only for a blocked issue: whether an open blocker is left. It only reads |
| POST `/api/issues/<id>/comments` (`body`, `clientRequestId`) | post | the note, or the request |

The login that posts may be able to do far more, so this list is the limit, and that key is used for the POST only.
Every read uses the sync's Viewer-only key. Config, in a file of its own (`config.example.toml` has the section):

- `[loopboard] url`, `token_env`: as for a sync; the token holds the one scope `runner:paperclip`.
- `[paperclip_notes] enabled`: the switch, default false: the script then asks nothing and exits 0.
- `url`, `issue_url`: as in `[paperclip]`. `read_key_env`, `post_key_env`: the variables with the two keys.
- `companies`: the id of the one company whose issues take a note; an issue of any other is `not_on_board`. With more than one company, leave it
  out and give each a `[[paperclip_notes.company]]` table:

  | Key | Needed | Meaning |
  |---|---|---|
  | `id` | yes | the company's id |
  | `prefix` | yes | what its issues start with (`OPS` for `OPS-12`). Paperclip gives each company its own |
  | `projects` | yes | the Loopboard projects whose tasks it works on. Two companies may work on one project: the prefix tells them apart |
  | `enabled` | | this company's switch, default false |
  | `answers`, `read_key_env`, `post_key_env`, `human_users` | | as in `[paperclip_notes]`, whose value counts when it is left out. A key stored per company goes here |
  | `keep_status` | | default true: nothing is sent when it would change the issue's status or withdraw an open question. False: notes and answers go by the older rule. An Ask to validate always goes by the strict one |

  A message goes to the company whose `prefix` and `projects` both fit, and to no other ([how](design-runner-queue.md#companies)). A second table with the same
  id or prefix, an unknown key, or `companies` beside the tables is a config error, and nothing is sent.

It prints one JSON line: `queued`, `sent`, `held`, `not_sent`, `replies`, and `stopped` when Paperclip was down or
refused the login (`stopped_for` lists the prefixes). `--dry-run` reads only and lists what it would do. Exit 0 also while Paperclip is down (the notes
wait), 1 when Loopboard did not answer or the login was refused, 2 on a config error.

### Answers to question cards

With `[paperclip_notes] answers = true` (default false) the same run first delivers the owner's answers to question cards
(GitHub issue #73). It pulls them with `kind=answer`, reads the card again, and presses the one button or gives the answers
once; the agent's first comment after that is the reply. Off, it never asks for them and refuses the call. Its own
allowlist entry, on top of the four above:

| Call | Key | Used for |
|---|---|---|
| POST `/api/issues/<id>/interactions/<card>/accept` (`selectedOptionIds`?), `/reject` (`reason`?) or `/respond` (`answers`) | post | the answer |

Any other body key is refused, so a call can never remember a tool's permission or create suggested tasks. Nothing is
pressed unless the card is still pending, has the `version` he answered, still gets a `form`, and is addressed to him.
`[paperclip_notes] human_users`: his Paperclip user ids, as in `[paperclip]`; needed for a card addressed to a person by id,
and to say who answered a card there first. `[general] human` names him there, as in a sync. The summary line adds `answers`.

## Wiki hubs

`loopboard sync wiki` gives each project a read-only Context panel on its project page (GitHub issue #42), copied
from the owner's wiki so the board and the wiki cannot drift: the wiki stays the one place to write it. A hub is a
note `<[wiki] path>/<hubs_dir>/<Name>.md` (default folder `projects`), mapped to a project by `[wiki.projects]`
(hub name to project key; case, spaces, `-` and `_` ignored). From a hub it copies only:

- the **summary**: the first paragraph under the `# Title`, as plain text (wiki links show their name or alias,
  bold and code marks go), cut at a word to 600 characters;
- the **topics**: the top-level `- [[Topic]]` lines of the `## Topics` section (for example `## Topics (what is
  true today)`) up to the next heading, at most 30, each with the **one-liner** written after the link
  (`- [[Topic]]: one line`, or after ` — `). A topic with no one-liner takes the **first sentence of its own
  page's `## What it is` section**; a page without that section gives no line.

A topic resolves to `topics/<Topic>.md` when that file exists, else to the nearest note of that name anywhere in
the wiki (hidden folders skipped); a topic whose page is not written yet is listed without a link, and picks its
page up on the first sync after the page appears. Paths are sent relative to the wiki folder, the form of a note
doc link, so the web opens hub and topics in Obsidian with the same deep link as an epic's notes
([install](install.md#wiki-note-links-obsidian)). Nothing else from the notes is sent.

The summary is sent only when the hub lists at least one topic. A mapped hub with no Topics list (or with an empty
one) is sent with its path and no summary, and a mapped name with no hub file is sent empty: both read "no context
yet" on the project page, and a later sync fills them once the hub gets its list. Each run sends every mapped
project with `items: []` and `contexts` on `POST /api/ingest` ([api.md](api.md#project-contexts)) and replaces
each project's context; the panel's date is that run. The summary line adds `with_topics`, `topics` (the count
sent), `no_hub` (project keys whose hub file is missing) and `contexts` (stored). A Worker older than the
project-context release refuses `contexts` (422): add the leg to the sync only once that Worker is live.

```toml
[loopboard]
url = "https://loopboard.example.com"
token_env = "LOOPBOARD_TOKEN_WIKI"   # an ingest token bound to source "wiki"

[wiki]
path = "~/notes/wiki"

[wiki.projects]
AcmeHub = "DEMO"
"Demo Two" = "TWO"
```

## Routing rules

One repo, Kanban tenant or ask project can hold two products: the repo map sends everything from it to
one project, and a routing rule sends the items that belong to the second product to that product's
project instead. A rule applies only to items its `from` project would get, and moves an item to `to`
when:

- it names a key of the `to` project (`NEW-12`, `NEW-E3`), as its title prefix or anywhere in a text
  below, or (asks) as its `task`; or
- one of the rule's `words` appears in one of its texts, ignoring case, spaces, `-` and `_`
  (`"Tool App"`, `tool-app` and `toolapp` are one word).

| Connector | Texts read |
| --- | --- |
| `github` | PR title, head branch, label names (the branch is read even with `filing_hints` off; it is still only sent with them on) |
| `github-issues` | issue title, label names |
| `kanban` | card title |
| `orca` | item title, description, done-means, worker titles (the item's workers go with it) |
| `asks` | question, context, `task` key |

The first matching rule wins; an item no rule matches keeps its project. Nothing else changes: the item
then files, links and waits exactly as any item of the `to` project. A rule only decides the project an
item is sent with; ingest never moves an item already filed to an epic or task, so moving existing work
is a separate step (`worker/scripts/move_project.py`, docs/design-project-moves.md). Connectors never
see changed file paths, so a path cannot be a signal; a word in the title or branch is the way to say
which product a change is for.

```toml
# routing.toml, shared by the connector configs that name it in [general] routing_file
[[routing]]
from = "SITE"
to = "TOOL"
words = ["acme tool", "toolapp"]
```

`[[routing]]` tables can also sit in a connector config itself; that config's own rules come first, then
the shared file's. The Orca connector uses the rules of its `repos_from` file when its own config has
none. A rule with another key, a `from` equal to `to`, a key that is not a project key, or an empty or
missing `words` list is a config error (exit 2, nothing posted).

## CLI

```
loopboard sync kanban --config PATH [--board SLUG] [--events-db PATH] [--cli-replay DIR] [--dry-run]
loopboard sync github --config PATH [--dry-run]
loopboard sync github-issues --config PATH [--lookback-days N] [--dry-run]
loopboard sync asks --config PATH [--dry-run]
loopboard sync orca --config PATH [--closed-days N] [--cli-replay DIR] [--dry-run] [--lines-since DAY [--on-board FILE]]
loopboard sync paperclip --config PATH [--replay DIR] [--dry-run]
loopboard read --config PATH [--most N]
loopboard report <connector> --config PATH (--failed REASON | --unchanged | --off)
```

`loopboard read` is the filing reader ([design-filing-reader.md](design-filing-reader.md)), no connector: its token has the scopes `read,write`.

`loopboard report` sends the run report for a connector that did not start: a step before it failed (`--failed`), nothing changed
since the last run (`--unchanged`), or it is switched off on purpose (`--off`, until the next run reports). Exit 3 when the report
could not be sent. Set `LOOPBOARD_EVERY_MINUTES` in the environment of both commands to how often the job runs: the board calls a
source quiet after three missed runs, and at least 15 minutes. Without it the board assumes every 15 minutes.

It prints one JSON summary line, for example
`{"connector":"kanban","collected":8,"accepted":8,"created":8,"updated":0,"skipped_older":0,"unknown_epic":0,"linked_task":0,"auto_tasks":0,"unknown_task":0,"ask_tasks":0,"posts":1,"dry_run":false}`.
`--cli-replay DIR` reads `list.json` and `show-<id>.json` from DIR instead of calling `hermes` (for
`orca`: `list-1.json`, `list-<cursor>.json`, `bots.json`, `repos.json` and `worker-<dispatch>.json`). The `orca`
summary also has `items`, `workers` and `unfiled` (the Orca items with no project).
`--dry-run` collects and maps but posts nothing and needs no token.
`--events-db PATH` reads card events from the Hermes Kanban SQLite file (see `[kanban] events_db`);
it wins over the config key and cannot be combined with `--cli-replay`.
The line also has `skipped`, how many records were left out, when there were any.

| Exit | Meaning |
| --- | --- |
| 0 | ok (an empty listing posts nothing) |
| 1 | source failure, nothing posted |
| 2 | config or token error |
| 3 | ingest rejected (for example 403 or 422) |
| 4 | `paperclip` only: posted, but the activity feed had a gap (rows were missed) |

## Config keys

- `[loopboard] url`: base URL; posts go to `<url>/api/ingest`. Must be `https://`; plain `http://` is accepted only for `localhost` and `127.0.0.1` (otherwise exit 2).
- `[loopboard] token_env`: name of the environment variable holding the bearer token.
- `[general] human`: name used in `human:<human>` (for example `owner`).
- `[github] change_scope`: send what each merged, not yet live PR changes (see [GitHub pull requests](#github-pull-requests));
  default false. `[github] change_scope_cache`: the file that keeps each answer by merge commit; default
  `github-change-scope.json`, relative to the config file.
- `[github] not_live`: send what is not on a live branch yet, however old (see [Not live yet](#not-live-yet)); default false.
  `[github.development_branches]`: per repo, its development branches, when they are not called `development`.
- `[github] switches`: send each repo's list of switches (see [The list of switches](#the-list-of-switches)); default false. `[github.switch_lists]`: per repo
  `{ settings = "<path>", list = "<path>" }`, both from the root of the repo.
- `[general] routing_file`: a TOML file of `[[routing]]` rules (see [Routing rules](#routing-rules));
  a relative path is relative to the config file. `[[routing]]`: rules in the config itself, each
  `from`, `to` and `words`.
- `[kanban] board`: optional Hermes board slug.
- `[kanban] events_db`: optional absolute path of the Hermes Kanban SQLite file, for example
  `events_db = "/srv/hermes/kanban.db"`. When set, the connector still runs `hermes kanban list --archived --json`
  once, then reads every listed card's events from the `task_events` table (`task_id`, `kind`,
  `payload`, `created_at`) in one query on a read-only connection, instead of running
  `hermes kanban show` once per card. `payload` is read only for `blocked` events, and only its
  `kind`. A missing file, a missing table or column, or a locked or unreadable database fails the
  run (exit 1, `{"connector":"kanban","error":...}`); there is no fallback to `show`. Point it at the
  file of the board you sync (`--board`). Ignored in `--cli-replay` mode. Unset: one `show` per card.
- `[kanban] cache`: the file that keeps how far each card's lines were read, with `send_progress` (default `kanban-cache.json`),
  relative to the config file.
- `[kanban.tenants]`: Hermes tenant to project key (for example `demo = "DEMO"`).
- `[kanban] send_progress`, `[orca] send_progress`: `true` sends the runner's progress lines (see
  [Progress lines](#progress-lines-send_progress); default `false`). The Kanban one needs `events_db`. A
  Worker older than the progress release refuses `progress` (422): switch it on only once that Worker is live.
- `[orca] send_own_comments`: `true` also sends the owner's own comments and answers as his lines (see
  [The owner's own lines](#the-owners-own-lines-orca-send_own_comments); default `false`). Needs
  `send_progress = true` (else the run stops with a config error) and a Worker that takes 10 lines per item.
- `[orca] send_answers`: `true` also sends his answers to coded questions as `decision_answers` (see
  [His answers close their decisions](#his-answers-close-their-decisions-orca-send_answers); default `false`).
  Needs `send_own_comments = true` (else the run stops with a config error) and a Worker that takes
  `decision_answers`.
- `[orca] send_uncoded`: `true` also sends an item's questions without a code (see
  [Questions asked without their code](#questions-asked-without-their-code-orca-send_uncoded); default `false`).
  Needs `send_answers = true` (else the run stops with a config error) and a Worker that takes `uncoded_asks`.
- `[orca] send_chat`: `true` also sends each item's own Orca chat as `own_chat` (see
  [Decisions asked in an item's own chat](#decisions-asked-in-an-items-own-chat-orca-send_chat); default `false`).
  Needs a Worker that takes `own_chat`.
- `[kanban] send_beat`, `[orca] send_beat`: `true` sends each agent run's heartbeat (see
  [Heartbeats](#heartbeats-send_beat); default `false`). A Worker older than the heartbeat release refuses
  `beat_at` and `beat_note` (422): switch it on only once that Worker is live. The Orca one also sends
  `beat_idle`, which only the idle release (migration 0018) accepts.
- `[kanban] send_wait`, `[orca] send_wait`: `true` sends each waiting item's next wake (see
  [Scheduled waits](#scheduled-waits-send_wait); default `false`). A Worker older than the wait release
  (migration 0020) refuses `wait` (422): switch it on only once that Worker is live.
- `[kanban] send_body`, `[github] send_body`, `[github.issues] send_body`, `[paperclip] send_body`: `true` sends
  each card's, pull request's or issue's body (cut to
  16000 characters; a longer Kanban card first moves its review rounds and other run notes after its own
  text, so the cut keeps the brief) as the item's `body` (default `false`). A Worker older than the source-text
  release refuses `body` (422): switch it on only once that Worker is live
  ([design-source-text.md](design-source-text.md)).
- `[github.issues] token_env`: name of the variable holding the `github-issues` ingest token
  (required unless `--dry-run`). `[github.issues] lookback_days`: closed issues are sent this many
  days after closing (default 14; `--lookback-days N` overrides it for one run). `[github.issues]
  triage_waiting_on`: who untriaged issues wait on (default `human:<human>`).
  `[github.issues.triage_by_project]`: a project key's own triage waiter, for a project whose
  triage runs elsewhere (for example `DEMO = "agent:triager"`); other projects use
  `triage_waiting_on`. `[github.issues] needs_info_waiting_on`: who a `needs-info` issue waits on
  when an agent, the owner or nobody known reported it (default: the project's triage waiter).
- `[asks] file`: path of the asks file; a relative path is relative to the config file.
- `[asks] source`: ingest source name (default `asks`).
- `[asks] default_project`: project key for open asks whose project is empty or unmapped, and for closed asks with no decision keys (required). A closed decision with an unmapped project is sent with no project (Unsorted).
- `[asks.projects]`: project name to project key (for example `"demo app" = "DEMO"`).
- `[orca] bot`: the Orca bot whose items are read (required). `[orca] id_prefix`: the `external_id`
  prefix (default the bot name in lower case; pin it so a bot rename keeps the ids). `[orca] cli`:
  the Orca CLI binary (default `orca`). `[orca] closed_days`: default 30. `[orca] cache`: a JSON file
  with each worker's Orca repo id and how far each item's comments were read. Without it, every comment of the listed items
  is read and sent again (the board stores each once). `[orca] repos_from`: the
  GitHub connector's config, whose `[github.repos]` is the repo map (one map for both connectors).
- `[orca.repos]`: extra `"owner/repo" = "KEY"` entries the GitHub connector does not watch.
- `[orca.repo_aliases]`: a repo's name in Orca to its name in the repo map (`"acme/old" = "acme/app"`),
  for a renamed repo.
- `[paperclip] url`: the Paperclip server (https). `[paperclip] key_env`: the variable holding the
  read-only key (required unless `--replay`). `[paperclip] state`: the state file (relative paths are
  from the config file). `[paperclip] issue_url`: an issue link with `{identifier}`
  (`<server>/issues/{identifier}` redirects to the issue's company); `[paperclip] approval_url`: an
  approval link with `{id}` (it needs a company prefix, so it fits one company; both optional). `[paperclip] scope`: `non_routine`
  (default) or `v1`; `[paperclip] extra`: identifiers always sent in `v1`. `[paperclip] closed_days`:
  default 14. The Loopboard token is `[loopboard] token_env`, bound to source `paperclip`.
- `[paperclip] questions`, `human_users`, `answers`: see Question cards, Assigned to the owner and Answered on the board.
- `[wiki] path`: the wiki folder (required; a relative path is relative to the config file). `[wiki] hubs_dir`:
  the hubs' folder inside it (default `projects`). `[wiki] source`: the ingest source name (default `wiki`).
  `[wiki.projects]`: hub note name to project key (required; one hub per project). See [Wiki hubs](#wiki-hubs).
- `[paperclip.companies]`: Paperclip company id (lowercase) to project key; other companies are never
  read.
- `[paperclip.projects]` (optional): Paperclip project id (lowercase) to project key; it wins over the
  company key for that project's issues (see Per-project keys).
- `[paperclip] project_only` (optional): company ids of which only the issues in a mapped project are sent (see A
  company with private work). It needs `[paperclip.projects]`, and such a company must not be in
  `[paperclip.companies]`: a connector older than this key then sends nothing of it, instead of everything.

```toml
[orca]
bot = "helper"
cli = "orca"
repos_from = "connectors-github.toml"
cache = "orca-cache.json"

[orca.repos]
"acme/notes" = "DEMO"

[orca.repo_aliases]
"acme/old-name" = "acme/app"
```

`config.toml` is git-ignored; copy `connectors/config.example.toml`.
