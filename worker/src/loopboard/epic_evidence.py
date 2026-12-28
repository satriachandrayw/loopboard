"""What the records of a task say about its epic (docs/design-auto-filing.md, What the text says): pure, no D1.

Words that look alike only suggest an epic. A line that names one, or a record that is the same piece of work as a task
in an epic, is evidence. `find` reads the texts of the open tasks with no epic and says, per task, which epics the
evidence leads to and whether it is sure.
"""
import re
from collections import defaultdict
from dataclasses import dataclass, field

from . import kinds
from .autofile_match import Match, _closes, _repo, linked_items, task_candidate
from .source_text import epics_said

NAMED, SAME, PART = 1.0, 0.95, 0.5  # what a suggestion scores when it is not sure
PARENT_SURE = 0.50  # the text score the parent's epic needs, as the best match, to be sure
_REF = r"(?:<?https?://[^\s/]+/([\w.-]+/[\w.-]+)/(?:issues|pull)/|([\w.-]+/[\w.-]+)#|#)(\d+)\b"
# `GitHub issue: #12`: the request a piece of work was made for, on a line of its own.
_MADE_FOR = re.compile(r"^\W*(?:[a-z]+ )?issue\W{0,4}:\W{0,3}" + _REF, re.I | re.M)
# `Part of #12`: the bigger piece of work a request belongs to.
_PART_OF = re.compile(r"(?:^|[.\n]\s*)\W*part of\s*:?\s*(?:\*\*)?\s*(?:issue )?" + _REF, re.I)


@dataclass
class Evidence:
    matches: dict[int, list[Match]] = field(default_factory=dict)  # task id -> epics, best first
    fits_none: list[int] = field(default_factory=list)  # tasks whose records say `Epic: none`


def _refs(pattern, body, repo) -> list[tuple[str | None, str]]:
    """(repository or None when the text does not say, number) of each reference."""
    return [(m.group(1) or m.group(2) or repo, m.group(3)) for m in pattern.finditer(body)]


def find(tasks, epics, items, texts: dict[int, str], *, by_text=None, old_keys=None) -> Evidence:
    """`texts`: item id -> its source text, for the records of the tasks looked at. `by_text`: what the words of the
    tasks match (autofile_match.match_tasks). `old_keys`: old epic key -> epic id, for epics that moved."""
    by_text = by_text or {}
    task_by_id = {t["id"]: t for t in tasks}
    epic_by_id = {e["id"]: e for e in epics}
    by_key = {**(old_keys or {}), **{e["key"]: e["id"] for e in epics}}
    linked = linked_items(items)
    home: dict[str, int] = {}  # address of a request -> its task
    numbers: dict[tuple, set] = defaultdict(set)  # (project, number) -> the tasks of the requests with that number
    for i in items:
        if i.get("task_id") in task_by_id and kinds.is_(i, "request"):
            home[f"{i['source']} {i['external_id']}"] = i["task_id"]
            if not i.get("record_kind"):  # today's texts name an issue by its number
                home[i["external_id"]] = i["task_id"]
                numbers[(task_by_id[i["task_id"]]["project_id"], i["external_id"].rpartition("#")[2])].add(i["task_id"])
    out = Evidence()
    for t in tasks:
        links = linked.get(t["id"], [])
        if not task_candidate(t, links):
            continue
        named, same, parent = {}, {}, {}  # epic id -> why
        none = False

        def usable(eid, closed=False) -> bool:
            e = epic_by_id.get(eid)
            return e is not None and e["project_id"] == t["project_id"] and e["manual_column"] != "canceled" \
                and (closed or e["board_column"] not in ("done", "canceled"))

        def through(refs, into, why):
            for repo, n in refs:
                if repo:
                    found = {home[ref]} if (ref := repo if n is None else f"{repo}#{n}") in home else set()
                else:
                    found = numbers.get((t["project_id"], n), set())
                other = task_by_id[next(iter(found))] if len(found) == 1 else None
                if other is not None and other["id"] != t["id"] and usable(other["epic_id"]):
                    into[other["epic_id"]] = f"{why} {'#' + n if n else ref.rpartition(' ')[2]}, which is {other['key']} in this epic"

        for i in links:
            body = texts.get(i["id"]) or ""
            said = epics_said(body)
            none = none or "none" in said and not kinds.is_(i, "change")
            for key in said | {i.get("named_key")}:
                if key in by_key and usable(by_key[key], closed=True):
                    named[by_key[key]] = f"{kinds.noun(i)} {i['external_id']} names {key}"
            if kinds.is_(i, "change"):
                through([*((_repo(i["external_id"]), str(n)) for n in _closes(i)),
                         *((ref, None) for ref in i.get("closes_refs", ()))], same, "closes")
            elif kinds.is_(i, "request"):
                through(_refs(_PART_OF, body, _repo(i["external_id"])), parent, "part of")
            else:
                through(_refs(_MADE_FOR, body, None), same, "made for")
        if t.get("no_epic") == 1:  # it was said that it fits none: only a name may question that
            if named:
                out.matches[t["id"]] = [Match(e, NAMED, False, [why]) for e, why in sorted(named.items())]
            continue
        words = by_text.get(t["id"], [])
        found, score = next(((f, s) for f, s in ((named, NAMED), (same, SAME), (parent, PART)) if f), ({}, 0))
        if not found:
            if none and t.get("no_epic") is None:
                out.fits_none.append(t["id"])
            continue
        best = words[0] if words else None
        sure = len(found) == 1 and not none
        if found is parent:  # a big piece of work has parts in several epics: its epic counts when the words agree
            sure = sure and best is not None and best.target_id in found and best.score >= PARENT_SURE
        ms = [Match(e, score, sure, [why, *(w for m in words if m.target_id == e for w in m.reasons)])
              for e, why in sorted(found.items())]
        # What the words alone match stays a suggestion next to the evidence, never sure against it.
        out.matches[t["id"]] = ms + [Match(m.target_id, min(m.score, score), False, m.reasons)
                                     for m in words if m.target_id not in found]
    return out
