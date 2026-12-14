# Task page F: a tracker page that explains itself

GitHub issues #17, #18 and #19. After three mockup rounds the owner picked one design, called F here, for the
task page, the board card and the Needs you row. This document is the spec the build follows. Its plan is
`docs/plans/2026-12-14-task-page-f.md`.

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
   - **Rows:** each row is a time column, then a name tag or icon, then the text.
   - **A sent nudge** shows `Delivered <time>` and `<agent> acted <time>` under its text, and the agent's
     reply as its own row when there is one.
   - **An open question** shows as a system row: `<agent> asked <code> (answer box above)`.

**Right sidebar:** only Decisions, Epic and Notes, each its own panel.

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

Anything else on the page today moves behind the `…` menu in the top bar, as one panel, `Details`:

- Status, Type, Change type, Priority, Owner, Waiting on, Project, Labels, Refs, Format, Evidence (with the
  evidence form), Created and Updated.
- Move, Cancel task and Confirm done.

### Narrow layout (container under 840 px, and the Needs you split panel)

One column, in this order:

1. title;
2. the brief;
3. the question card and nudge box (or the larger nudge box when no question is open);
4. pull requests;
5. `DECISIONS · EPIC · NOTES` as three one-tap rows (icon, word, short value, chevron), each opening its full
   panel as a sheet;
6. activity: the latest 4 rows with `All <n> updates`.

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
`In progress`; `review` → `Review`, or `Review · waits for release` with the `merged_not_live` flag;
`done` → `Done`.

**Next** (first match wins):

| Next shows | When |
| --- | --- |
| amber `You` + `answer <code> below` | the task has an open question (`ask` with a reply code) |
| amber `You` + the ask's question | another `human:` ask |
| grey `Waits for the release` | the task's only open work is merged, not live |
| grey agent name + the newest running link's `next_step` (or `is working on it`) | `waiting_on` is an `agent:` |
| grey `Waiting on <source>` | `waiting_on` is a `source:` |
| `Nobody` | none of the above |

**What** is the task's goal. When the task has no goal, the description is used, but not when it is a
`Created from …` or `Migrated from …` stub; failing both, the muted `No goal yet`.

**Now** is the agent's own words when it has any, else the derived reason. Exactly: the `next_step` of the
newest open link from `orca` or `kanban`, when one has text; else the task's derived `reason` (for example
`In progress: a linked item is running`).

**Last** is `<time> · <text>`, from the newest activity row and the same wording the activity uses.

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
| grey ring | `Not working` | an agent is linked to the task, but no run of it is active |
| none | | no agent was ever linked (issue-only or human-only tasks) |

- **Under the PR bar,** a small note says when the agent last beat: `<agent> · beat 2 min ago · "<note>"`, or
  `<agent> stopped · last beat <time>`.
- **What counts:** an agent link is a linked item from `kanban` or `orca`. An active run is such a link in
  category `in_progress`.
- **Paperclip:** its links have no beat source yet, so they never make a task `Working` or `Quiet`.
- **Data:** per item `beat_at` and `beat_note`, sent by the connectors (plan slice 3):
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
- **When it can't go:** a task no runner can reach (tracked only, or no runner) shows a disabled box, with the
  queue's existing refusal text in place of the hint.
- **What it replaces:** the nudge replaces the separate Send back and Ask for revision controls. Merge and
  Close stay, as actions on a PR row that waits on the owner. Validate and Cancel move into the `…` menu.

## The board card

Cards on the project Tasks board keep their width and columns. Top to bottom:

1. **Top line:** the key in mono 12 px, a spacer, then a small amber dot only when the task waits on the owner
   (`waits_on_you`), then the heartbeat marker (11 px).
2. **Title:** the summary, 14 px weight 500, two lines at most.
3. **Goal:** the goal in 13 px muted text, up to 3 lines, with the whole goal on hover or long press. This is
   the card goal from #14, kept as it is. A task with no goal shows no goal line.
4. **Three fact rows**, each a 42 px label plus value:
   - `PRs`: a small PR bar and `<live>/<n> live` (`issue only` when there are no PRs but the task has an issue,
     `no PRs` otherwise).
   - `Next`: who (bold; amber `You` when it is the owner) and what, cut to one line.
   - `Last`: age and the newest link's change (`3 h · PR #454 merged`).

Under the board, a one-line legend explains the heartbeat words. In the mockup's column of five cards, each
card is 166 to 204 px tall, and the column is 1000 px.

## The Needs you row

Each row has two parts:

- **Task strip:** a grey strip with the task's PR bar, its short title in bold, `· <live>/<n> live`, and the
  heartbeat marker on the right.
- **Body:** the code, asker and time in amber 12 px, the question in 15 px weight 600, and an `Answer` button
  that opens the task at its question.

The release roll-up row keeps its meaning. Its strip shows purple segments and `<project> release ·
0 of <n> live`, its body reads `Release · oldest merged <date>` over `<n> merged, waiting for the release`,
and its button is `Review`.

## What ships when

The plan ships F in four slices that each stand alone:

1. **The task page on today's data** (front end only, no migration).
2. **The nudge.**
3. **The heartbeat.**
4. **Board cards and Needs you rows.**

**What the page shows before each slice lands, so nothing on it is made up:**

- **Heartbeat before slice 3:** the marker shows only what the links already say.
  - `Running` (green dot, no age rule) with the note `<agent> · last activity <age>`, when an agent link is in
    progress.
  - `Not running` (grey ring) when agent links exist but none is in progress.
  - Nothing when there is no agent link.
  - There is no `Quiet` state until beats exist.
- **Nudge before slice 2:** the nudge slot holds the runner-queue actions that exist today (`RunnerQueue`),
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

**Open, with a pick:** the Kanban beat note. The plan reads the heartbeat's short note under the same
`send_beat` opt-in, cut to 120 characters. The other option is to send the beat time only; that changes one
place (plan slice 3, Task 3.3).

## Later (named, not planned)

- **Agent-written lines in the log:** progress lines the agent writes on its own, not as a reply to a nudge.
  This needs a runner write route that does not exist.
- **Orca item comments in the activity:** the Orca connector reads no comments by design
  (`docs/design-source-text.md`).
- **The epic page:** in F's look, with the same Next rule (#10).
