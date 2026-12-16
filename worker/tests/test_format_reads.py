"""Format flags on the views, GET /api/format (with FORMAT_SINCE) and the duplicate pass of the cron
(docs/design-filing-format.md)."""
from loopboard import filing_format
from tests.test_auth import add_token, bearer
from tests.test_change_type import env, ingest, pr
from tests.test_task_writes import mk_task
from tests.test_writes import NOW, req

# Text in the writing standard (docs/design-writing-standard.md), so only the parts a test is about flag.
PLAIN = {"goal": "Owners see which exports failed.",
         "description": "Exports fail silently today. This lists the failed ones on the dashboard.",
         "done_when": "- A failed export shows on the dashboard.\n- Each row links to its log.\n"
                      "Check: fail one export and open the dashboard."}
DONE = {**PLAIN, "owner": "agent:coder"}


async def test_task_card_and_detail_show_format_gaps(make_app, client_for):
    app, repo, h, _, gh, _ = await env(make_app, client_for)
    r = await mk_task(client_for, app, h, **PLAIN)  # no epic, no type
    assert r.json()["format_missing"] == ["epic", "type"]
    r = await mk_task(client_for, app, h, epic_key="DEMO-E1", change_type="bug", **PLAIN)
    assert r.json()["format_missing"] == []
    # a PR with no key and no closes link, linked by hand to DEMO-1
    await ingest(client_for, app, gh, "github", [pr(ext="acme/app#5", title="Update copy")])
    item = await repo.first("select id from items where external_id = 'acme/app#5'")
    await req(client_for, app, h, "POST", f"/api/items/{item['id']}/link", {"task_key": "DEMO-1"})
    d = (await req(client_for, app, h, "GET", "/api/tasks/DEMO-1")).json()
    assert d["format_missing"] == ["epic", "type"]
    assert [x["format_missing"] for x in d["links"]] == [["key"]]


async def test_format_endpoint_lists_tasks_epics_and_prs(make_app, client_for):
    app, repo, h, _, gh, _ = await env(make_app, client_for)
    await mk_task(client_for, app, h, epic_key="DEMO-E1", change_type="chore", **PLAIN)  # complete
    await mk_task(client_for, app, h, summary="Loose one", **PLAIN)  # no epic, no type
    await mk_task(client_for, app, h, summary="Ask", question="Which?", answer_how="Reply", reply_code="D-1",
                  waiting_on="human:owner")  # a decision: never checked
    await ingest(client_for, app, gh, "github", [pr(ext="acme/app#5", title="Update copy"),
                                                pr(ext="acme/app#6", title="fix: x", task_key="DEMO-1"),
                                                pr(ext="acme/app#7", title="Old", merged_at="2026-11-12T09:00:00Z",
                                                   live_at="2026-11-12T09:00:00Z")])
    r = await req(client_for, app, h, "GET", "/api/format")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["counts"] == {"task": 1, "epic": 2, "pr": 1}
    rows = {(x["kind"], x["ref"]): x for x in body["rows"]}
    assert rows[("task", "DEMO-2")]["missing"] == ["epic", "type"]
    assert rows[("task", "DEMO-2")]["labels"] == ["No epic", "No type"]
    assert rows[("epic", "DEMO-E1")]["missing"] == ["design", "plan", "type"]
    assert rows[("pr", "acme/app#5")]["labels"] == ["No [KEY-n] or closes link"]
    assert [x["kind"] for x in body["rows"]] == ["task", "epic", "epic", "pr"]
    r = await req(client_for, app, h, "GET", "/api/format?project=SAMPLE&kind=epic")
    assert r.json()["counts"] == {"task": 0, "epic": 1, "pr": 0} and [x["ref"] for x in r.json()["rows"]] == [
        "SAMPLE-E1"]
    assert (await req(client_for, app, h, "GET", "/api/format?kind=story")).status_code == 422


async def test_format_since_skips_older_rows(make_app, client_for):
    app, repo, h, _, _, _ = await env(make_app, client_for)
    await mk_task(client_for, app, h, **PLAIN)
    later, _ = make_app(clock=lambda: NOW, format_since=NOW + 1)
    later.state.repo = app.state.repo
    tok = bearer(await add_token(repo, name="reader", scopes="read"))
    r = await req(client_for, later, tok, "GET", "/api/format")
    assert r.json()["counts"] == {"task": 0, "epic": 0, "pr": 0}
    assert (await req(client_for, later, tok, "GET", "/api/tasks/DEMO-1")).json()["format_missing"] == []
    assert (await req(client_for, app, h, "GET", "/api/tasks/DEMO-1")).json()["format_missing"] == ["epic", "type"]


async def test_cron_flags_a_per_revision_task_and_clears_it(make_app, client_for):
    app, repo, h, _, _, _ = await env(make_app, client_for)
    await mk_task(client_for, app, h, summary="docs(paperclip): sync backlog triage routine with live rev 13", **DONE)
    await mk_task(client_for, app, h, summary="docs: sync backlog triage routine with live rev 16", **DONE)
    out = await filing_format.run(repo, now=NOW)
    assert out == {"duplicates": 1, "changed": 1}
    v = (await req(client_for, app, h, "GET", "/api/tasks/DEMO-2")).json()
    assert v["likely_duplicate_of"] == "DEMO-1" and "duplicate" in v["format_missing"]
    rows = {x["ref"]: x for x in (await req(client_for, app, h, "GET", "/api/format")).json()["rows"]}
    assert rows["DEMO-2"]["labels"][-1] == ("Likely duplicate of DEMO-1: link recurring upkeep to its standing task")
    assert (await filing_format.run(repo, now=NOW)) == {"duplicates": 1, "changed": 0}
    # merged into the standing task: canceled, so it is no longer open and the flag clears
    await req(client_for, app, h, "POST", "/api/tasks/DEMO-2/merge", {"into": "DEMO-1"})
    assert (await filing_format.run(repo, now=NOW)) == {"duplicates": 0, "changed": 1}
    t = await repo.first("select likely_duplicate_of from tasks where key = 'DEMO-2'")
    assert t["likely_duplicate_of"] is None


async def test_board_epic_card_shows_its_type_and_gaps(make_app, client_for):
    app, repo, h, _, _, _ = await env(make_app, client_for)
    await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"change_type": "enhancement"})
    b = (await req(client_for, app, h, "GET", "/api/board?project=DEMO")).json()
    card = next(c for col in b["columns"] for c in col["cards"] if c["key"] == "DEMO-E1")
    assert (card["change_type"], card["change_class"], card["format_missing"]) == (
        "enhancement", "initiative", ["design", "plan"])


async def test_text_that_breaks_the_writing_standard_lists_with_its_labels(make_app, client_for):
    app, repo, h, _, _, _ = await env(make_app, client_for)
    await mk_task(client_for, app, h, epic_key="DEMO-E1", change_type="chore", goal="Ship it. Then report.",
                  description="## Review round 2\nFixed the tests and ran the gate.", done_when="It is live.")
    rows = {x["ref"]: x for x in (await req(client_for, app, h, "GET", "/api/format")).json()["rows"]}
    assert rows["DEMO-1"]["missing"] == ["goal_plain", "description_plain", "done_plain", "check"]
    assert rows["DEMO-1"]["labels"] == ["Goal is not one short sentence", "Description is not 2-5 short plain sentences",
                                        "Done when is not 1-5 short outcomes", "No one check at the end"]
    # flagged, never refused: the task was written as sent
    t = await repo.first("select goal, done_when from tasks where key = 'DEMO-1'")
    assert (t["goal"], t["done_when"]) == ("Ship it. Then report.", "It is live.")
