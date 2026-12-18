import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TaskDetail from './TaskDetail'
import { clearToken } from '../token'
import { mockWidth, posts, stubApi, taskView } from '../test/api'
import { QUEUE } from '../runnerQueueCopy'
import { actionsPanel, openDetails } from '../test/taskPage'

beforeEach(() => clearToken())
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const link = (id: number, source: string, title: string, category: string, extra: Record<string, unknown> = {}) => ({
  id, ref: `${source}:${id}`, source, external_id: String(id), title, url: `https://x.test/${id}`, status_category: category,
  category, owner: null, waiting_on: null, last_activity_at: 1, merged_at: null, live_at: null, stalled: false, ...extra,
})

function detail(extra: Record<string, unknown> = {}) {
  return {
    ...taskView(41, 'review', {
      summary: 'Pin the runtime', description: 'Pin it in one place.', done_when: 'Checks pass on main.',
      waiting_on: 'human:owner', reporter: 'planner', flags: ['merged_not_live'],
      reason: 'Review: a linked PR is merged but not live yet',
      links_summary: { kanban: { count: 1, state: 'done' }, github: { count: 1, state: 'merged' } },
    }),
    merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1,
    links: [link(1, 'kanban', 'Pin card', 'done'), link(2, 'github', 'Pin PR', 'review', { merged_at: 5 })],
    events: [{ id: 1, at: 1, actor: 'owner', via: 'api', kind: 'task.created', payload: {} }],
    ...extra,
  }
}
// Every property sits in the Details panel on the page; Move, Cancel task and Confirm done in the actions panel
// (loopboard#55).
function mainOrder() {
  return [...document.querySelector('.tp-main')!.children].map((el) => el.getAttribute('aria-label') ?? el.tagName)
}
const noLinks = (extra: Record<string, unknown> = {}) =>
  detail({ status: 'todo', flags: [], reason: 'Moved by hand', links_summary: {}, links: [], ...extra })

it('test_task_detail_shows_reason_and_links', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail() })
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Pin the runtime')
  expect(within(screen.getByRole('navigation', { name: 'Breadcrumb' })).getByText('DEMO-41')).toBeTruthy()
  expect(document.querySelector('.td-head a.td-epic')!.getAttribute('href')).toBe('#/epic/DEMO-E1')
  const brief = screen.getByRole('region', { name: 'Brief' })
  expect(brief.querySelector('.panel-h h2')!.textContent).toBe('Review · waits for release')
  // No goal: What is the description (not an auto stub); Now is the derived reason.
  expect(within(brief).getByText('Pin it in one place.')).toBeTruthy()
  expect(within(brief).getByText('Review: a linked PR is merged but not live yet')).toBeTruthy()
  expect(screen.getByText('No decisions')).toBeTruthy()
  expect(within(screen.getByRole('region', { name: 'Activity' })).getByText('Task created')).toBeTruthy()
  const sheet = await openDetails()
  expect(within(sheet).getByText('Review', { selector: '.td-props .status' })).toBeTruthy()
  const side = within(sheet).getByRole('complementary', { name: 'Properties' })
  expect(side.querySelector('.wait-human')!.textContent).toBe('you')
  expect(within(side).getByText('coder')).toBeTruthy()
  expect(within(sheet).getByText('Pin it in one place.')).toBeTruthy()
  expect(within(sheet).getByText('Description')).toBeTruthy()
  expect(within(sheet).getByText('Review: a linked PR is merged but not live yet')).toBeTruthy()
  const rows = within(within(sheet).getByRole('table')).getAllByRole('row')
  expect(rows).toHaveLength(2)
  const pr = within(rows[1]).getByRole('link')
  expect(pr.textContent).toContain('Pin PR')
  expect(pr.getAttribute('href')).toBe('https://x.test/2')
  expect(pr.getAttribute('target')).toBe('_blank')
  expect(pr.getAttribute('rel')).toBe('noopener noreferrer')
  expect(rows[1].textContent).toContain('merged, not live')
  expect(rows[0].textContent).toContain('done')
})

it('test_status_menu_hidden_for_linked_task', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail() })
  const r = render(<TaskDetail taskKey="DEMO-41" />)
  const acts = await actionsPanel(true)
  expect(within(acts).queryByRole('button', { name: 'Move ▾' })).toBeNull()
  expect(within(acts).getByRole('button', { name: 'Cancel task' })).toBeTruthy()
  r.unmount()
  let status = 'todo'
  const f = stubApi({
    '/api/tasks/DEMO-41': () => noLinks({ status }),
    'POST /api/tasks/DEMO-41/status': (_u: string, i?: RequestInit) => { status = JSON.parse(String(i!.body)).status; return {} },
  })
  render(<TaskDetail taskKey="DEMO-41" />)
  await openDetails()
  await userEvent.click(within(await actionsPanel()).getByRole('button', { name: 'Move ▾' }))
  expect(screen.getAllByRole('menuitem').map((m) => m.textContent)).toEqual(['In progress', 'Review', 'Done'])
  await userEvent.click(screen.getByRole('menuitem', { name: 'In progress' }))
  await waitFor(() => expect(posts(f)).toEqual([{ url: '/api/tasks/DEMO-41/status', body: { status: 'in_progress' } }]))
  await waitFor(() => expect(screen.getByText('In progress', { selector: '.td-props .status' })).toBeTruthy())
  expect(screen.getByText('In progress', { selector: '.td-brief .panel-h h2' })).toBeTruthy()
})

it('test_confirm_done_button_only_when_awaiting', async () => {
  stubApi({ '/api/tasks/DEMO-41': noLinks() })
  const r = render(<TaskDetail taskKey="DEMO-41" />)
  await openDetails()
  expect(screen.queryByRole('button', { name: 'Confirm done' })).toBeNull()
  r.unmount()
  let confirmed = false
  const f = stubApi({
    '/api/tasks/DEMO-41': () => confirmed ? noLinks({ status: 'done' })
      : noLinks({ status: 'review', flags: ['awaiting_confirmation'], reason: 'Done by an agent; waiting for a human to confirm' }),
    'POST /api/tasks/DEMO-41/confirm-done': () => { confirmed = true; return {} },
  })
  render(<TaskDetail taskKey="DEMO-41" />)
  await openDetails()
  await userEvent.click(await screen.findByRole('button', { name: 'Confirm done' }))
  await waitFor(() => expect(posts(f).map((p) => p.url)).toEqual(['/api/tasks/DEMO-41/confirm-done']))
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Confirm done' })).toBeNull())
})

it('test_cancel_task_asks_first', async () => {
  const f = stubApi({ '/api/tasks/DEMO-41': noLinks(), 'POST /api/tasks/DEMO-41/status': {} })
  render(<TaskDetail taskKey="DEMO-41" />)
  await actionsPanel(true)
  await userEvent.click(await screen.findByRole('button', { name: 'Cancel task' }))
  expect(posts(f)).toEqual([])
  await userEvent.click(screen.getByRole('button', { name: 'Keep it' }))
  expect(screen.queryByRole('button', { name: 'Yes, cancel DEMO-41' })).toBeNull()
  await userEvent.click(screen.getByRole('button', { name: 'Cancel task' }))
  await userEvent.click(screen.getByRole('button', { name: 'Yes, cancel DEMO-41' }))
  await waitFor(() => expect(posts(f)).toEqual([{ url: '/api/tasks/DEMO-41/status', body: { status: 'canceled' } }]))
})

it('test_unknown_task_says_so', async () => {
  stubApi({ '/api/tasks/DEMO-9': new Response('{}', { status: 404 }) })
  render(<TaskDetail taskKey="DEMO-9" />)
  expect((await screen.findByRole('alert')).textContent).toBe('Could not load the task.')
})

it('test_answer_box_first_and_epic_next_step', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail({
    epic_next_step: 'Write the plan.',
    epic_next_up: { kind: 'todo', task_key: 'DEMO-42', title: 'Write the plan', ask: null },
    ask: { ask_kind: 'decide', question: 'Ship it now?', answer_how: 'Reply to your agent:', reply_code: 'ship DEMO-41',
      auto: false, missing_question: false },
  }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Pin the runtime')
  // The question card comes right after the brief.
  expect(mainOrder().slice(0, 3)).toEqual(['H1', 'Brief', 'Your answer'])
  const box = screen.getByRole('region', { name: 'Your answer' })
  expect(box.querySelector('.panel-h h2')!.textContent).toBe('Waiting on you · ship DEMO-41')
  expect(box.querySelector('.q')!.textContent).toBe('Ship it now?')
  expect(box.querySelector('.code')!.textContent).toBe('ship DEMO-41')
  const sheet = await openDetails()
  expect([...sheet.querySelectorAll('.td-h')].map((h) => h.textContent)).toContain('Description')
  const line = sheet.querySelector('.td-next')!
  expect(line.textContent).toBe('Epic DEMO-E1 · next step DEMO-42 is next to do: Write the plan')
  expect(line.querySelector('a')!.getAttribute('href')).toBe('#/task/DEMO-42')
  expect(within(sheet).queryByText('Write the plan.')).toBeNull()  // the hand-written line is no longer shown
})

it('test_no_epic_next_step_line_when_the_epic_has_nothing_next', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail({ epic_next_step: 'Write the plan.', epic_next_up: null }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Pin the runtime')
  const sheet = await openDetails()
  expect(sheet.querySelector('.td-next')).toBeNull()
  expect(within(sheet).queryByText('Write the plan.')).toBeNull()
})

it('test_no_answer_box_without_ask', async () => {
  stubApi({ '/api/tasks/DEMO-41': noLinks({ ask: null }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Pin the runtime')
  expect(screen.queryByText('Your answer')).toBeNull()
})

it('test_confirm_done_needs_the_flag_not_the_kind', async () => {
  stubApi({ '/api/tasks/DEMO-41': noLinks({
    ask: { ask_kind: 'confirm', question: 'Is the demo good?', answer_how: 'Reply to your agent:', reply_code: 'ok DEMO-41',
      auto: false, missing_question: false },
  }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Is the demo good?')
  expect(screen.queryByRole('button', { name: 'Confirm done' })).toBeNull()
  expect(screen.getByRole('region', { name: 'Your answer' }).querySelector('.code')!.textContent).toBe('ok DEMO-41')
})

it('test_task_detail_lists_decisions_read_only', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail({ decisions: [{ id: 1, reply_code: 'D-1', question: 'Ship the demo on Friday?', status: 'open', task_key: 'DEMO-1', options: ['a) yes', 'b) no'], pick: null, target: null, answer: null, answered_by: null, answered_via: null, answered_at: null, outcome_evidence: null }] }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Pin the runtime')
  expect(screen.getByRole('heading', { name: 'Decisions' })).toBeTruthy()
  expect(screen.getByText('Ship the demo on Friday?')).toBeTruthy()
  expect(document.querySelectorAll('.side-decisions input, .side-decisions textarea, .side-dec button')).toHaveLength(0)
})

it('test_task_detail_without_decisions_shows_empty_state', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail() })
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Pin the runtime')
  expect(screen.getByRole('heading', { name: 'Decisions' })).toBeTruthy()
  expect(within(screen.getByRole('region', { name: 'Decisions' })).getByText('No decisions')).toBeTruthy()
  expect(document.querySelectorAll('.side-decisions button')).toHaveLength(0)
})

it('test_issue_link_is_named_issue', async () => {
  stubApi({ '/api/tasks/DEMO-41': noLinks({
    links_summary: { 'github-issues': { count: 1, state: 'todo' } },
    links: [link(3, 'github-issues', 'Export fails', 'todo')],
  }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  const sheet = await openDetails()
  const rows = within(within(sheet).getByRole('table')).getAllByRole('row')
  expect(within(rows[0]).getByRole('link').textContent).toBe('◉ Issue "Export fails"')
})

it('test_paperclip_link_is_named_paperclip', async () => {
  stubApi({ '/api/tasks/DEMO-41': noLinks({
    links_summary: { paperclip: { count: 1, state: 'in_progress' } },
    links: [link(4, 'paperclip', 'Fix the login page', 'in_progress')],
  }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  const sheet = await openDetails()
  const rows = within(within(sheet).getByRole('table')).getAllByRole('row')
  expect(within(rows[0]).getByRole('link').textContent).toBe('📎 Paperclip "Fix the login page"')
})

it('test_task_detail_evidence_above_links', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail({
    evidence_missing: ['plan'],
    evidence: { stage: 'review', missing: ['plan'], checks: [
      { rule: 'tracker', ok: true, ref: 'github-issues:acme/app#12' }, { rule: 'design', ok: true, ref: 'designs/Pin - Design.md', from: 'epic' },
      { rule: 'plan', ok: false }, { rule: 'pr', ok: true, ref: 'github:2' }], exempt: [] },
  }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await openDetails()
  const side = screen.getByRole('complementary', { name: 'Properties' })
  const block = within(side).getByRole('list', { name: 'Evidence' })
  expect(within(block).getByText('No plan note linked')).toBeTruthy()
  expect(within(block).getByText('designs/Pin - Design.md')).toBeTruthy()
  const names = [...side.querySelectorAll('dt')].map((d) => d.textContent)
  expect(names.indexOf('Evidence')).toBe(names.indexOf('Links') - 1)
})

it('test_task_detail_without_evidence_has_no_block', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail({ evidence: null }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await openDetails()
  expect(screen.queryByRole('list', { name: 'Evidence' })).toBeNull()
  expect([...document.querySelectorAll('.td-props dt')].map((d) => d.textContent)).not.toContain('Evidence')
})

it('test_task_page_label_names_the_orca_ask', async () => {
  const ask = { task_key: 'DEMO-41', kind: 'input', text: 'Merge PR #238 to start the test?', source: 'orca', ref: 'bot#105', url: null }
  stubApi({ '/api/tasks/DEMO-41': noLinks({ flags: ['blocked_needs_input'], needs_input: [ask] }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await openDetails()
  const list = await screen.findByRole('list', { name: 'Needs your input' })
  expect(within(list).getByText('Merge PR #238 to start the test?')).toBeTruthy()
  expect(within(list).getByText('Answer in Orca · bot#105')).toBeTruthy()
  expect(within(list).queryByRole('link', { name: 'DEMO-41' })).toBeNull()
})

// ---- Task page F (docs/design-task-page-f.md, slice 1) ----

const REVIEW = { pr: 'github:7', url: 'https://x.test/7', runner: 'orca', target: 'orca:bot#3', relay: null }
const queue = (extra: Record<string, unknown> = {}) => ({ runner: 'orca', target: 'orca:bot#3', tracked_only: false,
  source_url: null, review: REVIEW, can_send: true, messages: [], ...extra })
const ev = (id: number, at: number, kind = 'task.updated', payload: Record<string, unknown> = { goal: { from: null, to: `g${id}` } }) =>
  ({ type: 'event', id, at, actor: 'owner', via: 'api', kind, payload })
const decision = (id: number, status: string, extra: Record<string, unknown> = {}) => ({ id, reply_code: `D-${id}`,
  question: `Question ${id}?`, status, task_key: 'DEMO-41', options: [], pick: null, target: null, answer: status === 'open' ? null : 'yes',
  answered_by: status === 'open' ? null : 'owner@example.com', answered_via: null, answered_at: null, outcome_evidence: null, ...extra })

function full(extra: Record<string, unknown> = {}) {
  return detail({
    status: 'in_progress', flags: [], waiting_on: 'human:owner', reason: 'In progress: a linked item is running', goal: 'Read rulings.',
    links_summary: { orca: { count: 1, state: 'in_progress' }, github: { count: 3, state: 'review' } },
    links: [
      link(3, 'orca', 'Reader run', 'in_progress', { owner: 'agent:bot', next_step: 'Reader v2 in checks.', last_activity_at: 50 }),
      { ...link(7, 'github', 'District pages', 'review', { waiting_on: 'human:owner' }), ref: 'github:7' },
      link(8, 'github', 'Reader v2', 'review', { waiting_on: 'source:CI' }),
      link(9, 'github', 'Old fix', 'done', { merged_at: 2, live_at: 3 }),
    ],
    ask: { ask_kind: 'decide', question: 'Merge it?', answer_how: 'Reply to your agent:', reply_code: 'D-7', auto: false,
      missing_question: false },
    decisions: [decision(7, 'open'), decision(6, 'answered')],
    activity: [ev(6, 60), ev(5, 50), ev(4, 40), ev(3, 30), ev(2, 20), ev(1, 10)], activity_total: 6,
    ...extra,
  })
}
const pageRoutes = (task: unknown, q: unknown = queue()) => ({
  'GET /api/tasks/DEMO-41': task, 'GET /api/tasks/DEMO-41/messages': q,
  '/api/epics/DEMO-E1': { epic: { key: 'DEMO-E1', title: 'Risk check', goal: 'A public lookup.' } },
})
const brief = () => screen.getByRole('region', { name: 'Brief' })

it('test_wide_layout_left_column_order', async () => {
  mockWidth(1133)
  stubApi(pageRoutes(full()))
  render(<TaskDetail taskKey="DEMO-41" />)
  await actionsPanel()
  expect(mainOrder()).toEqual(['H1', 'Brief', 'Your answer', 'Actions', 'Pull requests', 'Activity'])
})

it('test_every_section_is_a_panel_with_its_heading_inside', async () => {
  mockWidth(1440)
  stubApi(pageRoutes(full()))
  render(<TaskDetail taskKey="DEMO-41" />)
  await actionsPanel()
  const sections = [...document.querySelectorAll('.tp-main > :not(h1), .tp-side > *')]
  expect(sections.length).toBe(9)
  for (const s of sections) {
    expect(s.tagName).toBe('SECTION')
    expect(s.classList.contains('panel')).toBe(true)
    expect(s.firstElementChild!.className).toBe('panel-h')
  }
  // Only what waits on him is amber: the question card, and the actions panel while a PR waits on his review.
  expect([...document.querySelectorAll('.panel-you')].map((s) => s.getAttribute('aria-label'))).toEqual(['Your answer', 'Actions'])
})

it('test_sidebar_only_at_wide', async () => {
  mockWidth(1133)
  stubApi(pageRoutes(full()))
  const r = render(<TaskDetail taskKey="DEMO-41" />)
  const side = await screen.findByRole('complementary', { name: 'Details, decisions, epic and notes' })
  expect([...side.querySelectorAll('.panel-h h2')].map((h) => h.textContent)).toEqual(['Details', 'Decisions', 'Epic', 'Notes'])
  expect(screen.queryByRole('region', { name: 'Decisions · Epic · Notes' })).toBeNull()
  r.unmount()
  mockWidth(390)
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByRole('region', { name: 'Decisions · Epic · Notes' })
  expect(screen.queryByRole('complementary', { name: 'Details, decisions, epic and notes' })).toBeNull()
})

it('test_narrow_order_and_rows', async () => {
  mockWidth(390)
  stubApi(pageRoutes(full()))
  render(<TaskDetail taskKey="DEMO-41" />)
  await actionsPanel()
  expect(mainOrder()).toEqual(['H1', 'Brief', 'Your answer', 'Actions', 'Pull requests', 'Details', 'Decisions · Epic · Notes', 'Activity'])
  const act = screen.getByRole('region', { name: 'Activity' })
  // The newest 4 rows, oldest first, and the whole log one tap away.
  expect([...act.querySelectorAll('.act-row:not(.act-ask) .act-time')]).toHaveLength(4)
  await userEvent.click(within(act).getByRole('button', { name: 'All 6 updates' }))
  expect([...act.querySelectorAll('.act-row:not(.act-ask)')]).toHaveLength(6)
})

it('test_embedded_uses_narrow_layout', async () => {
  mockWidth(1440)
  stubApi(pageRoutes(full()))
  render(<TaskDetail taskKey="DEMO-41" embedded />)
  await screen.findByRole('region', { name: 'Decisions · Epic · Notes' })
  expect(screen.queryByRole('complementary', { name: 'Details, decisions, epic and notes' })).toBeNull()
  expect(document.querySelector('.task-page')!.tagName).toBe('SECTION')
})

it('test_release_task_shows_grey_wait_and_no_answer_box', async () => {
  mockWidth(1133)
  const release = full({
    status: 'review', flags: ['merged_not_live'], waiting_on: 'human:owner', reason: 'Review: a linked PR is merged but not live yet',
    links: [link(7, 'github', 'District pages', 'review', { merged_at: 5, waiting_on: 'human:owner' }),
      link(9, 'github', 'Old fix', 'done', { merged_at: 2, live_at: 3 })],
    ask: { ask_kind: 'release', question: '2 merged, waiting for the release', answer_how: null, reply_code: 'D-9', auto: true,
      missing_question: false },
    decisions: [],
  })
  stubApi(pageRoutes(release, queue({ runner: null, target: null, review: null })))
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByRole('region', { name: 'Brief' })
  expect(brief().querySelector('.panel-h h2')!.textContent).toBe('Review · waits for release')
  expect(within(brief()).getByText('Waits for the release')).toBeTruthy()
  expect(screen.queryByRole('region', { name: 'Your answer' })).toBeNull()
  expect(document.querySelector('.prtag')!.textContent).toBe('Merged, not live')
  expect(document.querySelectorAll('.tone-you, .panel-you, .wait-human')).toHaveLength(0)
})

it('test_no_question_card_without_ask', async () => {
  mockWidth(1133)
  stubApi(pageRoutes(full({ ask: null, waiting_on: 'agent:bot' })))
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByRole('region', { name: 'Brief' })
  expect(screen.queryByRole('region', { name: 'Your answer' })).toBeNull()
  // The PR still waits on his review, so the actions panel is amber; no question card, and no row pointing at one.
  await waitFor(() => expect([...document.querySelectorAll('.panel-you')].map((s) => s.getAttribute('aria-label'))).toEqual(['Actions']))
  expect(screen.queryByText(/Waiting on you, above/)).toBeNull()
})

it('test_details_panel_holds_properties_and_the_actions_panel_move_cancel_confirm', async () => {
  mockWidth(1133)
  stubApi(pageRoutes(noLinks({ status: 'review', flags: ['awaiting_confirmation'], labels: ['ops'], acceptance_criteria: ['Tests pass'] })))
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByRole('region', { name: 'Brief' })
  expect(screen.queryByRole('complementary', { name: 'Properties' })).toBeNull()
  // No `…` button and no sheet: the details are a panel on the page.
  expect(screen.queryByRole('button', { name: 'Details' })).toBeNull()
  const sheet = await openDetails()
  const props = within(sheet).getByRole('complementary', { name: 'Properties' })
  expect([...props.querySelectorAll('dt')].map((d) => d.textContent)).toEqual([
    'Status', 'Type', 'Change type', 'Priority', 'Owner', 'Waiting on', 'Project', 'Epic', 'Labels', 'Refs', 'Format', 'Links',
    'Created', 'Updated'])
  expect(within(sheet).getByText('Tests pass')).toBeTruthy()
  expect(within(sheet).queryAllByRole('button', { name: /^(Move|Cancel task|Confirm done)/ })).toHaveLength(0)
  const acts = await actionsPanel(true)
  expect(within(acts).getByRole('button', { name: 'Move ▾' })).toBeTruthy()
  expect(within(acts).getByRole('button', { name: 'Cancel task' })).toBeTruthy()
  expect(within(acts).getByRole('button', { name: 'Confirm done' })).toBeTruthy()
})

it('test_activity_oldest_first_and_loads_earlier', async () => {
  mockWidth(1133)
  const page0 = Array.from({ length: 10 }, (_, i) => ev(14 - i, 100 - i))
  const page1 = Array.from({ length: 4 }, (_, i) => ev(4 - i, 90 - i))
  const f = stubApi({
    ...pageRoutes(null),
    'GET /api/tasks/DEMO-41': (u: string) => noLinks({ activity: u.includes('activity_offset=10') ? page1 : page0, activity_total: 14 }),
  })
  render(<TaskDetail taskKey="DEMO-41" />)
  const act = await screen.findByRole('region', { name: 'Activity' })
  expect(act.querySelector('.panel-aside')!.textContent).toBe('oldest first')
  const ids = () => [...act.querySelectorAll('.act-row')].map((r) => r.getAttribute('data-id'))
  expect(ids()).toEqual(['e5', 'e6', 'e7', 'e8', 'e9', 'e10', 'e11', 'e12', 'e13', 'e14'])
  await userEvent.click(within(act).getByRole('button', { name: '4 earlier updates' }))
  await waitFor(() => expect(ids()).toEqual(['e1', 'e2', 'e3', 'e4', 'e5', 'e6', 'e7', 'e8', 'e9', 'e10', 'e11', 'e12', 'e13', 'e14']))
  expect(f.mock.calls.some((c) => String(c[0]).includes('activity_offset=10') && String(c[0]).includes('activity_limit=10'))).toBe(true)
  expect(within(act).queryByRole('button', { name: /earlier updates/ })).toBeNull()
})

it('test_open_question_row_in_activity', async () => {
  mockWidth(1133)
  stubApi(pageRoutes(full()))
  render(<TaskDetail taskKey="DEMO-41" />)
  const act = await screen.findByRole('region', { name: 'Activity' })
  const rows = [...act.querySelectorAll('.act-row')]
  expect(rows[rows.length - 1].textContent).toContain('Asked D-7 (Waiting on you, above)')
  expect(rows[rows.length - 1].className).toContain('act-ask')
})

// The review's Merge, Send back and Close are the actions panel's (loopboard#55), not the PR row's: the panel asks the
// review's question, so the page asks it once.
it('test_review_actions_are_the_actions_panel_and_the_pr_row_has_none', async () => {
  mockWidth(1133)
  stubApi(pageRoutes(full()))
  render(<TaskDetail taskKey="DEMO-41" />)
  const panel = await actionsPanel()
  await waitFor(() => expect(within(panel).getByRole('group', { name: 'Main actions' }).textContent).toBe('MergeSend backMore'))
  expect(panel.querySelector('.panel-h h2')!.textContent).toBe('Waiting on you · Merge PR 7?')
  await userEvent.click(within(panel).getByRole('button', { name: 'More' }))
  // Switched off, the nudge says so, and Ask for revision keeps its own button.
  expect(within(within(panel).getByRole('group', { name: 'More actions' })).getAllByRole('button').map((b) => b.textContent))
    .toEqual(['Close', 'Nudge', 'Ask to validate', 'Ask for revision', 'Confirm done', 'Cancel task'])
  expect(document.querySelectorAll('.pr-row button')).toHaveLength(0)
})

// A session that may not send (not the owner): the agent's actions stay on the page, disabled, with why (loopboard#55).
it('test_a_session_that_may_not_send_sees_the_actions_disabled_with_why', async () => {
  mockWidth(1133)
  stubApi(pageRoutes(full(), queue({ can_send: false })))
  render(<TaskDetail taskKey="DEMO-41" />)
  const panel = await actionsPanel(true)
  for (const name of ['Nudge', 'Ask to validate']) {
    await waitFor(() => expect(within(panel).getByRole('button', { name }).matches(':disabled')).toBe(true))
  }
  expect(within(panel).getAllByText(QUEUE.forbidden)).toHaveLength(1)
  expect(document.querySelectorAll('.pr-row button')).toHaveLength(0)
})

// ---- Runner progress (slice 2A) ----

it('test_sync_changes_fold_and_load_all', async () => {
  mockWidth(1133)
  const line = { type: 'progress', id: 1, at: 70, item_id: 3, ref: 'e1', by: 'bot', kind: 'comment',
    text: 'Reel scheduled for Thursday.', source: 'orca', external_id: '3', item: null }
  const flip = ev(9, 65, 'task.updated', { waiting_on: { from: 'agent:bot', to: 'human:owner' } })
  const f = stubApi(pageRoutes(null))
  f.mockImplementation(async (u: string) => {
    const all = String(u).includes('changes=all')
    const body = String(u).split('?')[0] === '/api/tasks/DEMO-41'
      ? full({ activity: all ? [line, flip, ev(6, 60)] : [line, ev(6, 60)], activity_total: all ? 3 : 2, sync_hidden: 1, last: line })
      : String(u).includes('/messages') ? queue() : { epic: { key: 'DEMO-E1', title: 'Risk check', goal: 'g' } }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(<TaskDetail taskKey="DEMO-41" />)
  const act = await screen.findByRole('region', { name: 'Activity' })
  // The brief's Last is the runner's newest line.
  await waitFor(() => expect(brief().querySelector('.brief-last')!.textContent).toContain('Bot: Reel scheduled for Thursday.'))
  expect(act.querySelector('[data-id="p1"]')).toBeTruthy()
  expect(act.querySelector('[data-id="e9"]')).toBeNull()
  await userEvent.click(within(act).getByRole('button', { name: 'Show sync changes (1 hidden)' }))
  await waitFor(() => expect(act.querySelector('[data-id="e9"]')).toBeTruthy())
  expect(f.mock.calls.some((c) => String(c[0]).startsWith('/api/tasks/DEMO-41?') && String(c[0]).includes('changes=all'))).toBe(true)
  expect(within(act).getByRole('button', { name: 'Hide sync changes' })).toBeTruthy()
})

// Issue #24: showing the sync changes (here a source text change, newer than the line) leaves Last on the agent's line.
it('test_last_keeps_the_agent_line_while_sync_changes_show', async () => {
  mockWidth(1133)
  const line = { type: 'progress', id: 1, at: 70, item_id: 3, ref: 'e1', by: 'bot', kind: 'comment',
    text: 'Reel scheduled for Thursday.', source: 'orca', external_id: '3', item: null }
  const text = { ...ev(9, 90, 'item.updated', { text_changed: true }), subject_type: 'item', sync: true,
    item: { source: 'github-issues', title: 'Cards get text', url: null, external_id: 'o/r#8' } }
  const f = stubApi(pageRoutes(null))
  f.mockImplementation(async (u: string) => {
    const all = String(u).includes('changes=all')
    const body = String(u).split('?')[0] === '/api/tasks/DEMO-41'
      ? full({ activity: all ? [text, line, ev(6, 60)] : [line, ev(6, 60)], activity_total: all ? 3 : 2, sync_hidden: 1, last: line })
      : String(u).includes('/messages') ? queue() : { epic: { key: 'DEMO-E1', title: 'Risk check', goal: 'g' } }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(<TaskDetail taskKey="DEMO-41" />)
  const act = await screen.findByRole('region', { name: 'Activity' })
  await waitFor(() => expect(brief().querySelector('.brief-last')!.textContent).toContain('Bot: Reel scheduled for Thursday.'))
  await userEvent.click(within(act).getByRole('button', { name: 'Show sync changes (1 hidden)' }))
  await waitFor(() => expect(act.querySelector('[data-id="e9"]')).toBeTruthy())
  expect(brief().querySelector('.brief-last')!.textContent).toContain('Bot: Reel scheduled for Thursday.')
  expect(brief().querySelector('.brief-last')!.textContent).not.toContain('Text: changed')
})

// Issue #29: Last is the row the Worker picked from the whole history, even when the first page holds none of it.
it('test_last_is_the_servers_row_when_the_first_page_has_none', async () => {
  mockWidth(1133)
  const line = { type: 'progress', id: 1, at: 70, item_id: 3, ref: 'e1', by: 'bot', kind: 'comment',
    text: 'Reel scheduled for Thursday.', source: 'orca', external_id: '3', item: null }
  const labels = (id: number, at: number) => ({ ...ev(id, at, 'item.updated', { labels: { from: [], to: [`l${id}`] } }),
    subject_type: 'item', item: { source: 'github', title: 'Reel PR', url: null, external_id: 'o/r#5' } })
  stubApi(pageRoutes(full({ activity: [labels(21, 95), labels(22, 90)], activity_total: 12, last: line })))
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByRole('region', { name: 'Activity' })
  await waitFor(() => expect(brief().querySelector('.brief-last')!.textContent).toContain('Bot: Reel scheduled for Thursday.'))
  expect(brief().querySelector('.brief-last')!.textContent).not.toContain('Labels')
})

it('test_last_two_lines_on_the_phone_one_line_wide', async () => {
  const line = { type: 'progress', id: 1, at: 70, item_id: 3, ref: 'e1', by: 'bot', kind: 'comment',
    text: 'Reel scheduled for Thursday.', source: 'orca', external_id: '3', item: null }
  for (const [w, cls] of [[390, 'brief-last two'], [1133, 'brief-last']] as const) {
    mockWidth(w)
    stubApi(pageRoutes(full({ last: line })))
    const { unmount } = render(<TaskDetail taskKey="DEMO-41" />)
    await actionsPanel()
    await waitFor(() => expect(brief().querySelector('.brief-last')).toBeTruthy())
    expect(brief().querySelector('.brief-last')!.className).toBe(cls)
    unmount()
  }
})
