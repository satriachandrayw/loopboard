// A task waiting for his Confirm done takes a note to its agent (issue #36): with the nudge and the bump box on, the
// actions panel's Nudge opens a note that asks what is missing; when no runner carries one, Nudge is disabled and says
// where to tell the agent instead (loopboard#55). The Needs you row leads to the task page.
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NeedsYou from './NeedsYou'
import TaskDetail from './TaskDetail'
import { resetAnswerFlag } from '../answerFlag'
import { resetNudgeFlag } from '../nudgeFlag'
import { clearToken } from '../token'
import { mockWidth, needsRow, posts, stubApi, taskView } from '../test/api'
import css from '../index.css?raw'
import { actionsPanel, openNudge } from '../test/taskPage'

beforeEach(() => { clearToken(); resetNudgeFlag(); resetAnswerFlag(); mockWidth(1133) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); resetNudgeFlag(); resetAnswerFlag() })

const HOW = 'Press Confirm done, or tell your agent what is missing.'
const confirmAsk = { ask_kind: 'confirm', question: 'The agent says this is done. Is it?', answer_how: HOW,
  reply_code: null, auto: true, missing_question: false, url: null }
const task = (extra: Record<string, unknown> = {}) => ({
  ...taskView(41, 'review', { summary: 'Fix the copy', waiting_on: 'agent:builder', stalled: true,
    flags: ['awaiting_confirmation'], reason: 'Done by an agent; waiting for a human to confirm', waits_on_you: true }),
  merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1, links: [], ask: confirmAsk, decisions: [],
  events: [], activity: [{ type: 'event', id: 1, at: 10, actor: 'owner', via: 'api', kind: 'task.created', payload: {} }],
  activity_total: 1, ...extra,
})
const unlinked = { runner: 'hermes', target: 'task:DEMO-41', tracked_only: false, source_url: null, review: null,
  can_send: true, messages: [], unlinked: true, agent: 'builder' }
const routes = (t: unknown, q: unknown, bump = true) => ({
  'GET /api/tasks/DEMO-41': t, 'GET /api/tasks/DEMO-41/messages': q,
  '/api/epics/DEMO-E1': { epic: { key: 'DEMO-E1', title: 'Risk check', goal: 'A public lookup.' } },
  '/api/health': { ok: true, principal: 'owner', nudge_enabled: true, ...(bump ? { bump_enabled: true } : {}) },
})
const textbox = (box: HTMLElement) => within(box).getByRole('textbox') as HTMLTextAreaElement
// The Confirm card is the actions panel itself (loopboard#55): Confirm done first, Nudge second, its reason under them.
const why = (panel: HTMLElement) => panel.querySelector('.ta-why')!.textContent
const ready = async () => {
  const panel = await actionsPanel()
  await waitFor(() => expect(within(panel).getByRole('group', { name: 'Main actions' }).textContent).toBe('Confirm doneNudgeMore'))
  expect(panel.querySelector('.panel-h h2')!.textContent).toBe('Waiting on you')
  expect(document.querySelector('.td-q')).toBeNull() // no second card asks it
  return panel
}
const nudgeOff = (panel: HTMLElement) => within(panel).getByRole('button', { name: 'Nudge' }).matches(':disabled')

it('test_a_task_awaiting_confirm_with_no_record_shows_the_box_under_confirm', async () => {
  const f = stubApi({ ...routes(task(), unlinked), 'POST /api/tasks/DEMO-41/messages': () => ({ id: 9 }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  const panel = await ready()
  const box = await openNudge('Builder')
  expect(panel.contains(box)).toBe(true)
  // a done task gets no Continue, even when stalled: the note asks what is missing
  expect(textbox(box).value).toBe('')
  expect(textbox(box).placeholder).toBe('Tell Builder what is missing…')
  expect(within(box).queryByRole('button', { name: 'Continue' })).toBeNull()
  await userEvent.type(textbox(box), 'The empty state is still missing.')
  await userEvent.click(within(box).getByRole('button', { name: 'Send' }))
  await waitFor(() => expect(posts(f)).toEqual([
    { url: '/api/tasks/DEMO-41/messages', body: { kind: 'comment', text: 'The empty state is still missing.' } }]))
})

it('test_a_task_awaiting_confirm_with_a_record_takes_the_nudge_path', async () => {
  const card = { id: 7, ref: 'kanban:7', source: 'kanban', external_id: 't_7', title: 'Card work', url: null,
    status_category: 'canceled', category: 'canceled', owner: null, waiting_on: null, last_activity_at: 1,
    merged_at: null, live_at: null, stalled: false }
  stubApi(routes(task({ links: [card] }), { ...unlinked, target: 'kanban:t_7', unlinked: undefined, agent: undefined }))
  render(<TaskDetail taskKey="DEMO-41" />)
  const panel = await ready()
  await userEvent.click(within(panel).getByRole('button', { name: 'Nudge' }))
  const box = await screen.findByRole('form', { name: /^Nudge / })
  expect(textbox(box).disabled).toBe(false)
  expect(textbox(box).placeholder).toMatch(/ what is missing…$/)
})

it('test_an_agent_no_runner_reaches_says_where_to_tell_it', async () => {
  stubApi(routes(task({ waiting_on: 'agent:ghostbot' }), { runner: null, target: null, tracked_only: false,
    source_url: null, review: null, can_send: true, messages: [], no_runner: 'unknown', agent: 'ghostbot',
    source_status: null }))
  render(<TaskDetail taskKey="DEMO-41" />)
  const panel = await ready()
  expect(nudgeOff(panel)).toBe(true)
  expect(why(panel)).toBe('Loopboard can\u2019t reach Ghostbot yet: no runner takes its notes.')
})

it('test_a_paperclip_agent_with_no_issue_is_told_in_paperclip', async () => {
  stubApi(routes(task({ waiting_on: 'agent:planner' }), { runner: null, target: null, tracked_only: false,
    source_url: null, review: null, can_send: true, messages: [], no_runner: 'paperclip', agent: 'planner',
    source_status: null }))
  render(<TaskDetail taskKey="DEMO-41" />)
  const panel = await ready()
  expect(nudgeOff(panel)).toBe(true)
  expect(why(panel)).toBe('Planner works in Paperclip, which Loopboard only tracks.')
})

it('test_a_paperclip_agent_is_told_on_its_issue', async () => {
  const status = { source: 'paperclip', ref: 'ACME-3', url: 'https://x.test/3', status: 'done', category: 'done',
    synced_at: null }
  stubApi(routes(task({ waiting_on: 'agent:planner' }), { runner: null, target: null, tracked_only: true,
    source_url: 'https://x.test/3', review: null, can_send: true, messages: [], agent: 'planner', source_status: status }))
  render(<TaskDetail taskKey="DEMO-41" />)
  const panel = await ready()
  expect(nudgeOff(panel)).toBe(true)
  expect(why(panel)).toBe('Planner works in Paperclip, which Loopboard only tracks. Nudge it at its source ↗')
  expect(within(panel).getByRole('link', { name: 'Nudge it at its source ↗' }).getAttribute('href')).toBe('https://x.test/3')
})

// R2 a (fix round): a task waiting for his confirm with no agent named shows Nudge disabled with the reason, and his
// Confirm stays.
const noAgent = { runner: null, target: null, tracked_only: false, source_url: null, review: null, can_send: true,
  messages: [], no_runner: 'no_agent', agent: null, source_status: null }
const NO_AGENT_HOW = 'Press Confirm done if the work is finished. No agent is named on this task.'

it('test_a_task_awaiting_confirm_with_no_agent_shows_the_box_disabled_with_why', async () => {
  stubApi(routes(task({ waiting_on: 'human:owner', owner: 'owner' }), noAgent))
  render(<TaskDetail taskKey="DEMO-41" />)
  const panel = await ready()
  expect(nudgeOff(panel)).toBe(true)
  expect(why(panel)).toBe('No agent is named on this task, so there is no one to send a note to.')
  expect(panel.querySelector('.ta-source')).toBeNull() // no "nothing is linked" line: there is no agent to look up
  expect(panel.querySelectorAll('.ta-why')).toHaveLength(1)
})

it('test_with_the_bump_box_off_confirm_stays_and_nudge_says_why', async () => {
  stubApi(routes(task(), { runner: null, target: null, tracked_only: false, source_url: null, review: null,
    can_send: true, messages: [] }, false))
  render(<TaskDetail taskKey="DEMO-41" />)
  const panel = await ready()
  expect(nudgeOff(panel)).toBe(true)
  expect(why(panel)).toBe('Loopboard can\u2019t reach Builder yet: no runner takes its notes.')
  expect(screen.queryByRole('form', { name: /^Nudge / })).toBeNull()
})

const row = needsRow('DEMO-41', 'confirm', { title: 'Fix the copy', question: confirmAsk.question, reply_code: null,
  reasons: ['awaiting your confirmation'], answer_how: HOW, waiting_on: 'agent:builder' })

it('test_the_needs_you_row_leads_to_the_task_page', async () => {
  for (const [width, href] of [[390, '#/task/DEMO-41/fix-the-copy'], [1440, '#/inbox?tab=needs&sel=DEMO-41']] as const) {
    resetNudgeFlag()
    mockWidth(width)
    stubApi({ '/api/needs-you': [row], ...routes(task(), unlinked) })
    render(<NeedsYou />)
    const li = (await screen.findByText('Fix the copy', { selector: '.ti a, .ti' })).closest('li')!
    const tell = await within(li).findByRole('link', { name: 'Tell the agent what is missing ›' })
    expect(tell.getAttribute('href')).toBe(href)
    expect(within(li).getByRole('button', { name: 'Confirm done' })).toBeTruthy()
    cleanup()
  }
  // the link sits on the button's line: the global `.more` top margin is cancelled there
  expect(css).toMatch(/\.btns \.more\.confirm-tell\s*\{\s*margin-top:\s*0;/)
})

it('test_the_needs_you_row_of_a_task_with_no_agent_promises_no_note', async () => {
  const mine = needsRow('DEMO-42', 'confirm', { title: 'Mine to check', question: confirmAsk.question, reply_code: null,
    reasons: ['awaiting your confirmation'], answer_how: HOW, waiting_on: 'human:owner' })
  stubApi({ '/api/needs-you': [row, mine], ...routes(task(), unlinked) })
  render(<NeedsYou />)
  const li = (await screen.findByText('Mine to check', { selector: '.ti a, .ti' })).closest('li')!
  const other = screen.getByText('Fix the copy', { selector: '.ti a, .ti' }).closest('li')!
  // the agent's row gets its link once the switches are read; the no-agent row never does, and its line changes
  await within(other).findByRole('link', { name: 'Tell the agent what is missing ›' })
  expect(within(li).queryByRole('link', { name: /what is missing/ })).toBeNull()
  expect(within(li).getByText(NO_AGENT_HOW)).toBeTruthy()
  expect(within(li).queryByText(HOW)).toBeNull()
  expect(within(li).getByRole('button', { name: 'Confirm done' })).toBeTruthy()
})

it('test_a_no_agent_task_with_its_own_question_keeps_its_reply_line', async () => {
  // LOOPBOARD-21's shape: waits on him with a stored question; the confirm comes from the agent's done
  const own = needsRow('DEMO-43', 'decide', { title: 'Start the reply box', question: 'Start the reply box?',
    reply_code: 'start reply box', reasons: ['awaiting your confirmation'], answer_how: 'reply: start reply box',
    waiting_on: 'human:owner' })
  stubApi({ '/api/needs-you': [row, own], ...routes(task(), unlinked) })
  render(<NeedsYou />)
  const li = (await screen.findByText('Start the reply box', { selector: '.ti a, .ti' })).closest('li')!
  const other = screen.getByText('Fix the copy', { selector: '.ti a, .ti' }).closest('li')!
  await within(other).findByRole('link', { name: 'Tell the agent what is missing ›' })
  expect(within(li).queryByRole('link', { name: /what is missing/ })).toBeNull()
  expect(li.textContent).toContain('reply: start reply box')
  expect(li.textContent).not.toContain(NO_AGENT_HOW)
})
