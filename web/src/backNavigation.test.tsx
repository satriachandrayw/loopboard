import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from './App'
import { markOpenedDirectly } from './back'
import { clearToken } from './token'
import { board, epicCard, mockWidth, needsRow, PROJECTS, stubApi, taskView, tasksBoard } from './test/api'

// Every detail page (task, epic) has one Back control at the top. Opened from a screen in the app it goes back to
// that screen through the browser history, so the URL-kept filters and tab come back as they were and the browser
// Back button agrees with it; opened from a link, it goes up to the parent (the epic, then the project board).

const task = (n: number, extra: Record<string, unknown> = {}) => ({
  ...taskView(n, 'todo'), merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1,
  links: [], events: [], ...extra,
})
const epic = {
  epic: { id: 1, key: 'DEMO-E1', title: 'Epic 1', project_key: 'DEMO', column: 'todo', stage: 'build',
    progress: { done: 0, total: 1 }, owner: null, waiting_on: 'agent:a', waiting_since: 1, stalled: false, flags: [],
    review_owner: null, goal: null, next_step: null },
  tasks: [taskView(7, 'todo')],
  events: [],
}
const stalled = [{ kind: 'task', id: 7, ref: 'DEMO-7', title: 'Stalled DEMO-7', epic_key: 'DEMO-E1', waiting_on: 'agent:coder',
  waiting_group: 'agent', waiting_since: 1, stalled_for_hours: 30 }]
const routes = {
  '/api/projects': PROJECTS,
  '/api/board': board({ todo: [epicCard(1, 'todo')] }),
  '/api/needs-you': [needsRow('DEMO-7', 'decide')],
  '/api/stalled': stalled,
  '/api/epics/DEMO-E1': epic,
  '/api/tasks/DEMO-7': task(7),
  '/api/tasks/DEMO-8': task(8, { epic_key: null }),
  '/api/projects/DEMO/tasks': tasksBoard([{ epic: { key: 'DEMO-E1', title: 'Epic 1', progress: { done: 0, total: 1 } },
    tasks: { todo: [taskView(7, 'todo')] } }]),
}

// The page as loaded from a link or a new tab: the entry the app starts on is marked as opened directly.
const openDirectly = (hash: string) => {
  history.replaceState(null, '', hash)
  markOpenedDirectly()
}
const backControl = () => within(screen.getByRole('navigation', { name: 'Back' })).getByRole('link')

beforeEach(() => { clearToken(); mockWidth(1440) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); history.replaceState(null, '', '#/board') })

it('test_task_opened_from_inbox_goes_back_to_the_same_tab_and_filters', async () => {
  mockWidth(390)
  stubApi(routes)
  const inbox = '#/inbox?tab=needs&project=DEMO&sort=newest'
  openDirectly(inbox)
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('link', { name: 'Title DEMO-7' }))
  await screen.findByRole('heading', { name: 'Task 7' })
  const length = history.length
  const back = backControl()
  expect(back.textContent).toBe('Back to Inbox')
  expect(back.getAttribute('href')).toBe(inbox)
  await user.click(back)
  await waitFor(() => expect(window.location.hash).toBe(inbox))
  // Back went back through the history, so the browser's Forward returns to the task.
  expect(history.length).toBe(length)
  expect(await screen.findByRole('link', { name: 'Title DEMO-7' })).toBeTruthy()
  expect(screen.getByRole('tab', { name: /Needs you/ }).getAttribute('aria-selected')).toBe('true')
  expect((screen.getByRole('combobox', { name: 'Project' }) as HTMLSelectElement).value).toBe('DEMO')
  expect((screen.getByRole('combobox', { name: 'Sort' }) as HTMLSelectElement).value).toBe('newest')
})

it('test_epic_opened_from_a_project_board_goes_back_to_that_board', async () => {
  stubApi(routes)
  openDirectly('#/board?project=DEMO')
  const user = userEvent.setup()
  render(<App />)
  const main = document.querySelector('.main-col') as HTMLElement
  await user.click(await within(main).findByRole('link', { name: 'Epic 1' }))
  await screen.findByRole('heading', { name: 'Epic 1' })
  const back = backControl()
  expect(back.textContent).toBe('Back to DEMO board')
  expect(back.getAttribute('href')).toBe('#/board?project=DEMO')
  await user.click(back)
  await waitFor(() => expect(window.location.hash).toBe('#/board?project=DEMO'))
  expect(screen.queryByRole('navigation', { name: 'Back' })).toBeNull()
})

it('test_task_opened_from_an_epic_tasks_board_goes_back_to_it', async () => {
  stubApi(routes)
  openDirectly('#/board?project=DEMO&epic=DEMO-E1')
  const user = userEvent.setup()
  render(<App />)
  const main = document.querySelector('.main-col') as HTMLElement
  await user.click(await within(main).findByRole('link', { name: 'Task 7' }))
  await screen.findByRole('heading', { name: 'Task 7' })
  expect(backControl().textContent).toBe('Back to DEMO-E1 tasks')
  await user.click(backControl())
  await waitFor(() => expect(window.location.hash).toBe('#/board?project=DEMO&epic=DEMO-E1'))
})

it('test_task_opened_from_stalled_goes_back_to_stalled', async () => {
  stubApi(routes)
  openDirectly('#/stalled?project=DEMO')
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('link', { name: 'Stalled DEMO-7' }))
  await screen.findByRole('heading', { name: 'Task 7' })
  expect(backControl().textContent).toBe('Back to Stalled')
  await user.click(backControl())
  await waitFor(() => expect(window.location.hash).toBe('#/stalled?project=DEMO'))
})

it('test_task_opened_from_its_epic_goes_back_to_the_epic_and_epic_from_task_goes_back_to_the_task', async () => {
  stubApi(routes)
  openDirectly('#/epic/DEMO-E1')
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('link', { name: 'Task 7' }))
  await screen.findByRole('heading', { name: 'Task 7' })
  expect(backControl().textContent).toBe('Back to DEMO-E1')
  // The epic chip opens the epic; its Back control then names the task the user came from.
  await user.click(document.querySelector('.td-head a.td-epic') as HTMLElement)
  await screen.findByRole('heading', { name: 'Epic 1' })
  expect(backControl().textContent).toBe('Back to DEMO-7')
  await user.click(backControl())
  await screen.findByRole('heading', { name: 'Task 7' })
  expect(backControl().textContent).toBe('Back to DEMO-E1')
  await user.click(backControl())
  await waitFor(() => expect(window.location.hash).toBe('#/epic/DEMO-E1/epic-1'))
  // The epic was opened from a link, so it now offers its parent, the project board.
  await waitFor(() => expect(backControl().textContent).toBe('Back to DEMO board'))
})

it('test_task_opened_from_a_link_falls_back_to_its_epic_then_the_project', async () => {
  stubApi(routes)
  openDirectly('#/task/DEMO-7')
  const user = userEvent.setup()
  render(<App />)
  await screen.findByRole('heading', { name: 'Task 7' })
  expect(backControl().textContent).toBe('Back to DEMO-E1')
  expect(backControl().getAttribute('href')).toBe('#/epic/DEMO-E1')
  await user.click(backControl())
  await screen.findByRole('heading', { name: 'Epic 1' })
  // Going up does not loop back to the task: the epic offers its own parent.
  expect(backControl().textContent).toBe('Back to DEMO board')
  expect(backControl().getAttribute('href')).toBe('#/board?project=DEMO')
  // The browser Back button still returns to the task.
  history.back()
  await screen.findByRole('heading', { name: 'Task 7' })
  expect(backControl().textContent).toBe('Back to DEMO-E1')
})

it('test_task_without_epic_and_epic_from_a_link_fall_back_to_the_project_board', async () => {
  stubApi(routes)
  openDirectly('#/task/DEMO-8')
  const r = render(<App />)
  await screen.findByRole('heading', { name: 'Task 8' })
  expect(backControl().textContent).toBe('Back to DEMO board')
  expect(backControl().getAttribute('href')).toBe('#/board?project=DEMO')
  r.unmount()
  openDirectly('#/epic/DEMO-E1')
  render(<App />)
  await screen.findByRole('heading', { name: 'Epic 1' })
  expect(backControl().textContent).toBe('Back to DEMO board')
  expect(backControl().getAttribute('href')).toBe('#/board?project=DEMO')
})

it('test_browser_back_and_forward_keep_the_back_control_in_step', async () => {
  mockWidth(390)
  stubApi(routes)
  openDirectly('#/inbox?tab=needs')
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('link', { name: 'Title DEMO-7' }))
  await screen.findByRole('heading', { name: 'Task 7' })
  history.back()
  await waitFor(() => expect(window.location.hash).toBe('#/inbox?tab=needs'))
  history.forward()
  await screen.findByRole('heading', { name: 'Task 7' })
  expect(backControl().textContent).toBe('Back to Inbox')
})

it('test_task_embedded_in_the_inbox_split_has_no_back_control', async () => {
  stubApi(routes)
  openDirectly('#/inbox?tab=needs&sel=DEMO-7')
  render(<App />)
  await screen.findByRole('heading', { name: 'Task 7' })
  expect(screen.queryByRole('navigation', { name: 'Back' })).toBeNull()
})

it('test_modified_click_on_back_is_left_to_the_browser', async () => {
  stubApi(routes)
  openDirectly('#/task/DEMO-7')
  render(<App />)
  await screen.findByRole('heading', { name: 'Task 7' })
  const click = new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true })
  backControl().dispatchEvent(click)
  expect(click.defaultPrevented).toBe(false)
})
