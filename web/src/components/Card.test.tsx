import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import Card from './Card'
import { formatAge, parkedText } from '../format'
import type { Card as CardT } from '../types'
import css from '../index.css?raw'

const base: CardT = {
  id: 1, key: 'DEMO-E1', title: 'Epic', goal: null, project_key: 'DEMO', column: 'todo',
  stage: 'build', progress: { done: 2, total: 4 }, owner: null,
  waiting_on: 'agent:builder', waiting_since: 1000, stalled: false, flags: [], review_owner: null,
}
afterEach(cleanup)
const show = (c: Partial<CardT>) =>
  render(<Card card={{ ...base, ...c }} nowSeconds={1000 + 3 * 3600 + 5} onMove={() => {}} />)

it('test_human_wait_reads_you_with_age', () => {
  const { container } = show({ waiting_on: 'human:owner' })
  const w = container.querySelector('.wait-human')!
  expect(w.textContent).toBe('you · 3h')
})

it('test_agent_wait_names_the_agent_in_teal_class', () => {
  const { container } = show({ waiting_on: 'agent:builder' })
  expect(container.querySelector('.wait-agent')!.textContent).toBe('builder · 3h')
  expect(container.querySelector('.wait-human')).toBeNull()
})

it('test_source_wait_class', () => {
  const { container } = show({ waiting_on: 'source:CI' })
  expect(container.querySelector('.wait-source')!.textContent).toBe('CI · 3h')
})

it('test_backlog_epic_card_parked_text', () => {
  const { container } = show({ column: 'backlog', waiting_on: 'human:owner', progress: { done: 0, total: 0 } })
  expect(container.querySelector('.wait-parked')!.textContent).toBe('parked <1 d')
  expect(container.querySelector('.wait-human')).toBeNull()
  expect(container.querySelector('.pb')).toBeNull()
})

it('test_stalled_class_and_red_age', () => {
  const { container } = show({ stalled: true, waiting_on: 'human:owner' })
  expect(container.querySelector('.card.stalled')).not.toBeNull()
  expect(container.querySelector('.wait-human .stl')!.textContent).toBe('3h')
  cleanup()
  const r = show({ stalled: false })
  expect(r.container.querySelector('.card.stalled')).toBeNull()
})

it('test_flag_pills_with_blocked_in_red', () => {
  const { container } = show({ flags: ['awaiting_approval', 'awaiting_confirmation', 'blocked_needs_input', 'blocked', 'merged_not_live'], review_owner: 'human' })
  for (const t of ['awaiting your approval', 'awaiting your confirmation', 'blocked: needs your input', 'blocked', 'merged, not live', 'review · you'])
    expect(screen.getByText(t).classList.contains('flag')).toBe(true)
  expect(container.querySelector('.flag-blocked_needs_input.flag-red')).not.toBeNull()
  expect(container.querySelector('.flag-blocked.flag-red')).not.toBeNull()
  expect(container.querySelector('.flag-awaiting_approval.flag-red')).toBeNull()
})

it('test_first_line_key_stage_project_and_progress', () => {
  const { container } = show({})
  expect(container.querySelector('.top .key')!.textContent).toBe('DEMO-E1')
  expect(container.querySelector('.top .lbl')!.textContent).toBe('build')
  expect(container.querySelector('.top .pbadge')!.textContent).toBe('D')
  expect(screen.getByText('2/4')).toBeTruthy()
  expect((container.querySelector('.pb i') as HTMLElement).style.width).toBe('50%')
})

it('test_title_links_to_epic_detail', () => {
  show({ key: 'DEMO-E1', title: 'Linked epic' })
  const a = screen.getByText('Linked epic').closest('a')!
  expect(a.getAttribute('href')).toBe('#/epic/DEMO-E1')
})

it('test_format_age', () => {
  expect(formatAge(30)).toBe('now')
  expect(formatAge(25 * 60)).toBe('25m')
  expect(formatAge(26 * 3600)).toBe('26h')
  expect(formatAge(48 * 3600)).toBe('2d')
})

it('test_card_shows_goal_as_one_line_under_title', () => {
  const { container } = show({ goal: 'Ship the thing. '.repeat(120) })
  const g = container.querySelector('.goal')!
  expect(g.textContent).toContain('Ship the thing.')
  expect(g.tagName).toBe('P')
  // Under the title, before the progress bar.
  expect(g.previousElementSibling!.className).toBe('ti')
  expect(g.nextElementSibling!.className).toBe('pb')
  expect(container.querySelector('.desc')).toBeNull()
  // The epic override of the task-card two-line clamp is in the real stylesheet.
  expect(css).toMatch(/\.task-card\.epic-card \.goal\s*\{[^}]*-webkit-line-clamp:\s*1;[^}]*line-clamp:\s*1/)
})

it('test_card_without_goal_has_no_goal_line', () => {
  const { container } = show({ goal: null })
  expect(container.querySelector('.goal')).toBeNull()
  expect(container.textContent).not.toContain('null')
})

it('test_epic_card_uses_task_card_shape_and_project_edge', () => {
  const { container } = show({ project_key: 'DEMO' })
  const art = container.querySelector('article')!
  expect(art.classList.contains('task-card')).toBe(true)
  expect(art.classList.contains('epic-card')).toBe(true)
  expect(art.style.getPropertyValue('--pb')).not.toBe('')
})

it('test_amber_on_you_tag_only_when_waiting_on_owner', () => {
  const { container } = show({ waiting_on: 'human:owner' })
  expect(container.querySelector('.foot .flag-you')!.textContent).toBe('On you')
  cleanup()
  const agent = show({ waiting_on: 'agent:builder' })
  expect(agent.container.querySelector('.flag-you')).toBeNull()
  cleanup()
  expect(show({ waiting_on: 'source:CI' }).container.querySelector('.flag-you')).toBeNull()
})

it('test_backlog_parked_is_grey_never_amber_or_red', () => {
  const { container } = show({ column: 'backlog', waiting_on: 'human:owner', stalled: true, progress: { done: 0, total: 0 } })
  expect(container.querySelector('.flag-you')).toBeNull()
  expect(container.querySelector('.card.stalled')).toBeNull()
  expect(container.querySelector('.epic-card.stalled')).toBeNull()
  expect(container.querySelector('.wait-parked')!.textContent).toBe('parked <1 d')
  cleanup()
  // A project whose badge hash is red must not get a red edge unless the epic is stalled.
  const ab = show({ project_key: 'AB', column: 'backlog', stalled: false })
  const edge = (ab.container.querySelector('article') as HTMLElement).style.getPropertyValue('--pb')
  expect(edge).not.toBe('')
  expect(edge.toLowerCase()).not.toBe('#ef4444')
  expect(edge).not.toContain('--red')
})

it('test_progress_reads_done_of_total', () => {
  const { container } = show({ progress: { done: 3, total: 5 } })
  expect(container.querySelector('.w span')!.textContent).toBe('3/5')
  expect((container.querySelector('.pb i') as HTMLElement).style.width).toBe('60%')
  cleanup()
  const empty = show({ column: 'backlog', progress: { done: 0, total: 0 } })
  expect(empty.container.querySelector('.w span')!.textContent).toBe('0/0')
  expect(empty.container.querySelector('.pb')).toBeNull()
})

it('test_done_epic_with_retained_human_wait_has_no_on_you_tag', () => {
  const { container } = show({ column: 'done', waiting_on: 'human:owner' })
  expect(container.querySelector('.wait-done')!.textContent).toBe('done 3h')
  expect(container.querySelector('.flag-you')).toBeNull()
})

it('test_owner_shows_initials_and_name_in_foot', () => {
  const { container } = show({ owner: 'jo.doe' })
  expect(container.querySelector('.foot .av')!.textContent).toBe('JD')
  expect(container.querySelector('.foot .own')!.textContent).toBe('jo.doe')
  cleanup()
  const wide = show({ owner: '𠮷田 太郎' })
  expect(wide.container.querySelector('.foot .av')!.textContent).toBe('𠮷太')
})

it('test_parked_text_pinned', () => {
  expect(parkedText(0, 3 * 3600)).toBe('parked <1 d')
  expect(parkedText(0, 21 * 86400)).toBe('parked 21 d')
  expect(parkedText(0, 86400)).toBe('parked 1 d')
})

it('test_card_shows_the_open_decision_marker', () => {
  const one = show({ decisions_open: 1 })
  expect(one.container.querySelector('.decisions-open')!.textContent).toBe('1 decision open')
  cleanup()
  const two = show({ decisions_open: 2 })
  expect(two.container.querySelector('.decisions-open')!.textContent).toBe('2 decisions open')
  cleanup()
  expect(show({ decisions_open: 0 }).container.querySelector('.decisions-open')).toBeNull()
})
