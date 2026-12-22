"""Tasks made from an item take their goal, description and done when from the source's text, and follow
it until a person edits the task (docs/design-source-text.md)."""
import json

from loopboard.model import AUTO_DONE_WHEN
from tests.test_auth import add_token, bearer
from tests.test_ingest import T1, T2, item, mk_epic, post, row, setup

T3 = "2026-11-12T11:00:00+07:00"
BODY = "Owner, 14 Dec 2026: \"cards are empty\".\n\nCards get the source text. Then more.\n\nDone when: a card shows it; tests pass."
URL = "https://github.com/o/r/issues/8"


def issue(**over):
    d = dict(external_id="o/r#8", title="Cards get text", url=URL, project_key="DEMO", own_task=True, body=BODY)
    d.update(over)
    return item(**d)


async def task_of(repo, ext):
    return await repo.first("select t.* from tasks t join items i on i.task_id = t.id where i.external_id = ?", (ext,))


async def app_for(make_app, client_for, source="github-issues"):
    app, repo, t = await setup(make_app, client_for, source=source)
    await mk_epic(repo)  # project DEMO, epic DEMO-E1
    return app, repo, t


def text(task):
    return task["goal"], task["description"], task["done_when"]


async def test_issue_task_takes_the_body(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for)
    r = await post(client_for, app, t, [issue()], source="github-issues")
    assert r.status_code == 200, r.text
    task = await task_of(repo, "o/r#8")
    assert text(task) == ("Cards get the source text.",
                          "Owner, 14 Dec 2026: \"cards are empty\".\n\nCards get the source text. Then more.",
                          "a card shows it; tests pass.")
    assert task["text_from_source"] == 1
    stored = await row(repo, "o/r#8")
    assert (stored["body"], stored["done_means"]) == (BODY, None)
    created = await repo.first("select payload from events where kind = 'item.created'")
    assert "body" not in json.loads(created["payload"])


async def test_kanban_card_under_an_epic_takes_its_body(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for, source="kanban")
    body = "## Goal\n\nShip the sweep fix.\n\n## Done when\n\n- court read\n- tests pass"
    await post(client_for, app, t, [item(external_id="t_1", epic_key="DEMO-E1", body=body)])
    task = await task_of(repo, "t_1")
    assert text(task) == ("Ship the sweep fix.", "## Goal\n\nShip the sweep fix.", "- court read\n- tests pass")


async def test_orca_item_gets_a_goal_from_its_description(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for, source="orca")
    await post(client_for, app, t, [item(external_id="pino#3", project_key="DEMO", own_task=True,
                                         task_description="Add retries. They help.", task_done_when="Uploads retry")],
               source="orca")
    task = await task_of(repo, "pino#3")
    assert text(task) == ("Add retries.", "Add retries. They help.", "Uploads retry")
    stored = await row(repo, "pino#3")
    assert (stored["body"], stored["done_means"]) == ("Add retries. They help.", "Uploads retry")


async def test_task_follows_the_source_text(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for)
    await post(client_for, app, t, [issue()], source="github-issues")
    new = "The board shows goals.\n\nDone when: goals show."
    r = await post(client_for, app, t, [issue(body=new, last_activity_at=T2)], source="github-issues")
    assert r.status_code == 200, r.text
    task = await task_of(repo, "o/r#8")
    assert text(task) == ("The board shows goals.", "The board shows goals.", "goals show.")
    ev = await repo.query("select * from events where subject_type = 'task' and kind = 'task.updated'")
    assert len(ev) == 1 and ev[0]["via"] == "ingest"
    assert json.loads(ev[0]["payload"])["from_source"] == "github-issues:o/r#8"
    # The same text again changes nothing and logs nothing.
    await post(client_for, app, t, [issue(body=new, last_activity_at=T3)], source="github-issues")
    assert len(await repo.query("select * from events where kind = 'task.updated'")) == 1


async def test_a_body_edit_with_the_same_activity_time_still_follows(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for)
    await post(client_for, app, t, [issue()], source="github-issues")
    await post(client_for, app, t, [issue(body="Edited text.")], source="github-issues")
    assert (await task_of(repo, "o/r#8"))["description"] == "Edited text."


async def test_a_rule_change_refills_on_the_next_unchanged_sync(make_app, client_for):
    """A task filled by an older rule (here: its goal is a resume note) takes the current rule's text when the
    card comes again unchanged, as the Kanban sync sends every card each run: no backfill needed."""
    app, repo, t = await app_for(make_app, client_for, source="kanban")
    body = ("# Card\n\n## Resume note\n\nYour earlier run already finished this card: the commits are in this "
            "worktree.\n\n## Why\n\nUsers leave when the score drifts.")
    await post(client_for, app, t, [item(external_id="t_9", epic_key="DEMO-E1", body=body)])
    key = (await task_of(repo, "t_9"))["key"]
    old = "Your earlier run already finished this card: the commits are in this worktree."
    await repo.execute("update tasks set goal = ?, description = ? where key = ?", (old, body, key))
    await post(client_for, app, t, [item(external_id="t_9", epic_key="DEMO-E1", body=body)])
    task = await task_of(repo, "t_9")
    assert task["goal"] == "Users leave when the score drifts."
    assert task["description"].startswith("# Card\n\n## Why\n\nUsers leave")
    ev = await repo.query("select payload from events where kind = 'task.updated'")
    assert len(ev) == 1 and json.loads(ev[0]["payload"])["goal"] == {"from": old, "to": task["goal"]}


async def test_a_person_edit_wins_over_the_source(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for)
    await post(client_for, app, t, [issue()], source="github-issues")
    task = await task_of(repo, "o/r#8")
    person = bearer(await add_token(repo, name="person", scopes="read,write,human"))
    async with client_for(app) as c:
        r = await c.patch(f"/api/tasks/{task['key']}", json={"description": "My own words."}, headers=person)
    assert r.status_code == 200, r.text
    assert (await task_of(repo, "o/r#8"))["text_from_source"] == 0
    await post(client_for, app, t, [issue(body="Rewritten.\n\nDone when: other.", last_activity_at=T2)],
               source="github-issues")
    task = await task_of(repo, "o/r#8")
    assert text(task) == ("Cards get the source text.", "My own words.", "a card shows it; tests pass.")
    assert (await row(repo, "o/r#8"))["body"] == "Rewritten.\n\nDone when: other."


async def test_an_edit_of_other_fields_keeps_following(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for)
    await post(client_for, app, t, [issue()], source="github-issues")
    key = (await task_of(repo, "o/r#8"))["key"]
    person = bearer(await add_token(repo, name="person", scopes="read,write,human"))
    async with client_for(app) as c:
        await c.patch(f"/api/tasks/{key}", json={"priority": "high"}, headers=person)
    await post(client_for, app, t, [issue(body="New words.", last_activity_at=T2)], source="github-issues")
    assert (await task_of(repo, "o/r#8"))["description"] == "New words."


async def test_a_payload_without_text_leaves_the_task_and_the_stored_text(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for)
    await post(client_for, app, t, [issue()], source="github-issues")
    before = text(await task_of(repo, "o/r#8"))
    no_body = issue(last_activity_at=T2)
    del no_body["body"]
    await post(client_for, app, t, [no_body], source="github-issues")
    assert text(await task_of(repo, "o/r#8")) == before
    assert (await row(repo, "o/r#8"))["body"] == BODY


async def test_an_older_payload_does_not_change_the_text(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for)
    await post(client_for, app, t, [issue(last_activity_at=T2)], source="github-issues")
    await post(client_for, app, t, [issue(body="Stale.", last_activity_at=T1)], source="github-issues")
    assert (await task_of(repo, "o/r#8"))["description"] != "Stale."


async def test_an_old_connector_default_is_not_text(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for)
    old = issue(task_description=f"Created from {URL}")
    del old["body"]
    await post(client_for, app, t, [old], source="github-issues")
    task = await task_of(repo, "o/r#8")
    assert text(task) == (None, f"Created from {URL}", AUTO_DONE_WHEN)
    assert task["text_from_source"] == 0


async def test_no_text_keeps_the_defaults(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for, source="kanban")
    await post(client_for, app, t, [item(external_id="t_2", epic_key="DEMO-E1")])
    task = await task_of(repo, "t_2")
    assert text(task) == (None, "Created from kanban:t_2", AUTO_DONE_WHEN) and task["text_from_source"] == 0


async def test_filing_an_unfiled_item_uses_its_stored_text(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for, source="kanban")
    await post(client_for, app, t, [item(external_id="t_3", body="Tidy the logs. Soon.")])
    assert (await row(repo, "t_3"))["filing"] == "unfiled"
    writer = bearer(await add_token(repo, name="owner-tok", scopes="write"))
    iid = (await row(repo, "t_3"))["id"]
    async with client_for(app) as c:
        r = await c.post(f"/api/items/{iid}/filing", json={"filing": "epic", "epic_key": "DEMO-E1"}, headers=writer)
    assert r.status_code == 200, r.text
    task = await task_of(repo, "t_3")
    assert text(task) == ("Tidy the logs.", "Tidy the logs. Soon.", AUTO_DONE_WHEN) and task["text_from_source"] == 1


async def test_100_items_with_text_keep_the_d1_budget(client_for):
    from loopboard.app import build_app
    from loopboard.db import Repo
    from tests.fakes.d1 import FakeD1
    from tests.test_ingest import NOW, CountingD1

    db = FakeD1()
    db.apply_migrations()
    repo = Repo(db)
    app = build_app(db=db, clock=lambda: NOW)
    t = await add_token(repo, name="bot", scopes="ingest", source="github-issues")
    await mk_epic(repo)
    items = [issue(external_id=f"o/r#{n}", body=f"Issue {n} text.\n\nDone when: {n} works.") for n in range(100)]
    counter = CountingD1(db)
    r = await post(client_for, app, t, items, source="github-issues")
    assert r.json()["own_tasks"] == 100 and counter.calls <= 10, counter.calls
    counter.calls = 0
    r = await post(client_for, app, t, [dict(x, body=x["body"] + " More.", last_activity_at=T2) for x in items],
                   source="github-issues")
    assert r.json()["updated"] == 100 and counter.calls <= 10, counter.calls
    assert (await repo.first("select count(*) n from tasks where done_when like '% works. More.'"))["n"] == 100


async def test_body_limit(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for, source="kanban")
    r = await post(client_for, app, t, [item(body="x" * 16001)])
    assert r.status_code == 422
    r = await post(client_for, app, t, [item(body="x" * 16000)])
    assert r.status_code == 200, r.text


async def test_orca_item_with_only_a_done_means_gets_a_goal_from_it(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for, source="orca")
    await post(client_for, app, t, [item(external_id="bot#7", project_key="DEMO", own_task=True,
                                         task_done_when="A verdict on v5, sent to the owner")], source="orca")
    task = await task_of(repo, "bot#7")
    assert text(task) == ("A verdict on v5, sent to the owner", "Created from orca:bot#7",
                          "A verdict on v5, sent to the owner")
    assert task["text_from_source"] == 1


async def test_a_task_made_before_its_source_had_text_takes_it_on_the_next_sync(make_app, client_for):
    """A task still at its defaults ("Created from", no goal, the auto done when) has nothing a person wrote:
    the first sync that sends its source's text fills it and it follows from then on."""
    app, repo, t = await app_for(make_app, client_for)
    bare = issue()
    del bare["body"]
    await post(client_for, app, t, [bare], source="github-issues")
    task = await task_of(repo, "o/r#8")
    assert text(task) == (None, f"Created from {URL}", AUTO_DONE_WHEN) and task["text_from_source"] == 0
    await post(client_for, app, t, [issue(last_activity_at=T2)], source="github-issues")
    task = await task_of(repo, "o/r#8")
    assert task["goal"] == "Cards get the source text." and task["text_from_source"] == 1
    assert task["done_when"] == "a card shows it; tests pass."


async def test_a_task_a_person_wrote_on_is_not_taken_over_by_late_text(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for)
    bare = issue()
    del bare["body"]
    await post(client_for, app, t, [bare], source="github-issues")
    key = (await task_of(repo, "o/r#8"))["key"]
    person = bearer(await add_token(repo, name="person", scopes="read,write,human"))
    async with client_for(app) as c:
        r = await c.patch(f"/api/tasks/{key}", json={"goal": "My goal."}, headers=person)
    assert r.status_code == 200, r.text
    await post(client_for, app, t, [issue(last_activity_at=T2)], source="github-issues")
    task = await task_of(repo, "o/r#8")
    assert text(task) == ("My goal.", f"Created from {URL}", AUTO_DONE_WHEN) and task["text_from_source"] == 0


PR_URL = "https://github.com/o/r/pull/12"


async def pr_task(make_app, client_for):
    """A task made from a pull request (no text), then an issue linked to that task."""
    app, repo, gh = await app_for(make_app, client_for, source="github")
    issues = await add_token(repo, name="issues-bot", scopes="ingest", source="github-issues")
    await post(client_for, app, gh, [item(external_id="o/r#12", title="feat: cards", url=PR_URL,
                                          epic_key="DEMO-E1")], source="github")
    task = await repo.first("select t.* from tasks t join items i on i.id = t.origin_item_id "
                            "where i.external_id = 'o/r#12'")
    assert text(task) == (None, f"Created from {PR_URL}", AUTO_DONE_WHEN)
    return app, repo, gh, issues, task["key"]


async def pr_made(repo):
    return await repo.first("select t.* from tasks t join items i on i.id = t.origin_item_id "
                            "where i.external_id = 'o/r#12'")


async def test_a_task_made_from_a_pr_takes_its_linked_issues_text(make_app, client_for):
    app, repo, gh, issues, key = await pr_task(make_app, client_for)
    r = await post(client_for, app, issues, [issue(task_key=key, own_task=False)], source="github-issues")
    assert r.status_code == 200 and r.json()["linked_task"] == 1, r.text
    task = await pr_made(repo)
    assert text(task) == ("Cards get the source text.",
                          "Owner, 14 Dec 2026: \"cards are empty\".\n\nCards get the source text. Then more.",
                          "a card shows it; tests pass.")
    assert task["text_from_source"] == 1
    ev = await repo.query("select payload from events where subject_type = 'task' and kind = 'task.updated'")
    assert [json.loads(e["payload"])["from_source"] for e in ev] == ["github-issues:o/r#8"]
    # It follows the issue as a task made from the issue does.
    await post(client_for, app, issues, [issue(task_key=key, own_task=False, body="New words.", last_activity_at=T2)],
               source="github-issues")
    assert (await pr_made(repo))["description"] == "New words."
    # The PR's own syncs carry no text and leave it.
    await post(client_for, app, gh, [item(external_id="o/r#12", title="feat: cards", url=PR_URL, epic_key="DEMO-E1",
                                          last_activity_at=T3)], source="github")
    assert (await pr_made(repo))["description"] == "New words."


async def test_a_pr_task_with_two_linked_issues_follows_the_oldest_link(make_app, client_for):
    app, repo, gh, issues, key = await pr_task(make_app, client_for)
    await post(client_for, app, issues, [issue(task_key=key, own_task=False)], source="github-issues")
    await post(client_for, app, issues, [issue(external_id="o/r#9", url=URL[:-1] + "9", task_key=key, own_task=False,
                                               body="Other issue.\n\nDone when: other.")], source="github-issues")
    assert (await pr_made(repo))["goal"] == "Cards get the source text."


async def test_a_person_edit_stops_a_pr_task_following_its_issue(make_app, client_for):
    app, repo, gh, issues, key = await pr_task(make_app, client_for)
    await post(client_for, app, issues, [issue(task_key=key, own_task=False)], source="github-issues")
    person = bearer(await add_token(repo, name="person", scopes="read,write,human"))
    async with client_for(app) as c:
        r = await c.patch(f"/api/tasks/{key}", json={"done_when": "My criteria."}, headers=person)
        assert r.status_code == 200, r.text
    await post(client_for, app, issues, [issue(task_key=key, own_task=False, body="Rewritten.", last_activity_at=T2)],
               source="github-issues")
    task = await pr_made(repo)
    assert (task["done_when"], task["description"], task["text_from_source"]) == (
        "My criteria.", "Owner, 14 Dec 2026: \"cards are empty\".\n\nCards get the source text. Then more.", 0)
    # The page says the text no longer follows its issue (the item it followed), not the pull request.
    async with client_for(app) as c:
        out = (await c.get(f"/api/tasks/{key}", headers=person)).json()
    assert out["stopped_following_source"]["item"]["external_id"] == "o/r#8"


def pr(**over):
    return item(**{**dict(external_id="o/r#12", title="feat: cards", url=PR_URL, epic_key="DEMO-E1",
                          body="## What\n\nShows the text on cards. More.\n\n- [x] screenshots attached",
                          last_activity_at=T2), **over})


async def test_a_pr_task_that_holds_only_the_stub_takes_the_prs_own_text(make_app, client_for):
    app, repo, gh, issues, key = await pr_task(make_app, client_for)
    await post(client_for, app, gh, [pr()], source="github")
    task = await pr_made(repo)
    # A pull request's checklist is its review steps, not the task's done when.
    assert text(task) == ("Shows the text on cards.",
                          "## What\n\nShows the text on cards. More.\n\n- [x] screenshots attached", AUTO_DONE_WHEN)
    assert task["text_from_source"] == 1


async def test_a_new_pr_task_starts_with_the_prs_own_text(make_app, client_for):
    app, repo, gh = await app_for(make_app, client_for, source="github")
    await post(client_for, app, gh, [pr()], source="github")
    task = await pr_made(repo)
    assert (task["goal"], task["done_when"], task["text_from_source"]) == ("Shows the text on cards.", AUTO_DONE_WHEN, 1)


async def test_a_linked_issues_text_wins_over_the_prs_own(make_app, client_for):
    """The issue says what the work is for. Whichever syncs last, the two never take turns."""
    app, repo, gh, issues, key = await pr_task(make_app, client_for)
    await post(client_for, app, gh, [pr()], source="github")
    await post(client_for, app, issues, [issue(task_key=key, own_task=False)], source="github-issues")
    assert (await pr_made(repo))["goal"] == "Cards get the source text."
    await post(client_for, app, gh, [pr(body="Other words.", last_activity_at=T3)], source="github")
    task = await pr_made(repo)
    assert (task["goal"], task["done_when"]) == ("Cards get the source text.", "a card shows it; tests pass.")
    # A person's edit stops it, and the page names the issue it followed.
    person = bearer(await add_token(repo, name="person", scopes="read,write,human"))
    async with client_for(app) as c:
        assert (await c.patch(f"/api/tasks/{key}", json={"goal": "Mine."}, headers=person)).status_code == 200
        out = (await c.get(f"/api/tasks/{key}", headers=person)).json()
    assert out["stopped_following_source"]["item"]["external_id"] == "o/r#8"


async def test_a_linked_issue_without_text_leaves_the_prs_own(make_app, client_for):
    app, repo, gh, issues, key = await pr_task(make_app, client_for)
    await post(client_for, app, issues, [issue(task_key=key, own_task=False, body=" ")], source="github-issues")
    await post(client_for, app, gh, [pr()], source="github")
    assert (await pr_made(repo))["goal"] == "Shows the text on cards."


async def test_a_paperclip_task_that_holds_only_the_stub_takes_the_issues_text(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for, source="paperclip")
    bare = item(external_id="OPS-1", title="Uploads", url="https://paperclip.example.test/issues/OPS-1",
                project_key="DEMO", own_task=True)
    await post(client_for, app, t, [bare], source="paperclip")
    assert (await task_of(repo, "OPS-1"))["description"].startswith("Created from ")
    await post(client_for, app, t, [{**bare, "body": "Uploads time out.\n\nDone when: they retry."}], source="paperclip")
    task = await task_of(repo, "OPS-1")
    assert text(task) == ("Uploads time out.", "Uploads time out.", "they retry.")
    # A later payload without text keeps it.
    await post(client_for, app, t, [{**bare, "last_activity_at": T3}], source="paperclip")
    assert (await task_of(repo, "OPS-1"))["goal"] == "Uploads time out."


async def test_an_issue_linked_to_a_task_made_from_another_issue_changes_nothing(make_app, client_for):
    """Only a task made from a pull request takes a linked issue's text."""
    app, repo, t = await app_for(make_app, client_for)
    await post(client_for, app, t, [issue()], source="github-issues")
    key = (await task_of(repo, "o/r#8"))["key"]
    await post(client_for, app, t, [issue(external_id="o/r#9", url=URL[:-1] + "9", task_key=key, own_task=False,
                                          body="Other issue.\n\nDone when: other.")], source="github-issues")
    task = await repo.first("select * from tasks where key = ?", (key,))
    assert task["goal"] == "Cards get the source text."
