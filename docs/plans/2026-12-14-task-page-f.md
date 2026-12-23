# Task Page F Implementation Plan

Status: done, 22 Dec 2026, except slice 2C. Slice 1 is ba321aa, 2A 80f437a, 2B eab514a, 3 31756d2, 4 32a1821,
and 5 e7b0f74. Slice 2C (push progress on the event) is not built, and whether it will be is unknown.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The task page, board cards and Needs you rows in design F. An opened task says what it is, where it
stands, who holds the next step and what happened last. It shows whether an agent is working, and lets the
owner answer the agent's question or nudge the agent from the task. Nothing is orphaned: the runner's own
progress lines reach the task, and each project gets a status page of what is moving, what waits on the owner
and what is forgotten.

**Spec:** `docs/design-task-page-f.md`. Read it first: its layout, copy, colours, states a/b/c and the
"What ships when" fallbacks are binding. When this plan and the design disagree, the design wins; fix the
plan.

**Architecture:** five slices, shipped in order; slice 2 has two parts. One branch and one card per slice or
part. Each is live on its own and shows nothing made up:

1. the task page on today's data (web only);
2. nothing orphaned (#20):
   - 2A: runner progress on every task (`progress` per item from the Orca and Kanban connectors, shown in the
     task's Last row and activity);
   - 2B: the project status page (Needs you, a short update, forgotten work per epic);
   - 2C (follow-up, scoped but not yet in tasks): push progress on the event, with the syncs as the backup;
3. the nudge (`comment` runner-queue kind);
4. the heartbeat (`beat_at` per item from the connectors, a derived agent state);
5. board cards and Needs you rows, with per-state PR counts.

**Tech Stack:**
- **Worker:** Python 3.13 FastAPI on Cloudflare Workers + D1 (pytest, fake D1 in `worker/tests/fakes/`).
- **Web:** React 19, TypeScript 7, Tailwind 4, shadcn/ui, lucide (vitest + jsdom).
- **Connectors:** the dependency-free Python CLI.

**Before each slice:** record the baseline counts (`cd worker && uv run --python 3.13 pytest -q`,
`cd connectors && uv run --python 3.13 pytest -q`, `cd web && npx vitest run`).

## Global Constraints

- **Records and queues only.** Loopboard never starts or runs agent work: the nudge is one queued message,
  and the runner (outside this repo) delivers it.
- **Not a chat interface:** no bubbles, avatars, chat list, pinned message bar or typing state. The activity is
  a timestamped log with small name tags.
- **Colours:** amber only for "waiting on you"; light and dark share one layout; text is plain English.
- **Layout:**
  - Two columns when the task page's own container is 840 px or wider (a CSS container query on the page root,
    not the viewport), one column below.
  - The Needs you split panel (`TaskDetail embedded`) always uses the one-column layout.
  - Widths in explicit px (`w-[300px]`), never Tailwind spacing steps.
- **One panel style:** every section of the task page (brief, question card, nudge box, pull requests,
  Decisions · Epic · Notes, activity, each sidebar block) sits in a panel of the same style: 1 px border,
  10 px radius, panel background, heading inside as the first line with a rule under it, 12 px between panels,
  on the grey page background, at every width and in dark mode (design § One panel style). Nothing sits bare
  on the page, and no panel uses a tinted background.
- **Font:** DM Sans, self-hosted from `@fontsource-variable/dm-sans`, replacing Geist everywhere (design
  § Type; Task 1.0). No third-party font host: the CSP `default-src 'self'` stays unchanged.
- **Activity order:** oldest first on the page. The API keeps its newest-first paging; the web reverses each
  page.
- **Public repo:** neutral names in tests and fixtures (`DEMO`, `owner`, `acme/app`, agent `bot`). No push, no
  deploy, no remote migration, no token minting.
- **Migrations are expand-only:** they apply before the new code ships, and the live code must keep working
  with them. Number each with the next free number at build time (this plan assumes `0015` for slice 2A,
  `0016` for slice 3 and `0017` for slice 4).
- **Docs:** every new `/api/*` route needs a `### METHOD /path` heading in `docs/api.md`
  (`worker/tests/test_api_doc.py`).
- **D1 budgets stay as they are:**
  - `worker/tests/test_ingest.py`'s 100-item cap (≤ 10 calls).
  - `worker/tests/test_reads_cost.py`.
  - New read fields are computed from rows the reads already load.
- **Tests:**
  - Query text within its region: the same words appear in the brief and in Details.
  - jsdom has no pointer capture.
  - Vitest "unhandled errors" fail the gate.
- **Gate:** `bash scripts/test.sh` green and `bash scripts/acceptance-local.sh` prints `ACCEPTANCE PASS`.
- **Screenshots** (each slice that changes UI): seeded local instance at 390 × 844, 1133 × 744 and 1440 × 900,
  light and dark, compared item by item with the design's layout description.
- **Local instance for screens:**
  - **Start:** start it the way `scripts/acceptance-local.sh` does: local D1 migrations, `pywrangler dev` on a
    free port (not 8799), and tokens minted with `worker/scripts/make_token.py` and inserted with
    `wrangler d1 execute --local`.
  - **Seed:** seed it through the API with a throwaway script that is not committed: `POST /api/projects`,
    `POST /api/projects/<P>/epics` and `POST /api/projects/<P>/tasks` as the acceptance script does,
    `POST /api/ingest` with `github`, `orca`, `kanban` and `asks` items (one token per source; `orca` and
    `kanban` items with `progress` lines from slice 2A on), and
    `PUT /api/doc-links`.
  - **Answer controls:** they render only for an Access session (`/api/health` `answer_enabled`). For shots,
    fulfil that one route in Playwright with
    `{"ok": true, "principal": "owner", "answer_enabled": true}` (plus `"nudge_enabled": true` from slice 3);
    every other call goes to the local Worker.

## Review Focus

- A merged-not-live task shows the grey `Waits for the release` and no answer box on the task page; the Needs
  you release row still asks it (slice 1 `test_release_task_shows_grey_wait_and_no_answer_box`).
- Nothing on the page is invented: with no agent link there is no heartbeat marker, and with no question the
  question card is absent (slice 1 `test_no_marker_without_agent_links`,
  `test_no_question_card_without_ask`).
- A `comment` is refused until the Worker var turns it on, and the UI shows the box only then (slice 3
  `test_comment_refused_while_nudge_off`, `test_nudge_box_hidden_while_nudge_off`).
- A connector sends `progress` only with `send_progress`, so an older Worker never gets an unknown key, and a
  line re-sent by every sync is stored once (slice 2A `test_kanban_progress_only_with_send_progress`,
  `test_orca_progress_only_with_send_progress`, `test_ingest_stores_a_line_once`).
- The default activity hides `waiting_on` flips and runner status changes, never a PR or issue change (slice 2A
  `test_activity_hides_sync_changes_keeps_pr_changes`).
- A connector sends `beat_at` only when its opt-in is on, so an older Worker never gets an unknown key (slice 4
  `test_kanban_beat_only_with_send_beat`, `test_orca_beat_only_with_send_beat`).
- Ingest and board reads keep their D1 call counts (slice 4 `test_ingest_budget_with_beats`, slice 5
  `test_board_cost_unchanged_with_pr_counts`).

---

## Slice 1: the task page in F on today's data

**What the owner sees when it is live:** the whole app is set in DM Sans, as in the mockups. An opened task
reads top to bottom:
- **The brief:** What, Now with the PR bar, Next and Last.
- **The agent's question** with its answer box.
- **Actions:** the queue actions that exist today, in one panel where the nudge box will go.
- **Pull requests:** each with a tag, the live ones folded.
- **Activity:** oldest first.

On iPad and desktop, a right sidebar holds Decisions, Epic and Notes, and everything else is behind `…`.
A merged-not-live task says `Waits for the release` in grey. The marker reads `Running` or `Not running` from
the links (no Quiet state yet).

**Size:** large (web only). **Issues:**
- **#19:** closes points 1, 2 and 4. Point 3 (no "Created from" stub as the only text) needs written goals
  and stays with #13.
- **#18:** the task page part.
- **#12:** already built on `main`; this slice reuses its activity wording, so check it and close it.

**Migrations:** none. **Worker changes:** none. **Release:** one merge to `main` (CI deploys).

### Task 1.0: DM Sans replaces Geist

**Files:**
- Modify:
  - `web/package.json`: add `@fontsource-variable/dm-sans` at `^5.3.1` and remove
    `@fontsource-variable/geist` (run `npm install @fontsource-variable/dm-sans@^5.3.1` and
    `npm uninstall @fontsource-variable/geist` in `web/`, so `web/package-lock.json` changes with them).
  - `web/src/main.tsx`: `import '@fontsource-variable/dm-sans'` in place of the Geist import.
  - `web/src/index.css`: the `--font-sans` value and the `font:` shorthand that names Geist both become
    `'DM Sans Variable', 'DM Sans', -apple-system, 'Segoe UI', Roboto, sans-serif`.
  - `scripts/test.sh`: after the built `_headers` check, a built-font check.
- Test: `web/src/font.test.ts`

**Checks:**
- **`font.test.ts`**, which reads `main.tsx` and `index.css` with `?raw` (`index.css` is already in
  `test.css.include` in `web/vite.config.ts`):
  - `test_main_imports_dm_sans_only`: `main.tsx` imports `@fontsource-variable/dm-sans`, and no file under
    `web/src` names `geist`.
  - `test_font_stack_starts_with_dm_sans_and_has_fallbacks`: every `font-family`, `--font-sans` and `font:`
    value in `index.css` starts with `'DM Sans Variable'` and ends with `sans-serif`.
- **`scripts/test.sh` built-font check:** `worker/public/assets/` holds a `dm-sans-latin-wght-normal-*.woff2`
  and no `geist-*` file. On failure it prints `built fonts: DM Sans missing or Geist left` and exits 1.
- **In the Task 1.5 screenshots:** log `getComputedStyle(document.body).fontFamily` (must start with
  `"DM Sans Variable"`) and `document.fonts.check('600 14px "DM Sans Variable"')` (must be `true`) at each
  width, plus the font files the page fetched (only `dm-sans-latin-wght-normal-*.woff2` on an English page).

- [ ] **Step 1: Write the failing tests and the `test.sh` check.**
- [ ] **Step 2: Run** `cd web && npx vitest run src/font.test.ts`. Expected: FAIL.
- [ ] **Step 3: Swap the package, the import and the stacks.**
- [ ] **Step 4: Run** `npx vitest run`, `npm run lint` and `npm run build`, then `bash scripts/test.sh`.
  Expected: PASS, and the build output lists the two DM Sans `.woff2` files (about 37 KB and 18 KB).
- [ ] **Step 5: Commit**: `feat(web): DM Sans replaces Geist, self-hosted (#18)`.

### Task 1.1: The brief rules as pure functions

**Files:**
- Create: `web/src/brief.ts`, `web/src/brief.test.ts`
- Modify: `web/src/types.ts` (add `next_step: string | null` to `TaskLink`; the API already returns it)

**Interfaces** (exported from `brief.ts`; all pure):
- `stageWord(status: string, flags: string[]): string`: the design's stage words.
- `prTag(l: TaskLink): { word: string; tone: 'live' | 'merged' | 'you' | 'checks' | 'agent' | 'draft' } | null`
  - First match wins: `merged_at && live_at` → `Live`/live; `merged_at` → `Merged, not live`/merged;
    `category === 'in_progress'` → `Draft`/draft (the GitHub connector maps a draft PR to `in_progress`, and
    the link view carries no raw status); `waiting_on` starts `human:` → `Your review`/you; `source:CI` →
    `Checks`/checks; starts `agent:` → `Agent fixing`/agent.
  - Closed unmerged (`category === 'canceled'`) → `null`.
  - Only `source === 'github'` links get tags.
- `prBar(links: TaskLink[]): { segments: string[]; label: string } | null`
  - One tone per PR with a tag, in the order Live, Merged, You, Checks, Agent, Draft.
  - Label: `<live> of <n> PRs live` while any is open; `<n> of <n> merged · <live> live` once all are merged.
  - `null` with no PRs.
- `whatOf(t)`: the goal; else the description unless it starts with `Created from` or `Migrated from`; else
  `null` (the UI shows muted `No goal yet`).
- `nowOf(t, links)`: the `next_step` of the newest (`last_activity_at`) open link with source `orca` or
  `kanban` that has text, else `t.reason`.
- `nextOf(t, links)`: `{ who: 'you' | 'agent' | 'source' | 'release' | 'nobody'; name: string; text: string }`,
  first match wins:
  - `ask` with `reply_code` and `ask_kind !== 'release'` → you, `answer <code> below`;
  - other `ask` with `ask_kind !== 'release'` → you, its question;
  - `ask_kind === 'release'` or flag `merged_not_live` → release, `Waits for the release`;
  - `waiting_on` `agent:<x>` → agent `<x>`, the newest running agent link's `next_step` or `is working on it`;
  - `source:<x>` → source, `Waiting on <x>`;
  - else nobody, `Nobody`.
- `lastOf(rows: ActivityRow[])`: `{ at, text } | null` from the newest row, worded with `describeActivity`
  (`web/src/activity.ts`, the #12 wording).
- `agentMarker(links)` (pre-heartbeat):
  - `{ state: 'running', agent, at }` when a `kanban`/`orca` link is `in_progress` (`agent` from its
    `waiting_on`/`owner`, `at` its `last_activity_at`);
  - `{ state: 'not_running', agent, at }` when such links exist but none runs (`at` = newest
    `last_activity_at`);
  - `null` with no `kanban`/`orca` link.

- [ ] **Step 1: Write the failing tests** in `brief.test.ts`, one per rule:
  - `test_stage_words`
  - `test_pr_tags_first_match_wins`
  - `test_closed_pr_is_not_listed`
  - `test_pr_bar_labels_open_and_all_merged`
  - `test_what_skips_created_from_stub`
  - `test_now_prefers_agent_next_step_then_reason`
  - `test_next_order`: one case per row of the table, including release
  - `test_last_uses_activity_wording`
  - `test_agent_marker_running_not_running_none`
- [ ] **Step 2: Run them**: `cd web && npx vitest run src/brief.test.ts`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement `brief.ts`.**
- [ ] **Step 4: Run again.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat(web): brief rules for task page F (#19)`.

### Task 1.2: Brief, PR list and marker components

**Files:**
- Create: `web/src/components/Panel.tsx` (`Panel({ title, aside, children, tone })`: the one panel style;
  `tone="you"` gives the question card's amber border), `web/src/components/TaskBrief.tsx`,
  `web/src/components/PrList.tsx`, `web/src/components/AgentMarker.tsx`, and tests next to each (`*.test.tsx`)
- Modify: `web/src/screens/taskDetail.css`

**What each renders (design § The task page):**
- **`TaskBrief`:**
  - **Header line:** the stage word, a spacer, then `AgentMarker`.
  - **Four rows:** `What` / `Now` / `Next` / `Last`, each a 40 px label column.
  - **`Now`:** the text, the PR bar (8 px, 2 px gaps, a count on the right), then the marker's note.
  - **`Next`:** an amber pill `You` for who = you; a grey pill with the name for agent/source; a grey pill
    with a package icon and `Waits for the release` for release, plus the small line
    `Asked once in Needs you, for all merged work`.
- **`AgentMarker`:**
  - `running`: green dot + `Running`; note `<agent> · last activity <age>`.
  - `not_running`: grey ring + `Not running`; note `<agent> stopped · last activity <time>`.
  - It renders nothing for `null`.
- **`PrList`:**
  - **Header:** `PULL REQUESTS` and the bar label on the right.
  - **Rows:** one per tagged PR that is not `Live`: icon, `#<n>`, title, tag.
  - **Fold:** `<n> live PRs · show` expands the live ones in place.
  - **Empty:** with no PRs the panel is absent.
  - **Row actions:** a PR waiting on a `human:` keeps its review actions (see Task 1.4).

- **Panels:** `PrList`, the actions panel, the sidebar blocks, the phone rows and `TaskActivity` all render
  through `Panel`, with their heading inside.

- [ ] **Step 1: Failing tests:**
  - `test_panel_heading_inside_and_same_class`: every section of a rendered task page is a `Panel` with its
    heading as its first child
  - `test_brief_shows_four_rows_and_stage`
  - `test_release_next_is_grey_with_note`: no element with the amber class
  - `test_no_marker_without_agent_links`
  - `test_pr_list_folds_live_prs_and_expands`
  - `test_pr_list_absent_without_prs`
- [ ] **Step 2: Run** `npx vitest run src/components/TaskBrief.test.tsx src/components/PrList.test.tsx src/components/AgentMarker.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement** the components and the CSS, with explicit px widths. Amber uses the existing "on
  you" tokens only.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat(web): task brief, PR list and agent marker (#19)`.

### Task 1.3: Sidebar panels and the narrow-layout rows

**Files:**
- Create: `web/src/components/TaskSidebar.tsx`, `web/src/components/TaskSidebar.test.tsx`
- Modify: `web/src/screens/taskDetail.css`

**Interfaces:** `TaskSidebar({ task, epic, notes, layout: 'side' | 'rows' })`.

- **`side`:** three panels.
  - `DECISIONS`: `<n> open · <m> answered` on the right; three decisions, then `<n> more answered`. Each
    decision: an icon, the code in bold, the question, and one small line (`Open: waiting on you` in amber,
    or `You: <answer>` in grey).
  - `EPIC`: the key on the right; the title links to `epicHref`, then the goal in muted 12.5 px.
  - `NOTES`: a count; the `docs` and `epic_docs` with role `design` or `plan` (role word in bold, title
    under it), opened with the existing note-link handling (`useNoteConfig`, `obsidianHref`; plain text
    without a vault).
- **`rows`:** three one-tap rows, each opening its full panel in the existing `ui/sheet`.
  - `Decisions` · `<code> open · <m> answered` or `<m> answered`.
  - `Epic` · `<key> <title>`.
  - `Notes` · roles joined with ` · `.
- **Data:** the epic's title and goal come from `/api/epics/{key}` (already fetched by the epic chip today;
  reuse one fetch).
- **Rows with nothing:** a task with no epic shows `No epic`, a task with no notes shows `No notes`, and no
  decisions shows `No decisions`. None of them is hidden, so the place stays learnable.

- [ ] **Step 1: Failing tests:**
  - `test_sidebar_holds_only_decisions_epic_notes`: the three headings, nothing else
  - `test_open_decision_line_is_amber_answered_is_grey`
  - `test_notes_list_task_and_epic_design_and_plan`
  - `test_rows_layout_opens_sheet`
  - `test_empty_states_named`
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat(web): task sidebar with decisions, epic and notes (#19)`.

### Task 1.4: Recompose `TaskDetail` in F

**Files:**
- Modify: `web/src/screens/TaskDetail.tsx`, `web/src/screens/taskDetail.css`,
  `web/src/components/TaskActivity.tsx`, `web/src/components/RunnerQueue.tsx`
- Create: `web/src/components/TaskDetails.tsx` (the `…` Details panel)
- Test: update `web/src/screens/TaskDetail.test.tsx`, `TaskDetail.e10.test.tsx`,
  `TaskDetail.evidenceForm.test.tsx`, `TaskDetail.validate.test.tsx` and
  `web/src/components/TaskActivity.test.tsx` to the new places. Keep every behaviour they test; only where it
  sits changes.

**Layout:**
- **Wide:** left column = title, `TaskBrief`, the question card (`AnswerBox`, restyled per the design; absent
  when `ask` is null or `ask_kind === 'release'`), the actions panel, `PrList`, `TaskActivity`. Right column =
  `TaskSidebar layout="side"`.
- **Narrow and `embedded`:** one column = title, brief, question card, actions panel, PR list,
  `TaskSidebar layout="rows"`, then activity with 4 rows and `All <n> updates`.

**Actions panel (slice 1 only):** the existing `RunnerQueue`, restyled as one panel in the nudge box's place.
- `Merge`, `Close` and `Send back` render on the PR row that waits on the owner (the queue's `review`).
- `Validate`, `Ask for revision` and `Cancel` render in the panel.
- Slice 2 replaces the panel.

**Details panel:** the `…` menu in the top bar opens `TaskDetails` in a sheet. It holds every property row of
today's `aside.td-side` (Status, Type, Change type, Priority, Owner, Waiting on, Project, Epic, Labels, Refs,
Format, Evidence with its form, Links table, Created, Updated), the epic next step, the flags and
`NeedsInput`, and the Move / Cancel task / Confirm done buttons with their current confirm steps.

**Activity:** oldest first.
- **Order:** render each fetched page reversed. `<n> earlier updates` (wide) or `All <n> updates` (narrow)
  loads the next older page (`activity_offset += 10`) above the shown rows.
- **Rows:** a time column (`HH:MM` today, `D Mon` otherwise, WIB as now), then the name tag or icon, then the
  #12 wording.
- **Open question row:** while a question is open, a system row `<agent> asked <code> (answer box above)` is
  shown after the newest row.

- [ ] **Step 1: Failing tests** in `TaskDetail.test.tsx`:
  - `test_wide_layout_left_column_order`: brief, question, actions, PRs, activity
  - `test_sidebar_only_at_wide`
  - `test_narrow_order_and_rows`
  - `test_embedded_uses_narrow_layout`
  - `test_release_task_shows_grey_wait_and_no_answer_box`
  - `test_no_question_card_without_ask`
  - `test_details_menu_holds_properties_and_move_cancel_confirm`
  - `test_activity_oldest_first_and_loads_earlier`
  - `test_open_question_row_in_activity`
- [ ] **Step 2: Run** `npx vitest run src/screens`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** Move each existing test's query into the region it now lives in: the Details
  sheet, a PR row or the actions panel.
- [ ] **Step 4: Run** the whole web suite (`npx vitest run`), then `npm run lint` and `npm run build`. Expected:
  all PASS, no unhandled errors.
- [ ] **Step 5: Commit**: `feat(web): task page in design F (#18, #19)`.

### Task 1.5: Screens and gate

- [ ] **Step 1: Seed a local instance.** It needs:
  - one task with 8 PRs in mixed states (2 open: one waiting on `human:owner`, one on `source:CI`; 6 merged
    and live);
  - an Orca item link in progress with a `next_step`;
  - one open decision and two answered;
  - an epic with a goal, and design and plan doc links;
  - a second task whose PRs are all merged, not live.
- [ ] **Step 2: Shoot both tasks** at 390 × 844, 1133 × 744 (app sidebar open) and 1440 × 900, light and dark.
  On each 390 shot, log where the question card or actions panel ends: it must be ≤ 844.
- [ ] **Step 3: Check** the font log of Task 1.0 (DM Sans applied at every width), and that the sidebar shows
  only the three panels at 1133 and 1440, that no amber appears
  on the release task, that every section is a panel of the same style with its heading inside (light and
  dark), and that no text is clipped.
- [ ] **Step 4: Run the gate:** `bash scripts/test.sh` and `bash scripts/acceptance-local.sh`.

**Done when:**
- The page matches the design's slice-1 fallbacks: a `Running`/`Not running` marker with no Quiet state, and
  the existing queue actions in the nudge slot.
- On the seeded 390 page the brief, the Next row and the question card end above 844 px.
- The merged-not-live task shows the grey wait and no answer box.
- The sidebar holds only Decisions, Epic and Notes.
- Every existing task-page behaviour still works from its new place.
- The gate is green.

---

## Slice 2: nothing orphaned (#20)

2A ships first, then 2B, each on its own branch and card (design § Nothing orphaned, Split and order). 2C is a
scoped follow-up. All build on slice 1's page.

## Slice 2A: runner progress on every task

**What the owner sees when it is live** (once `send_progress` is on in the owner's connector configs):
- on a task linked to an Orca item or a Kanban card, the brief's `Last` row reads the runner's newest line,
  `<time> · <who>: <text>`;
- the activity shows each runner line as a row tagged with the runner's name;
- `waiting_on` flips and runner status changes fold behind `Show sync changes (<n> hidden)`; PR and issue changes
  stay.

Until the switch is on, the page looks as in slice 1, except that the sync changes fold.

**Size:** medium (Worker, two connectors, a small web change). **Issues:** #20, done-when point 1.

**Migrations:** `0015_progress.sql`, expand-only:

```sql
create table progress (
  id integer primary key,
  item_id integer not null references items(id),
  ref text not null,
  at integer not null,
  by text not null,
  kind text not null check (kind in ('comment', 'report', 'result', 'blocked')),
  text text not null check (length(text) between 1 and 300),
  created_at integer not null,
  unique (item_id, ref)
);
create index progress_item_at on progress (item_id, at);
```

**Release order:**
1. Merge (CI applies 0015 and deploys the Worker that takes `progress`). The connectors in the same merge send it
   only with `send_progress = true`, off by default.
2. Fast-forward the owner's sync checkout (the sync runs the connectors from it).
3. Set `[orca] send_progress = true` and `[kanban] send_progress = true` in the owner's connector configs. A
   Worker older than step 1 refuses the unknown key (422 on the whole request), so this comes only after the
   deploy is live.
4. Transport (design § How fast a line reaches the task, pick c): on the owner's host, give the Kanban leg its
   own 5-minute no-agent job (`LOOPBOARD_SYNC_CONNECTORS=kanban`, as the Orca job does) and drop `kanban` from
   the 15-minute job's legs. Orca already runs every 5 minutes. This is a change in the owner's home repo, not
   in this repo. Check: two runs in a row, silent and rc 0, about 5 minutes apart.
5. Plain lines (design § Part A, Plain lines): each runner's instructions get the contract. Every progress
   comment, report subject, card result and block reason starts with one plain sentence for the owner, at most
   140 characters, with no ids, hashes, links or UTC times. The instructions live outside this repo (the Orca
   bot's and the Kanban workers' setup). The page shows that sentence as written; the connectors' rule cleans
   lines that don't follow it. Check: after a day, read the newest 20 stored lines and count how many the rule
   changed.

### Task 2A.1: Migration, model and ingest

**Files:**
- Create: `worker/migrations/0015_progress.sql`, `worker/tests/test_migration_0015.py`
- Modify: `worker/src/loopboard/model.py` (`ProgressIn`: `ref` 1-80, `at: datetime`, `by` 1-64, `kind` one of
  `comment`/`report`/`result`/`blocked`, `text` 1-300, stripped; `ItemIn.progress: list[ProgressIn] | None`,
  max 5), `worker/src/loopboard/ingest.py`, `docs/api.md` (the `progress` field)
- Test: `worker/tests/test_ingest.py`

**Rule:** after the item loop, outside the `skipped_older`/unchanged gates (as `_upsert_decisions` runs), when
any item carries `progress`, append one statement to the existing batch:
`insert or ignore into progress (item_id, ref, at, by, kind, text, created_at) select i.id, ... from
json_each(?) j join items i on i.source = ? and i.external_id = json_extract(j.value, '$.ext')`. It runs after
the item upserts in the same batch, so an item made in this request is found. No event rows. A payload with no
`progress` adds no statement.

- [ ] **Step 1: Failing tests:**
  - `test_0015_keeps_rows`: seed 0014 with items, apply 0015, compare
  - `test_ingest_stores_progress_lines`
  - `test_ingest_stores_a_line_once`: the same payload twice → one row per `(item, ref)`
  - `test_progress_text_capped_and_kind_checked`: 301 characters and an unknown kind → 422
  - `test_progress_on_new_item_in_same_request`
  - `test_ingest_budget_with_progress`: 100 items with 5 lines each stay within the existing cap (≤ 10 calls)
- [ ] **Step 2: Run** `cd worker && uv run --python 3.13 pytest -q tests/test_migration_0015.py tests/test_ingest.py`.
  Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the worker suite, including `test_api_doc.py`. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(worker): items carry the runner's progress lines (#20)`.

### Task 2A.2: Progress in the task's activity; sync changes fold

**Files:**
- Modify: `worker/src/loopboard/reads.py` (`task_detail`: one select of the task's progress lines,
  `select p.*, i.source, i.external_id from progress p join items i on i.id = p.item_id where i.task_id = ?
  order by p.at desc limit 200`, merged into `_activity` as rows of `type` `progress`; a `changes` argument,
  `default` or `all`; `sync_hidden` in the response), `worker/src/loopboard/routes/reads.py`
  (`GET /api/tasks/{key}?changes=all`), `docs/api.md`
- Modify (web): `web/src/types.ts` (`ActivityRow` gains `progress`), `web/src/activity.ts` (a progress row reads
  as the runner's text; `describeActivity` unchanged for the rest), `web/src/components/TaskActivity.tsx`
  (progress rows with the runner's name tag; `Show sync changes (<n> hidden)` at the foot loads `changes=all`)
- Test: `worker/tests/test_activity.py`, `web/src/components/TaskActivity.test.tsx`, `web/src/brief.test.ts`

**Sync change** (hidden by default): a `task.updated` whose payload changes only `waiting_on`; an `item.updated`
of an `orca` or `kanban` item whose payload keys are all in `status_category`, `raw_status`, `waiting_on`,
`blocked_reason`, `next_step`, `title`, `last_activity_at`. Every other event shows, including every
`github`/`github-issues` item change.

**Last:** `lastOf` (slice 1) keeps its rule over the default activity, so a progress line that is the newest row
becomes `Last`. Its text is `<who>: <text>`.

- [ ] **Step 1: Failing tests:**
  - `test_activity_includes_progress_rows_in_time_order`
  - `test_activity_hides_sync_changes_keeps_pr_changes`
  - `test_changes_all_shows_everything_and_counts_hidden`
  - `test_progress_text_is_redacted`: a token shape in a line reads `[redacted]`
  - `test_task_detail_cost_one_more_query_only_on_the_task_page` (`test_reads_cost.py`)
  - web: `test_progress_row_has_runner_tag`, `test_show_sync_changes_loads_all`,
    `test_last_is_newest_progress_line`
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the worker and web suites, lint and build. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: runner progress in the task's activity, sync changes folded (#20)`.

### Task 2A.3: The Orca connector reads the bot's comments and worker reports

**Files:**
- Modify: `connectors/src/loopboard_connectors/contract.py` (`Item.progress: list[dict] | None`, omitted when
  None like `body`), `orca.py`, `cli.py` (`[orca] send_progress`, checked like `send_body` in `body_flag`),
  `docs/connectors.md`, `connectors/config.example.toml`
- Test: `connectors/tests/test_orca.py`, fixtures under `connectors/tests/fixtures/orca/` (`show-<n>.json`,
  neutral data)

**Rules (with `send_progress` only):**
- **Allowlist:** add `bot item show <n> --json` and `bot item show <n> --after <event id> --json` (full match,
  `<n>` digits, the event id `e` + digits).
- **Which items:** open items whose `lastActivityAt` differs from the value kept in the connector's state file
  (the existing `cache` file gains a `progress` map: item number → `{last_activity, last_event}`). Others are not
  read again.
- **Lines:** `commented` events whose actor kind is `bot`, newest first, at most 5: `ref` = the event id,
  `at` = its time, `by` = the item owner's bot name, `kind` = `comment`, `text` = `plain_line(text)`.
- **`plain_line`** (new, `connectors/src/loopboard_connectors/plainline.py`, shared with Kanban; design § Part A,
  Plain lines):
  1. take the first paragraph (up to the first blank line), drop markdown emphasis (`**`, `__`) and leading `#`,
     `>` and `-`, and join its lines with a space;
  2. remove links with the brackets around them, ` as <hash>`, ` at <hash>` and bare hex hashes (7 to 40 characters with a
     digit), `ctx_<hex>`-style tokens, and `<hh:mm> UTC`;
  3. keep the first sentence (up to `. `, `! ` or `? `);
  4. cut to 140 at a word boundary with `…`. It returns `None` for an empty result, and the line is then
     skipped.
- **Reports:** on each worker item, `plain_line` of the dispatch link's `report.subject` (already in `bot item
  list`), as one line: `ref` = `report:<dispatch ref>`, `kind` = `report`, `at` = `settledAt`. The report body is
  never read.
- **Never read:** owner comments, event `data` other than `text`, attachments.
- **Docstring:** update the module docstring's free-text list.

- [ ] **Step 1: Failing tests:**
  - `test_orca_progress_only_with_send_progress`: off → payloads byte-for-byte as before
  - `test_plain_line_keeps_a_contract_sentence_unchanged`: "Sunday's Reel is ready and needs your OK by Sunday
    19:00." → the same
  - `test_plain_line_strips_ids_hashes_links_utc`: "Merged #236 as b4866d8 (admin override), live 10:35 UTC;
    smoke:prod PASSED." → "Merged #236 (admin override), live; smoke:prod PASSED."
  - `test_plain_line_first_sentence_cut_to_140`
  - `test_plain_line_empty_is_none`
  - `test_orca_bot_comments_use_plain_line`
  - `test_orca_owner_comments_never_sent`
  - `test_orca_report_subject_only`
  - `test_orca_reads_item_again_only_when_it_moved`
  - `test_orca_show_argv_allowlisted`
- [ ] **Step 2: Run** `cd connectors && uv run --python 3.13 pytest -q tests/test_orca.py`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the connector suite. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(connectors): Orca sends the bot's progress lines with send_progress (#20)`.

### Task 2A.4: The Kanban connector reads comments, results and block reasons

**Files:**
- Modify: `connectors/src/loopboard_connectors/kanban.py` (`read_events` also selects, for the listed cards,
  `task_comments` (`id`, `author`, `body`, `created_at`) and the payload `summary` of `completed` and
  `review_requested` events and `reason` of `blocked` events; `map_task` builds `progress`), `cli.py`
  (`[kanban] send_progress`), `docs/connectors.md`
- Test: `connectors/tests/test_kanban.py`, `connectors/tests/test_kanban_events_db.py`

**Rules (with `send_progress` only):** newest 5 of: comments (`ref` `comment:<id>`, `by` the author, `kind`
`comment`), completion and review summaries (`ref` `event:<id>`, `by` the card's assignee, `kind` `result`),
block reasons (`ref` `event:<id>`, `kind` `blocked`); every text goes through `plain_line`, as for Orca. `send_progress` needs
`events_db`: without it (the slow per-card path) the config is refused with
`[kanban] send_progress needs events_db`. Heartbeat notes stay for slice 4.

- [ ] **Step 1: Failing tests:**
  - `test_kanban_progress_only_with_send_progress`
  - `test_kanban_comments_and_summaries_newest_five`
  - `test_kanban_lines_use_plain_line`
  - `test_kanban_events_db_one_pass_still`: still one read-only query batch for all cards
  - `test_payload_omits_progress_when_none`
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the connector suite. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(connectors): Kanban sends comments, results and block reasons with send_progress (#20)`.

### Task 2A.5: Acceptance, screens and gate

- [ ] **Step 1:** `scripts/acceptance-local.sh`: one `orca` ingest with two `progress` lines, sent twice; assert
  the task view's activity has two progress rows and `sync_hidden` counts the flips.
- [ ] **Step 2:** Seed a local instance (Global Constraints) with an Orca item carrying five lines and several
  status flips; shoot the task page at 390, 1133 and 1440, light and dark.
- [ ] **Step 3:** Run the gate.

**Done when:**
- A seeded Orca-linked task shows its newest runner line in `Last`, each line as a tagged row, and the flips
  folded behind `Show sync changes`.
- Sending the same payload twice stores each line once.
- With `send_progress` off, both connectors' payloads are byte-for-byte what they were.
- Ingest stays within its D1 call cap; the task page read adds one query and the board reads none.
- The gate is green.

---

## Slice 2B: the project status page

**What the owner sees when it is live:** a project link opens the project's `Status` page (design § Part B;
mockups `loopboard-status-page-final-390.png` and `-1133.png`):
- a headline, `6 moving, 1 waits on you, 16 forgotten · 8 in Catalog`;
- **Needs you:** what waits on him (amber, with `Review` or `Answer`), then up to 3 tasks that claim to be in
  progress with nothing running (red ring, `Open`);
- **Update:** up to five plain sentences of what moved this week, newest first, each ending in its task key;
- **Forgotten:** one row per epic with forgotten work, a red `N forgotten` label and its oldest date, most
  first; a tap lists the tasks in place;
- one line: `7 not started · 7 parked epics · Board`.

**Size:** medium (one read route, one screen, a nav change). **Issues:** #20, done-when points 2 to 5.

**Migrations:** none. Every field comes from tasks, items, epics and 2A's `progress` table, and the threshold is
a constant.

**Release order:** one merge, after 2A is live. Before 2A's `send_progress` is on, the update falls back to link
changes (`<summary>: PR #228 merged`), so the page is honest either way.

### Task 2B.1: The status read

**Files:**
- Create: `worker/src/loopboard/status.py` (pure rules), `worker/tests/test_status.py`
- Modify: `worker/src/loopboard/reads.py` (`project_status(repo, *, project_key, now)`),
  `worker/src/loopboard/routes/reads.py` (`GET /api/projects/{key}/status`, scope `read`), `docs/api.md`
- Test: `worker/tests/test_reads_cost.py`

**Interfaces (`status.py`):**
- `FORGET_DAYS = 7`. `web/src/status.ts` mirrors it; `test_status.py::test_web_and_worker_share_forget_days`
  reads the TS file with a regex.
- `last_real_progress(task, items, line) -> int`: the newest of the line's `at` and the live links'
  `last_activity_at`; the task's `created_at` only when it has no live link. It never uses the task's own
  `last_activity_at`.
- `group(task, items, derived, line, now) -> "you" | "release" | "forgotten" | "moving" | "not_started"`: the
  design's table, first match wins.
- `nothing_running(task, items, derived, line, now) -> bool`: forgotten, `in_progress`, and no `orca` or `kanban`
  link in progress.
- `update_lines(rows, now, limit=5) -> (lines, more)`: moving tasks with a line or a link change in the last
  `FORGET_DAYS`, newest first. The text is the stored line, else `<summary>: <link change>`.
- `forgotten_by_epic(rows) -> [...]`: grouped by epic (`None` for no epic), sorted by count, then oldest.
- `headline(groups, forgotten) -> {...}`.

**Read (`reads.project_status`):** `load_tasks(project_id=..., open_only=True, with_parked=True)`, then drop the
mirror tasks of decisions (`ask_tasks.py`) and tasks of canceled epics. Then one select of the project's epic
titles, and one select of each task's newest progress line
(`row_number() over (partition by i.task_id order by p.at desc) = 1`). Parked-epic tasks are only counted.

- [ ] **Step 1: Failing tests:**
  - `test_groups_first_match_wins`: one case per row of the table, including merged-not-live never forgotten
  - `test_last_real_progress_ignores_task_field_edits`
  - `test_nothing_running_needs_in_progress_and_no_running_link`
  - `test_update_newest_five_one_per_task_with_more`
  - `test_update_falls_back_to_link_change_words`
  - `test_update_skips_forgotten_and_not_started`
  - `test_forgotten_by_epic_sorted_by_count_then_oldest_no_epic_included`
  - `test_headline_top_epic_and_empty_groups`
  - `test_mirror_tasks_and_canceled_epics_left_out`
  - `test_status_cost`: at most 6 queries for a project of 300 tasks
  - `test_web_and_worker_share_forget_days`
- [ ] **Step 2: Run** `cd worker && uv run --python 3.13 pytest -q tests/test_status.py tests/test_reads_cost.py`.
  Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the worker suite, including `test_api_doc.py`. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(worker): project status read with the forgotten rules (#20)`.

### Task 2B.2: The Status screen

**Files:**
- Create: `web/src/screens/ProjectStatus.tsx`, `web/src/screens/ProjectStatus.test.tsx`, `web/src/status.ts`
  (`FORGET_DAYS`, the headline words, date words)
- Modify: `web/src/nav.ts` (screen `status`, `#/status?project=<KEY>`), `web/src/App.tsx`, `web/src/types.ts`,
  a `projectStatus.css` next to the screen (or `taskDetail.css` if slice 1's panel classes live there)

**Layout** (design § Part B; the mockups):
- Text in the app's size: body 15 px, secondary 14 px, small notes 13 px, section labels 13 px, title 22 px
  (24 px wide).
- Every section is in slice 1's panel style. Amber appears only on what waits on the owner; the forgotten
  label is the heartbeat's red ringed dot.
- **Phone order:** headline, Needs you, Update, Forgotten, the rest line.
- **Wide (container 840 px or wider):** two columns. Left: Update. Right: Needs you, Forgotten, the rest line.
- **Empty states:** `Nothing needs you`, `Nothing moved this week`, `Nothing is forgotten`.

- [ ] **Step 1: Failing tests:**
  - `test_headline_names_counts_and_top_epic`
  - `test_needs_you_amber_only_on_waits_on_you`
  - `test_nothing_running_row_has_red_mark_and_open`
  - `test_update_lines_link_their_task`
  - `test_forgotten_rows_show_label_and_expand_in_place`
  - `test_rest_line_links`
  - `test_empty_states`
  - `test_wide_two_columns_phone_one`
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the web suite, lint and build. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(web): project status page (#20)`.

### Task 2B.3: Navigation: a project opens its Status

**Files:**
- Modify: `web/src/components/Sidebar.tsx` (the project row links to `status`), `web/src/components/BottomNav.tsx`
  (the Projects sheet's project rows likewise). `Board` on the page links to the Epics board.
- Test: `Sidebar.test.tsx`, `BottomNav.test.tsx`

The Tasks board and its `No epic` lane, Stalled and the Epics board stay as they are (design, open pick).

- [ ] **Step 1: Failing tests:** `test_project_link_opens_status`, `test_projects_sheet_opens_status`,
  `test_status_board_link_opens_epics_board`.
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full gate. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(web): a project opens on its status page (#20)`.

### Task 2B.4: Screens and gate

- [ ] **Step 1:** Seed a local instance with one project of about 30 open tasks:
  - in epics and without;
  - one waiting on the owner with an open PR;
  - one in progress with no run linked and an old `created_at`;
  - six Orca-linked with progress lines from this week;
  - sixteen with nothing for weeks (back-dated through the ingest's `last_activity_at` on their links);
  - five in a parked epic.
- [ ] **Step 2:** Shoot `#/status?project=<P>` at 390, 1133 and 1440, light and dark. Log the first-screen text
  lines and confirm no element sits past the frame edge.
- [ ] **Step 3:** Run the gate.

**Done when:**
- The headline, Needs you, Update and Forgotten match the seeded groups.
- Forgotten rows are per epic with the red label, most first, and a tap lists their tasks.
- An Orca-linked task's update line is its stored first sentence; a task without lines shows its link change.
- The project link opens the page.
- The status read stays within its query cap.
- The gate is green.

---

## Slice 2C (follow-up): push progress on the event

Named here, so its scope is fixed. It gets its tasks once 2A is live and the owner picks push (design § How fast
a line reaches the task, option b).

**What the owner sees when it is live:** a bot's comment on an Orca item, or a Kanban card's result or block
reason, shows on the task about 5 to 10 seconds after the runner records it. An open page shows it when its tab
regains focus. The timed syncs keep running as the backup. Kanban comments and Orca worker reports still arrive by
sync.

**Size:** small in this repo, medium overall.

**Pieces:**
- **This repo, connectors:** `loopboard sync orca --item <n>` and `loopboard sync kanban --card <id>`. Each
  builds the same payload as the full sync for one record and posts it to `/api/ingest` with the same token and
  config. It is idempotent, so it may race the timed sync. Tests: argv allowlisted; payload equal to the full
  sync's entry for that record; no other record read.
- **This repo, web:** refetch the task view and 2B's status page on `visibilitychange` to
  visible. Test: a focus event triggers one fetch.
- **This repo, Worker:** nothing. No new route, token scope or Access path: `/api/ingest` already has its bypass
  app, and each source already has its ingest token.
- **Owner's home repo (outside this repo):**
  - a Hermes plugin subscribed to `kanban_task_completed` and `kanban_task_blocked`, which starts the one-card
    sync detached and never blocks the hook (debounce 10 s per card);
  - a `post_tool_call` hook in the Orca bot's Hermes profile, matching the item comment and status calls, which
    starts the one-item sync the same way.
- **Release:** merge, fast-forward the sync checkout, install the plugin and the hook, then restart the gateway
  and the bot's session (the owner's OK for each restart).

**Done when:** a seeded comment and a seeded card completion each reach the task within 30 seconds with the timed
syncs paused, and a second run of the timed sync adds no duplicate line.

---

## Slice 3: the nudge

**What the owner sees when it is live:** a nudge box under the question, or in its place when no question is
open. A sent nudge appears in the activity as a `You` row, then `Delivered <time>`, then
`<agent> acted <time>` with the agent's reply. Send back and Ask for revision are gone; Merge and Close stay on
the PR row.

**Size:** medium. **Issues:** closes #17. Its point 3 (the question inside the thread) is replaced by the
question card at the top plus the activity row `<agent> asked <code> (answer box above)`, which is the owner's
pick of layout.

**Migrations:** `0016_comment_kind.sql`, expand-only. It rebuilds `runner_messages` with `comment` added to the
`kind` check, keeping every row and id, exactly as `0012_validate.sql` did. No table references
`runner_messages`.

**Runner side (outside this repo; must be live before the flag is on):**
- **Delivery:** the runner renders a `comment` as one turn to the agent that owns the target: the owner's
  words, the task key and summary, and "answer or act on it, then reply with the reply command".
- **`delivered` ack:** sent when the turn is queued.
- **`acted` ack:** sent when the agent replies (with `reply`), or when the agent's record moves after delivery.
- **An older runner** would treat an unknown kind as a send-back, which is wrong. That is why the Worker gates
  the kind behind a variable.

**Release order:**
1. Merge (CI applies 0016 and deploys; `NUDGE_ENABLED` unset, so `comment` is refused and the box stays
   hidden).
2. Ship the runner change and restart what loads it.
3. Set `NUDGE_ENABLED = "true"` in the private Worker config and its CI copy, then redeploy.

### Task 3.1: Migration and model

**Files:**
- Create: `worker/migrations/0016_comment_kind.sql`, `worker/tests/test_migration_0016.py`
- Modify: `worker/src/loopboard/runner_queue.py` (`KINDS`, `OWNER_KINDS` add `comment`; `NEEDS_TEXT` add
  `comment`)

- [ ] **Step 1: Failing tests:**
  - `test_0016_keeps_every_message_row_and_id`: seed 0015, insert messages of every kind, apply 0016, compare
    rows
  - `test_0016_accepts_comment_and_refuses_unknown`
- [ ] **Step 2: Run** `cd worker && uv run --python 3.13 pytest -q tests/test_migration_0016.py`. Expected:
  FAIL.
- [ ] **Step 3: Write the migration** as a copy of 0012's rebuild with the new check, keeping the three
  indexes.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat(worker): runner queue takes a comment kind (#17)`.

### Task 3.2: The route, the flag and the activity context

**Files:**
- Modify: `worker/src/loopboard/routes/runners.py` (`MessageIn.kind` adds `comment`),
  `worker/src/loopboard/app.py` (`nudge_enabled` app state from Worker var `NUDGE_ENABLED`; `/api/health`
  returns `nudge_enabled`), `worker/src/loopboard/reads.py` (`_activity_context` also selects `delivered_at`,
  `acted_at`, `reply` and returns them in `message`), `docs/api.md` (the `comment` kind,
  `nudge_enabled`), `docs/design-runner-queue.md` (the new kind in Data and Rules)
- Test: `worker/tests/test_runner_queue.py`, `worker/tests/test_activity.py`

**Rules:**
- **The flag:** while `NUDGE_ENABLED` is not `"true"`, `POST /api/tasks/{key}/messages` with `comment` →
  409 `nudge_off`.
- **Who may send:** only a human principal may send (as for the other kinds).
- **Routing:** `owner_of`. `tracked_only` → 409 `tracked_only`; no runner → 409 `no_runner`.
- **Text:** 1 to `TEXT_MAX` characters, required.

- [ ] **Step 1: Failing tests:**
  - `test_comment_refused_while_nudge_off`
  - `test_comment_queues_to_the_owning_runner`: Orca and Kanban owners
  - `test_comment_needs_text`
  - `test_comment_on_tracked_only_task_is_refused`
  - `test_agent_token_cannot_comment`
  - `test_health_reports_nudge_enabled`
  - `test_activity_message_carries_delivery_and_reply`
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the worker suite, including `test_api_doc.py` and `test_reads_cost.py`. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(worker): owner comments reach the agent behind NUDGE_ENABLED (#17)`.

### Task 3.3: The nudge box

**Files:**
- Create: `web/src/components/NudgeBox.tsx`, `web/src/components/NudgeBox.test.tsx`, `web/src/nudgeFlag.ts`
  (reads `nudge_enabled` from `/api/health`, like `answerFlag.ts`)
- Modify: `web/src/screens/TaskDetail.tsx`, `web/src/components/RunnerQueue.tsx` (drop `send_back` and
  `revise` from the task actions; keep `merge`, `send_back` and `close` on the review PR row and `validate`
  and `cancel` in Details), `web/src/runnerQueueCopy.ts`, `web/src/components/TaskActivity.tsx`

**Copy (pinned):**
- **Heading:** `NUDGE <AGENT>` (large box only).
- **Placeholder:** `Ask for a change, add context…` (large) or `Nudge <agent>…` (one line).
- **Button:** `Send`.
- **Hint:**
  - agent working: `<agent> is working: it reads this on its next step. Shows Delivered, then Acted.`
  - otherwise: `Goes to <runner> (<target>). Shows Delivered, then Acted.`
  - no run active: `No agent is working: a nudge reopens <agent>'s record.`
- **Refusals:** the existing `QUEUE.refused` texts, plus `nudge_off`: `Nudges are not switched on yet.`

**Activity:**
- A `task.message_queued` row of kind `comment` renders as `You` + text, with `Delivered <time>` and
  `<agent> acted <time>` marks under it from its `message` fields.
- The agent's `reply` renders as its own row tagged with the agent's name, at the acted time.
- The separate `task.message_delivered` / `task.message_acted` rows of a comment are not shown twice.

- [ ] **Step 1: Failing tests:**
  - `test_nudge_box_hidden_while_nudge_off`
  - `test_nudge_box_one_line_under_question_and_large_without`
  - `test_send_queues_a_comment_and_clears`
  - `test_refusal_text_shows_in_hint_place`
  - `test_comment_row_shows_delivered_acted_and_reply`
  - `test_send_back_and_revise_gone_merge_close_stay_on_pr_row`
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the web suite, lint and build. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(web): nudge box replaces Send back on the task page (#17)`.

**Done when:**
- With `NUDGE_ENABLED` unset, the task page and the API behave exactly as before the slice (the owner's rule for
  this build): the actions panel keeps Send back and Ask for revision, and `/api/health` carries no
  `nudge_enabled` key. Only a `comment` is refused (409 `nudge_off`). With it set, the nudge box replaces Send back
  and Ask for revision; Merge, Send back and Close stay on the PR row, and Ask to validate and Cancel move into
  Details.
- With it set locally (`pywrangler dev ... --var NUDGE_ENABLED:true`), a nudge from the seeded task shows
  queued.
- An ack posted with a local runner token (minted with `make_token.py --scopes runner:orca`;
  `POST /api/runners/orca/messages/<id>/ack`, `delivered`, then `acted` with a `reply`) shows `Delivered`,
  `acted` and the reply row.
- Screens at 390 and 1133 are taken.
- The gate is green.

---

## Slice 4: the heartbeat

**What the owner sees when it is live:** the marker in the brief reads `Working` (green, beat under an hour
old), `Quiet <age>` (red, active but silent for over an hour) or `Not working` (grey). Under the PR bar,
`<agent> · beat 2 min ago · "<note>"` says when the agent last beat. Tasks with no agent show no marker.

**Size:** large. **Issues:**
- **#7:** covers its "stalled or actually working" part for agent runs. The "Waiting: <what> until <when>"
  label for scheduled waits stays open.
- **#9:** covers "an agent works but the card looks idle" for Kanban and Orca runs. Orca item comments stay
  out (see Later).

**Migrations:** `0017_item_beat.sql`, expand-only: `alter table items add column beat_at integer;` and
`alter table items add column beat_note text check (beat_note is null or length(beat_note) <= 120);`.

**Release order:**
1. Merge (CI applies 0017 and deploys the Worker that accepts `beat_at` and `beat_note`). The connectors in
   this same merge send them only with `send_beat = true`, which is off by default.
2. Set `[kanban] send_beat = true` and `[orca] send_beat = true` in the owner's connector config. A Worker
   older than this release refuses the unknown keys (422), so switch them on only once it is live.

### Task 4.1: Migration, model and ingest

**Files:**
- Create: `worker/migrations/0017_item_beat.sql`, `worker/tests/test_migration_0017.py`
- Modify: `worker/src/loopboard/model.py` (`ItemIn.beat_at: datetime | None`, `beat_note: str | None`, max 120,
  stripped), `worker/src/loopboard/ingest.py` (write both in the existing item upsert statement; a null
  `beat_at` keeps the stored one only when the item is still `in_progress`, else clears it),
  `docs/api.md` (ingest fields)
- Test: `worker/tests/test_ingest.py`

- [ ] **Step 1: Failing tests:**
  - `test_0017_keeps_rows`
  - `test_ingest_stores_beat`
  - `test_ingest_clears_beat_when_run_ends`
  - `test_ingest_budget_with_beats`: the 100-item cap unchanged
  - `test_beat_note_capped_at_120`
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the worker suite. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(worker): items carry the agent's last heartbeat (#7, #9)`.

### Task 4.2: The derived agent state

**Files:**
- Create: `worker/src/loopboard/heartbeat.py`, `worker/tests/test_heartbeat.py`
- Modify: `worker/src/loopboard/reads.py` (`task_view` adds `agent_state` from the items it already has; no
  query), `web/src/brief.ts` (`agentMarker` reads `agent_state` when present, else the slice-1 rule),
  `web/src/components/AgentMarker.tsx`
- Test: `web/src/brief.test.ts`, `web/src/components/AgentMarker.test.tsx`

**Interfaces:**
- `BEAT_FRESH_SECONDS = 3600` in `heartbeat.py`, mirrored as `BEAT_FRESH_SECONDS` in `web/src/brief.ts`.
  `worker/tests/test_heartbeat.py::test_web_and_worker_share_the_threshold` reads the TS file with a regex and
  fails if the two drift.
- `agent_state(items, now) -> dict | None`, over live links with source `kanban` or `orca`:
  - none → `None`;
  - any `in_progress` with `beat_at >= now - BEAT_FRESH_SECONDS` →
    `{"state": "working", "agent", "beat_at", "note"}`;
  - any `in_progress` → `{"state": "quiet", "agent", "beat_at"}`, where `beat_at` is the newest beat or
    null;
  - else → `{"state": "not_working", "agent", "beat_at"}`, where `beat_at` is the newest beat or
    `last_activity_at`.
  - `agent` comes from the item's `waiting_on`/`owner` (`agent:<x>` → `<x>`).
- **Marker words:** `Working`, `Quiet <age>` (age since `beat_at`, or `no beat` when null), `Not working`.
- **Notes:**
  - working: `<agent> · beat <age> ago · "<note>"` (the quote part only with a note);
  - quiet: `<agent> · last beat <age> ago`;
  - not working: `<agent> stopped · last beat <time>`.

- [ ] **Step 1: Failing tests:**
  - `test_working_quiet_not_working_none`
  - `test_paperclip_link_never_makes_working`
  - `test_newest_beat_wins_across_two_runs`
  - `test_web_and_worker_share_the_threshold`
  - web: `test_marker_words_and_colours`, `test_quiet_is_red_not_amber`
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the worker and web suites. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: working, quiet and not working from the agent's heartbeat (#7, #9)`.

### Task 4.3: Connectors send the beat

**Files:**
- Modify: `connectors/src/loopboard_connectors/contract.py` (`Item.beat_at`, `Item.beat_note`, omitted when
  None, like `body`), `kanban.py`, `orca.py`, `cli.py` (`send_beat`, default false, for `[kanban]` and
  `[orca]`, checked like `send_body` in `body_flag`), `docs/connectors.md`
- Test: `connectors/tests/test_kanban.py`, `connectors/tests/test_orca.py`

**Kanban:**
- **Beat time:** with `send_beat`, `beat_at` is the newest event of kind `heartbeat`, for cards with status
  `running`. The events are already read (`read_events` or `kanban show --json`).
- **Beat note:** the SQL selects `payload` for `heartbeat` events as well, and keeps only its `note` (a
  string, cut to 120 characters). It is sent as `beat_note`.
- **Other cards:** no beat.

**Orca:**
- **When:** with `send_beat`, for each dispatch with state `working`, the connector runs
  `orchestration worker-show --dispatch <ref> --json` on every sync. That call is already allowed; cache only
  settled dispatches.
- **Beat:** `liveness == "live"` → `beat_at` = the collection time, `beat_note` = the dispatch title (cut to
  120). Any other liveness → no beat for that dispatch. The worker item gets it, and so does its Orca item.
- **Free text:** no other free text is read.

- [ ] **Step 1: Failing tests** (replay fixtures with neutral data):
  - `test_kanban_beat_only_with_send_beat`
  - `test_kanban_beat_note_cut_to_120`
  - `test_orca_beat_only_with_send_beat`
  - `test_orca_beat_needs_live_liveness`
  - `test_orca_settled_dispatch_uses_cache`
  - `test_payload_omits_beat_when_none`
- [ ] **Step 2: Run** `cd connectors && uv run --python 3.13 pytest -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat(connectors): Kanban and Orca send the agent's heartbeat with send_beat (#7, #9)`.

**Done when:**
- A seeded task with a running Kanban card beating 2 minutes ago reads `Working` with its note.
- A seeded task with no beat for 2 hours reads `Quiet 2 h` in red.
- A seeded task whose card is done reads `Not working`.
- A seeded task with only an issue shows no marker.
- With `send_beat` off, the connector payloads are byte-for-byte what they were.
- The gate is green.

**As built (differences from this slice's text and the design, pending the owner's OK):**
- **An active run also waits on its agent** (`in_progress` and `waiting_on` `agent:*`). A live dry run showed
  the text's rule (any `in_progress` agent link) reading 24 open tasks red `Quiet`, every one an Orca item
  parked on a timer, an outage or the owner (`waiting`, stored waiting on `source:orca`).
- **The Orca beat is the worker's last activity** (`worker-show` `lastActivity`, or now while it waits on its
  own background command), not the collection time: Orca reports an idle terminal as `live`.
- **A settled Orca dispatch beats at its `settledAt`** (no read, no note), so a stopped run says when it
  stopped. **The Kanban note** is the newest note of the card's current run (since its newest `claimed`),
  sent only while the card runs; a stopped card keeps its last beat without a note.
- **No stored beat, no state:** a task whose agent links never beat has no `agent_state`, and the page keeps
  the links-only `Running` / `Not running` marker, so with `send_beat` off every read is as before.
- **A `working` state goes `Quiet` in the browser** when a page left open passes the threshold.

---

## Slice 5: board cards and Needs you rows in F

**What the owner sees when it is live:**
- **Board cards:** the key, a small amber dot when the task waits on him, and the heartbeat marker on the top
  line; the title; the goal in up to 3 lines (as today, from #14); then three facts: PRs (bar and `m/n live`),
  Next (who and what) and Last (age and the newest link's change).
- **Needs you rows:** each opens with a grey strip naming the task, its PR bar and its marker, then the
  question and `Answer`.
- **The release roll-up row:** `<n> merged, waiting for the release`.

**Size:** medium. **Issues:**
- **#18:** closes it, with slice 1 (board card and Needs you row).
- **#14:** kept, not replaced. The 3-line goal stays on the card, above the new facts (design § The board
  card).

**Migrations:** none. **Release:** one merge.

### Task 5.1: Per-state PR counts and card facts in the task view

**Files:**
- Modify: `worker/src/loopboard/reads.py` (`task_view` adds `pr_counts`, `last_change`, `next_hint` and
  `reply_code`, all from rows already loaded), `docs/api.md` (task view fields)
- Test: `worker/tests/test_reads.py`, `worker/tests/test_reads_cost.py`

**Interfaces:**
- **`pr_counts`:** `{"live": n, "merged": n, "you": n, "checks": n, "agent": n, "draft": n}` over the task's
  live `github` links, with the same first-match rules as `prTag` (slice 1). Closed unmerged PRs are not
  counted.
- **`last_change`:** `{"at": ts, "text": str}` from the live link with the newest `last_activity_at`. The
  text is the link's short ref (`PR #<n>`, `card <id>`, `Orca #<n>`) plus its state word (`merged`, `live`,
  `in review`, `running`, `done`, `blocked`). It is `null` with no links. If slice 2B already built the same rule,
  reuse it.
- **`next_hint`:** the `next_step` of the newest open `orca`/`kanban` link with text, else `null`.
- **`reply_code`:** the task's own, already a column.
- **Mirror:** `web/src/brief.ts` gets `prBarFromCounts(pr_counts)` and `nextOfView(view)`, which reuse the
  slice-1 rules on these fields. `worker/tests/test_reads.py::test_pr_counts_match_web_tags` checks the tag
  order against `brief.ts` by regex.

- [ ] **Step 1: Failing tests:**
  - `test_pr_counts_by_state`
  - `test_last_change_newest_link`
  - `test_next_hint_from_running_agent_link`
  - `test_board_cost_unchanged_with_pr_counts`
  - `test_pr_counts_match_web_tags`
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the worker suite. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(worker): task view carries PR counts, last change and next hint (#18)`.

### Task 5.2: The board card

**Files:**
- Modify: `web/src/components/TaskCard.tsx`, its tests (`TaskCard.test.tsx`, `TaskCard.board.test.tsx`,
  `TaskCard.quiet.test.tsx`), `web/src/screens/TasksBoard.tsx` (the legend under the board).
  `web/src/components/CardGoal.tsx` stays as it is.

**Layout:**
- **Top line:** the key, a spacer, the amber dot (only with `waits_on_you`, `title="Question waits on you"`),
  then `AgentMarker` at 11 px.
- **Title:** two lines at most.
- **Goal:** `CardGoal`, unchanged: up to 3 lines, the whole goal on hover or long press, and no line when the
  task has no goal.
- **Facts** (`dl`, 42 px labels), under the goal:
  - `PRs`: the bar and `<live>/<n> live`; `issue only` with a `github-issues` link and no PRs; `no PRs`
    otherwise.
  - `Next`: who in bold (amber `You`) and the what, cut to one line.
  - `Last`: `<age> · <last_change.text>`.
- **Legend:** `Working: a beat in the last hour` · `Quiet: running, no beat for over an hour` ·
  `Not working: the agent stopped` · `No marker: no agent linked`.

- [ ] **Step 1: Failing tests:**
  - `test_card_top_line_dot_only_when_on_you`
  - `test_card_facts_prs_next_last`
  - `test_card_issue_only_and_no_prs`
  - `test_goal_stays_above_facts`: title, then goal, then the `PRs`, `Next` and `Last` rows, in that order
  - `test_board_legend`
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.** Keep the existing quiet-board rules (`in_backlog`, `waits_on_you`) untouched.
- [ ] **Step 4: Run** the web suite. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(web): board cards in design F (#18)`.

### Task 5.3: Needs you rows

**Files:**
- Modify: `web/src/screens/NeedsYou.tsx` and its tests; `worker/src/loopboard/reads.py` (task rows of
  `needs_you` carry the task's `pr_counts` and `agent_state`, from rows `_needs_you_rows` already loads)
- Test: `worker/tests/test_reads.py` (`test_needs_you_task_row_carries_pr_counts`)

**Layout:**
- **Task row:**
  - **Strip:** a grey strip with the PR bar, the task's short title in bold, `· <live>/<n> live`, and the
    marker on the right.
  - **Body:** the code, asker and time in amber 12 px, the question in 15 px weight 600, and `Answer`.
- **Release row:**
  - **Strip:** purple segments, `<project> release` and `· 0 of <n> live`.
  - **Body:** `Release · oldest merged <date>` over `<n> merged, waiting for the release`, and `Review`.
- **Subtitle:** `Answer opens the task at its question`.

- [ ] **Step 1: Failing tests:**
  - `test_task_row_strip_and_question`
  - `test_release_row_strip_and_review`
  - `test_answer_opens_task_at_question`
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full gate. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(web): Needs you rows in design F (#18)`.

**Done when:**
- Board screens at 1133 and 1440 show a column of five seeded cards, each with its goal above the facts and
  with markers in each state. Log each card's height: a card with a 3-line goal and a 2-line title stays
  near 204 px, as in the mockup.
- Needs you at 390 shows two task rows and a release roll-up row.
- The board and Needs you D1 call counts are unchanged.
- The gate is green.

---

## Later (named, not planned)

- **Runner-written lines through a runner route:** slice 2C pushes through the connectors' one-record sync. A
  runner write route with runner tokens and a new event kind would let any runner write a line with no connector.
- **The owner's own Orca comments as `You` rows** in the activity.
- **Orca items with no project** stay in Unfiled only (no project's status page holds them).
- **The epic page in F, with the same Next rule (#10):** writing goals and descriptions to a standard (#13)
  makes the What row useful on every task.
