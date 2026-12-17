"""The hermes-threads rows as agent follow-ups (GitHub issue #43): each row is a follow-up placed on the card it
names or on the standing task, is the agent's step unless the signal says it needs his input, and a full, fresh,
error-free feed sends the still-open list that closes the rest."""
import json

from loopboard_connectors import cli, hermes_threads as ht
from loopboard_connectors.client import IngestClient

NOW = 1_800_000_000


def sig(sid="background_lost:proc_a", kind="background_lost", **over):
    d = {"id": sid, "kind": kind, "title": "Background check lost", "next_step": "Post the result",
         "link": "", "seen_at": NOW - 60}
    d.update(over)
    return d


def feed(tmp_path, signals, errors=(), written_at=NOW - 60, **extra):
    sp = tmp_path / "signals.json"
    sp.write_text(json.dumps({"signals": signals, "errors": list(errors), "written_at": written_at, **extra}))
    return sp


def run(tmp_path, signals, threshold=1, **kw):
    sp = feed(tmp_path, signals, **kw)
    return ht.collect_run(sp, tmp_path / "state.json", human="owner", project_key="DEMO", threshold=threshold,
                          now=NOW)


def test_a_card_review_row_names_its_card():
    row = ht.row_for(ht._clean(sig("card_idle:t_6d00b3f6", kind="card_idle")), human="owner", project_key="DEMO")
    assert row.follow_up is True and row.about == ["kanban:t_6d00b3f6"]


def test_a_row_naming_nothing_has_no_about_and_rides_with_the_standing_row(tmp_path):
    r = run(tmp_path, [sig()])
    assert [i.external_id for i in r.items] == ["background_lost:proc_a"]
    assert r.items[0].about is None and r.items[0].follow_up is True
    assert (r.standing.external_id, r.standing.standing, r.standing.own_task) == ("standing", True, True)
    assert r.standing.owner == r.standing.waiting_on == "agent:hermes"


def test_the_feed_may_name_what_a_row_is_about(tmp_path):
    r = run(tmp_path, [sig(about=["orca:pino#12/ctx_ab12", "not a ref", 7])])
    assert r.items[0].about == ["orca:pino#12/ctx_ab12"]


def test_every_row_is_the_agents_step_unless_it_needs_his_input(tmp_path):
    kinds = [sig(f"{k}:x", kind=k) for k in ht.KINDS]
    for row in run(tmp_path, kinds).items:
        assert (row.owner, row.waiting_on, row.status_category, row.blocked_reason) == (
            "agent:hermes", "agent:hermes", "todo", None), row.external_id
    mine = run(tmp_path, [sig(needs_input=True)]).items[0]
    assert (mine.owner, mine.waiting_on, mine.status_category, mine.blocked_reason) == (
        "human:owner", "human:owner", "blocked", "needs_input")


def test_a_full_feed_lists_every_signal_still_open(tmp_path):
    r = run(tmp_path, [sig(), sig("cron_failed:j", kind="cron_failed")], threshold=2)
    assert r.items == []  # below the threshold: not sent yet, but still open
    assert r.still_open == ["background_lost:proc_a", "cron_failed:j", "standing"]


def test_a_partial_or_stale_feed_closes_nothing(tmp_path):
    assert run(tmp_path, [sig()], errors=["stuck-items.py: TimeoutExpired"]).still_open is None
    assert run(tmp_path, [sig()], written_at=NOW - 3 * 3600).still_open is None
    sp = tmp_path / "old.json"
    sp.write_text(json.dumps({"signals": [sig()]}))  # a feed with no errors list says nothing about completeness
    assert ht.collect_run(sp, tmp_path / "s2.json", human="owner", project_key="DEMO", threshold=1,
                          now=NOW).still_open is None


def test_the_standing_row_can_name_an_existing_task(tmp_path):
    sp = feed(tmp_path, [])
    r = ht.collect_run(sp, tmp_path / "state.json", human="owner", project_key="DEMO", threshold=1, now=NOW,
                       standing_task="DEMO-7", standing_title="Owed follow-ups")
    assert (r.standing.task_key, r.standing.title) == ("DEMO-7", "Owed follow-ups")


def test_the_sync_sends_the_standing_row_and_the_still_open_list(tmp_path):
    cfg = tmp_path / "c.toml"
    cfg.write_text('[loopboard]\nurl = "https://loopboard.example.test"\ntoken_env = "LB"\n[hermes_threads]\n'
                   'signals_file = "signals.json"\nstate_file = "state.json"\nproject_key = "DEMO"\n'
                   'consecutive_runs = 1\nstanding_task = "DEMO-7"\n')
    feed(tmp_path, [sig()])
    bodies = []

    def post(url, body, headers):
        bodies.append(json.loads(body))
        return {"accepted": len(bodies[-1]["items"]), "closed_gone": 2}

    code = cli.main(["sync", "hermes-threads", "--config", str(cfg)], env={"LB": "x"}, post=post, now=NOW)
    assert code == 0
    (body,) = bodies
    assert [i["external_id"] for i in body["items"]] == ["standing", "background_lost:proc_a"]
    assert body["items"][0]["task_key"] == "DEMO-7" and body["items"][0]["standing"] is True
    assert body["still_open"] == ["background_lost:proc_a", "standing"]
    # an empty feed still sends: the standing row and a still-open list that closes every other row
    bodies.clear()
    feed(tmp_path, [])
    assert cli.main(["sync", "hermes-threads", "--config", str(cfg)], env={"LB": "x"}, post=post, now=NOW) == 0
    assert [i["external_id"] for i in bodies[0]["items"]] == ["standing"] and bodies[0]["still_open"] == ["standing"]


def test_a_long_feed_is_sent_in_chunks_each_led_by_the_standing_row():
    sent = []
    client = IngestClient("https://x.test", "t", post=lambda u, b, h: sent.append(json.loads(b)) or {})
    rows = [ht.row_for(ht._clean(sig(f"background_lost:p{n:03}")), human="o", project_key="DEMO")
            for n in range(150)]
    lead = ht.standing_row(project_key="DEMO", now=NOW)
    client.send("hermes-threads", rows, lead=lead, still_open=["x"])
    assert [len(b["items"]) for b in sent] == [100, 52]
    assert all(b["items"][0]["external_id"] == "standing" for b in sent)
    assert "still_open" not in sent[0] and sent[1]["still_open"] == ["x"]
