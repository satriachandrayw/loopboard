// An open task page picks up what follows without a reload (GitHub issue #35): when the tab shows again, and on a
// timer while the task waits on an agent, has a message on the way or has an open decision. It keeps what is on
// screen: earlier rows, an opened row and text being typed.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TaskDetail from './TaskDetail'
import { resetAnswerFlag } from '../answerFlag'
import { LIVE_REFRESH_MS } from '../liveRefresh'
import { resetNudgeFlag } from '../nudgeFlag'
import { clearToken } from '../token'
import { mockWidth, stubApi, taskView } from '../test/api'
import { openDetails, openNudge } from '../test/taskPage'

let visibility: DocumentVisibilityState = 'visible'
beforeEach(() => {
  clearToken(); resetNudgeFlag(); resetAnswerFlag()
  visibility = 'visible'
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => visibility })
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); resetNudgeFlag(); resetAnswerFlag() })

const ev = (id: number, at: number) => ({ type: 'event', id, at, actor: 'owner', via: 'api', kind: 'task.created', payload: {} })
const queue = (extra: Record<string, unknown> = {}) => ({ runner: 'orca', target: 'orca:bot#3', tracked_only: false,
  source_url: null, review: null, can_send: true, messages: [], ...extra })
const DECISION = { reply_code: 'D-7', question: 'Approve the part 3 spec?', asked_at: 1_700_000_000, open: 1 }
const ASK = { ask_kind: 'decide', question: 'Approve the part 3 spec?', answer_how: 'Pick a or b', reply_code: 'D-7',
  auto: false, missing_question: false }

// The Orca run the task follows: it gives the page its queue (and the nudge box its agent, Bot).
const RUN = { id: 3, ref: 'orca:3', source: 'orca', external_id: '3', title: 'Part 3 run', url: null,
  status_category: 'in_progress', category: 'in_progress', owner: 'agent:bot', waiting_on: null, last_activity_at: 50,
  merged_at: null, live_at: null, stalled: false }

function task(extra: Record<string, unknown> = {}) {
  return {
    ...taskView(41, 'in_progress', { summary: 'Part 3 spec', waiting_on: 'agent:bot', reason: 'In progress',
      links_summary: { orca: { count: 1, state: 'running' } } }),
    merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1,
    links: [RUN], ask: null, decisions: [], events: [],
    activity: [ev(2, 20), ev(1, 10)], activity_total: 2,
    ...extra,
  }
}
// The task read and the queue read answer from `state`, so a test can change what the next read returns.
function routes(state: { task: unknown; queue?: unknown }) {
  return {
    'GET /api/tasks/DEMO-41': () => state.task,
    'GET /api/tasks/DEMO-41/messages': () => state.queue ?? queue(),
    '/api/epics/DEMO-E1': { epic: { key: 'DEMO-E1', title: 'Content', goal: null } },
    '/api/health': { ok: true, principal: 'owner', nudge_enabled: true },
  }
}
const taskReads = (f: ReturnType<typeof stubApi>) =>
  f.mock.calls.filter((c) => String(c[0]).startsWith('/api/tasks/DEMO-41?')).length
const queueReads = (f: ReturnType<typeof stubApi>) =>
  f.mock.calls.filter((c) => String(c[0]).endsWith('/DEMO-41/messages')).length
const showTab = () => act(() => { visibility = 'visible'; fireEvent(document, new Event('visibilitychange')) })

it('test_page_shows_a_new_decision_when_the_tab_shows_again', async () => {
  mockWidth(1133)
  const state = { task: task() as unknown }
  stubApi(routes(state))
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Part 3 spec')
  expect(screen.queryByText(/Waiting on you/)).toBeNull()
  state.task = task({ ask: ASK, decision_ask: DECISION, waits_on_you: true,
    activity: [ev(3, 30), ev(2, 20), ev(1, 10)], activity_total: 3 })
  await showTab()
  await screen.findByText(/Waiting on you · D-7/)
  expect(document.querySelector('.act-log [data-id="e3"]')).toBeTruthy()
  const brief = screen.getByRole('region', { name: 'Brief' })
  expect(within(brief).getByText('answer D-7 below')).toBeTruthy()
  // The Details sheet's Waiting on says the same as the brief, not the agent the source names.
  const side = within(await openDetails()).getByRole('complementary', { name: 'Properties' })
  expect(side.querySelector('.wait-human')!.textContent).toBe('you')
  expect(side.querySelector('.wait-agent')).toBeNull()
})

it('test_timer_rereads_a_task_waiting_on_an_agent', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  const f = stubApi(routes({ task: task() }))
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Part 3 spec')
  await waitFor(() => expect(queueReads(f)).toBe(1))
  const before = taskReads(f)
  await act(async () => { vi.advanceTimersByTime(LIVE_REFRESH_MS) })
  await waitFor(() => expect(taskReads(f)).toBe(before + 1))
  await waitFor(() => expect(queueReads(f)).toBe(2))
})

it('test_timer_keeps_going_while_a_message_is_on_the_way_or_a_decision_is_open', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  const queued = queue({ messages: [{ id: 1, runner: 'orca', kind: 'comment', target: 'orca:bot#3', pr: null, pr_url: null,
    relay: null, task_key: 'DEMO-41', task_summary: null, decision_code: null, text: 'Continue', created_by: 'owner',
    created_at: 5, delivered_at: 6, delivered_evidence: null, acted_at: null, acted_evidence: null, state: 'delivered' }] })
  for (const state of [{ task: task({ waiting_on: 'human:owner' }), queue: queued },
    { task: task({ waiting_on: 'human:owner', decision_ask: DECISION, ask: ASK }) }]) {
    const f = stubApi(routes(state))
    render(<TaskDetail taskKey="DEMO-41" />)
    await screen.findByText('Part 3 spec')
    await waitFor(() => expect(queueReads(f)).toBe(1))
    await new Promise((done) => setTimeout(done, 50)) // the queue's answer rendered: its message keeps the timer on
    const before = taskReads(f)
    await act(async () => { vi.advanceTimersByTime(LIVE_REFRESH_MS) })
    await waitFor(() => expect(taskReads(f)).toBe(before + 1))
    cleanup()
  }
})

it('test_no_timer_for_a_closed_task_or_one_nothing_waits_on', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  for (const t of [task({ status: 'done', waiting_on: null }), task({ waiting_on: 'human:owner' }),
    task({ waiting_on: null })]) {
    const f = stubApi(routes({ task: t }))
    render(<TaskDetail taskKey="DEMO-41" />)
    await screen.findByText('Part 3 spec')
    await new Promise((done) => setTimeout(done, 50))
    const before = taskReads(f)
    await act(async () => { vi.advanceTimersByTime(3 * LIVE_REFRESH_MS) })
    await new Promise((done) => setTimeout(done, 50))
    expect(taskReads(f)).toBe(before)
    cleanup()
  }
})

it('test_no_reads_while_the_tab_is_hidden', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  const f = stubApi(routes({ task: task() }))
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Part 3 spec')
  await new Promise((done) => setTimeout(done, 50))
  const before = taskReads(f)
  visibility = 'hidden'
  await act(async () => { vi.advanceTimersByTime(3 * LIVE_REFRESH_MS) })
  await new Promise((done) => setTimeout(done, 50))
  expect(taskReads(f)).toBe(before)
})

it('test_refresh_keeps_earlier_rows_an_opened_row_and_typed_text', async () => {
  mockWidth(1133)
  const page = (ids: number[]) => ids.map((id) => ev(id, id * 10))
  const first = task({ activity: page([10, 9, 8, 7, 6, 5, 4, 3, 2, 1]), activity_total: 14 })
  const state = { task: first as unknown }
  const f = stubApi({
    ...routes(state),
    'GET /api/tasks/DEMO-41': (u: string) => (u.includes('activity_offset=10')
      ? task({ activity: page([-1, -2, -3, -4]), activity_total: 14 }) : state.task),
  })
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Part 3 spec')
  await userEvent.click(await screen.findByRole('button', { name: '4 earlier updates' }))
  await waitFor(() => expect(document.querySelector('[data-id="e-4"]')).toBeTruthy())
  const row = document.querySelector('[data-id="e5"] .act-line') as HTMLElement
  await userEvent.click(row)
  expect(row.getAttribute('aria-expanded')).toBe('true')
  const box = await openNudge('Bot')
  await userEvent.type(within(box).getByRole('textbox'), 'Half a thought')
  // Two new rows push 2 and 1 off the first page; they stay on screen, above the earlier page.
  state.task = task({ activity: page([12, 11, 10, 9, 8, 7, 6, 5, 4, 3]), activity_total: 16 })
  const before = taskReads(f)
  await showTab()
  await waitFor(() => expect(document.querySelector('[data-id="e12"]')).toBeTruthy())
  expect(taskReads(f)).toBe(before + 1)
  const ids = [...document.querySelectorAll('.act-log [data-id]')].map((li) => li.getAttribute('data-id'))
  expect(ids).toEqual(['e-4', 'e-3', 'e-2', 'e-1', 'e1', 'e2', 'e3', 'e4', 'e5', 'e6', 'e7', 'e8', 'e9', 'e10', 'e11', 'e12'])
  expect(screen.queryByRole('button', { name: /earlier update/ })).toBeNull()
  expect(document.querySelector('[data-id="e5"] .act-line')!.getAttribute('aria-expanded')).toBe('true')
  expect((within(screen.getByRole('form', { name: 'Nudge Bot' })).getByRole('textbox') as HTMLTextAreaElement).value)
    .toBe('Half a thought')
})
