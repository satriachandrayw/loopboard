"""Waiting as its own status (loopboard#134): worked out at read time from a task's links, never stored. On one made-up board
with every mix of records the old rule and the new one are compared: only tasks that wait change, all of them from In progress
to Waiting, and no list, count or job loses a task for it."""
import ast
import itertools
import re
from pathlib import Path

import pytest

from loopboard import derive, reads
from loopboard.model import TASK_STATUSES
from tests.test_reads import H, NOW, mk_epic, mk_item, mk_task

D = 24 * H
ROOT = Path(__file__).resolve().parents[2]


# (source, category, waiting_on, more columns)
def waits(until=NOW + D, **more):
    return ("orca", "in_progress", "source:orca", {"wait_known": 1, "wait_until": until, "next_step": "Live; counted on Monday", "owner": "agent:a", **more})


RUN = ("orca", "in_progress", "agent:a", {"beat_at": NOW - 60})
OTHERS = {
    "none": None, "run": RUN, "idle": ("orca", "in_progress", "agent:a", {"beat_at": NOW - 60, "beat_idle": 1}),
    "todo card": ("kanban", "todo", "agent:a", {}), "blocked": ("kanban", "blocked", "agent:a", {"blocked_reason": "other"}),
    "asks him": ("orca", "blocked", "human:owner", {"blocked_reason": "needs_input", "next_step": "A or B?"}),
    "his PR": ("github", "review", "human:owner", {"merge_state": "ready"}), "PR checks": ("github", "review", "source:CI", {}),
    "merged": ("github", "review", "source:release", {"merged_at": NOW - H}), "issue": ("github-issues", "backlog", "human:owner", {}),
    "done": ("orca", "done", None, {}), "paperclip": ("paperclip", "in_progress", "agent:a", {}),
}
WAITS = {"none": None, "booked": waits(), "due": waits(NOW - H), "overdue": waits(NOW - 5 * H), "nothing booked": waits(None),
         "unknown": ("orca", "in_progress", "source:orca", {})}
# What a waiting item may have beside it and still be Waiting.
STILL_WAITS = {"none", "idle", "PR checks", "merged", "issue", "done"}


async def add(repo, tid, n, rec, last):
    source, cat, w, more = rec
    i = await mk_item(repo, f"acme/app#{n}", source=source, cat=cat, waiting_on=w, filing="standalone", task_id=tid, last=last)
    if more:
        await repo.execute(f"update items set {', '.join(f'{k} = ?' for k in more)} where id = ?", (*more.values(), i))


@pytest.fixture
async def mixed(repo):
    """One task per mix, half of them in an epic, moved a day or nine days ago. Returns {key: (wait, other, days)}."""
    e, out, n = await mk_epic(repo), {}, 0
    for (w, a), (o, b), days in itertools.product(WAITS.items(), OTHERS.items(), (1, 9)):
        n += 1
        last = NOW - days * D
        t = await mk_task(repo, epic_id=e if n % 2 else None, summary=f"{w} + {o}, {days} d", last=last)
        for k, rec in enumerate((a, b)):
            if rec:
                await add(repo, t, 2 * n + k, rec, last)
        out[f"DEMO-{n}"] = (w, o, days)
    return out


async def everything(repo):
    board = await reads.tasks_board(repo, project_key="DEMO", now=NOW)
    page = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    return {
        "column": {t["key"]: (c, t["status"]) for lane in board["lanes"] for c, ts in lane["tasks"].items() for t in ts},
        "view": {t["key"]: t for lane in board["lanes"] for ts in lane["tasks"].values() for t in ts},
        "epic page": {t["key"] for t in page["tasks"]}, "epic": {k: page["epic"][k] for k in ("column", "stage", "progress", "flags", "needs_input", "stalled")},
        "needs": [(r["ref"], r["title"]) for r in await reads.needs_you(repo, now=NOW)],
        "stalled": sorted((r["kind"], r["ref"], r["waiting_since"], r.get("check_due_at")) for r in await reads.stalled(repo, now=NOW)),
        "epics board": [(c["column"], [x["key"] for x in c["cards"]]) for c in (await reads.board(repo, now=NOW))["columns"]],
        "epics": [(x["key"], x["column"], x["on_you"], x["stalled"]) for x in (await reads.project_epics(repo, project_key="DEMO", now=NOW))["epics"]],
        "evidence": [(r["key"], r["stage"], r["missing"]) for r in (await reads.evidence(repo, now=NOW))["rows"]],
        "status": await reads.project_status(repo, project_key="DEMO", now=NOW),
    }


async def test_old_and_new_rule_on_one_board(repo, mixed, monkeypatch):
    new = await everything(repo)
    with monkeypatch.context() as m:
        m.setattr(derive, "only_waits", lambda task, items: False)
        old = await everything(repo)
    hidden = {k for k, (w, o, days) in mixed.items() if (w, o, days) == ("none", "done", 9)}  # Done leaves the board after 7 days
    changed = {k for k in set(mixed) - hidden if old["column"][k] != new["column"][k]}
    assert changed == {k for k, (w, o, _) in mixed.items() if w in ("booked", "due", "overdue", "nothing booked") and o in STILL_WAITS}
    assert {old["column"][k] for k in changed} == {("in_progress", "in_progress")}
    assert {new["column"][k] for k in changed} == {("waiting", "waiting")}
    for k in changed:
        assert not new["view"][k]["waits_on_you"] and new["view"][k]["wait"]
    # no task is lost, and every list but the one with the new group is the same
    assert set(new["column"]) == set(old["column"]) == set(mixed) - hidden
    for name in ("epic page", "epic", "needs", "stalled", "epics board", "epics", "evidence"):
        assert new[name] == old[name], name
    assert {k: v["stalled"] for k, v in new["view"].items()} == {k: v["stalled"] for k, v in old["view"].items()}
    # the status page: each task in one group still, and those that left the others are in Waiting
    a, b = old["status"], new["status"]
    assert b["needs"] == a["needs"] and b["not_started"] == a["not_started"] and b["release"] == a["release"]
    gone = {t["key"] for g in a["forgotten"] for t in g["tasks"]} - {t["key"] for g in b["forgotten"] for t in g["tasks"]}
    assert gone == {k for k in changed if mixed[k][2] == 9 and mixed[k][0] in ("booked", "due")}  # it goes on by itself, so nobody forgot it
    total = lambda s: sum(s["headline"][k] for k in ("moving", "waiting", "forgotten", "waits_on_you"))  # noqa: E731
    assert total(a) == total(b) and a["headline"]["waiting"] == 0
    assert gone <= {w["key"] for w in b["waiting"]} <= changed and len(b["waiting"]) == b["headline"]["waiting"]


async def test_a_question_about_the_task_is_his_turn_not_waiting(repo):
    t = await mk_task(repo)
    await add(repo, t, 1, waits(), NOW - H)
    assert (await reads.load_tasks(repo))[0]["derived"].status == "waiting"
    await repo.execute("insert into decisions(reply_code, external_id, project_id, task_id, question, status, source, created_at, updated_at, status_at, seq) "
                       "values('D-1', 'D-1', 1, ?, 'A or B?', 'open', 'asks', 1, 1, 1, 1)", (t,))
    assert (await reads.load_tasks(repo))[0]["derived"].status == "in_progress"


async def test_it_is_in_progress_again_as_soon_as_a_worker_runs(repo):
    t = await mk_task(repo)
    await add(repo, t, 1, waits(), NOW - H)
    await add(repo, t, 2, RUN, NOW)
    assert (await reads.load_tasks(repo))[0]["derived"].status == "in_progress"


async def test_next_of_an_epic_takes_the_running_task_then_the_one_that_goes_on_first(repo):
    e = await mk_epic(repo)
    later, sooner, todo = [await mk_task(repo, epic_id=e, summary=s, last=NOW - H) for s in ("later", "sooner", "to do")]
    await add(repo, later, 1, waits(NOW + 3 * D), NOW)
    await add(repo, sooner, 2, waits(NOW + D), NOW - H)
    up = (await reads.epic_detail(repo, key="DEMO-E1", now=NOW))["epic"]["next_up"]
    assert (up["kind"], up["title"], up["wait"]["until"]) == ("waiting", "sooner", NOW + D)
    await add(repo, todo, 3, RUN, NOW - 2 * H)
    up = (await reads.epic_detail(repo, key="DEMO-E1", now=NOW))["epic"]["next_up"]
    assert (up["kind"], up["title"], "wait" in up) == ("in_progress", "to do", False)


async def test_the_status_page_lists_what_needs_a_look_first(repo):
    for s, until in (("nothing booked", None), ("later", NOW + D), ("overdue", NOW - 5 * H)):
        await add(repo, await mk_task(repo, summary=s, last=NOW - 6 * H), 1 + len(s), waits(until), NOW - 6 * H)
    out = await reads.project_status(repo, project_key="DEMO", now=NOW)
    assert [(w["summary"], w["wait"]["state"]) for w in out["waiting"]] == [("overdue", "overdue"), ("nothing booked", "none"), ("later", "booked")]


def test_waiting_is_never_stored():
    assert "waiting" not in TASK_STATUSES and set(derive.OPEN_STATUSES) - set(TASK_STATUSES) == {"waiting"}


# --- a list of the open statuses without Waiting loses tasks ---

OPEN = {"todo", "in_progress", "review"}
# These compare the stored status, which is never Waiting, or an epic's column, which has none.
STORED = {"ask_tasks.py", "autofile.py", "autofile_match.py", "empty_tasks.py", "model.py", "question_links.py", "reader.py", "writes.py"}
EPICS = {"projectNav.ts", "useNav.ts", "Unfiled.tsx"}


def test_every_other_list_of_open_statuses_has_waiting():
    short = set()
    for f in (ROOT / "worker/src/loopboard").rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text())):
            if isinstance(n, (ast.Tuple, ast.List, ast.Set)):
                said = {x.value for x in n.elts if isinstance(x, ast.Constant)}
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and "status in (" in n.value:
                said = set(re.findall(r"'(\w+)'", n.value))
            else:
                continue
            if OPEN <= said and not {"waiting", "blocked", "ready"} & said:  # with those two it lists a record's states or an evidence stage
                short.add(f.name)
    assert short <= STORED, short - STORED
    web = set()
    for f in (ROOT / "web/src").rglob("*.ts*"):
        if ".test." in f.name or "test" in f.parent.name:
            continue
        for m in re.finditer(r"\[[^\[\]]*\]", f.read_text()):
            said = set(re.findall(r"'(\w+)'", m[0]))
            if OPEN <= said and "waiting" not in said and "backlog" not in said:
                web.add(f.name)
    assert web <= EPICS, web - EPICS


def test_web_and_worker_share_the_open_statuses():
    ts = (ROOT / "web/src/format.ts").read_text()
    said = tuple(re.findall(r"'(\w+)'", re.search(r"export const OPEN_TASK = \[([^\]]*)\]", ts)[1]))
    assert said == derive.OPEN_STATUSES == reads.TASK_COLUMNS[:-1]
    assert tuple(re.findall(r"\['(\w+)', '", re.search(r"export const TASK_COLUMNS[^=]*= \[(.*?)\n\]", ts, re.S)[1])) == reads.TASK_COLUMNS
