"""A merge takes the open questions along and an undo brings them back (loopboard#106)."""
import json

import pytest

from loopboard import merged_questions, reads, writes
from loopboard.model import ValidationError
from tests.test_card_answers import CODE, Board
from tests.test_ingest_decisions import decision, devents
from tests.test_reads import NOW, mk_epic, mk_item, mk_task
from tests.test_reads_decisions import mk_decision

ME = "human:owner"


async def rows(repo):
    return [(r["ref"], r["reply_code"], r["question"]) for r in await reads.needs_you(repo, now=NOW)]


async def key(repo, i):
    return (await repo.first("select key from tasks where id = ?", (i,)))["key"]


async def merge(repo, a, b):
    await writes.merge_tasks(repo, key=await key(repo, a), into=await key(repo, b), actor="x", now=NOW)


async def undo(repo, a, b, items=()):
    row = await repo.first("select * from tasks where id = ?", (a,))
    await writes.unmerge_tasks(repo, row, b, items=list(items), status="todo", actor="x", now=NOW + 5)


async def snapshot(repo):
    return (await repo.query("select id, status, merged_into, question, answer_how, reply_code, ask_kind, not_before, waiting_on from tasks order by id"),
            await repo.query("select id, task_id, project_id, epic_id, link_how, status from decisions order by id"),
            await repo.query("select from_id, to_id from relations order by id"))


async def two(repo, **kw):
    e = await mk_epic(repo)
    return await mk_task(repo, epic_id=e, summary="Gone", **kw), await mk_task(repo, epic_id=e, summary="Stays")


async def ask(repo, code="D-1", *, about=None):
    """An ask with its own task, as ingest makes it; `about`: the task its decision is linked to."""
    d = await mk_decision(repo, code, task_id=about, source="hermes-asks")
    i = await mk_item(repo, code, None, "todo", source="hermes-asks", waiting_on=ME, filing="standalone", project_id=1)
    t = await mk_task(repo, summary=code, waiting_on=ME)
    await repo.execute("update tasks set question = ?, answer_how = 'Say it.', reply_code = ?, ask_kind = 'decide', origin_item_id = ? where id = ?",
                       (f"Q {code}?", code, i, t))
    await repo.execute("update items set task_id = ? where id = ?", (t, i))
    return d, t, i


async def test_a_card_goes_along_and_its_answer_reaches_the_issue(make_app, client_for):
    b = await Board(make_app, client_for).start()
    stays = await mk_task(b.repo, summary="Stays")
    gone = (await b.repo.first("select id from tasks where key = 'DEMO-1'"))["id"]
    before, items = await snapshot(b.repo), [r["id"] for r in await b.repo.query("select id from items")]
    assert await b.needs() == [CODE]
    await merge(b.repo, gone, stays)
    assert await b.needs() == [CODE] and (await rows(b.repo))[0][0] == await key(b.repo, stays)
    # An undo brings it back as it was, and a second merge takes it again.
    await undo(b.repo, gone, stays, items)
    assert await snapshot(b.repo) == before
    assert (await rows(b.repo))[0][:2] == ("DEMO-1", CODE)
    await merge(b.repo, gone, stays)
    r = await b.answer()
    assert r.status_code in (200, 201), r.text
    [m] = await b.pull()
    assert m["target"] == "paperclip:OPS-1"
    assert await b.needs() == []


async def test_an_ask_merged_away_is_asked_on_the_survivor(repo):
    _, stays = await two(repo)
    d, gone, i = await ask(repo)
    before = await snapshot(repo)
    await merge(repo, gone, stays)
    assert await rows(repo) == [(await key(repo, stays), "D-1", "Q D-1?")]
    page = await reads.task_detail(repo, key=await key(repo, stays), now=NOW, activity_limit=10)
    assert (page["ask"]["reply_code"], page["waits_on_you"], [a["reply_code"] for a in page["open_asks"]]) == ("D-1", True, ["D-1"])
    e = [x for x in await devents(repo, "decision.linked")][-1]
    assert json.loads(e["payload"])["merged"] == await key(repo, gone)
    await undo(repo, gone, stays, [i])
    assert await snapshot(repo) == before and [r[1] for r in await rows(repo)] == ["D-1"]


async def test_it_shows_beside_another_question_about_the_survivor(repo):
    _, stays = await two(repo)
    await ask(repo, "D-1", about=stays)
    _, gone, _ = await ask(repo, "D-2")
    await merge(repo, gone, stays)
    assert {r[1] for r in await rows(repo)} == {"D-1", "D-2"}


async def test_answered_while_merged_then_undone_the_ask_is_closed(repo):
    _, stays = await two(repo)
    _, gone, i = await ask(repo)
    await merge(repo, gone, stays)
    await repo.execute("update decisions set status = 'answered', answer = 'Yes', answered_at = ?", (NOW,))
    assert await rows(repo) == []
    await undo(repo, gone, stays, [i])
    assert (await repo.first("select status from tasks where id = ?", (gone,)))["status"] == "done" and await rows(repo) == []


async def test_a_question_written_by_hand_goes_along_with_what_it_waits_for(repo):
    gone, stays = await two(repo, waiting_on=ME)
    first = await mk_task(repo, summary="First")
    await repo.execute("update tasks set question = 'Blue?', answer_how = 'Say it.' where id = ?", (gone,))
    await repo.execute("insert into relations(kind, from_type, from_id, to_type, to_id, created_at) values ('blocks', 'task', ?, 'task', ?, 1)", (first, gone))
    before = await snapshot(repo)
    await merge(repo, gone, stays)
    [r] = await reads.needs_you(repo, now=NOW)
    assert (r["ref"], r["question"], r["ask_kind"], [w["summary"] for w in r["waits_for"]]) == (await key(repo, stays), "Blue?", "later", ["First"])
    assert r["waiting_on"] == ME
    await undo(repo, gone, stays)
    assert await snapshot(repo) == before


async def test_a_merge_that_would_hide_a_question_is_refused_and_changes_nothing(repo):
    gone, stays = await two(repo, waiting_on=ME)
    await repo.execute("update tasks set question = 'Blue?', answer_how = 'Say it.', waiting_on = ? ", (ME,))
    before = await snapshot(repo)
    with pytest.raises(ValidationError, match="each ask a question"):
        await merge(repo, gone, stays)
    await repo.execute("update tasks set question = null, status = 'done', done_confirmed_at = 1 where id = ?", (stays,))
    with pytest.raises(ValidationError, match="is closed"):
        await merge(repo, gone, stays)
    await repo.execute("update tasks set question = 'Blue?', status = 'todo', done_confirmed_at = null where id = ?", (stays,))
    assert await snapshot(repo) == before


async def test_a_merge_takes_an_answered_question_along(repo):
    gone, stays = await two(repo)
    await mk_decision(repo, "D-1", task_id=gone, status="answered")
    await merge(repo, gone, stays)
    assert (await decision(repo, "D-1"))["task_id"] == stays
    await undo(repo, gone, stays)
    assert (await decision(repo, "D-1"))["task_id"] == gone


async def test_the_cron_brings_back_what_was_hidden_before(repo):
    middle, stays = await two(repo)
    old = await mk_task(repo, summary="Old")
    await mk_decision(repo, "pc:1", task_id=old)
    await repo.execute("update decisions set card = '{}' where reply_code = 'pc:1'")
    _, mirror, _ = await ask(repo, "D-2")
    for a, b in ((old, middle), (mirror, middle), (middle, stays)):
        await repo.execute("update tasks set status = 'canceled', merged_into = ? where id = ?", (b, a))
    await mk_decision(repo, "D-3", task_id=old, status="answered")
    assert await rows(repo) == []
    assert await merged_questions.settle(repo, now=NOW) == 3
    assert await rows(repo) == [(await key(repo, stays), "D-2", "Q D-2?")]  # one row for both; the page lists each
    page = await reads.task_detail(repo, key=await key(repo, stays), now=NOW, activity_limit=10)
    assert {a["reply_code"] for a in page["open_asks"]} == {"pc:1", "D-2"}
    assert (await decision(repo, "D-3"))["task_id"] == stays
    assert await merged_questions.settle(repo, now=NOW) == 0
