import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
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
    row('epic', 'DEMO-E3', ['No design or plan link']),
    row('pr', 'acme/app#51', ['No [KEY-n] or closes link'], { url: 'https://github.com/acme/app/pull/51' }),
  ],
}

it('test_format_rows_grouped_by_kind', async () => {
  stubApi({ '/api/format': BODY })
  render(<Format embedded />)
  const groups = await screen.findAllByRole('region')
  expect(groups.map((g) => g.getAttribute('aria-label'))).toEqual(['Tasks', 'Epics', 'Pull requests'])
  expect(within(groups[0]).getByRole('link', { name: /DEMO-9/ }).getAttribute('href')).toBe('#/task/DEMO-9/title-demo-9')
  expect(within(groups[0]).getByText(/Likely duplicate of DEMO-2/)).toBeTruthy()
  expect(within(groups[1]).getByRole('link', { name: /DEMO-E3/ }).getAttribute('href')).toBe('#/epic/DEMO-E3/title-demo-e3')
  expect(within(groups[2]).getByRole('link', { name: /acme\/app#51/ }).getAttribute('href')).toBe(
    'https://github.com/acme/app/pull/51')
  expect(groups[0].textContent).toContain('filed 2d ago')
})

it('test_format_empty_state_and_project_filter', async () => {
  window.location.hash = '#/gaps?tab=format&project=DEMO'
  const f = stubApi({ '/api/format': { counts: { task: 0, epic: 0, pr: 0 }, rows: [] } })
  render(<Format embedded />)
  expect(await screen.findByText('Everything open is filed in the format.')).toBeTruthy()
  expect(urls(f)[0]).toBe('/api/format?project=DEMO')
})

it('test_style_owner_and_type_show_on_request', async () => {
  const noted = row('task', 'DEMO-9', ['No epic'], { notes: ['goal_plain'], note_labels: ['Goal is not one short sentence'] })
  const only = row('task', 'DEMO-10', [], { notes: ['owner'], note_labels: ['No owner'] })
  const f = stubApi({ '/api/format': (u: string) => ({ counts: { task: 1, epic: 0, pr: 0 }, rows: u.includes('notes=true') ? [noted, only] : [noted] }) })
  render(<Format embedded />)
  await screen.findByRole('link', { name: /DEMO-9/ })
  expect(screen.queryByText('Goal is not one short sentence')).toBeNull()
  await userEvent.click(screen.getByRole('button', { name: 'Also style, owner and unsure type' }))
  expect(await screen.findByText('No owner')).toBeTruthy()
  expect(screen.getByText('Goal is not one short sentence')).toBeTruthy()
  expect(urls(f)).toEqual(['/api/format', '/api/format?notes=true'])
})
