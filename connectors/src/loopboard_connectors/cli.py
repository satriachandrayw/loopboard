from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import asks, filing_reader, github, github_issues, hermes_threads, kanban, orca, paperclip, routing, switches, wiki
from .client import COUNTS, REFUSED, IngestClient, _urllib_post
from .config import check_url, load_config, resolve_token
from .contract import ConfigError, IngestRejected, SourceError
from .runs import Reporter, Skips


def _emit(obj: dict) -> None:
    print(json.dumps(obj))


def _fail(rep: Reporter, name: str, reason: str) -> None:
    """The run's error line, and the same reason for its report."""
    _emit({"connector": name, "error": reason})
    rep.failed(reason)


def _done(rep: Reporter, summary: dict) -> None:
    """The run's summary line, with how many records it skipped when it did, and its report."""
    if rep.skips:
        summary["skipped"] = len(rep.skips)
    _emit(summary)
    rep.done(summary["collected"])


def _sync_kanban(rep, args, env, post, run_cli) -> int:
    try:
        cfg = load_config(args.config)
        url = cfg.get("loopboard", {}).get("url")
        if not url:
            raise ConfigError("[loopboard] url is not set")
        check_url(url)
        token = None if args.dry_run else resolve_token(cfg, env)
        rep.connect(url, token)
        if args.cli_replay and args.events_db:
            raise ConfigError("--events-db and --cli-replay cannot be combined")
        # Replay mode reads events from the replay files, so [kanban] events_db does not apply there.
        events_db = None if args.cli_replay else (
            args.events_db or cfg.get("kanban", {}).get("events_db") or None)
        if events_db is not None and not isinstance(events_db, str):
            raise ConfigError("[kanban] events_db must be a path string")
        route = routing.router(routing.load_rules(cfg, args.config))
        send_body = body_flag(cfg.get("kanban", {}), "kanban")
        send_progress = progress_flag(cfg.get("kanban", {}), "kanban")
        send_beat = beat_flag(cfg.get("kanban", {}), "kanban")
        send_wait = wait_flag(cfg.get("kanban", {}), "kanban")
        if send_progress and events_db is None:
            raise ConfigError("[kanban] send_progress needs events_db")
        cache = cfg.get("kanban", {}).get("cache", "kanban-cache.json")
        if not isinstance(cache, str) or not cache:
            raise ConfigError("[kanban] cache must be a path string")
        cache = Path(args.config).parent / Path(cache).expanduser()
        lines_since, have = _lines_args(args, send_progress, "kanban")
    except ConfigError as e:
        _fail(rep, "kanban", str(e))
        return 2
    if run_cli is None:
        if args.cli_replay:
            run_cli = kanban.replay_runner(args.cli_replay)
        else:
            # Every configured token var, plus GITHUB_TOKEN as the [github] default when unset.
            names = {cfg.get("loopboard", {}).get("token_env"),
                     cfg.get("github", {}).get("token_env") or "GITHUB_TOKEN"}
            exclude = tuple(n for n in names if n)
            run_cli = lambda argv: kanban.run_cli_subprocess(argv, exclude=exclude)  # noqa: E731
    kcfg = cfg.get("kanban", {})
    human = cfg.get("general", {}).get("human", "owner")
    client = None if args.dry_run else IngestClient(url, token, post=post)
    try:
        got = kanban.read(run_cli, human=human, tenants=kcfg.get("tenants", {}),
                               board=args.board or kcfg.get("board") or None,
                               events_db=events_db, route=route, send_body=send_body,
                               send_progress=send_progress, send_beat=send_beat, send_wait=send_wait, skips=rep.skips,
                          cache=cache, lines_since=lines_since and lines_since // 1000,
                          last_good=client and (lambda: client.last_good("kanban")))
    except IngestRejected as e:
        _fail(rep, "kanban", f"ingest rejected (HTTP {e.status})")
        return 3
    except SourceError as e:
        _fail(rep, "kanban", str(e))
        return 1
    items = got.items
    totals = {k: 0 for k in COUNTS}
    posts = 0
    if items and client:
        try:
            totals = client.send("kanban", items, skips=rep.skips, later=got.later)
        except IngestRejected as e:
            _fail(rep, "kanban", f"ingest rejected (HTTP {e.status})")
            return 3
        posts = client.posts
        got.save(refused=rep.skips.refused)
    _done(rep, {"connector": "kanban", "collected": len(items), **totals, "posts": posts,
           "dry_run": bool(args.dry_run), **({"progress_lines": progress_count(items)} if send_progress else {}),
           **({"beats": beat_count(items)} if send_beat else {}),
           **({"waits": wait_count(items)} if send_wait else {}),
           **({} if lines_since is None else _lines_to_add(got, have))})
    return 0


def _scrub(msg: str, *secrets) -> str:
    for s in secrets:
        if s:
            msg = msg.replace(s, "***")
    return msg


def _sync_github(rep, args, env, post, fetch_json, graphql, now) -> int:
    try:
        cfg = load_config(args.config)
        url = cfg.get("loopboard", {}).get("url")
        if not url:
            raise ConfigError("[loopboard] url is not set")
        check_url(url)
        token = None if args.dry_run else resolve_token(cfg, env)
        rep.connect(url, token)
        gcfg = cfg.get("github", {})
        gname = gcfg.get("token_env")
        if not gname:
            raise ConfigError("[github] token_env is not configured")
        gtoken = env.get(gname)
        if not gtoken:
            raise ConfigError("GitHub token environment variable is not set")
        rep.hide(gtoken)
        repos = gcfg.get("repos", {})
        if not repos:
            raise ConfigError("[github.repos] is empty")
        agents = gcfg.get("agents", {})
        live = gcfg.get("live_branches", {})
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in repos.items()):
            raise ConfigError("[github.repos] values must be strings")
        if not all(isinstance(v, str) for v in agents.values()):
            raise ConfigError("[github.agents] values must be strings")
        if not all(isinstance(v, list) and all(isinstance(b, str) for b in v) for v in live.values()):
            raise ConfigError("[github.live_branches] values must be lists of strings")
        lookback = gcfg.get("lookback_days", 14)
        if not isinstance(lookback, int) or isinstance(lookback, bool) or lookback < 1:
            raise ConfigError("[github] lookback_days must be a positive integer")
        hints = gcfg.get("filing_hints", False)
        if not isinstance(hints, bool):
            raise ConfigError("[github] filing_hints must be true or false")
        send_labels = labels_flag(gcfg)
        send_body = body_flag(gcfg, "github")
        track = switch(gcfg, "github", "not_live")  # GitHub issue #119; only once the Worker that accepts `release` is live
        development = gcfg.get("development_branches", {})
        if not isinstance(development, dict) or not all(isinstance(v, list) and all(isinstance(b, str) for b in v) for v in development.values()):
            raise ConfigError("[github.development_branches] values must be lists of strings")
        # GitHub issue #136; only once the Worker that accepts `switches` is live
        listed = switches.lists(gcfg, repos=repos, live=live, development=development) if switch(gcfg, "github", "switches") else None
        scope_path = scope_cache_path(gcfg, args.config)
        route = routing.router(routing.load_rules(cfg, args.config))
    except ConfigError as e:
        _fail(rep, "github", str(e))
        return 2
    scope_cache = _read_scope_cache(scope_path) if scope_path else None
    if fetch_json is None:
        fetch_json = github.default_fetch_json(gtoken)
        graphql = graphql or github.default_graphql(gtoken)
    human = cfg.get("general", {}).get("human", "owner")
    client = None if args.dry_run else IngestClient(url, token, post=post)
    held = None
    if track:
        try:
            held = client.held("github") if client else set()
        except IngestRejected as e:
            _fail(rep, "github", f"ingest rejected (HTTP {e.status})")
            return 3
        if held is None:
            _fail(rep, "github", "[github] not_live needs a newer Loopboard: deploy it first, or set not_live to false")
            return 2
    try:
        items = github.collect(fetch_json, repos=repos, human=human, agent_logins=agents,
                               live_branches=live, lookback_days=lookback,
                               now=int(time.time()) if now is None else now, filing_hints=hints,
                               send_labels=send_labels, route=route, scope_cache=scope_cache, send_body=send_body,
                               skips=rep.skips, graphql=graphql, held=held, development=development)
    except SourceError as e:
        _fail(rep, "github", _scrub(str(e), token, gtoken))
        return 1
    if scope_path and not args.dry_run:
        _write_scope_cache(scope_path, scope_cache)
    totals = {k: 0 for k in COUNTS}
    posts = 0
    if items and client:
        try:
            totals = client.send("github", items, skips=rep.skips)
        except IngestRejected as e:
            _fail(rep, "github", f"ingest rejected (HTTP {e.status})")
            return 3
        posts = client.posts
    more = {}
    if listed is not None:  # after the pull requests, so that nothing about a list can hold them back
        more = {"switch_lists": _sync_switches(rep, client, fetch_json, listed)}
        posts = client.posts if client else 0
    _done(rep, {"connector": "github", "collected": len(items), **totals, **more, "posts": posts,
           "dry_run": bool(args.dry_run)})
    return 0


def _sync_switches(rep, client, fetch_json, listed: dict) -> int:
    """Read and send each repo's switches; returns how many lists were read. What goes wrong is a skipped record of the run."""
    reports = switches.collect(fetch_json, listed)
    for r in reports:
        if r.get("problem"):
            rep.skips.add(f"{r['repo']} list of switches", r["problem"])
    if client:
        refused = Skips()
        try:
            client.send_switches("github", reports, repos=list(listed), skips=refused)
        except IngestRejected as e:
            refused.reasons.setdefault("list of switches", f"not stored by Loopboard (HTTP {e.status})")
        for name, reason in refused.reasons.items():
            rep.skips.add(name, reason)
    return sum(r["state"] == "read" for r in reports)


def scope_cache_path(gcfg: dict, config_path) -> Path | None:
    """`[github] change_scope`: send what each merged, not yet live PR changes (GitHub issue #46). Off by default;
    switch it on only once the Worker that accepts `change_scope` is live (it refuses unknown item fields).
    `change_scope_cache` (default `github-change-scope.json` beside the config) keeps each PR's answer by merge
    commit, so its file list is read once."""
    v = gcfg.get("change_scope", False)
    if not isinstance(v, bool):
        raise ConfigError("[github] change_scope must be true or false")
    if not v:
        return None
    name = gcfg.get("change_scope_cache", "github-change-scope.json")
    if not isinstance(name, str) or not name:
        raise ConfigError("[github] change_scope_cache must be a file path")
    p = Path(name).expanduser()
    return p if p.is_absolute() else Path(config_path).expanduser().resolve().parent / p


def _read_scope_cache(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}  # none yet, or unreadable: each PR's list is read again
    return data if isinstance(data, dict) else {}


def _write_scope_cache(path: Path, cache: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(cache, sort_keys=True))
    tmp.replace(path)


def labels_flag(gcfg: dict) -> bool:
    """`[github] labels`: send the source's labels (docs/design-filing-format.md). Off by default; switch it on
    only once the Worker that accepts `labels` is live (it refuses unknown item fields)."""
    v = gcfg.get("labels", False)
    if not isinstance(v, bool):
        raise ConfigError("[github] labels must be true or false")
    return v


def body_flag(section: dict, name: str) -> bool:
    """`send_body` in a connector's section (`[kanban]`, `[github]`, `[github.issues]`, `[paperclip]`): send the
    source's body (docs/design-source-text.md). Off by default; switch it on only once the Worker that accepts `body` is
    live (it refuses unknown item fields)."""
    return switch(section, name, "send_body")


def progress_count(items) -> int:
    return sum(len(i.progress or ()) for i in items)


def progress_flag(section: dict, name: str) -> bool:
    """`send_progress` in `[orca]` or `[kanban]`: send the runner's progress lines (docs/design-task-page-f.md,
    Part A). Off by default; switch it on only once the Worker that accepts `progress` is live."""
    return switch(section, name, "send_progress")


def beat_count(items) -> int:
    return sum(1 for i in items if i.beat_at)


def beat_flag(section: dict, name: str) -> bool:
    """`send_beat` in `[orca]` or `[kanban]`: send each agent run's heartbeat (docs/design-task-page-f.md § The
    heartbeat marker). Off by default; switch it on only once the Worker that accepts `beat_at` is live."""
    return switch(section, name, "send_beat")


def wait_count(items) -> int:
    return sum(1 for i in items if i.wait is not None)


def wait_flag(section: dict, name: str) -> bool:
    """`send_wait` in `[orca]` or `[kanban]`: send each waiting item's next wake (GitHub issue #7,
    docs/design-waiting-label.md). Off by default; switch it on only once the Worker that accepts `wait` is live."""
    return switch(section, name, "send_wait")


def own_flag(section: dict) -> bool:
    """`[orca] send_own_comments`: also send the owner's own comments and answers on an item as his lines (GitHub
    issue #9). Off by default; it needs `send_progress`, and the Worker that takes 10 lines per item."""
    return switch(section, "orca", "send_own_comments")


def answers_flag(section: dict) -> bool:
    """`[orca] send_answers`: also send the owner's answers to an item's coded questions as `decision_answers`, so the
    Worker answers those decisions on the board (loopboard#58). Off by default; it needs `send_own_comments`, and
    switch it on only once the Worker that accepts `decision_answers` is live (it refuses unknown item fields)."""
    return switch(section, "orca", "send_answers")


def chat_flag(section: dict) -> bool:
    """`[orca] send_chat`: also send each item's own Orca chat (one no other item shares) as `own_chat`, so the Worker
    links a decision asked in that chat to the item's task (LOOPBOARD-181). Off by default; switch it on only once
    the Worker that accepts `own_chat` is live (it refuses unknown item fields)."""
    return switch(section, "orca", "send_chat")


def uncoded_flag(section: dict) -> bool:
    """`[orca] send_uncoded`: also send an item's questions without a code as `uncoded_asks` (loopboard#108). Off by default; it
    needs `send_answers`; switch it on only once the Worker that accepts them is live (it refuses unknown item fields)."""
    return switch(section, "orca", "send_uncoded")


def switch(section: dict, name: str, key: str) -> bool:
    v = section.get(key, False)
    if not isinstance(v, bool):
        raise ConfigError(f"[{name}] {key} must be true or false")
    return v


_WAITING = re.compile(r"^(agent|human|source):[A-Za-z0-9._-]{1,64}$")


def _sync_github_issues(rep, args, env, post, graphql, now) -> int:
    name = "github-issues"
    try:
        cfg = load_config(args.config)
        url = cfg.get("loopboard", {}).get("url")
        if not url:
            raise ConfigError("[loopboard] url is not set")
        check_url(url)
        gcfg = cfg.get("github", {})
        icfg = gcfg.get("issues", {})
        token = None
        if not args.dry_run:  # the leg's own ingest token, bound to source github-issues
            tname = icfg.get("token_env")
            if not tname:
                raise ConfigError("[github.issues] token_env is not configured")
            token = env.get(tname)
            if not token:
                raise ConfigError("[github.issues] token environment variable is not set")
            rep.connect(url, token)
        gname = gcfg.get("token_env")
        if not gname:
            raise ConfigError("[github] token_env is not configured")
        gtoken = env.get(gname)
        if not gtoken:
            raise ConfigError("GitHub token environment variable is not set")
        rep.hide(gtoken)
        repos = gcfg.get("repos", {})
        if not repos:
            raise ConfigError("[github.repos] is empty")
        agents = gcfg.get("agents", {})
        if not all(isinstance(k, str) and _REPO.match(k) and isinstance(v, str) for k, v in repos.items()):
            raise ConfigError("[github.repos] values must be strings")
        if not all(isinstance(v, str) for v in agents.values()):
            raise ConfigError("[github.agents] values must be strings")
        lookback = args.lookback_days if args.lookback_days is not None else icfg.get("lookback_days", 14)
        if not isinstance(lookback, int) or isinstance(lookback, bool) or lookback < 1:
            raise ConfigError("[github.issues] lookback_days must be a positive integer")
        human = cfg.get("general", {}).get("human", "owner")
        waiting = icfg.get("triage_waiting_on", f"human:{human}")
        if not isinstance(waiting, str) or not _WAITING.match(waiting):
            raise ConfigError("[github.issues] triage_waiting_on must look like human:<name>, agent:<name> "
                              "or source:<name>")
        needs_info = icfg.get("needs_info_waiting_on")
        if needs_info is not None and (not isinstance(needs_info, str) or not _WAITING.match(needs_info)):
            raise ConfigError("[github.issues] needs_info_waiting_on must look like human:<name>, agent:<name> "
                              "or source:<name>")
        by_project = icfg.get("triage_by_project", {})
        if not isinstance(by_project, dict) or not all(
                isinstance(v, str) and _WAITING.match(v) for v in by_project.values()):
            raise ConfigError("[github.issues.triage_by_project] values must look like human:<name>, "
                              "agent:<name> or source:<name>")
        send_labels = labels_flag(gcfg)
        send_body = body_flag(icfg, "github.issues")
        route = routing.router(routing.load_rules(cfg, args.config))
    except ConfigError as e:
        _fail(rep, name, str(e))
        return 2
    if graphql is None:
        graphql = github.default_graphql(gtoken)
    try:
        items = github_issues.collect(graphql, repos=repos, human=human, agent_logins=agents,
                                      lookback_days=lookback, triage_waiting_on=waiting,
                                      triage_by_project=by_project, needs_info_waiting_on=needs_info,
                                      now=int(time.time()) if now is None else now, send_labels=send_labels,
                                      route=route, send_body=send_body, skips=rep.skips)
    except SourceError as e:
        _fail(rep, name, _scrub(str(e), token, gtoken))
        return 1
    extra = {"open": sum(not (i.raw_status or "").startswith("closed:") for i in items),
             "own_task": sum(bool(i.own_task) for i in items),
             "claims": sum(len(i.claims or ()) for i in items)}
    totals = {k: 0 for k in COUNTS}
    posts = 0
    if items and not args.dry_run:
        client = IngestClient(url, token, post=post)
        try:
            totals = client.send(github_issues.SOURCE, items, skips=rep.skips)
        except IngestRejected as e:
            _fail(rep, name, f"ingest rejected (HTTP {e.status})")
            return 3
        posts = client.posts
    _done(rep, {"connector": name, "collected": len(items), **extra, **totals, "posts": posts,
           "dry_run": bool(args.dry_run)})
    return 0


_SOURCE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
_PROJECT = re.compile(r"^[A-Z][A-Z0-9]{1,9}$")


def _asks_config(cfg: dict, config_path) -> tuple[Path, str, dict, str, tuple]:
    acfg = cfg.get("asks", {})
    file = acfg.get("file")
    if not isinstance(file, str) or not file:
        raise ConfigError("[asks] file is not set")
    path = Path(file).expanduser()
    if not path.is_absolute():
        path = Path(config_path).parent / path
    source = acfg.get("source", "asks")
    if not isinstance(source, str) or not _SOURCE.match(source):
        raise ConfigError("[asks] source must look like a source name (lowercase, 2-32 chars)")
    default = acfg.get("default_project")
    if not isinstance(default, str) or not _PROJECT.match(default):
        raise ConfigError("[asks] default_project must be a project key")
    projects = acfg.get("projects", {})
    if not isinstance(projects, dict) or not all(
            isinstance(k, str) and isinstance(v, str) and _PROJECT.match(v) for k, v in projects.items()):
        raise ConfigError("[asks.projects] values must be project keys")
    return path, source, projects, default, asks.parse_places(acfg.get("places", []))


def _sync_asks(rep, args, env, post) -> int:
    try:
        cfg = load_config(args.config)
        url = cfg.get("loopboard", {}).get("url")
        if not url:
            raise ConfigError("[loopboard] url is not set")
        check_url(url)
        token = None if args.dry_run else resolve_token(cfg, env)
        rep.connect(url, token)
        path, source, projects, default, places = _asks_config(cfg, args.config)
        route = routing.router(routing.load_rules(cfg, args.config))
    except ConfigError as e:
        _fail(rep, "asks", str(e))
        return 2
    human = cfg.get("general", {}).get("human", "owner")
    try:
        items = asks.collect(path, source=source, human=human, projects=projects, default_project=default,
                             route=route, skips=rep.skips, places=places)
    except SourceError as e:
        _fail(rep, "asks", str(e))
        return 1
    totals = {k: 0 for k in COUNTS}
    posts = 0
    if items and not args.dry_run:
        client = IngestClient(url, token, post=post)
        try:
            totals = client.send(source, items, skips=rep.skips)
        except IngestRejected as e:
            _fail(rep, "asks", f"ingest rejected (HTTP {e.status})")
            return 3
        posts = client.posts
    _done(rep, {"connector": "asks", "collected": len(items), **totals, "posts": posts,
           "dry_run": bool(args.dry_run)})
    return 0


def _wiki_config(cfg: dict, config_path) -> tuple[Path, str, str, dict]:
    wcfg = cfg.get("wiki", {})
    folder = wcfg.get("path")
    if not isinstance(folder, str) or not folder:
        raise ConfigError("[wiki] path is not set")
    root = Path(folder).expanduser()
    if not root.is_absolute():
        root = Path(config_path).parent / root
    source = wcfg.get("source", "wiki")
    if not isinstance(source, str) or not _SOURCE.match(source):
        raise ConfigError("[wiki] source must look like a source name (lowercase, 2-32 chars)")
    hubs_dir = wcfg.get("hubs_dir", "projects")
    if not isinstance(hubs_dir, str) or not hubs_dir or ".." in hubs_dir.split("/"):
        raise ConfigError("[wiki] hubs_dir must be a folder inside the wiki")
    projects = wcfg.get("projects")
    if not isinstance(projects, dict) or not projects or not all(
            isinstance(k, str) and k and isinstance(v, str) and _PROJECT.match(v) for k, v in projects.items()):
        raise ConfigError("[wiki.projects] must map hub note names to project keys")
    return root, source, hubs_dir, projects


def _sync_wiki(rep, args, env, post) -> int:
    try:
        cfg = load_config(args.config)
        url = cfg.get("loopboard", {}).get("url")
        if not url:
            raise ConfigError("[loopboard] url is not set")
        check_url(url)
        token = None if args.dry_run else resolve_token(cfg, env)
        rep.connect(url, token)
        root, source, hubs_dir, projects = _wiki_config(cfg, args.config)
        contexts = wiki.collect(root, projects, hubs_dir=hubs_dir, skips=rep.skips)
    except ConfigError as e:
        _fail(rep, "wiki", str(e))
        return 2
    except SourceError as e:
        _fail(rep, "wiki", str(e))
        return 1
    stored, posts = 0, 0
    if contexts and not args.dry_run:
        client = IngestClient(url, token, post=post)
        try:
            stored = client.send_contexts(source, contexts, skips=rep.skips)
        except IngestRejected as e:
            _fail(rep, "wiki", f"ingest rejected (HTTP {e.status})")
            return 3
        posts = client.posts
    _done(rep, {"connector": "wiki", "collected": len(contexts),
           "with_topics": sum(1 for c in contexts if c["topics"]),
           "topics": sum(len(c["topics"]) for c in contexts),
           "no_hub": [c["project_key"] for c in contexts if c["hub"] is None],
           "contexts": stored, "posts": posts, "dry_run": bool(args.dry_run)})
    return 0


_REPO = re.compile(r"^[\w.-]+/[\w.-]+$")


def _orca_config(cfg: dict, config_path, args) -> dict:
    ocfg = cfg.get("orca", {})
    bot = ocfg.get("bot")
    if not isinstance(bot, str) or not bot.strip():
        raise ConfigError("[orca] bot is not set")
    prefix = ocfg.get("id_prefix") or orca.slug(bot)
    if not isinstance(prefix, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,31}", prefix):
        raise ConfigError("[orca] id_prefix must be lowercase letters, digits, '.', '_' or '-'")
    binary = ocfg.get("cli", "orca")
    if not isinstance(binary, str) or not binary:
        raise ConfigError("[orca] cli must be a path string")
    closed = args.closed_days if args.closed_days is not None else ocfg.get("closed_days", 30)
    if not isinstance(closed, int) or isinstance(closed, bool) or closed < 0:
        raise ConfigError("[orca] closed_days must be 0 or a positive integer")

    def path(v):
        p = Path(v).expanduser()
        return p if p.is_absolute() else Path(config_path).parent / p
    # The repo map: [github.repos] of the repos_from file, else of this file; then [orca.repos].
    base = load_config(path(ocfg["repos_from"])) if ocfg.get("repos_from") else cfg
    # Routing rules: this file's own, else those of the repos_from file (it owns the repo map).
    rules = routing.load_rules(cfg, config_path)
    if not rules and base is not cfg:
        rules = routing.load_rules(base, path(ocfg["repos_from"]))
    repos: dict = dict(base.get("github", {}).get("repos", {}))
    repos.update(ocfg.get("repos", {}))
    if not all(isinstance(k, str) and _REPO.match(k) and isinstance(v, str) and _PROJECT.match(v)
               for k, v in repos.items()):
        raise ConfigError("[orca.repos] (and the repos_from map) must map owner/repo to project keys")
    aliases = ocfg.get("repo_aliases", {})
    if not all(isinstance(k, str) and isinstance(v, str) and _REPO.match(k) and _REPO.match(v)
               for k, v in aliases.items()):
        raise ConfigError("[orca.repo_aliases] must map owner/repo to owner/repo")
    cache = ocfg.get("cache")
    progress = progress_flag(ocfg, "orca")
    own = own_flag(ocfg)
    if own and not progress:
        raise ConfigError("[orca] send_own_comments needs send_progress = true")
    answers = answers_flag(ocfg)
    if answers and not own:
        raise ConfigError("[orca] send_answers needs send_own_comments = true")
    uncoded = uncoded_flag(ocfg)
    if uncoded and not answers:
        raise ConfigError("[orca] send_uncoded needs send_answers = true")
    return {"bot": bot, "prefix": prefix, "cli": binary, "closed_days": closed, "repos": repos,
            "aliases": aliases, "cache": path(cache) if cache else None, "route": routing.router(rules),
            "progress": progress, "beat": beat_flag(ocfg, "orca"),
            "wait": wait_flag(ocfg, "orca"), "own": own, "answers": answers, "chat": chat_flag(ocfg), "uncoded": uncoded}


def _moment(text: str | None, name: str) -> int | None:
    """A day or a time as ms since 1970; without an offset it is UTC."""
    if text is None:
        return None
    try:
        at = datetime.fromisoformat(text)
    except ValueError:
        raise ConfigError(f"{name} must be a day or a time, such as 2026-12-21") from None
    return int((at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp() * 1000)


def _on_board(path: str | None) -> set | None:
    """The lines the board has, as (external id, ref): a JSON list of {"external_id", "ref"}, from a read of its database."""
    if path is None:
        return None
    try:
        return {(r["external_id"], r["ref"]) for r in json.loads(Path(path).read_text())}
    except (OSError, ValueError, KeyError, TypeError):
        raise ConfigError("--on-board must be a JSON list of {external_id, ref}") from None


def _lines_args(args, progress: bool, name: str) -> tuple[int | None, set | None]:
    """`--lines-since` in ms and the lines of `--on-board`."""
    lines_since = _moment(args.lines_since, "--lines-since")
    if args.on_board and lines_since is None:
        raise ConfigError("--on-board goes with --lines-since")
    if lines_since is not None and not progress:
        raise ConfigError(f"--lines-since needs [{name}] send_progress = true")
    return lines_since, _on_board(args.on_board)


def _lines_to_add(got, have: set | None) -> dict:
    """What `--lines-since` sends per item, or, with the lines the board has, what it would add."""
    sent = {(it.external_id, ln["ref"]) for rows in [got.items, *got.later] for it in rows if it.own_task or it.source == "kanban" for ln in it.progress or ()}
    count = Counter(ext for ext, _ in sent - (have or set()))
    return {"lines_sent" if have is None else "lines_to_add": {"total": sum(count.values()), "items": dict(sorted(count.items()))}}


def _sync_orca(rep, args, env, post, run_cli, now) -> int:
    try:
        cfg = load_config(args.config)
        url = cfg.get("loopboard", {}).get("url")
        if not url:
            raise ConfigError("[loopboard] url is not set")
        check_url(url)
        token = None if args.dry_run else resolve_token(cfg, env)
        rep.connect(url, token)
        o = _orca_config(cfg, args.config, args)
    except ConfigError as e:
        _fail(rep, "orca", str(e))
        return 2
    if run_cli is None:
        if args.cli_replay:
            run_cli = orca.replay_runner(args.cli_replay)
        else:
            names = {cfg.get("loopboard", {}).get("token_env"), "GITHUB_TOKEN"}
            exclude = tuple(n for n in names if n)
            run_cli = lambda argv: orca.run_cli_subprocess(argv, exclude=exclude)  # noqa: E731
    human = cfg.get("general", {}).get("human", "owner")
    try:
        lines_since, have = _lines_args(args, o["progress"], "orca")
    except ConfigError as e:
        _fail(rep, "orca", str(e))
        return 2
    client = None if args.dry_run else IngestClient(url, token, post=post)
    try:
        got = orca.read(run_cli, cli=o["cli"], bot=o["bot"], prefix=o["prefix"], human=human,
                             repos=o["repos"], aliases=o["aliases"], cache=o["cache"],
                             closed_days=o["closed_days"], now=int(time.time()) if now is None else now,
                             route=o["route"], progress=o["progress"], beat=o["beat"], wait=o["wait"],
                             own=o["own"], answers=o["answers"], chat=o["chat"], uncoded=o["uncoded"], board=url, skips=rep.skips,
                             lines_since=lines_since, ask_board=client and (lambda: client.ask("orca")))
    except IngestRejected as e:
        _fail(rep, "orca", f"ingest rejected (HTTP {e.status})")
        return 3
    except SourceError as e:
        _fail(rep, "orca", _scrub(str(e), token))
        return 1
    items = got.items
    own = [i for i in items if i.own_task]
    extra = {"items": len(own), "workers": len(items) - len(own),
             "unfiled": [i.external_id for i in own if i.project_key is None],
             **({"progress_lines": progress_count(items)} if o["progress"] else {}),
             **({"beats": beat_count(items)} if o["beat"] else {}),
             **({"waits": wait_count(items)} if o["wait"] else {}),
             **({"own_lines": sum(1 for i in items for ln in i.progress or () if ln["by"].startswith("human:"))}
                if o["own"] else {}),
             **({} if lines_since is None else _lines_to_add(got, have))}
    totals = {k: 0 for k in COUNTS}
    posts = 0
    if items and client:
        try:
            totals = client.send("orca", items, skips=rep.skips, later=got.later)
        except IngestRejected as e:
            # A request it refuses may name something an older Worker does not know: leave that out of the next run.
            got.save(arrived=False, on_task=None if e.status == REFUSED else got.on_task)
            _fail(rep, "orca", f"ingest rejected (HTTP {e.status})")
            return 3
        posts = client.posts
        got.save(refused=rep.skips.refused, on_task=client.on_task)
    elif client:
        got.save(on_task=got.on_task)
    _done(rep, {"connector": "orca", "collected": len(items), **extra, **totals, "posts": posts,
           "dry_run": bool(args.dry_run)})
    return 0


def _sync_hermes_threads(rep, args, env, post, now) -> int:
    try:
        cfg = load_config(args.config)
        url = cfg.get("loopboard", {}).get("url")
        if not url:
            raise ConfigError("[loopboard] url is not set")
        check_url(url)
        token = None if args.dry_run else resolve_token(cfg, env)
        rep.connect(url, token)
        hcfg = cfg.get("hermes_threads", {})
        paths = {}
        for key in ("signals_file", "state_file"):
            v = hcfg.get(key)
            if not isinstance(v, str) or not v.strip():
                raise ConfigError(f"[hermes_threads] {key} is not set")
            p = Path(v).expanduser()
            paths[key] = p if p.is_absolute() else Path(args.config).parent / p
        project = hcfg.get("project_key")
        if not isinstance(project, str) or not project.strip():
            raise ConfigError("[hermes_threads] project_key is not set")
        threshold = hcfg.get("consecutive_runs", 2)
        if not isinstance(threshold, int) or isinstance(threshold, bool) or threshold < 1:
            raise ConfigError("[hermes_threads] consecutive_runs must be a positive integer")
        # The standing task (#43): the task the follow-ups that name no task go on. Named here, the standing row
        # joins it; unset, the Worker makes one task of its own for the row, once.
        standing_task = hcfg.get("standing_task")
        if standing_task is not None and not (isinstance(standing_task, str)
                                              and re.fullmatch(r"[A-Z][A-Z0-9]{1,9}-[0-9]+", standing_task)):
            raise ConfigError("[hermes_threads] standing_task must be a task key")
        standing_title = hcfg.get("standing_title")
        if standing_title is not None and not (isinstance(standing_title, str) and standing_title.strip()):
            raise ConfigError("[hermes_threads] standing_title must be text")
    except ConfigError as e:
        _fail(rep, "hermes-threads", str(e))
        return 2
    human = cfg.get("general", {}).get("human", "owner")
    try:
        run = hermes_threads.collect_run(
            paths["signals_file"], paths["state_file"], human=human, project_key=project,
            threshold=threshold, now=int(time.time()) if now is None else now,
            write_state=not args.dry_run, standing_task=standing_task, standing_title=standing_title,
            skips=rep.skips)
    except SourceError as e:
        _fail(rep, "hermes-threads", _scrub(str(e), token))
        return 1
    totals = {k: 0 for k in COUNTS}
    posts = 0
    if not args.dry_run:
        client = IngestClient(url, token, post=post)
        try:
            totals = client.send("hermes-threads", run.items, lead=run.standing, still_open=run.still_open,
                                 skips=rep.skips)
        except IngestRejected as e:
            _fail(rep, "hermes-threads", f"ingest rejected (HTTP {e.status})")
            return 3
        posts = client.posts
    _done(rep, {"connector": "hermes-threads", "collected": len(run.items), "full_listing": run.still_open is not None,
           **totals, "posts": posts, "dry_run": bool(args.dry_run)})
    return 0


_UUID = re.compile(paperclip.UUID)


def _paperclip_config(cfg: dict, config_path) -> dict:
    pcfg = cfg.get("paperclip", {})
    url = pcfg.get("url")
    if not isinstance(url, str) or not url:
        raise ConfigError("[paperclip] url is not set")
    paperclip.check_base_url(url)
    key_env = pcfg.get("key_env")
    if not isinstance(key_env, str) or not key_env:
        raise ConfigError("[paperclip] key_env is not configured")
    state = pcfg.get("state")
    if not isinstance(state, str) or not state:
        raise ConfigError("[paperclip] state is not set")
    state_path = Path(state).expanduser()
    if not state_path.is_absolute():
        state_path = Path(config_path).parent / state_path
    scope = pcfg.get("scope", "non_routine")
    if scope not in ("non_routine", "v1"):
        raise ConfigError("[paperclip] scope must be non_routine or v1")
    issue_url = pcfg.get("issue_url")
    if issue_url is not None and (not isinstance(issue_url, str) or "{identifier}" not in issue_url
                                  or not issue_url.startswith(("https://", "http://"))):
        raise ConfigError("[paperclip] issue_url must contain {identifier}")
    approval_url = pcfg.get("approval_url")
    if approval_url is not None and (not isinstance(approval_url, str) or "{id}" not in approval_url
                                     or not approval_url.startswith(("https://", "http://"))):
        raise ConfigError("[paperclip] approval_url must contain {id}")
    extra = pcfg.get("extra", [])
    if not isinstance(extra, list) or not all(isinstance(x, str) for x in extra):
        raise ConfigError("[paperclip] extra must be a list of identifiers")
    closed = pcfg.get("closed_days", 14)
    if not isinstance(closed, int) or isinstance(closed, bool) or closed < 0:
        raise ConfigError("[paperclip] closed_days must be 0 or a positive integer")
    companies = pcfg.get("companies", {})
    if not isinstance(companies, dict) or not all(
            isinstance(k, str) and _UUID.fullmatch(k) and isinstance(v, str) and _PROJECT.match(v)
            for k, v in companies.items()):
        raise ConfigError("[paperclip.companies] must map lowercase company ids to project keys")
    projects = pcfg.get("projects", {})
    if not isinstance(projects, dict) or not all(
            isinstance(k, str) and _UUID.fullmatch(k) and isinstance(v, str) and _PROJECT.match(v)
            for k, v in projects.items()):
        raise ConfigError("[paperclip.projects] must map lowercase Paperclip project ids to project keys")
    only = pcfg.get("project_only", [])
    if not isinstance(only, list) or not all(isinstance(x, str) and _UUID.fullmatch(x) for x in only):
        raise ConfigError("[paperclip] project_only must be a list of lowercase company ids")
    if set(only) & companies.keys():
        raise ConfigError("[paperclip] a project_only company must not be in [paperclip.companies] too")
    if only and not projects:
        raise ConfigError("[paperclip] project_only needs [paperclip.projects]")
    users = pcfg.get("human_users", [])
    if not isinstance(users, list) or not all(isinstance(x, str) and x for x in users):
        raise ConfigError("[paperclip] human_users must be a list of Paperclip user ids")
    return {"url": url, "key_env": key_env, "state": state_path, "scope": scope, "issue_url": issue_url,
            "questions": switch(pcfg, "paperclip", "questions"), "human_users": users,
            "answers": switch(pcfg, "paperclip", "answers"),
            "approval_url": approval_url, "extra": extra, "closed_days": closed, "companies": companies,
            "projects": projects, "project_only": only, "send_body": body_flag(pcfg, "paperclip")}


def _sync_paperclip(rep, args, env, post, get, now) -> int:
    name = paperclip.SOURCE
    key = None
    try:
        cfg = load_config(args.config)
        url = cfg.get("loopboard", {}).get("url")
        if not url:
            raise ConfigError("[loopboard] url is not set")
        check_url(url)
        token = None if args.dry_run else resolve_token(cfg, env)
        rep.connect(url, token)
        p = _paperclip_config(cfg, args.config)
        if get is None:
            if args.replay:
                get = paperclip.replay_getter(args.replay)
            else:
                key = env.get(p["key_env"])
                if not key:
                    raise ConfigError("Paperclip key environment variable is not set")
                rep.hide(key)
                get = paperclip.http_getter(p["url"], key)
    except ConfigError as e:
        _fail(rep, name, str(e))
        return 2
    human = cfg.get("general", {}).get("human", "owner")
    try:
        state = paperclip.load_state(p["state"])
        r = paperclip.collect(get, companies=p["companies"], human=human, scope=p["scope"], extra=p["extra"],
                              issue_url=p["issue_url"], approval_url=p["approval_url"],
                              closed_days=p["closed_days"], state=state, projects=p["projects"],
                              project_only=p["project_only"],
                              send_body=p["send_body"], questions=p["questions"], human_users=p["human_users"],
                              answers=p["answers"], now=int(time.time()) if now is None else now, skips=rep.skips)
    except SourceError as e:
        _fail(rep, name, _scrub(str(e), token, key, env.get(p["key_env"])))
        return 1
    asks_ = [i for i in r.items if i.question is not None]
    by_status: dict = {}
    by_project: dict = {}
    for i in r.items:
        by_status[i.status_category] = by_status.get(i.status_category, 0) + 1
        by_project[i.project_key] = by_project.get(i.project_key, 0) + 1
    extra = {"issues": len(r.items) - len(asks_), "approvals": len(asks_), "by_status": by_status,
             "by_project": by_project, "activity_rows": r.stats["activity_rows"],
             "backfilled": r.stats["backfilled"], "new_issues_per_day": r.stats["new_issues_per_day"],
             "gap": r.gap, "gap_projects": r.stats["gap_companies"],
             **({"left_out": r.stats["left_out"]} if p["project_only"] else {}),
             **({"texts": r.stats["texts"]} if p["send_body"] else {}),
             **({k: r.stats[k] for k in ("cards", "assigned", "card_reads_failed", "status_corrected")} if p["questions"] else {})}
    totals = {k: 0 for k in COUNTS}
    posts = 0
    if r.items and not args.dry_run:
        client = IngestClient(url, token, post=post)
        try:
            totals = client.send(name, r.items, skips=rep.skips)
        except IngestRejected as e:
            _fail(rep, name, f"ingest rejected (HTTP {e.status})")
            return 3
        posts = client.posts
    if not args.dry_run:
        paperclip.keep_refused(r.state, state, rep.skips.refused)
        paperclip.save_state(p["state"], r.state)
    _done(rep, {"connector": name, "collected": len(r.items), **extra, **totals, "posts": posts,
           "dry_run": bool(args.dry_run)})
    return 4 if r.gap else 0


def _report(args, env, post) -> int:
    """`loopboard report`: what the scheduler knows and a connector cannot say, because it never started."""
    try:
        cfg = load_config(args.config)
        url = cfg.get("loopboard", {}).get("url")
        if not url:
            raise ConfigError("[loopboard] url is not set")
        check_url(url)
        token_env = cfg.get("github", {}).get("issues", {}).get("token_env") if args.connector == "github-issues" else None
        token = resolve_token({"loopboard": {"token_env": token_env}} if token_env else cfg, env)
    except ConfigError as e:
        _emit({"connector": args.connector, "error": str(e)})
        return 2
    rep = Reporter(env, post=post)
    rep.connect(url, token)
    if args.off:
        rep.off()
    elif args.unchanged:
        rep.unchanged()
    else:
        rep.failed(args.failed)
    sent = rep.send()
    _emit({"connector": args.connector, "report": rep.run["outcome"], "sent": sent})
    return 0 if sent else 3


def _read_filing(args, env, post, claude) -> int:
    """`loopboard read`: one run of the filing reader (docs/design-filing-reader.md). Its token reads and writes, so it is not
    a connector's: those only send."""
    try:
        cfg = load_config(args.config)
        url = cfg.get("loopboard", {}).get("url")
        if not url:
            raise ConfigError("[loopboard] url is not set")
        check_url(url)
        token = resolve_token(cfg, env)
        s = filing_reader.settings(cfg, args.config)
    except ConfigError as e:
        _emit({"reader": "error", "error": str(e)})
        return 2
    lock = filing_reader.locked(Path(args.config).with_suffix(".lock"))
    if lock is None:
        _emit({"reader": "skipped", "why": "another run is still reading"})
        return 0
    claude = claude or filing_reader.Claude(s["claude"], s["model"], env=env)
    try:
        out = filing_reader.run(filing_reader.board(url, token, send=post), claude, s["notes"], most=args.most or s["most"])
    except (SourceError, IngestRejected) as e:
        _emit({"reader": "error", "error": _scrub(str(e), token), "used": getattr(claude, "used", None)})
        return 1
    finally:
        lock.close()
    _emit({"reader": "done", **out, "used": getattr(claude, "used", None)})
    return 0


def main(argv=None, *, env=os.environ, post=None, run_cli=None, fetch_json=None, graphql=None, now=None,
         paperclip_get=None, report_post=None, claude=None) -> int:
    """`post` sends the records and `report_post` the run's report. A caller that gives only `post` gets no report."""
    p = argparse.ArgumentParser(prog="loopboard")
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("sync").add_subparsers(dest="connector", required=True)
    k = sp.add_parser("kanban")
    k.add_argument("--config", required=True)
    k.add_argument("--board")
    k.add_argument("--cli-replay", metavar="DIR")
    k.add_argument("--events-db", metavar="PATH")
    k.add_argument("--dry-run", action="store_true")
    g = sp.add_parser("github")
    g.add_argument("--config", required=True)
    g.add_argument("--dry-run", action="store_true")
    gi = sp.add_parser("github-issues")
    gi.add_argument("--config", required=True)
    gi.add_argument("--lookback-days", type=int, metavar="N",
                    help="send issues closed within N days (default [github.issues] lookback_days, 14)")
    gi.add_argument("--dry-run", action="store_true")
    a = sp.add_parser("asks")
    a.add_argument("--config", required=True)
    a.add_argument("--dry-run", action="store_true")
    o = sp.add_parser("orca")
    o.add_argument("--config", required=True)
    o.add_argument("--cli-replay", metavar="DIR")
    o.add_argument("--closed-days", type=int, metavar="N", help="0 sends every closed item (first import)")
    o.add_argument("--dry-run", action="store_true")
    for c in (k, o):
        c.add_argument("--lines-since", metavar="DAY", help="bring back lost comments: read every item that gets its comments once "
                       "more and send those written after DAY (2026-12-21). With --dry-run it only counts them")
        c.add_argument("--on-board", metavar="FILE", help="with --lines-since: count only the lines that are not in FILE, a JSON list of "
                       "{external_id, ref} read from the board")
    ht = sp.add_parser("hermes-threads")
    ht.add_argument("--config", required=True)
    ht.add_argument("--dry-run", action="store_true")
    pc = sp.add_parser("paperclip")
    pc.add_argument("--config", required=True)
    pc.add_argument("--replay", metavar="DIR", help="read recorded responses from DIR instead of Paperclip")
    pc.add_argument("--dry-run", action="store_true")
    w = sp.add_parser("wiki")
    w.add_argument("--config", required=True)
    w.add_argument("--dry-run", action="store_true")
    fr = sub.add_parser("read", help="read new records for their meaning and file them (docs/design-filing-reader.md)")
    fr.add_argument("--config", required=True)
    fr.add_argument("--most", type=int, metavar="N", help="read at most N records (default [reader] most, 60)")
    r = sub.add_parser("report", help="say how a source's run went when its connector did not start")
    r.add_argument("connector", choices=list(sp.choices))
    r.add_argument("--config", required=True)
    how = r.add_mutually_exclusive_group(required=True)
    how.add_argument("--failed", metavar="REASON", help="a step before the connector failed")
    how.add_argument("--unchanged", action="store_true", help="good, and nothing changed since the last run")
    how.add_argument("--off", action="store_true", help="switched off on purpose, until the next run reports")
    args = p.parse_args(sys.argv[1:] if argv is None else argv)
    if args.cmd == "read":
        return _read_filing(args, env, post, claude)
    if report_post is None and post is None:
        report_post = _urllib_post
    if args.cmd == "report":
        return _report(args, env, report_post)
    rep = Reporter(env, post=report_post)
    try:
        code = _sync(rep, args, env, post, run_cli, fetch_json, graphql, now, paperclip_get)
    except Exception as e:
        rep.failed(f"the connector stopped with an error ({type(e).__name__})")
        rep.send()
        raise
    rep.send()
    return code


def _sync(rep, args, env, post, run_cli, fetch_json, graphql, now, paperclip_get) -> int:
    if args.connector == "paperclip":
        return _sync_paperclip(rep, args, env, post, paperclip_get, now)
    if args.connector == "orca":
        return _sync_orca(rep, args, env, post, run_cli, now)
    if args.connector == "hermes-threads":
        return _sync_hermes_threads(rep, args, env, post, now)
    if args.connector == "asks":
        return _sync_asks(rep, args, env, post)
    if args.connector == "wiki":
        return _sync_wiki(rep, args, env, post)
    if args.connector == "github":
        return _sync_github(rep, args, env, post, fetch_json, graphql, now)
    if args.connector == "github-issues":
        return _sync_github_issues(rep, args, env, post, graphql, now)
    return _sync_kanban(rep, args, env, post, run_cli)


if __name__ == "__main__":
    sys.exit(main())
