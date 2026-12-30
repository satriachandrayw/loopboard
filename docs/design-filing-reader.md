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
| Epic, for a task with none or an unfiled record | both agree, Claude 85 sure | the best two, one tap each |
| An unfiled record is a task that exists | not by itself | suggested from 60 |
| A pull request belongs to a task | not by itself | suggested from 60 |
| Design note | both agree, 90 | suggested from 60 |
| Project, for a record that has none | both agree, 90 | suggested from 80 |
| Project, for a task that has one | never: its key would change | suggested from 80 |
| Two tasks are the same work | never: a merge closes one | suggested from 80 |
| Fits no epic | never | the nearest epic, next to **Fits no epic** |

A question files by itself only when at most 1 of 20 filings was wrong ([below](#what-was-measured)). The numbers are `SURE` and `SUGGEST` in `worker/src/loopboard/reader.py`. An unfiled record that is new work in an epic gets a task there.

## What is read

Open records and tasks of the last 14 days, newest first. A record is read once. It is read again only when its text changed,
at least 6 hours later, and three times at most. Left alone:

- a record with a written key, or whose source names its epic (`Epic:` line, linked request): those rules come first;
- an issue an Orca item links, and an unfiled Orca item that links an issue, for 45 minutes after it arrived, also when that issue is there: they belong on one task;
- runs, notes, the records of questions (the question itself is read, [below](#questions)), and anything ignored;
- **whatever a person decided.** A target someone took the record away from, dismissed or undid is not named again, and the record is
  not filed by itself any more. A task a person changed is never offered as the same work as another one.

## Missing text

For a task without a goal or a done-when, Claude points at the sentence of the record that says it. The Worker keeps it only when
those very words are in the source; otherwise the field stays empty. When the source drops the sentence, so does the task.

## Questions

A question to the owner gets its link in this order (issue #108):

1. **What it names**, when it comes in: a key, a pull request, an issue, or the one item its context opens with ("Item 12. ..."). A name
   further on is often of other work, so it only puts that task on the list to choose from. What reaches the board later is linked by the cron:
   once an hour for the last two days, once a day for two weeks.
2. **What it means**, read here from 90 minutes after it was asked: its task, else its epic, else its project.

| A question is about | Filed from | Below that |
|---|---|---|
| a task, open or finished | both agree, Claude 75 sure | suggested from 50 |
| an epic | both agree, 90 | suggested from 50 |
| another project | both agree, 90 | suggested from 80 |

A question with no task and no epic stays on its project and says "about no task". Every link shows its reason. A link nobody made by hand
has Undo; what a person linked or undid is never changed.

**It goes where its work goes.** When a task moves to another epic or project, or is merged, its records, notes, messages, questions and their
own tasks go too, and Undo brings them back. A question's own task that someone placed elsewhere stays there.
`worker/src/loopboard/question_links.py`, `merged_questions.py`, `moves.py`, `ask_tasks.along_stmts`.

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

`0040_question_links.sql` lets both tables hold questions.

## What was measured

Live copy, 28 Dec 2026. The known answer was hidden: epic, keys, `Epic:` lines and links taken out, and the shortlist as it was when the
record arrived. "Right" is the answer the board has. Set 1 chose the first cuts, set 2 (the last 14 days) showed that some were too low, and set 3 (tasks no
run had used, 14 to 45 days old) checked the new epic cut.

| Question, both models agree | Cut | Set 1 | Set 2 | Set 3 | Files by itself |
|---|---|---|---|---|---|
| Epic | 70 | 119 of 120 | 64 of 69 | 118 of 124 | no |
| Epic | 85 | 94 of 95 | 52 of 53 | 99 of 102 | yes |
| Task that exists, for a record that tells it again | 70 | 72 of 72 | 100 of 103 | 19 of 19 | no: see below |
| Pull request | 70 | 49 of 50 | 73 of 81 | | no |
| Project | 90 | 235 of 235 | 173 of 174 | 221 of 222 | yes |
| Note named in the text, name taken out | 90 | 7 of 7 | | | yes |

- **Task that exists.** Of the tasks that stand on their own, it also called 8 of 158, 4 of 82 and 13 of 213 the same as another one. Most
  read as real twins, but the board does not say so. Counted as wrong they are more than 1 in 20, so it only suggests.
- **Pull requests.** Several of the 8 misses named a twin of the task on the board.
- **Notes.** Few records name their note, so the links at 90 were also read by hand: none pointed at a note about something else.
- **Fits no epic.** Only 11 records in set 2 are marked so. None was filed. An older test had 37, and 1 was.
- **The older test** asked with other words, about 165 other tasks: at 85 it was right in 41 of 45, so expect a little less than the table.
- The epics were right among the first two in 106 of 114 (set 2) and 217 of 228 (set 3), which is why two are offered.

### Questions

Live copy, 30 Dec 2026, 1,868 questions of the last 14 days. With a task or epic: 68% before, 72% with what they name, 79% with the reader.

- **Hidden links.** Questions with a known task, every key, number and link taken out. At 75 the reader named the board's own task in 37 of 39 (set 1,
  used for tuning) and only 65 of 86 (set 2, the last 14 days). In the 21 misses of set 2 a second model saw both tasks, unnamed and in random order:
  it chose the reader's in 18, both in 2, the board's in 1. So most misses are weak links on the board, but no person checked that.
- **The links it made on questions that name nothing.** The same second model, without scores or reasons, called 0 of 110 wrong at 75 and 3 of 110 unsure. It
  is a soft judge: it also accepted 28 of 86 neighbouring tasks put in as decoys. Epics at 80 to 85 had about 1 in 10 wrong in one half, so they file from 90.
- **By hand.** 40 new links read: 1 wrong, 1 doubtful.
