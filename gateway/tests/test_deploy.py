"""The gateway's deploy job: who can start it, what it refuses, and the order it works in. Cloudflare is played by small stand-ins."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
FLOWS = ROOT / ".github" / "workflows"
sys.path.insert(0, str(ROOT / "gateway" / "scripts"))
from commit_passed import passed  # noqa: E402
from private_config import PUBLIC, load, problem  # noqa: E402

ID = "12345678-1234-1234-1234-123456789abc"
ON_MAIN = "github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'"


def config(**changed) -> dict:
    c = load(PUBLIC.read_text())
    c["d1_databases"][0]["database_id"] = ID
    return {**c, "routes": [{"pattern": "loopboard-gateway.example.com", "custom_domain": True}], **changed}


# --- who can start it ---

def test_a_push_cannot_start_it():
    flow = yaml.safe_load((FLOWS / "deploy-gateway.yml").read_text())
    assert set(flow[True]) == {"workflow_dispatch"}, "`on` has the start by hand and nothing else"
    assert flow[True]["workflow_dispatch"]["inputs"]["mode"]["default"] == "dry-run"
    assert {j["if"] for j in flow["jobs"].values()} == {ON_MAIN}, "and each job refuses another event or branch by itself"
    assert flow["jobs"]["deploy"]["needs"] == ["ready"] and flow["jobs"]["deploy"]["environment"] == "production"


def test_no_other_workflow_deploys_it_and_it_never_deploys_the_board():
    for f in [*FLOWS.glob("*.yml"), *(ROOT / ".woodpecker").glob("*.yml")]:
        if f.name != "deploy-gateway.yml":
            text = f.read_text()
            assert "deploy-gateway" not in text and "GATEWAY_WRANGLER_LOCAL" not in text, f.name
    text = (FLOWS / "deploy-gateway.yml").read_text() + (ROOT / "scripts" / "deploy-gateway-ci.sh").read_text()
    assert "deploy-ci.sh" not in text and "LOOPBOARD_WRANGLER_LOCAL" not in text and "production-deploy" not in text


def runs(*rows):
    """GitHub's answers: (event, sha, jobs) per run."""
    def get(path):
        if "/jobs" in path:
            return {"jobs": [{"name": n, "conclusion": c} for n, c in rows[int(path.split("/")[2])][2].items()]}
        return {"workflow_runs": [{"id": i, "event": e, "head_sha": s} for i, (e, s, _) in enumerate(rows)]}
    return get


@pytest.mark.parametrize(("rows", "ok"), [
    ([], False),
    ([("push", "a", {"test": "success", "acceptance": "success", "deploy": "success"})], True),
    ([("push", "a", {"test": "success", "acceptance": "failure"})], False),
    ([("push", "a", {"test": "success"})], False),
    ([("push", "a", {"test": "success", "acceptance": None})], False),
    ([("push", "b", {"test": "success", "acceptance": "success"})], False),
    ([("pull_request", "a", {"test": "success", "acceptance": "success"})], False),
    ([("push", "a", {"test": "failure"}), ("workflow_dispatch", "a", {"test": "success", "acceptance": "success"})], True)])
def test_only_a_commit_whose_checks_passed(rows, ok):
    assert passed("a", runs(*rows))[0] is ok


def test_ci_still_has_the_jobs_it_asks_for():
    assert {"test", "acceptance"} <= yaml.safe_load((FLOWS / "ci.yml").read_text())["jobs"].keys()


# --- the private config ---

def test_the_config_of_another_worker_is_refused():
    board = load((ROOT / "worker" / "wrangler.jsonc").read_text())
    assert problem(config()) is None
    assert "name" in problem(board)
    assert "database id" in problem(config(d1_databases=load(PUBLIC.read_text())["d1_databases"]))
    assert "one address" in problem(config(routes=[]))
    for address in ("loopboard.example.com", "gateway.loopboard.example.com", "loopboard-gateway.example.com/x", "*.example.com"):
        assert "address" in problem(config(routes=[{"pattern": address, "custom_domain": True}])), address
    assert problem(config(workers_dev=True)).endswith("workers_dev")
    assert problem(config(vars={"X": "secret"})).endswith("vars"), "it names the key, never the value"


# --- the script ---

FAKE_NPX = """#!/usr/bin/env bash
echo "npx $*" >> "$CALLS"
case "$*" in
  *"migrations list"*) echo "${PENDING:-No migrations to apply!}" ;;
  *"time-travel info"*) [ -z "${NO_BOOKMARK:-}" ] || exit 1; echo '{"bookmark": "b-1"}' ;;
esac
"""
FAKE = {"npx": FAKE_NPX, "uv": '#!/usr/bin/env bash\necho "uv $*" >> "$CALLS"\necho "https://loopboard-gateway.example.com"\nexit "${UV_EXIT:-0}"\n',
        "curl": '#!/usr/bin/env bash\necho "curl $*" >> "$CALLS"\nprintf \'%s\\n%s\' "$BODY" "$CODE"\n'}


@pytest.fixture
def deploy(tmp_path):
    for name, text in FAKE.items():
        (tmp_path / name).write_text(text)
        (tmp_path / name).chmod(0o755)
    calls = tmp_path / "calls"

    def _deploy(private=None, **env):
        calls.write_text("")
        r = subprocess.run(["bash", str(ROOT / "scripts" / "deploy-gateway-ci.sh")], capture_output=True, text=True, env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}", "HOME": str(tmp_path), "CALLS": str(calls), "CLOUDFLARE_API_TOKEN": "t-secret",
            "GATEWAY_WRANGLER_LOCAL": json.dumps(private or config()), "LB_LIVE_TRIES": "2", "LB_LIVE_WAIT": "0",
            "BODY": '{"error": "unknown_key"}', "CODE": "401", **env})
        assert not (ROOT / "gateway" / "wrangler.local.jsonc").exists(), "the private config never stays"
        assert "loopboard-gateway.example.com" not in r.stdout + r.stderr, "the log is public"
        assert "t-secret" not in r.stdout + r.stderr and ID not in r.stdout + r.stderr
        return r, [line for line in calls.read_text().splitlines()]
    return _deploy


def steps(calls):
    words = ("migrations list", "time-travel info", "migrations apply", "deploy --dry-run", "pywrangler deploy --config", "curl")
    return [w for c in calls for w in words if w in c]


def test_the_order(deploy):
    r, calls = deploy(PENDING="│ 0001_gateway.sql │")
    assert r.returncode == 0, r.stderr
    assert steps(calls) == ["migrations list", "time-travel info", "migrations apply", "pywrangler deploy --config", "curl"]
    assert '"bookmark": "b-1"' in r.stdout and "live ok" in r.stdout
    assert all("loopboard-gateway" in c for c in calls if "d1" in c)


def test_nothing_pending(deploy):
    r, calls = deploy()
    assert r.returncode == 0 and steps(calls) == ["migrations list", "pywrangler deploy --config", "curl"]


def test_a_dry_run_changes_nothing(deploy):
    r, calls = deploy(PENDING="│ 0001_gateway.sql │", LB_DEPLOY_DRY_RUN="1")
    assert r.returncode == 0 and steps(calls) == ["migrations list", "time-travel info", "deploy --dry-run"]


def test_a_failed_deploy_is_a_failed_run(deploy):
    r, calls = deploy(UV_EXIT="1")
    assert r.returncode != 0 and "curl" not in steps(calls)


def test_no_restore_point_no_migration(deploy):
    r, calls = deploy(PENDING="│ 0001_gateway.sql │", NO_BOOKMARK="1")
    assert r.returncode != 0 and steps(calls) == ["migrations list", "time-travel info"]


def test_the_boards_config_reaches_nothing(deploy):
    r, calls = deploy(private=load((ROOT / "worker" / "wrangler.jsonc").read_text()))
    assert r.returncode != 0 and calls == [] and "refused" in r.stderr


@pytest.mark.parametrize("answer", [{"CODE": "302", "BODY": ""}, {"CODE": "200"}, {"CODE": "401", "BODY": "another worker"}])
def test_the_live_check_wants_the_gateways_own_401(deploy, answer):
    r, calls = deploy(**answer)
    assert r.returncode != 0 and steps(calls).count("curl") == 2
