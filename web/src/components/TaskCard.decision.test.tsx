import { cleanup, render } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import TaskCard from './TaskCard'
import { taskView } from '../test/api'
import type { TaskView } from '../types'
import css from '../index.css?raw'

// A task with an open decision for the owner waits on him (GitHub issue #35): the card says so, with the question in
// view, instead of the agent's name. The Worker decides it (`decision_ask`, `waits_on_you`); answered, the card reads
// as before.
afterEach(() => { cleanup() })

const NOW = 1_800_000_000
const ASKED = { reply_code: 'D-7', question: 'Approve the part 3 spec with my three picks?', asked_at: NOW - 4 * 60, open: 1 }
const show = (extra: Record<string, unknown>) => render(
  <TaskCard task={taskView(7, 'in_progress', { waiting_on: 'agent:builder', waiting_since: NOW - 3600, ...extra }) as TaskView}
    nowSeconds={NOW} draggable={false} />)

it('test_open_decision_card_waits_on_you_with_the_question', () => {
  const { container } = show({ decision_ask: ASKED, waits_on_you: true, decisions_open: 1 })
  expect(container.querySelector('.w')!.textContent).toBe('you · 4m')
  expect(container.querySelector('.wait-agent')).toBeNull()
  expect(container.querySelector('.flag-you')!.textContent).toBe('On you')
  const ask = container.querySelector('.dec-ask')!
  expect(ask.querySelector('.dec-code')!.textContent).toBe('D-7')
  expect(ask.querySelector('.dec-q')!.textContent).toBe('Approve the part 3 spec with my three picks?')
  expect(ask.querySelector('.dec-more')).toBeNull()
  // The question takes the place of the count line.
  expect(container.querySelector('.decisions-open')).toBeNull()
})

it('test_more_open_decisions_are_counted_before_the_question', () => {
  const { container } = show({ decision_ask: { ...ASKED, open: 23 }, waits_on_you: true, decisions_open: 23 })
  const ask = container.querySelector('.dec-ask')!
  expect(ask.querySelector('.dec-more')!.textContent).toBe('+22 more')
  expect(ask.firstElementChild!.textContent).toBe('D-7')
})

it('test_a_scheduled_wait_gives_way_to_the_decision', () => {
  const { container } = show({ decision_ask: ASKED, waits_on_you: true,
    wait: { what: 'CI on #459', until: NOW + 3600, event: null, state: 'booked' } })
  expect(container.querySelector('.wait-sched')).toBeNull()
  expect(container.querySelector('.w')!.textContent).toBe('you · 4m')
})

it('test_blocked_on_his_input_says_needs_you_once', () => {
  // The Worker drops `blocked` when the only block is his input; the label that stays reads "needs you", not red.
  const { container } = show({ flags: ['blocked_needs_input'], waits_on_you: true, needs_input: [] })
  const chips = [...container.querySelectorAll('.foot .flag')].map((f) => f.textContent)
  expect(chips).toEqual(['On you', 'needs you'])
  expect(container.querySelector('.flag-blocked_needs_input')!.classList.contains('flag-red')).toBe(false)
  expect(container.textContent).not.toMatch(/blocked/)
})

it('test_the_list_under_needs_you_is_not_red_either', () => {
  expect(css).toContain('.needs-input li { padding-left: 8px; border-left: 2px solid var(--line);')
})

it('test_blocked_on_something_else_stays_blocked_and_red', () => {
  const { container } = show({ flags: ['blocked'] })
  const chip = container.querySelector('.foot .flag-blocked')!
  expect(chip.textContent).toBe('blocked')
  expect(chip.classList.contains('flag-red')).toBe(true)
})

it('test_answered_the_card_reads_as_before', () => {
  const { container } = show({ waits_on_you: false, decisions_open: 1 })
  expect(container.querySelector('.wait-agent')!.textContent).toBe('builder · 1h')
  expect(container.querySelector('.dec-ask')).toBeNull()
  expect(container.querySelector('.flag-you')).toBeNull()
  expect(container.querySelector('.decisions-open')!.textContent).toBe('1 decision open')
})
