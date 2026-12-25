// Selecting a Needs you row keeps the sort and the project he chose (GitHub issue #38): before, the selection link
// dropped both, so a click on a row reloaded the list oldest first, across every project.
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import Inbox from './Inbox'
import NeedsYou, { needsYouHref } from './NeedsYou'
import { resetAnswerFlag } from '../answerFlag'
import { clearToken } from '../token'
import { mockWidth, needsRow, PROJECTS, stubApi, taskView, urls } from '../test/api'
import type { Nav } from '../useNav'

const ROWS = ['DEMO-1', 'DEMO-2', 'DEMO-3'].map((ref, i) =>
  needsRow(ref, 'review', { waiting_since: 100 + i, reply_code: null }))
const detail = (n: number) => ({ ...taskView(n, 'review', { summary: `Title DEMO-${n}`, waiting_on: 'human:owner' }),
  merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1, links: [], events: [], ask: null,
  decisions: [], activity: [], activity_total: 0 })
const ON = { '/api/needs-you': ROWS, '/api/projects': PROJECTS, '/api/health': { ok: true },
  '/api/tasks/DEMO-1': detail(1), '/api/tasks/DEMO-2': detail(2), '/api/tasks/DEMO-3': detail(3) }
const NAV: Nav = { sources: [], needs: 3, unfiled: 1, inbox: 4, evidence: 0, format: 0, stalled: 0, projects: [] }
const query = () => new URLSearchParams(window.location.hash.slice(window.location.hash.indexOf('?') + 1))
const listUrls = (f: Parameters<typeof urls>[0]) => [...new Set(urls(f).filter((u) => u.startsWith('/api/needs-you')))]

beforeEach(() => { clearToken(); resetAnswerFlag(); mockWidth(1280) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

it('test_selecting_a_row_keeps_the_sort_and_the_project', async () => {
  window.location.hash = '#/inbox?tab=needs&project=DEMO&sort=newest'
  const f = stubApi(ON)
  const { rerender } = render(<NeedsYou />)
  await screen.findAllByText('Title DEMO-2')
  for (const ref of ['DEMO-2', 'DEMO-1', 'DEMO-3']) {
    // a click on the row (not on its link or a control) selects it
    const card = screen.getAllByText('Title ' + ref)[0].closest('li')!
    await userEvent.click(card.querySelector('.nr-by')!)
    expect(Object.fromEntries(query())).toEqual({ project: 'DEMO', tab: 'needs', sel: ref, sort: 'newest' })
    rerender(<NeedsYou selected={ref} />)
  }
  // each row's own link keeps them too
  const link = screen.getAllByText('Title DEMO-1')[0].closest('a')!
  expect(link.getAttribute('href')).toBe('#/inbox?project=DEMO&tab=needs&sel=DEMO-1&sort=newest')
  // the list never loaded in another order or for another project
  await waitFor(() => expect(listUrls(f).length).toBeGreaterThan(0))
  expect(listUrls(f).every((u) => u.includes('project=DEMO') && u.includes('sort=desc'))).toBe(true)
})

it('test_the_default_order_adds_no_sort_word_to_a_selection', async () => {
  window.location.hash = '#/inbox?tab=needs'
  stubApi(ON)
  render(<NeedsYou />)
  await screen.findAllByText('Title DEMO-2')
  await userEvent.click(screen.getAllByText('Title DEMO-2')[0].closest('li')!.querySelector('.nr-by')!)
  expect(window.location.hash).toBe('#/inbox?tab=needs&sel=DEMO-2')
})

it('test_a_link_to_one_row_from_elsewhere_opens_in_the_default_order', () => {
  window.location.hash = '#/inbox?tab=needs&project=DEMO&sort=newest'
  expect(needsYouHref('DEMO-1')).toBe('#/inbox?tab=needs&sel=DEMO-1')
})

it('test_switching_inbox_tabs_and_back_keeps_the_sort', async () => {
  stubApi({ ...ON, '/api/unfiled': [] })
  window.location.hash = '#/inbox?tab=needs&project=DEMO&sort=newest'
  const { rerender } = render(<Inbox nav={NAV} />)
  await userEvent.click(screen.getByRole('tab', { name: 'Unfiled 1' }))
  expect(Object.fromEntries(query())).toEqual({ project: 'DEMO', tab: 'unfiled', sort: 'newest' })
  rerender(<Inbox nav={NAV} />)
  await userEvent.click(screen.getByRole('tab', { name: 'Needs you 3' }))
  expect(Object.fromEntries(query())).toEqual({ project: 'DEMO', tab: 'needs', sort: 'newest' })
  // the default order stays out of the URL
  window.location.hash = '#/inbox?tab=needs'
  rerender(<Inbox nav={NAV} />)
  await userEvent.click(screen.getByRole('tab', { name: 'Unfiled 1' }))
  expect(window.location.hash).toBe('#/inbox?tab=unfiled')
})
