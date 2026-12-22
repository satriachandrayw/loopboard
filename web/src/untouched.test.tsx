// Untouched tasks (loopboard#64): a task nobody has taken says Not started everywhere, never "Hermes holds the next
// step" nor a red Stalled, and quiet issues never bury stalled work.
import { cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { nextOf } from './brief'
import { cardNext } from './cardFacts'
import Card from './components/Card'
import TaskCard from './components/TaskCard'
import { stalledTasks } from './epicPage'
import { rowSign } from './rowSign'
import Stalled from './screens/Stalled'
import { taskActions } from './taskActions'
import { stubApi } from './test/api'
import { clearToken } from './token'
import type { Card as CardT, TaskDetailResponse, TaskMessagesResponse, TaskView } from './types'
import { useNav } from './useNav'

beforeEach(() => clearToken())
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

const NOW = 1_800_000_000
const task = (over: Partial<TaskView> = {}): TaskView => ({
  id: 1, key: 'DEMO-1', type: 'task', summary: 'Sort the photo list', description: '', goal: null, labels: [],
  acceptance_criteria: [], done_when: '', project_key: 'DEMO', epic_key: null, status: 'todo', flags: [], reason: '',
  priority: 'medium', owner: null, waiting_on: null, not_started: true, waiting_since: NOW - 30 * 86400, stalled: true,
  refs: [], reporter: 'x', links_summary: { 'github-issues': { count: 1, state: 'todo' } }, last_activity_at: NOW - 30 * 86400,
  ...over,
} as TaskView)

it('test_card_of_a_task_nobody_took_says_not_started_and_no_red_stalled', () => {
  render(<TaskCard task={task()} nowSeconds={NOW} draggable={false} />)
  expect(screen.getByText('Not started: nobody has taken it')).toBeTruthy()
  expect(screen.queryByText('Stalled')).toBeNull()
  cleanup()
  // taken, the same quiet task is stalled as before
  render(<TaskCard task={task({ not_started: undefined, owner: 'helper', waiting_on: 'agent:helper' })} nowSeconds={NOW} draggable={false} />)
  expect(screen.getByText('Stalled')).toBeTruthy()
  expect(screen.getByText('Helper')).toBeTruthy()
})

it('test_row_sign_and_next_step_of_a_task_nobody_took', () => {
  expect(rowSign(task(), NOW)).toMatchObject({ kind: 'not_started', text: 'Not started' })
  // what is his, or his note on its way, still comes first
  expect(rowSign(task({ waits_on_you: true }), NOW)?.kind).toBe('you')
  expect(rowSign(task({ note: { state: 'queued', runner: 'hermes', at: NOW } } as Partial<TaskView>), NOW)?.kind).toBe('note')
  expect(cardNext(task(), NOW)).toMatchObject({ who: null, tone: 'quiet' })
  expect(cardNext({ ...task(), parked: true }, NOW).text).toBe('parked 30 d')
  expect(nextOf({ ask: null, flags: [], waiting_on: null, not_started: true }, [])).toEqual(
    { who: 'nobody', name: 'Not started', text: 'nobody has taken it' })
})

it('test_epic_card_whose_next_task_nobody_took_waits_on_nobody', () => {
  const card = { id: 1, key: 'DEMO-E1', title: 'E', goal: null, project_key: 'DEMO', column: 'todo', stage: 'build',
    progress: { done: 0, total: 1 }, owner: null, waiting_on: null, waiting_on_set: 'agent:helper', waiting_since: NOW,
    stalled: false, flags: [], review_owner: null } as CardT
  render(<Card card={card} nowSeconds={NOW} onMove={() => {}} />)
  expect(screen.getByText('nobody yet')).toBeTruthy()
})

const ROWS = [
  { kind: 'task', id: 1, ref: 'DEMO-1', title: 'Stopped work', waiting_on: 'agent:a', waiting_group: 'agent', waiting_since: 1, stalled_for_hours: 90 },
  { kind: 'task', id: 2, ref: 'DEMO-2', title: 'Quiet issue', waiting_on: null, waiting_group: 'nobody', waiting_since: 1, stalled_for_hours: 700, untouched: true },
  { kind: 'task', id: 3, ref: 'DEMO-3', title: 'Quiet too', waiting_on: 'source:github', waiting_group: 'source', waiting_since: 1, stalled_for_hours: 700, untouched: true },
]

it('test_stalled_screen_folds_issues_nobody_started', async () => {
  stubApi({ '/api/stalled': ROWS })
  render(<Stalled />)
  await screen.findByText('Stopped work')
  expect(screen.getByText(/· 1 item$/)).toBeTruthy()
  expect(screen.queryByText('Quiet issue')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Show 2 quiet issues' }))
  expect(screen.getByText('Quiet issue')).toBeTruthy()
  expect(screen.getByText('Quiet too')).toBeTruthy()
})

it('test_the_stalled_badge_leaves_them_out', async () => {
  stubApi({ '/api/stalled': ROWS })
  const { result } = renderHook(() => useNav())
  await waitFor(() => expect(result.current.stalled).toBe(1))
})

it('test_a_task_nobody_took_can_still_be_started_with_a_nudge', () => {
  const q = { runner: 'hermes', target: 'task:DEMO-1', unlinked: true, agent: 'helper', tracked_only: false, source_url: null,
    review: null, can_send: true, messages: [] } as unknown as TaskMessagesResponse
  const plan = (t: TaskView) => taskActions({ task: t as TaskDetailResponse, q, nudgeOn: true, bumpOn: true, agent: 'Helper', hasAgent: true, hint: null })!
  const nudge = (t: TaskView) => [...plan(t).row, ...plan(t).more].find((a) => a.id === 'nudge')
  expect(nudge(task())).toEqual({ id: 'nudge', label: 'Nudge' })
})

it('test_the_epic_pages_stalled_line_leaves_out_a_task_nobody_took', () => {
  const rows = [task(), task({ key: 'DEMO-2', not_started: undefined, waiting_on: 'agent:helper' })] as Parameters<typeof stalledTasks>[0]
  expect(stalledTasks(rows).map((t) => t.key)).toEqual(['DEMO-2'])
})
