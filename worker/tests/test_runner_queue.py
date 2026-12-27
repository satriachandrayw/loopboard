"""The runner queue (docs/design-runner-queue.md): the owner queues a send-back, revision or cancel on a task, the
task's owning runner pulls it and acknowledges delivered, then acted on."""
import json
import subprocess
import sys
from pathlib import Path

from loopboard import runner_queue as rq
from tests.test_auth import NOW, access_app, add_token, bearer, claims, sign
from tests.test_reads import mk_epic, mk_item, mk_task
from tests.test_reads_decisions import mk_decision
from tests.screen import as_before

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "make_token.py"


def owner():
    return {"Cf-Access-Jwt-Assertion": sign(claims())}


async def setup(make_app):
    app, repo = access_app(make_app)
    e = await mk_epic(repo)
    return app, repo, e


async def orca_task(repo, e, ext="helper#7"):
    """A task whose origin is an Orca item, plus one worker of that item linked to it."""
    t = await mk_task(repo, epic_id=e, summary="Ship the thing")
    i = await mk_item(repo, ext, epic_id=e, source="orca", task_id=t, title="Ship the thing")
    await repo.execute("update tasks set origin_item_id = ? where id = ?", (i, t))
    await mk_item(repo, f"{ext}/ctx_1", epic_id=e, source="orca", task_id=t, cat="done", title="worker")
    return t


async def key_of(repo, t):
    return (await repo.first("select key from tasks where id = ?", (t,)))["key"]


async def queue(c, key, body, h=None):
    return await c.post(f"/api/tasks/{key}/messages", json=body, headers=owner() if h is None else h)


# --- who owns a task -------------------------------------------------------------------------------------------

def link(i, source, ext, cat="in_progress", last=1, url=None):
    return {"id": i, "source": source, "external_id": ext, "url": url, "status_category": cat, "last_activity_at": last}


def test_the_origin_item_names_the_runner():
    items = [link(1, "orca", "helper#7"), link(2, "kanban", "t_1", last=9)]
    assert rq.owner_of(items, 1) == {"runner": "orca", "target": "orca:helper#7", "tracked_only": False,
                                     "source_url": None}
    assert rq.owner_of(items, 2)["target"] == "kanban:t_1"


def test_an_orca_worker_is_addressed_by_its_item():
    assert rq.owner_of([link(1, "github", "o/r#3"), link(2, "orca", "helper#7/ctx_9")], 1)["target"] == "orca:helper#7"


def test_without_a_runner_origin_the_newest_open_runner_link_wins():
    items = [link(1, "github", "o/r#3"), link(2, "kanban", "t_old", cat="done", last=50),
             link(3, "kanban", "t_new", last=10), link(4, "hermes-asks", "D-4", last=5)]
    assert rq.owner_of(items, 1) == {"runner": "hermes", "target": "kanban:t_new", "tracked_only": False,
                                     "source_url": None}
    assert rq.owner_of([link(1, "hermes-asks", "D-4")], None)["target"] == "hermes-ask:D-4"


def test_paperclip_is_tracked_only():
    p = link(1, "paperclip", "ACME-12", url="https://paperclip.example/ACME-12")
    assert as_before(rq.owner_of([p, link(2, "kanban", "t_1")], 1)) == {
        "runner": None, "target": None, "tracked_only": True, "source_url": "https://paperclip.example/ACME-12"}
    assert rq.owner_of([p], None)["tracked_only"] is True
    assert rq.owner_of([link(2, "github", "o/r#1")], 2) == {"runner": None, "target": None, "tracked_only": False,
                                                           "source_url": None}


# --- the owner queues --------------------------------------------------------------------------------------------

async def test_a_send_back_queues_one_message_for_the_owning_runner(make_app, client_for):
    app, repo, e = await setup(make_app)
    key = await key_of(repo, await orca_task(repo, e))
    async with client_for(app) as c:
        r = await queue(c, key, {"kind": "send_back", "text": "  The test misses the empty case. "})
        assert r.status_code == 201
        m = r.json()
        assert {k: m[k] for k in ("runner", "kind", "target", "task_key", "text", "state", "created_by")} == {
            "runner": "orca", "kind": "send_back", "target": "orca:helper#7", "task_key": key,
            "text": "The test misses the empty case.", "state": "queued", "created_by": "human:owner@example.com"}
        page = (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()
    assert page["runner"] == "orca" and page["target"] == "orca:helper#7" and page["tracked_only"] is False
    assert page["can_send"] is True
    assert [x["id"] for x in page["messages"]] == [m["id"]]
    (ev,) = await repo.query("select * from events where kind = 'task.message_queued'")
    assert json.loads(ev["payload"]) == {"kind": "send_back", "message": m["id"], "runner": "orca",
                                         "target": "orca:helper#7"}


async def test_kinds_and_text_are_checked(make_app, client_for):
    app, repo, e = await setup(make_app)
    key = await key_of(repo, await orca_task(repo, e))
    async with client_for(app) as c:
        assert (await queue(c, key, {"kind": "answer", "text": "x"})).status_code == 422
        assert (await queue(c, key, {"kind": "send_back"})).status_code == 422
        assert (await queue(c, key, {"kind": "revise", "text": "   "})).status_code == 422
        assert (await queue(c, key, {"kind": "revise", "text": "x" * (rq.TEXT_MAX + 1)})).status_code == 422
        assert (await queue(c, key, {"kind": "cancel", "extra": 1})).status_code == 422
        assert (await queue(c, key, {"kind": "cancel"})).status_code == 201  # a cancel may go without words
        assert (await queue(c, "DEMO-99", {"kind": "cancel"})).status_code == 404
    assert (await repo.first("select count(*) as n from runner_messages"))["n"] == 1


async def test_only_the_owner_queues(make_app, client_for):
    app, repo, e = await setup(make_app)
    key = await key_of(repo, await orca_task(repo, e))
    agent = await add_token(repo, name="agent", scopes="read,write")
    human = await add_token(repo, name="me", scopes="read,write,human")
    runner = await add_token(repo, name="orca-runner", scopes="runner:orca")
    async with client_for(app) as c:
        assert (await queue(c, key, {"kind": "cancel"}, {})).status_code == 401
        assert (await queue(c, key, {"kind": "cancel"}, bearer(agent))).status_code == 403
        assert (await queue(c, key, {"kind": "cancel"}, bearer(runner))).status_code == 403
        assert (await queue(c, key, {"kind": "cancel"}, bearer(human))).status_code == 201
        page = (await c.get(f"/api/tasks/{key}/messages", headers=bearer(agent))).json()
    assert page["can_send"] is False and len(page["messages"]) == 1


async def test_a_paperclip_task_has_no_queue(make_app, client_for):
    app, repo, e = await setup(make_app)
    t = await mk_task(repo, epic_id=e)
    i = await mk_item(repo, "ACME-12", epic_id=e, source="paperclip", task_id=t)
    await repo.execute("update items set url = 'https://paperclip.example/ACME-12' where id = ?", (i,))
    await repo.execute("update tasks set origin_item_id = ? where id = ?", (i, t))
    key = await key_of(repo, t)
    async with client_for(app) as c:
        page = (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()
        r = await queue(c, key, {"kind": "send_back", "text": "redo"})
    assert as_before(page) == {"runner": None, "target": None, "tracked_only": True,
                    "source_url": "https://paperclip.example/ACME-12", "review": None, "can_send": True, "messages": []}
    assert r.status_code == 409 and r.json()["detail"] == "tracked_only"
    assert (await repo.first("select count(*) as n from runner_messages"))["n"] == 0


async def test_a_task_with_no_runner_link_is_refused(make_app, client_for):
    app, repo, e = await setup(make_app)
    t = await mk_task(repo, epic_id=e)
    await mk_item(repo, "o/r#3", epic_id=e, source="github", task_id=t)
    async with client_for(app) as c:
        r = await queue(c, await key_of(repo, t), {"kind": "cancel"})
    assert r.status_code == 409 and r.json()["detail"] == "no_runner"


# --- the runner pulls and acknowledges ---------------------------------------------------------------------------

async def queued(make_app, client_for, kind="send_back"):
    app, repo, e = await setup(make_app)
    key = await key_of(repo, await orca_task(repo, e))
    tok = await add_token(repo, name="orca-runner", scopes="runner:orca")
    async with client_for(app) as c:
        m = (await queue(c, key, {"kind": kind, "text": "Fix the empty case"})).json()
    return app, repo, key, tok, m


async def ack(c, tok, mid, state, evidence="turn queued in chat c1", runner="orca"):
    return await c.post(f"/api/runners/{runner}/messages/{mid}/ack", json={"state": state, "evidence": evidence},
                        headers=bearer(tok))


async def test_the_runner_pulls_its_queue_and_acks_each_message_once(make_app, client_for):
    app, repo, key, tok, m = await queued(make_app, client_for)
    hermes = await add_token(repo, name="hermes-runner", scopes="runner:hermes")
    async with client_for(app) as c:
        pulled = (await c.get("/api/runners/orca/messages", headers=bearer(tok))).json()
        assert [x["id"] for x in pulled["messages"]] == [m["id"]]
        assert pulled["messages"][0]["task_summary"] == "Ship the thing"
        assert (await c.get("/api/runners/hermes/messages", headers=bearer(hermes))).json() == {"messages": []}
        r1 = await ack(c, tok, m["id"], "delivered")
        r2 = await ack(c, tok, m["id"], "delivered", evidence="again")
        assert r1.status_code == r2.status_code == 200
        assert r1.json()["state"] == "delivered" and r1.json()["delivered_evidence"] == "turn queued in chat c1"
        assert r2.json()["delivered_evidence"] == "turn queued in chat c1"  # the first ack stands
        assert (await c.get("/api/runners/orca/messages", headers=bearer(tok))).json() == {"messages": []}
        r3 = await ack(c, tok, m["id"], "acted", evidence="orca item 7 reopened")
        assert r3.json()["state"] == "acted" and r3.json()["acted_at"] == NOW
        assert (await ack(c, tok, m["id"], "acted")).json()["acted_evidence"] == "orca item 7 reopened"
        page = (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()
    assert page["messages"][0]["state"] == "acted"
    kinds = [r["kind"] for r in await repo.query("select kind from events where subject_type = 'task' "
                                                  "and kind like 'task.message_%' order by id")]
    assert kinds == ["task.message_queued", "task.message_delivered", "task.message_acted"]


async def test_acted_implies_delivered(make_app, client_for):
    app, repo, key, tok, m = await queued(make_app, client_for, kind="cancel")
    async with client_for(app) as c:
        out = (await ack(c, tok, m["id"], "acted", evidence="card archived")).json()
    assert out["delivered_at"] == NOW and out["acted_at"] == NOW and out["state"] == "acted"


async def test_runner_routes_take_only_that_runners_token(make_app, client_for):
    app, repo, key, tok, m = await queued(make_app, client_for)
    hermes = await add_token(repo, name="hermes-runner", scopes="runner:hermes")
    read = await add_token(repo, name="reader", scopes="read,write")
    async with client_for(app) as c:
        assert (await c.get("/api/runners/orca/messages")).status_code == 401
        assert (await c.get("/api/runners/orca/messages", headers=bearer(hermes))).status_code == 403
        assert (await c.get("/api/runners/orca/messages", headers=bearer(read))).status_code == 403
        assert (await c.get("/api/runners/orca/messages", headers=owner())).status_code == 403  # Access: no
        assert (await c.get("/api/runners/nobody/messages", headers=bearer(tok))).status_code == 404
        assert (await ack(c, hermes, m["id"], "delivered", runner="hermes")).status_code == 404  # not its message
        assert (await ack(c, tok, 999, "delivered")).status_code == 404
        bad = await c.post(f"/api/runners/orca/messages/{m['id']}/ack", json={"state": "done", "evidence": "x"},
                           headers=bearer(tok))
        assert bad.status_code == 422
        assert (await ack(c, tok, m["id"], "delivered", evidence=" ")).status_code == 422
    assert (await repo.first("select delivered_at from runner_messages"))["delivered_at"] is None


# --- answers go through the Hermes queue -------------------------------------------------------------------------

async def answer_setup(make_app, source="hermes-asks"):
    app, repo = access_app(lambda **kw: make_app(answer_enabled=True, **kw))
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    await mk_decision(repo, "D-1", task_id=t, options=json.dumps(["yes", "no"]), source=source)
    return app, repo


async def test_a_loopboard_answer_queues_one_hermes_message(make_app, client_for):
    app, repo = await answer_setup(make_app)
    async with client_for(app) as c:
        seq = (await c.get("/api/decisions/D-1", headers=owner())).json()["seq"]
        assert (await c.post("/api/decisions/D-1/answer", json={"option": "a", "expected_seq": seq},
                             headers=owner())).status_code == 200
        again = await c.post("/api/decisions/D-1/answer", json={"option": "b", "expected_seq": seq}, headers=owner())
        assert again.status_code == 409
    (m,) = await rq.views(repo, "1 = 1")
    assert {k: m[k] for k in ("runner", "kind", "target", "text", "decision_code", "task_key", "state")} == {
        "runner": "hermes", "kind": "answer", "target": "hermes-ask:D-1", "text": "yes", "decision_code": "D-1",
        "task_key": "DEMO-1", "state": "queued"}


async def test_an_answer_owned_elsewhere_queues_nothing(make_app, client_for):
    app, repo = await answer_setup(make_app, source="orca")
    async with client_for(app) as c:
        seq = (await c.get("/api/decisions/D-1", headers=owner())).json()["seq"]
        assert (await c.post("/api/decisions/D-1/answer", json={"option": "a", "expected_seq": seq},
                             headers=owner())).status_code == 200
    assert await rq.views(repo, "1 = 1") == []


async def test_decision_delivery_events_move_its_answer_message(make_app, client_for):
    app, repo = await answer_setup(make_app)
    ack_tok = await add_token(repo, name="ack", scopes="decision:ack")
    async with client_for(app) as c:
        seq = (await c.get("/api/decisions/D-1", headers=owner())).json()["seq"]
        await c.post("/api/decisions/D-1/answer", json={"option": "a", "expected_seq": seq}, headers=owner())
        r = await c.post("/api/decisions/D-1/events", json={"kind": "decision.delivered", "evidence": "wake:s1"},
                         headers=bearer(ack_tok))
        assert r.status_code == 200
        (m,) = await rq.views(repo, "1 = 1")
        assert (m["state"], m["delivered_evidence"]) == ("delivered", "wake:s1")
        await c.post("/api/decisions/D-1/events", json={"kind": "decision.picked_up"}, headers=bearer(ack_tok))
    (m,) = await rq.views(repo, "1 = 1")
    assert (m["state"], m["acted_evidence"]) == ("acted", "picked up")


# --- tokens ------------------------------------------------------------------------------------------------------

def mint(*args):
    return subprocess.run([sys.executable, str(SCRIPT), "--name", "n", *args], capture_output=True, text=True)


def test_runner_tokens_go_alone():
    assert mint("--scopes", "runner:orca").returncode == 0
    assert mint("--scopes", "runner:hermes").returncode == 0
    assert mint("--scopes", "runner:orca,read").returncode != 0
    assert mint("--scopes", "runner:orca,runner:hermes").returncode != 0
    assert mint("--scopes", "runner:paperclip").returncode == 0  # the notes' delivery script (loopboard#72)
    assert mint("--scopes", "runner:paperclip,runner:hermes").returncode != 0


# --- a PR waiting on the owner gets review actions (Merge, Send back, Close) ------------------------------------

def pr(i, ext="acme/app#5", cat="review", merged=None, url="https://github.com/acme/app/pull/5", last=1,
       waiting="human:owner"):
    return {**link(i, "github", ext, cat=cat, last=last, url=url), "merged_at": merged, "waiting_on": waiting}


# --- which PR the review actions are about (#22): the one waiting on the owner's review -------------------------

TASK = {"waiting_on": "human:owner", "origin_item_id": 9}


def test_the_pr_in_review_wins_over_one_in_checks_whichever_is_newer():
    review = pr(1, "acme/app#5", last=10)
    for checks_last in (5, 20):  # older and newer than the PR in review
        checks = pr(2, "acme/app#6", last=checks_last, waiting="source:CI")
        assert rq.review_of([review, checks], TASK)["pr"] == "github:acme/app#5"
        assert rq.review_of([checks, review], TASK)["pr"] == "github:acme/app#5"


def test_among_prs_in_review_the_origin_first_then_the_newest():
    old, new = pr(1, "acme/app#5", last=10), pr(2, "acme/app#6", last=20)
    assert rq.review_of([old, new], TASK)["pr"] == "github:acme/app#6"
    assert rq.review_of([old, new], {**TASK, "origin_item_id": 1})["pr"] == "github:acme/app#5"
    # The origin PR still has to wait on the owner: an origin in checks does not take the actions.
    in_checks = {**old, "waiting_on": "source:CI"}
    assert rq.review_of([in_checks, new], {**TASK, "origin_item_id": 1})["pr"] == "github:acme/app#6"


def test_no_review_when_no_open_pr_waits_on_the_owner():
    checks = pr(1, "acme/app#5", waiting="source:CI")
    failed = pr(2, "acme/app#6", waiting="agent:helper")  # checks failed: back with the agent
    draft = pr(3, "acme/app#7", cat="in_progress")  # a draft is not in review, whoever it waits on
    assert rq.review_of([checks, failed, draft], TASK) is None
    assert rq.review_of([checks], TASK) is None
    assert rq.review_of([{**checks, "waiting_on": None}], TASK) is None


def test_review_is_offered_for_an_open_pr_of_a_task_waiting_on_a_human():
    task = {"waiting_on": "human:owner", "origin_item_id": 1}
    assert rq.review_of([pr(1)], task) == {"pr": "github:acme/app#5", "url": "https://github.com/acme/app/pull/5",
                                           "runner": "hermes", "target": "github:acme/app#5", "relay": None}
    assert rq.review_of([pr(1)], {**task, "waiting_on": "agent:x"}) is None
    assert rq.review_of([pr(1, merged=5)], task) is None
    assert rq.review_of([pr(1, cat="canceled")], task) is None


def test_a_review_goes_to_the_open_runner_record_else_hermes_relays():
    task = {"waiting_on": "human:owner", "origin_item_id": 1}
    orca_open = link(2, "orca", "helper#3", cat="in_progress")
    assert rq.review_of([pr(1), orca_open], task)["target"] == "orca:helper#3"
    assert rq.review_of([pr(1), orca_open], task)["runner"] == "orca"
    closed = rq.review_of([pr(1), {**orca_open, "status_category": "done"}], task)  # a closed record owns no PR
    assert (closed["runner"], closed["target"]) == ("hermes", "github:acme/app#5")
    paper = rq.review_of([pr(1), link(3, "paperclip", "OPS-14")], task)
    assert (paper["runner"], paper["target"], paper["relay"]) == ("hermes", "github:acme/app#5", "paperclip:OPS-14")


async def pr_task(repo, e, *, paperclip=False, waiting="human:owner"):
    t = await mk_task(repo, epic_id=e, summary="Add the court cases", waiting_on=waiting)
    i = await mk_item(repo, "acme/app#5", epic_id=e, source="github", task_id=t, cat="review", title="PR five",
                      waiting_on=waiting)
    await repo.execute("update items set url = 'https://github.com/acme/app/pull/5' where id = ?", (i,))
    await repo.execute("update tasks set origin_item_id = ? where id = ?", (i, t))
    if paperclip:
        await mk_item(repo, "OPS-14", epic_id=e, source="paperclip", task_id=t)
    return await key_of(repo, t)


async def test_merge_send_back_and_close_on_a_paperclip_pr_are_queued_to_hermes(make_app, client_for):
    app, repo, e = await setup(make_app)
    key = await pr_task(repo, e, paperclip=True)
    async with client_for(app) as c:
        page = (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()
        assert page["tracked_only"] is True and page["review"] == {
            "pr": "github:acme/app#5", "url": "https://github.com/acme/app/pull/5", "runner": "hermes",
            "target": "github:acme/app#5", "relay": "paperclip:OPS-14"}
        sent = []
        for body in ({"kind": "send_back", "text": "Add a test for the empty list"}, {"kind": "merge"},
                     {"kind": "close", "text": "Superseded"}):
            r = await queue(c, key, body)
            assert r.status_code == 201, r.text
            sent.append(r.json())
        assert (await queue(c, key, {"kind": "revise", "text": "x"})).status_code == 409  # tracked only otherwise
        assert (await queue(c, key, {"kind": "merge", "text": "x" * (rq.TEXT_MAX + 1)})).status_code == 422
    assert [(m["kind"], m["runner"], m["target"], m["pr"], m["relay"]) for m in sent] == [
        (k, "hermes", "github:acme/app#5", "github:acme/app#5", "paperclip:OPS-14")
        for k in ("send_back", "merge", "close")]
    assert sent[1]["pr_url"] == "https://github.com/acme/app/pull/5"


async def test_merge_needs_an_open_pr_waiting_on_the_owner(make_app, client_for):
    app, repo, e = await setup(make_app)
    key = await key_of(repo, await orca_task(repo, e))
    agent_key = await pr_task(repo, e, waiting="agent:helper")
    async with client_for(app) as c:
        r1 = await queue(c, key, {"kind": "merge"})
        r2 = await queue(c, agent_key, {"kind": "close"})
        page = (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()
    assert (r1.status_code, r1.json()["detail"]) == (409, "no_review")
    assert (r2.status_code, r2.json()["detail"]) == (409, "no_review")
    assert page["review"] is None


async def two_pr_task(repo, e, *, review_waits="human:owner"):
    """An Orca task waiting on the owner with two open PRs: #5 (older) waits on `review_waits`, #6 (newer) on CI."""
    t = await orca_task(repo, e)
    await repo.execute("update tasks set waiting_on = 'human:owner' where id = ?", (t,))
    await mk_item(repo, "acme/app#5", epic_id=e, source="github", task_id=t, cat="review", waiting_on=review_waits,
                  last=NOW - 3600)
    await mk_item(repo, "acme/app#6", epic_id=e, source="github", task_id=t, cat="review", waiting_on="source:CI",
                  last=NOW)
    return await key_of(repo, t)


async def test_merge_goes_to_the_pr_waiting_on_review_not_the_one_in_checks(make_app, client_for):
    app, repo, e = await setup(make_app)
    key = await two_pr_task(repo, e)
    async with client_for(app) as c:
        page = (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()
        r = await queue(c, key, {"kind": "merge"})
    assert page["review"]["pr"] == "github:acme/app#5"
    assert r.status_code == 201, r.text
    assert (r.json()["runner"], r.json()["target"], r.json()["pr"]) == ("orca", "orca:helper#7", "github:acme/app#5")


async def test_with_no_pr_in_review_merge_is_refused_and_the_task_actions_stay(make_app, client_for):
    app, repo, e = await setup(make_app)
    key = await two_pr_task(repo, e, review_waits="agent:helper")  # #5's checks failed, #6's are running
    async with client_for(app) as c:
        page = (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()
        merge = await queue(c, key, {"kind": "merge"})
        close = await queue(c, key, {"kind": "close"})
        back = await queue(c, key, {"kind": "send_back", "text": "Fix the failing test"})
    assert page["review"] is None and page["runner"] == "orca"
    assert [(x.status_code, x.json()["detail"]) for x in (merge, close)] == [(409, "no_review")] * 2
    # A send-back still reaches the agent that owns the task, about the task, not about one PR.
    assert back.status_code == 201, back.text
    assert (back.json()["runner"], back.json()["target"], back.json()["pr"]) == ("orca", "orca:helper#7", None)


async def test_an_agent_token_cannot_merge(make_app, client_for):
    app, repo, e = await setup(make_app)
    key = await pr_task(repo, e)
    agent = await add_token(repo, name="agent", scopes="read,write")
    async with client_for(app) as c:
        assert (await queue(c, key, {"kind": "merge"}, bearer(agent))).status_code == 403
    assert (await repo.first("select count(*) as n from runner_messages"))["n"] == 0
