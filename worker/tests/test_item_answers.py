"""Answers given on an Orca item close their decisions on the board (loopboard#58).

The owner answers an Orca bot's coded questions on the item itself (`<prompt> (D-12) → <his answer>`). The Orca
connector sends each as `decision_answers`; the Worker answers the matching Hermes ask when it is still open, so
the board never asks him again what he already answered, and the decisions mirror carries it to the Hermes ledger.
"""
import json

from tests.test_auth import add_token, bearer
from tests.test_ingest import mk_epic, post
from tests.test_ingest_decisions import ask_item, decision, devents
from tests.test_ingest_own_task import orca, task_of

AT = 1_797_811_000


def ans(code, text="a) Yes", at=AT, ref=None, by="human:owner"):
    return {"code": code, "text": text, "at": at, "by": by, "ref": ref or f"answer:e1:{code}"}


async def three_sources(make_app, client_for):
    from tests.test_ingest import setup
    app, repo, kanban = await setup(make_app, client_for)  # kanban-bound token
    await mk_epic(repo)  # project DEMO
    asks = await add_token(repo, name="asks", scopes="ingest", source="hermes-asks")
    o = await add_token(repo, name="orca", scopes="ingest", source="orca")
    return app, repo, asks, o, kanban


async def test_an_answer_on_the_item_answers_its_open_ask(make_app, client_for):
    app, repo, asks, o, _ = await three_sources(make_app, client_for)
    await post(client_for, app, asks, [ask_item("D-11", dec={"options": ["a) Yes", "b) No"]}),
                                       ask_item("D-12", dec={})], source="hermes-asks")
    r = await post(client_for, app, o, [orca(decision_answers=[
        ans("D-11", "a) Yes"), ans("D-12", "neither, remind me in a week through Orca")])], source="orca")
    assert r.status_code == 200, r.text
    assert r.json()["decisions_answered_on_item"] == 2
    d11, d12 = await decision(repo, "D-11"), await decision(repo, "D-12")
    assert (d11["status"], d11["answer"], d11["answered_by"], d11["answered_via"], d11["answered_at"]) == (
        "answered", "a) Yes", "human:owner", None, AT)
    assert (d12["status"], d12["answer"]) == ("answered", "neither, remind me in a week through Orca")
    evs = await devents(repo, "decision.answered")
    assert [(e["via"], json.loads(e["payload"])) for e in evs][1] == ("orca", {
        "from": "open", "status": "answered", "answer": "neither, remind me in a week through Orca",
        "answered_by": "human:owner", "item": "orca:helper#1", "ref": "answer:e1:D-12"})
    # the ask's own task closed with it, and nothing was queued for the asker
    for code in ("D-11", "D-12"):
        assert (await task_of(repo, f"ask-{code}"))["status"] == "done"
    assert (await repo.first("select count(*) n from runner_messages"))["n"] == 0


async def test_board_reads_show_it_answered_and_the_mirror_carries_it(make_app, client_for):
    app, repo, asks, o, _ = await three_sources(make_app, client_for)
    await post(client_for, app, asks, [ask_item("D-11", dec={"asked_in": {
        "kind": "orca_worker", "name": "Build card 1", "ref": "ctx_1a2b3c"}})], source="hermes-asks")
    await post(client_for, app, o, [orca(decision_answers=[ans("D-11", "keep the old page")])], source="orca")
    rt = await add_token(repo, name="r", scopes="read")
    async with client_for(app) as c:
        mirror = (await c.get("/api/decisions?since=0", headers=bearer(rt))).json()["decisions"]
        needs = (await c.get("/api/needs-you", headers=bearer(rt))).json()
    (row,) = [m for m in mirror if m["reply_code"] == "D-11"]
    assert (row["status"], row["answer"], row["answered_via"]) == ("answered", "keep the old page", None)
    assert (row["asked_kind"], row["asked_name"], row["asked_ref"]) == ("orca_worker", "Build card 1", "ctx_1a2b3c")
    rows = needs["rows"] if isinstance(needs, dict) else needs
    assert not [r for r in rows if r.get("reply_code") == "D-11"]


async def test_resend_and_later_answers_change_nothing(make_app, client_for):
    app, repo, asks, o, _ = await three_sources(make_app, client_for)
    await post(client_for, app, asks, [ask_item("D-11", dec={})], source="hermes-asks")
    first = [ans("D-11", "b) No", at=AT), ans("D-11", "a) Yes after all", at=AT + 60, ref="answer:e2")]
    r1 = await post(client_for, app, o, [orca(decision_answers=list(reversed(first)))], source="orca")
    r2 = await post(client_for, app, o, [orca(decision_answers=first)], source="orca")
    assert (r1.json()["decisions_answered_on_item"], r2.json()["decisions_answered_on_item"]) == (1, 0)
    d = await decision(repo, "D-11")
    assert (d["answer"], d["answered_at"]) == ("b) No", AT)  # his first answer wins
    assert len(await devents(repo, "decision.answered")) == 1


async def test_a_board_answer_stands_and_other_sources_or_codes_are_left(make_app, client_for):
    app, repo, asks, o, kanban = await three_sources(make_app, client_for)
    await post(client_for, app, asks, [ask_item("D-11", dec={"status": "answered", "answer": "on the board",
                                                             "answered_by": "human:owner",
                                                             "answered_via": "loopboard", "answered_at": AT - 5})],
               source="hermes-asks")
    await post(client_for, app, kanban, [ask_item("D-13", dec={})])  # a card's own decision, not a Hermes ask
    r = await post(client_for, app, o, [orca(decision_answers=[
        ans("D-11", "on the item"), ans("D-13"), ans("D-99")])], source="orca")
    assert r.status_code == 200, r.text
    assert r.json()["decisions_answered_on_item"] == 0
    assert (await decision(repo, "D-11"))["answer"] == "on the board"
    assert (await decision(repo, "D-13"))["status"] == "open"
    # only the orca source answers this way
    r = await post(client_for, app, asks, [ask_item("D-14", dec={}, decision_answers=[ans("D-14")])],
                   source="hermes-asks")
    assert r.status_code == 200, r.text
    assert (await decision(repo, "D-14"))["status"] == "open"


async def test_long_words_are_cut_to_the_boards_limit(make_app, client_for):
    app, repo, asks, o, _ = await three_sources(make_app, client_for)
    await post(client_for, app, asks, [ask_item("D-11", dec={})], source="hermes-asks")
    await post(client_for, app, o, [orca(decision_answers=[ans("D-11", "word " * 200)])], source="orca")
    answer = (await decision(repo, "D-11"))["answer"]
    assert len(answer) == 300 and answer.endswith("…")


async def test_the_answer_and_the_link_ride_in_one_read(make_app, client_for):
    """An item that names its question's codes and carries his answers costs no more D1 calls than one that only
    names them: the answers ride in the same select and the same batch."""
    from tests.test_ingest import CountingD1

    counts = []
    for answers in (None, [ans("D-11")]):
        app, repo, asks, o, _ = await three_sources(make_app, client_for)
        await post(client_for, app, asks, [ask_item("D-11", dec={}), ask_item("D-12", dec={})], source="hermes-asks")
        counter = CountingD1(repo.db)
        r = await post(client_for, app, o, [orca(decision_codes=["D-11", "D-12"], decision_answers=answers)],
                       source="orca")
        assert r.json()["decisions_linked"] == 2
        assert r.json()["decisions_answered_on_item"] == (1 if answers else 0)
        counts.append(counter.calls)
    assert counts[1] <= counts[0], counts
    task = await task_of(repo, "helper#1")
    assert (await decision(repo, "D-11"))["task_id"] == task["id"]
    assert (await decision(repo, "D-11"))["status"] == "answered"
