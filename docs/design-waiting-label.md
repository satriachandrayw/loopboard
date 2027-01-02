# Design: a waiting card says what it waits on and when the next check is (GitHub issue #7)

Status: done, 17 Dec 2026: worker (896a6e8), web (3db589d) and connectors (2e7dcbc); GitHub issue #7, closed.

The owner's report: on an in-progress card it was "hard to see whether the card is stalled or actually been
waiting". A card parked on a timer, a readout or a deploy looked the same as a dead one, and the stalled flag
ran from the source's time limit alone, even when a wake-up was booked.

## What the sources know

- **Orca items set to Waiting** carry a wait note (`wait.text`, what will wake the bot) and links to the
  automations that will wake it (`{kind: "automation", ref, active}`). `orca automations list --json` gives each
  automation's due time (`once.by` for a one-time wait, `nextRunAt` for a repeating one) and its event triggers
  (`on[]`, e.g. a pull request's checks finishing). The join is the link's `ref` = the automation's `id`.
- **Hermes Kanban** cards parked as `scheduled` carry `scheduled_until` (epoch seconds) in `hermes kanban list`.
- **Pull requests** waiting on CI carry no time; they are not part of this change.

## Connectors (switch `send_wait`, ships off)

- Orca: one more allowlisted read per run, `automations list --json`. For each Waiting item, the nearest future
  wake among its active automation links (else the newest past one, so an automation that never ran shows as
  overdue), and that automation's event trigger as a short phrase (`checks of #459`, `review of #12`). An
  automation's `prompt` is never read. The item's `next_step` becomes the short form of its wait note
  (since loopboard#133 the whole note, at most 200 characters, `Automation 'X' runs …` read as X: cut at the first
  `;`, as it was, a note that starts with what is finished read as done).
- Kanban: a `scheduled` card sends `scheduled_until` as its wake.
- Each sends `wait: {"until", "event"}` on those items; nothing booked is `wait: {}`.

## Worker

Migration 0020 adds `items.wait_known`, `wait_until`, `wait_event` (expand-only). Ingest stores them in the item
upsert it already makes (no extra D1 call) and writes no event for them; a payload without `wait` clears them.

`waits.task_wait` gives each task view a `wait`: `booked` (a future wake), `due` (past at most 2 h, nothing moved
since), `overdue` (past longer, nothing moved since) or `none`. The stalled rules (`task_stalled`, `epic_stalled`,
`item_stalled`) ask it first: booked or due never stalls, overdue stalls, none keeps the source's clock.

## Web

The board card's waiting line and the task page's Next line read
`Waiting: <what> · next check 23:30 today` (`tomorrow 09:00`, `Mon 09:00`, `13 Jan` past a week; times in WIB like
the rest of the board), `Waiting: <what> · goes on after checks of #459, or Fri 10:00` for an event wait,
`Waiting: <what> · check was due 19:30` once the wake passed, and `Waiting: <what> · nothing scheduled`. The word
is "next check", not "until": for a re-check (is the server back?) the wake is not the end of the wait. While a
check is booked or due, the heartbeat marker gives way to the label instead of reading Not working.

### Next (loopboard#133, 2 Jan 2027)

The owner could not tell from Next whether a task waited or an agent was on it. Now, whoever the task's waiter is:

- **A task that only waits:** the pill `Waiting`, then `next check Mon 09:00, then Hermes picks it up`, and under it
  `Hermes says:` with the whole note (it often starts with what is finished). Now says `Nothing is running`. Past its time it reads `check was due 19:30 today,
  Hermes has not picked it up yet`, and with nothing booked `nothing scheduled, Hermes has it`. A question to the owner
  and a pull request to merge go first; a release keeps its pill, and the wait stands beside it.
- **`is working on it`** only while a link runs. An agent that has the task without a run reads `has it, not started
  yet`, `has it, but nothing runs now`, `has it, but it is blocked`, or `has started it` when its source never shows
  whether an agent runs.
- **An epic's Next** (`next_up.wait`): `DEMO-3 waits, next check Mon 09:00: <goal>`, with its agent's note under it.

## Waiting as a status of its own (loopboard#134, decided by the owner on 2 Jan 2027, D-9571)

In progress mixed work that moves with work that only waits: 122 of 173 tasks waited, 18 had an agent running.

- **In progress:** someone can work on it now. **Waiting:** it was started, nothing runs, and its open agent work waits for
  a date or an event. **Review:** the work is finished and needs a look or a release; merged but not live stays here.
- The rule is `derive.only_waits`, over a task that would read In progress: a link waits (`link_waits`), and so does all
  other open agent work but a worker idle at its prompt. Any run puts it back in In progress. So does a question to the
  owner, on the task or about it: that is his turn, not a wait.
- A wait with nothing booked is Waiting too: its agent said it waits. Its card says `nothing scheduled`, and the source's
  clock still stalls it. An overdue check stays in Waiting, with the red Stalled.
- **Read time only.** `tasks.status` and its check stay as they are, no migration, and nobody can move a task to Waiting.
- **Epics have no Waiting column:** a waiting task counts as in progress there. Next takes a running task first, then the
  waiting one that goes on first.
- **Where:** a column between In progress and Review on the tasks board (a tab or a group on the phone), a group on the epic
  page, and on the project status page a list with until when, and a count in its first line. There, a task whose check is
  booked or just due is never Forgotten, however long ago it moved.
- `derive.OPEN_STATUSES` and `OPEN_TASK` in `web/src/format.ts` are the one list of open statuses.
  `worker/tests/test_waiting_status.py` compares the old and the new rule on a board with every mix, and fails on a new
  list of open statuses without Waiting.

## Release

Worker and web first (one push; the migration applies before the code ships), then the connector commit, then
`send_wait = true` in the Orca and Kanban configs once the Worker that accepts `wait` is live.
