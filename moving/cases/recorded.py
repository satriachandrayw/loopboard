"""The source's command line for one comparison: each command runs once, and everybody who asks it again gets the same answer.

Only reads are passed on. `program(folder, real, reads)` writes the program and returns its path."""
import fcntl
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path


def program(folder: Path, real: str, reads: list[str]) -> Path:
    (folder / "answers").mkdir()
    (folder / "recorded.json").write_text(json.dumps({"real": real, "reads": reads}))
    p = folder / "source"
    p.write_text(f"#!{sys.executable}\nimport sys\nsys.path.insert(0, {str(Path(__file__).parent)!r})\nimport recorded\nsys.exit(recorded.main({str(folder)!r}, sys.argv[1:]))\n")
    p.chmod(0o755)
    return p


def main(folder: str, args: list[str]) -> int:
    s = json.loads((Path(folder) / "recorded.json").read_text())
    said = "\0".join(args)
    if not any(re.fullmatch(p, said) for p in s["reads"]):
        print("the comparison only reads", file=sys.stderr)
        return 2
    kept = Path(folder) / "answers" / hashlib.sha256(said.encode()).hexdigest()
    with kept.with_suffix(".lock").open("w") as one:
        fcntl.flock(one, fcntl.LOCK_EX)
        if not kept.exists():
            r = subprocess.run([s["real"], *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            kept.write_text(json.dumps([r.returncode, r.stdout, r.stderr]))
    code, out, err = json.loads(kept.read_text())
    sys.stdout.write(out)
    sys.stderr.write(err)
    return code
