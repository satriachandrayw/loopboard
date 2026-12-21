import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TasksBoard from './TasksBoard'
import { clearToken } from '../token'
import { mockMatchMedia, PROJECTS, stubApi, taskView, tasksBoard } from '../test/api'

// Quiet board (#16): the default view shows moving work, questions, and todo tasks with an epic and a goal; the
// other todo tasks sit behind one "Backlog (n)" control.
beforeEach(() => { clearToken(); mockMatchMedia(false); localStorage.clear(); window.location.hash = '#/board?project=DEMO&epic=DEMO-E1' })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

const E1 = { key: 'DEMO-E1', title: 'First epic', progress: { done: 0, total: 4 } }
const data = (extraReview: unknown[] = []) => tasksBoard([
  { epic: E1, tasks: {
    todo: [
      taskView(2, 'todo', { summary: 'Untriaged idea', in_backlog: true, waits_on_you: false }),
      taskView(1, 'todo', { summary: 'Planned with a goal', goal: 'Ship it', in_backlog: false, waits_on_you: false }),
      taskView(3, 'todo', { summary: 'Another idea', in_backlog: true, waits_on_you: false }),
    ],
    in_progress: [taskView(4, 'in_progress', { summary: 'Running', in_backlog: false, waits_on_you: false })],
    review: [taskView(5, 'review', { summary: 'Merged, not released', waiting_on: 'human:owner', flags: ['merged_not_live'],
      in_backlog: false, waits_on_you: false }), ...extraReview] } },
])

it('test_backlog_tasks_hide_behind_one_control', async () => {
  stubApi({ '/api/projects': PROJECTS, '/api/projects/DEMO/tasks': data() })
  render(<TasksBoard />)
  await screen.findByText('Planned with a goal')
  expect(screen.getByText('Running')).toBeTruthy()
  expect(screen.queryByText('Untriaged idea')).toBeNull()
  expect(screen.queryByText('Another idea')).toBeNull()
  const toggle = screen.getByRole('button', { name: 'Backlog (2)' })
  expect(toggle.getAttribute('aria-expanded')).toBe('false')
  await userEvent.click(toggle)
  expect(toggle.getAttribute('aria-expanded')).toBe('true')
  const todo = document.querySelector('[data-column="todo"]') as HTMLElement
  // the opened backlog follows the default cards, so what was already there stays on top
  expect([...todo.querySelectorAll('h3.ti')].map((h) => h.textContent)).toEqual(['Planned with a goal', 'Untriaged idea', 'Another idea'])
  await userEvent.click(toggle)
  expect(screen.queryByText('Untriaged idea')).toBeNull()
})

it('test_no_backlog_control_when_nothing_is_parked', async () => {
  const d = tasksBoard([{ epic: E1, tasks: { todo: [taskView(1, 'todo', { summary: 'Planned', in_backlog: false })] } }])
  stubApi({ '/api/projects': PROJECTS, '/api/projects/DEMO/tasks': d })
  render(<TasksBoard />)
  await screen.findByText('Planned')
  expect(screen.queryByRole('button', { name: /^Backlog/ })).toBeNull()
})

it('test_merged_not_live_work_is_not_counted_as_waiting_on_you', async () => {
  const d = data([taskView(6, 'review', { summary: 'Merge my PR', waiting_on: 'human:owner', waits_on_you: true,
    in_backlog: false })])
  stubApi({ '/api/projects': PROJECTS, '/api/projects/DEMO/tasks': d })
  render(<TasksBoard />)
  await screen.findByText('Merge my PR')
  expect(document.querySelector('.epic-strip')!.textContent).toContain('1 waiting on you')
  await userEvent.selectOptions(screen.getByLabelText('Waiting on'), 'human')
  expect(screen.getByText('Merge my PR')).toBeTruthy()
  expect(screen.queryByText('Merged, not released')).toBeNull()
})

it('test_phone_tabs_count_only_the_default_view_until_backlog_opens', async () => {
  mockMatchMedia(true)
  localStorage.setItem('loopboard.phoneView', 'board') // the Board form on the phone (#52, round 3)
  stubApi({ '/api/projects': PROJECTS, '/api/projects/DEMO/tasks': data() })
  render(<TasksBoard />)
  await screen.findByText('Planned with a goal')
  expect(screen.getByRole('tab', { name: 'Todo 1' })).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Backlog (2)' }))
  expect(screen.getByRole('tab', { name: 'Todo 3' })).toBeTruthy()
})
