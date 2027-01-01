"""What a board shows of one source, record by record, and how two boards differ. Used by compare.py and move.py."""
import json
import re
from dataclasses import asdict, dataclass

NAME = re.compile(r"[a-z][a-z0-9_-]{1,31}")

# One statement, so everything is from the same moment. {s} is the source. D1 takes at most 32 arguments in a function.
# `via`: how the gateway names the record; null for one of the old script. Only a board that has migration 0034 can say it.
SQL = """select 'context' as part, p.key as record, json_object('page', c.hub_path, 'summary', c.summary, 'topics', c.topics) as a,
 json_object('via', {context_via}) as b from project_contexts c join projects p on p.id = c.project_id where c.source = '{s}'
union all select 'item', i.external_id, json_object('title', i.title, 'status', i.status_category, 'status_at_source', i.raw_status,
 'waits_on', i.waiting_on, 'blocked_reason', i.blocked_reason, 'owner', i.owner, 'next_step', i.next_step, 'page', i.url, 'text', i.body,
 'done_when', i.done_means, 'labels', i.labels, 'filing', i.filing, 'branch', i.branch),
 json_object('via', {item_via}, 'project', p.key, 'epic', e.key,
 'task', coalesce((select 'made from ' || o.source || ' ' || o.external_id from items o where o.id = t.origin_item_id), t.key), 'merged_at', i.merged_at, 'live_at', i.live_at,
 'wait_until', i.wait_until, 'wait_event', i.wait_event, 'on_its_task', (select json_group_array(x) from (select o.source || ' ' || o.external_id as x
 from items o where o.task_id = i.task_id and o.id != i.id order by 1)),
 'last_activity_at', i.last_activity_at, 'last_seen', i.beat_at, 'resting', i.beat_idle, 'lines', (select count(*) from progress l where l.item_id = i.id),
 'newest_line', (select l.at || ' ' || l.by || ': ' || l.text from progress l where l.item_id = i.id order by l.at desc, l.id desc limit 1))
 from items i left join projects p on p.id = i.project_id left join epics e on e.id = i.epic_id left join tasks t on t.id = i.task_id where i.source = '{s}' and coalesce(i.raw_status, '') != 'moved'
union all select 'question', d.external_id, json_object('question', d.question, 'status', d.status, 'answer', d.answer, 'options', d.options,
 'code', d.reply_code), json_object('task', t.key, 'project', p.key) from decisions d left join tasks t on t.id = d.task_id
 left join projects p on p.id = d.project_id where d.source = '{s}'
union all select 'run', r.source, json_object('outcome', r.outcome, 'reason', r.reason, 'records', r.records, 'skipped', r.skipped,
 'every_minutes', r.every_minutes, 'last_good_at', r.last_good_at, 'last_heard_at', r.last_heard_at, 'first_heard_at', r.first_heard_at,
 'via_gateway', r.via_gateway), '{{}}' from source_runs r where r.source = '{s}'"""

# The sort of thing each field is, in the words of the report. A field that is not here is a text.
SORTS = {"status": "status", "status_at_source": "status", "blocked_reason": "status", "merged_at": "status", "live_at": "status",
         "wait_until": "status", "wait_event": "status", "last_activity_at": "status", "last_seen": "status", "resting": "status", "waits_on": "who it waits on", "owner": "who it waits on", "project": "task", "epic": "task",
         "task": "task", "filing": "task", "page": "link", "on_its_task": "link"}


def sql(source: str, *, via: bool = False) -> str:
    if not NAME.fullmatch(source):
        raise ValueError("not a source name")
    return " ".join(SQL.format(s=source, context_via="c.record" if via else "null", item_via="i.record_kind" if via else "null").split())


@dataclass
class Difference:
    record: str
    sort: str  # record, status, who it waits on, task, link, text
    field: str
    old: object
    new: object
    cause: str | None = None  # None: nobody knows yet

    def words(self) -> str:
        if self.sort == "record":
            return f"{self.record}: only {'the new' if self.old is None else 'the old'} side has it"
        return f"{self.record}: {self.field.replace('_', ' ')}"

    def as_dict(self) -> dict:
        return asdict(self) | {k: _short(getattr(self, k)) for k in ("old", "new")}


def _short(v) -> str | None:
    return None if v is None else str(v)[:300]


def read(rows: list[dict]) -> dict:
    """{"records": {name: {field: value}}, "via": {name: how the gateway names it, or None}, "run": the last report or {}}"""
    out = {"records": {}, "via": {}, "run": {}}
    for r in rows:
        fields = json.loads(r["a"]) | json.loads(r["b"])
        if r["part"] == "run":
            out["run"] = fields | {"skipped": json.loads(fields["skipped"] or "[]")}
            continue
        name = r["record"] if r["part"] != "question" else f"{r['record']} (question)"
        out["via"][name] = fields.pop("via", None)
        out["records"][name] = _context(fields) if r["part"] == "context" else fields
    return out


def _context(c: dict) -> dict:
    """Each topic by its name, so that a difference says which one."""
    topics = json.loads(c["topics"] or "[]")
    out = {"page": c["page"], "summary": c["summary"], "topics": [t["name"] for t in topics]}
    for t in topics:
        out[f"page of {t['name']}"], out[f"words of {t['name']}"] = t.get("path"), t.get("line")
    return out


def empty(record: dict | None) -> bool:
    """A project's notes with nothing in them. The page then says the same as without any: No context yet."""
    return record is not None and record.keys() == {"page", "summary", "topics"} and not any(record.values())


# A sign of life goes out only every 20 minutes while an agent works, and each side reads the time by its own clock.
SEEN_APART = 30 * 60


def _same(field: str, a, b) -> bool:
    return a == b or field == "last_seen" and a is not None and b is not None and abs(a - b) <= SEEN_APART


def diff(old: dict, new: dict) -> list[Difference]:
    out = []
    for name in sorted(old["records"].keys() | new["records"].keys()):
        a, b = old["records"].get(name), new["records"].get(name)
        if a is None or b is None:
            why = "the project has no page: the old script keeps an empty line, the connector none. Both show No context yet" if empty(a or b) else None
            out.append(Difference(name, "record", "record", a and "there", b and "there", why))
            continue
        for f in [*a, *(k for k in b if k not in a)]:
            if not _same(f, a.get(f), b.get(f)):
                sort = "link" if f.startswith("page of ") else SORTS.get(f, "text")
                out.append(Difference(name, sort, f, a.get(f), b.get(f)))
    return out
