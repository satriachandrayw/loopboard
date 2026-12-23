# Lifecycle Evidence Implementation Plan

Status: done, 12 Dec 2026 (90ef7dd, fd79718, 9cc7fd0, 5bd16f8, 15c9993).

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every open task shows the evidence its stage needs (tracker issue, design and plan notes, the running agent, a pull request or artifact) and where it is missing: on the task page, as a chip on board cards, in a new Inbox › Evidence tab and through `GET /api/evidence` and the MCP tool `get_evidence_gaps`.

**Architecture:** One pure module `worker/src/loopboard/evidence.py` decides the stage and the missing rules from data the reads already load (derived status, parked flag, linked items) plus the new `doc_links` table. Doc links get their own write route under a new `docs` scope, never `/api/ingest`. Nothing is refused or sent: the Worker only records and shows.

**Tech Stack:** Python 3.13 FastAPI on Cloudflare Workers + D1 (pytest, fake D1 in `worker/tests/fakes/`); React 19, TypeScript 7, Tailwind 4, shadcn/ui, lucide (vitest + jsdom).

**Spec:** `docs/design-lifecycle-evidence.md`. The plan follows the design's recommended answers to Q1-Q5; each task that one of them changes says what flips. Record the baseline counts (`cd worker && uv run --python 3.13 pytest -q`, `cd web && npx vitest run`) before Task 1.

One plan, one card: the data model and its screens ship in one release.

## Global Constraints

- Records only: no route refuses, delays or changes a write, an ingest or a status because of evidence; the Worker sends no message and calls no source.
- Stages (pinned): `backlog` = open and `parked`; `ready` = derived `todo`; `in_progress`; `review` (includes `merged_not_live` and `awaiting_confirmation`); `done`/`canceled` = no checks.
- Rules, in this order everywhere (`RULES`): `tracker`, `design`, `plan`, `agent`, `pr`, `artifact`. Durable: `tracker` from backlog on, `design`/`plan` from ready on. Live: `agent` only in in_progress, `pr`/`artifact` only in review.
- Evidence (pinned): `tracker` = a linked item of source `github-issues` with `filing != 'ignored'`; `design`/`plan` = a doc link of that role on the task or its epic; `agent` = a linked item with `filing != 'ignored'`, `status_category` in `backlog, todo, in_progress, blocked, review`, and source `kanban`, `paperclip` (not an `external_id` starting `approval:`, which is an ask) or `orca` (Q2 b: any `orca` id; Q2 a would require a `/` in the `external_id`); `pr` = a linked `github` item, not canceled, not ignored; `artifact` = a doc link with role `artifact` on the task.
- Small work (Q3 b): a task of type `bug` needs only `plan` at ready and later.
- Work kind: `tasks.work_kind` (`code`, `other`, null). Null → `code` when the task has any `github` link, else unknown. Review needs `pr` for code, `artifact` for other, either for unknown; an unknown task missing both reports the single rule `pr_or_artifact`.
- Exemptions: tasks with `reply_code` (decisions) get no evidence at all (`evidence_missing: []`, `evidence: null`); owner `human:<login>` skips `agent` (`owner_work`); a project with no `github`/`github-issues` item skips `tracker` (`no_repo`); with Worker var `EVIDENCE_SINCE` set (epoch seconds), a task with `created_at` < it skips `tracker`, `design`, `plan` (`before_rules`, Q1 b; unset = no task skips).
- Copy (pinned, UI and API `label`): `tracker` "No tracker issue linked"; `design` "No design note linked"; `plan` "No plan note linked"; `agent` "No agent linked to the running work"; `pr` "No pull request linked"; `artifact` "No artifact linked"; `pr_or_artifact` "No pull request or artifact linked"; `owner_work` "Done by the owner: no agent needed"; `no_repo` "This project has no repo: no tracker issue needed"; `before_rules` "Created before the evidence rules". Board chip `N missing`. Inbox tab `Evidence`; empty state `Every open task has its evidence.`
- Doc links: `kind` `note` (ref ends in `.md`, no leading `/`, no `..` segment) or `url` (`http://`/`https://`); `ref` 1-500; `title` 1-200; `role` in `design, plan, artifact, adr, research, other`; at most 20 links per PUT; unique `(subject_type, subject_id, role, ref)`.
- Migration `worker/migrations/0007_lifecycle_evidence.sql`, expand-only (applies before the code ships): new table, one nullable column, a copy of the epic URL columns; nothing dropped or rebuilt.
- D1 budget: the ingest path never loads doc links: `worker/tests/test_ingest.py`'s 100-item cap (≤ 10 calls) stays unchanged and green. Reads that show evidence add at most two selects (doc links of the listed tasks and their epics; project ids that have a repo).
- Every new `/api/*` route gets a `### METHOD /path` heading in `docs/api.md` (`worker/tests/test_api_doc.py`).
- Neutral names only (`DEMO`, `owner`, `acme/app`). No push, no deploy, no remote migration, no token minting.
- UI: widths in explicit px; the chip is muted (never amber, never the stalled red); query duplicated text within its region.
- Gate: `bash scripts/test.sh` green and `bash scripts/acceptance-local.sh` prints `ACCEPTANCE PASS`.

## Review Focus

- A task whose only link is ignored, or canceled at the source, has no evidence from it: `tracker` and `agent` stay missing (Task 2 `test_ignored_and_canceled_links_are_not_evidence`).
- An epic-level design and plan satisfy every task of that epic, and a task with no epic never reads another epic's docs (Task 2 `test_epic_docs_count_for_its_tasks`, Task 4 `test_task_detail_epic_docs`).
- Ingest stays within its D1 budget and changes no output once doc links exist (Task 4 `test_ingest_budget_with_doc_links`).
- A writer's PUT never touches another writer's links on the same task (Task 3 `test_put_replaces_only_own_links`).
- Decision tasks never show in the Evidence tab or carry a chip, even when parked or in progress (Task 2 `test_decision_task_has_no_evidence`, Task 4 `test_evidence_route_skips_decisions`).

---

### Task 1: Migration 0007 and the model

**Files:**
- Create: `worker/migrations/0007_lifecycle_evidence.sql`
- Modify: `worker/src/loopboard/model.py`
- Test: `worker/tests/test_migration_0007.py`, `worker/tests/test_model.py`

**Interfaces:**
- Produces: table `doc_links(id integer primary key autoincrement, subject_type text not null check (subject_type in ('epic','task')), subject_id integer not null, kind text not null check (kind in ('note','url')), ref text not null, title text not null, role text not null check (role in ('design','plan','artifact','adr','research','other')), added_by text not null, added_at integer not null, unique (subject_type, subject_id, role, ref))`, index on `(subject_type, subject_id)`; column `tasks.work_kind text check (work_kind is null or work_kind in ('code','other'))`.
- Produces in `model.py`: `DOC_ROLES`, `DOC_KINDS`, `WORK_KINDS = ("code", "other")`, `class DocLinkIn(BaseModel)` (`kind`, `ref`, `title`, `role`; `extra="forbid"`, stripped strings, the ref rules of Global Constraints), `class DocLinksPut(BaseModel)` (`subject` matching a task or epic key, `links: list[DocLinkIn]` max 20), `TaskPatch.work_kind: Literal[WORK_KINDS] | None`.

- [ ] **Step 1: Write the failing tests**

`test_migration_0007.py`, seeded like `tests/test_migration_0004.py` (`seeded_0001`, then `apply_migrations(upto="0006_decision_context.sql")`):
- `test_0007_keeps_every_existing_row`: row counts and full rows of `projects, epics, items, tasks, events, relations, decisions` equal before and after `apply_migrations(upto="0007_lifecycle_evidence.sql")`, apart from the new `work_kind` key (null on every task).
- `test_0007_copies_epic_urls`: an epic with `spec_url = "https://acme.test/spec"`, `plan_url = "https://acme.test/plan"`, `home_url = "https://acme.test/home"` gets three `doc_links` rows (`subject_type 'epic'`, `kind 'url'`, roles `design`, `plan`, `other`, `title` equal to the URL, `added_by 'migration'`); an epic with all three null gets none.
- `test_0007_doc_link_checks`: inserting role `'idea'`, kind `'file'` or a duplicate `(subject_type, subject_id, role, ref)` raises.

`test_model.py`:
- `test_doc_link_refs`: `note` refs `designs/Checkout - Design.md` ok; `/etc/x.md`, `a/../b.md`, `notes/x.txt` refused; `url` refs `https://acme.test/a` ok, `ftp://x` refused; a `title` of 201 characters refused; 21 links refused.
- `test_task_patch_work_kind`: `code`, `other`, null accepted; `docs` refused.

- [ ] **Step 2: Run them and see them fail**

Run: `cd worker && uv run --python 3.13 pytest -q tests/test_migration_0007.py tests/test_model.py`
Expected: FAIL (no migration file, no `DocLinkIn`).

- [ ] **Step 3: Write the migration and the model classes**

The copy is three `insert into doc_links ... select ... from epics where <col> is not null and trim(<col>) != ''` statements with `added_at = cast(strftime('%s','now') as integer)`. Older `test_migration_*` tests that read the board after `apply_migrations(upto=...)` keep working because no read joins `doc_links` until Task 4; Task 4 adds `db.apply_migrations()` where they break.

- [ ] **Step 4: Run them and see them pass**

Run: `cd worker && uv run --python 3.13 pytest -q tests/test_migration_0007.py tests/test_model.py`
Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat(worker): doc links table and task work kind (migration 0007)"`

---

### Task 2: The evidence rules

**Files:**
- Create: `worker/src/loopboard/evidence.py`
- Test: `worker/tests/test_evidence.py`

**Interfaces:**
- Consumes: `derive.TaskDerived` (status, flags), item dicts as `reads.load_tasks` returns them, doc-link dicts (`role`, `ref`, `kind`, `title`).
- Produces:
  - `RULES = ("tracker", "design", "plan", "agent", "pr", "artifact")`, `LABELS: dict[str, str]` (the pinned copy, keys = rules, `pr_or_artifact` and the three exemption codes).
  - `stage_of(derived: TaskDerived, parked: bool) -> str | None` (`backlog`, `ready`, `in_progress`, `review`, or None for done/canceled).
  - `@dataclass Evidence(stage: str, missing: list[str], checks: list[dict], exempt: list[dict])`; each check `{"rule", "ok", "ref"?, "from"?}`, each exempt `{"rule", "why"}`.
  - `task_evidence(task: dict, items: list[dict], derived: TaskDerived, *, parked: bool, docs: list[dict], epic_docs: list[dict], has_repo: bool, since: int | None) -> Evidence | None` (None for decision tasks and done/canceled).

- [ ] **Step 1: Write the failing tests**

Build tasks with a small local helper (`task(**over)` with `type "task"`, `owner "agent:builder"`, `reply_code None`, `created_at 100`, `epic_id None`, `work_kind None`) and items with `item(source, cat="in_progress", filing="epic", external_id="1", merged_at=None, live_at=None)`; derive with `derive.derive_task`. Assertions (exact lists):
- `test_stage_of`: parked open task → `backlog`; derived todo → `ready`; in progress → `in_progress`; review and awaiting confirmation → `review`; done and canceled → None.
- `test_backlog_needs_tracker`: parked, no links → `missing == ["tracker"]`; with a `github-issues` link → `[]`.
- `test_ready_needs_design_and_plan`: ready, no docs, a tracker link → `["design", "plan"]`; with task docs `design` + `plan` → `[]`.
- `test_epic_docs_count_for_its_tasks`: `docs=[]`, `epic_docs` with both roles → `[]`, and the `design` check has `"from": "epic"`.
- `test_bug_needs_only_plan`: type `bug`, ready, plan only → `[]`; nothing → `["plan"]`.
- `test_in_progress_needs_agent`: links `[item("github", "in_progress")]` → `missing` contains `"agent"`; adding `item("kanban", "blocked")` removes it; `item("orca", "in_progress", external_id="helper#3")` and `item("paperclip", "todo", external_id="OPS-1")` also satisfy it (Q2 b); `item("paperclip", "todo", external_id="approval:abc")` does not.
- `test_owner_work_skips_agent`: owner `human:owner`, in progress, no agent link → `"agent"` not in `missing`, `exempt == [{"rule": "agent", "why": "owner_work"}]`.
- `test_review_code_needs_pr`: `work_kind "code"`, review via awaiting confirmation, no links → `missing` ends with `"pr"`; an open `github` link → no `pr`.
- `test_review_other_needs_artifact`: `work_kind "other"`, docs with role `artifact` → no `artifact`; without it → `"artifact"`.
- `test_review_unknown_kind`: `work_kind None`, no `github` link, no artifact → `"pr_or_artifact"`; an artifact link alone satisfies it.
- `test_live_rules_only_at_their_stage`: a review task with no agent link has no `agent` check; an in-progress task has no `pr` check.
- `test_durable_rules_carry_forward`: a review task with a PR but no plan → `missing` contains `"plan"`.
- `test_ignored_and_canceled_links_are_not_evidence`: a `github-issues` link with `filing "ignored"` and a `kanban` link with `cat "canceled"` → `tracker` and `agent` missing.
- `test_no_repo_skips_tracker`: `has_repo=False` → no `tracker` check, exempt `no_repo`.
- `test_before_rules`: `since=200`, `created_at=100`, review with a PR → `missing == []`, exempt lists `tracker`, `design`, `plan` with `before_rules`; `since=None` → they are checked.
- `test_decision_task_has_no_evidence`: `reply_code "D-1"`, parked or in progress → None.
- `test_missing_order`: a review task missing everything lists `["tracker", "design", "plan", "pr_or_artifact"]` (rule order, `pr_or_artifact` in the `pr` slot).

- [ ] **Step 2: Run them and see them fail**

Run: `cd worker && uv run --python 3.13 pytest -q tests/test_evidence.py`
Expected: FAIL (`No module named 'loopboard.evidence'`).

- [ ] **Step 3: Implement `evidence.py`**

Pure functions, no D1. Q switches live as module constants with a comment naming the question: `AGENT_SOURCES = ("kanban", "paperclip", "orca")` and `ORCA_WORKERS_ONLY = False` (Q2), `BUG_NEEDS_DESIGN = False` (Q3). Q1 is the `since` argument.

- [ ] **Step 4: Run them and see them pass**

Run: `cd worker && uv run --python 3.13 pytest -q tests/test_evidence.py`
Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat(worker): evidence rules per task stage"`

---

### Task 3: Writing doc links and the work kind

**Files:**
- Modify: `worker/src/loopboard/auth.py` (`ALL_SCOPES` gains `docs`), `worker/src/loopboard/writes.py`, `worker/src/loopboard/routes/writes.py`, `docs/api.md`
- Test: `worker/tests/test_doc_links.py`, `worker/tests/test_task_writes.py`

**Interfaces:**
- Consumes: `DocLinksPut`, `TaskPatch.work_kind` (Task 1).
- Produces: `writes.put_doc_links(repo, principal, body: DocLinksPut, *, now: int) -> dict` returning `{"subject": key, "links": [...this writer's links...]}`; route `PUT /api/doc-links` (scope `docs`, or an Access principal); one event per call, `subject_type` `task`/`epic`, kind `doc_links.replaced`, payload `{"writer", "added": [refs], "removed": [refs]}`; `patch_task` stores `work_kind` with the usual `task.updated` event.

- [ ] **Step 1: Write the failing tests** (HTTP through the app like `tests/test_writes.py`; tokens with `tests.test_auth.add_token`)
- `test_put_doc_links_task`: a `docs` token PUTs two links on `DEMO-1` → 200, both stored with `added_by` = the token name; the response lists them.
- `test_put_doc_links_epic`: subject `DEMO-E1` stores `subject_type 'epic'`.
- `test_put_replaces_only_own_links`: writer A puts `design`, writer B puts `plan`; A puts `[]` → only B's `plan` remains.
- `test_put_is_idempotent`: the same body twice → one row per link, the second event has empty `added` and `removed`.
- `test_put_doc_links_scopes`: a `read` token → 403, an `ingest` token → 403, no token → 401; unknown subject `DEMO-99` → 404; a bad role → 422.
- `test_put_doc_links_event`: one `doc_links.replaced` event with the added refs.
- `test_patch_work_kind` (in `test_task_writes.py`): PATCH `{"work_kind": "other"}` stores it and logs `task.updated`; `{"work_kind": null}` clears it.
- `test_api_doc` already fails until `### PUT /api/doc-links` is in `docs/api.md`.

- [ ] **Step 2: Run them and see them fail**

Run: `cd worker && uv run --python 3.13 pytest -q tests/test_doc_links.py tests/test_task_writes.py tests/test_api_doc.py`
Expected: FAIL (404 route, unknown field `work_kind`).

- [ ] **Step 3: Implement the write and the route; document the route, the scope and `work_kind` in `docs/api.md`**

Replace as delete-then-insert of this writer's rows for the subject in one `repo.batch`. A merged-away task key resolves to its survivor, as task reads do.

- [ ] **Step 4: Run them and see them pass**

Run: `cd worker && uv run --python 3.13 pytest -q tests/test_doc_links.py tests/test_task_writes.py tests/test_api_doc.py tests/test_auth.py`
Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat(worker): PUT /api/doc-links under a docs scope; task work kind"`

---

### Task 4: Evidence in the reads, the API and MCP

**Files:**
- Modify: `worker/src/loopboard/reads.py`, `worker/src/loopboard/routes/reads.py`, `worker/src/loopboard/routes/mcp.py`, `worker/src/loopboard/app.py` (read `EVIDENCE_SINCE` like `DECISIONS_ANSWER_ENABLED`), `docs/api.md`, `worker/tests/data/reads_golden.json`
- Test: `worker/tests/test_reads_evidence.py`, `worker/tests/test_mcp.py`, `worker/tests/test_reads_cost.py`, `worker/tests/test_ingest.py`

**Interfaces:**
- Consumes: `evidence.task_evidence`, `evidence.LABELS` (Task 2); `doc_links` (Task 1).
- Produces:
  - `load_tasks(..., with_docs: bool = False)`: when true, one `doc_links` select for the rows' task ids and epic ids, and one `select distinct project_id from items where source in ('github','github-issues')`; each row gains `docs`, `epic_docs`, `has_repo`. `recompute.py` keeps the default (False).
  - `task_view(...)` gains `evidence_missing: list[str]` (after `links_summary`); every read that builds task views passes `with_docs=True`.
  - `task_detail` gains `docs`, `epic_docs`, `work_kind` and `evidence` (`Evidence` as a dict, or null); `epic_detail` gains `docs`.
  - `reads.evidence(repo, *, now, since, project_key=None, stage=None, fixer=None) -> dict` = `{"counts": {"backlog", "ready", "in_progress", "review"}, "rows": [...]}`; rows `{key, summary, project_key, epic_key, stage, owner, waiting_on, missing, labels, since}` where `labels` are the `LABELS` texts of `missing` and `since` = `task_waiting_since`; sorted by stage order then `since` ascending; `fixer` `human` = owner starts with `human:`.
  - Route `GET /api/evidence` (scope `read`; bad `stage`/`fixer` → 422) and MCP tool `get_evidence_gaps` (`project`, `stage`, `fixer`), calling `reads.evidence`.

- [ ] **Step 1: Write the failing tests**

Seed with the repo helpers in `tests/test_reads.py` (`mk_epic`, `mk_task`, `mk_item`, `ask`) two projects. `DEMO` (has a `github` item): a Backlog epic `DEMO-E1` holding task A (no links); an epic `DEMO-E2` with `design` and `plan` doc links, holding task B (ready, one `github-issues` link with `cat "todo"`) and task F (owner `human:owner`, in progress through one `github-issues` link with `cat "blocked"`); no-epic task C (in progress, linked only to a draft `github` PR); no-epic task D (agent `done`, unconfirmed, no links: review, awaiting confirmation); no-epic task E (`reply_code "D-1"`, open). `OPS` (no repo item): a Backlog epic holding task G (no links).
- `test_evidence_route_counts`: `GET /api/evidence` → counts `{"backlog": 1, "ready": 0, "in_progress": 1, "review": 1}`: A (`tracker`), C (`tracker`, `design`, `plan`, `agent`), D (`tracker`, `design`, `plan`, `pr_or_artifact`); B is satisfied, F skips `agent` (`owner_work`) and has the rest, G skips `tracker` (`no_repo`), E is a decision.
- `test_evidence_route_filters`: `project=OPS` → 0 rows; `stage=review` → only D; `fixer=human` → 0 rows; `fixer=agent` → A, C, D; `stage=done` → 422.
- `test_evidence_route_skips_decisions`: E is in no row, and its task view has `evidence_missing == []`.
- `test_evidence_since`: with `EVIDENCE_SINCE` above every `created_at`, rows are C `["agent"]` and D `["pr_or_artifact"]` only.
- `test_task_detail_evidence`: D's `evidence` is `{"stage": "review", "missing": ["tracker", "design", "plan", "pr_or_artifact"], "checks": [four checks, all `ok: false`], "exempt": []}`; B's `epic_docs` lists `DEMO-E2`'s two links and its `design` check has `"from": "epic"`; `work_kind` is null on both.
- `test_task_detail_epic_docs`: C (no epic) has `epic_docs == []` while `DEMO-E2` has docs.
- `test_board_card_evidence_missing`: on `GET /api/projects/DEMO/tasks`, C's card has `evidence_missing == ["tracker", "design", "plan", "agent"]`, B's and F's `[]`.
- `test_mcp_evidence_matches_rest` (in `test_mcp.py`): the tool's JSON equals the REST JSON for every filter combination used above.
- `test_ingest_budget_with_doc_links` (in `test_ingest.py`): with doc links on the tasks, the existing 100-item ingest stays ≤ 10 D1 calls and creates the same rows.
- In `test_reads_cost.py`: re-record the golden with `LOOPBOARD_WRITE_GOLDEN=1 uv run --python 3.13 pytest tests/test_reads_cost.py -k before_the_cost_cut`, then a test step proves that removing only `evidence_missing` from task views, and `docs`, `epic_docs`, `work_kind`, `evidence` from task details (`docs` from epic details), gives the old file back exactly. Strip by object shape (a task view has `links_summary`), not by key name alone.

- [ ] **Step 2: Run them and see them fail**

Run: `cd worker && uv run --python 3.13 pytest -q tests/test_reads_evidence.py tests/test_mcp.py tests/test_ingest.py tests/test_reads_cost.py`
Expected: FAIL (404 route, missing keys).

- [ ] **Step 3: Implement; add `### GET /api/evidence` and the new keys to `docs/api.md`, and the tool to the MCP section**

Older `test_migration_*` tests that read the board after `apply_migrations(upto=...)` now hit `no such table: doc_links`: call `db.apply_migrations()` before their reads.

- [ ] **Step 4: Run the whole worker suite**

Run: `cd worker && uv run --python 3.13 pytest -q`
Expected: PASS, baseline count plus the new tests.

- [ ] **Step 5: Commit**

`git commit -m "feat(worker): evidence on task views, GET /api/evidence and get_evidence_gaps"`

---

### Task 5: The screens

**Files:**
- Create: `web/src/components/EvidenceBlock.tsx`, `web/src/screens/Evidence.tsx`
- Modify: `web/src/screens/TaskDetail.tsx`, `web/src/components/TaskCard.tsx`, `web/src/screens/Inbox.tsx`, `web/src/nav.ts`, `web/src/useNav.ts` (an `evidence` count beside `needs` and `unfiled`; `inbox` stays needs + unfiled), `web/src/types.ts`
- Test: `web/src/components/EvidenceBlock.test.tsx`, `web/src/screens/Evidence.test.tsx`, `web/src/components/TaskCard.test.tsx`, `web/src/screens/Inbox.test.tsx`

**Interfaces:**
- Consumes: `evidence_missing`, task detail `evidence`/`docs`/`epic_docs`, `GET /api/evidence` (Task 4).
- Produces: route `#/inbox?tab=evidence` (`Tab = 'needs' | 'unfiled' | 'evidence'` in `nav.ts`).

- [ ] **Step 1: Write the failing tests**
- `EvidenceBlock.test.tsx`: given the review `evidence` from Task 4, renders one row per check in rule order; an ok row shows its ref; a missing row shows the pinned text (`No plan note linked`); an exempt row shows `Done by the owner: no agent needed`; `evidence: null` renders nothing.
- `TaskCard.test.tsx`: `evidence_missing: ["plan", "agent"]` renders a chip `2 missing` whose `title` lists `No plan note linked` and `No agent linked to the running work`; `[]` renders no chip; the chip has no amber class.
- `Evidence.test.tsx`: rows grouped under headings Backlog, Ready, In progress, Review (empty groups hidden); each row links to `#/tasks/<key>` and shows the labels; the fixer filter (`All`, `Agent`, `Owner`) refetches with `fixer=agent|human`; an empty list shows `Every open task has its evidence.`
- `Inbox.test.tsx`: three tabs `Needs you`, `Unfiled`, `Evidence` with the Evidence count from `counts`; the Inbox headline count is unchanged by the evidence count (Q4 a); `#/inbox?tab=evidence` opens the tab.
- The task page test scopes its queries to the Evidence block region.

- [ ] **Step 2: Run them and see them fail**

Run: `cd web && npx vitest run src/components/EvidenceBlock.test.tsx src/screens/Evidence.test.tsx src/components/TaskCard.test.tsx src/screens/Inbox.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement**

The Evidence block sits above Links on the task page, the chip in the card's chip row (muted `text-muted-foreground`, `border-border`), the tab reuses the Inbox list layout of Unfiled. Shoot the task page, a board and the tab at 390, 1133×744 and 1440, light and dark, for the review.

- [ ] **Step 4: Run the web suite, lint and build**

Run: `cd web && npx vitest run && npm run lint && npm run build`
Expected: PASS, no vitest "unhandled errors".

- [ ] **Step 5: Commit**

`git commit -m "feat(web): evidence block, board chip and Inbox Evidence tab"`

---

### Final gate

- [ ] `bash scripts/test.sh` green and `bash scripts/acceptance-local.sh` prints `ACCEPTANCE PASS`.

## Release (owner's steps, not the card)

1. Push to `main` (= deploy): CI applies migration 0007 before the code ships.
2. Set `EVIDENCE_SINCE` in the private Worker config (Q1 b) to the release time, or leave it unset for Q1 a.
3. Mint a `docs`-scoped token for the assistant's doc-link writer.

## Outside this repo (the assistant's side, its own tasks)

- Doc-link writer: from the plan a task is filed from and from note frontmatter naming tasks; a backfill proposal for open tasks' design and plan links, approved like other board writes.
- Daily nudge: one line in the existing daily digest from `GET /api/evidence`; agent-owned gaps go into the daily triage proposal (Q5 a).
- Ready check before a card: task exists, design and plan linked, `[KEY-n]` in the card title, `work_kind` set from the lane.
- Normalise bare-login task owners to `human:<login>` so the owner exemption sees them.
