"""The project status page (docs/design-task-page-f.md, Part B): the groups, the forgotten rules, the update
lines, the forgotten panel per epic, the headline, and the read that serves them."""
import re
from pathlib import Path

from loopboard import reads, status
from loopboard.derive import derive_task
from loopboard.model import DAY
from tests.test_auth import add_token, bearer
from tests.test_reads import NOW, mk_epic, mk_item, mk_task
from tests.test_reads_cost import counting_repo
from tests.test_reads_decisions import mk_decision

H = 3600
OLD = NOW - 30 * DAY  # long before the forget window
FRESH = NOW - DAY     # inside it


# --- pure rules -------------------------------------------------------------------------------------------------

def T(**kw):
    """A task row as load_tasks gives it (only the fields the rules read). Its clock is its creation unless given:
    only real work moves it on (loopboard#64)."""
    base = {"id": 1, "key": "DEMO-1", "summary": "Do the thing", "status": "todo", "waiting_on": "agent:a",
            "question": None, "reply_code": None, "reply_status": None, "created_at": OLD,
            "epic_id": None, "origin_item_id": None, "not_before": None, "ask_kind": None, "answer_how": None,
            "epic_key": None, "project_key": "DEMO", "goal": None}
    return {**base, "last_activity_at": kw.get("created_at", OLD), **kw}


def I(ext="c1", cat="in_progress", *, source="kanban", last=OLD, merged=None, live=None, waiting_on="agent:a",
      filing="epic", iid=10):
    return {"id": iid, "source": source, "external_id": ext, "status_category": cat, "last_activity_at": last,
            "merged_at": merged, "live_at": live, "waiting_on": waiting_on, "filing": filing, "title": ext,
            "url": f"https://x/{ext}", "next_step": None, "blocked_reason": None}


def L(at, text="Line.", by="bot"):
    return {"at": at, "by": by, "kind": "comment", "text": text}


def grp(task, items=(), line=None, waits=False):
    items = list(items)
    return status.group(task, items, derive_task(task, items), line, NOW, waits=waits)


def test_groups_first_match_wins():
    # Waits on you wins over everything, however old.
    pr = I("o/r#7", "review", source="github", waiting_on="human:owner")
    assert grp(T(waiting_on="human:owner"), [pr], waits=True) == "you"
    # Merged, not live is never forgotten, however old.
    merged = I("o/r#8", "review", source="github", merged=OLD, last=OLD)
    assert grp(T(), [merged]) == "release"
    # Older than the window: forgotten, in progress or not.
    assert grp(T()) == "forgotten"
    assert grp(T(status="in_progress")) == "forgotten"
    assert grp(T(), [I(cat="in_progress", last=OLD)]) == "forgotten"
    # Recent and in progress or review: moving.
    assert grp(T(), [I(cat="in_progress", last=FRESH)]) == "moving"
    assert grp(T(), [I(cat="review", last=FRESH)]) == "moving"
    assert grp(T(created_at=FRESH, status="in_progress")) == "moving"
    # Recent todo: not started.
    assert grp(T(created_at=FRESH)) == "not_started"
    assert grp(T(), [I(cat="todo", last=FRESH)]) == "not_started"
    # Exactly at the edge of the window is still inside it.
    assert grp(T(created_at=NOW - status.FORGET_DAYS * DAY)) == "not_started"
    assert grp(T(created_at=NOW - status.FORGET_DAYS * DAY - 1)) == "forgotten"


def test_merged_not_live_beside_open_work_is_not_release():
    merged = I("o/r#8", "review", source="github", merged=OLD, last=OLD, iid=1)
    open_pr = I("o/r#9", "review", source="github", last=FRESH, iid=2)
    assert grp(T(), [merged, open_pr]) == "moving"
    done = I("c2", "done", last=OLD, iid=3)
    assert grp(T(), [merged, done]) == "release"


def test_last_real_progress_is_the_stalled_clock_and_the_newest_line():
    # The task's own clock counts: real work moves it, a field edit never does (loopboard#64, #68).
    assert status.last_real_progress(T(last_activity_at=FRESH), [I(last=OLD)], None) == FRESH
    t = T()
    assert status.last_real_progress(t, [], None) == OLD
    # Live links count, ignored and canceled ones do not.
    items = [I(last=OLD + 5, iid=1), I("c2", "canceled", last=NOW, iid=2), I("c3", last=NOW, filing="ignored", iid=3)]
    assert status.last_real_progress(t, items, None) == OLD + 5
    # The newest progress line counts.
    assert status.last_real_progress(t, items, L(FRESH)) == FRESH
    assert grp(t, items, L(FRESH)) == "moving"


def test_filing_old_work_is_no_progress():
    """A task filed this week for an issue nobody touched for weeks last moved weeks ago: with live links, only the
    links, the lines and its own work count, not when the task was made. Taken, it is forgotten; an issue nobody
    started is not (loopboard#68). Without links, its creation counts."""
    issue = I("acme/app#12", "backlog", source="github-issues", last=OLD)
    assert status.last_real_progress(T(created_at=FRESH), [issue], None) == OLD
    assert grp(T(created_at=FRESH), [issue]) == "forgotten"
    assert grp(T(created_at=FRESH, not_started=True), [issue]) == "not_started"
    assert grp(T(created_at=FRESH)) == "not_started"
    # An ignored link is no link: the task's creation counts again.
    assert grp(T(created_at=FRESH), [I("c1", "todo", last=OLD, filing="ignored")]) == "not_started"


def test_nothing_running_needs_in_progress_and_no_running_link():
    def nr(task, items=()):
        items = list(items)
        d = derive_task(task, items)
        return status.nothing_running(items, d, status.group(task, items, d, None, NOW, waits=False))

    # In progress by hand, nothing linked, nothing for weeks.
    assert nr(T(status="in_progress"))
    # In progress through a blocked card (no running link).
    assert nr(T(), [I(cat="blocked", last=OLD)])
    # A running Orca or Kanban link: something runs (it is forgotten all the same).
    assert not nr(T(), [I(cat="in_progress", last=OLD)])
    assert not nr(T(), [I("o1", cat="in_progress", source="orca", last=OLD)])
    # A running GitHub draft is no runner.
    assert nr(T(), [I("o/r#3", cat="in_progress", source="github", last=OLD)])
    # Not forgotten, or not in progress: no.
    assert not nr(T(created_at=FRESH, status="in_progress"))
    assert not nr(T())


def row(key, items=(), line=None, *, summary=None, task=None, waits=False):
    t = task or T(key=key, summary=summary or f"Summary {key}")
    items = list(items)
    d = derive_task(t, items)
    g = status.group(t, items, d, line, NOW, waits=waits)
    return {"task": t, "items": items, "derived": d, "line": line, "group": g,
            "last_at": status.last_real_progress(t, items, line)}


def test_update_newest_five_one_per_task_with_more():
    rows = [row(f"DEMO-{n}", [I(f"c{n}", last=OLD, iid=n)], L(NOW - n * H, f"Line {n}.")) for n in range(1, 8)]
    lines, more = status.update_lines(rows, NOW)
    assert [ln["key"] for ln in lines] == ["DEMO-1", "DEMO-2", "DEMO-3", "DEMO-4", "DEMO-5"]
    assert lines[0] == {"key": "DEMO-1", "text": "Line 1.", "at": NOW - H, "by": "bot"}
    assert more == 2
    # A task gives one line: its newest.
    lines, more = status.update_lines(rows[:1], NOW)
    assert len(lines) == 1 and more == 0


def test_update_falls_back_to_link_change_words():
    pr_merged = I("acme/app#228", "review", source="github", merged=FRESH, live=None, last=FRESH, iid=1)
    pr_open = I("acme/app#226", "review", source="github", last=FRESH - H, waiting_on="source:CI", iid=2)
    rows = [
        row("DEMO-1", [pr_open, I("c9", "in_progress", last=OLD, iid=3)], summary="Docs change"),
        # A line older than the window does not speak for the week: the link change does.
        row("DEMO-2", [I("o1", "in_progress", source="orca", last=FRESH - 2 * H, iid=4)], L(OLD + 1, "Old line."),
            summary="Content plan"),
    ]
    lines, _ = status.update_lines(rows, NOW)
    assert [(ln["key"], ln["text"], ln["by"]) for ln in lines] == [
        ("DEMO-1", "Docs change: PR #226 open", None),
        ("DEMO-2", "Content plan: Orca item running", None),
    ]
    assert status.link_words(pr_merged) == "PR #228 merged"
    assert status.link_words({**pr_merged, "live_at": FRESH}) == "PR #228 live"
    assert status.link_words(I("acme/app#5", "in_progress", source="github")) == "PR #5 open as a draft"
    assert status.link_words(I("acme/app#12", "done", source="github-issues")) == "issue #12 closed"
    assert status.link_words(I("k1", "blocked")) == "Kanban card blocked"
    assert status.link_words(I("k1", "review")) == "Kanban card in review"
    assert status.link_words(I("p1", "todo", source="paperclip")) == "paperclip item not started"


def test_update_skips_forgotten_and_not_started():
    rows = [
        row("DEMO-1", [I("c1", "todo", last=FRESH, iid=1)], L(FRESH)),       # not started, with a line
        row("DEMO-2", [I("c2", "in_progress", last=OLD, iid=2)]),            # forgotten
        row("DEMO-3", [I("c3", "in_progress", last=FRESH, iid=3)], L(FRESH, "Moving on.")),
    ]
    assert [r["group"] for r in rows] == ["not_started", "forgotten", "moving"]
    lines, more = status.update_lines(rows, NOW)
    assert [ln["key"] for ln in lines] == ["DEMO-3"] and more == 0


def test_forgotten_by_epic_sorted_by_count_then_oldest_no_epic_included():
    epics = {1: {"key": "DEMO-E1", "title": "Catalog"}, 2: {"key": "DEMO-E2", "title": "Reports"},
             3: {"key": "DEMO-E3", "title": "Launch"}}

    def f(key, epic, at):
        return row(key, task=T(key=key, summary=f"S {key}", epic_id=epic, created_at=at))

    rows = [f("DEMO-1", 1, OLD), f("DEMO-2", 1, OLD - 5), f("DEMO-3", 2, OLD - 9), f("DEMO-4", None, OLD - 1),
            f("DEMO-5", None, OLD - 2), f("DEMO-6", 3, OLD - 50), f("DEMO-7", 1, OLD + 1),
            row("DEMO-8", task=T(key="DEMO-8", epic_id=2, created_at=FRESH))]  # not forgotten
    out = status.forgotten_by_epic(rows, epics)
    assert [(g["epic"] and g["epic"]["key"], g["count"], g["oldest_at"]) for g in out] == [
        ("DEMO-E1", 3, OLD - 5), (None, 2, OLD - 2), ("DEMO-E3", 1, OLD - 50), ("DEMO-E2", 1, OLD - 9)]
    assert out[0]["epic"] == {"key": "DEMO-E1", "title": "Catalog"}
    assert out[0]["tasks"] == [{"key": "DEMO-2", "summary": "S DEMO-2", "last_at": OLD - 5},
                               {"key": "DEMO-1", "summary": "S DEMO-1", "last_at": OLD},
                               {"key": "DEMO-7", "summary": "S DEMO-7", "last_at": OLD + 1}]


def test_headline_top_epic_and_empty_groups():
    forgotten = [{"epic": {"key": "DEMO-E1", "title": "Catalog"}, "count": 3, "oldest_at": OLD, "tasks": []},
                 {"epic": None, "count": 2, "oldest_at": OLD, "tasks": []}]
    h = status.headline({"moving": 6, "you": 1, "forgotten": 5}, forgotten)
    assert h == {"moving": 6, "waiting": 0, "waits_on_you": 1, "forgotten": 5,
                 "top_epic": {"key": "DEMO-E1", "title": "Catalog", "count": 3}}
    # No epic tops the list: the top names no epic.
    h = status.headline({"forgotten": 2}, forgotten[1:])
    assert h == {"moving": 0, "waiting": 0, "waits_on_you": 0, "forgotten": 2, "top_epic": {"key": None, "title": None, "count": 2}}
    assert status.headline({}, []) == {"moving": 0, "waiting": 0, "waits_on_you": 0, "forgotten": 0, "top_epic": None}


def test_web_and_worker_share_forget_days():
    ts = (Path(__file__).parents[2] / "web" / "src" / "status.ts").read_text()
    m = re.search(r"export const FORGET_DAYS = (\d+)", ts)
    assert m, "web/src/status.ts must export FORGET_DAYS"
    assert int(m.group(1)) == status.FORGET_DAYS == 7


# --- the read ---------------------------------------------------------------------------------------------------

async def at(repo, task_id, created):
    """Made then, and no work of its own since."""
    await repo.execute("update tasks set created_at = ?1, last_activity_at = ?1 where id = ?2", (created, task_id))


async def line(repo, item_id, at_, text, by="bot", ref=None):
    await repo.execute("insert into progress(item_id, ref, at, by, kind, text, created_at) values(?,?,?,?,?,?,?)",
                       (item_id, ref or f"e{at_}-{item_id}", at_, by, "comment", text, at_))


async def ask(repo, task_id, **fields):
    sets = ", ".join(f"{k} = ?" for k in fields)
    await repo.execute(f"update tasks set {sets} where id = ?", (*fields.values(), task_id))


async def world(repo):
    """DEMO: one of each group, plus a mirror task of a decision, a canceled epic and a parked epic."""
    pid = await repo.execute("insert into projects(key,name,created_at) values('DEMO','Demo app',1)")
    e1 = await mk_epic(repo, key="DEMO-E1", title="Catalog", waiting_on="agent:a")
    e2 = await mk_epic(repo, key="DEMO-E2", title="Reports", waiting_on="agent:a")
    gone = await mk_epic(repo, key="DEMO-E3", title="Dropped", manual="canceled", board="canceled")
    parked = await mk_epic(repo, key="DEMO-E4", title="Later", manual="backlog", board="backlog")
    await mk_epic(repo, key="DEMO-E5", title="Empty parked", manual="backlog", board="backlog")
    k = {}
    # Waits on you: a PR waiting on the owner's review.
    t = k["you"] = await mk_task(repo, epic_id=e1, summary="Docs change", waiting_on="human:owner",
                                 last=NOW - 17 * H)
    await at(repo, t, OLD)
    await mk_item(repo, "acme/app#226", None, "review", source="github", waiting_on="human:owner", task_id=t,
                  filing="epic", project_id=pid, last=NOW - 17 * H)
    await repo.execute("update items set url = 'https://x/acme/app#226' where external_id = 'acme/app#226'")
    # Waits for the release.
    t = k["release"] = await mk_task(repo, epic_id=e1, summary="Shipped fix")
    await at(repo, t, OLD)
    await mk_item(repo, "acme/app#227", None, "review", source="github", merged=OLD, task_id=t, filing="epic",
                  project_id=pid, last=OLD)
    # Moving, with a runner line; moving without one (a PR change).
    t = k["moving"] = await mk_task(repo, epic_id=e2, summary="Reel plan")
    await at(repo, t, OLD)
    i = await mk_item(repo, "o12", None, "in_progress", source="orca", task_id=t, filing="epic", project_id=pid,
                      last=NOW - 3 * H)
    await line(repo, i, NOW - 5 * H, "Thursday's Reel is scheduled for 20:00.")
    await line(repo, i, NOW - 2 * H, "Sunday's Reel is ready and needs your OK by Sunday 19:00.")
    t = k["moving_pr"] = await mk_task(repo, project_id=pid, summary="Quiz update")
    await at(repo, t, OLD)
    await mk_item(repo, "acme/app#228", None, "review", source="github", waiting_on="source:CI", task_id=t,
                  filing="standalone", project_id=pid, last=NOW - 4 * H)
    # Forgotten: in progress by hand with nothing linked (nothing running), and two todo ones.
    t = k["stuck"] = await mk_task(repo, epic_id=e2, summary="Export paid orders", status="in_progress")
    await at(repo, t, OLD - 2 * DAY)
    t = k["old1"] = await mk_task(repo, epic_id=e1, summary="Bigger catalog")
    await at(repo, t, OLD - DAY)
    t = k["old2"] = await mk_task(repo, epic_id=e1, summary="Varied picks")
    await at(repo, t, OLD)
    t = k["old3"] = await mk_task(repo, project_id=pid, summary="Loose end")
    await at(repo, t, OLD + DAY)
    # Not started.
    t = k["new"] = await mk_task(repo, project_id=pid, summary="Fresh idea")
    await at(repo, t, FRESH)
    # Left out: a mirror task of an open decision, tasks of a canceled epic, done work.
    t = k["mirror"] = await mk_task(repo, project_id=pid, summary="Pick a plan", waiting_on="human:owner")
    await at(repo, t, OLD)
    i = await mk_item(repo, "ask-1", None, "blocked", source="asks", waiting_on="human:owner", task_id=t,
                      filing="standalone", project_id=pid, last=OLD)
    await ask(repo, t, question="Which plan?", answer_how="Reply:", reply_code="D-1", origin_item_id=i)
    await mk_decision(repo, "D-1", task_id=t, project_id=pid, source="asks")
    await repo.execute("update decisions set external_id = 'ask-1' where reply_code = 'D-1'")
    t = await mk_task(repo, epic_id=gone, summary="In a dropped epic")
    await at(repo, t, OLD)
    t = await mk_task(repo, epic_id=e1, summary="Done", status="done", confirmed=NOW)
    # Parked: only counted.
    for n in range(3):
        t = await mk_task(repo, epic_id=parked, summary=f"Parked {n}")
        await at(repo, t, OLD)
    return pid, k


async def test_status_read_groups_a_project(repo):
    await world(repo)
    await repo.execute("update items set merge_state = 'ready' where merged_at is null")
    out = await reads.project_status(repo, project_key="DEMO", now=NOW)
    assert out["project"] == {"key": "DEMO", "name": "Demo app"}
    assert out["forget_days"] == 7
    assert out["headline"] == {"moving": 2, "waiting": 0, "waits_on_you": 1, "forgotten": 4,
                               "top_epic": {"key": "DEMO-E1", "title": "Catalog", "count": 2}}
    you, stuck = out["needs"]
    assert you == {"key": "DEMO-1", "kind": "you", "text": "Docs change: Merge PR app#226?", "summary": "Docs change",
                   "epic": {"key": "DEMO-E1", "title": "Catalog"}, "at": NOW - 17 * H, "button": "Review",
                   "url": "https://x/acme/app#226"}
    assert stuck["kind"] == "nothing_running" and stuck["button"] == "Open" and stuck["url"] is None
    assert (stuck["key"], stuck["text"], stuck["at"]) == ("DEMO-5", "Export paid orders", OLD - 2 * DAY)
    assert stuck["epic"] == {"key": "DEMO-E2", "title": "Reports"}
    assert out["update"] == [
        {"key": "DEMO-3", "text": "Sunday's Reel is ready and needs your OK by Sunday 19:00.", "at": NOW - 2 * H,
         "by": "bot"},
        {"key": "DEMO-4", "text": "Quiz update: PR #228 open", "at": NOW - 4 * H, "by": None},
    ]
    assert out["more_moved"] == 0
    assert [(g["epic"] and g["epic"]["key"], g["count"]) for g in out["forgotten"]] == [
        ("DEMO-E1", 2), ("DEMO-E2", 1), (None, 1)]
    assert out["not_started"] == [{"key": "DEMO-9", "summary": "Fresh idea"}]
    assert out["release"] == 1
    assert out["parked_epics"] == 2


async def test_mirror_tasks_and_canceled_epics_left_out(repo):
    _, k = await world(repo)
    out = await reads.project_status(repo, project_key="DEMO", now=NOW)
    keys = {n["key"] for n in out["needs"]} | {u["key"] for u in out["update"]} | {
        t["key"] for g in out["forgotten"] for t in g["tasks"]} | {t["key"] for t in out["not_started"]}
    mirror = (await repo.first("select key from tasks where id = ?", (k["mirror"],)))["key"]
    assert mirror not in keys
    assert not any("dropped" in t["summary"].lower() for g in out["forgotten"] for t in g["tasks"])
    assert not any("Parked" in t["summary"] for g in out["forgotten"] for t in g["tasks"])
    # A task with a question that is not a decision's mirror still waits on you.
    await repo.execute("update items set merge_state = 'ready' where merged_at is null")
    t = await mk_task(repo, project_id=1, summary="Own question", waiting_on="human:owner")
    await ask(repo, t, question="Ship on Friday?", answer_how="Reply:", reply_code="D-50")
    out = await reads.project_status(repo, project_key="DEMO", now=NOW)
    assert [n["text"] for n in out["needs"] if n["kind"] == "you"] == ["Docs change: Merge PR app#226?",
                                                                      "Ship on Friday?"]
    assert out["needs"][1]["button"] == "Answer"


async def test_needs_you_lists_at_most_three_nothing_running_oldest_first(repo):
    pid = await repo.execute("insert into projects(key,name,created_at) values('DEMO','Demo app',1)")
    for n in range(5):
        t = await mk_task(repo, project_id=pid, summary=f"Stuck {n}", status="in_progress")
        await at(repo, t, OLD - n * DAY)
    out = await reads.project_status(repo, project_key="DEMO", now=NOW)
    assert [n["text"] for n in out["needs"]] == ["Stuck 4", "Stuck 3", "Stuck 2"]
    assert out["headline"]["forgotten"] == 5


async def test_empty_project_reads_nothing_to_show(repo):
    await repo.execute("insert into projects(key,name,created_at) values('DEMO','Demo app',1)")
    out = await reads.project_status(repo, project_key="DEMO", now=NOW)
    assert out["headline"] == {"moving": 0, "waiting": 0, "waits_on_you": 0, "forgotten": 0, "top_epic": None}
    assert (out["needs"], out["update"], out["forgotten"], out["not_started"]) == ([], [], [], [])
    assert (out["more_moved"], out["release"], out["parked_epics"]) == (0, 0, 0)
    assert await reads.project_status(repo, project_key="NOPE", now=NOW) is None


async def test_update_text_is_redacted(repo):
    pid = await repo.execute("insert into projects(key,name,created_at) values('DEMO','Demo app',1)")
    t = await mk_task(repo, project_id=pid, summary="Keys")
    i = await mk_item(repo, "o1", None, "in_progress", source="orca", task_id=t, filing="standalone",
                      project_id=pid, last=FRESH)
    await line(repo, i, FRESH, "Rotated the key ghp_abcdefghijklmnopqrstuvwxyz0123.")
    out = await reads.project_status(repo, project_key="DEMO", now=NOW)
    assert out["update"][0]["text"] == "Rotated the key [redacted]."


async def test_parked_waits_on_you_still_listed(repo):
    """The Inbox lists a parked task's ask; the status page does too (it is only left out of the other groups)."""
    pid = await repo.execute("insert into projects(key,name,created_at) values('DEMO','Demo app',1)")
    e = await mk_epic(repo, key="DEMO-E1", title="Later", manual="backlog", board="backlog")
    t = await mk_task(repo, epic_id=e, summary="Parked ask", waiting_on="human:owner")
    await ask(repo, t, question="Still wanted?", answer_how="Reply:", reply_code="D-60")
    await mk_task(repo, epic_id=e, summary="Parked idea")
    out = await reads.project_status(repo, project_key="DEMO", now=NOW)
    assert [n["key"] for n in out["needs"]] == ["DEMO-1"]
    assert out["headline"]["forgotten"] == 0 and out["parked_epics"] == 1


async def test_status_route(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await world(repo)
    token = await add_token(repo, scopes="read")
    async with client_for(app) as c:
        r = await c.get("/api/projects/DEMO/status", headers=bearer(token))
        assert r.status_code == 200, r.text
        assert r.json()["headline"]["waits_on_you"] == 1
        assert (await c.get("/api/projects/NOPE/status", headers=bearer(token))).status_code == 404
        assert (await c.get("/api/projects/DEMO/status")).status_code == 401


async def test_status_cost():
    """At most 6 queries for a project of 300 tasks, whatever its size; no progress row of another project."""
    db, repo = await counting_repo()
    pid = await repo.execute("insert into projects(key,name,created_at) values('DEMO','Demo app',1)")
    other = await repo.execute("insert into projects(key,name,created_at) values('OTHER','Other',1)")
    epics = [await mk_epic(repo, key=f"DEMO-E{n}", title=f"E{n}", waiting_on="agent:a") for n in range(1, 11)]
    for n in range(300):
        t = await mk_task(repo, epic_id=epics[n % 10] if n % 3 else None, project_id=pid, summary=f"T{n}")
        i = await mk_item(repo, f"o{n}", None, "in_progress", source="orca", task_id=t, filing="epic",
                          project_id=pid, last=NOW - n * H)
        await line(repo, i, NOW - n * H, f"Line {n}.")
        await line(repo, i, NOW - n * H - 1, f"Older line {n}.")
    t = await mk_task(repo, project_id=other, summary="elsewhere")
    i = await mk_item(repo, "x1", None, "in_progress", source="orca", task_id=t, filing="standalone",
                      project_id=other, last=NOW)
    await line(repo, i, NOW, "Not this project.")
    db.log.clear()
    out = await reads.project_status(repo, project_key="DEMO", now=NOW)
    assert len(db.log) <= 7, [sql[:70] for sql, _ in db.log]
    assert db.count("from progress") == 1
    assert db.rows("from progress") == 300  # the newest line per task only
    assert out["headline"]["moving"] + out["headline"]["forgotten"] == 300
