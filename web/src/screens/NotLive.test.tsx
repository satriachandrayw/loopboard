import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import App from '../App'
import { byStage, days, restText, tag, waitsText } from '../notLive'
import { board, mockWidth, needsRow, projectStatus, PROJECTS, stubApi, urls } from '../test/api'
import type { NotLiveProject, NotLivePull } from '../types'

const DAY = 86400
const now = Math.floor(Date.now() / 1000)

const pull = (n: number, extra: Partial<NotLivePull> = {}): NotLivePull => ({
  ref: `github:o/shop#${n}`, number: `#${n}`, title: `Change ${n}`, url: `https://example.test/${n}`, state: 'merged', at: now - n * DAY - 60,
  base: 'development', task: { key: `DEMO-${n}`, title: `Task ${n}`, project_key: 'DEMO' }, ...extra,
})
const project = (key: string, name: string, extra: Partial<NotLiveProject> = {}): NotLiveProject => ({
  key, name, waiting: 0, in_release: 0, open: 0, apart: 0, elsewhere: 0, since: null, open_since: null, ...extra,
})
const demo = project('DEMO', 'Demo', {
  waiting: 3, in_release: 1, open: 3, apart: 1, elsewhere: 1, since: now - 24 * DAY - 60, open_since: now - 9 * DAY - 60,
  repos: [{
    repo: 'o/shop',
    releases: [{ ...pull(9, { title: 'Release 1.4', state: 'ready' }), merged: [pull(5)] }],
    merged: [pull(24), pull(2, { task: { key: 'SAMPLE-7', title: 'Else', project_key: 'SAMPLE' } })],
    open: [pull(8, { state: 'draft' }), pull(3, { state: 'needs_work', need: 'conflict', task: null }), pull(1, { state: 'ready' })],
    apart: [pull(4, { why: 'back_merge' }), pull(6, { why: 'elsewhere', base: 'feature/x' })],
  }],
})
const answer = (projects: NotLiveProject[], tracked = true) => ({ projects, waiting: projects.reduce((a, p) => a + p.waiting, 0), tracked })

function open(hash: string, routes: Record<string, unknown> = {}, width = 1133) {
  mockWidth(width)
  window.location.hash = hash
  const f = stubApi({ '/api/projects': PROJECTS, '/api/board': board(), '/api/not-live': (u: string) => (u.includes('project=') ? answer([demo])
    : answer([demo, project('SAMPLE', 'Sample')])), ...routes })
  render(<App />)
  return f
}
const texts = (region: HTMLElement) => within(region).getAllByRole('listitem').map((li) => li.querySelector('.nl-title')!.textContent)

beforeEach(() => localStorage.clear())
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

test('all projects: how many wait and since when, then what has nothing', async () => {
  const f = open('#/not-live')
  const row = await screen.findByRole('link', { name: /Demo.*3 waiting.*oldest 24 days.*3 open.*oldest 9 days/ })
  expect(row.getAttribute('href')).toBe('#/not-live?project=DEMO')
  expect(row.textContent).toContain('1 of the waiting in an open release · 1 merged, but not on development · 1 more: tests, docs or merged back')
  expect(screen.getByTestId('not-live-headline').textContent).toContain('3 merged pull requests wait for a release, 1 of them in an open one')
  expect(screen.getByText(/nothing is open: Sample/)).toBeTruthy()
  expect(urls(f)).toContain('/api/not-live?rows=false')
})

test('one project in stages, each row with its title, task, age and link', async () => {
  open('#/not-live?project=DEMO')
  const merged = await screen.findByRole('region', { name: 'Merged, waiting for a release' })
  expect(texts(merged)).toEqual(['Change 24', 'Change 2'])
  expect(within(merged).getByRole('link', { name: 'Change 24' }).getAttribute('href')).toBe('https://example.test/24')
  expect(within(merged).getByRole('link', { name: 'DEMO-24' }).getAttribute('href')).toBe('#/task/DEMO-24')
  expect(within(merged).getByRole('link', { name: 'SAMPLE-7, in another project' })).toBeTruthy()
  expect(within(merged).getByText('24 days ago')).toBeTruthy()
  const release = screen.getByRole('region', { name: 'In an open release' })
  expect(within(release).getByRole('link', { name: 'Release 1.4' })).toBeTruthy()
  expect(texts(release)).toEqual(['Change 5'])
  const opened = screen.getByRole('region', { name: 'Open pull requests' })
  expect(texts(opened)).toEqual(['Change 1', 'Change 3', 'Change 8'])
  expect([...opened.querySelectorAll('.nl-tag')].map((x) => x.textContent)).toEqual(['Ready to merge', 'Conflict', 'Draft'])
  expect(within(opened).getByText('open 1 day')).toBeTruthy()
})

test('what a release will not bring stands on its own; what users will not notice is folded', async () => {
  open('#/not-live?project=DEMO')
  const lost = await screen.findByRole('region', { name: 'Merged, but not on development' })
  expect(within(lost).getByText('into feature/x')).toBeTruthy()
  const apart = screen.getByRole('region', { name: 'Not in the count' })
  expect(within(apart).queryByText('Change 4')).toBeNull()
  fireEvent.click(within(apart).getByRole('button', { name: /1 with no change for users/ }))
  expect(within(apart).getByText('Live branch merged back')).toBeTruthy()
})

test('nothing waiting says so, and so does a sync that does not report releases yet', async () => {
  open('#/not-live?project=DEMO', { '/api/not-live': answer([project('DEMO', 'Demo', { repos: [] })], false) })
  expect(await screen.findByText('Everything merged is live')).toBeTruthy()
  expect(screen.getByText('No open pull requests')).toBeTruthy()
  expect(screen.getByRole('note').textContent).toContain('may be missing')
})

test('the sidebar counts it, the tablet has it on All work, and the project page leads to it', async () => {
  open('#/board', {}, 1440)
  expect((await screen.findByRole('link', { name: 'Not live yet 3' })).getAttribute('href')).toBe('#/not-live')
  cleanup()
  open('#/board')
  expect((await screen.findByRole('link', { name: 'Not live yet 3' })).getAttribute('href')).toBe('#/not-live')
  cleanup()
  open('#/status?project=DEMO', { '/api/projects/DEMO/status': { ...projectStatus(), release: 2, not_live: { waiting: 1, in_release: 0, open: 2, since: now - 3 * DAY } } })
  const region = await screen.findByRole('region', { name: 'Not live yet' })
  expect(within(region).getByRole('link').getAttribute('href')).toBe('#/not-live?project=DEMO')
  expect(region.textContent).toContain('1 merged pull request waits for a release')
  expect(screen.getByTestId('status-headline').textContent).toContain('moving')
  expect(screen.queryByText('2 waiting for the release')).toBeNull()
})

test('the release line counts what users get and leads to the page', async () => {
  const items = [{ ref: 'github:o/shop#1', title: 'New price', url: null, project_key: 'DEMO' }, { ref: 'github:o/shop#2', title: 'Back', url: null, project_key: 'DEMO', why: 'back_merge' }]
  open('#/inbox', { '/api/needs-you': [needsRow('release:DEMO', 'release', { kind: 'release', title: 'Demo: 1 merged, waiting for the release', items })] }, 390)
  expect(await screen.findByText('1 merged, waiting for the release')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Review' }))
  expect(screen.getByText('Live branch merged back, not counted')).toBeTruthy()
  expect(screen.getByRole('link', { name: 'See Demo: not live yet ›' }).getAttribute('href')).toBe('#/not-live?project=DEMO')
})

test('words', () => {
  expect([days(now, now), days(now - DAY, now), days(now - 9 * DAY, now)]).toEqual(['today', '1 day', '9 days'])
  expect(waitsText(1)).toBe('1 merged pull request waits for a release')
  expect(waitsText(3, 3)).toBe('3 merged pull requests are in an open release')
  expect(restText(project('X', 'X'))).toBe('')
  expect(tag(pull(1, { state: 'needs_work' }))).toEqual({ word: 'Needs work', tone: 'work' })
  expect(byStage([pull(1, { state: 'on_hold' }), pull(2, { state: 'checks' })]).map((p) => p.number)).toEqual(['#2', '#1'])
})
