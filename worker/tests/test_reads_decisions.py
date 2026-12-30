import json

from loopboard import reads
from tests.test_mcp import call, reader
from tests.test_auth import access_app
from tests.test_reads import NOW, ask, mk_epic, mk_item, mk_task, pick
from tests.screen import as_before


async def mk_decision(repo, code, *, task_id=None, epic_id=None, project_id=None, status="open", at=10, **kw):
    if project_id is None:
        project_id = (await repo.first("select id from projects"))["id"]
    seq = (await repo.first("select coalesce(max(seq), 0) + 1 as n from decisions"))["n"]
    return await repo.execute(
        "insert into decisions(reply_code, project_id, task_id, epic_id, question, options, status, answer, "
        "link_how, source, external_id, created_at, updated_at, status_at, seq) "
        "values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (code, project_id, task_id, epic_id, kw.get("question", f"Q {code}?"), kw.get("options", "[]"), status,
         kw.get("answer"), "task" if task_id else "project", kw.get("source", "kanban"), code, at, at, at, seq))


async def mk_event(repo, decision_id, at, kind="decision.created"):
    await repo.execute("insert into decision_events(decision_id, at, actor, via, kind, payload) "
                       "values(?,?,'bot','ingest',?,'{\"x\": 1}')", (decision_id, at, kind))


async def test_task_shows_its_decision(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    d = await mk_decision(repo, "D-1", task_id=t, options='["yes", "no"]', answer="yes", status="answered")
    await mk_decision(repo, "D-2", task_id=None)
    await mk_event(repo, d, 11)
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    (dv,) = out["decisions"]
    assert dv["reply_code"] == "D-1" and dv["options"] == ["yes", "no"] and dv["status"] == "answered"
    assert (dv["task_key"], dv["epic_key"], dv["project_key"]) == ("DEMO-1", "DEMO-E1", "DEMO")
    assert dv["events"] == [{"at": 11, "kind": "decision.created", "actor": "bot", "via": "ingest",
                             "payload": {"x": 1}}]
    assert set(dv) == {*reads.DECISION_FIELDS, "context_drafted", "asked_at", "asked_in", "link", "delivered_at", "too_late_at",
                       "answer_at",
                       "answer_posted_to", "events"}
    assert out["decisions_open"] == 1


async def test_activity_interleaves_events_and_decisions_newest_first(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    await repo.execute("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
                       "values(5, 'a', 'api', 'task', ?, 'task.created', '{}')", (t,))
    await repo.execute("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
                       "values(20, 'a', 'api', 'task', ?, 'task.updated', '{}')", (t,))
    await mk_decision(repo, "D-1", task_id=t, at=10)
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert [(r["type"], r["at"]) for r in out["activity"]] == [("event", 20), ("decision", 10), ("event", 5)]
    assert out["activity"][1]["reply_code"] == "D-1"


async def test_epic_shows_its_own_and_its_tasks_decisions(repo):
    e = await mk_epic(repo)
    other = await mk_epic(repo, key="DEMO-E2")
    t1 = await mk_task(repo, epic_id=e)
    t2 = await mk_task(repo, epic_id=other)
    await mk_decision(repo, "own", epic_id=e, at=1)
    await mk_decision(repo, "task", task_id=t1, at=2)
    await mk_decision(repo, "elsewhere", task_id=t2, at=3)
    out = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    assert [d["reply_code"] for d in out["decisions"]] == ["task", "own"]
    assert {r["type"] for r in out["activity"]} == {"decision"} and len(out["activity"]) == 2
    own = next(d for d in out["decisions"] if d["reply_code"] == "own")
    assert (own["task_key"], own["epic_key"]) == (None, "DEMO-E1")
    assert out["epic"]["decisions_open"] == 2


async def test_canceled_tasks_decision_does_not_show_on_the_epic(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, status="canceled")
    await mk_decision(repo, "gone", task_id=t)
    await repo.execute("update decisions set epic_id = ? where reply_code = 'gone'", (e,))  # as the backfill sets it
    out = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    assert out["decisions"] == [] and "decisions_open" not in out["epic"]
    assert (await reads.task_detail(repo, key="DEMO-1", now=NOW))["decisions_open"] == 1


async def test_marker_counts_open_answered_and_picked_up_only(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    for n, status in enumerate(("open", "answered", "picked_up", "done", "failed", "moot", "expired", "dropped")):
        await mk_decision(repo, f"c{n}", task_id=t, status=status)
    assert (await reads.task_card(repo, key="DEMO-1", now=NOW))["decisions_open"] == 3
    board = await reads.board(repo, now=NOW)
    cards = [c for col in board["columns"] for c in col["cards"]]
    assert [c["decisions_open"] for c in cards] == [3]
    lanes = (await reads.tasks_board(repo, project_key="DEMO", now=NOW))["lanes"]
    assert lanes[0]["tasks"]["todo"][0]["decisions_open"] == 3


async def test_no_marker_without_decisions(repo):
    e = await mk_epic(repo)
    await mk_task(repo, epic_id=e)
    assert "decisions_open" not in (await reads.task_card(repo, key="DEMO-1", now=NOW))
    assert "decisions_open" not in (await reads.epic_detail(repo, key="DEMO-E1", now=NOW))["epic"]


async def test_events_are_the_newest_twenty(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    d = await mk_decision(repo, "D-1", task_id=t)
    for at in range(30):
        await mk_event(repo, d, at)
    [dv] = (await reads.task_detail(repo, key="DEMO-1", now=NOW))["decisions"]
    assert [ev["at"] for ev in dv["events"]] == list(range(29, 9, -1))


async def test_mcp_get_task_equals_rest_with_a_decision(make_app, client_for):
    from tests.test_writes import req
    app, repo = make_app(clock=lambda: NOW)
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    await mk_decision(repo, "D-1", task_id=t, options='["a"]')
    h = await reader(repo)
    rest = (await req(client_for, app, h, "GET", "/api/tasks/DEMO-1")).json()
    res = (await call(client_for, app, h, "get_task", {"key": "DEMO-1"}))["result"]
    assert rest["decisions"] and rest["decisions_open"] == 1
    assert res["structuredContent"] == {"result": rest}
    assert json.loads(res["content"][0]["text"]) == rest


async def _asked_task(repo, code, key="DEMO-1"):
    """A human-waiting task with a stored question and reply code, like the asks connector makes."""
    t = await mk_task(repo, summary=f"asked {code}", waiting_on="human:owner")
    await ask(repo, key, question=f"Question {code}?", answer_how="Reply:", reply_code=code)
    return t


async def test_answered_decision_hides_its_task_row(repo):
    t = await _asked_task(repo, "D-1")
    await mk_decision(repo, "D-1", task_id=t, status="answered", answer="yes")
    assert await reads.needs_you(repo, now=NOW) == []


async def test_open_decision_keeps_its_task_row(repo):
    t = await _asked_task(repo, "D-1")
    await mk_decision(repo, "D-1", task_id=t, status="open")
    [r] = await reads.needs_you(repo, now=NOW)
    assert pick(r, "ref", "ask_kind", "reply_code") == ("DEMO-1", "decide", "D-1")


async def test_reply_code_without_decision_row_keeps_its_task_row(repo):
    await _asked_task(repo, "D-9")
    [r] = await reads.needs_you(repo, now=NOW)
    assert (r["ref"], r["reply_code"]) == ("DEMO-1", "D-9")


async def test_every_closed_decision_status_hides_the_row(repo):
    for n, status in enumerate(("answered", "picked_up", "done", "failed", "moot", "expired", "dropped")):
        t = await _asked_task(repo, f"S-{n}", key=f"DEMO-{n + 1}")
        await mk_decision(repo, f"S-{n}", task_id=t, status=status)
    assert await reads.needs_you(repo, now=NOW) == []


async def test_answered_epic_decision_hides_the_epic_row(repo):
    e = await mk_epic(repo, waiting_on="human:owner")
    await repo.execute("update epics set question='Approve the spec?', answer_how='Reply:', reply_code='E-1' "
                       "where id=?", (e,))
    await mk_decision(repo, "E-1", epic_id=e, status="picked_up")
    assert await reads.needs_you(repo, now=NOW) == []


async def test_closed_decisions_hide_rows_past_one_chunk(repo):
    """More codes than one IN list holds: 95 answered plus one open still lists exactly the open one."""
    for n in range(95):
        t = await _asked_task(repo, f"C-{n}", key=f"DEMO-{n + 1}")
        await mk_decision(repo, f"C-{n}", task_id=t, status="answered")
    t = await _asked_task(repo, "C-open", key="DEMO-96")
    await mk_decision(repo, "C-open", task_id=t, status="open")
    assert [r["reply_code"] for r in await reads.needs_you(repo, now=NOW)] == ["C-open"]


async def test_view_says_where_a_source_owned_decision_is_answered(make_app, client_for):
    """`answer_at`: null for a thread decision; for a Kanban, Paperclip or GitHub target of a decision that system's
    own connector sent, its source, ref and the linked item's URL (GitHub falls back to the public issue URL, which
    GitHub redirects for a PR)."""
    app, repo = access_app(make_app)
    await mk_epic(repo)
    for code, target, source in (("D-1", "thread", "kanban"), ("D-2", "kanban:t_abc12345", "kanban"),
                                 ("D-3", "github:acme/web#7", "github"), ("D-4", "paperclip:ACME-12", "paperclip"),
                                 ("D-5", "github:acme/api#9", "github-issues")):
        await mk_decision(repo, code, source=source)
        await repo.execute("update decisions set target = ? where reply_code = ?", (target, code))
    await mk_item(repo, "acme/web#7", source="github")
    await mk_item(repo, "ACME-12", source="paperclip")
    await repo.execute("update items set url = 'https://github.com/acme/web/pull/7' where external_id = 'acme/web#7'")
    await repo.execute("update items set url = 'https://pc.example/ACME-12' where external_id = 'ACME-12'")
    views = {d["reply_code"]: d for d in await reads.decision_views(repo)}
    assert views["D-1"]["answer_at"] is None
    assert views["D-2"]["answer_at"] == {"source": "kanban", "ref": "t_abc12345", "url": None}
    assert views["D-3"]["answer_at"] == {"source": "github", "ref": "acme/web#7",
                                         "url": "https://github.com/acme/web/pull/7"}
    assert as_before(views["D-4"]["answer_at"]) == {"source": "paperclip", "ref": "ACME-12", "url": "https://pc.example/ACME-12"}
    assert views["D-5"]["answer_at"] == {"source": "github", "ref": "acme/api#9",
                                         "url": "https://github.com/acme/api/issues/9"}
    assert all(v["answer_posted_to"] is None for v in views.values())


async def test_a_hermes_ask_with_a_target_is_answered_in_loopboard(make_app, client_for):
    """A Hermes ask's target (its `on_answer`) only says where Hermes posts the answer afterwards: the asking agent
    still needs the answer from Loopboard. So `answer_at` stays null (the answer box shows) and `answer_posted_to`
    names the target. Likewise a target of another system than the decision's source."""
    app, repo = access_app(make_app)
    await mk_epic(repo)
    for code, target, source in (("D-1", "github:acme/web#7", "hermes-asks"), ("D-2", "paperclip:ACME-12", "hermes-asks"),
                                 ("D-3", "kanban:t_abc12345", "hermes-asks"), ("D-4", "thread", "hermes-asks"),
                                 ("D-5", "github:acme/api#9", "kanban")):
        await mk_decision(repo, code, source=source)
        await repo.execute("update decisions set target = ? where reply_code = ?", (target, code))
    await mk_item(repo, "acme/web#7", source="github")
    await repo.execute("update items set url = 'https://github.com/acme/web/pull/7' where external_id = 'acme/web#7'")
    views = {d["reply_code"]: d for d in await reads.decision_views(repo)}
    assert all(v["answer_at"] is None for v in views.values())
    assert views["D-1"]["answer_posted_to"] == {"source": "github", "ref": "acme/web#7",
                                                "url": "https://github.com/acme/web/pull/7"}
    assert views["D-2"]["answer_posted_to"] == {"source": "paperclip", "ref": "ACME-12", "url": None}
    assert views["D-3"]["answer_posted_to"] == {"source": "kanban", "ref": "t_abc12345", "url": None}
    assert views["D-4"]["answer_posted_to"] is None
    assert views["D-5"]["answer_posted_to"] == {"source": "github", "ref": "acme/api#9",
                                                "url": "https://github.com/acme/api/issues/9"}
