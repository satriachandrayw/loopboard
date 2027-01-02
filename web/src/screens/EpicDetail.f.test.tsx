import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import EpicDetail from './EpicDetail'
import TasksBoard from './TasksBoard'
import { clearToken } from '../token'
import { resetAnswerFlag } from '../answerFlag'
import { resetNoteConfig } from '../noteLinks'
import { board, epicCard, mockWidth, PROJECTS, stubApi, taskView } from '../test/api'
import pageCss from './taskDetail.css?raw'

// The epic page in design F (GitHub issue #40): a brief, the tasks grouped by status with their status word, sign
// and agent, the activity naming each row's task, Decisions and Notes, and a Board button on top.
const NOW = 1_800_000_000 // 15 Jan 2027, 15:00 WIB
const DAY = 86400
const H = 3600

const busy = () => [
  taskView(1, 'todo', { summary: 'Plain todo', waiting_on: 'agent:coder' }),
  taskView(2, 'todo', { summary: 'Gone quiet', stalled: true, no_progress_since: NOW - 12 * DAY }),
  taskView(3, 'review', { summary: 'Needs you', waiting_on: 'human:owner', waits_on_you: true }),
  taskView(4, 'in_progress', { summary: 'Agent working', agent_state: { state: 'working', agent: 'coder', beat_at: NOW - 60, note: null } }),
  taskView(5, 'todo', { summary: 'Note delivered', note: { state: 'delivered', runner: 'orca', at: NOW - 360 } }),
  taskView(6, 'review', { summary: 'Done, to confirm', flags: ['awaiting_confirmation'], waiting_on: 'human:owner', waits_on_you: true }),
  taskView(7, 'todo', { summary: 'Older idea', no_progress_since: NOW - 20 * DAY, waiting_on: 'agent:coder' }),
  taskView(8, 'done', { summary: 'Shipped', waiting_on: null }),
  taskView(9, 'todo', { summary: 'Backlog idea', in_backlog: true, waiting_on: null }),
]

const ev = (id: number, at: number, kind: string, task_key: string | null, extra: Record<string, unknown> = {}) =>
  ({ type: 'event', id, at, actor: 'bot', via: 'ingest', subject_type: 'task', subject_id: 1, kind, payload: {}, task_key, ...extra })

function detail(over: Record<string, unknown> = {}, epicOver: Record<string, unknown> = {}) {
  const activity = [
    ev(20, NOW - 60, 'item.updated', 'DEMO-4', { sync: true, subject_type: 'item', payload: { raw_status: { from: 'a', to: 'b' } } }),
    ev(19, NOW - 120, 'stall.cleared', 'DEMO-4'),
    ...Array.from({ length: 9 }, (_, i) => ev(10 + i, NOW - 600 - i * 60, 'task.created', `DEMO-${i + 1}`)),
    ev(9, NOW - 2 * DAY, 'epic.updated', null, { subject_type: 'epic', payload: { title: { from: 'x', to: 'Epic' } } }),
  ]
  return {
    epic: { id: 1, key: 'DEMO-E1', title: 'Demo rollout', project_key: 'DEMO', column: 'in_progress', stage: 'build',
      progress: { done: 1, total: 8 }, owner: null, waiting_on: 'agent:coder', waiting_since: 1, stalled: true,
      stalled_since: NOW - 3 * DAY - 2 * H, flags: [], review_owner: 'human', goal: 'Ship the demo so the team can try it.',
      next_step: null, next_up: { kind: 'todo', task_key: 'DEMO-1', title: 'Plain todo', ask: null }, ...epicOver },
    tasks: busy(),
    events: [],
    activity,
    last: activity[1],
    decisions: [{ id: 1, reply_code: 'D-9', question: 'Merge now?', status: 'answered', answer: 'a', task_key: 'DEMO-3',
      options: [], pick: null, target: null, answered_by: null, answered_via: 'loopboard', answered_at: 1, outcome_evidence: null,
      status_at: 1, project_key: 'DEMO', epic_key: 'DEMO-E1' }],
    docs: [{ kind: 'note', ref: 'designs/Rollout - Design.md', title: 'Rollout - Design', role: 'design', added_by: 'h', added_at: 1 }],
    ...over,
  }
}

beforeEach(() => {
  clearToken(); resetAnswerFlag(); resetNoteConfig()
  vi.useFakeTimers({ toFake: ['Date'], now: NOW * 1000 })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers() })

async function open(body = detail(), width = 1133) {
  mockWidth(width)
  stubApi({ '/api/epics/DEMO-E1': body, '/api/projects': PROJECTS })
  const r = render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByRole('heading', { level: 1, name: 'Demo rollout' })
  return r
}

const brief = () => screen.getByRole('region', { name: 'Brief' })
const tasksPanel = () => screen.getByRole('region', { name: /^Tasks/ })
const rowOf = (summary: string) => within(tasksPanel()).getByText(summary).closest('li')!

it('test_the_brief_says_the_column_stage_and_since_when_the_epic_is_stalled', async () => {
  await open()
  const head = brief().querySelector('.panel-h')!
  expect(head.querySelector('.panel-t')!.textContent).toBe('In progress · Build')
  const stalled = head.querySelector('.eb-stalled')!
  expect(stalled.textContent).toBe('Stalled since 12 Jan, 13:00')
  // red, never amber
  expect(pageCss).toMatch(/\.eb-stalled \{[^}]*color: var\(--red\)/)
})

it('test_the_brief_counts_tasks_per_status_and_names_what_waits_on_him_and_what_is_stalled', async () => {
  await open()
  const b = brief()
  expect(within(b).getByText('Ship the demo so the team can try it.')).toBeTruthy()
  expect(b.querySelector('.prbar-label')!.textContent).toBe('1 of 8 done')
  expect(b.querySelectorAll('.prseg.eb-done')).toHaveLength(1)
  expect(b.querySelectorAll('.prseg.eb-rest')).toHaveLength(7)
  expect(b.querySelector('.eb-counts')!.textContent).toBe('Todo 5In progress 1Waiting 0Review 2Done 1')
  const you = b.querySelector('.eb-you')!
  expect(you.textContent).toBe('2 tasks wait on you: 3, 6')
  expect(you.querySelector('a')!.getAttribute('href')).toBe('#/task/DEMO-3')
  expect(b.querySelector('.eb-line .eb-red')!.textContent).toBe('1 task is stalled: 2')
  // the page never says the epic is stalled with no reason: the other tasks with no progress
  expect(b.querySelector('.eb-quiet')!.textContent).toBe('1 task with no progress since 26 Dec: 7')
  expect(pageCss).toMatch(/\.eb-you \{ color: var\(--you\);/)
  expect(pageCss).toMatch(/\.eb-red \{ color: var\(--red\);/)
})

it('test_a_stalled_epic_with_no_task_to_point_at_says_since_when_nothing_moved', async () => {
  // Stalled by its own clock with no open task (a live case): the page says why instead of contradicting itself.
  const tasks = [taskView(1, 'done', { summary: 'Plain todo' })]
  await open(detail({ tasks }, { waiting_since: NOW - 4 * DAY }))
  const b = brief()
  expect(b.querySelector('.eb-stalled')!.textContent).toBe('Stalled since 12 Jan, 13:00')
  expect(b.querySelector('.eb-line')!.textContent).toBe('Nothing waits on you · no task is stalled')
  expect(b.querySelector('.eb-quiet')!.textContent).toBe('Nothing in this epic has moved since 11 Jan')
})

it('test_a_quiet_epic_says_nothing_waits_and_no_task_is_stalled_in_muted_words', async () => {
  const tasks = [taskView(1, 'todo', { summary: 'Plain todo' }), taskView(2, 'done', { summary: 'Shipped' })]
  await open(detail({ tasks }, { stalled: false, stalled_since: null }))
  const b = brief()
  expect(b.querySelector('.eb-stalled')).toBeNull()
  const line = b.querySelector('.eb-line')!
  expect(line.textContent).toBe('Nothing waits on you · no task is stalled')
  expect(line.querySelector('.eb-you, .eb-red')).toBeNull()
  expect(b.querySelector('.eb-quiet')).toBeNull()
})

it('test_next_names_the_agent_and_last_names_the_task_of_the_newest_move', async () => {
  await open()
  const b = brief()
  const rows = [...b.querySelectorAll('.brief-row')]
  const next = rows.find((r) => r.querySelector('dt')!.textContent === 'Next')!
  expect(next.querySelector('.npill')!.textContent).toBe('Coder')
  expect(next.querySelector('a')!.textContent).toBe('DEMO-1 is next to do: Plain todo')
  expect(next.querySelector('a')!.getAttribute('href')).toBe('#/task/DEMO-1')
  const last = rows.find((r) => r.querySelector('dt')!.textContent === 'Last')!
  expect(last.querySelector('.brief-last')!.textContent).toBe('14:58 · DEMO-4 · No longer stalled')
})

it('test_an_ask_next_reads_you_in_amber_and_no_last_reads_muted', async () => {
  await open(detail({ last: null }, { next_up: { kind: 'ask', task_key: 'DEMO-3', title: 'Needs you',
    ask: { kind: 'question', text: 'Ship the copy?', url: null, ref: null, source: null } } }))
  const b = brief()
  expect(b.querySelector('.npill.tone-you')!.textContent).toBe('You')
  const last = b.querySelector('.brief-last')!
  expect(last.textContent).toBe('No progress yet')
  expect(last.className).toContain('td-muted')
})

it('test_each_open_task_row_shows_its_status_word_its_sign_and_its_agent', async () => {
  await open()
  const word = (s: string) => rowOf(s).querySelector('.et-pill')!.textContent
  const sign = (s: string) => rowOf(s).querySelector('.row-sign')?.textContent ?? null
  const agent = (s: string) => rowOf(s).querySelector('.et-agent')?.textContent ?? null
  expect([word('Plain todo'), sign('Plain todo'), agent('Plain todo')]).toEqual(['Todo', null, 'Coder'])
  expect([word('Gone quiet'), sign('Gone quiet')]).toEqual(['Todo', 'Stalled'])
  expect([word('Needs you'), sign('Needs you'), agent('Needs you')]).toEqual(['Review', 'On you', null])
  // the sign already names the agent: once
  expect([word('Agent working'), sign('Agent working'), agent('Agent working')]).toEqual(['In progress', 'Working · Coder', null])
  expect([sign('Note delivered'), agent('Note delivered')]).toEqual(['Delivered to Coder · 6m', null])
  expect([word('Done, to confirm'), sign('Done, to confirm')]).toEqual(['Review', 'awaiting your confirmation'])
  expect(rowOf('Plain todo').querySelector('a')!.getAttribute('href')).toBe('#/task/DEMO-1/plain-todo')
  expect(rowOf('Plain todo').querySelector('.et-key')!.textContent).toBe('DEMO-1')
})

it('test_rows_group_by_status_and_done_and_backlog_fold_behind_their_counts', async () => {
  await open()
  const p = tasksPanel()
  expect(p.querySelector('.panel-t')!.textContent).toBe('Tasks · 1 of 8 done')
  expect(p.querySelector('.panel-aside')!.textContent).toBe('Todo 5 · In progress 1 · Review 2 · Done 1')
  const groups = () => [...p.querySelectorAll('.et-group')].map((g) => g.textContent)
  expect(groups()).toEqual(['Todo4', 'In progress1', 'Review2', 'Backlog1', 'Done1'])
  expect(within(p).queryByText('Shipped')).toBeNull()
  expect(within(p).queryByText('Backlog idea')).toBeNull()
  const done = within(p).getByRole('button', { name: 'Done' })
  expect(done.getAttribute('aria-expanded')).toBe('false')
  await userEvent.click(done)
  expect(rowOf('Shipped').querySelector('.et-pill')!.textContent).toBe('Done')
  await userEvent.click(within(p).getByRole('button', { name: 'Backlog' }))
  expect(within(p).getByText('Backlog idea')).toBeTruthy()
})

// Tasks whose issue, pull request or card was closed without being done (loopboard#66): out of every count, but the
// page says they exist and lists them.
it('test_tasks_closed_at_the_source_fold_under_their_own_count_and_stay_out_of_the_others', async () => {
  const closed = [taskView(21, 'canceled', { summary: 'Dropped idea', waiting_on: 'agent:coder', stalled: true }),
    taskView(22, 'canceled', { summary: 'Dropped too' })]
  await open(detail({ tasks: [taskView(8, 'done', { summary: 'Shipped' })], closed_tasks: closed },
    { column: 'done', progress: { done: 1, total: 1 }, next_up: null, stalled: false, stalled_since: null }))
  const p = tasksPanel()
  expect(p.querySelector('.panel-t')!.textContent).toBe('Tasks · 1 of 1 done')
  expect(p.querySelector('.panel-aside')!.textContent).toBe('Done 1')
  expect([...p.querySelectorAll('.et-group')].map((g) => g.textContent)).toEqual(['Done1', 'Closed, not done2'])
  expect(brief().querySelector('.eb-counts')!.textContent).toBe('Todo 0In progress 0Waiting 0Review 0Done 1')
  expect(within(p).queryByText('Dropped idea')).toBeNull()
  await userEvent.click(within(p).getByRole('button', { name: 'Closed, not done' }))
  expect(rowOf('Dropped idea').querySelector('.et-pill')!.textContent).toBe('Canceled')
  expect(rowOf('Dropped idea').querySelector('.row-sign')).toBeNull()
  expect(rowOf('Dropped too').querySelector('a')!.getAttribute('href')).toBe('#/task/DEMO-22/dropped-too')
})

it('test_an_epic_with_only_closed_tasks_does_not_say_no_tasks_yet', async () => {
  await open(detail({ tasks: [], closed_tasks: [taskView(21, 'canceled', { summary: 'Dropped idea' })] },
    { column: 'todo', progress: { done: 0, total: 0 }, next_up: null }))
  expect([...tasksPanel().querySelectorAll('.et-group')].map((g) => g.textContent)).toEqual(['Closed, not done1'])
  expect(within(tasksPanel()).queryByText('No tasks yet.')).toBeNull()
})

it('test_the_phone_row_leads_with_the_summary_and_names_the_key_by_its_number', async () => {
  await open(detail(), 390)
  const row = rowOf('Plain todo')
  const link = row.querySelector('a')!
  expect(link.className).toContain('narrow')
  expect(link.firstElementChild!.className).toBe('et-body')
  expect(row.querySelector('.et-meta .et-pill')!.textContent).toBe('Todo')
  expect(row.querySelector('.et-key')!.textContent).toBe('1')
})

it('test_the_board_button_opens_this_epics_task_board', async () => {
  await open()
  const board = screen.getByRole('link', { name: 'Board' })
  expect(board.getAttribute('href')).toBe('#/board?project=DEMO&epic=DEMO-E1')
  expect(board.closest('header')!.className).toContain('tp-bar')
})

it('test_the_epic_board_has_an_epic_page_button_back', async () => {
  mockWidth(1133)
  window.location.hash = '#/board?project=DEMO&epic=DEMO-E1'
  stubApi({ '/api/projects/DEMO/tasks': { project: 'DEMO', columns: ['todo', 'in_progress', 'review', 'done'],
    lanes: [{ epic: { key: 'DEMO-E1', title: 'Demo rollout', progress: { done: 0, total: 1 } },
      tasks: { todo: [taskView(1, 'todo', { summary: 'Plain todo' })], in_progress: [], review: [], done: [] } }] },
  '/api/projects': PROJECTS })
  render(<TasksBoard />)
  await screen.findByText('Plain todo')
  expect(screen.getByRole('link', { name: 'Epic page' }).getAttribute('href')).toBe('#/epic/DEMO-E1/demo-rollout')
  window.location.hash = ''
})

it('test_activity_is_newest_first_names_each_rows_task_and_folds_sync_changes', async () => {
  await open()
  const panel = screen.getByRole('region', { name: 'Activity' })
  const rows = [...panel.querySelectorAll('li.act-row')]
  expect(rows).toHaveLength(7)
  expect(rows.map((r) => r.querySelector('.act-key')!.textContent).slice(0, 3)).toEqual(['DEMO-4', 'DEMO-1', 'DEMO-2'])
  expect(rows[0].querySelector('.act-line')!.textContent).toBe('No longer stalled')
  expect(rows[0].querySelector('a.act-key')!.getAttribute('href')).toBe('#/task/DEMO-4')
  // the sync change (a runner's status flip) is not listed; the other 11 rows are, behind "All 11 updates"
  await userEvent.click(within(panel).getByRole('button', { name: 'All 11 updates' }))
  const all = [...panel.querySelectorAll('li.act-row')]
  expect(all).toHaveLength(11)
  expect(all[10].querySelector('.act-key')!.textContent).toBe('')
})

it('test_decisions_and_notes_sit_beside_the_page_when_wide_and_under_the_activity_when_narrow', async () => {
  const wide = await open()
  const aside = wide.container.querySelector<HTMLElement>('aside.tp-side')!
  expect([...aside.querySelectorAll('.panel-t')].map((t) => t.textContent)).toEqual(['Details', 'Decisions', 'Notes'])
  expect(within(aside).getByText('Rollout - Design')).toBeTruthy()
  cleanup()
  const narrow = await open(detail(), 390)
  expect(narrow.container.querySelector('aside.tp-side')).toBeNull()
  const titles = [...narrow.container.querySelectorAll('.tp-main > section.panel > .panel-h .panel-t')].map((t) => t.textContent)
  expect(titles.slice(1)).toEqual(['Tasks · 1 of 8 done', 'Activity', 'Details', 'Decisions', 'Notes'])
})

// The epic's details are a panel on the page (loopboard#55), as on the task page: no `…` button and no sheet.
const detailsPanel = () => screen.getByRole('region', { name: 'Details' })
const dts = (el: Element) => [...el.querySelectorAll('.prop dt')].map((d) => d.textContent)

it('test_details_panel_closed_shows_the_key_facts_the_page_does_not_already_show', async () => {
  for (const width of [1133, 390]) {
    await open(detail({}, { owner: 'jo.doe' }), width)
    expect(screen.queryByRole('button', { name: 'Details' })).toBeNull()
    expect(document.querySelector('.tp-bar .tp-more')).toBeNull()
    expect(screen.queryByRole('dialog')).toBeNull()
    const panel = detailsPanel()
    // Stage is the brief's header and progress its bar: neither is said again here.
    expect(dts(panel)).toEqual(['Waiting on', 'Owner'])
    expect(within(panel).getByText('coder').className).toBe('wait-agent')
    expect(within(panel).getByText('jo.doe')).toBeTruthy()
    expect(panel.querySelector('.stage-track, .pb')).toBeNull()
    expect(within(panel).getByRole('button', { name: /^All details/ }).getAttribute('aria-expanded')).toBe('false')
    cleanup()
  }
})

it('test_details_panel_sits_first_beside_the_page_when_wide_and_before_the_side_rows_when_narrow', async () => {
  const wide = await open()
  const aside = wide.container.querySelector<HTMLElement>('aside.tp-side')!
  expect(aside.firstElementChild!.getAttribute('aria-label')).toBe('Details')
  // the path bar and its Board button keep their place: Back, path, Copy link, Board, and nothing after
  expect([...wide.container.querySelector('.tp-bar')!.children].map((c) => c.className.split(' ')[0]))
    .toEqual(['td-back', 'tp-crumbs', 'tp-board', 'tp-board'])
  cleanup()
  const narrow = await open(detail(), 390)
  const order = [...narrow.container.querySelector('.tp-main')!.children].map((el) => el.getAttribute('aria-label') ?? el.className)
  expect(order.slice(1)).toEqual(['Brief', 'Tasks · 1 of 8 done', 'Activity', 'Details', 'Decisions', 'Notes'])
})

it('test_all_details_opens_everything_the_sheet_had_in_place', async () => {
  for (const width of [1133, 390]) {
    await open(detail({}, { owner: 'jo.doe' }), width)
    const panel = detailsPanel()
    await userEvent.click(within(panel).getByRole('button', { name: /^All details/ }))
    // Everything the sheet listed, except Progress, which the brief's bar and the Tasks heading show.
    expect(dts(panel)).toEqual(['Stage', 'Change type', 'Format', 'Owner', 'Waiting on', 'Project', 'Links'])
    expect(within(panel).getByLabelText('Stage: build')).toBeTruthy()
    expect(within(panel).getByRole('combobox', { name: 'Change type' })).toBeTruthy()
    expect(within(panel).getByText('jo.doe')).toBeTruthy()
    expect(within(brief()).getByText('1 of 8 done')).toBeTruthy()
    await userEvent.click(within(panel).getByRole('button', { name: 'Fewer details' }))
    expect(dts(panel)).toEqual(['Waiting on', 'Owner'])
    cleanup()
  }
})

it('test_change_type_saves_from_the_details_panel', async () => {
  mockWidth(1133)
  let saved: unknown = null
  const body = detail()
  stubApi({
    '/api/epics/DEMO-E1': (_u: string, i?: RequestInit) => {
      if (i?.method === 'PATCH') { saved = JSON.parse(String(i.body)); return { ok: true } }
      return saved ? { ...body, epic: { ...body.epic, change_type: 'bug', change_type_source: 'manual' } } : body
    },
    '/api/projects': PROJECTS,
  })
  render(<EpicDetail epicKey="DEMO-E1" />)
  const panel = await screen.findByRole('region', { name: 'Details' })
  await userEvent.click(within(panel).getByRole('button', { name: /^All details/ }))
  await userEvent.selectOptions(within(panel).getByRole('combobox', { name: 'Change type' }), 'bug')
  await waitFor(() => expect(saved).toEqual({ change_type: 'bug' }))
  await waitFor(() => expect((within(panel).getByRole('combobox', { name: 'Change type' }) as HTMLSelectElement).value).toBe('bug'))
})

it('test_backlog_done_and_canceled_epics_render_with_todays_rules', async () => {
  // Backlog: never stalled, no task marked as without progress, the header says Backlog.
  const parked = detail({ tasks: [taskView(1, 'todo', { summary: 'Plain todo' })] },
    { column: 'backlog', stalled: false, stalled_since: null, next_up: null })
  await open(parked)
  expect(brief().querySelector('.panel-t')!.textContent).toBe('Backlog · Build')
  expect(brief().querySelector('.eb-stalled, .eb-quiet')).toBeNull()
  expect(within(brief()).getByText('Nothing next')).toBeTruthy()
  cleanup()
  // Done: the header says Done without a stage, every task folds behind Done.
  const done = detail({ tasks: [taskView(1, 'done', { summary: 'Plain todo' })] },
    { column: 'done', stalled: false, stalled_since: null, next_up: null, progress: { done: 1, total: 1 } })
  mockWidth(1133)
  stubApi({ '/api/epics/DEMO-E1': done, '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByRole('heading', { level: 1, name: 'Demo rollout' })
  expect(brief().querySelector('.panel-t')!.textContent).toBe('Done')
  expect([...tasksPanel().querySelectorAll('.et-group')].map((g) => g.textContent)).toEqual(['Done1'])
  cleanup()
  // Canceled: says so; its tasks are not listed by the read.
  stubApi({ '/api/epics/DEMO-E1': detail({ tasks: [] }, { column: 'canceled', stalled: false, stalled_since: null,
    next_up: null, progress: { done: 0, total: 0 } }), '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByRole('heading', { level: 1, name: 'Demo rollout' })
  expect(brief().querySelector('.panel-t')!.textContent).toBe('Canceled')
  expect(within(tasksPanel()).getByText('No tasks yet.')).toBeTruthy()
  expect(brief().querySelector('.prbar')).toBeNull()
})

it('test_an_older_server_without_activity_shows_its_events', async () => {
  await open(detail({ activity: undefined, last: undefined,
    events: [{ id: 2, at: NOW - 60, actor: 'a', via: 'api', kind: 'stall.cleared', payload: {} }] }, { stalled_since: undefined }))
  const panel = screen.getByRole('region', { name: 'Activity' })
  expect(panel.querySelector('.act-line')!.textContent).toBe('No longer stalled')
  expect(brief().querySelector('.eb-stalled')!.textContent).toBe('Stalled')
})

// Red keys in the brief, line by line.
const redKeys = () => [...brief().querySelectorAll('.eb-red')].map((l) => [...l.querySelectorAll('a')].map((a) => a.textContent))

it('test_a_task_key_sits_in_one_red_line_only', async () => {
  // busy: task 2 is stalled and has no progress; it is named once, in the stalled line
  await open()
  expect(redKeys()).toEqual([['2'], ['7']])
  cleanup()
  // every task with no progress is stalled: the stalled line alone
  const tasks = [
    taskView(9, 'todo', { summary: 'Plain todo', stalled: true, no_progress_since: NOW - 12 * DAY }),
    taskView(10, 'todo', { summary: 'Other', stalled: true, no_progress_since: NOW - 14 * DAY }),
  ]
  await open(detail({ tasks }))
  expect(brief().querySelector('.eb-line .eb-red')!.textContent).toBe('2 tasks are stalled: 9, 10')
  expect(brief().querySelector('.eb-quiet')).toBeNull()
  expect(redKeys()).toEqual([['9', '10']])
})

it('test_confirm_done_says_which_task_the_agent_calls_done_and_confirms_it', async () => {
  const f = stubApi({ '/api/epics/DEMO-E1': detail({}, { flags: ['awaiting_confirmation'] }), '/api/projects': PROJECTS,
    'POST /api/tasks/DEMO-6/confirm-done': taskView(6, 'done') })
  mockWidth(390)
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByRole('heading', { level: 1, name: 'Demo rollout' })
  const button = within(brief()).getByRole('button', { name: 'Confirm done' })
  // the reason sits right above the button, in the task page's voice
  const line = button.previousElementSibling!
  expect(line.textContent).toBe('The agent says task 6 is done. Is it?')
  expect(line.querySelector('a')!.getAttribute('href')).toBe('#/task/DEMO-6')
  await userEvent.click(button)
  await waitFor(() => expect(f.mock.calls.some((c) => c[0] === '/api/tasks/DEMO-6/confirm-done' && c[1]?.method === 'POST')).toBe(true))
  expect(f.mock.calls.some((c) => String(c[0]).includes('/api/epics/DEMO-E1/confirm-done'))).toBe(false)
})

it('test_confirm_done_names_every_task_waiting_for_it', async () => {
  const tasks = [...busy(), taskView(11, 'review', { summary: 'Also done', flags: ['awaiting_confirmation'] })]
  const f = stubApi({ '/api/epics/DEMO-E1': detail({ tasks }, { flags: ['awaiting_confirmation'] }), '/api/projects': PROJECTS,
    'POST /api/tasks/DEMO-6/confirm-done': taskView(6, 'done'), 'POST /api/tasks/DEMO-11/confirm-done': taskView(11, 'done') })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByRole('heading', { level: 1, name: 'Demo rollout' })
  expect(brief().querySelector('.eb-confirm-q')!.textContent).toBe('The agents say tasks 6, 11 are done. Are they?')
  await userEvent.click(within(brief()).getByRole('button', { name: 'Confirm 2 tasks done' }))
  await waitFor(() => expect(f.mock.calls.filter((c) => String(c[0]).endsWith('/confirm-done')).map((c) => c[0]))
    .toEqual(['/api/tasks/DEMO-6/confirm-done', '/api/tasks/DEMO-11/confirm-done']))
})

it('test_no_confirm_line_or_button_without_the_flag', async () => {
  await open()
  expect(brief().querySelector('.eb-confirm-q')).toBeNull()
  expect(within(brief()).queryByRole('button', { name: 'Confirm done' })).toBeNull()
})

it('test_the_confirm_button_says_how_many_tasks_it_confirms', async () => {
  const tasks = [...busy(), taskView(11, 'review', { summary: 'Also done', flags: ['awaiting_confirmation'] })]
  await open(detail({ tasks }, { flags: ['awaiting_confirmation'] }))
  expect(within(brief()).getByRole('button', { name: 'Confirm 2 tasks done' })).toBeTruthy()
  expect(within(brief()).queryByRole('button', { name: 'Confirm done' })).toBeNull()
})

it('test_a_failed_confirm_reloads_and_names_the_task_that_failed', async () => {
  // task 6 confirms, task 11 does not: after the reload 6 no longer waits, and the page names 11
  let confirmed = false
  const waiting = () => [...busy().filter((t) => t.key !== 'DEMO-6' || !confirmed),
    ...(confirmed ? [taskView(6, 'done', { summary: 'Done, to confirm' })] : []),
    taskView(11, 'review', { summary: 'Also done', flags: ['awaiting_confirmation'] })]
  const f = stubApi({
    '/api/epics/DEMO-E1': () => detail({ tasks: waiting() }, { flags: ['awaiting_confirmation'] }),
    '/api/projects': PROJECTS,
    'POST /api/tasks/DEMO-6/confirm-done': () => { confirmed = true; return taskView(6, 'done') },
    'POST /api/tasks/DEMO-11/confirm-done': () => new Response(JSON.stringify({ detail: 'no' }), { status: 422 }),
  })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByRole('heading', { level: 1, name: 'Demo rollout' })
  await userEvent.click(within(brief()).getByRole('button', { name: 'Confirm 2 tasks done' }))
  expect((await screen.findByRole('alert')).textContent).toBe('Could not confirm task 11. Try again on its own page.')
  // reloaded: only 11 still waits
  expect(brief().querySelector('.eb-confirm-q')!.textContent).toBe('The agent says task 11 is done. Is it?')
  expect(f.mock.calls.filter((c) => c[0] === '/api/epics/DEMO-E1').length).toBe(2)
})

// loopboard#133: the epic's Next says that its next task waits, until when, and its agent's whole note.
it('test_next_says_that_the_next_task_waits_and_until_when', async () => {
  const wait = { what: 'The fix is live; the count is ready later', until: null, event: null, state: 'none' as const, agent: 'bot' }
  stubApi({ '/api/projects': PROJECTS, '/api/board': board({}), '/api/epics/DEMO-E1': {
    epic: epicCard(1, 'in_progress', { next_up: { kind: 'waiting', task_key: 'DEMO-1', title: 'Count the orders', ask: null, wait } }),
    tasks: [taskView(1, 'waiting', { wait })], events: [] } })
  render(<EpicDetail epicKey="DEMO-E1" />)
  const next = (await screen.findByText('Next', { selector: 'dt' })).nextElementSibling!
  expect(next.textContent).toBe('Waiting DEMO-1 waits, nothing scheduled: Count the ordersBot says: The fix is live; the count is ready later')
  expect(document.querySelector('.et-group')!.textContent).toBe('Waiting1')
})
