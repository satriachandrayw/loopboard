"""An open question's own task shows the newest words of its source, except those changed by hand (loopboard#121)."""
import json

import pytest

from loopboard import ask_tasks, reads
from tests.test_auth import bearer
from tests.test_decision_task_mirror import ask, opened, task_of
from tests.test_ingest import NOW, T2, add_token, post

T3 = "2026-11-12T11:00:00+07:00"
FIRST, NEWEST = "Ship D-1?", "Ship D-1 on Friday, now that visits fell to 16 a day?"


def rewritten(words=NEWEST, at=T2, **over):
    return {**ask(at=at), "question": words, "title": words, **over}


async def said(repo):
    t = await task_of(repo)
    return t["summary"], t["question"], t["answer_how"]


async def edits(repo):
    return [json.loads(r["payload"]) for r in await repo.query("select payload from events where kind = 'task.updated' order by id")]


async def patch(client_for, app, repo, body):
    w = await add_token(repo, name="w", scopes="write")
    key = (await task_of(repo))["key"]
    async with client_for(app) as c:
        r = await c.patch(f"/api/tasks/{key}", headers=bearer(w), json=body)
    assert r.status_code == 200, r.text


async def test_a_rewritten_question_reaches_its_task_its_title_and_the_inbox(make_app, client_for):
    app, repo, t = await opened(make_app, client_for)
    before = await task_of(repo)
    await post(client_for, app, t, [rewritten(answer_how="Reply here.")])
    assert await said(repo) == (NEWEST, NEWEST, "Reply here.")
    (row,) = await reads.needs_you(repo, now=NOW)
    assert (row["question"], row["title"]) == (NEWEST, NEWEST)
    # folded with the sync changes, and never the page's Last: it would show the old words on top
    page = await reads.task_detail(repo, key=row["ref"], now=NOW)
    assert "task.updated" not in [r.get("kind") for r in page["activity"]] and (page["last"] or {}).get("kind") != "task.updated"
    after = await task_of(repo)
    assert after["last_activity_at"] == before["last_activity_at"]  # other words are no work
    assert await edits(repo) == [{"question": {"from": FIRST, "to": NEWEST}, "summary": {"from": FIRST, "to": NEWEST},
                                  "answer_how": {"from": "Reply in chat.", "to": "Reply here."},
                                  "why": "its question D-1 was changed at its source", "follows": "D-1"}]
    # the same again writes nothing, and the next words follow too
    await post(client_for, app, t, [rewritten(answer_how="Reply here.")])
    assert len(await edits(repo)) == 1
    await post(client_for, app, t, [rewritten("Third words?", T3, answer_how="Reply here.")])
    assert await said(repo) == ("Third words?", "Third words?", "Reply here.")


@pytest.mark.parametrize("field, kept", [
    ("question", (NEWEST, "By hand?", "Reply in chat.")), ("summary", ("By hand?", NEWEST, "Reply in chat."))])
async def test_words_changed_by_hand_stay(make_app, client_for, field, kept):
    app, repo, t = await opened(make_app, client_for)
    await patch(client_for, app, repo, {field: "By hand?"})
    await post(client_for, app, t, [rewritten()])
    assert await said(repo) == kept
    await post(client_for, app, t, [rewritten("Third words?", T3)])
    assert (await task_of(repo))[field] == "By hand?"


async def test_another_edit_by_hand_does_not_stop_the_words(make_app, client_for):
    app, repo, t = await opened(make_app, client_for)
    await patch(client_for, app, repo, {"priority": "high"})
    await post(client_for, app, t, [rewritten()])
    assert await said(repo) == (NEWEST, NEWEST, "Reply in chat.")


async def test_cards_that_are_behind_are_put_right_by_the_next_sync_and_by_the_cron(make_app, client_for):
    app, repo, t = await opened(make_app, client_for)
    old = "update tasks set question = 'Old?', summary = 'Old?'"
    await repo.execute(old)
    await post(client_for, app, t, [ask()])  # the same ask, sent again unchanged
    assert await said(repo) == (FIRST, FIRST, "Reply in chat.")
    await repo.execute(old)
    assert await ask_tasks.settle(repo, now=NOW) == 1
    assert await said(repo) == (FIRST, FIRST, "Reply in chat.")
    assert await ask_tasks.settle(repo, now=NOW) == 0


async def test_an_answered_question_keeps_the_words_he_answered(make_app, client_for):
    app, repo, t = await opened(make_app, client_for)
    await post(client_for, app, t, [ask(status="answered", at=T2, answer="yes")])
    await post(client_for, app, t, [{**ask(status="answered", at=T3, answer="yes"), "question": NEWEST, "title": NEWEST}])
    assert (await task_of(repo))["question"] == FIRST
    assert await ask_tasks.settle(repo, now=NOW) == 0


async def test_a_task_someone_made_with_the_same_code_keeps_its_words(make_app, client_for):
    app, repo, t = await opened(make_app, client_for)
    await repo.execute("update tasks set origin_item_id = null, question = 'Mine?'")
    await post(client_for, app, t, [rewritten()])
    assert (await task_of(repo))["question"] == "Mine?"


async def test_the_look_for_edits_by_hand_uses_its_index(repo):
    plan = await repo.query("explain query plan select t.id from tasks t where " + ask_tasks.EDITED.format(field="question"))
    assert any("events_words_by_hand" in r["detail"] for r in plan), [r["detail"] for r in plan]
