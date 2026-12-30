"""Does the test find faults that are known to have been there? On a copy of the code each fix is taken out alone; the test has
to find a case that fails on the copy, on a local Worker too, and does not fail with the fix in."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import stage

HERE = Path(__file__).resolve().parent
ORCA, NEW_IDS = "connectors/src/loopboard_connectors/orca.py", "worker/src/loopboard/new_ids.py"
ISSUE_LINKS = "worker/src/loopboard/issue_links.py"
CONTRACT = "connectors/src/loopboard_connectors/contract.py"
# issue -> (what it was, the finding to expect, file, the fix's line, the line without the fix)
FIXES = {
    "#88": ("only the newest 5 comments of a gap arrived", "sync lines.missing orca", CONTRACT,
            "    return [fresh[i:min(i + size, upto)][::-1] for i in range(0, upto, size)]\n", "    return []\n"),
    "#89": ("an item filed by hand got no comments", "sync lines.missing orca", ORCA,
            "        if progress and (project or it.external_id in (on_task or ())):\n", "        if progress and project:\n"),
    "#90": ("an item that changed bot stayed twice", "sync record.extra orca", NEW_IDS, "    if not former:\n", "    if True:\n"),
    "#112": ("auto-filing took an item whose issue had just come", "sync pair.early orca", ISSUE_LINKS,
             """    out = {i["id"] for i in items if i["issue_ref"] and i["filing"] == "unfiled" and now - i["created_at"] < ISSUE_WAIT_SECONDS}\n""",
             """    out = {i["id"] for i in items if i["issue_ref"] and i["issue_ref"] not in seen and i["filing"] == "unfiled" and now - i["created_at"] < ISSUE_WAIT_SECONDS}\n"""),
}


def prove(seed: int) -> int:
    found = 0
    for issue, (what, sign, file, fixed, without) in FIXES.items():
        with tempfile.TemporaryDirectory(prefix="lb-shake-") as d:
            root = Path(d) / "copy"
            for part in ("worker", "connectors"):
                shutil.copytree(stage.ROOT / part, root / part, ignore=shutil.ignore_patterns(".venv", ".wrangler", "public", "__pycache__", "*.local.jsonc", ".dev.vars"))
            text = (root / file).read_text()
            if text.count(fixed) != 1:
                raise SystemExit(f"{issue}: its line is not in {file} once: the fix has changed, see selfproof.py")
            (root / file).write_text(text.replace(fixed, without))

            def on(copy: bool, *args) -> tuple[int, str]:
                env = {**os.environ, **({"SHAKE_ROOT": str(root)} if copy else {})}
                r = subprocess.run([sys.executable, str(HERE / "shake.py"), *args], env=env, capture_output=True, text=True)
                if r.returncode not in (0, 1) or "Traceback" in r.stderr:
                    raise SystemExit(f"{issue}: {r.stdout[-500:]}{r.stderr[-1500:]}")
                return r.returncode, r.stdout
            at, ok = seed, False
            while not ok and at < seed + 600:
                code, out = on(True, "find", "--sign", sign, "--seed", str(at), "--rounds", str(seed + 600 - at))
                if not code:
                    break
                case = json.loads(out.splitlines()[-1])
                at = case["seed"] + 1
                file_ = Path(d) / "case.json"
                file_.write_text(json.dumps([{"seed": f"sync:{case['seed']}", "steps": case["steps"], "sign": sign}]))
                ok = on(False, "replay", str(file_), "--in-process")[0] == 0 and on(True, "replay", str(file_))[0] == 1
            found += ok
            print(f"{'FOUND' if ok else 'NOT FOUND'}  {issue}: {what}" + (f"  (seed {case['seed']}, {len(case['steps'])} steps)" if ok else ""), flush=True)
            for s in case["steps"] if ok else ():
                print("    " + json.dumps(s))
    print(f"{found} of {len(FIXES)} known faults found")
    return 0 if found == len(FIXES) else 1
