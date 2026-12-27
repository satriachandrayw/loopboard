"""The task an Orca item and the one GitHub issue it links share (GitHub issues #49, #70).

An Orca item claims the one issue it links (docs/connectors.md, Orca items) and ingest stores it as
`items.issue_ref`. The two belong on one task, in any project: ingest files the later one there and the write API
refuses a second task for the issue.
"""
import json

from . import kinds

[SOURCE] = [n for n, s in kinds.TODAY.items() if s.kind == "request"]  # whose records an item claims by id
CLAIM_PREFIX = f"{SOURCE}:"
# How long a new Orca item stays unfiled for an issue that is not on the board yet: only the issue knows the task's
# project and epic, and the issues sync brings it later than the Orca sync brings the item.
ISSUE_WAIT_SECONDS = 45 * 60

# Each issue is one lookup on the partial index. Every linking item gives a row, with or without a live task, so an
# issue that two items link is seen as such.
LINKS_SQL = (
    "select o.issue_ref, o.source, o.external_id as item, t.id, t.key, t.project_id, t.epic_id "
    "from (select distinct value from json_each(?)) j cross join items o on o.issue_ref = j.value "
    "left join tasks t on t.id = o.task_id and t.status != 'canceled'")


def claimed_issue(it, source: str) -> str | None:
    """The external id of the one issue an ingest item claims, or None when it claims none or several, or when the items
    of its source are not made for one request."""
    if not kinds.source(source).one_request:
        return None
    refs = {c for c in it.claims or () if c.startswith(CLAIM_PREFIX)}
    return refs.pop()[len(CLAIM_PREFIX):] if len(refs) == 1 else None


def waiting_items(items, *, now) -> set[int]:
    """The ids of the stored items that wait for their issue. `items` holds every item that is not ignored."""
    seen = {i["external_id"] for i in items if i["source"] == SOURCE}
    return {i["id"] for i in items if i["issue_ref"] and i["filing"] == "unfiled" and i["issue_ref"] not in seen
            and now - i["created_at"] < ISSUE_WAIT_SECONDS}


async def tasks_of_issues(repo, issues) -> dict[str, dict]:
    """Issue external id -> the live task (`id, key, project_id, epic_id`, and `item`) of the one Orca item that links
    it. An issue that no item or several items link, or whose item has no live task, is left out. One select."""
    by_issue: dict[str, list] = {}
    for r in await repo.query(LINKS_SQL, (json.dumps(sorted(issues)),)):
        by_issue.setdefault(r["issue_ref"], []).append(r)
    return {ext: rows[0] for ext, rows in by_issue.items() if len(rows) == 1 and rows[0]["id"] is not None}
