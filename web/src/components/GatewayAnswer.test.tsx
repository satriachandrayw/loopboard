// A question of a source on the gateway, answered on the board with the form today's questions have (docs/gateway.md, Answers).
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import AnswerControls from './AnswerControls'
import PaperNote from './PaperNote'
import { resetAnswerFlag } from '../answerFlag'
import { CARD, GIVE } from '../cardAnswer'
import { ANSWER, ANSWER_AT, RECOMMENDED } from '../decisionCopy'
import { rowLine } from '../activityRow'
import { json, posts, stubApi } from '../test/api'
import { clearToken } from '../token'
import type { ActivityRow, Decision, RunnerMessage } from '../types'

beforeEach(() => { clearToken(); resetAnswerFlag() })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const PATH = '/api/decisions/K-1/card-answer'
const AT = { source: 'desk', ref: 'Q-1', url: 'https://desk.test/q1', page: true, gateway: true }
const Q = { id: 'cover', prompt: 'Which cover?', required: true, mode: 'single', other: true, options: [{ id: 'x1', label: 'Blue', note: 'Calm.' }, { id: 'x2', label: 'Red' }] }
const FORM = { type: 'questions', questions: [Q], pick: 'x1' }
const decision = (card_form: unknown = FORM, extra: Record<string, unknown> = {}) => ({ id: 1, reply_code: 'K-1', question: 'Which cover?', status: 'open',
  task_key: 'DEMO-1', options: ['Blue: Calm.', 'Red'], pick: 'Blue: Calm.', target: null, answer: null, answered_by: null, answered_via: null, answered_at: null,
  outcome_evidence: null, seq: 3, answer_at: AT, ...(card_form ? { card_form } : {}), ...extra }) as unknown as Decision
const saved = { ...decision(null), status: 'answered', answer: 'Red', answered_via: 'loopboard' }
function show(d = decision(), reply: unknown = saved) {
  const onAnswered = vi.fn()
  const f = stubApi({ '/api/health': { ok: true, answer_enabled: true }, [`POST ${PATH}`]: () => reply })
  const ui = (x: Decision) => <AnswerControls code={x.reply_code} decision={x} onAnswered={onAnswered} />
  const r = render(ui(d))
  return { f, onAnswered, again: (x: Decision) => r.rerender(ui(x)), r }
}
const form = (name: string = ANSWER.formLabel) => screen.findByRole('form', { name })
const send = () => screen.getByRole('button', { name: ANSWER.send }) as HTMLButtonElement

it('looks like any question answered here, and sends the choice by its id, once', async () => {
  const { f, onAnswered } = show()
  const box = await form()
  expect(within(box).getAllByRole('radio').map((r) => r.closest('label')!.textContent)).toEqual([`Blue: Calm. ${RECOMMENDED}`, 'Red', ANSWER.other])
  expect(box.textContent).toContain('Its code is K-1')
  await userEvent.click(within(box).getByLabelText('Red'))
  await userEvent.dblClick(send())
  expect(posts(f)).toEqual([{ url: PATH, body: { action: 'respond', expected_seq: 3, answers: [{ question: 'cover', options: ['x2'] }] } }])
  expect((await screen.findByRole('status')).textContent).toContain('Answered: Red')
  expect(onAnswered).toHaveBeenCalledTimes(1)
})

it('names the place to reply only when the question says where it was asked', async () => {
  show(decision(FORM, { asked_in: { kind: 'chat', name: 'Front desk', topic: null } }))
  expect((await form()).textContent).toContain('Or reply where it was asked with K-1')
})

it('asks one without a code with the form of a question card, which leads to the question', async () => {
  show(decision(FORM, { reply_code: 'q:0a1b' }))
  const box = await form(CARD.formLabel)
  expect(box.textContent).not.toContain('q:0a1b')
  expect(within(box).getByRole('link').getAttribute('href')).toBe(AT.url)
})

it('keeps the reply in Telegram for a source that had it before it moved', async () => {
  show(decision(FORM, { answer_at: { ...AT, source: 'hermes-asks' } }))
  expect((await form()).textContent).toContain('Or reply in Telegram with K-1')
})

it('takes his own words where the form allows them', async () => {
  const { f } = show()
  await userEvent.click(within(await form()).getByLabelText(ANSWER.other))
  await userEvent.type(screen.getByLabelText(ANSWER.textLabel), ' Green ')
  await userEvent.click(send())
  expect(posts(f)[0].body).toMatchObject({ answers: [{ question: 'cover', options: [], text: 'Green' }] })
  cleanup()
  show(decision({ ...FORM, questions: [{ ...Q, other: false }] }))
  await form()
  expect(screen.queryByLabelText(ANSWER.other)).toBeNull()
  cleanup()
  const t = show(decision({ type: 'questions', questions: [{ ...Q, mode: 'text', options: [] }] }, { options: [], pick: null }))
  await userEvent.type(await screen.findByLabelText(ANSWER.textLabel), 'Dawn')
  await userEvent.click(send())
  expect(posts(t.f)[0].body).toMatchObject({ answers: [{ question: 'cover', options: [], text: 'Dawn' }] })
})

it.each([[503, { error: 'no_answer' }, GIVE.noAnswer], [409, { error: 'switched_off' }, GIVE.switchedOff('desk')],
  [409, { error: 'not_accepted' }, GIVE.notTaken('desk')]])('says why nothing was sent and keeps his choice (%s %o)', async (status, body, words) => {
  show(decision(), json(body, status))
  await userEvent.click(within(await form()).getByLabelText('Red'))
  await userEvent.click(send())
  expect((await screen.findByRole('alert')).textContent).toBe(words)
  expect((screen.getByLabelText('Red') as HTMLInputElement).checked).toBe(true)
  expect(send().disabled).toBe(false)
})

it('empties the form when the question changed under his hands, and keeps his choice when it did not', async () => {
  const { again } = show()
  await userEvent.click(within(await form()).getByLabelText('Red'))
  again(decision(FORM, { seq: 4, context: 'More about it' }))
  expect((screen.getByLabelText('Red') as HTMLInputElement).checked).toBe(true)
  again(decision({ ...FORM, questions: [{ ...Q, options: [{ id: 'x2', label: 'Pink' }, { id: 'x1', label: 'Blue' }] }] }, { seq: 5 }))
  expect((await screen.findByRole('alert')).textContent).toBe(CARD.changed)
  expect(screen.getAllByRole('radio').some((r) => (r as HTMLInputElement).checked)).toBe(false)
})

it('comes back after an answer that was not sent, and says why', async () => {
  const { again } = show()
  await userEvent.click(within(await form()).getByLabelText('Red'))
  await userEvent.click(send())
  await screen.findByRole('status')
  again(decision()) // a list read before the answer: his line stays
  expect(screen.getByRole('status')).toBeTruthy()
  again(decision({ ...FORM, not_sent: { reason: 'too_old', at: 1_770_000_000, text: 'Red' } }, { seq: 9 }))
  const note = within(await form()).getByRole('note')
  expect(note.textContent).toContain('Red')
  expect(note.textContent).toContain('more than 24 hours')
  expect(send().disabled).toBe(true)
})

it('shows what an earlier press sent when that one stands', async () => {
  show(decision(), json({ error: 'already_answered', decision: { ...saved, answer: 'Blue', answered_by: 'human:owner' } }, 409))
  await userEvent.click(within(await form()).getByLabelText('Red'))
  await userEvent.click(send())
  expect((await screen.findByRole('alert')).textContent).toBe('Already answered in Loopboard: Blue')
})

it('asks a confirm form and several questions with the card form, in the source\u2019s own name', async () => {
  const { f } = show(decision({ type: 'confirm', accept: 'Print it', reject: 'Not yet', reason: 'optional', pick: 'accept' }))
  const box = await form(CARD.formLabel)
  expect(within(box).getByLabelText(`Print it ${RECOMMENDED}`)).toBeTruthy()
  expect(within(box).getByRole('link', { name: 'Open it in Desk \u2197' }).getAttribute('href')).toBe(AT.url)
  expect(box.textContent).not.toContain('Paperclip')
  await userEvent.click(within(box).getByLabelText('Not yet'))
  await userEvent.click(send())
  expect(posts(f)[0].body).toEqual({ action: 'reject', expected_seq: 3 })
  expect((await screen.findByRole('status')).textContent).toBe('Queued for Desk: Red')
  cleanup()
  show(decision({ ...FORM, questions: [Q, { ...Q, id: 'b', prompt: 'And the back?' }] }))
  expect(within(await form(CARD.formLabel)).getAllByLabelText(ANSWER.other)).toHaveLength(2)
})

it('says where a question without a form is answered, with its choices as a list', async () => {
  show(decision(null, { not_sent: { reason: 'question_changed', at: 1_770_000_000, text: 'Red' } }))
  expect(await screen.findByText(ANSWER_AT.there('desk'))).toBeTruthy()
  expect(screen.getAllByRole('listitem').map((x) => x.textContent)).toEqual(['Blue: Calm.', 'Red'])
  expect(screen.getByRole('link', { name: ANSWER_AT.card('desk', 'Q-1') }).getAttribute('href')).toBe(AT.url)
  expect(screen.getByRole('note').textContent).toContain('changed')
  cleanup()
  show(decision(null, { answer_at: { ...AT, url: null } }))
  expect(await screen.findByText(ANSWER_AT.there('desk'))).toBeTruthy()
  expect(screen.queryByRole('link')).toBeNull()
})

const message = (more: Partial<RunnerMessage>) => ({ id: 7, runner: 'desk', source: 'desk', command: 'a_1', kind: 'answer', target: 'desk:Q-1', text: 'Red', created_at: 1_770_000_000,
  delivered_at: null, acted_at: null, reply: null, state: 'queued', ...more }) as RunnerMessage

it.each([[{}, 'Goes to Desk the next time it asks for answers.'], [{ held_reason: 'unsure' }, 'may be there already'],
  [{ state: 'delivered', delivered_at: 1_770_000_060 }, 'Sent to Desk at'], [{ state: 'not_sent', not_sent_reason: 'refused' }, 'Desk did not accept it'],
  [{ state: 'not_sent', not_sent_reason: 'own_word', evidence: 'the shelf is full' }, 'Desk says: the shelf is full']] as [Partial<RunnerMessage>, string][])(
  'the panel says what became of it: %o', (more, words) => {
    render(<PaperNote note={message(more)} issueUrl={AT.url} asked={decision()} />)
    expect(document.body.textContent).toContain('Your answer to Desk')
    expect(document.body.textContent).toContain(words)
    expect(document.body.textContent).not.toContain('Paperclip')
  })

it('the activity names the source', () => {
  const row = (kind: string, payload = {}) => ({ type: 'event', kind, at: 1, actor: 'desk', payload, message: { kind: 'answer', text: 'Red', source: 'desk', runner: 'desk' } }) as unknown as ActivityRow
  expect(['queued', 'waits', 'delivered', 'not_sent'].map((k) => rowLine(row(`task.message_${k}`, { reason: k === 'waits' ? 'source_down' : 'too_old' })).line))
    .toEqual(['Answer queued for Desk', 'Answer still waits', 'Answer sent to Desk', 'Answer not sent \u00b7 waited over 24 hours'])
})
