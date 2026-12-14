import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TaskDetail from './TaskDetail'
import { clearToken } from '../token'
import { posts, stubApi, taskView } from '../test/api'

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
const noLinks = (extra: Record<string, unknown> = {}) =>
  detail({ status: 'todo', flags: [], reason: 'Moved by hand', links_summary: {}, links: [], ...extra })

it('test_task_detail_shows_reason_and_links', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail() })
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Pin the runtime')
  expect(screen.getByText('DEMO-41')).toBeTruthy()
  expect(screen.getByText('Review', { selector: '.td-head .status' })).toBeTruthy()
  const side = document.querySelector('.td-side')!
  expect(side.querySelector('.wait-human')!.textContent).toBe('you')
  expect(within(side as HTMLElement).getByText('coder')).toBeTruthy()
  expect(document.querySelector('.td-head a.td-epic')!.getAttribute('href')).toBe('#/epic/DEMO-E1')
  expect(screen.getByText('Pin it in one place.')).toBeTruthy()
  expect(screen.getByText('Description')).toBeTruthy()
  expect(screen.getByText('No goal yet — Hermes fills this when it files the work.')).toBeTruthy()
  expect(screen.getByText('No decisions linked.')).toBeTruthy()
  expect(screen.getByText('Review: a linked PR is merged but not live yet')).toBeTruthy()
  const rows = within(screen.getByRole('table')).getAllByRole('row')
  expect(rows).toHaveLength(2)
  const pr = within(rows[1]).getByRole('link')
  expect(pr.textContent).toContain('Pin PR')
  expect(pr.getAttribute('href')).toBe('https://x.test/2')
  expect(pr.getAttribute('target')).toBe('_blank')
  expect(pr.getAttribute('rel')).toBe('noopener noreferrer')
  expect(rows[1].textContent).toContain('merged, not live')
  expect(rows[0].textContent).toContain('done')
  expect(screen.getByText('Task created')).toBeTruthy()
})

it('test_status_menu_hidden_for_linked_task', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail() })
  const r = render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Pin the runtime')
  expect(screen.queryByRole('button', { name: 'Move ▾' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Cancel task' })).toBeTruthy()
  r.unmount()
  let status = 'todo'
  const f = stubApi({
    '/api/tasks/DEMO-41': () => noLinks({ status }),
    'POST /api/tasks/DEMO-41/status': (_u: string, i?: RequestInit) => { status = JSON.parse(String(i!.body)).status; return {} },
  })
  render(<TaskDetail taskKey="DEMO-41" />)
  await userEvent.click(await screen.findByRole('button', { name: 'Move ▾' }))
  expect(screen.getAllByRole('menuitem').map((m) => m.textContent)).toEqual(['In progress', 'Review', 'Done'])
  await userEvent.click(screen.getByRole('menuitem', { name: 'In progress' }))
  await waitFor(() => expect(posts(f)).toEqual([{ url: '/api/tasks/DEMO-41/status', body: { status: 'in_progress' } }]))
  await waitFor(() => expect(screen.getByText('In progress', { selector: '.td-head .status' })).toBeTruthy())
})

it('test_confirm_done_button_only_when_awaiting', async () => {
  stubApi({ '/api/tasks/DEMO-41': noLinks() })
  const r = render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Pin the runtime')
  expect(screen.queryByRole('button', { name: 'Confirm done' })).toBeNull()
  r.unmount()
  let confirmed = false
  const f = stubApi({
    '/api/tasks/DEMO-41': () => confirmed ? noLinks({ status: 'done' })
      : noLinks({ status: 'review', flags: ['awaiting_confirmation'], reason: 'Done by an agent; waiting for a human to confirm' }),
    'POST /api/tasks/DEMO-41/confirm-done': () => { confirmed = true; return {} },
  })
  render(<TaskDetail taskKey="DEMO-41" />)
  await userEvent.click(await screen.findByRole('button', { name: 'Confirm done' }))
  await waitFor(() => expect(posts(f).map((p) => p.url)).toEqual(['/api/tasks/DEMO-41/confirm-done']))
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Confirm done' })).toBeNull())
})

it('test_cancel_task_asks_first', async () => {
  const f = stubApi({ '/api/tasks/DEMO-41': noLinks(), 'POST /api/tasks/DEMO-41/status': {} })
  render(<TaskDetail taskKey="DEMO-41" />)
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
    ask: { ask_kind: 'decide', question: 'Ship it now?', answer_how: 'Reply to your agent:', reply_code: 'ship DEMO-41',
      auto: false, missing_question: false },
  }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Pin the runtime')
  const heads = [...document.querySelectorAll('.td-h')].map((h) => h.textContent)
  expect(heads).toContain('Description')
  expect(document.querySelector('.td-next')!.textContent).toContain('Epic DEMO-E1 · next step')
  const box = screen.getByRole('region', { name: 'Your answer' })
  expect(box.querySelector('.q')!.textContent).toBe('Ship it now?')
  expect(box.querySelector('.code')!.textContent).toBe('ship DEMO-41')
  expect(screen.getByText('Write the plan.')).toBeTruthy()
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
  expect(document.querySelectorAll('.decisions button, .decisions input, .decisions textarea')).toHaveLength(0)
})

it('test_task_detail_without_decisions_shows_empty_state', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail() })
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Pin the runtime')
  expect(screen.getByRole('heading', { name: 'Decisions' })).toBeTruthy()
  expect(screen.getByText('No decisions linked.')).toBeTruthy()
  expect(document.querySelectorAll('.decisions button')).toHaveLength(0)
})

it('test_issue_link_is_named_issue', async () => {
  stubApi({ '/api/tasks/DEMO-41': noLinks({
    links_summary: { 'github-issues': { count: 1, state: 'todo' } },
    links: [link(3, 'github-issues', 'Export fails', 'todo')],
  }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Pin the runtime')
  const rows = within(screen.getByRole('table')).getAllByRole('row')
  expect(within(rows[0]).getByRole('link').textContent).toBe('◉ Issue "Export fails"')
})

it('test_paperclip_link_is_named_paperclip', async () => {
  stubApi({ '/api/tasks/DEMO-41': noLinks({
    links_summary: { paperclip: { count: 1, state: 'in_progress' } },
    links: [link(4, 'paperclip', 'Fix the login page', 'in_progress')],
  }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Pin the runtime')
  const rows = within(screen.getByRole('table')).getAllByRole('row')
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
  await screen.findByText('Pin the runtime')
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
  await screen.findByText('Pin the runtime')
  expect(screen.queryByRole('list', { name: 'Evidence' })).toBeNull()
  expect([...document.querySelectorAll('.td-side dt')].map((d) => d.textContent)).not.toContain('Evidence')
})

it('test_task_page_label_names_the_orca_ask', async () => {
  const ask = { task_key: 'DEMO-41', kind: 'input', text: 'Merge PR #238 to start the test?', source: 'orca', ref: 'bot#105', url: null }
  stubApi({ '/api/tasks/DEMO-41': noLinks({ flags: ['blocked_needs_input'], needs_input: [ask] }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  const list = await screen.findByRole('list', { name: 'Needs your input' })
  expect(within(list).getByText('Merge PR #238 to start the test?')).toBeTruthy()
  expect(within(list).getByText('Answer in Orca · bot#105')).toBeTruthy()
  expect(within(list).queryByRole('link', { name: 'DEMO-41' })).toBeNull()
})
