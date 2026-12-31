"""What is not on the live branch yet, per project whose repo is released (GitHub issue #119; docs/api.md, "Not live yet").

A change says how it stands to its repo's release (`release` on an ingest item, the `release_*` columns). One whose source never
said keeps today's rule: merged and not live is waiting, for the project the item is in."""
from . import kinds
from .derive import NO_RELEASE, merge_need, merge_unread
from .model import OPEN_CATEGORIES
from .redact import redact

_OPEN = ", ".join(f"'{c}'" for c in OPEN_CATEGORIES)
_SMALL = ", ".join(f"'{c}'" for c in NO_RELEASE)
# Docs or tests only read live at their merge, though the live branch lacks them: they still wait, counted apart. Any other time of
# going live is a release, or a deploy somebody reported.
_NOT_OUT = f"(i.live_at is null or i.live_at = i.merged_at and i.change_scope in ({_SMALL}))"
_WAITS = f"i.release_state = 'waiting' and {_NOT_OUT}"
_SELECT = ("select i.id, i.source, i.external_id, i.record_kind, i.title, i.url, i.status_category, i.raw_status, i.waiting_on, i.labels, "
           "i.merge_state, i.merged_at, i.live_at, i.change_scope, i.created_at, i.release_project_id, i.release_base, i.release_opened_at, "
           "i.release_state, i.release_role, i.release_pull, t.key as task_key, t.summary as task_title, tp.key as task_project, "
           "p.id as project_id, p.key as project_key, p.name as project_name from items i "
           "left join tasks t on t.id = i.task_id left join projects tp on tp.id = t.project_id "
           "left join projects p on p.id = coalesce(i.release_project_id, i.project_id) ")
_STATES = {"draft": "draft", "checks_running": "checks", "on_hold": "on_hold"}


async def held(repo, source: str) -> list[str]:
    """The changes of a source the board shows as open or not live. Its connector reads the ones that left its window again."""
    if kinds.source(source).kind != "change":
        return []
    rows = await repo.query("select i.external_id from items i where i.source = ? and i.record_kind is null and (i.release_state = 'waiting' "
                            f"or i.live_at is null and i.status_category in ({_OPEN})) order by i.id", (source,))
    return [r["external_id"] for r in rows]


def apart(i: dict) -> str | None:
    """Why a merged one is counted apart from what users will get, or None."""
    if i.get("release_state") == "elsewhere":
        return "elsewhere"
    if i.get("release_role") == "back_merge":
        return "back_merge"
    return i["change_scope"] if i.get("change_scope") in NO_RELEASE else None


async def waiting(repo, project_id: int | None = None) -> list[dict]:
    """Everything whose source says it waits for a release, oldest merge first."""
    return await repo.query(f"{_SELECT} where {_WAITS} and (? is null or p.id = ?) order by i.merged_at, i.id", (project_id, project_id))


def _entry(i: dict) -> dict:
    merged = bool(i["merged_at"])
    need = None if merged else merge_need(i)
    state = "merged" if merged else _STATES.get(need) or ("needs_work" if need else "unread" if merge_unread(i) else "ready")
    out = {"ref": f"{i['source']}:{i['external_id']}", "number": kinds.number(i), "title": i["title"], "url": i["url"], "state": state,
           "at": i["merged_at"] or i["release_opened_at"] or i["created_at"], "base": i["release_base"],
           "task": i["task_key"] and {"key": i["task_key"], "title": i["task_title"], "project_key": i["task_project"]}}
    if need:
        out["need"] = need
    if why := apart(i) if merged else i["release_role"] == "back_merge" and "back_merge":
        out["why"] = why
    if i["release_pull"] and merged:
        out["release_pull"] = i["release_pull"]
    return out


def _summary(repos: list[dict]) -> dict:
    ready = [r for x in repos for r in (*x["merged"], *(m for p in x["releases"] for m in p["merged"]))]
    open_ = [r for x in repos for r in x["open"]]
    return {"waiting": len(ready), "in_release": sum(len(p["merged"]) for x in repos for p in x["releases"]), "open": len(open_),
            "apart": sum(r["why"] != "elsewhere" for x in repos for r in x["apart"]),
            "elsewhere": sum(r["why"] == "elsewhere" for x in repos for r in x["apart"]), "since": min((r["at"] for r in ready), default=None),
            "open_since": min((r["at"] for r in open_), default=None)}


def _repos(rows: list[dict]) -> list[dict]:
    by: dict[str, list[dict]] = {}
    for i in rows:
        by.setdefault(i["external_id"].rpartition("#")[0], []).append(i)
    out = []
    for name in sorted(by):
        mine = by[name]
        pulls = {kinds.number(i): {**_entry(i), "merged": []} for i in mine if i["release_role"] == "release" and not i["merged_at"]}
        repo = {"repo": name, "releases": list(pulls.values()), "merged": [], "open": [], "apart": []}
        for i in mine:
            e = _entry(i)
            if i["release_role"] == "release" and not i["merged_at"]:
                continue
            if "why" in e:
                repo["apart"].append(e)
            elif not i["merged_at"]:
                repo["open"].append(e)
            else:
                (p["merged"] if (p := pulls.get(f"#{i['release_pull']}")) else repo["merged"]).append(e)
        out.append(repo)
    return out


async def view(repo, *, project_key: str | None = None, with_rows: bool = True, projects: list[dict] | None = None) -> dict | None:
    """Per project what is not live, in stages; the longest waiting first, projects with nothing last. None: no such project.
    `tracked` is false while no change says how it stands to its release, so an old one may be missing."""
    if projects is None:
        projects = await repo.query("select id, key, name from projects where ? is null or key = ? order by key", (project_key, project_key))
    if project_key and not projects:
        return None
    rows = await repo.query(
        f"{_SELECT} where i.id in ({kinds.sql_halves('select x.id from items x', 'x', 'change')}) and i.status_category != 'canceled' "
        f"and (i.merged_at is null and i.status_category in ({_OPEN}) or i.merged_at is not null and ({_WAITS} "
        "or i.live_at is null and (i.release_state is null or i.release_state = 'elsewhere'))) and (? is null or p.key = ?) "
        "order by coalesce(i.merged_at, i.release_opened_at, i.created_at), i.id", (project_key, project_key))
    by: dict[int, list[dict]] = {}
    for i in rows:
        by.setdefault(i["project_id"], []).append(i)
    out = []
    for p in projects:
        repos = _repos(by.get(p["id"], []))
        out.append({"key": p["key"], "name": p["name"], **_summary(repos), **({"repos": repos} if with_rows else {})})
    out.sort(key=lambda p: (not p["waiting"], p["since"] or 0, not p["open"], p["open_since"] or 0, not p["apart"] + p["elsewhere"], p["key"]))
    return redact({"projects": out, "waiting": sum(p["waiting"] for p in out),
                   "tracked": not rows or any(i["release_project_id"] for i in rows)})
