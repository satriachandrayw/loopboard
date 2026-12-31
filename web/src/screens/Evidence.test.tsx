import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import Evidence from './Evidence'
import { stubApi, urls } from '../test/api'
import { nowSeconds } from '../format'

afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

const row = (key: string, stage: string, missing: string[], labels: string[], extra: Record<string, unknown> = {}) => ({
  key, summary: `Summary ${key}`, project_key: 'DEMO', epic_key: null, stage, owner: 'agent:builder',
  waiting_on: 'agent:builder', missing, labels, since: nowSeconds() - 3 * 86400, ...extra,
})

const BODY = {
  counts: { backlog: 1, ready: 0, in_progress: 1, review: 1 },
  rows: [
    row('DEMO-1', 'backlog', ['tracker'], ['No tracker issue linked']),
    row('DEMO-3', 'in_progress', ['agent'], ['No agent linked to the running work']),
    row('DEMO-4', 'review', ['design_or_plan', 'pr'], ['No design or plan note linked', 'No pull request linked']),
  ],
}

it('test_evidence_rows_grouped_by_stage', async () => {
  stubApi({ '/api/evidence': BODY })
  render(<Evidence embedded />)
  const groups = await screen.findAllByRole('region')
  expect(groups.map((g) => g.getAttribute('aria-label'))).toEqual(['Backlog', 'In progress', 'Review'])
  const review = within(groups[2])
  expect(review.getByRole('link', { name: /DEMO-4/ }).getAttribute('href')).toBe('#/task/DEMO-4/summary-demo-4')
  expect(review.getByText('No design or plan note linked')).toBeTruthy()
  expect(review.getByText('No pull request linked')).toBeTruthy()
  expect(within(groups[0]).getByText('No tracker issue linked')).toBeTruthy()
  expect(groups[2].textContent).toContain('3d')
})

it('test_evidence_fixer_filter_refetches', async () => {
  const f = stubApi({ '/api/evidence': BODY })
  render(<Evidence embedded />)
  await screen.findAllByRole('region')
  const filter = screen.getByRole('group', { name: 'Who fixes it' })
  expect(within(filter).getAllByRole('button').map((b) => b.textContent)).toEqual(['All', "Agents' tasks", 'Your own tasks'])
  expect(within(filter).getByRole('button', { name: 'All' }).getAttribute('aria-pressed')).toBe('true')
  await userEvent.click(within(filter).getByRole('button', { name: 'Your own tasks' }))
  await vi.waitFor(() => expect(urls(f).some((u) => u.includes('fixer=human'))).toBe(true))
  await userEvent.click(within(filter).getByRole('button', { name: "Agents' tasks" }))
  await vi.waitFor(() => expect(urls(f).some((u) => u.includes('fixer=agent'))).toBe(true))
  expect(urls(f)[0]).toBe('/api/evidence')
})

it('test_evidence_empty_state', async () => {
  stubApi({ '/api/evidence': { counts: { backlog: 0, ready: 0, in_progress: 0, review: 0 }, rows: [] } })
  render(<Evidence embedded />)
  expect(await screen.findByText('Every open task has its evidence.')).toBeTruthy()
  expect(screen.queryAllByRole('region')).toHaveLength(0)
})

it('test_evidence_follows_the_project_filter', async () => {
  window.location.hash = '#/gaps?tab=evidence&project=DEMO'
  const f = stubApi({ '/api/evidence': BODY })
  render(<Evidence embedded />)
  await screen.findAllByRole('region')
  expect(urls(f)[0]).toBe('/api/evidence?project=DEMO')
})

it('test_evidence_row_says_how_long_in_its_stage', async () => {
  stubApi({ '/api/evidence': {
    counts: { backlog: 1, ready: 1, in_progress: 1, review: 1 },
    rows: [
      row('DEMO-1', 'backlog', ['tracker'], ['No tracker issue linked']),
      row('DEMO-2', 'ready', ['design_or_plan'], ['No design or plan note linked']),
      row('DEMO-3', 'in_progress', ['agent'], ['No agent linked to the running work']),
      row('DEMO-4', 'review', ['pr'], ['No pull request linked']),
    ],
  } })
  render(<Evidence embedded />)
  const groups = await screen.findAllByRole('region')
  const meta = groups.map((g) => g.querySelector('.meta')!.firstChild!.textContent)
  expect(meta).toEqual(['builder · 3d in backlog', 'builder · 3d ready', 'builder · 3d in progress',
    'builder · 3d in review'])
  expect(groups.map((g) => g.textContent).join(' ')).not.toContain('in in progress')
})
