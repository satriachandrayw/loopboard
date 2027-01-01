# Needs you: every row carries its question

Status: approved by the owner, 16 Nov 2026; answering on the board since then, for every question in words since 2 Jan 2027 (loopboard#130). Public copy of the private design note.

## Problem

The Needs you list shows only a reason ("waiting on you", "review · you", "merged, not live"). Opening a row shows the task, but nowhere does it say what the human is being asked or how to answer. On a real board about half of the rows were not the human's at all: PR reviews the agent hadn't done yet, ideas with no start date, epic rows repeating their own tasks, and one row per merged-not-live PR for what is really one release decision.

## Goals

- Every Needs you row says what kind of answer it needs, the question in one line, two lines of context, and exactly how to answer.
- Opening a row puts the answer box on top and everything needed to decide below it: context, done-when, links with their live state, the epic's next step, recent activity.
- Nothing can be set to wait on a human without a question and how to answer.
- Merged-not-live work folds into one Release row per project.
- Asks that aren't due yet sit under Later until their date.
- Questions an agent marked as optional sit under Later too, and are not counted (the owner, 31 Dec 2026; loopboard#122).

## Non-goals

- **Loopboard does not do the work.** It takes the owner's answer and hands it to the agent responsible; it never runs or dispatches anything. (Until 2 Jan 2027 this said "No reply box in Loopboard". The owner overruled it: Loopboard is where he watches the work and talks with the agent responsible.)
- No change to stall rules, columns, derivation of task status, or the connectors.

## Decisions

1. **Answer kinds:** Decide, Review, Release, Confirm, Later. The list groups rows by kind in that order (Later collapsed), oldest first inside each group.
2. **Where the human answers:** where the question is shown: in the Inbox row, in the panel beside it, and on the task or epic page. Choices when there are some, else a text box. The form says who gets the answer before he sends it: the agent responsible, or the front-desk agent when nobody has the work. He can write to that agent first without answering. Merge, Confirm done and questions answered at their source keep their own buttons; a release keeps its chat reply, as the board has no button for it. The chat line shows only while nothing can be sent from here. Routes: [api.md](api.md#answering-a-question-in-words).
3. **Synced rows get a standard question** computed at read time, so PR and card rows never show without one:
   - an agent says done, no link proves it → Confirm: "The agent says this is done. Is it?" (Confirm done button), with what should be true, what the agent said and the linked proof, or that none is linked (GitHub issue #105);
   - merged into a non-live branch → folded into the project's Release row: "Release <project> to its live branch?", reply `release <project>`;
   - a linked card blocked for input → Decide: "What should card <id> do next?", reply `<id>: <answer>`;
   - a linked open PR waiting on the human → Review: "Merge PR <repo>#<n>?", reply `merge <repo>#<n>`. Only one that can be merged now; any other says on its task what it needs (GitHub issue #105);
   - a linked card in review waiting on the human → Review: "Approve card <id>?", reply `push <id>`;
   - anything else waiting on the human with no stored question → Decide, flagged "no question recorded", reply `<KEY>?`.
   A question stored on the task always wins over the computed one.
4. **Stored fields** on tasks: `question`, `answer_how`, optional `reply_code` (the exact text the Copy button copies), `ask_kind`, optional `not_before`. Epics get `question`, `answer_how`, `reply_code`.
5. **Rule:** creating a task or epic that waits on a human, or changing `waiting_on` to a human, needs `question` and `answer_how` (422 otherwise). Items synced by connectors are exempt; rule 3 covers them.
6. **Every reason moves to the task that causes it.** Epic rows appear only when the epic itself waits on the human; task-derived reasons (awaiting confirmation, review, merged not live, blocked) show once, on the task.
7. **Desktop** (≥ 1100 px): the list on the left, the selected row's answer box and details on the right. Phone: tap a row to open its task page.

## Rejected

- Leaving synced rows without a question until someone adds one: the list would keep showing rows nobody can act on.
