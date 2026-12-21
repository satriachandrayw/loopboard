// A pressed Merge stops asking to merge (loopboard#57): while a Merge, Close or Send back is queued or delivered and
// not acted on, the task page says it is with the agent and does not offer the same action again, and the epic page's
// row says the same line.
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import EpicDetail from './EpicDetail'
import TaskDetail from './TaskDetail'
import { resetAnswerFlag } from '../answerFlag'
import { resetNoteConfig } from '../noteLinks'
import { resetNudgeFlag } from '../nudgeFlag'
import { ACTIONS } from '../runnerQueueCopy'
import { clearToken } from '../token'
import { board, epicCard, mockWidth, PROJECTS, stubApi, taskView } from '../test/api'
import { actionsPanel } from '../test/taskPage'

// 18 Dec 2026, 18:51 WIB: when he pressed Merge on the live task; ten minutes later.
const SENT = 1_797_594_675
const NOW = SENT + 600

beforeEach(() => {
  clearToken(); resetNudgeFlag(); resetAnswerFlag(); resetNoteConfig(); mockWidth(390)
  vi.useFakeTimers({ toFake: ['Date'], now: NOW * 1000 })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); resetNudgeFlag(); resetAnswerFlag() })

const link = (id: number, source: string, category: string, extra: Record<string, unknown> = {}) => ({
  id, ref: `${source}:${id}`, source, external_id: String(id), title: 'Shop PR', url: `https://x.test/${id}`,
  status_category: category, category, owner: null, waiting_on: null, last_activity_at: 1, merged_at: null, live_at: null,
  stalled: false, ...extra,
})
// A task whose PR waits on his review: the page computes the question `Merge PR shop#14?`.
const REVIEWING = {
  ...taskView(41, 'review', { summary: 'Fix the copy', waiting_on: 'human:owner', reason: 'Review: a PR waits on you',
    links_summary: { github: { count: 1, state: 'review' } } }),
  merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1, decisions: [], events: [],
  activity: [{ type: 'event', id: 1, at: 11, actor: 'owner', via: 'api', kind: 'task.created', payload: {} }], activity_total: 1,
  links: [{ ...link(14, 'github', 'review', { waiting_on: 'human:owner' }), ref: 'github:demo/shop#14' }],
  ask: { ask_kind: 'review', question: 'Merge PR shop#14?', answer_how: 'Merge, Send back or Close.', reply_code: 'merge shop#14',
    auto: true, missing_question: false },
}
const REVIEW = { pr: 'github:demo/shop#14', url: 'https://x.test/14', runner: 'hermes', target: 'github:demo/shop#14', relay: null }
const msg = (id: number, kind: string, state: 'queued' | 'delivered' | 'acted', at = SENT) => ({
  id, runner: 'hermes', kind, target: 'github:demo/shop#14', pr: 'github:demo/shop#14', pr_url: null, relay: null,
  task_key: 'DEMO-41', task_summary: 'Fix the copy', decision_code: null, text: null, created_by: 'human:owner',
  created_at: at, delivered_at: state === 'queued' ? null : at + 20, delivered_evidence: null,
  acted_at: state === 'acted' ? at + 60 : null, acted_evidence: null, reply: null, state,
})
const queue = (messages: unknown[]) => ({ runner: null, target: null, tracked_only: false, source_url: null, review: REVIEW,
  can_send: true, messages })
const HEALTH = { ok: true, principal: 'owner', nudge_enabled: true, bump_enabled: true }
const page = (messages: unknown[]) => {
  stubApi({ 'GET /api/tasks/DEMO-41': REVIEWING, 'GET /api/tasks/DEMO-41/messages': queue(messages),
    '/api/health': HEALTH })
  render(<TaskDetail taskKey="DEMO-41" />)
}
const button = (p: HTMLElement, name: string) => within(p).getByRole('button', { name }) as HTMLButtonElement
const reasons = (p: HTMLElement) => [...p.querySelectorAll('.ta-why')].map((x) => x.textContent)
const MERGE_SENT = 'Merge sent to Hermes at 18:51 · waiting for its answer'
// The pull request's own tag and the PR bar (Pull requests panel and brief) say the same, never "Your review" again.
const prTags = () => [...document.querySelectorAll('.td-prs .prtag')].map((x) => [x.textContent, x.className])
const prCounts = () => [...document.querySelectorAll('.td-prs .panel-h, .brief-row')].map((x) => x.textContent)
  .filter((x) => /PRs live/.test(x!))

it('test_a_delivered_merge_is_not_offered_again_and_says_it_waits_for_its_answer', async () => {
  for (const width of [390, 1133]) {
    mockWidth(width)
    page([msg(22, 'merge', 'delivered')])
    const p = await actionsPanel()
    await waitFor(() => expect(button(p, 'Merge').disabled).toBe(true))
    expect(reasons(p)).toEqual([MERGE_SENT])
    expect(button(p, 'Merge').title).toBe(MERGE_SENT)
    expect(button(p, 'Send back').disabled).toBe(false) // only the action already sent waits
    // the review is with the agent now: no amber, no "Waiting on you · Merge PR shop#14?" and no second card asks it
    expect(p.classList.contains('panel-you')).toBe(false)
    expect(p.querySelector('.panel-h h2')!.textContent).not.toMatch(/Waiting on you|Merge PR/)
    expect(screen.queryByRole('region', { name: 'Your answer' })).toBeNull()
    expect(screen.queryByText('Merge PR shop#14?')).toBeNull()
    // the brief's Next names who has it
    const next = screen.getByText('Next').closest('.brief-row')!
    expect(next.textContent).toBe('NextHermes answers your Merge') // when it went is said once, in the panel
    expect(prTags()).toEqual([['Merge sent', 'prtag tone-draft']])
    expect(document.body.textContent).not.toContain('Your review')
    expect(document.body.textContent).not.toContain('(Waiting on you, above)') // nor the Activity's ask row
    expect(prCounts().every((x) => x!.includes('0 of 1 PRs live'))).toBe(true)
    expect(prCounts().length).toBeGreaterThan(0)
    cleanup()
  }
})

it('test_a_queued_close_and_a_send_back_say_so_on_their_own_buttons', async () => {
  page([msg(30, 'close', 'queued', SENT + 120), msg(29, 'send_back', 'delivered', SENT - 86_400)])
  const p = await actionsPanel(true)
  await waitFor(() => expect(button(p, 'Close').disabled).toBe(true))
  expect(button(p, 'Send back').disabled).toBe(true)
  expect(button(p, 'Merge').disabled).toBe(false)
  expect(reasons(p).slice(0, 2)).toEqual([ // then More's own (Nudge: no agent is named on this task)
    'Sent back to Hermes on 17 Dec at 18:51 · waiting for its answer',
    'Close sent to Hermes at 18:53 · waiting for Hermes to pick it up',
  ])
})

// The live case: the agent could not merge and asked a question on the task instead. The line names it, and Next is his.
it('test_a_follow_up_question_after_the_merge_is_named_in_its_place', async () => {
  const q = 'AcmeHub #44 is blocked only because CI is down. Merge it with an admin override?'
  stubApi({ 'GET /api/tasks/DEMO-41': { ...REVIEWING, waits_on_you: true,
    decision_ask: { reply_code: 'D-12', question: q, asked_at: SENT + 117, open: 1 } },
  'GET /api/tasks/DEMO-41/messages': queue([msg(22, 'merge', 'delivered')]), '/api/health': HEALTH })
  render(<TaskDetail taskKey="DEMO-41" />)
  const p = await actionsPanel()
  await waitFor(() => expect(button(p, 'Merge').disabled).toBe(true))
  expect(reasons(p)).toEqual(['Merge sent to Hermes at 18:51 · Hermes asked you D-12 at 18:53'])
  expect(screen.getByText('Next').closest('.brief-row')!.textContent).toBe('NextYou answer D-12 in Actions below')
  expect(prTags()).toEqual([['Merge sent', 'prtag tone-draft']]) // the question does not bring Your review back
})

it('test_once_the_agent_acts_the_page_asks_again', async () => {
  page([msg(22, 'merge', 'acted')])
  const p = await actionsPanel()
  await waitFor(() => expect(p.querySelector('.panel-h h2')!.textContent).toBe(`${ACTIONS.waiting} · Merge PR shop#14?`))
  expect(button(p, 'Merge').disabled).toBe(false)
  expect(reasons(p)).toEqual([])
  expect(prTags()).toEqual([['Your review', 'prtag tone-you']])
  expect(document.body.textContent).toContain('Asked merge shop#14 (Waiting on you, above)')
})

// The epic page's row: the same line in place of On you, until a question is asked on the task after it.
it('test_the_epic_row_says_the_request_is_with_the_agent', async () => {
  const pending = (kind: string, state: string, at = SENT) => ({ kind, state, runner: 'hermes', at })
  const tasks = [
    taskView(1, 'review', { summary: 'Merge sent', waiting_on: 'human:owner', waits_on_you: true,
      pending: pending('merge', 'delivered') }),
    taskView(2, 'review', { summary: 'Asked again', waiting_on: 'human:owner', waits_on_you: true,
      pending: pending('merge', 'delivered'),
      decision_ask: { reply_code: 'D-1', question: 'Merge it with an admin override?', asked_at: SENT + 120, open: 1 } }),
    taskView(3, 'in_progress', { summary: 'Sent back', waiting_on: 'agent:coder', pending: pending('send_back', 'queued') }),
  ]
  stubApi({
    '/api/epics/DEMO-E1': { epic: { id: 1, key: 'DEMO-E1', title: 'Epic', project_key: 'DEMO', column: 'in_progress',
      stage: 'build', progress: { done: 0, total: 3 }, owner: null, waiting_on: 'agent:coder', waiting_since: 1,
      stalled: false, flags: ['blocked_needs_input'], review_owner: 'human', goal: null, next_step: null,
      needs_input: [
        { task_key: 'DEMO-1', kind: 'pr', text: 'PR #14 waiting for your review', source: 'github', ref: 'demo/shop#14', url: null },
        { task_key: 'DEMO-2', kind: 'pr', text: 'PR #15 waiting for your review', source: 'github', ref: 'demo/shop#15', url: null },
        { task_key: 'DEMO-2', kind: 'question', text: 'Merge it with an admin override?', source: null, ref: null, url: null },
      ] }, tasks, events: [] },
    '/api/projects': PROJECTS,
    '/api/board': board({ in_progress: [epicCard(1, 'in_progress', { title: 'Epic' })] }),
  })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('Merge sent')
  const sign = (summary: string) => screen.getByText(summary, { selector: '.et-summary' }).closest('li')!.querySelector('.row-sign')!
  expect(sign('Merge sent').textContent).toBe(MERGE_SENT)
  expect(sign('Merge sent').getAttribute('data-sign')).toBe('pending')
  expect(sign('Merge sent').className).not.toContain('flag-you')
  expect(sign('Asked again').textContent).toBe('On you') // the follow-up question is his
  expect(sign('Sent back').textContent).toBe('Sent back to Hermes at 18:51 · waiting for Hermes to pick it up')
  // the brief counts only the task whose follow-up question is his
  const brief = document.querySelector('.epic-brief')!.textContent!
  expect(brief).toMatch(/1 task waits on you/)
  expect(brief).not.toMatch(/2 tasks wait on you/)
  // and its list of what needs his input no longer asks for the review he already answered; the question it asked
  // since shows once, under its task's row
  expect(document.querySelectorAll('.epic-brief .needs-input li')).toHaveLength(0)
  expect(screen.getByText('Asked again', { selector: '.et-summary' }).closest('li')!.querySelector('.et-ask')!.textContent)
    .toBe('D-1: Merge it with an admin override?')
})
