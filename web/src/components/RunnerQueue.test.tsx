import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { activityText } from '../format'
import { clearToken } from '../token'
import { json, stubApi, taskView } from '../test/api'
import TaskDetail from '../screens/TaskDetail'
import type { TaskReview } from '../types'
import RunnerQueue from './RunnerQueue'
import { QUEUE } from '../runnerQueueCopy'
import { actionsPanel } from '../test/taskPage'

beforeEach(() => clearToken())
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const AT = 1_797_175_000

function msg(extra: Record<string, unknown> = {}) {
  return {
    id: 1, runner: 'orca', kind: 'send_back', target: 'orca:helper#7', task_key: 'DEMO-41', task_summary: 'Ship it',
    decision_code: null, text: 'The empty case fails.', created_by: 'human:owner@example.com', created_at: AT,
    delivered_at: null, delivered_evidence: null, acted_at: null, acted_evidence: null, state: 'queued', ...extra,
  }
}

function queue(extra: Record<string, unknown> = {}) {
  return { runner: 'orca', target: 'orca:helper#7', tracked_only: false, source_url: null, can_send: true, messages: [], ...extra }
}

const region = () => screen.findByRole('region', { name: QUEUE.heading })
const posts = (f: ReturnType<typeof stubApi>) => f.mock.calls
  .filter((c) => c[1]?.method === 'POST').map((c) => ({ url: String(c[0]), body: JSON.parse(String(c[1]!.body)) }))

it('test_send_back_queues_one_message_and_shows_it_queued', async () => {
  let sent = false
  const f = stubApi({
    'GET /api/tasks/DEMO-41/messages': () => queue({ messages: sent ? [msg()] : [] }),
    'POST /api/tasks/DEMO-41/messages': () => { sent = true; return json(msg(), 201) },
  })
  const changed = vi.fn()
  render(<RunnerQueue taskKey="DEMO-41" onChanged={changed} />)
  const r = await region()
  expect(within(r).getByText(QUEUE.goesTo('orca'))).toBeTruthy()
  expect(within(r).getByText(QUEUE.noMessages)).toBeTruthy()
  await userEvent.click(within(r).getByRole('button', { name: 'Send back' }))
  const submit = within(r).getByRole('button', { name: QUEUE.send.send_back })
  expect(submit.matches(':disabled')).toBe(true) // a send-back says what is wrong
  await userEvent.type(within(r).getByLabelText(QUEUE.textLabel.send_back), '  The empty case fails. ')
  await userEvent.click(submit)
  await waitFor(() => expect(within(r).getByText('Queued')).toBeTruthy())
  expect(posts(f)).toEqual([{ url: '/api/tasks/DEMO-41/messages', body: { kind: 'send_back', text: 'The empty case fails.' } }])
  expect(changed).toHaveBeenCalledTimes(1)
  expect(within(r).queryByLabelText(QUEUE.textLabel.send_back)).toBeNull() // the form closes after sending
})

it('test_a_cancel_may_go_without_words', async () => {
  const f = stubApi({
    'GET /api/tasks/DEMO-41/messages': queue(),
    'POST /api/tasks/DEMO-41/messages': () => json(msg({ kind: 'cancel', text: null }), 201),
  })
  render(<RunnerQueue taskKey="DEMO-41" />)
  const r = await region()
  await userEvent.click(within(r).getByRole('button', { name: 'Cancel' }))
  await userEvent.click(within(r).getByRole('button', { name: QUEUE.send.cancel }))
  await waitFor(() => expect(posts(f)).toEqual([{ url: '/api/tasks/DEMO-41/messages', body: { kind: 'cancel' } }]))
})

it('test_delivery_line_shows_queued_delivered_and_acted_on', async () => {
  stubApi({
    'GET /api/tasks/DEMO-41/messages': queue({ messages: [
      msg({ id: 2, kind: 'revise', text: 'Shorter copy', state: 'acted', delivered_at: AT + 60, delivered_evidence: 'turn queued in chat',
        acted_at: AT + 600, acted_evidence: 'orca item 7 in_progress' }),
      msg({ id: 1, state: 'delivered', delivered_at: AT + 60, delivered_evidence: 'turn queued in chat' }),
    ] }),
  })
  render(<RunnerQueue taskKey="DEMO-41" />)
  const r = await region()
  const [revise, back] = within(r).getAllByRole('listitem')
  expect(within(revise).getByText('Acted on', { selector: '.status' })).toBeTruthy()
  expect(revise.querySelector('.rq-when')!.textContent).toMatch(/^Queued .*Delivered .*Acted on .*WIB$/)
  expect(within(back).getByText('Delivered', { selector: '.status' })).toBeTruthy()
  expect(back.querySelector('.rq-when')!.textContent).not.toContain('Acted on')
})

it('test_paperclip_task_is_tracked_only_and_offers_nothing_to_send', async () => {
  stubApi({
    'GET /api/tasks/DEMO-41/messages': queue({ runner: null, target: null, tracked_only: true,
      source_url: 'https://paperclip.example/ACME-12' }),
  })
  render(<RunnerQueue taskKey="DEMO-41" />)
  const r = await region()
  expect(within(r).getByText(QUEUE.tracked, { exact: false })).toBeTruthy()
  expect(within(r).getByRole('link', { name: QUEUE.answerAt }).getAttribute('href')).toBe('https://paperclip.example/ACME-12')
  expect(within(r).queryByRole('button')).toBeNull()
})

it('test_only_the_owner_sees_the_buttons', async () => {
  stubApi({ 'GET /api/tasks/DEMO-41/messages': queue({ can_send: false, messages: [msg()] }) })
  render(<RunnerQueue taskKey="DEMO-41" />)
  const r = await region()
  expect(within(r).queryByRole('button')).toBeNull()
  expect(within(r).getByText('Queued')).toBeTruthy()
})

it('test_a_refusal_says_why', async () => {
  stubApi({
    'GET /api/tasks/DEMO-41/messages': queue(),
    'POST /api/tasks/DEMO-41/messages': () => json({ detail: 'no_runner' }, 409),
  })
  render(<RunnerQueue taskKey="DEMO-41" />)
  const r = await region()
  await userEvent.click(within(r).getByRole('button', { name: 'Cancel' }))
  await userEvent.click(within(r).getByRole('button', { name: QUEUE.send.cancel }))
  expect((await within(r).findByRole('alert')).textContent).toBe(QUEUE.refused.no_runner)
})

it('test_nothing_shows_for_a_task_no_agent_owns', async () => {
  stubApi({ 'GET /api/tasks/DEMO-41/messages': queue({ runner: null, target: null }) })
  const { container } = render(<RunnerQueue taskKey="DEMO-41" />)
  await waitFor(() => expect(container.innerHTML).toBe(''))
})

function detail(links: Record<string, unknown>[]) {
  return {
    ...taskView(41, 'todo', { summary: 'Ship it', reason: 'r', links_summary: {} }), merged_into: null, done_confirmed_at: null,
    created_at: 1, updated_at: 1, links, events: [], activity: [], activity_total: 0, docs: [], epic_docs: [], evidence: null,
  }
}

const LINK = { id: 9, ref: 'orca:helper#7', external_id: 'helper#7', title: 'Ship it', url: null, status_category: 'in_progress',
  category: 'in_progress', owner: null, waiting_on: null, merged_at: null, live_at: null }

it('test_task_page_loads_the_queue_only_for_a_task_an_agent_or_a_pr_owns', async () => {
  const f = stubApi({ 'GET /api/tasks/DEMO-41': detail([{ ...LINK, source: 'github-issues' }]), 'GET /api/tasks/DEMO-41/messages': queue() })
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByRole('region', { name: 'Brief' })
  expect(f.mock.calls.some((c) => String(c[0]).startsWith('/api/tasks/DEMO-41/messages'))).toBe(false)
  cleanup()
  stubApi({ 'GET /api/tasks/DEMO-41': detail([{ ...LINK, source: 'orca' }]), 'GET /api/tasks/DEMO-41/messages': queue() })
  render(<TaskDetail taskKey="DEMO-41" />)
  // The task page's actions panel (loopboard#55) sends what this queue offers.
  const panel = await actionsPanel()
  await waitFor(() => expect(within(panel).getByRole('button', { name: 'Ask to validate' }).matches(':disabled')).toBe(false))
})

it('test_activity_words_for_the_queue', () => {
  expect(activityText('task.message_queued', { kind: 'send_back', runner: 'orca' })).toBe('Sent back (Orca)')
  expect(activityText('task.message_queued', { kind: 'revise', runner: 'hermes' })).toBe('Asked for revision (Hermes)')
  // A note to one of Hermes's cards names it; one on a task no agent record holds names no runner (#77).
  expect(activityText('task.message_queued', { kind: 'comment', runner: 'hermes', target: 'kanban:k_1' })).toBe('Sent to the agent (Hermes)')
  expect(activityText('task.message_queued', { kind: 'comment', runner: 'hermes', target: 'task:DEMO-41' })).toBe('Sent to the agent')
  expect(activityText('task.message_delivered', {})).toBe('Delivered to the agent')
  expect(activityText('task.message_acted', {})).toBe('Agent acted on it')
})

const REVIEW: TaskReview = { pr: 'github:acme/app#5', url: 'https://github.com/acme/app/pull/5', runner: 'hermes',
  target: 'github:acme/app#5', relay: 'paperclip:OPS-14' }

it('test_a_pr_waiting_on_me_gets_merge_send_back_and_close_even_on_a_paperclip_task', async () => {
  const f = stubApi({
    'GET /api/tasks/DEMO-41/messages': queue({ runner: null, target: null, tracked_only: true,
      source_url: 'https://paperclip.example/OPS-14', review: REVIEW }),
    'POST /api/tasks/DEMO-41/messages': () => json(msg({ kind: 'merge', text: null, ...REVIEW }), 201),
  })
  render(<RunnerQueue taskKey="DEMO-41" />)
  const r = await region()
  expect(within(r).getByRole('link', { name: QUEUE.reviewLink('github:acme/app#5') }).getAttribute('href'))
    .toBe('https://github.com/acme/app/pull/5')
  expect(within(r).getByText(QUEUE.reviewGoesTo(REVIEW), { exact: false })).toBeTruthy()
  expect(within(r).getAllByRole('button').map((b) => b.textContent)).toEqual(['Merge', 'Send back', 'Close', 'Ask to validate'])
  await userEvent.click(within(r).getByRole('button', { name: 'Merge' }))
  await userEvent.click(within(r).getByRole('button', { name: QUEUE.send.merge }))
  await waitFor(() => expect(posts(f)).toEqual([{ url: '/api/tasks/DEMO-41/messages', body: { kind: 'merge' } }]))
})

it('test_a_pr_on_an_agent_owned_task_adds_review_actions_to_the_task_actions', async () => {
  stubApi({ 'GET /api/tasks/DEMO-41/messages': queue({ review: { ...REVIEW, runner: 'orca', target: 'orca:helper#7', relay: null } }) })
  render(<RunnerQueue taskKey="DEMO-41" />)
  const r = await region()
  expect(within(r).getAllByRole('button').map((b) => b.textContent))
    .toEqual(['Merge', 'Send back', 'Close', 'Ask to validate', 'Ask for revision', 'Cancel'])
})

it('test_a_review_line_names_its_pr', async () => {
  stubApi({ 'GET /api/tasks/DEMO-41/messages': queue({ messages: [msg({ kind: 'close', text: 'Superseded', ...REVIEW })] }) })
  render(<RunnerQueue taskKey="DEMO-41" />)
  const r = await region()
  const [line] = within(r).getAllByRole('listitem')
  expect(within(line).getByText('Close acme/app#5')).toBeTruthy()
  expect(activityText('task.message_queued', { kind: 'merge', runner: 'hermes' })).toBe('Asked to merge (Hermes)')
})
