"""Shakes a local copy of the board (docs/shake.md).

    uv run python shake.py run --minutes 30 --seed 1        random cases until the time is up
    uv run python shake.py replay sync:366                  one seed again, on a real local Worker
    uv run python shake.py replay found.json                every fault of a saved file again
    uv run python shake.py prove                            takes the fixes of #88, #89, #90 and #112 out and finds each

Exit code: 0 nothing found, 1 a fault, 2 it could not run, or a case broke the test itself."""
import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

import stage
import syncing
import talk
from shorten import PLAIN, shorten

KINDS = {"sync": syncing, "talk": talk}
HERE = Path(__file__).resolve().parent
PER_SIGN = 4  # examples kept of one kind of finding: another cause can look the same
CAP = 40


def sign(kind: str, f: dict) -> str:
    """What makes two findings alike: the check and what it is about, without names and numbers."""
    m = re.search(r"\((.+?)(?: \d)?\)", f["where"])
    about = m[1] if kind == "talk" and m else re.split(r"[ :]", f["where"])[0]
    return f"{kind} {f['check']} {about if about not in syncing.TASKS else 'task'}"


def shape(steps: list[dict]) -> tuple:
    """The shortened case without its names: the same shape is the same fault."""
    return tuple(sorted({(s["do"], *(k for k, v in s.items() if k in PLAIN and v != PLAIN[k]), s.get("fault"), s.get("how") if s["do"] == "agent" else None) for s in steps}, key=str))


def broken(steps) -> bool:
    """Holds half of a character pair, which no UTF-8 text can hold."""
    return "\\ud800" in json.dumps(steps)


def mended(steps) -> list[dict]:
    return json.loads(json.dumps(steps).replace("\\ud800", "?"))


def signs(b, kind, steps) -> dict[str, dict]:
    out: dict = {}
    for f in KINDS[kind].run(b, steps)[0]:
        out.setdefault(sign(kind, f), f)
    return out


def hunt(args) -> dict:
    """Random cases in process, then the shortened ones and a share of new ones on a real Worker."""
    b, start = stage.InProcess(), time.time()
    seconds = args.minutes * 60 if args.minutes else None
    stats = {"seed": args.seed, "cases": Counter(), "bad": Counter(), "known": Counter(), "unsteady": 0, "broke": []}
    kept: dict[str, dict] = {}  # sign + shape -> what is saved
    seen: Counter = Counter()

    def going(share, done, most):
        return time.time() - start < seconds * share if seconds else done < most
    n = 0
    while going(.75, n, args.rounds) and len(kept) < CAP:
        kind, seed = ("talk" if n % 4 == 3 else "sync"), args.seed + n
        n += 1
        steps = KINDS[kind].make(seed)
        stats["cases"][kind] += 1
        try:
            found, why = KINDS[kind].run(b, steps)
        except Exception as e:  # noqa: BLE001 - the test itself broke on this case: say so and go on
            stats["broke"].append(f"{kind}:{seed} {type(e).__name__}: {str(e)[:150]}")
            continue
        stats["known"].update(why)
        if not found:
            continue
        stats["bad"][kind] += 1
        again = signs(b, kind, steps)
        for sg in dict.fromkeys(sign(kind, f) for f in found):
            seen[sg] += 1
            if sg not in again:
                stats["unsteady"] += 1
                continue
            if sum(k.startswith(sg + "|") for k in kept) >= PER_SIGN or seen[sg] > 40:
                continue
            case = steps
            if f"{sg}|broken" in kept and broken(case):  # is there anything else under the fault that is known by now?
                if sg not in signs(b, kind, case := mended(case)):
                    continue
            short = shorten(case, lambda s: sg in signs(b, kind, s), most=120)
            key = f"{sg}|{'broken' if broken(short) and sg not in signs(b, kind, mended(short)) else shape(short)}"
            if key not in kept:
                kept[key] = {"sign": sg, "seed": f"{kind}:{seed}", "steps": short, **signs(b, kind, short)[sg]}
                print(f"  {time.time() - start:5.0f}s  {sg}  seed {kind}:{seed}  {len(steps)} steps cut to {len(short)}", flush=True)
    in_process = time.time() - start
    b.close()
    # A second time, on a real Worker with its own database. Only what fails there too counts.
    faults, only = [], []
    w = stage.LocalWorker()
    real = 0
    try:
        for f in kept.values():
            now = signs(w, f["seed"].partition(":")[0], f["steps"]).get(f["sign"])
            (faults if now else only).append({**f, **(now or {})})
        while going(1, real, args.rounds // 20 if args.rounds else 0):  # new cases straight on it: what the stand-in database hides
            kind, seed = ("talk" if real % 4 == 3 else "sync"), args.seed + n + real
            real += 1
            steps = KINDS[kind].make(seed)
            try:
                found = signs(w, kind, steps)
            except Exception as e:  # noqa: BLE001
                stats["broke"].append(f"{kind}:{seed} on the Worker, {type(e).__name__}: {str(e)[:150]}")
                continue
            for sg in found:
                if not any(x["sign"] == sg for x in faults) and sg in signs(w, kind, steps):
                    short = shorten(steps, lambda s: sg in signs(w, kind, s), most=40)
                    faults.append({"sign": sg, "seed": f"{kind}:{seed}", "steps": short, **signs(w, kind, short)[sg]})
    finally:
        w.close()
    return {**{k: dict(v) if isinstance(v, Counter) else v for k, v in stats.items()}, "in_process_s": round(in_process), "on_worker": real,
            "total_s": round(time.time() - start), "seen": dict(seen), "delivery": bool(talk.DELIVERY), "faults": faults, "not_on_worker": only}


def show(f: dict, steps=True) -> None:
    print(f"\n{f['check']}  {f['where']}  (seed {f['seed']})")
    for s in f["steps"] if steps else ():
        print("    " + json.dumps(s))
    for k in ("shows", "should"):
        print(f"  board {k}: {json.dumps(f[k])[:300]}")


def run(args) -> int:
    out = hunt(args)
    path = Path(args.out) if args.out else HERE / "runs" / f"{args.seed}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    for f in out["faults"]:
        show(f)
    c, bad = out["cases"], out["bad"]
    print(f"\n{sum(c.values())} cases in process ({c}), {sum(bad.values())} with a finding, then {out['on_worker']} new ones on a local Worker; {out['total_s']} s, seed {args.seed}")
    print(f"known behaviour: {out['known'] or 'none'}   failed once only: {out['unsteady']}")
    if out["broke"]:
        print(f"{len(out['broke'])} cases broke the test itself, so they say nothing about the board: " + "; ".join(out["broke"][:3]))
    if out["not_on_worker"]:
        print("not on the Worker, so not counted: " + ", ".join(f"{f['sign']} ({f['seed']})" for f in out["not_on_worker"]))
    if not out["delivery"]:
        print("SHAKE_DELIVERY is not set: only the Paperclip side of the messages was tested")
    print(f"{len(out['faults'])} faults, saved in {path}")
    return 1 if out["faults"] else 2 if out["broke"] else 0


def cases_of(what: str) -> list[dict]:
    if Path(what).is_file():
        d = json.loads(Path(what).read_text())
        return d["faults"] if isinstance(d, dict) else d
    kind, _, seed = what.partition(":")
    if kind not in KINDS or not seed.isdigit():
        raise SystemExit(f"{what!r} is neither a seed (sync:366) nor a saved file")
    return [{"seed": what, "steps": KINDS[kind].make(int(seed)), "sign": None}]


def replay(args) -> int:
    """Each case twice, from an empty board."""
    cases, there = [c for what in args.what for c in cases_of(what)], 0
    b = stage.InProcess() if args.in_process else stage.LocalWorker()
    try:
        for f in cases:
            kind = f["seed"].partition(":")[0]
            if kind == "talk" and not talk.DELIVERY:
                print(f"note: {f['seed']} may need SHAKE_DELIVERY")
            one, two = signs(b, kind, f["steps"]), signs(b, kind, f["steps"])
            both = [s for s in one if s in two and f["sign"] in (None, s)]
            there += bool(both)
            print(f"{'FAILS TWICE' if both else 'passes'}  {f['seed']}  {f['sign'] or ', '.join(both)}", flush=True)
            if f["sign"] is None:
                for s in both:
                    show({**f, **one[s]}, steps=s == both[0])
    finally:
        b.close()
    print(f"{there} of {len(cases)} fail twice on the {b.name}")
    return 1 if there else 0


def find(args) -> int:
    """For `prove`: the first case that shows `sign`, shortened."""
    b = stage.InProcess()
    for seed in range(args.seed, args.seed + args.rounds):
        steps = syncing.make(seed, plain=True)
        if args.sign in signs(b, "sync", steps):
            short = shorten(steps, lambda s: args.sign in signs(b, "sync", s))
            print(json.dumps({"seed": seed, "steps": short}))
            return 1
    return 0


def prove(args) -> int:
    from selfproof import prove as go
    return go(args.seed)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="shake")
    sub = p.add_subparsers(dest="do", required=True)
    r = sub.add_parser("run")
    much = r.add_mutually_exclusive_group(required=True)
    much.add_argument("--minutes", type=float)
    much.add_argument("--rounds", type=int)
    r.add_argument("--seed", type=int, required=True)
    r.add_argument("--out")
    e = sub.add_parser("replay")
    e.add_argument("what", nargs="+", help="seeds (sync:366) or saved files")
    e.add_argument("--in-process", action="store_true", help="fast, without a Worker")
    v = sub.add_parser("prove")
    v.add_argument("--seed", type=int, default=1)
    f = sub.add_parser("find")
    f.add_argument("--sign", required=True)
    f.add_argument("--seed", type=int, default=1)
    f.add_argument("--rounds", type=int, default=600)
    args = p.parse_args(argv)
    return {"run": run, "replay": replay, "prove": prove, "find": find}[args.do](args)


if __name__ == "__main__":
    sys.exit(main())
