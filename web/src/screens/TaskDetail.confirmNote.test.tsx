// A task waiting for his Confirm done takes a note to its agent (issue #36): with the nudge and the bump box on, the
// existing nudge box shows under the Confirm card and asks what is missing; the card's line says where the note goes,
// or, when no runner carries one, where to tell the agent instead. The Needs you row leads to the task page.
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
const howLine = () => document.querySelector('.td-q .how')?.textContent ?? null

it('test_a_task_awaiting_confirm_with_no_record_shows_the_box_under_confirm', async () => {
  const f = stubApi({ ...routes(task(), unlinked), 'POST /api/tasks/DEMO-41/messages': () => ({ id: 9 }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await screen.findByRole('region', { name: 'Nudge Builder' })
  expect(screen.getByRole('button', { name: 'Confirm done' })).toBeTruthy() // his confirm stays
  // a done task gets no Continue, even when stalled: the box asks what is missing
  expect(textbox(box).value).toBe('')
  expect(textbox(box).placeholder).toBe('Tell Builder what is missing…')
  expect(within(box).queryByRole('button', { name: 'Continue' })).toBeNull()
  expect(howLine()).toBe('Press Confirm done, or tell Builder what is missing in the box below.')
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
  const box = await screen.findByRole('region', { name: /^Nudge / })
  expect(textbox(box).disabled).toBe(false)
  expect(textbox(box).placeholder).toMatch(/ what is missing…$/)
  expect(howLine()).toMatch(/ what is missing in the box below\.$/)
})

it('test_an_agent_no_runner_reaches_says_where_to_tell_it', async () => {
  stubApi(routes(task({ waiting_on: 'agent:ghostbot' }), { runner: null, target: null, tracked_only: false,
    source_url: null, review: null, can_send: true, messages: [], no_runner: 'unknown', agent: 'ghostbot',
    source_status: null }))
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await screen.findByRole('region', { name: 'Nudge Ghostbot' })
  expect(textbox(box).disabled).toBe(true)
  expect(howLine()).toBe('Press Confirm done, or tell Ghostbot what is missing where it runs: Loopboard can’t send it a note.')
})

it('test_a_paperclip_agent_with_no_issue_is_told_in_paperclip', async () => {
  stubApi(routes(task({ waiting_on: 'agent:planner' }), { runner: null, target: null, tracked_only: false,
    source_url: null, review: null, can_send: true, messages: [], no_runner: 'paperclip', agent: 'planner',
    source_status: null }))
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await screen.findByRole('region', { name: 'Nudge Planner' })
  expect(textbox(box).disabled).toBe(true)
  expect(howLine()).toBe('Press Confirm done, or tell Planner what is missing in Paperclip.')
})

it('test_a_paperclip_agent_is_told_on_its_issue', async () => {
  const status = { source: 'paperclip', ref: 'ACME-3', url: 'https://x.test/3', status: 'done', category: 'done',
    synced_at: null }
  stubApi(routes(task({ waiting_on: 'agent:planner' }), { runner: null, target: null, tracked_only: true,
    source_url: 'https://x.test/3', review: null, can_send: true, messages: [], agent: 'planner', source_status: status }))
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await screen.findByRole('region', { name: 'Nudge Planner' })
  expect(textbox(box).disabled).toBe(true)
  expect(howLine()).toBe('Press Confirm done, or tell Planner what is missing on its Paperclip issue.')
})

// R2 a (fix round): a task waiting for his confirm with no agent named shows the box disabled with the reason; the
// card's line no longer tells him to tell an agent, and his Confirm stays.
const NO_AGENT_HOW = 'Press Confirm done if the work is finished. No agent is named on this task.'
const noAgent = { runner: null, target: null, tracked_only: false, source_url: null, review: null, can_send: true,
  messages: [], no_runner: 'no_agent', agent: null, source_status: null }

it('test_a_task_awaiting_confirm_with_no_agent_shows_the_box_disabled_with_why', async () => {
  stubApi(routes(task({ waiting_on: 'human:owner', owner: 'owner' }), noAgent))
  render(<TaskDetail taskKey="DEMO-41" />)
  const box = await screen.findByRole('region', { name: 'Nudge the agent' })
  expect(textbox(box).disabled).toBe(true)
  expect(textbox(box).placeholder).toBe('No agent to send a note to')
  expect(within(box).getByRole('button', { name: 'Send' }).hasAttribute('disabled')).toBe(true)
  expect(within(box).getByRole('alert').textContent).toBe('No agent is named on this task, so there is no one to send a note to.')
  expect(box.querySelector('.nudge-source')).toBeNull() // no "nothing is linked" line: there is no agent to look up
  expect(howLine()).toBe(NO_AGENT_HOW)
  expect(howLine()).not.toMatch(/tell/i)
  expect(screen.getByRole('button', { name: 'Confirm done' })).toBeTruthy()
})

it('test_with_the_bump_box_off_the_confirm_card_keeps_its_line', async () => {
  stubApi(routes(task(), { runner: null, target: null, tracked_only: false, source_url: null, review: null,
    can_send: true, messages: [] }, false))
  render(<TaskDetail taskKey="DEMO-41" />)
  await screen.findByRole('button', { name: 'Confirm done' })
  await waitFor(() => expect(howLine()).toBe(HOW))
  expect(screen.queryByRole('region', { name: /^Nudge / })).toBeNull()
})

const row = needsRow('DEMO-41', 'confirm', { title: 'Fix the copy', question: confirmAsk.question, reply_code: null,
  reasons: ['awaiting your confirmation'], answer_how: HOW, waiting_on: 'agent:builder' })

it('test_the_needs_you_row_leads_to_the_task_page', async () => {
  for (const [width, href] of [[390, '#/task/DEMO-41'], [1440, '#/inbox?tab=needs&sel=DEMO-41']] as const) {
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
