# Plugins

A plugin is one extra page in Loopboard, for something that is not work: which machines are busy, what waits in a line. A script
of yours sends a report, Loopboard keeps the newest one, and the page shows it.

- **It only shows.** It has no buttons that change something, and it can't touch a task, a question or a count on the board.
  Something you must act on goes into Needs you the normal way, through a [connector](connectors.md).
- **It is part of Loopboard.** It ships with this code, goes through the same checks and the same release, and is not walled off.
  There is no shop and no loading of code from elsewhere.
- **It is off until the setting `PLUGINS` names it.** Then it has a row in the menu on a wide screen, a chip on a line of its own
  at the top of All work on a phone, and a chip beside Sources on a tablet. Off, it has no page, and nothing of it is read or
  stored. How to switch one on and off: [install.md](install.md#plugins).
- **There is no history.** One row per plugin: the report, when it was made and when it arrived. One made earlier than the
  stored one is ignored, since two runs may cross. A broken one is refused and the last good one stays, until it is old.

A connector brings work onto the board. A plugin shows something beside it. The two share no code and no key.

## Write one

| Where | What |
|---|---|
| `worker/src/loopboard/plugins/<id>.py` | The shape of its report, and a `Plugin`: `id`, `report`, `old_after` (after how many seconds a report is old), `records` (which records it names, if any) |
| `worker/src/loopboard/plugins/__init__.py` | One line in `PLUGINS` |
| `web/src/plugins/<id>/` | Its page, a default export, with its own style file and tests |
| `web/src/plugins/index.ts` | One entry in `PLUGINS`: id, name, icon, page |

The id is the same everywhere: lower-case letters, digits and dashes. It is in the addresses (`/api/ingest/plugins/<id>`,
`/api/plugins/<id>`, `#/plugin/<id>`), in the key's right (`plugin:<id>`) and in the setting.

Rules for both halves:

1. **Everything in a report is text from outside.** The report's class (a `Report` with `Part`s, `plugins/base.py`) gives every
   text and list a limit, and drops fields it does not know. The page shows text as text, and makes a link only of an `http(s)`
   address, which it checks again itself. A whole report is at most 64 KB.
2. **Ask the board for one thing at most:** the task a record belongs to. `records` lists what the report names as
   `{"source", "id"}`, and the answer has the tasks it found. Nothing but review keeps this rule.
3. **Say what is not known.** The page is given `old`, and must not show an old report as how it is now. A part that could not be
   read is named, and never shown as an empty list.
4. **Read through `usePluginReport`.** It reads again every 30 seconds while the page is open, and moves the clock on while
   nothing can be read. The page also has to say something before the first report.

The page's code is loaded when it is opened, behind a guard: a fault in it leaves one line and the menu.

To remove a plugin: take its name out of `PLUGINS` and release, revoke its key, delete its row (`plugin_reports`), then delete
its files and its two lines.

## The Sandboxes report

What runs and what waits on your machines and CI. Send it every few minutes to `POST /api/ingest/plugins/sandboxes`
([api.md](api.md#plugins)). Times are ISO 8601 with an offset or `Z`. Leave a field out when there is
nothing to say.

| Field | | What it is |
|---|---|---|
| `shape` | needed | `1` |
| `made_at` | needed | When it was collected. More than 5 minutes ahead of the board's clock is refused |
| `every_minutes` | needed | How often it comes, 1 to 1440. It is old after three missed reports, and never sooner than 15 minutes |
| `read` | needed | For each part, `agents`, `ci` and `paperclip`: `part`, `ok`, and `last_good_at`, when it could last be read |
| `machines` | needed | At most 200: `name`, `open` (to agents), `closed_why`, `places`, and `parts`, which of the three run jobs there |
| `running` | needed | At most 500: `part`, `machine`, `state`, `title`, `by`, `since`, and a `record` or a `url`. `state` is `working`, or `idle` for a finished sandbox that is kept to use again: it needs no title and only counts at its machine |
| `waiting.agents` | needed | At most 500, in the order they start: `title`, `level` (`live`, `pr`, `new`, `draft`), `by`, `since`, `record` |
| `waiting.ci` | needed | At most 500: `title`, `by` (which system), `since`, `url` |
| `today` | | `agents` and `ci`, each with its own `made_at`, `started` (how many), `typical_minutes` (half waited less, half longer) and `longest_minutes`. The two waits may only be missing when `started` is 0. A missing one has no row |

- **A part that could not be read** has `ok: false` and its old `last_good_at`. Its last good entries may stay in the report: the
  page neither shows nor counts them, and says since when it is missing. Without `last_good_at`, or without the part in `read`,
  the page says it has not been read yet.
- **`record`** is `{"source", "id"}` of something a connector brought onto the board. When that has a task, the row links to it.
  Without a match the row links to its `url`, or is plain text.
- A `title` has at most 500 characters, a `url` 2000, any other text 200 (`closed_why` 500).
- Send no addresses of machines, no commands and no log text. A field that is not in this table is dropped.

A made-up example (the one the tests use, in full: `worker/tests/data/plugin_sandboxes.json`):

```json
{
  "shape": 1,
  "made_at": "2026-12-30T21:14:00+07:00",
  "every_minutes": 2,
  "read": [
    {"part": "agents", "ok": true, "last_good_at": "2026-12-30T21:14:00+07:00"},
    {"part": "ci", "ok": false, "last_good_at": "2026-12-30T20:50:00+07:00"},
    {"part": "paperclip", "ok": true, "last_good_at": "2026-12-30T21:14:00+07:00"}
  ],
  "machines": [
    {"name": "machine-a", "open": true, "places": 1, "parts": ["agents"]},
    {"name": "machine-b", "open": false, "closed_why": "Kept for the shop's checks", "parts": ["paperclip", "ci"]}
  ],
  "running": [
    {"part": "agents", "machine": "machine-a", "state": "working", "title": "Shop: shorter report on phones", "by": "Builder",
     "since": "2026-12-30T20:16:00+07:00", "record": {"source": "orca", "id": "builder#901"}},
    {"part": "paperclip", "machine": "machine-b", "state": "idle", "since": "2026-12-30T20:25:00+07:00"}
  ],
  "waiting": {
    "agents": [
      {"title": "Shop: payment page shows an old price", "level": "live", "by": "Builder", "since": "2026-12-30T21:09:00+07:00"}
    ],
    "ci": [
      {"title": "Shop: checks on branch new-prices", "by": "Woodpecker", "since": "2026-12-30T21:03:00+07:00",
       "url": "https://example.test/run/3"}
    ]
  },
  "today": {
    "agents": {"made_at": "2026-12-30T21:14:00+07:00", "started": 14, "typical_minutes": 38, "longest_minutes": 209}
  }
}
```
