"""The question cards agents put on their Paperclip issues, as the Worker takes them (`[paperclip] questions = true`,
loopboard#5; docs/connectors.md, Question cards).

Pure mapping, no request: `paperclip.collect` reads the cards with the issue. An agent's own title, prompt and button
labels are sent as they are. A card that lets an agent use a tool, a secret or an account, and any kind not known here,
is `link_only`: it is sent with its link and one plain sentence, never with what the tool would do or its arguments.

With `answers = true` (loopboard#73) a card whose answer does nothing but record his choice also goes with its `form`:
what may be answered, and the card's `version`, which the delivery script compares right before it answers. A card
without one stays answered in Paperclip.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime

QUESTION_MAX, CONTEXT_MAX, ANSWER_MAX, LABEL_MAX = 300, 1000, 300, 300
OPTION_SHOWN = 80  # the board cuts a choice here, so a longer one is also written out in the context
CARDS_MAX, BUTTONS_MAX, SETTLED_MAX = 20, 40, 50  # per issue, as the Worker takes them
HOW = "Answer it in Paperclip. It only tells the agent your choice: a merge or a send does not happen by itself."
HOW_LINK = "Approve or refuse it in Paperclip. Read it there first: it gives the agent this access."
HOW_OTHER = "Open it in Paperclip to answer."
# How a card can end as "answered" without an answer.
NOT_ANSWERED = ("skipped", "withdrawn", "issue_closed", "addressee_deleted")
# A confirmation carrying one of these grants something, instead of asking a question.
GRANTS = ("toolAction", "secretProposal", "connectionAuthorization", "projectGitAuthorization")
# Everything a plain yes/no card may carry. A key not listed here may make its answer do more, so such a card has no form.
CONFIRM_KEYS = {"version", "prompt", "acceptLabel", "rejectLabel", "rejectRequiresReason", "rejectReasonLabel",
                "allowDeclineReason", "declineReasonPlaceholder", "detailsMarkdown", "supersedeOnUserComment", "target",
                "options", "defaultSelectedOptionIds", "minSelected", "maxSelected"}
QUESTION_KEYS = {"version", "title", "submitLabel", "supersedeOnUserComment", "questions", "questionSet", "runtimeRequestId"}
# Questions Paperclip, an app or a running tool asks through a card: the answer goes to it, or makes a task.
NOT_AN_AGENTS = ("mcp-elicit:", "mcp-task-input:", "mcp-elicitation:", "onboarding-welcome-choice:",
                 "paperclip-runner-question:")
FORM_QUESTIONS_MAX, FORM_PROMPT_MAX, FORM_LABEL_MAX, FORM_NOTE_MAX = 8, 1000, 300, 500


def _text(v) -> str:
    return " ".join(v.split()) if isinstance(v, str) else ""


def _block(v) -> str:
    return v.strip() if isinstance(v, str) else ""


def _cut(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def _dicts(v) -> list[dict]:
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _epoch(v) -> int | None:
    try:
        return int(datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp())
    except (ValueError, AttributeError, OverflowError, OSError):
        return None


def for_him(x: dict, users) -> bool:
    """Not addressed to an agent or to another person, and not put aside in Paperclip."""
    to = x.get("addresseeUserId")
    return not x.get("addresseeAgentId") and not x.get("dismissedAt") and (not to or not users or to in users)


def _choices(q: dict) -> list[dict]:
    """A question's options, without the ones that only open a text box."""
    return [o for o in _dicts(q.get("options")) if _text(o.get("label")) and o.get("id") and not o.get("freeText")]


def _listed(rows, label="label") -> list[str]:
    return [f"- {_text(r.get(label))}" + (f": {_text(r['description'])}" if _text(r.get("description")) else "")
            for r in rows if _text(r.get(label))]


def _yes_no(kind: str, p: dict) -> list[dict]:
    """The two buttons, with the labels Paperclip shows when the agent gave none."""
    yes, no = ("Confirm", "Decline") if kind == "request_confirmation" else ("Accept", "Reject")
    return [{"id": "accept", "label": _text(p.get("acceptLabel")) or yes},
            {"id": "reject", "label": _text(p.get("rejectLabel")) or no}]


def version(x: dict) -> str:
    """A fingerprint of what the card asks and whom: another one means it is no longer the card he answered."""
    seen = [x.get(k) for k in ("id", "kind", "title", "summary", "payload", "addresseeUserId", "addresseeAgentId")]
    return hashlib.sha256(json.dumps(seen, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:32]


def _form_options(rows: list[dict]) -> list[dict] | None:
    """Options whole, never cut: he must see all he picks from. None when one does not fit."""
    out = []
    for o in rows:
        label, note = _text(o.get("label")), _text(o.get("description"))
        if not label or not o.get("id") or len(str(o["id"])) > 200 or len(label) > FORM_LABEL_MAX or len(note) > FORM_NOTE_MAX:
            return None
        out.append({"id": str(o["id"]), "label": label, **({"note": note} if note else {})})
    return out if len(out) <= BUTTONS_MAX else None


def _confirm_form(kind: str, p: dict) -> dict | None:
    target = p.get("target")
    if set(p) - CONFIRM_KEYS:
        return None
    # Accepting a plan starts its work and a completion review closes the issue; every other custom target is unknown.
    if target and not (isinstance(target, dict) and target.get("type") == "issue_document" and target.get("key")
                       and target["key"] != "plan"):
        return None
    out: dict = {"type": "confirm", "reason": "required" if p.get("rejectRequiresReason") is True
                 else "no" if p.get("allowDeclineReason") is False else "optional"}
    if label := _text(p.get("rejectReasonLabel")) or _text(p.get("declineReasonPlaceholder")):
        out["reason_label"] = _cut(label, 240)
    if kind == "request_checkbox_confirmation":
        options = _form_options(_dicts(p.get("options")))
        if not options:
            return None
        most = p.get("maxSelected")
        out |= {"options": options, "min": int(p.get("minSelected") or 0),
                "max": min(int(most), len(options)) if most is not None else len(options),
                "selected": [str(i) for i in p.get("defaultSelectedOptionIds") or ()]}
    return out


def _question_form(x: dict, p: dict) -> dict | None:
    if set(p) - QUESTION_KEYS or p.get("runtimeRequestId") or str(x.get("idempotencyKey") or "").startswith(NOT_AN_AGENTS):
        return None
    whole = {q.get("id"): q for q in _dicts((p.get("questionSet") or {}).get("questions"))} \
        if isinstance(p.get("questionSet"), dict) else {}
    out = []
    for q in _dicts(p.get("questions")):
        w = whole.get(q.get("id"), {})
        prompt, note = _block(q.get("prompt")), _block(q.get("helpText")) or _block(w.get("helpText"))
        text = w.get("answerMode") == "text"
        options = [] if text else _form_options(
            [o for o in _dicts(q.get("options")) if not o.get("freeText")])
        # A rule for typed text (a number, a pattern) is checked in Paperclip's own form only.
        if not q.get("id") or len(str(q["id"])) > 200 or not prompt or len(prompt) > FORM_PROMPT_MAX \
                or len(note) > FORM_NOTE_MAX or options is None or w.get("textValidation"):
            return None
        free = any(o.get("freeText") for o in _dicts(q.get("options")))
        allowed = (w.get("customAnswer") or {}).get("enabled") is not False if w else q.get("allowOther") is not False
        other = text or free or allowed
        if not options and not other:
            return None
        text = text or not options  # only a text box is left
        out.append({"id": str(q["id"]), "prompt": prompt, "required": bool(q.get("required") or w.get("required")),
                    "mode": "text" if text else "multi" if q.get("selectionMode") == "multi" else "single",
                    "options": options, "other": other, **({"note": note} if note else {})})
    return {"type": "questions", "questions": out} if 0 < len(out) <= FORM_QUESTIONS_MAX else None


def form(x: dict) -> dict | None:
    """How the card may be answered on the board, with its `version`; None when it is answered in Paperclip only: it
    grants access, makes or starts work, closes the issue, was not asked by an agent, or is of a kind not known here."""
    p, kind = x.get("payload"), str(x.get("kind"))
    if not isinstance(p, dict) or not x.get("createdByAgentId"):
        return None
    try:
        out = _confirm_form(kind, p) if kind in ("request_confirmation", "request_checkbox_confirmation") else \
            _question_form(x, p) if kind == "ask_user_questions" else None
    except (TypeError, ValueError):
        return None
    return out and {"version": version(x), **out}


def card(x: dict, url: str | None, *, answers: bool = False) -> dict:
    """One pending card as the Worker's `cards` entry; with `answers`, also its `form` when the board may answer it."""
    p = x.get("payload") if isinstance(x.get("payload"), dict) else {}
    kind, title, summary = str(x.get("kind")), _text(x.get("title")) or _text(p.get("title")), _block(x.get("summary"))
    out = {"id": x["id"], "kind": kind[:60], "url": f"{url}#interaction-{x['id']}" if url else None,
           "asked_at": _epoch(x.get("createdAt"))}
    grants = kind == "request_confirmation" and any(p.get(k) for k in GRANTS)
    buttons: list[dict] = []
    if kind == "request_confirmation" and not grants:
        ask, extra, buttons = _block(p.get("prompt")), [_block(p.get("detailsMarkdown"))], _yes_no(kind, p)
    elif kind == "request_checkbox_confirmation":
        ask, buttons = _block(p.get("prompt")), _yes_no(kind, p)
        extra = ["\n".join(_listed(_dicts(p.get("options")))), _block(p.get("detailsMarkdown"))]
    elif kind == "request_item_verdicts":
        ask, extra = _block(p.get("prompt")), ["\n".join(_listed(_dicts(p.get("items")))), _block(p.get("detailsMarkdown"))]
    elif kind == "ask_user_questions" and _dicts(p.get("questions")):
        qs = _dicts(p.get("questions"))
        ask = _block(qs[0].get("prompt"))
        if len(qs) == 1:
            buttons, extra = _choices(qs[0]), ["\n".join(_listed([
                o for o in _choices(qs[0]) if _text(o.get("description")) or len(_text(o["label"])) > OPTION_SHOWN]))]
        else:  # several questions on one card: no single set of choices, so they are listed
            ask, extra = "\n".join(f"{n}. {_text(q.get('prompt'))}" for n, q in enumerate(qs, 1)), []
            title = title or f"{len(qs)} questions, first: {_text(qs[0].get('prompt'))}"
    else:
        what = _text((p.get("toolAction") or {}).get("toolDisplayName") if isinstance(p.get("toolAction"), dict) else None) \
            or _text(p.get("serviceName"))
        plain = f"An agent asks to use {what}" if what and (grants or kind == "connection_intent") else \
            "An agent asks for access" if grants or kind == "connection_intent" else "An agent has a suggestion for you"
        return {**out, "question": _cut(title or plain, QUESTION_MAX), "link_only": True,
                "answer_how": HOW_LINK if grants or kind == "connection_intent" else HOW_OTHER}
    # A question too long for its line is cut there, so its whole text then opens the context.
    question = _cut(title or " ".join(ask.split()) or "An agent asks you something", QUESTION_MAX)
    f = form(x) if answers else None
    if f is not None and f["type"] == "questions":  # the form says each question and option itself
        ask, extra = "", []
    elif f is not None and f.get("options"):
        extra = extra[1:]
    parts = [t for t in (ask, summary, *extra) if t and " ".join(t.split()) != question]
    context = "\n\n".join(dict.fromkeys(parts))
    if f is not None and len(context) > CONTEXT_MAX:
        f["cut"] = True
    return {**out, "question": question, "answer_how": HOW,
            **({"context": _cut(context, CONTEXT_MAX)} if context else {}), **({"form": f} if f else {}),
            "buttons": [{"id": str(b["id"])[:200], "label": _cut(_text(b["label"]), LABEL_MAX)} for b in buttons][:BUTTONS_MAX]}


def _answer(x: dict) -> str | None:
    """What was answered, in the card's own words; None when it was withdrawn, expired or replaced."""
    p = x.get("payload") if isinstance(x.get("payload"), dict) else {}
    r = x.get("result") if isinstance(x.get("result"), dict) else {}
    status, reason = x.get("status"), _text(r.get("reason"))
    if status in ("accepted", "rejected"):
        label = _yes_no(str(x.get("kind")), p)[status == "rejected"]["label"]
        picked = {str(v) for v in r.get("selectedOptionIds") or ()}
        chosen = [_text(o.get("label")) for o in _dicts(p.get("options")) if str(o.get("id")) in picked]
        return ": ".join(t for t in (label, ", ".join(chosen) or reason) if t)
    if status != "answered" or r.get("outcome") in NOT_ANSWERED:
        return None
    said = []
    questions = {q.get("id"): q for q in _dicts(p.get("questions"))}
    for a in _dicts(r.get("answers")):
        labels = {o["id"]: _text(o["label"]) for o in _choices(questions.get(a.get("questionId"), {}))}
        said += [labels[i] for i in a.get("optionIds") or () if i in labels]
        said += [_text(a.get("otherText"))] if _text(a.get("otherText")) else []
    return ", ".join(said) or _text(r.get("summaryMarkdown")) or "Answered"


def settled(x: dict, *, human: str, users, names: dict) -> dict:
    """One card that is no longer pending as the Worker's `settled_cards` entry."""
    answer = _answer(x)
    if not answer:
        return {"id": x["id"]}
    out = {"id": x["id"], "answer": _cut(answer, ANSWER_MAX)}
    if x.get("resolvedByUserId"):
        out["answered_by"] = f"human:{human}" if not users or x["resolvedByUserId"] in users else "human"
    elif x.get("resolvedByAgentId"):
        out["answered_by"] = f"agent:{names.get(x['resolvedByAgentId'], 'agent')}"
    if (at := _epoch(x.get("resolvedAt"))) is not None:
        out["answered_at"] = at
    return out


def of_issue(interactions, *, url, known, human: str, users, names: dict, answers: bool = False) -> tuple[list[dict], list[dict]]:
    """(`cards`, `settled_cards`) of one issue: its cards pending for him, oldest first, and which of the ones sent
    before (`known` ids) are pending no more."""
    rows = [x for x in _dicts(interactions) if isinstance(x.get("id"), str) and x["id"]]
    pending = [x for x in rows if x.get("status") == "pending" and for_him(x, users)]
    pending.sort(key=lambda x: (_epoch(x.get("createdAt")) or 0, x["id"]))
    cards = [card(x, url, answers=answers) for x in pending[:CARDS_MAX]]
    done = [settled(x, human=human, users=users, names=names) for x in rows
            if x["id"] in known and x.get("status") != "pending"]
    return cards, done[:SETTLED_MAX]
