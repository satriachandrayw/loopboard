import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it } from 'vitest'
import TaskCard from './TaskCard'
import css from '../index.css?raw'
import { taskView } from '../test/api'
import type { TaskView } from '../types'

afterEach(() => { cleanup(); window.location.hash = '' })

const NOW = 100 * 3600
const show = (extra: Record<string, unknown> = {}, opts: { draggable?: boolean; epicTitle?: string | null } = {}) =>
  render(<TaskCard task={taskView(7, 'review', extra) as TaskView} nowSeconds={NOW}
    draggable={opts.draggable ?? false} epicTitle={opts.epicTitle} />)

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

it('test_at_most_two_labels_then_a_plus_count', () => {
  const two = show({ labels: ['api', 'web'] })
  expect([...two.container.querySelectorAll('.lbl-soft')].map((e) => e.textContent)).toEqual(['api', 'web'])
  cleanup()
  const four = show({ labels: ['api', 'docs', 'ui', 'web'] })
  expect([...four.container.querySelectorAll('.lbl-soft')].map((e) => e.textContent)).toEqual(['api', 'docs', '+2'])
  cleanup()
  expect(show({ labels: [] }).container.querySelector('.lbl-soft')).toBeNull()
})

it('test_priority_icons_high_and_low_only', () => {
  const medium = show({ priority: 'medium' })
  expect(medium.container.querySelector('.picon')).toBeNull()
  cleanup()
  const high = show({ priority: 'high' })
  expect(high.container.querySelector('.picon')!.className).toContain('high')
  expect(high.container.querySelector('.picon svg')).not.toBeNull()
  cleanup()
  const low = show({ priority: 'low' })
  expect(low.container.querySelector('.picon')!.className).toContain('low')
  expect(low.container.querySelector('.picon svg')).not.toBeNull()
})

it('test_type_icons_are_coloured_per_type', () => {
  const task = show({ type: 'task' })
  expect(task.container.querySelector('.ticon svg')).not.toBeNull()
  expect(task.container.querySelector('.ticon')!.className).not.toContain('bug')
  // The type word stays in the DOM for the accessible name and is hidden by CSS.
  expect(screen.getByText('task').className).toContain('typ')
  cleanup()
  expect(show({ type: 'bug' }).container.querySelector('.ticon.bug svg')).not.toBeNull()
})

it('test_epic_chip_needs_the_epic_title_from_the_lane', () => {
  const withTitle = show({ epic_key: 'DEMO-E1' }, { epicTitle: 'First epic' })
  const chip = withTitle.container.querySelector('.echip')!
  expect(chip.querySelector('.ekey')!.textContent).toBe('E1')
  expect(chip.querySelector('.etitle')!.textContent).toBe('First epic')
  cleanup()
  expect(show({ epic_key: 'DEMO-E1' }, { epicTitle: null }).container.querySelector('.echip')).toBeNull()
})

it('test_project_badge_has_the_project_letter', () => {
  const { container } = show({ project_key: 'DEMO' })
  const badge = container.querySelector<HTMLElement>('.pbadge')!
  expect(badge.textContent).toBe('D')
  expect(badge.style.background).not.toBe('')
})

it('test_owner_avatar_and_name', () => {
  const { container } = show({ owner: 'coder' })
  expect(container.querySelector('.av')!.textContent).toBe('CO')
  expect(container.querySelector('.own')!.textContent).toBe('coder')
  cleanup()
  expect(show({ owner: 'jo.doe' }).container.querySelector('.av')!.textContent).toBe('JD')
})

it('test_on_you_and_stalled_flags_only_when_set', () => {
  const plain = show({ waiting_on: 'agent:coder', stalled: false, flags: [] })
  expect(plain.container.querySelector('.flag-you')).toBeNull()
  expect(plain.container.querySelector('.flag-stalled')).toBeNull()
  cleanup()
  const you = show({ waiting_on: 'human:owner', stalled: true, waiting_since: NOW - 86400 })
  expect(you.container.querySelector('.flag-you')!.textContent).toBe('On you')
  expect(you.container.querySelector('.flag-stalled')!.textContent).toBe('Stalled')
})

it('test_card_sizes_and_amber_rule_in_the_stylesheet', () => {
  // jsdom does not lay the stylesheet out, so check the rules the browser applies.
  expect(css).toMatch(/\.task-card \.ti \{[^}]*font-size: 14px[^}]*font-weight: 500/)
  expect(css).toMatch(/\.task-card \.key \{[^}]*12px[^}]*monospace/)
  expect(css).toMatch(/\.task-card \.goal \{[^}]*font-size: 12\.5px/)
  // Amber stays on the one `On you` flag; no label or chip rule may reach for it.
  expect(css).not.toMatch(/\.task-card \.(echip|lbl-soft|pbadge|ticon|picon|av)[^}]*var\(--you\)/)
})

it('test_card_keeps_drag_click_keyboard_and_title_link', async () => {
  const { container } = show({}, { draggable: true })
  const article = container.querySelector('article')!
  expect(article.getAttribute('draggable')).toBe('true')
  const title = screen.getByRole('link', { name: 'Task 7' })
  expect(title.getAttribute('href')).toBe('#/task/DEMO-7')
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
