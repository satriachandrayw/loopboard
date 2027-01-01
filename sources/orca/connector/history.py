"""What an item's own history says: its comments as plain lines, the codes its bot asked, and the owner's answers.

An event is `{"id": "e12", "kind": "commented", "at": <ms>, "actor": {"kind": "bot" | "owner", "chatId"}, "data": {"text", "ask", "answers"}}`.
`read` goes on from the last event it saw and returns the new state of the item, which the connector keeps (memory.py)."""
import re
from datetime import UTC, datetime

from cli import Failed
from plainline import MAX as LINE_MAX
from plainline import plain_line

LINES, CODES, QUESTIONS, ANSWERS, UNCODED = 5, 20, 20, 20, 10  # how many of each are kept
UNCODED_SECONDS = 2 * 86400  # sent this long after the question or its answer, then only while the item waits on it
PAGES = 40  # of 50 events; the next run reads on from there
ANSWER_MAX, CHAT_MAX = 2000, 100
DCODE = re.compile(r"(?<![A-Za-z0-9_-])D-[0-9]{1,6}(?![A-Za-z0-9_-])")
# The mark of a message this connector put on an item (commands.py).
MARK = re.compile(r"\[loopboard ([A-Za-z0-9_-]{1,64})\]")
# An answer names each question it answers: `<prompt> (D-12) → <his answer>`, one line per question.
_ANSWER_LINE = re.compile(r"^(?P<q>.*?[(\[]D-[0-9]{1,6}[)\]][^→]*?)\s*→\s*(?P<a>.*)$")
_BRACKETED = re.compile(r"[(\[](D-[0-9]{1,6})[)\]]")
NEW = {"last_activity": None, "last_event": None, "lines": [], "own": [], "asked": [], "questions": {}, "answers": [], "uncoded": [], "marks": {}}


def iso(ms) -> str:
    return datetime.fromtimestamp(int(ms) / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def cut(text, n: int) -> str:
    s = text.strip()
    if len(s) > n:
        head = s[:n - 1]
        s = (head.rsplit(" ", 1)[0] if " " in head else head).rstrip(" ,;:-") + "…"
    return s


def line(ref: str, at: str, by: str, kind: str, text: str | None) -> dict | None:
    return {"id": ref[:80], "at": at, "by": (by or "agent")[:64], "kind": kind, "text": text} if text else None


def _seq(ln: dict) -> int:
    """The number of the event a line came from (`e12`, `answer:e12`, `answer:e12:D-3`)."""
    m = re.match(r"(?:answer:)?e([0-9]+)(?::|$)", ln["id"])
    return int(m[1]) if m else 0


def _newest(lines) -> list[dict]:
    """The newest few, newest first. `lines` is newest first within a second."""
    out: dict[str, dict] = {}
    for ln in sorted((x for x in lines if x), key=lambda x: x["at"], reverse=True):
        out.setdefault(ln["id"], ln)
    return list(out.values())[:LINES]


def events(orca, number: int, after: str | None) -> tuple[list[dict], bool]:
    """(the events after that one, oldest first, whether that was all of them)."""
    out, cursor = [], after
    for _ in range(PAGES):
        page = orca.read("bot", "item", "show", str(number), *(("--after", cursor) if cursor else ()), "--json")
        found = page.get("events") if isinstance(page, dict) else None
        if not isinstance(found, list) or not all(isinstance(e, dict) for e in found):
            raise Failed("the history of the item cannot be read")
        out += found
        following = page.get("nextCursor")
        if not following or following == cursor or not found:
            return out, True
        cursor = following
    return out, False


def part(e: dict, name: str) -> dict:
    return e[name] if isinstance(e.get(name), dict) else {}


def said(e: dict) -> str:
    """The words of a comment; '' for any other event."""
    text = part(e, "data").get("text")
    return text if e.get("kind") == "commented" and isinstance(text, str) and e.get("id") and e.get("at") else ""


def by_bot(e: dict) -> bool:
    return part(e, "actor").get("kind") == "bot"


def mark_of(e: dict) -> str | None:
    """The command that a comment of ours carries out, by the mark at its end."""
    text = said(e).rstrip()
    found = list(MARK.finditer(text))
    return found[-1][1] if found and found[-1].end() == len(text) else None


def read(orca, number: int, *, last_activity, by: str, human: str, state: dict | None) -> tuple[dict, list[dict]]:
    """(the item's state after its new events, every line in them, oldest first)."""
    old = NEW | (state or {})
    found, all_read = events(orca, number, old["last_event"])
    new = {**old, "last_activity": last_activity if all_read else None, "last_event": found[-1]["id"] if found else old["last_event"],
           "marks": dict(old["marks"])}
    ours = {e["id"] for e in found if (m := mark_of(e)) and new["marks"].setdefault(m, e["id"]) == e["id"]}
    found = [e for e in found if e.get("id") not in ours]  # the task already shows what he sent from there
    bot = [line(str(e["id"]), iso(e["at"]), by, "comment", plain_line(said(e))) for e in found if said(e) and by_bot(e)]
    new["asked"] = _asked(found, old["asked"])
    new["questions"] = _questions(old["questions"], found)
    mine = _own_lines(found, human, new["questions"])
    new["lines"], new["own"] = _newest([*reversed(bot), *old["lines"]]), _newest([*reversed(mine), *old["own"]])
    new["answers"] = _answers(old["answers"], found, new["questions"], human)
    new["uncoded"] = _uncoded(old["uncoded"], found, number, human)
    return new, sorted((ln for ln in [*bot, *mine] if ln), key=lambda ln: (ln["at"], _seq(ln)))


def newest_lines(state: dict) -> list[dict]:
    """What a record carries: the bot's newest lines and the owner's, newest first. At a tie the later event comes first."""
    return sorted([*state["lines"], *state["own"]], key=lambda ln: (ln["at"], _seq(ln)), reverse=True)


def earlier(fresh: list[dict], newest: list[dict], size: int = 2 * LINES) -> list[list[dict]]:
    """The lines just read that must go before the newest ones, in parts, oldest part first, the newest line first in each."""
    there = {ln["id"] for ln in newest}
    upto = max((n for n, ln in enumerate(fresh, 1) if ln["id"] not in there), default=0)
    return [fresh[i:min(i + size, upto)][::-1] for i in range(0, upto, size)]


# --- codes and answers ---

def own_code(prompt: str) -> str | None:
    """A question's own code: the last one in brackets. One before it is an older question it cites."""
    found = _BRACKETED.findall(prompt)
    return found[-1] if found else None


def _prompts(e: dict) -> list[tuple[str, list[str]]]:
    """The questions of a bot's ask: (prompt, its choices)."""
    out = []
    asked = part(e, "data").get("ask")
    for q in (asked.get("questions") or ()) if isinstance(asked, dict) else ():
        if isinstance(q, dict) and isinstance(q.get("prompt"), str):
            labels = [o.get("label") for o in q.get("options") or () if isinstance(o, dict)]
            out.append((q["prompt"], [x.strip()[:300] for x in labels if isinstance(x, str) and x.strip()]))
    return out


def _asked(found, before) -> list:
    """Every code the bot named on the item, newest first, each with the chat it was named in."""
    new = [[[c, part(e, "actor").get("chatId")] for c in DCODE.findall(said(e))] for e in found if by_bot(e)]
    out: dict[str, list] = {}
    for code, chat in [*(p for codes in reversed(new) for p in reversed(codes)), *before]:
        out.setdefault(code, [code, chat])
    return list(out.values())[:CODES]


def _questions(before: dict, found) -> dict:
    """The codes of the bot's newest questions, by event."""
    out = dict(before)
    for e in found:
        if e.get("kind") == "commented" and by_bot(e) and part(e, "data").get("ask") and e.get("id"):
            own = [own_code(p) for p, _ in _prompts(e)]
            out[str(e["id"])] = list(dict.fromkeys(own if own and all(own) else DCODE.findall(said(e))))
    keep = sorted(out, key=lambda k: int(k[1:]) if k[1:].isdigit() else 0)[-QUESTIONS:]
    return {k: out[k] for k in keep}


def _split(text: str, codes) -> tuple[list[list], str | None]:
    """His answer per question, as [words, code], and the codes to name when it says no question itself."""
    out: list[list] = []
    for ln in (x.strip() for x in text.splitlines()):
        if not ln:
            continue
        if m := _ANSWER_LINE.match(ln):
            out.append([m["a"].strip(), own_code(m["q"])])
        elif out:
            out[-1][0] += "\n" + ln
        else:
            out.append([ln, None])
    if len(out) == 1 and out[0][1] is None:
        names = list(dict.fromkeys(codes))
        out[0][1] = names[0] if len(names) == 1 else None
        return out, f" ({', '.join(names)})" if names else ""
    return out, None


def _his(found):
    return [e for e in found if said(e) and part(e, "actor").get("kind") == "owner"]


def _own_lines(found, human: str, questions: dict) -> list[dict | None]:
    """His comments and answers, each one plain line; an answer that covers several questions is one line for each."""
    out = []
    for e in _his(found):
        to = part(e, "data").get("answers")
        if not to:
            out.append(line(str(e["id"]), iso(e["at"]), f"human:{human}", "comment", plain_line(said(e))))
            continue
        parts, tail = _split(said(e), questions.get(str(to)) or [])
        shown = [(body, code) for words, code in parts if (body := plain_line(words))]
        for n, (body, code) in enumerate(shown):
            end = tail if tail is not None else f" ({code})" if code else ""
            ref = f"answer:{e['id']}" + ("" if len(shown) == 1 else f":{code or n}")
            out.append(line(ref, iso(e["at"]), f"human:{human}", "comment", f"{cut(body, LINE_MAX - len(end))}{end}"))
    return out


def _answers(before, found, questions: dict, human: str) -> list[dict]:
    """His answers to questions with a code, whole, each with the address of its question."""
    out = {a["id"]: a for a in before}
    for e in _his(found):
        if not (to := part(e, "data").get("answers")):
            continue
        parts = [(w, c) for w, c in _split(said(e), questions.get(str(to)) or [])[0] if w.strip()]
        for words, code in parts:
            if code:
                ref = f"answer:{e['id']}" + ("" if len(parts) == 1 else f":{code}")
                out[ref] = {"to": f"code:{code}", "text": cut(words, ANSWER_MAX), "at": iso(e["at"]), "by": f"human:{human}", "id": ref}
    return sorted(out.values(), key=lambda a: (a["at"], a["id"]))[-ANSWERS:]


def _uncoded(before, found, number: int, human: str) -> list[dict]:
    """The questions the bot asked without naming a code anywhere, each with his answer once he gave it."""
    out = {a["ref"]: dict(a) for a in before}
    for e in found:
        if e.get("kind") != "commented" or not e.get("id") or not e.get("at"):
            continue
        if by_bot(e) and part(e, "data").get("ask"):
            chat, asked = part(e, "actor").get("chatId"), _prompts(e)
            if not isinstance(chat, str) or not 0 < len(chat) <= CHAT_MAX or chat.split() != [chat] \
                    or DCODE.search(" ".join([said(e), *(p for p, _ in asked)])):
                continue
            for n, (prompt, options) in enumerate(asked):
                ref = str(e["id"]) + (f".{n}" if len(asked) > 1 else "")
                out[ref] = {"ref": ref, "address": f"ask:{number}-{ref}", "chat": chat, "at": int(e["at"]) // 1000, "options": options[:10], "prompt": prompt}
        elif part(e, "actor").get("kind") == "owner" and part(e, "data").get("answers"):
            mine, text = [a for a in out.values() if a["ref"].partition(".")[0] == str(e["data"]["answers"])], said(e)
            for a in mine:
                words = text if len(mine) == 1 else next((ln.partition(" → ")[2] for ln in text.splitlines() if ln.startswith(a["prompt"] + " → ")), "")
                words = words.removeprefix(a["prompt"] + " → ") if len(mine) == 1 else words
                if words.strip() and "answer" not in a:
                    a["answer"] = {"to": a["address"], "text": cut(words, ANSWER_MAX), "at": iso(e["at"]), "by": f"human:{human}",
                                   "id": f"answer:{e['id']}" + (f":{a['ref'].partition('.')[2]}" if len(mine) > 1 else ""), "answered": int(e["at"]) // 1000}
    return sorted(out.values(), key=lambda a: (a["at"], a["ref"]))[-UNCODED:]


def questions_here(state: dict, *, waiting: bool, now: int) -> tuple[list[dict], list[dict]]:
    """(asked_here, the answers to them) as the record carries them. `waiting`: the item waits on him, so its newest question
    without an answer is the open one."""
    kept = state["uncoded"]
    last, asked, answers = max((a["at"] for a in kept), default=None), [], []
    for a in kept:
        is_open = waiting and "answer" not in a and a["at"] == last
        if is_open or max(a["at"], a.get("answer", {}).get("answered", 0)) >= now - UNCODED_SECONDS:
            asked.append({"address": a["address"], "in": f"chat:{a['chat']}", "at": iso(a["at"] * 1000), "options": a["options"], **({"open": True} if is_open else {})})
            if "answer" in a:
                answers.append({k: v for k, v in a["answer"].items() if k != "answered"})
    return asked, answers
