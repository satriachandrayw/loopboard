import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ProjectStatus from './ProjectStatus'
import { clearToken } from '../token'
import { mockMatchMedia, mockWidth, PROJECTS, stubApi, urls } from '../test/api'

beforeEach(() => { clearToken(); mockMatchMedia(false); localStorage.clear(); window.location.hash = '#/status?project=DEMO' })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); window.location.hash = '' })

const NOW = Math.floor(Date.UTC(2026, 11, 14, 3, 0, 0) / 1000) // Monday 14 Dec, 10:00 WIB
const H = 3600
const D = 86400

const STATUS = {
  project: { key: 'DEMO', name: 'Demo app' }, forget_days: 7,
  headline: { moving: 6, waits_on_you: 1, forgotten: 16, top_epic: { key: 'DEMO-E1', title: 'Bigger catalog', count: 8 } },
  needs: [
    { key: 'DEMO-175', kind: 'you', text: 'Docs change: Merge PR app#226?', summary: 'Docs change', epic: null,
      at: NOW - 17 * H, button: 'Review', url: 'https://github.com/acme/app/pull/226' },
    { key: 'DEMO-200', kind: 'you', text: 'Ship on Friday?', summary: 'Release plan', epic: null,
      at: NOW - 2 * H, button: 'Answer', url: null },
    { key: 'DEMO-26', kind: 'nothing_running', text: 'Export 20 paid orders', summary: 'Export 20 paid orders',
      epic: { key: 'DEMO-E2', title: 'Reports' }, at: NOW - 22 * D, button: 'Open', url: null },
  ],
  update: [
    { key: 'DEMO-188', text: "Sunday's Reel is ready and needs your OK by Sunday 19:00.", at: NOW - 2 * H, by: 'bot' },
    { key: 'DEMO-162', text: 'Quiz update: PR #228 open', at: NOW - 5 * H, by: null },
  ],
  more_moved: 4,
  forgotten: [
    { epic: { key: 'DEMO-E1', title: 'Bigger catalog' }, count: 2, oldest_at: NOW - 23 * D,
      tasks: [{ key: 'DEMO-7', summary: 'Varied picks', last_at: NOW - 23 * D }, { key: 'DEMO-8', summary: 'More sizes', last_at: NOW - 10 * D }] },
    { epic: null, count: 1, oldest_at: NOW - 12 * D, tasks: [{ key: 'DEMO-9', summary: 'Loose end', last_at: NOW - 12 * D }] },
  ],
  not_started: [{ key: 'DEMO-30', summary: 'Fresh idea' }],
  release: 2, parked_epics: 7,
}

const EMPTY = { ...STATUS, headline: { moving: 0, waits_on_you: 0, forgotten: 0, top_epic: null }, needs: [], update: [],
  more_moved: 0, forgotten: [], not_started: [], release: 0, parked_epics: 0 }

async function show(body: unknown = STATUS) {
  vi.useFakeTimers({ now: NOW * 1000, shouldAdvanceTime: true })
  const f = stubApi({ '/api/projects': PROJECTS, '/api/projects/DEMO/status': body })
  const r = render(<ProjectStatus />)
  await screen.findByRole('heading', { level: 1, name: 'Demo app' })
  return { f, ...r }
}

const region = (name: string) => screen.getByRole('region', { name })

it('test_reads_the_projects_status', async () => {
  const { f } = await show()
  expect(urls(f)).toContain('/api/projects/DEMO/status')
})

it('test_headline_names_counts_and_top_epic', async () => {
  await show()
  const h = screen.getByTestId('status-headline')
  expect(h.textContent).toBe('6 moving, 1 waits on you, 16 forgotten · 8 in Bigger catalog')
  expect(within(h).getByText('16 forgotten').className).toContain('sp-red')
  cleanup()
  await show(EMPTY)
  expect(screen.getByTestId('status-headline').textContent).toBe('Nothing waits and nothing is forgotten')
})

it('test_needs_you_amber_only_on_waits_on_you', async () => {
  const { container } = await show()
  const needs = region('Needs you')
  const items = within(needs).getAllByRole('article')
  expect(items).toHaveLength(3)
  // Amber (the question-card border) on the two that wait on the owner, and nowhere else on the page.
  expect(items.map((i) => i.classList.contains('panel-you'))).toEqual([true, true, false])
  expect(container.querySelectorAll('.panel-you')).toHaveLength(2)
  expect(container.querySelectorAll('.sp-you')).toHaveLength(4) // the two amber dots and buttons
  const review = within(items[0]).getByRole('link', { name: 'Review' })
  expect(review.getAttribute('href')).toBe('https://github.com/acme/app/pull/226')
  expect(review.getAttribute('target')).toBe('_blank')
  expect(within(items[0]).getByText('Docs change: Merge PR app#226?')).toBeTruthy()
  expect(items[0].textContent).toContain('DEMO-175 · waiting 17 h')
  expect(within(items[1]).getByRole('link', { name: 'Answer' }).getAttribute('href')).toBe('#/task/DEMO-200')
})

it('test_nothing_running_row_has_red_mark_and_open', async () => {
  await show()
  const row = within(region('Needs you')).getAllByRole('article')[2]
  expect(row.querySelector('.sp-ring')).toBeTruthy()
  expect(row.querySelector('.sp-you')).toBeNull()
  expect(row.textContent).toContain('Export 20 paid orders. Marked in progress; nothing has moved since 22 Nov.')
  expect(row.textContent).toContain('DEMO-26 · Reports')
  expect(within(row).getByRole('link', { name: 'Open' }).getAttribute('href')).toBe('#/task/DEMO-26')
})

it('test_update_lines_link_their_task', async () => {
  await show()
  const up = region('Update')
  expect(within(up).getByText('Monday 14 Dec · what moved this week')).toBeTruthy()
  const lines = within(up).getAllByRole('listitem')
  expect(lines).toHaveLength(2)
  expect(lines[0].textContent).toContain("Sunday's Reel is ready and needs your OK by Sunday 19:00.")
  const key = within(lines[0]).getByRole('link', { name: 'DEMO-188' })
  expect(key.textContent).toBe('#188')
  expect(key.getAttribute('href')).toBe('#/task/DEMO-188')
  // A task without a runner line says so, plainly.
  expect(lines[1].textContent).toContain('Quiz update: PR #228 open')
  expect(lines[1].textContent).toContain('no agent update')
  expect(lines[0].textContent).not.toContain('no agent update')
  expect(within(up).getByText('4 more moved')).toBeTruthy()
})

it('test_forgotten_rows_show_label_and_expand_in_place', async () => {
  await show()
  const fg = region('Forgotten')
  const rows = within(fg).getAllByRole('button')
  expect(rows).toHaveLength(2)
  expect(rows[0].textContent).toContain('Bigger catalog')
  expect(rows[0].textContent).toContain('oldest 21 Nov')
  expect(within(rows[0]).getByText('2 forgotten').closest('.sp-label')).toBeTruthy()
  expect(rows[0].querySelector('.sp-ring')).toBeTruthy()
  expect(rows[1].textContent).toContain('No epic')
  expect(rows[0].getAttribute('aria-expanded')).toBe('false')
  expect(within(fg).queryByText('Varied picks')).toBeNull()
  await userEvent.click(rows[0])
  expect(rows[0].getAttribute('aria-expanded')).toBe('true')
  const task = within(fg).getByRole('link', { name: /Varied picks/ })
  expect(task.getAttribute('href')).toBe('#/task/DEMO-7/varied-picks')
  expect(task.textContent).toContain('last move 21 Nov')
  expect(within(fg).getByRole('link', { name: /More sizes/ })).toBeTruthy()
  expect(within(fg).queryByText('Loose end')).toBeNull()
})

it('test_rest_line_links', async () => {
  await show()
  const rest = screen.getByRole('navigation', { name: 'The rest' })
  const notStarted = within(rest).getByRole('button', { name: '1 not started' })
  expect(within(rest).getByRole('link', { name: '2 waiting for the release' }).getAttribute('href')).toBe('#/inbox?project=DEMO&tab=needs')
  expect(within(rest).getByRole('link', { name: '7 parked epics' }).getAttribute('href')).toBe('#/board?project=DEMO')
  expect(within(rest).getByRole('link', { name: 'Board' }).getAttribute('href')).toBe('#/board?project=DEMO')
  expect(screen.queryByRole('link', { name: /Fresh idea/ })).toBeNull()
  await userEvent.click(notStarted)
  expect(screen.getByRole('link', { name: /Fresh idea/ }).getAttribute('href')).toBe('#/task/DEMO-30/fresh-idea')
  cleanup()
  await show(EMPTY)
  const none = screen.getByRole('navigation', { name: 'The rest' })
  expect(within(none).getAllByRole('link').map((a) => a.textContent)).toEqual(['Board'])
  expect(within(none).queryByRole('button')).toBeNull()
})

it('test_empty_states', async () => {
  await show(EMPTY)
  expect(within(region('Needs you')).getByText('Nothing needs you')).toBeTruthy()
  expect(within(region('Update')).getByText('Nothing moved this week')).toBeTruthy()
  expect(within(region('Forgotten')).getByText('Nothing is forgotten')).toBeTruthy()
})

it('test_wide_two_columns_phone_one', async () => {
  mockWidth(1133)
  const { container } = await show()
  const cols = container.querySelector('.sp-cols')!
  expect(cols.classList.contains('wide')).toBe(true)
  const [left, right] = [...cols.children] as HTMLElement[]
  expect(within(left).getByRole('region', { name: 'Update' })).toBeTruthy()
  expect(within(right).getByRole('region', { name: 'Needs you' })).toBeTruthy()
  expect(within(right).getByRole('region', { name: 'Forgotten' })).toBeTruthy()
  cleanup()
  mockWidth(390)
  const phone = await show()
  const one = phone.container.querySelector('.sp-cols')!
  expect(one.classList.contains('wide')).toBe(false)
  const order = [...one.querySelectorAll('section[aria-label]')].map((s) => s.getAttribute('aria-label'))
  expect(order).toEqual(['Needs you', 'Update', 'Forgotten'])
})

it('test_unknown_project_says_so', async () => {
  stubApi({ '/api/projects': PROJECTS, '/api/projects/DEMO/status': new Response('{"detail":"nope"}', { status: 404 }) })
  render(<ProjectStatus />)
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('Could not load'))
})

// loopboard#134: what only waits has its own list, until when first; over five it folds.
it('test_waiting_tasks_say_until_when_and_for_what', async () => {
  const w = (n: number, extra = {}) => ({ key: `DEMO-${n}`, summary: `Wait ${n}`, epic: null,
    wait: { what: 'Live; counted on Tuesday', until: NOW + D, event: null, state: 'booked', agent: 'bot', ...extra } })
  await show({ ...STATUS, headline: { ...STATUS.headline, waiting: 6 },
    waiting: [w(301, { until: NOW - 5 * H, state: 'overdue' }), w(302), w(303), w(304), w(305), w(306)] })
  expect(screen.getByTestId('status-headline').textContent).toBe('6 moving, 6 waiting, 1 waits on you, 16 forgotten · 8 in Bigger catalog')
  const list = region('Waiting')
  const rows = () => within(list).getAllByRole('listitem')
  expect(rows()).toHaveLength(5)
  expect(rows()[0].querySelector('.sp-when')!.className).toContain('sp-red')
  expect(rows()[1].textContent).toBe('Wait 302next check tomorrow 10:00, then Bot picks it upDEMO-302 · Live; counted on Tuesday')
  await userEvent.click(within(list).getByRole('button', { name: 'Show all 6' }))
  expect(rows()).toHaveLength(6)
})

it('test_no_waiting_list_without_waiting_tasks', async () => {
  await show()
  expect(screen.queryByRole('region', { name: 'Waiting' })).toBeNull()
})
