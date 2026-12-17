"""0009 closes the hermes-asks tasks whose decision already closed (the one-off for ask_tasks)."""
import json

from loopboard.db import Repo
from tests.fakes.d1 import FakeD1

UPTO = "0008_auto_filing.sql"
MIGRATION = "0009_close_decided_ask_tasks.sql"


async def seeded():
    db = FakeD1()
    db.apply_migrations(upto=UPTO)
    repo = Repo(db)
    await repo.execute("insert into projects(key, name, created_at) values ('DEMO', 'DEMO', 1)")
    seq = 0

    async def ask(code, dstatus, *, tstatus="todo", source="hermes-asks", origin=True, status_at=500, merged=False):
        nonlocal seq
        seq += 1
        await repo.execute(
            "insert into items(source, external_id, project_id, filing, title, status_category, last_activity_at, "
            "created_at, updated_at) values (?, ?, 1, 'standalone', ?, 'done', 100, 1, 1)", (source, code, code))
        iid = (await repo.first("select id from items where source = ? and external_id = ?", (source, code)))["id"]
        await repo.execute(
            "insert into tasks(project_id, seq, key, summary, description, done_when, status, owner, waiting_on, "
            "reporter, origin_item_id, last_activity_at, created_at, updated_at, question, answer_how, reply_code, "
            "ask_kind, merged_into) values (1, ?, ?, ?, 'd', 'w', ?, ?, 'human:owner', 'r', ?, 200, 1, 1, 'Q?', 'A', ?, "
            "'decide', ?)",
            (seq, f"DEMO-{seq}", code, tstatus, source, iid if origin else None, code, 1 if merged else None))
        if dstatus is not None:
            await repo.execute(
                "insert into decisions(reply_code, project_id, question, status, source, external_id, created_at, "
                "updated_at, status_at, seq) values (?, 1, 'Q?', ?, ?, ?, 1, 1, ?, ?)",
                (code, dstatus, source, code, status_at, seq))
        return f"DEMO-{seq}"

    keys = {
        "answered": await ask("D-1", "answered", status_at=900),
        "moot": await ask("D-2", "moot"),
        "expired": await ask("D-3", "expired"),
        "dropped": await ask("D-4", "dropped"),
        "picked_up": await ask("D-5", "picked_up"),
        "done": await ask("D-6", "done"),
        "failed": await ask("D-7", "failed"),
        "in_progress": await ask("D-8", "answered", tstatus="in_progress"),
        "open": await ask("D-9", "open"),
        "hand_canceled": await ask("D-10", "answered", tstatus="canceled"),
        "already_done": await ask("D-11", "moot", tstatus="done"),
        "other_source": await ask("D-12", "answered", source="kanban"),
        "no_origin": await ask("D-13", "answered", origin=False),
        "no_decision": await ask("D-14", None),
        "merged": await ask("D-15", "answered", merged=True),
    }
    return db, repo, keys


async def tasks(repo):
    return {r["key"]: r for r in await repo.query("select * from tasks order by id")}


async def test_0009_closes_only_open_hermes_ask_tasks_of_closed_decisions():
    db, repo, keys = await seeded()
    before = await tasks(repo)
    db.apply_migrations(upto=MIGRATION)
    after = await tasks(repo)
    want = {"answered": "done", "moot": "canceled", "expired": "canceled", "dropped": "canceled",
            "picked_up": "done", "done": "done", "failed": "done", "in_progress": "done"}
    for name, key in keys.items():
        if name in want:
            assert after[key]["status"] == want[name], name
        else:
            assert after[key] == before[key], name  # untouched, every column
    a = after[keys["answered"]]
    # Confirmed when its decision was answered; activity is the later of the task's and the decision's.
    assert (a["done_confirmed_at"], a["last_activity_at"]) == (900, 900)
    m = after[keys["moot"]]
    assert (m["done_confirmed_at"], m["last_activity_at"], m["waiting_on"]) == (None, 500, "human:owner")


async def test_0009_writes_one_reasoned_event_per_closed_task():
    db, repo, keys = await seeded()
    db.apply_migrations(upto=MIGRATION)
    rows = await repo.query("select e.*, t.key from events e join tasks t on t.id = e.subject_id "
                            "where e.subject_type = 'task' and e.kind = 'task.status_changed' order by e.id")
    assert len(rows) == 8
    by_key = {r["key"]: r for r in rows}
    ev = by_key[keys["answered"]]
    assert (ev["actor"], ev["via"]) == ("migration", "migration") and ev["at"] > 1_700_000_000
    assert json.loads(ev["payload"]) == {"from": "todo", "to": "done", "reason": "Decision D-1 answered",
                                         "decision": "D-1"}
    assert json.loads(by_key[keys["expired"]]["payload"]) == {
        "from": "todo", "to": "canceled", "reason": "Decision D-3 expired", "decision": "D-3"}
    assert json.loads(by_key[keys["in_progress"]]["payload"])["from"] == "in_progress"


async def test_0009_leaves_other_tables_alone():
    db, repo, _ = await seeded()
    snap = {t: await repo.query(f"select * from {t} order by rowid") for t in ("items", "decisions", "projects")}
    db.apply_migrations(upto=MIGRATION)
    assert {t: await repo.query(f"select * from {t} order by rowid") for t in snap} == snap
