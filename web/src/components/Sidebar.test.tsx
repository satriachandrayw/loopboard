import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from '../App'
import Sidebar from './Sidebar'
import { nowSeconds } from '../format'
import type { Route } from '../nav'
import { clearToken } from '../token'
import { board, epicCard, mockMatchMedia, needsRow, projectStatus, PROJECTS, stubApi, taskView, tasksBoard } from '../test/api'
import type { Nav } from '../useNav'

beforeEach(() => { clearToken(); mockMatchMedia(false) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

const NAV: Nav = {
  needs: 2, unfiled: 1, inbox: 3, evidence: 99, format: 98, stalled: 4,
  projects: [{ key: 'DEMO', name: 'Demo', open: 1, parked: 1, done: 0,
    epics: [{ key: 'DEMO-E1', title: 'Epic 1', column: 'todo' }, { key: 'DEMO-E2', title: 'Epic 2', column: 'backlog' }] }],
}
const route = (r: Partial<Route> = {}): Route => ({ screen: 'board', key: null, project: '', epic: '', tab: 'needs', sel: null, ...r })

it('test_sidebar_links_and_current_page', () => {
  render(<Sidebar nav={NAV} route={route({ screen: 'stalled' })} />)
  const main = within(screen.getByRole('navigation', { name: 'Main' }))
  expect(main.getByRole('link', { name: 'Inbox 3' }).getAttribute('href')).toBe('#/inbox')
  expect(main.getByRole('link', { name: 'All work' }).getAttribute('href')).toBe('#/board')
  const stalled = main.getByRole('link', { name: 'Stalled 4' })
  expect(stalled.getAttribute('href')).toBe('#/stalled')
  expect(stalled.getAttribute('aria-current')).toBe('page')
  expect(main.getByRole('link', { name: 'Inbox 3' }).getAttribute('aria-current')).toBeNull()
})

it('test_sidebar_inbox_count_is_the_sum', () => {
  render(<Sidebar nav={NAV} route={route()} />)
  expect(screen.getByRole('link', { name: 'Inbox 3' })).toBeTruthy()
})

it('test_failed_count_hides_only_its_own_badge', () => {
  render(<Sidebar nav={{ ...NAV, inbox: null, needs: null }} route={route()} />)
  expect(screen.getByRole('link', { name: 'Inbox' })).toBeTruthy()
  expect(screen.getByRole('link', { name: 'Stalled 4' })).toBeTruthy()
})

it('test_labels_section_not_rendered', () => {
  render(<Sidebar nav={NAV} route={route()} />)
  expect(screen.queryByText('Labels')).toBeNull()
  expect(screen.getByRole('heading', { name: 'Projects' })).toBeTruthy()
})

it('test_theme_toggle_has_three_options', async () => {
  render(<Sidebar nav={NAV} route={route()} />)
  const group = within(screen.getByRole('group', { name: 'Theme' }))
  expect(group.getAllByRole('button').map((b) => b.textContent)).toEqual(['System', 'Light', 'Dark'])
  await userEvent.click(group.getByRole('button', { name: 'Dark' }))
  expect(group.getByRole('button', { name: 'Dark' }).getAttribute('aria-pressed')).toBe('true')
  expect(document.documentElement.classList.contains('dark')).toBe(true)
  await userEvent.click(group.getByRole('button', { name: 'System' }))
})

it('test_tree_groups_parked_and_done_epics', async () => {
  localStorage.setItem('loopboard.nav.open', JSON.stringify(['DEMO']))
  render(<Sidebar nav={NAV} route={route()} />)
  expect(screen.getByRole('link', { name: /Epic 1/ }).getAttribute('href')).toBe('#/board?project=DEMO&epic=DEMO-E1')
  await userEvent.click(screen.getByRole('button', { name: 'Backlog 1' }))
  expect(screen.getByRole('link', { name: /Epic 2/ }).getAttribute('href')).toBe('#/epic/DEMO-E2')
})

it('test_project_without_open_epics_says_so', () => {
  localStorage.setItem('loopboard.nav.open', JSON.stringify(['DEMO']))
  const nav = { ...NAV, projects: [{ key: 'DEMO', name: 'Demo', open: 0, parked: 0, done: 0, epics: [] }] }
  render(<Sidebar nav={nav} route={route()} />)
  expect(screen.getByText('No open epics.')).toBeTruthy()
})

// ---- the tree wired into the app

const lane = (n: number, tasks: Record<string, unknown[]>, progress = { done: 0, total: 1 }) =>
  ({ epic: { key: `DEMO-E${n}`, title: `Epic ${n}`, progress }, tasks })
const app = (extra: Record<string, unknown> = {}) => stubApi({
  '/api/projects': PROJECTS,
  '/api/board': board({ todo: [epicCard(1, 'todo'), epicCard(2, 'todo')] }),
  '/api/projects/DEMO/tasks': tasksBoard([
    lane(1, { todo: [taskView(1, 'todo')] }),
    lane(2, { todo: [taskView(2, 'todo', { epic_key: 'DEMO-E2' })] }),
  ]),
  ...extra,
})

it('test_project_link_opens_status', async () => {
  app({ '/api/projects/DEMO/status': projectStatus() })
  render(<App />)
  const link = await within(document.querySelector('aside')!).findByRole('link', { name: /^Demo/ })
  expect(link.getAttribute('href')).toBe('#/status?project=DEMO')
  await userEvent.click(link)
  expect(window.location.hash).toBe('#/status?project=DEMO')
  expect(localStorage.getItem('loopboard.project')).toBe('DEMO')
  expect(await screen.findByRole('heading', { level: 1, name: 'Demo' })).toBeTruthy()
  expect(screen.getByTestId('status-headline')).toBeTruthy()
  expect(await screen.findByRole('button', { name: 'Collapse Demo' })).toBeTruthy()
  expect(within(document.querySelector('aside')!).getByRole('link', { name: /^Demo/ }).getAttribute('aria-current')).toBe('page')
})

it('test_status_board_link_opens_epics_board', async () => {
  app({ '/api/projects/DEMO/status': projectStatus() })
  window.location.hash = '#/status?project=DEMO'
  render(<App />)
  const rest = await screen.findByRole('navigation', { name: 'The rest' })
  await userEvent.click(within(rest).getByRole('link', { name: 'Board' }))
  expect(window.location.hash).toBe('#/board?project=DEMO')
  const main = document.querySelector('.main-col') as HTMLElement
  expect(await within(main).findByRole('link', { name: 'Epic 1' })).toBeTruthy()
  expect(within(main).queryByTestId('status-headline')).toBeNull()
})

it('test_epic_row_click_shows_that_epics_tasks', async () => {
  app()
  render(<App />)
  await userEvent.click(await screen.findByRole('button', { name: 'Expand Demo' }))
  await userEvent.click(await within(document.querySelector('aside')!).findByRole('link', { name: /Epic 1/ }))
  expect(window.location.hash).toBe('#/board?project=DEMO&epic=DEMO-E1')
  expect(await screen.findByText('Task 1')).toBeTruthy()
  expect(screen.queryByText('Task 2')).toBeNull()
})

it('test_no_view_switch', async () => {
  app()
  for (const h of ['#/board', '#/board?project=DEMO&epic=DEMO-E1', '#/stalled', '#/inbox?tab=needs']) {
    window.location.hash = h
    const r = render(<App />)
    await screen.findByRole('button', { name: /^(Expand|Collapse) Demo/ })
    expect(screen.queryByRole('group', { name: 'View' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Epics' })).toBeNull()
    r.unmount()
  }
})

it('test_epic_strip_progress_text', async () => {
  app({
    '/api/projects/DEMO/tasks': tasksBoard([lane(1, {
      todo: [taskView(1, 'todo', { waiting_on: 'human:owner' }), taskView(2, 'todo')],
    }, { done: 3, total: 5 })]),
  })
  window.location.hash = '#/board?project=DEMO&epic=DEMO-E1'
  render(<App />)
  expect(await screen.findByText('3 of 5 tasks done')).toBeTruthy()
  expect(screen.getByText('1 waiting on you')).toBeTruthy()
})

it('test_filters_restored_from_url_on_reload', async () => {
  app()
  window.location.hash = '#/board?project=DEMO&epic=DEMO-E1'
  render(<App />)
  expect(await screen.findByText('Demo › Epic 1')).toBeTruthy()
  expect(await screen.findByText('Task 1')).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Collapse Demo' })).toBeTruthy()
})

it('test_url_wins_over_the_stored_project', async () => {
  localStorage.setItem('loopboard.project', 'SAMPLE')
  app()
  window.location.hash = '#/board?project=DEMO'
  render(<App />)
  expect(await screen.findByRole('button', { name: 'Clear project filter' })).toBeTruthy()
  expect(screen.getByText('Demo', { selector: 'nav[aria-label="Filter"] span' })).toBeTruthy()
})

it('test_no_project_chips_on_any_screen', async () => {
  app({ '/api/needs-you': [needsRow('DEMO-1', 'decide')], '/api/unfiled': [{
    id: 1, source: 'kanban', external_id: '1', title: 'I1', url: null, owner: null, waiting_on: null,
    last_activity_at: nowSeconds() - 60, project_key: null, status_category: 'todo', category: 'todo', merged_at: null, live_at: null }] })
  for (const h of ['#/board', '#/board?project=DEMO&epic=DEMO-E1', '#/stalled', '#/inbox?tab=needs', '#/inbox?tab=unfiled']) {
    window.location.hash = h
    const r = render(<App />)
    await screen.findByRole('button', { name: /^(Expand|Collapse) Demo/ })
    expect(screen.queryByRole('group', { name: 'Project' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'All projects' })).toBeNull()
    r.unmount()
  }
})

it('test_tasks_lane_filter_by_epic_empty_message', async () => {
  app()
  window.location.hash = '#/board?project=DEMO&epic=DEMO-E9'
  render(<App />)
  expect(await screen.findByText('No tasks in this epic yet.')).toBeTruthy()
  await waitFor(() => expect(screen.queryByText('Task 1')).toBeNull())
})

it('test_epic_key_is_short_and_never_wraps', () => {
  localStorage.setItem('loopboard.nav.open', JSON.stringify(['DEMO']))
  try {
    render(<Sidebar nav={NAV} route={route()} />)
    const link = screen.getByRole('link', { name: /Epic 1/ })
    expect(link.getAttribute('title')).toBe('DEMO-E1')
    const key = within(link).getByText('E1')
    expect(key.className).toContain('whitespace-nowrap')
    expect(key.className).toContain('shrink-0')
  } finally {
    localStorage.removeItem('loopboard.nav.open')
  }
})

it('test_project_overflow_footer', () => {
  localStorage.setItem('loopboard.nav.open', JSON.stringify(['DEMO']))
  try {
    const epics = Array.from({ length: 7 }, (_, i) => ({ key: `DEMO-E${i + 1}`, title: `Epic ${i + 1}`, column: 'todo' }))
    render(<Sidebar nav={{ ...NAV, projects: [{ key: 'DEMO', name: 'Demo', open: 7, parked: 0, done: 2, epics }] }} route={route()} />)
    expect(screen.getByRole('link', { name: '2 more open · Done 2' })).toBeTruthy()
  } finally {
    localStorage.removeItem('loopboard.nav.open')
  }
})

it('test_no_root_zoom', () => {
  render(<Sidebar nav={NAV} route={route()} />)
  expect(document.documentElement.style.zoom).toBe('')
})
