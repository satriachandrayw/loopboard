import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from './App'
import css from './index.css?raw'
import statusCss from './screens/projectStatus.css?raw'
import { clearToken } from './token'
import { board, epicCard, mockWidth, projectStatus, PROJECTS, stubApi, taskView, tasksBoard } from './test/api'

// Navigation D2 (GitHub issue #41): Projects opens the last project's status; a slim bar on a project screen holds
// the project picker and one Epics button; Epics opens a plain list over the page; an epic opens its page, whose
// Board button opens its board, whose Epic page button comes back. 3 taps to an epic's page, 4 to its board.

const epics = {
  project: { key: 'DEMO', name: 'Demo' },
  open: 3,
  epics: [
    { key: 'DEMO-E1', title: 'Quiet epic', column: 'todo', stage: 'build', progress: { done: 3, total: 10 }, on_you: 0, stalled: true },
    { key: 'DEMO-E2', title: 'Plain epic', column: 'in_progress', stage: 'build', progress: { done: 0, total: 2 }, on_you: 0, stalled: false },
    { key: 'DEMO-E3', title: 'Asking epic', column: 'review', stage: 'build', progress: { done: 1, total: 6 }, on_you: 3, stalled: false },
    { key: 'DEMO-E4', title: 'Parked epic', column: 'backlog', stage: 'idea', progress: { done: 0, total: 0 }, on_you: 0, stalled: false },
    { key: 'DEMO-E5', title: 'Old epic', column: 'done', stage: 'ship', progress: { done: 4, total: 4 }, on_you: 0, stalled: false },
  ],
}
const epicDetail = {
  epic: { id: 1, key: 'DEMO-E1', title: 'Quiet epic', project_key: 'DEMO', column: 'todo', stage: 'build',
    progress: { done: 3, total: 10 }, owner: null, waiting_on: null, waiting_since: 1, stalled: false, flags: [],
    review_owner: 'human', goal: 'Ship the demo.', next_step: null },
  tasks: [taskView(1, 'todo', { summary: 'Task 1' })],
  events: [],
}
const routes = {
  '/api/projects': PROJECTS,
  '/api/board': board({ todo: [epicCard(1, 'todo')] }),
  '/api/projects/DEMO/status': projectStatus(),
  '/api/projects/SAMPLE/status': projectStatus(),
  '/api/projects/DEMO/epics': epics,
  '/api/epics/DEMO-E1': epicDetail,
  '/api/projects/DEMO/tasks': tasksBoard([{ epic: { key: 'DEMO-E1', title: 'Quiet epic', progress: { done: 3, total: 10 } },
    tasks: { todo: [taskView(1, 'todo', { summary: 'Task 1' })] } }]),
}

beforeEach(() => { clearToken(); localStorage.setItem('loopboard.lastProject', 'DEMO') })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = ''; localStorage.removeItem('loopboard.lastProject') })

const projectBar = () => screen.findByRole('navigation', { name: 'Project' })

it.each([390, 1133])('test_the_walk_takes_3_taps_to_an_epic_page_and_4_to_its_board_at_%ipx', async (px) => {
  mockWidth(px)
  stubApi(routes)
  window.location.hash = '#/inbox'
  render(<App />)
  let taps = 0
  const tap = async (el: HTMLElement) => { taps++; await userEvent.click(el) }
  // 1: the bottom bar's Projects tab opens the last project's status, no sheet in between
  await tap(within(screen.getByRole('navigation', { name: 'Bottom navigation' })).getByRole('link', { name: 'Projects' }))
  expect(window.location.hash).toBe('#/status?project=DEMO')
  expect(await screen.findByTestId('status-headline')).toBeTruthy()
  // 2: Epics opens the list over the page
  await tap(within(await projectBar()).getByRole('button', { name: 'Epics' }))
  const list = await screen.findByRole('dialog', { name: 'Epics' })
  // 3: an epic opens its page
  await tap(await within(list).findByRole('link', { name: /Quiet epic/ }))
  expect(window.location.hash).toBe('#/epic/DEMO-E1/quiet-epic')
  expect(await screen.findByRole('heading', { level: 1, name: 'Quiet epic' })).toBeTruthy()
  expect(taps).toBe(3)
  // 4: its Board button opens its board
  await tap(screen.getByRole('link', { name: 'Board' }))
  expect(window.location.hash).toBe('#/board?project=DEMO&epic=DEMO-E1')
  expect(await screen.findByText('Task 1')).toBeTruthy()
  expect(taps).toBe(4)
  // the board's Epic page button comes back, and the path's project goes up to the status
  await userEvent.click(screen.getByRole('link', { name: 'Epic page' }))
  expect(window.location.hash).toBe('#/epic/DEMO-E1/quiet-epic')
  const up = await within(await screen.findByRole('navigation', { name: 'Breadcrumb' })).findByRole('link', { name: 'Demo' })
  await userEvent.click(up)
  expect(window.location.hash).toBe('#/status?project=DEMO')
  expect(await screen.findByTestId('status-headline')).toBeTruthy()
})

it('test_the_bar_holds_the_picker_and_epics_only', async () => {
  mockWidth(390)
  stubApi(routes)
  window.location.hash = '#/status?project=DEMO'
  render(<App />)
  const bar = await projectBar()
  await within(bar).findByText('Demo')
  expect(within(bar).getAllByRole('button').map((b) => b.textContent)).toEqual(['Demo', 'Epics'])
  expect(within(bar).queryAllByRole('link')).toHaveLength(0)
  cleanup()
  // the project's board carries the same bar
  window.location.hash = '#/board?project=DEMO'
  render(<App />)
  expect(within(await projectBar()).getAllByRole('button').map((b) => b.textContent)).toEqual(['Demo', 'Epics'])
})

it('test_the_epics_list_is_plain_open_first_with_show_all', async () => {
  mockWidth(1133)
  stubApi(routes)
  window.location.hash = '#/status?project=DEMO'
  render(<App />)
  await userEvent.click(within(await projectBar()).getByRole('button', { name: 'Epics' }))
  const list = await screen.findByRole('dialog', { name: 'Epics' })
  expect((await within(list).findByRole('heading')).textContent).toBe('Demo epics · 3 open')
  // what waits on him first, then stalled, then the rest; no filter chips, no grouping control
  const rows = () => [...list.querySelectorAll('.el-row')].map((r) => [r.querySelector('.el-title')!.textContent,
    r.querySelector('.el-line')!.textContent])
  expect(rows()).toEqual([['Asking epic', '1 of 6 done3 on you'], ['Quiet epic', '3 of 10 doneStalled'], ['Plain epic', '0 of 2 done']])
  expect(within(list).getAllByRole('button').map((b) => b.textContent)).toEqual(['Show all 5', ''])
  expect(list.querySelector('.el-you')!.textContent).toBe('3 on you')
  expect(list.querySelector('.el-red')!.textContent).toBe('Stalled')
  await userEvent.click(within(list).getByRole('button', { name: 'Show all 5' }))
  expect(rows().slice(3)).toEqual([['Parked epic', 'no tasks yetBacklog'], ['Old epic', '4 of 4 doneDone']])
  // close, a tap outside and Escape all close it
  await userEvent.click(within(list).getByRole('button', { name: 'Close' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  await userEvent.click(within(await projectBar()).getByRole('button', { name: 'Epics' }))
  await screen.findByRole('dialog', { name: 'Epics' })
  await userEvent.keyboard('{Escape}')
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  await userEvent.click(within(await projectBar()).getByRole('button', { name: 'Epics' }))
  await screen.findByRole('dialog', { name: 'Epics' })
  await userEvent.click(document.querySelector('.pb-scrim') as HTMLElement)
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
})

it('test_the_picker_opens_another_projects_status_and_holds_the_theme', async () => {
  mockWidth(390)
  stubApi(routes)
  window.location.hash = '#/status?project=DEMO'
  render(<App />)
  await userEvent.click(within(await projectBar()).getByRole('button', { name: 'Demo' }))
  const picker = await screen.findByRole('dialog', { name: 'Projects' })
  expect(within(picker).getByRole('group', { name: 'Theme' })).toBeTruthy()
  expect(within(picker).getByRole('link', { name: /Demo/ }).getAttribute('aria-current')).toBe('page')
  await userEvent.click(within(picker).getByRole('link', { name: /Sample/ }))
  expect(window.location.hash).toBe('#/status?project=SAMPLE')
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
})

it('test_old_board_and_epic_links_still_land_where_they_did', async () => {
  mockWidth(1133)
  stubApi(routes)
  window.location.hash = '#/board?project=DEMO&epic=DEMO-E1'
  render(<App />)
  expect(await screen.findByText('Task 1')).toBeTruthy()
  cleanup()
  window.location.hash = '#/tasks?project=DEMO&epic=DEMO-E1'
  render(<App />)
  await waitFor(() => expect(window.location.hash).toBe('#/board?project=DEMO&epic=DEMO-E1'))
  expect(await screen.findByText('Task 1')).toBeTruthy()
  cleanup()
  window.location.hash = '#/epic/DEMO-E1'
  render(<App />)
  expect(await screen.findByRole('heading', { level: 1, name: 'Quiet epic' })).toBeTruthy()
})

// The lists float as panels clear of every edge (Satria, 18 Dec: "the modal is too tight with viewport's margin"):
// the page's own side margin (the status page's) from the screen's sides, under the bar and above the bottom bar,
// rounded on all four corners, at every width; a long list scrolls inside.
it('test_the_lists_keep_the_page_margin_from_every_edge', () => {
  const pad = (media: boolean) => {
    const src = media ? statusCss.slice(statusCss.indexOf('@media (max-width: 640px)')) : statusCss
    return /\.sp-body \{[^}]*padding: \d+px (\d+)px/.exec(src)![1]
  }
  expect(css).toContain(`.pbar { --pb-m: ${pad(false)}px; --pb-bar-h: 49px; }`)
  expect(css).toMatch(new RegExp(`@media \\(max-width: 640px\\) \\{\\n {2}\\.pbar \\{ --pb-m: ${pad(true)}px; \\}`))
  const over = /\.pb-over \{([^}]*)\}/.exec(css)![1]
  expect(over).toContain('top: calc(100% + 1px + var(--pb-m));')
  expect(over).toContain('max-width: calc(100% - 2 * var(--pb-m));')
  expect(over).toContain('max-height: min(640px, calc(100dvh - var(--pb-bar-h) - 2 * var(--pb-m) - var(--bottom-nav-h, 0px) - 1px));')
  expect(over).toContain('border-radius: 10px;')
  expect(over).toMatch(/box-shadow: /)
  expect(css).toContain('.pb-right { right: var(--pb-m); }')
  expect(css).toMatch(/\.pb-left \{ left: var\(--pb-m\);/)
  expect(css).toContain('.pb-over, .pb-left { left: var(--pb-m); right: var(--pb-m); width: auto; max-width: none; }')
  // no flush edge and no square corner left anywhere
  expect(css).not.toMatch(/\.pb-over[^{]*\{[^}]*(left: 0;|right: 0;|border-radius: 0 0)/)
  expect(css).toMatch(/\.el-list \{[^}]*overflow-y: auto;/)
  expect(css).toMatch(/\.el-you \{ background: var\(--tint-you\); color: var\(--you\); \}/)
  expect(css).toMatch(/\.el-red \{ background: var\(--tint-red\); color: var\(--red\); \}/)
})

// The first open on a device (Q3 b): no remembered project, so Projects shows the picker over a page that says no
// project is chosen yet; a choice opens its status and is remembered, and the tab then opens it at once.
it.each([390, 1133])('test_the_first_open_shows_the_picker_then_remembers_the_choice_at_%ipx', async (px) => {
  localStorage.removeItem('loopboard.lastProject')
  mockWidth(px)
  stubApi(routes)
  window.location.hash = '#/inbox'
  render(<App />)
  const tab = () => within(screen.getByRole('navigation', { name: 'Bottom navigation' })).getByRole('link', { name: 'Projects' })
  await userEvent.click(tab())
  expect(window.location.hash).toBe('#/projects')
  const picker = await screen.findByRole('dialog', { name: 'Projects' })
  expect((await within(picker).findAllByRole('link')).map((a) => a.textContent)).toEqual(['DDemo', 'SSample'])
  // closed without a choice: one plain line, no project's status
  await userEvent.click(within(picker).getByRole('button', { name: 'Close' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  expect(screen.getByText('No project chosen yet. Choose one to see its status.')).toBeTruthy()
  expect(screen.queryByTestId('status-headline')).toBeNull()
  // Projects again opens the picker again
  await userEvent.click(tab())
  const again = await screen.findByRole('dialog', { name: 'Projects' })
  await userEvent.click(within(again).getByRole('link', { name: /Sample/ }))
  expect(window.location.hash).toBe('#/status?project=SAMPLE')
  expect(await screen.findByTestId('status-headline')).toBeTruthy()
  await waitFor(() => expect(localStorage.getItem('loopboard.lastProject')).toBe('SAMPLE'))
  // another tab, then Projects: that status at once, no picker
  await userEvent.click(within(screen.getByRole('navigation', { name: 'Bottom navigation' })).getByRole('link', { name: /^Inbox/ }))
  await userEvent.click(tab())
  expect(window.location.hash).toBe('#/status?project=SAMPLE')
  expect(await screen.findByTestId('status-headline')).toBeTruthy()
  expect(screen.queryByRole('dialog')).toBeNull()
})
