import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NeedsYou from './NeedsYou'
import { resetAnswerFlag } from '../answerFlag'
import { clearToken } from '../token'
import { json, mockWidth, needsRow, posts, stubApi, taskView, urls } from '../test/api'
import type { Decision } from '../types'

beforeEach(() => { clearToken(); resetAnswerFlag(); mockWidth(390) })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const ROW = needsRow('DEMO-1', 'decide', { reply_code: 'D-1', answer_how: 'Reply to your agent:' })
const dec = (code: string, extra: Partial<Decision> = {}): Decision => ({
  id: 1, reply_code: code, question: 'Which format?', status: 'open', task_key: 'DEMO-1', options: ['a) CSV', 'b) JSON'],
  pick: null, target: null, answer: null, answered_by: null, answered_via: null, answered_at: null,
  outcome_evidence: null, seq: 7, ...extra,
})
const answered = (code: string) => ({
  ...dec(code), status: 'answered', answer: 'JSON', answered_by: 'human:owner', answered_via: 'loopboard',
  answered_at: Math.floor(Date.now() / 1000),
})
const ON = { '/api/health': { ok: true, principal: 'owner', answer_enabled: true } }
const stub = (extra: Record<string, unknown> = {}) =>
  stubApi({
    ...ON,
    '/api/needs-you': [ROW],
    'GET /api/decisions/D-1': dec('D-1'),
    'POST /api/decisions/D-1/answer': answered('D-1'),
    ...extra,
  })
const needsYouCalls = (f: ReturnType<typeof stubApi>) => urls(f).filter((u) => u.startsWith('/api/needs-you')).length
// A complete task-detail response, as the embedded desktop panel reads it.
const taskDetail = (n: number, extra: Record<string, unknown> = {}) => ({
  ...taskView(n, 'review', extra), merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1,
  links: [], events: [],
})
const settle = () => new Promise((r) => setTimeout(r, 0))

it('test_controls_show_on_narrow_card', async () => {
  stub()
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  await waitFor(() => expect(li.querySelector('form.answer-form')).not.toBeNull())
  expect(li.querySelector('.how')).toBeNull()
})

it('test_option_pick_and_send_posts_once', async () => {
  const f = stub()
  render(<NeedsYou />)
  await userEvent.click(await screen.findByLabelText('b) JSON'))
  await userEvent.click(screen.getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(posts(f)).toHaveLength(1))
  expect(posts(f)[0].url).toBe('/api/decisions/D-1/answer')
  expect(posts(f)[0].body).toEqual({ option: 'b', text: null, expected_seq: 7 })
})

it('test_answer_reloads_list_and_announces', async () => {
  // The reload still reports the answered row as waiting (its source item is still open).
  let calls = 0
  let release: (v: unknown) => void = () => {}
  const f = stub({
    '/api/needs-you': () => (++calls === 1 ? [ROW] : new Promise((r) => { release = r })),
  })
  const seen = vi.fn()
  window.addEventListener('loopboard:refresh', seen)
  render(<NeedsYou />)
  await userEvent.click(await screen.findByLabelText('a) CSV'))
  await userEvent.click(screen.getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(needsYouCalls(f)).toBe(2))
  expect(await screen.findByRole('status')).toBeTruthy()
  expect(screen.getByText('Title DEMO-1')).toBeTruthy()
  expect(seen).toHaveBeenCalledTimes(1)
  release([ROW])
  await waitFor(() => expect(screen.queryByText('Title DEMO-1')).toBeNull())
  expect(document.querySelector('.top .s')!.textContent).toBe('0 items waiting on you · oldest first')
  expect(seen).toHaveBeenCalledTimes(1)
  window.removeEventListener('loopboard:refresh', seen)
})

it('test_no_double_form_on_wide', async () => {
  mockWidth(1280)
  stub({
    '/api/tasks/DEMO-1': taskDetail(1, {
      ask: { ask_kind: 'decide', question: 'Which format?', answer_how: 'Reply to your agent:', reply_code: 'D-1',
        auto: false, missing_question: false },
    }),
  })
  const { container } = render(<NeedsYou selected="DEMO-1" />)
  await screen.findByRole('heading', { name: 'Your answer' })
  await waitFor(() => expect(container.querySelectorAll('form.answer-form')).toHaveLength(1))
  expect(container.querySelector('.l form.answer-form')).not.toBeNull()
  expect(container.querySelector('.r form.answer-form')).toBeNull()
})

it('test_no_double_form_on_wide_epic_decision', async () => {
  mockWidth(1280)
  const epic = needsRow('DEMO-E1', 'decide', { kind: 'epic', reply_code: 'D-1' })
  stub({ '/api/needs-you': [epic] })
  const { container } = render(<NeedsYou selected="DEMO-E1" />)
  await screen.findByRole('heading', { name: 'Your answer' })
  await waitFor(() => expect(container.querySelectorAll('.l form.answer-form')).toHaveLength(1))
  expect(container.querySelectorAll('.r form.answer-form')).toHaveLength(0)
})

it('test_switch_off_shows_no_controls', async () => {
  const f = stub({ '/api/health': { ok: true, principal: 'owner', answer_enabled: false } })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  await waitFor(() => expect(urls(f)).toContain('/api/health'))
  expect(li.querySelector('form')).toBeNull()
  expect(li.querySelector('.how')!.textContent).toContain('Reply to your agent:')
})

it('test_option_click_keeps_selection', async () => {
  mockWidth(1280)
  window.location.hash = '#/inbox?tab=needs&sel=DEMO-1'
  const other = needsRow('DEMO-2', 'decide', { reply_code: 'D-2' })
  stub({
    '/api/needs-you': [ROW, other],
    '/api/tasks/DEMO-1': taskDetail(1),
    '/api/tasks/DEMO-2': taskDetail(2),
    'GET /api/decisions/D-2': dec('D-2', { options: ['x) Yes', 'y) No'], task_key: 'DEMO-2' }),
  })
  const { container } = render(<NeedsYou selected="DEMO-1" />)
  const li2 = (await screen.findByText('Title DEMO-2')).closest('li')!
  await userEvent.click(await within(li2).findByLabelText('y) No'))
  expect(window.location.hash).toBe('#/inbox?tab=needs&sel=DEMO-1')
  await waitFor(() => expect(container.querySelector('.r')!.textContent).toContain('Task 1'))
  expect(container.querySelector('.r')!.textContent).not.toContain('Task 2')
})

it('test_unregistered_code_keeps_reply_instructions', async () => {
  const code = 'merge demo#7'
  const row = needsRow('DEMO-1', 'review', { reply_code: code, answer_how: 'Reply to your agent:' })
  const f = stub({
    '/api/needs-you': [row],
    [`GET /api/decisions/${encodeURIComponent(code)}`]: json({ detail: 'not found' }, 404),
  })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  await waitFor(() => expect(urls(f)).toContain(`/api/decisions/${encodeURIComponent(code)}`))
  await settle()
  expect(li.querySelector('form')).toBeNull()
  expect(li.querySelector('.how')!.textContent).toContain('Reply to your agent:')
  expect(within(li).getByRole('button', { name: `Copy ${code}` })).toBeTruthy()
})

it('test_confirm_row_with_stored_code_has_no_form', async () => {
  const row = needsRow('DEMO-1', 'decide', {
    reply_code: 'D-1', reasons: ['awaiting your confirmation'], answer_how: 'Reply to your agent:',
  })
  const f = stub({ '/api/needs-you': [row] })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  await settle()
  expect(within(li).getByRole('button', { name: 'Confirm done' })).toBeTruthy()
  expect(li.querySelector('form')).toBeNull()
  expect(li.querySelector('.how')!.textContent).toContain('Reply to your agent:')
  expect(urls(f).some((u) => u.startsWith('/api/decisions/'))).toBe(false)
})

it('test_next_question_on_same_card_starts_fresh', async () => {
  let calls = 0
  const next = needsRow('DEMO-1', 'decide', { reply_code: 'D-2' })
  const f = stub({
    '/api/needs-you': () => (++calls === 1 ? [ROW] : [next]),
    'GET /api/decisions/D-2': dec('D-2', { options: ['x) Yes', 'y) No'], seq: 9 }),
    'POST /api/decisions/D-2/answer': answered('D-2'),
  })
  render(<NeedsYou />)
  await userEvent.click(await screen.findByLabelText('a) CSV'))
  await userEvent.click(screen.getByRole('button', { name: 'Send answer' }))
  const yes = await screen.findByLabelText('x) Yes')
  expect(screen.queryByRole('status')).toBeNull()
  expect((yes as HTMLInputElement).checked).toBe(false)
  expect((screen.getByLabelText('y) No') as HTMLInputElement).checked).toBe(false)
  await userEvent.click(yes)
  await userEvent.click(screen.getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(posts(f)).toHaveLength(2))
  expect(posts(f)[1].url).toBe('/api/decisions/D-2/answer')
  expect(posts(f)[1].body).toEqual({ option: 'a', text: null, expected_seq: 9 })
})
