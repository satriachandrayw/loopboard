"""Rewrite open epics' and tasks' text in the writing standard (docs/design-writing-standard.md): a one-sentence
goal, a description of 2 to 5 short sentences, a done when of 1 to 5 short outcomes and one check at the end
(the `Check:` last line of done when), in plain English.

A model drafts each rewrite; this script decides what is proposed. A proposal keeps every link, code, number and
name of the old text (a dropped one is asked for again; if still missing, the old sentence that holds it goes
under `Details:`) and adds none (a proposal that adds one is never made: the old text stays). It says each fact
once: a Details line that repeats the text above it, or another Details line, is dropped. Details holds at most
DETAILS_MAX short lines, and the card is no longer than the old text (plus any part the old text lacked); a
draft that still breaks either after the retries is held for review, so nothing is cut silently. A second read
by the model lists statements the old text does not support; one it still finds holds the row for review too.
A part the old text does not support stays as it is: the check is filled only when the old text names one.
Text already in the standard, and rows with no text of their own, are not sent to the model.

  uv run python scripts/rewrite_text.py --d1 --keys DEMO-E1,DEMO-4 --out DIR    # dry run: plan + side-by-side
  uv run python scripts/rewrite_text.py --d1 --all-open --out DIR               # dry run over all open work
  uv run python scripts/rewrite_text.py --d1 --all-open --counts --usage-from DIR/rewrite-plan-<ts>.json
  uv run python scripts/rewrite_text.py --d1 --apply DIR/rewrite-plan-<ts>.json --out DIR   # undo file first
  uv run python scripts/rewrite_text.py --d1 --undo DIR/rewrite-undo-<ts>.json

The dry run writes nothing to the board. --apply writes exactly the reviewed plan file's proposals (no new model
call), guarded on each row still holding the text the plan read. A task that follows its source
(`text_from_source = 1`) stops following it, as a person's edit does, so the next sync keeps the rewrite; --undo
restores the text and the following. An epic has one text field (`goal`): its rewrite is stored there as
paragraphs: goal, description, `Done when:` with its `Check:` line, then `Details:`.

The model is any OpenAI-compatible chat endpoint: --base-url (default: Workers AI in CLOUDFLARE_ACCOUNT_ID) and
REWRITE_API_KEY (default: CLOUDFLARE_API_TOKEN). --d1 reads CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID and
LOOPBOARD_D1_DATABASE_ID from the environment, with per-table selects only.
"""
import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from loopboard import writing_standard as ws  # noqa: E402
from loopboard.model import AUTO_DONE_WHEN  # noqa: E402
from loopboard.source_text import DESCRIPTION_MAX, DONE_WHEN_MAX, GOAL_MAX, _done_when  # noqa: E402
from move_project import RestRepo, SqliteRepo  # noqa: E402,F401  (SqliteRepo: --sqlite and the tests)

USER_AGENT = "loopboard-rewrite-text/1"
ACTOR = "hermes"
CHUNK = 40  # rows per write batch (two statements each)
EPIC_MAX = 2000
# gpt-oss-120b keeps its reasoning short on long agent text; the DeepSeek and GLM models on Workers AI spent
# their whole token budget reasoning on the longest sample rows (dry run, 15 Dec 2026).
DEFAULT_MODEL = "@cf/openai/gpt-oss-120b"
# The second read: gpt-oss-120b missed meaning drift in the round 2 sample (a number credited to the wrong
# survey, an outcome merged into another); DeepSeek v4.1 flash and GLM 5.3 caught both (15 Dec 2026). It needs
# a large token budget: it reasons before it answers.
DEFAULT_JUDGE_MODEL = "@cf/deepseek-ai/deepseek-v4.1-flash-1214"
JUDGE_MAX_TOKENS = 16000
# US$ per million input and output tokens, from the Workers AI model catalog (read 15 and 16 Dec 2026).
PRICES = {"@cf/deepseek-ai/deepseek-v4.1-flash-1214": (0.3, 1.2), "@cf/zai-org/glm-5.3": (1.4, 4.4),
          "@cf/openai/gpt-oss-120b": (0.35, 0.75), "@cf/openai/gpt-oss-20b": (0.2, 0.3),
          "@cf/google/gemma-4-26b-a4b-it": (0.1, 0.3), "@cf/meta/llama-4-scout-17b-16e-instruct": (0.27, 0.85),
          "@cf/mistralai/mistral-small-3.1-24b-instruct": (0.351, 0.555),
          # through the AI Gateway (billed there; the gateway log's `cost` is the real figure), read 16 Dec 2026
          "meta/muse-ember-1.0": (0.1, 0.5), "google/gemini-2.5-flash-lite": (0.1, 0.4),
          "google/gemini-3.1-flash-lite": (0.25, 1.5), "google/gemini-3.5-flash-lite": (0.3, 2.5)}
_AUTO_DESCRIPTION = ("Created from ", "Migrated from ")
TASK_FIELDS = ("goal", "description", "done_when")
DETAILS_MAX = 6  # Details lines in a rewritten card; more holds the draft for review (nothing is cut)
DETAIL_WORDS = 25

# --- facts: what a rewrite must keep and must not add ---

_URL = re.compile(r"https?://[^\s<>()\[\]`'\"]+")
_SPAN = re.compile(r"`+([^`\n]+?)`+")
_CODE = re.compile(
    r"(?<![\w$/.-])(?:"
    r"#\d+"                                                    # issue and pull request numbers
    r"|\$[A-Za-z_][A-Za-z0-9_]*"                               # environment variables
    r"|--[a-z][\w-]*"                                          # command flags
    r"|[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+"                          # keys and codes: DEMO-12, AB-12, QA-45
    r"|(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{2,}"          # capitals with a digit: R2, Q25, 3HYA5B
    r"|(?:[\w.-]+/)+[\w.*-]+"                                  # paths
    r"|[\w-]+\.(?:py|tsx?|jsx?|md|jsonc?|sql|sh|toml|ya?ml|css|html|mp4|png|pdf)\b"  # file names
    r"|[a-z][a-z0-9]*(?:_[a-z0-9]+)+"                          # snake_case
    r"|[a-z]+(?:[A-Z][a-z0-9]*)+"                              # camelCase
    r"|[a-z]+\d[a-z0-9]*"                                      # lowercase with a digit: v3, w52
    r"|(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{7,40}"        # commit hashes
    r")(?![\w-])")
_NUMBER = re.compile(r"(?<![\d.,])\d+(?:[.,:]\d+)*")
_WORD = re.compile(r"(?<![\w'-])[A-Za-z][A-Za-z'-]*(?![\w])")  # a word with no digit (Rp4.9k is a number)
_LINE_START = re.compile(r"^\s*(?:[>|]\s*)*(?:[-*+]\s+|\d+[.)]\s+)?(?:\[[ xX]\]\s+)?")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s")
KINDS = ("link", "code", "number", "name", "phrase", "pair")
# Only these count as facts a rewrite adds: a phrase or a number-word pair of the new text is its own wording.
ADDED_KINDS = ("link", "code", "number", "name")
_WIKI_TITLE = re.compile(r"\[\[([^\]\n]+)\]\]")
_WIKI_LABEL = re.compile(r"(?i)\bwiki\s*:\s*")
_STOP = {"of", "to", "the", "a", "an", "and", "or", "in", "on", "at", "for", "per", "from", "by", "with", "than",
         "as", "is", "are", "was", "were", "be", "it", "its", "this", "that", "into", "out", "up", "against",
         "about", "around", "under", "over", "only", "just", "than", "vs", "versus", "across", "after", "before"}
PAIR = " … "  # a number and the word next to it, one fact: "16 … rate"


def _plain(text: str) -> str:
    return (text or "").replace("**", "").replace("__", "").replace("’", "'")


def _mask(text: str, start: int, end: int) -> str:
    return text[:start] + "~" * (end - start) + text[end:]


def _clean(token: str) -> str:
    return token.rstrip(".,;:!?)")


def _wiki_titles(t: str) -> list[str]:
    """Wiki note titles: `[[Title]]`, and the items after a `Wiki:` label up to the end of its sentence, split on
    commas and semicolons, without a parenthetical note."""
    out = [m.group(1).strip() for m in _WIKI_TITLE.finditer(t)]
    for m in _WIKI_LABEL.finditer(t):
        rest = re.split(r"\.(?:\s|$)|\n", t[m.end():], maxsplit=1)[0]
        for item in re.split(r"[;,]", rest):
            item = re.sub(r"\([^)]*\)", "", item).strip(" .)")
            item = re.sub(r"^(?:and|or)\s+", "", item)
            if len(item.split()) >= 2 and "[[" not in item:
                out.append(re.sub(r"\s+", " ", item))
    return out


_CAP = re.compile(r"[A-Z][A-Za-z]*(?:-[A-Za-z]+)*$")
# Words that open a sentence and are no part of a name after them ("The PDF", "Today Acme").
_STARTERS = {"The", "A", "An", "This", "That", "These", "Those", "Today", "We", "It", "Its", "Our", "Each", "Every",
             "When", "If", "Then", "Now", "Next", "Later", "Only", "No", "Not", "Also", "And", "But", "For", "In",
             "On", "At", "To", "From", "With", "After", "Before", "So", "Why", "What", "How", "Who", "Where", "All",
             "Any", "Some", "One", "Both", "Most", "Many", "Here", "There", "They", "You", "I", "He", "She", "As",
             "By", "Of", "Or", "Is", "Are", "Was", "Do", "Does", "See", "Use", "Run", "Add", "Fix", "Make", "Keep"}
_OPENERS = "\"'([{\u201c\u2018"
_CLOSERS = ".,;:!?)]}\"'\u201d\u2019"


def _name_runs(body: str) -> list[str]:
    """Capitalised words in a row (two or more, no digits) that do not start a sentence: one name. Punctuation
    after a word ends the run."""
    out, run = [], []

    def close():
        if len(run) >= 2:
            out.append(" ".join(run))
        run.clear()

    tokens = body.split()
    for i, tok in enumerate(tokens):
        lead = tok[:1] in _OPENERS
        word = tok.strip(_OPENERS).rstrip(_CLOSERS)
        prev = tokens[i - 1].rstrip(_CLOSERS[5:]) if i else ""
        opens = i == 0 or prev[-1:] in ".!?" or tokens[i - 1].endswith(":")
        if lead:
            close()
        # a sentence's first word starts a name only when it looks like one on its own (AcmeHub, CEO)
        named = word.isupper() or any(c.isupper() for c in word[1:])
        if _CAP.match(word) and len(word) > 1 and not (opens and not run and (word in _STARTERS or not named)):
            run.append(word)
        else:
            close()
        if tok.rstrip(_CLOSERS) != tok:
            close()
    close()
    return out


def _pairs(t: str) -> list[str]:
    """Each number with the word next to it in the same clause: the word after it (past a unit sign), else the
    word before it; a small word (of, to, the) does not count."""
    out = []
    for m in _NUMBER.finditer(t):
        num = m.group(0).rstrip(".,:")
        if re.match(r"\s*(?:-|\u2013|to)\s*\d", t[m.end():]):
            continue  # the start of a range (95-100 page loads): the range's end carries the word
        after = re.match(r"\s*%?\)?\s*([A-Za-z][A-Za-z'-]*)", t[m.end():])
        word = after.group(1) if after and after.group(1).lower() not in _STOP else None
        if word is None:
            before = re.search(r"([A-Za-z][A-Za-z'-]*)[^\w,.;:\n]{0,3}$", t[:m.start()])
            word = before.group(1) if before and before.group(1).lower() not in _STOP else None
        word = (word or "").strip("'-")
        if len(word) > 1:
            out.append(num + PAIR + word)
    return out


def _pair_present(value: str, text: str) -> bool:
    num, word = value.split(PAIR)
    stem = word.lower()[:5]
    tokens = re.findall(r"[A-Za-z][A-Za-z'-]*|\d+(?:[.,:]\d+)*", _plain(text))
    for i, tok in enumerate(tokens):
        if tok == num:
            near = tokens[max(0, i - 4):i] + tokens[i + 1:i + 5]
            if any(w.lower().startswith(stem) for w in near):
                return True
    return False


def _masked(t: str) -> str:
    """The text with its links and codes masked, so their digits are not read as numbers."""
    for rx in (_URL, _SPAN, _CODE):
        for m in list(rx.finditer(t)):
            t = _mask(t, m.start(), m.end())
    return t


def facts(text: str, *, labels: bool = True) -> dict[str, list[str]]:
    """The links, codes, numbers and names of a text, each in order of first use. A name is a capitalised word
    that does not open a sentence or a line, outside headings; with `labels`, also a capitalised word right
    before a colon (`Wiki: ...`), which carries meaning in old text but is the model's own wording in new.
    A phrase is a wiki note title or capitalised words in a row (`Google Search Console`), kept whole; a pair
    is a number with the word next to it (`16 … rate`), so one number for two facts keeps both."""
    out: dict[str, list[str]] = {k: [] for k in KINDS}

    def add(kind, value):
        if value and value not in out[kind]:
            out[kind].append(value)

    t = _plain(text)
    for title in _wiki_titles(t):
        add("phrase", title)
    for line in t.split("\n"):
        if not _HEADING.match(line):
            for cell in line.split("|"):
                for run in _name_runs(cell[_LINE_START.match(cell).end():]):
                    add("phrase", run)
    for rx, kind, group in ((_URL, "link", 0), (_SPAN, "code", 1), (_CODE, "code", 0)):
        for m in list(rx.finditer(t)):
            add(kind, _clean(m.group(group).strip()) if kind != "code" or group else _clean(m.group(0)))
            t = _mask(t, m.start(), m.end())
    # Heading text and the numbering of headings and ordered lists ("## 2. Background", "3) Step") are not facts.
    numbered = "\n".join("" if _HEADING.match(ln) else re.sub(r"^\s*\d+[.)]\s+", "", ln) for ln in t.split("\n"))
    for m in _NUMBER.finditer(numbered):
        add("number", m.group(0).rstrip(".,:"))
    for pair in _pairs(numbered):
        add("pair", pair)
    for line in t.split("\n"):
        if _HEADING.match(line):
            continue
        for cell in line.split("|"):
            body = cell[_LINE_START.match(cell).end():]
            for m in _WORD.finditer(body):
                w = m.group(0).rstrip("'-")
                before = body[:m.start()].rstrip()
                opens = not before or before[-1] in ".!?"
                label = labels and body[m.end():m.end() + 1] == ":"
                if w[0].isupper() and len(w) > 1 and (label or not opens):
                    # "PDF-first", "Style-buddy": the capitalised part is the name, the rest is a plain word
                    head, _, tail = w.partition("-")
                    add("name", head if tail and tail.islower() and len(head) > 1 else w)
    return out


def present(kind: str, value: str, text: str) -> bool:
    t = _plain(text)
    if kind == "link":
        return value in t
    if kind == "number":
        return re.search(rf"(?<!\d)(?<!\d[.,]){re.escape(value)}(?!\d)(?![.,]\d)", t) is not None
    if kind == "name":
        return re.search(rf"(?<![\w']){re.escape(value)}(?![\w'])", t, re.I) is not None
    if kind == "phrase":
        words = r"\s+".join(re.escape(w) for w in value.split())
        return re.search(rf"(?<![\w']){words}(?![\w'])", t, re.I) is not None
    if kind == "pair":
        return _pair_present(value, t)
    return re.search(rf"(?<!\w){re.escape(value)}(?!\w)", t) is not None


def check(old: str, new: str, allowed: str = "") -> dict[str, list[str]]:
    """`missing`: facts of the old text the new one lacks; `added`: facts of the new text that neither the old
    text nor `allowed` (the title, which stays as it is) has. Links, codes, numbers, then names."""
    of, nf = facts(old), facts(new, labels=False)
    missing = [v for k in KINDS for v in of[k] if not present(k, v, new)]
    added = [v for k in ADDED_KINDS for v in nf[k] if not present(k, v, old) and not present(k, v, allowed)]
    return {"missing": missing, "added": added}


# --- the model ---

SYSTEM = """You rewrite the text of one {kind} on a work tracker so a busy product owner understands it on the first read.
Write like a product manager writing a short PRD: plain English, short sentences, active voice, everyday words.

How to write (plain language):
- Put the main point first: the outcome, then the problem, then what changes.
- One idea per sentence. Aim for 8 to 20 words; never more than 25.
- Write whole sentences with a subject and a verb. No fragments, no headline style ("Reports in-app, PDF export."), no strings of nouns.
- Active voice: say who does what ("Codex reviews each card"), not "each card is reviewed".
- Everyday words: use, not utilize or leverage; fix, not address; need, not require; start, not initiate; about, not regarding.
- No filler and no hype: drop "various", "robust", "seamless", "going forward", "in order to".
- Keep each fact's meaning exactly: the same subject, time, condition and order. Do not join two facts in one sentence if that makes one seem to cause, own or limit the other.
- Numbers as digits with their unit; dates as in the old text.

Return only a JSON object with these keys:
- "goal": one short sentence (at most 15 words and {goal_chars} characters) on the outcome for the user or the business. Not a task list and not a note to the agent.
- "description": 2 to 5 short sentences (each at most 25 words): the problem, who it is for, and what changes. Plain prose: no headings, lists, tables or code blocks.
- "done_when": 1 to 5 short outcomes that must be true when the work is done, each one line (together at most 220 characters).
- "check": the one check at the end that proves it is done: a test run, a read-back, a page to open. One sentence of at most 25 words, or null.
- "details": at most 6 short lines (each at most 20 words) for the specifics the fields above leave out: links, file paths, commands, codes, ids, numbers, names and dates. Use [] when nothing is left.
- "unsure": one sentence on anything you could not tell from the text, or null.

Rules:
1. Use only what the old text says. Never add a fact, number, name, link, date, reason or plan that is not in it.
2. Keep every link, number, code, id, file path, date and name of the old text, written exactly as in the old text (same digits, spelling and capitals; do not write numbers as words). Put each one in a sentence where it helps the reader, else in "details".
3. If the old text does not say something (who it is for, what done looks like), do not guess: leave it out. Return null for "goal" when the text states no outcome, null for "done_when" when it states no done when, acceptance criteria or checklist of its own, and null for "check" unless the old text names a check (a test, a command, a read-back, a page or report to look at). Never make up outcomes or checks. If the old goal is cut off (ends with "…"), write a whole goal from the text.
4. Notes to the agent about its run (review rounds, commands to run, worktrees, test logs) stay out of the sentences; their specifics go in "details".
5. Keep product, page and screen names, and quoted interface text, as written. Write code, paths and commands in backticks, as the old text does.
6. Use plain ASCII hyphens and apostrophes.
7. The title stays as it is. Do not repeat the title in any field, and put no lone word or number in "details": each line says what its specific is.
8. Say each fact once. Never repeat in "details" what the goal, description, done_when or check already say, and never put the same fact in two places. A number may appear twice when it is two different facts (16% of answers, and a 16% repeat-buyer rate): keep both, each next to its own word.
9. Be short: the whole card must be shorter than the old text. Drop run history, repeats and filler; keep the facts.{examples}"""


JUDGE = """You check a rewrite of a work item's text against the old text it was made from, line by line.
For each line of NEW (each sentence of the goal and description, each done-when outcome, the Check line, each
Details line), find the OLD text that says it. Flag the line when OLD does not say it, or says it differently:
- a number, percentage or count tied to a different thing, period, version or event than in OLD;
- two OLD facts merged so one now seems to cause, belong to or limit the other;
- a person doing in NEW what they did not do in OLD (asked, decided, approved, owns, started, caught);
- something planned or proposed in OLD stated as done or measured in NEW, or the reverse;
- a step, condition or order from OLD (first, before, only after, compare with) lost from its outcome;
- a Check line OLD does not name (a test, command, read-back, page or report to look at).
The goal states the outcome OLD wants; phrasing it as already true is fine. Rewording and shortening are fine.
A Details line that copies OLD is fine.
Then list what NEW drops: each plan, step, order, reason, condition or decision OLD states about the work that
NEW does not say at all. Notes to the agent about its run (review rounds, commands, worktrees, test logs) and
repeats may be dropped.
Return only a JSON object: {"unsupported": ["<the line in NEW>: <what OLD says instead>", ...], "dropped":
["<what OLD says that NEW leaves out>", ...]}, each [] when there is nothing to list."""


def judge_messages(old_text: str, new_text: str, title: str) -> list[dict]:
    return [{"role": "system", "content": JUDGE},
            {"role": "user", "content": f"TITLE:\n{title}\n\nOLD:\n{old_text}\n\nNEW:\n{new_text}"}]


EXAMPLES_FILE = Path(__file__).resolve().parent / "rewrite_examples.json"  # public demo examples
EXAMPLES: list[dict] | None = None  # set by --examples (a private file read by path); else the demo file


def load_examples(path) -> list[dict]:
    """Worked examples: a list of {"kind", "old" (what the model is sent), "answer" (a good JSON reply)}."""
    return json.loads(Path(path).read_text())


def examples_block(examples: list[dict]) -> str:
    if not examples:
        return ""
    out = ["", "", "Worked examples: an old text, then a good answer. Copy their style, never their content."]
    for i, ex in enumerate(examples, 1):
        out += ["", f"EXAMPLE {i} ({ex['kind']})", "OLD: " + json.dumps(ex["old"], ensure_ascii=False),
                "ANSWER: " + json.dumps(ex["answer"], ensure_ascii=False)]
    return "\n".join(out)


def prompt(row: dict, examples: list[dict] | None = None) -> list[dict]:
    if row["kind"] == "epic":
        old = {"title": row.get("title"), "text": row.get("goal")}
    else:
        dw = row.get("done_when")
        old = {"title": row.get("title"), "goal": row.get("goal"), "description": row.get("description"),
               "done_when": None if _auto_criteria(dw) else dw}
    if examples is None:
        examples = EXAMPLES if EXAMPLES is not None else load_examples(EXAMPLES_FILE)
    goal_chars = ws.EPIC_GOAL_CHARS if row["kind"] == "epic" else GOAL_MAX
    system = SYSTEM.format(kind=row["kind"], goal_chars=goal_chars, examples=examples_block(examples))
    return [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(old, ensure_ascii=False)}]


class ModelClient:
    """An OpenAI-compatible chat completions endpoint: call it with messages, get (text, usage)."""

    def __init__(self, base_url: str, api_key: str, model: str, *, timeout: int = 300, max_tokens: int = 12000,
                 extra: dict | None = None):
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.key, self.model, self.timeout, self.max_tokens = api_key, model, timeout, max_tokens
        self.extra = extra or {}  # more body fields, such as reasoning_effort

    def __call__(self, messages: list[dict]) -> tuple[str, dict]:
        fields = {"model": self.model, "messages": messages, "temperature": 0.2, "max_tokens": self.max_tokens,
                  **self.extra}
        # an option set to null leaves the field out (Claude Sonnet 5.5 on the AI Gateway refuses `temperature`)
        body = json.dumps({k: v for k, v in fields.items() if v is not None}).encode()
        tries = 6
        for attempt in range(tries):
            req = urllib.request.Request(self.url, data=body, method="POST", headers={
                "Authorization": f"Bearer {self.key}", "Content-Type": "application/json", "User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    res = json.loads(r.read())
                break
            except urllib.error.HTTPError as e:
                if e.code not in (429, 500, 502, 503, 504) or attempt == tries - 1:
                    raise RuntimeError(f"model HTTP {e.code}: {e.read()[:300]!r}") from None
            except (urllib.error.URLError, TimeoutError):
                if attempt == tries - 1:
                    raise
            time.sleep(min(2 ** (attempt + 1), 30))  # Workers AI answers 429 "capacity exceeded" at busy times
        msg = (res.get("choices") or [{}])[0].get("message") or {}
        return msg.get("content") or "", res.get("usage") or {}


class ClaudeCLI:
    """The Claude Code CLI already logged in on this machine (`claude -p`, no tools), as a drafter: messages in,
    (text, usage) out. A retry's earlier answer and feedback go in the one prompt."""

    def __init__(self, model: str, *, timeout: int = 600):
        self.model, self.timeout = model, timeout
        self.cwd = tempfile.mkdtemp(prefix="rewrite-claude-")  # empty: no project instructions are loaded

    def __call__(self, messages: list[dict]) -> tuple[str, dict]:
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        turns = [m for m in messages if m["role"] != "system"]
        parts = [turns[0]["content"]]
        for m in turns[1:]:
            label = "YOUR EARLIER ANSWER" if m["role"] == "assistant" else "FEEDBACK ON IT"
            parts.append(f"=== {label} ===\n{m['content']}")
        if len(turns) > 1:
            parts.append("Return the whole corrected JSON object only.")
        cmd = ["claude", "-p", "--model", self.model, "--output-format", "json", "--no-session-persistence",
               "--tools", "", "--strict-mcp-config", "--system-prompt", system]
        out, r = None, None
        for attempt in range(3):
            r = subprocess.run(cmd, input="\n\n".join(parts), capture_output=True, text=True, timeout=self.timeout,
                               cwd=self.cwd)
            try:
                out = json.loads(r.stdout)
            except ValueError:
                out = None
            if out and not out.get("is_error"):
                break
            if attempt == 2:
                raise RuntimeError(f"claude -p failed: rc={r.returncode} {(r.stdout or r.stderr)[:300]!r}")
            time.sleep(20 * (attempt + 1))
        u = out.get("usage") or {}
        tokens_in = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens",
                                                      "cache_read_input_tokens"))
        return out.get("result") or "", {"prompt_tokens": tokens_in, "completion_tokens": int(u.get("output_tokens") or 0),
                                         "cost_usd": out.get("total_cost_usd") or 0}


def drafter_client(spec: str, *, base_url: str | None, api_key: str | None, max_tokens: int = 12000):
    """`claude-cli:MODEL` drafts through the Claude Code CLI; anything else is a model on an OpenAI-compatible
    endpoint (by default Workers AI)."""
    if spec.startswith("claude-cli:"):
        return ClaudeCLI(spec.split(":", 1)[1])
    return ModelClient(base_url, api_key, spec, max_tokens=max_tokens)


def parse(text: str) -> tuple[dict | None, str | None]:
    """The reply's JSON object, or (None, why not)."""
    t = (text or "").strip()
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end < start:
        return None, "the reply is not JSON"
    try:
        v = json.loads(t[start:end + 1])
    except ValueError:
        return None, "the reply is not JSON"
    return (v, None) if isinstance(v, dict) else (None, "the reply is not JSON")


# --- proposals ---

def _auto_description(v) -> bool:
    return not (v or "").strip() or (v or "").strip().startswith(_AUTO_DESCRIPTION)


def _auto_criteria(v) -> bool:
    return not (v or "").strip() or (v or "").strip() == AUTO_DONE_WHEN


def old_fields(row: dict) -> dict:
    return {"goal": row.get("goal")} if row["kind"] == "epic" else {k: row.get(k) for k in TASK_FIELDS}


def epic_parts(text: str | None) -> dict:
    """An epic's one field read in the layout this script writes: goal paragraph, description, `Done when:`
    bullets with the `Check:` line, `Details:` lines."""
    t = (text or "").strip()
    goal = ws.epic_goal(t)
    rest = t[len(goal):].strip()
    details = ""
    m = re.search(r"(?im)^details:\s*$", rest)
    if m:
        rest, details = rest[:m.start()].strip(), rest[m.end():].strip()
    criteria = ""
    m = re.search(r"(?im)^(?:done when|acceptance criteria):\s*$", rest)
    if m:
        rest, criteria = rest[:m.start()].strip(), rest[m.end():].strip()
    return {"goal": goal, "description": rest, "criteria": criteria, "details": details}


def has_checks(row: dict) -> bool:
    """The old text states its own done when: a done when, or a Done when / Acceptance criteria block or a
    checklist in the text (source_text's rule). Without it, outcomes would be invented, so none are written."""
    if row["kind"] == "task" and not _auto_criteria(row.get("done_when")):
        return True
    text = row.get("goal") if row["kind"] == "epic" else row.get("description")
    return _done_when((text or "").split("\n"))[0] is not None


def no_text(row: dict) -> bool:
    if row["kind"] == "epic":
        return not (row.get("goal") or "").strip()
    return (not (row.get("goal") or "").strip() and _auto_description(row.get("description"))
            and _auto_criteria(row.get("done_when")))


def standard_problems(kind: str, fields: dict) -> list[str]:
    """Each part that breaks the standard, as `part: problem`."""
    out = []
    if kind == "epic":
        p = epic_parts(fields.get("goal"))
        out += [f"goal: {x}" for x in ws.goal_problems(p["goal"], max_chars=ws.EPIC_GOAL_CHARS)]
        if p["description"]:
            out += [f"description: {x}" for x in ws.description_problems(p["description"])]
        if p["criteria"]:
            out += [f"done when: {x}" for x in ws.done_problems(p["criteria"])]
        return out
    if not (fields.get("goal") or "").strip():
        out.append("goal: missing")
    out += [f"goal: {x}" for x in ws.goal_problems(fields.get("goal"))]
    out += [f"description: {x}" for x in ws.description_problems(fields.get("description"))]
    out += [f"done when: {x}" for x in ws.done_problems(fields.get("done_when"))]
    if ws.check_missing(fields.get("done_when")):
        out.append("check: missing")
    return out


def fine(row: dict) -> bool:
    """Already in the standard: nothing for the model to do."""
    if row["kind"] == "task" and _auto_description(row.get("description")):
        return False
    return not standard_problems(row["kind"], old_fields(row))


_ASCII = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2019": "'", "\u2018": "'",
                        "\u201c": '"', "\u201d": '"', "\u00a0": " ", "\u202f": " "})


def _tidy(v) -> str:
    """A model string with plain hyphens, quotes and spaces (models write U+2011 inside words and codes)."""
    if isinstance(v, list):  # some models send prose as a list of sentences
        v = " ".join(str(x).strip() for x in v if str(x).strip())
    return str(v).translate(_ASCII).strip()


def _bullets(items) -> list[str]:
    out = []
    if isinstance(items, str):
        items = [items]
    for x in items or []:
        x = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", _tidy(x)).strip()
        if x:
            out.append(x)
    return out


def _norm(line: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _plain(line).lower()).strip()


def _fact_set(text: str) -> set[tuple[str, str]]:
    f = facts(text, labels=False)
    return {(k, v) for k in KINDS for v in f[k]}


def _low(fs: set) -> set:
    return {(k, v.lower()) for k, v in fs}


def _words(text: str) -> set[str]:
    return {w for w in _norm(text).split() if len(w) > 3}


def dedupe_details(details: list[str], main: str, kept=()) -> list[str]:
    """Details that say something the text above (`main`) and the other Details lines do not: a line whose
    facts are all in `main` (or, with no facts, whose words mostly are) goes, and of two lines where one's facts
    are part of the other's, the fuller one stays. `kept` lines (old sentences kept for a dropped fact) win over
    model lines and are never dropped."""
    out: list[tuple[str, set, bool]] = []
    main_words = _words(main)
    for line, is_kept in [(k, True) for k in kept] + [(d, False) for d in details]:
        fs, ws_ = _fact_set(line), _words(line)
        if not is_kept:
            if fs and all(present(k, v, main) for k, v in fs):
                continue
            if not fs and ws_ and len(ws_ & main_words) / len(ws_) >= 0.6:
                continue
            # a line with no facts of its own whose words another Details line mostly says
            if not fs and ws_ and any(len(ws_ & _words(o)) / len(ws_) >= 0.6 for o, _, _ in out):
                continue
        if any(_norm(line) == _norm(o) for o, _, _ in out):
            continue
        if fs and any(_low(fs) <= _low(ofs) for _, ofs, _ in out):
            continue
        # a fuller line replaces one whose facts it holds
        out = [(o, ofs, ok) for o, ofs, ok in out if ok or not (ofs and _low(ofs) < _low(fs))]
        out.append((line, fs, is_kept))
    order = {d: i for i, d in enumerate(list(kept) + list(details))}
    return [o for o, _, _ in sorted(out, key=lambda x: order.get(x[0], 0))]


def compose(kind: str, reply: dict, old: dict, kept_lines=(), *, checks: bool = True) -> dict:
    """The new fields from a reply; a part the reply leaves null stays as it is, and so do the done when and
    its check when the old text states no done when (`checks`). Details lose what the text above says."""
    goal = _tidy(reply.get("goal") or "") or None
    prose = _tidy(reply.get("description") or "")
    outcomes = _bullets(reply.get("done_when") or reply.get("acceptance_criteria")) if checks else []
    check_line = _tidy(reply.get("check") or "") if checks else ""
    check_line = re.sub(r"(?i)^(?:one check at the end|check)\s*:\s*", "", check_line).strip()
    moved = []
    if kind == "task":
        # done when has a 300-character field: the last outcomes that do not fit move to Details.
        def dw(xs):
            return "\n".join([f"- {c}" for c in xs] + ([ws.CHECK_LABEL + check_line] if check_line else []))
        while len(dw(outcomes)) > DONE_WHEN_MAX and len(outcomes) > 1:
            moved.insert(0, outcomes.pop())
    done = "\n".join([f"- {c}" for c in outcomes] + ([ws.CHECK_LABEL + check_line] if check_line and outcomes else []))
    kept_done = old.get("done_when") if kind == "task" and not done else ""  # a done when left as it is
    main = "\n".join(x for x in (goal or old.get("goal") or "", prose, done, kept_done or "") if x)
    details = dedupe_details(_bullets(reply.get("details")) + [f"Also done when: {c}" for c in moved], main,
                             kept=list(kept_lines))
    block = ("Details:\n" + "\n".join(f"- {d}" for d in details)) if details else ""
    if kind == "epic":
        if not goal:
            return dict(old)
        parts = [goal, prose, ("Done when:\n" + done) if done else "", block]
        return {"goal": "\n\n".join(p for p in parts if p)}
    return {"goal": goal or old["goal"],
            "description": "\n\n".join(p for p in (prose, block) if p) if prose else old["description"],
            "done_when": done or old["done_when"]}


def _text(kind: str, fields: dict) -> str:
    if kind == "epic":
        return fields.get("goal") or ""
    parts = [fields.get("goal") or ""]
    if not _auto_description(fields.get("description")):
        parts.append(fields["description"])
    if not _auto_criteria(fields.get("done_when")):
        parts.append(fields["done_when"])
    return "\n".join(p for p in parts if p)


def details_of(kind: str, fields: dict) -> list[str]:
    text = fields.get("goal") if kind == "epic" else fields.get("description")
    block = ws.split_details(text or "")[1]
    return [ln for ln in block.split("\n") if ln.strip()]


_MARKUP = re.compile(r"(?im)^\s*(?:#{1,6}\s+|[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+|>\s*)|"
                     r"^\s*(?:details|done when|acceptance criteria)\s*:\s*$|^\s*(?:check|one check at the end)\s*:\s*")


def reading_length(text: str | None) -> int:
    """A card's length as a reader pays for it: no headings, list or quote marks, labels (`Details:`,
    `Done when:`, `Check:`), bold or backtick marks, and runs of spaces and line breaks count as one space."""
    t = _MARKUP.sub("", text or "")
    t = t.replace("**", "").replace("__", "").replace("`", "")
    return len(re.sub(r"\s+", " ", t).strip())


def length_cap(kind: str, old: dict, new: dict) -> int:
    """How long the new card may be (reading length): the old text's, plus each part the old text lacked."""
    cap = reading_length(_text(kind, old))
    if kind == "epic" and ws.goal_problems(ws.epic_goal(old.get("goal"))):
        cap += reading_length(ws.epic_goal(new.get("goal")))  # the old text had no short goal sentence
    if kind == "task":
        if not (old.get("goal") or "").strip():
            cap += reading_length(new.get("goal"))
        if _auto_description(old.get("description")):
            cap += reading_length(new.get("description"))
        if _auto_criteria(old.get("done_when")):
            cap += reading_length(new.get("done_when"))
    return cap


def repeated_lines(text: str) -> list[str]:
    """Lines of a card said twice (the same words, or a Details line whose facts another line holds)."""
    lines = [_LINE_START.sub("", ln).strip() for ln in (text or "").split("\n")]
    lines = [ln for ln in lines if ln and not re.match(r"(?i)^(details|done when):$", ln)]
    seen, out = set(), []
    for ln in lines:
        n = _norm(ln)
        if n in seen:
            out.append(ln)
        seen.add(n)
    return out


_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"


def repeated_facts(text: str) -> list[str]:
    """Links and codes, and numbers of 2 or more digits that are not years, said more than once in a card."""
    t = _plain(text)
    f = facts(t, labels=False)
    out = []
    for v in f["link"]:
        if t.count(v) > 1:
            out.append(v)
    for v in f["code"]:  # whole codes only: `work/tmp` inside `w52-tue/work/tmp` is part of another code
        if len(re.findall(rf"(?<![\w/.$-]){re.escape(v)}(?![\w/-])", t)) > 1:
            out.append(v)
    # A number is one fact with the word next to it (the pairs of facts(): "209 … bundles", "16 … rate"): the
    # same number next to another word is another fact. A date's day ("21 Nov", same day for two events) is not a
    # fact on its own; numbers of one digit and years are left out.
    pairs = _pairs(_masked(t))
    for v in f["number"]:
        if len(re.sub(r"\D", "", v)) < 2 or re.fullmatch(r"(19|20)\d\d", v):
            continue
        mine = [p.split(PAIR)[1].lower() for p in pairs if p.split(PAIR)[0] == v]
        mine = [w for w in mine if not re.fullmatch(_MONTH, w)]
        if any(mine.count(w) > 1 for w in set(mine)):
            out.append(v)
    return out


def style_hints(kind: str, new: dict) -> list[str]:
    """Asked for again, but no reason to hold a draft: long Details lines (an old sentence kept for a fact
    may be long)."""
    long = [x for x in details_of(kind, new) if len(x.split()) > DETAIL_WORDS + 5]
    return [f"Details lines over {DETAIL_WORDS} words: shorten them"] if long else []


def shape_problems(kind: str, old: dict, new: dict) -> list[str]:
    """Round 2 rules that hold a draft: Details capped, no fact twice, no longer than the old text."""
    out = []
    d = details_of(kind, new)
    if len(d) > DETAILS_MAX:
        out.append(f"Details has {len(d)} lines; at most {DETAILS_MAX}: merge lines and drop what the text above says")
    cut = [x for x in d if re.search(r"(?:[,;:]|\b(?:and|or|but|the|a|to|of))\s*$", x.strip())]
    if cut:
        out.append("Details lines cut off mid-sentence, finish or merge them: " + json.dumps(cut))
    rep = repeated_facts(_text(kind, new))
    if rep:
        out.append("Said more than once, say each once: " + json.dumps(rep))
    cap, n = length_cap(kind, old, new), reading_length(_text(kind, new))
    if n > cap:
        out.append(f"The card is {n} characters; the old text is {cap}. Make it at most {cap}: shorter "
                   "sentences, fewer Details lines, no repeats")
    return out


def limits(kind: str, fields: dict) -> list[str]:
    if kind == "epic":
        out = ["text over 2000 characters"] if len(fields.get("goal") or "") > EPIC_MAX else []
        if len(ws.epic_goal(fields.get("goal"))) > ws.EPIC_GOAL_CHARS:  # the goal sentence fits its board card
            out.append(f"goal over {ws.EPIC_GOAL_CHARS} characters")
        return out
    out = []
    for k, cap, name in (("goal", GOAL_MAX, "goal"), ("description", DESCRIPTION_MAX, "description"),
                         ("done_when", DONE_WHEN_MAX, "done when")):
        if len(fields.get(k) or "") > cap:
            out.append(f"{name} over {cap} characters")
    return out


def _source_line(kind: str, value: str, old: str) -> str | None:
    """The old sentence that holds a fact, without list or heading marks; a line that was cut off (`…`) only
    when no whole line holds it."""
    lines = [ln for ln in old.split("\n") if not _HEADING.match(ln)]  # heading text is not where facts live
    for line in [ln for ln in lines if not ln.rstrip().endswith(("…", "..."))] + lines:
        bare = re.sub(r"^\s*\d+[.)]\s+", "", line) if kind == "number" else line  # list numbering is no fact
        if present(kind, value, bare):
            line = _LINE_START.sub("", _plain(line)).strip().strip("|").strip()
            line = next((s for s in ws.sentences(line) if present(kind, value, s)), line)
            return _clause(kind, value, line) or None
    return None


_CLAUSE = re.compile(r";\s+|,\s+(?:and|but|so|while|which)\s+|,\s+(?=[a-z])")


def _clause(kind: str, value: str, sentence: str) -> str:
    """The shortest clause of an old sentence that holds a fact (3 words or more), so a kept line brings along
    as few other facts as it can; the whole sentence when it has one clause."""
    whole = sentence.strip()
    parts = [p.strip(" ,;") for p in _CLAUSE.split(whole.rstrip(".")) if p and p.strip(" ,;")]
    hold = [p for p in parts if present(kind, value, p) and len(p.split()) >= 3]
    return min(hold, key=len) if len(parts) > 1 and hold else whole


def _search_text(kind: str, fields: dict) -> str:
    """Where a dropped fact's old line is looked for: the description and done when before the goal."""
    if kind == "epic":
        return fields.get("goal") or ""
    parts = [fields.get("description"), fields.get("done_when"), fields.get("goal")]
    return "\n".join(p for p in parts if p and not _auto_description(p) and not _auto_criteria(p))


def kept_lines(missing: list[str], old: str) -> list[str]:
    of = facts(old)
    out = []
    for value in missing:
        kind = next(k for k in KINDS if value in of[k])
        line = _source_line(kind, value, old)
        if line and line not in out:
            out.append(line)
    return out


def _feedback(problems: list[str], added: list[str], missing: list[str] = ()) -> str:
    out = ["Your answer needs fixing. Return the whole JSON object again."]
    if missing:
        out.append("Missing from your answer, keep each exactly as in the old text and with its old meaning, "
                   "in a sentence or a Details line (\"16 … rate\" means the number 16 next to the word rate; "
                   "a title in quotes is kept whole): " + json.dumps(list(missing), ensure_ascii=False))
    if added:
        out.append("Not in the old text, remove: " + json.dumps(added))
    out += problems
    return "\n".join(out)


def propose(row: dict, ask, *, judge=None, retries: int = 3) -> dict:
    """One row's proposal: status `change` (new text), `same`, `fine` (already in the standard), `no_text`
    (nothing to work from), `kept` (no safe rewrite: the old text stays, `error`/`added` say why) or `check`
    (held for review, not proposed: the second read, `judge`, found statements the old text does not support,
    or the draft still has more than DETAILS_MAX Details lines, says a fact twice or is longer than the old
    text). `ask` and `judge` take chat messages and return (text, usage)."""
    kind, old = row["kind"], old_fields(row)
    out = {"kind": kind, "id": row.get("id"), "key": row["key"], "project_key": row.get("project_key"),
           "title": row.get("title") or row.get("summary"), "source_fed": bool(row.get("text_from_source")),
           "old": old, "new": dict(old), "status": None, "missing": [], "added": [], "kept_lines": [],
           "standard": standard_problems(kind, old), "unsure": None, "error": None, "shape": [],
           "unsupported": [], "dropped": [], "usage": {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0,
                                        "judge_prompt_tokens": 0, "judge_completion_tokens": 0}, "seconds": 0.0}
    if no_text(row):
        return {**out, "status": "no_text"}
    if fine(row):
        return {**out, "status": "fine"}
    old_text, allowed, checks = _text(kind, old), out["title"] or "", has_checks(row)
    messages = prompt(row)
    started = time.monotonic()
    reply = new = None
    unsupported: list[str] = []
    shape: list[str] = []

    def call(fn, msgs, prefix=""):
        text, usage = fn(msgs)
        out["usage"]["calls"] += 1
        for k in ("prompt_tokens", "completion_tokens"):
            out["usage"][prefix + k] += int(usage.get(k) or 0)
        if usage.get("cost_usd"):  # a drafter that reports its own cost (the Claude CLI, at list price)
            out["usage"][prefix + "cost_usd"] = out["usage"].get(prefix + "cost_usd", 0) + usage["cost_usd"]
        return text

    first = messages
    for attempt in range(retries + 1):
        try:
            text = call(ask, messages)
        except (RuntimeError, OSError) as e:
            out["seconds"] = round(time.monotonic() - started, 2)
            return {**out, "status": "kept", "error": f"model call failed: {e}"}
        reply, error = parse(text)
        unsupported, shape, hints, dropped = [], [], [], []
        if error:
            problems, res = [error], {"missing": [], "added": []}
        else:
            new = compose(kind, reply, old, checks=checks)
            res = check(old_text, _text(kind, new), allowed)
            problems = limits(kind, new) + standard_problems(kind, new)
            problems = [x for x in problems if x != "check: missing"]  # an empty check is allowed: it is flagged
            shape = shape_problems(kind, old, new)
            hints = style_hints(kind, new)
            if judge is not None and not problems and not res["added"]:
                try:
                    verdict, _ = parse(call(judge, judge_messages(old_text, _text(kind, new), allowed), "judge_"))
                except (RuntimeError, OSError) as e:
                    verdict = {"unsupported": [f"the second read failed: {e}"]}
                verdict = verdict or {"unsupported": ["the second read is not JSON"]}
                unsupported = [str(u) for u in verdict.get("unsupported") or []]
                dropped = [str(d) for d in verdict.get("dropped") or []]
        # a drop is asked about once (the first retry), then only shown: it is not a reason to hold the draft
        asked_drop = bool(dropped) and attempt == 0
        if (not problems and not res["added"] and not res["missing"] and not unsupported and not shape and not hints
                and not asked_drop):
            break
        if attempt < retries and not (text or "").strip():
            messages = first  # an empty reply (out of tokens) is no answer to correct: ask again from the start
            continue
        if attempt < retries:
            fix = problems + shape + hints + [f"The old text does not support this, fix or drop it: {u}" for u in unsupported]
            fix += [f"Left out of the old text, say it briefly if it matters: {d}" for d in (dropped if attempt == 0 else [])]
            messages = [*messages, {"role": "assistant", "content": text},
                        {"role": "user", "content": _feedback(fix, res["added"], res["missing"])}]
    out["seconds"] = round(time.monotonic() - started, 2)
    if reply is None:
        return {**out, "status": "kept", "error": f"{error} (reply starts: {(text or '')[:120]!r})"}
    out["unsure"] = reply.get("unsure") if isinstance(reply.get("unsure"), str) else None
    out["dropped"] = dropped
    if res["added"]:
        return {**out, "status": "kept", "added": res["added"], "draft": new,
                "error": "the rewrite adds facts the text lacks"}
    if res["missing"]:
        out["kept_lines"] = kept_lines(res["missing"], _search_text(kind, old))
        new = compose(kind, reply, old, out["kept_lines"], checks=checks)
        res = check(old_text, _text(kind, new), allowed)
        shape = shape_problems(kind, old, new)
    hard = limits(kind, new)
    if hard or res["missing"]:
        return {**out, "status": "kept", "missing": res["missing"], "kept_lines": [], "draft": new,
                "error": "; ".join(hard) or "facts still missing"}
    if unsupported:
        return {**out, "status": "check", "unsupported": unsupported, "draft": new, "shape": shape,
                "error": "a second read found statements the old text does not support"}
    if shape:
        return {**out, "status": "check", "shape": shape, "draft": new,
                "error": "the draft is still too long or repeats itself"}
    return {**out, "new": new, "status": "change" if new != old else "same",
            "standard": standard_problems(kind, new)}


# --- reading rows ---

async def rows_by_key(repo, keys: list[str]) -> list[dict]:
    """The epics, then the tasks, with these keys (one select per table)."""
    marks = ", ".join("?" * len(keys))
    epics = await repo.query(
        "select e.id, e.key, e.title, e.goal, p.key as project_key from epics e join projects p on p.id = e.project_id "
        f"where e.key in ({marks}) order by e.id", tuple(keys))
    tasks = await repo.query(
        "select t.id, t.key, t.summary as title, t.goal, t.description, t.done_when, t.text_from_source, "
        f"p.key as project_key from tasks t join projects p on p.id = t.project_id where t.key in ({marks}) "
        "order by t.id", tuple(keys))
    return [{**e, "kind": "epic"} for e in epics] + [{**t, "kind": "task"} for t in tasks]


async def open_rows(repo, *, now: int) -> list[dict]:
    """Open work as Inbox › Format reads it: open epics, and open tasks that are not decisions and not in a
    canceled epic."""
    from loopboard import reads
    epics = await reads._epics(repo)
    canceled = {e["id"] for e in epics if e["manual_column"] == "canceled"}
    out = []
    for row in reads._epic_rows(epics, await reads.load_tasks(repo, with_epic=True, with_parked=False)):
        d, e = reads._derive(row, now), row["epic"]
        if not (d.hidden or d.board_column in ("done", "canceled") or e["manual_column"] == "canceled"):
            out.append({"kind": "epic", **{k: e.get(k) for k in ("id", "key", "title", "goal", "project_key")}})
    for row in await reads.load_tasks(repo, open_only=True, with_parked=False):
        t = row["task"]
        if t["epic_id"] in canceled or t.get("reply_code") or row["derived"].status in ("done", "canceled"):
            continue
        out.append({"kind": "task", "title": t["summary"], **{k: t.get(k) for k in (
            "id", "key", "goal", "description", "done_when", "text_from_source", "project_key")}})
    return out


async def plan(repo, *, keys=None, rows=None, ask, judge=None, workers: int = 1) -> dict:
    """Proposals for the rows (or the rows with these keys). Writes nothing."""
    if rows is None:
        rows = await rows_by_key(repo, keys)
    if workers > 1:
        with ThreadPoolExecutor(workers) as pool:
            proposals = list(pool.map(lambda r: propose(r, ask, judge=judge), rows))
    else:
        proposals = [propose(r, ask, judge=judge) for r in rows]
    return {"proposals": proposals}


def usage_of(p: dict) -> dict:
    called = [x for x in p["proposals"] if x["usage"]["calls"]]
    keys = ("prompt_tokens", "completion_tokens", "judge_prompt_tokens", "judge_completion_tokens", "cost_usd")
    return {"rows": len(called), "calls": sum(x["usage"]["calls"] for x in called),
            **{k: sum(x["usage"].get(k, 0) for x in called) for k in keys},
            "seconds": round(sum(x["seconds"] for x in called), 2)}


def counts(rows: list[dict], *, usage: dict | None, price: tuple[float, float], workers: int = 1,
           judge_price: tuple[float, float] = (0, 0)) -> dict:
    """Per kind: open rows, already in the standard, no text, would change (and of those, source-fed and
    board-owned); then the model calls, cost (US$) and minutes of a full run, from a dry run's usage."""
    out = {}
    for kind in ("task", "epic"):
        mine = [r for r in rows if r["kind"] == kind]
        empty = [r for r in mine if no_text(r)]
        ok = [r for r in mine if r not in empty and fine(r)]
        change = [r for r in mine if r not in empty and r not in ok]
        fed = sum(1 for r in change if kind == "task" and r.get("text_from_source"))
        # epics have no source: every epic rewrite is board-owned
        out[kind] = {"open": len(mine), "fine": len(ok), "no_text": len(empty), "would_change": len(change),
                     "source_fed": fed, "board_owned": len(change) - fed}
    n = out["task"]["would_change"] + out["epic"]["would_change"]
    out["rows_for_model"] = n
    if usage and usage.get("rows"):
        per_in, per_out = usage["prompt_tokens"] / usage["rows"], usage["completion_tokens"] / usage["rows"]
        out["model_calls"] = round(n * usage.get("calls", usage["rows"]) / usage["rows"])
        j_in = usage.get("judge_prompt_tokens", 0) / usage["rows"]
        j_out = usage.get("judge_completion_tokens", 0) / usage["rows"]
        drafter = (usage.get("cost_usd") or 0) / usage["rows"] if usage.get("cost_usd") else (
            (per_in * price[0] + per_out * price[1]) / 1e6)  # a reported cost wins over the price table
        out["cost_usd"] = round(n * (drafter + (j_in * judge_price[0] + j_out * judge_price[1]) / 1e6), 6)
        out["cost_usd_per_row"] = round(out["cost_usd"] / n, 6) if n else 0
        out["minutes"] = n * (usage["seconds"] / usage["rows"]) / max(workers, 1) / 60
    return out


# --- apply and undo ---

def _stmts(ch: dict, *, frm: dict, to: dict, now: int, note: str) -> list:
    table, kind = ("epics", "epic") if ch["kind"] == "epic" else ("tasks", "task")
    fields = list(frm)
    guard = " and ".join(f"{k} is ?" for k in fields)
    payload = {k: {"from": frm[k], "to": to[k]} for k in fields if frm[k] != to[k]} | {"via_script": note}
    sets = ", ".join(f"{k} = ?" for k in fields)
    return [
        (f"insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
         f"select ?, ?, 'api', '{kind}', id, '{kind}.updated', ? from {table} where id = ? and {guard}",
         (now, ACTOR, json.dumps(payload), ch["id"], *(frm[k] for k in fields))),
        (f"update {table} set {sets}, updated_at = ? where id = ? and {guard}",
         (*(to[k] for k in fields), now, ch["id"], *(frm[k] for k in fields))),
    ]


async def _write(repo, changes: list[dict], *, forward: bool, now: int, note: str) -> list[bool]:
    done = []
    for i in range(0, len(changes), CHUNK):
        part, stmts = changes[i:i + CHUNK], []
        for ch in part:
            frm, to = (ch["old"], ch["new"]) if forward else (ch["new"], ch["old"])
            stmts += _stmts(ch, frm=frm, to=to, now=now, note=note)
        res = await repo.batch(stmts)
        done += [bool(n) for n in res[1::2]]
    return done


async def apply(repo, p: dict, *, out, now: int) -> dict:
    """Write the plan's `change` proposals, guarded on the text the plan read. A task that follows its source
    stops following it (`text_from_source` 1 -> 0, as a person's edit does), so the next sync keeps the rewrite.
    The undo file goes to `out` before any write, and is rewritten after with what was applied."""
    todo = []
    for x in p["proposals"]:
        if x["status"] != "change":
            continue
        if x["kind"] == "task" and x["source_fed"]:
            x = {**x, "old": {**x["old"], "text_from_source": 1}, "new": {**x["new"], "text_from_source": 0}}
        todo.append(x)
    undo_path = Path(out) / f"rewrite-undo-{now}.json"
    undo_path.write_text(json.dumps({"changes": todo}, indent=1))  # before any write
    applied = await _write(repo, todo, forward=True, now=now, note="rewrite_text")
    undo_path.write_text(json.dumps({"changes": [c for c, ok in zip(todo, applied) if ok]}, indent=1))
    return {"changed": sum(applied), "skipped_edited": len(todo) - sum(applied),
            "stopped_following_source": sum(1 for c, ok in zip(todo, applied) if ok and "text_from_source" in c["new"]),
            "undo_file": str(undo_path)}


async def undo(repo, saved: dict, *, now: int) -> dict:
    """Put back the old text of each applied change (and a source-fed task's following of its source), guarded
    on the row still holding the rewrite."""
    done = await _write(repo, saved["changes"], forward=False, now=now, note="rewrite_text undo")
    return {"restored": sum(done), "skipped": len(done) - sum(done)}


# --- the side-by-side file ---

_STATUS = {"change": "Proposed rewrite", "same": "The rewrite is the same text", "fine": "Already in the standard: unchanged",
           "no_text": "No text of its own: unchanged", "kept": "No safe rewrite: the old text stays",
           "check": "Held for review"}
_LABELS = {"goal": "Goal", "description": "Description", "done_when": "Done when and one check at the end"}


def _quote(text) -> str:
    t = (text or "").strip()
    if not t:
        return "> (empty)"
    return "\n".join(f"> {line}" if line.strip() else ">" for line in t.split("\n"))


def side_by_side(p: dict, *, title: str = "Rewrite dry run") -> str:
    props = p["proposals"]
    out = [f"# {title}", "", f"{len(props)} items. Each part shows the old text, then the proposed text. "
           "Nothing has been written to the board.", ""]
    for x in props:
        out += [f"## {x['key']} · {x['kind']} · {x['project_key']}", "", f"**{x['title']}**", "",
                f"{_STATUS[x['status']]}" + (" · follows its source today; apply stops that, so a sync keeps the rewrite"
                                          if x["source_fed"] and x["status"] == "change" else "")]
        if x.get("error"):
            out.append(f"Why: {x['error']}" + (f" ({', '.join(x['added'])})" if x.get("added") else ""))
        out.append("")
        fields = ("goal",) if x["kind"] == "epic" else TASK_FIELDS
        for k in fields:
            name = "Text (the epic's one field)" if x["kind"] == "epic" else _LABELS[k]
            out += [f"**{name}**", ""]
            if x["new"].get(k) == x["old"].get(k):
                out += ["Unchanged:", "", _quote(x["old"].get(k)), ""]
            else:
                out += ["Before:", "", _quote(x["old"].get(k)), "", "After:", "", _quote(x["new"].get(k)), ""]
        if x.get("unsupported"):
            out += ["Not supported by the old text:", ""] + [f"- {u}" for u in x["unsupported"]] + [""]
        if x.get("dropped"):
            out += ["Left out (check it does not matter):", ""] + [f"- {u}" for u in x["dropped"]] + [""]
        if x.get("shape"):
            out += ["Still to fix:", ""] + [f"- {u}" for u in x["shape"]] + [""]
        if x.get("draft"):
            out += ["Rejected draft (not proposed, shown for review):", ""]
            for k in fields:
                out += [_quote(x["draft"].get(k)), ""]
        if x["status"] == "change":
            n = sum(len(v) for v in facts(_text(x["kind"], x["old"])).values())
            a, b = reading_length(_text(x["kind"], x["old"])), reading_length(_text(x["kind"], x["new"]))
            out.append(f"Length: {a} → {b} characters to read. Facts check: {n} links, codes, numbers and names in the old "
                       "text; all are in the new text."
                       + (f" {len(x['kept_lines'])} old sentences kept under Details." if x["kept_lines"] else ""))
            if x["standard"]:
                out.append("Still off the standard: " + "; ".join(x["standard"]) + ".")
        if x.get("unsure"):
            out.append(f"Model's note: {x['unsure']}")
        out += ["", "---", ""]
    return "\n".join(out)


# --- command line ---

def _client(args, *, model: str | None = None, max_tokens: int = 12000, **extra):
    if (model or args.model).startswith("claude-cli:"):
        return drafter_client(model or args.model, base_url=None, api_key=None)
    env = os.environ
    base = args.base_url or (f"https://api.cloudflare.com/client/v4/accounts/{env.get('CLOUDFLARE_ACCOUNT_ID', '')}"
                             "/ai/v1")
    key = env.get("REWRITE_API_KEY") or env.get("CLOUDFLARE_API_TOKEN")
    if not key:
        raise SystemExit("set REWRITE_API_KEY (or CLOUDFLARE_API_TOKEN for Workers AI)")
    return ModelClient(base, key, model or args.model, max_tokens=max_tokens, extra=extra)


def drafter_extra(args) -> dict:
    """More request body fields for the drafter (`--drafter-options` JSON), such as a switch for its thinking."""
    return json.loads(args.drafter_options) if getattr(args, "drafter_options", None) else {}


def drafter_price(args) -> tuple[float, float]:
    """The drafter's price for the full-pass estimate: --price-in/--price-out, else the --drafter's, else --model's."""
    if args.price_in is not None:
        return args.price_in, args.price_out
    return PRICES.get(getattr(args, "drafter", None) or args.model, (0, 0))


def judge_extra(args) -> dict:
    """More request body fields for the second read (`--judge-options` JSON), such as a switch for its thinking."""
    return json.loads(args.judge_options) if getattr(args, "judge_options", None) else {}


async def run(args) -> int:
    repo = SqliteRepo(args.sqlite) if args.sqlite else RestRepo()
    now = int(time.time())
    if args.undo:
        print(json.dumps(await undo(repo, json.loads(Path(args.undo).read_text()), now=now)))
        return 0
    if args.apply:
        p = json.loads(Path(args.apply).read_text())
        print(json.dumps(await apply(repo, p, out=args.out or ".", now=now)))
        return 0
    rows = await open_rows(repo, now=now) if args.all_open else await rows_by_key(repo, args.keys.split(","))
    if args.counts:
        usage = usage_of(json.loads(Path(args.usage_from).read_text())) if args.usage_from else None
        price = drafter_price(args)
        print(json.dumps(counts(rows, usage=usage, price=price, workers=args.workers,
                                judge_price=PRICES.get(args.judge_model, (0, 0))), indent=1))
        return 0
    judge = None if args.no_judge else _client(args, model=args.judge_model, max_tokens=JUDGE_MAX_TOKENS,
                                               **judge_extra(args))
    p = await plan(repo, rows=rows, ask=_client(args, **drafter_extra(args)), judge=judge, workers=args.workers)
    p = {"created_at": now, "model": args.model, "judge_model": None if args.no_judge else args.judge_model, **p,
         "usage": usage_of(p)}
    out = Path(args.out or ".")
    (out / f"rewrite-plan-{now}.json").write_text(json.dumps(p, indent=1, ensure_ascii=False))
    (out / f"rewrite-side-by-side-{now}.md").write_text(side_by_side(p))
    by = {}
    for x in p["proposals"]:
        by[x["status"]] = by.get(x["status"], 0) + 1
    print(json.dumps({"statuses": by, "usage": p["usage"], "plan": str(out / f"rewrite-plan-{now}.json")}))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--sqlite", metavar="DB")
    where.add_argument("--d1", action="store_true")
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--keys", metavar="K1,K2", help="the epics and tasks to rewrite")
    what.add_argument("--all-open", action="store_true", help="every open epic and task")
    act = ap.add_mutually_exclusive_group()
    act.add_argument("--counts", action="store_true", help="counts and a cost estimate only; no model call")
    act.add_argument("--apply", metavar="PLAN.json", help="write a reviewed dry run's proposals")
    act.add_argument("--undo", metavar="UNDO.json")
    ap.add_argument("--out", metavar="DIR", help="where the plan, the side-by-side file and the undo file go")
    ap.add_argument("--drafter", "--model", dest="model", default=DEFAULT_MODEL,
                    help="the drafting model: a model id on the endpoint, or claude-cli:MODEL for the Claude Code CLI")
    ap.add_argument("--drafter-options", metavar="JSON", help="more request body fields for the drafter, e.g. "
                    "'{\"chat_template_kwargs\": {\"enable_thinking\": false}}'; a field set to null is left out")
    ap.add_argument("--examples", metavar="FILE.json", help="worked examples for the prompt (default: the demo file)")
    ap.add_argument("--base-url", help="OpenAI-compatible endpoint (default: Workers AI)")
    ap.add_argument("--workers", type=int, default=1, help="rows at a time")
    ap.add_argument("--no-judge", action="store_true", help="skip the second read for unsupported statements")
    ap.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL, help="the model for the second read")
    ap.add_argument("--judge-options", metavar="JSON", help="more request body fields for the second read, as "
                    "--drafter-options")
    ap.add_argument("--usage-from", metavar="PLAN.json", help="--counts: estimate from this dry run's usage")
    ap.add_argument("--price-in", type=float, help="US$ per million input tokens (default: the model's catalog price)")
    ap.add_argument("--price-out", type=float, help="US$ per million output tokens")
    args = ap.parse_args(argv)
    if not (args.apply or args.undo or args.keys or args.all_open):
        ap.error("give --keys or --all-open (or --apply / --undo)")
    if args.apply and args.d1 and not args.out:
        ap.error("--apply on live D1 needs --out DIR for the undo file")
    if (args.price_in is None) != (args.price_out is None):
        ap.error("give both --price-in and --price-out")
    if not args.no_judge and args.model == args.judge_model:
        ap.error("the second read needs another model than the drafter: set --judge-model")
    if args.examples:
        global EXAMPLES
        EXAMPLES = load_examples(args.examples)
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
