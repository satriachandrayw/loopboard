import json

from tests.test_auth import add_token
from tests.test_ingest import CountingD1, NOW, T1, T2, item, mk_epic, post, setup
from tests.test_reads import mk_item, mk_task

PAST = 1_700_000_000


def ask_item(code="c-1", question="Ship it?", dec=None, **over):
    d = dict(external_id=f"ask-{code}", title="ask", status_category="todo", project_key="DEMO",
             question=question, answer_how="Reply yes.", reply_code=code)
    if dec is not None:
        d["decision"] = dec
    d.update(over)
    return item(**d)


async def seed_project(repo):
    await mk_epic(repo)  # DEMO and DEMO-E1
    return await mk_task(repo, epic_id=(await repo.first("select id from epics"))["id"])  # DEMO-1


async def decision(repo, code="c-1"):
    return await repo.first("select * from decisions where reply_code = ?", (code,))


async def devents(repo, kind=None):
    rows = await repo.query("select * from decision_events order by id")
    return [r for r in rows if kind is None or r["kind"] == kind]


async def test_created_with_task_argument(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    tid = await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(dec={"task": "DEMO-1", "options": ["yes", "no"]})])
    assert r.status_code == 200
    body = r.json()
    assert (body["decisions_created"], body["decisions_updated"], body["unknown_decision_task"],
            body["decision_rejected"], body["decision_fields_dropped"]) == (1, 0, 0, 0, 0)
    d = await decision(repo)
    assert (d["task_id"], d["link_how"], d["status"], d["target"]) == (tid, "task", "open", "thread")
    assert (d["question"], d["answer_how"], json.loads(d["options"])) == ("Ship it?", "Reply yes.", ["yes", "no"])
    assert (d["source"], d["external_id"], d["seq"]) == ("kanban", "ask-c-1", 1)
    (e,) = await devents(repo)
    assert (e["kind"], e["actor"], e["via"]) == ("decision.created", "bot", "ingest")


async def test_epic_key_as_task_argument_links_the_epic(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await post(client_for, app, t, [ask_item(dec={"task": "DEMO-E1"})])
    d = await decision(repo)
    assert (d["task_id"], d["epic_id"], d["link_how"]) == (None, 1, "task")


async def test_key_in_text_links_by_text(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    tid = await seed_project(repo)
    await post(client_for, app, t, [ask_item(question="Is DEMO-1 ready?", dec={})])
    d = await decision(repo)
    assert (d["task_id"], d["link_how"]) == (tid, "text")


async def test_unknown_task_argument_is_unlinked_and_counted(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(dec={"task": "DEMO-99"})])
    assert r.json()["unknown_decision_task"] == 1
    d = await decision(repo)
    assert (d["task_id"], d["link_how"], d["project_id"]) == (None, "project", 1)
    r = await post(client_for, app, t, [ask_item("c-2", dec={"task": "bad key"})])  # outside the key pattern
    assert r.status_code == 200 and r.json()["unknown_decision_task"] == 1


async def test_two_keys_in_text_are_no_match(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await mk_task(repo, epic_id=1)  # DEMO-2
    await post(client_for, app, t, [ask_item(question="DEMO-1 or DEMO-2?", dec={})])
    d = await decision(repo)
    assert (d["task_id"], d["link_how"]) == (None, "project")  # a project is always known on an ask item


async def test_link_by_card_id_pr_and_tracker_key(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    pid = (await repo.first("select id from projects"))["id"]
    ids = {}
    ids["card"] = await mk_item(repo, "t_0123abcd", epic_id=1, project_id=pid, title="card")
    ids["pr"] = await mk_item(repo, "owner/repo#12", epic_id=1, project_id=pid, source="github", title="pr")
    ids["trk"] = await mk_item(repo, "x-1", epic_id=1, project_id=pid, source="paperclip", title="Fix ABC-123 now")
    tasks = {k: (await repo.first("select task_id from items where id = ?", (v,)))["task_id"] for k, v in ids.items()}
    await post(client_for, app, t, [
        ask_item("c-card", question="Merge t_0123abcd?", dec={}),
        ask_item("c-pr", question="Merge PR #12?", dec={}),
        ask_item("c-trk", question="What about ABC-123?", dec={}),
        ask_item("c-none", question="What about PR #99 and t_ffffffff?", dec={}),
    ])
    got = {c: await decision(repo, c) for c in ("c-card", "c-pr", "c-trk", "c-none")}
    assert (got["c-card"]["task_id"], got["c-card"]["link_how"]) == (tasks["card"], "card_id")
    assert (got["c-pr"]["task_id"], got["c-pr"]["link_how"]) == (tasks["pr"], "pr")
    assert (got["c-trk"]["task_id"], got["c-trk"]["link_how"]) == (tasks["trk"], "tracker_key")
    assert (got["c-none"]["task_id"], got["c-none"]["link_how"]) == (None, "project")
    # The linked task's single open kanban or GitHub link is the default target.
    assert got["c-card"]["target"] == "kanban:t_0123abcd" and got["c-pr"]["target"] == "github:owner/repo#12"
    assert got["c-trk"]["target"] == "thread"


async def test_identical_replay_writes_no_events(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    payload = [ask_item(dec={"task": "DEMO-1", "options": ["yes", "no"], "status": "answered", "answer": "yes",
                             "answered_by": "human:owner", "answered_via": "telegram", "answered_at": PAST})]
    await post(client_for, app, t, payload)
    before = (await devents(repo), await decision(repo))
    r = await post(client_for, app, t, payload)
    body = r.json()
    assert (body["decisions_created"], body["decisions_updated"], body["decision_rejected"]) == (0, 0, 0)
    assert (await devents(repo), await decision(repo)) == before


async def test_open_to_answered_then_follow_up_leaves_the_answer(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await post(client_for, app, t, [ask_item(dec={"options": ["yes", "no"]})])
    r = await post(client_for, app, t, [ask_item(dec={"options": ["yes", "no"], "status": "answered", "pick": "yes",
                                                    "answer": "yes", "answered_by": "human:owner",
                                                    "answered_via": "loopboard", "answered_at": PAST})])
    assert r.json()["decisions_updated"] == 1
    d = await decision(repo)
    assert (d["status"], d["answer"], d["pick"], d["answered_by"], d["answered_via"], d["answered_at"]) == (
        "answered", "yes", "yes", "human:owner", "loopboard", PAST)
    assert d["status_at"] == PAST
    kinds = [e["kind"] for e in await devents(repo)]
    assert kinds == ["decision.created", "decision.answered"]

    again = [ask_item(dec={"status": "answered", "answer": "actually no", "answered_by": "human:owner"})]
    r = await post(client_for, app, t, again)
    assert r.json()["decisions_updated"] == 0
    assert (await decision(repo))["answer"] == "yes"
    assert [e["kind"] for e in await devents(repo)][-1] == "decision.follow_up"
    await post(client_for, app, t, again)  # replay: no second follow-up
    assert len(await devents(repo, "decision.follow_up")) == 1


async def test_answered_to_done_needs_evidence(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await post(client_for, app, t, [ask_item(dec={"status": "answered", "answer": "yes"})])
    r = await post(client_for, app, t, [ask_item(dec={"status": "done"})])
    assert r.json()["decision_rejected"] == 1 and (await decision(repo))["status"] == "answered"
    r = await post(client_for, app, t, [ask_item(dec={"status": "done", "outcome_evidence": "PR merged"})])
    assert r.json()["decisions_updated"] == 1
    d = await decision(repo)
    assert (d["status"], d["outcome_evidence"]) == ("done", "PR merged")


async def test_moot_after_answered_is_rejected(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await post(client_for, app, t, [ask_item(dec={"status": "answered", "answer": "yes"})])
    moot = [ask_item(dec={"status": "moot"})]
    r = await post(client_for, app, t, moot)
    assert (r.json()["decision_rejected"], r.json()["decisions_updated"]) == (1, 0)
    assert (await decision(repo))["status"] == "answered"
    (rej,) = await devents(repo, "decision.rejected")
    assert json.loads(rej["payload"])["status"] == "moot"
    await post(client_for, app, t, moot)
    assert len(await devents(repo, "decision.rejected")) == 1  # the same refusal is stored once


async def test_terminal_row_is_never_edited(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await post(client_for, app, t, [ask_item(dec={"status": "moot"})])
    r = await post(client_for, app, t, [ask_item(dec={"status": "answered", "answer": "late"})])
    assert r.json()["decision_rejected"] == 1
    d = await decision(repo)
    assert (d["status"], d["answer"]) == ("moot", None)


async def test_open_row_takes_changes_from_a_later_open_payload(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await post(client_for, app, t, [ask_item(dec={})])
    seq = (await decision(repo))["seq"]
    r = await post(client_for, app, t, [ask_item(dec={"options": ["a", "b"], "target": "kanban:t_0123abcd"})])
    assert r.json()["decisions_updated"] == 1
    d = await decision(repo)
    assert (json.loads(d["options"]), d["target"]) == (["a", "b"], "kanban:t_0123abcd") and d["seq"] > seq
    assert (await devents(repo))[-1]["kind"] == "decision.updated"


async def test_decision_applies_when_the_item_is_older_than_stored(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await post(client_for, app, t, [ask_item(dec={}, last_activity_at=T2)])
    r = await post(client_for, app, t, [ask_item(dec={"status": "answered", "answer": "yes"}, last_activity_at=T1)])
    assert r.json()["skipped_older"] == 1 and r.json()["decisions_updated"] == 1
    assert (await decision(repo))["status"] == "answered"


async def test_other_sources_token_is_refused(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(dec={})], source="github")
    assert r.status_code == 403
    assert (await repo.first("select count(*) as n from decisions"))["n"] == 0


async def test_reply_code_of_another_source_is_rejected(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await post(client_for, app, t, [ask_item(dec={})])
    other = await add_token(repo, name="gh", scopes="ingest", source="github")
    r = await post(client_for, app, other, [ask_item(dec={"status": "moot"})], source="github")
    assert r.json()["decision_rejected"] == 1 and (await decision(repo))["status"] == "open"


async def test_payload_without_decision_leaves_counters_at_zero(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(), item(external_id="plain")])
    body = r.json()
    assert (body["created"], body["ask_tasks"]) == (2, 1)
    assert all(body[k] == 0 for k in ("decisions_created", "decisions_updated", "unknown_decision_task",
                                      "decision_rejected", "decision_fields_dropped"))
    assert (await repo.first("select count(*) as n from decisions"))["n"] == 0


async def test_history_row_keeps_its_times_and_makes_no_task(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(status_category="done", waiting_on=None, dec={
        "status": "done", "answer": "yes", "answered_by": "human:owner", "answered_via": "telegram",
        "answered_at": PAST, "outcome_evidence": "shipped"})])
    assert r.status_code == 200 and r.json()["ask_tasks"] == 0
    d = await decision(repo)
    assert (d["status"], d["answered_at"], d["created_at"], d["status_at"]) == ("done", PAST, PAST, PAST)
    assert d["updated_at"] == NOW
    assert (await repo.first("select count(*) as n from tasks where question is not null"))["n"] == 0
    assert (await repo.first("select filing from items where external_id = 'ask-c-1'"))["filing"] == "ignored"


async def test_open_ask_still_gets_its_needs_you_task(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(dec={})])
    assert r.json()["ask_tasks"] == 1


async def test_lenient_content_counts_what_it_drops(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(dec={
        "options": [" a ", "", "x" * 100, "b", "c", "d", "e", "f"], "pick": "zz9", "target": "nope",
        "answer": "y" * 400, "answered_by": "robot", "status": "answered"})])
    assert r.status_code == 200 and r.json()["decision_fields_dropped"] == 7
    d = await decision(repo)
    assert json.loads(d["options"]) == ["a", "x" * 80, "b", "c", "d", "e"]
    assert (d["pick"], d["target"], d["answered_by"], len(d["answer"])) == (None, "thread", None, 300)


async def test_pick_may_be_an_option_letter(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(dec={"options": ["yes", "no"], "pick": "a", "status": "answered"})])
    assert r.json()["decision_fields_dropped"] == 0 and (await decision(repo))["pick"] == "a"


async def test_vocabulary_is_strict_and_the_decision_needs_a_question(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    for bad in ({"status": "picked_up"}, {"status": "weird"}, {"answered_via": "email"}, {"answered_at": True},
                {"answered_at": "2026-11-12T09:00:00Z"}, {"surprise": 1}):
        r = await post(client_for, app, t, [ask_item(dec=bad)])
        assert r.status_code == 422, bad
    r = await post(client_for, app, t, [item(decision={})])  # no question
    assert r.status_code == 422
    r = await post(client_for, app, t, [ask_item(dec={}, reply_code=None)])  # no reply_code
    assert r.status_code == 422
    assert (await repo.first("select count(*) as n from decisions"))["n"] == 0


async def test_duplicate_code_in_one_batch_creates_then_updates(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(dec={}), ask_item(dec={"status": "answered", "answer": "yes"})])
    assert (r.json()["decisions_created"], r.json()["decisions_updated"]) == (1, 1)
    assert (await decision(repo))["status"] == "answered"


async def test_100_decision_ingest_uses_bounded_d1_calls(client_for):
    from loopboard.app import build_app
    from loopboard.db import Repo
    from tests.fakes.d1 import FakeD1

    db = FakeD1()
    db.apply_migrations()
    repo = Repo(db)
    app = build_app(db=db, clock=lambda: NOW)
    t = await add_token(repo, name="bot", scopes="ingest", source="kanban")
    await seed_project(repo)
    counter = CountingD1(db)

    def batch(n, with_decision, suffix):
        return [ask_item(f"{suffix}-{i}", question=f"Ship DEMO-1 step {i}?",
                         dec={"options": ["yes", "no"]} if with_decision else None) for i in range(n)]

    await post(client_for, app, t, batch(100, False, "p"))
    plain = counter.calls
    counter.calls = 0
    r = await post(client_for, app, t, batch(100, True, "d"))
    assert r.status_code == 200 and r.json()["decisions_created"] == 100
    # Each question names DEMO-1, so its mirror task joins DEMO-1's epic (#44) and that one epic is recomputed:
    # three more calls (epic, tasks, items), the same for 1 decision or 100.
    assert counter.calls <= plain + 3 + 3, (counter.calls, plain)
    assert (await repo.first("select count(*) as n from tasks where reply_code is not null and epic_id = 1"))["n"] \
        == 100
    assert (await repo.first("select count(*) as n from decisions"))["n"] == 100
    assert (await repo.first("select count(*) as n from decision_events"))["n"] == 100

    counter.calls = 0
    r = await post(client_for, app, t, batch(100, True, "d"))
    assert (r.json()["decisions_created"], r.json()["decisions_updated"]) == (0, 0)
    assert counter.calls <= plain + 3, (counter.calls, plain)


async def test_closed_ask_without_project_is_unsorted_with_no_task_or_item(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(project_key=None, status_category="done", waiting_on=None, dec={
        "status": "answered", "answer": "yes", "answered_by": "human:owner", "answered_via": "loopboard",
        "answered_at": PAST})])
    assert r.status_code == 200, r.text
    assert (r.json()["decisions_created"], r.json()["created"], r.json()["ask_tasks"]) == (1, 0, 0)
    d = await decision(repo)
    assert (d["project_id"], d["task_id"], d["epic_id"], d["link_how"], d["status"]) == (
        None, None, None, "none", "answered")
    assert (await repo.first("select count(*) as n from items where external_id = 'ask-c-1'"))["n"] == 0
    assert (await repo.first("select count(*) as n from tasks where question is not null"))["n"] == 0


async def test_open_ask_without_project_is_still_refused(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    for dec in (None, {"status": "open"}):
        r = await post(client_for, app, t, [ask_item(project_key=None, dec=dec)])
        assert r.status_code == 422, dec
    assert (await repo.first("select count(*) as n from decisions"))["n"] == 0
    assert (await repo.first("select count(*) as n from items where external_id = 'ask-c-1'"))["n"] == 0


async def test_closed_ask_never_moves_a_decision_that_has_a_project(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    tid = await seed_project(repo)
    assert (await post(client_for, app, t, [ask_item(dec={"task": "DEMO-1"})])).status_code == 200
    r = await post(client_for, app, t, [ask_item(project_key=None, status_category="done", waiting_on=None, dec={
        "status": "answered", "answer": "yes", "answered_by": "human:owner", "answered_via": "loopboard",
        "answered_at": NOW})])
    assert r.status_code == 200, r.text
    d = await decision(repo)
    assert (d["task_id"], d["status"], d["project_id"] is not None) == (tid, "answered", True)


ASKED = 1_700_000_000
CLOSED = 1_700_005_000


async def test_real_times_come_from_the_payload_not_the_import(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(project_key=None, status_category="done", waiting_on=None, dec={
        "status": "dropped", "created_at": ASKED, "closed_at": CLOSED})])
    assert r.status_code == 200, r.text
    d = await decision(repo)
    assert (d["created_at"], d["status_at"]) == (ASKED, CLOSED)
    assert d["updated_at"] == NOW
    again = await post(client_for, app, t, [ask_item(project_key=None, status_category="done", waiting_on=None,
                                                    dec={"status": "dropped", "created_at": ASKED,
                                                         "closed_at": CLOSED})])
    assert again.status_code == 200
    d = await decision(repo)
    assert (d["created_at"], d["status_at"]) == (ASKED, CLOSED)


async def test_open_ask_keeps_its_asked_time_and_status_at_is_import(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(dec={"created_at": ASKED, "closed_at": CLOSED})])
    assert r.status_code == 200, r.text
    d = await decision(repo)
    assert (d["status"], d["created_at"], d["status_at"]) == ("open", ASKED, NOW)


async def test_closed_row_without_times_falls_back_to_import(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(project_key=None, status_category="done", waiting_on=None,
                                                 dec={"status": "dropped"})])
    assert r.status_code == 200, r.text
    d = await decision(repo)
    assert (d["created_at"], d["status_at"]) == (NOW, NOW)


async def test_bad_time_is_refused_strictly(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    for bad in ({"created_at": True}, {"created_at": -1}, {"closed_at": "2026-11-12T09:00:00Z"},
                {"closed_at": 1.5}):
        r = await post(client_for, app, t, [ask_item(dec=bad)])
        assert r.status_code == 422, bad
    assert (await repo.first("select count(*) as n from decisions"))["n"] == 0
