// His answer to a question card on the task page and in Needs you (loopboard#73): queued, sent, replied, not sent.
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NeedsYou from './NeedsYou'
import TaskDetail from './TaskDetail'
import { rowLine } from '../activityRow'
import { resetAnswerFlag } from '../answerFlag'
import { ANSWER_HELD, ANSWER_NOT_SENT, CARD } from '../cardAnswer'
import { mockWidth, needsRow, openRow, stubApi, taskView } from '../test/api'
import { clearToken } from '../token'
import type { ActivityRow } from '../types'

beforeEach(() => { clearToken(); resetAnswerFlag(); mockWidth(1133) })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const URL_ = 'https://p.test/issues/OPS-3'
const T0 = 1_800_000_000
const FORM = { type: 'confirm', accept: 'Yes, merged', reject: 'Not yet', reason: 'optional' }
const dec = (n: number, extra: Record<string, unknown> = {}) => ({ id: n, reply_code: `pc:0000000${n}`, question: `Did you merge PR #${n}?`, status: 'open',
  task_key: 'DEMO-41', options: ['Yes, merged', 'Not yet'], pick: null, target: 'paperclip:OPS-3', answer: null, answered_by: null, answered_via: null,
  answered_at: null, outcome_evidence: null, seq: 3, asked_at: T0 + n, answer_at: { source: 'paperclip', ref: 'OPS-3', url: `${URL_}#c${n}` }, card_form: FORM, ...extra })
const ask = (d: ReturnType<typeof dec>) => ({ ask_kind: 'decide', question: d.question, answer_how: 'Answer it in Paperclip.', reply_code: d.reply_code, auto: false,
  missing_question: false, decision: d })
const msg = (extra: Record<string, unknown> = {}) => ({ id: 1, runner: 'paperclip', kind: 'answer', target: 'paperclip:OPS-3', pr: null, pr_url: null, relay: null,
  task_key: 'DEMO-41', task_summary: 'x', decision_code: 'pc:00000001', text: 'Yes, merged', created_by: 'human:o', created_at: T0, delivered_at: null,
  delivered_evidence: null, acted_at: null, acted_evidence: null, reply: null, link: null, reply_by: null, held_reason: null, not_sent_reason: null, state: 'queued', ...extra })
const queue = (messages: unknown[]) => ({ runner: null, target: null, tracked_only: true, source_url: URL_, review: null, can_send: true, messages })
const task = (asks: ReturnType<typeof dec>[], decisions: unknown[] = asks) => ({
  ...taskView(41, 'in_progress', { summary: 'Paper work', waiting_on: 'agent:builder' }), merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1,
  links: [{ id: 3, ref: 'paperclip:OPS-3', source: 'paperclip', external_id: 'OPS-3', title: 'Paper work', url: URL_, status_category: 'in_progress',
    category: 'in_progress', owner: 'agent:builder', waiting_on: 'agent:builder', last_activity_at: 1, merged_at: null, live_at: null, stalled: false }],
  ask: asks[0] ? ask(asks[0]) : null, ...(asks.length ? { open_asks: asks.map(ask) } : {}), decisions, events: [], activity: [], activity_total: 0 })
const page = (messages: unknown[], t?: unknown) => {
  const f = stubApi({ 'GET /api/tasks/DEMO-41': t ?? task([], [dec(1, { status: 'answered', answer: 'Yes, merged', card_form: undefined })]),
    'GET /api/tasks/DEMO-41/messages': queue(messages), '/api/epics/DEMO-E1': { epic: null }, '/api/health': { ok: true, answer_enabled: true } })
  render(<TaskDetail taskKey="DEMO-41" />)
  return f
}
const panel = () => screen.findByRole('region', { name: CARD.title })

it('names the question and says Queued, and why it still waits', async () => {
  page([msg()])
  let p = await panel()
  expect(p.textContent).toContain('Did you merge PR #1?')
  expect(within(p).getByText('Queued')).toBeTruthy()
  expect(within(p).getByText(CARD.goes('OPS-3'))).toBeTruthy()
  for (const [why, words] of Object.entries(ANSWER_HELD)) {
    cleanup()
    page([msg({ held_reason: why })])
    p = await panel()
    expect(within(p).getByText(words)).toBeTruthy()
  }
})

it('says Sent with a link to the question, then the reply', async () => {
  const sent = { state: 'delivered', delivered_at: T0 + 60, link: `${URL_}#c1` }
  page([msg(sent)])
  expect(within(await panel()).getByRole('link').getAttribute('href')).toBe(`${URL_}#c1`)
  cleanup()
  page([msg({ ...sent, state: 'acted', acted_at: T0 + 120, reply: 'Going on.', reply_by: 'Builder' })])
  expect(within(await panel()).getByRole('region', { name: 'Reply' }).textContent).toContain('Going on.')
})

it('answered there first: it says so, with the answer that counts', async () => {
  page([msg({ state: 'not_sent', not_sent_reason: 'card_answered', not_sent_at: T0 })],
    task([], [dec(1, { status: 'done', answer: 'Not yet: QA', card_form: undefined })]))
  const p = await panel()
  expect(p.textContent).toContain(ANSWER_NOT_SENT.card_answered)
  expect(p.textContent).toContain(CARD.there('Not yet: QA'))
  expect(within(p).getByText(CARD.notUsed)).toBeTruthy()
})

it('one that was not sent stands in the open question, not in a panel beside it', async () => {
  page([msg({ state: 'not_sent', not_sent_reason: 'agent_paused', not_sent_at: T0 })],
    task([dec(1, { card_form: { ...FORM, not_sent: { reason: 'agent_paused', at: T0, text: 'Yes, merged' } } })]))
  expect((await screen.findByRole('note')).textContent).toContain(ANSWER_NOT_SENT.agent_paused)
  expect(screen.queryByRole('region', { name: CARD.title })).toBeNull()
})

it('shows every answer on its way and the newest, no older one', async () => {
  page([msg({ id: 1, state: 'delivered', delivered_at: T0, text: 'First' }), msg({ id: 2, text: 'Second' }), msg({ id: 3, state: 'delivered', delivered_at: T0, text: 'Third' })])
  await waitFor(() => expect(screen.getAllByRole('region', { name: CARD.title })).toHaveLength(2))
  expect(screen.getAllByRole('region', { name: CARD.title }).map((p) => p.querySelector('.pn-text')!.lastChild!.textContent)).toEqual(['Second', 'Third'])
})

it('two cards each take their own answer, and the answered one stays until it comes back', async () => {
  let back = false
  const reopened = dec(1, { seq: 9, card_form: { ...FORM, not_sent: { reason: 'agent_paused', at: T0, text: 'Yes, merged' } } })
  let answered = false
  const f = stubApi({ 'GET /api/tasks/DEMO-41': () => task(back ? [reopened, dec(2)] : answered ? [dec(2)] : [dec(1), dec(2)]),
    'GET /api/tasks/DEMO-41/messages': () => queue(answered ? [msg()] : []), '/api/epics/DEMO-E1': { epic: null }, '/api/health': { ok: true, answer_enabled: true },
    'POST /api/decisions/pc%3A00000001/card-answer': () => { answered = true; return dec(1, { status: 'answered', answer: 'Yes, merged', seq: 5 }) } })
  render(<TaskDetail taskKey="DEMO-41" />)
  await waitFor(() => expect(screen.getAllByRole('form', { name: CARD.formLabel })).toHaveLength(2))
  const [first] = screen.getAllByRole('form', { name: CARD.formLabel })
  await userEvent.click(within(first).getByLabelText('Yes, merged'))
  await userEvent.click(within(first).getByRole('button', { name: CARD.send }))
  await screen.findByText('Queued for OPS-3: Yes, merged')
  await panel() // the queue is read again at once
  expect(screen.getByText(/^Answered here/)).toBeTruthy()
  expect(screen.getAllByRole('form', { name: CARD.formLabel })).toHaveLength(1)
  back = true
  document.dispatchEvent(new Event('visibilitychange'))
  await waitFor(() => expect(screen.getAllByRole('form', { name: CARD.formLabel })).toHaveLength(2))
  expect(screen.queryByText(/^Answered here/)).toBeNull()
  expect(f).toBeTruthy()
})

it('a Needs you row takes the answer, leaves, and says it is queued', async () => {
  mockWidth(390)
  let open = true
  const row = needsRow('DEMO-41', 'decide', { question: 'Did you merge PR #1?', reply_code: 'pc:00000001', url: URL_, answer_how: 'Answer it in Paperclip.',
    reasons: ['an agent asked you'], context: 'Created from a link',
    decision: dec(1, { context: 'The checks are green.', card_form: { ...FORM, not_sent: { reason: 'too_old', at: T0, text: 'Yes, merged' } } }) })
  stubApi({ '/api/health': { ok: true, answer_enabled: true }, '/api/needs-you': () => (open ? [row] : []),
    'POST /api/decisions/pc%3A00000001/card-answer': () => { open = false; return dec(1, { status: 'answered', answer: 'Not yet' }) } })
  render(<NeedsYou />)
  const li = (await screen.findByText('Did you merge PR #1?')).closest('li')!
  expect(within(li).getByText(CARD.rowBack('too_old'))).toBeTruthy()
  await openRow(li)
  const form = await within(li).findByRole('form', { name: CARD.formLabel })
  expect(li.textContent).not.toContain('Answer it in Paperclip.')
  expect(li.textContent).toContain('The checks are green.')
  expect(li.textContent).not.toContain('Created from')
  await userEvent.click(within(form).getByLabelText('Not yet'))
  await userEvent.click(within(form).getByRole('button', { name: CARD.send }))
  expect((await screen.findByText(/^Answer queued for DEMO-41/))).toBeTruthy()
  expect(screen.queryByText('Did you merge PR #1?')).toBeNull()
})

it('the activity words each step', () => {
  const row = (kind: string, payload: Record<string, unknown> = {}) => ({ type: 'event', id: 1, at: T0, actor: 'notes', via: 'api', kind, payload,
    message: { kind: 'answer', text: 'Yes, merged', runner: 'paperclip' } }) as unknown as ActivityRow
  expect(rowLine(row('task.message_queued'))).toMatchObject({ line: 'Answer queued for Paperclip', tag: 'You', detail: ['Your answer: Yes, merged'] })
  expect(rowLine(row('task.message_delivered', { link: URL_ }))).toMatchObject({ line: 'Answer sent to Paperclip', href: URL_ })
  expect(rowLine(row('task.message_not_sent', { reason: 'card_gone' })).line).toBe('Answer not sent · the question was taken back')
  const mine = (via: string | null) => rowLine({ ...dec(1, { status: 'done', answer: 'Yes, merged', answered_by: 'human:o', answered_via: via }), type: 'decision', at: T0 } as unknown as ActivityRow)
  expect(mine('loopboard')).toMatchObject({ line: 'Answered OPS-3 · Yes, merged', tag: 'You' })
  expect(mine(null).line).toBe('Answered OPS-3 in Paperclip · Yes, merged')
  expect(rowLine(row('task.message_acted', { reply: 'Going on.', reply_by: 'Builder' }))).toMatchObject({ line: 'Replied · Going on.', tag: 'Builder' })
})
