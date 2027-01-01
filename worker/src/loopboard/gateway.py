"""The board's end of the gateway (docs/gateway.md): takes stored messages and changes the board, each one once.

The gateway numbers a source's messages (`seq`). The board keeps, per record, the number of the last one it used, and writes
it in the same transaction as the change. A message that comes twice, or after a newer one, changes nothing.

A record becomes an item of its kind, and the board's rules ask that kind (kinds.py). A question becomes a decision as well,
a project's notes only its context. record_links.py does what the links, addresses and answers say. What the board can't use
is refused with the reason, so it stays at the gateway and nothing is lost."""
import hashlib
import json
from datetime import UTC, datetime

from pydantic import ValidationError as WrongShape

from . import ask_tasks, contexts, issue_links, kinds, record_links, record_waits, source_answers, source_runs
from .cards import SEQ
from .decisions import OPTION_MAX
from .ingest import DECISION_EVENT, EVENT, Sent, ingest_items
from .model import OPEN_CATEGORIES, DecisionIn, ItemIn, ProjectContextIn, ValidationError, parse_ts
from .recompute import _qs, chunks, recompute_epics

ACTOR = VIA = "gateway"
# `seq = ?`: the number this change was worked out from. Another one by now stops the whole transaction (the trigger refuses
# a number that does not rise), and the change is worked out again.
USED = ("insert into gateway_records(source, record, seq, message) values (?, ?, ?, ?) on conflict(source, record) "
        "do update set seq = case when seq = ? then excluded.seq else -1 end, message = excluded.message")
# The same guard for a record that is used once more: nothing may have come since.
STILL = ("insert into gateway_records(source, record, seq, message) select source, record, seq, message from gateway_records where source = ? and record = ? "
         "and seq != ? on conflict(source, record) do update set seq = -1")
TRIES = 4
# The record's field -> the item's, for those where a field that is left out is cleared.
PLAIN = {"source_state": "raw_status", "owner": "owner", "waits_on": "waiting_on", "blocked_reason": "blocked_reason",
         "next_step": "next_step", "url": "url"}


class Refused(Exception):
    """The board cannot use this message as it is, now or later."""


def _moved(e: Exception) -> bool:
    return "gateway: already used" in str(e)


async def _seq(repo, source: str, records: list[str]) -> dict[str, int]:
    out = {}
    for part in chunks(records):
        for r in await repo.query(f"select record, seq from gateway_records where source = ? and record in ({_qs(len(part))})", [source, *part]):
            out[r["record"]] = r["seq"]
    return out


def item(record: dict, *, source: str, at: int, projects: set[str]) -> ItemIn:
    """The record as the board's own item."""
    r, unread = record, set(record.get("not_read") or ())
    out = {"external_id": r["id"], "title": r["title"], "status_category": r["state"],
           "last_activity_at": r.get("last_activity_at") or _iso(at)}
    r = {**r, "url": r.get("url") or next((a for a in r.get("addresses") or () if a.startswith(("http://", "https://"))), None)}
    out |= {mine: r.get(theirs) for theirs, mine in PLAIN.items() if theirs not in unread}
    # A key the board does not have never stops a record.
    if r.get("project") in projects:
        out["project_key"] = r["project"]
    out |= {f"{k}_key": r[k] for k in ("epic", "task") if r.get(k)}
    if r["kind"] == "follow_up":
        out["follow_up"] = True
    if "labels" not in unread:
        out["labels"] = r.get("labels") or []
    if r.get("refs"):
        out["task_refs"] = r["refs"]
    if r.get("own_task"):
        out["own_task"] = True
    if r.get("text"):
        out["body"] = r["text"]
    if r.get("done_when"):
        out["task_done_when"] = r["done_when"]
    if r.get("progress"):
        out["progress"] = [{"ref": p["id"], **{k: p[k] for k in ("at", "by", "kind", "text")}} for p in r["progress"]]
    if beat := r.get("sign_of_life"):
        out |= {"beat_at": beat["at"], "beat_note": beat.get("note"), "beat_idle": beat.get("idle")}
    if "wait" in r:
        out["wait"] = {k: r["wait"].get(k) for k in ("until", "event")}
    if "change" not in unread:
        change = r.get("change") or {}
        out |= {mine: change.get(k) for k, mine in (("merged_at", "merged_at"), ("live_at", "live_at"), ("scope", "change_scope"),
                                                    ("branch", "branch"))}
    it = ItemIn(**out)
    if q := r.get("question"):
        # Set after the check: a question without a project is no fault here. It stays among the unsorted ones.
        it.question, it.answer_how, it.reply_code = q["text"], q.get("how_to_answer"), q.get("code") or own_code(source, r["id"])
        it.decision = decision(r, q)
    return it


def own_code(source: str, record: str) -> str:
    """The reply code of a question that has none."""
    return "q:" + hashlib.sha256(f"{source} {record}".encode()).hexdigest()[:12]


def option_words(q: dict) -> dict[str, str]:
    """Each choice of a question as the board shows it, by its id."""
    return {o["id"]: (f"{o['label']}: {o['note']}" if o.get("note") else o["label"]).strip()[:OPTION_MAX].strip() for o in q.get("options") or ()}


def decision(r: dict, q: dict) -> DecisionIn:
    words = option_words(q)
    at = {k: parse_ts(q[k]) if q.get(k) else None for k in ("asked_at", "answered_at", "closed_at")}
    place = q.get("asked_in")
    return DecisionIn(
        task=r.get("task") or r.get("epic"), options=list(words.values()), pick=words.get(q.get("pick")),
        status=q["status"], answer=q.get("answer"), answered_by=q.get("answered_by"), answered_via=kinds.stored_via(q.get("answered_via")),
        answered_at=at["answered_at"], created_at=at["asked_at"], closed_at=at["closed_at"], outcome_evidence=q.get("outcome"),
        context=q.get("details"), context_source=q.get("details_from"), context_drafted=bool(q.get("details_drafted")),
        optional=bool(q.get("optional")),
        asked_in=place and {"kind": kinds.stored_place(place["kind"]), "name": place.get("name"), "ref": place.get("address")})


def _iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat()


def _used(source: str, record: str, m: dict, was: int):
    return USED, (source, record, m["seq"], m["id"], was)


async def _name(repo, source: str, r: dict) -> tuple[str, list[str]]:
    """(the name the board knows the record by, the other names of rows that are this record). The name is its id, unless it says
    `shown_as`. So a source that moves to the gateway with ids that stay keeps the ids people see, and its rows: one that the old
    script stored under an address of the record (`<source>:<name>`) is this record."""
    rid, name = r["id"], r.get("shown_as")
    if r["kind"] in ("question", "context") or not name:
        return rid, []
    mine = [name, *(a.removeprefix(f"{source}:") for a in r.get("addresses") or () if a.startswith(f"{source}:"))]
    rows = await repo.query("select external_id, record, record_kind from items where source = ? and (record = ? or external_id in (select value from json_each(?)))",
                            (source, rid, json.dumps(mine)))
    of = {x["external_id"]: x["record"] or x["external_id"] if x["record_kind"] else rid for x in rows}  # whose each name is now
    name = mine[0] if of.get(mine[0], rid) == rid else rid
    return name, [n for n in dict.fromkeys([*mine, *of]) if of.get(n) == rid and n != name]


async def _request(repo, r: dict) -> tuple[str | None, bool]:
    """(the one request of today's source the record was made for, whether the board does not have it yet)."""
    asked = {q for k in r.get("links") or () if k["type"] == "requested_by" and (q := kinds.request_of(k["to"]))}
    if len(asked) != 1:
        return None, False
    [one] = asked
    return one, not await repo.query("select 1 from items where source = ? and external_id = ?", (issue_links.SOURCE, one))


async def use_again(repo, source: str, m: dict, *, now: int) -> None:
    """A record that waited (record_waits.py), as if it had come now. Not when a newer message about it has."""
    try:
        name = await _changed(repo, source, m, None, now)
    except Exception as e:
        if not _moved(e):
            raise
        return
    await record_links.settle(repo, touched=[(source, {**m["record"], "id": name})], actor=ACTOR, via=VIA, now=now)


async def _changed(repo, source: str, m: dict, was: int | None, now: int) -> str:
    """`was`: the number of the last message used about it; None for one that is used once more. Returns the record's name here."""
    r = m["record"]
    if r["kind"] == "context":
        await _context(repo, source, m, was, now)
        return r["id"]
    rid = r["id"]
    name, before = await _name(repo, source, r)
    r = {**r, "id": name}
    unread = frozenset(r.get("not_read") or ())
    place = await record_links.home(repo, source, r, unread)
    known = {r["project"]} if r.get("project") and await repo.query("select 1 from projects where key = ?", (r["project"],)) else set()
    if r["kind"] == "question":
        # The code is the question's name on the board, so it can't change under the owner's hands.
        had = await repo.query("select * from decisions where source = ? and external_id = ? order by id limit 1", (source, r["id"]))
        code = r["question"].get("code")
        if had and code and code != had[0]["reply_code"]:
            raise Refused(f"this question already has the code {had[0]['reply_code']}: ask under {code} as a new record")
        if had:
            r = {**r, "question": {**r["question"], "code": had[0]["reply_code"]}}
        said = json.dumps({**r["question"], "title": r["title"]}, sort_keys=True, ensure_ascii=False)
        q, more = source_answers.received(had[0] if had else None, r["question"], source=source, now=now)
        r = {**r, "question": q}
    if r["kind"] == "question" and not known and place:  # it belongs where the thing it is about is
        r, known = {**r, "project": place["project_key"]}, {place["project_key"]}
    it = item(r, source=source, at=min(m["at"], now), projects=known)
    it.former_ids = before or None
    request, awaits = await _request(repo, r)
    choices = next((a["options"] for a in r.get("asked_here") or () if a.get("open") and a.get("options")), None)
    used = _used(source, rid, m, was) if was is not None else (STILL, (source, rid, m["seq"]))
    stmts = record_links.store_stmts(source, r, unread)
    if it.question is not None:
        stmts.append(("update decisions set answer_url = ? where source = ? and external_id = ? and answer_url is not ?",
                      (it.url or "", source, r["id"], it.url or "")))
        stmts += [(f"update decisions set said = ?, seq = {SEQ} where source = ? and external_id = ? and said is not ?", (said, source, r["id"], said)), *more]
    await ingest_items(repo, source=source, items=[it], actor=ACTOR, via=VIA, now=now, sent=Sent(
        kind=r["kind"], place=place, catch_all=bool(r.get("catch_all")), keep=unread, request=request, awaits=awaits, choices=choices,
        record=rid if rid != name else None, stmts=[*stmts, *record_waits.stmts(source, name, m), used]))
    return name


async def _context(repo, source: str, m: dict, was: int, now: int) -> None:
    """What a project is about: its one page of notes, whichever source sent it last."""
    r = m["record"]
    c = r["context"]
    note = ProjectContextIn(project_key=r["project"], hub=c.get("page"), summary=c.get("summary"),
                            topics=[{"name": t["name"], "path": t.get("page"), "line": t.get("line")} for t in c.get("topics") or ()])
    if not await repo.query("select 1 from projects where key = ?", (r["project"],)):
        raise Refused(f"the board has no project {r['project']}")
    ids = await contexts.resolve(repo, [note])
    await repo.batch([
        ("delete from project_contexts where source = ? and record = ? and project_id != ?", (source, r["id"], ids[r["project"]])),
        *contexts.stmts(source=source, contexts=[note], projects=ids, now=now, record=r["id"]), _used(source, r["id"], m, was)])


async def _close(repo, source: str, ids: list[str], m: dict, now: int) -> None:
    """Take records off the open ones: gone, or missing from a complete listing. Nothing says they were done."""
    touched = set()
    for part in chunks(ids, 40):
        seqs = await _seq(repo, source, part)
        use = [i for i in part if seqs.get(i, -1) < m["seq"]]
        rows = {r["external_id"]: r for r in await repo.query(
            "select id, external_id, status_category, epic_id from items where source = ?1 and external_id in (select value from json_each(?2)) and record is null "
            "union all select id, external_id, status_category, epic_id from items where source = ?1 and record in (select value from json_each(?2))",
            (source, json.dumps(use)))} if use else {}
        stmts = [_used(source, i, m, seqs.get(i, -1)) for i in use]
        if use:
            stmts.append(("delete from project_contexts where source = ? and record in (select value from json_each(?))", (source, json.dumps(use))))
            stmts.append((source_answers.GONE, (source, json.dumps(use))))
            stmts.append(("delete from record_waits where source = ? and record in (select value from json_each(?))", (source, json.dumps([*use, *rows]))))
        for q in await repo.query(f"select reply_code, status from decisions where source = ? and external_id in ({_qs(len(use))}) and answer_url is not null "
                                  "and status = 'open'", [source, *use]) if use else ():
            stmts += [(f"update decisions set status = 'moot', outcome_evidence = 'Gone from its source', status_at = ?, updated_at = ?, seq = {SEQ} "
                       "where reply_code = ? and status = 'open'", (now, now, q["reply_code"])),
                      (DECISION_EVENT + "select id, ?, ?, ?, 'decision.updated', ? from decisions where reply_code = ? and changes() > 0",
                       (now, ACTOR, VIA, json.dumps({"from": "open", "status": "moot", "outcome_evidence": "Gone from its source"}), q["reply_code"])),
                      *ask_tasks.task_stmts(q["reply_code"], actor=ACTOR, via=VIA, now=now)]
        for r in rows.values():
            if r["status_category"] not in OPEN_CATEGORIES:
                continue
            payload = {"status_category": {"from": r["status_category"], "to": "canceled"}, "gone_from_source": True}
            stmts += [("update items set status_category = 'canceled', updated_at = ? where id = ?", (now, r["id"])),
                      (EVENT + "values (?, ?, ?, 'item', ?, 'item.updated', ?)", (now, ACTOR, VIA, r["id"], json.dumps(payload)))]
            if r["epic_id"]:
                touched.add(r["epic_id"])
        if stmts:
            await repo.batch(stmts)
    await recompute_epics(repo, touched, actor=ACTOR, via=VIA, now=now)


async def _use(repo, source: str, m: dict, was: int, now: int) -> str | None:
    """The name of the record it changed, as the board knows it."""
    if m["type"] == "record.changed":
        return await _changed(repo, source, m, was, now)
    elif m["type"] == "record.gone":
        await _close(repo, source, [m["record"]["id"]], m, now)
    elif m["type"] == "listing":
        await _close(repo, source, m["close"], m, now)
    elif m["type"] == "run.report":
        await source_runs.store(repo, source=source, run=source_runs.Run(**m["run"]), now=min(m["at"], now),
                                newest_with=_used(source, "", m, was))
    else:
        raise Refused(f"the board does not know the message `{m['type']}`")


async def _declared(repo, source: str, commands: list | None) -> None:
    """Keep what the source declared it accepts. A gateway that does not say it yet changes nothing."""
    if commands is not None:
        await repo.execute("insert into source_commands(source, commands) values (?, ?) on conflict(source) do update set "
                           "commands = excluded.commands where commands != excluded.commands", (source, json.dumps(sorted(commands))))


async def take_in(repo, body: dict, *, now: int) -> dict:
    """Use each message by itself, in order. `applied`: the board has it. `already`: it had it, or something newer.
    `refused`: it can never use it as it is. `failed`: something went wrong, so it is worth another try."""
    source, results = body["source"], []
    await _declared(repo, source, body.get("commands"))
    single = {m["id"]: m["record"]["id"] if "record" in m else "" for m in body["messages"] if m["type"] != "listing"}
    seqs = await _seq(repo, source, sorted(set(single.values())))
    names: dict[str, str | None] = {}
    for m in body["messages"]:
        said = {"id": m["id"], "result": "applied"}
        about = single.get(m["id"])  # None for a listing, which reads the numbers of its records itself
        try:
            for n in range(TRIES):
                if about is not None and seqs.get(about, -1) >= m["seq"]:
                    said["result"] = "already"
                    break
                try:
                    names[m["id"]] = await _use(repo, source, m, seqs.get(about, -1), now)
                except Exception as e:
                    if not _moved(e) or n == TRIES - 1:
                        raise
                    seqs |= await _seq(repo, source, [about]) if about is not None else {}
                    continue
                if about is not None:
                    seqs[about] = m["seq"]
                break
        except (Refused, ValidationError, WrongShape) as e:
            said |= {"result": "refused", "reason": _reason(e)}
        except Exception as e:  # noqa: BLE001 - one message never stops the ones beside it
            print(json.dumps({"level": "error", "at": "gateway", "source": source, "message": m["id"], "error": f"{type(e).__name__}: {e}"[:500]}))
            said |= {"result": "failed", "reason": f"{type(e).__name__}: {e}"[:300]}
        results.append(said)
    changed = {m["id"] for m, said in zip(body["messages"], results) if m["type"] == "record.changed" and said["result"] == "applied"}
    if changed:
        try:
            await record_links.settle(repo, touched=[(source, {**m["record"], "id": names[m["id"]]}) for m in body["messages"] if m["id"] in changed], actor=ACTOR, via=VIA, now=now)
        except Exception as e:  # noqa: BLE001 - the records are on the board; the cron does this part again
            print(json.dumps({"level": "error", "at": "gateway", "source": source, "step": "links", "error": f"{type(e).__name__}: {e}"[:500]}))
    return {"results": results}


def _reason(e: Exception) -> str:
    if isinstance(e, WrongShape):
        first = e.errors(include_url=False, include_input=False)[0]
        return f"{'.'.join(map(str, first['loc'])) or 'record'}: {first['msg']}"[:300]
    return str(e)[:300]


async def probe(repo, *, now: int) -> str:
    """`ok` when the board can write: the gateway asks this after a failure, to tell a bad message from a board in trouble."""
    await repo.batch([("insert or replace into gateway_records(source, record, seq, message) values ('', '', ?, 'probe')", (now,))])
    return "ok"
