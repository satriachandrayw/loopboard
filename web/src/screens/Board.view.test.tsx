import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import Board from './Board'
import { clearToken } from '../token'
import { board, epicCard, mockMatchMedia, mockWidth, PROJECTS, stubApi, taskView, tasksBoard } from '../test/api'

// The phone's Board | List choice (#52, round 3): List by default, one memory on the device for both boards, and no
// switch on wide screens.
const NOW = 1_800_000_000

beforeEach(() => {
  clearToken()
  localStorage.clear()
  vi.useFakeTimers({ toFake: ['Date'], now: NOW * 1000 })
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); window.location.hash = '' })

const epics = () => board({ backlog: [epicCard(1, 'backlog')], todo: [epicCard(2, 'todo')], in_progress: [epicCard(4, 'in_progress')] })
const E1 = { key: 'DEMO-E1', title: 'First epic', progress: { done: 0, total: 2 } }
const tasks = () => tasksBoard([{ epic: E1, tasks: {
  todo: [taskView(1, 'todo', { summary: 'Plan it', in_backlog: false })],
  in_progress: [taskView(3, 'in_progress', { summary: 'Build it', in_backlog: false })],
} }])
const radio = (name: string) => screen.getByRole('radio', { name })

it('test_phone_board_opens_as_list_with_the_switch_on_list', async () => {
  mockMatchMedia(true)
  window.location.hash = '#/board?project=DEMO'
  stubApi({ '/api/board': epics(), '/api/projects': PROJECTS })
  render(<Board />)
  await screen.findByText('Epic 2')
  expect(screen.getByRole('radiogroup', { name: 'Show as' })).toBeTruthy()
  expect(radio('List').getAttribute('aria-checked')).toBe('true')
  expect(radio('Board').getAttribute('aria-checked')).toBe('false')
  expect(document.querySelector('.blist')).toBeTruthy()
  expect(screen.queryAllByRole('tab')).toHaveLength(0)
})

it('test_phone_switch_to_board_shows_tabs_and_is_remembered_for_both_boards', async () => {
  mockMatchMedia(true)
  window.location.hash = '#/board?project=DEMO'
  stubApi({ '/api/board': epics(), '/api/projects': PROJECTS, '/api/projects/DEMO/tasks': tasks() })
  const r = render(<Board />)
  await screen.findByText('Epic 2')
  await userEvent.click(radio('Board'))
  expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['Backlog 1', 'Todo 1', 'In progress 1', 'Review 0', 'Done 0'])
  expect(document.querySelector('.blist')).toBeNull()
  r.unmount()
  // a reload lands on Board
  render(<Board />)
  await screen.findAllByRole('tab')
  expect(radio('Board').getAttribute('aria-checked')).toBe('true')
  cleanup()
  // the other board too: one memory for both
  window.location.hash = '#/board?project=DEMO&epic=DEMO-E1'
  render(<Board />)
  await screen.findByText('Plan it')
  expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['Todo 1', 'In progress 1', 'Waiting 0', 'Review 0', 'Done 0'])
  await userEvent.click(radio('List'))
  expect(document.querySelector('.blist')).toBeTruthy()
  expect(screen.getByText('Build it')).toBeTruthy()
  cleanup()
  window.location.hash = '#/board?project=DEMO'
  render(<Board />)
  await screen.findByText('Epic 2')
  expect(document.querySelector('.blist')).toBeTruthy()
  expect(radio('List').getAttribute('aria-checked')).toBe('true')
})

for (const width of [1133, 1440]) {
  it(`test_view_switch_only_on_the_phone_not_at_${width}_even_when_board_was_picked`, async () => {
    window.location.hash = '#/board?project=DEMO'
    stubApi({ '/api/board': epics(), '/api/projects': PROJECTS, '/api/projects/DEMO/tasks': tasks() })
    mockMatchMedia(true)
    render(<Board />)
    await screen.findByText('Epic 2')
    await userEvent.click(radio('Board'))
    cleanup()
    // the same device, wider: the columns, no switch, whatever the phone picked
    mockWidth(width)
    render(<Board />)
    await screen.findByText('Epic 2')
    expect(screen.queryByRole('radiogroup', { name: 'Show as' })).toBeNull()
    expect(document.querySelector('.columns')).toBeTruthy()
    expect(document.querySelector('.blist')).toBeNull()
    cleanup()
    window.location.hash = '#/board?project=DEMO&epic=DEMO-E1'
    render(<Board />)
    await screen.findByText('Plan it')
    expect(screen.queryByRole('radiogroup', { name: 'Show as' })).toBeNull()
    expect(document.querySelector('.blist')).toBeNull()
  })
}
