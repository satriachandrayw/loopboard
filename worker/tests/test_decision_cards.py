"""Every open decision shows its card (LOOPBOARD-181, loopboard#33): the link rule also reaches a Paperclip issue
the question names by key in any project, and an issue number in the decision's own project; an Orca item's own
chat (`own_chat`) links a decision asked in that chat, while it is open or when it was asked within the last day. A
decision that has a card keeps it."""
import json

from tests.test_decision_asked_in import CHAT, OTHER_CHAT
from tests.test_decision_links_any_project import CLOSED, answered, two_projects
from tests.test_ingest import NOW, post, setup
from tests.test_ingest_decisions import ask_item, decision, devents
from tests.test_ingest_orca_decisions import two_sources
from tests.test_ingest_own_task import orca, task_of
from tests.test_reads import mk_item, mk_task


async def other_epic(repo):
    return (await repo.first("select id from epics where key = 'OTHER-E1'"))["id"]


# --- a Paperclip issue named by its key, in any project ------------------------------------------------------

async def test_a_paperclip_key_links_its_issues_card_in_another_project(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    _, _, pid = await two_projects(repo)
    clip = await mk_item(repo, "CLIP-9315", epic_id=await other_epic(repo), project_id=pid["OTHER"],
                         source="paperclip", title="filter readers")
    card = (await repo.first("select task_id from items where id = ?", (clip,)))["task_id"]
    await post(client_for, app, t, [
        # A job alert guessed into the default project, and one first seen closed with no project.
        ask_item("c-1", question="CLIP-9315: apply migration 0277, then merge?", project_key="DEMO", dec={}),
        ask_item("c-2", question="Release CLIP-9315 now?", **CLOSED, dec=answered()),
        # One key on the board and one not: the one it can see.
        ask_item("c-3", question="Refile CLIP-9315 and CLIP-9506 as fresh issues?", project_key="DEMO", dec={}),
    ])
    for code in ("c-1", "c-2", "c-3"):
        d = await decision(repo, code)
        assert (d["task_id"], d["project_id"], d["link_how"]) == (card, pid["OTHER"], "tracker_key"), code


async def test_two_paperclip_cards_or_a_canceled_one_are_no_match(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    _, _, pid = await two_projects(repo)
    epic = await other_epic(repo)
    await mk_item(repo, "CLIP-1", epic_id=epic, project_id=pid["OTHER"], source="paperclip", title="one")
    await mk_item(repo, "CLIP-2", epic_id=epic, project_id=pid["OTHER"], source="paperclip", title="two")
    await mk_item(repo, "CLIP-3", epic_id=epic, project_id=pid["OTHER"], source="paperclip", title="gone",
                  cat="canceled")
    await post(client_for, app, t, [
        ask_item("c-1", question="Release CLIP-1 and CLIP-2?", project_key="DEMO", dec={}),
        ask_item("c-2", question="Restart CLIP-3?", project_key="DEMO", dec={}),
    ])
    for code in ("c-1", "c-2"):
        d = await decision(repo, code)
        assert (d["task_id"], d["project_id"], d["link_how"]) == (None, pid["DEMO"], "project"), code


async def test_a_loopboard_key_still_comes_before_a_paperclip_key(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    demo_task, _, pid = await two_projects(repo)
    await mk_item(repo, "CLIP-9", epic_id=await other_epic(repo), project_id=pid["OTHER"], source="paperclip",
                  title="clip")
    await post(client_for, app, t, [ask_item(question="DEMO-1 waits on CLIP-9: ship?", project_key="DEMO", dec={})])
    d = await decision(repo)
    assert (d["task_id"], d["link_how"]) == (demo_task, "text")


# --- an issue number in the decision's own project -----------------------------------------------------------

async def test_an_issue_number_links_in_the_own_project_and_a_pull_request_comes_first(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    _, _, pid = await two_projects(repo)
    epic = await other_epic(repo)
    issue = await mk_item(repo, "acme/app#6", epic_id=epic, project_id=pid["OTHER"], source="github-issues",
                          title="the issue")
    pr = await mk_item(repo, "acme/app#12", epic_id=epic, project_id=pid["OTHER"], source="github", title="pr")
    await mk_item(repo, "acme/app#12x", epic_id=epic, project_id=pid["OTHER"], source="github-issues", title="x")
    tasks = {k: (await repo.first("select task_id from items where id = ?", (v,)))["task_id"]
             for k, v in (("issue", issue), ("pr", pr))}
    await post(client_for, app, t, [
        ask_item("c-1", question="Close issue #6 (the agent says it is done)?", project_key="OTHER", dec={}),
        ask_item("c-2", question="Merge PR #12?", project_key="OTHER", dec={}),
        ask_item("c-3", question="Close issue #6?", project_key="DEMO", dec={}),  # another project: no match
    ])
    assert ((await decision(repo, "c-1"))["task_id"], (await decision(repo, "c-1"))["link_how"]) == (
        tasks["issue"], "pr")
    assert (await decision(repo, "c-2"))["task_id"] == tasks["pr"]
    assert (await decision(repo, "c-3"))["task_id"] is None


async def test_a_number_step_needs_one_number_and_an_issue_must_be_called_one(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    _, _, pid = await two_projects(repo)
    epic = await other_epic(repo)
    await mk_item(repo, "acme/app#1", epic_id=epic, project_id=pid["OTHER"], source="github-issues", title="one")
    await mk_item(repo, "acme/app#7", epic_id=epic, project_id=pid["OTHER"], source="github", title="seven")
    await post(client_for, app, t, [
        ask_item("c-1", question="Paperclip filled account #1 twice today: what now?", project_key="OTHER", dec={}),
        ask_item("c-2", question="Merge PR #7 and PR #8?", project_key="OTHER", dec={}),
        ask_item("c-3", question="Pick one of issues #7 to #19?", project_key="OTHER", dec={}),
        ask_item("c-4", question="Close issue #1?", project_key="OTHER", dec={}),
    ])
    got = {c: (await decision(repo, c))["link_how"] for c in ("c-1", "c-2", "c-3", "c-4")}
    assert got == {"c-1": "project", "c-2": "project", "c-3": "project", "c-4": "pr"}


async def test_an_asks_own_echo_is_never_its_card(make_app, client_for):
    """The tracker step reads item titles of the project; an ask item's title is its question, so a key in the
    question matched the decision's own ask (or another ask that names the key). Ask items are never a card."""
    app, repo, t = await setup(make_app, client_for)
    _, _, pid = await two_projects(repo)
    q1, q2 = "Merge PR #470 for TRK-5116?", "TRK-5116 again: merge?"
    # An ask item's title is its question, as the asks connector sends it.
    await post(client_for, app, t, [ask_item("c-1", question=q1, title=q1, project_key="DEMO", dec={})])
    # A later ask naming the same key, and the rule run again over the first (as the backfill does).
    await post(client_for, app, t, [ask_item("c-2", question=q2, title=q2, project_key="DEMO", dec={})])
    from loopboard.ingest import link_rule, rule_input
    from collections import Counter
    news = {"c-1": rule_input(q1, [], "thread", project_id=pid["DEMO"])}
    links, *_ = await link_rule(repo, news, out=Counter())
    assert links["c-1"][:3] == (None, None, "project")
    assert (await decision(repo, "c-2"))["link_how"] == "project"


# --- an Orca item's own chat ---------------------------------------------------------------------------------

def in_chat(chat=CHAT, name="End 4 tests"):
    return {"asked_in": {"kind": "orca_chat", "name": name, "ref": chat}}


async def test_a_decision_asked_in_an_items_own_chat_links_to_its_card(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    await post(client_for, app, asks, [
        ask_item("D-1", dec=in_chat()),  # open
        # asked and answered within the hour (before a sync saw it open)
        ask_item("D-2", **CLOSED, dec=answered(created_at=NOW - 3600, answered_at=NOW - 600, **in_chat())),
        # asked long ago, answered just now: a chat drifts, so it is left as it is
        ask_item("D-3", **CLOSED, dec=answered(created_at=NOW - 3 * 86400, answered_at=NOW - 600, **in_chat())),
        ask_item("D-4", dec=in_chat(OTHER_CHAT, "Main chat")),  # another chat
        ask_item("D-5", dec={"asked_in": {"kind": "telegram", "name": "Machine", "ref": CHAT}}),  # same ref, Telegram
    ])
    r = await post(client_for, app, o, [orca(own_chat=CHAT)], source="orca")
    assert r.status_code == 200, r.text
    assert r.json()["decisions_linked"] == 2
    task = await task_of(repo, "helper#1")
    for code in ("D-1", "D-2"):
        d = await decision(repo, code)
        assert (d["task_id"], d["project_id"], d["link_how"]) == (task["id"], task["project_id"], "task"), code
    for code in ("D-3", "D-4", "D-5"):
        assert (await decision(repo, code))["task_id"] != task["id"], code
    whys = sorted(json.loads(e["payload"])["why"] for e in await devents(repo, "decision.linked"))
    assert whys == ["asked in the chat of orca:helper#1"] * 2
    # The next sync changes nothing.
    r = await post(client_for, app, o, [orca(own_chat=CHAT)], source="orca")
    assert r.json()["decisions_linked"] == 0


async def test_a_decision_that_has_a_card_keeps_it_and_a_code_named_now_wins(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    own = await mk_task(repo, epic_id=1)  # DEMO-1
    await post(client_for, app, asks, [ask_item("D-1", dec={"task": "DEMO-1", **in_chat()}),
                                       ask_item("D-2", dec=in_chat())])
    r = await post(client_for, app, o, [orca("helper#2", decision_codes=["D-2"]), orca(own_chat=CHAT)],
                   source="orca")
    assert r.json()["decisions_linked"] == 1
    assert (await decision(repo, "D-1"))["task_id"] == own
    assert (await decision(repo, "D-2"))["task_id"] == (await task_of(repo, "helper#2"))["id"]


async def test_a_worker_item_never_links_by_chat(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    await post(client_for, app, asks, [ask_item("D-1", dec=in_chat())])
    from tests.test_decision_asked_in import worker
    r = await post(client_for, app, o, [worker("helper#1/ctx_a1", own_chat=CHAT)], source="orca")
    assert r.status_code == 200, r.text
    assert r.json()["decisions_linked"] == 0


async def test_own_chat_from_another_source_is_ignored_and_a_long_one_refused(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    await post(client_for, app, asks, [ask_item("D-1", dec=in_chat())])
    r = await post(client_for, app, asks, [orca("t_00000001", own_chat=CHAT)])
    assert r.status_code == 200, r.text
    assert (await decision(repo, "D-1"))["task_id"] is None
    r = await post(client_for, app, o, [orca(own_chat="x" * 101)], source="orca")
    assert r.status_code == 422


async def test_orca_ingest_with_own_chats_keeps_the_d1_budget(client_for):
    """Chats ride in the select the item's codes and workers already use: no extra D1 call."""
    from loopboard.app import build_app
    from loopboard.db import Repo
    from tests.fakes.d1 import FakeD1
    from tests.test_auth import add_token
    from tests.test_decision_asked_in import worker
    from tests.test_ingest import CountingD1, mk_epic

    db = FakeD1()
    db.apply_migrations()
    repo = Repo(db)
    app = build_app(db=db, clock=lambda: NOW)
    o = await add_token(repo, name="orca", scopes="ingest", source="orca")
    asks = await add_token(repo, name="asks", scopes="ingest", source="kanban")
    await mk_epic(repo)
    await post(client_for, app, asks, [
        ask_item(f"D-{n}", dec=(in_chat(f"chat-{n}") if n % 2 else
                                {"asked_in": {"kind": "orca_worker", "name": "w", "ref": f"ctx_{n}"}}))
        for n in range(50)])
    items = [worker(f"helper#{n}/ctx_{n}") for n in range(50)] + [
        orca(f"helper#{n}", claims=[f"orca:helper#{n}/ctx_{n}"], own_chat=f"chat-{n}") for n in range(50)]
    counter = CountingD1(db)
    r = await post(client_for, app, o, items, source="orca")
    assert r.json()["decisions_linked"] == 50
    assert counter.calls <= 12, counter.calls
    counter.calls = 0
    r = await post(client_for, app, o, items, source="orca")
    assert r.json()["decisions_linked"] == 0
    assert counter.calls <= 12, counter.calls


# --- a Telegram topic's link ---------------------------------------------------------------------------------

async def test_a_telegram_topic_carries_its_thread_and_health_its_link_start(make_app, client_for):
    from loopboard.app import build_app, parse_topic_url
    from tests.fakes.d1 import FakeD1
    from loopboard.db import Repo
    from tests.test_auth import add_token, bearer

    assert parse_topic_url(" https://t.me/c/123/ ") == "https://t.me/c/123"
    for bad in (None, "", "http://t.me/c/1", "https://t.me/c/1?x=2", "javascript:alert(1)", "https://t.me/c/1 x"):
        assert parse_topic_url(bad) == "", bad
    app, repo, t = await setup(make_app, client_for)
    await mk_task(repo)  # project DEMO
    await post(client_for, app, t, [
        ask_item("D-1", dec={"asked_in": {"kind": "telegram", "name": "Owner desk", "ref": "501"}}),
        ask_item("D-2", dec={"asked_in": {"kind": "telegram", "name": None, "ref": "general"}}),  # not a thread id
        ask_item("D-3", dec={"asked_in": {"kind": "job", "name": "Nightly", "ref": "123"}}),
    ])
    rt = await add_token(repo, name="r", scopes="read")
    async with client_for(app) as c:
        got = {code: (await c.get(f"/api/decisions/{code}", headers=bearer(rt))).json()["asked_in"]
               for code in ("D-1", "D-2", "D-3")}
        off = (await c.get("/api/health", headers=bearer(rt))).json()
    assert got == {"D-1": {"kind": "telegram", "name": "Owner desk", "topic": "501"},
                   "D-2": {"kind": "telegram", "name": None}, "D-3": {"kind": "job", "name": "Nightly"}}
    assert "telegram_topic_url" not in off
    db = FakeD1()
    db.apply_migrations()
    on_app = build_app(db=db, clock=lambda: NOW, telegram_topic_url="https://t.me/c/999/")
    rt2 = await add_token(Repo(db), name="r", scopes="read")
    async with client_for(on_app) as c:
        on = (await c.get("/api/health", headers=bearer(rt2))).json()
    assert on["telegram_topic_url"] == "https://t.me/c/999"
