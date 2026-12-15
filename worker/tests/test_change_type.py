"""Change type end to end (docs/design-filing-format.md): labels and the commit prefix through ingest and the
cron, the AI pass, manual edits that no sync or cron run overwrites, and the views."""
import json

from loopboard import worktype
from tests.test_auth import add_token, bearer
from tests.test_ingest import T1, T2
from tests.test_task_writes import mk_task, world
from tests.test_writes import NOW, req


def pr(ext="acme/app#1", title="fix: crash on save", **kw):
    d = dict(external_id=ext, title=title, status_category="review", waiting_on="human:owner",
             last_activity_at=T1, project_key="DEMO")
    d.update(kw)
    return d


def issue(ext="acme/app#7", labels=("enhancement",), **kw):
    d = dict(external_id=ext, title="A new export screen", status_category="todo", waiting_on="agent:coder",
             last_activity_at=T1, project_key="DEMO", own_task=True, labels=list(labels))
    d.update(kw)
    return d


async def env(make_app, client_for):
    app, repo, h, hh = await world(make_app, client_for)
    gh = bearer(await add_token(repo, name="gh", scopes="ingest", source="github"))
    gi = bearer(await add_token(repo, name="gi", scopes="ingest", source="github-issues"))
    return app, repo, h, hh, gh, gi


async def ingest(client_for, app, h, source, items):
    r = await req(client_for, app, h, "POST", "/api/ingest", {"source": source, "items": items})
    assert r.status_code == 200, r.text
    return r.json()


async def view(client_for, app, h, key):
    r = await req(client_for, app, h, "GET", f"/api/tasks/{key}")
    assert r.status_code == 200, r.text
    return r.json()


def ct(v):
    return (v["change_type"], v["change_class"], v["change_type_source"])


async def test_ingest_stores_labels_and_the_named_key(make_app, client_for):
    app, repo, h, _, gh, gi = await env(make_app, client_for)
    await ingest(client_for, app, gi, "github-issues", [issue(labels=["Enhancement", "ready-for-agent"])])
    await ingest(client_for, app, gh, "github", [pr(task_key="DEMO-9")])
    rows = {r["source"]: r for r in await repo.query("select source, labels, named_key from items")}
    assert json.loads(rows["github-issues"]["labels"]) == ["Enhancement", "ready-for-agent"]
    assert rows["github"]["named_key"] == "DEMO-9" and rows["github"]["labels"] is None
    # labels are replaced on the next sync; a payload without labels keeps them
    await ingest(client_for, app, gi, "github-issues", [issue(labels=["bug"], last_activity_at=T2)])
    await ingest(client_for, app, gi, "github-issues", [{k: v for k, v in issue(last_activity_at=T2).items()
                                                        if k != "labels"}])
    row = await repo.first("select labels from items where source = 'github-issues'")
    assert json.loads(row["labels"]) == ["bug"]


async def test_fix_pr_gives_operational_bug_and_enhancement_label_gives_initiative(make_app, client_for):
    app, repo, h, _, gh, gi = await env(make_app, client_for)
    await mk_task(client_for, app, h)  # DEMO-1
    await ingest(client_for, app, gh, "github", [pr(task_key="DEMO-1")])
    await ingest(client_for, app, gi, "github-issues", [issue()])  # own task DEMO-2
    out = await worktype.run(repo, now=NOW)
    assert out["rules"] == 2
    assert ct(await view(client_for, app, h, "DEMO-1")) == ("bug", "operational", "commit_prefix")
    assert ct(await view(client_for, app, h, "DEMO-2")) == ("enhancement", "initiative", "label")
    ev = await repo.first("select * from events where kind = 'task.updated' and actor = 'work-type' order by id")
    assert json.loads(ev["payload"]) == {"change_type": {"from": None, "to": "bug"},
                                         "change_type_source": "commit_prefix", "change_type_confidence": None}
    # a second run changes nothing
    assert (await worktype.run(repo, now=NOW))["rules"] == 0


async def test_manual_change_survives_the_next_sync_and_cron(make_app, client_for):
    app, repo, h, hh, gh, _ = await env(make_app, client_for)
    await mk_task(client_for, app, h)
    await ingest(client_for, app, gh, "github", [pr(task_key="DEMO-1")])
    await worktype.run(repo, now=NOW)
    r = await req(client_for, app, hh, "PATCH", "/api/tasks/DEMO-1", {"change_type": "tech-debt"})
    assert r.status_code == 200, r.text
    assert ct(r.json()) == ("tech-debt", "operational", "manual")
    # the next sync re-sends the PR (changed), then the cron runs: the person's value stands
    await ingest(client_for, app, gh, "github", [pr(task_key="DEMO-1", title="fix: crash on save, again",
                                                   last_activity_at=T2)])
    await worktype.run(repo, now=NOW + 900)
    v = await view(client_for, app, h, "DEMO-1")
    assert ct(v) == ("tech-debt", "operational", "manual") and v["change_type_confidence"] is None


async def test_patch_change_type_records_manual_and_null_hands_back(make_app, client_for):
    app, repo, h, hh, gh, _ = await env(make_app, client_for)
    await mk_task(client_for, app, h)
    await repo.execute("update tasks set change_type = 'chore', change_type_source = 'ai', "
                       "change_type_confidence = 0.7 where key = 'DEMO-1'")
    # the same value as the AI's: confirmed by a person, so it becomes manual
    r = await req(client_for, app, hh, "PATCH", "/api/tasks/DEMO-1", {"change_type": "chore"})
    assert (r.json()["change_type_source"], r.json()["change_type_confidence"]) == ("manual", None)
    ev = await repo.first("select payload from events where kind = 'task.updated' order by id desc")
    assert json.loads(ev["payload"]) == {"change_type_source": {"from": "ai", "to": "manual"},
                                         "change_type_confidence": {"from": 0.7, "to": None}}
    r = await req(client_for, app, hh, "PATCH", "/api/tasks/DEMO-1", {"change_type": None})
    assert ct(r.json()) == (None, None, None)
    await ingest(client_for, app, gh, "github", [pr(task_key="DEMO-1")])
    await worktype.run(repo, now=NOW)
    assert ct(await view(client_for, app, h, "DEMO-1")) == ("bug", "operational", "commit_prefix")
    assert (await req(client_for, app, hh, "PATCH", "/api/tasks/DEMO-1", {"change_type": "story"})).status_code == 422


async def test_create_task_and_epic_with_a_type_is_manual(make_app, client_for):
    app, repo, h, _, _, _ = await env(make_app, client_for)
    r = await mk_task(client_for, app, h, change_type="enhancement")
    assert ct(r.json()) == ("enhancement", "initiative", "manual")
    r = await req(client_for, app, h, "POST", "/api/projects/DEMO/epics",
                  {"title": "E2", "goal": "G", "waiting_on": "agent:a", "change_type": "security"})
    assert r.status_code == 201, r.text
    e = await repo.first("select change_type, change_type_source from epics where key = 'DEMO-E2'")
    assert (e["change_type"], e["change_type_source"]) == ("security", "manual")
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"change_type": "chore"})
    assert r.status_code == 200, r.text
    d = (await req(client_for, app, h, "GET", "/api/epics/DEMO-E1")).json()["epic"]
    assert (d["change_type"], d["change_class"], d["change_type_source"]) == ("chore", "operational", "manual")
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"change_type": None})
    e = await repo.first("select change_type, change_type_source from epics where key = 'DEMO-E1'")
    assert (e["change_type"], e["change_type_source"]) == (None, None)


def clef_answer(choice, p):
    return {"answers": {"change_type": {"type": "choice", "choice": choice, "probabilities": {choice: p}}}}


async def test_ai_pass_types_the_rest_with_confidence(make_app, client_for):
    app, repo, h, _, _, _ = await env(make_app, client_for)
    await mk_task(client_for, app, h, summary="Add a CSV export")
    await mk_task(client_for, app, h, summary="Manual one", change_type="bug")
    await mk_task(client_for, app, h, summary="Decide X", question="Which?", answer_how="Reply", reply_code="D-1",
                  waiting_on="human:owner")
    seen = []

    async def ai(body):
        seen.append(body["state"])
        return clef_answer("enhancement", 0.93)

    out = await worktype.run(repo, now=NOW, ai=ai)
    # DEMO-1 and the epics DEMO-E1 and SAMPLE-E1 were asked; the manual task and the decision task were not
    assert out["ai"] == 3 and len(seen) == 3 and seen[0].startswith("Title: Add a CSV export")
    t = await repo.first("select change_type, change_type_source, change_type_confidence from tasks "
                         "where key = 'DEMO-1'")
    assert (t["change_type"], t["change_type_source"], t["change_type_confidence"]) == ("enhancement", "ai", 0.93)
    assert (await repo.first("select change_type from tasks where key = 'DEMO-3'"))["change_type"] is None
    e = await repo.first("select change_type, change_type_source from epics where key = 'DEMO-E1'")
    assert (e["change_type"], e["change_type_source"]) == ("enhancement", "ai")
    # typed once: the next run asks nothing
    seen.clear()
    assert (await worktype.run(repo, now=NOW, ai=ai))["ai"] == 0 and seen == []


async def test_ai_error_stops_the_pass_and_writes_the_rules(make_app, client_for):
    app, repo, h, _, gh, _ = await env(make_app, client_for)
    await mk_task(client_for, app, h)
    await mk_task(client_for, app, h)
    await ingest(client_for, app, gh, "github", [pr(task_key="DEMO-1")])
    calls = []

    async def ai(body):
        calls.append(1)
        raise RuntimeError("AI down")

    out = await worktype.run(repo, now=NOW, ai=ai)
    assert (out["rules"], out["ai"], out["ai_errors"], len(calls)) == (1, 0, 1, 1)
    assert (await repo.first("select change_type from tasks where key='DEMO-1'"))["change_type"] == "bug"


async def test_ai_max_per_run(make_app, client_for):
    app, repo, h, _, _, _ = await env(make_app, client_for)
    for _ in range(3):
        await mk_task(client_for, app, h)

    async def ai(body):
        return clef_answer("chore", 0.5)

    out = await worktype.run(repo, now=NOW, ai=ai, max_ai=2)
    assert (out["ai"], out["ai_waiting"]) == (2, 3)  # one task and the two epics still wait


async def test_a_rule_that_keeps_the_type_writes_no_activity_row(make_app, client_for):
    """Issue #25: a rule taking over an AI type with the same value moves only who set it; that row would say
    nothing on the task page, so the pass updates the task without one. A new type still gets its row."""
    app, repo, h, _, gh, _ = await env(make_app, client_for)
    await mk_task(client_for, app, h)  # DEMO-1
    await mk_task(client_for, app, h)  # DEMO-2
    await ingest(client_for, app, gh, "github", [pr(task_key="DEMO-1"), pr("acme/app#2", task_key="DEMO-2")])
    await repo.execute("update tasks set change_type = 'bug', change_type_source = 'ai', change_type_confidence = 0.4")
    await repo.execute("update tasks set change_type = 'chore' where key = 'DEMO-2'")
    out = await worktype.run(repo, now=NOW)
    assert out["rules"] == 2
    v = await view(client_for, app, h, "DEMO-1")
    assert ct(v) == ("bug", "operational", "commit_prefix") and v["change_type_confidence"] is None
    rows = await repo.query("select subject_id, payload from events where actor = 'work-type'")
    assert [json.loads(r["payload"])["change_type"] for r in rows] == [{"from": "chore", "to": "bug"}]
    assert (await worktype.run(repo, now=NOW + 900))["rules"] == 0
