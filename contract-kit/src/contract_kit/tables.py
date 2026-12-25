"""The field tables of docs/contract.md, written from the schema so that the two cannot drift apart.

    uv run --project contract-kit python -m contract_kit.tables          say whether the document is up to date
    uv run --project contract-kit python -m contract_kit.tables --write  bring it up to date
"""
from __future__ import annotations

import re
import sys

from .schema import DEFS, PATH

DOC = PATH.with_name("contract.md")
BLOCK = re.compile(r"(<!-- table: ([a-z_]+) -->\n).*?(<!-- end -->)", re.S)
ANCHOR = {"link": "links-by-address", "listed": "listing", "asked": "the-answer-to-a-listing"}
NAMED = {"time": "time", "address": "address", "who": "who", "version": "whole number", "page": "note path"}


def _range(lo, hi, unit: str) -> str:
    lo, hi = lo or None, None if hi is None else f"{hi:,}"
    if lo and hi:
        return f"{lo} to {hi}{unit}"
    return f"at most {hi}{unit}" if hi else f"at least {lo}{unit}" if lo and lo > 1 else ""


def _holds(p: dict) -> str:
    if "$ref" in p:
        name = p["$ref"].rsplit("/", 1)[1]
        target = DEFS[name]
        if name in NAMED:
            return NAMED[name]
        return f"object: [{name}](#{ANCHOR.get(name, name)})" if target.get("type") == "object" else _holds(target)
    if "const" in p:
        return f"`{p['const']}`"
    if "enum" in p:
        return ", ".join(f"`{v}`" for v in p["enum"])
    kind = p["type"]
    if kind == "string":
        size = _range(p.get("minLength"), p.get("maxLength"), " characters")
        rule = f"must match `{p['pattern']}`".replace("|", "\\|") if "pattern" in p else ""
        return ", ".join(x for x in ("text", size, rule) if x)
    if kind == "integer":
        lo, hi = p.get("minimum"), p.get("maximum")
        return "whole number" + (f", {lo:,} to {hi:,}" if hi is not None else f", {lo} or more" if lo is not None else "")
    if kind == "boolean":
        return "`true` or `false`"
    if kind == "array":
        size = _range(p.get("minItems"), p.get("maxItems"), "")
        return f"list{', ' + size if size else ''}, each " + _holds(p["items"]).replace("object: ", "") if p["items"].get("type") != "object" \
            else f"list{', ' + size if size else ''}, each an object"
    raise ValueError(p)


def table(part: str) -> str:
    node = DEFS[part]
    rows = ["| Field | Needed | Holds | Meaning |", "| --- | --- | --- | --- |"]
    for name, p in node["properties"].items():
        rows.append(f"| `{name}` | {'yes' if name in node.get('required', ()) else ''} | {_holds(p)} | {p['description']} |")
    return "\n".join(rows) + "\n"


def render(text: str) -> str:
    return BLOCK.sub(lambda m: m.group(1) + table(m.group(2)) + m.group(3), text)


def main() -> int:
    old = DOC.read_text(encoding="utf-8")
    new = render(old)
    if "--write" in sys.argv:
        DOC.write_text(new, encoding="utf-8")
        return 0
    print("up to date" if new == old else "docs/contract.md does not match the schema: run it again with --write")
    return int(new != old)


if __name__ == "__main__":
    sys.exit(main())
