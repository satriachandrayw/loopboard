import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it } from 'vitest'
import TaskCard from './TaskCard'
import css from '../index.css?raw'
import { taskView } from '../test/api'
import type { TaskView } from '../types'

afterEach(() => { cleanup(); window.location.hash = '' })

const NOW = 100 * 3600
const show = (extra: Record<string, unknown> = {}, opts: { draggable?: boolean } = {}) =>
  render(<TaskCard task={taskView(7, 'review', extra) as TaskView} nowSeconds={NOW}
    draggable={opts.draggable ?? false} />)

it('test_goal_line_shown_only_when_set', () => {
  const withGoal = show({ goal: 'Ship the redesigned card.' })
  expect(withGoal.container.querySelector('.goal')!.textContent).toBe('Ship the redesigned card.')
  cleanup()
  expect(show({ goal: '   ' }).container.querySelector('.goal')).toBeNull()
  cleanup()
  expect(show({ goal: null }).container.querySelector('.goal')).toBeNull()
})

it('test_goal_is_never_taken_from_the_description', () => {
  const { container } = show({ goal: null, description: 'The description is not a goal.' })
  expect(container.querySelector('.goal')).toBeNull()
  expect(container.textContent).not.toContain('The description is not a goal.')
})

it('test_needs_you_chip_and_stalled_flag_only_when_set', () => {
  const plain = show({ waiting_on: 'agent:coder', stalled: false, flags: [] })
  expect(plain.container.querySelector('.you-chip')).toBeNull()
  expect(plain.container.querySelector('.flag-stalled')).toBeNull()
  cleanup()
  const you = show({ waiting_on: 'human:owner', stalled: true, waiting_since: NOW - 86400 })
  expect(you.container.querySelector('.top .you-chip')!.textContent).toBe('needs you')
  expect(you.container.querySelector('.flag-stalled')!.textContent).toBe('Stalled')
})

it('test_card_sizes_and_amber_rule_in_the_stylesheet', () => {
  // jsdom does not lay the stylesheet out, so check the rules the browser applies.
  expect(css).toMatch(/\.task-card \.ti \{[^}]*font-size: 14px[^}]*font-weight: 500/)
  expect(css).toMatch(/\.task-card \.key \{[^}]*12px[^}]*monospace/)
  expect(css).toMatch(/\.task-card \.goal \{[^}]*font-size: 12\.5px/)
  // Amber on a card is only the needs you chip and the You of Next.
  const amber = [...css.matchAll(/^([^{}\n]*(?:f-card|you-chip|card-facts|fact|next-)[^{}\n]*)\{[^}]*var\(--you\)/gm)].map((m) => m[1].trim())
  expect(amber).toEqual(['.you-chip', '.you-chip i', '.next-you b'])
})

it('test_card_keeps_drag_click_keyboard_and_title_link', async () => {
  const { container } = show({}, { draggable: true })
  const article = container.querySelector('article')!
  expect(article.getAttribute('draggable')).toBe('true')
  const title = screen.getByRole('link', { name: 'Task 7' })
  expect(title.getAttribute('href')).toBe('#/task/DEMO-7/task-7')
  await userEvent.click(article)
  expect(window.location.hash).toBe('#/task/DEMO-7')
  title.focus()
  expect(document.activeElement).toBe(title)
})

it('test_card_drag_start_carries_the_key_and_column', () => {
  const carried: Record<string, string> = {}
  const dataTransfer = { setData: (k: string, v: string) => { carried[k] = v } }
  const { container } = show({ status: 'review' }, { draggable: true })
  fireEvent.dragStart(container.querySelector('article')!, { dataTransfer })
  expect(carried['text/plain']).toBe('DEMO-7')
  expect(carried['application/x-loopboard-task']).toBe('review')
})

// He reads on a phone and an iPad, where no hover shows a cut line: Next wraps to 2 lines, then an ellipsis.
it('test_next_wraps_to_two_lines_and_keeps_its_tooltip', () => {
  const text = 'Which bucket should the nightly logs go to, the shared one or a new one for this app?'
  const { container } = show({ flags: ['blocked_needs_input'], waits_on_you: true,
    needs_input: [{ task_key: 'DEMO-7', kind: 'input', text, source: 'orca', ref: null, url: null }] })
  const next = container.querySelectorAll('.card-facts dd')[1].firstElementChild!
  expect(next.className).toBe('fact-next next-you')
  expect(next.getAttribute('title')).toBe(text)
  // a scheduled wait's text too; its next check stays on its own line, never cut
  const rule = /^\.fact-next, \.card-facts \.wait-what \{([^}]*)\}/m.exec(css)![1]
  expect(rule).toMatch(/-webkit-line-clamp: 2; line-clamp: 2;/)
  expect(rule).toMatch(/white-space: normal/)
  expect(rule).toMatch(/overflow-wrap: anywhere/)
})
