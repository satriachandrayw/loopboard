"""Every question is linked to its work, by what it names or by its meaning, and goes where that work goes (loopboard#108)."""
import json

import pytest

from loopboard import autofile, kinds, moves, question_links, reader, reads, writes
from loopboard.ingest import link_rule, rule_input
from loopboard.model import TaskPatch
from tests.test_auth import access_app, add_token, bearer, claims, sign
from tests.test_merged_questions import ask
from tests.test_reader import Clef, key, take
from tests import test_reads
from tests.test_reads import NOW, mk_epic, mk_task
from tests.test_reads_decisions import mk_decision

JSON = {"Content-Type": "application/json"}


async def mk_item(repo, ext, task, **kw):
    kw = {"filing": "epic", **kw}
    epic = (await repo.first("select epic_id from tasks where id = ?", (task,)))["epic_id"]
    return await test_reads.mk_item(repo, ext, epic, task_id=task, **kw)


HOUR = NOW - NOW % 86400 + 86400  # the daily look of the cron


async def world(repo):
    """DEMO with an epic and two tasks, SITE beside it; one question that names nothing."""
    e = await mk_epic(repo, title="Basket")
    await repo.execute("insert into projects(key, name, created_at) values ('SITE', 'Site', 0)")
    a, b = await mk_task(repo, epic_id=e, summary="Show the size of each pair"), await mk_task(repo, summary="Move the shop to a new host")
    await repo.execute("update tasks set created_at = ? ", (NOW - 86400,))
    await mk_item(repo, "helper#12", b, source="orca", title="Host", project_id=1, filing="standalone")
    d = await loose(repo, "D-1", "Should the size stand first on each line?")
    return {"epic": e, "size": a, "host": b, "q": d}


async def loose(repo, code, question, *, context=None, project="SITE", at=NOW - 7200, **kw):
    d = await mk_decision(repo, code, task_id=None, question=question, **kw)
    await repo.execute("update decisions set created_at = ?, context = ?, project_id = (select id from projects where key = ?) where id = ?", (at, context, project, d))
    return d


async def q(repo, i):
    return await repo.first("select d.project_id, d.link_how, t.key as task, e.key as epic, p.key as project from decisions d left join tasks t on t.id = d.task_id "
                            "left join epics e on e.id = d.epic_id left join projects p on p.id = d.project_id where d.id = ?", (i,))


async def view(repo, code):
    return (await reads.decision_views(repo, "d.reply_code = ?", (code,)))[0]


# --- what it names ---

@pytest.mark.parametrize("context, named", [
    ("Item 12. The tests pass.", "#12"), ("item #12 / app#7: ready", "#12"), ("Orca item 12 waits", "#12"), ("acme/app#7: checked", "acme/app#7"),
    ("app#7, item 12", "app#7"), ("Items 12/13. Both wait", None), ("Item 12, 13 wait", None), ("As in item 12, it waits", None), ("", None), (None, None)])
def test_only_the_opening_of_a_context_names_the_work(context, named):
    assert kinds.opens_with(context) == named


async def rule(repo, context, project_id=2):
    news = {"D-1": rule_input("Go on?", [], None, project_id=project_id, context=context)}
    links, *_ = await link_rule(repo, news, out=__import__("collections").Counter())
    return links["D-1"][:3], news["D-1"].get("why")


async def test_the_item_or_request_it_opens_with_wins_in_any_project(repo):
    s = await world(repo)
    await mk_item(repo, "acme/app#7", s["size"], source="github", project_id=1, filing="epic")
    await mk_item(repo, "helper#12/ctx_1", s["size"], source="orca", project_id=1, filing="epic")  # a worker of it is not the item
    assert await rule(repo, "Item 12. Ready.") == (("task", s["host"], "text"), "it names Orca item helper#12")
    assert await rule(repo, "app#7: ready") == (("task", s["size"], "pr"), "it names github item acme/app#7")
    assert (await rule(repo, "tapp#7: ready"))[0][0] is None and (await rule(repo, "Item 2. Ready."))[0][0] is None
    await mk_item(repo, "other#12", s["size"], source="orca", project_id=1, filing="epic")
    assert (await rule(repo, "Item 12. Ready."))[0][0] is None  # two items: no single one


async def test_what_reaches_the_board_later_is_linked_by_the_cron(repo):
    s = await world(repo)
    d = await loose(repo, "D-2", "Merge it?", context="acme/app#7: green")
    old = await loose(repo, "D-3", "Merge it now?", context="acme/app#7: green", at=HOUR - 5 * 86400)
    assert await question_links.settle(repo, now=HOUR) == 0
    await mk_item(repo, "acme/app#7", s["size"], source="github", project_id=1, filing="epic")
    assert await question_links.settle(repo, now=HOUR + 1800) == 0  # not at this quarter
    assert await question_links.settle(repo, now=HOUR + 3600) == 1 and (await q(repo, old))["task"] is None
    assert await question_links.settle(repo, now=HOUR) == 1
    assert await q(repo, d) == {"project_id": 1, "link_how": "pr", "task": "DEMO-1", "epic": None, "project": "DEMO"}
    assert (await view(repo, "D-2"))["link"] == {"why": "it names github item acme/app#7", "undo": True}
    # A named question is never handed to a model, even before the cron came by.
    await loose(repo, "D-4", "And this?", context="Item 12. Ready")
    got = await reader.work(repo, now=NOW, mode="auto")
    assert [r["ref"] for r in got["records"] if r["question"]] == [f"decision:{s['q']}"]


# --- by its meaning ---

SAID = {"task": "DEMO-1", "task_sure": 95, "epic": "DEMO-E1", "epic_sure": 95, "project": "DEMO", "project_sure": 95, "why": "It decides what a line shows."}


async def read(repo, d, said, **kw):
    return await take(repo, (f"decision:{d}", said), **kw)


async def test_its_task_wins_then_its_epic_then_its_project(repo):
    s = await world(repo)
    d = s["q"]
    for said, want in ((SAID, ("DEMO-1", None, "text")), ({**SAID, "task": None, "task_sure": 0}, (None, "DEMO-E1", "text")),
                       ({**SAID, "task": None, "epic": None}, (None, None, "project"))):
        assert (await read(repo, d, said))["read"] == 1
        now = await q(repo, d)
        assert (now["task"], now["epic"], now["link_how"], now["project"]) == (*want, "DEMO")
        await repo.execute("update decisions set task_id = null, epic_id = null, link_how = 'project', project_id = 2")
        await repo.execute("delete from filing_suggestions")
        await repo.execute("delete from filing_reads")


async def test_an_unsure_one_is_one_tap_and_a_tap_is_by_hand(repo):
    s = await world(repo)
    out = await read(repo, s["q"], {**SAID, "task_sure": 60, "epic_sure": 60, "project_sure": 60})
    assert out["suggested"] == {"asked_task": 1, "asked_epic": 1} and (await q(repo, s["q"]))["task"] is None
    assert (await view(repo, "D-1"))["link"] == {"why": "a task is suggested", "undo": False}
    rows = (await autofile.suggestions(repo, now=NOW))["questions"]
    assert {(r["reply_code"], r["target_key"]) for r in rows} == {("D-1", "DEMO-1"), ("D-1", "DEMO-E1")}
    await autofile.accept(repo, suggestion_id=next(r["id"] for r in rows if r["target_type"] == "task"), actor="me", now=NOW)
    assert (await q(repo, s["q"]))["task"] == "DEMO-1" and (await q(repo, s["q"]))["link_how"] == "manual"
    assert (await autofile.suggestions(repo, now=NOW))["questions"] == []


async def test_one_about_no_task_stays_and_says_so(repo):
    s = await world(repo)
    assert (await view(repo, "D-1"))["link"]["why"] == "names no task, not read yet"
    before = await q(repo, s["q"])
    await read(repo, s["q"], {"why": "An alert."})
    assert await q(repo, s["q"]) == before
    assert (await view(repo, "D-1"))["link"] == {"why": "about no task", "undo": False}
    assert not [r for r in (await reader.work(repo, now=NOW, mode="auto"))["records"] if r["question"]]


async def test_the_second_reader_must_agree(repo):
    s = await world(repo)
    before = await q(repo, s["q"])
    out = await read(repo, s["q"], SAID, clef=Clef({}))
    assert not out["filed"] and await q(repo, s["q"]) == before


async def test_what_a_person_linked_or_undid_is_never_changed(repo):
    s = await world(repo)
    await read(repo, s["q"], SAID)
    assert (await view(repo, "D-1"))["link"] == {"why": "It decides what a line shows.", "undo": True}
    (row,) = (await autofile.suggestions(repo, now=NOW))["auto"]
    assert (row["reply_code"], row["title"], row["by_hand"]) == ("D-1", "Should the size stand first on each line?", False)
    await autofile.undo(repo, suggestion_id=row["id"], actor="me", now=NOW)
    now = await q(repo, s["q"])
    assert (now["task"], now["project"], now["link_how"]) == (None, "SITE", "manual")
    assert (await view(repo, "D-1"))["link"] == {"why": "a person took it off a task", "undo": False}
    await repo.execute("update decisions set context = 'Item 12. Ready'")
    await repo.execute("delete from filing_reads")
    assert await question_links.settle(repo, now=HOUR) == 0
    assert not [r for r in (await reader.work(repo, now=NOW, mode="auto"))["records"] if r["question"]]
    with pytest.raises(writes.Conflict):
        await question_links.undo(repo, "D-1", actor="me", now=NOW)


async def test_undo_takes_its_open_card_back_too(repo):
    s = await world(repo)
    d, mine, item = await ask(repo, "D-9")
    await repo.execute("update decisions set link_how = 'project', project_id = 2, created_at = ? where id = ?", (NOW - 7200, d))
    await repo.execute("update tasks set project_id = 2, key = 'SITE-1', seq = 1 where id = ?", (mine,))
    await repo.execute("update items set project_id = 2 where id = ?", (item,))
    await read(repo, d, SAID)
    t = await repo.first("select project_id, epic_id from tasks where id = ?", (mine,))
    assert t == {"project_id": 1, "epic_id": s["epic"]}
    await question_links.undo(repo, "D-9", actor="me", now=NOW + 1)
    assert await repo.first("select project_id, epic_id from tasks where id = ?", (mine,)) == {"project_id": 2, "epic_id": None}
    assert await repo.first("select project_id, epic_id from items where id = ?", (item,)) == {"project_id": 2, "epic_id": None}


async def test_the_undo_route_is_for_a_signed_in_person(make_app, client_for):
    app, repo = access_app(make_app)
    await world(repo)
    await repo.execute("update decisions set task_id = 1, project_id = 1, link_how = 'text'")
    tok = await add_token(repo, "agent", "read,write")
    async with client_for(app) as c:
        assert (await c.post("/api/decisions/D-1/link/undo", headers={**bearer(tok), **JSON})).status_code == 403
        me = {"Cf-Access-Jwt-Assertion": sign(claims()), **JSON}
        r = await c.post("/api/decisions/D-1/link/undo", headers=me)
        assert r.status_code == 200 and r.json()["task_key"] is None and r.json()["link"]["undo"] is False
        assert (await c.post("/api/decisions/D-1/link/undo", headers=me)).status_code == 409


# --- it goes where its work goes ---

TABLES = {
    "tasks": "select id, key, seq, project_id, epic_id, status, merged_into, refs from tasks order by id",
    "items": "select id, task_id, epic_id, project_id, filing from items order by id",
    "questions": "select id, task_id, epic_id, project_id, link_how from decisions order by id",
    "notes": "select id, subject_id, ref from doc_links order by id",
    "blocks": "select id, from_id, to_id from relations order by id",
    "messages": "select id, task_id from runner_messages order by id"}


async def snapshot(repo):
    return {k: await repo.query(v) for k, v in TABLES.items()}


async def full(repo):
    """A task in an epic with every kind of record: an issue, a pull request, a note, a message, something it blocks, an answered
    question and an open one, each with its own card in the same epic. And a task to merge into, in another epic."""
    e, e2 = await mk_epic(repo, title="Basket"), await mk_epic(repo, key="DEMO-E2", title="Search")
    await repo.execute("insert into projects(key, name, created_at) values ('SITE', 'Site', 0)")
    t, other, later = [await mk_task(repo, epic_id=x, summary=n) for x, n in ((e, "Sizes"), (e2, "Sizes again"), (e2, "Later"))]
    for ext, source in (("acme/app#7", "github-issues"), ("acme/app#8", "github")):
        await mk_item(repo, ext, t, source=source, project_id=1, filing="epic", cat="todo")
    await repo.execute("update tasks set refs = '[\"DEMO-90\", \"DEMO-91\"]' where id = ?", (t,))
    await repo.execute("update tasks set refs = '[\"DEMO-91\"]' where id = ?", (other,))
    await repo.execute("insert into doc_links(subject_type, subject_id, kind, ref, title, role, added_by, added_at) values ('task', ?, 'note', 'a.md', 'A', 'design', 'x', 1)", (t,))
    await repo.execute("insert into relations(kind, from_type, from_id, to_type, to_id, created_at) values ('blocks', 'task', ?, 'task', ?, 1)", (t, later))
    await repo.execute("insert into runner_messages(task_id, kind, target, text, runner, created_by, created_at) values (?, 'comment', 'x', 'hi', 'orca', 'me', 1)", (t,))
    cards = []
    for code, status in (("D-1", "answered"), ("D-2", "open")):
        d, card, item = await ask(repo, code, about=t)
        await repo.execute("update decisions set status = ?, project_id = 1 where id = ?", (status, d))
        await repo.execute("update tasks set epic_id = ?, status = ? where id = ?", (e, "todo" if status == "open" else "done", card))
        await repo.execute("update items set epic_id = ?, filing = 'epic' where id = ?", (e, item))
        cards.append(card)
    return {"t": t, "other": other, "later": later, "cards": cards, "e": e, "e2": e2}


async def test_all_of_it_goes_to_another_epic_and_back(repo):
    s = await full(repo)
    before = await snapshot(repo)
    for epic in ("DEMO-E2", "DEMO-E1"):
        await writes.patch_task(repo, key="DEMO-1", changes=TaskPatch(epic_key=epic), actor="me", now=NOW)
        at = {r["epic_id"] for r in await repo.query("select epic_id from tasks where id in (?, ?, ?)", (s["t"], *s["cards"]))}
        at |= {r["epic_id"] for r in await repo.query("select epic_id from items")}
        assert at == {s["e2"] if epic == "DEMO-E2" else s["e"]}
    assert await snapshot(repo) == before


async def test_a_card_placed_elsewhere_stays_there(repo):
    s = await full(repo)
    await repo.execute("update tasks set epic_id = null where id = ?", (s["cards"][0],))
    await writes.patch_task(repo, key="DEMO-1", changes=TaskPatch(epic_key="DEMO-E2"), actor="me", now=NOW)
    assert [(await repo.first("select epic_id from tasks where id = ?", (c,)))["epic_id"] for c in s["cards"]] == [None, s["e2"]]


async def test_all_of_it_goes_to_another_project_and_back(repo):
    s = await full(repo)
    before = await snapshot(repo)
    plan = await moves.move_one(repo, key="DEMO-1", dst="SITE", actor="me", now=NOW)
    assert {r["project_id"] for r in await repo.query("select project_id from tasks where id in (?, ?, ?)", (s["t"], *s["cards"]))} == {2}
    assert {r["project_id"] for r in await repo.query("select project_id from items union select project_id from decisions")} == {2}
    assert await moves.undo_one(repo, plan, actor="me", now=NOW + 1)
    assert await snapshot(repo) == before
    assert await repo.query("select * from key_redirects") == []


async def test_a_move_that_was_moved_on_is_not_undone(repo):
    await full(repo)
    plan = await moves.move_one(repo, key="DEMO-1", dst="SITE", actor="me", now=NOW)
    await mk_epic(repo, key="SITE-E1", project="SITE")
    await writes.patch_task(repo, key="SITE-1", changes=TaskPatch(epic_key="SITE-E1"), actor="me", now=NOW)
    before = await snapshot(repo)
    assert not await moves.undo_one(repo, plan, actor="me", now=NOW + 1)
    assert await snapshot(repo) == before


async def test_all_of_it_goes_into_another_task_and_back(repo):
    s = await full(repo)
    before = await snapshot(repo)
    await writes.merge_tasks(repo, key="DEMO-1", into="DEMO-2", actor="me", now=NOW)
    after = await snapshot(repo)
    records = [i for i in after["items"] if i["task_id"] == s["other"]]
    assert len(records) == 2 and {d["task_id"] for d in after["questions"]} == {s["other"]}
    assert after["notes"][0]["subject_id"] == after["blocks"][0]["from_id"] == after["messages"][0]["task_id"] == s["other"]
    assert {t["epic_id"] for t in after["tasks"] if t["id"] in s["cards"]} == {s["e2"]}
    (row,) = [r for r in (await autofile.suggestions(repo, now=NOW))["auto"] if r["by_hand"]]
    assert (row["task_key"], row["target_key"]) == ("DEMO-1", "DEMO-2")
    await autofile.undo(repo, suggestion_id=row["id"], actor="me", now=NOW + 1)
    assert await snapshot(repo) == before


async def test_what_the_other_task_has_already_stays_behind(repo):
    s = await full(repo)
    await repo.execute("insert into doc_links(subject_type, subject_id, kind, ref, title, role, added_by, added_at) values ('task', ?, 'note', 'a.md', 'A', 'design', 'y', 1)", (s["other"],))
    await repo.execute("insert into relations(kind, from_type, from_id, to_type, to_id, created_at) values ('blocks', 'task', ?, 'task', ?, 1)", (s["t"], s["other"]))
    before = await snapshot(repo)
    await writes.merge_tasks(repo, key="DEMO-1", into="DEMO-2", actor="me", now=NOW)
    assert (await repo.first("select count(*) as n from relations where from_id = to_id"))["n"] == 0
    row = await repo.first("select id from filing_suggestions where state = 'accepted'")
    await autofile.undo(repo, suggestion_id=row["id"], actor="me", now=NOW + 1)
    assert await snapshot(repo) == before


async def test_the_suggested_project_move_can_be_undone(repo):
    s = await full(repo)
    before = await snapshot(repo)
    await repo.execute("insert into filing_suggestions(subject_type, subject_id, target_type, target_id, score, rank, reasons, state, created_at, updated_at, by_reader) "
                       "values ('task', ?, 'project', 2, 0.9, 1, '[]', 'open', 1, 1, 1)", (s["t"],))
    await repo.execute("update tasks set epic_id = null where id in (?, ?, ?)", (s["t"], *s["cards"]))
    await repo.execute("update items set epic_id = null, filing = 'standalone'")
    before = await snapshot(repo)
    await autofile.accept(repo, suggestion_id=1, actor="me", now=NOW)
    assert (await key(repo, "tasks", s["t"])).startswith("SITE-")
    await autofile.undo(repo, suggestion_id=1, actor="me", now=NOW + 1)
    assert await snapshot(repo) == before


@pytest.mark.parametrize("question, key", [("Merge shop#7 now?", "SHOP-1"), ("Merge acme/shop#7 (shop#7)?", "SHOP-1"), ("Merge shop#7 or app#9?", None), ("Merge shop#8?", None)])
async def test_a_pull_request_named_with_its_repo_links_in_any_project(repo, question, key):
    """A question from a chat whose project is only a guess (loopboard#111)."""
    from collections import Counter
    ops = await mk_epic(repo, "OPS-E1", project="OPS")
    e = await mk_epic(repo, "SHOP-E1", project="SHOP")
    t = await mk_task(repo, epic_id=e, summary="Prices")
    await mk_item(repo, "acme/shop#7", t, source="github", title="feat: prices")
    guess = (await repo.first("select project_id from epics where id = ?", (ops,)))["project_id"]
    *_, keys, _ = await link_rule(repo, {"D-1": rule_input(question, [], None, project_id=guess)}, out=Counter())
    assert keys.get("D-1", (None,))[0] == key
