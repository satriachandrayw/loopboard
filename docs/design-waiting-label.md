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
  (parenthetical parts dropped, cut at the first `;`, `Automation 'X' runs …` read as X, through `plain_line`, at
  most 90 characters).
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
the rest of the board), `Waiting: <what> · wakes on checks of #459, latest Fri 10:00` for an event wait,
`Waiting: <what> · check was due 19:30` once the wake passed, and `Waiting: <what> · nothing scheduled`. The word
is "next check", not "until": for a re-check (is the server back?) the wake is not the end of the wait. While a
check is booked or due, the heartbeat marker gives way to the label instead of reading Not working.

## Release

Worker and web first (one push; the migration applies before the code ships), then the connector commit, then
`send_wait = true` in the Orca and Kanban configs once the Worker that accepts `wait` is live.
