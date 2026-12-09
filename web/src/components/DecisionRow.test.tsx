import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import DecisionRow from './DecisionRow'
import { DECISIONS_HEADING, DECISION_OPEN_MANY, DECISION_OPEN_ONE } from '../decisionCopy'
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
  expect(screen.getByText('picked: a) yes').className).toBe('picked')
  expect(screen.getByText('b) no')).toBeTruthy()
  expect(screen.getByText('Yes, ship it.')).toBeTruthy()
  expect(screen.getByText('human:owner · via telegram')).toBeTruthy()
  expect(screen.getByText('target: thread')).toBeTruthy()
  expect(screen.getByText('outcome: PR merged')).toBeTruthy()
  expect(screen.getByText('Linked to DEMO-1')).toBeTruthy()
  expect(container.querySelectorAll('.trail li')).toHaveLength(1)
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
