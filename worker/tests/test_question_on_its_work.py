"""An open question shows on the task it is about; a question an agent wrote on an Orca item without its code finds its twin (loopboard#108)."""
import json

import pytest

from loopboard import reads, twins
from tests.test_ingest import post
from tests.test_ingest_decisions import ask_item, decision
from tests.test_ingest_own_task import orca, task_of
from tests.test_item_answers import three_sources
from tests.test_merged_questions import ask
from tests.test_reads import NOW, mk_epic, mk_item, mk_task

CHAT = "chat-1"
CHOICES = ["a) Yes, push it (recommended)", "b) Hold"]


async def world(repo, question="Merge app#7 now?"):
    """DEMO-1 with an agent's open pull request that waits on the owner, and an open question about it with a card of its own (DEMO-3)."""
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, summary="Sizes", waiting_on="human:owner")
    await mk_item(repo, "acme/app#7", e, cat="review", task_id=t, filing="epic", source="github", waiting_on="human:owner")
    d, card, _ = await ask(repo, "D-1", about=t)
    await repo.execute("update decisions set question = ? where id = ?", (question, d))
    await repo.execute("update tasks set epic_id = ?, question = ?, waiting_on = 'human:owner' where id = ?", (e, question, card))
    return t, card, d


async def listed(repo):
    return [(r["ref"], r["reply_code"], r["card"]["key"]) for r in await reads.needs_you(repo, now=NOW)]


@pytest.mark.parametrize("question", ["Merge app#7 now?", "Merge PR 7 (sizes)? Merging deploys.", "May I merge it?", "Push and merge PR #7?"])
async def test_the_question_stands_for_the_merge_row(repo, question):
    await world(repo, question)
    assert await listed(repo) == [("DEMO-3", "D-1", "DEMO-1")]
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert out["ask"]["reply_code"] == "D-1" and [a["reply_code"] for a in out["open_asks"]] == ["D-1"]


@pytest.mark.parametrize("question", ["Merge app#8 now?", "Merge other#7?", "Push it to PR #7 (no merge)?", "Which size first?"])
async def test_another_question_leaves_the_merge_row(repo, question):
    await world(repo, question)
    assert sorted(r[1] for r in await listed(repo)) == ["D-1", "merge app#7"]


async def test_a_second_pull_request_still_asks(repo):
    t, *_ = await world(repo)
    await mk_item(repo, "acme/app#9", 1, cat="review", task_id=t, filing="epic", source="github", waiting_on="human:owner")
    assert sorted(r[1] for r in await listed(repo)) == ["D-1", "merge app#9"]


async def test_an_answered_question_brings_the_merge_row_back(repo):
    _, _, d = await world(repo)
    await repo.execute("update decisions set status = 'answered' where id = ?", (d,))
    assert [r[1] for r in await listed(repo)] == ["merge app#7"]


async def test_its_own_card_is_no_second_task(repo):
    await world(repo)
    assert (await reads.task_detail(repo, key="DEMO-3", now=NOW))["work_key"] == "DEMO-1"
    out = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    assert [t["key"] for t in out["tasks"]] == ["DEMO-1"] and out["epic"]["progress"]["total"] == 1
    lanes = (await reads.tasks_board(repo, project_key="DEMO", now=NOW))["lanes"]
    assert [t["key"] for ln in lanes for c in ln["tasks"].values() for t in c] == ["DEMO-1", "DEMO-2"]  # DEMO-2 is other work


@pytest.mark.parametrize("change", ["update decisions set task_id = null", "update tasks set status = 'done', done_confirmed_at = 1 where key = 'DEMO-1'"])
async def test_without_open_work_it_keeps_its_own_card(repo, change):
    await world(repo, "Which size first?")
    await repo.execute(change)
    if "done" in change:
        await repo.execute("delete from items where external_id = 'acme/app#7'")
    assert ("DEMO-3", "D-1", "DEMO-3") in await listed(repo)
    assert "work_key" not in await reads.task_detail(repo, key="DEMO-3", now=NOW)
    assert "DEMO-3" in [t["key"] for t in (await reads.epic_detail(repo, key="DEMO-E1", now=NOW))["tasks"]]


# --- a question without its code ---

def test_choices_are_the_same_past_letters_and_marks():
    assert twins.same_choices(CHOICES, ["b) Hold", "Yes, push it"])
    long = "Yes: push both branches and open two draft pull requests, with no merge at all today"
    assert twins.same_choices([long, "No"], [long[:70], "No"])
    assert not twins.same_choices(["Yes", "Hold"], ["Yes, both", "Hold"])
    assert not twins.same_choices([], []) and not twins.same_choices(["Yes"], ["Yes", "Hold"])


def coded(code, **over):
    return ask_item(code, dec={"options": ["Yes, push it", "Hold"], "asked_in": {"kind": "orca_chat", "name": "Main", "ref": CHAT}, **over})


async def send(make_app, client_for, *, codes=("D-11",), created=NOW, answer=None, chat=CHAT, two=False):
    app, repo, asks, o, _ = await three_sources(make_app, client_for)
    await post(client_for, app, asks, [coded(c) for c in codes], source="hermes-asks")
    await repo.execute("update decisions set created_at = ?", (created,))
    q = {"ref": "e1", "chat": chat, "at": NOW, "options": CHOICES, "open": answer is None, **({"answer": answer} if answer else {})}
    item = orca(uncoded_asks=[q, {**q, "ref": "e2"}] if two else [q], status_category="blocked", blocked_reason="needs_input",
                next_step="Push it?", waiting_on="human:owner")
    r = await post(client_for, app, o, [item], source="orca")
    assert r.status_code == 200, r.text
    return repo


async def test_the_twin_shows_on_the_items_task_with_its_choices(make_app, client_for):
    repo = await send(make_app, client_for)
    mine = await task_of(repo, "helper#1")
    assert (await decision(repo, "D-11"))["task_id"] == mine["id"]
    out = await reads.task_detail(repo, key=mine["key"], now=NOW)
    assert out["ask"]["decision"]["options"] == ["Yes, push it", "Hold"] and "choices" not in out["ask"] and len(out["open_asks"]) == 1


async def test_an_answer_on_the_item_closes_the_code(make_app, client_for):
    repo = await send(make_app, client_for, answer={"text": "b) Hold", "at": NOW + 60, "by": "human:owner", "ref": "answer:e2"})
    d = await decision(repo, "D-11")
    assert (d["status"], d["answer"], d["answered_at"]) == ("answered", "b) Hold", NOW + 60)


@pytest.mark.parametrize("over", [{"codes": ("D-11", "D-12")}, {"created": NOW - 121}, {"chat": "chat-2"}, {"two": True}])
async def test_no_single_twin_joins_nothing_and_shows_the_choices(make_app, client_for, over):
    repo = await send(make_app, client_for, **over)
    assert (await decision(repo, "D-11"))["task_id"] is None
    mine = await task_of(repo, "helper#1")
    a = (await reads.task_detail(repo, key=mine["key"], now=NOW))["ask"]
    assert a["choices"] == CHOICES and a["answer_how"] == "Answer it in Orca, item helper#1."
    assert json.loads((await repo.first("select ask_options from items where external_id = 'helper#1'"))["ask_options"]) == CHOICES
