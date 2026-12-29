"""Every row of Needs you is something the owner can act on now (loopboard#105)."""
import pytest

from loopboard import reads
from tests.test_auth import NOW, bearer
from tests.test_ingest import add_token, item, mk_epic, post, setup
from tests.test_reads import mk_item, mk_task

H = 3600


async def pr(repo, state, *, cat="review", waits="human:owner", task_waits="human:owner", n=7, task=None):
    t = task or await mk_task(repo, summary="pr", waiting_on=task_waits)
    i = await mk_item(repo, f"owner/sample#{n}", None, cat, source="github", waiting_on=waits, task_id=t, filing="standalone", project_id=1)
    await repo.execute("update items set merge_state = ? where id = ?", (state, i))
    return t


async def needs(repo):
    return await reads.needs_you(repo, now=NOW)


async def page(repo, key="DEMO-1"):
    return await reads.task_detail(repo, key=key, now=NOW, activity_limit=10)


# --- a pull request asks for a merge only when it can be merged

async def test_a_ready_pull_request_asks_for_the_merge(repo):
    await pr(repo, "ready")
    [r] = await needs(repo)
    assert (r["ask_kind"], r["question"], r["reply_code"]) == ("review", "Merge PR sample#7?", "merge sample#7")
    t = await page(repo)
    assert (t["waiting_on"], t["waits_on_you"]) == ("human:owner", True) and "pr_need" not in t


@pytest.mark.parametrize("state,cat,waits,shown,need", [
    ("draft", "in_progress", "source:github", "source:github", "PR #7 is still a draft"),
    (None, "in_progress", "human:owner", "source:github", "PR #7 is still a draft"),  # as stored before the next sync
    ("conflict", "review", "source:github", "source:github", "PR #7 has a conflict with its base branch"),
    ("checks_failed", "review", "source:github", "source:github", "PR #7 has a failed check"),
    ("checks_running", "review", "source:CI", "source:CI", "PR #7 has checks still running"),
    ("changes_requested", "review", "agent:builder", "agent:builder", None),  # its agent has the next step, by name
])
async def test_one_that_cannot_be_merged_is_no_question_and_says_what_it_needs(repo, state, cat, waits, shown, need):
    await pr(repo, state, cat=cat, waits=waits)
    assert await needs(repo) == []
    t = await page(repo)
    assert (t["waiting_on"], t["waits_on_you"], t["ask"], t.get("pr_need")) == (shown, False, None, need)
    assert not t.get("needs_input") and "blocked_needs_input" not in t["flags"]
    # Only shown: the stored waiter is untouched, and a ready one asks again.
    assert (await repo.first("select waiting_on from tasks"))["waiting_on"] == "human:owner"
    await repo.execute("update items set merge_state = 'ready', status_category = 'review', waiting_on = 'human:owner'")
    assert [r["question"] for r in await needs(repo)] == ["Merge PR sample#7?"]


@pytest.mark.parametrize("state", ["unknown", None])
async def test_an_unread_state_says_so_and_does_not_guess(repo, state):
    await pr(repo, state)
    [r] = await needs(repo)
    assert r["question"] == "Look at PR sample#7: the board could not read whether it can be merged."


async def test_the_ready_one_of_two_is_the_question(repo):
    t = await pr(repo, "ready", n=7)
    await pr(repo, "checks_failed", waits="source:github", n=8, task=t)
    assert [r["question"] for r in await needs(repo)] == ["Merge PR sample#7?"]


async def test_a_question_of_the_task_stays_beside_a_draft(repo):
    t = await pr(repo, "draft", cat="in_progress", waits="source:github")
    await repo.execute("update tasks set question = 'Blue or red?', answer_how = 'Say it.' where id = ?", (t,))
    [r] = await needs(repo)
    assert (r["question"], r["waiting_on"]) == ("Blue or red?", "human:owner")


async def test_a_card_that_asks_him_stays_beside_a_draft(repo):
    t = await pr(repo, "draft", cat="in_progress", waits="source:github")
    await mk_item(repo, "t_1", None, "review", waiting_on="human:owner", task_id=t, filing="standalone", project_id=1)
    assert [r["question"] for r in await needs(repo)] == ["Approve card t_1?"]


async def test_the_ingest_keeps_the_state_and_folds_its_change(make_app, client_for):
    app, repo, _ = await setup(make_app, client_for)
    await mk_epic(repo)
    tok = await add_token(repo, name="gh", scopes="ingest", source="github")
    sent = item(external_id="owner/sample#7", project_key="DEMO", own_task=True, status_category="review", raw_status="open",
                waiting_on="human:owner")
    for state in ("ready", "unknown"):
        r = await post(client_for, app, tok, [{**sent, "merge_state": state}], source="github")
        assert r.status_code == 200, r.text
        assert (await repo.first("select merge_state from items"))["merge_state"] == state
    r = await post(client_for, app, tok, [{**sent, "merge_state": "maybe"}], source="github")
    assert r.status_code == 422
    t = await page(repo)
    assert t["links"][0]["merge_state"] == "unknown"
    assert not [e for e in t["activity"] if e["kind"] == "item.updated"] and t["sync_hidden"] == 1


# --- a question waits for another task

async def waiting_question(repo, client_for, app):
    first = await mk_task(repo, summary="Playtest", status="in_progress")
    late = await mk_task(repo, summary="Spike", waiting_on="human:owner")
    await repo.execute("update tasks set question = 'Which engine?', answer_how = 'Say it.' where id = ?", (late,))
    assert [r["ask_kind"] for r in await needs(repo)] == ["decide"]
    w = await add_token(repo, name="w", scopes="write")
    async with client_for(app) as c:
        r = await c.post("/api/relations", headers=bearer(w), json={"from_type": "task", "from_id": first, "to_type": "task", "to_id": late})
    assert r.status_code == 201, r.text
    return first


@pytest.mark.parametrize("end", ["done", "canceled"])
async def test_a_question_is_later_until_the_task_it_waits_for_ends(make_app, client_for, end):
    app, repo, _ = await setup(make_app, client_for)
    first = await waiting_question(repo, client_for, app)
    [r] = await needs(repo)
    assert (r["ref"], r["ask_kind"], r["waits_for"]) == ("DEMO-2", "later", [{"key": "DEMO-1", "summary": "Playtest"}])
    assert (await reads.needs_you_page(repo, now=NOW, limit=10, offset=0, sort="asc"))["to_answer"] == 0
    t = await page(repo, "DEMO-2")
    assert (t["waits_on_you"], t["waits_for"], t["ask"]["ask_kind"]) == (False, r["waits_for"], "later")
    await repo.execute("update tasks set status = ?, done_confirmed_at = ? where id = ?", (end, NOW if end == "done" else None, first))
    [r] = await needs(repo)
    assert r["ask_kind"] == "decide" and "waits_for" not in r
    assert "waits_for" not in await page(repo, "DEMO-2")


async def test_a_task_an_agent_called_done_still_holds_the_question(make_app, client_for):
    app, repo, _ = await setup(make_app, client_for)
    first = await waiting_question(repo, client_for, app)
    await repo.execute("update tasks set status = 'done' where id = ?", (first,))  # nobody confirmed it
    assert {r["ref"]: r["ask_kind"] for r in await needs(repo)} == {"DEMO-1": "confirm", "DEMO-2": "later"}


# --- a "done" row says what was done and what proves it

async def test_a_done_row_says_what_was_done_and_that_no_proof_is_linked(repo):
    t = await mk_task(repo, summary="Clean the list", status="done")
    await repo.execute("update tasks set done_when = '- The list is short.\n- Nobody is missing.\nCheck: count it.' where id = ?", (t,))
    [r] = await needs(repo)
    assert (r["ask_kind"], r["question"]) == ("confirm", "The agent says this is done. Is it?")
    assert r["proof"] == {"criteria": ["The list is short.", "Nobody is missing."], "check": "count it.", "note": None, "links": []}
    assert (await page(repo))["ask"]["proof"] == r["proof"]
    assert (await repo.first("select done_confirmed_at from tasks"))["done_confirmed_at"] is None  # never by itself


async def test_a_done_row_shows_the_agents_words_and_the_linked_documents_but_not_the_plan(repo):
    t = await mk_task(repo, summary="Clean the list", status="done")
    for role, ref in (("plan", "https://example.test/plan"), ("other", "https://example.test/report")):
        await repo.execute("insert into doc_links(subject_type, subject_id, role, kind, ref, title, added_by, added_at) "
                           "values ('task', ?, ?, 'url', ?, ?, 'x', 1)", (t, role, ref, role))
    await repo.execute("insert into runner_messages(task_id, runner, target, kind, created_by, created_at, acted_at, reply) "
                       "values (?, 'hermes', 'task:DEMO-1', 'validate', 'human:owner', 1, ?, ?)", (t, NOW - H, "Counted: 12 left. " + "word " * 80))
    [r] = await needs(repo)
    assert r["proof"]["links"] == [{"kind": "url", "title": "other", "ref": "https://example.test/report"}]
    assert r["proof"]["note"]["at"] == NOW - H
    assert r["proof"]["note"]["text"].startswith("Counted: 12 left.") and len(r["proof"]["note"]["text"]) <= 281


async def test_other_rows_carry_no_proof(repo):
    await pr(repo, "ready")
    assert all("proof" not in r for r in await needs(repo))
