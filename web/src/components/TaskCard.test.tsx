import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import TaskCard, { MarkerLegend } from './TaskCard'
import { taskView } from '../test/api'
import type { TaskView } from '../types'

afterEach(() => { cleanup(); window.location.hash = '' })

const NOW = 100 * 3600
const show = (extra: Record<string, unknown>, draggable = false) =>
  render(<TaskCard task={taskView(7, 'review', extra) as TaskView} nowSeconds={NOW} draggable={draggable} />)

const PRS = { live: 6, merged: 0, you: 1, checks: 1, agent: 0, draft: 0 }
const fact = (c: HTMLElement, name: string) =>
  [...c.querySelectorAll('.card-facts .fact')].find((f) => f.querySelector('dt')!.textContent === name)!.querySelector('dd')!

it('test_card_top_line_dot_only_when_on_you', () => {
  const working = { agent_state: { state: 'working', agent: 'builder', beat_at: NOW - 60, note: null } }
  const his = show({ ...working, waits_on_you: true, waiting_on: 'human:owner' })
  const top = his.container.querySelector('.top')!
  expect(top.querySelector('.key')!.textContent).toBe('DEMO-7')
  expect(top.querySelector('.you-chip i')).not.toBeNull()
  // the chip, then the marker at the right end
  expect([...top.querySelectorAll('.you-chip, .marker')].map((e) => e.textContent)).toEqual(['needs you', 'Working'])
  cleanup()
  const theirs = show(working)
  expect(theirs.container.querySelector('.you-chip')).toBeNull()
  expect(theirs.container.querySelector('.marker.working')!.textContent).toBe('Working')
})

it('test_card_facts_prs_next_last', () => {
  const { container } = show({ pr_counts: PRS, waiting_on: 'agent:builder', next_hint: 'Write the tests', waits_on_you: false,
    links_summary: { github: { count: 8, state: 'live' }, kanban: { count: 1, state: 'running' } },
    last_change: { at: NOW - 3 * 3600, text: 'PR #454 merged' } })
  expect([...container.querySelectorAll('dt')].map((d) => d.textContent)).toEqual(['PRs', 'Next', 'Last'])
  expect(fact(container, 'PRs').textContent).toBe('6/8 live')
  expect([...container.querySelectorAll('.mini-bar .prseg')].map((s) => s.className.split('tone-')[1]))
    .toEqual(['live', 'live', 'live', 'live', 'live', 'live', 'you', 'checks'])
  expect(fact(container, 'Next').textContent).toBe('Builder Write the tests')
  expect(fact(container, 'Next').querySelector('b')!.textContent).toBe('Builder')
  expect(fact(container, 'Last').textContent).toBe('3h · PR #454 merged')
})

it('test_a_long_bar_groups_its_segments_by_state', () => {
  const { container } = show({ pr_counts: { ...PRS, live: 30 } })
  const segs = [...container.querySelectorAll<HTMLElement>('.mini-bar .prseg')]
  expect(segs.map((s) => [s.className, s.style.flexGrow])).toEqual([['prseg tone-live', '30'], ['prseg tone-you', '1'], ['prseg tone-checks', '1']])
  expect(fact(container, 'PRs').textContent).toBe('30/32 live')
})

it('test_card_issue_only_and_no_prs', () => {
  const issue = show({ links_summary: { 'github-issues': { count: 1, state: 'todo' } } })
  expect(fact(issue.container, 'PRs').textContent).toBe('issue only')
  expect(issue.container.querySelector('.prseg')).toBeNull()
  cleanup()
  const none = show({ last_activity_at: NOW - 3600 })
  expect(fact(none.container, 'PRs').textContent).toBe('no PRs')
  expect(fact(none.container, 'Last').textContent).toBe('1h · task updated')
})

it('test_goal_stays_above_facts', () => {
  const { container } = show({ goal: 'Ship the card.' })
  expect([...container.querySelector('article')!.children].map((e) => e.className)).toEqual(['top', 'ti', 'goal', 'card-facts'])
})

it('test_quiet_and_idle_agents_word_the_next_step', () => {
  const quiet = show({ agent_state: { state: 'quiet', agent: 'builder', beat_at: NOW - 2 * 3600 }, waiting_on: 'agent:builder' })
  expect(fact(quiet.container, 'Next').textContent).toBe('Builder may be stuck: no beat for 2 h')
  expect(quiet.container.querySelector('.marker.quiet')!.textContent).toBe('Quiet 2 h')
  cleanup()
  const idle = show({ agent_state: { state: 'not_working', agent: 'builder', beat_at: NOW - 60, idle: true }, waiting_on: 'agent:builder' })
  expect(fact(idle.container, 'Next').textContent).toBe('Builder is idle until its next instruction')
})

it('test_done_card_has_no_marker_and_nothing_next', () => {
  const { container } = render(<TaskCard task={taskView(7, 'done', { waiting_on: null, last_activity_at: NOW - 60,
    agent_state: { state: 'not_working', agent: 'builder', beat_at: NOW - 60 } }) as TaskView} nowSeconds={NOW} draggable={false} />)
  expect(container.querySelector('.marker')).toBeNull()
  expect(fact(container, 'Next').textContent).toBe('Nothing left to do')
})

it('test_stalled_and_blocked_flags', () => {
  const { container } = show({ stalled: true, flags: ['merged_not_live', 'blocked'], last_activity_at: NOW - 3 * 86400 })
  expect(container.querySelector('article')!.className).toContain('stalled')
  expect(container.querySelector('.stl')!.textContent).toBe('3d')
  // merged, not live is the PR bar's and Next's to say
  expect([...container.querySelectorAll('.flag')].map((f) => [f.textContent, f.classList.contains('flag-red')])).toEqual([['Stalled', true], ['blocked', true]])
})

it('test_card_asks_what_the_label_stands_for', () => {
  const { container } = show({ flags: ['blocked_needs_input'], waits_on_you: true, needs_input: [{ task_key: 'DEMO-7', kind: 'input',
    text: 'Which bucket should the logs go to?', source: 'orca', ref: null, url: null }] })
  expect(fact(container, 'Next').textContent).toBe('You Which bucket should the logs go to?')
})

it('test_a_question_that_is_the_title_is_not_said_twice', () => {
  const { container } = show({ summary: 'Which bucket?', flags: ['blocked_needs_input'], waits_on_you: true, needs_input: [{ task_key: 'DEMO-7',
    kind: 'input', text: 'Which bucket?', source: 'asks', ref: null, url: null }] })
  expect(fact(container, 'Next').textContent).toBe('You answer its question')
})

it('test_board_legend', () => {
  const { container } = render(<MarkerLegend />)
  expect([...container.querySelectorAll('.board-legend > span')].map((e) => e.textContent)).toEqual(['Working: a beat in the last hour',
    'Quiet: running, no beat for over an hour', 'Not working: the agent stopped', 'Waiting: nothing runs until a date or an event', 'No marker: no agent linked'])
})

it('test_parked_task_card_has_no_stall_style', () => {
  const { container } = show({ parked: true, stalled: false, waiting_since: NOW - 21 * 86400 })
  expect(container.querySelector('.card.stalled')).toBeNull()
  expect(container.querySelector('.stl')).toBeNull()
  expect(screen.getByText('parked 21 d')).toBeTruthy()
})
