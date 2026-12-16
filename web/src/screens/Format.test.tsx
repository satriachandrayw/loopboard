import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import Format from './Format'
import { stubApi, urls } from '../test/api'
import { nowSeconds } from '../format'

afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

const row = (kind: string, ref: string, labels: string[], extra: Record<string, unknown> = {}) => ({
  kind, ref, title: `Title ${ref}`, project_key: 'DEMO', epic_key: null, task_key: null, owner: 'agent:coder', url: null,
  missing: labels.map((_, i) => `m${i}`), labels, created_at: nowSeconds() - 2 * 86400, ...extra,
})

const BODY = {
  counts: { task: 1, epic: 1, pr: 1 },
  rows: [
    row('task', 'DEMO-9', ['No epic', 'Likely duplicate of DEMO-2: link recurring upkeep to its standing task']),
    row('epic', 'DEMO-E3', ['No design link', 'No plan link']),
    row('pr', 'acme/app#51', ['No [KEY-n] or closes link'], { url: 'https://github.com/acme/app/pull/51' }),
  ],
}

it('test_format_rows_grouped_by_kind', async () => {
  stubApi({ '/api/format': BODY })
  render(<Format embedded />)
  const groups = await screen.findAllByRole('region')
  expect(groups.map((g) => g.getAttribute('aria-label'))).toEqual(['Tasks', 'Epics', 'Pull requests'])
  expect(within(groups[0]).getByRole('link', { name: /DEMO-9/ }).getAttribute('href')).toBe('#/task/DEMO-9')
  expect(within(groups[0]).getByText(/Likely duplicate of DEMO-2/)).toBeTruthy()
  expect(within(groups[1]).getByRole('link', { name: /DEMO-E3/ }).getAttribute('href')).toBe('#/epic/DEMO-E3')
  expect(within(groups[2]).getByRole('link', { name: /acme\/app#51/ }).getAttribute('href')).toBe(
    'https://github.com/acme/app/pull/51')
  expect(groups[0].textContent).toContain('filed 2d ago')
})

it('test_format_empty_state_and_project_filter', async () => {
  window.location.hash = '#/inbox?tab=format&project=DEMO'
  const f = stubApi({ '/api/format': { counts: { task: 0, epic: 0, pr: 0 }, rows: [] } })
  render(<Format embedded />)
  expect(await screen.findByText('Everything open is filed in the format.')).toBeTruthy()
  expect(urls(f)[0]).toBe('/api/format?project=DEMO')
})

it('test_format_intro_names_the_writing_standard', async () => {
  stubApi({ '/api/format': { counts: { task: 0, epic: 0, pr: 0 }, rows: [] } })
  render(<Format embedded />)
  await screen.findByText('Everything open is filed in the format.')
  const intro = document.querySelector('.top .s')?.textContent ?? ''
  expect(intro).toContain('a task needs an epic, a goal, a summary')
  expect(intro).toContain('a one-sentence goal, a description of 2-5 short sentences, a done-when of 1-5 short outcomes and one check at the end')
  expect(intro.toLowerCase()).not.toContain('acceptance criteria')
})
