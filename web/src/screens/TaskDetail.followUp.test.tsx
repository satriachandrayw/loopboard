// loopboard#57 part 2, design A: a question its agent asks after his Merge shows inside the task's Actions panel, as
// that merge's next step (its options are the panel's buttons), and the epic page lists one row per pull request.
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import EpicDetail from './EpicDetail'
import TaskDetail from './TaskDetail'
import { resetAnswerFlag } from '../answerFlag'
import { resetNoteConfig } from '../noteLinks'
import { resetNudgeFlag } from '../nudgeFlag'
import { clearToken } from '../token'
import { board, epicCard, mockWidth, posts, PROJECTS, stubApi, taskView } from '../test/api'
import { actionsPanel } from '../test/taskPage'

// 18 Dec 2026, 18:51 WIB: when he pressed Merge on the live task; the agent asked at 18:53.
const SENT = 1_797_594_675
const ASKED = SENT + 117
const NOW = SENT + 600

beforeEach(() => {
  clearToken(); resetNudgeFlag(); resetAnswerFlag(); resetNoteConfig(); mockWidth(390)
  vi.useFakeTimers({ toFake: ['Date'], now: NOW * 1000 })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); resetNudgeFlag(); resetAnswerFlag() })

const Q = 'AcmeHub #44 is blocked only because CI is down. Merge it with an admin override?'
const OPTIONS = ['a: override and merge now (deploys)', 'b: wait for CI when it is back']
const D12 = { id: 9, reply_code: 'D-12', question: Q, status: 'open', task_key: 'DEMO-41', asked_at: ASKED, options: OPTIONS,
  pick: 'a: override and merge now (deploys)', target: 'github:demo/shop#14', answer: null, answered_by: null,
  answered_via: null, answered_at: null, outcome_evidence: null, context: 'CI is down until the host is back.',
  context_source: 'chat', answer_at: null, answer_posted_to: null }
const FOLLOW = { code: 'D-12', question: Q, asked_at: ASKED, ask_task: 'DEMO-50' }
const pending = (follow = true) => ({ kind: 'merge', state: 'delivered', runner: 'hermes', at: SENT,
  ...(follow ? { follow_ups: [FOLLOW] } : {}) })

const REVIEWING = {
  ...taskView(41, 'review', { summary: 'Fix the copy', waiting_on: 'human:owner', reason: 'Review: a PR waits on you',
    links_summary: { github: { count: 1, state: 'review' } }, waits_on_you: true, pending: pending(),
    decision_ask: { reply_code: 'D-12', question: Q, asked_at: ASKED, open: 1 } }),
  merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1, decisions: [D12], events: [],
  activity: [{ type: 'event', id: 1, at: 11, actor: 'owner', via: 'api', kind: 'task.created', payload: {} }], activity_total: 1,
  links: [{ id: 14, ref: 'github:demo/shop#14', source: 'github', external_id: '14', title: 'Shop PR', url: 'https://x.test/14',
    status_category: 'review', category: 'review', owner: null, waiting_on: 'human:owner', last_activity_at: 1, merged_at: null,
    live_at: null, stalled: false }],
  ask: { ask_kind: 'review', question: 'Merge PR shop#14?', answer_how: 'Merge, Send back or Close.', reply_code: 'merge shop#14',
    auto: true, missing_question: false },
  follow_ups: [{ ...D12, ask_task: 'DEMO-50' }],
}
const REVIEW = { pr: 'github:demo/shop#14', url: 'https://x.test/14', runner: 'hermes', target: 'github:demo/shop#14', relay: null }
const MERGE = { id: 22, runner: 'hermes', kind: 'merge', target: 'github:demo/shop#14', pr: 'github:demo/shop#14', pr_url: null,
  relay: null, task_key: 'DEMO-41', task_summary: 'Fix the copy', decision_code: null, text: null, created_by: 'human:owner',
  created_at: SENT, delivered_at: SENT + 20, delivered_evidence: null, acted_at: null, acted_evidence: null, reply: null,
  state: 'delivered' }
const QUEUE = { runner: null, target: null, tracked_only: false, source_url: null, review: REVIEW, can_send: true, messages: [MERGE] }
const health = (answer: boolean) => ({ ok: true, principal: 'owner', nudge_enabled: true, bump_enabled: true, answer_enabled: answer })

function page(answer: boolean, task: unknown = REVIEWING) {
  const f = stubApi({ 'GET /api/tasks/DEMO-41': task, 'GET /api/tasks/DEMO-41/messages': QUEUE, '/api/health': health(answer),
    'GET /api/decisions/D-12': { ...D12, seq: 7 },
    'POST /api/decisions/D-12/answer': { ...D12, status: 'answered', answer: OPTIONS[0], answered_by: 'owner',
      answered_via: 'loopboard', answered_at: NOW, seq: 8 } })
  render(<TaskDetail taskKey="DEMO-41" />)
  return f
}
const optionButtons = (p: HTMLElement) => [...p.querySelectorAll<HTMLButtonElement>('.fu-opts button')]
const count = (text: string, s: string) => text.split(s).length - 1

it('test_the_actions_panel_asks_the_follow_up_as_the_next_step_of_the_merge', async () => {
  for (const width of [390, 1133]) {
    mockWidth(width)
    page(true)
    const p = await actionsPanel()
    await waitFor(() => expect(optionButtons(p).every((b) => !b.disabled)).toBe(true))
    expect(p.classList.contains('panel-you')).toBe(true)
    expect(p.querySelector('.panel-h h2')!.textContent).toBe('Waiting on you · Hermes asks about your Merge · D-12 · 18:53')
    const body = p.querySelector('.panel-body')!
    // in this order: the send's line, the question, its options (the pick marked), its context, then the actions left
    expect(body.querySelector('.ta-step')!.textContent).toBe('Merge sent to Hermes at 18:51 · delivered')
    expect(body.querySelector('.fu .q')!.textContent).toBe(Q)
    expect(optionButtons(p).map((b) => b.textContent)).toEqual([`${OPTIONS[0]}Recommended`, OPTIONS[1]])
    expect(optionButtons(p)[0].className).toContain('ta-main')
    expect(body.querySelector('.fu .dctx')!.textContent).toContain('CI is down until the host is back.')
    const order = ['.ta-step', '.fu .q', '.fu-opts', '.fu .dctx', '.ta-row'].map((s) => body.querySelector(s)!)
    order.slice(1).forEach((el, i) => expect(order[i].compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy())
    const row = within(p.querySelector<HTMLElement>('.ta-row')!)
    expect(row.queryByRole('button', { name: 'Merge' })).toBeNull() // it is with Hermes; Send back stays
    expect(row.getByRole('button', { name: 'Send back' }).className).not.toContain('ta-main') // one main button: the pick
    expect(p.querySelectorAll('.ta-main').length).toBe(1)
    expect(p.querySelectorAll('.ta-why').length).toBe(0) // no "Merge sent … waiting" reason: the line above says it
    expect(p.querySelector('.ta-hint')).toBeNull() // nor where sends go: it went, the line above says where
    // the brief points at the panel and says when it went nowhere else
    expect(screen.getByText('Next').closest('.brief-row')!.textContent).toBe('NextYou answer D-12 in Actions below')
    const main = document.querySelector('.tp-main')!.textContent!
    expect(count(main, '18:51')).toBe(1)
    expect(count(main, Q)).toBe(1) // asked once on the page's main column, in the panel
    expect(document.querySelectorAll('.answer-form, .fu-opts').length).toBe(1) // one place answers it
    cleanup()
  }
})

it('test_an_option_answers_through_the_answer_route_after_one_more_ask', async () => {
  const f = page(true)
  const p = await actionsPanel()
  await waitFor(() => expect(optionButtons(p)[1].disabled).toBe(false))
  await userEvent.click(optionButtons(p)[1])
  expect(p.querySelector('.ta-confirm .ta-ask')!.textContent).toBe(`Answer D-12 with “${OPTIONS[1]}”? Hermes gets it on its next turn.`)
  expect(posts(f)).toEqual([])
  await userEvent.click(within(p).getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(posts(f)).toEqual([{ url: '/api/decisions/D-12/answer', body: { option: 'b', text: null, expected_seq: 7 } }]))
})

it('test_with_answering_off_the_buttons_stay_disabled_and_say_where_to_answer', async () => {
  page(false)
  const p = await actionsPanel()
  await waitFor(() => expect(p.querySelector('.fu .ta-why')).not.toBeNull())
  expect(optionButtons(p).map((b) => b.disabled)).toEqual([true, true])
  expect(p.querySelector('.fu .ta-why')!.textContent).toBe('Answering here is switched off: reply D-12 in the chat that asked it.')
})

it('test_two_questions_on_one_merge_are_both_asked_and_named', async () => {
  const D13 = { ...D12, id: 10, reply_code: 'D-13', question: 'Merge PR shop#14 now?', task_key: 'DEMO-7', asked_at: ASKED + 600,
    options: ['a: now', 'b: later'], pick: 'b', context: null }
  const two = { ...REVIEWING, pending: { ...pending(), follow_ups: [FOLLOW, { code: 'D-13', question: D13.question,
    asked_at: ASKED + 600, ask_task: 'DEMO-51' }] }, follow_ups: [{ ...D12, ask_task: 'DEMO-50' }, { ...D13, ask_task: 'DEMO-51' }] }
  page(true, two)
  const p = await actionsPanel()
  await waitFor(() => expect(p.querySelectorAll('.fu').length).toBe(2))
  expect(p.querySelector('.panel-h h2')!.textContent).toBe('Waiting on you · Hermes asks about your Merge · D-12, D-13 · 18:53')
  expect([...p.querySelectorAll('.fu .q')].map((q) => q.textContent)).toEqual([Q, 'Merge PR shop#14 now?'])
  expect(p.querySelectorAll('.ta-step').length).toBe(1)
  expect(screen.getByText('Next').closest('.brief-row')!.textContent).toBe('NextYou answer D-12, D-13 in Actions below')
})

it('test_without_a_follow_up_the_panel_keeps_the_merge_sent_line', async () => {
  page(true, { ...REVIEWING, pending: pending(false), follow_ups: undefined, decision_ask: undefined, decisions: [] })
  const p = await actionsPanel()
  await waitFor(() => expect(within(p).getByRole('button', { name: 'Merge' }).hasAttribute('disabled')).toBe(true))
  expect(p.querySelector('.fu')).toBeNull()
  expect(p.classList.contains('panel-you')).toBe(false)
  expect(screen.getByText('Next').closest('.brief-row')!.textContent).toBe('NextHermes answers your Merge')
})

it('test_the_epic_row_of_the_merge_carries_its_question', async () => {
  const tasks = [
    taskView(41, 'review', { summary: 'Fix the copy', waiting_on: 'human:owner', waits_on_you: true, pending: pending() }),
    taskView(42, 'review', { summary: 'Merge sent', waiting_on: 'human:owner', waits_on_you: true, pending: pending(false) }),
  ]
  stubApi({
    '/api/epics/DEMO-E1': { epic: { id: 1, key: 'DEMO-E1', title: 'Epic', project_key: 'DEMO', column: 'in_progress',
      stage: 'build', progress: { done: 0, total: 2 }, owner: null, waiting_on: 'agent:coder', waiting_since: 1,
      stalled: false, flags: [], review_owner: 'human', goal: null, next_step: null, needs_input: [] }, tasks, events: [] },
    '/api/projects': PROJECTS,
    '/api/board': board({ in_progress: [epicCard(1, 'in_progress', { title: 'Epic' })] }),
  })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('Fix the copy')
  const row = (s: string) => screen.getByText(s, { selector: '.et-summary' }).closest('li')!
  const sign = row('Fix the copy').querySelector('.row-sign')!
  expect(sign.textContent).toBe('On you · Hermes asks about your Merge')
  expect(sign.className).toContain('flag-you')
  expect(row('Fix the copy').querySelector('.et-ask')!.textContent).toBe(`D-12: ${Q}`)
  expect(row('Merge sent').querySelector('.et-ask')).toBeNull()
  expect(row('Merge sent').querySelector('.row-sign')!.textContent).toBe('Merge sent to Hermes at 18:51 · waiting for its answer')
  expect(document.querySelector('.epic-brief')!.textContent).toMatch(/1 task waits on you/)
})
