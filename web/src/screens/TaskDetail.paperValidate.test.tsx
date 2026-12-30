// Ask to validate on a Paperclip task (loopboard#111): one tap, one request at a time, and the answer under its request.
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TaskDetail from './TaskDetail'
import { rowLine } from '../activityRow'
import { fmtWib, nowSeconds } from '../format'
import { resetNudgeFlag } from '../nudgeFlag'
import { checkReply, checkText, HELD, held, NOT_SENT, notSent, PAPER, verdictLine, verdicts } from '../paperNote'
import { QUEUE } from '../runnerQueueCopy'
import { json, mockWidth, posts, stubApi, taskView } from '../test/api'
import { actionsPanel } from '../test/taskPage'
import { clearToken } from '../token'
import type { ActivityRow } from '../types'

beforeEach(() => { clearToken(); resetNudgeFlag(); mockWidth(1133) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); resetNudgeFlag() })

const URL_ = 'https://p.test/issues/OPS-3'
const NOTE = { runner: 'paperclip', target: 'paperclip:OPS-3', ref: 'OPS-3', url: URL_, agent: 'builder', closed: null }
const T0 = nowSeconds() - 600
const msg = (extra: Record<string, unknown> = {}) => ({
  id: 1, runner: 'paperclip', kind: 'validate', target: 'paperclip:OPS-3', pr: null, pr_url: null, relay: null, task_key: 'DEMO-41',
  task_summary: 'x', task_criteria: ['It opens on a phone.', 'Every size has centimetres.', 'Check: open it live.'], decision_code: null, text: null,
  created_by: 'human:o', created_at: T0, delivered_at: null, delivered_evidence: null, acted_at: null, acted_evidence: null, reply: null, link: null,
  reply_by: null, held_reason: null, not_sent_reason: null, state: 'queued', ...extra,
})
const SENT = { state: 'delivered', delivered_at: T0 + 60, link: `${URL_}#comment-c1` }
const queue = (extra: Record<string, unknown> = {}) => ({ runner: null, target: null, tracked_only: true, source_url: URL_, review: null,
  can_send: true, messages: [], note: NOTE, ...extra })
const task = (extra: Record<string, unknown> = {}) => ({
  ...taskView(41, 'in_progress', { summary: 'Paper work', waiting_on: 'agent:builder', links_summary: { paperclip: { count: 1, state: 'in_progress' } } }),
  merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1,
  links: [{ id: 3, ref: 'paperclip:OPS-3', source: 'paperclip', external_id: 'OPS-3', title: 'Paper work', url: URL_, status_category: 'in_progress',
    category: 'in_progress', owner: 'agent:builder', waiting_on: 'agent:builder', last_activity_at: 1, merged_at: null, live_at: null, stalled: false }],
  ask: null, decisions: [], events: [], activity: [], activity_total: 0, ...extra,
})
function show(q: unknown, post: unknown = json(msg(), 201)) {
  const f = stubApi({ 'GET /api/tasks/DEMO-41': task(), 'GET /api/tasks/DEMO-41/messages': q, '/api/epics/DEMO-E1': { epic: null },
    '/api/health': { ok: true, nudge_enabled: true }, 'POST /api/tasks/DEMO-41/messages': post })
  render(<TaskDetail taskKey="DEMO-41" />)
  return f
}
const ask = async () => within(await actionsPanel(true)).getByRole('button', { name: 'Ask to validate' })
const box = () => screen.findByRole('region', { name: PAPER.checkTitle })

it('one tap sends it, and the line says that it starts the agent', async () => {
  const f = show(queue())
  const b = await ask()
  expect(b.matches(':disabled')).toBe(false)
  expect(screen.getByText(PAPER.asks('Builder', 'OPS-3'))).toBeTruthy()
  await userEvent.click(b)
  expect(posts(f)).toEqual([{ url: '/api/tasks/DEMO-41/messages', body: { kind: 'validate' } }])
})

it('while one waits the button is off and says why', async () => {
  for (const [m, why] of [[msg(), PAPER.checkQueued('OPS-3')], [msg(SENT), PAPER.checkSent('Builder', fmtWib(T0 + 60 + 86400))]] as const) {
    show(queue({ messages: [m] }))
    expect((await ask()).matches(':disabled')).toBe(true)
    expect(screen.getByText(why)).toBeTruthy()
    cleanup()
  }
})

it('a day without an answer, an answer or a refusal lets him ask again', async () => {
  for (const m of [msg({ ...SENT, delivered_at: nowSeconds() - 86401 }), msg({ ...SENT, state: 'acted', acted_at: T0 + 90, reply: '1. met' }),
    msg({ state: 'not_sent', not_sent_reason: 'too_old', not_sent_at: T0 })]) {
    show(queue({ messages: [m] }))
    expect((await ask()).matches(':disabled')).toBe(false)
    cleanup()
  }
})

it('under a pull request to review, the cost shows once More is open', async () => {
  const review = { pr: 'github:acme/app#5', url: null, runner: 'hermes', target: 'github:acme/app#5', relay: 'paperclip:OPS-3' }
  show(queue({ review }))
  await screen.findByRole('button', { name: 'Merge' })
  expect(screen.queryByText(PAPER.asks('Builder', 'OPS-3'))).toBeNull()
  await userEvent.click(screen.getByRole('button', { name: 'More' }))
  expect(screen.getByText(PAPER.asks('Builder', 'OPS-3'))).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Ask to validate' }).matches(':disabled')).toBe(false)
})

it('an issue nobody has, or a closed one, takes none', async () => {
  show(queue({ note: { ...NOTE, agent: null } }))
  expect((await ask()).matches(':disabled')).toBe(true)
  expect(screen.getByText(PAPER.noAgent('OPS-3'))).toBeTruthy()
  cleanup()
  show(queue({ note: { ...NOTE, closed: 'issue_done' } }))
  expect((await ask()).matches(':disabled')).toBe(true)
  expect(screen.getByText(PAPER.closed.issue_done)).toBeTruthy()
})

it('the server says that one waits already', async () => {
  show(queue(), json({ detail: 'validate_waits' }, 409))
  await userEvent.click(await ask())
  expect(await screen.findByText(QUEUE.refused.validate_waits)).toBeTruthy()
})

it('the answer shows under its request, beside a note that still waits', async () => {
  show(queue({ messages: [msg({ id: 2, ...SENT, state: 'acted', acted_at: T0 + 300, reply_by: 'Builder', reply: '**Validation 2**\n\n1. met: opened it.' }),
    msg({ id: 1, kind: 'comment', text: 'Short copy, please.' })] }))
  const p = await box()
  expect(within(p).getByText('1. met: opened it.')).toBeTruthy()
  expect(p.textContent).not.toContain('Validation 2')
  expect(within(await screen.findByRole('region', { name: PAPER.title })).getByText('Queued')).toBeTruthy()
})

it('says what was asked, why it waits and why it was not sent', async () => {
  expect(checkText(msg() as never)).toBe('You asked the agent to check 3 points of this task and to show proof for each.')
  expect(checkText(msg({ task_criteria: [] }) as never)).toContain('check what the issue asks for')
  for (const why of Object.keys(HELD)) expect(held(why, 'validate')).not.toMatch(/note/i)
  for (const why of Object.keys(NOT_SENT)) expect(notSent(why, 'validate')).not.toMatch(/\bnote\b|press Nudge/i)
  show(queue({ messages: [msg({ state: 'not_sent', not_sent_reason: 'issue_blocked', not_sent_at: T0 })] }))
  const p = await box()
  expect(within(p).getByText('Not sent')).toBeTruthy()
  expect(p.textContent).toContain(notSent('issue_blocked', 'validate'))
  expect(within(p).getByRole('link').getAttribute('href')).toBe(URL_)
})

it('only the line that names the request is left out of the answer', () => {
  expect(checkReply('Validation 12\n1. met')).toBe('1. met')
  expect(checkReply('## Validation 12:\n\n1. met')).toBe('1. met')
  expect(checkReply('Validation 12: all three are met.\nSee below.')).toBe('Validation 12: all three are met.\nSee below.')
})

it('the activity words each step', () => {
  const row = (kind: string, payload: Record<string, unknown>) => ({ type: 'event', id: 1, at: T0, actor: 'notes', via: 'api', kind, payload,
    message: { kind: 'validate', text: null, runner: 'paperclip' } }) as unknown as ActivityRow
  expect(rowLine(row('task.message_queued', {}))).toMatchObject({ line: 'Asked to validate', tag: 'You' })
  expect(rowLine(row('task.message_delivered', { link: URL_ }))).toMatchObject({ line: 'Ask to validate sent to Paperclip', href: URL_ })
  expect(rowLine(row('task.message_not_sent', { reason: 'issue_blocked' })).line).toBe('Ask to validate not sent · the issue is blocked')
  expect(rowLine(row('task.message_acted', { reply: 'Validation 1\n1. met', reply_by: 'Builder' }))).toMatchObject({ line: 'Checked · 1 met', tag: 'Builder' })
})

it('a failed check never reads as a passed one', async () => {
  expect(verdicts('1. **Met**: a\n2. Not met: b\n3. Can\u2019t tell: c\nCheck: met')).toEqual({ met: 2, not: 1, unsure: 1 })
  expect(verdictLine('1. met: a\n2. not met: b')).toBe('1 not met, 1 met')
  expect(verdicts('We met the team. All good.\nMet the deadline')).toBeNull()
  show(queue({ messages: [msg({ ...SENT, state: 'acted', acted_at: T0 + 300, reply: '1. Met: a\n2. Not met: b' })] }))
  expect(within(await box()).getByText('1 not met, 1 met').className).toContain('st-review')
  cleanup()
  show(queue({ messages: [msg({ ...SENT, state: 'acted', acted_at: T0 + 300, reply: '1. Met: a' })] }))
  expect(within(await box()).getByText('1 met').className).toContain('st-done')
})
