# Navigation and Inbox: Phase 1 (design)

Status: done, 9 Dec 2026 (merge 5be3a95). On phones and tablets a bottom bar later replaced the drawer
(a4d1f64).

Public copy of an approved design. Examples use the neutral keys `DEMO` and `DEMO-E1`.
The task list is in [plans/2026-12-09-navigation-inbox-phase1.md](plans/2026-12-09-navigation-inbox-phase1.md).

## Intent

- One left sidebar replaces the header links and the phone's bottom tabs: where to look, with counts.
- One Inbox holds everything waiting on the owner: answers to give (Needs you) and items to file (Unfiled).
- Backlog work is parked, not stale: it never shows up as stalled.

## Goals

- **G1, sidebar.** Inbox (one count), All work, Stalled (count), and a Projects tree of open epics that filters the board.
- **G2, Inbox tabs.** `Needs you` and `Unfiled`, with the old routes redirecting to them.
- **G6, Backlog never stale.** A task of a Backlog epic, and the items linked to it, never stall. The card says `parked N d`.

## Non-goals and later phases

- Labels and label filters: not in this phase.
- `search_tasks` and the sidebar search box: later.
- Doc links and doc chips: later.
- The task page's property rail: later.
- Needs-you answer buttons and "Recently answered": later; Needs you rows keep today's behaviour.
- New connectors and sources, AI triage on Unfiled, real-time updates: later.
- Closing items the source no longer returns (connector and ingest change): a separate piece of work.

## Layout

```
+--------------------+-----------------------------------------------+
| ◎ loopboard        |  Inbox                                        |
|                    |  [ Needs you 2 ] [ Unfiled 1 ]                |
| Inbox          3   |  ------------------------------------------   |
| All work           |  DECIDE  Ship the DEMO release?        3h     |
| Stalled        1   |  ...                                          |
|                    |                                               |
| Projects           |                                               |
| ▾ Demo         2   |                                               |
|    DEMO-E1  Login  |                                               |
|    + 1 more        |                                               |
|    Backlog 1       |                                               |
|    Done (7 d) 1    |                                               |
|                    |                                               |
| [System|Light|Dark]|                                               |
+--------------------+-----------------------------------------------+
```

The sidebar is 248 px wide. At 640 px and below it becomes a drawer opened by a `☰` button in the header.

## Inbox tab rules

- Inbox count = Needs you rows whose `ask_kind` is not `later`, plus Unfiled rows active in the last 14 days.
- Unfiled lists items active in the last 14 days, newest first. Older items stay reachable through `Show older (n)`; nothing is ignored automatically.
- Unfiled row actions: `File to epic ▾`, `Standalone task`, `Ignore`. They call the existing `POST /api/items/{id}/filing`; a row with no project asks for one first.
- Counts come from derived state only: epic columns from `/api/board`, Needs you rows from `/api/needs-you`, stalled rows from `/api/stalled`. A failed count hides only its own badge.

## Backlog rule

- An epic is parked when its derived board column is `backlog`. A task is parked when its epic is parked.
- Parked tasks and the items linked to them never stall and never appear on Stalled.
- Task views carry a boolean `parked`. Cards show `parked N d` (whole days) or `parked <1 d`.
- Moving a parked epic out of Backlog restarts the clock of its open tasks, so they do not all turn stalled at once.

## URL rules

- The URL wins. The stored project (`localStorage` key `loopboard.project`) is only a fallback on `#/board`.
- `#/board?project=DEMO` shows the epics board of a project; `#/board?project=DEMO&epic=DEMO-E1` shows that epic's task board.
- `#/inbox?tab=needs&sel=<ref>` and `#/inbox?tab=unfiled` are the Inbox tabs. `#/needs-you`, `#/needs-you/<ref>` and `#/unfiled` redirect to them; `#/tasks?...` redirects to `#/board?...`; an unknown or empty hash goes to `#/board`.
- `#/task/<KEY>/<words>` and `#/epic/<KEY>/<words>` carry a few words of the title (loopboard#120). They are for people only: the key alone decides what opens, so changed, cut or missing words open the same page, and `#/task/<KEY>` keeps working for good. The words are a-z, 0-9 and dashes, at most eight words and 60 characters, and a cut title does not end on a word like `the` or `yang`; a title with none of these gives the short form. An opened page puts the words in its address without a new history entry, and keeps the key it was opened with, also after a move. Copy link on the page copies the key of today.
- The tab is named after the page: `<title> · <KEY> · Loopboard`, or the page's own name. The title comes from what the signed-in page has read, so signed out there is the key at most. The server's HTML always says `Loopboard`: no title and no preview card without the login.
- `epic` is kept only on the board route; `tab` and `sel` only on the Inbox route.
- A breadcrumb shows the project (and epic) in force, with a clear button for each level. There is no Epics/Tasks switch.
- Every detail page (`#/task/<KEY>`, `#/epic/<KEY>`) has one Back control at its top, above the key row. A page opened from a screen in the app goes back to that screen through the browser history (`history.back()`), so the filters and tab kept in its URL return and the browser Back button agrees with it. A page opened from a link, a bookmark or a new tab goes up to its parent instead: a task to its epic, else its project's board; an epic to its project's board. An up move counts as opened directly, so the parent offers its own parent rather than looping back. Each history entry records where it was opened from in `history.state`. The task detail embedded in the Inbox split has no Back control.

## Phone rule

- The breakpoint is the existing `useNarrow` hook (640 px). Below it there is no bottom tab bar: a `☰` button opens the sidebar as a drawer that closes on any link, the close button, Escape or the scrim.

## Theme

- shadcn/ui and Tailwind CSS v4. Light is the `neutral` base; dark is stock `zinc`. One extra token, `--you` (amber), marks work waiting on the owner.
- The theme follows `prefers-color-scheme`; a toggle in the sidebar (`System`, `Light`, `Dark`) overrides it and is kept in `localStorage` key `loopboard.theme`.

## Pinned strings

| Where | Text |
|---|---|
| Sidebar | `Inbox` + count, `All work`, `Stalled` + count, `Projects` |
| Sidebar project row | `{name}` + open-epic count; `Expand {name}` / `Collapse {name}` |
| Sidebar groups | `+ {n} more`, `Backlog {n}`, `Done (7 d) {n}`, `No open epics.` |
| Theme toggle | `Theme`: `System`, `Light`, `Dark` |
| Drawer | `Open navigation` (`☰`), `Close navigation` (`×`), dialog `Navigation` |
| Breadcrumb | `{Project}` or `{Project} › {Epic}`; `Clear project filter`, `Clear epic filter` |
| Back control | nav `Back`: `Back to Inbox`, `Back to Stalled`, `Back to All work`, `Back to {PROJECT} board`, `Back to {EPIC} tasks`, `Back to {KEY}` |
| Inbox | `Inbox`; tabs `Needs you {n}`, `Unfiled {n}` |
| Unfiled | `Not filed yet · {n} open from the last 14 days`; `Show older ({n})`, `Hide older`; `Nothing to file.`; `Nothing to file in the last 14 days. Show older ({n}).` |
| Unfiled actions | `File to epic ▾` (`{KEY} · {epic title}`), `Standalone task`, `Choose a project`, `Ignore` |
| Parked | `parked {N} d`, `parked <1 d` |
| Board | `File them →` (to `#/inbox?tab=unfiled`), `No tasks in this epic yet.`, `{done} of {total} tasks done`, `{n} waiting on you` |
