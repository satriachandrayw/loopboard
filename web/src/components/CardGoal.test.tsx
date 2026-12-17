import { act, cleanup, fireEvent, render } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import Card from './Card'
import TaskCard from './TaskCard'
import css from '../index.css?raw'
import { taskView } from '../test/api'
import type { Card as CardT, TaskView } from '../types'

// A goal written to the standard: one short sentence (a task's goal is capped at 100 characters).
const GOAL = 'Shoppers keep what they typed when a payment fails, so fewer of them give up at the card step.'

const epic: CardT = {
  id: 1, key: 'DEMO-E1', title: 'Epic', goal: GOAL, project_key: 'DEMO', column: 'todo',
  stage: 'build', progress: { done: 2, total: 4 }, owner: null,
  waiting_on: 'agent:builder', waiting_since: 1000, stalled: false, flags: [], review_owner: null,
}

beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }))
afterEach(() => { cleanup(); vi.useRealTimers(); window.location.hash = '' })

const showEpic = () => render(<Card card={epic} nowSeconds={2000} onMove={() => {}} />)
const showTask = () => render(<TaskCard task={taskView(7, 'review', { goal: GOAL }) as TaskView} nowSeconds={2000}
  draggable={false} epicTitle={null} />)

it('test_card_goals_show_up_to_three_lines', () => {
  // One rule for both board cards: 3 lines, and no epic override cutting it back to 1.
  expect(css).toMatch(/\.task-card \.goal \{[^}]*-webkit-line-clamp: 3;[^}]*line-clamp: 3;/)
  expect(css).not.toMatch(/\.task-card\.epic-card \.goal\s*\{[^}]*line-clamp/)
})

it('test_hover_shows_the_whole_goal', () => {
  for (const view of [showEpic, showTask]) {
    const { container, unmount } = view()
    expect(container.querySelector('.goal')!.getAttribute('title')).toBe(GOAL)
    unmount()
  }
})

it('test_long_press_opens_the_whole_goal_without_opening_the_card', () => {
  for (const [view, hash] of [[showEpic, ''], [showTask, '']] as const) {
    const { container, unmount } = view()
    const g = container.querySelector('.goal') as HTMLElement
    expect(g.classList.contains('open')).toBe(false)
    fireEvent.pointerDown(g, { pointerType: 'touch', clientX: 10, clientY: 10 })
    act(() => { vi.advanceTimersByTime(600) })
    fireEvent.pointerUp(g, { pointerType: 'touch' })
    expect(g.classList.contains('open')).toBe(true)
    // The click that ends the long press does not open the card.
    fireEvent.click(g)
    expect(window.location.hash).toBe(hash)
    // A second long press folds it again.
    fireEvent.pointerDown(g, { pointerType: 'touch', clientX: 10, clientY: 10 })
    act(() => { vi.advanceTimersByTime(600) })
    fireEvent.pointerUp(g, { pointerType: 'touch' })
    expect(g.classList.contains('open')).toBe(false)
    unmount()
  }
  expect(css).toMatch(/\.task-card \.goal\.open \{[^}]*-webkit-line-clamp: unset/)
})

it('test_a_short_tap_still_opens_the_card', () => {
  const { container } = showEpic()
  const g = container.querySelector('.goal') as HTMLElement
  fireEvent.pointerDown(g, { pointerType: 'touch', clientX: 10, clientY: 10 })
  act(() => { vi.advanceTimersByTime(100) })
  fireEvent.pointerUp(g, { pointerType: 'touch' })
  fireEvent.click(g)
  expect(g.classList.contains('open')).toBe(false)
  expect(window.location.hash).toBe('#/epic/DEMO-E1')
})

it('test_scrolling_past_a_card_does_not_open_its_goal', () => {
  const { container } = showTask()
  const g = container.querySelector('.goal') as HTMLElement
  fireEvent.pointerDown(g, { pointerType: 'touch', clientX: 10, clientY: 10 })
  fireEvent.pointerMove(g, { pointerType: 'touch', clientX: 10, clientY: 40 })
  act(() => { vi.advanceTimersByTime(600) })
  expect(g.classList.contains('open')).toBe(false)
})
