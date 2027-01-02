import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import App from '../App'
import { ago, dayWord, forAgent, low, problems, redWord, whenText } from '../switches'
import { board, mockWidth, PROJECTS, stubApi } from '../test/api'
import type { NotLiveProject, Switches, SwitchRow } from '../types'

const at = (s: string) => Date.parse(s) / 1000
const NOW = at('2027-01-05T10:00:00+07:00')
const GROUPS = ['stopped', 'off', 'testing', 'starts', 'cleanup'] as const

const sw = (key: string, extra: Partial<SwitchRow> = {}): SwitchRow => ({
  id: `o/shop:${key}`, key, repo: 'o/shop', group: 'off', name: `Name ${key}`, what: `What ${key}.`, on: false, kind: 'feature', since: { at: NOW - 86400 }, next: null, due: null,
  due_is: null, test: null, ended: null, task: null, late: false, forgotten: false, task_closed: false, yours: false, ...extra,
})
const switches = (rows: SwitchRow[], extra: Partial<Switches> = {}): Switches => {
  const n = (f: (r: SwitchRow) => boolean) => Object.fromEntries(GROUPS.map((g) => [g, rows.filter((r) => r.group === g && f(r)).length])) as Record<(typeof GROUPS)[number], number>
  return {
    ...n(() => true), red: n((r) => r.late || r.forgotten || r.task_closed), forgotten: rows.filter((r) => r.forgotten).length, careful: rows.filter((r) => r.careful).length, on: 19, others_on: 2,
    result: null, starts_at: null, stopped_since: null, yours: null, overdue: [], rows,
    lists: [{ repo: 'o/shop', state: 'read', read_at: NOW, reported_at: NOW, problem: null, silent: false }], ...extra,
  }
}
const project = (key: string, name: string, s: Switches | null | undefined, extra: Partial<NotLiveProject> = {}): NotLiveProject => ({
  key, name, waiting: 1, in_release: 0, open: 0, apart: 0, elsewhere: 0, since: NOW - 86400, open_since: null, ...(s === undefined ? {} : { switches: s }),
  repos: [{ repo: 'o/shop', releases: [], open: [], apart: [], merged: [{ ref: 'github:o/shop#7', number: '#7', title: 'Remove it', url: 'https://example.test/7', state: 'merged', at: NOW - 86400, base: 'development', task: null }] }], ...extra,
})

const LATER = { at: at('2027-01-10T14:00:00+07:00') }
const ROWS = [
  sw('SOON', { due: LATER, next: LATER, due_is: 'next', waits_for: 'The price of the paper', next_is: 'You get the question about going live', yours: true }),
  sw('LOST', { forgotten: true }),
  sw('HELD', { on_hold: true, waits_for: 'your choice of last week' }),
  sw('TEST', { group: 'testing', on: true, kind: 'test', due: { at: at('2027-01-05T17:00:00+07:00') }, due_is: 'result', test: { share: 50, of: 'new visitors', start: { at: at('2026-12-31T00:00:00+07:00') }, result: null } }),
  sw('OLD', { group: 'cleanup', cleanup: 'Everyone gets the short one.', careful: 'Switching it off brings the old form back', pull: 7, on: true }),
  sw('OLD2', { group: 'cleanup', cleanup: 'Not used.', next: LATER, next_is: 'The agent checks it' }),
]
const FULL = switches(ROWS, { yours: { id: 'o/shop:SOON', name: 'Name SOON', at: LATER, next_is: 'You get the question about going live' } })

function open(hash: string, projects: NotLiveProject[]) {
  mockWidth(1133)
  window.location.hash = hash
  stubApi({ '/api/projects': PROJECTS, '/api/board': board(), '/api/not-live': { projects, waiting: 1, tracked: true } })
  render(<App />)
}
const part = (name: string) => screen.findByRole('region', { name })
const sheet = () => document.querySelector('.sw-over')!.classList.contains('sw-open')

beforeEach(() => { localStorage.clear(); vi.spyOn(Date, 'now').mockReturnValue(NOW * 1000) })
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); window.location.hash = '' })

test('a project in its groups: what comes next, the counts, and the setting nowhere on the page', async () => {
  open('#/not-live?project=DEMO', [project('DEMO', 'Demo', FULL)])
  const off = await part('Switched off')
  expect(screen.getByText('Next for you: Sun 10 Jan, 14:00.').parentElement!.textContent).toBe('Next for you: Sun 10 Jan, 14:00. Name SOON: you get the question about going live')
  expect(within(off).getAllByRole('button').map((b) => b.textContent)).toEqual([
    'Sun 10 Jan14:00Name SOONWaits for: the price of the paperYou get the question about going live', 'No dateName LOSTForgottenWhat LOST.', 'On holdName HELDYour choice of last week'])
  expect((await part('Tests running')).textContent).toContain('Today17:00resultName TEST50% of new visitors, since 31 DecWhat TEST.')
  expect([...document.querySelectorAll('.sw-tile')].map((t) => t.textContent)).toEqual([
    '3switched off1 forgotten', '1test running', '1pull request1 to release, 0 open', '2left over1 with a warning'])
  expect(screen.getByText(/19 other switches are on for everybody\. Settings read today, 10:00/)).toBeTruthy()
  expect(screen.getByRole('region', { name: 'Merged, waiting for a release' })).toBeTruthy()
  for (const r of ROWS) expect(document.querySelector('main')!.textContent!.replaceAll(r.name, '').replaceAll(r.what, '')).not.toContain(r.key)
})

test('the clean-up list is folded with its warning in sight, and copies the settings', async () => {
  const wrote = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: wrote } })
  open('#/not-live?project=DEMO', [project('DEMO', 'Demo', FULL)])
  const left = await part('Left over')
  const fold = within(left).getByRole('button', { name: /2 switches to clean up/ })
  expect(fold.getAttribute('aria-expanded')).toBe('false')
  expect(fold.textContent).toContain('Careful with “Name OLD”: switching it off brings the old form back')
  fireEvent.click(fold)
  expect(within(left).getByText('Not used.')).toBeTruthy()
  fireEvent.click(within(left).getByRole('button', { name: 'Copy the list for an agent' }))
  await within(left).findByText('Copied')
  expect(wrote.mock.calls[0][0]).toBe('- OLD (o/shop, now on): Name OLD. What OLD. Decided: Everyone gets the short one. CAREFUL: Switching it off brings the old form back. Pull request #7.\n'
    + '- OLD2 (o/shop, now off): Name OLD2. What OLD2. Decided: Not used. Wait: The agent checks it. 10 Jan, 14:00.')
})

test('each count jumps to its part, the pull requests included', async () => {
  open('#/not-live?project=DEMO', [project('DEMO', 'Demo', FULL)])
  await part('Switched off')
  const went: (string | undefined)[] = []
  Element.prototype.scrollIntoView = function () { went.push((this as HTMLElement).dataset.part) }
  for (const t of document.querySelectorAll('.sw-tile')) fireEvent.click(t)
  fireEvent.click(screen.getByText('1 forgotten'))
  expect(went).toEqual(['off', 'testing', 'pulls', 'cleanup', 'off'])
  expect(document.activeElement).toBe(await part('Switched off'))
})

test('details open at once, name the setting, and close with Back, Escape and the button', async () => {
  open('#/not-live?project=DEMO', [project('DEMO', 'Demo', FULL)])
  const off = await part('Switched off')
  const row = within(off).getByRole('button', { name: /Name SOON/ })
  row.focus()
  fireEvent.click(row)
  expect(sheet()).toBe(true)
  const d = screen.getByRole('dialog', { name: 'Name SOON' })
  expect(d.querySelector('code')!.textContent).toBe('SOON')
  expect(d.textContent).toContain('Off in the live settings.')
  expect(window.location.hash).toContain('&switch=o%2Fshop%3ASOON')
  act(() => window.history.back())
  await waitFor(() => expect(sheet()).toBe(false))
  expect(document.activeElement).toBe(row)
  fireEvent.click(row)
  fireEvent.keyDown(document, { key: 'Escape' })
  expect(sheet()).toBe(false)
  await waitFor(() => expect(window.location.hash).toBe('#/not-live?project=DEMO'))
})

test('a second tap while the first is still closing is not lost', async () => {
  open('#/not-live?project=DEMO', [project('DEMO', 'Demo', FULL)])
  const off = await part('Switched off')
  const [a, b] = ['SOON', 'LOST'].map((k) => within(off).getByRole('button', { name: new RegExp(`Name ${k}`) }))
  for (let i = 0; i < 3; i++) {
    fireEvent.click(a)
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
  }
  fireEvent.click(b)
  await waitFor(() => expect(window.location.hash).toContain('LOST'))
  await new Promise((r) => setTimeout(r, 50))
  expect(sheet()).toBe(true)
  expect(screen.getByRole('dialog', { name: 'Name LOST' })).toBeTruthy()
})

test('a link opens its switch, and closing stays on the page', async () => {
  open('#/not-live?project=DEMO&switch=o%2Fshop%3AOLD', [project('DEMO', 'Demo', FULL)])
  const d = await screen.findByRole('dialog', { name: 'Name OLD' })
  expect(within(d).getByRole('link', { name: '#7' }).getAttribute('href')).toBe('https://example.test/7')
  expect(d.textContent).toContain('Merged, waits for a release')
  fireEvent.click(within(d).getByRole('button', { name: 'Close' }))
  await waitFor(() => expect(window.location.hash).toBe('#/not-live?project=DEMO'))
  expect(sheet()).toBe(false)
})

test('a list that could not be read keeps its rows and says so first', async () => {
  const lists = [{ repo: 'o/shop', state: 'failed' as const, read_at: NOW - 3600, reported_at: NOW, problem: 'The list has a writing error at line 4', silent: false }]
  open('#/not-live?project=DEMO', [project('DEMO', 'Demo', { ...FULL, lists })])
  expect((await screen.findByRole('alert')).textContent).toBe(
    'The switches could not be read today, 10:00. The list has a writing error at line 4. Below is the last good list, from today, 09:00. Anything may have changed since.')
  expect(within(await part('Switched off')).getAllByRole('button')).toHaveLength(3)
  expect(screen.getByText(/In that list, next for you: Sun 10 Jan, 14:00/)).toBeTruthy()
  expect(document.body.textContent).not.toContain('Settings read')
  cleanup()
  open('#/not-live', [project('DEMO', 'Demo', { ...FULL, lists }), project('SAMPLE', 'Sample', null)])
  const row = await screen.findByRole('link', { name: /Demo/ })
  expect(row.textContent).toContain('Switches could not be readlast list today, 09:00')
  expect(row.textContent).not.toContain('switched off')
})

test('one that was never read shows no counts', async () => {
  const lists = [{ repo: 'o/shop', state: 'failed' as const, read_at: null, reported_at: NOW, problem: 'GitHub did not answer', silent: false }]
  open('#/not-live?project=DEMO', [project('DEMO', 'Demo', switches([], { lists }))])
  expect((await screen.findByRole('alert')).textContent).toContain('No list was read before, so what is off is not known.')
  expect(document.querySelector('.sw-tile')).toBeNull()
  expect(screen.getByRole('region', { name: 'Merged, waiting for a release' })).toBeTruthy()
})

test('all projects: those with a list first, and the others say that they have none', async () => {
  const late = { id: 'o/shop:A', name: 'Gift wrap', at: { at: NOW - 7200 }, next_is: 'You get the question' }
  open('#/not-live', [project('SAMPLE', 'Sample', null), project('DEMO', 'Demo', { ...FULL, overdue: [late] }), project('QUIET', 'Quiet', null, { waiting: 0, since: null })])
  const list = (await screen.findByText('No list of switches yet.')).closest('ul')!
  const rows = within(list).getAllByRole('listitem').map((li) => li.textContent)
  expect(rows[0]).toContain('Demo2 left over3 switched off1 forgotten1 test running')
  expect(rows[2]).toContain('Sample') // after the band
  expect(rows[3]).toBe('No pull requests waiting or open: Quiet')
  expect(screen.getByText('Overdue since today, 08:00.').parentElement!.textContent).toContain('Demo, Gift wrap: no question came yet')
  expect(screen.getByRole('link', { name: 'Name SOON' }).getAttribute('href')).toBe('#/not-live?project=DEMO&switch=o%2Fshop%3ASOON')
})

test('a project without a list says so above its pull requests', async () => {
  open('#/not-live?project=DEMO', [project('DEMO', 'Demo', null)])
  expect(await screen.findByText('No list of switches yet.')).toBeTruthy()
  expect(screen.getByRole('region', { name: 'Merged, waiting for a release' })).toBeTruthy()
})

test('while no repo sends a list, nothing about switches shows', async () => {
  open('#/not-live?project=DEMO', [project('DEMO', 'Demo', undefined)])
  await part('Merged, waiting for a release')
  expect(document.body.innerHTML).not.toMatch(/switch|class="sw-/i)
})

test('the words', () => {
  const late = sw('A', { late: true, due: { at: NOW - 26 * 3600 }, yours: true, next_is: 'You get the question' })
  expect(problems(late, NOW)).toEqual(['You should have had a question 26 hours ago'])
  expect(problems({ ...late, yours: false, due: { at: at('2027-01-04T00:00:00+07:00'), day: true } }, NOW)).toEqual(['The date passed yesterday'])
  expect(problems(sw('A', { task_closed: true }), NOW)).toEqual(['Its task is closed, but this is still off'])
  expect(problems(sw('A', { task_closed: true, group: 'stopped' }), NOW)).toEqual(['Its task is closed, but this is still stopped'])
  expect([dayWord({ at: NOW + 14 * 3600 - 1 }, NOW), dayWord({ at: NOW + 14 * 3600 }, NOW), whenText({ at: NOW + 400 * 86400, day: true }, NOW)]).toEqual(['Today', 'Tomorrow', 'Wed 9 Feb 2028'])
  expect([ago({ at: NOW - 60 }, NOW), low('API first'), low('A result')]).toEqual(['less than an hour ago', 'API first', 'a result'])
  expect(redWord(switches([sw('A', { forgotten: true }), late]), 'off')).toBe('2 need a look')
  expect(forAgent(sw('A', { task: { key: 'DEMO-1', title: null, status: null, project_key: null } }))).toBe('A (o/shop, now off): Name A. What A. Task DEMO-1.')
})
