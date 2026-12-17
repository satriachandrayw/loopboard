// The board and the Needs-you list re-read when the tab shows again (GitHub issue #35), quietly: what is on screen
// stays until the new read lands. Hidden, nothing re-reads.
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import Board from './Board'
import NeedsYou from './NeedsYou'
import TasksBoard from './TasksBoard'
import { clearToken } from '../token'
import { useNav } from '../useNav'
import { board, epicCard, mockMatchMedia, needsRow, PROJECTS, stubApi, taskView, tasksBoard } from '../test/api'

let visibility: DocumentVisibilityState = 'visible'
beforeEach(() => {
  clearToken(); mockMatchMedia(false); localStorage.clear()
  visibility = 'visible'
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => visibility })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

const reads = (f: ReturnType<typeof stubApi>, path: string) =>
  f.mock.calls.filter((c) => String(c[0]).split('?')[0] === path).length
const tab = (state: DocumentVisibilityState) =>
  act(() => { visibility = state; fireEvent(document, new Event('visibilitychange')) })

it('test_epics_board_rereads_when_the_tab_shows_again', async () => {
  let title = 'Epic 1'
  const f = stubApi({ '/api/board': () => board({ todo: [epicCard(1, 'todo', { title })] }), '/api/projects': PROJECTS })
  render(<Board />)
  await screen.findByText('Epic 1')
  const before = reads(f, '/api/board')
  await tab('hidden')
  expect(reads(f, '/api/board')).toBe(before)
  title = 'Epic 1, renamed'
  await tab('visible')
  await screen.findByText('Epic 1, renamed')
  expect(reads(f, '/api/board')).toBe(before + 1)
})

it('test_tasks_board_rereads_when_the_tab_shows_again', async () => {
  window.location.hash = '#/board?project=DEMO&epic=DEMO-E1'
  let summary = 'First'
  const E1 = { key: 'DEMO-E1', title: 'First epic', progress: { done: 0, total: 1 } }
  const f = stubApi({ '/api/projects': PROJECTS,
    '/api/projects/DEMO/tasks': () => tasksBoard([{ epic: E1, tasks: { todo: [taskView(1, 'todo', { summary })] } }]) })
  render(<TasksBoard />)
  await screen.findByText('First')
  const before = reads(f, '/api/projects/DEMO/tasks')
  summary = 'First, with a decision'
  await tab('visible')
  await screen.findByText('First, with a decision')
  expect(reads(f, '/api/projects/DEMO/tasks')).toBe(before + 1)
})

it('test_sidebar_counts_reread_when_the_tab_shows_again', async () => {
  let rows = [needsRow('DEMO-1', 'decide')]
  stubApi({ '/api/needs-you': () => rows })
  const { result } = renderHook(() => useNav())
  await waitFor(() => expect(result.current.needs).toBe(1))
  rows = [needsRow('DEMO-1', 'decide'), needsRow('DEMO-2', 'decide')]
  await tab('hidden')
  await tab('visible')
  await waitFor(() => expect(result.current.needs).toBe(2))
})

it('test_needs_you_rereads_when_the_tab_shows_again', async () => {
  let rows = [needsRow('DEMO-1', 'decide')]
  const f = stubApi({ '/api/needs-you': () => rows, '/api/projects': PROJECTS })
  render(<NeedsYou />)
  await screen.findByText('1 to answer now · 0 later · oldest first in each group')
  const before = reads(f, '/api/needs-you')
  rows = [needsRow('DEMO-1', 'decide'), needsRow('DEMO-2', 'decide')]
  await tab('visible')
  await screen.findByText('2 to answer now · 0 later · oldest first in each group')
  await waitFor(() => expect(reads(f, '/api/needs-you')).toBe(before + 1))
})
