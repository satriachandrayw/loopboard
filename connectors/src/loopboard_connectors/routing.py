"""Project routing rules: one repo, tenant or ask project can hold two products.

A rule sends an item of project `from` to project `to` when it names a `to` key (`CHECK-12`,
`CHECK-E3`) or any of its words appears in its text: title, head branch, labels, an Orca item's
description and worker titles, an ask's question. Words match without case, spaces, `-` or `_`
("Cek Mitra" = "cek-mitra" = "cekmitra"). The first matching rule wins; an item no rule matches keeps
its project. Rules live in the connector config as `[[routing]]` tables, or in a shared file named by
`[general] routing_file` (docs/connectors.md § Routing rules).
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from .config import load_config
from .contract import ConfigError

_PROJECT = re.compile(r"^[A-Z][A-Z0-9]{1,9}$")
_STRIP = re.compile(r"[\s_-]+")
RULE_KEYS = {"from", "to", "words"}

Route = Callable[..., "str | None"]


def normalise(text: str) -> str:
    return _STRIP.sub("", text).lower()


@dataclass(frozen=True)
class Rule:
    from_key: str
    to_key: str
    words: tuple[str, ...]  # normalised

    @property
    def key_pattern(self) -> re.Pattern:
        return re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(self.to_key)}-E?\d{{1,6}}(?![A-Za-z0-9_-])")


def parse_rules(raw) -> list[Rule]:
    if not isinstance(raw, list):
        raise ConfigError("[[routing]] must be a list of tables")
    rules = []
    for r in raw:
        if not isinstance(r, dict) or set(r) - RULE_KEYS:
            raise ConfigError("[[routing]] takes only from, to and words")
        src, dst, words = r.get("from"), r.get("to"), r.get("words")
        if not (isinstance(src, str) and _PROJECT.match(src) and isinstance(dst, str) and _PROJECT.match(dst)):
            raise ConfigError("[[routing]] from and to must be project keys")
        if src == dst:
            raise ConfigError("[[routing]] from and to must differ")
        if not isinstance(words, list) or not words or not all(isinstance(w, str) and normalise(w) for w in words):
            raise ConfigError("[[routing]] words must be a non-empty list of words")
        rules.append(Rule(src, dst, tuple(dict.fromkeys(normalise(w) for w in words))))
    return rules


def load_rules(cfg: dict, config_path) -> list[Rule]:
    """The config's own `[[routing]]` rules, then those of `[general] routing_file` (relative to the config)."""
    rules = parse_rules(cfg.get("routing", []))
    name = cfg.get("general", {}).get("routing_file")
    if name is not None:
        if not isinstance(name, str) or not name:
            raise ConfigError("[general] routing_file must be a path")
        path = Path(name).expanduser()
        if not path.is_absolute():
            path = Path(config_path).parent / path
        try:
            shared = load_config(path)
        except ConfigError as e:
            raise ConfigError(f"routing_file: {e}") from None
        rules += parse_rules(shared.get("routing", []))
    return rules


def route(project: str | None, rules: list[Rule], *, texts: Iterable[str | None] = (),
          keys: Iterable[str | None] = ()) -> str | None:
    texts = [t for t in texts if isinstance(t, str) and t]
    keys = [k for k in keys if isinstance(k, str) and k]
    flat = None
    for r in rules:
        if r.from_key != project:
            continue
        if any(k.rsplit("-", 1)[0] == r.to_key for k in keys) or any(r.key_pattern.search(t) for t in texts):
            return r.to_key
        flat = flat if flat is not None else [normalise(t) for t in texts]
        if any(w in t for w in r.words for t in flat):
            return r.to_key
    return project


def router(rules: list[Rule]) -> Route:
    """A `route(project, texts=..., keys=...)` callable for the collectors."""
    def _route(project, texts=(), keys=()):
        return route(project, rules, texts=texts, keys=keys)
    return _route


def identity(project, texts=(), keys=()):
    return project
