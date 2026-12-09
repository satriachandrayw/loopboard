import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import Unfiled from './Unfiled'
import { nowSeconds } from '../format'
import { clearToken } from '../token'
import { board, epicCard, json, posts, PROJECTS, stubApi, urls } from '../test/api'

beforeEach(() => clearToken())
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

const ago = (hours: number) => nowSeconds() - hours * 3600
const item = (id: number, title: string, category = 'todo', extra: Record<string, unknown> = {}) => ({
  id, source: 'kanban', external_id: `t_${id}`, title, url: `https://x.test/${id}`, owner: null, waiting_on: null,
  last_activity_at: ago(id), project_key: 'DEMO', status_category: category, category, merged_at: null, live_at: null, ...extra,
})
// Newest first: 1, 2, 5. Done and shipped rows are never listed.
const ROWS = [
  item(1, 'Open one'),
  item(2, 'Open two', 'in_progress', { source: 'github', external_id: '#42', project_key: 'SAMPLE' }),
  item(3, 'Finished', 'done'),
  item(4, 'Shipped', 'done', { status_category: 'review', merged_at: 1, live_at: 2 }),
  item(5, 'Open three', 'review', { project_key: null }),
]
const DEMO_BOARD = board({
  todo: [epicCard(1, 'todo', { title: 'Demo epic' })],
  backlog: [epicCard(4, 'backlog', { title: 'Parked epic' })],
  done: [epicCard(3, 'done', { title: 'Old epic' })],
})
const ALL_BOARD = board({
  todo: [epicCard(1, 'todo', { title: 'Demo epic' }), epicCard(2, 'todo', { key: 'SAMPLE-E1', title: 'Sample epic', project_key: 'SAMPLE' })],
})
const routes = (extra: Record<string, unknown> = {}) => ({
  '/api/unfiled': ROWS, '/api/projects': PROJECTS,
  '/api/board': (u: string) => (u.includes('project=DEMO') ? DEMO_BOARD : u.includes('project=') ? board() : ALL_BOARD),
  ...extra,
})
const row = (title: string) => screen.getByText(title).closest('li')!

it('test_done_items_never_listed', async () => {
  stubApi(routes())
  render(<Unfiled />)
  await screen.findByText('Open one')
  expect(screen.getByText('Open two')).toBeTruthy()
  expect(screen.getByText('Open three')).toBeTruthy()
  expect(screen.queryByText('Finished')).toBeNull()
  expect(screen.queryByText('Shipped')).toBeNull()
  expect(screen.queryByRole('button', { name: /Show done/ })).toBeNull()
})

it('test_row_shows_source_chip_external_id_status_and_link', async () => {
  stubApi(routes())
  render(<Unfiled />)
  await screen.findByText('Open two')
  const r = row('Open two')
  expect(within(r).getByText('github').classList.contains('src')).toBe(true)
  expect(r.textContent).toContain('#42')
  expect(r.textContent).toContain('in progress')
  const link = within(r).getByRole('link', { name: /open/i })
  expect(link.getAttribute('href')).toBe('https://x.test/2')
  expect(link.getAttribute('target')).toBe('_blank')
})

it('test_unfiled_reads_the_project_from_the_url', async () => {
  window.location.hash = '#/inbox?tab=unfiled&project=DEMO'
  const f = stubApi(routes())
  render(<Unfiled />)
  await screen.findByText('Open one')
  expect(urls(f)).toContain('/api/unfiled?project=DEMO')
})

it('test_row_actions_post_existing_filing_bodies', async () => {
  const f = stubApi(routes())
  const { container } = render(<Unfiled />)
  await screen.findByText('Open one')
  expect(within(row('Open one')).getAllByRole('button').filter((b) => !b.getAttribute('aria-label'))
    .map((b) => b.textContent)).toEqual(['File to epic ▾', 'Standalone task', 'Ignore'])
  await userEvent.click(within(row('Open one')).getByRole('button', { name: 'File to epic ▾' }))
  expect([...container.querySelectorAll('.menu .mh')].map((h) => h.textContent)).toEqual(['Demo'])
  expect(screen.getAllByRole('menuitem').map((m) => m.textContent)).toEqual(['DEMO-E1 · Demo epic'])
  await userEvent.click(screen.getByRole('menuitem', { name: 'DEMO-E1 · Demo epic' }))
  await waitFor(() => expect(screen.queryByText('Open one')).toBeNull())
  await userEvent.click(within(row('Open two')).getByRole('button', { name: 'Standalone task' }))
  await waitFor(() => expect(screen.queryByText('Open two')).toBeNull())
  await userEvent.click(within(row('Open three')).getByRole('button', { name: 'Ignore' }))
  await waitFor(() => expect(screen.queryByText('Open three')).toBeNull())
  expect(posts(f)).toEqual([
    { url: '/api/items/1/filing', body: { filing: 'epic', epic_key: 'DEMO-E1' } },
    { url: '/api/items/2/filing', body: { filing: 'standalone' } },
    { url: '/api/items/5/filing', body: { filing: 'ignored' } },
  ])
})

it('test_file_to_epic_menu_says_when_no_epic_is_open', async () => {
  stubApi(routes())
  render(<Unfiled />)
  await screen.findByText('Open two')
  await userEvent.click(within(row('Open two')).getByRole('button', { name: 'File to epic ▾' }))
  expect(screen.getByText('No open epics.')).toBeTruthy()
})

it('test_no_project_row_standalone_asks_for_project', async () => {
  const f = stubApi(routes())
  render(<Unfiled />)
  await screen.findByText('Open three')
  await userEvent.click(within(row('Open three')).getByRole('button', { name: 'Standalone task' }))
  expect(screen.getByText('Choose a project')).toBeTruthy()
  await userEvent.click(screen.getByRole('menuitem', { name: 'Demo' }))
  await waitFor(() => expect(posts(f)).toEqual([
    { url: '/api/items/5/filing', body: { filing: 'standalone', project_key: 'DEMO' } },
  ]))
})

it('test_default_window_hides_items_older_than_14_days', async () => {
  stubApi(routes({ '/api/unfiled': [item(1, 'Fresh'), item(2, 'Stale', 'todo', { last_activity_at: ago(15 * 24) })] }))
  render(<Unfiled />)
  await screen.findByText('Fresh')
  expect(screen.queryByText('Stale')).toBeNull()
  expect(screen.getByText('Not filed yet · 1 open from the last 14 days')).toBeTruthy()
})

it('test_show_older_reveals_and_counts', async () => {
  stubApi(routes({ '/api/unfiled': [item(1, 'Fresh'), item(2, 'Stale', 'todo', { last_activity_at: ago(15 * 24) })] }))
  render(<Unfiled />)
  await userEvent.click(await screen.findByRole('button', { name: 'Show older (1)' }))
  expect(screen.getByText('Stale')).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Hide older' }))
  expect(screen.queryByText('Stale')).toBeNull()
})

it('test_only_older_items_say_so_and_offer_them', async () => {
  stubApi(routes({ '/api/unfiled': [item(2, 'Stale', 'todo', { last_activity_at: ago(15 * 24) })] }))
  render(<Unfiled />)
  expect(await screen.findByText(/Nothing to file in the last 14 days\./)).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Show older (1)' }))
  expect(screen.getByText('Stale')).toBeTruthy()
})

it('test_nothing_open_says_nothing_to_file', async () => {
  stubApi(routes({ '/api/unfiled': [] }))
  render(<Unfiled />)
  expect(await screen.findByText('Nothing to file.')).toBeTruthy()
})

it('test_newest_first', async () => {
  stubApi(routes({ '/api/unfiled': [item(1, 'Old', 'todo', { last_activity_at: ago(30) }), item(2, 'New', 'todo', { last_activity_at: ago(2) })] }))
  render(<Unfiled />)
  await screen.findByText('New')
  const titles = [...document.querySelectorAll('li.urow .ti')].map((e) => e.textContent)
  expect(titles).toEqual(['New', 'Old'])
})

it('test_bulk_ignore_three_selected_sends_three_posts_with_progress', async () => {
  const f = stubApi(routes())
  render(<Unfiled />)
  await screen.findByText('Open one')
  await userEvent.click(screen.getByLabelText('Select all shown'))
  expect(screen.getByText('3 selected')).toBeTruthy()
  const bulk = screen.getByRole('toolbar', { name: 'Bulk actions' })
  await userEvent.click(within(bulk).getByRole('button', { name: 'Ignore' }))
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('Filed 3/3'))
  expect(posts(f)).toEqual([1, 2, 5].map((id) => ({ url: `/api/items/${id}/filing`, body: { filing: 'ignored' } })))
  expect(screen.queryByText('Open one')).toBeNull()
})

it('test_bulk_stops_on_first_failure_and_shows_the_error', async () => {
  const f = stubApi(routes({ 'POST /api/items/2/filing': json({}, 500) }))
  render(<Unfiled />)
  await screen.findByText('Open one')
  for (const t of ['Open one', 'Open two', 'Open three'])
    await userEvent.click(screen.getByLabelText(`Select ${t}`))
  await userEvent.click(within(screen.getByRole('toolbar', { name: 'Bulk actions' })).getByRole('button', { name: 'Ignore' }))
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('Open two'))
  expect(posts(f).map((p) => p.url)).toEqual(['/api/items/1/filing', '/api/items/2/filing'])
  expect(screen.getByRole('status').textContent).toBe('Filed 1/3')
  expect(screen.queryByText('Open one')).toBeNull()
  expect(screen.getByText('Open two')).toBeTruthy()
})

it('test_no_typed_keys', async () => {
  stubApi(routes())
  render(<Unfiled />)
  await screen.findByText('Open one')
  expect(screen.queryAllByRole('textbox')).toHaveLength(0)
})
