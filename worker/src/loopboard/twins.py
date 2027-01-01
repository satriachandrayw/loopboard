"""A question an agent wrote on an Orca item without its code, and the coded question it registered in the same breath (loopboard#108).

They are joined by facts, never by meaning: the same chat, asked within WINDOW of each other, the same choices. Only one to one: a
question with two possible twins, or a code that two questions fit, is joined to none.
"""
import json
import re
from collections import namedtuple

WINDOW = 120  # seconds. On live data twins were at most 48 s apart, and another question with the same choices at least 6 minutes.
CUT = 60  # the register cuts a long choice: from this length on, the start decides

WEEKS = 14 * 86400  # how long one may wait for its twin

Ask = namedtuple("Ask", "chat at options")

_LETTER = re.compile(r"^\s*[(\[]?[a-z0-9][)\].:]\s+", re.I)
_PICK = re.compile(r"\s*[(\[](?:recommended|my pick|pick)[)\]]\s*$", re.I)

SQL = ("select d.reply_code, d.project_id, d.task_id, d.epic_id, d.link_how, d.asked_kind, d.asked_ref, d.status, d.source, d.options, d.created_at, "
       "p.key as project_key, {mirror_epic} from decisions d left join projects p on p.id = d.project_id "
       "where d.asked_kind = '{chat}' and d.created_at between ? and ? and d.asked_ref in (select value from json_each(?))")


def plain(choice: str) -> str:
    return " ".join(_PICK.sub("", _LETTER.sub("", choice)).split()).casefold().rstrip(".…")


def same_choices(a, b) -> bool:
    left = [plain(o) for o in b]
    if not a or len(a) != len(left):
        return False
    for o in map(plain, a):
        hit = next((x for x in left if x == o or min(len(x), len(o)) >= CUT and (x.startswith(o) or o.startswith(x))), None)
        if hit is None:
            return False
        left.remove(hit)
    return True


def join(asks, decisions) -> dict[int, str]:
    """index in `asks` (each with chat, at, options) -> the code of its one twin."""
    hits = {n: [d["reply_code"] for d in decisions if d["asked_ref"] == a.chat and abs(d["created_at"] - a.at) <= WINDOW
                and same_choices(a.options, json.loads(d["options"] or "[]"))] for n, a in enumerate(asks)}
    wanted = [c for h in hits.values() for c in h]
    return {n: h[0] for n, h in hits.items() if len(h) == 1 and wanted.count(h[0]) == 1}
