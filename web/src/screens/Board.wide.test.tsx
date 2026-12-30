import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import Board from './Board'
import { clearToken } from '../token'
import { board, epicCard, mockWidth, PROJECTS, stubApi, taskView, tasksBoard } from '../test/api'

// Wide screens keep the columns (#52): the phone list must leave the iPad (1133) and desktop (1440) boards exactly
// as they were. The snapshots were recorded on the base before the list was added; any change to them fails here.
// The task board's two were re-recorded with design F's cards (loopboard#18); the epics board's did not move.
// The epics board at 1133 was re-recorded with loopboard#107: its filters got the link For agents, and nothing else moved.
const NOW = 1_800_000_000

beforeEach(() => {
  clearToken()
  localStorage.clear()
  vi.useFakeTimers({ toFake: ['Date'], now: NOW * 1000 })
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); window.location.hash = '' })

const epics = () => board({
  backlog: [epicCard(1, 'backlog')],
  todo: [epicCard(2, 'todo', { waiting_on: 'human:owner', waiting_since: NOW - 7200 }), epicCard(3, 'todo', { stalled: true })],
  in_progress: [epicCard(4, 'in_progress', { flags: ['blocked_needs_input'], progress: { done: 2, total: 5 } })],
  review: [epicCard(5, 'review', { review_owner: 'human' })],
  done: [epicCard(6, 'done', { waiting_since: NOW - 86400 })],
})

const E1 = { key: 'DEMO-E1', title: 'First epic', progress: { done: 1, total: 5 } }
const tasks = () => tasksBoard([{ epic: E1, tasks: {
  todo: [taskView(1, 'todo', { summary: 'Plan it', in_backlog: false, waits_on_you: false }),
    taskView(2, 'todo', { summary: 'Answer me', waiting_on: 'human:owner', waits_on_you: true, in_backlog: false })],
  in_progress: [taskView(3, 'in_progress', { summary: 'Build it', stalled: true, in_backlog: false, waits_on_you: false })],
  review: [taskView(4, 'review', { summary: 'Check it', in_backlog: false, waits_on_you: false })],
  done: [taskView(5, 'done', { summary: 'Shipped', last_activity_at: NOW - 3600 })],
} }])

for (const width of [1133, 1440]) {
  it(`test_epics_board_columns_unchanged_at_${width}`, async () => {
    mockWidth(width)
    window.location.hash = '#/board?project=DEMO'
    stubApi({ '/api/board': epics(), '/api/projects': PROJECTS })
    const { container } = render(<Board />)
    await screen.findByText('Epic 6')
    expect(container.innerHTML).toMatchSnapshot()
  })

  it(`test_epic_task_board_columns_unchanged_at_${width}`, async () => {
    mockWidth(width)
    window.location.hash = '#/board?project=DEMO&epic=DEMO-E1'
    stubApi({ '/api/projects': PROJECTS, '/api/projects/DEMO/tasks': tasks() })
    const { container } = render(<Board />)
    await screen.findByText('Shipped')
    expect(container.innerHTML).toMatchSnapshot()
  })
}
