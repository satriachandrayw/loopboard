// A question in words without a D-code, answered where it is shown (loopboard#130).
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import EpicDetail from './EpicDetail'
import NeedsYou from './NeedsYou'
import TaskDetail from './TaskDetail'
import { resetAnswerFlag } from '../answerFlag'
import { clearToken } from '../token'
import { resetNudgeFlag } from '../nudgeFlag'
import { epicCard, json, mockWidth, needsRow, openRow, posts, stubApi, taskView } from '../test/api'
import type { QuestionMessage, QuestionRead } from '../types'

const Q = 'Which shop goes first?'
const DESK = { agent: null, through: 'front-desk' }
const ask = { ask_kind: 'decide', question: Q, answer_how: 'Reply to your agent in chat:', reply_code: 'SHOP?', auto: false, missing_question: false, in_words: true, decision: null }
const row = needsRow('DEMO-1', 'decide', { ...ask })
const read = (x: Partial<QuestionRead> = {}): QuestionRead => ({ question: Q, code: 'SHOP?', answerable: true, choices: [], to: DESK, can_send: true, messages: [], ...x })
const said = (x: Partial<QuestionMessage> = {}): QuestionMessage => ({ id: 1, kind: 'answer', question: Q, reply_code: 'SHOP?', text: 'The second one', ...DESK,
  created_at: 1, delivered_at: null, acted_at: null, reply: null, reply_by: null, state: 'queued', ...x })
const task = (x: object = {}) => ({ ...taskView(1, 'todo', { waiting_on: 'human:owner' }), merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1,
  links: [], events: [], decisions: [], activity: [], activity_total: 0, ask, ...x })
const HEALTH = { '/api/health': { ok: true, answer_enabled: true } }
const sendBtn = (root: HTMLElement) => within(root).getByRole('button', { name: 'Send answer' }) as HTMLButtonElement

beforeEach(() => { clearToken(); resetAnswerFlag(); resetNudgeFlag() })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

// A board that takes the question off once it is answered.
function live(x: Partial<QuestionRead> = {}, extra: Record<string, unknown> = {}) {
  let out: QuestionMessage | null = null
  return stubApi({ ...HEALTH, '/api/needs-you': () => (out ? [] : [row]),
    'GET /api/tasks/DEMO-1/question': () => read(out ? { question: null, can_send: false, to: null } : x),
    'POST /api/tasks/DEMO-1/question': (_: string, i: RequestInit) => (out = said({ text: JSON.parse(String(i.body)).text })),
    '/api/tasks/DEMO-1': () => task(out ? { ask: null, waiting_on: 'agent:front-desk', question_messages: [out] } : {}), ...extra })
}

it('test_a_row_on_the_phone_takes_the_answer_and_says_who_gets_it', async () => {
  mockWidth(390)
  const f = live()
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  openRow(li)
  const box = await within(li).findByLabelText('Your answer')
  expect(li.textContent).toContain('No agent has this task yet, so it goes to Front desk, who hands it on.')
  expect(li.textContent).not.toMatch(/in chat|Copy/)
  expect(sendBtn(li).disabled).toBe(true)
  await userEvent.type(box, 'The second one')
  await userEvent.click(sendBtn(li))
  await waitFor(() => expect(posts(f)).toEqual([{ url: '/api/tasks/DEMO-1/question', body: { kind: 'answer', text: 'The second one', question: Q } }]))
  expect((await screen.findByText(/^Answer sent to Front desk\. DEMO-1/)).getAttribute('role')).toBe('status')
  await waitFor(() => expect(screen.queryByText('Title DEMO-1')).toBeNull())
})

it('test_the_panel_beside_the_list_answers_and_stays_with_the_answer', async () => {
  mockWidth(1280)
  live()
  const { container } = render(<NeedsYou />)
  await waitFor(() => expect(container.querySelector('.r form.qa')).toBeTruthy())
  const panel = container.querySelector('.r') as HTMLElement
  expect(container.querySelectorAll('form.qa')).toHaveLength(1)
  expect(panel.textContent).not.toContain('in chat')
  await userEvent.type(within(panel).getByLabelText('Your answer', { selector: 'textarea' }), 'The second one')
  await userEvent.click(sendBtn(panel))
  await waitFor(() => expect(container.querySelector('.l li.card')).toBeNull())
  expect(await within(panel).findByText('On its way to Front desk. The reply shows here.')).toBeTruthy()
  expect(panel.querySelector('.pn-text')!.textContent).toContain('The second one')
})

it('test_the_task_page_shows_the_reply', async () => {
  stubApi({ ...HEALTH, '/api/tasks/DEMO-1': task({ ask: null, question_messages: [
    said({ id: 3, state: 'acted', acted_at: 9, delivered_at: 8, reply: 'Opened the second shop.', agent: 'mira' }), said({ id: 2, kind: 'ask', text: 'Which shops?', state: 'acted', acted_at: 5, reply: 'Both.' })] }) })
  render(<TaskDetail taskKey="DEMO-1" />)
  const p = await screen.findByRole('region', { name: 'Your answer' })
  expect(within(p).getByText('Replied')).toBeTruthy()
  expect(within(p).getByRole('region', { name: 'Reply' }).textContent).toMatch(/^Front desk replied at .*Opened the second shop\.$/)
  expect(p.textContent).not.toContain('Which shops?')
  await userEvent.click(within(p).getByRole('button', { name: 'Show 1 earlier' }))
  expect(p.textContent).toContain('Which shops?')
})

it('test_he_can_ask_something_first_and_the_question_stays', async () => {
  const f = live({ to: { agent: 'mira', through: null } }, { 'POST /api/tasks/DEMO-1/question': said({ kind: 'ask' }), '/api/tasks/DEMO-1': task() })
  render(<TaskDetail taskKey="DEMO-1" />)
  await userEvent.click(await screen.findByRole('button', { name: 'Ask Mira something first' }))
  expect(screen.queryByRole('button', { name: 'Send answer' })).toBeNull() // one button sends one thing
  expect(document.body.textContent).toContain('This is not your answer: the question stays open.')
  await userEvent.type(screen.getByLabelText('Your message to Mira', { selector: 'textarea' }), 'Which shops?')
  await userEvent.click(screen.getByRole('button', { name: 'Send message' }))
  await waitFor(() => expect(posts(f)[0].body).toEqual({ kind: 'ask', text: 'Which shops?', question: Q }))
  expect(await screen.findByRole('button', { name: 'Send answer' })).toBeTruthy()
  expect(screen.getByText(Q)).toBeTruthy()
})

it('test_choices_are_choices_with_his_own_words_last', async () => {
  const f = live({ choices: ['Red', 'Blue'] }, { '/api/tasks/DEMO-1': task({ ask: { ...ask, auto: true, reply_code: null, choices: ['Red', 'Blue'] } }) })
  render(<TaskDetail taskKey="DEMO-1" />)
  await userEvent.click(await screen.findByLabelText('Blue'))
  expect(screen.getAllByText('Blue')).toHaveLength(1)
  await userEvent.click(screen.getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(posts(f)[0].body).toEqual({ kind: 'answer', text: 'Blue', question: Q }))
})

it('test_a_failed_send_keeps_his_words', async () => {
  for (const [status, error, words] of [[409, 'changed', /question changed/], [503, 'no_answer', /send it again in a minute/], [500, '', /did not send/]] as const) {
    live({}, { 'POST /api/tasks/DEMO-1/question': () => json({ error }, status), '/api/tasks/DEMO-1': task() })
    render(<TaskDetail taskKey="DEMO-1" />)
    await userEvent.type(await screen.findByLabelText('Your answer', { selector: 'textarea' }), 'The second one')
    await userEvent.click(screen.getByRole('button', { name: 'Send answer' }))
    expect((await screen.findByRole('alert')).textContent).toMatch(words)
    expect((screen.getByLabelText('Your answer', { selector: 'textarea' }) as HTMLTextAreaElement).value).toBe('The second one')
    cleanup()
  }
})

it('test_an_epic_page_answers_its_own_question', async () => {
  const f = stubApi({ ...HEALTH, '/api/epics/DEMO-E1/question': read(), 'POST /api/epics/DEMO-E1/question': said(),
    '/api/epics/DEMO-E1': { epic: epicCard(1, 'todo'), tasks: [], events: [], decisions: [], ask } })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await userEvent.type(await screen.findByLabelText('Your answer', { selector: 'textarea' }), 'Go')
  expect(document.body.textContent).toContain('No agent has this epic yet')
  await userEvent.click(screen.getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(posts(f)[0]).toEqual({ url: '/api/epics/DEMO-E1/question', body: { kind: 'answer', text: 'Go', question: Q } }))
})

it('test_where_nothing_can_be_sent_the_old_line_stays', async () => {
  live({ can_send: false, to: null, why: 'nudge_off' })
  render(<TaskDetail taskKey="DEMO-1" />)
  expect(await screen.findByText('Reply to your agent in chat:')).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Send answer' })).toBeNull()
})

it('test_a_merge_row_points_at_its_buttons', async () => {
  mockWidth(390)
  stubApi({ ...HEALTH, '/api/needs-you': [needsRow('DEMO-1', 'review', { question: 'Merge PR app#5?', answer_how: 'Reply to your agent:', reply_code: 'merge app#5', auto: true })] })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  openRow(li)
  expect(await within(li).findByText('Answer it with Merge, Send back or Close on its task.')).toBeTruthy()
  expect(li.textContent).not.toMatch(/Reply to your agent|Copy/)
})
