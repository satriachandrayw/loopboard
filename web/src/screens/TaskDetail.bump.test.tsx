// The bump box (issue #30, slice 2): with the Worker switch BUMP_AGENTS on, every open task that waits on an agent
// offers the nudge: a task with no agent record says an agent finds or starts the work (issue #77), a stalled one opens on a filled-in
// Continue, and an agent no runner reaches shows Nudge disabled with why and where the work stands at its source
// (loopboard#55: the reason sits under the actions panel's row).
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TaskDetail from './TaskDetail'
import { resetAnswerFlag } from '../answerFlag'
import { resetNudgeFlag } from '../nudgeFlag'
import { clearToken } from '../token'
import { mockWidth, posts, stubApi, taskView, urls } from '../test/api'
import css from './taskDetail.css?raw'
import { ACTIONS } from '../runnerQueueCopy'
import { actionsPanel, openNudge } from '../test/taskPage'

const NOW = 1_800_000_000
beforeEach(() => { clearToken(); resetNudgeFlag(); resetAnswerFlag(); mockWidth(1133) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); resetNudgeFlag(); resetAnswerFlag() })

const CONTINUE = 'Carry on with this task. If something blocks you, tell me what you need.'
const UNLINKED = 'An agent finds who has this work, or starts it, and replies here. Shows Delivered, then Acted.'

const link = (id: number, source: string, title: string, category: string, extra: Record<string, unknown> = {}) => ({
  id, ref: `${source}:${id}`, source, external_id: String(id), title, url: `https://x.test/${id}`, status_category: category,
  category, owner: null, waiting_on: null, last_activity_at: 1, merged_at: null, live_at: null, stalled: false, ...extra,
})
const task = (extra: Record<string, unknown> = {}) => ({
  ...taskView(41, 'todo', { summary: 'Fix the copy', waiting_on: 'agent:builder', stalled: false }),
  merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1, links: [], ask: null, decisions: [], events: [],
  activity: [{ type: 'event', id: 1, at: 10, actor: 'owner', via: 'api', kind: 'task.created', payload: {} }],
  activity_total: 1, ...extra,
})
const unlinked = (extra: Record<string, unknown> = {}) => ({ runner: 'hermes', target: 'task:DEMO-41', tracked_only: false,
  source_url: null, review: null, can_send: true, messages: [], unlinked: true, agent: 'builder', ...extra })
const queued = { id: 9, runner: 'hermes', kind: 'comment', target: 'task:DEMO-41', pr: null, pr_url: null, relay: null,
  task_key: 'DEMO-41', task_summary: 'Fix the copy', decision_code: null, text: CONTINUE, created_by: 'human:o',
  created_at: NOW - 60, delivered_at: null, delivered_evidence: null, acted_at: null, acted_evidence: null, reply: null,
  task_criteria: [], state: 'queued' }
const routes = (t: unknown, q: unknown, bump = true) => ({
  'GET /api/tasks/DEMO-41': t, 'GET /api/tasks/DEMO-41/messages': q,
  '/api/epics/DEMO-E1': { epic: { key: 'DEMO-E1', title: 'Risk check', goal: 'A public lookup.' } },
  '/api/health': { ok: true, principal: 'owner', nudge_enabled: true, ...(bump ? { bump_enabled: true } : {}) },
})
const hint = (box: HTMLElement) => box.querySelector('.nudge-hint')!.textContent
// Why Nudge is disabled, and where the work stands, under the actions panel's row.
const why = (panel: HTMLElement) => panel.querySelector('.ta-why')!.textContent
const nudgeOff = async (panel: HTMLElement) =>
  waitFor(() => expect(within(panel).getByRole('button', { name: 'Nudge' }).matches(':disabled')).toBe(true))
const textbox = (box: HTMLElement) => within(box).getByRole('textbox') as HTMLTextAreaElement

it('test_a_task_with_no_record_says_an_agent_finds_or_starts_the_work', async () => {
  stubApi(routes(task(), unlinked()))
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await openNudge('Builder')
  expect(hint(box)).toBe(UNLINKED)
  expect(textbox(box).value).toBe('')
  expect(within(box).getByRole('button', { name: 'Send' })).toBeTruthy()
  // the task's other actions need a runner record: Ask to validate waits for a link, and says so
  const panel = await actionsPanel()
  expect(within(panel).getByRole('button', { name: 'Ask to validate' }).matches(':disabled')).toBe(true)
  expect(why(panel)).toBe(ACTIONS.unlinked)
  expect(panel.textContent).not.toMatch(/Hermes|\bcard\b/)
})

it('test_a_stalled_task_opens_on_continue', async () => {
  const f = stubApi({ ...routes(task({ stalled: true }), unlinked()),
    'POST /api/tasks/DEMO-41/messages': () => ({ id: 9 }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await openNudge('Builder')
  expect(textbox(box).value).toBe(CONTINUE)
  await userEvent.click(within(box).getByRole('button', { name: 'Continue' }))
  await waitFor(() => expect(posts(f)).toEqual([
    { url: '/api/tasks/DEMO-41/messages', body: { kind: 'comment', text: CONTINUE } }]))
})

it('test_an_edited_continue_sends_as_a_note', async () => {
  stubApi(routes(task({ stalled: true }), unlinked()))
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await openNudge('Builder')
  await userEvent.type(textbox(box), ' Start with the phone page.')
  expect(within(box).getByRole('button', { name: 'Send' })).toBeTruthy()
  expect(within(box).queryByRole('button', { name: 'Continue' })).toBeNull()
})

it('test_continue_is_disabled_while_one_waits_but_a_typed_note_still_sends', async () => {
  stubApi(routes(task({ stalled: true }), unlinked({ messages: [queued] })))
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await openNudge('Builder')
  expect(textbox(box).value).toBe('')
  const wait = within(box).getByRole('button', { name: 'Queued, waiting for an agent' }) as HTMLButtonElement
  expect(wait.disabled).toBe(true)
  // its long label may wrap rather than squeeze the text box on a phone (taskDetail.css `.nudge-send.nudge-wait`)
  expect(wait.classList.contains('nudge-wait')).toBe(true)
  expect(css).toMatch(/\.nudge-send\.nudge-wait\s*\{[^}]*flex:\s*0 1 auto;[^}]*max-width:\s*45%/)
  await userEvent.type(textbox(box), 'Use the short copy.')
  expect((within(box).getByRole('button', { name: 'Send' }) as HTMLButtonElement).disabled).toBe(false)
})

it('test_a_delivered_continue_frees_the_button', async () => {
  stubApi(routes(task({ stalled: true }), unlinked({ messages: [{ ...queued, state: 'delivered', delivered_at: NOW }] })))
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await openNudge('Builder')
  expect(textbox(box).value).toBe(CONTINUE)
  expect((within(box).getByRole('button', { name: 'Continue' }) as HTMLButtonElement).disabled).toBe(false)
})

it('test_a_paperclip_agent_shows_the_box_disabled_with_its_pr_status', async () => {
  const status = { source: 'github', ref: 'acme/app#5', url: 'https://x.test/pr5', status: 'open', category: 'review',
    synced_at: Math.floor(Date.now() / 1000) - 2 * 3600 }
  stubApi(routes(task({ waiting_on: 'agent:planner', stalled: true }), { runner: null, target: null, tracked_only: false,
    source_url: 'https://x.test/pr5', review: null, can_send: true, messages: [], no_runner: 'paperclip', agent: 'planner',
    source_status: status }))
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await actionsPanel()
  await nudgeOff(box) // no note, so no Continue either: nothing would carry it
  expect(screen.queryByRole('form', { name: 'Nudge Planner' })).toBeNull()
  expect(why(box)).toBe('Planner works in Paperclip, which Loopboard only tracks. Nudge it at its source ↗')
  expect(within(box).getByRole('link', { name: 'Nudge it at its source ↗' }).getAttribute('href')).toBe('https://x.test/pr5')
  expect(box.querySelector('.ta-source')!.textContent).toBe('GitHub PR acme/app#5: Open. Last change synced 2 hours ago.')
  expect(box.querySelectorAll('.ta-why')).toHaveLength(1) // Ask to validate shares the reason: it shows once
})

it('test_a_paperclip_task_shows_its_issue_status', async () => {
  const status = { source: 'paperclip', ref: 'ACME-3', url: 'https://x.test/5', status: 'in_progress',
    category: 'in_progress', synced_at: Math.floor(Date.now() / 1000) - 3 * 86400 }
  stubApi(routes(task({ waiting_on: 'agent:planner', links: [link(5, 'paperclip', 'Paper work', 'in_progress')] }),
    { runner: null, target: null, tracked_only: true, source_url: 'https://x.test/5', review: null, can_send: true,
      messages: [], agent: 'planner', source_status: status }))
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await actionsPanel()
  await nudgeOff(box)
  expect(why(box)).toBe('Planner works in Paperclip, which Loopboard only tracks. Nudge it at its source ↗')
  expect(box.querySelector('.ta-source')!.textContent).toBe('Paperclip issue ACME-3: In progress. Last change synced 3 days ago.')
})

it('test_an_agent_with_no_record_and_no_runner_says_so', async () => {
  stubApi(routes(task({ waiting_on: 'agent:planner' }), { runner: null, target: null, tracked_only: false,
    source_url: null, review: null, can_send: true, messages: [], no_runner: 'paperclip', agent: 'planner',
    source_status: null }))
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await actionsPanel()
  await nudgeOff(box)
  expect(why(box)).toBe('Planner works in Paperclip, which Loopboard only tracks.')
  expect(box.querySelector('.ta-why a')).toBeNull()
  expect(box.querySelector('.ta-source')!.textContent).toBe('No Paperclip issue, GitHub issue or PR is linked.')
})

it('test_an_unknown_agent_shows_the_box_disabled', async () => {
  const status = { source: 'github-issues', ref: 'acme/app#9', url: 'https://x.test/9', status: 'needs-triage',
    category: 'backlog', synced_at: Math.floor(Date.now() / 1000) - 120 }
  stubApi(routes(task({ waiting_on: 'agent:ghostbot' }), { runner: null, target: null, tracked_only: false,
    source_url: 'https://x.test/9', review: null, can_send: true, messages: [], no_runner: 'unknown', agent: 'ghostbot',
    source_status: status }))
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await actionsPanel()
  await nudgeOff(box)
  expect(why(box)).toBe('Loopboard can\u2019t reach Ghostbot yet: no runner takes its notes.')
  expect(box.querySelector('.ta-source')!.textContent).toBe('GitHub issue acme/app#9: Needs triage. Last change synced 2 minutes ago.')
})

it('test_the_activity_says_what_happens_to_the_note_not_the_raw_target', async () => {
  const row = { type: 'event', id: 2, at: 20, actor: 'owner@example.com', via: 'api', kind: 'task.message_queued',
    payload: { kind: 'comment', message: 9, runner: 'hermes', target: 'task:DEMO-41' },
    message: { kind: 'comment', text: CONTINUE, runner: 'hermes', delivered_at: null, acted_at: null, reply: null } }
  stubApi(routes(task({ activity: [row], activity_total: 1 }), unlinked({ messages: [queued] })))
  render(<TaskDetail taskKey="DEMO-41" />)
  const act = await screen.findByRole('region', { name: 'Activity' })
  await waitFor(() => expect(act.querySelector('[data-id="e2"]')).toBeTruthy())
  await userEvent.click(act.querySelector('[data-id="e2"] .act-line') as HTMLElement)
  expect(act.textContent).toContain('Goes to an agent that finds who has this work, or starts it')
  expect(act.textContent).not.toContain('task:DEMO-41')
})

it('test_no_queue_read_for_a_task_with_no_record_while_the_bump_is_off_or_the_task_is_closed', async () => {
  for (const [t, bump] of [[task(), false], [task({ status: 'done' }), true], [task({ waiting_on: 'human:owner' }), true]] as const) {
    resetNudgeFlag()
    const f = stubApi(routes(t, unlinked(), bump))
    render(<TaskDetail taskKey="DEMO-41" />)
    await screen.findByRole('heading', { level: 1, name: 'Fix the copy' })
    for (let i = 0; i < 4; i++) await new Promise((done) => setTimeout(done, 25))
    expect(urls(f).some((u) => u.endsWith('/messages'))).toBe(false)
    expect(screen.queryByRole('form', { name: /^Nudge/ })).toBeNull()
    cleanup()
  }
})
