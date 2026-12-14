import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import css from '../index.css?raw'
import { activityText, fmtWib } from '../format'
import { clearToken } from '../token'
import { stubApi, taskView, urls } from '../test/api'
import TaskDetail from './TaskDetail'

beforeEach(() => clearToken())
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const ev = (id: number, at: number, kind: string, payload: Record<string, unknown> = {}) =>
  ({ type: 'event', id, at, actor: 'owner', via: 'api', kind, payload })

// Every property and the description and criteria sit in the Details sheet behind the `…` (Details) button.
const openDetails = async () => {
  await userEvent.click(await screen.findByRole('button', { name: 'Details' }))
  return screen.findByRole('dialog', { name: 'Details' })
}

function detail(extra: Record<string, unknown> = {}) {
  return {
    ...taskView(41, 'todo', { summary: 'Pin the runtime', description: 'Pin it in one place.', reason: 'Moved by hand', links_summary: {} }),
    merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1, links: [], events: [],
    activity: [ev(1, 1, 'task.created')], activity_total: 1, ...extra,
  }
}

it('test_goal_labels_and_criteria_render', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail({ goal: 'Ship it', labels: ['ops', 'infra'], acceptance_criteria: ['Tests pass', 'Docs updated'] }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  // The goal is the brief's What.
  expect(within(await screen.findByRole('region', { name: 'Brief' })).getByText('Ship it')).toBeTruthy()
  const sheet = await openDetails()
  expect(sheet.querySelectorAll('.td-props .lbl-soft')).toHaveLength(2)
  expect([...sheet.querySelectorAll('.td-crit li')].map((l) => l.textContent)).toEqual(['Tests pass', 'Docs updated'])
})

it('test_empty_states', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail({ goal: null, description: 'Created from a Kanban card.', acceptance_criteria: [], decisions: [] }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  // No goal and only the auto stub: the brief says so instead of showing the stub.
  expect(within(await screen.findByRole('region', { name: 'Brief' })).getByText('No goal yet')).toBeTruthy()
  expect(screen.getByText('No decisions')).toBeTruthy()
  const sheet = await openDetails()
  expect(within(sheet).getByText('No acceptance criteria yet — Hermes fills these when it files the work.')).toBeTruthy()
})

it('test_created_from_description_is_muted', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail({ description: 'Created from a Kanban card.' }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  const sheet = await openDetails()
  expect(within(sheet).getByText('Created from a Kanban card.').className).toContain('td-muted')
})

it('test_priority_icon_only_high_or_low_but_panel_shows_medium', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail({ priority: 'medium' }) })
  const { container } = render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByText('Pin the runtime')
  expect(container.querySelector('.td-head .picon')).toBeNull()
  const sheet = await openDetails()
  expect(sheet.querySelector('.td-props')!.textContent).toContain('Medium')
  expect(sheet.querySelector('.picon')).toBeNull()
  cleanup()
  stubApi({ '/api/tasks/DEMO-41': detail({ priority: 'high' }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await openDetails()
  expect((await screen.findByRole('img', { name: 'high priority' })).className).toContain('high')
})

it('test_epic_chip_shows_the_epic_title', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail(), '/api/epics/DEMO-E1': { epic: { key: 'DEMO-E1', title: 'First epic' } } })
  const { container } = render(<TaskDetail taskKey="DEMO-41" />)
  // The breadcrumb names the epic by its short key and title; the Details sheet keeps the chip.
  await waitFor(() => expect(container.querySelector('.td-head .etitle')!.textContent).toBe('First epic'))
  expect(container.querySelector('.td-head .ekey')!.textContent).toBe('E1')
  const sheet = await openDetails()
  expect(sheet.querySelector('.echip .etitle')!.textContent).toBe('First epic')
})

it('test_activity_pages_with_offset', async () => {
  const rows = Array.from({ length: 10 }, (_, i) => ev(i + 1, 100 - i, 'task.updated'))
  const f = stubApi({ '/api/tasks/DEMO-41': detail({ activity: rows, activity_total: 14 }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  // Oldest first: the next older page loads above the shown rows.
  await userEvent.click(await screen.findByRole('button', { name: '4 earlier updates' }))
  await waitFor(() => expect(urls(f).some((u) => u.includes('activity_offset=10') && u.includes('activity_limit=10'))).toBe(true))
})

it('test_activity_wording_and_wib_time', () => {
  expect(activityText('task.status_changed', { to: 'review' })).toBe('Moved to Review')
  // A move made by its decision says why (ask tasks follow their decision).
  expect(activityText('task.status_changed', { to: 'done', reason: 'Decision D-12 answered' }))
    .toBe('Moved to Done: Decision D-12 answered')
  expect(activityText('task.created')).toBe('Task created')
  expect(fmtWib(0)).toBe('1 Jan 1970, 07:00 WIB')
})

it('test_stylesheet_shares_card_rules_and_phone_stacks_panel', async () => {
  expect(css).toMatch(/\.task-detail \.echip/)
  expect(css).toMatch(/\.task-detail \.lbl-soft/)
  expect(css).toMatch(/\.task-detail \.pbadge/)
  expect(css).not.toMatch(/\.task-detail \.(echip|lbl-soft|pbadge|ticon|picon)[^}]*var\(--you\)/)
  const own = (await import('./taskDetail.css?raw')).default
  expect(own).toMatch(/@media \(max-width: 640px\)/)
  expect(own).toMatch(/\.td-side \{[^}]*position: static/)
  expect(own).toMatch(/296px/)
})
