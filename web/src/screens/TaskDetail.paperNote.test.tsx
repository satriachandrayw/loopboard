// A note to a Paperclip issue on the task page (loopboard#72): the box says it starts the agent, a closed issue takes
// none, and "Your note" says what became of it. Without `note` in the queue read the page is the one before.
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TaskDetail from './TaskDetail'
import { rowLine } from '../activityRow'
import { liveTask } from '../liveRefresh'
import { resetNudgeFlag } from '../nudgeFlag'
import { HELD, NOT_SENT, PAPER } from '../paperNote'
import { rowSign } from '../rowSign'
import { QUEUE } from '../runnerQueueCopy'
import { mockWidth, posts, stubApi, taskView } from '../test/api'
import { actionsPanel, openNudge } from '../test/taskPage'
import { clearToken } from '../token'
import type { ActivityRow, TaskDetailResponse, TaskMessagesResponse } from '../types'

beforeEach(() => { clearToken(); resetNudgeFlag(); mockWidth(1133) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); resetNudgeFlag() })

const URL_ = 'https://p.test/issues/OPS-3'
const NOTE = { runner: 'paperclip', target: 'paperclip:OPS-3', ref: 'OPS-3', url: URL_, agent: 'builder', closed: null }
const T0 = 1_800_000_000
const msg = (extra: Record<string, unknown> = {}) => ({
  id: 1, runner: 'paperclip', kind: 'comment', target: 'paperclip:OPS-3', pr: null, pr_url: null, relay: null, task_key: 'DEMO-41',
  task_summary: 'x', decision_code: null, text: 'Use the short copy.', created_by: 'human:o', created_at: T0, delivered_at: null,
  delivered_evidence: null, acted_at: null, acted_evidence: null, reply: null, link: null, reply_by: null, held_reason: null,
  not_sent_reason: null, state: 'queued', ...extra,
})
const queue = (extra: Record<string, unknown> = {}) => ({ runner: null, target: null, tracked_only: true, source_url: URL_, review: null,
  can_send: true, messages: [], note: NOTE, ...extra })
const task = (extra: Record<string, unknown> = {}) => ({
  ...taskView(41, 'in_progress', { summary: 'Paper work', waiting_on: 'agent:builder', links_summary: { paperclip: { count: 1, state: 'in_progress' } } }),
  merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1,
  links: [{ id: 3, ref: 'paperclip:OPS-3', source: 'paperclip', external_id: 'OPS-3', title: 'Paper work', url: URL_, status_category: 'in_progress',
    category: 'in_progress', owner: 'agent:builder', waiting_on: 'agent:builder', last_activity_at: 1, merged_at: null, live_at: null, stalled: false }],
  ask: null, decisions: [], events: [], activity: [], activity_total: 0, ...extra,
})
function show(q: unknown, t: unknown = task(), extra: Record<string, unknown> = {}) {
  const f = stubApi({ 'GET /api/tasks/DEMO-41': t, 'GET /api/tasks/DEMO-41/messages': q, '/api/epics/DEMO-E1': { epic: null },
    '/api/health': { ok: true, nudge_enabled: true, ...extra }, 'POST /api/tasks/DEMO-41/messages': msg() })
  render(<TaskDetail taskKey="DEMO-41" />)
  return f
}
const noteBox = () => screen.findByRole('region', { name: PAPER.title })

it('the box says that sending starts the agent, and sends one note', async () => {
  const f = show(queue())
  const box = await openNudge('Builder')
  expect(within(box).getByText(PAPER.starts('Builder', 'OPS-3'))).toBeTruthy()
  await userEvent.type(within(box).getByRole('textbox'), 'Short copy')
  await userEvent.click(within(box).getByRole('button', { name: 'Send' }))
  expect(posts(f)).toHaveLength(1)
  expect(JSON.stringify(posts(f))).toContain('Short copy')
})

it('works beside the bump box, and says when nobody is assigned', async () => {
  show(queue({ note: { ...NOTE, agent: null }, no_runner: 'paperclip', agent: 'builder', source_status: null }), task(), { bump_enabled: true })
  const box = await openNudge('Builder')
  expect(within(box).getByText(PAPER.startsNobody('OPS-3'))).toBeTruthy()
})

it('a closed issue takes no note and says why', async () => {
  for (const closed of ['issue_done', 'issue_canceled']) {
    show(queue({ note: { ...NOTE, closed } }))
    const panel = await actionsPanel(true)
    expect(within(panel).getByRole('button', { name: 'Nudge' }).matches(':disabled')).toBe(true)
    expect(within(panel).getByText(PAPER.closed[closed])).toBeTruthy()
    expect(QUEUE.refused[closed]).toBeTruthy()
    cleanup()
  }
})

it('switched off, the page is the one before', async () => {
  show(queue({ note: undefined }))
  const panel = await actionsPanel(true)
  expect(within(panel).getByRole('button', { name: 'Nudge' }).matches(':disabled')).toBe(true)
  expect(within(panel).getByText(QUEUE.refused.tracked_only)).toBeTruthy()
  expect(screen.queryByRole('region', { name: PAPER.title })).toBeNull()
})

it('says Queued, and why it still waits', async () => {
  show(queue({ messages: [msg()] }))
  let p = await noteBox()
  expect(within(p).getByText('Queued')).toBeTruthy()
  expect(within(p).getByText(PAPER.queued('OPS-3'))).toBeTruthy()
  expect(within(p).queryByRole('link')).toBeNull()
  for (const [why, words] of Object.entries(HELD)) {
    cleanup()
    show(queue({ messages: [msg({ held_reason: why })] }))
    p = await noteBox()
    expect(within(p).getByText(words)).toBeTruthy()
  }
})

it('says Sent with a link, then the reply; the newest note only', async () => {
  const sent = { state: 'delivered', delivered_at: T0 + 60, link: `${URL_}#comment-c1` }
  show(queue({ messages: [msg({ id: 2, ...sent }), msg({ text: 'Older' })] }))
  let p = await noteBox()
  expect(within(p).getByText('Sent')).toBeTruthy()
  expect(within(p).getByRole('link').getAttribute('href')).toBe(`${URL_}#comment-c1`)
  expect(within(p).queryByText('Older')).toBeNull()
  cleanup()
  show(queue({ messages: [msg({ ...sent, state: 'acted', acted_at: T0 + 120, reply: 'It is live.', reply_by: 'Builder' })] }))
  p = await noteBox()
  expect(within(p).getByText('Replied')).toBeTruthy()
  expect(within(within(p).getByRole('region', { name: 'Reply' })).getByText('It is live.')).toBeTruthy()
  expect(within(p).getByText(/^Builder replied at/)).toBeTruthy()
})

it('says Not sent with each reason, on a canceled task too', async () => {
  for (const [why, words] of Object.entries(NOT_SENT)) {
    show(queue({ messages: [msg({ state: 'not_sent', not_sent_reason: why, not_sent_at: T0 })] }), task(why === 'issue_canceled' ? { status: 'canceled' } : {}))
    const p = await noteBox()
    expect(within(p).getByText('Not sent')).toBeTruthy()
    expect(p.textContent).toContain(words)
    // a link only where opening the issue helps, never for his own wording or a late note
    expect(within(p).queryByRole('link')?.getAttribute('href') ?? null).toBe(['review_format', 'too_old', 'not_on_board'].includes(why) ? null : URL_)
    cleanup()
  }
})

it('after a note found the agent paused, the box says to resume it first', async () => {
  show(queue({ messages: [msg({ state: 'not_sent', not_sent_reason: 'agent_paused', not_sent_at: T0 })] }))
  const box = await openNudge('Builder')
  expect(within(box).getByText(PAPER.wasPaused('Builder'))).toBeTruthy()
})

it('the epic log names Paperclip and says why in a few words', () => {
  const row = (kind: string, payload: Record<string, unknown>) => ({ type: 'event', id: 1, at: T0, actor: 'notes', via: 'api', kind, payload }) as unknown as ActivityRow
  expect(rowLine(row('task.message_queued', { kind: 'comment', runner: 'paperclip' })).line).toBe('Note to Paperclip')
  expect(rowLine(row('task.message_delivered', { evidence: 'comment posted', link: URL_ })).line).toBe('Sent to Paperclip')
  expect(rowLine(row('task.message_not_sent', { evidence: 'x', reason: 'agent_paused' })).line).toBe('Not sent: the agent is paused')
})

it('the activity words each step', () => {
  const row = (kind: string, payload: Record<string, unknown>, m: Record<string, unknown> = {}) => ({ type: 'event', id: 1, at: T0, actor: 'notes',
    via: 'api', kind, payload, message: { kind: 'comment', text: 'Short copy', runner: 'paperclip', ...m } }) as unknown as ActivityRow
  expect(rowLine(row('task.message_queued', { target: 'paperclip:OPS-3' })).line).toBe('Nudge · Short copy')
  expect(rowLine(row('task.message_queued', {}, { not_sent_reason: 'agent_paused' })).detail).toContain(`Not sent: ${NOT_SENT.agent_paused}`)
  expect(rowLine(row('task.message_delivered', { evidence: 'comment posted', link: URL_ }))).toMatchObject({ line: 'Sent to Paperclip', href: URL_ })
  expect(rowLine(row('task.message_not_sent', { reason: 'too_old' })).line).toBe('Not sent · waited over 24 hours')
  expect(rowLine(row('task.message_acted', { reply: 'Done.', reply_by: 'Builder' }))).toMatchObject({ line: 'Replied · Done.', tag: 'Builder' })
})

it('a row says where the note stands, and lets a refused one go after a day', () => {
  const sign = (state: 'queued' | 'delivered' | 'not_sent', age: number) =>
    rowSign({ ...taskView(1, 'in_progress'), waiting_on: 'agent:builder', links_summary: {}, note: { state, runner: 'paperclip', at: T0 - age } } as never, T0)?.text
  expect(sign('queued', 60)).toBe('Queued for Paperclip')
  expect(sign('queued', 86401)).toBe('Note waited over a day')
  expect(sign('delivered', 7200)).toMatch(/^Sent to Builder/)
  expect(sign('not_sent', 60)).toBe('Note not sent')
  expect(sign('not_sent', 86401)).toBeUndefined()
})

it('the page stops re-reading once a note was not sent', () => {
  const t = task({ waiting_on: 'human:owner' }) as unknown as TaskDetailResponse
  const q = (state: string) => queue({ messages: [msg({ state })] }) as unknown as TaskMessagesResponse
  expect(liveTask(t, q('delivered'))).toBe(true)
  expect(liveTask(t, q('not_sent'))).toBe(false)
})
