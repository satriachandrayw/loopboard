"""One run of the wiki connector: python3 <this folder> --config wiki.toml

The gateway's address and this connector's key come from the environment (talk.py). Exit 0: the run was good or partly good.
1: it failed, and the report says why. 2: the settings are wrong. 75: another run is still going."""
import argparse
import fcntl
import json
import os
import re
import sys
import tomllib
from pathlib import Path

import notes
import talk

EVERY_MINUTES = 15


class WrongSettings(Exception):
    pass


def settings(path: Path) -> dict:
    try:
        said = tomllib.loads(path.read_text(encoding="utf-8")).get("wiki", {})
    except (OSError, ValueError) as e:
        raise WrongSettings(f"the config cannot be read: {type(e).__name__}") from None
    root, hubs, projects = said.get("path"), said.get("hubs_dir", "projects"), said.get("projects")
    if not isinstance(root, str) or not root:
        raise WrongSettings("[wiki] path is not set")
    if not isinstance(hubs, str) or not hubs or ".." in hubs.split("/"):
        raise WrongSettings("[wiki] hubs_dir must be a folder inside the wiki")
    if not isinstance(projects, dict) or not projects or not all(n and isinstance(k, str) and notes.KEY.fullmatch(k) for n, k in projects.items()):
        raise WrongSettings("[wiki.projects] must map the name of each project page to a project key")
    if len(set(projects.values())) != len(projects):
        raise WrongSettings("[wiki.projects] maps two pages to one project")
    return {"root": path.resolve().parent / Path(root).expanduser(), "hubs_dir": hubs, "projects": projects}


def version() -> str:
    """What the installer wrote beside this file."""
    try:
        return re.sub(r"[^A-Za-z0-9._-]", "", (Path(__file__).parent / "version").read_text())[:40] or "dev"
    except OSError:
        return "dev"


def main(argv=None, env=os.environ) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True, type=Path)
    config = ap.parse_args(argv).config.expanduser()
    address, key = env.get("LOOPBOARD_ADDRESS", ""), env.get("LOOPBOARD_KEY", "")
    try:
        if not re.match(r"https://|http://(localhost|127\.0\.0\.1)(:|/|$)", address) or not key:
            raise WrongSettings("LOOPBOARD_ADDRESS must be an https address, and LOOPBOARD_KEY the key")
        s = settings(config)
    except WrongSettings as e:
        print(json.dumps({"connector": "wiki", "error": str(e)}))
        return 2
    with config.open() as only_one:
        try:
            fcntl.flock(only_one, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print(json.dumps({"connector": "wiki", "error": "another run is still going"}))
            return 75
        report = talk.run(talk.Gateway(address, key, f"loopboard-wiki/{version()}"),
                          lambda: notes.read(s["root"], s["projects"], s["hubs_dir"]), every_minutes=EVERY_MINUTES)
    print(json.dumps({"connector": "wiki", **report}, ensure_ascii=False))
    return report["outcome"] == "failed"


if __name__ == "__main__":
    sys.exit(main())
