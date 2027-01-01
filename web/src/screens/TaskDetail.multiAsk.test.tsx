// Every open ask of a task answerable at once (loopboard#58). The page used to ask only the newest decision, so the
// owner answered one, waited for the page to move on, then saw the next (newest first: D-19, D-15, D-14, then D-13).
// Now each open decision has its own card and form, on a phone and an iPad width, and two answers in a row both land
// with their own answer.
import { cleanup, render, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TaskDetail from './TaskDetail'
import { orderAsks } from '../openAsks'
import { resetAnswerFlag } from '../answerFlag'
import { resetNudgeFlag } from '../nudgeFlag'
import { clearToken } from '../token'
import { json, mockWidth, posts, stubApi, taskView } from '../test/api'
import type { Ask, Decision } from '../types'

beforeEach(() => { clearToken(); resetNudgeFlag(); resetAnswerFlag() })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); resetNudgeFlag(); resetAnswerFlag() })

const ASKED = 1_797_801_172
const dec = (code: string, seq: number, extra: Partial<Decision> = {}): Decision => ({
  id: seq, reply_code: code, question: `Question ${code}?`, status: 'open', task_key: 'DEMO-41', options: ['a) Yes', 'b) No'],
  pick: 'a', target: null, answer: null, answered_by: null, answered_via: null, answered_at: null, outcome_evidence: null,
  asked_at: ASKED, seq, ...extra,
})
const askOf = (d: Decision): Ask => ({ ask_kind: 'decide', question: d.question, answer_how: null, reply_code: d.reply_code,
  auto: false, missing_question: false, decision: d })
const D1 = dec('D-11', 11)
const D2 = dec('D-12', 12)
const D3 = dec('D-13', 13)

function task(open: Decision[], extra: Record<string, unknown> = {}) {
  const asks = open.map(askOf)
  return {
    ...taskView(41, 'todo', { summary: 'Why clicks fell', waiting_on: 'source:orca', reason: 'Todo' }),
    merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1, links: [], events: [],
    activity: [], activity_total: 0, decisions: open,
    // the server's single `ask` is the newest; `open_asks` is every open one, oldest first
    ask: asks.length ? asks[asks.length - 1] : null, open_asks: asks.length ? asks : undefined,
    decision_ask: open.length ? { reply_code: open[open.length - 1].reply_code, question: '', asked_at: ASKED, open: open.length } : undefined,
    ...extra,
  }
}
const answered = (d: Decision, answer: string) => ({ ...d, status: 'answered', answer, answered_by: 'human:owner',
  answered_via: 'loopboard', answered_at: Math.floor(Date.now() / 1000), seq: d.seq! + 100 })

function routes(state: { open: Decision[] }, extra: Record<string, unknown> = {}) {
  return {
    'GET /api/tasks/DEMO-41': () => task(state.open),
    '/api/health': { ok: true, principal: 'owner', answer_enabled: true },
    '/api/epics/DEMO-E1': { epic: { key: 'DEMO-E1', title: 'Content', goal: null } },
    ...extra,
  }
}
const cards = () => Array.from(document.querySelectorAll('.td-q'))
const card = (code: string) => cards().find((c) => c.querySelector('.panel-h h2')!.textContent!.includes(code)) as HTMLElement

for (const width of [390, 1133]) {
  it(`test_every_open_ask_has_its_own_form_at_${width}`, async () => {
    mockWidth(width)
    const f = stubApi(routes({ open: [D1, D2, D3] }))
    render(<TaskDetail taskKey="DEMO-41" />)
    await waitFor(() => expect(document.querySelectorAll('form.answer-form')).toHaveLength(3))
    expect(cards().map((c) => c.querySelector('.panel-h h2')!.textContent)).toEqual([
      expect.stringMatching(/^Waiting on you · D-11 · .* · 1 of 3$/),
      expect.stringMatching(/^Waiting on you · D-12 · .* · 2 of 3$/),
      expect.stringMatching(/^Waiting on you · D-13 · .* · 3 of 3$/),
    ])
    for (const d of [D1, D2, D3]) {
      const c = card(d.reply_code)
      expect(within(c).getByText(d.question)).toBeTruthy()
      expect(within(c).getByRole('button', { name: 'Send answer' })).toBeTruthy()
    }
    // the decision views come with the page: no read per form
    expect(f.mock.calls.some((c) => String(c[0]).startsWith('/api/decisions/'))).toBe(false)
  })
}

it('test_two_answers_in_a_row_both_land_and_both_stay_answered', async () => {
  mockWidth(390)
  const state = { open: [D1, D2, D3] }
  const f = stubApi(routes(state, {
    'POST /api/decisions/D-13/answer': () => { state.open = [D1, D2]; return answered(D3, 'a) Yes') },
    'POST /api/decisions/D-11/answer': () => { state.open = [D2]; return answered(D1, 'keep the old page') },
  }))
  render(<TaskDetail taskKey="DEMO-41" />)
  const user = userEvent.setup()
  await waitFor(() => expect(document.querySelectorAll('form.answer-form')).toHaveLength(3))
  await user.click(within(card('D-13')).getByLabelText(/a\) Yes/))
  await user.click(within(card('D-13')).getByRole('button', { name: 'Send answer' }))
  expect((await within(card('D-13')).findByRole('status')).textContent).toMatch(/^Answered: a\) Yes/)
  // without a reload, the next one: Other with his own words
  await user.click(within(card('D-11')).getByLabelText('Other (type your answer)'))
  await user.type(within(card('D-11')).getByLabelText('Your answer'), 'keep the old page')
  await user.click(within(card('D-11')).getByRole('button', { name: 'Send answer' }))
  expect((await within(card('D-11')).findByRole('status')).textContent).toMatch(/^Answered: keep the old page/)
  expect(posts(f)).toEqual([
    { url: '/api/decisions/D-13/answer', body: { option: 'a', text: null, expected_seq: 13 } },
    { url: '/api/decisions/D-11/answer', body: { option: null, text: 'keep the old page', expected_seq: 11 } },
  ])
  // the page re-read after each answer; both answered cards stay with their line, the open one keeps its form
  await waitFor(() => expect(f.mock.calls.filter((c) => String(c[0]).startsWith('/api/tasks/DEMO-41?')).length).toBeGreaterThanOrEqual(3))
  expect(card('D-13').querySelector('.panel-h h2')!.textContent).toMatch(/^Answered here · D-13/)
  expect(card('D-11').querySelector('.panel-h h2')!.textContent).toMatch(/^Answered here · D-11/)
  expect(within(card('D-12')).getByRole('button', { name: 'Send answer' })).toBeTruthy()
  expect(document.querySelectorAll('form.answer-form')).toHaveLength(1)
})

it('test_a_failed_answer_says_so_and_never_looks_saved', async () => {
  mockWidth(390)
  const state = { open: [D1, D2] }
  const f = stubApi(routes(state, { 'POST /api/decisions/D-11/answer': json({ detail: 'boom' }, 500) }))
  render(<TaskDetail taskKey="DEMO-41" />)
  const user = userEvent.setup()
  await waitFor(() => expect(document.querySelectorAll('form.answer-form')).toHaveLength(2))
  await user.click(within(card('D-11')).getByLabelText(/b\) No/))
  await user.click(within(card('D-11')).getByRole('button', { name: 'Send answer' }))
  expect((await within(card('D-11')).findByRole('alert')).textContent).toBe('The answer did not send. Try again.')
  expect(within(card('D-11')).queryByRole('status')).toBeNull()
  expect(card('D-11').querySelector('.panel-h h2')!.textContent).toMatch(/^Waiting on you/)
  // the form stays with his pick, ready to send again
  expect((within(card('D-11')).getByLabelText(/b\) No/) as HTMLInputElement).checked).toBe(true)
  expect(posts(f)).toHaveLength(1)
})

it('test_the_last_answer_keeps_its_card_when_the_server_drops_the_list', async () => {
  mockWidth(1133)
  const state = { open: [D2] }
  const f = stubApi(routes(state, {
    'POST /api/decisions/D-12/answer': () => { state.open = []; return answered(D2, 'a) Yes') } }))
  render(<TaskDetail taskKey="DEMO-41" />)
  const user = userEvent.setup()
  await waitFor(() => expect(document.querySelectorAll('form.answer-form')).toHaveLength(1))
  await user.click(within(card('D-12')).getByLabelText(/a\) Yes/))
  await user.click(within(card('D-12')).getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(f.mock.calls.filter((c) => String(c[0]).startsWith('/api/tasks/DEMO-41?')).length).toBeGreaterThanOrEqual(2))
  expect((await within(card('D-12')).findByRole('status')).textContent).toMatch(/^Answered: a\) Yes/)
  expect(card('D-12').querySelector('.panel-h h2')!.textContent).toMatch(/^Answered here · D-12/)
})

it('test_older_server_without_open_asks_shows_the_one_ask', async () => {
  mockWidth(390)
  stubApi(routes({ open: [] }, { 'GET /api/tasks/DEMO-41': () => ({ ...task([D1, D2]), open_asks: undefined }) }))
  render(<TaskDetail taskKey="DEMO-41" />)
  await waitFor(() => expect(document.querySelectorAll('form.answer-form')).toHaveLength(1))
  expect(cards()).toHaveLength(1)
  expect(cards()[0].querySelector('.panel-h h2')!.textContent).toMatch(/^Waiting on you · D-12/)
})

it('test_order_is_oldest_first_then_the_code_number', () => {
  const later = askOf(dec('D-19', 20, { asked_at: ASKED + 2700 }))
  const asks = [later, askOf(dec('D-15', 15)), askOf(dec('D-2', 9)), askOf(dec('D-13', 13))]
  expect(orderAsks(asks).map((a) => a.reply_code)).toEqual(['D-2', 'D-13', 'D-15', 'D-19'])
})

it('test_beside_the_needs_you_list_each_paperclip_card_brings_its_link', async () => {
  mockWidth(1133)
  const card = (n: number) => dec(`pc:0000000${n}`, n, { options: ['Yes', 'No'],
    answer_at: { source: 'paperclip', ref: 'OPS-1', url: `https://paperclip.example.test/OPS-1#${n}` } })
  stubApi({ '/api/health': { ok: true, principal: 'owner', answer_enabled: true }, '/api/tasks/DEMO-41': task([card(1), card(2)]) })
  const { container } = render(<TaskDetail taskKey="DEMO-41" embedded />)
  await waitFor(() => expect(container.querySelectorAll('.at-btn')).toHaveLength(2))
  expect([...container.querySelectorAll('.at-btn')].map((a) => a.getAttribute('href'))).toEqual([1, 2].map((n) => `https://paperclip.example.test/OPS-1#${n}`))
})

it('test_an_optional_question_says_so_and_keeps_its_form', async () => {
  const d = dec('D-14', 14, { optional: true })
  const optional = { ...askOf(d), ask_kind: 'later', optional: true }
  stubApi(routes({ open: [] }, { 'GET /api/tasks/DEMO-41': () => task([], { waiting_on: 'agent:coder', open_asks: [optional], decisions: [d] }) }))
  render(<TaskDetail taskKey="DEMO-41" />)
  await waitFor(() => expect(document.querySelectorAll('form.answer-form')).toHaveLength(1))
  expect(card('D-14').querySelector('.panel-h h2')!.textContent).toMatch(/^Optional · D-14/)
  expect(document.body.textContent).not.toContain('Waiting on you')
  expect(within(card('D-14')).getByRole('button', { name: 'Send answer' })).toBeTruthy()
})
