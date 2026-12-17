import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TaskDetail from './TaskDetail'
import { clearToken } from '../token'
import { posts, stubApi, taskView } from '../test/api'

beforeEach(() => clearToken())
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const link = (id: number, source: string, category: string) => ({
  id, ref: `${source}:${id}`, source, external_id: String(id), title: 'Pin card', url: null, status_category: category,
  category, owner: null, waiting_on: null, last_activity_at: 1, merged_at: null, live_at: null, stalled: false,
})

// Move, Cancel task and Confirm done sit in the Details sheet, behind the `…` (Details) button.
const openDetails = async () => {
  await userEvent.click(await screen.findByRole('button', { name: 'Details' }))
  return screen.findByRole('dialog', { name: 'Details' })
}

function detail(extra: Record<string, unknown> = {}) {
  return {
    ...taskView(41, 'in_progress', { summary: 'Pin the runtime', reason: 'In progress: a linked item is running',
      links_summary: { kanban: { count: 1, state: 'in_progress' } } }),
    merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1,
    links: [link(1, 'kanban', 'in_progress')], events: [], ...extra,
  }
}

it('test_a_linked_task_can_be_confirmed_done_after_one_more_click', async () => {
  let done = false
  const f = stubApi({
    'GET /api/tasks/DEMO-41': () => done ? detail({ status: 'done', reason: 'Confirmed done by a human' }) : detail(),
    'GET /api/tasks/DEMO-41/messages': { runner: null, target: null, tracked_only: false, source_url: null, review: null,
      can_send: true, messages: [] },
    'POST /api/tasks/DEMO-41/confirm-done': () => { done = true; return {} },
  })
  render(<TaskDetail taskKey="DEMO-41" />)
  await openDetails()
  await userEvent.click(await screen.findByRole('button', { name: 'Confirm done' }))
  expect(posts(f)).toEqual([]) // it asks first: links stop moving the task once it is confirmed
  expect(screen.getByText('Links stop moving this task once you confirm it.')).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Keep it open' }))
  expect(screen.queryByRole('button', { name: 'Yes, DEMO-41 is done' })).toBeNull()
  await userEvent.click(screen.getByRole('button', { name: 'Confirm done' }))
  await userEvent.click(screen.getByRole('button', { name: 'Yes, DEMO-41 is done' }))
  await waitFor(() => expect(posts(f).map((p) => p.url)).toEqual(['/api/tasks/DEMO-41/confirm-done']))
  await waitFor(() => expect(screen.getByText('Done', { selector: '.td-props .status' })).toBeTruthy())
  expect(screen.queryByRole('button', { name: 'Confirm done' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Move ▾' })).toBeNull()
})

it('test_a_done_linked_task_offers_no_confirm', async () => {
  stubApi({ 'GET /api/tasks/DEMO-41': detail({ status: 'done', reason: 'Done: every linked item is done' }),
    'GET /api/tasks/DEMO-41/messages': { runner: null, target: null, tracked_only: false, source_url: null, review: null,
      can_send: true, messages: [] } })
  render(<TaskDetail taskKey="DEMO-41" />)
  await openDetails()
  expect(screen.queryByRole('button', { name: 'Confirm done' })).toBeNull()
})

it('test_an_unlinked_task_keeps_its_move_menu_and_no_linked_confirm', async () => {
  stubApi({ 'GET /api/tasks/DEMO-41': detail({ status: 'todo', reason: 'Moved by hand', links_summary: {}, links: [] }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await openDetails()
  await userEvent.click(await screen.findByRole('button', { name: 'Move ▾' }))
  expect(screen.getAllByRole('menuitem').map((m) => m.textContent)).toEqual(['In progress', 'Review', 'Done'])
  expect(screen.queryByRole('button', { name: 'Confirm done' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Cancel task' })).toBeTruthy()
})
