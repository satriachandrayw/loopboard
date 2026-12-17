import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { activityText } from '../format'
import { clearToken } from '../token'
import { json, stubApi } from '../test/api'
import RunnerQueue from './RunnerQueue'
import { QUEUE } from '../runnerQueueCopy'

beforeEach(() => clearToken())
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const AT = 1_797_175_000
const REPLY = '1. Button on the page: met (TaskDetail.tsx, vitest green).\n2. Reply shows on the task: can\'t tell (not live yet).'

function msg(extra: Record<string, unknown> = {}) {
  return {
    id: 1, runner: 'orca', kind: 'validate', target: 'orca:helper#7', pr: null, pr_url: null, relay: null, task_key: 'DEMO-41',
    task_summary: 'Ship it', decision_code: null, text: null, created_by: 'human:owner@example.com', created_at: AT,
    delivered_at: null, delivered_evidence: null, acted_at: null, acted_evidence: null, reply: null, state: 'queued', ...extra,
  }
}

function queue(extra: Record<string, unknown> = {}) {
  return { runner: 'orca', target: 'orca:helper#7', tracked_only: false, source_url: null, review: null, can_send: true,
    messages: [], ...extra }
}

const region = () => screen.findByRole('region', { name: QUEUE.heading })
const posts = (f: ReturnType<typeof stubApi>) => f.mock.calls
  .filter((c) => c[1]?.method === 'POST').map((c) => ({ url: String(c[0]), body: JSON.parse(String(c[1]!.body)) }))

it('test_ask_to_validate_goes_without_words', async () => {
  let sent = false
  const f = stubApi({
    'GET /api/tasks/DEMO-41/messages': () => queue({ messages: sent ? [msg()] : [] }),
    'POST /api/tasks/DEMO-41/messages': () => { sent = true; return json(msg(), 201) },
  })
  render(<RunnerQueue taskKey="DEMO-41" />)
  const r = await region()
  expect(within(r).getAllByRole('button').map((b) => b.textContent))
    .toEqual(['Ask to validate', 'Send back', 'Ask for revision', 'Cancel'])
  await userEvent.click(within(r).getByRole('button', { name: 'Ask to validate' }))
  expect(within(r).getByLabelText(QUEUE.textLabel.validate)).toBeTruthy() // an optional note
  const submit = within(r).getByRole('button', { name: QUEUE.send.validate })
  expect(submit.matches(':disabled')).toBe(false)
  await userEvent.click(submit)
  await waitFor(() => expect(posts(f)).toEqual([{ url: '/api/tasks/DEMO-41/messages', body: { kind: 'validate' } }]))
  await waitFor(() => expect(within(r).getByText('Queued')).toBeTruthy())
})

it('test_the_agents_reply_shows_under_its_message', async () => {
  stubApi({
    'GET /api/tasks/DEMO-41/messages': queue({ messages: [msg({ state: 'acted', delivered_at: AT + 60, acted_at: AT + 900,
      acted_evidence: 'validation posted', reply: REPLY })] }),
  })
  render(<RunnerQueue taskKey="DEMO-41" />)
  const r = await region()
  const [line] = within(r).getAllByRole('listitem')
  expect(within(line).getByText('Ask to validate')).toBeTruthy()
  const reply = within(line).getByRole('region', { name: QUEUE.replyHeading })
  expect(reply.querySelector('.rq-reply-text')!.textContent).toBe(REPLY) // line breaks kept in the text
})

it('test_a_review_without_an_agent_can_still_ask_to_validate', async () => {
  stubApi({
    'GET /api/tasks/DEMO-41/messages': queue({ runner: null, target: null, tracked_only: true, source_url: 'https://p.example/OPS-14',
      review: { pr: 'github:acme/app#5', url: null, runner: 'hermes', target: 'github:acme/app#5', relay: 'paperclip:OPS-14' } }),
  })
  render(<RunnerQueue taskKey="DEMO-41" />)
  const r = await region()
  expect(within(r).getAllByRole('button').map((b) => b.textContent)).toEqual(['Merge', 'Send back', 'Close', 'Ask to validate'])
})

it('test_activity_words_for_a_validation', () => {
  expect(activityText('task.message_queued', { kind: 'validate', runner: 'hermes' })).toBe('Asked to validate (Hermes)')
  expect(activityText('task.message_acted', { message: 1, evidence: 'validation posted', reply: REPLY })).toBe('Agent replied')
  expect(activityText('task.message_acted', { message: 1, evidence: 'card reopened' })).toBe('Agent acted on it')
})
