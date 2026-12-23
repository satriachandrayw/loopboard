# Splitting a project: routing rules and moving work

Status: done, 14 Dec 2026: routing rules (b3aab6f), moves and old-key redirects (e66bb4d, migration 0013) and
the script `worker/scripts/move_project.py` (fe8131d). Whether a move has run on a live board is unknown from
this repo.

## Problem

The connectors map one repo (or Kanban tenant, or ask project name) to one project. When one repo holds
two products, every item of the second product lands in the first product's project, its epics grow
there, and because an epic holds only tasks of its own project, the work cannot be filed under the second
project's epics. Two things are needed: new items must land in the right project by themselves, and the
work already filed in the wrong project must move without losing anything.

## New items: routing rules (connectors)

A routing rule in the private connector config sends an item of project `from` to project `to` when it
names a `to` key or its title, branch, labels (and for Orca items the description and worker titles, for
asks the question) contain one of the rule's words. Details and the config shape: `docs/connectors.md`
§ Routing rules. The rule runs in the connector, before ingest, so the Worker needs no new input and a
wrong rule is fixed by editing config. Ingest keeps an item's project once it is filed to an epic or task,
so a rule never moves filed work.

Words beat paths: connectors do not fetch a PR's changed files (one more request per PR per sync), and
branch and title names already say which product a change is for.

## Existing work: an in-place move (worker)

`loopboard.moves` moves epics and tasks by changing their rows in place:

- each moved row keeps its id, so its items, decisions, doc links, relations, runner messages and events
  stay attached; one `task.moved` / `epic.moved` event per row records the move;
- it gets the next free key of the target project (in old-key order), and its old key and number go into
  `key_redirects` (migration 0013, expand-only);
- linked items follow their task's project and epic; decisions linked to a moved task or epic move with
  it; unfiled items and unlinked decisions of the old project move when their text has one of the
  rule's words, unless a decision is named in `keep_decisions`;
- a task merged into a moving task moves too, so its old key keeps resolving;
- a task of a moving epic that is named in `keep` stays and loses its epic (an epic holds only tasks of
  its own project).

`plan` reads and returns every change with its old value; that plan is the undo data. `apply` refuses a
plan with problems (unknown key, task in another project, labels, which are per project) and a plan the
board has moved away from (a fresh plan differs), then writes it in one batch. `undo` writes the old
values back and drops the redirects. `reorganise` then makes new epics in the target project (found by
title when they exist), files tasks named by old or new key into them, and renames epics, through the
normal write functions.

Old keys keep working: the task and epic reads and writes fall back to `key_redirects` on a miss, ingest
resolves an old title-prefix key, and new keys count the moved numbers so a key is never reused.

## Running it

`worker/scripts/move_project.py PLAN.json` with `--sqlite COPY.db --snapshot rows.json` dry-runs on a copy
of live rows (and `--rehearse` applies, prints and undoes there); with `--d1` it reads live D1 and, with
`--apply --out DIR`, writes the undo file before writing anything. The release order is: deploy the
Worker with migration 0013 (it applies before the code ships), switch the routing rules on in the private
connector config, dry-run on live, take a D1 Time Travel bookmark, `--apply`, then read the moved keys back.
