"""Ask to validate, as one comment on a Paperclip issue, and which of the agent's comments answers it (loopboard#111;
docs/design-runner-queue.md § Ask to validate in Paperclip).

Pure text, no request. The comment names each done-when outcome and the one check, and asks the agent to start its answer
with `Validation <number>`, the message's own number: that ties the answer to this request, also when a note is open on the
same issue. An agent that leaves the number out is still understood when its comment gives the verdicts asked for.
"""
from __future__ import annotations

import re

CHECK = "Check: "  # how the Worker marks the one check at the end, the last line of `task_criteria`
MARK = re.compile(r"\bvalidation\s*#?\s*(\d+)\b", re.I)
OPENING = 80  # the number counts where an answer starts, not where one quotes an older request
# A verdict stands on its own (`1. met: ...`, `**Not met**`), unlike the word in a sentence ("I met the deadline").
VERDICT = re.compile(r"(?:^|[\s:*_(|\-\u2013\u2014])(?:not met|met|can(?:no|['\u2019]?)t tell)(?=\s*(?:[:.,;)(|*_\-\u2013\u2014]|$))", re.I | re.M)


def text(note: dict) -> str:
    """The comment without its `From Loopboard: ` start."""
    lines = [str(x).strip() for x in note.get("task_criteria") or () if str(x).strip()]
    check = lines.pop()[len(CHECK):] if lines and lines[-1].startswith(CHECK) else None
    out = [f"please validate this work ({note.get('task_key') or 'no task'}). Only check and report: change no status, assignee or "
           "approval, and start no other work."]
    if lines or check:
        out.append("For each line, say met, not met or can't tell, with evidence: a link, a test result, or what you saw in the live app.")
    else:
        out.append("No done-when is written for it. Name what this issue asks for, and for each part say met, not met or can't tell, with "
                   "evidence: a link, a test result, or what you saw in the live app.")
    if lines:
        out.append("Done when:\n" + "\n".join(f"{n}. {x}" for n, x in enumerate(lines, 1)))
    if check:
        out.append(f"The one check at the end:\n- {check}")
    if said := str(note.get("text") or "").strip():
        out.append(f"Look at this in particular: {said}")
    out.append(f"Start your reply with: Validation {int(note['id'])}")
    return "\n\n".join(out)


def number(comment: str) -> int | None:
    """The request a comment says it answers, or None."""
    m = MARK.search(comment[:OPENING])
    return int(m[1]) if m else None


def gives_verdicts(comment: str) -> bool:
    return VERDICT.search(comment) is not None


def answer(note: dict, said: list[tuple[dict, str]]) -> tuple[dict, str] | None:
    """The comment that answers this request, of what agents wrote after it, oldest first: the first with its number, else the
    first with verdicts and no number at all."""
    return next((x for x in said if number(x[1]) == note["id"]), None) \
        or next((x for x in said if number(x[1]) is None and gives_verdicts(x[1])), None)
