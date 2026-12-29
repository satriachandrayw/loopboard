import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from '../App'
import { board, mockWidth, PROJECTS, stubApi, urls } from '../test/api'
import { clearToken } from '../token'

beforeEach(() => clearToken())
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

const routes = {
  '/api/board': board({}), '/api/projects': PROJECTS, '/api/needs-you': [], '/api/unfiled': [], '/api/stalled': [],
  '/api/evidence': { counts: { backlog: 0, ready: 0, in_progress: 0, review: 0 }, rows: [] },
  '/api/format': { counts: { task: 0, epic: 0, pr: 0 }, rows: [] },
}

it('test_an_old_inbox_link_opens_the_page_for_agents', async () => {
  mockWidth(1440)
  stubApi(routes)
  window.location.hash = '#/inbox?tab=format&project=DEMO'
  render(<App />)
  expect(await screen.findByRole('heading', { level: 1, name: 'For agents' })).toBeTruthy()
  expect(window.location.hash).toBe('#/gaps?project=DEMO&tab=format')
  expect(await screen.findByText('Everything open is filed in the format.')).toBeTruthy()
  await userEvent.click(screen.getByRole('tab', { name: 'Evidence' }))
  expect(window.location.hash).toBe('#/gaps?project=DEMO&tab=evidence')
  expect(await screen.findByText('Every open task has its evidence.')).toBeTruthy()
})

it('test_the_menu_link_has_no_count_and_other_screens_do_not_read_the_lists', async () => {
  mockWidth(1440)
  const f = stubApi(routes)
  window.location.hash = '#/board'
  render(<App />)
  expect((await screen.findByRole('link', { name: 'For agents' })).getAttribute('href')).toBe('#/gaps')
  await screen.findByRole('link', { name: 'Inbox 0' })
  expect(urls(f).filter((u) => /evidence|format/.test(u))).toEqual([])
})

it('test_a_board_without_a_sidebar_opens_it_too', async () => {
  mockWidth(390)
  stubApi(routes)
  window.location.hash = '#/board'
  render(<App />)
  expect((await screen.findByRole('link', { name: 'For agents' })).getAttribute('href')).toBe('#/gaps')
})
