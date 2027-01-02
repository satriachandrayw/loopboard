"""The switches of a repo: which features are off, in a test, stopped or left over (docs/connectors.md, "The list of switches").

With `[github] switches = true` each repo in `[github.switch_lists]` sends one report, from two files: the settings on the live
branch (JSON with comments, only its top-level `vars`) and the list of switches, a JSON file agents write. A switch counts when
its entry is in the list on the live branch; its words and dates come from the development branch where there is one.

What leaves this machine: for each listed switch its entry and whether it is on, and how many other settings are on. Never the
value of a setting, and never the name of one the list does not call a switch. At most 3 GitHub calls per repo.

A report is `{repo, project, state, switches, broken, others_on, problem}`; `state` is `read`, `none` (the live branch has no
list yet) or `failed`. Nothing here ends a run: what can't be read is in `problem`, one plain line, and the board keeps what it had."""
from __future__ import annotations

import base64
import json
import re
import urllib.parse
from datetime import date, datetime

from .contract import ConfigError, SourceError
from .github import API, GitHubHTTPError, GitHubUnreachable

VERSION = 1
KINDS = ("feature", "test", "pause")
OFF = ("", "off", "0", "false")
SWITCHES_MAX = 300
NAME_MAX, TEXT_MAX, PROBLEM_MAX = 120, 500, 300
KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,99}")
TASK = re.compile(r"[A-Z][A-Z0-9]{1,9}-[0-9]{1,9}")
_TEXTS = {"name": ("name", NAME_MAX), "what": ("explanation", TEXT_MAX), "waits_for": ("reason for waiting", TEXT_MAX),
          "next_is": ("next step", TEXT_MAX), "cleanup": ("decision", TEXT_MAX), "careful": ("warning", TEXT_MAX)}
_DATES = {"since": "date it was built or stopped", "starts": "start date", "next": "next date", "ended": "end date"}
_COMMENT = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', re.S)
_COMMA = re.compile(r'"(?:\\.|[^"\\])*"|(?<=[^\s{\[,:])\s*,(?=\s*[}\]])')  # only after a value: `{,}` is an error, not an empty list


class Unreadable(Exception):
    """Why a file or an entry can't be used, in words for the page. It never quotes what the file says."""


def lists(section: dict, *, repos: dict, live: dict, development: dict) -> dict[str, dict]:
    """`[github.switch_lists]`, checked: repo -> {project, settings, list, live, dev}."""
    found = section.get("switch_lists", {})
    if not isinstance(found, dict):
        raise ConfigError("[github.switch_lists] must be a table")
    out = {}
    for repo, paths in found.items():
        if not isinstance(paths, dict) or set(paths) != {"settings", "list"} or not all(isinstance(p, str) and p.strip("/ ") for p in paths.values()):
            raise ConfigError(f'[github.switch_lists] "{repo}" must be {{ settings = "<path>", list = "<path>" }}')
        if repo not in repos:
            raise ConfigError(f'[github.switch_lists] "{repo}" is not in [github.repos]')
        if not live.get(repo):
            raise ConfigError(f'[github.switch_lists] "{repo}" has no [github.live_branches]')
        dev = development.get(repo, ["development"])
        out[repo] = {"project": repos[repo], **paths, "live": live[repo][0], "dev": dev[0] if dev and dev[0] != live[repo][0] else None}
    return out


def parse(text: str, what: str):
    """JSON that may hold comments and a comma after the last entry. Line numbers stay those of the file."""
    blank = lambda m: m[0] if m[0][0] == '"' else re.sub(r"[^\n]", " ", m[0])  # noqa: E731
    try:
        got = json.loads(_COMMA.sub(blank, _COMMENT.sub(blank, text)))
    except json.JSONDecodeError as e:
        raise Unreadable(f"{what} has a writing error at line {e.lineno}") from None
    except RecursionError:
        raise Unreadable(f"{what} has a writing error") from None
    if not isinstance(got, dict):
        raise Unreadable(f"{what} does not have the right form")
    return got


def _file(fetch_json, repo: str, path: str, branch: str, what: str) -> dict | None:
    """One file of a branch, or None when the branch does not have it (or there is no such branch)."""
    q = urllib.parse.quote
    try:
        got = fetch_json(f"{API}/repos/{repo}/contents/{q(path.strip('/ '), safe='/')}?ref={q(branch, safe='')}")
    except GitHubHTTPError as e:
        if e.status == 404:
            return None
        raise
    if not isinstance(got, dict) or got.get("encoding") != "base64" or not isinstance(got.get("content"), str):
        raise Unreadable(f"{what} is not a file GitHub can give whole")
    try:
        text = base64.b64decode(got["content"]).decode("utf-8-sig")
    except ValueError:
        raise Unreadable(f"{what} is not text") from None
    return parse(text, what)


def _entries(listed: dict) -> dict:
    if listed.get("version") != VERSION:
        raise Unreadable(f"The list does not say it is version {VERSION}, the one Loopboard reads")
    if not isinstance(listed.get("switches"), dict):
        raise Unreadable("The list has no switches part")
    if len(listed["switches"]) > SWITCHES_MAX:
        raise Unreadable(f"The list has more than {SWITCHES_MAX} switches")
    return listed["switches"]


def _plain(value) -> str:
    return value if isinstance(value, str) else json.dumps(value)


def is_on(value, on_values: list[str] | None = None) -> bool:
    """`value` is None for a setting that is not there. With `on_values` only those values are on."""
    if on_values is not None:
        return value is not None and _plain(value) in on_values
    return value is not None and _plain(value) not in OFF


def _date(v) -> str | None:
    """A date as the list may write it: a day, or a moment with its zone. None for anything else."""
    if not isinstance(v, str):
        return None
    try:
        if re.fullmatch(r"\d{4}-\d\d-\d\d", v):
            return date.fromisoformat(v).isoformat()
        at = datetime.fromisoformat(v)
        at.timestamp()
    except (ValueError, OverflowError):
        return None
    return at.isoformat() if at.tzinfo else None


def _on_values(entry) -> list[str] | None:
    v = entry.get("on_values") if isinstance(entry, dict) else None
    if v is not None and (not isinstance(v, list) or not v or not all(isinstance(x, str) for x in v)):
        raise Unreadable("the settings that count as on are not a list of texts")
    return v


def _entry(e, on: bool) -> dict:
    """An entry as it is sent, or Unreadable with the reason. What nobody knows is left out; an unknown field is ignored."""
    if not isinstance(e, dict):
        raise Unreadable("it does not have the right form")
    out: dict = {}
    for field, (word, most) in _TEXTS.items():
        v = e.get(field)
        if v is None and field not in ("name", "what"):
            continue
        if not isinstance(v, str) or not v.strip():
            raise Unreadable(f"its {word} is missing" if v is None else f"its {word} is empty or not a text")
        v = " ".join(v.split())
        out[field] = v if len(v) <= most else v[:most - 1].rstrip() + "…"
    if e.get("kind") not in KINDS:
        raise Unreadable("its kind is not feature, test or pause")
    out["kind"] = e["kind"]
    for field, word in _DATES.items():
        if e.get(field) is not None:
            if (d := _date(e[field])) is None:
                raise Unreadable(f"its {word} is not a date")
            out[field] = d
    if e.get("task") is not None:
        if not isinstance(e["task"], str) or not TASK.fullmatch(e["task"]):
            raise Unreadable("its task is not a task key")
        out["task"] = e["task"]
    if e.get("on_hold") is not None:
        if not isinstance(e["on_hold"], bool):
            raise Unreadable("on hold must be true or false")
        out["on_hold"] = e["on_hold"]
    if e.get("pull") is not None:
        if not isinstance(e["pull"], int) or isinstance(e["pull"], bool) or not 0 < e["pull"] < 10**9:
            raise Unreadable("its pull request is not a number")
        out["pull"] = e["pull"]
    if e.get("test") is not None:
        out["test"] = _test(e["test"])
    elif e["kind"] == "test" and on and "cleanup" not in out:
        raise Unreadable("the test runs, but who gets it is not written down")
    return out


def _test(t) -> dict:
    share = t.get("share") if isinstance(t, dict) else None
    if not isinstance(share, (int, float)) or isinstance(share, bool) or not 0 <= share <= 100:
        raise Unreadable("the share of its test is not a number from 0 to 100")
    if not isinstance(t.get("of"), str) or not t["of"].strip():
        raise Unreadable("it does not say who its test is for")
    out = {"share": share, "of": " ".join(t["of"].split())[:NAME_MAX]}
    for field, word in (("start", "start"), ("result", "result")):
        if t.get(field) is not None:
            if (d := _date(t[field])) is None:
                raise Unreadable(f"the {word} of its test is not a date")
            out[field] = d
    return out


def _named(key: str, entries: list) -> str:
    """How the page may call an entry that can't be read: by its plain name, never by its setting."""
    name = next((e["name"] for e in entries if isinstance(e, dict) and isinstance(e.get("name"), str) and e["name"].strip()), None)
    return f"“{' '.join(name.split())[:NAME_MAX]}”" if name and name.strip() != key else "One switch"


def _read(fetch_json, repo: str, at: dict) -> dict:
    listed = _file(fetch_json, repo, at["list"], at["live"], "The list")
    if listed is None:
        return {"state": "none"}
    live = _entries(listed)
    newer = _file(fetch_json, repo, at["list"], at["dev"], "The list") if at["dev"] else None
    words = live if newer is None else _entries(newer)
    settings = _file(fetch_json, repo, at["settings"], at["live"], "The settings file")
    if settings is None:
        raise Unreadable("The settings file is not where it should be")
    values = settings.get("vars")
    if not isinstance(values, dict):
        raise Unreadable("The settings file has no settings part")

    out: dict = {"state": "read", "switches": [], "broken": []}
    bad = []
    for key in live:
        if not KEY.fullmatch(key):
            bad.append("One switch: its setting does not have a name that can be used")
            continue
        entry, on = words.get(key, live[key]), None  # gone on development: it still is live code, in the words it had
        try:
            on = is_on(values.get(key), _on_values(entry))
            out["switches"].append({"key": key, "on": on, **_entry(entry, on)})
        except Unreadable as e:
            out["broken"].append({"key": key, "on": on})
            bad.append(f"{_named(key, [entry, live[key]])}: {e}")
    plain = listed.get("not_features"), (newer or {}).get("not_features")
    known = {*live, *words, *(x for names in plain if isinstance(names, list) for x in names if isinstance(x, str))}
    out["others_on"] = sum(is_on(v) for k, v in values.items() if k not in known)
    if bad:
        out["problem"] = bad[0] + (f", and {len(bad) - 1} more" if len(bad) > 1 else "")
    return out


def collect(fetch_json, wanted: dict[str, dict]) -> list[dict]:
    """One report per repo, in the order of the config. A repo that can't be read says why; the others go on."""
    out, down = [], None
    for repo, at in wanted.items():
        try:
            if down:
                raise Unreadable(down)
            got = _read(fetch_json, repo, at)
        except Unreadable as e:
            got = {"state": "failed", "problem": str(e)}
        except GitHubHTTPError as e:
            got = {"state": "failed", "problem": f"GitHub refused to give the files (HTTP {e.status})"}
        except SourceError as e:
            got = {"state": "failed", "problem": "GitHub did not answer"}
            if isinstance(e, GitHubUnreachable):
                down = got["problem"]  # asking again for each repo would hold the run up
        except Exception:  # noqa: BLE001 - whatever a file holds, it never ends the run
            got = {"state": "failed", "problem": "The list does not have the right form"}
        if got.get("problem"):
            got["problem"] = got["problem"][:PROBLEM_MAX]
        out.append({"repo": repo, "project": at["project"], **got})
    return out
