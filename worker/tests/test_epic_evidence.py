"""What the text of a task's records says about its epic (docs/design-auto-filing.md, What the text says)."""
import json

import pytest

from loopboard import autofile, writes
from loopboard import epic_evidence as ee
from loopboard.autofile_match import Match
from loopboard.model import TaskIn, TaskPatch
from loopboard.source_text import epics_said, task_text
from tests.test_autofile_match import epic, item, task
from tests.test_reads import NOW, mk_epic, mk_item, mk_task

EPICS = [epic(50, "Loading"), epic(51, "Payments"), epic(52, "Old work", board="done"),
         epic(53, "Dropped", manual="canceled"), epic(60, "Elsewhere", project=2, key="OTHER-E1")]
PARENT = [task(1, "Loading plan", epic=50), task(2, "Pay page", epic=51)]
REQUESTS = [item(11, "Loading plan", task_id=1, source="github-issues", ext="acme/app#7", cat="todo"),
            item(12, "Pay page", task_id=2, source="github-issues", ext="acme/app#8", cat="todo")]


def find(body, *, source="orca", ext="bot#3", words=None, old_keys=None, more=(), **over):
    links = [item(30, "Work", task_id=3, source=source, ext=ext, cat="todo", **over), *more]
    t = task(3, "Something new")
    return ee.find([*PARENT, t], EPICS, [*REQUESTS, *links], {30: body, 31: body}, by_text={3: words} if words else {}, old_keys=old_keys)


def sure(ev):
    return [(m.target_id, m.sure) for m in ev.matches.get(3, [])]


def test_reading_the_epic_line():
    assert epics_said("Why it matters.\n\nEpic: DEMO-E2") == {"DEMO-E2"}
    assert epics_said("**Epic:** DEMO-E2 (Loading)\n- epic: none") == {"DEMO-E2", "none"}
    assert epics_said("The epic DEMO-E2 is done. This epic: nonesuch") == set()
    assert task_text("Retry a lost upload.\n\nEpic: DEMO-E2")["description"] == "Retry a lost upload."
    first = task_text("Epic: DEMO-E2\n\nRetry a lost upload.")
    assert (first["goal"], first["description"]) == ("Retry a lost upload.", "Retry a lost upload.")
    assert task_text("Epic: none") is None
    assert task_text("Fix it.\n\n**Acceptance:** uploads finish.")["done_when"] == "uploads finish."


def test_a_line_that_names_the_epic_is_sure():
    assert sure(find("Epic: DEMO-E50")) == [(50, True)]
    assert sure(find("Epic: DEMO-E52")) == [(52, True)]  # a closed epic, when it is named
    assert sure(find("Epic: OLD-E1", old_keys={"OLD-E1": 51})) == [(51, True)]


@pytest.mark.parametrize("body", ["Epic: DEMO-E53", "Epic: OTHER-E1", "Epic: DEMO-E99", "Like DEMO-E50."])
def test_no_evidence(body):
    assert sure(find(body)) == []


def test_two_named_epics_are_suggestions():
    assert sure(find("Epic: DEMO-E50\nEpic: DEMO-E51")) == [(50, False), (51, False)]


def test_work_made_for_a_request_takes_its_epic():
    assert sure(find("GitHub issue: #7", source="paperclip", ext="OPS-1")) == [(50, True)]
    assert sure(find("GitHub issue: https://github.com/acme/app/issues/8", source="paperclip", ext="OPS-1")) == [(51, True)]
    assert sure(find("See #7 for more.", source="paperclip", ext="OPS-1")) == []


def test_a_change_takes_the_epic_of_the_request_it_closes():
    assert sure(find("", source="github", ext="acme/app#9", closes=[7])) == [(50, True)]
    assert sure(find("", source="github", ext="acme/other#9", closes=[7])) == []
    assert sure(find("", source="github", ext="acme/app#9", closes=[7, 8])) == [(50, False), (51, False)]


def test_a_part_is_sure_only_when_its_words_agree():
    part = dict(body="Part of #7, slice 2.", source="github-issues", ext="acme/app#9")
    assert sure(find(**part)) == [(50, False)]
    assert sure(find(**part, words=[Match(50, 0.5)])) == [(50, True)]
    assert sure(find(**part, words=[Match(50, 0.4)])) == [(50, False)]
    assert sure(find(**part, words=[Match(51, 0.9, True)])) == [(50, False), (51, False)]


def test_fits_none():
    assert find("Epic: none").fits_none == [3]
    both = find("Epic: none\nEpic: DEMO-E50")
    assert both.fits_none == [] and sure(both) == [(50, False)]
    assert find("Epic: none", source="github", ext="acme/app#9").fits_none == []


async def seed(repo, body):
    e = await mk_epic(repo, title="Loading")
    t = await mk_task(repo, summary="Something new")
    i = await mk_item(repo, "bot#3", source="orca", title="Something new", task_id=t, filing="standalone", project_id=1, cat="in_progress")
    await repo.execute("update items set body = ? where id = ?", (body, i))
    return e, await repo.first("select * from tasks where id = ?", (t,))


async def row(repo, t):
    return await repo.first("select epic_id, no_epic from tasks where id = ?", (t["id"],))


async def test_the_run_files_a_named_epic_once(repo):
    e, t = await seed(repo, "Epic: DEMO-E1")
    assert (await autofile.run(repo, now=NOW, mode="auto"))["tasks_filed"] == 1
    assert await row(repo, t) == {"epic_id": e, "no_epic": None}
    await writes.patch_task(repo, key=t["key"], changes=TaskPatch(epic_key=None), actor="human:o", now=NOW + 1)
    await autofile.run(repo, now=NOW + 2, mode="auto")
    assert (await row(repo, t))["epic_id"] is None  # a person took it out


async def test_the_run_stores_that_it_fits_none(repo):
    _, t = await seed(repo, "Epic: none")
    assert (await autofile.run(repo, now=NOW, mode="suggest"))["fits_no_epic"] == 0
    assert (await autofile.run(repo, now=NOW, mode="auto"))["fits_no_epic"] == 1
    assert await row(repo, t) == {"epic_id": None, "no_epic": 1}
    ev = await repo.first("select payload from events where actor = 'auto-file'")
    assert json.loads(ev["payload"])["no_epic"] == {"from": None, "to": True}
    assert (await autofile.run(repo, now=NOW, mode="auto"))["fits_no_epic"] == 0
    # A person who says it does need one is not overruled.
    await writes.patch_task(repo, key=t["key"], changes=TaskPatch(no_epic=False), actor="human:o", now=NOW)
    await autofile.run(repo, now=NOW, mode="auto")
    assert (await row(repo, t))["no_epic"] == 0


async def test_a_task_that_fits_none_gets_a_name_only_as_a_suggestion(repo):
    e, t = await seed(repo, "Epic: DEMO-E1")
    await writes.patch_task(repo, key=t["key"], changes=TaskPatch(no_epic=True), actor="human:o", now=NOW)
    out = await autofile.run(repo, now=NOW, mode="auto")
    assert (out["tasks_filed"], out["task_suggestions"]) == (0, 1)
    assert await row(repo, t) == {"epic_id": None, "no_epic": 1}
    rec = await repo.first("select id from filing_suggestions where state = 'open'")
    await autofile.accept(repo, suggestion_id=rec["id"], actor="human:o", now=NOW)
    assert await row(repo, t) == {"epic_id": e, "no_epic": None}


async def test_the_state_through_the_write_api(repo):
    _, t = await seed(repo, "")
    with pytest.raises(ValueError):
        TaskIn(summary="x", description="x", done_when="x", owner="agent:a", waiting_on="agent:a", epic_key="DEMO-E1", no_epic=True)
    await writes.patch_task(repo, key=t["key"], changes=TaskPatch(epic_key="DEMO-E1"), actor="human:o", now=NOW)
    with pytest.raises(writes.ValidationError):
        await writes.patch_task(repo, key=t["key"], changes=TaskPatch(no_epic=True), actor="human:o", now=NOW)
    await writes.patch_task(repo, key=t["key"], changes=TaskPatch(epic_key=None, no_epic=True), actor="human:o", now=NOW)
    assert await row(repo, t) == {"epic_id": None, "no_epic": 1}
    made = await writes.create_task(repo, project_key="DEMO", actor="human:o", now=NOW, body=TaskIn(
        summary="x", description="x", done_when="x", owner="agent:a", waiting_on="agent:a", no_epic=True))
    assert made["no_epic"] == 1


async def test_the_page_and_the_format_check_know_it(repo):
    from loopboard import reads
    _, t = await seed(repo, "")
    before = await reads.task_detail(repo, key=t["key"], now=NOW)
    assert "no_epic" not in before and "epic" in before["format_missing"]
    await writes.patch_task(repo, key=t["key"], changes=TaskPatch(no_epic=True), actor="human:o", now=NOW)
    after = await reads.task_detail(repo, key=t["key"], now=NOW)
    assert after["activity"][0]["payload"]["no_epic"] == {"from": None, "to": True}
    assert after["no_epic"] is True and "epic" not in after["format_missing"]


async def test_the_run_reads_the_line_that_names_the_request(repo):
    """The texts come through a filter in SQL: it must let every line through that `find` looks for."""
    e, t = await seed(repo, "GitHub issue: #7\n\nMake it so.")
    parent = await mk_task(repo, epic_id=e, summary="Quite another title")
    await mk_item(repo, "acme/app#7", source="github-issues", title="Quite another title", task_id=parent, filing="epic", project_id=1)
    assert (await autofile.run(repo, now=NOW, mode="auto"))["tasks_filed"] == 1
    assert (await row(repo, t))["epic_id"] == e
