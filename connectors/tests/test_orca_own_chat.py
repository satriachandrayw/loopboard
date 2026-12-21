"""An Orca item's own chat (LOOPBOARD-181, `[orca] send_chat`): an item whose chat no other item of the bot shares
sends that chat's id as `own_chat`, so the Worker links a decision asked in that chat to the item's task. A chat
several items share (a project's main chat) is never sent. Off, the payloads are what they were."""
import json

from loopboard_connectors import cli, orca
from test_orca import ALIASES, NOW, REPOS, by_id, fake_cli, raw

OWN = "0000aaaa-0000-4000-8000-00000000c0a1"
MAIN = "0000aaaa-0000-4000-8000-00000000c0b2"


def chat(cid, title="A chat"):
    return {"id": cid, "kind": "chat", "title": title}


def ccollect(items, chat_on=True, closed_days=0):
    return orca.collect(fake_cli(items), cli="orca", bot="Helper", prefix="helper", human="owner", repos=REPOS,
                        aliases=ALIASES, cache=None, closed_days=closed_days, now=NOW,
                        git_remote=lambda path: None, chat=chat_on)


def items():
    pr = [{"kind": "pr", "ref": "acme/app#7"}]
    return [raw(number=1, links=pr, chat=chat(OWN, "End 4 tests")),
            raw(number=2, links=pr, chat=chat(MAIN, "Main chat")),
            raw(number=3, links=pr, chat=chat(MAIN, "Main chat")),
            raw(number=4, links=pr),  # no chat at all
            raw(number=5, links=pr, chat={"id": "x" * 101, "kind": "chat"})]  # longer than the Worker takes


def test_only_a_chat_no_other_item_shares_is_sent():
    got = by_id(ccollect(items()))
    assert got["helper#1"].own_chat == OWN
    assert got["helper#1"].to_payload()["own_chat"] == OWN
    for n in (2, 3, 4, 5):
        assert got[f"helper#{n}"].own_chat is None
        assert "own_chat" not in got[f"helper#{n}"].to_payload()


def test_a_chat_shared_with_an_item_closed_long_ago_is_still_shared():
    """Uniqueness is counted over every listed item, before old closed ones are dropped from the sync."""
    old = raw(number=6, status="done", closedAt=(NOW - 90 * 86400) * 1000, chat=chat(OWN))
    got = by_id(ccollect([*items(), old], closed_days=30))
    assert "helper#6" not in got
    assert got["helper#1"].own_chat is None


def test_off_sends_nothing_new():
    off = ccollect(items(), chat_on=False)
    assert all(i.own_chat is None and "own_chat" not in i.to_payload() for i in off)
    assert "own_chat" not in json.dumps([i.to_payload() for i in off])


def test_worker_items_never_carry_a_chat():
    disp = {"kind": "dispatch", "ref": "ctx_w", "latest": None, "title": "Build", "state": "working",
            "agent": "claude", "startedAt": 1799991000000, "settledAt": None, "report": None}
    got = ccollect([raw(number=1, links=[disp, {"kind": "pr", "ref": "acme/app#7"}], chat=chat(OWN))])
    workers = [i for i in got if "/" in i.external_id]
    assert workers and all(w.own_chat is None for w in workers)


def test_cli_switch(tmp_path):
    args = type("A", (), {"closed_days": None})()
    assert cli._orca_config({"orca": {"bot": "Helper"}}, tmp_path / "c.toml", args)["chat"] is False
    assert cli._orca_config({"orca": {"bot": "Helper", "send_chat": True}}, tmp_path / "c.toml", args)["chat"] is True
