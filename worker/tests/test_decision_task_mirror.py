"""A task made from an ask (its mirror task) follows its decision: answered closes it done, moot, expired
or dropped cancel it, and a reopened decision reopens it (docs/api.md, Decisions)."""
import json

from tests.test_auth import access_app, add_token, claims, sign
from tests.test_ingest import NOW, T1, T2, item, mk_epic, post, setup

T3 = "2026-11-12T11:00:00+07:00"


def ask(code="D-1", status="open", dec_status=None, at=T1, **dec):
    """An ask item as the asks connector sends it: the item closes when the ask does."""
    d = {"status": dec_status or status, **dec}
    is_open = d["status"] == "open"
    return item(external_id=code, title=f"Ship {code}?", status_category="todo" if is_open else "done",
                waiting_on="human:owner" if is_open else None, project_key="DEMO", question=f"Ship {code}?",
                answer_how="Reply in chat.", reply_code=code, last_activity_at=at, decision=d)


async def task_of(repo, code="D-1"):
    return await repo.first("select * from tasks where reply_code = ? order by id limit 1", (code,))


async def status_events(repo, task_id):
    rows = await repo.query("select * from events where subject_type = 'task' and subject_id = ? "
                            "and kind = 'task.status_changed' order by id", (task_id,))
    return [(r["actor"], r["via"], json.loads(r["payload"])) for r in rows]


async def opened(make_app, client_for, codes=("D-1",)):
    app, repo, t = await setup(make_app, client_for)
    await mk_epic(repo)
    r = await post(client_for, app, t, [ask(c) for c in codes])
    assert r.status_code == 200 and r.json()["ask_tasks"] == len(codes)
    return app, repo, t


async def test_answered_decision_closes_its_task_done(make_app, client_for):
    app, repo, t = await opened(make_app, client_for)
    task = await task_of(repo)
    assert task["status"] == "todo"
    r = await post(client_for, app, t, [ask(status="answered", at=T2, answer="yes", answered_by="human:owner",
                                            answered_via="telegram")])
    assert r.status_code == 200 and r.json()["decisions_updated"] == 1
    after = await task_of(repo)
    assert (after["status"], after["done_confirmed_at"], after["updated_at"]) == ("done", NOW, NOW)
    assert await status_events(repo, task["id"]) == [
        ("bot", "ingest", {"from": "todo", "to": "done", "reason": "Decision D-1 answered", "decision": "D-1"})]


async def test_moot_expired_and_dropped_cancel_their_tasks(make_app, client_for):
    codes = ("D-1", "D-2", "D-3")
    app, repo, t = await opened(make_app, client_for, codes)
    outcomes = dict(zip(codes, ("moot", "expired", "dropped")))
    await post(client_for, app, t, [ask(c, status=s, at=T2) for c, s in outcomes.items()])
    for code, outcome in outcomes.items():
        task = await task_of(repo, code)
        assert (task["status"], task["done_confirmed_at"]) == ("canceled", None), code
        (ev,) = await status_events(repo, task["id"])
        assert ev[2] == {"from": "todo", "to": "canceled", "reason": f"Decision {code} {outcome}", "decision": code}


async def test_replaying_a_closed_ask_writes_nothing_more(make_app, client_for):
    app, repo, t = await opened(make_app, client_for)
    closed = [ask(status="moot", at=T2)]
    await post(client_for, app, t, closed)
    before = await repo.query("select * from events order by id")
    await post(client_for, app, t, closed)
    assert await repo.query("select * from events order by id") == before


async def test_reopened_decision_reopens_its_task(make_app, client_for):
    app, repo, t = await opened(make_app, client_for)
    await post(client_for, app, t, [ask(status="moot", at=T2)])
    r = await post(client_for, app, t, [ask(at=T3)])  # the ledger reopened a wrong close
    assert r.status_code == 200 and (r.json()["decisions_updated"], r.json()["decision_rejected"]) == (1, 0)
    d = await repo.first("select status, status_at from decisions where reply_code = 'D-1'")
    assert (d["status"], d["status_at"]) == ("open", NOW)
    task = await task_of(repo)
    assert (task["status"], task["done_confirmed_at"], task["waiting_on"]) == ("todo", None, "human:owner")
    assert [e[2]["to"] for e in await status_events(repo, task["id"])] == ["canceled", "todo"]
    assert (await status_events(repo, task["id"]))[-1][2] == {
        "from": "canceled", "to": "todo", "reason": "Decision D-1 reopened", "decision": "D-1"}
    kinds = [r["kind"] for r in await repo.query("select kind from decision_events order by id")]
    assert kinds == ["decision.created", "decision.updated", "decision.updated"]


async def test_answered_decision_never_reopens(make_app, client_for):
    app, repo, t = await opened(make_app, client_for)
    await post(client_for, app, t, [ask(status="answered", at=T2, answer="yes")])
    r = await post(client_for, app, t, [ask(at=T3)])
    assert r.json()["decision_rejected"] == 1
    assert (await task_of(repo))["status"] == "done"
    assert (await repo.first("select status from decisions"))["status"] == "answered"


async def test_a_hand_closed_task_stays_as_he_left_it(make_app, client_for):
    app, repo, t = await opened(make_app, client_for, ("D-1", "D-2"))
    await repo.execute("update tasks set status = 'canceled' where reply_code = 'D-1'")
    # An open decision's other changes (its question) never reopen a task closed by hand.
    await post(client_for, app, t, [ask("D-1", at=T2, options=["yes", "no"])])
    assert (await task_of(repo, "D-1"))["status"] == "canceled"
    # A task closed by hand stays as it is when its decision closes.
    await post(client_for, app, t, [ask("D-1", status="answered", at=T3, answer="yes")])
    task = await task_of(repo, "D-1")
    assert task["status"] == "canceled" and await status_events(repo, task["id"]) == []


async def test_only_the_task_made_from_the_ask_follows_it(make_app, client_for):
    app, repo, t = await opened(make_app, client_for)
    # Another task carrying the same reply code (an epic task asked by hand) is not the ask's mirror.
    await repo.execute(
        "insert into tasks(project_id, epic_id, seq, key, summary, description, done_when, owner, waiting_on, "
        "reporter, last_activity_at, created_at, updated_at, question, answer_how, reply_code) "
        "values (1, 1, 99, 'DEMO-99', 'S', 'D', 'W', 'hermes', 'human:owner', 'hermes', 1, 1, 1, 'Q?', 'A', 'D-1')")
    await post(client_for, app, t, [ask(status="answered", at=T2, answer="yes")])
    assert (await repo.first("select status from tasks where key = 'DEMO-99'"))["status"] == "todo"
    assert (await task_of(repo))["status"] == "done"


async def test_answer_on_loopboard_closes_the_task(make_app, client_for):
    app, repo = access_app(lambda **kw: make_app(answer_enabled=True, **kw))
    await mk_epic(repo)
    tok = await add_token(repo, name="bot", scopes="ingest", source="kanban")
    await post(client_for, app, tok, [ask(options=["yes", "no"])])
    seq = (await repo.first("select seq from decisions"))["seq"]
    async with client_for(app) as c:
        r = await c.post("/api/decisions/D-1/answer", json={"option": "a", "expected_seq": seq},
                         headers={"Cf-Access-Jwt-Assertion": sign(claims())})
    assert r.status_code == 200 and r.json()["status"] == "answered"
    task = await task_of(repo)
    assert (task["status"], task["done_confirmed_at"]) == ("done", NOW)
    assert await status_events(repo, task["id"]) == [
        ("owner@example.com", "loopboard",
         {"from": "todo", "to": "done", "reason": "Decision D-1 answered", "decision": "D-1"})]
    # A second answer is refused and writes nothing more.
    async with client_for(app) as c:
        r = await c.post("/api/decisions/D-1/answer", json={"option": "b", "expected_seq": seq},
                         headers={"Cf-Access-Jwt-Assertion": sign(claims())})
    assert r.status_code == 409 and len(await status_events(repo, task["id"])) == 1


async def test_a_task_in_an_epic_moves_its_epic(make_app, client_for):
    app, repo, t = await opened(make_app, client_for)
    await repo.execute("update tasks set epic_id = 1 where reply_code = 'D-1'")
    await post(client_for, app, t, [ask(status="answered", at=T2, answer="yes")])
    assert (await repo.first("select board_column from epics where id = 1"))["board_column"] == "done"



async def test_a_decision_first_seen_closed_closes_the_ask_task_made_before_it(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await mk_epic(repo)
    plain = ask()
    del plain["decision"]  # the ask task came before decision records
    await post(client_for, app, t, [plain])
    assert (await task_of(repo))["status"] == "todo"
    r = await post(client_for, app, t, [ask(status="dropped", at=T2)])
    assert r.json()["decisions_created"] == 1
    task = await task_of(repo)
    assert task["status"] == "canceled"
    assert (await status_events(repo, task["id"]))[0][2]["reason"] == "Decision D-1 dropped"
