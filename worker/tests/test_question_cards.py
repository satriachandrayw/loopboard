"""A question card an agent put on its Paperclip issue shows in Needs you, on the issue's own task, and leaves when it
is settled there (loopboard#5); an issue assigned to the owner shows as waiting on him (loopboard#4)."""
import json

from loopboard import reads
from tests.test_auth import add_token
from tests.test_ingest import NOW, T1, T2, item, post, setup
from tests.test_ingest_decisions import decision, devents
from tests.test_reads_decisions import mk_decision
from tests.screen import as_before

CARD = "0a1b2c3d-0000-4000-8000-000000000001"
CARD2 = "9f8e7d6c-0000-4000-8000-000000000002"
URL = "https://paperclip.example.test/issues/OPS-1"


def card(cid=CARD, **over):
    d = dict(id=cid, kind="request_confirmation", question="Merge the upload fix?", answer_how="Answer it in Paperclip.",
             context="CI is green.", url=f"{URL}#interaction-{cid}", asked_at=NOW - 3600,
             buttons=[{"id": "accept", "label": "Merge it"}, {"id": "reject", "label": "Not yet"}])
    d.update(over)
    return d


def issue(**over):
    d = dict(external_id="OPS-1", title="Fix uploads", url=URL, status_category="review", raw_status="in_review",
             project_key="DEMO", own_task=True, task_refs=["OPS-1"], waiting_on="agent:builder")
    d.update(over)
    return item(**d)


async def paperclip(make_app, client_for):
    app, repo, _ = await setup(make_app, client_for)
    await repo.execute("insert into projects(key,name,created_at) values ('DEMO','DEMO',1)")
    t = await add_token(repo, name="pc", scopes="ingest", source="paperclip")

    async def send(*items):
        r = await post(client_for, app, t, list(items), source="paperclip")
        assert r.status_code == 200, r.text
        return r.json()
    return repo, send


async def rows(repo):
    return await reads.needs_you(repo, now=NOW)


async def test_a_pending_card_is_one_row_on_the_issues_own_task(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    out = await send(issue(cards=[card()]))
    assert (out["cards_created"], out["own_tasks"], out["ask_tasks"]) == (1, 1, 0)
    (r,) = await rows(repo)
    assert (r["ref"], r["question"], r["ask_kind"], r["reply_code"]) == (
        "DEMO-1", "Merge the upload fix?", "decide", "pc:0a1b2c3d")
    assert r["url"] == f"{URL}#interaction-{CARD}" and r["reasons"] == ["an agent asked you"]
    d = r["decision"]
    assert d["options"] == ["Merge it", "Not yet"] and d["context"] == "CI is green."
    assert d["asked_at"] == NOW - 3600 and d["task_key"] == "DEMO-1"
    # answered in Paperclip, at the card itself
    assert as_before(d["answer_at"]) == {"source": "paperclip", "ref": "OPS-1", "url": f"{URL}#interaction-{CARD}"}
    assert (await repo.first("select count(*) as n from tasks"))["n"] == 1
    # what sending an answer back needs (loopboard#73)
    kept = json.loads((await decision(repo, "pc:0a1b2c3d"))["card"])
    assert (kept["id"], kept["kind"], kept["link_only"]) == (CARD, "request_confirmation", False)
    assert kept["buttons"] == [{"id": "accept", "label": "Merge it"}, {"id": "reject", "label": "Not yet"}]


async def test_the_task_reads_as_waiting_on_him(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    await send(issue(cards=[card()]))
    t = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert t["waits_on_you"] and "blocked_needs_input" in t["flags"] and t["status"] == "review"
    assert t["ask"]["question"] == "Merge the upload fix?"
    assert [a["reply_code"] for a in t["open_asks"]] == ["pc:0a1b2c3d"]


async def test_the_same_card_again_changes_nothing(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    await send(issue(cards=[card()]))
    before = await decision(repo, "pc:0a1b2c3d")
    out = await send(issue(cards=[card()]))
    assert (out["cards_created"], out["cards_closed"]) == (0, 0)
    assert await decision(repo, "pc:0a1b2c3d") == before and len(await devents(repo)) == 1


async def test_a_card_answered_there_leaves_with_its_answer(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    await send(issue(cards=[card()]))
    out = await send(issue(last_activity_at=T2, cards=[], settled_cards=[
        {"id": CARD, "answer": "Merge it", "answered_by": "human:owner", "answered_at": NOW - 60}]))
    assert out["cards_closed"] == 1 and await rows(repo) == []
    d = await decision(repo, "pc:0a1b2c3d")
    assert (d["status"], d["answer"], d["answered_by"], d["answered_at"], d["answered_via"]) == (
        "done", "Merge it", "human:owner", NOW - 60, None)
    assert [e["kind"] for e in await devents(repo)] == ["decision.created", "decision.answered"]


async def test_a_card_withdrawn_there_leaves_unanswered(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    await send(issue(cards=[card()]))
    await send(issue(last_activity_at=T2, cards=[]))
    assert await rows(repo) == [] and (await decision(repo, "pc:0a1b2c3d"))["status"] == "moot"


async def test_a_card_leaves_when_its_issue_closes_even_if_still_pending_there(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    await send(issue(cards=[card()]))
    await send(issue(status_category="done", raw_status="done", waiting_on=None, last_activity_at=T2, cards=[card()]))
    assert await rows(repo) == []
    d = await decision(repo, "pc:0a1b2c3d")
    assert (d["status"], d["outcome_evidence"]) == ("moot", "Its issue closed")


async def test_a_reopened_issues_card_asks_again(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    await send(issue(cards=[card()]))
    await send(issue(status_category="done", raw_status="done", waiting_on=None, last_activity_at=T2))
    await send(issue(last_activity_at="2026-11-12T11:00:00+07:00", cards=[card()]))
    assert [r["reply_code"] for r in await rows(repo)] == ["pc:0a1b2c3d"]


async def test_a_payload_without_cards_keeps_them(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    await send(issue(cards=[card()]))
    await send(issue(last_activity_at=T2))  # the read of its cards failed in this run
    assert len(await rows(repo)) == 1


async def test_an_older_payload_does_not_close_a_card(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    await send(issue(last_activity_at=T2, cards=[card()]))
    assert (await send(issue(last_activity_at=T1, cards=[])))["skipped_older"] == 1
    assert len(await rows(repo)) == 1


async def test_two_cards_are_one_row_that_counts_the_other(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    await send(issue(cards=[card(CARD2, question="Which plan?", asked_at=NOW - 60), card()]))
    (r,) = await rows(repo)
    assert (r["question"], r["more_questions"]) == ("Merge the upload fix?", 1)
    t = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert [a["question"] for a in t["open_asks"]] == ["Merge the upload fix?", "Which plan?"]


async def test_a_link_only_card_has_no_choices(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    await send(issue(cards=[card(link_only=True)]))
    (r,) = await rows(repo)
    assert r["decision"]["options"] == [] and r["url"].endswith(CARD)
    kept = json.loads((await decision(repo, "pc:0a1b2c3d"))["card"])
    assert kept["link_only"] is True and len(kept["buttons"]) == 2


async def test_an_open_d_code_for_the_same_issue_leaves_one_row(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    await send(issue(waiting_on="human:owner", cards=[card()]))
    tid = (await repo.first("select id from tasks"))["id"]
    await mk_decision(repo, "D-5", task_id=tid, source="hermes-asks", question="Merge it?")
    assert await rows(repo) == []  # the D-code's own question task lists it; the issue's task adds no second row
    t = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert {a["reply_code"] for a in t["open_asks"]} == {"D-5", "pc:0a1b2c3d"}
    assert not any(r.get("no_question") for r in await reads.stalled(repo, now=NOW))
    await repo.execute("update decisions set status = 'answered' where reply_code = 'D-5'")
    assert [r["reply_code"] for r in await rows(repo)] == ["pc:0a1b2c3d"]


async def test_an_issue_assigned_to_him_waits_on_him_until_it_is_given_back(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    await send(issue())
    assert await rows(repo) == []
    await send(issue(waiting_on="human:owner"))  # same activity time: the assignment alone changed
    (r,) = await rows(repo)
    assert (r["question"], r["ask_kind"], r["reply_code"], r["url"]) == (
        "OPS-1 is assigned to you. What happens next?", "decide", None, URL)
    assert r["waiting_on"] == "human:owner" and r["decision"] is None
    await send(issue(waiting_on="agent:builder", last_activity_at=T2))
    assert await rows(repo) == []
    await send(issue(waiting_on="human:owner", last_activity_at="2026-11-12T11:00:00+07:00"))
    await send(issue(status_category="done", waiting_on=None, last_activity_at="2026-11-12T12:00:00+07:00"))
    assert await rows(repo) == []


async def test_a_card_on_an_issue_assigned_to_him_is_one_row(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    await send(issue(waiting_on="human:owner", cards=[card()]))
    assert [r["question"] for r in await rows(repo)] == ["Merge the upload fix?"]


async def test_other_sources_cards_are_ignored(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await repo.execute("insert into projects(key,name,created_at) values ('DEMO','DEMO',1)")
    assert (await post(client_for, app, t, [issue(cards=[card()])])).status_code == 200
    assert await decision(repo, "pc:0a1b2c3d") is None


async def test_he_cannot_answer_a_card_on_the_board(make_app, client_for):
    from tests.test_auth import access_app, claims, sign
    app, repo = access_app(lambda **kw: make_app(answer_enabled=True, **kw))
    await repo.execute("insert into projects(key,name,created_at) values ('DEMO','DEMO',1)")
    t = await add_token(repo, name="pc", scopes="ingest", source="paperclip")
    await post(client_for, app, t, [issue(cards=[card()])], source="paperclip")
    seq = (await decision(repo, "pc:0a1b2c3d"))["seq"]
    async with client_for(app) as c:
        r = await c.post("/api/decisions/pc:0a1b2c3d/answer", json={"option": "a", "text": None, "expected_seq": seq},
                         headers={"Cf-Access-Jwt-Assertion": sign(claims())})
    assert r.status_code == 409 and r.json()["error"] == "answer_at_source"
    assert (await decision(repo, "pc:0a1b2c3d"))["status"] == "open"


async def test_an_assigned_issues_task_page_links_to_it(make_app, client_for):
    repo, send = await paperclip(make_app, client_for)
    await send(issue(waiting_on="human:owner"))
    t = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert t["ask"]["answer_how"].startswith("Open the issue in Paperclip") and t["ask"]["url"] == URL


async def test_a_card_is_not_a_follow_up_of_his_merge(make_app, client_for):
    """Only the agent his Merge went to follows up on it; a card is its Paperclip agent's own question."""
    repo, send = await paperclip(make_app, client_for)
    await send(issue(cards=[card(asked_at=NOW - 60)]))
    tid = (await repo.first("select id from tasks"))["id"]
    await repo.execute("insert into runner_messages(runner, kind, task_id, target, created_by, created_at) "
                       "values ('hermes', 'merge', ?, 'kanban:t_1', 'human:o', ?)", (tid, NOW - 600))
    t = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert t["pending"]["kind"] == "merge" and "follow_ups" not in t
    assert [a["reply_code"] for a in t["open_asks"]] == ["pc:0a1b2c3d"]
