"""The task of the Orca item that links a GitHub issue (GitHub issue #49).

An Orca item claims the one issue it links (docs/connectors.md, Orca items) and ingest stores it as
`items.issue_ref`. The issue belongs on that item's task: ingest files it there and the write API refuses a second
task for it.
"""
import json

SOURCE = "github-issues"
CLAIM_PREFIX = f"{SOURCE}:"

# Each issue is one lookup on the partial index. Every linking item gives a row, with or without a live task, so an
# issue that two items link is seen as such.
LINKS_SQL = (
    "select o.issue_ref, o.external_id as item, t.id, t.key, t.project_id, t.epic_id "
    "from (select distinct value from json_each(?)) j cross join items o on o.issue_ref = j.value "
    "left join tasks t on t.id = o.task_id and t.status != 'canceled' where o.source = 'orca'")


def claimed_issue(it) -> str | None:
    """The external id of the one issue an ingest item claims, or None when it claims none or several."""
    refs = {c for c in it.claims or () if c.startswith(CLAIM_PREFIX)}
    return refs.pop()[len(CLAIM_PREFIX):] if len(refs) == 1 else None


async def tasks_of_issues(repo, issues) -> dict[str, dict]:
    """Issue external id -> the live task (`id, key, project_id, epic_id`, and `item`) of the one Orca item that links
    it. An issue that no item or several items link, or whose item has no live task, is left out. One select."""
    by_issue: dict[str, list] = {}
    for r in await repo.query(LINKS_SQL, (json.dumps(sorted(issues)),)):
        by_issue.setdefault(r["issue_ref"], []).append(r)
    return {ext: rows[0] for ext, rows in by_issue.items() if len(rows) == 1 and rows[0]["id"] is not None}
