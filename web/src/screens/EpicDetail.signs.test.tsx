import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import EpicDetail from './EpicDetail'
import TaskCard from '../components/TaskCard'
import { clearToken } from '../token'
import { resetAnswerFlag } from '../answerFlag'
import { resetNoteConfig } from '../noteLinks'
import { board, epicCard, PROJECTS, stubApi, taskView } from '../test/api'
import css from '../index.css?raw'
import pageCss from './taskDetail.css?raw'
import type { TaskView } from '../types'

const NOW = 1_800_000_000
// One task of each kind (GitHub issue #37), as the epic read returns them.
const KINDS: [string, Record<string, unknown>, string | null][] = [
  ['todo', { summary: 'Plain todo' }, null],
  ['todo', { summary: 'Stalled', stalled: true }, 'Stalled'],
  ['review', { summary: 'Needs you', waiting_on: 'human:owner', waits_on_you: true }, 'On you'],
  ['todo', { summary: 'Agent working', agent_state: { state: 'working', agent: 'coder', beat_at: NOW - 60, note: null } }, 'Working · Coder'],
  ['todo', { summary: 'Scheduled wait', wait: { what: 'the nightly build', until: NOW + 3600, event: null, state: 'booked' } }, 'Waiting: the nightly build'],
  ['todo', { summary: 'Note queued', note: { state: 'queued', runner: 'hermes', at: NOW - 30 } }, 'Queued for Hermes'],
  ['todo', { summary: 'Note delivered', note: { state: 'delivered', runner: 'hermes', at: NOW - 360 } }, 'Delivered to Coder · 6m'],
  // the agent's done with no link deciding it: Review, waiting on him (the epic read on a seeded board)
  ['review', { summary: 'Done, to confirm', flags: ['awaiting_confirmation'], waiting_on: 'human:owner', waits_on_you: true }, 'awaiting your confirmation'],
]
const tasks = KINDS.map(([status, extra], i) => taskView(i + 1, status, { last_activity_at: NOW - 600, ...extra }))
const detail = (stalled: boolean) => ({
  epic: { id: 1, key: 'DEMO-E1', title: 'Epic', project_key: 'DEMO', column: 'in_progress', stage: 'build',
    progress: { done: 1, total: 8 }, owner: null, waiting_on: 'agent:coder', waiting_since: 1, stalled, flags: [],
    review_owner: 'human', goal: null, next_step: null },
  tasks, events: [],
})

beforeEach(() => {
  clearToken(); resetAnswerFlag(); resetNoteConfig()
  vi.useFakeTimers({ toFake: ['Date'], now: NOW * 1000 })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers() })

function load(stalled = true) {
  stubApi({
    '/api/epics/DEMO-E1': detail(stalled),
    '/api/projects': PROJECTS,
    '/api/board': board({ in_progress: [epicCard(1, 'in_progress', { title: 'Epic' })] }),
  })
  render(<EpicDetail epicKey="DEMO-E1" />)
}

const rowOf = (summary: string) => screen.getByText(summary, { selector: '.et-summary' }).closest('li')!

it('test_each_task_row_shows_one_sign_of_where_it_stands', async () => {
  load()
  await screen.findByText('Plain todo')
  const seen = KINDS.map(([, extra, text]) => {
    const signs = rowOf(extra.summary as string).querySelectorAll('.row-sign')
    expect(signs.length).toBeLessThanOrEqual(1)
    expect(signs[0]?.textContent ?? null).toBe(text)
    return signs[0]?.getAttribute('data-sign') ?? null
  })
  // a different sign on each row; the plain todo shows none
  expect(seen).toEqual([null, 'stalled', 'you', 'working', 'waiting', 'note', 'note', 'confirm'])
  expect(new Set(KINDS.map(([, , text]) => text)).size).toBe(KINDS.length)
  // his turn amber, stalled red, the note the accent: classes the stylesheets colour
  expect(rowOf('Needs you').querySelector('.row-sign')!.className).toContain('flag-you')
  expect(rowOf('Stalled').querySelector('.row-sign')!.className).toContain('flag-red')
  expect(pageCss).toMatch(/\.epic-detail \.flag\.row-sign\.flag-you \{ border-color: var\(--you-line\); color: var\(--you\); \}/)
  expect(css).toMatch(/\.marker\.note-delivered \{ color: var\(--acc\); \}/)
  // the status word stays: the note-queued task still says Todo
  expect(rowOf('Note queued').querySelector('.et-pill')!.textContent).toBe('Todo')
})

it('test_a_stalled_epic_says_how_many_tasks_are_stalled', async () => {
  load(true)
  await screen.findByText('Plain todo')
  const line = document.querySelector('.epic-brief .eb-line .eb-red')!
  expect(line.textContent).toBe('1 task is stalled: 2')
  expect(line.querySelector('a')!.getAttribute('title')).toBe('DEMO-2: Stalled')
})

it('test_a_stalled_epic_with_no_stalled_task_keeps_its_flag', async () => {
  stubApi({
    '/api/epics/DEMO-E1': { ...detail(true), tasks: tasks.filter((t) => !t.stalled) },
    '/api/projects': PROJECTS,
    '/api/board': board({}),
  })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('Plain todo')
  expect(document.querySelector('.epic-brief .eb-stalled')!.textContent).toBe('Stalled')
  expect(document.querySelector('.epic-brief .eb-line')!.textContent).toContain('no task is stalled')
})

it('test_the_board_card_shows_the_same_sign_once', () => {
  const card = (i: number) => {
    const { container, unmount } = render(<TaskCard task={tasks[i] as unknown as TaskView} nowSeconds={NOW} draggable={false} />)
    const out = { signs: [...container.querySelectorAll('.row-sign')].map((s) => s.textContent), text: container.textContent }
    unmount()
    return out
  }
  // the agent and note signs the card had no words for
  expect(card(3).signs).toEqual(['Working · Coder'])
  expect(card(5).signs).toEqual(['Queued for Hermes'])
  expect(card(6).signs).toEqual(['Delivered to Coder · 6m'])
  // the others it already says in the same words: never twice
  for (const [i, word] of [[1, 'Stalled'], [2, 'On you'], [4, 'Waiting: the nightly build'], [7, 'awaiting your confirmation']] as const) {
    const c = card(i)
    expect(c.signs).toEqual([])
    expect(c.text).toContain(word)
  }
  expect(card(0).signs).toEqual([])
})
