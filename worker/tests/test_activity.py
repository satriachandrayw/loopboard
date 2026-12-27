"""A task's Activity says what changed (issue #12): events record the old and the new value, the task page's
activity rows carry the linked item's title and source and the runner message's text, and no secret or token
text reaches an activity row."""
import json

from loopboard import reads
from loopboard.redact import REDACTED, redact
from tests.test_auth import add_token, bearer
from tests.test_reads import NOW, mk_epic, mk_item, mk_task
from tests.test_reads_decisions import mk_decision
from tests.test_task_writes import mk_task as api_task
from tests.test_task_writes import world
from tests.test_writes import req
from tests.screen import as_before


async def last_payload(repo, kind="task.updated", stype="task"):
    ev = await repo.first("select payload from events where kind = ? and subject_type = ? order by id desc",
                          (kind, stype))
    return json.loads(ev["payload"])


# --- writes record the old value next to the new one -----------------------------------------------------------

async def test_patch_records_each_field_from_and_to(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    await api_task(client_for, app, h)
    r = await req(client_for, app, h, "PATCH", "/api/tasks/DEMO-1",
                  {"waiting_on": "agent:hermes", "priority": "high", "summary": "Ship it"})
    assert r.status_code == 200, r.text
    # summary is unchanged, so it is not in the event
    assert await last_payload(repo) == {"waiting_on": {"from": "agent:coder", "to": "agent:hermes"},
                                        "priority": {"from": "medium", "to": "high"}}


async def test_patch_records_refs_and_labels_from_and_to(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    await api_task(client_for, app, h, labels=["ui"])
    await api_task(client_for, app, h)
    await req(client_for, app, h, "PATCH", "/api/tasks/DEMO-1", {"refs": ["DEMO-2"], "labels": ["api", "ui"]})
    assert await last_payload(repo) == {"refs": {"from": [], "to": ["DEMO-2"]},
                                        "labels": {"from": ["ui"], "to": ["api", "ui"]}}


async def test_moving_a_task_records_the_old_and_new_epic(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    await req(client_for, app, h, "POST", "/api/projects/DEMO/epics",
              {"title": "Second", "goal": "g", "stage": "build", "owner": "o", "waiting_on": "agent:coder"})
    await api_task(client_for, app, h, epic_key="DEMO-E1")
    await req(client_for, app, h, "PATCH", "/api/tasks/DEMO-1", {"epic_key": "DEMO-E2", "priority": "low"})
    assert await last_payload(repo) == {"priority": {"from": "medium", "to": "low"},
                                        "epic_key": {"from": "DEMO-E1", "to": "DEMO-E2"}}
    await req(client_for, app, h, "PATCH", "/api/tasks/DEMO-1", {"epic_key": None})
    assert await last_payload(repo) == {"epic_key": {"from": "DEMO-E2", "to": None}}


async def test_merge_records_the_survivors_refs_from_and_to(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    await api_task(client_for, app, h)
    await api_task(client_for, app, h)
    await req(client_for, app, h, "POST", "/api/tasks/DEMO-1/merge", {"into": "DEMO-2"})
    assert await last_payload(repo) == {"refs": {"from": [], "to": ["DEMO-1"]}, "merged_from": "DEMO-1"}


async def test_item_update_records_each_field_from_and_to(make_app, client_for):
    from tests.test_ingest import T2, item, post, setup

    app, repo, t = await setup(make_app, client_for)
    await post(client_for, app, t, [item()])
    await post(client_for, app, t, [item(title="New", last_activity_at=T2)])
    p = await last_payload(repo, "item.updated", "item")
    assert p["title"] == {"from": "A", "to": "New"}


async def test_source_text_update_records_the_old_text(make_app, client_for):
    from tests.test_ingest_source_text import BODY, T3, app_for, issue, post

    app, repo, t = await app_for(make_app, client_for)
    await post(client_for, app, t, [issue()], source="github-issues")
    body = BODY.replace("Cards get the source text.", "Cards show their text.")
    await post(client_for, app, t, [issue(body=body, last_activity_at=T3)], source="github-issues")
    p = await last_payload(repo)
    assert p["goal"] == {"from": "Cards get the source text.", "to": "Cards show their text."}
    assert p["from_source"] == "github-issues:o/r#8"


async def test_auto_filing_records_the_epic_from_none(repo):
    from loopboard import autofile
    from tests.test_autofile import seed

    await seed(repo)
    await autofile.run(repo, now=NOW, mode="auto")
    p = await last_payload(repo)
    assert p["epic_key"] == {"from": None, "to": "DEMO-E1"} and p["auto"] is True


async def test_a_task_kept_out_of_a_moved_epic_records_its_old_epic(repo):
    from loopboard import moves
    from tests.test_moves import SPEC
    from tests.test_moves import seed as move_seed

    await move_seed(repo)
    plan = await moves.plan(repo, **SPEC)
    await moves.apply(repo, plan, actor="hermes", now=NOW + 60)
    ev = await repo.first("select e.payload from events e join tasks t on t.id = e.subject_id "
                          "where e.kind = 'task.updated' and t.key = 'LAW-2' order by e.id desc")
    assert json.loads(ev["payload"])["epic_key"] == {"from": "LAW-E2", "to": None}


# --- the task page's activity rows carry what a person needs to read them ---------------------------------------

async def test_item_rows_carry_the_items_title_source_and_url(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    i = await mk_item(repo, "o/r#5", epic_id=e, source="github", task_id=t, title="fix: retry uploads")
    await repo.execute("update items set url = 'https://github.com/o/r/pull/5' where id = ?", (i,))
    await repo.execute("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
                       "values (?, 'hermes', 'api', 'item', ?, 'item.linked', '{\"task_key\": \"DEMO-1\"}')", (NOW, i))
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    (row,) = [r for r in out["activity"] if r["type"] == "event"]
    assert as_before(row["item"]) == {"source": "github", "title": "fix: retry uploads", "url": "https://github.com/o/r/pull/5",
                           "external_id": "o/r#5"}


async def test_message_rows_carry_the_messages_kind_and_text(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    mid = await repo.execute(
        "insert into runner_messages(runner, kind, task_id, target, text, created_by, created_at) "
        "values ('hermes', 'send_back', ?, 'kanban:t_1', 'Tests miss the empty case.', 'owner', ?)", (t, NOW))
    await repo.execute("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
                       "values (?, 'owner@example.com', 'api', 'task', ?, 'task.message_queued', ?)",
                       (NOW, t, json.dumps({"kind": "send_back", "message": mid, "runner": "hermes"})))
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    (row,) = [r for r in out["activity"] if r["type"] == "event"]
    assert row["message"] == {"kind": "send_back", "text": "Tests miss the empty case."}


# --- no secret or token text reaches an activity row ------------------------------------------------------------

SECRETS = [
    "lb_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0U1v",
    "ghp_" + "a" * 36,
    "github_pat_" + "11ABCDEFG0" + "x" * 50,
    "sk-ant-" + "api03-" + "Z" * 40,
    "sk-" + "proj-" + "q" * 40,
    "AKIA" + "ABCDEFGHIJKLMNOP",
    "xoxb-" + "1234567890-" + "abcdefghij",
    "eyJhbGciOiJSUzI1NiJ9" + "." + "eyJzdWIiOiJvd25lciJ9" + "." + "c2lnbmF0dXJlc2lnbmF0dXJl",
]


def test_redact_hides_each_known_token_shape():
    for s in SECRETS:
        out = redact(f"here: {s} done")
        assert s not in out and REDACTED in out and out.startswith("here: ") and out.endswith(" done"), (s, out)


def test_redact_hides_values_after_a_secret_name_and_bearer():
    assert redact("Authorization: Bearer abc.def-123_xyz") == f"Authorization: Bearer {REDACTED}"
    assert redact("password=hunter2 and api_key: k-123") == f"password={REDACTED} and api_key: {REDACTED}"
    assert redact('{"token": "s3cr3t-value"}') == f'{{"token": "{REDACTED}"}}'
    pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----"
    assert redact(f"key {pem} end") == f"key {REDACTED} end"


def test_redact_keeps_ordinary_text_shas_and_urls():
    for s in ("Status: todo -> in progress", "commit 7627048ab1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6",
              "https://github.com/o/r/pull/12", "the token count went up", "Tests miss the empty case."):
        assert redact(s) == s


def test_redact_walks_nested_values_without_changing_the_input():
    src = {"a": ["x ghp_" + "b" * 36], "n": 3, "none": None, "d": {"t": "ok"}}
    out = redact(src)
    assert out == {"a": [f"x {REDACTED}"], "n": 3, "none": None, "d": {"t": "ok"}}
    assert src["a"][0].startswith("x ghp_")


async def test_no_secret_reaches_a_task_activity_row(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    await api_task(client_for, app, h)
    task = await repo.first("select id from tasks where key = 'DEMO-1'")
    # a person pastes a token into the description; a runner message and a decision answer carry more
    await req(client_for, app, h, "PATCH", "/api/tasks/DEMO-1",
              {"description": f"Use {SECRETS[0]} to log in, then {SECRETS[1]}."})
    mid = await repo.execute(
        "insert into runner_messages(runner, kind, task_id, target, text, created_by, created_at, reply) "
        "values ('hermes', 'send_back', ?, 'kanban:t_1', ?, 'owner', ?, ?)",
        (task["id"], f"Rotate {SECRETS[3]} first", NOW, f"done, new one is {SECRETS[4]}"))
    await repo.execute("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
                       "values (?, 'hermes', 'api', 'task', ?, 'task.message_queued', ?)",
                       (NOW, task["id"], json.dumps({"kind": "send_back", "message": mid, "runner": "hermes"})))
    await repo.execute("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
                       "values (?, 'hermes', 'api', 'task', ?, 'task.message_acted', ?)",
                       (NOW, task["id"], json.dumps({"message": mid, "evidence": f"used {SECRETS[5]}",
                                                     "reply": f"Bearer {SECRETS[7]}"})))
    await mk_decision(repo, "D-9", task_id=task["id"], status="answered", answer=f"yes, token={SECRETS[6]}",
                      question=f"Is {SECRETS[2]} still valid?", at=NOW)
    r = await req(client_for, app, bearer(await add_token(repo, name="reader", scopes="read")), "GET",
                  "/api/tasks/DEMO-1?activity_limit=50")
    assert r.status_code == 200, r.text
    rows = json.dumps(r.json()["activity"])
    for s in SECRETS:
        assert s not in rows, s
    assert REDACTED in rows


# --- runner progress lines in the task's activity; sync changes fold (docs/design-task-page-f.md, Part A) -------

async def ev(repo, at, stype, sid, kind, payload):
    await repo.execute("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
                       "values (?, 'sync', 'ingest', ?, ?, ?, ?)", (at, stype, sid, kind, json.dumps(payload)))


async def mk_line(repo, item_id, ref, at, text, kind="comment", by="bot"):
    await repo.execute("insert into progress(item_id, ref, at, by, kind, text, created_at) values (?,?,?,?,?,?,?)",
                       (item_id, ref, at, by, kind, text, NOW))


async def progress_world(repo):
    """One task with an Orca item, a Kanban card and a PR, two runner lines, and a mix of sync and real changes."""
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    orca = await mk_item(repo, "12", epic_id=e, source="orca", task_id=t, title="Content plan")
    card = await mk_item(repo, "t_1", epic_id=e, source="kanban", task_id=t, title="Write the post")
    pr = await mk_item(repo, "o/r#5", epic_id=e, source="github", task_id=t, title="feat: post")
    await mk_line(repo, orca, "e10", NOW - 50, "Reel scheduled for Thursday.")
    await mk_line(repo, card, "event:7", NOW - 20, "Post drafted and ready for review.", kind="result", by="coder")
    # hidden by default: waiting_on-only task change, runner status changes
    await ev(repo, NOW - 60, "task", t, "task.updated", {"waiting_on": {"from": "agent:a", "to": "human:owner"}})
    await ev(repo, NOW - 40, "item", orca, "item.updated", {"status_category": {"from": "todo", "to": "in_progress"},
                                                          "waiting_on": {"from": "agent:a", "to": "agent:b"},
                                                          "last_activity_at": {"from": 1, "to": 2}})
    await ev(repo, NOW - 30, "item", card, "item.updated", {"next_step": {"from": None, "to": "Draft"},
                                                          "title": {"from": "a", "to": "b"},
                                                          "raw_status": {"from": "ready", "to": "running"},
                                                          "blocked_reason": {"from": None, "to": "other"}})
    # hidden too: the card's text changed at its source (issue #24)
    await ev(repo, NOW - 10, "item", card, "item.updated", {"text_changed": True})
    # shown: a PR change, a task change beyond waiting_on, a runner item's owner change
    await ev(repo, NOW - 35, "item", pr, "item.updated", {"status_category": {"from": "in_progress", "to": "review"},
                                                        "waiting_on": {"from": "agent:a", "to": "human:owner"}})
    await ev(repo, NOW - 25, "task", t, "task.updated", {"waiting_on": {"from": "human:owner", "to": "agent:a"},
                                                       "priority": {"from": "low", "to": "high"}})
    await ev(repo, NOW - 15, "item", orca, "item.updated", {"owner": {"from": "a", "to": "b"}})
    return t


def shape(rows):
    return [(r["type"], r.get("kind"), r.get("text") or r.get("payload")) for r in rows]


async def test_activity_includes_progress_rows_in_time_order(repo):
    await progress_world(repo)
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    rows = out["activity"]
    assert [r["at"] for r in rows] == sorted((r["at"] for r in rows), reverse=True)
    lines = [r for r in rows if r["type"] == "progress"]
    assert [(r["at"], r["kind"], r["by"], r["text"], r["ref"]) for r in lines] == [
        (NOW - 20, "result", "coder", "Post drafted and ready for review.", "event:7"),
        (NOW - 50, "comment", "bot", "Reel scheduled for Thursday.", "e10")]
    assert as_before(lines[0]["item"]) == {"source": "kanban", "title": "Write the post", "url": None, "external_id": "t_1"}
    assert lines[1]["item"]["source"] == "orca"


async def test_activity_hides_sync_changes_keeps_pr_changes(repo):
    await progress_world(repo)
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    events = [(r["kind"], sorted(r["payload"])) for r in out["activity"] if r["type"] == "event"]
    assert events == [
        ("item.updated", ["owner"]),
        ("task.updated", ["priority", "waiting_on"]),
        ("item.updated", ["status_category", "waiting_on"]),  # the PR: a GitHub change beyond its text shows
    ]
    assert out["sync_hidden"] == 4
    assert out["activity_total"] == 5
    # the raw events list is unchanged
    assert len(out["events"]) == 7


async def test_changes_all_shows_everything_and_counts_hidden(repo):
    await progress_world(repo)
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50, changes="all")
    assert out["sync_hidden"] == 4
    assert out["activity_total"] == 9
    assert sum(r["type"] == "event" for r in out["activity"]) == 7


async def test_activity_paging_counts_after_the_fold(repo):
    await progress_world(repo)
    page = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=2, activity_offset=2)
    full = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    assert [r["at"] for r in page["activity"]] == [r["at"] for r in full["activity"][2:4]]


async def test_progress_text_is_redacted(repo):
    t = await progress_world(repo)
    orca = (await repo.first("select id from items where source = 'orca' and task_id = ?", (t,)))["id"]
    await mk_line(repo, orca, "e11", NOW - 5, f"Deployed with {SECRETS[1]} as the key.")
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    (row,) = [r for r in out["activity"] if r["type"] == "progress" and r["ref"] == "e11"]
    assert SECRETS[1] not in row["text"] and REDACTED in row["text"]


async def test_task_with_no_lines_and_no_sync_changes_keeps_its_activity(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    await ev(repo, NOW - 5, "task", t, "task.updated", {"priority": {"from": "low", "to": "high"}})
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert out["sync_hidden"] == 0 and out["activity_total"] == 1


async def test_task_page_route_takes_changes(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await progress_world(repo)
    h = bearer(await add_token(repo, name="reader", scopes="read"))
    async with client_for(app) as c:
        d = (await c.get("/api/tasks/DEMO-1?activity_limit=50", headers=h)).json()
        a = (await c.get("/api/tasks/DEMO-1?activity_limit=50&changes=all", headers=h)).json()
        bad = await c.get("/api/tasks/DEMO-1?changes=some", headers=h)
    assert (d["activity_total"], a["activity_total"], d["sync_hidden"]) == (5, 9, 4)
    assert bad.status_code == 422


# --- a text change from the source is a sync change (issue #24): it folds, so Last keeps the agent's line ---------

def gt(old, new):
    return {"from": old, "to": new}


async def text_world(repo):
    """A task made from a GitHub issue, with a Kanban card, an Orca item and a PR, and one agent line 20 s old."""
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    issue = await mk_item(repo, "o/r#8", epic_id=e, source="github-issues", task_id=t, title="Cards get text")
    card = await mk_item(repo, "t_1", epic_id=e, source="kanban", task_id=t, title="Write the post")
    orca = await mk_item(repo, "12", epic_id=e, source="orca", task_id=t, title="Content plan")
    pr = await mk_item(repo, "o/r#5", epic_id=e, source="github", task_id=t, title="feat: post")
    await mk_line(repo, card, "event:7", NOW - 20, "Post drafted and ready for review.", kind="result", by="coder")
    return t, {"issue": issue, "card": card, "orca": orca, "pr": pr}


def newest(out):
    r = out["activity"][0]
    return (r["type"], r.get("kind"), r.get("text") or r.get("payload"))


async def test_item_text_changed_at_its_source_is_a_sync_change(repo):
    t, i = await text_world(repo)
    await ev(repo, NOW - 9, "item", i["issue"], "item.updated", {"text_changed": True})
    await ev(repo, NOW - 8, "item", i["card"], "item.updated", {"text_changed": True, "last_activity_at": gt(1, 2)})
    await ev(repo, NOW - 7, "item", i["orca"], "item.updated", {"text_changed": True, "waiting_on": gt("a", "b"),
                                                              "next_step": gt(None, "Draft")})
    await ev(repo, NOW - 6, "item", i["pr"], "item.updated", {"text_changed": True})
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    assert out["sync_hidden"] == 4 and out["activity_total"] == 1
    assert newest(out) == ("progress", "result", "Post drafted and ready for review.")


async def test_task_text_changed_from_its_source_is_a_sync_change(repo):
    t, _ = await text_world(repo)
    await ev(repo, NOW - 5, "task", t, "task.updated", {
        "from_source": "github-issues:o/r#8", "goal": gt("Old goal", "New goal"),
        "description": gt("Old", "New"), "done_when": gt("x", "x")})
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    assert out["sync_hidden"] == 1 and out["activity_total"] == 1
    assert newest(out)[0] == "progress"


async def test_task_text_put_back_to_the_source_by_a_script_is_a_sync_change(repo):
    """The one-off backfill that gave tasks their source's text wrote `text_from_source` 0 -> 1 with its script."""
    t, _ = await text_world(repo)
    await ev(repo, NOW - 5, "task", t, "task.updated", {
        "goal": gt(None, "New goal"), "description": gt("Created from o/r#8", "New"),
        "text_from_source": gt(0, 1), "via_script": "backfill_task_text"})
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    assert out["sync_hidden"] == 1 and newest(out)[0] == "progress"


async def test_item_and_task_text_from_one_sync_both_fold(make_app, client_for):
    """The real ingest path: an issue's new body writes the item's `text_changed` and the task's goal change in one
    request; both fold, and the agent's older line stays the newest shown row."""
    from tests.test_ingest import mk_epic as ingest_epic
    from tests.test_ingest_source_text import BODY, T3, issue, post

    clock = [NOW - 7200]  # the issue came in two hours ago, the agent wrote an hour ago, the text changed now
    app, repo = make_app(clock=lambda: clock[0])
    tok = await add_token(repo, name="bot", scopes="ingest", source="github-issues")
    await ingest_epic(repo)
    await post(client_for, app, tok, [issue()], source="github-issues")
    clock[0] = NOW
    task = await repo.first("select t.id from tasks t join items i on i.id = t.origin_item_id")
    card = await mk_item(repo, "t_1", source="kanban", task_id=task["id"], title="Write the post")
    await mk_line(repo, card, "event:7", NOW - 3600, "Post drafted and ready for review.", kind="result")
    before = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    body = BODY.replace("Cards get the source text.", "Cards show their text.")
    r = await post(client_for, app, tok, [issue(body=body, last_activity_at=T3)], source="github-issues")
    assert r.status_code == 200, r.text
    kinds = [(e["kind"], sorted(json.loads(e["payload"]))) for e in await repo.query(
        "select kind, payload from events where kind in ('item.updated', 'task.updated') order by id")]
    assert kinds == [("item.updated", ["last_activity_at", "text_changed"]),
                     ("task.updated", ["description", "done_when", "from_source", "goal"])]
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    assert out["sync_hidden"] == before["sync_hidden"] + 2
    assert out["activity_total"] == before["activity_total"]
    assert newest(out) == ("progress", "result", "Post drafted and ready for review.")


async def test_text_a_person_edits_on_the_task_still_shows(make_app, client_for):
    app, repo, h, hh = await world(make_app, client_for)
    await api_task(client_for, app, h)
    r = await req(client_for, app, hh, "PATCH", "/api/tasks/DEMO-1", {"goal": "Ship the short copy", "done_when": "x"})
    assert r.status_code == 200, r.text
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW + 60, activity_limit=50)
    assert out["sync_hidden"] == 0
    r0 = out["activity"][0]
    assert (r0["kind"], sorted(r0["payload"])) == ("task.updated", ["done_when", "goal"])


async def test_a_text_change_with_another_change_still_shows(repo):
    t, i = await text_world(repo)
    await ev(repo, NOW - 9, "item", i["issue"], "item.updated", {"text_changed": True, "title": gt("a", "b")})
    await ev(repo, NOW - 8, "item", i["pr"], "item.updated", {"text_changed": True, "status_category": gt("a", "b")})
    await ev(repo, NOW - 7, "task", t, "task.updated", {"from_source": "kanban:t_1", "goal": gt("a", "b"),
                                                       "priority": gt("low", "high")})
    await ev(repo, NOW - 6, "task", t, "task.updated", {"goal": gt("a", "b"), "text_from_source": gt(1, 0)})
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    assert out["sync_hidden"] == 0 and out["activity_total"] == 5


async def test_changes_all_marks_the_sync_rows(repo):
    """So the brief's Last can skip them while they show; the default read carries no mark."""
    await progress_world(repo)
    a = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50, changes="all")
    marked = [(r["kind"], sorted(r["payload"])) for r in a["activity"] if r.get("sync")]
    assert len(marked) == a["sync_hidden"] == 4
    assert ("item.updated", ["text_changed"]) in marked
    assert all(r["sync"] is True for r in a["activity"] if "sync" in r)
    d = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    assert not [r for r in d["activity"] if "sync" in r]


# D1 calls of one task page read of text_world, counted on the code before issue #24; one more since issue #10
# (the epic's tasks and items for its next step, in place of the epics select).
TASK_PAGE_CALLS = 14


async def test_text_rows_cost_the_task_page_no_d1_call():
    from tests.test_reads_cost import counting_repo

    async def calls(with_text):
        db, repo = await counting_repo()
        t, i = await text_world(repo)
        if with_text:
            await ev(repo, NOW - 9, "item", i["issue"], "item.updated", {"text_changed": True})
            await ev(repo, NOW - 8, "task", t, "task.updated", {"from_source": "github-issues:o/r#8",
                                                               "goal": gt("a", "b")})
        db.log.clear()
        await reads.task_detail(repo, key="DEMO-1", now=NOW)
        await reads.task_detail(repo, key="DEMO-1", now=NOW, changes="all")
        return len(db.log)

    assert await calls(True) == await calls(False) == 2 * TASK_PAGE_CALLS


# --- filing clean-up is a sync change (issue #25): the work-type pass, and a task change that changes no value -----

async def ev_by(repo, at, actor, via, stype, sid, kind, payload):
    await repo.execute("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
                       "values (?, ?, ?, ?, ?, ?, ?)", (at, actor, via, stype, sid, kind, json.dumps(payload)))


def work_type(old, new, source="label", confidence=None):
    return {"change_type": gt(old, new), "change_type_source": source, "change_type_confidence": confidence}


async def test_the_work_type_pass_setting_the_change_type_is_a_sync_change(repo):
    """Set, changed and re-set to the same type (its source moved from the AI to a label): all filing clean-up."""
    t, _ = await text_world(repo)
    await ev_by(repo, NOW - 9, "work-type", "cron", "task", t, "task.updated", work_type(None, "enhancement", "ai", 0.4))
    await ev_by(repo, NOW - 8, "work-type", "cron", "task", t, "task.updated", work_type("enhancement", "bug"))
    await ev_by(repo, NOW - 7, "work-type", "cron", "task", t, "task.updated", work_type("bug", "bug"))
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    assert out["sync_hidden"] == 3 and out["activity_total"] == 1
    assert newest(out) == ("progress", "result", "Post drafted and ready for review.")


async def test_a_task_change_that_changes_no_value_is_a_sync_change(repo):
    """Whoever wrote it: every field the row names is the same before and after."""
    t, _ = await text_world(repo)
    await ev_by(repo, NOW - 9, "agent-a", "api", "task", t, "task.updated", {"priority": gt("low", "low")})
    await ev_by(repo, NOW - 8, "sync", "ingest", "task", t, "task.updated",
                {"labels": gt(["ui"], ["ui"]), "epic_key": gt("DEMO-E1", "DEMO-E1"), "why": "re-filed"})
    await ev_by(repo, NOW - 7, "filer", "cron", "task", t, "task.updated",
                {"change_type": gt("enhancement", "enhancement"), "change_type_source": "label"})
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    assert out["sync_hidden"] == 3 and out["activity_total"] == 1
    assert newest(out)[0] == "progress"


async def test_a_change_type_a_person_sets_still_shows(make_app, client_for):
    app, repo, h, hh = await world(make_app, client_for)
    await api_task(client_for, app, h)
    r = await req(client_for, app, hh, "PATCH", "/api/tasks/DEMO-1", {"change_type": "bug"})
    assert r.status_code == 200, r.text
    # a person confirming the AI's type writes no new type, only who set it: that still shows too
    await repo.execute("update tasks set change_type_source = 'ai', change_type_confidence = 0.4 where key = 'DEMO-1'")
    r = await req(client_for, app, hh, "PATCH", "/api/tasks/DEMO-1", {"change_type": "bug"})
    assert r.status_code == 200, r.text
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW + 60, activity_limit=50)
    assert out["sync_hidden"] == 0
    rows = [sorted(r["payload"]) for r in out["activity"] if r["type"] == "event" and r["kind"] == "task.updated"]
    assert rows == [["change_type_confidence", "change_type_source"],
                    ["change_type", "change_type_source"]]


async def test_waiting_on_stalled_label_and_mixed_rows_still_show(repo):
    t, i = await text_world(repo)
    await ev(repo, NOW - 12, "item", i["issue"], "item.updated", {"waiting_on": gt("agent:a", "human:owner")})
    await ev_by(repo, NOW - 11, "cron", "cron", "task", t, "stall.started", {"stalled_since": NOW - 11})
    await ev_by(repo, NOW - 10, "owner", "api", "task", t, "task.updated", {"labels": gt(["ui"], ["ui", "web"])})
    # one same value next to a real change shows; so does a work-type row that changes more than the type
    await ev_by(repo, NOW - 9, "agent-a", "api", "task", t, "task.updated",
                {"priority": gt("low", "low"), "summary": gt("a", "b")})
    await ev_by(repo, NOW - 8, "work-type", "cron", "task", t, "task.updated",
                {**work_type(None, "bug"), "priority": gt("low", "high")})
    # a move written without from and to is a change
    await ev_by(repo, NOW - 7, "agent-a", "api", "task", t, "task.updated", {"epic_key": "DEMO-E2"})
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    assert out["sync_hidden"] == 0 and out["activity_total"] == 7


async def test_changes_all_marks_the_clean_up_rows(repo):
    t, _ = await text_world(repo)
    await ev_by(repo, NOW - 9, "work-type", "cron", "task", t, "task.updated", work_type("bug", "bug"))
    await ev_by(repo, NOW - 8, "agent-a", "api", "task", t, "task.updated", {"priority": gt("low", "low")})
    a = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50, changes="all")
    assert a["sync_hidden"] == 2 and [r.get("sync") for r in a["activity"]] == [True, True, None]


async def test_clean_up_rows_cost_the_task_page_no_d1_call():
    from tests.test_reads_cost import counting_repo

    async def calls(with_rows):
        db, repo = await counting_repo()
        t, _ = await text_world(repo)
        if with_rows:
            await ev_by(repo, NOW - 9, "work-type", "cron", "task", t, "task.updated", work_type(None, "bug"))
            await ev_by(repo, NOW - 8, "agent-a", "api", "task", t, "task.updated", {"priority": gt("low", "low")})
        db.log.clear()
        await reads.task_detail(repo, key="DEMO-1", now=NOW)
        await reads.task_detail(repo, key="DEMO-1", now=NOW, changes="all")
        return len(db.log)

    assert await calls(True) == await calls(False) == 2 * TASK_PAGE_CALLS
