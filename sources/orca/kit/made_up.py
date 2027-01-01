"""A made-up Orca with work of every sort, and the settings of both ways of reading it. The comparison and the practice use it."""
import json
import time
from pathlib import Path

import fake_orca

BOTS = {"hand": "helper", "second": "second", "third": "third"}  # folder -> the name in the ids of its items
NAMES = {"hand": "Helper", "second": "Second", "third": "Third"}
DAY = 86_400_000
SWITCHES = ("send_progress", "send_beat", "send_wait", "send_own_comments", "send_answers", "send_chat", "send_uncoded")


def run(ref, state="working", started=None, **more) -> dict:
    return {"kind": "dispatch", "ref": ref, "latest": None, "title": f"Work of {ref}", "state": state, "agent": "claude", "startedAt": started or now() - 3_600_000, "settledAt": None, "report": None, **more}


def pull(n, repo="acme/app") -> dict:
    return {"kind": "pr", "ref": f"{repo}#{n}"}


def page(address) -> dict:
    return {"kind": "url", "ref": address}


def now() -> int:
    return int(time.time() * 1000)


def worker(w, ref, repo="repo-1", activity="working", live="live", seen=None) -> None:
    w.change(lambda x: x["workers"].update({ref: {"liveness": live, "activity": activity, "workspace": f"{repo}::/x", "seen": seen or now()}}))


def fill(folder: Path, more: int = 12) -> fake_orca.World:
    w = fake_orca.make(folder)
    for f, name in NAMES.items():
        w.bot(f, name)
    w.change(lambda x: (x.update(repos=[{"id": "repo-1", "path": "/nonexistent/app", "gitRemoteIdentity": {"canonicalKey": "github.com/acme/app"}},
                                        {"id": "repo-2", "path": "/nonexistent/site", "upstream": {"owner": "acme", "repo": "site"}}]),
                        x.update(automations=[{"id": "a-1", "enabled": True, "nextRunAt": now() + 7_200_000, "on": [{"source": "github", "event": "ci_finished", "subject": "acme/site#9"}]}])))
    t = now() - 5 * 3_600_000
    worker(w, "ctx_a1")
    w.item(1, "Helper", title="Move the pages", description="Move every page.", doneMeans="All pages open.", links=[run("ctx_a1"), pull(7), page("https://github.com/acme/app/issues/3")],
           chat={"id": "c-1"}, lastActivityAt=t)
    w.event(1, at=t, text="Started on the pages. More to follow.")
    w.event(1, at=t + 1000, actor="owner", text="Keep the old header.")
    w.item(2, "Helper", title="Pick a color", status="needs_you", question={"text": "Blue or red? (D-12)", "decisions": [{"question": "Blue or red? (D-12)"}]}, links=[pull(8)],
           description="For the banner.", lastActivityAt=t)
    w.event(2, at=t, chat="c-main", text="Blue or red? (D-12)", ask={"questions": [{"prompt": "Blue or red? (D-12)", "options": [{"label": "Blue"}, {"label": "Red"}]}]})
    w.item(3, "Second", title="Wait for the checks", status="waiting", wait={"text": "The checks (of the site); then merge."},
           links=[pull(9, "acme/site"), {"kind": "automation", "ref": "a-1", "active": True}], lastActivityAt=t)
    worker(w, "ctx_b1", "repo-2")
    w.item(4, "Second", title="[SITE-E1] Write the banner", status="done", closedAt=t, links=[run("ctx_b1", "completed", settledAt=t, report={"subject": "**Written** and live."})], lastActivityAt=t)
    w.item(5, "Third", title="Look around", lastActivityAt=t)
    w.event(5, at=t, text="Looked at two shops.")
    worker(w, "ctx_c1", "repo-2", activity="idle", seen=now() - 900_000)
    w.item(6, "Third", title="Fix the cart", links=[run("ctx_c1"), run("ctx_c0", "missing", title=None)], lastActivityAt=t)
    w.item(7, "Helper", title="Closed long ago", status="done", closedAt=now() - 40 * DAY, links=[pull(1)], lastActivityAt=now() - 40 * DAY, updatedAt=now() - 40 * DAY)
    w.event(8, at=t, chat="c-8", text="Push it?", ask={"questions": [{"prompt": "Push it?", "options": [{"label": "Yes"}, {"label": "Hold"}]}]})
    w.item(8, "Third", title="Push the site", status="needs_you", question={"text": "Push it?"}, links=[pull(10, "acme/site")], lastActivityAt=t)
    for n in range(20, 20 + more):
        w.item(n, list(NAMES.values())[n % 3], title=f"Small step {n}", status="planned", links=[pull(n)], lastActivityAt=t)
    return w


def settings(w: fake_orca.World, folder: Path, *, url: str, token_env: str) -> tuple[Path, str]:
    """(the connector's config, the pattern of the old script's configs, one for each bot)."""
    def text(**orca) -> str:
        return (f'[loopboard]\nurl = {json.dumps(url)}\ntoken_env = "{token_env}"\n[general]\nhuman = "owner"\n[orca]\n' + "".join(f"{k} = {json.dumps(v)}\n" for k, v in orca.items())
                + '[orca.repos]\n"acme/app" = "DEMO"\n"acme/site" = "SITE"\n[orca.prefixes]\nhand = "helper"\n')
    folder.mkdir(parents=True, exist_ok=True)
    both = {"cli": str(w.program), "closed_days": 30, **dict.fromkeys(SWITCHES, True)}
    for f, prefix in BOTS.items():
        (folder / f"connectors-orca-{prefix}.toml").write_text(text(bot=NAMES[f], id_prefix=prefix, cache=f"orca-{prefix}-cache.json", **both))
    config = folder / "connectors-orca.toml"
    config.write_text(text(bot="Helper", id_prefix="helper", bots_dir=str(w.bots), memory="orca-memory.json", **both))
    return config, str(folder / "connectors-orca-*.toml")
