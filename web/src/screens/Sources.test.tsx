import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from '../App'
import { nowSeconds } from '../format'
import { board, epicCard, mockMatchMedia, mockWidth, posts, PROJECTS, stubApi, taskView, tasksBoard } from '../test/api'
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
  for (const sources of [{ sources: [{ name: 'orca', state: 'unknown' }, run('kanban', 'partly_good'), run('wiki', 'off')] },
    // Switched off long ago, with open tasks: the bar, the marks and the count in the menu all leave it alone.
    { sources: [run('orca', 'off', { last_good_at: now - 90_000, last_heard_at: now - 90_000 })] }]) {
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

// --- what waits at the gateway ---
const aside = (n: number, extra: Record<string, unknown> = {}) => ({
  id: `m${n}`, record: `R-${n}`, type: 'record.changed', title: `Record ${n}`, reason: 'record.state is missing', by: 'gateway', at: now - 600, ...extra })
const gate = (name: string, extra: Record<string, unknown> = {}) => ({
  name, label: name, every_minutes: 5, switched_on: true, waiting: 0, waiting_since: null, set_aside_total: 0, set_aside: [], ...extra })
const page = async (gateway: unknown, more: Record<string, unknown> = {}) => {
  const f = stubApi({ ...routes, '/api/sources': { sources: [run('kanban', 'good'), run('my-tracker', 'good')] }, '/api/ingest/gateway': gateway, ...more })
  window.location.hash = '#/sources'
  render(<App />)
  const main = within(await screen.findByRole('main'))
  await main.findByRole('heading', { name: 'Kanban' })
  return { f, main }
}

it('test_without_a_gateway_the_page_is_as_it_was', async () => {
  for (const gateway of [{ connected: false, sources: [] }, { connected: true, answers: true, sources: [gate('kanban'), gate('my-tracker')] }]) {
    const { main } = await page(gateway)
    await new Promise((done) => setTimeout(done, 20))
    expect(document.querySelector('.src-gate, .src-off-line')).toBeNull()
    expect(main.queryAllByRole('button')).toEqual([])
    cleanup()
  }
})

it('test_set_aside_records_show_their_reason_and_try_again', async () => {
  let left = [aside(1), aside(2), aside(3), aside(4)]
  const { f, main } = await page(() => ({ connected: true, answers: true, sources: [gate('my-tracker', { set_aside_total: left.length, set_aside: left })] }), {
    'POST /api/ingest/gateway/my-tracker/retry': () => { left = left.slice(1); return { state: 'used', reason: null } } })
  expect(await main.findByText('4 records set aside')).toBeTruthy()
  expect(main.getAllByRole('heading', { level: 2 })[0].textContent).toBe('My tracker')
  expect(main.getAllByText('It has no “state”')).toHaveLength(3)
  expect(main.getByText('Needs a look')).toBeTruthy()
  fireEvent.click(main.getByRole('button', { name: 'Show all 4' }))
  fireEvent.click(main.getByRole('button', { name: 'Try again: Record 1' }))
  expect(await main.findByText('3 records set aside')).toBeTruthy()
  expect(posts(f)).toEqual([{ url: '/api/ingest/gateway/my-tracker/retry', body: { id: 'm1' } }])
})

it('test_try_again_says_when_it_did_not_help', async () => {
  const { main } = await page({ connected: true, answers: true, sources: [gate('kanban', { set_aside_total: 1, set_aside: [aside(1)] })] }, {
    'POST /api/ingest/gateway/kanban/retry': { state: 'aside', reason: 'x' } })
  fireEvent.click(await main.findByRole('button', { name: 'Try again: Record 1' }))
  expect((await main.findByRole('status')).textContent).toBe('Tried again. It still can’t be used.')
})

it('test_a_held_listing_can_be_let_through_or_dropped', async () => {
  for (const [button, action] of [['Close 12 records', 'close'], ['Keep them open', 'keep']]) {
    let held: unknown = { code: 'c1', at: now - 60, records: 12, open_records: 40, ids: Array.from({ length: 12 }, (_, n) => `R-${n}`) }
    const { f, main } = await page(() => ({ connected: true, answers: true, sources: [gate('kanban', held ? { held } : {})] }), {
      'POST /api/ingest/gateway/kanban/held': () => { held = undefined; return { closed: 12 } } })
    expect(await main.findByText('12 of 40 open records missing from the source’s latest full list')).toBeTruthy()
    fireEvent.click(main.getByRole('button', { name: button }))
    await waitFor(() => expect(main.queryByText(/missing from the source/)).toBeNull())
    expect(posts(f)).toEqual([{ url: '/api/ingest/gateway/kanban/held', body: { code: 'c1', action } }])
    cleanup()
  }
})

it('test_a_held_listing_that_changed_says_so', async () => {
  const { main } = await page({ connected: true, answers: true, sources: [gate('kanban', { held: { code: 'c1', at: now, records: 3, open_records: 9, ids: ['a', 'b', 'c'] } })] }, {
    'POST /api/ingest/gateway/kanban/held': () => new Response(JSON.stringify({ detail: 'changed' }), { status: 409 }) })
  fireEvent.click(await main.findByRole('button', { name: 'Close 3 records' }))
  expect((await main.findByRole('alert')).textContent).toMatch(/^Nothing was closed: the list changed/)
})

it('test_the_page_says_when_changes_wait_and_when_the_gateway_is_away', async () => {
  const { main } = await page({ connected: true, answers: true, sources: [
    gate('kanban', { waiting: 3, waiting_since: now - 1200 }), gate('my-tracker', { waiting: 1, waiting_since: now - 30 }), gate('new-one', { switched_on: false })] })
  expect(await main.findByText(/^3 changes not on the board yet, the oldest since /)).toBeTruthy()
  expect(main.queryByText(/^1 change not/)).toBeNull()
  expect(main.getByText('Catching up')).toBeTruthy()
  expect(main.getByRole('heading', { name: 'New one' }).closest('li')?.getAttribute('data-state')).toBe('off')
  cleanup()
  const away = await page({ connected: true, answers: false, sources: [] })
  expect(await away.main.findByText(/^The gateway does not answer right now/)).toBeTruthy()
})

it('test_dismiss_takes_a_record_off_the_page', async () => {
  let left = [aside(1), aside(2)]
  const { f, main } = await page(() => ({ connected: true, answers: true, sources: [gate('my-tracker', { set_aside_total: left.length, set_aside: left })] }), {
    'POST /api/ingest/gateway/my-tracker/dismiss': () => { left = left.slice(1); return { state: 'dismissed' } } })
  fireEvent.click(await main.findByRole('button', { name: 'Dismiss: Record 1' }))
  expect(await main.findByText('1 record set aside')).toBeTruthy()
  expect(main.queryByText('Record 1')).toBeNull()
  expect(posts(f)).toEqual([{ url: '/api/ingest/gateway/my-tracker/dismiss', body: { id: 'm1' } }])
})

it('test_the_page_takes_quiet_and_switched_off_from_the_board_like_every_other_screen', async () => {
  const { main } = await page({ connected: true, answers: true, sources: [gate('kanban', { switched_on: false }), gate('my-tracker')] },
    { '/api/sources': { sources: [run('kanban', 'good'), run('my-tracker', 'off')] } })
  await main.findByText('Switched off')
  expect(main.getByRole('heading', { name: 'Kanban' }).closest('li')?.getAttribute('data-state')).toBe('good')
  expect(main.getByRole('heading', { name: 'My tracker' }).closest('li')?.getAttribute('data-state')).toBe('off')
})
