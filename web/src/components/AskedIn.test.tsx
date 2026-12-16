import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import AnswerBox from './AnswerBox'
import AskedIn from './AskedIn'
import DecisionContext from './DecisionContext'
import DecisionRow from './DecisionRow'
import { resetAnswerFlag } from '../answerFlag'
import { askedInText } from '../decisionCopy'
import type { Ask, Decision } from '../types'

beforeEach(() => resetAnswerFlag())
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const dec = (extra: Partial<Decision> = {}): Decision => ({
  id: 1, reply_code: 'D-1', question: 'Which format?', status: 'open', task_key: 'DEMO-1', options: [],
  pick: null, target: null, answer: null, answered_by: null, answered_via: null, answered_at: null,
  outcome_evidence: null, seq: 7, context: null, context_source: null, context_drafted: false, ...extra,
})

it('names the place the owner knows, for each kind', () => {
  expect(askedInText({ kind: 'orca_chat', name: 'Demo board' })).toBe('Asked in the Orca chat “Demo board”')
  expect(askedInText({ kind: 'orca_worker', name: 'Build the export' })).toBe('Asked by the Orca worker “Build the export”')
  expect(askedInText({ kind: 'telegram', name: 'Machine' })).toBe('Asked in the Telegram topic “Machine”')
  expect(askedInText({ kind: 'job', name: 'Nightly drift check' })).toBe('Asked by the job “Nightly drift check”')
  expect(askedInText({ kind: 'orca_chat', name: null })).toBe('Asked in an Orca chat')
  expect(askedInText({ kind: 'orca_worker', name: null })).toBe('Asked by an Orca worker')
  expect(askedInText({ kind: 'telegram', name: null })).toBe('Asked in Telegram')
  expect(askedInText({ kind: 'job', name: null })).toBe('Asked by a scheduled job')
})

it('shows nothing when the place is not known', () => {
  const { container } = render(<AskedIn decision={dec()} />)
  expect(container.textContent).toBe('')
  const { container: c2 } = render(<AskedIn decision={dec({ asked_in: null })} />)
  expect(c2.textContent).toBe('')
})

it('the true source line replaces the old one under a context, and shows without a context', () => {
  render(<DecisionContext decision={dec({
    context: 'Why it is asked.', context_source: 'Asked in Update persona instructions',
    asked_in: { kind: 'orca_chat', name: 'Demo board' },
  })} />)
  expect(screen.getByText('Asked in the Orca chat “Demo board”')).toBeTruthy()
  expect(screen.queryByText(/Update persona instructions/)).toBeNull()
  cleanup()
  render(<DecisionContext decision={dec({ asked_in: { kind: 'telegram', name: 'Machine' } })} />)
  expect(screen.getByText('Asked in the Telegram topic “Machine”')).toBeTruthy()
})

it('an unknown place keeps the old source line under a context', () => {
  render(<DecisionContext decision={dec({ context: 'Why it is asked.', context_source: 'Asked in Ops' })} />)
  expect(screen.getByText('Source: Asked in Ops')).toBeTruthy()
})

it('a closed decision with no context still says where it was asked, once', () => {
  const { container } = render(<DecisionRow decision={dec({
    status: 'answered', answer: 'b', asked_in: { kind: 'job', name: 'Nightly drift check' } })} />)
  expect(within(container).getAllByText('Asked by the job “Nightly drift check”')).toHaveLength(1)
  cleanup()
  const { container: open } = render(<DecisionRow decision={dec({ asked_in: { kind: 'job', name: 'Nightly drift check' } })} />)
  expect(within(open).getAllByText('Asked by the job “Nightly drift check”')).toHaveLength(1)
})

it('the task page question card says where it was asked, even with no context', () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 404 })))
  const ask = {
    kind: 'task', ref: 'DEMO-1', title: 't', question: 'Which format?', reply_code: 'D-1', answer_how: null,
    decision: dec({ asked_in: { kind: 'orca_worker', name: 'Build the export' } }),
  } as unknown as Ask
  const { container } = render(<AnswerBox ask={ask} controls={false} title="Question" />)
  expect(within(container).getAllByText('Asked by the Orca worker “Build the export”')).toHaveLength(1)
})
