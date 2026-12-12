import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import AnswerBox from './AnswerBox'
import DecisionContext from './DecisionContext'
import DecisionRow from './DecisionRow'
import { resetAnswerFlag } from '../answerFlag'
import { CONTEXT_DRAFTED, CONTEXT_NONE } from '../decisionCopy'
import { stubApi } from '../test/api'
import type { Ask, Decision } from '../types'

beforeEach(() => resetAnswerFlag())
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const CONTEXT = 'The gate is **red** since `76ce2c5`.\n\n- a) ship now: the fix is small\n- b) wait: CI is slow today'

const dec = (extra: Partial<Decision> = {}): Decision => ({
  id: 1, reply_code: 'D-1', question: 'Which format?', status: 'open', task_key: 'DEMO-1', options: ['a) CSV', 'b) JSON'],
  pick: null, target: null, answer: null, answered_by: null, answered_via: null, answered_at: null,
  outcome_evidence: null, seq: 7, context: CONTEXT, context_source: null, context_drafted: false, ...extra,
})

it('renders the context as light Markdown, never as HTML', () => {
  const { container } = render(<DecisionContext decision={dec({ context: `${CONTEXT}\n\n<b>raw</b>` })} />)
  expect(container.querySelector('strong')?.textContent).toBe('red')
  expect(container.querySelector('code')?.textContent).toBe('76ce2c5')
  expect([...container.querySelectorAll('li')].map((li) => li.textContent)).toEqual([
    'a) ship now: the fix is small', 'b) wait: CI is slow today'])
  expect(container.querySelector('b')).toBeNull()
  expect(screen.getByText('<b>raw</b>')).toBeTruthy()
  expect(screen.queryByText(CONTEXT_DRAFTED)).toBeNull()
})

it('a list right under a paragraph line is still a list', () => {
  const { container } = render(<DecisionContext decision={dec({
    context: 'Why: CI is red.\nIt has been red since noon.\n- a) ship: small fix\n- b) wait: CI is slow' })} />)
  const p = container.querySelector('.dctx-body p')!
  expect(p.textContent).toBe('Why: CI is red.It has been red since noon.')
  expect(p.querySelectorAll('br')).toHaveLength(1)
  expect([...container.querySelectorAll('.dctx-body li')].map((li) => li.textContent)).toEqual([
    'a) ship: small fix', 'b) wait: CI is slow'])
})

it('marks a drafted context and shows its source line', () => {
  render(<DecisionContext decision={dec({ context_drafted: true, context_source: 'Ops thread, 12 Dec 10:41' })} />)
  expect(screen.getByText(CONTEXT_DRAFTED)).toBeTruthy()
  expect(screen.getByText(/Ops thread, 12 Dec 10:41/)).toBeTruthy()
})

it('says no context was recorded rather than guessing', () => {
  for (const context of [null, undefined, '   ']) {
    const { container } = render(<DecisionContext decision={dec({ context, context_source: 'x', context_drafted: true })} />)
    expect(container.textContent).toContain(CONTEXT_NONE)
    expect(container.textContent).not.toContain(CONTEXT_DRAFTED)
    cleanup()
  }
})

it('the task page answer box shows the context between the question and the answer controls', async () => {
  stubApi({ '/api/health': { ok: true, principal: 'owner', answer_enabled: true }, 'GET /api/decisions/D-1': dec() })
  const ask: Ask = { ask_kind: 'decide', question: 'Which format?', answer_how: 'Reply in chat.', reply_code: 'D-1',
    auto: false, missing_question: false, decision: dec() }
  const { container } = render(<AnswerBox ask={ask} />)
  const form = await screen.findByRole('button', { name: 'Send answer' })
  const ctx = container.querySelector('.dctx')!
  const q = container.querySelector('.q')!
  expect(q.compareDocumentPosition(ctx) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(ctx.compareDocumentPosition(form) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
})

it('the read-only answer box (desktop detail) shows the context too, and an ask without a decision shows none', async () => {
  const base: Ask = { ask_kind: 'decide', question: 'Which format?', answer_how: null, reply_code: 'D-1', auto: false,
    missing_question: false }
  const { container } = render(<AnswerBox ask={{ ...base, decision: dec() }} controls={false} />)
  expect(container.querySelector('.dctx li')?.textContent).toBe('a) ship now: the fix is small')
  cleanup()
  const none = render(<AnswerBox ask={{ ...base, decision: null }} controls={false} />)
  expect(none.container.querySelector('.dctx')).toBeNull()
})

it('a decision row shows the context of an open decision above its controls, and stays quiet for an old one', () => {
  stubApi({ '/api/health': { ok: true, principal: 'owner', answer_enabled: false } })
  const { container } = render(<DecisionRow decision={dec()} />)
  expect(container.querySelector('.dctx strong')?.textContent).toBe('red')
  cleanup()
  const old = render(<DecisionRow decision={dec({ status: 'answered', context: null })} />)
  expect(old.container.querySelector('.dctx')).toBeNull()
  cleanup()
  const compact = render(<DecisionRow decision={dec()} compact />)
  expect(compact.container.querySelector('.dctx')).toBeNull()
})
