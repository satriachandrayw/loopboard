# The filing reader: new work placed by its meaning (design)

Status: built, GitHub issue #97. Off by default. It adds to [auto-filing](design-auto-filing.md): the same suggestions, reasons
and Undo, in the same table. Public copy: examples use the project key `DEMO` and repos `acme/*`.

## Why

Auto-filing compares words, inside one project. Work described in other words, in another tool, stays open. The reader reads
each new record once and answers five questions: which project, which epic, is it a task that exists already, which task does a
pull request belong to, which design note describes it.

## Who does what

1. `loopboard read`, a command on the owner's machine, asks the board for the records to read (`GET /api/filing-reader`).
2. It asks Claude about up to 20 records at a time and posts the answers (`POST /api/filing-reader`), five per request.
3. The Worker drops every answer that names nothing it offered, and asks a second model, Clef on Workers AI, the same question.
4. **Both name the same target and Claude is sure enough: it is filed**, with a reason and Undo. Otherwise it is suggested, or dropped.

The board decides everything. The command holds no rule about filing, and sends the text to no one but Claude.

| Question | Filed from | Below that |
|---|---|---|
| Epic, for a task with none or an unfiled record | both agree, Claude 70 sure | the best two, one tap each |
| An unfiled record is a task that exists | both agree, 70 | suggested from 60 |
| A pull request belongs to a task | both agree, 70 | suggested from 60 |
| Design note | both agree, 90 | suggested from 60 |
| Project, for a record that has none | both agree, 90 | suggested from 80 |
| Project, for a task that has one | never: its key would change | suggested from 80 |
| Two tasks are the same work | never: a merge closes one | suggested from 80 |
| Fits no epic | never | the nearest epic, next to **Fits no epic** |

The numbers are `SURE` and `SUGGEST` in `worker/src/loopboard/reader.py`. An unfiled record that is new work in an epic gets a task there.

## What is read

Open records and tasks of the last 14 days, newest first. A record is read once. It is read again only when its text changed,
at least 6 hours later, and three times at most. Left alone:

- a record with a written key, or whose source names its epic (`Epic:` line, linked request): those rules come first;
- an issue an Orca item links, and an Orca item that still waits for its issue: they belong on one task;
- questions, runs, notes, and anything ignored;
- **whatever a person decided.** A target someone took the record away from, dismissed or undid is not named again, and the record is
  not filed by itself any more. A task a person changed is never offered as the same work as another one.

## Missing text

For a task without a goal or a done-when, Claude points at the sentence of the record that says it. The Worker keeps it only when
those very words are in the source; otherwise the field stays empty. When the source drops the sentence, so does the task.

## New epics and projects

When everything is read and at least three open tasks fit no epic, Claude is asked once whether some of them belong together. A
group of three or more becomes a proposal in Inbox › Unfiled. **Nothing is made until a person says yes**; yes makes the epic, and the
project when that is new too, and puts the tasks in it. A task is in one proposal at most, so a no is not asked again.

## When something goes wrong

- A model that fails, is slow (Claude 7 minutes, Clef 20 seconds) or answers nonsense: nothing is filed for those records, and they are read next time.
- It is not part of any sync. A connector never waits for it.
- Each record is written in one transaction, which checks that its text is still what was read.
- The text is untrusted. Claude gets no tools, no settings and no project files, runs in an empty folder and sees no token. What looks like
  a secret is taken out first. The worst a hostile text can do is get itself filed under something that exists.

## Undo

Undo puts back what was there: the epic, the task, the project or the link. A task the reader made for a record is canceled again.
When a person has moved it since, Undo says so and changes nothing.

## Switching it on and off

Worker variable `FILING_READER`: `off` (default) hands out and takes nothing, `suggest` files nothing, `auto` files sure matches. It needs
the `AI` binding; without it the board refuses the answers. The command does nothing while the variable is `off`, so either switch stops it.
Setting it up: [install.md](install.md#filing-reader).

What was filed stays filed when it is switched off, and each filing keeps its Undo for 14 days.

## Storage

`0037_reader.sql` adds what is read (`filing_reads`), the notes a suggestion points at (`filing_notes`) and proposals
(`filing_proposals`), and rebuilds `filing_suggestions` with every row in it, because SQLite can't widen a check: targets can now be a
project or a note, `by_reader` marks the reader's rows, and `detail` holds what Undo needs. The code before it keeps working with the new table.

## What was measured

@@MEASURED@@
