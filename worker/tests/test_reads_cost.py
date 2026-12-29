"""What the Inbox reads cost (Needs you, Stalled, Board), and proof that cutting the cost left their output
unchanged: tests/data/reads_golden.json holds the responses the code before the cut gave on `seed()` (its board cards
follow the epic column rule of issue #69 since)."""
import json
import os
from pathlib import Path

from loopboard import reads
from loopboard.db import Repo
from loopboard.model import DAY
from tests.fakes.d1 import FakeD1
from tests.test_auth import add_token, bearer
from tests.test_reads import NOW, mk_epic, mk_item, mk_task
from tests.test_reads_decisions import mk_decision, mk_event
from tests.screen import as_before

GOLDEN = Path(__file__).parent / "data" / "reads_golden.json"
H = 3600


class CountingD1(FakeD1):
    """FakeD1 that logs each statement it runs with the number of rows it returned."""

    def __init__(self):
        super().__init__()
        self.log: list[tuple[str, int]] = []

    def _run_one(self, stmt):
        res = super()._run_one(stmt)
        self.log.append((stmt.sql, len(res.results._rows)))
        return res

    def rows(self, needle=""):
        return sum(n for sql, n in self.log if needle in sql)

    def count(self, needle):
        return sum(1 for sql, _ in self.log if needle in sql)


async def counting_repo():
    db = CountingD1()
    db.apply_migrations()
    return db, Repo(db)


async def ask_id(repo, task_id, **fields):
    sets = ", ".join(f"{k} = ?" for k in fields)
    await repo.execute(f"update tasks set {sets} where id = ?", (*fields.values(), task_id))


async def _project(repo, key, name):
    return await repo.execute("insert into projects(key,name,created_at) values(?,?,1)", (key, name))


async def seed(repo):
    """Every Needs you rule, Stalled and Board case on three projects (DEMO, SAMPLE, and EMPTY with no epics),
    with done work, hidden epics, decisions in several states and a decision with more than 20 events."""
    demo = await _project(repo, "DEMO", "Demo app")
    sample = await _project(repo, "SAMPLE", "Sample app")
    empty = await _project(repo, "EMPTY", "No epics")
    # Epics: human waits (asked, unasked, spec stage, backlog, canceled, done and hidden, done and recent),
    # an agent epic, and one in SAMPLE.
    e_ask = await mk_epic(repo, key="DEMO-E1", title="Asked", waiting_on="human:owner", last=NOW - 40 * H)
    await repo.execute("update epics set question='Approve the plan?', answer_how='Reply:', reply_code='D-1', "
                       "goal='Epic goal' where id=?", (e_ask,))
    e_unasked = await mk_epic(repo, key="DEMO-E2", title="Unasked", waiting_on="human:owner", last=NOW - 3 * H)
    e_spec = await mk_epic(repo, key="DEMO-E3", title="Spec", stage="spec", waiting_on="human:owner",
                           last=NOW - 5 * H)
    e_backlog = await mk_epic(repo, key="DEMO-E4", title="Parked", manual="backlog", board="backlog",
                              waiting_on="human:owner", last=NOW - 9 * DAY)
    e_canceled = await mk_epic(repo, key="DEMO-E5", title="Dropped", manual="canceled", board="canceled",
                               waiting_on="human:owner")
    e_old = await mk_epic(repo, key="DEMO-E6", title="Shipped long ago", waiting_on="human:owner",
                          done_at=NOW - 30 * DAY, confirmed=NOW - 30 * DAY)
    e_recent = await mk_epic(repo, key="DEMO-E7", title="Shipped", waiting_on="human:owner", done_at=NOW - DAY)
    e_agent = await mk_epic(repo, key="DEMO-E8", title="Agent work", waiting_on="agent:a", last=NOW - 50 * H)
    s_epic = await mk_epic(repo, key="SAMPLE-E1", project="SAMPLE", title="Sample epic", waiting_on="human:owner",
                           last=NOW - 2 * H)
    # Unasked with nothing open: its own wait still lists, with no question recorded (issue #47; DEMO-E2's agent
    # task now holds that epic's next step).
    await mk_epic(repo, key="DEMO-E9", title="Unasked, nothing open", waiting_on="human:owner", last=NOW - 4 * H)
    await repo.execute("update epics set question='Sample go?', answer_how='Reply:', reply_code='D-9' where id=?",
                       (s_epic,))

    # DEMO-E1: a confirm task, a stored question, a later one, an open PR, a blocked card, done work.
    await mk_task(repo, epic_id=e_ask, summary="said done", status="done", last=NOW - 30 * H)
    t = t_stored = await mk_task(repo, epic_id=e_ask, summary="stored ask", waiting_on="human:owner",
                                 last=NOW - 20 * H)
    await ask_id(repo, t, question="Which plan?", answer_how="Reply:", reply_code="D-2")
    t = t_later = await mk_task(repo, epic_id=e_ask, summary="later ask", waiting_on="human:owner",
                                last=NOW - 19 * H)
    await ask_id(repo, t, question="Later?", answer_how="Reply:", reply_code="D-3", not_before=NOW + DAY)
    t = await mk_task(repo, epic_id=e_ask, summary="pr", waiting_on="human:owner", last=NOW - 18 * H)
    await mk_item(repo, "owner/sample#7", None, "review", source="github", waiting_on="human:owner", task_id=t,
                  filing="epic", project_id=demo, last=NOW - 17 * H)
    await mk_item(repo, "t_blocked", e_ask, "blocked", waiting_on="human:owner", reason="needs_input",
                  project_id=demo, last=NOW - 16 * H)
    await mk_item(repo, "t_review", e_ask, "review", waiting_on="human:owner", project_id=demo, last=NOW - 15 * H)
    await mk_item(repo, "t_done", e_ask, "done", project_id=demo, last=NOW - 14 * H)
    # Merged, not live: one on a human task without a question, one beside an open PR; one merged and live.
    t = await mk_task(repo, epic_id=e_ask, summary="merged only", waiting_on="human:owner")
    await mk_item(repo, "owner/sample#1", None, "review", source="github", merged=NOW - 300, last=NOW - 300,
                  task_id=t, filing="epic", project_id=demo, title="first change")
    t = await mk_task(repo, epic_id=e_agent, summary="merged and open", waiting_on="human:owner")
    await mk_item(repo, "owner/sample#2", None, "review", source="github", merged=NOW - 100, last=NOW - 100,
                  task_id=t, filing="epic", project_id=demo, title="second change")
    await mk_item(repo, "owner/sample#3", None, "review", source="github", waiting_on="human:owner", task_id=t,
                  filing="epic", project_id=demo, last=NOW - 90)
    await mk_item(repo, "owner/sample#4", e_agent, "review", source="github", merged=NOW - 50, live=NOW - 40,
                  project_id=demo)
    # Links that don't count: ignored, canceled; an auto-task closed at the source.
    t = await mk_task(repo, epic_id=e_agent, summary="ignored link", waiting_on="human:owner")
    await ask_id(repo, t, question="Ignored?", answer_how="Reply:")
    await mk_item(repo, "t_ignored", None, "done", filing="ignored", task_id=t, project_id=demo)
    t = await mk_task(repo, epic_id=e_agent, summary="closed at source", waiting_on="human:owner")
    i = await mk_item(repo, "owner/sample#9", None, "canceled", source="github", task_id=t, filing="epic",
                      project_id=demo)
    await repo.execute("update tasks set origin_item_id=? where id=?", (i, t))
    await ask_id(repo, t, question="Closed?", answer_how="Reply:")
    # Epics that list no task rows: canceled, hidden done, backlog (parked) with a question.
    t = await mk_task(repo, epic_id=e_canceled, summary="in canceled epic", waiting_on="human:owner")
    await ask_id(repo, t, question="Gone?", answer_how="Reply:")
    await mk_item(repo, "t_old", e_old, "done", project_id=demo, last=NOW - 30 * DAY)
    await mk_item(repo, "t_recent", e_recent, "done", project_id=demo, last=NOW - DAY)
    t = await mk_task(repo, epic_id=e_backlog, summary="parked ask", waiting_on="human:owner", last=NOW - 9 * DAY)
    await ask_id(repo, t, question="Parked?", answer_how="Reply:", reply_code="D-4")
    await mk_task(repo, epic_id=e_unasked, summary="planned", last=NOW - 10 * DAY)
    await mk_task(repo, epic_id=e_spec, summary="spec work", status="in_progress", last=NOW - 4 * H)
    # Done work with questions that must not list: all links done, and a confirmed done task.
    for n in range(6):
        t = await mk_task(repo, epic_id=e_agent, summary=f"done {n}", waiting_on="human:owner")
        await ask_id(repo, t, question=f"Done {n}?", answer_how="Reply:")
        await mk_item(repo, f"t_d{n}", None, "done", task_id=t, filing="epic", project_id=demo)
    t = await mk_task(repo, epic_id=e_agent, summary="confirmed", status="done", confirmed=NOW - H)
    await ask_id(repo, t, question="Confirmed?", answer_how="Reply:")
    # No-epic tasks: a stored question in DEMO, and in EMPTY (no epics) a question and merged work.
    t = await mk_task(repo, project_id=demo, summary="no epic", waiting_on="human:owner", last=NOW - 7 * H)
    await ask_id(repo, t, question="Standalone?", answer_how="Reply:", reply_code="D-5")
    t = await mk_task(repo, project_id=empty, summary="empty ask", waiting_on="human:owner", last=NOW - 6 * H)
    await ask_id(repo, t, question="Empty?", answer_how="Reply:", reply_code="D-6")
    await mk_item(repo, "owner/other#1", None, "review", source="github", merged=NOW - 500, last=NOW - 500,
                  task_id=t, filing="standalone", project_id=empty, title="empty change")
    # Stalled human work: an old planned task in DEMO, a stale PR in EMPTY.
    await mk_task(repo, project_id=demo, summary="old human", waiting_on="human:owner", last=NOW - 10 * DAY)
    t = await mk_task(repo, project_id=empty, summary="stale pr", waiting_on="human:owner", last=NOW - 3 * DAY)
    await mk_item(repo, "owner/other#2", None, "review", source="github", waiting_on="human:owner", task_id=t,
                  filing="standalone", project_id=empty, last=NOW - 3 * DAY)
    # SAMPLE: a stalled agent card, a human task answered in Loopboard (drops), a release row.
    await mk_item(repo, "t_s1", s_epic, "in_progress", project_id=sample, last=NOW - 3 * DAY)
    t = await mk_task(repo, epic_id=s_epic, summary="answered", waiting_on="human:owner", last=NOW - 8 * H)
    await ask_id(repo, t, question="Answered?", answer_how="Reply:", reply_code="D-7")
    await mk_item(repo, "owner/sample#20", None, "review", source="github", merged=NOW - 700, last=NOW - 4 * DAY,
                  task_id=t, filing="epic", project_id=sample, title="sample change")
    await mk_item(repo, "t_unfiled", None, "review", project_id=sample, last=NOW - 2 * DAY)

    await repo.execute("update items set merge_state = 'ready' where source = 'github' and merged_at is null")
    # Decisions: open with events (one with more than 20), answered (drops its row), and one for a done task.
    d = await mk_decision(repo, "D-1", epic_id=e_ask, project_id=demo, question="Approve the plan?")
    for n in range(23):
        await mk_event(repo, d, 100 + n)
    d = await mk_decision(repo, "D-2", task_id=t_stored, project_id=demo, options='["a", "b"]')
    await mk_event(repo, d, 50)
    await mk_decision(repo, "D-3", task_id=t_later, project_id=demo)
    await mk_decision(repo, "D-7", project_id=sample, status="answered", answer="yes")
    await mk_decision(repo, "D-9", epic_id=s_epic, project_id=sample, status="picked_up")


CASES = [
    "/api/needs-you", "/api/needs-you?sort=desc", "/api/needs-you?project=DEMO", "/api/needs-you?project=SAMPLE",
    "/api/needs-you?project=EMPTY", "/api/needs-you?project=NOPE", "/api/needs-you?limit=1",
    "/api/needs-you?limit=2&offset=1", "/api/needs-you?limit=3&offset=2&sort=desc", "/api/needs-you?limit=100",
    "/api/needs-you?limit=5&project=DEMO&sort=desc", "/api/needs-you?limit=5&offset=99",
    "/api/needs-you?limit=1&project=EMPTY",
    "/api/stalled", "/api/stalled?waiting_on=human", "/api/stalled?project=DEMO", "/api/stalled?project=EMPTY",
    "/api/stalled?project=NOPE",
    "/api/board", "/api/board?waiting_on=human", "/api/board?project=SAMPLE", "/api/board?project=NOPE",
]


async def _responses(make_app, client_for) -> dict:
    app, repo = make_app(clock=lambda: NOW)
    await seed(repo)
    token = await add_token(repo, scopes="read")
    out = {}
    async with client_for(app) as c:
        for url in CASES:
            r = await c.get(url, headers=bearer(token))
            assert r.status_code == 200, (url, r.text)
            out[url] = r.json()
    return out


async def test_reads_match_the_output_before_the_cost_cut(make_app, client_for):
    out = await _responses(make_app, client_for)
    if os.environ.get("LOOPBOARD_WRITE_GOLDEN") == "1":  # only to record the reference from the old code
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(json.dumps(out, indent=1) + "\n")
    golden = json.loads(GOLDEN.read_text())
    assert list(out) == list(golden)
    for url in CASES:
        # A Needs you task row's `card` came later (design F, tests/test_card_facts.py); the rest is as it was.
        if url.startswith("/api/needs-you"):
            for r in out[url]["rows"] if "limit=" in url else out[url]:
                assert ("card" in r) == (r["kind"] == "task")
                r.pop("card", None)
                # So did a Confirm done row's `proof` (loopboard#105, tests/test_actionable_needs_you.py).
                assert ("proof" in r) == (r["ask_kind"] == "confirm")
                r.pop("proof", None)
        # key order too: json.dumps without sort_keys
        assert json.dumps(as_before(out[url])) == json.dumps(golden[url]), url


async def test_golden_seed_exercises_every_rule():
    """The seed is only proof if every row kind and ask kind lists, and the filters change the result."""
    golden = json.loads(GOLDEN.read_text())
    rows = golden["/api/needs-you"]
    assert {r["kind"] for r in rows} == {"epic", "task", "release"}
    assert {r["ask_kind"] for r in rows} == {"decide", "review", "release", "confirm", "later"}
    assert any(r["decision"] and len(r["decision"]["events"]) == 20 for r in rows)
    assert any(r["missing_question"] for r in rows)
    assert len({json.dumps(golden[u]) for u in CASES if u.startswith("/api/needs-you?project=")}) == 4
    assert golden["/api/stalled?waiting_on=human"] and golden["/api/stalled?project=EMPTY"]
    assert {r["kind"] for r in golden["/api/stalled"]} == {"epic", "task"}
    assert len({json.dumps(golden[u]) for u in CASES if u.startswith("/api/stalled")}) == 5


# --- cost ---

async def _done_work(repo, n):
    """n tasks whose links are all done, in an agent epic: work Needs you never lists."""
    e = await mk_epic(repo, key="DEMO-E90", waiting_on="agent:a")
    for k in range(n):
        await mk_item(repo, f"t_bulk{k}", e, "done")


async def test_needs_you_reads_no_rows_of_done_work():
    db, repo = await counting_repo()
    await seed(repo)
    db.log.clear()
    before = len(await reads.needs_you(repo, now=NOW))
    base = db.rows()
    await _done_work(repo, 100)
    db.log.clear()
    assert len(await reads.needs_you(repo, now=NOW)) == before
    # 100 done tasks with 100 links: at most the new epic row may add to what is read.
    assert db.rows() - base <= 1, db.rows() - base


async def test_needs_you_page_reads_decision_events_of_its_rows_only():
    db, repo = await counting_repo()
    await _project(repo, "DEMO", "Demo app")
    for n in range(1, 31):
        t = await mk_task(repo, summary=f"ask {n}", waiting_on="human:owner", last=NOW - n)
        await ask_id(repo, t, question=f"Q {n}?", answer_how="Reply:", reply_code=f"D-{n}")
        d = await mk_decision(repo, f"D-{n}", task_id=t)
        for k in range(3):
            await mk_event(repo, d, 10 + k)
    db.log.clear()
    page = await reads.needs_you_page(repo, now=NOW, limit=1)
    assert (len(page["rows"]), page["total"], page["to_answer"]) == (1, 30, 30)
    assert len(page["rows"][0]["decision"]["events"]) == 3
    assert db.rows("from decision_events") == 3


async def test_needs_you_issues_a_bounded_number_of_queries():
    db, repo = await counting_repo()
    await seed(repo)
    db.log.clear()
    await reads.needs_you_page(repo, now=NOW, limit=1, project_key="DEMO")
    assert len(db.log) <= 9, [sql[:60] for sql, _ in db.log]


async def test_stalled_loads_tasks_once():
    db, repo = await counting_repo()
    await seed(repo)
    db.log.clear()
    assert await reads.stalled(repo, now=NOW)
    assert db.count("from tasks t join projects") == 1


async def test_board_reads_epics_once():
    db, repo = await counting_repo()
    await seed(repo)
    db.log.clear()
    await reads.board(repo, now=NOW)
    assert db.count("from epics") == 1, [sql[:60] for sql, _ in db.log]


async def test_board_reads_no_rows_of_tasks_outside_epics():
    db, repo = await counting_repo()
    await seed(repo)
    db.log.clear()
    before = await reads.board(repo, now=NOW)
    base = db.rows()
    for n in range(50):
        await mk_item(repo, f"t_alone{n}", None, "in_progress", filing="standalone", project_id=1)
    db.log.clear()
    assert await reads.board(repo, now=NOW) == before
    assert db.rows() == base


async def test_open_work_loader_keeps_every_open_task(repo):
    """load_tasks(open_only=True) may skip only tasks whose derived status is done or canceled."""
    await seed(repo)
    e = await mk_epic(repo, key="DEMO-E91", waiting_on="agent:a")
    combos = [("done", None, None), ("review", NOW - 9, NOW - 8), ("review", NOW - 9, None), ("review", None, None),
              ("canceled", None, None), ("blocked", None, None), ("backlog", None, None), ("todo", None, None),
              ("in_progress", None, None)]
    for a, (cat_a, m_a, l_a) in enumerate(combos):
        for b, (cat_b, m_b, l_b) in enumerate(combos):
            t = await mk_task(repo, epic_id=e, summary=f"combo {a}-{b}")
            await mk_item(repo, f"c{a}-{b}a", None, cat_a, merged=m_a, live=l_a, task_id=t, filing="epic")
            await mk_item(repo, f"c{a}-{b}b", None, cat_b, merged=m_b, live=l_b, task_id=t,
                          filing="ignored" if a == b else "epic")
    for status in ("todo", "in_progress", "review", "done", "canceled"):
        await mk_task(repo, epic_id=e, summary=f"bare {status}", status=status)
        await mk_task(repo, epic_id=e, summary=f"confirmed {status}", status=status, confirmed=NOW)
    every = await reads.load_tasks(repo, with_parked=False)
    open_ids = {r["task"]["id"] for r in every if r["derived"].status in reads.OPEN_TASK}
    some = await reads.load_tasks(repo, open_only=True, with_parked=False)
    assert open_ids <= {r["task"]["id"] for r in some}
    assert len(some) < len(every)
    by_id = {r["task"]["id"]: r for r in every}
    for r in some:  # the rows it returns are the full rows
        assert r["items"] == by_id[r["task"]["id"]]["items"] and r["task"] == by_id[r["task"]["id"]]["task"]


async def test_task_detail_cost_one_more_query_only_on_the_task_page():
    """Runner progress (docs/design-task-page-f.md, Part A): the task page reads the task's lines with one
    query; the board and Needs you read no progress rows."""
    db, repo = await counting_repo()
    await seed(repo)
    key = (await repo.first("select key from tasks order by id"))["key"]
    db.log.clear()
    await reads.task_detail(repo, key=key, now=NOW)
    assert db.count("from progress") == 1, [sql[:60] for sql, _ in db.log]
    db.log.clear()
    await reads.board(repo, now=NOW)
    await reads.needs_you_page(repo, now=NOW, limit=5)
    await reads.stalled(repo, now=NOW)
    assert db.count("progress") == 0
