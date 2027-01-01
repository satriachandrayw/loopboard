"""What a gateway source's records have to do with others (docs/contract.md, Links by address).

A record names the addresses it answers to, and links to others by theirs. Both are kept as sent (`record_addresses`,
`record_links`), so a link works whichever record comes first. `home` finds the task a record belongs on before it is written;
`settle` then brings what is already there in line: unfiled partners, follow-ups, questions and answers. It changes nothing
that is right already, so it runs after each delivery and again in the cron, which also catches what today's sources brought
since, what a person filed, and a delivery that stopped halfway.

A record of a source that sends no addresses is found by its page (`items.url`), when just one has it.
"""
import json
from datetime import UTC, datetime

from . import ask_tasks, empty_tasks, kinds, twins
from .ingest import EVENT, Sent, answer_stmts, ingest_items, link_stmts
from .model import ItemIn, parse_ts
from .recompute import recompute_epics

TOGETHER = ("delivered_by", "delivers", "worked_by", "requested_by")  # both on one task
BY_CHANGE = ("delivered_by", "delivers")  # of these only inside one project: an item may list changes of many, and each stays in its own
CODE = "code:"
RECENT = 86400  # a question of today's sources that is over still goes where it was asked this long after it was asked
_WEB = ("http://", "https://")

# `<source> <record>` of the record that answers to an address: the first that claimed it, else the one item with that
# page. A question is found by its code as well.
OWNER = ("coalesce((select a.source || ' ' || a.record from record_addresses a where a.address = {x} order by a.id limit 1), "
         "(select case when count(*) = 1 then max(i.source || ' ' || i.external_id) end from items i where i.url = {x}), "
         "(select d.source || ' ' || d.external_id from decisions d where {x} like 'code:%' and d.reply_code = substr({x}, 6)))")
_TASK = ("t.id as task_id, t.key as task_key, t.project_id as task_project_id, t.epic_id as task_epic_id, "
         "(select key from projects where id = t.project_id) as task_project_key, t.status as task_status")
# `made_from`: the piece of work its task was made from, as `<source> <record>`.
_MADE_FROM = (f"(select o.source || ' ' || o.external_id from items o where o.id = t.origin_item_id and {kinds.sql_is('o', 'work')}) as made_from")
RECORDS_SQL = ("select i.id, i.source, i.external_id, i.record_kind, i.filing, i.catch_all, i.task_id as filed_to, "
               "(select key from projects where id = i.project_id) as project_key, " + _MADE_FROM + ", " + _TASK +
               " from (select distinct value from json_each(?)) j cross join items i on i.source = substr(j.value, 1, instr(j.value, ' ') - 1) "
               "and i.external_id = substr(j.value, instr(j.value, ' ') + 1) left join tasks t on t.id = i.task_id")
QUESTIONS_SQL = ("select d.id, d.reply_code, d.source, d.external_id, d.status, d.task_id, d.epic_id, d.project_id, d.link_how, d.asked_ref, "
                 "d.answer_url, " + kinds.sql_place("d") + " as place, (select key from projects where id = d.project_id) as project_key, "
                 "(select t.epic_id from tasks t where t.reply_code = d.reply_code limit 1) as ask_epic_id "
                 "from (select distinct value from json_each(?)) j cross join decisions d on d.reply_code = j.value")
LINKS_SQL = f"select l.id, l.source || ' ' || l.record as me, l.type, l.address, l.seen_in, {OWNER.format(x='l.address')} as other from record_links l "


# The gateway's questions among these records (`<source> <record>`).
AT_SOURCE_SQL = ("select j.value as ref, d.reply_code from (select distinct value from json_each(?)) j cross join decisions d "
                 "on d.source = substr(j.value, 1, instr(j.value, ' ') - 1) and d.external_id = substr(j.value, instr(j.value, ' ') + 1) "
                 "where d.answer_url is not null")


def address_of(r: dict) -> list[str]:
    """Every address the record answers to, its page included."""
    code = (r.get("question") or {}).get("code")
    return list(dict.fromkeys([*(r.get("addresses") or ()), *([r["url"]] if r.get("url") else []), *([CODE + code] if code else [])]))


def store_stmts(source: str, r: dict, unread) -> list:
    """The record's addresses, links and answers as sent: what is new comes in, what is no longer named goes. An answer
    only ever comes in."""
    rid, out = r["id"], []
    if "addresses" not in unread:
        mine = json.dumps(list(r.get("addresses") or ()))
        out += [("delete from record_addresses where source = ? and record = ? and address not in (select value from json_each(?))", (source, rid, mine)),
                ("insert or ignore into record_addresses(address, source, record) select value, ?, ? from json_each(?)", (source, rid, mine))]
    if "links" not in unread:
        links = json.dumps([[k["type"], k["to"], k.get("in") or ""] for k in r.get("links") or ()])
        out += [("delete from record_links where source = ? and record = ? and not exists (select 1 from json_each(?) j where "
                 "json_extract(j.value, '$[0]') = type and json_extract(j.value, '$[1]') = address and json_extract(j.value, '$[2]') = seen_in)",
                 (source, rid, links)),
                ("insert or ignore into record_links(source, record, type, address, seen_in) select ?, ?, json_extract(value, '$[0]'), "
                 "json_extract(value, '$[1]'), json_extract(value, '$[2]') from json_each(?) order by key", (source, rid, links))]
    if "asked_here" not in unread:
        asked = json.dumps([{**a, "at": parse_ts(a["at"]), "options": json.dumps(a.get("options") or [], ensure_ascii=False)} for a in r.get("asked_here") or ()],
                           ensure_ascii=False)
        out += [("update record_asks set open = 0 where source = ? and record = ? and open = 1 and address not in "
                 "(select json_extract(value, '$.address') from json_each(?))", (source, rid, asked)),
                ("insert into record_asks(address, source, record, place, at, options, open) select json_extract(value, '$.address'), ?, ?, "
                 "json_extract(value, '$.in'), json_extract(value, '$.at'), json_extract(value, '$.options'), coalesce(json_extract(value, '$.open'), 0) "
                 "from json_each(?) where true on conflict(address) do update set open = excluded.open, record = excluded.record "
                 "where source = excluded.source and (open != excluded.open or record != excluded.record)", (source, rid, asked))] if asked != "[]" else [
                     ("update record_asks set open = 0 where source = ? and record = ? and open = 1", (source, rid))]
    if r.get("answers"):
        out.append(("insert or ignore into record_answers(source, record, ref, address, text, at, by) select ?, ?, json_extract(value, '$.id'), "
                    "json_extract(value, '$.to'), json_extract(value, '$.text'), json_extract(value, '$.at'), json_extract(value, '$.by') "
                    "from json_each(?)", (source, rid, json.dumps([{**a, "at": parse_ts(a["at"])} for a in r["answers"]]))))
    return out


def _task(row) -> dict | None:
    if row is None or row["task_id"] is None or row["task_status"] == "canceled" or row["filing"] == "ignored":
        return None
    return {"id": row["task_id"], "key": row["task_key"], "project_id": row["task_project_id"], "epic_id": row["task_epic_id"],
            "project_key": row["task_project_key"]}


async def _records(repo, refs) -> dict[str, dict]:
    refs = sorted({r for r in refs if r})
    rows = await repo.query(RECORDS_SQL, (json.dumps(refs),)) if refs else []
    return {f"{r['source']} {r['external_id']}": r for r in rows}


def _elsewhere(type_: str, project: str | None, other: dict, sent: str | None = None) -> bool:
    """Whether this link leads out of the project a record came with. `sent`: the project the other one came with, which is not its
    task's when its request led it to another."""
    return type_ in BY_CHANGE and project is not None and (t := _task(other)) is not None and project not in (t["project_key"], sent)


def _one_task(rows, me: str | None = None) -> dict | None:
    """The task of all these records that have one, when it is one and the same. `me`: a piece of work (`<source> <record>`). It
    does not join the task that was made from another piece of work of its source: two items that share a change stay two tasks."""
    def other(r) -> bool:
        return me is not None and r["made_from"] not in (None, me) and r["made_from"].partition(" ")[0] == me.partition(" ")[0]
    tasks = {t["id"]: t for r in rows if (t := _task(r)) is not None and not other(r)}
    return next(iter(tasks.values())) if len(tasks) == 1 else None


async def home(repo, source: str, r: dict, unread) -> dict | None:
    """The task this record's links lead to, from its side and from the others', else None."""
    me, kind = f"{source} {r['id']}", r["kind"]
    asked = ((r.get("question") or {}).get("asked_in") or {}).get("address")
    out = [[k["type"], k["to"], k.get("in") or ""] for k in r.get("links") or ()]
    named = address_of(r)
    rows = []
    if named or out or asked or "links" in unread or "addresses" in unread:
        rows = await repo.query(
            f"select 'out' as side, json_extract(j.value, '$[0]') as type, '' as seen_in, {OWNER.format(x="json_extract(j.value, '$[1]')")} as other "
            "from json_each(?) j union all "
            f"select 'out', l.type, '', {OWNER.format(x='l.address')} from record_links l where ? and l.source = ? and l.record = ? union all "
            "select 'in', l.type, l.seen_in, l.source || ' ' || l.record from record_links l where (l.address in (select value from json_each(?)) "
            "or l.address in (select address from record_addresses where source = ? and record = ?)) "
            f"and coalesce({OWNER.format(x='l.address')}, ?) = ?",
            (json.dumps(out + ([["asked", asked, ""]] if asked else [])), int("links" in unread), source, r["id"], json.dumps(named), source, r["id"], me, me))
    if kind == "follow_up" and not any(x["type"] == "about" for x in rows):
        return await _catch_all(repo, source)
    recs = await _records(repo, (x["other"] for x in rows if x["other"] != me))

    def of(side, *types):
        return [recs[x["other"]] for x in rows if x["side"] == side and x["type"] in types and x["other"] in recs
                and not _elsewhere(x["type"], r.get("project"), recs[x["other"]])]
    if kind in ("question", "follow_up"):
        hit = next((t for x in of("out", "about") if (t := _task(x))), None)
        if hit is None and kind == "question":
            hit = next((t for x in of("out", "asked") if (t := _task(x))), None)
            told = [recs[x["other"]] for x in rows if x["side"] == "in" and x["type"] == "asks" and x["other"] in recs
                    and x["seen_in"] in ("", asked)]
            hit = hit or next((t for x in told if (t := _task(x))), None)
        return hit or (await _catch_all(repo, source) if kind == "follow_up" else None)
    return _one_task(of("out", *TOGETHER) + of("in", *TOGETHER), me if kind == "work" else None)


async def _catch_all(repo, source: str) -> dict | None:
    rows = await repo.query(f"select i.filing, {_TASK} from items i join tasks t on t.id = i.task_id where i.source = ? and i.catch_all = 1 "
                            "order by i.id limit 1", (source,))
    return _task(rows[0]) if rows else None


async def closing(repo) -> dict[str, list[str]]:
    """What the open records say they will close: a hint for the filing rule (autofile_match.py), no more."""
    out: dict[str, list] = {}
    for k in await repo.query(LINKS_SQL + "where l.type = 'closes' and exists (select 1 from items i where i.source = l.source "
                              "and i.external_id = l.record and i.filing = 'unfiled') order by l.id"):
        if k["other"]:
            out.setdefault(k["me"], []).append(k["other"])
    return out


async def settle(repo, *, touched: list[tuple[str, dict]] | None = None, actor: str, via: str, now: int) -> int:
    """Bring what is linked to these records in line (`touched`: (source, record) pairs), or everything still open.
    Returns how many records, questions and answers changed."""
    if touched is None:
        where, args = ("where exists (select 1 from items i where i.source = l.source and i.external_id = l.record "
                       "and i.status_category not in ('done', 'canceled')) order by l.id"), ()
        asked_where, asked_args = "", ()
    else:
        named = json.dumps(sorted({a for _, r in touched for a in address_of(r)}))
        mine = json.dumps([f"{s} {r['id']}" for s, r in touched])
        rows = "(select substr(value, 1, instr(value, ' ') - 1) as s, substr(value, instr(value, ' ') + 1) as r from json_each(?))"
        where = (f"where l.id in (select k.id from {rows} m join record_links k on k.source = m.s and k.record = m.r union "
                 "select k.id from record_links k where k.address in (select value from json_each(?)) union "
                 f"select k.id from {rows} m join record_addresses a on a.source = m.s and a.record = m.r join record_links k on k.address = a.address) order by l.id")
        args = (mine, named, mine)
        asked_where = ("and (d.reply_code in (select substr(value, 6) from json_each(?) where value like 'code:%') "
                       "or d.asked_ref in (select value from json_each(?)) or exists (select 1 from json_each(?) j "
                       "where j.value = d.source || ' ' || d.external_id))")
        places = {*json.loads(named), *[a["address"] for a in await repo.query(
            f"select a.address from {rows} m join record_addresses a on a.source = m.s and a.record = m.r", (mine,))]}
        asked_args = (named, json.dumps(sorted(places | {kinds.bare_place(a) for a in places})), mine)
    links = await repo.query(LINKS_SQL + where, args)
    # Questions without a place: where they were asked, and what they are about. One of today's sources counts while it is open or
    # was asked within a day, or when an agent's run asked it; what a person undid stays.
    lost = await repo.query(f"select reply_code, me, {OWNER.format(x='place')} as other from (select d.id, d.reply_code, d.source || ' ' || d.external_id as me, "
                            f"{kinds.sql_place('d')} as place from decisions d where d.task_id is null and d.epic_id is null and "
                            "(d.answer_url is not null and d.status = 'open' or d.answer_url is null and d.link_how != 'manual' and "
                            f"(d.asked_kind = '{kinds.CHAT}' and (d.status = 'open' or d.created_at >= ?) or d.asked_kind = '{kinds.RUN}' and d.created_at >= ?)) "
                            f"{asked_where}) order by id", (now - RECENT, now - twins.WEEKS, *asked_args))
    twin_of = await _twins(repo, now)
    answers = await repo.query(
        "select n.id, n.source || ':' || n.record as item, n.source, n.ref, n.text, n.at, n.by, n.address, "
        f"case when n.address like 'code:%' then substr(n.address, 6) end as code, {OWNER.format(x='n.address')} as other "
        "from record_answers n where n.used = 0 and not (n.at < ? and exists (select 1 from record_asks k where k.address = n.address)) "
        "order by n.at desc, n.id desc limit 500", (now - twins.WEEKS,))
    answers.reverse()  # the newest 500, for some wait for a question that never comes; the first of them counts
    for a in answers:
        a["code"] = a["code"] or twin_of.get(a["address"], {}).get("code")
    recs = await _records(repo, [x for k in links for x in (k["me"], k["other"])] + [q["other"] for q in lost] + [x["me"] for x in twin_of.values()])
    about = {k["me"] for k in links if k["type"] == "about"} | {a["other"] for a in answers if a["code"] is None and a["other"]}
    at_source = {r["ref"]: r["reply_code"] for r in (await repo.query(AT_SOURCE_SQL, (json.dumps(sorted(about)),)) if about else [])}
    for a in answers:
        a["code"] = a["code"] or at_source.get(a["other"])
    asks = [k for k in links if k["type"] == "asks" and k["address"].startswith(CODE)]
    want = {k["address"][len(CODE):] for k in asks} | {q["reply_code"] for q in lost} | set(at_source.values()) | {a["code"] for a in answers if a["code"]} \
        | {x["code"] for x in twin_of.values()}
    known = {q["reply_code"]: q for q in (await repo.query(QUESTIONS_SQL, (json.dumps(sorted(want)),)) if want else [])}
    by_ref = {f"{q['source']} {q['external_id']}": q for q in known.values()}
    stmts, epics, n = [], set(), 0

    # 1. Records that belong together: one without a task goes where the others are, when that is one task.
    others: dict[str, list] = {}
    for k in links:
        if k["type"] in TOGETHER and k["other"] and k["other"] != k["me"]:
            others.setdefault(k["me"], []).append((k["type"], k["other"]))
            others.setdefault(k["other"], []).append((k["type"], k["me"]))
    came_with = {f"{s} {r['id']}": r.get("project") for s, r in touched or ()}
    for ref, partners in others.items():
        r = recs.get(ref)
        if r is None or r["filing"] != "unfiled" or kinds.is_(r, "question", "context"):
            continue
        t = _one_task([recs[p] for type_, p in partners if p in recs and not _elsewhere(type_, r["project_key"], recs[p], came_with.get(p))], ref if kinds.is_(r, "work") else None)
        if t:
            stmts += _file(r, t, actor=actor, via=via, now=now, only="and filing = 'unfiled'")
            epics.add(t["epic_id"])
            n += 1
    # 2. A follow-up goes to the first record it is about that has a task.
    placed = set()
    for k in links:
        r = recs.get(k["me"])
        if k["type"] != "about" or r is None or not kinds.is_(r, "follow_up") or k["me"] in placed:
            continue
        t = _task(recs.get(k["other"]))
        if t is None:
            continue
        placed.add(k["me"])
        if r["filed_to"] != t["id"]:
            stmts += _file(r, t, actor=actor, via=via, now=now)
            stmts += empty_tasks.cancel_stmts(r["filed_to"], to=t["key"], item=r, actor=actor, via=via, now=now)
            epics |= {t["epic_id"], r["task_epic_id"]}
            n += 1
    # 3. A question without a place: what it is about, where it was asked, who says it was asked for them.
    asked_in = [(known.get(x["reply_code"]), x["other"], "asked in") for x in lost if x["other"]]
    asked_by = [(q, k["me"], "asked by", k["seen_in"]) for k in asks if (q := known.get(k["address"][len(CODE):])) and k["seen_in"] in ("", q["place"])]
    # A record that names it now comes before one that heard of it in a chat.
    asked_by = [*(x[:3] for x in asked_by if not x[3]), *((known.get(x["code"]), x["me"], "asked without its code on") for x in twin_of.values()),
                *(x[:3] for x in asked_by if x[3])]
    today = lambda rows, yes: [x for x in rows if x[0] is not None and (x[0]["answer_url"] is None) == yes]  # noqa: E731
    for q, other, why in (*((by_ref.get(k["me"]), k["other"], "about") for k in links if k["type"] == "about"),
                          *today(asked_in, False), *asked_by, *today(asked_in, True)):
        t = _task(recs.get(other))
        if q is None or t is None or q["task_id"] is not None or q["epic_id"] is not None or q["answer_url"] is None and q["link_how"] == "manual":
            continue
        if q["project_id"] not in (None, t["project_id"]) and q["link_how"] != "project":
            continue
        stmts += link_stmts(q, "?", t["id"], project_id=t["project_id"], project_key=t["project_key"],
                            why=f"{why} {other.replace(' ', ':', 1)}", actor=actor, via=via, now=now)
        stmts += [*_follow(q["reply_code"], actor=actor, via=via, now=now)]
        q["task_id"] = t["id"]
        epics |= {t["epic_id"], q["ask_epic_id"]}
        n += 1
    # 4. The owner's answers: the first one closes an open question. One that is answered on its card at the source is not
    #    closed from here: that source says itself what became of it.
    for a in answers:
        q = known.get(a["code"])
        if q is None:
            continue
        if q["status"] == "open" and (q["answer_url"] is not None or not kinds.source(q["source"]).cards_on_record):
            stmts += answer_stmts(q["reply_code"], text=a["text"], by=a["by"], at=a["at"], ref=a["ref"], item=a["item"], source=a["source"],
                                  actor=actor, via=via, now=now)
            q["status"] = "answered"
            epics.add(q["ask_epic_id"])
            n += 1
        stmts.append(("update record_answers set used = 1 where id = ?", (a["id"],)))
    for at in range(0, len(stmts), 200):
        await repo.batch(stmts[at:at + 200])
    n += await _ask(repo, actor=actor, via=via, now=now)
    await recompute_epics(repo, epics - {None}, actor=actor, via=via, now=now)
    return n


async def _twins(repo, now: int) -> dict[str, dict]:
    """The questions asked on a record without their code, each with the question it is (twins.py), by its own address. A question it
    was joined to once stays."""
    rows = await repo.query("select address, source || ' ' || record as me, place, at, options, code from record_asks where at >= ? order by at, address", (now - twins.WEEKS,))
    new = [r | {"chat": kinds.bare_place(r["place"]), "choices": json.loads(r["options"])} for r in rows if r["code"] is None]
    new = [r for r in new if r["choices"]]
    if new:
        taken = {r["code"] for r in rows}
        places = json.dumps(sorted({p for r in new for p in (r["chat"], r["place"])}))
        there = [{**d, "asked_ref": kinds.bare_place(d["asked_ref"])} for d in await repo.query(
            twins.SQL.format(mirror_epic=ask_tasks.MIRROR_EPIC, chat=kinds.CHAT), (new[0]["at"] - twins.WINDOW, new[-1]["at"] + twins.WINDOW, places))]
        found = twins.join([twins.Ask(r["chat"], r["at"], r["choices"]) for r in new], [d for d in there if d["reply_code"] not in taken])
        for n, code in found.items():
            new[n]["code"] = code
        if found:
            await repo.batch([("update record_asks set code = ? where address = ? and code is null", (code, new[n]["address"])) for n, code in found.items()])
    return {r["address"]: {"me": r["me"], "code": r["code"]} for r in (*rows, *new) if r["code"]}


# A gateway question that came before its place has no item and no task of its own yet, and those are what Needs you lists.
UNASKED_SQL = ("select d.source, d.external_id, d.reply_code, d.question, d.answer_how, d.answer_url, d.created_at, json_extract(d.said, '$.title') as title, p.key as project_key "
               "from decisions d join projects p on p.id = d.project_id where d.answer_url is not null and d.status = 'open' "
               "and not exists (select 1 from items i where i.source = d.source and i.external_id = d.external_id) order by d.id limit 100")


async def _ask(repo, *, actor, via, now) -> int:
    """Once a link or a person has given such a question its project, it is stored as if it had come after its place."""
    rows = await repo.query(UNASKED_SQL)
    for q in rows:
        at = datetime.fromtimestamp(min(q["created_at"], now), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        it = ItemIn(external_id=q["external_id"], title=q["title"] or q["question"], url=q["answer_url"] or None, status_category="todo", waiting_on="human:owner",
                    last_activity_at=at, project_key=q["project_key"], question=q["question"], answer_how=q["answer_how"], reply_code=q["reply_code"])
        await ingest_items(repo, source=q["source"], items=[it], actor=actor, via=via, now=now, sent=Sent(kind="question", stmts=[]))
        await repo.batch(_follow(q["reply_code"], actor=actor, via=via, now=now))  # into the epic of the task it is about
    if rows:
        epics = await repo.query("select distinct epic_id from tasks where epic_id is not null and reply_code in (select value from json_each(?))",
                                 (json.dumps([q["reply_code"] for q in rows]),))
        await recompute_epics(repo, {e["epic_id"] for e in epics}, actor=actor, via=via, now=now)
    return len(rows)


def _follow(code, *, actor, via, now) -> list:
    return ask_tasks.project_stmts([code], actor=actor, via=via, now=now) + ask_tasks.epic_stmts([code], actor=actor, via=via, now=now)


def _file(r, t, *, actor, via, now, only="") -> list:
    filing = "epic" if t["epic_id"] else "standalone"
    payload = {"filing": filing, "epic_id": t["epic_id"], "project_id": t["project_id"], "task_key": t["key"], "by": "link"}
    return [
        (f"update items set task_id = ?, epic_id = ?, project_id = ?, filing = ?, updated_at = ? where id = ? {only}",
         (t["id"], t["epic_id"], t["project_id"], filing, now, r["id"])),
        (EVENT + "select ?, ?, ?, 'item', ?, 'item.filed', ? where changes() > 0", (now, actor, via, r["id"], json.dumps(payload))),
    ]
