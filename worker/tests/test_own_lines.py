"""The owner's own lines on a runner's item (GitHub issue #9): an item takes up to 10 progress lines (the runner's 5
and the owner's 5); the task's activity hides an answer line whose decisions already show the answer; and the
project status page's update and forgotten rules count only the runner's lines, never his."""
from loopboard import reads
from tests.test_activity import mk_line, progress_world
from tests.test_reads import NOW
from tests.test_reads_decisions import mk_decision
from tests.test_status import H, line, world


async def orca_item(repo, task_id):
    return (await repo.first("select id from items where source = 'orca' and task_id = ?", (task_id,)))["id"]


def mine(out):
    return [(r["ref"], r["text"]) for r in out["activity"] if r["type"] == "progress" and r["by"].startswith("human:")]


async def test_his_lines_show_as_his_beside_the_runner_lines(repo):
    t = await progress_world(repo)
    o = await orca_item(repo, t)
    await mk_line(repo, o, "e20", NOW - 8, "Also check the phone view.", by="human:owner")
    await mk_line(repo, o, "answer:e21", NOW - 6, "Push now (D-40)", by="human:owner")
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    assert mine(out) == [("answer:e21", "Push now (D-40)"), ("e20", "Also check the phone view.")]
    (row,) = [r for r in out["activity"] if r["type"] == "progress" and r["ref"] == "answer:e21"]
    assert row["item"]["source"] == "orca" and row["item"]["title"] == "Content plan"
    assert out["last"]["ref"] == "answer:e21"


async def test_an_answer_the_decision_rows_already_show_is_hidden(repo):
    t = await progress_world(repo)
    o = await orca_item(repo, t)
    await mk_decision(repo, "D-40", task_id=t, status="answered", answer="Push now", at=NOW - 5)
    await mk_decision(repo, "D-41", task_id=t, status="answered", answer="Release", at=NOW - 5)
    await mk_decision(repo, "D-42", task_id=t, status="open", at=NOW - 5)
    await mk_line(repo, o, "answer:e21", NOW - 6, "Push now (D-40)", by="human:owner")
    await mk_line(repo, o, "answer:e22", NOW - 4, "Push now; Release (D-40, D-41)", by="human:owner")
    # shown: one of its codes is still open on the board, or it names no code at all
    await mk_line(repo, o, "answer:e23", NOW - 3, "Release; Hold (D-41, D-42)", by="human:owner")
    await mk_line(repo, o, "answer:e24", NOW - 2, "Obsidian deep link", by="human:owner")
    # shown: a plain comment of his, even one naming an answered code
    await mk_line(repo, o, "e25", NOW - 1, "D-40 went out fine.", by="human:owner")
    # shown: a runner line, whatever its text
    await mk_line(repo, o, "answer:e26", NOW - 7, "Push now (D-40)", by="bot")
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    assert mine(out) == [("e25", "D-40 went out fine."), ("answer:e24", "Obsidian deep link"),
                         ("answer:e23", "Release; Hold (D-41, D-42)")]
    assert any(r["type"] == "progress" and r["ref"] == "answer:e26" for r in out["activity"])
    # an answered decision of another task does not hide it
    other = await mk_decision(repo, "D-50", status="answered", answer="Yes", at=NOW - 5)
    assert other
    await mk_line(repo, o, "answer:e27", NOW, "Yes (D-50)", by="human:owner")
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    assert ("answer:e27", "Yes (D-50)") in mine(out)


async def test_status_page_counts_only_the_runner_lines(repo):
    _, k = await world(repo)
    o = await orca_item(repo, k["moving"])
    await line(repo, o, NOW - H, "Release (D-9)", by="human:owner", ref="answer:e9")
    out = await reads.project_status(repo, project_key="DEMO", now=NOW)
    assert out["update"][0] == {"key": "DEMO-3", "text": "Sunday's Reel is ready and needs your OK by Sunday 19:00.",
                                "at": NOW - 2 * H, "by": "bot"}
    # his line alone is no progress: a task with only his line is still forgotten
    stuck = k["old1"]
    i = await repo.execute("insert into items(source, external_id, title, status_category, last_activity_at, "
                           "task_id, filing, project_id, created_at, updated_at) "
                           "values('orca','o99','Old',  'todo', 1, ?, 'epic', 1, 1, 1)", (stuck,))
    await line(repo, i, NOW - H, "Still wanted", by="human:owner")
    out = await reads.project_status(repo, project_key="DEMO", now=NOW)
    forgotten = {t["key"] for g in out["forgotten"] for t in g["tasks"]}
    assert "DEMO-6" in forgotten
