import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from '../App'
import { nowSeconds } from '../format'
import { board, epicCard, mockMatchMedia, mockWidth, PROJECTS, stubApi, taskView, tasksBoard } from '../test/api'
import { clearToken } from '../token'

const now = nowSeconds()
const run = (name: string, state: string, extra: Record<string, unknown> = {}) => ({
  name, state, last_heard_at: now - 60, last_good_at: now - 60, last_run: 'good', reason: null, records: 12, skipped_total: 0, skipped: [],
  every_minutes: 5, ...extra,
})
const routes = {
  '/api/board': board({ todo: [epicCard(1, 'todo')] }),
  '/api/projects': PROJECTS,
  '/api/projects/DEMO/tasks': tasksBoard([{ epic: { key: 'DEMO-E1', title: 'Epic 1', progress: { done: 0, total: 2 } }, tasks: {
    in_progress: [taskView(1, 'in_progress', { links_summary: { orca: { count: 1, state: 'running' } } }),
      taskView(2, 'in_progress', { links_summary: { kanban: { count: 1, state: 'running' } } })] } }]),
}
const QUIET = [run('orca', 'quiet', { last_good_at: now - 3600, last_run: 'failed', reason: 'orca exited 1' }), run('kanban', 'good')]

beforeEach(() => { clearToken(); mockMatchMedia(false) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

it('test_before_any_report_the_board_is_as_it_was', async () => {
  for (const width of [1440, 1133, 390]) {
    for (const sources of [undefined, { sources: [] }, { sources: [{ name: 'orca', state: 'unknown' }] }]) {
      mockWidth(width)
      stubApi({ ...routes, ...(sources && { '/api/sources': sources }) })
      const r = render(<App />)
      await screen.findByText('Epic 1')
      await new Promise((done) => setTimeout(done, 20))
      expect(document.querySelector('.quiet-bar, .quiet-mark, .sources-link')).toBeNull()
      expect(screen.queryByRole('link', { name: 'Sources' })).toBeNull()
      r.unmount()
    }
  }
})

it('test_no_bar_and_no_mark_while_no_source_is_quiet', async () => {
  for (const sources of [{ sources: [{ name: 'orca', state: 'unknown' }, run('kanban', 'partly_good'), run('wiki', 'off')] }]) {
    stubApi({ ...routes, '/api/sources': sources })
    window.location.hash = '#/board?project=DEMO&epic=DEMO-E1'
    const r = render(<App />)
    await screen.findByText('Task 1')
    await screen.findByRole('link', { name: 'Sources' })
    expect(document.querySelector('.quiet-bar, .quiet-mark')).toBeNull()
    r.unmount()
  }
})

it('test_a_quiet_source_shows_the_bar_and_marks_only_its_own_tasks', async () => {
  stubApi({ ...routes, '/api/sources': { sources: QUIET } })
  window.location.hash = '#/board?project=DEMO&epic=DEMO-E1'
  render(<App />)
  const bar = await screen.findByText(/^Orca: no good update since .*\. Its tasks may be out of date\.$/)
  expect(within(bar.closest('.quiet-bar') as HTMLElement).getByRole('link', { name: 'See why' }).getAttribute('href')).toBe('#/sources')
  await screen.findByText('Task 1')
  const card = (t: string) => within(screen.getByText(t).closest('article') as HTMLElement)
  expect(card('Task 1').getByText('Orca may be out of date')).toBeTruthy()
  expect(card('Task 2').queryByText('Orca may be out of date')).toBeNull()
  expect(screen.getByRole('link', { name: 'Sources 1 quiet' })).toBeTruthy()
})

it('test_the_epics_board_shows_the_bar_too', async () => {
  stubApi({ ...routes, '/api/sources': { sources: QUIET } })
  render(<App />)
  expect(await screen.findByText(/^Orca: no good update/)).toBeTruthy()
})

it('test_a_board_without_a_sidebar_still_opens_the_sources_page', async () => {
  mockWidth(1133)
  stubApi({ ...routes, '/api/sources': { sources: [run('orca', 'good')] } })
  render(<App />)
  expect((await screen.findByRole('link', { name: 'Sources' })).getAttribute('href')).toBe('#/sources')
})

it('test_the_sources_page_lists_every_source_with_its_state_and_skipped_records', async () => {
  const skipped = [1, 2, 3, 4].map((n) => ({ id: `worker w${n}`, reason: 'not there any more' }))
  stubApi({ ...routes, '/api/sources': { sources: [run('kanban', 'good'), { name: 'wiki', state: 'unknown' },
    run('github', 'partly_good', { last_run: 'partly_good', skipped, skipped_total: 6 }), run('paperclip', 'off'), QUIET[0]] } })
  window.location.hash = '#/sources'
  render(<App />)
  const main = within(await screen.findByRole('main'))
  expect((await main.findAllByRole('heading', { level: 2 })).map((h) => h.textContent)).toEqual(
    ['Orca', 'GitHub pull requests', 'Kanban', 'Wiki', 'Paperclip'])
  for (const w of ['Quiet', 'Partly good', 'Good', 'No report yet', 'Switched off', 'No good update for 1h. The last run failed: orca exited 1.', '6 records skipped']) {
    expect(main.getByText(w)).toBeTruthy()
  }
  expect(main.queryByText('worker w4')).toBeNull()
  fireEvent.click(main.getByRole('button', { name: 'Show all 6' }))
  expect(main.getByText('worker w4')).toBeTruthy()
  expect(main.getByText('and 2 more, not listed')).toBeTruthy()
})
