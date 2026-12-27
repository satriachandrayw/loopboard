"""A project's read-only context from its wiki hub (GitHub issue #42).

The wiki connector sends each mapped project's hub summary and topic list on `POST /api/ingest` (`contexts`);
the Worker keeps one row per project in `project_contexts`, replaced on every sync, and the project page reads
it from `GET /api/projects/{project_key}/context`. Loopboard never edits it: the wiki stays the one place to
write it.
"""
import json

from .model import ValidationError
from .recompute import _qs, chunks
from .redact import redact

UPSERT = ("insert into project_contexts (project_id, source, hub_path, summary, topics, synced_at, record) "
          "values (?, ?, ?, ?, ?, ?, ?) on conflict(project_id) do update set source = excluded.source, "
          "hub_path = excluded.hub_path, summary = excluded.summary, topics = excluded.topics, "
          "synced_at = excluded.synced_at, record = excluded.record")


async def resolve(repo, contexts) -> dict[str, int]:
    """Project key -> id for every context, read before anything is written. An unknown project key, or one key
    twice, is a 422 for the whole request (as an item's unknown `project_key` is)."""
    keys = [c.project_key for c in contexts]
    if len(set(keys)) != len(keys):
        dup = sorted({k for k in keys if keys.count(k) > 1})[0]
        raise ValidationError(f"project_key {dup} appears twice in contexts")
    found = {}
    for part in chunks(sorted(set(keys))):
        for r in await repo.query(f"select id, key from projects where key in ({_qs(len(part))})", part):
            found[r["key"]] = r["id"]
    for k in sorted(set(keys) - found.keys()):
        raise ValidationError(f"unknown project_key {k}")
    return found


async def store(repo, *, source: str, contexts, projects: dict[str, int], now: int) -> int:
    """Replace each project's context in one batch; `synced_at` is now. Returns how many were stored."""
    if not contexts:
        return 0
    await repo.batch(rows := stmts(source=source, contexts=contexts, projects=projects, now=now))
    return len(rows)


def stmts(*, source: str, contexts, projects: dict[str, int], now: int, record: str | None = None) -> list:
    out = []
    for c in contexts:
        topics = [{"name": t.name, "path": t.path, "line": t.line} for t in c.topics]
        out.append((UPSERT, (projects[c.project_key], source, c.hub, c.summary,
                               json.dumps(topics, ensure_ascii=False), now, record)))
    return out


async def project_context(repo, *, project_key: str) -> dict | None:
    """`{project: {key, name}, context}` (context null until a sync sent the project); None for an unknown
    project. One D1 query. Text goes through the same secret redaction as a task's activity."""
    r = await repo.first(
        "select p.key, p.name, c.source, c.hub_path, c.summary, c.topics, c.synced_at from projects p "
        "left join project_contexts c on c.project_id = p.id where p.key = ?", (project_key,))
    if r is None:
        return None
    ctx = None
    if r["synced_at"] is not None:
        try:
            topics = json.loads(r["topics"] or "[]")
        except ValueError:
            topics = []
        ctx = {"hub": r["hub_path"], "summary": redact(r["summary"]),
               "topics": [{"name": t.get("name"), "path": t.get("path"), "line": redact(t.get("line"))}
                          for t in topics if isinstance(t, dict)],
               "source": r["source"], "synced_at": r["synced_at"]}
    return {"project": {"key": r["key"], "name": r["name"]}, "context": ctx}
