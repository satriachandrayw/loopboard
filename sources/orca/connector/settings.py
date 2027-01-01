"""The settings file. It is the one the old script has, so both can read it while the source moves; what only the old one knows
(`bot`, `id_prefix`, `cache` and its `send_*` switches) is not read here."""
import re
import tomllib
from pathlib import Path

from cli import SAY

_PROJECT, _REPO, _PREFIX = re.compile(r"[A-Z][A-Z0-9]{1,9}"), re.compile(r"[\w.-]+/[\w.-]+"), re.compile(r"[a-z0-9][a-z0-9._-]{0,31}")
_STRIP = re.compile(r"[\s_-]+")


class WrongSettings(Exception):
    pass


def _load(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise WrongSettings(f"{path.name} cannot be read: {type(e).__name__}") from None


def _need(ok, why: str) -> None:
    if not ok:
        raise WrongSettings(why)


def read(path: Path) -> dict:
    cfg, home = _load(path), path.resolve().parent
    mine = cfg.get("orca", {})

    def at(v) -> Path:
        p = Path(v).expanduser()
        return p if p.is_absolute() else home / p
    human = cfg.get("general", {}).get("human")
    _need(isinstance(human, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,64}", human), "[general] human must be the owner's name on the board")
    program, closed_days = mine.get("cli", "orca"), mine.get("closed_days", 30)
    _need(isinstance(program, str) and program, "[orca] cli must be a path")
    _need(isinstance(closed_days, int) and not isinstance(closed_days, bool) and closed_days > 0, "[orca] closed_days must be a number of days")
    base = _load(at(mine["repos_from"])) if mine.get("repos_from") else cfg
    repos = {**base.get("github", {}).get("repos", {}), **mine.get("repos", {})}
    _need(all(_REPO.fullmatch(k) and isinstance(v, str) and _PROJECT.fullmatch(v) for k, v in repos.items()), "the repos must map owner/repo to project keys")
    aliases = mine.get("repo_aliases", {})
    _need(all(isinstance(v, str) and _REPO.fullmatch(k) and _REPO.fullmatch(v) for k, v in aliases.items()), "[orca.repo_aliases] must map owner/repo to owner/repo")
    prefixes = mine.get("prefixes", {})
    _need(all(isinstance(v, str) and _PREFIX.fullmatch(v) for v in prefixes.values()), "[orca.prefixes] must map a bot's folder to the name in its items' ids")
    say = mine.get("say", list(SAY))
    _need(isinstance(say, list) and all(isinstance(a, str) for a in say) and all(any("{" + k + "}" in a for a in say) for k in ("number", "file", "request")),
          "[orca] say must be a list with {number}, {file} and {request}")
    rules = _rules(cfg, home) or (_rules(base, at(mine["repos_from"]).parent) if base is not cfg else [])
    return {"cli": str(Path(program).expanduser()) if program.startswith("~") else program, "say": say, "human": human, "closed_days": closed_days, "repos": repos,
            "aliases": aliases, "rules": rules, "board": cfg.get("loopboard", {}).get("url"), "prefixes": prefixes,
            "bots": at(mine.get("bots_dir", "~/.orca/bots")), "memory": at(mine.get("memory", "orca-memory.json"))}


# --- which project, when one repo holds two ---

def _rules(cfg: dict, home: Path) -> list[dict]:
    """The file's `[[routing]]` rules, then those of `[general] routing_file`."""
    found = list(cfg.get("routing", []))
    if name := cfg.get("general", {}).get("routing_file"):
        p = Path(name).expanduser()
        found += _load(p if p.is_absolute() else home / p).get("routing", [])
    for r in found:
        _need(isinstance(r, dict) and set(r) == {"from", "to", "words"} and all(isinstance(r[k], str) and _PROJECT.fullmatch(r[k]) for k in ("from", "to"))
              and isinstance(r["words"], list) and r["words"] and all(isinstance(w, str) and normal(w) for w in r["words"]),
              "[[routing]] takes from, to and a list of words")
    return [{"from": r["from"], "to": r["to"], "words": [normal(w) for w in r["words"]],
             "key": re.compile(rf"(?<![A-Za-z0-9_-]){r['to']}-E?\d{{1,6}}(?![A-Za-z0-9_-])")} for r in found]


def normal(text: str) -> str:
    return _STRIP.sub("", text).lower()


def route(project: str | None, rules: list[dict], texts) -> str | None:
    """Another project for an item whose text names a key or one of the words of a rule. The first rule that fits wins."""
    texts = [t for t in texts if isinstance(t, str) and t]
    flat = [normal(t) for t in texts]
    for r in rules:
        if r["from"] == project and (any(r["key"].search(t) for t in texts) or any(w in t for w in r["words"] for t in flat)):
            return r["to"]
    return project
