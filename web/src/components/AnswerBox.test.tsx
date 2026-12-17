import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import AnswerBox from './AnswerBox'
import { clearToken } from '../token'
import { stubApi } from '../test/api'
import type { Ask, Decision } from '../types'

afterEach(() => { cleanup(); vi.unstubAllGlobals(); clearToken() })

const decision = (context: string | null) => ({ id: 1, reply_code: 'D-7', question: 'Merge it?', status: 'open', task_key: 'DEMO-1',
  options: [], pick: null, target: null, answer: null, answered_by: null, answered_via: null, answered_at: null,
  outcome_evidence: null, context }) as Decision
const ask = (d: Decision): Ask => ({ ask_kind: 'decide', question: 'Merge it?', answer_how: 'Reply to your agent:', reply_code: 'D-7',
  auto: false, missing_question: false, decision: d })

it('test_task_page_card_drops_an_empty_context_but_keeps_a_real_one', () => {
  stubApi({})
  const { rerender } = render(<AnswerBox ask={ask(decision(null))} title="Waiting on you · D-7" />)
  expect(screen.getByRole('region', { name: 'Your answer' }).className).toBe('panel panel-you td-q')
  expect(screen.queryByText('No context recorded')).toBeNull()
  rerender(<AnswerBox ask={ask(decision('Checks passed on PR #453.'))} title="Waiting on you · D-7" />)
  expect(screen.getByText('Checks passed on PR #453.')).toBeTruthy()
  // The plain answer box (Needs you) still says when a decision has no context.
  rerender(<AnswerBox ask={ask(decision(null))} />)
  expect(screen.getByText('No context recorded')).toBeTruthy()
})
