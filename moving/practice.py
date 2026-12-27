"""Practises a move on this computer: the board and the gateway as real local Workers, the wiki as its source.

    uv run --python 3.13 python practice.py                                  a made-up wiki
    uv run --python 3.13 python practice.py --config <the wiki's config>     a copy of the notes that config names

`--job <script>` runs the source with the owner's own job instead of the small one below. scripts/practice-move.sh starts this,
and so does the CI. Everything lives in a temporary folder."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "gateway" / "scripts"))

import shown  # noqa: E402
from acceptance import BOARD, FAILED, GATE, LOCAL, Local, call, check, script  # noqa: E402
from cases import wiki as case  # noqa: E402
from move import Move, World  # noqa: E402

JOB = """set -u
cd "$HOME"; set -a; . .config/loopboard/sync.env; set +a
c=.config/loopboard/connectors-wiki.toml
if [ -e .local/state/loopboard/moved-wiki ]; then
  LOOPBOARD_ADDRESS="$LOOPBOARD_GATEWAY_ADDRESS" LOOPBOARD_KEY="$LOOPBOARD_KEY_WIKI" python3 -I .local/share/loopboard/wiki/current --config "$c"
else
  PYTHONPATH=projects/loopboard/connectors/src LOOPBOARD_EVERY_MINUTES=15 python3 -m loopboard_connectors.cli sync wiki --config "$c"
fi
"""


def made_up(folder: Path) -> Path:
    for n in range(1, 14):
        for f, text in ((f"projects/Demo {n}.md", f"# Demo {n}\n\nDemo {n} is made up.\n\n## Topics\n- [[Demo {n} - Sales]]\n"),
                        (f"topics/Demo {n} - Sales.md", "# S\n\n## What it is\nHow it sells. More.\n")):
            (folder / "wiki" / f).parent.mkdir(parents=True, exist_ok=True)
            (folder / "wiki" / f).write_text(text)
    (folder / "c.toml").write_text('[wiki]\npath = "wiki"\n[wiki.projects]\n' + "".join(f'"Demo {n}" = "DEMO{n}"\n' for n in range(1, 14)))
    return folder / "c.toml"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path)
    ap.add_argument("--job", type=Path)
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="move-"))
    home, w = tmp / "home", Local(tmp)
    cfg, state = home / ".config" / "loopboard", home / ".local" / "state" / "loopboard"
    try:
        # A home folder like the real one, with the notes, the job, and the connector installed as it will be.
        for d in (cfg / "moving", state, home / "projects"):
            d.mkdir(parents=True)
        (home / "projects" / "loopboard").symlink_to(ROOT)
        (tmp / "given").mkdir()
        case.freeze({"config": str(a.config or made_up(tmp / "given"))}, cfg)
        config, notes = cfg / "connectors-wiki.toml", cfg / "wiki"
        config.write_text((cfg / "wiki.toml").read_text().replace("{address}", BOARD).replace("OLD_KEY", "LOOPBOARD_TOKEN_WIKI"))
        projects = tomllib.loads(config.read_text())["wiki"]["projects"]
        subprocess.run([sys.executable, str(ROOT / "sources" / "install.py"), "wiki", "--to", str(home / ".local" / "share" / "loopboard")], check=True)
        job = tmp / "job.sh"
        job.write_text(a.job.read_text() if a.job else JOB)
        sql = 'cd "$0" && exec npx wrangler d1 execute "$1" --local --json -c "$2" --persist-to "$3" --command "$4"'
        s = {"source": "wiki", "flag": str(state / "moved-wiki"), "lock": str(state / "moving-wiki.lock"),
             "run": ["env", f"HOME={home}", "LOOPBOARD_LEG_LOCKED=1", "LOOPBOARD_SYNC_CONNECTORS=wiki", "bash", str(job)],
             "board_sql": ["bash", "-c", sql, str(ROOT / "worker"), "loopboard", LOCAL, str(tmp / "worker"), "{sql}"],
             "gateway_sql": ["bash", "-c", sql, str(ROOT / "gateway"), "loopboard-gateway", LOCAL, str(tmp / "gateway"), "{sql}"]}
        (cfg / "moving" / "wiki.toml").write_text("".join(f"{k} = {json.dumps(v)}\n" for k, v in s.items()))
        os.environ |= w.env
        world = World(s)

        w.migrate("worker", "loopboard")
        w.migrate("gateway", "loopboard-gateway")
        out, err = script("gateway", "make_source.py", "--source", "wiki", "--declaration", str(ROOT / "sources" / "wiki" / "connector" / "connector.json"))
        w.sql("gateway", "loopboard-gateway", out)
        key, tokens = err.split("KEY=", 1)[1].strip(), {}
        for name, scopes in (("read", ["--scopes", "read,write"]), ("old", ["--scopes", "ingest", "--source", "wiki"])):
            out, _ = script("worker", "make_token.py", "--name", name, *scopes)
            tokens[name] = next(x for x in out.splitlines() if x.startswith("TOKEN=")).removeprefix("TOKEN=")
            w.sql("worker", "loopboard", next(x for x in out.splitlines() if x.startswith("INSERT")))
        (cfg / "sync.env").write_text(f"LOOPBOARD_TOKEN_WIKI={tokens['old']}\nLOOPBOARD_KEY_WIKI={key}\nLOOPBOARD_GATEWAY_ADDRESS={GATE}\n")
        w.start("worker")
        w.start("gateway")
        for name, k in projects.items():
            call("POST", BOARD + "/api/projects", tokens["read"], {"key": k, "name": name[:80]})

        said: list[str] = []

        def move(way: str) -> bool:
            said.clear()
            began = time.time()
            with Move(s, world, say=said.append) as m:
                ok = getattr(m, way)()
            print(f"     {way} took {round(time.time() - began)} seconds: {' / '.join(said)}", flush=True)
            return ok

        def now() -> dict:
            return shown.read(world.board(shown.sql("wiki", via=True)))

        def source() -> str:
            _, got = call("GET", BOARD + "/api/sources", tokens["read"])
            return next(f"{x['state']}, {x['route']}" for x in got["sources"] if x["name"] == "wiki")

        def until(want, seconds=40) -> bool:
            for _ in range(seconds // 2):
                if want():
                    return True
                time.sleep(2)
            return False

        def edit(name: str, words: str) -> None:
            page = next(p for p in (notes / "projects").glob("*.md") if p.stem.lower().replace(" ", "") == name.lower().replace(" ", ""))
            lines = page.read_text().splitlines()
            at = next(n for n, line in enumerate(lines) if line.startswith("# "))
            page.write_text("\n".join([*lines[:at + 1], "", words, "", *lines[at + 1:]]))

        check("the old script fills the board", world.run() is None and now()["records"], now())
        check("Sources page: good, direct", source() == "good, direct", source())
        was = now()
        names = {k: n for n, k in projects.items() if k in was["records"] and was["records"][k]["topics"]}
        first, second = sorted(names)[:2]
        n = len(was["records"])

        check("switch", move("switch"), said)
        got = now()
        check(f"all {n} records are the same, and the connector's now", got["records"] == was["records"] and all(got["via"].values()), got)
        check("Sources page: good, via gateway", source() == "good, gateway", source())
        edit(names[first], "Changed after the switch.")
        check("a change goes through the gateway", world.run() is None and until(lambda: now()["records"][first]["summary"] == "Changed after the switch."))

        page = next(p for p in (notes / "projects").glob("*.md") if p.stem.lower().replace(" ", "") == names[first].lower().replace(" ", ""))
        whole = page.read_bytes()
        page.write_bytes(b"\xff")
        edit(names[second], "Changed beside a broken one.")
        check("one unreadable note: the others arrive, it is named, its record stays", world.run() is None and until(
            lambda: now()["records"][second]["summary"] == "Changed beside a broken one." and [x["id"] for x in now()["run"]["skipped"]] == [first])
            and now()["records"][first]["summary"] == "Changed after the switch.", now()["run"])
        page.write_bytes(whole)
        was = now()["records"]
        notes.rename(cfg / "away")
        check("an unreadable wiki: a failed run", world.run() is not None and until(lambda: now()["run"]["outcome"] == "failed"), now()["run"])
        check("and it closes nothing", now()["records"] == was)
        (cfg / "away").rename(notes)

        # The hard case: the board is away while the connector sends, so an older message is on its way when we go back.
        w.stop("worker")
        edit(names[first], "Older, and stuck at the gateway.")
        world.run()
        waiting = world.gateway("select count(*) as n from messages where state = 'waiting'")[0]["n"]
        check(f"board stopped: {waiting} messages wait at the gateway", waiting >= 1, waiting)
        w.start("worker")
        edit(names[first], "Newer, sent by the old script.")
        check("back", move("back"), said)
        got = now()
        check("all records are there, and the old script's now", len(got["records"]) == n and not any(got["via"].values()), got["via"])
        check("the board has the newer text", got["records"][first]["summary"] == "Newer, sent by the old script.", got["records"][first])
        for _ in range(3):
            call("GET", GATE + "/cdn-cgi/handler/scheduled")  # what comes every minute on Cloudflare
            time.sleep(2)
        check("and keeps it: nothing older arrives", now()["records"] == got["records"])
        check("nobody can send through the gateway now", call("POST", GATE + "/messages", key, {"messages": []})[0] == 403)
        check("Sources page: good, direct", source() == "good, direct", source())

        edit(names[second], "Changed while the old script was in charge.")
        world.run()
        was = now()["records"]
        check("switch again", move("switch"), said)
        got = now()
        check("all records are the same, and the connector's", got["records"] == was and all(got["via"].values()) and len(was) == n, got["via"])
        check("still one source, heard of since the start", [r["n"] for r in world.board("select count(*) as n from source_runs")] == [1] and source() == "good, gateway", source())
        check("and back once more", move("back") and now()["records"] == was and source() == "good, direct", said)
    finally:
        w.close()
        if not FAILED:
            shutil.rmtree(tmp, ignore_errors=True)
    print("PRACTICE " + (f"FAIL, see {tmp}" if FAILED else "PASS"))
    return bool(FAILED)


if __name__ == "__main__":
    sys.exit(main())
