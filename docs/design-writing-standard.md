# Writing standard: epic and task text in plain PRD style (design)

GitHub issue #13. Status: the standard, the format check and the rewrite tool are built; the owner picked the
round 2 shape (done when plus one check at the end, shorter cards), how source-fed text survives a sync, and
the epic layout. The bulk rewrite of existing text waits on his review of a second sample. Public copy:
examples use the project key `DEMO` and repos `acme/*`.

## Why

The owner reads every epic and task on the board, and most of their text is written by agents for agents:
review rounds, file paths, commands and test logs come first, the outcome comes last or never. His words:
"all the information written by agent (...) are hard to read and understand. need to do like PM style like
writing the PRD with plain english." The text should read like a product manager's note on the first read,
be shorter than what it replaces, and still keep every fact the agent needs. He also wants each card shaped
like a good brief to an agent: what done looks like, and the one check that proves it.

## The standard

Every epic and task carries four parts, written in plain English for the person who reads the board.

| Part | Field | Written as |
|---|---|---|
| Goal | `goal` | one short sentence (at most 20 words; a task goal fits in 100 characters, an epic goal in 95) on the outcome for the user or the business. Not a task list, not a note to the agent. |
| Description | `description` | the problem, who it is for and what changes, in 2 to 5 short sentences (each at most 25 words). Plain prose: no headings, lists, tables or code. |
| Done when | `done_when` | 1 to 5 short outcomes that must be true (`- ...`), each at most 25 words. |
| One check at the end | `done_when`, last line | the single check that proves it is done (a test run, a read-back, a page to open), as the last line of done when: `Check: ...`. At most 25 words. |

**Where the check lives.** In the done when field, as a labelled last line (`Check: ...`, or `One check at
the end: ...`), so it needs no new column and old rows keep working: a done when without that line has no
check. The task page shows the outcomes under "Done when" and the check as its own row, "One check at the
end"; the API gives the outcomes as `acceptance_criteria` (the field keeps its name for existing readers) and
the check as `end_check`. Both fit the field's 300 characters; a short list of outcomes and one check do.

**Details.** The specifics an agent needs and a reader can skip (paths, commands, ids, hashes, links, numbers
that do not fit a sentence) go after the description, under a line that says `Details:`, as at most 6 short
lines. A Details line never repeats what the sentences above say. The check does not read what sits under
it, the way run notes sit after the brief (issue #23).

**Writing rules** (the same as the owner's plain-copy rules): the main point first; one idea per sentence;
active voice; everyday words (use, not leverage; fix, not address); numbers as digits with their unit; dates as
`3 Jan 2026`; each fact once. Say only what the work is known to do. When the text does not say something (who
it is for, what done looks like, how to check it), leave it out rather than guess.

**Epics** have one text field (`goal`, shown as the epic's text). The owner picked paragraphs in that one
field, with no database change: the goal sentence, the description, `Done when:` with its outcomes and the
`Check:` line, then `Details:`. The check reads its first paragraph as the goal: one short sentence.

**An epic goal fits its board card.** The board shows an epic's goal in up to 3 lines. Measured on the card
(17 Dec 2026): the goal box is 218 px wide on every tablet and desktop width (cards get narrower as more columns
share the screen) and 348 px on a phone, and every real goal cut to 96 characters fit 3 lines while the first broke
at 97. So an epic goal sentence fits in 95 characters (`EPIC_GOAL_CHARS`). A longer one is flagged as "Goal is not
one short sentence" on epics filed since the standard started (16 Dec 2026), never refused; the rewrite tool asks
for 95 and keeps the old text when the model's goal is longer.

### Before and after

**1. A task whose text is an agent's brief.**

Before:

> Goal: Your earlier run already finished the export part, so only the cleanup is left in this…
>
> Description: ## Review round 2
> Tests green on `api/tests/test_export.py`. Re-run note: do not touch `web/`.
> ## Task
> Each nightly export writes a `export-cache-*` folder (about 70 MB) into `$TMPDIR` and never deletes it;
> on 3 Jan 2026 the build host had 2 GB free. Delete it in a `finally`, see DEMO-12. Done when three exports
> in a row leave at most one folder and a failed export cleans up too; run `api/tests/test_export.py`.
>
> Done when: The linked work is live.

After:

> Goal: Nightly exports stop filling the build host's disk.
>
> Description: Each nightly export leaves an `export-cache-*` folder of about 70 MB in `$TMPDIR`. On
> 3 Jan 2026 the build host had 2 GB free. Each export will now delete its folder in a `finally`.
>
> Details:
> - Related: DEMO-12; leave `web/` as it is.
>
> Done when:
> - Three exports in a row leave at most one `export-cache-*` folder.
> - A failed export also deletes its folder.
> Check: run `api/tests/test_export.py`.

The outcomes and the check come from the "Done when" the old text states. Text that states no done when gets
none, and text that names no check gets no check: the format check keeps flagging it for a person to fill.

**2. A task whose goal is cut off and whose done when is one paragraph.**

Before:

> Goal: Owners can download the monthly invoice PDF from the billing page instead of asking support, which…
>
> Description: Owners ask support for invoices every month (14 tickets in May). Add a download button.
>
> Done when: Button shows on /billing for owners only and the PDF matches the invoice email and support
> tickets about invoices drop. Open /billing as an owner and as a member to check.

After:

> Goal: Owners download their monthly invoice without asking support.
>
> Description: Owners ask support for their invoice every month: 14 tickets in May. This adds a download
> button for the invoice PDF on the billing page.
>
> Done when:
> - The button shows on /billing for owners only.
> - The PDF matches the invoice email.
> - Support tickets about invoices drop.
> Check: open /billing as an owner and as a member.

**3. An epic written as one long run-on paragraph.**

Before:

> Let acme/shop customers pay with saved cards so repeat checkout is faster, using the payment provider's
> vault (no card data stored by us), after the PCI note in DEMO-E2 is answered, first on web then on the app,
> done when repeat-checkout time and drop-off are measured before and after, design in designs/Saved Cards.md.

After:

> Repeat customers check out faster with a saved card.
>
> Customers of acme/shop type their card on every checkout. Saved cards use the payment provider's vault, so
> we store no card data. Web comes first, then the app, after the PCI note in DEMO-E2 is answered.
>
> Done when:
> - Repeat-checkout time and drop-off are measured before and after.
>
> Details:
> - Design: designs/Saved Cards.md

This epic names no check, so it gets none and stays flagged until someone adds one.

## The format check

`loopboard/writing_standard.py` holds the checks; the filing format (docs/design-filing-format.md) runs them
on every open task and epic it already checks, at read time, with no extra D1 call. They flag, never refuse.

| Kind | Rule | Flagged when | Label |
|---|---|---|---|
| task | `goal` | the goal is blank | No goal |
| task, epic | `goal_plain` | the goal (an epic's first paragraph) is more than one sentence, over 20 words, cut off (`…`), a list or heading, or a note to the agent; an epic goal over 95 characters, on epics filed since the standard started | Goal is not one short sentence |
| task | `description_plain` | the description before `Details:` has fewer than 2 or more than 5 sentences, a sentence over 25 words, headings, lists, tables or code, or is cut off | Description is not 2-5 short plain sentences |
| task | `done_plain` | the done when (before its `Check:` line) has a line that is not a bullet, no outcome or more than 5, an outcome over 25 words, or a check over 25 words | Done when is not 1-5 short outcomes |
| task | `check` | the done when has no `Check:` last line, on a task filed since the standard started | No one check at the end |

A blank or automatic description or done when (`Created from …`, `The linked work is live.`) keeps its own rule
(`summary`, `done_when`) and gets no style flag on top. Decision tasks are not checked, and `FORMAT_SINCE`
applies as for every other rule. The owner's call: a missing check is flagged only on tasks filed since the
standard started (`writing_standard.STANDARD_SINCE`, 16 Dec 2026 00:00 WIB); older tasks keep their done when
as written.

## The rewrite tool

`worker/scripts/rewrite_text.py` proposes a rewrite of open epics and tasks in the standard.

- **A model drafts, the script decides.** A chat model gets the standard, plain-language writing rules
  (main point first, one idea per sentence, whole sentences with a subject and a verb, active voice, everyday
  words, each fact's meaning kept exactly), worked before/after examples and the old text, and answers in
  JSON: goal, description, done when, check, details, and a note on what it could not tell. `--drafter` picks
  the model: an id on any OpenAI-compatible endpoint (by default Workers AI in the same Cloudflare account, so
  the text stays there), or `claude-cli:MODEL` for the Claude Code CLI logged in on the machine. The examples
  in the repo (`worker/scripts/rewrite_examples.json`) use demo text; `--examples FILE` reads others by path,
  so examples made from real cards stay out of the repo. A worked example teaches the style a bare prompt
  does not: in the round 2 sample the cheap model wrote fragments ("Reports in-app, PDF export.").
- **Keeps every fact.** The script lists the old text's links, codes (keys, `#12`, paths, `code`, ids,
  hashes), numbers and names (capitalised words that do not open a sentence, and label words before a colon),
  and checks each one is in the proposal. Two kinds are kept whole: a phrase (a wiki note title, `[[Title]]`
  or an item after `Wiki:`, and capitalised words in a row such as `Google Search Console`), and a number with
  the word next to it (`16 … rate`): a dropped title whose words show up elsewhere, or one number kept for
  only one of its two facts, counts as missing. The prompt lets a number appear twice when it is two facts. A dropped one is asked for again; if it is still missing, the old
  sentence that holds it goes under `Details:`, as written.
- **Says each fact once.** A Details line goes when the sentences above already hold all its facts, or when
  another Details line holds them (the fuller line stays; an old sentence kept for a dropped fact wins over a
  model line). A link, code or number of 2 or more digits (not a year) said twice is asked for again.
- **Shorter, capped Details.** Details holds at most 6 lines (`DETAILS_MAX`). The card (goal, description and
  done when together) is no longer than the old text, plus the length of any part the old text lacked (a task
  with no goal may gain one). A draft over either limit is asked for again, twice; one still over is held for
  review (`check`): shown whole with its draft, and `--apply` does not write it. Nothing is cut silently.
- **Never invents.** A proposal with a link, code, number or name that is not in the old text (or the title)
  is asked for again, then dropped: the old text stays. A part the model leaves empty (no stated outcome)
  stays as it is. A done when is written only when the old text states one (a done when, an acceptance
  criteria block or a checklist), and a check only when the old text names one: a model asked for them
  otherwise makes them up. A reply that is not JSON or breaks a field's length limit is dropped the same way.
  Outcomes over the field's 300 characters move their last ones under `Details:` as `Also done when: ...`.
- **A second read for meaning.** The fact check works on tokens, so a proposal can keep every number and
  still change what the text says (in the first sample runs: a 403 moved from the direct link to the
  workaround, a request became "started"). A second model then reads the old and the new text line by line
  and lists each line the old text does not support: a number tied to another thing, two facts merged, a
  step or order lost, a plan stated as done, a made-up check; and each plan, step, reason or decision of the
  old text that the new one leaves out. The rewrite is asked for again with that list;
  a line still listed holds the row for review. What the rewrite leaves out is asked about once and then
  shown next to the proposal ("Left out") for the owner to judge, not held: keeping every statement and
  getting shorter pull against each other on long cards, and a sample run that held every drop proposed 2
  of 9 rows. The second read uses another model than the draft
  (`--judge-model`, default DeepSeek v4.1 flash on Workers AI): in the round 2 sample the drafting model
  missed a figure credited to the wrong survey and an outcome merged into another, and DeepSeek and GLM 5.3
  caught both. `--no-judge` skips this read.
- **Skips what needs no model.** Text already in the standard, and tasks with no text of their own (only the
  automatic lines), are not sent.
- **Dry run by default.** It writes a plan file (every proposal with its usage) and a side-by-side Markdown file
  (old text, then the proposal, per part, with the old and new length) and changes nothing.
- **Apply and undo.** `--apply PLAN.json --out DIR` writes exactly the reviewed plan, no new model call. It
  writes the undo file first, guards each update on the row still holding the text the plan read (a row edited
  since is skipped and counted), and records one `task.updated` or `epic.updated` event per row. A source-fed
  task stops following its source in the same update (next section). `--undo FILE` puts the old text back,
  and a source-fed task's following of its source, guarded the same way.
- **The original stays readable on the board.** Each rewrite's event keeps every field's old value
  (`{from, to}`), so no export or undo file is needed to read it: the task page's activity row reads "Text
  rewritten · original kept" and opens to the original goal, description and done when; the epic page's
  activity row does the same with a "Show the original" button. The undo's row reads "Rewrite undone · original
  text back" and shows in the activity (it is not folded as a sync change).
- **Counts.** `--all-open --counts --usage-from PLAN.json` counts open epics and tasks that are already in the
  standard, have no text, or would change (source-fed or board-owned), and estimates the model calls, cost
  and time of a full run from a dry run's measured usage.

## Text that comes from a source

A task made from a GitHub issue, a Kanban card or an Orca item follows that source's text
(`tasks.text_from_source = 1`, docs/design-source-text.md): each sync refills its goal, description and done
when. The owner picked: keep the rewrite on Loopboard and stop following the source for that task. `--apply`
stores the rewrite and sets `text_from_source = 0` in the same guarded update, exactly as a person's edit does
today; the event records the change, and the Details sheet says under the description that the text was
rewritten on the board and no longer follows its source, with the source's link. No migration. Later changes to the source text no longer reach the task; `--undo` restores the old text and
`text_from_source = 1`, and the next sync refills it from the source again.

## Release

Slice 1: the standard, the checks, the tool and a dry run on a sample from live rows, read-only. Round 2 (the
owner's picks): done when plus one check at the end, each fact once, capped Details, cards no longer than
before, source-fed tasks stop following their source on apply, epics in paragraphs; a second sample of the
same rows. Round 3: the same rows drafted by Claude passed the checks (9 of 9). Round 4 (the owner's pick):
the copy style and worked examples in the prompt, so a cheap model can draft; whole phrases and number-word
pairs in the facts check; `--drafter`; the missing check flagged only on new tasks. Next, on his OK: the bulk
pass (dry run over all open work, his review, `--apply`).
