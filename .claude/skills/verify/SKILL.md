---
name: verify
description: Run Loopboard on this machine with made-up data, sign in as the owner, take pictures of its screens (phone, tablet, desktop, light and dark), and pick the test for the part you changed. Use when asked to run, show, look at or check the board.
---

# Run and check the board

All commands run from the root of the checkout. Everything they make is in git-ignored folders, mostly
`worker/.wrangler/verify/`. Nothing here talks to production. Needs Node 22, npm, uv 0.13.4 or newer.

## 1. Set up, once per checkout

```bash
bash scripts/setup-workspace.sh   # every package; quick when Orca already ran it for this workspace
(cd web && npm run build)
npm install --prefix worker/.wrangler/verify/pw --no-audit --no-fund playwright@1.64.0
node worker/.wrangler/verify/pw/node_modules/playwright/cli.js install chromium-headless-shell
bash .claude/skills/verify/board.sh seed
```

Playwright stays outside the project on purpose: do not add it to `web/package.json`. Its browser is shared in
`~/.cache/ms-playwright`; the install line does nothing when it is already there.

`seed` takes about a minute. It fills a new local database through `scripts/paperclip-answers-local.py`, whose checks
must end in `ANSWERS PASS`: project `DEMO`, epic `DEMO-E1`, tasks `DEMO-1` to `DEMO-16`. Good ones to look at:
`DEMO-14` (a yes/no question waits on the owner), `DEMO-15` (a question with several parts), `DEMO-1` (answered, the
agent replied), `DEMO-8` (done).

## 2. Start, look, stop

```bash
bash .claude/skills/verify/board.sh start
node .claude/skills/verify/shot.mjs worker/.wrangler/verify/shots '#/board' '#/task/DEMO-14'
bash .claude/skills/verify/board.sh stop
```

- `start` takes about 10 seconds and prints `"principal":"owner@example.test"` and `ready: http://localhost:8810`.
- `shot.mjs` takes each screen at 390, 1133x744 and 1440 wide, light and dark, and prints the files. `--phone` takes
  390 only; `--full` takes the whole page's height. `BAD` means the page threw an error or an API call failed.
- **Open the pictures.** `ok` says the page loaded, not that it looks right.
- Always `stop`, also after a failure. It ends the Worker with all its children.

Screens: `#/inbox`, `#/board` (epics), `#/board?project=DEMO&epic=DEMO-E1` (an epic's tasks), `#/task/<KEY>`,
`#/epic/<KEY>`, `#/status?project=DEMO`, `#/stalled`, `#/projects`, `#/sources`.
A plugin (`docs/plugins.md`) shows after `PLUGINS=sandboxes bash .claude/skills/verify/board.sh start`: `#/plugin/sandboxes`.

After a change: in `web/`, `stop`, `npm run build` there, `start`. In `worker/src/`, `stop` and `start`. A new
migration: `seed` again, because `start` does not apply migrations.

## How the sign-in works

In production Cloudflare Access signs a token for the owner and the Worker checks it. Here `access.py` signs one for
`owner@example.test` and serves its public key on port 8811, and `board.sh start` points the Worker's `ACCESS_*` vars
at it, so the Worker's own check runs. `shot.mjs` sends the token as the `CF_Authorization` cookie. For the API:

```bash
curl -s -H "Cf-Access-Jwt-Assertion: $(cat worker/.wrangler/verify/access/owner.jwt)" http://localhost:8810/api/health
```

Add `-H 'Content-Type: application/json' -d '{"key":"SITE","name":"Second shop"}'` and use `/api/projects` to make
something; `docs/api.md` lists the routes. A bearer token with the `human` scope also gets in, but the board hides the
owner's answer buttons from it.

## Which test for which part

Run the one file that covers your change, with the board stopped:

| Changed | Run |
|---|---|
| `worker/` | `(cd worker && uv run --python 3.13 pytest -q tests/test_auth.py)` |
| `connectors/` | `(cd connectors && uv run --python 3.13 pytest -q tests/test_github.py)` |
| `contract-kit/`, `docs/contract*` | `(cd contract-kit && uv run --python 3.13 pytest -q tests/test_document.py)` |
| `gateway/` | `(cd gateway && uv run --python 3.13 pytest -q tests/test_shape.py)` |
| `web/` | `(cd web && npx vitest run src/screens/Board.test.tsx && npm run lint)`, and `npm run build` for the types |

The file names are examples: tests are named after what they cover, in `web/` next to the code. The whole gate
(`scripts/test.sh` and the three acceptance scripts) runs in CI on every push; `main` skips it for a commit that already passed.

## Known traps

- **Memory and CPU.** The Worker and the browser together take about 0.7 GB. Never build or test beside them.
- **Every call is a 401.** The token is 24 hours old, or `access.py` is not running: `start` again makes a new one.
- **`port 8810 is taken`.** Another checkout's board is running; stop it with that checkout's `board.sh stop`.
- **Killing only `workerd` or `pywrangler` by hand** leaves a `node` parent that starts it again and holds the port.
- **`paperclip-*-local.py --keep` needs an absolute path.** With a relative one its checks fail. `board.sh` does this.
- **The start fails.** Read `worker/.wrangler/verify/dev.log` and `access.log` there.
