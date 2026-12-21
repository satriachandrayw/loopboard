import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import AnswerBox from './AnswerBox'
import AskedIn from './AskedIn'
import DecisionContext from './DecisionContext'
import DecisionRow from './DecisionRow'
import { resetAnswerFlag } from '../answerFlag'
import { resetTopicUrl, topicHref } from '../topicLinks'
import { askedInText } from '../decisionCopy'
import type { Ask, Decision } from '../types'

beforeEach(() => {
  resetAnswerFlag()
  resetTopicUrl()
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const dec = (extra: Partial<Decision> = {}): Decision => ({
  id: 1, reply_code: 'D-1', question: 'Which format?', status: 'open', task_key: 'DEMO-1', options: [],
  pick: null, target: null, answer: null, answered_by: null, answered_via: null, answered_at: null,
  outcome_evidence: null, seq: 7, context: null, context_source: null, context_drafted: false, ...extra,
})

it('names the place the owner knows, for each kind', () => {
  expect(askedInText({ kind: 'orca_chat', name: 'Demo board' })).toBe('Asked in the Orca chat “Demo board”')
  expect(askedInText({ kind: 'orca_worker', name: 'Build the export' })).toBe('Asked by the Orca worker “Build the export”')
  expect(askedInText({ kind: 'telegram', name: 'Machine' })).toBe('Asked in the Telegram topic “Machine”')
  expect(askedInText({ kind: 'job', name: 'Nightly drift check' })).toBe('Asked by the job “Nightly drift check”')
  expect(askedInText({ kind: 'orca_chat', name: null })).toBe('Asked in an Orca chat')
  expect(askedInText({ kind: 'orca_worker', name: null })).toBe('Asked by an Orca worker')
  expect(askedInText({ kind: 'telegram', name: null })).toBe('Asked in Telegram')
  expect(askedInText({ kind: 'job', name: null })).toBe('Asked by a scheduled job')
})

it('shows nothing when the place is not known', () => {
  const { container } = render(<AskedIn decision={dec()} />)
  expect(container.textContent).toBe('')
  const { container: c2 } = render(<AskedIn decision={dec({ asked_in: null })} />)
  expect(c2.textContent).toBe('')
})

it('the true source line replaces the old one under a context, and shows without a context', () => {
  render(<DecisionContext decision={dec({
    context: 'Why it is asked.', context_source: 'Asked in Update persona instructions',
    asked_in: { kind: 'orca_chat', name: 'Demo board' },
  })} />)
  expect(screen.getByText('Asked in the Orca chat “Demo board”')).toBeTruthy()
  expect(screen.queryByText(/Update persona instructions/)).toBeNull()
  cleanup()
  render(<DecisionContext decision={dec({ asked_in: { kind: 'telegram', name: 'Machine' } })} />)
  expect(screen.getByText('Asked in the Telegram topic “Machine”')).toBeTruthy()
})

it('an unknown place keeps the old source line under a context', () => {
  render(<DecisionContext decision={dec({ context: 'Why it is asked.', context_source: 'Asked in Ops' })} />)
  expect(screen.getByText('Source: Asked in Ops')).toBeTruthy()
})

it('a closed decision with no context still says where it was asked, once', () => {
  const { container } = render(<DecisionRow decision={dec({
    status: 'answered', answer: 'b', asked_in: { kind: 'job', name: 'Nightly drift check' } })} />)
  expect(within(container).getAllByText('Asked by the job “Nightly drift check”')).toHaveLength(1)
  cleanup()
  const { container: open } = render(<DecisionRow decision={dec({ asked_in: { kind: 'job', name: 'Nightly drift check' } })} />)
  expect(within(open).getAllByText('Asked by the job “Nightly drift check”')).toHaveLength(1)
})

it('the task page question card says where it was asked, even with no context', () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 404 })))
  const ask = {
    kind: 'task', ref: 'DEMO-1', title: 't', question: 'Which format?', reply_code: 'D-1', answer_how: null,
    decision: dec({ asked_in: { kind: 'orca_worker', name: 'Build the export' } }),
  } as unknown as Ask
  const { container } = render(<AnswerBox ask={ask} controls={false} title="Question" />)
  expect(within(container).getAllByText('Asked by the Orca worker “Build the export”')).toHaveLength(1)
})

// LOOPBOARD-181: a Telegram topic links to the topic when the Worker gives the link's start.
const health = (body: object) => vi.fn(async (url: string) =>
  new Response(JSON.stringify(String(url).endsWith('/api/health') ? body : {}), { status: 200 }))

it('a Telegram topic links to the topic when the Worker gives the link start', async () => {
  const fetch = health({ ok: true, telegram_topic_url: 'https://t.me/c/123' })
  vi.stubGlobal('fetch', fetch)
  render(<AskedIn decision={dec({ asked_in: { kind: 'telegram', name: 'Owner desk', topic: '501' } })} />)
  const link = await screen.findByRole('link', { name: /Asked in the Telegram topic “Owner desk”/ })
  expect(link.getAttribute('href')).toBe('https://t.me/c/123/501')
  expect(link.getAttribute('target')).toBe('_blank')
})

it('without the link start, or for a place with no web address, the line stays text and reads nothing', async () => {
  const fetch = health({ ok: true })
  vi.stubGlobal('fetch', fetch)
  render(<AskedIn decision={dec({ asked_in: { kind: 'telegram', name: 'Machine', topic: '1747' } })} />)
  expect(await screen.findByText('Asked in the Telegram topic “Machine”')).toBeTruthy()
  await vi.waitFor(() => expect(fetch).toHaveBeenCalled())
  expect(screen.queryByRole('link')).toBeNull()
  cleanup()
  fetch.mockClear()
  render(<AskedIn decision={dec({ asked_in: { kind: 'orca_chat', name: 'Home' } })} />)
  expect(screen.getByText('Asked in the Orca chat “Home”')).toBeTruthy()
  expect(screen.queryByRole('link')).toBeNull()
  expect(fetch).not.toHaveBeenCalled()
})

it('builds a topic link only from a thread id', () => {
  expect(topicHref('https://t.me/c/1', '22')).toBe('https://t.me/c/1/22')
  expect(topicHref(null, '22')).toBeNull()
  expect(topicHref('https://t.me/c/1', null)).toBeNull()
  expect(topicHref('https://t.me/c/1', '../x')).toBeNull()
})
