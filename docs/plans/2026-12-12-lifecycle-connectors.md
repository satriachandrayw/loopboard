# Lifecycle Connectors Implementation Plan (Orca items, PR auto-filing, GitHub issues, Paperclip issues)

Status: done, 12 Dec 2026, all four parts: Part 1 (f6c6b5a, 8e220cf), Part 2 (70f5805, 154e322), Part 3
(28ab0f2) and Part 4 (3971955, 60ddc23).

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Track every stage of agent-run software work on the board: Orca items (Part 1), PRs filed to their tasks by deterministic rules (Part 2), GitHub issues as the ingest stage (Part 3) and Paperclip issues (Part 4). Each part is its own card, ships on its own and is checked before the next starts.

**Architecture:** Read-only connectors push through `POST /api/ingest`. The Worker gains optional ingest fields and filing rules of the same kind as title refs (own tasks, claims, a title-key rule, own-task refs); it never dispatches or runs work. No migration, no new route.

**Tech Stack:** Python 3.13 FastAPI on Cloudflare Workers + D1 (pytest, fake D1); the dependency-free connector CLI (pytest with replay fixtures); React 19 for two link labels (vitest).

**Spec:** `docs/design-lifecycle-connectors.md` (Part 1 approved; Parts 2-4 wait on the owner's decisions and are planned here only so the order is fixed). Baseline before the first card: worker `482 passed`, connectors `260 passed`.

| Part | Card | Worker | Connector | Owner's release steps |
|---|---|---|---|---|
| 1 | Orca items | `own_task`, `task_description`, `task_done_when`, `claims`, `decision_codes`, waiting_on follows | new `orca` | push (= deploy), `orca` token, cron, stall threshold |
| 2 | PR auto-filing | key anywhere in the title (F3); join for any claiming item | GitHub: card claim from the branch | push (= deploy) |
| 3 | GitHub issues | none | GitHub: `github-issues` leg | push, `github-issues` token, stall threshold |
| 4 | Paperclip issues | `task_refs` | new `paperclip` | push, read-only Paperclip key, `paperclip` token, company map |

---

# Part 1: Orca items

**Goal (Part 1):** each Orca item becomes one task in its project, with the item, its workers and its PRs as the task's links, and the decisions it names linked to that task. A read-only connector `connectors/src/loopboard_connectors/orca.py` runs three read-only Orca CLI commands (`bot item list`, `repo list`, `orchestration worker-show`).

## Global Constraints (Part 1)

- Read-only toward Orca: the connector runs only `orca bot item list --bot <bot> --all --json --limit 100 [--cursor <c>]`, `orca repo list --json` and `orca orchestration worker-show --dispatch <ref> --json`. Any other argv raises `SourceError("refused orca command")` before a process starts. The child gets only `HOME`, `PATH`, `LANG` (never a Loopboard or GitHub token), timeout 120 s; non-zero exit → `SourceError("orca exited <n>")`; an envelope with `"ok": false` → `SourceError("orca error: <code>")`.
- Items, source `orca`:
  - Orca item → `external_id` `<prefix>#<number>` (`prefix` = config `id_prefix`, default the bot name lowercased, e.g. `helper#12`), `title` = title with `split_key_prefix` (≤ 300), `url` none, `owner` `agent:<prefix>`, `last_activity_at` = max(`lastActivityAt`, `updatedAt`) as ISO `Z`.
  - Status table (pinned):

    | Orca `status` | `status_category` | `waiting_on` | `blocked_reason` | `next_step` (cut to 200) |
    |---|---|---|---|---|
    | `planned` | `todo` | `agent:<prefix>` | none | none |
    | `in_progress` | `in_progress` | `agent:<agent of the first dispatch link with state working>`, else `agent:<prefix>` | none | `Worker <agent> running: <dispatch title>` when one runs |
    | `waiting` | `in_progress` | `source:orca` | none | `wait.text` |
    | `needs_you` | `blocked` | `human:<human>` | `needs_input` | `question.decisions[0].question`, else `question.gist` |
    | `done` | `done` | none | none | none |
    | `canceled` | `canceled` | none | none | none |

    Any other status → `SourceError("unknown status: <s>")`, nothing posted.
  - The Orca item never sends `question`, `answer_how` or `reply_code`.
  - Worker (one per dispatch link) → `external_id` `<prefix>#<number>/<dispatch ref>`, `title` = dispatch title (else the ref), `owner` `agent:<agent>` (else `agent:<prefix>`), `status_category`: `working` → `in_progress` (`waiting_on` `agent:<agent>`), `completed` → `done`, `failed`/`stopped` → `canceled`, any other state → `done` with `raw_status` kept; `last_activity_at` = max(`settledAt`, `startedAt`). Workers of an item with no project are not sent. Workers are posted before Orca items.
  - Orca item extras: `own_task: true`; `task_description` = description (≤ 2000) or omitted when blank; `task_done_when` = `doneMeans` (≤ 300) or omitted; `claims` = `github:<owner/repo>#<n>` for each PR link (repo through `repo_aliases`) + `orca:<worker external_id>` for each worker sent; `decision_codes` = distinct `D-<n>` found in `question.text` and `description`, in order, at most 20.
- Project, first match wins: (1) PR link repos mapped through the repo map (most common project); (2) `https://github.com/<owner>/<repo>/…` URL links; (3) workers: `worker-show` → `workspace` (`<repo id>::…`) → `repo list` entry → `gitRemoteIdentity.canonicalKey` (`github.com/<owner/repo>`), else `upstream`, else `git -C <path> config --get remote.origin.url`; the project most workers map to, a tie to the newest worker; (4) none → no `project_key`. The repo map is `[github.repos]` read from the file named by `[orca] repos_from` plus `[orca.repos]`; `[orca.repo_aliases]` renames a repo before any lookup. `worker-show` results are cached by dispatch ref in the JSON file `[orca] cache` (a missing or unreadable cache is rebuilt; it holds only repo ids).
- Closed items: an item with `closedAt` older than `closed_days` (default 30; `0` = send all) is not sent; `--closed-days 0` is the first-import switch.
- Worker ingest rules (new fields optional; payloads without them behave exactly as before):
  - `ItemIn`: `own_task: bool | None`, `task_description` (1-2000), `task_done_when` (1-300), `claims: list[str]` (≤ 50, each `^[a-z][a-z0-9_-]{1,31}:.{1,200}$`), `decision_codes: list[str]` (≤ 20, each ≤ 40). Unknown keys stay 422.
  - Linking order for a new or `unfiled` item with `own_task`: existing task key / title ref → **join** (only claims of other sources count, so the item's own workers never block it: every such claimed item that is stored is filed to one and the same open task in the item's project, at least one is, none is stored `unfiled`, and that task's origin item is not from the claiming item's source) → epic key (task text from the item when given) → **own standalone task** when the item has a project (summary = title, description = `task_description` or `Created from <origin>`, done_when = `task_done_when` or the auto default, owner = item owner, waiting_on = item waiting_on, reporter = the token) → stays `unfiled`.
  - **Claims** (every ingest of an item that sends `claims`, changed or not): each claimed item that exists (stored, or earlier in the same request) with `filing` `unfiled` and the same project as the claiming item's task is filed to that task (`item.filed` event, payload with `task_key` and `claimed_by`). One filed to any other task is left alone and counted in `claims_elsewhere`; one not stored is skipped silently.
  - **waiting_on follows**: when an `own_task` item is open and is its task's origin item (`tasks.origin_item_id`), the task's `waiting_on` is set to the item's (`task.updated` event with `{"waiting_on": {"from", "to"}}`) when they differ. Closed items leave it.
  - **Decision codes** (every ingest of an item that sends them and has a task): a decision whose `task_id` and `epic_id` are null and whose `project_id` is null, equals the task's project, or came only from the asks default (`link_how` `project`) gets `task_id` = the task, `project_id` = the task's project, `link_how` `task`, `seq` bumped, and a `decision.linked` event `{"from": {...}, "to": {...}, "who": "<token name>", "why": "named by <source>:<external_id>"}`. A decision filed to another project by any other `link_how`, or already on a task or epic, is not touched (`decision_link_refused` counts only the other-project case). Unknown codes are ignored.
  - New response counters (0 when unused): `own_tasks`, `claims_filed`, `claims_elsewhere`, `decisions_linked`, `decision_link_refused`. `client.COUNTS` adds them.
  - D1 budget: the claims and decision-code selects run only when a payload carries those fields. The existing `test_100_item_ingest_uses_bounded_d1_calls` (≤ 10) stays unchanged and green.
- Repo rules from `docs/plans/2026-11-12-loopboard-v1a.md` still hold: neutral names (`owner`, `DEMO`, bot `helper`, repo `acme/app`), no deploy/push, no token minting, `bash scripts/test.sh` is the gate and `bash scripts/acceptance-local.sh` must print `ACCEPTANCE PASS`.

## Review Focus (Part 1)

- Payloads without the new fields are unchanged and ingest exactly as before; the old D1 cap test is untouched (Task 1 `test_plain_items_unchanged`, existing `test_100_item_ingest_uses_bounded_d1_calls`).
- One Orca item + its PR + its workers = one task with three kinds of links, in one request and across two requests in either order (Task 2 `test_claims_file_pr_and_workers_into_own_task`, `test_claim_resolves_on_a_later_ingest`).
- Human filing wins: a claimed PR filed elsewhere stays there and is counted (Task 2 `test_claim_never_moves_a_filed_item`); partial overlaps don't join (Task 2 `test_partial_overlap_gets_own_task`).
- No second Needs you row: an Orca task waiting on the human with no question gets no row, while the D-ask's row stays (Task 3 `test_orca_task_adds_no_needs_you_row`).
- A decision moves to the item's project only when its project came from the asks default (Task 3 `test_default_project_decision_moves`, `test_decision_in_other_project_is_refused`).
- The connector refuses any Orca command outside the allowlist and never passes tokens to the child (Task 4 `test_runner_refuses_other_commands`, `test_child_env_has_no_tokens`).
- The connector's item count equals the Orca list's item count across pages (Task 5 `test_pages_follow_next_cursor`).

---

### Task 1: Ingest: own tasks and task text

**Files:**
- Modify: `worker/src/loopboard/model.py` (`ItemIn` fields), `worker/src/loopboard/ingest.py` (linking order, counters), `worker/src/loopboard/writes.py` (`auto_task_stmts` takes optional `description` / `done_when`)
- Create: `worker/tests/test_ingest_own_task.py`
- Modify: `docs/api.md` (`### POST /api/ingest`: the five fields, the linking order, the counters)

**Interfaces:**
- Consumes: `ingest._ingest_once`, `writes.auto_task_stmts`, test helpers `item`, `post`, `setup`, `mk_epic`, `row` from `tests/test_ingest.py`.
- Produces: `ItemIn.own_task/task_description/task_done_when/claims/decision_codes`; counters `own_tasks` etc. in the ingest response.

- [ ] **Step 1: Write the failing tests**

```python
async def test_own_task_item_gets_a_standalone_task(make_app, client_for):
    app, repo, t = await setup(make_app, client_for, source="orca")
    await mk_epic(repo)  # creates project DEMO
    r = await post(client_for, app, t, [item(external_id="helper#1", project_key="DEMO", own_task=True,
                                             task_description="Why and what", task_done_when="PR merged")],
                   source="orca")
    assert r.json()["own_tasks"] == 1
    task = await repo.first("select * from tasks where origin_item_id = (select id from items where external_id='helper#1')")
    assert (task["summary"], task["description"], task["done_when"], task["epic_id"]) == ("A", "Why and what", "PR merged", None)
    assert (await row(repo, "helper#1"))["filing"] == "standalone"
    # a second identical post makes no second task
    await post(client_for, app, t, [item(external_id="helper#1", project_key="DEMO", own_task=True)], source="orca")
    assert (await repo.first("select count(*) n from tasks"))["n"] == 1

async def test_own_task_without_project_stays_unfiled_then_files(...):
    # no project_key → filing unfiled, no task; later post with project_key and a newer last_activity_at → task created
async def test_own_task_defaults_task_text(...):
    # no task_description/task_done_when → description "Created from orca:helper#1", done_when = auto default
async def test_title_key_wins_over_own_task(...):
    # title "[DEMO-1] x" with an existing task DEMO-1 → linked to DEMO-1, own_tasks 0
async def test_plain_items_unchanged(...):
    # an item without the new fields: same response keys plus the new counters at 0, filing unfiled, no task
async def test_new_fields_validate(...):
    # claims entry "nocolon" → 422; 51 claims → 422; decision_codes with a 41-char code → 422; task_done_when 301 chars → 422
```

- [ ] **Step 2: Run and see them fail** — `cd worker && uv run --python 3.13 pytest -q tests/test_ingest_own_task.py` → FAIL (422 unknown field `own_task`).
- [ ] **Step 3: Implement** the fields (`extra="forbid"` kept), the own-task branch in the linking order (reuse `auto_task_stmts`, which gains `description=None, done_when=None`), and the counters.
- [ ] **Step 4: Pass** — same command, then `uv run --python 3.13 pytest -q` (whole worker suite, including `test_ingest.py`'s D1 cap test).
- [ ] **Step 5: Commit** — `git commit -m "feat(ingest): items may ask for their own task"`

### Task 2: Ingest: claims and joining

**Files:**
- Modify: `worker/src/loopboard/ingest.py`
- Modify: `worker/tests/test_ingest_own_task.py`

- [ ] **Step 1: Write the failing tests**

```python
async def test_claims_file_pr_and_workers_into_own_task(make_app, client_for):
    app, repo, _ = await setup(make_app, client_for, source="orca")
    gh = await add_token(repo, name="gh", scopes="ingest", source="github")
    orca = await add_token(repo, name="orca", scopes="ingest", source="orca")
    await mk_epic(repo)
    await post(client_for, app, gh, [item(external_id="acme/app#7", project_key="DEMO", status_category="review",
                                          waiting_on="human:owner")], source="github")
    r = await post(client_for, app, orca, [
        item(external_id="helper#1/ctx_a", project_key="DEMO", status_category="done", waiting_on=None),
        item(external_id="helper#1", project_key="DEMO", own_task=True,
             claims=["github:acme/app#7", "orca:helper#1/ctx_a"])], source="orca")
    assert r.json()["claims_filed"] == 2
    task_ids = {x["task_id"] for x in await repo.query("select task_id from items")}
    assert len(task_ids) == 1 and None not in task_ids
    assert (await repo.first("select count(*) n from tasks"))["n"] == 1

async def test_claim_resolves_on_a_later_ingest(...):
    # orca item first (PR not stored yet: claims_filed 0), then the PR arrives unfiled via github,
    # then the same orca payload again (unchanged last_activity_at) → PR filed; claims_filed 1
async def test_claim_never_moves_a_filed_item(...):
    # PR filed to DEMO-1 (title "[DEMO-1] fix") plus one unfiled PR; orca item claims both
    # → orca item gets its own task, the unfiled PR is filed to it, the [DEMO-1] PR stays; claims_elsewhere 1
async def test_join_when_every_claimed_item_is_on_one_task(...):
    # both claimed PRs filed to DEMO-1 (made from a github item) → orca item linked to DEMO-1, own_tasks 0
async def test_partial_overlap_gets_own_task(...):
    # claimed PRs on two different tasks → own task, claims_elsewhere 2
async def test_no_join_into_a_task_made_from_the_same_source(...):
    # helper#1 owns a task that holds PR #7; helper#2 claims #7 → helper#2 gets its own task, #7 stays
async def test_claim_ignores_other_project(...):
    # claimed PR is unfiled in project OTHER → not filed
async def test_orca_shaped_ingest_d1_budget(client_for):
    # 100 items: 50 workers then 50 own-task items each claiming one worker and one stored github PR,
    # each with one decision code; CountingD1 from tests/test_ingest.py: calls <= 12 on the first post
    # and <= 12 on an identical second post
```

- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement:** one select for the claimed refs of other sources (`source || ':' || external_id in (select value from json_each(?))`, only when some item has claims); same-source claims also read the request's in-memory `state`. Join check before the own-task branch. Claims filing runs outside the `skipped_older` / unchanged gates (as `_upsert_decisions` does), its statements appended after the item's own. Fold the claims lookup into the stored-items select if the budget test needs it.
- [ ] **Step 4: Pass** the file and the whole worker suite.
- [ ] **Step 5: Commit** — `feat(ingest): items claim the PRs and workers of their task`

### Task 3: Ingest: waiting_on follows the item; decision codes

**Files:**
- Modify: `worker/src/loopboard/ingest.py`
- Create: `worker/tests/test_ingest_orca_decisions.py` (reuse the decision seeding helpers of `tests/test_ingest_decisions.py`)

- [ ] **Step 1: Write the failing tests**

```python
async def test_task_waiting_on_follows_its_open_origin_item(...):
    # own task created with waiting_on agent:helper; next post (newer) waiting_on human:owner → task waiting_on human:owner,
    # one task.updated event; a later post with status done and waiting_on None leaves human:owner
async def test_unsorted_decision_links_to_the_item_task(...):
    # decision D-7 stored with project_id null, link_how none (closed ask, no project);
    # orca item with own task in DEMO and decision_codes ["D-7"] → D-7 task_id = the task, project DEMO,
    # link_how "task", seq bumped, one decision.linked event whose payload "why" names orca:helper#1; decisions_linked 1
async def test_same_project_decision_links(...):  # project DEMO, link_how text → linked
async def test_default_project_decision_moves(...):
    # D-8 in project OTHER with link_how project → task set, project DEMO, decisions_linked 1
async def test_decision_in_other_project_is_refused(...):
    # D-8 in project OTHER with link_how manual → unchanged, decision_link_refused 1, no event
async def test_decision_already_on_a_task_is_left(...):  # task_id set → unchanged, counters 0
async def test_orca_task_adds_no_needs_you_row(...):
    # open decision D-9 with its ask task (asks source) on Needs you; orca item needs_you
    # (status_category blocked, blocked_reason needs_input, waiting_on human:owner, decision_codes ["D-9"])
    # → GET /api/needs-you (read token) lists exactly one row, reply_code "D-9";
    # the orca task's detail lists D-9 under decisions
```

- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement** both rules after the claims step; the decision select runs only when some item sends `decision_codes`.
- [ ] **Step 4: Pass** the file and the whole worker suite; update `docs/api.md` (decision link rule line under Decisions: a decision may also be linked by an ingest item's `decision_codes`).
- [ ] **Step 5: Commit** — `feat(ingest): orca-style items keep their task's waiter and link named decisions`

### Task 4: Connector: map Orca items and workers

**Files:**
- Modify: `connectors/src/loopboard_connectors/contract.py` (`Item` gains `own_task`, `task_description`, `task_done_when`, `claims`, `decision_codes`, omitted from `to_payload` when None)
- Modify: `connectors/src/loopboard_connectors/client.py` (`COUNTS` adds the five counters)
- Create: `connectors/src/loopboard_connectors/orca.py`
- Create: `connectors/tests/fixtures/orca/` (`list-1.json`, `list-2.json` as two pages linked by `nextCursor`, `repos.json`, `worker-ctx_*.json`), with neutral data: bot `helper`, repos `acme/app`, `acme/site`, one item per status, one item with only a worker, one with a GitHub issue URL, one with nothing, a PR on a renamed repo, a `needs_you` item whose question names two D-codes
- Create: `connectors/tests/test_orca.py`

**Interfaces:**
- Produces: `orca.map_item(raw, *, prefix, human, project) -> Item`, `orca.map_worker(link, *, item_number, prefix, project) -> Item`, `orca.project_for(raw, *, repos, aliases, worker_repo) -> (project | None, how)`, `orca.collect(run_cli, *, bot, prefix, human, repos, aliases, cache, closed_days, now) -> list[Item]`, `orca.run_cli_subprocess(argv, *, exclude)`, `orca.replay_runner(dir)`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("status,cat,waiting,reason", [
    ("planned", "todo", "agent:helper", None), ("in_progress", "in_progress", "agent:claude", None),
    ("waiting", "in_progress", "source:orca", None), ("needs_you", "blocked", "human:owner", "needs_input"),
    ("done", "done", None, None), ("canceled", "canceled", None, None)])
def test_status_mapping(status, cat, waiting, reason): ...
def test_unknown_status_fails(): ...                     # "paused" → SourceError("unknown status: paused")
def test_next_step_texts(): ...                         # wait text, first decision prompt, running worker line, all cut to 200
def test_no_question_fields_are_sent(): ...             # needs_you item payload has no question/answer_how/reply_code
def test_decision_codes_from_question_and_description(): ...  # order kept, duplicates once, at most 20
def test_project_from_prs_then_urls_then_workers(): ...
def test_repo_alias_applies_to_claims_and_project(): ...
def test_worker_project_majority_and_tie(): ...
def test_git_remote_fallback(tmp_path): ...             # repo entry without canonicalKey/upstream; a temp git repo with an origin URL
def test_no_project_item_sends_no_workers(): ...
def test_worker_states(): ...                          # working/completed/failed/stopped/unknown
def test_claims_list(): ...                            # github:<repo>#n for PRs + orca:<worker id> for sent workers
def test_closed_days_window(): ...                     # closedAt 31 days before now is dropped with closed_days 30; kept with 0
def test_title_key_prefix(): ...                       # "[DEMO-E2] x" → epic_key DEMO-E2, title "x"
def test_cache_is_used_and_written(tmp_path): ...       # second collect makes no worker-show call
def test_runner_refuses_other_commands(): ...           # ["orca","bot","item","done","1"] → SourceError before subprocess
def test_child_env_has_no_tokens(monkeypatch): ...      # LB_TOKEN, GITHUB_TOKEN not in the child env
def test_envelope_not_ok_is_source_error(): ...
```

- [ ] **Step 2: Run and see them fail** — `cd connectors && uv run --python 3.13 pytest -q tests/test_orca.py`.
- [ ] **Step 3: Implement** `orca.py` to the Global Constraints (stdlib only, like the other connectors).
- [ ] **Step 4: Pass** the file and the connector suite.
- [ ] **Step 5: Commit** — `feat(connectors): read-only Orca item connector`

### Task 5: Connector CLI, config and docs

**Files:**
- Modify: `connectors/src/loopboard_connectors/cli.py` (`sync orca --config [--dry-run] [--cli-replay DIR] [--closed-days N]`)
- Modify: `connectors/tests/test_cli.py`
- Modify: `docs/connectors.md` (new `## Orca items` section: commands, mapping table, project rules, config keys `[orca] cli, bot, id_prefix, closed_days, cache, repos_from`, `[orca.repos]`, `[orca.repo_aliases]`; a config example with neutral values)
- Modify: `scripts/acceptance-local.sh` (one `orca` ingest with an `ingest` token bound to source `orca`: a worker, a github item from the existing github token, and an own-task item claiming both; fail unless the response has `"own_tasks":1` and `"claims_filed":2`)

- [ ] **Step 1: Write the failing tests**

```python
def test_orca_happy_path(tmp_path, capsys): ...
    # replay dir → summary {"connector": "orca", "collected": <items + workers>, "posts": 1, "dry_run": false};
    # workers come before items in the posted payload; source "orca"
def test_pages_follow_next_cursor(tmp_path, capsys): ...
    # fixture has 2 pages; collected Orca items == len(page 1) + len(page 2)
def test_orca_dry_run_posts_nothing_and_needs_no_token(tmp_path, capsys): ...
def test_orca_config_errors(tmp_path, capsys): ...
    # missing [orca] bot → exit 2 "[orca] bot is not set"; bad project key in [orca.repos] → exit 2
def test_orca_source_error_exit_1(tmp_path, capsys): ...
def test_orca_ingest_rejected_exit_3(tmp_path, capsys): ...
```

- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement** `_sync_orca` on the pattern of `_sync_kanban` (config errors exit 2, source errors 1, ingest rejected 3; the JSON summary line).
- [ ] **Step 4: Docs and acceptance**, then the full gate:

Run: `bash scripts/test.sh && bash scripts/acceptance-local.sh`
Expected: all suites pass; last line `ACCEPTANCE PASS`.

- [ ] **Step 5: Commit** — `feat(connectors): loopboard sync orca`

### Task 6 (small, optional in the same card): link label

**Files:** `web/src/format.ts` (`LINK_WORDS.orca = ['◎', 'Orca link', 'Orca links']`), `web/src/screens/TaskDetail.tsx` (`SOURCE.orca = ['◎', 'Orca']`), their tests.

- [ ] Test: `linksText({orca: {count: 2, state: 'done'}})` is `◎ 2 Orca links done`; then `npx vitest run` and `npm run build`. Commit `feat(web): name Orca links`.

## Release, Part 1 (operator steps, not part of the card)

1. Owner's OK on the push to `main` (the push deploys the Worker through CI). No migration.
2. Owner runs the new-ingest-token command for source `orca`; the hash-only SQL is applied and read back.
3. Private config file and a 5-minute no-agent cron script (silent on success, one ERROR line on failure, `unset PYTHONPATH`).
4. First run: `--dry-run --closed-days 0`, compare `collected` with `orca bot item list --all --json` across pages, then the live run with `--closed-days 0`; read back task counts per project and that a second run creates nothing (`created` 0, `own_tasks` 0).
5. Owner sets the `orca` source stall threshold to 72 h (`PUT /api/sources/orca` from his session).
6. Hermes proposes merges for the overlap tasks the first run counts in `claims_elsewhere`, through `merge_task` and the owner's OK.

---

# Part 2: PR auto-filing

**Goal (Part 2):** PRs file themselves to their task by deterministic links only: a Loopboard key anywhere in the title, and the Kanban card whose branch opened them. Starts after Part 1 is live (it widens Part 1's join rule).

## Global Constraints (Part 2)

- **F3, key anywhere in the title** (Worker, linking order of a new or `unfiled` item without `question`, after the title prefix and the title ref, before the epic-key prefix): the title holds **exactly one** whole-token match of `(?<![A-Za-z0-9_-])([A-Z][A-Z0-9]{1,9}-E?\d{1,6})(?![A-Za-z0-9_-])` whose prefix is the item's own `project_key`; a task key of an open task links that task (merged-away keys resolve to the survivor, as today); an epic key of an open epic makes a task under it exactly as the `[KEY-En]` prefix does. Zero, two or more such keys, a key of another project, or an unknown/canceled key → no match (counted in `unknown_task`/`unknown_epic` only when it was the single key). New response counter `title_key_links`.
- **Join for any claiming item:** the Part 1 join (only claims of other sources count; every such claimed item that is stored is filed to one and the same open task in the item's project; at least one is; none is stored `unfiled`; that task's origin item is not from the claiming item's source) now applies to every new or `unfiled` item that sends `claims`, not only `own_task` ones. Claims filing (Part 1) is unchanged.
- **GitHub connector:** `map_pr` sets `claims = ["kanban:<id>"]` when `head.ref` fully matches `wt/(t_[0-9a-f]{8})`; otherwise no `claims` key. Nothing else in the PR payload changes. No new GitHub call (`head.ref` is in the pulls listing).
- Not built: body-text card mentions, branch-word or title-similarity matching, author rules.

## Review Focus (Part 2)

- One key only, own project only (Task 7 `test_title_key_needs_exactly_one_own_project_key`).
- A filed PR is never moved (Task 7 `test_title_key_never_refiles`).
- A PR whose card is Unfiled stays Unfiled and files itself once the card is filed (Task 8 `test_pr_joins_card_task_after_card_is_filed`).

### Task 7: Worker: title key anywhere (F3)

**Files:** Modify `worker/src/loopboard/ingest.py`; Create `worker/tests/test_ingest_title_key.py`; Modify `docs/api.md` (linking order) and `docs/design-tasks.md` ("Linking items to tasks" list gets the new step).

- [ ] **Step 1: Write the failing tests**

```python
async def test_task_key_in_conventional_scope_links(...):
    # task DEMO-3 open; item title "fix(DEMO-3): x", project_key DEMO → linked to DEMO-3, title_key_links 1
async def test_epic_key_in_trailing_parens_makes_task(...):
    # epic DEMO-E2; title "feat: x (DEMO-E2)" → new task under DEMO-E2 (auto_tasks 1)
async def test_title_key_needs_exactly_one_own_project_key(...):
    # "x DEMO-3 DEMO-4" → unfiled; "x OTHER-3" with project DEMO → unfiled; "xDEMO-3" (not whole token) → unfiled
async def test_title_key_never_refiles(...):
    # item filed standalone by hand, title changes to "fix(DEMO-3): x" → filing unchanged
async def test_prefix_still_wins(...):  # "[DEMO-4] fix(DEMO-3)" → DEMO-4
async def test_asks_skip_title_key(...):  # item with question naming DEMO-3 → its own ask task, not DEMO-3
```

- [ ] **Step 2: Run, see them fail** — `cd worker && uv run --python 3.13 pytest -q tests/test_ingest_title_key.py`.
- [ ] **Step 3: Implement** in the linking branch next to the ref match; keys come from the already-loaded tasks/epics: add the found keys to the `task_keys`/`epic_keys` sets loaded at the top, so the D1 call count does not change (`test_100_item_ingest_uses_bounded_d1_calls` stays ≤ 10).
- [ ] **Step 4: Pass** the file and the worker suite.
- [ ] **Step 5: Commit** — `feat(ingest): a single project key anywhere in the title files the item`

### Task 8: Join for any claiming item; card claims from the branch

**Files:** Modify `worker/src/loopboard/ingest.py`, `worker/tests/test_ingest_own_task.py`; Modify `connectors/src/loopboard_connectors/github.py`, `connectors/tests/test_github.py`; Modify `docs/connectors.md` (GitHub section: the card claim).

- [ ] **Step 1: Write the failing tests**

```python
# worker
async def test_pr_claiming_filed_card_joins_its_task(...):
    # kanban card t_0000000a filed to DEMO-1; github PR (no own_task) claims "kanban:t_0000000a" → PR on DEMO-1
async def test_pr_joins_card_task_after_card_is_filed(...):
    # card unfiled → PR stays unfiled; card filed by POST /api/items/{id}/link (write token);
    # the same PR payload again → PR on the card's task
async def test_join_ignores_same_source_claims(...):
# connector
def test_card_branch_adds_claim():   # head.ref "wt/t_87cb091d" → claims ["kanban:t_87cb091d"]
def test_other_branches_add_no_claim():  # "feat/wt/t_87cb091d", "wt/t_87cb091dx", "t_87cb091d" → no claims key in payload
```

- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Gate** — `bash scripts/test.sh && bash scripts/acceptance-local.sh` (`ACCEPTANCE PASS`).
- [ ] **Step 5: Commit** — `feat: PRs join the task of the card that opened them`

## Release, Part 2

1. Owner's OK on the push (= deploy). No migration, no token.
2. Check: count Unfiled PRs created in the last 14 days before and after one full sync; list the PRs each rule filed (`item.filed` events since the deploy, grouped by payload); compare with the design's rule table.

---

# Part 3: GitHub issues

**Goal (Part 3):** GitHub issues show as the ingest stage: triaged issues are tasks, untriaged ones sit in Unfiled as the triage inbox, and an issue and the PR that closes it are one task.

## Global Constraints (Part 3)

- New leg `loopboard sync github-issues --config <github config> [--dry-run]`, source **`github-issues`** (its own ingest token; config `[github.issues] token_env`, `lookback_days` default 14, `triage_waiting_on` default `human:<human>`). Repos and agents come from the existing `[github.repos]` and `[github.agents]`.
- Reads GitHub GraphQL only (`POST https://api.github.com/graphql`, same token, same `User-Agent`, same retry rules as `default_fetch_json`: 3 tries on transport errors and 5xx, 4xx fails at once, redirects only to `https://api.github.com/`). Per repo: open issues, then closed issues ordered by `UPDATED_AT` desc until `updatedAt` < now − lookback; 100 a page, `MAX_PAGES` 20. Fields: `number title url state stateReason updatedAt closedAt author{login} labels(first:20){nodes{name}} assignees(first:5){nodes{login}} closedByPullRequestsReferences(first:10){nodes{number repository{nameWithOwner}}}`. The issue body is never read.
- Item: `external_id` `<config repo>#<n>`, `title` with `split_key_prefix` (≤ 300), `url`, `owner` = the assignee tag or none, `last_activity_at` = `updatedAt`.
- Status table (first matching row):

  | Issue | `status_category` | `waiting_on` | `blocked_reason` |
  |---|---|---|---|
  | closed, `stateReason` `COMPLETED` | `done` | none | |
  | closed otherwise, or open with label `wontfix` | `canceled` | none | |
  | label `blocked` | `blocked` | `source:github` | `other` |
  | label `needs-info` | `blocked` | author: `agent:<name>` when in `[github.agents]`, else `human:<login>` | `needs_input` |
  | label `ready-for-agent` | `todo` | `agent:<assignee agent>`, else `source:github` | |
  | label `ready-for-human` | `todo` | `human:<assignee>`, else `human:<human>` | |
  | open with an assignee | `todo` | the assignee (agent or human) | |
  | otherwise (`needs-triage` or no triage label) | `backlog` | `triage_waiting_on` | |

- Own task (`own_task: true`) only when the issue is **triaged**: a label among `blocked`, `needs-info`, `ready-for-agent`, `ready-for-human`, an assignee, or at least one closing PR; and only while open or closed within lookback. `task_done_when` omitted (auto default), `task_description` = `Created from <url>`.
- `claims` = `github:<owner/repo>#<n>` for each closing PR whose repo is watched (through the repo map), else no claims key.
- Web: `LINK_WORDS['github-issues'] = ['◉', 'issue', 'issues']`, `SOURCE['github-issues'] = ['◉', 'Issue']`.

## Review Focus (Part 3)

- Issues never look like PRs: a task whose only open link is an issue waiting on a human gets no "Merge PR" row (Task 9 `test_issue_task_gets_no_merge_row`).
- Issue and closing PR are one task, whichever is ingested first (Task 9 `test_issue_and_pr_one_task_either_order`).
- The body is never requested (Task 10 `test_query_has_no_body_field`).

### Task 9: Worker check for the issues source

**Files:** Create `worker/tests/test_ingest_issues.py` (no Worker code change expected; if a test fails, fix the read that treats a non-`github` source as a PR).

- [ ] Tests: `test_issue_task_gets_no_merge_row` (issue item `github-issues`, `own_task`, `waiting_on` `human:owner`, no question → no Needs you row; the link summary key is `github-issues`), `test_issue_and_pr_one_task_either_order` (issue first then PR, and PR first then issue, each ends with both on one task), `test_untriaged_issue_stays_unfiled`.
- [ ] Run, pass, commit `test(ingest): issues ingest as their own source`.

### Task 10: Connector leg `github-issues`

**Files:** Create `connectors/src/loopboard_connectors/github_issues.py`, `connectors/tests/test_github_issues.py`, `connectors/tests/fixtures/github-issues/` (two pages for one repo, one closed `COMPLETED`, one `NOT_PLANNED`, one issue per label row of the table, one with a closing PR, one with a closing PR in an unwatched repo); Modify `cli.py`, `client.py` (nothing if counters are unchanged), `docs/connectors.md`, `web/src/format.ts`, `web/src/screens/TaskDetail.tsx` + their tests.

- [ ] **Step 1: Failing tests**

```python
@pytest.mark.parametrize("labels,assignee,author,cat,waiting,reason", [...])  # one row per table line
def test_issue_status_table(...): ...
def test_own_task_only_when_triaged(): ...
def test_claims_closing_prs_in_watched_repos_only(): ...
def test_closed_outside_lookback_not_sent(): ...
def test_pages_follow_end_cursor(): ...
def test_query_has_no_body_field(): ...           # the GraphQL text sent contains no "body"
def test_graphql_errors_are_source_errors(): ...  # {"errors": [...]} → SourceError("GitHub GraphQL error")
def test_cli_github_issues_happy_path(tmp_path, capsys): ...  # source "github-issues", token from [github.issues] token_env
```

- [ ] **Step 2-4:** fail, implement, then the full gate (`bash scripts/test.sh && bash scripts/acceptance-local.sh`).
- [ ] **Step 5: Commit** — `feat(connectors): GitHub issues as the ingest stage`

## Release, Part 3

1. Owner's OK on the push; owner runs the new-ingest-token command for `github-issues`.
2. `--dry-run` first: `collected` = open issues + issues closed within 14 days across the watched repos (count it independently with `gh issue list --state all`).
3. Live run, then a second run creates nothing; every issue with a closing PR shares a task with it.
4. Owner sets the `github-issues` stall threshold from his session.

---

# Part 4: Paperclip issues

**Goal (Part 4):** Paperclip issues and pending Board approvals show on the board, read through side-effect-free routes only, and PRs that name an issue's identifier file themselves to its task.

## Global Constraints (Part 4)

- **Route allowlist** (checked with `re.fullmatch` on the path before any request; GET only; anything else → `SourceError("refused paperclip route")`):
  - `/api/companies/{uuid}/activity` with query `limit=500` (and optional `entityType=issue`)
  - `/api/companies/{uuid}/approvals` with query `status=pending`
  - `/api/companies/{uuid}/agents`
  - `/api/issues/{uuid}/activity`
  Never `/api/companies/{c}/issues`, `/api/issues/{id}` (bare), `/recovery-actions`, `/heartbeat-context`, `breakGlass`. A test lists these and asserts each is refused.
- HTTP: stdlib, `Authorization: Bearer <key>` from the env var named by `[paperclip] key_env`, the connector `User-Agent`, 30 s timeout, retries as the GitHub client, **no redirects** (a redirect is a `SourceError`), base URL from config (https only, like `check_url`). The key is scrubbed from every error message.
- Activity reading: newest first; stop at the stored last-seen `(createdAt, id)`; when the oldest row of the page is newer than the last-seen one, emit `{"gap": true}` in the summary line and exit 4 after posting what was read (the cron turns a non-zero exit into one ERROR line). First run: no last-seen, reads one page.
- State file (`[paperclip] state`, JSON, mode 600): last-seen per company, and per tracked issue `identifier, title, status, assignee_agent_id, company_id, last_activity_at, closed_at`. Rows used: `issue.created` (`details.title`, `details.identifier`, actor agent), `issue.updated` (`details.changes.status.to` when present; `details.changes.assigneeAgentId.to`). Everything else in the feed is ignored, including comment text.
- Scope (`[paperclip] scope`): `non_routine` = every issue with an `issue.created` row; `v1` = issues whose identifier is a ref of an open Loopboard task or appears in `[paperclip] extra`, plus issues that turned blocked. Pending approvals are sent in both scopes.
- Item: source `paperclip`, `external_id` = identifier, `title` from state (≤ 300), `url` = `[paperclip] issue_url` with `{identifier}` replaced, `project_key` from `[paperclip.companies]` (company id → key; unmapped companies are skipped), status: `backlog`→`backlog`, `todo`→`todo`, `in_progress`→`in_progress`, `in_review`→`review`, `done`→`done`, `blocked`→`blocked`, `cancelled`→`canceled`, anything else → `SourceError`; `owner`/`waiting_on` `agent:<agent name>` (unassigned open: `source:paperclip`); `own_task: true`, `task_refs: [identifier]`. Closed issues are sent for 14 days after `closed_at`.
- Approval → ask item: `external_id` `approval:<id>`, `question` = approval title or type (≤ 300), `answer_how` "Approve or reject it on the Paperclip board.", `reply_code` `pc:<first 8 of id>`, `waiting_on` `human:<human>`, status `todo`; once no longer pending it is sent once as `done`.
- **Worker:** `ItemIn.task_refs: list[str]` (≤ 10, each `^[A-Z][A-Z0-9]{1,9}-[0-9]+$`), written to the own task's `refs` when the task is made (never rewritten later). F2 (title ref) then files PRs. No migration.

## Review Focus (Part 4)

- No forbidden route can be called, including by a crafted company id or a trailing newline (Task 12 `test_allowlist_refuses_forbidden_routes`).
- A PR titled `fix(OPS-1): …` files to the issue's task after the issue is ingested (Task 11 `test_task_refs_file_prs`).
- Gap detection (Task 12 `test_activity_gap_is_flagged`).

### Task 11: Worker `task_refs`

**Files:** `worker/src/loopboard/model.py`, `ingest.py`, `writes.auto_task_stmts` (`refs=`), `worker/tests/test_ingest_own_task.py`, `docs/api.md`.

- [ ] Tests: `test_task_refs_written_once` (own task made with refs `["OPS-1"]`; a later post with `["OPS-2"]` leaves refs unchanged), `test_task_refs_file_prs` (github item "fix(OPS-1): x" in DEMO, posted after the paperclip item → filed to its task; posted before and re-sent after → filed), `test_task_refs_validate` (11 refs or `ops-1` → 422).
- [ ] Run, implement, pass, commit `feat(ingest): own tasks carry their source's refs`.

### Task 12: Connector `paperclip`

**Files:** Create `connectors/src/loopboard_connectors/paperclip.py`, `connectors/tests/test_paperclip.py`, `connectors/tests/fixtures/paperclip/` (two activity pages, approvals, agents, one issue-activity back-fill; neutral company `00000000-…`, identifiers `OPS-n`); Modify `cli.py` (`sync paperclip --config [--dry-run] [--replay DIR]`), `docs/connectors.md`.

- [ ] **Step 1: Failing tests**

```python
def test_allowlist_refuses_forbidden_routes(): ...   # issue list, bare issue, recovery-actions, heartbeat-context,
                                                    # breakGlass query, POST, "/api/companies/x/activity\n"
def test_status_mapping(): ...
def test_feed_stops_at_last_seen_and_updates_state(tmp_path): ...
def test_activity_gap_is_flagged(tmp_path, capsys): ...   # exit 4, summary gap true, items still posted
def test_scope_non_routine_vs_v1(): ...
def test_approvals_become_asks_and_close(): ...
def test_unmapped_company_skipped(): ...
def test_key_never_in_output(tmp_path, capsys): ...
def test_redirect_is_refused(): ...
def test_backfill_uses_issue_activity_only(): ...
```

- [ ] **Step 2-4:** fail, implement, full gate.
- [ ] **Step 5: Commit** — `feat(connectors): read-only Paperclip issues and approvals`

## Release, Part 4

1. Owner issues the read-only Paperclip key and adds it to the sync env file; owner runs the new-ingest-token command for `paperclip`.
2. Before any live read: re-verify the allowlist against the deployed Paperclip version (route inventory from its `openapi.json`, handler source, a before/after activity diff on two issues).
3. `--dry-run` with scope `non_routine`: report issues per company per day; the owner picks the scope from that number.
4. Live run; a second run creates nothing; a PR naming a tracked identifier lands on its task.

---

## Out of scope (all parts)

- Writing anything back to Orca, GitHub or Paperclip (status, answers, comments, labels) or starting work: Loopboard stays project management only.
- A Loopboard `question` from Orca items (their questions arrive as decision asks), and moving decisions between projects without the owner's OK.
- Text-similarity filing of any kind; inferring a project from other items in the same Orca chat.
- Issue bodies and Paperclip issue descriptions (never read).
