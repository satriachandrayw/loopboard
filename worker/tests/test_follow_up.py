"""loopboard#57 part 2, design A: a question an agent asks after his Merge, Close or Send back follows that merge.

The link rule: an open decision asked after the message, whose task is the message's task or whose target is the
message's pull request or target. The task's `pending` carries them as `follow_ups`; the epic page folds each one's own
question task into the merge task's row (one row per pull request), the board card and the Epics list count it once,
and the task page gets each as its decision view to ask in the Merge panel. Needs you is unchanged.
"""
from loopboard import reads
from tests.test_reads import NOW, ask, mk_epic, mk_item, mk_task
from tests.test_reads_cost import counting_repo
from tests.test_reads_decisions import mk_decision

PR = "github:owner/app#12"


async def send(repo, task_id, *, kind="merge", at=NOW - 600, acted=None, pr=PR, target=PR):
    return await repo.execute(
        "insert into runner_messages(runner, kind, task_id, target, pr, created_by, created_at, delivered_at, acted_at) "
        "values ('hermes', ?, ?, ?, ?, 'human:o', ?, ?, ?)", (kind, task_id, target, pr, at, at + 20, acted))


async def question(repo, code, key, *, task_id, at, target=None, status="open", text=None):
    """A decision and its own question task (`key`, the mirror the asks connector makes)."""
    d = await mk_decision(repo, code, task_id=task_id, at=at, status=status, question=text or f"Q {code}?",
                          options='["a: merge with an override", "b: wait for CI"]')
    await repo.execute("update decisions set target = coalesce(?, target), pick = 'a', context = 'CI is down.' where id = ?",
                       (target, d))
    await ask(repo, key, question=text or f"Q {code}?", reply_code=code)
    return d


async def seed(repo, *, acted=None):
    e = await mk_epic(repo, waiting_on="agent:a")
    merge = await mk_task(repo, epic_id=e, summary="merge me", waiting_on="human:o")  # DEMO-1
    await mk_item(repo, "owner/app#12", None, "review", source="github", waiting_on="human:o", task_id=merge)
    await mk_task(repo, epic_id=e, summary="asks D-12", waiting_on="human:o")  # DEMO-2
    other = await mk_task(repo, epic_id=e, summary="another task", waiting_on="agent:a")  # DEMO-3
    await mk_task(repo, epic_id=e, summary="asks D-13", waiting_on="human:o")  # DEMO-4
    await mk_task(repo, epic_id=e, summary="asks D-11", waiting_on="human:o")  # DEMO-5
    await mk_task(repo, epic_id=e, summary="asks D-15", waiting_on="human:o")  # DEMO-6
    await send(repo, merge, acted=acted)
    await question(repo, "D-12", "DEMO-2", task_id=merge, at=NOW - 500)  # on the merge task, after: links
    await question(repo, "D-13", "DEMO-4", task_id=other, at=NOW - 400, target=PR)  # same PR, other task: links
    await question(repo, "D-11", "DEMO-5", task_id=merge, at=NOW - 700)  # asked before the send: not a follow-up
    await question(repo, "D-14", "DEMO-6", task_id=merge, at=NOW - 300, status="answered")  # answered: not open
    await question(repo, "D-15", "DEMO-6", task_id=other, at=NOW - 200, target="github:owner/app#99")  # other PR
    return merge


async def test_the_rule_links_the_open_questions_asked_after_the_send(repo):
    await seed(repo)
    rows = {t["key"]: t for t in (await reads.epic_detail(repo, key="DEMO-E1", now=NOW))["tasks"]}
    ups = rows["DEMO-1"]["pending"]["follow_ups"]
    assert [(f["code"], f["ask_task"], f["asked_at"]) for f in ups] == [
        ("D-12", "DEMO-2", NOW - 500), ("D-13", "DEMO-4", NOW - 400)]
    assert ups[0]["question"] == "Q D-12?"


async def test_the_epic_page_folds_each_question_row_into_its_merge_row(repo):
    async def epic():
        return await reads.epic_detail(repo, key="DEMO-E1", now=NOW)

    await seed(repo, acted=NOW - 1)  # acted on: nothing follows it, every row lists
    before = await epic()
    assert [t["key"] for t in before["tasks"]] == [f"DEMO-{n}" for n in range(1, 7)]
    assert "follow_ups" not in before["tasks"][0].get("pending", {})
    await repo.execute("update runner_messages set acted_at = null")
    after = await epic()
    assert [t["key"] for t in after["tasks"]] == ["DEMO-1", "DEMO-3", "DEMO-5", "DEMO-6"]
    assert after["epic"]["progress"] == {"done": before["epic"]["progress"]["done"],
                                         "total": before["epic"]["progress"]["total"] - 2}
    # the epic's own "needs your input" questions name the merge task now
    asks = {(a["task_key"], a["text"]) for a in after["epic"].get("needs_input", [])}
    assert ("DEMO-1", "Q D-12?") in asks and ("DEMO-1", "Q D-13?") in asks
    assert not any(k in ("DEMO-2", "DEMO-4") for k, _ in asks)


async def test_the_board_the_tasks_board_and_the_epics_list_count_it_once(repo):
    await seed(repo)

    async def reads_now():
        [card] = [c for col in (await reads.board(repo, now=NOW))["columns"] for c in col["cards"]]
        tb = await reads.tasks_board(repo, project_key="DEMO", now=NOW)
        [lane] = [ln for ln in tb["lanes"] if ln["epic"]]
        keys = [t["key"] for col in lane["tasks"].values() for t in col]
        [listed] = (await reads.project_epics(repo, project_key="DEMO", now=NOW))["epics"]
        return card["progress"]["total"], lane["epic"]["progress"]["total"], sorted(keys), listed["on_you"], \
            listed["progress"]["total"]

    after = await reads_now()
    await repo.execute("update runner_messages set acted_at = ?", (NOW - 1,))
    before = await reads_now()
    assert before[0] - after[0] == 2 and before[1] - after[1] == 2 and before[4] - after[4] == 2
    assert sorted(set(before[2]) - set(after[2])) == ["DEMO-2", "DEMO-4"]
    assert before[3] - after[3] == 2  # DEMO-2 and DEMO-4 waited on him; their questions count on DEMO-1 now


async def test_needs_you_still_asks_each_question_once(repo):
    await seed(repo)
    async def refs():
        return [r["ref"] for r in (await reads.needs_you_page(repo, now=NOW, limit=50))["rows"]]

    pending = await refs()
    assert pending.count("DEMO-2") == 1 and pending.count("DEMO-4") == 1 and "DEMO-1" not in pending
    await repo.execute("update runner_messages set acted_at = ?", (NOW - 1,))
    assert sorted(await refs()) == sorted(pending + ["DEMO-1"])  # only the review row comes back once acted on


async def test_the_task_page_gets_each_follow_up_as_its_decision(repo):
    await seed(repo)
    t = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert [(f["reply_code"], f["ask_task"], f["pick"], f["context"]) for f in t["follow_ups"]] == [
        ("D-12", "DEMO-2", "a", "CI is down."), ("D-13", "DEMO-4", "a", "CI is down.")]
    assert t["follow_ups"][0]["options"] == ["a: merge with an override", "b: wait for CI"]
    assert t["follow_ups"][0]["status"] == "open"
    # the epic's next step on the task page points at the merge task, never the folded question task
    assert t["epic_next_up"]["task_key"] not in ("DEMO-2", "DEMO-4")
    plain = await reads.task_detail(repo, key="DEMO-3", now=NOW)
    assert "follow_ups" not in plain


async def test_follow_ups_cost_no_extra_d1_call_on_the_lists():
    for read in (lambda repo: reads.epic_detail(repo, key="DEMO-E1", now=NOW),
                 lambda repo: reads.tasks_board(repo, project_key="DEMO", now=NOW),
                 lambda repo: reads.board(repo, project_key="DEMO", now=NOW),
                 lambda repo: reads.project_epics(repo, project_key="DEMO", now=NOW),
                 lambda repo: reads.needs_you_page(repo, now=NOW, limit=50)):
        counts = []
        for acted in (None, NOW - 1):
            db, repo = await counting_repo()
            await seed(repo, acted=acted)
            db.log.clear()
            await read(repo)
            counts.append(len(db.log))
        assert counts[0] == counts[1]
