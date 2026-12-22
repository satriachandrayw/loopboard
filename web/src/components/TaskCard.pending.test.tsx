import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import TaskCard from './TaskCard'
import { taskView } from '../test/api'
import type { TaskView } from '../types'

// loopboard#57: the wide board's card of a task whose Merge, Close or Send back is with its agent says so, as the
// epic row does, as its Next, in place of needs you; a question asked on the task after the send is his again.
afterEach(() => { cleanup() })

// 18 Dec 2026, 18:51 WIB, and ten minutes later
const SENT = 1_797_594_675
const NOW = SENT + 600
const show = (extra: Record<string, unknown>) =>
  render(<TaskCard task={taskView(7, 'review', { waiting_on: 'human:owner', waits_on_you: true,
    waiting_since: SENT - 3600, ...extra }) as TaskView} nowSeconds={NOW} draggable={false} />)
const merging = { pending: { kind: 'merge', state: 'delivered', runner: 'hermes', at: SENT } }

it('test_a_card_with_a_merge_sent_says_it_is_with_the_agent', () => {
  const { container } = show(merging)
  const sign = container.querySelector('.row-sign')!
  expect(sign.textContent).toBe('Merge sent to Hermes at 18:51 · waiting for its answer')
  expect(sign.getAttribute('data-sign')).toBe('pending')
  expect(screen.queryByText('needs you')).toBeNull()
  expect(sign.closest('.fact')!.querySelector('dt')!.textContent).toBe('Next')
  expect(container.querySelector('.next-you')).toBeNull()
})

// The card's "needs your input" list and its "needs you" chip do not ask the review again either.
const PR_ASK = { task_key: 'DEMO-7', kind: 'pr', text: 'PR #244 waiting for your review', source: 'github', ref: 'demo/shop#244', url: null }
const WORDS_ASK = { task_key: 'DEMO-7', kind: 'question', text: 'Merge it with an admin override?', source: null, ref: null, url: null }
it('test_the_card_stops_listing_the_pr_review_it_sent', () => {
  const next = (c: HTMLElement) => c.querySelectorAll('.card-facts dd')[1].textContent
  let r = show({ flags: ['blocked_needs_input'], needs_input: [PR_ASK] })
  expect(next(r.container)).toBe('You review PR #244')
  expect(screen.getByText('needs you')).toBeTruthy()
  cleanup()
  r = show({ ...merging, flags: ['blocked_needs_input'], needs_input: [PR_ASK] })
  expect(next(r.container)).toMatch(/^Merge sent to Hermes/)
  expect(screen.queryByText('needs you')).toBeNull()
  cleanup()
  // asked in words after the send: his again, and the review he answered is not what the card asks
  r = show({ pending: { ...merging.pending, follow_ups: [{ code: 'D-12', question: WORDS_ASK.text, asked_at: SENT + 9, ask_task: null }] },
    flags: ['blocked_needs_input'], needs_input: [PR_ASK, WORDS_ASK] })
  expect(next(r.container)).toBe('You answer D-12: Merge it with an admin override?')
  expect(screen.getByText('needs you')).toBeTruthy()
})

it('test_a_pull_request_he_sent_a_merge_for_is_not_amber_in_the_bar', () => {
  const pr_counts = { live: 1, merged: 0, you: 1, checks: 0, agent: 0, draft: 0 }
  const tones = (c: HTMLElement) => [...c.querySelectorAll('.mini-bar i')].map((i) => i.className)
  expect(tones(show({ pr_counts }).container)).toEqual(['prseg tone-live', 'prseg tone-you'])
  cleanup()
  expect(tones(show({ ...merging, pr_counts }).container)).toEqual(['prseg tone-live', 'prseg tone-draft'])
})

it('test_a_queued_send_back_says_the_agent_has_not_picked_it_up', () => {
  const { container } = show({ pending: { kind: 'send_back', state: 'queued', runner: 'orca', at: SENT } })
  expect(container.querySelector('.row-sign')!.textContent).toBe('Sent back to Orca at 18:51 · waiting for Orca to pick it up')
  expect(screen.queryByText('needs you')).toBeNull()
})

it('test_a_question_asked_after_the_send_is_on_you', () => {
  show({ ...merging, decision_ask: { reply_code: 'D-12', question: 'Merge it with an admin override?', asked_at: SENT + 117, open: 1 } })
  expect(screen.getByText('needs you')).toBeTruthy()
  expect(screen.getByText(/answer D-12: Merge it with an admin override\?/)).toBeTruthy()
})

it('test_without_a_send_the_card_is_on_you_as_before', () => {
  const { container } = show({})
  expect(screen.getByText('needs you')).toBeTruthy()
  expect(container.querySelector('.row-sign')).toBeNull()
})
