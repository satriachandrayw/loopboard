"""Installs a connector, each version in a folder of its own, and goes back to the one before with one command.

    python3 sources/install.py wiki           the version that is committed here becomes the one in use
    python3 sources/install.py wiki --back    the version before it is in use again
    python3 sources/install.py wiki --show    which versions are there

It goes to ~/.local/share/loopboard/<name>/: `versions/<commit>/`, and the links `current` and `previous`."""
import argparse
import io
import os
import subprocess
import sys
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def point(link: Path, to: str) -> None:
    """In one step, so that a run that starts now finds the old one or the new one."""
    new = link.with_name(link.name + ".new")
    new.unlink(missing_ok=True)
    new.symlink_to(to)
    os.replace(new, link)


def git(*args) -> bytes:
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, check=True).stdout


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", choices=sorted(p.parent.name for p in REPO.glob("sources/*/connector")))
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--back", action="store_true")
    what.add_argument("--show", action="store_true")
    ap.add_argument("--to", type=Path, default=Path.home() / ".local" / "share" / "loopboard")
    a = ap.parse_args(argv)
    home = a.to / a.name
    current, previous = home / "current", home / "previous"
    now = os.readlink(current) if current.is_symlink() else None
    if a.show:
        print(f"in use: {now or 'none'}; before it: {os.readlink(previous) if previous.is_symlink() else 'none'}")
        return 0
    if a.back:
        if not previous.is_symlink() or not now:
            print("there is no version before this one", file=sys.stderr)
            return 1
        before = os.readlink(previous)
        point(current, before)
        point(previous, now)
        print(f"in use: {before}")
        return 0
    folder = f"sources/{a.name}/connector"
    version = git("log", "-1", "--format=%h", "--abbrev=10", "--", folder).decode().strip()
    to = home / "versions" / version
    if not to.exists():
        part = to.with_name(version + ".part")
        subprocess.run(["rm", "-rf", str(part)], check=True)
        part.mkdir(parents=True)
        with tarfile.open(fileobj=io.BytesIO(git("archive", f"HEAD:{folder}"))) as t:
            t.extractall(part, filter="data")
        (part / "version").write_text(version + "\n")
        part.rename(to)
    if now != f"versions/{version}":
        if now:
            point(previous, now)
        point(current, f"versions/{version}")
    print(f"in use: versions/{version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
