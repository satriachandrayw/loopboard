"""The filing reader (docs/design-filing-reader.md): what is read, what an answer is worth, Undo, and what a bad answer can do."""
import json

import pytest

from loopboard import autofile, reader, task_fill, writes
from loopboard.issue_links import ISSUE_WAIT_SECONDS
from loopboard.model import AUTO_DONE_WHEN, FilingIn, ProposalIn, ReadIn, TaskPatch
from tests.test_autofile import records
from tests import test_reads
from tests.test_reads import NOW, mk_epic

BODY = ("Buyers cannot see which size they picked.\n\nThe basket should name the size of every pair. "
        "It is finished when each line of the basket shows its size.")


async def mk_task(repo, **kw):
    t = await test_reads.mk_task(repo, **kw)
    await repo.execute("update tasks set created_at = ? where id = ?", (NOW - 60, t))
    return t


async def mk_item(repo, ext, **kw):
    i = await test_reads.mk_item(repo, ext, **kw)
    await repo.execute("update items set created_at = ? where id = ?", (NOW - 60, i))
    return i


REAL = dict(reader.SURE)
CUTS = {"epic": 70, "task": 70, "change": 70, "same": 70, "note": 70, "project": 70, "asked_task": 70, "asked_epic": 70, "asked_project": 70}


@pytest.fixture(autouse=True)
def cuts(monkeypatch):
    monkeypatch.setattr(reader, "SURE", dict(CUTS))


async def world(repo):
    """Two projects; a task the board made for an issue, a look-alike task, an open pull request with no task."""
    basket = await mk_epic(repo, title="Basket")
    await repo.execute("insert into projects(key, name, created_at) values ('SITE', 'Site', 0)")
    other = await mk_epic(repo, key="DEMO-E2", title="Search")
    issue = await mk_item(repo, "acme/app#7", source="github-issues", title="Basket hides the size", cat="todo", project_id=1, filing="unfiled")
    await repo.execute("update items set body = ? where id = ?", (BODY, issue))
    await writes.set_filing(repo, item_id=issue, body=FilingIn(filing="standalone"), actor="x", now=NOW)
    # as ingest makes it: no person had a hand in it
    task = (await repo.first("select task_id from items where id = ?", (issue,)))["task_id"]
    await repo.execute("drop trigger events_no_delete")
    await repo.execute("delete from events")
    twin = await mk_task(repo, epic_id=basket, summary="Size of each pair in the basket")
    pr = await mk_item(repo, "acme/app#8", source="github", title="Name the size on basket lines", cat="review", project_id=1, filing="unfiled")
    return {"basket": basket, "other": other, "issue": issue, "task": task, "twin": twin, "pr": pr}


async def key(repo, table, i):
    return (await repo.first(f"select key from {table} where id = ?", (i,)))["key"]


class Clef:
    """The second reader: says what it is told to, else the first model's own word."""

    def __init__(self, says=None, fail=False):
        self.says, self.fail, self.asked = says or {}, fail, []

    async def __call__(self, body):
        self.asked.append(body)
        if self.fail:
            raise TimeoutError
        return {"result": {"answers": {q: {"choice": self.says.get(q, "none")} for q in body["questions"]}}}


async def answers(repo, *given, now=NOW):
    """Answers for what the board hands out: {ref: fields}."""
    given = dict(given)
    got = await reader.work(repo, now=now, mode="auto")
    return [ReadIn(ref=r["ref"], hash=r["hash"], **given[r["ref"]]) for r in got["records"] if r["ref"] in given]


async def take(repo, *given, clef=None, mode="auto", now=NOW):
    a = await answers(repo, *given, now=now)
    says = {k: v for x in a for k, v in (("epic", x.epic), ("task", x.task), ("note", x.note), ("project", x.project)) if v}
    return await reader.take(repo, a, ai=clef or Clef(says), now=now, mode=mode)


async def snapshot(repo):
    """Everything a filing may change, without the clocks and the history."""
    return {
        "tasks": await repo.query("select id, key, project_id, epic_id, status, merged_into, refs from tasks order by id"),
        "items": await repo.query("select id, task_id, epic_id, project_id, filing from items order by id"),
        "docs": await repo.query("select subject_type, subject_id, ref, role from doc_links order by id")}


NOTE = {"ref": "designs/Basket - Design.md", "title": "Basket - Design", "about": "What the basket shows", "role": "design"}


async def test_off_hands_out_and_takes_nothing(repo):
    await world(repo)
    assert await reader.work(repo, now=NOW, mode="off") == {"mode": "off", "records": [], "left": 0}
    a = await answers(repo, ("task:1", {}))
    with pytest.raises(writes.Conflict):
        await reader.take(repo, a, ai=Clef(), now=NOW, mode="off")
    with pytest.raises(writes.Conflict):  # with no second reader nothing is sure
        await reader.take(repo, a, ai=None, now=NOW, mode="auto")


async def test_hands_out_what_is_new_with_only_what_may_be_chosen(repo):
    s = await world(repo)
    got = await reader.work(repo, now=NOW, mode="auto")
    by = {r["ref"]: r for r in got["records"]}
    assert by[f"item:{s['pr']}"]["asks"] == ["task"] and by[f"item:{s['pr']}"]["change"]
    mine = by[f"task:{s['task']}"]
    assert {"epic", "task", "note", "project"} <= set(mine["asks"]) and BODY[:20] in mine["text"]
    assert await key(repo, "tasks", s["task"]) not in [t["key"] for t in mine["tasks"]]
    assert {e["key"] for e in got["epics"]} == {await key(repo, "epics", s["basket"]), await key(repo, "epics", s["other"])}


async def file_epic(repo, s):
    return ("task", s["task"]), {"epic": await key(repo, "epics", s["basket"]), "epic_sure": 90, "project": "DEMO", "why": "It is about the basket."}


async def file_task(repo, s):
    return ("task", s["task"]), {"task": await key(repo, "tasks", s["twin"]), "task_sure": 90}


async def file_pr(repo, s):
    return ("item", s["pr"]), {"task": await key(repo, "tasks", s["twin"]), "task_sure": 90}


async def file_note(repo, s):
    return ("task", s["task"]), {"note": NOTE["ref"], "note_sure": 90, "notes": [NOTE]}


async def file_new_task(repo, s):
    i = await mk_item(repo, "acme/app#9", source="github-issues", title="Show stock in the basket", cat="todo", project_id=1, filing="unfiled")
    return ("item", i), {"epic": await key(repo, "epics", s["basket"]), "epic_sure": 90}


async def file_project(repo, s):
    i = await mk_item(repo, "acme/lost#1", source="github-issues", title="Landing page text", cat="todo", filing="unfiled")
    await repo.execute("update items set project_id = null where id = ?", (i,))
    return ("item", i), {"project": "SITE", "project_sure": 90}


KINDS = [file_epic, file_task, file_pr, file_note, file_new_task, file_project]


@pytest.mark.parametrize("kind", KINDS)
async def test_undo_puts_back_every_kind_of_filing(repo, kind):
    s = await world(repo)
    (stype, sid), said = await kind(repo, s)
    before = await snapshot(repo)
    out = await take(repo, (f"{stype}:{sid}", said))
    assert sum(out["filed"].values()) == 1 and await snapshot(repo) != before
    [rec] = await records(repo, "auto")
    assert (rec["subject_type"], rec["subject_id"], rec["by_reader"]) == (stype, sid, 1)
    assert "both checks agree" in rec["reasons"]
    listed = await autofile.suggestions(repo, now=NOW)
    assert [(a["id"], a["target_type"]) for a in listed["auto"]] == [(rec["id"], rec["target_type"])]
    await autofile.undo(repo, suggestion_id=rec["id"], actor="owner", now=NOW + 5)
    after = await snapshot(repo)
    if kind is file_new_task:  # the task it made stays in the history, canceled
        assert after["tasks"].pop()["status"] == "canceled"
    assert after == before
    # and it is never filed there again
    await repo.execute("delete from filing_reads")
    again = await take(repo, (f"{stype}:{sid}", said), now=NOW + 10)
    assert not again["filed"]
    if kind is not file_new_task:
        assert await snapshot(repo) == before


@pytest.mark.parametrize("kind", KINDS)
async def test_one_tap_files_every_kind_of_suggestion(repo, kind):
    s = await world(repo)
    (stype, sid), said = await kind(repo, s)
    before = await snapshot(repo)
    out = await take(repo, (f"{stype}:{sid}", said), mode="suggest")
    assert not out["filed"] and sum(out["suggested"].values()) == 1 and await snapshot(repo) == before
    listed = await autofile.suggestions(repo, now=NOW)
    [row] = listed["items" if stype == "item" else "tasks"]
    assert row["by_reader"] and row["sure"]
    await autofile.accept(repo, suggestion_id=row["id"], actor="owner", now=NOW + 5)
    assert await snapshot(repo) != before
    assert not (await autofile.suggestions(repo, now=NOW + 5))["items" if stype == "item" else "tasks"]


async def test_when_the_readers_differ_only_an_epic_is_still_offered(repo):
    s = await world(repo)
    before = await snapshot(repo)
    for kind, offered in ((file_epic, 1), (file_task, 0), (file_note, 0), (file_pr, 0)):
        (stype, sid), said = await kind(repo, s)
        out = await take(repo, (f"{stype}:{sid}", said), clef=Clef({}))  # the second one says none
        assert not out["filed"] and sum(out["suggested"].values()) == offered
        await repo.execute("delete from filing_reads")
    assert await snapshot(repo) == before


def test_only_what_was_right_often_enough_files_by_itself():
    """Measured (docs/design-filing-reader.md). A lower cut, or one for the others, needs a new measurement first."""
    assert REAL == {"epic": 85, "task": None, "change": None, "same": None, "note": 90, "project": 90,
                    "asked_task": 75, "asked_epic": 90, "asked_project": 90}


async def test_a_second_run_changes_nothing(repo):
    s = await world(repo)
    subject, said = await file_epic(repo, s)
    await take(repo, (f"task:{subject[1]}", said), (f"item:{s['pr']}", {}))
    n = (await repo.first("select count(*) as n from events"))["n"]
    got = await reader.work(repo, now=NOW, mode="auto")
    assert not {f"task:{subject[1]}", f"item:{s['pr']}"} & {r["ref"] for r in got["records"]}
    a = [ReadIn(ref=f"task:{subject[1]}", hash="x", **said)]
    assert (await reader.take(repo, a, ai=Clef({"epic": said["epic"]}), now=NOW, mode="auto"))["read"] == 0
    assert (await repo.first("select count(*) as n from events"))["n"] == n


async def test_a_failed_second_reader_files_and_stores_nothing(repo):
    s = await world(repo)
    subject, said = await file_epic(repo, s)
    before = await snapshot(repo)
    out = await take(repo, (f"task:{subject[1]}", said), clef=Clef(fail=True))
    assert (out["read"], out["later"]) == (0, 1) and await snapshot(repo) == before
    assert await records(repo) == [] and await repo.query("select * from filing_reads") == []


async def test_a_slow_second_reader_files_nothing(repo, monkeypatch):
    import asyncio
    s = await world(repo)
    subject, said = await file_epic(repo, s)
    monkeypatch.setattr(reader, "CLEF_SECONDS", 0.01)

    async def slow(body):
        await asyncio.sleep(1)
    out = await take(repo, (f"task:{subject[1]}", said), clef=slow)
    assert (out["read"], out["later"]) == (0, 1) and await records(repo) == []


@pytest.mark.parametrize("said", [
    {"epic": "DEMO-E99", "epic_sure": 99}, {"epic": "DEMO-1", "epic_sure": 99}, {"task": "DEMO-404", "task_sure": 99},
    {"task": "'; drop table items; --", "task_sure": 99}, {"project": "NOPE", "project_sure": 99},
    {"note": "designs/Not offered.md", "note_sure": 99, "notes": [NOTE]}])
async def test_an_answer_that_names_nothing_offered_does_nothing(repo, said):
    s = await world(repo)
    before = await snapshot(repo)
    out = await take(repo, (f"task:{s['task']}", said))
    assert out["read"] == 1 and not out["filed"] and not out["suggested"]
    assert await snapshot(repo) == before and await records(repo) == []


async def test_below_the_cut_and_with_no_cut_it_only_suggests(repo, monkeypatch):
    s = await world(repo)
    subject, said = await file_epic(repo, s)
    assert not (await take(repo, (f"task:{subject[1]}", {**said, "epic_sure": 69})))["filed"]
    await repo.execute("delete from filing_reads")
    monkeypatch.setattr(reader, "SURE", {**CUTS, "epic": None})
    assert not (await take(repo, (f"task:{subject[1]}", {**said, "epic_sure": 100})))["filed"]
    assert not (await take(repo, (f"task:{subject[1]}", said), mode="suggest", now=NOW + 1))["filed"]


async def test_two_best_epics_are_offered_even_when_it_said_none(repo):
    s = await world(repo)
    one, two = await key(repo, "epics", s["basket"]), await key(repo, "epics", s["other"])
    await take(repo, (f"task:{s['task']}", {"epic": one, "epic2": two, "epic_sure": 60}), clef=Clef({"epic": two}))
    rows = (await autofile.suggestions(repo, now=NOW))["tasks"]
    assert [(r["target_key"], r["rank"]) for r in rows] == [(one, 1), (two, 2)]
    await repo.execute("delete from filing_reads")
    await take(repo, (f"task:{s['task']}", {"epic": None, "epic2": two}))
    [row] = (await autofile.suggestions(repo, now=NOW))["tasks"]
    assert row["target_key"] == two and "it may fit no epic" in row["reasons"]
    assert (await repo.first("select no_epic from tasks where id = ?", (s["task"],)))["no_epic"] is None  # only a person says that
    await writes.patch_task(repo, key=await key(repo, "tasks", s["task"]), changes=TaskPatch(no_epic=True), actor="owner", now=NOW)
    assert not (await autofile.suggestions(repo, now=NOW))["tasks"]


async def test_the_word_rules_leave_a_suggestion_of_the_reader_alone(repo):
    s = await world(repo)
    subject, said = await file_epic(repo, s)
    await take(repo, (f"task:{subject[1]}", {**said, "epic_sure": 60}))
    before = await records(repo)
    await autofile.run(repo, now=NOW + 60, mode="auto")
    assert [r for r in await records(repo) if r["by_reader"]] == before


async def test_what_a_person_did_or_wrote_wins(repo):
    s = await world(repo)
    basket = await key(repo, "epics", s["basket"])
    k = await key(repo, "tasks", s["task"])
    # a person's change on the task: it never joins another one by itself
    await writes.patch_task(repo, key=k, changes=TaskPatch(priority="high"), actor="owner", now=NOW)
    ref, said = (f"task:{s['task']}", {"task": await key(repo, "tasks", s["twin"]), "task_sure": 99})
    out = await take(repo, (ref, said))
    assert not out["filed"] and not out["suggested"]
    # an epic given by hand is not asked about, nor is one the source names
    await writes.patch_task(repo, key=k, changes=TaskPatch(epic_key=basket), actor="owner", now=NOW)
    await repo.execute("delete from filing_reads")
    assert "epic" not in {r["ref"]: r for r in (await reader.work(repo, now=NOW, mode="auto"))["records"]}[ref]["asks"]
    await writes.patch_task(repo, key=k, changes=TaskPatch(epic_key=None), actor="owner", now=NOW)
    out = await take(repo, (ref, {"epic": basket, "epic_sure": 99}))  # taken out by hand: not put back
    assert not out["filed"] and not out["suggested"]
    await repo.execute("update items set named_key = ? where id = ?", (basket, s["issue"]))
    await repo.execute("delete from filing_reads")
    got = {r["ref"]: r for r in (await reader.work(repo, now=NOW, mode="auto"))["records"]}
    assert not {"epic", "task"} & set(got[ref]["asks"])


async def test_an_issue_an_orca_item_waits_for_is_left_alone(repo):
    await world(repo)
    issue = await mk_item(repo, "acme/app#20", source="github-issues", title="Later", cat="todo", project_id=1, filing="unfiled")
    item = await mk_item(repo, "helper#1", source="orca", title="Later too", cat="todo", project_id=1, filing="unfiled")
    refs = {f"item:{issue}", f"item:{item}"}
    assert refs <= {r["ref"] for r in (await reader.work(repo, now=NOW, mode="auto"))["records"]}
    await repo.execute("update items set issue_ref = 'acme/app#20' where id = ?", (item,))
    assert f"item:{issue}" not in {r["ref"] for r in (await reader.work(repo, now=NOW, mode="auto"))["records"]}


@pytest.mark.parametrize("comes", ["not yet", "unfiled", "filed"])
async def test_an_item_that_waits_for_its_issue_is_neither_read_nor_filed(repo, comes):
    """The reader keeps the same wait as the word rules (GitHub issue #112), also for an answer that was on its way."""
    s = await world(repo)
    item = await mk_item(repo, "helper#1", source="orca", title="Size of each pair in the basket", cat="todo", project_id=1, filing="unfiled")
    said = {"task": await key(repo, "tasks", s["twin"]), "task_sure": 95}
    a = await answers(repo, (f"item:{item}", said))
    assert len(a) == 1
    await repo.execute("update items set issue_ref = 'acme/app#20' where id = ?", (item,))
    if comes != "not yet":
        await mk_item(repo, "acme/app#20", source="github-issues", title="Later", cat="todo", project_id=1,
                      filing="unfiled" if comes == "unfiled" else "standalone")
    out = await reader.take(repo, a, ai=Clef({"task": said["task"]}), now=NOW, mode="auto")
    assert (out["read"], out["dropped"], out["filed"]) == (0, 1, {})
    late = NOW - 60 + ISSUE_WAIT_SECONDS
    assert f"item:{item}" not in {r["ref"] for r in (await reader.work(repo, now=late - 1, mode="auto"))["records"]}
    assert f"item:{item}" in {r["ref"] for r in (await reader.work(repo, now=late, mode="auto"))["records"]}


async def test_a_record_that_changed_meanwhile_waits_for_the_next_run(repo):
    s = await world(repo)
    subject, said = await file_epic(repo, s)
    a = await answers(repo, (f"task:{subject[1]}", said))
    await repo.execute("update items set body = 'Something else entirely' where id = ?", (s["issue"],))
    out = await reader.take(repo, a, ai=Clef({"epic": said["epic"]}), now=NOW, mode="auto")
    assert (out["read"], out["later"], out["filed"]) == (0, 1, {})


async def test_goal_and_done_when_are_the_sources_own_words(repo):
    s = await world(repo)
    k = await key(repo, "tasks", s["task"])
    was = await repo.first("select goal, done_when from tasks where key = ?", (k,))
    assert was["done_when"] == AUTO_DONE_WHEN
    a = {"goal": "Buyers love it", "done_when": "All sizes are blue"}  # nowhere in the record
    await take(repo, (f"task:{s['task']}", a))
    assert await repo.first("select goal, done_when from tasks where key = ?", (k,)) == was
    await repo.execute("delete from filing_reads")
    await take(repo, (f"task:{s['task']}", {"done_when": "It is finished when each line  of the basket shows its size."}))
    now = await repo.first("select goal, done_when, text_from_source from tasks where key = ?", (k,))
    assert now["done_when"] == "It is finished when each line of the basket shows its size." and now["text_from_source"] == 1
    n = (await repo.first("select count(*) as n from events"))["n"]
    await task_fill.run(repo, actor="cron", via="cron", now=NOW + 60)
    assert (await repo.first("select count(*) as n from events"))["n"] == n  # it stays, and nothing writes it twice
    # the source took those words back: so does the task
    await repo.execute("update items set body = 'Buyers cannot see which size they picked.' where id = ?", (s["issue"],))
    await task_fill.run(repo, actor="x", via="ingest", now=NOW + 90, tasks=[s["task"]])
    assert (await repo.first("select done_when from tasks where key = ?", (k,)))["done_when"] == AUTO_DONE_WHEN


async def loose_world(repo, n=3):
    await world(repo)
    refs = []
    for i in range(n):
        t = await mk_task(repo, summary=f"Shoe museum room {i}")
        refs.append(f"task:{t}")
    seen = await reader.work(repo, now=NOW, mode="auto")
    for i in range(0, len(seen["records"]), 5):
        await reader.take(repo, [ReadIn(ref=r["ref"], hash=r["hash"]) for r in seen["records"][i:i + 5]], ai=Clef(), now=NOW, mode="auto")
    return [await key(repo, "tasks", int(r[5:])) for r in refs]


async def test_three_that_fit_nothing_lead_to_one_proposal_a_person_decides(repo):
    keys = await loose_world(repo)
    got = await reader.work(repo, now=NOW, mode="auto")
    assert set(keys) <= {t["key"] for t in got["loose"]} and not got["records"]
    g = {"project": "DEMO", "title": "Shoe museum", "goal": "Visitors see old shoes."}
    assert (await reader.propose(repo, [ProposalIn(**g, members=[*keys[:2], "DEMO-999"])], now=NOW, mode="auto"))["proposed"] == 0  # two are too few
    before = await snapshot(repo)
    assert (await reader.propose(repo, [ProposalIn(**g, members=keys)], now=NOW, mode="auto"))["proposed"] == 1
    assert await snapshot(repo) == before  # nothing is made
    assert (await reader.propose(repo, [ProposalIn(**g, members=keys)], now=NOW, mode="auto"))["proposed"] == 0
    assert (await reader.work(repo, now=NOW, mode="auto"))["loose"] == []
    [p] = (await autofile.suggestions(repo, now=NOW))["proposals"]
    assert (p["project_key"], p["title"], [m["key"] for m in p["members"]], p["new_project"]) == ("DEMO", "Shoe museum", keys, False)
    done = await reader.decide(repo, proposal_id=p["id"], yes=True, actor="owner", now=NOW)
    rows = await repo.query("select e.key from tasks t join epics e on e.id = t.epic_id where t.key in (?, ?, ?)", keys)
    assert [r["key"] for r in rows] == [done["epic_key"]] * 3
    with pytest.raises(writes.Conflict):
        await reader.decide(repo, proposal_id=p["id"], yes=False, actor="owner", now=NOW)


async def test_a_new_project_is_proposed_too_and_a_no_is_final(repo):
    keys = await loose_world(repo)
    g = ProposalIn(project="MUSEUM", new_name="Museum", title="First rooms", goal="Visitors see old shoes.", members=keys)
    assert (await reader.propose(repo, [g], now=NOW, mode="auto"))["proposed"] == 1
    [p] = await reader.proposals(repo)
    assert p["new_project"] and p["project_key"] == "MUSEUM"
    await reader.decide(repo, proposal_id=p["id"], yes=False, actor="owner", now=NOW)
    assert (await reader.propose(repo, [g], now=NOW, mode="auto"))["proposed"] == 0
    await repo.execute("delete from filing_proposals")
    await reader.propose(repo, [g], now=NOW, mode="auto")
    [p] = await reader.proposals(repo)
    await reader.decide(repo, proposal_id=p["id"], yes=True, actor="owner", now=NOW)
    rows = await repo.query("select t.key from tasks t join projects p on p.id = t.project_id where p.key = 'MUSEUM' and t.epic_id is not null")
    assert len(rows) == 3


async def test_a_task_that_goes_to_another_project_is_read_again_there(repo):
    s = await world(repo)
    out = await take(repo, (f"task:{s['task']}", {"project": "SITE", "project_sure": 99}))
    assert not out["filed"] and out["suggested"] == {"project": 1}  # its key would change: a person decides
    [row] = (await autofile.suggestions(repo, now=NOW))["tasks"]
    await autofile.accept(repo, suggestion_id=row["id"], actor="owner", now=NOW)
    assert (await key(repo, "tasks", s["task"])).startswith("SITE-")
    assert f"task:{s['task']}" in {r["ref"] for r in (await reader.work(repo, now=NOW, mode="auto"))["records"]}


async def test_secrets_in_a_record_are_not_sent(repo):
    s = await world(repo)
    await repo.execute("update items set body = 'password=hunter2hunter2 for the basket' where id = ?", (s["issue"],))
    assert "hunter2" not in json.dumps(await reader.work(repo, now=NOW, mode="auto"))


async def test_undo_after_a_person_moved_it_is_refused(repo):
    s = await world(repo)
    (_, sid), said = await file_task(repo, s)
    await take(repo, (f"task:{sid}", said))
    [rec] = await records(repo, "auto")
    await repo.execute("update tasks set merged_into = null where id = ?", (sid,))
    with pytest.raises(writes.Conflict):
        await autofile.undo(repo, suggestion_id=rec["id"], actor="owner", now=NOW)
    assert (await records(repo, "moved"))[0]["id"] == rec["id"]


async def test_the_undone_task_keeps_its_records_where_they_were_when_new_ones_came(repo):
    s = await world(repo)
    (_, sid), said = await file_task(repo, s)
    await take(repo, (f"task:{sid}", said))
    assert (await repo.first("select status, merged_into from tasks where id = ?", (sid,))) == {"status": "canceled", "merged_into": s["twin"]}
    await repo.execute("update items set task_id = ? where id = ?", (s["twin"], s["pr"]))  # came to the twin later
    [rec] = await records(repo, "auto")
    await autofile.undo(repo, suggestion_id=rec["id"], actor="owner", now=NOW)
    assert (await repo.first("select task_id from items where id = ?", (s["issue"],)))["task_id"] == sid
    assert (await repo.first("select task_id from items where id = ?", (s["pr"],)))["task_id"] == s["twin"]


@pytest.mark.parametrize("undone", [False, True])
async def test_a_note_the_reader_linked_does_not_keep_an_empty_task(repo, undone):
    s = await world(repo)
    (_, sid), said = await file_note(repo, s)
    await take(repo, (f"task:{sid}", said))
    [rec] = await records(repo, "auto")
    if undone:
        await autofile.undo(repo, suggestion_id=rec["id"], actor="owner", now=NOW)
    await writes.link_item(repo, item_id=s["issue"], task_key=await key(repo, "tasks", s["twin"]), actor="owner", now=NOW)
    assert (await repo.first("select status from tasks where id = ?", (sid,)))["status"] == "canceled"


async def test_routes(make_app, client_for):
    from tests.test_auth import add_token, bearer
    app, repo = make_app(clock=lambda: NOW, reader=("auto", Clef()))
    s = await world(repo)
    w, r = bearer(await add_token(repo, name="writer", scopes="read,write")), bearer(await add_token(repo, name="r", scopes="read"))
    async with client_for(app) as c:
        got = (await c.get("/api/filing-reader?limit=40", headers=r)).json()
        mine = next(x for x in got["records"] if x["ref"] == f"task:{s['task']}")
        body = {"answers": [{"ref": mine["ref"], "hash": mine["hash"]}]}
        assert (await c.post("/api/filing-reader", headers=r, json=body)).status_code == 403
        assert (await c.post("/api/filing-reader", headers=w, json=body)).json()["read"] == 1
        assert (await c.post("/api/filing-reader", headers=w, json={"answers": [{"ref": "task:1", "hash": "x", "epic": 5}]})).status_code == 422
        assert (await c.post("/api/filing-proposals/9/accept", headers={**w, "Content-Type": "application/json"})).status_code == 404
    off, _ = make_app(clock=lambda: NOW)
    assert off.state.reader is None


async def test_0037_keeps_every_suggestion(repo):
    from tests.fakes.d1 import FakeD1
    from loopboard.db import Repo
    db = FakeD1()
    db.apply_migrations(upto="0036_no_epic.sql")
    old = Repo(db)
    await old.execute("insert into filing_suggestions(id, subject_type, subject_id, target_type, target_id, score, rank, sure, reasons, state, "
                      "decided_by, created_at, updated_at) values (9, 'item', 1, 'task', 2, 0.5, 1, 1, '[\"x\"]', 'undone', 'owner', 3, 4)")
    before = await old.query("select * from filing_suggestions")
    db.apply_migrations(upto="0037_reader.sql")
    assert await old.query("select * from filing_suggestions") == [{**before[0], "by_reader": 0, "detail": None}]
