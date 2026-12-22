import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NeedsYou from './NeedsYou'
import AnswerControls, { SEND_TIMEOUT_MS } from '../components/AnswerControls'
import { act } from '@testing-library/react'
import { resetAnswerFlag } from '../answerFlag'
import { clearToken } from '../token'
import { mockWidth, needsRow, openRow, PROJECTS, stubApi, urls } from '../test/api'

const ON = { '/api/health': { answer_enabled: true }, '/api/projects': PROJECTS }
const OPEN = { id: 1, reply_code: 'DEMO-1', question: 'Which format?', status: 'open', task_key: 'DEMO-1',
  options: ['a) CSV', 'b) JSON'], pick: null, target: null, answer: null, answered_by: null, answered_via: null,
  answered_at: null, outcome_evidence: null, seq: 7 }
const decideRow = needsRow('DEMO-1', 'decide', { decision: OPEN, reply_code: 'DEMO-1', waiting_since: 100 })

beforeEach(() => { clearToken(); resetAnswerFlag(); window.location.hash = '#/inbox?tab=needs' })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

it('test_sort_newest_sends_desc_and_keeps_it_in_the_url', async () => {
  mockWidth(390)
  window.location.hash = '#/inbox?tab=needs&sort=newest'
  const f = stubApi({ '/api/needs-you': [decideRow], ...ON })
  render(<NeedsYou />)
  await screen.findByText('Title DEMO-1')
  expect(urls(f).some((u) => u.startsWith('/api/needs-you') && u.includes('sort=desc'))).toBe(true)
  expect((screen.getByLabelText('Sort') as HTMLSelectElement).value).toBe('newest')
})

it('test_oldest_is_the_default_and_adds_no_sort_word', async () => {
  mockWidth(390)
  const f = stubApi({ '/api/needs-you': [decideRow], ...ON })
  render(<NeedsYou />)
  await screen.findByText('Title DEMO-1')
  expect(urls(f).filter((u) => u.startsWith('/api/needs-you')).every((u) => !u.includes('sort='))).toBe(true)
})

it('test_project_filter_is_in_the_url_and_all_projects_is_offered', async () => {
  mockWidth(390)
  const f = stubApi({ '/api/needs-you': [decideRow], ...ON })
  render(<NeedsYou />)
  await screen.findByText('Title DEMO-1')
  const sel = screen.getByLabelText('Project') as HTMLSelectElement
  expect(within(sel).getByRole('option', { name: 'All projects' })).toBeTruthy()
  expect(within(sel).getByRole('option', { name: 'SAMPLE' })).toBeTruthy()
  await userEvent.setup().selectOptions(sel, 'SAMPLE')
  await waitFor(() => expect(window.location.hash).toContain('project=SAMPLE'))
  await waitFor(() => expect(urls(f)).toContain('/api/needs-you?project=SAMPLE&limit=20'))
})

it('test_answered_row_leaves_at_once_and_send_recovers_after_an_error', async () => {
  mockWidth(390)
  let fail = true
  let rows = [decideRow]
  stubApi({ '/api/needs-you': () => rows, ...ON, 'POST /api/decisions/DEMO-1/answer': () => {
    if (fail) return new Response(JSON.stringify({ error: 'boom' }), { status: 500 })
    rows = []
    return { ...OPEN, status: 'answered', answer: 'b) JSON', answered_by: 'owner', answered_via: 'Loopboard', answered_at: 1 }
  } })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  openRow(li)
  const user = userEvent.setup()
  await user.click(await within(li).findByLabelText('b) JSON'))
  await user.click(within(li).getByRole('button', { name: 'Send answer' }))
  // a failed send is not stuck: the button comes back and can be used again
  await within(li).findByRole('alert')
  expect(within(li).getByRole('button', { name: 'Send answer' })).toBeTruthy()
  fail = false
  await user.click(within(li).getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(screen.queryByText('Title DEMO-1')).toBeNull())
  expect(screen.getByRole('status').textContent).toContain('Answer saved for DEMO-1')
})

it('test_answer_from_another_pane_removes_the_list_row', async () => {
  mockWidth(390)
  let rows = [decideRow]
  stubApi({ '/api/needs-you': () => rows, ...ON, 'GET /api/decisions/DEMO-1': OPEN,
    'POST /api/decisions/DEMO-1/answer': () => {
      rows = []
      return { ...OPEN, status: 'answered', answer: 'b) JSON', answered_by: 'owner', answered_via: 'Loopboard', answered_at: 1 }
    } })
  render(<><NeedsYou /><section aria-label="Task page"><AnswerControls code="DEMO-1" /></section></>)
  await screen.findByText('Title DEMO-1')
  const page = within(screen.getByRole('region', { name: 'Task page' }))
  const user = userEvent.setup()
  await user.click(await page.findByLabelText('b) JSON'))
  await user.click(page.getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(screen.queryByText('Title DEMO-1')).toBeNull())
})

it('test_stalled_send_times_out_and_can_be_retried', async () => {
  mockWidth(390)
  vi.useFakeTimers({ shouldAdvanceTime: true })
  stubApi({ '/api/needs-you': [decideRow], ...ON, 'POST /api/decisions/DEMO-1/answer': () => new Promise(() => {}) })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  openRow(li)
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
  await user.click(await within(li).findByLabelText('b) JSON'))
  await user.click(within(li).getByRole('button', { name: 'Send answer' }))
  expect(within(li).getByRole('button', { name: 'Sending…' })).toBeTruthy()
  await act(async () => { vi.advanceTimersByTime(SEND_TIMEOUT_MS + 100) })
  await within(li).findByRole('alert')
  expect(within(li).getByRole('button', { name: 'Send answer' })).toBeTruthy()
  vi.useRealTimers()
})
