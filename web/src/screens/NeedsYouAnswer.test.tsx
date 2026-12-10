import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NeedsYou from './NeedsYou'
import { resetAnswerFlag } from '../answerFlag'
import { clearToken } from '../token'
import { mockWidth, needsRow, posts, stubApi, taskView, urls } from '../test/api'
import type { Decision } from '../types'

beforeEach(() => { clearToken(); resetAnswerFlag(); mockWidth(390) })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const ROW = needsRow('DEMO-1', 'decide', { reply_code: 'D-1', answer_how: 'Reply to your agent:' })
const dec: Decision = {
  id: 1, reply_code: 'D-1', question: 'Which format?', status: 'open', task_key: 'DEMO-1', options: ['a) CSV', 'b) JSON'],
  pick: null, target: null, answer: null, answered_by: null, answered_via: null, answered_at: null,
  outcome_evidence: null, seq: 7,
}
const ON = { '/api/health': { ok: true, principal: 'owner', answer_enabled: true } }
const stub = (extra: Record<string, unknown> = {}) =>
  stubApi({
    ...ON,
    '/api/needs-you': [ROW],
    'GET /api/decisions/D-1': dec,
    'POST /api/decisions/D-1/answer': { ...dec, status: 'answered', answer: 'JSON', answered_by: 'human:owner',
      answered_via: 'loopboard', answered_at: Math.floor(Date.now() / 1000) },
    ...extra,
  })
const needsYouCalls = (f: ReturnType<typeof stubApi>) => urls(f).filter((u) => u.startsWith('/api/needs-you')).length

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
  const f = stub()
  const seen = vi.fn()
  window.addEventListener('loopboard:refresh', seen)
  render(<NeedsYou />)
  await userEvent.click(await screen.findByLabelText('a) CSV'))
  const before = needsYouCalls(f)
  await userEvent.click(screen.getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(needsYouCalls(f)).toBe(before + 1))
  expect(seen).toHaveBeenCalledTimes(1)
  window.removeEventListener('loopboard:refresh', seen)
})

it('test_no_double_form_on_wide', async () => {
  mockWidth(1280)
  stub({
    '/api/tasks/DEMO-1': taskView(1, 'review', {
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
  const other = needsRow('DEMO-2', 'decide', { reply_code: 'D-2' })
  stub({ '/api/needs-you': [ROW, other], '/api/tasks/DEMO-1': taskView(1, 'review'), '/api/tasks/DEMO-2': taskView(2, 'review') })
  window.location.hash = '#/inbox/needs/DEMO-1'
  render(<NeedsYou selected="DEMO-1" />)
  const hash = window.location.hash
  await userEvent.click(await screen.findByLabelText('a) CSV'))
  expect(window.location.hash).toBe(hash)
})
