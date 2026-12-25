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
  sources: [], needs: 2, unfiled: 1, inbox: 3, evidence: 99, format: 98, stalled: 4,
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

// Navigation D2 (issue #41): the sidebar lists projects only. A project opens its status; its epics are behind the
// project bar's Epics button. Projects no longer expand into epics, and no epic row opens a board from here.
it('test_sidebar_lists_projects_only_and_each_opens_its_status', () => {
  render(<Sidebar nav={NAV} route={route({ screen: 'status', project: 'DEMO' })} />)
  const projects = within(screen.getByRole('navigation', { name: 'Projects' }))
  const link = projects.getByRole('link', { name: /^Demo/ })
  expect(link.getAttribute('href')).toBe('#/status?project=DEMO')
  expect(link.getAttribute('aria-current')).toBe('page')
  expect(projects.getAllByRole('link')).toHaveLength(1)
  expect(projects.queryByRole('button')).toBeNull()
  expect(screen.queryByRole('link', { name: /Epic 1/ })).toBeNull()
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
  expect(await screen.findByRole('heading', { level: 1, name: 'Demo' })).toBeTruthy()
  expect(screen.getByTestId('status-headline')).toBeTruthy()
  // the project bar of D2: the picker and Epics, nothing else
  const bar = screen.getByRole('navigation', { name: 'Project' })
  expect(within(bar).getAllByRole('button').map((b) => b.textContent)).toEqual(['Demo', 'Epics'])
  expect(within(bar).queryAllByRole('link')).toHaveLength(0)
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

it('test_no_view_switch', async () => {
  app()
  for (const h of ['#/board', '#/board?project=DEMO&epic=DEMO-E1', '#/stalled', '#/inbox?tab=needs']) {
    window.location.hash = h
    const r = render(<App />)
    await within(document.querySelector('aside')!).findByRole('link', { name: /^Demo/ })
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
  // the epic's board (D2): the path up, the project to its status and the epic to its page
  const path = await screen.findByRole('navigation', { name: 'Breadcrumb' })
  expect(await within(path).findByRole('link', { name: 'Demo' })).toBeTruthy()
  expect(within(path).getByRole('link', { name: 'Demo' }).getAttribute('href')).toBe('#/status?project=DEMO')
  expect(within(path).getByRole('link', { name: 'E1 Epic 1' }).getAttribute('href')).toBe('#/epic/DEMO-E1')
  expect(await screen.findByText('Task 1')).toBeTruthy()
})

it('test_url_wins_over_the_stored_project', async () => {
  localStorage.setItem('loopboard.project', 'SAMPLE')
  app()
  window.location.hash = '#/board?project=DEMO'
  render(<App />)
  const bar = await screen.findByRole('navigation', { name: 'Project' })
  expect(await within(bar).findByText('Demo')).toBeTruthy()
})

it('test_no_project_chips_on_any_screen', async () => {
  app({ '/api/needs-you': [needsRow('DEMO-1', 'decide')], '/api/unfiled': [{
    id: 1, source: 'kanban', external_id: '1', title: 'I1', url: null, owner: null, waiting_on: null,
    last_activity_at: nowSeconds() - 60, project_key: null, status_category: 'todo', category: 'todo', merged_at: null, live_at: null }] })
  for (const h of ['#/board', '#/board?project=DEMO&epic=DEMO-E1', '#/stalled', '#/inbox?tab=needs', '#/inbox?tab=unfiled']) {
    window.location.hash = h
    const r = render(<App />)
    await within(document.querySelector('aside')!).findByRole('link', { name: /^Demo/ })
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

it('test_no_root_zoom', () => {
  render(<Sidebar nav={NAV} route={route()} />)
  expect(document.documentElement.style.zoom).toBe('')
})
