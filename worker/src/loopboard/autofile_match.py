"""Matching for auto-filing (docs/design-auto-filing.md): pure functions, no D1.

`match_items` scores unfiled items against the tasks of their own project; `match_tasks` scores
epic-less tasks against the epics of their own project. Both return, per subject, its candidate
targets best first, each with a score (0..1), whether it is sure, and short reasons.
"""
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from . import issue_links, kinds
from .title_keys import other_work

# --- thresholds (calibrated on a live copy, see the design) ---
ITEM_SURE = 0.60  # text score of the best task
ITEM_MARGIN = 0.30  # over the second best
ITEM_SHARED = 3  # words shared with the task's text
SUGGEST = 0.30  # lowest score worth suggesting
TOP = 3  # suggestions kept per subject
GATE_SECONDS = 3 * 86400  # a task created later than this after the item's last activity is no match
EPIC_WORD_TASKS = 3  # tasks carrying a title word, at least
EPIC_WORD_SHARE = 0.80  # share of them in the epic, at least
EPIC_NEIGHBOURS = 5
EPIC_NEIGHBOUR_MIN = 0.15
EPIC_VOTE = 0.60
EXACT_SCORE = 1.0
SEVERAL_EXACT_SCORE = 0.9  # several tasks with an exact link: suggest them all, file none
DEFAULT_BRANCHES = frozenset({"main", "master", "development", "develop", "dev", "staging", "production",
                              "release"})

STOP = frozenset("""a an the and or of to in on for with without by from at as is are be been it its this that
these those into onto over under after before while when then than so not no yes up out off via per vs
feat fix fixes fixed docs doc chore refactor test tests perf style ci build copy seo revert wip
add adds added remove removes removed update updates updated use uses make makes new old more less only
one two yang dan di ke dari untuk dengan pada ini itu atau tidak""".split())
WORD = re.compile(r"[a-z0-9]+")
KEY = re.compile(r"(?<![A-Za-z0-9_-])([A-Z][A-Z0-9]{1,9})-(E?\d{1,6})(?![A-Za-z0-9_])")
BRANCH_KEY = re.compile(r"(?<![a-z0-9])([a-z][a-z0-9]{1,9}-e?\d{1,6})(?![0-9])")
LABELS = ("angle", "batch", "plan", "step", "part", "phase", "unit", "stage", "wave", "round", "version",
          "milestone", "option", "variant", "slice", "track", "pr", "layer", "tier", "level", "chapter", "sprint")
LABEL = re.compile(r"\b(" + "|".join(LABELS) + r")\s+#?([0-9]{1,3}[a-z]?|[a-z])\b")
VERSION = re.compile(r"(?<![a-z0-9])v([0-9]{1,3})(?![a-z0-9])")
CODE = re.compile(r"(?<![A-Za-z0-9_-])([A-Z])([0-9]{1,3}[a-z]?)(?![A-Za-z0-9_-])")
ISSUE = re.compile(r"(?<![A-Za-z0-9])#([0-9]{1,6})\b")


@dataclass
class Match:
    target_id: int
    score: float
    sure: bool = False
    reasons: list[str] = field(default_factory=list)


# --- text ---

def _stem(w: str) -> str:
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def words(text: str | None) -> frozenset:
    """Lower-cased, stemmed content words; keys, numbers and stop words removed."""
    text = KEY.sub(" ", text or "")
    return frozenset(_stem(w) for w in WORD.findall(text.lower())
                     if len(w) > 1 and w not in STOP and not w.isdigit())


def idents(text: str | None) -> dict[str, frozenset]:
    """Identifier families of a text: tracker keys by prefix, `#n`, labelled values (`angle a`, `plan 3`),
    versions (`v4`) and short codes (`C17`)."""
    text = text or ""
    out: dict[str, set] = defaultdict(set)
    for prefix, num in KEY.findall(text):
        out["key:" + prefix].add(f"{prefix}-{num}")
    for n in ISSUE.findall(text):
        out["#"].add(n)
    low = text.lower()
    for label, value in LABEL.findall(low):
        out["label:" + label].add(value)
    for v in VERSION.findall(low):
        out["label:v"].add(v)
    for letter, num in CODE.findall(KEY.sub(" ", text)):
        out["code:" + letter].add(letter + num.lower())
    return {k: frozenset(v) for k, v in out.items()}


def conflict(a: dict, b: dict) -> str | None:
    """The first family both carry with no value in common ("angle a" vs "angle b"), else None."""
    for fam in sorted(a.keys() & b.keys()):
        if not a[fam] & b[fam]:
            return fam.split(":", 1)[-1]
    return None


def _keys(ids: dict) -> set[str]:
    return {v for fam, vals in ids.items() if fam.startswith("key:") for v in vals}


class Idf:
    """Inverse document frequency of words within one project."""

    def __init__(self, docs):
        self.n = 0
        self.df: Counter = Counter()
        for d in docs:
            self.n += 1
            self.df.update(d)
        self._cache: dict[str, float] = {}

    def __call__(self, w: str) -> float:
        v = self._cache.get(w)
        if v is None:
            v = self._cache[w] = math.log((self.n + 1) / (self.df.get(w, 0) + 1)) + 0.05
        return v

    def weight(self, ws) -> float:
        return sum(self(w) for w in ws)


def text_score(q: frozenset, summary: frozenset, doc: frozenset, idf: Idf) -> tuple[float, frozenset]:
    """(score, shared words): the harmonic mean of how much of `q` the doc explains and how much of the
    summary `q` covers, both weighted by idf."""
    shared = q & doc
    if not shared:
        return 0.0, shared
    wq, ws = idf.weight(q), idf.weight(summary)
    if not wq or not ws:
        return 0.0, shared
    a = idf.weight(shared) / wq
    b = idf.weight(q & summary) / ws
    if a <= 0 or b <= 0:
        return 0.0, shared
    return 2 * a * b / (a + b), shared


def _words_reason(shared) -> str:
    ws = sorted(shared)
    more = f" (+{len(ws) - 4})" if len(ws) > 4 else ""
    return "title words: " + ", ".join(ws[:4]) + more


# --- rows ---

def _repo(external_id: str) -> str:
    return external_id.rsplit("#", 1)[0]


def _refs(task) -> list[str]:
    try:
        return [r for r in json.loads(task.get("refs") or "[]") if isinstance(r, str)]
    except ValueError:
        return []


def _closes(it) -> list[int]:
    try:
        return [n for n in json.loads(it.get("closes") or "[]") if isinstance(n, int)]
    except ValueError:
        return []


def _task_text(task, linked) -> str:
    return " ".join([task["summary"], *_refs(task), *(i["title"] for i in linked)])


def _is_ask_task(t) -> bool:
    return t.get("question") is not None


def effective(i) -> str:
    if i["status_category"] == "review" and i.get("merged_at") and i.get("live_at"):
        return "done"
    return i["status_category"]


def _issues(i) -> set[str]:
    """The issues a record is of, as `<source> <id>`: itself when it is one, the one it links, those it closes."""
    out = {f"{i['source']} {i['external_id']}"} if kinds.is_(i, "request") else set()
    if i.get("issue_ref"):
        out.add(f"{issue_links.SOURCE} {i['issue_ref']}")
    return out | {f"{issue_links.SOURCE} {_repo(i['external_id'])}#{n}" for n in _closes(i)} | {
        ref if " " in ref else f"{issue_links.SOURCE} {ref}" for ref in i.get("closes_refs", ())}


def linked_items(items) -> dict[int, list]:
    """task id -> its linked items that count as its text (not ignored, not asks)."""
    by_task: dict[int, list] = defaultdict(list)
    for i in items:
        if i.get("task_id") and i.get("filing") != "ignored" and kinds.filed_by_text(i):
            by_task[i["task_id"]].append(i)
    return by_task


def corpus(tasks, items) -> dict[int, Idf]:
    """Per project: an Idf over every task summary and item title."""
    docs: dict[int, list] = defaultdict(list)
    for t in tasks:
        docs[t["project_id"]].append(words(t["summary"]))
    for i in items:
        if i.get("project_id"):
            docs[i["project_id"]].append(words(i["title"]))
    return {pid: Idf(d) for pid, d in docs.items()}


def item_candidate(i) -> bool:
    """An item the matcher looks at: unfiled, with a project, not canceled, not an ask."""
    return (i["filing"] == "unfiled" and i.get("project_id") is not None and i["status_category"] != "canceled"
            and kinds.filed_by_text(i))


def task_candidate(t, links) -> bool:
    """An open task with no epic that is not an ask: stored todo/in progress/review and, when it has
    live links, at least one still open."""
    if t["epic_id"] is not None or _is_ask_task(t) or t["status"] not in ("todo", "in_progress", "review"):
        return False
    live = [i for i in links if i["status_category"] != "canceled"]
    return not live or any(effective(i) not in ("done", "canceled") for i in live)


# --- item -> task ---

class _Tasks:
    """The target tasks of every project, with their words, identifiers and lookups."""

    def __init__(self, tasks, items):
        self.by_id = {t["id"]: t for t in tasks if t["status"] != "canceled" and not _is_ask_task(t)}
        linked = linked_items(items)
        self.summ, self.doc, self.ids = {}, {}, {}
        self.word_index: dict[int, dict] = defaultdict(lambda: defaultdict(set))
        self.key_index: dict[int, dict] = defaultdict(lambda: defaultdict(set))  # lower key/ref -> tasks
        self.named: dict[int, dict] = defaultdict(lambda: defaultdict(set))  # tracker key in its text -> tasks
        for t in self.by_id.values():
            pid, tid = t["project_id"], t["id"]
            text = _task_text(t, linked.get(tid, []))
            self.summ[tid], self.doc[tid], self.ids[tid] = words(t["summary"]), words(text), idents(text)
            for w in self.doc[tid]:
                self.word_index[pid][w].add(tid)
            for k in (t["key"], *_refs(t)):
                self.key_index[pid][k.lower()].add(tid)
            for k in _keys(self.ids[tid]):
                self.named[pid][k].add(tid)
        self.issue_task, self.branch_tasks = {}, defaultdict(set)
        self.issues: dict[int, set] = defaultdict(set)  # the issues each task belongs to
        for i in items:
            tid = i.get("task_id")
            if tid not in self.by_id or i.get("filing") == "ignored":
                continue
            self.issues[tid] |= _issues(i)
            if kinds.is_(i, "request"):
                self.issue_task[f"{i['source']} {i['external_id']}"] = tid
                if not i.get("record_kind"):  # a pull request names today's issues by their number
                    self.issue_task[i["external_id"]] = tid
            elif kinds.is_(i, "change") and i.get("branch") and i["branch"] not in DEFAULT_BRANCHES:
                self.branch_tasks[(_repo(i["external_id"]), i["branch"])].add((tid, i["external_id"]))

    def exact(self, it, pid, qids) -> dict[int, list[str]]:
        """Exact links of an item: its branch names a task key or ref, it shares a branch with a filed PR,
        it closes a filed issue, or it names another tracker's key a task names."""
        out: dict[int, list[str]] = defaultdict(list)
        branch = it.get("branch") or ""
        for k in dict.fromkeys(BRANCH_KEY.findall(branch.lower())):
            for tid in sorted(self.key_index[pid].get(k, ())):
                out[tid].append(f"branch names {k.upper()}")
        if branch and branch not in DEFAULT_BRANCHES:
            for tid, ext in sorted(self.branch_tasks.get((_repo(it["external_id"]), branch), ())):
                if ext != it["external_id"] and self.by_id[tid]["project_id"] == pid:
                    out[tid].append(f"same branch as {ext}")
        for ext in (*(f"{_repo(it['external_id'])}#{n}" for n in _closes(it)), *it.get("closes_refs", ())):
            tid = self.issue_task.get(ext)
            if tid and self.by_id[tid]["project_id"] == pid:
                out[tid].append(f"closes {ext.rpartition(' ')[2]}")
        for k in sorted(_keys(qids)):
            if kinds.is_(it, "change") and other_work(it, k):
                continue  # "after OPS-3" is about other work (loopboard#110)
            for tid in sorted(self.named[pid].get(k, ())):
                out[tid].append(f"both name {k}")
        return out


def match_items(items, tasks, *, idfs=None, epics_named=None, epic_of=None) -> dict[int, list[Match]]:
    """item id -> matches, best first (at most TOP). `epics_named`: item id -> the epics its text names (epic id, or the key of
    one the board does not have). `epic_of`: task id -> its epic, where that is newer than the task's row. Words alone are never
    sure of a task of another issue, or of another epic than the item names (GitHub issue #112)."""
    epics_named, epic_of = epics_named or {}, epic_of or {}
    ts = _Tasks(tasks, items)
    idfs = idfs if idfs is not None else corpus(tasks, items)
    out: dict[int, list[Match]] = {}
    for it in items:
        if not item_candidate(it):
            continue
        pid = it["project_id"]
        idf = idfs.get(pid) or Idf([])
        q, qids = words(it["title"]), idents(it["title"])
        exact = ts.exact(it, pid, qids)
        mine, named = _issues(it), epics_named.get(it["id"])
        cands = set(exact)
        for w in q:
            cands |= ts.word_index[pid].get(w, set())
        scored = []
        for tid in cands:
            t = ts.by_id[tid]
            if t["created_at"] > it["last_activity_at"] + GATE_SECONDS and not exact.get(tid):
                continue
            s, shared = text_score(q, ts.summ[tid], ts.doc[tid], idf)
            reasons = list(dict.fromkeys(exact.get(tid, [])))
            if shared:
                reasons.append(_words_reason(shared))
            clash = conflict(qids, ts.ids[tid])
            if clash is not None:
                reasons.append(f"different {clash}")
            other = False  # it says itself that it belongs elsewhere
            if tid not in exact:
                if mine and ts.issues[tid] and not mine & ts.issues[tid]:
                    other = True
                    reasons.append("the task belongs to another issue")
                epic = epic_of.get(tid, t["epic_id"])
                if named and epic is not None and epic not in named:
                    other = True
                    reasons.append("it names another epic")
            scored.append((EXACT_SCORE if tid in exact else s, tid, len(shared), clash, other, reasons))
        if not scored:
            continue
        scored.sort(key=lambda x: (-x[0], x[1]))
        matches = []
        for rank, (score, tid, nshared, clash, other, reasons) in enumerate(scored):
            sure = False
            if len(exact) > 1 and tid in exact:
                score = SEVERAL_EXACT_SCORE
            elif rank == 0 and clash is None:
                if exact:
                    sure = True  # the one exact link
                elif not other:
                    second = scored[1][0] if len(scored) > 1 else 0.0
                    sure = score >= ITEM_SURE and score - second >= ITEM_MARGIN and nshared >= ITEM_SHARED
            if sure or score >= SUGGEST:
                matches.append(Match(tid, round(score, 3), sure, reasons))
        matches.sort(key=lambda m: (-m.sure, -m.score, m.target_id))
        if matches:
            out[it["id"]] = matches[:TOP]
    return out


# --- task -> epic ---

def match_tasks(tasks, epics, items, *, idfs=None) -> dict[int, list[Match]]:
    """task id -> epic matches, best first (at most TOP)."""
    open_epics = [e for e in epics if e["manual_column"] != "canceled" and e["board_column"] not in ("done", "canceled")]
    by_project: dict[int, list] = defaultdict(list)
    for e in open_epics:
        by_project[e["project_id"]].append(e)
    linked = linked_items(items)
    idfs = idfs if idfs is not None else corpus(tasks, items)
    toks = {t["id"]: words(_task_text(t, linked.get(t["id"], []))) for t in tasks if t["status"] != "canceled"}
    epic_project = {e["id"]: e["project_id"] for e in epics}
    filed = {t["id"]: t for t in tasks if t["epic_id"] and t["status"] != "canceled" and not _is_ask_task(t)
             and epic_project.get(t["epic_id"]) == t["project_id"]}
    n: dict[int, Counter] = defaultdict(Counter)  # project -> word -> filed tasks carrying it
    n_e: dict[int, Counter] = defaultdict(Counter)  # epic -> word -> its tasks carrying it
    index: dict[int, dict] = defaultdict(lambda: defaultdict(set))
    for t in filed.values():
        n[t["project_id"]].update(toks[t["id"]])
        n_e[t["epic_id"]].update(toks[t["id"]])
        for w in toks[t["id"]]:
            index[t["project_id"]][w].add(t["id"])
    title_words = {e["id"]: words(e["title"]) for e in open_epics}

    out: dict[int, list[Match]] = {}
    for t in tasks:
        if t["status"] == "canceled" or not task_candidate(t, linked.get(t["id"], [])):
            continue
        pid, q = t["project_id"], toks[t["id"]]
        cands = by_project.get(pid, [])
        if not cands or not q:
            continue
        idf = idfs.get(pid) or Idf([])
        # Title words of each epic that this task carries and that mostly sit in that epic.
        word_hits: dict[int, list] = {}
        for e in cands:
            hits = [(w, n_e[e["id"]][w], n[pid][w]) for w in sorted(q & title_words[e["id"]])]
            hits = [h for h in hits if h[1] >= EPIC_WORD_TASKS and h[1] / h[2] >= EPIC_WORD_SHARE]
            if hits:
                word_hits[e["id"]] = hits
        # Neighbours: the closest filed tasks vote for their epics.
        near = set()
        for w in q:
            near |= index[pid].get(w, set())
        sims = []
        for fid in near:
            s, _ = text_score(q, toks[fid], toks[fid], idf)
            if s >= EPIC_NEIGHBOUR_MIN:
                sims.append((s, fid))
        sims.sort(key=lambda x: (-x[0], x[1]))
        top = sims[:EPIC_NEIGHBOURS]
        vote: dict[int, float] = defaultdict(float)
        for s, fid in top:
            vote[filed[fid]["epic_id"]] += s
        total = sum(vote.values())
        matches = []
        for e in cands:
            eid = e["id"]
            wshare = max((ne / nn for _, ne, nn in word_hits.get(eid, [])), default=0.0)
            vshare = vote[eid] / total if total else 0.0
            score = (wshare + vshare) / 2
            sure = list(word_hits) == [eid] and vshare >= EPIC_VOTE
            reasons = [f"'{w}' is in the epic title; {ne} of the {nn} tasks with it are in this epic"
                       for w, ne, nn in word_hits.get(eid, [])[:2]]
            closest = [filed[fid]["key"] for _, fid in top if filed[fid]["epic_id"] == eid][:3]
            if closest:
                reasons.append(f"closest tasks in it: {', '.join(closest)}")
            if sure or score >= SUGGEST:
                matches.append(Match(eid, round(score, 3), sure, reasons))
        matches.sort(key=lambda m: (-m.sure, -m.score, m.target_id))
        if matches:
            out[t["id"]] = matches[:TOP]
    return out
