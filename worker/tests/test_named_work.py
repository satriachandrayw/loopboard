"""One clock for stalled and forgotten (loopboard#68): work that names a task's GitHub issue in its title counts as work on
the task, whichever task it is filed on, and an issue nobody has started reads Not started everywhere, never forgotten."""
import pytest

from loopboard import reads
from loopboard.db import Repo
from loopboard.reads import LINKS_SQL
from tests.fakes.d1 import FakeD1
from tests.test_reads import H, NOW, mk_epic, mk_item, mk_task
from tests.test_untouched_tasks import DAY, mk_issue, view

OLD = NOW - 30 * DAY
LATER = NOW - 20 * DAY
FRESH = NOW - DAY


async def project(repo, key="DEMO"):
    row = await repo.first("select id from projects where key = ?", (key,))
    return row["id"] if row else await repo.execute(
        "insert into projects(key, name, created_at) values (?, ?, 1)", (key, key))


async def issue(repo, ext="acme/app#7", *, pid=None, **kw):
    """A task made from an untriaged issue, idle for 30 days, filed in a project (as ingest files one)."""
    pid = pid or await project(repo)
    key = await mk_issue(repo, ext, task=await mk_task(repo, project_id=pid, last=OLD, waiting_on="agent:triager",
                                                       owner="github-issues"), **kw)
    await repo.execute("update tasks set created_at = last_activity_at where key = ?", (key,))
    await repo.execute("update items set project_id = ? where external_id = ?", (pid, ext))
    return key


async def work(repo, title, ext="acme/app#8", *, source="github", cat="review", last=LATER, pid=None, **kw):
    return await mk_item(repo, ext, None, cat, source=source, title=title, last=last,
                         project_id=pid or await project(repo), **kw)


async def forgotten(repo):
    out = await reads.project_status(repo, project_key="DEMO", now=NOW)
    return {t["key"]: t["last_at"] for g in out["forgotten"] for t in g["tasks"]}, {t["key"] for t in out["not_started"]}


# --- 1. work that names the issue ---

async def test_an_unfiled_pull_request_that_names_the_issue_is_work_on_its_task(repo):
    key = await issue(repo)
    await work(repo, "ci: unblock the local run (#7)", merged=LATER, live=LATER)
    v = await view(repo, key)
    assert v["last_activity_at"] == v["waiting_since"] == LATER
    # somebody worked on it: not "nobody has taken it", and quiet since then reads stalled and forgotten alike
    assert "not_started" not in v and v["stalled"] is True
    assert await forgotten(repo) == ({key: LATER}, set())
    # planned work of an open epic, so the Stalled screen lists it, and not in its fold of issues nobody started
    await repo.execute("update tasks set goal = 'g', epic_id = ?", (await mk_epic(repo, last=OLD),))
    row = next(r for r in await reads.stalled(repo, now=NOW) if r["ref"] == key)
    assert "untouched" not in row and row["waiting_since"] == LATER


async def test_fresh_named_work_is_neither_stalled_nor_forgotten(repo):
    key = await issue(repo)
    await work(repo, "feat: slice 2 (#7)", last=FRESH)
    v = await view(repo, key)
    assert (v["last_activity_at"], v["stalled"]) == (FRESH, False)
    assert await forgotten(repo) == ({}, {key})


async def test_work_filed_on_another_task_counts_too(repo):
    key = await issue(repo)
    await work(repo, "feat(#7): upload box", "bot#1", source="orca", cat="in_progress", last=FRESH, filing="standalone")
    assert (await view(repo, key))["last_activity_at"] == FRESH


@pytest.mark.parametrize("title, ext, source, kw", [
    ("fix: something else (#70)", "acme/app#8", "github", {}),
    ("fix: no issue named", "acme/app#8", "github", {}),
    ("fix: 7 things", "acme/app#8", "github", {}),
    ("Rebase #7 after #9", "acme/app#8", "github", {}),  # several numbers: which one it works on is a guess
    ("Check other#7", "bot#1", "orca", {}),  # another repo's issue, named in full
    ("fix: same number, other repo (#7)", "acme/site#8", "github", {}),
    ("fix: closed unmerged (#7)", "acme/app#8", "github", {"cat": "canceled"}),
    ("fix: ignored (#7)", "acme/app#8", "github", {"filing": "ignored"}),
    ("Merge the fix for #7?", "D-1", "hermes-asks", {"cat": "done"}),  # a question is no work
    ("Follow-up of #7", "acme/app#8", "github-issues", {"cat": "backlog"}),  # nor is another issue
    ("A lost check on #7", "sig-1", "hermes-threads", {"cat": "todo"}),
])
async def test_what_does_not_name_it_as_work(repo, title, ext, source, kw):
    key = await issue(repo)
    await work(repo, title, ext, source=source, **{"last": FRESH, **kw})
    v = await view(repo, key)
    assert v["not_started"] is True and v["last_activity_at"] == OLD


async def test_named_work_of_another_project_does_not_count(repo):
    key = await issue(repo)
    await work(repo, "card: do #7", "c1", source="kanban", last=FRESH, pid=await project(repo, "OTHER"))
    assert (await view(repo, key))["last_activity_at"] == OLD


async def test_a_card_counts_only_when_one_issue_of_the_project_has_the_number(repo):
    """A pull request names an issue of its own repo; a card names no repo, so with two repos it could be either."""
    key = await issue(repo)
    await work(repo, "card: do #7", "c1", source="kanban", cat="done")
    assert (await view(repo, key))["last_activity_at"] == LATER
    other = await issue(repo, "acme/site#7")
    assert [(await view(repo, k))["last_activity_at"] for k in (key, other)] == [OLD, OLD]
    await work(repo, "fix: it (#7)", "acme/site#9", last=FRESH)
    assert [(await view(repo, k))["last_activity_at"] for k in (key, other)] == [OLD, FRESH]


async def test_an_epic_moves_with_its_named_work(repo):
    e = await mk_epic(repo, last=OLD, waiting_on="agent:a")
    key = await issue(repo)
    await repo.execute("update tasks set epic_id = ? where key = ?", (e, key))
    assert (await reads.epic_detail(repo, key="DEMO-E1", now=NOW))["epic"]["stalled"] is True
    await work(repo, "feat: slice 2 (#7)", last=NOW - H)
    card = (await reads.epic_detail(repo, key="DEMO-E1", now=NOW))["epic"]
    assert (card["stalled"], card["waiting_since"]) == (False, NOW - H)


def test_the_named_work_lookup_searches_its_indexes():
    db = FakeD1()
    db.apply_migrations()
    p = " | ".join(r["detail"] for r in db._conn.execute("explain query plan " + LINKS_SQL))
    assert "SEARCH w USING INDEX items_named_issue (project_id=? AND <expr>=?)" in p, p
    assert "SEARCH o USING INDEX items_issue_number (project_id=? AND <expr>=?)" in p, p
    assert "SCAN w" not in p and "SCAN o" not in p, p


async def test_0028_keeps_rows():
    db = FakeD1()
    db.apply_migrations(upto="0027_real_work_clock.sql")
    repo = Repo(db)
    await issue(repo)
    await work(repo, "ci: unblock (#7)")
    before = await repo.query("select * from items order by id")
    db.apply_migrations(upto="0028_named_issue_indexes.sql")
    assert await repo.query("select * from items order by id") == before


# --- 2. nobody has started it ---

async def test_an_issue_nobody_started_is_not_started_never_forgotten(repo):
    key = await issue(repo)
    assert (await view(repo, key))["not_started"] is True
    assert await forgotten(repo) == ({}, {key})
    # taken and then left alone, it is forgotten
    await repo.execute("update tasks set waiting_on = 'agent:builder' where key = ?", (key,))
    assert await forgotten(repo) == ({key: OLD}, set())


async def test_the_epic_page_has_no_no_progress_line_for_it(repo):
    e = await mk_epic(repo, last=OLD, waiting_on="agent:a")
    key = await issue(repo)
    await repo.execute("update tasks set epic_id = ? where key = ?", (e, key))
    t, = (await reads.epic_detail(repo, key="DEMO-E1", now=NOW))["tasks"]
    assert t["not_started"] is True and "no_progress_since" not in t


# --- 3. the task's own real work ---

async def test_forgotten_reads_the_stalled_clock(repo):
    """A status change, an answer or a note moves the stalled clock (loopboard#64), so it is a move here too."""
    t = await mk_task(repo, project_id=await project(repo), status="in_progress", last=LATER)
    await repo.execute("update tasks set created_at = ? where id = ?", (OLD, t))
    assert await forgotten(repo) == ({"DEMO-1": LATER}, set())
    await repo.execute("update tasks set last_activity_at = ? where id = ?", (FRESH, t))
    assert (await view(repo, "DEMO-1"))["stalled"] is False
    assert (await forgotten(repo))[0] == {}
