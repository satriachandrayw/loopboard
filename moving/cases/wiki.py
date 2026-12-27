"""What compare.py must know about the wiki: how to copy its input, and how to start the old script and the connector on that copy.

A source that moves later gets a file like this one, with the same three functions."""
import json
import os
import shutil
import tomllib
from pathlib import Path


def freeze(s: dict, folder: Path) -> None:
    """Copy the notes, so that old and new read the same. What cannot be read here cannot be read in the copy either."""
    config = Path(s["config"]).expanduser()
    said = tomllib.loads(config.read_text(encoding="utf-8"))["wiki"]
    root = config.resolve().parent / Path(said["path"]).expanduser()
    lines = ["[loopboard]", 'url = "{address}"', 'token_env = "OLD_KEY"', "[wiki]", 'path = "wiki"', f"hubs_dir = {json.dumps(said.get('hubs_dir', 'projects'))}",
             "[wiki.projects]", *(f"{json.dumps(n)} = {json.dumps(k)}" for n, k in said["projects"].items())]
    (folder / "wiki.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if root.is_dir():
        _copy(root, folder / "wiki")


def _copy(a: Path, b: Path) -> None:
    b.mkdir()
    try:
        inside = list(os.scandir(a))
    except OSError:
        b.chmod(0)
        return
    for e in inside:
        if e.is_dir(follow_symlinks=False):
            if not e.name.startswith("."):
                _copy(Path(e.path), b / e.name)
        elif e.name.endswith(".md"):
            try:
                shutil.copy2(e.path, b / e.name)
            except FileNotFoundError:
                pass  # deleted a moment ago
            except OSError:
                (b / e.name).touch()
                (b / e.name).chmod(0)


def old(s: dict, folder: Path, address: str, key: str) -> tuple[list[str], dict]:
    config = folder / "wiki.toml"
    config.write_text(config.read_text(encoding="utf-8").replace("{address}", address), encoding="utf-8")
    return (["python3", "-m", "loopboard_connectors.cli", "sync", "wiki", "--config", str(config)],
            {"PYTHONPATH": str(Path(s["old_code"]).expanduser()), "OLD_KEY": key, "LOOPBOARD_EVERY_MINUTES": "15"})


def new(s: dict, folder: Path) -> list[str]:
    return ["--config", str(folder / "wiki.toml")]
