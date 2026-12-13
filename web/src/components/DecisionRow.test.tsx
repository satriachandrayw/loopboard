import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import DecisionRow from './DecisionRow'
import { ANSWER_DELIVERY, DECISIONS_HEADING, DECISION_OPEN_MANY, DECISION_OPEN_ONE } from '../decisionCopy'
import type { Decision } from '../types'

afterEach(cleanup)

const decision: Decision = {
  id: 1, reply_code: 'D-1', question: 'Ship the demo on Friday?', status: 'answered', task_key: 'DEMO-1',
  options: ['a) yes', 'b) no'], pick: 'a', target: 'thread', answer: 'Yes, ship it.', answered_by: 'human:owner',
  answered_via: 'telegram', answered_at: 1000, outcome_evidence: 'PR merged', link_note: 'Linked to DEMO-1',
  trail: [{ at: 900, actor: 'owner', kind: 'answered' }],
}

it('test_decision_row_renders_each_field', () => {
  const { container } = render(<DecisionRow decision={decision} />)
  expect(screen.getByText('D-1')).toBeTruthy()
  expect(screen.getByText('Ship the demo on Friday?')).toBeTruthy()
  expect(screen.getByText('answered')).toBeTruthy()
  const yes = screen.getByText('a) yes').closest('li')!
  expect(yes.querySelector('.rec-tag')!.textContent).toBe('Recommended')
  expect(container.textContent).not.toContain('picked')
  expect(screen.getByText('b) no')).toBeTruthy()
  expect(screen.getByText('Yes, ship it.')).toBeTruthy()
  expect(screen.getByText('human:owner · via telegram')).toBeTruthy()
  expect(screen.getByText('target: thread')).toBeTruthy()
  expect(screen.getByText('outcome: PR merged')).toBeTruthy()
  expect(screen.getByText('Linked to DEMO-1')).toBeTruthy()
  expect(container.querySelectorAll('.trail li')).toHaveLength(1)
})

// An answered row shows both: the agent's pick and what he chose, so going against the pick is plain to see.
const tagsOf = (c: HTMLElement) => Array.from(c.querySelectorAll('.options li')).map((li) =>
  Array.from(li.querySelectorAll('.rec-tag, .ans-tag')).map((t) => t.textContent).join(' + '))

it('test_answered_row_tags_his_answer_apart_from_the_agents_pick', () => {
  const d = { ...decision, options: ['a) CSV', 'b) JSON', 'c) Both'], pick: 'b', answer: 'a) CSV' }
  const { container } = render(<DecisionRow decision={d} />)
  expect(tagsOf(container)).toEqual(['Your answer', 'Recommended', ''])
})

it('test_answer_on_the_pick_carries_both_tags', () => {
  const d = { ...decision, options: ['a) CSV', 'b) JSON'], pick: 'b', answer: 'b) JSON' }
  const { container } = render(<DecisionRow decision={d} />)
  expect(tagsOf(container)).toEqual(['', 'Recommended + Your answer'])
})

it('test_no_answer_tag_for_own_words_an_open_row_or_an_agents_answer', () => {
  for (const extra of [
    { answer: 'neither: ship both formats' },
    { status: 'open' as const, answer: null },
    { answer: 'a) yes', answered_by: 'agent:bot' },
  ]) {
    const { container } = render(<DecisionRow decision={{ ...decision, ...extra }} />)
    expect(container.querySelector('.ans-tag')).toBeNull()
    cleanup()
  }
})

it('test_decision_row_compact_hides_the_trail', () => {
  const { container } = render(<DecisionRow decision={decision} compact />)
  expect(container.querySelector('.trail')).toBeNull()
})

it('test_decision_row_has_no interactive control', () => {
  const { container } = render(<DecisionRow decision={{ ...decision, status: 'open', pick: null, answer: null }} />)
  expect(container.querySelectorAll('button, input, textarea, select, a, [role="button"]')).toHaveLength(0)
})

it('test_decision_copy_is_pinned', () => {
  expect(DECISIONS_HEADING).toBe('Decisions')
  expect(DECISION_OPEN_ONE).toBe('1 decision open')
  expect(DECISION_OPEN_MANY).toBe('{n} decisions open')
})

// An answer given in Loopboard says whether it reached the agent that asked.
const lbAnswered: Decision = { ...decision, answered_via: 'loopboard', delivered_at: null }

it('test_decision_row_says_an_answer_waits_for_the_agent', () => {
  const { container } = render(<DecisionRow decision={lbAnswered} />)
  expect(container.querySelector('.delivery')!.textContent).toBe('answered, waiting for the agent')
  expect(ANSWER_DELIVERY.waiting).toBe('answered, waiting for the agent')
})

it('test_decision_row_says_when_an_answer_was_delivered', () => {
  const { container } = render(<DecisionRow decision={{ ...lbAnswered, status: 'picked_up', delivered_at: 0 }} />)
  expect(container.querySelector('.delivery')!.textContent).toBe('answered, delivered at 1 Jan 1970, 07:00 WIB')
})

it('test_decision_row_has_no_delivery_line_where_it_does_not_apply', () => {
  for (const d of [
    { ...lbAnswered, answered_via: 'telegram' as const }, // Telegram answers are forwarded at once
    { ...lbAnswered, status: 'done' as const, delivered_at: 5 },
    { ...lbAnswered, status: 'open' as const },
    { ...decision, answered_via: 'loopboard' as const }, // an older server without delivered_at
  ]) {
    const { container } = render(<DecisionRow decision={d} />)
    expect(container.querySelector('.delivery')).toBeNull()
    cleanup()
  }
})

it('test_decision_row_says_an_answer_came_too_late', () => {
  const { container } = render(<DecisionRow decision={{ ...lbAnswered, too_late_at: 5 }} />)
  expect(container.querySelector('.delivery')!.textContent).toBe(ANSWER_DELIVERY.tooLate)
  expect(ANSWER_DELIVERY.tooLate).toBe('answered, arrived too late: the agent had already closed this question')
})
