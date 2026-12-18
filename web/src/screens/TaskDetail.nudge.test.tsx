// The nudge on the task page (docs/design-task-page-f.md § The nudge, plan slice 3; loopboard#55): a note to the agent
// opened by the actions panel's Nudge, usable only while the Worker switch NUDGE_ENABLED is on; switched off, Nudge
// shows disabled with why, and Send back and Ask for revision keep their own buttons.
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TaskDetail from './TaskDetail'
import { resetAnswerFlag } from '../answerFlag'
import { resetNudgeFlag } from '../nudgeFlag'
import { clearToken } from '../token'
import { mockWidth, posts, stubApi, taskView } from '../test/api'
import { NUDGE } from '../runnerQueueCopy'
import { actionsPanel, openNudge } from '../test/taskPage'

beforeEach(() => { clearToken(); resetNudgeFlag(); resetAnswerFlag() })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); resetNudgeFlag(); resetAnswerFlag() })

const link = (id: number, source: string, title: string, category: string, extra: Record<string, unknown> = {}) => ({
  id, ref: `${source}:${id}`, source, external_id: String(id), title, url: `https://x.test/${id}`, status_category: category,
  category, owner: null, waiting_on: null, last_activity_at: 1, merged_at: null, live_at: null, stalled: false, ...extra,
})
const REVIEW = { pr: 'github:7', url: 'https://x.test/7', runner: 'orca', target: 'orca:bot#3', relay: null }
const queue = (extra: Record<string, unknown> = {}) => ({ runner: 'orca', target: 'orca:bot#3', tracked_only: false,
  source_url: null, review: REVIEW, can_send: true, messages: [], ...extra })
const ASK = { ask_kind: 'decide', question: 'Merge it?', answer_how: 'Reply to your agent:', reply_code: 'D-7', auto: false,
  missing_question: false }

function full(extra: Record<string, unknown> = {}) {
  return {
    ...taskView(41, 'in_progress', {
      summary: 'Pin the runtime', goal: 'Read rulings.', waiting_on: 'human:owner', reason: 'In progress: a linked item is running',
      links_summary: { orca: { count: 1, state: 'in_progress' }, github: { count: 2, state: 'review' } },
    }),
    merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1,
    links: [
      link(3, 'orca', 'Reader run', 'in_progress', { owner: 'agent:bot', next_step: 'Reader v2 in checks.', last_activity_at: 50 }),
      { ...link(7, 'github', 'District pages', 'review', { waiting_on: 'human:owner' }), ref: 'github:7' },
      link(8, 'github', 'Reader v2', 'review', { waiting_on: 'source:CI' }),
    ],
    ask: ASK, decisions: [],
    events: [], activity: [{ type: 'event', id: 1, at: 10, actor: 'owner', via: 'api', kind: 'task.created', payload: {} }],
    activity_total: 1,
    ...extra,
  }
}
const routes = (task: unknown, nudge: boolean | undefined, q: unknown = queue()) => ({
  'GET /api/tasks/DEMO-41': task, 'GET /api/tasks/DEMO-41/messages': q,
  '/api/epics/DEMO-E1': { epic: { key: 'DEMO-E1', title: 'Risk check', goal: 'A public lookup.' } },
  '/api/health': nudge === undefined ? { ok: true, principal: 'owner' } : { ok: true, principal: 'owner', nudge_enabled: nudge },
})
function mainOrder() {
  return [...document.querySelector('.tp-main')!.children].map((el) => el.getAttribute('aria-label') ?? el.tagName)
}
// Let the queue and the health reads land before asserting something is absent.
async function settle(f: ReturnType<typeof stubApi>) {
  await waitFor(() => expect(f.mock.calls.some((c) => String(c[0]).endsWith('/messages'))).toBe(true))
  await waitFor(() => expect(f.mock.calls.some((c) => String(c[0]) === '/api/health')).toBe(true))
  await new Promise((done) => setTimeout(done, 50))
}
const rowOf = (panel: HTMLElement) => within(panel).getByRole('group', { name: 'Main actions' }).textContent
const moreOf = (panel: HTMLElement) =>
  within(within(panel).getByRole('group', { name: 'More actions' })).getAllByRole('button').map((b) => b.textContent)

// Switched off, the nudge shows disabled with why, and Send back and Ask for revision keep their own buttons.
it('test_nudge_disabled_with_why_while_nudge_off', async () => {
  mockWidth(1133)
  for (const flag of [undefined, false]) {
    resetNudgeFlag()
    const f = stubApi(routes(full(), flag))
    render(<TaskDetail taskKey="DEMO-41" />)
    const panel = await actionsPanel()
    await settle(f)
    expect(screen.queryByRole('form', { name: /^Nudge/ })).toBeNull()
    expect(mainOrder()).toEqual(['H1', 'Brief', 'Your answer', 'Actions', 'Pull requests', 'Activity'])
    expect(rowOf(panel)).toBe('MergeSend backMore')
    await userEvent.click(within(panel).getByRole('button', { name: 'More' }))
    expect(moreOf(panel)).toEqual(['Close', 'Nudge', 'Ask to validate', 'Ask for revision', 'Confirm done', 'Cancel task'])
    expect(within(panel).getByRole('button', { name: 'Nudge' }).matches(':disabled')).toBe(true)
    expect(within(panel).getByText(NUDGE.off)).toBeTruthy()
    expect(document.querySelectorAll('.pr-row button')).toHaveLength(0)
    cleanup()
  }
})

// The nudge's note opens in place under the row; with a question card above, the page keeps its order.
it('test_nudge_opens_its_note_in_place', async () => {
  mockWidth(1133)
  stubApi(routes(full(), true))
  const r = render(<TaskDetail taskKey="DEMO-41" />)
  await actionsPanel()
  expect(mainOrder()).toEqual(['H1', 'Brief', 'Your answer', 'Actions', 'Pull requests', 'Activity'])
  r.unmount()
  // No PR waiting: Nudge is the main action, and its note's hint says the agent is working.
  stubApi(routes(full({ ask: null, waiting_on: 'agent:bot' }), true, queue({ review: null })))
  render(<TaskDetail taskKey="DEMO-41" />)
  const panel = await actionsPanel()
  await waitFor(() => expect(rowOf(panel)).toBe('NudgeAsk to validateMore'))
  expect(mainOrder()).toEqual(['H1', 'Brief', 'Actions', 'Pull requests', 'Activity'])
  expect(panel.querySelector('.ta-hint')!.textContent).toBe('Bot is working: it reads this on its next step. Shows Delivered, then Acted.')
  const box = await openNudge('Bot')
  expect(panel.contains(box)).toBe(true)
  expect(box.querySelector('.nudge-hint')!.textContent).toBe('Bot is working: it reads this on its next step. Shows Delivered, then Acted.')
  expect(panel.querySelector('.ta-hint')).toBeNull() // the hint shows once, under the note
})

it('test_actions_stay_under_the_question_on_the_phone', async () => {
  mockWidth(390)
  stubApi(routes(full(), true))
  render(<TaskDetail taskKey="DEMO-41" />)
  await actionsPanel()
  expect(mainOrder()).toEqual(['H1', 'Brief', 'Your answer', 'Actions', 'Pull requests', 'Details', 'Decisions · Epic · Notes', 'Activity'])
})

// Send back and Ask for revision are the nudge's note (loopboard#55): no buttons of their own while it is on; a PR
// waiting on him keeps Send back (with the PR) as the panel's second action.
it('test_send_back_and_revise_are_the_note_merge_close_in_the_panel', async () => {
  mockWidth(1133)
  stubApi(routes(full(), true))
  render(<TaskDetail taskKey="DEMO-41" />)
  const panel = await actionsPanel()
  await waitFor(() => expect(rowOf(panel)).toBe('MergeSend backMore'))
  await userEvent.click(within(panel).getByRole('button', { name: 'More' }))
  expect(moreOf(panel)).toEqual(['Close', 'Nudge', 'Ask to validate', 'Confirm done', 'Cancel task'])
  expect(screen.queryByRole('button', { name: 'Ask for revision' })).toBeNull()
  expect(document.querySelectorAll('.pr-row button')).toHaveLength(0)
  cleanup()
  // No PR waiting: no Send back at all; what to change goes in the nudge.
  stubApi(routes(full({ ask: null, waiting_on: 'agent:bot' }), true, queue({ review: null })))
  render(<TaskDetail taskKey="DEMO-41" />)
  const own = await actionsPanel()
  await waitFor(() => expect(rowOf(own)).toBe('NudgeAsk to validateMore'))
  await userEvent.click(within(own).getByRole('button', { name: 'More' }))
  expect(moreOf(own)).toEqual(['Confirm done', 'Cancel task'])
})

it('test_a_sent_nudge_reloads_the_activity', async () => {
  mockWidth(1133)
  let sent = false
  const nudgeRow = { type: 'event', id: 2, at: 20, actor: 'owner@example.com', via: 'api', kind: 'task.message_queued',
    payload: { kind: 'comment', message: 9, runner: 'orca', target: 'orca:bot#3' },
    message: { kind: 'comment', text: 'Use the short copy.', runner: 'orca', delivered_at: null, acted_at: null, reply: null } }
  const f = stubApi({
    ...routes(full(), true),
    'GET /api/tasks/DEMO-41': () => full(sent ? { activity: [nudgeRow, full().activity[0]], activity_total: 2 } : {}),
    'POST /api/tasks/DEMO-41/messages': () => { sent = true; return { id: 9 } },
  })
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await openNudge('Bot')
  await userEvent.type(within(box).getByRole('textbox'), 'Use the short copy.')
  await userEvent.click(within(box).getByRole('button', { name: 'Send' }))
  await waitFor(() => expect(posts(f)).toEqual([
    { url: '/api/tasks/DEMO-41/messages', body: { kind: 'comment', text: 'Use the short copy.' } }]))
  const act = screen.getByRole('region', { name: 'Activity' })
  await waitFor(() => expect(act.querySelector('[data-id="e2"]')).toBeTruthy())
  const row = act.querySelector('[data-id="e2"]')!
  expect(row.querySelector('.act-tag')!.textContent).toBe('You')
  expect(row.querySelector('.act-line')!.textContent).toBe('Nudge · Use the short copy.')
  await waitFor(() => expect(screen.queryByRole('form', { name: 'Nudge Bot' })).toBeNull()) // sent: the note closes
})

it('test_no_box_when_this_session_may_not_send_or_no_agent_owns_the_task', async () => {
  mockWidth(1133)
  for (const q of [queue({ can_send: false }), queue({ runner: null, target: null, review: null })]) {
    const f = stubApi(routes(full(), true, q))
    render(<TaskDetail taskKey="DEMO-41" />)
    await screen.findByRole('region', { name: 'Pull requests' })
    await waitFor(() => expect(f.mock.calls.some((c) => String(c[0]).endsWith('/messages'))).toBe(true))
    await new Promise((done) => setTimeout(done, 50))
    expect(screen.queryByRole('form', { name: /^Nudge/ })).toBeNull()
    expect(within(await actionsPanel(true)).getByRole('button', { name: 'Nudge' }).matches(':disabled')).toBe(true)
    cleanup()
  }
})

// ---- The question card on the phone (the owner, 15 Dec 2026: "drop the hint and reply-code line on the phone") ----
// So the nudge box under it fits the first phone screen. The code stays in the card's header; wide pages keep both.

const D7 = { id: 7, reply_code: 'D-7', question: 'Merge it?', status: 'open', task_key: 'DEMO-41',
  options: ['a) Merge now', 'b) Merge after the release', 'c) Hold'], pick: 'a', target: null, answer: null, answered_by: null,
  answered_via: null, answered_at: null, outcome_evidence: null, seq: 3 }
const answering = (nudge: boolean | undefined, answer = true) => ({
  ...routes(full(), nudge), 'GET /api/decisions/D-7': D7,
  '/api/health': { ok: true, principal: 'owner', answer_enabled: answer, ...(nudge === undefined ? {} : { nudge_enabled: nudge }) },
})

it('test_phone_question_card_drops_hint_and_code_line', async () => {
  mockWidth(390)
  // The same with the nudge switched on and off: the card is the one visible change the switched-off push carries.
  for (const nudge of [true, undefined]) {
    resetNudgeFlag(); resetAnswerFlag()
    stubApi(answering(nudge))
    render(<TaskDetail taskKey="DEMO-41" />)
    const card = await screen.findByRole('region', { name: 'Your answer' })
    await within(card).findByRole('button', { name: 'Send answer' })
    expect(card.querySelector('.answer-hint')).toBeNull()
    expect(card.querySelector('.how')).toBeNull()
    expect(within(card).queryByRole('button', { name: 'Copy D-7' })).toBeNull()
    expect(card.querySelector('.panel-t')!.textContent).toContain('D-7') // the code stays in the header
    // Still answerable: every option and Other.
    expect(within(card).getAllByRole('radio').map((r) => r.parentElement!.textContent))
      .toEqual(['a) Merge now Recommended', 'b) Merge after the release', 'c) Hold', 'Other (type your answer)'])
    await userEvent.click(within(card).getByRole('radio', { name: 'Other (type your answer)' }))
    expect(within(card).getByRole('textbox')).toBeTruthy()
    cleanup()
  }
})

it('test_phone_question_card_without_answer_controls_drops_the_how_line', async () => {
  mockWidth(390)
  const f = stubApi(answering(undefined, false))
  render(<TaskDetail taskKey="DEMO-41" />)
  const card = await screen.findByRole('region', { name: 'Your answer' })
  await waitFor(() => expect(f.mock.calls.some((c) => String(c[0]) === '/api/health')).toBe(true))
  await new Promise((done) => setTimeout(done, 50))
  expect(within(card).getByText('Merge it?')).toBeTruthy()
  expect(card.querySelector('.how')).toBeNull()
  expect(card.querySelector('.panel-t')!.textContent).toContain('D-7')
})

it('test_wide_question_card_keeps_hint_and_code_line', async () => {
  mockWidth(1133)
  stubApi(answering(true))
  const r = render(<TaskDetail taskKey="DEMO-41" />)
  const card = await screen.findByRole('region', { name: 'Your answer' })
  await within(card).findByRole('button', { name: 'Send answer' })
  expect(card.querySelector('.answer-hint')!.textContent).toContain('Pick one, then Send answer.')
  expect(within(card).getByRole('button', { name: 'Copy D-7' })).toBeTruthy()
  r.unmount()
  resetAnswerFlag()
  const f = stubApi(answering(undefined, false))
  render(<TaskDetail taskKey="DEMO-41" />)
  const plain = await screen.findByRole('region', { name: 'Your answer' })
  await waitFor(() => expect(f.mock.calls.some((c) => String(c[0]) === '/api/health')).toBe(true))
  await waitFor(() => expect(plain.querySelector('.how')!.textContent).toContain('Reply to your agent:'))
})
