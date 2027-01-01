# Loopboard: notes for coding agents

Loopboard is an open-source tracker for work AI agents do: items from agent tools (Kanban cards,
GitHub PRs) grouped into Projects → Epics → Tasks on a five-column board. It records and shows
work and who it waits on; it never dispatches or runs work, so keep that logic out of the Worker.

## Stack
- One Cloudflare Worker: Python 3.13 + FastAPI on Python Workers (`pywrangler`), D1 for storage.
- Web: React 19, Vite 8, TypeScript 7, Tailwind 4, shadcn/ui (Radix), lucide; vitest + jsdom; oxlint.
- Connectors: a dependency-free Python CLI (`loopboard`) that runs on the owner's machine and
  pushes to `/api/ingest`. Python tooling is uv ≥ 0.13.4; uv fetches Python 3.13.

## Layout
- `worker/src/loopboard/` app (`app.py`, `routes/`, `ingest.py`, `reads.py`, `writes.py`, `derive.py`),
  `worker/migrations/` numbered D1 SQL, `worker/tests/` (fake D1 in `tests/fakes/`),
  `worker/scripts/make_token.py` (API tokens), `worker/wrangler.jsonc` (public, placeholder D1 id).
- `web/src/` (`screens/`, `components/`, tests next to the code). `npm run build` writes to
  `worker/public/` (git-ignored), which the Worker serves as assets.
- `connectors/src/loopboard_connectors/` (`kanban.py`, `github.py`, `asks.py`), `connectors/tests/`.
- `gateway/` the gateway, a Worker of its own with its own D1 (`docs/gateway.md`): stores what connectors send and passes it to the
  board. It names no product, and the board's end of it is `worker/src/loopboard/gateway.py`.
  `scripts/deploy-gateway-ci.sh` deploys it, only through `.github/workflows/deploy-gateway.yml` started by hand on `main`.
- `sources/<name>/` connectors for the gateway, each on its own (nothing shared, nothing from `connectors/`), installed with `sources/install.py`.
  `moving/` compares such a connector with the old script, switches and goes back (`docs/moving.md`).
- Plugins (`docs/plugins.md`): `web/src/plugins/<id>/` and `worker/src/loopboard/plugins/<id>.py`, plus a line in the list beside each.
  Off unless the Worker var `PLUGINS` names them; they only show, and the off state must stay exactly the board without them.
- `shake/` replays made-up changes in odd ways on a local copy and shows where the board ends wrong (`docs/shake.md`).
- `docs/` (install, api, connectors, designs) and `docs/plans/` (implementation plans).
- `docs/contract.md` (the connector contract), `docs/contract.schema.json` (the source of its field tables) and
  `docs/contract-fields.md` (today's fields and their place in it). `contract-kit/` tests a connector or a gateway against it.
- `scripts/test.sh` (full gate, what CI runs) and `scripts/acceptance-local.sh` (local stack check).

## Commands
- `bash scripts/setup-workspace.sh`: installs the packages of every Python project and `web/`; safe to run again. Orca runs it for each
  new workspace (`orca.yaml`). A new Python project goes in its list and in the one in `scripts/test.sh`.
- `bash scripts/test.sh`: worker, connector and contract kit pytest, web `npm ci` + vitest + build, built `_headers` check.
- `bash scripts/acceptance-local.sh`: local D1 + `pywrangler dev` on port 8799; must print `ACCEPTANCE PASS`.
- Look at the board on this machine (made-up data, owner sign-in, pictures), and which test for which part: `.claude/skills/verify/SKILL.md`.
- `bash scripts/acceptance-gateway.sh`: the gateway and the board as local Workers (ports 8797, 8798); must print `GATEWAY ACCEPTANCE PASS`.
- `bash scripts/practice-move.sh`: a source's switch to the gateway and back on local Workers (same two ports); must print `PRACTICE PASS`.
- `cd worker && uv run --python 3.13 pytest -q` (same in `connectors/`, `contract-kit/`, `gateway/`, `sources/wiki/`, `sources/orca/`, `moving/` and `shake/`).
- `uv run --project contract-kit python -m contract_kit.tables --write`: after a change to `docs/contract.schema.json`; it also writes the gateway's copy.
- In `web/`: `npx vitest run`, `npm run lint`, `npm run build`, `npm run dev` (Vite only;
  the API runs in the Worker, see `scripts/acceptance-local.sh` for the local `pywrangler dev` call).
- Tokens: `cd worker && uv run python scripts/make_token.py --name <n> --scopes read`; see `docs/install.md`.

## Branches, merges, deploys
- Integration branch `main`. Work on a branch in a worktree under `.worktrees/<branch>/` (git-ignored).
- No pull requests: the owner fast-forwards `main` after reviewing. Never push to `main`; ask before
  the first push of any branch. Conventional Commits, with the card key in parentheses when there is
  one, e.g. `feat: ... (LOOPBOARD-E11)`.
- A push to `main` is a production deploy. CI (GitHub Actions, `.github/workflows/ci.yml`) runs the full
  gate and the three acceptance scripts side by side on every push and pull request. On a push to `main` it
  skips them if an earlier push of the same commit passed them all (so let the branch's checks finish first;
  in doubt everything runs, see `docs/install.md`). Then it runs `scripts/deploy-ci.sh` in the `production`
  environment, which applies any pending D1 migration (after logging a D1 Time Travel restore point) and
  deploys. So a push to `main` needs the owner's OK, and a migration must be expand-only: it applies before
  the new code ships, so the code that is live must keep working with it. The private wrangler config lives
  only outside the repo and in the `production` environment's secrets (never commit it). Agents never deploy
  or run remote migrations by hand.
  No preview is uploaded for any branch. GitHub reads the workflow file from the pushed commit, so a push to
  `development` is checked only once that branch has main's `.github/workflows/ci.yml`.
- The owner's sync runs the connectors from `main`, so a connector change is live once merged.

## Public repo
- Everything here is public: no hostnames, account or database IDs, emails, tokens or private paths
  in code, docs, plans or commit messages. Run gitleaks and check `git log --format=%ae` before a push.
- Keep the repo-local git author email as configured.

## Gotchas
- A field added to an ingest or runner model needs a row in `docs/contract-fields.md`, or
  `worker/tests/test_contract_fields.py` fails.
- A new `/api/*` route needs a `### METHOD /path` line in `docs/api.md`, or `worker/tests/test_api_doc.py` fails.
- `worker/tests/test_ingest.py` caps a 100-item ingest at 10 D1 calls: a query added to a shared loader
  must be opt-in, or the ingest callers must opt out.
- Older `test_migration_*` tests stop at `apply_migrations(upto=...)`; if reads start using a new table,
  call `db.apply_migrations()` before those reads.
- TypeScript 7 removed `baseUrl`; `paths` (`@/*`) works without it. Setup guides that add it break the build.
- Vitest stubs CSS as empty. A test that reads a stylesheet via `?raw` needs that file in
  `test.css.include` in `web/vite.config.ts`.
- jsdom has no pointer capture: call `setPointerCapture?.(...)`. Vitest "unhandled errors" make
  `scripts/test.sh` exit 1 even when every test passes; read the `Errors` line.
- The same text rendered twice (header and properties panel) breaks `getByText`; scope queries to a region.
- Web tests wait 5 s for `findBy*`/`waitFor` (`web/src/test/setup.ts`) and 15 s per test (`web/vite.config.ts`),
  because a file's first render is cold and slow when several gates share the machine (issue #53). Keep both
  there; don't add per-test timeouts. If a web test still flakes under load (`NeedsYou.test.tsx >
  test_copy_copies_reply_code` is timer-based), rerun the file alone, then the whole gate. Only a green full run counts.
- Port 8799 is used by `acceptance-local.sh`; a leftover `wrangler dev`/`workerd` on it fails acceptance.
- Every Python HTTP client of Loopboard sends a real `User-Agent` (see `USER_AGENT` in
  `connectors/src/loopboard_connectors/client.py`) with a test; Cloudflare blocks the urllib default.
- UI widths in explicit px (`w-[240px]`), not Tailwind spacing steps; the app's spacing scale isn't 16 px.
- `scripts/test.sh` installs uv with `pip` when the system uv is older than 0.13.4; with no pip it fails,
  so put uv ≥ 0.13.4 on `PATH` first.

## URL paths are English

Every new URL path segment and query parameter name is English, e.g.
`/admin/settings/save?view=list`, not `/admin/pengaturan/simpan?jenis=list`.
Page text stays in the page's language. Existing Indonesian paths stay until a
planned rename that keeps a redirect from the old path; do not rename them as a
side change. (Satria, 10 Dec 2026: web standard for every app.)
