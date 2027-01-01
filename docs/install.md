# Install and run

## Local development

Prerequisites: uv 0.13.4 or newer, Node.js with npm. Python 3.13 is fetched by uv.

```bash
bash scripts/setup-workspace.sh   # the packages of every project; Orca runs it for a new workspace (orca.yaml)
bash scripts/test.sh              # worker, connector and web suites, plus the web build
bash scripts/acceptance-local.sh  # local stack check: D1, dev server, sync, HTTP checks
```

`scripts/test.sh` uses a pinned uv from `/tmp` when the installed one is older than 0.13.4.
`scripts/acceptance-local.sh` applies the migrations to a throwaway local D1, starts
`pywrangler dev` on port 8799, syncs the Kanban fixtures through the CLI, checks the board
and the 401 guard, triggers the cron handler, and prints `ACCEPTANCE PASS` only if all checks pass.
It writes nothing to the repo and keeps tokens in shell variables only.

## API tokens

```bash
cd worker
uv run python scripts/make_token.py --name reader --scopes read,write
uv run python scripts/make_token.py --name kanban-sync --scopes ingest --source kanban
uv run python scripts/make_token.py --name owner-cli --scopes read,write,human
```

Add `human` to a person's own token: Loopboard then treats its writes as a human's (only a human
confirms a task done). Agent tokens never carry it.

The script prints `TOKEN=lb_...` once, then an `INSERT` statement holding only the token's
sha256. Run the INSERT against D1 (for example
`npx wrangler d1 execute loopboard --local --command "<INSERT ...>"`). Store the token somewhere
safe; it cannot be shown again. A token bound to a `source` can ingest only for that source.

## Cloudflare Access

Set the Worker vars `ACCESS_TEAM_DOMAIN` (`<your-team>.cloudflareaccess.com`) and `ACCESS_AUD`
(the Access application's audience tag).

- Both unset (the default): Access is off; only bearer tokens authenticate.
- Both set: a request carrying a valid `Cf-Access-Jwt-Assertion` (RS256, verified against the
  team certs, audience `ACCESS_AUD`) is accepted as that user with all scopes. A bare
  `Cf-Access-Authenticated-User-Email` header is ignored, because workers.dev accepts any header.
- Access service-token JWTs carry no `email` claim and are rejected (401). Machines use
  Loopboard bearer tokens instead.
- Bearer tokens keep working either way, so connectors do not need Access.

## Telegram topic links

A decision asked in a Telegram topic says so under its question ("Asked in the Telegram topic …"). Set the
Worker var `TELEGRAM_TOPIC_URL` to the start of that group's topic links, e.g. `https://t.me/c/1234567890`, and
the line becomes a link to the topic (`<url>/<thread id>`). It opens only for members of the group. Unset (the
default), the line stays plain text.

## Wiki note links (Obsidian)

Doc links of kind `note` and evidence notes are wiki-relative paths such as `designs/Checkout - Design.md`.
Set two Worker vars to open them in Obsidian:

- `OBSIDIAN_VAULT`: the Obsidian vault name, e.g. `my-vault`.
- `OBSIDIAN_PREFIX`: the notes' folder inside that vault, e.g. `wiki/` (blank when the notes sit at the
  vault root).

With a vault set, every note link on a task page, an epic page and in a task's evidence opens
`obsidian://open?vault=<vault>&file=<prefix + path without .md>` (both URL-encoded); the path stays
visible as text to copy. The link works only on a device where Obsidian has that vault. Both unset
(the default): note links show as plain text.

## Auto-filing

The Worker var `AUTO_FILING` turns on the matcher in the 15-minute cron
([design](design-auto-filing.md)): `off` (the default) does nothing, `suggest` stores suggestions
for Unfiled only, `auto` also files sure matches (each with an Undo). Start with `suggest` for a
week, then switch to `auto`. Set `[github] filing_hints = true` in the connector config once the
Worker that accepts `branch` and `closes` is live.

## Filing reader

It places new work by its meaning ([design](design-filing-reader.md)). Off until all of this is done:

1. Set the Worker variable `FILING_READER` to `suggest`, or to `auto` to file sure matches. The Worker needs the `AI` binding.
2. Make a token: `uv run python scripts/make_token.py --name filing-reader --scopes read,write`.
3. On the machine where the connectors run and `claude` is signed in, write a config:

   ```toml
   [loopboard]
   url = "https://board.example.com"
   token_env = "LOOPBOARD_READER_TOKEN"

   [reader]
   notes = "~/notes"      # optional: the folder that holds designs/ and plans/
   most = 60              # records per run
   # claude = "claude"    # the command
   # model = "sonnet"
   # [reader.folders]     # folder = role, when yours are named otherwise
   # designs = "design"
   ```
4. Run `loopboard read --config reader.toml`. Then let a timer run it, for example every hour. A run with nothing new asks Claude nothing.

To stop it: `FILING_READER` = `off`, or stop the timer.

## Plugins

A plugin is an extra page that shows a report a script of yours sends ([plugins.md](plugins.md)). This build has one:
`sandboxes`, what runs and what waits on your machines and CI.

Switch it on:

1. Make its key: `uv run python scripts/make_token.py --name sandboxes-report --scopes plugin:sandboxes` in `worker/`, and run the
   `INSERT` against D1 as [above](#api-tokens). The key can send this report and nothing else, so its right goes alone.
2. Set the Worker var `PLUGINS` to `sandboxes` (a comma list; empty, the default, is none) and release. `/api/health` then names it.
3. Let a timer on your side send the report to `POST /api/ingest/plugins/sandboxes` with that key, every few minutes, and with a
   `User-Agent` of its own. Until the first one arrives the page says so.

Switch it off: empty `PLUGINS`, or take its name out, and release. The menu row, the chip, the page and both addresses are gone, and
the script gets 404. The stored report stays until you delete it.

Remove what it left: stop the timer, then run against D1

```sql
UPDATE api_tokens SET revoked_at = unixepoch() WHERE name = 'sandboxes-report';
DELETE FROM plugin_reports WHERE plugin = 'sandboxes';
```

The empty table may stay: nothing reads it. To take the plugin's code out, see [plugins.md](plugins.md#write-one).

## Home-screen app

The web app ships a manifest (`web/public/manifest.webmanifest`) and icons, so phones and tablets
can add it to the home screen, where it opens full screen. There is no service worker: every
screen reads live data from `/api`, so an offline copy would show nothing useful, and a cached
page could hide the Access sign-in when the session ends.

- Behind Access, the manifest link carries `crossorigin="use-credentials"`; without it the
  browser fetches the manifest with no cookie and gets the sign-in page.
- iOS honours the no-zoom viewport fully only in the installed app; in Safari's browser tab
  pinch zoom stays available (form fields are 16 px on touch screens, so focusing one does not zoom).
- The installed app shows the Access sign-in page whenever the Access session expires (the
  session length set on the Access application).
- The icons are generated from `favicon.svg` (192 and 512 px, a 512 px maskable one on white,
  and a 180 px `apple-touch-icon.png` on white).

## Connectors

Create every project first (`POST /api/projects`, see [api.md](api.md)): ingest rejects an
unknown `project_key` with 422, so a sync whose tenants or repos map to a missing project posts
nothing. Then copy `connectors/config.example.toml` to `connectors/config.toml` (git-ignored), set
the Loopboard URL, tenant and repo mappings, and export the token named by `token_env`. Then run
`uv run loopboard sync kanban --config connectors/config.toml`. See
[connectors.md](connectors.md) for the contract and mappings, and [api.md](api.md) for the API.

## Development branch

`main` is the integration branch: finished work goes there after the owner's OK (see `AGENTS.md`).
`development` is optional, and nothing is released from it.

- Checks run on GitHub Actions (`.github/workflows/ci.yml`): the test gate and the three
  acceptance scripts, side by side. GitHub reads the workflow file from the pushed commit, so a push to
  `development` is checked only once that branch has `main`'s workflow file. Until then a push
  there runs nothing, and no result does not mean the checks passed.
- No preview is uploaded. To look at a branch, run it on your own machine
  (see [Local development](#local-development)).
- Only a push to `main` deploys (`scripts/deploy-ci.sh`) and applies migrations.

### When a push to `main` deploys

Push the branch, wait until its checks are green, then fast-forward `main` to the same commit. The job `earlier` finds in GitHub's
record that a push of exactly this commit passed `test` and `acceptance`; both are then skipped and the deploy starts at once.
Everything runs again when no such run is found: the checks are red, cancelled or still going, they ran only for a pull request
or only by hand, the commit is new (a merge commit), or the lookup failed.

What `deploy` does for each result of the jobs it needs, as long as nobody cancels the run (a cancelled run never deploys):

| `test` | `acceptance` | `earlier` found a pass | `earlier` found none, failed, was cancelled or skipped |
| --- | --- | --- | --- |
| success | success | deploys | deploys |
| success | failure | no | no |
| success | cancelled | no | no |
| success | skipped | no | no |
| failure | success | no | no |
| failure | failure | no | no |
| failure | cancelled | no | no |
| failure | skipped | no | no |
| cancelled | success | no | no |
| cancelled | failure | no | no |
| cancelled | cancelled | no | no |
| cancelled | skipped | no | no |
| skipped | success | no | no |
| skipped | failure | no | no |
| skipped | cancelled | no | no |
| skipped | skipped | deploys | no |

`gateway/tests/test_ci.py` checks this table against the conditions in `ci.yml`. To run everything again for a commit that passed, start the
workflow by hand (`gh workflow run ci.yml --ref main`); that only checks and never deploys.

## Rollout (not part of the v1a build)

None of these steps is done by the v1a build. Each needs the owner's OK first.

1. First deploy: create the D1 database, put its id in `worker/wrangler.jsonc`, apply the
   migrations remotely, deploy the Worker. Free-plan CPU time and D1 queries per invocation are
   unmeasured so far (ingest is bounded to about 10 D1 calls per 100-item request); check the
   Worker's CPU time and D1 metrics after the first real syncs.
2. DNS: point a custom hostname at the Worker, if one is wanted instead of workers.dev.
3. Access application: create a Cloudflare Access application for the hostname, then set
   `ACCESS_TEAM_DOMAIN` and `ACCESS_AUD`.
4. Hermes crons: schedule `loopboard sync kanban` and `loopboard sync github` on the machine
   that holds the source tokens.
5. Hermes skill changes: let agents create and update epics through the write API.
