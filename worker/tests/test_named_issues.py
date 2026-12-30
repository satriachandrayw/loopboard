"""A pull request whose title names a tracker's issue ends on that issue's task (loopboard#110)."""
import json

import pytest

from loopboard import autofile, named_issues, reads
from loopboard.title_keys import keys_of, other_work
from tests.test_auth import add_token
from tests.test_ingest import post
from tests.test_reads import NOW, mk_epic, mk_item, mk_task

TITLE = "fix(OPS-3): redraw the size guide after a wrong tap"


async def pair(repo, title=TITLE, *, issue_first=False, ext="OPS-3", other="DEMO", cat="review", **kw):
    """A pull request and an issue, each on its own task; the first made is the older one. Returns (pull request's task, issue's task)."""
    e = await repo.first("select id from epics where key = 'DEMO-E1'")
    e = e["id"] if e else await mk_epic(repo)
    e2 = e if other == "DEMO" else await mk_epic(repo, key=f"{other}-E1", project=other)
    out = {}
    for n, side in enumerate(("issue", "pr") if issue_first else ("pr", "issue")):
        t = await mk_task(repo, epic_id=e2 if side == "issue" else e, summary=side)
        await repo.execute("update tasks set created_at = ? where id = ?", (NOW - 9000 + n * 60 + t, t))
        i = await mk_item(repo, ext if side == "issue" else f"acme/app#{t}", e2 if side == "issue" else e, task_id=t, title="Size guide" if side == "issue" else title,
                          source="paperclip" if side == "issue" else "github", cat="in_progress" if side == "issue" else cat, **(kw if side == "pr" else {}))
        await repo.execute("update items set project_id = (select project_id from tasks where id = ?) where id = ?", (t, i))
        await repo.execute("update tasks set origin_item_id = ? where id = ?", (i, t))
        out[side] = t
    return out["pr"], out["issue"]


async def run(repo, mode="auto", now=NOW):
    return await named_issues.settle(repo, now=now, mode=mode)


async def at(repo):
    return {r["external_id"]: r["task_id"] for r in await repo.query("select external_id, task_id from items")}


async def rows(repo, state="open"):
    return [(r["subject_type"], r["subject_id"], r["target_id"], json.loads(r["reasons"])[-1])
            for r in await repo.query("select * from filing_suggestions where state = ? order by subject_id, rank", (state,))]


@pytest.mark.parametrize("issue_first", [True, False])
async def test_the_two_end_on_the_older_task_with_an_undo(repo, issue_first):
    pr, issue = await pair(repo, issue_first=issue_first)
    old, new = (issue, pr) if issue_first else (pr, issue)
    before = await at(repo)
    assert (await run(repo))["joined"] == 1
    assert set((await at(repo)).values()) == {old}
    gone = await repo.first("select status, merged_into from tasks where id = ?", (new,))
    assert (gone["status"], gone["merged_into"]) == ("canceled", old)
    (rec,) = await repo.query("select * from filing_suggestions")
    assert (rec["state"], rec["subject_id"], rec["target_id"]) == ("auto", new, old) and "names OPS-3 in its title" in rec["reasons"]
    listed = (await autofile.suggestions(repo, now=NOW))["auto"]
    assert [a["id"] for a in listed] == [rec["id"]]
    assert (await run(repo)) == {"mode": "auto", "joined": 0, "suggested": 0}
    await autofile.undo(repo, suggestion_id=rec["id"], actor="owner", now=NOW + 1)
    assert await at(repo) == before
    assert (await run(repo, now=NOW + 60))["joined"] == 0 and await at(repo) == before and await rows(repo) == []  # his Undo is final


@pytest.mark.parametrize("title, why", [
    ("fix: sizes (OPS-3, OPS-4)", "the title names two issues"), ("fix(OPS-3): sizes, OPS-99", "the title names two issues"),
    ("feat: sizes after OPS-3", "may only refer to OPS-3"), ("Revert \"fix(OPS-3): sizes\"", "may only refer to OPS-3"),
    ("feat: follow-up to OPS-3", "may only refer to OPS-3"), ("feat: part 2 of OPS-3", "may only refer to OPS-3")])
async def test_a_doubt_is_suggested_and_not_joined(repo, title, why):
    pr, issue = await pair(repo, title)
    before = await at(repo)
    assert (await run(repo))["joined"] == 0 and await at(repo) == before
    (s,) = await rows(repo)
    assert s[:3] == ("task", issue, pr) and why in s[3]
    assert [t["target_key"] for t in (await autofile.suggestions(repo, now=NOW))["tasks"]] == ["DEMO-1"]


async def test_two_issues_of_the_board_are_two_choices(repo):
    pr, one = await pair(repo, "fix: sizes (OPS-3 and OPS-4)")
    two = await mk_task(repo, epic_id=1, summary="Other")
    await mk_item(repo, "OPS-4", 1, source="paperclip", task_id=two)
    await repo.execute("update tasks set created_at = ? where id = ?", (NOW, two))
    await run(repo)
    assert {s[1:3] for s in await rows(repo)} == {(one, pr), (two, pr)}


async def test_two_projects_are_suggested_and_one_tap_moves_and_merges(repo):
    pr, issue = await pair(repo, other="SHOP")
    before, keys = await at(repo), await repo.query("select id, key, project_id from tasks order by id")
    assert (await run(repo))["joined"] == 0 and await at(repo) == before
    (s,) = await rows(repo)
    assert s[:3] == ("task", issue, pr) and "two projects, DEMO and SHOP" in s[3]
    sid = (await repo.first("select id from filing_suggestions"))["id"]
    await autofile.accept(repo, suggestion_id=sid, actor="owner", now=NOW + 1)
    assert set((await at(repo)).values()) == {pr}
    assert (await run(repo, now=NOW + 2))["suggested"] == 0
    await autofile.undo(repo, suggestion_id=sid, actor="owner", now=NOW + 3)
    assert await at(repo) == before and await repo.query("select id, key, project_id from tasks order by id") == keys
    assert (await run(repo, now=NOW + 60))["suggested"] == 0


async def test_not_this_is_final(repo):
    await pair(repo, other="SHOP")
    await run(repo)
    await autofile.dismiss(repo, suggestion_id=1, actor="owner", now=NOW)
    await run(repo, now=NOW + 60)
    assert await rows(repo) == []


async def test_a_suggestion_goes_when_the_title_stops_naming_it(repo):
    await pair(repo, "feat: sizes after OPS-3")
    await run(repo)
    await repo.execute("update items set title = 'feat: sizes' where source = 'github'")
    await run(repo)
    assert await rows(repo) == []


async def test_the_filing_rule_leaves_its_suggestions_and_the_other_way_round(repo):
    await pair(repo, "feat: sizes after OPS-3")
    await run(repo)
    want = await rows(repo)
    await autofile.run(repo, now=NOW, mode="auto")
    assert await rows(repo) == want
    await repo.execute("insert into filing_suggestions(subject_type, subject_id, target_type, target_id, score, rank, reasons, state, created_at, updated_at, by_reader) "
                       "values ('task', 1, 'task', 2, 0.8, 1, '[\"the reader\"]', 'open', 1, 1, 1)")
    await run(repo)
    assert len(await rows(repo)) == 2  # the reader's own row is not this rule's to take back


async def test_only_what_the_title_says_counts(repo):
    """An issue that names another issue, or a pull request whose text does, joins nothing."""
    pr, issue = await pair(repo, "fix: sizes")
    await repo.execute("update items set title = 'Review PR #1 (OPS-3)', external_id = 'OPS-4' where source = 'paperclip'")
    await repo.execute("update items set body = 'For OPS-4' where source = 'github'")
    assert await run(repo) == {"mode": "auto", "joined": 0, "suggested": 0}


async def test_the_key_its_connector_split_off_counts(repo):
    pr, _ = await pair(repo, "redraw the sizes")
    await repo.execute("update items set named_key = 'OPS-3' where source = 'github'")
    assert (await run(repo))["joined"] == 1


async def mine_has(repo, pr, ext, source, title="x"):
    await mk_item(repo, ext, 1, source=source, task_id=pr, title=title)


@pytest.mark.parametrize("what", ["issue", "pull request", "request", "confirmed", "task"])
async def test_a_task_that_is_other_work_is_not_merged_away(repo, what):
    pr, issue = await pair(repo, "fix(OPS-3): sizes (DEMO-3)" if what == "task" else TITLE)
    if what == "issue":
        await mine_has(repo, pr, "OPS-8", "paperclip")
    elif what == "pull request":
        await mine_has(repo, pr, "acme/app#77", "github", "fix(OPS-8): colours")
    elif what == "request":
        await mine_has(repo, pr, "acme/app#5", "github-issues")
        await mine_has(repo, issue, "acme/app#6", "github-issues")
    elif what == "confirmed":
        await repo.execute("update tasks set status = 'done', done_confirmed_at = 1, done_over_links_at = 1 where id = ?", (issue,))
    else:
        assert await mk_task(repo, epic_id=1, summary="A third task") == 3
    assert await run(repo) == {"mode": "auto", "joined": 0, "suggested": 1}


async def test_its_own_request_beside_the_pull_request_is_the_same_work(repo):
    pr, _ = await pair(repo, "fix(OPS-3): sizes (DEMO-1)")  # and naming the task it is on is no doubt
    await mine_has(repo, pr, "acme/app#5", "github-issues")
    assert (await run(repo))["joined"] == 1


async def test_two_pull_requests_of_one_issue_both_come(repo):
    await pair(repo)
    e = 1
    t = await mk_task(repo, epic_id=e, summary="second")
    await mk_item(repo, "acme/app#50", e, source="github", task_id=t, title="fix(OPS-3): and the footer", cat="review")
    await run(repo)
    await run(repo, now=NOW + 900)
    assert len(set((await at(repo)).values())) == 1


async def test_two_open_questions_stay_a_suggestion(repo):
    pr, issue = await pair(repo)
    await repo.execute("update tasks set question = 'Which?', answer_how = 'say', waiting_on = 'human:owner'")
    assert await run(repo) == {"mode": "auto", "joined": 0, "suggested": 1}
    assert "each ask a question" in (await rows(repo))[0][3]


async def test_an_unfiled_pull_request_joins_or_is_suggested(repo):
    _, issue = await pair(repo)
    await repo.execute("update items set task_id = null, epic_id = null, filing = 'unfiled' where source = 'github'")
    assert (await run(repo))["joined"] == 1 and set((await at(repo)).values()) == {issue}
    rec = await repo.first("select id, subject_type from filing_suggestions where state = 'auto'")
    assert rec["subject_type"] == "item"
    await autofile.undo(repo, suggestion_id=rec["id"], actor="owner", now=NOW + 1)
    assert (await run(repo, now=NOW + 60)) == {"mode": "auto", "joined": 0, "suggested": 0}


@pytest.mark.parametrize("mode, joined, suggested", [("off", 0, 0), (None, 0, 0), ("suggest", 0, 1)])
async def test_the_switch(repo, mode, joined, suggested):
    await pair(repo)
    before = await at(repo)
    for _ in range(2):
        out = await run(repo, mode)
        assert (out.get("joined", 0), out.get("suggested", 0)) == (joined, suggested) and await at(repo) == before
    assert len(await rows(repo)) == suggested


async def test_an_old_merged_or_closed_pull_request_stays(repo):
    await pair(repo, cat="review", merged=NOW - 20 * 86400, last=NOW - 20 * 86400)
    assert (await run(repo))["joined"] == 0
    await repo.execute("update items set merged_at = null, status_category = 'canceled', last_activity_at = ? where source = 'github'", (NOW,))
    assert (await run(repo))["joined"] == 0


async def test_at_ingest_a_title_that_names_two_issues_is_filed_to_none(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW + 1000)
    await mk_epic(repo)
    for n in (3, 4):
        await mk_task(repo, epic_id=1, summary=f"Issue {n}", refs=json.dumps([f"OPS-{n}"]))

    def pr(n, title):
        return {"external_id": f"acme/app#{n}", "title": title, "status_category": "review", "waiting_on": "human:owner", "last_activity_at": "2026-11-12T10:00:00Z", "project_key": "DEMO"}
    tok = await add_token(repo, name="gh", scopes="ingest", source="github")
    r = await post(client_for, app, tok, [pr(1, "fix(OPS-3): a"), pr(2, "fix: b (OPS-3, OPS-4)"), pr(3, "feat: c after OPS-3")], source="github")
    assert r.status_code == 200, r.text
    assert await at(repo) == {"acme/app#1": 1, "acme/app#2": None, "acme/app#3": None}


def test_what_a_title_names():
    assert keys_of({"title": "fix(OPS-3): x (LOOPBOARD-E10) UTF-8", "named_key": "SHOP-1"}) == ["SHOP-1", "OPS-3", "UTF-8"]
    for title in ("fix(OPS-3): x", "OPS-3: x", "x (OPS-3)", "feat: fixes OPS-3", "x for OPS-3", "after OPS-3: x (OPS-3)"):
        assert not other_work({"title": title}, "OPS-3"), title
    for title in ("x, blocked by OPS-3", "x (follow up on OPS-3)", "x (see issue OPS-3)", "revert: x (OPS-3)", "prep for OPS-3"):
        assert other_work({"title": title}, "OPS-3"), title
