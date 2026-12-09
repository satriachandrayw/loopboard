import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from './App'
import { clearToken } from './token'
import { nowSeconds } from './format'
import { board, epicCard, mockMatchMedia, mockWidth, PROJECTS, stubApi, urls } from './test/api'

const unfiled = (id: number, category: string) => ({
  id, source: 'kanban', external_id: String(id), title: `I${id}`, url: null, owner: null, waiting_on: null,
  last_activity_at: nowSeconds() - 3600, project_key: null, status_category: category, category, merged_at: null, live_at: null,
})
const routes = {
  '/api/board': board({ todo: [epicCard(1, 'todo')] }),
  '/api/projects': PROJECTS,
  '/api/needs-you': [{ kind: 'epic', id: 1, ref: 'DEMO-E1', title: 'x', waiting_on: 'human:o', waiting_since: 1, reasons: [] },
    { kind: 'epic', id: 2, ref: 'DEMO-E2', title: 'y', waiting_on: 'human:o', waiting_since: 1, reasons: [] }],
  '/api/unfiled': [unfiled(1, 'todo'), unfiled(2, 'done'), unfiled(3, 'review')],
}

beforeEach(() => { clearToken(); mockMatchMedia(false) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

it('test_malformed_epic_hash_falls_back_to_board', async () => {
  stubApi(routes)
  window.location.hash = '#/epic/%E0%A4%A'
  render(<App />)
  await waitFor(() => expect(screen.getByText('Epic 1')).toBeTruthy())
})

it('test_sidebar_nav_order_and_no_epics_tasks_links', async () => {
  stubApi(routes)
  render(<App />)
  expect(screen.getByText('◎ loopboard')).toBeTruthy()
  const nav = screen.getByRole('navigation', { name: 'Main' })
  const links = within(nav).getAllByRole('link')
  expect(links.map((l) => l.getAttribute('href'))).toEqual(['#/inbox', '#/board', '#/stalled'])
  expect(links.map((l) => l.textContent?.replace(/\d+$/, '').trim())).toEqual(['Inbox', 'All work', 'Stalled'])
  expect(links[1].getAttribute('aria-current')).toBe('page')
  expect(screen.queryByRole('link', { name: 'Epics' })).toBeNull()
  expect(screen.queryByRole('link', { name: 'Tasks' })).toBeNull()
  expect(screen.queryByRole('navigation', { name: 'Tabs' })).toBeNull()
})

it('test_inbox_count_is_needs_you_plus_recent_unfiled', async () => {
  stubApi(routes)
  render(<App />)
  // 2 Needs you rows + 2 open unfiled items from the last 14 days (the done one is not counted).
  expect(await screen.findByRole('link', { name: 'Inbox 4' })).toBeTruthy()
})

it('test_board_reads_the_project_from_the_url', async () => {
  window.location.hash = '#/board?project=DEMO'
  const f = stubApi(routes)
  render(<App />)
  await waitFor(() => expect(urls(f)).toContain('/api/board?project=DEMO'))
})

it('test_no_free_text_project_input_on_any_screen', async () => {
  stubApi(routes)
  for (const h of ['#/board', '#/inbox?tab=needs', '#/stalled', '#/inbox?tab=unfiled']) {
    window.location.hash = h
    const r = render(<App />)
    await screen.findByRole('button', { name: 'Expand Demo' })
    expect(screen.queryByRole('textbox', { name: /project/i })).toBeNull()
    expect(screen.queryAllByRole('textbox')).toHaveLength(0)
    r.unmount()
  }
})

it('test_task_hash_opens_task_detail', async () => {
  stubApi({ ...routes, '/api/tasks/DEMO-3': { id: 3, key: 'DEMO-3', type: 'task', summary: 'Detail summary', description: 'd',
    done_when: 'w', project_key: 'DEMO', epic_key: null, status: 'todo', flags: [], reason: 'Moved by hand', priority: 'medium',
    owner: 'coder', waiting_on: 'agent:coder', waiting_since: 1, stalled: false, refs: [], reporter: 'owner', links_summary: {},
    last_activity_at: 1, merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1, links: [], events: [] } })
  window.location.hash = '#/task/DEMO-3'
  render(<App />)
  expect(await screen.findByText('Detail summary')).toBeTruthy()
})

it('test_needs_you_selection_route_keeps_nav_on', async () => {
  stubApi({ ...routes, '/api/needs-you': [] })
  window.location.hash = '#/needs-you/DEMO-1'
  render(<App />)
  await waitFor(() => expect(window.location.hash).toBe('#/inbox?tab=needs&sel=DEMO-1'))
  await screen.findByText('Nothing needs you right now.')
  const nav = screen.getByRole('navigation', { name: 'Main' })
  expect(within(nav).getAllByRole('link')[0].getAttribute('aria-current')).toBe('page')
})

it('test_old_unfiled_and_tasks_routes_redirect', async () => {
  stubApi(routes)
  window.location.hash = '#/unfiled'
  const r = render(<App />)
  await waitFor(() => expect(window.location.hash).toBe('#/inbox?tab=unfiled'))
  r.unmount()
  window.location.hash = '#/tasks?project=DEMO&epic=DEMO-E1'
  render(<App />)
  await waitFor(() => expect(window.location.hash).toBe('#/board?project=DEMO&epic=DEMO-E1'))
})

it('test_needs_you_count_excludes_later_rows', async () => {
  const row = (ref: string, ask_kind: string) => ({ kind: 'task', id: 1, ref, title: ref, waiting_on: 'human:o', waiting_since: 1,
    reasons: ['waiting on you'], ask_kind })
  stubApi({ ...routes, '/api/unfiled': [], '/api/needs-you': [row('DEMO-1', 'decide'), row('DEMO-2', 'later'), row('DEMO-3', 'review'), row('DEMO-4', 'later')] })
  render(<App />)
  expect(await screen.findByRole('link', { name: 'Inbox 2' })).toBeTruthy()
})

it('test_phone_drawer_replaces_bottom_tabs', async () => {
  mockMatchMedia(true)
  vi.stubGlobal('innerWidth', 375)
  stubApi(routes)
  render(<App />)
  expect(screen.queryByRole('navigation', { name: 'Tabs' })).toBeNull()
  expect(screen.queryByRole('navigation', { name: 'Main' })).toBeNull()
  const open = screen.getByRole('button', { name: 'Open navigation' })
  expect(open.textContent).toBe('☰')
  await userEvent.click(open)
  const dialog = await screen.findByRole('dialog', { name: 'Navigation' })
  expect(within(dialog).getByRole('button', { name: 'Close navigation' }).textContent).toBe('×')
})

it('test_phone_drawer_lists_inbox_with_count_at_390px', async () => {
  mockMatchMedia(true)
  vi.stubGlobal('innerWidth', 390)
  stubApi(routes)
  render(<App />)
  await userEvent.click(screen.getByRole('button', { name: 'Open navigation' }))
  const dialog = await screen.findByRole('dialog', { name: 'Navigation' })
  expect(await within(dialog).findByRole('link', { name: 'Inbox 4' })).toBeTruthy()
})

it('test_drawer_closes_on_navigation_and_escape', async () => {
  mockMatchMedia(true)
  stubApi(routes)
  render(<App />)
  await userEvent.click(screen.getByRole('button', { name: 'Open navigation' }))
  const dialog = await screen.findByRole('dialog', { name: 'Navigation' })
  await userEvent.click(within(dialog).getByRole('link', { name: /^Stalled/ }))
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  await userEvent.click(screen.getByRole('button', { name: 'Open navigation' }))
  await screen.findByRole('dialog', { name: 'Navigation' })
  await userEvent.keyboard('{Escape}')
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  await userEvent.click(screen.getByRole('button', { name: 'Open navigation' }))
  await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Close navigation' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
})

it('test_desktop_sidebar_inline_without_button_at_1280px', async () => {
  mockWidth(1280)
  stubApi(routes)
  render(<App />)
  expect(screen.queryByRole('button', { name: 'Open navigation' })).toBeNull()
  expect(screen.getByRole('navigation', { name: 'Main' })).toBeTruthy()
  expect(screen.getByRole('navigation', { name: 'Projects' })).toBeTruthy()
  expect(screen.queryByRole('dialog')).toBeNull()
})
