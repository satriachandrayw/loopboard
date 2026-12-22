import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NeedsYou, { NEEDS_PAGE } from './NeedsYou'
import { resetAnswerFlag } from '../answerFlag'
import { clearToken } from '../token'
import { mockWidth, needsRow, openRow, stubApi, urls } from '../test/api'

// Needs you reads one page of rows, each with its decision inline, so no card fetches its decision by code.
const ON = { '/api/health': { answer_enabled: true } }
const OPEN = { id: 1, reply_code: 'DEMO-1', question: 'Which format?', status: 'open', task_key: 'DEMO-1',
  options: ['a) CSV', 'b) JSON'], pick: null, target: null, answer: null, answered_by: null, answered_via: null,
  answered_at: null, outcome_evidence: null, seq: 7 }
const decideRow = needsRow('DEMO-1', 'decide', { decision: OPEN })
const MANY = Array.from({ length: NEEDS_PAGE + 5 }, (_, i) =>
  needsRow(`DEMO-${i + 1}`, 'review', { reply_code: null, id: i + 1 }))

beforeEach(() => { clearToken(); resetAnswerFlag() })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const decisionCalls = (f: ReturnType<typeof stubApi>) => urls(f).filter((u) => u.startsWith('/api/decisions/'))

it('test_inline_decisions_need_no_per_card_read', async () => {
  mockWidth(390)
  const f = stubApi({ '/api/needs-you': [decideRow], ...ON })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  openRow(li)
  expect(await within(li).findByRole('form', { name: /answer/i })).toBeTruthy()
  expect(decisionCalls(f)).toEqual([])
})

it('test_card_without_inline_decision_shows_copy_fallback', async () => {
  mockWidth(390)
  const f = stubApi({ '/api/needs-you': [needsRow('DEMO-2', 'decide', { decision: null })], ...ON })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-2')).closest('li')!
  openRow(li)
  await waitFor(() => expect(li.querySelector('.how')).not.toBeNull())
  expect(within(li).queryByRole('form', { name: /answer/i })).toBeNull()
  expect(decisionCalls(f)).toEqual([])
})

it('test_show_more_loads_next_page', async () => {
  mockWidth(390)
  const f = stubApi({ '/api/needs-you': MANY, ...ON })
  render(<NeedsYou />)
  await screen.findByText(`Title DEMO-${NEEDS_PAGE}`)
  expect(screen.queryByText(`Title DEMO-${NEEDS_PAGE + 1}`)).toBeNull()
  const more = await screen.findByRole('button', { name: `Show 5 more` })
  await userEvent.setup().click(more)
  expect(await screen.findByText(`Title DEMO-${NEEDS_PAGE + 1}`)).toBeTruthy()
  expect(urls(f)).toContain(`/api/needs-you?limit=${NEEDS_PAGE}&offset=${NEEDS_PAGE}`)
  expect(screen.queryByRole('button', { name: /Show .* more/ })).toBeNull()
  expect(decisionCalls(f)).toEqual([])
})

it('test_first_load_asks_for_one_page', async () => {
  const f = stubApi({ '/api/needs-you': MANY, ...ON })
  render(<NeedsYou />)
  await screen.findByText(`Title DEMO-1`)
  expect(urls(f).filter((u) => u.startsWith('/api/needs-you'))).toEqual([`/api/needs-you?limit=${NEEDS_PAGE}`])
})
