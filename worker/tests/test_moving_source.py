"""A source that moves to the gateway and changes all day (docs/gateway.md): its records go on under new ids and back again, and one
that names something the board gets later is filed by itself."""
import json

from loopboard import ask_tasks, record_links, record_waits
from loopboard.ingest import ingest_items
from loopboard.model import ItemIn
from loopboard.reads import load_tasks, needs_you
from tests.test_gateway import NOW, changed
from tests.test_gateway_kinds import board, decision, link, links_never_fail, ours, send, task_of  # noqa: F401
from loopboard.gateway import _iso as iso
from tests.test_reads import mk_epic

AT = "2026-02-02T02:00:00Z"
SRC = "orca"


async def old(repo, *items, source=SRC, now=NOW - 60):
    """What the old script sends, the same every few minutes."""
    await ingest_items(repo, source=source, items=[ItemIn(**{"last_activity_at": AT, "own_task": True, "project_key": "DEMO", "waiting_on": "agent:helper",
                                                            "owner": "agent:helper", "status_category": "in_progress", **i}) for i in items], actor="t", via="t", now=now)


def item(seq, rid="7", before=("helper#7", "second#7"), **more):
    return changed(seq, rid, **{"project": "DEMO", "own_task": True, "state": "in_progress", "last_activity_at": AT, "waits_on": "agent:helper", "owner": "agent:helper",
                             "addresses": [f"{SRC}:{b}" for b in before], **({"shown_as": before[0]} if before else {}), **more})


async def rows(repo, sql="select external_id, task_id, record_kind, filing, status_category from items order by id"):
    return await repo.query(sql)


async def cron(repo, now=NOW):
    await record_waits.retry(repo, now=now)
    await record_links.settle(repo, actor="cron", via="cron", now=now)


# --- its ids (point 2) ---

async def test_a_record_with_an_id_that_stays_is_the_one_the_board_has_and_back(board):  # noqa: F811
    """The source now names it `7`; people go on seeing `helper#7`, on the same row, with all it had."""
    line = {"ref": "e1", "at": AT, "by": "Helper", "kind": "comment", "text": "First."}

    async def before(now):
        await old(board, {"external_id": "helper#7/ctx_a", "title": "Build", "own_task": None, "former_ids": ["second#7/ctx_a"]},
                  {"external_id": "helper#7", "title": "Ship", "progress": [line], "claims": ["orca:helper#7/ctx_a"], "former_ids": ["second#7"]}, now=now)

    async def after(n):
        await send(board,
            item(n, "7/ctx_a", ("helper#7/ctx_a", "second#7/ctx_a"), kind="run", title="Build", own_task=False),
            item(n + 1, title="Ship", links=[link("worked_by", "orca:helper#7/ctx_a")], progress=[{"id": "e1", **{k: line[k] for k in ("at", "by", "kind", "text")}}]),
            source=SRC)
    for n in range(2):  # a worker joins its item's task on the next run
        await before(NOW - 60)
    was = await rows(board)
    same = {t: await board.query(f"select * from {t} order by id") for t in ("events", "progress", "tasks")}
    for n in (1, 11):  # there and back, twice
        await after(n)
        assert [(r["external_id"], r["task_id"], r["record_kind"]) for r in await rows(board)] == [("helper#7/ctx_a", 1, "run"), ("helper#7", 1, "work")]
        assert [r["record"] for r in await board.query("select record from items order by id")] == ["7/ctx_a", "7"]
        await before(NOW + 60)
        assert await rows(board) == was
        for table in ("record_addresses", "record_links", "record_answers", "record_asks", "record_waits"):
            assert not await board.query(f"select * from {table}"), table
    assert {t: await board.query(f"select * from {t} order by id") for t in same} == same, "the move is no news, and no history is lost or doubled"


async def test_an_item_that_changes_hands_is_one_record_all_the_way(board):  # noqa: F811
    await old(board, {"external_id": "helper#7", "title": "Ship"})
    [was] = await rows(board)
    await send(board, item(1, "7", ("second#7", "helper#7"), title="Ship", owner="agent:second"), source=SRC)  # handed over as the source moves
    await send(board, item(2, "7", ("third#7", "helper#7", "second#7"), title="Ship", owner="agent:third"), source=SRC)  # and again after it
    [now] = await rows(board)
    assert (now["external_id"], now["task_id"]) == ("third#7", was["task_id"])
    await old(board, {"external_id": "second#7", "title": "Ship", "former_ids": ["helper#7", "third#7"]}, now=NOW + 60)  # handed back, the old way
    [back] = await rows(board)
    assert (back["external_id"], back["task_id"], back["record_kind"]) == ("second#7", was["task_id"], None)


async def test_a_name_belongs_to_one_record(board):  # noqa: F811
    await send(board, item(1, "7", ("helper#7",), title="Seven"), item(2, "8", ("helper#7",), title="Eight"), item(3, "9", (), title="Nine"), source=SRC)
    assert {r["external_id"]: r["title"] for r in await board.query("select external_id, title from items")} == {"helper#7": "Seven", "8": "Eight", "9": "Nine"}
    await old(board, {"external_id": "helper#5", "title": "Other source"}, source="kanban")
    await send(board, item(4, "5", ("helper#5",)), source=SRC)
    assert {(r["source"], r["external_id"]) for r in await board.query("select source, external_id from items where external_id like '%5'")} == {
        ("kanban", "helper#5"), (SRC, "helper#5")}


async def test_a_listing_closes_it_by_the_sources_own_id(board):  # noqa: F811
    await send(board, item(1, "7", ("helper#7",)), item(2, "8", ("helper#8",)), source=SRC)
    await send(board, {"id": "l", "seq": 3, "at": NOW, "type": "listing", "close": ["7"]}, source=SRC)
    assert [(r["external_id"], r["status_category"]) for r in await rows(board)] == [("helper#7", "canceled"), ("helper#8", "in_progress")]


async def test_a_question_that_names_its_number_still_finds_the_item(board):  # noqa: F811
    await send(board, item(1, "7", ("helper#7",)), item(2, "8", ("helper#8",), title="Eight"), source=SRC)
    q = {"status_category": "todo", "title": "Q", "own_task": None, "answer_how": "Reply", "owner": None, "waiting_on": "human:sam", "question": "Blue?"}
    await old(board, *({**q, "external_id": c, "reply_code": c, "decision": {"status": "open", "options": [], "context": text}}
                       for c, text in (("D-1", "Items 7 and 8."), ("D-2", "Item 8. The color."), ("D-3", "helper#8 waits for this."))), source="hermes-asks")
    eight = await task_of(board, "helper#8")
    assert [(await decision(board, c))["task_key"] for c in ("D-1", "D-2", "D-3")] == [None, eight, eight]


# --- what comes later (point 3) ---

async def test_a_task_epic_or_project_made_later_files_the_record_by_itself(board):  # noqa: F811
    for n, more in enumerate(({"task": "DEMO-1"}, {"epic": "DEMO-E1"}, {"project": "LATE"}, {"title": "Fix DEMO-1 first", "own_task": False}), 1):
        await send(board, changed(n, f"W-{n}", **{"project": "DEMO", "own_task": "project" in more, "state": "todo", **more}), source="desk")
    assert {r["filing"] for r in await rows(board)} == {"unfiled"}
    await cron(board)
    assert {r["filing"] for r in await rows(board)} == {"unfiled"}

    await mk_epic(board, key="DEMO-E1")
    await board.execute("insert into projects(key, name, created_at) values ('LATE', 'Late', 1)")
    await board.execute("insert into tasks(project_id, seq, key, summary, description, done_when, status, owner, waiting_on, reporter, last_activity_at, created_at, updated_at) "
                        "values (1, 1, 'DEMO-1', 'Made later', '', '', 'todo', 'sam', 'sam', 'sam', 1, 1, 1)")
    await cron(board)
    got = {r["external_id"]: r["key"] for r in await board.query("select i.external_id, t.key from items i left join tasks t on t.id = i.task_id")}
    assert got["W-1"] == got["W-4"] == "DEMO-1" and got["W-3"] == "LATE-1" and got["W-2"].startswith("DEMO-")
    assert (await board.query("select e.key from tasks t join epics e on e.id = t.epic_id where t.key = ?", (got["W-2"],)))[0]["key"] == "DEMO-E1"
    await cron(board)
    assert not await board.query("select * from record_waits")


async def test_a_waiting_record_is_tried_once_per_thing_that_came(board, monkeypatch):  # noqa: F811
    from loopboard import gateway
    await send(board, changed(1, "W-1", project="DEMO", task="DEMO-9", own_task=False, state="todo"), source="desk")
    tries = []
    real = gateway.use_again

    async def use(repo, *a, **k):
        tries.append(a[1]["record"]["id"])
        await real(repo, *a, **k)
    monkeypatch.setattr(gateway, "use_again", use)
    await cron(board)
    assert tries == []
    await board.execute("update record_waits set tried = 'DEMO-9'")
    await board.execute("insert into tasks(project_id, seq, key, summary, description, done_when, status, owner, waiting_on, reporter, last_activity_at, created_at, updated_at) "
                        "values (1, 9, 'DEMO-9', 'x', '', '', 'todo', 'sam', 'sam', 'sam', 1, 1, 1)")
    await cron(board)
    assert tries == [], "what was tried with the same things there is not tried again"
    await board.execute("update record_waits set tried = ''")
    await cron(board)
    assert tries == ["W-1"] and await task_of(board, "W-1") == "DEMO-9"


async def test_what_a_person_decided_and_what_came_since_win(board):  # noqa: F811
    await send(board, changed(1, "W-1", project="LATE", own_task=True, state="todo"), changed(2, "W-2", project="LATE", own_task=True, state="todo"), source="desk")
    await board.execute("update items set filing = 'ignored' where external_id = 'W-1'")
    from loopboard import gateway
    [w] = await board.query("select * from record_waits where record = 'W-2'")
    await send(board, changed(3, "W-2", project="LATE", own_task=True, state="in_progress", title="Newer"), source="desk")
    await board.execute("insert into projects(key, name, created_at) values ('LATE', 'Late', 1)")
    await gateway.use_again(board, "desk", {"id": "again", "seq": w["seq"], "at": w["at"], "type": "record.changed", "record": json.loads(w["body"])}, now=NOW)
    assert (await board.query("select title from items where external_id = 'W-2'"))[0]["title"] == "Newer"
    await cron(board)
    assert [(r["external_id"], r["filing"]) for r in await rows(board)] == [("W-1", "ignored"), ("W-2", "standalone")]


async def test_a_question_whose_project_comes_later_is_asked(board):  # noqa: F811
    from tests.test_gateway_kinds import question
    await send(board, question(1, project="LATE"), source="desk")
    assert not await needs_you_codes(board)
    await board.execute("insert into projects(key, name, created_at) values ('LATE', 'Late', 1)")
    await cron(board)
    assert await needs_you_codes(board) == ["K-1"]


async def needs_you_codes(repo):
    return [x["reply_code"] for x in await needs_you(repo, now=NOW)]


# --- an item and the request it was made for ---

ISSUE = "https://github.com/acme/app/issues/3"


async def issue(repo, now, **more):
    await old(repo, {"external_id": "acme/app#3", "title": "Uploads fail", "url": ISSUE, "status_category": "todo", "own_task": None, **more}, source="github-issues", now=now)


async def test_an_item_waits_for_its_issue_whichever_comes_first(board):  # noqa: F811
    await mk_epic(board, key="DEMO-E1")
    await send(board, item(1, links=[link("requested_by", ISSUE)]), source=SRC)
    assert await task_of(board, "helper#7") is None
    await cron(board, NOW + 600)
    assert await task_of(board, "helper#7") is None, "it waits for the issue, which knows its epic"
    await issue(board, NOW + 900, epic_key="DEMO-E1")
    await cron(board, NOW + 1000)
    assert await task_of(board, "helper#7") == await task_of(board, "acme/app#3") is not None


async def test_an_issue_that_never_comes_holds_an_item_up_for_45_minutes(board):  # noqa: F811
    await send(board, item(1, links=[link("requested_by", ISSUE)]), source=SRC)
    await cron(board, NOW + 46 * 60)
    key = await task_of(board, "helper#7")
    assert key is not None
    await issue(board, NOW + 3600)  # and one that is later still goes to the item's task
    assert await task_of(board, "acme/app#3") == key


async def test_changes_of_other_projects_stay_in_their_own(board):  # noqa: F811
    """One item may open pull requests in many repos. Each of those stays with its own project, as it always did."""
    await board.execute("insert into projects(key, name, created_at) values ('SITE', 'Site', 1)")
    here, there = (f"https://github.com/acme/{x}/pull/9" for x in ("app", "site"))
    await ours(board, "acme/app#9", url=here)
    await ours(board, "acme/site#9", url=there, project_key="SITE")
    await send(board, item(1, links=[link("delivered_by", here), link("delivered_by", there)]), source=SRC)
    await record_links.settle(board, actor="cron", via="cron", now=NOW)
    assert await task_of(board, "acme/app#9") == await task_of(board, "helper#7") is not None
    assert await task_of(board, "acme/site#9") is None


async def test_an_item_that_its_issue_led_elsewhere_keeps_the_changes_of_its_own_project(board):  # noqa: F811
    await board.execute("insert into projects(key, name, created_at) values ('SITE', 'Site', 1)")
    pull = "https://github.com/acme/app/pull/9"
    await ours(board, "acme/app#9", url=pull)
    await ours(board, "acme/app#3", source="github-issues", url=ISSUE, project_key="SITE", own_task=True)
    await send(board, item(1, links=[link("requested_by", ISSUE), link("delivered_by", pull)]), source=SRC)
    assert (await task_of(board, "helper#7")).startswith("SITE-")
    assert await task_of(board, "acme/app#9") == await task_of(board, "helper#7")


async def test_two_items_that_share_a_change_keep_a_task_each(board):  # noqa: F811
    pull = "https://github.com/acme/app/pull/9"
    await ours(board, "acme/app#9", url=pull)
    await send(board, item(1, links=[link("delivered_by", pull)]), source=SRC)
    assert await task_of(board, "acme/app#9") == await task_of(board, "helper#7")
    await send(board, item(2, "8", ("helper#8",), links=[link("delivered_by", pull)]), source=SRC)
    assert await task_of(board, "helper#8") not in (None, await task_of(board, "helper#7"))


# --- questions asked in a chat of a source that moved, while the questions still come the old way ---

def ask(code="D-4", asked=None, **more):
    return {"external_id": code, "title": "Which one?", "status_category": "todo", "waiting_on": "human:sam", "owner": None, "own_task": None, "question": "Which one?",
            "answer_how": "Reply", "reply_code": code, "decision": {"status": "open", "options": ["Blue", "Red"], "created_at": NOW - 600, **({"asked_in": asked} if asked else {}), **more}}


async def test_a_question_finds_the_item_by_its_chat_its_worker_or_its_code(board):  # noqa: F811
    await old(board, ask("D-1", {"kind": "orca_chat", "ref": "c-7"}), ask("D-2", {"kind": "orca_worker", "ref": "ctx_a"}), ask("D-3"),
              ask("D-4", {"kind": "orca_chat", "ref": "c-main"}), ask("D-5", {"kind": "orca_chat", "ref": "c-other"}), source="hermes-asks")
    await send(board,
        item(1, addresses=["orca:helper#7", "chat:c-7"], links=[link("worked_by", "run:ctx_a"), link("asks", "code:D-3"), link("asks", "code:D-4", **{"in": "chat:c-main"}),
                                                             link("asks", "code:D-5", **{"in": "chat:c-main"})]),
        item(2, "7/ctx_a", (), addresses=["run:ctx_a"], kind="run", own_task=False), source=SRC)
    key = await task_of(board, "helper#7")
    assert [(await decision(board, f"D-{n}"))["task_key"] for n in range(1, 6)] == [key, key, key, key, None]


async def test_a_question_that_came_later_still_finds_the_item_that_did_not_change(board):  # noqa: F811
    await send(board, item(1, addresses=["chat:c-7"]), source=SRC)
    await old(board, ask("D-1", {"kind": "orca_chat", "ref": "c-7"}), source="hermes-asks")
    await cron(board)
    assert (await decision(board, "D-1"))["task_key"] == await task_of(board, "helper#7")


async def test_what_a_person_undid_stays_undone(board):  # noqa: F811
    await old(board, ask("D-1", {"kind": "orca_chat", "ref": "c-7"}), source="hermes-asks")
    await board.execute("update decisions set link_how = 'manual'")
    await send(board, item(1, addresses=["chat:c-7"], links=[link("asks", "code:D-1")]), source=SRC)
    assert (await decision(board, "D-1"))["task_key"] is None


async def test_a_question_written_without_its_code_finds_its_twin_and_its_answer_counts(board):  # noqa: F811
    here = {"address": "ask:7-e5", "in": "chat:c-7", "at": iso(NOW - 590), "options": ["(a) Blue", "Red (recommended)"], "open": True}
    await send(board, item(1, asked_here=[here], state="blocked", blocked_reason="needs_input", waits_on="human:sam", next_step="Which one?"), source=SRC)
    assert json.loads((await board.query("select ask_options from items"))[0]["ask_options"]) == here["options"]
    await old(board, ask("D-1", {"kind": "orca_chat", "ref": "c-7"}), source="hermes-asks")
    await cron(board)
    assert (await decision(board, "D-1"))["task_key"] == await task_of(board, "helper#7")
    await send(board, item(2, asked_here=[{**here, "open": False}], answers=[
        {"to": "ask:7-e5", "text": "Blue it is", "at": iso(NOW - 300), "by": "human:sam", "id": "answer:e6"}]), source=SRC)
    d = await decision(board, "D-1")
    assert (d["status"], d["answer"], d["answered_by"]) == ("answered", "Blue it is", "human:sam")
    assert (await board.query("select ask_options from items where external_id = 'helper#7'"))[0]["ask_options"] is None


async def test_two_questions_that_fit_are_joined_to_none(board):  # noqa: F811
    here = {"in": "chat:c-7", "at": iso(NOW - 590), "options": ["Blue", "Red"]}
    await old(board, ask("D-1", {"kind": "orca_chat", "ref": "c-7"}), source="hermes-asks")
    await board.execute("update decisions set link_how = 'project'")
    await send(board, item(1, addresses=[], asked_here=[{**here, "address": "ask:1"}, {**here, "address": "ask:2"}]), source=SRC)
    assert (await decision(board, "D-1"))["task_key"] is None


async def test_an_item_that_asks_with_a_code_is_asked_once(board):  # noqa: F811
    """His answer stands on the question; until the agent goes on, the item itself asks nothing more."""
    await old(board, ask("D-1", {"kind": "orca_chat", "ref": "c-7"}), source="hermes-asks")
    waits = dict(state="blocked", blocked_reason="needs_input", waits_on="human:sam", next_step="Which one?")
    await send(board, item(1, links=[link("asks", "code:D-1")], **waits), item(2, "8", (), title="No code", **waits), source=SRC)
    assert sorted(x["title"] for x in await asked(board)) == ["No code", "Which one?"]
    await board.execute("update decisions set status = 'answered', answer = 'Blue'")
    await board.batch(ask_tasks.task_stmts("D-1", actor="t", via="t", now=NOW))
    assert [x["title"] for x in await asked(board)] == ["No code"]


async def asked(repo):
    return await needs_you(repo, now=NOW)


async def test_the_board_reads_whether_it_works_as_before(board):  # noqa: F811
    from loopboard.heartbeat import agent_state
    await send(board, item(1, sign_of_life={"at": iso(NOW - 3000), "note": "Build"}), source=SRC)
    [row] = await load_tasks(board)
    assert agent_state(row["items"], NOW)["state"] == "working" and agent_state(row["items"], NOW + 700)["state"] == "quiet"
