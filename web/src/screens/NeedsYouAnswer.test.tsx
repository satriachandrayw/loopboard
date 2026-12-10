import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NeedsYou from './NeedsYou'
import { resetAnswerFlag } from '../answerFlag'
import { clearToken } from '../token'
import { mockWidth, needsRow, posts, stubApi, taskView, urls } from '../test/api'
import { REFRESH_EVENT } from '../format'

// Answer controls on the Needs-you list card (E21). The desktop split shows the decision read-only.
const ON = { '/api/health': { answer_enabled: true } }
const OPEN = { id: 1, reply_code: 'DEMO-1', question: 'Which format?', status: 'open', task_key: 'DEMO-1',
  options: ['a) CSV', 'b) JSON'], pick: null, target: null, answer: null, answered_by: null, answered_via: null,
  answered_at: null, outcome_evidence: null, seq: 7 }
const decisionRoute = (view: unknown) => ({ 'GET /api/decisions/DEMO-1': view })
const decisionRow = needsRow('DEMO-1', 'decide', { reply_code: 'DEMO-1' })

beforeEach(() => { clearToken(); resetAnswerFlag() })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers() })

it('test_controls_show_on_narrow_card', async () => {
  mockWidth(390)
  stubApi({ '/api/needs-you': [decisionRow], ...ON, ...decisionRoute(OPEN) })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  expect(await within(li).findByRole('form', { name: /answer/i })).toBeTruthy()
  expect(within(li).getByRole('button', { name: 'Send answer' })).toBeTruthy()
  // the plain how line is replaced by the controls' own hint: no duplicate
  expect(li.querySelector('.how')).toBeNull()
})

it('test_option_pick_and_send_posts_once', async () => {
  mockWidth(390)
  const f = stubApi({ '/api/needs-you': [decisionRow], ...ON, ...decisionRoute(OPEN),
    'POST /api/decisions/DEMO-1/answer': { ...OPEN, status: 'answered', answer: 'b) JSON', answered_by: 'owner',
      answered_via: 'Loopboard', answered_at: Math.floor(Date.now() / 1000) } })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  const user = userEvent.setup()
  await user.click(await within(li).findByLabelText('b) JSON'))
  await user.click(within(li).getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(posts(f)).toEqual([{ url: '/api/decisions/DEMO-1/answer', body: { option: 'b', text: null, expected_seq: 7 } }]))
  expect(posts(f)).toHaveLength(1)
})

it('test_answer_reloads_list_and_announces', async () => {
  mockWidth(390)
  let rows = [decisionRow]
  const f = stubApi({ '/api/needs-you': () => rows, ...ON, ...decisionRoute(OPEN),
    'POST /api/decisions/DEMO-1/answer': () => { rows = []; return { ...OPEN, status: 'answered', answer: 'b) JSON',
      answered_by: 'owner', answered_via: 'Loopboard', answered_at: Math.floor(Date.now() / 1000) } } })
  const heard = vi.fn()
  window.addEventListener(REFRESH_EVENT, heard)
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  const user = userEvent.setup()
  await user.click(await within(li).findByLabelText('b) JSON'))
  await user.click(within(li).getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(heard).toHaveBeenCalled())
  await waitFor(() => expect(urls(f).filter((u) => u === '/api/needs-you').length).toBeGreaterThanOrEqual(2))
  await waitFor(() => expect(screen.queryByText('Title DEMO-1')).toBeNull())
  window.removeEventListener(REFRESH_EVENT, heard)
})

it('test_no_double_form_on_wide', async () => {
  mockWidth(1280)
  stubApi({ '/api/needs-you': [decisionRow], ...ON, ...decisionRoute(OPEN),
    '/api/tasks/DEMO-1': { ...taskView(1, 'todo', { summary: 'Title DEMO-1', description: 'Task context.' }),
      merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1, links: [], events: [],
      ask: { ...decisionRow } } })
  render(<NeedsYou selected="DEMO-1" />)
  await screen.findByText('Task context.')
  await waitFor(() => expect(document.querySelectorAll('.card.ask form.answer-form')).toHaveLength(1))
  expect(document.querySelectorAll('form.answer-form')).toHaveLength(1)
  // the side panel shows the question read-only: no second Send answer
  expect(Array.from(document.querySelectorAll('button')).filter((b) => b.textContent === 'Send answer')).toHaveLength(1)
})

it('test_switch_off_shows_no_controls', async () => {
  mockWidth(390)
  const f = stubApi({ '/api/needs-you': [decisionRow], '/api/health': { answer_enabled: false }, ...decisionRoute(OPEN) })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  await waitFor(() => expect(urls(f)).toContain('/api/health'))
  expect(within(li).queryByRole('button', { name: 'Send answer' })).toBeNull()
  expect(urls(f).some((u) => u.startsWith('/api/decisions/'))).toBe(false)
  // today's plain how line is still there
  expect(li.querySelector('.how')!.textContent).toContain('Reply to your agent:')
})

it('test_option_click_keeps_selection', async () => {
  mockWidth(1280)
  const other = needsRow('DEMO-2', 'decide', { reply_code: 'DEMO-2' })
  stubApi({ '/api/needs-you': [decisionRow, other], ...ON, ...decisionRoute(OPEN),
    'GET /api/decisions/DEMO-2': { ...OPEN, reply_code: 'DEMO-2', id: 2 },
    '/api/tasks/DEMO-2': { ...taskView(2, 'todo', { summary: 'Title DEMO-2' }), merged_into: null,
      done_confirmed_at: null, created_at: 1, updated_at: 1, links: [], events: [], ask: null } })
  window.location.hash = '#/inbox/needs?sel=DEMO-2'
  render(<NeedsYou selected="DEMO-2" />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  const before = window.location.hash
  const option = await within(li).findByLabelText('b) JSON')
  fireEvent.click(option)
  expect(window.location.hash).toBe(before)
})
