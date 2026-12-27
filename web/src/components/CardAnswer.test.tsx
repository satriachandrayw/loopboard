// A question card answered on the board (loopboard#73): the agent's own labels, what is sent, and what a refusal does.
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import AnswerControls from './AnswerControls'
import { resetAnswerFlag } from '../answerFlag'
import { ANSWER_NOT_SENT, CARD } from '../cardAnswer'
import { json, posts, stubApi } from '../test/api'
import { clearToken } from '../token'
import type { Decision } from '../types'

beforeEach(() => { clearToken(); resetAnswerFlag() })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const URL_ = 'https://p.test/issues/OPS-1#interaction-0a1b2c3d'
const PATH = '/api/decisions/pc%3A0a1b2c3d/card-answer'
const YES_NO = { type: 'confirm', accept: 'Yes, merged', reject: 'Not yet', reason: 'optional' }
const decision = (card_form: unknown = YES_NO, extra: Record<string, unknown> = {}) => ({ id: 1, reply_code: 'pc:0a1b2c3d', question: 'Did you merge PR #7?',
  status: 'open', task_key: 'DEMO-1', options: ['Yes, merged', 'Not yet'], pick: null, target: 'paperclip:OPS-1', answer: null, answered_by: null,
  answered_via: null, answered_at: null, outcome_evidence: null, seq: 3, answer_at: { source: 'paperclip', ref: 'OPS-1', url: URL_, page: true }, card_form, ...extra }) as unknown as Decision
const saved = { ...decision(null), status: 'answered', answer: 'Yes, merged', answered_via: 'loopboard' }
function show(d = decision(), reply: unknown = saved, onAnswered = vi.fn()) {
  const f = stubApi({ '/api/health': { ok: true, answer_enabled: true }, [`POST ${PATH}`]: () => reply })
  const ui = (x: Decision) => <AnswerControls code={x.reply_code} decision={x} onAnswered={onAnswered} />
  const r = render(ui(d))
  return { f, onAnswered, again: (x: Decision) => r.rerender(ui(x)) }
}
const form = () => screen.findByRole('form', { name: CARD.formLabel })
const send = () => screen.getByRole('button', { name: CARD.send }) as HTMLButtonElement

it('answers with the agent\u2019s own label, once, and says it is queued', async () => {
  const { f, onAnswered } = show()
  const box = await form()
  expect(within(box).getByText(CARD.only)).toBeTruthy()
  expect(within(box).getByRole('link', { name: CARD.see }).getAttribute('href')).toBe(URL_)
  expect(box.textContent).not.toContain('pc:0a1b2c3d')
  expect(send().disabled).toBe(true)
  expect(within(box).getByText(CARD.pickFirst)).toBeTruthy()
  await userEvent.click(within(box).getByLabelText('Yes, merged'))
  await userEvent.dblClick(send())
  expect(posts(f)).toEqual([{ url: PATH, body: { action: 'accept', expected_seq: 3 } }])
  expect((await screen.findByRole('status')).textContent).toBe('Queued for OPS-1: Yes, merged')
  expect(onAnswered).toHaveBeenCalledTimes(1)
})

it('sends a reason with a no, and asks for one where the card needs it', async () => {
  const { f } = show(decision({ ...YES_NO, reason: 'required', reason_label: 'What is missing?' }))
  await userEvent.click(within(await form()).getByLabelText('Not yet'))
  expect(send().disabled).toBe(true)
  await userEvent.type(screen.getByLabelText('What is missing?'), ' QA ')
  await userEvent.click(send())
  expect(posts(f)[0].body).toEqual({ action: 'reject', reason: 'QA', expected_seq: 3 })
  cleanup()
  show(decision({ ...YES_NO, reason: 'no' }))
  await userEvent.click(within(await form()).getByLabelText('Not yet'))
  expect(screen.queryByRole('textbox')).toBeNull()
})

it('ticks a card\u2019s options within its limits', async () => {
  const { f } = show(decision({ ...YES_NO, options: [{ id: 'a', label: 'Red' }, { id: 'b', label: 'Blue' }], min: 1, max: 1, selected: [] }))
  await userEvent.click(within(await form()).getByLabelText('Yes, merged'))
  expect(send().disabled).toBe(true)
  await userEvent.click(screen.getByLabelText('Blue'))
  expect((screen.getByLabelText('Red') as HTMLInputElement).disabled).toBe(true)
  await userEvent.click(send())
  expect(posts(f)[0].body).toEqual({ action: 'accept', options: ['b'], expected_seq: 3 })
})

const QUESTIONS = { type: 'questions', questions: [
  { id: 'q1', prompt: 'How long?', required: true, mode: 'single', other: true, options: [{ id: 'a', label: 'A week', note: 'Seven days.' }, { id: 'b', label: 'A month' }] },
  { id: 'q2', prompt: 'Which colours?', required: false, mode: 'multi', other: false, options: [{ id: 'x', label: 'Red' }, { id: 'y', label: 'Blue' }] },
  { id: 'q3', prompt: 'Name it', required: false, mode: 'text', other: true, options: [] }] }

it('asks each question of a question card and sends an answer to each', async () => {
  const { f } = show(decision(QUESTIONS))
  await form()
  const q = (name: RegExp) => within(screen.getByRole('group', { name }))
  await userEvent.click(q(/Which colours/).getByLabelText('Red'))
  await userEvent.click(q(/Which colours/).getByLabelText('Blue'))
  expect(screen.getByText('How long?')).toBeTruthy()
  expect(send().disabled).toBe(true) // the first needs an answer
  await userEvent.click(q(/How long/).getByLabelText(CARD.own))
  expect(send().disabled).toBe(true)
  await userEvent.type(q(/How long/).getByLabelText(CARD.ownLabel), 'Ten days')
  await userEvent.click(send())
  expect(posts(f)[0].body).toEqual({ action: 'respond', expected_seq: 3, answers: [
    { question: 'q1', options: [], text: 'Ten days' }, { question: 'q2', options: ['x', 'y'] }] })
})

it('a question that changed empties the form, and nothing picked for the old one is sent', async () => {
  const { again } = show()
  await userEvent.click(within(await form()).getByLabelText('Yes, merged'))
  again(decision({ ...YES_NO, accept: 'Yes, both' }, { seq: 4 }))
  expect((await screen.findByRole('alert')).textContent).toBe(CARD.changed)
  expect(send().disabled).toBe(true)
  again(decision({ ...YES_NO, accept: 'Yes, both' }, { seq: 4 })) // the same one again: his pick stays
  await userEvent.click(screen.getByLabelText('Yes, both'))
  again(decision({ ...YES_NO, accept: 'Yes, both' }, { seq: 4 }))
  expect(send().disabled).toBe(false)
})

it('a refusal says where it stands', async () => {
  const pick = async () => { await userEvent.click(within(await form()).getByLabelText('Yes, merged')); await userEvent.click(send()) }
  show(decision(), json({ error: 'stale_seq', decision: decision({ ...YES_NO, accept: 'Yes, both' }, { seq: 4 }) }, 409))
  await pick()
  expect((await screen.findByLabelText('Yes, both') as HTMLInputElement).checked).toBe(false)
  cleanup()
  show(decision(), json({ error: 'answer_at_source', decision: decision(null) }, 409))
  await pick()
  expect(await screen.findByRole('link', { name: 'Answer OPS-1 in Paperclip \u2197' })).toBeTruthy()
  cleanup()
  show(decision(), json({ error: 'already_answered', decision: { ...saved, answered_via: null, answer: 'Not yet' } }, 409))
  await pick()
  expect((await screen.findByRole('status')).textContent).toBe('Already answered: Not yet')
  cleanup()
  const { onAnswered } = show(decision(), json({}, 500))
  await pick()
  expect((await screen.findByRole('alert')).textContent).toMatch(/did not send/)
  expect(onAnswered).not.toHaveBeenCalled()
  expect(send().disabled).toBe(false)
})

it('says why the last answer was not sent, for every reason, and takes a new one', async () => {
  for (const [reason, words] of Object.entries(ANSWER_NOT_SENT)) {
    show(decision({ ...YES_NO, not_sent: { reason, at: 1_800_000_000, text: 'Yes, merged' } }))
    const note = within(await form()).getByRole('note')
    expect(note.textContent).toContain('\u201cYes, merged\u201d')
    expect(note.textContent).toContain(words)
    cleanup()
  }
})

it('an answer that came back opens the form again', async () => {
  const { again } = show()
  await userEvent.click(within(await form()).getByLabelText('Yes, merged'))
  await userEvent.click(send())
  await screen.findByRole('status')
  again(decision({ ...YES_NO, not_sent: { reason: 'agent_paused', at: 1, text: 'Yes, merged' } }, { seq: 6 }))
  expect(within(await form()).getByRole('note')).toBeTruthy()
  expect(screen.queryByRole('status')).toBeNull()
})

it('a shortened text says so', async () => {
  show(decision({ ...YES_NO, cut: true }))
  expect(within(await form()).getByText(CARD.cut)).toBeTruthy()
})
