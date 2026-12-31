"""What is not on the live branch yet, however old (GitHub issue #119; not_live.py): off unless `[github] not_live = true`."""
import json

import pytest

from fake_github import DAY, FakeGitHub, iso
from loopboard_connectors import cli, github
from loopboard_connectors.contract import SourceError
from test_github import NOW, cfg


def collect(gh, held=(), **over):
    kw = {"repos": {gh.repo: "SHOP"}, "live_branches": {gh.repo: ["main"]}, "held": set(held), **over}
    items = github.collect(gh, human="owner", agent_logins={}, lookback_days=14, now=NOW, **kw)
    return {int(i.external_id.rsplit("#", 1)[1]): i for i in items}


def shop(**kw):
    return FakeGitHub(now=NOW, **kw)


def states(items):
    return {n: (i.release or {}).get("state") for n, i in items.items()}


def test_off_sends_nothing_new():
    gh = shop().open(1, "a", "development", days=3).merge(1, days=2)
    items = github.collect(gh, repos={gh.repo: "SHOP"}, live_branches={gh.repo: ["main"]}, human="owner", agent_logins={}, lookback_days=14, now=NOW)
    assert items[0].release is None and "release" not in items[0].to_payload()


def test_merged_into_development_waits_and_says_its_repo_project():
    gh = shop().open(1, "a", "development", days=3).merge(1, days=2)
    i = collect(gh)[1]
    assert i.release == {"project": "SHOP", "base": "development", "opened_at": iso(NOW - 3 * DAY), "state": "waiting"}
    assert i.live_at is None


def test_the_project_is_the_repos_own_also_when_a_rule_files_it_elsewhere():
    gh = shop().open(1, "a", "development", days=3).merge(1, days=2)
    i = collect(gh, route=lambda project, texts: "OTHER")[1]
    assert (i.project_key, i.release["project"]) == ("OTHER", "SHOP")


def test_one_merged_long_ago_is_found_without_the_board_knowing_it():
    gh = shop().open(1, "a", "development", days=180).merge(1, days=176)
    assert states(collect(gh)) == {1: "waiting"}


def test_one_that_left_the_window_turns_live_by_itself_at_its_release():
    gh = shop().open(1, "a", "development", days=180).merge(1, days=176)
    gh.open(2, "development", "main", days=2).merge(2, days=1)
    assert 1 not in collect(gh)  # nobody holds it: nothing to say
    i = collect(gh, held={"owner/shop#1"})[1]
    assert (i.release["state"], i.live_at) == ("live", iso(NOW - DAY))


def test_one_released_before_the_window_says_when():
    gh = shop().open(1, "a", "development", days=180).merge(1, days=176)
    gh.open(2, "development", "main", days=101).merge(2, days=100)
    assert collect(gh, held={"owner/shop#1"})[1].live_at == iso(NOW - 100 * DAY)


def test_released_by_a_push_without_a_pull_request_is_live():
    gh = shop().open(1, "a", "development", days=3).merge(1, days=2)
    gh.branches["main"] = gh.branches["development"]
    i = collect(gh)[1]
    assert (i.release["state"], i.live_at) == ("live", iso(NOW))


def test_an_open_one_the_board_still_holds_but_closed_long_ago_is_read_again():
    gh = shop().open(1, "a", "development", days=60)
    gh.prs[1]["state"] = "closed"
    assert collect(gh, held={"owner/shop#1"})[1].status_category == "canceled"
    assert collect(gh, held={"owner/other#1"}) == {}


def test_every_idle_open_one_is_sent():
    assert states(collect(shop().open(1, "a", "development", days=60))) == {1: None}


def test_an_open_release_holds_what_waits():
    gh = shop().open(1, "a", "development", days=5).merge(1, days=4).open(2, "development", "main", days=1)
    items = collect(gh)
    assert items[2].release["role"] == "release" and items[1].release["pull"] == 2


def test_a_release_cut_on_its_own_branch_holds_only_its_part():
    gh = shop().open(1, "a", "development", days=5).merge(1, days=4)
    gh.branches["release/1"] = gh.branches["development"]
    gh.open(2, "release/1", "main", days=3).open(3, "b", "development", days=2).merge(3, days=1).open(4, "fix", "main", days=1)
    items = collect(gh)
    assert items[2].release["role"] == "release" and items[1].release["pull"] == 2
    assert "pull" not in items[3].release and "role" not in items[4].release


def test_main_merged_back_counts_apart_whatever_its_branch_is_called():
    gh = shop().open(1, "hotfix", "main", days=6).merge(1, days=6)
    gh.open(2, "main", "development", days=5).merge(2, days=5)
    gh.open(3, "hotfix-2", "main", days=4).merge(3, days=4)
    gh.branches["sync"] = gh.branches["development"]
    gh.commit("sync", 3, gh.branches["main"])  # git merge main, on a branch of its own
    gh.open(4, "sync", "development", days=3).merge(4, days=3)
    gh.open(5, "a", "development", days=2).merge(5, days=2)
    gh.branches["mixed"] = gh.branches["development"]
    gh.commit("mixed", 1, gh.branches["main"])
    gh.commit("mixed", 1)  # and work of its own
    gh.open(6, "mixed", "development", days=1).merge(6, days=1)
    roles = {n: i.release.get("role") for n, i in collect(gh).items()}
    assert roles == {1: None, 2: "back_merge", 3: None, 4: "back_merge", 5: None, 6: None}


def test_a_squash_is_never_taken_for_a_merge_back():
    gh = shop().open(1, "a", "development", days=3, commits=2).merge(1, days=2, squash=True)
    assert "role" not in collect(gh)[1].release


def test_one_merged_into_another_branch_goes_where_that_goes():
    gh = shop().open(1, "a", "development", days=6).open(2, "a-2", "a", days=5).merge(2, days=5)
    assert states(collect(gh))[2] == "carried"  # its parent is open
    gh.merge(1, days=4, squash=True, delete=True)
    assert states(collect(gh)) == {1: "waiting", 2: "carried"}
    gh.open(3, "development", "main", days=2).merge(3, days=1)
    assert states(collect(gh)) == {1: "live", 2: "live", 3: "live"}
    assert collect(gh)[2].live_at == iso(NOW - DAY)


def test_one_merged_into_a_branch_nothing_carries_on_says_so():
    gh = shop()
    gh.branches["lost"] = "root"
    gh.open(1, "a", "lost", days=5).merge(1, days=5)
    assert states(collect(gh)) == {1: "elsewhere"}


def test_merged_with_its_commits_into_another_branch_waits_itself():
    gh = shop().open(1, "a", "development", days=6).open(2, "a-2", "a", days=5).merge(2, days=5).merge(1, days=4)
    assert states(collect(gh)) == {1: "waiting", 2: "waiting"}  # its own commit is on development


def test_a_repo_without_development_has_only_open_ones():
    gh = shop(branches=("main",)).open(1, "a", "main", days=3).merge(1, days=2).open(2, "b", "main", days=1)
    assert states(collect(gh)) == {1: "live", 2: None}


def test_a_development_branch_of_another_name_can_be_named():
    gh = shop(branches=("main", "next")).open(1, "a", "next", days=100).merge(1, days=90)
    assert collect(gh) == {}
    assert states(collect(gh, development={gh.repo: ["next"]})) == {1: "waiting"}


def test_an_older_one_gets_its_scope():
    gh = shop().open(1, "a", "development", days=100).merge(1, days=90)
    gh.prs[1]["files"] = ["docs/a.md"]
    assert collect(gh, scope_cache={})[1].change_scope == "docs"


def test_a_refused_login_fails_the_run():
    gh = shop()

    def fetch(url):
        if "/pulls/7" in url:
            raise github.GitHubHTTPError(401)
        return gh(url)
    with pytest.raises(SourceError):
        github.collect(fetch, repos={gh.repo: "SHOP"}, live_branches={gh.repo: ["main"]}, human="owner", agent_logins={},
                       lookback_days=14, now=NOW, held={"owner/shop#7"})


def sync(tmp_path, capsys, gh, answer, more="not_live = true\n"):
    path = cfg(tmp_path)
    path.write_text(path.read_text().replace('[github]\n', '[github]\n' + more).replace("owner/app", gh.repo).replace("DEMO", "SHOP"))
    sent = []

    def post(url, body, headers):
        sent.append(json.loads(body))
        return {"accepted": len(sent[-1]["items"]), **answer}
    code = cli.main(["sync", "github", "--config", str(path)], env={"LB_TOKEN": "t", "GH_TOKEN": "g"}, post=post, fetch_json=gh, now=NOW,
                    graphql=lambda q, v: {"data": {"repository": {}}})
    return code, sent, capsys.readouterr().out


def test_the_command_asks_the_board_first(tmp_path, capsys):
    gh = shop().open(1, "a", "development", days=180).merge(1, days=176)
    gh.branches["main"] = gh.branches["development"]
    code, sent, _ = sync(tmp_path, capsys, gh, {"not_live": ["owner/shop#1"]})
    assert code == 0 and sent[0]["items"] == []
    assert [i["external_id"] for i in sent[1]["items"]] == ["owner/shop#1"] and sent[1]["items"][0]["release"]["state"] == "live"


def test_an_older_board_is_named_as_the_reason(tmp_path, capsys):
    code, sent, out = sync(tmp_path, capsys, shop(), {})
    assert code == 2 and "newer Loopboard" in out and len(sent) == 1


@pytest.mark.parametrize("more", ['not_live = "yes"\n', '[github.development_branches]\n"owner/shop" = "x"\n'])
def test_a_wrong_setting_is_refused(tmp_path, capsys, more):
    assert sync(tmp_path, capsys, shop(), {}, more)[0] == 2
