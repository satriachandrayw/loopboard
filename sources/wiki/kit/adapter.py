"""Adapter for the contract kit (contract-kit/README.md): a small wiki in KIT_DIR, and one run of the connector on it."""
import json
import os
import subprocess
import sys
from pathlib import Path

KIT = Path(os.environ["KIT_DIR"])
WIKI, MAP = KIT / "wiki", KIT / "map.json"
CONNECTOR = Path(__file__).resolve().parents[1] / "connector"


def page(key: str) -> Path:
    return WIKI / "projects" / f"{key}.md"


def write(key: str, change: int = 0) -> None:
    page(key).write_text(f"# {key}\n\nProject {key}, change {change}.\n\n## Topics\n- [[{key} - Sales]]: what is sold.\n", encoding="utf-8")


def step(name: str, arg: str = "") -> dict | None:
    if name == "reset":
        for f in WIKI.rglob("*.md"):
            f.unlink()
        page("X").parent.mkdir(parents=True, exist_ok=True)
        keys = [f"P{n}" for n in range(1, int(arg) + 1)]
        MAP.write_text(json.dumps(keys))
        for k in keys:
            write(k)
        return {"open": keys}
    keys = json.loads(MAP.read_text())
    if name == "add":
        keys.append(f"P{len(keys) + 1}")
        MAP.write_text(json.dumps(keys))
        write(keys[-1])
        return {"id": keys[-1]}
    if name == "change":
        (KIT / "n").write_text(str(n := int((KIT / "n").read_text()) + 1 if (KIT / "n").exists() else 1))
        write(arg, n)
    elif name == "finish":  # a project's notes are never done; the nearest thing is a project taken out of the map
        MAP.write_text(json.dumps([k for k in keys if k != arg]))
    elif name == "remove":
        page(arg).unlink()
    elif name == "break":  # what a half-written file looks like: bytes that are no text
        page(arg).rename(page(arg).with_suffix(".whole"))
        page(arg).write_bytes(b"# P\n\n\xff\xfe\n")
    elif name == "mend":
        page(arg).with_suffix(".whole").replace(page(arg))
    elif name == "down":
        WIKI.rename(KIT / "away")
    elif name == "up":
        (KIT / "away").rename(WIKI)
    elif name == "run":
        config = KIT / "wiki.toml"
        config.write_text('[wiki]\npath = "wiki"\n[wiki.projects]\n' + "".join(f'{k} = "{k}"\n' for k in keys))
        subprocess.run([sys.executable, "-I", str(CONNECTOR), "--config", str(config)], timeout=170, stdout=sys.stderr)
    else:
        raise SystemExit(f"unknown step {name}")
    return None


if __name__ == "__main__":
    if said := step(*sys.argv[1:]):
        print(json.dumps(said))
