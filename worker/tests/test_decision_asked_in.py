"""Where a decision was asked (GitHub issue #33, step 2): the asks connector sends `asked_in` (an Orca chat, an
Orca worker, a Telegram topic or a job), the Worker stores it and every decision read shows it. An Orca worker's
ask links to its own item's card, and the codes an Orca item's bot asked earlier (`asked_codes`) link only an ask
born in the chat that posted them. A decision that has a card keeps it."""
import json

from tests.test_auth import add_token, bearer
from tests.test_ingest import NOW, item, mk_epic, post
from tests.test_ingest_decisions import PAST, ask_item, decision, devents
from tests.test_ingest_orca_decisions import two_sources
from tests.test_ingest_own_task import orca, task_of

CHAT = "0000aaaa-0000-4000-8000-00000000c001"
OTHER_CHAT = "0000aaaa-0000-4000-8000-00000000c002"
CLOSED = dict(project_key=None, status_category="done", waiting_on=None)


def answered(**dec):
    return {"status": "answered", "answer": "yes", "answered_by": "human:owner", "answered_via": "telegram",
            "answered_at": PAST, **dec}


def worker(ext, **over):
    d = dict(external_id=ext, project_key="DEMO", status_category="in_progress", waiting_on="agent:helper")
    d.update(over)
    return item(**d)


async def asked(repo, code):
    return await repo.first("select asked_kind, asked_name, asked_ref from decisions where reply_code = ?", (code,))


# --- stored and shown -----------------------------------------------------------------------------------------

async def test_asked_in_is_stored_and_every_read_shows_it(make_app, client_for):
    app, repo, asks, _ = await two_sources(make_app, client_for)
    await post(client_for, app, asks, [
        ask_item("D-1", dec={"asked_in": {"kind": "orca_chat", "name": "Loopboard", "ref": CHAT}}),
        ask_item("D-2", dec={"asked_in": {"kind": "telegram", "name": "Machine", "ref": "1747"}}),
        ask_item("D-3", dec={"asked_in": {"kind": "job", "name": "Nightly drift check", "ref": "j0b1"}}),
        ask_item("D-4", dec={}),
    ])
    assert dict(await asked(repo, "D-1")) == {"asked_kind": "orca_chat", "asked_name": "Loopboard", "asked_ref": CHAT}
    assert dict(await asked(repo, "D-4")) == {"asked_kind": None, "asked_name": None, "asked_ref": None}
    rt = await add_token(repo, name="r", scopes="read")
    async with client_for(app) as c:
        got = {code: (await c.get(f"/api/decisions/{code}", headers=bearer(rt))).json()
               for code in ("D-1", "D-2", "D-3", "D-4")}
        unsorted = (await c.get("/api/decisions?unsorted=1", headers=bearer(rt))).json()
    assert got["D-1"]["asked_in"] == {"kind": "orca_chat", "name": "Loopboard"}
    assert got["D-2"]["asked_in"] == {"kind": "telegram", "name": "Machine", "topic": "1747"}  # its link (LOOPBOARD-181)
    assert got["D-3"]["asked_in"] == {"kind": "job", "name": "Nightly drift check"}
    assert got["D-4"]["asked_in"] is None
    assert unsorted["decisions"] == []


async def test_unknown_kind_is_dropped_and_long_values_are_cut(make_app, client_for):
    app, repo, asks, _ = await two_sources(make_app, client_for)
    r = await post(client_for, app, asks, [
        ask_item("D-1", dec={"asked_in": {"kind": "slack", "name": "x"}}),
        ask_item("D-2", dec={"asked_in": {"kind": "telegram", "name": "n" * 150, "ref": "7"}}),
    ])
    assert r.status_code == 200, r.text
    assert r.json()["decision_fields_dropped"] == 2
    assert (await asked(repo, "D-1"))["asked_kind"] is None
    assert (await asked(repo, "D-2"))["asked_name"] == "n" * 120


async def test_asked_in_arrives_later_on_a_closed_decision_and_its_card_stays(make_app, client_for):
    app, repo, asks, _ = await two_sources(make_app, client_for)
    await post(client_for, app, asks, [ask_item("D-1", **CLOSED, dec=answered())])
    before = await decision(repo, "D-1")
    await post(client_for, app, asks, [ask_item("D-1", **CLOSED, dec=answered(
        asked_in={"kind": "orca_chat", "name": "Loopboard", "ref": CHAT}))])
    after = await decision(repo, "D-1")
    assert (after["asked_kind"], after["asked_name"]) == ("orca_chat", "Loopboard")
    assert (after["task_id"], after["project_id"], after["status"], after["answer"]) == (
        before["task_id"], before["project_id"], "answered", "yes")
    # A later send without asked_in keeps what is stored.
    await post(client_for, app, asks, [ask_item("D-1", **CLOSED, dec=answered())])
    assert (await asked(repo, "D-1"))["asked_name"] == "Loopboard"


# --- an Orca worker's ask links to its own item's card ---------------------------------------------------------

async def test_worker_ask_links_to_its_own_items_card(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    await post(client_for, app, asks, [
        ask_item("D-5", **CLOSED, dec=answered(asked_in={"kind": "orca_worker", "name": "Build it", "ref": "ctx_a1"})),
        ask_item("D-6", dec={"asked_in": {"kind": "orca_worker", "name": "Other run", "ref": "ctx_zz"}}),
    ])
    r = await post(client_for, app, o, [worker("helper#1/ctx_a1"), orca(claims=["orca:helper#1/ctx_a1"])],
                   source="orca")
    assert r.json()["decisions_linked"] == 1
    task = await task_of(repo, "helper#1")
    d = await decision(repo, "D-5")
    assert (d["task_id"], d["project_id"], d["link_how"]) == (task["id"], task["project_id"], "task")
    (e,) = await devents(repo, "decision.linked")
    assert json.loads(e["payload"])["why"] == "asked by orca:helper#1/ctx_a1"
    assert (await decision(repo, "D-6"))["task_id"] != task["id"]


async def test_worker_ask_that_has_a_card_keeps_it(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    from tests.test_reads import mk_task
    own = await mk_task(repo, epic_id=1)  # DEMO-1
    await post(client_for, app, asks, [ask_item("D-5", dec={
        "task": "DEMO-1", "asked_in": {"kind": "orca_worker", "name": "Build it", "ref": "ctx_a1"}})])
    r = await post(client_for, app, o, [worker("helper#2/ctx_a1"), orca("helper#2", claims=["orca:helper#2/ctx_a1"])],
                   source="orca")
    assert r.json()["decisions_linked"] == 0
    assert (await decision(repo, "D-5"))["task_id"] == own
    assert await devents(repo, "decision.linked") == []


# --- the item's earlier asks link only an ask born in the chat that posted them --------------------------------

async def test_asked_codes_link_only_an_ask_born_in_the_posting_chat(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    await post(client_for, app, asks, [
        ask_item("D-1", **CLOSED, dec=answered(asked_in={"kind": "orca_chat", "name": "Loopboard", "ref": CHAT})),
        ask_item("D-2", **CLOSED, dec=answered(asked_in={"kind": "orca_chat", "name": "Audit", "ref": OTHER_CHAT})),
        ask_item("D-3", **CLOSED, dec=answered(asked_in={"kind": "telegram", "name": "Machine", "ref": "1747"})),
        ask_item("D-4", **CLOSED, dec=answered()),  # no birth known
    ])
    r = await post(client_for, app, o, [orca(asked_codes=[
        {"code": c, "chat": CHAT} for c in ("D-1", "D-2", "D-3", "D-4")])], source="orca")
    assert r.json()["decisions_linked"] == 1
    task = await task_of(repo, "helper#1")
    assert (await decision(repo, "D-1"))["task_id"] == task["id"]
    for code in ("D-2", "D-3", "D-4"):
        assert (await decision(repo, code))["task_id"] is None, code
    (e,) = await devents(repo, "decision.linked")
    assert json.loads(e["payload"])["why"] == "asked on orca:helper#1"


async def test_open_question_codes_still_link_whatever_the_birth(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    await post(client_for, app, asks, [
        ask_item("D-3", **CLOSED, dec=answered(asked_in={"kind": "telegram", "name": "Machine", "ref": "1747"}))])
    r = await post(client_for, app, o, [orca(decision_codes=["D-3"])], source="orca")
    assert r.json()["decisions_linked"] == 1


async def test_asked_codes_never_move_a_decision_that_has_a_card(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    from tests.test_reads import mk_task
    own = await mk_task(repo, epic_id=1)  # DEMO-1
    await post(client_for, app, asks, [ask_item("D-1", dec={
        "task": "DEMO-1", "asked_in": {"kind": "orca_chat", "name": "Loopboard", "ref": CHAT}})])
    r = await post(client_for, app, o, [orca("helper#3", asked_codes=[{"code": "D-1", "chat": CHAT}])], source="orca")
    assert r.json()["decisions_linked"] == 0
    assert (await decision(repo, "D-1"))["task_id"] == own


async def test_asked_codes_payload_is_checked(make_app, client_for):
    app, repo, _, o = await two_sources(make_app, client_for)
    r = await post(client_for, app, o, [orca(asked_codes=[{"code": f"D-{n}", "chat": CHAT} for n in range(21)])],
                   source="orca")
    assert r.status_code == 422
    r = await post(client_for, app, o, [orca(asked_codes=[{"code": "D-1", "chat": CHAT, "x": 1}])], source="orca")
    assert r.status_code == 422


async def test_orca_ingest_with_asked_codes_and_worker_asks_keeps_the_d1_budget(client_for):
    from loopboard.app import build_app
    from loopboard.db import Repo
    from tests.fakes.d1 import FakeD1
    from tests.test_auth import add_token
    from tests.test_ingest import CountingD1

    db = FakeD1()
    db.apply_migrations()
    repo = Repo(db)
    app = build_app(db=db, clock=lambda: NOW)
    o = await add_token(repo, name="orca", scopes="ingest", source="orca")
    asks = await add_token(repo, name="asks", scopes="ingest", source="kanban")
    await mk_epic(repo)
    await post(client_for, app, asks, [
        ask_item(f"D-{n}", **CLOSED, dec=answered(asked_in=(
            {"kind": "orca_worker", "name": "w", "ref": f"ctx_{n}"} if n % 2 else
            {"kind": "orca_chat", "name": "c", "ref": CHAT}))) for n in range(50)])
    items = [worker(f"helper#{n}/ctx_{n}") for n in range(50)] + [
        orca(f"helper#{n}", claims=[f"orca:helper#{n}/ctx_{n}"], decision_codes=[f"D-{n + 100}"],
             asked_codes=[{"code": f"D-{n}", "chat": CHAT}]) for n in range(50)]
    counter = CountingD1(db)
    r = await post(client_for, app, o, items, source="orca")
    assert r.json()["decisions_linked"] == 50
    assert counter.calls <= 12, counter.calls
    counter.calls = 0
    r = await post(client_for, app, o, items, source="orca")
    assert r.json()["decisions_linked"] == 0
    assert counter.calls <= 12, counter.calls
