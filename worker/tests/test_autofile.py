"""Auto-filing run, records, accept/dismiss/undo and the read (docs/design-auto-filing.md)."""
import json

import pytest

from loopboard import autofile, writes
from loopboard.model import TaskPatch
from tests.test_reads import NOW, mk_epic, mk_item, mk_task

PR_TITLE = "ERP screens keep header and filters while reloading (loading audit unit C)"
FILLER = ["Item pages batch 2: quote-led items", "Solution pages batch 1: material jobs",
          "Footer links to the area pages", "Blog post on bike rental prices", "Hero photo shows the signboard",
          "Admin leads area backed by the database", "Share cards and maps landing page"]


async def seed(repo):
    """DEMO: epic DEMO-E1 'ERP inside the admin portal' with four ERP tasks, filler tasks, the epic-less
    task DEMO-12 (the PR's work, still open through its agent item) and the unfiled PR."""
    e = await mk_epic(repo, title="ERP inside the admin portal")
    for s in ("Build ERP plan 1: staff role, users screen", "ERP stock screen: search filters",
              "ERP order detail message", "Run ERP launch walk-through"):
        await mk_task(repo, epic_id=e, summary=s)
    for s in FILLER:
        await mk_task(repo, summary=s)
    t = await mk_task(repo, summary="Demo ERP: screens keep header and filters while loading (unit C)")
    await mk_item(repo, "bot#54", source="orca", title="Demo ERP: screens keep header and filters while loading",
                  task_id=t, filing="standalone", project_id=1, cat="in_progress")
    pr = await mk_item(repo, "acme/app#51", source="github", title=PR_TITLE, cat="review", project_id=1,
                       merged=NOW - 60, live=NOW - 60, filing="unfiled", waiting_on="human:owner")
    return {"epic": e, "task": t, "pr": pr}


async def item_row(repo, iid):
    return await repo.first("select i.*, t.key as task_key from items i left join tasks t on t.id = i.task_id "
                            "where i.id = ?", (iid,))


async def records(repo, state=None):
    sql = "select * from filing_suggestions" + (" where state = ?" if state else "") + " order by id"
    return await repo.query(sql, (state,) if state else ())


async def test_off_does_nothing(repo):
    await seed(repo)
    assert await autofile.run(repo, now=NOW, mode="off") == {"mode": "off"}
    assert await autofile.run(repo, now=NOW, mode="") == {"mode": "off"}
    assert await records(repo) == []


async def test_auto_files_the_pr_to_its_task_and_the_task_to_its_epic(repo):
    s = await seed(repo)
    out = await autofile.run(repo, now=NOW, mode="auto")
    assert (out["items_filed"], out["tasks_filed"]) == (1, 1)
    pr = await item_row(repo, s["pr"])
    assert (pr["task_key"], pr["filing"], pr["epic_id"]) == ("DEMO-12", "epic", s["epic"])
    t = await repo.first("select epic_id from tasks where id = ?", (s["task"],))
    assert t["epic_id"] == s["epic"]
    # the task's other link follows the epic
    assert (await repo.first("select epic_id, filing from items where external_id = 'bot#54'")) == {
        "epic_id": s["epic"], "filing": "epic"}
    ev = await repo.query("select * from events where actor = 'auto-file' order by id")
    kinds = [(e["subject_type"], e["kind"], e["via"]) for e in ev]
    assert ("task", "task.updated", "auto") in kinds and ("item", "item.linked", "auto") in kinds
    linked = json.loads(next(e for e in ev if e["kind"] == "item.linked")["payload"])
    assert linked["task_key"] == "DEMO-12" and linked["auto"] is True and linked["score"] >= 0.6
    assert linked["reasons"]
    autos = await records(repo, "auto")
    assert sorted((r["subject_type"], r["target_type"]) for r in autos) == [("item", "task"), ("task", "epic")]
    assert all(r["decided_by"] == "auto-file" and r["sure"] == 1 for r in autos)


async def test_rerun_changes_nothing(repo):
    await seed(repo)
    await autofile.run(repo, now=NOW, mode="auto")
    before = (await repo.query("select * from events"), await records(repo))
    out = await autofile.run(repo, now=NOW + 900, mode="auto")
    assert (out["items_filed"], out["tasks_filed"]) == (0, 0)
    assert (await repo.query("select * from events"), await records(repo)) == before


async def test_suggest_mode_files_nothing_and_marks_sure(repo):
    s = await seed(repo)
    await repo.execute("update items set merged_at = null, live_at = null where id = ?", (s["pr"],))  # open PR
    out = await autofile.run(repo, now=NOW, mode="suggest")
    assert (out["items_filed"], out["tasks_filed"]) == (0, 0)
    assert (await item_row(repo, s["pr"]))["filing"] == "unfiled"
    rows = await records(repo, "open")
    item_rows = [r for r in rows if r["subject_type"] == "item"]
    assert item_rows[0]["target_id"] == s["task"] and item_rows[0]["sure"] == 1 and item_rows[0]["rank"] == 1
    task_rows = [r for r in rows if r["subject_type"] == "task"]
    assert [(r["subject_id"], r["target_id"], r["sure"]) for r in task_rows] == [(s["task"], s["epic"], 1)]
    assert await repo.query("select * from events where actor = 'auto-file'") == []


async def test_done_items_are_filed_but_not_suggested(repo):
    s = await seed(repo)
    out = await autofile.run(repo, now=NOW, mode="suggest")
    assert out["item_suggestions"] == 0  # the PR is merged and live: Unfiled never shows it
    assert out["items_sure"] == 1


async def test_undo_item_puts_it_back_and_it_is_never_redone(repo):
    s = await seed(repo)
    await autofile.run(repo, now=NOW, mode="auto")
    rec = next(r for r in await records(repo, "auto") if r["subject_type"] == "item")
    await autofile.undo(repo, suggestion_id=rec["id"], actor="owner", now=NOW + 10)
    pr = await item_row(repo, s["pr"])
    assert (pr["filing"], pr["task_id"], pr["epic_id"]) == ("unfiled", None, None)
    assert (await records(repo))[rec["id"] - 1]["state"] == "undone"
    out = await autofile.run(repo, now=NOW + 900, mode="auto")
    assert out["items_filed"] == 0
    assert (await item_row(repo, s["pr"]))["filing"] == "unfiled"
    # never suggested to the undone target again
    assert not [r for r in await records(repo, "open") if r["subject_type"] == "item" and r["target_id"] == s["task"]]


async def test_undo_task_moves_it_back_to_no_epic(repo):
    s = await seed(repo)
    await autofile.run(repo, now=NOW, mode="auto")
    rec = next(r for r in await records(repo, "auto") if r["subject_type"] == "task")
    await autofile.undo(repo, suggestion_id=rec["id"], actor="owner", now=NOW + 10)
    assert (await repo.first("select epic_id from tasks where id = ?", (s["task"],)))["epic_id"] is None
    assert (await item_row(repo, s["pr"]))["filing"] == "standalone"  # the item stays on its task
    await autofile.run(repo, now=NOW + 900, mode="auto")
    assert (await repo.first("select epic_id from tasks where id = ?", (s["task"],)))["epic_id"] is None
    assert (await repo.first("select state from filing_suggestions where id = ?", (rec["id"],)))["state"] == "undone"


async def test_undo_refuses_after_a_manual_move(repo):
    s = await seed(repo)
    await autofile.run(repo, now=NOW, mode="auto")
    other = await mk_task(repo, summary="Other")
    await writes.link_item(repo, item_id=s["pr"], task_key=(await repo.first(
        "select key from tasks where id = ?", (other,)))["key"], actor="owner", now=NOW + 5)
    rec = next(r for r in await records(repo) if r["subject_type"] == "item" and r["target_id"] == s["task"])
    assert rec["state"] == "moved"  # the manual link recorded the move
    with pytest.raises(writes.Conflict):
        await autofile.undo(repo, suggestion_id=rec["id"], actor="owner", now=NOW + 10)
    # a record still `auto` whose item sits elsewhere is refused too, and reads `moved`
    await repo.execute("update filing_suggestions set state = 'auto' where id = ?", (rec["id"],))
    with pytest.raises(writes.Conflict):
        await autofile.undo(repo, suggestion_id=rec["id"], actor="owner", now=NOW + 10)
    assert (await repo.first("select state from filing_suggestions where id = ?", (rec["id"],)))["state"] == "moved"
    assert (await item_row(repo, s["pr"]))["task_id"] == other


async def test_manual_unlink_of_an_auto_filing_is_never_redone(repo):
    s = await seed(repo)
    await autofile.run(repo, now=NOW, mode="auto")
    await writes.unlink_item(repo, item_id=s["pr"], actor="owner", now=NOW + 5)
    rec = next(r for r in await records(repo) if r["subject_type"] == "item")
    assert rec["state"] == "moved"
    await autofile.run(repo, now=NOW + 900, mode="auto")
    assert (await item_row(repo, s["pr"]))["filing"] == "unfiled"


async def test_manual_unlink_records_dismissed_for_the_old_task(repo):
    s = await seed(repo)
    await writes.link_item(repo, item_id=s["pr"], task_key="DEMO-12", actor="owner", now=NOW)
    await writes.unlink_item(repo, item_id=s["pr"], actor="owner", now=NOW + 5)
    (rec,) = await records(repo)
    assert (rec["subject_id"], rec["target_id"], rec["state"], rec["decided_by"]) == (
        s["pr"], s["task"], "dismissed", "owner")
    await autofile.run(repo, now=NOW + 900, mode="auto")
    assert (await item_row(repo, s["pr"]))["filing"] == "unfiled"


async def test_manual_epic_move_records_dismissed_for_the_old_epic(repo):
    s = await seed(repo)
    await autofile.run(repo, now=NOW, mode="auto")
    await writes.patch_task(repo, key="DEMO-12", changes=TaskPatch(epic_key=None), actor="owner", now=NOW + 5)
    rec = next(r for r in await records(repo) if r["subject_type"] == "task")
    assert rec["state"] == "moved"
    await autofile.run(repo, now=NOW + 900, mode="auto")
    assert (await repo.first("select epic_id from tasks where id = ?", (s["task"],)))["epic_id"] is None


async def test_accept_and_dismiss(repo):
    s = await seed(repo)
    await repo.execute("update items set merged_at = null, live_at = null where id = ?", (s["pr"],))
    await autofile.run(repo, now=NOW, mode="suggest")
    rows = await records(repo, "open")
    task_rec = next(r for r in rows if r["subject_type"] == "task")
    await autofile.dismiss(repo, suggestion_id=task_rec["id"], actor="owner", now=NOW + 1)
    item_rec = next(r for r in rows if r["subject_type"] == "item" and r["rank"] == 1)
    await autofile.accept(repo, suggestion_id=item_rec["id"], actor="owner", now=NOW + 2)
    assert (await item_row(repo, s["pr"]))["task_key"] == "DEMO-12"
    got = {r["id"]: r for r in await records(repo)}
    assert got[item_rec["id"]]["state"] == "accepted" and got[item_rec["id"]]["decided_by"] == "owner"
    assert got[task_rec["id"]]["state"] == "dismissed"
    assert not [r for r in got.values() if r["subject_type"] == "item" and r["state"] == "open"]
    await autofile.run(repo, now=NOW + 900, mode="auto")
    assert (await repo.first("select epic_id from tasks where id = ?", (s["task"],)))["epic_id"] is None
    with pytest.raises(writes.Conflict):
        await autofile.accept(repo, suggestion_id=task_rec["id"], actor="owner", now=NOW + 3)
    with pytest.raises(writes.NotFound):
        await autofile.dismiss(repo, suggestion_id=999, actor="owner", now=NOW + 3)


async def test_accept_task_into_epic(repo):
    s = await seed(repo)
    await autofile.run(repo, now=NOW, mode="suggest")
    rec = next(r for r in await records(repo, "open") if r["subject_type"] == "task")
    await autofile.accept(repo, suggestion_id=rec["id"], actor="owner", now=NOW + 2)
    assert (await repo.first("select epic_id from tasks where id = ?", (s["task"],)))["epic_id"] == s["epic"]


async def test_open_rows_follow_the_board(repo):
    s = await seed(repo)
    await repo.execute("update items set merged_at = null, live_at = null where id = ?", (s["pr"],))
    await autofile.run(repo, now=NOW, mode="suggest")
    assert [r for r in await records(repo, "open") if r["subject_type"] == "item"]
    await writes.set_filing(repo, item_id=s["pr"], body=__import__("loopboard.model", fromlist=["FilingIn"]).FilingIn(
        filing="ignored"), actor="owner", now=NOW + 1)
    await autofile.run(repo, now=NOW + 900, mode="suggest")
    assert not [r for r in await records(repo, "open") if r["subject_type"] == "item"]


async def test_cap_per_run(repo, monkeypatch):
    s = await seed(repo)
    monkeypatch.setattr(autofile, "MAX_AUTO", 1)
    out = await autofile.run(repo, now=NOW, mode="auto")
    assert out["tasks_filed"] + out["items_filed"] == 1
    out = await autofile.run(repo, now=NOW + 900, mode="auto")
    assert out["tasks_filed"] + out["items_filed"] == 1
    assert (await item_row(repo, s["pr"]))["epic_id"] == s["epic"]


async def test_run_uses_bounded_d1_calls(repo):
    await seed(repo)
    for n in range(60):
        await mk_item(repo, f"acme/app#{100 + n}", source="github", title=f"{PR_TITLE} {n}", cat="review",
                      project_id=1, filing="unfiled", waiting_on="human:owner")

    class Counting:
        def __init__(self, inner):
            self.inner, self.calls = inner, 0

        async def query(self, *a):
            self.calls += 1
            return await self.inner.query(*a)

        async def first(self, *a):
            self.calls += 1
            return await self.inner.first(*a)

        async def batch(self, *a):
            self.calls += 1
            return await self.inner.batch(*a)

    c = Counting(repo)
    await autofile.run(c, now=NOW, mode="auto")
    assert c.calls <= 12, c.calls


async def test_read_lists_open_suggestions_and_recent_autos(repo):
    s = await seed(repo)
    await mk_epic(repo, key="OTHER-E1", project="OTHER", title="Other")
    await autofile.run(repo, now=NOW, mode="auto")
    other = await mk_item(repo, "acme/app#60", source="github", title="ERP screens keep header and filters part two",
                          cat="review", project_id=1, filing="unfiled", waiting_on="human:owner")
    await autofile.run(repo, now=NOW + 900, mode="suggest")
    out = await autofile.suggestions(repo, now=NOW + 900)
    assert [a["target_key"] for a in out["auto"]] == ["DEMO-E1", "DEMO-12"] or \
        sorted(a["target_key"] for a in out["auto"]) == ["DEMO-12", "DEMO-E1"]
    a = next(a for a in out["auto"] if a["subject_type"] == "item")
    assert (a["item_id"], a["title"], a["project_key"], a["target_title"]) == (
        s["pr"], PR_TITLE, "DEMO", "Demo ERP: screens keep header and filters while loading (unit C)")
    assert isinstance(a["reasons"], list) and a["score"] >= 0.6
    rows = [r for r in out["items"] if r["item_id"] == other]
    assert rows and rows[0]["target_key"] == "DEMO-12" and rows[0]["target_epic_key"] == "DEMO-E1"
    assert (await autofile.suggestions(repo, now=NOW + 900, project_key="OTHER")) == {
        "items": [], "tasks": [], "questions": [], "auto": [], "proposals": []}
    # older than 14 days: no longer listed as recent
    assert (await autofile.suggestions(repo, now=NOW + 15 * 86400))["auto"] == []


@pytest.mark.parametrize("line, files", [("Epic: DEMO-E1", True), ("**Epic:** DEMO-E2 (Search)", False), ("Epic: OLD-E1", True),
                                         ("Epic: none", True), ("The epic: it is long", True), (None, True)])
async def test_an_item_that_names_another_epic_is_only_suggested(repo, line, files):
    """GitHub issue #112. The task gets its epic in this very run, and that counts as well."""
    s = await seed(repo)
    await mk_epic(repo, key="DEMO-E2", title="Search")
    await repo.execute("insert into key_redirects(old_key, subject_type, subject_id, project_id, seq, created_at) values ('OLD-E1', 'epic', ?, 1, 1, 1)", (s["epic"],))
    await repo.execute("update items set body = ?, merged_at = null, live_at = null where id = ?", (line and f"What it is.\n\n{line}", s["pr"]))
    out = await autofile.run(repo, now=NOW, mode="auto")
    assert (out["items_filed"], out["tasks_filed"]) == (int(files), 1)
    if not files:
        [r] = [r for r in await records(repo, "open") if r["subject_type"] == "item" and r["rank"] == 1]
        assert (r["target_id"], r["sure"]) == (s["task"], 0) and "it names another epic" in json.loads(r["reasons"])
