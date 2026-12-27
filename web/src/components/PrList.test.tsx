import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it } from 'vitest'
import PrList from './PrList'
import { asServed } from '../test/asServed'
import type { TaskLink } from '../types'

afterEach(cleanup)

const pr = (n: number, extra: Partial<TaskLink> = {}): TaskLink => asServed({
  id: n, ref: `github:acme/app#${n}`, source: 'github', external_id: `acme/app#${n}`, title: `PR ${n} title`,
  url: `https://github.com/acme/app/pull/${n}`, status_category: 'review', category: 'review', owner: null, waiting_on: null,
  last_activity_at: n, merged_at: null, live_at: null, stalled: false, next_step: null, ...extra,
} as TaskLink)

const live = (n: number) => pr(n, { merged_at: 1, live_at: 2, category: 'done' })

it('test_pr_list_folds_live_prs_and_expands', async () => {
  const links = [pr(453, { waiting_on: 'human:owner' }), pr(454, { waiting_on: 'source:CI' }), live(440), live(441), live(442),
    pr(430, { category: 'canceled' }), { ...pr(9), source: 'kanban', kind: 'work' as const }]
  render(<PrList links={links} />)
  const panel = screen.getByRole('region', { name: 'Pull requests' })
  expect(panel.querySelector('.panel-aside')!.textContent).toBe('3 of 5 PRs live')
  const rows = () => [...panel.querySelectorAll('.pr-row')].map((r) => r.querySelector('.pr-num')!.textContent)
  expect(rows()).toEqual(['#453', '#454'])
  const first = panel.querySelector('.pr-row')!
  expect(within(first as HTMLElement).getByRole('link').getAttribute('href')).toBe('https://github.com/acme/app/pull/453')
  expect(first.querySelector('.prtag')!.textContent).toBe('Your review')
  expect(first.querySelector('.prtag')!.className).toContain('tone-you')
  // The closed PR and the card are not listed.
  expect(panel.textContent).not.toContain('PR 430 title')
  expect(panel.textContent).not.toContain('PR 9 title')
  await userEvent.click(within(panel).getByRole('button', { name: '3 live PRs · show' }))
  expect(rows()).toEqual(['#453', '#454', '#442', '#441', '#440'])
  await userEvent.click(within(panel).getByRole('button', { name: 'Hide live PRs' }))
  expect(rows()).toEqual(['#453', '#454'])
})

it('test_pr_list_absent_without_prs', () => {
  const { container } = render(<PrList links={[{ ...pr(1), source: 'orca', kind: 'work' }, pr(2, { category: 'canceled' })]} />)
  expect(container.innerHTML).toBe('')
})

it('test_review_actions_sit_on_their_pr_row', () => {
  render(<PrList links={[pr(5, { waiting_on: 'human:owner' }), pr(6, { waiting_on: 'agent:bot' })]}
    review={{ pr: 'github:acme/app#5', actions: <button type="button">Merge</button> }} />)
  const rows = document.querySelectorAll('.pr-row')
  expect(within(rows[0] as HTMLElement).getByRole('button', { name: 'Merge' })).toBeTruthy()
  expect(within(rows[1] as HTMLElement).queryByRole('button')).toBeNull()
})

it('test_review_actions_without_a_matching_row_stay_in_the_panel', () => {
  render(<PrList links={[pr(6, { waiting_on: 'agent:bot' })]}
    review={{ pr: 'github:other/repo#1', actions: <button type="button">Merge</button> }} />)
  const panel = screen.getByRole('region', { name: 'Pull requests' })
  expect(within(panel).getByRole('button', { name: 'Merge' })).toBeTruthy()
})
