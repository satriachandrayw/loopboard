import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NeedsYou from './NeedsYou'
import { resetAnswerFlag } from '../answerFlag'
import { clearToken } from '../token'
import { mockWidth, needsRow, openRow, posts, stubApi, taskView, urls } from '../test/api'
import { REFRESH_EVENT } from '../format'

// Answer controls on the Needs-you list card (E21). In the desktop split the panel beside the list answers the selected one.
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
  openRow(li)
  expect(await within(li).findByRole('form', { name: /answer/i })).toBeTruthy()
  expect(within(li).getByRole('button', { name: 'Send answer' })).toBeTruthy()
  // the plain how line is replaced by the controls' own hint: no duplicate (once the form reports it is live)
  await waitFor(() => expect(li.querySelector('.how')).toBeNull())
})

it('test_option_pick_and_send_posts_once', async () => {
  mockWidth(390)
  const f = stubApi({ '/api/needs-you': [decisionRow], ...ON, ...decisionRoute(OPEN),
    'POST /api/decisions/DEMO-1/answer': { ...OPEN, status: 'answered', answer: 'b) JSON', answered_by: 'owner',
      answered_via: 'Loopboard', answered_at: Math.floor(Date.now() / 1000) } })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  openRow(li)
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
  openRow(li)
  const user = userEvent.setup()
  await user.click(await within(li).findByLabelText('b) JSON'))
  await user.click(within(li).getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(heard).toHaveBeenCalled())
  await waitFor(() => expect(urls(f).filter((u) => u.startsWith('/api/needs-you')).length).toBeGreaterThanOrEqual(2))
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
  // the panel beside the list answers it; its row opens a form of its own only when he asks for it (loopboard#130)
  await waitFor(() => expect(document.querySelectorAll('.r form.answer-form')).toHaveLength(1))
  expect(document.querySelectorAll('form.answer-form')).toHaveLength(1)
  expect(Array.from(document.querySelectorAll('button')).filter((b) => b.textContent === 'Send answer')).toHaveLength(1)
  openRow(document.querySelector('.l li.card')!)
  await waitFor(() => expect(document.querySelectorAll('.card.ask form.answer-form')).toHaveLength(1))
})

it('test_switch_off_shows_no_controls', async () => {
  mockWidth(390)
  const f = stubApi({ '/api/needs-you': [decisionRow], '/api/health': { answer_enabled: false }, ...decisionRoute(OPEN) })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  openRow(li)
  await waitFor(() => expect(urls(f)).toContain('/api/health'))
  expect(within(li).queryByRole('button', { name: 'Send answer' })).toBeNull()
  expect(urls(f).some((u) => u.startsWith('/api/decisions/'))).toBe(false)
  // today's plain how line is still there
  expect(li.querySelector('.how')!.textContent).toContain('Reply to your agent:')
})

it('test_no_form_keeps_the_plain_how_line_and_copy', async () => {
  // a reply code with no decision row (404): no form, so the card keeps today's how line and Copy button
  mockWidth(390)
  // The list carries decision: null for a code with no decision row, so the card reads no decision.
  const f = stubApi({ '/api/needs-you': [{ ...decisionRow, decision: null }], ...ON })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  openRow(li)
  await waitFor(() => expect(li.querySelector('.how')).not.toBeNull())
  expect(urls(f).some((u) => u.startsWith('/api/decisions/'))).toBe(false)
  expect(li.querySelector('.how')!.textContent).toContain('Reply to your agent:')
  expect(within(li).getByRole('button', { name: 'Copy DEMO-1' })).toBeTruthy()
  expect(within(li).queryByRole('button', { name: 'Send answer' })).toBeNull()
})

it('test_confirm_done_row_has_confirm_and_no_answer_controls', async () => {
  mockWidth(390)
  const confirmRow = needsRow('DEMO-3', 'confirm', { reply_code: 'D-3', reasons: ['awaiting your confirmation'] })
  const f = stubApi({ '/api/needs-you': [confirmRow], ...ON, ...decisionRoute(OPEN) })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-3')).closest('li')!
  expect(within(li).getByRole('button', { name: 'Confirm done' })).toBeTruthy()
  expect(within(li).queryByRole('button', { name: 'Send answer' })).toBeNull()
  expect(urls(f).some((u) => u.startsWith('/api/decisions/'))).toBe(false)
})

it('test_reused_card_shows_a_fresh_form_for_the_new_reply_code', async () => {
  // answer D-1; the reloaded list returns the same card with an open D-2: a fresh D-2 form, no D-1 answered line
  mockWidth(390)
  const d1 = needsRow('DEMO-1', 'decide', { reply_code: 'D-1' })
  const d2 = { ...d1, reply_code: 'D-2', question: 'Second question?' }
  let rows = [d1]
  const D1 = { ...OPEN, reply_code: 'D-1', id: 1, seq: 7 }
  const D2 = { ...OPEN, reply_code: 'D-2', id: 2, seq: 9, question: 'Second question?', options: ['a) Yes', 'b) No'] }
  const f = stubApi({ '/api/needs-you': () => rows, ...ON,
    'GET /api/decisions/D-1': D1, 'GET /api/decisions/D-2': D2,
    'POST /api/decisions/D-1/answer': () => { rows = [d2]; return { ...D1, status: 'answered', answer: 'b) JSON',
      answered_by: 'owner', answered_via: 'Loopboard', answered_at: Math.floor(Date.now() / 1000) } } })
  render(<NeedsYou />)
  const first = (await screen.findByText('Title DEMO-1')).closest('li')!
  openRow(first)
  const user = userEvent.setup()
  await user.click(await within(first).findByLabelText('b) JSON'))
  await user.click(within(first).getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(urls(f).some((u) => u.startsWith('/api/needs-you'))).toBe(true))
  const li = screen.getByText('Title DEMO-1').closest('li')!
  await waitFor(() => expect(within(li).getByLabelText('a) Yes')).toBeTruthy())
  expect(within(li).getByText('Second question?')).toBeTruthy()
  expect(li.querySelector('.answer-done')).toBeNull()
  expect((within(li).getByLabelText('a) Yes') as HTMLInputElement).checked).toBe(false)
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
  openRow(li)
  // Answer opens the form and selects the row; a click on an option after that moves nothing
  const before = window.location.hash
  expect(before).toContain('sel=DEMO-1')
  const option = await within(li).findByLabelText('b) JSON')
  fireEvent.click(option)
  expect(window.location.hash).toBe(before)
})

it('test_card_says_where_the_decision_was_asked', async () => {
  mockWidth(390)
  stubApi({ '/api/needs-you': [{ ...decisionRow, decision: { ...OPEN,
    asked_in: { kind: 'orca_chat', name: 'Demo board' } } }], ...decisionRoute(OPEN) })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  openRow(li)
  expect(within(li).getAllByText('Asked in the Orca chat “Demo board”')).toHaveLength(1)
})

it('test_card_with_no_known_place_shows_no_source_line', async () => {
  mockWidth(390)
  stubApi({ '/api/needs-you': [{ ...decisionRow, decision: OPEN }], ...decisionRoute(OPEN) })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  openRow(li)
  expect(within(li).queryByText(/^Asked (in|by)/)).toBeNull()
})
