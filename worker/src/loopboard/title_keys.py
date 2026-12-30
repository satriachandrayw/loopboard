"""The issue keys a pull request's title names, and whether it only refers to one (loopboard#110). Pure text."""
import re

KEY = re.compile(r"(?<![A-Za-z0-9_-])([A-Z][A-Z0-9]{1,9}-\d{1,6})(?![A-Za-z0-9_-])")
# Words before a key that make it other work than this pull request's.
OTHER_WORK = re.compile(
    r"\b(?:after|before|until|once|since|from|like|see|not|without|unlike|versus|vs|of|on top of|ahead of|instead of|blocked by|blocks?|unblocks?|"
    r"depends on|needs|requires|follows|follow[ -]?ups? (?:to|of|on|for|from)|next to|related to|relates to|replaces|supersedes|reverts?|prep(?:are|ares|aration)? for)"
    r"\s+(?:(?:the|issue|task|ticket|pr)\s+)*[\"'(\[]*$", re.I)
REVERT = re.compile(r"\s*(?:\[[^\]]*\]\s*)?revert\b", re.I)


def keys_of(change: dict) -> list[str]:
    """The keys the title names, the one its connector split off the front (`[OPS-1] ...`) first."""
    named = [k] if (k := change.get("named_key")) and KEY.fullmatch(k) else []
    return list(dict.fromkeys([*named, *KEY.findall(change["title"] or "")]))


def other_work(change: dict, key: str) -> bool:
    """Whether every mention of the key in the title is of work this pull request only refers to."""
    title = change["title"] or ""
    if REVERT.match(title):
        return True
    if key == change.get("named_key"):
        return False
    at = [m.start() for m in KEY.finditer(title) if m[1] == key]
    return bool(at) and all(OTHER_WORK.search(title[:n]) for n in at)
