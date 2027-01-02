# API

Every route is under `/api` and needs authentication. There is no anonymous mode.
Timestamps in responses are epoch seconds (UTC). Timestamps in requests are ISO 8601 with an
explicit offset or `Z`; a naive timestamp is 422. Request bodies reject unknown fields (422).

## Authentication and scopes

- Bearer token: `Authorization: Bearer lb_...`. Tokens are created with
  `worker/scripts/make_token.py` (see [install.md](install.md)). Each has a comma list of scopes
  (`ingest`, `read`, `write`, `docs`, `human`, `decision:ack`, `answer:relay`, `runner:hermes`, `runner:orca`,
  `plugin:<id>`) and
  may be bound to one `source`.
  `docs` allows only `PUT /api/doc-links`. `human` goes with
  `read`/`write` (never `ingest`) and marks the token as a person's. `answer:relay` goes alone, with no other scope,
  and so does each `runner:<name>` scope (one runner's queue, see [Runner queue](#runner-queue)) and each
  `plugin:<id>` scope (one plugin's report, see [Plugins](#plugins)).
- Humans and agents: a request signed in through Cloudflare Access, or with a token carrying the
  `human` scope, is a human. Every other token is an agent. Only a human confirms a task done.
- Cloudflare Access: when `ACCESS_TEAM_DOMAIN` and `ACCESS_AUD` are set, a request with a valid
  `Cf-Access-Jwt-Assertion` (RS256, audience `ACCESS_AUD`) is accepted with all scopes. Without that
  header, the `CF_Authorization` cookie (the same JWT) is checked the same way: paths behind an Access
  bypass app (`/api/decisions`, `/api/ingest`) get no header, only the browser's cookie. The
  `Cf-Access-Authenticated-User-Email` header alone is never trusted.
- Status codes for every route: `401` no or invalid credentials, `403` the credentials lack the
  scope (or an ingest token bound to another source or to none), `422` invalid body or parameters.
- Every `/api/*` response carries `X-Content-Type-Options: nosniff` and `Cache-Control: no-store`.

## Ingest (scope `ingest`)

### POST /api/ingest

Body: `{"source": "kanban", "items": [Item, ...]}`, at most 100 items, plus an optional `contexts` list (see
[Project contexts](#project-contexts) below) and an optional `switches` (see [Switches](#switches)). `source` matches
`^[a-z][a-z0-9_-]{1,31}$`. An `Item` has `external_id`, `title`, `status_category`
(`backlog|todo|in_progress|blocked|review|done|canceled`), `last_activity_at`, and optionally
`url` (http:// or https:// only), `raw_status`, `owner`, `waiting_on` (`agent:<name>`, `human:<name>` or `source:<name>`;
required on open items), `blocked_reason` (`needs_input|other`), `next_step`, `project_key`,
`epic_key`, `task_key` (`^[A-Z][A-Z0-9]{1,9}-[0-9]+$`), `merged_at`, `live_at`, `change_scope`
(`docs|tests|docs_tests|code`, what a pull request's files change; see below), `question`
(1–300 chars), `answer_how` (≤ 200) and `reply_code` (≤ 40). Absent keys leave the item's filing
unchanged. An item with a `question` must have a `project_key`, otherwise the request is 422, unless it is a closed ask (its `decision` status is not `open` and its category is `done` or `canceled`; see [Decisions](#decisions)).

Can it be merged (GitHub issues #105, #110; an open pull request with the label `on-hold` reads `on_hold` on a task's links whatever was sent): `merge_state` (`ready|draft|conflict|checks_failed|checks_running|changes_requested|unknown`)
says whether an open pull request can be merged now, or what it needs first. A payload without it keeps the stored one; null reads
as unknown. An open pull request's link carries it. A change of it alone counts as a sync change in the activity.

Not live yet (GitHub issue #119): `release` says how a pull request stands to the release of its repo: `{project, base, opened_at,
state, role, pull}`. `project` (required, a known key, else 422) is the repo's own project, whatever project the item is filed in; `base` its
target branch; `opened_at` when it was opened. `state`, for a merged one: `waiting` (on a development branch, not on a live one), `live`,
`carried` (merged into another pull request's branch, and goes where that goes) or `elsewhere` (merged into a branch nothing carries on).
`role`: `release` (an open one that brings development to the live branch) or `back_merge` (it only brings the live branch back). `pull`:
the number of the open release pull request a waiting one is in. It is sent whole each time; a payload without it keeps the stored one. It
is on no event. See [GET /api/not-live](#get-apinot-live).

Nothing to release (GitHub issue #46): `change_scope` is stored on the item (a payload without it keeps the
stored one). A merged item (`merged_at`) in `review` with no `live_at`, whose scope is `docs`, `tests` or
`docs_tests`, gets `live_at` = `merged_at` in the same write. So it counts as done, like any live pull request,
and its task leaves Review by the usual rule. A task with another open link stays open. The item's
`item.updated` (or `item.created`) event carries `change_scope` and `live_at`, and the activity reads `Done: it
only changes docs, so nothing waits for a release`. A done task whose merged pull requests all have such a
scope gives the reason `Done: its pull request only changes docs, so nothing waits for a release` (`tests`,
`docs and tests`; `pull requests only change` for several). `code`, or no scope, keeps today's rule.

Its issue still open: a linked task whose pull requests are all finished (done, or merged and live; at least one
merged), with nothing in progress or blocked, and whose only links not done are GitHub issues still open, reads
`review` with the reason `Review: its pull request is merged, but its issue is still open` (`its pull requests are
merged` for several). So does one with no merged pull request but at least one finished item or card of agent work (GitHub
issue #132), with the reason `Review: its work is finished, but its issue is still open`. A finished worker run alone, an
answered question or an approval is no finished work: such a task stays `todo`. A `todo` task with some links done and others
not started gives the reason `Todo: some linked items are done, but the rest haven't started`; `Todo: linked items haven't
started` is only for one with no link done. Closing the issue at the source makes it done by the usual rule, and a
human can also Confirm done over the open issue. It asks nothing new: what a task asks the human reads its links,
not its status.

Only a new item or one stored as `unfiled` is linked to a task, in this order: `task_key` names a
task (a merged-away task resolves to its survivor); else a ref of an open task of the item's
project appears in the title as a whole token; else the title holds **exactly one** key of the
item's own project (`project_key`) anywhere, as a whole token (`fix(DEMO-3): …`, `feat: … (DEMO-E2)`;
the same key twice is one key, other projects' keys are ignored): an open task's key links that task
(merged-away keys resolve to the survivor), an open epic's key makes a new task under it as
`epic_key` does; else `epic_key` names an open epic, and a new task
is made under it from the item (reporter = the ingest token). The item takes the task's project
and epic (`filing` `epic`, or `standalone` for a task with no epic). A stored `epic`, `standalone`
or `ignored` filing is never overwritten: a human or Hermes filing wins. Linking an existing unfiled
item writes an `item.filed` event with the `task_key` (the other changed fields go in
`item.updated`); a new item's link is in its `item.created` event. Touched epics are recomputed.
An unknown or canceled epic or task is not an error: the item is ingested as if it had no key (new
items land in `unfiled`), it is counted in `unknown_epic` or `unknown_task`, and the rest of the
request still commits. An unknown `project_key` is still 422 for the whole request.

**Follow-ups** (GitHub issue #43). An item with `follow_up: true` is a step an agent owes (the hermes-threads
rows, [connectors](connectors.md#hermes-thread-follow-ups)). It skips the linking above and is placed on every
ingest, whatever its stored filing (an `ignored` one included), in this order: the open task its `task_key`
names; else the open task of the first `about` item (`<source>:<external_id>`, at most 10) filed to one, in any
project; else the task of this request's `standing: true` item, which is itself placed like any item (its
`task_key`, else its own task with `own_task`). The item takes that task's project and epic; a changed place
writes `item.filed`. With no place it keeps the filing it has. The response counts `follow_ups_placed` (new or
moved) and `follow_ups_unplaced`.

**Full listings.** A request may carry `still_open`: the source's full set of open external ids (at most 5000).
Every open item of that source outside `still_open` and outside the request's items is closed (`status_category`
`done`, last activity unchanged) with an `item.updated` event carrying `gone_from_source: true`; the response
counts `closed_gone`. Without `still_open` nothing is closed: ingest never closes what a request leaves out.

**A record that got another id** (GitHub issue #90). An item may carry `former_ids`, at most 50 other ids the same record may
have had at its source. What is stored under one of them goes on under `external_id`: the same row, with its task, lines and
history, and with an `item.updated` event that carries `record` (`{from, to}`). Its questions and the messages not delivered
yet follow it. When both ids are stored, the row with the task stays. The other one is `canceled` with `raw_status`
`moved`, on no task and `ignored`; the lines only it had move along. An item older than what is stored changes nothing. The
response counts `records_moved`. A Worker older than this field refuses it (422).

**Which items have a task.** The response's `on_task` lists the sent `own_task` items that are on a task, however they got
there (not the ignored ones). It is always there, also for a request with no items.

**How far a source got.** A request with no items, no `contexts` and no `still_open` also gets `not_live`, the ids of the source's pull
requests that the board holds as open or not live (its connector reads those again, however old; `[]` for other sources), and `last_good_at`: when the
source's last good or partly good run was (epoch seconds, from its [run reports](contract.md)), or null when it never
reported one. A connector that has lost its place starts from there.

**Broken characters.** JSON can hold half of a surrogate pair, which a tool leaves when it cuts a text by length. No database
text can, so in every text of the request each such half is stored as `�` (GitHub issue #93). A run report's texts too.

An item with a `question` is an ask (for example from the [asks connector](connectors.md#asks-file))
and skips the linking above: its text often names another tracker's key, and it must not be linked
to that task.

- A new ask in an open category gets its own standalone task (no epic) in its project, and the item
  is filed to it (`filing` `standalone`). The task's summary is the item title; `question`,
  `answer_how` and `reply_code` come from the item and `ask_kind` is `decide`; `waiting_on` is the
  item's, and owner is the item's owner or else the source name. A `task.created` event is written.
  The task shows on Needs you as a `decide` row with that question and reply code.
- A new ask that is already `done` or `canceled` is stored with `filing` `ignored` and no task.
- A known ask is upserted as usual: it never gets a second task, and its open task takes its newest words
  (below, "Ask task words"). When it later arrives `done`, its task derives `done` from the link and leaves
  Needs you.
- The task made from an ask (its *ask task*: its origin item is the decision's own ask item and it
  carries the reply code) follows its decision's status, see [Decisions](#decisions).
- A new open ask whose new decision names a card (a task or an epic) in another project than the ask's
  gets its task in the card's project: the ask item and the task go there, the task takes that project's
  next key, and its `task.created` event carries `why` (`its decision D-12 names DEMO-4`) and `project_key`.
  A decision with no card leaves the task in the ask's project.

**Cards** (source `paperclip`; GitHub issues #4 and #5). An item may carry `cards`: every question card still pending
on that issue, at most 20, each `{id, kind, question, answer_how, context, url, asked_at, buttons: [{id, label}],
link_only, form}`. Each becomes a decision on the task the issue is filed to (`reply_code` `pc:<first 8 of id>`, `target`
`paperclip:<external_id>`, `options` the button labels, none with `link_only`), with no item and no task of its own; the
card's id, kind, buttons and `form` are kept with it. `cards` is live state: a stored card it no longer names closes, `[]`
closes them all, and an item without the key changes nothing. `settled_cards` (`{id, answer, answered_by,
answered_at}`, at most 50) says how a card ended: with an `answer` its decision is `done` with that answer, without one
`moot`. An issue that is `done` or `canceled` closes its cards whatever it sends; a card pending again reopens. An item
skipped as older changes no card. The response counts `cards_created` and `cards_closed`. A card is answered at its
source, so the answer route refuses it (409 `answer_at_source`). Other sources' `cards` are ignored.
`form` (GitHub issue #73) says the card may also be answered here, where that is switched on
([card-answer](#post-apidecisionsreply_codecard-answer)): `{version, type, ...}`, `version` the source's fingerprint of the
card as sent (16 to 64 hex characters). `type` `confirm` is the card's two buttons: `reason` (`no`, `optional`, `required`:
whether the second takes one), `reason_label`, and for a card with a list to tick `options` (`{id, label, note?}`), `min`,
`max`, `selected`. `type` `questions` has `questions` (1 to 8, each `{id, prompt, note?, required, mode, options, other}`,
`mode` `single`, `multi` or `text`; `other`: he may type his own answer). `cut: true`: the text sent is shortened. A
`link_only` card's form is dropped. A card he answered here whose answer is still on its way closes with what the source
says of it, like an open one.

An ask may carry a `decision` object (a decision record, see [Decisions](#decisions)). It needs
`question` and `reply_code` on the item, else 422, and it is upserted whatever `skipped_older`
says. A payload without `decision` is handled as before.

An item may ask for **its own task** (the [Orca connector](connectors.md#orca-items) sends these; all
optional, other payloads are unchanged): `own_task` (bool), `task_description` (1–2000 chars) and
`task_done_when` (1–300). A new or `unfiled` item with `own_task` and a `project_key` that matched no
task key, title ref or epic key gets a new standalone task in its project: summary = title,
goal, description and done when read from the item's source text (below; else no goal, "Created from
<origin>" and the auto default), owner and `waiting_on` from the item, reporter = the ingest token; the
item is its origin. An item without a project stays `unfiled` until a later post brings one. When it
matched an `epic_key`, the task made under the epic takes the same text.

**Source text** (optional, [design-source-text.md](design-source-text.md)): `body` (at most 16000
chars), the source's own text (a GitHub issue or pull request, Kanban card or Paperclip issue body), else `task_description`, plus
`task_done_when`. Stored on the item (`body`, `done_means`; never in its events); an absent key leaves
the stored text. A task made from the item (by ingest or by filing) takes its goal (a first sentence),
description (the body without its done-when block) and done when (a "Done when" section or label, Orca's
done-means, or a checklist) from it, and each later post with text updates them, with a `task.updated`
event, until a person edits the task's goal, description or done when.

`task_refs` (at most 10, each `KEY-n` such as `OPS-1`; the [Paperclip connector](connectors.md#paperclip-issues-and-approvals)
sends the issue's identifier) become the refs of the task made for the item (its own task, or the
task made under its `epic_key`), once, when that task is made; a later post never rewrites them, and
an item linked to an existing task leaves that task's refs alone. Title refs then file every new or
`unfiled` PR of the same project whose title names one (`fix(OPS-1): …`). A ref that breaks the
pattern, or more than 10, is a 422.

`claims` (at most 50 of `<source>:<external_id>`) lists items of any source that belong to the
item's task, such as its PRs and workers (a GitHub PR claims the Kanban card its branch names). A new
or `unfiled` item that sends `claims` and a `project_key` and matched no task key, title ref or title
key (before the `epic_key` step and before making an `own_task` task) **joins** an
existing task when every stored claimed item of another source is filed to that one task, none of
them is `unfiled`, the task is not canceled, is in the item's project and was not made from an item
of the same source; a partial overlap never joins. Then, on every ingest of the item (changed or
not), each claimed item that is stored, `unfiled` and in the task's project (for an Orca item: or in the item's own
`project_key`) is filed to the item's task (`item.filed` event with `claimed_by`); one filed to another task is left
there and counted in `claims_elsewhere`; one not stored yet is skipped and filed by a later ingest.

An Orca item that claims exactly one GitHub issue (`github-issues:<owner/repo>#<n>`) **shares one task** with it, in
any project and whichever arrives first (GitHub issues #49 and #70). The Worker stores that issue on the item
(`issue_ref`; a post without the claim clears it, and neither is an event). Right after the task key step, a new or
`unfiled` item joins the task its issue is on, whatever its other claims are on, and a new or `unfiled` issue joins
the item's task, even when it asks for its own (`own_task`) or names an epic. The task keeps its project, so an issue
whose title names another project's epic takes the item there. A new item whose issue is not stored yet stays
`unfiled`, with no task of its own, until the issue arrives or 45 minutes have passed. Auto-filing and the filing reader
leave an `unfiled` item that links an issue alone for those 45 minutes, also once the issue is there: the item's next sync files
the two together (GitHub issue #112). An item that names its task (`task_key`) or epic does not wait. It holds for a task that is not canceled,
and while one Orca item names the issue. An item and an issue that already have two tasks keep them
(`claims_elsewhere`): merge them by hand. The write API refuses a second task for such an issue (409, see
[Filing](#post-apiitemsitem_idfiling)). Deploy the Worker, with its migration, before the connector sends the claim.

While an `own_task` item is open and is its task's origin, the task's `waiting_on` follows the
item's (a `task.updated` event when it changes) on the post that creates the item or changes its
`status_category`, `raw_status`, `owner` or `waiting_on`. A post that re-sends the same values leaves
the task alone, so a waiter set on Loopboard stands until the source changes.

A closed item names nobody, so an open task never waits on the owner because of one (GitHub issue #104). When the record a
task was made from is closed and another of its records is open, a waiter that is a person moves to whoever the open
records name: a running worker first, then the newest. An untriaged issue names nobody, so the closed record's own agent
comes before the issue's triage waiter. It stays the owner while an open record names him, while a question of the task or
a decision linked to it is open, and when the waiter was set by hand (the newest event that names it is `via` `api`). The
ingest checks the items it closes and the 15-minute cron every task, so an answer that comes after the close counts too. It writes a `task.updated` event and moves no clock.

`decision_codes` (at most 20 reply codes) names decisions to link to the item's task, on every ingest
of an item that has a task. A decision with no task and no epic is linked (`link_how` `task`, a
`decision.linked` event whose `why` names the item, `seq` bumped) when its project is unset, is the
task's project, or was only given by default (`link_how` `project`); it then takes the task's
project. A decision filed to another project in any other way is left and counted in
`decision_link_refused`; unknown codes are ignored. An `own_task` item never needs a `question`: its
task waits on the human with no Needs you row of its own, and the named decision keeps its row.

`asked_codes` (at most 20 objects `{code, chat}`, no other keys) names decisions the item's bot asked earlier,
each with the Orca chat that posted it. Each links like `decision_codes`, but only a decision whose `asked_in`
is an `orca_chat` with that same chat as its reference (an ask born in that chat), so a code an agent wrote on
an item without registering it there links nothing (`why` `asked on <source>:<external_id>`). And on the Orca
source, a worker item (`<bot>#<n>/<dispatch id>`) links each decision whose `asked_in` is an `orca_worker`
with its dispatch id as the reference, to the task of the worker's own item (`why` `asked by
<source>:<external_id>`). An Orca item may also send `own_chat` (its Orca chat id, at most 100 characters, only
when no other item of its bot shares that chat; LOOPBOARD-181): each decision whose `asked_in` is an `orca_chat`
with that chat as its reference links to the item's task while it is open, or when it was asked within the last
day (`why` `asked in the chat of <source>:<external_id>`); a worker item's `own_chat` and one from another source are
ignored. In each case the first link wins (`decision_codes`, then `asked_codes`, then workers, then the own chat),
and the project rule above applies; a decision with a task or an epic is never moved.

`decision_answers` (Orca source only, at most 20 objects `{code, text, at, by, ref}`, no other keys; loopboard#58)
carries the owner's answers given on the item to its coded questions: `code` a reply code (`D-<n>`), `text` his
words (1–2000 chars, the decision keeps the first 300), `at` when he answered (epoch seconds), `by`
`human:<login>`, `ref` the source's own id for the answer. Each answers its decision when that decision is a
Hermes ask (source `hermes-asks`) still `open`: status `answered`, his words as `answer`, `answered_by` and
`answered_at` from the answer, `answered_via` null, and one `decision.answered` event with `via` `orca` and the
payload `{from, status, answer, answered_by, item, ref}`; the ask's own task closes as on any answer. Nothing is
queued for the asker, who asked in that same place. The first answer per code wins; a decision already answered
anywhere is left as it is, so a resend changes nothing. The response counts them as `decisions_answered_on_item`.
Another source's `decision_answers` are ignored.

`uncoded_asks` (Orca source only, at most 10 objects `{ref, chat, at, options, open, answer}`; loopboard#108) are the questions the item's bot
asked there without a code. Each is joined to the one coded question asked in the same `chat`, within 2 minutes of `at` (epoch seconds), with the
same `options` (a letter in front, "(recommended)" behind and capitals don't count; a choice of 60 characters or more also fits when one is the start
of the other). Two possible twins on either side: none is joined. The twin links to the item's task like a code the item names, and `answer`
(`{text, at, by, ref}`) answers it like `decision_answers`. The options of the one marked `open` stay on the item: without a twin, its task's
`ask` carries them as `choices`, with the place to answer in `answer_how`.

**Filing hints** (the [GitHub connector](connectors.md) sends them with `filing_hints = true`; optional):
`branch` (the PR's head branch, 1–200 chars) and `closes` (at most 20 issue numbers ≥ 1 that the PR
body closes; stored sorted, without repeats). Both are stored on the item and read only by the
auto-filing run ([Filing suggestions](#filing-suggestions)); an absent key leaves the stored value.

**Labels** (optional): `labels` (at most 20 strings of 1–50 chars), the source's labels (GitHub issue
and pull request labels; the GitHub connectors send them with `labels = true`). Stored on the item (a
repeat is dropped) and read by the change type rules ([Filing format](#get-apiformat)); an absent key
leaves the stored labels. The `task_key` or `epic_key` an item sends is stored as its `named_key`
(the format check reads it).

**Progress** (optional, [design-task-page-f.md](design-task-page-f.md) § Part A; the Orca and Kanban
connectors send it with `send_progress = true`): `progress`, at most 10 lines the runner wrote on its own
record (its newest 5; with the Orca connector's `send_own_comments`, also the owner's own newest 5 on the item,
`by` `human:<owner>`, an answer under `ref` `answer:<event id>`; GitHub issue #9), newest first, each `{ref, at, by, kind, text}`: `ref` (1–80 chars) the source's own id for the line
(an Orca event id, `report:<dispatch>`, `comment:<id>` or `event:<id>` for Kanban), `at` (ISO 8601 with an
offset, at most 1 hour ahead, else 422 for the request) when it was written, `by` (1–64) who wrote it, `kind`
`comment|report|result|blocked`, and `text` (1–300 chars after stripping) plain text. Each line is stored once
per item and `ref` (a re-sent line keeps its first text; only a `report` takes the `by` it is sent with now, GitHub issue #103), on every ingest that sends it,
whatever `skipped_older` says; no event row is written for it. A payload without `progress` is unchanged.
Deploy the Worker before a connector sends `progress`: an older one refuses the key (422).
An older Worker refuses more than 5 lines per item (422): deploy this one before switching `send_own_comments` on.

**Heartbeat** (optional, [design-task-page-f.md](design-task-page-f.md) § The heartbeat marker; the Orca
and Kanban connectors send it with `send_beat = true`): `beat_at` (ISO 8601 with an offset, at most 1 hour
ahead, else 422 for the request) is the agent run's newest sign of life, and `beat_note` (at most 120 chars
after stripping; blank is null; only with `beat_at`, else 422) the short note it carried. A newer `beat_at`
replaces the stored beat and its note; an older one, or a payload without it, keeps the stored beat, so a
run's last beat stays after it ends. No event row is written for a beat. The task views read it into
`agent_state` (below). Deploy the Worker before a connector sends either key: an older one refuses them (422).
`beat_idle` (optional, strict boolean, only with `beat_at`, else 422; GitHub issue #26) is `true` when the run
has ended its turn and sits idle at its prompt, waiting for input (an Orca worker with `activity: idle`); such a
run reads Not working, never Quiet. Idle is live state, not a beat: every payload says it afresh, even when its
`beat_at` is not newer than the stored one, and a payload without it (or with `false`) stores not idle. No event
row is written for it. Deploy the Worker that accepts it before a connector sends it: an older one refuses it
(422).
`wait` (optional object; GitHub issue #7, [design-waiting-label.md](design-waiting-label.md)) is the scheduled
wait of an item that waits on its source: `{"until", "event"}`, `until` the next wake (an ISO 8601 time with an
offset, else 422) and `event` what can wake it sooner (at most 80 characters after stripping; blank is null), both
optional and null when nothing is booked. Unknown keys are refused (422). The Orca and Kanban connectors send it
with `send_wait = true`. Like `beat_idle` it is live state: each payload says it afresh, and one without it clears
a stored wait; an item that never sent one is never touched. No event row is written for it. The task views read
it into `wait` and the stalled rules (below). Deploy the Worker that accepts it before a connector sends it.

Items without `question` behave as before. Deploy the Worker before a connector sends `question`,
`answer_how` or `reply_code`: an older Worker refuses unknown item fields (`extra="forbid"`, 422).

Response 200: `{"accepted","created","updated","skipped_older","unknown_epic","linked_task",
"auto_tasks","unknown_task","ask_tasks","decisions_created","decisions_updated",
"unknown_decision_task","decision_rejected","decision_fields_dropped","own_tasks","claims_filed",
"claims_elsewhere","decisions_linked","decision_link_refused","title_key_links"}`. `unknown_epic` / `unknown_task` count the items whose key was
unknown or canceled (a title key only when it was the one key and nothing earlier linked the item),
`linked_task` the items linked by key or ref, `auto_tasks` the tasks made
from epic keys, `title_key_links` the items linked by a key in the title (task or epic), `ask_tasks` the tasks made for new open asks, `own_tasks` the tasks made for `own_task` items,
`claims_filed` the claimed items filed, `claims_elsewhere` the claimed items left on another task,
`decisions_linked` / `decision_link_refused` the named decisions linked or left (each 0 when none). Ingest is idempotent; a
payload older than the stored `last_activity_at` is skipped. 403 if the token is bound to another source or is an ingest token bound to no source.
See [connectors.md](connectors.md).

#### Project contexts

`contexts` (at most 100; the [wiki connector](connectors.md#wiki-hubs) sends it with `items: []`) carries a
project's read-only context from its wiki hub (GitHub issue #42): `[{"project_key", "hub", "summary", "topics":
[{"name", "path", "line"}]}]`. `hub` and each topic's `path` are note paths relative to the wiki folder (relative,
end in `.md`, no `..` segment; the form of a note [doc link](#doc-links-scope-docs)) or null when there is no page;
`summary` is at most 600 characters, a topic's `name` 1-200 and its `line` at most 300; at most 30 topics. Each
project's context is replaced whole, with `synced_at` = the request time. An unknown `project_key`, or one key
twice, is 422 for the whole request (items included); contexts are checked before anything is written and stored
after the items. The response then also has `contexts` (how many were stored); without `contexts` it is the
response above, unchanged. Loopboard never edits a context: the wiki is the one place to write it.

#### Switches

`switches` (GitHub issue #136; the [GitHub connector](connectors.md#the-list-of-switches) sends it with `items: []`): `{"repos": [...], "reports": [...]}`. `repos` names
every repo that has a list, and the board drops the list of any other repo of this source. At most 50 reports a request, each replacing its repo's last one whole:
`{repo, project, state, switches, broken, others_on, problem}`.

- `state`: `read`; `none` (the live branch has no list yet); or `failed`, with `problem`, one plain line of at most 300 characters. After `failed`, and after `none` for a repo
  that had a list, the last good list stays.
- `switches` (at most 300): `{key, on, name, what, kind, since, starts, waits_for, next, next_is, task, on_hold, test, cleanup, ended, careful, pull}`. `key` is the setting's
  name and `on` whether it is on; the rest is its [entry](connectors.md#the-list-of-switches). There is no field for a value, and an unknown field is a 422.
- `broken`: `{key, on}` of each entry that can't be read. The board goes on with the words it had; `on` null leaves that as it was too.
- `others_on`: how many settings are on that the list does not name.

An unknown `project` is a 422 for the whole request. The response then also has `switches` (how many reports were stored). Two D1 calls and one batch.

### POST /api/ingest/messages

One message of the [connector contract](contract.md): today `run.report`, how a source's run went. Body:
`{"contract": 1, "id", "type": "run.report", "run": {"outcome": "good|partly_good|failed|off", "records"?, "unchanged"?,
"skipped"?: [{"id", "reason"}], "skipped_total"?, "reason"?, "every_minutes"?}}`. The source is the token's own, so a token
bound to none gets 403 and a source in the body is ignored, like any unknown field. 200 `{"accepted": true}`. It replaces what
the source's last report said (one row per source) and writes no event. The path starts with `/api/ingest`, so a Cloudflare Access
bypass for that path covers it too. `run.started_at` is optional: a report whose run started before that of the last report is
accepted and changes nothing.

### GET /api/ingest/gateway

Scope `read`. What waits at the [gateway](gateway.md): `{"connected", "answers"?, "sources": [...]}`. `connected` is false while
this board has no gateway, and `answers` is false when it does not answer; `sources` is then empty. Each source has `name`, `label`,
`every_minutes`, `switched_on`, `waiting` (messages not on the board yet), `waiting_since`, `set_aside_total`, `set_aside`
(the newest 50: `{id, record, type, title, reason, by, at, url?}`, `by` is `gateway` or `board`, `url` the record's page when the board has one) and, only while a listing is held, `held`:
`{code, at, records, open_records, ids}` (at most 500 ids). 200.

### POST /api/ingest/gateway/{source}/retry

Scope `write`. Try a set-aside message once more: `{"id"}`. 200 `{"state": "used|waiting|aside", "reason"}`: on the board, sent but
not answered yet, or set aside again. 404 for an unknown source or without a gateway, 409 when the message is not set aside (any more),
503 when the gateway does not answer.

### POST /api/ingest/gateway/{source}/dismiss

Scope `write`. Take a set-aside message off the page: `{"id"}`. 200 `{"state": "dismissed"}`. Nothing changes on the board. A newer
version of the record arrives as always; the same or an older one that still can't be used stays off the page. 404, 409 and 503 as above.

### POST /api/ingest/gateway/{source}/held

Scope `write`. Decide on a held listing: `{"code", "action": "close|keep"}`. `code` stands for exactly the records that `held` showed.
200 `{"closed": <n>}`. 409 when they changed since: read them again. 404 and 503 as above.

## Reads (scope `read`)

### Kinds

The board's rules ask what kind of record something is, never which source it came from ([rules-by-kind.md](rules-by-kind.md)).
A link, the item of an activity row and each part of `links_summary` say it: `kind` (`work`, `run`, `change`, `request`,
`question`, `follow_up`, `context`; [contract.md](contract.md)), `agent: true` when its source shows whether an agent works, and
`acts: true` when the task page asks what may be sent about it. `queue` in `links_summary` is the queue its agent reads.

### GET /api/health

`{"ok": true, "principal": "<name>", "answer_enabled": <bool>, "obsidian_vault": "<name>", "obsidian_prefix": "<folder>"}`.
200. `answer_enabled` is true only for a
signed-in Access session while `DECISIONS_ANSWER_ENABLED` is `true`; a token always gets false, whatever its
scopes. The web shows the answer controls only when it is true. `obsidian_vault` and `obsidian_prefix` are the
Worker vars `OBSIDIAN_VAULT` and `OBSIDIAN_PREFIX` (`""` when unset); with a vault, the web opens wiki note links
as Obsidian deep links ([install](install.md#wiki-note-links-obsidian)).
`nudge_enabled: true` is added only while the Worker var `NUDGE_ENABLED` is `true` (the nudge,
[POST /api/tasks/{key}/messages](#post-apitaskskeymessages) kind `comment`); switched off, the key is absent and
the response is the one before the nudge. The web shows the nudge box only when it is true.
`bump_enabled: true` is added the same way, only while the Worker var `BUMP_AGENTS` holds an agent map (the bump
box, [Runner queue](#runner-queue)); the web then loads the queue of every open task that waits on an agent.
`telegram_topic_url` is added only while the Worker var `TELEGRAM_TOPIC_URL` holds a plain https URL (the start of
a Telegram topic link, e.g. `https://t.me/c/<chat>`, trailing slash dropped); the web links a decision asked in a
Telegram topic to `<telegram_topic_url>/<topic>` ([install](install.md#telegram-topic-links)).
`plugins` (`["sandboxes"]`) is added only while the Worker var `PLUGINS` names plugins this build has; the web shows a menu
row or a chip for each ([Plugins](#plugins)).

### GET /api/projects

List of `{id, key, name, created_at}`. 200.

### GET /api/sources

`{"sources": [Source, ...]}` by name: every source with a live ingest token, and every one that ever reported. A `Source` has
`name` and `state` (`good`, `partly_good`, `quiet`, `off` or `unknown`; see [contract.md](contract.md#what-the-board-does-with-it)),
worked out at this read. A source that reports through the [gateway](gateway.md) is `off` while it is switched off there; the board
asks at this read, for at most 2 seconds, and without an answer goes on with what it last knew. One that has reported also has `last_heard_at`, `last_good_at` (null when it never had a good run),
`last_run` (the last outcome), `reason` (of a failed last run, else null), `records`, `skipped_total`, `skipped`
(`[{id, reason}]`, at most 50) and `every_minutes`. `route` says how it reports: `gateway` or `direct`; for one on the gateway a
skipped record also has `url`, its page, when the board knows it. `notes_only` is true for a source that sends project notes and no work. 200.

### GET /api/board

Query: `project` (key), `waiting_on` (`agent|human|source`). Response 200:
`{"columns": [{column, label, count, warn, cards: [...]}]}` for backlog, todo, in_progress,
review, done. A card has `id, key, title, goal, project_key, column, stage, progress, owner,
waiting_on, waiting_since, stalled, flags, review_owner, change_type, change_class, change_type_source,
change_type_confidence, format_missing, format_notes` (see [Filing format](#get-apiformat); `format_missing` is `[]`
for a done or canceled epic). Canceled epics and Done epics older than 7 days are hidden. `goal` (the description) is null on epics created before it was required.

`stage` and `waiting_on` are worked out from the epic's tasks and their linked work (issue #47; the rule is in
[design.md](design.md#workflow-five-columns-the-owners-call-refined-by-a-pm-council-2026-11-12), "Stage and
waiting-on follow the work"), the way `next_up` is. The values set by hand (`POST`/`PATCH /api/epics`) stay stored
and still decide while the epic has no linked work (stage) or nothing open (waiting-on), and always for a done or
canceled epic. When a card shows another value than the stored one, the stored one rides beside it as `stage_set`
or `waiting_on_set`; both keys are absent when the two agree. The `waiting_on` filter reads the shown value.

A task whose only blocked links are ones blocked for the owner's input (reason `needs_input`, waiting on a human)
carries `blocked_needs_input` without `blocked` (issue #35): it is his turn, not stuck, so the web shows one
"needs you" label, not "blocked" beside it, and its `reason` reads `In progress: a linked item waits on you`. A link
blocked on anything else (or waiting on him with another reason) keeps `blocked`. Epic flags follow from their tasks.
Such a task also reads `waits_on_you: true`, and when it has no question of its own (an Orca Needs-you item; a
Kanban card asks its own) nor an open decision, its task page `ask` is the item's: `decide`, the `input` text
below, `answer_how` `Answer it in Orca, item <ref>.`, no reply code. Needs you is unchanged: it lists the item's
decision, if any, as its own row, never this ask a second time.

`needs_input` (only when its `flags` hold `blocked_needs_input`) says what that label stands for: one
`{task_key, kind, text, source, ref, url}` per open task that asks the human something, in task order. A task
asks (first match wins): `question`, its stored question while the task or a blocked-on-input link waits on
a human and its decision, if any, is still `open` (answered on the task page; `source`, `ref`, `url` null);
`input`, a live link blocked with reason `needs_input` that waits on a human, such as an Orca Needs-you item
or a Kanban card (`text` is the link's `next_step`, else `What should card <id> do next?` for a card; `url`
the link's, null for an Orca item); `pr`, a linked open GitHub PR that waits on a human, or any linked open
PR when the task does (`text` `PR #<n> waiting for your review`, `ref` `<owner>/<repo>#<n>`); `card`, the oldest open
question card on its Paperclip issue (after `question`; `url` the card); `assigned`, a Paperclip issue assigned to
the human (last). A task that
waits on a human with none of these raises no label; it lists in [Stalled](#get-apistalled) with
`no_question: true` unless it sits in the quiet Backlog (`in_backlog`, see the Tasks board). Task views (epic page, task page, tasks board) carry the task's own `needs_input` the
same way.

### GET /api/needs-you

Query: `project` (key), `limit` (1-100), `offset` (0 or more), `sort` (`asc` oldest first, the default, or `desc`
newest first; the date sorts inside each answer-kind group). What waits on the human, each row with its
question (docs/design-needs-you-questions.md). 200. Every row:
`{kind: "task"|"epic"|"release", id, ref, title, project_key, epic_key, url, waiting_on, waiting_since,
reasons, ask_kind: "decide"|"review"|"release"|"confirm"|"later", question, answer_how, reply_code,
context, auto, missing_question, items, decision, in_words?}`. `decision` is the row's decision as
`GET /api/decisions/{reply_code}` shows it (`seq`, `events` newest 20), or null when the row has no
decision; read it inline instead of one GET per card.
Without `limit` the body is the bare array of all rows (MCP and older clients). With `limit` the body is
`{rows, total, to_answer}`: the page of rows in the same order, `total` every row, and `to_answer` the rows
that are not `later` (the sidebar count, so a page of 1 gives it). Page `offset` by the rows already shown.
The rows and their decisions come from one list read: one decisions query per 90 reply codes.
`card` (task rows only) is the task the row's strip names: the open task its decision is linked to, else the row's own
task, as `{key, title, links_summary, last_activity_at}` plus `pr_counts`, `agent_state` and `wait` when that task has
them, each as on a [task card](#get-apiprojectsproject_keytasks). It comes from the tasks the list already loads.
The web opens a row on `card`, where that task's agent and actions are (loopboard#108). An open question about a task that asks to
merge its open pull request (it names the pull request, or the task has only one open and it names none) stands for the board's own
"Merge PR ...?" row; answered, that row comes back.
`context` is the task description or epic goal, unchanged (a Release row lists its items' titles). `auto` is true when the question was computed rather than
stored; `missing_question` only for the "no question recorded" fallback. `items` is null except on
`release` rows: `[{ref, title, url, project_key, why?}]` of what waits for the release, oldest first, those with a `why` last.
`reasons` (`waiting on you`, `awaiting your approval`, `awaiting your confirmation`,
`merged, not live`, `blocked: needs your input`, `an agent asked you`, `assigned to you`, `optional question`) stays for older clients.

Merged-not-live work always folds into the Release row of the project whose repo is released, whether or not its task
also has a row of its own and whatever its `not_before`.

Task rows: open tasks waiting on a human, awaiting confirmation, blocked on input, or merged but
not live (the last only with an own ask, e.g. a stored question). The task's own ask ignores its merged-not-live links and flag; first match wins:
1. `not_before` in the future → `later` (question as below; only the task's own row moves); so does a stored `question`
   while a task that `blocks` this one ([relations](#post-apirelations)) is open, and the row then has
   `waits_for: [{key, summary}]`, those tasks. A task that an agent called done but nobody confirmed is still open; one that
   is done or canceled holds nothing. Such a row does not count in `to_answer`, and its task is not `waits_on_you`;
   so does a question its agent marked as optional, with `optional: true` ([Decisions](#decisions));
2. a stored `question` → its `ask_kind` (default `decide`), `answer_how`, `reply_code`; without one, the oldest open
   question card on its Paperclip issue ([Cards](#post-apiingest)) → `decide`, the card's question, `url` the card,
   and `more_questions` when others wait on the same issue. No card row while another open decision (a D-code) is
   linked to the task: that one has its own row, and the task page shows both;
3. awaiting confirmation → `confirm`, `The agent says this is done. Is it?`,
   `Press Confirm done, or tell your agent what is missing.`, no reply code. The row (and the task page's `ask`) has
   `proof: {criteria, check, note, links}`: what should be true now (`acceptance_criteria`), its one check at the end (`end_check`), what its agent last wrote back about the
   task (`{text, at}`, at most 280 characters, or null) and the documents linked to the task except its design and plan
   (`[{kind, title, ref}]`, `[]` when no proof is linked). Nothing confirms it but the owner;
4. (merged-not-live work: never the task's own ask; it folds into the Release row, above);
5. blocked on input with a linked Kanban card `<id>` → `decide`, `What should card <id> do next?`,
   `Read the block reason on the card, then reply to your agent:`, reply `<id>: <answer>`;
6. a linked open GitHub PR `<owner>/<repo>#<n>` that can be merged and the task waits on a human → `review`,
   `Merge PR <repo>#<n>?`, `Reply to your agent:`, reply `merge <repo>#<n>`. When its `merge_state` is unknown the question is
   `Look at PR <repo>#<n>: the board could not read whether it can be merged.` One that cannot be merged yet is no
   question: a task that waits on the owner for nothing else reads `waiting_on` as the pull request's (its agent, `source:CI`
   or `source:github`; the stored waiter stays), and with a source as waiter its view has `pr_need`, such as
   `PR #7 has a failed check`;
7. a linked Kanban card in review and the task waits on a human → `review`, `Approve card <id>?`,
   `Reply to your agent:`, reply `push <id>`; then an open Paperclip issue assigned to the human → `decide`,
   `<id> is assigned to you. What happens next?`, no reply code, `url` the issue (the task page's `ask` carries it too);
8. otherwise: a task waiting on a human with nothing above gets no Needs you row and is not
   `waits_on_you` (it still shows on the board, or behind its Backlog, and in Stalled unless it sits in
   the Backlog); the agent fills in its question. (Epic rows still show `decide`,
   `No question recorded yet.`, `Ask your agent about this task:`, `missing_question: true`.)

Release rows: one per project whose repo has something waiting (`release.state` `waiting`), whatever project its tasks sit in and
whether it has a task at all (GitHub issue #119). Merges back and changes to docs or tests only are items with a `why` (as in
[GET /api/not-live](#get-apinot-live)) and are not counted; a project with nothing else gets no row. A pull request whose source never sent
`release` counts as before: a merged-not-live link of an open task, for the task's project. `id` is the project id,
`ref` `release:<PROJECT_KEY>`, title `<Project name>: N merged, waiting for the release`, question
`Release <Project name> to its live branch?`, `Reply to your agent:`, reply
`release <project key lowercased>`, `waiting_on` null, `waiting_since` the oldest merge.

Epic rows: only an open epic whose own wait is on a human, with its stored question or the
rule 8 wording (reply `<EPIC_KEY>?`). Task-derived reasons show once, on the task. The epic's own wait is its
stored `waiting_on` while it has its own question, or while it has no open task; otherwise its waiter follows its
tasks (see [GET /api/board](#get-apiboard)) and an ask of one of them lists as that task's row (issue #47). One Done
epic still lists: one with its own question whose last open tasks were closed at the source (issue #66).

A task or epic row whose `reply_code` has a decision (see [Decisions](#decisions)) that is no longer
`open` (answered, picked up, done, failed, moot, expired, dropped) is left out at once, before its
task closes. A reply code with no decision row lists as before. Release rows are never affected.

Order: groups decide, review, release, confirm, later; oldest `waiting_since` first in each, in later the optional ones last. With
`project`, only that project.

### GET /api/not-live

Everything that is not on the live branch yet, per project whose repo is released (GitHub issue #119). Scope `read`. `?project=KEY` gives
one project (404 when unknown); `?rows=false` leaves `repos` and `switches.rows` out. At most four D1 queries, however many pull requests and switches there are.

`{projects, waiting, tracked}`. `waiting` is the sum over the projects. `tracked` is false while no pull request has said how it stands to
its release: the list then follows the older rule and may miss an old one. Projects: the one that waits longest first, then those with only
open pull requests, those with nothing last. Each is
`{key, name, waiting, in_release, open, apart, elsewhere, since, open_since, repos}`: `waiting` counts the merged ones users will get (`in_release` of
them are in an open release pull request), `open` the open ones, `apart` what users will not notice, `elsewhere` those merged into a branch nothing carries on; `since` and `open_since` are the oldest of each, or null.
Each of `repos` is `{repo, releases, merged, open, apart}`, every list oldest first:

- `releases`: the open release pull requests, each with `merged`, what is in it;
- `merged`: merged and waiting, in no release pull request;
- `open`: the open ones. `state` is `draft`, `checks` (running), `ready`, `on_hold`, `needs_work` (`need`: `conflict`, `checks_failed`,
  `changes_requested` or `agent`) or `unread` (whether it can be merged could not be read);
- `apart`: the merged ones not counted as waiting, with `why`: `back_merge`, `docs`, `tests`, `docs_tests`, or `elsewhere` (merged into a branch that
  nothing carries on, so it is not on development).

A row is `{ref, number, title, url, state, at, base, task, need?, why?, release_pull?}`: `at` is when it was merged, or opened; `task` is
`{key, title, project_key}` or null. One leaves the list once its source says it is live, or a deploy of it is reported.

`switches` (GitHub issue #136) is on each project once any repo ever sent a [list of switches](connectors.md#the-list-of-switches), and absent before that. Null: none of
the project's repos has a list yet. Everything about dates and tasks in it is worked out when it is read. A date is `{at}`, or `{at, day: true}` for a day without a time (`at` is
then its start, Jakarta time). It has:

- `stopped`, `off`, `testing`, `starts`, `cleanup`: how many are in each group; `on`: on for everybody; `others_on`: on, but not in the list;
- `red`: per group how many need a look, because they are `late`, `forgotten` or `task_closed`; `forgotten`; `careful`, how many left over ones have a warning;
- `yours`: the next thing the owner gets, `{id, name, at, next_is}` or null; `overdue`: the ones he should have had, oldest first;
- `result`, `starts_at`, `stopped_since`: the first date of its group, or null;
- `lists`, per repo: `{repo, state, read_at, reported_at, problem, silent}`. `read_at` is when the shown list was read, `silent` that no report came for a day;
- `rows`, in page order (in each group first what needs a look: `late`, then `forgotten`, then `task_closed`; after those what has a date, what has none, and what is on hold;
  in `cleanup` first those with a warning, then the last one that ended): `{id, key, repo, group, name, what, on, kind, since, next, due, due_is, test, ended, task, late, forgotten, task_closed, yours, waits_for?, next_is?, on_hold?,
  cleanup?, careful?, pull?, kept_at?}`. `due` is the date to show and `due_is` which one it is: `next`, `result` or `starts`. `late`: a date passed without news. `forgotten`: off, not on
  hold, and no reason or next date. `task_closed`: its task is closed and it is still off or stopped. `task` is `{key, title, status, project_key}`, with only the key when the board does
  not have it. `kept_at`: its entry can't be read now, and these words are from then.

### GET /api/stalled

Query: `waiting_on` (`agent|human|source`), `project` (key). Stalled epics (`kind: "epic"`) and
stalled tasks (`kind: "task"`, with `epic_key`; tasks of canceled epics are left out). A task
stalls when it is open and no work on it or on a live link moved for longer than the smallest stall
threshold of its links' sources. What counts as work moving is under [The stalled clock](#the-stalled-clock). A task with no live links (planned work nobody has started) uses
the threshold of the `planned` source instead, 168 h (7 days) unless set with
`PUT /api/sources/planned`. An open epic (todo, in progress or review) stalls on its open items:
the smallest stall threshold among their sources, over the newest open item. With no open items
but open tasks (status todo, in progress or review), it uses the `planned` threshold (168 h unless
set with `PUT /api/sources/planned`) over the newest of the epic's and those tasks' activity; done
and canceled tasks don't count. Otherwise it uses 24 h over its own activity. An epic row's
`waiting_since` (and `stalled_for_hours`) is measured from the same point, and its `waiting_on` (and the filter) is
the one the board shows. 200.
A scheduled wait decides first, for tasks, epics (over their open items) and items alike (GitHub issue #7; see
`wait` under the Tasks board): a check booked in the future never stalls; one more than 2 hours past
(`WAKE_GRACE_SECONDS`) with no activity on its item since stalls, and the task row carries `check_due_at` (when the
check was due; absent on every other row); with nothing booked the thresholds above apply.
A task that waits on a human with nothing to answer (no open question, no blocked-on-input link waiting
on a human, no open PR waiting on one, not awaiting confirmation and with no merged-not-live link) lists at
once, whatever its threshold, with `no_question: true` ("waiting on you, no question"); the field is absent
on every other row. A row whose `waiting_group` is `nobody` (`waiting_on` null) has nobody holding it: a task nobody
has taken (`not_started`, see the Tasks board) or an epic whose next task is one. `untouched: true` marks a task with
only GitHub issues behind it, none assigned, that does not wait on the human; the Stalled screen folds those under one
count and the menu's badge leaves them out (loopboard#64). Tasks in the quiet Backlog (`in_backlog`, see the Tasks board) never list, as tasks of
a parked epic never do.

#### The stalled clock

Only real work moves it (loopboard#64): activity at a linked source, which carries an agent's progress; a status
change or Confirm done; a question asked; an answer to a decision linked to the task; a note to the agent and the agent
acting on it. Filing, linking, merging, moving to an epic or project, and edits of its words, labels, type, priority,
refs, owner or waiter are not work: they set `updated_at` only. The same holds for an epic, whose column change and
question count. A task that was only created counts from its creation while it has no links, and from its links once it
has some, so filing an old issue does not make it look fresh. Taking an epic that shows in Backlog out of it still restarts
its tasks; one its tasks already show as started keeps every clock (issue #69).

Work that names a task's open GitHub issue in its title (`fix: ... (#12)`) is activity on that issue, even when it is
unfiled or filed on another task (loopboard#68). It counts for `last_activity_at`, `waiting_since`, `stalled`,
`not_started`, `untouched` and the forgotten window; it changes no status and files nothing. Only a title with exactly one
`#n` counts. A pull request names an issue of its own repo. A card or run names no repo, so its number counts within its
project, and only when one issue there has it. Closed unmerged and ignored work, questions, chat signals and other issues
do not count.

### GET /api/unfiled

Query: `project` (key), `state` (`open`, the default, or `all`; anything else 422). Items that are
not yet filed, oldest first. `open` lists what the Unfiled screen lists: items whose effective
category is open (backlog, todo, in progress, blocked, review) and that are not live, so a merged and
live PR (stored `review`) is left out. `all` adds the closed ones (done, merged and live), never
canceled ones. A row has
`id, source, external_id, title, url, owner, waiting_on, last_activity_at, project_key` (null when
the item names no project), `status_category`, `category` (the effective category: a merged and
live review item counts as `done`), `merged_at, live_at`, `format_missing` (`["key"]` for an open pull
request that names no task or epic key and closes no issue, else `[]`; see [Filing format](#get-apiformat)). 200.

### GET /api/epics/{key}

Epic card (its `column` is the derived board column, the only column field) plus links, `docs` (the
epic's [doc links](#doc-links-scope-docs): `{kind, ref, title, role, added_by, added_at}`, oldest first), `tasks`
(the epic's non-canceled tasks as task cards, by key), `closed_tasks` (its tasks closed at the source, the same cards,
absent when there are none; they count nowhere, see [task status](#get-apitaskskey)), `relations` and the newest 50 `events`
(of the epic, its tasks and their linked items), `decisions` (decisions linked to the epic, or to
one of its non-canceled tasks) and `activity` (events and decisions interleaved, newest first, as on
a task). An epic card gains `decisions_open` (its own open decisions plus its tasks', a canceled task's
left out) when that count is above 0. 200, or 404 if the epic does not exist.

The epic card here also carries `next_up`, the epic's next step worked out from its tasks (issue #10), or null when
there is nothing next: `{kind, task_key, title, ask}` and, when that task only waits, its `wait`
([Scheduled wait](#get-apiprojectsproject_keytasks), loopboard#133), where `kind` is `ask` (the oldest ask waiting on the human,
from the asks its `needs_input` label lists; `ask` is `{kind, text, url, ref, source}`, `text` null when the item
asking has no words of its own), else `in_progress` (the task in progress that moved last), else `waiting` (the waiting task that goes on first), else `todo` (the first
task to do); `title` is the task's goal, else its summary. The page shows only this line. The stored `next_step`
stays in the card and is still written by `PATCH /api/epics/{key}`, for agents that read it.

For the epic page (issue #40) the read also carries:
- `epic.stalled_since`: when the stall pass marked the epic stalled; null while it does not read as stalled.
- `no_progress_since` on an open task of an open epic: when it last made real progress, present only when that is
  longer ago than the [status page](#get-apiprojectsproject_keystatus)'s forgotten window (7 days; not on a task waiting on
  the owner, one only waiting for the release or one nobody has started). Edits and the owner's own lines do not count
  as progress.
- `activity` rows include the runner's progress lines on the epic's tasks (newest 50, one select for the whole
  epic), and each row has `task_key` (the task it is about, null for the epic's own rows); an item's row and a
  progress line carry `item`, and the sync changes a task page folds have `sync: true`.
- `last`: the newest `activity` row that says where the work stands (the task page's Last rule), or null.

An old key of an epic moved to another project ([Old keys](#old-keys-of-moved-work)) answers with the
epic under its current key, plus `redirected_from` (the key asked for).

The epic column is derived from its tasks: review only when every open task is in review; any task in progress, or
one in review or done beside one still to do, → in_progress; all done → done; else (only tasks still to do, or no
tasks) the manual column (done if a human confirmed an epic with no tasks). An epic parked in backlog by hand stays
there while nothing in it runs or is in review, whatever is done. A question to the owner is a task still to do until
he answers it; answered, it is not started work, so it alone does not move an epic out of todo (issue #69). The stage says the same as the column, only finer ([design.md](design.md), Stage).
`progress` is done tasks / tasks. Canceled tasks are left out of both, also the ones closed at the source (issue #66).

### GET /api/projects/{project_key}/tasks

The Tasks board of one project: `{"project", "columns": ["todo","in_progress","waiting","review","done"],
"lanes": [{"epic": {key, title, progress} | null, "tasks": {<column>: [task card...]}}]}`. One lane
per shown epic of the project in board order (canceled and hidden Done epics left out), then the
No-epic lane (`epic: null`). Canceled tasks and tasks Done for more than 7 days are left out.
A task card has `id, key, type, summary, description, done_when, acceptance_criteria, end_check, goal, labels, project_key, epic_key, status,
flags, reason, priority, owner, waiting_on, waiting_since, stalled, parked, in_backlog, waits_on_you, refs, reporter,
links_summary, evidence_missing, change_type, change_class, change_type_source, change_type_confidence,
format_missing, likely_duplicate_of, last_activity_at`. The change type fields and `format_missing` are
described under [Filing format](#get-apiformat); `no_epic: true` is there only on a task that was said to fit no epic; `likely_duplicate_of` is the key of the standing task a
per-revision task repeats, or null. `evidence_missing` lists the evidence rules the task
fails at its stage, in rule order (see [GET /api/evidence](#get-apievidence)); `[]` when nothing is
missing or the task is a decision, done or canceled. `parked` (boolean) is `true` when the task's epic is in Backlog
(its derived board column); a parked task is never `stalled`. `not_started` (boolean, absent when false) is `true` on
a task nobody has taken (loopboard#64): only untriaged GitHub issues stand behind it, with no run, card or pull request
(a canceled one does not count; one that only names the issue in its title does, see
[The stalled clock](#the-stalled-clock)), no question, no owner of its own, and the triage default as its waiter. Such a task
reads `owner` and `waiting_on` null everywhere; the stored waiter stays, so a nudge still reaches the agent that would
open its card. An untriaged issue's own `waiting_on` (a link, an Unfiled row) reads null too.

While a run works on a task (an Orca worker, `in_progress`), a task that waits on an agent reads `waiting_on` as that run's:
the bot whose worker it is (GitHub issue #103). A task made from a GitHub issue otherwise goes on naming the agent the issue
was filed with. The stored waiter stays and shows again when the run ends; one that is a person or a source is never replaced.

Quiet board (docs/design-quiet-board.md): `waits_on_you` (boolean) is `true` when the open task has a
[Needs you](#get-apineeds-you) row of its own with a real question (a stored question whose decision, if any,
is still open, Confirm done, a blocked card, a PR to merge, a card to approve), or an open decision linked to it
(`decision_ask`, see the task page below); a stored human `waiting_on` with
nothing to answer, or merged-not-live work that waits for its project's Release row, is `false`. `in_backlog`
(boolean) is `true` for an open `todo` task with no ask (`needs_input` empty), not `waits_on_you`, and without
an epic or without a goal; the default views (Tasks board, epic page) keep such tasks behind one
"Backlog (n)" control. In progress, review, done and asking tasks are never in it. Both are read live, so a
task leaves the Backlog by itself once it moves, gets a question, or has an epic and a goal. Every task view
(epic page, task page, tasks board) carries both. `links_summary` maps each source of the live links (one on the gateway: `<source> <kind>`)
to `{count, state, kind}`, plus `agent`, `acts`, `queue` and (one on the gateway) `source` and `gateway` (see [kinds](#kinds)), with the
most advanced state (`todo, blocked, open, waiting, running, review, merged, done, live`; `waiting` is an Orca or Kanban link with a reported scheduled wait, see Scheduled wait). A source whose links are in more than one state also
carries `states`: `[{state, count}]`, each state once, open ones first (`needs_you, running, waiting, review, open,
blocked, todo`, then `merged, live, done`), so the links line leads with what is still open (`◎ 11 Orca links: 1
waiting · 10 done`, issue #7); a source whose links share one state has no `states` and reads as before. In
`states` only, a `blocked` link whose item waits on the owner (`waiting_on` `human:*`, e.g. an Orca item in Needs
you) counts as `needs_you`, read "needs you" and placed first; a source with such a link always carries `states`
(`◎ 1 Orca link needs you`). `state` keeps its meaning for older readers and still says `blocked` for it. 200, 404 unknown
project.

Card facts ([design-task-page-f.md](design-task-page-f.md) § The board card): every task view (epic page, task page,
tasks board) carries three facts about its live links, each absent when it has none. `pr_counts` is
`{live, merged, you, checks, agent, draft}`, how many of its pull requests are in each state (merged and live; merged,
not live; waiting on the owner; on CI; on an agent; a draft or with no known waiter), one closed without a merge left
out. `last_change` is `{at, text}`, the link that moved last in plain words (`PR #12 merged`). `next_hint` is the next
step the newest running Orca or Kanban link states.

Heartbeat ([design-task-page-f.md](design-task-page-f.md) § The heartbeat marker): every task view (epic page,
task page, tasks board) carries `agent_state` once a live `kanban` or `orca` link of the task carries a beat
(`beat_at`, see [ingest](#post-apiingest)); with no beat stored the key is absent and the task reads as before.
An active run is such a link `in_progress` and waiting on an `agent:`, and not idle at its prompt (an Orca item
parked on `source:orca`, a card blocked on the owner, or a link stored with `beat_idle`, is not one). `{"state": "working", "agent", "beat_at", "note"}` when an active run's
newest beat is at most `BEAT_FRESH_SECONDS` (3600) old; `{"state": "quiet", "agent", "beat_at"}` when a run is
active but its newest beat is older (`beat_at` null when no run has beaten); `{"state": "not_working", "agent",
"beat_at"}` when no run is active (`beat_at` the newest beat of any agent link), plus `"idle": true` when that newest
beat is an `in_progress` link stored with `beat_idle` (a worker waiting at its prompt, so the page says idle, not
stopped; absent otherwise). `agent` is the link's `agent:`
waiter or owner without the prefix, or null. Paperclip links never count.

Scheduled wait ([design-waiting-label.md](design-waiting-label.md), GitHub issue #7): every task view (epic page,
task page, tasks board) carries `wait` once an open live link of the task waits on its source (`source:*`) and its
connector reported the wait (`wait` on [ingest](#post-apiingest)); absent otherwise, and absent while one of the
task's agent runs is active (an Orca item set to Waiting while its own worker runs). `{"what", "until", "event",
"state"}`, and `agent`, whose item waits, when its source names one: `what` is the link's `next_step` (the source's wait note), else `scheduled` for a Kanban card, else `a
scheduled check`; `state` is `booked` (the nearest future wake; `event` what can wake it sooner, or null), `due`
(the newest wake passed at most 2 hours ago with no activity on its item since), `overdue` (longer ago, nothing
since: the task is stalled) or `none` (nothing booked, or the item moved after its last wake; `until` null).

Note in flight (GitHub issue #37): the epic page's and the tasks board's task views carry `note` while an open
task has a nudge (`comment`, [Runner queue](#runner-queue)) its agent has not acted on yet: `{"state", "runner",
"at"}` for the newest such message, `state` `queued` (no runner has taken it; `at` when it was queued) or
`delivered` (`at` when it was delivered). Absent otherwise (no message, every one acted on, a done or canceled
task) and absent on the task page, whose Activity shows each message. It is a column of the same tasks select, so
neither read costs one more D1 call. Once the agent acts, the row follows the task's links again.

Review action in flight (loopboard#57): the same views carry `pending` while an open task has a Merge, Close or Send
back (`merge`, `close`, `send_back`) its agent has not acted on yet: `{"kind", "state", "runner", "at"}` for the
newest such message, `state` `queued` or `delivered` as for `note`, and `at` when the owner sent it. Absent
otherwise, and absent on the task page, which reads its queue (`GET /api/tasks/{key}/messages`) instead. It is a
column of the same tasks select, so it costs no D1 call either. While it is present the row and the task page say the
request is with the agent and do not offer that action again, and the epic's shown Next step (`next_up` on the epic
read, `epic_next_up` on the task read) passes over that task's review ask; the derived epic waiter does not change.
Needs you (`GET /api/needs-you`, MCP `needs_you`) leaves out a task's computed review row ("Merge PR …?", "Approve
card …?") while that task has such a message, so `to_answer` drops too; a question asked in words, on the task or as
the agent's own follow-up ask, stays. Once the agent acts, the review row comes back. The board's epic card
(`GET /api/board`) leaves the same task's "PR #n waiting for your review" out of `needs_input`, and drops
`blocked_needs_input` from its `flags` when nothing is left to answer. Its `review_owner` reads `agent` when the only review tasks
that waited on the owner are ones he sent a review action for (a Confirm done stays his). On the task page, the open
PR such a message names (`pr` of `GET /api/tasks/{key}/messages`) reads `Merge sent`, `Close sent` or `Sent back` in
place of `Your review`.

Follow-up questions (loopboard#57 part 2): `pending` carries `follow_ups` when an agent asked something after that
message about the same work: every open decision created after it whose `task` is the message's task, or whose
`target` equals the message's `pr` or `target`. Each is `{"code", "question", "asked_at", "ask_task"}`, oldest first,
`ask_task` the key of the decision's own question task (null with none); absent with none. It is part of the same
column. The task read (`GET /api/tasks/{key}`) carries `pending` too in this case, and `follow_ups`: each linked
decision's view (as in `decisions`) plus `ask_task`, which the task page asks in its Actions panel and answers through
`POST /api/decisions/{reply_code}/answer`. Each open `ask_task` in the same epic folds into the row of the task it
follows: `GET /api/epics/{key}` leaves it out of `tasks`, out of the epic's `progress`, and names the merge task in
place of it in `needs_input` and `next_up`; the board card (`GET /api/board`), `GET /api/projects/{key}/epics`
(`progress`, `on_you`) and `GET /api/projects/{key}/tasks` (the Tasks board: the lane's `progress` and its tasks) leave it out the
same way. Needs you is unchanged: the question keeps its own row there.

`goal` is the task's written goal (1-100 characters) or null; it is never derived from the
description. `labels` is the sorted list of the task's label names. `acceptance_criteria` is
the done when outcomes: `done_when` split into lines, one item per non-empty line with a leading `- ` or `* `
removed, without its one check at the end; the auto-task text `The linked work is live.` gives `[]` (the field
keeps its name for existing readers). `end_check` is the one check at the end: the labelled last line of
`done_when` (`Check: ...` or `One check at the end: ...`), without the label, else `null`. `done_when` itself is
unchanged. `priority`
(`high|medium|low`) and `type` (`task|bug`) are returned as stored.

### GET /api/projects/{project_key}/epics

Every epic of one project, for the Epics list (navigation D2, issue #41): open, backlog, done (also the ones the
board hides after 7 days) and canceled, by id. `{project: {key, name}, open, epics: [{key, title, column, stage,
progress: {done, total}, on_you, stalled}]}`: `column` and `stage` are the derived ones, as on the board card,
`on_you` counts the epic's open tasks that wait on the owner (the Needs you rule), `open` counts the epics in todo,
in progress or review. The same few D1 calls whatever the number of epics. 200, or 404 for an unknown project.

### GET /api/projects/{project_key}/status

The project's status page (docs/design-task-page-f.md, Part B): what waits on the owner, what moved this week and
what is forgotten. Scope `read`. 200, 404 unknown project.

It reads the project's open tasks (derived `todo`, `in_progress`, `waiting` or `review`), leaving out the mirror tasks of
decisions (a decision's open ask is on [Needs you](#get-apineeds-you)) and tasks of canceled epics. Tasks of parked
(Backlog) epics are only counted in `parked_epics`, except one that waits on the owner, which lists in `needs`.
Each task falls in one group, first match wins:

- **you:** `waits_on_you` (the quiet-board rule);
- **release:** its only open work is merged, not live; never forgotten;
- **forgotten:** its last real progress is older than `forget_days` (7) days, and somebody had started on it. Last real
  progress is [the stalled clock](#the-stalled-clock), the same one `stalled` reads (loopboard#68), or its newest runner
  progress line when that is later (the owner's own lines, `by` `human:*`, never count). Field edits and filing old work
  into a new task are no progress. An issue nobody has started (`not_started`) is never forgotten, however old;
- **waiting:** derived `waiting`. One whose check is booked or just due is here however long ago it moved, never forgotten;
- **moving:** derived `in_progress` or `review`;
- **not started:** the rest, and every `not_started` task.

Response:
- `project` `{key, name}`, `forget_days`;
- `headline` `{moving, waiting, waits_on_you, forgotten, top_epic}`: `top_epic` is `{key, title, count}` of the epic with
  the most forgotten tasks (`key` and `title` null for the tasks with no epic), null when nothing is forgotten;
- `needs`: `[{key, kind, text, summary, epic, at, button, url}]`. First every `you` task, oldest wait first
  (`kind` `you`; `text` its stored question, or `<summary>: <question>` for a computed one such as
  `Merge PR app#226?`; `button` `Review` with the PR or card `url`, else `Answer`). Then up to 3 forgotten tasks
  that claim to be in progress with no Orca or Kanban link running, oldest first (`kind` `nothing_running`,
  `text` the summary, `at` the last real progress, `button` `Open`, `url` null). `epic` is `{key, title}` or null;
- `update`: up to 5 `{key, text, at, by}`, newest first, one per moving task that moved in the window (a waiting one only
  with a progress line): its newest
  progress line as stored (`by` the runner; never one of the owner's own lines) when that line is in the window, else `<summary>: <link words>` of
  its newest moved link (`PR #228 merged`, `PR #226 open`, `issue #12 closed`, `Orca item running`, `Orca item waiting` for one with a reported scheduled wait; `by` null);
  `more_moved` counts the rest;
- `forgotten`: `[{epic, count, oldest_at, tasks: [{key, summary, last_at}]}]`, one per epic holding forgotten
  tasks (`epic` null for tasks with no epic), most first, then the oldest first; tasks oldest first;
- `waiting`: `[{key, summary, epic, wait}]`, every waiting task: those with an overdue check first, then those with nothing booked
  (nothing wakes them), then the one whose check comes first;
- `not_live` `{waiting, in_release, open, since}` of the project's own repos ([GET /api/not-live](#get-apinot-live));
- `not_started` `[{key, summary}]`, `release` (count of tasks) and `parked_epics` (count of the project's epics in the
  Backlog column).

Text goes through the same secret redaction as a task's activity. Seven D1 queries whatever the project's size.

### GET /api/projects/{project_key}/context

The project's read-only context, as the last wiki sync sent it ([Project contexts](#project-contexts)). Scope
`read`. 200, 404 unknown project. `{"project": {"key", "name"}, "context": null | {"hub", "summary", "topics":
[{"name", "path", "line"}], "source", "synced_at"}}`: `context` is null until a sync sent the project. The
project page shows it as its Context panel, each note opening in Obsidian like a note doc link; no topics reads
as "no context yet". Text goes through the same secret redaction as a task's activity. One D1 query.
`synced_at` is when the context arrived. A source on the [gateway](gateway.md) sends only what changed, so for its
contexts it is the source's last good run, unless that run skipped this one.

### GET /api/tasks/{key}

Query: `activity_limit` (1-50, default 10) and `activity_offset` (>= 0, default 0) page `activity`;
`changes` (`default` or `all`, default `default`) says whether `activity` folds sync changes (below).

An old key of a task moved to another project ([Old keys](#old-keys-of-moved-work)) answers with the task
under its current key, plus `redirected_from` (the key asked for).

A task card plus `merged_into` (key or null), `done_confirmed_at`, `created_at`, `updated_at`,
the stored ask fields `question, answer_how, reply_code, ask_kind, not_before`, `work_kind`
(`code`, `other` or null), `docs` (the task's own doc links) and `epic_docs` (its epic's; `[]` with no
epic), `evidence` (below), `epic_next_step`
(the epic's stored, hand-written next step, or null), `epic_next_up` (its epic's `next_up` as
[`GET /api/epics/{key}`](#get-apiepicskey) works it out; null with none or no epic), `ask` (the task's own Needs you ask as its row shows it:
`{ask_kind, question, answer_how, reply_code, auto, missing_question}`, plus `decision`, the
[decision view](#decisions) of its reply code or null when the code has no decision; a task with no own row whose
merged-not-live work folds gets its project's Release ask; null when nothing waits on the human;
a task with no stored question can still carry the `missing_question` fallback here although the
Needs you list omits its row),
`links` (linked items: `id, ref, source, external_id, title, url, status_category, category,
owner, waiting_on, next_step, last_activity_at, merged_at, live_at, filing, stalled, format_missing`,
plus `change_scope` when it is known) and the
newest 50 `events` of the task and its linked items, `decisions` (the [decision view](#decisions) of
each decision linked to the task, newest first) and `activity` (one page of its events and
decisions interleaved with the runner's progress lines, newest first; each row has `type`, `event`,
`decision` or `progress`, and `at`). An event of a
linked item also carries `item` (`source, title, url, external_id`) and an event of a runner message carries
`message` (`kind, text`), so the page can say what happened. A `progress` row is one line a runner wrote on a
linked item (see `progress` in [POST /api/ingest](#post-apiingest); the task's newest 200): `id, item_id, ref,
at, by, kind, text, source, external_id` and `item` as above. A line by `human:*` is the owner's own (GitHub
issue #9); an answer of his (`ref` `answer:<id>`) whose decision codes all have an answered decision on the task
is left out, since its decision rows show that answer.
By default the activity leaves out **sync changes**: a `task.updated` whose only change is `waiting_on`, and
an `item.updated` of an `orca` or `kanban` item whose every change is in `status_category, raw_status,
waiting_on, blocked_reason, next_step, title, last_activity_at, text_changed` (for an Orca worker, also `owner`: it is its item's). A text change at the source is a
sync change too: an `item.updated` of any item whose only changes are `text_changed` (and `last_activity_at`), and
a `task.updated` that only records the task's `goal`, `description` or `done_when` taking its source's text
(`from_source`, or `text_from_source` set to 1 by a script other than the rewrite tool, whose undo shows). Filing clean-up is a sync change as well: a
`task.updated` the work-type pass (actor `work-type`, via `cron`) wrote that only sets the change type, and any
`task.updated` whose every `{from, to}` value is the same before and after (next to only `change_type_source`,
`change_type_confidence`, `why` or `via_script`), whoever wrote it. So is an `item.updated` of any item whose only
change is `last_activity_at` (its activity time moved, nothing else). A person's edit of the task's text or its change
type, and every other change of a GitHub item, shows. `changes=all` keeps them, each with `sync: true` (the default read never carries
the key); `sync_hidden` counts them in either mode. Secret and token text in an activity row
(known token shapes, a bearer credential, a value after a secret's name such as `password=`) comes back as
`[redacted]`.
A task whose text followed its source and no longer does (a person's edit of its goal, description or done when,
or the rewrite tool) also carries `stopped_following_source`: `{"by": "edit" | "rewrite", "at", "item"}`, `item`
being its source item (`source, external_id, title, url`); every other task has no such key.
`last` is the brief's Last: the newest row of the task's whole history (not only this page, either mode) that says
where the work stands, shaped like an `activity` row, or null when no row does. It counts a progress line, a
decision asked or answered (`open, answered, picked_up, done`), a nudge (`task.message_queued`) and the agent acting
on it (`task.message_acted`), a `task.updated` that sets a `question`, `task.status_changed`, `task.done_confirmed`,
`stall.started`, `stall.cleared`, `item.created`, `item.deployed`, and an `item.updated` that changes
`status_category` or sets `merged_at` or `live_at`. It never counts a sync change (above) or any other row: labels,
change type, backfills, owner, title and other task edits, filing (`item.linked`, `item.filed`, `task.moved`, an epic
move, a merge), doc links, `task.created`, a decision closed as moot, canceled, expired or failed, a delivered
message, a runner's next step on its own (issue #29).
`activity_total` is the count of the whole merged list (after the fold), so a client pages until
`activity_offset + activity_limit >= activity_total`. 200, 404 unknown task, 422 for a bad
`activity_limit`, `activity_offset` or `changes`.
A task card gains `decisions_open` (the count of its decisions in `open, answered, picked_up`) when
that count is above 0.

A decision the owner has not answered waits on him (issue #35): an open task (derived `todo`, `in_progress`, `waiting` or
`review`) linked to a decision whose status is `open`, other than the task's own ask (a task whose `reply_code` is
the decision's, like the ask's mirror task, asks it itself), gains `decision_ask`
`{reply_code, question, asked_at, open}`: the newest such decision (by `asked_at`, then id) and how many are open.
Such a task reads `waits_on_you: true` whatever its stored `waiting_on`, which stays as the source set it. On the
task page its `ask` is that decision (`decide`, its question, `answer_how` and reply code, with its decision view)
unless the task has a real ask of its own, which comes first. Answered (or moot, expired, dropped), the field goes
and the task reads as before. Every task view carries it (boards, epic page, task page, MCP `get_task`); the
Needs-you list is unchanged, so the decision lists once, as its ask's own row. The Stalled list and the project
status page do not read it yet.

Every open ask at once (loopboard#58): the task page also carries `open_asks`, the list of every decision of the
open task still `open`, oldest asked first (by `asked_at`, then the number in the reply code). Each entry is shaped
like `ask` (`{ask_kind, question, answer_how, reply_code, auto, missing_question, decision}`); the task's own ask
comes as `ask` shows it when its reply code has an open decision, the decisions linked to the task as `decide`
asks. Each `decision` carries `seq`, the value [the answer route](#post-apidecisionsreply_codeanswer) takes as
`expected_seq`, so the page can answer them one after the other from one read. A closed task, or one with no open
decision, has no `open_asks` key, so its read is as before. `ask` stays the single newest one for older readers.

`work_key` (only on an open question's own task) is the open task that question is about: the web opens that one instead. On the epic page,
the boards and their counts, a question's own task folds into that task's row (loopboard#108). `ask.choices` are the choices of an Orca item's
question that has no code; `answer_how` says where to answer it.

Task status (`status`, with a one-line `reason`): a canceled task is `canceled` (`Canceled`, or
`Merged into <KEY>`). A task with live links (not ignored, not canceled at the source) follows
them: any in progress → `in_progress`, or `waiting` when it only waits (below); else any in review → `review` (flag `merged_not_live` when a
linked PR is merged but not live); else all done → `done`; else any blocked → `in_progress` with
the `blocked` flag; else `todo`. Without live links the manual status counts (`Moved by hand`); a
manual `done` no human confirmed shows as `review` with flag `awaiting_confirmation`. Exception: an
auto-task (one created from a linked item) with at least one non-ignored link, all canceled at the
source, is `canceled` with reason `Its work was closed at the source.`, whatever its manual status, and no
longer counts in its epic, which lists it under `closed_tasks`.

`waiting` (loopboard#134, [design-waiting-label.md](design-waiting-label.md)): the task would read `in_progress`, nothing of
it runs, one of its links waits with a reported wait (`wait`, [Scheduled wait](#get-apiprojectsproject_keytasks)) and so does
every other open piece of agent work on it, save a worker idle at its prompt. Never while it asks the owner something. It
reads `in_progress` again as soon as a worker runs. It is worked out at read time: the stored status has no such value, and
`POST /api/tasks/{key}/status` refuses it. In its epic it counts as in progress.

`evidence` is null for a decision task (one with a `reply_code`) and a done or canceled one, else
`{"stage", "missing", "checks", "exempt"}`: `checks` has one `{rule, ok}` per rule that applies at the
stage, with `ref` (the linked item as `source:external_id`, or the doc link's ref) and, for doc rules,
`from` (`task` or `epic`) when ok; `exempt` lists `{rule, why}` for rules skipped (`owner_work`,
`no_repo`, `before_rules`, `no_epic`, `collection`, `tracker_blocked`). Example:
`{"stage": "review", "missing": ["pr"], "checks": [{"rule": "tracker", "ok": true, "ref":
"github-issues:acme/app#12"}, {"rule": "design_or_plan", "ok": true, "ref": "designs/Checkout - Design.md",
"from": "epic"}, {"rule": "pr", "ok": false}],
"exempt": []}`.

### GET /api/evidence

Query: `project`?, `stage`? (`backlog|ready|in_progress|review`), `fixer`? (`agent|human`); another
value is 422. Open tasks that lack the evidence their stage needs: `{"counts": {"backlog", "ready",
"in_progress", "review"}, "rows": [...]}`. Rows are sorted by stage, then oldest first; each has `key,
summary, project_key, epic_key, stage, owner, waiting_on, missing, labels, since` (`labels` are the
texts of `missing`, `since` the task's `waiting_since`). The counts follow `project` and `fixer`, not
`stage`. `fixer=human` keeps tasks whose owner is `human:<login>`, `agent` the rest. Loopboard only
shows the gaps: no write, ingest or status move is refused because of them, and nothing is sent.

Stages: `backlog` = open and parked (its epic is in Backlog); `ready` = status `todo`; `in_progress` (a `waiting`
task too: it was started);
`review` (including merged-not-live and awaiting confirmation). Done and canceled tasks, decision tasks
and tasks of canceled epics never list.

| Rule | Applies | Satisfied by | Label |
|---|---|---|---|
| `tracker` | every stage | a linked `github-issues` item (not ignored) | No tracker issue linked |
| `design_or_plan` | ready and later | a `design` doc link on the task or its epic, else a `plan` one | No design or plan note linked |
| `agent` | in_progress only | an open (`backlog, todo, in_progress, blocked, review`) linked item of `kanban`, `orca` or `paperclip` (not an `approval:` item) | No agent linked to the running work |
| `pr` | review, code work | a linked `github` item, not canceled | No pull request linked |
| `artifact` | review, other work | an `artifact` doc link on the task | No artifact linked |
| `pr_or_artifact` | review, kind unknown | an `artifact` doc link on the task | No pull request or artifact linked |

Work kind: the task's `work_kind`; unset, a task with any `github` link is `code`, else unknown.
Exemptions: the owner's own task (`human:<login>`) skips `agent` (`owner_work`, "Done by the owner: no
agent needed"); a project with no `github` or `github-issues` item skips `tracker` (`no_repo`, "This
project has no repo: no tracker issue needed"); with the Worker variable `EVIDENCE_SINCE` (epoch
seconds) set, a task created before it skips `tracker` and `design_or_plan` (`before_rules`,
"Created before the evidence rules"); unset, no task skips them. Since GitHub issue #107: a task without a design or plan that was said to
fit no epic (`no_epic`), or whose epic is a `collection` (`collection`), skips `design_or_plan`; a task without an agent whose open
tracker issue is blocked skips `agent` (`tracker_blocked`; with several open issues, all of them).

### GET /api/format

Query: `project`?, `kind`? (`task|epic|pr`; another value is 422), `notes`? (`true`). Open work that misses part of the
filing template (docs/design-filing-format.md): `{"counts": {"task", "epic", "pr"}, "note_counts": {...}, "rows": [...]}`.
Rows are grouped by kind (tasks, epics, pull requests), newest first inside each; each has `kind, ref,
title, project_key, epic_key, task_key, owner, url, missing, labels, notes, note_labels, created_at` (`ref` is the task or
epic key, or the pull request's `owner/repo#n`; `labels` are the texts of `missing`). The counts follow
`project`, not `kind`. Loopboard only flags: no write or ingest is refused because of a gap.

`missing` holds the missing parts. `notes` holds what only agents need to know (GitHub issue #107): `owner`, `type_unsure` and the
writing standard's `goal_plain`, `description_plain`, `done_plain` and `check`. A row with notes and no missing part lists only with
`notes=true` and is never in `counts`; `note_counts` says how many rows have a note. Task and epic views carry the same two lists as
`format_missing` and `format_notes`.

| Kind | Rule | Missing when | Label |
|---|---|---|---|
| task | `epic` | the task has no epic | No epic |
| task | `goal` | the goal is blank | No goal |
| task | `summary` | the description is blank or the auto line (`Created from …`, `Migrated from …`) | No summary: the description is the auto line |
| task | `done_when` | blank or the auto `The linked work is live.` | No done-when |
| task | `owner` | blank or a connector name (`github`, `kanban`, `orca`, `hermes-asks`, …) | No owner |
| task, epic | `type` | `change_type` is null | No type |
| task, epic | `type_unsure` | set by the AI below 0.5 confidence | Type unsure: AI says chore (42%) |
| task | `duplicate` | `likely_duplicate_of` is set | Likely duplicate of DEMO-7: link recurring upkeep to its standing task |
| epic | `goal` | blank goal | No goal |
| epic | `design_or_plan` | no `design` or `plan` doc link, no `spec_url` and no `plan_url`, unless the epic is a `collection` | No design or plan link |
| task, epic | `goal_plain` | the goal (an epic's first paragraph) is more than one sentence, over 20 words, cut off, a list or heading, or a note to the agent; an epic's goal is also flagged over 95 characters (it no longer fits the board card's 3 lines) when the epic was created since the writing standard started (16 Dec 2026) | Goal is not one short sentence |
| task | `description_plain` | the description before a `Details:` line has fewer than 2 or more than 5 sentences, a sentence over 25 words, headings, lists, tables or code, or is cut off | Description is not 2-5 short plain sentences |
| task | `done_plain` | the done when (before its `Check:` line) has a line that is not a bullet, no outcome or more than 5, an outcome over 25 words, or a check over 25 words | Done when is not 1-5 short outcomes |
| task | `check` | the done when has no `Check:` (or `One check at the end:`) last line, on a task created since the writing standard started (16 Dec 2026) | No one check at the end |
| pr | `key` | an open, not live pull request names no key (no `task_key`/`epic_key`, no key in its title) and closes no issue | No [KEY-n] or closes link |

Decision tasks, done and canceled tasks and epics, and tasks of canceled epics never list. With the
Worker variable `FORMAT_SINCE` (epoch seconds) set, rows created before it are not checked; unset,
every open row is.

**Change type.** `change_type` is `enhancement|bug|tech-debt|chore|security` or null; `change_class`
is derived: `initiative` for `enhancement`, `operational` for the rest. It is not the task's `type`
(`task|bug`) and not `work_kind` (`code|other`). `change_type_source` says who set it: `label` (a label
of a linked GitHub issue or pull request: `enhancement`/`feature`, `bug`, `tech-debt`, `chore`/`docs`/
`dependencies`, `security`; security wins, several other types give none), `commit_prefix` (the title
prefix of the oldest linked pull request that has one, else of the task's own summary: `feat` → enhancement, `fix` → bug,
`refactor`/`perf` → tech-debt, `chore`/`docs`/`ci`/`build`/`style`/`test` → chore, `security` or a
`security` scope → security), `ai` (the cron's model pass, with `change_type_confidence` its
probability) or `manual` (set through the write API, never overwritten). A label beats a prefix, both
beat the AI. The cron applies the rules every run; the AI pass runs only when the Worker variable
`WORK_TYPE_AI` is `on` and the Workers AI binding `AI` exists (at most 25 tasks and epics per run).
Every change writes a `task.updated` / `epic.updated` event (actor `work-type`).

**Likely duplicates.** Recurring upkeep links to one standing task per routine. The cron flags an open
task whose summary names a revision (`rev 13`, `revision 4`, a bump, a version, a date, a week number)
when an older per-revision task of its project names the same routine: the same summary without the commit prefix,
keys, `rev N`, numbers and punctuation, or at least 80% of the routine words of the shorter one (words
such as `sync`, `live`, `routine`, `docs` do not count). `likely_duplicate_of` is the oldest such task (a
`task.updated` event, actor `filing-format`). Decision tasks are never flagged or used.

## Decisions

A decision record is the ADR-style record of one ask: question, options, pick, answer, who answered
and how, status and outcome. Its code is the ask item's `reply_code`; one row per code. `pick` is the
asking agent's recommendation (an option's text or letter), never the owner's choice: the answer route leaves
it alone. The web tags that option "Recommended" (on the answer form and the read-only rows, nothing
preselected) and, once answered, tags the option the `answer` names "Your answer".

Ingest: an item with `question` and `reply_code` may carry `decision`, an object with keys `task`
(`KEY-n` or `KEY-En`), `options`, `pick`, `target`, `status` (`open, answered, done, failed, moot,
expired, dropped`; default `open`), `answer`, `answered_by`, `answered_via` (`loopboard` or
`telegram`), `answered_at` (integer epoch seconds; ISO 8601 and booleans are refused),
`outcome_evidence`, `context`, `context_source`, `context_drafted` (a boolean; other types are 422),
`asked_in` and `optional` (a boolean, likewise). Unknown keys, an unknown `status` or `answered_via`, and `picked_up` are 422.
Content is lenient and never an error: `options` are stripped, blanks dropped, each cut to 80
characters, the first 6 kept; `pick` is kept when it is one of the options or an option letter
(`^[a-z]{1,2}$`), else dropped; `answer` and `outcome_evidence` are cut to 300 characters;
`answered_by` is `human` or `agent`, alone or with `:` and a name, 100 characters or fewer, else
dropped; a `target` outside the grammar (`thread`, `kanban:<id>`, `paperclip:<id>`,
`github:<owner>/<repo>#<n>`) is dropped. Each dropped or cut value adds one to
`decision_fields_dropped`. A `task` outside the key pattern counts as an unknown task.

Context: `context` says why the decision is asked, what each option means and where it came from, in
plain text or light Markdown (paragraphs, `- ` lists, `**bold**`, `` `code` ``). It is trimmed at the
ends, line breaks are kept, and it is cut to 1000 characters. `context_source` is one line (whitespace
collapsed, cut to 200) naming where it came from; `context_drafted` is true when the context was drafted
afterwards from the chat message that asked, not written by the asker. The three travel together: a
blank or missing `context` stores none of them (`context_drafted` false), and a decision with no context
is shown as having none, never a guess. An open decision takes a later `context` with its source and
mark (an identical one writes nothing, so a drafted context gives way to the asker's own), and a payload
without `context` keeps the stored one. A decision that is no longer open keeps its context.

Where it was asked: `asked_in` is an object `{kind, name, ref}` (no other keys; `kind` required, `name` and
`ref` optional strings). `kind` is `orca_chat`, `orca_worker`, `telegram` or `job`; another kind is dropped
and counted. `name` is the name its owner knows the place by (the Orca chat's title, the Telegram topic, the
job), one line cut to 120 characters; `ref` is its reference (the Orca chat id, the Orca dispatch id, the
Telegram thread id, the job id), cut to 100. A sent `asked_in` that differs from the stored one replaces it at
any status, with no event and without touching the decision's card; a payload without it keeps the stored
one. Reads show `kind` and `name` only.

Optional questions (loopboard#122): `optional: true` says that nothing waits for the answer. While such a decision is open, its row in
Needs you is `ask_kind` `later` with `optional: true` (the last ones in Later) and `reasons` `["optional question"]`, and it is in no
count of what waits on the owner: not in `to_answer`, `on_you`, `needs_input`, `decision_ask` or `decisions_open`. Its ask task shows no
waiter and `optional: true`, never stalls, and its epic's column, stage, progress and next step leave it out. The task it is about
does not wait on the owner because of it; that task's `open_asks` lists it, marked. It is answered like any other. A payload without
the field, or with `false`, makes it required again, and the stored waiter shows; so a source sends the field for as long as it holds.
Views carry `optional` only when it is true. On a task that also asks something else, the other question has the row.
`worker/scripts/check_optional_questions.py` checks all this on a copy of the board. Deploy the Worker before a connector sends it.

Statuses: `open, answered, picked_up, done, failed, moot, expired, dropped` (`picked_up` has no writer
yet). `open` moves to `answered`, `moot`, `expired` or `dropped`; `answered` moves to `done` (needs
`outcome_evidence`) or `failed` (needs a reason in `outcome_evidence`). A terminal row (`done, failed,
moot, expired, dropped`) is never edited, with one exception: an unanswered close (`moot`, `expired`,
`dropped`) moves back to `open` when its own source sends `open` again (the asker reopened a wrong close);
its `status_at` is the time of the reopen. Answering an answered row with other text writes
`decision.follow_up` and keeps the answer. Any other move changes nothing: `decision_rejected` goes
up and one `decision.rejected` event is stored (the same refusal once). Replaying an identical
payload writes no event. A decision first seen already decided with `answered_at` keeps that time
as its `created_at` and `status_at`.

Ask task: when a decision's status changes (by ingest, a decision first seen closed, or the answer route),
the task made from its ask moves with it in the same batch: `answered` (and `picked_up`, `done`, `failed`)
closes it `done` with `done_confirmed_at` set (the answer is the confirmation), `moot`, `expired` or
`dropped` cancel it, and a reopened decision moves it back to `todo`. Only an open task closes and only a
closed one reopens, so a task closed by hand while its decision is open stays closed; other tasks that
carry the same reply code, and merged tasks, are left alone. Each move writes one `task.status_changed`
event `{"from", "to", "reason", "decision"}`, `reason` naming the decision and its outcome
(`Decision D-12 answered`, `Decision D-12 reopened`). Migration 0009 closed the ask tasks of the
`hermes-asks` source whose decision had already closed, the same way (actor `migration`).

Ask task words (loopboard#121): while the decision and its ask task are open, the task's `question`, `answer_how` and
`summary` are the source's newest: the decision's `question` and `answer_how`, and the title of the ask's own item.
Each of the three follows on its own, except one changed by hand: a `task.updated` with that field and no `follows`,
from the owner or an agent. The rule runs on every ingest that sends the decision, changed or not, and in the
15-minute cron for every open question, so a task that fell behind is put right without its source. A change writes one
`task.updated` event with each field as `{"from", "to"}`, `why` and `follows` (the reply code), and moves no clock. The task page folds it with the sync changes.
`worker/scripts/check_question_words.py` compares every card with its question on a copy of the board.

Ask task project: an open ask task made before its decision's card was known, or whose decision is
linked to another card later, moves to the card's project once, by itself, through the Worker's move
code (`loopboard.moves.follow_stmts`, the writes a project move makes for one task): it takes that
project's next key, its old key goes to the key redirects (so it keeps opening the task), its items and
any decision linked to it follow, and it leaves its epic. One `task.moved` event carries `from`, `to`,
`from_project`, `to_project`, `why` and `follows` (the reply code). It runs where the link is written
(the ingest that creates the decision, `decision_codes`, and `PUT /api/decisions/{reply_code}/link`), in
the same write batch, before the epic rule below, which then puts the task in the card's epic. It leaves
alone a task in its card's project, a labelled task (labels are per project), and a task placed by hand,
told apart exactly as for the epic: a move to another project or an epic set that is not a rule's own
(no `follows`), newer than the rules' last move and no older than the decision's last link to a card.
The ingest knows from its decisions select (`mirror_moves_project`) which decisions may move, so it adds
five statements for each of those and no D1 call.

Ask task epic: an open ask task sits in the epic of the card its decision is linked to (the linked task's
epic, or the linked epic itself). The rule runs where the link is written: an ingest that creates or resends
the decision, an item whose `decision_codes` links it, and `PUT /api/decisions/{reply_code}/link`. A changed
link moves the task to the new card's epic; a card with no epic, or no card, takes the task out of the epic
the rule gave it. Each move writes one `task.updated` event `{"epic_key": {"from", "to"}, "why", "follows"}`
(`why` like `its decision D-12 names DEMO-4`, `follows` the reply code), moves the task's own `epic` and
`standalone` items with it, and recomputes both epics. It leaves the task alone when the card sits in another
project (the project rule above moves the task there first), when the card's epic is canceled, or when the
task's epic was set by hand: a `task.updated` with `epic_key` or a `task.moved` that is not a rule's own (no `follows`), newer than the rules' last move and no
older than the decision's last link to a card (its `decision.created`, or a `decision.linked` that names another
card or epic). So a hand-set epic holds through every resend and a link to the same card, and the task follows
again once the decision is linked to another card. An
ask task with no card stays without an epic; the filing format check and auto-filing skip ask tasks, so
nothing lists it as filing work. The pass is set-based over the request's reply codes (three statements in
the ingest's write batch) and reads the mirror's place in the decisions select, so it adds no D1 call per
decision.

Link rule, on creation, stopping at the first step that gives exactly one task: the `task` key when it
names a live task or epic of any project (`task`); one known Loopboard key of any project in the question
or options, or, when they name several, exactly one of the item's project (`text`); the item the `target`
names, when it is stored with a live task in any project: a `kanban` card (`card_id`), a `github` pull
request or `github-issues` issue (`pr`), a `paperclip` issue (`tracker_key`); then, within the item's
project only, one kanban card id (`t_` and 8 hex) matching a `kanban` item (`card_id`); when the text names
exactly one `PR #n` or `#n`, that number matching a `github` item of the project, or else, when the text calls it
an issue (`issue #n`), a `github-issues` item of the project (`pr`); one tracker key such as `ABC-123` in the
title of one item of the project (`tracker_key`); an ask's own item (whose task is its decision's mirror) is never
one of these items; then, in any project, the `paperclip`
issues the question or options name by key (`CLIP-9315`), when they belong to exactly one live task
(`tracker_key`). Else `project`. Two matches, or an unknown key, count as no match. A
decision linked to a task or epic of another project takes that project (the asker's project is often a
guess). The rule runs once, when the decision is created, so a decision that has a task, an epic or a
project set by filing keeps it.
`link_how` is one of `task, text, card_id, pr, tracker_key, project, manual, none`; `manual` is set by
filing. The default `target` is the linked task's single open kanban or GitHub link, else `thread`.

A closed ask with no `project_key` is Unsorted unless the link rule finds its card. Closed means the item is
in a closed category (`done` or `canceled`) and its `decision` status is not `open`. Ingest runs the link
rule's `task`, `text` and `target` steps (any project); a match stores the decision on that task or epic in
its project. With no match the decision is stored with `project_id`, `task_id` and `epic_id` all null and
`link_how` `none` (a `task` key is counted as unknown). Either way no item row and no task are made. It is listed by `GET /api/decisions?unsorted=1` and by the mirror. An
open ask with no `project_key` is still 422. The ask's own ingest never moves a decision that already has a
project; filing (below) is how an Unsorted decision gets one, and so is an ingest item that names its code in
`decision_codes` (see [POST /api/ingest](#post-apiingest): only an Unsorted, same-project or default-project
decision with no task or epic is linked).

A decision may carry the ask's own times: `created_at` (when it was asked) and `closed_at` (when a closed ask
was closed), strict optional epoch-second integers (a bool, a string or a negative is 422). Ingest stores
`created_at` from the payload (the import time when absent); `status_at` of a closed row is `answered_at`, else
`closed_at`, else the import time, and an open row's `status_at` is the import time.

Events: `decision.created, decision.linked, decision.answered, decision.updated, decision.follow_up,
decision.rejected, decision.corrected`.

Decision view: `reply_code, question, answer_how, options, pick, status, answer, answered_by,
answered_via, answered_at, target, link_how, outcome_evidence, status_at, project_key, task_key,
epic_key, context, context_source, context_drafted, asked_at, asked_in, delivered_at, too_late_at, answer_at,
answer_posted_to, events` (`context`
and `context_source` null when none, `context_drafted` a boolean; `asked_at` is the decision's `created_at`, the ask's
real created time; `asked_in` is `{kind, name}` (where it was asked, `name` possibly null; a Telegram topic adds
`topic`, its thread id, which the web links with `telegram_topic_url` from [GET /api/health](#get-apihealth); a question that came through the gateway
adds `url` when its source gave the place's web address) or
null when not known; `delivered_at` is the time of the decision's first `decision.delivered` event, the router's report
that the answer reached the agent that asked (see
[POST /api/decisions/{reply_code}/events](#post-apidecisionsreply_codeevents)), null until then; `too_late_at` likewise
the first `decision.too_late`, the router's report that the agent's ask had closed before the answer came; `answer_at`
is `{source, ref, url}` for a decision owned by its target, where it is answered: a `kanban:`, `paperclip:` or
`github:` target of a decision that system's own connector sent (source `kanban`, `paperclip`, or `github` /
`github-issues`), or a question of a source on the gateway, whose `ref` is the record of that source it is about, else its own id; `page` is true when `url` opens the question itself;
`url` is the linked item's URL, for GitHub the public issue URL when no item is linked, else null.
It is null for a `thread` target and for any target its source does not own, such as a Hermes ask (source
`hermes-asks`) registered with `on_answer`: that target only says where Hermes posts the answer after delivery,
and the asking agent still gets the answer from Loopboard. `answer_posted_to` names such a target in the same
`{source, ref, url}` shape, and is null when there is none or the target owns the decision; `events` the newest 20
as `{at, kind, actor, via, payload}`).

### POST /api/decisions/{reply_code}/answer

Answers an open decision. Off unless the Worker var `DECISIONS_ANSWER_ENABLED` is `true` (the default is
`false`): while it is off the route is 404 for every caller. Two callers may answer:

- a signed-in Access session: `expected_seq` is required and `answered_by` must be absent (422 otherwise);
  `answered_via` is `loopboard`, `answered_by` is `human:<email>`.
- the relay token: a token whose scopes are exactly `answer:relay`. `answered_by` is required, in the form
  `human:<name>` (max 80 characters); `answered_via` is `telegram`. `expected_seq` is optional: when it is
  left out the write is a compare-and-set on `status` `open` alone.

Every other token is 403 whatever its scopes, including one that holds `answer:relay` with other scopes.
Body `{"option"?, "text"?, "expected_seq"?, "answered_by"?}`, no other fields. `option` is a
letter (`a` is the first option, up to six); `text` is trimmed, at most 300 characters. At least one of
them is needed. `text` alone is allowed on any decision: on one with options it is the owner's own answer (the
web's "Other" choice), stored as `answer` with no `pick`. `expected_seq` (0 or more) is the
decision's change sequence the caller saw; when sent, the write is a compare-and-set on it (a mismatch is
409 `stale_seq`), so the first answer wins across both channels. It sets `status` `answered`, `answer` (the
text when given, else the chosen option's text), `answered_by`, `answered_via`,
`answered_at` and `status_at` (never `pick`: it stays the agent's recommendation), moves the sequence above every other row so [the mirror](#get-apidecisions)
returns it, closes the decision's ask task `done` (see [Decisions](#decisions)), and writes one `decision.answered` event (`option`, `text`, `expected_seq`, `who`) whose `via` is
`telegram` for the relay and `loopboard` for Access, and whose `actor` is the token name or the email.
Returns the decision view.
Follow-up answers on an answered decision are not handled: they are 409. A decision whose `answer_at` is set (its
target is a Kanban card, Paperclip issue or GitHub PR whose own connector sent it) is answered at that source: an Access answer is 409
`{"error": "answer_at_source", "decision": view}` and writes nothing, because nothing carries it there. The relay's
answer is still taken (Telegram forwards it to the asking thread itself). A decision with only `answer_posted_to`
(a Hermes ask whose answer is also posted to a card, PR or issue) is answered here like any other.

Status codes: 200 answered; 403 neither an Access session nor the relay token; 404 flag off or unknown code; 409
`{"error": "already_answered", "decision": view}` when the decision is not open (including a lost race),
or `{"error": "stale_seq", "seq": <int>, "decision": view}` when it is open but its sequence is not
`expected_seq` (nothing is written); 422 bad body, no answer given (no option and blank text), text over 300
characters, an unknown option, `expected_seq` missing for Access, `answered_by` missing for the relay or sent by Access.

### POST /api/decisions/{reply_code}/card-answer

Answers a question with a form: a question card on its Paperclip issue, or a question of a source on the gateway.

**A question card** (GitHub issue #73). Off unless the Worker var `PAPERCLIP_ANSWERS` names the
card's project (project keys separated by commas; empty, the default, is off) and `DECISIONS_ANSWER_ENABLED` is `true`:
with either off the route is 404 for every caller. For a human: an Access session or a `human` token; every other token is 403.

Body `{"expected_seq", "action", "options"?, "reason"?, "answers"?}`, no other fields. `action` is `accept` (with
`options`, the ids ticked, on a card that has a list) or `reject` (with `reason`, at most 1000 characters) on a `confirm`
card, and `respond` on a `questions` card, with `answers`: `[{"question", "options", "text"?}]`. It must fit the card's
`form` (422 with a plain `detail` otherwise).

It sets the decision `answered` with the answer in the card's own words (`answered_via` `loopboard`) and queues one
`answer` message for the `paperclip` queue ([Runner queue](#runner-queue), Answers to cards). It calls nothing outside
Loopboard, and accepting only records the choice: `Yes, merged` merges nothing. Returns the decision view.

Status codes: 200 queued; 403; 404 switched off or unknown code; 409 `{"error", "decision": view}` with `already_answered`
(not open, or a second click), `answer_at_source` (a card without a `form`, a D-code, another project, a closed or moved
issue) or `stale_seq` (the question changed since he read it); 422.

While it is on, `GET /api/needs-you`, `GET /api/tasks/{key}` (`ask`, `open_asks`) and `GET /api/decisions/{reply_code}` add
`card_form` to such an open decision: the `form` without `version`, with the two labels as `accept` and `reject`, and
`not_sent` (`{reason, at, text}`) when his last answer to it was not sent.

**A question of a source on the gateway** ([gateway.md](gateway.md#answers)) that came with a `form`, from a source that declared
`answer`. Needs only `DECISIONS_ANSWER_ENABLED`. The same body; it must fit the form. The gateway gets the answer first, and only then
is the decision `answered`. Nothing changed after any other status than 200, but after 503 the gateway may have the answer: the same
call again is the same answer. 503 `{"error": "no_answer"}`: the gateway does not answer. 409 also with `switched_off`, `not_accepted`,
`unknown_source` or `wrong_format`, without a `decision`. 409 `already_answered` also when an earlier call had already given another choice; `decision` shows it.
Its `card_form` adds `pick` (the id of the recommended choice), and `not_sent` the connector's `evidence`. `not_sent` stands on the
decision itself too, also while it has no form to show. Its `answer_at` has `gateway: true`.

### GET /api/decisions

Scope `read`. The mirror: `?since=<int>` (default 0), `?limit=` (1 to 200, default 200). Returns
`{"decisions": [row...], "cursor": <int>}`, rows with a change sequence above `since`, oldest change
first, every stored status included. A row is `reply_code, status, status_at, task_key, epic_key,
link_how, target, answer, answered_by, answered_via, outcome_evidence, updated_at, asked_kind, asked_name,
asked_ref` (where it was asked, as the asks connector sent `asked_in`, or null: the Hermes router sends an Orca
ask's answer to that chat or worker; loopboard#58). An answer given on an Orca item (`decision_answers`) has
`answered_via` null. `cursor` is the
sequence of the last row returned, or `since` when none; send it back as `since`, and treat it as
opaque. Every insert and every change to a row moves its sequence up, so rows that share an
`updated_at` are never skipped. `?unsorted=1` returns `{"decisions": [view...], "total": N}` instead (decisions with no
project and no task, newest first by `created_at`, no `cursor`, `since` ignored). `total` counts every
unsorted row, whatever the page. Page with `limit` (1 to 200, default 200) and `offset` (0 or more, default 0);
the next page is `offset + limit`.

### GET /api/decisions/{reply_code}

One decision with its whole history. Scope `read` (or an Access session); an ingest-only token is 403.
Returns the decision view (see [the mirror](#get-apidecisions) for the fields, plus `question`, `options`
and `pick`, plus `seq`, the value the answer route takes as `expected_seq`) with `events` replaced by every event of the decision, oldest first, as
`{at, actor, via, kind, payload}` (`payload` decoded from JSON). Writes nothing. 404 for an unknown code.

### POST /api/decisions/{reply_code}/events

Records delivery progress for an answered decision. Token only, scope `decision:ack`: a token without
it is 403 whatever its other scopes (`read`, `write`, `ingest`, `human`), and a signed-in Access session
is refused with 403 even though it holds every scope. Why: the router (Hermes) records delivery with its
own token. A router write under an owner's login would look like an owner action, and an owner login must
never be needed to fake a delivery. Only the owner answers.

Body `{"kind", "evidence"?, "target_status"?}`, no other fields (422). `evidence` is trimmed, blank
becomes null, at most 500 characters. `target_status`, when given, must be the status the kind implies.

| kind | status change | needs | `target_status` |
| --- | --- | --- | --- |
| `decision.delivered` | none (an event only) | status `answered` or `picked_up` | not allowed |
| `decision.too_late` | none (an event only) | status `answered` or `picked_up` | not allowed |
| `decision.picked_up` | `answered` to `picked_up` | status `answered` | `picked_up` |
| `decision.done` | `answered` or `picked_up` to `done` | `evidence` (stored as `outcome_evidence`) | `done` |
| `decision.failed` | `answered` or `picked_up` to `failed` | `evidence` (stored as `outcome_evidence`) | `failed` |

`decision.too_late` is the router's report that the answer came after the agent's ask had closed (expired,
dropped or answered elsewhere), so no agent was given it; `evidence` says how the ask closed (`ask expired`).
`decision.delivered` and `decision.too_late` are idempotent: when an event of that kind with the same payload
(`{"evidence": ...}`) exists, the route returns 200 with the current view and writes nothing. Every other accepted write is
one batch: a compare-and-set on the decision's `seq` and status, then one event (actor the token's name,
via `api`, payload `{"evidence": ...}`). Each accepted write, a delivered or too-late event included, moves `seq` above
every other row so [the mirror](#get-apidecisions) shows the row again. The route never writes `answer`,
`pick`, `answered_by`, `answered_at` or `answered_via`; it only updates `status`, `status_at`,
`updated_at`, `outcome_evidence` and `seq`, and it cannot answer, re-open or drop a decision.

Status codes: 200 the decision view; 403 not a token, or no `decision:ack`; 404 unknown code; 409
`{"error": "not_answered", "decision": view}` when the decision is `open` (every kind, nothing written), or
`{"error": "stale_seq", "seq": <int>, "decision": view}` when the row changed under the write (nothing
written); 422 bad body, unknown kind, `target_status` that does not match the kind, evidence over 500
characters, missing evidence for `done`/`failed`, or any move not in the table (a repeated `picked_up`, or
anything on a `done`, `failed` or other final decision).

### PUT /api/decisions/{reply_code}/link

Files a decision. A signed-in Access session only: a token, whatever its scopes, is 403. Body
`{"project_key", "task_key"?}` (`task_key` may be a task or an epic of the project). Sets the
project, the task or epic and `link_how` `manual`, and writes one `decision.linked` event
(`from`, `to`, `who`); filing to the same target again writes none. The question, options, answer and
outcome are never edited. Returns the decision view. 404 unknown code, 422 unknown project or task.

### POST /api/decisions/{reply_code}/link/undo

Takes a question off the task or epic it was linked to by itself. No body (`Content-Type: application/json`, else 415). A signed-in
Access session only: a token is 403. The decision goes back to the project it had, `link_how` becomes `manual`, and nothing links it
by itself again. Its own open task goes back too when it had come along. Returns the decision view. 404 unknown code, 409 when a
person linked it or nothing linked it.

The decision view has `link`: `{why, undo}`, why the question is where it is and whether this route can take it back.

### GET /api/projects/{project_key}/decisions

Scope `read`. The decision log of a project, newest first (by `status_at`). Query: `status`
(`decided` = answered, done, failed; `unanswered` = open, expired, dropped; or one exact status),
`q` (text in the question or answer), `before` (epoch, on `status_at`), `limit` (1 to 200, default
50). Returns `{"decisions": [view...]}`. 404 unknown project, 422 unknown status.

## MCP (scope `read`)

### POST /api/mcp

A read-only [Model Context Protocol](https://modelcontextprotocol.io) endpoint: stateless JSON-RPC 2.0
over `POST`, one JSON reply per request, no sessions and no streaming. It needs scope `read`; auth
runs before the body is parsed (401 without credentials, 403 without `read`). `GET` and `DELETE` are
405. One message per request: JSON-RPC batches (arrays) are refused with -32600; MCP clients send
single messages.

Methods: `initialize` (echoes the client's `protocolVersion` when it is `2025-11-25`, `2025-06-18` or
`2025-03-26`, else `2025-06-18`), `ping`, `tools/list`, `tools/call`. A message without `id` is a
notification: 202, empty body. So is a client's JSON-RPC response (an object with `id` and
`result` or `error` but no `method`). Errors are HTTP 200 with a JSON-RPC `error`: `-32700` parse error,
`-32600` invalid request, `-32601` method not found, `-32602` unknown tool or invalid arguments.

A tool result is `{"content": [{"type": "text", "text": "<json>"}], "structuredContent":
{"result": <data>}, "isError": false}`, where `<data>` is what the matching REST route returns. A
missing epic, task or project is a tool result with `isError: true` and the REST 404 wording
(`epic DEMO-E9 not found`), not a JSON-RPC error.

| Tool | Arguments | Same as |
|---|---|---|
| `list_projects` | none | `GET /api/projects` |
| `get_board` | `project?`, `waiting_on?` (agent\|human\|source) | `GET /api/board` |
| `get_needs_you` | `project?` | `GET /api/needs-you` |
| `get_stalled` | `project?`, `waiting_on?` | `GET /api/stalled` |
| `get_unfiled` | `project?` | `GET /api/unfiled` (open items) |
| `get_epic` | `key` | `GET /api/epics/{key}` |
| `get_task` | `key` | `GET /api/tasks/{key}` |
| `get_project_tasks` | `project` | `GET /api/projects/{project_key}/tasks` |
| `list_decisions` | `project?`, `task?`, `status?`, `q?`, `limit?` | `GET /api/projects/{project_key}/decisions` (`task` narrows it; with no `project` it spans every project) |
| `get_evidence_gaps` | `project?`, `stage?`, `fixer?` | `GET /api/evidence` |

```
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_board","arguments":{"project":"DEMO"}}}' \
  https://loopboard.example/api/mcp
```

## Plugins

One report and one page each ([plugins.md](plugins.md)). A plugin that is off, or that nobody knows, answers 404 on both
routes to anyone who is signed in, and nothing of it is read or stored.

### POST /api/ingest/plugins/{plugin_id}

Scope `plugin:<id>`, alone: a token with any other scope beside it gets 403, and so does a signed-in Access session. Body: the
report, as JSON, at most 64 KB; its fields are the plugin's own ([Sandboxes](plugins.md#the-sandboxes-report)). A field nobody
knows is dropped. 200 `{"stored": true}`; `false` when the stored report was made later than this one, which is then ignored.
422 with one line in `detail` when the report does not fit, or was made over 5 minutes in the future; 413 when it is too large.
The last good report stays in all these cases. The path starts with `/api/ingest`, so a Cloudflare Access bypass for that path
covers it too.

### GET /api/plugins/{plugin_id}

Scope `read`. The newest report: `{"id", "made_at", "arrived_at", "old_after", "report", "tasks"}`. `old_after` is the number of
seconds after `made_at` when the page calls it old. `tasks` lists the records in the report that belong to a task, looked up at
this read: `[{"source", "id", "key"}]`; a record without a task is not in it. Before the first report:
`{"id", "report": null}`. 200.

## Writes (scope `write`)

Create, patch and confirm-done on an epic return the epic card as `GET /api/epics/{key}` shows it
(its `epic` object: derived `column` only, no stored column fields).

### POST /api/projects

Body: `{"key": "DEMO", "name": "Demo"}`; key matches `^[A-Z][A-Z0-9]{1,9}$`. 201, 409 if the
key exists.

### POST /api/projects/{project_key}/epics

Body: `{"title", "goal", "stage"? (idea|spec|plan|build|review|ship), "owner"?, "next_step"?,
"waiting_on", "home_url"?, "spec_url"?, "plan_url"?, "manual_column"? (backlog|todo|canceled; default todo, backlog parks the epic),
"question"? (max 300), "answer_how"? (max 200), "reply_code"? (max 80), "change_type"?
(enhancement|bug|tech-debt|chore|security, stored as `manual`; `null` in a PATCH clears it and hands it back to the
AI pass; see [Filing format](#get-apiformat)), "collection"? (true: a collection of small fixes, so it and its tasks need no
design or plan; the epic's reads carry `collection: true` only then)}`. URL fields accept only `http://` or `https://` (else 422).
Ask fields are stripped and blank counts as missing. An epic whose `waiting_on` is `human:…` needs
`question` and `answer_how`: 422 `An epic waiting on a human needs a question and how to answer.`
`goal` is the epic's description (shown as "Description" in the UI): required, at most 2000
characters, stored stripped; missing, null, empty or whitespace-only is 422. Its first paragraph is the
epic's goal, one short sentence on the outcome in at most 95 characters, so it shows whole on the board card
(docs/design-writing-standard.md; flagged, never refused).
`waiting_on` (`agent:<name>`, `human:<name>` or `source:<name>`) is required unless
`manual_column` is `canceled` (422 otherwise). Epic keys are `<PROJECT>-E<n>`, numbered per
project from 1. 201, 404 unknown project.

### PATCH /api/epics/{key}

Body: any of the epic fields above; null is rejected for fields that cannot be null and an empty
body is 422. `goal` cannot be set to null, empty or whitespace-only (422); a given `goal` is stored stripped.
`waiting_on` cannot be set to null, and a canceled epic cannot be reopened without
one, unless the epic stays canceled (422). A patch that sets `waiting_on` to a human or touches
`question`/`answer_how` must leave a human-waiting epic with both (422 with the message above);
other patches to older epics without a question still work. Moving an epic that shows in Backlog
out of it restarts the clock of its open tasks (their `last_activity_at` becomes now), so they do not all
turn stalled at once. 200, 404 unknown epic. Agents never set a column other than backlog, todo or canceled.
A `stage` or `waiting_on` set here is stored and returned as `stage_set`/`waiting_on_set`, but the board shows
the value worked out from the epic's work while there is any (see [GET /api/board](#get-apiboard), issue #47).

### POST /api/epics/{key}/confirm-done

No body, but the request must carry `Content-Type: application/json` (415 otherwise), so a
cross-site form cannot post it with the Access cookie. Confirms an epic that has no tasks is
done (an epic with tasks follows them). 200, 404 unknown epic.

### POST /api/items/{item_id}/filing

Body: `{"filing": "epic|standalone|ignored", "epic_key"?, "project_key"?}`. `epic_key` is
required for `epic`; `standalone` needs a project. Every filed item belongs to a task: if the
item's task is in the same project it moves to that epic (or to No epic for `standalone`),
otherwise a new task is made from the item (summary = title, description `Created from <url or
source:external_id>`, done_when `The linked work is live.`). `ignored` unlinks the item. Returns
the item row. 200, 404 unknown item or epic, 422 invalid.

409 when this would make a second task for a GitHub issue that an Orca item already links (the item's one issue, its
task live, in any project; see `claims` under [POST /api/ingest](#post-apiingest)): `Orca item helper#1
already links issue acme/app#3 and is on task DEMO-2: link the issue to DEMO-2, or take the link off the Orca item
first`. Creating a task with that issue as its `item_id`, and linking the issue to any other task, are refused the
same way.

**The task it leaves** (GitHub issue #96). When an item leaves a task that the board made for a piece of work, and that
leaves the task with nothing, the task is `canceled` in the same transaction. It gets a `task.status_changed` event with
`from`, `to`, `item` and a `reason`: `its only work went to DEMO-2`, `its only work was ignored` or `its only work went back
to Unfiled`. This holds for filing, link, unlink, a task made with the item's `item_id`, a follow-up that moves on, and the
second record of an item that changed its id. The task stays open when it was made by a person, or holds other work, a
question, a message, a doc link, a relation or an edit made through the write API. A move to another epic alone is filing, not
an edit. Filing the item back makes a new task for it; the canceled one stays canceled.
`worker/scripts/cancel_empty_tasks.py` does the same for tasks left empty before this rule (a dry run without `--apply`).

### POST /api/items/{item_id}/deployed

Body: `{"live_at": "<ISO 8601 with offset>"}`. Records deploy evidence on a merged PR item.
200, 404 unknown item, 422 if the item has no merged PR.

### POST /api/relations

Body: `{"from_type": "epic|item|task", "from_id", "to_type": "epic|item|task", "to_id"}`; creates a
`blocks` relation. A task's stored question waits in Later while a task that blocks it is open (GitHub issue #105). 201, 404 unknown subject, 409 if it exists, 422 if it points at itself.

### DELETE /api/relations/{relation_id}

204, 404 unknown relation.

### PUT /api/sources/{name}

Body: `{"stall_hours": 24}` (greater than 0, at most 8760). Sets the stall threshold for a
source. `name` matches `^[a-z][a-z0-9_-]{1,31}$` (else 422). The name `planned` is a pseudo-source:
it sets the stall threshold for tasks with no live links (default 168 h, 7 days). 200.

## Tasks (scope `write`)

Task keys are `<PROJECT>-<n>`, numbered per project from 1, separate from epic keys
(`<PROJECT>-E<n>`). Task routes return the task card as `GET /api/projects/{project_key}/tasks`
shows it. Every task write records events (`task.created`, `task.updated`, `task.status_changed`,
`task.done_confirmed`, `task.merged`, `item.linked`, `item.unlinked`) and recomputes the epics it
touches. A `task.updated` event (and an ingest's `item.updated`) records each changed field as
`{"from": old, "to": new}`; events written before that hold only the new value.

### POST /api/projects/{project_key}/tasks

Body: `{"summary" (1-300), "description" (max 2000), "done_when" (max 300), "goal"? (1-100, stripped), "labels"? (up to 10 lowercase slugs
of `a-z 0-9 -`, 1-32 characters each; duplicates are merged), "owner" (max 100),
"waiting_on", "type"? (task|bug, default task), "priority"? (high|medium|low, default medium),
"epic_key"?, "no_epic"? (true: it fits no epic; not together with `epic_key`), "refs"? (up to 10 keys like `OPS-8001`), "item_id"?, "question"? (max 300),
"answer_how"? (max 200), "reply_code"? (max 80, the exact text the Copy button copies), "ask_kind"?
(decide|review|release|confirm, default decide when a question is set), "not_before"? (epoch
seconds; the ask shows under Later until then), "work_kind"? (code|other: what review needs, a pull
request or an artifact; see [Evidence](#get-apievidence)), "change_type"? (enhancement|bug|tech-debt|chore|security,
stored as `manual`; see [Filing format](#get-apiformat))}`. Strings are stripped; a blank
required field is 422; a blank ask field counts as missing. A task whose `waiting_on` is
`human:…` needs `question` and `answer_how`: 422
`A task waiting on a human needs a question and how to answer.` Tasks made by ingest or filing
are exempt; Needs you gives them a standard question. `epic_key` must be an epic of the project (422; 404 unknown). With
`item_id` the item is linked to the new task. The status starts at `todo`; the reporter is the
caller. 201, 404 unknown project or item, 409 if a concurrent create took the key or an Orca item already links the
issue `item_id` names ([Filing](#post-apiitemsitem_idfiling)).

Agents filing a task write `goal`, `description` and `done_when` in the writing standard
(docs/design-writing-standard.md): a one-sentence goal on the outcome, a description of the problem, who it
is for and what changes in 2 to 5 short plain sentences (specifics after a `Details:` line, at most 6 short
lines, each fact once), and a done when of 1 to 5 `- ` outcomes that ends with the one check at the end as
its last line, `Check: ...`. Text off the standard is stored as sent and flagged in
[Filing format](#get-apiformat).

### PATCH /api/tasks/{key}

Body: any of `summary, description, done_when, goal, labels, owner, waiting_on, type, priority, refs, epic_key,
no_epic` (`true`: it fits no epic, 422 while it has one; `false`: it needs one; `null`: nobody has said),
`work_kind` (`null` clears it), `change_type` (stored as `manual`; `null` clears it and hands it back to the
rules and the AI) and the ask fields (`epic_key: null` moves the task to No epic; its linked items follow). A patch
that sets `waiting_on` to a human or touches `question`/`answer_how` must leave a human-waiting
task with both (422 with the message above); other patches to older tasks still work. `goal: null`
clears the goal. A change of `goal`, `description` or `done_when` stops the task following its source's
text ([design-source-text.md](design-source-text.md)). `labels` replaces the task's whole label set (labels are per project and created on
first use); omit it to leave the set unchanged, `[]` empties it, null is 422. A label change writes a
`task.updated` event carrying `labels`. Null is 422 for fields that cannot be null; `waiting_on` cannot be null while the task is open; an empty body is 422.
200, 404 unknown task or epic.

### POST /api/tasks/{key}/status

Body: `{"status": "todo|in_progress|review|done|canceled"}`. A task with live links follows them:
any status but `canceled` is 422 `status follows its links`. A human's move to `done` confirms it;
an agent's leaves the task in review awaiting confirmation. A merged task stays canceled (422).
200, 404 unknown task.

### POST /api/tasks/{key}/confirm-done

No body, `Content-Type: application/json` required (415 otherwise). A human confirms a task an
agent moved to done. A linked task (one whose status follows its links) can be confirmed too, for example after
its agent validated it: it becomes `done` (reason "Confirmed done by a human") whatever its links say from then
on; the `task.done_confirmed` event carries `over_links: true`. 200, 403 for an agent, 404 unknown task, 422 if an
unlinked task is not awaiting confirmation or a linked task is already done, canceled or merged.

### POST /api/tasks/{key}/merge

Body: `{"into": "<KEY>"}`. Moves the task's links to `into`, adds the key (and its refs) to the
survivor's `refs` and cancels the task with `merged_into`. Items titled with the old key keep
linking to the survivor. Returns the survivor. 200, 404 unknown task, 422 across projects, into
itself, from or into a canceled task, or when the survivor's refs would exceed 10 (`merged refs
would exceed 10; trim the survivor's refs first`).

The open questions come along (GitHub issue #106): each open decision linked to the task is linked to the survivor, and so
is the decision behind the task's own question. A question written on the task by hand moves with its waiter and with the
tasks it waits for. Where a question was asked never changes, so its answer goes where it always did. The undo of a "same
work" filing brings them back. 422 when both tasks ask an open question of their own (`answer one of them first`) or when the
survivor is closed: one question would hide the other. The filing reader then only suggests the merge. The 15-minute cron
links an open question it finds on a merged-away task to the survivor.

### POST /api/items/{item_id}/link

Body: `{"task_key": "<KEY>"}`. Links the item to the task; the item takes the task's project and
epic (`filing` `epic`, or `standalone` for a task with no epic). A merged-away key links to the
task it was merged into, as ingest does. Returns the item row. 200, 404 unknown item or task, 422
canceled task, 409 for a GitHub issue an Orca item links on another task
([Filing](#post-apiitemsitem_idfiling)).

### POST /api/items/{item_id}/unlink

No body. The item goes back to Unfiled (`filing` `unfiled`, no task or epic). Returns the item
row. 200, 404 unknown item.

Moving an item off a task (unlink, ignore, or a link to another task) and moving a task out of an
epic record that subject and old target in [Filing suggestions](#filing-suggestions) (`dismissed`, or
`moved` for an auto-filing), so the auto-filer never files it straight back.

## Filing suggestions

The auto-filing run ([design](design-auto-filing.md)) runs in the 15-minute cron when the Worker
variable `AUTO_FILING` is `suggest` or `auto` (unset or `off`: nothing). It matches unfiled items to
the tasks of their own project and open tasks without an epic to the epics of their own project.
With `auto`, sure matches are filed (at most 100 per run): actor `auto-file`, via `auto`, an
`item.linked` or `task.updated` event whose payload carries `"auto": true`, the `score` and the
`reasons`; the rest are stored as suggestions (at most 3 per subject). Title words alone are never sure of a task that belongs to
another issue than the item, or that has another epic than the item names. With `suggest`, nothing is
filed and sure matches are suggestions with `sure: true`. A subject with an `auto`, `undone` or
`moved` record is never filed automatically again, and a `dismissed`, `undone` or `moved` target is
never suggested again for it.

The same run joins a pull request with the Paperclip issue its title names when each has a task of its own (GitHub issue #110,
[the rule](design-auto-filing.md#a-pull-request-that-names-an-issue)): the newer task is merged into the older one, as an `auto` record with an Undo, or suggested as a
task to merge. Accepting such a suggestion between two projects moves the task over first, and its Undo brings it back.

### GET /api/filing-suggestions

Scope `read`. `?project=KEY` limits every list to one project. Returns `{"items": [...], "tasks":
[...], "questions": [...], "auto": [...], "proposals": [...]}`:

- `items`: open suggestions for items still `unfiled`, newest item first, then by `rank`:
  `{id, item_id, project_key, target_type, by_reader, target_key, target_title, target_epic_key, score, rank, sure, reasons}`.
- `tasks`: open suggestions for open tasks: `{id, task_key, task_summary, target_type, by_reader,
  project_key, target_key, target_title, score, rank, sure, reasons}`.
- `questions`: what a question with no task may be about: `{id, reply_code, question, status, project_key, target_type, by_reader,
  target_key, target_title, score, rank, sure, reasons}`, newest question first.
- `auto`: auto-filings of the last 14 days still in state `auto`, and merges and project moves a person made (`by_hand`), newest first: `{id, subject_type,
  score, reasons, filed_at, item_id, title, url, task_key, project_key, target_key, target_title}`
  (`item_id`/`url` for items, `task_key` for tasks, `reply_code` for questions; `title` is the item title, the task summary or the question), with `target_type` and `by_reader`.
- `proposals`: epics the [filing reader](design-filing-reader.md) proposes: `{id, project_key, project_name, new_project, title, goal, why,
  members: [{key, summary}]}`. `new_project`: a yes makes the project too.

`target_type` is `task`, `epic`, `project` or `note` (then `target_key` is the note's path). `by_reader`: it comes from the filing reader.

`score` is 0..1, `rank` 1..3, `reasons` a list of short strings. 200.

### POST /api/filing-suggestions/{suggestion_id}/accept

Scope `write`, no body (`Content-Type: application/json`, else 415). Files the subject to the target
of an open suggestion: the item is linked to the task as
[POST /api/items/{item_id}/link](#post-apiitemsitem_idlink) does, or the task moves into the epic.
The record becomes `accepted` (with `decided_by`) and the subject's other open suggestions are
removed. For the other targets: a task is merged into the task, a record gets a new task in the epic, a record or task goes to the
project, and a note is linked. Returns the record. 200, 404 unknown suggestion, 409 not open, or the subject is already
filed.

### POST /api/filing-suggestions/{suggestion_id}/dismiss

Scope `write`, no body. "Not this": the open suggestion becomes `dismissed` and is never made again.
Returns the record. 200, 404, 409 not open.

### POST /api/filing-suggestions/{suggestion_id}/undo

Scope `write`, no body. Undoes an auto-filing: the item goes back to Unfiled, or the task back to No
epic; a note link is removed, and a task the filing reader made is canceled. A question goes back to its project. A merge or a move to another project that a person made (`by_hand`) can be undone too, with all it
took along. The record becomes `undone`. 409 when the record is neither, or when the subject was moved
since (the record then reads `moved`). Returns the record. 200, 404.

### POST /api/filing-proposals/{proposal_id}/accept

Scope `write`, no body. Makes the proposed epic (and its project, when that is new) and moves the tasks that still have no epic into it.
Returns `{id, state, epic_key}`. 200, 404, 409 already decided.

### POST /api/filing-proposals/{proposal_id}/dismiss

Scope `write`, no body. The proposal is `dismissed` and its tasks are in no later one. 200, 404, 409 already decided.

## Filing reader

For `loopboard read` ([design](design-filing-reader.md)). Everything is off until the Worker variable `FILING_READER` is `suggest` or `auto`.

### GET /api/filing-reader

Scope `read`. `?limit=` 1 to 40 (default 20). The records to read next: `{mode, left, records, loose, epics, projects}`. A record is `{ref,
hash, asks, project, change, question, text, tasks: [{key, about}]}`; `asks` says which questions are open. `loose`: tasks that fit no epic, only
when nothing is left to read. Off: `{"mode": "off", "records": [], "left": 0}`.

### POST /api/filing-reader

Scope `write`. `{"answers": [...]}`, at most 5: `{ref, hash, project, project_sure, epic, epic2, epic_sure, task, task2, task_sure, note,
note_sure, notes: [{ref, title, about, role}], why, goal, done_when}`. `hash` is the one that was handed out and `notes` are the notes that were offered. A name that was not
offered counts as no answer. Returns `{read, filed, suggested, later, dropped, filled}`: `later` are records that changed meanwhile or that
the second model did not answer about. 200, 409 when it is off or has no `AI` binding, 422.

### POST /api/filing-reader/proposals

Scope `write`. `{"groups": [{project, new_name, title, goal, why, members}]}`, at most 10. Stores the groups that hold three or more loose
tasks; makes no epic. Returns `{proposed}`. 200, 409 off, 422.

## Doc links (scope `docs`)

Design, plan and artifact notes linked to a task or an epic, the evidence of
[GET /api/evidence](#get-apievidence). Loopboard stores the path or URL and a title, never the note
itself. A signed-in Access session holds the scope too; `read` and `write` tokens do not.

### PUT /api/doc-links

Body: `{"subject": "<task or epic key>", "links": [{"kind", "ref", "title", "role"}]}` (at most 20
links). `kind` is `note` (a path in the owner's notes: relative, ends in `.md`, no `..` segment) or
`url` (`http://` or `https://`); `ref` 1-500 characters, `title` 1-200 (both stripped); `role` one of
`design, plan, artifact, adr, research, other`.

Replaces the links this writer (the token's name, or the Access email) added to the subject: links
not in the body are removed, new ones added, an empty list clears them. Other writers' links are
never touched. A link another writer already holds (same role and ref) stays theirs and is not
duplicated. A merged-away task key writes to the task it was merged into. Records one
`doc_links.replaced` event on the task or epic with payload `{"writer", "added": [refs],
"removed": [refs]}` (both empty when nothing changed). It does not touch the task's activity clock.
Returns `{"subject": "<key>", "links": [{kind, ref, title, role, added_by, added_at}]}`, this
writer's links. 200, 404 unknown task or epic, 422 bad body. Not part of `/api/ingest`.

## Old keys of moved work

Epics and tasks moved to another project (`worker/scripts/move_project.py`, see
[design-project-moves.md](design-project-moves.md)) keep their rows and get the target project's next keys;
each old key is stored in `key_redirects` (migration 0013). Then:

- `GET /api/tasks/{key}` and `GET /api/epics/{key}` with an old key answer as for the current key, plus
  `redirected_from`; the task and epic writes (`PATCH`, status, confirm-done, merge) accept an old key too and
  act on the moved row. The runner queue and the decision routes take current keys only.
- Ingest resolves an old `task_key` or `epic_key` (a title prefix) to the moved task or epic.
- A project never hands out a key it gave away: new task and epic keys count the moved keys' numbers.

## Runner queue

One outbound queue per runner (`hermes`, `orca`): the owner's answers, send-backs, revision requests and
cancels wait here for the runner that owns the task. The runner pulls them (nothing reaches into the runner's
machine), acts on its own record and acknowledges twice: `delivered` (it reached the runner's agent) and
`acted` (the runner reopened, revised or canceled its own record). Loopboard never writes into a runner's own
system. Design: [design-runner-queue.md](design-runner-queue.md).

Who owns a task comes from its links. The task's origin item decides first, then its newest open link:

| link source | runner | `target` (what the runner acts on) |
| --- | --- | --- |
| `kanban` (a card) | `hermes` | `kanban:<card id>` |
| `hermes-asks` (an ask) | `hermes` | `hermes-ask:<reply code>` |
| `orca` (an item, or one of its workers) | `orca` | `orca:<bot>#<n>` (a worker is addressed by its item) |
| `paperclip` | none: tracked only, answered at its source; a note, where switched on, waits in the `paperclip` queue | `paperclip:<issue>` |

A task with a Paperclip origin, or only Paperclip links, is tracked only: it has no queue and shows its
source link instead. A task with none of these links has no runner.

Reviews: a task waiting on a human (`waiting_on` `human:*`) with an open PR waiting on his review (a `github` link
in `review`, not merged, whose own `waiting_on` is `human:*`: the PR the task page tags "Your review") gets review
actions, with or without a decision: `merge`, `send_back` and `close`, each about that PR. With several such PRs the
task's origin PR comes first, then the newest activity. A PR whose checks are running (`source:CI`), whose checks
failed (back with its agent) or that is a draft takes no review actions, so a task with only such PRs has no
`review`: `merge` and `close` answer 409 `no_review`, and its own actions (below) stay.
A review goes to the runner whose open record (an open Kanban card or Orca item, origin first) owns the work, with
that record as `target`. A PR that no open runner record owns, such as a Paperclip agent's PR or one with no runner
link, goes to `hermes` with the PR itself as `target` (`github:<owner>/<repo>#<n>`); when the task has a Paperclip
link, `relay` names it (`paperclip:<issue>`) and Hermes relays the message there, since Paperclip is tracked only.
Merging stays the owner's act and is only queued: the runner merges, Loopboard never does.

Validation: `validate` asks the task's agent to check each done-when outcome and the one check at the end (met, not met or
can't tell, with evidence) and reply. It goes to the task's runner; a task no runner owns but with a review goes where the review
goes (validating only reads). The runner sends the agent's reply with its `acted` ack, and the message view carries
it as `reply`.

Nudge: `comment` is a short note from the owner to the agent that owns the task (the task page's nudge box). It
needs text and goes to the task's runner like `revise`, never to a review's runner, also when no agent is working
(the runner reopens its own record). The runner delivers it as one turn to that agent and sends the agent's reply
with its `acted` ack. It ships switched off: until the Worker var `NUDGE_ENABLED` is `true`, a `comment` answers
409 `nudge_off`, because a runner that does not know the kind would read it as a send-back.

Bump box (GitHub issue #30): a nudge for an open task that has no runner record (no Kanban card, Hermes ask or
Orca item). It is off unless the private Worker var `BUMP_AGENTS` holds a JSON object of agent name to runner, for
example `{"<agent>": "hermes", "<other agent>": "paperclip"}` (names compared without case; a string holding the
JSON or a JSON object both work; absent, blank or invalid is off). The runner comes from the task's `waiting_on`
agent (`agent:<name>`), never from `owner`. A name mapped to `hermes` or `orca` goes to the Hermes runner with the
task itself as target, `task:<KEY>` (Orca can only reach an existing item), and only as a `comment`; a name mapped
to `paperclip`, or one missing from the map, gets no runner (409 `no_runner`, as before). A message whose target is
`task:<KEY>` also carries the brief the runner needs without a read token: `task_goal`, `task_description` (cut to
1,500 characters), `task_url` (the task's page) and `task_notes` (the task's doc links as `{"kind", "ref", "title",
"role"}`, never the notes' text). No other message carries these keys.

A note on a task waiting for the owner's Confirm done (GitHub issue #36): an agent's done on a task with no live
link is stored `done` and waits for a human to confirm (`awaiting_confirmation`). While both `NUDGE_ENABLED` and
`BUMP_AGENTS` are on, such a task counts as open for a `comment`: with a runner record it goes to that record's
runner, as any nudge; without one, the bump box's rule above applies (Hermes, target `task:<KEY>`). The `comment`
also moves the task back to `in_progress` (still waiting on its agent) and records a `task.status_changed` event
(`{"from": "done", "to": "in_progress", "reason": "a note says what is missing", "note": <message id>}`) before its
`task.message_queued`, so the task leaves Needs you until the agent reports done again (the agent's own
[POST /api/tasks/{key}/status](#post-apitaskskeystatus) `done` brings the confirm back). While that event is the
task's newest status change, the task page's `reason` reads `Sent back to <Agent> with your note` in place of
`Moved by hand` (the board's views keep derive's line). With either switch off, such a task answers as before.

Notes to Paperclip (GitHub issue #72): while the Worker var `PAPERCLIP_NOTES` names a task's project (project keys
separated by commas; empty, the default, is off) and `NUDGE_ENABLED` is `true`, a `comment` on a task tracked only
goes to the `paperclip` queue, target `paperclip:<issue>`: the task's open issue, else its origin, else the newest. So does a
`validate` (GitHub issue #111) while that issue is open and an agent has it; no other kind does. The delivery script ([connectors.md](connectors.md#notes-to-paperclip)) posts it as one comment.
Messages of this queue carry eight more keys: `project` (the task's project key), `link` and `source_ref` (the comment it became, or the card), `reply_by` (who wrote
`reply`), `held_reason` and `held_at` while it waits for a reason, `not_sent_reason` and `not_sent_at`; their `state`
can also be `not_sent`. `held_reason` is `paperclip_down`, `login_refused`, `unsure` (the post was not confirmed) or `agent_retry` (Paperclip is about to try the agent's last run again).
`not_sent_reason` is `agent_paused`, `agent_off`, `issue_paused`, `issue_done`, `issue_canceled`, `not_on_board`,
`review_format`, `too_old`, `refused`, `issue_blocked`, `card_waits`, `no_agent` or `switched_off`
([what each means](design-runner-queue.md#ask-to-validate-in-paperclip)). A note queued for over 24 hours reads `not_sent`, `too_old`, unless it is held
as `unsure`.

Answers to cards (GitHub issue #73): an `answer` in the `paperclip` queue is his answer to a question card
([card-answer](#post-apidecisionsreply_codecard-answer)); its view adds `card_answer`, what to press:
`{id, version, kind, url, action, options, reason, answers}`. It takes the reasons above except `review_format`, `card_waits`, `no_agent` and `agent_retry`, and more:
`held_reason` `agent_busy` (Paperclip takes no answer while the asking run still saves its work); `not_sent_reason`
`card_answered` (answered there first), `card_gone` (withdrawn, replaced or removed) and `card_changed` (not the card he
read). The question follows it: `delivered` makes its decision `done`; `card_answered` makes it `done` with the answer
found there; `card_gone`, `issue_done` and `issue_canceled` close it as `moot`; every other `not_sent` opens it again. An
answer queued for over 24 hours is not sent (`too_old`) and its question opens again, by the cron, unless held as
`unsure`. A D-code's answer stays in the `hermes` queue, unchanged.

A message view is `{"id", "runner", "kind", "target", "pr", "pr_url", "relay", "task_key", "task_summary",
"decision_code", "text", "created_by", "created_at", "delivered_at", "delivered_evidence", "acted_at",
"acted_evidence", "reply", "task_criteria", "state"}`. `kind` is `answer`, `send_back`, `revise`, `cancel`, `merge`, `close`,
`validate` or `comment`; `pr`, `pr_url` and `relay` are set on review messages only; `reply` is the agent's reply (null until it
sends one); `task_criteria` lists the task's done-when outcomes, then its one check at the end as `Check: ...` (what a validation checks; empty when none); `state` is `queued`, `delivered` or `acted`.

Answers: an Access answer ([POST /api/decisions/{reply_code}/answer](#post-apidecisionsreply_codeanswer)) to a
decision from the `hermes-asks` source also queues one `answer` message for `hermes` (target
`hermes-ask:<code>`, text the stored answer). Its delivery follows the decision's own events
([POST /api/decisions/{reply_code}/events](#post-apidecisionsreply_codeevents)): `decision.delivered` or
`decision.too_late` mark it delivered, `decision.picked_up`, `decision.done` or `decision.failed` mark it acted
on, so the Hermes runner keeps delivering answers the way it already does and does not ack them here.
A relay (Telegram) answer queues nothing: it reached the asking thread already.

The runner routes take a token whose scopes are exactly `runner:<name>` (made with
`make_token.py --scopes runner:orca`). A signed-in Access session holds no runner scope (403). When the site
sits behind Cloudflare Access, `/api/runners/` needs its own path-scoped Access app with a `bypass` policy (a
copy of the `/api/ingest` one), so a runner's bearer token reaches the Worker; the token is the gate there.

### GET /api/tasks/{key}/messages

Scope `read`. The task's queue: `{"runner", "target", "tracked_only", "source_url", "review", "can_send",
"messages"}`. `review` is `{"pr", "url", "runner", "target", "relay"}` when the task offers review actions (see
[Runner queue](#runner-queue)), else null.
`runner`/`target` are null when nobody owns the task; `tracked_only` is true (and `source_url` the source's
link, `source` its name) for a task whose source the board only follows. Work of a source on the gateway, or a question or change of one with no work behind the task, adds `source` and `declared`, the commands that source said it
accepts, in the contract's words. With one that can be sent, `runner` is the source and `target` `<source>:<its own id>`; such a `review` has `source` and `declared` too. `can_send` says whether this caller may queue (a human: an Access session or a
`human` token). `messages` holds the task's newest 50 message views and the commands given to sources on the gateway, newest first. Those have
the same keys, with `source` (also as `runner`), `command` (its id there), `reply_by`, `link`, `source_ref`, `evidence`, `held_reason`,
`not_sent_reason` and their times. 404 unknown task.
While the bump box is on (`BUMP_AGENTS`), three cases add keys after `messages` (switched off, none does):
- an open task with no runner record that waits on a mapped agent: `runner` `hermes`, `target` `task:<KEY>`, plus
  `"unlinked": true` and `"agent"` (the name from `waiting_on`); with the nudge on too, a task waiting for the
  owner's Confirm done counts as open here (see [Runner queue](#runner-queue));
- one that waits on an agent mapped to `paperclip` or not in the map: `"no_runner": "paperclip" | "unknown"`,
  `"agent"`, and `"source_status"`; `source_url` is then the record's link; with the nudge on too, a task waiting
  for the owner's Confirm done that names no agent reads `"no_runner": "no_agent"` with `"agent": null` (the page
  shows the box disabled, saying no agent is named);
- a Paperclip task (`tracked_only`): `"agent"` (null when it waits on no agent) and `"source_status"`.

`source_status` is where the task stands at its source, from the record the board already holds (no call out):
its Paperclip issue, else its GitHub PR or issue (origin first, then newest), as `{"source", "ref", "url",
"status", "category", "synced_at"}` (`status` the source's own word, `synced_at` when the sync last brought a change
of it), or null when it has neither.

A Paperclip task that takes a note (see [Runner queue](#runner-queue), Notes to Paperclip) adds `"note"`: `{"runner":
"paperclip", "target", "ref", "url", "agent", "closed"}`. `agent` is the agent the issue is assigned to (null: a note
starts nobody); `closed` is `issue_done` or `issue_canceled` when the issue takes none, else null. The key is absent
everywhere else.

### POST /api/tasks/{key}/messages

Scope `write`, and a human caller (Access session or `human` token); any other token is 403. Body
`{"kind": "send_back" | "revise" | "cancel" | "merge" | "close" | "validate" | "comment", "text"?}`. `text` is trimmed
(inner spaces folded), at most 500 characters; `send_back`, `revise` and `comment` need it (422 without), the others
may go without. On a
task with a review, `send_back`, `merge` and `close` are about its PR and go where the review goes (a Paperclip
task included); every other message goes to the task's runner (a `validate` on a task with no runner but a review
goes where the review goes; one on a task of an open Paperclip issue, in a project that takes notes, goes to that issue's agent). Queues one message and records one
`task.message_queued` event (`{kind, message, runner, target}`, plus `pr` for a review). Returns 201 with the
message view. 404 unknown task; 409 `tracked_only` (Paperclip, outside a review and where notes are off), `issue_done` or `issue_canceled` (a note to a
closed Paperclip issue; a `validate` too, unless a review takes it), `no_agent` (a `validate` on an issue no agent has), `validate_waits` (one
on the same issue still waits to go, or was sent less than 24 hours ago and has no answer), `no_runner` (no runner link),
`no_review` (`merge` or `close` with no open PR waiting on a human), `merged` (a merged-away task) or `nudge_off` (a
`comment` while `NUDGE_ENABLED` is not `true`); 422 bad body.
On work of a source on the gateway the message goes there and not into a runner's queue ([gateway.md](gateway.md#what-he-sends)): 409 `not_accepted` (the
source does not take it) or `switched_off`, and 503 `no_answer` when nobody knows whether the gateway has it: the same body sent again is then the same message.

### Answering a question in words

Every open question he is asked in words is answered on the board (loopboard#130). One with a decision (a D-code) is answered on it
([POST /api/decisions/{reply_code}/answer](#post-apidecisionsreply_codeanswer)). The routes below take the rest: a question stored on a
task or an epic, and one the board works out from a record (a blocked card, a card in review, an Orca item that needs input). Such
an ask has `in_words: true` in `GET /api/needs-you`, `GET /api/tasks/{key}` and `GET /api/epics/{key}`. Merge and release rows,
Confirm done, an issue that is only assigned to him and questions answered at their source are not in words: they keep their buttons.

Who gets it, first match: the runner (or gateway source) whose record owns the task, as for a nudge; the agent of its Paperclip
issue, where notes are on and the issue is open; else the front-desk agent, as a message about the task itself (`task:<KEY>`, also
for an epic: `task:<EPIC_KEY>`), which names the agent responsible when there is one and otherwise asks to find one. The
Worker var `FRONT_DESK_AGENT` names the front desk (an agent's name as `waiting_on` writes it, without `agent:`); blank, it is `front-desk`.
It needs `DECISIONS_ANSWER_ENABLED` and `NUDGE_ENABLED`, and for the front desk `BUMP_AGENTS`.

What goes out is a `comment` with everything in `text`: the question, his words, the task or epic with its goal and page, and what to
do with it. Its view also has `about`: `{"kind": "answer" | "ask", "question", "text"}`. For an epic `task_key`, `task_summary`, `task_goal` and
`task_url` are the epic's.

An `answer` takes the question off the board at once: a stored question is cleared, and the task or epic waits on the agent responsible
(on the front desk while `BUMP_AGENTS` does not map that agent to a runner). A sync of the request the task was made from does not make
it wait on him again. A question worked out from a record stays away until that record stands another way, or changes after the
agent acted. When the answer does not arrive (`not_sent`, or a Paperclip note older than 24 hours), the question is open again. An `ask` changes
nothing: the question stays open.

`GET /api/tasks/{key}` and `GET /api/epics/{key}` carry `question_messages` when there are any, the newest 20 first: `{"id", "kind", "question", "reply_code",
"text", "agent", "through", "created_at", "delivered_at", "acted_at", "reply", "reply_by", "state", "not_sent_reason"?}`, `state` as in a message view.
`GET /api/epics/{key}` also has `ask`, the epic's own question, while it waits on him.

### GET /api/tasks/{key}/question

Scope `read`. What the task asks him in words and who gets what he writes: `{"question", "code", "answerable", "choices", "to", "can_send", "why"?, "messages"}`. `messages` are
the rows of `question_messages` about that question. `to` is
`{"agent", "through"}`: the agent responsible (null when nobody has the task) and the front desk, when the message goes to it first.
`reason` (only when there is one) says why the record behind the question stopped. `answerable` is false when no question is recorded, or with `?code=<D-code>`, which reads the same for a message about that
decision. `why` says why nothing can be sent: `answers_off`, `nudge_off`, `no_road`, `closed` or `owner_only`. 404 unknown task.

### POST /api/tasks/{key}/question

Scope `write`, and a human caller. Body `{"kind": "answer" | "ask", "text", "question", "code"?}`: `text` at most 1,000 characters, `question` the
words he saw, `code` only with `ask`. 201 with the new row of `question_messages`. 409 `{"error", "now"}`: `already_answered`, `changed` (another question is
open now), one of the reasons above, or what the gateway said; 503 `no_answer`; 422 bad body, or an `answer` where no question is recorded.

### GET /api/epics/{key}/question

The same for an epic's own question.

### POST /api/epics/{key}/question

The same for an epic's own question.

### GET /api/runners/{runner}/messages

Runner token (`runner:<runner>`) only. The runner's messages not yet delivered, oldest first:
`{"messages": [view]}`, at most `limit` (1-50, default 50). A delivered message leaves the pull; the runner
still acks it `acted` later. The `paperclip` queue adds `on_board` to each (its issue is still an item of the task),
and `project` (the task's project key), takes `state=delivered` (default `queued`; 422 on another queue) for the sent notes of the last 14 days that wait for
a reply, newest first, and lists only messages of projects that `PAPERCLIP_NOTES` names. Without `kind` it lists notes only; `kind=validate` lists the Asks to
validate instead, and `kind=answer` the answers to cards, of the projects `PAPERCLIP_ANSWERS` names (each 422 on another queue). 404 unknown runner; 403 another runner's token, any other token, or an Access
session.

### POST /api/runners/{runner}/messages/{mid}/ack

Runner token (`runner:<runner>`) only. Body `{"state": "delivered" | "acted", "evidence", "reply"?}`; `evidence`
(1-300 characters, trimmed) says how (`turn queued in <session>`, `orca item 7 reopened`). `reply` (at most 4000
characters, line breaks kept, ends trimmed) is the agent's answer, such as a validation's per-criterion result; it
comes with `acted` only (422 with `delivered`) and is stored with the first `acted` ack. `delivered` sets
`delivered_at` once; `acted` sets `acted_at` once and `delivered_at` too when it was not set. A repeated ack
changes nothing and returns 200 with the current view (the first evidence stands). Each first ack writes one
task event, `task.message_delivered` or `task.message_acted` (`{message, evidence}`, plus `reply` when sent).
Returns the message view.

The `paperclip` queue takes more (422 on another queue): `delivered` with `link` and `source_ref`; `acted` with
`reply_by`, which changes nothing before `delivered`; `held` with a `reason` (it may repeat and writes no event); and
`not_sent` with a `reason`, which ends the wait and writes `task.message_not_sent` (`{message, evidence, reason}`).
Of `delivered` and `not_sent` the first stands. `card_answered`, and only it, comes with `found`
(`{answer, answered_by?, answered_at?}`), and the reasons of an answer are 422 on a note.
404 unknown message, or a message of another runner; 422 bad body.
