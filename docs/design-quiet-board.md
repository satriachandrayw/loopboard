# Quiet board

Status: done, 14 Dec 2026 (2dae016). GitHub issue #16 was still open on 23 Dec 2026.

Issue #16. The board had grown to hundreds of open tasks, most with no goal, and over a hundred marked as
waiting on the owner with nothing to answer. The default views now show what is moving and what the owner can
answer; the rest stays one click away. This is a read and display rule: nothing is deleted, canceled or
re-filed, and connectors create tasks as before.

## The rule

An open task is on the default view (the epic's Tasks board, the epic page) when any of these holds:

- it is in progress or in review (derived status);
- it holds a question for the owner: its `needs_input` ask (a stored question still open, an item blocked on
  his input, an open PR waiting on him) or its own Needs you row (`waits_on_you`);
- it is todo and has both an epic and a goal.

Every other todo task is `in_backlog` and sits behind one "Backlog (n)" control per view. A plain "has an epic
and a goal" filter would hide most of the work in progress, so moving work always shows.

The rule reads live state on every request. A backlog task comes back by itself once it gains an epic and a
goal, starts moving, or gets a question; nobody has to move it.

## Waiting on you

`waits_on_you` is true only when the task has a Needs you row of its own with a real question. The stored
`waiting_on` stays as the connectors set it, but the board shows "On you" (amber) only for `waits_on_you`:

- merged-but-not-live work waits for its project's release: the card says "waiting for the release" and
  Needs you folds it into one row per project, "<Project>: N merged, waiting for the release";
- a human waiter with nothing to answer says "nothing to answer" in grey. It is not on Needs you and not in
  the Inbox count.

So "On you" on a card and a task row on Needs you are the same set.

## Counts

The sidebar's Inbox count is the Needs you `to_answer` plus Unfiled, and Stalled counts the Stalled list, so
they follow the same rule. Stalled leaves backlog tasks out, as it leaves out tasks of a parked epic.

## Out of scope

New screens, new sources and any change to how connectors create tasks. The Epics board and the sidebar's epic
lists are unchanged.
