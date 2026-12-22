"""The facts a board card and a Needs you row show about a task's linked work (docs/design-task-page-f.md, The board
card and The Needs you row): its pull requests by state, the newest link's change and the running agent's own next
step. Pure: it reads only the item rows the reads already load, so no read costs one more D1 call."""
from .derive import effective_category, live_links
from .heartbeat import AGENT_SOURCES
from .status import link_words

# The PR bar's order. Mirrored as PR_TONES in web/src/brief.ts (tests/test_card_facts.py).
PR_TONES = ("live", "merged", "you", "checks", "agent", "draft")


def pr_tone(i: dict) -> str:
    """A live pull request link's state, first match wins: the rules of prTag in web/src/brief.ts."""
    if i.get("merged_at"):
        return "live" if i.get("live_at") else "merged"
    if effective_category(i) == "in_progress":
        return "draft"
    w = i.get("waiting_on") or ""
    if w.startswith("human:"):
        return "you"
    if w == "source:CI":
        return "checks"
    return "agent" if w.startswith("agent:") else "draft"


def pr_counts(items: list[dict]) -> dict | None:
    """How many of the task's pull requests are in each state, every state named; None with no pull request. One
    closed without a merge is canceled at the source, so it does not count."""
    tones = [pr_tone(i) for i in live_links(items) if i["source"] == "github"]
    return {t: tones.count(t) for t in PR_TONES} if tones else None


def _change_words(i: dict) -> str:
    """link_words, except where it would not read right as a card's Last: an agent's running record says `updated` (the
    marker beside it says whether the agent works), and an ask is a question, not an item."""
    cat = effective_category(i)
    if i["source"] in ("asks", "hermes-asks"):
        return "question closed" if cat == "done" else "question asked"
    words = link_words(i)
    return words.removesuffix(" running") + " updated" if words.endswith(" running") else words


def last_change(items: list[dict]) -> dict | None:
    """`{at, text}` of the live link that moved last (`PR #12 merged`); None with no live link."""
    links = live_links(items)
    if not links:
        return None
    i = max(links, key=lambda x: (x["last_activity_at"] or 0, x["id"]))
    return {"at": i["last_activity_at"], "text": _change_words(i)}


def next_hint(items: list[dict]) -> str | None:
    """The next step of the newest running Orca or Kanban link that states one, in the agent's words; else None."""
    said = [i for i in live_links(items) if i["source"] in AGENT_SOURCES and effective_category(i) == "in_progress"
            and (i.get("next_step") or "").strip()]
    return max(said, key=lambda x: (x["last_activity_at"] or 0, x["id"]))["next_step"].strip() if said else None


def card_facts(items: list[dict]) -> dict:
    """The three as task view keys, each absent when the task has none, so such a task reads as before."""
    facts = {"pr_counts": pr_counts(items), "last_change": last_change(items), "next_hint": next_hint(items)}
    return {k: v for k, v in facts.items() if v is not None}
