import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from '../App'
import css from '../index.css?raw'
import html from '../../index.html?raw'
import { nowSeconds } from '../format'
import type { Route } from '../nav'
import { clearToken } from '../token'
import { board, epicCard, mockWidth, projectStatus, PROJECTS, stubApi } from '../test/api'
import type { Nav } from '../useNav'
import BottomNav from './BottomNav'
import { projectOfKey } from '../projectNav'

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
  '/api/stalled': [],
}

const NAV: Nav = {
  sources: [], needs: 2, unfiled: 1, inbox: 3, evidence: 99, format: 98, stalled: 4,
  projects: [{ key: 'DEMO', name: 'Demo', open: 1, parked: 0, done: 0, epics: [{ key: 'DEMO-E1', title: 'Epic 1', column: 'todo' }] }],
}
const route = (r: Partial<Route> = {}): Route => ({ screen: 'board', key: null, project: '', epic: '', tab: 'needs', sel: null, ...r })
const bar = () => screen.getByRole('navigation', { name: 'Bottom navigation' })

beforeEach(() => clearToken())
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

// Phone, iPad mini portrait and landscape: the bar replaces the sidebar and the phone drawer.
it.each([390, 744, 1133])('test_bottom_bar_replaces_sidebar_at_%ipx', async (px) => {
  mockWidth(px)
  stubApi(routes)
  render(<App />)
  const nav = within(bar())
  expect(await nav.findByRole('link', { name: 'Inbox 4' })).toBeTruthy()
  expect(nav.getByRole('link', { name: 'All work' }).getAttribute('href')).toBe('#/board')
  expect(nav.getByRole('link', { name: 'Stalled 0' }).getAttribute('href')).toBe('#/stalled')
  expect(nav.getByRole('link', { name: 'Projects' })).toBeTruthy()
  expect(screen.queryByRole('navigation', { name: 'Main' })).toBeNull()
  expect(screen.queryByRole('navigation', { name: 'Projects' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Open navigation' })).toBeNull()
})

// Desktop keeps its sidebar and gets no bar, from 1280 px up.
it.each([1280, 1440])('test_desktop_keeps_sidebar_without_bar_at_%ipx', async (px) => {
  mockWidth(px)
  stubApi(routes)
  render(<App />)
  expect(await screen.findByRole('navigation', { name: 'Main' })).toBeTruthy()
  expect(screen.getByRole('navigation', { name: 'Projects' })).toBeTruthy()
  expect(screen.queryByRole('navigation', { name: 'Bottom navigation' })).toBeNull()
})

it('test_bar_tab_order_and_current_page', () => {
  render(<BottomNav nav={NAV} route={route({ screen: 'stalled' })} />)
  const items = within(bar()).getAllByRole('listitem').map((li) => li.firstElementChild!)
  expect(items.map((el) => el.textContent?.replace(/\d+/, '').trim())).toEqual(['Inbox', 'All work', 'Stalled', 'Projects'])
  expect(within(bar()).getByRole('link', { name: 'Stalled 4' }).getAttribute('aria-current')).toBe('page')
  expect(within(bar()).getByRole('link', { name: 'Inbox 3' }).getAttribute('aria-current')).toBeNull()
})

it('test_all_work_is_current_only_without_a_project_or_epic', () => {
  const r = render(<BottomNav nav={NAV} route={route()} />)
  expect(within(bar()).getByRole('link', { name: 'All work' }).getAttribute('aria-current')).toBe('page')
  r.unmount()
  render(<BottomNav nav={NAV} route={route({ project: 'DEMO' })} />)
  expect(within(bar()).getByRole('link', { name: 'All work' }).getAttribute('aria-current')).toBeNull()
  expect(within(bar()).getByRole('link', { name: 'Projects' }).getAttribute('aria-current')).toBe('page')
})

it('test_all_work_clears_the_stored_project', async () => {
  localStorage.setItem('loopboard.project', 'DEMO')
  render(<BottomNav nav={NAV} route={route({ project: 'DEMO' })} />)
  await userEvent.click(within(bar()).getByRole('link', { name: 'All work' }))
  expect(localStorage.getItem('loopboard.project') ?? '').toBe('')
})

// Amber is for "waiting on you": the Inbox badge only, and only when it is above zero.
it('test_only_a_nonzero_inbox_badge_is_amber', () => {
  const r = render(<BottomNav nav={NAV} route={route()} />)
  const inbox = within(bar()).getByRole('link', { name: 'Inbox 3' })
  const stalled = within(bar()).getByRole('link', { name: 'Stalled 4' })
  expect(inbox.querySelector('.bg-you')).not.toBeNull()
  expect(stalled.querySelector('.bg-you')).toBeNull()
  r.unmount()
  render(<BottomNav nav={{ ...NAV, inbox: 0 }} route={route()} />)
  expect(within(bar()).getByRole('link', { name: 'Inbox 0' }).querySelector('.bg-you')).toBeNull()
})

it('test_failed_count_shows_the_tab_without_a_badge', () => {
  render(<BottomNav nav={{ ...NAV, inbox: null, stalled: null }} route={route()} />)
  expect(within(bar()).getByRole('link', { name: 'Inbox' })).toBeTruthy()
  expect(within(bar()).getByRole('link', { name: 'Stalled' })).toBeTruthy()
})

// Navigation D2 (issue #41): Projects opens the last project's status at once, no sheet in between.
it('test_projects_tab_opens_the_last_projects_status', async () => {
  localStorage.setItem('loopboard.lastProject', 'SAMPLE')
  render(<BottomNav nav={NAV} route={route({ screen: 'stalled' })} />)
  const tab = within(bar()).getByRole('link', { name: 'Projects' })
  expect(tab.getAttribute('href')).toBe('#/status?project=SAMPLE')
  await userEvent.click(tab)
  expect(screen.queryByRole('dialog')).toBeNull()
  localStorage.removeItem('loopboard.lastProject')
})

// Before any project was opened on the device (Q3 b): the tab opens the project picker, not a project chosen for him.
it('test_projects_tab_opens_the_picker_before_any_project_was_opened', () => {
  localStorage.removeItem('loopboard.lastProject')
  // the board's old project filter is no remembered project
  localStorage.setItem('loopboard.project', 'DEMO')
  render(<BottomNav nav={NAV} route={route()} />)
  expect(within(bar()).getByRole('link', { name: 'Projects' }).getAttribute('href')).toBe('#/projects')
  localStorage.removeItem('loopboard.project')
})

it('test_opening_a_project_screen_makes_it_the_last_project', async () => {
  localStorage.removeItem('loopboard.lastProject')
  mockWidth(390)
  stubApi({ ...routes, '/api/projects/SAMPLE/status': projectStatus() })
  window.location.hash = '#/status?project=SAMPLE'
  render(<App />)
  await waitFor(() => expect(localStorage.getItem('loopboard.lastProject')).toBe('SAMPLE'))
  expect(within(bar()).getByRole('link', { name: 'Projects' }).getAttribute('href')).toBe('#/status?project=SAMPLE')
  // the board's own project filter is left alone (All work still shows every project)
  expect(localStorage.getItem('loopboard.project')).toBeNull()
  localStorage.removeItem('loopboard.lastProject')
})

// The bar sits in the page flow (sticky), so the last row of a list scrolls clear of it, and it pads the
// home-indicator inset on phones. The viewport must opt into the inset or env() reads 0 on iOS.
it('test_bar_css_keeps_lists_clear_and_pads_the_safe_area', () => {
  const rule = /\.bottom-nav \{([^}]*)\}/.exec(css)?.[1] ?? ''
  expect(rule).toContain('position: sticky')
  expect(rule).toContain('bottom: 0')
  expect(rule).not.toContain('fixed')
  expect(rule).toContain('padding-bottom: env(safe-area-inset-bottom)')
  expect(html).toContain('viewport-fit=cover')
})

// With the bar, the Inbox detail pane (sticky, own scroll) ends above it rather than under it.
it('test_split_detail_pane_stops_above_the_bar', () => {
  expect(css).toContain('.split .r { position: sticky; top: 0; align-self: flex-start; max-height: calc(100dvh - var(--bottom-nav-h, 0px));')
  expect(/\.app\.with-bottom-nav \{[^}]*--bottom-nav-h: calc\(56px \+ env\(safe-area-inset-bottom\)\)/.test(css)).toBe(true)
})

it('test_a_task_or_epic_key_names_its_project', () => {
  expect(['DEMO-41', 'DEMO-E1', 'MY-APP-E3', 'x'].map(projectOfKey)).toEqual(['DEMO', 'DEMO', 'MY-APP', ''])
})
