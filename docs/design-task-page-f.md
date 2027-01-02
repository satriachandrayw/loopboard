# Task page F: a tracker page that explains itself

Status: done, 22 Dec 2026, except slice 2C. Slice 1 is ba321aa, 2A 80f437a, 2B eab514a, 3 31756d2, 4 32a1821,
and 5 e7b0f74. Slice 2C (push progress on the event) is not built, and whether it will be is unknown.

GitHub issues #17, #18, #19 and #20. After three mockup rounds the owner picked one design, called F here, for
the task page, the board card and the Needs you row. Issue #20 adds one slice right after the task page: runner
progress on every task, and a status page per project that shows what is moving, what waits on the owner and
what is forgotten (§ Nothing orphaned). This document is the spec the build follows. Its plan is `docs/plans/2026-12-14-task-page-f.md`.

## Why

The owner's feedback on the task page, in his words:

- "overhaul the design since its too plain and too much information bloated" (#18)
- "thin context about each card. when i open it, its hard to understand whats going on, the related link and
  related information about it" (#19)
- a comment box that reaches the agent and replaces Send back, and the agent's question answered on the
  task (#17)

He reads Loopboard mostly on a phone and an iPad in landscape (about 1133 px wide), and today he answers
almost every question in chat instead of on the task. F aims at a task page he would rather open than the chat.

## Product rule

**Loopboard tracks the card and lets the owner nudge the agent directly. It is not another chat interface.**

So the task page has:

- **No chat look:** no message bubbles, no avatars, no chat list, no pinned message bar and no "typing" state.
- **A log, not a conversation:** the activity is a timestamped log of rows. Each row has a small name tag
  (`You`, the agent's name) or an icon for a system change.
- **One nudge box:** a single box sends a short message to the agent that owns the task, through the runner
  queue (`docs/design-runner-queue.md`). Loopboard queues it, and the runner delivers it. Loopboard never
  starts a run.
- **Tracking facts on board cards** (pull requests, who holds the next step, the last change), never an
  agent's message.

Amber means "waiting on you" and nothing else, in light and dark alike. Light and dark share one layout.

## The task page

### One panel style

Every section of the task page sits in a panel of the same style, at every width, in light and dark:
- a 1 px border in the border colour, a 10 px radius, and the panel background (white in light, the raised
  dark surface in dark), on the grey page background;
- its heading inside the panel, as the first line: 11 px, weight 700, muted, with an optional count or link on
  the right, and a 1 px rule under it;
- 12 px between panels.

The sections are the brief, the question card (amber border), the nudge box (heading `NUDGE <AGENT>`, one
line high under a question), pull requests, Decisions · Epic · Notes (the rows on the phone, three panels in
the sidebar) and activity. Nothing sits bare on the page or floats between panels, and no panel uses a tinted
background. The phone page uses the same grey page background, so its panels read as panels too.

### Type

- **Font:** DM Sans in every screen of the app, light and dark, replacing Geist. The owner picked DM Sans as
  drawn in the mockups.
- **How it is served:** self-hosted from the npm package `@fontsource-variable/dm-sans` (OFL-1.1, the same
  packaging the app uses for Geist today), imported once in `web/src/main.tsx`.
  - Vite emits its `.woff2` files into the app's own `/assets/`, so they load from the app's origin. The
    Content-Security-Policy `default-src 'self'` and the other headers stay as they are.
  - A third-party font host is not allowed: the CSP would block it.
  - The installed PWA needs nothing extra: it has a manifest but no service worker, so the fonts load like any
    other asset of the app.
- **Faces and fallback:** the variable weight axis only (`index.css` of the package: normal style, latin and
  latin-ext subsets, `font-display: swap`). Fallback stack:
  `'DM Sans Variable', 'DM Sans', -apple-system, 'Segoe UI', Roboto, sans-serif`.
- **What it adds:** two `.woff2` files, latin 36.9 KB and latin-ext 18.2 KB. A browser downloads only the
  subsets the text on screen uses, so an English page fetches the latin file only.
- **What it removes:** Geist's five `.woff2` files (latin 29.4 KB, latin-ext 16.5 KB, cyrillic 15.1 KB,
  cyrillic-ext 7.4 KB, vietnamese 8.0 KB).
- **Net:** a first page load gets about 7.5 KB more font (36.9 KB against 29.4 KB), and the built assets hold
  about 21 KB less font in total.

### Wide layout (container 840 px or wider)

Two columns: a left column, and a right sidebar fixed at 300 px (320 px from 1400 px), with a 20 px gap
(28 px from 1400 px). The page uses the workspace width, so at 1133 px with the app's 240 px sidebar open the
container is about 890 px and still gets two columns.

**Left column, top to bottom:**

1. **Title:** the task summary, 22 px, weight 700 (24 px from 1400 px). The task key, project and epic sit in
   the top bar as a breadcrumb.
2. **The brief.** One bordered panel:
   - **Header line:** the stage word on the left (`Todo`, `In progress`, `Review`,
     `Review · waits for release`, `Done`), and the heartbeat marker on the right.
   - **Four rows**, each a 40 px label column plus text:
     - `What`: the goal.
     - `Now`: one plain sentence, then the PR bar, then a small agent note.
     - `Next`: who holds the next step and what it is.
     - `Last`: the time and the last thing that happened.
3. **The question card** (only when a question waits on the owner): an amber-bordered card.
   - **Header:** `Waiting on you · <agent> asks · <code> · <time>`.
   - **Body:** the question, the options as selectable rows (the agent's pick tagged `Pick`), and a
     `Send answer` button. A small `or reply <code> in chat` sits next to the button.
   - This is the existing answer box (`AnswerBox`), restyled.
4. **The nudge box:** its own panel, headed `NUDGE <AGENT>`, holding a text box and a `Send` button, with one
   hint line under it.
   - With a question open, the text box is one line high and the panel sits under the question card.
   - Without a question, the panel takes the question card's place and the text box is three lines high.
5. **Pull requests:** a panel headed `PULL REQUESTS`, with the PR bar's count on the right.
   - **Rows:** one per PR that still needs something: number, title and a tag.
   - **Fold:** PRs that are live are folded behind `<n> live PRs · show`.
   - **Hidden:** closed (not merged) PRs are not listed.
6. **Activity:** a panel headed `ACTIVITY` (with `oldest first` on the right), oldest first.
   - **Fold:** the newest 10 rows show, and `<n> earlier updates` loads the next older page above them.
   - **Rows, one line each** (owner's pick, 14 Dec 2026: "make the activity to be one-liner as possible"):
     - **Layout:** a time column, then a name tag or an icon, then the text on one line, cut with an
       ellipsis.
     - **Opening a row:** a tap or click opens it in full, with its detail below and a link to its item. A
       pointer also sees the full text as the row's title.
     - **No actor line:** a small name tag (`You`, the agent's name) shows only when a person or an agent
       wrote the row. System and connector rows get an icon and no name.
     - **Connector wording is short,** with the item's title last so the ellipsis cuts the title, not the
       event: `PR #443 opened · Store parties as rows`, `PR #5 merged · <title>`, `PR #5 went live · <title>`,
       `Orca bot#4 added · <title>`, `Card <id> linked · <title>`. The repository shows only when the task's
       pull requests come from more than one (`PR acme/app#443 opened · …`).
     - **Rows someone wrote** (a note, a message, an agent's reply) are clamped to one line like the rest:
       `<what> · <text>`, with the whole text on a tap.
     - **The one exception is an answer the owner gave:** `D-12 answered · <his answer>` wraps instead of
       being cut, so his own answer is never hidden. The question is in the row's detail.
     - **Brief:** the brief's `Last` row uses the same one-line wording. It is one line on a wide page; on a
       narrow one (the phone) it takes up to two lines, and a tap shows the whole line (owner's pick, 15 Dec
       2026: "Up to two lines on the phone"). Activity rows stay one line at every width.
   - **A sent nudge** shows `Delivered <time>` and `<agent> acted <time>` under its text, and the agent's
     reply as its own row when there is one.
   - **An open question** shows as a system row: `<agent> asked <code> (Waiting on you, above)`.

**Right sidebar:** Details first, then Decisions, Epic and Notes, each its own panel.

- **Decisions:** headed `DECISIONS` with `<n> open · <m> answered`.
  - **Each decision:** an icon (open = amber question mark, answered = grey check), the code in bold, then the
    question.
  - **Under it, one small line:** `Open: waiting on you` (amber) for an open decision, or
    `You: <answer>` (grey) for an answered one.
  - **Fold:** three show; `<n> more answered` opens the rest.
- **Epic:** headed `EPIC` with the epic key. It shows the epic title (link to the epic page) and its goal in
  12.5 px muted text.
- **Notes:** headed `NOTES` with a count. It lists the design and plan doc links of the task and of its epic:
  the role word in bold, the title under it, opened the way doc links open today.

**Details** (loopboard#55, design A3; it was a sheet behind a `…` button in the top bar until then): a panel on
the page, its key facts shown (Priority, Links, Updated) and `All details: description, done when, type, evidence`
opening the rest in place: the description, Done when, One check at the end, Status, Type, Change type, Priority,
Owner, Waiting on, Project, Labels, Refs, Format, Evidence (with the evidence form), Links, Created, Updated, the epic's
next step, the flags and Needs your input. Move, Cancel task and Confirm done are in the actions panel.

The epic page has the same Details panel (loopboard#55, second part), first beside the page when wide and after
the activity, before Decisions and Notes, when narrow. Its key facts are Waiting on and Owner: the stage is the
brief's header and the progress its bar and the Tasks heading, so neither is said again. `All details: stage,
change type, format, links` opens the seven-stage track, Change type (editable), Format, Owner, Waiting on,
Project and Links in place. Its top bar has no `…`.

### The actions panel (loopboard#55, design A3)

One panel under the brief holds every action for the task's agent and its status. Owner's pick, 18 Dec 2026: "A3:
main action, a second one, and More" (after "A, but too much button").

- **The row:** a filled main action, a second one, and `More`, on one line at every width:
  - agent at work: `Nudge`, `Ask to validate`, `More`;
  - a PR waiting on his review: `Merge`, `Send back`, `More`; the panel heads the review's question
    (`Waiting on you · Merge PR <pr>?`), so no question card asks it again and the PR row has no buttons;
  - waiting for his Confirm done: `Confirm done`, `Nudge`, `More`; the panel is the Confirm card (`Waiting on you`);
  - a task no agent works on: `Move ▾`, `Nudge` (disabled), `More`.
- **More** opens the rest in place under the row, in this order: the review's `Close`, `Nudge`, `Ask to validate`,
  the status actions (`Confirm done`, `Move ▾`), and `Cancel task` apart at the right end. `Less` folds it.
- **Disabled, with why:** an action he cannot use stays, disabled, and its reason shows under the row in plain words
  (each reason once): no agent named, no card yet, the agent works in Paperclip, the nudge switched off, a session
  that may not send. No reason or hint names a record id.
- **The nudge's note:** `Nudge` opens the note in place; Send back (when no PR waits) and Ask for revision are this
  note. With the nudge switched off, Send back and Ask for revision keep their own buttons under More.
- **Ask to validate** sends at one tap; while one is queued the button waits, with `Asked to validate. Waiting for
  <agent> to pick it up.`
- **Cancel task** asks once more, then tells the agent (when its runner takes a cancel and none is on its way) and
  sets the status. If telling fails nothing changes; if the status fails after the agent was told, the panel says so
  and a second press only sets the status.

### Narrow layout (container under 840 px, and the Needs you split panel)

One column, in this order:

1. title;
2. the brief;
3. the question card (a decision asked in words) and the actions panel. On the phone the question
   card leaves out its how-to-answer hint (`Pick one, then Send answer…`) and its reply-code line, so the actions
   under it fit the first screen; the code stays in the card's header (`Waiting on you · <code> · <time>`). Owner's
   pick, 15 Dec 2026: "drop the hint and reply-code line on the phone". Wide pages keep both;
4. pull requests;
5. Details;
6. `DECISIONS · EPIC · NOTES` as three one-tap rows (icon, word, short value, chevron), each opening its full
   panel as a sheet;
7. activity: the latest 4 rows with `All <n> updates`.

**Why this order:** the brief answers "what is going on" before anything asks the owner to act, and the
action comes straight after it. The PRs are the next thing he checks. The links and the history are what he
looks up last.

At 390 × 844 the brief, the Next row and the question card or nudge box must end above 844 px. The mockups
end at:
- question card at 653 px, then nudge panel at 779 px (question open);
- nudge panel at 567 px (agent working, no question);
- nudge panel at 531 px (all merged).

### The three states the owner meets

**a. A question waits on him**
- Stage `In progress`.
- Next: an amber `You` pill and `answer <code> below`.
- The question card is open, with the one-line nudge box under it.
- The heartbeat reads `Not working` when the agent stopped to wait for him.

**b. No question, the agent is working**
- Next: a grey pill with the agent's name and what it does now.
- The large nudge box sits where the question was.
- The heartbeat reads `Working`, with the note `<agent> · beat 2 min ago · "<beat note>"` under the bar.

**c. All work merged, waiting for the release, no agent working**
- Stage `Review · waits for release`.
- Next: a grey `Waits for the release` pill, with the small line `Asked once in Needs you, for all merged work`
  under it. It is not amber, and there is no answer box on the task. The release is asked once, in the Needs
  you roll-up row (`<n> merged, waiting for the release`).
- The PR tags read `Merged, not live`.
- The nudge hint says that no agent is working and that a nudge reopens the agent's record.

### Pinned copy and colours

**PR tags** (first match wins):

| Tag | When |
| --- | --- |
| `Live` (green) | merged and live |
| `Merged, not live` (purple) | merged, not live |
| `Draft` (grey) | a draft (the connector maps a draft PR to category `in_progress`) |
| `Your review` (amber) | open and waiting on a `human:` |
| `Checks` (blue) | open and waiting on `source:CI` |
| `Agent fixing` (blue) | open and waiting on an `agent:` |

Closed unmerged PRs are not listed.

**The PR bar** is 8 px high, with one segment per listed or folded PR in that tag's colour, and a count on the
right:
- `<live> of <n> PRs live` while any PR is open;
- `<n> of <n> merged · <live> live` once all are merged;
- no bar when the task has no PRs.

**Stage words** come from the task's derived status: `todo` → `Todo`; `in_progress`/`blocked` →
`In progress`; `waiting` → `Waiting`; `review` → `Review`, or `Review · waits for release` with the `merged_not_live` flag;
`done` → `Done`.

**Next** (first match wins):

| Next shows | When |
| --- | --- |
| amber `You` + `answer <code> below` | the task has an open question (`ask` with a reply code) |
| amber `You` + the ask's question | another `human:` ask |
| grey `Waits for the release` | the task's only open work is merged, not live |
| grey agent name + the newest running link's `next_step` (or `is working on it`); with no running link, whether it has started ([design-waiting-label.md](design-waiting-label.md), Next) | `waiting_on` is an `agent:` |
| grey `Waiting on <source>` | `waiting_on` is a `source:` |
| `Nobody` | none of the above |

**What** is the task's goal. When the task has no goal, the description is used, but not when it is a
`Created from …` or `Migrated from …` stub; failing both, the muted `No goal yet`.

**Now** is the agent's own words when it has any, else the derived reason. Exactly: the `next_step` of the
newest open link from `orca` or `kanban`, when one has text; else the task's derived `reason` (for example
`In progress: a linked item is running`).

**Now and Next follow the marker** (GitHub issue #28, owner's pick 15 Dec 2026): while Next names the agent (the
task waits on an `agent:`), an idle or quiet heartbeat words both lines instead, so the page never says the agent
is working while the marker says it is not:

| Marker | Now | Next (after the agent's name) |
| --- | --- | --- |
| `Not working`, idle at its prompt | `<agent> is idle, waiting for its next instruction` | `is idle until its next instruction` |
| `Quiet <age>` | `<agent> has been silent for <age>` | `may be stuck: no beat for <age>` |
| `Quiet no beat` | `<agent> has sent no beat yet` | `may be stuck: no beat yet` |

`Working`, a stopped run, and a task with no beat read as above. A question for the owner, the release and a
source wait keep their own words: the marker never overrides "waits on you".

**Last** is `<time> · <text>`, from the newest row that says where the work stands (the task read's `last`, see
`docs/api.md`) and the same wording the activity uses. When that row only says the work opened or stalled, or there
is none, Last says so plainly, muted and with no time in front (the owner, 15 Dec 2026, issue #29: "Progress only:
say plainly when nothing moved"):
- `No progress since it opened, 3 days ago` (the newest such row is an item opened);
- `Stalled since 20 Nov` (`Stalled since 16:00` the same day; the newest such row is marked stalled);
- `No progress since it was created, 2 days ago` (no such row at all; `No progress yet` without a creation time).

**Colours:** amber only for waiting on you; green for live and `Working`; red for `Quiet`; grey for
`Not working`; purple for merged, not live; blue for checks and agent work.

### The heartbeat marker

A small dot plus a word, at the right end of the brief's header line, at the top right of a board card, and
at the right of a Needs you row's task strip. It mirrors the Hermes Kanban heartbeat, where a running worker
beats at least hourly and a running card with no beat for over an hour counts as stale.

| Marker | Word | When |
| --- | --- | --- |
| green filled dot with a soft ring | `Working` | an agent run on the task is active, and its newest beat is under 1 hour old |
| red ringed dot | `Quiet <age>` | an agent run is active, but its newest beat is over 1 hour old (or it has none) |
| grey ring | `Not working` | an agent is linked to the task, but no run of it is active (an Orca worker idle at its prompt, waiting for input, is not active) |
| none | | no agent was ever linked (issue-only or human-only tasks) |

- **Under the PR bar,** a small note says when the agent last beat: `<agent> · beat 2 min ago · "<note>"`, or
  `<agent> stopped · last beat <time>`. A worker idle at its prompt says `<agent> idle · last beat <time>` instead
  (GitHub issue #27, owner's pick 15 Dec 2026: "stopped" read as if the run had ended).
- **What counts:** an agent link is a linked item from `kanban` or `orca`. An active run is such a link in
  category `in_progress`.
- **Idle at its prompt (GitHub issue #26, owner's pick 15 Dec 2026):** an Orca worker that ended its turn and
  waits for its coordinator or the owner (`activity: idle`) reads `Not working`, noted `<agent> idle · last beat
  <time>` (#27). Red `Quiet`
  is only for a worker that is gone, or mid-step and silent for over an hour. The connector sends `beat_idle`
  with the beat; Kanban never sends it, so Kanban cards read as before.
- **Paperclip:** its links have no beat source yet, so they never make a task `Working` or `Quiet`.
- **Data:** per item `beat_at` and `beat_note`, sent by the connectors (plan slice 4):
  - The Kanban beat is the card's newest `heartbeat` event; its note only with an opt-in.
  - The Orca beat is a working dispatch whose `worker-show` reports `liveness: live`, stamped at collection
    time, with the dispatch title as its note.
- **One rule in one place:** the threshold is one constant, `BEAT_FRESH_SECONDS = 3600`, kept in the Worker
  and mirrored in the web code with a cross-file test.

### The nudge

- **Sending:** the nudge box sends a runner-queue message of a new kind, `comment`, to the runner that owns the
  task. The text is required, up to the queue's text limit. The routing is `owner_of` as for `revise`.
- **What the runner does:** it delivers the comment as one turn to the agent that owns the task. The agent
  reads it, acts on it or answers, and replies through the runner's reply path. The runner sends the reply
  with its `acted` ack, the same way `validate` replies arrive today.
- **What the log shows:** a sent nudge appears as a `You` row in the activity, then `Delivered <time>`, then
  `<agent> acted <time>` and the reply.
- **When it can't go:** a task no runner can reach (tracked only, or no runner) shows `Nudge` disabled, with the
  queue's existing refusal text as its reason under the actions row.
- **On a Paperclip task** switched on for notes (GitHub issue #72), the box says that sending starts the agent, and a
  `Your note to Paperclip` panel under the actions says what became of the newest one: queued (and why it waits), sent with a link,
  the reply, or not sent and why. On a done or canceled issue `Nudge` is disabled with that reason.
- **A question card he may answer here** (GitHub issue #73) keeps the question card's place and form: the agent's own labels,
  `Send answer`, one line that his answer only tells the agent his choice, and a link to the card. Once sent, `Your answer to
  Paperclip` under the actions says what became of it, like a note. An answer that was not sent stands above the buttons of
  the question it brought back, and in Needs you the closed row says so too.
- **What it replaces:** the nudge replaces the separate Send back and Ask for revision controls. Merge, Send back
  (with the PR) and Close stay, as the actions panel's while a PR waits on the owner; Validate and Cancel task are
  in the same panel (loopboard#55).
- **Switched off:** it ships behind the Worker var `NUDGE_ENABLED`. Until that is `true`, the page keeps the actions
  panel of slice 1 (Send back and Ask for revision included) and the API refuses a `comment` (409 `nudge_off`).

## The board card

Cards on the project Tasks board keep their width and columns. Top to bottom:

1. **Top line:** the key in mono 12 px, a spacer, then a small amber dot with `needs you` only when the task waits on
   the owner (`waits_on_you`), then the heartbeat marker (11 px).
2. **Title:** the summary, 14 px weight 500, two lines at most.
3. **Goal:** the goal in 13 px muted text, up to 3 lines, with the whole goal on hover or long press. This is
   the card goal from #14, kept as it is. A task with no goal shows no goal line.
4. **Three fact rows**, each a 42 px label plus value:
   - `PRs`: a small PR bar and `<live>/<n> live` (`issue only` when there are no PRs but the task has an issue,
     `no PRs` otherwise).
   - `Next`: who (bold; amber `You` when it is the owner) and what, cut after two lines
     (a phone and an iPad have no hover to show the rest).
   - `Last`: age and the newest link's change (`3 h · PR #454 merged`).

Under the board, a one-line legend explains the heartbeat words. In the mockup's column of five cards, each
card is 166 to 204 px tall, and the column is 1000 px.

## The Needs you row

Each row has two parts:

- **Task strip:** a grey strip with the task's PR bar, its short title in bold, `· <live>/<n> live`, and the
  heartbeat marker on the right.
- **Body:** the code, asker and time in amber 12 px, the question in 15 px weight 600, and an `Answer` button
  that opens the answer form inside the row, so several asks are answered one after the other without leaving the
  list (loopboard#58). The strip's title opens the task page. A row that asks him to confirm keeps its `Confirm done`.

The release roll-up row keeps its meaning. Its strip shows purple segments and `<project> release ·
0 of <n> live`, its body reads `Release · oldest merged <date>` over `<n> merged, waiting for the release`,
and its button is `Review`.

## Nothing orphaned: runner progress on every task, and a status page per project

Issue #20. The owner, 14 Dec 2026: "the main idea of i building loopboard is to track all my project's since the
works are scattered across many apps" ... "leaving many left idea or progress that out of my watch, being
orphan so many times."

His example was a content plan run from an Orca item. It is on the board, linked to its Orca item and its GitHub
issue, but it cannot be followed from Loopboard:
- it has no epic, so it sits in the last "No epic" lane of the project's Tasks board;
- it has no goal;
- its activity is six `waiting_on` flips, while the runner's own progress (a post queued, a post scheduled, a
  piece handed to a maker) stays on the Orca item.

On the owner's board on 14 Dec, 52 of 326 open tasks had no epic, and 29 had runner progress Loopboard does not
read (27 through an Orca item, 2 through a Kanban card).

A screen for each project must answer, in a few seconds: what is moving, what waits on the owner, and what he has
forgotten. Part A puts the runner's progress on the task. Part B is that screen, the project's status page. It
went through three rounds on 14 Dec 2026:
- round 1, a flat open-work list of every task with filter chips, was rejected ("i dont like the open work list
  concept. please re-design again");
- round 2 offered three concepts, and he picked the status page ("2, but need to redesign");
- round 3 redrew it three ways, and he picked a short update, then only what needs him, with the forgotten
  label per epic ("Prefer B but add it the forgotten label like A has").

### What the owner sees when it is live

**Part A, runner progress on the task.** On a task linked to an Orca item or a Kanban card:
- the brief's `Last` row reads the runner's newest line, `<time> · <who>: <text>` (for example
  `20:19 · Bot: Reel scheduled for Thu 20:00. The posting check passed.`);
- the activity shows each progress line as its own row, tagged with the runner's name;
- `waiting_on` flips and other runner status changes fold behind one `Show sync changes (<n> hidden)` line at
  the foot of the activity panel. Pull request and issue changes (opened, merged, live) stay in the log.
- a text change at the source (an issue's or card's text, and the goal, description or done-when change it
  makes on the task) folds there too, and `Last` skips sync changes even while they show (the owner, 15 Dec 2026,
  issue #24). A person's own edit of the task's text still shows.
- filing clean-up folds too: a change type the work-type pass sets or re-sets, and a task change whose values are
  the same before and after (the owner, 15 Dec 2026, issue #25). A change type a person sets, waiting-on changes,
  "Marked stalled" and label rows still show.
- `Last` shows only rows that say where the work stands (issue #29): progress lines, nudges and replies, questions
  and answers, items opened, closed, merged or released, status changes, stalled and no longer stalled. Every other
  row stays in the activity. A row that only moves a linked item's activity time folds with the sync changes.

**Part B, the status page.** A project link opens the project's `Status` page:
- a headline: `6 moving, 1 waits on you, 16 forgotten · 8 in Catalog`;
- **Needs you:** what waits on the owner (amber, with its button), then work that claims to be in progress
  with nothing running (red ring);
- **Update:** up to five plain sentences of what moved this week, newest first, each linking its task;
- **Forgotten:** one row per epic that holds forgotten work, with a red `N forgotten` label and the date of
  its oldest, most first. A tap opens that epic's forgotten tasks in place;
- one muted line: `7 not started · 7 parked epics · Board`.

Mockups: `loopboard-status-page-final-390.png`, `-1133.png` and their dark versions.

### Part A: what the runners record, and what Loopboard reads

| Runner record | Read today | Read with this slice |
| --- | --- | --- |
| Orca item: the bot's comments (its own progress words, markdown) | no | the first sentence, after the plain-line rule |
| Orca item: the owner's comments (his answers) | no | no (answers with a decision code already reach the decision log) |
| Orca item: status changes | as the item's status | unchanged (these are the `waiting_on` flips) |
| Orca worker: its report (`subject`, `body`) | no | the subject only, after the plain-line rule |
| Kanban card: comments (author, body) | no | the first sentence, after the plain-line rule |
| Kanban card: the summary of a `completed` or `review_requested` event (the card's result) | no | yes, after the plain-line rule |
| Kanban card: the reason of a `blocked` event | only its `kind` | the reason, after the plain-line rule |
| Kanban card: heartbeat notes | no | no (slice 4, the heartbeat) |
| Kanban card: the `result` column | no | no (it is empty on most cards; the `completed` summary carries the result) |

This reverses one rule of `docs/design-source-text.md`, which kept Orca comments, worker reports and Kanban
comments and summaries unread.

**Ingest field.** An item may carry `progress`: at most 5 entries, newest first, each
`{ref, at, by, kind, text}`:
- `ref`: the source's own id for the line (an Orca event id, `report:<dispatch>`, `comment:<id>` or
  `event:<id>` for Kanban), 1 to 80 characters;
- `at`: when it was written; `by`: who wrote it (the Orca bot's name, the Kanban comment's author or the card's
  assignee), 1 to 64 characters;
- `kind`: `comment`, `report`, `result` or `blocked`;
- `text`: 1 to 300 characters of plain text. The connectors send at most 141 (the plain-line rule below); the
  Worker's limit leaves room.

**Plain lines.** The owner's pick (14 Dec 2026): "Agents write one plain sentence first; a rule cleans the rest".
- **The contract for runners:** every progress comment, report subject, card result or block reason starts
  with one plain sentence for the owner. It has at most 140 characters, and no ids, hashes, links or UTC times.
  For example, "Sunday's Reel is ready and needs your OK by Sunday 19:00." The instruction lives in each runner's
  own setup, outside this repo. The page shows that sentence as written.
- **The rule, applied by the connectors to every line:**
  1. take the first paragraph, drop markdown emphasis, heading and quote marks, and join its lines;
  2. remove links (with the brackets around them), ` as <hash>`, ` at <hash>` and any bare hex hash of 7 or more
     characters with a digit, tokens like `ctx_<hex>`, and times marked `UTC`;
  3. keep the first sentence (up to `. `, `! ` or `? `);
  4. cut it to 140 characters at a word boundary, adding `…`.

  A line that follows the contract passes through unchanged. One that does not comes out shorter, not plainer:
  "Merged #236 as b4866d8 (admin override), live 10:35 UTC; smoke:prod PASSED." becomes "Merged #236 (admin
  override), live; smoke:prod PASSED." That is why the contract matters.
- A model rewrite (the Worker's Workers AI pass) is not used. It can come later if lines still read badly after
  the runners follow the contract.

A 100-item ingest with 5 lines each is about 175 KB. An older Worker refuses the unknown `progress` key (422,
the whole request), so each connector sends it only with `send_progress = true` (off by default), switched on
once the Worker that takes it is live, as `send_body` and `send_beat` are.

**Storage.** Migration `0015_progress.sql` (expand-only): a new table `progress` (`item_id`, `ref`, `at`, `by`,
`kind`, `text`, `created_at`), unique on `(item_id, ref)`. Ingest adds one `insert or ignore` statement to its
existing batch when any item carries lines, so a line is stored once however often a sync re-sends it, the
ingest call budget stays as it is, and old code ignores the table. No event row is written per line; the line is
the record. Text is shown through the Worker's existing secret redaction.

**How the connectors read.**
- **Orca:** one more allowed command, `bot item show <n> --json [--after <event id>]`, for open items only. The
  connector keeps each item's newest seen event id and `lastActivityAt` in its state file and reads an item
  again only when its `lastActivityAt` moved, so a quiet sync reads nothing new. Worker report subjects are
  already in the item list's dispatch links: no extra read.
- **Kanban:** the read-only events pass already in place also selects `task_comments` and the `summary` and
  `reason` of `completed`, `review_requested` and `blocked` events, for the listed cards, in the same pass.

**How fast a line reaches the task.** The tracker-and-queue design has runners report progress as it happens,
with the timed syncs as the safety net. The delay below runs from "the runner records the line" to "the task
shows it after a page load". Interval and run times were measured from the owner's sync jobs on 14 Dec 2026.

| Transport | Orca comment or report | Kanban result or block reason | Build |
| --- | --- | --- | --- |
| a) Timed syncs as today (Orca every 5 min, Kanban every 15 min plus a ~6 min run) | 1 to 7 min, ~4 on average | up to ~27 min, ~11 on average | none beyond 2A |
| c) Timed syncs, with the Kanban leg on its own 5-minute job like Orca | 1 to 7 min | 1 to 7 min | one cron entry on the owner's host |
| b) Push on the event, timed syncs kept as the backup | ~5 to 10 s | ~5 to 10 s (comments still by sync) | slice 2C |

What push needs on each runner:
- **Orca:** Orca has no outbound event for an item comment (its plugin hooks cover terminals, workspaces,
  editors and agent prompts and tools only). The bot that writes the comment runs on Hermes, so a
  `post_tool_call` hook in that bot's Hermes profile matches the item comment or status call and runs a
  one-item sync.
- **Kanban:** Hermes Kanban fires `kanban_task_completed` (with the summary) and `kanban_task_blocked` (with the
  reason) after each commit. A Hermes plugin subscribed to them runs a one-card sync. Comments fire no hook, so
  they stay on the timed sync.
- **Loopboard:** nothing new. The one-record sync posts the same payload to `/api/ingest` with the runner's
  existing ingest token. That path already has its Access bypass, so there is no new route, token scope or
  Access path. Ingest is idempotent (lines are `insert or ignore`, older item states are skipped), so a push
  racing the timed sync is harmless.
- **Owner's host:** the plugin needs a gateway restart, and the hook needs a restart of the bot's session.
  Both need the owner's OK.
- **Web:** the task page and the status page refetch when their tab regains focus, so a pushed line shows
  without a manual reload.

The plan's pick is c in 2A and b as follow-up slice 2C. Push is the bigger build (two runner-side hooks, a
plugin, two restarts), and c alone brings Kanban from up to ~27 minutes down to the same 1 to 7 minutes as
Orca.

**On the task page** (slice 1's page):
- the activity read adds the task's progress lines (one query, task page only) as rows of type `progress`;
- the default activity hides sync changes: a `task.updated` whose only change is `waiting_on`, and an
  `item.updated` of an `orca` or `kanban` item whose only changes are its status, waiter, block reason, next
  step, title or activity time. `?changes=all` shows them, and the response counts them (`sync_hidden`);
- `Last` keeps its rule (the newest activity row), which now is the newest progress line when there is one.
  Issue #29 later narrowed it to rows that say where the work stands (§ The brief, Last).
- Issue #24 added text changes at the source to the sync changes (`docs/api.md` § the task read), and
  `changes=all` marks each sync row `sync: true` so `Last` skips them while another row shows.

### Part B: the status page

**Which tasks:** every task of the project whose derived status is `todo`, `in_progress` or `review`, except
the mirror tasks of decisions and tasks of canceled epics. Tasks of Backlog (parked) epics are only counted.

**Last real progress** of a task (as revised by loopboard#68): the newest of
- its newest progress line (part A);
- [the stalled clock](api.md#the-stalled-clock): its live links' activity, its own real work (status changes, answers,
  notes), and its `created_at` only when it has no live link.

The first version left the task's own `last_activity_at` out, because field edits such as the work-type pass moved it.
Since loopboard#64 only real work does, so stalled and forgotten read one clock. A linked task's `created_at` still does
not count: filing an issue nobody touched for weeks into a new task is no progress. That first version is behind the
14 Dec counts below (16 forgotten and 7 not started at 7 days); counting `created_at` for every task gives 9 and 14 on the same day, because seven tasks were filed on 13 Dec from issues idle since
October and November.

**Groups** (first match wins; `FORGET_DAYS = 7`, one constant in the Worker, mirrored in the web code with a
cross-file test):

| Group | Rule |
| --- | --- |
| Waits on you | `waits_on_you` (the existing rule: a question is open for the owner) |
| Waits for the release | its only open work is merged, not live; never forgotten |
| Forgotten | last real progress older than `FORGET_DAYS`, and somebody had started on it (loopboard#68) |
| Moving | `in_progress` or `review` |
| Not started | an issue nobody has started, however old (loopboard#64), and the rest (`todo`, filed or touched in the last 7 days) |

**Claims in progress, nothing running:** a forgotten task whose derived status is `in_progress` and that has no
`orca` or `kanban` link in progress. It stays in its epic's forgotten count and is also listed in Needs you,
because only the owner can say whether it is still wanted.

**The page:**
- **Headline:** `<n> moving, <n> waits on you, <n> forgotten`, then `· <n> in <epic>` for the epic with the most
  forgotten tasks. When a group is empty, its words are left out; with all three empty it reads `Nothing waits
  and nothing is forgotten`.
- **Needs you**, one panel per item:
  - each task that waits on you, oldest first: the ask's question (or the Next rule's text), the key and how
    long it has waited, and a button. `Review` opens a PR; `Answer` opens the task at its question. Amber
    border; the only amber on the page;
  - then up to 3 tasks that claim to be in progress with nothing running, oldest first: `<summary>. Marked in
    progress on <date>; nothing has run since.`, the key and epic, and an `Open` button. Red ring, no amber;
  - nothing to show: the panel reads `Nothing needs you`.
- **Update** (`<Weekday d Mon> · what moved this week`). The lines are chosen as follows:
  - moving tasks with a progress line or a link change in the last 7 days, newest first, at most 5, one line
    per task;
  - the line is the task's newest progress line as stored (the runner's first sentence, or the rule's output);
  - when the task has no progress line in those 7 days, the line is `<task summary>: <link change>`, using the
    Next rule's link words (`PR #228 merged`, `PR #226 open`);
  - each line ends with the task key, `#188`, as a link;
  - a sixth and later moving task show as `<n> more moved`;
  - no line from a forgotten or not-started task.
- **Forgotten** (`FORGOTTEN · NOTHING MOVED FOR 7+ DAYS`): one row per epic with forgotten tasks. Tasks with
  no epic sit under `No epic`. Each row shows the epic title, `oldest <date>`, and the red ringed `N
  forgotten` label. Rows are sorted by count, then oldest first. A tap expands the epic's forgotten tasks in
  place, each with its summary and last-move date. No group: `Nothing is forgotten`.
- **The rest:** one line of links:
  - `<n> not started`, which expands in place;
  - `<n> waiting for the release`, only when nonzero;
  - `<n> parked epics`, which opens the Epics board at Backlog;
  - `Board`.

**Where it lives:** the project link in the sidebar and in the phone's Projects sheet opens `Status`
(`#/status?project=<KEY>`). `Board` on the page leads to today's project Epics board, and the Tasks board stays
as it is. Stalled stays.

**Read:** `GET /api/projects/{key}/status` returns:
- `forget_days` and `headline` (`{moving, waits_on_you, forgotten, top_epic}`);
- `needs` (`{key, kind: "you"|"nothing_running", text, at, button}`);
- `update` (`{key, text, at, by}`) and `more_moved`;
- `forgotten` (`{epic: {key, title} | null, count, oldest_at, tasks: [{key, summary, last_at}]}`);
- `not_started` (`{key, summary}`), `release` (count) and `parked_epics` (count).

It loads the project's open tasks with their links once, plus one select of the epics' titles and one select of
each task's newest progress line. No migration: every field comes from tasks, items, epics and part A's
`progress` table, and the threshold is a constant.

### Split and order

Part A ships first. It carries the data the status page needs, and the task page shows it on its own. Part B
ships second: one read route and one screen. With part A live it shows runner lines on day one; without them,
its update lines fall back to the link changes.

## What ships when

The plan ships F in five slices that each stand alone:

1. **The task page on today's data** (front end only, no migration).
2. **Nothing orphaned:** **2A** runner progress on every task, then **2B** the project status page
   (§ Nothing orphaned). A follow-up, **2C**, pushes progress on the event instead of waiting for the sync.
3. **The nudge.**
4. **The heartbeat.**
5. **Board cards and Needs you rows.**

**What the page shows before each slice lands, so nothing on it is made up:**

- **Progress before slice 2A:** `Last` is the newest activity row as it is today, and the activity shows the
  sync changes, as now.
- **Heartbeat before slice 4:** the marker shows only what the links already say.
  - `Running` (green dot, no age rule) with the note `<agent> · last activity <age>`, when an agent link is in
    progress.
  - `Not running` (grey ring) when agent links exist but none is in progress.
  - Nothing when there is no agent link.
  - There is no `Quiet` state until beats exist.
- **Nudge before slice 3:** the nudge slot holds the runner-queue actions that exist today (`RunnerQueue`),
  restyled into the same panel. It is not a nudge box.
- **The "Now" sentence:** the rule above uses only existing fields (`next_step`, `reason`), so it ships in
  slice 1 as is.

## Decisions

The owner's answers (14 Dec 2026):

- **Font:** DM Sans, as in the mockups (§ Type).
- **Goal on board cards:** the up-to-3-line goal from #14 stays, above the facts (§ The board card).
- **A nudge when no agent is working:** it is sent, and the runner reopens the agent's record (§ The nudge,
  state c).
- **Slice order:** the heartbeat ships before board cards, so the cards show the real marker on day one.
- **Nothing orphaned moves up:** runner progress (#20) ships right after the task page, ahead of the nudge, the
  heartbeat and the board cards.
- **The open-work list is rejected** (14 Dec). Part B is the status page, version B with the forgotten label
  per epic ("Prefer B but add it the forgotten label like A has").
- **Plain lines:** "Agents write one plain sentence first; a rule cleans the rest" (§ Part A, Plain lines).
- **Progress travels by the timed syncs,** with the Kanban leg on its own 5-minute job (1 to 7 minutes for
  Orca and Kanban). Push on the event is follow-up slice 2C.
- **Activity order:** oldest first, as F has it. The newest line also sits in the brief's `Last` row.

**Open, with a pick:**
- **The Kanban beat note.** The plan reads the heartbeat's short note under the same `send_beat` opt-in, cut to
  120 characters. The other option is to send the beat time only; that changes one place (plan slice 4,
  Task 4.3).
- **Where the status page lives** (§ Part B). Pick: the project link opens it, with nothing removed (the Tasks
  board keeps its `No epic` lane; Stalled stays). The other option is to also drop the `No epic` lane, now that
  the page shows that work.
- **How long until work counts as forgotten.** Pick: 7 days, one constant. one of the owner's projects on 14 Dec (30 open tasks):
  21 forgotten at 3 days (two moving tasks from 11 Dec drop out of the update), 16 at 7 days, 15 at 14 days.

## Later (named, not planned)

- **Runner-written lines through a runner route:** slice 2C pushes through the connectors' one-record sync. A
  runner write route (runner tokens, a new event kind) would let any runner write a line with no connector.
- **The owner's own comments on an Orca item** as `You` rows in the activity.
- **Orca items with no project:** an item with no PR, GitHub link or worker stays Unfiled by the owner's ruling,
  so no project's status page holds it. It shows in Unfiled only.
- **The epic page:** in F's look, with the same Next rule (#10).
