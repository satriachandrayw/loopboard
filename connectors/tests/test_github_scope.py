"""What a merged pull request changes (GitHub issue #46): docs, tests, both, or code, from its file list, read once
per merge commit and only for a merged PR that is not live yet. Off unless `[github] change_scope = true`."""
import json

import pytest

from loopboard_connectors import cli, github
from loopboard_connectors.contract import SourceError
from test_github import BASE, NOW, Poster, cfg, collect, fake_fetch

DOCS = ["docs/design.md", "README.md", "worker/README.md"]
TESTS = ["worker/tests/test_x.py", "web/src/App.test.tsx", "e2e/specs/login.ts", "app/test/a.ts",
         "web/src/__snapshots__/x.snap", "scripts/test_lane.py", "pkg/x_test.go", "conftest.py"]
CODE = ["worker/src/app.py", "web/src/App.tsx", ".github/workflows/ci.yml", "package-lock.json",
        "hermes/skills/x/SKILL.md", "src/content/post.md", "prompts/ask.md", ".claude/rules.md", "AGENTS.md", "CLAUDE.md", "web/AGENTS.md", "apps/api/CLAUDE.md", ".github/pull_request_template.md"]


@pytest.mark.parametrize("path", DOCS)
def test_docs_paths(path):
    assert github.path_kind(path) == "docs"


@pytest.mark.parametrize("path", TESTS)
def test_test_paths(path):
    assert github.path_kind(path) == "tests"


@pytest.mark.parametrize("path", CODE)
def test_code_paths(path):
    assert github.path_kind(path) == "code"


def test_scope_of_a_file_list():
    assert github.change_scope(DOCS) == "docs"
    assert github.change_scope(TESTS) == "tests"
    assert github.change_scope(DOCS + TESTS) == "docs_tests"
    assert github.change_scope(DOCS + ["worker/src/app.py"]) == "code"
    assert github.change_scope([]) is None


def files(paths, renamed=None):
    out = [{"filename": p} for p in paths]
    if renamed:
        out[0]["previous_filename"] = renamed
    return out


def fetch_with(by_number, calls=None):
    """fake_fetch, with merge commits on the merged PRs and each PR's file list."""
    def fetch(url):
        if calls is not None:
            calls.append(url)
        if url.startswith(BASE + "/pulls?"):
            prs = fake_fetch(url)
            for pr in prs:
                if pr.get("merged_at"):
                    pr["merge_commit_sha"] = f"m{pr['number']}"
            return prs
        if "/files?" in url:
            n = int(url.split("/pulls/")[1].split("/")[0])
            v = by_number[n]
            if isinstance(v, Exception):
                raise v
            page = int(url.rsplit("page=", 1)[1])
            return v[(page - 1) * 100:page * 100]
        if "/compare/" in url:
            return {"commits": [{"sha": "m5"}]}  # develop's merge of #5 is not on main yet
        return fake_fetch(url)
    return fetch


def scoped(by_number, cache=None, calls=None):
    items = github.collect(fetch_with(by_number, calls), repos={"owner/app": "DEMO"}, human="owner",
                           agent_logins={}, live_branches={"owner/app": ["main"]}, lookback_days=14, now=NOW,
                           scope_cache={} if cache is None else cache)
    return {i.external_id: i for i in items}


def test_a_merged_pr_not_live_gets_its_scope_and_a_live_one_needs_no_call():
    calls = []
    got = scoped({5: files(["docs/a.md"])}, calls=calls)
    assert got["owner/app#5"].change_scope == "docs"
    assert got["owner/app#6"].live_at and got["owner/app#6"].change_scope is None  # merged into main: live
    assert [u for u in calls if "/files?" in u] == [BASE + "/pulls/5/files?per_page=100&page=1"]
    assert all(i.change_scope is None for k, i in got.items() if k != "owner/app#5")  # open or closed PRs


def test_a_rename_counts_its_old_path():
    assert scoped({5: files(["docs/a.md"], renamed="src/a.md")})["owner/app#5"].change_scope == "code"


def test_files_that_steer_agents_are_code_alone_or_beside_docs():
    # R1 a: an agent reads AGENTS.md / CLAUDE.md, so a PR that only changes one keeps today's rule
    assert github.change_scope(["AGENTS.md"]) == "code"
    assert github.change_scope(["apps/web/CLAUDE.md"]) == "code"
    assert github.change_scope(["docs/a.md", "AGENTS.md"]) == "code"
    assert scoped({5: files(["AGENTS.md"])})["owner/app#5"].change_scope == "code"


def test_mixed_and_test_only():
    assert scoped({5: files(["docs/a.md", "src/a.py"])})["owner/app#5"].change_scope == "code"
    assert scoped({5: files(["tests/test_a.py"])})["owner/app#5"].change_scope == "tests"


def test_an_unknown_file_list_sends_nothing():
    for v in (github.GitHubHTTPError(404), files([f"docs/{n}.md" for n in range(3000)])):
        assert scoped({5: v})["owner/app#5"].change_scope is None
        assert "change_scope" not in scoped({5: v})["owner/app#5"].to_payload()


def test_a_github_error_on_the_file_list_sends_the_pr_without_its_scope():
    assert scoped({5: github.GitHubHTTPError(500)})["owner/app#5"].change_scope is None


@pytest.mark.parametrize("error", [github.GitHubHTTPError(401), github.GitHubHTTPError(403),
                                   github.GitHubHTTPError(429), github.GitHubUnreachable("GitHub request failed")])
def test_a_refused_login_a_rate_limit_or_no_connection_fails_the_run(error):
    with pytest.raises(SourceError):
        scoped({5: error})


def test_the_cache_reads_each_merge_commit_once():
    cache, calls = {}, []
    scoped({5: files(["docs/a.md"])}, cache=cache, calls=calls)
    assert cache == {"owner/app#5": {"sha": "m5", "scope": "docs"}}
    calls.clear()
    assert scoped({5: files(["src/changed-under-us.py"])}, cache=cache, calls=calls)["owner/app#5"].change_scope == "docs"
    assert not [u for u in calls if "/files?" in u]
    cache["owner/app#5"]["sha"] = "older"
    assert scoped({5: files(["src/a.py"])}, cache=cache)["owner/app#5"].change_scope == "code"


def test_off_by_default():
    items = collect(fetch=fetch_with({}), live={"owner/app": ["main"]})
    assert all(i.change_scope is None for i in items.values())


def test_cli_sends_the_scope_and_keeps_the_cache(tmp_path, capsys):
    p = cfg(tmp_path)
    p.write_text(p.read_text().replace('[github]\ntoken_env = "GH_TOKEN"\n',
                                       '[github]\ntoken_env = "GH_TOKEN"\nchange_scope = true\n'))
    post = Poster()
    code = cli.main(["sync", "github", "--config", str(p)], env={"LB_TOKEN": "t", "GH_TOKEN": "g"}, post=post,
                    fetch_json=fetch_with({5: files(["docs/a.md"])}), now=NOW)
    capsys.readouterr()
    assert code == 0
    by = {i["external_id"]: i for i in post.calls[0][1]["items"]}
    assert by["owner/app#5"]["change_scope"] == "docs" and "change_scope" not in by["owner/app#6"]
    assert json.loads((tmp_path / "github-change-scope.json").read_text()) == {
        "owner/app#5": {"scope": "docs", "sha": "m5"}}


def test_cli_without_the_flag_sends_no_scope(tmp_path, capsys):
    post = Poster()
    code = cli.main(["sync", "github", "--config", str(cfg(tmp_path))], env={"LB_TOKEN": "t", "GH_TOKEN": "g"},
                    post=post, fetch_json=fetch_with({5: files(["docs/a.md"])}), now=NOW)
    capsys.readouterr()
    assert code == 0 and all("change_scope" not in i for i in post.calls[0][1]["items"])
    assert not (tmp_path / "github-change-scope.json").exists()
