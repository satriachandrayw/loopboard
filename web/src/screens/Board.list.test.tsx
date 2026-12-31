import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import Board from './Board'
import { clearToken } from '../token'
import { board, epicCard, mockMatchMedia, PROJECTS, stubApi, taskView, tasksBoard, urls } from '../test/api'

// On a phone (<= 640 px) both boards are one list grouped by column (#52, the owner's pick L1): a header per column
// with its count, cards as two-line rows, Backlog and Done folded, and the group holding what waits on him first.
const NOW = 1_800_000_000

beforeEach(() => {
  clearToken()
  localStorage.clear()
  mockMatchMedia(true)
  vi.useFakeTimers({ toFake: ['Date'], now: NOW * 1000 })
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); window.location.hash = '' })

const group = (column: string) => document.querySelector(`.blist-g[data-column="${column}"]`) as HTMLElement
const order = () => [...document.querySelectorAll('.blist-g')].map((g) => g.getAttribute('data-column'))
const head = (column: string) => group(column).querySelector('.blist-h button') as HTMLButtonElement
const youLine = (column: string) => group(column).querySelector('.blist-you')?.textContent ?? null

const epics = () => board({
  backlog: [epicCard(1, 'backlog')],
  todo: [epicCard(2, 'todo'), epicCard(3, 'todo', { stalled: true })],
  in_progress: [epicCard(4, 'in_progress', { waiting_on: 'human:owner', waiting_since: NOW - 7200 })],
  review: [epicCard(5, 'review')],
  done: [epicCard(6, 'done')],
})

it('test_phone_epics_board_is_one_list_with_no_column_tabs', async () => {
  window.location.hash = '#/board?project=DEMO'
  stubApi({ '/api/board': epics(), '/api/projects': PROJECTS })
  render(<Board />)
  await screen.findByText('Epic 4')
  expect(screen.queryAllByRole('tab')).toHaveLength(0)
  // what waits on him first, then the board's own order, Backlog and Done last; empty groups never show
  expect(order()).toEqual(['in_progress', 'todo', 'review', 'backlog', 'done'])
  expect(head('todo').textContent).toContain('Todo')
  expect(group('todo').querySelector('.blist-h .count')!.textContent).toBe('2')
  // every open epic is on the one list; Backlog and Done are folded
  for (const t of ['Epic 2', 'Epic 3', 'Epic 4', 'Epic 5']) expect(screen.getByText(t)).toBeTruthy()
  expect(head('backlog').getAttribute('aria-expanded')).toBe('false')
  expect(head('done').getAttribute('aria-expanded')).toBe('false')
  expect(screen.queryByText('Epic 1')).toBeNull()
  expect(screen.queryByText('Epic 6')).toBeNull()
})

it('test_phone_epic_row_carries_key_progress_signs_and_waiting', async () => {
  stubApi({ '/api/board': epics() })
  render(<Board />)
  const row = (await screen.findByText('Epic 4')).closest('.blist-r') as HTMLElement
  expect(row.querySelector('.key')!.textContent).toBe('E4')
  expect(row.textContent).toContain('0/1')
  expect(within(row).getByText('On you').className).toContain('flag-you')
  // the waiting line keeps only the age: the sign already says it is on him
  expect(row.querySelector('.wait-human')!.textContent).toBe('2h')
  const stalled = (screen.getByText('Epic 3')).closest('.blist-r') as HTMLElement
  expect(within(stalled).getByText('Stalled').className).toContain('flag-red')
  expect(screen.getByRole('link', { name: 'Epic 4' }).getAttribute('href')).toBe('#/epic/DEMO-E4/epic-4')
})

it('test_phone_group_header_counts_exactly_the_rows_showing_on_you', async () => {
  const b = board({
    todo: [epicCard(2, 'todo', { waiting_on: 'human:owner' }), epicCard(3, 'todo', { waiting_on: 'human:owner' }),
      epicCard(7, 'todo', { flags: ['blocked_needs_input'] })],
    in_progress: [epicCard(4, 'in_progress')],
  })
  stubApi({ '/api/board': b })
  render(<Board />)
  await screen.findByText('Epic 2')
  // "needs you" means a task inside asks him something: amber and counted, like a human waiter on the epic
  expect(group('todo').querySelectorAll('.blist-r .flag-you')).toHaveLength(3)
  expect(youLine('todo')).toBe('3 waiting on you')
  expect(youLine('in_progress')).toBeNull()
})

// One epic row says once that it waits on him (#52 fix round): the most specific reason in place of On you, never
// beside it, and no grey chip that also says it is his.
const signsOf = (title: string) => {
  const row = screen.getByText(title).closest('.blist-r') as HTMLElement
  return { you: [...row.querySelectorAll('.flag-you')].map((f) => f.textContent), text: row.querySelector('.blist-m')!.textContent! }
}

it('test_phone_epic_row_says_waits_on_you_once', async () => {
  const b = board({
    todo: [epicCard(2, 'todo', { waiting_on: 'human:owner', stage: 'plan', flags: ['awaiting_approval'] })],
    in_progress: [epicCard(4, 'in_progress', { waiting_on: 'agent:coder', flags: ['blocked_needs_input'] }),
      epicCard(8, 'in_progress', { waiting_on: 'agent:coder', flags: ['awaiting_confirmation'] })],
    review: [epicCard(5, 'review', { waiting_on: 'human:owner', flags: ['blocked_needs_input'], review_owner: 'human' }),
      epicCard(9, 'review', { waiting_on: 'agent:coder', review_owner: 'agent', flags: ['merged_not_live'] })],
  })
  stubApi({ '/api/board': b })
  render(<Board />)
  await screen.findByText('Epic 5')
  const five = signsOf('Epic 5')
  expect(five.you).toEqual(['Your review'])
  expect(five.text).not.toMatch(/needs you|review · you|On you/)
  const two = signsOf('Epic 2')
  expect(two.you).toEqual(['Your approval'])
  expect(two.text).not.toMatch(/awaiting your approval|On you/)
  // something inside the epic asks him: the amber sign, not a grey "needs you"
  const four = signsOf('Epic 4')
  expect(four.you).toEqual(['On you'])
  expect(four.text).not.toMatch(/needs you/)
  expect(signsOf('Epic 8').you).toEqual(['Confirm done'])
  // an agent's review and a merged-not-live PR are not his: neutral words, no amber
  const nine = signsOf('Epic 9')
  expect(nine.you).toEqual([])
  expect(nine.text).toMatch(/review · agent/)
  expect(youLine('in_progress')).toBe('2 waiting on you')
  expect(youLine('review')).toBe('1 waiting on you')
  expect(youLine('todo')).toBe('1 waiting on you')
})

it('test_phone_parked_epic_row_never_says_it_needs_you', async () => {
  const b = board({ backlog: [epicCard(1, 'backlog', { waiting_on: 'human:owner', flags: ['blocked_needs_input'] })] })
  stubApi({ '/api/board': b })
  render(<Board />)
  await userEvent.click(await screen.findByRole('button', { name: /Backlog/ }))
  const one = signsOf('Epic 1')
  expect(one.you).toEqual([])
  expect(one.text).not.toMatch(/needs you|On you/)
  expect(youLine('backlog')).toBeNull()
})

it('test_phone_task_row_awaiting_confirmation_says_it_once', async () => {
  window.location.hash = '#/board?project=DEMO&epic=DEMO-E1'
  const d = tasksBoard([{ epic: E1, tasks: { review: [taskView(4, 'review', {
    summary: 'Confirm me', flags: ['awaiting_confirmation'], waiting_on: 'human:owner', waits_on_you: true,
    waiting_since: NOW - 7200, in_backlog: false })] } }])
  stubApi({ '/api/projects': PROJECTS, '/api/projects/DEMO/tasks': d })
  render(<Board />)
  await screen.findByText('Confirm me')
  const s = signsOf('Confirm me')
  expect(s.you).toEqual(['Confirm done'])
  // the waiting line keeps only the age: no second "you"
  expect(s.text).not.toMatch(/\byou\b/)
  expect(s.text).toContain('2h')
  expect(youLine('review')).toBe('1 waiting on you')
})

it('test_phone_fold_opens_and_is_remembered', async () => {
  stubApi({ '/api/board': epics() })
  const r = render(<Board />)
  await screen.findByText('Epic 4')
  await userEvent.click(head('done'))
  expect(screen.getByText('Epic 6')).toBeTruthy()
  await userEvent.click(head('todo'))
  expect(screen.queryByText('Epic 2')).toBeNull()
  r.unmount()
  render(<Board />)
  await screen.findByText('Epic 6')
  expect(screen.queryByText('Epic 2')).toBeNull()
  expect(head('todo').getAttribute('aria-expanded')).toBe('false')
})

it('test_phone_list_keeps_the_waiting_filter_and_move_menu', async () => {
  const f = stubApi({ '/api/board': epics(), 'PATCH /api/epics/DEMO-E2': {} })
  render(<Board />)
  await screen.findByText('Epic 2')
  await userEvent.selectOptions(screen.getByLabelText('Waiting on'), 'human')
  await waitFor(() => expect(urls(f)).toContain('/api/board?waiting_on=human'))
  const row = screen.getByText('Epic 2').closest('.blist-r') as HTMLElement
  await userEvent.click(within(row).getByRole('button', { name: 'Move' }))
  await userEvent.click(screen.getByRole('menuitem', { name: 'Backlog' }))
  await waitFor(() => expect(f.mock.calls.some((c) => c[1]?.method === 'PATCH')).toBe(true))
})

const E1 = { key: 'DEMO-E1', title: 'First epic', progress: { done: 1, total: 6 } }
const E2 = { key: 'DEMO-E2', title: 'Second epic', progress: { done: 0, total: 1 } }
const tasks = () => tasksBoard([{ epic: E1, tasks: {
  todo: [taskView(1, 'todo', { summary: 'Plan it', in_backlog: false, waits_on_you: false }),
    taskView(2, 'todo', { summary: 'Plan more', in_backlog: false, waits_on_you: false }),
    taskView(7, 'todo', { summary: 'Parked idea', in_backlog: true, waits_on_you: false })],
  in_progress: [taskView(3, 'in_progress', { summary: 'Build it', stalled: true, in_backlog: false, waits_on_you: false })],
  review: [taskView(4, 'review', { summary: 'Check it', waiting_on: 'human:owner', waits_on_you: true, in_backlog: false })],
  done: [taskView(5, 'done', { summary: 'Shipped' })],
} }])

it('test_phone_epic_task_board_is_one_list_with_every_open_card', async () => {
  window.location.hash = '#/board?project=DEMO&epic=DEMO-E1'
  stubApi({ '/api/projects': PROJECTS, '/api/projects/DEMO/tasks': tasks() })
  render(<Board />)
  await screen.findByText('Check it')
  expect(screen.queryAllByRole('tab')).toHaveLength(0)
  expect(order()).toEqual(['review', 'todo', 'in_progress', 'done'])
  for (const t of ['Plan it', 'Plan more', 'Build it', 'Check it']) expect(screen.getByText(t)).toBeTruthy()
  expect(screen.queryByText('Shipped')).toBeNull()
  expect(screen.queryByText('Parked idea')).toBeNull()
  expect(group('todo').querySelector('.blist-h .count')!.textContent).toBe('2')
  expect(youLine('review')).toBe('1 waiting on you')
  expect(group('review').querySelectorAll('.blist-r .flag-you')).toHaveLength(1)
  // On you is not followed by "you · ..." again
  expect(group('review').querySelector('.blist-r .blist-m')!.textContent).not.toMatch(/On you.*you/)
  const build = screen.getByText('Build it').closest('.blist-r') as HTMLElement
  expect(build.querySelector('.key')!.textContent).toBe('3')
  expect(build.querySelector('.row-sign')!.textContent).toBe('Stalled')
  expect(build.querySelector('.wait-agent')!.textContent).toContain('coder')
  expect(screen.getByRole('link', { name: 'Build it' }).getAttribute('href')).toBe('#/task/DEMO-3/build-it')
  // one epic: no lane headings
  expect(document.querySelectorAll('.blist-lane')).toHaveLength(0)
})

it('test_phone_backlog_chip_adds_its_tasks_to_the_list_and_counts', async () => {
  window.location.hash = '#/board?project=DEMO&epic=DEMO-E1'
  stubApi({ '/api/projects': PROJECTS, '/api/projects/DEMO/tasks': tasks() })
  render(<Board />)
  await screen.findByText('Plan it')
  await userEvent.click(screen.getByRole('button', { name: 'Backlog (1)' }))
  expect(screen.getByText('Parked idea')).toBeTruthy()
  expect(group('todo').querySelector('.blist-h .count')!.textContent).toBe('3')
})

it('test_phone_tasks_list_names_the_epic_when_several_share_it', async () => {
  window.location.hash = '#/board?project=DEMO'
  localStorage.setItem('loopboard.project', 'DEMO')
  const d = tasksBoard([
    { epic: E2, tasks: { todo: [taskView(8, 'todo', { epic_key: 'DEMO-E2', summary: 'Other epic work', in_backlog: false })] } },
    { epic: E1, tasks: { todo: [taskView(1, 'todo', { summary: 'Plan it', in_backlog: false })] } },
  ])
  stubApi({ '/api/projects': PROJECTS, '/api/projects/DEMO/tasks': d })
  const { default: TasksBoard } = await import('./TasksBoard')
  render(<TasksBoard />)
  await screen.findByText('Other epic work')
  expect([...group('todo').querySelectorAll('.blist-lane')].map((h) => h.textContent))
    .toEqual(['DEMO-E2 · Second epic', 'DEMO-E1 · First epic'])
})
