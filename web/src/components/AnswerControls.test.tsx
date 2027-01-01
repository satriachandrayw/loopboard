import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { WORDS } from '../questionAnswer'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import AnswerBox from './AnswerBox'
import AnswerControls, { SEND_TIMEOUT_MS } from './AnswerControls'
import DecisionRow from './DecisionRow'
import { resetAnswerFlag } from '../answerFlag'
import { ANSWER, ANSWER_AT, ANSWER_POSTED_TO } from '../decisionCopy'
import { json, posts, stubApi, urls } from '../test/api'
import type { Decision } from '../types'

beforeEach(() => resetAnswerFlag())
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const dec = (extra: Partial<Decision> = {}): Decision => ({
  id: 1, reply_code: 'D-1', question: 'Which format?', status: 'open', task_key: 'DEMO-1', options: ['a) CSV', 'b) JSON'],
  pick: null, target: null, answer: null, answered_by: null, answered_via: null, answered_at: null,
  outcome_evidence: null, seq: 7, ...extra,
})
const ON = { '/api/health': { ok: true, principal: 'owner', answer_enabled: true } }
const stub = (extra: Record<string, unknown> = {}, d: Decision = dec()) =>
  stubApi({ ...ON, 'GET /api/decisions/D-1': d, 'POST /api/decisions/D-1/answer': { ...d, status: 'answered', answer: 'JSON',
    answered_by: 'human:owner', answered_via: 'loopboard', answered_at: Math.floor(Date.now() / 1000) }, ...extra })
const send = () => screen.getByRole('button', { name: 'Send answer' })

it('shows no controls when the server says answering is off', async () => {
  const f = stub({ '/api/health': { ok: true, principal: 'owner', answer_enabled: false } })
  const { container } = render(<AnswerControls code="D-1" />)
  await waitFor(() => expect(urls(f)).toContain('/api/health'))
  expect(container.innerHTML).toBe('')
  expect(posts(f)).toHaveLength(0)
})

it('shows no controls when the decision is not open', async () => {
  const f = stub({}, dec({ status: 'answered' }))
  const { container } = render(<AnswerControls code="D-1" />)
  await waitFor(() => expect(urls(f)).toContain('/api/decisions/D-1'))
  expect(container.querySelector('form')).toBeNull()
})

it('a 404 on send says the answer is not saved instead of quietly hiding the form (loopboard#58)', async () => {
  const f = stub({ 'POST /api/decisions/D-1/answer': json({ detail: 'not found' }, 404) })
  const { container } = render(<AnswerControls code="D-1" />)
  await userEvent.click(await screen.findByLabelText('b) JSON'))
  await userEvent.click(send())
  expect((await screen.findByRole('alert')).textContent).toBe(ANSWER.gone)
  expect(container.querySelector('form')).toBeNull()
  expect(screen.queryByRole('status')).toBeNull()
  expect(posts(f)).toHaveLength(1)
})

// A failed send never looks saved (loopboard#58): each keeps the form and his pick, says why, and calls no onAnswered.
for (const [name, reply, line] of [
  ['a server error', () => json({ detail: 'boom' }, 500), ANSWER.failed],
  ['a lost sign-in', () => json({}, 401), ANSWER.signedOut],
  ['a 200 that is not the saved decision', () => json({ ok: true }), ANSWER.failed],
  ['a 200 that still reads open', () => json(dec()), ANSWER.failed],
  ['a network failure', () => Promise.reject(new TypeError('Failed to fetch')), ANSWER.failed],
] as const) {
  it(`${name} says the answer did not save and keeps the form`, async () => {
    const onAnswered = vi.fn()
    stub({ 'POST /api/decisions/D-1/answer': reply })
    render(<AnswerControls code="D-1" onAnswered={onAnswered} />)
    await userEvent.click(await screen.findByLabelText('b) JSON'))
    await userEvent.click(send())
    expect((await screen.findByRole('alert')).textContent).toBe(line)
    expect(screen.queryByRole('status')).toBeNull()
    expect((screen.getByLabelText('b) JSON') as HTMLInputElement).checked).toBe(true)
    expect((send() as HTMLButtonElement).disabled).toBe(false)
    expect(onAnswered).not.toHaveBeenCalled()
  })
}

it('a send with no reply in time says it may not be saved', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    stub({ 'POST /api/decisions/D-1/answer': () => new Promise<Response>(() => {}) })
    render(<AnswerControls code="D-1" />)
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    await user.click(await screen.findByLabelText('b) JSON'))
    await user.click(send())
    await vi.advanceTimersByTimeAsync(SEND_TIMEOUT_MS + 10)
    expect((await screen.findByRole('alert')).textContent).toBe(ANSWER.timeout)
    expect(screen.queryByRole('status')).toBeNull()
  } finally {
    vi.useRealTimers()
  }
})

it('selecting an option sends nothing', async () => {
  const f = stub()
  render(<AnswerControls code="D-1" />)
  await userEvent.click(await screen.findByLabelText('a) CSV'))
  expect(posts(f)).toHaveLength(0)
})

it('send is disabled until an option is picked', async () => {
  stub()
  render(<AnswerControls code="D-1" />)
  await screen.findByLabelText('a) CSV')
  expect((send() as HTMLButtonElement).disabled).toBe(true)
  await userEvent.click(screen.getByLabelText('b) JSON'))
  expect((send() as HTMLButtonElement).disabled).toBe(false)
})

it('send posts once with the decision seq and shows the answered state', async () => {
  const f = stub()
  const { container } = render(<AnswerControls code="D-1" />)
  await userEvent.click(await screen.findByLabelText('b) JSON'))
  await userEvent.click(send())
  expect((await screen.findByRole('status')).textContent).toBe('Answered: JSON · in Loopboard · just now')
  expect(posts(f)).toEqual([{ url: '/api/decisions/D-1/answer', body: { option: 'b', text: null, expected_seq: 7 } }])
  expect(container.querySelector('form')).toBeNull()
})

it('a 409 already_answered shows who, how and the answer', async () => {
  const done = dec({ status: 'answered', answer: 'CSV', answered_by: 'human:Sam', answered_via: 'telegram' })
  stub({ 'POST /api/decisions/D-1/answer': json({ error: 'already_answered', decision: done }, 409) })
  const { container } = render(<AnswerControls code="D-1" />)
  await userEvent.click(await screen.findByLabelText('a) CSV'))
  await userEvent.click(send())
  expect((await screen.findByRole('alert')).textContent).toBe('Already answered via Telegram: CSV')
  expect(container.querySelector('form')).toBeNull()
})

it('a 409 stale_seq asks to reload and offers a reload action', async () => {
  stub({ 'POST /api/decisions/D-1/answer': json({ error: 'stale_seq', seq: 9, decision: dec({ seq: 9 }) }, 409) })
  const reload = vi.fn()
  vi.stubGlobal('location', { ...window.location, reload })
  render(<AnswerControls code="D-1" />)
  await userEvent.click(await screen.findByLabelText('a) CSV'))
  await userEvent.click(send())
  expect((await screen.findByRole('alert')).textContent).toBe('This decision changed. Reload to see it.')
  await userEvent.click(screen.getByRole('button', { name: 'Reload' }))
  expect(reload).toHaveBeenCalled()
})

it('a 422 shows the server message', async () => {
  stub({ 'POST /api/decisions/D-1/answer': json({ detail: 'option is not one of the choices' }, 422) })
  render(<AnswerControls code="D-1" />)
  await userEvent.click(await screen.findByLabelText('a) CSV'))
  await userEvent.click(send())
  expect((await screen.findByRole('alert')).textContent).toBe('option is not one of the choices')
  expect(screen.getByRole('button', { name: 'Send answer' })).toBeTruthy()
})

it('while sending the controls are disabled and the route is called once', async () => {
  let release: (v: Response) => void = () => {}
  const f = stub({ 'POST /api/decisions/D-1/answer': () => new Promise<Response>((r) => { release = r }) })
  render(<AnswerControls code="D-1" />)
  await userEvent.click(await screen.findByLabelText('a) CSV'))
  await userEvent.click(send())
  const busy = await screen.findByRole('button', { name: 'Sending…' })
  expect((busy as HTMLButtonElement).disabled).toBe(true)
  // The options are disabled through their <fieldset disabled>, which the input's own .disabled does not reflect.
  expect(screen.getByLabelText('b) JSON').matches(':disabled')).toBe(true)
  await userEvent.click(busy)
  expect(posts(f)).toHaveLength(1)
  release(json({ ...dec(), status: 'answered', answer: 'CSV', answered_via: 'loopboard', answered_at: 1 }))
  await screen.findByRole('status')
})

it('a text box appears only when the decision has no options and counts to 300', async () => {
  const f = stub({}, dec({ options: [] }))
  render(<AnswerControls code="D-1" />)
  const box = await screen.findByLabelText('Your answer')
  expect(screen.queryByRole('radio')).toBeNull()
  await userEvent.type(box, 'hi')
  expect(screen.getByText('2/300')).toBeTruthy()
  await userEvent.click(send())
  await screen.findByRole('status')
  expect(posts(f)[0].body).toEqual({ option: null, text: 'hi', expected_seq: 7 })
})

it('text over 300 characters keeps send disabled', async () => {
  stub({}, dec({ options: [] }))
  render(<AnswerControls code="D-1" />)
  const box = await screen.findByLabelText('Your answer')
  await userEvent.click(box)
  await userEvent.paste('x'.repeat(301))
  expect(screen.getByText('301/300')).toBeTruthy()
  expect((send() as HTMLButtonElement).disabled).toBe(true)
})

// Other: on a decision with options he can still answer in his own words.
const OTHER = 'Other (type your answer)'

it('test_other_is_the_last_choice_only_when_there_are_options', async () => {
  stub()
  render(<AnswerControls code="D-1" />)
  await screen.findByLabelText('a) CSV')
  const radios = screen.getAllByRole('radio')
  expect(radios.map((r) => r.closest('label')!.textContent)).toEqual(['a) CSV', 'b) JSON', OTHER])
  expect(screen.queryByLabelText('Your answer')).toBeNull() // no text box until Other is picked
  cleanup()
  stub({}, dec({ options: [] }))
  render(<AnswerControls code="D-1" />)
  await screen.findByLabelText('Your answer')
  expect(screen.queryByLabelText(OTHER)).toBeNull()
})

it('test_other_needs_text_before_send_and_sends_his_words', async () => {
  const words = 'a, but only for the demo project'
  const f = stub({ 'POST /api/decisions/D-1/answer': { ...dec(), status: 'answered', answer: words,
    answered_by: 'human:owner', answered_via: 'loopboard', answered_at: Math.floor(Date.now() / 1000) } })
  const { container } = render(<AnswerControls code="D-1" />)
  await userEvent.click(await screen.findByLabelText(OTHER))
  const box = screen.getByLabelText('Your answer')
  expect((send() as HTMLButtonElement).disabled).toBe(true)
  await userEvent.type(box, '   ')
  expect((send() as HTMLButtonElement).disabled).toBe(true) // blank is no answer
  await userEvent.clear(box)
  await userEvent.type(box, `  ${words} `)
  expect(screen.getByText(`${words.length}/300`)).toBeTruthy()
  await userEvent.click(send())
  expect((await screen.findByRole('status')).textContent).toBe(`Answered: ${words} · in Loopboard · just now`)
  expect(posts(f)).toEqual([{ url: '/api/decisions/D-1/answer', body: { option: null, text: words, expected_seq: 7 } }])
  expect(container.querySelector('form')).toBeNull()
})

it('test_other_text_over_300_keeps_send_disabled', async () => {
  stub()
  render(<AnswerControls code="D-1" />)
  await userEvent.click(await screen.findByLabelText(OTHER))
  await userEvent.click(screen.getByLabelText('Your answer'))
  await userEvent.paste('x'.repeat(301))
  expect(screen.getByText('301/300')).toBeTruthy()
  expect((send() as HTMLButtonElement).disabled).toBe(true)
})

it('test_picking_an_option_after_other_hides_the_box_and_sends_the_option', async () => {
  const f = stub()
  render(<AnswerControls code="D-1" />)
  await userEvent.click(await screen.findByLabelText(OTHER))
  await userEvent.type(screen.getByLabelText('Your answer'), 'something else')
  await userEvent.click(screen.getByLabelText('b) JSON'))
  expect(screen.queryByLabelText('Your answer')).toBeNull()
  await userEvent.click(send())
  await screen.findByRole('status')
  expect(posts(f)[0].body).toEqual({ option: 'b', text: null, expected_seq: 7 })
})

// The task page shows one decision twice (the answer box and its Decisions row): each label names its own box.
it('test_two_forms_for_one_code_label_their_own_text_box', async () => {
  stub()
  const { container } = render(<><AnswerControls code="D-1" /><AnswerControls code="D-1" /></>)
  await waitFor(() => expect(container.querySelectorAll('form')).toHaveLength(2))
  const [first, second] = Array.from(container.querySelectorAll('form'))
  await userEvent.click(within(first).getByLabelText(OTHER))
  await userEvent.click(within(second).getByLabelText(OTHER))
  const boxes = screen.getAllByLabelText('Your answer')
  expect(boxes).toHaveLength(2)
  expect(first.contains(boxes[0]) && second.contains(boxes[1])).toBe(true)
})

it('test_decision_row_shows_the_typed_answer_and_marks_no_option', () => {
  const words = 'neither: ship both formats'
  const { container } = render(<DecisionRow decision={dec({ status: 'answered', answer: words, pick: null,
    answered_by: 'human:owner', answered_via: 'loopboard', answered_at: 1 })} />)
  expect(container.querySelector('.answer')!.textContent).toBe(words)
  expect(container.querySelector('.options .rec-tag')).toBeNull()
})

// The agent's pick is tagged on its own choice, in words; nothing is chosen for him.
const optionLabels = (form: HTMLElement) =>
  Array.from(form.querySelectorAll('.answer-option')).map((l) => ({
    text: l.textContent, tagged: l.querySelector('.rec-tag')?.textContent ?? null,
    checked: (l.querySelector('input') as HTMLInputElement).checked,
  }))

it('test_the_agents_pick_shows_a_recommended_tag_on_that_choice_only', async () => {
  stub({}, dec({ options: ['a) CSV', 'b) JSON', 'c) Both'], pick: 'b' }))
  const { container } = render(<AnswerControls code="D-1" />)
  await screen.findByRole('radio', { name: 'b) JSON Recommended' })
  expect(optionLabels(container.querySelector('form')!)).toEqual([
    { text: 'a) CSV', tagged: null, checked: false },
    { text: 'b) JSON Recommended', tagged: 'Recommended', checked: false },
    { text: 'c) Both', tagged: null, checked: false },
    { text: OTHER, tagged: null, checked: false },
  ])
  expect((send() as HTMLButtonElement).disabled).toBe(true) // not preselected: he still taps to choose
})

it('test_a_text_pick_tags_the_option_with_that_text', async () => {
  stub({}, dec({ pick: 'a) CSV' }))
  const { container } = render(<AnswerControls code="D-1" />)
  await screen.findByRole('radio', { name: 'a) CSV Recommended' })
  expect(container.querySelectorAll('.rec-tag')).toHaveLength(1)
})

it('test_no_tag_when_there_is_no_pick_or_it_names_nothing', async () => {
  for (const pick of [null, 'd', 'maybe']) {
    stub({}, dec({ pick }))
    const { container } = render(<AnswerControls code="D-1" />)
    await screen.findByLabelText('a) CSV')
    expect(container.querySelector('.rec-tag')).toBeNull()
    cleanup()
    resetAnswerFlag()
  }
})

it('test_decision_row_tags_the_pick_on_the_open_and_the_answered_row_alike', async () => {
  const opts = { options: ['a) CSV', 'b) JSON', 'c) Both'], pick: 'b' }
  const tagged = (c: HTMLElement) => Array.from(c.querySelectorAll('.options li')).map((li) =>
    li.querySelector('.rec-tag') ? li.textContent : null)
  const done = render(<DecisionRow decision={dec({ ...opts, status: 'answered', answer: 'JSON',
    answered_by: 'human:owner', answered_via: 'telegram', answered_at: 1 })} />)
  expect(tagged(done.container)).toEqual([null, 'b) JSON Recommended', null])
  expect(done.container.textContent).not.toContain('picked')
  cleanup()
  stub({}, dec(opts))
  const open = render(<DecisionRow decision={dec(opts)} />)
  await screen.findByRole('radio', { name: 'b) JSON Recommended' })
  expect(tagged(open.container)).toEqual([null, 'b) JSON Recommended', null])
})

it('test_decision_row_says_a_text_only_pick_is_recommended', () => {
  const { container } = render(<DecisionRow decision={dec({ options: [], pick: 'ship it Friday', status: 'answered',
    answer: 'ok', answered_at: 1 })} />)
  expect(container.querySelector('.rec-text')!.textContent).toBe('Recommended: ship it Friday')
})

it('the task and epic Decisions rows get the same controls when the decision is open', async () => {
  stub()
  render(<DecisionRow decision={dec()} />)
  expect(await screen.findByRole('button', { name: 'Send answer' })).toBeTruthy()
})

const ask = { ask_kind: 'decide', question: 'Which format?', answer_how: 'Reply in chat', reply_code: 'D-1' } as never

it('with the controls on, the hint replaces the plain answer_how line, and nothing sends him to a chat (loopboard#130)', async () => {
  stub()
  render(<AnswerBox ask={ask} />)
  expect(await screen.findByText('Pick one, then Send answer.')).toBeTruthy()
  expect(screen.queryByText('Reply in chat')).toBeNull()
  expect(screen.getByText(WORDS.asker)).toBeTruthy()
  expect(document.body.textContent).not.toMatch(/telegram|in chat/i)
})

it('a text-only decision gets the typing hint', async () => {
  stub({}, dec({ options: [] }))
  render(<AnswerControls code="D-1" />)
  expect(await screen.findByText('Type your answer, then Send answer.')).toBeTruthy()
})

it('after an answer the hint and the Copy chip are gone', async () => {
  stub()
  render(<AnswerControls code="D-1" />)
  await userEvent.click(await screen.findByLabelText('a) CSV'))
  await userEvent.click(send())
  await screen.findByRole('status')
  expect(screen.queryByText(/Pick one/)).toBeNull()
  expect(screen.queryByRole('button', { name: 'Copy D-1' })).toBeNull()
})

// A decision owned by its source (Kanban card, Paperclip issue, GitHub PR) is answered there: a link, no form.
it('test_source_owned_decision_links_out_instead_of_a_form', async () => {
  const d = dec({ target: 'github:acme/web#7',
    answer_at: { source: 'github', ref: 'acme/web#7', url: 'https://github.com/acme/web/pull/7' } })
  const f = stub({}, d)
  const onLive = vi.fn()
  const { container } = render(<AnswerControls code="D-1" onLive={onLive} />)
  const link = await screen.findByRole('link', { name: 'GitHub acme/web#7 ↗' })
  expect(link.getAttribute('href')).toBe('https://github.com/acme/web/pull/7')
  expect(link.getAttribute('target')).toBe('_blank')
  expect(container.querySelector('.answer-at')!.textContent).toBe(`${ANSWER_AT.lead} GitHub acme/web#7 ↗`)
  expect(container.querySelector('form')).toBeNull()
  expect(onLive).not.toHaveBeenCalledWith(true) // the plain how line (reply in Telegram) stays
  expect(posts(f)).toHaveLength(0)
})

// A Hermes ask's target only says where Hermes posts the answer afterwards: the form stays, with a plain line.
it('test_hermes_ask_with_a_target_keeps_the_form_and_names_where_the_answer_is_posted', async () => {
  const d = dec({ target: 'github:o/r#1', answer_at: null,
    answer_posted_to: { source: 'github', ref: 'o/r#1', url: 'https://github.com/o/r/issues/1' } })
  const f = stub({}, d)
  const onLive = vi.fn()
  const { container } = render(<AnswerControls code="D-1" onLive={onLive} />)
  await userEvent.click(await screen.findByLabelText('b) JSON'))
  const line = container.querySelector('.answer-posted-to')!
  expect(line.textContent).toBe(`${ANSWER_POSTED_TO.lead} GitHub o/r#1 ↗`)
  const link = within(line as HTMLElement).getByRole('link', { name: 'GitHub o/r#1 ↗' })
  expect(link.getAttribute('href')).toBe('https://github.com/o/r/issues/1')
  expect(container.querySelector('.answer-at')).toBeNull()
  expect(onLive).toHaveBeenCalledWith(true)
  await userEvent.click(send())
  await screen.findByRole('status')
  expect(posts(f)).toHaveLength(1)
})

it('test_posted_to_target_without_a_url_is_plain_text', async () => {
  stub({}, dec({ target: 'paperclip:ACME-12', answer_posted_to: { source: 'paperclip', ref: 'ACME-12', url: null } }))
  const { container } = render(<AnswerControls code="D-1" />)
  await screen.findByLabelText('b) JSON')
  expect(container.querySelector('.answer-posted-to')!.textContent).toBe(`${ANSWER_POSTED_TO.lead} Paperclip ACME-12`)
  expect(container.querySelector('.answer-posted-to a')).toBeNull()
})

it('test_source_owned_decision_without_a_url_names_the_source', async () => {
  stub({}, dec({ target: 'kanban:t_abc12345', answer_at: { source: 'kanban', ref: 't_abc12345', url: null } }))
  const { container } = render(<AnswerControls code="D-1" />)
  await waitFor(() => expect(container.querySelector('.answer-at')).not.toBeNull())
  expect(container.querySelector('.answer-at')!.textContent).toBe(`${ANSWER_AT.lead} Kanban card t_abc12345`)
  expect(container.querySelector('a')).toBeNull()
})
