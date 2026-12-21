"""Every open ask of a task, answerable at once (loopboard#58).

A task with several open decisions used to show only the newest one on its page (`ask`), so the owner answered one,
waited for the page to move on, then saw the next. The task page now also carries `open_asks`: every decision of the
task still `open`, oldest asked first, each with its decision view and the `seq` the answer route checks, so two
answers in a row from one read both land. With none open the key is absent and the read is as before.
"""
import json

from loopboard import reads
from tests.test_auth import access_app, claims, sign
from tests.test_reads import NOW, ask, mk_epic, mk_task
from tests.test_reads_decisions import mk_decision


def owner():
    return {"Cf-Access-Jwt-Assertion": sign(claims())}


async def _page(repo, key="DEMO-1"):
    return await reads.task_detail(repo, key=key, now=NOW)


async def test_every_open_decision_is_an_open_ask_oldest_first(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, waiting_on="agent:builder")
    # five asked in one go (same time), one later, one answered already
    for n in (5, 3, 1, 4, 2):
        await mk_decision(repo, f"D-1{n}", task_id=t, at=NOW - 900, question=f"Question {n}?",
                          options='["a) yes", "b) no"]', source="hermes-asks")
    await mk_decision(repo, "D-19", task_id=t, at=NOW - 60, question="Push it?", source="hermes-asks")
    await mk_decision(repo, "D-9", task_id=t, at=NOW - 2000, status="answered", answer="yes")
    out = await _page(repo)
    codes = [a["reply_code"] for a in out["open_asks"]]
    assert codes == ["D-11", "D-12", "D-13", "D-14", "D-15", "D-19"]
    first = out["open_asks"][0]
    assert (first["ask_kind"], first["question"], first["auto"], first["missing_question"]) == (
        "decide", "Question 1?", False, False)
    assert first["decision"]["status"] == "open" and first["decision"]["options"] == ["a) yes", "b) no"]
    seqs = {r["reply_code"]: r["seq"] for r in await repo.query("select reply_code, seq from decisions")}
    assert all(a["decision"]["seq"] == seqs[a["reply_code"]] for a in out["open_asks"])
    # the single `ask` is still the newest one, for older readers
    assert out["ask"]["reply_code"] == "D-19"


async def test_the_mirror_tasks_own_ask_is_its_open_ask(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, waiting_on="human:owner")
    await ask(repo, "DEMO-1", question="Mirror question?", answer_how="Reply:", reply_code="D-7")
    await mk_decision(repo, "D-7", task_id=None, question="Mirror question?")
    await mk_decision(repo, "D-8", task_id=t, question="Linked one?", at=NOW - 30)
    out = await _page(repo)
    assert [a["reply_code"] for a in out["open_asks"]] == ["D-7", "D-8"]
    own = out["open_asks"][0]
    assert own["answer_how"] == "Reply:" and own["decision"]["seq"] is not None


async def test_closed_task_has_no_open_asks(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, status="done", confirmed=NOW)
    await mk_decision(repo, "D-1", task_id=t)
    assert "open_asks" not in await _page(repo)


async def test_no_decisions_no_open_asks(repo):
    e = await mk_epic(repo)
    await mk_task(repo, epic_id=e)
    assert "open_asks" not in await _page(repo)


async def test_two_answers_in_a_row_from_one_read_both_land(make_app, client_for):
    """The page reads once, then he answers two of its asks one after the other, without a reload: each POST uses the
    seq from that one read, both are saved with their own answer, and the page then has no open ask left."""
    app, repo = access_app(lambda **kw: make_app(answer_enabled=True, **kw))
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, waiting_on="agent:builder")
    for code in ("D-1", "D-2"):
        await mk_decision(repo, code, task_id=t, at=NOW - 60, options='["a) yes", "b) no"]', source="hermes-asks")
    async with client_for(app) as c:
        page = (await c.get("/api/tasks/DEMO-1", headers=owner())).json()
        asks = {a["reply_code"]: a["decision"]["seq"] for a in page["open_asks"]}
        assert set(asks) == {"D-1", "D-2"}
        r1 = await c.post("/api/decisions/D-1/answer", headers=owner(),
                          json={"option": "a", "text": None, "expected_seq": asks["D-1"]})
        r2 = await c.post("/api/decisions/D-2/answer", headers=owner(),
                          json={"option": None, "text": "neither, wait a week", "expected_seq": asks["D-2"]})
        assert (r1.status_code, r2.status_code) == (200, 200)
        after = (await c.get("/api/tasks/DEMO-1", headers=owner())).json()
    rows = {r["reply_code"]: r for r in await repo.query("select reply_code, status, answer, answered_via from decisions")}
    assert (rows["D-1"]["status"], rows["D-1"]["answer"], rows["D-1"]["answered_via"]) == ("answered", "a) yes", "loopboard")
    assert (rows["D-2"]["status"], rows["D-2"]["answer"]) == ("answered", "neither, wait a week")
    events = await repo.query("select d.reply_code, e.payload from decision_events e join decisions d on d.id = e.decision_id "
                              "where e.kind = 'decision.answered' order by e.id")
    assert [(ev["reply_code"], json.loads(ev["payload"])["option"]) for ev in events] == [("D-1", "a"), ("D-2", None)]
    assert "open_asks" not in after
