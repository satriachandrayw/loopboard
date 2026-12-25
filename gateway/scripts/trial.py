"""A made-up source on the live gateway: it sends for a day, and the check says GOOD, LOOK or GO BACK.

    python3 scripts/trial.py send --address https://loopboard-gateway.<domain> --hours 24
    python3 scripts/trial.py bad  --address ...     one record the gateway must set aside
    python3 scripts/trial.py end  --address ...     its records leave the board; at least 6 minutes after the last run
    python3 scripts/trial.py read                   only reads both databases

`--dir` holds everything of the trial: `key` (what make_source.py said), `gateway.jsonc` and `board.jsonc` (the private configs,
for `read`), and `runs.jsonl`, which this writes. Each run changes one of two records, through the example connector."""
import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DESK = Path(__file__).resolve().parents[2] / "contract-kit" / "example" / "desk.py"
SOURCE = "trial-desk"
WRANGLER = ["npx", "--yes", "wrangler@4.173.0"]
CLOSES = 360  # seconds after its last change before a listing may close a record

GATEWAY_SQL = f"""select
 (select count(*) from messages where state = 'waiting') as waiting,
 (select coalesce((unixepoch() * 1000 - min(at)) / 60000, 0) from messages where state = 'waiting') as waiting_minutes,
 (select count(*) from messages where state = 'aside' and coalesce(json_extract(body, '$.record.id'), '') != 'bad') as aside,
 (select coalesce(max(tries), 0) from messages where source = '{SOURCE}' and state in ('waiting', 'used')) as tries,
 (select count(*) from messages where source = '{SOURCE}') as messages"""
BOARD_SQL = f"""select
 (select title from items where source = '{SOURCE}' and external_id = '1') as title,
 (select count(*) from (select 1 from events e join items i on i.id = e.subject_id and e.subject_type = 'item'
   where i.source = '{SOURCE}' and e.kind = 'item.created' group by i.id having count(*) > 1)) as made_twice,
 (select group_concat(source, ', ') from source_runs where source != '{SOURCE}' and outcome != 'off'
   and unixepoch() - coalesce(last_good_at, first_heard_at) >= max(3 * coalesce(every_minutes, 15) * 60, 900)) as others_quiet"""


def key(d: Path) -> str:
    return re.search(r"KEY=(\S+)", (d / "key").read_text())[1]


def runs(d: Path) -> list[dict]:
    f = d / "runs.jsonl"
    return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []


def send(d: Path, address: str, *, empty: bool = False) -> dict:
    """One run of the example connector."""
    now = time.time()
    n = len(runs(d)) + 1
    at = [time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) for t in (now, 1_767_225_600)]
    (d / "desk.json").write_text(json.dumps({"requests": [] if empty else [
        {"id": str(i), "title": f"Gateway trial {i}" + (f", run {n}" if i == 1 else ""), "state": "new", "text": "Made up. Ignore it.",
         "last_activity_at": at[i - 1]} for i in (1, 2)]}))
    r = subprocess.run([sys.executable, str(DESK)], capture_output=True, text=True, env={
        **os.environ, "LOOPBOARD_ADDRESS": address, "LOOPBOARD_KEY": key(d), "DESK_SOURCE": str(d / "desk.json"), "DESK_BOOK": str(d / "book.txt")})
    said = {"n": n, "at": int(now), "seconds": round(time.time() - now, 1), "ok": r.returncode == 0, "said": r.stderr.strip()[-300:]}
    with (d / "runs.jsonl").open("a") as f:
        f.write(json.dumps(said) + "\n")
    return said


def bad(d: Path, address: str) -> dict:
    """The gateway's answer for one record without a title."""
    body = {"messages": [{"contract": 1, "id": secrets.token_hex(8), "type": "record.changed", "record": {
        "id": "bad", "version": 1, "kind": "work", "state": "todo", "waits_on": "agent:trial", "fingerprint": "bad"}}]}
    req = urllib.request.Request(address + "/messages", method="POST", data=json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {key(d)}", "Content-Type": "application/json", "User-Agent": "loopboard-trial/1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())["results"][0]


def verdict(sent: list[dict], gate: dict, board: dict, rows: int | None, now: float) -> tuple[str, list[str]]:
    """GO BACK: something was lost, doubled or stuck. LOOK: nothing is lost yet, find out why first."""
    back, look = [], []
    good = [r for r in sent if r["ok"]]
    settled = [r["n"] for r in good if now - r["at"] > 180]  # a younger one may still be on its way
    shown = re.search(r"run (\d+)$", board["title"] or "")
    if settled and (not shown or int(shown[1]) < settled[-1]):
        back.append(f"the board shows run {shown[1] if shown else 'none'}, but run {settled[-1]} was accepted: a change is missing")
    if board["made_twice"]:
        back.append(f"{board['made_twice']} records were made twice")
    if gate["waiting_minutes"] > 10:
        back.append(f"{gate['waiting']} messages wait, the oldest for {gate['waiting_minutes']} minutes")
    if len(sent) >= 3 and not any(r["ok"] for r in sent[-3:]):
        back.append("the last three runs failed")
    failed = len(sent) - len(good)
    if len(sent) >= 20 and failed > len(sent) * 0.05:
        back.append(f"{failed} of {len(sent)} runs failed, more than 1 in 20")
    elif failed and not back:
        look.append(f"{failed} of {len(sent)} runs failed")
    if gate["aside"]:
        look.append(f"{gate['aside']} records are set aside that should not be")
    if gate["tries"]:
        look.append(f"a message needed {gate['tries'] + 1} tries")
    if rows is not None and rows > 10_000:
        look.append(f"the gateway wrote {rows:,} rows in 24 hours; the trial should need under 10,000")
    if board["others_quiet"]:
        look.append(f"quiet on the board: {board['others_quiet']}. Was that so before the release?")
    if not sent:
        look.append("nothing was sent yet")
    return ("GO BACK", back + look) if back else ("LOOK", look) if look else ("GOOD", [])


def _live(d: Path, name: str, config: str, sql: str) -> dict:
    out = subprocess.run([*WRANGLER, "d1", "execute", name, "--remote", "--json", "-c", str(d / config), "--command", " ".join(sql.split())],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out[out.index("["):])[0]["results"][0]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("send", "bad", "end", "read"))
    ap.add_argument("--dir", type=Path, default=Path.home() / "gateway-trial")
    ap.add_argument("--address")
    ap.add_argument("--hours", type=float, default=0, help="go on for this long, every 15 minutes; else one run")
    a = ap.parse_args()
    if a.what == "read":
        info = subprocess.run([*WRANGLER, "d1", "info", "loopboard-gateway", "--json", "-c", str(a.dir / "gateway.jsonc")],
                              capture_output=True, text=True, check=True).stdout
        gate, board = _live(a.dir, "loopboard-gateway", "gateway.jsonc", GATEWAY_SQL), _live(a.dir, "loopboard", "board.jsonc", BOARD_SQL)
        sent = runs(a.dir)
        word, why = verdict(sent, gate, board, json.loads(info[info.index("{"):]).get("rows_written_24h"), time.time())
        print(f"{word}: {len(sent)} runs, {gate['messages']} messages, {gate['waiting']} waiting; the board shows: {board['title']}")
        print("\n".join(f"- {w}" for w in why))
        return {"GOOD": 0, "LOOK": 1, "GO BACK": 2}[word]
    if not a.address:
        ap.error("--address is needed to send")
    if a.what == "bad":
        said = bad(a.dir, a.address)
        print(json.dumps(said))
        return said["status"] != "set_aside"
    if a.what == "end":
        last = max((r["at"] for r in runs(a.dir)), default=0)
        time.sleep(max(0, last + CLOSES - time.time()))
        said = send(a.dir, a.address, empty=True)
        print(json.dumps(said))
        return not (said["ok"] and "held 0" in said["said"])
    end = time.time() + a.hours * 3600
    while True:
        started = time.time()
        print(json.dumps(send(a.dir, a.address)), flush=True)
        if started + 900 > end:
            return 0
        time.sleep(max(0, started + 900 - time.time()))


if __name__ == "__main__":
    sys.exit(main())
