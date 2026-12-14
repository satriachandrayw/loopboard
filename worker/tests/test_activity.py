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
    assert row["item"] == {"source": "github", "title": "fix: retry uploads", "url": "https://github.com/o/r/pull/5",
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
