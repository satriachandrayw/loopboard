# Runner queue

Status: done, 18 Dec 2026: the queue (944c9dc), review actions (90cec08), validate (f2afc9b), the nudge (9238ff1)
and the note on a task waiting for Confirm done (a8655a8, 0ffc87f). The runner side is outside this repo.
Notes to Paperclip (GitHub issue #72): built 24 Dec 2026, shipped switched off; their delivery script is in this repo.
Answers to question cards (GitHub issue #73): built 24 Dec 2026, shipped switched off.
Ask to validate in Paperclip, and more than one company (GitHub issue #111): built 30 Dec 2026; nothing goes to a new company until its config says so.

Loopboard tracks work that agents do. Two kinds of agent host start that work: the Hermes runner (Kanban cards,
asks raised in its sessions) and the Orca runner (bot items and their workers). Paperclip runs its own agent
plane and is only tracked. This design adds the way back: when the owner answers, sends work back, asks for a
revision or cancels, Loopboard queues one message for the runner that owns the task.

## Rules

- **Loopboard only queues.** It never starts a run and never writes into a runner's own system. A send-back is
  a message; the runner reopens its own record (Kanban card, Orca item) when it acts on it.
- **The runner pulls.** Nothing reaches from Loopboard into the machine that runs the agents. Each runner polls
  `GET /api/runners/<runner>/messages` with its own token, which holds exactly one scope, `runner:<runner>`.
- **Two acknowledgements.** `delivered` when the message reached the agent that owns the record (a queued turn
  in its session or chat), `acted` when the runner's own record shows it acted (reopened, revised, canceled).
  Both are idempotent: the first evidence stands. The task page shows `queued`, `delivered at` and `acted on at`.
- **One path for answers.** Decision answers already reach the asking session through the Hermes router, which
  posts `decision.delivered` and `decision.picked_up`/`done` events. An answer queued for Hermes follows those
  events, so the queue shows answers next to send-backs without a second delivery path.
- **Paperclip is tracked only.** A task owned by a Paperclip issue offers no task send-back; it links to its source.
  The exceptions are a note, an Ask to validate and an answer to a question card, each in the projects switched on for it
  (§ Notes to Paperclip, § Ask to validate in Paperclip, § Answers to cards).
- **Reviews need no decision.** A task waiting on the owner with an open PR waiting on his review (the PR's own
  waiter is the owner, the "Your review" tag) offers Merge, Send back (with text) and Close about that PR, whether
  or not an agent asked a question. With several, the origin PR first, then the newest. A PR in checks or back with
  its agent gets none of the three. Merge stays the owner's act and is only queued to the runner that
  owns the work (its open card or item); Loopboard never merges. A PR no open runner record owns, such as a
  Paperclip agent's PR, goes to Hermes, which acts on the PR and relays the message to the Paperclip issue.

## Validate

The owner can ask the agent that owns a task to validate it (`validate`, no text needed, an optional note). The
runner delivers it as one turn asking the agent to check each done-when outcome and the one check at the end (met, not met or can't tell, with
evidence from `main`, the live app and the tests) and reply. The runner sends that reply with its `acted` ack; the
task page shows it under the message. A task no runner owns but with an open PR waiting on the owner validates
through the review's runner (Hermes for a Paperclip PR), since validating only reads. Where its project takes notes, a task of an open
Paperclip issue asks the agent that has the issue instead (§ Ask to validate in Paperclip).

Linked tasks hide Move (their status follows their links), so the owner closes a validated task with
**Confirm done**: a human confirmation makes a linked task `done` whatever its links say from then on
(`tasks.done_over_links_at`, migration 0012).

## Nudge

The owner can send a short note to the agent that owns a task from the task page's nudge box (`comment`, text
required, docs/design-task-page-f.md § The nudge). It replaces the separate Send back and Ask for revision controls
on the task page; Merge, Send back and Close stay on the PR row that waits on the owner. It goes to the task's
runner like `revise` (never to a review's runner), and is sent also when no agent is working: the runner reopens
its own record. The runner delivers it as one turn to that agent and acks `delivered` when the turn is queued, then
`acted` with the agent's reply. The task's activity shows the nudge, `delivered` and `acted` with the reply, one line
each.

It ships switched off behind the Worker var `NUDGE_ENABLED` (409 `nudge_off` until it is `true`), because a runner
that does not know the kind reads it as a send-back. The runner change ships first, then the switch.

### A task waiting for the owner's Confirm done (GitHub issue #36)

An agent's done on a task with no live link waits for the owner to confirm it. The Confirm card says "Press
Confirm done, or tell your agent what is missing", so the same nudge box sits under it: with a runner record the
note takes the nudge path; with none, the bump box's (an agent finds who has the work, or starts it); where no runner
carries a note (a Paperclip agent, an agent no runner takes), the box shows disabled and the card's line says where
to tell the agent instead. The box asks what is missing and never offers Continue. Sending the note moves the task
back to in progress, waiting on its agent, so it leaves Needs you until the agent reports done again; once the
agent's new card links, the card decides, as for every linked task. The Needs you row of such a task links to the
task page. All of it needs both `NUDGE_ENABLED` and `BUMP_AGENTS`; with either off, the page and API are unchanged.

## Notes to Paperclip

GitHub issue #72. A note (`comment`) on a task of a Paperclip issue becomes one comment on that issue. Loopboard
still only queues: the note waits in a third queue, `paperclip`, and our own script
(`loopboard_connectors.paperclip_notes`, [connectors.md](connectors.md#notes-to-paperclip)) posts it, says what
became of it and brings the agent's first comment afterwards back as the reply.

- **Sent once.** Each note has one fixed request id. The script first looks for a comment with that id on the issue,
  then posts with it; Paperclip returns the first comment for a repeated id. So a second delivery, two runs at once,
  a lost answer or a crash before the report all end in one comment.
- **Checked again right before it is sent.** The issue and its agent are read again, and the note is not sent, with
  its reason, when the agent is paused or gone, the issue is done, canceled, paused or no longer on the board, the
  text is written as a review (such a comment can approve work), or it waited over 24 hours. The box is already off
  on a done or canceled issue, since a comment would reopen it.
- **Waiting says why.** While Paperclip is down, refuses the login or did not confirm the post, the note stays queued
  and the task says so. After 24 hours it reads as not sent even if the script is what is down, except a note that
  may be there already.
- **Sending starts the agent.** A person's comment starts a run in Paperclip; the box says so before the send.
- **Nothing comes back in.** Only the owner's own send queues a note. A reply is stored on its message and shown; no
  read from Paperclip writes to the queue.
- **Two switches.** The Worker var `PAPERCLIP_NOTES` names the projects (none by default; `NUDGE_ENABLED` is needed
  too), and the script has its own `enabled`. Its token holds the one scope `runner:paperclip`.

The other two queues are unchanged, and nothing else (Send back, Cancel) is sent to Paperclip but the requests and answers
below.

## Ask to validate in Paperclip

GitHub issue #111. In a project that takes notes, Ask to validate on a task of a Paperclip issue becomes one comment on that issue. It
waits in the same queue as `validate` and is listed only with `kind=validate`, so a script that does not know it never posts it as a note.

- **What the comment says.** Each done-when outcome, numbered, and the one check at the end; the agent answers met, not met or can't tell
  for each, with evidence. It says to change nothing and to start no other work. A task without a done-when asks what the issue itself asks for.
- **The answer is tied to its request.** The comment asks the agent to start with `Validation <number>`, the message's own number. The
  script takes the first comment with that number; without one, the first that gives verdicts and carries no number. A comment that
  answers a request is never taken as the reply to a note.
- **One at a time.** While one waits to go, or was sent less than 24 hours ago and has no answer, a second tap queues nothing (409
  `validate_waits`). The check and the insert are one statement, so two taps at once are one request.
- **What it costs.** One comment wakes one agent, the one that has the issue, once: at most one run. When that agent is running already,
  Paperclip gives it the comment after the run or in the next one. Nobody else is woken, also when the text names an agent. A company that has Paperclip's instant
  replies switched on also spends one short model call on it. What the agent starts by itself is not bounded here; the comment asks it not to.
- **It changes nothing.** Paperclip's comment route changes more than the thread in four cases, read in its source (2026.1221.0), so the script looks right
  before it posts, and sends nothing when one of them holds:

  | The issue | A comment would | The task says |
  | --- | --- | --- |
  | done or canceled | reopen it | `issue_done`, `issue_canceled` |
  | blocked, with no open blocker left | set it to To do | `issue_blocked` |
  | in progress, and its agent's last run is about to be tried again | set it to To do | it waits (`agent_retry`), and goes after that |
  | has an open question that a comment withdraws | withdraw it | `card_waits` |

  A blocked issue that still has an open blocker takes the request. Between the look and the post there is a moment in which the issue can change;
  Paperclip has no way to post on a condition.

## Companies

Each Paperclip company has a table of its own in the script's config (`[[paperclip_notes.company]]`,
[connectors.md](connectors.md#notes-to-paperclip)): its id, its issue prefix, its projects, its keys and its switch. A message goes to the one company whose
prefix is the issue's and whose projects hold the task's, is looked up in that company only, and is sent with that company's keys only. One that
fits no company, or one that is off, is not sent (`switched_off`), and that company is never called. When one company's login is refused, the
others go on. So a project is switched on by configuration alone: the Worker vars name the project, the script's config its company.

A new company takes the table above for notes and answers too (`keep_status`, on unless its table says otherwise). A config with one company and no tables keeps
the rule its notes and answers were built with: a note to a blocked issue goes, and Paperclip then sets it to To do.

## Answers to cards

GitHub issue #73. An agent on a Paperclip issue asks with a card that has its own buttons, and a comment leaves most cards
open. So the owner's answer on the board presses the button on that card. It waits in the same `paperclip` queue as an
`answer` with what to press (`card_answer`), and the same script presses it.

- **Only a card whose answer just records a choice.** The connector decides, by a list of what a harmless card may hold;
  anything else, and anything new, stays link only ([every kind](connectors.md#paperclip-issues-and-approvals)). The form
  says that accepting tells the agent the choice and does nothing else.
- **Pressed once.** Paperclip takes no request id for an answer, so three things carry it: the card is read right before,
  Paperclip itself takes one answer per card and refuses a second, and the script marks the message `held` (`unsure`) before
  it presses. A run that finds his very answer on the card reads by that mark that an earlier run gave it. A press that is
  not clearly taken or refused is never repeated in the same run: the next one reads the card first. One case stays open: if
  a run dies between the mark and the press and he then gives the same answer in Paperclip, it reads Sent. The card has the
  one answer he meant either way.
- **Only the card he read.** Each card carries a fingerprint of all it asks. Changed, withdrawn or answered since: nothing is
  sent, and the task says which. A changed one has no buttons until the sync brings its new text.
- **The question follows the answer.** Queued, it leaves Needs you, and so does its issue when that is assigned to him.
  Sent, it is done. Answered there first, it takes that answer. Not sent, it is open again and says why, above its buttons;
  if the card or its issue is over, it closes.
- **Not mixed with a D-code.** Each has its own route, and neither takes the other's question. A D-code's answer goes to
  Hermes as before.
- **Its own switches.** The Worker var `PAPERCLIP_ANSWERS` (projects, none by default), `answers` in the sync's config and
  `answers` in the script's. A script or Worker that does not know answers never sees one as a note.

`scripts/paperclip-answers-local.py` runs all of it on one machine against a fake Paperclip.

## Who owns a task

The task's origin item decides first; else its newest open link that a runner owns; else nobody.

| link | runner | target |
| --- | --- | --- |
| Kanban card | hermes | `kanban:<card id>` |
| Hermes ask | hermes | `hermes-ask:<reply code>` |
| Orca item, or a worker of it | orca | `orca:<bot>#<n>` |
| Paperclip issue | none (tracked only); a note, an Ask to validate or a card's answer, where switched on: the `paperclip` queue | `paperclip:<issue>` |
| Open PR waiting on the owner (review) | the open record's runner, else hermes | that record, else `github:<owner>/<repo>#<n>` (+ `relay` `paperclip:<issue>`) |

## Data

`runner_messages` (migration 0011, expand-only; 0012 adds the `validate` kind and `reply`; 0016 adds the `comment`
kind; 0030 the `paperclip` runner and a note's link, reply author, waiting and not-sent reason; 0031 `card_answer`): runner, kind (`answer`, `send_back`, `revise`, `cancel`, `merge`, `close`, `validate`, `comment`), task,
decision (answers), target, text, who queued it and when, `delivered_at`/`delivered_evidence`,
`acted_at`/`acted_evidence`. Task events `task.message_queued`, `task.message_delivered` and
`task.message_acted` (and `task.message_not_sent`, a note to Paperclip) record each step in the task's activity.

## Runner side (outside this repo)

The runner's worker pulls its queue every few minutes. For each message it finds the agent that owns the
target: the Kanban card's notify thread, the Orca item's chat, the session that raised the ask. It queues one
turn there carrying the owner's words and what to do with the record, and falls back to the runner's home
thread when that agent cannot take a turn. Then it acks `delivered`. It watches its own record (the card's
status and events, the item's status) and acks `acted` once the record moved after delivery.

A `comment` (the nudge) is one turn to the agent that owns the target: the owner's words, the task key and summary,
and "answer or act on it, then reply with the reply command". The runner acks `delivered` when the turn is queued
and `acted` when the agent replies (the reply goes with the ack as `reply`), or when the agent's record moves after
delivery. A closed card or item is reopened by the runner, as for a send-back. A runner must know this kind before
`NUDGE_ENABLED` is switched on: one that does not would treat it as a send-back.

## Access

Behind Cloudflare Access, `/api/runners/` needs a path-scoped Access app with a `bypass` policy (a copy of the
`/api/ingest` app), so a runner's bearer token reaches the Worker. The token is the gate there; an Access
session holds no runner scope.
