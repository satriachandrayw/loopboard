"""Every kind and every field a gateway source can send takes effect on the board (docs/contract.md)."""
import json

import httpx
import pytest

from loopboard import gateway, record_links
from loopboard.app import build_app
from loopboard.auth import hash_token
from loopboard.ingest import ingest_items
from loopboard.model import ItemIn
from tests.test_gateway import NOW, changed, one, take
from tests.test_reads import mk_epic

WEB = "https://desk.example"


@pytest.fixture
async def board(repo):
    for key in ("DEMO", "SHOP"):
        await repo.execute("insert into projects(key, name, created_at) values (?, ?, 1)", (key, key))
    return repo


@pytest.fixture(autouse=True)
def links_never_fail(capsys):
    """A fault in the links is only written to the log, so a test would not see it."""
    yield
    assert '"level": "error"' not in capsys.readouterr().out


async def send(repo, *messages, **kw):
    results, reasons = await take(repo, *messages, **kw)
    assert set(results) == {"applied"}, reasons


async def ours(repo, ext, source="github", **more):
    """An item of one of today's sources."""
    it = {"title": ext, "status_category": "review", "waiting_on": "agent:x", "last_activity_at": "2026-02-02T02:00:00Z", "project_key": "DEMO", **more}
    await ingest_items(repo, source=source, items=[ItemIn(external_id=ext, **it)], actor="t", via="t", now=NOW)


async def task_of(repo, rid):
    rows = await repo.query("select t.key from items i join tasks t on t.id = i.task_id where i.external_id = ?", (rid,))
    return rows[0]["key"] if rows else None


async def get(repo, path, **state):
    await repo.execute("insert or ignore into api_tokens(name, token_hash, scopes, created_at) values ('r', ?, 'read', 1)", (hash_token("lb_r"),))
    app = build_app(db=repo.db, clock=lambda: NOW)
    for k, v in state.items():
        setattr(app.state, k, v)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", headers={"Authorization": "Bearer lb_r"}) as c:
        r = await c.get(path)
        assert r.status_code == 200, r.text
        return r.json()


def work(seq, rid="W-1", **more):
    return changed(seq, rid, project="DEMO", own_task=True, state="in_progress", **{"url": f"{WEB}/{rid}", **more})


def link(type_, to, **more):
    return {"type": type_, "to": to, **more}


def question(seq, rid="Q-1", *, state="todo", **q):
    more = {} if state != "todo" else {"waits_on": "human:sam"}
    m = changed(seq, rid, kind="question", state=state, **more)
    if state != "todo":
        del m["record"]["waits_on"]
    m["record"] |= {k: q.pop(k) for k in ("links", "project", "url", "task", "addresses") if k in q}
    m["record"]["question"] = {"text": "Send it on Friday?", "status": "open", "code": "K-1", **q}
    return m


async def decision(repo, code="K-1"):
    rows = await repo.query("select d.*, t.key as task_key from decisions d left join tasks t on t.id = d.task_id where d.reply_code = ?", (code,))
    return rows[0] if rows else None


# --- links by address ---

@pytest.mark.parametrize("type_", ["delivered_by", "delivers", "worked_by", "requested_by"])
@pytest.mark.parametrize("first", ["linking", "linked"])
async def test_linked_records_share_a_task_whichever_comes_first(board, type_, first):
    a = work(1, "W-1", links=[link(type_, "desk:B")])
    b = changed(2, "B", kind="change", addresses=["desk:B"])
    if first == "linked":
        a["seq"], b["seq"] = 2, 1
        await send(board, b, a)
    else:
        await send(board, a, b)
    assert await task_of(board, "W-1") == await task_of(board, "B") == "DEMO-1"


async def test_two_records_that_each_want_a_task_get_one(board):
    await send(board, work(1, "W-1", links=[link("requested_by", "desk:R")]))
    await send(board, work(2, "R", kind="request", addresses=["desk:R"]))
    assert await task_of(board, "R") == "DEMO-1"


async def test_a_link_reaches_a_record_of_a_source_that_sends_no_addresses(board):
    url = "https://github.com/acme/app/pull/7"
    await send(board, work(1, links=[link("delivered_by", url)]))
    await ours(board, "acme/app#7", url=url)
    assert await task_of(board, "acme/app#7") is None
    assert await record_links.settle(board, actor="cron", via="cron", now=NOW) == 1
    assert await task_of(board, "acme/app#7") == "DEMO-1"
    assert await record_links.settle(board, actor="cron", via="cron", now=NOW) == 0


async def test_an_address_belongs_to_the_first_until_it_lets_go(board):
    await send(board, work(1, "A", addresses=["desk:x"]), work(2, "B", addresses=["desk:x"]))
    await send(board, changed(3, "C", kind="change", links=[link("delivers", "desk:x")]))
    assert await task_of(board, "C") == await task_of(board, "A")
    await send(board, work(4, "A"))
    await send(board, changed(5, "D", kind="change", links=[link("delivers", "desk:x")]))
    assert await task_of(board, "D") == await task_of(board, "B") != await task_of(board, "A")


async def test_a_record_with_partners_on_two_tasks_is_left_for_a_person(board):
    await send(board, work(1, "A", addresses=["desk:a"]), work(2, "B", addresses=["desk:b"]))
    await send(board, changed(3, "C", kind="change", links=[link("delivers", "desk:a"), link("delivers", "desk:b")]))
    assert await task_of(board, "C") is None


async def test_links_that_were_not_read_stay_and_an_unknown_type_does_nothing(board):
    await send(board, work(1, links=[link("delivered_by", "desk:B"), link("likes", "desk:Z")]))
    await send(board, work(2, not_read=["links"]))
    await send(board, changed(3, "Z", kind="change", addresses=["desk:Z"]), changed(4, "B", kind="change", addresses=["desk:B"]))
    assert (await task_of(board, "B"), await task_of(board, "Z")) == ("DEMO-1", None)


async def test_a_link_that_is_no_longer_sent_does_not_count(board):
    await send(board, work(1, links=[link("delivered_by", "desk:B")]))
    await send(board, work(2))
    await send(board, changed(3, "B", kind="change", addresses=["desk:B"]))
    assert await task_of(board, "B") is None


async def test_what_a_person_ignored_stays_ignored(board):
    await send(board, changed(1, "B", kind="change", addresses=["desk:B"]))
    await board.execute("update items set filing = 'ignored'")
    await send(board, work(2, links=[link("delivered_by", "desk:B")]))
    await record_links.settle(board, actor="cron", via="cron", now=NOW)
    assert await task_of(board, "B") is None


async def test_closes_is_only_a_hint(board):
    from loopboard import autofile
    await send(board, work(1, "142", kind="request", addresses=["desk:142"]),
               changed(2, "C", kind="change", project="DEMO", links=[link("closes", "desk:142")]))
    assert await task_of(board, "C") is None
    await autofile.run(board, now=NOW, mode="suggest")
    [s] = await board.query("select reasons from filing_suggestions")
    assert "closes 142" in s["reasons"]


# --- follow-ups ---

async def test_a_follow_up_goes_to_what_it_is_about_else_to_the_catch_all(board):
    await send(board, work(1, "HOME", catch_all=True), changed(2, "F", kind="follow_up", links=[link("about", "desk:B")]),
               changed(3, "G", kind="follow_up"))
    assert (await task_of(board, "F"), await task_of(board, "G")) == ("DEMO-1", "DEMO-1")
    await send(board, work(4, "B", addresses=["desk:B"]))
    assert (await task_of(board, "F"), await task_of(board, "G")) == ("DEMO-2", "DEMO-1")


# --- questions ---

async def test_a_question_becomes_a_decision_on_the_task_it_is_about(board):
    await send(board, work(1, addresses=["desk:W"]))
    await send(board, question(2, links=[link("about", "desk:W")], url=f"{WEB}/q1", options=[
        {"id": "a", "label": "Yes"}, {"id": "b", "label": "No", "note": "wait a week"}], pick="b", details="Because.", details_from="the desk",
        details_drafted=True, asked_at="2026-02-02T02:00:00Z", asked_in={"kind": "chat", "name": "Front desk", "address": "chat:1"},
        how_to_answer="Press a button"))
    d = await decision(board)
    assert (d["task_key"], d["status"], json.loads(d["options"]), d["pick"], d["context"], d["context_drafted"], d["answer_how"]) == \
        ("DEMO-1", "open", ["Yes", "No: wait a week"], "No: wait a week", "Because.", 1, "Press a button")
    page = await get(board, "/api/decisions/K-1")
    assert page["asked_in"] == {"kind": "chat", "name": "Front desk"}
    assert page["answer_at"] == {"source": "desk", "ref": "W-1", "url": f"{WEB}/q1", "page": True, "gateway": True} and page["answer_posted_to"] is None
    rows = (await get(board, "/api/needs-you"))
    assert [r["reply_code"] for r in rows] == ["K-1"]


async def test_a_question_he_may_leave_stands_under_later(board):
    await send(board, work(1, addresses=["desk:W"]), question(2, links=[link("about", "desk:W")], optional=True))
    assert [(r["reply_code"], r["ask_kind"], r["optional"]) for r in await get(board, "/api/needs-you")] == [("K-1", "later", True)]
    await send(board, question(3, links=[link("about", "desk:W")]))
    assert [(r["reply_code"], r["ask_kind"]) for r in await get(board, "/api/needs-you")] == [("K-1", "decide")]


async def test_a_question_before_the_thing_it_is_about(board):
    await send(board, question(1, links=[link("about", "desk:W")]))
    d = await decision(board)
    assert (d["task_key"], d["project_id"]) == (None, None)
    assert [x["reply_code"] for x in (await get(board, "/api/decisions?unsorted=1"))["decisions"]] == ["K-1"]
    await send(board, work(2, addresses=["desk:W"]))
    assert (await decision(board))["task_key"] == "DEMO-1"


@pytest.mark.parametrize("first", ["question", "work"])
async def test_needs_you_asks_the_same_whichever_comes_first(board, first):
    await mk_epic(board)
    q, t = question(1, links=[link("about", "desk:W")], options=[{"id": "a", "label": "Yes"}]), work(2, addresses=["desk:W"], epic="DEMO-E1")
    if first == "question":
        await send(board, q, t)
    else:
        q["seq"], t["seq"] = 2, 1
        await send(board, t, q)
    [row] = await get(board, "/api/needs-you")
    assert (row["reply_code"], row["project_key"], row["ask_kind"], row["card"]["key"]) == ("K-1", "DEMO", "decide", await task_of(board, "W-1"))
    assert (await decision(board))["task_key"] == await task_of(board, "W-1") and \
        await board.query("select e.key from tasks t left join epics e on e.id = t.epic_id") == [{"key": "DEMO-E1"}] * 2
    made = await board.query("select t.summary, e.payload from tasks t join events e on e.subject_type = 'task' and e.subject_id = t.id and e.kind = 'task.created' where t.reply_code = 'K-1'")
    assert [(m["summary"], json.loads(m["payload"])["origin"]) for m in made] == [(q["record"]["title"], f"Desk {q['record']['id']}")]


async def test_a_question_that_a_person_files_is_asked_in_needs_you(board):
    await send(board, question(1), work(2))
    assert await get(board, "/api/needs-you") == []
    await board.execute("update decisions set project_id = 1, link_how = 'project'")
    assert await record_links.settle(board, actor="cron", via="cron", now=NOW) == 1
    assert [r["reply_code"] for r in await get(board, "/api/needs-you")] == ["K-1"]
    assert await record_links.settle(board, actor="cron", via="cron", now=NOW) == 0


async def test_a_question_finds_its_task_by_where_it_was_asked(board):
    await send(board, question(1, asked_in={"kind": "run", "address": "chat:7"}), work(2, addresses=["chat:7"]))
    assert (await decision(board))["task_key"] == "DEMO-1"


@pytest.mark.parametrize(("seen_in", "task"), [(None, "DEMO-1"), ("chat:7", "DEMO-1"), ("chat:8", None)])
async def test_asks_shows_the_question_on_the_record_that_asked(board, seen_in, task):
    await send(board, question(1, asked_in={"kind": "chat", "address": "chat:7"}),
               work(2, links=[link("asks", "code:K-1", **({"in": seen_in} if seen_in else {}))]))
    assert (await decision(board))["task_key"] == task


async def test_a_question_without_a_code_still_gets_one(board):
    m = question(1, project="DEMO")
    del m["record"]["question"]["code"]
    await send(board, m)
    [d] = await board.query("select reply_code from decisions")
    assert d["reply_code"].startswith("q:")


async def test_a_question_is_answered_at_its_source_not_on_the_board(board):
    await send(board, question(1, project="DEMO", options=[{"id": "a", "label": "Yes"}]))
    await board.execute("insert into api_tokens(name, token_hash, scopes, created_at) values ('relay', ?, 'answer:relay', 1)", (hash_token("lb_a"),))
    app = build_app(db=board.db, clock=lambda: NOW)
    app.state.answer_enabled = True
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", headers={"Authorization": "Bearer lb_a"}) as c:
        r = await c.post("/api/decisions/K-1/answer", json={"option": "a", "answered_by": "human:sam"})
    assert r.status_code == 409 and r.json()["error"] == "answer_at_source"
    assert (await decision(board))["status"] == "open"


async def test_what_became_of_a_question(board):
    await send(board, question(1, project="DEMO"))
    await send(board, question(2, state="done", project="DEMO", status="answered", answer="Yes", answered_by="human:sam", answered_via="chat",
                               answered_at="2026-02-02T02:10:00Z"))
    page = await get(board, "/api/decisions/K-1")
    assert (page["status"], page["answer"], page["answered_by"], page["answered_via"]) == ("answered", "Yes", "human:sam", "chat")
    assert (await get(board, "/api/needs-you")) == []
    await send(board, question(3, state="done", project="DEMO", status="done", outcome="Sent on Friday"))
    assert (await decision(board))["outcome_evidence"] == "Sent on Friday"


async def test_a_question_that_is_gone_is_no_longer_asked_and_can_come_back(board):
    await send(board, question(1, project="DEMO"))
    await send(board, {"id": "g", "seq": 2, "at": NOW, "type": "record.gone", "record": {"id": "Q-1", "version": 2}})
    assert (await decision(board))["status"] == "moot" and (await get(board, "/api/needs-you")) == []
    await send(board, question(3, project="DEMO"))
    assert (await decision(board))["status"] == "open" and len((await get(board, "/api/needs-you"))) == 1


async def test_a_code_of_another_source_is_refused_with_the_reason(board):
    await send(board, question(1, project="DEMO"))
    [result], [reason] = await take(board, question(1, "other", project="DEMO"), source="shop")
    assert result == "refused" and "belongs to another source" in reason


# --- answers found at the source ---

async def test_the_first_answer_found_at_a_source_counts(board):
    def said(n, text, at):
        return {"id": f"a{n}", "to": "code:K-1", "text": text, "at": at, "by": "human:sam"}
    await send(board, work(1, answers=[said(2, "No", "2026-02-02T02:20:00Z"), said(1, "Yes", "2026-02-02T02:10:00Z")]))
    await send(board, question(2, project="DEMO"))
    d = await decision(board)
    assert (d["status"], d["answer"], d["answered_by"]) == ("answered", "Yes", "human:sam")
    # The asker's own source still says open: his answer stands.
    await send(board, question(3, project="DEMO", details="more"))
    assert (await decision(board))["answer"] == "Yes"


async def test_an_answer_to_a_question_of_todays_source(board):
    await ours(board, "D-9", "hermes-asks", status_category="todo", waiting_on="human:sam", question="Ship it?", reply_code="D-9", decision={})
    await send(board, work(1, answers=[{"id": "a", "to": "code:D-9", "text": "Ship it", "at": "2026-02-02T02:10:00Z", "by": "human:sam"}]))
    d = await decision(board, "D-9")
    assert (d["status"], d["answer"]) == ("answered", "Ship it")
    assert await board.query("select * from runner_messages") == []


# --- project notes ---

async def test_project_notes(board):
    note = {"kind": "context", "project": "DEMO", "context": {"page": "projects/demo.md", "summary": "A demo.", "topics": [{"name": "Prices", "line": "Ten"}]}}
    m = changed(1, "N", **note)
    del m["record"]["state"], m["record"]["waits_on"]
    await send(board, m)
    got = (await get(board, "/api/projects/DEMO/context"))["context"]
    assert (got["hub"], got["summary"], got["topics"], got["source"]) == ("projects/demo.md", "A demo.", [{"name": "Prices", "path": None, "line": "Ten"}], "desk")
    assert await board.query("select * from items") == []
    m2 = json.loads(json.dumps(m)) | {"id": "m2", "seq": 2}
    m2["record"]["project"] = "SHOP"
    await send(board, m2)
    assert (await get(board, "/api/projects/DEMO/context"))["context"] is None
    await send(board, {"id": "g", "seq": 3, "at": NOW, "type": "record.gone", "record": {"id": "N", "version": 3}})
    assert (await get(board, "/api/projects/SHOP/context"))["context"] is None


async def test_the_date_of_unchanged_notes_is_the_last_good_run_of_their_source(board):
    async def date():
        return (await get(board, "/api/projects/DEMO/context"))["context"]["synced_at"]

    async def report(seq, at, **run):
        await send(board, {"id": f"r{seq}", "seq": seq, "at": at, "type": "run.report", "run": run}, now=at)
    m = changed(1, "N", kind="context", project="DEMO", context={"summary": "A demo."})
    del m["record"]["state"], m["record"]["waits_on"]
    await send(board, m, now=NOW)
    assert await date() == NOW
    await report(2, NOW + 900, outcome="good", records=1)
    assert await date() == NOW + 900
    await report(3, NOW + 1800, outcome="failed", reason="no")
    assert await date() == NOW + 900
    await report(4, NOW + 2700, outcome="partly_good", skipped=[{"id": "other", "reason": "no"}])
    assert await date() == NOW + 2700
    await report(5, NOW + 3600, outcome="partly_good", skipped=[{"id": "N", "reason": "no"}])
    assert await date() == NOW
    await report(6, NOW + 4500, outcome="partly_good", skipped=[{"id": "other", "reason": "no"}], skipped_total=60)
    assert await date() == NOW
    # The same source the old way: every sync sends everything, so the date is when it arrived.
    await board.execute("update project_contexts set record = null")
    await report(7, NOW + 5400, outcome="good")
    assert await date() == NOW


# --- what is left out, and what could not be read ---

async def test_a_text_that_is_removed_goes_from_the_record_and_from_a_task_that_follows_it(board):
    await send(board, work(1, text="## Goal\n\nSell more.\n", done_when="It sells"))
    [t] = await board.query("select goal, description, done_when from tasks")
    assert t["goal"] == "Sell more." and t["done_when"] == "It sells"
    await send(board, work(2, not_read=["text", "done_when"]))
    assert (await board.query("select goal, done_when from tasks")) == [{"goal": "Sell more.", "done_when": "It sells"}]
    await send(board, work(3))
    [t] = await board.query("select goal, description, done_when from tasks")
    assert t["goal"] is None and t["description"].startswith("Created from ") and (await one(board, "W-1"))["body"] is None


async def test_a_removed_text_leaves_the_words_a_person_wrote(board):
    await send(board, work(1, text="## Goal\n\nSell more.\n"))
    await board.execute("update tasks set goal = 'Mine', text_from_source = 0")
    await send(board, work(2))
    assert (await board.query("select goal from tasks")) == [{"goal": "Mine"}]


async def test_a_wait_that_was_not_read_stays_and_one_left_out_goes(board):
    await send(board, work(1, wait={"until": "2026-02-03T00:00:00Z", "event": "a call"}))
    await send(board, work(2, not_read=["wait"]))
    r = await one(board, "W-1")
    assert (r["wait_known"], r["wait_event"]) == (1, "a call") and r["wait_until"]
    await send(board, work(3))
    assert (await one(board, "W-1"))["wait_known"] is None


async def test_the_change_and_the_sign_of_life_follow_the_same_rule(board):
    beat, change = {"at": "2026-02-02T02:00:00Z", "note": "typing", "idle": True}, {"merged_at": "2026-02-02T01:00:00Z", "branch": "b", "scope": "code"}
    await send(board, work(1, sign_of_life=beat, change=change))
    await send(board, work(2, not_read=["sign_of_life", "change"]))
    r = await one(board, "W-1")
    assert r["beat_at"] and r["beat_idle"] == 1 and r["merged_at"] and r["branch"] == "b" and r["change_scope"] == "code"
    await send(board, work(3))
    r = await one(board, "W-1")
    assert not any(r[k] for k in ("beat_at", "beat_note", "beat_idle", "merged_at", "branch", "change_scope"))


# --- the commands a source declared ---

async def test_the_task_page_hears_what_the_source_declared(board):
    async def page():
        return await get(board, "/api/tasks/DEMO-1/messages")

    await send(board, work(1))
    assert (await page())["declared"] == [], "a gateway that does not say it yet"
    body = {"source": "desk", "commands": ["validate", "note"], "messages": [work(2)]}
    assert (await gateway.take_in(board, body, now=NOW))["results"][0]["result"] == "applied"
    q = await page()
    assert (q["tracked_only"], q["runner"], q["declared"], q["source"], q["source_url"]) == (False, "desk", ["note", "validate"], "desk", f"{WEB}/W-1")
    await gateway.take_in(board, {**body, "commands": [], "messages": [work(3)]}, now=NOW)
    assert (await page())["declared"] == []


async def test_work_of_todays_sources_says_nothing_about_it(board):
    await board.execute("insert into source_commands values ('orca', '[]'), ('paperclip', '[]')")
    await ours(board, "bot#7", "orca", own_task=True)
    await ours(board, "OPS-1", "paperclip", own_task=True)
    for key in ("DEMO-1", "DEMO-2"):
        assert "declared" not in await get(board, f"/api/tasks/{key}/messages")


async def test_a_question_keeps_its_code(board):
    await send(board, question(1, project="DEMO"))
    [result], [reason] = await take(board, question(2, project="DEMO", code="K-2"))
    assert result == "refused" and "already has the code K-1" in reason
    m = question(3, project="DEMO", details="more")
    del m["record"]["question"]["code"]
    await send(board, m)
    assert [(d["reply_code"], d["context"]) for d in await board.query("select reply_code, context from decisions")] == [("K-1", "more")]


# --- the order things come in, and a source that moves here ---

def story():
    return {
        "work": work(0, "W", addresses=["desk:w"], epic="DEMO-E1", links=[link("requested_by", "desk:r")]),
        "change": changed(0, "C", kind="change", links=[link("delivers", "desk:w")]),
        "request": changed(0, "R", kind="request", addresses=["desk:r"]),
        "run": changed(0, "S", kind="run", links=[link("worked_by", "desk:w")]),
        "follow": changed(0, "F", kind="follow_up", links=[link("about", "desk:w")]),
        "question": question(0, "Q", links=[link("about", "desk:w")], asked_at="2026-02-02T02:00:00Z"),
        "answer": changed(0, "A", kind="run", answers=[{"id": "a", "to": "code:K-9", "text": "Yes", "at": "2026-02-02T02:10:00Z", "by": "human:sam"}]),
        "asked": question(0, "Q9", code="K-9", project="DEMO", links=[link("about", "desk:w")], asked_at="2026-02-02T02:00:00Z"),
    }


async def test_every_order_ends_the_same(board):
    await mk_epic(board)
    names = list(story())
    ends = set()
    for shift in range(len(names)):
        for turn in (1, -1):
            # A fresh world each time: other ids, the same story.
            src = f"desk{shift}{'a' if turn > 0 else 'b'}"
            text = json.dumps(story()).replace("K-", f"{src}-").replace("desk:", f"{src}:")
            msgs = json.loads(text)
            order = (names[shift:] + names[:shift])[::turn]
            for n, name in enumerate(order, 1):
                await send(board, msgs[name] | {"id": f"{src}{n}", "seq": n}, source=src)
            assert await record_links.settle(board, actor="cron", via="cron", now=NOW) == 0, order
            home = (await board.query("select t.id from items i join tasks t on t.id = i.task_id where i.source = ? and i.external_id = 'W'", (src,)))[0]["id"]
            items = await board.query("select external_id, task_id, filing, epic_id from items where source = ? order by 1", (src,))
            asked = await board.query("select d.external_id, d.task_id, d.status, d.answer, t.status as mirror, t.epic_id from decisions d "
                                      "left join tasks t on t.reply_code = d.reply_code where d.source = ? order by 1", (src,))
            # Q9 is answered: its own task is closed. One closed before its work came stays outside the epic, which nothing shows.
            ends.add(json.dumps([[(i["external_id"], i["task_id"] == home, *((i["filing"], i["epic_id"]) if i["external_id"] != "Q9" else ())) for i in items],
                                 [(d["external_id"], d["task_id"] == home, d["status"], d["answer"], d["epic_id"] if d["status"] == "open" else None) for d in asked]]))
    assert len(ends) == 1, "\n".join(sorted(ends))
    [end] = ends
    assert [i[1] for i in json.loads(end)[0]] == [False, True, True, False, False, True, True, True], end  # A alone; the questions have tasks of their own


@pytest.mark.parametrize("name", ["orca", "github-issues", "paperclip", "kanban"])
async def test_a_source_that_moves_to_the_gateway_keeps_its_records(board, name):
    await ours(board, "bot#7", name, own_task=True, status_category="in_progress", body="## Goal\n\nOld words.")
    before = await one(board, "bot#7")
    kind = "request" if name == "github-issues" else "work"
    await take(board, changed(1, "bot#7", kind=kind, title="New title", project="DEMO", own_task=True, state="in_progress"), source=name)
    after = await one(board, "bot#7")
    assert (after["id"], after["task_id"], after["title"], after["record_kind"]) == (before["id"], before["task_id"], "New title", kind)
    assert len(await board.query("select * from tasks")) == (1 if before["task_id"] else 0) or name == "github-issues"
    page = await get(board, "/api/tasks/DEMO-1/messages")
    assert page["runner"] is None, "no command may go by the old connector's name"


@pytest.mark.parametrize(("more", "why"), [
    ({"project": "DEMO", "epic": "DEMO-E9"}, None), ({"project": "DEMO", "task": "DEMO-99"}, None), ({"last_activity_at": "2030-01-01T00:00:00Z"}, "future"),
    ({"project": "NOPE"}, None)])
async def test_the_limits_the_document_names(board, more, why):
    [result], [reason] = await take(board, changed(1, **more))
    assert (result == "refused" and why in reason) if why else result == "applied"
