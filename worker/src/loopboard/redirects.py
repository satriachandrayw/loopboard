"""Old keys of moved tasks and epics (migration 0013, docs/design-project-moves.md).

A redirect points at the row, not at a key, so the row's current key is always what it resolves to.
Lookups happen only after a key was not found, so reads of current keys cost nothing extra.
"""
from .recompute import _qs, chunks

TABLES = {"task": "tasks", "epic": "epics"}


async def current_key(repo, old_key: str, subject_type: str) -> str | None:
    """The key the task or epic once called `old_key` has now, or None."""
    row = await repo.first(
        f"select s.key from key_redirects r join {TABLES[subject_type]} s on s.id = r.subject_id "
        "where r.old_key = ? and r.subject_type = ?", (old_key, subject_type))
    return row["key"] if row else None


async def rows_by_old_key(repo, keys, subject_type: str, cols: str) -> dict[str, dict]:
    """Old key -> current row (with `cols` of the subject table), one select per 98 keys."""
    out: dict[str, dict] = {}
    for part in chunks(sorted(keys), 98):
        for r in await repo.query(
                f"select r.old_key as _old_key, {cols} from key_redirects r join {TABLES[subject_type]} s "
                f"on s.id = r.subject_id where r.subject_type = ? and r.old_key in ({_qs(len(part))})",
                [subject_type, *part]):
            out[r.pop("_old_key")] = r
    return out


# The highest seq a project has used for tasks or epics, counting keys that moved away.
NEXT_TASK_SEQ = ("select max(m) as m from (select max(seq) as m from tasks where project_id = ? union all "
                 "select max(seq) from key_redirects where subject_type = 'task' and project_id = ?)")
NEXT_EPIC_SEQ = ("select max(m) as m from (select max(seq) as m from epics where project_id = ? union all "
                 "select max(seq) from key_redirects where subject_type = 'epic' and project_id = ?)")
