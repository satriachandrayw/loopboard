# Navigation and Inbox, Phase 1: plan

Status: done, 9 Dec 2026 (merge 5be3a95).

Public copy. Design: [../design-navigation-inbox.md](../design-navigation-inbox.md). Examples use `DEMO`.

## Goal

Ship Phase 1 of the web revamp: a shadcn/ui and Tailwind v4 kit with light and dark themes; a left sidebar (Inbox with one count, All work, Stalled with count, a Projects tree of open epics that filters the board); an Inbox with two tabs (Needs you, Unfiled); URL-kept filters; old routes redirecting to the Inbox; a phone drawer in place of the bottom tabs; and a worker stall rule under which Backlog work is never stale (shown as `parked N d`).

Phase 1 adds no migration and no API route. The worker adds one `parked` field to task views. Unfiled row actions call the existing `POST /api/items/{id}/filing`.

## Scope

In: the worker stall rule, the web kit, sidebar, Inbox, filters, drawer, parked text, docs and one acceptance step.

Out (later phases): labels and label filters; `search_tasks` and the sidebar search box; doc links and chips; the task page's property rail; Needs-you answer buttons and "Recently answered"; new connectors and sources; AI triage on Unfiled; real-time updates; closing items a source no longer returns; deploy and any change to the live database.

## Settled decisions

- Unfiled shows items active in the last 14 days by default; older ones stay reachable through `Show older (n)`. No bulk ignore.
- Unfiled actions: `File to epic ▾`, `Standalone task`, `Ignore`. Newest first.
- Phone breakpoint: the existing `useNarrow` hook (640 px). Test sizes: 375 px and 390 px (drawer), 1280 px (inline sidebar).
- Leaving Backlog restarts open tasks' clock. Under one day the label is `parked <1 d`. Unfiled items keep no stall flag.
- Inbox count = Needs you rows whose `ask_kind` is not `later`, plus Unfiled rows active in the last 14 days. Sidebar project count = open epics from the derived board columns. `Done (7 d)` covers the board's 7-day window.
- The URL wins. The stored project (`localStorage` key `loopboard.project`) is only a fallback on `#/board`.
- UI kit: shadcn/ui in `web/src/components/ui/` (Radix through `radix-ui`), Tailwind v4 via `@tailwindcss/vite`, icons from `lucide-react`. Light = shadcn `neutral`; dark = shadcn stock `zinc`; one extra token `--you` (amber). The theme follows `prefers-color-scheme`; a toggle overrides it (`loopboard.theme`: `system`, `light`, `dark`). Font: Geist.
- No Epics/Tasks switch. `#/board` with no epic shows the epics board; with an epic it shows that epic's task board.
- No migration, no new API route. One new task-view field (`parked`), documented in `docs/api.md`.
- Counts come from derived state only; no count reads the stored `tasks.status` column.
- Parked rule: an epic is parked when its derived board column is `backlog`. A task is parked when its epic is parked. Parked tasks and their linked items never stall and never appear on Stalled.

## Pinned strings

| Where | Text |
|---|---|
| Sidebar | `Inbox` + count, `All work`, `Stalled` + count, `Projects` |
| Sidebar project row | `{name}` + open-epic count; `Expand {name}` / `Collapse {name}` |
| Sidebar groups | `+ {n} more`, `Backlog {n}`, `Done (7 d) {n}`, `No open epics.` |
| Theme toggle | `Theme`: `System`, `Light`, `Dark` |
| Drawer | `Open navigation` (`☰`), `Close navigation` (`×`), dialog `Navigation` |
| Breadcrumb | `{Project}` or `{Project} › {Epic}`; `Clear project filter`, `Clear epic filter` |
| Inbox | `Inbox`; tabs `Needs you {n}`, `Unfiled {n}` |
| Unfiled | `Not filed yet · {n} open from the last 14 days`; `Show older ({n})`, `Hide older`; `Nothing to file.`; `Nothing to file in the last 14 days. Show older ({n}).` |
| Unfiled actions | `File to epic ▾` (`{KEY} · {epic title}`), `Standalone task`, `Choose a project`, `Ignore` |
| Parked | `parked {N} d`, `parked <1 d` |
| Board | `File them →` (to `#/inbox?tab=unfiled`), `No tasks in this epic yet.`, `{done} of {total} tasks done`, `{n} waiting on you` |

## Review focus

- A task under a Backlog epic is never listed on Stalled, and its linked items show `stalled: false`.
- The cron clears an existing stall on such a task.
- Moving an epic out of Backlog restarts its open tasks' clock.
- Old routes redirect to the Inbox tabs; filters round-trip through the URL.
- Inbox count is Needs you (not Later) plus open Unfiled items from the last 14 days; open-epic counts come from board columns.
- Unfiled row actions post exactly the existing filing bodies; a row with no project gets a project menu.
- The default Unfiled view hides items older than 14 days; nothing is ignored automatically.
- Project and epic clicks change the URL; the breadcrumb clears each level; no Epics/Tasks switch is rendered.
- The theme follows the system setting until the toggle overrides it; both themes keep every pinned string.
- At 375 px and 390 px there is no bottom tab bar; the drawer opens, shows the Inbox count, and closes on navigation.

## Tasks

0. **Docs.** This plan and the design copy.
1. **Backlog is never stale (worker).** `item_stalled` and `task_stalled` take `parked`; `load_tasks` rows carry `parked`; task views gain `parked`; `stalled()` drops parked tasks; the cron passes `parked`; `patch_epic` restarts open tasks' clock when leaving Backlog. Tests: `test_parked_task_never_stalled`, `test_parked_item_never_stalled`, `test_stalled_skips_tasks_of_backlog_epic`, `test_task_detail_links_not_stalled_in_backlog`, `test_tasks_board_task_not_flagged_in_backlog`, `test_cron_clears_stall_of_parked_task`, `test_leaving_backlog_restarts_open_task_clock`, `test_staying_in_backlog_does_not_touch_tasks`.
K. **UI kit and themes.** Dependencies, Vite and TypeScript config, `components.json`, `cn`, the ui components, tokens and `theme.ts`. Tests: `test_theme_follows_system`, `test_theme_toggle_persists`, `test_you_token_marks_owner_waiting`.
2. **Routes and URL state.** `nav.ts`: `parseRoute`, `redirectFor`, `navHref`. Tests: `test_old_routes_redirect_to_inbox_tabs`, `test_unknown_or_empty_hash_goes_to_board`, `test_filters_round_trip_through_url`, `test_epic_param_only_on_board_route`, `test_stored_project_fills_only_when_url_has_none`, `test_malformed_escape_falls_back_to_board`.
3. **Nav counts.** `useNav`. Tests: `test_inbox_count_is_needs_plus_unfiled`, `test_open_count_uses_board_columns`, `test_failed_count_hides_only_its_badge`, `test_counts_refresh_on_write_event`.
4. **Sidebar and Inbox tabs.** Tests: `test_sidebar_links_and_current_page`, `test_sidebar_inbox_count_is_the_sum`, `test_labels_section_not_rendered`, `test_inbox_tabs_show_counts_and_switch_via_url`.
5. **Unfiled row actions and the 14-day window.** Tests: `test_row_actions_post_existing_filing_bodies`, `test_no_project_row_standalone_asks_for_project`, `test_default_window_hides_items_older_than_14_days`, `test_show_older_reveals_and_counts`, `test_newest_first`, `test_done_items_never_listed`.
6. **Filters, breadcrumb and the Projects tree.** Tests: `test_project_row_click_sets_board_url`, `test_epic_row_click_shows_that_epics_tasks`, `test_breadcrumb_clear_epic_then_project`, `test_no_view_switch`, `test_epic_strip_progress_text`, `test_filters_restored_from_url_on_reload`, `test_no_project_chips_on_any_screen`, `test_tasks_lane_filter_by_epic_empty_message`.
7. **Phone drawer.** Tests: `test_phone_drawer_replaces_bottom_tabs`, `test_phone_drawer_lists_inbox_with_count_at_390px`, `test_drawer_closes_on_navigation_and_escape`, `test_desktop_sidebar_inline_without_button_at_1280px`.
8. **Parked text and card styling.** Tests: `test_parked_text_pinned`, `test_parked_task_card_has_no_stall_style`, `test_backlog_epic_card_parked_text`.
9. **Docs and acceptance.** Step 11 of `scripts/acceptance-local.sh`: work of a Backlog epic is not stalled, the same work under a Todo epic is.
