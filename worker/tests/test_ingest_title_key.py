"""F3: one Loopboard key of the item's own project anywhere in its title files the item
(docs/design-lifecycle-connectors.md, Part 2)."""
from tests.test_ingest import T2, item, mk_epic, post, row, setup
from tests.test_reads import mk_task


def pr(ext="acme/app#7", **over):
    d = dict(external_id=ext, project_key="DEMO", status_category="review", waiting_on="human:owner")
    d.update(over)
    return item(**d)


async def gh_app(make_app, client_for):
    app, repo, t = await setup(make_app, client_for, source="github")
    await mk_epic(repo)  # project DEMO, epic DEMO-E1
    for _ in range(3):
        await mk_task(repo, epic_id=1)  # DEMO-1 .. DEMO-3
    return app, repo, t


async def task_key(repo, ext="acme/app#7"):
    r = await repo.first("select t.key from tasks t join items i on i.task_id = t.id where i.external_id = ?", (ext,))
    return r and r["key"]


async def ingest(client_for, app, t, items):
    r = await post(client_for, app, t, items, source="github")
    assert r.status_code == 200, r.text
    return r.json()


async def test_task_key_in_conventional_scope_links(make_app, client_for):
    app, repo, t = await gh_app(make_app, client_for)
    body = await ingest(client_for, app, t, [pr(title="fix(DEMO-3): x")])
    assert (body["title_key_links"], body["linked_task"]) == (1, 1)
    assert await task_key(repo) == "DEMO-3"
    assert (await row(repo, "acme/app#7"))["filing"] == "epic"


async def test_epic_key_in_trailing_parens_makes_task(make_app, client_for):
    app, repo, t = await gh_app(make_app, client_for)
    await mk_epic(repo, "DEMO-E2")
    body = await ingest(client_for, app, t, [pr(title="feat: x (DEMO-E2)")])
    assert (body["title_key_links"], body["auto_tasks"]) == (1, 1)
    task = await repo.first("select t.key, e.key as epic from tasks t join epics e on e.id = t.epic_id "
                            "join items i on i.task_id = t.id where i.external_id = 'acme/app#7'")
    assert (task["key"], task["epic"]) == ("DEMO-4", "DEMO-E2")


async def test_title_key_needs_exactly_one_own_project_key(make_app, client_for):
    app, repo, t = await gh_app(make_app, client_for)
    await mk_epic(repo, "OTHER-E1", "OTHER")
    await mk_task(repo, project_id=2)  # OTHER-1
    titles = {"acme/app#1": "x DEMO-3 DEMO-2", "acme/app#2": "x OTHER-1", "acme/app#3": "xDEMO-3",
              "acme/app#4": "DEMO-3x", "acme/app#5": "fix DEMO-3_old", "acme/app#6": "demo-3 lower"}
    body = await ingest(client_for, app, t, [pr(ext, title=title) for ext, title in titles.items()])
    assert body["title_key_links"] == 0 and body["linked_task"] == 0
    for ext in titles:
        assert (await row(repo, ext))["filing"] == "unfiled", ext
    # Another project's key next to its own one does not count against it; a repeat is one key.
    body = await ingest(client_for, app, t, [pr("acme/app#8", title="OTHER-1 then DEMO-2"),
                                             pr("acme/app#9", title="DEMO-2: x (DEMO-2)")])
    assert body["title_key_links"] == 2
    assert await task_key(repo, "acme/app#8") == await task_key(repo, "acme/app#9") == "DEMO-2"


async def test_unknown_or_canceled_single_key_is_counted_not_linked(make_app, client_for):
    app, repo, t = await gh_app(make_app, client_for)
    await repo.execute("update tasks set status = 'canceled' where key = 'DEMO-2'")
    body = await ingest(client_for, app, t, [pr("acme/app#1", title="fix(DEMO-99): x"),
                                             pr("acme/app#2", title="fix(DEMO-2): x"),
                                             pr("acme/app#3", title="feat(DEMO-E9): x")])
    assert (body["title_key_links"], body["unknown_task"], body["unknown_epic"]) == (0, 2, 1)
    for ext in ("acme/app#1", "acme/app#2", "acme/app#3"):
        assert (await row(repo, ext))["filing"] == "unfiled"


async def test_merged_away_title_key_resolves_to_survivor(make_app, client_for):
    app, repo, t = await gh_app(make_app, client_for)
    await repo.execute("update tasks set status = 'canceled', merged_into = (select id from tasks where key = 'DEMO-1') "
                       "where key = 'DEMO-3'")
    body = await ingest(client_for, app, t, [pr(title="fix(DEMO-3): x")])
    assert body["title_key_links"] == 1 and await task_key(repo) == "DEMO-1"


async def test_title_key_never_refiles(make_app, client_for):
    app, repo, t = await gh_app(make_app, client_for)
    await ingest(client_for, app, t, [pr(title="x")])
    await repo.execute("update items set filing = 'standalone', task_id = (select id from tasks where key = 'DEMO-1') "
                       "where external_id = 'acme/app#7'")
    body = await ingest(client_for, app, t, [pr(title="fix(DEMO-3): x", last_activity_at=T2)])
    assert body["title_key_links"] == 0 and await task_key(repo) == "DEMO-1"
    await repo.execute("update items set filing = 'ignored', task_id = null where external_id = 'acme/app#7'")
    body = await ingest(client_for, app, t, [pr(title="fix(DEMO-2): x", last_activity_at="2026-11-12T11:00:00+07:00")])
    assert body["title_key_links"] == 0 and (await row(repo, "acme/app#7"))["filing"] == "ignored"


async def test_unfiled_item_files_once_its_title_gains_a_key(make_app, client_for):
    app, repo, t = await gh_app(make_app, client_for)
    await ingest(client_for, app, t, [pr(title="x")])
    body = await ingest(client_for, app, t, [pr(title="fix(DEMO-3): x", last_activity_at=T2)])
    assert body["title_key_links"] == 1 and await task_key(repo) == "DEMO-3"
    (e,) = await repo.query("select payload from events where kind = 'item.filed'")
    assert '"task_key": "DEMO-3"' in e["payload"]


async def test_prefix_still_wins(make_app, client_for):
    app, repo, t = await gh_app(make_app, client_for)
    # The connector strips "[DEMO-1] " into task_key; the rest of the title names DEMO-3.
    body = await ingest(client_for, app, t, [pr(title="fix(DEMO-3)", task_key="DEMO-1")])
    assert (body["title_key_links"], body["linked_task"]) == (0, 1)
    assert await task_key(repo) == "DEMO-1"


async def test_title_ref_wins_over_title_key(make_app, client_for):
    app, repo, t = await gh_app(make_app, client_for)
    await repo.execute("update tasks set refs = '[\"OPS-88\"]' where key = 'DEMO-1'")
    body = await ingest(client_for, app, t, [pr(title="fix(OPS-88): x DEMO-3")])
    assert body["title_key_links"] == 0 and await task_key(repo) == "DEMO-1"


async def test_asks_skip_title_key(make_app, client_for):
    app, repo, t = await setup(make_app, client_for, source="asks")
    await mk_epic(repo)
    await mk_task(repo, epic_id=1)
    r = await post(client_for, app, t, [item(title="About DEMO-1", project_key="DEMO", question="Ship DEMO-1?",
                                             answer_how="reply", reply_code="D-1")], source="asks")
    assert r.status_code == 200, r.text
    assert (r.json()["title_key_links"], r.json()["ask_tasks"]) == (0, 1)
    assert await task_key(repo, "a") == "DEMO-2"


async def test_plain_items_report_zero_title_key_links(make_app, client_for):
    app, repo, t = await gh_app(make_app, client_for)
    body = await ingest(client_for, app, t, [pr(title="chore: bump deps")])
    assert body["title_key_links"] == 0 and (await row(repo, "acme/app#7"))["filing"] == "unfiled"
