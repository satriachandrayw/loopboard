"""The list of switches (GitHub issue #136; switches.py): off unless `[github] switches = true`."""
import json

import pytest

from fake_github import FakeGitHub
from loopboard_connectors import cli, switches
from loopboard_connectors.client import IngestClient
from loopboard_connectors.contract import ConfigError, IngestRejected
from loopboard_connectors.github import GitHubHTTPError, GitHubUnreachable
from test_github import NOW, cfg

LIST, SETTINGS = "docs/switches.json", "wrangler.jsonc"
AT = {"owner/shop": {"project": "SHOP", "settings": SETTINGS, "list": LIST, "live": "main", "dev": "development"}}


def feature(**over):
    return {"name": "Gift wrap", "what": "Offers wrapping.", "kind": "feature", **over}


def listing(entries, **over):
    return json.dumps({"version": 1, "switches": entries, **over})


def shop(live, values, dev=None):
    gh = FakeGitHub(now=NOW)
    gh.files["main", SETTINGS] = values if isinstance(values, str) else json.dumps({"name": "shop", "vars": values})
    for branch, entries in (("main", live), ("development", dev)):
        if entries is not None:
            gh.files[branch, LIST] = entries if isinstance(entries, str) else listing(entries)
    return gh


def read(gh, at=AT):
    [r] = switches.collect(gh, at)
    return r


def on(gh):
    return {s["key"]: s["on"] for s in read(gh)["switches"]}


def test_on_and_off_come_from_the_settings_of_the_live_branch():
    values = {"B": "", "C": "off", "D": "0", "E": "false", "F": "on", "G": "1", "H": True, "I": False, "J": 0, "K": None, "L": "half"}
    gh = shop({k: feature() for k in "ABCDEFGHIJKL"}, values)
    assert on(gh) == {**dict.fromkeys("ABCDEIJK", False), **dict.fromkeys("FGHL", True)}


def test_with_on_values_only_those_are_on():
    entries = {k: feature(on_values=["block", "1"]) for k in "ABCDE"}
    gh = shop(entries, {"A": "block", "B": "shadow", "C": "on", "D": 1})
    assert on(gh) == {"A": True, "B": False, "C": False, "D": True, "E": False}
    assert "shadow" not in json.dumps(read(gh)) and "block" not in json.dumps(read(gh))
    r = read(shop({"A": feature(on_values="block")}, {"A": "shadow"}))
    assert r["broken"] == [{"key": "A", "on": None}] and "“Gift wrap”" in r["problem"]  # nobody can say whether it is on


def test_comments_and_commas_in_the_settings_file():
    text = '''{
      // "vars": {"A": "on"},
      "name": "shop", /* "A": "on",
      */
      "vars": {
        "A": "off", // was "on"
        "LINK": "https://example.test/*not a comment*/", "B": "on", // "B": "off"
        "C": "a, } \\" // still text",
      },
      "env": {"staging": {"vars": {"A": "on"}}},
    }'''
    gh = shop({"A": feature(), "B": feature(), "C": feature(), "D": feature()}, text)
    assert on(gh) == {"A": False, "B": True, "C": True, "D": False} and read(gh)["others_on"] == 1


def test_words_from_development_but_only_for_what_is_live():
    gh = shop({"A": feature(next="2027-01-05"), "GONE": feature(name="Old")}, {"A": "on", "NEW": "on"},
              {"A": feature(next="2027-02-07T10:00+07:00"), "NEW": feature()})
    r = read(gh)
    assert [(s["key"], s.get("next"), s["name"]) for s in r["switches"]] == [("A", "2027-02-07T10:00:00+07:00", "Gift wrap"), ("GONE", None, "Old")]
    assert r["others_on"] == 0 and "NEW" not in json.dumps(r) and len(gh.calls) == 3


def test_without_a_development_branch_the_live_words_count():
    gh = shop({"A": feature()}, {})
    assert [s["name"] for s in read(gh)["switches"]] == ["Gift wrap"]
    gh.calls.clear()
    read(gh, {"owner/shop": {**AT["owner/shop"], "dev": None}})
    assert len(gh.calls) == 2


def test_no_list_on_the_live_branch_yet():
    gh = shop(None, {"A": "on"}, {"A": feature()})
    assert read(gh) == {"repo": "owner/shop", "project": "SHOP", "state": "none"} and len(gh.calls) == 1


def test_no_value_and_no_other_name_leaves():
    values = {"A": "s3cret-on", "PRICE": "4999", "HIDDEN_LINK": "https://internal.example.test", "OTHER": "blue", "QUIET": "off"}
    gh = shop(listing({"A": feature(on_hold=True)}, not_features=["PRICE"]), values)
    r = read(gh)
    said = json.dumps(r)
    assert r["others_on"] == 2
    for word in (*values.values(), "PRICE", "HIDDEN_LINK", "OTHER", "QUIET"):
        assert f'"{word}"' not in said and (word == "off" or word not in said), word
    broken = shop({"A": {"name": "X", "what": values["A"] * 0, "kind": "feature"}}, '{"vars": {"A": "s3cret-on", "PRICE": 4999,, }}')
    assert "s3cret" not in json.dumps(read(broken)) and read(broken)["problem"] == "The settings file has a writing error at line 1"


@pytest.mark.parametrize("live, values, why", [
    ('{"version": 1,\n "switches": {"A": }}', {}, "The list has a writing error at line 2"),
    ('{"version": 1, "switches": {,}}', {}, "The list has a writing error at line 1"), ('{"version": 1, "switches": {"A": {},,}}', {}, "The list has a writing error at line 1"),
    ("[1]", {}, "The list does not have the right form"), ('{"switches": {}}', {}, "The list does not say it is version 1, the one Loopboard reads"),
    ('{"version": 1}', {}, "The list has no switches part"), ("[" * 200_000, {}, "The list has a writing error"),
    (listing({f"A{n}": feature() for n in range(301)}), {}, "The list has more than 300 switches"),
    ({"A": feature()}, "{", "The settings file has a writing error at line 1"), ({"A": feature()}, "{}", "The settings file has no settings part")])
def test_a_file_that_cant_be_read(live, values, why):
    assert read(shop(live, values)) == {"repo": "owner/shop", "project": "SHOP", "state": "failed", "problem": why}


def test_a_broken_list_on_development_is_not_hidden_by_the_live_one():
    assert read(shop({"A": feature()}, {}, "{"))["state"] == "failed"


@pytest.mark.parametrize("entry, why", [
    ("x", "it does not have the right form"), ({"name": "X", "kind": "feature"}, "its explanation is missing"),
    (feature(kind="flag"), "its kind is not feature, test or pause"), (feature(next="soon"), "its next date is not a date"),
    (feature(next="2027-01-10T14:00"), "its next date is not a date"), (feature(since=20270110), "its date it was built or stopped is not a date"),
    (feature(kind="test"), "the test runs, but who gets it is not written down"), (feature(on_hold="yes"), "on hold must be true or false"),
    (feature(kind="test", test={"share": 101, "of": "x"}), "the share of its test is not a number from 0 to 100"),
    (feature(kind="test", test={"share": 5}), "it does not say who its test is for"), (feature(task="later"), "its task is not a task key"),
    (feature(kind="test", test={"share": 5, "of": "x", "result": "?"}), "the result of its test is not a date"), (feature(pull="12"), "its pull request is not a number")])
def test_one_broken_entry_leaves_the_others(entry, why):
    r = read(shop({"A": entry, "B": feature()}, {"A": "on"}))
    assert [s["key"] for s in r["switches"]] == ["B"] and r["broken"] == [{"key": "A", "on": True}]
    assert r["state"] == "read" and r["problem"].endswith(why) and '"A"' not in r["problem"]


def test_a_test_that_ended_or_is_off_needs_no_test_part():
    r = read(shop({"A": feature(kind="test", cleanup="A tie."), "B": feature(kind="test")}, {"A": "on"}))
    assert len(r["switches"]) == 2 and not r["broken"]


def test_one_repo_that_fails_does_not_stop_the_next():
    gh = shop({"A": feature()}, {})
    two = {"owner/other": {**AT["owner/shop"]}, **AT}

    def ask(url, error=GitHubHTTPError(403)):
        if "/owner/other/" in url:
            raise error
        return gh(url)
    assert [(r["state"], r.get("problem")) for r in switches.collect(ask, two)] == [
        ("failed", "GitHub refused to give the files (HTTP 403)"), ("read", None)]
    asked = []

    def down(url):
        asked.append(url)
        raise GitHubUnreachable("no")
    assert [r["state"] for r in switches.collect(down, two)] == ["failed", "failed"] and len(asked) == 1


# --- the command ---

MORE = 'switches = true\n[github.switch_lists]\n"owner/shop" = { settings = "wrangler.jsonc", list = "docs/switches.json" }\n'


def sync(tmp_path, capsys, gh, more=MORE, refuse=0):
    path = cfg(tmp_path)
    head, _, rest = path.read_text().replace("owner/app", gh.repo).replace("DEMO", "SHOP").partition("[github.repos]")
    path.write_text(head + more + "[github.repos]" + rest)
    sent = []

    def post(url, body, headers):
        body = json.loads(body)
        if refuse and "switches" in body:
            raise IngestRejected(refuse, "", "switches: Extra inputs are not permitted")
        sent.append(body)
        return {"accepted": len(body.get("items", ()))}
    code = cli.main(["sync", "github", "--config", str(path)], env={"LB_TOKEN": "lb-key", "GH_TOKEN": "gh-key"}, post=post, report_post=post, fetch_json=gh, now=NOW,
                    graphql=lambda q, v: {"data": {"repository": {}}})
    return code, [b for b in sent if "items" in b], [b["run"] for b in sent if "run" in b], capsys.readouterr().out


def busy(*args):
    return shop(*args).open(1, "a", "development", days=3).merge(1, days=2)


def test_the_command_sends_the_pull_requests_and_then_the_lists(tmp_path, capsys):
    code, sent, [run], out = sync(tmp_path, capsys, busy({"A": feature()}, {"A": "on"}))
    assert code == 0 and run["outcome"] == "good" and json.loads(out)["switch_lists"] == 1
    assert len(sent[0]["items"]) == 1 and "switches" not in sent[0]
    assert sent[1] == {"source": "github", "items": [], "switches": {"repos": ["owner/shop"], "reports": [
        {"repo": "owner/shop", "project": "SHOP", "state": "read", "broken": [], "others_on": 0,
         "switches": [{"key": "A", "on": True, "name": "Gift wrap", "what": "Offers wrapping.", "kind": "feature"}]}]}}


def test_off_asks_and_sends_nothing_new(tmp_path, capsys):
    gh = busy({"A": feature()}, {"A": "on"})
    code, sent, _, out = sync(tmp_path, capsys, gh, more=MORE.replace("true", "false"))
    assert code == 0 and [*sent[0]] == ["source", "items"] and len(sent) == 1
    assert not any("/contents/" in u for u in gh.calls) and "switch_lists" not in json.loads(out)


@pytest.mark.parametrize("live, refuse", [("{", 0), ({"A": feature()}, 422), ({"A": feature()}, 500), ({"A": feature()}, 403)])
def test_trouble_with_a_list_never_stops_the_pull_requests(tmp_path, capsys, monkeypatch, live, refuse):
    monkeypatch.setitem(IngestClient.__init__.__kwdefaults__, "sleep", lambda s: None)
    code, sent, [run], _ = sync(tmp_path, capsys, busy(live, {}), refuse=refuse)
    assert code == 0 and len(sent[0]["items"]) == 1
    assert (run["outcome"], run["records"], run["skipped"][0]["id"]) == ("partly_good", 1, "owner/shop list of switches" if refuse in (0, 422) else "list of switches")


def test_no_pull_requests_and_a_broken_list_is_still_a_run(tmp_path, capsys):
    assert sync(tmp_path, capsys, shop("{", {}))[0] == 0


def test_no_list_left_in_the_config_clears_the_board(tmp_path, capsys):
    _, sent, _, _ = sync(tmp_path, capsys, busy(None, {}), more="switches = true\n")
    assert sent[1]["switches"] == {"repos": [], "reports": []}


@pytest.mark.parametrize("table", [{"o/a": "x"}, {"o/a": {"settings": "a"}}, {"o/a": {"settings": "a", "list": "/"}}, {"o/b": {"settings": "a", "list": "b"}},
                                   {"o/c": {"settings": "a", "list": "b"}}, 5])
def test_a_config_that_cant_be_right(table):
    with pytest.raises(ConfigError):
        switches.lists({"switch_lists": table}, repos={"o/a": "A", "o/c": "C"}, live={"o/a": ["main"]}, development={})


def test_the_branches_come_from_the_config():
    got = switches.lists({"switch_lists": {"o/a": {"settings": "a", "list": "b"}}}, repos={"o/a": "A"}, live={"o/a": ["main", "x"]}, development={"o/a": ["next"]})
    assert got == {"o/a": {"project": "A", "settings": "a", "list": "b", "live": "main", "dev": "next"}}
