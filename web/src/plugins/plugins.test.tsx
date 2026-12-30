// Plugins in the app (docs/plugins.md): no trace while off, a way in on each width while on, and a fault that stays inside.
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from '../App'
import { board, epicCard, mockWidth, PROJECTS, stubApi, urls } from '../test/api'
import { screenName } from '../back'
import { clearToken } from '../token'

const base = { '/api/board': board({ todo: [epicCard(1, 'todo')] }), '/api/projects': PROJECTS, '/api/sources': { sources: [{ name: 'orca', state: 'good' }] } }
const ON = { ...base, '/api/health': { ok: true, principal: 'o', plugins: ['sandboxes'] }, '/api/plugins/sandboxes': { id: 'sandboxes', report: null } }
const chip = () => document.querySelector('.plugin-link')

beforeEach(() => { clearToken(); mockWidth(1440) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); window.location.hash = '' })

it('test_off_there_is_no_row_no_chip_and_no_page', async () => {
  for (const health of [{ ok: true, principal: 'o' }, { ok: true, plugins: ['unknown'] }, { ok: true, plugins: 'sandboxes' }]) {
    for (const width of [1440, 1133, 390]) {
      mockWidth(width)
      window.location.hash = '#/plugin/sandboxes'
      const f = stubApi({ ...base, '/api/health': health })
      const r = render(<App />)
      await screen.findByText('Epic 1')
      expect(window.location.hash).toBe('#/board')
      expect(chip()).toBeNull()
      expect(screen.queryByText('Sandboxes')).toBeNull()
      expect(screen.queryByRole('navigation', { name: 'Plugins' })).toBeNull()
      expect(urls(f).some((u) => u.startsWith('/api/plugins'))).toBe(false)
      r.unmount()
    }
  }
})

it('test_an_unknown_plugin_leads_to_the_board', async () => {
  window.location.hash = '#/plugin/other'
  stubApi(ON)
  render(<App />)
  await screen.findByText('Epic 1')
  await waitFor(() => expect(window.location.hash).toBe('#/board'))
})

it('test_on_a_wide_screen_it_has_a_row_under_plugins', async () => {
  stubApi(ON)
  render(<App />)
  const nav = await screen.findByRole('navigation', { name: 'Plugins' })
  const link = within(nav).getByRole('link', { name: 'Sandboxes' })
  expect(link.getAttribute('href')).toBe('#/plugin/sandboxes')
  expect(link.getAttribute('aria-current')).toBeNull()
  expect(chip()).toBeNull()
  window.location.hash = '#/plugin/sandboxes'
  expect(await screen.findByRole('heading', { name: 'Sandboxes' })).toBeTruthy()
  expect(link.getAttribute('aria-current')).toBe('page')
})

it('test_on_the_phone_the_chip_has_a_line_of_its_own_above_the_filters', async () => {
  mockWidth(390)
  stubApi(ON)
  render(<App />)
  const link = await screen.findByRole('link', { name: 'Sandboxes' })
  expect(link.closest('.plugin-line')?.nextElementSibling?.className).toBe('filters')
  expect(document.querySelectorAll('.plugin-link')).toHaveLength(1)
})

it('test_on_the_ipad_the_chip_stands_beside_sources', async () => {
  mockWidth(1133)
  stubApi(ON)
  render(<App />)
  const link = await screen.findByRole('link', { name: 'Sandboxes' })
  expect(document.querySelector('.plugin-line')).toBeNull()
  await waitFor(() => expect(link.previousElementSibling?.textContent).toBe('Sources'))
})

it('test_the_chip_is_on_all_work_only_and_the_page_stays_under_that_tab', async () => {
  mockWidth(390)
  stubApi(ON)
  window.location.hash = '#/board?project=DEMO'
  const r = render(<App />)
  await screen.findByText('Epic 1')
  await new Promise((done) => setTimeout(done, 20))
  expect(chip()).toBeNull()
  r.unmount()
  window.location.hash = '#/plugin/sandboxes'
  render(<App />)
  await screen.findByRole('heading', { name: 'Sandboxes' })
  expect(screen.getByRole('link', { name: 'All work' }).getAttribute('aria-current')).toBe('page')
})

it('test_a_fault_in_the_page_leaves_the_menu_and_the_board_working', async () => {
  vi.spyOn(console, 'error').mockImplementation(() => {})
  const quiet = (e: Event) => e.preventDefault()
  window.addEventListener('error', quiet)
  // A report without its lists, as one that got past the server's check would be.
  stubApi({ ...ON, '/api/plugins/sandboxes': { id: 'sandboxes', made_at: 1, old_after: 900, tasks: [], report: { machines: null } } })
  window.location.hash = '#/plugin/sandboxes'
  render(<App />)
  expect((await screen.findByRole('alert')).textContent).toBe("This page can't be shown. The rest of Loopboard works.")
  expect(screen.getByRole('heading', { name: 'Sandboxes' })).toBeTruthy()
  const menu = screen.getByRole('navigation', { name: 'Main' })
  window.location.hash = within(menu).getByRole('link', { name: 'All work' }).getAttribute('href')!
  expect(await screen.findByText('Epic 1')).toBeTruthy()
  expect(screen.queryByRole('alert')).toBeNull()
  window.removeEventListener('error', quiet)
})

it('test_switched_on_after_a_failed_read_shows_at_the_next_page', async () => {
  let up = false
  stubApi({ ...ON, '/api/health': () => up ? ON['/api/health'] : new Response('no', { status: 500 }) })
  render(<App />)
  await screen.findByText('Epic 1')
  expect(screen.queryByRole('navigation', { name: 'Plugins' })).toBeNull()
  up = true
  window.location.hash = '#/stalled'
  expect(await screen.findByRole('navigation', { name: 'Plugins' })).toBeTruthy()
})

it('test_a_task_opened_from_the_page_goes_back_to_it_by_name', () => {
  expect(screenName('#/plugin/sandboxes')).toBe('Sandboxes')
  expect(screenName('#/plugin/other')).toBe('All work')
})
