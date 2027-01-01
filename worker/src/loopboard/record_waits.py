"""Gateway records that wait for a task, an epic or a project the board does not have yet.

A source on the gateway sends only what changed, so a record that names a task made an hour later is not sent again. The board
keeps such a record as it came (`record_waits`), in the transaction that stored it, and `retry` uses it once more when something
it names is there. That is what a source that sends everything every few minutes gets for free. It holds for every source, and
never touches a record that is filed, ignored by a person, or has a newer message by now."""
import json

from . import issue_links
from .ingest import EPIC_KEY, TITLE_KEY, _tasks_by_key

MOST = 20  # records tried in one pass; the others are next
OWN = "own task"


def _title_keys(record: dict) -> set[str]:
    """The keys of its own project in its title, and any that may be a ref of a task."""
    return set(TITLE_KEY.findall(record["title"]))


def _names(record: dict) -> bool:
    return bool(any(record.get(k) for k in ("project", "epic", "task", "own_task")) or _title_keys(record))


def stmts(source: str, name: str, m: dict) -> list:
    """For the end of the batch that stores the record, which the board knows by `name`: it waits while it is unfiled, or a question
    whose project is not here."""
    r = m["record"]
    out = [("delete from record_waits where source = ? and record = ?", (source, name))]
    if _names(r):
        out.append(("insert into record_waits(source, record, seq, at, body) select ?, ?, ?, ?, ? where exists (select 1 from items where source = ? "
                    "and external_id = ? and filing = 'unfiled') or exists (select 1 from decisions where source = ? and external_id = ? "
                    "and project_id is null and status = 'open')",
                    (source, name, m["seq"], m["at"], json.dumps(r, ensure_ascii=False), *(source, name) * 2)))
    return out


async def _there(repo, rows: list[dict]) -> dict[tuple, str]:
    """(source, record) -> what it names that the board has now, as one text. Nothing found: not in here."""
    keys = {k for r in rows for k in r["named"]}
    tasks = await _tasks_by_key(repo, {k for k in keys if "-" in k and not EPIC_KEY.fullmatch(k)})
    epics, projects, refs = set(), set(), {}
    if named := sorted(k for k in keys if EPIC_KEY.fullmatch(k)):
        epics = {e["key"] for e in await repo.query("select key from epics where manual_column != 'canceled' and key in (select value from json_each(?))", (json.dumps(named),))}
    if plain := sorted(k for k in keys if "-" not in k):
        projects = {p["key"] for p in await repo.query("select key from projects where key in (select value from json_each(?))", (json.dumps(plain),))}
    if loose := sorted(k for k in keys if k not in tasks and "-" in k):
        for t in await repo.query("select p.key as project, r.value as ref, t.key from tasks t join json_each(t.refs) r join projects p on p.id = t.project_id "
                                  "where t.status != 'canceled' and t.refs != '[]' and r.value in (select value from json_each(?))", (json.dumps(loose),)):
            refs[t["project"], t["ref"]] = t["key"]
    out = {}
    for r in rows:
        rec = r["record_"]
        mine = rec["project"] if rec.get("project") in projects else None
        hits = {k for k in (rec.get("task"), rec.get("epic")) if k and (k in tasks or k in epics)}
        for k in _title_keys(rec):
            if mine and k.rsplit("-", 1)[0] == mine and (k in tasks or k in epics) or (mine, k) in refs:
                hits.add(k)
        if rec.get("project") in projects and r["project_id"] is None:
            hits.add(rec["project"])
        if rec.get("own_task") and mine and r["waited"]:
            hits.add(OWN)
        if hits:
            out[r["source"], r["record"]] = ", ".join(sorted(hits))
    return out


async def retry(repo, *, now: int) -> int:
    """The cron: use each waiting record once more when something it names has come. Returns how many were tried."""
    from .gateway import use_again

    rows = await repo.query(
        "select w.source, w.record, w.seq, w.at, w.body, w.tried, i.id as item_id, i.filing, i.project_id, i.created_at, "
        "(select 1 from decisions d where d.source = w.source and d.external_id = w.record and d.project_id is null and d.status = 'open') as asks "
        "from record_waits w left join items i on i.source = w.source and i.external_id = w.record order by w.at, w.record")
    over = [[r["source"], r["record"]] for r in rows if r["filing"] != "unfiled" and not r["asks"]]
    if over:  # filed meanwhile, by a link, the filing rule or a person
        await repo.batch([("delete from record_waits where (source, record) in (select json_extract(value, '$[0]'), json_extract(value, '$[1]') from json_each(?))",
                           (json.dumps(over),))])
    left = [r for r in rows if [r["source"], r["record"]] not in over]
    if not left:
        return 0
    for r in left:
        r["record_"] = json.loads(r["body"])
        r["named"] = {r["record_"].get(k) for k in ("project", "epic", "task")} - {None} | _title_keys(r["record_"])
        r["waited"] = r["created_at"] is not None and now - r["created_at"] >= issue_links.ISSUE_WAIT_SECONDS
    there, n = await _there(repo, left), 0
    for r in left:
        found = there.get((r["source"], r["record"]))
        if found is None or found == r["tried"]:
            continue
        if n == MOST:
            break
        n += 1
        try:
            await use_again(repo, r["source"], {"id": "again", "seq": r["seq"], "at": r["at"], "type": "record.changed", "record": r["record_"]}, now=now)
        except Exception as e:  # noqa: BLE001 - one never stops the others, and the next pass tries this one again
            print(json.dumps({"level": "error", "at": "waits", "source": r["source"], "record": r["record"], "error": f"{type(e).__name__}: {e}"[:300]}))
            continue
        await repo.execute("update record_waits set tried = ? where source = ? and record = ? and seq = ?", (found, r["source"], r["record"], r["seq"]))
    return n
