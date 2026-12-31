// The tab's name, the words in the address and the Copy link button (loopboard#120).
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from './App'
import { markOpenedDirectly } from './back'
import { json, mockMatchMedia, PROJECTS, stubApi, taskView, tasksBoard } from './test/api'
import { clearToken } from './token'

const detail = (n: number, summary: string) => ({ ...taskView(n, 'todo', { summary }), merged_into: null, done_confirmed_at: null,
  created_at: 1, updated_at: 1, links: [], events: [], ask: null, decisions: [] })
const epic = { id: 1, key: 'DEMO-E1', title: 'Uploads that work', project_key: 'DEMO', goal: null, column: 'todo', stage: 'build',
  progress: { done: 0, total: 1 }, owner: null, waiting_on: null, waiting_since: null, stalled: false, flags: [], review_owner: null }
const stub = (more: Record<string, unknown> = {}) => stubApi({
  '/api/projects': PROJECTS,
  '/api/tasks/DEMO-3': detail(3, 'Fix the page'),
  '/api/tasks/DEMO-4': detail(4, 'Second one'),
  '/api/tasks/OLD-9': { ...detail(3, 'Fix the page'), redirected_from: 'OLD-9' },
  '/api/epics/DEMO-E1': { epic, tasks: [], docs: [], decisions: [], events: [], relations: [] },
  '/api/projects/DEMO/tasks': tasksBoard([{ epic: { key: 'DEMO-E1', title: 'Uploads that work', progress: { done: 0, total: 1 } }, tasks: {} }]),
  ...more,
})
const open = (hash: string) => { history.replaceState(null, '', hash); markOpenedDirectly(); render(<App />) }

beforeEach(() => { clearToken(); localStorage.clear(); mockMatchMedia(false); document.title = 'Loopboard' })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); history.replaceState(null, '', '#/board') })

it.each([
  ['#/task/DEMO-3', '#/task/DEMO-3/fix-the-page', 'Fix the page · DEMO-3 · Loopboard'],
  ['#/task/DEMO-3/an-older-title', '#/task/DEMO-3/fix-the-page', 'Fix the page · DEMO-3 · Loopboard'],
  ['#/task/OLD-9', '#/task/OLD-9/fix-the-page', 'Fix the page · DEMO-3 · Loopboard'],
  ['#/epic/DEMO-E1', '#/epic/DEMO-E1/uploads-that-work', 'Uploads that work · DEMO-E1 · Loopboard'],
  ['#/board?project=DEMO&epic=DEMO-E1', '#/board?project=DEMO&epic=DEMO-E1', 'Uploads that work board · DEMO-E1 · Loopboard'],
  ['#/board?project=DEMO', '#/board?project=DEMO', 'DEMO board · Loopboard'],
  ['#/status?project=DEMO', '#/status?project=DEMO', 'DEMO status · Loopboard'],
  ['#/not-live', '#/not-live', 'Not live yet · Loopboard'],
  ['#/not-live?project=DEMO', '#/not-live?project=DEMO', 'DEMO: not live yet · Loopboard'],
  ['#/stalled', '#/stalled', 'Stalled · Loopboard'],
  ['#/sources', '#/sources', 'Sources · Loopboard'],
  ['#/projects', '#/projects', 'Projects · Loopboard'],
  ['#/inbox?tab=needs', '#/inbox?tab=needs', 'Inbox · Loopboard'],
])('%s is %s, named %s', async (from, to, title) => {
  stub()
  const entries = history.length
  open(from)
  await waitFor(() => expect(document.title).toBe(title))
  expect(window.location.hash).toBe(to)
  expect(history.length).toBe(entries)
  expect(history.state).toEqual({ loopboardFrom: null }) // the entry keeps what Back reads
})

it('names the next page, and never with the title of the one before', async () => {
  let answer: (r: Response) => void = () => {}
  stub({ '/api/tasks/DEMO-4': () => new Promise<Response>((done) => { answer = done }) })
  open('#/task/DEMO-3')
  await waitFor(() => expect(document.title).toContain('Fix the page'))
  window.location.hash = '#/task/DEMO-4'
  await waitFor(() => expect(document.title).toBe('DEMO-4 · Loopboard'))
  expect(window.location.hash).toBe('#/task/DEMO-4')
  answer(json(detail(4, 'Second one')))
  await waitFor(() => expect(document.title).toBe('Second one · DEMO-4 · Loopboard'))
  expect(history.state).toEqual({ loopboardFrom: '#/task/DEMO-3/fix-the-page' })
})

it('signed out, the tab has no title', async () => {
  stub({ '/api/tasks/DEMO-3': () => json({ detail: 'no' }, 401) })
  open('#/task/DEMO-3')
  await waitFor(() => expect(document.title).toBe('DEMO-3 · Loopboard'))
  expect(window.location.hash).toBe('#/task/DEMO-3')
})

it.each([
  ['#/task/OLD-9', '/#/task/DEMO-3/fix-the-page'],
  ['#/epic/DEMO-E1', '/#/epic/DEMO-E1/uploads-that-work'],
])('Copy link on %s copies the readable link with the key of today', async (hash, link) => {
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', Object.assign(Object.create(navigator), { clipboard: { writeText } }))
  stub()
  open(hash)
  fireEvent.click(await screen.findByRole('button', { name: 'Copy link' }))
  await screen.findByText('Copied')
  expect(writeText).toHaveBeenCalledWith(window.location.origin + link)
})
